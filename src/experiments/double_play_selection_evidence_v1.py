"""Step 36: read-only selection, replacement and independent mark forecast checks."""

from datetime import timedelta
from decimal import Decimal as D
from math import isfinite
from src.experiments.double_play_comparison_lock_v1 import require, sealed
from src.ops.hard_facts_system_closure_v1.position_aware_rotation_v1 import (
    RotationPhase,
    evaluate_position_aware_rotation_v1,
)


def capacity(spec, scope, mark, equity, quotes, sizes):
    _, kind, state, value, base, tick, lot, minimum, settle, _, _, mult = spec
    require(
        kind == "linear"
        and state == "live"
        and base == scope[2]
        and settle == scope[3] == scope[4],
        "CONTRACT",
    )
    value, tick, lot, minimum, mult, mark, equity = map(
        D, (value, tick, lot, minimum, mult, mark, equity)
    )
    require(
        all(v.is_finite() and v > 0 for v in (value, tick, lot, minimum, mult, mark, equity)),
        "UNITS",
    )
    unit = value * mult
    qty = (equity // (unit * mark * lot)) * lot
    sides = {}
    for side, p, size in zip(("sell", "buy"), quotes, sizes, strict=True):
        if not p or not size:
            sides[side] = None
            continue
        price, depth = D(p), D(size)
        require(price.is_finite() and price > 0 and depth.is_finite() and depth >= 0, "TOP")
        cost = price * qty * unit
        sides[side] = dict(
            price=p,
            depth=size,
            notional=str(cost),
            visible=qty >= minimum and depth >= qty,
            within_budget=cost <= equity,
        )
    return dict(
        currency=settle,
        equity=str(equity),
        unit=str(unit),
        lot=str(lot),
        minimum=str(minimum),
        mark=str(mark),
        quantity=str(qty),
        sides=sides,
        indicative=all(s and s["visible"] and s["within_budget"] for s in sides.values())
        and D(quotes[0]) < D(quotes[1]),
        admission="UNKNOWN_WITHOUT_SYNCHRONOUS_CARDS",
    )


def selection(universe, cards, *, at, budget, original):
    """Compare only complete, contemporaneous owner decisions for one lane."""
    require(
        universe
        and original in universe
        and len(set(universe)) == len(universe)
        and set(cards) <= set(universe),
        "POPULATION",
    )
    eligible = []
    missing = []
    for name in universe:
        c = cards.get(name)
        if (
            not c
            or c["instrument"] != name
            or c["budget_usdc"] != budget
            or not c["observed"] <= at <= c["expires"]
            or c["known"] > at
            or c["observed"] > c["known"]
            or type(c["admitted"]) is not bool
        ):
            missing.append(name)
        elif c["admitted"]:
            q = D(c["quantity"])
            require(q.is_finite() and q > 0 and D(budget).is_finite() and D(budget) > 0, "QUANTITY")
            eligible.append(dict(instrument=name, quantity=str(q)))
    choice = eligible[0]["instrument"] if len(eligible) >= 2 and not missing else None
    return sealed(
        dict(
            at=at,
            budget_usdc=budget,
            original=original,
            universe=universe,
            cards=cards,
            eligible=eligible,
            missing=missing,
            comparison=choice,
            changed=None if choice is None else choice != original,
            authority="NONE",
        )
    )


def rotation(old, replacement, members, *, at, observed, expires, position):
    require(old != replacement and len(set(members)) == len(members), "ROTATION")
    if not observed <= at <= expires:
        return "STALE_OR_FUTURE"
    if old in members:
        return "INCUMBENT_RETURNED"
    if replacement not in members:
        return "REPLACEMENT_GONE"
    if (
        not position
        or position["instrument"] != old
        or not observed <= position["observed"] <= at <= position["expires"]
    ):
        return "MISSING_CURRENT_RECONCILIATION"
    keys = (
        "venue_flat",
        "reconciled",
        "pending_external_custody",
        "pending_pre_external_custody",
        "lane_health_allows_replacement",
    )
    require(all(type(position[k]) is bool for k in keys), "CUSTODY")
    result = evaluate_position_aware_rotation_v1(
        phase=RotationPhase.COMMIT, **{k: position[k] for k in keys}
    )
    return "REVIEW_ONLY" if result.allowed else result.reason_code


def errors(realized, forecasts):
    require(isfinite(realized) and all(isfinite(x) for x in forecasts.values()), "FINITE")
    return {k: abs(realized - v) for k, v in forecasts.items()}


def model_pair(base, locator, session):
    """Retrospective audit of an actually measured Shadow 4 child and its parent."""
    from src.experiments import scheduled_learning_cycle_v1 as cycle
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        market_ols_next_forecast_v1 as ols,
        independent_market_forecast_measurement_v1 as calibration,
    )
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.offline_recorded_market_replay_v1 import (
        recorded_market_target_from_frozen_v1,
    )
    from src.experiments.scheduled_core_learning_v1 import _utc

    require(locator["store_root"] == base / "evidence", "STORE")
    packet = calibration.read_independent_market_calibration_v1(**locator)
    checked = ols.read_market_model_forecast_v1(**locator, model_store_root=base / "models")
    frozen = checked["frozen"]
    require(frozen == packet["frozen"], "FROZEN")
    forecast = frozen["forecast_evidence"]
    request = recorded_market_target_from_frozen_v1(frozen)["market_request"]
    created = _utc(forecast["forecast_created_at_utc"])
    require(
        created.floor("h") + timedelta(hours=1) == _utc(request["horizon_start_time_utc"])
        and request["o4_interval_id"] == "PT1H"
        and request["n_bars"] == 2,
        "LATE",
    )
    from src.experiments.canonical_research_prepared_execution_v1 import read_v1
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
        digest_v1,
    )

    require(session and "/" not in session and session not in {".", ".."}, "SESSION")
    folder = base / "sessions" / session
    linked = read_v1(folder / "link.json")
    original = read_v1(folder / "plan.json")
    require(
        original["scope"]["session"] == session
        and original["scope"]["slot"] == 4
        and linked["plan"]
        == original["exact_content_digest"]
        == digest_v1({k: v for k, v in original.items() if k != "exact_content_digest"})
        == checked["provider"]["computation"]["requested_attempt_generation"]
        and original["request"] == request
        and linked["job"] == locator["job_key"]
        and linked["forecast"] == frozen["exact_content_digest"]
        and original["model"] == checked["provider"]["model_ref"]
        and linked["mean"] == forecast["probabilistic_payload"]["mean_return"],
        "LINK",
    )
    ref = checked["provider"]["model_ref"]
    versions = {}
    for role in ("child", "parent"):
        model = ols.read_market_ols_model_v1(model_store_root=base / "models", model_ref=ref)
        plan = model["request"]
        jobs = [dict(store_root=base / "evidence", job_key=t["job_key"]) for t in plan["samples"]]
        cycle._market_roles(base, [*jobs, locator], 4, register=False)
        rows, target = ols._samples(jobs, plan["features"], plan["trained_as_of"])
        require(
            rows == plan["samples"]
            and target == plan["target_contract"] == ols._target_contract(request),
            "HISTORY",
        )
        coefficients, validation, _ = ols._fit_request(plan)
        require(coefficients == model["coefficients"] and validation == model["validation"], "FIT")
        context = ols.replay_admitted_market_context_v1(frozen["context_package"])
        features = ols._extract(context, plan["features"])
        require(
            features == checked["provider"]["feature_values"]
            and list(features) == ["mark"]
            and _utc(plan["available_at"]) <= _utc(context["as_of"]) == created,
            "FEATURE",
        )
        age = (created - max(_utc(s["label_available_at"]) for s in rows)).total_seconds()
        require(
            age >= 0
            and plan["policy"]
            == dict(
                validation_fraction=0.25,
                min_training_rows=4,
                min_validation_rows=2,
                max_context_age_seconds=0,
                max_training_evidence_age_seconds=2 * 86400,
            ),
            "TRAINING_POLICY",
        )
        prediction = coefficients["intercept"] + coefficients["mark"] * features["mark"]
        versions[role] = dict(
            ref=ref,
            version=model["model_version"],
            coefficients=coefficients,
            features=features,
            validation=validation,
            age_seconds=age,
            stale=age > plan["policy"]["max_training_evidence_age_seconds"],
            prediction=prediction,
        )
        ref = plan["parent_model_ref"]
        if not ref:
            break
    used = forecast["probabilistic_payload"]["mean_return"]
    require(
        not versions["child"]["stale"]
        and used
        == versions["child"]["prediction"]
        == checked["provider"]["computed_payload"]["mean_return"],
        "USED",
    )
    y = packet["measurement_inputs"]["market_observation"]["measurement"]["log_return"]
    require(packet["calibration_ack"]["calibration_result"]["error"] == y - used, "ERROR")
    return dict(
        versions=versions,
        used=used,
        realized=y,
        absolute_errors=errors(
            y,
            dict(
                zero=0,
                persistence=original["prior_hour"],
                used=used,
                **{k: v["prediction"] for k, v in versions.items()},
            ),
        ),
        authority="NONE",
    )


