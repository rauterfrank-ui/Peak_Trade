"""Step 24 to 26, synthetic clocks, books and guard receipts only."""

from decimal import Decimal as D
import pytest

from src.experiments import double_play_paper_pair_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
from tests.ops import test_double_play_shadow_signal_v1 as shadow
from tests.ops import test_double_play_comparison_lock_v1 as prior

NS = 10**9
CONTRACT = ContractMetadataV1("TEST", D(1), D(1), D(1), "USD", D(".1"), D(".02"), D(10))
PROFILE = dict(capital="100")
COSTS = dict(taker=".001")


@pytest.fixture
def chain(monkeypatch):
    clock = [0]
    monkeypatch.setattr(shadow.study, "time_ns", lambda: clock[0] * NS)
    monkeypatch.setattr(study.lock, "time_ns", shadow.study.time_ns)
    original = prior.setup

    def setup(slot):
        p, r = original(slot)
        p["compatibility"].update(
            spec=digest(CONTRACT.to_dict()), profile=digest(PROFILE), costs=digest(COSTS)
        )
        r["pair"] = digest(p)
        return p, r

    monkeypatch.setattr(prior, "setup", setup)
    dev = shadow.settle(*shadow.example(clock))
    rec, p, x = shadow.example(clock, 4, dev)
    b = rec["body"]
    reference = dict(
        key=b["key"],
        known=b["observed_ns"],
        expires=b["observed_ns"],
        source="other",
        independent=True,
        danger=True,
    )
    return clock, shadow.settle(rec, p, x, reference)


def build(chain, slot=2, development=None, net="-1", *, block=0, start=200):
    clock, evidence = chain
    t = 400 + 200 * block if slot == 5 else start
    pair, r = prior.setup(slot)
    terms = dict(profile=dict(PROFILE), costs=dict(COSTS), end=t + 82, funding_due=t + 35)
    r.update(
        data=digest(slot + 2 * block),
        cutoff_ns=(t + 6) * NS,
        completed_ns=(t + 7) * NS,
        registered_ns=(t + 8) * NS,
        expires_ns=(t + 99) * NS,
    )
    r["plan"] = digest(
        dict(
            schema=study.VERSION,
            terms=terms,
            shadow=evidence["sha256"],
            prior=development and development["sha256"],
            pair=r["pair"],
            data=r["data"],
        )
    )
    clock[0] = t + 10
    o = prior.issue(pair, r)
    s = prior.selection(o)
    s.update(
        session=f"paper-{slot}",
        created_ns=(t + 11) * NS,
        selected_ns=(t + 12) * NS,
        start_ns=(t + 13) * NS,
    )
    clock[0] = t + 14
    _, receipt = prior.load(o, prior.bind(o, s), prior.artifacts())

    def event(kind, n, mark, target=None):
        at = t + n
        return dict(
            kind=kind,
            decision=kind,
            source=digest([t, n]),
            at=at,
            known=at - 1,
            expires=at,
            mark=str(mark),
            mark_time=at - 1,
            book_time=at - 1,
            book=dict(bids=[[str(mark - 1), "5"]], asks=[[str(mark + 1), "5"]]),
            target=target,
            funding=None,
            guards={
                role: dict(
                    source=digest(role),
                    decision=kind,
                    position="0" if kind == "OPEN" else "1",
                    target="0"
                    if role == "candidate" and kind == "EXIT" and D(net) <= 0
                    else target,
                    allowed=True,
                    known=at - 1,
                    expires=at,
                )
                for role in study.ROLES
            },
        )

    opening = event("OPEN", 16, 100, "1")
    turn = event("EXIT", 22, 110, "-1")
    packet = dict(
        session=s["session"],
        instrument="TEST",
        currency="USD",
        decision="EXIT",
        observed=t + 21,
        funding_deadline=t + 35,
    )
    turn["forecast"] = dict(
        packet=study.lock.owner.digest(packet),
        currency="USD",
        training_known_at=t + 4,
        frozen_at=t + 21,
        expected_net_quote=net,
        horizon_seconds=60,
        candidate=digest("candidate"),
    )
    hold = event("HOLD", 37, 108)
    for guard in hold["guards"].values():
        guard.update(position="-1", target="-1")
    hold["funding"] = dict(
        event=t + 35, known=t + 36, next=t + 125, realized_rate=".001", preceding_mark="110"
    )
    tape = dict(
        session=s["session"],
        data=r["data"],
        load=receipt["sha256"],
        model=evidence["body"]["model"],
        training_allowed=False,
        completed_ns=(t + 83) * NS,
        events=[opening, turn, hold, event("END", 82, 105)],
    )
    clock[0] = t + 84
    inputs = dict(order=o, selection=sealed(s), load=receipt, shadow=evidence, tape=sealed(tape))
    if development:
        inputs["prior"] = development
    return inputs, terms


