"""Offline joins: signed Demo fixture -> original DDO -> GVEF, and fixed sequencing."""

from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import local

import pytest

from scripts.ops import prepared_five_slot_run_v1 as five
from scripts.ops import run_btc_demo_learning_session_v1 as learning
from src.ops.btc_demo_bounded_host_v1 import run_btc_demo_bounded_host_v1
from src.ops.btc_demo_session_control_v1 import utc_v1
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture
from tests.ops.test_btc_demo_bounded_host_v1 import (
    runtime_case as runtime_case,
    demo_entry as demo_entry,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def research_draft(root, config):
    instrument = config["fixed_pin"]["canonical_instrument_id"]
    bars, cfg, request = native_research_fixture(instrument, "c" * 64)
    root.mkdir()
    csv, settings, template = (
        root / name for name in ("bars.csv", "backtest.json", "descriptor.json")
    )
    bars.to_csv(csv)
    settings.write_text(json.dumps(cfg))
    profile = request.model_dump(mode="json", exclude={"learning_evidence_digest", "times"})
    profile.update(
        schema_version="offline_ddo_research_profile.v1",
        observed_surface="TESTNET",
        gap_dimensions=[],
    )
    template.write_text(
        json.dumps(
            dict(
                schema_version="offline_research_input.v1",
                instrument_id=instrument,
                bars_csv_sha256=sha256(csv.read_bytes()).hexdigest(),
                backtest_json_sha256=sha256(settings.read_bytes()).hexdigest(),
                profile=profile,
            )
        )
    )
    return dict(
        state=str(root / "gvef"),
        paper_runs=str(root / "paper"),
        shadow_runs=str(root / "shadow"),
        shadow_follow_ups=str(root / "follow"),
        testnet_root=config["testnet_root"],
        testnet_source="BOUNDED_HOST_ENTRY",
        research_inputs={
            instrument: [dict(template=str(template), bars=str(csv), config=str(settings))]
        },
        jobs_per_tick=1,
        history_jobs=4,
        retry_seconds=1,
        slot=dict(
            lane_id="LANE_3",
            surface="TESTNET",
            session_id=config["session_id"],
            instrument_id=instrument,
            venue_native_id=config["fixed_pin"]["native_instrument_id"],
            starts_at=None,
            ends_at=None,
        ),
    )


@pytest.mark.parametrize("net_switches", [0, 2])
def test_offline_reader_can_evaluate_retained_host_originals(runtime_case, tmp_path, net_switches):
    runtime, start, venue = runtime_case
    draft = research_draft(tmp_path / "research", runtime.config)

    def pause(seconds):
        if venue.net_count >= net_switches and venue.post_count and runtime.portfolio is not None:
            venue.clock = max(venue.clock + seconds, venue.start + 3600)
        else:
            venue.clock += seconds
            if venue.position is None:
                venue.mark += venue.direction * 600
            elif net_switches:
                from decimal import Decimal
                from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
                    restore_layered_core_episode_v1,
                )

                core = restore_layered_core_episode_v1(
                    runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
                )
                venue.mark = Decimal(str(core.running_reference.reference_price_r_t)) - (
                    1 if Decimal(venue.position["pos"]) > 0 else -1
                ) * Decimal(str(core.scope.d_t)) * Decimal("1.5")

    host = run_btc_demo_bounded_host_v1(
        runtime=runtime, operator_start=start, clock=lambda: venue.clock, sleep=pause
    )
    assert host["status"] == "CONFIRMED_CLOSED", host
    assert venue.net_count == net_switches
    assert not Path(draft["state"]).exists()
    tail = learning.finish_btc_learning_v1(
        runtime.config,
        draft,
        runtime.registration,
        code=CanonicalCodeProvenanceV1(runtime.config["repository_sha"], "CLEAN"),
    )
    assert tail["status"] == "PROCESSED", tail
    assert tail["original_first_fill_count"] == 1
    assert tail["research"]["jobs"][0]["status"] == "MECHANISM_PASS"
    completed = list((Path(draft["state"]) / "completed").glob("*.json"))
    assert len(completed) == 1
    digest = read_v1(completed[0])["learning_digest"]
    research = read_v1(Path(draft["state"]) / "offline-ddo-research" / digest / "result.json")
    assert research["evaluation"]["economic_status"] == "BLOCKED"
    assert tail["campaign"]["slot"]["starts_at"] == runtime.registration.started_at_utc.replace(
        "+00:00", "Z"
    )
    assert utc_v1(tail["campaign"]["slot"]["ends_at"]) - utc_v1(
        tail["campaign"]["slot"]["starts_at"]
    ) == timedelta(hours=1)
    lane = runtime.root / "testnet-state/LANE_3"
    before = {
        str(p): p.read_bytes()
        for name in ("ddo", "research-first-fills")
        for p in (lane / name).rglob("*")
        if p.is_file()
    }
    again = learning.finish_btc_learning_v1(
        runtime.config,
        draft,
        runtime.registration,
        code=CanonicalCodeProvenanceV1(runtime.config["repository_sha"], "CLEAN"),
    )
    assert again["status"] == "PROCESSED" and again["research"]["jobs"] == []
    assert all(Path(p).read_bytes() == body for p, body in before.items())
    from scripts.ops.btc_demo_bounded_learning_source_v1 import (
        read_bounded_btc_entry_measurement_v1,
    )

    original = runtime.root / "original-entry-g17-c1.json"
    body = original.read_bytes()
    changed = json.loads(body)
    changed["record_digest"] = "0" * 64
    original.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="ORIGINAL_PACKET_CHANGED"):
        read_bounded_btc_entry_measurement_v1(runtime.root)
    original.write_bytes(body)


