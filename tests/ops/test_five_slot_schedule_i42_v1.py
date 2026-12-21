"""I42. Exercise actual routing and readback with no network, keys or running service."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
import subprocess

import pytest
import yaml

from scripts.ops import admit_scheduled_learning_v1 as admission
from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.scheduled_test_slots_v1 import __main__ as cli, host, journal, testnet
from tests.ops.test_prepare_scheduled_learning_v1 import series as series
from tests.ops.test_scheduled_test_slots_v1 import (
    env as env,
    approved as approved,
    fake_starters,
    REV,
    NOW,
)
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared as prepared
from tests.ops.test_slot3_ranked_xperp_session_v1 import ranked_config as ranked_config

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def write(path, body):
    path.write_text(json.dumps(body))
    path.chmod(0o600)


def stamp(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def choose(env, *slots):
    env.data["display_title"] = journal.FIVE_SLOT_TITLE
    data = dict(revision=REV, assignments=journal.assignments(list(slots)))
    write(env.j.root / "active-slots.json", data)
    return data


def test_workflow_is_only_a_clock(tmp_path):
    raw = (journal.REPO / journal.WORKFLOW).read_text()
    workflow = yaml.load(raw, Loader=yaml.BaseLoader)
    assert workflow["on"] == {"schedule": [{"cron": "23 16 * * *"}]}
    assert workflow["permissions"] == {} and workflow["run-name"] == journal.FIVE_SLOT_TITLE
    assert "ETH" not in raw and "uses:" not in raw and "secrets." not in raw
    (job,) = workflow["jobs"].values()
    (step,) = job["steps"]
    summary = tmp_path / "summary"
    args = dict(
        GITHUB_EVENT_NAME="schedule",
        GITHUB_REPOSITORY=journal.PROJECT,
        GITHUB_REF="refs/heads/main",
        GITHUB_SHA=REV,
        GITHUB_RUN_ID="124",
        GITHUB_STEP_SUMMARY=str(summary),
    )
    for k, v in [
        ("GITHUB_EVENT_NAME", "push"),
        ("GITHUB_REF", "refs/heads/x"),
        ("GITHUB_RUN_ID", "-42"),
        ("GITHUB_SHA", ""),
    ]:
        assert subprocess.run(["bash", "-c", step["run"]], env={**args, k: v}).returncode
    assert not summary.exists()
    subprocess.run(["bash", "-c", step["run"]], env=args, check=True)
    assert "124" in summary.read_text()


@pytest.mark.parametrize("slot", journal.ALL_SLOTS)
def test_independent_publication_and_selection(env, approved, monkeypatch, slot):
    choose(env, slot)
    calls = fake_starters(env, monkeypatch)
    result = cli.poll(env.j, REV, approved)[124]
    assert set(result) == set(journal.ALL_SLOTS)
    assert result[slot] == ("QUEUED" if slot == 3 else "RETURNED")
    assert all(value == "NOT_REQUESTED" for n, value in result.items() if n != slot)
    assert {s for s, _ in calls} == ({slot} if slot != 3 else set())
    count = len(calls)
    env.data["run_attempt"] = 2
    assert cli.poll(journal.Journal(env.j.root), REV, approved)[124] == result
    assert len(calls) == count
    assert env.j.plan(env.run)["requested"] == [slot]
    assert {job["slot"]: job["state"] for job in env.j.status()} == result
    assert len({env.run.session(k) for k in result}) == 5


def test_one_failure_does_not_hide_the_other_four(env, approved, monkeypatch):
    env.data["display_title"] = journal.FIVE_SLOT_TITLE
    fake_starters(env, monkeypatch, interrupted=4)
    assert cli.poll(env.j, REV, approved)[124] == {
        1: "RETURNED",
        2: "RETURNED",
        3: "QUEUED",
        4: "UNCERTAIN",
        5: "RETURNED",
    }
    assert env.j.plan(env.run)["requested"] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("slots", [[], [True], [2, 2], [6], ["3"], [1.0], None])
def test_bad_plan_leaves_no_jobs(env, slots):
    env.data["display_title"] = journal.FIVE_SLOT_TITLE
    write(env.j.root / "active-slots.json", dict(revision=REV, slots=slots))
    with pytest.raises(ValueError):
        cli.poll(env.j, REV)
    assert env.j.status() == []


def test_frozen_plan_rejects_reassignment_and_downgrade(env):
    data = choose(env, 3)
    path = env.j.root / "active-slots.json"
    assert cli.poll(env.j, REV) == {124: "ENQUEUED"}
    data["assignments"][2]["surface"] = "SHADOW"
    write(path, data)
    with pytest.raises(ValueError, match="ASSIGNMENT"):
        cli.poll(env.j, REV)
    choose(env, 1, 2)
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        cli.poll(env.j, REV)
    env.data["display_title"] = "other"
    with pytest.raises(ValueError, match="TITLE"):
        cli.poll(env.j, REV)
    assert env.j.plan(env.run)["requested"] == [3]


def test_atomic_rollback_and_old_identity(env, monkeypatch):
    choose(env, 1, 3)
    old = journal.plan_for

    def fail(db, run):
        assert old(db, run)["requested"] == [1, 3]
        raise ValueError("INTERRUPTED")

    with monkeypatch.context() as mp:
        mp.setattr(journal, "plan_for", fail)
        with pytest.raises(ValueError, match="INTERRUPTED"):
            cli.poll(env.j, REV)
    assert env.j.status() == []
    env.j.enqueue(env.run)
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        cli.poll(env.j, REV)
    assert env.j.plan(env.run) is None


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_cold_automatic_reconciliation_after_start_deadline(env, approved, monkeypatch, slot):
    choose(env, slot)
    calls = fake_starters(env, monkeypatch)
    cli.poll(env.j, REV)
    with monkeypatch.context() as patch:

        def crash(*args):
            raise KeyboardInterrupt

        patch.setattr(host, "read_completion", crash)
        with pytest.raises(KeyboardInterrupt):
            host.drive(env.j, env.run, slot, approved)
    count = len(calls)
    env.clock.now = NOW + 7300
    with host.BackgroundSlots() as pool:
        cli.poll(env.j, REV, workers=pool)
        assert pool.active[slot].result() == "RECONCILED"
    assert env.j.job(env.run, slot)["state"] == "RECONCILED" and len(calls) == count


@pytest.mark.parametrize("slot", [2, 5])
def test_resume_in_original_window_only(env, approved, monkeypatch, slot):
    choose(env, slot)
    calls = fake_starters(env, monkeypatch, interrupted=slot)
    cli.poll(env.j, REV, approved)
    env.clock.now = NOW + 3601
    with host.BackgroundSlots() as pool:
        cli.poll(env.j, REV, approved, pool)
        assert pool.active[slot].result() == "RETURNED"
    assert calls[-1] == (slot, ["resume", "--run-root", str(env.j.root / env.run.session(slot))])
    assert len(calls) == 3


def test_changed_selection_does_not_restart_interrupted_paper(env, approved, monkeypatch):
    choose(env, 2)
    calls = fake_starters(env, monkeypatch, interrupted=2)
    cli.poll(env.j, REV, approved)
    count = len(calls)
    env.clock.now = NOW + 3601
    choose(env, 5)
    with host.BackgroundSlots() as pool:
        cli.poll(env.j, REV, approved, pool)
        assert host._result(pool.active[2]).startswith("WORKER_ERROR:")
    assert env.j.job(env.run, 2)["state"] == "UNCERTAIN" and len(calls) == count


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_individual_research_uses_only_selected_slot(env, monkeypatch, slot):
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    choose(env, slot)
    cli.poll(env.j, REV)
    monkeypatch.setattr(admission, "BASE", env.folder)
    monkeypatch.setattr(admission, "checked_run", cli.checked_run)
    visited = []

    def consume(run, number, entry, *, research):
        assert research and entry["session"] == run.session(slot)
        visited.append(number)
        return []

    monkeypatch.setattr(admission, "_slot", consume)
    slots = admission._series(REV, 124, research=True)
    assert visited == [slot] and slots[str(slot)] == []
    assert all(
        slots[str(i)][0]["status"] == "NOT_REQUESTED" for i in journal.ALL_SLOTS if i != slot
    )


@pytest.fixture
def demo(env, ranked_config, monkeypatch):
    env.folder = env.folder / "deployment"
    env.folder.mkdir()
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    choose(env, 3)
    cli.poll(env.j, REV)
    monkeypatch.setattr(testnet, "time", env.clock)
    monkeypatch.setattr(review, "time", env.clock)
    folder, root = testnet._paths(env.j, env.run)
    template = env.folder / "template.json"
    config = dict(ranked_config, repository_sha=REV, schema=testnet.SLOT3_EVENT_CONFIG)
    pin = config.pop("fixed_pin")
    config.pop("session_id")
    config.pop("testnet_root")
    write(template, config)
    rec = pin["receipt"]
    rec.update(session=env.run.session(3), revision=REV)
    pin["receipt_digest"] = testnet.digest(rec)
    parent = env.folder / "inputs" / "124"
    parent.mkdir(parents=True)
    write(parent / "generation.json", {})
    inputs = dict(
        generation="d" * 64, ranking=rec["ranking_digest"], topology=rec["topology_digest"]
    )
    monkeypatch.setattr(testnet, "_sources", lambda *a: (inputs, []))
    calls = []

    def invoke(module, args, lock, **kwargs):
        calls.append(module)
        if module == "inspect_slot3_demo_nomination_v1":
            assert "--prepare" in args and "--manual-native-id" not in args
            return json.dumps(
                dict(
                    authority="NONE", preparation=dict(status="PREPARED_NO_START"), prepared_pin=pin
                )
            )
        assert module == "run_btc_demo_bounded_host_v1" and "--run" in args
        assert testnet._read(args[1]) == testnet._read(folder / "prepared.json")
        assert testnet._read(args[-1]) == testnet._read(folder / "operator-start.json")
        raise RuntimeError("INTERRUPTED")

    monkeypatch.setattr(testnet, "_call", invoke)

    def tick():
        return testnet.tick(env.j, REV, template)[124]

    assert tick() == "WAIT_START"
    cfg = testnet._read(folder / "prepared.json")
    start = testnet.BtcDemoHostStartV1(
        env.run.session(3),
        testnet.digest(cfg),
        stamp(NOW + 1),
        stamp(NOW + 61),
        rec["contract"]["native_id"],
    )
    return tick, folder, root, start, calls, inputs


def test_slot3_wait_restore_stop_expire(env, demo):
    tick, folder, root, start, calls, _ = demo
    path = folder / "prepared.json"
    original = path.read_bytes()
    path.unlink()
    assert tick() == "WAIT_START" and path.read_bytes() == original
    assert len(calls) == 1
    write(folder / "operator-start.json", asdict(start))
    (env.folder / "PAUSE").touch()
    assert tick()["reason"] == "LOCAL_PAUSE"
    (env.folder / "PAUSE").unlink()
    env.clock.now = NOW + 3600
    assert tick() == "EXPIRED" and not root.exists()
    assert len(calls) == 1


def test_slot3_public_generation(series, monkeypatch):
    s = series
    monkeypatch.setattr(testnet, "time", s.clock)
    path = s.folder / "inputs" / str(s.run.id) / "generation.json"
    generation = testnet._read(path)
    features = path.parent / generation["folder"] / "features.json"
    if not features.exists():
        write(features, {})
    sources, args = testnet._sources(s.j, s.run)
    assert sources["ranking"] == generation["ranking"] and features in args
    write(path, dict(generation, identity="other"))
    with pytest.raises(ValueError, match="SLOT3_GENERATION"):
        testnet._sources(s.j, s.run)


def test_slot3_repeat_guard_and_private_template(env, demo, monkeypatch):
    tick, folder, root, start, calls, _ = demo
    env.data["run_attempt"] = 2
    assert tick() == "WAIT_START"
    with monkeypatch.context() as m:
        m.setattr(host, "kill_switch_should_block_trading", lambda: True)
        assert tick()["reason"] == "SCHEDULER_HOLD"
    choose(env, 2)
    assert tick()["reason"] == "SLOT3_SOURCE_CHANGED"
    choose(env, 3)
    template = env.folder / "template.json"
    write(template, dict(testnet._read(template), fixed_pin={}))
    assert tick()["reason"] == "SLOT3_TEMPLATE_OVERRIDE"
    assert not root.exists() and len(calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        dict(session_id="foreign"),
        dict(duration_seconds=1),
        dict(native_id="ANY"),
        dict(execution_environment="LIVE"),
        dict(prepared_config_digest="0" * 64),
    ],
)
def test_wrong_start_never_runs(demo, change):
    tick, folder, root, start, calls, _ = demo
    write(folder / "operator-start.json", asdict(replace(start, **change)))
    assert tick()["status"] == "BLOCKED" and not root.exists() and len(calls) == 1


@pytest.fixture
def returned(env, demo, monkeypatch, request):
    tick, folder, root, start, calls, _ = demo
    write(folder / "operator-start.json", asdict(start))
    assert tick()["reason"] == "INTERRUPTED"
    assert env.j.plan(env.run)["state"] == "STARTING"
    assert tick()["status"] == "BLOCKED" and len(calls) == 2
    binding = json.loads(env.j.plan(env.run)["binding"])
    registration = testnet.BoundedDemoSessionRegistrationV1(
        session_id=start.session_id,
        account_identity=testnet._private(folder / "prepared.json")["account_identity"],
        instrument_id=binding["canonical"],
        native_id=start.native_id,
        started_at_utc=stamp(NOW + 2),
        operator_start_digest=start.digest_v1(),
    )
    root.mkdir(parents=True)
    write(
        root / "bounded-host-progress.json",
        dict(
            operator_start_digest=start.digest_v1(),
            registration_digest=registration.digest_v1(),
            observed_at_utc=registration.deadline_utc,
            status="CONFIRMED_NO_ENTRY",
        ),
    )
    snapshot = dict(
        branch=testnet.archive.BRANCH,
        version=testnet.archive.VERSION,
        revision=REV,
        identity=dict(
            session=start.session_id,
            lane="LANE_3",
            environment="TESTNET",
            instrument=start.native_id,
            selection_digest=binding["selection"],
            registration_digest=registration.digest_v1(),
        ),
        authority="NONE",
        learning_export=False,
        source_digest="c" * 64,
        duration_seconds=7200,
        canonical=binding["canonical"],
        selection_mode="RANKED",
        ranking_digest=binding["ranking"],
        topology_digest=binding["topology"],
        started_at_utc=stamp(NOW + 2),
        deadline_utc=registration.deadline_utc,
        terminal="CONFIRMED_NO_ENTRY",
    )
    monkeypatch.setattr(testnet.archive, "collect", lambda *_: snapshot)
    diagnostic = getattr(request, "param", "VERIFIED")
    monkeypatch.setattr(testnet.archive, "summarize", lambda _: dict(status=diagnostic))
    env.clock.now = NOW + 7300
    snapshot["identity"]["instrument"] = "FOREIGN"
    assert tick()["status"] == "BLOCKED"
    snapshot["identity"]["instrument"] = start.native_id
    assert tick() == "RETURNED"
    assert testnet.tick(env.j, REV, folder) == {} and len(calls) == 2
    monkeypatch.setattr(admission, "BASE", env.folder)
    monkeypatch.setattr(admission, "checked_run", cli.checked_run)
    monkeypatch.setattr(admission, "_slot", lambda *a, **kw: pytest.fail("Not a research input"))
    return snapshot


@pytest.mark.parametrize("returned", ["VERIFIED", "OPEN"], indirect=True)
def test_slot3_no_repeat_after_unknown_outcome(env, demo, returned):
    _, folder, _, start, calls, _ = demo
    (folder / "operator-start.json").unlink()
    (folder / "prepared.json").unlink()
    env.clock.now += 86400
    result = admission._series(REV, 124, research=True)["3"][0]
    assert result["status"] == "TESTNET_DIAGNOSTIC" and result["native"] == start.native_id
    assert result["terminal"] == "CONFIRMED_NO_ENTRY"
    assert result["diagnostic"] == testnet.archive.summarize(returned)["status"]
    assert result["admitted"] is result["learning_export"] is False
    assert result["source"] == returned["source_digest"] and len(calls) == 2


@pytest.mark.parametrize(
    "field",
    [
        "source",
        "terminal",
        "diagnostic",
        "instrument",
        "extra",
        "duplicate",
        "config",
        "generation",
        "native",
        "canonical",
        "selection",
        "ranking",
        "topology",
        "start",
        "ticket",
        "redirect",
        "registration",
        "progress",
        "start_window",
        "revision",
        "manual",
        "updated",
        "unconfirmed",
        "archive",
        "during_read",
    ],
)
def test_returned_diagnostic_never_trusts_the_journal(env, demo, returned, monkeypatch, field):
    _, folder, root, start, calls, _ = demo
    row = env.j.plan(env.run)
    binding, result = (json.loads(row[k]) for k in ("binding", "result"))
    ticket = folder / ("start-" + start.digest_v1() + ".json")
    if field in binding:
        binding[field] = "0" * 64
    elif field == "ticket":
        ticket.unlink()
    elif field == "redirect":
        other = ticket.rename(folder / "other.json")
        ticket.symlink_to(other)
    elif field == "registration":
        returned["identity"]["registration_digest"] = "0" * 64
        path = root / "bounded-host-progress.json"
        write(path, dict(testnet._read(path), registration_digest="0" * 64))
    elif field == "progress":
        path = root / "bounded-host-progress.json"
        write(path, dict(testnet._read(path), observed_at_utc=stamp(NOW + 7201)))
    elif field == "start_window":
        returned["started_at_utc"] = start.expires_at_utc
    elif field == "revision":
        returned["revision"] = "0" * 40
    elif field == "manual":
        returned["selection_mode"] = "MANUAL_RANKED"
    elif field == "unconfirmed":
        returned["terminal"] = result["terminal"] = "CLOSE_UNCONFIRMED_HOLD_RETAINED"
    elif field == "archive":
        returned["source_digest"] = "0" * 64
    elif field == "during_read":

        def changed(*args):
            with env.j.transaction() as db:
                db.execute("UPDATE slot_plans_v1 SET result=NULL")
            return returned

        monkeypatch.setattr(testnet.archive, "collect", changed)
    elif field == "updated":
        row["updated"] = NOW + 2
    elif field != "duplicate":
        result[field] = {"terminal": "CONFIRMED_CLOSED", "diagnostic": "OPEN"}.get(field, "0" * 64)
    raw = journal.encode(result)
    if field == "duplicate":
        raw = '{"diagnostic":"OPEN",' + raw[1:]
    with env.j.transaction() as db:
        db.execute(
            "UPDATE slot_plans_v1 SET binding=?,result=?,updated=?",
            (journal.encode(binding), raw, row["updated"]),
        )
    assert admission._series(REV, 124, research=True)["3"] == [
        dict(
            surface="TESTNET",
            role="TESTNET_DIAGNOSTICS",
            session=env.run.session(3),
            status="SOURCE_REVIEW_BLOCKED",
            job_state="RETURNED",
            authority="NONE",
            admitted=False,
            learning_export=False,
        )
    ]
    assert len(calls) == 2


def test_slot3_missing_evidence_is_retried_without_restarting(env, demo, returned, monkeypatch):
    _, _, root, _, calls, _ = demo
    monkeypatch.setattr(admission, "_require_current_receiver", lambda *_: None)
    monkeypatch.setattr(admission, "STORE", env.folder / "empty")
    done, progress = set(), {}

    def poll():
        return admission.poll(REV, completed=done, progress=progress, research=True)["runs"]

    path = root / "bounded-host-progress.json"
    saved = path.rename(root / "retained")
    assert poll()[124]["3"][0]["status"] == "SOURCE_REVIEW_BLOCKED" and not done
    saved.rename(path)
    assert poll()[124]["3"][0]["diagnostic"] == "VERIFIED"
    assert done == {124} and not poll() and len(calls) == 2


def test_fabricated_return_is_local_to_slot3(env):
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    choose(env, *journal.ALL_SLOTS)
    cli.poll(env.j, REV)
    fake = dict(
        instrument="FICTITIOUS", terminal="CONFIRMED_CLOSED", diagnostic="VERIFIED", source="0" * 64
    )
    with env.j.transaction() as db:
        db.execute(
            "UPDATE slot_plans_v1 SET state='RETURNED',binding=?,result=?",
            (journal.encode(dict(native=fake["instrument"])), journal.encode(fake)),
        )
    slots = review.prepare(env.folder, REV, admission.APPROVAL, env.run)["slots"]
    assert slots["3"]["status"] == "SOURCE_REVIEW_BLOCKED"
    assert "FICTITIOUS" not in journal.encode(slots) and "source" not in slots["3"]
    assert all(slots[str(i)]["status"] == "NO_CONFIRMED_RETURN" for i in journal.SURFACES)


def test_generation_change_and_old_permission(env, demo):
    tick, folder, root, start, calls, inputs = demo
    write(folder / "operator-start.json", asdict(start))
    env.clock.now = NOW + 62
    assert tick()["reason"] == "BTC_DEMO_BOUNDED_START_NOT_CURRENT"
    inputs["ranking"] = "a" * 64
    assert tick()["status"] == "BLOCKED" and len(calls) == 1


def test_only_testnet_never_routes_to_admission(env, monkeypatch):
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    choose(env, 3)
    cli.poll(env.j, REV)
    monkeypatch.setattr(admission, "BASE", env.folder)
    monkeypatch.setattr(admission, "checked_run", cli.checked_run)
    monkeypatch.setattr(admission, "_slot", lambda *a, **kw: pytest.fail("Not a research input"))
    for research in (False, True):
        slots = admission._series(REV, 124, research=research)
        assert slots["3"][0]["learning_export"] is False
        assert all(slots[str(i)][0]["status"] == "NOT_REQUESTED" for i in journal.SURFACES)


def _delegate(env, demo, **changes):
    tick, folder, root, start, calls, _ = demo
    template = testnet._private(env.folder / "template.json")
    grant = dict(
        scope="DELEGATE_SCHEDULED_SLOT3_TESTNET_V1",
        revision=REV,
        template_digest=testnet.digest(template),
        days=[stamp(NOW)[:10]],
        native_ids=[start.native_id],
        valid_from=stamp(NOW - 1),
        expires=stamp(NOW + 82),
        duration_seconds=7200,
        close_at_end=True,
    )
    grant.update(changes)
    path = env.folder / "slot3-delegation.json"
    write(path, grant)
    return path


def test_delegation_fresh_per_session(env, demo, monkeypatch):
    tick, folder, root, start, calls, _ = demo
    _delegate(env, demo)
    seen = []

    def mock_host(queue, run, row, config, auth, lock):
        parsed = testnet.BtcDemoHostStartV1.from_record_v1(json.loads(auth.read_bytes()))
        parsed.validate_v1(config=json.loads(config.read_bytes()), now_unix=env.clock.now)
        assert parsed.expires_at_utc == stamp(NOW + 82)
        seen.append(parsed.session_id)
        raise RuntimeError("INTERRUPTED")

    monkeypatch.setattr(testnet, "_run_host", mock_host)
    assert tick()["reason"] == "INTERRUPTED"
    assert seen == [env.run.session(3)] and not (folder / "operator-start.json").exists()
    assert env.j.plan(env.run)["state"] == "STARTING"
    assert tick()["status"] == "BLOCKED" and len(seen) == 1


@pytest.mark.parametrize(
    "change",
    [
        dict(scope="LIVE"),
        dict(revision="1" * 40),
        dict(days=[]),
        dict(expires=stamp(NOW + 1)),
        dict(valid_from=stamp(NOW + 1)),
        dict(native_ids=[]),
        dict(close_at_end=False),
        dict(duration_seconds=1),
        dict(template_digest="a" * 64),
    ],
)
def test_wrong_delegation_keeps_session_closed(env, demo, change):
    _delegate(env, demo, **change)
    assert demo[0]()["reason"] == "SLOT3_DELEGATION_SCOPE"
    assert env.j.plan(env.run)["state"] == "WAIT_START"


def test_delegated_day_cannot_be_reused(env, demo):
    _delegate(env, demo)
    claims = testnet.archive.directory(env.folder / "slot3-delegated-days")
    testnet.archive.publish(claims / (stamp(NOW)[:10] + ".json"), dict(run="unrelated"))
    assert demo[0]()["status"] == "BLOCKED"
    assert env.j.plan(env.run)["state"] == "WAIT_START"


def test_delegation_revocation_before_dispatch(env, demo, monkeypatch):
    grant = _delegate(env, demo)
    publish = testnet.archive.publish

    def revoke(path, body):
        publish(path, body)
        if path.name.startswith("delegated-"):
            grant.unlink()

    monkeypatch.setattr(testnet.archive, "publish", revoke)
    assert demo[0]()["status"] == "BLOCKED"
    assert env.j.plan(env.run)["state"] == "WAIT_START"
    assert demo[0]() == "WAIT_START" and len(demo[4]) == 1
