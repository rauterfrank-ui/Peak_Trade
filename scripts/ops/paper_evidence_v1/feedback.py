"""Observation forecasts and a separate FIXTURE-only advancement path. No apply."""

from decimal import Decimal
from pathlib import Path
import re
import os
from tempfile import TemporaryDirectory

from scripts.ops import offline_flat_paper_v1 as paper, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, workspace
from src.experiments import flat_entry_study_v1 as flat
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.experiments.slot_entry_economics_v1 import compare_entry_card_v1
from trading.master_v2.survival_numeric_admission_v1 import compute_net_expected_edge


def _prefix(root, plan, index, parent, release):
    """Cold read from an independently pinned predecessor, never from 'latest'."""
    folder = root / "feedback"
    chain = []
    forecasts = []
    for name in reversed(plan["development"][:index]):
        require(study.is_digest_v1(parent), "PARENT")
        step = checked(folder / (name + ".step"), parent)
        link = step["link"]
        require(
            step["plan"] == digest(plan)
            and step["population"] == ["FIXTURE", release.order["lane"], digest(release.keys)]
            and study.is_digest_v1(link["order"])
            and link["session"] == name
            and link["row"] is not None,
            "HISTORY",
        )
        capture = root / "capture" / link["order"]
        order = flat.read_v1(capture / "order.json")["order"]
        end = checked(capture / "end.json", link["seal"])["body"]
        receipt = checked(root / (name + ".observation"), step["observation"])
        first = receipt["points"][0]
        checked(
            root / (name + ".start"),
            digest(
                dict(
                    plan=step["plan"], session=name, action="OBSERVE", point=first, authority="NONE"
                )
            ),
        )
        require(
            order["plan"] == step["plan"] == receipt["plan"]
            and order["source"] == "FIXTURE"
            and order["lane"] == release.order["lane"]
            and order["arm"] == "wait"
            and receipt["session"] == name
            and receipt["status"] == "MEASURED"
            and receipt["source"] == link["source"]
            and order["session"] == name
            and end["at"] == step["end"]
            and receipt["row"] == link["row"]
            and digest([name, receipt["points"]]) == link["source"],
            "SOURCE",
        )
        forecast = checked(folder / (name + ".forecast"), step["forecast"])
        require(
            forecast["parent"] == step["parent"]
            and forecast["decision"] == link["decision"]
            and forecast["session"] == name
            and forecast["plan"] == step["plan"]
            and forecast["reviewed"] == first["reviewed"]
            and forecast["action"] == "OBSERVE"
            and forecast["authority"] == "NONE",
            "FORECAST",
        )
        parent = step["parent"]
        chain.append(step)
        forecasts.append((first, forecast))
    require(parent is None, "PARENT")
    chain.reverse()
    study._check_development(root, {"history": [s["link"] for s in chain]}, release.keys)
    rows = [s["link"]["row"] for s in chain]
    models = []
    prior = plan["target"]["registered"]
    for size, (first, forecast) in enumerate(reversed(forecasts), 1):
        step = chain[size - 1]
        require(forecast["prior_end"] == prior < first["event"], "FORECAST")
        check_forecast(plan, first, models[-2:], forecast["predictions"])
        prior = step["end"]
        version = step["model"]
        if size == 1:
            require(version is None, "MODEL")
            continue
        require(study.is_digest_v1(version), "MODEL")
        model = flat.load(folder / (version + ".model"), version)
        study.originals.verify_estimates(plan["target"], rows[:size], model)
        models.append(model)
    # All committed generations must still exist. Only the last two are compared.
    return rows, models[-2:], chain[-1]["end"] if chain else plan["target"]["registered"]


