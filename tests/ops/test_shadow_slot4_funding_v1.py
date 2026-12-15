"""Shadow 4 only. Offline public GETs, independent subscription and durable readback."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts.ops.scheduled_test_slots_v1 import host
from src.ops import shadow_slot4_funding_ws_v1 as ws
from src.ops.ranked_swap_shadow_observation_v1 import collect_ranked_swap_observation_v1
from src.ops.shadow_slot4_funding_v1 import terms
from tests.ops.test_ranked_shadow_first_purchase_v1 import RecordedQuotes
from tests.ops.test_shadow_slot4_ws_v1 import prepared

NOW = 1797266302
NATIVE = "TEST-USDT-SWAP"


def ms(offset):
    return str(int((NOW + offset) * 1000))


def row(**overrides):
    return (
        dict(
            instId=NATIVE,
            instType="SWAP",
            ts=ms(0),
            prevFundingTime=ms(-3600),
            fundingTime=ms(3600),
            nextFundingTime=ms(7200),
            method="current_period",
            fundingRate="0.001",
            minFundingRate="-0.01",
            maxFundingRate="0.01",
        )
        | overrides
    )


def binding(tmp_path):
    bound = prepared()
    bound.revision = "a" * 40
    slot = bound.assignment
    slot.instrument.settlement_currency = "USDT"
    slot.selection = SimpleNamespace(venue_native_id=NATIVE, repository_sha=bound.revision)
    slot.require_current_v1 = lambda now: None
    bound.path = tmp_path.resolve() / "slot-gebunden.json"
    bind_profile(bound)
    return bound


def bind_profile(b):
    b.path.write_text(
        json.dumps(
            dict(
                lane="LANE_4",
                surface="SHADOW",
                authority="NONE",
                session_id=b.session,
                native_instrument_id=b.instrument.native_id,
                canonical_instrument_id=b.instrument.canonical_id,
                slot4_position_binding=dict(
                    session_id=b.session, assignment=b.assignment.reference()
                ),
            )
        )
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(instId="FOREIGN"),
        dict(instType="FUTURES"),
        dict(ts=ms(0.001)),
        dict(ts=ms(-180.001)),
        dict(ts=str(NOW)),
        dict(fundingTime=ms(0)),
        dict(nextFundingTime=ms(3600)),
        dict(prevFundingTime=ms(1)),
        dict(method="next_period"),
        dict(fundingRate="NaN"),
        dict(minFundingRate="0.0001"),
        dict(fundingRate="0.011"),
        dict(maxFundingRate="0.0001"),
    ],
)
def test_bad_funding(change):
    with pytest.raises(ValueError):
        terms(row(**change), NATIVE, "SWAP", NOW, NOW)


def test_period_boundaries_and_negative_rate():
    terms(row(ts=ms(-165), fundingRate="-0.01"), NATIVE, "SWAP", NOW, NOW + 15)
    for seen, now in [(NOW - 1, NOW), (NOW, NOW + 15.001), (NOW + 1, NOW)]:
        with pytest.raises(ValueError, match="OUTSIDE_WINDOW"):
            terms(row(), NATIVE, "SWAP", seen, now)
    with pytest.raises(ValueError, match="OUTSIDE_WINDOW"):
        terms(row(fundingTime=ms(1)), NATIVE, "SWAP", NOW, NOW + 1)


@pytest.mark.parametrize("lane", [1, 2, 3, 5])
def test_foreign_before_connection(tmp_path, lane):
    b = binding(tmp_path)
    b.assignment.lane_id = f"LANE_{lane}"
    with pytest.raises(ValueError):
        ws.FundingProbe(b, tmp_path / "solo/evidence")
    b = binding(tmp_path)
    b.session = b.assignment.prepared_slot4_session = f"scheduled-123-s{lane}"
    with pytest.raises(ValueError):
        ws.FundingProbe(b, tmp_path / b.session / "evidence")


def test_delivery_skips_probe_and_xperp_keeps_own_native(tmp_path, monkeypatch):
    b = binding(tmp_path)
    i = b.assignment.instrument
    i.instrument_type = b.instrument.instrument_type = "FUTURES"
    monkeypatch.setattr(ws, "ranked_shadow_scope_v1", lambda: b)
    for native, funded in [("TEST-USD-270101", False), ("TEST-USD_UM_XPERP-310704", True)]:
        i.venue_native_inst_id = b.instrument.native_id = b.assignment.selection.venue_native_id = (
            native
        )
        bind_profile(b)
        with ws.funding_scope(b, tmp_path / "solo/evidence", True) as probe:
            assert (probe is not None) is funded
            if funded:
                assert probe.identity["native"] == native and probe.thread is None


def capture(bound, evidence, transport):
    output = evidence.parent / "swap-public-facts" / bound.session / uuid4().hex
    return collect_ranked_swap_observation_v1(
        bound.assignment, output, lambda: NOW, transport=transport
    )


@pytest.mark.parametrize(
    "fault,expected",
    [
        ("valid", "MATCH"),
        ("rate", "CONFLICT"),
        ("old", "GET_NEWER"),
        ("foreign", "NO_VALID_PUSH"),
        ("ack", "NO_VALID_PUSH"),
        ("closed", "NO_VALID_PUSH"),
        ("future", "NO_SUBSEQUENT_GET"),
        ("unopened", "UNVERIFIED"),
        ("changed", "UNVERIFIED"),
        ("profile", "UNVERIFIED"),
        ("different", "DIFFERENT_PERIOD"),
        ("newer", "WS_NEWER"),
        ("reused_ack", "NO_VALID_PUSH"),
        ("generation", "UNVERIFIED"),
    ],
)
def test_only_subsequent_get_and_no_strategy_input(tmp_path, monkeypatch, fault, expected):
    b = binding(tmp_path)
    evidence = tmp_path / b.session / "evidence"
    subscriptions = []

    class Socket:
        def getstatus(self):
            return 101

        def send(self, raw):
            sub = json.loads(raw)
            subscriptions.append(sub)
            (arg,) = sub["args"]
            ack = dict(
                event="subscribe",
                arg=arg,
                connId="opaque",
                id="other" if fault == "ack" else sub["id"],
            )
            change = {
                "rate": dict(fundingRate="0.002"),
                "old": dict(ts=ms(-1)),
                "different": dict(fundingTime=ms(1800)),
                "foreign": dict(instId="other"),
            }.get(fault, {})
            push = dict(arg=arg, data=[row(**change)])
            if fault == "reused_ack":
                push["connId"] = "different"
            self.frames = iter([json.dumps(ack), json.dumps(push)])

        def recv(self):
            if fault == "closed":
                raise OSError("offline")
            return next(self.frames)

        def settimeout(self, t):
            assert t > 0

        def close(self, timeout):
            pass

    monkeypatch.setattr(ws.public, "_connect", Socket)
    monkeypatch.setattr(ws, "time", lambda: NOW + (fault == "future"))
    monkeypatch.setattr(ws, "ranked_shadow_scope_v1", lambda: b)

    class Venue(RecordedQuotes):
        def get_json(self, path, query):
            value = super().get_json(path, query)
            if fault == "newer" and path.endswith("funding-rate"):
                value.payload["data"][0]["ts"] = ms(-1)
                value.body = json.dumps(value.payload).encode()
            return value

    quotes = Venue(b.assignment.instrument, NOW)
    quotes.mark = 2
    quotes.opened = fault != "unopened"
    with ws.funding_scope(b, evidence, True) as probe:
        first = capture(b, evidence, quotes)
        if probe.thread:
            probe.thread.join(timeout=2)
        second = capture(b, evidence, quotes)
        assert not probe.path.exists()
        if fault == "profile":
            cfg = json.loads(b.path.read_bytes())
            del cfg["slot4_position_binding"]
            b.path.write_text(json.dumps(cfg))
        if fault == "changed":
            ref = json.loads(second.receipt_path.read_bytes())
            ref["funding"]["received_at_unix"] += 1
            second.receipt_path.write_text(json.dumps(ref))
        if fault == "generation":

            def revoked():
                raise ValueError("I17_RANKED_SHADOW_GENERATION_CHANGED")

            b.check_generation = revoked
        assert first.funding_rate == second.funding_rate == 0.001
        assert first.mark == second.mark == 2 and second.decision_blocker is None
        assert set(second.source_hashes) == {"funding", "oi", "ticker", "index", "book", "mark"}
    proof = json.loads(probe.path.read_bytes())
    assert proof["status"] == expected
    if expected == "UNVERIFIED":
        assert "sample" not in proof
    if fault == "unopened":
        assert not subscriptions
        return
    (sub,) = subscriptions
    assert sub["op"] == "subscribe" and sub["args"] == [dict(channel="funding-rate", instId=NATIVE)]
    if "sample" in proof:
        assert proof["capture"] == second.receipt_path.parent.name
        assert ws.verify_comparison(b, evidence, probe.path) == expected
        foreign = probe.path.with_name("shadow1-funding-ws.json")
        foreign.write_bytes(probe.path.read_bytes())
        with pytest.raises(ValueError):
            ws.verify_comparison(b, evidence, foreign)
        probe.path.write_text(json.dumps(dict(proof, status="FORGED")))
        with pytest.raises(ValueError):
            ws.verify_comparison(b, evidence, probe.path)
        probe.path.write_text(json.dumps(proof))
        (second.receipt_path.parent / "funding.json").write_bytes(b"{}")
        with pytest.raises(ValueError):
            ws.verify_comparison(b, evidence, probe.path)


def test_stale_get_preserves_mark_but_blocks_decision(tmp_path):
    b = binding(tmp_path)

    class Stale(RecordedQuotes):
        def get_json(self, path, query):
            result = super().get_json(path, query)
            if path.endswith("funding-rate"):
                result.payload["data"][0]["ts"] = ms(-181)
                result.body = json.dumps(result.payload).encode()
            return result

    quotes = Stale(b.assignment.instrument, NOW)
    quotes.mark = 2
    market = capture(b, tmp_path / "solo/evidence", quotes)
    assert market.mark == 2 and market.funding_rate is None
    assert market.decision_blocker == "I17_SWAP_FUNDING_OUTSIDE_WINDOW"
    with pytest.raises(ValueError, match="OUTSIDE_WINDOW"):
        market.require_cost_context(NOW)


def test_scheduler_maps_each_shadow_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "call_starter", lambda *a: None)
    monkeypatch.setattr(host, "verify_profile", lambda *a: "ok")
    for slot in (1, 2, 4, 5):
        args, _ = host.prepare(
            slot,
            tmp_path / f"scheduled-1-s{slot}",
            {},
            {},
            SimpleNamespace(operator="test", approval="test"),
            None,
        )
        assert ("--funding-websocket" in args) == (slot == 1)
        assert ("--slot4-funding-websocket" in args) == (slot == 4)
        assert "--websocket" not in args and "--with-restart" not in args


@pytest.mark.parametrize("stale", [False, True])
def test_scheduled_first_capture_funding(tmp_path, monkeypatch, stale):
    from src.ops import shadow_slot4_market_worker_v1 as worker
    from src.ops.shadow_slot1_capture_deadline_v1 import RankedShadowCapture
    from tests.ops.test_scheduled_funding_source_v1 import install

    b = binding(tmp_path)
    b.session = b.assignment.prepared_slot4_session = "scheduled-123-s4"
    bind_profile(b)
    cfg = json.loads(b.path.read_bytes())
    cfg["n5_source"] = dict(repository_sha=b.revision, transition_id="t", selection_digest="c" * 64)
    b.path.write_text(json.dumps(cfg))
    evidence = tmp_path / b.session / "evidence"
    monkeypatch.setattr(ws, "time", lambda: NOW)
    monkeypatch.setattr(ws, "ranked_shadow_scope_v1", lambda: b)
    sock = install(monkeypatch, row(ts=ms(-181 if stale else 0), fundingRate="0.002"))
    venue = RecordedQuotes(b.assignment.instrument, NOW)
    venue.opened = True
    venue.mark = 2
    calls = []

    def window(slot, output, transport):
        pair = ws.first_funding(b, output, transport)
        w = RankedShadowCapture(b.session)
        w.initial_funding = pair

        def get(t, name, path, query, clock):
            calls.append(name)
            return t.get_json(path, query)

        w.get = get
        return w

    monkeypatch.setattr(worker, "slot4_window", window)
    with ws.funding_scope(b, evidence, True) as probe:
        market = capture(b, evidence, venue)
        assert sock.closed and probe.primed
        assert ("funding" in calls) == stale
        if not stale:
            assert market.funding_rate == 0.002
            assert json.loads(market.receipt_path.read_bytes())["funding"]["source"] == "WEBSOCKET"
        other = capture(b, evidence, venue)
        assert "funding" in calls and other.funding_rate != 0.002
    if not stale:
        assert ws.verify_comparison(b, evidence, probe.path) == "CONFLICT"
