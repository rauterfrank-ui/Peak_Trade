"""Step 21. Read-only replay across the three feedback paths. No automatic dispatch."""

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns
from types import SimpleNamespace

from scripts.ops import prepare_double_play_memory_report_v1 as memory
from scripts.ops import prepare_double_play_portfolio_v1 as previous
from src.experiments import double_play_challenger_v1 as challenger
from src.experiments import double_play_feedback_v1 as study
from src.experiments import scheduled_learning_continuation_v1 as native
from src.experiments.double_play_feedback_v1 import digest, require, sealed

report = previous.previous.report
STEP21 = "3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580"


def _modules(modules):
    return {m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest() for m in modules}


def verify_replay(old, current, anchor):
    require(digest(old) == anchor, "REPORT")
    expected = old
    if anchor == STEP21:
        # The I29 readers rebuild the old SL12 representation in memory.
        # All other module pins, upstream anchors and observed results must match.
        source = old["source"]
        modules = {**source["modules"], **_modules((native, memory))}
        expected = dict(
            old,
            source=dict(
                source, reader=sha256(Path(__file__).read_bytes()).hexdigest(), modules=modules
            ),
        )
    require(digest(expected) == digest(current), "READBACK")


def recover(args, started):
    portfolio = report(args.portfolio, args.trusted_portfolio)
    check = previous.prepare(SimpleNamespace(**{**vars(args), "verify": args.portfolio}))
    require(
        check["status"] == "PORTFOLIO_VERIFIED" and portfolio["portfolio"]["combined"] is None,
        "PORTFOLIO",
    )
    regimes = report(args.regime, args.trusted_regime)
    gaps = report(args.gaps, args.trusted_gaps)
    source = gaps["source"]
    review = report(args.review, source["review"])
    prediction = report(args.forecast, source["forecast"])
    measure = report(args.comparison, source["comparison"])
    archive = previous.previous.load(args.step09, source["archive"])
    saved = json.loads(args.memory.read_bytes())
    require(
        digest(saved["body"]) == saved["sha256"] == source["review_source"]["memory"]
        and review["source"] == source["review_source"]
        and review["created_ns"] < gaps["created_ns"] < started,
        "PIN",
    )
    rebuilt = memory.prepare(args.plan, args.step09, saved["body"]["seal_sha256"], started)
    memory.report.read_report(saved, rebuilt, saved["sha256"])
    return portfolio, regimes, gaps, review, prediction, measure, archive, rebuilt["body"]


def research(name, link, quote, case):
    work, _, _ = memory._sources(name, link)
    chain = memory.read_v1(work / "chain.json")
    result = memory.read_v1(
        work / "offline-ddo-research" / link["research"]["parent"] / "result.json"
    )
    search = result["follow_up"]["search"]
    require(
        digest(chain) == case["chain"]
        and digest(result) == case["result"]
        and search["integrity"]["content_sha256"] == quote["search"] == case["follow_up"]["search"]
        and chain["evaluation"] == case["verdict"]["evaluation"],
        "CHAIN",
    )
    forward = native.forward_test(work) if "optimization_review" in chain else None
    outcome = study.search_return(chain, search, quote, forward)
    return dict(outcome, chain=case["chain"], gvef=chain["evaluation"], meta=chain["meta_bindings"])


