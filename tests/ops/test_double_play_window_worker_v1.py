"""Restart, replay and corruption checks with the original I14 through I38 Paper fixtures."""

from contextlib import closing, contextmanager
from copy import deepcopy
import json
import os
import sqlite3
import subprocess

import pytest

from scripts.ops import run_double_play_window_worker_v1 as runner
from src.experiments import double_play_window_worker_v1 as worker
from src.experiments.double_play_comparison_lock_v1 import digest, encode, sealed
from tests.ops import test_double_play_effect_portfolio_v1 as prior

NS = prior.NS


@pytest.fixture(scope="module")
def bundle():
    return prior.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle, request):
    with contextmanager(prior.trial.__wrapped__)(monkeypatch, bundle, request) as t:
        yield t


def tape(a, at=1000):
    return worker.update(
        at * NS, continuation=a["continuation"], trusted_continuation=a["trusted_continuation"]
    )


def receipt(a):
    return worker.update(
        1000 * NS, statement=a["statement"], trusted_statement=a["trusted_statement"]
    )


def waiting(a):
    first = prior.prior.old.waiting(a)
    first.pop("statement", None)
    first.pop("trusted_statement", None)
    first["proof"]["as_of_ns"] = 931 * NS
    return worker.start(**first)


def head(out):
    return out["receipt"]["body"]["head"]


def contents(trial):
    with closing(sqlite3.connect(trial.path / worker.DATABASE)) as db:
        return (
            db.execute("SELECT * FROM events ORDER BY seq").fetchall(),
            db.execute("SELECT * FROM latest").fetchall(),
        )


def test_unattended_delivery_and_cold_readback(trial):
    a = prior.attest(prior.inputs(trial, worker=True))
    original = deepcopy(a)
    journal = (trial.path / "isolated.sqlite").read_bytes()
    events = [waiting(a), tape(a, 935), receipt(a), receipt(a), tape(a)]
    lines = b"".join(encode(e) + b"\n" for e in events)
    call = subprocess.run(
        ["./scripts/pt", "-B", "-m", runner.MODULE, str(trial.path)],
        input=lines,
        capture_output=True,
        timeout=120,
        check=True,
    )
    records = [json.loads(row) for row in call.stdout.splitlines()]
    bodies = [r["body"] for r in records]
    assert [r["sequence"] for r in bodies] == [1, 2, 3, 3, 4]
    assert [r["status"] for r in bodies] == [
        "UNVALUED",
        "WAIT_SHARED_STATEMENT",
        "DIAGNOSTIC_ONLY",
        "DIAGNOSTIC_ONLY",
        "DIAGNOSTIC_ONLY",
    ]
    assert bodies[0]["upstream"] == "WAIT" and bodies[2] == bodies[3]
    assert bodies[2]["result"] == bodies[-1]["result"]
    out = worker.advance(trial.path, trusted=bodies[-1]["head"])
    assert not out["fresh"] and not out["repaired"] and out["receipt"] == records[-1]
    result = out["result"]
    assert result["report"] == prior.study.evaluate(**a)
    b = result["report"]["body"]
    assert b["difference"]["shared"] == "2.763" and b["statement"] == a["trusted_statement"]
    assert b["authority"] == b["order_effect"] == "NONE"
    assert b["independent_improvement"] is None and not b["trainable"]
    assert not b["productive_apply_authorized"] and not b["reservation_released"]
    assert result["risk"]["sha256"] == b["risk"]
    assert result["costs"]["body"]["counts"]["valued_pairs"] == 1
    assert (trial.path / "isolated.sqlite").read_bytes() == journal and a == original


