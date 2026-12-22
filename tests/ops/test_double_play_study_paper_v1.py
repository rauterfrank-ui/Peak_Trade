"""Simulated signed documents and archives only. No network, runtime settings or session starts."""

from hashlib import sha256
import json
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey
from scripts.ops import prepare_double_play_preregistration_v1 as registration
from scripts.ops import run_zkp_lane1_paper_v1 as runner
from src.ops.filegate_recovery_authority_v1 import _signed
from src.experiments import double_play_study_trust_v1 as trust
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_paper_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_study_control_v1 as study
from tests.ops import test_slot5_paper_v1 as real

NS = study.NS


@pytest.fixture(scope="module")
def proof():
    return study.native.proof.__wrapped__()


class SignedSeries(study.Series):
    def __init__(self, tmp, patch):
        super().__init__(tmp)
        self.signers = {name: SigningKey.generate() for name in set(trust.ROLE.values())}
        keys = {name: bytes(key.verify_key).hex() for name, key in self.signers.items()}
        self.d = trust.VerifiedDirectory(
            self.a.owner,
            self.a.receiver,
            self.a.inbox,
            keys=keys,
            checkpoint=lambda key: self.latest,
        )
        for group in trust.ROLE:
            (self.d.owner / group).mkdir(exist_ok=True)
        patch.setattr(registration, "source", lambda: self.source)
        self.exchange = peer.Exchange(self.d, self.sign("producer"), self.notify, 2)
        self.tamper = False

    def sign(self, role):
        return lambda body: _signed(body, self.signers[role])

    def issue(self, group, key, value):
        packet = self.d.wrap(group, key, value, self.sign(trust.ROLE[group]))
        study.put(self.d.owner / group / (key + ".json"), packet)

    def enroll(self):
        keys = self.d.keys
        body = b"SYNTHETIC PAPER TERMS ONLY"
        doc = sha256(body).hexdigest()
        self.document = self.d.owner / "contracts" / doc
        self.document.parent.mkdir()
        self.document.write_bytes(body)
        old = self.a.get("guarantees", self.rule["guarantee"])
        terms = sealed(dict(old["terms"]["body"], issuer=digest(keys["issuer"]), document=doc))
        ref = terms["sha256"]
        self.rule["guarantee"] = ref
        self.p.update(
            producer=digest(keys["producer"]),
            reviewer=digest(keys["reviewer"]),
            rule=digest(self.rule),
        )
        self.key = digest(self.p)
        self.issue("programs", self.key, sealed(self.p))
        self.issue(
            "orders", self.key, dict(self.order, study=self.key, reviewer=self.p["reviewer"])
        )
        self.issue("rules", self.p["rule"], sealed(self.rule))
        self.issue("guarantees", ref, dict(status="VALID", terms=terms))
        self.coverage = dict(
            document=doc,
            terms=ref,
            contract=self.rule["contract"],
            decision="BINDING",
            funding="ALL_SETTLEMENTS",
            execution="BOTH_ARMS_INCLUDING_TERMINAL_AND_UNFILLED",
            limits=terms["body"]["coverage"],
            verified_ns=275 * NS,
            through_ns=self.rule["through_ns"],
        )
        self.issue("coverage", ref, self.coverage)
        self.status = dict(
            document=doc,
            terms=ref,
            study=self.key,
            state="ACTIVE",
            known_ns=290 * NS,
            expires_ns=500 * NS,
        )
        self.latest = digest(self.status)
        self.issue("status", self.key, self.status)

    def notify(self, kind, head):
        if kind == "VERIFY":
            current = study.c.current(self.root, program=sealed(self.p), trusted=self.key)
            if current["step"] == "REVIEW":
                self.issue(
                    "phases",
                    head,
                    dict(
                        head=head,
                        study=self.key,
                        reviewer=self.p["reviewer"],
                        rule=self.p["rule"],
                        regime="early",
                        window=current["task"]["window"],
                        at_ns=study.c.registration.time_ns(),
                        phase=digest("market"),
                        dependence_basis=digest("groups"),
                        stationarity_basis=digest("test"),
                        stationarity="PASS",
                        independent="PASS",
                        risk="PASS",
                    ),
                )
        if hasattr(self, "child"):
            req = dict(
                owner=str(self.d.owner),
                receiver=str(self.d.receiver),
                inbox=str(self.d.inbox),
                keys=self.d.keys,
                status=self.latest,
                source=self.source,
                now=study.c.registration.time_ns(),
                study=self.key,
                root=str(self.root),
                kind=kind,
                head=head,
            )
            print(json.dumps(req), file=self.child.stdin, flush=True)
            assert self.child.stdout.readline().strip() == "OK"
            return
        return peer.process(
            self.root,
            directory=self.d,
            trusted=self.key,
            expected=head,
            kind=kind,
            sign_reviewer=self.sign("reviewer"),
        )

    def tick(self, data=None):
        if self.head is None:
            self.enroll()
        if data is not None:
            self.exchange.submit(
                sealed(
                    dict(
                        study=self.key,
                        parent=self.head,
                        producer=self.p["producer"],
                        rule=self.p["rule"],
                        known_ns=study.c.registration.time_ns(),
                        data=data,
                    )
                )
            )
        self.ack = paper.loop.study_step(
            self.root, expected=self.head, trusted_program=self.key, directory=self.d
        )
        self.head = self.ack["head"]
        if self.ack["witness_before_ns"]:
            self.exchange.review(self.head)
        return self.ack

    def send(self, data, step):
        if not data or data.get("kind") not in ("POINT", "CAPTURE"):
            return super().send(data, step)
        e = data["prefix"][-1]
        ref = data["archive"][-1]
        root = self.d.receiver / ref["session"]
        if e["kind"] == "OPEN":
            self.adapter = paper.PaperSession(
                self.root, self.head, self.key, self.d, lambda *a: self.frame, self.exchange
            )
            self.adapter.begin(root, self.rule["revision"], "TEST")
        self.frame = dict(e, parents=data.get("parents"))
        self.market(ref)
        decision = e["decision"]
        result = dict(status="WAIT", decision_id=decision, source_hashes=self.snap["hashes"])
        if e["kind"] != "HOLD":
            self.adapter.before(e["kind"], decision, e["target"])
            assert not self.adapter.failure, self.adapter.failure
            opened = e["kind"] == "OPEN"
            fill = dict(
                instrument_id="TEST",
                quantity="1" if opened else "2",
                mark_price=e["mark"],
                fill_price="101" if opened else "109",
                notional="101" if opened else "218",
                fee=".101" if opened else ".218",
                slippage_cost="1" if opened else "2",
                side="BUY" if opened else "SELL",
                event_time_unix=e["known"] + 0.1,
            )
            plan = dict(source_hashes=self.snap["hashes"], decision_id=decision)
            result.update(
                status="FIRST_FILL_BOOKED" if opened else "NET_REVERSAL_BOOKED",
                lane_id="LANE_5",
                authority="NONE",
                orders_sent=0,
                permits_created=0,
                fill=fill,
                accounting_output_digest=digest(fill),
            )
            if opened:
                study.put(root / "opening-plan.json", plan)
                study.put(root / "opening-fill.json", result)
            else:
                result.update(
                    previous_episode_id="old", current_contracts="1", target_contracts="-1"
                )
                study.put(root / "reversals" / "old.json", dict(result, plan=plan))
            if self.tamper:
                result["fill"]["quantity"] = "11"
        if e["funding"]:
            study.put(
                root / "funding" / "435000.json",
                dict(
                    event_id="paper-funding:TEST:435000",
                    amount_usd=".11",
                    accounting_digest=digest("funded"),
                    terms=dict(
                        instrument_id="TEST",
                        currency="USD",
                        position_side="SHORT",
                        position_contracts="1",
                        contract_size="1",
                        event_time_unix=435,
                        observed_unix=436,
                        next_funding_unix=525,
                        realized_rate=".001",
                        preceding_mark_close_usd="110",
                        source_hashes=self.snap["hashes"],
                    ),
                ),
            )
        file = paper._path(self.d.receiver, ref)
        study.put(file, result)
        self.adapter.after(file)
        if self.adapter.failure:
            raise ValueError("STUDY_GAP")
        self.head = self.adapter.head
        return self.adapter.ack["context"]

    def market(self, ref):
        self.snap = paper.sources.capture(self.d.receiver, ref)
        market = SimpleNamespace(
            native_contract=paper.sources.metadata(self.snap["spec"]),
            source_hashes=self.snap["hashes"],
            mark=self.snap["raw"]["mark"][0]["markPx"],
        )
        self.adapter.market(ref["capture"], market)


