"""Offline negative controls with real signed stores, fresh keys and a controlled clock."""

from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace
import pytest

from src.experiments import double_play_study_measurement_v1 as m
from src.experiments import double_play_study_provenance_v3 as origin
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_paper_v1 as paper
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops.test_double_play_study_provenance_v3 import authorities, mark
from tests.ops._study_measurement_inputs import MeasurementInputs
from scripts.ops.autonomy_control_v1 import messung


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    x = MeasurementInputs()
    receiver = tmp_path.resolve() / "receiver"
    receiver.mkdir()
    x.d, x.sign = authorities(receiver)
    x.profile = dict(repository_sha="b" * 40)
    x.p = dict(
        reviewer=digest(x.d.keys["reviewer"]),
        originals=dict(
            schema=origin.PAPER_VERSION,
            shadow_bytes=1000000,
            packet_bytes=65536,
            timing=dict(guard_ns=10000),
        ),
        request=dict(
            windows=[dict(start_ns=1, end_ns=20000)], instrument="TEST", regimes=["early"]
        ),
        rule=digest("rule"),
    )
    x.trials, x.source = x.load_trace()
    x.task = dict(
        block=0,
        slot=4,
        window=x.p["request"]["windows"][0],
        step="SHADOW_OUTCOME",
        start_ns=1,
        end_ns=20000,
    )
    x.ctx = dict(
        selection=sealed(dict(session="session")),
        commit=sealed(dict(record=sealed(dict(target_ns=10000)))),
    )
    x.first = dict(known_ns=13, published_ns=14)
    x.now = 100
    monkeypatch.setattr(m.registration, "time_ns", lambda: x.now)
    return x


@pytest.mark.parametrize("kind", ["FUTURES", "SWAP"])
@pytest.mark.parametrize(
    "change",
    ["ok", "wrong", "missing", "extra", "type", "id", "time", "last", "hash", "reuse", "notfinal"],
)
def test_typed_mark(kind, change):
    at = 1700000000000000000
    row = mark(at)
    row["query"]["instType"] = kind
    body = json.loads(row["response"])
    q = body["data"][0]
    q["instType"] = kind
    if change == "wrong":
        q["instType"] = "OPTION"
    if change == "missing":
        q.pop("instType")
    if change == "extra":
        row["query"]["extra"] = "yes"
    if change == "type":
        row["query"].pop("instType")
    if change == "id":
        q["instId"] = "ETH"
    if change == "time":
        at += 1
    if change == "last":
        q["last"] = q.pop("markPx")
    if change == "reuse":
        row["historical_reuse"] = True
    if change == "notfinal":
        row["final"] = False
    row["response"] = json.dumps(body)
    if change != "hash":
        row["body_sha256"] = sha256(row["response"].encode()).hexdigest()
    if change == "ok":
        assert origin.price(row, "TEST", at, instrument_type=kind) == "101"
    else:
        with pytest.raises((KeyError, ValueError)):
            origin.price(row, "TEST", at, instrument_type=kind)


def receive(x, sign=None):
    return m.receipt(x.d, x.p, x.task, x.ctx, x.first, x.now, sign)


@pytest.mark.parametrize("at", [8999, 9000, 9001, 10000, 10001])
def test_receipt_requires_strict_margin_and_independent_signature(scenario, at):
    x = scenario
    x.now = at
    if at == 8999:
        key = receive(x, x.sign("reviewer"))
        x.now = 15000
        assert receive(x) == key
        x.ctx["selection"] = sealed(dict(session="other"))
        with pytest.raises(FileNotFoundError):
            receive(x)
    else:
        with pytest.raises(ValueError, match="LATE"):
            receive(x, x.sign("reviewer"))


@pytest.mark.parametrize("at", [99, 9000, 10000, 10001])
def test_clock_moves_during_signature(scenario, at):
    x = scenario

    def sign(body):
        x.now = at
        return x.sign("reviewer")(body)

    with pytest.raises(ValueError, match="LATE"):
        receive(x, sign)
    assert not list((x.d.owner / "witnesses").iterdir())


@pytest.mark.parametrize("stage", ["before", "received", "durable"])
@pytest.mark.parametrize("late", [False, True])
def test_lost_receipt_confirmation(scenario, monkeypatch, stage, late):
    x = scenario
    original = peer.publish

    def interrupted(folder, key, packet):
        if stage == "before":
            raise InterruptedError
        original(folder, key, packet)
        if packet["body"]["value"]["stage"] == stage:
            raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(peer, "publish", interrupted)
        with pytest.raises(InterruptedError):
            receive(x, x.sign("reviewer"))
    if late:
        x.now = 11000
    if late and stage != "durable":
        with pytest.raises(ValueError, match="LATE"):
            receive(x, x.sign("reviewer"))
        with pytest.raises(FileNotFoundError):
            receive(x)
    else:
        assert receive(x, x.sign("reviewer")) == receive(x)
        assert len(list((x.d.owner / "witnesses").iterdir())) == 2


