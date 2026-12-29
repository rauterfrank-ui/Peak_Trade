"""Local Slot 3 consumer. GitHub supplies time and identity, never a Demo start."""

from scripts.ops.autonomy_control_v1.steuerung import replay_point
from scripts.ops.autonomy_control_v1 import steuerung as controller
from time import monotonic
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from src.ops.btc_demo_bounded_host_v1 import (
    BtcDemoHostStartV1,
    SLOT3_EVENT_CONFIG,
    scheduled_interruption_v1,
    validate_btc_demo_host_config_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.btc_demo_session_control_v1 import BoundedDemoSessionRegistrationV1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import (
    read_latest_budget_revision_read_only_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.recovery_v1 import lane_bindings_v1
from src.ops.slot3_demo_ranked_binding_v1 import ranked_demo_bound_v1
from src.ops.slot3_testnet_diagnostics_v1 import archive
from src.ops.slot3_testnet_diagnostics_v1.sources import check_file, decode, digest, token, utc
from . import host, manual
from .journal import Journal, REPO, Run, encode, has_plans, plan_for, require


def _read(path):
    return decode(check_file(path).read_bytes())


def _private(path):
    info = check_file(path).stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "TESTNET_PRIVATE_INPUT")
    return _read(path)


def _paths(queue, run):
    base = queue.root.parent
    session = run.session(3)
    return base / "slot3-requests" / session, base.parent / "slot3-einzelbetrieb" / session


def _sources(queue, run):
    """The same public generation as 1/2/4/5. No sibling outcome is needed."""
    parent = queue.root.parent / "inputs" / str(run.id)
    return _generation_sources(queue, run, _read(parent / "generation.json"))


def _generation_sources(queue, run, gen):
    """Validate one original capture. The operational caller always supplies its current file."""
    parent = queue.root.parent / "inputs" / str(run.id)
    require(
        gen["identity"] == run.identity()
        and re.fullmatch("capture-[a-f0-9]{32}", gen["folder"])
        and type(gen["round"]) is int
        and gen["round"] > 0,
        "SLOT3_GENERATION",
    )
    root = parent / gen["folder"]
    capture = _read(root / "market-capture.json")
    require(
        capture["source"] == "PUBLIC_OKX_EEA_FUTURES_AND_SWAP"
        and capture["revision"] == run.sha
        and capture["final_cap21_round"] == gen["round"]
        and not capture["missing_collections"]
        and capture["private_gets"] == capture["orders_sent"] == capture["permits_created"] == 0
        and run.created
        <= utc(capture["started_at_utc"])
        <= capture["final_observed_unix"]
        <= time.time(),
        "SLOT3_CAPTURE",
    )
    folders = [root / "topology", root / "ranking", root / f"cap21-{gen['round']}"]
    require(all(p.resolve() == p and p.is_dir() for p in folders), "SLOT3_N5")
    from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
        load_completed_selection_publication_v1,
        load_pending_selection_publication_v1,
        topology_integrity_digest_v1,
    )

    receipt = load_completed_selection_publication_v1(folders[0])
    require(
        receipt
        and not load_pending_selection_publication_v1(folders[0])
        and topology_integrity_digest_v1(receipt["topology"]) == receipt["topology_digest"]
        and receipt["topology"]["ranking_integrity_digest"] == gen["ranking"],
        "SLOT3_PUBLICATION",
    )
    return dict(
        generation=digest(gen), ranking=gen["ranking"], topology=receipt["topology_digest"]
    ), [
        "--topology",
        folders[0],
        "--ranking",
        folders[1],
        "--universe",
        folders[2],
        "--features",
        check_file(root / "features.json"),
        "--revision",
        run.sha,
    ]


def _guard(queue, run, *, recovery=False):
    from .__main__ import checked_run, github, requested_slots

    host.clean_revision(run.sha)
    try:
        host.preflight()
    except SystemExit as exc:
        raise RuntimeError("SCHEDULER_HOLD") from exc
    current = checked_run(run.id, run.sha, five=True)
    require(
        github("branches/main")["commit"]["sha"] == run.sha
        and current.identity() == run.identity()
        and current.attempt >= run.attempt
        and requested_slots(queue, run) == queue.plan(run)["requested"],
        "SLOT3_SOURCE_CHANGED",
    )
    for p in (
        queue.root.parent / "PAUSE",
        queue.root.parent.parent / "scheduled-learning-v1/PAUSE",
    ):
        require(not p.exists() and not p.is_symlink(), "LOCAL_PAUSE")
    if not recovery:
        require(time.time() < queue.deadline(run), "SLOT3_EXPIRED")


