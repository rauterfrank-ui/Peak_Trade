"""Replay a recorded public Paper mark reference with contemporaneous REST captures.

Writes one JSON line per archived mark to stdout. Does not start a trading session.
Run with scripts/pt -m scripts.ops.replay_paper_public_marks_v1.
"""

import argparse
import json
from collections import deque
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from scripts.ops.paper_replay_reversal_v1 import ArchivedPaperReversal, replay_switch_id
from scripts.ops.paper_replay_double_play_v1 import PaperReplayDoublePlay
from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1
from scripts.ops.measure_nonlive_mark_path_v1 import reference_identity
from scripts.ops.run_zkp_lane1_paper_v1 import REPO, _read_paper_slot
from src.ops.bounded_peaktrade_system_composition_v1.paper_public_mark_input_v1 import (
    PaperPublicMarkInputV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
    bind_replay_candle_pair_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.ws_binding_v1 import (
    load_ratified_eea_public_ws_binding_v1,
)


def _read_receipt(folder, name, metadata):
    body = (folder / (name + ".json")).read_bytes()
    if sha256(body).hexdigest() != metadata["body_sha256"]:
        raise ValueError(f"PAPER_WS_CONTEXT_DIGEST_MISMATCH:{name}")
    return FreshPretradeGetTransportResultV1(
        payload=json.loads(body), **{k: v for k, v in metadata.items() if k != "file"}
    )


def read_context(folder, *, record, slot, policy):
    receipts = json.loads((folder / "receipts.json").read_bytes())
    inputs = {
        name: _read_receipt(folder, name, receipts[name])
        for name in zkp_public_queries_v1(policy.adv_days, slot=slot)
    }
    return bind_zkp_paper_market_v1(
        inputs, slot=slot, policy=policy, observed_unix=record["end_wall_ns"] / 1_000_000_000
    )


def _compare_pending_capture(folder, previous, row, ingress, fact, envelope):
    """Compare only contemporaneous non-mark sources. Preserve the baseline result."""
    manifest = folder / "receipts.json"
    if not manifest.is_file():
        return None
    metadata = json.loads(manifest.read_bytes())
    names = zkp_public_queries_v1(previous.policy.adv_days, slot=previous.slot)
    del names["mark"]
    # Archive receipts carry microseconds; floor the cutoff to that precision.
    sec, ns = divmod(row["received_ns"], 1_000_000_000)
    cutoff = datetime.fromtimestamp(sec, timezone.utc).replace(microsecond=ns // 1000)
    for name in names:
        if name not in metadata:
            return None
        acquired = datetime.fromisoformat(metadata[name]["acquired_at_utc"].replace("Z", "+00:00"))
        if acquired.utcoffset() is None:
            raise ValueError("PAPER_WS_CONTEXT_TIMEZONE_REQUIRED")
        if acquired > cutoff:
            return None
    inputs = {name: _read_receipt(folder, name, metadata[name]) for name in names}
    inputs["mark"] = previous.source_observations["mark"]
    now = row["received_ns"] / 1_000_000_000
    checked = {}
    reason = None
    try:
        context = bind_zkp_paper_market_v1(
            inputs, slot=previous.slot, policy=previous.policy, observed_unix=now
        )
        ingress.check_context(fact, envelope, context=context, now=now, record_input=checked.update)
    except ValueError as exc:
        reason = str(exc)
    return dict(paper_input=checked or None, reason=reason, mark_clock_admitted=reason is None)


class _ReplayReceipts:
    """Expose each REST source on receipt, and both candles together on the later receipt."""

    def __init__(self, archive, captures, names):
        self.archive = archive
        self.captures = iter(captures)
        self.next_capture = next(self.captures, None)
        self.pending = deque()
        self.latest = {}
        self.names = set(names)

    def at(self, row):
        while self.next_capture and self.next_capture["start_mono_ns"] <= row["received_mono_ns"]:
            record = self.next_capture
            folder = self.archive / "public-rest" / str(record["i"])
            manifest = folder / "receipts.json"
            if manifest.exists():
                metadata = json.loads(manifest.read_bytes())
                times = {}
                for name in self.names.intersection(metadata):
                    stamp = datetime.fromisoformat(
                        metadata[name]["acquired_at_utc"].replace("Z", "+00:00")
                    )
                    if stamp.utcoffset() is None:
                        raise ValueError("PAPER_WS_CONTEXT_TIMEZONE_REQUIRED")
                    times[name] = stamp
                candles = {"trade-candles", "mark-candles"}
                if candles <= times.keys():
                    pair_time = max(times[name] for name in candles)
                    for name in candles:
                        times[name] = pair_time
                else:
                    for name in candles:
                        times.pop(name, None)
                self.pending.extend(
                    (stamp, record["i"], name, folder, metadata[name])
                    for name, stamp in times.items()
                )
                self.pending = deque(sorted(self.pending))
            self.next_capture = next(self.captures, None)
        sec, ns = divmod(row["received_ns"], 1_000_000_000)
        now = datetime.fromtimestamp(sec, timezone.utc).replace(microsecond=ns // 1000)
        while self.pending and self.pending[0][0] <= now:
            _, _, name, folder, metadata = self.pending.popleft()
            self.latest[name] = _read_receipt(folder, name, metadata)
        return self.latest


def replay(archive, slot_config, *, compare_pending=False, position_archive=None):
    slot = _read_paper_slot(slot_config)
    identity = reference_identity(SimpleNamespace(slot_config=slot_config, demo_bound=None))
    with (archive / "public-ws.jsonl").open() as stream:
        header = json.loads(next(stream))
        if (
            identity["mode"] != "PAPER"
            or header["kind"] != "start"
            or header["schema"] != "nonlive_mark_reference.v1"
            or header["endpoint"] != load_ratified_eea_public_ws_binding_v1().ws_base_url
            or any(header[k] != v for k, v in identity.items())
        ):
            raise ValueError("PAPER_WS_REFERENCE_BINDING_MISMATCH")
        ingress = PaperPublicMarkInputV1(
            slot=slot, session=identity["session"], binding_digest=identity["binding_digest"]
        )
        policy = load_paper_liquidity_policy_v1(REPO)
        captures = [
            json.loads(line) for line in (archive / "public-rest.jsonl").read_text().splitlines()
        ]
        for i, record in enumerate(captures):
            if (
                record["i"] != i + 1
                or record["start_mono_ns"] > record["end_mono_ns"]
                or (i and captures[i - 1]["end_mono_ns"] > record["start_mono_ns"])
            ):
                raise ValueError("PAPER_WS_CONTEXT_TIMELINE_INVALID")
        receipts = _ReplayReceipts(
            archive, captures, zkp_public_queries_v1(policy.adv_days, slot=slot)
        )
        mechanics = PaperReplayDoublePlay(
            read_ranked_run_slot_v1(json.loads(slot_config.read_bytes()))
        )
        if (
            mechanics.bound.instrument_id,
            mechanics.bound.venue_native_id,
            mechanics.bound.selection_integrity_digest,
        ) != (slot.instrument_id, slot.native_id, identity["binding_digest"]):
            raise ValueError("PAPER_REPLAY_SELECTION_MISMATCH")
        orders = (
            ArchivedPaperReversal(position_archive, identity, REPO)
            if position_archive is not None
            else None
        )
        i = 0
        prior_receipt = 0
        context = None
        context_reason = None
        for line in stream:
            row = json.loads(line)
            if row["kind"] == "end":
                if row.get("complete") is not True or stream.read().strip():
                    raise ValueError("PAPER_WS_REFERENCE_INCOMPLETE")
                return
            if row["kind"] == "endpoint_notice":
                continue
            if row["kind"] != "mark" or row["received_mono_ns"] < prior_receipt:
                raise ValueError("PAPER_WS_REFERENCE_ORDER_INVALID")
            prior_receipt = row["received_mono_ns"]
            while i < len(captures) and captures[i]["end_mono_ns"] <= prior_receipt:
                record = captures[i]
                i += 1
                context = None
                context_reason = None
                if record["ok"] is not True:
                    context_reason = record["reason"]
                else:
                    try:
                        context = read_context(
                            archive / "public-rest" / str(i),
                            record=record,
                            slot=slot,
                            policy=policy,
                        )
                    except ValueError as exc:
                        context_reason = str(exc)
            frame = {
                "arg": {"instId": slot.native_id, "channel": "mark-price"},
                "data": [row["raw_row"]],
            }
            ((fact, envelope),) = ingress.receive(frame, received_ns=row["received_ns"])
            if (
                fact.mark_px != row["mark_px"]
                or envelope.event_ts_ms != row["event_ms"]
                or any(
                    getattr(envelope, name) != row[name]
                    for name in ("duplicate", "corrected", "out_of_order")
                )
            ):
                raise ValueError("PAPER_WS_ARCHIVED_EVENT_MISMATCH")
            reason = context_reason
            checked_input = {}
            if reason is None:
                try:
                    ingress.check_context(
                        fact,
                        envelope,
                        context=context,
                        now=row["received_ns"] / 1_000_000_000,
                        record_input=checked_input.update,
                    )
                except ValueError as exc:
                    reason = str(exc)
            result = dict(
                session=identity["session"],
                lane=slot.lane_id,
                instrument=slot.native_id,
                event_ms=envelope.event_ts_ms,
                received_ns=row["received_ns"],
                received_mono_ns=prior_receipt,
                mark_px=fact.mark_px,
                source_sha256=fact.provenance.raw_payload_digest,
                context_index=i or None,
                paper_input=checked_input or None,
                mark_clock_admitted=reason is None,
                reason=reason,
            )
            # This replay consumes the WS fact directly. The original REST mark in
            # the context remains an independent control for the REST source bundle.
            inputs = receipts.at(row)
            result.update(ws_replay_input=None, double_play_decision=None, double_play_reason=None)
            try:
                now = row["received_ns"] / 1_000_000_000
                replay_context = bind_replay_candle_pair_v1(
                    inputs, policy=policy, slot=slot, observed_unix=now
                )
                result["ws_replay_input"] = ingress.checked_ws_input(
                    fact, envelope, context=replay_context, now=now, previous_minute=True
                )
                decision = mechanics.advance(fact, replay_context)
                result["double_play_decision"] = decision
                if decision is None:
                    result["double_play_reason"] = "PAPER_REPLAY_INITIALIZATION"
            except ValueError as exc:
                result["double_play_reason"] = str(exc)
            if (
                result["double_play_decision"]
                and result["double_play_decision"]["switch_condition_met"]
            ):
                decision["decision_id"] = replay_switch_id(fact, replay_context, decision)
                if orders is not None:
                    try:
                        plan, booking = orders.simulate(fact, replay_context, decision)
                        result["paper_reversal"] = plan
                        if booking is not None:
                            result["paper_simulated_booking"] = booking
                    except ValueError as exc:
                        result["paper_reversal"] = dict(status="REVERSAL_BLOCKED", reason=str(exc))
            if compare_pending:
                comparison = None
                if (
                    reason == "ZKP_PAPER_SOURCE_STALE_OR_FUTURE"
                    and context is not None
                    and i < len(captures)
                    and captures[i]["start_mono_ns"] <= prior_receipt
                ):
                    comparison = _compare_pending_capture(
                        archive / "public-rest" / str(i + 1), context, row, ingress, fact, envelope
                    )
                    if comparison is not None:
                        comparison.update(context_capture=i + 1, rest_control_capture=i)
                result["pending_capture_comparison"] = comparison
            yield result
    raise ValueError("PAPER_WS_REFERENCE_INCOMPLETE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--slot-config", required=True, type=Path)
    parser.add_argument(
        "--compare-pending",
        action="store_true",
        help="Compare stale contexts with fully received non-mark sources from the next capture",
    )
    parser.add_argument(
        "--position-archive",
        type=Path,
        help="Sealed Paper session for isolated simulated fills; archive is read-only",
    )
    args = parser.parse_args()
    for result in replay(
        args.archive,
        args.slot_config,
        compare_pending=args.compare_pending,
        position_archive=args.position_archive,
    ):
        print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
