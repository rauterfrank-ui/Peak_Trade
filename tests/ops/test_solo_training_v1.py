"""Synthetic public-format observations, private journal and disposable local signers."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from statistics import fmean
from types import SimpleNamespace as NS

import pytest

from scripts.ops.solo_paper_v1 import training as t
from tests.ops import test_paper_walkforward_v1 as w

a = w.a
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def isolated(root, mp, *, five=False):
    if five:
        w.five_sessions(mp)
    else:
        mp.setattr(w.socket.socket, "connect", pytest.fail)
        mp.setattr(w.socket.socket, "connect_ex", pytest.fail)
    generation = a.generation

    def inert(*args, **kw):
        template = generation(*args, **kw)
        template["receiver_sha256"] = t.settlement.rehearsal_receiver(root / "receiver/receiver")
        return template

    mp.setattr(a, "generation", inert)


def training(root, refs, keys, prior=None, successor=None):
    history, current = deepcopy((refs[:-1], refs[-1]))
    prior = deepcopy(prior or [])
    trust = a.checked(Path(current["preview"]) / "preview.json", current["pin"])["trust"]
    profile = t.roles.roster(
        owner="a" * 64,
        revision=trust["revision"],
        keys=trust["keys"],
        programs={k: a.digest(k) for k in trust["keys"]},
        plan=t.plan(current["pin"], history, prior, successor),
        starts=a.START - 20,
        expires=a.START + 80000,
    )
    folder = root / ("training-" + current["pin"])
    x = NS(
        root=root,
        folder=folder,
        current=current,
        trust=trust,
        calls=[],
        done=folder / "result.json",
    )
    x.state = t.roles.Snapshot(
        t.roles.fingerprint(profile),
        profile["revision"],
        profile["plan"],
        profile["programs"],
        a.time.time(),
    )

    def signer(role):
        def sign(body):
            assert body["role"] == role and body["authority"] == "NONE"
            assert body["automatic_followup"] is False
            x.calls.append((role, body["schema"]))
            return a._signed(body, keys[role])

        return sign

    x.case = t.Training(
        profile, history, prior, successor, lambda: x.state, signer("mandate"), signer("reviewer")
    )
    for name in ("controller.lock", "host-budget.lock"):
        (root / "directory" / name).touch(mode=0o600)
    return x


def trigger(x):
    report = a.checked(Path(x.trust["series"]) / "review.json", x.current["review"])
    certs = {k: report["slots"][k]["certificate"] for k in t.LANES}
    assert (
        a.calendar.review(
            x.trust, certs, anchors=x.trust["keys"], preview_pin=x.current["pin"], training=x.case
        )
        == x.current["review"]
    )
    return t.files.read_v1(x.done)


def cold(x):
    case = replace(x.case, mandate_sign=pytest.fail, reviewer_sign=pytest.fail)
    before = w.chain.snapshot(x.root)
    pin = t.advance(case, x.current)
    assert w.chain.snapshot(x.root) == before
    return a.checked(x.done, pin)


def test_automatic_updates(tmp_path, monkeypatch):
    tmp_path = tmp_path / "study"
    tmp_path.mkdir(mode=0o700)
    isolated(tmp_path, monkeypatch, five=True)
    prior = []
    forecasts = {}
    versions = {k: [] for k in t.LANES}

    def transition(refs, preview, pin, trust, keys):
        n = len(refs)
        if n < 3:
            at = a.time.time()
            subject = w.p.propose(refs, preview, pin, anchors=trust["keys"], prior=prior, at=at)
            prior.append(dict(at=at, signatures=a.sign(keys, subject)))
            return
        x = training(tmp_path, refs, keys, prior, dict(preview=str(preview), pin=pin))
        result = trigger(x)
        assert result["status"] == "FORECAST_READY" and len(x.calls) == 4
        review = result["review"]
        prior.append(dict(at=review["at"], signatures=review["signatures"]))
        for label, key in result["pairs"].items():
            forecasts[n, label] = key
            folder = tmp_path / f"archive-{label}" / "forecasts"
            name = f"scheduled-{trust['batch']['run']}-s{label}"
            body = a.checked(folder / (name + ".json"), key)
            before, after = [t.files.load(folder / (p + ".model"), p) for p in body["versions"]]
            assert len(before["rows"]) == n - 1 and before["rows"] == after["rows"][:-1]
            assert after["versions"][-1]["parent"] == before["version"]
            assert after["versions"][-1]["gross"] != before["versions"][-1]["gross"]
            assert after["versions"][-1]["gross"] == fmean(
                (r["last"] - r["first"]) / r["first"] for r in after["rows"]
            )
            if n == 4:
                assert versions[label][-1] == before["version"]
            versions[label].append(after["version"])
        if n == 3:
            assert cold(x) == result
            assert not any(Path(trust["supervisor"]).iterdir())

    _, keys, refs = a.build(tmp_path, monkeypatch, on_preview=transition, forecasts=forecasts)
    x = training(tmp_path, refs, keys)
    result = trigger(x)
    assert result["status"] == "DEVELOPMENT_READY" and result["authority"] == "NONE"
    for label, key in result["pairs"].items():
        body = a.checked(x.folder / ("lane-" + label) / "result.json", key)
        assert body["versions"][0] == versions[label][-1]
        assert [row["count"] for row in body["estimates"]] == [4, 5]
        for n in (3, 4):
            report = a.checked(tmp_path / f"series-{n}" / "review.json", refs[n]["review"])
            learning = report["slots"][label]["learning"]
            assert learning["forecast"]["pair"] == forecasts[n, label]
            assert learning["trained"] is False and learning["forecast"]["action"] == "OBSERVE"


def short_series(tmp_path, mp, *, lag=3, inert=True):
    root = tmp_path / "study"
    root.mkdir(mode=0o700)
    if inert:
        isolated(root, mp)
    _, keys, refs = a.build(root, mp, lag=lag)
    return training(root, refs, keys)


def test_final_reconnect_and_loss(tmp_path, monkeypatch):
    x = short_series(tmp_path, monkeypatch)
    original = t.archive.develop

    def stop_after_first(*args, **kw):
        original(*args, **kw)
        raise InterruptedError

    with monkeypatch.context() as mp:
        mp.setattr(t.archive, "develop", stop_after_first)
        with pytest.raises(InterruptedError):
            trigger(x)
    assert not x.done.exists() and len(x.calls) == 4
    first = x.folder / "lane-2" / "result.json"
    assert first.is_file() and not (x.folder / "lane-5" / "result.json").exists()
    previous = w.chain.snapshot(first.parent)
    result = trigger(x)
    assert w.chain.snapshot(first.parent) == previous and len(x.calls) == 4
    assert cold(x) == result
    for lane in t.LANES:
        folder = x.folder / ("lane-" + lane)
        body = a.checked(folder / "result.json", result["pairs"][lane])
        assert [e["count"] for e in body["estimates"]] == [2, 3]
        assert body["estimates"][1]["parent"] == body["versions"][0]
    lost = folder / (body["versions"][-1] + ".model")
    lost.unlink()
    with pytest.raises(FileNotFoundError):
        t.advance(x.case, x.current)
    assert not lost.exists() and len(x.calls) == 4


def test_not_training_input(tmp_path, monkeypatch):
    x = short_series(tmp_path, monkeypatch, lag=0)
    with pytest.raises(ValueError, match="MEASUREMENT"):
        trigger(x)
    assert not x.calls and not list(x.folder.rglob("*.model"))


def test_installed_receiver_not_accepted(tmp_path, monkeypatch):
    x = short_series(tmp_path, monkeypatch, inert=False)
    with pytest.raises(ValueError, match="TRAINING_SCOPE"):
        trigger(x)
    assert not x.calls and not x.folder.exists()


def test_exclusions_and_gaps(tmp_path, monkeypatch):
    x = short_series(tmp_path, monkeypatch)
    with t.originals.verify_existing(), pytest.raises(ValueError, match="SOLO_TRAINING"):
        trigger(x)
    with pytest.raises(ValueError, match="TRAINING_PLAN"):
        t.advance(replace(x.case, history=x.case.history[::-1]), x.current)
    with t.maintenance.locked(), pytest.raises(BlockingIOError):
        t.advance(x.case, x.current)
    before = replace(x.state, now=x.state.now - 1)
    with pytest.raises(ValueError, match="TRAINING_CLOCK"):
        t.advance(replace(x.case, snapshot=lambda: before), x.current)
    for path in (
        x.root / "series-0" / "excluded.json",
        x.root / "supervisor-2" / "recovery-blocked.json",
    ):
        path.touch()
        with pytest.raises(ValueError, match="TRAINING_EXCLUDED"):
            t.advance(x.case, x.current)
        path.unlink()
    assert not x.folder.exists()
    x.folder.mkdir(mode=0o700)
    x.done.touch()
    with pytest.raises(ValueError, match="TRAINING_GAP"):
        t.advance(x.case, x.current)
    assert not x.calls


def test_withdrawal_and_wrong_decision(tmp_path, monkeypatch):
    x = short_series(tmp_path, monkeypatch)

    def wrong(subject):
        return x.case.mandate_sign(dict(subject, plan="f" * 64))

    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        t.advance(replace(x.case, mandate_sign=wrong), x.current)
    assert len(x.calls) == 1

    def withdraw(subject):
        x.state = replace(x.state, active_pin=None)
        return x.case.reviewer_sign(subject)

    with pytest.raises(ValueError, match="WITHDRAWN"):
        t.advance(replace(x.case, reviewer_sign=withdraw), x.current)
    assert len(x.calls) == 3
    assert not x.done.exists() and not list(x.folder.glob("*.approval"))
    assert not list(x.folder.rglob("*.model"))


def test_first_publication_triggers_training(tmp_path, monkeypatch):
    root = tmp_path / "study"
    root.mkdir(mode=0o700)
    isolated(root, monkeypatch)
    original = a.calendar.review
    prepared = []

    def prepare(refs, preview, pin, trust, keys):
        if len(refs) == 2:
            x = training(root, refs + [dict(preview=str(preview), pin=pin)], keys)
            x.case = replace(x.case, snapshot=lambda: replace(x.state, now=a.time.time()))
            prepared.append(x)

    def publish(trust, certs, **kw):
        report = Path(trust["series"]) / "review.json"
        if prepared and not report.exists():
            kw["training"] = prepared[0].case
        return original(trust, certs, **kw)

    monkeypatch.setattr(a.calendar, "review", publish)
    _, _, refs = a.build(root, monkeypatch, on_preview=prepare)
    (x,) = prepared
    assert len(x.calls) == 4
    result = t.files.read_v1(x.done)
    assert a.checked(x.folder / "intent.json", result["intent"])["refs"] == refs
    assert result["status"] == "DEVELOPMENT_READY"
    assert not list(root.rglob("schedule.json"))


def test_non_development_report_skips_learning(tmp_path, monkeypatch):
    """Isolate report classification. This is not a signed comparison run."""
    x = short_series(tmp_path, monkeypatch)
    report = Path(x.trust["series"]) / "review.json"
    previous = a.checked(report, x.current["review"])
    certs = {k: previous["slots"][k]["certificate"] for k in t.LANES}
    inventory = a.calendar.closed_inventory(
        x.trust, anchors=x.trust["keys"], preview_pin=x.current["pin"]
    )
    monkeypatch.setattr(a.calendar, "closed_inventory", lambda *args, **kw: inventory)
    outside = dict(x.trust, calendar=dict(x.trust["calendar"], development=[]))
    with t.originals.preview_outputs([report]) as draft:
        a.calendar.review(outside, certs, anchors=x.trust["keys"], preview_pin=x.current["pin"])
        assert all(draft[report]["slots"][k]["learning"] is None for k in t.LANES)
    assert a.checked(report, x.current["review"]) == previous and not x.folder.exists()