class HostReaped(subprocess.CalledProcessError):
    """The supervisor observed the end of its stalled child."""


def _call(module, args, lock, *, timeout=None, watch=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_"))}
    command = [str(REPO / "scripts/pt"), "-B", "-m", "scripts.ops." + module, *map(str, args)]
    options = dict(
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdout=subprocess.PIPE if timeout is not None else subprocess.DEVNULL,
        pass_fds=(lock.fileno(),),
    )
    if watch is not None:
        require(module == "run_btc_demo_bounded_host_v1" and timeout is None, "HOST_WATCH_SCOPE")
        with subprocess.Popen(command, **options) as child:
            with replay_point("host_wait", demo_lock=lock, handoff=watch[1:]) as heartbeat:
                code = _wait_host(child, *watch, lock, args, heartbeat=heartbeat)
        if code:
            raise subprocess.CalledProcessError(code, command)
        return None
    return subprocess.run(command, **options, timeout=timeout, check=True).stdout


def _nominate(queue, run, cfg, args, folder, lock):
    # The existing nomination owner checks the complete ranking, exclusions,
    # account universe, minimum lot and prepared host. No manual instrument.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "request.json"
        path.write_text(encode(cfg))
        raw = _call(
            "inspect_slot3_demo_nomination_v1",
            [*args, "--demo-config", path, "--prepare"],
            lock,
            timeout=queue.deadline(run) - time.time(),
        )
    reply = decode(raw)
    require(
        reply["authority"] == "NONE"
        and reply["preparation"]["status"] == "PREPARED_NO_START"
        and "manual_session_selection" not in reply,
        "SLOT3_NOMINATION",
    )
    return reply["prepared_pin"]


def _binding(cfg, sources):
    pin = cfg["fixed_pin"]
    bound = ranked_demo_bound_v1(pin, config=cfg)
    witness = pin["receipt"]
    require(
        "manual_selection" not in witness
        and witness["ranking_digest"] == sources["ranking"]
        and witness["topology_digest"] == sources["topology"],
        "SLOT3_NOMINATION_SOURCE",
    )
    return dict(
        **sources,
        config=digest(cfg),
        native=bound.venue_native_id,
        canonical=bound.instrument_id,
        selection=bound.selection_integrity_digest,
    )


def _transition(queue, run, prior, state, *, binding=None, result=None):
    allowed = {
        "QUEUED": {"WAIT_START", "EXPIRED"},
        "WAIT_START": {"STARTING", "EXPIRED"},
        "STARTING": {"RETURNED"},
    }
    require(state in allowed.get(prior["state"], ()), "SLOT3_TRANSITION")
    with queue.transaction() as db:
        require(plan_for(db, run) == prior, "SLOT3_CONFLICT")
        now = time.time()
        if state in ("WAIT_START", "STARTING"):
            deadline = db.execute("SELECT deadline FROM runs WHERE id=?", (run.id,)).fetchone()[0]
            require(run.created <= now < deadline, "SLOT3_EXPIRED")
        if state == "STARTING":
            require(
                not db.execute("SELECT 1 FROM slot_plans_v1 WHERE state='STARTING'").fetchone(),
                "SLOT3_UNRESOLVED",
            )
        db.execute(
            """UPDATE slot_plans_v1 SET state=?, binding=coalesce(?,binding),result=?,updated=?
                      WHERE run=?""",
            (
                state,
                encode(binding) if binding else None,
                encode(result) if result else None,
                now,
                run.id,
            ),
        )
        return plan_for(db, run)


def _terminal(run, root, binding, earliest, deadline):
    """Reconstruct terminal evidence without starting, recovering or writing a session."""
    snapshot = archive.collect(root, run.sha)
    archive.validate(snapshot, run.sha)
    identity = snapshot["identity"]
    progress = _read(root / "bounded-host-progress.json")
    require(
        identity["session"] == run.session(3)
        and identity["instrument"] == binding["native"]
        and identity["selection_digest"] == binding["selection"]
        and snapshot["canonical"] == binding["canonical"]
        and snapshot["selection_mode"] == "RANKED"
        and snapshot["ranking_digest"] == binding["ranking"]
        and snapshot["topology_digest"] == binding["topology"]
        and progress["operator_start_digest"] == binding["start"]
        and progress["registration_digest"] == identity["registration_digest"]
        and earliest <= utc(snapshot["started_at_utc"]) < deadline
        and snapshot["terminal"] in ("CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY"),
        "SLOT3_UNCONFIRMED",
    )
    return snapshot, progress


def _diagnostic(snapshot):
    report = archive.summarize(snapshot)
    require(report["status"] in ("OPEN", "VERIFIED"), "SLOT3_DIAGNOSTIC")
    # Only the public technical projection goes back to the schedule. Never a DDO input.
    return dict(
        source=snapshot["source_digest"],
        terminal=snapshot["terminal"],
        diagnostic=report["status"],
        instrument=snapshot["identity"]["instrument"],
    )


def readback(queue, run, row, deadline, now):
    """Verify a returned diagnostic against its original start and retained host evidence."""
    require(
        row["state"] == "RETURNED" and 3 in row["requested"] and row["session"] == run.session(3),
        "SLOT3_READBACK_SCOPE",
    )
    binding = decode(row["binding"])
    folder, root = _paths(queue, run)
    original = archive.read(folder / ("start-" + token(binding["start"]) + ".json"))
    cfg = validate_btc_demo_host_config_v1(original["prepared"])
    start = BtcDemoHostStartV1.from_record_v1(original["start"])
    sources, _ = _sources(queue, run)
    require(
        cfg["session_id"] == row["session"]
        and cfg["testnet_root"] == str(root)
        and cfg["repository_sha"] == run.sha
        and cfg["schema"] == SLOT3_EVENT_CONFIG
        and dict(_binding(cfg, sources), start=start.digest_v1()) == binding,
        "SLOT3_READBACK_BINDING",
    )
    # RETURNED overwrites the STARTING timestamp. Check the original ticket at
    # registration time, never against today's clock or a replacement inbox file.
    snapshot, progress = _terminal(run, root, binding, run.created, deadline)
    start.validate_v1(config=cfg, now_unix=utc(snapshot["started_at_utc"]))
    registration = BoundedDemoSessionRegistrationV1(
        session_id=row["session"],
        account_identity=cfg["account_identity"],
        instrument_id=binding["canonical"],
        native_id=binding["native"],
        started_at_utc=snapshot["started_at_utc"],
        operator_start_digest=binding["start"],
    )
    require(
        registration.digest_v1() == snapshot["identity"]["registration_digest"]
        and run.created <= utc(start.authorized_at_utc)
        and progress["status"] == snapshot["terminal"]
        and utc(snapshot["deadline_utc"])
        <= utc(progress["observed_at_utc"])
        <= row["updated"]
        <= now,
        "SLOT3_READBACK_REGISTRATION",
    )
    result = _diagnostic(snapshot)
    require(result == decode(row["result"]), "SLOT3_READBACK_CHANGED")
    return result


def _finish(queue, run, row, root):
    snapshot, _ = _terminal(run, root, decode(row["binding"]), row["updated"], queue.deadline(run))
    result = _diagnostic(snapshot)
    return _transition(queue, run, row, "RETURNED", result=result)["state"]


def _original_start(run, row, folder, root):
    binding = json.loads(row["binding"])
    require(re.fullmatch("[a-f0-9]{64}", binding["start"]), "SLOT3_START_DIGEST")
    original = archive.read(folder / ("start-" + binding["start"] + ".json"))
    start = BtcDemoHostStartV1.from_record_v1(original["start"])
    cfg = original["prepared"]
    validate_btc_demo_host_config_v1(cfg)
    sources = {k: binding[k] for k in ("generation", "ranking", "topology")}
    require(
        cfg["session_id"] == run.session(3)
        and cfg["testnet_root"] == str(root)
        and cfg["repository_sha"] == run.sha
        and cfg["schema"] == SLOT3_EVENT_CONFIG
        and dict(_binding(cfg, sources), start=start.digest_v1()) == binding,
        "SLOT3_RECOVERY_BINDING",
    )
    return original, start, cfg, binding


def _registration(queue, run, row, folder, root, previous):
    original, start, cfg, binding = _original_start(run, row, folder, root)
    budget = root / "testnet-state/budget-owner/owner"
    check_file(budget / "reservations.sqlite3")
    revision = read_latest_budget_revision_read_only_v1(
        budget, account_identity=cfg["account_identity"]
    )
    state = revision["state"]
    control = state["bounded_demo_session_control"]
    reg = BoundedDemoSessionRegistrationV1(**control["registration"])
    reg.validate_v1()
    now = time.time()
    start.validate_v1(config=cfg, now_unix=now, existing_registration=reg)
    began = utc(reg.started_at_utc)
    require(
        control["phase"] in ("RUNNING", "CLOSING")
        and reg.digest_v1() == control["registration_digest"]
        and state["execution_environment"] == "TESTNET"
        and reg.account_identity == cfg["account_identity"]
        and reg.native_id == binding["native"]
        and reg.instrument_id == binding["canonical"]
        and state["lane_bindings"]
        == lane_bindings_v1({"LANE_3": ranked_demo_bound_v1(cfg["fixed_pin"], config=cfg)})
        and row["updated"] <= began < queue.deadline(run)
        and utc(start.authorized_at_utc) <= began < utc(start.expires_at_utc)
        and began <= now
        and (
            previous is None
            or (
                previous["schema"] == "btc_demo_bounded_host_progress.v1"
                and previous["session_id"] == reg.session_id
                and previous["registration_digest"] == reg.digest_v1()
                and previous["operator_start_digest"] == start.digest_v1()
                and began <= utc(previous["observed_at_utc"]) <= now
            )
        ),
        "SLOT3_RECOVERY_REGISTRATION",
    )
    return original, start, cfg, revision, control, reg, now


def _progress_id(path):
    if not os.path.lexists(path):
        return None
    info = check_file(path).stat()
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def parent_wait_snapshot(queue, run, row):
    """The host can already have exited while its parent is still frozen."""
    folder, root = _paths(queue, run)
    slot = queue.root / "slot-3.lock"
    controller.require_held(slot, controller.file_id(slot.stat()))
    guards = (root / "bounded-host.lock", root / "testnet-state/budget-owner/owner/writer.lock")
    with check_file(guards[0]).open("rb") as host_lock:
        try:
            fcntl.flock(host_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return ("occupied", _host_snapshot(queue, run, row))
        with check_file(guards[1]).open("rb") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(queue.plan(run) == row, "HOST_BINDING_CHANGED")
            path = root / "bounded-host-progress.json"
            stamp = _progress_id(path)
            previous = _read(path) if stamp is not None else None
            if previous is not None and previous.get("status") in (
                "CONFIRMED_CLOSED",
                "CONFIRMED_NO_ENTRY",
            ):
                snapshot, _ = _terminal(
                    run, root, decode(row["binding"]), row["updated"], queue.deadline(run)
                )
                return ("terminal", stamp, _diagnostic(snapshot))
            require(
                previous is None
                or (
                    previous.get("status")
                    and previous["status"] != "CLOSE_UNCONFIRMED_HOLD_RETAINED"
                ),
                "HOST_TERMINAL",
            )
            _, start, _, revision, _, _, _ = _registration(queue, run, row, folder, root, previous)
            require(_progress_id(path) == stamp, "HOST_ADVANCED")
            return ("released", stamp, revision["digest"], start.digest_v1())


def _host_snapshot(queue, run, row, lock=None, args=None):
    folder, root = _paths(queue, run)
    path = root / "bounded-host-progress.json"
    stamp = _progress_id(path)
    previous = _read(path) if stamp is not None else None
    if previous is not None:
        require(
            previous.get("status")
            and previous["status"]
            not in ("CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY", "CLOSE_UNCONFIRMED_HOLD_RETAINED"),
            "HOST_TERMINAL",
        )
    original, start, cfg, revision, control, reg, now = _registration(
        queue, run, row, folder, root, previous
    )
    require(queue.plan(run) == row, "HOST_BINDING_CHANGED")
    if lock is not None:
        require(
            _private(args[1]) == cfg
            and _private(args[-1]) == original["start"]
            and os.path.samestat(os.fstat(lock.fileno()), (queue.root / "slot-3.lock").stat()),
            "HOST_BINDING_CHANGED",
        )
    for guard in (
        queue.root / "slot-3.lock",
        root / "bounded-host.lock",
        root / "testnet-state/budget-owner/owner/writer.lock",
    ):
        controller.require_held(guard, controller.file_id(guard.stat()))
    require(_progress_id(path) == stamp, "HOST_ADVANCED")
    deadline = utc(reg.deadline_utc)
    require(now < deadline + cfg["close_confirmation_timeout_seconds"], "HOST_WINDOW_ENDED")
    closing = control["phase"] == "CLOSING" or now >= deadline
    return (stamp, revision["digest"], start.digest_v1(), closing)


def _wait_host(child, queue, run, row, lock, args, *, heartbeat=None):
    """Wait for this child only. A timeout alone never proves an interruption."""
    progress = _paths(queue, run)[1] / "bounded-host-progress.json"
    since = monotonic()
    stamp = None
    candidate = None
    reported = None
    stopping = False
    while True:
        try:
            code = child.wait(timeout=5)
            if stopping and code:
                raise HostReaped(code, child.args)
            return code
        except subprocess.TimeoutExpired:
            pass
        try:
            if heartbeat is not None:
                heartbeat(stopping)
            # A requested kill is not an exit. Keep the inherited slot under
            # custody until waitpid has actually collected this very child.
            require(not stopping, "WAIT_HOST_EXIT")
            current = _progress_id(progress)
            if current != stamp:
                since, stamp, candidate = monotonic(), current, None
                continue
            if monotonic() - since < 30:
                continue
            snapshot = _host_snapshot(queue, run, row, lock, args)
            # Closing has only 120 s for detection, restart and reconciliation.
            silent, confirm = (30, 15) if snapshot[-1] else (180, 120)
            if monotonic() - since < silent:
                continue
            plan = controller.host_plan(run.sha)
            if candidate is None or candidate[:2] != (snapshot, plan):
                candidate = (snapshot, plan, monotonic())
                continue
            if monotonic() - candidate[2] < confirm or child.poll() is not None:
                continue
            with controller.host_intervention(queue, run, row, plan) as reserve:
                host.clean_revision(run.sha)
                require(
                    _host_snapshot(queue, run, row, lock, args) == snapshot
                    and controller.host_plan(run.sha) == plan
                    and not controller.paused(),
                    "HOST_ADVANCED",
                )
                if child.poll() is not None:
                    return child.returncode
                reserve()
                require(
                    controller.host_plan(run.sha) == plan
                    and _host_snapshot(queue, run, row, lock, args) == snapshot
                    and not controller.paused()
                    and _progress_id(progress) == stamp,
                    "HOST_ADVANCED",
                )
                child.kill()
                stopping = True
        except Exception as exc:
            # Missing or changing evidence, a busy controller or a revoked plan:
            # keep ownership of the child and require a fresh observation.
            candidate = None
            reason = host.reason(exc)
            if reason != reported:
                try:
                    queue.note_hold(run, 3, reason)
                    reported = reason
                except Exception:
                    # An unavailable journal cannot authorize an intervention.
                    pass


def _run_host(queue, run, row, config, auth, lock):
    try:
        _call(
            "run_btc_demo_bounded_host_v1",
            ["--config", config, "--run", "--operator-start", auth],
            lock,
            **(
                {"watch": (queue, run, row)}
                if controller.supervised_demo(queue.root.parent, run.sha)
                else {}
            ),
        )
    except subprocess.CalledProcessError:
        # Only the actual host's exit can start the gap here, never a failed gh command.
        _recover(queue, run, row, *_paths(queue, run), lock, exited_at=time.time())
        raise


def _recover_budget_journal(queue, run, row, folder, root, lock):
    """Use only the original budget owner, under the slot and host locks."""
    budget = root / "testnet-state/budget-owner/owner"
    db = budget / "reservations.sqlite3"
    if not controller.hot_rollback(db):
        return
    from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import (
        DurableBudgetStoreV1,
    )

    _, _, cfg, _ = _original_start(run, row, folder, root)
    _guard(queue, run, recovery=True)
    require_nonlive_write_paths_v1(folder, root, budget / "writer.lock", root / "bounded-host.lock")
    check_file(budget / "writer.lock")
    require(
        os.path.samestat(os.fstat(lock.fileno()), (queue.root / "slot-3.lock").stat()),
        "SLOT_LOCK_CHANGED",
    )
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with check_file(root / "bounded-host.lock").open("rb") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(queue.plan(run) == row and not controller.paused(), "SLOT3_RECOVERY_CHANGED")
        if controller.hot_rollback(db):
            owner = DurableBudgetStoreV1(
                budget, account_identity=cfg["account_identity"], mode="recover"
            )
            try:
                owner.load()
            finally:
                owner.close()


def _recover(queue, run, row, folder, root, lock, *, exited_at=None):
    """Only a registered host can consume an expired original start."""
    # SQLite must finish any hot rollback before read-only admission.
    _recover_budget_journal(queue, run, row, folder, root, lock)
    # The child has exited or tick has reacquired its inherited slot lock.
    # End the replayable phase before any call capable of resuming a host.
    with replay_point("handoff_readback", demo_lock=lock, handoff=(run, row)):
        progress = root / "bounded-host-progress.json"
        if progress.exists() or progress.is_symlink():
            previous = _read(progress)
            # A partial receipt is readback-only. The original archive verifier
            # must independently prove completion before the lane is released.
            if not previous.get("status") or previous["status"] in (
                "CONFIRMED_CLOSED",
                "CONFIRMED_NO_ENTRY",
                "CLOSE_UNCONFIRMED_HOLD_RETAINED",
            ):
                return _finish(queue, run, row, root)
        else:
            previous = None
        original, start, cfg, revision, control, reg, now = _registration(
            queue, run, row, folder, root, previous
        )
    # The child inherits slot-3.lock. We either observed its exit or have
    # reacquired the lock and verified its last nonterminal progress.
    proof = None
    if control["phase"] == "RUNNING":
        observed = exited_at
        if observed is None and (previous or now >= utc(start.expires_at_utc)):
            observed = now
        proof = scheduled_interruption_v1(root, reg, revision["digest"], observed_exit=observed)
        if proof:
            require(
                utc(proof["at"]) <= now
                and (not previous or utc(previous["observed_at_utc"]) <= utc(proof["at"])),
                "SLOT3_RECOVERY_PROGRESS_CHANGED",
            )
    if exited_at is not None:
        return "INTERRUPTED"
    # Even loss of the database between the check and the original CLI must
    # never turn recovery into a fresh registration. Never mint a new ticket.
    if now < utc(start.expires_at_utc):
        return "WAIT_REGISTERED_RECOVERY"
    end = utc(reg.deadline_utc) + cfg["close_confirmation_timeout_seconds"]
    require(proof or now < end, "SLOT3_RECOVERY_WINDOW_ENDED")
    require_nonlive_write_paths_v1(folder, root)
    _guard(queue, run, recovery=True)
    path = folder / "prepared.json"
    require(not path.is_symlink(), "SLOT3_REDIRECT")
    host.immutable_json_v1(path, cfg)
    require(_private(path) == cfg, "SLOT3_RECOVERY_BINDING")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        config, auth = Path(temp) / "config.json", Path(temp) / "start.json"
        config.write_text(encode(cfg))
        auth.write_text(encode(original["start"]))
        config.chmod(0o600)
        auth.chmod(0o600)
        require(
            queue.plan(run) == row and now <= time.time() and (proof or time.time() < end),
            "SLOT3_RECOVERY_CHANGED",
        )
        _run_host(queue, run, row, config, auth, lock)
    with replay_point("handoff_readback", demo_lock=lock, handoff=(run, row)):
        return _finish(queue, run, row, root)


def _delegated_start(queue, run, supplied, prepared, binding):
    """One local opt-in per UTC schedule day, never a permission from GitHub."""
    path = queue.root.parent / "slot3-delegation.json"
    if not os.path.lexists(path):
        return None
    grant = _private(path)
    now = time.time()
    day = datetime.fromtimestamp(run.created, timezone.utc).date().isoformat()
    require(
        set(grant)
        == {
            "scope",
            "revision",
            "template_digest",
            "days",
            "native_ids",
            "valid_from",
            "expires",
            "duration_seconds",
            "close_at_end",
        }
        and grant["scope"] == "DELEGATE_SCHEDULED_SLOT3_TESTNET_V1"
        and grant["revision"] == run.sha == supplied["repository_sha"]
        and not run.manual
        and grant["template_digest"] == digest(supplied)
        and type(grant["days"]) is list
        and day in grant["days"]
        and type(grant["native_ids"]) is list
        and binding["native"] in grant["native_ids"]
        and type(grant["duration_seconds"]) is int
        and grant["duration_seconds"] == 7200
        and grant["close_at_end"] is True
        and utc(grant["valid_from"]) <= run.created <= now < utc(grant["expires"]),
        "SLOT3_DELEGATION_SCOPE",
    )
    budget = Path(supplied["entry_budget_policy_path"])
    require(
        budget.is_absolute()
        and budget.resolve() == budget
        and sha256(budget.read_bytes()).hexdigest() == supplied["entry_budget_policy_sha256"],
        "SLOT3_DELEGATION_BUDGET",
    )
    until = min(now + 300, utc(grant["expires"]), queue.deadline(run))

    def stamp(value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()

    receipt = BtcDemoHostStartV1(
        run.session(3), digest(prepared), stamp(now), stamp(until), binding["native"]
    )
    receipt.validate_v1(config=prepared, now_unix=now)
    return path, grant, asdict(receipt), day


def process(queue, run, template, lock):
    row = queue.plan(run)
    require(row is not None, "SLOT3_PLAN_REQUIRED")
    folder, root = _paths(queue, run)
    if row["state"] == "STARTING":
        return _recover(queue, run, row, folder, root, lock)
    if row["state"] not in ("QUEUED", "WAIT_START"):
        return row["state"]
    if time.time() >= queue.deadline(run):
        return _transition(queue, run, row, "EXPIRED")["state"]
    if row["state"] == "QUEUED":
        with replay_point("queued_preflight", demo_lock=lock):
            _guard(queue, run)
    else:
        _guard(queue, run)
    require_nonlive_write_paths_v1(folder, root)
    require(not root.exists() and not root.is_symlink(), "SLOT3_ALREADY_PRESENT")
    if not (queue.root.parent / "inputs" / str(run.id) / "generation.json").exists():
        return "WAIT_PUBLIC_INPUT"
    sources, args = _sources(queue, run)
    archive.directory(folder)
    supplied = _private(template)
    require(
        not {"fixed_pin", "session_id", "testnet_root"}.intersection(supplied),
        "SLOT3_TEMPLATE_OVERRIDE",
    )
    cfg = dict(supplied, session_id=run.session(3), testnet_root=str(root), fixed_pin={})
    validate_btc_demo_host_config_v1(cfg)
    require(
        cfg["schema"] == SLOT3_EVENT_CONFIG and cfg["repository_sha"] == run.sha, "SLOT3_TEMPLATE"
    )
    path = folder / "prepared.json"
    if row["state"] == "QUEUED":
        require(not path.exists() and not path.is_symlink(), "SLOT3_UNBOUND_PREPARATION")
        pin = _nominate(queue, run, cfg, args, folder, lock)
        nominated = dict(cfg, fixed_pin=pin)
        binding = _binding(nominated, sources)
        require(_sources(queue, run)[0] == sources, "SLOT3_DRIFT")
        # Account-bound terms stay private. The shared journal only receives the digest.
        archive.publish(folder / (binding["selection"] + ".json"), pin)
        row = _transition(queue, run, row, "WAIT_START", binding=binding)
    expected = json.loads(row["binding"])
    require(re.fullmatch("[a-f0-9]{64}", expected["selection"]), "SLOT3_PIN")
    pin = archive.read(folder / (expected["selection"] + ".json"))
    require(_binding(dict(cfg, fixed_pin=pin), sources) == expected, "SLOT3_BINDING_CHANGED")
    require(not path.is_symlink(), "SLOT3_REDIRECT")
    host.immutable_json_v1(path, dict(cfg, fixed_pin=pin))
    prepared = _private(path)
    require(prepared == dict(cfg, fixed_pin=prepared["fixed_pin"]), "SLOT3_TEMPLATE_CHANGED")
    binding = _binding(prepared, sources)
    require(expected == binding, "SLOT3_BINDING_CHANGED")
    ticket = folder / "operator-start.json"
    delegated = None
    if os.path.lexists(ticket):
        record = _private(ticket)
    else:
        delegated = _delegated_start(queue, run, supplied, prepared, binding)
        if delegated is None:
            return "WAIT_START"
        grant_path, grant, record, day = delegated
    start = BtcDemoHostStartV1.from_record_v1(record)
    start.validate_v1(config=prepared, now_unix=time.time())
    require(row["updated"] <= utc(start.authorized_at_utc), "SLOT3_EARLY_START")
    # Pass copies of the validated bytes, never mutable pointers from the inbox.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        config = Path(temp) / "config.json"
        auth = Path(temp) / "start.json"
        config.write_text(encode(prepared))
        auth.write_text(encode(record))
        config.chmod(0o600)
        auth.chmod(0o600)
        _guard(queue, run)
        require(
            _sources(queue, run)[0] == sources and not root.exists() and not root.is_symlink(),
            "SLOT3_DRIFT",
        )
        start.validate_v1(config=prepared, now_unix=time.time())
        if delegated is not None:
            # Serialized by tick's slot lock. An interrupted reservation can only
            # resume for the same run, policy and exact prepared configuration.
            claims = archive.directory(queue.root.parent / "slot3-delegated-days")
            claim = dict(run=run.identity(), grant=digest(grant), config=digest(prepared))
            archive.publish(claims / (day + ".json"), claim)
            archive.publish(folder / ("delegated-" + start.digest_v1() + ".json"), claim)
            _guard(queue, run)
            require(
                not os.path.lexists(ticket)
                and _private(grant_path) == grant
                and _private(template) == supplied
                and _private(path) == prepared
                and _sources(queue, run)[0] == sources
                and not os.path.lexists(root)
                and sha256(Path(supplied["entry_budget_policy_path"]).read_bytes()).hexdigest()
                == supplied["entry_budget_policy_sha256"],
                "SLOT3_DELEGATION_CHANGED",
            )
            start.validate_v1(config=prepared, now_unix=time.time())
        archive.publish(
            folder / ("start-" + start.digest_v1() + ".json"), dict(start=record, prepared=prepared)
        )
        row = _transition(
            queue, run, row, "STARTING", binding=dict(binding, start=start.digest_v1())
        )
        _run_host(queue, run, row, config, auth, lock)
    with replay_point("handoff_readback", demo_lock=lock, handoff=(run, row)):
        return _finish(queue, run, row, root)


def tick(queue, revision, template):
    path = queue.root / "slot-3.lock"
    with replay_point("preflight"):
        require_nonlive_write_paths_v1(path)
    with path.open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with replay_point("plan_scan", demo_lock=lock), queue.transaction() as db:
            if not has_plans(db):
                return controller.bind_publication({})
            rows = db.execute("""SELECT r.* FROM runs r JOIN slot_plans_v1 p ON p.run=r.id
                WHERE p.state IN ('QUEUED','WAIT_START','STARTING')
                ORDER BY p.state='STARTING' DESC,r.id""").fetchall()
        result = {}
        for row in rows:
            try:
                source = json.loads(row["source"])
                run = Run(row["id"], revision, source[-1], row["first_attempt"])
                require(run.identity() == row["source"], "SLOT3_REVISION")
                try:
                    result[run.id] = process(queue, run, template, lock)
                except Exception as exc:
                    queue.note_hold(run, 3, host.reason(exc))
                    raise
                if result[run.id].startswith("WAIT_"):
                    queue.note_hold(run, 3, result[run.id])
            except Exception as exc:
                result[row["id"]] = dict(status="BLOCKED", reason=host.reason(exc))
        return controller.bind_publication(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    queue = Journal(manual.BASE / "receiver")
    while True:
        try:
            if args.serve:
                from scripts.ops.autonomy_control_v1.steuerung import work_section

                with work_section(manual.BASE, "testnet", args.approved_sha):
                    result = tick(queue, args.approved_sha, args.template)
            else:
                result = tick(queue, args.approved_sha, args.template)
        except Exception as exc:
            result = dict(status="BLOCKED", reason=host.reason(exc))
        print(encode({str(k): v for k, v in result.items()}), flush=True)
        if not args.serve:
            return 2 if "BLOCKED" in encode(result) else 0
        # A confirmed interruption can be inside the short close-only window.
        reaped = any(
            isinstance(v, dict) and v.get("reason") == HostReaped.__name__ for v in result.values()
        )
        time.sleep(1 if reaped else 60)


if __name__ == "__main__":
    raise SystemExit(main())
