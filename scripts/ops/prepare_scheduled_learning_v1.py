"""Read-only evidence preflight for one scheduled series. Never admits, starts or ingests."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    shadow_o4_window_start_v1,
)
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.scheduled_test_slots_v1.__main__ import checked_run
from scripts.ops.scheduled_test_slots_v1.journal import (
    DURATION,
    paper_end,
    SURFACES,
    Journal,
    ROLES as SLOT_ROLES,
    assignments,
    plan_for,
    TRANSITIONS,
    require,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)
from src.capture_timestamp_v1 import capture_order_key_v1
from src.learning.deterministic_decision_outcome_v0.enums_v0 import (
    NET_PNL_QUOTE_CURRENCY_V1,
    SIMULATED_POSITION_LIFECYCLE_V1,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    TEST_SOURCE_EXCLUDED,
    require_learning_surface_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (
    closed_paper_episode_ids_v1,
    read_paper_episode_outcome_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    parse_preregistration_contract_v1,
)
from src.ops.ranked_slot_run_source_v1 import (
    read_ranked_paper_slot_v1,
    read_ranked_run_slot_v1,
    read_recorded_paper_slot_v1,
)

ROLES = {s: SLOT_ROLES[s] for s in SURFACES}


def _review_key(run, slot, ref, metric, horizon):
    # The source digest stays separate so conflicting content keeps the same review key.
    return host.canonical_digest_v1(
        dict(
            series=run.identity(),
            session=run.session(slot),
            surface=SURFACES[slot],
            reference=ref,
            metric=metric,
            horizon=horizon,
        )
    )


def _regular(path):
    require(
        path.is_file() and path.resolve() == path and path.stat().st_nlink == 1,
        "UNBOUND_SOURCE_FILE",
    )
    return path


def _input(path):
    # Only immutable source reads participate. The receiver journal is a
    # shared, mutable transaction database, not a per-run evidence file.
    from src.experiments.scheduled_learning_continuation_v1 import original_source

    return original_source(_regular(path))


def _read(path):
    return json.loads(_input(path).read_bytes())


def _snapshot(queue, run, *, exact_attempt=False):
    """Use a read transaction only. In particular do not call sweep, change, or drive."""
    uri = _regular(queue.db).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        owners = db.execute("SELECT * FROM host").fetchall()
        require(len(owners) == 1 and owners[0]["root"] == str(queue.root), "TEST_HOST_MISMATCH")
        owner = owners[0]
        if run is None:
            return [r[0] for r in db.execute("SELECT id FROM runs ORDER BY id")]
        rows = Journal._verify(db, run)
        source = db.execute("SELECT * FROM runs WHERE id=?", (run.id,)).fetchone()
        deadline = run.created + owner["max_age"]
        require(
            0 < owner["max_age"] <= 86400
            and owner["activated"] <= run.created <= time.time()
            and source["deadline"] == deadline
            and 1 <= source["first_attempt"] <= run.attempt
            and (not exact_attempt or source["first_attempt"] == run.attempt),
            "SCHEDULE_OR_DEADLINE_MISMATCH",
        )
        for slot, row in rows.items():
            row["events"] = [
                dict(e)
                for e in db.execute(
                    "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
                    (run.id, slot),
                )
            ]
        plan = plan_for(db, run)
        if plan:
            rows[3] = plan
        return rows, deadline


def _binding(base, run, slot, row, deadline, approval):
    state = "QUEUED"
    last = run.created
    for event in row["events"]:
        require(
            event["state"] in TRANSITIONS.get(state, ()) and last <= event["at"] <= time.time(),
            "INVALID_JOB_HISTORY",
        )
        last, state = event["at"], event["state"]
    require(
        state == row["state"]
        and last == row["updated"]
        and row["events"][-1]["reason"] == row["reason"],
        "UNCONFIRMED_RETURN",
    )
    binding = json.loads(row["binding"])
    cfg = binding["config"]
    first_start = next(e["at"] for e in row["events"] if e["state"] == "STARTING")
    require(
        binding["scope"] == host.SCOPE
        and binding["local_approval"] == host.approval_digest(approval, run, slot)
        and run.created <= binding["dispatch_at"] < deadline
        and binding["dispatch_at"] <= first_start
        and cfg["session_id"] == run.session(slot)
        and cfg["lane"] == f"LANE_{slot}"
        and cfg["surface"] == SURFACES[slot]
        and cfg["authority"] == "NONE"
        and (slot != 5 or cfg["independent_slot5_session"] == run.session(slot)),
        "SLOT_OR_APPROVAL_MISMATCH",
    )
    parent = base / "inputs" / str(run.id)
    generation = _read(parent / "generation.json")
    require(
        generation["identity"] == run.identity()
        and re.fullmatch(r"capture-[0-9a-f]{32}", generation["folder"])
        and type(generation["round"]) is int
        and generation["round"] > 0,
        "FOREIGN_GENERATION",
    )
    capture = parent / generation["folder"]
    record = _read(capture / "market-capture.json")
    started = datetime.fromisoformat(record["started_at_utc"].replace("Z", "+00:00"))
    require(
        started.tzinfo is not None
        and run.created
        <= started.timestamp()
        <= record["final_observed_unix"]
        <= binding["dispatch_at"]
        and record["revision"] == run.sha
        and record["final_cap21_round"] == generation["round"]
        and record["source"] == "PUBLIC_OKX_EEA_FUTURES_AND_SWAP"
        and not record["missing_collections"]
        and record["private_gets"] == record["orders_sent"] == record["permits_created"] == 0,
        "CAPTURE_NOT_BOUND",
    )
    source = cfg["n5_source"]
    if "schedule_task" in binding:
        from src.learning.stunde_null_schedule_receiver_v1 import checked_projection

        topology, selection = checked_projection(base, run, slot, binding, generation, first_start)
    else:
        topology = capture / "topology"
        selection = generation["selections"][cfg["lane"]]
    paths = (topology, capture / "ranking", capture / f"cap21-{generation['round']}")
    require(
        source["repository_sha"] == run.sha
        and source["selection_digest"] == selection
        and all(
            path.is_dir() and path.resolve() == path and str(path) == source[key]
            for path, key in zip(
                paths, ("topology_root", "ranking_root", "universe_root"), strict=True
            )
        ),
        "FOREIGN_N5_ROOT",
    )
    from src.experiments.scheduled_learning_continuation_v1 import (
        original_manifest,
        original_source,
    )

    topology, ranking, universe = paths
    assignment = topology / "durable_lane_assignment_v1"
    original_source(assignment / "selection_publication_completed_v1.json")
    for folder in (assignment, topology / cfg["lane"], ranking, universe):
        original_manifest(folder / "MANIFEST.sha256")
    if slot in (2, 5):
        original, _ = read_ranked_paper_slot_v1(cfg)
    else:
        original = read_ranked_run_slot_v1(cfg)
    require(
        original.global_assignment
        and original.selection.ranking_integrity_digest == generation["ranking"],
        "RANKING_MISMATCH",
    )
    original.require_current_v1(binding["dispatch_at"])
    if slot == 4:
        original.require_current_v1(binding["dispatch_at"] + DURATION)
    return binding


def _shadow(root, cfg, run, slot, dispatch, as_of, approval):
    path = root / "LANE_1/slot.json" if slot == 1 else root / "slot-gebunden.json"
    host.verify_profile(_input(path), cfg)
    prepared = read_ranked_run_slot_v1(_read(path))
    require(
        (prepared.independent_shadow_session if slot == 1 else prepared.prepared_slot4_session)
        == root.name,
        "SHADOW_PROFILE_MISMATCH",
    )
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence, shadow_end

    evidence = shadow_evidence(root, slot)
    require(evidence.resolve() == evidence, "FOREIGN_SHADOW_ROOT")
    from src.experiments.scheduled_learning_continuation_v1 import original_manifest

    original_manifest(evidence / "evidence_manifest.sha256")
    checked = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_first_typed_shadow_decision=True
    )
    require(
        checked.verified
        and not checked.incomplete
        and checked.verdict == "PASS"
        and checked.typed_ddo_requirement_met
        and checked.selected_shadow_decision,
        "TYPED_SHADOW_REQUIRED",
    )
    prereg = parse_preregistration_contract_v1(_read(evidence / "prereg.json"))
    require(
        not prereg.fixture_non_authoritative
        and prereg.session_id == root.name
        and prereg.expected_repository_sha == run.sha
        and prereg.planned_duration_seconds == DURATION
        and prereg.operator_identity == approval.operator
        and prereg.approval_identity == approval.approval
        and prereg.no_orders
        and prereg.no_live
        and prereg.no_testnet,
        "SHADOW_PREREGISTRATION_MISMATCH",
    )
    decision = checked.selected_shadow_decision
    timing = _read(evidence / "planned_actual_timestamps.json")
    config = _read(evidence / "config_snapshot.json")
    session = _read(evidence / "session_manifest.json")
    assignment = decision["n5_assignment"]
    require(
        config.get("use_real_network") is True
        and config["schema"] == "productive_wallclock_runtime_v1"
        and session["paper_execution"] is False
        and session["mark_price_field"] == "markPx"
        and session["book_receive_clock"] == "unix_seconds"
        and session["n5_assignment"] == assignment
        and decision["lane_id"] == cfg["lane"]
        and decision["session_id"] == root.name
        and decision["repository_sha"] == run.sha
        and decision["canonical_instrument_id"] == cfg["canonical_instrument_id"]
        and decision["venue_instrument_id"] == cfg["native_instrument_id"]
        and hashlib.sha256(_input(evidence / "evidence_manifest.sha256").read_bytes()).hexdigest()
        == decision["shadow_manifest_sha256"],
        "SHADOW_SOURCE_MISMATCH",
    )
    if slot == 1:
        require(assignment["independent_shadow_session"] == root.name, "SHADOW_REFRESH_MISMATCH")
    else:
        require(
            all(
                assignment[k] == cfg["n5_source"][k] for k in ("transition_id", "selection_digest")
            ),
            "SHADOW_SELECTION_MISMATCH",
        )
    at = decision["decision_event_time_utc"]
    start = shadow_o4_window_start_v1(at)
    end = start + timedelta(hours=2)
    # Compare the original event against the recorded wall clock without
    # rounding the event to a datetime microsecond or a float Unix timestamp.
    whole, nanos = capture_order_key_v1(at)
    decision_wall = Decimal(int(whole.timestamp())) + Decimal(nanos).scaleb(-9)
    require(
        timing["planned_duration_seconds"] == DURATION
        and dispatch <= timing["started_wall"] <= as_of
        and Decimal(str(timing["started_wall"]))
        <= decision_wall
        <= Decimal(str(min(as_of, shadow_end(evidence, root.name, slot)))),
        "SHADOW_WINDOW_MISMATCH",
    )
    return dict(
        status="O4_PENDING"
        if as_of < end.replace(tzinfo=timezone.utc).timestamp()
        else "O4_DUE_UNVERIFIED",
        review_key=_review_key(
            run, slot, decision["decision_event_ref"], "MARK_LOG_RETURN", "O4:2:PT1H"
        ),
        horizon="N_BARS",
        bars=2,
        interval="PT1H",
        basis="O4_BAR_CLOSE_FINALIZED",
        family="MARK_PRICE",
        unit="DIMENSIONLESS_LOG_RETURN",
        mark_event_ts_unix=decision["mark_event_ts_unix"],
        mark_receive_ts_unix=decision["mark_receive_ts_unix"],
        input_available_ts_unix=decision["decision_input_available_ts_unix"],
        decision_at=at,
        decision_ref=decision["decision_event_ref"],
        decision_digest=decision["decision_semantic_digest"],
        input_digest=decision["decision_input_digest"],
        manifest_digest=decision["shadow_manifest_sha256"],
        mapping_digest=decision["mapping_digest"],
        observed_selection=assignment["selection_digest"],
        measurement_start=start.isoformat() + "Z",
        measurement_end=end.isoformat() + "Z",
        known_at=None,
    )


def _paper(root, cfg, run, slot, status):
    profile = _read(root / "paper-profile.json")
    original = read_recorded_paper_slot_v1(profile)
    require(
        profile["repository_sha"] == run.sha
        and profile["duration_seconds"] == DURATION
        and profile["execution_environment"] == "INTERNAL_SIMULATED_EXECUTION"
        and profile["venue_order_transport"] is False
        and profile["authority"] == "NONE"
        and original.lane_id == cfg["lane"],
        "PAPER_PROFILE_MISMATCH",
    )
    last = _read(root / "closeout.json").get("last_booking")
    if status == "WINDOW_ENDED_BEFORE_FIRST_FILL":
        require(
            last is None and not (root / "opening-fill.json").exists(), "UNEXPECTED_OPENING_FILL"
        )
        return dict(status="NO_FILL", episodes=[])
    if status == "BLOCKED":
        return dict(status="PAPER_BLOCKED", episodes=[])
    require(status == "WINDOW_ENDED_OCCUPIED", "PAPER_RETURN_MISMATCH")
    from src.experiments.scheduled_learning_continuation_v1 import original_manifest

    _input(root / "opening-fill.json")
    if not last or last["status"] != "NET_REVERSAL_BOOKED":
        return dict(status="OPEN_POSITION_ONLY", episodes=[])
    original_manifest(root / "MANIFEST.sha256")
    episodes = []
    for eid in closed_paper_episode_ids_v1(root):
        m = read_paper_episode_outcome_v1(
            root, eid, expected_lane_id=cfg["lane"], include_decision_evidence=True
        )
        opening, closing = m["fill_bindings"]
        require(
            m["repository_sha"] == run.sha
            and m["authority"] == "NONE"
            and m["session_id"] == root.name
            and m["lane_id"] == cfg["lane"]
            and m["episode_id"] == eid
            and m["instrument_id"] == cfg["canonical_instrument_id"]
            and m["venue_native_id"] == cfg["native_instrument_id"]
            and opening["episode_fill_role"] == "OPEN"
            and closing["episode_fill_role"] == "CLOSE"
            and all(
                isinstance(f.get("decision_evidence"), dict)
                and f["decision_evidence"]["schema"] == "paper_original_decision_cursor.v1"
                and f["decision_evidence"]["scope"]
                == "ORIGINAL_ASSESSMENT_AND_POST_DECISION_CURSOR"
                and f["decision_evidence"]["cursor"]
                for f in (opening, closing)
            )
            and opening["fill_id"] != closing["fill_id"]
            and m["execution_environment"] == "INTERNAL_SIMULATED_EXECUTION"
            and m["currency"] == original.quote_currency,
            "PAPER_EPISODE_MISMATCH",
        )
        realized, funding, fees, slippage, net = (
            Decimal(m[k])
            for k in (
                "realized_pnl",
                "funding_pnl",
                "fees",
                "slippage_already_reflected_in_fill_prices",
                "simulated_net_pnl",
            )
        )
        require(
            all(v.is_finite() for v in (realized, funding, fees, slippage, net))
            and fees >= 0
            and slippage >= 0
            and realized + funding - fees == net,
            "PAPER_COST_MISMATCH",
        )
        episodes.append(
            dict(
                review_key=_review_key(
                    run, slot, eid, NET_PNL_QUOTE_CURRENCY_V1, SIMULATED_POSITION_LIFECYCLE_V1
                ),
                episode=eid,
                opening_decision=opening["decision_id"],
                closing_decision=closing["decision_id"],
                decision_at=opening["decision_observed_at_utc"],
                close_at=m["observed_at_utc"],
                currency=m["currency"],
                digest=m["outcome_digest"],
                known_at=None,
            )
        )
    require(
        episodes and len({e["episode"] for e in episodes}) == len(episodes),
        "MISSING_OR_DUPLICATE_CLOSE",
    )
    return dict(
        status="CLOSED_EPISODES_FOR_REVIEW",
        horizon=SIMULATED_POSITION_LIFECYCLE_V1,
        metric=NET_PNL_QUOTE_CURRENCY_V1,
        open_successor_excluded=True,
        episodes=episodes,
    )


def _abort_reason(root, slot, reason):
    """The journal authenticates the manifest. Never use a free-standing shutdown file."""
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    evidence = shadow_evidence(root, slot)
    manifest = _regular(evidence / "evidence_manifest.sha256").read_bytes()
    require(
        reason == "ABORT_MANIFEST_SHA256=" + hashlib.sha256(manifest).hexdigest(),
        "ABORT_MANIFEST_CHANGED",
    )
    pins = {}
    for line in manifest.decode().splitlines():
        pin, name = line.split("  ", 1)
        require(name not in pins, "DUPLICATE_ABORT_SOURCE")
        pins[name] = pin

    def pinned(name):
        data = _regular(evidence / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == pins.get(name), "ABORT_SOURCE_CHANGED")
        return json.loads(data)

    session = pinned("session_manifest.json")
    shutdown = pinned("shutdown_reason.json")
    require(
        session["session_id"] == root.name
        and session["lane_id"] == f"LANE_{slot}"
        and shutdown["state"] == "ABORTED",
        "ABORT_SCOPE",
    )
    trigger = shutdown.get("killstate", {}).get("last_trigger")
    return (
        trigger
        if isinstance(trigger, str) and re.fullmatch("[A-Z0-9_]+", trigger)
        else "ABORT_TRIGGER_UNPROVEN"
    )


@accounting_decimal_context_v1()
def _inspect(base, run, slot, row, deadline, approval, now):
    if row["state"] not in ("RETURNED", "RECONCILED"):
        # A terminal rejection is useful diagnostic evidence, never a measurement.
        reason = row["reason"] or row["state"]
        if slot in (1, 4) and row["state"] == f"SHADOW{slot}_ABORT_VERIFIED":
            trigger = _abort_reason(base / "receiver" / run.session(slot), slot, reason)
            reason = f"{row['state']}:{trigger}:{reason}"
        elif row["state"].endswith("_VERIFIED"):
            reason = f"{row['state']}:{reason}"
        return dict(status="NO_CONFIRMED_RETURN", reason=reason)
    binding = _binding(base, run, slot, row, deadline, approval)
    return _completed(base, run, slot, binding, row["reason"], row["updated"], now, approval)


@accounting_decimal_context_v1()
def _completed(base, run, slot, binding, reason, updated, now, approval):
    """Check original archives, also before the private journal accepts a return."""
    cfg = binding["config"]
    root = base / "receiver" / run.session(slot)
    require(root.resolve() == root and root.is_dir(), "FOREIGN_SESSION")
    if slot in (2, 5):
        for path in (
            host.profile_path(root),
            root / "paper-profile.json",
            root / "window.json",
            root / "closeout.json",
        ):
            _input(path)
        from src.experiments.scheduled_learning_continuation_v1 import original_source
        from src.ops.bounded_peaktrade_system_composition_v1.paper_funding_source_v1 import (
            observe_opening_sources,
        )

        with observe_opening_sources(original_source):
            outcome = host.read_completion(
                slot, root, cfg, run.sha, binding["profile_digest"], binding["dispatch_at"]
            )
        require(reason == outcome, "CLOSEOUT_CHANGED")
        if outcome != "BLOCKED":
            require(
                paper_end(root, _read(root / "window.json")["started_at"], DURATION, run.sha)
                <= updated,
                "PREMATURE_PAPER_RETURN",
            )
        details = _paper(root, cfg, run, slot, outcome)
    else:
        require(reason == "SHADOW_BUNDLE_VERIFIED", "SHADOW_RETURN_REQUIRED")
        details = _shadow(root, cfg, run, slot, binding["dispatch_at"], now, approval)
        if binding.get("guard_receipt"):
            try:
                gate = _read(root.with_name(root.name + "-preflight.json"))
                require(
                    host.canonical_digest_v1(gate) == binding["guard_receipt"]
                    and gate["run"] == run.identity()
                    and gate["session"] == root.name
                    and gate["preflight"] == "PASSED"
                    and gate["authority"] == "NONE",
                    "GUARD_RECEIPT",
                )
                details["starter_guard"] = gate
            except (OSError, ValueError, TypeError, KeyError):
                details["starter_guard"] = dict(status="UNVERIFIED")
        if "forecast" in binding:
            pin = binding["forecast"]
            if pin.get("status") == "FROZEN":
                stamp = datetime.fromisoformat(pin["sealed_at"].replace("Z", "+00:00"))
                require(
                    stamp.tzinfo is not None
                    and run.created <= stamp.timestamp() <= binding["dispatch_at"]
                    and re.fullmatch("[0-9a-f]{64}", pin["digest"]),
                    "FORECAST_PIN",
                )
            details["forecast"] = pin
    return dict(
        instrument=cfg["canonical_instrument_id"],
        native=cfg["native_instrument_id"],
        initial_selection=cfg["n5_source"]["selection_digest"],
        **details,
    )


def prepare(base, revision, approval, run=None):
    """Report only. Trust neither a directory listing nor the starter exit code as evidence."""
    require(
        base.is_absolute()
        and base.resolve() == base
        and re.fullmatch("[0-9a-f]{40}", revision)
        and approval.operator.strip()
        and approval.approval.strip(),
        "EXPLICIT_SERIES_REQUIRED",
    )
    require(
        run is None or (run.sha == revision and type(run.id) is int and run.id > 0),
        "WRONG_SERIES_REVISION",
    )
    require(
        set(ROLES) == set(SURFACES) == {1, 2, 4, 5} and DURATION == 7200, "SCHEDULED_SCOPE_CHANGED"
    )
    queue = Journal(base / "receiver")
    data = _snapshot(queue, run)
    now = time.time()
    report = dict(
        schema="scheduled_learning_preflight.v1",
        revision=revision,
        run_id=run.id if run else None,
        authority="NONE",
        admitted=False,
        reviewed_at_utc=datetime.fromtimestamp(now, timezone.utc).isoformat(),
        learning_state_written=False,
        optimization_input=False,
        slots={},
    )
    if run is None:
        report["available_run_ids"] = data
    elif 3 in data[0]:
        plan = data[0][3]
        report["assignments"] = [
            dict(a, session=run.session(a["slot"]), deadline=data[1])
            for a in assignments(plan["requested"])
        ]
        # A diagnostic is never passed to a measurement or an optimizer.
        item = dict(
            surface="TESTNET",
            role=SLOT_ROLES[3],
            session=run.session(3),
            admitted=False,
            authority="NONE",
            learning_export=False,
            job_state=plan["state"],
            status=plan["state"],
        )
        if plan["state"] == "RETURNED":
            try:
                from scripts.ops.scheduled_test_slots_v1.testnet import readback

                result = readback(queue, run, plan, data[1], now)
                current, deadline = _snapshot(queue, run)
                require(current.get(3) == plan and deadline == data[1], "TESTNET_READBACK_CHANGED")
                item.update(
                    status="TESTNET_DIAGNOSTIC",
                    native=result["instrument"],
                    terminal=result["terminal"],
                    diagnostic=result["diagnostic"],
                    source=result["source"],
                )
            except Exception:
                # Never expose private host data or suppress the four independent slots.
                item.update(status="SOURCE_REVIEW_BLOCKED")
        report["slots"]["3"] = item
    for slot, surface in SURFACES.items():
        try:
            require_learning_surface_v1(surface)
        except ValueError as exc:
            require(str(exc) == TEST_SOURCE_EXCLUDED, "UNEXPECTED_LEARNING_POLICY")
        else:
            raise ValueError("LEARNING_POLICY_CHANGED_REVIEW_REQUIRED")
        row = data[0][slot] if run else None
        entry = dict(
            surface=surface,
            role=ROLES[slot],
            admitted=False,
            policy=TEST_SOURCE_EXCLUDED,
            session=row["session"] if row else None,
            job_state=row["state"] if row else None,
        )
        if row is None:
            entry["status"] = "SELECT_EXPLICIT_RUN" if data else "NO_NEW_RUN"
        else:
            if 3 in data[0] and slot not in data[0][3]["requested"]:
                entry.update(status="NOT_REQUESTED")
                report["slots"][str(slot)] = entry
                continue
            try:
                entry.update(_inspect(base, run, slot, row, data[1], approval, now))
            except Exception as exc:
                entry.update(status="SOURCE_REVIEW_BLOCKED", reason=host.reason(exc))
        report["slots"][str(slot)] = entry
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment-root", type=Path, required=True)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument("--run-id", type=int)
    args = parser.parse_args()
    approval = host.LocalApproval(args.operator, args.freigabe_identitaet)
    run = None
    if args.run_id is not None:
        require(args.run_id > 0, "INVALID_RUN_ID")
        run = checked_run(args.run_id, args.approved_sha)
    report = prepare(args.deployment_root, args.approved_sha, approval, run)
    print(json.dumps(report, indent=2, allow_nan=False))
    return 2 if any(r["status"] == "SOURCE_REVIEW_BLOCKED" for r in report["slots"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
