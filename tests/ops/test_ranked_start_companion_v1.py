"""Simulated stagger with persisted Cap21/22/23, a changing generation and a restarted supplier."""

from decimal import Decimal
import gzip
import json
from pathlib import Path
import runpy
import sys
import time
from types import SimpleNamespace

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from scripts.ops import ranked_start_companion_v1 as companion
from scripts.ops import prepare_ranked_shadow_entry_v1 as shadow
from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1
from tests.ops import test_single_selected_future_runtime_binding_v1 as market
from tests.ops import test_zkp_lane1_paper_opening_v1 as quotes
from tests.ops.test_ranked_shadow_first_purchase_v1 import exercise_ranked_entry
from scripts.ops import prepare_ranked_paper_entry_v1 as paper
from scripts.ops.run_zkp_lane1_paper_v1 import _read_cap24_binding
from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)
from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("unavailable_fourth", [False, True])
@historical_slot_scenario()
def test_shared_generation_expires_and_changes_during_last_binding(
    tmp_path, monkeypatch, unavailable_fourth
):
    folder = tmp_path.resolve()
    start = market.OBSERVED_UNIX
    now = [start]

    def pause(seconds):
        now[0] += seconds

    supplier = companion.RankedStartCompanion(
        folder, "offline", "offline", clock=lambda: now[0], pause=pause
    )
    plan = dict(repository_sha=market.REPO_SHA, plan_digest="offline-plan")
    captured = []
    slots = {}
    for lane, surface in companion.LANES.items():
        directory = folder / lane
        directory.mkdir()
        session = "session-" + lane
        template = dict(lane=lane, surface=surface, authority="NONE", session_id=session)
        (directory / "slot.json").write_text(json.dumps(template))
        prepared = dict(
            sitzung=session,
            modus=surface,
            instrument="template",
            producer=dict(
                module=companion.runner.MODULES[surface],
                mode="observe" if surface == "SHADOW" else "run",
                arguments={"--ranked-slot-config": str(directory / "slot.json")},
            ),
        )
        prepared["producer"]["arguments"]["--evidence-root"] = str(
            folder / session / "sources/shadow" / session / "evidence"
        )
        for key, name in (
            ("--preregistration", "preregistration.json"),
            ("--operator-go", "operator_go.json"),
            ("--authorization-artifact", "authorization_artifact.json"),
            ("--confirm-token-file", "confirm-token"),
        ):
            prepared["producer"]["arguments"][key] = str(folder / session / "authorization" / name)
        if surface == "PAPER_EXCHANGE":
            prepared["producer"]["arguments"] = {
                "--run-root": str(folder / session / "sources/paper" / session)
            }
        (directory / "vorbereitung.json").write_text(json.dumps(prepared))
        slots[lane] = dict(
            lane_id=lane,
            duration_seconds=7200,
            surface=surface,
            session_id=session,
            prepared=str(directory / "vorbereitung.json"),
            producer=prepared["producer"],
            entry_input=str(folder / session / "authorization/start-inputs.json"),
        )

    inventory = {}
    for base in ("SOL", "ADA", "ETH", "MKR", "DOT"):
        native = f"{base}-USDT-SWAP"
        row = dict(
            market._perp(native, base=base, ct_val="2"),
            ctMult="1",
            maxMktSz="1000",
            lotSz="0.1",
            minSz="0.2",
        )
        if base in ("DOT", "SOL"):
            row.update(ctVal="10", tickSz="0.00001", lotSz="1", minSz="1")
        inventory[native] = row

    def capture(plan, root):
        source = root / ("market-" + str(len(captured)))
        source.mkdir(parents=True)
        captured.append(source)
        epoch = now[0]
        with monkeypatch.context() as m:
            m.setattr(market, "OBSERVED_UNIX", epoch)
            m.setattr(market, "SOURCE_EVENT", str(int(epoch * 1000)))
            rows = list(inventory.values())
            if len(captured) > 1:
                if unavailable_fourth:
                    rows = [row for row in rows if row["baseCcy"] != "MKR"]
                rows.extend(
                    market._perp(f"A{i:02d}-USDT-SWAP", base=f"A{i:02d}") for i in range(25)
                )
            chain = market._build_chain(source, rows)
            chain["universe_root"].rename(source / "cap21-1")
            from datetime import datetime, timezone

            ids = [r["instId"] for r in rows]
            (source / "market-capture.json").write_text(
                json.dumps(
                    dict(
                        revision=market.REPO_SHA,
                        final_cap21_round=1,
                        missing_collections=[],
                        private_gets=0,
                        orders_sent=0,
                        permits_created=0,
                        started_at_utc=datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
                        final_observed_unix=epoch,
                        final_cap21_native_ids=ids,
                    )
                )
            )
            (source / "universe-acquisition-1.json").write_text(
                json.dumps(
                    dict(
                        ok=True,
                        failure_codes=[],
                        post_count=0,
                        instruments_payload=market._payload(rows),
                        mark_price_payload=market._marks(*ids),
                        source_event_time=market.SOURCE_EVENT,
                        source_kind="okx_eea_public_instruments",
                    )
                )
            )
            with gzip.open(source / "economic-md-bundles.json.gz", "wt") as data:
                json.dump({n: dict(marks=[], ticker=None, failure_codes=[]) for n in ids}, data)
            from src.ops.governed_productive_account_equity_authority_producer_v1 import (
                current_productive_cap21_to_cap23_productive_persistence_v1 as production,
            )

            m.setattr(
                production,
                "build_cap22_feature_production_snapshot_for_cap21_universe_only_v1",
                lambda *, universe_snapshot, **kwargs: (
                    market.synthesize_ready_feature_production_snapshot_v1(universe_snapshot)
                ),
            )
            if len(captured) == 1:
                from src.ops.mf_membership_context_artifact_contract_v1 import (
                    build_bootstrap_membership_from_cap22_snapshot_v1,
                )
                from src.ops.current_mf_n5_ranking_domain_occupied_lane_cap23_n1_produce_join_v1.checked_publication_v1 import (
                    publish_checked_lane_selections_v1,
                )
                from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
                    checkpoint_root_for,
                )
                from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.single_writer_v1 import (
                    DurableLaneAssignmentSingleWriterV1,
                )

                snap = source / "ranking/productive_futures_ranking_snapshot_v1.json"
                membership = build_bootstrap_membership_from_cap22_snapshot_v1(
                    snapshot_path=snap, source_relative_path=str(snap.relative_to(source))
                )
                writer = DurableLaneAssignmentSingleWriterV1(
                    checkpoint_root_for(source / "topology")
                )
                writer.acquire()
                try:
                    publish_checked_lane_selections_v1(
                        membership=membership,
                        ranking_snapshot=json.loads(snap.read_bytes()),
                        topology_state_root_base=source / "topology",
                        writer=writer,
                        repository_sha=market.REPO_SHA,
                        producer_observed_at_unix=epoch,
                    )
                finally:
                    writer.release()
            import src.experiments.canonical_experiment_identity_v1 as identity

            m.setattr(
                identity,
                "inspect_code_provenance_v1",
                lambda repo: SimpleNamespace(git_sha=market.REPO_SHA, working_tree_status="CLEAN"),
            )
            m.setattr(time, "time", lambda: epoch)
            m.setattr(
                sys,
                "argv",
                [
                    "prepare",
                    "--preparation-folder",
                    str(folder),
                    "--quellordner",
                    str(source),
                    "--global-topology",
                    str(source / "topology"),
                    *(["--bootstrap-waiting-slots"] if len(captured) > 1 else []),
                ],
            )
            runpy.run_module(
                "scripts.ops.prepare_five_slot_entry_selections_v1", run_name="__main__"
            )
        return source

    seed = capture(plan, folder)

    def report(source):
        return json.loads((source / "zulassungspruefung.json").read_bytes())

    for row in report(seed)["paper_slots"] + report(seed)["shadow_slots"]:
        cfg = row["slot_config"]
        slots[cfg["lane"]]["global_slot_config"] = cfg
        (folder / cfg["lane"] / "slot.json").write_text(json.dumps(cfg))
    monkeypatch.setattr(supplier, "capture", capture)
    monkeypatch.setattr(shadow, "time", lambda: now[0])
    root = folder / "Ranking-Start" / plan["plan_digest"]
    bounds = []
    dispatched = {}
    original_bind = supplier.bind

    def bind(plan, slot, source, cfg, attempt):
        lane = slot["lane_id"]
        bounds.append((lane, cfg["n5_source"]["selection_digest"]))
        if slot["surface"] == "PAPER_EXCHANGE":
            monkeypatch.setattr(quotes, "C1", (int(now[0]) // 60) * 60 - 60)
            monkeypatch.setattr(paper, "time", lambda: quotes.C1 + 62.2)

            def capture_market(policy, *, label, output, slot):
                first = quotes._market(0, slot=slot, depth=50, funding_cut=quotes.C1 + 1200)
                with retain_public_paper_sources_v1(output) as retain:
                    for name, response in first.source_observations.items():
                        retain(name, response, json.dumps(response.payload).encode())
                return first

            monkeypatch.setattr(paper, "_capture", capture_market)
        path = original_bind(plan, slot, source, cfg, attempt)
        if lane == "LANE_5" and len(captured) == 2:
            # Supersede the prepared card before its dispatch, keeping the same symbol.
            now[0] += 3600
            supplier.select(plan, slot, root, at=now[0], refresh=True)
        return path

    monkeypatch.setattr(supplier, "bind", bind)
    from scripts.ops import (
        run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1 as auth,
    )

    def authorize_offline(module, *args):
        assert module == companion.AUTH
        with monkeypatch.context() as m:
            m.setattr(time, "time", lambda: now[0])
            assert auth.main([str(arg) for arg in args]) == 0

    monkeypatch.setattr(companion, "invoke", authorize_offline)

    def dispatch(plan, slot, *, wait_until):
        lane = slot["lane_id"]
        assert lane not in dispatched
        dispatched[lane] = slot["global_slot_config"]["n5_source"]["selection_digest"]
        assert dispatched[lane] == bounds[-1][1]
        entry = companion.runner.read(slot["entry_input"])
        args, assigned = companion.runner.admit_entry_v1(plan, slot, entry, now=now[0])
        path = Path(entry["slot_config"])
        native = assigned.selection.venue_native_id
        if slot["surface"] == "SHADOW":
            _, state, _ = exercise_ranked_entry(
                folder / lane,
                path,
                assigned,
                inventory[native],
                short=False,
                start=now[0],
                price=Decimal("2"),
            )
            assert len(state.fill_ledger) == 1
            assert state.fill_ledger[0]["instrument_id"] == assigned.selection.instrument_id
        else:
            cfg = companion.runner.read(path)
            _, instrument = read_ranked_paper_slot_v1(cfg)
            bound = _read_cap24_binding(
                Path(args["--card-cap24-evidence-root"]),
                entry_repository_sha=plan["repository_sha"],
            )
            root = Path(args["--run-root"])

            def tick(n):
                return quotes._market(n, slot=instrument, depth=50, funding_cut=quotes.C1 + 1200)

            session = ZkpPaperEntryV1(
                root=root,
                repo=companion.runner.REPO,
                revision=plan["repository_sha"],
                initial_market=tick(0),
                duration=120,
                slot=instrument,
                ranked_config=cfg,
                entry_bound=bound,
            )
            cards = InstrumentCardStreamV1(
                root=root,
                bound=session.bound,
                lane_id=lane,
                source_mode="PAPER",
                session_id=root.name,
                budget_source=paper_budget_source_v1(lambda: session),
                ranking_bound=bound,
            )
            for i in range(10):
                observed = tick(i)
                clock = observed.observed_unix + 0.01
                card = cards.update_v1(observed, now=clock)
                result = session.step_v1(
                    observed, clock=lambda: clock, paper_card=(cards, card["version"])
                )
                if result["status"] == "FIRST_FILL_BOOKED":
                    break
            assert result["status"] == "FIRST_FILL_BOOKED"
            assert result["accounting"]["fill_count"] == 1
            assert result["fill"]["instrument_id"] == native
            assert cards.entry_card_v1().bound.selection_integrity_digest == dispatched[lane]
        return dict(status="COMPLETED")

    for lane, offset in zip(companion.LANES, (0, 1200, 3600, 4800), strict=True):
        t = int(start // 60) * 60 + 62.2 + offset
        now[0] = t if unavailable_fourth and lane == "LANE_4" else max(t - 180, start)
        result = supplier.drive(
            plan, slots[lane], t, t + (3700 if lane == "LANE_5" else 10), run_slot=dispatch
        )
        if unavailable_fourth and lane == "LANE_4":
            assert result["status"] == "ENTRY_NOT_ADMITTED"
            assert not (root / "LANE_4.json").exists()
            continue
        assert result["status"] == "COMPLETED", result
        assert (
            supplier.drive(plan, slots[lane], t, start + 12000, run_slot=dispatch)["status"]
            == "ALREADY_DISPATCHED"
        )
    assert len(captured) == 3
    assert [lane for lane, _ in bounds] == ["LANE_1", "LANE_2"] + (
        [] if unavailable_fourth else ["LANE_4"]
    ) + ["LANE_5", "LANE_5"]
    assert bounds[-1][1] != bounds[-2][1]
    assert set(dispatched) == set(companion.LANES) - ({"LANE_4"} if unavailable_fourth else set())
    for lane in dispatched:
        slot = slots[lane]
        original = read_ranked_run_slot_v1(slot["global_slot_config"])
        saved = companion.runner.read(root / (lane + ".json"))
        assert saved["predecessor"] == slot["global_slot_config"]["n5_source"]
        assert original.selection.integrity_digest == saved["predecessor"]["selection_digest"]
        assert saved["generation"]["selection_digest"] == dispatched[lane]
    assert slots["LANE_4"]["global_slot_config"]["native_instrument_id"] == "MKR-USDT-SWAP"
    if not unavailable_fourth:
        assert companion.runner.read(root / "LANE_4.json")["instrument"] == "MKR-USDT-SWAP"
    for source in captured[1:]:
        assert all(
            r["current_global_rank"] is None
            for r in report(source)["prepared_instruments"].values()
        )


def test_four_slot_scheduler_keeps_offsets_and_never_dispatches_btc(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    five = companion.runner
    code = SimpleNamespace(git_sha="offline", working_tree_status="CLEAN")
    monkeypatch.setattr(five, "inspect_code_provenance_v1", lambda repo: code)
    slots = [
        dict(
            number=n,
            lane_id=f"LANE_{n}",
            native_id=native,
            surface=surface,
            offset_seconds=offset * 60,
            duration_seconds=duration * 60,
            global_slot_config={"native_instrument_id": native},
            producer=dict(module=five.MODULES[surface], mode=five.MODES[surface]),
        )
        for n, native, surface, offset, duration in five.SLOTS
        if n != 3
    ]
    plan = dict(
        repository_sha=code.git_sha,
        slot_scope="RANKING_SLOTS_ONLY",
        instrument_selection="FIXED_PREPARED_TEST_COHORT",
        slots=slots,
    )
    plan["plan_digest"] = five.digest_v1(plan)
    now = 1700000100.0

    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    bundle = dict(
        action="START_PREPARED_FIVE_SLOT_RUN",
        plan_digest=plan["plan_digest"],
        t0=iso(now),
        expires_at_utc=iso(now + 60),
        admission_wait_until_utc=iso(now + 11000),
    )
    with pytest.raises(ValueError, match="COHORT_SUPPLIER_REQUIRED"):
        five.run_five_slots_v1(plan, bundle)

    def drive(plan, slot, scheduled, until, *, run_slot):
        return dict(slot=slot["number"], offset=scheduled - now)

    result = five.run_five_slots_v1(
        plan,
        bundle,
        clock=lambda: now,
        ranked_companion=SimpleNamespace(drive=drive),
        run_slot=lambda *a, **kw: pytest.fail("Unexpected ordinary dispatch"),
    )
    assert [(s["slot"], s["offset"]) for s in result["slots"]] == [
        (1, 0),
        (2, 1200),
        (4, 3600),
        (5, 4800),
    ]
