"""Synthetic, offline originals. No public call or paper session."""

import json
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from src.learning import stunde_null_market_v1 as x
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_market_v1 as z

SESSION = "scheduled-123-s5"
AT = "2026-01-01T00:00:00Z"
MS = x._ns(AT) // 10**6
SLOT = z.UP_PAPER_SLOT


def sha(raw):
    return sha256(raw).hexdigest()


def fixture(*, change=None, receipt=None, review=None):
    native = SLOT.native_id
    rows = dict(
        mark=dict(instId=native, instType="FUTURES", markPx="12"),
        index=dict(instId=SLOT.index_id, idxPx="11"),
        ticker=dict(instId=native, last="13", vol24h="4", volCcy24h="8"),
        instrument=dict(
            instId=native,
            instType="FUTURES",
            instFamily=SLOT.family,
            uly=SLOT.index_id,
            state="live",
            ctType="linear",
            ctValCcy="UP",
            settleCcy="USD",
            tickSz="0.5",
            lotSz="1",
            ctVal="2",
            ctMult="1",
        ),
        book=dict(bids=[["10", "3"], ["9", "4"]], asks=[["14", "5"]]),
    )
    for row in rows.values():
        row["ts"] = str(MS)
    if change:
        key, fields = change
        rows[key].update(fields)
    sources = {}
    bodies = {}
    for name, row in rows.items():
        path, query = z.zkp_public_queries_v1(1, slot=SLOT)[name]
        bodies[name] = json.dumps(dict(data=[row], code="0")).encode()
        sources[name] = dict(
            body_sha256=sha(bodies[name]),
            endpoint=path + "?" + urlencode(query),
            method="GET",
            http_status=200,
            error_class="",
            historical_reuse=False,
            venue_live_contact=True,
            get_performed=True,
            auth_header_sent=False,
            acquired_at_utc=AT,
            pretrade_decision_id=SESSION + ":0:" + name,
            data_safety_source_kind="real",
            transport_class="FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
        )
    if receipt:
        sources["book"].update(receipt)
    record = dict(
        observed_unix=MS / 1000 + 0.1,
        mark_event_unix=MS / 1000,
        entry_review=dict(venue_native_id=native),
        source_hashes={k: sha(v) for k, v in bodies.items()},
        market_precheck={
            s: dict(
                book_sha256=sha(bodies["book"]),
                book_event_unix=MS / 1000,
                bid_contracts="7",
                ask_contracts="5",
            )
            for s in ("BUY", "SELL")
        },
    )
    if review:
        review(record)
    rec = json.dumps(sources).encode()
    res = json.dumps(record).encode()
    return dict(
        slot=SLOT,
        session=SESSION,
        result=res,
        result_pin=sha(res),
        receipts=rec,
        receipts_pin=sha(rec),
        bodies=bodies,
    )


def trace(k, **kw):
    return x.paper(k, **fixture(**kw))["body"]


def test_separate_fields():
    assert trace("mark")["values"]["price"] == "12"
    assert trace("index")["values"]["price"] == "11"
    assert trace("ticker")["values"] == dict(
        field="vol24h", contracts="4", last_diagnostic="13", currency="USD"
    )
    assert trace("book")["values"] == dict(
        field="bids/asks", bid="10", ask="14", bid_contracts="7", ask_contracts="5", currency="USD"
    )
    assert trace("ticker", change=("ticker", dict(last="")))["values"]["last_diagnostic"] is None
    assert trace("book", change=("index", dict(ts="1")))["purpose"] == "DEPTH"
    assert trace("mark", change=("ticker", dict(last="42")))["values"]["field"] == "markPx"


@pytest.mark.parametrize("ch", [*x.PURPOSE])
def test_original_and_identity(ch):
    params = fixture()
    params["bodies"][ch] += b" "
    with pytest.raises(ValueError, match="DATA_ORIGINAL"):
        x.paper(ch, **params)
    with pytest.raises(ValueError, match="IDENTITY"):
        trace(ch, change=(ch, dict(instId="foreign")))


@pytest.mark.parametrize(
    "field,value",
    [
        ("endpoint", "/other"),
        ("method", "POST"),
        ("http_status", 403),
        ("auth_header_sent", True),
        ("venue_live_contact", False),
        ("get_performed", False),
        ("historical_reuse", True),
        ("pretrade_decision_id", "scheduled-456-s5:0:book"),
        ("data_safety_source_kind", "fixture"),
        ("transport_class", "replay"),
        ("acquired_at_utc", "2026-01-01T00:00:01Z"),
    ],
)
def test_foreign_proof(field, value):
    with pytest.raises(ValueError):
        trace("book", receipt={field: value})


