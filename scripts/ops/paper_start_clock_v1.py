"""Non-economic evidence for the first public packet of independent Paper 2/5."""

from datetime import datetime, timedelta
from hashlib import sha256
import json
from time import monotonic, time

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

MISMATCH = "ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH"


def clocks(folder, label, *, original=None):
    """Use only the original responses. Exchange events and local receipt times differ."""
    raw = (folder / "receipts.json").read_bytes()
    receipts = json.loads(raw)
    result = {"receipts_sha256": sha256(raw).hexdigest()}
    for key in ("trade-candles", "mark-candles", "mark"):
        record = receipts[key]
        path = folder / (key + ".json")
        if (
            path.resolve() != path
            or record["file"] != str((original or folder) / path.name)
            or record["pretrade_decision_id"] != label + ":" + key
        ):
            raise ValueError("PAPER_CLOCK_FOREIGN_RECEIPT")
        body = path.read_bytes()
        if sha256(body).hexdigest() != record["body_sha256"]:
            raise ValueError("PAPER_CLOCK_CHANGED_BODY")
        rows = json.loads(body)["data"]
        received = datetime.fromisoformat(record["acquired_at_utc"].replace("Z", "+00:00"))
        if received.utcoffset() is None:
            raise ValueError("PAPER_CLOCK_ZONE_REQUIRED")
        result[key + "_received"] = received.timestamp()
        if key == "mark":
            result["mark_event_ms"] = int(rows[0]["ts"])
        else:
            result[key + "_open_ms"] = max(
                (int(row[0]) for row in rows if row[-1] == "1"), default=None
            )
    return result


def diagnosis(root, config, folder, reason, known):
    record = dict(
        schema="paper.initial_market_rejection.v1",
        session=root.name,
        lane=config["lane"],
        instrument=config["canonical_instrument_id"],
        selection=config["n5_source"]["selection_digest"],
        revision=config["n5_source"]["repository_sha"],
        reason=reason,
        known_at=known,
        authority="NONE",
    )
    if reason == MISMATCH:
        record.update(clocks(folder, root.name + ":0"))
    return record


def safe_reason(exc, fallback):
    code = str(exc)
    if code in {
        MISMATCH,
        "ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID",
        "ZKP_PAPER_FINALIZED_TRADE_C1_REQUIRED",
        "PAPER_FUNDING_GENERATION_ENDED",
        "PAPER_CLOCK_NO_TIME_FOR_PACKET",
        "PAPER_CLOCK_WINDOW_CLOSED",
        "PAPER_CLOCK_REGRESSION",
        "PAPER_CLOCK_PAIR_REGRESSED",
        "PAPER_CLOCK_PACKET_EXPIRED",
        "RANKED_SLOT_CAP23_OUTSIDE_SELECTION_WINDOW",
        "SLOT2_OPENING_TERMS_OR_CLOCK",
        "SLOT5_OPENING_TERMS_OR_CLOCK",
        "PAPER_CLOCK_PACKET_CHANGED",
        "PAPER_CLOCK_ALREADY_OBSERVED",
    }:
        return code
    return fallback


def initial_packet(capture, policy, root, config, *, retry=None):
    folder = root.with_name(root.name + "-inputs")
    try:
        return capture(policy, label=root.name + ":0", output=folder)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        # Never persist raw exceptions, subprocess output, headers or account data.
        reason = safe_reason(exc, "PAPER_INITIAL_PACKET_REJECTED")
        target = root.with_name(root.name + "-prestart") / "rejection.json"
        require_nonlive_write_paths_v1(target)
        event = diagnosis(root, config, folder, reason, time())
        immutable_json_v1(target, event)
        if reason == MISMATCH and retry is not None and rollover(event):
            try:
                return retry(folder, event)
            except (ValueError, RuntimeError, OSError, KeyError, TypeError) as failure:
                if not (target.parent / "refresh.json").exists():
                    stopped = target.parent / "stopped.json"
                    require_nonlive_write_paths_v1(stopped)
                    immutable_json_v1(
                        stopped,
                        dict(
                            reason=safe_reason(failure, "PAPER_CLOCK_REFRESH_REJECTED"),
                            known_at=time(),
                            prior=event["receipts_sha256"],
                            authority="NONE",
                        ),
                    )
                raise
        raise


