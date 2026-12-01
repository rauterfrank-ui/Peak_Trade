from copy import deepcopy

import pytest

from src.ops.bounded_peaktrade_system_composition_v1.paper_public_mark_input_v1 import (
    PaperPublicMarkInputV1,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import _market


def test_paper_binds_original_mark_and_rejects_repeated_or_misattributed_updates():
    market = _market()
    ingress = PaperPublicMarkInputV1(slot=market.slot, session="paper", binding_digest="a" * 64)
    row = {**market.mark_payload["data"][0], "instType": "FUTURES"}
    frame = {"arg": {"instId": market.slot.native_id, "channel": "mark-price"}, "data": [row]}
    received_ns = int(market.observed_unix * 1e9) + 1_000_000
    now = received_ns / 1e9
    for invalid in (
        {**frame, "code": "0"},
        {**frame, "arg": {**frame["arg"], "channel": "orders"}},
        {**frame, "data": [{**row, "instId": "WRONG"}]},
    ):
        with pytest.raises(ValueError):
            ingress.receive(invalid, received_ns=received_ns)
    (update,) = ingress.receive(frame, received_ns=received_ns)
    fact, envelope = update
    assert fact.mark_px == row["markPx"] and not envelope.duplicate
    assert fact.provenance.transport == "ws"
    receipts = []
    with pytest.raises(ValueError, match="CONTEXT_MISSING"):
        ingress.check_context(*update, context=None, now=now, record_input=receipts.append)
    assert not receipts
    with pytest.raises(ValueError, match="original mark payload invalid"):
        ingress.check_context(*update, context=market, now=now, record_input=receipts.append)
    (receipt,) = receipts
    assert receipt["fact"] == fact.to_dict() and receipt["mark_row"] == row
    assert set(receipt["context_sources"]) == market.source_hashes.keys() - {"mark"}
    (again,) = ingress.receive(frame, received_ns=received_ns)
    assert again[0].quality.duplicate
    with pytest.raises(ValueError, match="DUPLICATE_CORRECTION_OR_REORDER"):
        ingress.check_context(*again, context=market, now=now)
    corrected = deepcopy(frame)
    corrected["data"][0]["markPx"] = str(float(row["markPx"]) * 1.01)
    (correction,) = ingress.receive(corrected, received_ns=received_ns)
    assert correction[0].quality.corrected
    with pytest.raises(ValueError, match="DUPLICATE_CORRECTION_OR_REORDER"):
        ingress.check_context(*correction, context=market, now=now)


def test_recorded_microsecond_receipt_is_not_in_the_future_at_receive_time():
    market = _market()
    ingress = PaperPublicMarkInputV1(slot=market.slot, session="paper", binding_digest="a" * 64)
    received_ns = 1795434484598997000
    row = {**market.mark_payload["data"][0], "ts": "1795434484421", "instType": "FUTURES"}
    frame = {"arg": {"instId": market.slot.native_id, "channel": "mark-price"}, "data": [row]}
    (update,) = ingress.receive(frame, received_ns=received_ns)
    with pytest.raises(ValueError, match="CONTEXT_MISSING"):
        ingress.check_context(*update, context=None, now=received_ns / 1_000_000_000)
