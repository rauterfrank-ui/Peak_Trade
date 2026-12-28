"""02b. Offline, pinned readback of scheduled N5 ranking and replacement evidence."""

from math import isfinite
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_v1 as start, stunde_null_market_v1 as data
from src.ops.peak_trade_economic_ranking_runtime_v1.score_construction_v1 import (
    build_balanced_movement_scores_v1,
)
from src.ops.peak_trade_ranking_feature_production_v1.producer_v1 import (
    compute_b03_ratified_raw_features_pure_v1,
)

VERSION = "stunde_null_ranking.v1"
MINUTE = 60000


def _require(ok, reason):
    if not ok:
        raise ValueError("RANK_" + reason)


def _window(rows, cut):
    final = [(ts, px) for ts, px in rows if ts + MINUTE <= cut][-61:]
    _require(
        len(final) == 61 and all(ts == cut - (61 - i) * MINUTE for i, (ts, _) in enumerate(final)),
        "COVERAGE",
    )
    features = compute_b03_ratified_raw_features_pure_v1(tuple(px for _, px in final))
    _require(all(v.raw_value is not None and isfinite(v.raw_value) for v in features), "PRICE")
    return tuple(float(v.raw_value) for v in features)


def _series(native, marks, completed):
    rows = {}
    known = 0
    for m in marks:
        if m["confirm"] != "1":
            continue
        ts = int(m["ts_ms"])
        at = data._ns(m["receive_or_capture_timestamp"])
        _require(
            m["venue_native_id"] == native
            and ts > 0
            and ts % MINUTE == 0
            and ts not in rows
            and (ts + MINUTE) * 1000000 <= at <= completed,
            "MARK",
        )
        rows[ts] = m["mark_px"]
        known = max(known, at)
    _require(len(rows) >= 61, "COVERAGE")
    return sorted(rows.items()), known


def _scores(ids, pairs):
    _require(len(ids) == len(set(ids.values())) and set(ids) == set(pairs) and ids, "IDENTITIES")
    return build_balanced_movement_scores_v1(
        identities=ids,
        volatility_raw_by_id={k: v[0] for k, v in pairs.items()},
        amplitude_raw_by_id={k: v[1] for k, v in pairs.items()},
    )


