import json

import pytest

from scripts.ops import run_btc_demo_bounded_host_v1 as testnet
from scripts.ops import run_i17_shadow_learning_companion_v1 as shadow
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def snapshot(root):
    return {p.relative_to(root): (p.read_bytes() if p.is_file() else None) for p in root.rglob("*")}


@pytest.mark.parametrize(
    "reserved", ["checkout", "host", "lane_state_root", "private_store_root", "lock_root"]
)
@pytest.mark.parametrize("relation", ["equal", "parent", "child"])
@pytest.mark.parametrize("mode", ["testnet", "paper", "paper-resume", "shadow"])
def test_start_refuses_before_writing(
    mode, reserved, relation, n1_path_reservation, tmp_path, monkeypatch, capsys
):
    live = n1_path_reservation
    root = live / reserved
    root.mkdir(parents=True)
    (root / "checkpoint").write_bytes(b"retained N1 checkpoint")
    target = {"equal": root, "parent": root.parent, "child": root / "new"}[relation]
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"testnet_root": str(target)}))
    monkeypatch.setenv(shadow.REAL_NETWORK_ENV, "1")
    before = snapshot(tmp_path)
    for _ in range(2):
        if mode == "testnet":
            with pytest.raises(ValueError, match="N1_LIVE_WRITE_PATH_OVERLAP"):
                testnet.main(["--run", "--config", str(config), "--operator-start", str(config)])
        else:
            with pytest.raises(SystemExit) as err:
                if mode == "shadow":
                    shadow.main(
                        [
                            "observe",
                            "--evidence-root",
                            str(target),
                            "--expected-repository-sha",
                            "a" * 40,
                            "--fingerprint-ledger",
                            str(tmp_path / "fingerprints"),
                            "--authorization-artifact",
                            str(config),
                            "--preregistration",
                            str(config),
                            "--operator-go",
                            str(config),
                        ]
                    )
                else:
                    paper.main(
                        ["resume" if mode == "paper-resume" else "run", "--run-root", str(target)]
                    )
            assert err.value.code == 2 and "N1_LIVE_WRITE_PATH_OVERLAP" in capsys.readouterr().err
        assert snapshot(tmp_path) == before


def test_parked_paths_and_missing_reservation(n1_path_reservation, tmp_path):
    root = n1_path_reservation
    assert not root.exists()
    with pytest.raises(ValueError, match="OVERLAP"):
        require_nonlive_write_paths_v1(root / "private_store_root/future")
    require_nonlive_write_paths_v1(tmp_path / "separate")
    descriptor = root.parent / ".config/peak_trade/de.peaktrade.n1-host.v2.plist"
    descriptor.unlink()
    with pytest.raises(ValueError, match="RESERVATION_MISSING"):
        require_nonlive_write_paths_v1(tmp_path / "separate")


def test_restart_rejects_redirect_in_test_tree(n1_path_reservation, tmp_path):
    private = n1_path_reservation / "private_store_root"
    private.mkdir(parents=True)
    target = tmp_path / "separate"
    target.mkdir()
    (target / "owner").symlink_to(private, target_is_directory=True)
    with pytest.raises(ValueError, match="WRITE_ALIAS"):
        require_nonlive_write_paths_v1(target)


