"""Recheck immutable local evidence without market transport or service registration."""

import json
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest

from scripts.ops.paper_evidence_v1 import calendar, series
from tests.ops.test_paper_evidence_v1 import WallclockEvidenceWriterV1, shadow


def shadow_case(root, lane):
    facts = dict(
        session=f"scheduled-7-s{lane}", slot=lane, revision="a" * 40, dispatch=98, seconds=7200
    )
    write_shadow(root, facts)
    return facts


def write_shadow(root, facts):
    lane = facts["slot"]
    opened = facts["dispatch"] + 2
    clock = iter((opened + 4, 54, opened + 16, 66))
    writer = WallclockEvidenceWriterV1(root)
    ctx = NS(
        evidence_root=root,
        writer=writer,
        started_wall=opened,
        clock_wall=lambda: next(clock),
        clock_mono=lambda: next(clock),
        _expected_repository_sha=facts["revision"],
    )
    slot = NS(
        lane_id=f"LANE_{lane}",
        selection=NS(venue_native_id="SOL-USDT-SWAP", instrument_id="canonical"),
    )
    writer.write_immutable_json(
        "session_manifest.json",
        dict(
            session_id=facts["session"],
            lane_id=slot.lane_id,
            canonical_instrument_id=slot.selection.instrument_id,
            venue_instrument_id=slot.selection.venue_native_id,
        ),
    )
    writer.write_immutable_json(
        "planned_actual_timestamps.json",
        dict(
            started_wall=opened,
            planned_duration_seconds=7200,
            earliest_start=opened - 5,
            expires_at=opened + 7250,
        ),
    )
    for seq, offset in enumerate((3, 6, 8, 10, 12, 14, 14.01), 1):
        stamp = opened + offset
        row = dict(
            sequence=seq,
            venue_instrument_id=slot.selection.venue_native_id,
            canonical_instrument_id=slot.selection.instrument_id,
            receive_ts_unix=stamp,
            event_ts_unix=stamp - 0.1,
            mid_price=10.0,
        )
        writer.append_event("market_data_sequence.jsonl", row)
        if seq == 1:
            tick = NS(
                sequence=seq,
                instrument_id=slot.selection.instrument_id,
                event_ts_unix=row["event_ts_unix"],
                mid_price=row["mid_price"],
            )
            start = shadow.begin(
                ctx,
                facts["session"],
                slot,
                tick,
                NS(venue_instrument_id=slot.selection.venue_native_id),
            )
    shadow.finish(ctx, start, 7200)


@pytest.mark.parametrize("lane", [1, 4])
def test_shadow_bounds(tmp_path, lane):
    facts = shadow_case(tmp_path, lane)
    result = calendar.shadow_window(tmp_path, facts, 10, 3)
    assert result["count"] == 5 and result["max_gap"] == 2
    assert (result["first_received"], result["last_received"], result["after_window"]) == (
        106,
        114,
        1,
    )
    assert (
        result["market_sha256"]
        == sha256((tmp_path / "market_data_sequence.jsonl").read_bytes()).hexdigest()
    )
    assert result["start"] == 104 and result["end"] == 114
    with pytest.raises(ValueError, match="GAP"):
        calendar.shadow_window(tmp_path, facts, 10, 1)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("sequence", 2),
        ("receive_ts_unix", 117),
        ("mid_price", True),
        ("canonical_instrument_id", "different"),
        ("event_ts_unix", False),
    ],
)
def test_shadow_tail_still_needs_valid_origin(tmp_path, field, bad):
    facts = shadow_case(tmp_path, 4)
    path = tmp_path / "market_data_sequence.jsonl"
    rows = path.read_bytes().splitlines(keepends=True)
    rows[-1] = json.dumps(dict(json.loads(rows[-1]), **{field: bad})).encode() + b"\n"
    path.write_bytes(b"".join(rows))
    with pytest.raises(ValueError):
        calendar.shadow_window(tmp_path, facts, 10, 3)


@pytest.mark.parametrize(
    "file,field,bad",
    [
        ("session_manifest", "venue_instrument_id", "other"),
        ("planned_actual_timestamps", "started_wall", 105),
        ("planned_actual_timestamps", "expires_at", 113),
        ("planned_actual_timestamps", "expires_at", 115),
        ("planned_actual_timestamps", "planned_duration_seconds", 7500),
        ("measurement-end", "hard_end", 7301),
        ("measurement-end", "ended_at", float("inf")),
        ("measurement-end", "elapsed", 9.99),
    ],
)
def test_shadow_host_limit(tmp_path, file, field, bad):
    facts = shadow_case(tmp_path, 1)
    path = tmp_path / (file + ".json")
    path.write_text(json.dumps(dict(json.loads(path.read_bytes()), **{field: bad})))
    with pytest.raises(ValueError):
        calendar.shadow_window(tmp_path, facts, 10, 3)


@pytest.mark.parametrize(
    "opened,limit,first,expiry",
    [
        (100, 15, 99, 115),
        (90, 7201, 99, 115),
        (90, 25, False, 115),
        (90, 25, 99, float("nan")),
        (90, float("inf"), 99, 115),
        (90, 25, 101, 115),
    ],
)
def test_invalid_paper_clock(opened, limit, first, expiry):
    with pytest.raises(ValueError, match="WINDOW"):
        series.paper_coverage(
            dict(duration=10, gap=3, expires=expiry, arm="wait", development=None),
            dict(started_at=opened, duration_seconds=limit),
            first,
            dict(wall=100, mono=50),
            110,
            60,
            [100, 103, 106, 109],
        )


@pytest.mark.parametrize(
    "status,review,starts",
    [
        ("EVALUATED", None, False),
        ("EVALUATED", {"id": 1}, True),
        ("ENTRY_DECIDED", {"id": 2}, True),
        ("FIRST_FILL_BOOKED", {"id": 3}, True),
        ("NET_REVERSAL_BOOKED", {"id": 4}, False),
    ],
)
def test_model_requires_eligible_review(status, review, starts):
    result = dict(status=status, entry_review=review)
    assert series.starts_measurement(result, observing=False) is starts
    assert series.starts_measurement(result, observing=True)
