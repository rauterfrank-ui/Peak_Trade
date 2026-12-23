"""Reconstruct measurement inputs from independently signed facts and host originals."""

from hashlib import sha256
from pathlib import Path

from src.ops.filegate_recovery_authority_v1 import _verify
from .double_play_comparison_lock_v1 import digest, encode, sealed, stamp, pin
from . import double_play_study_provenance_v3 as v
from . import double_play_study_market_v2 as market

VERSION = "study.measurement.v2"
PARTNERS = {"benchmark", "design", "forecast", "guard", "safety", "finality", "classification"}


def require(ok):
    if not ok:
        raise ValueError("STUDY_SUPPLIER_ORIGINAL")


def scope(d, p, address, name):
    return dict(
        schema=VERSION,
        trust=d.identity,
        study=digest(p),
        address=address,
        instrument=p["request"]["instrument"],
        component=name,
        authority="NONE",
    )


def partners(d, spec):
    keys = spec["partners"]
    require(
        set(keys) == PARTNERS
        and len(set(keys.values())) == len(keys)
        and all(
            pin(key) and key not in d.keys.values() and key != spec["source_key"]
            for key in keys.values()
        )
    )
    return keys


def fact(d, p, address, name, partner, now, proofs):
    spec = p["originals"]["measurement"]
    keys = partners(d, spec)
    expected = scope(d, p, address, name)
    path = d.owner / "measurements" / (digest(expected) + ".json")
    raw = v.bounded(path, p["originals"]["packet_bytes"])
    packet = market.decode(raw)
    require(encode(packet) == raw)
    body = _verify(packet, keys[partner])
    known = body["known_ns"]
    if stamp(known) and known > now:
        from .double_play_study_measurement_v1 import LaterSource

        raise LaterSource(known)
    require(
        stamp(known)
        and known <= now
        and body == dict(expected, known_ns=known, value=body["value"])
    )
    proofs[name] = digest(body)
    return body["value"]


def first_exit(root, limit, session):
    for line in v.lines(root / "ddo_ledger_v0.jsonl", limit):
        row = line["payload"]
        if (
            row.get("schema_name") == "double_play_entry_exit_observation"
            and (row.get("producer_canonical_payload") or {}).get("decision_outcome") == "exit"
        ):
            ref = row["decision_event_ref"]
            return ref, v.capture(root, ref, limit, session)
    raise FileNotFoundError("Waiting for first exit")


def decision(d, p, task, session, read, now):
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    limit = p["originals"]["shadow_bytes"]
    root = shadow_evidence(d.receiver / session, 4)
    cfg = market.decode(
        v.bounded(d.receiver / session / "slot-gebunden.json", p["originals"]["packet_bytes"])
    )
    ref, (timing, row, source, _) = first_exit(root, limit, session)
    terms = read("comparison", "design")
    forecast = read("forecast", "forecast")
    response = read("response", "guard")
    order = v.fetch(d, p, task, "basis")
    native = p["request"]["instrument"]
    target = order["prediction"]["body"]["target_ns"]
    horizon = order["order"]["body"]["pair"]["compatibility"]["horizon_seconds"]
    cutoff = target - horizon * 10**9
    require(
        terms["decision"] == ref
        and v.signal.ns(terms["fill_cutoff"]) == cutoff
        and response["key"] == digest([order["order"]["sha256"], session, ref])
    )
    packet = dict(
        session=session,
        decision=ref,
        instrument=native,
        currency=terms["currency"],
        observed=timing["decision_cycle_ts_unix"],
        funding_deadline=terms["funding_deadline"],
    )
    require(forecast is None or forecast["packet"] == v.lock.owner.digest(packet))
    rel = Path(row["swap_public_facts"]["relative_receipt"])
    require(not rel.is_absolute() and ".." not in rel.parts and rel.name == "receipts.json")
    book = market.decode(v.bounded((root.parent / rel).with_name("book.json"), limit))["data"][0]
    depth = {side: [[px, qty] for px, qty, *_ in book[side]] for side in ("asks", "bids")}
    observed = dict(
        decision=ref,
        instrument=native,
        mark=str(v.Decimal(str(row["mark_px"])).normalize()),
        source=source,
        mark_ns=v.signal.ns(row["event_ts_unix"]),
        book_ns=int(book["ts"]) * 10**6,
        known_ns=v.signal.ns(timing["decision_input_available_ts_unix"]),
        expires_ns=cutoff,
        book=dict(depth, old=terms["old"], target=terms["target"], unit="NATIVE_CONTRACTS"),
    )
    value = dict(
        case=dict(
            packet=packet,
            status=terms["status"],
            divergence=terms["divergence"],
            fill_cutoff=terms["fill_cutoff"],
        ),
        market=observed,
        forecast=forecast,
        response=response,
    )
    v.decision(root, cfg, sealed(value), task["start_ns"], now, limit)
    return value


