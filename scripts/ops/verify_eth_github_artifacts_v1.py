"""Bind a future ETH research plan and verify two scheduled artifacts without ingesting slot data.

The minute ZIP contains observations/<close_ns>.json (the existing ETH sample envelope).
The daily ZIP is the unmodified market-input export. Offline GitHub API snapshots must
come from a trusted acquisition, with their SHA-256 supplied independently of the ZIPs.

For a separate minute workflow revision, run the transport from that checkout:
scripts/ops/eth_github_research_at_checkout.sh RESEARCH_CHECKOUT verifier
    --original-run ORIGINAL --root PLAN_DIR --plan-digest DIGEST
    handoff --workflow-revision FULL_WORKFLOW_SHA --daily-receipt
The research checkout must match the registration. Pin the expected workflow SHA
before handing off. With --daily-receipt the registration pins the UTC day and the
market-input producer files at the research commit. Verification needs the daily
run commit in the local Git object database and exactly one matching scheduled
run. Trusted offline snapshots must include the same GitHub workflow-runs listing
as daily_candidates. The verifier seals daily-receipt.json and references its
digest from the artifact pair through the SL07/SL11 readback. For fixed-SHA
registrations use --daily-revision instead; their archived format is unchanged.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import zipfile

import pandas as pd

from src.experiments import eth_github_daily_receipt_v1 as daily_receipt
from src.experiments import eth_swap_shadow_research_v1 as eth
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

REPO = "rauterfrank-ui/Peak_Trade"
MINUTES = ".github/workflows/scheduled-eth-research-minutes.yml"
DAILY = ".github/workflows/scheduled-offline-research.yml"


def check_run(plan, run, minute_run_id, workflow_revision=None):
    if not (
        run["id"] == minute_run_id
        and run["repository"]["full_name"] == REPO == run["head_repository"]["full_name"]
        and run["path"] == MINUTES
        and run["event"] == "schedule"
        and run["head_branch"] == "main"
        and run["run_attempt"] == 1
    ):
        raise ValueError("ETH_GITHUB_RUN_ORIGIN")
    expected = plan["revision"] if workflow_revision is None else workflow_revision
    if not re.fullmatch(r"[a-f0-9]{40}", expected) or run["head_sha"] != expected:
        raise ValueError("ETH_GITHUB_RUN_REVISION")
    if run["status"] not in {"queued", "in_progress"} or run["conclusion"] is not None:
        raise ValueError("ETH_GITHUB_RUN_INACTIVE")
    first, _, _ = eth._check_window(plan)
    if not (
        pd.Timestamp(plan["registered"])
        <= pd.Timestamp(run["created_at"])
        <= pd.Timestamp(eth._now())
        < first - eth.MINUTE
    ):
        raise ValueError("ETH_GITHUB_PREREGISTRATION_REQUIRED")


def bind(loc, minute_run_id, daily_revision=None, workflow_revision=None, *, separate_daily=False):
    _, plan, _ = eth._open(loc)
    first, last, midnight = eth._check_window(plan)
    if separate_daily and (daily_revision is not None or workflow_revision is None):
        raise ValueError("ETH_GITHUB_DAILY_RECEIPT_REQUIRES_SPLIT_WORKFLOW")
    daily_revision = plan["revision"] if daily_revision is None else daily_revision
    if not re.fullmatch(r"[a-f0-9]{40}", daily_revision):
        raise ValueError("ETH_GITHUB_DAILY_REVISION")
    if minute_run_id <= 0 or last - first != 149 * eth.MINUTE:
        raise ValueError("ETH_GITHUB_PLAN_WINDOW")
    owner = eth._owner(loc.original_run, loc.root)
    with owner.lease_v1():
        path = owner.safe_path_v1("github-plan.json")
        check_run(plan, api(f"runs/{minute_run_id}"), minute_run_id, workflow_revision)
        stamp = read_v1(path)["bound_at"] if path.exists() else eth._now()
        if not pd.Timestamp(plan["registered"]) <= pd.Timestamp(stamp) < first - eth.MINUTE:
            raise ValueError("ETH_GITHUB_PREREGISTRATION_REQUIRED")
        binding = dict(
            eth_plan=loc.plan_digest,
            bound_at=stamp,
            minute_run_id=minute_run_id,
            repository=REPO,
            minute_workflow=MINUTES,
            daily_workflow=DAILY,
            revision=plan["revision"],
            daily_revision=daily_revision,
            attempt=1,
        )
        if separate_daily:
            del binding["daily_revision"]
            binding["daily_rule"] = daily_receipt.selection_rule(
                plan["revision"], midnight.date().isoformat()
            )
        if workflow_revision is not None:
            binding["workflow_revision"] = workflow_revision
        publish_v1(path, binding)
    return digest_v1(binding)


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/{path}"]))


def handoff(loc, daily_revision=None, workflow_revision=None, *, separate_daily=False):
    """Wait for the registered day's schedule and deliver its packet to the collector."""
    _, plan, _ = eth._open(loc)
    first, _, _ = eth._check_window(plan)
    query = (
        f"workflows/{Path(MINUTES).name}/runs?branch=main&event=schedule"
        f"&created={first.date().isoformat()}&per_page=100"
    )
    while pd.Timestamp(eth._now()) < first - eth.MINUTE:
        runs = [
            run
            for run in api(query)["workflow_runs"]
            if pd.Timestamp(run["created_at"]) >= pd.Timestamp(plan["registered"])
        ]
        if len(runs) > 1:
            raise ValueError("ETH_GITHUB_AMBIGUOUS_RUN")
        if runs:
            break
        time.sleep(10)
    else:
        raise ValueError("ETH_GITHUB_PREREGISTRATION_REQUIRED")
    run_id = runs[0]["id"]
    binding_id = bind(loc, run_id, daily_revision, workflow_revision, separate_daily=separate_daily)
    owner = eth._owner(loc.original_run, loc.root)
    binding = read_v1(owner.safe_path_v1("github-plan.json"))
    if digest_v1(binding) != binding_id:
        raise ValueError("ETH_GITHUB_PLAN_BINDING")
    tag = f"eth-minute-research-plan-{run_id}"
    with tempfile.TemporaryDirectory() as tmp:
        asset = Path(tmp) / f"run-{run_id}.json"
        publish_v1(asset, dict(plan=plan, binding=binding))
        # Verify the actual run again immediately before publishing.
        check_run(plan, api(f"runs/{run_id}"), run_id, workflow_revision)
        subprocess.run(
            [
                "gh",
                "release",
                "create",
                tag,
                str(asset),
                "--repo",
                REPO,
                "--target",
                plan["revision"],
                "--title",
                tag,
                "--notes",
                "ETH research plan",
                "--latest=false",
            ],
            check=True,
        )
    return binding_id