def session(
    name, account, regime, gap, review, feedback, prediction, measure, archive, history, cutoff
):
    require(
        all(
            v["session"] == name
            for v in (account, regime, gap, feedback, prediction, measure, archive)
        )
        and gap["claim"] == review["claim"]
        and challenger.learning_input(review, digest(review)) == feedback
        and feedback["trainable"] is False,
        "REVIEW",
    )
    risk = study.coverage(regime, account, cutoff)
    snapshots = {v["decision"]: v for v in risk}
    replay = study.replay(prediction, measure, gap)
    cases = []
    index = {}
    for packed, original, link in zip(gap["cases"], review["cases"], archive["links"], strict=True):
        item = packed["body"]
        key = item["decision"]
        parent = item["parent"]
        case = history["cases"][parent]
        require(
            packed["sha256"] == digest(item)
            and item["case"] == digest(original)
            and key == link["decision"] == original["decision"] == case["closing_decision"]
            and parent == link["research"]["parent"]
            and key in snapshots,
            "ORIGINAL",
        )
        result = replay.pop(key, None)
        paper = item["paper"]
        require((result is None) == (original["status"] == "INADMISSIBLE"), "ELIGIBILITY")
        a, c = (result["A"], result["C"]) if result else (None, {})
        if a:
            require(
                a["read"]["estimate"] == paper["expected"]
                and (a["after"] is None) == (paper["observed"] is None),
                "JOIN",
            )
        quote = item["public_quote"]
        b = research(name, link, quote, case)
        records = []

        def record(source, purpose, known, reason, action):
            records.append(study.intake(index, source, purpose, key, known, cutoff, reason, action))

        observed = a["known"] if a and a["known"] else cutoff
        record(
            packed["sha256"],
            "MISSING" if a and not a["after"] else "ORIGINAL",
            observed,
            paper["status"],
            "RETAIN_VETO" if not a else "READ_ARCHIVE_ONLY" if a["after"] else "CHECK_DATA",
        )
        record(
            quote["source"]["gap_id"],
            "QUOTE",
            datetime.fromisoformat(quote["source"]["received"]).timestamp(),
            quote["source"]["disposition"],
            "WAIT_FOR_INDEPENDENT_BOOKS",
        )
        record(
            b["event"]["sha256"],
            "SEARCH_DECISION",
            datetime.fromisoformat(b["event"]["body"]["at"]).timestamp(),
            quote["decision"],
            b["assessment"]["body"]["status"],
        )
        for control in c.values():
            record(
                control["request"]["sha256"],
                "FEATURE",
                observed,
                control["status"],
                "WAIT_FOR_INDEPENDENT_PAIR",
            )
        cases.append(
            sealed(
                dict(
                    decision=key,
                    original=parent,
                    case=packed["sha256"],
                    quote=quote,
                    gvef_source=digest(original),
                    context=digest(snapshots[key]),
                    status=paper["status"],
                    A=a,
                    B=b,
                    C=c,
                    receipts=records,
                )
            )
        )
    require(not replay and len(index) == sum(len(p["body"]["receipts"]) for p in cases), "COVERAGE")
    return dict(
        session=name,
        review=feedback,
        system=review["gvef"]["system_id"],
        cases=cases,
        context=risk,
        counts=study.summary(cases),
        pending="INDEPENDENT_FOLLOW_UP_NOT_AVAILABLE",
    )


def prepare(args):
    started = time_ns()
    portfolio, regimes, gaps, review, prediction, measure, archive, history = recover(args, started)
    cutoff = gaps["created_ns"] / 10**9
    sessions = []
    for group in zip(
        portfolio["accounts"],
        regimes["sessions"],
        gaps["sessions"],
        review["sessions"],
        review["learning"],
        prediction["sessions"],
        measure["sessions"],
        archive["sessions"],
        strict=True,
    ):
        sessions.append(session(group[0]["session"], *group, history, cutoff))
    ids = [v["body"]["original"] for s in sessions for v in s["cases"]]
    require(len(ids) == len(set(ids)) and set(ids) == set(history["cases"]), "INDEX")
    body = dict(
        schema="double_play_feedback.v1",
        source=dict(
            portfolio=args.trusted_portfolio,
            regime=args.trusted_regime,
            gaps=args.trusted_gaps,
            parents=gaps["source"],
            modules=_modules((study, study.model, study.routes, native, memory)),
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
        ),
        archive_cutoff=cutoff,
        sessions=sessions,
        reconciliation=study.reconcile(sessions, history),
        portfolio=portfolio["portfolio"],
        scope="OFFLINE_READBACK_ONLY",
        independent_improvement=None,
        authority="NONE",
        productive_apply_authorized=False,
        training_allowed=False,
    )
    if args.verify:
        archive = report(args.verify, args.trusted_feedback)
        verify_replay(archive, body, args.trusted_feedback)
        return dict(
            status="FEEDBACK_VERIFIED",
            sha256=args.trusted_feedback,
            replay_sha256=digest(body),
            authority="NONE",
        )
    return sealed(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step06", "step07", "step08", "step09", "comparison", "gaps"):
        parser.add_argument(name, type=Path)
    for name in ("plan", "memory", "forecast", "review", "regime", "portfolio"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("gaps", "regime", "portfolio"):
        parser.add_argument("--trusted-" + name, required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-feedback")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_feedback is None):
        parser.error("verification needs a separate digest")
    print(json.dumps(prepare(args), sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
