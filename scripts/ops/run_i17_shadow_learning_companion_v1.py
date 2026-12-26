"""Opt-in I17 Shadow runner with a bounded O4-to-DDO follow-up."""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
from time import sleep, time

from scripts.ops.run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1 import (
    _load_token,
)
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    require_learning_surface_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1, shadow_write_paths_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
    exclusive_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
    CANONICAL_PRODUCTIVE_DURATION_SECONDS,
    REAL_NETWORK_ENV,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    SOPH_I17,
    recorded_i17_shadow_instrument_v1,
    ranked_shadow_observation_scope_v1,
    ranked_shadow_scope_v1,
    require_i17_shadow_instrument_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_run_entrypoint_v1 import (
    run_productive_wallclock_session_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
    load_operator_go_contract_dict_v1,
    parse_operator_go_contract_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    load_preregistration_contract_dict_v1,
    parse_preregistration_contract_v1,
)


REPO = Path(__file__).resolve().parents[2]
_HOURS = 2
_POLL_SECONDS = 15
_MAX_END_AGE_SECONDS = 600
_PROFILE = "i17_shadow_learning_companion.v1"


def _isolated(path: Path) -> Path:
    if (
        not path.is_absolute()
        or path != path.resolve()
        or path.is_relative_to(REPO)
        or path.is_relative_to(Path.home() / ".local/state/peak_trade/deployments")
    ):
        raise ValueError("I17_COMPANION_ISOLATED_PATH_REQUIRED")
    return path


def _source_roots(root, evidence):
    _isolated(root)
    _isolated(evidence)
    if root.is_relative_to(evidence) or evidence.is_relative_to(root):
        raise ValueError("I17_COMPANION_SHADOW_AND_LEARNING_ROOTS_MUST_BE_SEPARATE")


def _load_prereg(path):
    return parse_preregistration_contract_v1(load_preregistration_contract_dict_v1(path))


def _instrument_binding(data, *, instrument):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
        strict_json_v1,
    )
    from src.research.offline_recorded_mark_horizon_source_v1 import recorded_mark_price_unit_v1

    binding = strict_json_v1(data)
    if not isinstance(binding, dict):
        raise ValueError("I17_COMPANION_O4_INSTRUMENT_BINDING_REQUIRED")
    if binding.get("lane_id") != instrument.lane_id:
        raise ValueError("PILOT_INSTRUMENT_BINDING_MISMATCH")
    recorded_mark_price_unit_v1(
        instrument_binding=binding,
        canonical_instrument_id=instrument.canonical_id,
        native_instrument_id=instrument.native_id,
    )
    return binding


def prepare_companion_v1(*, root, evidence, prereg, binding_path, retained=False):
    """Pin the future observation and keep its follow-up outside the source archive."""
    _source_roots(root, evidence)
    instrument = require_i17_shadow_instrument_v1(prereg.instrument_allowlist)
    if prereg.planned_duration_seconds != CANONICAL_PRODUCTIVE_DURATION_SECONDS or not re.fullmatch(
        r"[0-9a-f]{40}", prereg.expected_repository_sha
    ):
        raise ValueError("I17_COMPANION_CANONICAL_PREREGISTRATION_REQUIRED")
    data = binding_path.read_bytes()
    _instrument_binding(data, instrument=instrument)
    root.mkdir(mode=0o700, parents=retained, exist_ok=retained)
    with exclusive_v1(root / ".companion.lock"):
        binding = root / "instrument-binding.json"
        if binding.is_symlink() or (binding.exists() and binding.read_bytes() != data):
            raise ValueError("I17_COMPANION_INSTRUMENT_BINDING_CHANGED")
        if not binding.exists():
            durable_bytes_v1(binding, data)
        publish_v1(
            root / "companion.json",
            {
                "schema": _PROFILE,
                "authority": "NONE",
                "evidence_root": str(evidence),
                "session_id": prereg.session_id,
                "repository_sha": prereg.expected_repository_sha,
                "preregistration_digest": digest_v1(prereg.to_dict()),
                "fixture_non_authoritative": prereg.fixture_non_authoritative,
                "instrument_binding_sha256": sha256(data).hexdigest(),
            },
        )


