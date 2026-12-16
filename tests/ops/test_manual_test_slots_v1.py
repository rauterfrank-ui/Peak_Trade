"""The local request can only use the original scheduled four-slot consumer."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import sqlite3
from types import SimpleNamespace

import pytest

from scripts.ops import admit_scheduled_learning_v1 as learning
from scripts.ops.scheduled_test_slots_v1 import __main__ as cli, host, journal, manual
from tests.ops.test_scheduled_test_slots_v1 import REV, NOW, env as env

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
KEY = "series-2026-12-16-A"


def configure(env, mp):
    root = env.folder
    mp.setattr(manual, "BASE", root)
    mp.setattr(learning, "BASE", root)
    mp.setattr(learning, "STORE", root.parent / ("learning-" + root.name))
    mp.setattr(learning, "APPROVAL", host.LocalApproval("local", "approved"))
    for mod in (learning, manual):
        mp.setattr(mod, "time", env.clock)

    def github(path):
        if path == "branches/main":
            return {"commit": {"sha": REV}}
        assert "event=schedule" in path
        return dict(workflow_runs=[])

    mp.setattr(learning, "github", github)
    mp.setattr(cli, "github", github)
    (root / "status.json").write_text(
        json.dumps(
            dict(
                state="POLL_OK",
                revision=REV,
                utc=datetime.fromtimestamp(env.clock.now, timezone.utc).isoformat(),
            )
        )
    )


def issue(key=KEY, **kw):
    return manual.request(key, REV, "local", "approved", **kw)


@pytest.fixture
def ready(env, monkeypatch):
    env.j = journal.Journal(env.folder / "receiver")
    env.j.initialize(3600)
    env.clock.now += 1
    configure(env, monkeypatch)
    return env


def test_preview_is_read_only_and_retry_is_one_transaction(ready):
    e = ready
    before = e.j.db.read_bytes()
    assert issue() == dict(status="PREVIEW_ONLY", revision=REV, slots=[1, 2, 4, 5], seconds=7200)
    assert e.j.db.read_bytes() == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        out = list(pool.map(lambda _: issue(start=True), range(2)))
    assert {r["status"] for r in out} == {"EXISTING", "QUEUED"}
    assert out[0]["run_id"] == out[1]["run_id"]
    rid = out[0]["run_id"]
    run = cli.checked_run(rid, REV)
    assert journal.MANUAL_BASE <= rid < journal.MANUAL_LIMIT
    assert json.loads(run.identity())[4] == "manual"
    assert len(e.j.status()) == 4 and set(j["slot"] for j in e.j.status()) == {1, 2, 4, 5}
    assert [r["seconds"] for r in e.j.status()] == [7200] * 4
    with pytest.raises(ValueError, match="MANUAL_RECEIVER_BUSY"):
        issue("another-test", start=True)
    with pytest.raises(ValueError, match="GITHUB_RUN_ID_REQUIRED"):
        e.j.enqueue(run)
    with pytest.raises(ValueError, match="SOURCE_REJECTED"):
        journal.Run.from_github(dict(e.data, id=rid), REV)
    with pytest.raises(ValueError, match="MANUAL_REVISION"):
        cli.checked_run(rid, "0" * 40)
    e.clock.now += 3
    assert issue(start=True)["deadline"] == out[0]["deadline"]
    e.clock.now = out[0]["deadline"]
    e.j.sweep()
    assert manual.pending(e.j, REV) == []
    assert all(r["state"] == "EXPIRED" for r in e.j.status())
    assert cli.checked_run(rid, REV) == run


def test_interrupted_fanout_leaves_no_request(ready):
    with sqlite3.connect(ready.j.db) as db:
        db.execute("""CREATE TRIGGER cut BEFORE INSERT ON jobs WHEN NEW.slot=4
                   BEGIN SELECT RAISE(ABORT,'cut'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="cut"):
        issue(start=True)
    with sqlite3.connect(ready.j.db) as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone() == (0,)
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='manual_requests_v1'"
        ).fetchone()
    assert ready.j.status() == []


@pytest.mark.parametrize("field", ["receipt", "created", "request_key", "revision"])
def test_cold_read_and_dispatch_reject_changed_request(ready, field):
    rid = issue(start=True)["run_id"]
    with sqlite3.connect(ready.j.db) as db:
        db.execute(
            f"UPDATE manual_requests_v1 SET {field}=?",
            (NOW if field == "created" else "substitution",),
        )
    with pytest.raises(ValueError, match="MANUAL_|JOB_BINDING"):
        cli.checked_run(rid, REV)
    with pytest.raises(ValueError, match="MANUAL_|JOB_BINDING"):
        cli.poll(
            ready.j, REV, workers=SimpleNamespace(schedule=lambda *args: pytest.fail("dispatch"))
        )


def test_wrong_owner_stop_and_stale_receiver_do_not_enqueue(ready, monkeypatch):
    with pytest.raises(ValueError, match="APPROVAL"):
        manual.request(KEY, REV, "other", "approved", start=True)
    with pytest.raises(ValueError, match="FIELDS"):
        issue("../unexpected", start=True)
    pause = ready.folder / "PAUSE"
    pause.touch()
    with pytest.raises(ValueError, match="PAUSED"):
        issue(start=True)
    pause.unlink()
    with monkeypatch.context() as mp:
        mp.setattr(host, "kill_switch_should_block_trading", lambda: True)
        with pytest.raises(SystemExit):
            issue(start=True)
    ready.clock.now += 181
    with pytest.raises(ValueError, match="RECEIVER_NOT_CURRENT"):
        issue(start=True)
    assert ready.j.status() == []


def test_preparing_jobs_recheck_original_approval_and_stop(ready):
    run = cli.checked_run(issue(start=True)["run_id"], REV)
    with pytest.raises(ValueError, match="APPROVAL"):
        manual.before_start(ready.j, run, host.LocalApproval("other", "approved"))
    (ready.folder / "PAUSE").touch()
    with pytest.raises(ValueError, match="PAUSED"):
        manual.before_start(ready.j, run, learning.APPROVAL)


@pytest.mark.parametrize("minutes", [-180, -10, 0, 50])
def test_keep_daily_schedule_clear(ready, monkeypatch, minutes):
    ready.clock.now = (
        int(datetime(2026, 12, 16, 16, 23, tzinfo=timezone.utc).timestamp()) + minutes * 60
    )
    configure(ready, monkeypatch)
    with pytest.raises(ValueError, match="MANUAL_SCHEDULE_OVERLAP"):
        issue(start=True)
    assert not ready.j.status()


def test_cli_default_only_previews_and_refuses_abbreviated_start(ready, capsys):
    args = [
        "--request-key",
        KEY,
        "--approved-sha",
        REV,
        "--operator",
        "local",
        "--freigabe-identitaet",
        "approved",
    ]
    before = ready.j.db.read_bytes()
    manual.main(args)
    assert json.loads(capsys.readouterr().out)["status"] == "PREVIEW_ONLY"
    with pytest.raises(SystemExit) as exc:
        manual.main([*args, "--sta"])
    assert exc.value.code == 2
    assert ready.j.db.read_bytes() == before


@pytest.mark.parametrize("offset", [-10801, 3600])
def test_previews_immediately_outside_schedule_guard(ready, monkeypatch, offset):
    ready.clock.now = int(datetime(2026, 12, 16, 16, 23, tzinfo=timezone.utc).timestamp()) + offset
    configure(ready, monkeypatch)
    assert issue()["status"] == "PREVIEW_ONLY"
    assert not ready.j.status()
