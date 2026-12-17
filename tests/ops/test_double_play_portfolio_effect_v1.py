"""Step 38 independent controls, no production data needed."""

from decimal import Decimal as D
import pytest
from tests.ops.test_double_play_portfolio_v1 import fixture
from src.experiments.double_play_portfolio_effect_v1 import (
    digest,
    sealed,
    describe,
    overlaps,
    evaluate,
    feedback_report,
)


def setup_trials():
    trials = {}
    for i, label in enumerate(("trend", "range")):
        p, l = fixture()
        p.update(
            trial=label,
            session="s" + label,
            data="d" + label,
            phase=label,
            profile="v",
            hypothesis="idea",
            parameters=dict(p="2"),
            issued=3,
            phase_known=4,
            start=5 + i * 5,
            loss_limit="10",
        )
        l.update(
            session=p["session"],
            profile="v",
            complete=True,
            closed_at=p["start"] + 2,
            independent_receipt="ind" + label,
        )
        prev = {}
        for t, f in enumerate(l["frames"], p["start"]):
            f.update(time=t, depth={"book": "12"})
            for arm, branch in f["arms"].items():
                branch["receipt"] = label + branch["receipt"]
                for k, m in branch["members"].items():
                    v = D(m["cumulative_net"])
                    m.update(
                        known=t,
                        receipt=label + m["receipt"],
                        mark_gross=str(v - prev.get((arm, k), D(0)) + 1),
                        fees="1",
                        execution_cost="0",
                        funding_paid="0",
                        finalized=True,
                        flat_reconciled=t == l["closed_at"],
                    )
                    prev[arm, k] = v
                    if t == l["closed_at"]:
                        m["held"] = "0"
                        branch.update(reserved="0", free=branch["equity"])
        trials[label] = dict(plan=p, ledger=l)
    reg = {
        k: p[k]
        for k in (
            "allocation",
            "currency",
            "pool",
            "loss_limit",
            "stride",
            "count",
            "profile",
            "hypothesis",
            "parameters",
        )
    }
    reg.update(
        issued=2,
        phases=list(trials),
        single_receipts={
            k: dict(component=k, source="prior" + k, known=1, profile="v") for k in p["allocation"]
        },
        attempts=2,
        bounds={"p": ["1", "3"]},
        authority="NONE",
    )
    return reg, trials


def run(r, t):
    r["plans"] = {k: digest(x["plan"]) for k, x in t.items()}
    for k, x in t.items():
        x["ledger"]["plan"] = r["plans"][k]
    return evaluate(r, t, trusted_protocol=digest(r), trusted_trials=digest(t))["body"]


def test_controls():
    r, t = setup_trials()
    v = run(r, t)
    assert (
        v["status"] == "DIAGNOSTIC_ONLY"
        and not v["training_allowed"]
        and not v["productive_apply_authorized"]
    )
    for row in v["results"].values():
        assert row["paired"]["body"]["contributions"]["a"] == dict(
            net="5", additional_drawdown="0.09"
        )
        assert [row["arms"][k]["net"] for k in ("all", "a", "b")] == ["7", "2", "5"]
        assert row["arms"]["all"]["fees"] == "6" and row["arms"]["all"]["worst_step"] == "-9"
    pin = digest(t)
    t.pop("range")
    with pytest.raises(ValueError, match="PROTOCOL"):
        evaluate(r, t, trusted_protocol=digest(r), trusted_trials=pin)


@pytest.mark.parametrize(
    "reason,change",
    [
        ("SESSION", lambda l: l.update(complete=False)),
        ("GRID", lambda l: l["frames"].pop()),
        ("ALIGNMENT", lambda l: l["frames"][0].update(currency="USDT")),
        ("REUSE", lambda l: l.update(independent_receipt="indrange")),
        ("CONTROL", lambda l: l["frames"][1]["arms"]["a"].update(removed="b")),
        ("ALIGNMENT", lambda l: l["frames"][1]["arms"].pop("a")),
        ("MEMBER_NET", lambda l: l["frames"][1]["arms"]["all"]["members"]["a"].update(fees="0")),
        (
            "COST_OR_CUSTODY",
            lambda l: l["frames"][-1]["arms"]["b"]["members"]["a"].update(flat_reconciled=False),
        ),
        ("MEMBER", lambda l: l["frames"][0]["arms"]["all"]["members"]["a"].update(known=6)),
    ],
)
def test_bad_ledger(reason, change):
    r, t = setup_trials()
    change(t["trend"]["ledger"])
    with pytest.raises(ValueError, match=reason):
        run(r, t)


@pytest.mark.parametrize(
    "reason,change",
    [
        ("PRIOR", lambda r, p: r["single_receipts"]["a"].update(known=2)),
        ("VARIANT", lambda r, p: p.update(pool="other")),
        ("PHASES", lambda r, p: p.update(phase="range")),
        ("SESSION", lambda r, p: p.update(phase_known=6)),
        ("PROTOCOL", lambda r, p: r.update(attempts=3)),
        ("RANGE", lambda r, p: r.update(bounds={"p": ["3", "4"]})),
    ],
)
def test_bad_registration(reason, change):
    r, t = setup_trials()
    change(r, t["trend"]["plan"])
    with pytest.raises(ValueError, match=reason):
        run(r, t)


def test_constraints():
    r, t = setup_trials()
    r["bounds"]["p"][0] = "2"
    assert run(r, t)["status"] == "BLOCKED"
    r, t = setup_trials()
    t["trend"]["ledger"]["frames"][0]["depth"]["book"] = "10"
    v = run(r, t)
    assert v["status"] == "BLOCKED" and v["results"]["trend"]["arms"]["all"]["collisions"] == [
        [5, "book"]
    ]
    r, t = setup_trials()
    r["loss_limit"] = "6"
    for x in t.values():
        x["plan"]["loss_limit"] = "6"
    assert run(r, t)["status"] == "BLOCKED"


def test_overlaps():
    x, y = [
        dict(
            run="r",
            session=str(i),
            window=[1, 6],
            samples=[dict(known=i, mark_time=1, equity="90", market="unknown")],
        )
        for i in (2, 3)
    ]
    (pair,) = overlaps([x, y])
    assert (
        pair["equal_marks"] == 1 and pair["equal_read_times"] == 0 and pair["combined_net"] is None
    )
    assert describe(x["samples"], D(100))["drawdown"] == "0.1"
    with pytest.raises(ValueError, match="CLOCK"):
        describe(x["samples"] * 2, D(100))


def test_feedback():
    e = sealed(
        dict(
            portfolio=dict(combined=None, missing=["sync"]),
            registered_pairs=0,
            mechanisms=[dict(economic_status="BLOCKED", receipt="r")],
            sessions=[dict(terminal=3)],
        )
    )
    v = feedback_report(e, trusted=e["sha256"], known=4)
    assert len(v["readbacks"]) == 3 and not v["training_allowed"]
    with pytest.raises(ValueError, match="NOT_BLOCKED"):
        feedback_report(e, trusted=e["sha256"], known=3)
    e["body"]["registered_pairs"] = 1
    with pytest.raises(ValueError, match="SOURCE"):
        feedback_report(e, trusted=e["sha256"], known=4)