def test_window_progression_and_stale_parent(trial):
    a = prior.inputs(trial)
    first = deepcopy(a)
    prior.steps(first).clear()
    first["saved"] = object()
    out = worker.advance(trial.path, trusted=None, event=worker.start(**prior.bind(first)))
    assert out["receipt"]["body"]["upstream"] == "NO_LATER_EXIT"
    assert out["result"]["saved"] == a["saved"]
    partial = deepcopy(a)
    prior.steps(partial).pop()
    event = tape(prior.bind(partial))
    next_one = worker.advance(trial.path, trusted=head(out), event=event)
    assert next_one["receipt"]["body"]["status"] == "NO_PAIR"
    retry = worker.advance(trial.path, trusted=head(out), event=event)
    assert retry["receipt"] == next_one["receipt"] and not retry["fresh"]
    with pytest.raises(ValueError, match="I39_HEAD"):
        worker.advance(trial.path, trusted=head(out), event=tape(a))
    last = worker.advance(trial.path, trusted=head(next_one), event=tape(a))
    assert (
        next_one["result"]["costs"]["body"]["rows"] == last["result"]["costs"]["body"]["rows"][:-1]
    )
    assert last["receipt"]["body"]["sequence"] == 3


@pytest.mark.parametrize("damage", ["deleted", "bytes", "resealed", "table"])
def test_restore_only_the_derived_view(trial, damage):
    event = worker.start(**prior.inputs(trial))
    first = worker.advance(trial.path, trusted=None, event=event)
    log, projection = contents(trial)
    with closing(sqlite3.connect(trial.path / worker.DATABASE)) as db, db:
        if damage == "table":
            db.execute("DROP TABLE latest")
        elif damage == "deleted":
            db.execute("DELETE FROM latest")
        else:
            fake = deepcopy(first["result"])
            fake["report"] = sealed(dict(fake["report"]["body"], authority="LIVE"))
            db.execute(
                "UPDATE latest SET result=?", (encode(fake) if damage == "resealed" else b"{",)
            )
    rebuilt = worker.advance(trial.path, trusted=head(first))
    assert rebuilt["repaired"] and not rebuilt["fresh"]
    assert rebuilt["receipt"] == first["receipt"] and rebuilt["result"] == first["result"]
    assert contents(trial) == (log, projection)


@pytest.mark.parametrize(
    "damage", ["truncated", "resealed", "sequence", "engine", "parent", "journal"]
)
def test_do_not_synthesize_originals(trial, monkeypatch, damage):
    event = worker.start(**prior.inputs(trial))
    out = worker.advance(trial.path, trusted=None, event=event)
    trusted = head(out)
    with closing(sqlite3.connect(trial.path / worker.DATABASE)) as db, db:
        if damage == "truncated":
            db.execute("DELETE FROM events")
        elif damage == "sequence":
            db.execute("UPDATE events SET seq=2")
        elif damage == "resealed":
            event["as_of_ns"] -= 1
            db.execute("UPDATE events SET payload=?", (encode(event),))
        elif damage == "engine":
            monkeypatch.setattr(worker, "_engine", lambda: "a" * 64)
        elif damage == "journal":
            trial.stop(570)
            trial.clock[0] = 1000
        else:
            trusted = "b" * 64
    old = contents(trial)
    with pytest.raises(ValueError, match="HEAD|LOG|ENGINE"):
        worker.advance(trial.path, trusted=trusted)
    assert contents(trial) == old


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("history", "HISTORY"),
        ("entry", "PENDING"),
        ("clock", "STREAM"),
        ("seal", "SEAL"),
        ("foreign", "FIELDS"),
        ("origin", "ORIGIN"),
        ("horizon", "BINDING"),
        ("future", "TAPE"),
    ],
)
def test_bad_delivery_does_not_consume_the_window(trial, damage, reason):
    a = prior.inputs(trial)
    out = worker.advance(trial.path, trusted=None, event=waiting(a))
    old = contents(trial)
    bad = deepcopy(a)
    if damage == "history":
        prior.steps(bad)[0]["counter"] = "15"
    elif damage == "entry":
        prior.steps(bad)[-1]["counter"] = "17"
    elif damage == "horizon":
        bad["continuation"]["body"]["horizon_seconds"] = 180
    event = tape(prior.bind(bad))
    if damage == "foreign":
        event["plan"] = a["plan"]
    elif damage == "origin":
        event = worker.start(**a)
    elif damage == "clock":
        event["as_of_ns"] = 930 * NS
    elif damage == "seal":
        event["trusted_continuation"] = "f" * 64
    elif damage == "future":
        event["as_of_ns"] += 1
    with pytest.raises(ValueError, match=reason):
        worker.advance(trial.path, trusted=head(out), event=event)
    assert contents(trial) == old
    assert worker.advance(trial.path, trusted=head(out), event=tape(a))["fresh"]


