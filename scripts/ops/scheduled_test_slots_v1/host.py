"""Consume scheduled jobs on the approved test host, using only existing slot entry points."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from threading import Lock
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from time import monotonic_ns

from scripts.ops.independent_slot_selection_v1 import available_config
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

from .journal import DURATION, REPO, SURFACES, Journal, Run, paper_end, require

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
    cfg = available_config(
        current_global_run_config_v1(template, revision=run.sha, **sources), now=time.time()
    )
    if slot in (2, 5):
        assignment, _ = read_ranked_paper_slot_v1(cfg)
    else:
        assignment = read_ranked_run_slot_v1(cfg)
    now = time.time()
    assignment.require_current_v1(now)
    if slot == 4:
        assignment.require_current_v1(now + DURATION)
    return cfg


_paper_channels = {}
_channel_lock = Lock()
_PAPER_FD = "PEAK_TRADE_PAPER5_RECEIPT_FD"


@contextmanager
def observe_start(root, channel):
    """One exact start, including when dispatch uses an executor thread."""
    with _channel_lock:
        require(root not in _paper_channels, "PAPER_OBSERVER_ALREADY_BOUND")
        _paper_channels[root] = channel
    try:
        yield
    finally:
        with _channel_lock:
            _paper_channels.pop(root, None)


def call_starter(slot, args, lock):
    # A child still preparing or running keeps the lane locked if its parent exits.
    preflight()
    command = [str(REPO / "scripts/pt"), "-m", "scripts.ops." + MODULES[slot], *map(str, args)]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
    }
    env.pop(_PAPER_FD, None)
    with ExitStack() as stack:
        fds = (lock.fileno(),)
        if slot == 5 and args[:2] == ["start", "--run-root"]:
            with _channel_lock:
                channel = _paper_channels.get(Path(args[2]))
                if channel is not None:
                    _paper_channels[Path(args[2])] = None
            if channel is not None:
                fd, timeout = stack.enter_context(channel())
                env[_PAPER_FD] = f"{fd}:{timeout}"
                fds += (fd,)
        proc = subprocess.run(
            command,
            cwd=REPO,
            env=env,
            pass_fds=fds,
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


def _restore_paper_profile(root, binding):
    """Only restore the exact missing handoff from the running session's copy."""
    target = profile_path(root)
    require(not target.is_symlink() and target.resolve() == target, "PAPER_RECOVERY_REDIRECT")
    if target.exists():
        return
    original = root / "paper-profile.json"
    require(
        original.resolve() == original and original.is_file(), "PAPER_ORIGINAL_PROFILE_REQUIRED"
    )
    record = json.loads(original.read_bytes())
    cfg = binding["config"]
    profile = record["ranked_config"]
    require(
        canonical_digest_v1(profile) == binding["profile_digest"]
        and all(profile.get(key) == value for key, value in cfg.items())
        and record["binding"]["session_id"] == root.name
        and record["binding"]["lane_id"] == cfg["lane"],
        "PAPER_PROFILE_CHANGED",
    )
    require_nonlive_write_paths_v1(target)
    immutable_json_v1(target, profile)


