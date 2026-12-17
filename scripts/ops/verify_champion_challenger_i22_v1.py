"""I22. Read pinned research packets and replay the recorded one-pair judgments."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path

from scripts.ops import prepare_double_play_meta_loops_v1 as meta
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.experiments.learning_research_chain_readback_v1 import verify_champion_comparison_v1
from src.experiments.offline_ddo_research_cycle_v1 import (
    NativeResearchExecutionArchiveV1,
    read_research_baseline_v1,
    read_v1,
)


def audit(root):
    history = meta.load(root.resolve(), "12")
    state = Path.home() / ".local/state/peak_trade"
    cases = {}
    judgments = Counter()
    champions = Counter()
    challengers = Counter()
    adjacent = Counter()
    for key, case in history["cases"].items():
        session = case["session"]
        folder = {
            "regular": "scheduled-learning-v1",
            "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
        }[case["origin"]]
        run = state / folder / session / case["case"] / "research/offline-ddo-research" / key
        if run.resolve() != run or not run.is_relative_to(state):
            raise ValueError("I22_PATH")
        bound = read_v1(run / "request.json")
        result = meta.s23.read_result(session, key, case)
        ids = [
            result["first_artifact_id"],
            result["next_artifact_id"],
            result["follow_up"]["artifact_id"],
        ]
        if (
            digest(bound) != case["request"]
            or bound["request"]["learning_evidence_digest"] != key
            or ids != [row["artifact_id"] for row in case["measurements"]]
            or len(set(ids)) != 3
            or result["authority"] != "NONE"
        ):
            raise ValueError("I22_SOURCE")
        baseline = read_research_baseline_v1(run, bound, result)
        champions[baseline.robustness_evidence["aggregate_status"]] += 1
        archive = NativeResearchExecutionArchiveV1(run / "native-archive")
        for row in case["measurements"]:
            artifact = row["artifact_id"]
            executed, receipt = archive._read_packet(artifact)
            unit = executed.next_meta_input
            loop = unit.research_loop_record
            report = verify_champion_comparison_v1(baseline, unit)
            eid = receipt["experiment_id"]
            if (
                artifact in cases
                or eid != row["experiment_id"]
                or receipt["parameters"] != row["parameters"]
                or receipt["productive_apply_authorized"] is not False
                or loop["overall_status"] != row["research_loop_status"]
            ):
                raise ValueError("I22_TRIAL")
            champion = report["champion_experiment_id"]
            a, b = report["scores"][champion], report["scores"][eid]
            judgment = report["research_recommendation"]
            if a != b and math.nextafter(a, b) == b:
                adjacent[judgment] += 1
            judgments[judgment] += 1
            challengers[loop["robustness_evidence"]["aggregate_status"]] += 1
            cases[artifact] = dict(
                source=key,
                champion=champion,
                challenger=eid,
                scores=[a, b],
                original=loop["challenger_report"]["evaluation_identity"],
                replay=report["evaluation_identity"],
                recommendation=judgment,
            )
    if len(cases) != 171 or len(history["cases"]) != 57:
        raise ValueError("I22_INCOMPLETE")
    return sealed(
        dict(
            source=meta.PINS["12"],
            authority="NONE",
            cases=cases,
            comparisons=len(cases),
            judgments=dict(judgments),
            adjacent_floats=dict(adjacent),
            champion_robustness=dict(champions),
            challenger_robustness=dict(challengers),
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive), sort_keys=True, allow_nan=False))