def test_no_replacing_an_attested_statement(trial):
    a = prior.attest(prior.inputs(trial))
    out = worker.advance(trial.path, trusted=None, event=worker.start(**a))
    s = sealed(dict(a["statement"]["body"], source=digest("replacement")))
    with pytest.raises(ValueError, match="STATEMENT_CHANGED"):
        worker.advance(
            trial.path,
            trusted=head(out),
            event=receipt(dict(a, statement=s, trusted_statement=s["sha256"])),
        )
    assert worker.advance(trial.path, trusted=head(out))["receipt"] == out["receipt"]


@pytest.mark.parametrize("kind", ["GAP", "PROTECTION", "BLOCKED"])
def test_no_automatic_bypass_of_stops(trial, kind):
    a = prior.inputs(trial)
    stopped = deepcopy(a)
    row = prior.steps(stopped)[-1]
    if kind == "BLOCKED":
        row["guards"]["CLOSE"]["allowed"] = False
    else:
        row["events"][0]["interruption"] = kind
    out = worker.advance(trial.path, trusted=None, event=worker.start(**prior.bind(stopped)))
    assert out["receipt"]["body"]["upstream"] == kind
    assert out["result"]["report"]["body"]["difference"] is None
    with pytest.raises(ValueError, match="STOPPED"):
        worker.advance(trial.path, trusted=head(out), event=tape(a))


@pytest.mark.parametrize("phase", ["before", "after"])
def test_worker_death_retries_identical_delivery_without_next_input(trial, monkeypatch, phase):
    a = prior.inputs(trial, worker=True)
    first = worker.advance(trial.path, trusted=None, event=waiting(a))
    old = contents(trial)
    once = runner._once
    calls = []
    code = """
import sys,json,signal,os
from pathlib import Path
from src.experiments import double_play_window_worker_v1 as w
original=w._replace
def crash():
    os.kill(os.getpid(),signal.SIGKILL)
def replace(*args):
    original(*args)
    crash()
if sys.argv[2]=="before":
    w._replace=replace
w.advance(Path(sys.argv[1]),**json.load(sys.stdin))
crash()
"""

    def interrupt(root, raw):
        calls.append(raw)
        if len(calls) > 1:
            return once(root, raw)
        child = subprocess.run(
            ["./scripts/pt", "-B", "-c", code, str(root), phase],
            input=raw,
            capture_output=True,
            timeout=60,
        )
        assert child.returncode == -9, child.stderr
        assert (contents(trial) == old) == (phase == "before")
        return child

    monkeypatch.setattr(runner, "_once", interrupt)
    replies = list(runner.supervise(trial.path, [tape(a)], trusted=head(first)))
    assert len(calls) == 2 and calls[0] == calls[1]
    assert len(contents(trial)[0]) == replies[0]["body"]["sequence"] == 2
    latest = worker.advance(trial.path, trusted=replies[0]["body"]["head"])
    assert latest["receipt"] == replies[0] and latest["result"]["report"] == prior.study.evaluate(
        **a
    )


def test_locked_database_retries_on_release(trial, monkeypatch):
    event = worker.start(**prior.inputs(trial, worker=True))
    out = worker.advance(trial.path, trusted=None, event=event)
    once = runner._once
    codes = []
    with closing(sqlite3.connect(trial.path / worker.DATABASE)) as db:
        db.execute("BEGIN IMMEDIATE")

        def attempt(root, raw):
            result = once(root, raw)
            codes.append(result.returncode)
            db.rollback()
            return result

        monkeypatch.setattr(runner, "_once", attempt)
        assert list(runner.supervise(trial.path, [None], trusted=head(out))) == [out["receipt"]]
    assert codes == [runner.RETRY, 0]


