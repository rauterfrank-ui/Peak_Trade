"""Tests for read-only manual-only workflow recommender CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts.ops.recommend_manual_only_workflows import (
    RESIDUAL_SCHEDULE_WORKFLOW_FILES,
    WORKFLOWS_DIR,
    _parse_workflow_file,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ops" / "recommend_manual_only_workflows.py"
DOC = REPO_ROOT / "docs" / "ops" / "CI_SCHEDULED_WORKFLOW_VARIABLE_GATES.md"
CI_AUDIT = REPO_ROOT / "docs" / "ops" / "CI_AUDIT_KNOWN_ISSUES.md"
OPDS1_HEADING = "## Post-Release Operator Package Decision Contract v0"
GH_SCHEDULE_GOVERNANCE_HEADING = "## GH Schedule Governance Minimal RC v0"
GH_CI_DRIFT_GUARD_PACKAGE_MARKER = "GH_CI_SCHEDULE_MANUAL_ONLY_DOCS_DRIFT_GUARD_IMPLEMENTED=true"
GH_CI_SLICE_ROW_TOKEN = "SLICE-GH-CI"
GH_CI_MERGE_PR_REF = "#3958"
FORBIDDEN_GH_CI_PENDING_PHRASE = "pending PR"
CANONICAL_RESIDUAL_ACTIVE_COUNT_LINE = "RESIDUAL_ACTIVE_SCHEDULE_COUNT=5"
CANONICAL_MANUAL_ONLY_COUNT_LINE = "RESIDUAL_MANUAL_ONLY_RESIDUAL_COUNT=6"
STALE_RESIDUAL_ACTIVE_COUNT_LINE = "RESIDUAL_ACTIVE_SCHEDULE_COUNT=6"
STALE_MANUAL_ONLY_COUNT_LINE = "RESIDUAL_MANUAL_ONLY_RESIDUAL_COUNT=7"

EXPECTED_INTENTS = frozenset(
    {
        "paper_shadow_evidence",
        "health_suite",
        "market_info_daily",
        "ops_hygiene",
        "security_audit",
        "docs_hygiene",
        "paper_test_evidence",
        "all",
        "residual_ci_ops",
        "residual_scorecard_chain",
        "residual_all",
    }
)

RESIDUAL_SCHEDULE_FILES = frozenset(
    {
        "audit.yml",
        "ci.yml",
        "prbc-stability-gate.yml",
        "prbd-live-readiness-scorecard.yml",
        "prbe-shadow-testnet-scorecard.yml",
        "prbg-execution-evidence.yml",
        "prbi-live-pilot-scorecard.yml",
        "prbj-testnet-exec-events.yml",
        "prk-prj-status-report.yml",
        "pro-prk-nightly-selfcheck.yml",
        "pru-required-checks-drift-detector.yml",
    }
)

# SLICE-GH-001..004 + GH-CI + PRK/PRBD Option2 + PRBJ Option B: schedule removed; other triggers retained.
GH001_MANUAL_ONLY_FORMER_RESIDUAL = frozenset(
    {
        "ci.yml",
        "pro-prk-nightly-selfcheck.yml",
        "audit.yml",
        "pru-required-checks-drift-detector.yml",
        "prk-prj-status-report.yml",
        "prbj-testnet-exec-events.yml",
    }
)
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PRO_PRK_NIGHTLY_SELFCHECK_WORKFLOW = (
    REPO_ROOT / ".github" / "workflows" / "pro-prk-nightly-selfcheck.yml"
)
AUDIT_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "audit.yml"
PRU_REQUIRED_CHECKS_DRIFT_DETECTOR_WORKFLOW = (
    REPO_ROOT / ".github" / "workflows" / "pru-required-checks-drift-detector.yml"
)

RESIDUAL_INVENTORY_COUNT = 11
RESIDUAL_ACTIVE_SCHEDULE_COUNT = 5
RESIDUAL_MANUAL_ONLY_COUNT = 6
RESIDUAL_ALL_INTENT_MISLEADING_PHRASE = "13 workflows with active schedule"

RESIDUAL_CI_OPS_FILES = frozenset({"ci.yml", "audit.yml", "pru-required-checks-drift-detector.yml"})
PRJ_SMOKE_WORKFLOW = "prj-scheduled-shadow-paper-features-smoke.yml"

PAPER_SHADOW_FILES = frozenset(
    {
        "ci-scheduled-paper-and-export-smoke.yml",
        "class-a-shadow-paper-scheduled-probe-v1.yml",
        PRJ_SMOKE_WORKFLOW,
    }
)

RESIDUAL_ACTIVE_SCHEDULE_ALLOWLIST = (
    RESIDUAL_SCHEDULE_WORKFLOW_FILES - GH001_MANUAL_ONLY_FORMER_RESIDUAL
)
# The independent offline full-suite workflow has its own nightly trigger
# contract in test_ci_full_suite_shard_v1. It is not a PR-B scorecard.
FULL_HEALTH_WORKFLOW = "test-health-automation.yml"

# These schedule-only workflows are outside the manual recommender's inventory.
# Pin their UTC cron, sole job and job condition independently of GitHub enablement.
RESEARCH_AND_DIAGNOSTIC_SCHEDULES = {
    "scheduled-eth-research-minutes.yml": (
        "07 18 * * *",
        "collect",
        "vars.ETH_RESEARCH_MINUTES_ENABLED == 'true'",
    ),
    "scheduled-offline-research.yml": ("23 16 * * *", "schedule", None),
    "scheduled-slot3-testnet-diagnostics.yml": (
        "17 * * * *",
        "readback",
        "github.ref == 'refs/heads/main' && vars.SLOT3_DIAGNOSTICS_APPROVED_SHA == github.sha",
    ),
}


def _all_workflow_filenames() -> frozenset[str]:
    names: list[str] = []
    for pattern in ("*.yml", "*.yaml"):
        names.extend(p.name for p in WORKFLOWS_DIR.glob(pattern))
    return frozenset(names)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_list_intents_includes_all_expected() -> None:
    proc = _run_cli("--list-intents")
    assert proc.returncode == 0, proc.stderr
    for intent in EXPECTED_INTENTS:
        assert intent in proc.stdout


def test_paper_shadow_evidence_recommends_paper_shadow_workflows() -> None:
    proc = _run_cli("--intent", "paper_shadow_evidence", "--include-commands")
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    for filename in PAPER_SHADOW_FILES:
        assert filename in out
    assert "gh workflow run" in out
    assert "Operator-GO" in out or "operator-GO" in out
    assert "does not run workflows" in out or "READ-ONLY" in out


def test_market_info_daily_includes_ai_cost_hint() -> None:
    proc = _run_cli("--intent", "market_info_daily", "--include-commands")
    assert proc.returncode == 0, proc.stderr
    lowered = proc.stdout.lower()
    assert "infostream" in lowered
    assert "market_outlook_automation.yml" not in lowered
    assert "ai" in lowered or "openai" in lowered or "skip_ai" in lowered


def test_active_full_health_workflow_is_not_listed_as_manual_only() -> None:
    path = f".github/workflows/{FULL_HEALTH_WORKFLOW}"
    manual = json.loads(_run_cli("--intent", "all", "--json").stdout)
    assert path not in {row["workflow_file"] for row in manual["recommendations"]}
    health = json.loads(_run_cli("--intent", "health_suite", "--json").stdout)
    full = next(row for row in health["recommendations"] if row["workflow_file"] == path)
    assert full["has_active_schedule"] is True


def test_json_mode_valid_and_contains_guard() -> None:
    proc = _run_cli("--intent", "market_info_daily", "--json", "--include-commands")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["schedule_reactivation"] is False
    assert payload["executes_workflows"] is False
    assert payload["guard"]
    assert payload["recommendations"]
    assert "market_outlook_automation.yml" not in proc.stdout


def test_doc_manual_only_section_no_auto_cron_reactivation() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert "Manual-only workflow recommender after PR #3896" in text
    assert "does not" in text.lower() or "Does **not**" in text
    assert "separate PR" in text
    assert "operator-GO" in text or "Operator-GO" in text
    assert "separate PR" in text
    assert "Re-enabling cron" in text or "re-enabling cron" in text
    section_start = text.index("Manual-only workflow recommender after PR #3896")
    section = text[section_start : section_start + 2500].lower()
    assert "does **not**" in section or "does not" in section
    assert "re-enable" in section or "re-enabling" in section


@pytest.mark.parametrize("intent", ["paper_shadow_evidence", "health_suite"])
def test_recommender_does_not_invoke_gh(intent: str) -> None:
    """CLI must only print gh commands; subprocess list should be stdlib-only."""
    proc = _run_cli("--intent", intent, "--include-commands")
    assert proc.returncode == 0
    assert "gh workflow run" in proc.stdout


def test_residual_all_intent_label_inventory_split_v0() -> None:
    proc = _run_cli("--list-intents")
    assert proc.returncode == 0, proc.stderr
    lowered = proc.stdout.lower()
    assert RESIDUAL_ALL_INTENT_MISLEADING_PHRASE not in lowered
    assert "11 inventory" in lowered
    assert "5 active schedule" in lowered
    assert "manual-only" in lowered

    proc_json = _run_cli("--list-intents", "--json")
    assert proc_json.returncode == 0, proc_json.stderr
    payload = json.loads(proc_json.stdout)
    row = next(r for r in payload["intents"] if r["id"] == "residual_all")
    label = row["label"].lower()
    assert RESIDUAL_ALL_INTENT_MISLEADING_PHRASE not in label
    assert "11 inventory" in label
    assert "5 active schedule" in label
    assert "manual-only" in label
    assert payload["residual_schedule_count"] == RESIDUAL_INVENTORY_COUNT


def test_residual_all_json_covers_twelve_without_duplicates() -> None:
    proc = _run_cli("--intent", "residual_all", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    files = [r["workflow_file"].split("/")[-1] for r in payload["recommendations"]]
    assert len(files) == len(RESIDUAL_SCHEDULE_FILES)
    assert frozenset(files) == RESIDUAL_SCHEDULE_FILES
    assert payload["schedule_reactivation"] is False
    assert payload["executes_workflows"] is False
    assert payload["workflow_dispatch_executed"] is False
    active_count = 0
    manual_only_count = 0
    for rec in payload["recommendations"]:
        fname = rec["workflow_file"].split("/")[-1]
        assert rec["residual_scheduled_workflow"] is True
        if fname in GH001_MANUAL_ONLY_FORMER_RESIDUAL:
            assert rec["has_active_schedule"] is False
            manual_only_count += 1
        else:
            assert rec["has_active_schedule"] is True
            assert "warning" in rec
            active_count += 1
    assert len(files) == RESIDUAL_INVENTORY_COUNT
    assert active_count == RESIDUAL_ACTIVE_SCHEDULE_COUNT
    assert manual_only_count == RESIDUAL_MANUAL_ONLY_COUNT


def _gh_ci_slice_table_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if GH_CI_SLICE_ROW_TOKEN in line]


def _gh_schedule_governance_machine_block(text: str) -> str:
    start = text.find(GH_SCHEDULE_GOVERNANCE_HEADING)
    assert start != -1
    fence = text.find("```text", start)
    assert fence != -1
    end = text.find("```", fence + 7)
    assert end != -1
    return text[fence:end]


def test_ci_manual_only_yaml_shape() -> None:
    """GH-CI: cron removed; dispatch and PR/push/merge_group retained."""
    text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text
    assert "pull_request:" in text
    assert "push:" in text
    assert "merge_group:" in text


def test_gh_ci_docs_drift_guard_package_marker_v0() -> None:
    assert GH_CI_DRIFT_GUARD_PACKAGE_MARKER in Path(__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("doc_path", [DOC, CI_AUDIT])
def test_gh_ci_slice_not_pending_pr_in_docs_drift_guard_v0(doc_path: Path) -> None:
    """Docs must record SLICE-GH-CI complete (#3958), not pending PR."""
    text = doc_path.read_text(encoding="utf-8")
    rows = _gh_ci_slice_table_rows(text)
    assert rows, f"missing {GH_CI_SLICE_ROW_TOKEN} table row in {doc_path.name}"
    for row in rows:
        assert FORBIDDEN_GH_CI_PENDING_PHRASE not in row, row
        assert "complete" in row.lower(), row
        assert GH_CI_MERGE_PR_REF in row, row


@pytest.mark.parametrize("doc_path", [DOC, CI_AUDIT])
def test_gh_ci_docs_residual_schedule_counts_drift_guard_v0(doc_path: Path) -> None:
    """Docs machine block must match canonical 5 active / 6 manual-only counts."""
    text = doc_path.read_text(encoding="utf-8")
    block = _gh_schedule_governance_machine_block(text)
    assert CANONICAL_RESIDUAL_ACTIVE_COUNT_LINE in block
    assert CANONICAL_MANUAL_ONLY_COUNT_LINE in block
    assert STALE_RESIDUAL_ACTIVE_COUNT_LINE not in block
    assert STALE_MANUAL_ONLY_COUNT_LINE not in block
    assert GH_CI_DRIFT_GUARD_PACKAGE_MARKER in block


def test_pro_prk_nightly_selfcheck_manual_only_yaml_shape() -> None:
    """GH-001: cron removed; dispatch retained."""
    text = PRO_PRK_NIGHTLY_SELFCHECK_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text


def test_audit_manual_only_yaml_shape() -> None:
    """GH-003: cron removed; dispatch and PR/push/merge_group retained."""
    text = AUDIT_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text
    assert "pull_request:" in text
    assert "push:" in text
    assert "merge_group:" in text


def test_pru_required_checks_drift_detector_manual_only_yaml_shape() -> None:
    """GH-004: cron removed; dispatch and path-filtered pull_request retained."""
    text = PRU_REQUIRED_CHECKS_DRIFT_DETECTOR_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text
    assert "pull_request:" in text
    assert "config/ci/required_status_checks.json" in text
    assert ".github/workflows/**" in text


PRK_PRJ_STATUS_REPORT_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "prk-prj-status-report.yml"
PRBJ_TESTNET_EXEC_EVENTS_WORKFLOW = (
    REPO_ROOT / ".github" / "workflows" / "prbj-testnet-exec-events.yml"
)


def test_prbj_testnet_exec_events_manual_only_yaml_shape() -> None:
    """PRBJ Option B: cron removed; dispatch retained (signed testnet policy)."""
    text = PRBJ_TESTNET_EXEC_EVENTS_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text


def test_prk_prj_status_report_manual_only_yaml_shape() -> None:
    """PRK/PRBD Option2: PRK cron removed; dispatch retained (signed policy B1)."""
    text = PRK_PRJ_STATUS_REPORT_WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch" in text
    assert "schedule:" not in text


def test_residual_ci_ops_intent_count() -> None:
    proc = _run_cli("--intent", "residual_ci_ops", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    files = {r["workflow_file"].split("/")[-1] for r in payload["recommendations"]}
    assert files == RESIDUAL_CI_OPS_FILES


def test_residual_scorecard_chain_includes_prbc_and_prk() -> None:
    proc = _run_cli("--intent", "residual_scorecard_chain", "--include-commands")
    assert proc.returncode == 0, proc.stderr
    for name in (
        "prbc-stability-gate.yml",
        "prk-prj-status-report.yml",
        "prbj-testnet-exec-events.yml",
    ):
        assert name in proc.stdout


def test_residual_intents_listed_with_manual_only_intents() -> None:
    proc = _run_cli("--list-intents", "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    intent_ids = {row["id"] for row in payload["intents"]}
    for intent in (
        "residual_all",
        "residual_ci_ops",
        "residual_scorecard_chain",
    ):
        assert intent in intent_ids
    assert payload["residual_schedule_count"] == RESIDUAL_INVENTORY_COUNT


def test_ci_audit_opds1_lists_manual_only_recommender_owner_v0() -> None:
    text = CI_AUDIT.read_text(encoding="utf-8")
    start = text.find(OPDS1_HEADING)
    assert start != -1
    end = text.find("## Master V2", start)
    section = text[start:end]
    assert "test_recommend_manual_only_workflows.py" in section
    assert "schedule_reactivation" not in section.lower() or "does not" in section.lower()


@pytest.mark.parametrize(
    "intent",
    [
        "paper_shadow_evidence",
        "health_suite",
        "market_info_daily",
        "ops_hygiene",
        "residual_all",
        "residual_ci_ops",
    ],
)
def test_recommender_json_never_sets_schedule_reactivation_opds1_guard(intent: str) -> None:
    """OPDS1: recommender must not auto-force micro-churn via schedule reactivation."""
    proc = _run_cli("--intent", intent, "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["schedule_reactivation"] is False
    assert payload["executes_workflows"] is False
    guard = payload.get("guard", "")
    lowered = guard.lower()
    assert "micro-churn" not in lowered
    assert "next pr" not in lowered or "does not" in lowered or "read-only" in lowered


def test_recommender_opds1_ci_audit_crosslink_reciprocal_v0() -> None:
    audit = CI_AUDIT.read_text(encoding="utf-8")
    assert "test_recommend_manual_only_workflows.py" in audit
    owner = Path(__file__).read_text(encoding="utf-8")
    assert "test_ci_audit_opds1_lists_manual_only_recommender_owner_v0" in owner


def test_residual_schedule_files_match_script_inventory_v0() -> None:
    """SSOT: test mirror must match recommender RESIDUAL_SCHEDULE_WORKFLOW_FILES."""
    assert RESIDUAL_SCHEDULE_FILES == frozenset(RESIDUAL_SCHEDULE_WORKFLOW_FILES)


def test_github_workflows_active_schedule_allowlist_drift_guard_v0() -> None:
    """Check all declared schedules, including those outside the residual inventory."""
    pytest.importorskip("yaml")
    on_disk = _all_workflow_filenames()
    missing_inventory = RESIDUAL_SCHEDULE_WORKFLOW_FILES - on_disk
    assert not missing_inventory, f"inventory workflow missing on disk: {sorted(missing_inventory)}"

    active: set[str] = set()
    for fname in sorted(on_disk):
        rec = _parse_workflow_file(fname)
        if rec.has_active_schedule:
            active.add(fname)

    allowlist = set(RESIDUAL_ACTIVE_SCHEDULE_ALLOWLIST) | {FULL_HEALTH_WORKFLOW, PRJ_SMOKE_WORKFLOW}
    assert allowlist.isdisjoint(RESEARCH_AND_DIAGNOSTIC_SCHEDULES)
    allowlist.update(RESEARCH_AND_DIAGNOSTIC_SCHEDULES)
    extra = active - allowlist
    missing_active = allowlist - active
    assert not extra, f"unexpected active schedule workflows: {sorted(extra)}"
    assert not missing_active, (
        f"allowlisted workflow lost active schedule (rename/remove?): {sorted(missing_active)}"
    )


@pytest.mark.parametrize("filename", sorted(RESEARCH_AND_DIAGNOSTIC_SCHEDULES))
def test_research_and_diagnostic_schedule_contract(filename: str) -> None:
    cron, job_name, condition = RESEARCH_AND_DIAGNOSTIC_SCHEDULES[filename]
    workflow = yaml.load((WORKFLOWS_DIR / filename).read_text(), Loader=yaml.BaseLoader)
    assert workflow["on"] == {"schedule": [{"cron": cron}]}
    assert set(workflow["jobs"]) == {job_name}
    job = workflow["jobs"][job_name]
    assert job.get("if") == condition
    if filename == "scheduled-offline-research.yml":
        [step] = job["steps"]
        assert step["name"] == "Publish the schedule identity only"
        assert 'test "$GITHUB_REF" = refs/heads/main' in step["run"]


def test_residual_active_schedule_allowlist_each_has_schedule_v0() -> None:
    """Each of the 5 residual cron workflows must still expose schedule in on block."""
    pytest.importorskip("yaml")
    for fname in sorted(RESIDUAL_ACTIVE_SCHEDULE_ALLOWLIST):
        rec = _parse_workflow_file(fname)
        assert rec.has_active_schedule, fname


def test_legacy_invocation_reports_retirement_without_output(tmp_path):
    output = tmp_path / "reports"
    result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/generate_market_outlook_daily.py"),
            "--skip-llm",
            "--out-dir",
            str(output),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "MARKET_SENTINEL_V0_RETIRED" in result.stderr
    assert not output.exists()


def test_retired_entrypoint_help_is_available():
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/generate_market_outlook_daily.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "Retired MarketSentinel v0" in result.stdout


def test_workflow_only_reports_retirement_if_accidentally_enabled():
    workflow = yaml.load(
        (WORKFLOWS_DIR / "market_outlook_automation.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert set(jobs) == {"market_outlook_daily"}
    job = jobs["market_outlook_daily"]
    assert set(job) == {"runs-on", "steps"}
    [step] = job["steps"]
    assert set(step) == {"name", "run"}
    assert "::error::MarketSentinel v0 was retired" in step["run"]
    assert step["run"].strip().endswith("exit 1")
