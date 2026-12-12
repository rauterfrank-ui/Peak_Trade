"""Offline GitHub API and exchange fixtures, with the real registry, ZIP and daily readers."""

import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

import pandas as pd
import pytest

from scripts.ops import collect_eth_github_minutes_v1 as collector
from scripts.ops import scheduled_research_market_data_v1 as market
from scripts.ops import verify_eth_github_artifacts_v1 as checker
from src.experiments import eth_swap_shadow_research_v1 as eth
from tests.ops.test_scheduled_offline_research_v1 import synthetic_public_page

FIRST = pd.Timestamp("2020-08-01T10:00:00Z")
DAY = pd.Timestamp("2020-08-02T16:23:00Z")
SHA = "a" * 40


def zipped(folder):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for path in folder.rglob("*.json"):
            z.write(path, path.relative_to(folder))
    return stream.getvalue()


def metadata(workflow, prefix, run_id, start, end, blob):
    repo = dict(id=14, full_name=checker.REPO)
    run = dict(
        repository=repo,
        head_repository=repo,
        id=run_id,
        run_attempt=1,
        event="schedule",
        head_branch="main",
        path=workflow,
        head_sha=SHA,
        status="completed",
        conclusion="success",
        created_at=start.isoformat(),
        run_started_at=start.isoformat(),
        updated_at=(end + eth.MINUTE).isoformat(),
    )
    art = dict(
        id=run_id + 100,
        name=f"{prefix}-{run_id}-1",
        created_at=end.isoformat(),
        digest="sha256:" + hashlib.sha256(blob).hexdigest(),
        workflow_run=dict(id=run_id, head_sha=SHA, repository_id=14, head_repository_id=14),
    )
    return dict(run=run, artifact=art)


@pytest.fixture
def pair(tmp_path, monkeypatch, capsys, request):
    workflow_sha = getattr(request, "param", SHA)
    monkeypatch.setattr(eth, "OWNER_ROOT", tmp_path / "registry")
    run, root = tmp_path / "original", tmp_path / "plan"
    run.mkdir()
    profile = dict(
        first="2020-07-01T00:00:00Z",
        last="2020-07-01T02:29:00Z",
        count=150,
        initial=10000,
        experiment="original",
    )
    profiles = {
        role: dict(profile, parameters=dict(fast_window=fast, slow_window=50))
        for role, fast in (("candidate", 20), ("reference", 5))
    }
    monkeypatch.setattr(eth, "_original", lambda run: (profiles, {}, SHA))
    monkeypatch.setattr(eth, "_revision", lambda: SHA)
    monkeypatch.setattr(eth, "_require_original_replay_code", lambda parent, revision: None)
    monkeypatch.setattr(eth, "_now", lambda: (FIRST - 2 * eth.MINUTE).isoformat())
    digest = eth.register_v1(run, root, "original", FIRST.isoformat(), 0.001)
    loc = eth.ShadowResearchArchiveV1(run, root, digest)
    packet = tmp_path / "run-11.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "verify",
            "--original-run",
            str(run),
            "--root",
            str(root),
            "--plan-digest",
            digest,
            "bind",
            "--minute-run-id",
            "11",
            *(["--workflow-revision", workflow_sha] if workflow_sha != SHA else []),
            "--export",
            str(packet),
        ],
    )
    active = metadata(checker.MINUTES, "eth-minutes", 11, FIRST - 2 * eth.MINUTE, FIRST, b"")["run"]
    active.update(status="in_progress", conclusion=None, head_sha=workflow_sha)
    monkeypatch.setattr(checker, "api", lambda path: active)
    checker.main()
    binding = capsys.readouterr().out.strip()
    minutes = tmp_path / "minute"
    daily = tmp_path / "daily"
    monkeypatch.setattr(market, "read_page", synthetic_public_page)
    market.collect(daily, run_id="12", revision=SHA, run_created_at=DAY.isoformat())
    manifest = json.loads((daily / "source.json").read_bytes())
    for page in manifest["pages"]:
        page.update(requested=DAY.isoformat(), received=(DAY + pd.Timedelta(seconds=1)).isoformat())
    (daily / "source.json").write_text(json.dumps(manifest))
    # Use the same CLI and run context as the scheduled workflow. Only the clock,
    # original research fixture, GitHub service and public exchange are simulated.
    now = FIRST - 2 * eth.MINUTE

    def advance(seconds):
        nonlocal now
        now += pd.Timedelta(seconds=seconds)

    monkeypatch.setattr(eth, "_now", lambda: now.isoformat())
    monkeypatch.setattr(collector.time, "sleep", advance)
    for k, v in dict(
        GITHUB_REPOSITORY=checker.REPO,
        GITHUB_REF="refs/heads/main",
        GITHUB_SHA=workflow_sha,
        GITHUB_WORKFLOW_REF=f"{checker.REPO}/{checker.MINUTES}@refs/heads/main",
        GITHUB_EVENT_NAME="schedule",
        GITHUB_RUN_ID="11",
        GITHUB_RUN_ATTEMPT="1",
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "argv", ["collect", "--packet", str(packet), "--output", str(minutes)])
    collector.main()
    assert capsys.readouterr().out.strip() == f"eth-minutes-{binding}-11-1"
    monkeypatch.setattr(eth, "_now", lambda: (DAY + 10 * eth.MINUTE).isoformat())
    minute_zip, daily_zip = zipped(minutes), zipped(daily)
    meta = dict(
        minute=metadata(
            checker.MINUTES,
            f"eth-minutes-{binding}",
            11,
            FIRST - 3 * eth.MINUTE,
            FIRST + 150 * eth.MINUTE,
            minute_zip,
        ),
        daily=metadata(checker.DAILY, "market-input", 12, DAY, DAY + 2 * eth.MINUTE, daily_zip),
    )
    meta["minute"]["run"]["head_sha"] = workflow_sha
    meta["minute"]["artifact"]["workflow_run"]["head_sha"] = workflow_sha
    return loc, binding, meta, 111, 112, minute_zip, daily_zip