def _verified_plan(root, profile):
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
        shadow_o4_window_start_v1,
    )
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
        strict_json_v1,
    )

    evidence = Path(profile["evidence_root"])
    _source_roots(root, evidence)
    verification = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_first_typed_shadow_decision=True
    )
    selected = verification.selected_shadow_decision
    if not verification.typed_ddo_requirement_met or selected is None:
        raise ValueError("I17_COMPANION_COMPLETE_TYPED_SHADOW_EVIDENCE_REQUIRED")
    if (
        selected["session_id"] != profile["session_id"]
        or selected["repository_sha"] != profile["repository_sha"]
    ):
        raise ValueError("I17_COMPANION_ORIGINAL_SESSION_MISMATCH")

    manifest = (evidence / "evidence_manifest.sha256").read_bytes()
    if sha256(manifest).hexdigest() != selected["shadow_manifest_sha256"]:
        raise ValueError("I17_COMPANION_SHADOW_MANIFEST_CHANGED")
    pins = {
        name: digest
        for digest, name in (line.split("  ", 1) for line in manifest.decode().splitlines() if line)
    }

    def pinned(name):
        path = evidence / name
        raw = path.read_bytes()
        if path.is_symlink() or sha256(raw).hexdigest() != pins.get(name):
            raise ValueError(f"I17_COMPANION_SOURCE_UNPROVEN:{name}")
        return strict_json_v1(raw)

    prereg = parse_preregistration_contract_v1(pinned("prereg.json"))
    instrument = recorded_i17_shadow_instrument_v1(
        prereg.instrument_allowlist, selected.get("lane_id")
    )
    if (
        digest_v1(prereg.to_dict()) != profile["preregistration_digest"]
        or prereg.fixture_non_authoritative is not profile["fixture_non_authoritative"]
    ):
        raise ValueError("I17_COMPANION_PREREGISTRATION_MISMATCH")
    if (
        selected["canonical_instrument_id"] != instrument.canonical_id
        or selected["venue_instrument_id"] != instrument.native_id
        or selected.get("lane_id") != instrument.lane_id
    ):
        raise ValueError("I17_COMPANION_ORIGINAL_SESSION_MISMATCH")
    if not profile["fixture_non_authoritative"]:
        config = pinned("config_snapshot.json")
        if (
            config.get("schema") != "productive_wallclock_runtime_v1"
            or config.get("use_real_network") is not True
        ):
            raise ValueError("I17_COMPANION_RECORDED_PUBLIC_SHADOW_REQUIRED")
    binding_path = root / "instrument-binding.json"
    if instrument.instrument_type == "SWAP" and (
        strict_json_v1(binding_path.read_bytes()).get("n5_assignment")
        != selected.get("n5_assignment")
        or not selected.get("n5_assignment")
    ):
        raise ValueError("I17_COMPANION_N5_ORIGINAL_MISMATCH")
    data = binding_path.read_bytes()
    if (
        binding_path.is_symlink()
        or sha256(data).hexdigest() != profile["instrument_binding_sha256"]
    ):
        raise ValueError("I17_COMPANION_INSTRUMENT_BINDING_CHANGED")
    if (
        _instrument_binding(data, instrument=instrument)["mapping_digest"]
        != selected["mapping_digest"]
    ):
        raise ValueError("I17_COMPANION_SHADOW_O4_MAPPING_MISMATCH")

    start = shadow_o4_window_start_v1(selected["decision_event_time_utc"])
    plan = {
        "authority": "NONE",
        "profile_digest": digest_v1(profile),
        "shadow_decision": selected,
        "n_bars": _HOURS,
        "window_start_utc": start.isoformat() + "Z",
        "window_end_utc": (start + timedelta(hours=_HOURS)).isoformat() + "Z",
    }
    publish_v1(root / "window-plan.json", plan)
    return evidence, plan


