"""Render a parked macOS LaunchAgent or observe one previously registered ETH window."""

import argparse
import json
from pathlib import Path
import plistlib
import sys
import time
from urllib.error import URLError

import pandas as pd

from src.experiments import eth_swap_shadow_research_v1 as eth
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1

LABEL = "de.peaktrade.eth-shadow-research.v1"


def _now():
    return pd.Timestamp(eth._now())


def _wait_until(target):
    while (remaining := (target - _now()).total_seconds()) > 0:
        time.sleep(min(remaining, 30))


def run_registered(loc):
    workspace, plan, _ = eth._open(loc)
    archive = eth._owner(loc.original_run, loc.root)
    first, last, midnight = eth._check_window(plan)
    agent = eth.EvaluationReceiptArchiveV1(workspace.safe_path_v1("agent"))
    with agent.lease_v1():
        for close in pd.date_range(first, last, freq="min"):
            sample_path = archive.safe_path_v1(Path("observations") / f"{close.value}.json")
            _wait_until(close)
            while not sample_path.exists():
                if _now() >= close + eth.MINUTE:
                    with archive.lease_v1():
                        if sample_path.exists():
                            break
                        status = dict(
                            status="INCOMPLETE",
                            plan=loc.plan_digest,
                            first_missing=close.isoformat(),
                        )
                        publish_v1(agent.safe_path_v1("incomplete.json"), status)
                        return status
                try:
                    eth.observe_minute_v1(loc, expected_close=close)
                except (URLError, TimeoutError, ValueError) as exc:
                    if (
                        isinstance(exc, ValueError)
                        and str(exc)
                        not in {
                            "ETH_SHADOW_FINAL_MINUTE_REQUIRED",
                            "ETH_SHADOW_MINUTE_CHANGED",
                            "ETH_SHADOW_OBSERVATION_TOO_LATE",
                            "ETH_SHADOW_FUNDING_NOT_KNOWN",
                            "ETH_SHADOW_SESSION_RESPONSE_INVALID",
                            "OKX_DATA_REQUIRED",
                        }
                        and not str(exc).startswith("OKX_PUBLIC_GET_FAILED:")
                    ):
                        raise
                    print(f"{close.isoformat()} {exc}", file=sys.stderr, flush=True)
                    time.sleep(0.5)
            sample = read_v1(sample_path)
            eth._check_sample_binding(sample, loc.plan_digest, close)
            for role, raw in sample["responses"].items():
                eth._session_row(role, json.loads(raw), close)

        _wait_until(midnight + 2 * eth.MINUTE)
        eth.capture_v1(loc)
        meta_path = agent.safe_path_v1("meta.json")
        _, gap = eth._verified_gap(loc)
        meta = read_v1(meta_path) if meta_path.exists() else dict(eth.return_to_meta_v1(loc))
        if meta["meta_learning_record"]["input_lineage"]["reality_gap_record_ids"] != [
            gap["reality_gap_record_id"]
        ]:
            raise ValueError("ETH_SHADOW_META_LINEAGE_MISMATCH")
        publish_v1(meta_path, meta)
        return dict(status="COMPLETE", plan=loc.plan_digest, gap=gap["reality_gap_record_id"])


def launchagent(loc):
    eth._open(loc)
    repo = eth.scheduled.ROOT.resolve()
    return dict(
        Label=LABEL,
        ProgramArguments=[
            "/usr/bin/caffeinate",
            "-i",
            str(repo / "scripts/pt"),
            "-B",
            "-m",
            "scripts.ops.eth_shadow_launchagent_v1",
            "run",
            "--original-run",
            str(loc.original_run),
            "--root",
            str(loc.root),
            "--plan-digest",
            loc.plan_digest,
        ],
        WorkingDirectory=str(repo),
        RunAtLoad=True,
        KeepAlive={"SuccessfulExit": False},
        ThrottleInterval=5,
        StandardOutPath=str(loc.root / "agent.stdout.log"),
        StandardErrorPath=str(loc.root / "agent.stderr.log"),
        Umask=0o077,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("render", "run"))
    parser.add_argument("--original-run", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-digest", required=True)
    args = parser.parse_args()
    loc = eth.ShadowResearchArchiveV1(
        args.original_run.resolve(strict=True), args.root.resolve(strict=True), args.plan_digest
    )
    if args.action == "render":
        sys.stdout.buffer.write(plistlib.dumps(launchagent(loc)))
    else:
        print(json.dumps(run_registered(loc)), flush=True)


if __name__ == "__main__":
    main()
