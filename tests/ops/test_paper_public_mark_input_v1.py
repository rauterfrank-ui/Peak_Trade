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


def test_replay_exposes_candles_as_a_pair_only_after_both_receipts(tmp_path):
    import json
    from dataclasses import asdict
    from datetime import datetime, timezone

    from scripts.ops.replay_paper_public_marks_v1 import _ReplayReceipts

    market = _market()
    names = ("trade-candles", "mark-candles", "book")
    records = []
    for capture, start in ((1, 10), (2, 20)):
        records.append(dict(i=capture, start_mono_ns=start))
        folder = tmp_path / "public-rest" / str(capture)
        folder.mkdir(parents=True)
        meta = {}
        for offset, name in enumerate(names):
            source = asdict(market.source_observations[name])
            body = json.dumps(source.pop("payload")).encode()
            (folder / (name + ".json")).write_bytes(body)
            source["acquired_at_utc"] = datetime.fromtimestamp(
                start + offset, timezone.utc
            ).isoformat()
            meta[name] = source
        (folder / "receipts.json").write_text(json.dumps(meta))
    receipts = _ReplayReceipts(tmp_path, records, names)

    def observed(second):
        available = receipts.at(dict(received_ns=second * 10**9, received_mono_ns=second))
        return {
            k: datetime.fromisoformat(v.acquired_at_utc).timestamp() for k, v in available.items()
        }

    assert observed(20) == {"trade-candles": 10, "mark-candles": 11, "book": 12}
    assert observed(21) == {"trade-candles": 20, "mark-candles": 21, "book": 12}
    assert observed(22)["book"] == 22
