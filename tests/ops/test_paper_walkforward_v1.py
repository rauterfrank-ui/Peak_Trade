"""Public-format observations with generated markets, disposable journal and test keys."""

from copy import deepcopy
from pathlib import Path
import socket
import json
import subprocess
import pytest
from scripts.ops.paper_evidence_v1 import walkforward as w
from tests.ops import test_paper_progression_v1 as chain

a, p = chain.a, chain.p
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def five_sessions(mp):
    def block(*args, **kw):
        pytest.fail("unexpected network operation")

    mp.setattr(socket.socket, "connect", block)
    mp.setattr(socket.socket, "connect_ex", block)
    original = a.generation

    def five(*args, **kw):
        template = original(*args, **kw)
        template["calendar"]["development"].extend(
            ["study:0000000000000007", "study:0000000000000008"]
        )
        return template

    mp.setattr(a, "generation", five)


def scenario(folder, mp, hook=None, side="BUY"):
    five_sessions(mp)
    prior = []
    forecasts = {}

    def approve(refs, preview, pin, trust, keys):
        n = len(refs)
        opts = dict(at=a.time.time(), prior=deepcopy(prior), anchors=trust["keys"])
        decision = p.propose(refs, preview, pin, **opts)
        signatures = a.sign(keys, decision)
        if n >= 3:
            review = dict(
                refs=deepcopy(refs), at=opts["at"], prior=opts["prior"], signatures=signatures
            )
            training = a.sign(keys, w.request(pin, review))
            pins = w.prepare(
                preview, pin, anchors=trust["keys"], review=review, signatures=training
            )
            for lane, key in pins.items():
                forecasts[n, lane] = key
            if hook:
                hook(preview, pin, trust, review, decision, pins, training)
        prior.append(dict(at=opts["at"], signatures=signatures))

    template, keys, refs = a.build(folder, mp, on_preview=approve, forecasts=forecasts, side=side)
    return template, keys, refs, forecasts


def test_consumption(tmp_path, monkeypatch):
    verify = w.verify_input

    def pinned(root, plan, release, first, folder, certificate):
        with pytest.raises(ValueError, match="ANCHOR"):
            verify(root, plan, release, first, folder, "0" * 64)
        return verify(root, plan, release, first, folder, certificate)

    monkeypatch.setattr(w, "verify_input", pinned)
    template, keys, refs, pins = scenario(tmp_path, monkeypatch)
    for lane in ("2", "5"):
        forecasts = []
        for i in (3, 4):
            report = a.checked(tmp_path / f"series-{i}" / "review.json", refs[i]["review"])
            learning = report["slots"][lane]["learning"]
            f = learning["forecast"]
            assert f["pair"] == pins[i, lane]
            assert f["authority"] == "NONE" and f["action"] == "OBSERVE"
            assert f["above_cost"] == ([True, False] if i == 3 else [False, True])
            forecasts.append(f)
        assert forecasts[0]["versions"][1] == forecasts[1]["versions"][0]
        # Independent complete-series fitting must recover M2 exactly, with
        # only C added to the after version. Never include a holdout session.
        output = tmp_path / f"end-{lane}"
        output.mkdir(mode=0o700)
        entry = template["candidates"][lane][0]
        args = (output, int(lane), entry["plan"], refs)
        kw = dict(anchors=template["keys"], signatures=a.sign(keys, a.archive.request(*args)))
        final = a.archive.develop(*args, **kw)
        result = a.checked(output / "result.json", final)
        assert result["versions"][0] == forecasts[1]["versions"][1]
        assert len(result["history"]) == 5
        assert result["history"][-1]["row"] == learning["row"]
        source = Path(entry["archive"])
        assert len(list((source / "forecasts").glob("*.model"))) == 3
        assert not (source / "development.json").exists()
        # A parent withdrawn after C still invalidates the dependent pair.
        revoked = source / "forecasts" / (forecasts[0]["pair"] + ".revoked")
        revoked.touch()
        with pytest.raises(ValueError, match="REVOKED"):
            w._read(
                source,
                a.checked(source / "plan.json", entry["plan"]),
                f["session"],
                template["keys"],
                f["pair"],
            )
        revoked.unlink()


def cold():
    import sys
    from tempfile import TemporaryDirectory

    def blocked(*args, **kw):
        raise AssertionError("network")

    socket.socket.connect = socket.socket.connect_ex = blocked
    root, grant, row, slot = json.load(sys.stdin)
    root = Path(root)
    release = a.s.Release(**grant)
    order = release.order
    plan = a.checked(root / "plan.json", order["plan"])
    a.s.check_installation = lambda *args: None
    release.verify(plan, order["session"])
    binding = a.registration.reconstruct(slot)
    first = a.archive.replay.rebuild(row, binding.slot, binding.policy, None, order["session"])
    with TemporaryDirectory() as temp:
        arm = a.Arm(Path(temp).resolve(), order["session"], plan, first.market, None)
        print(a.digest(w.consume(root, plan, release, first, arm.session)))