def test_late_fsync_does_not_create_proof(scenario, monkeypatch):
    x = scenario
    original = peer.publish

    def delayed(*args):
        original(*args)
        x.now = 10001

    monkeypatch.setattr(peer, "publish", delayed)
    with pytest.raises(ValueError, match="LATE"):
        receive(x, x.sign("reviewer"))
    with pytest.raises(FileNotFoundError):
        receive(x)


@pytest.mark.parametrize(
    "case",
    [
        "ok",
        "missing",
        "same_run",
        "same_trace",
        "reverse",
        "session",
        "cache",
        "load",
        "future",
        "size",
        "wrong_role",
    ],
)
def test_signed_load_evidence(scenario, case):
    x = scenario
    body = m.upstream(x.d, x.p, x.source)
    trial = body["runs"]["cold"]
    if case == "missing":
        (x.d.owner / "measurements" / (x.source + ".json")).unlink()
    if case == "same_run":
        body["runs"]["concurrent"]["id"] = trial["id"]
    if case == "same_trace":
        body["samples"]["concurrent"] = deepcopy(body["samples"]["cold"])
    if case == "reverse":
        finish = body["samples"]["cold"]["shadow_finish"]
        for k in finish:
            finish[k] -= 1500000000
        trial["trace"]["shadow_finish"]["points"] = finish
    if case == "session":
        trial["trace"]["capture"]["run"] = digest("other")
    if case == "cache":
        trial["prior_reads"] = 1
    if case == "load":
        body["runs"]["concurrent"]["parallel"]["end_ns"] = 1
    if case == "future":
        body["runs"]["concurrent"]["parallel"]["end_ns"] = 10**12
    if case == "size":
        trial["bytes"] = 1
    if case == "wrong_role":
        x.p["originals"]["measurement"]["source_key"] = x.d.keys["producer"]
    if digest(body) != x.source:
        peer.publish(x.d.owner / "measurements", digest(body), x.external(body))
    packet = dict(body, source=digest(body), known_ns=10**10)
    if case == "ok":
        m.load_evidence(x.d, x.p, packet)
    else:
        with pytest.raises((FileNotFoundError, ValueError)):
            m.load_evidence(x.d, x.p, packet)


@pytest.mark.parametrize(
    "case",
    ["ok", "absent", "wrong", "future", "earlier", "empty", "instrument", "conflict", "withdrawn"],
)
def test_phase_inputs_reopened(scenario, case):
    x = scenario
    head = digest("head")
    x.task["slot"] = None
    window = x.task["window"]
    src = dict(rule=x.p["rule"], regime="early", instrument="TEST", from_ns=1, through_ns=50)
    for k in ("phase", "stationarity_basis", "dependence_basis"):
        src[k] = dict(
            method=digest(k), result="PASS", observations=[dict(event_ns=25, known_ns=30, value=1)]
        )
    if case == "wrong":
        src["rule"] = digest("wrong")
    if case == "future":
        src["phase"]["observations"][0]["known_ns"] = 101
    if case == "empty":
        src["phase"]["observations"] = []
    if case == "instrument":
        src["instrument"] = "OTHER"
    if case != "absent":
        key = m.publish_input(x.d, x.p, x.task, "phase", head, src, x.external)
    if case == "conflict":
        with pytest.raises(ValueError, match="CONFLICT"):
            m.publish_input(x.d, x.p, x.task, "phase", head, dict(src, regime="other"), x.external)
        return
    if case in ("ok", "withdrawn"):
        phase = m.phase_value(x.d, x.p, head, window, "early", 100)
        m.verify_phase(x.d, x.p, head, phase)
        if case == "withdrawn":
            (x.d.owner / "measurements" / (key + ".json")).unlink()
            with pytest.raises(FileNotFoundError):
                m.verify_phase(x.d, x.p, head, phase)
        else:
            with pytest.raises(ValueError):
                m.verify_phase(x.d, x.p, head, dict(phase, phase=digest("other")))
    else:
        with pytest.raises((FileNotFoundError, ValueError)):
            m.phase_value(x.d, x.p, head, window, "early", 99 if case == "earlier" else 100)


def test_guarded_receipt_cannot_be_self_confirmed(scenario):
    from src.ops.filegate_recovery_authority_v1 import FilegateAuthorityError

    with pytest.raises(FilegateAuthorityError):
        receive(scenario, scenario.sign("assessor"))


