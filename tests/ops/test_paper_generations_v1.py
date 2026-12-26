"""Signed synthetic archives. The auditor starts with external pins and sealed files."""

import json
from contextlib import contextmanager
from copy import deepcopy
import shutil
import subprocess

import pytest

from scripts.ops import offline_paper_generations_v1 as generations
from tests.ops import test_paper_feedback_v1 as source
from tests.ops.test_offline_paper_study_v1 import D, fixture, originals, s


def produce(root, lane, direction, *, cold=False):
    key, grant, feed = source.register(root, lane, direction)
    parent = None
    steps = {}
    batches = {}
    for i, name in enumerate("01ABC"):
        g = grant(name, arm="wait")
        rows = source.samples(lane, i, direction)
        batches[name] = (g, feed(g, rows))
        end = list(feed(g, rows))[-1]
        if cold and i >= 2:
            proc = subprocess.run(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    "from tests.ops.test_paper_feedback_v1 import cold_step; cold_step()",
                ],
                input=json.dumps([str(root), vars(g), vars(end), parent, direction]),
                text=True,
                capture_output=True,
                check=True,
                cwd=source.feedback.paper.REPO,
            )
            parent = proc.stdout.splitlines()[-1]
        else:
            parent = source.run_step(root, g, end, parent, direction)
        steps[name] = parent
    proof = s.develop(root, key, batches)
    start, move = map(D, (".0335", ".00030") if lane == 2 else (".2032", ".0018"))
    holdout = []
    for i in range(4):
        market = fixture._market(
            220 + i,
            slot=rows[0].market.slot,
            price=start + direction * move * min(i, 2),
            direction=direction,
        )
        holdout.append(
            originals.Sample(market, market.observed_unix + 0.05, market.observed_unix + 0.06)
        )
    dev = proof["development"]
    release = grant("x", s.digest(proof), development=dev, issued=fixture.C1 + 480)
    results = {
        arm: s.drive(
            root, key, dev, "x", feed(release, holdout), release=release, assignments=[], arm=arm
        )
        for arm in s.ARMS
    }
    return dict(
        plan=key,
        steps=steps,
        development=dev,
        lineage=s.digest(proof),
        keys=g.keys,
        revision=g.revision,
        journal=g.journal,
        lane=f"LANE_{lane}",
        instrument=market.slot.instrument_id,
        side="BUY" if direction == 1 else "SELL",
        holdout="x",
        results=results,
        order=s.digest(release.order),
    )


@contextmanager
def frozen(root):
    paths = [root, *root.rglob("*")]
    for path in paths:
        path.chmod(0o500 if path.is_dir() else 0o400)
    try:
        yield
    finally:
        for path in paths:
            path.chmod(0o700 if path.is_dir() else 0o600)


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    root = tmp_path_factory.mktemp("paper").resolve()
    return root, produce(root, 2, 1, cold=True)


@pytest.mark.parametrize("lane,direction", [(2, 1), (2, -1), (5, 1), (5, -1)])
def test_cold_trace_to_action(original, tmp_path, lane, direction):
    if (lane, direction) == (2, 1):
        root, pins = original
    else:
        root = tmp_path.resolve()
        pins = produce(root, lane, direction)

    with frozen(root):
        before = generations._snapshot(root)
        report = generations.audit(root, pins, trusted=s.digest(pins))
        assert before == report["archive"] == generations._snapshot(root)
    assert report["source"] == "FIXTURE"
    assert report["authority"] == "NONE"
    assert report["economic_benefit"] == report["regular_cycles"] == report["autonomy"] == "OPEN"
    assert report["persistence_time"] == "UNRECORDED"
    trace = report["generations"]
    assert [r["session"] for r in trace] == list("01ABC")
    assert [r["next_read"] for r in trace[1:]] == list("ABCx")
    assert [r["cost_test_changed"] for r in trace] == [False] * 3 + [True] * 2
    versions = []
    parent = None
    for row in trace:
        assert row["action"] == "OBSERVE" and row["parent"] == parent
        assert [x["version"] for x in row["reads"]] == versions[-2:]
        assert all(x["known"] < row["event"] for x in row["reads"])
        assert row["reviewed"] < row["timing"]["observation"]["known"] <= row["closed"]
        if row["model"]:
            assert row["estimate"]["known"] == row["timing"]["observation"]["known"]
            versions.append(row["model"])
        parent = row["step"]
    assert len(set(versions)) == 4
    hold = report["holdout"]
    assert hold["action_change"] and hold["contrast"]["first_action_change"]["index"] == 2
    arms = hold["arms"]
    assert not arms["wait"]["reads"]
    earlier, later = arms["before"], arms["after"]
    assert [a["version"] for a in (earlier, later)] == versions[-2:]
    assert earlier["account"]["problems"] == ["OPEN", "UNMEASURED"]
    assert earlier["account"]["net"] is None
    assert earlier["reads"][1]["fill"]["side"] == pins["side"]
    assert earlier["reads"][1]["status"] == "FIRST_FILL_BOOKED"
    assert later["account"]["problems"] == ["UNMEASURED"]
    assert all(r["choice"] == "WAIT" and not r["fill"] for r in later["reads"])


