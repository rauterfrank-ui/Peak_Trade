"""Authenticated upstream documents and independent, durable Shadow start receipts."""

from hashlib import sha256
from pathlib import Path

from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.shadow_slot4_funding_v1 import FundingOutsideWindow
from .double_play_comparison_lock_v1 import digest, encode, pin, stamp
from . import double_play_preregistration_v1 as registration
from . import double_play_study_provenance_v3 as origin
from . import double_play_study_market_v2 as market

from . import double_play_study_supplier_v1 as supplier

VERSION = "study.measurement.v1"
FUNDING_BLOCKER = str(FundingOutsideWindow())
INPUTS = ("basis", "decision", "protection", "start", "target", "phase")


def require(ok, code):
    if not ok:
        raise ValueError("STUDY_MEASUREMENT_" + code)


def active(p):
    return "measurement" in p.get("originals", {})


def policy(p):
    o = p["originals"]
    v = o.get("measurement")
    extra = set()
    if isinstance(v, dict) and v.get("schema") == supplier.VERSION:
        extra = {"methods", "partners"}
        require(
            set(v["methods"]) == {"phase", "stationarity_basis", "dependence_basis", "finality"}
            and all(pin(k) for k in v["methods"].values())
            and set(v["partners"]) == supplier.PARTNERS,
            "PARTNERS",
        )
    require(
        isinstance(v, dict)
        and set(v) == {"schema", "source_key", "uncertainty_ns", *extra}
        and v["schema"] in (VERSION, supplier.VERSION)
        and pin(v["source_key"])
        and stamp(v["uncertainty_ns"])
        and o["schema"] == origin.PAPER_VERSION
        and "timing" in o
        and v["uncertainty_ns"] <= o["timing"]["guard_ns"],
        "POLICY",
    )
    return v


def address(p, task, kind, session):
    require(kind in INPUTS and ((kind == "basis") == (session is None)), "KIND")
    return digest(
        [VERSION, digest(p), task["block"], task["slot"], digest(task["window"]), kind, session]
    )


def upstream(d, p, key):
    """The mandate pins a source distinct from all study signers. No cached reads."""
    public = p["originals"]["measurement"]["source_key"]
    require(pin(key) and pin(public) and public not in d.keys.values(), "SOURCE_KEY")
    path = d.owner / "measurements" / (key + ".json")
    raw = origin.bounded(path, p["originals"]["packet_bytes"])
    envelope = market.decode(raw)
    require(encode(envelope) == raw, "ENCODING")
    return _verify(envelope, public)


class LaterSource(ValueError):
    """Only live readers may rediscover an authenticated concurrent publication."""

    def __init__(self, known):
        super().__init__("STUDY_MEASUREMENT_SOURCE")
        self.known = known


class NoExactTick(FileNotFoundError):
    """The available complete sequence prefix contains no exact mark."""


def document(d, p, task, kind, session, now):
    key = address(p, task, kind, session)
    version = policy(p)["schema"]
    body = upstream(d, p, key)
    extra = {"proofs"} if version == supplier.VERSION else set()
    require(
        set(body) == {"schema", "address", "trust", "known_ns", "data", "authority", *extra}
        and body["schema"] == version
        and body["authority"] == "NONE"
        and body["address"] == key
        and body["trust"] == d.identity
        and stamp(body["known_ns"])
        and isinstance(body["data"], dict),
        "SOURCE",
    )
    if body["known_ns"] > now:
        raise LaterSource(body["known_ns"])
    if extra:
        data, proofs = supplier.reconstruct(d, p, task, kind, session, key, body["known_ns"])
        require(body["proofs"] == proofs and encode(data) == encode(body["data"]), "PROOFS")
    return body


