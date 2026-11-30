"""Disposable registered deployment; the final supervisor seam has no execution ports."""

from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace
import signal
import subprocess
import sys
import time
from unittest.mock import patch

from nacl.signing import SigningKey
import pytest

from src.ops.filegate_recovery_authority_v1 import attest_filegate_owner_evidence_v1
from src.ops.managed_filegate_v1 import ROOT_ENV, ManagedFilegateV1
from src.ops import n1_mac_host_service_v2 as mac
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


MAC_BOUND = replace(
    BOUND,
    instrument_id="okx_eea:linear_dated_future:ZKP:USD:USD:zkp-usd_um_xperp-310404",
    venue_native_id="ZKP-USD_UM_XPERP-310404",
)


def mac_manifest(root, filegate):
    roots = dict(
        public_store_root=root / "public",
        private_store_root=root / "deployment",
        lane_state_root=root / "lanes",
        lock_root=root / "locks",
        occupied_mark_proof_root=root / "proof",
        cap24_productivity_root=root / "cap24",
    )
    for directory in roots.values():
        directory.mkdir(mode=0o700, exist_ok=True)
    roots["f1_m9_ledger_root"] = (
        mac.ledger_paths.resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(
            repo_root=mac.REPO
        ).apply_ledger_path.parent
    )
    return mac.build_mac_host_manifest_v2(
        host_id="offline-first",
        state_root=root / "host",
        expires_at_unix=time.time() + 120,
        checkpoint=None,
        registered_flat_start=True,
        filegate_path=filegate,
        filegate_revision="a" * 64,
        filegate_authority_root=root / "authority",
        runtime_config=dict(
            repository_sha=OWNER_GO_BASELINE_SHA,
            bound=MAC_BOUND.to_dict(),
            expected_account_identity=ACCOUNT,
            roots={k: str(v) for k, v in roots.items()},
            authorization=dict(
                max_cycles_per_run=1,
                max_run_duration_seconds=60,
                wait_interval_seconds=1,
                max_wait_for_next_c1_seconds=10,
                stall_seconds=15,
            ),
        ),
    )


