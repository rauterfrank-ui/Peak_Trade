"""The scheduler deadline and heartbeat remain independent of measurement."""

import json
from hashlib import sha256
from math import isfinite
from .wallclock_evidence_v1 import WallclockEvidenceError


def begin(runtime, session, slot, tick, normalized):
    path = runtime.evidence_root / "market_data_sequence.jsonl"
    try:
        with path.open("rb") as stream:
            first = stream.readline()
        row = json.loads(first)
        lane = slot.lane_id
        if not (
            path.resolve() == path
            and path.stat().st_nlink == 1
            and first.endswith(b"\n")
            and lane in ("LANE_1", "LANE_4")
            and session.endswith("-s" + lane[-1])
            and row["sequence"] == tick.sequence
            and row["venue_instrument_id"]
            == normalized.venue_instrument_id
            == slot.selection.venue_native_id
            and row["canonical_instrument_id"] == tick.instrument_id == slot.selection.instrument_id
            and row["event_ts_unix"] == tick.event_ts_unix
            and row["mid_price"] == tick.mid_price
            and isfinite(tick.mid_price)
            and tick.mid_price > 0
        ):
            raise ValueError
        start = dict(
            session=session,
            lane=lane,
            revision=runtime._expected_repository_sha,
            instrument=slot.selection.venue_native_id,
            source=sha256(first).hexdigest(),
            started_at=runtime.clock_wall(),
            mono=runtime.clock_mono(),
            authority="NONE",
        )
        runtime.writer.write_immutable_json("measurement-start.json", start)
        return start
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise WallclockEvidenceError("SHADOW_START_READBACK") from exc


def finish(runtime, start, duration):
    try:
        path = runtime.evidence_root / "measurement-start.json"
        raw = path.read_bytes()
        with (runtime.evidence_root / "market_data_sequence.jsonl").open("rb") as stream:
            if json.loads(raw) != start or sha256(stream.readline()).hexdigest() != start["source"]:
                raise ValueError
        now = runtime.clock_wall()
        hard = runtime.started_wall + duration
        elapsed = min(min(now, hard) - start["started_at"], runtime.clock_mono() - start["mono"])
        if not isfinite(elapsed) or elapsed < 0:
            raise ValueError
        runtime.writer.write_immutable_json(
            "measurement-end.json",
            dict(
                start=sha256(raw).hexdigest(),
                elapsed=elapsed,
                hard_end=hard,
                ended_at=now,
                status="DATA_AUDIT_REQUIRED",
                authority="NONE",
            ),
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise WallclockEvidenceError("SHADOW_END_READBACK") from exc