def test_archive_must_be_read_only(original):
    root, pins = original
    with pytest.raises(ValueError, match="READ_ONLY"):
        generations.audit(root, pins, trusted=s.digest(pins))


@pytest.mark.parametrize(
    "change",
    [
        "untrusted",
        "lane",
        "revision",
        "side",
        "instrument",
        "key",
        "order",
        "lineage",
        "holdout",
        "swap",
        "missing",
        "extra",
        "signature",
        "raw",
        "parent",
        "version",
        "time",
        "cost",
        "authority",
        "step",
        "model",
        "result",
        "late_change",
        "reprice",
    ],
)
def test_refuse_inconsistent_evidence(original, tmp_path, change, monkeypatch):
    folder, source_pins = original
    root = shutil.copytree(folder, tmp_path.resolve() / "archive")
    pins = deepcopy(source_pins)
    feedback = root / "feedback"
    packet = root / "capture" / pins["order"] / "0.packet"

    def rewrite(path, key, value):
        body = originals.study.read_v1(path)
        body[key] = value
        path.unlink()
        return originals.retain(path, body)

    if change in ("untrusted", "lane"):
        pins["lane"] = "LANE_5"
    elif change in ("side", "instrument", "revision", "lineage", "order", "holdout"):
        pins[change] = {"side": "SELL", "revision": "a" * 40, "holdout": "y"}.get(change, "a" * 64)
        if change == "order":
            pins["order"] = originals.study.read_v1(feedback / "A.step")["link"]["order"]
    elif change == "key":
        pins["keys"]["producer"] = pins["keys"]["mandate"]
    elif change == "swap":
        pins["results"]["after"] = pins["results"]["before"]
    elif change == "missing":
        (feedback / "A.forecast").unlink()
    elif change == "extra":
        shutil.copyfile(packet, packet.with_name("100.packet"))
    elif change == "signature":
        path = packet.with_name("end.json")
        signatures = originals.study.read_v1(path)["signatures"]
        signatures["producer"] = signatures["reviewer"]
        rewrite(path, "signatures", signatures)
    elif change == "raw":
        bodies = originals.study.read_v1(packet)["bodies"]
        bodies["mark"] += "20"
        rewrite(packet, "bodies", bodies)
    elif change in ("cost", "time", "version", "authority", "parent"):
        path = feedback / "C.forecast"
        forecast = originals.study.read_v1(path)
        pred = forecast["predictions"]
        if change == "cost":
            card = pred[0]["card"]
            card["body"]["total_cost_quote"] = "0"
            card["sha256"] = generations.feedback.canonical_digest_v1(card["body"])
        elif change == "version":
            pred.reverse()
        key, value = {
            "time": ("reviewed", forecast["reviewed"] + 1),
            "authority": ("authority", "APPLY"),
            "parent": ("parent", pins["steps"]["A"]),
        }.get(change, ("predictions", pred))
        forecast_pin = rewrite(path, key, value)
        pins["steps"]["C"] = rewrite(feedback / "C.step", "forecast", forecast_pin)
    elif change == "step":
        pins["steps"]["C"] = rewrite(feedback / "C.step", "automatic_followup", True)
    elif change == "model":
        version = originals.study.read_v1(feedback / "1.step")["model"]
        rewrite(feedback / (version + ".model"), "version", "f" * 64)
    elif change == "result":
        pins["results"]["before"]["result"] = pins["results"]["after"]["result"]
    elif change == "late_change":
        snapshot = generations._snapshot
        calls = iter([False, True])
        monkeypatch.setattr(
            generations, "_snapshot", lambda root: "a" * 64 if next(calls) else snapshot(root)
        )
    elif change == "reprice":
        read = s._read_arm

        def inconsistent(*args):
            rows, closure, stats = read(*args)
            if args[2] == "before":
                s._prediction(rows[1])["card"]["body"]["total_cost_quote"] = "0"
            return rows, closure, stats

        monkeypatch.setattr(s, "_read_arm", inconsistent)

    trusted = s.digest(source_pins if change == "untrusted" else pins)
    reason = {
        "late_change": "CHANGED",
        "reprice": "REPRICE",
        "untrusted": "ANCHORS",
        "step": "STEP",
        "cost": "ANCHOR",
        "parent": "ANCHOR",
        "time": "ANCHOR",
        "authority": "ANCHOR",
        "version": "ANCHOR",
        "extra": "INVENTORY",
        "raw": "FIXTURE_BODY",
    }.get(change)
    with frozen(root), pytest.raises((ValueError, FileNotFoundError), match=reason):
        generations.audit(root, pins, trusted=trusted)
    if change == "missing":
        assert not (feedback / "A.forecast").exists()
