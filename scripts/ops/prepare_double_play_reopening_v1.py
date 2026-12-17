"""Step 10. Authenticate the archived Paper corpus and print an offline assignment only."""

import argparse
import gzip
import json
import re
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import compare_slot_signal_horizon_v1 as archive
from scripts.ops import scheduled_double_play_source_v1 as source
from src.experiments import double_play_reopening_v1 as research
from src.ops.bounded_peaktrade_system_composition_v1.paper_switch_review_v1 import (
    review_pending_switch,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


def _read(path, expected, schema):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("REOPEN_ARCHIVE_DIGEST")
    evidence = json.loads(gzip.decompress(raw))
    if evidence["schema"] != schema:
        raise ValueError("REOPEN_ARCHIVE_SCHEMA")
    return evidence


def _reviews(session, history, points):
    """Repeat the owner's L8-L10 check on the later packet, never on a future book."""
    root = (
        Path.home()
        / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
        / session["session"]
    )
    lane = history["lane"]
    ar = source._Archive(root, lane)
    handoff = source.Slot2PaperDdoHandoff(root, digest(ar.profile), lane)
    context = handoff._context()
    booked, _ = handoff._bookings(context)
    policy = source.pc.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
    opening, _ = source._index(root)
    last = source.read_occupied_scope_mark_snapshot_v1(handoff.ledger_path.parent)
    cache = {}
    state = source._initial(ar, opening, last, len(points), cache)
    checks = {}
    for p, row in zip(points, history["rows"], strict=True):
        if not re.fullmatch(r"[0-9]{20}-[0-9a-f]{64}\.json", row["origin"]) or not re.fullmatch(
            "[0-9a-f]{64}", row["card"]
        ):
            raise ValueError("REOPEN_ORIGIN")
        packet = handoff._read_packet(handoff.directory / "cycles" / row["origin"], context)
        batch = packet["batch"]
        if (
            packet["digest"] != row["packet"]
            or p.decision != row["decision"]
            or batch["decision"] != p.decision
        ):
            raise ValueError("REOPEN_DDO")
        card = root / "instrument-cards" / lane / "versions" / row["card"]
        raw = (card / "source-receipts.json").read_bytes()
        if sha256(raw).hexdigest() != row["receipt_sha256"]:
            raise ValueError("REOPEN_CARD")
        receipts = json.loads(raw)
        trigger = SimpleNamespace(
            slot=ar.slot,
            mark=row["mark"],
            mark_payload=receipts["mark"]["payload"],
            g17_payload=receipts["mark-candles"]["payload"],
            g17_acquired_at=receipts["mark-candles"]["acquired_at_utc"],
        )
        state = source._advance(state, batch, trigger, cache)
        if not p.switched:
            continue
        record = booked[p.decision]
        market = source.pc.read_slot2_reversal_market_v1(
            record["plan"], slot=ar.slot, session=root.name, policy=policy, stamp=p.stamp
        )
        if market.observed_unix != p.observed or market.book != p.book or market.mark != p.mark:
            raise ValueError("REOPEN_PACKET")
        review = None
        if market.source_hashes["mark"] != batch["mark_hash"]:
            review = review_pending_switch(
                state, market, p.episode, "long" if p.old > 0 else "short"
            )
            review.pop("scope")
        checks[p.decision] = dict(
            review=review,
            book=market.source_hashes["book"],
            trigger_mark=batch["mark_hash"],
            execution_mark=market.source_hashes["mark"],
            scope=batch["scope"],
            seal=batch["seal"],
        )
    if state != last or set(checks) != set(booked):
        raise ValueError("REOPEN_INCOMPLETE")
    return checks


def prepare(step07, step08, step09, expected_sha256, verify=None):
    evidence = _read(step09, expected_sha256, "schritt09.paper.1")
    h7, comparison, h8 = evidence["sources"]
    history = _read(step07, h7, "peaktrade.step07.v1")
    turns = _read(step08, h8, "schritt08.paper.1")
    if turns["base"] != h7 or history["legacy"] != comparison or turns["comparisons"] != comparison:
        raise ValueError("REOPEN_PARENT")
    sessions = []
    for s, h, t in zip(evidence["sessions"], history["sessions"], turns["sessions"], strict=True):
        if not re.fullmatch("LANE_[25]", h["lane"]) or not s["session"].endswith(
            "-s" + h["lane"][-1]
        ):
            raise ValueError("REOPEN_LANE")
        if not (
            s["session"] == h["session"] == t["session"]
            and s["revision"] == h["revision"] == t["revision"]
            and s["currency"] == t["currency"]
        ):
            raise ValueError("REOPEN_SESSION")
        symbol, points = archive._capture(s)
        if symbol != t["symbol"]:
            raise ValueError("REOPEN_INSTRUMENT")
        archive.study._validate(points, s)
        checks = _reviews(s, h, points)
        sessions.append(research.screen(s, symbol, points, t["turns"], checks))
    if verify is not None:
        record = json.loads(verify.read_bytes())
        trace = research.read_assignment(
            record, verified_sessions=sessions, archive_sha256=expected_sha256
        )
        return dict(
            sha256=record["sha256"],
            trace_digest=trace.trace_digest,
            status="INPUT_VERIFIED",
            authority="NONE",
        )
    return research.prepare_assignment(sessions, expected_sha256)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True, help="Pre-existing Step 09 archive SHA-256")
    parser.add_argument("--verify", type=Path, help="Reconstruct and check an existing assignment")
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.step07, args.step08, args.step09, args.sha256, args.verify),
            sort_keys=True,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
