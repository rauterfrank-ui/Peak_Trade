"""Report-only experiment history, adverse outcomes and exact replay."""

from copy import deepcopy
import json

import pytest

from scripts.ops import prepare_double_play_memory_report_v1 as cli
from src.experiments import double_play_memory_report_v1 as m
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from tests.ops.test_double_play_measurement_plan_v1 import data as data
from tests.ops.test_scheduled_learning_continuation_v1 import case as case, paper_session


@pytest.fixture
def registration(data, monkeypatch):
    monkeypatch.setattr(m.plans, "time_ns", lambda: 101000000001)
    sealed = m.plans.seal(m.plans.assemble(**data))
    artifact = dict(kind="STORE_RELATIVE", ref="plan.json", digest="b" * 64)
    return sealed, artifact, m.planned_records(sealed, artifact)


def failure(arm, kind="REJECTED_POLICY", **changes):
    record = arm["record"]
    values = dict(
        experiment_identity=record["experiment_identity"],
        hypothesis_id=record["hypothesis_id"],
        failure_class=kind,
        failed_gate=m.failures.FAILURE_CLASS_TO_FAILED_GATE[kind],
        rejection_reason=kind,
        regime="unstratified",
        parameter_region=arm["region"],
        cost_sensitivity={},
        instability_indicators={},
        evidence_refs=[
            dict(
                kind="EXPERIMENT_RECORD",
                ref=record["experiment_id"],
                digest=record["integrity"]["content_sha256"],
            )
        ],
        created_at="1970-01-01T00:02:00Z",
        robustness_policy_digest=m.plans.digest(m.plans._rules()),
    )
    values.update(changes)
    return m.failures.canonical_record_payload(
        m.failures.build_canonical_failure_memory_record_v1(
            m.failures.CanonicalFailureMemoryRecordRequestV1(**values)
        )
    )


def test_plan_only_idempotent_actual_stores_in_temp(registration, tmp_path):
    sealed, artifact, arms = registration
    assert arms == m.planned_records(sealed, artifact)
    assert len(arms) == 2
    for eid, arm in arms.items():
        r = arm["record"]
        assert r["comparison_status"] == "DEFERRED" and r["disposition"] == "RESEARCH_ONLY"
        assert not r["metrics"] and not r["robustness_results"] and not r["regime_results"]
        assert r["created_at"] == "1970-01-01T00:01:41.000000001Z"
        assert (
            r["parent_experiment"] is None
            and r["experiment_identity"]["parent_lineage"]["parent_lineage_ref"]
            == sealed["prepared"]["plan"]["parent_assignment"]
        )
        assert arm["status"] == "PLANNED_ONLY" and not r["experiment_memory_can_promote"]
        for field in ("dataset", "cost_model", "risk_policy", "portfolio"):
            assert r[field + "_ref"]["digest"] == r["experiment_identity"][field + "_digest"]
        for _ in range(2):
            cli.CanonicalExperimentMemoryStoreV1(tmp_path / "ex").append(r)
        saved = cli.CanonicalExperimentMemoryStoreV1(tmp_path / "ex").get(eid)
        assert m.experiments.canonical_record_payload(saved) == r
        conflict = m.planned_records(sealed, dict(artifact, digest="c" * 64))[eid]["record"]
        with pytest.raises(m.experiments.ExperimentRecordConflictError):
            cli.CanonicalExperimentMemoryStoreV1(tmp_path / "ex").append(conflict)
        assert cli.CanonicalExperimentMemoryStoreV1(tmp_path / "ex").get(eid) == saved
        f = failure(arm)
        for _ in range(2):
            CanonicalFailureMemoryStoreV1(tmp_path / "fail").append(f)
        fs = CanonicalFailureMemoryStoreV1(tmp_path / "fail").get(f["failure_record_id"])
        m.join_failure(r, m.failures.canonical_record_payload(fs))
    assert len(CanonicalFailureMemoryStoreV1(tmp_path / "fail").list_records()) == 2


@pytest.mark.parametrize(
    "target",
    ["parent", "data", "role", "rules", "cost", "review", "policy", "split", "environment"],
)
def test_rehashed_plan_cannot_cross_identities(registration, target):
    sealed, artifact, _ = registration
    p = sealed["prepared"]["plan"]
    pair = p["pairs"][0]
    if target == "parent":
        p["parent_assignment"] = "1" * 64
    if target == "data":
        pair["dataset"]["archive"] = "8" * 64
    if target == "role":
        pair["arms"]["candidate"] = pair["arms"]["baseline"]
    if target == "rules":
        p["rules"]["independent_test_allowed"] = True
    if target == "cost":
        pair["bindings"]["fee_model"]["files"].append("drift")
    if target == "review":
        pair["review"]["independent_check"] = "PASS"
    if target == "policy":
        pair["arms"]["candidate"]["parameters"]["policy"] = {}
    if target == "split":
        pair["split"]["validation"] = ["20"]
    if target == "environment":
        p["environment"]["python_version"] = "changed"
    sealed["prepared"]["plan_id"] = m.plans.digest(p)
    with pytest.raises(ValueError, match="LINEAGE|RULES"):
        m.planned_records(sealed, artifact)


