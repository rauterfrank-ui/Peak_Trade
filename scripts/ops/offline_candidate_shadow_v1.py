"""Reopen one completed, separately copied scheduled case for prospective offline Shadow."""

from contextlib import nullcontext, contextmanager
from copy import deepcopy
from pathlib import Path
import re

from scripts.ops import admit_scheduled_learning_v1 as intake
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
from src.backtest.mv2_research_wiring_v1 import _scheduled_research_binding
from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.learning_research_chain_readback_v1 import read_learning_research_chain_v1
from src.experiments.scheduled_core_learning_v1 import _safe, _utc
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

require = intake.require


def _original(run, session, slot, row, item, root):
    """Use only the verify paths of the original DDO writers."""
    ledger = _safe(root, "ledger")
    require(ledger.is_dir(), "MISSING_LEDGER")
    if slot in (2, 5):
        outcome, lineage, source, _ = intake._paper(run, slot, row, item, session, root)

        def verify():
            return intake.paper.paper_episode_learning_handoff_v1(
                archive_root=session,
                episode_id=item["episode"],
                output_root=ledger,
                expected_lane_id=f"LANE_{slot}",
                verify=True,
            )

        return outcome, lineage, source, verify
    evidence = shadow_evidence(session, slot, manifest_digest=row["manifest_digest"])
    key = item["review_key"]
    archive = _safe(root, "o4")
    path = _safe(root, "outcome.json")
    inputs = dict(evidence_root=evidence, o4_mark_archive=archive, outcome_receipt=path)
    receipt = intake.shadow.reverify_shadow_outcome_receipt_v1(**inputs)
    selected = receipt["shadow_decision"]
    records, decision, fixture = intake.shadow._original_records(evidence, selected)
    require(
        not fixture
        and selected["decision_event_ref"] == row["decision_ref"]
        and selected["session_id"] == session.name
        and selected["repository_sha"] == run.sha
        and selected["shadow_manifest_sha256"] == row["manifest_digest"]
        and selected["decision_semantic_digest"] == row["decision_digest"]
        and selected["decision_input_digest"] == row["input_digest"],
        "SHADOW_SOURCE",
    )
    bundle, *_ = intake.shadow._evaluate(receipt, records, trading_epoch=decision.trading_epoch)
    expected = read_v1(_safe(ledger, f"shadow-ddo-learning/{key}/result.json"))["handoff_digest"]
    require(re.fullmatch("[a-f0-9]{64}", expected), "SHADOW_HANDOFF")

    def verify():
        return intake.shadow.shadow_ddo_learning_handoff_v1(
            root=ledger, cycle_key=key, expected_digest=expected, **inputs
        )

    return (
        bundle["outcome"],
        receipt["exact_content_digest"],
        (evidence, archive, path, ledger, key),
        verify,
    )


def deliver(archive, store, run, slot, key, *, instruction, trusted, minute=None):
    """One exact case on isolated copies. No receiver activation, data fetch or new admission."""
    event = deepcopy(dict(instruction=instruction, trusted=trusted, minute=minute))
    require(
        type(slot) is int
        and slot in (1, 2, 4, 5)
        and re.fullmatch("[a-f0-9]{64}", key)
        and digest_v1(event["instruction"]) == trusted,
        "SHADOW_DELIVERY",
    )
    require_nonlive_write_paths_v1(store, archive)
    for folder in (store, archive):
        require(
            folder.resolve() == folder
            and folder.is_dir()
            and not folder.is_relative_to(Path.home() / ".local/state/peak_trade"),
            "OFFLINE_COPY_REQUIRED",
        )
    require(
        not store.is_relative_to(archive) and not archive.is_relative_to(store), "SEPARATE_ARCHIVES"
    )
    session = _safe(archive, "receiver/" + run.session(slot))
    root = _safe(store, run.session(slot) + "/" + key)
    work = _safe(root, "research")
    require(
        root.is_dir()
        and read_v1(work / "chain.json")["source"]["session"] == run.session(slot)
        and digest_v1(read_v1(work / "chain.json")) == event["instruction"]["chain"],
        "SHADOW_PARENT",
    )
    report = intake.review.prepare(archive, run.sha, intake.APPROVAL, run)
    row = report["slots"][str(slot)]
    require(
        row["session"] == session.name
        and row["surface"] == intake.SURFACES[slot]
        and row["job_state"] in ("RETURNED", "RECONCILED")
        and row["policy"] == intake.gate.TEST_SOURCE_EXCLUDED
        and row["status"]
        == ("CLOSED_EPISODES_FOR_REVIEW" if slot in (2, 5) else "O4_DUE_UNVERIFIED"),
        "SHADOW_CASE",
    )
    (item,) = (i for i in row.get("episodes", [row]) if i["review_key"] == key)
    with _original_chain(run, session, slot, row, item, root) as chain:
        result = shadow.advance(work, chain, **event)
        if result["status"] == "VERIFIED":
            result["observation"] = observation(work, result)
        return result