def test_separated_reviewer_and_paper(tmp_path, monkeypatch, proof):
    s = SignedSeries(tmp_path, monkeypatch)
    complete(s, monkeypatch, proof)


def complete(s, monkeypatch, proof):
    run, data, _ = s.sample(monkeypatch, proof)
    run.clock[0] = 481
    s.frame = data["tape"]["body"]["events"][-1]
    ref = data["archive"][-1]
    s.market(ref)
    path = paper._path(s.d.receiver, ref)
    study.put(path, dict(status="WAIT", decision_id="FINAL_HOLD", source_hashes=s.snap["hashes"]))
    s.adapter.after(path)
    run.clock[0] = 484
    s.adapter.finish()
    ack = s.adapter.ack
    assert not s.adapter.failure, (s.adapter.failure, ack["action"])
    assert s.adapter.done and ack["authenticated"] and ack["authority"] == "NONE"
    assert ack["receipt"]["body"]["result"]["body"]["blocks"] == 1
    assert ack["step"] == "REGISTER"
    assert len(list((s.d.owner / "witnesses").glob("*.json"))) == 4
    assert len(list((s.d.owner / "reviews").glob("*.json"))) == 1


def test_wrong_actual_fill(tmp_path, monkeypatch, proof):
    s = SignedSeries(tmp_path, monkeypatch)
    s.tamper = True
    with pytest.raises(ValueError, match="STUDY_GAP"):
        s.sample(monkeypatch, proof)
    state = study.c.current(s.root, program=sealed(s.p), trusted=s.key)
    assert state["action"] == "INVALID_PAPER_OBSERVATION_FAILED"