def test_cli_valid_and_repeat(pair, tmp_path, monkeypatch, capsys):
    loc, binding, meta, _, _, mins, day = pair
    for name, data in (
        ("minute.zip", mins),
        ("daily.zip", day),
        ("api.json", json.dumps(meta).encode()),
    ):
        (tmp_path / name).write_bytes(data)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "verify",
            "--original-run",
            str(loc.original_run),
            "--root",
            str(loc.root),
            "--plan-digest",
            loc.plan_digest,
            "verify",
            "--github-plan",
            binding,
            "--minute-id",
            "111",
            "--daily-id",
            "112",
            "--minute-zip",
            str(tmp_path / "minute.zip"),
            "--daily-zip",
            str(tmp_path / "daily.zip"),
            "--metadata",
            str(tmp_path / "api.json"),
            "--metadata-sha256",
            hashlib.sha256((tmp_path / "api.json").read_bytes()).hexdigest(),
        ],
    )
    checker.main()
    receipt = json.loads(capsys.readouterr().out)
    assert (receipt["plan"], receipt["github_plan"], receipt["minutes"]) == (
        loc.plan_digest,
        binding,
        150,
    )
    assert checker.verify(*pair) == receipt


@pytest.mark.parametrize(
    "role,field,value",
    [
        ("minute", "event", "workflow_dispatch"),
        ("minute", "path", ".github/workflows/slot.yml"),
        ("daily", "head_branch", "feature"),
        ("daily", "run_attempt", 2),
        ("minute", "head_sha", "b" * 40),
        ("daily", "created_at", "2020-08-03T16:23:00Z"),
        ("minute", "run_started_at", "2020-08-01T10:01:00Z"),
    ],
)
def test_wrong_run_metadata(pair, role, field, value):
    pair[2][role]["run"][field] = value
    with pytest.raises(ValueError):
        checker.verify(*pair)
    assert not (
        eth._owner(pair[0].original_run, pair[0].root).root / "github-artifact-pair.json"
    ).exists()


@pytest.mark.parametrize(
    "change", ["plan", "missing", "late", "mark", "zip_digest", "foreign_binding", "swapped"]
)
def test_bad_samples_and_identity(pair, tmp_path, change):
    loc, binding, meta, mi, di, mins, day = pair
    p = tmp_path / f"minute/observations/{FIRST.value}.json"
    if change in {"missing", "plan", "late", "mark"}:
        sample = eth.read_v1(p)
        p.unlink()
        if change != "missing":
            if change == "plan":
                sample["plan"] = "foreign"
            if change == "late":
                sample["received"] = (FIRST + eth.MINUTE).isoformat()
            if change == "mark":
                payload = json.loads(sample["responses"]["mark"])
                payload["data"][0][4] = "777"
                sample["responses"]["mark"] = json.dumps(payload)
            eth.publish_v1(p, sample)
        mins = zipped(tmp_path / "minute")
        meta["minute"]["artifact"]["digest"] = "sha256:" + hashlib.sha256(mins).hexdigest()
    elif change == "zip_digest":
        mins += b"corrupt"
    elif change == "foreign_binding":
        binding = "b" * 64
    else:
        mins, day = day, mins
    with pytest.raises(ValueError):
        checker.verify(loc, binding, meta, mi, di, mins, day)
    assert not (eth._owner(loc.original_run, loc.root).root / "github-artifact-pair.json").exists()


