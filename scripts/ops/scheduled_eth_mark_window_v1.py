"""Capture one public ETH window and bind its decision-only evidence to SL02 and SL08."""

import argparse
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import canonical_experiment_memory_v1 as sl02
from src.experiments import canonical_regime_aware_evaluation_v1 as sl08
from src.experiments import eth_okx_mark_service_v1 as feed
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

from src.experiments import eth_mark_opening_reference_v1 as opening
from src.experiments import eth_mark_second_forecast_v1 as forecasts
from src.experiments.eth_mark_core_evidence_v1 import core_directory, core_filename, verify_core

SLOTS = ((16, 23), (18, 7))
STRATEGY = "eth_mark_first_entry_decision_replay_v1"


def scheduled_slot(now):
    for hour, minute in SLOTS:
        slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if 0 <= (now - slot).total_seconds() < 180:
            return slot.strftime("eth-mark-%Y%m%dT%H%MZ")
    return None


def identity_for(plan, packet, receipt, provenance):
    if provenance.git_sha != plan["repository_sha"]:
        raise ValueError("research code revision differs from capture plan")
    # Bind the whole clean source tree as well as the effective runtime config.
    # This first-entry replay measures decisions only and applies no fills or charges.
    tree = subprocess.check_output(
        ["git", "-C", str(feed.REPO), "rev-parse", "HEAD^{tree}"], text=True
    ).strip()
    policy = dict(tree=tree, config=receipt["config_digest"], runner=STRATEGY)
    components = {
        field + "_digest": digest_v1(dict(component=field, implementation=policy))
        for field in (
            "feature_pipeline",
            "risk_policy",
            "market_context_contract",
            "bull_bear_logic",
            "state_switch_logic",
            "survival_logic",
            "suitability_logic",
            "double_play_logic",
            "entry_position_exit_logic",
        )
    }
    for model in ("fee", "slippage", "funding"):
        components[model + "_model_digest"] = digest_v1(
            dict(model=model, accounting="no_fills_or_cashflows")
        )
    return sl02.canonical_record_payload(
        sl01.build_canonical_experiment_identity_v1(
            sl01.CanonicalExperimentIdentityRequestV1(
                git_sha=provenance.git_sha,
                working_tree_status=provenance.working_tree_status,
                dirty_paths_digest=provenance.dirty_paths_digest,
                strategy_identity=STRATEGY,
                strategy_params=dict(
                    acquisition_plan=digest_v1(plan), decision_config=receipt["config_digest"]
                ),
                dataset_digest=digest_v1(packet),
                split_policy_digest=digest_v1("single_bounded_observation_window"),
                portfolio_digest=digest_v1(
                    dict(instrument=feed.INSTRUMENT, start="flat", accounting="offline")
                ),
                seed=0,
                environment=dict(
                    python_implementation=platform.python_implementation(),
                    python_version=platform.python_version(),
                ),
                **components,
            )
        )
    )