@pytest.mark.parametrize("kind", m.failures.CANONICAL_FAILURE_CLASSES)
def test_exact_gate_and_duplicate_warning_without_ban(registration, kind):
    arm, other = registration[2].values()
    f = failure(arm, kind)
    m.join_failure(arm["record"], f)
    q = dict(fingerprint=f["hypothesis_fingerprint"], region=arm["region"], failure_class=kind)
    result = m.lookup([f, f], **q)
    assert result["status"] == "RETEST_REASON_REQUIRED"
    a = result["assessment"]
    assert (
        a["matching_record_count"] == 1
        and a["same_failure_mode_known"]
        and not a["automatic_research_ban"]
    )
    assert not a["same_parameter_region_repeatedly_unstable"]
    assert (
        m.lookup(
            [f], fingerprint=other["record"]["hypothesis_fingerprint"], region=other["region"]
        )["status"]
        == "NO_PRIOR_REJECTION"
    )
    with pytest.raises(ValueError, match="FAILURE_PARENT"):
        m.join_failure(other["record"], f)


@pytest.mark.parametrize("field", ["time", "digest", "regime", "policy", "class", "gate"])
def test_unbound_failure(registration, field):
    arm = next(iter(registration[2].values()))
    f = failure(arm)
    f["evidence_refs"][0]["digest"] = "3" * 64
    change = dict(
        time=dict(created_at="1970-01-01T00:01:40Z"),
        digest=dict(evidence_refs=f["evidence_refs"]),
        regime=dict(regime="bear"),
        policy=dict(robustness_policy_digest="0" * 64),
        gate=dict(failed_gate="OVERFIT_GATE"),
        class_=dict(rejection_reason="REJECTED_DATA_QUALITY"),
    )
    with pytest.raises(ValueError):
        m.join_failure(
            arm["record"], failure(arm, **change["class_" if field == "class" else field])
        )


def test_retest_has_traceable_basis_and_no_authority(registration):
    arm = next(iter(registration[2].values()))
    f = failure(arm)
    q = dict(fingerprint=f["hypothesis_fingerprint"], region=arm["region"])
    basis = dict(
        reason="New instrument-specific fill evidence",
        question="Has net cost changed?",
        budget_ref="4" * 64,
        new_evidence="e" * 64,
    )
    result = m.lookup([f], **q, retest=basis)
    assert result["status"] == "RETEST_FOR_OPT_REVIEW" and result["authority"] == "NONE"
    for bad in (
        {},
        dict(basis, reason=" "),
        dict(basis, budget_ref=""),
        dict(basis, new_evidence=f["evidence_refs"][0]["digest"]),
    ):
        with pytest.raises(ValueError, match="RETEST_BASIS"):
            m.lookup([f], **q, retest=bad)
    with pytest.raises(ValueError, match="CONFLICT"):
        m.lookup([f, dict(f, regime="other")], **q)


@pytest.mark.parametrize(
    "kind",
    [
        "ABORTED",
        "REFUTED",
        "DISCARDED",
        "DATA_GAP",
        "DEPENDENT",
        "DEFERRED",
        "EXIT_VETO",
        "INCOMPLETE",
    ],
)
def test_no_silent_removal_or_double_count(kind):
    fields = dict(
        kind=kind,
        parent="question",
        source="original",
        gate="verification",
        reason="documented",
        at="2026-12-16T10:00:00Z",
        regime="unstratified",
        region=dict(side="long"),
        cost_sensitivity=None,
        instability=None,
        evidence=dict(receipt="original"),
    )
    events = {}
    m.event(events, **fields)
    m.event(events, **fields)
    assert len(events) == 1
    assert m.history_index({}, {}, events)["event"][kind] == list(events)
    fields["evidence"]["receipt"] = "changed"
    with pytest.raises(ValueError, match="CONFLICT"):
        m.event(events, **fields)
    assert next(iter(events.values()))["evidence"]["receipt"] == "original"


