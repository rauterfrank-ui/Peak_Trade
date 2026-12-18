"""I02: exercise actual offline validators, durable packets and cost requests."""

from types import SimpleNamespace
import pytest
from src.experiments import (
    canonical_portfolio_learning_v1 as portfolio_learning,
    canonical_regime_aware_evaluation_v1 as regime_aware_evaluation,
    canonical_reality_gap_store_v1 as reality_gap,
    canonical_automated_offline_research_loop_v1 as research_loop,
    canonical_meta_learning_v1 as meta,
    canonical_advanced_search_v1 as search,
    canonical_comparison_ssot_v1 as comparison,
    canonical_champion_challenger_v1 as champion,
    canonical_robustness_suite_v1 as robustness,
    canonical_research_prepared_execution_v1 as packets,
)
from src.experiments.campaign_reality_gap_return_v1 import route_cost_hypotheses_v1
from tests.experiments import (
    test_canonical_portfolio_learning_v1 as portfolio_learning_fixture,
    test_canonical_regime_aware_evaluation_v1 as regime_aware_evaluation_fixture,
    test_canonical_reality_gap_store_v1 as reality_gap_fixture,
    test_canonical_automated_offline_research_loop_v1 as research_loop_fixture,
    test_canonical_meta_learning_v1 as m,
    test_canonical_advanced_search_v1 as s,
    test_canonical_comparison_ssot_v1 as c,
    test_canonical_champion_challenger_v1 as h,
    test_canonical_robustness_suite_v1 as r,
)

RIGHTS = (
    "write_live_config",
    "increase_risk",
    "increase_leverage",
    "fund",
    "submit_order",
    "arm",
    "enable",
    "create_confirm_token",
    "use_confirm_token",
    "authorize_canary",
    "promote_to_live",
)


@pytest.fixture(scope="module")
def records():
    return {
        "portfolio_learning": (
            portfolio_learning.build_canonical_portfolio_learning_v1(
                portfolio_learning_fixture._request()
            ),
            portfolio_learning.validate_canonical_portfolio_learning_v1,
        ),
        "regime_aware_evaluation": (
            regime_aware_evaluation.build_canonical_regime_aware_evaluation_v1(
                regime_aware_evaluation_fixture._request()
            ),
            regime_aware_evaluation.validate_canonical_regime_aware_evaluation_v1,
        ),
        "reality_gap": (
            reality_gap.build_canonical_reality_gap_record_v1(reality_gap_fixture._request()),
            reality_gap.validate_canonical_reality_gap_record_v1,
        ),
        "research_loop": (
            research_loop.run_canonical_automated_offline_research_loop_v1(
                research_loop_fixture._request()
            ),
            research_loop.validate_canonical_automated_offline_research_loop_v1,
        ),
        "meta_learning": (
            meta.build_canonical_meta_learning_v1(
                m._request(tuple(m._identity(seed=i) for i in (11, 12, 13)))
            ),
            meta.validate_canonical_meta_learning_v1,
        ),
        "search": (
            search.build_canonical_advanced_search_v1(s._request()),
            search.validate_canonical_advanced_search_v1,
        ),
        "comparison_ssot": (c._compare(), comparison.validate_canonical_comparison_result_v1),
        "champion_challenger": (
            h._evaluate(),
            champion.validate_canonical_champion_challenger_result_v1,
        ),
        "robustness_suite": (
            robustness.build_canonical_robustness_evidence_v1(r._request()),
            robustness.validate_canonical_robustness_evidence_v1,
        ),
    }


def reseal(body):
    body.pop("integrity")
    if "loop_identity" in body:
        body["loop_identity"] = research_loop.derive_loop_identity_v1(body)
    if "reality_gap_record_id" in body:
        body.pop("reality_gap_record_id")
        body["reality_gap_record_id"] = reality_gap.derive_reality_gap_record_id_v1(body)
    if "champion_challenger_domain" in body:
        body["evaluation_identity"] = champion.derive_champion_challenger_identity_v1(
            evaluation_inputs_digest=body["evaluation_inputs_digest"],
            champion_experiment_id=body["champion_experiment_id"],
            challenger_experiment_ids=body["challenger_experiment_ids"],
            pair_results=body["pair_results"],
            challenger_results=body["challenger_results"],
            ranked_experiment_ids=body["ranked_experiment_ids"],
            research_recommendation=body["research_recommendation"],
        )
    elif "evaluation_identity" in body:
        derive = (
            portfolio_learning.derive_portfolio_learning_identity_v1
            if "portfolio_learning_can_fund" in body
            else regime_aware_evaluation.derive_regime_aware_evaluation_identity_v1
        )
        body.pop("evaluation_identity")
        body["evaluation_identity"] = derive(body)
    if "meta_learning_identity" in body:
        body["meta_learning_identity"] = meta.derive_meta_learning_identity_v1(body)
    if "search_identity" in body:
        body["search_identity"] = search.derive_search_identity_v1(body)
    body["integrity"] = {"content_sha256": meta.compute_content_sha256(body)}
    return body