def ranking(*, universe, features, snapshot, bundles, observed_unix, expected_digest):
    """Use the original Cap22 owner. The common close is a separate sensitivity check."""
    from src.ops.productive_futures_ranking_producer_v1.producer_v1 import (
        produce_productive_futures_ranking_v1,
    )

    _require(
        pin(expected_digest)
        and snapshot["integrity_digest"] == expected_digest
        and type(observed_unix) in (float, int)
        and isfinite(observed_unix)
        and observed_unix > 0,
        "PIN",
    )
    actual = produce_productive_futures_ranking_v1(
        universe_snapshot=universe,
        feature_production_snapshot=features,
        repository_sha=universe["repository_sha"],
        producer_observed_at_unix=observed_unix,
    )
    _require(actual.ok and actual.snapshot.to_dict() == snapshot, "CAP22")
    ids = {
        v["canonical_instrument_id"]: v["venue_native_inst_id"]
        for v in universe["instruments"]
        if v["eligibility"] is True
    }
    _require(
        len(ids) == universe["eligible_instrument_count"] == len(features["instruments"])
        and set(ids.values()) == set(bundles),
        "UNIVERSE",
    )
    pairs = {}
    series = {}
    ends = {}
    captures = {}
    quotes = {}
    completed = int(observed_unix * 10**9)
    for f in features["instruments"]:
        cid = f["canonical_instrument_id"]
        native = f["venue_native_id"]
        _require(
            ids.get(cid) == native and cid not in pairs and f["feature_production_ready"] is True,
            "FEATURE",
        )
        bundle = bundles[native]
        bars, known = _series(native, bundle["marks"], completed)
        ticker = bundle["ticker"]
        tick_at = data._ns(ticker["capture_or_receive_timestamp"])
        _require(ticker["venue_native_id"] == native and 0 < tick_at <= completed, "TICKER")
        quotes[cid] = bool(ticker["bid_px"] and ticker["ask_px"])
        ends[cid] = bars[-1][0] + MINUTE
        series[cid] = bars
        captures[cid] = (known, tick_at)
        pairs[cid] = _window(bars, ends[cid])
        _require(
            [str(ts) for ts, _ in bars[-61:]] == f["mark_window_provenance"]["event_timestamps"]
            and pairs[cid] == tuple(v["raw_value"] for v in f["raw_features"]),
            "FEATURE_ORIGIN",
        )
    ordered = _scores(ids, pairs)
    top = snapshot["ranked_candidates"]
    _require(len(top) == 20, "RANKS")
    for pos, (row, stored) in enumerate(zip(ordered[: len(top)], top, strict=True), 1):
        _require(
            stored["rank"] == pos
            and stored["eligibility_status"] == "ELIGIBLE"
            and stored["canonical_instrument_id"] == row.canonical_instrument_id
            and stored["venue_native_id"] == row.venue_native_id
            and stored["total_score"] == row.balanced_movement_score,
            "ORDER",
        )
    cut = min(ends.values())
    control = _scores(ids, {cid: _window(bars, cut) for cid, bars in series.items()})
    alt = {v.canonical_instrument_id: i for i, v in enumerate(control, 1)}
    result = []
    for i, v in enumerate(ordered, 1):
        k = v.canonical_instrument_id
        result.append(
            dict(
                rank=i,
                canonical=k,
                native=ids[k],
                volatility=v.volatility_raw,
                amplitude=v.amplitude_raw,
                score=v.balanced_movement_score,
                end_ms=ends[k],
                mark_received_ns=captures[k][0],
                ticker_received_ns=captures[k][1],
                two_sided=quotes[k],
                control_rank=alt[k],
            )
        )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            register=start.REGISTER,
            revision=universe["repository_sha"],
            universe=universe["snapshot_id"],
            ranking=expected_digest,
            ranking_id=snapshot["ranking_snapshot_id"],
            event_ns=data._ns(snapshot["event_time"]),
            collected_ns=completed,
            features=features["production_digest"],
            input2=features["input2_provenance"],
            control_end_ms=cut,
            candidates=result,
        )
    )


