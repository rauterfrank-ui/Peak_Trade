"""Eröffnungsbeobachtung des Paper-Accounts und Cap24 für eine bereits gebundene Lane.

Bei einem Einzelstart von Slot 2 oder 5 kann der Aufrufer ausschließlich für
den prepare-Prozess PT_INDEPENDENT_PAPER_FUNDING_WS_SESSION auf den Namen
des Laufordners setzen. Start und Wiederaufnahme lesen das gebundene Profil.
Lieferkontrakte ohne periodisches Funding behalten ihren eigenen Nachweis.
"""

import argparse
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from time import time
from scripts.ops.run_zkp_lane1_paper_v1 import (
    REPO,
    _capture as _capture_market,
    _read_cap24_binding,
    load_paper_liquidity_policy_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_account_opening_v1 import (
    paper_account_opening_v1,
    read_paper_account_opening_v1,
    read_paper_opening_receipt_v1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import (
    INITIAL_ASSIGNMENT_POLICY,
)
from src.ops.ranked_slot_run_source_v1 import (
    read_paper_entry_admission_v1,
    read_ranked_paper_slot_v1,
    validated_global_entry_config_v1,
)
from src.ops.productive_reconciliation_runtime_binding_v1.models_v1 import PortfolioTruthSnapshotV1
from src.ops.single_selected_future_runtime_binding_v1.binding_gate_v1 import (
    run_single_selected_future_runtime_binding_gate_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.persistence_v1 import (
    persist_binding_evidence_atomic_v1,
    verify_manifest,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import EVIDENCE_FILENAME
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import _fresh


def _capture(policy, *, label, output, slot, push=None):
    if slot.lane_id == "LANE_2" and not slot.delivery_future and ":slot2-v1-opening-" in label:
        from scripts.ops.slot2_paper_preparation_v1 import capture_slot2

        return capture_slot2(policy, label=label, output=output, slot=slot, push=push)
    if slot.lane_id == "LANE_5" and not slot.delivery_future and ":slot5-opening-" in label:
        from scripts.ops.slot5_paper_preparation_v1 import capture_slot5

        return capture_slot5(policy, label=label, output=output, slot=slot, push=push)
    return _capture_market(policy, label=label, output=output, slot=slot)


def read(p):
    return json.loads(p.read_bytes())


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def prepare(check, *, folder=None, evidence_base=None):
    if folder is None:
        raise ValueError("PAPER_ENTRY_SLOT_FOLDER_REQUIRED")
    cfg = read(folder / "slot.json")
    lane = cfg["lane"]
    template_native = cfg["native_instrument_id"]
    data = read(check / "zulassungspruefung.json")
    rows = [
        r
        for r in data["paper_slots"]
        if r.get("lane", r.get("zuweisung", {}).get("lane_id")) == lane
    ]
    require(len(rows) == 1 and rows[0]["session"] == cfg["session_id"], "FOREIGN_CAP23_SESSION")
    row = rows[0]
    require(row["status"] == "CAP23_ACTIVE", "NO_CAP23")
    cfg = validated_global_entry_config_v1(cfg, data, row)
    expected = {"LANE_2": "UP-USD_UM_XPERP-310919", "LANE_5": "OL-USD_UM_XPERP-310912"}
    require(
        lane in expected
        and cfg["surface"] == "PAPER_EXCHANGE"
        and (
            cfg.get("assignment_policy") == INITIAL_ASSIGNMENT_POLICY
            or cfg["native_instrument_id"] == expected[lane]
        ),
        "RANKED_PAPER_SCOPE",
    )
    source = dict(
        occupancy=row["zuweisung"],
        selection_root=row["selection_root"],
        ranking_root=data["cap22_root"],
        universe_root=data["cap21_root"],
        selection_digest=row["selection_digest"],
    )
    cfg["paper_entry_admission"] = source
    origin, slot = read_ranked_paper_slot_v1(cfg)
    if "repository_sha" in data:
        source.update(
            repository_sha=data["repository_sha"],
            original_repository_sha=origin.selection.repository_sha,
        )
    from scripts.ops.prepared_five_slot_run_v1 import MODULES, session_state_v1

    prepared = read(folder / "vorbereitung.json")
    session = cfg["session_id"]
    producer = prepared["producer"]
    require(
        (
            prepared["sitzung"],
            prepared["instrument"],
            prepared["modus"],
            producer["module"],
            producer["mode"],
        )
        == (
            session,
            template_native if origin.global_assignment else slot.native_id,
            "PAPER_EXCHANGE",
            MODULES["PAPER_EXCHANGE"],
            "run",
        ),
        "PAPER_PRODUCER_SCOPE_MISMATCH",
    )
    target = Path(producer["arguments"]["--run-root"])
    state = session_state_v1(target, session, "PAPER_EXCHANGE")
    require(state.is_dir(), "SESSION_ROOT")
    # Zulassungsgenerationen haben getrennte Cap24- und Kontoeröffnungsbelege.
    # Bei der späteren Sitzung konsumiert der Runner exakt das gewählte Profil.
    binding_state = state
    if evidence_base is not None:
        binding_state = evidence_base.resolve(strict=True) / session
    if origin.global_assignment:
        binding_state = binding_state / "generations" / origin.selection.integrity_digest / session
    return bind_paper_entry(
        cfg, origin, slot, target=target, state=state, binding_state=binding_state
    )


def bind_paper_entry(cfg, origin, slot, *, target, state, binding_state):
    admission = read_paper_entry_admission_v1(cfg, origin)
    admission.require_current_v1(time())
    # Only the standalone Paper starters use the session state directly for
    # a global assignment. Scheduled generations already carry a fixed digest.
    if origin.global_assignment and binding_state == state and cfg["lane"] in ("LANE_2", "LANE_5"):
        from scripts.ops.independent_slot_selection_v1 import available_config

        candidate = dict(cfg)
        source = candidate.pop("paper_entry_admission")
        selected = available_config(candidate, now=time())
        if selected is not candidate:
            origin, slot = read_ranked_paper_slot_v1(selected)
            cfg = dict(
                selected,
                paper_entry_admission=dict(
                    source,
                    occupancy=origin.reference(),
                    selection_root=str(origin.selection_root),
                    selection_digest=origin.selection.integrity_digest,
                ),
            )
            admission = read_paper_entry_admission_v1(cfg, origin)
            admission.require_current_v1(time())
    return _bind_verified_paper_entry(
        cfg, origin, slot, admission, target=target, state=state, binding_state=binding_state
    )


def _bind_verified_paper_entry(cfg, origin, slot, admission, *, target, state, binding_state):
    source = cfg["paper_entry_admission"]
    lane, session = cfg["lane"], cfg["session_id"]
    # Bind an explicit request to exactly one standalone prepare. Start and
    # resume use only the immutable profile, never a process-wide preference.
    requested = os.environ.get("PT_INDEPENDENT_PAPER_FUNDING_WS_SESSION")
    if requested is not None:
        from src.ops.opening_funding_ws_v1 import independent_paper

        require(
            requested == session and binding_state == state and origin.global_assignment,
            "INDEPENDENT_FUNDING_SESSION_REQUIRED",
        )
        if not slot.delivery_future:
            cfg = dict(cfg, independent_funding_websocket=True)
            independent_paper(target, cfg)
    preparation = None
    if (
        lane == "LANE_2"
        and origin.global_assignment
        and not slot.delivery_future
        and binding_state == state
    ):
        from scripts.ops.scheduled_test_slots_v1.slot2_window import slot2_run_id
        from scripts.ops.slot2_paper_preparation_v1 import Slot2Opening
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
            PIN,
            pin,
            read_prepared,
        )

        require(
            target.name == session
            and binding_state == target.with_name(session + "-entry") / session
            and binding_state.resolve() == binding_state,
            "SLOT2_OPENING_TARGET",
        )
        slot2_run_id(session)
        selection = {k: v for k, v in cfg.items() if k != "paper_entry_admission"}
        preparation = Slot2Opening(target, selection, slot, time)
    elif lane == "LANE_5" and "independent_slot5_session" in cfg and binding_state == state:
        from scripts.ops.scheduled_test_slots_v1.slot5_window import slot5_run_id

        require(
            target.name == cfg["independent_slot5_session"] == session
            and origin.global_assignment
            and binding_state == target.with_name(session + "-entry") / session
            and binding_state.resolve() == binding_state,
            "SLOT5_OPENING_TARGET",
        )
        slot5_run_id(session)
        if not slot.delivery_future:
            from scripts.ops.slot5_paper_preparation_v1 import Slot5Opening
            from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
                PIN,
                pin,
                read_prepared,
            )

            selection = {k: v for k, v in cfg.items() if k != "paper_entry_admission"}
            preparation = Slot5Opening(target, selection, slot, time)
    binding_state.mkdir(mode=0o700, parents=True, exist_ok=True)
    output = binding_state / "cap24" / lane
    account_file = binding_state / "paper-opening.json"
    pointer = binding_state / "paper-opening-source.json"
    with exclusive_v1(state / "prepare-entry.lock"):
        require(
            not target.exists() and not target.with_name(target.name + "-inputs").exists(),
            "SESSION_ALREADY_OBSERVED",
        )
        if (binding_state / "slot-gebunden.json").is_file():
            from scripts.ops.run_zkp_lane1_paper_v1 import _verify_renewed_paper_cap24

            existing = read(binding_state / "slot-gebunden.json")
            require(
                existing.get("independent_funding_websocket")
                is cfg.get("independent_funding_websocket"),
                "FUNDING_MODE_CHANGED",
            )
            require(all(existing.get(k) == v for k, v in cfg.items()), "BINDING_GENERATION_CHANGED")
            if lane == "LANE_2" or "independent_slot5_session" in cfg:
                read_paper_opening_receipt_v1(existing)
            bound = _read_cap24_binding(
                output, entry_repository_sha=admission.selection.repository_sha
            )
            admission.require_binding_v1(bound)
            _verify_renewed_paper_cap24(existing, output, origin, admission, bound)
            if preparation is not None and PIN in existing["paper_account_opening"]:
                read_prepared(target, existing, slot, load_paper_liquidity_policy_v1(REPO))
            print(lane, slot.native_id, "Vorhandene Einstiegsbindung geprüft")
            return binding_state / "slot-gebunden.json"
        carry = (
            lane == "LANE_5"
            and cfg.get("independent_slot5_session") == session
            and not slot.delivery_future
        )
        policy = load_paper_liquidity_policy_v1(REPO)
        if preparation is not None:
            capture, market = preparation.collect(policy, binding_state, _capture)
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            capture = binding_state / ("opening-market-" + stamp)
            capture.mkdir(mode=0o700)
            market = _capture(
                policy,
                label=session + (":slot5-opening-" if carry else "-opening-") + stamp,
                output=capture,
                slot=slot,
            )
        if not pointer.exists():
            if account_file.exists():
                old = read(account_file)
                candidates = [
                    x
                    for x in binding_state.glob("opening-market-*")
                    if (x / "usdc-index.json").is_file()
                    and sha256((x / "usdc-index.json").read_bytes()).hexdigest()
                    == old["fx_source_sha256"]
                    and (x / "receipts.json").is_file()
                ]
                require(len(candidates) == 1, "OPENING_RECEIPT_AMBIGUOUS")
                market_dir = candidates[0]
            else:
                old = paper_account_opening_v1(config=cfg, market=market)
                immutable_json_v1(account_file, old)
                market_dir = capture
            extra = {}
            if preparation is not None:
                require(
                    market_dir == capture,
                    "SLOT5_OPENING_SOURCE_CHANGED" if carry else "SLOT2_OPENING_SOURCE_CHANGED",
                )
                extra[PIN] = pin(capture, canonical_digest_v1(old))
            immutable_json_v1(
                pointer,
                dict(
                    path=str(account_file),
                    digest=canonical_digest_v1(old),
                    market_dir=str(market_dir),
                    **extra,
                    **(
                        {
                            "slot5_funding_receipts_sha256": sha256(
                                (market_dir / "receipts.json").read_bytes()
                            ).hexdigest()
                        }
                        if carry and market_dir == capture
                        else {}
                    ),
                ),
            )
        cfg["paper_account_opening"] = read(pointer)
        initial = read_paper_account_opening_v1(cfg, market)
        portfolio = initial["portfolio"]
        require(
            not portfolio["positions"]
            and not portfolio["fill_count"]
            and not portfolio["applied_fill_ids"]
            and portfolio["equity"] == portfolio["initial_equity"],
            "PAPER_ACCOUNT_NOT_NEW",
        )
        # Fresh readback of this isolated unstarted account. Only flat genesis is admitted here.
        observed_at = time()
        observed = PortfolioTruthSnapshotV1(
            positions=(),
            cash=Decimal(portfolio["equity"]),
            source_id="PAPER_EXCHANGE:" + session + ":" + cfg["paper_account_opening"]["digest"],
            event_time_unix=initial["observed_at_unix"],
            wall_time_unix=observed_at,
        )
        recorded_marks = read(capture / "mark.json")["data"]
        receipt = read(capture / "receipts.json")["mark"]
        require(
            len(recorded_marks) == 1
            and recorded_marks[0]["instId"] == slot.native_id
            and Decimal(recorded_marks[0]["markPx"]) == market.mark,
            "MARK_ID",
        )
        _fresh(
            recorded_marks[0],
            datetime.fromisoformat(receipt["acquired_at_utc"]).timestamp(),
            observed_at,
            classify_live_mark_price_freshness_v1,
        )
        recon = binding_state / "reconciliation" / lane
        gate = run_single_selected_future_runtime_binding_gate_v1(
            selection_state_root=Path(source["selection_root"]),
            ranking_state_root=Path(source["ranking_root"]),
            universe_state_root=Path(source["universe_root"]),
            repository_sha=admission.selection.repository_sha,
            session_id=session,
            now_unix=observed_at,
            reconciliation_state_root=recon,
            observed_portfolio=observed,
            expected_selection_integrity_digest=source["selection_digest"],
            **(
                {"expected_selection_config_digest": admission.selection.config_digest}
                if origin.global_assignment
                else {}
            ),
            mark_price_by_native_id={slot.native_id: str(market.mark)},
        )
        require(gate.ok and gate.alpha_enabled and gate.bound is not None, str(gate.blockers))
        admission.require_binding_v1(gate.bound)
        result = dict(
            gate=gate.to_dict(),
            session_id=session,
            lane=lane,
            n5_assignment=origin.reference(),
            entry_admission=admission.reference(),
            paper_opening_digest=cfg["paper_account_opening"]["digest"],
            observed_portfolio=observed.to_dict(),
            mark_source=str(capture / "mark.json"),
            mark_body_sha256=market.source_hashes["mark"],
        )
        if preparation is not None:
            preparation.verify(capture, market)
            result[PIN] = pin(capture, cfg["paper_account_opening"]["digest"])
            require(
                result[PIN] == cfg["paper_account_opening"][PIN],
                "SLOT5_OPENING_PIN_CHANGED" if carry else "SLOT2_OPENING_PIN_CHANGED",
            )
        persist_binding_evidence_atomic_v1(
            evidence_root=output, evidence=gate.evidence.to_dict(), result=result
        )
        verify_manifest(output)
        admission.require_binding_v1(
            _read_cap24_binding(output, entry_repository_sha=admission.selection.repository_sha)
        )
        cfg["paper_cap24"] = {
            "root": str(output),
            "evidence_sha256": sha256((output / EVIDENCE_FILENAME).read_bytes()).hexdigest(),
            "result_digest": canonical_digest_v1(result),
        }
        from scripts.ops.run_zkp_lane1_paper_v1 import _verify_renewed_paper_cap24

        _verify_renewed_paper_cap24(cfg, output, origin, admission, gate.bound)
        admission.require_current_v1(time())
        if preparation is not None:
            preparation.verify(capture, market)
        immutable_json_v1(binding_state / "slot-gebunden.json", cfg)
        if preparation is not None:
            read_prepared(target, cfg, slot, policy)
        print(
            lane,
            slot.native_id,
            "Cap24 positiv",
            gate.reconciliation_result["classification"],
            admission.selection.valid_until,
        )

        return binding_state / "slot-gebunden.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Prüft eine neue Cap23-Zulassung und bereitet den isolierten OL-Papereinstieg vor. Startet keinen Runner."
    )
    parser.add_argument("--zulassungsordner", type=Path, required=True)
    parser.add_argument("--slot-folder", type=Path, required=True)
    parser.add_argument(
        "--belegordner", type=Path, help="Eigener Ordner für eine zeitlich begrenzte Vorstartprobe"
    )
    args = parser.parse_args()
    prepare(
        args.zulassungsordner.resolve(strict=True),
        folder=args.slot_folder.resolve(strict=True),
        evidence_base=args.belegordner,
    )
