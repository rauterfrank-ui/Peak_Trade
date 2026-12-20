"""Branch B only. Reverify scheduled originals and admit immutable offline research sources."""

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import time

from scripts.ops import prepare_scheduled_learning_v1 as source
from scripts.ops.slot1_capital_history_v1 import Slot1CapitalHistory
from scripts.ops.slot4_capital_history_v1 import Slot4CapitalHistory
from scripts.ops.slot2_capital_history_v1 import Slot2CapitalHistory
from scripts.ops.slot5_capital_history_v1 import Slot5CapitalHistory
from scripts.ops.paper_capital_history_v1 import episode_digest
from scripts.ops.slot_economics_returns_v1 import ShadowReturns, paper_returns
from scripts.ops.slot_economics_comparison_v1 import (
    ShadowCosts,
    paper_costs,
    comparison_scope,
    screen_series,
)
from scripts.ops.slot_economics_shadow_actions_v1 import ShadowActions
from scripts.ops.slot_economics_execution_v1 import PaperExecutions, shadow_execution
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.scheduled_test_slots_v1.__main__ import checked_run, github
from scripts.ops.scheduled_test_slots_v1.journal import (
    DURATION,
    SURFACES,
    Journal,
    require,
    selection,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    BRIDGE_CYCLE_LEDGER_FILENAME,
)

BRANCH = "SLOT_ECONOMICS_RESEARCH_V1"
STATE = Path.home() / ".local/state/peak_trade"
SOURCE = STATE / "scheduled-test-slots-v1"
STORE = STATE / "scheduled-slot-economics-v1"
APPROVAL = host.LocalApproval("Codex", "Frank")
ROLES = {
    1: "POTENTIAL_DEVELOPMENT",
    2: "SIMULATED_NET_CALIBRATION",
    4: "POTENTIAL_TRANSFER_REVIEW",
    5: "SIMULATED_NET_VALIDATION",
}
digest = host.canonical_digest_v1