def run(inputs, terms):
    inputs["tape"] = sealed(inputs["tape"]["body"])
    return study.compare(
        inputs, anchors={k: v["sha256"] for k, v in inputs.items()}, contract=CONTRACT, terms=terms
    )


def test_paired_cash_and_independent_reset(chain):
    first = run(*build(chain))
    result = first["body"]
    base, new = (result["arms"][k] for k in ("baseline", "candidate"))
    assert base["counts"]["OPEN"] == 1 and new["counts"]["OPEN"] == 0
    assert base["events"][1]["fill"]["quantity"] == "2"
    assert new["events"][1]["fill"]["quantity"] == "1"
    assert D(base["events"][2]["funding"]) == D(".11") and new["events"][2]["funding"] == "0"
    assert D(base["net"]) == D("11") - D(".425") + D(".11")
    assert D(new["net"]) == D("8") - D(".210")
    assert D(result["candidate_minus_baseline"]) == D("-2.895")
    second = run(*build(chain, 5, first, net=".01"))["body"]
    assert second["status"] == "PAIRED" and D(second["candidate_minus_baseline"]) == 0
    assert second["training_allowed"] is second["productive_apply_authorized"] is False
    assert second["arms"]["baseline"]["events"][0]["before"]["fills"] == 0


@pytest.mark.parametrize(
    "reason", ["gap", "missing", "stale", "depth", "blocked", "forecast", "end", "opening"]
)
def test_distinct_obligations(chain, reason):
    inputs, terms = build(chain)
    opening, turn, hold, end = inputs["tape"]["body"]["events"]
    if reason == "gap":
        hold["book"] = None
    if reason == "missing":
        hold["funding"] = None
    if reason == "stale":
        hold["expires"] -= 1
    if reason == "forecast":
        turn["forecast"] = None
    if reason == "depth":
        turn["book"]["bids"][0][1] = "1"
    if reason == "blocked":
        turn["guards"]["baseline"]["allowed"] = False
    if reason == "end":
        end["book"] = None
    if reason == "opening":
        opening["guards"]["candidate"]["allowed"] = False
    if reason in ("depth", "blocked"):
        hold["guards"]["baseline"].update(position="1", target="1")
    b = run(inputs, terms)["body"]
    base = b["arms"]["baseline"]
    if reason in ("depth", "blocked"):
        assert base["counts"]["NO_FILL" if reason == "depth" else "BLOCKED"] == 1
        assert D(base["events"][2]["funding"]) == D("-.11")
        assert b["arms"]["candidate"]["counts"]["OPEN"] == 0
    else:
        assert b["candidate_minus_baseline"] is None
        if reason != "opening":
            assert b["arms"]["candidate"]["counts"]["GAP"]


