"""Controlled research returns. These fixtures never count as original observations."""

from copy import deepcopy
from itertools import combinations

import pytest

from src.learning import stunde_null_optimization_v1 as opt


def sample(i, role=1, value=1):
    stamp = f"2026-09-{i:02d}"
    shadow = role in (1, 4)
    scope = dict(
        slot=role,
        surface="SHADOW" if shadow else "PAPER_EXCHANGE",
        native="UP-USD_UM_XPERP-310919",
        instrument="UP",
        config="one",
        producer="p",
        horizon="O4" if shadow else "episode",
        currency=None if shadow else "USD",
        target="O4_CONFIRMED_DIRECTION_CORRECT" if shadow else "PAPER_CLOSED_EPISODE_NET_POSITIVE",
    )
    return dict(
        scope=scope,
        decision_at=stamp + "T11:00:00Z",
        known_at=stamp + "T13:00:00Z",
        case=f"r{i}-s{role}/case",
        decision=opt.dg(["decision", role, i]),
        source=opt.dg(["source", role, i]),
        context=dict(gate="eligible"),
        learning_digest=opt.dg(["learning", role, i]),
        value=value,
    )


def data(i=1, role=1, scores=(0, 1, 2), *, original=None, end=None):
    a = original or sample(i, role)
    native = dict(a, scope=dict(a["scope"], git_sha="r", strategy="ma"))
    base = opt.follow._utc(a["known_at"])

    def at(minutes):
        from datetime import timedelta

        return (base + timedelta(minutes=minutes)).isoformat()

    design = dict(
        slot=role,
        native=a["scope"]["native"],
        instrument=a["scope"]["instrument"],
        revision="r",
        config="c",
        family=[5, 20, 30],
        reference="ref",
        costs="fee",
        risk="risk",
        stress={"block_minutes": 5},
        criteria={"comparison": "precommitted"},
        split=[720, 360, 360],
        selection="train",
        funding_model="model",
        corpus_rule="rule",
        end_ns=opt.follow._utc(at(-1)).value,
    )
    ids = [opt.dg([a["case"], x]) for x in range(3)]
    trials = [
        dict(
            experiment_id=eid,
            holdout=dict(
                parameters=dict(fast_window=fast, slow_window=50),
                sharpe=score,
                start=at(-360),
                end=at(-1),
                observations=360,
                total_return=0.1,
                max_drawdown=-0.2,
            ),
            failures=[],
            original_failed_gates=[],
            unresolved=[],
            missing_metrics=[],
        )
        for eid, fast, score in zip(ids, design["family"], scores, strict=True)
    ]
    panel = dict(
        trials=trials,
        scope="SAME_INSTRUMENT_HISTORICAL_MA_ONLY",
        authority="NONE",
        economic_acceptance=False,
        holdout_pairs=[dict(left=x, right=y, status="COMPARABLE") for x, y in combinations(ids, 2)],
    )
    receipt = opt.dg(ids)
    verdict = dict(
        system_receipt=receipt,
        action="SEARCH_ONCE",
        mechanism="PASS",
        economics="BLOCKED",
        productive_apply_authorized=False,
    )
    job = dict(
        source=dict(slot=role),
        market_start=at(-1440),
        history=[],
        authority="NONE",
        research_config="c",
        code_sha="r",
    )
    review = dict(
        gvef=verdict,
        strategy="ma",
        scope="OFFLINE_SELECTION_ONLY",
        learning_digest=a["learning_digest"],
        authority="NONE",
        productive_apply_authorized=False,
    )
    end = end or at(1)
    result = opt.cycle.optimization_return(native, job, panel, review, end)
    chain = dict(
        optimization_return=result,
        research_panel=panel,
        optimization_review=review,
        evaluation=dict(receipt_id=receipt, mechanism_status="PASS", economic_status="BLOCKED"),
        authority="NONE",
        productive_apply_authorized=False,
        economic_acceptance_inferred=False,
        source=job["source"],
        learning_digest=a["learning_digest"],
        measurements=[dict(experiment_id=e) for e in ids],
    )
    return a, native, chain, job, design, end


def source(i, role=1, scores=(0, 1, 2)):
    ev = opt.receive(*data(i, role, scores))
    return str(i), dict(case=ev["case"], insight=ev), opt.follow._utc(ev["completed"]).value + 1


def forecast(sources, history):
    return opt.freeze(sources, history, max(x[2] for x in sources) + 1)


