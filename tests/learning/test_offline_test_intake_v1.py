"""The recurring tick keeps work identity, evidence and finite processing across retries."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    offline_test_intake_v1,
)

import json
from pathlib import Path

import pytest

from scripts.ops import run_recurrent_offline_research_v1 as campaign_ops
from scripts.ops.btc_demo_entry_learning_handoff_v1 import btc_demo_entry_learning_handoff_v1
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.offline_ddo_research_cycle_v1 import run_offline_testnet_ddo_research_cycle_v1
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from tests.learning.test_learning_current_decision_contract_realignment_v1 import (
    _resolve_enter_long_binding,
)
from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture
from tests.trading.master_v2 import test_double_play_entry_exit_policy_v0 as policy_inputs


def test_tick_latches_dataset_excludes_open_paper_and_skips_completed_source(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    instrument = "okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap"
    start = datetime(2026, 11, 14, 20, 0, tzinfo=timezone.utc)
    code = CanonicalCodeProvenanceV1("b" * 40, "CLEAN")
    paper, shadow, followups = (root / name for name in ("paper", "shadow", "followups"))
    for path in (paper, shadow, followups):
        path.mkdir()
    sealed = paper / "001"
    sealed.mkdir()
    (sealed / "MANIFEST.sha256").touch()
    (sealed / "paper-closeout.json").write_text('{"error":null,"status":"WINDOW_ENDED"}')
    closed_id = "simulated-accounting:" + "a" * 64
    open_id = "simulated-accounting:" + "b" * 64
    for episode, closed in ((closed_id, True), (open_id, False)):
        folder = sealed / "episodes" / episode
        folder.mkdir(parents=True)
        (folder / "exit_policy_state_v1.json").write_text(
            json.dumps({"simulated_accounting_close": {}} if closed else {})
        )
    digest = "c" * 64
    bars, cfg, request = native_research_fixture(instrument, digest)
    csv, config = root / "bars.csv", root / "config.json"
    bars.to_csv(csv)
    config.write_text(json.dumps(cfg))
    profile = request.model_dump(mode="json", exclude={"learning_evidence_digest", "times"})
    profile.update(
        schema_version="offline_ddo_research_profile.v1",
        gap_dimensions=[],
        observed_surface="PAPER_EXCHANGE",
    )
    template = root / "input.json"
    template.write_text(
        json.dumps(
            {
                "schema_version": "offline_research_input.v1",
                "instrument_id": instrument,
                "bars_csv_sha256": sha256(csv.read_bytes()).hexdigest(),
                "backtest_json_sha256": sha256(config.read_bytes()).hexdigest(),
                "profile": profile,
            }
        )
    )
    campaign = campaign_ops.ResearchCampaignV1.model_validate(
        dict(
            state=root / "state",
            paper_runs=paper,
            shadow_runs=shadow,
            shadow_follow_ups=followups,
            research_inputs={instrument: [dict(template=template, bars=csv, config=config)]},
            jobs_per_tick=1,
            history_jobs=3,
            retry_seconds=60,
        )
    )
    with pytest.raises(ValueError, match="SEPARATE_WORKSPACE"):
        campaign_ops.tick_test_archive_v1(
            campaign.model_copy(update={"state": paper / "inside"}), code=code, now=start
        )
    assert not (paper / "inside").exists()
    observed = []

    def source(workspace, item, selected):
        assert item["episode"] == closed_id
        return {
            "learning_evidence": {
                "content_hash": digest,
                "observed_at_utc": "2026-11-14T19:00:00Z",
                "outcome_evidence_provenance": {"instrument_id": instrument},
            }
        }, {}

    def research(state, cycle, **kwargs):
        observed.append(kwargs["request"].model_dump())
        if len(observed) == 1:
            return {"status": "MECHANISM_INCOMPLETE"}
        result = {
            "status": "FIRST_SEARCH_EXHAUSTED",
            "learning_evidence_digest": cycle,
            "first_artifact_id": None,
            "next_artifact_id": None,
        }
        campaign_ops.publish_v1(state / "offline-ddo-research" / cycle / "result.json", result)
        return result

    monkeypatch.setattr(campaign_ops, "_read_source", source)
    monkeypatch.setattr(campaign_ops, "run_offline_paper_ddo_research_cycle_v1", research)
    # This scheduling test replaces scientific execution with a minimal fake.
    # Complete original-owner chain admission is tested with actual engine
    # packets in test_learning_research_chain_readback_v1.
    monkeypatch.setattr(campaign_ops, "read_learning_research_chain_v1", lambda *args: {})
    tick = campaign_ops.tick_test_archive_v1
    assert tick(campaign, code=code, now=start)["jobs"][0]["status"] == "MECHANISM_INCOMPLETE"
    job = campaign.state / "jobs" / (digest + ".json")
    original = job.read_bytes()
    assert tick(campaign, code=code, now=start + timedelta(seconds=59))["jobs"] == []
    assert tick(campaign, code=code, now=start + timedelta(minutes=1))["jobs"][0]["status"] == (
        "FIRST_SEARCH_EXHAUSTED"
    )
    assert job.read_bytes() == original
    assert observed[0] == observed[1]
    assert tick(campaign, code=code, now=start + timedelta(minutes=2))["jobs"] == []
    assert len(observed) == 2
    assert read_v1(campaign.state / "completed" / (digest + ".json"))["authority"] == "NONE"


@offline_test_intake_v1("TESTNET")
def test_demo_decision_join_reaches_isolated_gvef_and_replays_once(tmp_path, monkeypatch):
    root, source, measurement = _demo_original(tmp_path, monkeypatch)
    instrument = measurement["instrument_id"]
    output = root / "lane3"
    before = source.read_bytes()
    with pytest.raises(ValueError, match="ORIGINAL_DOUBLE_PLAY_DECISION_MISMATCH"):
        btc_demo_entry_learning_handoff_v1(
            decision_ledger=source,
            output_root=output,
            measurement={**measurement, "instrument_id": "foreign-instrument"},
        )
    assert not output.exists()
    handoff = btc_demo_entry_learning_handoff_v1(
        decision_ledger=source,
        output_root=output,
        measurement=measurement,
    )
    assert handoff == btc_demo_entry_learning_handoff_v1(
        decision_ledger=source,
        output_root=output,
        measurement=measurement,
    )
    assert source.read_bytes() == before
    evidence = handoff["learning_evidence"]
    assert evidence["outcome_semantic_class"] == "TESTNET_VENUE_EVIDENCE"
    assert evidence["outcome_evidence_provenance"]["fill_source_type"] == "VENUE_TESTNET"
    bars, cfg, request = native_research_fixture(instrument, evidence["content_hash"])
    times = {
        key: (datetime(2026, 9, 5, 13, tzinfo=timezone.utc) + timedelta(minutes=index))
        .isoformat()
        .replace("+00:00", "Z")
        for index, key in enumerate(type(request.times).model_fields)
    }
    request = type(request).model_validate(
        {
            **request.model_dump(mode="json"),
            "observed_surface": "TESTNET",
            "gap_dimensions": [],
            "times": times,
        }
    )
    result = run_offline_testnet_ddo_research_cycle_v1(
        output,
        "demo-offline",
        handoff=handoff,
        request=request,
        bars=bars,
        cfg=cfg,
        code=CanonicalCodeProvenanceV1("b" * 40, "CLEAN"),
    )
    assert result["status"] == "MECHANISM_PASS", result
    assert result["evaluation"]["economic_status"] == "BLOCKED"


def test_archive_scope_cannot_nest_another_lane_or_survive_failure():
    from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
        require_learning_surface_v1,
    )

    with (
        pytest.raises(ValueError, match="INVALID_OFFLINE_TEST_INTAKE"),
        offline_test_intake_v1("LIVE"),
    ):
        pytest.fail()
    with pytest.raises(ValueError, match="MIXED_TEST_ARCHIVES"):
        with offline_test_intake_v1("SHADOW"):
            require_learning_surface_v1("SHADOW")
            with offline_test_intake_v1("TESTNET"):
                pytest.fail()
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        require_learning_surface_v1("SHADOW")


def _demo_original(tmp_path, monkeypatch):
    instrument = "okx_eea:linear_dated_future:BTC:USD:USD:btc-usd_um_xperp-310328"
    monkeypatch.setattr(policy_inputs, "_INSTRUMENT", instrument)
    capture, decision_ref, dp = _resolve_enter_long_binding()
    root = tmp_path.resolve()
    source = root / "decision-source.jsonl"
    ledger = AppendOnlyDdoLedgerV0(source)
    for row in capture.captured_records:
        ledger.append(row)
    decision = ledger.get(decision_ref)
    measurement = {
        "authority": "NONE",
        "execution_environment": "TESTNET",
        "lane_id": "LANE_3",
        "session_id": "demo-fixture",
        "episode_id": "b" * 64,
        "instrument_id": instrument,
        "venue_native_id": "BTC-USD_UM_XPERP-310328",
        "decision_id": dp.policy_decision_id,
        "decision_outcome": "ENTER_LONG",
        "config_digest": decision["config_hash"],
        "source_digest": "d" * 64,
        "envelope_created_utc": "2026-09-05T12:00:01Z",
        "confirmed_at_utc": "2026-09-05T12:00:03Z",
        "opening_fill": {"filled_quantity": "0.0001", "fees": []},
    }
    return root, source, measurement


def test_archive_tick_reads_demo_ledger_and_reopens_completed_research(tmp_path, monkeypatch):
    root, source, measurement = _demo_original(tmp_path, monkeypatch)
    instrument = measurement["instrument_id"]
    start = datetime(2026, 9, 5, 12, tzinfo=timezone.utc)
    measurement["opening_fill"]["first_fill_time_ms"] = int(start.timestamp() * 1000) + 2000
    testnet = root / "testnet"
    lane = testnet / "testnet-state" / "LANE_3"
    fills = lane / "research-first-fills"
    fills.mkdir(parents=True)
    (fills / (measurement["episode_id"] + ".json")).write_text(json.dumps(measurement))
    (lane / "ddo").mkdir()
    ledger = lane / "ddo" / campaign_ops.LEDGER_FILENAME_DEFAULT
    source.rename(ledger)
    before = ledger.read_bytes()
    # The fixture stands in for the Demo archive reader. The decision join,
    # learning state, native search, GVEF and cold chain readback are real.
    monkeypatch.setattr(
        campaign_ops,
        "read_btc_demo_first_fill_for_research_v1",
        lambda path, key: json.loads(
            (
                path / "testnet-state" / "LANE_3" / "research-first-fills" / (key + ".json")
            ).read_bytes()
        ),
    )
    bars, cfg, request = native_research_fixture(instrument, "a" * 64)
    csv = root / "bars.csv"
    bars.to_csv(csv)
    config = root / "config.json"
    config.write_text(json.dumps(cfg))
    profile = request.model_dump(mode="json", exclude={"learning_evidence_digest", "times"})
    profile.update(
        schema_version="offline_ddo_research_profile.v1",
        gap_dimensions=[],
        observed_surface="TESTNET",
    )
    template = root / "profile.json"
    template.write_text(
        json.dumps(
            dict(
                schema_version="offline_research_input.v1",
                instrument_id=instrument,
                bars_csv_sha256=sha256(csv.read_bytes()).hexdigest(),
                backtest_json_sha256=sha256(config.read_bytes()).hexdigest(),
                profile=profile,
            )
        )
    )
    campaign = campaign_ops.ResearchCampaignV1(
        state=root / "learning",
        paper_runs=root / "paper",
        shadow_runs=root / "shadow",
        shadow_follow_ups=root / "shadow-output",
        research_inputs={instrument: [dict(template=template, bars=csv, config=config)]},
        jobs_per_tick=1,
        history_jobs=1,
        retry_seconds=60,
        testnet_root=testnet,
        slot=dict(
            lane_id="LANE_3",
            surface="TESTNET",
            session_id=measurement["session_id"],
            instrument_id=instrument,
            venue_native_id=measurement["venue_native_id"],
            starts_at=start,
            ends_at=start + timedelta(hours=1),
        ),
    )
    for folder in (campaign.paper_runs, campaign.shadow_runs, campaign.shadow_follow_ups):
        folder.mkdir()

    def tick():
        return campaign_ops.tick_test_archive_v1(
            campaign,
            code=CanonicalCodeProvenanceV1("b" * 40, "CLEAN"),
            now=start + timedelta(hours=2),
        )

    result = tick()
    assert result["authority"] == "NONE"
    assert result["jobs"][0]["status"] == "MECHANISM_PASS", result["jobs"][0].get("reason")
    assert tick()["jobs"] == []
    assert before == ledger.read_bytes()
    ledger.write_bytes(b"")
    assert tick()["jobs"][0]["status"] == "BLOCKED"


def test_surface_specific_dataset_and_late_i17_binding(tmp_path):
    from types import SimpleNamespace
    from src.experiments.campaign_reality_gap_return_v1 import _check_source

    with (
        offline_test_intake_v1("SHADOW"),
        pytest.raises(ValueError, match="I17_OBSERVATION_SURFACE_MISMATCH"),
    ):
        _check_source({"observed_surface": "LIVE", "schema_version": "i17_reality_gap_inputs.v1"})
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)

    def descriptor(surface, days):
        ref = tmp_path / surface
        ref.write_text(
            json.dumps(
                dict(
                    profile=dict(
                        observed_surface=surface,
                        bars_known_at=(now - timedelta(days=days)).isoformat(),
                    )
                )
            )
        )
        return SimpleNamespace(template=ref)

    paper = descriptor("PAPER_EXCHANGE", 1)
    shadow = descriptor("SHADOW", 2)
    campaign = SimpleNamespace(research_inputs={"asset": [paper, shadow]})
    observation = {"observed_at_utc": (now - timedelta(minutes=1)).isoformat()}
    assert (
        campaign_ops._select_input(campaign, "asset", observation, now, surface="SHADOW") is shadow
    )
    assert (
        campaign_ops._select_input(campaign, "asset", observation, now, surface="TESTNET") is None
    )


def test_archive_cli_is_explicit_and_never_uses_test_storage_for_learning(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path.resolve()
    folders = {key: root / key for key in ("paper_runs", "shadow_runs", "shadow_follow_ups")}
    for path in folders.values():
        path.mkdir()
    state = root / "learning"
    campaign = campaign_ops.ResearchCampaignV1(
        **folders, state=state, jobs_per_tick=1, retry_seconds=1, history_jobs=1, research_inputs={}
    )
    path = root / "archive.json"
    path.write_text(campaign.model_dump_json())
    monkeypatch.setattr(
        campaign_ops,
        "inspect_code_provenance_v1",
        lambda _: CanonicalCodeProvenanceV1("b" * 40, "CLEAN"),
    )
    for args, reason in (
        (["--campaign", str(path)], "TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"),
        (["--campaign", str(path), "--test-archive", str(path)], "not allowed"),
    ):
        with pytest.raises(SystemExit) as exc:
            campaign_ops.main(args)
        assert exc.value.code == 2 and reason in capsys.readouterr().err
        assert not state.exists()
    assert campaign_ops.main(["--test-archive", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"authority": "NONE", "jobs": []}
    for source in folders.values():
        path.write_text(campaign.model_copy(update={"state": source / "learn"}).model_dump_json())
        with pytest.raises(SystemExit) as exc:
            campaign_ops.main(["--test-archive", str(path)])
        assert exc.value.code == 2
        assert "SEPARATE_WORKSPACE_REQUIRED" in capsys.readouterr().err
        assert not list(source.iterdir())
