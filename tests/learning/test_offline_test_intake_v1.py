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


@pytest.fixture
def paper_tick(tmp_path, monkeypatch):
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
    return campaign, code, start, digest, observed


def test_tick_latches_dataset_excludes_open_paper_and_skips_completed_source(paper_tick):
    campaign, code, start, digest, observed = paper_tick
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


def _demo_campaign(tmp_path, monkeypatch):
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

    return campaign, measurement, fills, ledger


def test_archive_tick_reads_demo_ledger_and_reopens_completed_research(tmp_path, monkeypatch):
    campaign, _, _, ledger = _demo_campaign(tmp_path, monkeypatch)
    before = ledger.read_bytes()
    start = campaign.slot.starts_at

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


@pytest.mark.parametrize("hours", [-2, 0, 2])
def test_archive_history_uses_instants_including_exact_cutoff(tmp_path, hours):
    workspace = campaign_ops.EvaluationReceiptArchiveV1(tmp_path.resolve())
    cut = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
    for key, stamp in [
        ("a", "2026-12-31T23:30:00.000000001Z"),
        ("b", "2026-12-31T23:30:00Z"),
        ("c", "2026-12-31T23:29:59.999999Z"),
        ("d", "2026-12-31T23:30:00.000Z"),
    ]:
        campaign_ops.publish_v1(
            tmp_path / "completed" / (key + ".json"),
            dict(
                instrument_id="asset",
                strategy_id="ma",
                strategy_version="1",
                artifacts=["trial"],
                learning_digest=key,
                completed_at_utc=stamp,
            ),
        )
    as_of = cut.astimezone(timezone(timedelta(hours=hours)))
    rows = campaign_ops._history(workspace, "asset", "ma", "1", as_of)
    assert [r["learning_digest"] for r in rows] == ["c", "b", "d"]


def test_archive_normalizes_before_freeze_and_retry(paper_tick):
    campaign, code, start, digest, observed = paper_tick
    tick = campaign_ops.tick_test_archive_v1
    with pytest.raises(ValueError, match="CLOCK_REQUIRES_TIMEZONE"):
        tick(campaign, code=code, now=start.replace(tzinfo=None))
    assert not campaign.state.exists()
    offset = start.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert tick(campaign, code=code, now=offset)["jobs"][0]["status"] == "MECHANISM_INCOMPLETE"
    job = campaign.state / "jobs" / (digest + ".json")
    frozen = job.read_bytes()
    profile = read_v1(job)["profile"]
    assert profile["times"]["baseline_search"] == "2026-11-14T20:00:00.000001Z"
    assert all(value.endswith("Z") for value in profile["follow_up_times"].values())
    retry = json.loads(next((campaign.state / "retry").glob("*.json")).read_text())
    assert retry["retry_at_utc"] == "2026-11-14T20:01:00.000000Z"
    assert (
        tick(campaign, code=code, now=start + timedelta(minutes=1))["jobs"][0]["status"]
        == "FIRST_SEARCH_EXHAUSTED"
    )
    assert observed[0] == observed[1] and job.read_bytes() == frozen


@pytest.mark.parametrize(
    "surfaces", [("PAPER_EXCHANGE", "SHADOW"), ("PAPER_EXCHANGE",), ("SHADOW",)]
)
def test_archive_fair_across_ticks_and_waiting_sources(paper_tick, monkeypatch, surfaces):
    campaign, code, start, _, _ = paper_tick
    for name in ("a", "b"):
        folder = campaign.shadow_follow_ups / name
        folder.mkdir()
        (folder / "completion.json").touch()
    if "SHADOW" not in surfaces:
        monkeypatch.setattr(campaign_ops, "_discover_shadow", lambda _: [])
    episodes = ("p1", "p2") if "PAPER_EXCHANGE" in surfaces else ()
    monkeypatch.setattr(campaign_ops, "closed_paper_episode_ids_v1", lambda _: episodes)
    monkeypatch.setattr(campaign_ops, "_read_source", lambda *_: ({}, {}))
    monkeypatch.setattr(campaign_ops, "_run_one", lambda *_: "WAITING_FOR_RESEARCH_INPUT")
    tick = campaign_ops.tick_test_archive_v1
    seen = []
    for i in range(len(surfaces) * 2):
        reopened = campaign_ops.ResearchCampaignV1.model_validate_json(campaign.model_dump_json())
        jobs = tick(reopened, code=code, now=start + timedelta(minutes=5 * i))["jobs"]
        assert len(jobs) == 1
        seen.append(jobs[0]["source"])
    assert len({campaign_ops.digest_v1(s) for s in seen}) == len(seen)
    assert [s["surface"] for s in seen] == list(surfaces) * 2