def load_evidence(d, p, packet):
    """Independent load log must substantiate the two aggregate timing rows."""
    key = packet["source"]
    log = upstream(d, p, key)
    require(
        digest(log) == key
        and log["schema"] == VERSION
        and log["authority"] == "NONE"
        and log["revision"] == packet["revision"]
        and log["trust"] == d.identity
        and log["timeout_ns"] == packet["timeout_ns"]
        and log["shadow_bytes"] == packet["shadow_bytes"]
        and set(log["runs"]) == {"cold", "concurrent"},
        "LOAD",
    )
    spec = policy(p)
    verify_load(d, spec, p["originals"]["packet_bytes"], log, packet)


def verify_load(d, spec, size, log, packet):
    if spec["schema"] == supplier.VERSION:
        runs, samples = supplier.load_runs(
            d,
            spec,
            log["refs"],
            packet["revision"],
            packet["timeout_ns"],
            packet["shadow_bytes"],
            size,
            packet["known_ns"],
        )
        require(log["runs"] == runs and log["samples"] == samples, "LOAD_ORIGINALS")
    trials = packet["samples"]
    require(log["samples"] == trials, "SAMPLES")
    cold, parallel = log["runs"]["cold"], log["runs"]["concurrent"]
    require(cold["id"] != parallel["id"] and trials["cold"] != trials["concurrent"], "REUSED_TRIAL")
    for mode, run in log["runs"].items():
        sample = trials[mode]
        require(
            pin(run["id"])
            and pin(run["environment"])
            and pin(run["archive"])
            and run["mode"] == mode
            and stamp(run["bytes"])
            and run["bytes"] >= packet["shadow_bytes"]
            and stamp(run["process_ns"])
            and run["clock"] == "UTC_NS"
            and set(run["trace"]) == set(sample)
            and all(
                run["trace"][phase] == dict(run=run["id"], points=points)
                for phase, points in sample.items()
            ),
            "TRACE",
        )
        commit = sample["shadow_commit"]
        finish = sample["shadow_finish"]
        require(
            run["process_ns"] <= min(commit["started"], sample["dispatch"]["selection"])
            and commit["witness"] < finish["scheduled_end"]
            and finish["scheduled_end"] - commit["started"] == run["duration_ns"]
            and stamp(run["duration_ns"]),
            "SESSION",
        )
        if mode == "cold":
            require(
                run["cold_reader"] is True
                and type(run["prior_reads"]) is int
                and run["prior_reads"] == 0,
                "COLD",
            )
        else:
            peer = run["parallel"]
            require(
                pin(peer["id"])
                and peer["id"] not in (run["id"], cold["id"])
                and stamp(peer["start_ns"])
                and stamp(peer["end_ns"])
                and peer["start_ns"]
                <= finish["scheduled_end"]
                < finish["reviewed"]
                <= peer["end_ns"]
                <= packet["known_ns"],
                "CONCURRENCY",
            )