def test_timeout_stage(scenario, monkeypatch):
    x = paper.PaperSession.__new__(paper.PaperSession)
    x.p = scenario.p
    x._started, x._cutoff, x._timings = 2, 5, []
    monkeypatch.setattr(paper, "monotonic", lambda: 4)
    x._checkpoint("MODEL")
    assert x._timings == [dict(stage="MODEL", elapsed_ns=2000000000, remaining_ns=1000000000)]


def test_inactive_assessor_never_signs(scenario):
    x = scenario
    c = SimpleNamespace(p=x.p, key=digest(x.p), directory=x.d, snapshot=lambda: None)
    assert messung.once(c, lambda _: pytest.fail("unexpected signature")) == "IDLE"


@pytest.mark.parametrize("kind", ["received", "durable"])
@pytest.mark.parametrize(
    "boundary",
    ["before_file", "after_file", "before_rename", "after_rename", "before_dir", "after_dir"],
)
def test_witness_process_exit(scenario, kind, boundary, monkeypatch):
    """Stop a real writer child. Reopen through the very same reviewer contract."""
    import subprocess
    from tests.ops import _study_delivery_workers_v3 as workers

    x = scenario
    original = peer.publish

    def crash(folder, key, packet):
        if packet["body"]["value"]["stage"] != kind:
            return original(folder, key, packet)
        child = subprocess.run(
            workers.command("interrupt_publication()"),
            cwd=workers.ROOT,
            input=m.encode([str(folder), key, packet, boundary]),
            timeout=45,
        )
        assert child.returncode == 39
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(peer, "publish", crash)
        with pytest.raises(InterruptedError):
            receive(x, x.sign("reviewer"))
    expected = receive(x, x.sign("reviewer"))
    x.now = 20000
    assert receive(x) == expected
    assert len(list((x.d.owner / "witnesses").glob("*.json"))) == 2


@pytest.mark.parametrize("field", ["source_key", "schema", "uncertainty_ns"])
def test_contract_missing_member(scenario, field):
    del scenario.p["originals"]["measurement"][field]
    with pytest.raises(ValueError, match="POLICY"):
        m.policy(scenario.p)


def test_absent_mark_is_no_evidence(scenario):
    x = scenario
    assert m.missing(x.d, x.p, x.task, x.ctx, 20000) == "START_MISSING"


def test_external_protection_from_future(scenario):
    x = scenario
    payload = dict(decision="D", reference=dict(known=x.now + 1, independent=True))
    m.publish_input(x.d, x.p, x.task, "protection", "session", payload, x.external)
    src = m.document(x.d, x.p, x.task, "protection", "session", x.now)
    with pytest.raises(ValueError, match="PROTECTION"):
        m.verify_origin(
            x.d,
            x.p,
            x.task,
            "session",
            "protection",
            dict(payload, upstream=digest(src), known_ns=x.now),
        )


@pytest.mark.parametrize(
    "change, expected",
    [
        ("absent", "WITNESS_OUTSTANDING"),
        ("timely", "START_MISSING"),
        ("boundary", "WITNESS_LATE"),
        ("late", "WITNESS_LATE"),
        ("before", "WITNESS_UNVERIFIED"),
        ("future", "WITNESS_UNVERIFIED"),
        ("clock", "WITNESS_UNVERIFIED"),
        ("head", "WITNESS_UNVERIFIED"),
        ("reviewer", "WITNESS_UNVERIFIED"),
        ("study", "WITNESS_UNVERIFIED"),
        ("chain", "WITNESS_UNVERIFIED"),
        ("corrupt", "WITNESS_UNVERIFIED"),
        ("no_pending", "START_MISSING"),
        ("legacy", "WITNESS_OUTSTANDING"),
    ],
)
def test_expiry_observes_witness_without_accepting_late_delivery(scenario, change, expected):
    x = scenario
    if change == "legacy":
        del x.p["originals"]["measurement"]
    x.p["calendar"] = [dict(shadow=x.task["window"])]
    plan = sealed(dict(request=x.p["request"]))
    key, head, chain = map(digest, ("study", "head", "chain"))
    state = dict(
        head=head,
        step="SHADOW_OUTCOME",
        block=0,
        context=x.ctx,
        at_ns=5,
        original_chain=chain,
        pending=5000,
    )
    if change == "no_pending":
        del state["pending"]
    if change not in ("absent", "no_pending"):
        token = dict(head=head, reviewer=x.p["reviewer"], study=key, chain=chain, at_ns=3999)
        if change in ("head", "reviewer", "study", "chain"):
            token[change] = digest("other")
        token["at_ns"] = dict(boundary=4000, late=4001, before=4, future=20001, clock=True).get(
            change, 3999
        )
        packet = x.d.wrap("witnesses", head, token, x.sign("reviewer"))
        if change == "corrupt":
            packet["body"]["value"]["at_ns"] = 3998
        peer.publish(x.d.owner / "witnesses", head, packet)
    context = deepcopy(x.ctx)
    result = messung.study._transition(
        None, key, x.p, plan, state, None, x.d, None, x.task["end_ns"], None
    )
    assert result == dict(failed="SHADOW_OUTCOME", reason="MISSED_SHADOW_OUTCOME")
    assert state["step"] == "STOP" and state["context"] == context
    assert "pending" not in state
    gap = state["interruption"].copy()
    if expected == "START_MISSING":
        assert gap.pop("diagnosis")["cause"] == "SOURCE_MISSING"
    assert gap == dict(block=0, step="SHADOW_OUTCOME", receipt=expected)