def test_archive_rejects_bad_phase_before_publication(paper_tick, monkeypatch):
    campaign, code, start, digest, observed = paper_tick
    build = campaign_ops._profile

    def reversed_times(*args):
        profile = build(*args)
        return profile.model_copy(
            update={
                "times": profile.times.model_copy(
                    update={"first_search": profile.times.baseline_search}
                )
            }
        )

    with monkeypatch.context() as mp:
        mp.setattr(campaign_ops, "_profile", reversed_times)
        result = campaign_ops.tick_test_archive_v1(campaign, code=code, now=start)
    assert result["jobs"][0]["reason"] == "OFFLINE_RESEARCH_TIME_ORDER_MISMATCH"
    assert not observed
    path = campaign.state / "jobs" / (digest + ".json")
    assert not path.exists()
    campaign_ops.tick_test_archive_v1(campaign, code=code, now=start + timedelta(minutes=1))
    assert path.is_file() and len(observed) == 1


@pytest.mark.parametrize("fault", [None, "phase", "started", "code"])
def test_archive_offset_reissue_is_narrow_and_immutable(paper_tick, fault):
    campaign, code, start, digest, observed = paper_tick
    (instrument,) = campaign.research_inputs
    (selected,) = campaign.research_inputs[instrument]
    template, _, _, input_digest = campaign_ops._input_bundle(selected)
    archive = campaign.paper_runs / "001"
    (episode,) = campaign_ops.closed_paper_episode_ids_v1(archive)
    source = dict(surface="PAPER_EXCHANGE", archive=str(archive), episode=episode)
    old = campaign_ops._profile(template, source, start, False).model_dump(
        mode="json", exclude_none=True
    )
    old["campaign_meta"] = None
    if fault != "code":
        for group in ("times", "follow_up_times"):
            for name, value in old[group].items():
                old[group][name] = (
                    datetime.fromisoformat(value.replace("Z", "+00:00"))
                    .astimezone(timezone(timedelta(hours=-2)))
                    .isoformat(timespec="microseconds")
                )
    if fault == "phase":
        old["follow_up_times"]["meta"] = old["times"]["evaluation"]
    if fault == "started":
        (campaign.state / "offline-ddo-research" / digest).mkdir(parents=True)
    path = campaign.state / "jobs" / (digest + ".json")
    packet = dict(
        source=source,
        input=selected.model_dump(mode="json"),
        input_digest=input_digest,
        code_sha="a" * 40,
        profile=old,
        history=[],
        meta_digests=[],
    )
    campaign_ops.publish_v1(path, packet)
    original = path.read_bytes()
    tick = campaign_ops.tick_test_archive_v1
    recovery = campaign.state / "utc-recovery" / path.name
    result = tick(campaign, code=code, now=start + timedelta(minutes=2))["jobs"][0]
    assert path.read_bytes() == original
    if fault:
        assert result["status"] == "BLOCKED"
        assert (
            result["reason"]
            == {
                "phase": "RESEARCH_INVALID_LEGACY_PROFILE",
                "started": "RESEARCH_LEGACY_EXECUTION_EXISTS",
                "code": "RESEARCH_CAMPAIGN_ORIGINAL_JOB_CHANGED",
            }[fault]
        )
        assert not recovery.exists() and not observed
        return
    assert result["status"] == "MECHANISM_INCOMPLETE"
    frozen = recovery.read_bytes()
    repaired = read_v1(recovery)
    assert repaired["original_job_digest"] == campaign_ops.digest_v1(packet)
    assert repaired["code_sha"] == code.git_sha
    assert repaired["profile"]["times"]["baseline_search"] == "2026-11-14T20:00:00.000001Z"
    assert (
        tick(campaign, code=code, now=start + timedelta(minutes=3))["jobs"][0]["status"]
        == "FIRST_SEARCH_EXHAUSTED"
    )
    done = read_v1(campaign.state / "completed" / path.name)
    assert done["utc_recovery_digest"] == campaign_ops.digest_v1(repaired)
    assert recovery.read_bytes() == frozen and path.read_bytes() == original
    assert len(observed) == 2 and observed[0] == observed[1]