@pytest.mark.parametrize("right", RIGHTS)
@pytest.mark.parametrize(
    "prefix",
    (
        "research_loop",
        "reality_gap",
        "regime_aware_evaluation",
        "portfolio_learning",
        "meta_learning",
        "search",
        "comparison_ssot",
        "champion_challenger",
        "robustness_suite",
    ),
)
def test_resealed_right_is_denied(records, prefix, right):
    original, validate = records[prefix]
    key = f"{prefix}_can_{right}"
    assert original[key] is False
    validate(reseal(meta.canonical_record_payload_v1(original)))
    for value in (True, 0, "false", None):
        row = meta.canonical_record_payload_v1(original)
        if value is None:
            del row[key]
        else:
            row[key] = value
        with pytest.raises(ValueError, match=key):
            validate(reseal(row))


@pytest.mark.parametrize("right", RIGHTS)
def test_no_cost_request_even_without_grid(records, right, tmp_path):
    record = meta.canonical_record_payload_v1(records["meta_learning"][0])
    assert any(p["target_kind"] == "cost_model" for p in record["research_proposals"])
    key = "meta_learning_can_" + right
    record[key] = True
    feedback = {"meta_input_binding": {"meta_learning_record": reseal(record)}}
    workspace = SimpleNamespace(safe_path_v1=lambda p: tmp_path / p)
    with pytest.raises(ValueError, match=key):
        route_cost_hypotheses_v1(
            workspace,
            dict(learning_digest="a" * 64, instrument_id="TEST"),
            {"meta_feedback": feedback},
            {},
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("right", RIGHTS)
def test_nested_packet_on_write_retry_and_readback(tmp_path, right):
    key = "meta_learning_can_" + right
    body = {"follow_up": [{key: True}]}
    path = tmp_path / "prepared.json"
    with pytest.raises(ValueError, match=key):
        packets.publish_v1(path, body)
    assert not path.exists()
    raw = packets._bytes(dict(body=body, sha256=packets.digest_v1(body)))
    path.write_bytes(raw)
    with pytest.raises(ValueError, match=key):
        packets.publish_v1(path, body)
    with pytest.raises(ValueError, match=key):
        packets.read_v1(path)
    assert path.read_bytes() == raw


def test_research_packet_cannot_initialize_switch(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(path))
    with pytest.raises(ValueError, match="switch"):
        packets.publish_v1(path, {"state": "ACTIVE"})
    assert not path.exists()


@pytest.mark.parametrize("right", RIGHTS)
def test_foreign_role_before_search_or_packet(records, right, tmp_path):
    key = "research_loop_can_" + right
    signal = s._signal(**{key: True})
    with pytest.raises(search.AdvancedSearchValidationError, match=key):
        search.build_canonical_advanced_search_v1(
            s._request(meta_learning_signals=(signal,), meta_learning_identity="a" * 64)
        )
    with pytest.raises(ValueError, match=key):
        packets.publish_v1(tmp_path / "prepared.json", {"research_proposals": [signal]})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("right", RIGHTS)
def test_legacy_apply_and_forced_reload_cannot_convey_claim(right, tmp_path):
    from src.core.peak_config import load_config_with_live_overrides
    from src.core.environment import get_environment_from_config
    from src.governance.promotion_loop.engine import apply_proposals_to_live_overrides
    from src.governance.promotion_loop.policy import AutoApplyPolicy
    from tests.governance.promotion_loop.test_apply_proposals_to_live_overrides_fail_closed_v1 import (
        _accepted_leverage_proposal,
    )
    from dataclasses import replace

    # Start with a positive proposal status. The disabled writer must still do nothing.
    base = tmp_path / "base.toml"
    base.write_text(
        '[environment]\nmode="live"\nenable_live_trading=false\nlive_mode_armed=false\nrequire_confirm_token=true\n[portfolio]\nleverage=1.0\n'
    )
    target = tmp_path / "auto.toml"
    key = "meta_learning_can_" + right
    proposal = _accepted_leverage_proposal()
    decision = proposal.decisions[0]
    patch = replace(decision.candidate.patch, target=key, old_value=False, new_value=True)
    decision = replace(decision, candidate=replace(decision.candidate, patch=patch))
    proposal = replace(proposal, decisions=[decision])
    for exists in (False, True):
        if exists:
            target.write_text(
                f'[auto_applied]\n"{key}"=true\n"portfolio.leverage"=99\n"environment.enable_live_trading"=true\n"environment.live_mode_armed"=true\n"environment.confirm_token"="test"\n'
            )
        before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
        for _ in range(2):
            assert (
                apply_proposals_to_live_overrides(
                    [proposal],
                    policy=AutoApplyPolicy(mode="bounded_auto"),
                    live_override_path=target,
                )
                is None
            )
            cfg = load_config_with_live_overrides(
                base, auto_overrides_path=target, force_apply_overrides=True
            )
            assert cfg.get(key) is None and cfg.get("portfolio.leverage") == 1.0
            environment = get_environment_from_config(cfg)
            assert environment.is_live and not environment.allows_real_orders
            assert not environment.enable_live_trading and not environment.live_mode_armed
            assert environment.confirm_token is None and not environment.validate_confirm_token()
            assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize(
    "initial", [None, b"invalid", b'{"state":"KILLED"}', b'{"state":"RECOVERING"}']
)
def test_switch_reader_after_blocked_packet(initial, tmp_path, monkeypatch):
    from src.ops.gates.risk_gate import kill_switch_should_block_trading

    path = tmp_path / "state.json"
    if initial is not None:
        path.write_bytes(initial)
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(path))
    assert kill_switch_should_block_trading()
    for _ in range(2):
        with pytest.raises(ValueError, match="switch"):
            packets.publish_v1(path, {"state": "ACTIVE"})
        assert (path.read_bytes() if path.exists() else None) == initial
        assert kill_switch_should_block_trading()