def _period_ms():
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
        MARK_HISTORY_BAR,
    )

    if MARK_HISTORY_BAR != "1m":
        raise ValueError("PAPER_CLOCK_UNSUPPORTED_BAR")
    return int(timedelta(minutes=1).total_seconds() * 1000)


def timing(event, receipts, slot, remaining, now):
    """Estimate one complete reacquisition from the first observed receipt span."""
    import math

    from scripts.ops.run_zkp_lane1_paper_v1 import _next_poll_delay

    period = _period_ms()
    if not rollover(event):
        raise ValueError("PAPER_CLOCK_NO_ROLLOVER")
    arrivals = [
        datetime.fromisoformat(x.acquired_at_utc.replace("Z", "+00:00")) for x in receipts.values()
    ]
    if not arrivals or any(a.utcoffset() is None for a in arrivals):
        raise ValueError("PAPER_CLOCK_ZONE_REQUIRED")
    first, last = min(arrivals).timestamp(), max(arrivals).timestamp()
    # Existing pacing is start-to-start. The first receipt is a conservative
    # lower bound for elapsed acquisition time, not an extra fixed pause.
    pace = _next_poll_delay(slot, captured=False, elapsed=now - first)
    if (
        not all(map(math.isfinite, (now, remaining, pace)))
        or pace < 0
        or not first <= last <= event["known_at"] <= now
    ):
        raise ValueError("PAPER_CLOCK_REGRESSION")
    gap = abs(event["trade-candles_received"] - event["mark-candles_received"])
    if not math.isfinite(gap):
        raise ValueError("PAPER_CLOCK_NONFINITE_GAP")
    # This is an observed gap between local deliveries, not venue latency.
    wait = max(pace, gap)
    span = last - first
    newer = max(event["trade-candles_open_ms"], event["mark-candles_open_ms"])
    next_close = (newer + 2 * period) / 1000
    budget = min(remaining, next_close - now)
    if wait + span >= budget:
        raise ValueError("PAPER_CLOCK_NO_TIME_FOR_PACKET")
    return dict(
        period_ms=period,
        delivery_gap_seconds=gap,
        prior_span_seconds=span,
        pacing_floor_seconds=pace,
        wait_seconds=wait,
        budget_seconds=budget,
        planned_at=now,
        projected_end=now + wait + span,
        next_close=next_close,
    )


def rollover(event):
    """Only adjacent, finalized minutes straddling a single publication lag."""
    trade, mark = event["trade-candles_open_ms"], event["mark-candles_open_ms"]
    period = _period_ms()
    return (
        trade is not None
        and mark is not None
        and trade % period == mark % period == 0
        and abs(trade - mark) == period
        and max(trade, mark) + period <= event["mark_event_ms"] < max(trade, mark) + 2 * period
        and all(
            (event[k + "_open_ms"] + period) / 1000 <= event[k + "_received"] <= event["known_at"]
            for k in ("trade-candles", "mark-candles")
        )
    )


def _guard(root, admission, deadline):
    from scripts.ops.scheduled_test_slots_v1 import host

    if (
        monotonic() >= deadline
        or (root / "STOP").exists()
        or (root.parent.parent / "PAUSE").exists()
    ):
        raise ValueError("PAPER_CLOCK_WINDOW_CLOSED")
    admission.require_current_v1(time())
    host.preflight()