@contextmanager
def _original_chain(run, session, slot, row, item, root):
    """Keep the original admission and its lease scoped to the cold read."""
    work = _safe(root, "research")
    profile = session / "LANE_1/slot.json" if slot == 1 else session / "slot-gebunden.json"
    scope = intake.ranked_shadow_observation_scope_v1(profile) if slot in (1, 4) else nullcontext()
    with intake.exclusive_v1(_safe(root, ".lock")), scope as bound:
        if slot in (1, 4):
            require(
                bound
                and bound.session == session.name
                and bound.instrument.native_id == row["native"]
                and bound.instrument.lane_id == f"LANE_{slot}",
                "SHADOW_SCOPE_CHANGED",
            )
        packet = read_v1(_safe(root, "admitted.json"))
        require(
            packet["binding"] == read_v1(_safe(root, "first-observed.json")), "OBSERVATION_CHANGED"
        )
        prepared = _original(run, session, slot, row, item, root)
        # Reconstruct the original immutable packet. Both files must already exist and match.
        restored = intake._consume(run, slot, row, item, root, prepared)
        evidence = packet["learning_evidence"]
        require(
            restored["evidence_digest"] == evidence["content_hash"]
            and read_v1(_safe(root, "admitted.json")) == packet,
            "ADMISSION_CHANGED",
        )
        outcome, _, source, _ = prepared
        b = packet["binding"]
        case = intake.gate._ScheduledCase(
            b["surface"],
            source,
            b["provenance"],
            b["decision"],
            outcome["code_sha"],
            outcome["config_hash"],
        )
        token = intake.gate._scheduled_case.set(case)
        selected = _scheduled_research_binding.set((b["instrument"], evidence["content_hash"]))
        try:
            intake.gate.require_self_learning_provenance_eligibility_v1(outcome)
            chain = read_learning_research_chain_v1(work, evidence["content_hash"])
            require(chain["source"]["admission"] == digest_v1(packet), "SHADOW_ADMISSION")
            yield chain
        finally:
            _scheduled_research_binding.reset(selected)
            intake.gate._scheduled_case.reset(token)


def observation(work, result):
    """Bind the owner-verified result to the original question for next-generation intake."""
    plan = read_v1(_safe(work, "candidate-shadow/plan.json"))
    measurement = read_v1(_safe(work, "candidate-shadow/measurement.json"))
    ready = read_v1(_safe(work, "candidate-shadow/ready.json"))
    require(
        result["status"] == "VERIFIED"
        and result["result"] == ready
        and result["plan"] == ready["plan"] == measurement["plan"] == digest_v1(plan)
        and digest_v1(measurement) == ready["candidate_shadow_evidence"],
        "CANDIDATE_RETURN",
    )
    return dict(
        kind="candidate",
        known_ns=_utc(ready["known"]).value,
        plan=plan,
        measurement=measurement,
        ready=ready,
    )