def test_exclusions_and_gaps_are_not_failures(registration):
    sealed, _, _ = registration
    pair = sealed["prepared"]["plan"]["pairs"][0]
    events = {}
    row = pair["split"]["excluded"][0]
    link = dict(
        decision=row["decision"],
        booking=88,
        episode="old",
        windows={"60": dict(id="w", status="LATE"), "30": dict(status="MEASURED")},
    )
    cli._diagnostic_events(events, link, pair, "2026-12-16T01:02:03Z")
    assert [r["kind"] for r in events.values()] == ["EXIT_VETO", "DATA_GAP"]
    assert not list(events.values())[1]["evidence"]["common_exit"]


def test_report_rebuilt_and_tamper_checked(registration):
    sealed, _, planned = registration
    arm = next(iter(planned.values()))
    f = failure(arm)
    r = arm["record"]
    empty = m.finish(sealed, planned, {}, {}, {}, {})
    assert m.read_report(empty, empty, empty["sha256"])["events"] == {}
    assert all(
        arm["prior"]["history_status"] == "NO_HISTORY"
        for arm in empty["body"]["registrations"].values()
    )
    assert empty["body"]["diagnostic_input"][0]["development"] == ["10", "20"]
    original = deepcopy(planned)
    historical = {}
    cli._trial(historical, r, arm["region"], "a" * 64, search_space=arm["search_space"])
    report = m.finish(sealed, planned, historical, {f["failure_record_id"]: f}, {}, {})
    assert planned == original
    replay = report["body"]["registrations"][r["experiment_id"]]
    assert replay["record_ref"] == r["experiment_id"] and "record" not in replay
    assert replay["prior"]["failure"]["status"] == "RETEST_REASON_REQUIRED"
    assert report["body"]["index"]["family_gate"][r["strategy_family"] + "/POLICY_GATE"] == [
        f["failure_record_id"]
    ]
    assert all(
        a["prior"]["question"] == [r["experiment_id"]]
        for a in report["body"]["registrations"].values()
    )
    copy = json.loads(json.dumps(report))
    assert m.read_report(copy, report, report["sha256"])["authority"] == "NONE"
    copy["body"]["productive_apply_authorized"] = True
    copy["sha256"] = m.digest(copy["body"])
    with pytest.raises(ValueError, match="READBACK"):
        m.read_report(copy, report, copy["sha256"])
    other = m.planned_records(sealed, dict(r["artifacts"][0], digest="c" * 64))
    with pytest.raises(ValueError, match="EXISTING_EXPERIMENT"):
        m.finish(sealed, other, historical, {}, {}, {})
    with pytest.raises(ValueError, match="FAILURE_INDEX"):
        m.finish(sealed, planned, {}, {f["failure_record_id"]: f}, {}, {})
    historical[r["experiment_id"]]["hypothesis_id"] = "other"
    with pytest.raises(ValueError, match="TRIAL_INDEX"):
        m.finish(sealed, planned, historical, {}, {}, {})


def test_native_search_and_gap_remain_separate(case, monkeypatch):
    work, chain, _ = paper_session(monkeypatch, 1, 123)
    run = work / "offline-ddo-research" / chain["learning_digest"]
    result = cli.read_v1(run / "result.json")
    follow = result["follow_up"]
    archive = cli.NativeResearchExecutionArchiveV1(run / "native-archive")
    trials, events, failures = {}, {}, {}
    for item in chain["measurements"]:
        unit = archive.get(item["artifact_id"]).next_meta_input
        loop = unit.research_loop_record
        mem = m.experiments.canonical_record_payload(loop["experiment_record"])
        cli._trial(
            trials,
            mem,
            item["parameters"],
            item["artifact_id"],
            regime=loop["robustness_evidence"]["regime"],
            loop_status=loop["overall_status"],
            search_space=follow["search"]["candidates"][0]["search_space_id"],
        )
    monkeypatch.setattr(cli.spread.public, "_fetch_quote", lambda *a: pytest.fail("fresh quote"))
    history, _ = cli.spread.return_v1(
        cli.EvaluationReceiptArchiveV1(run),
        archive,
        follow["spread_return"]["contract"],
        follow["decision"],
        verify=True,
    )
    for _ in range(2):
        result = cli._follow(chain, follow, history[-1], trials, failures, events)
    assert len(result["choices"]) == 3 and len(failures) == 1
    assert result["choices"][1]["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
    assert result["choices"][2]["status"] == "PROPOSED"
    assert len(events) == 5
    follow["spread_return"]["times"]["search"] = "1970-01-01T00:00:00Z"
    with pytest.raises(ValueError, match="SEARCH_HANDOFF"):
        cli._follow(chain, follow, history[-1], trials, failures, events)
