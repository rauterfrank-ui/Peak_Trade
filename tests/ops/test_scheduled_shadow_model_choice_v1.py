"""Isolated forecast choice only. No strategy, order or deployment authority."""

from datetime import timedelta
import socket

import pytest

from src.experiments import scheduled_shadow_feedback_v1 as feedback
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from tests.learning import test_market_ols_next_forecast_v1 as data

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def _trial(root, first, monkeypatch):
    """Use one future measurement for each forecast choice in this synthetic test."""
    monkeypatch.setattr(socket.socket, "connect", data.forbidden)
    base = root / "market-research-v1"
    worker = root / "session" / "case" / "research"
    worker.mkdir(parents=True)
    ols = data.learner
    args = data.setup_training(base)
    before = ols.train_market_ols_model_v1(**args)
    jobs = args["evidence_jobs"] + [data.original_job(base / "mi", 8)]
    last = data.market_case(8)[1]["evaluated_at_utc"]
    stamp = data.utc(ols.instant_v1(last) + timedelta(seconds=10))
    after = ols.train_market_ols_model_v1(
        **dict(
            args,
            evidence_jobs=jobs,
            trained_as_of=stamp,
            available_at=stamp,
            parent_model_ref=before["model_ref"],
        )
    )
    assert before["coefficients"] != after["coefficients"]
    parent, child = before["model_ref"], after["model_ref"]
    question = feedback._question(
        "market", dict(parent=parent, child=child, study=after["exact_content_digest"])
    )
    plan = dict(
        frozen_at=stamp,
        question=question,
        rule="TEST_ONLY_SMALLER_ABSOLUTE_ERROR_ELSE_PARENT",
        selected=parent,
        authority="NONE",
    )
    source = worker / "plan.json"
    publish_v1(source, plan)
    monkeypatch.setattr(ols, "fit_ols_lstsq", data.forbidden)
    rows = []
    for i, realized in enumerate([first, 0.012, 0.012], start=9):
        decision = read_v1(source)
        selected = decision["selected"]
        assert selected in (parent, child)
        freeze, owner = data.market_case(i, realized=realized)
        context = freeze["context_package"]
        assert ols.instant_v1(context["as_of"]) > ols.instant_v1(decision["frozen_at"])

        def forecast(ref):
            return ols.forecast_from_market_ols_model_v1(
                model_store_root=base / "models",
                store_root=base / "evidence",
                model_ref=ref,
                context_package=context,
                market_request=owner["request"],
                forecast_created_at=context["as_of"],
                attempt_generation="test.choice",
            )

        # Dispatch the previously selected version first. Both are frozen before measurement.
        primary = forecast(selected)
        alternate = forecast(child if selected == parent else parent)
        pair = {p["provider"]["model_ref"]: p for p in (primary, alternate)}
        assert set(pair) == {parent, child} and primary["provider"]["model_ref"] == selected
        assert (
            pair[parent]["provider"]["feature_values"] == pair[child]["provider"]["feature_values"]
        )
        observation = data.supplier.materialize_independent_market_horizon_v1(**owner)
        errors = {}
        for ref, packet in pair.items():
            frozen = packet["frozen"]
            ack = data.calibrate_frozen_market_forecast_v1(
                store_root=base / "evidence", frozen=frozen, market_observation=observation
            )
            readback = data.read_independent_market_calibration_v1(
                store_root=base / "evidence", job_key=frozen["job_key"]
            )
            assert readback["calibration_ack"] == ack
            errors[ref] = ack["calibration_result"]["error"]
        candidate = pair[child]
        measurement = dict(
            **candidate["provider"]["computed_payload"],
            realized_log_return=observation["measurement"]["log_return"],
            error=errors[child],
        )
        effect = feedback._market_effect(
            worker,
            read_v1(worker / "plan.json"),
            dict(job_key=candidate["frozen"]["job_key"], measurement=measurement),
        )
        assert effect["status"] == "NUMERIC_EFFECT" and effect["baseline_fresh"]
        assert effect["baseline"] == pair[parent]["provider"]["computed_payload"]
        assert effect["absolute_error_reduction"] == abs(errors[parent]) - abs(errors[child])
        assert effect["decision_consumption_proven"] is False
        next_ref = child if effect["absolute_error_reduction"] > 0 else parent
        row = dict(
            frozen_at=owner["evaluated_at_utc"],
            previous=digest_v1(decision),
            selected=next_ref,
            consumed=selected,
            job=primary["frozen"]["job_key"],
            alternate_job=alternate["frozen"]["job_key"],
            effect=effect,
            authority="NONE",
        )
        source = worker / f"choice-{i}.json"
        publish_v1(source, row)
        assert read_v1(source) == row
        rows.append(row)
    return dict(plan=plan, rows=rows)


@pytest.mark.parametrize("first,better", [(-0.005, True), (0.012, False)])
def test_measured_choice_rejection_and_return_to_prior(tmp_path, monkeypatch, first, better):
    trial = _trial(tmp_path.resolve(), first, monkeypatch)
    q = trial["plan"]["question"]
    original, candidate = q["baseline"], q["candidate"]
    a, b, c = trial["rows"]
    assert a["consumed"] == original
    assert a["selected"] == b["consumed"] == (candidate if better else original)
    assert b["effect"]["absolute_error_reduction"] < 0
    assert b["selected"] == c["consumed"] == original
    assert c["effect"]["absolute_error_reduction"] < 0
