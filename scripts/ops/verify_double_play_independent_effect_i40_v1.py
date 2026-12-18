"""Read the I32 archive and the local receiver inventory. Never reserve or start a run."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from scripts.ops import prepare_double_play_preregistration_v1 as registration
from scripts.ops import verify_registered_reopen_i32_v1 as historical
from src.experiments import double_play_independent_effect_v1 as effect
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed

I32 = "4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2"


def inventory(root):
    root = root.resolve(strict=True)
    path = root / "receiver" / "jobs.sqlite"
    effect.require(path.resolve() == path and path.is_file(), "JOURNAL")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        runs = {str(row[0]): {} for row in db.execute("SELECT id FROM runs ORDER BY id")}
        for run, slot, session, status in db.execute(
            "SELECT run,slot,session,state FROM jobs ORDER BY run,slot"
        ):
            key = str(run)
            effect.require(
                key in runs
                and slot in (1, 2, 4, 5)
                and session == f"scheduled-{run}-s{slot}"
                and str(slot) not in runs[key],
                "SESSION",
            )
            runs[key][str(slot)] = status
        effect.require(all(set(group) == {"1", "2", "4", "5"} for group in runs.values()), "SLOTS")
    return runs


def verify(archive, receiver):
    old = read(historical.verify(archive), I32)
    source = registration.source()
    plan = registration.plan
    draft = plan.draft(plan.REOPEN, source)["body"]
    runs = inventory(receiver)
    prior = set(old["runs"])
    effect.require(
        prior <= set(runs)
        and old["selections"] == len(prior) * 4
        and old["registered_pairs"] == 0
        and draft["order"] is None
        and sorted(draft["protocol"]["unresolved"]) == sorted(old["unresolved"]),
        "INVENTORY",
    )
    unseen = sorted(set(runs) - prior)
    return sealed(
        dict(
            schema=effect.VERSION,
            scope="RECEIVER_INVENTORY_ONLY",
            archive=I32,
            revision=source["revision"],
            source=digest(source),
            sessions=runs,
            unreviewed=unseen,
            status="REQUIRES_ORIGINAL_REGISTRATIONS" if unseen else draft["status"],
            unresolved=old["unresolved"],
            historical_pairs=old["registered_pairs"],
            measurement=None,
            **effect.LIMITS,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("receiver", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.archive, args.receiver), sort_keys=True, allow_nan=False))
