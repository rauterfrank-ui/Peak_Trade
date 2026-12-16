"""Step 18. Verify archival SL07 receipts and price matched Paper forecasts offline."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_challenger_v1 as previous
from src.experiments import canonical_reality_gap_store_v1 as sl07
from src.experiments import double_play_reality_gap_v1 as gap
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.double_play_reality_gap_v1 import digest, require

# The GVEF receipt covers all Python sources as they were before this reader existed.
REVIEW_REVISION = "f9e26fde46c865ac880219eb991206894b830591"


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "comparison", "forecast"):
        parser.add_argument(name, type=Path)
    for name in (
        "seal",
        "comparison",
        "forecast",
        "rules",
        "paths",
        "protocol",
        "robustness",
        "review",
    ):
        parser.add_argument("--trusted-" + name, required=True)
    for name in ("rules", "paths", "protocol", "robustness", "memory", "review"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-gaps")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_gaps is None):
        parser.error("verification requires a separately pinned report digest")
    return args


def quote_reader(session):
    def read(link, ref):
        work, _, _ = previous.prior.memory._sources(session, link)
        folder = work / "offline-ddo-research" / link["research"]["parent"] / "gaps"
        require(folder.resolve() == folder and folder.is_dir(), "STORE")
        return sl07.canonical_record_payload(CanonicalRealityGapStoreV1(folder).get(ref))

    return read


def prepare(args, started):
    tree = previous.source_tree_digest_v1()
    prior = previous.prior
    saved = prior.pinned(args.review, args.trusted_review)
    created = prior.pinned(args.verify, args.trusted_gaps)["created_ns"] if args.verify else started
    require(
        saved["schema"] == "double_play_challenger.v1"
        and type(created) is int
        and saved["created_ns"] < created <= started,
        "TIME",
    )
    plan, history, comparison, forecast, paths, proof, trace = previous.parents(
        args, saved["created_ns"]
    )
    source = dict(
        plan=history["plan_id"],
        memory=comparison["report"],
        robustness=args.trusted_robustness,
        tree=prior.memory.source_digest(REVIEW_REVISION),
        reader=sha256(Path(previous.__file__).read_bytes()).hexdigest(),
    )
    require(saved["source"] == source, "SOURCE")
    nine = prior.prior._read(args.step09, comparison["archive"], "schritt09.paper.1")
    timing = plan["rules"]["timing"]
    sessions = []
    for (
        pair,
        registered,
        measure,
        prediction,
        spec,
        account,
        evidence,
        old,
        learning,
        archive,
    ) in zip(
        plan["pairs"],
        history["diagnostic_input"],
        comparison["sessions"],
        forecast["sessions"],
        paths["spec"]["sessions"],
        paths["sessions"],
        proof["sessions"],
        saved["sessions"],
        saved["learning"],
        nine["sessions"],
        strict=True,
    ):
        claim = previous.review.claim_for(
            pair,
            registered,
            trace,
            measure,
            prediction,
            account,
            evidence,
            source,
            timing["primary_seconds"],
        )
        result = previous.review.judge(
            pair,
            claim,
            trace,
            old["gvef"],
            spec,
            measure,
            prediction,
            account,
            evidence,
            history["cases"],
        )
        require(
            digest(result) == digest(old)
            and previous.review.learning_input(result, digest(result)) == learning,
            "REVIEW",
        )
        symbol, points = previous.registration.step10.archive._capture(archive)
        require(symbol == measure["instrument"] and archive["session"] == claim["session"], "BOOKS")
        sessions.append(
            gap.historical(
                result,
                measure,
                prediction,
                archive,
                points,
                history,
                quote_reader(archive["session"]),
                timing,
            )
        )
    cases = [r["body"] for session in sessions for r in session["cases"]]
    require(
        len(cases)
        == len(history["cases"])
        == len({r["public_quote"]["source"]["gap_id"] for r in cases})
        > 0
        and {r["parent"] for r in cases} == set(history["cases"])
        and tree == previous.source_tree_digest_v1(),
        "COVERAGE",
    )
    body = dict(
        schema="double_play_reality_gap.v1",
        source=dict(
            review=args.trusted_review,
            review_revision=REVIEW_REVISION,
            review_source=source,
            archive=comparison["archive"],
            comparison=args.trusted_comparison,
            forecast=args.trusted_forecast,
            tree=tree,
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
        ),
        created_ns=created,
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
    )
    if args.verify:
        require(digest(body) == args.trusted_gaps, "READBACK")
        return dict(status="GAPS_VERIFIED", sha256=args.trusted_gaps, authority="NONE")
    return gap.sealed(body)


def main():
    print(
        json.dumps(
            prepare(arguments(), time_ns()), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )


if __name__ == "__main__":
    main()