def test_btc_campaign_refuses_other_session_root_instrument_and_dated_draft(runtime_case, tmp_path):
    runtime, _, venue = runtime_case
    draft = research_draft(tmp_path / "research", runtime.config)
    for field, value in (
        ("session_id", "foreign"),
        ("venue_native_id", "ETH-USDT-SWAP"),
        ("starts_at", "2026-11-24T00:00:00Z"),
    ):
        other = deepcopy(draft)
        other["slot"][field] = value
        with pytest.raises(ValueError, match="ORIGINAL_SESSION_REQUIRED"):
            learning.campaign_for_host_v1(runtime.config, other, started_at=venue.now())
    with pytest.raises(ValueError, match="ORIGINAL_SESSION_REQUIRED"):
        learning.campaign_for_host_v1(
            runtime.config,
            {**draft, "testnet_root": str(tmp_path / "other")},
            started_at=venue.now(),
        )
    assert not runtime.root.exists() and not venue.calls


@pytest.mark.parametrize("extra", [[], ["--run", "--operator-start", "/missing/start"]])
def test_retired_combined_command_refuses_before_opening_any_input(extra, capsys):
    with pytest.raises(SystemExit) as error:
        learning.main(["--config", "/missing/config", "--campaign-draft", "/missing/draft", *extra])
    assert error.value.code == 2
    assert "run_btc_demo_bounded_host_v1" in capsys.readouterr().err