def test_changed_artifact_identity_after_acceptance(pair):
    loc, binding, meta, mi, di, mins, day = pair
    receipt = checker.verify(*pair)
    meta["daily"]["artifact"]["id"] += 1
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        checker.verify(loc, binding, meta, mi, di + 1, mins, day)
    stored = eth._owner(loc.original_run, loc.root).safe_path_v1("github-artifact-pair.json")
    assert eth.read_v1(stored) == receipt


def test_run_consistent_in_api_but_not_in_registered_plan(pair):
    loc, binding, meta, mi, di, mins, day = pair
    other = meta["minute"]
    other["run"]["id"] = 21
    other["artifact"]["workflow_run"]["id"] = 21
    other["artifact"]["name"] = f"eth-minutes-{binding}-21-1"
    with pytest.raises(ValueError, match="ETH_GITHUB_RUN_WINDOW"):
        checker.verify(loc, binding, meta, mi, di, mins, day)


def test_late_binding_cannot_adopt_running_plan(pair, tmp_path, monkeypatch):
    loc, *_ = pair
    # Fresh registry without the GitHub registration, but with the original ETH anchor.
    original = eth.read_v1(eth._owner(loc.original_run, loc.root).safe_path_v1("registration.json"))
    monkeypatch.setattr(eth, "OWNER_ROOT", tmp_path / "late-registry")
    owner = eth._owner(loc.original_run, loc.root)
    eth.publish_v1(owner.safe_path_v1("registration.json"), original)
    with pytest.raises(ValueError, match="PREREGISTRATION_REQUIRED"):
        checker.bind(loc, 11)
    assert not owner.safe_path_v1("github-plan.json").exists()


def test_collector_rejects_foreign_run_and_late_start(pair, tmp_path, monkeypatch):
    import os

    packet = eth.read_v1(tmp_path / "run-11.json")
    out = tmp_path / "rejected"
    for overrides, reason in [
        ({"GITHUB_RUN_ID": "99"}, "COLLECTOR_BINDING"),
        ({"GITHUB_RUN_ATTEMPT": "2"}, "COLLECTOR_BINDING"),
        ({}, "COLLECTOR_START"),
    ]:
        with pytest.raises(ValueError, match=reason):
            collector.collect(packet, out, dict(os.environ, **overrides))
        assert not out.exists()


def test_collector_stops_on_missed_minute(pair, tmp_path, monkeypatch):
    import os

    now = FIRST - 2 * eth.MINUTE

    def jump(seconds):
        nonlocal now
        now = FIRST + eth.MINUTE

    monkeypatch.setattr(collector.time, "sleep", jump)
    monkeypatch.setattr(eth, "_now", lambda: now.isoformat())
    out = tmp_path / "missed"
    with pytest.raises(ValueError, match="MINUTE_MISSED"):
        collector.collect(eth.read_v1(tmp_path / "run-11.json"), out, os.environ)
    assert not list(out.rglob("*.json"))


@pytest.mark.parametrize("run_id,available", [("11", True), ("12", False)])
def test_workflow_downloads_only_the_release_for_its_run(tmp_path, run_id, available):
    import os
    import subprocess

    import yaml

    workflow = yaml.safe_load((eth.scheduled.ROOT / checker.MINUTES).read_text())
    steps = workflow["jobs"]["collect"]["steps"]
    receive = next(step["run"] for step in steps if step.get("id") == "registration")
    # Only the published release for run 11 is available in this offline fixture.
    mock = """
gh() {
  [[ "$#" == 9 && "$1" == release && "$2" == download &&
     "$3" == eth-minute-research-plan-11 && "$4" == --repo &&
     "$5" == rauterfrank-ui/Peak_Trade && "$6" == --pattern &&
     "$7" == run-11.json && "$8" == --dir && "$9" == "$RUNNER_TEMP" ]]
}
sleep() { :; }
"""
    output = tmp_path / "output"
    output.touch()
    result = subprocess.run(
        ["bash", "-c", mock + receive],
        env=dict(
            os.environ,
            GITHUB_RUN_ID=run_id,
            GITHUB_REPOSITORY=checker.REPO,
            GITHUB_OUTPUT=str(output),
            GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
            RUNNER_TEMP=str(tmp_path),
        ),
        check=False,
    )
    assert result.returncode == (0 if available else 1)
    assert ("found=true" in output.read_text()) == available


