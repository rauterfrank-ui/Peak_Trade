"""One passive, pre-sizing Paper 5 research read. No output to the position owner."""

from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
import time

from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run, plan_for, require
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

STATE = Path.home() / ".local/state/peak_trade"
MODEL = "turn-net-60-v1.json"
READ = "turn-read-60-v1.json"


def contract(profile):
    binding = profile["binding"]
    return dict(
        revision=profile["repository_sha"],
        binding={k: v for k, v in binding.items() if k not in ("lane_id", "session_id")},
        contract=profile["contract"],
    )


def latest(store, scope, created):
    """Same instrument and costs. No outcome, side or forecast in the selection rule."""
    require(
        store.resolve() == store
        and not (store / "PAUSE").exists()
        and not (store / "PAUSE").is_symlink(),
        "TURN_STORE",
    )
    eligible = {}
    contract_digest = digest(scope)
    for path in store.glob("scheduled-*-s2/" + MODEL):
        require(
            path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "TURN_MODEL_PATH",
        )
        envelope = json.loads(path.read_bytes())
        m = envelope["body"]
        require(
            envelope["sha256"] == digest(m)
            and m["schema"] == "scheduled_turn_net.v1"
            and m["authority"] == "NONE"
            and m["productive_apply_authorized"] is False
            and re.fullmatch("scheduled-[1-9][0-9]*-s2", path.parent.name)
            and m["session"] == path.parent.name,
            "TURN_MODEL",
        )
        frozen = m["frozen_at"]
        if digest(m["contract"]) != contract_digest or frozen >= created:
            continue
        require(
            0 < m["created"] < frozen
            and path.stat().st_mtime_ns < created * 10**9
            and frozen not in eligible,
            "TURN_MODEL_CLOCK",
        )
        eligible[frozen] = m
    return eligible[max(eligible)] if eligible else None


def packet(ddo, market):
    b = ddo["batch"]
    require(b["regime"] in ("bull", "bear") and b["switched"] is True, "TURN_TRIGGER")
    return dict(
        ddo=ddo["digest"],
        decision=b["decision"],
        session=b["context"]["session"],
        instrument=b["context"]["instrument"],
        side="LONG" if b["regime"] == "bull" else "SHORT",
        observed=market.observed_unix,
        funding_deadline=market.trade_deadline,
        book=market.source_hashes["book"],
    )


def choice(model, trigger, *, version):
    # The target quantity is not known here. Positive nominal scaling preserves sign.
    arm = model["arms"][trigger["side"]]
    result = {}
    for name in ("full", "without_latest"):
        estimate = arm[name]
        if estimate["status"] == "NO_HISTORY":
            result[name] = None
            continue
        value = Decimal(estimate["expected_quote"])
        require(estimate["status"] == "ESTIMATE" and value.is_finite(), "TURN_ESTIMATE")
        result[name] = dict(fraction=str(value), candidate="TURN" if value > 0 else "CLOSE")
    return dict(
        schema="scheduled_turn_read.v1",
        authority="NONE",
        productive_apply_authorized=False,
        model=version,
        source=model["session"],
        packet=trigger,
        choices=result,
    )


class Observer:
    def __init__(self, model):
        self.model = model
        self.version = digest(model)
        self.loaded_ns = time.time_ns()
        self.receipt = None

    @classmethod
    def open(cls, handoff, profile):
        root = handoff.root
        match = re.fullmatch("scheduled-([1-9][0-9]*)-s5", root.name)
        if (
            handoff.lane != "LANE_5"
            or not match
            or root.parent != STATE / "scheduled-test-slots-v1/receiver"
            or (handoff.directory / READ).exists()
        ):
            return None
        queue = Journal(root.parent)
        require(
            queue.db.resolve(strict=True) == queue.db and queue.db.stat().st_nlink == 1,
            "TURN_JOURNAL",
        )
        with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            rid = int(match[1])
            row = db.execute("SELECT source,first_attempt FROM runs WHERE id=?", (rid,)).fetchone()
            run = Run(
                rid, profile["repository_sha"], json.loads(row["source"])[-1], row["first_attempt"]
            )
            queue._verify(db, run)
            plan = plan_for(db, run)
            require(plan is None or 5 in plan["requested"], "TURN_SLOT_NOT_REQUESTED")
        model = latest(STATE / "scheduled-learning-v1", contract(profile), run.created)
        return cls(model) if model else None

    def observe(self, raw, market):
        if self.receipt is None:
            ddo = json.loads(raw)
            if ddo["batch"]["switched"]:
                result = choice(self.model, packet(ddo, market), version=self.version)
                self.receipt = dict(**result, loaded_ns=self.loaded_ns, read_ns=time.time_ns())

    def save(self, directory):
        if self.receipt is not None:
            path = directory / READ
            require_nonlive_write_paths_v1(path)
            require(path.resolve() == path and not path.exists(), "TURN_READ_PATH")
            immutable_json_v1(path, dict(body=self.receipt, sha256=digest(self.receipt)))
