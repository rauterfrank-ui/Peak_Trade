"""Isolated portfolio counterfactuals on the I37 journal and I13 test protocol."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal as D, localcontext

import pytest

from src.experiments import double_play_effect_portfolio_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_effect_risk_v1 as prior
from tests.ops import test_double_play_independent_study_v1 as independent
from tests.ops import test_double_play_synchronized_portfolio_v1 as sync

steps = prior.steps
NS = prior.NS


@pytest.fixture(scope="module")
def bundle():
    # Align model identities before the I12 freeze. Do not edit any issued receipt.
    profile = sync.inputs()[0]["profile"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            independent,
            "COSTS",
            dict(
                taker=profile["taker"]["TEST"],
                fee_model=digest(profile["taker"]),
                slippage_model=profile["slippage_model"],
                funding_model=profile["funding_model"],
            ),
        )
        original = independent.reg.Trial.__init__

        def planned(self, *args, **kwargs):
            original(self, *args, **kwargs)
            self.r["contract"].update(independent.COSTS)

        patch.setattr(independent.reg.Trial, "__init__", planned)
        return prior.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle, request):
    with contextmanager(prior.trial.__wrapped__)(monkeypatch, bundle, request) as t:
        yield t


def inputs(t, *, base=None, worker=False):
    a = prior.inputs(t, worker=worker) if base is None else base
    last = steps(a)[-1]
    last["exit"]["book"]["bids"] = [["121", "2"], ["120", "3"]]
    last["events"][0]["market"]["book"]["asks"] = [["116", "1"], ["117", "3"]]
    portfolio = t.bundles[0]["portfolio"]
    profile = portfolio["body"]["inputs"]["spec"]["profile"]
    p = sealed(
        dict(
            first=a["trusted_first"],
            portfolio=portfolio["sha256"],
            session="test-530",
            instrument="TEST",
            currency="USD",
            pool=profile["pool"],
            priority=["a", "b"],
            rule="FIRST_PAIR",
            issued=621,
            peer_target="-1",
            authority="NONE",
            limits={
                k: dict(
                    distance="15",
                    allowance=dict(closing_fee=".2", closing_slippage=".3", funding=".5"),
                )
                for k in ("a", "b")
            },
        )
    )
    return dict(prior.pin(a), portfolio=portfolio, plan=p, trusted_plan=p["sha256"])


def bind(a):
    p = sealed(a["plan"]["body"])
    return dict(prior.pin(a), plan=p, trusted_plan=p["sha256"])


def attest(a):
    # Synthetic test statement only. Production callers cannot self-attest.
    a = bind(a)
    report = study.evaluate(**a)["body"]
    assert report["status"] == "WAIT_SHARED_STATEMENT"
    s = sealed(
        dict(
            source=digest("custody"),
            known_ns=950 * NS,
            reconciled=True,
            projection=report["projection"],
        )
    )
    return dict(a, statement=s, trusted_statement=s["sha256"])


def test_shared_levels_and_cash_are_reconciled(trial):
    a = attest(inputs(trial))
    journal, original = deepcopy(trial.body), deepcopy(a)
    report = study.evaluate(**a)
    b = study.verify(report, trusted=report["sha256"], **a)
    assert a == original and trial.body == journal
    assert b["status"] == "DIAGNOSTIC_ONLY" and b["decision"] == "d4"
    assert b["authority"] == b["order_effect"] == "NONE"
    assert b["independent_improvement"] is None
    assert not any(
        b[k]
        for k in (
            "allocation_applied",
            "reservation_released",
            "search_allowed",
            "training_allowed",
            "productive_apply_authorized",
            "trainable",
        )
    )
    assert b["position_limit"] == 1 and b["exceeds_position_limit"] == dict(TURN=True, CLOSE=False)
    p = b["projection"]
    assert p["with_branch"] == "TURN" and p["without_branch"] == "CLOSE"
    assert p["before"]["account"]["equity"] == "57.957"
    assert p["before"]["booked_margin"] == "12.8" and p["before"]["account"]["margin"] == "12.2"
    assert p["before"]["idle_peer"] == "100"
    turn, close = (p["paths"][k]["points"] for k in ("TURN", "CLOSE"))
    for i, at in enumerate((872, 932)):
        assert turn[i]["market"] == close[i]["market"] and turn[i]["at"] == close[i]["at"] == at
        assert turn[i]["depth"] == close[i]["depth"]
        for path in (turn, close):
            for arm in path[i]["arms"].values():
                assert D(arm["equity"]) == D(arm["free"]) + D(arm["reserved"])
                if i == 1:
                    assert D(arm["reserved"]) == D(arm["loss"]) == 0

    def price(path, i, arm):
        return D(path[i]["arms"][arm]["components"]["b"]["execution"]["fill"]["fill_price"])

    assert price(turn, 0, "all") == 120 and price(turn, 1, "all") == 117
    assert price(close, 0, "all") == 121 and price(close, 1, "all") == 116
    assert price(turn, 0, "a") == price(close, 0, "a") == 121
    assert price(turn, 1, "a") == price(close, 1, "a") == 116
    assert D(turn[0]["arms"]["all"]["reserved"]) == D("26.4")
    assert D(close[0]["arms"]["all"]["reserved"]) == D("13.2")
    joint = b["results"]["TURN"]["arms"]["all"]
    assert [D(joint[k]) for k in ("gross", "fees", "execution_cost", "net")] == [
        14,
        D(".595"),
        7,
        D("6.405"),
    ]
    assert b["results"]["CLOSE"]["arms"]["all"]["net"] == "3.642"
    d = b["difference"]
    assert D(d["primary"]) == D("4.763") and D(d["peer_alone"]) == 0
    assert D(d["interaction"]) == -2 and d["shared"] == d["research_effect"] == "2.763"
    assert {k: D(v) for k, v in d["entry_delta"].items()} == dict(
        equity=D("-2.120"), free=D("-15.320"), reserved=D("13.2"), risk_left=-16
    )


def test_no_self_attestation(trial):
    r = study.evaluate(**inputs(trial))["body"]
    assert r["status"] == "WAIT_SHARED_STATEMENT" and r["projection"] is not None
    assert r["statement"] is r["results"] is r["difference"] is None


@pytest.mark.parametrize(
    "distance,status,left", [("24", "DIAGNOSTIC_ONLY", 0), ("25", "BLOCKED", -2)]
)
def test_two_individually_admissible_losses_share_one_limit(trial, distance, status, left):
    a = inputs(trial)
    for rule in a["plan"]["body"]["limits"].values():
        rule["distance"] = distance
    b = study.evaluate(**attest(a))["body"]
    assert b["status"] == status
    arms = b["results"]["TURN"]["arms"]
    assert D(arms["all"]["minimum_loss_left"]) == left
    assert arms["a"]["feasible"] and arms["b"]["feasible"]
    assert b["difference"]["research_feasible"] is (left >= 0)
    assert (b["difference"]["research_effect"] is None) is (left < 0)


@pytest.mark.parametrize("peer", ["-1", "1"])
def test_sufficient_or_opposite_depth_preserves_local_difference(trial, peer):
    a = inputs(trial)
    a["plan"]["body"]["peer_target"] = peer
    if peer == "-1":
        e = steps(a)[-1]
        e["exit"]["book"]["bids"] = [["121", "3"]]
        e["events"][0]["market"]["book"]["asks"] = [["116", "2"]]
    b = study.evaluate(**attest(a))["body"]
    assert D(b["difference"]["interaction"]) == 0
    assert b["difference"]["primary"] == b["difference"]["shared"] == "4.763"


def test_same_action_is_not_two_allocations(trial):
    a = inputs(trial)
    steps(a)[1]["events"] = [prior.prior.previous.event(8, 772, 105)]
    steps(a)[2]["counter"] = "23"
    b = study.evaluate(**attest(a))["body"]
    assert list(b["results"]) == ["TURN"]
    assert all(D(b["difference"][k]) == 0 for k in ("shared", "primary", "interaction"))


def test_mark_is_not_a_new_booking(trial):
    a = inputs(trial)
    e = steps(a)[-1]
    end = e["events"][0]
    end["market"]["sequence"] = 13
    end["market"]["source"] = digest("new end")
    e["events"] = [prior.prior.previous.event(12, 902, 119), end]
    b = study.evaluate(**attest(a))["body"]
    path = b["projection"]["paths"]["TURN"]["points"]
    assert [f["at"] for f in path] == [872, 902, 932]
    for key in ("a", "b"):
        middle = path[1]["arms"]["all"]["components"][key]
        assert middle["execution"] is None
        assert D(middle["booked_margin"]) == D("12.2") and D(middle["account"]["margin"]) == D(
            "11.9"
        )
        assert D(middle["held"]) == D("13.2")


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("entry", "I13_SHARED_DEPTH"),
        ("end", "I13_SHARED_DEPTH"),
        ("grid", "I38_GRID"),
        ("stop", "I38_STOP"),
        ("loss", "I13_MEMBER_BUDGET"),
    ],
)
def test_no_partial_shared_path(trial, mode, reason):
    a = inputs(trial)
    e = steps(a)[-1]
    if mode == "entry":
        e["exit"]["book"]["bids"] = [["121", "2"]]
    elif mode == "end":
        e["events"][0]["market"]["book"]["asks"] = [["116", "1"]]
    elif mode == "grid":
        last = e["events"][0]
        last["market"].update(sequence=13, source=digest("new"))
        e["events"] = [prior.prior.previous.event(12, 901, 119), last]
    elif mode == "stop":
        a["plan"]["body"]["peer_target"] = "1"
        a["plan"]["body"]["limits"]["b"]["distance"] = "7"
    else:
        a["plan"]["body"]["limits"]["a"]["distance"] = "56"
    with pytest.raises(ValueError, match=reason):
        study.evaluate(**bind(a))


@pytest.mark.parametrize(
    "mode,status",
    [
        ("inconsistent", "UNCONFIRMED_SWITCH"),
        ("veto", "NO_PAIR"),
        ("wait", "UNVALUED"),
        ("gap", "UNVALUED"),
        ("empty", "NO_PAIR"),
    ],
)
def test_no_credit_for_unreached_or_unverified_pair(trial, mode, status):
    a = inputs(trial)
    if mode == "inconsistent":
        steps(a)[0]["counter"] = "15"
    elif mode == "veto":
        steps(a)[-1]["guards"]["CLOSE"]["allowed"] = False
    elif mode == "wait":
        steps(a)[-1].update(events=[], completed_ns=931 * NS)
    elif mode == "gap":
        steps(a)[-1]["events"][0]["interruption"] = "GAP"
    else:
        steps(a).clear()
    b = study.evaluate(**bind(a))["body"]
    assert b["status"] == status
    assert b["projection"] is b["results"] is b["difference"] is None


def test_legacy_fixture_cannot_pool_different_cost_identities(monkeypatch, request):
    with contextmanager(prior.trial.__wrapped__)(
        monkeypatch, prior.bundle.__wrapped__(), request
    ) as t:
        a = inputs(t)
        assert (
            a["proof"]["costs"]["taker"]
            == a["portfolio"]["body"]["inputs"]["spec"]["profile"]["taker"]["TEST"]
        )
        with pytest.raises(ValueError, match="I38_COST_MODEL"):
            study.evaluate(**a)


@pytest.mark.parametrize(
    "key,value",
    [
        ("issued", 630),
        ("issued", 619),
        ("issued", True),
        ("priority", ["b", "a"]),
        ("pool", "a" * 64),
        ("currency", "USDT"),
        ("instrument", "OTHER"),
        ("session", "wrong"),
        ("first", "0" * 64),
        ("portfolio", "d" * 64),
        ("authority", "ALLOW"),
        ("rule", "BEST"),
        ("peer_target", "0"),
        ("peer_target", ".5"),
        ("peer_target", "NaN"),
        ("order", True),
    ],
)
def test_wrong_or_posthoc_plan_even_when_resealed(trial, key, value):
    a = inputs(trial)
    a["plan"]["body"][key] = value
    with pytest.raises(ValueError):
        study.evaluate(**bind(a))


@pytest.mark.parametrize("key", ["distance", "missing", "negative", "extra", "unknown"])
def test_limits_are_explicit_and_on_grid(trial, key):
    a = inputs(trial)
    rule = a["plan"]["body"]["limits"]["b"]
    if key == "distance":
        rule["distance"] = "10.5"
    elif key == "missing":
        del rule["allowance"]["funding"]
    elif key == "negative":
        rule["allowance"]["closing_fee"] = "-1"
    elif key == "extra":
        rule["price"] = "120"
    else:
        rule["allowance"]["funding"] = "NaN"
    with pytest.raises(ValueError):
        study.evaluate(**bind(a))


@pytest.mark.parametrize(
    "mode", ["receipt", "profile", "member", "order", "first", "market", "anchor"]
)
def test_no_substitution_of_approved_pool_or_parent(trial, mode):
    a = deepcopy(inputs(trial))
    p = a["portfolio"]["body"]
    if mode == "receipt":
        p["inputs"]["statements"]["rise"]["reconciled"] = False
    elif mode == "profile":
        p["inputs"]["spec"]["profile"]["loss_limit"] = "500"
    elif mode == "member":
        p["ledgers"]["rise"]["frames"][0]["arms"]["all"]["members"]["a"]["loss"] = "0"
    elif mode == "order":
        a["plan"]["body"]["peer_target"] = "-2"
    elif mode == "first":
        a["saved"]["body"]["source"]["proposal"] = "a" * 64
    elif mode == "market":
        steps(a)[-1]["exit"]["mark"] = "127"
    else:
        a["trusted_plan"] = "b" * 64
    a["portfolio"] = sealed(p)
    with pytest.raises(ValueError, match="SEAL"):
        study.evaluate(**a)


@pytest.mark.parametrize(
    "mode",
    [
        "misassigned",
        "free",
        "depth",
        "timestamp",
        "market",
        "fill",
        "plan",
        "reconciliation",
        "reuse",
        "after",
        "before",
        "extra",
        "pin",
    ],
)
def test_statement_must_match_each_arm_and_source(trial, mode):
    a = attest(inputs(trial))
    s = a["statement"]["body"]
    p = s["projection"]
    q = p["paths"]["TURN"]["points"][0]
    arm = q["arms"]["all"]
    if mode == "misassigned":
        arm["components"]["a"]["held"] = "13.1"
        arm["components"]["b"]["held"] = "13.3"
    elif mode == "free":
        arm["free"] = "999"
    elif mode == "depth":
        q["depth"]["TEST/SELL"] = "9"
    elif mode == "timestamp":
        q["at"] += 1
    elif mode == "market":
        q["market"] = digest("different")
    elif mode == "fill":
        arm["components"]["b"]["execution"]["levels"][0][0] = "121"
    elif mode == "plan":
        p["plan"] = digest("other")
    elif mode == "reconciliation":
        s["reconciled"] = 1
    elif mode == "reuse":
        s["source"] = steps(a)[-1]["exit"]["source"]
    elif mode == "after":
        s["known_ns"] = 1000 * NS + 1
    elif mode == "before":
        s["known_ns"] = 935 * NS - 1
    elif mode == "extra":
        s["release"] = True
    a.update(statement=sealed(s), trusted_statement=digest(s) if mode != "pin" else digest("other"))
    with pytest.raises(ValueError, match="STATEMENT|SEAL"):
        study.evaluate(**a)


def test_same_clock_boundaries_are_inclusive(trial):
    a = inputs(trial)
    a["plan"]["body"]["issued"] = 620
    a = attest(a)
    for at in (935 * NS, 1000 * NS):
        s = dict(a["statement"]["body"], known_ns=at)
        a.update(statement=sealed(s), trusted_statement=digest(s))
        assert study.evaluate(**a)["body"]["difference"]["shared"] == "2.763"


def test_resealed_change_cannot_be_read_back(trial):
    a = attest(inputs(trial))
    b = study.evaluate(**a)["body"]
    b["difference"]["research_effect"] = "999"
    with pytest.raises(ValueError, match="I38_READBACK"):
        study.verify(sealed(b), trusted=digest(b), **a)


def test_stream_waits_for_evidence_and_recovers_without_double_counting(trial):
    a = attest(inputs(trial))
    statement = (a.pop("statement"), a.pop("trusted_statement"))
    shared = {k: a.pop(k) for k in ("plan", "trusted_plan", "portfolio")}
    early = prior.old.waiting(a)
    del early["saved"]
    updates = [(early, None), (a, None), (a, statement), (a, statement)]
    journal = deepcopy(trial.body)
    with localcontext() as ctx:
        ctx.prec = 7
        out = list(study.follow(iter(updates), **shared))
    assert [s["report"]["body"]["status"] for s in out] == [
        "UNVALUED",
        "WAIT_SHARED_STATEMENT",
        "DIAGNOSTIC_ONLY",
        "DIAGNOSTIC_ONLY",
    ]
    assert out[0]["recovery"] == "MISSING" and out[-1] == out[-2]
    assert out[1]["report"]["body"]["projection"] == out[2]["report"]["body"]["projection"]
    assert out[2]["report"]["body"]["difference"]["shared"] == "2.763"
    assert out[2]["risk"]["sha256"] == out[2]["report"]["body"]["risk"]
    assert trial.body == journal
    altered = deepcopy(a)
    steps(altered)[0]["counter"] = "15"
    with pytest.raises(ValueError, match="I36_HISTORY"):
        list(study.follow([(a, statement), (prior.pin(altered), None)], **shared))


def test_previous_i25_reader_verifies_the_pinned_regime_before_capital(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from scripts.ops import verify_portfolio_learning_i25_v1 as archive

    pins = archive.history.PINS
    args = SimpleNamespace(regimes=tmp_path, trusted_regime=pins["19"], trusted_gaps=pins["18"])
    monkeypatch.setattr(archive.regime.review, "paths", lambda root: args)
    monkeypatch.setattr(archive.regime.paper, "report", lambda *a: {"source": {}})
    monkeypatch.setattr(archive.regime.paper, "prepare", lambda a: {"body": {"source": {}}})
    with pytest.raises(ValueError, match="REGIME_REPORT"):
        archive.capital_replay(tmp_path)