def allocate(ranked, slots, *, rank_pin, selection_pins, run):
    """Scheduled five-rank history only. Topology, dispatch and Cap24 are different facts."""
    from src.ops.single_selected_future_policy_v1.persistence_v1 import (
        validate_selection_bindings_v1,
    )
    from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
    from src.ops.ranked_slot_run_source_v1 import RankedRunSlotV1

    r = read(ranked, rank_pin)
    _require(
        r["schema"] == VERSION
        and r["authority"] == "NONE"
        and r["register"] == start.REGISTER
        and stamp(run)
        and all(stamp(k) for k in (*slots, *selection_pins))
        and set(slots) == set(selection_pins) == set(range(1, 6)),
        "GENERATION",
    )
    _require(
        len({v["native"] for v in r["candidates"][:5]}) == 5
        and len({v["canonical"] for v in r["candidates"][:5]}) == 5,
        "COLLISION",
    )
    result = []
    for pos in range(1, 6):
        item = slots[pos]
        sel = item["selection"]
        target = r["candidates"][pos - 1]
        lane = f"LANE_{pos}"
        _require(
            validate_selection_bindings_v1(sel, expected_repository_sha=r["revision"]).ok
            and sel.integrity_digest == selection_pins[pos]
            and sel.ranking_integrity_digest == r["ranking"]
            and sel.ranking_snapshot_id == r["ranking_id"]
            and sel.selected_rank == target["rank"] == pos
            and sel.instrument_id == target["canonical"]
            and sel.venue_native_id == target["native"]
            and sel.state == "SELECTED_ACTIVE"
            and not sel.open_position_present
            and data._ns(sel.selected_at_wall_time) >= r["collected_ns"],
            "CAP23",
        )
        address = item["assignment"]
        dispatch = item["dispatch"]
        proof = item["binding"]
        if pos == 3:
            _require(address is None and dispatch is None and proof is None, "TOPOLOGY")
            state = "TOPOLOGY_ONLY"
        else:
            _require(
                type(address) is RankedRunSlotV1
                and address.lane_id == lane
                and address.universe_id == r["universe"]
                and address.selection == sel
                and address.instrument.canonical_instrument_id == sel.instrument_id
                and address.instrument.venue_native_inst_id == sel.venue_native_id,
                "ASSIGNMENT",
            )
            state = "NO_DISPATCH"
            if dispatch is not None:
                _require(
                    type(dispatch) in (int, float)
                    and isfinite(dispatch)
                    and dispatch * 10**9 >= data._ns(sel.selected_at_wall_time),
                    "DISPATCH",
                )
                address.require_current_v1(dispatch)
                state = "DISPATCH_ONLY"
            if proof is not None:
                _require(
                    pos in (2, 5)
                    and dispatch is not None
                    and proof["session_id"] == f"scheduled-{run}-s{pos}"
                    and proof["gate"]["ok"] is True
                    and proof["gate"]["hard_stop"] is False,
                    "CAP24",
                )
                address.require_binding_v1(BoundInstrumentV1(**proof["gate"]["bound"]))
                state = "PAPER_BOUND"
        result.append(
            dict(
                slot=pos,
                native=sel.venue_native_id,
                canonical=sel.instrument_id,
                selection=sel.integrity_digest,
                transition=None if address is None else address.transition_id,
                dispatch=dispatch,
                stage=state,
                binding=digest(proof) if proof is not None else None,
                execution="UNPROVEN",
            )
        )
    return sealed(
        dict(
            schema=VERSION,
            register=start.REGISTER,
            authority="NONE",
            run=run,
            rank_pin=rank_pin,
            ranking=r["ranking"],
            slots=result,
        )
    )


def distinct_books(packets, *, pins):
    """Re-reading the same receipt does not create another observation."""
    epochs = {}
    for packet, anchor in zip(packets, pins, strict=True):
        b = read(packet, anchor)
        _require(
            b["schema"] == data.VERSION
            and b["register"] == start.REGISTER
            and b["authority"] == "NONE"
            and b["kind"] == "PAPER"
            and b["channel"] == "book"
            and b["purpose"] == "DEPTH",
            "BOOK",
        )
        source = b["sources"]["book"]
        key = (b["session"], b["native"], source["event_ms"])
        _require(
            source["instrument"] == b["native"]
            and stamp(source["event_ms"])
            and pin(source["raw"])
            and epochs.get(key, source["raw"]) == source["raw"],
            "BOOK_CONFLICT",
        )
        epochs[key] = source["raw"]
    return len(epochs)


def rotation(record, *, bound, episode, execution):
    """Rebuild the original close decision. A close is never a replacement receipt."""
    from src.ops.full_core_live_path_composition_root_v1.current_productive_rotation_close_v1 import (
        verify_pending_rotation_close_v1,
    )

    _require(bound is not None and episode is not None, "IDENTITY")
    proof = verify_pending_rotation_close_v1(record, bound=bound, episode_identity=episode)
    plan = proof["nomination"]
    _require(
        proof["execution_authority_effect"] == "NONE"
        and plan["incumbent"] == bound.instrument_id
        and plan["candidate"] == proof["replacement"]["challenger"],
        "PAIR",
    )
    order = execution.envelope
    _require(
        order.instrument_id == bound.venue_native_id
        and pin(order.envelope_digest)
        and execution.source.quantity_handoff.lane_id == plan["lane_id"],
        "CLOSE",
    )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            register=start.REGISTER,
            stage="CLOSE_ONLY",
            close_ref=order.envelope_digest,
            lane=plan["lane_id"],
            incumbent=plan["incumbent"],
            candidate=plan["candidate"],
            deadline=plan["deadline_unix"],
            review=proof["event_time"],
            close=proof["digest"],
            old_bound=bound.to_dict(),
        )
    )


