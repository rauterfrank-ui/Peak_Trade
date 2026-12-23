"""Reconstruct the independent comparison from owner sources, never from an inbox request."""

from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from functools import lru_cache
import stat
import json
import sqlite3

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments import double_play_online_learning_v1 as online
from src.experiments import double_play_shadow_signal_v1 as signal
from src.experiments import double_play_study_market_v2 as market
from src.experiments import double_play_study_sources_v1 as sources
from src.experiments.double_play_comparison_lock_v1 import digest, encode, read, sealed, stamp, pin

VERSION = "study.originals.v3"
PAPER_VERSION = "study.originals.v4"
NS = 10**9
KINDS = ("basis", "decision", "start", "target", "protection")


def check(ok, code):
    if not ok:
        raise ValueError("STUDY_PROVENANCE_" + code)


def active(p):
    return isinstance(p.get("originals"), dict) and p["originals"].get("schema") in (
        VERSION,
        PAPER_VERSION,
    )


def locator(p, task, kind, session):
    check(kind in KINDS and (session is None) == (kind == "basis"), "SOURCE")
    return digest(
        [VERSION, digest(p), task["block"], task["slot"], digest(task["window"]), kind, session]
    )


def supply(directory, p, task, kind, session, value, signer):
    """Assessor boundary. First publication wins, even across a lost acknowledgement."""
    from src.experiments import double_play_study_peer_v1 as peer
    from src.experiments import double_play_preregistration_v1 as registration

    now = registration.time_ns()
    check(
        active(p)
        and stamp(value["known_ns"])
        and value["known_ns"] <= now
        and "published_ns" not in value,
        "CLOCK",
    )
    from . import double_play_study_measurement_v1 as measurement

    key = locator(p, task, kind, session)
    previous = directory.get(
        "measurements", key, optional=True, max_bytes=p["originals"]["packet_bytes"]
    )
    if previous is not None:
        check(
            encode(previous) == encode(dict(value, published_ns=previous["published_ns"])),
            "CONFLICT",
        )
        return previous
    value = dict(value, published_ns=now)
    if kind != "basis":
        check(
            task["slot"] == 4 and task["start_ns"] <= value["known_ns"] < task["end_ns"], "WINDOW"
        )
        if kind in ("start", "target"):
            basis = fetch(directory, p, task, "basis")
            t = basis["prediction"]["body"]["target_ns"]
            if kind == "start":
                check(now < t, "LATE_START")
                t -= basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * NS
            if measurement.active(p):
                measurement.same_mark(directory, p, task, session, kind, value)
            else:
                price(value, p["request"]["instrument"], t)
    if measurement.active(p) and kind not in ("start", "target"):
        measurement.verify_origin(directory, p, task, session, kind, value)
    packet = directory.wrap("measurements", key, value, signer)
    check(len(encode(packet)) <= p["originals"]["packet_bytes"], "SIZE")
    if measurement.active(p):
        current = registration.time_ns()
        check(now <= current < task["end_ns"], "CLOCK")
        if kind == "start":
            check(
                current + measurement.policy(p)["uncertainty_ns"]
                < basis["prediction"]["body"]["target_ns"],
                "LATE_START",
            )
    peer.publish(directory.owner / "measurements", key, packet)
    return fetch(directory, p, task, kind, session)


def fetch(d, p, task, kind, session=None):
    key = locator(p, task, kind, session)
    item = d.get("measurements", key, max_bytes=p["originals"]["packet_bytes"])
    check(
        stamp(item["known_ns"])
        and stamp(item["published_ns"])
        and item["known_ns"] <= item["published_ns"],
        "CLOCK",
    )
    return item


def load_arms(d, p, task, ctx, signer=None):
    """Load both data-only policies once, before the observation is available."""
    from src.experiments import double_play_study_peer_v1 as peer

    selection = ctx["selection"]
    key = digest([VERSION, digest(p), task["block"], selection["sha256"], "load"])
    size = p["originals"]["packet_bytes"]
    value = d.get("originals", key, optional=signer is not None, max_bytes=size)
    if value is not None:
        return value
    basis = fetch(d, p, task, "basis")
    order = basis["order"]
    b = lock.bind(
        order, selection, trusted_order=order["sha256"], trusted_selection=selection["sha256"]
    )
    _, loaded = lock.load_pair(
        order,
        b,
        {role: lock.policy_bytes(role) for role in lock.ROLES},
        trusted_order=order["sha256"],
        trusted_binding=b["sha256"],
    )
    packet = d.wrap("originals", key, loaded, signer)
    check(len(encode(packet)) <= size, "SIZE")
    peer.publish(d.owner / "originals", key, packet)
    return d.get("originals", key, max_bytes=size)


