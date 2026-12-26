"""Crash boundaries for the local rehearsal and the separate signed learning step."""

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

from scripts.ops import offline_paper_recovery_v1 as recovery
from tests.ops.test_offline_paper_adoption_v1 import (
    adoption,
    fresh,
    history,
    inventory,
    originals,
    paper,
    study as study,
)
from tests.ops import test_paper_feedback_v1 as learning


FILES = (
    "bound.json",
    "trial-1/2.after.owner",
    "trial-1/2.decision",
    "trial-1/2.account",
    "trial-1/result.json",
    "measurement.json",
    "result.json",
)
BOUND = dict(generation="test", revision="a" * 40, authority="NONE")


def replay(root):
    folder = root / "adoption.v1"
    log = recovery.Journal(folder, BOUND)
    for name in FILES:
        path = folder / name
        value = dict(path=name, authority="NONE")
        if path.suffix == ".owner":
            value = log.owner(path, value)
        log.publish(path, value)
    log.finish()
    return log.head


@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("cut", ["generation.json", *FILES, "3.prepare", "3.ack", "6.ack"])
def test_restart_only_completes_the_same_prefix(tmp_path, monkeypatch, cut, after):
    persist = recovery.retain

    def interrupt(path, value):
        if str(path.relative_to(tmp_path)).split("/", 1)[1] == cut:
            if after:
                persist(path, value)
            raise InterruptedError
        return persist(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(recovery, "retain", interrupt)
        with pytest.raises(InterruptedError):
            replay(tmp_path)
    prefix = inventory(tmp_path)
    head = replay(tmp_path)
    complete = inventory(tmp_path)
    assert prefix.items() <= complete.items()
    assert replay(tmp_path) == head and complete == inventory(tmp_path)
    assert len(list((tmp_path / recovery.JOURNAL).glob("*.ack"))) == len(FILES)


@pytest.mark.parametrize(
    "fault",
    [
        "series",
        "journal",
        "generation",
        "revision",
        "position",
        "ack",
        "prepare",
        "extra",
        "broken",
        "redirect",
        "owner",
        "swapped",
    ],
)
def test_no_gap_repair_or_change_of_generation(tmp_path, fault):
    replay(tmp_path)
    folder = tmp_path / "adoption.v1"
    log = tmp_path / recovery.JOURNAL
    bound = BOUND
    if fault == "series":
        shutil.rmtree(folder)
    elif fault == "journal":
        shutil.rmtree(log)
    elif fault == "generation":
        (log / "generation.json").unlink()
    elif fault == "revision":
        bound = dict(BOUND, revision="b" * 40)
    elif fault == "position":
        (folder / "trial-1/2.account").unlink()
        (folder / "result.json").unlink()
    elif fault in ("ack", "prepare"):
        (log / f"2.{fault}").unlink()
    elif fault == "extra":
        originals.retain(folder / "unexpected", {})
    elif fault == "broken":
        (folder / "result.json").write_bytes(b"{}")
    elif fault == "redirect":
        (folder / "other").symlink_to(tmp_path)
    elif fault == "owner":
        (folder / "trial-1/2.after.owner").write_bytes(b"{}")
    else:
        shutil.copyfile(log / "1.ack", log / "2.ack")
    before = inventory(tmp_path)
    with pytest.raises((ValueError, FileNotFoundError)):
        recovery.Journal(folder, bound)
    assert inventory(tmp_path) == before


def test_competing_writer_is_excluded_before_first_publication(tmp_path):
    originals.retain(tmp_path / "plan.json", {})
    with recovery.exclusive(tmp_path):
        with pytest.raises(ValueError, match="BUSY"):
            with recovery.exclusive(tmp_path):
                pytest.fail("second writer entered")
    with recovery.exclusive(tmp_path):
        assert len(inventory(tmp_path)) == 1


def worker():
    root, kind, cut, data = json.load(sys.stdin)
    root = Path(root)
    if kind == "account":
        pin, inputs = data
        save = recovery.retain

        def persist(path, value):
            result = save(path, value)
            if cut and path == root / "adoption.v1/trial-1/2.account":
                os.kill(os.getpid(), signal.SIGKILL)
            return result

        recovery.retain = persist
        print(adoption.run(root, pin, **inputs, holdouts=history(), tapes=fresh(".206")))
    else:
        order, end, parent = data
        save = learning.feedback.retain

        def commit(path, value):
            if path.name == "A.step" and cut == "before":
                os.kill(os.getpid(), signal.SIGKILL)
            result = save(path, value)
            if path.name == "A.step" and cut == "after":
                os.kill(os.getpid(), signal.SIGKILL)
            return result

        learning.feedback.retain = commit
        print(learning.run_step(root, learning.s.Release(**order), learning.s.End(**end), parent))


def cold(root, kind, cut, data):
    with TemporaryDirectory() as work:
        result = subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-c",
                "from tests.ops.test_offline_paper_recovery_v1 import worker; worker()",
            ],
            cwd=paper.REPO,
            input=json.dumps([str(root), kind, cut, data]),
            text=True,
            env=dict(os.environ, TMPDIR=work),
            capture_output=True,
            timeout=150,
        )
    assert result.returncode == (-signal.SIGKILL if cut else 0), result.stderr
    if not cut:
        return result.stdout.splitlines()[-1]


