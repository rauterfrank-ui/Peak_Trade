"""Consume scheduled jobs on the approved test host, using only existing slot entry points."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from time import monotonic_ns

from scripts.ops.report_paper_shadow_247_preflight_status import (
    build_paper_shadow_247_preflight_status,
)
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.gates.risk_gate import kill_switch_should_block_trading
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
)
from src.ops.ranked_slot_run_source_v1 import (
    current_global_run_config_v1,
    read_ranked_paper_slot_v1,
    read_ranked_run_slot_v1,
)

from .journal import DURATION, REPO, SURFACES, Journal, Run, require

MODULES = {
    1: "shadow_slot1_single_run_v1.controller",
    2: "slot2_paper_v1",
    4: "slot4_shadow_v1",
    5: "slot5_paper_v1",
}


SCOPE = "SCHEDULED_TEST_ONLY_SHADOW_1_4_PAPER_2_5_V1"


def preflight():
    """Only these bounded starters are independent of the legacy 24/7 default hold."""
    report = build_paper_shadow_247_preflight_status(repo_root=REPO)
    hold = report.get("hold_context_v0", {})
    stop = report.get("operator_moment_snapshot_v0", {}).get("stop_signal_snapshot", {})
    pt = stop.get("process_environment_pt", {})
    # Admit only the known static 24/7 baseline without any additional blocker.
    # No general scheduler approval, dry-run exemption or remote run can grant this scope.
    if not (
        report.get("contract") == "paper_shadow_247_preflight_status_v0"
        and report.get("status") == "BLOCKED"
        and report.get("scheduler_execution_authorized") is False
        and report.get("blockers") == report.get("status_reasons") == []
        and hold.get("schema_version") == "unknown_hold_context.v0"
        and hold.get("current_state") == "HOLD_NO_PAPER_RUN"
        and hold.get("operator_classification") == "unknown"
        and hold.get("non_authorizing") is True
        and stop.get("contract") == "operator_stop_signal_snapshot_v1"
        and stop.get("repo_root") == str(REPO)
        and stop.get("consistency_notes") == []
        and stop.get("incident_stop_artifact", {}).get("status") == "none"
        and all(
            key in pt and pt[key] in (None, "", "0", "false", "False", "no", "NO")
            for key in ("PT_INCIDENT_STOP", "PT_FORCE_NO_TRADE", "PT_ENABLED", "PT_ARMED")
        )
    ):
        print("BOUNDED_TEST_SLOTS_BLOCKED=STOP_OR_UNEXPECTED_PREFLIGHT")
        raise SystemExit(2)
    if Path.cwd().resolve() != REPO or kill_switch_should_block_trading():
        print("BOUNDED_TEST_SLOTS_BLOCKED=CHECKOUT_OR_KILL_SWITCH")
        raise SystemExit(2)


def approval_digest(host, run, slot):
    return canonical_digest_v1(
        dict(
            scope=SCOPE,
            source=run.identity(),
            slot=slot,
            operator=host.operator,
            approval=host.approval,
        )
    )


def clean_revision(revision):
    code = inspect_code_provenance_v1(REPO)
    require(
        code.git_sha == revision and code.working_tree_status == "CLEAN", "TEST_CHECKOUT_CHANGED"
    )


@dataclass(frozen=True)
class LocalApproval:
    operator: str
    approval: str


@dataclass(frozen=True)
class Host:
    topology_root: Path
    ranking_root: Path
    universe_root: Path
    operator: str
    approval: str

    def sources(self, journal):
        require(self.operator.strip() and self.approval.strip(), "LOCAL_APPROVAL_REQUIRED")
        roots = {k: getattr(self, k) for k in ("topology_root", "ranking_root", "universe_root")}
        for path in roots.values():
            require(
                path.is_absolute()
                and path.resolve() == path
                and path.is_dir()
                and not path.is_relative_to(journal.root)
                and not journal.root.is_relative_to(path),
                "ISOLATED_N5_SOURCE_REQUIRED",
            )
        return roots


def selection(run, slot, sources):
    lane = f"LANE_{slot}"
    budget = load_slot_entry_budget_v1(
        REPO / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"
    )
    require(
        budget.currency == "USDC"
        and lane in budget.allowed_slot_ids
        and budget.per_entry_notional_limit == budget.per_slot_reserved_notional_limit == 25,
        "TEST_BUDGET_CHANGED",
    )
    template = dict(
        lane=lane, session_id=run.session(slot), surface=SURFACES[slot], authority="NONE"
    )
    if slot == 5:
        template["independent_slot5_session"] = run.session(slot)
    cfg = current_global_run_config_v1(template, revision=run.sha, **sources)
    if slot in (2, 5):
        assignment, _ = read_ranked_paper_slot_v1(cfg)
    else:
        assignment = read_ranked_run_slot_v1(cfg)
    now = time.time()
    assignment.require_current_v1(now)
    if slot == 4:
        assignment.require_current_v1(now + DURATION)
    return cfg


def call_starter(slot, args, lock):
    # A child still preparing or running keeps the lane locked if its parent exits.
    preflight()
    command = [str(REPO / "scripts/pt"), "-m", "scripts.ops." + MODULES[slot], *map(str, args)]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
    }
    proc = subprocess.run(
        command,
        cwd=REPO,
        env=env,
        pass_fds=(lock.fileno(),),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if proc.returncode:
        # Never copy authorization material, subprocess output or account data into the journal.
        raise RuntimeError(f"SLOT_{slot}_EXIT_{proc.returncode}")


def profile_path(root):
    return root.with_name(root.name + "-entry") / root.name / "slot-gebunden.json"


def verify_profile(path, cfg):
    actual = json.loads(path.read_bytes())
    require(all(actual.get(k) == v for k, v in cfg.items()), "PREPARED_SELECTION_CHANGED")
    return canonical_digest_v1(actual)


def prepare(slot, root, cfg, sources, host, lock):
    source_args = [arg for k, v in sources.items() for arg in ("--" + k.replace("_", "-"), v)]
    auth = ["--operator", host.operator, "--freigabe-identitaet", host.approval]
    base = ["--run-root", root]
    duration = ["--duration-seconds", DURATION]
    if slot == 1:
        seed = root.with_suffix(".json")
        immutable_json_v1(seed, cfg)
        call_starter(
            slot, ["--folder", root, "prepare", "--slot-config", seed, "--session", root.name], lock
        )
        verify_profile(root / "LANE_1/slot.json", cfg)
        return ["--folder", root, "start", "--funding-websocket", *auth], None
    if slot == 4:
        return [
            *base,
            "--slot4-funding-websocket",
            *source_args,
            *duration,
            *auth,
            "--expected-config-digest",
            canonical_digest_v1(cfg),
        ], None
    call_starter(slot, ["prepare", *base, *source_args], lock)
    digest = verify_profile(profile_path(root), cfg)
    return ["start", *base, *duration], digest


def reason(exc):
    message = str(exc)
    return (
        message
        if message
        and len(message) <= 110
        and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789-" for c in message)
        else type(exc).__name__
    )


def read_completion(slot, root, cfg, revision, profile_digest, dispatch_at):
    if slot in (2, 5):
        require(verify_profile(profile_path(root), cfg) == profile_digest, "PAPER_PROFILE_CHANGED")
        profile = json.loads((root / "paper-profile.json").read_bytes())
        identity = profile["binding"]
        require(
            canonical_digest_v1(profile["ranked_config"]) == profile_digest
            and identity["session_id"] == root.name == cfg["session_id"]
            and identity["lane_id"] == cfg["lane"]
            and identity["venue_native_id"] == cfg["native_instrument_id"]
            and identity["instrument_id"] == cfg["canonical_instrument_id"],
            "PAPER_SESSION_CHANGED",
        )
        if slot == 2:
            from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                verify_initial as verify_slot2_initial,
            )

            verify_slot2_initial(root, profile)
        if slot == 5:
            from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
                verify_initial,
            )

            verify_initial(root, profile)
        close = json.loads((root / "closeout.json").read_bytes())
        window = json.loads((root / "window.json").read_bytes())
        require(
            window["duration_seconds"] == DURATION
            and dispatch_at <= window["started_at"] <= time.time()
            and close["authority"] == "NONE"
            and close["orders_sent"] == close["permits_created"] == 0
            and close["status"]
            in ("WINDOW_ENDED_OCCUPIED", "WINDOW_ENDED_BEFORE_FIRST_FILL", "BLOCKED"),
            "PAPER_CLOSEOUT_MISMATCH",
        )
        return close["status"]
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )

    session = cfg["session_id"]
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    evidence = shadow_evidence(root, slot)
    manifest = json.loads((evidence / "session_manifest.json").read_bytes())
    selection = manifest["n5_assignment"]
    require(
        manifest["session_id"] == session
        and manifest["lane_id"] == cfg["lane"]
        and manifest["canonical_instrument_id"] == cfg["canonical_instrument_id"]
        and manifest["venue_instrument_id"] == cfg["native_instrument_id"]
        and (evidence / "repo_sha.txt").read_text().strip() == revision,
        "SHADOW_IDENTITY_CHANGED",
    )
    if slot == 1:
        # Slot 1 refreshes the same instrument under its own new selection.
        require(selection["independent_shadow_session"] == session, "SHADOW_SESSION_CHANGED")
    else:
        require(
            selection["selection_digest"] == cfg["n5_source"]["selection_digest"]
            and selection["transition_id"] == cfg["n5_source"]["transition_id"],
            "SHADOW_SELECTION_CHANGED",
        )
    result = verify_wallclock_evidence_bundle_v1(evidence_root=evidence)
    require(
        result.verified and not result.incomplete and result.verdict == "PASS",
        "SHADOW_READBACK_FAILED",
    )
    return "SHADOW_BUNDLE_VERIFIED"


def _state_observation():
    """Never infer ACTIVE from the absence of the optional state file."""
    from src.ops.gates import risk_gate
    from src.ops.managed_filegate_v1 import managed_filegate_configured_v1
    from hashlib import sha256

    try:
        path = Path(risk_gate.canonical_kill_switch_state_path())
        if path.is_symlink() or managed_filegate_configured_v1(path):
            return dict(source="MANAGED_OR_REDIRECTED", expected=None)
        if not path.exists():
            configured = bool(risk_gate.kill_switch_state_path_from_env())
            return dict(
                source="NO_FILE", expected=configured or os.getenv("PEAK_KILL_SWITCH") == "1"
            )
        if not path.is_file() or path.stat().st_size > 1048576:
            return dict(source="UNVERIFIED", expected=None)
        raw = path.read_bytes()
        record = json.loads(raw)
        state = str(record["state"]).strip().upper()
        if "filegate_generation" in record or state not in (
            "KILLED",
            "RECOVERING",
            "ACTIVE",
            "DISABLED",
        ):
            return dict(source="UNVERIFIED", expected=None)
        return dict(
            source="FILE",
            state=state,
            digest=sha256(raw).hexdigest(),
            expected=state in ("KILLED", "RECOVERING"),
        )
    except Exception:
        return dict(source="UNVERIFIED", expected=None)


def _observe_preflight(journal, run, slot):
    """Bracket the real preflight. Even an incident stop must propagate unchanged."""
    before = _state_observation()
    start = monotonic_ns()
    verdict = "STOPPED"
    try:
        preflight()
        verdict = "PASSED"
    finally:
        elapsed = monotonic_ns() - start
        same = _state_observation() == before
        record = dict(
            run=run.identity(),
            session=run.session(slot),
            reference=before,
            stable=same,
            preflight=verdict,
            span_ns=elapsed,
            authority="NONE",
        )
        try:
            path = journal.root / (run.session(slot) + "-preflight.json")
            require_nonlive_write_paths_v1(path)
            immutable_json_v1(path, record)
        except Exception:
            print("SHADOW_PREFLIGHT_EVIDENCE_UNAVAILABLE")
    return canonical_digest_v1(record)


def _forecast(journal, run, slot, deadline, cfg):
    """Bounded, offline companion. Its result has no authority over the starter."""
    if journal.root != Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver":
        return dict(status="NOT_SCHEDULED_HOST")
    try:
        assignment = read_ranked_run_slot_v1(cfg)
        # Preserve the starter margin, including the complete slot 4 selection horizon.
        assignment.require_current_v1(time.time() + 90 + (DURATION if slot == 4 else 0))
        remaining = deadline - time.time()
        require(remaining > 90, "SHORT_START_WINDOW")
        process = subprocess.run(
            [str(REPO / "scripts/pt"), "-m", "scripts.ops.scheduled_shadow_forecast_v1"],
            input=json.dumps(dict(run=vars(run), slot=slot)),
            capture_output=True,
            text=True,
            cwd=REPO,
            timeout=45,
            check=True,
        )
        proof = json.loads(process.stdout.splitlines()[-1])
        require(proof["status"] == "FROZEN", "FORECAST_MISSING")
        return proof
    except Exception as exc:
        return dict(status="UNAVAILABLE", reason=reason(exc))


def drive(
    journal: Journal,
    run: Run,
    slot: int,
    host: Host | LocalApproval | None,
    *,
    resume=False,
    reconcile=False,
):
    require(slot in SURFACES and (not resume or slot in (2, 5)), "SLOT_NOT_ALLOWED")
    require(not (resume and reconcile), "MUTUALLY_EXCLUSIVE_RECOVERY")
    lane_lock = journal.root / f"slot-{slot}.lock"
    require_nonlive_write_paths_v1(lane_lock)
    with lane_lock.open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "BUSY"
        row = journal.job(run, slot)
        state = row["state"]
        # Route after public N5 publication. Even an exclusively Testnet
        # schedule needs that publication, never a Paper or Shadow start.
        plan = journal.plan(run)
        if plan and slot not in plan["requested"]:
            if state == "QUEUED":
                journal.change(run, slot, state, "NOT_REQUESTED")
            return "NOT_REQUESTED"
        root = journal.root / run.session(slot)
        if state in ("STARTING", "PREPARING"):
            # No lock holder remains. Never infer that a child failed to start.
            target = "UNCERTAIN" if state == "STARTING" else "BLOCKED"
            journal.change(run, slot, state, target, reason="INTERRUPTED")
            state = target
        if resume or reconcile:
            require(state == "UNCERTAIN", "SESSION_RECOVERY_NOT_PENDING")
            binding = json.loads(row["binding"])
            cfg = binding["config"]
            require(
                binding["scope"] == SCOPE
                and cfg["session_id"] == root.name
                and cfg["lane"] == f"LANE_{slot}"
                and cfg["surface"] == SURFACES[slot]
                and cfg["authority"] == "NONE"
                and cfg["n5_source"]["repository_sha"] == run.sha,
                "SESSION_RECOVERY_SCOPE",
            )
            require_nonlive_write_paths_v1(root, profile_path(root).parent)
            if reconcile:
                clean_revision(run.sha)
                result = read_completion(
                    slot, root, cfg, run.sha, binding["profile_digest"], binding["dispatch_at"]
                )
                journal.change(run, slot, "UNCERTAIN", "RECONCILED", reason=result)
                return "RECONCILED"
            require(
                host is not None and approval_digest(host, run, slot) == binding["local_approval"],
                "PAPER_APPROVAL_CHANGED",
            )
            require(not (root / "closeout.json").exists(), "PAPER_CLOSEOUT_READBACK_REQUIRED")
            require(
                verify_profile(profile_path(root), cfg) == binding["profile_digest"],
                "PAPER_PROFILE_CHANGED",
            )
            window = json.loads((root / "window.json").read_bytes())
            start = window["started_at"]
            require(
                type(start) in (float, int)
                and binding["dispatch_at"] <= start <= time.time()
                and window["duration_seconds"] == DURATION
                and time.time() < start + DURATION,
                "PAPER_ORIGINAL_WINDOW_REQUIRED",
            )
            clean_revision(run.sha)
            preflight()
            if run.manual:
                from .manual import before_start

                before_start(journal, run, host)
            digest = binding["profile_digest"]
            now = binding["dispatch_at"]
            command = ["resume", "--run-root", root]
            journal.change(run, slot, state, "STARTING", reason="PAPER_RESUME")
        else:
            if state != "QUEUED":
                return state
            deadline = journal.deadline(run)
            if time.time() >= deadline:
                journal.change(run, slot, state, "EXPIRED")
                return "EXPIRED"
            require(isinstance(host, Host), "LOCAL_HOST_REQUIRED")
            if run.manual:
                from .manual import before_start

                before_start(journal, run, host)
            preflight()
            try:
                require_nonlive_write_paths_v1(
                    root, profile_path(root).parent, root.with_suffix(".json")
                )
                require(
                    not root.exists()
                    and not profile_path(root).parent.exists()
                    and not root.with_suffix(".json").exists(),
                    "SESSION_ALREADY_PRESENT",
                )
                sources = host.sources(journal)
                cfg = selection(run, slot, sources)
                clean_revision(run.sha)
                journal.change(
                    run,
                    slot,
                    state,
                    "PREPARING",
                    binding={
                        "config": cfg,
                        "scope": SCOPE,
                        "local_approval": approval_digest(host, run, slot),
                    },
                )
            except Exception as exc:
                why = (
                    "PRIOR_SESSION_UNRESOLVED"
                    if isinstance(exc, sqlite3.IntegrityError)
                    else reason(exc)
                )
                journal.change(run, slot, state, state, reason=why)
                return "QUEUED"
            try:
                extra = {}
                if slot in (1, 4):
                    extra["forecast"] = _forecast(journal, run, slot, deadline, cfg)
                    extra["guard_receipt"] = _observe_preflight(journal, run, slot)
                command, digest = prepare(slot, root, cfg, sources, host, lock)
                clean_revision(run.sha)
                require(selection(run, slot, sources) == cfg, "N5_CHANGED_DURING_PREPARATION")
                if run.manual:
                    before_start(journal, run, host)
                now = time.time()
                require(run.created <= now < deadline, "TEST_START_WINDOW_ENDED")
            except SystemExit:
                journal.change(run, slot, "PREPARING", "BLOCKED", reason="SCHEDULER_HOLD")
                raise
            except Exception as exc:
                journal.change(run, slot, "PREPARING", "BLOCKED", reason=reason(exc))
                return "BLOCKED"
            journal.change(
                run,
                slot,
                "PREPARING",
                "STARTING",
                binding=dict(
                    scope=SCOPE,
                    local_approval=approval_digest(host, run, slot),
                    config=cfg,
                    profile_digest=digest,
                    dispatch_at=now,
                    **extra,
                ),
            )
        try:
            call_starter(slot, command, lock)
            result = read_completion(slot, root, cfg, run.sha, digest, now)
        except SystemExit:
            journal.change(run, slot, "STARTING", "UNCERTAIN", reason="SCHEDULER_HOLD")
            raise
        except Exception as exc:
            journal.change(run, slot, "STARTING", "UNCERTAIN", reason=reason(exc))
            return "UNCERTAIN"
        # A normal CLI return is not proof of a trade, economic validity or learning.
        journal.change(run, slot, "STARTING", "RETURNED", reason=result)
        return "RETURNED"


def _result(future):
    try:
        return future.result()
    except Exception as exc:
        # A local worker error must not suppress a sibling or imply completion.
        return "WORKER_ERROR:" + reason(exc)


def dispatch(journal, run, host):
    with ThreadPoolExecutor(max_workers=len(SURFACES)) as pool:
        workers = {slot: pool.submit(drive, journal, run, slot, host) for slot in SURFACES}
        return {slot: _result(future) for slot, future in workers.items()}


def recover(journal, run, slot, approval):
    """Reconcile first. Only the original bounded Paper owner can resume."""
    root = journal.root / run.session(slot)
    if (
        slot in (2, 5)
        and approval
        and not (root / "closeout.json").exists()
        and (root / "window.json").is_file()
    ):
        require(
            not (root / "window.json").is_symlink() and not (root / "closeout.json").is_symlink(),
            "PAPER_RECOVERY_REDIRECT",
        )
        row = journal.job(run, slot)
        if (
            row["state"] == "STARTING"
            or row["reason"] == "INTERRUPTED"
            or (row["reason"] or "").startswith(f"SLOT_{slot}_EXIT_-")
        ):
            return drive(journal, run, slot, approval, resume=True)
    return drive(journal, run, slot, None, reconcile=True)


class BackgroundSlots(ThreadPoolExecutor):
    """Do not wait for a two-hour sibling before retrying a missing publication."""

    def __init__(self):
        super().__init__(max_workers=len(SURFACES))
        self.active = {}
        self.approvals = {}

    def recover_pending(self, journal, run, approval, *, allow_resume):
        bound = (approval or self.approvals.get(run.id)) if allow_resume else None
        states = {}
        for slot in SURFACES:
            if journal.job(run, slot)["state"] not in ("UNCERTAIN", "STARTING"):
                continue
            previous = self.active.get(slot)
            if previous is not None:
                if not previous.done():
                    continue
                states[slot] = _result(previous)
                del self.active[slot]
            self.active[slot] = self.submit(recover, journal, run, slot, bound)
            states.setdefault(slot, "RECOVERY_PENDING")
        return states

    def schedule(self, journal, run, host):
        result = {}
        if host is not None and not run.manual:
            self.approvals[run.id] = LocalApproval(host.operator, host.approval)
        for slot in SURFACES:
            previous = self.active.get(slot)
            if previous is not None:
                if not previous.done():
                    result[slot] = "BUSY"
                    continue
                del self.active[slot]
                outcome = _result(previous)
                if isinstance(outcome, str) and outcome.startswith("WORKER_ERROR:"):
                    result[slot] = outcome
                    continue
            state = journal.job(run, slot)["state"]
            if state in ("QUEUED", "STARTING", "PREPARING"):
                self.active[slot] = self.submit(drive, journal, run, slot, host)
            result[slot] = state
        return result