def followup(screen, anchor, *, kind, original, alternative, custody=None):
    """Two independently priced complete branch ledgers. Never transfer an original fill."""
    from src.experiments.double_play_comparison_lock_v1 import read

    choice = read(screen, anchor)
    require(choice["changed"] is True and kind in ("selection", "rotation"), "NO_ALTERNATIVE")
    require(
        original["end"] == alternative["end"] > choice["at"]
        and original["policy"] == alternative["policy"]
        and original["ledger"] != alternative["ledger"],
        "PAIR",
    )
    if kind == "rotation":
        require(
            rotation(choice["original"], choice["comparison"], at=choice["at"], **custody)
            == "REVIEW_ONLY",
            "UNRECONCILED",
        )
    require(choice["cards"][choice["original"]]["admitted"] is True, "ORIGINAL_NOT_ADMITTED")
    values = {}
    for key, path in (("original", original), ("comparison", alternative)):
        require(
            path["instrument"] == choice[key]
            and path["quantity"] == choice["cards"][choice[key]]["quantity"]
            and path["at"] == choice["at"]
            and path["budget_usdc"] == choice["budget_usdc"]
            and path["closed"] is True
            and path["kind"] == kind
            and path["screen"] == anchor,
            "BRANCH",
        )
        gross, fees, slippage, funding, transition = [
            D(path[k])
            for k in (
                "gross_usdc",
                "fees_usdc",
                "slippage_usdc",
                "funding_paid_usdc",
                "transition_usdc",
            )
        ]
        require(
            all(v.is_finite() for v in (gross, fees, slippage, funding, transition))
            and (kind == "rotation" or transition == 0),
            "COST",
        )
        net = gross - fees - slippage - funding - transition
        require(net == D(path["net_usdc"]), "NET")
        values[key] = net
    return sealed(
        dict(
            kind=kind,
            screen=anchor,
            original=original,
            alternative=alternative,
            delta_usdc=str(values["comparison"] - values["original"]),
            authority="NONE",
        )
    )
