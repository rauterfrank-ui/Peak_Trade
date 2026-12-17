"""Process-local test pointer with real policy, accounting and GVEF readers."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import pytest

from src.experiments import double_play_test_reference_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_decision_cycle_v1 as previous
from tests.ops import test_double_play_paper_pair_v1 as paper
from tests.ops import test_double_play_comparison_lock_v1 as prior

NS = 10**9
OWNER = digest("isolated-test-owner")


@pytest.fixture(scope="module")
def proof():
    return previous.proof.__wrapped__()


@pytest.fixture
def chain(monkeypatch, proof):
    return previous.chain.__wrapped__(monkeypatch, proof)


def evidence(chain, proof, *, end=115, status="CONFIRMED"):
    first_args = paper.build(chain)
    first = paper.run(*first_args)
    a = previous.observe(dict(order=first_args[0]["order"], result=first), proof)
    args = paper.build(chain, 5, first)
    args[0]["tape"]["body"]["events"][-1].update(
        mark=str(end), book=dict(bids=[[str(end - 1), "5"]], asks=[[str(end + 1), "5"]])
    )
    second = paper.run(*args)
    order = args[0]["order"]
    b = previous.observe(dict(order=order, result=second), proof)
    plan, receipt = previous.independent(a, b)
    receipt["status"] = status
    pair = sealed(order["body"]["pair"])
    validation = previous.verdict(a, b, plan, receipt)
    checks = {
        k: sealed(
            dict(
                domain=k,
                pair=pair["sha256"],
                measurement=second["sha256"],
                validation=validation["sha256"],
                evidence=digest(k),
                known_ns=485 * NS,
                status="PASS",
                reason="synthetic review",
            )
        )
        for k in study.DOMAINS
    }
    return a, b, plan, receipt, pair, checks


def propose(a, b, p, r, pair, checks):
    anchors = dict(
        **previous.anchors(development=a, independent=b, pair=pair),
        plan=digest(p),
        receipt=digest(r),
        checks=previous.anchors(**checks),
    )
    return study.propose(a, b, p, r, pair, checks, anchors=anchors, now=490 * NS)


def inputs(chain, t, role):
    clock = chain[0]
    pair, r = prior.setup(2)
    r.update(
        data=digest(["future", t]),
        cutoff_ns=(t + 6) * NS,
        completed_ns=(t + 7) * NS,
        registered_ns=(t + 8) * NS,
        expires_ns=(t + 40) * NS,
    )
    clock[0] = t + 10
    o = prior.issue(pair, r)
    s = prior.selection(o)
    s.update(
        session=f"test-{t}",
        created_ns=(t + 11) * NS,
        selected_ns=(t + 12) * NS,
        start_ns=(t + 13) * NS,
    )
    clock[0] = t + 14
    _, load = prior.load(o, prior.bind(o, s), prior.artifacts())
    packet = dict(
        session=s["session"],
        instrument="TEST",
        currency="USD",
        decision="x",
        observed=t + 20,
        funding_deadline=t + 50,
    )
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=t + 22)
    f = dict(
        packet=study.lock.owner.digest(packet),
        currency="USD",
        training_known_at=t + 5,
        frozen_at=t + 21,
        expected_net_quote="-0.4",
        horizon_seconds=60,
        candidate=digest("candidate"),
    )
    guard = dict(
        key=digest([o["sha256"], s["session"], "x"]),
        known=(t + 19) * NS,
        expires=(t + 22) * NS,
        source="guard",
        active=True,
        answer="ALLOW",
    )
    clock[0] = t + 21
    return dict(
        order=o,
        selection=sealed(s),
        load=load,
        case=case,
        forecast=f if role == "candidate" else None,
        guard=guard,
    )


def consume(box, data, t):
    return box.first_decision(
        sealed(data), trusted=digest(data), expected=box.snapshot()["sha256"], now=(t + 21) * NS
    )


def ready(chain, proof):
    args = evidence(chain, proof)
    p = propose(*args)
    pair = args[4]
    box = study.Rehearsal(pair, trusted_pair=pair["sha256"], owner_id=OWNER, now=491 * NS)
    initial = consume(box, inputs(chain, 500, "baseline"), 500)
    permit = dict(
        scope=study.SCOPE,
        owner=OWNER,
        proposal=p["sha256"],
        from_head=initial["sha256"],
        target=digest(pair["body"]["arms"]["candidate"]),
        fallback=study.FALLBACK,
        issued_ns=522 * NS,
        expires_ns=590 * NS,
    )
    return box, p, permit


def switch(box, p, permit):
    return box.switch(
        p,
        sealed(permit),
        trusted_proposal=p["sha256"],
        trusted_permit=digest(permit),
        expected=permit["from_head"],
        now=523 * NS,
    )


def test_switch_rollback_and_following_decision(chain, proof):
    box, p, permit = ready(chain, proof)
    original = box.snapshot()
    assert original["body"]["first"]["action"] == "TURN"
    changed = switch(box, p, permit)
    assert changed == box.snapshot() and changed["body"]["prior"] == original["sha256"]
    read = consume(box, inputs(chain, 530, "candidate"), 530)
    assert read["body"]["first"]["action"] == "CLOSE" and read["body"]["first"]["value"] == "-0.4"
    report = dict(
        head=read["sha256"], reason="PROTECTION", evidence=digest("stop"), known_ns=552 * NS
    )
    restored = box.rollback(
        sealed(report), trusted=digest(report), expected=read["sha256"], now=553 * NS
    )
    assert restored["body"]["restored"] == original["sha256"] and restored["body"]["blocked"]
    again = consume(box, inputs(chain, 560, "baseline"), 560)
    assert again["body"]["first"]["action"] == "TURN"
    assert again["body"]["first"]["arm"] == original["body"]["first"]["arm"]
    assert [v["body"]["event"] for v in box.history()] == [
        "INITIAL",
        "FIRST_READ",
        "SWITCH",
        "FIRST_READ",
        "ROLLBACK",
        "FIRST_READ",
    ]
    assert all(not v["body"]["champion_swapped"] for v in box.history())


@pytest.mark.parametrize(
    "end,status,expected",
    [
        (105, "CONFIRMED", "KEEP"),
        (115, "REFUTED", "KEEP"),
        (115, "INCONCLUSIVE", "WAIT"),
        (115, "CONFIRMED", "PROPOSE"),
    ],
)
def test_review(chain, proof, end, status, expected):
    result = propose(*evidence(chain, proof, end=end, status=status))
    assert result["body"]["action"] == expected
    assert result["body"]["authority"] == "NONE"


@pytest.mark.parametrize("name", study.DOMAINS)
def test_missing_or_failed_review(chain, proof, name):
    args = evidence(chain, proof)
    checks = args[-1]
    packet = checks.pop(name)
    assert propose(*args)["body"]["action"] == "WAIT"
    checks[name] = sealed(dict(packet["body"], status="FAIL"))
    assert propose(*args)["body"]["action"] == ("BLOCK" if name == "risk" else "KEEP")


@pytest.mark.parametrize("key", ["domain", "measurement", "pair", "validation", "known_ns"])
def test_mixed_evidence(chain, proof, key):
    args = evidence(chain, proof)
    checks = args[-1]
    checks["costs"] = sealed(
        dict(checks["costs"]["body"], **{key: 500 * NS if key == "known_ns" else digest("other")})
    )
    with pytest.raises(ValueError):
        propose(*args)


@pytest.mark.parametrize(
    "key,value",
    [
        ("owner", "other"),
        ("target", "wrong"),
        ("fallback", "none"),
        ("expires_ns", 523 * NS),
        ("issued_ns", 521 * NS),
        ("scope", "LIVE"),
        ("risk", "override"),
        ("proposal", "wrong"),
    ],
)
def test_bad_permission(chain, proof, key, value):
    box, p, permit = ready(chain, proof)
    initial = box.snapshot()
    with pytest.raises(ValueError):
        switch(box, p, dict(permit, **{key: value}))
    assert box.snapshot() == initial


@pytest.mark.parametrize("fault", ["artifact", "guard", "missing", "clock", "training", "session"])
def test_bad_read_restores_before_return(chain, proof, fault):
    box, p, permit = ready(chain, proof)
    switch(box, p, permit)
    data = inputs(chain, 530, "candidate")
    if fault == "artifact":
        body = deepcopy(data["load"]["body"])
        body["loaded"]["candidate"] = digest("unreviewed")
        data["load"] = sealed(body)
    if fault == "guard":
        data["guard"]["answer"] = "STOP"
    if fault == "missing":
        data["forecast"] = None
    if fault == "clock":
        data["case"]["fill_cutoff"] = 551
    if fault == "training":
        data["forecast"]["training_known_at"] = 540
    if fault == "session":
        data["case"]["packet"]["session"] = "wrong"
    with pytest.raises(ValueError):
        consume(box, data, 530)
    assert box.snapshot()["body"]["event"] == "ROLLBACK"
    assert consume(box, inputs(chain, 560, "baseline"), 560)["body"]["first"]["action"] == "TURN"


def test_expiry(chain, proof):
    box, p, permit = ready(chain, proof)
    switch(box, p, permit)
    result = consume(box, inputs(chain, 570, "candidate"), 570)
    assert result["body"]["reason"] == "EXPIRED" and result["body"]["first"] is None


def test_parallel_stale_version_blocks_both_readers(chain, proof):
    box, p, permit = ready(chain, proof)

    def attempt(_):
        try:
            switch(box, p, permit)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    assert box.locked
    with pytest.raises(ValueError, match="LOCKED"):
        consume(box, inputs(chain, 530, "candidate"), 530)


def test_unconfirmed_cannot_be_authorized(chain, proof):
    box, _, permit = ready(chain, proof)
    proposal = propose(*evidence(chain, proof, status="INCONCLUSIVE"))
    with pytest.raises(ValueError, match="PROPOSAL"):
        switch(box, proposal, dict(permit, proposal=proposal["sha256"]))
    assert box.snapshot()["sha256"] == permit["from_head"]


def test_tampered_fallback_cannot_be_read(chain, proof):
    box, p, permit = ready(chain, proof)
    switch(box, p, permit)
    rows = list(box._records)
    rows[1] = (rows[1][0], rows[0][1])
    box._records = tuple(rows)
    with pytest.raises(ValueError):
        consume(box, inputs(chain, 530, "candidate"), 530)
    assert box.locked


def test_conflicting_account_effect(chain, proof):
    a, b, p, r, pair, checks = evidence(chain, proof)
    b["body"]["observations"]["step18"]["observed"] = "999"
    with pytest.raises(ValueError, match="EFFECT"):
        propose(a, sealed(b["body"]), p, r, pair, checks)


def test_no_receipt_means_wait(chain, proof):
    a, b, p, _, pair, _ = evidence(chain, proof)
    assert propose(a, b, p, None, pair, {})["body"]["action"] == "WAIT"
