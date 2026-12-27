"""The default host command must remain offline preparation."""

import json

import pytest

from scripts.ops import run_btc_demo_bounded_host_v1 as cli
from tests.ops.test_btc_demo_bounded_host_v1 import (
    runtime_case as runtime_case,
    demo_entry as demo_entry,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def test_default_cli_never_opens_signer_or_runtime(runtime_case, monkeypatch, capsys, tmp_path):
    runtime, _, venue = runtime_case
    config = tmp_path / "prepared.json"
    config.write_text(json.dumps(runtime.config))

    def forbidden(*args, **kwargs):
        raise AssertionError("Preparation cannot open credentials or run")

    monkeypatch.setattr(cli, "macos_demo_signer_v1", forbidden)
    monkeypatch.setattr(cli, "BtcDemoRuntimeV1", forbidden)
    assert cli.main(["--config", str(config)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["session_started"] is False and result["credentials_accessed"] is False
    assert result["orders_sent"] == 0 and not runtime.root.exists() and not venue.calls


def test_run_without_explicit_start_never_opens_credentials(runtime_case, monkeypatch, tmp_path):
    runtime, _, venue = runtime_case
    config = tmp_path / "prepared.json"
    config.write_text(json.dumps(runtime.config))

    def forbidden(*args, **kwargs):
        raise AssertionError("No implicit start")

    monkeypatch.setattr(cli, "macos_demo_signer_v1", forbidden)
    with pytest.raises(SystemExit) as caught:
        cli.main(["--config", str(config), "--run"])
    assert caught.value.code == 2 and not runtime.root.exists() and not venue.calls


@pytest.mark.parametrize("removed", [False, True], ids=["killed", "missing"])
def test_blocked_demo_gate_stops_before_signer(runtime_case, monkeypatch, tmp_path, removed):
    from src.ops.btc_demo_kill_switch_v1 import slot3_demo_gate_path_v1, write_demo_gate_v1

    runtime, _, venue = runtime_case
    config_path = tmp_path / "host.json"
    config_path.write_text(json.dumps(runtime.config))
    path = slot3_demo_gate_path_v1(runtime.root)
    assert path == slot3_demo_gate_path_v1(runtime.root.with_name("next-session"))
    if removed:
        path.unlink()
    else:
        write_demo_gate_v1(runtime.config, stop_reason="operator test")

    def unexpected_signer(*args):
        pytest.fail("A blocked Demo start opened the signer")

    monkeypatch.setattr(cli, "macos_demo_signer_v1", unexpected_signer)
    with pytest.raises(ValueError, match="BTC_DEMO_KILL_SWITCH_BLOCKED"):
        cli.main(
            ["--config", str(config_path), "--run", "--operator-start", str(tmp_path / "unused")]
        )
    assert not runtime.root.exists() and not venue.calls


def test_foreign_gate_path_rejected(runtime_case, monkeypatch, tmp_path):
    from src.ops.btc_demo_kill_switch_v1 import write_demo_gate_v1

    runtime, _, _ = runtime_case
    foreign = tmp_path / "other" / "state.json"
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(foreign))
    with pytest.raises(ValueError, match="BTC_DEMO_KILL_SWITCH_PATH_CONFLICT"):
        write_demo_gate_v1(runtime.config, stop_reason="operator test")
    with pytest.raises(ValueError, match="BTC_DEMO_KILL_SWITCH_PATH_CONFLICT"):
        cli.prepare_btc_demo_host_v1(runtime.config)
    assert not foreign.exists()


@pytest.mark.parametrize("event_clock,funding", [(True, False), (True, True), (False, True)])
def test_new_demo_ws_stops_before_start_record_signer_or_runtime(
    runtime_case, monkeypatch, tmp_path, event_clock, funding
):
    runtime, _, venue = runtime_case
    config = dict(runtime.config)
    if event_clock:
        config["schema"] = cli.SLOT3_EVENT_CONFIG
    path = tmp_path / "host.json"
    path.write_text(json.dumps(config))

    def forbidden(*args, **kwargs):
        pytest.fail("paused start crossed the offline boundary")

    monkeypatch.setattr(cli, "macos_demo_signer_v1", forbidden)
    monkeypatch.setattr(cli, "BtcDemoRuntimeV1", forbidden)
    args = ["--config", str(path), "--run", "--operator-start", str(tmp_path / "unused")]
    if funding:
        args.append("--funding-websocket")
    with pytest.raises(ValueError, match="^SLOT3_DEMO_WEBSOCKET_PAUSED$"):
        cli.main(args)
    assert not runtime.root.exists() and not venue.calls


def test_paused_preparation_preserves_sources_and_recovery(runtime_case):
    runtime, start, venue = runtime_case
    original = cli.prepare_btc_demo_host_v1(runtime.config)
    assert original["occupied_market_source"] == "DEMO_REST"
    assert cli.DEMO_WS_PAUSED not in original["source_blockers"]
    config = dict(runtime.config, schema=cli.SLOT3_EVENT_CONFIG)
    preview = cli.prepare_btc_demo_host_v1(config)
    assert preview["occupied_market_source"] == "DEMO_PUBLIC_WS_MARK_AND_BOOKS5"
    assert cli.DEMO_WS_PAUSED in preview["source_blockers"]
    assert preview["status"] != "PREPARED_NO_START"
    assert not runtime.root.exists() and not venue.calls
    runtime.start_or_recover_v1(operator_start=start)
    recovery = cli.prepare_btc_demo_host_v1(runtime.config, funding_websocket=True)
    assert cli.DEMO_WS_PAUSED not in recovery["source_blockers"]
    assert not recovery["session_started"] and not recovery["credentials_accessed"]


def test_empty_store_does_not_unpause_websocket(runtime_case):
    runtime, _, venue = runtime_case
    config = dict(runtime.config, schema=cli.SLOT3_EVENT_CONFIG)
    store = cli._session_store(config)
    store.parent.mkdir(parents=True)
    store.touch()
    with pytest.raises(ValueError, match="^SLOT3_DEMO_WEBSOCKET_PAUSED$"):
        cli.prepare_btc_demo_host_v1(config, require_integrated_source=True)
    assert not venue.calls
