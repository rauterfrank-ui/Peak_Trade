from functools import partial
import json
from pathlib import Path
import shutil
import time
from types import SimpleNamespace

import pytest

from scripts.ops import n1_first_r03_cap24_transition as handoff
from tests.ops.test_first_r03_portfolio_v1 import registered_portfolio
from tests.ops.test_n1_first_host_v1 import MAC_BOUND, host, mac
from src.ops.n1_standing_pre_external_runtime_supervisor_v1 import startup_binding_v1
from tests.ops.test_k1_account_observation_source_v1 import _FakeKeychainBackend
from src.ops.filegate_recovery_authority_v1 import attest_filegate_owner_evidence_v1
from tests.ops.test_full_core_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1 import (
    _build_fresh_chain,
    _materialize_productivity_root,
)
from tests.ops.test_governed_futures_universe_producer_v1 import _dated


def test_parked_cap24_transition(tmp_path, monkeypatch):
    writer, keys, stop, manifest_path, _ = registered_portfolio(tmp_path, monkeypatch)
    old_manifest = manifest_path.read_bytes()
    old_reg = writer.first_host_registration_v1()
    budget = Path(stop["scope"]["host"]) / "owner/reservations.sqlite3"
    old_budget = budget.read_bytes()
    portfolio = budget.parent.parent / "reconciliation"
    old_portfolio = {p.name: p.read_bytes() for p in portfolio.iterdir()}
    old_projection = writer.state_path.read_bytes()
    doc = json.loads(old_manifest)
    revision = doc["bounds"]["repository_sha"]
    row = _dated(
        MAC_BOUND.venue_native_id,
        base="ZKP",
        quote="USD",
        settle="USD",
        ct_val_ccy="ZKP",
        exp="1933027200000",
    )
    chain = _build_fresh_chain(
        tmp_path / "producer", repository_sha=revision, instrument_rows=[row]
    )
    publication = _materialize_productivity_root(tmp_path, chain)
    cap24 = Path(doc["runtime_request_config"]["roots"]["cap24_productivity_root"])
    shutil.copytree(publication, cap24, dirs_exist_ok=True)
    for role in ("HOST", "ACCOUNT"):
        path = tmp_path / (role + ".seed")
        path.write_bytes(bytes(keys[role]))
        path.chmod(0o600)

    def run(**kwargs):
        return handoff.transition(manifest_path, stop_id=stop["stop_id"], **kwargs)

    with pytest.raises(ValueError, match="STOP_MISMATCH"):
        handoff.transition(manifest_path, stop_id="foreign")
    old_host_proof = host.attest_managed_n1_wait_checkpoint_v1(
        writer=writer,
        stop=stop,
        state_root=Path(old_reg["state_root"]),
        bounds=mac.load_mac_host_manifest_v2(manifest_path).bounds,
        expires_at=time.time() + 60,
        key=keys["HOST"],
    )
    digest = run()["transition_digest"]
    assert writer.first_host_registration_v1() == old_reg
    with pytest.raises(ValueError, match="HOST_SIGNER_MISMATCH"):
        run(expected=digest, host_seed_path=tmp_path / "ACCOUNT.seed")
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        run(expected="a" * 64, host_seed_path=tmp_path / "HOST.seed")
    assert writer.first_host_registration_v1() == old_reg

    marker = Path(old_reg["state_root"]) / handoff.HOST_MARKER
    publish = writer._publish_json

    def interrupt(path, value, **kwargs):
        if path == marker:
            raise OSError("interrupted after SQLite commit")
        return publish(path, value, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(type(writer), "_publish_json", staticmethod(interrupt))
        with pytest.raises(OSError, match="interrupted"):
            run(expected=digest, host_seed_path=tmp_path / "HOST.seed")
    assert json.loads(marker.read_bytes()) == old_reg
    assert writer.first_host_registration_v1() != old_reg
    result = run(expected=digest, host_seed_path=tmp_path / "HOST.seed")
    assert run(expected=digest, host_seed_path=tmp_path / "HOST.seed") == result
    signed_path = Path(result["manifest"])
    inspect = partial(handoff.inspect_predecessor, signed_path, stop_id=stop["stop_id"])
    with monkeypatch.context() as other_checkout:
        other_checkout.setattr(mac, "REPO", tmp_path / "successor-checkout")
        origin = inspect(source_revision=revision)
        assert origin["transition_digest"] == digest and origin["source_revision"] == revision
        with pytest.raises(ValueError, match="ORIGIN_MANIFEST_MISMATCH"):
            inspect(source_revision="f" * 40)
        with pytest.raises(ValueError, match="PREDECESSOR_MISMATCH"):
            handoff.inspect_predecessor(
                manifest_path, stop_id=stop["stop_id"], source_revision=revision
            )
        with pytest.raises(ValueError, match="STOP_MISMATCH"):
            handoff.inspect_predecessor(signed_path, stop_id="foreign", source_revision=revision)
    successor = mac.load_mac_host_manifest_v2(Path(result["manifest"]))
    _, checked_stop, checked_bound = mac._first_r03_context(successor, time.time)
    assert checked_stop == stop and checked_bound.selection_id == chain["selection"].selection_id
    checks = mac.mac_host_service_v2(action="validate", manifest_path=Path(result["manifest"]))
    assert "cap24" not in checks["blockers"] and "filegate" in checks["blockers"]
    assert checks["runtime_ports_opened"] is False
    assert writer.first_host_registration_v1() == json.loads(marker.read_bytes())
    assert manifest_path.read_bytes() == old_manifest and budget.read_bytes() == old_budget
    assert old_projection == writer.state_path.read_bytes()
    assert old_portfolio == {p.name: p.read_bytes() for p in portfolio.iterdir()}
    assert writer.inspect_stop_v1() == stop
    with pytest.raises(ValueError, match="DEPLOYMENT_MISMATCH"):
        run()

    # Exercise the unmodified admission and first claim only in this temporary authority.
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
        for r in ("ACCOUNT", "CAUSE")
    }

    def release(host_proof):
        proofs = {**evidence, "HOST": host_proof}
        ticket = writer.issue_release_v1(evidence=proofs, issuer_key=keys["ISSUER"])
        writer.release_v1(release=ticket, evidence=proofs)

    with pytest.raises(ValueError, match="FIRST_HOST_EVIDENCE_MISMATCH"):
        release(old_host_proof)
    release(
        host.attest_managed_n1_wait_checkpoint_v1(
            writer=writer,
            stop=stop,
            state_root=successor.state_root,
            bounds=successor.bounds,
            expires_at=now + 60,
            key=keys["HOST"],
        )
    )
    start = json.loads(Path(result["manifest"]).read_bytes())
    start["filegate"]["revision"] = host._filegate_revision(writer.state_path)
    attempt = tmp_path / "attempt.json"
    attempt.write_text(json.dumps(start))
    factory = mac.startup_factory_v1
    monkeypatch.setattr(
        factory,
        "open_governed_live_c1_get_only_fresh_pretrade_transport_v1",
        partial(
            factory.open_governed_live_c1_get_only_fresh_pretrade_transport_v1,
            k1_lookup_backend=_FakeKeychainBackend(),
        ),
    )
    monkeypatch.setattr(
        mac,
        "run_governed_f1_m9_productive_runtime_threshold_consumer_wiring_continuation_v1",
        lambda _: SimpleNamespace(status="CONTINUATION_COMPLETE", to_dict=lambda: {}),
    )
    acquire = startup_binding_v1.acquire_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1

    def verify_handoff(**kwargs):
        admitted = acquire(**kwargs)
        assert not kwargs["observed_portfolio"].positions
        assert admitted.bound_instrument == checked_bound
        raise RuntimeError("OFFLINE_CAP24_HANDOFF_VERIFIED")

    monkeypatch.setattr(
        startup_binding_v1,
        "acquire_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1",
        verify_handoff,
    )
    with pytest.raises(RuntimeError, match="OFFLINE_CAP24_HANDOFF_VERIFIED"):
        mac.mac_host_service_v2(action="run", manifest_path=attempt)
    writer.require_first_host_claim_v1("FIRST_ATTEMPT:" + stop["stop_id"])


