"""06b. Isolated scheduled cold-start and the separate registered study consumer."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pandas as pd
import pytest

from src.learning import stunde_null_ols_v1 as x
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_scheduled_shadow_original_v1 import _case
from tests.ops import test_scheduled_shadow_feedback_v1 as shadow

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def files(base):
    return {
        str(p.relative_to(base)): sha256(p.read_bytes()).hexdigest()
        for folder in ("development", "versions", "models", "online-v1")
        for p in (base / folder).rglob("*.json")
    }


def sequence(root, mp):
    base = root / "market-research-v1"
    priors = []
    for day, slot in [(i, 1) for i in range(1, 7)] + [(7, 4), (12, 4)]:
        before = files(base)
        with mp.context() as local:
            case = _case(root, local, day, slot)
            _, run, _, item, sample = case
            sent = x._utc(sample["decision_at"]) - timedelta(seconds=30)
            prior = x.forecast.forecast(base, run, slot, dict(item, dispatch_at=sent.timestamp()))
            priors.append(prior)
            result = x.fc._settle(*case)
            if day <= 5:
                assert result["initial_model"] is None and not (base / "versions").exists()
            elif day == 6:
                assert result["initial_model"]
            else:
                assert not result["online"]["training"] and before == files(base)
    return priors


def audit(base, prior):
    return x.inspect(base, prior, forecast_pin=prior["sha256"])


def test_registered_model_cutoffs_and_control(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    priors = sequence(root, monkeypatch)
    base = root / "market-research-v1"
    cold, used, late = priors[-3:]
    before = files(base)
    r = audit(base, used)["body"]
    assert r["status"] == "OLS_CONSUMED" and r["slot"] == 4
    assert [s["part"] for s in r["samples"]] == ["FIT"] * 4 + ["INTERNAL_VALIDATION"] * 2
    assert r["features"] == {"mark": 107}
    assert r["mean"] == r["weights"]["intercept"] + 107 * r["weights"]["mark"]
    assert r["sigma"] == r["validation"]["heldout_residual_population_std"]
    assert audit(base, cold)["body"]["status"] == "COLD_START"
    stale = audit(base, late)["body"]
    assert stale["status"] == "STALE_MODEL" and stale["model"] is None
    assert stale["selected"] == r["model"] and files(base) == before
    req = used["body"]["request"]
    model = x._model(base, r["model"])
    cut = x._utc(model["request"]["available_at"])
    for delta in (-1, 0, 1):
        instant = cut + pd.Timedelta(delta, "ns")
        actual = x._selected(base, req, instant)
        assert actual == x.fc._prior_model(base, req, instant)
        assert actual == (model if delta > 0 else None)
    # Same six original jobs. Publication one second later changes the identifier only.
    request = model["request"]
    repeat = x.ols.train_market_ols_model_v1(
        model_store_root=root / "alternate",
        evidence_jobs=[
            dict(store_root=base / "evidence", job_key=row["job_key"]) for row in request["samples"]
        ],
        features=request["features"],
        policy=request["policy"],
        trained_as_of=request["trained_as_of"],
        available_at=x._z(cut + timedelta(seconds=1)),
        parent_model_ref=None,
    )
    assert repeat["model_ref"] != model["model_ref"]
    assert repeat["coefficients"] == model["coefficients"]
    assert x.feedback._predict(repeat, r["features"]) == x.feedback._predict(model, r["features"])
    other = dict(req, market_identity=dict(req["market_identity"], dataset_generation="other"))
    assert x._selected(base, other, x._utc(r["created"])) is None
    with pytest.raises(ValueError, match="SEAL"):
        x.inspect(base, used, forecast_pin="0" * 64)
    with pytest.raises(ValueError, match="MARKET_ROLE_CONFLICT"):
        x.fc.cycle._bar_roles(base, [(req, "DEVELOPMENT")], register=False)
    assert files(base) == before
    # The control itself is not a training parent.
    job = used["body"]["job"]
    assert all(s["job_key"] != job for s in model["request"]["samples"])
    (
        base / "development" / (x.digest(model["request"]["samples"][0]["job_key"]) + ".json")
    ).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        audit(base, used)


def followup(root, mp):
    base = root / "market-research-v1"
    base.mkdir()
    data = shadow.recorded
    data.test_archive_feedback_reads_frozen_target_and_reuses_stored_weights(base)
    first, run = shadow._trial(root, mp, 7, 1)
    key = x.feedback.reviews._candidate(
        base, x.fc.read_v1(first / "core/observation.json")["binding"]
    )
    x.fc.cycle.bind_market_study(first, key, evaluated_at="2026-10-07T14:00:07Z")
    plan = shadow._scheduled(first, run, mp)["market_study"]
    assert plan["next_question"] and plan["follow_up"]["status"] == "NO_EARLIER_PLAN"
    before = files(base)
    opened = datetime(2026, 10, 8, 10, tzinfo=timezone.utc)
    clock = opened + timedelta(hours=1, seconds=3)
    start = opened + timedelta(hours=2)
    archive = data.write_archive(base / "fresh", opened=opened, received=clock, closes=(109,))
    result = x.fc.cycle.forecast_next_market(
        first,
        archive=archive,
        bar_open_utc=data.utc(opened),
        observed_at=data.utc(clock),
        context_policy=data.CONTEXT_POLICY,
        market_request=data.market_request(start),
        forecast_created_at=data.utc(clock),
        attempt_generation="subsequent",
    )
    assert result["provider"]["model_ref"] == plan["child"]
    received = start + timedelta(hours=2, seconds=3)
    observed = data.write_archive(base / "end", opened=start, received=received, closes=(100, 108))
    ack = data.complete_recorded_market_forecast_v1(
        store_root=base / "evidence",
        job_key=result["frozen"]["job_key"],
        archive=observed,
        evaluated_at_utc=data.utc(received),
    )
    second, later = shadow._trial(root, mp, 8, 4)
    review = shadow._scheduled(second, later, mp)["market_study"]
    assert not review["trained"] and not review["next_question"] and before == files(base)
    return dict(
        work=second,
        question_pin=plan["next_question"],
        effect_pin=review["receipt"],
        ack_pin=ack["exact_content_digest"],
        as_of="2026-10-08T14:00:10Z",
    )


def test_separate_study_answer(tmp_path, monkeypatch):
    args = followup(tmp_path.resolve(), monkeypatch)
    result = x.compare(**args)["body"]
    check = result["comparison"]
    assert check["status"] == "NUMERIC_EFFECT" and check["coefficients_changed"]
    assert check["baseline_fresh"] and check["mean_delta"] != 0
    assert len(result["sources"]) == 7
    assert check["candidate"]["std_return"] != check["baseline"]["std_return"]
    assert check["absolute_error_reduction"] == pytest.approx(
        abs(check["realized_log_return"] - check["baseline"]["mean_return"])
        - abs(check["realized_log_return"] - check["candidate"]["mean_return"])
    )
    assert not result["trained"] and not check["decision_consumption_proven"]
    for field in ("question_pin", "effect_pin", "ack_pin"):
        with pytest.raises(ValueError, match="OLS_"):
            x.compare(**dict(args, **{field: "0" * 64}))
    with pytest.raises(ValueError, match="OLS_EFFECT"):
        x.compare(**dict(args, as_of="2026-10-08T14:00:04Z"))


def test_offline_only(monkeypatch):
    monkeypatch.setattr(
        x.forecast.attribution.capture, "current_capture_binding_v0", lambda: object()
    )
    with pytest.raises(ValueError, match="OFFLINE"):
        x.inspect(None, None, forecast_pin=None)
    with pytest.raises(ValueError, match="OFFLINE"):
        x.compare(None, question_pin=None, effect_pin=None, ack_pin=None, as_of=None)
