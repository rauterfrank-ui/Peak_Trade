"""Step 21. Transport, purpose, timing and independent validation controls."""

from decimal import Decimal as D

import pytest

from src.experiments import double_play_feedback_v1 as study
from src.experiments.double_play_feedback_v1 import digest, sealed


def envelope():
    binding = dict(
        source="case",
        purpose="ORIGINAL",
        recipient="SELF_LEARNING",
        context="A",
        role="ARCHIVE_DIAGNOSTIC",
    )
    return dict(binding=binding, authority="NONE", trainable=False, known=10, reason="MEASURED")


def deliver(index, event, binding=None):
    return study.receive(
        index, event, trusted=digest(event), binding=binding or event["binding"], cutoff=10
    )


def test_same_event_is_idempotent_and_conflict_preserves_first():
    index = {}
    e = envelope()
    first, new = deliver(index, e)
    assert new and deliver(index, e) == (first, False)
    with pytest.raises(ValueError, match="CONFLICT"):
        deliver(index, dict(e, reason="OTHER"))
    assert list(index.values()) == [first]


@pytest.mark.parametrize(
    "change",
    [
        dict(role="HOLDOUT"),
        dict(role="TRAIN"),
        dict(purpose="MIXED"),
        dict(recipient="OPT"),
        dict(purpose="QUOTE"),
        dict(source=""),
        dict(context=""),
    ],
)
def test_bad_routing_even_when_signed(change):
    e = envelope()
    e["binding"].update(change)
    with pytest.raises(ValueError):
        deliver({}, e)


@pytest.mark.parametrize(
    "change",
    [
        dict(known=True),
        dict(known=11),
        dict(known=0),
        dict(reason=""),
        dict(trainable=True),
        dict(authority="LIVE"),
    ],
)
def test_deadline_and_authority(change):
    with pytest.raises(ValueError):
        deliver({}, dict(envelope(), **change))


def test_swapped_context_and_tampering():
    e = envelope()
    with pytest.raises(ValueError):
        deliver({}, e, dict(e["binding"], context="B"))
    with pytest.raises(ValueError):
        study.receive({}, e, trusted="other", binding=e["binding"], cutoff=10)


def test_changed_choice_and_counterfactual_are_distinct():
    old = dict(estimate="0.03", action="TURN")
    new = dict(estimate="-0.02", action="CLOSE")
    diff = study.compare(old, new, D("-0.11"))
    assert diff == dict(
        paired=True,
        choice_changed=True,
        estimate_changed=True,
        error_reduction="0.05",
        net_effect="0.11",
    )
    assert study.compare(old, new, None)["net_effect"] is None
    assert (
        study.compare(old, dict(estimate="0.05", action="TURN"), D("0.04"))["choice_changed"]
        is False
    )
    assert study.compare(old, dict(estimate=None, action=None), D(0))["choice_changed"] is None


def test_changing_id_or_decimal_scale_is_not_an_update():
    v = dict(estimate="0.05", action="TURN", freeze="a")
    assert (
        study.compare(v, dict(v, estimate="0.050", freeze="b"), D("0.01"))["estimate_changed"]
        is False
    )
    assert study.state([])["mean_fraction"] is None


def feature(prior=None, **change):
    e = dict(
        side="LONG",
        session="paper",
        instrument="instrument",
        currency="USD",
        decision="next",
        observed=10,
        features=dict(spread_bps="1"),
    )
    e.update(change)
    f = sealed(dict(horizon_seconds=60, entry=e))
    score = dict(brier="0.4", absolute_error="2", chosen_net="0")
    measured = dict(
        scores=dict(base=score, spread=dict(score, brier="0.3", absolute_error="1")),
        target=dict(decision=e["decision"], known_at=e["observed"] + 10),
    )
    return study.feature_return("a" * 64, e, "spread_bps", "spread", f, measured, prior)


def test_one_feature_returns_to_next_matching_reader():
    prior = feature()["finding"]
    assert prior["body"]["brier_reduction"] == "0.1"
    result = feature(prior, observed=21, decision="later")["request"]["body"]
    assert result["previous_plan"] == prior["body"]["plan"]
    assert result["read"] == prior["sha256"]
    assert result["prior_error_reduction"] == "0.1"


@pytest.mark.parametrize("field", ["side", "session", "currency", "instrument"])
def test_swapped_feature(field):
    with pytest.raises(ValueError, match="PREDECESSOR"):
        feature(feature()["finding"], observed=21, decision="later", **{field: "other"})


def test_future_or_rewritten_feature():
    prior = feature()["finding"]
    with pytest.raises(ValueError, match="PREDECESSOR"):
        feature(prior, observed=20, decision="later")
    prior["body"]["known"] = 1
    with pytest.raises(ValueError, match="PREDECESSOR"):
        feature(prior)


def test_refusal_changes_search_count_only():
    original = dict(experiment_id="measured", artifact_id="original")
    q = dict(
        experiment=original,
        decision="REJECTED_DUPLICATE_WITHOUT_RETEST",
        source=dict(failure_ids=["failure"], times=dict(search="stamp")),
    )
    refusal = sealed(
        dict(
            owner="META",
            previous=original,
            failures=["failure"],
            status=q["decision"],
            at="stamp",
            reason="duplicate",
        )
    )
    second = dict(experiment_id="another", artifact_id="alternative")
    result = study.assess_refusal(refusal, refusal["sha256"], q, second)["body"]
    assert result["market_count_change"] == 0 and result["rejection_count"] == 1
    assert result["forecast_update"] is None and not result["automatic_retest"]
    assert result["retained_artifact"] == "original" and result["alternative"] == "alternative"
    with pytest.raises(ValueError):
        study.assess_refusal(refusal, refusal["sha256"], q, original)


def validation(**changes):
    p = dict(
        role="INDEPENDENT_VALIDATION",
        issued=1,
        start=2,
        parent="prior",
        version="v1",
        loop="A",
        session="new",
        development_session="old",
        authority="NONE",
    )
    r = dict(
        plan=digest(p),
        loaded=p,
        training_used=False,
        measurement="result",
        gvef="verdict",
        uncertainty="limits",
        frozen=2,
        observed=3,
        known=4,
        status="INCONCLUSIVE",
        raw="private",
    )
    r.update(changes)
    return study.independent_return(p, r, trusted_plan=digest(p), trusted_receipt=digest(r))


@pytest.mark.parametrize("status", ["CONFIRMED", "REFUTED", "INCONCLUSIVE"])
def test_holdout_only_returns_bound_verdict(status):
    b = validation(status=status)["body"]
    assert b["status"] == status and b["parent"] == "prior" and "raw" not in b
    assert b["training_allowed"] is b["automatic_follow_up"] is False


@pytest.mark.parametrize(
    "change",
    [
        dict(loaded={}),
        dict(training_used=True),
        dict(plan="other"),
        dict(frozen=3),
        dict(observed=5),
        dict(known=1),
        dict(gvef=None),
        dict(measurement=None),
        dict(uncertainty=None),
        dict(status="ACK"),
    ],
)
def test_invalid_followup(change):
    with pytest.raises(ValueError, match="VALIDATION"):
        validation(**change)