def _capture_o4(root, profile, plan, *, clock, pause, capture):
    from src.research.offline_recorded_mark_horizon_source_v1 import utc_seconds

    archive = root / "o4"
    if archive.is_symlink():
        raise ValueError("I17_COMPANION_O4_ARCHIVE_SYMLINK_FORBIDDEN")
    end = utc_seconds(plan["window_end_utc"])
    deadline = end + _MAX_END_AGE_SECONDS
    while not archive.exists():
        remaining = end + _POLL_SECONDS - clock()
        if remaining <= 0:
            break
        pause(min(_POLL_SECONDS, remaining))

    latest_error = None
    while archive.exists() or clock() < deadline:
        existing = archive.exists()
        try:
            return capture(
                output=archive,
                start_utc=plan["window_start_utc"],
                hours=plan["n_bars"],
                binding_path=root / "instrument-binding.json",
                binding_sha256=profile["instrument_binding_sha256"],
                repository_sha=profile["repository_sha"],
            )
        except (OSError, HTTPException, ValueError) as exc:
            transient = isinstance(exc, (OSError, HTTPException)) or (
                str(exc)
                in {
                    "UNFINALIZED_SOURCE_MINUTE",
                    "INCOMPLETE_ORIGINAL_MINUTE_COVERAGE",
                    "PUBLIC_MARK_HTTP_429",
                }
                or re.fullmatch(r"PUBLIC_MARK_HTTP_5\d\d", str(exc))
            )
            if existing or not transient:
                raise
            latest_error = exc
            remaining = deadline - clock()
            if remaining > 0:
                pause(min(_POLL_SECONDS, remaining))
    raise ValueError("I17_COMPANION_O4_CAPTURE_DEADLINE_REACHED") from latest_error


def finish_companion_v1(*, root, clock=time, pause=sleep, capture=None):
    """Resume from the sealed original, and verify the LearningState after ingestion."""
    require_learning_surface_v1("SHADOW")
    from scripts.ops.capture_offline_learning_mark_window_v1 import capture_public_mark_window_v1
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
        _shadow_outcome_receipt,
    )
    from scripts.ops.shadow_ddo_learning_handoff_v1 import shadow_ddo_learning_handoff_v1

    if capture is None:
        capture = capture_public_mark_window_v1

    _isolated(root)
    if not root.is_dir():
        raise ValueError("I17_COMPANION_ORIGINAL_ROOT_REQUIRED")
    with exclusive_v1(root / ".companion.lock"):
        profile = read_v1(root / "companion.json")
        if profile["schema"] != _PROFILE or profile["authority"] != "NONE":
            raise ValueError("I17_COMPANION_ORIGINAL_PROFILE_REQUIRED")
        evidence, plan = _verified_plan(root, profile)
        captured = _capture_o4(root, profile, plan, clock=clock, pause=pause, capture=capture)
        outcome_path = root / "shadow-outcome.json"
        receipt = _shadow_outcome_receipt(
            argparse.Namespace(
                evidence_root=evidence,
                o4_mark_archive=root / "o4",
                decision_event_ref=plan["shadow_decision"]["decision_event_ref"],
                n_bars=plan["n_bars"],
                max_end_age_seconds=_MAX_END_AGE_SECONDS,
                evaluated_at_utc=captured["available_at_utc"],
                verify_outcome_receipt=None,
                outcome_receipt_out=outcome_path,
            )
        )
        if receipt["shadow_decision"] != plan["shadow_decision"]:
            raise ValueError("I17_COMPANION_OUTCOME_SOURCE_MISMATCH")
        completion = root / "completion.json"
        existing = read_v1(completion) if completion.exists() or completion.is_symlink() else None
        handoff = shadow_ddo_learning_handoff_v1(
            root=root / "learning",
            cycle_key="i17",
            evidence_root=evidence,
            o4_mark_archive=root / "o4",
            outcome_receipt=outcome_path,
            expected_digest=existing["handoff_digest"] if existing else None,
        )
        publish_v1(completion, handoff)
        return handoff