def github_metadata(artifact_id):
    artifact = api(f"artifacts/{artifact_id}")
    run = api(f"runs/{int(artifact['workflow_run']['id'])}/attempts/1")
    return dict(artifact=artifact, run=run)


def unpack(blob, metadata, artifact_id, workflow, prefix, revision, dest, expected):
    artifact, run = metadata["artifact"], metadata["run"]
    run_id = run["id"]
    origin = artifact["workflow_run"]
    if not (
        run["repository"]["full_name"] == REPO == run["head_repository"]["full_name"]
        and run["event"] == "schedule"
        and run["head_branch"] == "main"
        and run["path"] == workflow
        and run["head_sha"] == revision
        and run["conclusion"] == "success"
        and run["status"] == "completed"
        and run["run_attempt"] == 1
        and artifact["id"] == artifact_id
        and origin["id"] == run_id
        and origin["head_sha"] == revision
        and origin["repository_id"] == origin["head_repository_id"] == run["repository"]["id"]
        and artifact["name"] == f"{prefix}-{run_id}-1"
        and artifact["digest"] == "sha256:" + hashlib.sha256(blob).hexdigest()
    ):
        raise ValueError("ETH_GITHUB_ARTIFACT_ORIGIN")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        files = [entry for entry in archive.infolist() if not entry.is_dir()]
        names = {entry.filename for entry in files}
        if (
            len(names) != len(files)
            or not names
            or not all(expected(name) for name in names)
            or sum(entry.file_size for entry in files) > 64 * 1024 * 1024
        ):
            raise ValueError("ETH_GITHUB_ARTIFACT_MEMBERS")
        for entry in files:
            path = dest / entry.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(entry))
    return run