def test_prospective_cold_reader(tmp_path, monkeypatch):
    consume = w.consume
    seen = []

    def independent(root, plan, release, first, session):
        key = release.order["plan"]
        folder = root / "capture" / a.digest(release.order)
        assert not list(folder.glob("*.packet")) and not list(folder.glob("*.result"))
        assert not (root / (release.order["session"] + ".observation")).exists()
        before = chain.snapshot(root)
        row = dict(
            point=first.evidence(),
            bodies=a.s._raw(first, "PUBLIC"),
            received=first.market.observed_unix,
        )
        slot = a.registration.candidate(root, key, first.market)
        result = subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-c",
                "from tests.ops.test_paper_walkforward_v1 import cold; cold()",
            ],
            input=json.dumps([str(root), vars(release), row, slot], default=str),
            text=True,
            capture_output=True,
            cwd=w.feedback.paper.REPO,
        )
        assert result.returncode == 0, result.stderr
        actual = consume(root, plan, release, first, session)
        assert a.digest(actual) == result.stdout.splitlines()[-1]
        assert chain.snapshot(root) == before
        seen.append((release.order["lane"], release.order["session"]))
        return actual

    monkeypatch.setattr(w, "consume", independent)
    scenario(tmp_path, monkeypatch, side="SELL")
    assert len(set(seen)) == len(seen) == 4


def test_registered_pair_and_failures(tmp_path, monkeypatch):
    from tests.ops import test_paper_continuation_v1 as timer

    five_sessions(monkeypatch)
    # Keep all four test reservations outside the real manual exclusion window.
    monkeypatch.setattr(timer.sel, "clock", a.fixture.C1 + 3 * 12000 - 60)
    x = timer.sel.scenario(tmp_path, monkeypatch, 3)
    trust = a.checked(x.case.preview / "preview.json", x.case.pin)["trust"]
    review = x.options["review"]
    opts = dict(anchors=trust["keys"], review=review)
    training = a.sign(x.case.keys, w.request(x.case.pin, review))
    before = chain.snapshot(tmp_path)
    for wrong in (x.options["endorsement"], review["signatures"]):
        with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
            w.prepare(*x.args, **opts, signatures=wrong)
    with pytest.raises(ValueError, match="FORECAST_PHASE"):
        w.prepare(
            *x.args,
            anchors=trust["keys"],
            review=dict(review, refs=review["refs"][:2]),
            signatures=training,
        )
    assert before == chain.snapshot(tmp_path)

    # Interrupted after model persistence but before either reader can use it.
    with monkeypatch.context() as patch:

        def interrupt(*args):
            raise InterruptedError

        patch.setattr(w, "retain", interrupt)
        with pytest.raises(InterruptedError):
            w.prepare(*x.args, **opts, signatures=training)
    assert not list(tmp_path.rglob("forecasts/*.json"))
    pins = w.prepare(*x.args, **opts, signatures=training)
    frozen = chain.snapshot(tmp_path)
    assert pins == w.prepare(*x.args, **opts, signatures=training)
    assert frozen == chain.snapshot(tmp_path)
    root, pin, record = timer.register(x)
    assert record["continuation"]["pairs"] == pins
    timer.supervisor._recheck(record)
    timer.c.current(record)
    observation = record["continuation"]["observations"]["5"]
    source = Path(observation["archive"])
    plan = a.checked(source / "plan.json", observation["plan"])
    name = observation["next_session"]

    def read(key):
        return w._read(source, plan, name, trust["keys"], key)

    with pytest.raises(ValueError, match="ANCHOR"):
        read(pins["2"])
    body, models = read(pins["5"])
    for model in models:
        assert set(model["sessions"]) == set(plan["development"][: len(model["rows"])])
        assert set(model["sessions"]).isdisjoint(plan["comparison"] + plan["replication"])
    path = source / "forecasts" / (body["versions"][-1] + ".model")
    missing = path.with_suffix(".missing")
    path.rename(missing)
    with pytest.raises(FileNotFoundError):
        timer.c.current(record)
    assert not path.exists()
    missing.rename(path)
    revoked = source / "forecasts" / (pins["5"] + ".revoked")
    revoked.touch()
    with pytest.raises(ValueError, match="REVOKED"):
        timer.c.dispatch(trust, pin)
    assert timer.supervisor._schedule(root, pin) == record
    assert not x.case.job.launch.actions
    assert list(root.iterdir()) == [root / "schedule.json"]
