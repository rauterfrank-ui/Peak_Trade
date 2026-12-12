"""Late binding of a scheduled ETH market-input delivery to a preregistered source rule."""

import re
import subprocess
from pathlib import Path

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1

WORKFLOW = ".github/workflows/scheduled-offline-research.yml"
FILES = (
    WORKFLOW,
    "scripts/ops/scheduled_research_market_data_v1.py",
    "scripts/ops/ingest_okx_futures_public_market_data_canonical_dataset_staging_v1.py",
    "uv.lock",
    "scripts/pt",
)
ROOT = Path(__file__).resolve().parents[2]


def producer_files(revision):
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("ETH_GITHUB_DAILY_REVISION")
    lines = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-tree", "-r", revision, "--", *FILES], text=True
    ).splitlines()
    result = {}
    for line in lines:
        entry, path = line.split("\t", 1)
        mode, kind, oid = entry.split()
        if kind == "blob" and mode in ("100644", "100755"):
            result[path] = entry
    if set(result) != set(FILES):
        raise ValueError("ETH_GITHUB_DAILY_PRODUCER_FILES")
    return result


def selection_rule(revision, day):
    return dict(
        schema="eth_daily_source_rule.v1",
        day=day,
        branch="main",
        event="schedule",
        attempt=1,
        workflow=WORKFLOW,
        producer_files=producer_files(revision),
    )


def candidate(binding, metadata, listing):
    run = metadata["run"]
    rule = binding["daily_rule"]
    ids = [row["id"] for row in listing["workflow_runs"]]
    if not (
        listing["total_count"] == 1
        and ids == [run["id"]]
        and run["created_at"][:10] == rule["day"]
        and run["event"] == rule["event"]
        and run["head_branch"] == rule["branch"]
        and run["path"] == rule["workflow"]
        and run["run_attempt"] == rule["attempt"]
        and producer_files(run["head_sha"]) == rule["producer_files"]
    ):
        raise ValueError("ETH_GITHUB_DAILY_RULE_MISMATCH")
    return dict(
        schema="eth_daily_run_receipt.v1",
        github_plan=digest_v1(binding),
        plan=binding["eth_plan"],
        repository=binding["repository"],
        run=run["id"],
        attempt=run["run_attempt"],
        workflow=run["path"],
        branch=run["head_branch"],
        event=run["event"],
        revision=run["head_sha"],
        created_at=run["created_at"],
        artifact={k: metadata["artifact"][k] for k in ("id", "digest", "name")},
    )


def read_revision(binding, pair, owner):
    if "daily_rule" not in binding:
        return binding["daily_revision"]
    receipt = read_v1(owner.safe_path_v1("daily-receipt.json"))
    if not (
        digest_v1(receipt) == pair.get("daily_receipt")
        and receipt["github_plan"] == digest_v1(binding)
        and receipt["plan"] == pair["plan"]
        and receipt["run"] == pair["daily_run"]
        and receipt["artifact"] == pair["artifacts"]["daily"]
    ):
        raise ValueError("ETH_GITHUB_DAILY_RECEIPT_MISMATCH")
    return receipt["revision"]