@pytest.mark.parametrize(
    "fault", ["unsigned", "withdrawn", "rollback", "coverage", "document", "expiry", "substitution"]
)
def test_unproven_contract_stops_study(tmp_path, monkeypatch, proof, fault):
    s = SignedSeries(tmp_path, monkeypatch)
    run = study.prior.Run(monkeypatch, proof)
    run.shadow()
    run.account()
    s.start(run)
    run.clock[0] = 301
    if fault == "unsigned":
        study.put(s.d.owner / "orders" / (s.key + ".json"), s.order)
    if fault == "withdrawn":
        status = dict(s.status, state="REVOKED")
        s.issue("status", s.key, status)
        s.latest = digest(status)
    if fault == "rollback":
        s.latest = digest("different current status")
    if fault == "coverage":
        s.issue("coverage", s.rule["guarantee"], dict(s.coverage, execution="BOOK_ONLY"))
    if fault == "document":
        s.document.write_bytes(b"other document")
    if fault == "expiry":
        status = dict(s.status, expires_ns=301 * NS)
        s.issue("status", s.key, status)
        s.latest = digest(status)
    if fault == "substitution":
        f = s.d.owner / "coverage" / (s.rule["guarantee"] + ".json")
        payload = json.loads(f.read_bytes())
        payload["body"]["value"]["limits"]["quantity"] = "10"
        study.put(f, payload)
    ack = s.tick()
    assert ack["step"] == "STOP" and ack["action"].startswith("INVALID_")
    assert s.tick() == ack


@pytest.mark.usefixtures("n1_path_reservation")
def test_real_driver_ordering(tmp_path, monkeypatch, capsys):
    trace = []

    class Probe:
        def begin(self, *args):
            trace.append("BEGIN")

        def market(self, capture, market):
            self.hashes = dict(market.source_hashes)

        def before(self, kind, decision, target):
            trace.append((kind, decision))

        def after(self, path):
            result = json.loads(path.read_bytes())
            if result["status"] == "WAIT":
                assert "funding" in self.hashes and result["source_hashes"] == self.hashes
                trace.append("WAIT")
            if result["status"] in ("FIRST_FILL_BOOKED", "NET_REVERSAL_BOOKED"):
                trace.append((result["status"], result["decision_id"]))

        def finish(self):
            trace.append("END")

    with runner.observe_paper5(Probe()):
        real.test_independent_slot5_booking_funding_resume_reversal(
            tmp_path, monkeypatch, capsys, 1, False, False, False
        )
    assert "WAIT" in trace
    for k, booking in (("OPEN", "FIRST_FILL_BOOKED"), ("EXIT", "NET_REVERSAL_BOOKED")):
        i = next(i for i, v in enumerate(trace) if v[0] == booking)
        assert trace[i - 1] == (k, trace[i][1])
    assert runner._study.get() is None


