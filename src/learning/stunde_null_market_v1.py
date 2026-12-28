"""02a. Offline readback of scheduled Paper fields and frozen O4 observations."""

from hashlib import sha256
from types import SimpleNamespace
from math import isfinite
import re

from src.capture_timestamp_v1 import capture_order_key_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.learning import stunde_null_replies_v1 as replies, stunde_null_v1 as start
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    strict_json_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.canonical_fact_decoder_v1 import (
    fact_event_time_ms_v1,
)

VERSION = "stunde_null_market.v1"
PURPOSE = {
    "mark": "MARK_CLOCK",
    "index": "INDEX_REFERENCE",
    "ticker": "VOLUME_24H",
    "book": "DEPTH",
}


def _require(ok, reason):
    if not ok:
        raise ValueError("DATA_" + reason)


def _ns(text):
    whole, nanos = capture_order_key_v1(text)
    return int(whole.timestamp()) * replies.NS + nanos


def _original(data, expected):
    _require(pin(expected) and sha256(data).hexdigest() == expected, "ORIGINAL")
    return strict_json_v1(data)


def _trace(kind, session, native, **fields):
    return sealed(
        dict(
            schema=VERSION,
            register=start.REGISTER,
            authority="NONE",
            kind=kind,
            session=session,
            native=native,
            **fields,
        )
    )


def paper(channel, *, slot, session, receipts, result, receipts_pin, result_pin, bodies):
    """One purpose per call. Anchors are supplied by the independent inventory."""
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_market_v1 as z

    _require(
        channel in PURPOSE
        and slot.lane_id in ("LANE_2", "LANE_5")
        and re.fullmatch(r"scheduled-[0-9]+-s" + slot.lane_id[-1], session),
        "SLOT",
    )
    record = _original(result, result_pin)
    sources = _original(receipts, receipts_pin)
    now = record["observed_unix"]
    native = slot.native_id
    _require(
        record["entry_review"]["venue_native_id"] == native
        and type(now) in (float, int)
        and isfinite(now)
        and now > 0,
        "REVIEW",
    )
    queries = z.zkp_public_queries_v1(1, slot=slot)
    evidence = {}

    def decode(name):
        receipt = sources[name]
        expected = record["source_hashes"][name]
        _require(
            receipt["pretrade_decision_id"] == f"{session}:0:{name}"
            and receipt["body_sha256"] == expected
            and receipt["data_safety_source_kind"] == "real"
            and receipt["transport_class"] == "FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
            "SOURCE_" + name,
        )
        body = _original(bodies[name], expected)
        item = SimpleNamespace(**receipt, payload=body)
        _, acquired, _ = z.validate_public_paper_sources_v1(
            {name: item}, queries={name: queries[name]}, observed_unix=now
        )
        identity = slot.index_id if name == "index" else native
        row = z._one(body)
        _require(
            row.get("instId", native if name == "book" else None) == identity, "IDENTITY_" + name
        )
        evidence[name] = dict(
            raw=expected, endpoint=item.endpoint, instrument=identity, capture=item.acquired_at_utc
        )
        if name != "instrument":
            event = fact_event_time_ms_v1(row)
            _require("timestamps" not in row and _ns(item.acquired_at_utc) % 1000 == 0, "CLOCK")
            z._fresh(row, acquired[name], now, z._TOP if name == "book" else z._MARK)
            evidence[name]["event_ms"] = event
        return row, body

    def positive(value):
        return z._decimal(value, positive=True)

    row, payload = decode(channel)
    if channel in ("mark", "index"):
        mark, mp = (row, payload) if channel == "mark" else decode("mark")
        index, ip = (row, payload) if channel == "index" else decode("index")
        _require(mark["instType"] == slot.instrument_type, "TYPE")
        prices = z.build_paper_mark_provenance_v1(
            mark_price_payload=mp,
            venue_native_id=native,
            index_from_index_tickers=ip,
            mark_acquired_at_utc=evidence["mark"]["capture"],
            index_acquired_at_utc=evidence["index"]["capture"],
            dated_paper_contract=slot.delivery_future,
        )
        _require(
            prices.index_source == z.INDEX_SOURCE_OKX_INDEX_TICKERS
            and prices.mark_px == float(positive(mark["markPx"]))
            and prices.index_px == float(positive(index["idxPx"]))
            and prices.require_current_mark_clock_v1(observed_unix=now)
            == record["mark_event_unix"],
            "PRICE_PAIR",
        )
        field = "markPx" if channel == "mark" else "idxPx"
        values = dict(
            field=field,
            price=str(positive(row[field])),
            currency=slot.quote_currency,
            index_source=prices.index_source,
        )
    else:
        inst, _ = decode("instrument")
        _require(
            inst["instType"] == slot.instrument_type
            and inst["uly"] == slot.index_id
            and inst["instFamily"] == slot.family
            and inst["state"] == "live"
            and inst["ctType"] == "linear"
            and inst["ctValCcy"] == slot.base_currency
            and inst["settleCcy"] == slot.settlement_currency,
            "CONTRACT",
        )
        if channel == "ticker":
            volume = positive(row["vol24h"])
            _require(
                volume * positive(inst["ctVal"]) * positive(inst["ctMult"])
                == positive(row["volCcy24h"]),
                "VOLUME",
            )
            values = dict(
                field="vol24h",
                contracts=str(volume),
                last_diagnostic=None
                if row.get("last") in (None, "")
                else str(positive(row["last"])),
                currency=slot.quote_currency,
            )
        else:
            book = z.PaperBookV1.from_okx_v1(
                row, tick=positive(inst["tickSz"]), lot=positive(inst["lotSz"])
            )
            bids = sum(q for _, q in book.bids)
            asks = sum(q for _, q in book.asks)
            for side in ("BUY", "SELL"):
                check = record["market_precheck"][side]
                _require(
                    check["book_sha256"] == evidence["book"]["raw"]
                    and check["book_event_unix"] == evidence["book"]["event_ms"] / 1000
                    and bids == positive(check["bid_contracts"])
                    and asks == positive(check["ask_contracts"]),
                    "BOOK_" + side,
                )
            values = dict(
                field="bids/asks",
                bid=str(book.bids[0][0]),
                ask=str(book.asks[0][0]),
                bid_contracts=str(bids),
                ask_contracts=str(asks),
                currency=slot.quote_currency,
            )
    return _trace(
        "PAPER",
        session,
        native,
        channel=channel,
        purpose=PURPOSE[channel],
        review=now,
        result=result_pin,
        receipts=receipts_pin,
        sources=evidence,
        values=values,
    )