def test_config_alias_and_linked_parent_cannot_take_research_output(tmp_path, monkeypatch):
    from src.meta.learning_loop import learning_output_v1 as outputs

    monkeypatch.setattr(outputs, "_CHECKOUT", tmp_path)
    root = tmp_path / "reports" / "learning_snippets"
    root.mkdir(parents=True)
    alias = tmp_path / "other"
    alias.symlink_to(root, target_is_directory=True)
    path = root / "input.json"
    monkeypatch.setenv("PEAK_TRADE_CONFIG_PATH", str(alias / path.name))
    for publish in (
        lambda: packets.publish_v1(path, {}),
        lambda: outputs.publish_learning_output(path, "{}", manifest=False, suffix=".json"),
    ):
        with pytest.raises(ValueError, match="config"):
            publish()
    assert not path.exists()
    with pytest.raises(ValueError, match="config"):
        packets.publish_v1(tmp_path / "config" / "live_overrides" / "auto.toml", {})
    assert not (tmp_path / "config").exists()


@pytest.mark.parametrize("right", RIGHTS)
def test_missing_meta_right_cannot_enter_prepared_packet(records, right, tmp_path):
    record = meta.canonical_record_payload_v1(records["meta_learning"][0])
    key = "meta_learning_can_" + right
    del record[key]
    with pytest.raises(packets.ResearchRecoveryError, match=key):
        packets.publish_v1(
            tmp_path / "prepared.json",
            {"meta_input_binding": {"meta_learning_record": reseal(record)}},
        )
    assert not list(tmp_path.iterdir())


def test_journal_replay_cannot_replace_reserved_switch(tmp_path, monkeypatch):
    from src.experiments import double_play_offline_cycle_v1 as cycle

    monkeypatch.setattr(cycle, "ROOT", tmp_path)
    root = cycle.new_replay()
    journal = root / "journal"
    before = journal.read_bytes()
    monkeypatch.setenv("PEAKTRADE_KILL_SWITCH_STATE_PATH", str(journal))
    with pytest.raises(ValueError, match="kill-switch"):
        cycle.replay(root, (), {}, trusted="", now_ns=1, slot_start_ns=1)
    assert journal.read_bytes() == before


@pytest.mark.parametrize(
    "module",
    [
        "authority_lease_and_revocation",
        "adapter_submission_contract",
        "independent_pre_trade_safety_kernel",
        "killswitch_writer_fencing_and_independent_read_paths",
        "autonomous_non_live_orchestration_plan",
        "canary_micro_live_readiness",
    ],
)
@pytest.mark.parametrize("setting", ["PEAK_KILL_SWITCH_STATE_PATH", "PEAK_TRADE_CONFIG_PATH"])
def test_evidence_directory_cannot_publish_reserved_child(tmp_path, monkeypatch, module, setting):
    from importlib import import_module

    writer = import_module(f"src.meta.learning_loop.{module}_v1")
    monkeypatch.setattr(writer, "is_under_tmp", lambda path: False)
    out = tmp_path / "bundle"
    monkeypatch.setenv(setting, str(out / "state.json"))
    writer._validate_output_target(tmp_path / "bundle-other")
    with pytest.raises(ValueError, match="Reserved"):
        writer._validate_output_target(out)
    assert not list(tmp_path.iterdir())


def test_canary_bundle_cannot_publish_switch(tmp_path, monkeypatch):
    from src.meta.learning_loop import canary_micro_live_readiness_v1 as canary

    monkeypatch.setattr(canary, "is_under_tmp", lambda path: False)
    out = tmp_path / "bundle"
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(out / canary.READINESS_ARTIFACT_REL))
    request = canary.default_canary_micro_live_readiness_request()
    for _ in range(2):
        with pytest.raises(ValueError, match="Reserved kill-switch"):
            canary.produce_canary_micro_live_readiness_evidence_v1(request=request, output_dir=out)
    assert not list(tmp_path.iterdir())