def exercise_mac(root, doc, monkeypatch, phase, *, persisted_cap24=False):
    from functools import partial
    from src.ops.n1_standing_pre_external_runtime_supervisor_v1 import startup_binding_v1
    from tests.ops.test_k1_account_observation_source_v1 import (
        InjectedOpener,
        wire,
        _FakeKeychainBackend,
    )

    factory = mac.startup_factory_v1
    monkeypatch.setattr(
        factory, "assert_current_productive_29p_execution_identity_v1", lambda **_: None
    )
    if not persisted_cap24:
        selection = SimpleNamespace(
            instrument_id=MAC_BOUND.instrument_id,
            venue_native_id=MAC_BOUND.venue_native_id,
            selection_id=MAC_BOUND.selection_id,
            integrity_digest=MAC_BOUND.selection_integrity_digest,
        )
        inspection = SimpleNamespace(
            selection=selection,
            ranking=SimpleNamespace(
                ranking_snapshot_id=MAC_BOUND.ranking_snapshot_id,
                integrity_digest=MAC_BOUND.ranking_integrity_digest,
            ),
            universe=SimpleNamespace(snapshot_id=MAC_BOUND.universe_snapshot_id),
        )
        monkeypatch.setattr(mac, "inspect_selection_v1", lambda **_: inspection)
        monkeypatch.setattr(startup_binding_v1, "inspect_selection_v1", lambda **_: inspection)
    monkeypatch.setattr(
        mac,
        "run_governed_f1_m9_productive_runtime_threshold_consumer_wiring_continuation_v1",
        lambda _: SimpleNamespace(status="CONTINUATION_COMPLETE", to_dict=lambda: {}),
    )
    positions = (
        [{"instId": MAC_BOUND.venue_native_id, "instType": "FUTURES", "posSide": "net", "pos": "1"}]
        if phase == "mac-position"
        else []
    )
    opener = InjectedOpener(
        account=ACCOUNT, positions=positions, algo_pending=phase == "mac-pending"
    )
    monkeypatch.setattr(wire, "build_opener", lambda *_: opener)
    monkeypatch.setattr(
        factory,
        "open_governed_live_c1_get_only_fresh_pretrade_transport_v1",
        partial(
            factory.open_governed_live_c1_get_only_fresh_pretrade_transport_v1,
            k1_lookup_backend=_FakeKeychainBackend(),
        ),
    )
    reached = []

    def after_reconciliation(**kwargs):
        assert not kwargs["observed_portfolio"].positions
        assert (
            kwargs["expected_selection_integrity_digest"]
            == doc["runtime_request_config"]["bound"]["selection_integrity_digest"]
        )
        reached.append(True)
        raise ValueError("OFFLINE_ACCOUNT_RECONCILED")

    monkeypatch.setattr(
        startup_binding_v1,
        "acquire_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1",
        after_reconciliation,
    )
    manifest_path = root / "attempt-manifest.json"
    manifest_path.write_text(json.dumps(doc))

    def run():
        return mac.mac_host_service_v2(action="run", manifest_path=manifest_path)

    if phase == "mac-planned":
        # Keep the real Mac controller, account check and claim. Supply a bounded
        # PRE_EXTERNAL return at the market-cycle seam with one rejected hold
        # and the distinct reservation of the selected order plan.
        supervisor = host.run_n1_standing_pre_external_supervisor_v1
        reservation = "b" * 64

        def planned(**kwargs):
            with pytest.raises(ValueError, match="OFFLINE_ACCOUNT_RECONCILED"):
                supervisor(**kwargs)
            records = [
                SimpleNamespace(portfolio_reservation_id="a" * 64, final_order_envelope=None),
                SimpleNamespace(
                    portfolio_reservation_id=reservation, final_order_envelope=object()
                ),
            ]
            return SimpleNamespace(
                ok=True,
                close_readback=None,
                policy_result=SimpleNamespace(
                    orchestrator_result=SimpleNamespace(cycle_records=records)
                ),
                trace=SimpleNamespace(
                    governed_cycle_count=1, terminal_disposition="PRE_EXTERNAL_EFFECT", extra={}
                ),
            )

        monkeypatch.setattr(host, "run_n1_standing_pre_external_supervisor_v1", planned)
        first = run()
        assert first["ok"] and first["host_state"]["first_entry_reservation"] == reservation
        assert first["occupied_checkpoint"] is None
        assert run() == first and reached == [True]
        assert not (root / "host/first_occupied_checkpoint_v2.json").exists()
        return

    with pytest.raises(
        ValueError,
        match={
            "mac-flat": "OFFLINE_ACCOUNT_RECONCILED",
            "mac-position": "N1_FIRST_HOST_FLAT_ACCOUNT_UNPROVEN",
            "mac-pending": "PENDING_ALGO",
        }[phase],
    ):
        run()
    assert reached == ([True] if phase == "mac-flat" else [])
    count = len(opener.requests)
    assert count > 0
    second = run()
    assert second["host_state"]["attempts"] == 1 and second["occupied_checkpoint"] is None
    assert len(opener.requests) == count
    assert not (root / "host/first_occupied_checkpoint_v2.json").exists()


@pytest.mark.parametrize(
    "phase",
    ["parallel", "before", "after", "mac-flat", "mac-position", "mac-pending", "mac-planned"],
)
def test_first_attempt(tmp_path, monkeypatch, phase):
    root = tmp_path.resolve()
    _, _, _, pin, scope, _ = create_origin(
        root, bound=MAC_BOUND if phase.startswith("mac-") else BOUND
    )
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
    if phase.startswith("mac-"):
        doc = mac_manifest(root, path)
        bounds = host.UnattendedHostBoundsV1(**doc["bounds"])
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
    if phase.startswith("mac-"):
        doc["filegate"]["revision"] = host._filegate_revision(path)
        exercise_mac(root, doc, monkeypatch, phase)
        writer.require_first_host_claim_v1("FIRST_ATTEMPT:" + stop["stop_id"])
        return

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
