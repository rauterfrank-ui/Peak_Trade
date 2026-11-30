"""Disposable registered deployment; the final supervisor seam has no execution ports."""

from dataclasses import replace
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from unittest.mock import patch

from nacl.signing import SigningKey
import pytest

from src.ops.filegate_recovery_authority_v1 import attest_filegate_owner_evidence_v1
from src.ops.managed_filegate_v1 import ROOT_ENV, ManagedFilegateV1
from src.ops.n1_first_host_v1 import first_host_digest
from src.ops.n1_standing_pre_external_runtime_supervisor_v1 import unattended_v1 as host
from tests.ops._n1_standing_supervisor_offline_inject_harness_v1 import (
    supervisor_config_from_roots,
)
from tests.ops.test_current_productive_persistent_natural_enter_convergence_v1 import (
    _continuous_auth,
)
from tests.ops.test_durable_portfolio_budget_recovery_v1 import ACCOUNT, BOUND
from tests.ops.test_n1_filegate_original_stores_v1 import create_origin


OWNER_GO_BASELINE_SHA = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "config/governance/current_productive_bounded_continuous_run_and_fresh_c1_get_owner_go_v1_decision.json"
    ).read_bytes()
)["baseline_origin_main_sha"]


def request(root, evidence):
    config = supervisor_config_from_roots(
        public_store=root / "public",
        private_store=root / "deployment",
        lane_state=root / "lanes",
        evidence_root=evidence,
        lock_root=root / "locks",
    )
    return dict(
        config=replace(config, expected_account_identity=ACCOUNT),
        bound=BOUND,
        authorization=_continuous_auth(native_id=BOUND.venue_native_id, max_cycles=1),
        origin_main_sha=OWNER_GO_BASELINE_SHA,
        repo_root=Path(__file__).resolve().parents[2],
    )


def worker(root, phase):
    bounds = host.UnattendedHostBoundsV1(**json.loads((root / "bounds").read_bytes()))
    original = ManagedFilegateV1.claim_first_host_v1

    def claim(self, **kwargs):
        if phase == "before":
            os.kill(os.getpid(), signal.SIGKILL)
        value = original(self, **kwargs)
        if phase == "after":
            os.kill(os.getpid(), signal.SIGKILL)
        return value

    def reached(**kwargs):
        with (root / "calls").open("a") as log:
            log.write("first\n")
        os._exit(0)

    with (
        patch.object(ManagedFilegateV1, "claim_first_host_v1", claim),
        patch.object(host, "run_n1_standing_pre_external_supervisor_v1", reached),
    ):
        host.run_unattended_n1_host_v1(
            bounds=bounds,
            state_root=root / "host",
            request_factory=lambda index, path: request(root, path),
        )
    return 3


@pytest.mark.parametrize("phase", ["parallel", "before", "after"])
def test_first_attempt(tmp_path, monkeypatch, phase):
    root = tmp_path.resolve()
    _, _, _, pin, scope, _ = create_origin(root)
    for name in ("projection", "authority", "host", "lanes", "locks"):
        (root / name).mkdir(mode=0o700)
    path = root / "projection/state.json"
    writer = ManagedFilegateV1(state_path=path, root=root / "authority")
    monkeypatch.setenv(ROOT_ENV, str(writer.root))
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(path))
    monkeypatch.delenv("PEAK_KILL_SWITCH", raising=False)
    bounds = host.UnattendedHostBoundsV1(
        "offline-first",
        OWNER_GO_BASELINE_SHA,
        host.unattended_request_digest_v1(request(root, root / "unused")),
        time.time() + 120,
        1,
        60,
        1,
    )
    (root / "bounds").write_text(json.dumps(bounds.__dict__))
    reg = dict(
        state_root=str(root / "host"),
        lane_root=str(root / "lanes"),
        lock_root=str(root / "locks"),
        budget_revision=pin,
        bounds_digest=first_host_digest(bounds.__dict__),
    )
    keys = {role: SigningKey.generate() for role in ("HOST", "ACCOUNT", "CAUSE", "ISSUER")}
    stop = writer.provision_v1(
        scope=scope,
        issuer_public_key=bytes(keys["ISSUER"].verify_key),
        owner_public_keys={r: bytes(keys[r].verify_key) for r in ("HOST", "CAUSE", "ACCOUNT")},
        recoverable_causes={"R03"},
        first_host=reg,
    )
    now = time.time()
    evidence = {
        r: attest_filegate_owner_evidence_v1(
            role=r,
            stop=stop,
            evidence_sha256="a" * 64,
            observed_at=now,
            expires_at=now + 60,
            key=keys[r],
        )
        for r in ("ACCOUNT", "CAUSE", "HOST")
    }

    def release():
        ticket = writer.issue_release_v1(evidence=evidence, issuer_key=keys["ISSUER"])
        writer.release_v1(release=ticket, evidence=evidence)

    with pytest.raises(ValueError, match="FIRST_HOST_EVIDENCE_MISMATCH"):
        release()

    def attest(state):
        return host.attest_managed_n1_wait_checkpoint_v1(
            writer=writer,
            stop=stop,
            state_root=state,
            bounds=bounds,
            expires_at=now + 60,
            key=keys["HOST"],
        )

    with pytest.raises(ValueError, match="MISMATCH"):
        attest(root / "foreign")
    with pytest.raises(ValueError, match="REGISTRATION_MISMATCH|MARKER_MISMATCH"):
        host.run_unattended_n1_host_v1(
            bounds=bounds,
            state_root=root / "foreign",
            request_factory=lambda *_: pytest.fail("foreign request"),
        )
    evidence["HOST"] = attest(root / "host")
    stale_lock = root / "locks/prior-writer"
    stale_lock.touch()
    with pytest.raises(ValueError, match="PRIOR_STATE"):
        release()
    stale_lock.unlink()
    release()

    def spawn(when):
        return subprocess.Popen(
            [
                str(Path(__file__).resolve().parents[2] / "scripts/pt"),
                "-m",
                __name__,
                str(root),
                when,
            ],
            stderr=subprocess.PIPE,
        )

    def finish(child):
        _, errors = child.communicate(timeout=45)
        return child.returncode, errors

    if phase != "parallel":
        child = spawn(phase)
        assert finish(child)[0] == -signal.SIGKILL
    children = [spawn("normal"), spawn("normal")]
    results = [finish(child) for child in children]
    count = 0 if phase == "after" else 1
    assert sum(code == 0 for code, _ in results) == count, results
    log = root / "calls"
    assert (log.read_text().splitlines() if log.exists() else []) == ["first"] * count
    writer.require_first_host_claim_v1("FIRST_ATTEMPT:" + stop["stop_id"])
    (root / "host/host_restart_state_v1.json").unlink(missing_ok=True)
    retry = spawn("normal")
    assert finish(retry)[0] != 0
    assert (log.read_text().splitlines() if log.exists() else []) == ["first"] * count
    stop = writer.kill_v1(cause="R03", reason="later integrity stop")
    with pytest.raises((ValueError, KeyError)):
        attest(root / "host")


if __name__ == "__main__":
    sys.exit(worker(Path(sys.argv[1]), sys.argv[2]))