def verify(
    loc,
    binding_id,
    metadata,
    minute_id,
    daily_id,
    minute_zip,
    daily_zip,
    *,
    to_meta=False,
    original_pair=None,
):
    if original_pair is not None:
        if not to_meta:
            raise ValueError("ETH_GITHUB_META_REQUIRED")
        loc = eth.GitHubResearchArchiveV1(
            loc.original_run, loc.root, loc.plan_digest, original_pair, eth._revision()
        )
    _, plan, _ = eth._open(loc)
    owner = eth._owner(loc.original_run, loc.root)
    binding = read_v1(owner.safe_path_v1("github-plan.json"))
    if digest_v1(binding) != binding_id or binding["eth_plan"] != loc.plan_digest:
        raise ValueError("ETH_GITHUB_PLAN_BINDING")
    if original_pair is not None:
        sealed = read_v1(owner.safe_path_v1("github-artifact-pair.json"))
        for role, artifact_id, blob in (
            ("minute", minute_id, minute_zip),
            ("daily", daily_id, daily_zip),
        ):
            artifact = sealed["artifacts"][role]
            if (
                artifact["id"] != artifact_id
                or artifact["digest"] != "sha256:" + hashlib.sha256(blob).hexdigest()
            ):
                raise ValueError("ETH_GITHUB_ORIGINAL_ARTIFACT_MISMATCH")
    first, last, midnight = eth._check_window(plan)
    times = pd.date_range(first, last, freq="min")
    names = {f"observations/{close.value}.json" for close in times}
    if "workflow_revision" in binding:
        names.add("execution.json")
    with tempfile.TemporaryDirectory(dir=owner.root) as tmp:
        stage = Path(tmp) / "sources"
        samples = eth.EvaluationReceiptArchiveV1(stage / "samples")
        tape = stage / "daily"
        minute = unpack(
            minute_zip,
            metadata["minute"],
            minute_id,
            MINUTES,
            f"eth-minutes-{binding_id}",
            binding.get("workflow_revision", plan["revision"]),
            samples.root,
            names.__contains__,
        )
        if "workflow_revision" in binding and read_v1(samples.root / "execution.json") != dict(
            github_plan=binding_id,
            research_revision=plan["revision"],
            workflow_revision=minute["head_sha"],
        ):
            raise ValueError("ETH_GITHUB_EXECUTION_BINDING")
        daily = None
        if "daily_rule" in binding:
            if "daily_candidates" not in metadata:
                raise ValueError("ETH_GITHUB_DAILY_CANDIDATES_REQUIRED")
            daily = daily_receipt.candidate(
                binding, metadata["daily"], metadata["daily_candidates"]
            )
        daily_sha = daily["revision"] if daily is not None else binding["daily_revision"]
        day = unpack(
            daily_zip,
            metadata["daily"],
            daily_id,
            DAILY,
            "market-input",
            daily_sha,
            tape,
            re.compile(r"(source|(instrument|ohlcv|mark|index|funding)_p[0-9]{4})\.json").fullmatch,
        )
        if (
            minute["id"] != binding["minute_run_id"]
            or minute["id"] == day["id"]
            or pd.Timestamp(minute["run_started_at"]) > first
            or pd.Timestamp(day["created_at"]).normalize() != midnight
        ):
            raise ValueError("ETH_GITHUB_RUN_WINDOW")
        manifest, _ = eth.scheduled.read_delivery(tape, str(day["id"]), daily_sha)
        if pd.Timestamp(manifest["run_created_at"]) != pd.Timestamp(day["created_at"]):
            raise ValueError("ETH_GITHUB_DELIVERY_CLOCK")
        for role, run in (("minute", minute), ("daily", day)):
            artifact_time = pd.Timestamp(metadata[role]["artifact"]["created_at"])
            finished = pd.Timestamp(run["updated_at"])
            if (
                not pd.Timestamp(run["run_started_at"])
                <= artifact_time
                <= finished
                <= pd.Timestamp(eth._now())
            ):
                raise ValueError("ETH_GITHUB_ARTIFACT_TIME")
            if role == "daily":
                if any(
                    not pd.Timestamp(run["run_started_at"])
                    <= pd.Timestamp(p["requested"])
                    <= pd.Timestamp(p["received"])
                    < artifact_time + pd.Timedelta(seconds=1)
                    for p in manifest["pages"]
                ):
                    raise ValueError("ETH_GITHUB_DELIVERY_CLOCK")
            elif artifact_time < last:
                raise ValueError("ETH_GITHUB_MINUTES_CLOCK")
        # Each archived sample binds the original experiment plan. The ZIP identity
        # binds the prior GitHub registration and the exact collector run separately.
        session = eth._check_session(samples, plan, manifest, tape, first, last)
        last_sample = read_v1(samples.safe_path_v1(f"observations/{last.value}.json"))
        if pd.Timestamp(last_sample["received"]).floor("s") > pd.Timestamp(
            metadata["minute"]["artifact"]["created_at"]
        ):
            raise ValueError("ETH_GITHUB_MINUTES_CLOCK")
        receipt = dict(
            repository=REPO,
            available_after=max(
                pd.Timestamp(run["updated_at"]) for run in (minute, day)
            ).isoformat(),
            plan=loc.plan_digest,
            github_plan=binding_id,
            minutes=len(times),
            session=session,
            day_digest=digest_v1(manifest),
            minute_run=minute["id"],
            daily_run=day["id"],
            artifacts={
                role: {k: metadata[role]["artifact"][k] for k in ("id", "digest", "name")}
                for role in ("minute", "daily")
            },
        )
        with owner.lease_v1():
            if daily is not None:
                path = owner.safe_path_v1("daily-receipt.json")
                existing = read_v1(path) if path.exists() else None
                if original_pair is not None and existing is None:
                    raise ValueError("ETH_GITHUB_ORIGINAL_DAILY_RECEIPT_MISSING")
                known_at = existing["known_at"] if existing is not None else eth._now()
                daily["known_at"] = known_at
                if (
                    not pd.Timestamp(receipt["available_after"])
                    <= pd.Timestamp(known_at)
                    <= pd.Timestamp(eth._now())
                ):
                    raise ValueError("ETH_GITHUB_DAILY_RECEIPT_CLOCK")
                receipt["available_after"] = known_at
                receipt["daily_receipt"] = digest_v1(daily)
                if existing is not None and existing != daily:
                    raise ValueError("ETH_GITHUB_DAILY_RECEIPT_MISMATCH")
                publish_v1(path, daily)
            if original_pair is not None:
                if receipt != sealed:
                    raise ValueError("ETH_GITHUB_ORIGINAL_PAIR_MISMATCH")
            else:
                publish_v1(owner.safe_path_v1("github-artifact-pair.json"), receipt)
            if to_meta:
                dest = owner.safe_path_v1("github-sources") / digest_v1(receipt)
                dest.parent.mkdir(exist_ok=True)
                if not dest.exists():
                    stage.rename(dest)
    if to_meta:
        if original_pair is None:
            loc = eth.GitHubResearchArchiveV1(loc.original_run, loc.root, loc.plan_digest)
        return dict(eth.github_meta_v1(loc))
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-run", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-digest", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    registration = actions.add_parser("bind")
    registration.add_argument("--minute-run-id", type=int, required=True)
    registration.add_argument(
        "--daily-revision", help="Precommitted daily workflow SHA (default: plan revision)"
    )
    registration.add_argument("--export", type=Path, help="Export the registered runner packet")
    delivery = actions.add_parser("handoff", help="Deliver a packet to one scheduled run")
    delivery.add_argument("--daily-revision")
    for action in (registration, delivery):
        action.add_argument(
            "--workflow-revision", help="Expected full scheduled minute workflow SHA"
        )
    check = actions.add_parser("verify")
    check.add_argument(
        "--to-meta",
        action="store_true",
        help="Measure the verified pair and persist its Meta input",
    )
    check.add_argument(
        "--original-pair",
        help="Digest of the registered verifier's archived pair receipt, for separate Meta evaluation",
    )
    check.add_argument("--github-plan", required=True)
    for role in ("minute", "daily"):
        check.add_argument(f"--{role}-id", type=int, required=True)
        check.add_argument(f"--{role}-zip", type=Path, required=True)
    check.add_argument(
        "--metadata",
        type=Path,
        help="Trusted offline snapshot of the two GitHub API responses per role",
    )
    check.add_argument("--metadata-sha256", help="Independent pin for the offline snapshot")
    for action in (registration, delivery):
        action.add_argument(
            "--daily-receipt",
            action="store_true",
            help="Precommit the daily source rule and bind the actual daily run at verification",
        )
    args = parser.parse_args()
    loc = eth.ShadowResearchArchiveV1(
        args.original_run.resolve(), args.root.resolve(), args.plan_digest
    )
    if args.action == "handoff":
        print(
            handoff(
                loc, args.daily_revision, args.workflow_revision, separate_daily=args.daily_receipt
            )
        )
        return
    if args.action == "bind":
        binding_id = bind(
            loc,
            args.minute_run_id,
            args.daily_revision,
            args.workflow_revision,
            separate_daily=args.daily_receipt,
        )
        if args.export:
            owner = eth._owner(loc.original_run, loc.root)
            binding = read_v1(owner.safe_path_v1("github-plan.json"))
            _, plan, _ = eth._open(loc)
            if digest_v1(binding) != binding_id:
                raise ValueError("ETH_GITHUB_PLAN_BINDING")
            publish_v1(args.export, dict(plan=plan, binding=binding))
        print(binding_id)
        return
    if args.metadata or args.metadata_sha256:
        if not (args.metadata and args.metadata_sha256):
            parser.error("offline verification requires metadata and its independent SHA-256")
        raw = args.metadata.read_bytes()
        if hashlib.sha256(raw).hexdigest() != args.metadata_sha256:
            raise ValueError("ETH_GITHUB_METADATA_DIGEST")
        metadata = json.loads(raw)
    else:
        metadata = {
            role: github_metadata(getattr(args, role + "_id")) for role in ("minute", "daily")
        }
        binding = read_v1(eth._owner(loc.original_run, loc.root).safe_path_v1("github-plan.json"))
        if "daily_rule" in binding:
            day = binding["daily_rule"]["day"]
            metadata["daily_candidates"] = api(
                f"workflows/{Path(DAILY).name}/runs?branch=main&event=schedule&created={day}"
            )
    print(
        json.dumps(
            verify(
                loc,
                args.github_plan,
                metadata,
                args.minute_id,
                args.daily_id,
                args.minute_zip.read_bytes(),
                args.daily_zip.read_bytes(),
                to_meta=args.to_meta,
                original_pair=args.original_pair,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