def quote(d, p, task, session, kind, when):
    """Join the exact accepted sequence item, writer's raw GET and external finality."""
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
    from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        swap_queries_v1,
    )

    require(
        kind in ("start", "target")
        and Path(session).name == session
        and session not in ("", ".", ".."),
        "SESSION",
    )
    root = d.receiver / session
    evidence = shadow_evidence(root, 4)
    limit = p["originals"]["shadow_bytes"]
    cfg = market.decode(origin.bounded(root / "slot-gebunden.json", p["originals"]["packet_bytes"]))
    slot = read_ranked_run_slot_v1(cfg)
    native = p["request"]["instrument"]
    typ = slot.instrument.instrument_type
    require(
        cfg["session_id"] == session
        and cfg["lane"] == "LANE_4"
        and slot.selection.venue_native_id == cfg["native_instrument_id"] == native
        and typ in ("FUTURES", "SWAP"),
        "ASSIGNMENT",
    )
    basis = origin.fetch(d, p, task, "basis")
    at = basis["prediction"]["body"]["target_ns"]
    if kind == "start":
        at -= basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * 10**9
    require(stamp(at) and at % 1000000 == 0 and task["start_ns"] <= at < task["end_ns"], "TICK")
    confirmation = document(d, p, task, kind, session, when)
    meta = confirmation["data"]
    path, query = swap_queries_v1(native, slot.instrument.base_currency, instrument_type=typ)[
        "mark"
    ]
    for row in origin.lines(evidence / "market_data_sequence.jsonl", limit):
        if origin.signal.ns(row["event_ts_unix"]) == at:
            break
    else:
        raise NoExactTick("Waiting for exact mark")
    info = row["swap_public_facts"]
    blocker = info["decision_blocker"]
    relative = Path(info["relative_receipt"])
    require(
        not relative.is_absolute()
        and ".." not in relative.parts
        and relative.name == "receipts.json"
        and relative.parts[:2] == ("swap-public-facts", session)
        and (blocker is None or (typ == "SWAP" and blocker == FUNDING_BLOCKER))
        and row["mark_price_endpoint"] == path
        and row["mark_price_field"] == "markPx"
        and row["venue_instrument_id"] == native
        and row["canonical_instrument_id"] == cfg["canonical_instrument_id"],
        "SEQUENCE",
    )
    file = evidence.parent / relative
    receipt = market.decode(origin.bounded(file, limit))["mark"]
    raw = origin.bounded(file.with_name("mark.json"), p["originals"]["packet_bytes"])
    h = sha256(raw).hexdigest()
    known = confirmation["known_ns"]
    require(
        receipt["path"] == path
        and receipt["query"] == query
        and receipt["sha256"] == info["source_sha256"]["mark"] == h
        and at
        <= origin.signal.ns(receipt["received_at_unix"])
        == origin.signal.ns(row["mark_receive_ts_unix"])
        <= known
        and meta["body_sha256"] == h
        and meta["receipt"] == digest(receipt)
        and meta["sequence"] == row["sequence"]
        and meta["meaning"] == "OKX_RETURN_TIME_MS"
        and meta["final"] is True
        and meta["historical_reuse"] is False
        and meta["method"] == "GET"
        and meta["status"] == 200
        and meta["authenticated"] is False,
        "RECEIPT",
    )
    result = dict(
        endpoint=path,
        query=query,
        method="GET",
        http_status=200,
        auth_header_sent=False,
        historical_reuse=False,
        final=True,
        response=raw.decode(),
        body_sha256=h,
        known_ns=known,
        valid_until_ns=meta["valid_until_ns"],
        source=digest(confirmation),
        sequence=digest(row),
    )
    price = origin.price(result, native, at, instrument_type=typ)
    require(origin.signal.number(price) == origin.Decimal(str(row["mark_px"])), "PRICE")
    # A legitimate business veto is not a usable price. Validate the entire
    # source first so the veto cannot hide a corrupt or contradictory mark.
    if blocker is not None:
        raise FundingOutsideWindow()
    return result


def missing(d, p, task, ctx, now):
    session = ctx["selection"]["body"]["session"]
    try:
        for kind in ("start", "target", "protection"):
            try:
                row = origin.fetch(d, p, task, kind, session)
            except FileNotFoundError:
                return kind.upper() + "_MISSING"
            if kind == "start":
                try:
                    receipt(d, p, task, ctx, row, now)
                except FileNotFoundError:
                    return "START_RECEIPT_MISSING"
        return "OUTCOME_UNCONFIRMED"
    except (OSError, ValueError, TypeError, KeyError):
        return "OUTCOME_UNVERIFIED"