def precommit(order, development, model, target_ns, group):
    """Run the pinned point model on the last independent-of-validation feature."""
    dev = read(development, development["sha256"])
    version = model["version"]
    expected = compute(model, dev, signal.time_ns())
    pred = signal.predict(
        order,
        trusted_order=order["sha256"],
        target_ns=target_ns,
        expected=expected,
        model=digest(model),
        development=development,
        trusted_development=development["sha256"],
    )
    return dict(
        order=order,
        prediction=pred,
        model=model,
        development=development,
        group=group,
        known_ns=pred["body"]["issued_ns"],
        trained_ns=version["body"]["known_ns"],
    )


def compute(model, dev, issued):
    check(
        set(model) == {"version", "method"}
        and model["version"]["body"]["kind"] == signal.METRIC
        and dev["step18"]["metric"] == signal.METRIC
        and dev["step18"]["unit"] == signal.UNIT
        and dev["status"] == "MEASURED"
        and dev["slot"] == 1
        and dev["training_allowed"] is False
        and dev["completed_ns"] <= issued,
        "POINT",
    )
    feature = float(signal.number(dev["step18"]["observed"]))
    result = online.predict(model["version"], feature, issued)
    check(model["method"] in result["predictions"], "METHOD")
    return str(result["predictions"][model["method"]])


def point(basis, native, created):
    order = basis["order"]
    o, identity = signal.scope(order, order["sha256"])
    prediction = basis["prediction"]
    pred = read(prediction, prediction["sha256"])
    parent = native["completed"]["1"]
    dev = read(basis["development"], parent["result"])
    model = basis["model"]
    issued = pred["issued_ns"]
    prior = dict(
        decision=dev["decision"],
        manifest=dev["manifest"],
        model=dev["model"],
        reason=dev["decision_reason"],
        delta=dev["step18"]["delta"],
        target_ns=dev["target_ns"],
    )
    check(
        stamp(issued)
        and o["sealed_ns"] <= issued <= basis["known_ns"] < created
        and pred["prior"] == prior
        and pred["authority"] == dev["authority"] == "NONE"
        and pred["data"] == o["registration"]["data"] != dev["data"]
        and pred["slot"] == 4
        and pred["role"] == o["registration"]["role"]
        and dev["role"] == "DEVELOPMENT"
        and dev["decision_reason"] != "NO_FORECAST"
        and stamp(pred["target_ns"])
        and dev["target_ns"] < pred["target_ns"] < o["registration"]["expires_ns"]
        and pred["order"] == order["sha256"]
        and pred["identity"] == dev["identity"] == identity
        and pred["development"] == parent["result"]
        and pred["prior_session"] == dev["session"]
        and pred["prior"]["manifest"] == dev["manifest"] == parent["manifest"]
        and pred["model"] == dev["model"] == native["spec"]["model"] == digest(model)
        and basis["trained_ns"]
        == model["version"]["body"]["known_ns"]
        <= native["spec"]["trained_ns"]
        and dev["completed_ns"] <= o["registration"]["cutoff_ns"]
        and pred["expected"] == compute(model, dev, issued),
        "PREDICTION",
    )
    return pred