def test_paper_checks_sibling_inputs_before_start(n1_path_reservation, tmp_path, capsys):
    manifest = n1_path_reservation.parent / "manifest.json"
    record = json.loads(manifest.read_bytes())
    record["state_root"] = str(tmp_path / "session-inputs")
    manifest.write_text(json.dumps(record))
    before = snapshot(tmp_path)
    with pytest.raises(SystemExit):
        paper.main(["run", "--run-root", str(tmp_path / "session")])
    assert "N1_LIVE_WRITE_PATH_OVERLAP" in capsys.readouterr().err
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    "target", ["artifact", "artifact.tmp", "fingerprints", "dashboard", "timing"]
)
def test_shadow_side_output_refuses_before_reading_authorization(
    target, n1_path_reservation, tmp_path, monkeypatch, capsys
):
    manifest = n1_path_reservation.parent / "manifest.json"
    doc = json.loads(manifest.read_bytes())
    doc["state_root"] = str(tmp_path / target)
    manifest.write_text(json.dumps(doc))
    monkeypatch.setenv(shadow.REAL_NETWORK_ENV, "1")
    monkeypatch.setenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", "1")
    monkeypatch.setenv("PEAK_TRADE_STATE_ROOT", str(tmp_path / "dashboard"))
    monkeypatch.setenv("PEAK_TRADE_NONLIVE_TIMING_DIR", str(tmp_path / "timing"))
    before = snapshot(tmp_path)
    with pytest.raises(SystemExit):
        shadow.main(
            [
                "observe",
                "--evidence-root",
                str(tmp_path / "evidence"),
                "--expected-repository-sha",
                "a" * 40,
                "--fingerprint-ledger",
                str(tmp_path / "fingerprints"),
                "--authorization-artifact",
                str(tmp_path / "artifact"),
                "--preregistration",
                str(tmp_path / "prereg"),
                "--operator-go",
                str(tmp_path / "go"),
            ]
        )
    assert "N1_LIVE_WRITE_PATH_OVERLAP" in capsys.readouterr().err
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("mode", ["paper", "testnet", "shadow"])
def test_new_process_recovers_persistent_reservation(mode, n1_path_reservation, tmp_path):
    """Reopen the same on-disk binding in a fresh interpreter, with N1 stopped."""
    import os
    from pathlib import Path
    import subprocess
    import sys

    home = n1_path_reservation.parent
    repo = Path(__file__).resolve().parents[2]
    target = n1_path_reservation / "lane_state_root/prior-test-session"
    target.mkdir(parents=True)
    (target / "checkpoint").write_text("retained")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"testnet_root": str(target)}))
    if mode == "paper":
        module, argv = "run_zkp_lane1_paper_v1", ["resume", "--run-root", str(target)]
    elif mode == "testnet":
        module, argv = (
            "run_btc_demo_bounded_host_v1",
            ["--config", str(cfg), "--run", "--operator-start", str(cfg)],
        )
    else:
        module, argv = (
            "run_i17_shadow_learning_companion_v1",
            [
                "observe",
                "--evidence-root",
                str(target),
                "--expected-repository-sha",
                "a" * 40,
                "--preregistration",
                str(cfg),
                "--operator-go",
                str(cfg),
                "--authorization-artifact",
                str(cfg),
                "--fingerprint-ledger",
                str(tmp_path / "fp"),
            ],
        )
    # Substitute only the test OS account lookup. Both descriptors, the manifest
    # and every protected path are resolved anew by the original starter.
    program = """
import importlib, sys
from pathlib import Path
from src.ops import nonlive_write_paths_v1 as paths
paths._account_home = lambda: Path(sys.argv[1])
def offline(event, args):
    if event.startswith('socket.'):
        raise AssertionError(event)
sys.addaudithook(offline)
importlib.import_module('scripts.ops.' + sys.argv[2]).main(sys.argv[3:])
"""
    env = dict(os.environ, **{shadow.REAL_NETWORK_ENV: "1"})
    if env.get("GITHUB_ACTIONS") == "true":
        env.update(PT_RUNTIME_MODE="provisioned", PT_PROVISIONED_PYTHON=sys.executable)
    before = snapshot(tmp_path)
    result = subprocess.run(
        [str(repo / "scripts/pt"), "-B", "-c", program, str(home), module, *argv],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0 and "N1_LIVE_WRITE_PATH_OVERLAP" in result.stderr
    assert snapshot(tmp_path) == before


def test_installed_and_parked_manifests_both_reserve_storage(n1_path_reservation, tmp_path):
    import plistlib

    home = n1_path_reservation.parent
    name = "de.peaktrade.n1-host.v2.plist"
    installed = home / "Library/LaunchAgents" / name
    installed.parent.mkdir(parents=True)
    agent = plistlib.loads((home / ".config/peak_trade" / name).read_bytes())
    record = json.loads((home / "manifest.json").read_bytes())
    record["state_root"] = str(tmp_path / "second-host")
    second = home / "second.json"
    second.write_text(json.dumps(record))
    agent["ProgramArguments"][-1] = str(second)
    installed.write_bytes(plistlib.dumps(agent))
    for host in (n1_path_reservation / "host", tmp_path / "second-host"):
        with pytest.raises(ValueError, match="OVERLAP"):
            require_nonlive_write_paths_v1(host / "future")
    second.unlink()
    with pytest.raises(FileNotFoundError):
        require_nonlive_write_paths_v1(tmp_path / "separate")


def test_parked_reservation_combines_with_service_and_survives_its_removal(n1_path_reservation):
    home = n1_path_reservation.parent
    checkout = home / ".local/share/peak_trade/n1-live-checkout"
    deployment = home / ".local/state/peak_trade/deployments/original"
    for root in (checkout, deployment):
        root.mkdir(parents=True)
    config = home / ".config/peak_trade"
    parked = config / "n1-live-path-reservation-v1.json"
    record = {
        "schema": "n1.nonlive_path_reservation.v1",
        "checkout": str(checkout),
        "deployment_root": str(deployment),
    }
    parked.write_text(json.dumps(record))
    for target in (deployment / "future", checkout, parked, n1_path_reservation / "host"):
        with pytest.raises(ValueError, match="OVERLAP"):
            require_nonlive_write_paths_v1(target)
    (config / "de.peaktrade.n1-host.v2.plist").unlink()
    require_nonlive_write_paths_v1(home / "test-output")
    with pytest.raises(ValueError, match="OVERLAP"):
        require_nonlive_write_paths_v1(deployment.parent)
    parked.write_text(json.dumps({**record, "deployment_root": str(home / "test-output")}))
    with pytest.raises(ValueError, match="RESERVATION_INVALID"):
        require_nonlive_write_paths_v1(home / "test-output")
