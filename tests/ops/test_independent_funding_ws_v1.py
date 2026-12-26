"""Public-only sockets with an offline venue, real consumers and no orders on a network."""

import json
from threading import Event
import pytest
from src.ops import independent_funding_ws_v1 as active
from src.ops import opening_funding_ws_v1 as stream
from src.ops import slot3_demo_mark_stream_v1 as demo
from tests.ops import test_shadow_slot1_funding_v1 as one
from tests.ops import test_shadow_slot4_funding_v1 as four
from tests.ops import test_scheduled_funding_source_v1 as fixture
from tests.ops.test_slot3_ranked_xperp_session_v1 import (
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from tests.ops import test_btc_demo_bounded_host_v1 as bounded


class Wire(fixture.Socket):
    def __init__(self, row, notice=False):
        super().__init__(row)
        self.end = Event()
        self.notice = notice

    def send(self, message):
        super().send(message)
        if self.notice:
            self.responses = iter([json.dumps(dict(event="notice", code="64010")), *self.responses])

    def recv(self):
        try:
            return super().recv()
        except StopIteration:
            self.end.wait(6)
            raise OSError("closed")

    def abort(self):
        self.end.set()


@pytest.mark.parametrize("lane", [1, 4])
def test_shadow_worker_continuous_capture(tmp_path, monkeypatch, lane):
    from src.ops import shadow_slot1_market_worker_v1 as m1, shadow_slot4_market_worker_v1 as m4
    from src.ops.shadow_slot1_capture_deadline_v1 import RankedShadowCapture

    helper = one if lane == 1 else four
    b = one.binding() if lane == 1 else four.binding(tmp_path)
    b.path = tmp_path / "profile.json"
    cfg = fixture.identity(str(lane), b.instrument.native_id)
    cfg.update(session_id=b.session, canonical_instrument_id=b.instrument.canonical_id)
    b.path.write_text(json.dumps(cfg))
    evidence = tmp_path / b.session / "evidence"
    sock = Wire(helper.row(fundingRate="0.002"))
    monkeypatch.setattr(helper.ws, "ranked_shadow_scope_v1", lambda: b)
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", lambda: sock)
    actual = active.Subscription
    clock = [helper.NOW]
    monkeypatch.setattr(active, "Subscription", lambda identity: actual(identity, lambda: clock[0]))
    venue = helper.RecordedQuotes(b.assignment.instrument, helper.NOW)
    venue.opened = True
    venue.mark = 2
    calls = []

    def window(slot, output, transport):
        w = RankedShadowCapture(b.session)
        if lane == 4:
            w.initial_funding = four.ws.first_funding(b, output, transport)

        def get(t, name, path, query, clock):
            calls.append(name)
            return t.get_json(path, query)

        w.get = get
        return w

    monkeypatch.setattr(m1 if lane == 1 else m4, f"slot{lane}_window", window)
    args = (b, evidence, tmp_path, True) if lane == 1 else (b, evidence, True)
    with helper.ws.funding_scope(*args, continuous=True) as feed:
        if lane == 4:
            assert feed.thread is None
        for _ in range(2):
            market = helper.capture(b, evidence, venue)
            assert market.funding_rate == 0.002 and "funding" not in calls
            proof = json.loads(market.receipt_path.read_bytes())["funding"]
            assert (
                proof["source"] == "WEBSOCKET" and proof["proof"]["scope"]["session"] == b.session
            )
        # A frame may still be valid now and expire before the next mark.
        clock[0] += 14.8
        assert feed.take(feed.identity, "near_expiry") is None
        fallback = helper.capture(b, evidence, venue)
        assert "funding" in calls and fallback.funding_rate != 0.002
        with pytest.raises(ValueError):
            feed.take(dict(feed.identity, native="other"), "wrong")
    assert sock.closed and not feed.thread.is_alive() and feed.current is None


@pytest.mark.parametrize(
    "name", ["scheduled-1-s2", "SchEDULed-1-s2", "slot3-demo-scheduled-2", "../other", "a/b", ""]
)
def test_reserved_or_unsafe(tmp_path, name):
    cfg = dict(
        fixture.identity("2", "A-USDT-SWAP"), session_id=name, independent_funding_websocket=True
    )
    with pytest.raises(ValueError):
        stream.independent_paper(tmp_path / name, cfg)
    with pytest.raises(ValueError):
        stream.scope(cfg, "SWAP")


def test_demo_funding_original_through_market_and_card(runtime_case, monkeypatch):
    from src.ops.slot3_demo_card_market_v1 import checked_funding_frame

    runtime, start, venue = runtime_case
    runtime.funding_websocket = True
    runtime.start_or_recover_v1(operator_start=start)
    rate = one.row(
        instId=venue.native,
        instType="FUTURES",
        ts=str(int(venue.clock * 1000)),
        prevFundingTime=str(int((venue.clock - 3600) * 1000)),
        fundingTime=str(int((venue.clock + 3600) * 1000)),
        nextFundingTime=str(int((venue.clock + 7200) * 1000)),
        fundingRate="-0.0007",
    )
    sock = Wire(rate, notice=True)
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", lambda: pytest.fail("wrong venue"))
    monkeypatch.setattr(demo, "open_demo_public_socket_v1", lambda: sock)
    obs, (rows, raw) = runtime._market_v1(retain_card_sources=True)
    push = rows["funding"]
    assert isinstance(push, active.DemoPush) and obs.funding_rate == -0.0007
    assert push.endpoint == demo.REQUIRED_DEMO_PUBLIC_WS_HOST
    source = dict(
        endpoint=push.endpoint,
        sha256=push.body_sha256,
        received=push.acquired_at_utc,
        demo_ws=push.metadata(),
        original_hex=raw["funding"].hex(),
    )
    body = dict(
        session_id=runtime.registration.session_id,
        registration_digest=runtime.registration.digest_v1(),
        venue_native_id=venue.native,
        instrument_id=runtime.bound.instrument_id,
        cycle_id=obs.cycle_id,
        sources={"funding": source},
    )
    assert checked_funding_frame(body, venue.clock) == push.payload
    for change in (
        dict(session_id="other"),
        dict(registration_digest="other"),
        dict(cycle_id="other"),
    ):
        with pytest.raises(ValueError):
            checked_funding_frame(dict(body, **change), venue.clock)
    # Age this same, still transport-valid Demo frame past the entry-card margin.
    venue.clock += 5.1
    refreshed, (next_rows, next_raw) = runtime._market_v1(retain_card_sources=True)
    assert not isinstance(next_rows["funding"], active.DemoPush)
    assert next_rows["funding"].endpoint.startswith("/api/v5/public/funding-rate?")
    assert next_raw["funding"] != raw["funding"]
    assert refreshed.cycle_id != obs.cycle_id
    source["endpoint"] = stream.public.EEA_PUBLIC_WS_BASE
    with pytest.raises(ValueError):
        checked_funding_frame(body, venue.clock)
    runtime._funding_feed.close()
    assert sock.closed


def test_demo_full_offline_round(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    runtime.funding_websocket = True
    snapshot = venue.response("/api/v5/public/funding-rate", {})[0]
    snapshot.update(
        instType="FUTURES",
        method="current_period",
        prevFundingTime=str(int((venue.clock - 3600) * 1000)),
    )
    sock = Wire(snapshot)
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", lambda: pytest.fail("wrong venue"))
    monkeypatch.setattr(demo, "open_demo_public_socket_v1", lambda: sock)
    bounded.test_full_host_first_entry_two_net_switches_and_confirmed_session_end(
        runtime_case, False, False
    )
    cards = list(runtime.root.rglob("market.json"))
    assert any("demo_ws" in p.read_text() for p in cards)
    assert len(venue.orders) == 4


def test_reconnection_discards_previous_generation(monkeypatch):
    cfg = dict(fixture.identity("1", one.NATIVE), session_id="unique")
    identity = stream.scope(cfg, "SWAP")
    sockets = [Wire(one.row(ts=one.ms(-1))), Wire(one.row())]
    feed = active.Subscription(identity, lambda: one.NOW)
    switched = Event()

    def connect():
        if sockets[0].closed:
            assert feed.current is None
            switched.set()
            return sockets[1]
        return sockets[0]

    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", connect)
    try:
        feed.start()
        assert feed.ready.wait(2)
        first, _ = feed.take(identity, "one")
        sockets[0].abort()
        assert switched.wait(3)
        from time import monotonic, sleep

        deadline = monotonic() + 2
        while not feed.current and monotonic() < deadline:
            sleep(0.01)
        second, _ = feed.take(identity, "two")
        assert first.generation != second.generation and feed.high == one.NOW * 1000
    finally:
        feed.close()
    assert all(s.closed for s in sockets) and feed.take(identity, "closed") is None


@pytest.mark.parametrize(
    "change",
    [
        dict(instId="other"),
        dict(instType="FUTURES"),
        dict(ts=one.ms(-181)),
        dict(ts=one.ms(1)),
        dict(fundingRate="NaN"),
        dict(fundingTime=one.ms(-1)),
    ],
)
def test_bad_stream_never_supplies_a_rate(monkeypatch, change):
    identity = stream.scope(dict(fixture.identity("1", one.NATIVE), session_id="unique"), "SWAP")
    feed = active.Subscription(identity, lambda: one.NOW)

    class InvalidFrame(Wire):
        def send(self, message):
            # A correct subscribe and ACK must reach the actual frame validator.
            super().send(message)
            ack, raw = self.responses
            frame = json.loads(raw)
            frame["data"][0].update(change)
            self.responses = iter((ack, json.dumps(frame)))

    sock = InvalidFrame(one.row())
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", lambda: sock)
    try:
        feed.start()
        assert feed.ready.wait(2)
        assert feed.take(identity, "capture") is None
    finally:
        feed.close()
    assert sock.closed


def test_scheduled_namespace_cannot_use_independent_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(stream, "RECEIVER", tmp_path)
    for name in ("independent", "scheduled-123-s5"):
        cfg = dict(
            fixture.identity("5", one.NATIVE),
            session_id=name,
            independent_slot5_session=name,
            independent_funding_websocket=True,
        )
        with pytest.raises(ValueError):
            stream.independent_paper(tmp_path / name, cfg)
    with pytest.raises(ValueError):
        active.Subscription(dict(surface="TESTNET", authority="NONE", lane="LANE_2"))
    with pytest.raises(ValueError):
        active.Subscription(dict(surface="LIVE", authority="NONE", lane="LANE_3"))


@pytest.mark.parametrize("lane", ["1", "4"])
@pytest.mark.parametrize("replacement", ["same", "new", "older", "conflict", "expired"])
def test_shadow_renews_from_wire_only(monkeypatch, lane, replacement):
    from websocket import WebSocketTimeoutException

    cfg = dict(fixture.identity(lane, one.NATIVE), session_id="renew")
    identity = stream.scope(cfg, "SWAP")
    age = [0]

    def now():
        return one.NOW + age[0]

    start = one.row(ts=one.ms(-175 if replacement == "expired" else 0))
    next_row = dict(start)
    if replacement == "new":
        next_row.update(ts=one.ms(7), fundingRate="0.002")
    elif replacement == "older":
        next_row.update(ts=one.ms(-1))
    elif replacement == "conflict":
        next_row.update(fundingRate="0.002")

    class Quiet(Wire):
        def recv(self):
            try:
                return fixture.Socket.recv(self)
            except StopIteration:
                age[0] += 8
                raise WebSocketTimeoutException from None

    feed = active.Subscription(identity, now)
    before, after = Quiet(start), Quiet(next_row)
    monkeypatch.setattr(active, "monotonic", lambda: age[0])
    assert feed._receive(before)
    first, body = feed.current
    assert first.received == one.NOW
    feed.previous = before
    if replacement in ("conflict", "older", "expired"):
        with pytest.raises(ValueError):
            feed._receive(after)
        assert feed.current[1] == body
        assert feed.current[0].received == first.received
        age[0] = 16
        assert feed.take(identity, "expired") is None
        return
    assert feed._receive(after)
    second, data = feed.take(identity, "second")
    assert before.closed and second.generation != first.generation
    assert second.received == one.NOW + 8
    assert (body == data) == (replacement == "same")
    assert second.payload["data"][0]["ts"] == next_row["ts"]
    age[0] = 18
    assert feed.take(identity, "exact") is not None
    age[0] += 0.001
    assert feed.take(identity, "near_expiry") is None


def test_shadow_does_not_repeat_same_timestamp_inside_generation(monkeypatch):
    cfg = dict(fixture.identity("4", one.NATIVE), session_id="duplicates")
    identity = stream.scope(cfg, "SWAP")
    feed = active.Subscription(identity, lambda: one.NOW)

    class Duplicate(Wire):
        def send(self, message):
            super().send(message)
            ack, frame = self.responses
            self.responses = iter((ack, frame, frame))

    with pytest.raises(ValueError, match="INDEPENDENT_FUNDING_SCOPE"):
        feed._receive(Duplicate(one.row()))