@pytest.mark.parametrize("matching", [False, True])
def test_december_four_handoff(pair, tmp_path, monkeypatch, matching):
    """The skipped December 4 run and a scheduled first attempt at the planned revision."""
    loc, *_ = pair
    plan = eth.read_v1(loc.root / "plan.json")
    plan.update(
        registered="2026-12-04T00:25:17.157653Z",
        start="2026-12-04T18:31:00+00:00",
        revision="f479ec2a98ef05a542cbd544ba74cdcf6ecf10d1",
    )
    root = tmp_path / "december-four"
    eth.publish_v1(root / "plan.json", plan)
    loc = eth.ShadowResearchArchiveV1(loc.original_run, root, eth.digest_v1(plan))
    owner = eth._owner(loc.original_run, root)
    eth.publish_v1(
        owner.safe_path_v1("registration.json"),
        {
            "original": str(loc.original_run),
            "registered": plan["registered"],
            "plan": loc.plan_digest,
        },
    )
    monkeypatch.setattr(eth, "_revision", lambda: plan["revision"])
    now = pd.Timestamp("2026-12-04T18:17:03Z")
    monkeypatch.setattr(eth, "_now", lambda: now.isoformat())
    run_id = 47396054309
    run = metadata(checker.MINUTES, "eth-minutes", run_id, now, now, b"")["run"]
    run.update(head_sha="84e148c53b9a8771d6eb60f18ffe7414cde90986", conclusion="skipped")
    if matching:
        run.update(head_sha=plan["revision"], status="in_progress", conclusion=None)

    def github(path):
        if path.startswith("workflows/"):
            return {"workflow_runs": [run]}
        assert path == f"runs/{run_id}"
        return run

    monkeypatch.setattr(checker, "api", github)
    published = []

    def release(args, check):
        assert check and args[:4] == [
            "gh",
            "release",
            "create",
            f"eth-minute-research-plan-{run_id}",
        ]
        path = Path(args[4])
        assert path.name == f"run-{run_id}.json"
        published.append(eth.read_v1(path))

    monkeypatch.setattr(checker.subprocess, "run", release)
    if matching:
        binding = checker.handoff(loc)
        assert published[0]["plan"] == plan
        assert eth.digest_v1(published[0]["binding"]) == binding
        assert published[0]["binding"]["minute_run_id"] == run_id
    else:
        with pytest.raises(ValueError, match="ETH_GITHUB_RUN_REVISION"):
            checker.handoff(loc)
        assert not published and not owner.safe_path_v1("github-plan.json").exists()


@pytest.mark.parametrize("pair", ["c" * 40], indirect=True)
def test_split_execution_receipt(pair, tmp_path, monkeypatch):
    import os

    loc, binding, meta, mi, di, mins, day = pair
    assert checker.verify(*pair)["minutes"] == 150
    receipt = tmp_path / "minute" / "execution.json"
    assert eth.read_v1(receipt) == dict(
        github_plan=binding, research_revision=SHA, workflow_revision="c" * 40
    )
    receipt.unlink()
    eth.publish_v1(
        receipt, dict(github_plan=binding, research_revision="c" * 40, workflow_revision="c" * 40)
    )
    swapped = zipped(receipt.parent)
    meta["minute"]["artifact"]["digest"] = "sha256:" + hashlib.sha256(swapped).hexdigest()
    with pytest.raises(ValueError, match="EXECUTION_BINDING"):
        checker.verify(loc, binding, meta, mi, di, swapped, day)
    monkeypatch.setattr(eth, "_revision", lambda: "c" * 40)
    out = tmp_path / "wrong-checkout"
    with pytest.raises(ValueError, match="RESEARCH_CHECKOUT"):
        collector.collect(eth.read_v1(tmp_path / "run-11.json"), out, os.environ)
    assert not out.exists()


def test_foreign_minute_run_stops_before_meta_measurement(pair, monkeypatch):
    loc, binding, meta, mi, di, mins, day = pair
    minute = meta["minute"]
    minute["run"]["id"] = 21
    minute["artifact"]["workflow_run"]["id"] = 21
    minute["artifact"]["name"] = f"eth-minutes-{binding}-21-1"
    monkeypatch.setattr(eth, "_measure_profiles", lambda *args: pytest.fail("unexpected backtest"))
    with pytest.raises(ValueError, match="ETH_GITHUB_RUN_WINDOW"):
        checker.verify(loc, binding, meta, mi, di, mins, day, to_meta=True)
    assert not (loc.root / "github-meta.json").exists()


