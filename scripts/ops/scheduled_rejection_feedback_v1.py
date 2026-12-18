"""Checked scheduled returns only. Separate hypothetical research receipts."""

from hashlib import sha256
from itertools import chain
import json
import re
import time

from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops import scheduled_learning_economics_v1 as bridge
from scripts.ops.scheduled_test_slots_v1.journal import DURATION, SURFACES, Run, paper_end, require
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence, shadow_end
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1
from src.experiments.slot_rejection_feedback_v1 import evaluate, study
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.slot_entry_followup_v1 import FIELD, SCENARIO, digest

NAME = "rejected-entry-feedback-v1.json"
PAPER = ("NO_FILL", "OPEN_POSITION_ONLY", "CLOSED_EPISODES_FOR_REVIEW")
SHADOW = ("O4_PENDING", "O4_DUE_UNVERIFIED")


def _require_tracked(row, reasons):
    if SCENARIO in row or (
        row["decision_outcome"] == "blocked" and "SLOT_ENTRY_NO_FLAT_FORECAST" in reasons
    ):
        require(FIELD in row, "REJECTION_MISSING")


def _paper(root, lane):
    folder = root / "decisions"
    require(folder.resolve() == folder, "REJECTION_REDIRECT")
    for path in sorted(folder.glob("*.json"), key=lambda p: int(p.stem)):
        row = review._read(path)
        require(str(int(row["mark_event_unix"] * 1000)) == path.stem, "REJECTION_CLOCK")
        _require_tracked(row, (row.get("reason") or "").split(","))
        if FIELD in row:
            version = row["entry_review"]["card_version"]
            require(re.fullmatch("[0-9a-f]{64}", version), "REJECTION_VERSION")
            card = review._read(
                root / "instrument-cards" / lane / "versions" / version / "decision.json"
            )
            body = card["body"]
            require(
                digest(body) == card["sha256"]
                and body["version"] == version
                and body["session_id"] == root.name
                and body["lane_id"] == lane
                and body["source_mode"] == "PAPER"
                and body["master_v2"]["decision"] == row,
                "REJECTION_CARD",
            )
        yield row


def _shadow(evidence, item):
    raw = review._regular(evidence / "evidence_manifest.sha256").read_bytes()
    require(sha256(raw).hexdigest() == item["manifest_digest"], "REJECTION_MANIFEST")
    pins = {n: h for h, n in (ln.split(maxsplit=1) for ln in raw.decode().splitlines())}
    name = "bridge_cycle_ledger.jsonl"
    h = sha256()
    with review._regular(evidence / name).open("rb") as stream:
        for line in stream:
            h.update(line)
            row = json.loads(line)
            _require_tracked(row, row["reason_codes"])
            book = row["portfolio_snapshot"]
            require(
                row["session_id"] == item["session"]
                and row["instrument_id"] == item["instrument"]
                and row["execution_eligible"] is False
                and not book["orders_submitted"]
                and not book["broker_writes"],
                "REJECTION_SHADOW",
            )
            yield row
    require(h.hexdigest() == pins[name], "REJECTION_LEDGER")