def refresh(folder, event, *, root, config, policy, slot, deadline, admission, funding):
    """Keep the original funding evidence. Refresh public quotes without a second funding request."""
    from time import sleep
    from scripts.ops import run_zkp_lane1_paper_v1 as driver
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        slot2_paper_initial_funding_v1 as two,
        slot5_paper_opening_v1 as five,
    )
    from src.ops.opening_funding_ws_v1 import FundingPush

    owner = two if slot.lane_id == "LANE_2" else five
    if (
        slot.lane_id != config["lane"]
        or config["session_id"] != root.name
        or owner.PIN not in config["paper_account_opening"]
        or slot.delivery_future
    ):
        raise ValueError(MISMATCH)
    label = root.name + ":0"
    evidence = root.with_name(root.name + "-prestart")
    rejected = evidence / "rejected"
    require_nonlive_write_paths_v1(folder, evidence, rejected)
    if rejected.exists() or rejected.is_symlink() or root.exists():
        raise ValueError("PAPER_CLOCK_ALREADY_OBSERVED")
    original, raw, digest = owner._packet(folder, label, slot, policy)
    if digest != event["receipts_sha256"] or {p.name for p in folder.iterdir()} != {
        "receipts.json",
        *(k + ".json" for k in original),
    }:
        raise ValueError("PAPER_CLOCK_PACKET_CHANGED")
    _guard(root, admission, deadline)
    from src.ops.bounded_peaktrade_system_composition_v1.paper_funding_source_v1 import (
        funding_reading,
    )

    plan = timing(event, original, slot, deadline - monotonic(), time())
    reading = funding_reading(original["funding"], raw["funding"])

    def viable(at):
        admission.require_current_v1(at)
        owner.check_terms(reading, at)
        if owner.stale_at(reading, at) or at >= plan["next_close"]:
            raise ValueError("PAPER_CLOCK_PACKET_EXPIRED")

    viable(plan["projected_end"])
    immutable_json_v1(evidence / "timing.json", dict(plan, source=digest, authority="NONE"))
    sleep(plan["wait_seconds"])
    _guard(root, admission, deadline)
    viable(time() + plan["prior_span_seconds"])
    # Quarantine the complete rejected capture without editing any receipt.
    # Its original file names remain relative to the original -inputs directory.
    folder.rename(rejected)
    folder.mkdir(mode=0o700)
    try:
        queries = driver.zkp_public_queries_v1(policy.adv_days, slot=slot)
        del queries["funding"]

        # No request may extend the original window. Recompute the remaining
        # budget before each GET. The driver also enforces its normal I/O cap.
        class Window:
            def __init__(self):
                self.transport = driver.FullCoreProductiveReadOnlyGetTransportV1(
                    timeout_seconds=6, max_request_count=len(queries)
                )

            def get(self, **kwargs):
                now = time()
                viable(now)
                left = min(deadline - monotonic(), plan["next_close"] - now)
                if left <= 0:
                    raise ValueError("PAPER_CLOCK_WINDOW_CLOSED")
                self.transport.timeout_seconds = min(self.transport.timeout_seconds, left)
                self.transport.raw_response_sink_v1 = self.raw_response_sink_v1
                return self.transport.get(**kwargs)

        transport = Window()
        with driver.retain_public_paper_sources_v1(folder) as retain:
            retain("funding", original["funding"], raw["funding"])
            driver.collect_public_paper_sources_v1(
                transport, queries=queries, capture_id=label, retain=retain
            )
        _guard(root, admission, deadline)
        viable(time())
        if isinstance(original["funding"], FundingPush):
            hints = funding.active.hints
            if (
                funding.closed
                or hints.stop.is_set()
                or hints.generation != original["funding"].generation
            ):
                raise ValueError("PAPER_FUNDING_GENERATION_ENDED")
        # A fresh one-shot reader revalidates the original opening, the funding
        # handoff and every new input, just as on cold restart. No grace window.
        market, proof = owner._replay(root, config, slot, policy, time())
        if market.g17_c1_open_unix * 1000 < max(
            event["trade-candles_open_ms"], event["mark-candles_open_ms"]
        ):
            raise ValueError("PAPER_CLOCK_PAIR_REGRESSED")
        _guard(root, admission, deadline)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        reason = safe_reason(exc, "PAPER_CLOCK_REFRESH_REJECTED")
        immutable_json_v1(
            evidence / "refresh.json", diagnosis(root, config, folder, reason, time())
        )
        raise
    immutable_json_v1(
        evidence / "refresh.json",
        dict(
            diagnosis(root, config, folder, "PAIR_VALIDATED", time()),
            **clocks(folder, label),
            prior=event["receipts_sha256"],
            observed_at=proof["observed_unix"],
        ),
    )
    return market
