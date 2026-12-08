"""Public ETH minute collector for the scheduled research workflow.

Before the first bar, use verify_eth_github_artifacts_v1 bind --minute-run-id ID
--export PATH and publish the resulting file as run-ID.json in the GitHub release
eth-minute-research-plan-ID. Attach the asset before publishing the release.
The verifier independently retains its original registration in the owner's archive.
"""

import argparse
import json
import os
from pathlib import Path
import time
from urllib.error import URLError

import pandas as pd

from scripts.ops import verify_eth_github_artifacts_v1 as verifier
from src.experiments import eth_swap_shadow_research_v1 as eth
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1


def collect(packet, output, env):
    plan, binding = packet["plan"], packet["binding"]
    first, last, _ = eth._check_window(plan)
    revision = plan["revision"]
    run_id = int(env["GITHUB_RUN_ID"])
    if not (
        env["GITHUB_REPOSITORY"] == binding["repository"] == verifier.REPO
        and env["GITHUB_EVENT_NAME"] == "schedule"
        and env["GITHUB_REF"] == "refs/heads/main"
        and env["GITHUB_WORKFLOW_REF"] == f"{verifier.REPO}/{verifier.MINUTES}@refs/heads/main"
        and env["GITHUB_SHA"] == binding.get("workflow_revision", revision)
        and revision == binding["revision"]
        and env["GITHUB_RUN_ATTEMPT"] == "1"
        and binding["attempt"] == 1
        and run_id == binding["minute_run_id"]
        and run_id > 0
        and binding["minute_workflow"] == verifier.MINUTES
        and binding["daily_workflow"] == verifier.DAILY
        and digest_v1(plan) == binding["eth_plan"]
        and plan["metric"] == eth.METRIC
        and plan["instrument"] == eth.scheduled.source.NATIVE
        and plan["profiles"]["candidate"]["parameters"] == dict(fast_window=20, slow_window=50)
        and plan["profiles"]["reference"]["parameters"] == dict(fast_window=5, slow_window=50)
        and last - first == 149 * eth.MINUTE
    ):
        raise ValueError("ETH_GITHUB_COLLECTOR_BINDING")
    checkout = eth._revision()
    if checkout != revision:
        raise ValueError("ETH_GITHUB_RESEARCH_CHECKOUT")
    if (
        not pd.Timestamp(plan["registered"])
        <= pd.Timestamp(binding["bound_at"])
        <= pd.Timestamp(eth._now())
        < first - eth.MINUTE
    ):
        raise ValueError("ETH_GITHUB_COLLECTOR_START")
    output.mkdir(parents=True, exist_ok=False)
    limiter = eth.scheduled.source.okx.RateLimiter()
    for close in pd.date_range(first, last, freq="min"):
        while (remaining := (close - pd.Timestamp(eth._now())).total_seconds()) > 0:
            time.sleep(min(remaining, 30))
        while True:
            requested = pd.Timestamp(eth._now())
            if not close <= requested < close + eth.MINUTE:
                raise ValueError(f"ETH_GITHUB_MINUTE_MISSED {close.isoformat()}")
            responses = {}
            try:
                for role, (endpoint, instrument) in eth.scheduled.source.SERIES.items():
                    params = {
                        "instId": instrument,
                        "limit": "3",
                        "after": str(close.value // 1_000_000),
                    }
                    if role != "funding":
                        params["bar"] = "1m"
                    raw, _ = eth.scheduled.source.read_page(endpoint, params, limiter)
                    eth._session_row(role, json.loads(raw), close)
                    responses[role] = raw.decode("utf-8")
            except (TimeoutError, URLError):
                time.sleep(0.5)
                continue
            except ValueError as exc:
                if str(exc) not in {
                    "ETH_SHADOW_FINAL_MINUTE_REQUIRED",
                    "ETH_SHADOW_FUNDING_NOT_KNOWN",
                    "ETH_SHADOW_SESSION_RESPONSE_INVALID",
                    "OKX_DATA_REQUIRED",
                } and not str(exc).startswith("OKX_PUBLIC_GET_FAILED:"):
                    raise
                time.sleep(0.5)
                continue
            record = dict(
                plan=binding["eth_plan"],
                close=close.isoformat(),
                requested=requested.isoformat(),
                received=eth._now(),
                responses=responses,
            )
            eth._check_sample_binding(record, binding["eth_plan"], close)
            eth.capture_range_label(plan, output / "observations", first, close, record)
            publish_v1(output / "observations" / f"{close.value}.json", record)
            break
    if "workflow_revision" in binding:
        publish_v1(
            output / "execution.json",
            dict(
                github_plan=digest_v1(binding),
                research_revision=checkout,
                workflow_revision=env["GITHUB_SHA"],
            ),
        )
    return f"eth-minutes-{digest_v1(binding)}-{run_id}-1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(collect(read_v1(args.packet), args.output, os.environ))


if __name__ == "__main__":
    main()