def check_forecast(plan, first, models, predictions):
    """Only versions available before this observation may explain its forecast."""
    require(type(predictions) is list and len(predictions) == len(models), "FORECAST")
    if not models:
        return
    target = plan["target"]
    card = predictions[0]["card"]
    report = card["body"]
    inputs = report["inputs"]
    require(
        card["sha256"] == canonical_digest_v1(report)
        and inputs["mode"] == "PAPER"
        and inputs["sources"] == first["sources"]
        and inputs["mark"] == first["mark"]
        and inputs["deadline"] == first["deadline"]
        and report["review"]["lane_id"] == first["lane"]
        and report["review"]["instrument_id"] == first["instrument"]
        and report["review"]["venue_native_id"] == first["native"]
        and report["event"] == first["event"]
        and report["book_event"] == first["book"]
        and report["decision_unix"] == first["reviewed"]
        and report["side"] == target["side"]
        and report["horizon_minutes"] == target["minutes"],
        "FORECAST_CARD",
    )
    for model, prediction in zip(models, predictions, strict=True):
        estimate = model["versions"][-1]
        net = compute_net_expected_edge(
            expected_gross_edge=estimate["gross"],
            expected_roundtrip_cost=report["roundtrip_fraction"],
        )
        require(
            net is not None
            and estimate["known"] < first["event"]
            and study.is_digest_v1(prediction["card_version"])
            and prediction["card_version"] == predictions[0]["card_version"]
            and prediction["card"] == card
            and prediction["model"] == model["version"]
            and type(prediction["gross"]) is float
            and prediction["gross"] == estimate["gross"]
            and type(prediction["net_fraction"]) is float
            and prediction["net_fraction"] == net
            and prediction["above_cost"] is (net > 0),
            "FORECAST_VALUE",
        )


def _forecast(plan, name, first, models, *, session=None):
    if not models:
        return []
    # Both estimates consume the same original book, budget, terms and quantity.
    with TemporaryDirectory() as temp:
        if session is None:
            cards = paper.Arm(Path(temp).resolve(), name, plan, first.market, None).cards
        else:
            require(
                session.slot == first.market.slot and session.root.name == name, "FORECAST_SESSION"
            )
            cards = paper.stream.InstrumentCardStreamV1(
                root=Path(temp).resolve(),
                bound=session.bound,
                lane_id=session.slot.lane_id,
                source_mode="PAPER",
                session_id=name,
                budget_source=paper.stream.paper_budget_source_v1(lambda: session),
                ranking_bound=session.bound if session.ranked_assignment else None,
            )
        market = paper.decision_market(first, None)
        version = cards.update_v1(market, now=first.reviewed)
        card = cards.entry_card_v1()
        lane = market.slot.lane_id
        review = paper.review_entry_cards_v1({lane: card}, now=first.reviewed)[lane]
        target = plan["target"]
        require(
            first.reviewed + 60 * target["minutes"] < market.trade_deadline
            and first.booked < version["valid_until_unix"],
            "HORIZON",
        )
        capacity = review["sides"][target["side"]]
        qty = min(Decimal(plan["limit"]), Decimal(capacity["capacity_contracts"]))
        require(
            capacity["capacity_admitted"] and qty >= Decimal(capacity["minimum_contracts"]),
            "CAPACITY",
        )
        card_result = compare_entry_card_v1(
            card,
            now=first.reviewed,
            side=target["side"],
            quantity_contracts=qty,
            horizon_minutes=target["minutes"],
        )
        report = card_result["body"]
        require(
            report["inputs"]["mode"] == "PAPER"
            and report["decision_unix"] == first.reviewed
            and "COSTS_EXCEED_AVAILABLE_CAPITAL" not in report["reasons"]
            and all(review.get(k) == v for k, v in report["review"].items()),
            "CARD",
        )
        predictions = []
        for model in models:
            estimate = model["versions"][-1]
            require(
                name not in model["sessions"]
                and estimate["known"] < first.market.market_event_unix,
                "FUTURE",
            )
            net = compute_net_expected_edge(
                expected_gross_edge=estimate["gross"],
                expected_roundtrip_cost=report["roundtrip_fraction"],
            )
            require(net is not None, "NET")
            predictions.append(
                dict(
                    model=model["version"],
                    gross=estimate["gross"],
                    net_fraction=net,
                    above_cost=net > 0,
                    card=card_result,
                    card_version=version["version"],
                )
            )
        return predictions