@pytest.mark.parametrize("legacy", [False, True])
def test_prepare_slot_three_binds_only_the_host_inputs(tmp_path, monkeypatch, legacy):
    config_path = tmp_path / "config.json"
    config = dict(
        repository_sha="a" * 40,
        testnet_root=str(tmp_path / "demo"),
        fixed_pin=dict(instrument_source=str(tmp_path / "identity")),
        entry_budget_policy_path=str(tmp_path / "policy"),
    )
    config_path.write_text(json.dumps(config))
    slot = dict(
        session_id="btc",
        lane_id="LANE_3",
        native_id=five.SLOTS[2][1],
        duration_seconds=3600,
        prepared=str(tmp_path / "prepared.json"),
    )
    monkeypatch.setattr(
        five, "prepare_btc_demo_host_v1", lambda _: dict(**slot, source_blockers=[])
    )
    host = "scripts.ops.run_btc_demo_bounded_host_v1"
    producer = dict(module=host, arguments={"--config": str(config_path)})
    if legacy:
        producer = dict(
            module="scripts.ops.run_btc_demo_learning_session_v1",
            arguments={**producer["arguments"], "--campaign-draft": "/missing/draft"},
        )
    retained = []
    prepared = five._prepare_testnet_slot(slot, producer, config["repository_sha"], retained.append)
    assert prepared["producer"] == dict(module=host, arguments={"--config": str(config_path)})
    assert "campaign_draft" not in prepared
    assert list(map(Path, retained)) == [
        tmp_path / "prepared.json",
        config_path,
        tmp_path / "identity",
        tmp_path / "policy",
    ]
    assert Path(prepared["entry_input"]) == tmp_path / "authorization/start-inputs.json"


@pytest.mark.parametrize(
    "status,rc,expected",
    [
        ("CONFIRMED_CLOSED", 0, "COMPLETED"),
        ("CONFIRMED_NO_ENTRY", 0, "COMPLETED"),
        ("CLOSE_UNCONFIRMED_HOLD_RETAINED", 0, "PRODUCER_OPEN"),
        ("CONFIRMED_CLOSED", 2, "PRODUCER_OPEN"),
        (None, 0, "PRODUCER_OPEN"),
        ("FOREIGN", 0, "REJECT"),
    ],
)
def test_slot_three_accepts_only_its_own_host_outcome(tmp_path, status, rc, expected):
    from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

    root = tmp_path / "demo"
    root.mkdir()
    identity, policy, prepared = (tmp_path / name for name in ("identity", "policy", "prepared"))
    for path in (identity, policy, prepared):
        path.write_text("{}")
    config = dict(
        session_id="btc",
        testnet_root=str(root),
        fixed_pin={"instrument_source": str(identity)},
        entry_budget_policy_path=str(policy),
    )
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    now = datetime.now(timezone.utc)
    start = five.BtcDemoHostStartV1(
        "btc", digest(config), now.isoformat(), (now + timedelta(seconds=60)).isoformat()
    )
    start_path = tmp_path / "operator-start.json"
    start_path.write_text(json.dumps(asdict(start)))
    entry = dict(
        plan_digest="abc", lane_id="LANE_3", session_id="btc", operator_start=str(start_path)
    )
    pointer = tmp_path / "entry.json"
    pointer.write_text(json.dumps(entry))
    host = "scripts.ops.run_btc_demo_bounded_host_v1"
    slot = dict(
        lane_id="LANE_3",
        session_id="btc",
        surface="TESTNET",
        entry_input=str(pointer),
        prepared=str(prepared),
        producer=dict(module=host, arguments={"--config": str(config_path)}),
    )

    def execute(argv, output):
        assert argv == [
            str(five.REPO / "scripts/pt"),
            "-m",
            host,
            "--config",
            str(config_path),
            "--run",
            "--operator-start",
            str(start_path),
        ]
        if status:
            receipt = dict(session_id="btc", status=status, operator_start_digest=start.digest_v1())
            if status == "FOREIGN":
                receipt.update(status="CONFIRMED_CLOSED", operator_start_digest="0" * 64)
            (root / "bounded-host-progress.json").write_text(json.dumps(receipt))
        return rc

    hashes = {
        str(p): sha256(p.read_bytes()).hexdigest()
        for p in (config_path, identity, policy, prepared)
    }
    hashes[str(tmp_path / "unavailable-paper-research.csv")] = "a" * 64

    def run():
        return five.run_slot_v1(
            {"plan_digest": "abc", "input_sha256": hashes},
            slot,
            wait_until=now.timestamp(),
            clock=now.timestamp,
            execute=execute,
        )

    if expected == "REJECT":
        with pytest.raises(ValueError, match="FOREIGN_HOST_RECEIPT"):
            run()
    else:
        assert run() == dict(
            lane_id="LANE_3", status=expected, producer_exit_code=rc, host_status=status
        )