@pytest.mark.parametrize("role", [1, 2, 4, 5])
def test_direct_vs_matched_control(role):
    # Identical role labels. Only the last ranking is varied.
    a, b = source(1, role), source(2, role, (2, 1, 0))
    earlier = []
    for i, parents, label in [(2, [a], 0), (3, [a, b], 1)]:
        row = forecast(parents, earlier)[str(role)]
        target = sample(i, role, label)
        scored = opt.evaluate(row, target, parents[-1][2] + 2)
        assert scored["status"] == "NO_PRIOR_MATCH"
        earlier.append((str(i), {str(role): dict(sample=target, optimization=scored)}))
    assert forecast([a, b], earlier) == {}
    for key in ("stress", "criteria"):
        fresh = data(3, role)
        fresh[4][key] = {"changed": True}
        ev = opt.receive(*fresh)
        changed = (
            "3",
            dict(case=ev["case"], insight=ev),
            opt.follow._utc(ev["completed"]).value + 1,
        )
        reader = forecast([a, b, changed], earlier)[str(role)]
        assert reader["control"]["n"] == reader["conditioned"]["n"] == 0
    observation = sample(4, role, 0)
    copy = deepcopy(observation)
    for scores, p, improvement in [((0, 1, 2), 0, 0.25), ((2, 1, 0), 1, -0.75)]:
        latest = source(3, role, scores)
        inputs = [a, b, latest]
        reader = forecast(inputs, earlier)[str(role)]
        assert forecast(inputs[::-1], earlier)[str(role)] == reader
        result = opt.evaluate(reader, observation, latest[2] + 2)
        assert observation == copy and result["status"] == "CHANGED"
        assert result["control"]["probability"] == 0.5
        assert result["conditioned"]["probability"] == p
        assert result["improvement"] == improvement
        assert result["target"] == observation["scope"]["target"]
        assert result["source"] == opt.dg(latest[1])
        assert all(result[k] == v for k, v in opt.LIMITS.items())
        assert (
            opt.evaluate(reader, dict(observation, value=None), latest[2] + 2)["improvement"]
            is None
        )
        assert (
            opt.evaluate(reader, dict(observation, context={"gate": "other"}), latest[2] + 2)[
                "status"
            ]
            == "NO_PRIOR_MATCH"
        )


@pytest.mark.parametrize(
    "field", ["case", "decision", "source", "learning_digest", "scope", "time", "same_time"]
)
def test_cannot_score_wrong_case(field):
    s = source(1)
    reader = forecast([s], [])["1"]
    a = sample(2)
    if field == "scope":
        a["scope"]["currency"] = "other"
    elif field in ("time", "same_time"):
        a["decision_at"] = opt.follow._utc(s[1]["insight"]["completed"]).isoformat()
    else:
        a[field] = sample(1)[field]
    with pytest.raises(ValueError, match="NEXT_CASE"):
        opt.evaluate(reader, a, s[2] if field == "same_time" else s[2] + 2)


@pytest.mark.parametrize(
    "attack",
    [
        "native",
        "admission",
        "receipt",
        "value",
        "scope",
        "permission",
        "metric",
        "changed_parent",
        "config",
        "slot",
        "failed",
        "late",
    ],
)
def test_reject_substitution(attack):
    a, native, chain, job, d, end = deepcopy(data())
    if attack == "native":
        native["scope"]["target"] = "other"
    if attack == "admission":
        chain["learning_digest"] = "other"
    if attack == "receipt":
        chain["evaluation"]["receipt_id"] = "other"
    if attack == "value":
        chain["research_panel"]["trials"][0]["holdout"]["sharpe"] = 5
    if attack == "scope":
        d["native"] = "other"
    if attack == "permission":
        chain["optimization_review"]["productive_apply_authorized"] = True
    if attack == "metric":
        chain["optimization_return"]["metric"] = "NET_PNL"
    if attack == "changed_parent":
        chain["optimization_return"]["row"]["source"] = "other"
    if attack == "config":
        job["research_config"] = "other"
    if attack == "slot":
        d["slot"] = 3
    if attack == "failed":
        chain["optimization_review"]["gvef"]["mechanism"] = "FAIL"
    if attack == "late":
        end = a["decision_at"]
    with pytest.raises(ValueError):
        opt.receive(a, native, chain, job, d, end)


def test_ties_missing_duplicate_and_cut():
    a = source(1, scores=(1, 1, 1))
    assert all(v["order"] == "TIE" for v in a[1]["insight"]["feature"])
    b = source(2, scores=(1, 2, None))
    with pytest.raises(ValueError, match="DUPLICATE"):
        forecast([a, a], [])
    with pytest.raises(ValueError, match="SOURCE"):
        opt.freeze([a], [], a[2])
    f = forecast([a, b], [])["1"]
    assert f["superseded"] == [opt.dg(a[1])]
    result = opt.evaluate(f, sample(3), b[2] + 2)
    assert result["improvement"] is None and result["status"] == "INCOMPLETE_COMPARISON"
    assert forecast([a, b], [("3", {"1": dict(optimization=result, sample=sample(3))})]) == {}
