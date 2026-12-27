"""Offline checks for price source identity, original receipt and use-time age."""

from dataclasses import replace
from hashlib import sha256
import json

import pytest

from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    ProductiveCanonicalPriceProvenanceError,
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1 as build,
)
from tests.ops import test_first_entry_mark_clock_v2 as first
from tests.ops import test_zkp_lane1_paper_opening_v1 as paper
from tests.ops.test_current_scope_mark_clock_v1 import iso

NOW = 1_700_000_100
NATIVE = "ETH-USDT-SWAP"
SLOTS = [paper.XperpPaperSlotV1("LANE_2", "SOL", "310919"), paper.UP_PAPER_SLOT]


def packet(source, value="1.0", age=0):
    mark = dict(instId=NATIVE, markPx="100", ts=str(NOW * 1000))
    args = dict(
        mark_price_payload=dict(code="0", data=[mark]),
        venue_native_id=NATIVE,
        mark_acquired_at_utc=iso(NOW),
    )
    if source == "mark":
        mark["idxPx"] = value
    else:
        row = dict(
            instId=NATIVE if source == "ticker" else "ETH-USDT",
            idxPx=value,
            ts=str(NOW * 1000 - age),
        )
        args["index_from_" + source] = dict(code="0", data=[row])
        args["ticker_acquired_at_utc" if source == "ticker" else "index_acquired_at_utc"] = iso(NOW)
    return args


def validate(proof, now=NOW):
    proof.validate_against_cycle_inputs_v1(
        mark_px=100, index_px=1.0, venue_native_id=NATIVE, observed_unix=now
    )


@pytest.mark.parametrize("source", ["mark", "ticker", "index_tickers"])
@pytest.mark.parametrize("value", [True, False, "true", 1.0, "1.0"])
def test_only_numeric_one_is_a_price(source, value):
    args = packet(source, value)
    if type(value) is bool or value == "true":
        with pytest.raises(ProductiveCanonicalPriceProvenanceError):
            validate(build(**args))
    else:
        validate(build(**args))


@pytest.mark.parametrize("source", ["ticker", "index_tickers"])
def test_index_rechecked_at_use_and_bound_to_original_row(source):
    args = packet(source, age=4900)
    proof = build(**args)
    validate(proof, NOW + 0.1)
    with pytest.raises(ProductiveCanonicalPriceProvenanceError, match="INDEX_CLOCK_INVALID"):
        validate(proof, NOW + 0.101)
    raw = json.loads(proof.index_clock_json)
    raw["payload"]["data"][0]["ts"] = str(NOW * 1000)
    with pytest.raises(ProductiveCanonicalPriceProvenanceError, match="digest"):
        validate(replace(proof, index_clock_json=json.dumps(raw)))
    with pytest.raises(ProductiveCanonicalPriceProvenanceError, match="INDEX_CLOCK_INVALID"):
        validate(replace(proof, index_clock_json="null"))


@pytest.mark.parametrize(
    "fault",
    [
        "old",
        "future",
        "stamp",
        "receipt",
        "future-receipt",
        "before-event",
        "wrong",
        "anonymous",
        "duplicate",
        "error",
        "boolean",
    ],
)
def test_invalid_index_cannot_advance_first_entry(tmp_path, fault):
    args = first.market_kwargs(tmp_path, 1)
    first.run_first_entry_mark_cycle_v2(**args, **first.mark_kwargs(2, 0.11))
    disk = tmp_path / "flat-entry-mark-v2" / "LANE_1" / first.CURSOR_FILENAME
    before = disk.read_bytes()
    tick = first.mark_kwargs(4, 0.111)
    mark = tick["mark_price_payload"]["data"][0]
    row = dict(instId="BREV-USDT", idxPx=mark.pop("idxPx"), ts=mark["ts"])
    body = dict(code="0", data=[row])
    receipt = tick["mark_acquired_at_utc"]
    if fault == "old":
        row["ts"] = str(int(row["ts"]) - 86400000)
    if fault == "future":
        row["ts"] = str(int(row["ts"]) + 1000)
    if fault == "stamp":
        del row["ts"]
    if fault == "receipt":
        receipt = ""
    if fault == "future-receipt":
        receipt = iso(tick["observed_unix"] + 1)
    if fault == "before-event":
        receipt = iso(tick["observed_unix"] - 1)
    if fault == "wrong":
        row["instId"] = "ETH-USDT"
    if fault == "anonymous":
        del row["instId"]
    if fault == "duplicate":
        body["data"].append(dict(row, idxPx="0.22"))
    if fault == "error":
        body["code"] = "1"
    if fault == "boolean":
        row["idxPx"] = True
    args.update(index_tickers_payload=body, index_acquired_at_utc=receipt)
    with pytest.raises(ProductiveCanonicalPriceProvenanceError):
        first.run_first_entry_mark_cycle_v2(**args, **tick)
    assert disk.read_bytes() == before