def test_fresh_plan_uses_only_test_inputs_even_for_legacy_templates(tmp_path, monkeypatch):
    from types import SimpleNamespace

    code = CanonicalCodeProvenanceV1("a" * 40, "CLEAN")
    monkeypatch.setattr(five, "inspect_code_provenance_v1", lambda _: code)
    monkeypatch.setattr(
        five,
        "read_ranked_run_slot_v1",
        lambda config: SimpleNamespace(
            instrument=SimpleNamespace(venue_native_inst_id=config["native_instrument_id"])
        ),
    )
    for number, native, surface, offset, minutes in five.SLOTS:
        lane = tmp_path / f"LANE_{number}"
        lane.mkdir()
        session = f"session_{number}"
        state = tmp_path / session
        args = {}
        producer = dict(module=five.MODULES[surface], arguments=args)
        if surface == "TESTNET":
            config = lane / "host.json"
            source = lane / "policy.json"
            source.write_text("{}")
            config.write_text(
                json.dumps(
                    dict(
                        repository_sha=code.git_sha,
                        testnet_root=str(state / "testnet"),
                        fixed_pin=dict(instrument_source=str(source)),
                        entry_budget_policy_path=str(source),
                    )
                )
            )
            args["--config"] = str(config)
            host = dict(
                session_id=session,
                native_id=native,
                lane_id=lane.name,
                duration_seconds=minutes * 60,
                source_blockers=[],
            )
            monkeypatch.setattr(five, "prepare_btc_demo_host_v1", lambda _: host)
        else:
            config = lane / "slot.json"
            config.write_text(
                json.dumps(
                    dict(
                        lane=lane.name,
                        session_id=session,
                        native_instrument_id=native,
                        surface=surface,
                    )
                )
            )
            producer["mode"] = "run"
            if surface == "SHADOW":
                args.update(
                    {
                        "--evidence-root": str(state / "sources/shadow" / session / "evidence"),
                        "--ranked-slot-config": str(config),
                        "--expected-repository-sha": code.git_sha,
                        "--companion-root": "/absent/learning",
                        "--gvef-campaign": "/absent/campaign",
                        "--o4-instrument-binding": "/absent/binding",
                    }
                )
                (lane / "vorregistrierung-entwurf.json").write_text(
                    json.dumps(
                        dict(
                            armed=False,
                            enabled=False,
                            fixture_non_authoritative=True,
                            planned_duration_seconds=minutes * 60,
                            earliest_start=0,
                            expires_at=0,
                        )
                    )
                )
            else:
                args.update(
                    {
                        "--run-root": str(state / "sources/paper" / session),
                        "--slot-config": str(config),
                        "--duration-seconds": minutes * 60,
                    }
                )
        (lane / "vorbereitung.json").write_text(
            json.dumps(
                dict(
                    slot=number,
                    instrument=native,
                    modus=surface,
                    versatz_min=offset,
                    laufzeit_min=minutes,
                    startzeit=None,
                    sitzung=session,
                    producer=producer,
                )
            )
        )
    plan = five.prepare_v1(tmp_path)
    five.verify_plan_v1(plan, code=code)
    for slot in plan["slots"]:
        assert slot["producer"].get("mode") == five.MODES[slot["surface"]]
        assert all(
            flag not in slot["producer"]["arguments"]
            for flag in ("--o4-instrument-binding", "--companion-root", "--gvef-campaign")
        )
        assert "campaign_draft" not in slot
    assert not list(tmp_path.glob("session_*"))