def evaluate_retained_shadow_v1(*, root, evidence, binding_path, allow_public_capture=False):
    """Evaluate the sealed observation without starting or resuming its producer."""
    require_learning_surface_v1("SHADOW")
    from scripts.ops.capture_offline_learning_mark_window_v1 import capture_public_mark_window_v1

    _source_roots(root, evidence)
    prereg = _load_prereg(evidence / "prereg.json")
    if (allow_public_capture and prereg.fixture_non_authoritative) or Path(
        prereg.evidence_root
    ) != evidence:
        raise ValueError("I17_COMPANION_RECORDED_PUBLIC_SHADOW_REQUIRED")
    verified = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_first_typed_shadow_decision=True
    )
    if not verified.typed_ddo_requirement_met:
        raise ValueError("I17_COMPANION_COMPLETE_TYPED_SHADOW_EVIDENCE_REQUIRED")
    if not allow_public_capture and not (root / "o4").is_dir():
        raise ValueError("I17_COMPANION_RETAINED_O4_REQUIRED")
    prepare_companion_v1(
        root=root, evidence=evidence, prereg=prereg, binding_path=binding_path, retained=True
    )

    def offline_only(_query):
        raise ValueError("I17_COMPANION_RETAINED_O4_REQUIRED")

    capture = (
        capture_public_mark_window_v1
        if allow_public_capture
        else partial(capture_public_mark_window_v1, fetch_page=offline_only)
    )
    return finish_companion_v1(root=root, capture=capture)


