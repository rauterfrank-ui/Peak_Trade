"""Read-only step 22 preflight. Historical evidence can never launch SL10."""

import argparse
import json
from pathlib import Path

from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments.double_play_offline_cycle_v1 import digest, error, require, sealed


def preflight(body, trusted):
    require(
        digest(body) == trusted
        and body["schema"] == "double_play_feedback.v1"
        and body["scope"] == "OFFLINE_READBACK_ONLY"
        and body["authority"] == "NONE"
        and body["training_allowed"] is body["productive_apply_authorized"] is False
        and body["independent_improvement"] is None,
        "SCOPE",
    )
    index = {}
    originals = set()
    sessions = []
    cutoff = body["archive_cutoff"]
    for s in body["sessions"]:
        require(
            s["pending"] == "INDEPENDENT_FOLLOW_UP_NOT_AVAILABLE"
            and s["counts"] == feedback.summary(s["cases"])
            and s["cases"],
            "SESSION",
        )
        rows = []
        receipts = [item[k] for item in s["context"] for k in ("risk", "portfolio")]
        for packet in s["cases"]:
            r = packet["body"]
            require(digest(r) == packet["sha256"] and r["original"] not in originals, "ORIGINAL")
            originals.add(r["original"])
            receipts.extend(r["receipts"])
            a = r["A"]
            estimate = a["read"]["estimate"] if a else None
            net = a["measured_net"] if a else None
            known = a["known"] if a else None
            require(
                (net is None) == (known is None)
                and (known is None or 0 < a["observed"] < known <= cutoff),
                "TIME",
            )
            score = error(estimate, net) if estimate is not None and net is not None else None
            require((a["score"]["absolute_error"] if a and a["score"] else None) == score, "ERROR")
            rows.append(
                dict(
                    original=r["original"],
                    decision=r["decision"],
                    source=packet["sha256"],
                    status=r["status"],
                    estimate=estimate,
                    net=net,
                    known_seconds=known,
                    observed_seconds=a["observed"] if a else None,
                    absolute_error=score,
                    disposition="CHECKED_ONLY" if score is not None else r["status"],
                )
            )
        for item in receipts:
            event = item["event"]
            receipt, fresh = feedback.receive(
                index,
                event,
                trusted=item["receipt"]["digest"],
                binding=event["binding"],
                cutoff=cutoff,
            )
            require(fresh and receipt == item["receipt"], "RECEIPT")
        sessions.append(
            dict(
                session=s["session"],
                currency=s["review"]["currency"],
                receipts=len(receipts),
                rows=rows,
                scored=sum(row["absolute_error"] is not None for row in rows),
            )
        )
    require(sessions and len({s["session"] for s in sessions}) == len(sessions), "COVERAGE")
    return sealed(
        dict(
            schema="double_play_sl10_preflight.v1",
            feedback=trusted,
            parents=body["source"],
            cutoff_seconds=cutoff,
            sessions=sessions,
            receipts=len(index),
            originals=len(originals),
            scored=sum(s["scored"] for s in sessions),
            status="BLOCKED_PENDING_INDEPENDENT_18_21",
            owner="OFFLINE_RESEARCH",
            next_check="INDEPENDENT_FOLLOW_UP_AND_REVIEW",
            jobs_started=0,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-feedback", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            preflight(report(args.archive, args.trusted_feedback), args.trusted_feedback),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    main()
