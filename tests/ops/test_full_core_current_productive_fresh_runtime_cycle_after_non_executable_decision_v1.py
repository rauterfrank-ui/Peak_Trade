"""CURRENT_PRODUCTIVE fresh runtime cycle after non-executable DN decision.

Injected acquisition/GET only. No venue POST. REAL_POST_COUNT=0.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from src.ops.full_core_live_path_composition_root_v1.constants_v1 import (
    CANARY_DEFAULT_INSTRUMENT_ID,
    ENVELOPE_BOUND_SINGLE_USE_EXTERNAL_EFFECT_SEAM,
    EXTERNAL_EFFECT_AUTHORIZED,
    FULL_CORE_ACTUAL_HTTP_POST_SEAM_IMPLEMENTED,
    LIVE_ARMED,
    LIVE_AUTHORIZED,
    LIVE_ENABLED,
    MAX_EXTERNAL_EFFECT_POST_COUNT,
    ONE_SHOT_REAL_POST_REQUIRES_EXACT_ENVELOPE_BOUND_PERMIT,
    ONE_SHOT_REAL_POST_STANDING_EXTERNAL_EFFECT_FORBIDDEN,
    ONE_SHOT_REAL_POST_TRANSPORT_IMPLEMENTED,
    POST_ALLOWED,
    PRODUCTIVE_WIRE_SEND_REACHABLE,
    REAL_EXTERNAL_EFFECT_AUTHORIZED,
    REAL_VENUE_POST_ALLOWED,
    SUBMISSION_AUTHORIZED,
    WIRE_SEND_PERMITTED,
    current_productive_first_real_blocker_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
    REQUIRED_CANDIDATE_FINALIZED_CLOSES,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    CYCLE_OWNER,
    ENDPOINT_MARKET_CANDLES,
    ENDPOINT_MARKET_TICKER,
    ENDPOINT_PUBLIC_FUNDING_RATE,
    ENDPOINT_PUBLIC_OPEN_INTEREST,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_venue_plan_v1 import (
    CURRENT_MASTER_V2_RUNTIME_CYCLE_ABSENT,
)
from src.ops.full_core_live_path_composition_root_v1.execution_admission_contract_v1 import (
    DurableKillSwitchEvidenceStatusV1,
    FreshPretradeGetStatusV1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    ENDPOINT_ACCOUNT_POSITIONS,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_v1 import (
    ONE_SHOT_REAL_POST_AUTHORITY_REFS,
    issue_external_effect_permit_v1,
    permit_authorizes_one_shot_real_post_v1,
)
from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
    FullCoreProductiveHttpPostError,
    FullCoreProductiveHttpTradeOrderTransportV1,
)
from src.ops.full_core_live_path_composition_root_v1.submission_authorized_v1 import (
    STEP_29Q_PLAN_ONLY,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.constants_v1 import (
    CURRENT_PRODUCTIVE_FRESH_RUNTIME_CYCLE_AFTER_NON_EXECUTABLE_DECISION_CREATED,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_fresh_runtime_cycle_after_non_executable_decision_v1 import (
    CANONICAL_PACK_RELPATH,
    ENDPOINT_MARKET_INDEX_TICKERS,
    ENDPOINT_ORDERS_PENDING,
    EXPECTED_ORIGIN_MAIN_SHA,
    OWNER_GO,
    POST_NEXT_OWNER_GO,
    STANDING_SEAM_REMAINDER,
    THIS_SLICE,
    CurrentProductiveFreshRuntimeCycleAfterNonExecutableError,
    MarkPriceObservationV1,
    execute_current_productive_fresh_runtime_cycle_after_non_executable_decision_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.package_1_s6_mapping_classification_v1 import (
    verify_manifest_sha256_v1,
)
from src.ops.section_11_13_5_live_canary_minimum_exposure_v1.constants_v1 import (
    DEFAULT_INSTRUMENT_ID,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
    MAX_POSITIONS_EFFECTIVE,
)
from tests.ops._productive_economic_md_inject_helpers_v1 import (
    injected_economic_md_source_for_venue_native_ids_v1,
)
from tests.ops.test_current_productive_g17_typed_vol_cmc_bind_v1 import _allowed_bound
from tests.ops.test_full_core_current_productive_eea_universe_inventory_to_cap24_and_29p_v1 import (
    ENDPOINT_PUBLIC_INSTRUMENTS,
    ENDPOINT_PUBLIC_MARK_PRICE,
    FakeEeaPublicUniverseGetTransportV1,
    InjectedPayloadsFreshGetTransportV1,
    _eligible_rows,
    _EXPECTED_SELECTED,
    _identity_payloads,
    _okx_envelope,
)
from tests.ops.test_full_core_current_productive_envelope_bound_single_use_external_effect_send_seam_v1 import (
    _envelope,
    _handle,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = REPO_ROOT / "docs/runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md"
MOT_PATH = REPO_ROOT / "docs/governance/PEAK_TRADE_MAP_OF_TRUTH.md"
SPEC_PATH = (
    REPO_ROOT / "docs/ops/specs/FULL_CORE_CURRENT_PRODUCTIVE_FRESH_RUNTIME_CYCLE_"
    "AFTER_NON_EXECUTABLE_DECISION_V1.md"
)
ATLAS_PATH = REPO_ROOT / "docs/system_atlas/source/current-files.jsonl.gz"
OBSERVED = 1_700_000_100
EVENT_MS = "1700000099500"
CAPTURE = "2023-11-14T22:14:59.750000+00:00"
PROTECTED_ALGORITHM_FILES = (
    "src/ops/governed_futures_universe_producer_v1/eligibility_v1.py",
    "src/ops/productive_futures_ranking_producer_v1/ranking_v1.py",
    "src/ops/productive_futures_ranking_producer_v1/policy_v1.py",
    "src/ops/single_selected_future_policy_v1/selection_v1.py",
    "src/ops/single_selected_future_policy_v1/policy_v1.py",
)


def _finalized_candles(count: int = REQUIRED_CANDIDATE_FINALIZED_CLOSES) -> list[list[str]]:
    rows: list[list[str]] = []
    base = (OBSERVED - count * 60) * 1000
    close = 100.0
    for index in range(count):
        ts = str(base + index * 60_000)
        close_px = f"{close + index * 0.01:.4f}"
        rows.append([ts, close_px, close_px, close_px, close_px, "10", "100", "USDT", "1"])
    return rows


def _market_payloads(*, instrument_id: str = _EXPECTED_SELECTED) -> dict[str, object]:
    return {
        ENDPOINT_MARKET_TICKER: {
            "code": "0",
            "data": [
                {
                    "instId": instrument_id,
                    "bidPx": "100.4",
                    "askPx": "100.6",
                    "vol24h": "12345",
                    "idxPx": "100.45",
                    "ts": EVENT_MS,
                }
            ],
        },
        ENDPOINT_MARKET_CANDLES: {"code": "0", "data": _finalized_candles()},
        ENDPOINT_PUBLIC_OPEN_INTEREST: {
            "code": "0",
            "data": [{"instId": instrument_id, "oi": "1000"}],
        },
        ENDPOINT_PUBLIC_FUNDING_RATE: {
            "code": "0",
            "data": [{"instId": instrument_id, "fundingRate": "0.0001"}],
        },
    }


def _fresh_get_transport(*, include_market: bool = True, positions=None, pending=None):
    payloads = dict(_identity_payloads())
    payloads[ENDPOINT_ORDERS_PENDING] = (
        pending if pending is not None else {"code": "0", "data": []}
    )
    if positions is not None:
        payloads[ENDPOINT_ACCOUNT_POSITIONS] = positions
    if include_market:
        payloads.update(_market_payloads())
    return InjectedPayloadsFreshGetTransportV1(payloads=payloads, acquired_at_utc=CAPTURE)


def _g17_producer(tmp_path: Path):
    bound = replace(
        _allowed_bound(),
        instrument_id="okx_eea:linear_perpetual:ADA:USDT:USDT:ada-usdt-swap",
        venue_native_id=_EXPECTED_SELECTED,
    )
    rows = []
    for i in range(61):
        price = f"{99.9 + i * 0.01:.2f}"
        rows.append([str((OBSERVED - (62 - i) * 60) * 1000), price, price, price, price, "1"])
    join = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=tmp_path,
        bound_instrument=bound,
        mark_candles_payload={"code": "0", "msg": "", "data": rows[::-1]},
        receive_or_capture_timestamp="1700000099750",
    )
    assert join.estimate_present and not join.fail_closed
    return join.producer


def _run(
    tmp_path: Path, *, mark_capture=CAPTURE, mark_event=EVENT_MS, mark_index=None, **overrides
):
    rows = _eligible_rows()
    mark_rows = [{"instId": r["instId"], "markPx": "100.5", "ts": mark_event} for r in rows]
    for row in mark_rows:
        if mark_index is not None:
            row["idxPx"] = mark_index
    marks = _okx_envelope(rows=mark_rows, ts=mark_event)
    inventory = FakeEeaPublicUniverseGetTransportV1(
        {
            (ENDPOINT_PUBLIC_INSTRUMENTS, "FUTURES"): _okx_envelope(rows=[]),
            (ENDPOINT_PUBLIC_MARK_PRICE, "FUTURES"): _okx_envelope(rows=[]),
            (ENDPOINT_PUBLIC_INSTRUMENTS, "SWAP"): _okx_envelope(rows=rows),
            (ENDPOINT_PUBLIC_MARK_PRICE, "SWAP"): marks,
        }
    )
    payload = {
        "owner_go": OWNER_GO,
        "origin_main_sha": EXPECTED_ORIGIN_MAIN_SHA,
        "evidence_root": tmp_path / "store",
        "acquisition_transport": inventory,
        "economic_md_public_source": injected_economic_md_source_for_venue_native_ids_v1(
            [row["instId"] for row in rows]
        ),
        "mark_observation": MarkPriceObservationV1(marks, mark_capture),
        "fresh_get_transport": _fresh_get_transport(),
        "execute_network": False,
        "producer_observed_at_unix": float(OBSERVED),
        "replay": None,
    }
    payload.update(overrides)
    if "g17_typed_vol_producer" not in payload:
        payload["g17_typed_vol_producer"] = _g17_producer(tmp_path)
    with patch(
        "src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1.utc_now_iso_v1",
        return_value="2023-11-14T22:15:00+00:00",
    ):
        return execute_current_productive_fresh_runtime_cycle_after_non_executable_decision_v1(
            **payload
        )


def test_standing_flags_keep_real_post_fail_closed() -> None:
    assert CURRENT_PRODUCTIVE_FRESH_RUNTIME_CYCLE_AFTER_NON_EXECUTABLE_DECISION_CREATED is True
    assert ONE_SHOT_REAL_POST_TRANSPORT_IMPLEMENTED is True
    assert ONE_SHOT_REAL_POST_REQUIRES_EXACT_ENVELOPE_BOUND_PERMIT is True
    assert ONE_SHOT_REAL_POST_STANDING_EXTERNAL_EFFECT_FORBIDDEN is True
    assert ENVELOPE_BOUND_SINGLE_USE_EXTERNAL_EFFECT_SEAM is True
    assert FULL_CORE_ACTUAL_HTTP_POST_SEAM_IMPLEMENTED is True
    assert int(MAX_EXTERNAL_EFFECT_POST_COUNT) == 1
    assert LIVE_ENABLED is True
    assert LIVE_ARMED is True
    assert WIRE_SEND_PERMITTED is True
    assert SUBMISSION_AUTHORIZED is True
    assert LIVE_AUTHORIZED is True
    assert PRODUCTIVE_WIRE_SEND_REACHABLE is True
    assert EXTERNAL_EFFECT_AUTHORIZED is False
    assert REAL_EXTERNAL_EFFECT_AUTHORIZED is False
    assert REAL_VENUE_POST_ALLOWED is False
    assert POST_ALLOWED is False
    assert int(MAX_POSITIONS_EFFECTIVE) == 1
    assert EXPECTED_ORIGIN_MAIN_SHA == "aadd3c9acb8e34fab98bfda245525ef3926d7412"
    assert current_productive_first_real_blocker_v1() == STANDING_SEAM_REMAINDER
    assert POST_NEXT_OWNER_GO in ONE_SHOT_REAL_POST_AUTHORITY_REFS
    assert OWNER_GO not in ONE_SHOT_REAL_POST_AUTHORITY_REFS


def test_this_go_does_not_authorize_one_shot_real_post() -> None:
    envelope = _envelope()
    readiness_permit = issue_external_effect_permit_v1(
        envelope,
        authority_ref=OWNER_GO,
        kill_switch_blocked=False,
        durable_kill_switch_evidence_status=(
            DurableKillSwitchEvidenceStatusV1.TRUSTED_PRESENT.value
        ),
        filegate_denied=False,
        step_29q_status=STEP_29Q_PLAN_ONLY,
    )
    later_permit = issue_external_effect_permit_v1(
        envelope,
        authority_ref=POST_NEXT_OWNER_GO,
        kill_switch_blocked=False,
        durable_kill_switch_evidence_status=(
            DurableKillSwitchEvidenceStatusV1.TRUSTED_PRESENT.value
        ),
        filegate_denied=False,
        step_29q_status=STEP_29Q_PLAN_ONLY,
    )
    assert permit_authorizes_one_shot_real_post_v1(readiness_permit) is False
    assert permit_authorizes_one_shot_real_post_v1(later_permit) is True


def test_default_http_transport_still_forbids_socket() -> None:
    transport = FullCoreProductiveHttpTradeOrderTransportV1(handle=_handle())
    with pytest.raises(FullCoreProductiveHttpPostError, match="REAL_VENUE_POST_FORBIDDEN"):
        transport.post_trade_order(
            payload={"instId": "MUST_NOT_POST"},
            permit_id="eep-fixture",
            envelope_id="env-fixture",
            envelope_digest="0" * 64,
        )
    assert transport.post_count == 0
    assert transport.venue_live_contact is False


def test_owner_go_and_sha_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(
        CurrentProductiveFreshRuntimeCycleAfterNonExecutableError, match="OWNER_GO_MISMATCH"
    ):
        _run(tmp_path / "a", owner_go="WRONG")
    with pytest.raises(
        CurrentProductiveFreshRuntimeCycleAfterNonExecutableError,
        match="ORIGIN_MAIN_SHA_MISMATCH",
    ):
        _run(tmp_path / "b", origin_main_sha="0" * 40)


def test_injected_path_runs_cycle_without_fabricating_enter(tmp_path: Path) -> None:
    result = _run(tmp_path)
    claims = json.loads((Path(result.store_root) / "claims.json").read_text(encoding="utf-8"))
    assert result.occupancy_status == "OCCUPANCY_ABSENT"
    assert result.pending_orders_status == "NONE_OBSERVED"
    assert result.cap23_selected_instrument_id == _EXPECTED_SELECTED
    assert result.cap23_selected_instrument_id != CANARY_DEFAULT_INSTRUMENT_ID
    assert result.cap23_selected_instrument_id != DEFAULT_INSTRUMENT_ID
    assert result.cap24_bound_instrument_id
    assert result.master_v2_runtime_cycle_id
    assert CURRENT_MASTER_V2_RUNTIME_CYCLE_ABSENT not in result.master_v2_runtime_cycle_id
    assert claims["MASTER_V2_RUNTIME_CYCLE_PROVENANCE"] == CYCLE_OWNER
    assert claims["CAP23_BINDING_STATUS"] == "BOUND"
    assert claims["CAP24_BINDING_STATUS"] == "BOUND"
    assert result.permit_created == "false"
    assert result.real_external_effect_authorized == "false"
    assert result.post_count == "0"
    assert result.decision_result == "NO_EXECUTABLE_DECISION"
    assert result.decision_execution_eligible == "false"
    assert result.envelope_readiness == "false"
    assert result.final_envelope_id == ""
    assert claims["POST_COUNT"] == "0"
    assert claims["TRANSPORT_ATTEMPTED"] == "false"
    assert claims["VENUE_MUTATION_PERFORMED"] == "false"
    assert claims["PERMIT_CREATED"] == "false"
    assert claims["EXTERNAL_EFFECT_PERMIT_CREATED"] == "false"
    assert claims["PERMIT_CONSUMED_DURABLY"] == "false"
    assert claims["STEP_29Q_STATUS"] == STEP_29Q_PLAN_ONLY
    assert claims["EXTERNAL_EFFECT_AUTHORIZED"] == "false"
    assert claims["CANARY_INSTRUMENT_AUTHORITY_IMPORTED"] == "false"
    assert claims["FRESH_PRE_SUBMIT_EVIDENCE"] == FreshPretradeGetStatusV1.TRUSTED_PRESENT.value
    assert claims["PROTECTED_SURFACES_CHANGED"] == "false"
    assert claims["SECTION_11_14_REWRITTEN"] == "false"
    assert claims["PRE_EXTERNAL_EFFECT_BOUNDARY_REACHED"] == "true"
    assert result.first_real_blocker != CURRENT_MASTER_V2_RUNTIME_CYCLE_ABSENT
    assert verify_manifest_sha256_v1(store_root=Path(result.store_root)) == 0


def test_occupancy_present_stops_before_new_entry_cycle(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        fresh_get_transport=_fresh_get_transport(
            positions={
                "code": "0",
                "data": [{"instId": "BTC-USDT-SWAP", "pos": "1", "posSide": "long"}],
            }
        ),
    )
    assert result.occupancy_status == "OCCUPANCY_PRESENT"
    assert result.first_real_blocker == "OCCUPANCY_PRESENT"
    assert result.master_v2_runtime_cycle_id == ""
    assert result.cap23_selected_instrument_id == ""
    assert result.decision_result == "NO_EXECUTABLE_DECISION"
    assert result.permit_created == "false"
    assert result.post_count == "0"
    assert result.envelope_readiness == "false"


def test_pending_orders_stop_before_new_entry_cycle(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        fresh_get_transport=_fresh_get_transport(
            pending={
                "code": "0",
                "data": [{"instId": "BTC-USDT-SWAP", "ordId": "1", "clOrdId": "x"}],
            }
        ),
    )
    assert result.pending_orders_status == "PENDING_ORDERS_PRESENT"
    assert result.first_real_blocker == "PENDING_ORDERS_PRESENT"
    assert result.master_v2_runtime_cycle_id == ""
    assert result.permit_created == "false"
    assert result.post_count == "0"


def test_foreign_open_position_denies_without_second_instrument_cycle(tmp_path: Path) -> None:
    payloads = dict(_identity_payloads())
    payloads[ENDPOINT_ORDERS_PENDING] = {"code": "0", "data": []}
    payloads.update(_market_payloads())
    payloads[ENDPOINT_ACCOUNT_POSITIONS] = {
        "code": "0",
        "data": [{"instId": "BTC-USDT-SWAP", "pos": "1", "posSide": "long"}],
    }
    result = _run(
        tmp_path,
        fresh_get_transport=InjectedPayloadsFreshGetTransportV1(payloads=payloads),
    )
    assert result.first_real_blocker == "OCCUPANCY_PRESENT"
    assert result.master_v2_runtime_cycle_id == ""
    assert result.permit_created == "false"
    assert result.post_count == "0"


def test_missing_market_get_is_truthful_incomplete(tmp_path: Path) -> None:
    result = _run(tmp_path, fresh_get_transport=_fresh_get_transport(include_market=False))
    claims = json.loads((Path(result.store_root) / "claims.json").read_text(encoding="utf-8"))
    assert result.occupancy_status == "OCCUPANCY_ABSENT"
    assert result.decision_result == "NO_EXECUTABLE_DECISION"
    assert result.permit_created == "false"
    assert result.post_count == "0"
    assert "MASTER_V2_REQUIRED_GET_INCOMPLETE" in result.first_real_blocker
    assert claims["MASTER_V2_RUNTIME_CYCLE_ID"] == ""
    assert result.envelope_readiness == "false"


@pytest.mark.parametrize(
    ("inputs", "blocker"),
    [
        ({"economic_md_public_source": None}, "ECONOMIC_MD_PUBLIC_SOURCE_REQUIRED"),
        ({"mark_observation": None}, "ORIGINAL_MARK_OBSERVATION_REQUIRED"),
        ({"g17_typed_vol_producer": None}, "TYPED_VOLATILITY_ESTIMATE_MISSING"),
        ({"mark_capture": ""}, "CURRENT_SCOPE_MARK_CLOCK_INVALID"),
        ({"mark_capture": "2023-11-14T22:15:01Z"}, "CURRENT_SCOPE_MARK_CLOCK_INVALID"),
        ({"mark_event": "1700000000000"}, "CURRENT_SCOPE_MARK_CLOCK_INVALID"),
        ({"mark_event": ""}, "CURRENT_SCOPE_MARK_CLOCK_INVALID"),
        (
            {
                "mark_observation": MarkPriceObservationV1(
                    {
                        "code": "0",
                        "data": [
                            {"instId": _EXPECTED_SELECTED, "markPx": "100.5", "ts": "1700000099400"}
                        ],
                    },
                    CAPTURE,
                )
            },
            "ORIGINAL_MARK_INVENTORY_MISMATCH",
        ),
    ],
)
def test_missing_or_unbound_cycle_inputs_stop_before_replay(tmp_path, inputs, blocker):
    result = _run(tmp_path, **inputs)
    assert blocker in result.first_real_blocker
    assert result.master_v2_runtime_cycle_id == ""
    assert result.decision_result == "NO_EXECUTABLE_DECISION"
    assert result.permit_created == "false"
    assert result.post_count == "0"


@pytest.mark.parametrize(
    ("endpoint", "blocker"),
    [
        (ENDPOINT_MARKET_CANDLES, "finalized_history_not_ready"),
        (ENDPOINT_MARKET_TICKER, "CURRENT_SCOPE_INDEX_CLOCK_INVALID"),
    ],
)
def test_short_history_or_missing_index_clock_stops_cycle(tmp_path, endpoint, blocker):
    transport = _fresh_get_transport()
    if endpoint == ENDPOINT_MARKET_CANDLES:
        transport.payloads[endpoint]["data"] = _finalized_candles(8)
    else:
        del transport.payloads[endpoint]["data"][0]["ts"]
    result = _run(tmp_path, fresh_get_transport=transport)
    assert blocker in result.first_real_blocker
    assert result.master_v2_runtime_cycle_id == ""
    assert result.permit_created == "false"
    assert result.post_count == "0"


def test_primary_index_uses_original_mark_clock_without_ticker_clock(tmp_path):
    transport = _fresh_get_transport()
    del transport.payloads[ENDPOINT_MARKET_TICKER]["data"][0]["ts"]
    result = _run(tmp_path, fresh_get_transport=transport, mark_index="100.46")
    assert result.master_v2_runtime_cycle_id
    assert result.decision_result == "NO_EXECUTABLE_DECISION"
    assert result.permit_created == "false"
    assert result.post_count == "0"


@pytest.mark.parametrize("index_event", [EVENT_MS, ""])
def test_index_tickers_get_supplies_missing_ticker_idx_px(tmp_path: Path, index_event: str) -> None:
    payloads = dict(_identity_payloads())
    payloads[ENDPOINT_ORDERS_PENDING] = {"code": "0", "data": []}
    payloads.update(_market_payloads())
    payloads[ENDPOINT_MARKET_TICKER] = {
        "code": "0",
        "data": [
            {
                "instId": _EXPECTED_SELECTED,
                "bidPx": "100.4",
                "askPx": "100.6",
                "vol24h": "12345",
            }
        ],
    }
    payloads[ENDPOINT_MARKET_INDEX_TICKERS] = {
        "code": "0",
        "data": [{"instId": "ADA-USDT", "idxPx": "100.45", "ts": index_event}],
    }
    result = _run(
        tmp_path,
        fresh_get_transport=InjectedPayloadsFreshGetTransportV1(
            payloads=payloads, acquired_at_utc=CAPTURE
        ),
    )
    assert result.occupancy_status == "OCCUPANCY_ABSENT"
    if index_event:
        assert result.master_v2_runtime_cycle_id
        assert "INDEX_PX" not in result.first_real_blocker
    else:
        assert result.master_v2_runtime_cycle_id == ""
        assert "CURRENT_SCOPE_INDEX_CLOCK_INVALID" in result.first_real_blocker
    assert result.permit_created == "false"
    assert result.post_count == "0"


def test_protected_algorithm_files_unchanged_vs_origin_main() -> None:
    import subprocess

    diff = subprocess.run(
        ["git", "diff", "--name-only", "origin/main", "--", *PROTECTED_ALGORITHM_FILES],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert diff.stdout.strip() == ""


def test_ssot_docs_once_present() -> None:
    runbook = RUNBOOK.read_text(encoding="utf-8")
    mot = MOT_PATH.read_text(encoding="utf-8")
    spec = SPEC_PATH.read_text(encoding="utf-8")
    assert "PEAK_TRADE_MASTER_RUNBOOK.md#betriebsgrenzen" in mot
    assert "## Betriebsgrenzen" in runbook
    assert "system_atlas/source/current-files.jsonl.gz" in mot
    with gzip.open(ATLAS_PATH, "rt", encoding="utf-8") as atlas:
        paths = {json.loads(line)["path"] for line in atlas}
    assert SPEC_PATH.relative_to(REPO_ROOT).as_posix() in paths
    assert (
        "src/ops/governed_productive_account_equity_authority_producer_v1/"
        "current_productive_fresh_runtime_cycle_after_non_executable_decision_v1.py"
    ) in paths
    assert "11.2.1.DO" in spec
    assert "ONE_SHOT_REAL_POST_SEAM_IMPLEMENTED=true" in spec
    assert "EXTERNAL_EFFECT_AUTHORIZED=false" in spec
    assert "REAL_EXTERNAL_EFFECT_AUTHORIZED=false" in spec
    assert "STEP_29Q_STATUS=PLAN_ONLY" in spec
    assert "POST_COUNT=0" in spec
    assert "PERMIT_CREATED=false" in spec
    assert "EXTERNAL_EFFECT_PERMIT_CREATED=false" in spec
    assert (
        "DOCS_TOKEN_FULL_CORE_CURRENT_PRODUCTIVE_FRESH_RUNTIME_CYCLE_AFTER_"
        "NON_EXECUTABLE_DECISION_V1"
    ) in spec
    pack = REPO_ROOT / CANONICAL_PACK_RELPATH
    claims = json.loads((pack / "claims.json").read_text(encoding="utf-8"))
    assert claims["THIS_SLICE"] == THIS_SLICE
    assert claims["ONE_SHOT_REAL_POST_SEAM_IMPLEMENTED"] == "true"
    assert claims["EXTERNAL_EFFECT_AUTHORIZED"] == "false"
    assert claims["REAL_EXTERNAL_EFFECT_AUTHORIZED"] == "false"
    assert claims["POST_COUNT"] == "0"
    assert claims["STEP_29Q_STATUS"] == "PLAN_ONLY"
    assert claims["PERMIT_CREATED"] == "false"
    assert claims["EXTERNAL_EFFECT_PERMIT_CREATED"] == "false"
    assert claims["PERMIT_CONSUMED_DURABLY"] == "false"
    assert claims["CANARY_INSTRUMENT_AUTHORITY_IMPORTED"] == "false"
    assert claims["TRANSPORT_ATTEMPTED"] == "false"
    assert claims["VENUE_MUTATION_PERFORMED"] == "false"
    assert claims["PRE_EXTERNAL_EFFECT_BOUNDARY_REACHED"] == "true"
    assert verify_manifest_sha256_v1(store_root=pack) == 0