def shadow_gvef(path, root, evidence, prereg, selection):
    from scripts.ops.nonlive_gvef_companion_v1 import paired_gvef, research_digest
    from scripts.ops.run_recurrent_offline_research_v1 import ResearchCampaignV1

    campaign = ResearchCampaignV1.model_validate_json(path.read_bytes())
    slot = campaign.slot
    instrument = require_i17_shadow_instrument_v1(prereg.instrument_allowlist)
    if (
        slot is None
        or slot.surface != "SHADOW"
        or slot.session_id != prereg.session_id
        or slot.instrument_id != instrument.canonical_id
        or slot.venue_native_id != instrument.native_id
        or (instrument.lane_id is not None and slot.lane_id != instrument.lane_id)
        or root.parent != campaign.shadow_follow_ups
        or not evidence.is_relative_to(campaign.shadow_runs)
        or not slot.starts_at.timestamp() <= time() < slot.ends_at.timestamp()
        or (selection and selection.selection.integrity_digest != slot.n5_selection_digest)
        or any(p.parent != root for p in campaign.shadow_follow_ups.glob("*/completion.json"))
    ):
        raise ValueError("I17_GVEF_SESSION_SCOPE_MISMATCH")
    inputs = campaign.research_inputs[slot.instrument_id]
    if not inputs:
        raise ValueError("I17_GVEF_ORIGINAL_RESEARCH_INPUT_REQUIRED")
    started_at = time()

    def digests():
        return [
            research_digest(entry, slot.instrument_id, "SHADOW", started_at) for entry in inputs
        ]

    originals = digests()

    def final():
        if digests() != originals or any(
            p.parent != root for p in campaign.shadow_follow_ups.glob("*/completion.json")
        ):
            raise ValueError("I17_GVEF_INPUT_OR_SOURCE_CHANGED")
        return campaign

    return paired_gvef(campaign, root / "gvef", final_campaign=final)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    run = modes.add_parser("run", help="Run an explicitly authorized I17 Shadow and its follow-up")
    observe = modes.add_parser("observe", help="Run only the authorized Shadow observation")
    evaluate = modes.add_parser("evaluate", help="Evaluate a retained Shadow observation")
    evaluate.add_argument(
        "--test-archive",
        action="store_true",
        help="Read retained O4 data offline, without starting Shadow or fetching data",
    )
    evaluate.add_argument("--evidence-root", type=Path, required=True)
    evaluate.add_argument("--o4-instrument-binding", type=Path, required=True)
    resume = modes.add_parser("resume", help="Continue the DDO follow-up of a sealed Shadow only")
    inspect = modes.add_parser(
        "check-entry-selection", help="Read the ranked Shadow slot and its Cap24 receipt offline"
    )
    inspect.add_argument("--ranked-slot-config", required=True, type=Path)
    prepare_restart = modes.add_parser(
        "prepare-ranked-restart",
        help="Recover the verified Slot 4 boundary in the original interrupted session offline",
    )
    prepare_restart.add_argument("--ranked-slot-config", required=True, type=Path)
    prepare_restart.add_argument("--evidence-root", required=True, type=Path)
    first_hit = modes.add_parser(
        "inspect-ranked-first-hit", help="Read one completed ranked Shadow first hit offline"
    )
    first_hit.add_argument(
        "--compare-pending-mark",
        action="store_true",
        help="Also compare the next archived mark before its cycle is recorded in either replay prefix",
    )
    first_hit.add_argument("--ranked-slot-config", required=True, type=Path)
    first_hit.add_argument("--evidence-root", required=True, type=Path)
    first_hit.add_argument(
        "--replay-evidence-root",
        type=Path,
        help="Compare a separately reproduced host stopped at this first hit",
    )
    first_hit.add_argument(
        "--market-sequence",
        type=int,
        help="Inspect a specific sequence. By default verify the complete prefix and inspect its last tick.",
    )
    for mode in (run, resume, evaluate):
        mode.add_argument("--companion-root", type=Path, required=True)
    run.add_argument(
        "--gvef-campaign", type=Path, help="Run the scoped GVEF companion alongside Shadow DDO"
    )
    run.add_argument("--o4-instrument-binding", type=Path, required=True)
    for mode in (run, observe):
        mode.add_argument("--preregistration", type=Path, required=True)
        mode.add_argument("--operator-go", type=Path, required=True)
        mode.add_argument("--authorization-artifact", type=Path, required=True)
        mode.add_argument("--confirm-token-file", type=Path)
        mode.add_argument("--evidence-root", type=Path, required=True)
        mode.add_argument("--fingerprint-ledger", type=Path, required=True)
        mode.add_argument("--expected-repository-sha", required=True)
        mode.add_argument(
            "--card-cap24-evidence-root",
            type=Path,
            help="Carry an existing verified Cap24 selection into the SOPH card",
        )
        mode.add_argument(
            "--card-selection-root",
            type=Path,
            help="Legacy input. A new SOPH entry requires --card-lane-sources.",
        )
        mode.add_argument(
            "--card-lane-sources",
            nargs=3,
            type=Path,
            metavar=("TOPOLOGY", "RANKING", "UNIVERSE"),
            help="Read the committed N5 slot assignment and its original ranking and universe",
        )
        mode.add_argument(
            "--ranked-slot-config", type=Path, help="Published N5 scope for a swap observation"
        )
    observe.add_argument("--slot4-websocket", action="store_true")
    observe.add_argument("--slot4-market-worker", action="store_true")
    observe.add_argument("--slot4-funding-websocket", action="store_true")
    observe.add_argument(
        "--restart-authorization",
        type=Path,
        help="Supervise this observation using the advance-bound successor grant",
    )
    observe.add_argument(
        "--restart-confirm-token-file",
        type=Path,
        help="File containing the successor confirmation token",
    )
    observe.add_argument(
        "--restart-worker", choices=("original", "successor"), help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    try:
        with ranked_shadow_observation_scope_v1(
            args.ranked_slot_config if args.mode == "observe" else None
        ) as bound:
            if args.mode == "observe" and (
                args.slot4_websocket or args.slot4_market_worker or args.slot4_funding_websocket
            ):
                if (
                    args.restart_authorization
                    or args.restart_confirm_token_file
                    or args.restart_worker
                ):
                    raise ValueError("SLOT4_WS_RESTART_REPLAY_UNSUPPORTED")
                if args.slot4_funding_websocket and not args.slot4_market_worker:
                    raise ValueError("SLOT4_FUNDING_WORKER_REQUIRED")
                if args.slot4_market_worker:
                    from src.ops.shadow_slot4_market_worker_v1 import require_observer

                    require_observer(bound, args.evidence_root)
                if args.slot4_websocket:
                    from src.ops.shadow_slot4_ws_v1 import require_slot4

                    require_slot4(bound)
            if args.mode == "evaluate" and args.test_archive:
                from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
                    offline_test_intake_v1,
                )

                with offline_test_intake_v1("SHADOW"):
                    return _dispatch(args, argv, parser)
            return _dispatch(args, argv, parser)
    except (ValueError, KeyError, OSError) as exc:
        print(str(exc))
        return 2


