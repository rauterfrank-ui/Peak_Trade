"""Private temporary role handoffs, ephemeral signing callbacks and logical clocks."""

from pathlib import Path
import pytest
from scripts.ops.autonomy_control_v1 import rollenakte as x, entwicklungsbetrieb as host
from src.ops.filegate_recovery_authority_v1 import _signed
from src.experiments.double_play_comparison_lock_v1 import digest
from tests.ops import test_development_intake_v1 as intake, test_development_series_v1 as series

pytestmark = pytest.mark.usefixtures("n1_path_reservation")

NS = 10**9


@pytest.fixture
def lab(tmp_path, monkeypatch):
    l = intake.lab.__wrapped__(tmp_path, monkeypatch)
    monkeypatch.setattr(x, "time_ns", lambda: l.now[0] * NS)
    folders = {name: tmp_path / name for name in l.keys}
    for path in folders.values():
        path.mkdir(mode=0o700)
    l.folders = folders
    return l


def exchange(l, roster):
    return x.Exchange(
        l.folders, roster, trusted=digest(roster), permitted=lambda key: key == digest(roster)
    )


def serve(e, l, task):
    role = task["role"]
    return e.respond(
        role, digest(task), approve=lambda _: True, sign=lambda body: _signed(body, l.keys[role])
    )


def test_all_six_handoffs(lab):
    release = intake.release(lab)
    doc = x.orders.load(release["collection"]["roles"])
    roles = doc["register"]
    evidence = {role: proof["body"]["checks"] for role, proof in doc["proofs"].items()}
    e = exchange(lab, roles)
    assert e.registration(evidence) is None

    def answer():
        for role, folder in lab.folders.items():
            for path in folder.glob("*.request"):
                task = x.records.packet(path)
                serve(exchange(lab, roles), lab, task)
                assert e.serve(role, task, approve=None, sign=None) == e.reply(task)

    answer()
    assert e.registration(evidence) is None
    answer()
    assert e.registration(evidence) == doc
    body = x.orders.load(release["collection"]["order"])["mandate"]["body"]
    ref = release["collection"]["roles"]
    for _ in range(2):
        assert e.collection(ref, body) is None
        answer()
    order = e.collection(ref, body)
    assert order == x.orders.load(release["collection"]["order"])
    release["collection"]["order"] = lab.save("received", order)
    assert intake.collection.manifest(release, intake.REV, [2]).key == digest(body)
    assert sum(len(list(v.glob("*.reply"))) for v in lab.folders.values()) == 6


def test_denial_and_wrong_service(lab):
    ref = lab.register("DEVELOP")
    doc = x.orders.load(ref)
    e = exchange(lab, doc["register"])
    b = doc["proofs"]["producer"]["body"]
    task = e.request("producer", "PROOF", b)
    with pytest.raises(ValueError, match="ROLE"):
        e.serve("mandate", task, approve=None, sign=None)
    with pytest.raises(ValueError, match="REFUSED"):
        e.serve("producer", task, approve=lambda _: False, sign=None)
    with pytest.raises(ValueError, match="SIGNATURE"):
        e.serve(
            "producer", task, approve=lambda _: True, sign=lambda b: _signed(b, lab.keys["mandate"])
        )
    with pytest.raises(ValueError, match="ROUTE"):
        e.request("mandate", "PROOF", b)
    assert e.reply(task) is None

    def withdraw(_):
        Path(lab.active["path"]).unlink()
        return True

    with pytest.raises(FileNotFoundError):
        e.serve("producer", task, approve=withdraw, sign=None)
    lab.save("active", dict(status="ACTIVE", generation=digest("one")))
    with pytest.raises(ValueError, match="WITHDRAWN"):
        exchange(lab, doc["register"]).reply(task)