@study.accounting_decimal_context_v1()
def advance(root, plan_key, name, release, packets, *, parent):
    """Predict before requesting a second packet. Return the immutable next step pin.

    Logical replay time only. The first two measured sessions seed the estimator.
    A missing label cannot advance the chain or be substituted with zero.
    """
    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(name in plan["development"], "DEVELOP_ONLY")
    require(all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", n) for n in plan["development"]), "SESSION")
    order = release.verify(plan, name)
    require(
        order["source"] == "FIXTURE"
        and order["assignments"] == digest([])
        and order.get("arm") == "wait"
        and order.get("model") is None
        and order["lineage"] is None
        and "batch" not in order,
        "FEEDBACK_SCOPE",
    )
    folder = root / "feedback"
    folder.mkdir(mode=0o700, exist_ok=True)
    workspace(folder)
    index = plan["development"].index(name)
    rows, models, prior = _prefix(root, plan, index, parent, release)
    forecast_path = folder / (name + ".forecast")

    # A recorded outcome cannot be used to backfill a missing prospective forecast.
    if not os.path.lexists(forecast_path):
        capture = root / "capture" / digest(order)
        require(
            not any(
                os.path.lexists(p)
                for p in (
                    capture / "end.json",
                    capture / "export.json",
                    root / (name + ".observation"),
                    folder / (name + ".step"),
                )
            ),
            "FORECAST_MISSING",
        )
    forecast_pin = None

    def freeze(first, decision):
        nonlocal forecast_pin
        target = plan["target"]
        registered = study.originals.register(
            first.market,
            revision=order["revision"],
            **{k: target[k] for k in ("side", "minutes", "registered", "holdout", "max_lag")},
            **{k: plan[k] for k in ("development", "comparison", "replication")},
            **{
                k: Decimal(plan[k])
                for k in ("limit", "minimum_delta", "max_drawdown", "uncertainty")
            },
        )
        require(digest(registered) == plan_key, "DESIGN")
        require(
            prior < first.market.market_event_unix and first.booked < plan["target"]["holdout"],
            "SPLIT",
        )
        predictions = _forecast(plan, name, first, models)
        check_forecast(plan, first.evidence(), models, predictions)
        forecast_pin = retain(
            forecast_path,
            dict(
                plan=plan_key,
                parent=parent,
                decision=decision,
                session=name,
                prior_end=prior,
                reviewed=first.reviewed,
                action="OBSERVE",
                predictions=predictions,
                authority="NONE",
            ),
        )

    stream, _, link = study.collect_one(
        root, plan_key, name, release, packets, prior=prior, on_decision=freeze
    )
    study._check_development(root, {"history": [link]}, release.keys)
    forecast = checked(forecast_path, forecast_pin)
    receipt = flat.read_v1(root / (name + ".observation"))
    require(
        forecast["decision"] == link["decision"]
        and receipt["row"] == link["row"]
        and receipt["source"] == link["source"],
        "ATTRIBUTION",
    )
    require(link["row"] is not None, "UNMEASURED")
    rows.append(link["row"])
    version = None
    if len(rows) >= 2:
        model = flat.fit(plan["target"], rows)
        if models:
            require(model["versions"][-1]["parent"] == models[-1]["version"], "PARENT")
        version = study.originals.save_estimate(folder, plan["target"], rows, model)
    return retain(
        folder / (name + ".step"),
        dict(
            plan=plan_key,
            parent=parent,
            population=[order["source"], order["lane"], order["keys"]],
            link=link,
            end=stream.end,
            observation=digest(receipt),
            forecast=digest(forecast),
            model=version,
            authority="NONE",
            automatic_followup=False,
        ),
    )