@pytest.mark.parametrize(
    "fault",
    [
        "future",
        "capital",
        "guard",
        "position",
        "duplicate",
        "funding",
        "book",
        "training",
        "model",
        "shadow",
        "pair",
        "safety",
        "session",
        "expiry",
    ],
)
def test_reject(chain, fault):
    inputs, terms = build(chain)
    tape = inputs["tape"]["body"]
    opening, turn, hold, end = tape["events"]
    if fault == "future":
        turn["book_time"] += 1
    if fault == "capital":
        terms["profile"]["capital"] = "1000"
    if fault == "guard":
        turn["guards"]["baseline"]["expires"] -= 1
    if fault == "position":
        turn["guards"]["candidate"]["position"] = "0"
    if fault == "duplicate":
        end["decision"] = "HOLD"
    if fault == "funding":
        hold["funding"]["event"] += 1
    if fault == "book":
        turn["book"]["asks"][0][0] = "100"
    if fault == "training":
        turn["forecast"]["training_known_at"] += 4
    if fault == "model":
        tape["model"] = digest("different")
    if fault == "session":
        tape["session"] = "x"
    if fault == "expiry":
        chain[0][0] = 300
    b = inputs["shadow"]["body"]
    if fault == "shadow":
        b["status"] = "ABORTED"
    if fault == "pair":
        b["identity"]["pair"] = digest("changed")
    if fault == "safety":
        b["step19"]["quality"] = "MISSED_DANGER"
    inputs["shadow"] = sealed(b)
    with pytest.raises(ValueError):
        run(inputs, terms)


def test_stopped_hold_never_assumes_continuation(chain):
    inputs, terms = build(chain)
    inputs["tape"]["body"]["events"][2]["guards"]["baseline"]["allowed"] = False
    result = run(inputs, terms)["body"]
    assert result["candidate_minus_baseline"] is None
    assert result["arms"]["baseline"]["counts"]["BLOCKED"] == 1


def test_independent_requires_completed_development(chain):
    with pytest.raises(ValueError, match="MISSING_DEVELOPMENT"):
        run(*build(chain, 5))
    inputs, terms = build(chain)
    inputs["tape"]["body"]["events"][-1]["book"] = None
    first = run(inputs, terms)
    with pytest.raises(ValueError, match="DEVELOPMENT"):
        run(*build(chain, 5, first))


def test_unilateral_terminal_depth_failure(chain):
    inputs, terms = build(chain)
    events = inputs["tape"]["body"]["events"]
    events[1]["target"] = "-2"
    events[1]["guards"]["baseline"]["target"] = "-2"
    events[2]["guards"]["baseline"].update(position="-2", target="-2")
    events[-1]["book"]["asks"][0][1] = "1"
    result = run(inputs, terms)["body"]
    assert result["candidate_minus_baseline"] is None
    assert result["arms"]["baseline"]["counts"] == dict(NO_FILL=1, OPEN=1, BLOCKED=0, GAP=0)
    assert result["arms"]["candidate"]["net"] is not None


def test_zero_is_close_and_terminal_cost_never_booked(chain):
    result = run(*build(chain, net="0"))["body"]
    assert result["first_choice_difference"] == "EXIT"
    assert result["arms"]["candidate"]["events"][1]["action"] == "CLOSE"
    base = result["arms"]["baseline"]
    assert D(base["events"][-1]["after"]["fees"]) == D(".319")
    assert D(base["terminal"]["fill"]["fee"]) == D(".106")
    assert base["events"][-1]["after"]["position"] == "-1"


@pytest.mark.parametrize("slot", [1, 3, 4, True])
def test_slot_exclusion(chain, slot):
    inputs, terms = build(chain)
    o = inputs["order"]["body"]
    o["registration"]["slot"] = slot
    inputs["order"] = sealed(o)
    with pytest.raises(ValueError, match="SLOT"):
        run(inputs, terms)


def test_paused_candidate_never_consumes_later_signal(chain):
    inputs, terms = build(chain)
    events = inputs["tape"]["body"]["events"]
    hold = events[2]
    hold.update(kind="EXIT", target="1", forecast=None)
    hold["guards"]["baseline"]["target"] = "1"
    result = run(inputs, terms)["body"]
    assert result["common_exits"] == 1 and result["status"] == "PAIRED"
    assert result["arms"]["candidate"]["events"][2]["action"] == "PAUSED"
    assert result["arms"]["baseline"]["events"][2]["status"] == "FILLED"