@pytest.mark.parametrize("code,calls", [(1, 1), (75, 4), (-9, 4), ("timeout", 4)])
def test_retry_limit_never_advances_source(monkeypatch, code, calls):
    deliveries = []

    def attempt(root, raw):
        deliveries.append(raw)
        if code == "timeout":
            raise subprocess.TimeoutExpired("worker", 120)
        return subprocess.CompletedProcess([], code)

    def events():
        yield {"delivery": 1}
        pytest.fail("read past unacknowledged input")

    monkeypatch.setattr(runner, "_once", attempt)
    monkeypatch.setattr(runner.time, "sleep", lambda delay: None)
    with pytest.raises(RuntimeError, match="WORKER_STOP" if calls == 1 else "RETRY_EXHAUSTED"):
        list(runner.supervise(None, events()))
    assert len(deliveries) == calls and len(set(deliveries)) == 1


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm", "hardlink", "permissions"])
def test_never_write_through_redirect(trial, tmp_path, suffix):
    target = tmp_path / "existing"
    target.write_bytes(b"untouched")
    target.chmod(0o600)
    db = trial.path / worker.DATABASE
    if suffix == "hardlink":
        os.link(target, db)
    elif suffix == "permissions":
        db.touch()
        db.chmod(0o644)
    else:
        (trial.path / (worker.DATABASE + suffix)).symlink_to(target)
    with pytest.raises(ValueError, match="I39_PATH"):
        worker.advance(trial.path, trusted=None, event={"origin": {}})
    assert target.read_bytes() == b"untouched"


def test_stop_arrives_during_replay_rolls_back_both_writes(trial, monkeypatch):
    a = prior.inputs(trial)
    out = worker.advance(trial.path, trusted=None, event=waiting(a))
    before = contents(trial)
    original = worker._replace

    def rollback(db, raw):
        original(db, raw)
        trial.stop(570)
        trial.clock[0] = 1000

    monkeypatch.setattr(worker, "_replace", rollback)
    with pytest.raises(ValueError, match="JOURNAL_CHANGED"):
        worker.advance(trial.path, trusted=head(out), event=tape(a))
    assert trial.body["stage"] == "STOP" and contents(trial) == before


def test_preexisting_foreign_sqlite_is_left_alone(trial):
    path = trial.path / worker.DATABASE
    path.touch(mode=0o600)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE foreign_data(value TEXT)")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="FOREIGN_DB"):
        worker.advance(trial.path, trusted=None, event={"origin": {}})
    assert path.read_bytes() == original


@pytest.mark.parametrize("kind", ["head", "delivery", "authority", "schema"])
def test_worker_response_bound_to_input(monkeypatch, kind):
    event = {"x": 1}
    body = dict(
        schema=worker.VERSION,
        head=worker._chain(None, event),
        delivery=digest(event),
        authority="NONE",
    )
    body[kind] = "f" * 64
    fake = subprocess.CompletedProcess([], 0, stdout=encode(sealed(body)))
    monkeypatch.setattr(runner, "_once", lambda root, raw: fake)
    with pytest.raises(ValueError, match="REPLY"):
        list(runner.supervise(None, [event]))


def test_ambiguous_line_is_not_an_update():
    with pytest.raises(ValueError, match="DUPLICATE_FIELD"):
        runner._decode('{"statement":{"known":1,"known":2}}')


@pytest.mark.parametrize(
    "args",
    [
        dict(as_of_ns=True),
        dict(as_of_ns=0),
        dict(as_of_ns=1),
        dict(as_of_ns=1, statement={}),
        dict(as_of_ns=1, trusted_continuation="f" * 64),
        dict(as_of_ns=1, statement=sealed({}), trusted_statement="f" * 64),
    ],
)
def test_unbound_input_rejected(args):
    with pytest.raises(ValueError):
        worker.update(**args)
