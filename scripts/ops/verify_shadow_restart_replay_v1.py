"""Read back a prepared Slot 4 observation against a separate offline replay."""

import argparse
from collections import defaultdict
import json
from hashlib import sha256
from pathlib import Path
from time import time
import math

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.governed_productive_monetary_normalization_v1.constants_v1 import (
    USDT_USDC_ENDPOINT,
    USDT_USDC_SOURCE_IDENTITY,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CAPABILITY_ID,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_lock_v1 import (
    SessionLockV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
    _canonical_json,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_card_window_queries_v1,
    require_i17_shadow_instrument_v1,
    swap_queries_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import (
    _read_ranked_source,
    _verified_ranked_swap_sources,
    verify_ranked_first_hit_replay_v1,
    is_slot4_reentry_generation_v1,
)
from src.ops.ranked_shadow_slot4_pre_tick_v1 import read_slot4_pre_tick_checkpoint_v1
from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.evidence_streams_v2 import (
    append_productive_cycle_evidence_streams_v2,
)


def missing_cycle_evidence(root, session, cycles, *, pending_mark, reentry=False):
    """Identify the unwritten suffix of the last committed cycle, in writer order."""
    expected = defaultdict(list)
    last_streams = []

    def collect(name, record):
        if name == "killstate_events.jsonl" or (
            name == "simulated_fill_trace.jsonl" and not reentry
        ):
            raise ValueError("SHADOW_RESTART_SESSION_TERMINAL_OR_FILLED")
        expected[name].append(_canonical_json(record).encode())
        last_streams.append(name)

    for cycle in cycles:
        last_streams.clear()

        append_productive_cycle_evidence_streams_v2(
            append_event=collect, session_id=session, cycle=cycle
        )
    missing = []
    for name in expected.keys() - set(last_streams):
        if (root / name).is_symlink() or (root / name).read_bytes().splitlines() != expected[name]:
            raise ValueError(f"SHADOW_CYCLE_STREAM_OUT_OF_ORDER:{name}")
    for name in last_streams:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"SHADOW_CYCLE_STREAM_MISSING:{name}")
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise ValueError(f"SHADOW_CYCLE_STREAM_PARTIAL_LINE:{name}")
        actual = raw.split(b"\n")[:-1]
        records = expected[name]
        if not pending_mark and actual == records[:-1]:
            missing.append(name)
        elif actual != records or missing:
            raise ValueError(f"SHADOW_CYCLE_STREAM_OUT_OF_ORDER:{name}")
    return missing


def read_archived_poll(root, slot, session, tick, cycle):
    """Return original public response bytes keyed by the expected path and query."""
    if (
        not session
        or Path(session).name != session
        or session == ".."
        or tick["venue_instrument_id"] != slot.instrument.venue_native_inst_id
        or tick["canonical_instrument_id"] != slot.instrument.canonical_instrument_id
    ):
        raise ValueError("SHADOW_FIRST_HIT_BINDING_CHANGED")
    relative, hashes = _verified_ranked_swap_sources(root, slot, session, tick)
    folder = relative.parent
    instrument = slot.instrument
    native = instrument.venue_native_inst_id
    routes = swap_queries_v1(native, f"{instrument.base_currency}-{instrument.quote_currency}")
    responses = {}

    def add(label, directory, route, digest):
        body = _read_ranked_source(root, directory / (label + ".json"))
        if sha256(body).hexdigest() != digest:
            raise ValueError("SHADOW_FIRST_HIT_SOURCE_CHANGED")
        path, query = route
        responses[path, tuple(sorted(query.items()))] = body

    for label, route in routes.items():
        add(label, folder, route, hashes[label])
    if cycle is None:
        if set(p.name for p in (root.parent / folder).iterdir()) != {
            relative.name,
            *(label + ".json" for label in routes),
        }:
            raise ValueError("SHADOW_PENDING_MARK_DECISION_PROGRESS")
        return responses

    if is_slot4_reentry_generation_v1(slot) and "ranked_card_inputs" not in cycle:
        return responses
    inputs = json.loads(_read_ranked_source(root, folder / "card-inputs.json"))
    if (
        inputs != cycle["ranked_card_inputs"]
        or inputs["assignment"] != slot.reference()
        or inputs["session_id"] != session
        or cycle["shadow_decision_timing"]["market_sequence"] != tick["sequence"]
    ):
        raise ValueError("SHADOW_FIRST_HIT_BINDING_CHANGED")
    window = inputs["window_directory"]
    expected = ranked_card_window_queries_v1(native)
    if (
        not window
        or Path(window).name != window
        or window == ".."
        or expected.keys() != inputs["windows"].keys()
    ):
        raise ValueError("SHADOW_FIRST_HIT_WINDOW_CHANGED")

    def add_card(label, directory, route, receipt):
        if (receipt["path"], receipt["query"]) != route:
            raise ValueError("SHADOW_REPLAY_ARCHIVED_REQUEST_CHANGED")
        add(label, directory, route, receipt["sha256"])

    for label, route in expected.items():
        add_card(label, folder.parent / window, route, inputs["windows"][label])
    fx_route = USDT_USDC_ENDPOINT, {"instId": USDT_USDC_SOURCE_IDENTITY}
    add_card("card-fx", folder, fx_route, inputs["fx"])
    return responses


def _restart_grant(root, path, session, consumption, *, now=None):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
        read_shadow_restart_grant,
        RESTART_COMPONENT_PREFIX,
    )
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
        parse_preregistration_contract_v1,
    )

    pre = parse_preregistration_contract_v1(json.loads((root / "prereg.json").read_bytes()))
    now = time() if now is None else now
    grant, post = read_shadow_restart_grant(
        path, session=session, repository_sha=consumption["expected_repository_sha"], now=now
    )
    deadline = min(
        pre.expires_at,
        consumption["consumed_at"] + pre.planned_duration_seconds,
        grant.expires_at,
        post.expires_at,
    )
    opted = [c for c in pre.strategy_component_identities if c.startswith(RESTART_COMPONENT_PREFIX)]
    if (
        opted != [RESTART_COMPONENT_PREFIX + grant.integrity_digest]
        or pre.scope_digest() != consumption["scope_digest"]
        or pre.session_id != session
        or pre.evidence_root != str(root)
        or Path(post.evidence_root).resolve() == root
        or pre.instrument_allowlist != post.instrument_allowlist
        or (pre.operator_identity, pre.approval_identity)
        != (post.operator_identity, post.approval_identity)
        or grant.authorization_id == consumption["authorization_id"]
        or grant.confirm_token_fingerprint == consumption["confirm_token_fingerprint"]
        or not grant.created_at <= consumption["consumed_at"] <= now < deadline
        or not math.isfinite(deadline)
    ):
        raise ValueError("SHADOW_RESTART_ADVANCE_GRANT_MISMATCH")
    return dict(
        authorization_id=grant.authorization_id,
        successor_session_id=post.session_id,
        original_deadline=deadline,
    )