def test_later_five_slot_bundle_dispatches_offsets_without_waiting_for_other_tails(monkeypatch):
    code = CanonicalCodeProvenanceV1("a" * 40, "CLEAN")
    monkeypatch.setattr(five, "inspect_code_provenance_v1", lambda _: code)
    plan = dict(
        repository_sha=code.git_sha,
        input_sha256={},
        slots=[
            dict(
                number=n,
                lane_id=f"LANE_{n}",
                native_id=native,
                surface=surface,
                offset_seconds=offset * 60,
                duration_seconds=minutes * 60,
                producer=dict(module=five.MODULES[surface], mode=five.MODES[surface]),
            )
            for n, native, surface, offset, minutes in five.SLOTS
        ],
    )
    plan["plan_digest"] = digest_v1(plan)
    origin = datetime(2026, 11, 24, tzinfo=timezone.utc)
    bundle = dict(
        action="START_PREPARED_FIVE_SLOT_RUN",
        plan_digest=plan["plan_digest"],
        t0=origin.isoformat(),
        expires_at_utc=(origin + timedelta(minutes=1)).isoformat(),
        admission_wait_until_utc=(origin + timedelta(hours=4)).isoformat(),
    )
    state = local()
    calls = []

    def clock():
        return getattr(state, "now", origin.timestamp())

    def pause(seconds):
        state.now = clock() + seconds

    def run_slot(plan, slot, *, wait_until):
        calls.append((slot["lane_id"], clock() - origin.timestamp()))
        return dict(lane_id=slot["lane_id"], status="OFFLINE_DISPATCH_FIXTURE")

    result = five.run_five_slots_v1(plan, bundle, clock=clock, pause=pause, run_slot=run_slot)
    assert sorted(calls) == [(f"LANE_{n}", offset * 60) for n, _, _, offset, _ in five.SLOTS]
    assert len(result["slots"]) == 5
    legacy = deepcopy(plan)
    legacy["slots"][2]["producer"]["module"] = "scripts.ops.run_btc_demo_learning_session_v1"
    del legacy["plan_digest"]
    legacy["plan_digest"] = digest_v1(legacy)
    with pytest.raises(ValueError, match="FIXED_PLAN_CHANGED"):
        five.verify_plan_v1(legacy, code=code)
    with pytest.raises(ValueError, match="EXPLICIT_BOUND_START_REQUIRED"):
        five.run_five_slots_v1(plan, {**bundle, "plan_digest": "0" * 64}, clock=clock)
    with pytest.raises(ValueError, match="FRESH_START_WINDOW_REQUIRED"):
        five.run_five_slots_v1(plan, {**bundle, "t0": "2026-11-23T00:00:00Z"}, clock=clock)


def test_expired_entry_wait_never_invokes_producer(tmp_path):
    slot = dict(entry_input=str(tmp_path / "missing.json"), lane_id="LANE_4")
    result = five.run_slot_v1(
        {},
        slot,
        wait_until=0,
        clock=lambda: 1,
        execute=lambda *_: pytest.fail("no producer before valid original entry"),
    )
    assert result["status"] == "ENTRY_NOT_ADMITTED"


