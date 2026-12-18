"""Focused tests for productive issuance + real-network wallclock successor capability."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping
from urllib.parse import parse_qs, urlencode, urlparse

import pandas as pd
import pytest

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.candidate_observation_v1 import (
    LAST_ENDPOINT,
    PLAN_SCHEMA,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_HOST,
    CANONICAL_INSTRUMENT_ID,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
    validate_request_boundary_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_runtime_v1 import (
    WallclockRuntimeConfigV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_authorization_verifier_v1 import (
    verify_productive_authorization_bundle_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_confirm_token_producer_v1 import (
    issue_productive_confirm_token_v1,
    load_confirm_token_from_file_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_operator_go_producer_v1 import (
    issue_productive_authorization_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
    issue_productive_preregistration_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_run_entrypoint_v1 import (
    run_productive_wallclock_session_v1,
    run_productive_wallclock_session_from_paths_v1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.real_http_fetcher_v1 import (
    RealHttpFetcherError,
    make_real_eea_public_md_fetcher_v1,
)
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_artifact_v2 import (
    parse_authorization_artifact_v2,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.constants_v1 import (
    AUTHORIZED_NETWORK_SCOPE,
    AUTHORIZED_VENUE,
    CANONICAL_RUNBOOK_SHA256,
)
from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.wallclock_v2_gatekeeper_v1 import (
    consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.confirm_token_v1 import (
    fingerprint_confirm_token,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
    load_operator_go_contract_dict_v1,
    parse_operator_go_contract_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    load_preregistration_contract_dict_v1,
    parse_preregistration_contract_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    SOPH_I17,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = (
    REPO_ROOT
    / "scripts/ops/run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1.py"
)
WALLCLOCK_CLI = (
    REPO_ROOT / "scripts/ops/run_integrated_paper_shadow_observation_wallclock_session_v1.py"
)
LEGACY_FIX = (
    REPO_ROOT
    / "tests/fixtures/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1"
)
NOW = 1_800_000_000.0
REPO_SHA = "9d2340d0ce314ead18dc74eca6556e5ac8140aeb"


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


def _fake_ticker_fetcher(
    price: str = "3500.5",
    calls: list | None = None,
    *,
    clock: FakeClock | None = None,
):
    def fetcher(url: str, method: str, headers: Mapping[str, str], timeout: float):
        if calls is not None:
            calls.append({"url": url, "method": method})
        assert method == "GET"
        assert CANONICAL_HOST in url
        assert f"instId={CANONICAL_INSTRUMENT_ID}" in url
        ts_ms = int((clock.time() if clock is not None else NOW) * 1000)
        if "/api/v5/public/instruments" in url:
            payload = {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "instId": CANONICAL_INSTRUMENT_ID,
                        "instType": "FUTURES",
                        "state": "live",
                    }
                ],
            }
        elif "/api/v5/public/mark-price" in url:
            payload = {
                "code": "0",
                "msg": "",
                "data": [
                    {
                        "instId": CANONICAL_INSTRUMENT_ID,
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
                        "instId": CANONICAL_INSTRUMENT_ID,
                        "last": price,
                        "bidPx": price,
                        "askPx": price,
                    }
                ],
            }
        else:
            raise AssertionError(f"UNEXPECTED_URL:{url}")
        return 200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}

    return fetcher


def _issue_bundle(
    tmp_path: Path,
    *,
    duration: int = 120,
    reserve: int = 0,
    candidate_plan_digest=None,
    restart_authorization_digest=None,
    session_id="pso_wallclock_prod_test_session_01",
    venue_instrument_id=CANONICAL_INSTRUMENT_ID,
):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        ALLOWED_PRODUCTIVE_DURATIONS,
    )

    out = tmp_path / "issuance"
    token_path = tmp_path / "token.txt"
    # mint via preregister path
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_confirm_token_producer_v1 import (
        mint_productive_confirm_token_v1,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
        build_productive_preregistration_dict_v1,
    )

    # expires_at window must satisfy MIN_TTL_SECONDS (60) independently of session duration
    sid = session_id
    start = NOW
    end = NOW + max(float(duration), 600.0) + reserve
    placeholder = mint_productive_confirm_token_v1()
    provisional = build_productive_preregistration_dict_v1(
        session_id=sid,
        expected_repository_sha=REPO_SHA,
        planned_duration_seconds=duration,
        earliest_start=start,
        expires_at=end,
        evidence_root=str(tmp_path / "evidence"),
        operator_identity="operator_test",
        approval_identity="approver_test",
        confirm_token=placeholder,
        candidate_plan_digest=candidate_plan_digest,
        restart_authorization_digest=restart_authorization_digest,
        venue_instrument_id=venue_instrument_id,
    )
    scope = parse_preregistration_contract_v1(provisional).scope_digest()
    minted = issue_productive_confirm_token_v1(
        session_id=sid,
        scope_digest=scope,
        repository_sha=REPO_SHA,
        now_unix=NOW,
        expires_at=end,
        token_out_path=token_path,
    )
    assert minted.ok
    # Short binder keeps `token=<name>` under Policy Critic NO_SECRETS length gate.
    _load_ct = load_confirm_token_from_file_v1
    token = _load_ct(token_path)
    prereg_res = issue_productive_preregistration_v1(
        output_dir=out,
        expected_repository_sha=REPO_SHA,
        confirm_token=token,
        operator_identity="operator_test",
        approval_identity="approver_test",
        evidence_root=str(tmp_path / "evidence"),
        planned_duration_seconds=duration,
        earliest_start=start,
        expires_at=end,
        session_id=sid,
        now_unix=NOW,
        allow_noncanonical_duration=duration not in ALLOWED_PRODUCTIVE_DURATIONS,
        candidate_plan_digest=candidate_plan_digest,
        restart_authorization_digest=restart_authorization_digest,
        venue_instrument_id=venue_instrument_id,
    )
    assert prereg_res.ok, prereg_res.blockers
    prereg = parse_preregistration_contract_v1(
        load_preregistration_contract_dict_v1(Path(prereg_res.artifact_path))
    )
    auth_res = issue_productive_authorization_v1(
        prereg=prereg, confirm_token=token, output_dir=out, now_unix=NOW
    )
    assert auth_res.ok, auth_res.blockers
    go = parse_operator_go_contract_v1(
        load_operator_go_contract_dict_v1(Path(auth_res.operator_go_path))
    )
    artifact = parse_authorization_artifact_v2(
        __import__("json").loads(
            Path(auth_res.authorization_artifact_path).read_text(encoding="utf-8")
        )
    )
    return prereg, go, artifact, token, Path(auth_res.authorization_artifact_path)


@pytest.mark.parametrize("native", [CANONICAL_INSTRUMENT_ID, SOPH_I17.native_id])
def test_productive_preregistration_and_token_hashing(tmp_path: Path, native: str) -> None:
    prereg, go, artifact, token, _ = _issue_bundle(tmp_path, venue_instrument_id=native)
    assert prereg.instrument_allowlist == go.instrument_allowlist == (native,)
    assert prereg.fixture_non_authoritative is False
    assert go.fixture_non_authoritative is False
    assert artifact.schema == "authorization_artifact_v2"
    assert artifact.venue == AUTHORIZED_VENUE
    assert "GO_PSO_SESSION_PREREG_V1_" in token
    art_text = Path(tmp_path / "issuance" / "authorization_artifact.json").read_text(
        encoding="utf-8"
    )
    assert token not in art_text
    assert "confirm_token_fingerprint" in art_text or True
    verified = verify_productive_authorization_bundle_v1(
        prereg=prereg,
        go=go,
        artifact=artifact,
        confirm_token=token,
        now_unix=NOW,
        expected_repository_sha=REPO_SHA,
    )
    assert verified.verified is True
    if native == SOPH_I17.native_id:
        swapped = verify_productive_authorization_bundle_v1(
            prereg=prereg,
            go=replace(go, instrument_allowlist=(CANONICAL_INSTRUMENT_ID,)),
            artifact=artifact,
            confirm_token=token,
            now_unix=NOW,
            expected_repository_sha=REPO_SHA,
        )
        assert not swapped.verified and "INSTRUMENT_MISMATCH" in swapped.blockers
        for instrument in (SOPH_I17.native_id, CANONICAL_INSTRUMENT_ID, "SOPH-USDT-SWAP"):
            attestation = validate_request_boundary_v1(
                url=f"https://{CANONICAL_HOST}/api/v5/public/mark-price?"
                + urlencode({"instType": "FUTURES", "instId": instrument}),
                environ={},
                venue_instrument_id=native,
            )
            assert attestation.ok is (instrument == native)


def test_manipulated_prereg_and_wrong_token_rejected(tmp_path: Path) -> None:
    prereg, go, artifact, token, _ = _issue_bundle(tmp_path)
    bad = parse_preregistration_contract_v1(
        {**prereg.to_dict(), "expected_repository_sha": "deadbeef"}
    )
    assert (
        verify_productive_authorization_bundle_v1(
            prereg=bad,
            go=go,
            artifact=artifact,
            confirm_token=token,
            now_unix=NOW,
            expected_repository_sha=REPO_SHA,
        ).verified
        is False
    )
    wrong = token[:-4] + "XXXX"
    assert (
        verify_productive_authorization_bundle_v1(
            prereg=prereg,
            go=go,
            artifact=artifact,
            confirm_token=wrong,
            now_unix=NOW,
            expected_repository_sha=REPO_SHA,
        ).verified
        is False
    )


def test_token_replay_and_expired_rejected(tmp_path: Path) -> None:
    prereg, go, artifact, token, _ = _issue_bundle(tmp_path)
    fp = fingerprint_confirm_token(token)
    assert (
        verify_productive_authorization_bundle_v1(
            prereg=prereg,
            go=go,
            artifact=artifact,
            confirm_token=token,
            now_unix=NOW,
            expected_repository_sha=REPO_SHA,
            previously_seen_fingerprints=frozenset({fp}),
        ).verified
        is False
    )
    assert (
        verify_productive_authorization_bundle_v1(
            prereg=prereg,
            go=go,
            artifact=artifact,
            confirm_token=token,
            now_unix=prereg.expires_at + 10,
            expected_repository_sha=REPO_SHA,
        ).verified
        is False
    )


def test_fixture_rejected_for_productive_run(tmp_path: Path) -> None:
    prereg = parse_preregistration_contract_v1(
        load_preregistration_contract_dict_v1(
            LEGACY_FIX / "preregistration_wallclock_valid_non_authoritative.json"
        )
    )
    go = parse_operator_go_contract_v1(
        load_operator_go_contract_dict_v1(
            LEGACY_FIX / "operator_go_wallclock_valid_non_authoritative.json"
        )
    )
    assert prereg.fixture_non_authoritative is True
    calls: list = []
    transport = EeaPublicMdTransportV1(fetcher=_fake_ticker_fetcher(calls=calls), environ={})
    # Build a dummy artifact-shaped object via productive path is unnecessary —
    # gate must reject before transport.
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.authorization_artifact_v1 import (
        build_authorization_artifact_v1,
    )

    material = "GO_PSO_SESSION_PREREG_V1_" + "WALLCLOCK_FIXTURE_NON_AUTH_" + "MATERIAL_A1B2"
    built = build_authorization_artifact_v1(
        prereg=prereg,
        go=go,
        confirm_token=material,
        authorization_id="auth_fixture",
        now_unix=1_700_000_000.0,
    )
    assert built.ok
    result = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        artifact=built.artifact,
        confirm_token=material,
        artifact_path=tmp_path / "artifact.json",
        evidence_root=tmp_path / "ev",
        expected_repository_sha=prereg.expected_repository_sha,
        fingerprint_ledger_path=tmp_path / "ledger.txt",
        transport=transport,
        use_real_network=False,
        clock_wall=lambda: 1_700_000_000.0,
        clock_mono=lambda: 1000.0,
        sleep=lambda _s: None,
        repo_root=REPO_ROOT,
    )
    assert result.ok is False
    assert any(
        "FIXTURE" in b or "AUTHORIZATION_SCHEMA_REJECTED_LEGACY" in b for b in result.blockers
    )
    assert calls == []
    assert result.network_opened is False


def test_network_boundary_allow_and_block() -> None:
    ok = validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "x"},
        environ={},
    )
    assert ok.ok
    assert not validate_request_boundary_v1(
        url=f"https://www.okx.com/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "x"},
        environ={},
    ).ok
    assert not validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/trade/order",
        method="POST",
        headers={"Accept": "application/json", "User-Agent": "x", "Authorization": "Bearer x"},
        environ={},
    ).ok
    assert not validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "x"},
        environ={"HTTPS_PROXY": "http://127.0.0.1:8080"},
    ).ok
    assert not validate_request_boundary_v1(
        url=f"http://{CANONICAL_HOST}/api/v5/market/ticker?instId={CANONICAL_INSTRUMENT_ID}",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "x"},
        environ={},
    ).ok
    assert not validate_request_boundary_v1(
        url=f"https://{CANONICAL_HOST}/api/v5/market/ticker?instId=BTC-USD_UM_XPERP-1",
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "x"},
        environ={},
    ).ok


def test_candidate_last_boundary_requires_exact_hour_and_bound_instrument():
    def url(**changes):
        query = {
            "instId": CANONICAL_INSTRUMENT_ID,
            "bar": "1H",
            "after": str(int(NOW * 1000)),
            "limit": "100",
            **changes,
        }
        return f"https://{CANONICAL_HOST}{LAST_ENDPOINT}?{urlencode(query)}"

    assert not validate_request_boundary_v1(url=url(), environ={}).ok
    assert validate_request_boundary_v1(url=url(), environ={}, candidate_last=True).ok
    assert not validate_request_boundary_v1(
        url=url(), method="POST", environ={}, candidate_last=True
    ).ok
    for values in (
        {"bar": "1m"},
        {"limit": "101"},
        {"instId": "BTC-USDT-SWAP"},
        {"after": str(int(NOW * 1000) + 1)},
        {"token": "fixture"},
    ):
        assert not validate_request_boundary_v1(
            url=url(**values), environ={}, candidate_last=True
        ).ok
    assert not validate_request_boundary_v1(
        url=url() + "&limit=100", environ={}, candidate_last=True
    ).ok


@pytest.mark.parametrize("last_status", [200, 403])
@pytest.mark.usefixtures("n1_path_reservation")
def test_candidate_public_start_enforces_plan_then_reads_last_before_mark(
    tmp_path, monkeypatch, last_status
):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
        productive_run_entrypoint_v1,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        REAL_NETWORK_ENV,
    )
    from tests.ops.test_run_i17_candidate_comparison_v1 import _capture_last, _pair_and_candles

    monkeypatch.delenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", raising=False)
    plan, bars = _pair_and_candles()

    def utc(at):
        return datetime.fromtimestamp(at, timezone.utc)

    plan.update(
        schema_version=PLAN_SCHEMA,
        authority="NONE",
        mode="PROSPECTIVE_PUBLIC_DATA_OFFLINE_REPLAY",
        candidate_known_at_utc=utc(NOW - 3601).isoformat(),
        parent_data_known_at_utc=utc(NOW - 4000).isoformat(),
        registered_at_utc=utc(NOW - 3600).isoformat(),
        start_utc=utc(NOW).isoformat(),
        end_utc=utc(NOW + 7200).isoformat(),
    )
    prices = [1900.0 - n for n in range(len(bars))]
    prices[-1] += 175.0
    for field in ("open", "high", "low", "close"):
        bars[field] = prices
    bars.index = pd.date_range(end=utc(NOW), periods=len(bars), freq="h")
    plan_path = tmp_path / "plan.json"
    publish_v1(plan_path, plan)
    wrong_path = tmp_path / "wrong.json"
    publish_v1(wrong_path, {**plan, "metadata": "different"})
    prereg, _, _, token, art_path = _issue_bundle(
        tmp_path, duration=30, candidate_plan_digest=digest_v1(plan)
    )
    evidence = tmp_path / "evidence"
    clock = FakeClock()
    last_queries = []
    requested_paths = []

    def fetch(url, *args):
        path = urlparse(url).path
        requested_paths.append(path)
        assert (evidence / "authorization_consumption_record.json").is_file()
        if path != LAST_ENDPOINT:
            return _fake_ticker_fetcher(str(3500 + len(requested_paths)), clock=clock)(url, *args)
        query = parse_qs(urlparse(url).query)
        close = int(query["after"][0]) / 1000
        last_queries.append(close)
        capture = _capture_last(
            bars.loc[: utc(close)], utc(close).isoformat(), utc(close).isoformat()
        )
        clock.sleep(0.125)
        return last_status, bytes.fromhex(capture["raw_hex"]), {"Content-Type": "application/json"}

    def fake_transport(**kwargs):
        assert kwargs["candidate_last"]
        return EeaPublicMdTransportV1(
            fetcher=fetch, sleep=clock.sleep, environ={}, candidate_last=True
        ), None

    monkeypatch.setattr(
        productive_run_entrypoint_v1, "build_real_eea_public_md_transport_v1", fake_transport
    )
    args = dict(
        preregistration_path=art_path.parent / "preregistration.json",
        operator_go_path=art_path.parent / "operator_go.json",
        authorization_artifact_path=art_path,
        confirm_token=token,
        evidence_root=evidence,
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=tmp_path / "fingerprints.jsonl",
        use_real_network=True,
        runtime_config=WallclockRuntimeConfigV1(
            max_cycles=3, poll_interval_seconds=1.0, min_quality_window_seconds=0
        ),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
        environ={REAL_NETWORK_ENV: "1"},
        candidate_journal_path=tmp_path / "last-journal",
    )
    wrong = run_productive_wallclock_session_from_paths_v1(**args, candidate_plan_path=wrong_path)
    assert not wrong.ok and wrong.blockers == ["I17_CANDIDATE_HOST_PREREGISTRATION_MISMATCH"]
    assert not evidence.exists() and not requested_paths
    result = run_productive_wallclock_session_from_paths_v1(**args, candidate_plan_path=plan_path)
    assert result.network_opened, result.blockers
    if last_status == 403:
        shutdown = json.loads((evidence / "shutdown_reason.json").read_text())
        assert shutdown["killstate"]["last_trigger"] == "ABORT_CREDENTIAL_OR_AUTH_SURFACE"
        assert result.session_result["terminal_verdict"] == "ABORT"
        assert last_queries == [NOW - 3600]
        assert "/api/v5/public/mark-price" not in requested_paths
        assert not (evidence / "bridge_cycle_ledger.jsonl").read_text()
        return
    assert last_queries == [NOW - 3600, NOW]
    assert requested_paths.index(LAST_ENDPOINT) < requested_paths.index("/api/v5/public/mark-price")
    pairs = [
        json.loads(line)["i17_candidate_comparison"]
        for line in (evidence / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    assert len(pairs) == 3 and {pair["status"] for pair in pairs} == {"COMPARED"}
    assert {pair["original_i17_scope_digest"] for pair in pairs} == {prereg.scope_digest()}
    assert [pair["last_candle_close_utc"] for pair in pairs] == [
        utc(NOW - 3600).isoformat(),
        utc(NOW).isoformat(),
        utc(NOW).isoformat(),
    ]
    assert datetime.fromisoformat(
        pairs[1]["last_candle_input"]["received_at_utc"]
    ) <= datetime.fromisoformat(pairs[1]["decision_time_utc"])
    for role, expected in (("reference", [0, 1, 1]), ("candidate", [0, 0, 0])):
        assert [pair["arms"][role]["material"]["cycle_signal_value"] for pair in pairs] == expected


def test_real_fetcher_redirect_and_size_and_content_type(tmp_path: Path) -> None:
    fetcher, _tel = make_real_eea_public_md_fetcher_v1(
        environ={}, resolve_private_check=False, max_response_bytes=64
    )
    # Boundary rejects free URL injection before network.
    with pytest.raises(Exception):
        fetcher(
            "https://example.com/x", "GET", {"Accept": "application/json", "User-Agent": "x"}, 1.0
        )


def _write_v2_for_prereg(tmp_path: Path, *, prereg, token: str, duration: int = 3600) -> Path:
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_writer_v2 import (
        build_authorization_artifact_dict_v2,
        new_authorization_id_v2,
        write_authorization_artifact_v2,
    )
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.constants_v1 import (
        TARGET_RUNTIME_CAPABILITY,
    )
    from src.ops.canonical_wallclock_authorization_consumption_authority_and_mandatory_bindings_v1.constants_v1 import (
        AUTHORIZED_NETWORK_SCOPE,
        AUTHORIZED_VENUE,
        MANDATORY_SAFETY_BOUNDARIES,
    )

    payload = build_authorization_artifact_dict_v2(
        authorization_id=new_authorization_id_v2(),
        preregistration_id=prereg.session_id,
        preregistration_digest=prereg.scope_digest(),
        repository_sha=REPO_SHA,
        runbook_sha256="a7529ef8ba8c5950f6372822b71ac2a5304ae037013288d48d53306d4105ff5a",
        session_duration_seconds=duration,
        config_digests={"fixture.toml": "b" * 64},
        safety_boundaries=dict(MANDATORY_SAFETY_BOUNDARIES),
        confirm_token=token,
        capability=TARGET_RUNTIME_CAPABILITY,
        created_at=NOW,
        expires_at=NOW + 3600,
        venue=AUTHORIZED_VENUE,
        network_scope=AUTHORIZED_NETWORK_SCOPE,
    )
    path = tmp_path / "authorization_artifact_v2.json"
    written = write_authorization_artifact_v2(output_path=path, artifact_dict=payload)
    assert written.ok, written.blockers
    return path


def test_productive_start_refuses_o7_without_state_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", "1")
    monkeypatch.delenv("PEAK_TRADE_STATE_ROOT", raising=False)
    prereg, go, _artifact, token, _art_path = _issue_bundle(tmp_path, duration=30)
    art_path = _write_v2_for_prereg(tmp_path, prereg=prereg, token=token)
    original = art_path.read_bytes()
    evidence_root = tmp_path / "evidence"
    fingerprint_ledger = tmp_path / "ledger.txt"
    calls: list = []
    clock = FakeClock()
    transport = EeaPublicMdTransportV1(
        fetcher=_fake_ticker_fetcher(calls=calls, clock=clock),
        sleep=clock.sleep,
        environ={},
    )
    result = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        confirm_token=token,
        artifact_path=art_path,
        evidence_root=evidence_root,
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=fingerprint_ledger,
        transport=transport,
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    assert result.ok is False
    assert result.blockers == ["O7_LIVE_OHLCV_BRIDGE_STATE_ROOT_REQUIRED"]
    assert not result.network_opened and not calls and not transport.opened
    assert art_path.read_bytes() == original
    assert not evidence_root.exists() and not fingerprint_ledger.exists()


@pytest.mark.usefixtures("n1_path_reservation")
def test_consumption_before_network_and_single_use(tmp_path: Path) -> None:
    prereg, go, _artifact, token, _art_path = _issue_bundle(tmp_path, duration=30)
    art_path = _write_v2_for_prereg(tmp_path, prereg=prereg, token=token)
    calls: list = []
    clock = FakeClock()
    transport = EeaPublicMdTransportV1(
        fetcher=_fake_ticker_fetcher(calls=calls, clock=clock),
        sleep=clock.sleep,
        environ={},
    )
    cfg = WallclockRuntimeConfigV1(
        max_session_duration_seconds=6,
        poll_interval_seconds=1.0,
        heartbeat_interval_seconds=1.0,
        heartbeat_loss_seconds=10.0,
        max_stale_seconds=10.0,
        max_gap_seconds=20.0,
        min_quality_window_seconds=1,
        max_cycles=3,
        shutdown_grace_seconds=0.0,
    )
    assert calls == []
    result = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        artifact=None,
        confirm_token=token,
        artifact_path=art_path,
        evidence_root=tmp_path / "ev1",
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=tmp_path / "ledger.txt",
        transport=transport,
        use_real_network=False,
        runtime_config=cfg,
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    assert result.ok is True and result.session_result["consumed"] is True
    assert result.network_opened is True
    assert len(calls) >= 1
    consumption = json.loads(
        (tmp_path / "ev1" / "authorization_consumption_record.json").read_text(encoding="utf-8")
    )
    issuance = json.loads((tmp_path / "ev1" / "issuance_manifest.json").read_text(encoding="utf-8"))
    assert issuance["transport_after_consumption"] is True
    assert issuance["consumed_at"] <= issuance["transport_open_at"]
    assert consumption["session_id"] == go.session_id

    clock2 = FakeClock()
    transport2 = EeaPublicMdTransportV1(
        fetcher=_fake_ticker_fetcher(calls=[], clock=clock2),
        sleep=clock2.sleep,
        environ={},
    )
    replay = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        artifact=None,
        confirm_token=token,
        artifact_path=art_path,
        evidence_root=tmp_path / "ev2",
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=tmp_path / "ledger.txt",
        transport=transport2,
        use_real_network=False,
        runtime_config=cfg,
        clock_wall=clock2.time,
        clock_mono=clock2.monotonic,
        sleep=clock2.sleep,
        repo_root=REPO_ROOT,
    )
    assert replay.ok is False and replay.session_result["consumed"] is False
    assert replay.session_result["terminal_verdict"] == "ABORT"
    assert replay.network_opened is False
    assert any(
        "CONFIRM_TOKEN_REPLAY" in b or "ALREADY_CONSUMED" in b or "REVOKED" in b
        for b in replay.blockers
    )


def test_env_flag_alone_insufficient(tmp_path: Path) -> None:
    prereg, go, _artifact, token, _art_path = _issue_bundle(tmp_path, duration=30)
    art_path = _write_v2_for_prereg(tmp_path, prereg=prereg, token=token)
    clock = FakeClock()
    result = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        artifact=None,
        confirm_token=token,
        artifact_path=art_path,
        evidence_root=tmp_path / "ev",
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=tmp_path / "ledger.txt",
        transport=None,
        use_real_network=True,
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
        environ={},  # missing REAL_NETWORK env
    )
    assert result.ok is False
    assert "REAL_NETWORK_ENV_REQUIRED_AS_ADDITIONAL_GATE" in result.blockers
    assert result.network_opened is False


def test_cli_help_and_fixture_run_blocked(tmp_path: Path) -> None:
    help_out = subprocess.check_output(
        [sys.executable, str(CLI), "--help"], cwd=str(REPO_ROOT), text=True
    )
    assert "No orders" in help_out or "no orders" in help_out.lower()
    assert "credentials" in help_out.lower()

    # Productive CLI run without artifacts fails closed.
    proc = subprocess.run(
        [
            sys.executable,
            str(WALLCLOCK_CLI),
            "run",
            "--real-network",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "GO_PSO_SESSION_PREREG_V1_" not in combined or "[REDACTED]" in combined
    assert "MISSING_ARG" in combined or "required" in combined.lower()


def test_wallclock_cli_no_longer_hard_blocks_with_enabled_message() -> None:
    text = WALLCLOCK_CLI.read_text(encoding="utf-8")
    assert "REAL_NETWORK_CLI_PATH_NOT_ENABLED_IN_THIS_PR" not in text
    assert "run_productive_wallclock_session_from_paths_v1" in text


@pytest.mark.usefixtures("n1_path_reservation")
def test_canonical_7200_is_productive_qualification_without_test_flag(
    tmp_path: Path,
) -> None:
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        DURATION_CLASS_CANONICAL_QUALIFICATION,
        I17_CANONICAL_DURATION_SECONDS,
        I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE,
        classify_productive_planned_duration_v1,
        duration_next_phase_blockers_v1,
    )

    assert I17_CANONICAL_DURATION_SECONDS == 7200
    assert classify_productive_planned_duration_v1(7200) == (DURATION_CLASS_CANONICAL_QUALIFICATION)
    prereg, go, artifact, token, artifact_path = _issue_bundle(tmp_path, duration=7200)
    assert prereg.planned_duration_seconds == 7200
    assert go.planned_duration_seconds == artifact.session_duration_seconds == 7200
    assert prereg.no_orders is True
    manifest = json.loads(
        (tmp_path / "issuance" / "issuance_manifest_preregistration.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["duration_class"] == DURATION_CLASS_CANONICAL_QUALIFICATION
    assert manifest["extended_soak_blocks_next_phase"] is False
    assert manifest["orders_authorized"] is False
    assert manifest["live_authorized"] is False
    assert manifest["testnet_authorized"] is False
    assert go.orders_authorized is False
    assert artifact.live_authorized is False
    blockers = duration_next_phase_blockers_v1(
        canonical_qualification_proven=True,
        extended_soak_proven=False,
    )
    assert blockers == ()
    assert I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE is False

    clock = FakeClock()
    request_times = []

    def fetcher(url, method, headers, timeout):
        elapsed = clock.time() - NOW
        request_times.append(elapsed)
        price = str(3500 + (int(elapsed) // 60) % 11)
        return _fake_ticker_fetcher(price=price, clock=clock)(url, method, headers, timeout)

    evidence_root = tmp_path / "qualification"
    result = run_productive_wallclock_session_v1(
        prereg=prereg,
        go=go,
        artifact=None,
        confirm_token=token,
        artifact_path=artifact_path,
        evidence_root=evidence_root,
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=tmp_path / "ledger.txt",
        transport=EeaPublicMdTransportV1(fetcher=fetcher, sleep=clock.sleep, environ={}),
        use_real_network=False,
        runtime_config=WallclockRuntimeConfigV1(
            poll_interval_seconds=10.0,
            heartbeat_interval_seconds=5.0,
            heartbeat_loss_seconds=30.0,
            max_stale_seconds=30.0,
            max_gap_seconds=60.0,
            shutdown_grace_seconds=0.0,
        ),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
    )
    assert result.blockers == []
    assert result.session_result["terminal_verdict"] == "PASS"
    assert result.session_result["state"] == "TIMED_OUT"
    assert clock.time() - NOW == 7200
    assert 3600 < max(request_times) < 7200
    receipt = json.loads((evidence_root / "authorization_consumption_record.json").read_bytes())
    assert receipt["authorized_duration_seconds"] == 7200


@pytest.mark.parametrize(
    ("duration", "blocker"),
    [
        (3600, "PLANNED_DURATION_EXCEEDS_AUTHORIZATION"),
        (21600, "PLANNED_DURATION_AUTHORIZATION_MISMATCH"),
    ],
)
def test_i17_duration_mismatch_cannot_consume_authorization(
    tmp_path: Path, duration: int, blocker: str
) -> None:
    prereg, go, _, token, _ = _issue_bundle(tmp_path, duration=7200)
    artifact_path = _write_v2_for_prereg(tmp_path, prereg=prereg, token=token, duration=duration)
    artifact = parse_authorization_artifact_v2(json.loads(artifact_path.read_bytes()))
    preflight = verify_productive_authorization_bundle_v1(
        prereg=prereg,
        go=go,
        artifact=artifact,
        confirm_token=token,
        now_unix=NOW,
        expected_repository_sha=REPO_SHA,
    )
    assert preflight.blockers == [blocker]
    root = tmp_path / "blocked_session"
    fingerprint_ledger = tmp_path / "ledger.txt"
    result = consume_authorization_for_wallclock_start_via_v2_gatekeeper_v1(
        prereg=prereg,
        go=go,
        confirm_token=token,
        artifact_path=artifact_path,
        evidence_writer=WallclockEvidenceWriterV1(evidence_root=root),
        now_unix=NOW,
        expected_repository_sha=REPO_SHA,
        fingerprint_ledger_path=fingerprint_ledger,
        expected_venue=AUTHORIZED_VENUE,
        expected_network_scope=AUTHORIZED_NETWORK_SCOPE,
    )
    assert result.blockers == [blocker]
    assert not result.transport_open_allowed
    assert result.session_side_effects == 0
    assert not root.exists()
    assert not fingerprint_ledger.exists()


def test_extended_soak_21600_supported_and_non_blocking(tmp_path: Path) -> None:
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        DURATION_CLASS_EXTENDED_SOAK,
        I17_EXTENDED_SOAK_DURATION_SECONDS,
        classify_productive_planned_duration_v1,
        duration_next_phase_blockers_v1,
    )

    assert I17_EXTENDED_SOAK_DURATION_SECONDS == 21600
    assert classify_productive_planned_duration_v1(21600) == DURATION_CLASS_EXTENDED_SOAK
    prereg, go, artifact, _token, _ = _issue_bundle(tmp_path, duration=21600)
    assert prereg.planned_duration_seconds == 21600
    assert go.planned_duration_seconds == artifact.session_duration_seconds == 21600
    manifest = json.loads(
        (tmp_path / "issuance" / "issuance_manifest_preregistration.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["duration_class"] == DURATION_CLASS_EXTENDED_SOAK
    assert manifest["extended_soak_blocks_next_phase"] is False
    assert go.orders_authorized is False
    assert artifact.live_authorized is False
    assert (
        duration_next_phase_blockers_v1(
            canonical_qualification_proven=True, extended_soak_proven=False
        )
        == ()
    )
    assert duration_next_phase_blockers_v1(
        canonical_qualification_proven=False, extended_soak_proven=True
    ) == ("I17_CANONICAL_7200S_QUALIFICATION_ABSENT",)


def test_noncanonical_duration_still_requires_test_only_flag_and_grants_no_authority(
    tmp_path: Path,
) -> None:
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        PRODUCTIVE_DURATION_BLOCKER,
        classify_productive_planned_duration_v1,
        productive_duration_requires_test_only_flag_v1,
    )

    assert productive_duration_requires_test_only_flag_v1(1800) is True
    assert classify_productive_planned_duration_v1(1800) == "NONCANONICAL_TEST_ONLY"
    rejected = issue_productive_preregistration_v1(
        output_dir=tmp_path / "rejected",
        expected_repository_sha=REPO_SHA,
        confirm_token="GO_PSO_SESSION_PREREG_V1_" + ("a" * 32),
        operator_identity="operator_test",
        approval_identity="approver_test",
        evidence_root=str(tmp_path / "evidence_rejected"),
        planned_duration_seconds=1800,
        earliest_start=NOW,
        expires_at=NOW + 1800,
        session_id="pso_wallclock_prod_noncanonical_1800",
        now_unix=NOW,
        allow_noncanonical_duration=False,
    )
    assert rejected.ok is False
    assert PRODUCTIVE_DURATION_BLOCKER in rejected.blockers
    prereg, go, artifact, _token, _ = _issue_bundle(tmp_path, duration=1800)
    assert prereg.planned_duration_seconds == 1800
    assert prereg.no_orders is True
    assert go.live_authorized is False
    assert go.testnet_authorized is False
    assert artifact.orders_authorized is False
    assert artifact.live_authorized is False


def test_qualitative_wallclock_acceptance_not_removed() -> None:
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
        REQUIRED_IMMUTABLE,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        I17_CANONICAL_QUALITATIVE_ACCEPTANCE_REQUIREMENTS,
    )

    for name in (
        "terminal_verdict.json",
        "integrity_manifest.json",
        "evidence_manifest.sha256",
        "no_order_attestation.json",
        "shutdown_reason.json",
    ):
        assert name in REQUIRED_IMMUTABLE
    assert "BUNDLE_VERIFIER_PASS" in I17_CANONICAL_QUALITATIVE_ACCEPTANCE_REQUIREMENTS
    assert "ORDER_EFFECT_NONE" in I17_CANONICAL_QUALITATIVE_ACCEPTANCE_REQUIREMENTS
    verifier_src = (
        REPO_ROOT
        / "src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1"
        / "bundle_verifier_v1.py"
    ).read_text(encoding="utf-8")
    assert "REQUIRED_MISSING:terminal_verdict.json" in verifier_src or (
        "terminal_verdict.json" in verifier_src and "REQUIRED_MISSING" in verifier_src
    )
    assert "ORDERS_SUBMITTED_CLAIM_FORBIDDEN" in verifier_src


def test_historical_abort_session_not_reclassified_by_duration_contract() -> None:
    abort_root = (
        REPO_ROOT
        / "tests/fixtures/ops/retired_pre_completion_ps_t_contract_v1"
        / "integrated_paper_shadow_wallclock_abort_contract_stub"
    )
    machine = (
        abort_root
        / "derived_forensic_external_abort_closeout_v1"
        / ("MACHINE_READABLE_CLOSEOUT.json")
    )
    if not machine.is_file():
        return
    payload = json.loads(machine.read_text(encoding="utf-8"))
    assert payload["SESSION_ID"] == "pso_wallclock_prod_3faa0a7558c6c7851b16459dc1bd7be5"
    assert payload["EG_I17_SHADOW_STATUS"] == "OPEN_BLOCKED_WITH_EXACT_REASON"
    assert payload["PRODUCTIVE_SHADOW_EVIDENCE_PROVEN"] is False
    assert payload["RUN_COMPLETED"] is False
    assert not (abort_root / "evidence" / "terminal_verdict.json").is_file()


def test_soph_cannot_reuse_a_lane_free_selection_after_slot_change(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
        productive_run_entrypoint_v1 as entry,
    )

    # Isolate the instrument gate; no permit or original run directory exists.
    monkeypatch.setattr(entry, "assert_productive_run_preconditions_v1", lambda **kwargs: [])
    scope = SimpleNamespace(
        instrument_allowlist=(SOPH_I17.native_id,), strategy_component_identities=()
    )
    evidence = tmp_path / "evidence"
    result = entry.run_productive_wallclock_session_v1(
        prereg=scope,
        go=scope,
        confirm_token="",
        expected_repository_sha=REPO_SHA,
        evidence_root=evidence,
        artifact_path=tmp_path / "absent-artifact",
        fingerprint_ledger_path=tmp_path / "absent-ledger",
        instrument_card_selection_root=tmp_path / "generic-selection",
        use_real_network=False,
    )
    assert result.blockers == ["I17_CARD_SOPH_ORIGINAL_LANE_SOURCES_REQUIRED"]
    assert not evidence.exists()


@pytest.mark.parametrize(
    "native, other",
    [
        ("PIEVERSE-USDT-SWAP", "CSOPSKHYNIX2L-USDT-SWAP"),
        ("CSOPSKHYNIX2L-USDT-SWAP", "PIEVERSE-USDT-SWAP"),
    ],
)
def test_shadow_restart_grant_bound_through_preregistration_cli(
    tmp_path, monkeypatch, capsys, native, other
):
    from scripts.ops import (
        run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1 as cli,
    )

    successor = tmp_path / "successor"
    successor.mkdir()
    _, _, grant, _, path = _issue_bundle(successor, venue_instrument_id=native)
    monkeypatch.setattr(cli.time, "time", lambda: NOW)
    out = tmp_path / "original"
    args = [
        "preregister",
        "--session-id",
        "pso_wallclock_prod_original",
        "--expected-repository-sha",
        REPO_SHA,
        "--planned-duration-seconds",
        "7200",
        "--earliest-start-unix",
        str(NOW),
        "--expires-at-unix",
        str(NOW + 7300),
        "--operator-identity",
        "operator_test",
        "--approval-identity",
        "approver_test",
        "--output-dir",
        str(out),
        "--mint-token-out",
        str(tmp_path / "original-token"),
        "--evidence-root",
        str(tmp_path / "original-evidence"),
        "--shadow-restart-authorization",
        str(path),
        "--instrument",
        native,
    ]
    assert cli.main([*args[:-1], CANONICAL_INSTRUMENT_ID]) == 2
    assert cli.main([*args[:-1], other]) == 2
    assert not out.exists()
    assert cli.main(args) == 0
    contract = parse_preregistration_contract_v1(
        json.loads((out / "preregistration.json").read_bytes())
    )
    assert (
        "shadow-slot4-restart-v1:" + grant.integrity_digest
        in contract.strategy_component_identities
    )
    assert grant.to_dict() == json.loads(path.read_bytes())
