"""Tests for wallclock MD-observe capability (fake transport/clock only)."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from math import ceil
from pathlib import Path
from typing import Any, Mapping

import pytest

from src.learning.deterministic_decision_outcome_v0.current_decision_consumer_v1 import (
    is_double_play_decision_event_v0,
    require_current_double_play_bundle_v1,
)
from src.learning.deterministic_decision_outcome_v0.double_play_input_evidence_v1 import (
    CAPTURE_TIMING_BEFORE_PRODUCER_CALL,
)
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
    AppendOnlyDdoLedgerV0,
    LEDGER_FILENAME_DEFAULT,
)
from src.ops.integrated_paper_shadow_observation_session_v1.readiness_producer_v1 import (
    produce_paper_shadow_observation_readiness_v1,
)
from src.ops.integrated_paper_shadow_observation_session_v1.session_lifecycle_v1 import (
    plan_observation_session_lifecycle_v1,
    refuse_wallclock_session_execution_v1,
)
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_writer_v2 import (
    build_authorization_artifact_dict_v2,
    new_authorization_id_v2,
    write_authorization_artifact_v2,
)
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.constants_v1 import (
    TARGET_RUNTIME_CAPABILITY,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.constants_v1 import (
    AUTHORIZATION_SCHEMA_REJECTED_LEGACY,
    AUTHORIZED_NETWORK_SCOPE,
    AUTHORIZED_VENUE,
    MANDATORY_SAFETY_BOUNDARIES,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.wallclock_v2_gatekeeper_v1 import (
    consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.authorization_consumption_runtime_v1 import (
    consume_authorization_for_wallclock_start_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_confirm_token_producer_v1 import (
    mint_productive_confirm_token_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_HOST,
    CANONICAL_INSTRUMENT_ID,
    CAPABILITY_ID,
    NETWORK_SCOPE,
    SESSION_EXECUTION_SCOPE,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportError,
    EeaPublicMdTransportV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.import_surface_guard_v1 import (
    attest_wallclock_import_surface_v1,
    scan_source_for_forbidden_surfaces_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
    validate_request_boundary_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_runtime_v1 import (
    WallclockRuntimeConfigV1,
    WallclockSessionRuntimeV1,
    preflight_wallclock_session_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_state_machine_v1 import (
    WallclockSessionState,
    assert_transition_allowed,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ETH_I17,
    RANKED_SWAP_SCOPES,
    SOPH_I17,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.authorization_artifact_v1 import (
    build_authorization_artifact_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
    load_operator_go_contract_dict_v1,
    parse_operator_go_contract_v1,
    validate_operator_go_contract_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    load_preregistration_contract_dict_v1,
    parse_preregistration_contract_v1,
    validate_preregistration_contract_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.discovery_v1 import (
    discover_session_preregistration_and_operator_go_contract_present_v1,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIX = (
    REPO_ROOT
    / "tests/fixtures/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1"
)
LEGACY_FIX = (
    REPO_ROOT / "tests/fixtures/ops/paper_shadow_observation_operator_go_session_preregistration_v1"
)
NOW = 1_700_000_000.0
SHA = "fbfc3fdbae2b966d0ae44044b1d3c3b64da68afd"


def _material() -> str:
    return mint_productive_confirm_token_v1()


RUNBOOK_SHA = "a7529ef8ba8c5950f6372822b71ac2a5304ae037013288d48d53306d4105ff5a"


def _write_v2_auth(
    tmp_path: Path,
    *,
    prereg,
    token: str,
    auth_id: str | None = None,
    duration_seconds: int = 3600,
) -> Path:
    payload = build_authorization_artifact_dict_v2(
        authorization_id=auth_id or new_authorization_id_v2(),
        preregistration_id=prereg.session_id,
        preregistration_digest=prereg.scope_digest(),
        repository_sha=SHA,
        runbook_sha256=RUNBOOK_SHA,
        session_duration_seconds=duration_seconds,
        config_digests={"fixture.toml": "a" * 64},
        safety_boundaries=dict(MANDATORY_SAFETY_BOUNDARIES),
        confirm_token=token,
        capability=TARGET_RUNTIME_CAPABILITY,
        created_at=NOW,
        expires_at=NOW + 3600,
        venue=AUTHORIZED_VENUE,
        network_scope=AUTHORIZED_NETWORK_SCOPE,
    )
    path = tmp_path / f"{payload['authorization_id']}.json"
    written = write_authorization_artifact_v2(output_path=path, artifact_dict=payload)
    assert written.ok, written.blockers
    return path


def _load_wallclock_prereg():
    return parse_preregistration_contract_v1(
        load_preregistration_contract_dict_v1(
            FIX / "preregistration_wallclock_valid_non_authoritative.json"
        )
    )


def _load_wallclock_go():
    return parse_operator_go_contract_v1(
        load_operator_go_contract_dict_v1(
            FIX / "operator_go_wallclock_valid_non_authoritative.json"
        )
    )


def _instrument_metadata(instrument):
    basic = {"instId": instrument.native_id, "instType": "FUTURES", "state": "live"}
    if instrument.instrument_type == "SWAP":
        return {
            **basic,
            "instType": "SWAP",
            "instFamily": f"{instrument.base}-USDT",
            "uly": f"{instrument.base}-USDT",
            "ctType": "linear",
            "ctValCcy": instrument.base,
            "settleCcy": "USDT",
        }
    if instrument == SOPH_I17:
        return {
            **basic,
            "instFamily": "SOPH-USD_UM_XPERP",
            "uly": "SOPH-USD",
            "ruleType": "xperp",
            "ctType": "linear",
            "ctValCcy": "SOPH",
            "settleCcy": "USD",
        }
    return basic


def _fake_ticker_fetcher(
    price: str = "3500.5", *, clock: FakeClock | None = None, instrument=ETH_I17
):
    """Fixture public MD fetcher: instruments + mark-price + ticker (no ticker markPx)."""

    def fetcher(url: str, method: str, headers: Mapping[str, str], timeout: float):
        assert method == "GET"
        assert CANONICAL_HOST in url
        if instrument.instrument_type == "SWAP":
            from urllib.parse import urlparse, parse_qs

            parsed = urlparse(url)
            native = instrument.native_id
            ts = int(clock.time() * 1000)
            rows = {
                "instruments": _instrument_metadata(instrument),
                "mark-price": {"markPx": price},
                "index-tickers": {"instId": f"{instrument.base}-USDT", "idxPx": price},
                "ticker": {"last": price, "vol24h": "12345"},
                "open-interest": {"oi": "6789"},
                "books": {"bids": [["3400", "10"]], "asks": [["3600", "10"]]},
                "funding-rate": {"fundingRate": "0.000013", "fundingTime": str(ts + 3600000)},
            }
            row = {
                "instId": native,
                "instType": "SWAP",
                "ts": str(ts),
                **rows[parsed.path.rsplit("/", 1)[-1]],
            }
            assert parse_qs(parsed.query)["instId"] == [row["instId"]]
            return 200, json.dumps({"code": "0", "data": [row]}).encode(), {}
        assert f"instId={instrument.native_id}" in url
        ts_ms = int((clock.time() if clock is not None else NOW) * 1000)
        if "/api/v5/public/instruments" in url:
            payload = {
                "code": "0",
                "msg": "",
                "data": [_instrument_metadata(instrument)],
            }
        elif "/api/v5/public/mark-price" in url:
            payload = {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "instId": instrument.native_id,
                        "markPx": price,
                        "ts": str(ts_ms),
                    }
                ],
            }
        elif "/api/v5/market/ticker" in url:
            payload = {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "instId": instrument.native_id,
                        "last": price,
                        "bidPx": price,
                        "askPx": price,
                    }
                ],
            }
        else:
            raise AssertionError(f"UNEXPECTED_URL:{url}")
        return 200, json.dumps(payload).encode("utf-8"), {}

    return fetcher


class FakeClock:
    def __init__(self, wall: float = NOW, mono: float = 1000.0) -> None:
        self.wall = wall
        self.mono = mono

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def sleep(self, seconds: float) -> None:
        self.wall += float(seconds)
        self.mono += float(seconds)


def test_preflight_offline_and_discovery_regression() -> None:
    pre = preflight_wallclock_session_v1(repo_root=REPO_ROOT)
    assert pre["ok"] is True
    assert pre["network_used"] is False
    discovery = discover_session_preregistration_and_operator_go_contract_present_v1(
        repo_root=REPO_ROOT
    )
    assert discovery.SESSION_PREREGISTRATION_AND_OPERATOR_GO_CONTRACT_PRESENT is True
    readiness = produce_paper_shadow_observation_readiness_v1(repo_root=REPO_ROOT)
    assert readiness.PAPER_SHADOW_OBSERVATION_AUTHORIZED is False


def test_ipso_still_refuses_wallclock() -> None:
    plan = plan_observation_session_lifecycle_v1()
    assert plan.wallclock_execution_allowed is False
    with pytest.raises(Exception):
        refuse_wallclock_session_execution_v1()


def test_scoped_go_accepted_and_unscoped_network_rejected() -> None:
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    assert validate_preregistration_contract_v1(prereg, now_unix=NOW).ok
    assert validate_operator_go_contract_v1(go, prereg=prereg, now_unix=NOW).ok

    bad = parse_operator_go_contract_v1(
        {**go.to_dict(), "network_authorized": True, "network_scope": "", "arming_state": "armed"}
    )
    blockers = ",".join(validate_operator_go_contract_v1(bad, prereg=prereg, now_unix=NOW).blockers)
    assert "NETWORK_AUTHORIZED_WITHOUT_EXACT_SCOPE" in blockers

    orders = parse_operator_go_contract_v1(
        {**go.to_dict(), "orders_authorized": True, "arming_state": "armed"}
    )
    assert "ORDERS_OR_BROKER_WRITES_AUTHORIZED_FORBIDDEN" in ",".join(
        validate_operator_go_contract_v1(orders, prereg=prereg, now_unix=NOW).blockers
    )

    btc = parse_operator_go_contract_v1(
        {
            **go.to_dict(),
            "instrument_allowlist": ["BTC-USD_UM_XPERP-1"],
            "arming_state": "armed",
        }
    )
    assert any(
        "BTC" in b
        for b in validate_operator_go_contract_v1(btc, prereg=prereg, now_unix=NOW).blockers
    )


def test_legacy_offline_fixture_still_valid_without_wallclock_scopes() -> None:
    prereg = parse_preregistration_contract_v1(
        load_preregistration_contract_dict_v1(
            LEGACY_FIX / "preregistration_valid_non_authoritative.json"
        )
    )
    go = parse_operator_go_contract_v1(
        load_operator_go_contract_dict_v1(LEGACY_FIX / "operator_go_valid_non_authoritative.json")
    )
    legacy_now = 1_700_000_000.0
    assert validate_preregistration_contract_v1(prereg, now_unix=legacy_now).ok
    assert validate_operator_go_contract_v1(go, prereg=prereg, now_unix=legacy_now).ok
    assert go.network_authorized is False
    assert go.session_execution_authorized is False


@pytest.mark.parametrize("scope", RANKED_SWAP_SCOPES)
def test_ranked_swap_accepts_only_its_own_public_routes_and_native_units(scope):
    from urllib.parse import urlencode
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_url_allowed_v1,
    )
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        swap_queries_v1,
    )

    queries = swap_queries_v1(scope.native_id, f"{scope.base}-USDT")
    for path, params in queries.values():
        url = f"https://{CANONICAL_HOST}{path}?"
        assert not assert_url_allowed_v1(
            url + urlencode(params), venue_instrument_id=scope.native_id
        )
        for foreign in (
            {"instId": scope.base + "-USD"},
            {"instId": "BTC-USDT-SWAP"},
            {"token": "private"},
        ):
            assert assert_url_allowed_v1(
                url + urlencode({**params, **foreign}), venue_instrument_id=scope.native_id
            )


def test_network_boundary_allow_and_denies() -> None:
    ok = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={},
    )
    assert ok.ok

    www = validate_request_boundary_v1(
        url=f"https://www.okx.com/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={},
    )
    assert not www.ok
    assert any("HOST_FORBIDDEN" in b for b in www.blockers)

    http = validate_request_boundary_v1(
        url=f"http://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={},
    )
    assert any("SCHEME_FORBIDDEN" in b for b in http.blockers)

    post = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="POST",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={},
    )
    assert any("METHOD_FORBIDDEN" in b for b in post.blockers)

    trade = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/trade/order",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={},
    )
    assert not trade.ok

    auth_h = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": "PeakTradeTest/1.0",
            "Authorization": "Bearer x",
        },
        environ={},
    )
    assert any("AUTH_HEADER" in b for b in auth_h.blockers)

    ok_access = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": "PeakTradeTest/1.0",
            "OK-ACCESS-KEY": "abc",
        },
        environ={},
    )
    assert any("AUTH_HEADER" in b for b in ok_access.blockers)

    sim = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": "PeakTradeTest/1.0",
            "x-simulated-trading": "1",
        },
        environ={},
    )
    assert any("X_SIMULATED" in b for b in sim.blockers)

    proxy = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={"HTTPS_PROXY": "http://evil.example:8080"},
    )
    assert any("PROXY_EGRESS" in b for b in proxy.blockers)

    cred_env = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        environ={"OKX_API_KEY": "not-a-real-key-but-present"},
    )
    assert any("CREDENTIAL_ENV" in b for b in cred_env.blockers)

    body = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/public/time",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "PeakTradeTest/1.0"},
        body=b'{"ordType":"market","clOrdId":"x"}',
        environ={},
    )
    assert any("ORDER_PAYLOAD" in b or "REQUEST_BODY" in b for b in body.blockers)


def test_import_surface_guard_detects_forbidden_and_package_clean() -> None:
    att = attest_wallclock_import_surface_v1(repo_root=REPO_ROOT)
    assert att.ok, att.blockers
    bad = scan_source_for_forbidden_surfaces_v1(
        "from src.orders.foo import place_order\nplace_order()\n",
        module_name="synthetic",
    )
    assert any("FORBIDDEN_IMPORT" in b or "FORBIDDEN_CALL" in b for b in bad)


def test_state_machine_rejects_invalid_transition() -> None:
    assert_transition_allowed(
        from_state=WallclockSessionState.CREATED,
        to_state=WallclockSessionState.CONSUMED,
    )
    with pytest.raises(Exception):
        assert_transition_allowed(
            from_state=WallclockSessionState.CREATED,
            to_state=WallclockSessionState.AUTH_VERIFIED,
        )
    with pytest.raises(Exception):
        assert_transition_allowed(
            from_state=WallclockSessionState.CREATED,
            to_state=WallclockSessionState.RUNNING,
        )


def test_consume_before_transport_and_replay_guard(tmp_path: Path) -> None:
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    material = _material()
    # V1 productive consume is quarantined (synthetic legacy shape; no token material).
    evidence_root = tmp_path / "ev1"
    evidence_root.mkdir()
    writer = WallclockEvidenceWriterV1(evidence_root=evidence_root)
    writer.ensure_append_files()
    v1_path = tmp_path / "auth_v1.json"
    v1_payload = {
        "schema_version": "v1",
        "capability_id": "PAPER_SHADOW_OBSERVATION_OPERATOR_GO_AND_SESSION_PREREGISTRATION_CAPABILITY_V1",
        "authorization_id": "auth_wallclock_fixture_v1",
        "session_id": prereg.session_id,
        "go_id": go.go_id,
        "arming_state": "authorized",
        "consumed": False,
        "revoked": False,
        "confirm_token_fingerprint": "0" * 64,
    }
    v1_path.write_text(json.dumps(v1_payload, indent=2) + "\n", encoding="utf-8")
    rejected = consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1(
        prereg=prereg,
        go=go,
        confirm_token=material,
        evidence_writer=writer,
        artifact_path=v1_path,
        now_unix=NOW,
        expected_repository_sha=SHA,
        expected_venue=AUTHORIZED_VENUE,
        expected_network_scope=AUTHORIZED_NETWORK_SCOPE,
        fingerprint_ledger_path=tmp_path / "fp_v1.ledger",
    )
    assert rejected.ok is False
    assert AUTHORIZATION_SCHEMA_REJECTED_LEGACY in rejected.blockers
    # Compatibility wrapper rejects any non-None V1 artifact object without side effects.
    from types import SimpleNamespace

    wrapper = consume_authorization_for_wallclock_start_v1(
        prereg=prereg,
        go=go,
        artifact=SimpleNamespace(arming_state="authorized"),  # type: ignore[arg-type]
        confirm_token=material,
        evidence_writer=writer,
        artifact_path=v1_path,
        now_unix=NOW,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fp_v1b.ledger",
    )
    assert wrapper.ok is False
    assert AUTHORIZATION_SCHEMA_REJECTED_LEGACY in wrapper.blockers
    assert not (evidence_root / "authorization_consumption_record.json").exists()

    artifact_path = _write_v2_auth(tmp_path, prereg=prereg, token=material)
    ledger = tmp_path / "fingerprints.ledger"
    transport = EeaPublicMdTransportV1(
        fetcher=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no fetch"))
    )
    assert transport.opened is False
    result = consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1(
        prereg=prereg,
        go=go,
        confirm_token=material,
        evidence_writer=writer,
        artifact_path=artifact_path,
        now_unix=NOW,
        expected_repository_sha=SHA,
        expected_venue=AUTHORIZED_VENUE,
        expected_network_scope=AUTHORIZED_NETWORK_SCOPE,
        fingerprint_ledger_path=ledger,
    )
    assert result.ok, result.blockers
    assert result.transport_open_allowed is True
    assert transport.opened is False
    assert (evidence_root / "authorization_consumption_record.json").is_file()
    consumed_raw = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert consumed_raw["state"] == "CONSUMED"

    writer2 = WallclockEvidenceWriterV1(evidence_root=tmp_path / "ev2")
    (tmp_path / "ev2").mkdir()
    writer2.ensure_append_files()
    artifact_path2 = _write_v2_auth(tmp_path / "second", prereg=prereg, token=material)
    replay = consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1(
        prereg=prereg,
        go=go,
        confirm_token=material,
        evidence_writer=writer2,
        artifact_path=artifact_path2,
        now_unix=NOW,
        expected_repository_sha=SHA,
        expected_venue=AUTHORIZED_VENUE,
        expected_network_scope=AUTHORIZED_NETWORK_SCOPE,
        fingerprint_ledger_path=ledger,
    )
    assert replay.ok is False
    assert any("CONFIRM_TOKEN_REPLAY" in b for b in replay.blockers)


@pytest.mark.parametrize(
    ("configured_root", "blocker"),
    [
        (None, "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_REQUIRED"),
        ("   ", "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_REQUIRED"),
        (".", "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_NOT_ABSOLUTE"),
        ("./dashboard-state", "O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_NOT_ABSOLUTE"),
    ],
)
def test_o7_invalid_root_refuses_start_before_consumption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured_root: str | None, blocker: str
) -> None:
    monkeypatch.setenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", "1")
    if configured_root is None:
        monkeypatch.delenv("PEAK_TRADE_STATE_ROOT", raising=False)
    else:
        monkeypatch.setenv("PEAK_TRADE_STATE_ROOT", configured_root)
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    token = _material()
    artifact = _write_v2_auth(tmp_path, prereg=prereg, token=token)
    original = artifact.read_bytes()
    evidence_root = tmp_path / "session_ev"
    fingerprint_ledger = tmp_path / "fingerprints.jsonl"
    clock = FakeClock()

    def reject_request(*args, **kwargs):
        pytest.fail("invalid O7 state must not reach the transport")

    transport = EeaPublicMdTransportV1(fetcher=reject_request, sleep=clock.sleep, environ={})
    runtime = WallclockSessionRuntimeV1(
        evidence_root=evidence_root,
        transport=transport,
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    preflight = preflight_wallclock_session_v1(repo_root=REPO_ROOT)
    result = runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=token,
        artifact_path=artifact,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=fingerprint_ledger,
    )
    assert preflight["ok"] is False and blocker in preflight["blockers"]
    assert result.terminal_verdict == "ABORT" and blocker in result.blockers
    assert not result.consumed and not result.network_opened and not transport.opened
    assert artifact.read_bytes() == original
    assert not evidence_root.exists()
    assert not fingerprint_ledger.exists()


@pytest.mark.parametrize(
    ("ddo_writable", "o7_enabled"), [(True, False), (False, False), (True, True)]
)
def test_short_fake_clock_session_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    ddo_writable: bool,
    o7_enabled: bool,
) -> None:
    o7_root = tmp_path / "o7-state"
    monkeypatch.setenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", "1" if o7_enabled else "0")
    if o7_enabled:
        monkeypatch.setenv("PEAK_TRADE_STATE_ROOT", str(o7_root))
    else:
        monkeypatch.delenv("PEAK_TRADE_STATE_ROOT", raising=False)
    if not ddo_writable:

        def fail_ddo_write(self: AppendOnlyDdoLedgerV0, line: str) -> None:
            raise OSError("simulated DDO write failure")

        monkeypatch.setattr(AppendOnlyDdoLedgerV0, "_append_line", fail_ddo_write)
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    material = _material()
    artifact_path = _write_v2_auth(tmp_path, prereg=prereg, token=material)

    clock = FakeClock()
    transport = EeaPublicMdTransportV1(
        fetcher=_fake_ticker_fetcher(clock=clock),
        sleep=clock.sleep,
        environ={},
    )
    evidence_root = tmp_path / "session_ev"
    runtime = WallclockSessionRuntimeV1(
        evidence_root=evidence_root,
        transport=transport,
        config=WallclockRuntimeConfigV1(
            max_cycles=3,
            poll_interval_seconds=0.01,
            min_quality_window_seconds=0,
            heartbeat_interval_seconds=1.0,
            heartbeat_loss_seconds=100.0,
        ),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    result = runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=material,
        artifact_path=artifact_path,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fp.ledger",
    )
    assert result.consumed is True
    assert result.network_opened is True
    assert result.cycle_count >= 1
    assert result.terminal_verdict in {"PASS", "FAIL"}
    assert result.economic_validity_pass is False
    assert result.paper_execution is False
    assert result.orders_submitted is False
    if o7_enabled:
        from src.ops.canonical_derived_public_md_read_model_v1.durable_read_model_store_v1 import (
            load_durable_read_model_v1,
        )

        read_model = load_durable_read_model_v1(o7_root)
        assert read_model is not None and read_model["durable"] is True
    verified = verify_wallclock_evidence_bundle_v1(evidence_root=evidence_root)
    assert verified.verified is True
    assert verified.economic_validity_pass is False

    ledger_path = evidence_root / LEDGER_FILENAME_DEFAULT
    cycle_rows = [
        json.loads(line)
        for line in (evidence_root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    capture_summaries = [row["ddo_capture"] for row in cycle_rows if "ddo_capture" in row]
    assert capture_summaries
    assert all(summary["durable_ok"] is ddo_writable for summary in capture_summaries)
    assert verified.ddo_readback is not None
    assert verified.ddo_readback["decision_bundles_readable"] is ddo_writable
    assert verified.ddo_readback["typed_volatility_cycles"] == 0
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import main

    assert (
        main(["verify-evidence", "--evidence-root", str(evidence_root), "--require-typed-ddo"]) == 1
    )
    assert json.loads(capsys.readouterr().out)["typed_ddo_requirement_met"] is False
    if not ddo_writable:
        assert "DDO_CAPTURE_DURABILITY_FAILURE" in verified.ddo_readback["blockers"]
        assert not ledger_path.exists()
        return

    records = {row["record_id"]: row for row in AppendOnlyDdoLedgerV0(ledger_path).read_all()}
    inputs = [
        row
        for row in records.values()
        if row["schema_name"] == "double_play_entry_exit_policy_input_evidence"
    ]
    assert inputs
    assert verified.ddo_readback["complete_double_play_bundles"] == len(inputs)
    for row in inputs:
        assert row["cycle_id"].startswith(f"{go.session_id}:cycle:")
        assert row["capture_timing"] == CAPTURE_TIMING_BEFORE_PRODUCER_CALL
        bundle = require_current_double_play_bundle_v1(
            records_by_id=records, decision_event_ref=row["decision_event_ref"]
        )
        assert bundle.input_evidence_ref == row["record_id"]
        assert bundle.instrument_id == CANONICAL_INSTRUMENT_ID

    assert (
        f"  {LEDGER_FILENAME_DEFAULT}\n" in (evidence_root / "evidence_manifest.sha256").read_text()
    )
    ledger_bytes = ledger_path.read_bytes()
    try:
        ledger_path.write_bytes(ledger_bytes + b"\n")
        tampered = verify_wallclock_evidence_bundle_v1(evidence_root=evidence_root)
        assert f"EVIDENCE_TAMPER:{LEDGER_FILENAME_DEFAULT}" in tampered.blockers
    finally:
        ledger_path.write_bytes(ledger_bytes)


def test_double_play_readback_preserves_decision_clock_after_hour_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", raising=False)
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    token = _material()
    artifact = _write_v2_auth(tmp_path, prereg=prereg, token=token)
    boundary = ceil(NOW / 3600) * 3600
    clock = FakeClock(wall=boundary - 0.1)
    source = _fake_ticker_fetcher(clock=clock)

    def fetch_with_delay(url, *args):
        response = source(url, *args)
        if "/mark-price" in url:
            clock.sleep(0.25)
        if "/market/ticker" in url:
            clock.sleep(0.08)
        return response

    evidence = tmp_path / "hour-boundary-evidence"
    runtime = WallclockSessionRuntimeV1(
        evidence_root=evidence,
        transport=EeaPublicMdTransportV1(fetcher=fetch_with_delay, sleep=clock.sleep, environ={}),
        config=WallclockRuntimeConfigV1(
            max_cycles=3,
            poll_interval_seconds=0.01,
            min_quality_window_seconds=0,
            heartbeat_interval_seconds=1.0,
            heartbeat_loss_seconds=100.0,
        ),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=token,
        artifact_path=artifact,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fingerprints.jsonl",
    )
    verified = verify_wallclock_evidence_bundle_v1(evidence_root=evidence)
    assert verified.verified and verified.ddo_readback["decision_bundles_readable"]
    records = {
        row["record_id"]: row
        for row in AppendOnlyDdoLedgerV0(evidence / LEDGER_FILENAME_DEFAULT).read_all()
    }
    cycles = {
        row["ddo_capture"]["cycle_id"]: row
        for row in map(
            json.loads, (evidence / "bridge_cycle_ledger.jsonl").read_text().splitlines()
        )
    }
    marks = {
        row["sequence"]: row
        for row in map(
            json.loads, (evidence / "market_data_sequence.jsonl").read_text().splitlines()
        )
    }
    assert marks[1]["event_ts_unix"] < boundary < marks[1]["receive_ts_unix"]
    inputs = [
        row
        for row in records.values()
        if row["schema_name"] == "double_play_entry_exit_policy_input_evidence"
    ]
    assert inputs
    for row in inputs:
        decision = records[row["decision_event_ref"]]
        timestamp = datetime.fromisoformat(decision["event_time_utc"].replace("Z", "+00:00"))
        assert ceil(timestamp.timestamp() / 3600) * 3600 == boundary + 3600
        timing = cycles[decision["cycle_id"]]["shadow_decision_timing"]
        mark = marks[timing["market_sequence"]]
        assert timing["mark_event_ts_unix"] == mark["event_ts_unix"]
        assert timing["mark_receive_ts_unix"] == mark["receive_ts_unix"]
        assert timing["decision_input_available_ts_unix"] - mark[
            "receive_ts_unix"
        ] == pytest.approx(0.08, abs=1e-6)
        assert timestamp.timestamp() >= timing["decision_input_available_ts_unix"]
        assert decision["event_time_utc"] == timing["canonical_decision_time_utc"]
        assert row["event_time_utc"] == decision["event_time_utc"]


@pytest.fixture
def run_two_hour_shadow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", raising=False)

    def run(
        *,
        flat: bool,
        instrument=ETH_I17,
        card_source=None,
        start_wall=NOW,
        entry_limit=None,
        ranking_bound=None,
        selection_root=None,
        funding_stale_on_first_poll=False,
    ):
        base = _load_wallclock_prereg()
        root = (
            tmp_path / "shadow-runs" / base.session_id / "evidence"
            if instrument.lane_id is not None
            else tmp_path / "shadow-evidence"
        )
        prereg = replace(
            base,
            evidence_root=str(root),
            planned_duration_seconds=7200,
            instrument_allowlist=(instrument.native_id,),
        )
        go = replace(
            _load_wallclock_go(),
            planned_duration_seconds=7200,
            scope_digest=prereg.scope_digest(),
            instrument_allowlist=prereg.instrument_allowlist,
        )
        material = _material()
        artifact = _write_v2_auth(tmp_path, prereg=prereg, token=material, duration_seconds=7200)
        clock = FakeClock(wall=start_wall)

        def fetch(url, *args):
            minute = int((clock.time() - NOW) // 60)
            price = "3500" if flat else str(3500 + (minute % 17) * 0.73 + (minute % 5) * 0.19)
            if instrument == SOPH_I17:
                price = str(float(price) / 3_500_000)
            response = _fake_ticker_fetcher(price, clock=clock, instrument=instrument)(url, *args)
            if funding_stale_on_first_poll and minute == 0 and "/public/funding-rate?" in url:
                status, raw, headers = response
                payload = json.loads(raw)
                payload["data"][0]["ts"] = str(int(clock.time() * 1000) - 250_000)
                return status, json.dumps(payload).encode(), headers
            return response

        transport = EeaPublicMdTransportV1(
            fetcher=fetch, sleep=clock.sleep, environ={}, venue_instrument_id=instrument.native_id
        )
        runtime = WallclockSessionRuntimeV1(
            evidence_root=root,
            transport=transport,
            config=WallclockRuntimeConfigV1(
                poll_interval_seconds=60.0 if instrument.lane_id is not None else 10.0,
                max_gap_seconds=65.0 if instrument.lane_id is not None else 10.0,
                min_quality_window_seconds=0,
                soph_entry_cost_limit_usdc=entry_limit,
                heartbeat_loss_seconds=120.0,
            ),
            clock_wall=clock.time,
            clock_mono=clock.monotonic,
            sleep=clock.sleep,
            repo_root=REPO_ROOT,
            instrument_card_source=card_source,
            instrument_card_ranking_bound=ranking_bound,
            instrument_card_selection_root=selection_root,
        )
        result = runtime.run(
            prereg=prereg,
            go=go,
            confirm_token=material,
            artifact_path=artifact,
            expected_repository_sha=SHA,
            fingerprint_ledger_path=tmp_path / "fingerprints.jsonl",
        )
        assert not transport.opened
        assert not runtime.lock.acquired
        return root, result, clock.time() - NOW

    return run


def _replace_cycle_rows_and_reseal(root, rows):
    ledger = root / "bridge_cycle_ledger.jsonl"
    inner = root / "integrity_manifest.json"
    manifest = json.loads(inner.read_bytes())
    ledger.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
    manifest["digests"][ledger.name] = sha256(ledger.read_bytes()).hexdigest()
    inner.write_text(json.dumps(manifest, sort_keys=True) + "\n")
    digests = {**manifest["digests"], inner.name: sha256(inner.read_bytes()).hexdigest()}
    (root / "evidence_manifest.sha256").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sorted(digests.items()))
    )


def test_strict_shadow_readback_binds_every_typed_cycle(run_two_hour_shadow, capsys):
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import main

    root, run, elapsed = run_two_hour_shadow(flat=False)
    assert elapsed == 7200 and run.terminal_verdict == "PASS" and not run.incomplete
    args = ["verify-evidence", "--evidence-root", str(root), "--require-typed-ddo"]
    assert main(args) == 0
    original = json.loads(capsys.readouterr().out)
    readback = original["ddo_readback"]
    typed_count = readback["typed_volatility_cycles"]
    assert typed_count == readback["typed_volatility_cycles_with_double_play_bundle"] > 1
    rows = [
        json.loads(line) for line in (root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    left, right = [
        i for i, row in enumerate(rows) if row["canonical_market_context_typed_estimate_present"]
    ][:2]

    for case, reason in (
        ("wrong_market", "DDO_MARKET_CYCLE_BINDING_MISMATCH"),
        ("foreign_capture", "DDO_CAPTURE_RECORD_CYCLE_MISMATCH"),
        ("before_inputs", "DDO_MARKET_DECISION_CLOCK_INVALID"),
        ("bridge_after_decision", "DDO_MARKET_DECISION_CLOCK_INVALID"),
        ("wrong_decision_clock", "DDO_TYPED_CYCLE_DECISION_CLOCK_MISMATCH"),
        ("missing_capture", "DDO_TYPED_CYCLE_CAPTURE_REQUIRED"),
        ("hidden_typed_cycle", "DDO_TYPED_CYCLE_VOLATILITY_FLAG_MISMATCH"),
    ):
        changed = deepcopy(rows)
        cycle, other = changed[left], changed[right]
        timing = cycle["shadow_decision_timing"]
        if case == "wrong_market":
            timing["market_sequence"] = other["shadow_decision_timing"]["market_sequence"]
        elif case == "foreign_capture":
            cycle["ddo_capture"]["record_ids"] = other["ddo_capture"]["record_ids"]
        elif case == "before_inputs":
            timing["decision_input_available_ts_unix"] = timing["decision_cycle_ts_unix"] + 0.5
        elif case == "bridge_after_decision":
            timing["decision_cycle_ts_unix"] += 0.5
        elif case == "wrong_decision_clock":
            timing["canonical_decision_time_utc"] = other["shadow_decision_timing"][
                "canonical_decision_time_utc"
            ]
        elif case == "missing_capture":
            cycle.pop("ddo_capture")
        else:
            cycle["canonical_market_context_typed_estimate_present"] = False
        _replace_cycle_rows_and_reseal(root, changed)
        assert main(args) == 1, case
        payload = json.loads(capsys.readouterr().out)
        assert payload["verified"] is True and payload["typed_ddo_requirement_met"] is False
        assert reason in payload["ddo_readback"]["blockers"], case
        if case == "missing_capture":
            assert payload["ddo_readback"]["typed_volatility_cycles"] == typed_count


def test_offline_o4_receipt_binds_the_original_shadow_decision(
    run_two_hour_shadow, tmp_path, monkeypatch, capsys
):
    from datetime import datetime, timedelta, timezone
    from math import log

    from scripts.ops import capture_offline_learning_mark_window_v1 as capture
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import main
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
        validate_seal_v1,
    )

    root, run, _ = run_two_hour_shadow(flat=False)
    assert run.terminal_verdict == "PASS"
    rows = [
        json.loads(line) for line in (root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    cycle = next(row for row in rows if row["canonical_market_context_typed_estimate_present"])
    ledger = AppendOnlyDdoLedgerV0((root / "ddo_ledger_v0.jsonl").absolute()).read_all()
    decision = next(
        record
        for record in ledger
        if record["record_id"] in cycle["ddo_capture"]["record_ids"]
        and record["schema_name"] == "decision_event"
        and is_double_play_decision_event_v0(record)
    )
    decided = datetime.fromisoformat(decision["event_time_utc"].replace("Z", "+00:00"))
    start = decided.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    assert start > decided and start.minute == 0
    end = start + timedelta(hours=2)
    received = end + timedelta(seconds=5)
    monkeypatch.setattr(capture, "_utc_now", received.isoformat)
    session_binding = json.loads((root / "venue_instrument_binding.json").read_bytes())
    native = session_binding["venue_instrument_id"]
    inventory = REPO_ROOT / (
        "tests/fixtures/ops/okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1"
        "/instruments_futures_live.json"
    )
    metadata = next(
        row for row in json.loads(inventory.read_bytes())["data"] if row["instId"] == native
    )
    binding_path = tmp_path / "binding.json"
    binding_path.write_text(
        json.dumps(
            {
                "canonical_instrument_id": session_binding["canonical_instrument_id"],
                "native_instrument_id": native,
                "venue": session_binding["venue"],
                "mapping_digest": session_binding["mapping_digest"],
                "instrument_metadata": metadata,
            }
        )
    )

    def fetch(query):
        assert query["instId"] == native
        rows = []
        for i in range(int(query["limit"])):
            opened = int(query["after"]) - (i + 1) * 60_000
            price = "100" if opened < (start.timestamp() + 3600) * 1000 else "102"
            rows.append([str(opened), price, price, price, price, "1"])
        return 200, json.dumps({"code": "0", "data": rows}).encode()

    archive = tmp_path / "archived-market-fixture"
    capture.capture_public_mark_window_v1(
        output=archive,
        start_utc=start.isoformat(),
        hours=2,
        binding_path=binding_path,
        binding_sha256=sha256(binding_path.read_bytes()).hexdigest(),
        repository_sha=SHA,
        fetch_page=fetch,
    )
    args = [
        "measure-shadow-outcome",
        "--evidence-root",
        str(root),
        "--o4-mark-archive",
        str(archive),
        "--n-bars",
        "2",
        "--max-end-age-seconds",
        "60",
    ]

    def archive_digests():
        return {
            p.relative_to(tmp_path): sha256(p.read_bytes()).hexdigest()
            for directory in (root, archive)
            for p in directory.rglob("*")
            if p.is_file()
        }

    original_digests = archive_digests()
    assert (
        main(
            [
                *args,
                "--decision-event-ref",
                decision["record_id"],
                "--evaluated-at-utc",
                received.isoformat(),
            ]
        )
        == 0
    )
    receipt = validate_seal_v1(
        json.loads(capsys.readouterr().out), "i17_shadow_o4_market_measurement_readback_v1"
    )
    selected = receipt["shadow_decision"]
    assert selected["decision_event_ref"] == decision["record_id"]
    assert selected["decision_event_time_utc"] == decision["event_time_utc"]
    assert selected["cycle_id"] == cycle["ddo_capture"]["cycle_id"]
    assert selected["market_sequence"] == cycle["shadow_decision_timing"]["market_sequence"]
    assert (
        selected["shadow_manifest_sha256"]
        == sha256((root / "evidence_manifest.sha256").read_bytes()).hexdigest()
    )
    observation = receipt["market_observation"]
    assert observation["request"]["horizon_start_time_utc"] == start.astimezone(
        timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert observation["measurement"]["log_return"] == pytest.approx(log(1.02))
    assert receipt["fill_source_type"] == "NO_FILL"
    assert not receipt["source_authenticated"] and not receipt["learning_input_authorized"]
    assert archive_digests() == original_digests

    def invoke_receipt(*options):
        code = main(
            [
                "measure-shadow-outcome",
                "--evidence-root",
                str(root),
                "--o4-mark-archive",
                str(archive),
                *options,
            ]
        )
        return code, json.loads(capsys.readouterr().out)

    stored = tmp_path / "outcome.json"
    measure_options = [
        "--decision-event-ref",
        decision["record_id"],
        "--evaluated-at-utc",
        received.isoformat(),
        "--n-bars",
        "2",
        "--max-end-age-seconds",
        "60",
    ]
    assert invoke_receipt(*measure_options, "--outcome-receipt-out", str(stored)) == (0, receipt)
    persisted = stored.read_bytes()
    assert invoke_receipt(*measure_options, "--outcome-receipt-out", str(stored)) == (0, receipt)
    assert invoke_receipt("--verify-outcome-receipt", str(stored)) == (0, receipt)
    assert invoke_receipt(
        *measure_options, "--outcome-receipt-out", str(root / "unexpected.json")
    ) == (1, {"ok": False, "blockers": ["SHADOW_OUTCOME_RECEIPT_INSIDE_SOURCE_ARCHIVE"]})
    assert invoke_receipt(*measure_options[:-1], "90", "--outcome-receipt-out", str(stored)) == (
        1,
        {"ok": False, "blockers": ["IMMUTABLE_ATTACHMENT_CONFLICT"]},
    )
    assert stored.read_bytes() == persisted

    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
        seal_v1,
    )

    altered = json.loads(persisted)
    altered.pop("exact_content_digest")
    altered["shadow_decision"]["market_sequence"] += 1
    forged = tmp_path / "forged-outcome.json"
    forged.write_text(json.dumps(seal_v1(altered)))
    assert invoke_receipt("--verify-outcome-receipt", str(forged)) == (
        1,
        {"ok": False, "blockers": ["SHADOW_OUTCOME_RECEIPT_SOURCE_MISMATCH"]},
    )

    from scripts.ops.run_offline_ddo_learning_follow_up_v1 import main as learning_main

    offline_root = tmp_path / "offline"
    sources = [
        "--shadow-evidence",
        str(root),
        "--o4-mark-archive",
        str(archive),
        "--shadow-outcome-receipt",
        str(stored),
    ]
    learning_args = ["--root", str(offline_root), "--cycle", "i17", "complete-shadow"]
    assert learning_main([*learning_args, *sources]) == 0
    handoff = json.loads(capsys.readouterr().out)
    evidence = handoff["learning_evidence"]
    provenance = evidence["outcome_evidence_provenance"]
    assert provenance["lineage_digest"] == receipt["exact_content_digest"]
    assert provenance["decision_event_ref"] == decision["record_id"]
    assert provenance["market_observation_source"] == "PUBLIC_MD"
    assert provenance["fill_source_type"] == "NO_FILL"
    assert evidence["evidence_pool_class"] == "SHADOW_COUNTERFACTUAL"
    assert evidence["economic_score_label"] == "UNKNOWN"
    assert handoff["source_class"] == "TEST_ONLY_SYNTHETIC"
    learning_ledger = offline_root / "shadow-ddo-learning" / "i17" / "ddo_ledger_v0.jsonl"
    learning_bytes = learning_ledger.read_bytes()
    assert learning_main([*learning_args, *sources]) == 0
    assert json.loads(capsys.readouterr().out) == handoff
    assert learning_ledger.read_bytes() == learning_bytes

    from src.governance import governed_runtime_primary_to_offline_observation_projection_v1 as g2

    shadow_g2_args = [
        *learning_args[:-1],
        "verify-shadow-g2",
        *sources,
        "--shadow-handoff-digest",
        handoff["handoff_digest"],
    ]
    # The fixture is temporary. Exercise the separate source-class check.
    monkeypatch.setattr(g2, "is_under_tmp", lambda _: False)
    with pytest.raises(SystemExit, match="2"):
        learning_main(shadow_g2_args)
    assert "I17_SHADOW_DURABLE_PUBLIC_SOURCE_REQUIRED" in capsys.readouterr().err

    verify = g2.shadow_ddo_learning_handoff_v1

    def reverify_declared_public_handoff(**kwargs):
        return {**verify(**kwargs), "source_class": "DECLARED_OFFLINE_DATA"}

    monkeypatch.setattr(g2, "shadow_ddo_learning_handoff_v1", reverify_declared_public_handoff)
    assert learning_main(shadow_g2_args) == 0
    bound_g2 = json.loads(capsys.readouterr().out)
    assert bound_g2["g2"]["binding_status"] == "BOUND"
    assert bound_g2["learning_evidence"] == evidence
    assert bound_g2["shadow_outcome_receipt"] == receipt
    assert (
        bound_g2["optimization_admission"]["learning_evidence_digest"] == evidence["content_hash"]
    )
    from tests.experiments.test_canonical_m4_m8_evidence_return_loop_v1 import (
        assert_original_g2_evidence_reaches_offline_feedback,
    )

    assert_original_g2_evidence_reaches_offline_feedback(bound_g2["learning_evidence"])
    with pytest.raises(SystemExit, match="2"):
        learning_main([*shadow_g2_args[:-1], ""])
    assert "I17_SHADOW_HANDOFF_DIGEST_REQUIRED" in capsys.readouterr().err
    assert learning_ledger.read_bytes() == learning_bytes

    from scripts.ops import run_i17_shadow_learning_companion_v1 as companion

    companion_root = tmp_path / "companion"
    companion.prepare_companion_v1(
        root=companion_root,
        evidence=root,
        prereg=companion._load_prereg(root / "prereg.json"),
        binding_path=binding_path,
    )
    current = end.timestamp() - 20
    requests = []

    def pause(seconds):
        nonlocal current
        assert not (companion_root / "learning").exists()
        current += seconds

    def fetch_for_companion(query):
        assert current >= end.timestamp() + 15
        requests.append((current, query))
        status, raw = fetch(query)
        if len(requests) == 1:
            # Venue briefly returns a provisional last minute after the cut.
            payload = json.loads(raw)
            payload["data"][0][-1] = "0"
            raw = json.dumps(payload).encode()
        return status, raw

    def capture_for_companion(**kwargs):
        return capture.capture_public_mark_window_v1(**kwargs, fetch_page=fetch_for_companion)

    run_follow_up = dict(
        root=companion_root, clock=lambda: current, pause=pause, capture=capture_for_companion
    )
    publish = companion.publish_v1

    def interrupt_at_completion(path, body):
        if path.name == "completion.json":
            raise InterruptedError("after durable DDO readback")
        publish(path, body)

    with monkeypatch.context() as fault:
        fault.setattr(
            capture, "_utc_now", lambda: datetime.fromtimestamp(current, timezone.utc).isoformat()
        )
        fault.setattr(companion, "publish_v1", interrupt_at_completion)
        with pytest.raises(InterruptedError, match="after durable DDO readback"):
            companion.finish_companion_v1(**run_follow_up)
    assert len(requests) == 4
    assert requests[2][0] > requests[0][0]
    assert not (companion_root / "completion.json").exists()
    auto_ledger = companion_root / "learning/shadow-ddo-learning/i17/ddo_ledger_v0.jsonl"
    book = auto_ledger.read_bytes()
    automatic = companion.finish_companion_v1(**run_follow_up)
    assert automatic["source_class"] == "TEST_ONLY_SYNTHETIC"
    auto_evidence = automatic["learning_evidence"]
    assert (
        auto_evidence["outcome_evidence_provenance"]["decision_event_ref"] == decision["record_id"]
    )
    assert auto_evidence["evidence_pool_class"] == "SHADOW_COUNTERFACTUAL"
    assert companion.read_v1(companion_root / "completion.json") == automatic
    plan = companion.read_v1(companion_root / "window-plan.json")
    assert plan["shadow_decision"] == selected and plan["n_bars"] == 2
    assert plan["window_end_utc"] == end.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert companion.finish_companion_v1(**run_follow_up) == automatic
    assert len(requests) == 4 and auto_ledger.read_bytes() == book
    assert archive_digests() == original_digests

    import pandas as pd

    from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1
    from src.experiments.canonical_native_research_measurements_v1 import (
        native_research_input_hashes_v1,
    )
    from src.experiments.canonical_research_prepared_execution_v1 import read_v1
    from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture

    bars, config, request = native_research_fixture(native, evidence["content_hash"])
    research_clock = max(received, bars.index[-1].to_pydatetime()) + timedelta(days=1)
    bars_path, config_path, request_path = (
        tmp_path / name for name in ("bars.csv", "config.json", "request.json")
    )
    bars.to_csv(bars_path)
    config_path.write_text(json.dumps(config))
    loaded = pd.read_csv(bars_path, index_col=0, float_precision="round_trip")
    loaded.index = pd.to_datetime(loaded.index, utc=True, format="ISO8601")
    raw = request.model_dump(mode="json")
    raw.update(native_research_input_hashes_v1(loaded, config))
    raw["times"] = {
        key: (research_clock + timedelta(minutes=i)).isoformat().replace("+00:00", "Z")
        for i, key in enumerate(raw["times"])
    }
    request_path.write_text(json.dumps(raw))
    monkeypatch.setattr(
        "src.experiments.canonical_experiment_identity_v1.inspect_code_provenance_v1",
        lambda _: CanonicalCodeProvenanceV1(SHA, "CLEAN"),
    )
    research_args = [
        *learning_args[:-1],
        "research",
        *sources,
        "--shadow-handoff-digest",
        handoff["handoff_digest"],
        "--request",
        str(request_path),
        "--bars",
        str(bars_path),
        "--config",
        str(config_path),
    ]
    request_path.write_text(json.dumps({**raw, "evidence_source_class": "DECLARED_OFFLINE_DATA"}))
    with pytest.raises(SystemExit, match="2"):
        learning_main(research_args)
    assert "OFFLINE_RESEARCH_I17_SHADOW_HANDOFF_MISMATCH" in capsys.readouterr().err
    assert not (offline_root / "offline-ddo-research" / "i17").exists()
    request_path.write_text(json.dumps(raw))
    assert learning_main(research_args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "MECHANISM_PASS", result
    assert result["evaluation"]["economic_status"] == "BLOCKED"
    research = offline_root / "offline-ddo-research" / "i17"
    bound = read_v1(research / "request.json")
    assert bound["learning_evidence"] == evidence
    assert bound["shadow_handoff_digest"] == handoff["handoff_digest"]
    assert bound["optimization_admission"]["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT"
    assert bound["request"]["instrument_id"] == native
    assert archive_digests() == original_digests

    def fails(ref, at, reason):
        assert main([*args, "--decision-event-ref", ref, "--evaluated-at-utc", at.isoformat()]) == 1
        assert json.loads(capsys.readouterr().out)["blockers"] == [reason]

    fails("unknown-original-decision", received, "DECISION_NOT_IN_VERIFIED_TYPED_SHADOW_CYCLE")
    other_decision = next(
        record
        for record in ledger
        if record["record_id"] in cycle["ddo_capture"]["record_ids"]
        and record["schema_name"] == "decision_event"
        and not is_double_play_decision_event_v0(record)
    )
    fails(other_decision["record_id"], received, "DECISION_NOT_IN_VERIFIED_TYPED_SHADOW_CYCLE")
    fails(
        decision["record_id"],
        received - timedelta(microseconds=1),
        "ARCHIVE_RESPONSE_NOT_YET_AVAILABLE",
    )
    fails(decision["record_id"], end + timedelta(seconds=61), "MARKET_MEASUREMENT_STALE")
    (archive / "page-00.json").write_bytes(b"{}")
    fails(decision["record_id"], received, "SOURCE_SHA256_MISMATCH")
    assert invoke_receipt("--verify-outcome-receipt", str(stored)) == (
        1,
        {"ok": False, "blockers": ["SOURCE_SHA256_MISMATCH"]},
    )
    with pytest.raises(SystemExit, match="2"):
        learning_main([*learning_args, *sources])
    assert "SOURCE_SHA256_MISMATCH" in capsys.readouterr().err
    assert learning_ledger.read_bytes() == learning_bytes
    with pytest.raises(SystemExit, match="2"):
        learning_main(research_args)
    assert "SOURCE_SHA256_MISMATCH" in capsys.readouterr().err


@pytest.mark.parametrize(
    "instrument", (SOPH_I17, *RANKED_SWAP_SCOPES), ids=lambda scope: scope.native_id
)
def test_instrument_shadow_reaches_self_learning_after_two_final_o4_bars(
    run_two_hour_shadow, tmp_path, monkeypatch, instrument
):
    from datetime import timedelta, timezone
    from math import log
    import socket

    from scripts.ops import capture_offline_learning_mark_window_v1 as capture
    from scripts.ops import run_i17_shadow_learning_companion_v1 as companion
    from scripts.ops import run_recurrent_offline_research_v1 as campaign_worker
    from src.learning.deterministic_decision_outcome_v0.learning_evidence_record_v1 import (
        UNIVERSE_CLASS_SELF_LEARNING,
    )

    def no_network(*args, **kwargs):
        pytest.fail("SOPH Shadow must use replay data")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    selection_root = None
    ref = {}
    if instrument.instrument_type == "SWAP":
        from types import SimpleNamespace
        from src.ops import ranked_slot_run_source_v1 as owner

        ref = dict(
            lane_id=instrument.lane_id,
            selected_rank=int(instrument.lane_id[-1]),
            canonical_instrument_id=instrument.canonical_id,
            venue_native_id=instrument.native_id,
            selection_digest="a" * 64,
            ranking_digest="b" * 64,
            transition_id="test-publication",
            selection_id="test-selection",
            universe_snapshot_id="test-universe",
            ranking_snapshot_id="test-ranking",
        )
        row = SimpleNamespace(
            venue_native_inst_id=instrument.native_id,
            canonical_instrument_id=instrument.canonical_id,
            instrument_type="SWAP",
            contract_type="linear_perpetual",
            base_currency=instrument.base,
            quote_currency="USDT",
            settlement_currency="USDT",
            tick_size="0.01",
            lot_size="1",
        )
        monkeypatch.setattr(
            owner,
            "read_ranked_run_slot_v1",
            lambda config: SimpleNamespace(
                lane_id=instrument.lane_id, instrument=row, reference=lambda: ref
            ),
        )
        selection_root = tmp_path / "ranked-slot.json"
        selection_root.write_text(
            json.dumps(
                dict(
                    surface="SHADOW",
                    session_id=_load_wallclock_prereg().session_id,
                    lane=instrument.lane_id,
                    native_instrument_id=instrument.native_id,
                    canonical_instrument_id=instrument.canonical_id,
                )
            )
        )
    shadow, run, _ = run_two_hour_shadow(
        flat=False,
        instrument=instrument,
        selection_root=selection_root,
        funding_stale_on_first_poll=instrument.instrument_type == "SWAP",
    )
    if instrument.instrument_type == "SWAP":
        marks = [
            json.loads(s) for s in (shadow / "market_data_sequence.jsonl").read_text().splitlines()
        ]
        cycles = [
            json.loads(s) for s in (shadow / "bridge_cycle_ledger.jsonl").read_text().splitlines()
        ]
        assert (
            marks[0]["swap_public_facts"]["decision_blocker"] == "I17_SWAP_FUNDING_OUTSIDE_WINDOW"
        )
        assert marks[0]["venue_instrument_id"] == instrument.native_id
        assert marks[1]["swap_public_facts"]["decision_blocker"] is None
        assert all(
            c["shadow_decision_timing"]["market_sequence"] > marks[0]["sequence"] for c in cycles
        )
    assert run.terminal_verdict == "PASS", run.to_dict()
    assert not run.orders_submitted and not run.credentials_used
    verified = verify_wallclock_evidence_bundle_v1(
        evidence_root=shadow, select_first_typed_shadow_decision=True
    )
    assert verified.typed_ddo_requirement_met, verified.to_dict()
    decision = verified.selected_shadow_decision
    assert decision["lane_id"] == instrument.lane_id
    assert decision["canonical_instrument_id"] == instrument.canonical_id
    assert decision["venue_instrument_id"] == instrument.native_id

    if ref:
        assert decision["n5_assignment"] == ref
    binding = {
        **({"n5_assignment": ref} if ref else {}),
        "lane_id": instrument.lane_id,
        "canonical_instrument_id": instrument.canonical_id,
        "native_instrument_id": instrument.native_id,
        "venue": "OKX",
        "instrument_metadata": _instrument_metadata(instrument),
        "mapping_digest": decision["mapping_digest"],
    }
    binding_path = tmp_path / "soph-binding.json"
    binding_path.write_text(json.dumps({**binding, "lane_id": "LANE_5"}))
    follow_up_parent = tmp_path / "shadow-follow-ups"
    follow_up_parent.mkdir()
    root = follow_up_parent / decision["session_id"]
    prereg = companion._load_prereg(shadow / "prereg.json")
    with pytest.raises(ValueError, match="PILOT_INSTRUMENT_BINDING_MISMATCH"):
        companion.prepare_companion_v1(
            root=root, evidence=shadow, prereg=prereg, binding_path=binding_path
        )
    assert not root.exists()
    binding_path.write_text(json.dumps(binding))
    companion.prepare_companion_v1(
        root=root, evidence=shadow, prereg=prereg, binding_path=binding_path
    )

    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
        shadow_o4_window_start_v1,
    )

    start = shadow_o4_window_start_v1(decision["decision_event_time_utc"]).replace(
        tzinfo=timezone.utc
    )
    end = start + timedelta(hours=2)
    clock = FakeClock(wall=end.timestamp() - 20)
    receipts = []
    monkeypatch.setattr(
        capture, "_utc_now", lambda: datetime.fromtimestamp(clock.time(), timezone.utc).isoformat()
    )

    def pause(seconds):
        assert not (root / "learning").exists()
        assert not (root / "completion.json").exists()
        clock.sleep(seconds)

    def fetch(query):
        assert query["instId"] == instrument.native_id
        assert clock.time() >= end.timestamp() + 15
        receipts.append(query)
        rows = []
        for index in range(int(query["limit"])):
            minute = int(query["after"]) - (index + 1) * 60_000
            price = (
                "0.00101" if minute < (start + timedelta(hours=1)).timestamp() * 1000 else "0.00104"
            )
            final = "0" if len(receipts) == 1 and index == 0 else "1"
            rows.append([str(minute), price, price, price, price, final])
        return 200, json.dumps({"code": "0", "data": rows}).encode()

    def capture_archive(**kwargs):
        return capture.capture_public_mark_window_v1(**kwargs, fetch_page=fetch)

    follow_up = dict(root=root, clock=clock.time, pause=pause, capture=capture_archive)
    result = companion.finish_companion_v1(**follow_up)
    assert len(receipts) == 4
    assert result["source_class"] == "TEST_ONLY_SYNTHETIC"
    learning = result["learning_evidence"]
    assert learning["universe_class"] == UNIVERSE_CLASS_SELF_LEARNING
    assert learning["state_version"] == 1
    assert learning["decision_event_ref"] == decision["decision_event_ref"]
    ledger_path = root / "learning/shadow-ddo-learning/i17" / LEDGER_FILENAME_DEFAULT
    rows = AppendOnlyDdoLedgerV0(ledger_path).read_all()
    (state,) = [
        row for row in rows if row["record_id"] == learning["source_learning_state_record_ref"]
    ]
    assert state["decision_event_ref"] == decision["decision_event_ref"]
    saved = ledger_path.read_bytes()

    # A separate offline learner can start days later from the retained originals.
    from shutil import copytree

    later = tmp_path / "later" / decision["session_id"]
    copytree(root / "o4", later / "o4")
    clock.sleep(7 * 86400)
    assert not (later / "companion.json").exists()
    monkeypatch.delenv(companion.REAL_NETWORK_ENV, raising=False)
    learn_args = [
        "evaluate",
        "--evidence-root",
        str(shadow),
        "--companion-root",
        str(later),
        "--o4-instrument-binding",
        str(binding_path),
    ]
    for _ in range(2):
        assert companion.main(learn_args) == 0
        assert companion.read_v1(later / "completion.json")["learning_evidence"] == learning
    assert len(receipts) == 4

    # GVEF reads the companion completion for this exact slot and market.
    slot = campaign_worker.ResearchSlotScopeV1(
        lane_id=instrument.lane_id,
        surface="SHADOW",
        n5_selection_digest=ref.get("selection_digest"),
        session_id=decision["session_id"],
        instrument_id=instrument.canonical_id,
        venue_native_id=instrument.native_id,
        starts_at=datetime.fromtimestamp(NOW, timezone.utc),
        ends_at=datetime.fromtimestamp(NOW + 7200, timezone.utc),
    )
    campaign = campaign_worker.ResearchCampaignV1(
        state=tmp_path / "gvef",
        paper_runs=tmp_path / "paper",
        shadow_follow_ups=follow_up_parent,
        shadow_runs=tmp_path / "shadow-runs",
        research_inputs={instrument.canonical_id: []},
        jobs_per_tick=1,
        history_jobs=1,
        retry_seconds=300,
        slot=slot,
    )
    (source,) = campaign_worker._discover_shadow(campaign)
    received, context = campaign_worker._read_source(
        None, {**source, "slot": slot.model_dump(mode="json")}, campaign
    )
    assert received == result
    measured = context["shadow_measurement"]["market_observation"]
    assert measured["request"]["n_bars"] == 2
    assert (
        measured["request"]["price_unit"]
        == f"{instrument.settlement_currency} per {instrument.base}"
    )
    assert measured["measurement"]["log_return"] == pytest.approx(log(104 / 101))
    if ref:
        from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture
        from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1

        wrong_slot = slot.model_copy(update={"n5_selection_digest": "e" * 64})
        wrong_campaign = campaign.model_copy(update={"slot": wrong_slot})
        with pytest.raises(ValueError, match="RESEARCH_SHADOW_N5_SCOPE_MISMATCH"):
            campaign_worker._read_source(
                None, {**source, "slot": wrong_slot.model_dump(mode="json")}, wrong_campaign
            )
        bars, cfg, request = native_research_fixture(
            instrument.canonical_id, learning["content_hash"]
        )
        csv, config, descriptor = (
            tmp_path / name for name in ("bars.csv", "backtest.json", "research-input.json")
        )
        bars.to_csv(csv)
        config.write_text(json.dumps(cfg))
        profile = request.model_dump(mode="json", exclude={"learning_evidence_digest", "times"})
        profile.update(schema_version="offline_ddo_research_profile.v1", gap_dimensions=[])
        descriptor.write_text(
            json.dumps(
                dict(
                    schema_version="offline_research_input.v1",
                    instrument_id=instrument.canonical_id,
                    bars_csv_sha256=sha256(csv.read_bytes()).hexdigest(),
                    backtest_json_sha256=sha256(config.read_bytes()).hexdigest(),
                    profile=profile,
                )
            )
        )
        research_input = campaign_worker.ResearchInputV1(
            template=descriptor, bars=csv, config=config
        )
        with_inputs = campaign.model_copy(
            update={"research_inputs": {instrument.canonical_id: [research_input]}}
        )
        campaign.paper_runs.mkdir()
        (job,) = campaign_worker.tick_research_campaign_v1(
            with_inputs,
            code=CanonicalCodeProvenanceV1("f" * 40, "CLEAN"),
            now=datetime(2026, 11, 18, tzinfo=timezone.utc),
        )["jobs"]
        assert job["status"] == "MECHANISM_PASS", job

    assert companion.finish_companion_v1(**follow_up) == result
    assert ledger_path.read_bytes() == saved
    assert len(receipts) == 4


@pytest.mark.parametrize("mode", ["observe", "run"])
@pytest.mark.parametrize("admitted", [False, True])
def test_i17_companion_follows_the_existing_observation_gate(
    tmp_path, monkeypatch, capsys, admitted, mode
):
    from types import SimpleNamespace

    from scripts.ops import run_i17_shadow_learning_companion_v1 as companion

    root = tmp_path / "companion"
    evidence = tmp_path / "shadow"
    prereg = replace(
        _load_wallclock_prereg(), fixture_non_authoritative=False, evidence_root=str(evidence)
    )
    monkeypatch.setattr(companion, "_load_prereg", lambda _: prereg)
    monkeypatch.setattr(companion, "_load_token", lambda _: "test-only")
    monkeypatch.setattr(companion, "load_operator_go_contract_dict_v1", lambda _: None)
    monkeypatch.setattr(companion, "parse_operator_go_contract_v1", lambda _: _load_wallclock_go())
    calls = []
    monkeypatch.setattr(companion, "prepare_companion_v1", lambda **_: calls.append("prepare"))

    def canonical_gate(**kwargs):
        assert kwargs["prereg"] is prereg and kwargs["evidence_root"] == evidence
        assert kwargs["use_real_network"] is True
        calls.append("canonical I17")
        return SimpleNamespace(
            ok=admitted, blockers=["INJECTED_GATE_DENIAL"], to_dict=lambda: {"ok": admitted}
        )

    monkeypatch.setattr(companion, "run_productive_wallclock_session_v1", canonical_gate)

    def finish(**kwargs):
        assert kwargs == {"root": root}
        calls.append("follow-up")
        return {"authority": "NONE"}

    monkeypatch.setattr(companion, "finish_companion_v1", finish)
    args = [
        mode,
        *(
            ["--companion-root", str(root), "--o4-instrument-binding", str(tmp_path / "binding")]
            if mode == "run"
            else []
        ),
        "--evidence-root",
        str(evidence),
        "--expected-repository-sha",
        prereg.expected_repository_sha,
    ]
    for flag in (
        "preregistration",
        "operator-go",
        "authorization-artifact",
        "fingerprint-ledger",
    ):
        args.extend(("--" + flag, str(tmp_path / flag)))
    monkeypatch.delenv(companion.REAL_NETWORK_ENV, raising=False)
    with pytest.raises(SystemExit, match="2"):
        companion.main(args)
    assert "REAL_PUBLIC_MD_OPT_IN_REQUIRED" in capsys.readouterr().err
    assert calls == []
    monkeypatch.setenv(companion.REAL_NETWORK_ENV, "1")
    if admitted:
        assert companion.main(args) == 0
        assert calls == (
            ["prepare", "canonical I17", "follow-up"] if mode == "run" else ["canonical I17"]
        )
    else:
        with pytest.raises(SystemExit, match="2"):
            companion.main(args)
        assert "INJECTED_GATE_DENIAL" in capsys.readouterr().err
        assert calls == (["prepare", "canonical I17"] if mode == "run" else ["canonical I17"])


def test_flat_shadow_mark_window_seals_abort_without_completed_decision(run_two_hour_shadow):
    root, run, elapsed = run_two_hour_shadow(flat=True)
    assert run.terminal_verdict == "ABORT" and run.incomplete and 3600 < elapsed < 7200
    reason = "SHADOW_BRIDGE_ZERO_OR_NEGATIVE_VOLATILITY"
    assert reason in run.blockers
    assert (root / "authorization_consumption_record.json").is_file()
    shutdown = json.loads((root / "shutdown_reason.json").read_bytes())
    assert shutdown["killstate"]["events"][-1]["detail"] == reason
    terminal = json.loads((root / "terminal_verdict.json").read_bytes())
    assert terminal["verdict"] == "ABORT" and terminal["incomplete"] is True
    assert terminal["orders_submitted"] is False and terminal["paper_execution"] is False
    verified = verify_wallclock_evidence_bundle_v1(evidence_root=root)
    assert verified.verified and verified.verdict == "ABORT"
    cycles = (root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    marks = (root / "market_data_sequence.jsonl").read_text().splitlines()
    assert len(cycles) == run.cycle_count > 0
    assert len(marks) == len(cycles) + 1


def test_401_aborts_credential_surface(tmp_path: Path) -> None:
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    material = _material()
    artifact_path = _write_v2_auth(tmp_path, prereg=prereg, token=material)

    def fetcher(url, method, headers, timeout):
        return 401, b"{}", {}

    clock = FakeClock()
    runtime = WallclockSessionRuntimeV1(
        evidence_root=tmp_path / "ev401",
        transport=EeaPublicMdTransportV1(fetcher=fetcher, sleep=clock.sleep, environ={}),
        config=WallclockRuntimeConfigV1(max_cycles=1, min_quality_window_seconds=0),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    result = runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=material,
        artifact_path=artifact_path,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fp401.ledger",
    )
    assert result.terminal_verdict == "ABORT"
    assert result.consumed is True


def test_duplicate_session_lock(tmp_path: Path) -> None:
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    material = _material()
    clock = FakeClock()
    evidence_root2 = tmp_path / "lock_ev2"
    artifact_path = _write_v2_auth(tmp_path, prereg=prereg, token=material)
    runtime2 = WallclockSessionRuntimeV1(
        evidence_root=evidence_root2,
        transport=EeaPublicMdTransportV1(fetcher=_fake_ticker_fetcher(clock=clock), environ={}),
        config=WallclockRuntimeConfigV1(max_cycles=1, min_quality_window_seconds=0),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    result = runtime2.run(
        prereg=prereg,
        go=go,
        confirm_token=material,
        artifact_path=artifact_path,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fplock.ledger",
        known_session_ids={go.session_id},
    )
    assert result.terminal_verdict == "ABORT"
    assert (
        any("DUPLICATE" in b or result.consumed is False for b in (result.blockers or [""]))
        or result.consumed is False
    )


@pytest.mark.parametrize("omit_market_entry", [False, True])
def test_evidence_tamper_detected(tmp_path: Path, omit_market_entry: bool) -> None:
    prereg = _load_wallclock_prereg()
    go = _load_wallclock_go()
    material = _material()
    artifact_path = _write_v2_auth(tmp_path, prereg=prereg, token=material)
    clock = FakeClock()
    evidence_root = tmp_path / "tamper_ev"
    runtime = WallclockSessionRuntimeV1(
        evidence_root=evidence_root,
        transport=EeaPublicMdTransportV1(fetcher=_fake_ticker_fetcher(clock=clock), environ={}),
        config=WallclockRuntimeConfigV1(max_cycles=2, min_quality_window_seconds=0),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=material,
        artifact_path=artifact_path,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fptamper.ledger",
    )
    target = evidence_root / (
        "market_data_sequence.jsonl" if omit_market_entry else "session_manifest.json"
    )
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    if omit_market_entry:
        manifest = evidence_root / "evidence_manifest.sha256"
        lines = manifest.read_text(encoding="utf-8").splitlines(keepends=True)
        manifest.write_text(
            "".join(line for line in lines if not line.endswith(f"  {target.name}\n")),
            encoding="utf-8",
        )
    verified = verify_wallclock_evidence_bundle_v1(evidence_root=evidence_root)
    assert verified.verified is False
    if omit_market_entry:
        assert f"EVIDENCE_MANIFEST_ENTRY_REQUIRED:{target.name}" in verified.blockers
    else:
        assert f"EVIDENCE_TAMPER:{target.name}" in verified.blockers


def test_capability_id_constant() -> None:
    assert CAPABILITY_ID.endswith("WALLCLOCK_SESSION_EXECUTION_CAPABILITY_V1")
    assert NETWORK_SCOPE == "okx_eea_futures_public_md_observe_v1"
    assert SESSION_EXECUTION_SCOPE == "paper_shadow_observation_wallclock_v1"


@pytest.mark.parametrize("scope", RANKED_SWAP_SCOPES)
@pytest.mark.parametrize("decision", ["enter_long", "enter_short"])
def test_ranked_shadow_converts_the_native_mark_only_for_this_entry(tmp_path, scope, decision):
    from decimal import Decimal
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from src.ops.ranked_swap_shadow_observation_v1 import observe_ranked_entry_fx_v1
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
        assert_url_allowed_v1,
    )

    event = 1700000000.0
    assignment = SimpleNamespace(
        lane_id=scope.lane_id,
        selection=SimpleNamespace(integrity_digest="d" * 64),
        instrument=SimpleNamespace(
            venue_native_inst_id=scope.native_id,
            canonical_instrument_id=scope.canonical_id,
            quote_currency="USDT",
            settlement_currency="USDT",
            base_currency=scope.base,
            contract_value_currency=scope.base,
            contract_value="10",
            minimum_order_size="0.2",
            lot_size="0.1",
        ),
    )
    mark = {
        "code": "0",
        "data": [{"instId": scope.native_id, "ts": str(int(event * 1000)), "markPx": "2.6"}],
    }
    market = SimpleNamespace(
        native_id=scope.native_id,
        canonical_id=scope.canonical_id,
        market_event_unix=event,
        mark_acquired_unix=event + 0.02,
        source_hashes={"mark": "a" * 64},
        receipt_path=tmp_path / "receipts.json",
        source_observations={"mark": SimpleNamespace(payload=mark)},
    )
    calls = []

    class Transport:
        venue_instrument_id = scope.native_id

        def get_json(self, path, query):
            calls.append(query)
            url = f"https://{CANONICAL_HOST}{path}?" + urlencode(query)
            assert assert_url_allowed_v1(url, venue_instrument_id=scope.native_id) == []
            assert assert_url_allowed_v1(
                url.replace("USDC-USDT", "BTC-USDT"), venue_instrument_id=scope.native_id
            )
            payload = {
                "code": "0",
                "data": [{"instId": "USDC-USDT", "ts": str(int(event * 1000)), "idxPx": "1.04"}],
            }
            return SimpleNamespace(
                body=json.dumps(payload).encode(), payload=payload, status=200, path=path, url=url
            )

    args = dict(transport=Transport(), clock=lambda: event + 0.10)
    assert (
        observe_ranked_entry_fx_v1(assignment, market, {"decision_outcome": "hold"}, **args) is None
    )
    assert not calls
    cycle = dict(decision_id="signal", decision_outcome=decision)
    valuation = observe_ranked_entry_fx_v1(assignment, market, cycle, **args)
    assert calls == [{"instId": "USDC-USDT"}]
    assert valuation["status"] == "OBSERVED"
    assert (
        valuation["decision_id"] == cycle["decision_id"] and valuation["lane_id"] == scope.lane_id
    )
    assert Decimal(valuation["mark_usdc_per_base"]) == Decimal("2.5")
    assert Decimal(valuation["mark_usdt_per_base"]) == Decimal("2.6")
    assert Decimal(valuation["minimum_mark_notional_usdc"]) == Decimal("5")
    assert (
        json.loads((tmp_path / "entry-fx-receipt.json").read_bytes())["body_sha256"]
        == valuation["original_fx_sha256"]
    )
    market.receipt_path = tmp_path / "late" / "receipts.json"
    late = observe_ranked_entry_fx_v1(
        assignment, market, cycle, transport=Transport(), clock=lambda: event + 60
    )
    assert late["status"] == "UNAVAILABLE" and "mark_usdc_per_base" not in late
    market.receipt_path = tmp_path / "renewed" / "receipts.json"
    from copy import copy

    admitted = copy(assignment)
    admitted.instrument = copy(assignment.instrument)
    admitted.instrument.contract_value = "20"
    admitted.selection = SimpleNamespace(integrity_digest="e" * 64)
    admitted.require_current_v1 = lambda now: None
    renewed = observe_ranked_entry_fx_v1(assignment, market, cycle, admission=admitted, **args)
    assert renewed["entry_selection_digest"] == admitted.selection.integrity_digest
    assert renewed["n5_selection_digest"] == assignment.selection.integrity_digest
    assert Decimal(renewed["minimum_mark_notional_usdc"]) == Decimal("10")
    market.receipt_path = tmp_path / "unknown-unit" / "receipts.json"
    del admitted.instrument.contract_value_currency
    unavailable = observe_ranked_entry_fx_v1(assignment, market, cycle, admission=admitted, **args)
    assert (
        unavailable["status"] == "UNAVAILABLE" and "minimum_mark_notional_usdc" not in unavailable
    )