def test_cross_revision_admission_keeps_historical_occupancy_and_replays_policy(
    tmp_path, monkeypatch
):
    from src.ops import ranked_slot_run_source_v1 as source
    from src.ops.current_mf_member_to_pinned_cap23_n1_adapter_v1.adapter_v1 import (
        build_governed_cap23_pin_v1,
    )
    from src.ops.single_selected_future_policy_v1.producer_v1 import (
        run_single_selected_future_policy_v1,
    )
    from src.ops.single_selected_future_policy_v1.persistence_v1 import (
        load_and_validate_selection_v1,
    )
    from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
        load_and_validate_ranking_snapshot_v1,
    )
    from tests.ops import test_single_selected_future_runtime_binding_v1 as chain

    oldroot, newroot = tmp_path / "old", tmp_path / "new"
    oldroot.mkdir()
    newroot.mkdir()
    old = chain._build_chain(oldroot)
    prior = old["selection"]
    monkeypatch.setattr(chain, "REPO_SHA", "b" * 40)
    monkeypatch.setattr(chain, "SOURCE_EVENT", str(int(chain.SOURCE_EVENT) + 60000))
    monkeypatch.setattr(chain, "OBSERVED_UNIX", chain.OBSERVED_UNIX + 60)
    new = chain._build_chain(newroot)
    rank = load_and_validate_ranking_snapshot_v1(new["ranking_root"]).snapshot
    session = "new-session"
    root = newroot / session / "LANE_1"
    pin = build_governed_cap23_pin_v1(
        canonical_instrument_id=prior.instrument_id,
        ranking_snapshot=rank.to_dict(),
        lane_state_root=root,
    )
    result = run_single_selected_future_policy_v1(
        state_root=root,
        ranking_state_root=new["ranking_root"],
        repository_sha=chain.REPO_SHA,
        producer_observed_at_unix=chain.OBSERVED_UNIX,
        session_id=session,
        previous_selection=prior.to_dict(),
        load_previous_from_state=False,
        governed_pin=pin,
    )
    assert result["ok"], result
    selected = load_and_validate_selection_v1(root).selection
    assert selected.previous_selection_id == prior.selection_id
    assert selected.selected_at_event_time == prior.selected_at_event_time
    assert selected.config_digest != prior.config_digest  # revision is part of this digest
    assert rank.event_time > prior.ranking_event_time
    original = source.RankedRunSlotV1("LANE_1", prior, None, "old-universe", "original-transition")
    admission = dict(
        occupancy=original.reference(),
        selection_root=str(root),
        ranking_root=str(new["ranking_root"]),
        universe_root=str(new["universe_root"]),
        selection_digest=selected.integrity_digest,
        repository_sha=chain.REPO_SHA,
        original_repository_sha=prior.repository_sha,
    )
    cfg = dict(surface="SHADOW", session_id=session, shadow_entry_admission=admission)
    current = source.read_shadow_entry_admission_v1(cfg, original)
    assert current.selection.repository_sha != original.selection.repository_sha
    assert current.selection.previous_selection_id == prior.selection_id
    assert current.selection.selected_at_event_time == prior.selected_at_event_time
    for field, value in (
        ("original_repository_sha", "c" * 40),
        ("repository_sha", "d" * 40),
        ("selection_digest", "e" * 64),
    ):
        with pytest.raises(ValueError):
            source.read_shadow_entry_admission_v1(
                {**cfg, "shadow_entry_admission": {**admission, field: value}}, original
            )
    assert original.selection == prior