@pytest.mark.parametrize("cause", ["UNKNOWN", "SOURCE_LATE", "RECEIPT_MISSING", "SOURCE_MISSING"])
def test_delivery_gap_is_not_an_inferred_cause(scenario, monkeypatch, cause):
    x = scenario
    if cause != "SOURCE_MISSING":
        x.now = 10000 if cause == "SOURCE_LATE" else 100
        m.publish_input(x.d, x.p, x.task, "start", "session", {}, x.external)
    if cause == "RECEIPT_MISSING":
        monkeypatch.setattr(origin, "fetch", lambda *a: x.first)
    monkeypatch.setattr(m, "quote", lambda *a: {})
    proof = m.gap(x.d, x.p, x.task, x.ctx, 20000)
    assert proof["diagnosis"]["cause"] == cause
    assert proof["diagnosis"]["checked_ns"] == 20000
    assert "decision_blocker" not in proof


@pytest.mark.parametrize(
    "mode", ["future", "foreign", "denied", "revision", "moved", "expired", "rollback"]
)
def test_live_read_failure_never_licenses_a_signature(scenario, monkeypatch, mode):
    x = scenario
    x.task.update(step="SHADOW_BIND", due=False, start_ns=10000)
    ack = dict(step="SHADOW_BIND", task=x.task, head=digest("head"), context={})
    c = SimpleNamespace(
        directory=x.d, p=x.p, key=digest(x.p), cfg=dict(revision="a" * 40), snapshot=lambda: ack
    )
    key = m.address(x.p, x.task, "basis", None)
    body = dict(
        schema=m.VERSION, authority="NONE", data={}, address=key, known_ns=101, trust=x.d.identity
    )
    packet = x.sign("assessor")(body) if mode == "foreign" else x.external(body)
    peer.publish(x.d.owner / "measurements", key, packet)

    def rule(*args):
        if mode == "denied" and x.now > 100:
            raise ValueError("REVOKED")
        return dict(revision="b" * 40 if mode == "revision" and x.now > 100 else "a" * 40)

    monkeypatch.setattr(messung.study.review, "rule", rule)
    read = m.upstream

    def during(*args):
        result = read(*args)
        if mode == "moved":
            ack["head"] = digest("other")
        x.now = {"future": 100, "expired": 20000, "rollback": 99}.get(mode, 101)
        return result

    monkeypatch.setattr(m, "upstream", during)
    calls = []
    with pytest.raises(ValueError):
        messung.once(c, calls.append)
    assert not calls


@pytest.mark.parametrize("stage", ["before", "after"])
@pytest.mark.parametrize("kind", m.INPUTS)
def test_interrupted_source_publication_is_idempotent(scenario, monkeypatch, kind, stage):
    x = scenario
    session = None if kind == "basis" else "session"
    key = m.address(x.p, x.task, kind, session)
    path = x.d.owner / "measurements" / (key + ".json")
    original = peer.publish

    def interrupted(*args):
        if stage == "after":
            original(*args)
        raise OSError("simulated source failure")

    with monkeypatch.context() as cut:
        cut.setattr(peer, "publish", interrupted)
        with pytest.raises(OSError):
            m.publish_input(x.d, x.p, x.task, kind, session, {"event": 1}, x.external)
    assert path.exists() == (stage == "after")
    previous = path.read_bytes() if path.exists() else None
    x.now += 1
    assert m.publish_input(x.d, x.p, x.task, kind, session, {"event": 1}, x.external) == key
    if previous:
        assert path.read_bytes() == previous
    with pytest.raises(ValueError, match="CONFLICT"):
        m.publish_input(x.d, x.p, x.task, kind, session, {"event": 2}, x.external)