def gap(d, p, task, ctx, now):
    """Diagnose missing delivery without publishing or accepting a late mark."""
    reason = missing(d, p, task, ctx, now)
    result = dict(receipt=reason)
    if reason not in ("START_MISSING", "TARGET_MISSING", "START_RECEIPT_MISSING"):
        return result
    session = ctx["selection"]["body"]["session"]
    kind = "target" if reason == "TARGET_MISSING" else "start"
    address_key = address(p, task, kind, session)
    proof = dict(
        schema="study.gap.v2", kind=kind, address=address_key, checked_ns=now, cause="UNKNOWN"
    )
    try:
        try:
            src = document(d, p, task, kind, session, now)
        except NoExactTick:
            raise
        except FileNotFoundError:
            if reason == "START_RECEIPT_MISSING":
                proof["cause"] = "RECEIPT_MISSING"
            elif not (d.owner / "measurements" / (address_key + ".json")).exists():
                proof["cause"] = "SOURCE_MISSING"
                if policy(p)["schema"] == supplier.VERSION:
                    # Only a successfully read sequence can substantiate this diagnosis.
                    supplier.reconstruct(d, p, task, kind, session, address_key, now)
        else:
            proof.update(source=digest(src), known_ns=src["known_ns"])
            if reason == "START_RECEIPT_MISSING":
                proof["cause"] = "RECEIPT_MISSING"
            else:
                quote(d, p, task, session, kind, now)
                limit = (
                    ctx["commit"]["body"]["record"]["body"]["target_ns"]
                    if kind == "start"
                    else task["end_ns"]
                )
                if src["known_ns"] + policy(p)["uncertainty_ns"] >= limit:
                    proof["cause"] = "SOURCE_LATE"
    except FundingOutsideWindow as exc:
        result["decision_blocker"] = proof["cause"] = str(exc)
    except NoExactTick:
        proof["cause"] = "NO_EXACT_TICK_IN_SEQUENCE"
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, LookupError, ArithmeticError):
        result["receipt"] = "OUTCOME_UNVERIFIED"
    result["diagnosis"] = proof
    return result


def same_mark(d, p, task, session, kind, record):
    value = quote(d, p, task, session, kind, record["published_ns"])
    require(encode(record) == encode(dict(value, published_ns=record["published_ns"])), "CHANGED")


def receipt(d, p, task, ctx, first, now, sign=None):
    """Read or publish a timed reviewer receipt, then attest its durable readback."""
    from . import double_play_study_peer_v1 as peer

    session = ctx["selection"]["body"]["session"]
    commit = ctx["commit"]["body"]["record"]
    target = commit["body"]["target_ns"]
    guard = policy(p)["uncertainty_ns"]
    require(
        first["known_ns"] <= first["published_ns"] <= now
        and first["published_ns"] + guard < target,
        "LATE",
    )
    scope = dict(
        schema=VERSION,
        study=digest(p),
        trust=d.identity,
        block=task["block"],
        window=digest(task["window"]),
        session=session,
        selection=ctx["selection"]["sha256"],
        record=commit["sha256"],
        start=digest(first),
        target_ns=target,
        authority="NONE",
    )
    lower = first["published_ns"]
    require(stamp(lower) and stamp(now) and stamp(target), "CLOCK")
    for stage in ("received", "durable"):
        key = digest([stage, scope])
        row = d.get(
            "witnesses", key, optional=sign is not None, max_bytes=p["originals"]["packet_bytes"]
        )
        if row is None:
            at = registration.time_ns()
            require(max(lower, now) <= at and at + guard < target, "LATE")
            row = dict(scope, stage=stage, at_ns=at)
            packet = d.wrap("witnesses", key, row, sign)
            before = registration.time_ns()
            require(at <= before and before + guard < target, "LATE")
            peer.publish(d.owner / "witnesses", key, packet)
            require(d.get("witnesses", key) == row, "READBACK")
            now = registration.time_ns()
            require(before <= now and (stage == "durable" or now + guard < target), "LATE")
        at = row["at_ns"]
        require(
            row == dict(scope, stage=stage, at_ns=at)
            and stamp(at)
            and lower <= at <= now
            and at + guard < target,
            "WITNESS",
        )
        lower = at
        scope = dict(scope, previous=digest(row))
    return digest(row)