def shadow(question, answer, *, request, archive, selection_path, known_at, as_of, measurement):
    """A later audit may only replay the first documented answer at its recorded clock."""
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        offline_recorded_market_replay_v1 as market,
    )

    known = _ns(known_at)
    _require(
        stamp(question["known_ns"])
        and question["known_ns"] <= question["start_ns"]
        and stamp(answer["known_ns"])
        and answer["known_ns"] == known <= _ns(as_of)
        and answer["readable"] is True,
        "KNOWLEDGE",
    )
    proof = digest_v1(measurement)
    _require(
        proof == answer["proof"] and _ns(measurement["evaluation_time_utc"]) == question["end_ns"],
        "MEASUREMENT",
    )
    checked = replies.read_o4(
        question,
        request=request,
        archive=archive,
        selection_path=selection_path,
        evaluated_at_utc=known_at,
        expected_measurement=proof,
    )
    _require(checked == answer, "ANSWER")
    matched = market._received_pages(archive, known_at)
    pages = [dict(raw=p.raw_sha256, capture=r["response_time_utc"]) for p, r in matched]
    last = max(pages, key=lambda item: _ns(item["capture"]))
    _require(question["end_ns"] <= _ns(last["capture"]) <= known, "PAGE_CLOCK")
    return _trace(
        "O4",
        question["session"],
        question["native"],
        answer=checked,
        selection=question["selection"],
        log=archive.request_log_sha256,
        pages=pages,
        last=last,
        field="MARK_PRICE",
        end_ns=question["end_ns"],
        log_return=measurement["log_return"],
    )


def project(raw, traces, *, traces_pin, audit):
    """The check references an offline collection. It confers no effect on a route."""
    group = read(traces, traces_pin)
    _require(
        group["schema"] == VERSION
        and group["authority"] == "NONE"
        and group["register"] == start.REGISTER
        and group["kind"] == "AUDIT"
        and group["items"]
        and all(pin(v) for v in group["items"])
        and len(set(group["items"])) == len(group["items"]),
        "GROUP",
    )
    sessions = {}
    for packet, expected in zip(audit, group["items"], strict=True):
        body = read(packet, expected)
        _require(
            body["schema"] == VERSION
            and body["register"] == start.REGISTER
            and body["authority"] == "NONE",
            "TRACE",
        )
        key = body["session"]
        if body["kind"] == "PAPER":
            ch = body["channel"]
            _require(
                ch in PURPOSE and body["purpose"] == PURPOSE[ch] and ch in body["sources"],
                "PURPOSE",
            )
            identity = (body["native"], body["review"], body["receipts"], body["result"])
        else:
            _require(
                body["kind"] == "O4"
                and body["field"] == "MARK_PRICE"
                and body["answer"]["stage"] == "O4",
                "TARGET",
            )
            identity = (body["native"],)
            ch = "O4"
        prior, channels = sessions.setdefault(key, (identity, set()))
        _require(identity == prior and ch not in channels, "DUPLICATE_OR_MIXED")
        channels.add(ch)
    _require(all(c == set(PURPOSE) or c == {"O4"} for _, c in sessions.values()), "INCOMPLETE")
    return {
        k: dict(v, check=traces_pin if v["first_case"] == "02a" else None)
        for k, v in start.routes(raw).items()
    }
