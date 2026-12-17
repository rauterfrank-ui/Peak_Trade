"""Reconcile the pinned historical lineage. Read-only, JSON stdout."""

import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.ops import prepare_double_play_comparison_lock_v1 as registration
from scripts.ops import prepare_double_play_paper_pair_v1 as paper
from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_challenger_v1 as review
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, require, ROLES


def trace_case(packet, case, meta, replay, index, cutoff):
    item = read(packet, meta["source"])
    require(
        item["gvef_source"] == digest(case)
        and item["original"] == meta["original"]
        and item["decision"] == case["decision"] == meta["decision"],
        "LINEAGE",
    )
    a = item["A"]
    require(
        (a is None) == (case["status"] == "INADMISSIBLE")
        and (replay == dict(A=a, C=item["C"]) if a else replay is None and not item["C"]),
        "REPLAY",
    )
    b = item["B"]
    event = b["event"]
    assessment = feedback.assess_refusal(event, event["sha256"], item["quote"], b["next_trial"])
    require(
        assessment == b["assessment"]
        and assessment["body"] == meta["B"]["assessment"]
        and b["notice_changes_selection"] is False
        and b["opportunity_effect"] is None,
        "SEARCH",
    )
    readers = {}
    for row in item["receipts"]:
        message = row["event"]
        binding = message["binding"]
        receipt, fresh = feedback.receive(
            index, message, trusted=row["receipt"]["digest"], binding=binding, cutoff=cutoff
        )
        require(
            fresh and receipt == row["receipt"] and binding["context"] == case["decision"],
            "DELIVERY",
        )
        if binding["purpose"] == "SEARCH_DECISION":
            require(
                binding["source"] == event["sha256"]
                and row["action"] == assessment["body"]["status"],
                "META",
            )
        readers[receipt["key"]] = dict(owner=receipt["recipient"], action=row["action"])
    require(any(x["owner"] == "SELF_LEARNING_META" for x in readers.values()), "READER")
    return dict(
        decision=case["decision"],
        source=packet["sha256"],
        original=item["original"],
        gvef_case=item["gvef_source"],
        status=case["status"],
        reached=case["reached"],
        actions=case["actions"],
        readers=readers,
        A=a
        and dict(
            previous=a["previous"],
            read=a["read"],
            measured=a["measured_net"],
            known=a["known"],
            observed=a["observed"],
        ),
        B=dict(
            search=event,
            meta=assessment,
            alternative=b["next_trial"],
            selection_changed=False,
            without_notice=b["without_duplicate_notice"],
            opportunity_effect=None,
        ),
        C={arm: digest(row) for arm, row in meta["C"].items()},
    )