def prepare(slot, root, cfg, sources, host, lock, *, recovering=False):
    source_args = [arg for k, v in sources.items() for arg in ("--" + k.replace("_", "-"), v)]
    auth = ["--operator", host.operator, "--freigabe-identitaet", host.approval]
    base = ["--run-root", root]
    duration = ["--duration-seconds", DURATION]
    if slot == 1:
        seed = root.with_suffix(".json")
        immutable_json_v1(seed, cfg)
        if recovering and (root / "LANE_1").exists():
            from scripts.ops.shadow_slot1_single_run_v1.controller import Slot1Control

            control = Slot1Control(root)
            require(control.session == root.name, "SLOT1_PREPARATION_CHANGED")
        else:
            call_starter(
                slot,
                ["--folder", root, "prepare", "--slot-config", seed, "--session", root.name],
                lock,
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
        from src.ops import independent_paper_clock_v1 as booking

        if booking.KEY in window or booking.KEY in close:
            from scripts.ops.run_zkp_lane1_paper_v1 import _booking_end
            from hashlib import sha256

            def optional(name):
                path = root / name
                if not os.path.lexists(path):
                    return None
                booking.check(path.resolve(strict=True) == path and path.stat().st_nlink == 1)
                return json.loads(path.read_bytes())

            start = optional("measurement-start.json")
            end = optional("measurement-end.json")
            if end is not None:
                booking.check(
                    end["start"]
                    == sha256((root / "measurement-start.json").read_bytes()).hexdigest()
                )
            booking.check(window[booking.KEY] == close[booking.KEY])
            hard = booking.check_end(
                window,
                root.name,
                revision,
                cfg["lane"],
                close,
                start,
                end,
                optional("opening-fill.json"),
            )
            booking.check(_booking_end(root, revision, cfg["lane"], window) == hard <= time.time())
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
    from src.ops.independent_shadow_clock_v1 import scope

    if scope(session):
        from .shadow_evidence import independent_measurement

        measurement = independent_measurement(evidence, session, slot)
        if measurement is not None:
            return measurement["status"]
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


def _recovery_guard(journal, run, plan):
    from .__main__ import requested_slots

    from scripts.ops.autonomy_control_v1 import studien

    selected = requested_slots(journal, run)
    held = studien.reservation(journal, run)
    campaign = studien.enrollment(journal, run.sha)
    if held:
        require(campaign is not None and held["study"] == campaign.key, "STUDY_SCOPE")
    if campaign:
        selected = studien.selection(selected, held)
    require(plan["requested"] == selected, "SLOT_PLAN_CHANGED")
    for path in (
        journal.root.parent / "PAUSE",
        journal.root.parent.parent / "scheduled-learning-v1/PAUSE",
    ):
        require(not path.exists() and not path.is_symlink(), "LOCAL_PAUSE")


def _preparation_paths(root, slot, recovering):
    entry = profile_path(root).parent
    seed = root.with_suffix(".json")
    paths = [root, entry, seed, root.with_name(root.name + "-inputs")]
    require_nonlive_write_paths_v1(*paths)
    if recovering and slot == 1:
        # A committed lane may be reused, but no start control or session output.
        if root.exists():
            require(
                root.is_dir()
                and all(
                    p.name in ("vorbereitung.lock", "LANE_1") and not p.is_symlink()
                    for p in root.iterdir()
                ),
                "SLOT1_PREPARATION_CHANGED",
            )
        paths = [entry, paths[-1]]
    elif recovering and slot in (2, 5):
        # The Paper preparation owner revalidates the original Cap24 and opening receipts.
        paths = [root, seed, paths[-1]]
    require(not any(p.exists() or p.is_symlink() for p in paths), "SESSION_ALREADY_PRESENT")


def expire_preparation(journal, run, slot):
    """Only retire pre-dispatch work. An active worker or unknown effect owns its lane."""
    require(run.research and slot in (4, 5), "STUDY_SCOPE")
    lane = journal.root / f"slot-{slot}.lock"
    require_nonlive_write_paths_v1(lane)
    with lane.open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        state = journal.job(run, slot)["state"]
        if state in ("QUEUED", "PREPARING"):
            journal.change(run, slot, state, "EXPIRED", reason="STUDY_START_EXPIRED")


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
    from scripts.ops.autonomy_control_v1 import studien

    observer = None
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
        retry = bool(plan and state == "PREPARING")
        if retry:
            original = journal.unfinished_preparation(run, slot)
            if time.time() >= journal.deadline(run):
                journal.change(run, slot, state, "EXPIRED", reason="TEST_START_WINDOW_ENDED")
                return "EXPIRED"
        elif state in ("STARTING", "PREPARING"):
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
            if slot == 5 and plan:
                # The scheduled research channel is single-use. A resumed Paper
                # clock cannot reconstruct a missing independently witnessed prefix.
                require(studien.reservation(journal, run) is None, "STUDY_RESUME_REVIEW")
            require(
                host is not None and approval_digest(host, run, slot) == binding["local_approval"],
                "PAPER_APPROVAL_CHANGED",
            )
            require(not (root / "closeout.json").exists(), "PAPER_CLOSEOUT_READBACK_REQUIRED")
            window = json.loads((root / "window.json").read_bytes())
            start = window["started_at"]
            require(
                type(start) in (float, int)
                and binding["dispatch_at"] <= start <= time.time()
                and window["duration_seconds"] == DURATION
                and not (root / "STOP").exists()
                and time.time() < paper_end(root, start, DURATION, run.sha, pending_at=time.time()),
                "PAPER_ORIGINAL_WINDOW_REQUIRED",
            )
            clean_revision(run.sha)
            if plan:
                _recovery_guard(journal, run, plan)
            preflight()
            if plan:
                _restore_paper_profile(root, binding)
            require(
                verify_profile(profile_path(root), cfg) == binding["profile_digest"],
                "PAPER_PROFILE_CHANGED",
            )
            if run.manual:
                from .manual import before_start

                before_start(journal, run, host)
            digest = binding["profile_digest"]
            now = binding["dispatch_at"]
            command = ["resume", "--run-root", root]
            journal.change(run, slot, state, "STARTING", reason="PAPER_RESUME")
        else:
            if state != "QUEUED" and not retry:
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
                if plan:
                    _recovery_guard(journal, run, plan)
                    _preparation_paths(root, slot, retry)
                else:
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
                bound = dict(
                    config=cfg, scope=SCOPE, local_approval=approval_digest(host, run, slot)
                )
                if retry:
                    require(
                        {k: v for k, v in original.items() if k != "shadow"} == bound,
                        "PREPARATION_CHANGED",
                    )
                else:
                    journal.change(run, slot, state, "PREPARING", binding=bound)
            except Exception as exc:
                why = (
                    "PRIOR_SESSION_UNRESOLVED"
                    if isinstance(exc, sqlite3.IntegrityError)
                    else reason(exc)
                )
                journal.change(run, slot, state, state, reason=why)
                return state
            try:
                extra = {}
                if retry and slot in (1, 4) and "shadow" in original:
                    extra = original["shadow"]
                    require(
                        set(extra) == {"forecast", "guard_receipt"}, "SHADOW_PREPARATION_CHANGED"
                    )
                elif slot in (1, 4):
                    extra["forecast"] = _forecast(journal, run, slot, deadline, cfg)
                    extra["guard_receipt"] = _observe_preflight(journal, run, slot)
                    if plan:
                        journal.change(
                            run,
                            slot,
                            "PREPARING",
                            "PREPARING",
                            reason="SHADOW_INPUTS_BOUND",
                            binding=dict(bound, shadow=extra),
                        )
                command, digest = prepare(
                    slot, root, cfg, sources, host, lock, **({"recovering": True} if retry else {})
                )
                clean_revision(run.sha)
                require(selection(run, slot, sources) == cfg, "N5_CHANGED_DURING_PREPARATION")
                if plan:
                    _recovery_guard(journal, run, plan)
                    preflight()
                if run.manual:
                    from scripts.ops.paper_evidence_v1.scope import prepare_order

                    prepare_order(journal, run, slot, cfg, digest, deadline)
                    require(selection(run, slot, sources) == cfg, "N5_CHANGED_DURING_RELEASE")
                    before_start(journal, run, host)
                if slot in (4, 5) and plan:

                    def recheck_after_selection():
                        _recovery_guard(journal, run, plan)
                        preflight()
                        clean_revision(run.sha)
                        require(
                            selection(run, slot, sources) == cfg, "N5_CHANGED_DURING_PREPARATION"
                        )

                    observer = studien.prepared(
                        journal, run, slot, cfg, root, recheck=recheck_after_selection
                    )
                if run.research:
                    from .__main__ import dispatch_source

                    approval = dispatch_source(journal, run, run.sha)
                    require(approval, "STUDY_CLOCK_RELEASE")
                    if isinstance(approval, dict):
                        recheck_after_selection()
                        extra["study_start"] = approval
                now = time.time()
                require(run.created <= now < deadline, "TEST_START_WINDOW_ENDED")
            except SystemExit:
                if plan:
                    journal.change(run, slot, "PREPARING", "PREPARING", reason="SCHEDULER_HOLD")
                    return "PREPARING"
                journal.change(run, slot, "PREPARING", "BLOCKED", reason="SCHEDULER_HOLD")
                raise
            except Exception as exc:
                # No starter has been dispatched. Keep the original reservation
                # until its proofs are valid again or its acceptance window ends.
                if plan:
                    journal.change(run, slot, "PREPARING", "PREPARING", reason=reason(exc))
                    return "PREPARING"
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

            def start():
                from scripts.ops.paper_evidence_v1.scope import before_child

                before_child(journal, run, slot)
                if run.research and "study_start" in extra:
                    from .journal import check_study_start

                    check_study_start(run, slot, extra["study_start"])
                return call_starter(slot, command, lock)

            studien.dispatch(observer, root, start)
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


def _watched(action, journal, run, slot, local):
    try:
        outcome = action(journal, run, slot, local)
    except SystemExit:
        if not journal.plan(run):
            raise
        journal.note_hold(run, slot, "SCHEDULER_HOLD")
        return "SCHEDULER_HOLD"
    except Exception as exc:
        journal.note_hold(run, slot, reason(exc))
        raise
    if outcome in ("QUEUED", "PREPARING", "UNCERTAIN"):
        journal.note_hold(run, slot, journal.job(run, slot)["reason"] or outcome)
    return outcome


_independent = ContextVar("independent_lanes_only", default=False)


@contextmanager
def scheduling_scope(independent_only):
    """Keep the deployed synchronous input provider's three-argument interface."""
    token = _independent.set(_independent.get() or independent_only)
    try:
        yield
    finally:
        _independent.reset(token)


def dispatch(journal, run, host):
    with ThreadPoolExecutor(max_workers=len(SURFACES)) as pool:
        workers = {
            slot: pool.submit(_watched, drive, journal, run, slot, host)
            for slot in SURFACES
            if not _independent.get() or slot in (1, 2)
        }
        return {slot: _result(future) for slot, future in workers.items()}


def recover(journal, run, slot, approval):
    """Reconcile original output or continue via the bound Paper owner."""
    plan = journal.plan(run)
    require(plan and slot in plan["requested"], "SLOT_PLAN_REQUIRED")
    row = journal.job(run, slot)
    if row["state"] == "PREPARING":
        require(time.time() >= journal.deadline(run), "PREPARATION_NOT_EXPIRED")
        return drive(journal, run, slot, None)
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
        if (
            row["state"] == "STARTING"
            or row["reason"] in ("INTERRUPTED", f"SLOT_{slot}_EXIT_2")
            or (row["reason"] or "").startswith(f"SLOT_{slot}_EXIT_-")
        ):
            return drive(journal, run, slot, approval, resume=True)
    try:
        return drive(journal, run, slot, None, reconcile=True)
    except ValueError as exc:
        if slot not in (1, 4) or not approval or str(exc) != "SHADOW_READBACK_FAILED":
            raise
        # A verified incomplete ABORT can release just this scheduler lane.
        # No failed observation can be resumed as if its missing ticks existed.
        from .shadow_abort import resolve

        return resolve(journal, run, approval, slot=slot, automatic=True)["state"]


class BackgroundSlots(ThreadPoolExecutor):
    """Do not wait for a two-hour sibling before retrying a missing publication."""

    def __init__(self):
        super().__init__(max_workers=len(SURFACES))
        self.active = {}
        self.approvals = {}

    def recover_pending(self, journal, run, approval, *, allow_resume, independent_only=False):
        bound = (approval or self.approvals.get(run.id)) if allow_resume else None
        states = {}
        for slot in SURFACES:
            state = journal.job(run, slot)["state"]
            if state not in ("UNCERTAIN", "STARTING") and not (
                state == "PREPARING" and time.time() >= journal.deadline(run)
            ):
                continue
            previous = self.active.get(slot)
            if previous is not None:
                if not previous.done():
                    continue
                states[slot] = _result(previous)
                del self.active[slot]
            # Read back existing outcomes, but never resume a held study.
            permission = None if independent_only and slot not in (1, 2) else bound
            self.active[slot] = self.submit(_watched, recover, journal, run, slot, permission)
            states.setdefault(slot, "RECOVERY_PENDING")
        return states

    def schedule(self, journal, run, host):
        result = {}
        if host is not None and not run.manual:
            self.approvals[run.id] = LocalApproval(host.operator, host.approval)
        for slot in SURFACES:
            if _independent.get() and slot not in (1, 2):
                continue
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
                self.active[slot] = self.submit(_watched, drive, journal, run, slot, host)
            result[slot] = state
        return result
