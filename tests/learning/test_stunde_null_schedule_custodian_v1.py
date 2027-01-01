"""Only disposable files and signing keys. No real allocation, admin rights or service."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_schedule_custodian_v1 as c
from tests.learning import test_stunde_null_schedule_commission_v1 as fixture
from tests.learning.test_stunde_null_schedule_storage_v1 import (
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
mac, s = c.mac, c.s


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACL and descriptor handling")
def test_native_empty_only(tmp_path):
    root = tmp_path.resolve()
    script = Path("scripts/ops/offline_schedule_custody_layout_v1.c").resolve()
    # Call only the internal layout builder under a nonprivileged uid in an isolated tree.
    assert os.getuid() != 0
    source = root / "local.c"
    source.write_text(
        '#define main unused_main\n#include "' + str(script) + '"\n#undef main\n'
        "int main(int argc, char **argv){if(argc!=2)return 2;"
        'stage(open(".",O_RDONLY|O_DIRECTORY),argv[1],getuid());return 0;}\n'
    )
    exe = root / "local"
    subprocess.run(
        ["/usr/bin/clang", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(exe)], check=True
    )

    def trial(value, folder=root):
        return subprocess.run([str(exe), value], cwd=folder, text=True, capture_output=True)

    cycle = s.dg("local")
    assert trial("../bad").returncode and not (root / "PeakTrade").exists()
    first = trial(cycle)
    assert first.returncode == 0, first.stderr
    parent = root / "PeakTrade" / "custody-v1" / cycle
    assert {d.name for d in parent.iterdir()} == {"primary", "recovery", "issuance"}
    for d in parent.iterdir():
        assert not list(d.iterdir()) and d.stat().st_mode & 0o777 == 0o700
    assert trial(cycle).returncode
    other = root / "other"
    other.mkdir()
    (other / "PeakTrade").symlink_to(root / "PeakTrade")
    assert trial(s.dg("second"), other).returncode


@pytest.fixture
def lab(tmp_path, pressure, monkeypatch):
    home = tmp_path.resolve()
    t = SimpleNamespace(
        home=home, veto=False, refuse=set(), queries=[], cycle=s.dg("new"), pressure=pressure
    )
    t.state = home / ".local/state/peak_trade"
    for folder in ("scheduled-learning-v1", "scheduled-test-slots-v1"):
        (t.state / folder).mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(
        c, "pwd", SimpleNamespace(getpwuid=lambda _: SimpleNamespace(pw_dir=str(home)))
    )
    monkeypatch.setattr(mac, "SYSTEM", home / "isolated")
    t.folders = c._system(t.cycle)
    for name in ("primary", "recovery", "issuance"):
        (t.folders / name).mkdir(parents=True, mode=0o700)
    t.budget = home / "budget"
    t.parent = home / "client"
    t.budget.mkdir(mode=0o700)
    t.parent.mkdir(mode=0o700)
    t.keys = {k: SigningKey.generate() for k in ("service", "client", "reader", "registrar")}
    pub = {k: bytes(v.verify_key).hex() for k, v in t.keys.items()}
    t.sign = lambda role: lambda raw: t.keys[role].sign(raw).signature.hex()
    t.stop = lambda: t.veto
    t.origin_args = dict(
        cycle=t.cycle,
        trusted=mac.storage._identity(str(t.parent)),
        veto=t.stop,
        public=pub["service"],
    )
    t.origin = c.private_locations(t.parent, **t.origin_args)
    t.service_uid = os.getuid() + 1
    t.actual = mac._service
    monkeypatch.setattr(
        mac, "_service", lambda p: c.check(p["service_uid"] == t.service_uid, "SIM_ACCOUNT")
    )
    t.locations = c.service_locations(t.cycle, service_uid=t.service_uid)
    now = time.time_ns()
    t.policy = dict(
        revision="b" * 40,
        generation=1,
        client_uid=os.getuid(),
        service_uid=t.service_uid,
        client=pub["client"],
        reader=pub["reader"],
        budget=mac.storage._identity(str(t.budget)),
        pages=128,
        journal_bytes=2**20,
        scratch_bytes=2**16,
        known_ns=now,
        until_ns=now + 3600 * 10**9,
        timeout_ns=10**10,
    )
    t.assignment = c.proposal(
        t.origin,
        origin_pin=t.origin["sha256"],
        locations=t.locations,
        policy=t.policy,
        registrar=pub["registrar"],
    )
    t.pin = t.assignment["sha256"]
    t.grant = t.assignment["body"]["grant"]

    def permit(question):
        t.queries.append(question)
        return question["phase"] not in t.refuse

    def decide(question):
        return c.decision(
            question, assignment=t.pin, authorize=permit, sign=t.sign("registrar"), veto=t.stop
        )

    t.a = c.Assignment(t.assignment, t.pin, t.stop, decide)
    t.root, t.witness = [t.parent / t.cycle / name for name in ("orders", "witness")]
    t.physical = c.Reader(t.a, t.sign("reader"))
    t.service = c.Custodian(t.a, t.sign("service"), t.physical.inspect)
    t.real_exchange = c.Client._exchange
    t.client = c.Client(t.a, t.sign("client"), lambda: pytest.fail("unexpected connect"))
    t.reader = t.physical.budget_receipt
    if sys.platform != "darwin":
        monkeypatch.setattr(mac, "_peer", lambda *a: None)

    # Simulate the missing service identity. Use the actual request/response framing.
    def local(message):
        left, right = socket.socketpair()
        with left, right:
            limit = t.policy["pages"] * mac.PAGE
            until = message["query"]["until_ns"]
            mac._frame(left, until, limit, message)
            t.service.serve_one(right)
            return mac._frame(left, until, limit)

    monkeypatch.setattr(c.Client, "_exchange", lambda self, message: local(message))
    return t


def allocate(t):
    claim = t.client.reserve(create=True)
    assert claim == t.client.reserve()
    initial = t.service.allocate(budget_reader=t.reader)
    assert not initial["opened"] and initial["sequence"] == 0


def test_private_reuse_and_real_account_gate(lab):
    t = lab
    with pytest.raises(FileExistsError):
        c.private_locations(t.parent, **t.origin_args)
    with pytest.raises(ValueError, match="HOST_SERVICE_ACCOUNT"):
        t.actual(t.grant["body"])
    assert not any(t.root.iterdir())


@pytest.mark.parametrize("name", ["scheduled-learning-v1", "scheduled-test-slots-v1"])
def test_each_pause_blocks_before_writes(lab, name):
    t = lab
    (t.state / name / "PAUSE").symlink_to("missing")
    with pytest.raises(ValueError, match="CUSTODIAN_CLIENT"):
        t.client.reserve(create=True)
    assert not t.queries and not list(t.budget.iterdir())


def test_no_budget_no_allocation(lab):
    t = lab
    t.client.reserve()
    with pytest.raises((ValueError, RuntimeError), match="MISSING|LOST|STORAGE"):
        t.service.allocate(budget_reader=t.reader)
    assert all(not list(d.iterdir()) for d in t.folders.iterdir())


def test_no_self_approval_and_wrong_key(lab):
    t = lab
    t.refuse.add("reserve")
    with pytest.raises(ValueError, match="CUSTODIAN_DENIED"):
        t.client.reserve(create=True)
    assert not list(t.budget.iterdir())
    t.refuse.clear()
    response = []

    def replay(q):
        if not response:
            response.append(t.a.decide(q))
        return response[0]

    a = replace(t.a, decide=replay)
    assert a.permit("reserve")
    with pytest.raises(ValueError, match="JOURNAL"):
        a.permit("reserve")
    t.client.reserve(create=True)
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.service.allocate(
            budget_reader=lambda q: replace(t.physical, sign=t.sign("client")).budget_receipt(q)
        )
    t.refuse.add("allocate")
    with pytest.raises(ValueError, match="CUSTODIAN_DENIED"):
        t.service.allocate(budget_reader=t.reader)
    assert all(not list(d.iterdir()) for d in t.folders.iterdir())


def test_cold_handoff_and_revocation(lab):
    t = lab
    allocate(t)
    with pytest.raises((FileNotFoundError, ValueError)):
        t.client.open()
    assert not list(t.root.iterdir())
    dep = t.client.open(initialize=True)
    assert type(dep) is c.operations.Custody
    assert dep.trusted == replace(t.client).open().trusted == t.origin["sha256"]
    assert c.operations.Operations(t.stop, dep).poll()["body"]["status"] == "AWAITING_PROVIDERS"
    ctl = SigningKey.generate()
    directory = c.operations.drill.auth.Directory(
        t.cycle, 1, bytes(ctl.verify_key).hex(), 10**9, None, t.stop
    )
    archive, _ = dep.open(directory, t.stop)
    assert archive._current()["sequence"] == 2
    fixture.bind_day(archive)
    archive.checkpoint("1", 0, None, s.dg("one"))
    saved = archive._current()
    assert saved["days"] == {"1": [s.dg("one")]}
    (t.folders / "primary" / mac.DB).unlink()
    second = replace(t.client).open()
    cold, _ = second.open(directory, t.stop)
    assert cold._current() == saved
    with pytest.raises(ValueError, match="CUSTODIAN_REUSE"):
        t.client.open(initialize=True)
    assert len({q["nonce"] for q in t.queries}) == len(t.queries)
    t.refuse.add("open")
    with pytest.raises(ValueError, match="CUSTODIAN_DENIED"):
        cold.verify()


def test_issuance_marker_blocks_recreation(lab):
    t = lab
    allocate(t)
    for folder in ("primary", "recovery"):
        for path in (t.folders / folder).iterdir():
            path.unlink()
    with pytest.raises(ValueError, match="CUSTODIAN_ISSUED"):
        t.service.allocate(budget_reader=t.reader)


def test_lost_origin_never_reinitialized(lab):
    t = lab
    allocate(t)
    t.client.open(initialize=True)
    (t.witness / "origin.json").unlink()
    with pytest.raises((FileNotFoundError, ValueError)):
        t.client.open()
    with pytest.raises(ValueError, match="CUSTODIAN_REUSE"):
        t.client.open(initialize=True)
    assert not (t.witness / "origin.json").exists()


def test_only_pending_origin_recovers(lab):
    t = lab
    allocate(t)
    t.refuse.add("commit")
    with pytest.raises(ValueError, match="CUSTODIAN_DENIED"):
        t.client.open(initialize=True)
    t.refuse.clear()
    with pytest.raises(ValueError, match="PROGRESS_INCOMPLETE"):
        t.client.open()
    assert t.client.open(initialize=True).trusted == t.origin["sha256"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS peer credentials")
def test_real_peer_refuses_same_account(lab, monkeypatch):
    t = lab
    allocate(t)
    monkeypatch.setattr(c.Client, "_exchange", t.real_exchange)
    left, right = socket.socketpair()
    with left, right, pytest.raises(ValueError, match="HOST_PEER"):
        replace(t.client, connect=lambda: left).open(initialize=True)
    assert not list(t.root.iterdir())


def test_swapped_service_directory_cannot_reopen(lab):
    t = lab
    allocate(t)
    target = t.folders / "issuance"
    target.rename(target.with_name("previous"))
    target.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="CUSTODIAN_SERVICE"):
        t.client.open(initialize=True)
    assert not list(t.root.iterdir())


def test_client_cannot_replace_assignment_or_reader(lab):
    t = lab
    with pytest.raises(ValueError, match="SEAL"):
        replace(t.a, trusted=s.dg("other")).read()
    with pytest.raises(ValueError, match="CUSTODIAN_BINDING"):
        c.proposal(
            t.origin,
            origin_pin=t.origin["sha256"],
            locations=t.locations,
            policy=t.policy,
            registrar=t.policy["client"],
        )
    other = dict(t.locations, recovery=t.locations["primary"])
    with pytest.raises(ValueError, match="CUSTODIAN_LAYOUT"):
        c.proposal(
            t.origin,
            origin_pin=t.origin["sha256"],
            locations=other,
            policy=t.policy,
            registrar=t.assignment["body"]["registrar"],
        )


def test_lost_budget_and_revoked_witness(lab):
    t = lab
    allocate(t)
    dep = t.client.open(initialize=True)
    assert dep.trusted == t.origin["sha256"]
    ledger = t.budget
    ledger.rename(t.home / "former-budget")
    ledger.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="STORAGE_PROGRESS_IDENTITY"):
        t.client.open()
    assert not any(ledger.iterdir())


def test_veto_during_authorization(lab):
    t = lab

    def revoked(q):
        result = t.a.decide(q)
        t.veto = True
        return result

    with pytest.raises(ValueError, match="HOST_STOP"):
        replace(t.client, assignment=replace(t.a, decide=revoked)).reserve(create=True)
    assert not list(t.budget.iterdir()) and not list((t.folders / "issuance").iterdir())


def test_complete_channel_exchange(lab, monkeypatch):
    t = lab
    allocate(t)
    monkeypatch.setattr(c.Client, "_exchange", t.real_exchange)
    peer = mac._peer
    requests = []

    def simulated_peer(channel, uid):
        assert uid in (t.service_uid, os.getuid())
        peer(channel, os.getuid())

    monkeypatch.setattr(mac, "_peer", simulated_peer)

    def respond(right):
        with right:
            t.service.serve_one(right)

    with ThreadPoolExecutor(max_workers=1) as pool:

        def connect():
            left, right = socket.socketpair()
            requests.append(pool.submit(respond, right))
            return left

        client = replace(t.client, connect=connect)
        first = client.open(initialize=True)
        assert replace(client).open().trusted == first.trusted == t.origin["sha256"]
        assert len(requests) > 2
        for request in requests:
            request.result()