def test_review_signing_in_a_separate_process(tmp_path, monkeypatch, proof):
    import subprocess

    # The ephemeral reviewer key is generated inside the child. No signing
    # material crosses the test pipe. Only the test clocks and source are simulated.
    script = """
from pathlib import Path
import sys,json
from nacl.signing import SigningKey
from scripts.ops import prepare_double_play_preregistration_v1 as registration
from src.ops.filegate_recovery_authority_v1 import _signed
from src.experiments import double_play_study_trust_v1 as trust
from src.experiments import double_play_study_peer_v1 as peer
key=SigningKey.generate()
print(bytes(key.verify_key).hex(),flush=True)
for line in sys.stdin:
    data=json.loads(line)
    d=trust.VerifiedDirectory(data["owner"],data["receiver"],data["inbox"],keys=data["keys"],checkpoint=lambda k:data["status"])
    registration.source=lambda:data["source"]
    for mod in (peer.control.study,peer.control.study.lock,peer.control.study.shadow,peer.control.registration):
        mod.time_ns=lambda:data["now"]
    peer.process(Path(data["root"]),directory=d,trusted=data["study"],expected=data["head"],kind=data["kind"],sign_reviewer=lambda body:_signed(body,key))
    print("OK",flush=True)
"""
    with subprocess.Popen(
        ["./scripts/pt", "-B", "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            s = SignedSeries(tmp_path, monkeypatch)
            public = child.stdout.readline().strip()
            del s.signers["reviewer"]
            keys = dict(s.d.keys, reviewer=public)
            s.d = trust.VerifiedDirectory(
                s.a.owner, s.a.receiver, s.a.inbox, keys=keys, checkpoint=lambda k: s.latest
            )
            s.child = child
            s.exchange = peer.Exchange(s.d, s.sign("producer"), s.notify, 10)
            complete(s, monkeypatch, proof)
        finally:
            child.stdin.close()
        assert child.wait(timeout=20) == 0


def test_separated_roles_and_mailbox(tmp_path, monkeypatch):
    s = SignedSeries(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="ROLES"):
        trust.VerifiedDirectory(
            s.a.owner,
            s.a.receiver,
            s.a.inbox,
            keys=dict(s.d.keys, reviewer=s.d.keys["producer"]),
            checkpoint=lambda k: k,
        )
    key = digest("head")
    packet = s.d.wrap("witnesses", key, dict(head=key), s.sign("reviewer"))
    folder = s.d.owner / "witnesses"
    peer.publish(folder, key, packet)
    peer.publish(folder, key, packet)
    with pytest.raises(ValueError, match="CONFLICT"):
        peer.publish(folder, key, {})
    with pytest.raises(ValueError):
        s.d.wrap("reviews", key, {}, s.sign("producer"))
    with pytest.raises(ValueError, match="SCOPE"):
        s.d.unwrap("reviews", key, packet)


@pytest.mark.parametrize("fault", ["funding", "fee", "missing", "extra"])
def test_account_evidence_changed_before_independent_read(tmp_path, monkeypatch, proof, fault):
    s = SignedSeries(tmp_path, monkeypatch)
    run, data, _ = s.sample(monkeypatch, proof)
    root = s.d.receiver / "scheduled-105-s5"
    file = root / "funding" / "435000.json"
    if fault == "missing":
        file.unlink()
    elif fault == "funding":
        study.put(file, dict(json.loads(file.read_bytes()), amount_usd="0"))
    elif fault == "extra":
        study.put(root / "reversals" / "another.json", dict(fill=dict(event_time_unix=465)))
    else:
        for path in (root / "opening-fill.json", paper._path(s.d.receiver, data["archive"][0])):
            row = json.loads(path.read_bytes())
            row["fill"]["fee"] = "0"
            study.put(path, row)
    run.clock[0] = 481
    s.frame = data["tape"]["body"]["events"][-1]
    ref = data["archive"][-1]
    s.market(ref)
    path = paper._path(s.d.receiver, ref)
    study.put(path, dict(status="WAIT", decision_id="FINAL_HOLD", source_hashes=s.snap["hashes"]))
    s.adapter.after(path)
    run.clock[0] = 484
    s.adapter.finish()
    assert s.adapter.failure
    current = study.c.current(s.root, program=sealed(s.p), trusted=s.key)
    assert current["step"] == "STOP" and current["receipt"]["body"]["result"]["body"]["blocks"] == 0


@pytest.mark.parametrize("cut", [False, True])
def test_scheduled_paper_child_handoff(tmp_path, monkeypatch, cut):
    """Use the host's actual fd handoff and canonical launcher with a simulated child."""
    import subprocess
    from scripts.ops.scheduled_test_slots_v1 import host

    root = tmp_path / "scheduled-725-s5"
    trace = []

    class Listener(paper.PaperSession):
        def __init__(self):
            self.ack = self.failure = None
            self.done = False
            self.directory = SimpleNamespace(receiver=tmp_path)

        def begin(self, path, revision, instrument):
            assert path == root and revision == "rev" and instrument == "TEST"
            trace.append("begin")

        def before(self, kind, decision, target):
            trace.append((kind, decision, target))

        def after(self, path):
            assert path == root / "initial-result.json"
            trace.append("after")

        def finish(self):
            trace.append("finish")
            self.done = True

    script = """
from contextlib import ExitStack
from pathlib import Path
import sys
from scripts.ops import run_zkp_lane1_paper_v1 as driver
with ExitStack() as stack:
    root=Path(sys.argv[1])
    observer=driver._paper_receiver(stack)
    assert observer is not None
    observer.begin(root,"rev","TEST")
    observer.before("OPEN","decision","-25")
    if sys.argv[2]=="False":
        observer.after(root/"initial-result.json")
        observer.finish()
"""
    real_run = subprocess.run

    def probe(command, **kwargs):
        assert command[2] == "scripts.ops.slot5_paper_v1"
        assert len(kwargs["pass_fds"]) == 2
        kwargs["stderr"] = subprocess.PIPE
        result = real_run(
            [command[0], "-B", "-c", script, str(root), str(cut)], timeout=25, **kwargs
        )
        assert not result.returncode, result.stderr
        return result

    monkeypatch.setattr(host, "preflight", lambda: None)
    monkeypatch.setattr(host.subprocess, "run", probe)
    observer = Listener()
    from scripts.ops.autonomy_control_v1 import studien

    observer.head = digest("head")
    observer.key = digest("program")
    completions = []
    bridge = SimpleNamespace(timeout=5, request=lambda *args: completions.append(args))

    def start():
        with (tmp_path / "lock").open("wb") as lock:
            host.call_starter(5, ["start", "--run-root", root], lock)
            assert host._paper_channels[root] is None

    studien.dispatch((observer, bridge), root, start)
    assert len(completions) == 1 and completions[0][2]["completed"] != cut
    assert root not in host._paper_channels
    assert trace == ["begin", ("OPEN", "decision", "-25")] + ([] if cut else ["after", "finish"])
    assert bool(observer.failure) == cut and observer.done != cut


def test_scheduler_never_forwards_unbound_channel(tmp_path, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1 import host

    root = tmp_path / "scheduled-725-s5"
    monkeypatch.setattr(host, "preflight", lambda: None)
    monkeypatch.setenv(host._PAPER_FD, "123:1")

    def probe(command, **kwargs):
        assert host._PAPER_FD not in kwargs["env"]
        assert len(kwargs["pass_fds"]) == 1
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host.subprocess, "run", probe)
    with (
        host.observe_start(root, lambda: pytest.fail("wrong dispatch")),
        (tmp_path / "lock").open("wb") as lock,
    ):
        for slot, command, path in [
            (2, "start", root),
            (5, "prepare", root),
            (5, "resume", root),
            (5, "start", tmp_path / "other"),
        ]:
            host.call_starter(slot, [command, "--run-root", path], lock)


def test_signed_series_across_channel(tmp_path, monkeypatch, proof):
    from contextlib import ExitStack
    import os

    cls = paper.PaperSession
    with ExitStack() as stack:

        class Proxy:
            def __init__(self, *args):
                self.parent = cls(*args)

            def begin(self, root, *args):
                fd, timeout = stack.enter_context(self.parent._channel(root, 10))
                monkeypatch.setenv("PEAK_TRADE_PAPER5_RECEIPT_FD", f"{os.dup(fd)}:{timeout}")
                self.remote = runner._paper_receiver(stack)
                self.remote.begin(root, *args)

            def __getattr__(self, key):
                if key in ("market", "before", "after", "finish"):
                    return getattr(self.remote, key)
                return getattr(self.parent, key)

        monkeypatch.setattr(paper, "PaperSession", Proxy)
        complete(SignedSeries(tmp_path, monkeypatch), monkeypatch, proof)


@pytest.mark.parametrize("stage", ["notify", "wrap", "get"])
def test_blocked_transport_quarantines_late_work(stage, tmp_path):
    from threading import Event, current_thread
    from time import monotonic

    release = Event()
    worker = []
    calls = []

    def act(name):
        calls.append(name)
        if name == stage:
            worker.append(current_thread())
            release.wait(2)
        return {}

    directory = SimpleNamespace(
        inbox=tmp_path.resolve(), wrap=lambda *args: act("wrap"), get=lambda *args, **kw: act("get")
    )
    channel = peer.Exchange(directory, None, lambda *args: act("notify"), 1.5)
    key = digest("head")
    start = monotonic()
    try:
        with pytest.raises(ValueError, match="PEER_TIMEOUT"), peer.budget(start + 0.08):
            channel.submit(dict(body=dict(parent=key)))
        assert monotonic() - start < 1 and worker and worker[0].is_alive()
        with pytest.raises(ValueError, match="PEER_TIMEOUT"):
            channel.review(key)
    finally:
        release.set()
        for thread in worker:
            thread.join(2)
    assert not worker[0].is_alive()
    assert calls == ["wrap", "notify", "get"][: ["wrap", "notify", "get"].index(stage) + 1]
    assert (tmp_path / (key + ".json")).exists() == (stage != "wrap")
    with pytest.raises(ValueError, match="PEER_TIMEOUT"):
        channel.review(key)


def test_transport_uses_earliest_deadline_and_preserves_errors():
    from time import monotonic

    def notify(*args):
        raise RuntimeError("reviewer stopped")

    channel = peer.Exchange(None, None, notify, 1)
    with pytest.raises(ValueError, match="PEER_TIMEOUT"), peer.budget(monotonic() - 1):
        channel.review("late")
    with pytest.raises(RuntimeError, match="reviewer stopped"):
        channel.review("timely")


def test_signed_prefix_matches_full_replay_and_detects_drift(tmp_path, monkeypatch, proof):
    from copy import deepcopy

    s = SignedSeries(tmp_path, monkeypatch)
    run, data, _ = s.sample(monkeypatch, proof)
    ctx = s.adapter.ack["context"]
    sources = paper.sources
    refs = ctx["archive"]
    events = ctx["prefix"]
    parent = ctx["witnesses"][-1]["head"]

    def extension(rows=events, archive=refs, head=parent, rule=s.rule):
        return sources.guard(rows, archive, ctx, rule, s.d, 484 * NS, parent=head, attest=True)

    full = extension(head=None)
    assert full == s.d.get("witnesses", s.head)["originals"]
    seen = []
    original = sources.capture

    def count(receiver, ref):
        seen.append(ref)
        return original(receiver, ref)

    monkeypatch.setattr(sources, "capture", count)
    assert extension() == full
    assert seen == refs[-1:]
    # A previous settlement must survive the incremental path.
    following = [*events, deepcopy(data["tape"]["body"]["events"][-1])]
    following[-1]["kind"] = "HOLD"
    assert extension(following, data["archive"], s.head) == extension(
        following, data["archive"], None
    )
    seen.clear()
    sources.guard(
        data["tape"]["body"]["events"], data["archive"], ctx, s.rule, s.d, 484 * NS, parent=s.head
    )
    assert seen == data["archive"]
    for change in (
        dict(rows=[events[1], events[0], events[2]]),
        dict(archive=refs[::-1]),
        dict(head=s.head),
        dict(rule=dict(s.rule, max_exits=999)),
    ):
        with pytest.raises(ValueError, match="ORIGINAL_PREFIX"):
            extension(**change)
    old = refs[0]
    folder = s.d.receiver / old["session"] / "public" / old["capture"]
    for name in ("receipts", *sources.ROUTES):
        path = folder / (name + ".json")
        before = path.read_bytes()
        path.write_bytes(before + b" ")
        with pytest.raises(ValueError, match="ORIGINAL_(PIN|RECEIPT)"):
            extension()
        path.write_bytes(before)
    assert extension() == full
    path = folder / "book.json"
    backup = folder / "same.json"
    path.rename(backup)
    path.symlink_to(backup)
    with pytest.raises(OSError):
        extension()


def test_timeout_after_signed_response_durably_stops_series(tmp_path, monkeypatch, proof):
    from threading import Event, current_thread

    s = SignedSeries(tmp_path, monkeypatch)
    release = Event()
    waiting = []

    def signed_then_stuck(kind, head):
        s.notify(kind, head)
        if kind == "VERIFY" and getattr(s, "adapter", None) is not None:
            waiting.append(current_thread())
            release.wait(5)

    s.exchange.notify = signed_then_stuck
    market = s.market

    def before_first_point(ref):
        market(ref)
        s.exchange.timeout = 0.5

    monkeypatch.setattr(s, "market", before_first_point)
    try:
        with pytest.raises(AssertionError, match="ValueError"):
            s.sample(monkeypatch, proof)
        assert waiting and waiting[0].is_alive()
        assert s.adapter.pending is None
        assert s.d.get("witnesses", s.adapter.head)["originals"]
        stopped = study.c.current(s.root, program=sealed(s.p), trusted=s.key)
        assert stopped["step"] == "STOP" and stopped["action"] == "INVALID_PAPER_OBSERVATION_FAILED"
        assert stopped["diagnosis"]["code"] == "PEER_TIMEOUT"
        assert stopped["diagnosis"]["phase"] == "OPEN"
        assert stopped["diagnosis"]["parent"] == s.adapter.head
        assert stopped["diagnosis"]["remedy"] == "VERIFY_PEERS"
    finally:
        release.set()
        for thread in waiting:
            thread.join(2)
    assert study.c.current(s.root, program=sealed(s.p), trusted=s.key) == stopped


def test_incremental_journal_reopens_and_rejects_changed_history(tmp_path, monkeypatch, proof):
    s = SignedSeries(tmp_path, monkeypatch)
    s.sample(monkeypatch, proof)
    key = s.key
    store = peer.store
    with store.reader(s.root) as db:
        state = store.latest(db, key)
        assert state["context"] == s.adapter.ack["context"]
        last = state["sequence"]
        for n in (last - 1, last):
            message, head = store.last_message(db, key, n)
            assert message["body"] == s.d.get("inbox", head)["body"]
            data = message["body"]["data"]
            assert (
                "append" in data
                and "ref" in data
                and "prefix" not in data
                and "archive" not in data
            )
        (raw,) = db.execute("SELECT payload FROM study_v1 WHERE seq=?", (last - 1,)).fetchone()
        delta = json.loads(raw)
        assert delta["delta"]["count"] == 2
        assert not set(delta["state"]["context"]).intersection(("prefix", "archive", "witnesses"))
    with pytest.raises(RuntimeError):
        with store.locked(s.root) as db:
            db.execute("DELETE FROM study_v1 WHERE seq=?", (last,))
            raise RuntimeError("interruption")
    with store.reader(s.root) as db:
        assert store.latest(db, key) == state
    with store.locked(s.root) as db:
        db.execute("UPDATE study_v1 SET payload=? WHERE seq=?", (raw + b" ", last - 1))
    with store.reader(s.root) as db, pytest.raises(ValueError, match="STUDY_CHAIN"):
        store.latest(db, key)


def test_extension_rejects_ambiguous_full_and_incremental_data():
    with pytest.raises(ValueError, match="EXTENSION"):
        peer.review.extend(dict(kind="POINT", append={}, ref={}, prefix=[]), {})


@pytest.mark.parametrize(
    "free_gib,pressure,result",
    [
        (21, "NORMAL", "OK"),
        (20, "NORMAL", "WARN"),
        (10, "NORMAL", "STOP"),
        (50, "WARN", "WARN"),
        (50, "CRITICAL", "STOP"),
        (50, "UNKNOWN", "WARN"),
    ],
)
def test_local_capacity_boundaries(tmp_path, monkeypatch, free_gib, pressure, result):
    store = peer.store
    gib = 1024**3
    monkeypatch.setattr(store, "_load", lambda: [0.2, 0.1, 0.1])
    monkeypatch.setattr(store, "_memory_pressure", lambda: pressure)
    monkeypatch.setattr(
        store.os,
        "statvfs",
        lambda path: SimpleNamespace(f_blocks=460, f_frsize=gib, f_bavail=free_gib),
    )
    info = store.capacity(tmp_path)
    assert info["status"] == result and info["reserve_bytes"] == 10 * gib
    if result == "STOP":
        with pytest.raises(ValueError, match="STUDY_CAPACITY_STOP"):
            peer.publish(tmp_path.resolve(), digest("test"), {})
        assert not list(tmp_path.iterdir())
    else:
        store.require_capacity(tmp_path)
    if free_gib == 21:
        assert store.capacity(tmp_path, planned=11 * gib)["status"] == "STOP"


def test_pressure_mid_study_keeps_abort_and_cold_read_available(tmp_path, monkeypatch, proof):
    s = SignedSeries(tmp_path, monkeypatch)
    s.sample(monkeypatch, proof)
    monkeypatch.setattr(peer.store, "_memory_pressure", lambda: "CRITICAL")
    with pytest.raises(ValueError, match="STUDY_CAPACITY_STOP"):
        s.tick()
    assert study.c.current(s.root, program=sealed(s.p), trusted=s.key)["head"] == s.head
    study.c.abort(s.root, s.key, s.head, "PAPER_OBSERVATION_FAILED")
    check = study.c.current(s.root, program=sealed(s.p), trusted=s.key)
    assert check["step"] == "STOP" and check["action"] == "INVALID_PAPER_OBSERVATION_FAILED"


def _archive_fixture(tmp_path, monkeypatch):
    store = peer.store
    monkeypatch.setattr(store, "_load", lambda: [0.3, 0.2, 0.1])
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    root = tmp_path.resolve()
    key = digest("private test journal")
    state = dict(step="REVIEW", context={})
    with store.locked(root) as db:
        for i in range(4):
            state = store.append(db, key, dict(state), dict(position=i, detail="abc" * 2048), i + 1)
        rows = list(store.journal_rows(db, key))
    return store, root, key, state, rows


def _close(db, key, state):
    return peer.store.append(
        db,
        key,
        dict(state, step="REGISTER"),
        dict(peer="test", record=dict(comparison="frozen")),
        5,
        previous=state,
        close_block=True,
    )


def test_archive_exact_replay_after_rollback_and_cold_read(tmp_path, monkeypatch):
    store, root, key, state, original = _archive_fixture(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match="cut"), store.locked(root) as db:
        _close(db, key, state)
        assert db.execute("SELECT COUNT(*) FROM study_v1").fetchone() == (1,)
        raise RuntimeError("cut")
    with store.locked(root) as db:
        assert list(store.journal_rows(db, key)) == original
        closed = _close(db, key, state)
    with store.reader(root) as db:
        assert store.latest(db, key) == closed
        recovered = list(store.journal_rows(db, key))
        assert recovered[:-1] == original and recovered[-1][2] == closed["head"]
        assert store.last_message(db, key, 2) == (
            json.loads(original[1][1])["record"],
            original[0][2],
        )
        assert store.last_message(db, key, 5)[1] == state["head"]
        assert study.c.selection.history(db, key) == ["frozen"]
        assert db.execute("SELECT sum(length(payload)) FROM study_v1").fetchone()[0] < sum(
            len(x[1]) for x in original
        )
    with store.locked(root) as db:
        (packet,) = db.execute("SELECT payload FROM study_v1").fetchone()
        b = bytearray(packet)
        b[store._HEADER.size + 3] ^= 1
        db.execute("UPDATE study_v1 SET payload=?", (b,))
    with store.reader(root) as db, pytest.raises(ValueError, match="STUDY_CHAIN"):
        store.latest(db, key)


@pytest.mark.parametrize("reason", ["busy", "memory", "large"])
def test_archival_fallback_retains_old_rows_and_next_checkpoint(tmp_path, monkeypatch, reason):
    store, root, key, state, original = _archive_fixture(tmp_path, monkeypatch)
    with monkeypatch.context() as m, store.locked(root) as db:
        if reason == "busy":
            m.setattr(store, "_load", lambda: [1.2, 1.1, 0.7])
            assert store.capacity(root)["cpu_busy"]
        elif reason == "memory":
            m.setattr(store, "_memory_pressure", lambda: "WARN")
        else:
            m.setattr(store, "_MAX_BLOCK", 128)
        first = _close(db, key, state)
        assert db.execute("SELECT COUNT(*) FROM study_v1").fetchone() == (5,)
    with store.locked(root) as db:
        assert store.latest(db, key) == first
        second = store.append(db, key, dict(first, step="REVIEW"), {"test": True}, 6)
        second = _close(db, key, second)
    with store.reader(root) as db:
        assert store.latest(db, key) == second
        assert list(store.journal_rows(db, key))[:4] == original
        assert db.execute("SELECT COUNT(*) FROM study_v1").fetchone() == (6,)
        assert study.c.selection.history(db, key) == ["frozen", "frozen"]


def test_bad_archive_and_no_room_preserve_previous_commit(tmp_path, monkeypatch):
    store, root, key, state, original = _archive_fixture(tmp_path, monkeypatch)
    with (
        monkeypatch.context() as m,
        pytest.raises(ValueError, match="STUDY_ARCHIVE"),
        store.locked(root) as db,
    ):
        m.setattr(store.zlib, "compress", lambda *a, **kw: b"broken")
        _close(db, key, state)
    with (
        monkeypatch.context() as m,
        pytest.raises(ValueError, match="STUDY_CAPACITY_STOP"),
        store.locked(root) as db,
    ):
        m.setattr(
            store.os,
            "statvfs",
            lambda p: SimpleNamespace(
                f_blocks=460 * 1024**3, f_bavail=10 * 1024**3 + 4096, f_frsize=1
            ),
        )
        _close(db, key, state)
    with store.reader(root) as db:
        assert list(store.journal_rows(db, key)) == original
        assert store.latest(db, key) == state


def test_capacity_trend_is_bounded_and_distinguishes_volume(tmp_path, monkeypatch):
    store = peer.store
    monkeypatch.setattr(store, "_SAMPLE_LIMIT", 4)
    t = [NS]
    monkeypatch.setattr(store, "time", SimpleNamespace(time_ns=lambda: t[0]))
    snapshot = dict(total_bytes=500 * 1024**3, free_bytes=100 * 1024**3, reserve_bytes=10 * 1024**3)
    with store.locked(tmp_path.resolve()) as db:
        assert store.forecast(db) is None
        store._sample(db, snapshot)
        store._sample(db, snapshot)
        assert store.forecast(db)["samples"] == 1
        assert store.forecast(db)["days_to_reserve"] is None
        for _ in range(8):
            t[0] += 120 * NS
            snapshot["free_bytes"] -= 1024**3
            store._sample(db, snapshot)
        f = store.forecast(db)
        assert f["samples"] == 4 and f["seconds"] == 360
        assert f["warn_day"] and f["days_to_reserve"] == pytest.approx(82 / 720)
        assert f["volume_bytes_per_day"] == 720 * 1024**3
        assert f["journal_bytes_per_day"] == 0
        assert db.execute("SELECT count(*) FROM capacity_v1").fetchone() == (4,)
        for _ in range(4):
            t[0] += 120 * NS
            store._sample(db, snapshot)
        assert store.forecast(db)["days_to_reserve"] is None


def test_ordered_parallel_originals_keep_full_proof_and_reject_damage(tmp_path, monkeypatch):
    sources = paper.sources
    root = tmp_path.resolve()
    session = "scheduled-123-s5"
    session_dir = root / session
    session_dir.mkdir()
    (session_dir / "paper-profile.json").write_bytes(b"{}")
    refs = []
    expected = sha256()
    for i in range(10):
        capture = f"{i + 1:032x}"
        folder = session_dir / "public" / capture
        folder.mkdir(parents=True)
        for name in ("receipts", *sources.ROUTES):
            data = json.dumps([i, name]).encode()
            (folder / (name + ".json")).write_bytes(data)
            if name != "receipts":
                expected.update(sha256(data).digest())
        refs.append(sources.reference(root, session, capture))
    assert sources._originals(root, session, refs).digest() == expected.digest()
    monkeypatch.setattr(sources, "_BATCH", 2)
    monkeypatch.setattr(sources, "_readers", lambda *_: 3)
    assert sources._originals(root, session, refs).digest() == expected.digest()
    assert sources._originals(root, session, refs[::-1]).digest() != expected.digest()
    path = session_dir / "public" / refs[7]["capture"] / "book.json"
    path.write_bytes(b"[]")
    assert sources._originals(root, session, refs).digest() != expected.digest()
    path.with_name("receipts.json").write_bytes(b"[]")
    with pytest.raises(ValueError, match="ORIGINAL_PIN"):
        sources._originals(root, session, refs)


def test_archive_readers_back_off_under_pressure(tmp_path, monkeypatch):
    sources = paper.sources
    monkeypatch.setattr(sources.os, "cpu_count", lambda: 8)
    snap = dict(status="OK", load_per_cpu=[0.1] * 3)
    monkeypatch.setattr(peer.store, "capacity", lambda _: snap)
    assert sources._readers(tmp_path, 63) == 1
    assert sources._readers(tmp_path, 4018) == 3
    for status in ("WARN", "STOP"):
        snap.update(status=status)
        assert sources._readers(tmp_path, 4018) == 1
    snap.update(status="OK", load_per_cpu=None)
    assert sources._readers(tmp_path, 4018) == 1