def handoff(base, plan, provenance):
    root = base / digest_v1(plan["experiment_id"])
    if read_v1(root / "plan.json") != plan:
        raise ValueError("wrong acquisition plan")
    attempt = read_v1(root / "selected.json")["attempt"]
    packet = feed.verified_packet(root, plan, attempt)
    receipt = read_v1(root / "receipt.json")
    if receipt["experiment_id"] != plan["experiment_id"] or receipt["source_digest"] != digest_v1(
        packet
    ):
        raise ValueError("wrong experiment or packet in entry receipt")
    rows = receipt["decisions"]
    if not 0 < len(rows) <= len(packet["events"]):
        raise ValueError("inconsistent decision sequence")
    for row, event in zip(rows, packet["events"]):
        if (
            row["observation_digest"] != digest_v1(event)
            or row["received"] != event["mark_acquired_at_utc"]
        ):
            raise ValueError("decision and original market observation differ")
    identity = identity_for(plan, packet, receipt, provenance)
    eid = sl02.derive_experiment_id_v1(identity["identity_digest"])

    def artifact(name, body):
        return dict(
            kind="STORE_RELATIVE", ref=str((root / name).relative_to(base)), digest=digest_v1(body)
        )

    refs = [
        artifact("receipt.json", receipt),
        artifact("anchors/" + attempt + ".json", packet["source_anchor"]),
    ]
    if "forecast_rule" in plan:
        found, _ = forecasts.checked_forecasts(root, plan, attempt)
        for path, body, seal_path, seal in found.values():
            refs.extend([artifact(path, body), artifact(seal_path, seal)])
    expected_core = {}
    for ordinal, row in enumerate(rows):
        if row["decision_id"] is None:
            continue
        rel = (
            (core_directory(root, receipt) / core_filename(row["decision_id"]))
            .relative_to(base)
            .as_posix()
        )
        if rel in expected_core:
            raise ValueError("duplicate Core decision ID")
        body = read_v1(base / rel)
        if digest_v1(body) != row["core_digest"]:
            raise ValueError("Core evidence differs from replay receipt")
        verify_core(
            body,
            row,
            packet["events"][ordinal],
            plan["experiment_id"],
            receipt["source_digest"],
            ordinal,
        )
        expected_core[rel] = ordinal
        refs.append(dict(kind="STORE_RELATIVE", ref=rel, digest=row["core_digest"]))
    store = CanonicalExperimentMemoryStoreV1(base / "sl02")
    regime_results = {}
    opening_status = None
    opening_name = f"sl02/sl08/{eid}/high-vol.json"
    if "opening_reference" in plan:
        obs, opening_status = opening.observation(root, plan, rows[0]["received"])
        if obs is not None:
            body = dict(
                experiment_id=eid,
                hypothesis_id=STRATEGY,
                instrument=feed.INSTRUMENT,
                source_class=opening.SOURCE,
                decision_as_of=obs["decision_as_of"],
                observation=obs,
                plan_digest=digest_v1(plan),
            )
            publish_v1(base / opening_name, body)
            refs.append(dict(kind="STORE_RELATIVE", ref=opening_name, digest=digest_v1(body)))
            regime_results["start_high_vol"] = 1
    when = (
        store.get(eid)["created_at"]
        if store.exists(eid)
        else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    bound_refs = {
        key + "_ref": dict(kind="IDENTITY_DIGEST_BOUND", digest=identity[key + "_digest"])
        for key in ("cost_model", "dataset", "risk_policy", "portfolio")
    }
    record = sl02.build_canonical_experiment_memory_record_v1(
        sl02.CanonicalExperimentMemoryRecordRequestV1(
            experiment_identity=identity,
            experiment_id=eid,
            hypothesis_id=STRATEGY,
            hypothesis_fingerprint=digest_v1(dict(strategy=STRATEGY, plan=plan)),
            parent_experiment=None,
            strategy_family="mark_first_entry",
            candidate_role="RESEARCH",
            metrics={},
            robustness_results={},
            regime_results=regime_results,
            comparison_status="NOT_COMPARED",
            disposition="RESEARCH_ONLY",
            rejection_reason=None,
            created_at=when,
            artifacts=refs,
            **bound_refs,
        )
    )
    store.append(record)
    saved = sl02.canonical_record_payload(store.get(eid))
    evidence = [
        dict(kind="EXPERIMENT_RECORD", ref=eid, digest=saved["integrity"]["content_sha256"])
    ]
    for ref in saved["artifacts"]:
        body = read_v1(base / ref["ref"])
        if digest_v1(body) != ref["digest"]:
            raise ValueError("SL02 artifact readback mismatch")
        if ref["ref"] in expected_core:
            ordinal = expected_core.pop(ref["ref"])
            verify_core(
                body,
                rows[ordinal],
                packet["events"][ordinal],
                plan["experiment_id"],
                receipt["source_digest"],
                ordinal,
            )
        evidence.append({k: ref[k] for k in ("kind", "ref", "digest")})
    if expected_core:
        raise ValueError("SL02 missing Core evidence")
    request = sl08.CanonicalRegimeAwareEvaluationRequestV1(
        experiment_identity=saved["experiment_identity"],
        experiment_id=eid,
        created_at=when,
        evidence_refs=evidence,
        mapping_contract=None,
        regime_slices=(),
        core_logic_attribution=(),
        bull_bear_decision_quality=(),
    )
    try:
        sl08.build_canonical_regime_aware_evaluation_v1(request)
    except sl08.MissingRegimeEvaluationInputs as exc:
        intake = dict(
            owner=sl08.SCHEMA_VERSION,
            experiment_id=eid,
            acquisition_id=plan["experiment_id"],
            evidence_refs=evidence,
            decisions=rows,
            missing=list(exc.missing),
            status="INSUFFICIENT_EVIDENCE",
            created_at=when,
        )
    else:
        raise ValueError("unexpected regime evaluation without measured inputs")
    if "forecast_rule" in plan:
        intake["second_signal_forecasts"] = forecasts.evaluate_from_memory(
            base, root, saved, plan, attempt, rows
        )
    if "opening_reference" in plan:
        intake["opening_status"] = opening_status or "HIGH_VOL_AT_START"
        if regime_results:
            intake["opening_reference_digest"] = digest_v1(
                sl08.read_sl08_reference(store, eid, artifact_root=base)
            )
    path = base / "sl08" / eid / "intake.json"
    publish_v1(path, intake)
    if read_v1(path) != intake:
        raise ValueError("SL08 intake readback mismatch")
    if regime_results:
        from scripts.ops.eth_mark_pilot_units_v1 import bind

        unit, proof = bind(base, plan["experiment_id"], plan["repository_sha"])
        opening.publish_meta(base, unit, proof, store)
    return eid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--prepare-opening-for", metavar="eth-mark-YYYYMMDDTHHMMZ")
    args = parser.parse_args()
    window = args.prepare_opening_for or (
        "eth-mark-probe-" + uuid4().hex
        if args.probe
        else scheduled_slot(datetime.now(timezone.utc))
    )
    if window is None:
        return
    provenance = sl01.inspect_code_provenance_v1(feed.REPO)
    if (
        provenance.git_sha != args.revision
        or provenance.working_tree_status != sl01.WORKING_TREE_CLEAN
    ):
        raise ValueError("unexpected research checkout")
    plan = feed.plan_for(window, args.revision, 32)
    plan["forecast_rule"] = dict(forecasts.RULE)
    root = args.root / digest_v1(window)
    if args.prepare_opening_for:
        if scheduled_slot(opening.window_start(plan)) != window:
            raise ValueError("not a scheduled research window")
        opening.prepare(root, plan)
        return
    if (root / "plan.json").exists():
        existing = read_v1(root / "plan.json")
        if "opening_reference" in existing:
            plan["opening_reference"] = existing["opening_reference"]
    feed.run(args.root, plan, 3, archive_core=True)
    print(window, handoff(args.root, plan, provenance))


if __name__ == "__main__":
    main()