def test_real_process_loss_after_open_fill_before_ack(tmp_path, study):
    source, pin, order, _, inputs = study
    root = shutil.copytree(source, tmp_path / "copy")
    args = inputs(fresh(".206"))
    del args["holdouts"], args["tapes"]
    cold(root, "account", "after", [pin, args])
    folder = root / "adoption.v1"
    log = root / recovery.JOURNAL
    position = originals.study.read_v1(folder / "trial-1/2.account")["states"]["after"]
    assert position["position"]["side"] == "long" and len(position["fill_order"]) == 1
    pending = len(list(log.glob("*.ack")))
    assert originals.study.read_v1(log / f"{pending}.prepare")["path"] == "trial-1/2.account"
    prefix = inventory(root)
    key = cold(root, "account", None, [pin, dict(args, now=args["now"] + 1)])
    assert prefix.items() <= inventory(root).items()
    final = originals.checked(folder / "result.json", key)
    verdict = originals.checked(folder / "measurement.json", final["measurement"])
    assert verdict["outcome"] == "ROLLBACK" and final["reader"]["model"] == order["previous"]
    closed = originals.study.read_v1(folder / "trial-1/4.account")["states"]["after"]
    assert (
        closed["position"] is None
        and len(set(closed["fill_order"])) == len(closed["fill_order"]) == 2
    )
    assert closed["fill_order"][:1] == position["fill_order"]
    assert len(list(log.glob("*.ack"))) == len(list(log.glob("*.prepare")))


@pytest.mark.parametrize("lane", [2, 5])
def test_training_contribution_survives_both_sides_of_commit(tmp_path, lane):
    _, release, feed = learning.register(tmp_path, lane)
    parent = None
    for i, name in enumerate("01AB"):
        g = release(name, arm="wait")
        end = list(feed(g, learning.samples(lane, i)))[-1]
        if name == "A":
            data = [vars(g), vars(end), parent]
            cold(tmp_path, "feedback", "before", data)
            folder = tmp_path / "feedback"
            assert not (folder / "A.step").exists()
            prefix = inventory(tmp_path)
            cold(tmp_path, "feedback", "after", data)
            committed = inventory(tmp_path)
            assert prefix.items() <= committed.items()
            parent = cold(tmp_path, "feedback", None, data)
            assert committed == inventory(tmp_path)
            step = originals.checked(folder / "A.step", parent)
            model = originals.study.load(folder / (step["model"] + ".model"), step["model"])
            assert [r["session"] for r in model["rows"]] == list("01A")
        else:
            parent = learning.run_step(tmp_path, g, end, parent)
    last = originals.checked(folder / "B.step", parent)
    forecasts = originals.checked(folder / "B.forecast", last["forecast"])["predictions"]
    assert forecasts[-1]["model"] == step["model"]
    assert forecasts[-1]["gross"] == model["versions"][-1]["gross"]