def _utc(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(dt.tzinfo is not None and dt.utcoffset().total_seconds() == 0, "B_UTC_REQUIRED")
    return dt.timestamp()


def _pinned_rows(root, name, pins):
    # Exhaust both streams and check hashes before a packet can leave this reader.
    sha = hashlib.sha256()
    with source._input(root / name).open("rb") as stream:
        for line in stream:
            sha.update(line)
            if line.strip():
                yield json.loads(line)
    require(sha.hexdigest() == pins[name], "B_LEDGER_CHANGED")


def _shadow(root, slot, row, returned, capital=None):
    # The bundle verifier in _inspect has checked each typed cycle and its DDO linkage.
    # Retain the original time series independently of A's O4 selection and maturity.
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    evidence = shadow_evidence(root, slot, manifest_digest=row["manifest_digest"])
    if (
        slot == 4
        and capital is not None
        and evidence == root / "successor/evidence/observation/evidence"
    ):
        capital.verified_segment = evidence
    return _shadow_series(evidence, root.name, row, returned, slot, capital)


def _shadow_series(evidence, session, row, returned, slot, capital=None):
    manifest = source._input(evidence / "evidence_manifest.sha256").read_bytes()
    require(hashlib.sha256(manifest).hexdigest() == row["manifest_digest"], "B_MANIFEST_CHANGED")
    pins = {}
    for line in manifest.decode().splitlines():
        if line:
            checksum, name = line.split("  ", 1)
            require(name not in pins, "B_DUPLICATE_SOURCE")
            pins[name] = checksum
    start = source._read(evidence / "planned_actual_timestamps.json")["started_wall"]
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_end

    require(shadow_end(evidence, session, slot) <= returned, "B_SHORT_SHADOW_SESSION")
    marks = {}
    for mark in _pinned_rows(evidence, "market_data_sequence.jsonl", pins):
        seq = mark["sequence"]
        require(type(seq) is int and seq > 0 and seq not in marks, "B_DUPLICATE_MARK")
        marks[seq] = mark
    actions = ShadowActions(slot, session, row["instrument"])
    costs = ShadowCosts()
    returns = ShadowReturns(slot, start)
    if slot == 4 and capital is not None:
        capital.bind(evidence, pins)
    observations = []
    previous = 0
    for cycle in _pinned_rows(evidence, BRIDGE_CYCLE_LEDGER_FILENAME, pins):
        if capital is not None:
            capital.observe(cycle, evidence)
        capture = cycle.get("ddo_capture")
        if cycle.get("canonical_market_context_typed_estimate_present") is not True:
            require(cycle.get("fill") is None and cycle.get("fill_id") is None, "B_UNTYPED_FILL")
            continue
        require(
            isinstance(capture, dict)
            and capture["durable_ok"] is True
            and capture["unpersisted_record_count"] == 0,
            "B_DDO_UNCONFIRMED",
        )
        clock = cycle["shadow_decision_timing"]
        decided = _utc(clock["canonical_decision_time_utc"])
        seq = clock["market_sequence"]
        mark = marks[seq]
        require(
            type(seq) is int
            and seq > previous
            and cycle["session_id"] == session
            and cycle["instrument_id"] == mark["canonical_instrument_id"] == row["instrument"]
            and mark["venue_instrument_id"] == row["native"]
            and mark["mapping_digest"] == row["mapping_digest"]
            and mark["mark_price_field"] == "markPx"
            and Decimal(str(mark["mark_px"])) > 0
            and mark["event_ts_unix"] == clock["mark_event_ts_unix"]
            and mark["mark_receive_ts_unix"] == clock["mark_receive_ts_unix"]
            and clock["mark_event_ts_unix"]
            <= clock["mark_receive_ts_unix"]
            <= clock["decision_input_available_ts_unix"]
            <= clock["decision_cycle_ts_unix"]
            and start <= clock["decision_cycle_ts_unix"] <= decided <= returned
            and capture["record_ids"]
            and (
                previous
                or (
                    row["decision_ref"] in capture["record_ids"]
                    and _utc(row["decision_at"]) == decided
                )
            ),
            "B_SHADOW_OBSERVATION_MISMATCH",
        )
        previous = seq
        action = actions.observe(cycle)
        execution = shadow_execution(slot, cycle, action)
        returns.observe(cycle, action)
        observations.append(
            dict(
                cycle=capture["cycle_id"],
                ddo_record_ids=capture["record_ids"],
                price_basis_quote=mark.get("price_basis_quote"),
                simulated_fill=cycle.get("fill"),
                position_action=action,
                execution=execution,
                costs=costs.observe(cycle, action, execution),
                portfolio_ref=digest(cycle["portfolio_snapshot"])
                if cycle.get("portfolio_snapshot")
                else None,
                sequence=seq,
                clock=clock,
                mark=str(mark["mark_px"]),
                decision=cycle["decision_outcome"],
                scope=cycle.get("ranked_shadow_position_scope"),
                config=cycle["config_digest"],
                cycle_digest=digest(cycle),
                mark_digest=digest(mark),
            )
        )
    require(
        observations
        and len({o["cycle"] for o in observations}) == len(observations)
        and observations[0]["clock"]["mark_event_ts_unix"] == row["mark_event_ts_unix"]
        and observations[0]["clock"]["decision_input_available_ts_unix"]
        == row["input_available_ts_unix"],
        "B_DECISION_SERIES_UNBOUND",
    )
    return dict(
        kind="SHADOW_DECISION_INPUTS",
        started_at=start,
        manifest=row["manifest_digest"],
        selection=row["observed_selection"],
        mapping=row["mapping_digest"],
        first_decision=row["decision_ref"],
        decision_at=row["decision_at"],
        input_digest=row["input_digest"],
        semantic_digest=row["decision_digest"],
        observations=observations,
        account_returns=returns.result,
        outcome=None,
    )


def _paper(root, slot, row, returned, capital=None):
    start = source._read(root / "window.json")["started_at"]
    episodes = []
    closed_fills = set()
    executions = PaperExecutions(root, slot, row["episodes"])
    for item in row["episodes"]:
        # Read through the original accounting owner again, never trust a result/status file.
        m = source.read_paper_episode_outcome_v1(
            root, item["episode"], expected_lane_id=f"LANE_{slot}", include_decision_evidence=True
        )
        opening, closing = m["fill_bindings"]
        require(
            closing["fill_id"] not in closed_fills
            and m["outcome_digest"] == item["digest"]
            and m["episode_id"] == item["episode"]
            and m["session_id"] == root.name
            and m["lane_id"] == f"LANE_{slot}"
            and m["instrument_id"] == row["instrument"]
            and m["venue_native_id"] == row["native"]
            and m["currency"] == item["currency"]
            and opening["decision_id"] == item["opening_decision"]
            and closing["decision_id"] == item["closing_decision"]
            and opening["decision_observed_at_utc"] == item["decision_at"]
            and m["observed_at_utc"] == item["close_at"]
            and start
            <= _utc(item["decision_at"])
            <= _utc(opening["fill_event_at_utc"])
            <= _utc(closing["decision_observed_at_utc"])
            <= _utc(closing["fill_event_at_utc"])
            <= _utc(item["close_at"])
            <= returned,
            "B_EPISODE_CHANGED",
        )
        closed_fills.add(closing["fill_id"])
        episodes.append(
            dict(
                episode=item["episode"],
                source_digest=item["digest"],
                currency=m["currency"],
                observed_at=m["observed_at_utc"],
                fills=m["fill_bindings"],
                execution=executions.episode(m),
                realized=m["realized_pnl"],
                funding_signed=m["funding_pnl"],
                fees=m["fees"],
                slippage_in_fill=m["slippage_already_reflected_in_fill_prices"],
                net=m["simulated_net_pnl"],
            )
        )
        episodes[-1]["costs"] = paper_costs(episodes[-1])
    require(
        episodes
        and len({v["episode"] for v in episodes}) == len(episodes)
        and row["open_successor_excluded"] is True,
        "B_EPISODES_REQUIRED",
    )
    if capital is not None:
        capital.archive = getattr(executions, "archive", None)
    return dict(
        kind="SIMULATED_CLOSED_EPISODES",
        started_at=start,
        selection=row["initial_selection"],
        episodes=episodes,
        account_returns=paper_returns(slot, episodes, start),
        open_successor_excluded=True,
    )


@accounting_decimal_context_v1()
def _collect(run, slot, job, deadline, now, capital=None):
    generation_path = SOURCE / "inputs" / str(run.id) / "generation.json"
    if job["state"] not in {"RETURNED", "RECONCILED"}:
        return dict(status="NO_CONFIRMED_RETURN", job_state=job["state"], admitted=False)
    before = source._read(generation_path)
    row = source._inspect(SOURCE, run, slot, job, deadline, APPROVAL, now)
    if row["status"] in {"NO_CONFIRMED_RETURN", "NO_FILL", "OPEN_POSITION_ONLY", "PAPER_BLOCKED"}:
        return dict(status=row["status"], admitted=False)
    root = SOURCE / "receiver" / run.session(slot)
    binding = json.loads(job["binding"])
    if slot in (1, 4):
        require(row["status"] in {"O4_PENDING", "O4_DUE_UNVERIFIED"}, "B_SHADOW_SOURCE_REQUIRED")
        payload = _shadow(root, slot, row, job["updated"], capital)
    else:
        require(row["status"] == "CLOSED_EPISODES_FOR_REVIEW", "B_PAPER_SOURCE_REQUIRED")
        payload = _paper(root, slot, row, job["updated"], capital)
    require(
        binding["dispatch_at"] <= payload["started_at"] < deadline and job["updated"] <= now,
        "B_CLOCK_MISMATCH",
    )
    identity = dict(
        branch_id=BRANCH,
        contract_version={1: 5, 2: 4, 4: 5, 5: 4}[slot],
        run=run.identity(),
        slot=slot,
        session=run.session(slot),
        purpose=ROLES[slot],
        surface=SURFACES[slot],
    )
    generation = source._read(generation_path)
    require(
        generation == before
        and generation["identity"] == run.identity()
        and generation["selections"][f"LANE_{slot}"] == row["initial_selection"],
        "B_GENERATION_CHANGED",
    )
    packet = dict(
        identity=identity,
        generation_digest=digest(generation),
        ranking_digest=generation["ranking"],
        budget_usdc="25",
        budget_basis="POLICY_CEILING_ONLY",
        source_profile_digest=binding["profile_digest"],
        source_job_state=job["state"],
        source_job_reason=job["reason"],
        dispatched_at=binding["dispatch_at"],
        authority="NONE",
        scope="OFFLINE_SOURCE_ONLY",
        instrument=row["instrument"],
        native=row["native"],
        revision=run.sha,
        initial_selection=row["initial_selection"],
        binding_digest=digest(binding),
        returned_at=job["updated"],
        source=payload,
    )
    # Match the JSON representation that will be read back, including archived tuples.
    packet = json.loads(json.dumps(packet, allow_nan=False))
    return dict(key=digest(identity), packet=packet, content_digest=digest(packet))


def _paths():
    require(
        SOURCE == STATE / "scheduled-test-slots-v1"
        and STORE == STATE / "scheduled-slot-economics-v1"
        and SOURCE.resolve() == SOURCE
        and STORE.resolve() == STORE
        and not (STATE / "scheduled-learning-v1").is_symlink()
        and not (SOURCE / "PAUSE").is_symlink()
        and not (STORE / "PAUSE").is_symlink()
        and not (SOURCE / "PAUSE").exists()
        and not (STORE / "PAUSE").exists(),
        "B_PAUSED_OR_REDIRECTED",
    )
    require_nonlive_write_paths_v1(STORE)


def valid_first_attempt(receipt, run, *, parent=None):
    # JSON booleans and integral floats compare equal to scheduling integers.
    first = receipt.get("first_attempt_seen")
    # A capital measurement may arrive later, but can never precede its verified source.
    earliest = 1 if parent is None else parent["first_attempt_seen"]
    return type(first) is int and earliest <= first <= run.attempt


def _valid_known_at(receipt, returned_at, parent):
    known = receipt["known_at_unix"]
    return returned_at <= known <= time.time() and (
        parent is None or parent["known_at_unix"] <= known
    )


def _publish(case, run, slot, *, capital=False):
    _paths()
    require(type(run.attempt) is int and run.attempt >= 1, "B_READBACK_CONFLICT")
    folder = STORE / run.session(slot)
    if capital:
        require(
            slot in (1, 2, 4, 5)
            and case["packet"]["identity"]["session"] == run.session(slot)
            and case["packet"]["identity"]["lane"] == f"LANE_{slot}"
            and case["packet"]["identity"]["contract"] == f"B_CAPITAL_LANE_{slot}_V1",
            "B_CAPITAL_SCOPE",
        )
        folder = folder / "capital-v1"
    path = folder / (case["key"] + ".json")
    lock = folder / ".admission.lock"
    require_nonlive_write_paths_v1(folder, lock, path)
    for target in (lock, path):
        if target.exists() or target.is_symlink():
            source._regular(target)
    with exclusive_v1(lock):
        _paths()
        parent = None
        if capital:
            # The child has no independent admission path. Re-open the immutable parent.
            identity = case["packet"]["identity"]
            parent_key = digest(
                dict(
                    branch_id=BRANCH,
                    contract_version=5 if slot in (1, 4) else 4,
                    run=run.identity(),
                    slot=slot,
                    session=run.session(slot),
                    purpose=ROLES[slot],
                    surface=SURFACES[slot],
                )
            )
            parent = source._read(folder.parent / (parent_key + ".json"))
            require(
                parent["receipt_digest"]
                == digest({k: v for k, v in parent.items() if k != "receipt_digest"})
                and valid_first_attempt(parent, run)
                and parent["packet"]["returned_at"] == case["packet"]["returned_at"]
                and parent["packet"]["returned_at"] <= parent["known_at_unix"]
                and parent_key
                == parent["key"]
                == identity["parent_key"]
                == digest(parent["packet"]["identity"])
                and digest(parent["packet"])
                == parent["content_digest"]
                == identity["parent_digest"]
                and (
                    parent["packet"]["source"]["manifest"] == identity["manifest"]
                    if slot in (1, 4)
                    else episode_digest(parent["packet"]["source"]) == identity["episode_digest"]
                ),
                "B_CAPITAL_PARENT_READBACK_CONFLICT",
            )
        if path.exists():
            receipt = source._read(path)
        else:
            receipt = dict(**case, first_attempt_seen=run.attempt, known_at_unix=time.time())
            # An invalid first timestamp would permanently occupy the immutable key.
            require(
                _valid_known_at(receipt, case["packet"]["returned_at"], parent), "B_CLOCK_MISMATCH"
            )
            receipt["receipt_digest"] = digest(receipt)
            immutable_json_v1(path, receipt)
        require(
            receipt == source._read(path)
            and receipt["receipt_digest"]
            == digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
            and receipt["packet"] == case["packet"]
            and digest(receipt["packet"]) == receipt["content_digest"] == case["content_digest"]
            and receipt["key"] == case["key"]
            and valid_first_attempt(receipt, run, parent=parent)
            and _valid_known_at(receipt, case["packet"]["returned_at"], parent),
            "B_READBACK_CONFLICT",
        )
    return dict(
        status="ADMITTED_B_OFFLINE_SOURCE",
        admitted=True,
        key=case["key"],
        digest=case["content_digest"],
        known_at_unix=receipt["known_at_unix"],
    )


def _capital_result(capital, parent, run, publish, *, slot=1):
    try:
        child = capital.child(parent, run)
        measurement = child["packet"]
        summary = dict(
            status="SIMULATED",
            key=child["key"],
            digest=child["content_digest"],
            currency=measurement["currency"],
            clock=measurement["identity"]["clock"],
            simulated_bound_capital_hours=measurement["simulated_bound_capital_hours"],
            occupied_seconds=measurement["occupied_seconds"],
            right_censored=measurement["right_censored"],
            persisted=False,
        )
        if publish:
            saved = _publish(child, run, slot, capital=True)
            summary.update(persisted=True, known_at_unix=saved["known_at_unix"])
        return summary
    except Exception as exc:
        return dict(status="UNAVAILABLE", reason=host.reason(exc), persisted=False)


def _require_budget():
    budget = host.load_slot_entry_budget_v1(
        host.REPO / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"
    )
    require(
        budget.currency == "USDC"
        and budget.per_entry_notional_limit == budget.per_slot_reserved_notional_limit == 25
        and all(f"LANE_{i}" in budget.allowed_slot_ids for i in ROLES),
        "B_BUDGET_CHANGED",
    )


def _source_jobs(run):
    jobs, deadline = source._snapshot(Journal(SOURCE / "receiver"), run)
    require(
        deadline == run.created + 3600
        and DURATION == 7200
        and SURFACES == {1: "SHADOW", 2: "PAPER_EXCHANGE", 4: "SHADOW", 5: "PAPER_EXCHANGE"}
        and set(ROLES) == set(SURFACES)
        and set(jobs) in (set(ROLES), set(ROLES) | {3}),
        "B_SERIES_CHANGED",
    )
    # _snapshot verifies the four job identities and, for new runs, the frozen
    # assignments in the same transaction. Key 3 is the plan, never a B job.
    requested = selection(jobs[3]["requested"]) if 3 in jobs else ROLES
    selected = {slot: jobs[slot] for slot in ROLES if slot in requested}
    require(all(job["state"] != "NOT_REQUESTED" for job in selected.values()), "B_SERIES_CHANGED")
    return selected, deadline


def inspect_series(run_id, revision, *, publish=False):
    require(type(run_id) is int and run_id > 0, "B_RUN_REQUIRED")
    require(type(publish) is bool, "B_EXPLICIT_MODE_REQUIRED")
    _paths()
    host.clean_revision(revision)
    require(github("branches/main")["commit"]["sha"] == revision, "B_REVISION_CHANGED")
    status = source._read(SOURCE / "status.json")
    require(
        status["state"] == "POLL_OK"
        and status["revision"] == revision
        and 0 <= time.time() - _utc(status["utc"]) <= 180,
        "B_RECEIVER_STALE",
    )
    _require_budget()
    run = checked_run(run_id, revision)
    jobs, deadline = _source_jobs(run)
    results = {}
    scopes = {}
    for slot in ROLES:
        if slot not in jobs:
            results[str(slot)] = dict(status="NOT_REQUESTED", admitted=False)
            continue
        try:
            capital = None
            if slot == 1:
                capital = Slot1CapitalHistory()
            elif slot == 2:
                capital = Slot2CapitalHistory()
            elif slot == 4:
                capital = Slot4CapitalHistory()
            elif slot == 5:
                capital = Slot5CapitalHistory()
            case = _collect(run, slot, jobs[slot], deadline, time.time(), capital)
            if "packet" not in case:
                results[str(slot)] = case
                continue
            scope = comparison_scope(case["packet"])
            if publish:
                result = _publish(case, run, slot)
            else:
                result = dict(
                    status="B_SOURCE_VERIFIED",
                    admitted=False,
                    key=case["key"],
                    digest=case["content_digest"],
                )
            if capital is not None:
                result["account_returns"] = case["packet"]["source"]["account_returns"]
                result[f"slot{slot}_capital"] = _capital_result(
                    capital, case, run, publish, slot=slot
                )
            scopes[slot] = scope
        except Exception as exc:
            result = dict(status="BLOCKED", admitted=False, reason=host.reason(exc))
        results[str(slot)] = result
    return dict(
        branch_id=BRANCH,
        run_id=run.id,
        authority="NONE",
        slots=results,
        comparison=screen_series(jobs, scopes),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--admit-b", action="store_true")
    args = parser.parse_args()
    report = inspect_series(args.run_id, args.revision, publish=args.admit_b)
    print(json.dumps(report, sort_keys=True))
    return int(any(s["status"] == "BLOCKED" for s in report["slots"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
