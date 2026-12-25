"""One prospective public spread reference for the scheduled GVEF challenger."""

import json
import time
from datetime import timedelta
from pathlib import Path

from src.backtest.cost_config_v0 import resolve_economic_research_execution_cost_binding
from src.experiments import research_public_spread_return_v1 as public
from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1


def contract_v1(instrument, native, kind):
    quote.ticker_url(native, kind)
    venue, family, base, currency, settlement, slug = instrument.split(":")
    if not (
        venue == "okx_eea"
        and family == {"SWAP": "linear_perpetual", "FUTURES": "linear_dated_future"}[kind]
        and slug == native.lower()
        and native.rsplit("-", 1)[0].split("_")[0] == base + "-" + currency
        and settlement
    ):
        raise ValueError("SCHEDULED_QUOTE_CONTRACT_MISMATCH")
    return dict(
        schema="scheduled_spread.v1",
        instrument=instrument,
        native=native,
        kind=kind,
        tolerance_bps=5.0,
    )


def _observe(plan):
    deadline = quote.utc(plan["registered"]) + timedelta(minutes=1)
    for _ in range(60):
        remaining = (deadline - quote.utc(public._now())).total_seconds()
        if remaining <= 0:
            break
        contract = plan["scheduled_contract"]
        token = public._remaining.set(remaining)
        try:
            raw = public._fetch_quote(contract["native"], contract["kind"])
        except (TimeoutError, ConnectionResetError):
            time.sleep(min(1, max(0, (deadline - quote.utc(public._now())).total_seconds())))
            continue
        finally:
            public._remaining.reset(token)
        proof = dict(plan=plan, response_utf8=raw, received=public._now())
        if quote.utc(proof["received"]) >= deadline:
            break
        try:
            quote.observed_bps(proof)
        except ValueError as exc:
            if str(exc) != "RESEARCH_QUOTE_OUTSIDE_REGISTERED_MINUTE":
                raise
            if (
                int(json.loads(raw)["data"][0]["ts"])
                > quote.utc(plan["registered"]).timestamp() * 1000
            ):
                raise
            time.sleep(1)
            continue
        return proof
    raise ValueError("SCHEDULED_QUOTE_EXPIRED")


def return_v1(workspace, archive, contract, decision, *, verify=False):
    first, key = decision["prior_artifact_ids"]
    execution, measurement = archive._read_packet(key)
    unit = execution.next_meta_input
    memory = unit.research_loop_record["experiment_record"]
    config = (
        Path(__file__).resolve().parents[2]
        / "config/research/github_scheduled_offline_research_v1.json"
    )
    cfg = json.loads(config.read_bytes())["engine"]
    cfg["economic_evaluation_v1"]["strategy_params"] = measurement["parameters"]
    if not (
        decision["action"] == "SEARCH_ONCE"
        and decision["evaluation"]["mechanism_status"] == "PASS"
        and memory["completeness"] == "COMPLETE"
        and measurement["strategy_id"] == "ma_crossover"
        and contract
        == contract_v1(measurement["instrument_id"], contract["native"], contract["kind"])
        and digest_v1(cfg) == measurement["source_hashes"]["config_sha256"]
    ):
        raise ValueError("SCHEDULED_QUOTE_ORIGINAL_REQUIRED")
    cost = resolve_economic_research_execution_cost_binding(cfg)
    fields = dict(
        scheduled_contract=contract,
        decision_digest=digest_v1(decision),
        source=quote.ticker_url(contract["native"], contract["kind"]),
        metric=quote.METRIC,
        artifact=key,
        experiment_id=memory["experiment_id"],
        identity_digest=memory["experiment_identity"]["identity_digest"],
        memory_digest=memory["integrity"]["content_sha256"],
        config_digest=digest_v1(cfg),
        model_half_spread_bps=cost.conservative_half_spread_bps,
        tolerance_bps=contract["tolerance_bps"],
    )
    path = workspace.safe_path_v1("spread-plan.json")
    observation = workspace.safe_path_v1("observation.json")
    receipt = workspace.safe_path_v1("spread-return.json")
    if not verify and not path.exists() and not observation.exists() and not receipt.exists():
        publish_v1(path, dict(fields, registered=public._now()))
    plan = read_v1(path)
    if plan != dict(fields, registered=plan["registered"]):
        raise ValueError("SCHEDULED_QUOTE_PLAN_CHANGED")
    if not verify and not observation.exists() and not receipt.exists():
        missing = workspace.safe_path_v1("spread-expired.json")
        gap_record = dict(plan_digest=digest_v1(plan), phase="OBSERVATION", status="EXPIRED")
        if missing.exists():
            if read_v1(missing) != gap_record:
                raise ValueError("SCHEDULED_QUOTE_GAP_CHANGED")
            raise ValueError("SCHEDULED_QUOTE_EXPIRED")
        try:
            proof = _observe(plan)
        except ValueError as exc:
            if str(exc) == "SCHEDULED_QUOTE_EXPIRED":
                publish_v1(missing, gap_record)
            raise
        publish_v1(observation, proof)
    proof = read_v1(observation)
    if proof["plan"] != plan:
        raise ValueError("SCHEDULED_QUOTE_PROOF_CHANGED")
    enriched = public.spread_unit_v1(workspace, unit, proof, verify=verify)
    (gap,) = enriched.late_gaps
    summary = dict(
        artifact=key,
        contract=contract,
        registered=plan["registered"],
        received=proof["received"],
        proof_digest=digest_v1(proof),
        gap_id=gap["reality_gap_record_id"],
        failure_ids=[r["failure_record_id"] for r in enriched.late_failures],
        disposition=gap["overall_disposition"],
        observed_bps=quote.observed_bps(proof),
        expected_bps=fields["model_half_spread_bps"],
    )
    if not verify and not receipt.exists():
        times = {}
        for name in ("meta", "search", "measurement"):
            time.sleep(0.001)
            times[name] = public._now()
        publish_v1(receipt, dict(summary, times=times))
    saved = read_v1(receipt)
    times = saved["times"]
    if saved != dict(summary, times=times) or not (
        quote.utc(proof["received"])
        < quote.utc(times["meta"])
        < quote.utc(times["search"])
        < quote.utc(times["measurement"])
        <= quote.utc(public._now())
    ):
        raise ValueError("SCHEDULED_QUOTE_RETURN_CHANGED")
    return (archive.get(first).next_meta_input, enriched), saved