def _local(base, run, slot, item, frozen):
    paper = slot in (2, 5)
    require(
        not run.manual
        and run.id > 0
        and item["status"] in (PAPER if paper else SHADOW)
        and item["job_state"] in ("RETURNED", "RECONCILED")
        and item["policy"] == review.TEST_SOURCE_EXCLUDED
        and item["admitted"] is False
        and item["surface"] == SURFACES[slot]
        and item["session"] == run.session(slot),
        "REJECTION_SOURCE",
    )
    root = base / "receiver" / run.session(slot)
    lane = f"LANE_{slot}"
    if paper:
        started = review._read(root / "window.json")["started_at"]
        end = (
            paper_end(root, started, DURATION, run.sha)
            if (root.parent / "jobs.sqlite").exists()
            else started + DURATION
        )
        rows = _paper(root, lane)
        mode = "PAPER"
    else:
        evidence = shadow_evidence(root, slot, manifest_digest=item["manifest_digest"])
        started = review._read(evidence / "planned_actual_timestamps.json")["started_wall"]
        end = shadow_end(evidence, root.name, slot)
        rows = _shadow(evidence, item)
        first = next((r for r in rows if FIELD in r), None)
        if first is None:
            return None
        mode = first[FIELD]["body"]["scope"]["mode"]
        require(mode in ("RANKED_SHADOW", "SHADOW"), "REJECTION_MODE")
        rows = chain([first], rows)
    require(run.created <= started <= end <= frozen <= time.time(), "REJECTION_TIME")
    local = study(
        rows,
        revision=run.sha,
        mode=mode,
        session=root.name,
        lane=lane,
        instrument=item["instrument"],
        native=item["native"],
        started=started,
        end=end,
        frozen=frozen,
    )
    if local:
        local.update(
            started=started,
            session_end=end,
            selection=item["initial_selection"],
            manifest=None if paper else item["manifest_digest"],
        )
    return local


def _prior(base, store, approval, run, slot, current):
    latest = None
    times = set()
    for path in store.glob(f"scheduled-*-s{slot}/" + NAME):
        if path.parent.name == run.session(slot):
            continue
        record = bridge._read(path)
        previous = record["local"]
        frozen = previous["frozen_at"]
        if frozen >= run.created or previous["comparison_scope"] != current["comparison_scope"]:
            continue
        if not previous["groups"].keys() & current["groups"].keys():
            continue
        origin = Run(**record["run"])
        require(
            origin.session(slot) == path.parent.name
            and origin.sha == run.sha
            and path.stat().st_mtime < run.created,
            "REJECTION_PRIOR_TIME",
        )
        require(frozen not in times, "REJECTION_AMBIGUOUS_FREEZE")
        times.add(frozen)
        if latest is None or frozen > latest[0]:
            latest = (frozen, origin, previous)
    if not latest:
        return None
    frozen, origin, previous = latest
    item = review.prepare(base, run.sha, approval, origin)["slots"][str(slot)]
    # Only the independently reproducible local fold is an input. Never learn
    # a second time from the old out-of-session comparison or its parent.
    require(previous == _local(base, origin, slot, item, frozen), "REJECTION_PRIOR_CHANGED")
    return evaluate(previous, current, run.created)


def supplement(base, store, approval, run, slot, item):
    if item.get("status") not in (PAPER if slot in (2, 5) else SHADOW):
        return None
    bridge._paths(base, store, approval)
    path = store / run.session(slot) / NAME
    lock = store / ".rejected-entry-feedback.lock"
    require_nonlive_write_paths_v1(lock, path)
    for f in (path, lock):
        require(f.resolve() == f, "REJECTION_REDIRECT")
        if f.exists():
            review._regular(f)
    frozen = bridge._read(path)["local"]["frozen_at"] if path.exists() else time.time()
    local = _local(base, run, slot, item, frozen)
    if not local:
        require(not path.exists(), "REJECTION_SOURCE_LOST")
        return None
    with bridge.b.exclusive_v1(lock):
        bridge._paths(base, store, approval)
        forward = _prior(base, store, approval, run, slot, local)
        record = dict(
            schema="rejected_entry_feedback.v1",
            run=vars(run),
            local=local,
            forward=forward,
            authority="NONE",
            admitted=False,
            optimization_input=False,
        )
        bridge._paths(base, store, approval)
        publish_v1(path, record)
        require(bridge._read(path) == record, "REJECTION_READBACK")
    return dict(
        status="OFFLINE_VERIFIED",
        digest=digest_v1(record),
        counts=local["counts"],
        plans=sum(bool(g["representation"]) for g in local["groups"].values()),
        forward_plans=sum(bool(c["representation"]) for c in forward["checks"].values())
        if forward
        else 0,
        forward_pairs=sum(len(c["scores"]) for c in forward["checks"].values()) if forward else 0,
        authority="NONE",
    )
