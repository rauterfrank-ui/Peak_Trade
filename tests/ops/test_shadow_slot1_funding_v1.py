"""Shadow 1 only. Offline public GETs, independent subscription and durable readback."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts.ops.shadow_slot1_single_run_v1 import preflight
from scripts.ops.scheduled_test_slots_v1 import host
from src.ops import shadow_slot1_funding_ws_v1 as ws
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.ranked_swap_shadow_observation_v1 import collect_ranked_swap_observation_v1
from src.ops.shadow_slot1_funding_v1 import terms
from tests.ops.test_ranked_shadow_first_purchase_v1 import RecordedQuotes
from tests.ops.test_shadow_slot1_ws_v1 import scope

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


def binding():
    bound = scope()
    bound.revision = "a" * 40
    slot = bound.assignment
    slot.instrument.settlement_currency = "USDT"
    slot.selection = SimpleNamespace(venue_native_id=NATIVE)
    slot.require_current_v1 = lambda now: None
    return bound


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


@pytest.mark.parametrize("fault", ["stale", "foreign", "session", "valid", "push", "fallback"])
@pytest.mark.parametrize("session", ["scheduled-123-s1", "independent-one"])
def test_one_funding_get_first_or_no_contact(tmp_path, monkeypatch, fault, session):
    slot = binding().assignment
    cfg = dict(
        lane="LANE_1",
        session_id="other" if fault == "session" else "solo",
        surface="SHADOW",
        authority="NONE",
        native_instrument_id=NATIVE,
        canonical_instrument_id="test",
    )
    if fault == "foreign":
        slot.lane_id = "LANE_4"
    calls = []

    class Transport:
        def get(self, *, endpoint, pretrade_decision_id, auth_required, **kwargs):
            assert not auth_required
            name = pretrade_decision_id.split(":")[1]
            calls.append(name)
            item = row(ts=ms(-181 if fault == "stale" else 0))
            payload = dict(code="0", data=[item])
            raw = json.dumps(payload).encode()
            result = FreshPretradeGetTransportResultV1(
                get_performed=True,
                method="GET",
                endpoint=endpoint,
                http_status=200,
                payload=payload,
                auth_header_sent=False,
                transport_class="offline",
                venue_live_contact=True,
                historical_reuse=False,
                error_class="",
                body_sha256=sha256(raw).hexdigest(),
                data_safety_source_kind="fixture",
                pretrade_decision_id=pretrade_decision_id,
                acquired_at_utc=datetime.fromtimestamp(NOW, timezone.utc).isoformat(),
            )
            self.raw_response_sink_v1(result=result, body=raw)
            return result

    monkeypatch.setattr(
        preflight, "FullCoreProductiveReadOnlyGetTransportV1", lambda **kw: Transport()
    )
    if fault in ("push", "fallback"):
        from tests.ops.test_scheduled_funding_source_v1 import install

        cfg.update(
            session_id=session,
            n5_source=dict(
                repository_sha="a" * 40, transition_id="transition", selection_digest="b" * 64
            ),
        )
        slot.independent_shadow_session = cfg["session_id"]
        (tmp_path / "slot.json").write_text(json.dumps(cfg))
        sock = install(
            monkeypatch, row(fundingRate="0.002", ts=ms(-181 if fault == "fallback" else 0))
        )

        def assess(cfg, slot, payloads, *args, **kwargs):
            assert payloads["funding"]["data"][0]["fundingRate"] == (
                "0.002" if fault == "push" else "0.001"
            )
            return dict(eligible=True)

        monkeypatch.setattr(preflight, "assess", assess)
        folder = tmp_path / "public-facts"
        assert preflight.preflight(cfg, slot, folder, lambda: NOW, funding_websocket=True)
        assert sock.closed and ("funding" in calls) == (fault == "fallback")
        record = json.loads((folder / "receipts.json").read_bytes())["funding"]
        assert ("generation" in record) == (fault == "push")
        return
    if fault == "valid":
        monkeypatch.setattr(preflight, "assess", lambda *a, **k: dict(eligible=True))
        assert preflight.preflight(cfg, slot, tmp_path, lambda: NOW)
        assert calls == ["funding", "inventory", "fx", "book", "mark"]
    else:
        with pytest.raises(ValueError, match="OUTSIDE_WINDOW" if fault == "stale" else "SCOPE"):
            preflight.preflight(cfg, slot, tmp_path, lambda: NOW)
        assert calls == (["funding"] if fault == "stale" else [])
        assert not (tmp_path / "minimum-lot.json").exists()
    if calls:
        assert set(json.loads((tmp_path / "receipts.json").read_bytes())) == set(calls)


@pytest.mark.parametrize("lane", [2, 3, 4, 5])
def test_foreign_before_connection(tmp_path, lane):
    b = binding()
    b.assignment.lane_id = f"LANE_{lane}"
    with pytest.raises(ValueError):
        ws.FundingProbe(b, tmp_path / "solo/evidence", tmp_path)
    b = binding()
    b.session = b.assignment.independent_shadow_session = f"scheduled-123-s{lane}"
    with pytest.raises(ValueError):
        ws.FundingProbe(b, tmp_path / b.session / "evidence", tmp_path)


def test_delivery_skips_probe_and_xperp_keeps_own_native(tmp_path, monkeypatch):
    b = binding()
    i = b.assignment.instrument
    i.instrument_type = b.instrument.instrument_type = "FUTURES"
    monkeypatch.setattr(ws, "ranked_shadow_scope_v1", lambda: b)
    for native, funded in [("TEST-USD-270101", False), ("TEST-USD_UM_XPERP-310704", True)]:
        i.venue_native_inst_id = b.instrument.native_id = b.assignment.selection.venue_native_id = (
            native
        )
        assert ("funding" in preflight.routes(i)) is funded
        with ws.funding_scope(b, tmp_path / "solo/evidence", tmp_path, True) as probe:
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
        ("generation", "UNVERIFIED"),
    ],
)
def test_only_subsequent_get_and_no_strategy_input(tmp_path, monkeypatch, fault, expected):
    b = binding()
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
                "foreign": dict(instId="other"),
            }.get(fault, {})
            self.frames = iter([json.dumps(ack), json.dumps(dict(arg=arg, data=[row(**change)]))])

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
    quotes = RecordedQuotes(b.assignment.instrument, NOW)
    quotes.mark = 2
    quotes.opened = fault != "unopened"
    with ws.funding_scope(b, evidence, tmp_path, True) as probe:
        first = capture(b, evidence, quotes)
        if probe.thread:
            probe.thread.join(timeout=2)
        second = capture(b, evidence, quotes)
        assert not probe.path.exists()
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
    if fault == "unopened":
        assert not subscriptions
        return
    (sub,) = subscriptions
    assert sub["op"] == "subscribe" and sub["args"] == [dict(channel="funding-rate", instId=NATIVE)]
    if "sample" in proof:
        assert proof["capture"] == second.receipt_path.parent.name
        assert ws.verify_comparison(b, evidence, probe.path) == expected
        probe.path.write_text(json.dumps(dict(proof, status="FORGED")))
        with pytest.raises(ValueError):
            ws.verify_comparison(b, evidence, probe.path)
        probe.path.write_text(json.dumps(proof))
        (second.receipt_path.parent / "funding.json").write_bytes(b"{}")
        with pytest.raises(ValueError):
            ws.verify_comparison(b, evidence, probe.path)


def test_stale_get_preserves_mark_but_blocks_decision(tmp_path):
    b = binding()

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


def test_scheduler_enables_only_the_shadow1_probe(tmp_path, monkeypatch):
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
        assert "--websocket" not in args