def test_meta_consumer_rechecks_stored_minutes(pair, monkeypatch):
    loc = pair[0]
    with monkeypatch.context() as m:
        m.setattr(eth, "github_meta_v1", lambda archive: {})
        checker.verify(*pair, to_meta=True)
    owner = eth._owner(loc.original_run, loc.root)
    saved = next((owner.root / "github-sources").glob("*/samples/observations/*.json"))
    saved.unlink()
    monkeypatch.setattr(eth, "_measure_profiles", lambda *args: pytest.fail("unexpected backtest"))
    with pytest.raises(ValueError, match="ETH_SHADOW_ORIGINAL_MINUTE_MISSING"):
        eth.github_meta_v1(eth.GitHubResearchArchiveV1(loc.original_run, loc.root, loc.plan_digest))
    assert not (loc.root / "github-meta.json").exists()


def test_cross_revision_uses_archived_zip_digests_before_measurement(pair, monkeypatch):
    loc, binding, meta, mi, di, mins, day = pair
    receipt = checker.verify(*pair)
    original_pair = eth.digest_v1(receipt)
    monkeypatch.setattr(eth, "_revision", lambda: "b" * 40)
    monkeypatch.setattr(eth, "_measure_profiles", lambda *args: pytest.fail("unexpected backtest"))
    for minute_zip, daily_zip in ((day, day), (mins, mins)):
        with pytest.raises(ValueError, match="ETH_GITHUB_ORIGINAL_ARTIFACT_MISMATCH"):
            checker.verify(
                loc,
                binding,
                meta,
                mi,
                di,
                minute_zip,
                daily_zip,
                to_meta=True,
                original_pair=original_pair,
            )
    with pytest.raises(ValueError, match="ETH_GITHUB_ORIGINAL_PAIR_MISMATCH"):
        checker.verify(*pair, to_meta=True, original_pair="0" * 64)
    with pytest.raises(ValueError, match="ETH_SHADOW_PLAN_BINDING_MISMATCH"):
        checker.verify(*pair, to_meta=True)
    assert not list(loc.root.rglob("github-meta.json"))


@pytest.mark.parametrize("pair", ["c" * 40], indirect=True)
def test_meta_consumer_rechecks_execution_before_measurement(pair, monkeypatch):
    loc = pair[0]
    with monkeypatch.context() as m:
        m.setattr(eth, "github_meta_v1", lambda archive: {})
        checker.verify(*pair, to_meta=True)
    owner = eth._owner(loc.original_run, loc.root)
    (saved,) = (owner.root / "github-sources").glob("*/samples/execution.json")
    execution = eth.read_v1(saved)
    saved.unlink()
    eth.publish_v1(saved, dict(execution, workflow_revision=execution["research_revision"]))
    monkeypatch.setattr(eth, "_measure_profiles", lambda *args: pytest.fail("unexpected backtest"))
    with pytest.raises(ValueError, match="ETH_GITHUB_EXECUTION_BINDING"):
        eth.github_meta_v1(eth.GitHubResearchArchiveV1(loc.original_run, loc.root, loc.plan_digest))
    assert not (loc.root / "github-meta.json").exists()


def test_late_daily_receipt_rejects_foreign_source_or_second_run(pair, monkeypatch):
    loc, binding_id, metadata_by_role, *_ = pair
    binding = eth.read_v1(eth._owner(loc.original_run, loc.root).safe_path_v1("github-plan.json"))
    daily = metadata_by_role["daily"]
    helper = checker.daily_receipt
    monkeypatch.setattr(helper, "producer_files", lambda sha: {"producer": sha})
    binding["daily_rule"] = helper.selection_rule(SHA, DAY.date().isoformat())
    del binding["daily_revision"]
    listing = {"total_count": 1, "workflow_runs": [daily["run"]]}
    receipt = helper.candidate(binding, daily, listing)
    assert receipt["revision"] == SHA and receipt["run"] == daily["run"]["id"]
    with pytest.raises(ValueError, match="DAILY_RULE_MISMATCH"):
        helper.candidate(binding, daily, dict(listing, total_count=2))
    with pytest.raises(ValueError, match="DAILY_RULE_MISMATCH"):
        helper.candidate(binding, dict(daily, run=dict(daily["run"], head_sha="d" * 40)), listing)