def verify_occupied_replay(root, replay, slot, session, preparation):
    """The interrupted lock must be held. Never synthesize a missing booking."""
    from src.ops.ranked_shadow_slot4_scope_recovery_v1 import position_prefix

    if root == replay or root.is_relative_to(replay) or replay.is_relative_to(root):
        raise ValueError("SLOT4_SEPARATE_REPLAY_REQUIRED")
    for base in (root, replay):
        prefix = position_prefix(base, slot, session)
        if any(preparation[k] != v for k, v in prefix.items()):
            raise ValueError("SLOT4_RESTART_REPLAY_CHANGED")
        cycles = [
            json.loads(line)
            for line in (base / "bridge_cycle_ledger.jsonl").read_bytes().splitlines()
        ]
        if missing_cycle_evidence(base, session, cycles, pending_mark=False, reentry=True):
            raise ValueError("SHADOW_RESTART_CYCLE_JOURNAL_INCOMPLETE")
        for name, key in (
            ("decision_trace.jsonl", "decision_id"),
            ("risk_telemetry.jsonl", "risk_decision_id"),
        ):
            path = base / name
            if (
                path != path.resolve()
                or path.read_bytes() != (root / name).read_bytes()
                or [
                    (row["cycle"], row[key])
                    for row in map(json.loads, path.read_bytes().splitlines())
                ]
                != [(c["cycle_index"], c[key]) for c in cycles]
            ):
                raise ValueError("SLOT4_RESTART_JOURNAL_CHANGED")
    return prefix