@pytest.mark.parametrize("number", [1, 2, 4, 5])
@pytest.mark.parametrize(
    "outcome",
    ["complete", "no-fill", "blocked", "missing", "interrupted", "failed-exit", "foreign"],
)
def test_slot_closes_from_its_own_producer_only(tmp_path, monkeypatch, number, outcome):
    from types import SimpleNamespace

    _, native, surface, _, minutes = five.SLOTS[number - 1]
    shadow = surface == "SHADOW"
    session = f"session_lane_{number}"
    state = tmp_path / session
    state.mkdir()
    archive = state / "sources" / ("shadow" if shadow else "paper") / session
    if shadow:
        archive /= "evidence"
    args = {"--evidence-root" if shadow else "--run-root": str(archive)}
    entry = state / "entry.json"
    entry.write_text("{}")
    slot = dict(
        lane_id=f"LANE_{number}",
        session_id=session,
        native_id=native,
        entry_input=str(entry),
        duration_seconds=minutes * 60,
        surface=surface,
        producer=dict(module=five.MODULES[surface], mode=five.MODES[surface]),
    )
    monkeypatch.setattr(five, "admit_entry_v1", lambda *_, **__: (args, None))

    def execute(argv, output):
        assert argv == [
            str(five.REPO / "scripts/pt"),
            "-m",
            five.MODULES[surface],
            five.MODES[surface],
            *args,
            str(archive),
        ]
        assert output == state / "producer.log"
        archive.mkdir(parents=True)
        if outcome != "missing":
            if shadow:
                (archive / "terminal_verdict.json").write_text("{}")
                (archive / "prereg.json").write_text(
                    json.dumps(
                        dict(
                            session_id="other" if outcome == "foreign" else session,
                            planned_duration_seconds=minutes * 60,
                            fixture_non_authoritative=False,
                            expected_repository_sha="a" * 40,
                            evidence_root=str(archive),
                            instrument_allowlist=[native],
                        )
                    )
                )
                pin = sha256((archive / "prereg.json").read_bytes()).hexdigest()
                (archive / "integrity_manifest.json").write_text(
                    json.dumps({"digests": {"prereg.json": pin}})
                )
            else:
                (archive / "closeout.json").write_text(
                    json.dumps(
                        dict(
                            status=(
                                "BLOCKED"
                                if outcome == "blocked"
                                else "WINDOW_ENDED_BEFORE_FIRST_FILL"
                                if outcome == "no-fill"
                                else "WINDOW_ENDED_OCCUPIED"
                            )
                        )
                    )
                )
                (archive / "window.json").write_text(
                    json.dumps(
                        dict(
                            started_at=1,
                            duration_seconds=1 if outcome == "foreign" else minutes * 60,
                        )
                    )
                )
                if outcome == "interrupted":
                    (archive / "STOP").touch()
        return 2 if outcome == "failed-exit" else 0

    def verify(*, evidence_root):
        assert evidence_root == archive
        return SimpleNamespace(
            verified=True,
            verdict="ABORT" if outcome == "blocked" else "PASS",
            incomplete=outcome == "interrupted",
        )

    monkeypatch.setattr(five, "verify_wallclock_evidence_bundle_v1", verify)

    def run():
        return five.run_slot_v1({"repository_sha": "a" * 40}, slot, wait_until=0, execute=execute)

    if outcome == "foreign":
        with pytest.raises(
            ValueError, match="SHADOW_RECEIPT_SCOPE_MISMATCH|ORIGINAL_WINDOW_CHANGED"
        ):
            run()
    else:
        result = run()
        assert result["status"] == (
            "COMPLETED" if outcome in {"complete", "no-fill"} else "PRODUCER_OPEN"
        )
        assert result["evidence_root"] == str(archive)
        assert "research" not in result


@pytest.mark.parametrize(
    "status,expected",
    [("COMPLETED", 0), ("ENTRY_NOT_ADMITTED", 2), ("PRODUCER_OPEN", 2)],
)
def test_common_cli_keeps_incomplete_runs_nonzero(tmp_path, monkeypatch, capsys, status, expected):
    plan = tmp_path / "plan.json"
    start = tmp_path / "start.json"
    plan.write_text("{}")
    start.write_text("{}")
    monkeypatch.setattr(five, "run_five_slots_v1", lambda *args: dict(slots=[dict(status=status)]))
    assert five.main(["--plan", str(plan), "--run", "--start-bundle", str(start)]) == expected
    assert json.loads(capsys.readouterr().out)["slots"][0]["status"] == status


def test_changed_prepared_input_blocks_before_any_producer(tmp_path):
    path = tmp_path / "original.json"
    path.write_text("{}")
    plan = dict(input_sha256={str(path): sha256(path.read_bytes()).hexdigest()})
    path.write_text('{"changed":true}')
    with pytest.raises(ValueError, match="FIVE_SLOT_INPUT_CHANGED"):
        five.run_slot_v1(plan, {}, wait_until=0, execute=lambda *_: pytest.fail("no producer"))