def successor(path, *, receipt_pin, close, close_pin):
    """Read the bounded ACK and its actual per-lane consumer completions without recovery."""
    from src.ops.current_mf_n5_full_autonomy_productive_runtime_orchestrator_v1 import (
        bounded_slot_post_close_v1 as bounded,
        post_close_continuation_v1 as continuation,
    )

    p = read(close, close_pin)
    record = continuation._read_receipt(path)
    _require(
        p["schema"] == VERSION
        and p["stage"] == "CLOSE_ONLY"
        and p["authority"] == "NONE"
        and p["register"] == start.REGISTER
        and pin(receipt_pin)
        and record["content_digest"] == receipt_pin
        and record["schema"] == bounded.SCHEMA
        and record["phase"] == "ACKED"
        and record["execution_authority_effect"] == "NONE"
        and record["acknowledgement_source"] == "ORIGINAL_N1_CONSUMER_COMPLETION",
        "ACK",
    )
    b = record["binding"]
    lane = p["lane"]
    bounds = record["bound_by_lane"]
    _require(
        b["source_lane_id"] == lane
        and b["old_bound"] == p["old_bound"]
        and record["close_ref"] == p["close_ref"]
        and path.stem == p["close_ref"]
        and b["closed_reservations"]
        and bounds[lane]["ranking_integrity_digest"] == b["ranking"]["integrity_digest"]
        and b["next_observed_unix"] >= p["review"] >= p["deadline"]
        and b["rotation_constraint_v1"]
        == dict(
            reserved_incumbent=p["incumbent"], reserved_challenger=p["candidate"], waiting=False
        )
        and bounds[lane]["instrument_id"] == p["candidate"]
        and p["incumbent"] not in {v["instrument_id"] for v in bounds.values()}
        and len(bounds) == len({v["instrument_id"] for v in bounds.values()}) == 5
        and record["retained_bound_by_lane"] == {k: v for k, v in bounds.items() if k != lane},
        "SUCCESSOR",
    )
    completions = bounded.read_group_completion_v1(record, recover=False)
    _require(
        record["consumed"] == {k: v["consumed"] for k, v in completions.items()}
        and record["consumer_completion_digests"]
        == {k: v["content_digest"] for k, v in completions.items()},
        "CONSUMER",
    )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            register=start.REGISTER,
            stage="BOUND_READBACK",
            close=close_pin,
            receipt=receipt_pin,
            lane=lane,
            consumer=record["consumed"][lane],
        )
    )


def project(raw, generations, *, pins):
    """Attach the historical audit only to the scheduled paths with first case 02b."""
    _require(type(pins) in (tuple, list), "PINS")
    seen = set()
    for packet, anchor in zip(generations, pins, strict=True):
        b = read(packet, anchor)
        _require(
            b["schema"] == VERSION
            and b["register"] == start.REGISTER
            and b["authority"] == "NONE"
            and stamp(b["run"])
            and b["run"] not in seen
            and pin(b["rank_pin"])
            and pin(b["ranking"])
            and [item["slot"] for item in b["slots"]] == [1, 2, 3, 4, 5],
            "AUDIT",
        )
        seen.add(b["run"])
    _require(len(seen) == 5, "COUNT")
    key = digest([VERSION, pins])
    return {
        k: dict(v, check=key if v["first_case"] == "02b" else None)
        for k, v in start.routes(raw).items()
    }
