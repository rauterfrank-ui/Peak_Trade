"""Paired, retrospective one-contract research on a sealed public ETH swap day."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.ops.run_scheduled_offline_research_v1 import ROOT, read_delivery
from scripts.ops.run_recurrent_offline_research_v1 import (
    IndependentLearningCampaignV1,
    tick_research_campaign_v1,
)
from src.backtest.cost_config_v0 import resolve_economic_research_execution_cost_binding
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
    validate_numeric_packet_v1,
    offline_pair_assessment_v1,
)
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.research.instrument_id_canonicalization_v1 import (
    InstrumentIdCanonicalizationInputV1,
    canonicalize_instrument_id_v1,
)
from src.strategies.ma_crossover import MACrossoverStrategy


def _market_inputs(folder, manifest):
    start = pd.Timestamp(manifest["start"])
    events = {}
    contract = None
    for page in manifest["pages"]:
        name = page["name"]
        if not name.startswith(("instrument_", "funding_")):
            continue
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != page["sha256"]:
            raise ValueError("ECONOMIC_MARKET_PAGE_CHANGED")
        rows = json.loads(raw)["data"]
        if name.startswith("instrument_"):
            if contract is not None:
                raise ValueError("AMBIGUOUS_CONTRACT")
            (contract,) = rows
            continue
        for row in rows:
            stamp = pd.Timestamp(int(row["fundingTime"]), unit="ms", tz="UTC")
            if start <= stamp < start + pd.Timedelta(days=1):
                rate = float(row["realizedRate"])
                if stamp in events or not math.isfinite(rate):
                    raise ValueError("INVALID_SETTLED_FUNDING")
                events[stamp] = rate
    if set(events) != set(pd.date_range(start, periods=3, freq="8h")):
        raise ValueError("COMPLETE_EIGHT_HOUR_SETTLEMENT_SCHEDULE_REQUIRED")
    if contract is None or contract["ctValCcy"] != "ETH" or contract["ctType"] != "linear":
        raise ValueError("ETH_LINEAR_CONTRACT_REQUIRED")
    # This version measures exactly one native contract on each active arm.
    lot, minimum = (Decimal(contract[key]) for key in ("lotSz", "minSz"))
    if not (0 < lot <= 1 and 0 < minimum <= 1 and 1 % lot == 0):
        raise ValueError("ONE_CONTRACT_NOT_ADMISSIBLE")
    quantity = float(contract["ctVal"]) * float(contract["ctMult"])
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("INVALID_CONTRACT_MULTIPLIER")
    if (contract["instId"], contract["uly"], contract["settleCcy"]) != (
        "ETH-USDT-SWAP",
        "ETH-USDT",
        "USDT",
    ):
        raise ValueError("ETH_USDT_SETTLED_SWAP_REQUIRED")
    instrument = canonicalize_instrument_id_v1(
        InstrumentIdCanonicalizationInputV1(
            venue_id="okx_eea",
            market_type="perpetual",
            contract_type="linear_perpetual",
            base_asset=contract["ctValCcy"],
            quote_asset="USDT",
            settlement_asset=contract["settleCcy"],
            venue_symbol=contract["instId"],
            native_instrument_id=contract["instId"].lower(),
        )
    )
    if not instrument.success:
        raise ValueError("INVALID_CANONICAL_RESEARCH_INSTRUMENT")
    return quantity, events, instrument.instrument_id


def _require_minute_measurement(original):
    timeline = pd.DatetimeIndex([pd.Timestamp(row["timestamp"]) for row in original["equity"]])
    # The engine records initial equity and the first bar under the first stamp.
    if len(timeline) > 1 and timeline[0] == timeline[1]:
        timeline = timeline[1:]
    if (
        len(timeline) < 2
        or timeline.tz is None
        or not (timeline[1:] - timeline[:-1] == pd.Timedelta(minutes=1)).all()
    ):
        raise ValueError("RESEARCH_AND_HOLDOUT_REQUIRE_THE_SAME_MINUTE_CADENCE")


def _measure(bars, target, quantity, events, terms):
    # Bars are labelled at their final close. A decision at t can first execute
    # at t+1 minute. The old position owns the preceding interval and funding.
    price = bars["close"]
    position = target.shift(1, fill_value=0) * quantity
    position.iloc[-1] = 0.0
    held = position.shift(1, fill_value=0)
    change = position - held
    gross = held * price.diff().fillna(0)
    funding = -held * bars["mark_price"] * pd.Series(events).reindex(price.index, fill_value=0)
    notional = change.abs() * price
    slippage = notional * terms["slippage_bps"] / 10000
    spread = notional * terms["half_spread_bps"] / 10000
    # Taker fee is charged on the modeled execution price, once per side.
    fees = (notional + np.sign(change) * (spread + slippage)) * terms["fee_bps"] / 10000
    net = gross + funding - fees - slippage - spread
    equity = terms["initial_equity_usdt"] + net.cumsum()
    if not np.isfinite(equity).all() or (equity <= 0).any() or (position * price > equity).any():
        raise ValueError("COMMON_UNLEVERED_RESEARCH_BUDGET_EXCEEDED")
    return {
        "gross_pnl_usdt": float(gross.sum()),
        "funding_usdt": float(funding.sum()),
        "fees_usdt": float(fees.sum()),
        "slippage_usdt": float(slippage.sum()),
        "half_spread_cost_usdt": float(spread.sum()),
        "net_pnl_usdt": float(net.sum()),
        "net_return_fraction": float(net.sum() / terms["initial_equity_usdt"]),
        "max_drawdown_fraction": float((1 - equity / equity.cummax()).max()),
        "modeled_position_changes": int(change.ne(0).sum()),
    }, net


def _pair_delta(reference, candidate):
    # Resample the same UTC hours for both arms. The percentiles describe
    # within-day block sensitivity, without a claim about future trading days.
    hourly = (candidate - reference).resample("h").sum()
    draws = np.random.default_rng(42).choice(hourly.to_numpy(), size=(4096, len(hourly)))
    low, high = np.quantile(draws.sum(axis=1), [0.025, 0.975])
    delta = float((candidate - reference).sum())
    return {
        "candidate_minus_reference_usdt": delta,
        "window_ordering": "CANDIDATE_HIGHER"
        if delta > 0
        else "REFERENCE_HIGHER"
        if delta < 0
        else "EQUAL",
        "hourly_deltas_usdt": hourly.to_list(),
        "paired_hour_bootstrap_95pct_usdt": [float(low), float(high)],
        "resamples": 4096,
        "seed": 42,
    }


def compare_learning_pair_v1(workspace, cycle, job, market_digest, *, verify_only=False):
    """Use the exact ordered pair of the completed learning evaluation."""
    run = EvaluationReceiptArchiveV1(workspace.safe_path_v1(Path("offline-ddo-research") / cycle))
    bound = read_v1(run.safe_path_v1("request.json"))
    if job != read_v1(run.safe_path_v1("result.json")) or job["request_digest"] != digest_v1(bound):
        raise ValueError("ECONOMIC_RESEARCH_JOB_MISMATCH")
    if bound["request"]["observed_surface"] != "UNOBSERVED" or job["status"] != "MECHANISM_PASS":
        raise ValueError("COMPLETED_INDEPENDENT_RESEARCH_PAIR_REQUIRED")
    evaluation = job["evaluation"]
    archive = EvaluationReceiptArchiveV1(run.safe_path_v1("gvef/evidence"))
    system = archive.get_v1("system", evaluation["receipt_id"])
    domain = archive.get_v1("domain", evaluation["domain_receipt_id"])
    refs = domain["numeric_evidence"]
    if (
        system["mechanism_status"] != "PASS"
        or system["domains"]["self_learning"]["receipt_id"] != evaluation["domain_receipt_id"]
        or domain["status"] != "PASS"
        or [r["original_artifact_id"] for r in refs]
        != [job["first_artifact_id"], job["next_artifact_id"]]
    ):
        raise ValueError("ECONOMIC_GVEF_PAIR_MISMATCH")
    folder = workspace.safe_path_v1("market-holdout")
    manifest = json.loads(workspace.safe_path_v1("market-holdout/source.json").read_bytes())
    if digest_v1(manifest) != market_digest:
        raise ValueError("ECONOMIC_MARKET_MANIFEST_MISMATCH")
    start = pd.Timestamp(manifest["start"])
    if start <= max(pd.Timestamp(stamp) for stamp in bound["request"]["times"].values()):
        raise ValueError("ECONOMIC_HOLDOUT_MUST_FOLLOW_SELECTION")
    plan = {
        "contract": "independent_learning_paired_economics.v1",
        "receipt_id": evaluation["receipt_id"],
        "reference": refs[0]["original_artifact_id"],
        "candidate": refs[1]["original_artifact_id"],
        "market_manifest_digest": market_digest,
        "code_sha": bound["identity"]["fields"]["git_sha"],
    }
    plan_path = run.safe_path_v1("economic-plan.json")
    if verify_only:
        if read_v1(plan_path) != plan:
            raise ValueError("ECONOMIC_PLAN_MISMATCH")
    else:
        publish_v1(plan_path, plan)
    verified, bars = read_delivery(folder, manifest["run_id"], manifest["revision"])
    if verified != manifest:
        raise ValueError("ECONOMIC_MARKET_MANIFEST_CHANGED")
    quantity, settlements, instrument_id = _market_inputs(folder, manifest)
    provenance = bound["learning_evidence"]["outcome_evidence_provenance"]
    if (provenance["instrument_id"], provenance["venue_native_id"]) != (
        instrument_id,
        manifest["instrument"],
    ):
        raise ValueError("LEARNING_TO_PUBLIC_INSTRUMENT_MISMATCH")
    # The next midnight belongs to the next funding day. Liquidate at 23:59 UTC.
    bars = bars.iloc[:-1]
    config = json.loads(
        (ROOT / "config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )
    engine = config["engine"]
    costs = engine["backtest"]["economic_research_execution_cost"]
    terms = {
        "fee_bps": costs["fee_bps"],
        "slippage_bps": costs["slippage_bps"],
        "half_spread_bps": resolve_economic_research_execution_cost_binding(
            engine
        ).conservative_half_spread_bps,
        "initial_equity_usdt": engine["backtest"]["initial_cash"],
        "eth_per_contract": quantity,
        "contracts_when_long": 1,
        "signal_execution": "NEXT_FINAL_CLOSE_LONG_OR_FLAT_TERMINAL_LIQUIDATION",
    }
    if not math.isfinite(terms["initial_equity_usdt"]) or terms["initial_equity_usdt"] <= 0:
        raise ValueError("FINITE_POSITIVE_BUDGET_REQUIRED")
    if (
        not all(
            math.isfinite(v) and 0 <= v < 10000
            for v in (terms["fee_bps"], terms["slippage_bps"] + terms["half_spread_bps"])
        )
        or terms["slippage_bps"] < 0
    ):
        raise ValueError("NONNEGATIVE_FINITE_RESEARCH_COSTS_REQUIRED")
    arms = {}
    increments = {}
    for role, ref in zip(("reference", "candidate"), refs):
        measured = validate_numeric_packet_v1(archive, ref)
        original = measured["runs"][0]
        _require_minute_measurement(original)
        params = measured["parameters"]
        provenance = original["strategy_provenance"]
        if (
            measured["instrument_id"] != instrument_id
            or measured["strategy_id"] != "ma_crossover"
            or measured["strategy_version"] != "v1"
            or original["split"] != "full"
            or pd.Timestamp(original["period_end"]) >= start
            or measured["source_hashes"]["dataset_sha256"] != bound["request"]["dataset_sha256"]
            or provenance["executed_strategy_id"] != "ma_crossover"
            or provenance["engine_signal_source"] != "configured_strategy_signal"
            or provenance["effective_strategy_params"] != params
            or set(params) != {"fast_window", "slow_window"}
        ):
            raise ValueError("INCOMPATIBLE_ECONOMIC_RESEARCH_ARM")
        target = MACrossoverStrategy(**params).generate_signals(bars[["close"]])
        if not target.index.equals(bars.index) or not target.isin([0, 1]).all():
            raise ValueError("ALIGNED_LONG_FLAT_STATE_REQUIRED")
        metrics, increments[role] = _measure(bars, target, quantity, settlements, terms)
        arms[role] = {
            "original_artifact_id": ref["original_artifact_id"],
            "experiment_id": ref["experiment_id"],
            "parameters": params,
            **metrics,
        }
    if arms["reference"]["parameters"] == arms["candidate"]["parameters"]:
        raise ValueError("DISTINCT_PARAMETER_SETS_REQUIRED")
    result = {
        "contract": plan["contract"],
        "plan_digest": digest_v1(plan),
        "status": "COMPARED",
        "claim": "RETROSPECTIVE_MODELED_NET_PNL_ON_ONE_HELD_OUT_WINDOW",
        "instrument": instrument_id,
        "public_native_instrument": manifest["instrument"],
        "bar_interval": "PT1M",
        "strategy": "ma_crossover.v1",
        "receipt_id": evaluation["receipt_id"],
        "research_request_digest": job["request_digest"],
        "code_sha": bound["identity"]["fields"]["git_sha"],
        "selection_source_class": bound["request"]["evidence_source_class"],
        "public_delivery_digest": market_digest,
        "public_delivery_run": manifest["run_id"],
        "funding_rates_by_utc": {str(t): r for t, r in sorted(settlements.items())},
        "first_close_utc": bars.index[0].isoformat(),
        "liquidation_utc": bars.index[-1].isoformat(),
        "terms": terms,
        "arms": arms,
        "paired_difference": _pair_delta(increments["reference"], increments["candidate"]),
        "natural_learning_usefulness_established": False,
        "profitability_established": False,
        "authority": "NONE",
    }
    path = run.safe_path_v1("economic-comparison.json")
    if verify_only:
        if read_v1(path) != result:
            raise ValueError("ECONOMIC_COMPARISON_REPLAY_MISMATCH")
    else:
        publish_v1(path, result)
    return read_v1(path)


def attest_offline_pair_v1(run, result):
    archive = EvaluationReceiptArchiveV1(run.safe_path_v1("gvef/evidence"))
    pointer = run.safe_path_v1("gvef/offline-pair.json")
    with archive.lease_v1():
        if pointer.exists():
            receipt_id = read_v1(pointer)["receipt_id"]
            body = archive.get_v1("offline_pair", receipt_id)
            if body != offline_pair_assessment_v1(archive, result, body["known_at"]):
                raise ValueError("ECONOMIC_RECEIPT_REPLAY_MISMATCH")
            return receipt_id
        known_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        receipt_id = archive.append_v1(
            "offline_pair", offline_pair_assessment_v1(archive, result, known_at)
        )
        publish_v1(pointer, {"receipt_id": receipt_id})
        return receipt_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--holdout-manifest-digest", required=True)
    parser.add_argument(
        "--attest-archived",
        action="store_true",
        help="Reproduce a completed archived comparison and issue its scoped GVEF receipt.",
    )
    args = parser.parse_args(argv)
    campaign = IndependentLearningCampaignV1.model_validate_json(args.campaign.read_bytes())
    workspace = EvaluationReceiptArchiveV1(campaign.state)
    workspace = EvaluationReceiptArchiveV1(campaign.state)
    run = EvaluationReceiptArchiveV1(
        workspace.safe_path_v1(Path("offline-ddo-research") / campaign.cycle)
    )
    if args.attest_archived:
        job = read_v1(run.safe_path_v1("result.json"))
        if read_v1(run.safe_path_v1("request.json")).get("plan_digest") != campaign.plan_digest:
            raise ValueError("ECONOMIC_CAMPAIGN_PLAN_MISMATCH")
    else:
        code = inspect_code_provenance_v1(ROOT)
        report = tick_research_campaign_v1(campaign, code=code)
        (job,) = report["jobs"]
        if job["status"] != "MECHANISM_PASS":
            parser.exit(2, f"No completed comparison pair: {job['status']}")
    result = compare_learning_pair_v1(
        workspace,
        campaign.cycle,
        job,
        args.holdout_manifest_digest,
        verify_only=args.attest_archived,
    )
    receipt_id = attest_offline_pair_v1(run, result)
    result = {**result, "offline_pair_receipt_id": receipt_id}
    print(json.dumps(result, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