def _dispatch(args, argv, parser):
    try:
        if args.mode == "observe" and (
            args.restart_authorization or args.restart_confirm_token_file or args.restart_worker
        ):
            import sys
            from scripts.ops.shadow_restart_process_v1 import run_command

            return run_command(args, sys.argv[1:] if argv is None else argv)
        if args.mode in {"inspect-ranked-first-hit", "prepare-ranked-restart"}:
            from src.ops.ranked_shadow_first_purchase_v1 import (
                inspect_ranked_first_hit_v1,
                prepare_interrupted_ranked_session_v1,
                verify_ranked_first_hit_replay_v1,
            )
            from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1

            config = json.loads(args.ranked_slot_config.read_bytes())
            scope = require_i17_shadow_instrument_v1((config["native_instrument_id"],))
            session = config["session_id"]
            slot = read_ranked_shadow_profile_v1(args.ranked_slot_config, scope, session)
            root = _isolated(args.evidence_root)
            if args.mode == "prepare-ranked-restart":
                receipt = prepare_interrupted_ranked_session_v1(root, slot, session)
            elif args.replay_evidence_root is None:
                if args.compare_pending_mark:
                    raise ValueError("SHADOW_PENDING_MARK_REPLAY_REQUIRED")
                receipt = inspect_ranked_first_hit_v1(root, slot, session, args.market_sequence)
            else:
                receipt = verify_ranked_first_hit_replay_v1(
                    root,
                    _isolated(args.replay_evidence_root),
                    slot,
                    session,
                    args.market_sequence,
                    pending_mark=args.compare_pending_mark,
                )
            print(json.dumps(receipt, sort_keys=True, indent=2))
            return 0
        if args.mode == "check-entry-selection":
            from src.ops.ranked_shadow_entry_selection_v1 import (
                inspect_ranked_shadow_entry_selection_v1,
            )

            check = inspect_ranked_shadow_entry_selection_v1(args.ranked_slot_config, now=time())
            print(json.dumps(check, sort_keys=True, indent=2))
            return 2 if check["blockers"] else 0
        if args.mode in {"run", "resume", "evaluate"}:
            require_learning_surface_v1("SHADOW")
            require_nonlive_write_paths_v1(args.companion_root)
        if args.mode == "evaluate":
            handoff = evaluate_retained_shadow_v1(
                root=args.companion_root,
                evidence=args.evidence_root,
                binding_path=args.o4_instrument_binding,
                allow_public_capture=not args.test_archive
                and os.environ.get(REAL_NETWORK_ENV) == "1",
            )
            print(json.dumps(handoff, sort_keys=True, indent=2))
            return 0
        if os.environ.get(REAL_NETWORK_ENV) != "1":
            raise ValueError("I17_COMPANION_REAL_PUBLIC_MD_OPT_IN_REQUIRED")
        if args.mode != "observe":
            root = _isolated(args.companion_root)
        if args.mode in {"run", "observe"}:
            require_nonlive_write_paths_v1(
                *shadow_write_paths_v1(
                    args.evidence_root, args.fingerprint_ledger, args.authorization_artifact
                )
            )
            _isolated(args.evidence_root)
            prereg = _load_prereg(args.preregistration)
            assignment = None
            card_bound = None
            selection_source = None
            if args.ranked_slot_config is not None:
                from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1

                scope = require_i17_shadow_instrument_v1(prereg.instrument_allowlist)
                if (
                    (scope.instrument_type != "SWAP" and ranked_shadow_scope_v1() is None)
                    or args.card_lane_sources
                    or args.card_cap24_evidence_root
                ):
                    raise ValueError("I17_SWAP_OBSERVATION_SCOPE_MISMATCH")
                assignment = read_ranked_shadow_profile_v1(
                    args.ranked_slot_config, scope, prereg.session_id
                )
                selection_source = args.ranked_slot_config
            elif (
                require_i17_shadow_instrument_v1(prereg.instrument_allowlist).instrument_type
                == "SWAP"
            ):
                raise ValueError("I17_RANKED_SWAP_N5_SOURCE_REQUIRED")
            if args.card_selection_root is not None or (
                args.card_cap24_evidence_root is not None and args.card_lane_sources is None
            ):
                raise ValueError("I17_CARD_SOPH_ORIGINAL_LANE_SOURCES_REQUIRED")
            if args.card_lane_sources is not None:
                from src.ops.soph_slot_assignment_v1 import SophSlotSourcesV1

                if require_i17_shadow_instrument_v1(prereg.instrument_allowlist) != SOPH_I17:
                    raise ValueError("I17_CARD_SOPH_LANE_SOURCE_CONFLICT")
                selection_source = SophSlotSourcesV1(*args.card_lane_sources)
                assignment = selection_source.inspect(args.expected_repository_sha)
                if args.card_cap24_evidence_root is not None:
                    from scripts.ops.run_zkp_lane1_paper_v1 import _read_cap24_binding

                    card_bound = _read_cap24_binding(
                        args.card_cap24_evidence_root,
                        entry_repository_sha=args.expected_repository_sha,
                    )
                assignment.entry_binding(card_bound)
            if (
                prereg.fixture_non_authoritative
                or prereg.expected_repository_sha != args.expected_repository_sha
                or Path(prereg.evidence_root) != args.evidence_root
                or args.evidence_root.exists()
            ):
                raise ValueError("I17_COMPANION_AUTHORIZED_NEW_SHADOW_SOURCE_REQUIRED")
            token = _load_token(args)
            go = parse_operator_go_contract_v1(load_operator_go_contract_dict_v1(args.operator_go))
            research = nullcontext()
            if args.mode == "run":
                prepare_companion_v1(
                    root=root,
                    evidence=args.evidence_root,
                    prereg=prereg,
                    binding_path=args.o4_instrument_binding,
                )
                if args.gvef_campaign:
                    research = shadow_gvef(
                        args.gvef_campaign,
                        root,
                        args.evidence_root,
                        prereg,
                        assignment if args.ranked_slot_config else None,
                    )
            from src.ops.shadow_slot4_ws_v1 import slot4_ws_scope

            market, funding = nullcontext(), nullcontext()
            if args.mode == "observe" and args.slot4_market_worker:
                from src.ops.shadow_slot4_market_worker_v1 import market_scope
                from src.ops.shadow_slot4_funding_ws_v1 import funding_scope

                bound = ranked_shadow_scope_v1()
                market = market_scope(bound, args.evidence_root)
                funding = funding_scope(
                    bound, args.evidence_root, args.slot4_funding_websocket, continuous=True
                )
            with (
                research,
                market,
                slot4_ws_scope(ranked_shadow_scope_v1(), getattr(args, "slot4_websocket", False)),
                funding,
            ):
                result = run_productive_wallclock_session_v1(
                    prereg=prereg,
                    go=go,
                    confirm_token=token,
                    artifact_path=args.authorization_artifact,
                    evidence_root=args.evidence_root,
                    expected_repository_sha=args.expected_repository_sha,
                    fingerprint_ledger_path=args.fingerprint_ledger,
                    use_real_network=True,
                    repo_root=REPO,
                    environ=os.environ,
                    instrument_card_ranking_bound=card_bound,
                    instrument_card_selection_root=selection_source,
                )
                if not result.ok:
                    raise ValueError(
                        "I17_COMPANION_OBSERVATION_FAILED:" + ",".join(result.blockers)
                    )
                if args.mode == "observe":
                    print(json.dumps(result.to_dict(), sort_keys=True, indent=2))
                    return 0
                handoff = finish_companion_v1(root=root)
        elif read_v1(root / "companion.json")["fixture_non_authoritative"] is not False:
            raise ValueError("I17_COMPANION_RECORDED_PUBLIC_SHADOW_REQUIRED")
        else:
            handoff = finish_companion_v1(root=root)
    except (OSError, HTTPException, ValueError, TypeError, KeyError, RuntimeError) as exc:
        parser.exit(2, f"I17 Shadow companion stopped: {exc}\n")
    print(json.dumps(handoff, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