def verify_prepared_replay(profile, root, replay, *, complete_journals=False, restart_grant=None):
    config = json.loads(profile.read_bytes())
    session = config["session_id"]
    instrument = require_i17_shadow_instrument_v1((config["native_instrument_id"],))
    slot = read_ranked_shadow_profile_v1(profile, instrument, session)
    with SessionLockV1(root / "session.lock", session, CAPABILITY_ID).hold_interrupted():
        path = root / "ranked_shadow_restart_preparation_v1.json"
        if path != path.resolve() or replay != replay.resolve():
            raise ValueError("SHADOW_RESTART_PREPARATION_PATH_INVALID")
        terminal_files = (
            "shutdown_reason.json",
            "terminal_verdict.json",
            "integrity_manifest.json",
            "evidence_manifest.sha256",
        )
        if any((root / name).exists() or (root / name).is_symlink() for name in terminal_files):
            raise ValueError("SHADOW_RESTART_SESSION_TERMINAL_OR_FILLED")
        preparation = json.loads(path.read_bytes())
        if preparation["schema"] == "slot4_occupied_restart_v1":
            checkpoint = read_slot4_pre_tick_checkpoint_v1(root, slot, session)
            consumption = json.loads((root / "authorization_consumption_record.json").read_bytes())
            if (
                preparation["session_id"] != session
                or preparation["assignment"] != slot.reference()
                or preparation["original_evidence_root"] != str(root)
                or preparation["origin"] != checkpoint["origin"]
                or checkpoint["phase"] != "FIRST_MARK"
                or preparation["consumption_id"] != consumption["consumption_id"]
                or preparation["runtime_authorization_effect"] != "NONE"
                or (root / "killstate_events.jsonl").stat().st_size
            ):
                raise ValueError("SLOT4_RESTART_PREPARATION_CHANGED")
            report = verify_occupied_replay(root, replay, slot, session, preparation)
            if restart_grant is not None:
                report["advance_restart_grant"] = _restart_grant(
                    root, restart_grant, session, consumption
                )
            return report
        reentry = is_slot4_reentry_generation_v1(slot)
        for name in (
            ("killstate_events.jsonl",)
            if reentry
            else ("killstate_events.jsonl", "simulated_fills.jsonl")
        ):
            journal = root / name
            if journal.is_symlink() or not journal.is_file() or journal.stat().st_size:
                raise ValueError("SHADOW_RESTART_SESSION_TERMINAL_OR_FILLED")

        checkpoint = read_slot4_pre_tick_checkpoint_v1(root, slot, session)
        consumption = json.loads((root / "authorization_consumption_record.json").read_bytes())
        marks, cycles = (
            [json.loads(row) for row in (root / name).read_bytes().splitlines()]
            for name in ("market_data_sequence.jsonl", "bridge_cycle_ledger.jsonl")
        )
        if (
            preparation["schema"] != "ranked_shadow_restart_preparation_v1"
            or preparation["session_id"] != session
            or preparation["original_evidence_root"] != str(root)
            or checkpoint["phase"] != "FIRST_MARK"
            or preparation["origin"] != checkpoint["origin"]
            or preparation["consumption_id"] != consumption["consumption_id"]
            or preparation["assignment"] != slot.reference()
            or preparation["runtime_authorization_effect"] != "NONE"
            or preparation["prefix_sha256"] != canonical_digest_v1(dict(marks=marks, cycles=cycles))
        ):
            raise ValueError("SHADOW_RESTART_PREPARATION_CHANGED")
        pending = preparation["pending_market_sequence"]
        report = verify_ranked_first_hit_replay_v1(
            root,
            replay,
            slot,
            session,
            cycles[-1]["shadow_decision_timing"]["market_sequence"],
            pending_mark=pending is not None,
        )
        if preparation["first_hit"] != report["receipt"] or pending != report.get(
            "pending_market_sequence"
        ):
            raise ValueError("SHADOW_RESTART_PREPARATION_CHANGED")
        by_sequence = {c["shadow_decision_timing"]["market_sequence"]: c for c in cycles}
        for tick in marks:
            cycle = by_sequence.get(tick["sequence"])
            if reentry and cycle is None and tick["sequence"] != pending:
                continue  # Both cold prefixes verified this observation and produced no cycle.
            read_archived_poll(root, slot, session, tick, cycle)
        missing = missing_cycle_evidence(
            root, session, cycles, pending_mark=pending is not None, reentry=reentry
        )
        if restart_grant is not None:
            report = dict(
                report,
                advance_restart_grant=_restart_grant(root, restart_grant, session, consumption),
            )
        if complete_journals:
            require_nonlive_write_paths_v1(root)
            # These two journals precede the cycle ledger in the original writer.
            for name, binding in (
                ("decision_trace.jsonl", "decision_id"),
                ("risk_telemetry.jsonl", "risk_decision_id"),
            ):
                journal = (root / name).read_bytes()
                other = replay / name
                if (
                    other.is_symlink()
                    or not journal.endswith(b"\n")
                    or journal != other.read_bytes()
                    or [
                        (row["cycle"], row[binding])
                        for row in map(json.loads, journal.splitlines())
                    ]
                    != [(index, cycle[binding]) for index, cycle in enumerate(cycles, 1)]
                ):
                    raise ValueError(f"SHADOW_RESTART_PRE_CYCLE_JOURNAL_CHANGED:{name}")
            if missing:
                writer = WallclockEvidenceWriterV1(root)

                def append_missing(name, record):
                    if name in missing:
                        writer.append_event(name, record)

                append_productive_cycle_evidence_streams_v2(
                    append_event=append_missing, session_id=session, cycle=cycles[-1]
                )
                if missing_cycle_evidence(
                    root, session, cycles, pending_mark=False, reentry=reentry
                ):
                    raise ValueError("SHADOW_RESTART_CYCLE_JOURNAL_INCOMPLETE")
            return dict(report, missing_cycle_evidence=[], completed_cycle_evidence=missing)
        return dict(report, missing_cycle_evidence=missing)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ranked-slot-config", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--replay-evidence-root", required=True, type=Path)
    parser.add_argument(
        "--complete-cycle-journals",
        action="store_true",
        help="Append the verified missing cycle records in the original interrupted Shadow session",
    )
    parser.add_argument(
        "--shadow-restart-authorization",
        type=Path,
        help="Verify the unconsumed successor grant pinned by the original operator before startup.",
    )
    args = parser.parse_args(argv)
    try:
        from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
            ranked_shadow_observation_scope_v1,
        )

        with ranked_shadow_observation_scope_v1(args.ranked_slot_config):
            report = verify_prepared_replay(
                args.ranked_slot_config,
                args.evidence_root,
                args.replay_evidence_root,
                complete_journals=args.complete_cycle_journals,
                restart_grant=args.shadow_restart_authorization,
            )
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Shadow restart replay stopped: {exc}\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
