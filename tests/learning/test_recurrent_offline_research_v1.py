"""The recurring tick keeps work identity, evidence and finite processing across retries."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from scripts.ops import run_recurrent_offline_research_v1 as campaign_ops
from scripts.ops.btc_demo_entry_learning_handoff_v1 import btc_demo_entry_learning_handoff_v1
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from tests.learning.test_learning_current_decision_contract_realignment_v1 import (
    _resolve_enter_long_binding,
)
from tests.learning.test_offline_ddo_research_cycle_v1 import offline_cycle as offline_cycle
from tests.trading.master_v2 import test_double_play_entry_exit_policy_v0 as policy_inputs


@pytest.mark.parametrize(
    "surface_key", ["paper_runs", "shadow_runs", "shadow_follow_ups", "testnet_root", "slot"]
)
def test_old_campaign_is_rejected_before_opening_archives(tmp_path, capsys, surface_key):
    config = tmp_path / "campaign.json"
    config.write_text(
        json.dumps({surface_key: str(tmp_path / "absent"), "state": str(tmp_path / "output")})
    )
    with pytest.raises(SystemExit) as stopped:
        campaign_ops.main(["--campaign", str(config)])
    assert stopped.value.code == 2
    assert campaign_ops.TEST_SOURCE_EXCLUDED in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [config]


def test_independent_campaign_uses_only_its_own_plan_and_research_inputs(
    offline_cycle, monkeypatch, capsys
):
    from tests.learning.test_offline_ddo_learning_follow_up_v1 import _time

    root, ledger, _, digest, bars, cfg, request = offline_cycle
    bars.to_csv(root / "bars.csv")
    (root / "config.json").write_text(json.dumps(cfg))
    profile = dict(
        request.model_dump(exclude={"learning_evidence_digest"}),
        schema_version="offline_ddo_research_profile.v1",
        follow_up_times={
            "meta": _time(16, 8),
            "search": _time(16, 9),
            "measurement": _time(16, 10),
        },
    )
    (root / "profile.json").write_text(json.dumps(profile))
    config = dict(
        schema_version="independent_learning_campaign.v1",
        state=str(root),
        cycle="first",
        plan_digest=digest,
        profile="profile.json",
        bars="bars.csv",
        config="config.json",
    )
    declaration = root / "campaign.json"
    declaration.write_text(json.dumps(config))
    monkeypatch.setattr(
        campaign_ops,
        "inspect_code_provenance_v1",
        lambda _: CanonicalCodeProvenanceV1("b" * 40, "CLEAN"),
    )
    before = ledger.read_bytes()
    assert campaign_ops.main(["--campaign", str(declaration)]) == 0
    (job,) = json.loads(capsys.readouterr().out)["jobs"]
    assert job["status"] == "MECHANISM_PASS"
    assert job["first_artifact_id"] != job["next_artifact_id"]
    assert job["learning_evidence_digest"] == request.learning_evidence_digest
    assert job["follow_up"]["decision"]["action"] != "HOLD"
    assert campaign_ops.main(["--campaign", str(declaration)]) == 0
    assert json.loads(capsys.readouterr().out)["jobs"] == [job]
    assert ledger.read_bytes() == before
    declaration.write_text(json.dumps({**config, "bars": "../shadow-runs/bars.csv"}))
    with pytest.raises(SystemExit):
        campaign_ops.main(["--campaign", str(declaration)])
    assert "LEARNING_WORKSPACE_INPUT_REQUIRED" in capsys.readouterr().err


def test_future_dataset_cannot_be_selected(tmp_path):
    root = tmp_path.resolve()
    template = root / "input.json"
    template.write_text('{"profile":{"bars_known_at":"2026-11-15T00:00:00Z"}}')
    selected = campaign_ops.ResearchInputV1(
        template=template, bars=root / "bars", config=root / "config"
    )
    campaign = campaign_ops.ResearchCampaignV1(
        state=root / "state",
        paper_runs=root,
        shadow_runs=root,
        shadow_follow_ups=root,
        research_inputs={"asset": [selected]},
        jobs_per_tick=1,
        history_jobs=1,
        retry_seconds=1,
    )
    assert (
        campaign_ops._select_input(
            campaign,
            "asset",
            {"observed_at_utc": "2026-11-14T19:00:00Z"},
            datetime(2026, 11, 14, 21, tzinfo=timezone.utc),
        )
        is None
    )


def test_campaign_history_only_uses_completed_jobs_known_at_search(tmp_path):
    workspace = campaign_ops.EvaluationReceiptArchiveV1(tmp_path.resolve())
    now = datetime(2026, 11, 14, 21, tzinfo=timezone.utc)
    for digest, clock in (("a", now - timedelta(seconds=1)), ("b", now + timedelta(seconds=1))):
        publish_v1(
            workspace.safe_path_v1(Path("completed") / (digest + ".json")),
            {
                "instrument_id": "instrument",
                "strategy_id": "strategy",
                "strategy_version": "1",
                "learning_digest": digest,
                "artifacts": [digest],
                "completed_at_utc": campaign_ops._utc(clock),
            },
        )
    history = campaign_ops._history(workspace, "instrument", "strategy", "1", now)
    assert [row["learning_digest"] for row in history] == ["a"]


def test_slot_scope_rejects_crosswired_sources_and_end_boundary():
    slot = campaign_ops.ResearchSlotScopeV1(
        lane_id="LANE_3",
        surface="TESTNET",
        session_id="btc-demo-unit",
        instrument_id="canonical-btc",
        venue_native_id="BTC-USD_UM_XPERP-310328",
        starts_at="2026-11-18T14:30:00+01:00",
        ends_at="2026-11-18T16:30:00+01:00",
    )
    valid = dict(
        session_id="btc-demo-unit",
        instrument_id="canonical-btc",
        venue_native_id="BTC-USD_UM_XPERP-310328",
        decision_time="2026-11-18T13:30:00Z",
    )
    slot.require_source(**valid)
    for key, value in (
        ("session_id", "other-session"),
        ("instrument_id", "canonical-irys"),
        ("venue_native_id", "BTC-USDT-SWAP"),
        ("decision_time", "2026-11-18T15:30:00Z"),
    ):
        with pytest.raises(ValueError, match="RESEARCH_SLOT_SOURCE_SCOPE_MISMATCH"):
            slot.require_source(**{**valid, key: value})


def test_demo_decision_cannot_enter_learning(tmp_path, monkeypatch):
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
    output = root / "lane3"
    before = source.read_bytes()
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        btc_demo_entry_learning_handoff_v1(
            decision_ledger=source,
            output_root=output,
            measurement={**measurement, "instrument_id": "foreign-instrument"},
        )
    assert not output.exists()
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        btc_demo_entry_learning_handoff_v1(
            decision_ledger=source,
            output_root=output,
            measurement=measurement,
        )
    assert not (output / "offline-ddo-research").exists()
    assert source.read_bytes() == before