@pytest.mark.parametrize(
    "case", ["foreign-contract", "foreign-revision", "not-yet-valid", "expired"]
)
def test_candidate_must_be_current_for_registered_contract(tmp_path, monkeypatch, case):
    _, _, _, path, _ = registered_portfolio(tmp_path, monkeypatch)
    manifest = mac.load_mac_host_manifest_v2(path)
    revision = manifest.bounds.repository_sha
    rows = [
        _dated(
            MAC_BOUND.venue_native_id,
            base="ZKP",
            quote="USD",
            settle="USD",
            ct_val_ccy="ZKP",
            exp="1933027200000",
        )
    ]
    chain = _build_fresh_chain(
        tmp_path / "producer",
        repository_sha="f" * 40 if case == "foreign-revision" else revision,
        instrument_rows=None if case == "foreign-contract" else rows,
    )
    cap24 = Path(manifest.runtime_config["roots"]["cap24_productivity_root"])
    shutil.copytree(_materialize_productivity_root(tmp_path, chain), cap24, dirs_exist_ok=True)
    when = {"not-yet-valid": -86400, "expired": 86400}.get(case, 0) + time.time()
    reason = {
        "foreign-contract": "SUCCESSOR_INVALID",
        "foreign-revision": "REPOSITORY_SHA_MISMATCH",
        "not-yet-valid": "OUTSIDE_WINDOW",
        "expired": "SELECTION_STALE",
    }[case]
    with pytest.raises((ValueError, RuntimeError), match=reason):
        handoff._candidate(manifest, MAC_BOUND, when)
