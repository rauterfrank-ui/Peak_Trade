"""Non-economic evidence for the first public packet of independent Paper 2/5."""

from datetime import datetime
from hashlib import sha256
import json
from time import time

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

MISMATCH = "ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH"


def clocks(folder, label):
    """Use only the original responses. Exchange events and local receipt times differ."""
    raw = (folder / "receipts.json").read_bytes()
    receipts = json.loads(raw)
    result = {"receipts_sha256": sha256(raw).hexdigest()}
    for key in ("trade-candles", "mark-candles", "mark"):
        record = receipts[key]
        path = folder / (key + ".json")
        if (
            path.resolve() != path
            or record["file"] != str(path)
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


def initial_packet(capture, policy, root, config, *, retry=None):
    folder = root.with_name(root.name + "-inputs")
    try:
        return capture(policy, label=root.name + ":0", output=folder)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        # Never persist raw exceptions, subprocess output, headers or account data.
        code = str(exc)
        reason = (
            code
            if code
            in {
                MISMATCH,
                "ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID",
                "ZKP_PAPER_FINALIZED_TRADE_C1_REQUIRED",
                "PAPER_FUNDING_GENERATION_ENDED",
            }
            else "PAPER_INITIAL_PACKET_REJECTED"
        )
        target = root.with_name(root.name + "-prestart") / "rejection.json"
        require_nonlive_write_paths_v1(target)
        event = diagnosis(root, config, folder, reason, time())
        immutable_json_v1(target, event)
        if reason == MISMATCH and retry is not None and rollover(event):
            return retry(folder, event)
        raise


def rollover(event):
    """Only adjacent, finalized minutes straddling a single publication lag."""
    trade, mark = event["trade-candles_open_ms"], event["mark-candles_open_ms"]
    period = 60_000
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
    from time import monotonic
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
    sleep(driver._next_poll_delay(slot, captured=False, elapsed=0.0))
    _guard(root, admission, deadline)
    # Quarantine the complete rejected capture without editing any receipt.
    # Its original file names remain relative to the original -inputs directory.
    folder.rename(rejected)
    folder.mkdir(mode=0o700)
    try:
        queries = driver.zkp_public_queries_v1(policy.adv_days, slot=slot)
        del queries["funding"]
        transport = driver.FullCoreProductiveReadOnlyGetTransportV1(
            timeout_seconds=6, max_request_count=len(queries)
        )
        with driver.retain_public_paper_sources_v1(folder) as retain:
            retain("funding", original["funding"], raw["funding"])
            driver.collect_public_paper_sources_v1(
                transport, queries=queries, capture_id=label, retain=retain
            )
        _guard(root, admission, deadline)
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
        reason = MISMATCH if str(exc) == MISMATCH else "PAPER_CLOCK_REFRESH_REJECTED"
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