def _archive_pair(tmp_path, monkeypatch, *, ahead=False):
    campaign, measurement, fills, _ = _demo_campaign(tmp_path, monkeypatch)
    state = campaign.state
    code = CanonicalCodeProvenanceV1("b" * 40, "CLEAN")

    def tick(now):
        rows = campaign_ops.tick_test_archive_v1(campaign, code=code, now=now)["jobs"]
        (row,) = rows
        return row

    now = max(datetime.now(timezone.utc), campaign.slot.ends_at + timedelta(hours=1))
    first = now + timedelta(hours=int(ahead))
    assert tick(first)["status"] == "MECHANISM_PASS"
    done = next((state / "completed").glob("*.json"))
    parent = read_v1(done)
    assert len(parent["artifacts"]) == 3
    # Discover only the child. The parent is now reachable solely through history.
    (fills / (measurement["episode_id"] + ".json")).rename(tmp_path / "first.json")
    second = dict(
        measurement,
        episode_id="c" * 64,
        source_digest="e" * 64,
        confirmed_at_utc="2026-09-05T12:00:04Z",
    )
    (fills / (second["episode_id"] + ".json")).write_text(json.dumps(second))
    return tick, state, done, parent


def test_archive_checks_both_consumers_before_publication_and_on_readback(tmp_path, monkeypatch):
    tick, state, done, parent = _archive_pair(tmp_path, monkeypatch)
    original = state / "jobs" / done.name
    run = state / "offline-ddo-research" / done.stem
    at = datetime.fromisoformat(parent["available_at_utc"])
    mandatory = (original, done, run / "request.json", run / "result.json", run / "native-archive")
    for path in mandatory:
        saved = path.rename(tmp_path / "held")
        row = tick(at)
        assert row["status"] == "BLOCKED"
        assert not any(p != original for p in (state / "jobs").glob("*.json"))
        saved.rename(path)
        at += timedelta(minutes=2)
    assert tick(at)["status"] == "FIRST_SEARCH_EXHAUSTED"
    child = next(p for p in (state / "jobs").glob("*.json") if p != original)
    job = read_v1(child)
    assert job["history"] == [parent] and job["meta_digests"] == [done.stem]
    bound = read_v1(state / "offline-ddo-research" / child.stem / "request.json")
    assert bound["campaign_regions"] and bound["campaign_history"]
    with offline_test_intake_v1("TESTNET"):
        for path in mandatory:
            saved = path.rename(tmp_path / "held")
            with pytest.raises((OSError, ValueError)):
                campaign_ops.read_learning_research_chain_v1(state, child.stem)
            saved.rename(path)
        assert (
            campaign_ops.read_learning_research_chain_v1(state, child.stem)["status"]
            == "FIRST_SEARCH_EXHAUSTED"
        )
        workspace = campaign_ops.EvaluationReceiptArchiveV1(state)
        for changes in (dict(meta_digests=[]), dict(input_digest="f" * 64)):
            # An independently selected region or Meta input needs the same proof.
            one_consumer = dict(job, **changes)
            meta, coverage = campaign_ops.read_archive_inputs_v1(workspace, one_consumer)
            assert bool(meta) != bool(coverage)
            held = original.rename(tmp_path / "held")
            with pytest.raises(FileNotFoundError):
                campaign_ops.read_archive_inputs_v1(workspace, one_consumer)
            held.rename(original)
        # No matching input and no selected Meta row means no dependency.
        assert campaign_ops.read_archive_inputs_v1(
            workspace, dict(job, meta_digests=[], input_digest="f" * 64)
        ) == ((), ())