def prepare(args):
    history = read(json.loads(args.paper.read_bytes()), args.trusted_paper)
    shadow = read(json.loads(args.shadow.read_bytes()), history["source"])
    gate = read(json.loads(args.lock.read_bytes()), history["lock"])
    args.trusted_seal = gate["seal"]
    args.trusted_shadow = history["source"]
    require(
        paper.prepare(args)["sha256"] == args.trusted_paper and history["registered_pairs"] == 0,
        "PAPER",
    )
    judgment = report(args.review, history["review"])
    plan, trace = registration.recover(args, json.loads(args.plan.read_bytes()), judgment)
    meta = report(args.meta, args.trusted_meta)
    old = report(args.feedback, meta["feedback"])
    gaps = report(args.gaps, old["source"]["gaps"])
    require(
        gaps["source"]["review"] == history["review"] and meta["training_allowed"] is False,
        "SOURCE",
    )
    pending = {q["original"]: q for q in meta["cases"]}
    require(len(pending) == len(meta["cases"]), "DUPLICATE")
    inputs = [
        report(getattr(args, k), history["archives"][k])["sessions"]
        for k in ("forecast", "comparison", "paths")
    ]
    rows = []
    index = {}
    totals = Counter()
    for pair, frozen, result, session, gap, summary, forecast, measure, paths in zip(
        plan["pairs"],
        gate["sessions"],
        judgment["sessions"],
        old["sessions"],
        gaps["sessions"],
        history["sessions"],
        *inputs,
        strict=True,
    ):
        claim = result["claim"]
        require(
            registration.snapshot(plan, pair, result, trace) == frozen
            and session["system"] == result["gvef"]["system_id"]
            and gap["claim"] == claim
            and review.learning_input(result, digest(result)) == session["review"]
            and session["session"] == summary["session"] == claim["session"],
            "GVEF",
        )
        replay = feedback.replay(forecast, measure, gap)
        context = {}
        for point in session["context"]:
            require(point["decision"] not in context, "DUPLICATE_CONTEXT")
            context[point["decision"]] = digest(point)
            for k in ("risk", "portfolio"):
                item = point[k]
                message = item["event"]
                receipt, fresh = feedback.receive(
                    index,
                    message,
                    trusted=item["receipt"]["digest"],
                    binding=message["binding"],
                    cutoff=old["archive_cutoff"],
                )
                require(fresh and receipt == item["receipt"], "CONTEXT_RECEIPT")
        cases = []
        for packet, case in zip(session["cases"], result["cases"], strict=True):
            next_read = pending.pop(packet["body"]["original"])
            require(next_read["session"] == claim["session"], "SESSION")
            row = trace_case(
                packet,
                case,
                next_read,
                replay.pop(case["decision"], None),
                index,
                old["archive_cutoff"],
            )
            require(packet["body"]["context"] == context[row["decision"]], "CONTEXT")
            row["risk_and_portfolio"] = context[row["decision"]]
            cases.append(row)
            totals["cases"] += 1
            totals["refusals"] += row["B"]["meta"]["body"]["rejection_count"]
            if row["A"] and row["A"]["previous"]:
                prev = row["A"]["previous"]
                for k in ("paired", "estimate_changed", "choice_changed"):
                    totals[k] += int(prev[k] is True)
        require(not replay, "REMAINDER")
        arms = {role: paths["paths"][role] for role in ROLES}
        first = next(
            (
                i
                for i, (l, r) in enumerate(
                    zip(arms["baseline"]["events"], arms["candidate"]["events"])
                )
                if l["action"] != r["action"] or l["account"] != r["account"]
            ),
            None,
        )
        follow = (
            {
                role: dict(
                    path=claim["paths"][role],
                    events=[
                        dict(
                            index=e["index"],
                            action=e["action"],
                            cursor=e["cursor"],
                            position=e["account"]["position"],
                            equity=e["account"]["equity"],
                        )
                        for e in arm["events"][first:]
                    ],
                    terminal=arm["terminal"],
                    status=arm["status"],
                )
                for role, arm in arms.items()
            }
            if first is not None
            else {}
        )
        rows.append(
            dict(
                session=claim["session"],
                question=claim["question"],
                currency=claim["currency"],
                horizon=claim["horizon"],
                system=session["system"],
                recipient=session["review"]["recipient"],
                mechanism=result["judgements"]["mechanism"],
                economic=summary["effect"],
                cases=cases,
                first_path_difference=first,
                follow=follow,
            )
        )
    require(not pending, "COVERAGE")
    aborts = []
    for s in shadow["sessions"]:
        prestart = s["status"] == "PRESTART_ABORT"
        require(
            (prestart or (s["verified"] and s["verdict"] == "ABORT"))
            and s["measurement"] is None
            and s["trainable"] is False,
            "ABORT",
        )
        aborts.append(
            dict(
                session=s["session"],
                source=s["source"] if prestart else s["manifest"],
                status_at_source=s["status"],
                role=s["role"],
                reason=s["reason"],
                reader=feedback.OWNERS["MISSING"],
                status="CHECK_DATA",
                measurement=None,
            )
        )
    return sealed(
        dict(
            schema="double_play_history_cycle.v1",
            source=args.trusted_paper,
            meta=args.trusted_meta,
            feedback=meta["feedback"],
            gaps=old["source"]["gaps"],
            sessions=rows,
            counts=dict(totals, readbacks=len(index)),
            missing=aborts,
            status=history["status"],
            independent_confirmation=None,
            training_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in (
        "step07",
        "step08",
        "step09",
        "plan",
        "review",
        "comparison",
        "forecast",
        "paths",
        "gaps",
        "feedback",
        "meta",
        "lock",
        "shadow",
        "paper",
    ):
        parser.add_argument(name, type=Path)
    for name in ("paper", "meta"):
        parser.add_argument("--trusted-" + name, required=True)
    print(
        json.dumps(
            prepare(parser.parse_args()), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    )