def test_durable_development_withdrawal(lab, tmp_path):
    ref = lab.register("DEVELOP")
    for folder in ("records", "control", "registry"):
        (tmp_path / folder).mkdir(mode=0o700)
    cfg = dict(
        revision=intake.REV,
        authority="NONE",
        identity=digest("test"),
        canonical="TEST",
        records=str(tmp_path / "records"),
        control=str(tmp_path / "control"),
        reserve_ns=NS,
        expires_ns=700 * NS,
        request=digest("request"),
        groups=digest("groups"),
        keys=lab.public,
    )
    release = dict(paper_only=True, development=dict(lab.save("manifest", cfg), roles=ref))

    def current():
        return host.approved(release, intake.REV, [1, 2], registry=tmp_path / "registry")

    assert current().snapshot()[0] == {}
    Path(lab.active["path"]).unlink()
    with pytest.raises(FileNotFoundError):
        current()
    lab.save("active", dict(status="ACTIVE", generation=digest("one")))
    with pytest.raises(ValueError, match="WITHDRAWN"):
        current()
    assert len(list((tmp_path / "registry").iterdir())) == 1
    assert not list((tmp_path / "records").iterdir())


def test_complete_exchange_after_reopen(lab, tmp_path, monkeypatch):
    seq = series.sequence.__wrapped__()
    s = series.lab.__wrapped__(tmp_path, seq, monkeypatch)
    lab.keys.update(s.roles)
    lab.public.update({k: v.verify_key.encode().hex() for k, v in s.roles.items()})
    ref = lab.register("DEVELOP")
    register = x.orders.roles(ref, intake.REV, "DEVELOP")
    monkeypatch.setattr(x, "time_ns", lambda: s.now[0] * NS)
    # This fixture supplies a previously checked OPEN and controlled host returns.
    monkeypatch.setattr(x.orders, "verify_command", lambda series, event: None)

    def current():
        store = s.open()
        store.register = register
        return store

    for i, p in enumerate(seq):
        event = s.event(i, p)
        e = exchange(lab, register)
        if i in (2, 6):
            assert e.step(current)["wait"] == x.FLOW[i]
            current().advance(event, gate=lambda: None, select=True)
        else:
            task = e.step(current, command=event["body"])
            assert task["role"] == x.ROLES[x.FLOW[i]]
            serve(e, lab, task)
            exchange(lab, register).step(current, command=event["body"])
        assert not current().snapshot()[2]
        ack = e.step(current)
        assert ack["role"] == "reviewer"
        serve(e, lab, ack)
        exchange(lab, register).step(current)
        assert current().snapshot()[2]
    assert e.step(current) == current().audit()
    assert sum(len(list(v.glob("*.reply"))) for v in lab.folders.values()) == 16


def test_lost_reply_and_proof_change(lab, monkeypatch):
    doc = x.orders.load(lab.register("DEVELOP"))
    e = exchange(lab, doc["register"])
    b = doc["proofs"]["producer"]["body"]
    task = e.request("producer", "PROOF", b)
    commit = x.records.write

    def interrupt(*args):
        commit(*args)
        raise InterruptedError

    with monkeypatch.context() as mp:
        mp.setattr(x.records, "write", interrupt)
        with pytest.raises(InterruptedError):
            serve(e, lab, task)
    assert e.respond("producer", digest(task), approve=None, sign=None) == e.reply(task)
    ref = b["checks"]["read_original"]
    lab.save(Path(ref["path"]).name, dict(passed=False))
    with pytest.raises(ValueError, match="CHANGED"):
        e.registration({k: v["body"]["checks"] for k, v in doc["proofs"].items()})


def test_proof_must_still_match_at_signing(lab):
    doc = x.orders.load(lab.register("DEVELOP"))
    e = exchange(lab, doc["register"])
    b = doc["proofs"]["producer"]["body"]
    task = e.request("producer", "PROOF", b)
    path = Path(b["checks"]["restart"]["path"])

    def change(_):
        lab.save(path.name, dict(passed=False))
        return True

    with pytest.raises(ValueError, match="CHANGED"):
        e.respond("producer", digest(task), approve=change, sign=None)
    assert not list(lab.folders["producer"].glob("*.reply"))
