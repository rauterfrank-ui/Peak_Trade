"""I27. Replay archived SL11 inputs and isolate Meta from measured-experiment exclusion."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops import prepare_double_play_meta_loops_v1 as prior
from scripts.ops import verify_offline_research_loop_i26_v1 as loop
from src.experiments.canonical_meta_learning_v1 import CANONICAL_QUESTIONS
from src.experiments.double_play_comparison_lock_v1 import digest, sealed

I26 = "1d6d91333c8c6eafc889f94a9764b338b21ab01adf155be76d1520f7cbde004f"


def audit(root):
    evidence = loop.audit(root)
    if evidence["sha256"] != I26:
        raise ValueError("I27_SOURCE")
    data = {k: prior.load(root, k) for k in ("12", "23")}
    replay = prior.searches(data)
    questions = {key: Counter() for key in CANONICAL_QUESTIONS}
    for original, case in zip(data["23"]["cases"], replay["cases"], strict=True):
        if original["original"] != case["original"] or len(case["steps"]) != 3:
            raise ValueError("I27_CASE")
        for i, (stage, step) in enumerate(zip(original["B"]["stages"], case["steps"], strict=True)):
            report = stage["meta"]
            if not i:
                if report or step["meta"] or step["archive"]:
                    raise ValueError("I27_BASELINE")
                continue
            if (
                report["identity"] != step["meta"]
                or len(step["archive"]) != i
                or report["proposals"]
                or step["proposals"]
                or step["status"] != "NO_HINT"
                or step["changed"] is not False
                or step["control"] != step["actual"]
                or tuple(q["question_id"] for q in report["questions"]) != CANONICAL_QUESTIONS
            ):
                raise ValueError("I27_HANDOFF")
            for q in report["questions"]:
                if (
                    q["findings"]
                    or q["research_proposals"]
                    or q["causal_claim"] is not False
                    or q["evidence_status"] not in ("INSUFFICIENT_SAMPLE", "INSUFFICIENT_EVIDENCE")
                ):
                    raise ValueError("I27_QUESTION")
                questions[q["question_id"]][q["evidence_status"]] += 1
    n = evidence["body"]["feedbacks"]
    if any(sum(q.values()) != n for q in questions.values()):
        raise ValueError("I27_COVERAGE")
    return sealed(
        dict(
            authority="NONE",
            source=prior.PINS["23"],
            i26=I26,
            controls_sha256=digest(replay["cases"]),
            controls=replay["counts"],
            archived_questions=questions,
            feedbacks=n,
            changed_by_meta=0,
            changed_by_archive=evidence["body"]["changed_by_archive"],
            additional_benefit=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive.resolve()), sort_keys=True))