def publish_input(d, p, task, kind, session, data, sign):
    """External source entry. The assessor cannot sign its own upstream facts."""
    from . import double_play_study_peer_v1 as peer

    key = address(p, task, kind, session)
    path = d.owner / "measurements" / (key + ".json")
    now = registration.time_ns()
    if path.exists():
        require(
            encode(document(d, p, task, kind, session, now)["data"]) == encode(data), "CONFLICT"
        )
        return key
    body = dict(
        schema=policy(p)["schema"],
        address=key,
        trust=d.identity,
        known_ns=now,
        data=data,
        authority="NONE",
    )
    if body["schema"] == supplier.VERSION:
        expected, proofs = supplier.reconstruct(d, p, task, kind, session, key, now)
        require(encode(data) == encode(expected), "PROOFS")
        body["proofs"] = proofs
    packet = sign(body)
    require(
        _verify(packet, policy(p)["source_key"]) == body
        and policy(p)["source_key"] not in d.keys.values()
        and len(encode(packet)) <= p["originals"]["packet_bytes"],
        "INPUT",
    )
    peer.publish(path.parent, key, packet)
    require(document(d, p, task, kind, session, registration.time_ns()) == body, "READBACK")
    return key


def phase_value(d, p, head, window, regime, at):
    # The independent classifier owns the policy. Keep the actual evidence, not
    # caller-selected hashes or an inference from the observed P&L.
    task = dict(slot=None, block=p["request"]["windows"].index(window), window=window)
    src = document(d, p, task, "phase", head, at)
    data = src["data"]
    require(
        data["rule"] == p["rule"]
        and data["regime"] == regime
        and regime in p["request"]["regimes"]
        and data["instrument"] == p["request"]["instrument"]
        and window["start_ns"]
        <= data["from_ns"]
        <= data["through_ns"]
        <= src["known_ns"]
        <= at
        < window["end_ns"]
        and stamp(data["from_ns"])
        and stamp(data["through_ns"]),
        "PHASE_TIME",
    )
    value = dict(
        head=head,
        study=digest(p),
        reviewer=p["reviewer"],
        rule=p["rule"],
        regime=regime,
        window=window,
        at_ns=at,
        source=digest(src),
    )
    for field, result in (
        ("phase", "risk"),
        ("stationarity_basis", "stationarity"),
        ("dependence_basis", "independent"),
    ):
        evidence = data[field]
        require(
            evidence["result"] in ("PASS", "FAIL")
            and pin(evidence["method"])
            and isinstance(evidence["observations"], list)
            and evidence["observations"],
            "BASIS",
        )
        for item in evidence["observations"]:
            require(
                stamp(item["event_ns"])
                and stamp(item["known_ns"])
                and data["from_ns"] <= item["event_ns"] <= data["through_ns"]
                and item["event_ns"] <= item["known_ns"] <= src["known_ns"]
                and item["value"] is not None,
                "PHASE_INPUT",
            )
        value[field] = digest(evidence)
        value[result] = evidence["result"]
    return value


def verify_phase(d, p, head, phase):
    if active(p):
        require(
            encode(phase)
            == encode(phase_value(d, p, head, phase["window"], phase["regime"], phase["at_ns"])),
            "PHASE",
        )


def verify_origin(d, p, task, session, kind, row):
    source = document(d, p, task, kind, session, row["known_ns"])
    data = source["data"]
    require(row["upstream"] == digest(source), "SOURCE_CHANGED")
    if kind == "basis":
        require(row["order"] == data["order"] and row["group"] == data["group"], "ORDER")
        if task["slot"] == 4:
            require(
                row["prediction"]["body"]["target_ns"] == data["target_ns"]
                and row["model"] == data["model"]
                and row["development"] == data["development"],
                "MODEL",
            )
        else:
            require(
                row["regime"] == data["regime"] and row["protection"]["actions"] == data["actions"],
                "MANDATE",
            )
    elif kind == "decision":
        require(row["observation"]["body"] == data, "OBSERVATION")
    else:
        require(
            row["decision"] == data["decision"]
            and row["reference"] == data["reference"]
            and data["reference"]["independent"] is True
            and stamp(data["reference"]["known"])
            and data["reference"]["known"] <= source["known_ns"],
            "PROTECTION",
        )
