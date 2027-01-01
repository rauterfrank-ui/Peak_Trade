"""Only disposable files and signing keys. No real allocation, admin rights or service."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import base64
import json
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
from tests.learning import test_stunde_null_schedule_measurement_v1 as measurements
from tests.learning import test_stunde_null_schedule_commission_v1 as fixture
from tests.learning.test_stunde_null_schedule_storage_v1 import (
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
mac, s, ctl = c.mac, c.s, c.control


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


def public_records(t):
    keys = dict(
        client=t.keys["client"],
        physical_reader=t.keys["reader"],
        progress=t.keys["service"],
        registrar=t.keys["registrar"],
    )
    for name in (
        "auditor",
        "directory",
        "role_reader",
        "role_author",
        "role_custodian",
        "role_supervisor",
        "role_witness",
    ):
        keys[name] = SigningKey.generate()
    public = {n: bytes(key.verify_key).hex() for n, key in keys.items()}
    packet, grant, origin = t.a.read()
    common = dict(generation=1, cycle=t.cycle, authority="NONE")
    source = "a" * 40
    base = dict(**common, state="DORMANT", source_candidate=source)
    alloc = dict(
        **base,
        schema="peaktrade.s4.offline.allocation.v1",
        public_keys=public,
        channels=["first"],
        service_locations=t.locations,
        register_limits={k: grant[k] for k in ("pages", "journal_bytes", "scratch_bytes")},
        register_bytes=mac.reservation(t.grant, t.grant["sha256"])["bytes"],
        archive_parent=t.origin_args["trusted"],
        client_uid=os.getuid(),
        service_uid=t.service_uid,
        budget=grant["budget"],
    )

    def encode(row):
        return json.dumps(row, sort_keys=True).encode()

    raw = encode(alloc)
    pin = ctl._sha(raw)
    proofs = {
        k: key.sign(
            f"PeakTrade/OfflineAssignment/KeyPossession/v1|{k}|{pin}".encode()
        ).signature.hex()
        for k, key in keys.items()
    }
    a = encode(dict(sha256=pin, body=base64.b64encode(raw).decode(), proofs=proofs))
    rev = grant["revision"]
    release = dict(authority="NONE", main=rev, signal=rev, copy=rev, reader=rev)
    source = s.sealed(dict(status="SOURCE_ONLY", authority="NONE", release=release))
    anchors = dict(
        revision=rev, tree="c" * 40, assignment_sha256=pin, assignment_file_sha256=ctl._sha(a)
    )
    r = s.sealed(
        dict(
            **base,
            **anchors,
            schema="peaktrade.s4.offline.release-binding.v1",
            source=source,
            scope="SOURCE_ONLY",
        )
    )
    routes = {
        k: dict(enabled=True, principal=k, handle="g1/" + k, public=v) for k, v in public.items()
    }
    routes["progress"]["operations"] = [[mac.proof.VERSION, "progress", "register.state"]]
    policy = dict(
        **common,
        **anchors,
        schema="peaktrade.s4.offline.assignment-rules.v1",
        scope="OFFLINE_THROUGH_12A_RULES_ONLY",
        state="ISSUED",
        calendar_pin=grant["calendar"]["sha256"],
        issuance=True,
        live=False,
        release_sha256=r["sha256"],
        release_file_sha256=ctl._sha(encode(r)),
        signing=dict(default="DENY", channels=alloc["channels"], routes=routes),
        veto=dict(default="DENY"),
        validity=dict(
            renew=False, pause_extends=False, until="prebound.calendar_end_ns+host_timeout_ns"
        ),
        deadlines=dict(
            host_timeout_ns=5 * 10**9, signer_timeout_ns=10**9, directory_timeout_ns=10**9
        ),
    )
    return a, encode(r), policy


def observer(t, monkeypatch):
    a, r, t.rules = public_records(t)

    def files():
        return a, r, json.dumps(s.sealed(t.rules)).encode()

    monkeypatch.setattr(ctl, "_files", files)
    monkeypatch.setattr(ctl, "pwd", c.pwd)
    binding = ctl._binding(t.a, *ctl.inspect_rules(files()))
    t.head = dict(
        binding=binding,
        epoch=1,
        status="CLEARED",
        kill_switch=False,
        revoked=False,
        unresolved=False,
        authority="NONE",
    )
    t.history = t.home / "observer"
    t.history.mkdir(mode=0o700)
    t.clear = lambda: (t.history / f"clear-{t.head['epoch']}-{s.dg(t.head)}").touch(exist_ok=False)
    t.clear()
    monkeypatch.setattr(ctl, "_history", lambda binding: t.history)
    t.peer = ctl._peer
    t.reads = []

    def mock_peer(channel, uid):
        assert uid in (0, t.service_uid)
        assert channel in (t.left, t.right, t.signing)

    monkeypatch.setattr(ctl, "_peer", mock_peer)
    frame = mac._frame

    def pump(channel, until, limit, send=None):
        value = frame(channel, until, limit, send)
        if channel is t.left and send is not None:
            t.reads.append(send)
            ctl.answer_one(t.right, service_uid=t.service_uid, current=lambda: t.head)
        if channel is t.signing and send is not None:
            request = frame(t.signer, until, limit)
            answer = dict(request=s.dg(request), signature=t.progress(request))
            frame(t.signer, until, 4096, t.signing_reply(answer))
        if channel is t.left and send is None:
            return t.reply(value)
        return value

    monkeypatch.setattr(mac, "_frame", pump)
    t.reply = lambda v: v
    t.calls = []

    def progress(request):
        assert request["role"] == "progress" and request["topic"] == mac.proof.VERSION
        assert request["binding"] == binding and request["head"] == s.dg(t.head)
        t.calls.append(request)
        msg = c.trace.message(
            request["query"], request["topic"], request["role"], request["state"], request["at_ns"]
        )
        return t.sign("service")(msg)

    t.progress = progress
    t.signing_reply = lambda v: v
    t.service = c.Custodian(t.a, t.signing, t.physical.inspect, t.left)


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
        until_ns=now + 10 * s.DAY,
        timeout_ns=5 * 10**9,
    )
    t.policy["calendar"] = measurements.confirmation(t.cycle, t.policy, now, ["a", "b"])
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
    t.left, t.right = socket.socketpair()
    t.signing, t.signer = socket.socketpair()
    with t.left, t.right, t.signing, t.signer:
        observer(t, monkeypatch)
        yield t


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


@pytest.mark.parametrize("name", ctl.PAUSES)
def test_service_pause_holds_across_restart(lab, name):
    t = lab
    flag = t.state / name / "PAUSE"
    flag.symlink_to("missing")
    with pytest.raises(ValueError, match="CONTROL_PAUSE"):
        t.service.allocate(budget_reader=lambda q: pytest.fail("reader"))
    assert not t.queries and not t.calls and not list((t.folders / "issuance").iterdir())
    flag.unlink()
    with pytest.raises(ValueError, match="CONTROL_HOLD"):
        replace(t.service)._host(allocate=True)
    t.head["epoch"] = 2
    with pytest.raises(ValueError, match="CONTROL_CLEARANCE"):
        t.service._host(allocate=True)
    t.clear()
    allocate(t)
    t.head["epoch"] = 1
    with pytest.raises(ValueError, match="CONTROL_HOLD|CONTROL_ROLLBACK"):
        replace(t.service)._host()


def test_no_fallback_to_service_home_or_bare_host(lab, monkeypatch):
    t = lab
    monkeypatch.setenv("HOME", "/var/empty")
    assert ctl.pauses(os.getuid()) == {name: False for name in ctl.PAUSES}
    with pytest.raises(ValueError, match="HOST_CONTROL"):
        mac.Host(t.grant, t.grant["sha256"], t.stop, None, None, None).provision()
    with pytest.raises(ValueError, match="CONTROL_CHANNEL"):
        monkeypatch.setattr(ctl, "_peer", t.peer)
        replace(t.service, observer=None)._host(allocate=True)
    if sys.platform == "darwin":
        with pytest.raises(ValueError, match="HOST_PEER"):
            t.service._host(allocate=True)
    assert not list((t.folders / "issuance").iterdir())


def test_observer_missing_path_latches(lab):
    t = lab
    (t.state / ctl.PAUSES[1]).rmdir()
    with pytest.raises(FileNotFoundError):
        t.service._host(allocate=True)
    assert (t.history / "hold-1").exists()


@pytest.mark.parametrize("field", ["kill_switch", "revoked", "unresolved"])
def test_negative_head_survives_reopen(lab, field):
    t = lab
    t.head[field] = True
    with pytest.raises(ValueError, match="CONTROL_HEAD|CONTROL_RETIRED"):
        t.service._host(allocate=True)
    t.head[field] = False
    with pytest.raises(ValueError, match="CONTROL_HOLD|CONTROL_RETIRED"):
        replace(t.service)._host(allocate=True)
    t.head["epoch"] = 2
    t.clear()
    if field == "revoked":
        with pytest.raises(ValueError, match="CONTROL_RETIRED"):
            t.service._host(allocate=True)
    else:
        t.service._host(allocate=True)


@pytest.mark.parametrize(
    "substitute",
    [
        lambda r: r.update(state="DORMANT", issuance=False),
        lambda r: r.update(live=True),
        lambda r: r["signing"]["routes"]["progress"].update(enabled=False),
        lambda r: r["signing"]["routes"]["progress"].update(operations=[]),
        lambda r: r["signing"]["routes"]["progress"].update(
            public=r["signing"]["routes"]["client"]["public"]
        ),
        lambda r: r["deadlines"].update(host_timeout_ns=10**10),
        lambda r: r["validity"].update(renew=True),
        lambda r: r.update(release_file_sha256="0" * 64),
        lambda r: r.update(generation=2),
        lambda r: r.update(revision="a" * 40),
    ],
)
def test_untrusted_or_dormant_policy_stops_before_transport(lab, substitute):
    t = lab
    substitute(t.rules)
    with pytest.raises(ValueError, match="CONTROL_"):
        t.service._host(allocate=True)
    assert not t.reads and not t.queries


@pytest.mark.parametrize("bad", ["epoch", "nonce", "future", "unknown", "missing", "revoked"])
def test_no_reply_reuse_or_implicit_clearance(lab, bad):
    t = lab

    def changed(r):
        if bad == "epoch":
            r["head"]["epoch"] += 1
        if bad == "nonce":
            r["query"] = s.dg(t.reads[0])
        if bad == "future":
            r["at_ns"] += 10**9
        if bad == "unknown":
            r["pauses"][ctl.PAUSES[0]] = 0
        if bad == "missing":
            r["pauses"].pop(ctl.PAUSES[1])
        if bad == "revoked":
            r["head"]["revoked"] = True
        return r

    gate = t.service._host(allocate=True).veto
    t.reply = changed
    with pytest.raises(ValueError, match="CONTROL_"):
        gate()
    with pytest.raises(ValueError, match="CONTROL_STOPPED"):
        gate()


def test_pause_after_permission_before_issuance(lab):
    t = lab
    t.client.reserve(create=True)

    def pause(q):
        result = t.a.decide(q)
        (t.state / ctl.PAUSES[0] / "PAUSE").touch()
        return result

    service = replace(t.service, assignment=replace(t.a, decide=pause))
    with pytest.raises(ValueError, match="CONTROL_PAUSE"):
        service.allocate(budget_reader=t.reader)
    assert all(not list(d.iterdir()) for d in t.folders.iterdir())


def test_pause_before_register_commit(lab, monkeypatch):
    t = lab
    allocate(t)
    dep = t.client.open(initialize=True)
    directory = c.operations.drill.auth.Directory(
        t.cycle, 1, bytes(SigningKey.generate().verify_key).hex(), 10**9, None, t.stop
    )
    archive, _ = dep.open(directory, t.stop)
    fixture.bind_day(archive)
    head = t.folders / "recovery" / mac.HEAD
    before = head.read_bytes()
    sync = mac._sync

    def stop(path):
        sync(path)
        if path.name == "head.next":
            (t.state / ctl.PAUSES[1] / "PAUSE").touch()

    monkeypatch.setattr(mac, "_sync", stop)
    with pytest.raises(ValueError, match="CONTROL_PAUSE"):
        archive.checkpoint("1", 0, None, s.dg("new"))
    assert head.read_bytes() == before


def test_veto_during_signature_rejects_receipt(lab):
    t = lab
    allocate(t)

    original = t.progress

    def stop(request):
        signature = original(request)
        t.head["revoked"] = True
        return signature

    t.progress = stop
    with pytest.raises(ValueError, match="CONTROL_RETIRED"):
        t.client.open(initialize=True)
    assert len(t.calls) == 1 and not list(t.root.iterdir())


def test_control_monotonic_and_utc_cutoffs(monkeypatch):
    for now, elapsed, ok in [
        (9, 9, True),
        (10, 9, False),
        (9, 10, False),
        (-1, 1, False),
        (1, -1, False),
    ]:
        monkeypatch.setattr(
            ctl, "time", SimpleNamespace(time_ns=lambda: now, monotonic_ns=lambda: elapsed)
        )
        if ok:
            assert ctl._clock(0, 0, 10) == now
        else:
            with pytest.raises(ValueError, match="CONTROL_TIMEOUT"):
                ctl._clock(0, 0, 10)


@pytest.mark.parametrize("kind", ["same", "replay", "wrong_key"])
def test_progress_signer_must_be_separate_and_bound(lab, kind):
    t = lab
    allocate(t)
    if kind == "same":
        t.service = replace(t.service, sign=t.left)
    elif kind == "replay":
        t.signing_reply = lambda row: dict(row, request="b" * 64)
    else:
        t.progress = lambda request: t.sign("client")(b"wrong")
    with pytest.raises(ValueError, match="CONTROL_SIGNER|JOURNAL_SIGNATURE"):
        t.client.open(initialize=True)
    assert not list(t.root.iterdir())


def test_independent_grant_policy_and_calendar(lab):
    t = lab
    allocation, p = ctl.inspect_rules(ctl._files())

    for pin in (None, s.dg("other")):
        with pytest.raises(ValueError, match="CONTROL_CALENDAR"):
            ctl._binding(t.a, allocation, dict(p, calendar_pin=pin))

    def change(**values):
        packet = c.proposal(
            t.origin,
            origin_pin=t.origin["sha256"],
            locations=t.locations,
            policy=dict(t.policy, **values),
            registrar=t.assignment["body"]["registrar"],
        )
        return replace(t.a, packet=packet, trusted=packet["sha256"])

    for params in [
        dict(timeout_ns=10**10),
        dict(generation=2),
        dict(revision="c" * 40),
        dict(pages=127),
    ]:
        with pytest.raises(ValueError, match="CONTROL_GRANT"):
            ctl._binding(change(**params), allocation, p)
    with pytest.raises(ValueError, match="CONTROL_CALENDAR"):
        ctl.Guard(change(until_ns=time.time_ns() + 10**9), t.left, t.stop)
    assert not t.reads


def test_no_allocation_without_independent_signer(lab):
    t = lab
    with pytest.raises(ValueError, match="CONTROL_SIGNER"):
        replace(t.service, sign=t.left).allocate(budget_reader=lambda q: pytest.fail("unexpected"))
    assert not t.queries and not list((t.folders / "issuance").iterdir())


def test_no_symbolic_clearance(lab):
    t = lab
    marker = next(t.history.iterdir())
    marker.unlink()
    marker.symlink_to("missing")
    with pytest.raises(ValueError, match="CONTROL_MARKER"):
        t.service._host(allocate=True)
    assert not t.queries


def test_replaced_policy_in_flight(lab):
    t = lab
    gate = t.service._host(allocate=True).veto
    t.rules["issuance"] = False
    with pytest.raises(ValueError, match="CONTROL_CHANGED"):
        gate()
    assert not t.queries
