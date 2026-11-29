"""Issue and reproduce GVEF evidence for the scoped 400-minute MA comparison."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import isfinite
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from scripts.ops.scheduled_research_market_data_v1 import SERIES
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import binding_digest_v1
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
    validate_numeric_packet_v1,
)
from src.evaluation.golden_vectors.integration.offline_window_receipt_v1 import (
    WINDOW_CLAIM,
    WINDOW_KIND,
    WINDOW_ROLES,
    WINDOW_SCHEMA,
    window_differences_v1,
)
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.learning.deterministic_decision_outcome_v0.offline_learning_follow_up_v1 import (
    export_completed_offline_learning_evidence_v1,
)
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256
from src.strategies.ma_crossover import MACrossoverStrategy


class WindowSourcesV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    panel_state: Path
    single_state: Path
    cycle: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    study: Path
    market_directory: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class PriorWindowV1(WindowSourcesV1):
    meta_at: str
    window_receipt_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def _workspace(path):
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("WINDOW_CANONICAL_ABSOLUTE_PATH_REQUIRED")
    return EvaluationReceiptArchiveV1(path)


def _utc(value):
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None or t.utcoffset() != pd.Timedelta(0):
        raise ValueError("WINDOW_UTC_TIMESTAMP_REQUIRED")
    return t


def _source(state, cycle):
    root = _workspace(state)
    run = EvaluationReceiptArchiveV1(root.safe_path_v1(Path("offline-ddo-research") / cycle))
    request = read_v1(run.safe_path_v1("request.json"))
    job = read_v1(run.safe_path_v1("result.json"))
    baseline = read_v1(run.safe_path_v1("baseline.json"))["receipt"]
    if (
        job["status"] != "MECHANISM_PASS"
        or job["request_digest"] != digest_v1(request)
        or request["request"]["observed_surface"] != "UNOBSERVED"
        or request["request"]["gap_dimensions"]
        or request["learning_evidence"]
        != export_completed_offline_learning_evidence_v1(
            root.root, cycle, plan_digest=request["plan_digest"]
        )
        or baseline["content_digest"] != job["baseline_measurement_digest"]
        or baseline["content_digest"]
        != compute_content_sha256({k: v for k, v in baseline.items() if k != "content_digest"})
    ):
        raise ValueError("WINDOW_SELECTION_SOURCE_MISMATCH")
    evidence = EvaluationReceiptArchiveV1(run.safe_path_v1("gvef/evidence"))
    system_id = job["evaluation"]["receipt_id"]
    system = evidence.get_v1("system", system_id)
    domain = evidence.get_v1("domain", system["domains"]["self_learning"]["receipt_id"])
    first, following = domain["numeric_evidence"]
    packet = validate_numeric_packet_v1(evidence, first)
    (pick,) = job["first_search"]["offline_experiment_requests"]
    if (
        system["plan"]["change_id"] != "offline-ddo-research:" + job["request_digest"]
        or system["mechanism_status"] != "PASS"
        or domain["status"] != "PASS"
        or [first["original_artifact_id"], following["original_artifact_id"]]
        != [job["first_artifact_id"], job["next_artifact_id"]]
        or pick["experiment_id"] != packet["experiment_id"]
        or pick["parameter_region"] != packet["parameters"]
    ):
        raise ValueError("WINDOW_SELECTED_EXPERIMENT_MISMATCH")
    unit = (
        NativeResearchExecutionArchiveV1(run.safe_path_v1("native-archive"))
        .get(first["original_artifact_id"])
        .next_meta_input
    )
    return request, baseline, packet, unit, first["original_artifact_id"], system_id


def selection_sources_v1(source):
    panel = _source(source.panel_state, source.cycle)
    single = _source(source.single_state, source.cycle)
    p, s = dict(panel[0]), dict(single[0])
    panel_prior = p.pop("offline_pair_receipt")
    single_prior = s.pop("offline_pair_receipt")
    if (
        p != s
        or panel_prior["body"]["schema_version"] != "gvef_offline_pair_panel.v1"
        or single_prior["body"]["schema_version"] != "gvef_offline_pair_assessment.v1"
        or panel[1] != single[1]
        or panel_prior["id"] != binding_digest_v1("offline_pair_panel", panel_prior["body"])
        or single_prior["id"] != binding_digest_v1("offline_pair", single_prior["body"])
        or panel_prior["body"]["days"][-1]["receipt_id"] != single_prior["id"]
    ):
        raise ValueError("WINDOW_SELECTION_HISTORY_MISMATCH")
    packets = (panel[2], single[2], panel[1])
    artifacts = (panel[4], single[4], panel[1]["content_digest"])
    arms = {}
    for (role, slow), packet, artifact in zip(
        WINDOW_ROLES.items(), packets, artifacts, strict=True
    ):
        (full,) = (r for r in packet["runs"] if r["split"] == "full")
        params = {"fast_window": 10, "slow_window": slow}
        if (
            packet["instrument_id"] != p["request"]["instrument_id"]
            or packet["instrument_id"] != "okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap"
            or (packet["strategy_id"], packet["strategy_version"]) != ("ma_crossover", "v1")
            or packet["parameters"] != params
            or full["strategy_provenance"]["effective_strategy_params"] != params
            or packet["source_hashes"]["dataset_sha256"] != p["request"]["dataset_sha256"]
            or _utc(full["period_end"]) > _utc(p["request"]["bars_known_at"])
        ):
            raise ValueError("WINDOW_ORIGINAL_ARM_MISMATCH")
        arms[role] = dict(
            parameters=params, source_artifact=artifact, experiment_id=packet["experiment_id"]
        )
    return (panel[3], single[3]), dict(
        arms=arms,
        instrument=p["request"]["instrument_id"],
        strategy="ma_crossover.v1",
        selection_commit=p["identity"]["fields"]["git_sha"],
        selection_utc=p["request"]["times"]["first_search"],
        previous_window_last_close_utc=next(
            r["period_end"] for r in packets[0]["runs"] if r["split"] == "full"
        ),
        system_receipts={"panel_selection": panel[5], "single_selection": single[5]},
        terms=panel_prior["body"]["terms"],
    )


def _market(folder, start, end, known):
    grid = pd.date_range(start + pd.Timedelta(minutes=1), end, freq="min")
    if len(grid) != 400 or end != grid[-1] or start != start.floor("min"):
        raise ValueError("WINDOW_REQUIRES_400_FINAL_MINUTES")
    points = {"ohlcv": {}, "mark": {}}
    funding = {}
    manifest = json.loads(folder.safe_path_v1("pages.json").read_bytes())
    for page in manifest:
        name = page["name"]
        role = name.split("_")[0]
        if role not in {"ohlcv", "mark", "funding"}:
            raise ValueError("WINDOW_UNEXPECTED_MARKET_SERIES")
        raw = folder.safe_path_v1(name).read_bytes()
        if (
            hashlib.sha256(raw).hexdigest() != page["sha256"]
            or (page["api"], page["params"]["instId"]) != SERIES[role]
            or not end <= _utc(page["received"]) <= known
            or (role in points and page["params"].get("bar") != "1m")
        ):
            raise ValueError("WINDOW_SOURCE_PAGE_MISMATCH")
        payload = json.loads(raw)
        if payload["code"] != "0":
            raise ValueError("WINDOW_MARKET_RESPONSE_FAILED")
        for row in payload["data"]:
            if role == "funding":
                t = pd.Timestamp(int(row["fundingTime"]), unit="ms", tz="UTC")
                if start <= t <= end:
                    value = float(row["realizedRate"])
                    if t in funding or row["instId"] != SERIES[role][1] or not isfinite(value):
                        raise ValueError("WINDOW_INVALID_FUNDING")
                    funding[t] = value
            else:
                t = pd.Timestamp(int(row[0]), unit="ms", tz="UTC") + pd.Timedelta(minutes=1)
                if t in grid:
                    value = float(row[4])
                    if row[-1] != "1" or t in points[role] or not isfinite(value) or value <= 0:
                        raise ValueError("WINDOW_INVALID_FINAL_CLOSE")
                    points[role][t] = value
    expected = {t for t in pd.date_range(start.normalize(), end, freq="8h") if start <= t <= end}
    if set(funding) != expected or any(set(series) != set(grid) for series in points.values()):
        raise ValueError("WINDOW_MARKET_DATA_INCOMPLETE")
    return (
        pd.DataFrame({"close": points["ohlcv"], "mark_price": points["mark"]}).reindex(grid),
        funding,
        digest_v1(manifest),
    )


def _reproduce(source, lineage, known_at):
    from scripts.ops.independent_learning_economics_v1 import _measure

    study = _workspace(source.study)
    raw_plan = study.safe_path_v1("versuchsplan.json").read_bytes()
    if hashlib.sha256(raw_plan).hexdigest() != source.plan_sha256:
        raise ValueError("WINDOW_PLAN_DIGEST_MISMATCH")
    plan = json.loads(raw_plan)
    report = json.loads(study.safe_path_v1("ergebnis.json").read_bytes())
    start, end, known = map(_utc, (plan["window_open_utc"], plan["last_close_utc"], known_at))
    arms = {role: dict(arm) for role, arm in lineage["arms"].items()}
    expected_variants = {
        str(WINDOW_ROLES[k]): {
            "parameters": v["parameters"],
            "source_artifact": v["source_artifact"],
        }
        for k, v in arms.items()
    }
    source_classes = {
        "final public OKX candle and mark histories with realized funding": "DECLARED_OFFLINE_DATA",
        "TEST_ONLY_SYNTHETIC": "TEST_ONLY_SYNTHETIC",
    }
    if (
        plan.get("source") not in source_classes
        or plan["variants"] != expected_variants
        or plan != report["plan"]
        or plan["instrument"] != lineage["instrument"]
        or plan["commit"] != lineage["selection_commit"]
        or set(report["results"]) != set(expected_variants)
        or plan["terms"] != lineage["terms"]
        or plan["initial_state"] != "FLAT"
        or plan["warmup"] != "from this window only"
        or plan["minute_count"] != 400
        or report["rows"] != 400
        or _utc(plan["selection_utc"]) != _utc(lineage["selection_utc"])
        or _utc(plan["previous_window_last_close_utc"])
        != _utc(lineage["previous_window_last_close_utc"])
        or not _utc(plan["previous_window_last_close_utc"]) < _utc(plan["selection_utc"]) < start
        or not _utc(plan["selection_utc"]) <= _utc(plan["registered_utc"]) < end <= known
        or _utc(plan["first_close_utc"]) != start + pd.Timedelta(minutes=1)
    ):
        raise ValueError("WINDOW_PLAN_OR_MEASUREMENT_MISMATCH")
    folder = EvaluationReceiptArchiveV1(study.safe_path_v1(source.market_directory))
    bars, events, market_digest = _market(folder, start, end, known)
    if report["realized_funding"] != {t.isoformat(): rate for t, rate in events.items()}:
        raise ValueError("WINDOW_FUNDING_MISMATCH")
    terms = lineage["terms"]
    quantity = terms["contracts_when_long"] * terms["eth_per_contract"]
    for role, arm in arms.items():
        target = MACrossoverStrategy(**arm["parameters"]).generate_signals(bars[["close"]])
        metrics, _ = _measure(bars, target, quantity, events, terms)
        original = report["results"][str(WINDOW_ROLES[role])]
        if any(original[key] != val for key, val in metrics.items()):
            raise ValueError("WINDOW_NET_REPLAY_MISMATCH")
        arm.update(metrics)
    differences = window_differences_v1(arms)
    if report["differences_usdt"] != {
        "75": differences["panel_minus_single_usdt"],
        "100": differences["panel_minus_reference_usdt"],
    }:
        raise ValueError("WINDOW_COMPARISON_ROLE_MISMATCH")
    return {
        **lineage,
        "arms": arms,
        "schema_version": WINDOW_SCHEMA,
        "evidence_source_class": source_classes[plan["source"]],
        "claim": WINDOW_CLAIM,
        "authority": "NONE",
        "known_at": known_at,
        "first_close_utc": plan["first_close_utc"],
        "last_close_utc": plan["last_close_utc"],
        "plan_sha256": source.plan_sha256,
        "market_manifest_digest": market_digest,
        "differences": differences,
    }


def attest_window_v1(source):
    if not _workspace(source.study).safe_path_v1("ergebnis.json").is_file():
        raise ValueError("COMPLETED_WINDOW_RESULT_REQUIRED")
    _, lineage = selection_sources_v1(source)
    archive = EvaluationReceiptArchiveV1(_workspace(source.study).safe_path_v1("gvef-window"))
    with archive.lease_v1():
        pointer = archive.safe_path_v1("receipt.json")
        if pointer.exists():
            ident = json.loads(pointer.read_bytes())["receipt_id"]
            body = archive.get_v1(WINDOW_KIND, ident)
            if body != _reproduce(source, lineage, body["known_at"]):
                raise ValueError("WINDOW_ARCHIVE_REPLAY_MISMATCH")
            return ident
        # Record availability only after all original inputs have replayed successfully.
        body = _reproduce(source, lineage, datetime.now(timezone.utc).isoformat())
        body["known_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        ident = archive.append_v1(WINDOW_KIND, body)
        archive.publish_v1(Path("receipt.json"), {"receipt_id": ident})
        return ident


def window_inputs_v1(prior, profile, bars, cfg):
    units, lineage = selection_sources_v1(prior)
    if (
        profile.instrument_id != lineage["instrument"]
        or (profile.strategy_id, profile.strategy_version) != ("ma_crossover", "v1")
        or cfg["economic_evaluation_v1"]["strategy_params"]
        != lineage["arms"]["reference"]["parameters"]
        or bars["bar_interval"].nunique() != 1
        or pd.Timedelta(bars["bar_interval"].iloc[0]) != pd.Timedelta(minutes=1)
    ):
        raise ValueError("WINDOW_CONTINUATION_CONTEXT_MISMATCH")
    if _utc(prior.meta_at) <= _utc(lineage["selection_utc"]) or bars.index.min() <= _utc(
        lineage["previous_window_last_close_utc"]
    ):
        raise ValueError("WINDOW_HISTORY_MUST_PRECEDE_NEXT_RESEARCH")
    if prior.window_receipt_id is None:
        return units, None
    archive = EvaluationReceiptArchiveV1(_workspace(prior.study).safe_path_v1("gvef-window"))
    body = archive.get_v1(WINDOW_KIND, prior.window_receipt_id)
    if (
        body["evidence_source_class"] != profile.evidence_source_class
        or _utc(body["known_at"]) > _utc(prior.meta_at)
        or bars.index.min() - pd.Timedelta(minutes=1) < _utc(body["last_close_utc"])
        or body != _reproduce(prior, lineage, body["known_at"])
    ):
        raise ValueError("WINDOW_CONTINUATION_RECEIPT_MISMATCH")
    return units, {"id": prior.window_receipt_id, "body": body}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    args = parser.parse_args()
    print(attest_window_v1(WindowSourcesV1.model_validate_json(args.sources.read_bytes())))
