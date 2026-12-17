"""Audit step 23 on pinned archives. No registration or research execution."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops.prepare_double_play_offline_cycle_v1 import preflight
from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_meta_questions_v1 as study
from src.experiments.double_play_meta_questions_v1 import digest, require, sealed
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.canonical_advanced_search_v1 import validate_canonical_advanced_search_v1
from src.experiments.scheduled_core_learning_v1 import _utc
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256


def read_result(session, key, case):
    base = Path.home() / ".local/state/peak_trade"
    folder = {
        "regular": base / "scheduled-learning-v1",
        "historical-recovery": base / "scheduled-paper5-recovery-v1" / session.split("-")[1],
    }[case["origin"]]
    path = folder / session / case["case"] / "research/offline-ddo-research" / key / "result.json"
    require(
        path == path.resolve() and path.is_relative_to(base) and case["session"] == session, "PATH"
    )
    result = read_v1(path)
    require(digest(result) == case["result"] and result["authority"] == "NONE", "RESULT")
    return result


def check_content(packet):
    require(
        packet["content_digest"]
        == compute_content_sha256({k: v for k, v in packet.items() if k != "content_digest"})
        and packet["productive_apply_authorized"] is False,
        "BINDING",
    )


def stages(b, case, result):
    follow = result["follow_up"]
    searches = [result["first_search"], result["next_search"], follow["search"]]
    labels = ("FIRST", "NEXT", "FOLLOW_UP")
    native = b["native"] == "REPLAYED"
    require(len(b["searches"]) == (len(labels) if native else 0) and len(b["meta"]) == 2, "ROUTE")
    rows = []
    for i, (name, search, measurement) in enumerate(
        zip(labels, searches, case["measurements"], strict=True)
    ):
        validate_canonical_advanced_search_v1(search)
        chosen = [c for c in search["candidates"] if c["status"] == "PROPOSED"]
        require(
            len(chosen) == 1
            and chosen[0]["experiment_id"] == measurement["experiment_id"]
            and search["budget"] == b["budget"]
            and search["seed"] == b["seed"],
            "CHOICE",
        )
        record = None
        proposals = []
        if i:
            feedback = (result if i == 1 else follow)["meta_feedback"]
            check_content(feedback)
            binding = feedback["meta_input_binding"]
            check_content(binding)
            m = binding["meta_learning_record"]
            record = study.questions(m)
            proposals = [p["proposal_id"] for p in record["proposals"]]
            ref = b["meta"][i - 1]
            require(
                feedback["next_search_record"] == search
                and feedback["experiment_execution_performed"] is False
                and binding["research_execution_performed"] is False
                and _utc(m["created_at"]) <= _utc(search["created_at"])
                and ref["meta_learning_identity"] == record["identity"]
                and sorted(ref["experiment_ids"]) == sorted(m["input_lineage"]["experiment_ids"])
                and ref["research_proposal_ids"] == proposals
                and search["input_lineage"]["meta_learning_identity"]
                == (record["identity"] if proposals else None),
                "META",
            )
        stage = b["searches"][i] if native else None
        if stage:
            require(
                stage["stage"] == name
                and stage["actual"]["experiment_id"] == measurement["experiment_id"]
                and stage["measured_artifact"] == measurement["artifact_id"]
                and stage["proposals"] == proposals
                and stage["meta_id"] == (record and record["identity"]),
                "REPLAY",
            )
        control = stage["without_meta"]["experiment_id"] if stage and i else None
        changed = control != measurement["experiment_id"] if control else None
        require(not stage or changed is stage["selection_changed_by_meta"], "CONTROL")
        rows.append(
            dict(
                stage=name,
                search=digest(search),
                time=search["created_at"],
                seed=search["seed"],
                budget=search["budget"],
                method=search["search_method"],
                measurement=measurement,
                meta=record,
                control=control,
                changed=changed,
                hint="NO_BASELINE_META" if not i else "NO_HINT" if not proposals else "HINT",
                added=measurement["experiment_id"] if changed else None,
                removed=control if changed else None,
                benefit=None,
            )
        )
    return rows


def audit(memory, body, gate, feedback_pin, gate_pin):
    require(
        digest(gate) == gate_pin == preflight(body, feedback_pin)["sha256"]
        and gate["status"] == "BLOCKED_PENDING_INDEPENDENT_18_21"
        and gate["jobs_started"] == 0
        and digest(memory) == body["source"]["parents"]["review_source"]["memory"],
        "PARENTS",
    )
    cases = []
    totals = Counter()
    for s in body["sessions"]:
        prior = {}
        for packet in s["cases"]:
            r = packet["body"]
            key = r["original"]
            case = memory["cases"][key]
            b = r["B"]
            require(
                case["chain"] == b["chain"]
                and case["closing_decision"] == r["decision"]
                and b["new_market_samples"] == 0
                and b["authority"] == "NONE",
                "CASE",
            )
            steps = stages(b, case, read_result(s["session"], key, case))
            features = {
                arm: study.feature(pair, r["decision"], prior) for arm, pair in r["C"].items()
            }
            for stage in steps:
                totals[stage["measurement"]["research_loop_status"]] += 1
                if stage["meta"]:
                    totals.update(q["evidence_status"] for q in stage["meta"]["questions"])
                    totals[stage["hint"]] += 1
                    totals[
                        "NO_CONTROL"
                        if stage["changed"] is None
                        else "CHANGED"
                        if stage["changed"]
                        else "UNCHANGED"
                    ] += 1
            for arm, x in features.items():
                totals[arm + "_" + x["status"]] += 1
                if x["feature_effect"]:
                    totals[arm + "_" + x["feature_effect"]] += 1
            assessment = study.unpack(b["assessment"], b["assessment"]["sha256"])
            require(
                assessment["parent"] == b["event"]["sha256"]
                and not assessment["automatic_retest"]
                and assessment["market_count_change"] == 0,
                "RETEST",
            )
            cases.append(
                dict(
                    original=key,
                    session=s["session"],
                    decision=r["decision"],
                    source=packet["sha256"],
                    data_status=r["status"],
                    B=dict(stages=steps, assessment=assessment, next="WAIT_FOR_NEW_EVIDENCE"),
                    C=features,
                )
            )
    require(len(cases) == len(memory["cases"]), "COVERAGE")
    return sealed(
        dict(
            schema="double_play_sl11_audit.v1",
            feedback=feedback_pin,
            preflight=gate_pin,
            counts=dict(totals),
            cases=cases,
            authority="NONE",
            registration_allowed=False,
            status="WAIT_FOR_INDEPENDENT_EVIDENCE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("memory", "feedback", "preflight"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--trusted-feedback", required=True)
    parser.add_argument("--trusted-preflight", required=True)
    args = parser.parse_args()
    result = audit(
        read_v1(args.memory),
        report(args.feedback, args.trusted_feedback),
        read_v1(args.preflight),
        args.trusted_feedback,
        args.trusted_preflight,
    )
    print(json.dumps(result, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