@pytest.mark.parametrize(
    "channel,fields",
    [
        ("index", dict(ts=str(MS - 3600000))),
        ("mark", dict(ts=str(MS + 10000))),
        ("mark", dict(idxPx="11")),
        ("index", dict(idxPx=True)),
        ("mark", dict(markPx="NaN")),
        ("ticker", dict(volCcy24h="4")),
        ("book", dict(bids=[["14", "7"]])),
        ("book", dict(bids=[["10.1", "7"]])),
        ("book", dict(bids=[["10", "6"]])),
        ("ticker", dict(ts=True)),
        ("mark", dict(instType="SWAP")),
        ("book", dict(timestamps=dict(venue_event_time_ms=MS))),
    ],
)
def test_wrong_family_units_or_clock(channel, fields):
    with pytest.raises(ValueError):
        trace(channel, change=(channel, fields))


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_one_depth_for_both_sides(side):
    with pytest.raises(ValueError, match="BOOK_" + side):
        trace(
            "book", review=lambda record: record["market_precheck"][side].update(ask_contracts="4")
        )


@pytest.mark.parametrize("field", ["receipts_pin", "result_pin", "session"])
def test_wrong_binding(field):
    with pytest.raises(ValueError):
        x.paper("mark", **dict(fixture(), **{field: "0" * 64}))


def project(packets, anchor=None):
    group = x.sealed(
        dict(
            kind="AUDIT",
            schema=x.VERSION,
            authority="NONE",
            register=x.start.REGISTER,
            items=[p["sha256"] for p in packets],
        )
    )
    return x.project(b"test", group, traces_pin=anchor or group["sha256"], audit=packets)


def test_separation_and_complete_projection(monkeypatch):
    packets = [x.paper(k, **fixture()) for k in x.PURPOSE]
    monkeypatch.setattr(
        x.start, "routes", lambda raw: {s: dict(first_case=s) for s in ("01c", "02a", "02b", "03a")}
    )
    assert [k for k, v in project(packets).items() if v["check"]] == ["02a"]
    for bad in ([], packets[:-1], packets + packets):
        with pytest.raises(ValueError):
            project(bad)
    with pytest.raises(ValueError):
        project(packets, "1" * 64)
    with pytest.raises(ValueError, match="MIXED"):
        project(packets[:-1] + [x.paper("book", **fixture(change=("ticker", dict(last="99"))))])
    packets[0]["body"]["authority"] = "APPLY"
    with pytest.raises(ValueError):
        project(packets)


def test_o4_only_at_documented_knowledge(monkeypatch):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        offline_recorded_market_replay_v1 as owner,
    )
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    end = x._ns(AT)
    known = "2026-01-01T00:00:02Z"
    q = dict(
        session="scheduled-123-s4",
        native="ABC",
        known_ns=end - 3,
        start_ns=end - 2,
        end_ns=end,
        selection="a" * 64,
    )
    m = dict(evaluation_time_utc=AT, log_return=0.25)
    answer = dict(stage="O4", known_ns=x._ns(known), proof=digest_v1(m), readable=True)
    args = dict(
        question=q,
        answer=answer,
        request={},
        archive=SimpleNamespace(request_log_sha256="b" * 64),
        selection_path=None,
        known_at=known,
        as_of=known,
        measurement=m,
    )
    monkeypatch.setattr(x.replies, "read_o4", lambda *a, **kw: answer)

    def pages(*a):
        return [
            (
                SimpleNamespace(raw_sha256=str(i) * 64),
                dict(response_time_utc="2026-01-01T00:00:0" + str(i) + "Z"),
            )
            for i in (2, 1)
        ]

    monkeypatch.setattr(owner, "_received_pages", pages)
    assert x.shadow(**args)["body"]["last"]["raw"] == "2" * 64
    for change in (
        dict(as_of="2026-01-01T00:00:01.999999999Z"),
        dict(known_at=AT),
        dict(answer=dict(answer, readable=False)),
        dict(measurement=dict(m, log_return=0)),
        dict(answer=dict(answer, stage="FIRST")),
    ):
        with pytest.raises(ValueError):
            x.shadow(**dict(args, **change))