def remember(journal, run, task, config, study, basis, now, *, select_by=None):
    """One durable host receipt per actual reservation. Never retime a retry."""
    slot = task["slot"]
    with journal.transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS study_preparation_v3(
            run INTEGER PRIMARY KEY REFERENCES runs(id), study TEXT NOT NULL, block INTEGER NOT NULL,
            slot INTEGER NOT NULL, selected INTEGER NOT NULL, config TEXT NOT NULL, basis TEXT NOT NULL,
            UNIQUE(study,block,slot))""")
        job = db.execute(
            "SELECT state,binding FROM jobs WHERE run=? AND slot=?", (run.id, slot)
        ).fetchone()
        check(
            job and job[0] == "PREPARING" and json.loads(job[1])["config"] == config, "PREPARATION"
        )
        expected = (study, task["block"], slot, encode(config).decode(), digest(basis))
        row = db.execute(
            "SELECT study,block,slot,config,basis FROM study_preparation_v3 WHERE run=?", (run.id,)
        ).fetchone()
        if row:
            check(tuple(row) == expected, "RETRY")
        else:
            check(select_by is None or now <= select_by, "SELECTION_EXPIRED")
            db.execute(
                "INSERT INTO study_preparation_v3 VALUES(?,?,?,?,?,?,?)",
                (run.id, *expected[:3], now, *expected[3:]),
            )


def host(d, p, task, revision, basis):
    """Read the real routing identity, original selection and queue clock in one snapshot."""
    from scripts.ops.scheduled_test_slots_v1 import journal
    from scripts.ops.autonomy_control_v1 import forschungszeit, studien

    file = d.receiver / "jobs.sqlite"
    check(file.resolve(strict=True) == file and file.is_file(), "HOST_PATH")
    slot = task["slot"]
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute(
            """SELECT a.*,r.source,r.first_attempt,j.session,j.binding,j.state
              FROM study_preparation_v3 a JOIN runs r ON r.id=a.run
              JOIN jobs j ON j.run=a.run AND j.slot=a.slot
              WHERE a.study=? AND a.block=? AND a.slot=?""",
            (digest(p), task["block"], slot),
        ).fetchone()
        check(row is not None, "HOST")
        cfg = market.decode(row["config"])
        run = journal.Run(row["run"], revision, json.loads(row["source"])[-1], row["first_attempt"])
        journal.Journal._verify(db, run)
        held = studien.reservation_in(db, run)
        check(held, "RESERVATION")
        job = json.loads(row["binding"])
        check(
            not run.manual
            and run.identity() == row["source"] == held["identity"]
            and held["revision"] == revision
            and held["window"] == digest(task["window"])
            and held["study"] == row["study"]
            and held["block"] == row["block"]
            and held["slot"] == slot
            and held["end_ns"] == task["end_ns"]
            and run.session(slot) == row["session"] == cfg["session_id"]
            and row["basis"] == digest(basis)
            and encode(job["config"]) == encode(cfg)
            and cfg["native_instrument_id"] == p["request"]["instrument"],
            "ROUTING",
        )
        plan = journal.plan_for(db, run)
        check(plan and slot in plan["requested"], "PLAN")
        created = run.created * NS
        if run.research:
            tick = forschungszeit.verify(db, run, plan["requested"])
            created = tick["at_ns"]
        if "timing" in p["originals"]:
            from . import double_play_study_timing_v1 as timing

            check(run.research and "timing" in tick, "TIME_BINDING")
            bounds = tick["timing"]
            timing.assessment(d, p, revision, bounds["transport_ns"])
            policy = p["originals"]
            reserve = max(policy["finish_ns"], bounds["transport_ns"])
            duration = journal.DURATION * NS
            if slot == 5:
                block = p["calendar"][task["block"]]
                start = registered_start_ns(p, block)
                latest = timing.paper_limit(p, block, task["window"], duration, reserve, start)
            else:
                start = None
                latest = min(task["end_ns"] - duration - reserve, timing.shadow_limit(p, basis))
            latest = min(latest, (run.created + journal.RECEIVER_MAX_AGE_S) * NS - 1)
            check(
                bounds["schema"] == timing.VERSION
                and bounds["selection_by_ns"] == start
                and bounds["latest_ns"] == latest,
                "TIME_BOUND",
            )
            if not task["step"].endswith("_BIND"):
                permit = job["study_start"]
                proof = read(permit, permit["sha256"])
                check(
                    proof["study"] == digest(p)
                    and proof["schema"] == timing.VERSION
                    and proof["tick"] == digest(tick)
                    and proof["session"] == row["session"]
                    and proof["authority"] == "NONE"
                    and pin(proof["head"])
                    and pin(proof["selection"])
                    and (start or row["selected"])
                    <= proof["checked_ns"]
                    <= signal.ns(job["dispatch_at"])
                    <= proof["latest_ns"]
                    <= latest,
                    "START_RECEIPT",
                )
        check(
            stamp(created)
            and stamp(row["selected"])
            and task["start_ns"] <= created <= row["selected"] < task["end_ns"],
            "CREATION",
        )
        return cfg, created, row["selected"], job


def registered_start_ns(p, block):
    """Last admissible Paper selection, also the registered economic start."""
    from src.experiments import double_play_independent_effect_v1 as effect

    duration = p["request"]["economics"]["duration_ns"]
    check(stamp(duration), "DURATION")
    return effect.ns(block["end"]) - duration


def selection(p, task, native, cfg, basis, created, selected, known):
    slot = task["slot"]
    spec = native["spec"]
    contract = spec["contract"]
    o = read(basis["order"], basis["order"]["sha256"])
    start = selected
    check(
        stamp(basis["known_ns"])
        and o["sealed_ns"] <= basis["known_ns"] < created
        and o["pair"]["revision"] == cfg["n5_source"]["repository_sha"]
        and basis["published_ns"] < created
        and o["pair"] == spec["pair"]
        and o["pair"]["compatibility"]["instrument"] == cfg["native_instrument_id"]
        and o["registration"]["data"] == task["window"]["data"]
        and o["registration"]["slot"] == slot
        and basis["group"] in task["window"]["groups"],
        "BASIS",
    )
    if slot == 4:
        pred = point(basis, native, created)
        check(
            pred["target_ns"] % 10**6 == 0
            and known < pred["target_ns"] - spec["pair"]["compatibility"]["horizon_seconds"] * NS
            and pred["target_ns"] < task["end_ns"],
            "TARGET",
        )
    else:
        start = registered_start_ns(p, p["calendar"][task["block"]])
    check(created <= selected <= start <= known < task["end_ns"], "PRESTART")
    mode, role = lock.SLOTS[slot]
    s = sealed(
        dict(
            order=basis["order"]["sha256"],
            session=cfg["session_id"],
            slot=slot,
            role=role,
            mode=mode,
            selector=contract["selector"],
            rotation=contract["rotation"],
            compatibility=spec["pair"]["compatibility"],
            data=task["window"]["data"],
            created_ns=created,
            selected_ns=selected,
            start_ns=start,
        )
    )
    # Do not call lock.bind on cold audit. Its live expiry check belongs at
    # admission. Rebuild historical membership against the original clock.
    check(
        known < o["registration"]["expires_ns"]
        and (mode, role) == (o["registration"]["mode"], o["registration"]["role"]),
        "ADMISSION",
    )
    return dict(
        selection=s, group=basis["group"], **({"regime": basis["regime"]} if slot == 5 else {})
    )


def bounded(path, limit):
    check(path.stat().st_size <= limit, "SIZE")
    data = sources.raw(path)
    check(len(data) <= limit, "SIZE")
    return data


def lines(path, limit):
    """Stream complete records only. In-progress tails have no evidentiary value."""
    check(
        path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1, "PATH"
    )
    with path.open("rb") as f:
        left = limit
        while raw := f.readline(left + 1):
            left -= len(raw)
            check(left >= 0, "SIZE")
            if not raw.endswith(b"\n"):
                break
            yield market.decode(raw)


def capture(evidence, ref, limit, session):
    """The decision and its siblings must already be readable before the cutoff."""
    from src.learning.deterministic_decision_outcome_v0.current_decision_consumer_v1 import (
        require_current_double_play_bundle_v1,
    )

    for cycle in lines(evidence / "bridge_cycle_ledger.jsonl", limit):
        binding = cycle.get("ddo_capture") or {}
        if ref not in binding.get("record_ids", []):
            continue
        check(
            cycle["session_id"] == session
            and isinstance(binding["record_ids"], list)
            and len(binding["record_ids"]) == len(set(binding["record_ids"]))
            and binding["durable_ok"] is True
            and binding["unpersisted_record_count"] == 0
            and cycle["canonical_market_context_typed_estimate_present"] is True,
            "CAPTURE",
        )
        timing = cycle["shadow_decision_timing"]
        break
    else:
        raise FileNotFoundError("Waiting for the selected cycle")
    rows = {}
    for entry in lines(evidence / "ddo_ledger_v0.jsonl", limit):
        row = entry["payload"]
        key = row["record_id"]
        # Version 3 fixes the first typed exit in this session. A later
        # exit cannot replace a missed observation or a late witness.
        if (
            row.get("schema_name") == "double_play_entry_exit_observation"
            and (row.get("producer_canonical_payload") or {}).get("decision_outcome") == "exit"
        ):
            check(row["decision_event_ref"] == ref, "FIRST_EXIT")
        # A cycle lists the decision itself. Its observation and input
        # records live in the ledger and point back to that decision.
        if key == ref or (
            row.get("decision_event_ref") == ref
            and row["schema_name"]
            in (
                "double_play_entry_exit_observation",
                "double_play_entry_exit_policy_input_evidence",
            )
        ):
            check(
                key not in rows
                and row["cycle_id"] == binding["cycle_id"]
                and row["event_time_utc"] == timing["canonical_decision_time_utc"],
                "CYCLE",
            )
            rows[key] = row
        if len(rows) == 3:
            break
    if len(rows) < 3:
        raise FileNotFoundError("Waiting for decision originals")
    bundle = require_current_double_play_bundle_v1(records_by_id=rows, decision_event_ref=ref)
    check(
        bundle.input_evidence_ref
        and bundle.decision_event_ref == ref
        and bundle.instrument_id == cycle["instrument_id"]
        and bundle.authoritative_decision_outcome == "exit",
        "EXIT",
    )
    for quote in lines(evidence / "market_data_sequence.jsonl", limit):
        if quote["sequence"] == timing["market_sequence"]:
            break
    else:
        raise FileNotFoundError("Waiting for original quote")
    check(
        quote["event_ts_unix"] == timing["mark_event_ts_unix"]
        and quote["mark_receive_ts_unix"] == timing["mark_receive_ts_unix"]
        and quote["canonical_instrument_id"] == cycle["instrument_id"],
        "MARK",
    )
    return timing, quote, bundle.input_digest, digest([cycle, rows, quote])


def depth_original(evidence, quote, observed, limit):
    from pathlib import Path

    check(
        isinstance(quote.get("swap_public_facts"), dict)
        and isinstance(quote.get("price_basis_quote"), dict),
        "BOOK_UNAVAILABLE",
    )
    info = quote["swap_public_facts"]
    path = Path(info["relative_receipt"])
    check(
        not path.is_absolute()
        and ".." not in path.parts
        and path.name == "receipts.json"
        and info["decision_blocker"] is None,
        "BOOK_ORIGIN",
    )
    file = evidence.parent / path
    receipt = market.decode(bounded(file, limit))["book"]
    basis = quote["price_basis_quote"]
    raw = bounded(file.parent / "book.json", limit)
    check(
        receipt["path"] == basis["endpoint"] == "/api/v5/market/books"
        and receipt["query"]["instId"] == quote["venue_instrument_id"]
        and receipt["sha256"]
        == info["source_sha256"]["book"]
        == basis["body_sha256"]
        == sha256(raw).hexdigest()
        and observed["book_ns"]
        == signal.ns(basis["event_ts_unix"])
        <= signal.ns(receipt["received_at_unix"])
        == signal.ns(basis["acquired_at_unix"])
        <= observed["known_ns"],
        "BOOK_SOURCE",
    )
    payload = market.decode(raw)
    check(payload["code"] == "0" and len(payload["data"]) == 1, "BOOK_RESPONSE")
    data = payload["data"][0]
    book = observed["book"]
    check(
        str(int(data["ts"])) == data["ts"]
        and int(data["ts"]) * 10**6 == observed["book_ns"]
        and book
        and book["unit"] == "NATIVE_CONTRACTS"
        and all(
            data[side] and signal.number(data[side][0][0]) == Decimal(str(basis[field]))
            for side, field in (("asks", "ask_px"), ("bids", "bid_px"))
        )
        and all(
            [[px, qty] for px, qty, *_ in data[side]] == book[side] for side in ("asks", "bids")
        ),
        "DEPTH",
    )
    return digest([receipt, info["source_sha256"]["book"]])


def decision(evidence, cfg, obs, start, known, limit):
    event = read(obs, obs["sha256"])
    packet = event["case"]["packet"]
    m = event["market"]
    ref = packet["decision"]
    timing, quote, source, proof = capture(evidence, ref, limit, cfg["session_id"])
    at = signal.ns(packet["observed"])
    check(
        cfg["session_id"] == packet["session"]
        and pin(source)
        and m["source"] == source
        and cfg["canonical_instrument_id"] == quote["canonical_instrument_id"]
        and event["case"]["status"] == "COMMON_EXIT"
        and event["case"]["divergence"] is None
        and m["decision"] == ref
        and cfg["native_instrument_id"]
        == quote["venue_instrument_id"]
        == m["instrument"]
        == packet["instrument"]
        and signal.number(m["mark"]) == Decimal(str(quote["mark_px"]))
        and start <= m["mark_ns"] == signal.ns(quote["event_ts_unix"])
        and m["mark_ns"] <= signal.ns(quote["mark_receive_ts_unix"]) <= m["known_ns"]
        and signal.ns(timing["decision_input_available_ts_unix"]) <= m["known_ns"] <= at
        and at == sources._utc(timing["canonical_decision_time_utc"])
        and at <= known < signal.ns(event["case"]["fill_cutoff"])
        and (event["forecast"] is None or signal.ns(event["forecast"]["frozen_at"]) <= known),
        "DECISION",
    )
    return digest([proof, depth_original(evidence, quote, m, limit)])


def price(record, instrument, at, *, instrument_type=None):
    """Only final public mark observations. No resampling, nearest tick or alternate price."""
    raw = record["response"].encode("utf-8")
    payload = market.decode(raw)
    check(
        record["endpoint"] == "/api/v5/public/mark-price"
        and record["method"] == "GET"
        and record["http_status"] == 200
        and record["auth_header_sent"] is False
        and record["historical_reuse"] is False
        and record["query"]
        == (
            {"instId": instrument}
            if instrument_type is None
            else {"instId": instrument, "instType": instrument_type}
        )
        and record["final"] is True
        and record["body_sha256"] == sha256(raw).hexdigest()
        and payload["code"] == "0"
        and isinstance(payload["data"], list)
        and len(payload["data"]) == 1,
        "MARK_SOURCE",
    )
    value = payload["data"][0]
    check(
        stamp(at)
        and value["instId"] == instrument
        and (
            instrument_type is None
            or (instrument_type in ("FUTURES", "SWAP") and value.get("instType") == instrument_type)
        )
        and isinstance(value["ts"], str)
        and str(at // 10**6) == value["ts"]
        and at % 10**6 == 0
        and signal.number(value["markPx"]) > 0
        and stamp(record["known_ns"])
        and stamp(record["valid_until_ns"])
        and at <= record["known_ns"] <= record["valid_until_ns"],
        "MARK_TIME",
    )
    return value["markPx"]


def selected_decision(result, rec, revision, manifest):
    selected = result.selected_shadow_decision
    check(
        result.verified
        and result.verdict == "PASS"
        and result.incomplete is False
        and result.typed_ddo_requirement_met
        and selected
        and selected["repository_sha"] == revision
        and selected["session_id"] == rec["session"]
        and selected["lane_id"] == "LANE_4"
        and selected["venue_instrument_id"] == rec["identity"]["compatibility"]["instrument"]
        and selected["decision_event_ref"] == rec["decision"]
        and selected["shadow_manifest_sha256"] == manifest
        and sources._utc(selected["decision_event_time_utc"]) == rec["observed_ns"]
        and selected["decision_input_digest"] == rec["market"]["source"]
        and signal.ns(selected["mark_event_ts_unix"]) == rec["market"]["mark_ns"],
        "BUNDLE",
    )


def _inventory(evidence, limit):
    """Include unlisted files too. Never use mtime, inode or the manifest as a shortcut."""
    entries = []
    size = 0
    for item in evidence.rglob("*"):
        info = item.lstat()
        name = item.relative_to(evidence).as_posix()
        if stat.S_ISDIR(info.st_mode):
            entries.append((name, None))
            continue
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "PATH")
        size += info.st_size
        check(size <= limit, "SIZE")
        body = bounded(item, info.st_size)
        check(len(body) == info.st_size, "SIZE")
        entries.append((name, sha256(body).hexdigest()))
    return digest(sorted(entries))


@lru_cache(maxsize=32)
def _verified_bundle(evidence, revision, record_bytes, manifest, inventory, limit):
    """Only reuse a successful, process-local verification of the same closed tree."""
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    rec = market.decode(record_bytes)
    result = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_shadow_decision_ref=rec["decision"]
    )
    selected_decision(result, rec, revision, manifest)
    check(_inventory(evidence, limit) == inventory, "MANIFEST_CHANGED")


def finish(
    evidence,
    revision,
    record,
    first,
    last,
    safety,
    known,
    limit,
    *,
    replay=False,
    instrument_type=None,
):
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    rec = read(record, record["sha256"])
    instrument = rec["identity"]["compatibility"]["instrument"]
    start = price(first, instrument, rec["cutoff_ns"], instrument_type=instrument_type)
    end = price(last, instrument, rec["target_ns"], instrument_type=instrument_type)
    check(
        first["known_ns"] < rec["target_ns"]
        and last["known_ns"] <= known
        and stamp(safety["known_ns"])
        and safety["known_ns"] <= known
        and safety["decision"] == rec["decision"],
        "COMPLETION",
    )
    path = evidence / "evidence_manifest.sha256"
    raw = bounded(path, limit)
    manifest = sha256(raw).hexdigest()
    if replay and len(encode(rec)) <= 256 * 1024:
        _verified_bundle(
            evidence, revision, encode(rec), manifest, _inventory(evidence, limit), limit
        )
    else:
        size = 0
        for item in evidence.rglob("*"):
            check(not item.is_symlink(), "PATH")
            if item.is_file():
                size += item.stat().st_size
            check(size <= limit, "SIZE")
        result = verify_wallclock_evidence_bundle_v1(
            evidence_root=evidence, select_shadow_decision_ref=rec["decision"]
        )
        selected_decision(result, rec, revision, manifest)
    check(bounded(path, limit) == raw, "MANIFEST_CHANGED")
    return dict(
        outcome=sealed(
            dict(
                record=record["sha256"],
                identity=rec["identity"],
                decision=rec["decision"],
                candidate=rec["identity"]["arms"]["candidate"]["experiment"],
                session=rec["session"],
                data=rec["data"],
                target_ns=rec["target_ns"],
                training_allowed=False,
                manifest=manifest,
                known_ns=last["known_ns"],
                completed_ns=known,
                status="PASS",
                incomplete=False,
                typed=True,
                start_ns=rec["cutoff_ns"],
                start_mark=start,
                start_known_ns=first["known_ns"],
                start_valid_until_ns=first["valid_until_ns"],
                start_final=True,
                mark_ns=rec["target_ns"],
                mark=end,
                final=True,
                valid_until_ns=last["valid_until_ns"],
            )
        ),
        reference=safety["reference"],
    )


def finished(root, limit, now):
    """Wait for the recorded session end, including any verified downtime."""
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence, shadow_end

    evidence = shadow_evidence(root, 4)
    if not (evidence / "evidence_manifest.sha256").exists():
        return False
    verdict = market.decode(bounded(evidence / "terminal_verdict.json", limit))
    if verdict["verdict"] == "ABORT":
        shutdown = market.decode(bounded(evidence / "shutdown_reason.json", limit))
        reason = shutdown["killstate"]["last_trigger"]
        check(
            False,
            "ABORT_"
            + (
                reason
                if reason in ("DATA_GAP", "TRANSPORT_FAILURE", "RECONNECT_BUDGET_EXCEEDED")
                else "OTHER"
            ),
        )
    check(verdict["verdict"] == "PASS" and verdict["incomplete"] is False, "INCOMPLETE")
    return signal.ns(shadow_end(evidence, root.name, 4)) <= now


def registered(ctx, task, basis):
    """The study registers a window. The separate comparison order pins the resulting state."""
    slot = str(task["slot"])
    state = ctx["native"]
    native = read(state, state["sha256"])
    registration = read(ctx["orders"][slot], native["orders"][slot])
    order = read(basis["order"], basis["order"]["sha256"])
    request = registration["request"]
    r = order["registration"]
    check(
        request["slot"] == native["next"] == task["slot"]
        and request["windows"]["independent"] == native["independent"][slot] == task["window"]
        and registration["issued_ns"] <= native["frozen_ns"]
        and max([native["frozen_ns"], *[v["accepted_ns"] for v in native["completed"].values()]])
        <= r["cutoff_ns"]
        <= r["completed_ns"]
        <= r["registered_ns"]
        < order["sealed_ns"]
        and r["approval"] == state["sha256"]
        and r["scope"] == "ISOLATED_COMPARISON"
        and r["data"] == task["window"]["data"]
        and r["pair"] == digest(native["spec"]["pair"])
        and order["pair"] == native["spec"]["pair"]
        and digest(r) == order["registration_id"]
        and task["end_ns"] <= r["expires_ns"],
        "REGISTERED_ORDER",
    )
    return native


def derive(d, p, task, ctx, revision, known, *, replay=None):
    """Same reconstruction on the producer, reviewer, controller and during cold audit."""
    from src.experiments import double_play_study_originals_v2 as originals
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    basis = fetch(d, p, task, "basis")
    from . import double_play_study_measurement_v1 as measurement

    if measurement.active(p):
        measurement.verify_origin(d, p, task, None, "basis", basis)
    cfg, created, selected, job = host(d, p, task, revision, basis)
    session = cfg["session_id"]
    slot = task["slot"]
    native = registered(ctx, task, basis)
    verify_assignment = (replay or originals).assignment
    assignment = verify_assignment(cfg, session, slot, revision, selected)
    anchors = [basis, cfg, created, selected, assignment]
    step = task["step"]
    check(
        step in ("SHADOW_BIND", "SHADOW_COMMIT", "SHADOW_OUTCOME", "PAPER_BIND")
        and slot == (4 if step.startswith("SHADOW") else 5)
        and task["start_ns"] <= known < task["end_ns"],
        "STAGE",
    )
    if step.endswith("_BIND"):
        if slot == 5:
            if p["originals"]["schema"] == PAPER_VERSION:
                from . import double_play_study_frame_v4 as frames

                frames.mandate(p, basis)
            start = registered_start_ns(p, p["calendar"][task["block"]])
            if known < start:
                raise FileNotFoundError("Waiting for the registered start")
        data = selection(p, task, native, cfg, basis, created, selected, known)
    else:
        check(
            slot == 4
            and step in ("SHADOW_COMMIT", "SHADOW_OUTCOME")
            and ctx["selection"]["body"]["session"] == session
            and assignment == ctx["original_selection"],
            "SESSION",
        )
        root = d.receiver / session
        limit = p["originals"]["shadow_bytes"]
        evidence = shadow_evidence(root, 4)
        profile = market.decode(
            bounded(root / "slot-gebunden.json", p["originals"]["packet_bytes"])
        )
        started = market.decode(bounded(evidence / "planned_actual_timestamps.json", limit))
        start = signal.ns(started["started_wall"])
        from scripts.ops.scheduled_test_slots_v1.journal import DURATION

        check(
            started["planned_duration_seconds"] == DURATION
            and start + DURATION * NS + p["originals"]["finish_ns"] <= task["end_ns"],
            "DURATION",
        )
        manifest = market.decode(bounded(evidence / "session_manifest.json", limit))
        check(
            manifest["session_id"] == session
            and manifest["lane_id"] == "LANE_4"
            and manifest["venue_instrument_id"] == cfg["native_instrument_id"]
            and manifest["canonical_instrument_id"] == cfg["canonical_instrument_id"]
            and all(
                manifest["n5_assignment"][k] == cfg["n5_source"][k]
                for k in ("selection_digest", "transition_id")
            )
            and bounded(evidence / "repo_sha.txt", limit).decode().strip() == revision,
            "SESSION",
        )
        check(
            selected <= signal.ns(job["dispatch_at"]) <= start <= known
            and {
                k: v
                for k, v in profile.items()
                if k not in ("shadow_entry_admission", "slot4_position_binding")
            }
            == cfg
            and verify_assignment(profile, session, 4, revision, start) == assignment
            and profile["slot4_position_binding"]["session_id"] == session,
            "START",
        )
        if "timing" in p["originals"]:
            permit = job["study_start"]
            check(
                start <= permit["body"]["latest_ns"]
                and permit["body"]["selection"] == ctx["selection"]["sha256"],
                "SHADOW_START",
            )
            anchors.append(permit)
        anchors.extend([profile, started, job["dispatch_at"], manifest])
        if step == "SHADOW_COMMIT":
            source = fetch(d, p, task, "decision", session)
            if measurement.active(p):
                measurement.verify_origin(d, p, task, session, "decision", source)
            original = read(source["observation"], source["observation"]["sha256"])
            check(set(original) == {"case", "forecast", "market", "response"}, "OBSERVATION")
            loaded = load_arms(d, p, task, ctx)
            obs = sealed(dict(original, load=loaded))
            check(
                stamp(source["known_ns"])
                and source["published_ns"] <= known
                and loaded["body"]["selection"] == ctx["selection"]["sha256"]
                and loaded["body"]["loaded_ns"]
                <= signal.ns(original["case"]["packet"]["observed"]),
                "INPUT",
            )
            proof = decision(evidence, cfg, obs, start, source["known_ns"], limit)
            check(known < signal.ns(obs["body"]["case"]["fill_cutoff"]), "LATE")
            data = dict(order=basis["order"], prediction=basis["prediction"], observation=obs)
            anchors.extend([proof, source, loaded])
        else:
            if not finished(root, limit, known):
                raise FileNotFoundError("Waiting for session end")
            packets = [fetch(d, p, task, k, session) for k in ("start", "target", "protection")]
            check(
                packets[0]["published_ns"] < ctx["commit"]["body"]["record"]["body"]["target_ns"]
                and all(row["published_ns"] <= known for row in packets),
                "PUBLICATION",
            )
            instrument_type = None
            if measurement.active(p):
                for kind, packet in zip(("start", "target"), packets[:2], strict=True):
                    measurement.same_mark(d, p, task, session, kind, packet)
                measurement.verify_origin(d, p, task, session, "protection", packets[2])
                anchors.append(measurement.receipt(d, p, task, ctx, packets[0], known))
                instrument_type = packets[0]["query"]["instType"]
            data = finish(
                evidence,
                revision,
                ctx["commit"]["body"]["record"],
                *packets,
                known,
                limit,
                replay=p["originals"]["schema"] == PAPER_VERSION,
                instrument_type=instrument_type,
            )
            anchors.extend(packets)
    return dict(
        session=session,
        data=data,
        proof=digest(anchors),
        **({"assignment": cfg} if step.endswith("_BIND") else {}),
    )


def compare(d, p, task, ctx, row, *, replay=None):
    expected = derive(d, p, task, ctx, row["revision"], row["known_ns"], replay=replay)
    compare_original(expected, row)


def compare_original(expected, row):
    check(encode(expected) == encode({key: row[key] for key in expected}), "ORIGINAL")


def paper_start(d, p, task, row, assignment):
    from scripts.ops.scheduled_test_slots_v1.journal import DURATION
    from src.experiments import double_play_study_originals_v2 as originals

    basis = fetch(d, p, task, "basis")
    cfg, _, selected, job = host(d, p, task, row["revision"], basis)
    session = cfg["session_id"]
    check(row["session"] == session, "PAPER_SESSION")
    root = d.receiver / session
    limit = p["originals"]["packet_bytes"]
    window = market.decode(bounded(root / "window.json", limit))
    profile = market.decode(bounded(root / "paper-profile.json", limit))
    started = signal.ns(window["started_at"])
    registered = registered_start_ns(p, p["calendar"][task["block"]])
    check(
        selected <= registered <= signal.ns(job["dispatch_at"]) <= started <= row["known_ns"]
        and window["duration_seconds"] == DURATION
        and started + DURATION * NS + p["originals"]["finish_ns"] <= task["end_ns"]
        and originals.assignment(profile["ranked_config"], session, 5, row["revision"], started)
        == assignment,
        "PAPER_START",
    )
    if "timing" in p["originals"]:
        permit = job["study_start"]
        check(started <= permit["body"]["latest_ns"], "PAPER_START")
        return digest([window, profile, job["dispatch_at"], permit])
    return digest([window, profile, job["dispatch_at"]])
