"""Read-only, no scheduler job, label publication, model promotion or ledger repair."""

import hashlib
import re
import time

from scripts.ops import scheduled_rejection_feedback_v1 as owner
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.slot_entry_followup_v1 import FIELD, _Tracker


def _scan(rows, scope, start, end):
    tracker = _Tracker(scope["mode"], scope["session"])
    outside = []
    ledger = hashlib.sha256()
    for i, row in enumerate(rows, 1):
        ledger.update(bytes.fromhex(owner.digest_v1(row)))
        tracker.restore((row,))
        if FIELD not in row:
            continue
        body = row[FIELD]["body"]
        require(all(body["scope"][k] == v for k, v in scope.items()), "DIAGNOSIS_SCOPE")
        t = body["point"]["observed"]
        if not start <= t <= end:
            outside.append(
                dict(
                    row=i,
                    observed=t,
                    registered=bool(body["registered"]),
                    results=len(body["results"]),
                )
            )
    return ledger.hexdigest(), outside


def diagnose(
    root,
    *,
    revision,
    slot,
    session,
    instrument,
    native,
    selection,
    manifest,
    frozen,
    expected_ledger=None,
):
    """Verify every row before scoring. A single time exception quarantines the series."""
    require(
        root.resolve() == root
        and slot in (1, 2, 4, 5)
        and re.fullmatch("[0-9a-f]{40}", revision)
        and re.fullmatch("[0-9a-f]{64}", selection),
        "DIAGNOSIS_SOURCE",
    )
    lane = f"LANE_{slot}"
    paper = slot in (2, 5)
    mode = "PAPER" if paper else "RANKED_SHADOW"
    scope = dict(session=session, lane=lane, instrument=instrument, native=native, mode=mode)
    read = owner.review._read
    if paper:
        profile = read(root / "paper-profile.json")
        window = read(root / "window.json")
        assignment = read(root / "card-assignment.json")
        close = read(root / "closeout.json")
        b = profile["binding"]
        require(
            manifest == owner.digest_v1([profile, window, assignment, close])
            and profile["repository_sha"] == revision
            and session == root.name == b["session_id"]
            and lane == b["lane_id"]
            and assignment["selection_integrity_digest"] == selection
            and instrument == b["instrument_id"] == assignment["instrument_id"]
            and native == b["venue_native_id"] == assignment["venue_native_id"]
            and close["status"] == "WINDOW_ENDED_BEFORE_FIRST_FILL"
            and close["orders_sent"] == close["permits_created"] == 0
            and window["duration_seconds"] == profile["duration_seconds"] == owner.DURATION,
            "DIAGNOSIS_PAPER",
        )
        start = window["started_at"]
        end = owner.paper_end(root, start, owner.DURATION, revision)

        def rows():
            return owner._paper(root, lane)
    else:
        base = root.parents[5 if slot == 1 else 3]
        require(
            base.name == session
            and root == owner.shadow_evidence(base, slot, manifest_digest=manifest),
            "DIAGNOSIS_SHADOW",
        )
        profile = read(base / ("LANE_1/slot.json" if slot == 1 else "slot-gebunden.json"))
        raw = owner.review._regular(root / "evidence_manifest.sha256").read_bytes()
        pins = {
            name: pin
            for pin, name in (line.split(maxsplit=1) for line in raw.decode().splitlines())
        }
        require(
            hashlib.sha256(raw).hexdigest() == manifest
            and len(pins) == len(raw.splitlines())
            and all(
                hashlib.sha256(owner.review._regular(root / name).read_bytes()).hexdigest()
                == pins[name]
                for name in (
                    "prereg.json",
                    "planned_actual_timestamps.json",
                    "connectivity_events.jsonl",
                )
            )
            and read(root / "prereg.json")["expected_repository_sha"] == revision
            and profile["session_id"] == session
            and profile["canonical_instrument_id"] == instrument
            and profile["native_instrument_id"] == native
            and profile["n5_source"]["selection_digest"] == selection,
            "DIAGNOSIS_MANIFEST",
        )
        start = read(root / "planned_actual_timestamps.json")["started_wall"]
        end = owner.shadow_end(root, session, slot)

        def rows():
            return owner._shadow(
                root, dict(session=session, instrument=instrument, manifest_digest=manifest)
            )

    require(0 < start < end <= frozen <= time.time(), "DIAGNOSIS_TIME")
    ledger, outside = _scan(rows(), scope, start, end)
    require(expected_ledger is None or expected_ledger == ledger, "DIAGNOSIS_LEDGER")
    report = dict(
        scope=scope,
        selection=selection,
        revision=revision,
        manifest=manifest,
        ledger=ledger,
        started=start,
        end=end,
        frozen=frozen,
        outside=outside,
        authority="NONE",
        training_target=False,
        study=None,
    )
    if not outside:
        checked = hashlib.sha256()

        def verified():
            for row in rows():
                checked.update(bytes.fromhex(owner.digest_v1(row)))
                yield row
            require(checked.hexdigest() == ledger, "DIAGNOSIS_LEDGER")

        report["study"] = owner.study(
            verified(), **scope, revision=revision, started=start, end=end, frozen=frozen
        )
    return dict(body=report, sha256=owner.digest_v1(report))