def test_archive_clock_rollback_excludes_future_measurements_from_both_paths(tmp_path, monkeypatch):
    tick, state, done, parent = _archive_pair(tmp_path, monkeypatch, ahead=True)
    physical = datetime.fromisoformat(parent["completed_at_utc"])
    logical = datetime.fromisoformat(parent["available_at_utc"])
    assert physical < logical
    workspace = campaign_ops.EvaluationReceiptArchiveV1(state)
    for offset in (-7, 0, 9):
        for delta in (-1, 0, 1):
            clock = (logical + timedelta(microseconds=delta)).astimezone(
                timezone(timedelta(hours=offset))
            )
            selected = campaign_ops._history(
                workspace,
                parent["instrument_id"],
                parent["strategy_id"],
                parent["strategy_version"],
                clock,
                surface="TESTNET",
            )
            assert selected == ([parent] if delta >= 0 else [])
    at = max(physical + timedelta(seconds=60), logical - timedelta(minutes=40))
    assert tick(at)["status"] == "MECHANISM_PASS"
    child = next(p for p in (state / "jobs").glob("*.json") if p.name != done.name)
    job = read_v1(child)
    assert not job["history"] and job["profile"]["campaign_meta"] is None
    bound = read_v1(state / "offline-ddo-research" / child.stem / "request.json")
    assert "campaign_history" not in bound and "campaign_regions" not in bound
    with offline_test_intake_v1("TESTNET"):
        with pytest.raises(ValueError, match="ARCHIVE_PREDECESSOR_CUTOFF"):
            campaign_ops.read_archive_inputs_v1(workspace, dict(job, history=[parent]))


def test_archive_reissues_only_proven_failed_meta_and_retains_originals(tmp_path, monkeypatch):
    tick, state, done, parent = _archive_pair(tmp_path, monkeypatch, ahead=True)
    logical = datetime.fromisoformat(parent["available_at_utc"])
    early = logical - timedelta(minutes=30)
    # Reproduce the former selection using a late cutoff. The actual consumer
    # must still reject it at the original, earlier campaign Meta instant.
    inputs = campaign_ops.read_archive_inputs_v1

    def premature(workspace, job):
        return inputs(
            workspace,
            dict(
                job,
                profile=dict(
                    job["profile"], campaign_meta=campaign_ops._utc(logical + timedelta(seconds=1))
                ),
            ),
        )

    with monkeypatch.context() as mp:
        mp.setattr(campaign_ops, "_history", lambda *a, **kw: [parent])
        mp.setattr(campaign_ops, "read_archive_inputs_v1", premature)
        assert "evidence_created_at lookahead" in tick(early)["reason"]
    child = next(p for p in (state / "jobs").glob("*.json") if p.name != done.name)
    run = state / "offline-ddo-research" / child.stem
    retained = state / "clock-originals" / child.stem
    recovery = state / "utc-recovery" / child.name
    before = child.read_bytes()
    files = {name: (run / name).read_bytes() for name in ("request.json", "baseline.json")}
    extra = run / "native-archive"
    extra.mkdir()
    assert "CLOCK_EXECUTION_EXISTS" in tick(logical)["reason"]
    assert not recovery.exists() and not retained.exists()
    extra.rmdir()
    with monkeypatch.context() as mp:

        def interrupted(*args):
            raise OSError("interrupted before rename")

        mp.setattr(campaign_ops, "_retain_clock_original", interrupted)
        assert "interrupted" in tick(logical + timedelta(minutes=2))["reason"]
    frozen = recovery.read_bytes()
    assert tick(logical + timedelta(minutes=4))["status"] == "MECHANISM_PASS"
    assert frozen == recovery.read_bytes() and child.read_bytes() == before
    assert {name: (retained / name).read_bytes() for name in files} == files
    repaired = read_v1(recovery)
    assert repaired["history"] == [] and repaired["meta_digests"] == []
    assert repaired["profile"]["times"]["baseline_search"] == campaign_ops._utc(
        early + timedelta(microseconds=1)
    )
    with offline_test_intake_v1("TESTNET"):
        campaign_ops.read_learning_research_chain_v1(state, child.stem)
        for path in (recovery, retained / "baseline.json", retained / "request.json", child):
            held = path.rename(tmp_path / "held")
            with pytest.raises((FileNotFoundError, ValueError)):
                campaign_ops.read_learning_research_chain_v1(state, child.stem)
            held.rename(path)


