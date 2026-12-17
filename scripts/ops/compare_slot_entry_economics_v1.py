"""Read a historical Paper market card, without reading the decision or fill."""

import argparse
import json
import re
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from src.experiments.slot_entry_economics_v1 import compare_entry_card_v1
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_market_v1 as market
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    load_paper_liquidity_policy_v1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.instrument_card_stream_v1 import market_values_v1
from src.ops.master_v2_card_precheck_v1 import EntryCardV1
from src.ops.opening_funding_ws_v1 import restore_receipt
from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1


def _read_original(path):
    if path != path.resolve():
        raise ValueError("COMPARISON_SOURCE_REDIRECT")
    return path.read_bytes()


def read_archived_card_v1(directory: Path):
    """Rebuild the observation at publication time, using its original source bytes."""
    directory = directory.absolute()
    if (
        directory != directory.resolve()
        or directory.parent.name != "versions"
        or not re.fullmatch("[0-9a-f]{64}", directory.name)
    ):
        raise ValueError("COMPARISON_CARD_PATH")
    root = directory.parents[1]
    session = root.parent.parent
    record = json.loads(_read_original(directory / "market.json"))
    body = record["body"]
    profile = json.loads(_read_original(session / "paper-profile.json"))
    if (
        canonical_digest_v1(body) != record["sha256"]
        or canonical_digest_v1(dict(body, version=None)) != body["version"]
        or body["version"] != directory.name
        or root.parent.name != "instrument-cards"
        or body["session_id"] != session.name
        or body["source_mode"] != "PAPER"
        or body["status"] != "OBSERVING"
        or body["master_v2"] is not None
        or body["binding"] != profile["instrument_binding"]
        or body["budget"]["original_snapshot"]["entry_budget"] != profile["entry_budget"]
        or Decimal(profile["fee_rate"]) != market.PAPER_FEE_RATE
        or body["budget"]["owner"]
        != "bounded_peaktrade_system_composition_v1.current_paper_slot_capital_v1"
    ):
        raise ValueError("COMPARISON_ORIGINAL_CARD_REQUIRED")
    slot = read_recorded_paper_slot_v1(profile)
    if (
        slot.lane_id != root.name
        or root.name != body["lane_id"]
        or slot.native_id != body["venue_native_id"]
        or slot.instrument_id != body["instrument_id"]
    ):
        raise ValueError("COMPARISON_CARD_IDENTITY")
    receipts = json.loads(_read_original(directory / "source-receipts.json"))
    observations = {}
    bodies = {}
    if set(receipts) != set(body["sources"]) or body.get("funding_selection"):
        raise ValueError("COMPARISON_SOURCE_SET_OR_FUNDING_SELECTION")
    for name, meta in receipts.items():
        key = meta["body_sha256"]
        if not re.fullmatch("[0-9a-f]{64}", key) or body["sources"][name] != {
            k: meta[k] for k in ("body_sha256", "acquired_at_utc", "endpoint")
        }:
            raise ValueError("COMPARISON_RECEIPT_MISMATCH")
        path = root / "sources" / key
        raw = _read_original(path)
        if sha256(raw).hexdigest() != key:
            raise ValueError("COMPARISON_SOURCE_MISMATCH")
        payload = meta.pop("payload")
        source = restore_receipt(name, meta, raw)
        if (
            source.payload != payload
            or body.get("source_capture_ids", {}).get(name, source.pretrade_decision_id)
            != source.pretrade_decision_id
        ):
            raise ValueError("COMPARISON_CAPTURE_MISMATCH")
        observations[name] = source
        bodies[name] = raw
    now = body["observed_unix"]
    snapshot = market.bind_zkp_paper_market_v1(
        observations,
        policy=load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2]),
        observed_unix=now,
        slot=slot,
        original_bodies=bodies,
    )
    if (
        market_values_v1(snapshot) != body["market"]
        or snapshot.native_contract.to_dict() != profile["contract"]
        or snapshot.market_event_unix != body["mark_event_unix"]
        or not now < body["valid_until_unix"]
    ):
        raise ValueError("COMPARISON_MARKET_MISMATCH")
    card = EntryCardV1(BoundInstrumentV1(**body["binding"]), snapshot, body["budget"])
    return card, now


def compare_archived_entry_v1(directory: Path, *, side, quantity_contracts, horizon_minutes):
    directory = directory.absolute()
    card, now = read_archived_card_v1(directory)
    session = directory.parents[3]
    result = compare_entry_card_v1(
        card,
        now=now,
        side=side,
        quantity_contracts=quantity_contracts,
        horizon_minutes=horizon_minutes,
    )
    report = dict(session=session.name, card=directory.name, comparison=result)
    return dict(body=report, sha256=canonical_digest_v1(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--side", choices=("BUY", "SELL"), required=True)
    parser.add_argument("--quantity-contracts", required=True)
    parser.add_argument("--horizon-minutes", type=int, required=True)
    args = parser.parse_args()
    try:
        report = compare_archived_entry_v1(
            args.directory,
            side=args.side,
            quantity_contracts=Decimal(args.quantity_contracts),
            horizon_minutes=args.horizon_minutes,
        )
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