def market(slot, step, *, age=200, value=None):
    receipts, policy, now = paper._observations(step, slot=slot)
    original = receipts["index"]
    row = original.payload["data"][0]
    row["ts"] = str(round(now * 1000) - age)
    if value is not None:
        row["idxPx"] = value
    receipts["index"] = replace(
        original, body_sha256=sha256(json.dumps(original.payload).encode()).hexdigest()
    )
    return paper.bind_zkp_paper_market_v1(receipts, policy=policy, observed_unix=now, slot=slot)


@pytest.mark.parametrize("slot", SLOTS)
def test_paper_rechecks_index_before_entry_and_allows_fresh_retry(tmp_path, monkeypatch, slot):
    monkeypatch.setenv("PEAK_TRADE_UP_PAPER_CONFIRMATION_DIR", str(tmp_path / "confirmations"))
    with pytest.raises(ProductiveCanonicalPriceProvenanceError):
        market(slot, 0, value=True)
    data = market(slot, 0, age=4900)
    session = paper.ZkpPaperEntryV1(
        root=tmp_path / "entry",
        repo=paper.REPO,
        revision="f" * 40,
        slot=slot,
        initial_market=data,
        duration=7200,
    )
    denied = session.step_v1(data, clock=lambda: data.observed_unix + 0.25)
    assert denied["status"] == "BLOCKED" and not denied.get("fill")
    assert not list((tmp_path / "entry").rglob(first.CURSOR_FILENAME))
    fresh = market(slot, 0)
    result = session.step_v1(fresh, clock=lambda: fresh.observed_unix + 0.25)
    assert result["status"] == "EVALUATED" and result["decision_outcome"] == "no_action"


def test_occupied_index_expires_before_cursor_advance(tmp_path, monkeypatch):
    monkeypatch.setenv("PEAK_TRADE_UP_PAPER_CONFIRMATION_DIR", str(tmp_path / "confirmations"))
    slot = paper.UP_PAPER_SLOT
    args = dict(root=tmp_path / "held", repo=paper.REPO, revision="f" * 40, slot=slot)
    entry = paper.ZkpPaperEntryV1(**args, initial_market=market(slot, 0), duration=7200)
    for step in range(7):
        data = market(slot, step)
        result = entry.step_v1(data, clock=lambda: data.observed_unix + 0.01)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert result["status"] == "FIRST_FILL_BOOKED"
    session = paper.continuation.ZkpPaperContinuationV1(**args)
    disk = session.cursor_root / first.CURSOR_FILENAME
    before = disk.read_bytes()
    stale = market(slot, step + 1, age=4900)
    denied = session.step_v1(stale, clock=lambda: stale.observed_unix + 0.25)
    assert denied == {"status": "BLOCKED", "reason": "PAPER_PRICE_EXPIRED_AT_CONTINUATION"}
    assert disk.read_bytes() == before
    fresh = market(slot, step + 1)
    assert session.step_v1(fresh, clock=lambda: fresh.observed_unix + 0.25)["status"] == "WAIT"


def test_separate_price_with_own_receipt_survives_three_cursor_reads(tmp_path):
    args = first.market_kwargs(tmp_path, 1)
    for i, second in enumerate((2, 4, 6)):
        tick = first.mark_kwargs(second, round(0.11 + i * 0.001, 5))
        mark = tick["mark_price_payload"]["data"][0]
        row = dict(instId="BREV-USDT", idxPx=mark.pop("idxPx"), ts=mark["ts"])
        args.update(
            index_tickers_payload=dict(code="0", data=[row]),
            index_acquired_at_utc=iso(tick["observed_unix"] - 0.05),
        )
        result = first.run_first_entry_mark_cycle_v2(**args, **tick)
        assert result.cycle.replay.replay_pass
        assert result.cycle.replay.intermediate.market_context.index_price == 0.11
        frame = result.cycle.outgoing_cursor.entry_assessment_frame["scope_price_source"]
        clock = json.loads(frame["index_clock_json"])
        assert clock["payload"] == args["index_tickers_payload"]
        assert clock["captured_at_utc"] == args["index_acquired_at_utc"]
    assert result.status == "ENTRY_DECIDED"


def test_invalid_preferred_source_never_becomes_a_secondary_price():
    args = packet("index_tickers")
    args["mark_price_payload"]["data"][0]["idxPx"] = True
    with pytest.raises(ProductiveCanonicalPriceProvenanceError):
        build(**args)
    args["mark_price_payload"]["data"][0]["idxPx"] = "1.0"
    args["index_from_index_tickers"]["data"][0]["ts"] = "1"
    proof = build(**args)
    assert proof.index_source == "OKX_MARK_PAYLOAD_IDX_PX"
    validate(proof)
    with pytest.raises(ProductiveCanonicalPriceProvenanceError):
        proof.validate_against_cycle_inputs_v1(
            mark_px=100, index_px=True, venue_native_id=NATIVE, observed_unix=NOW
        )


def test_cap24_must_not_convert_true_to_one():
    from tests.ops import test_cap24_lane_canonical_price_provenance_compose_v1 as cap

    with pytest.raises(cap.Cap24LaneCanonicalPriceProvenanceComposeError):
        cap.build_n5_lane_canonical_price_provenance_from_cap24_v1(
            {"LANE_1": cap._pair(NATIVE)}, {NATIVE: "100"}, index_px=True
        )