@pytest.mark.parametrize("key", ["dataset_sha256", "config_sha256"])
def test_profile_hash_must_match_before_freeze(paper_tick, key):
    campaign, code, start, digest, observed = paper_tick
    selected = next(iter(campaign.research_inputs.values()))[0]
    original = selected.template.read_bytes()
    descriptor = json.loads(original)
    descriptor["profile"][key] = "f" * 64
    selected.template.write_text(json.dumps(descriptor))
    tick = campaign_ops.tick_test_archive_v1
    assert tick(campaign, code=code, now=start)["jobs"][0]["reason"] == (
        "OFFLINE_RESEARCH_INPUT_DIGEST_MISMATCH"
    )
    job = campaign.state / "jobs" / (digest + ".json")
    assert not observed and not job.exists()
    selected.template.write_bytes(original)
    tick(campaign, code=code, now=start + timedelta(minutes=2))
    assert job.exists() and len(observed) == 1


@pytest.mark.parametrize("fault", ["", "started", "other_change"])
def test_reissue_only_unstarted_bad_input_preserving_history(paper_tick, fault):
    campaign, code, start, digest, observed = paper_tick
    selected = next(iter(campaign.research_inputs.values()))[0]
    original = selected.template.read_bytes()
    descriptor = json.loads(original)
    descriptor["profile"]["config_sha256"] = "f" * 64
    if fault == "other_change":
        descriptor["profile"]["seed"] += 1
    selected.template.write_text(json.dumps(descriptor))
    template, _, _, binding = campaign_ops._input_bundle(selected)
    selected.template.write_bytes(original)
    archive = campaign.paper_runs / "001"
    (episode,) = campaign_ops.closed_paper_episode_ids_v1(archive)
    source = dict(surface="PAPER_EXCHANGE", archive=str(archive), episode=episode)
    frozen = campaign_ops._profile(template, source, start, False).model_dump(
        mode="json", exclude_none=True
    )
    frozen["campaign_meta"] = None
    packet = dict(
        source=source,
        input=selected.model_dump(mode="json"),
        input_digest=binding,
        code_sha="a" * 40,
        profile=frozen,
        history=[],
        meta_digests=[],
    )
    job = campaign.state / "jobs" / (digest + ".json")
    campaign_ops.publish_v1(job, packet)
    before = job.read_bytes()
    recovery = campaign.state / "input-recovery" / job.name
    if fault == "started":
        (campaign.state / "offline-ddo-research" / digest).mkdir(parents=True)
    tick = campaign_ops.tick_test_archive_v1
    result = tick(campaign, code=code, now=start + timedelta(minutes=3))["jobs"][0]
    assert job.read_bytes() == before
    if fault:
        assert result["status"] == "BLOCKED" and not observed and not recovery.exists()
        return
    assert result["status"] == "MECHANISM_INCOMPLETE"
    saved = recovery.read_bytes()
    assert read_v1(recovery)["profile"]["times"] == frozen["times"]
    assert (
        tick(campaign, code=code, now=start + timedelta(minutes=6))["jobs"][0]["status"]
        == "FIRST_SEARCH_EXHAUSTED"
    )
    done = read_v1(campaign.state / "completed" / job.name)
    ws = campaign_ops.EvaluationReceiptArchiveV1(campaign.state)
    assert campaign_ops.archive_job_v1(ws, done) == read_v1(recovery)
    assert recovery.read_bytes() == saved and job.read_bytes() == before
    recovery.unlink()
    with pytest.raises((OSError, ValueError)):
        campaign_ops.archive_job_v1(ws, done)