def reconstruct(d, p, task, kind, session, address, now):
    proofs = {}

    def read(name, partner):
        return fact(d, p, address, name, partner, now, proofs)

    if kind == "basis":
        data = dict(order=read("order", "design"), group=read("group", "design"))
        names = (
            ("development", "model", "target_ns") if task["slot"] == 4 else ("regime", "actions")
        )
        data.update({k: read(k, "design") for k in names})
        if task["slot"] == 4:
            horizon = data["order"]["body"]["pair"]["compatibility"]["horizon_seconds"]
            require(
                stamp(data["target_ns"])
                and data["target_ns"] % 10**6 == 0
                and task["start_ns"]
                <= data["target_ns"] - horizon * 10**9
                < data["target_ns"]
                < task["end_ns"]
            )
    elif kind == "phase":
        data = read("classification", "classification")
        require(set(data) == {"rule", "regime", "instrument", "from_ns", "through_ns"})
        for k in ("phase", "stationarity_basis", "dependence_basis"):
            evidence = read(k, "classification")
            require(evidence["method"] == p["originals"]["measurement"]["methods"][k])
            data = dict(data, **{k: evidence})
    else:
        require(Path(session).name == session and session not in ("", ".", ".."))
        if kind == "decision":
            data = decision(d, p, task, session, read, now)
        elif kind == "protection":
            from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

            root = shadow_evidence(d.receiver / session, 4)
            ref, _ = first_exit(root, p["originals"]["shadow_bytes"], session)
            reference = read("reference", "safety")
            basis = v.fetch(d, p, task, "basis")
            require(
                reference["independent"] is True
                and reference["known"] <= now
                and reference["key"] == digest([basis["order"]["sha256"], session, ref])
            )
            data = dict(decision=ref, reference=reference)
        else:
            from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

            root = shadow_evidence(d.receiver / session, 4)
            basis = v.fetch(d, p, task, "basis")
            at = basis["prediction"]["body"]["target_ns"]
            if kind == "start":
                at -= basis["order"]["body"]["pair"]["compatibility"]["horizon_seconds"] * 10**9
            for row in v.lines(root / "market_data_sequence.jsonl", p["originals"]["shadow_bytes"]):
                if v.signal.ns(row["event_ts_unix"]) == at:
                    break
            else:
                from .double_play_study_measurement_v1 import NoExactTick

                raise NoExactTick("Waiting for exact mark")
            rel = Path(row["swap_public_facts"]["relative_receipt"])
            require(
                not rel.is_absolute()
                and ".." not in rel.parts
                and rel.name == "receipts.json"
                and rel.parts[:2] == ("swap-public-facts", session)
            )
            file = root.parent / rel
            receipt = market.decode(v.bounded(file, p["originals"]["shadow_bytes"]))["mark"]
            raw = v.bounded(file.with_name("mark.json"), p["originals"]["packet_bytes"])
            att = read("finality", "finality")
            require(
                att["method_id"] == p["originals"]["measurement"]["methods"]["finality"]
                and att["body_sha256"] == sha256(raw).hexdigest() == receipt["sha256"]
                and att["receipt"] == digest(receipt)
                and att["event_ns"] == at
                and att["final"] is True
                and att["historical_reuse"] is False
                and att["authenticated"] is False
                and att["method"] == "GET"
                and att["status"] == 200
                and att["meaning"] == "OKX_RETURN_TIME_MS"
                and now <= att["valid_until_ns"]
            )
            data = dict(att, sequence=row["sequence"])
    return data, proofs


def load_runs(d, spec, refs, revision, timeout_ns, shadow_bytes, packet_bytes, when):
    """Fold original per-boundary event streams. A signed aggregate alone is insufficient."""
    from . import double_play_study_timing_v1 as timing

    public = partners(d, spec)["benchmark"]
    require(
        pin(public)
        and public not in d.keys.values()
        and public != spec["source_key"]
        and set(refs) == {"cold", "concurrent"}
    )
    samples, runs = {}, {}
    for mode, key in refs.items():
        require(pin(key))
        raw = v.bounded(d.owner / "measurements" / (key + ".json"), packet_bytes)
        packet = market.decode(raw)
        body = _verify(packet, public)
        require(
            encode(packet) == raw
            and digest(body) == key
            and body["schema"] == "study.load.events.v1"
            and body["authority"] == "NONE"
            and body["trust"] == d.identity
            and body["revision"] == revision
            and body["timeout_ns"] == timeout_ns
            and body["mode"] == mode
            and body["bytes"] >= shadow_bytes
            and stamp(body["known_ns"])
            and body["known_ns"] <= when
        )
        trial = {phase: {} for phase in timing.PHASES}
        for event in body["events"]:
            name = event["phase"]
            field = event["boundary"]
            at = event["at_ns"]
            require(
                field in timing.PHASES[name]
                and field not in trial[name]
                and stamp(at)
                and body["process_ns"] <= at <= body["known_ns"]
                and event["run"] == body["id"]
            )
            trial[name][field] = at
        samples[mode] = trial
        run = {
            k: body[k]
            for k in ("id", "mode", "environment", "archive", "clock", "bytes", "process_ns")
        }
        run["duration_ns"] = (
            trial["shadow_finish"]["scheduled_end"] - trial["shadow_commit"]["started"]
        )
        run["trace"] = {k: dict(run=run["id"], points=points) for k, points in trial.items()}
        if mode == "cold":
            run.update(cold_reader=body["cold_reader"], prior_reads=body["prior_reads"])
        else:
            require(body["parallel"]["end_ns"] <= body["known_ns"])
            run.update(parallel=body["parallel"])
        runs[mode] = run
    timing.spans(samples)
    return runs, samples
