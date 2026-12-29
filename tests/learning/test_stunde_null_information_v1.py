"""06c. Test-only governed facts and strictly later observations."""

from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import math

import pytest

from src.learning import stunde_null_information_v1 as x
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.learning import test_market_ols_next_forecast_v1 as data
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.market_context_phase_19_orthogonal_materialization_v1 import (
    Phase19OrthogonalMaterializationInputsV1,
    load_cross_market_anchor_binding_v1,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def anchor():
    return load_cross_market_anchor_binding_v1()["admissible_anchor_instrument_refs"][0]


def full(args, i, *, missing=None, scale=0.01):
    data._representation_inputs(args, i, include_proxy=missing != "proxy")
    for k, r in args["receipts_by_digest"].items():
        args["receipts_by_digest"][k] = replace(r, units=dict(r.units, price="USDT_PER_SUI"))
    request = args["request"]
    mark = request.price_mark_fact
    when = data.learner.instant_v1(mark.payload["timestamps"]["effective_at"])
    price = float(mark.payload["mark_px"])
    ref = anchor()

    def fact(j, px, *, other=False, index=False):
        if j == 0 and not other and not index:
            return mark
        payload = deepcopy(mark.payload)
        stamp = when - timedelta(minutes=j)
        payload["interval_start_ms"] = int(stamp.timestamp() * 1000)
        payload["mark_px"] = str(px)
        captured = data.utc(stamp + timedelta(seconds=61))
        payload["timestamps"] = dict(effective_at=data.utc(stamp), captured_at=captured)
        if other:
            payload["instrument"].update(
                canonical_instrument_id=ref, venue_native_id="ETH-USDT-SWAP"
            )
        if index:
            payload["fact_kind"] = "IndexPriceFactV1"
            payload["index_px"] = payload.pop("mark_px")
            del payload["interval_start_ms"]
        key = data.fact_digest(payload)
        args["receipts_by_digest"][key] = data.FactAdmissionReceiptV1(
            "test." + key,
            args["identity"].dataset_generation,
            data.bytes_v1(payload),
            captured,
            captured,
            dict(price="USDT_PER_ETH" if other else "USDT_PER_SUI"),
        )
        return replace(mark, fact_kind=payload["fact_kind"], fact_digest=key, payload=payload)

    series = [
        fact(j, price * math.exp((0.001 if j <= 2 else scale) * math.sin(j + i) * (1 + i % 5)))
        for j in range(60 if missing != "volatility" else 2, -1, -1)
    ]
    anchors = [fact(j, 200 * math.exp(0.002 * math.cos(2 * j + i)), other=True) for j in (2, 1, 0)]
    index = (
        None
        if missing == "index"
        else fact(0, price * math.exp(0.002 * math.cos(i * 0.7)), index=True)
    )
    phase = Phase19OrthogonalMaterializationInputsV1(
        derivatives_mark_fact=mark,
        derivatives_index_fact=index,
        cross_market_selected_marks=series[-3:],
        cross_market_anchor_marks_by_ref={ref: anchors},
        cross_market_lookback_bars=3,
    )
    args["request"] = replace(
        request, phase_19=phase, volatility_mark_facts=series if missing != "volatility" else None
    )
    args["policy"] = replace(
        args["policy"],
        max_age_seconds_by_role={
            **args["policy"].max_age_seconds_by_role,
            **{
                role: 120
                for role in (
                    "derivatives_mark",
                    "derivatives_index",
                    "cross_selected",
                    "anchor:" + ref,
                )
            },
        },
    )


def selected_case(**kwargs):
    # The only admitted anchor is ETH. Use another synthetic instrument for the target.
    from tests.learning.test_independent_market_forecast_measurement_v1 import case

    args, freeze, owner, extra = case(**kwargs)
    identity = args["identity"]
    canonical = identity.instrument_ref.replace("ETH", "SUI").replace("eth", "sui")
    args["identity"] = replace(
        identity, instrument_ref=canonical, native_instrument_ref="SUI-USDT-SWAP"
    )
    request = args["request"]
    payload = deepcopy(request.price_mark_fact.payload)
    payload["instrument"].update(canonical_instrument_id=canonical, venue_native_id="SUI-USDT-SWAP")
    args["request"] = replace(
        request,
        instrument_ref=canonical,
        price_mark_fact=replace(request.price_mark_fact, payload=payload),
    )
    owner["request"].update(market_identity=args["identity"].payload(), price_unit="USDT_PER_SUI")
    for item in owner["source_receipts"]:
        item["price_unit"] = "USDT_PER_SUI"
        item["original_bar_json"] = (
            item["original_bar_json"]
            .replace("ETH", "SUI")
            .replace("eth-usdt-swap", "sui-usdt-swap")
        )
    return args, freeze, owner, extra


def target(job):
    frozen = x.paired.read_frozen_market_forecast_v1(**job)
    return frozen["forecast_evidence"]["provenance"]["measured_return_target_v1"]["market_request"]


def population(base, mp, *, scale=0.01, missing=None, change=None):
    with mp.context() as local:
        local.setattr(data, "case", selected_case)

        def inputs(args, i):
            full(args, i, missing=missing if i == 13 else None, scale=scale)

        loc = [
            data.original_job(
                base / "evidence", i, context_inputs=inputs, realized=change if i == 13 else None
            )
            for i in range(14)
        ]
    x.forecast.fc.cycle._bar_roles(
        base,
        [(target(job), "DEVELOPMENT" if i < 12 else "VALIDATION") for i, job in enumerate(loc)],
        register=True,
    )
    return dict(
        fit_jobs=loc[:12],
        holdout_jobs=loc[12:],
        fit_cutoff_utc=data.market_case(11)[1]["evaluated_at_utc"],
        evaluated_at_utc=data.market_case(13)[1]["evaluated_at_utc"],
        validation_fraction=0.25,
    )


def replay(base, comparison):
    return x.compare(
        base, comparison, comparison_pin=comparison["exact_content_digest"], anchor=anchor()
    )


def test_complete_population(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    args = population(base, monkeypatch)
    cmp = x.paired.compare_paired_market_b1_to_b0_v1(**args)
    result = replay(base, cmp)["body"]
    scores = result["stages"]
    assert len(set(result["outcomes"])) == 14 and result["fit_count"] == 12
    assert {scores[k]["status"] for k in ("B0", "B1", "B2", "B3", "B4")} == {"MEASURED"}
    assert scores["B5"]["status"] == "B5_DEFERRED_NOT_ADMISSIBLE"
    for i in range(1, 5):
        old, new = scores[f"B{i - 1}"], scores[f"B{i}"]
        assert old["features"] == new["features"][:-1]
        assert len(new["errors"]) == len(old["errors"]) == 2
        assert new["fit"]["target_digest"] == old["fit"]["target_digest"]
        assert new["delta"] == old["rmse"] - new["rmse"]
    assert not result["decision_consumption_proven"] and not result["independent_quality_proven"]
    assert not result["productive_apply_authorized"]
    tampered = deepcopy(cmp)
    del tampered["exact_content_digest"]
    tampered["cases"][-1]["features"]["mark_price"] += 1
    with pytest.raises(ValueError, match="INFORMATION_FEATURES"):
        replay(base, x.paired.seal_v1(tampered))
    wrong = x.compare(base, cmp, comparison_pin=cmp["exact_content_digest"], anchor="unavailable")[
        "body"
    ]
    assert wrong["stages"]["B3"]["status"] == "MISSING_SCALAR"
    assert wrong["stages"]["B4"]["status"] == "PREDECESSOR_UNAVAILABLE"
    late = x.paired.compare_paired_market_b1_to_b0_v1(
        **dict(
            args,
            evaluated_at_utc=data.utc(
                data.learner.instant_v1(args["evaluated_at_utc"]) - timedelta(seconds=1)
            ),
        )
    )
    assert replay(base, late)["body"]["cases"][-1] == "LABEL_NOT_AVAILABLE_AT_CUTOFF"
    with pytest.raises(ValueError, match="COMPARISON"):
        x.compare(base, cmp, comparison_pin="f" * 64, anchor=anchor())
    with pytest.raises(ValueError, match="MARKET_ROLE_CONFLICT"):
        x.forecast.fc.cycle._bar_roles(
            base, [(target(args["holdout_jobs"][0]), "DEVELOPMENT")], register=False
        )


def record(i, slot, age, correct, prior):
    row = dict(
        case=f"scheduled-{i}-s{slot}",
        experiment=f"{i:064x}",
        learning_digest=f"{i + 1:064x}",
        source=f"source.{i}",
        scope=dict(config="same", currency="USDT"),
        label=dict(age_seconds=age, correct=correct),
    )
    batch = dict(
        slot=slot, session=row["case"], created=i * 100, completed=i * 100 + 10, rows=[row]
    )
    return dict(
        schema="scheduled_economics_study.v1",
        authority="NONE",
        role=x.economics.b.ROLES[slot],
        batch=batch,
        frozen_at=i * 100 + 20,
        action="HOLD",
        productive_apply_authorized=False,
        independent_quality_proven=False,
        **x.economics._result(batch, prior),
    )


def age(row, history):
    return x.age(
        row,
        history,
        study_pin=x.economics.digest_v1(row),
        history_pin=x.economics.digest_v1(history),
    )["body"]


def test_age_separate_from_context():
    first = record(1, 1, 1, 1, [])
    second = record(2, 1, 3, 0, [first])
    prior = [first, second]
    low = record(3, 4, 1, 1, prior)
    high = record(3, 4, 3, 1, prior)
    assert age(low, prior)["pooled_minus_age"] == 0.25
    assert age(high, prior)["pooled_minus_age"] == -0.75
    assert age(record(3, 4, 1, None, prior), prior)["score"]["status"] == "NO_DIRECTION_TARGET"
    assert age(record(3, 4, 1, 1, [first]), [first])["score"]["status"] == "NO_FROZEN_AGE_MODEL"
    with pytest.raises(ValueError, match="STUDY_CLOCK"):
        age(low, [first, dict(second, frozen_at=300)])
    with pytest.raises(ValueError, match="STUDY_RESULT"):
        age(dict(low, scores=high["scores"]), prior)
    with pytest.raises(ValueError, match="VALIDATION"):
        age(dict(low, models={}), prior)


@pytest.mark.parametrize(
    ("missing", "stage", "status"),
    [
        ("index", "B2", "MISSING_SCALAR"),
        ("volatility", "B4", "MISSING_FAMILY"),
        ("proxy", "B1", "B1_PROXY_MISSING"),
    ],
)
def test_one_missing_input_keeps_the_declared_population(
    tmp_path, monkeypatch, missing, stage, status
):
    base = tmp_path.resolve()
    args = population(base, monkeypatch, missing=missing)
    cmp = x.paired.compare_paired_market_b1_to_b0_v1(**args)
    result = replay(base, cmp)["body"]
    if missing == "proxy":
        assert result["status"] == "INSUFFICIENT_EVIDENCE" and result["cases"][-1] == status
        assert not result["stages"]
    else:
        blocked = result["stages"][stage]
        assert blocked["status"] == status and blocked["cases"] == [13]
        assert "delta" not in blocked and len(result["outcomes"]) == 14
        assert result["stages"]["B1"]["status"] == "MEASURED"
        if missing == "index":
            assert result["stages"]["B3"]["status"] == "PREDECESSOR_UNAVAILABLE"


def test_weak_design_stays_blocked(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    args = population(base, monkeypatch, scale=0.001)
    scores = replay(base, x.paired.compare_paired_market_b1_to_b0_v1(**args))["body"]["stages"]
    assert scores["B3"]["status"] == "MEASURED"
    assert scores["B4"]["status"] == "FIT_BLOCKED" and "delta" not in scores["B4"]
    assert "HIGH_CONDITION_NUMBER" in scores["B4"]["fit"]["reason_codes"]


def test_no_market_flow_or_future_label(tmp_path, monkeypatch):
    from tests.ops.test_scheduled_shadow_original_v1 import _case

    root = tmp_path.resolve()
    _, run, slot, item, sample = _case(root, monkeypatch, 1)
    sent = x._utc(sample["decision_at"]) - timedelta(seconds=30)
    base = root / "market-research-v1"
    p = x.forecast.forecast(base, run, slot, dict(item, dispatch_at=sent.timestamp()))
    r = x.coverage(base, p, forecast_pin=p["sha256"])["body"]
    assert r["stages"][0]["missing"] == ["FLOW_STATE"]
    assert all(s["present"] == ["PRICE_STATE"] for s in r["stages"])
    assert not r["stages"][-1]["true_l2_admitted"]
    assert not (base / "roles").exists()
    with pytest.raises(ValueError, match="SEAL"):
        x.coverage(base, p, forecast_pin="0" * 64)
    monkeypatch.setattr(
        x.forecast.attribution.capture, "current_capture_binding_v0", lambda: object()
    )
    with pytest.raises(ValueError, match="OFFLINE"):
        x.coverage(base, p, forecast_pin=p["sha256"])
