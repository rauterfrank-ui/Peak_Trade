from contextlib import closing
from pathlib import Path
import json
from functools import partial

from nacl.signing import SigningKey
import pytest

from src.ops.managed_account_recovery_v1 import attest_managed_stopped_account_v1
from src.ops.managed_filegate_v1 import ManagedFilegateV1
from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
    FUTURES_INVENTORY_REQUEST_COUNT,
    open_k1_account_observation_source_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import PortfolioBudgetHostV1
from src.ops.productive_reconciliation_runtime_binding_v1.first_r03_portfolio_v1 import (
    capture_first_r03_portfolio_v1,
)
from tests.ops.test_k1_account_observation_source_v1 import (
    InjectedOpener,
    _FakeKeychainBackend,
    wire,
)
from tests.ops.test_n1_first_host_v1 import ACCOUNT, MAC_BOUND, create_origin, mac_manifest, mac
from src.ops.okx_eea_private_account_state_runtime_v1 import k1_source_v1
from src.ops import managed_account_recovery_v1


@pytest.mark.parametrize("later_position", [False, True])
def test_independent_observation(tmp_path, monkeypatch, later_position):
    root = tmp_path.resolve()
    _, _, _, pin, scope, _ = create_origin(root, bound=MAC_BOUND)
    for name in ("projection", "authority", "host", "lanes", "locks"):
        (root / name).mkdir(mode=0o700)
    writer = ManagedFilegateV1(state_path=root / "projection/state.json", root=root / "authority")
    keys = {role: SigningKey.generate() for role in ("ISSUER", "ACCOUNT", "CAUSE", "HOST")}
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(writer.state_path))
    monkeypatch.setenv(mac.ROOT_ENV, str(writer.root))
    manifest = mac_manifest(root, writer.state_path)
    manifest_path = root / "mac.json"
    manifest_path.write_text(json.dumps(manifest))
    stop = writer.provision_v1(
        scope=scope,
        issuer_public_key=bytes(keys["ISSUER"].verify_key),
        owner_public_keys={
            role: bytes(keys[role].verify_key) for role in ("ACCOUNT", "CAUSE", "HOST")
        },
        recoverable_causes={"R03"},
        first_host=dict(
            state_root=str(root / "host"),
            lane_root=str(root / "lanes"),
            lock_root=str(root / "locks"),
            bounds_digest=mac.first_host_digest(manifest["bounds"]),
            budget_revision=pin,
        ),
    )

    def open_source(session, positions):
        opener = InjectedOpener(account=ACCOUNT, positions=positions)
        fetch = opener.fetch

        def financial(path, params):
            payload = fetch(path, params)
            if path.endswith("/config"):
                payload["data"][0]["settleCcy"] = "USDC"
            if path.endswith("/balance"):
                payload["data"][0]["details"] = [
                    {"ccy": "USDC", "cashBal": "119", "availEq": "98", "frozenBal": "20.125"}
                ]
            return payload

        opener.fetch = financial
        monkeypatch.setattr(wire, "build_opener", lambda *_: opener)
        return open_k1_account_observation_source_v1(
            expected_account_identity=ACCOUNT,
            session_id=session,
            max_request_count=FUTURES_INVENTORY_REQUEST_COUNT,
            account_inventory_guard=True,
            inventory_inst_type="FUTURES",
            k1_lookup_backend=_FakeKeychainBackend(),
        )

    revision = manifest["bounds"]["repository_sha"]
    monkeypatch.setattr(
        mac.startup_factory_v1,
        "assert_current_productive_29p_execution_identity_v1",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        k1_source_v1,
        "open_k1_account_observation_source_v1",
        partial(open_k1_account_observation_source_v1, k1_lookup_backend=_FakeKeychainBackend()),
    )
    with open_source("first", []) as source:
        args = dict(
            writer=writer,
            source=source,
            instrument_id=MAC_BOUND.instrument_id,
            repository_sha=revision,
        )
        saved = mac.mac_host_service_v2(
            action="capture-first-portfolio", manifest_path=manifest_path
        )
        first = capture_first_r03_portfolio_v1(**args)
        assert saved == {
            "ok": True,
            "portfolio_digest": first["post_state_digest"],
            "service_activated": False,
        }
        assert source.transport.read_count == 0
        assert first["alpha_enabled"] is False
        assert capture_first_r03_portfolio_v1(**args) == first
    directory = Path(scope.host) / "reconciliation"
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    positions = (
        [{"instId": MAC_BOUND.venue_native_id, "instType": "FUTURES", "posSide": "net", "pos": "1"}]
        if later_position
        else []
    )
    with (
        open_source("later", positions) as source,
        closing(
            PortfolioBudgetHostV1(
                root=Path(scope.host),
                private_rest_fetch=source,
                repository_sha=revision,
                session_id=source.session_id,
                expected_account_identity=ACCOUNT,
                reconciliation_transport=source.transport._transport,
                execution_incident_state_path=writer.state_path,
            )
        ) as host,
    ):
        args = dict(
            writer=writer,
            stop=stop,
            host=host,
            bindings={"LANE_1": MAC_BOUND},
            transport_scope=root,
            key=keys["ACCOUNT"],
        )
        if later_position:
            monkeypatch.setattr(
                managed_account_recovery_v1,
                "attest_filegate_owner_evidence_v1",
                lambda **kwargs: pytest.fail("ACCOUNT signed after position changed"),
            )
            with pytest.raises(ValueError, match="FIRST_R03_ACCOUNT_POSITION_CHANGED"):
                attest_managed_stopped_account_v1(**args)
        else:
            proof = attest_managed_stopped_account_v1(**args)
            writer.validate_owner_publication_v1(proof=proof, stop=stop, role="ACCOUNT")
        assert source.transport.read_count == FUTURES_INVENTORY_REQUEST_COUNT
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    assert writer.inspect_stop_v1() == stop
