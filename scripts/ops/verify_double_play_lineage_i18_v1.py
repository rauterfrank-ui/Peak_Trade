"""I18. Reproduce the pinned Paper decision, learning, experiment and OPT chains offline."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.ops import prepare_double_play_acceptance_v1 as acceptance
from scripts.ops import prepare_double_play_learning_intake_v1 as intake
from scripts.ops import prepare_double_play_meta_loops_v1 as meta
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed


def require(condition, reason):
    if not condition:
        raise ValueError("I18_" + reason)


def _searches(case, search, trials):
    """Match measured artifacts to actual choices, retaining controls separately."""
    used = {}
    for stage, measurement, step in zip(
        ("FIRST", "NEXT", "FOLLOW_UP"), case["measurements"], search["steps"], strict=True
    ):
        eid = measurement["experiment_id"]
        artifact = measurement["artifact_id"]
        require(
            step["stage"] == stage
            and step["archive"] == used
            and step["measurement"] == measurement
            and step["actual"] == eid
            and eid not in used
            and artifact not in used.values(),
            "CHOICE",
        )
        trial = trials[eid]
        require(
            trial["record"]["experiment_id"] == eid
            and trial["artifact"] == artifact
            and trial["loop_status"] == measurement["research_loop_status"]
            and trial["region"] == measurement["parameters"],
            "MEASUREMENT",
        )
        if stage == "FIRST":
            require(
                step["source"] == "FIRST" and step["control"] is step["changed"] is None, "FIRST"
            )
        else:
            require(
                step["source"] in ("NATIVE", "RECONSTRUCTED")
                and step["meta"]
                and step["control"]
                and step["changed"] is (step["control"] != eid)
                and step["additional_benefit"] is None,
                "CONTROL",
            )
        used[eid] = artifact
    return used


def _case(parent, case, search, packet, rows, trials):
    def item(kind, key, expected=None):
        row = rows[digest([kind, key])]
        require(expected is None or row["parent"] == expected, "PARENT")
        return row["value"]

    original = item("REGULAR_A", parent)
    b = original["binding"]
    measurement = b["measurement"]
    feedback = packet["body"]
    gap = item("GAP_REVIEW", feedback["quote"]["source"]["gap_id"], parent)
    costs = item("ORIGINAL_B", b["source_digest"], parent)
    require(
        parent == search["original"] == feedback["original"] == original["parent"]
        and case["session"] == search["session"] == b["session"]
        and case["entry"] == measurement["opening_decision"] == b["decision"]
        and case["closing_decision"]
        == measurement["closing_decision"]
        == search["decision"]
        == feedback["decision"]
        == gap["decision"]
        and case["episode"] == measurement["episode"] == costs["cash"]["episode"]
        and case["chain"] == original["chain"] == feedback["B"]["chain"] == gap["chain"]
        and gap["loop_feedback"] == packet["sha256"]
        and all(case[k] == gap[k] == search[k] for k in ("request", "result"))
        and case["verdict"] == gap["verdict"]
        and case["core"] == gap["core"],
        "DECISION",
    )
    core = case["core"]["experiment_id"]
    measured = _searches(case, search, trials)
    for eid in [core, *measured]:
        require(item("EXPERIMENT", eid, parent) == trials[eid], "EXPERIMENT")
    require(trials[core]["artifact"] == original["observation"], "CORE")
    previous, alternative = case["measurements"][1:]
    assessment = read(gap["assessment"], gap["assessment"]["sha256"])
    failures = gap["quote"]["source"]["failure_ids"]
    require(
        assessment == search["assessment"] == feedback["B"]["assessment"]["body"]
        and assessment["parent"] == gap["search"]["sha256"]
        and gap["quote"]["experiment"] == previous
        and gap["next_trial"] == alternative
        and assessment["retained_artifact"] == previous["artifact_id"]
        and assessment["alternative"] == alternative["artifact_id"]
        and assessment["rejection_count"] == len(failures)
        and assessment["automatic_retest"] is False
        and assessment["forecast_update"] is None
        and assessment["market_count_change"] == 0,
        "RETURN",
    )
    for fid in failures:
        item("FAILURE", fid, previous["experiment_id"])
    receipts = []
    for event in feedback["receipts"]:
        ref = event["receipt"]
        require(item("FEEDBACK", ref["key"], ref["digest"]) == event, "RECEIPT")
        receipts.append(ref)
    return dict(
        session=b["session"],
        slot=b["slot"],
        instrument=b["native"],
        origin=case["origin"],
        entry=case["entry"],
        closing_decision=case["closing_decision"],
        episode=case["episode"],
        decision_at=measurement["decision_at"],
        observed_at=b["observed_at"],
        known_at=b["known_at"],
        completed=original["completed"],
        ddo=original["ddo"],
        learning_state=original["state"],
        optimization=original["optimization"],
        economics=costs["cash"],
        transfer=costs["projection"]["status"],
        core=case["core"],
        chain=case["chain"],
        request=case["request"],
        result=case["result"],
        gvef=case["verdict"],
        steps=search["steps"],
        failures=failures,
        assessment=assessment,
        notice_changes_selection=feedback["B"]["notice_changes_selection"],
        receipts=receipts,
    )


def trace(data, snapshot, searches):
    history = data["12"]
    rows = snapshot["batch"]["body"]["rows"]
    feedback = {}
    for session in data["21"]["sessions"]:
        for packet in session["cases"]:
            key = packet["body"]["original"]
            require(key not in feedback, "REUSED_FEEDBACK")
            feedback[key] = packet
    cases = {}
    for search in searches["cases"]:
        key = search["original"]
        require(key not in cases and key in feedback and key in history["cases"], "ORIGINAL")
        cases[key] = _case(
            key, history["cases"][key], search, feedback[key], rows, history["historical_trials"]
        )
    require(cases.keys() == feedback.keys() == history["cases"].keys() and cases, "COVERAGE")
    steps = [step for case in cases.values() for step in case["steps"]]
    experiments = [s["actual"] for s in steps] + [
        c["core"]["experiment_id"] for c in cases.values()
    ]
    failures = [fid for c in cases.values() for fid in c["failures"]]
    require(
        len(set(experiments)) == len(experiments)
        and set(experiments) == history["historical_trials"].keys()
        and set(experiments).isdisjoint(history["registrations"])
        and len(set(failures)) == len(failures)
        and set(failures) == history["failures"].keys(),
        "INVENTORY",
    )
    events = defaultdict(list)
    for event in rows.values():
        if event["kind"] == "PROCESS_EVENT":
            require(event["value"] == history["events"][event["key"]], "EVENT")
            events[event["parent"]].append(event["key"])
    require(
        set(events) <= set(cases) | set(experiments)
        and sum(map(len, events.values())) == len(history["events"]),
        "EVENT_PARENT",
    )
    return dict(
        cases=cases,
        events=dict(events),
        planned_only=sorted(history["registrations"]),
        receipt=snapshot["receipt"]["sha256"],
        counts=snapshot["receipt"]["body"]["counts"],
        controls=dict(Counter(step["source"] for step in steps)),
        changed_by_meta=sum(step["changed"] is True for step in steps),
        changed_by_notice=sum(c["notice_changes_selection"] is True for c in cases.values()),
        independent_improvement=None,
        training_allowed=False,
        authority="NONE",
        productive_apply_authorized=False,
    )


def verify(root):
    def pinned(key):
        (path,) = root.glob(key + "-*.json.gz")
        return read(acceptance.unpack(acceptance.checked(path)), acceptance.PINS[key])

    snapshot = pinned("I08")
    archived = pinned("I11")
    data = {name: meta.load(root, name) for name in ("12", "21", "22", "23")}
    require(
        intake.intake._receipt(snapshot, snapshot["batch"]["sha256"]) == snapshot["receipt"], "ACK"
    )
    read(
        meta.s23.audit(data["12"], data["21"], data["22"], meta.PINS["21"], meta.PINS["22"]),
        meta.PINS["23"],
    )
    searches = meta.searches(data)
    require(digest(searches) == digest(archived["B"]), "OPT")
    result = trace(data, snapshot, searches)
    # Rebuild ledger, native measurements, failures, dispatch history and
    # receipts from the original sources. No cached-only fallback.
    require(digest(intake.prepare(root)) == digest(snapshot["batch"]), "INTAKE")
    return sealed(
        dict(
            result,
            sources={
                **{k: meta.PINS[k] for k in data},
                **{k: acceptance.PINS[k] for k in ("I08", "I11")},
            },
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(verify(parser.parse_args().archive), sort_keys=True, allow_nan=False))
