"""Read-only scheduler checks for the independent Paper 2 preparation."""

from contextlib import closing
import json
import os
import re
import sqlite3

from .journal import DURATION, Run, require


def slot2_run_id(name):
    """Keep the other receiver namespaces reserved, including case aliases on macOS."""
    if not re.fullmatch(
        r"scheduled-[0-9]+-s[0-9]+|slot3-demo-scheduled-[0-9]+", name, re.ASCII | re.IGNORECASE
    ):
        return None
    match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", name)
    require(match, "SLOT2_OPENING_FOREIGN_SESSION")
    return int(match[1])


def slot2_prepare_deadline(target, config, now, *, extra=False):
    """Read the receiver's original window. Never claim jobs or open another slot's files."""
    run_id = slot2_run_id(target.name)
    if run_id is None:
        require(not extra, "SLOT2_OPENING_NO_REQUEST_BUDGET")
        return
    from .host import SCOPE, preflight

    preflight()
    root = target.parent
    journal = root / "jobs.sqlite"
    require(journal.resolve(strict=True) == journal, "SLOT2_OPENING_JOURNAL")
    with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("SELECT count(*) FROM host").fetchone()[0] == 1, "TEST_HOST_MISMATCH")
        job = db.execute(
            """SELECT jobs.*, runs.source, runs.first_attempt, runs.deadline, host.activated, host.max_age
               FROM jobs JOIN runs ON runs.id=jobs.run CROSS JOIN host
               WHERE jobs.run=? AND jobs.slot=2 AND host.root=?""",
            (run_id, str(root)),
        ).fetchone()
        require(
            job
            and job["state"] == "PREPARING"
            and job["session"] == target.name
            and job["surface"] == "PAPER_EXCHANGE"
            and job["seconds"] == DURATION,
            "SLOT2_OPENING_JOB",
        )
        binding = json.loads(job["binding"])
        source = json.loads(job["source"])
        run = Run(
            job["run"], config["n5_source"]["repository_sha"], source[-1], job["first_attempt"]
        )
        require(
            job["source"] == run.identity()
            and binding["scope"] == SCOPE
            and binding["config"] == config
            and 0 < job["max_age"] <= 86400
            and job["first_attempt"] >= 1
            and job["deadline"] == run.created + job["max_age"]
            and job["activated"] <= run.created <= now < job["deadline"],
            "SLOT2_OPENING_WINDOW_OR_SELECTION",
        )
        if extra:
            # Operator attests that this receiver alone uses this egress for funding.
            # Unmanaged traffic cannot be inferred from N5 uniqueness or a local sleep.
            require(
                os.environ.get("PT_SLOT2_FUNDING_EXCLUSIVE_RECEIVER") == str(root),
                "SLOT2_OPENING_NO_REQUEST_BUDGET",
            )
            conflict = db.execute(
                """SELECT 1 FROM jobs WHERE session<>?
                   AND (state IN ('PREPARING','STARTING','UNCERTAIN')
                        OR (state IN ('RETURNED','BLOCKED','RECONCILED') AND updated>=?))
                   AND (json_extract(binding,'$.config.native_instrument_id') IS NULL
                        OR json_extract(binding,'$.config.native_instrument_id')=?) LIMIT 1""",
                (target.name, now - 2, config["native_instrument_id"]),
            ).fetchone()
            require(not conflict, "SLOT2_OPENING_FUNDING_BUDGET_OCCUPIED")
        return job["deadline"]
