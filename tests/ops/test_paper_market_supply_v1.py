"""Public market fixtures only. No account or exchange contact."""

from contextlib import ExitStack
from dataclasses import replace
from threading import Barrier, Lock
import json

import pytest

from scripts.ops import run_zkp_lane1_paper_v1 as driver
from scripts.ops import paper_market_timing_v1 as timing
from tests.ops.test_slot5_paper_v1 import _matched_slots
from tests.ops import test_zkp_lane1_paper_opening_v1 as fixture


@pytest.mark.parametrize("slot", _matched_slots())
def test_ranked_packet_schedule(slot):
    for occupied in (True, False):
        for captured, target in ((True, 0.7), (False, 0.9)):

            def delay(elapsed):
                return driver._next_poll_delay(
                    slot, captured=captured, occupied=occupied, elapsed=elapsed
                )

            assert delay(None) == 0
            assert delay(0.25) == pytest.approx(target - 0.25)
            assert delay(1) == 0


@pytest.mark.parametrize("slot", _matched_slots())
@pytest.mark.parametrize("fault", [None, "funding", "instrument", "mark"])
def test_ranked_data_barrier_and_original_receipts(slot, fault, tmp_path):
    inputs, policy, now = fixture._observations(slot=slot)
    started = set()
    finished = set()
    first, last = Barrier(6), Barrier(2)
    lock = Lock()
    latest = {"mark", "book"}

    class Transport:
        def __init__(self, *, timeout_seconds, max_request_count):
            assert max_request_count == 1 and timeout_seconds < 1

        def get(self, *, endpoint, pretrade_decision_id, auth_required, **kwargs):
            key = pretrade_decision_id.split(":")[-1]
            assert not auth_required
            with lock:
                assert key not in started
                started.add(key)
                index = len(started)
            if index <= 6:
                first.wait(timeout=3)
            if key in latest:
                assert inputs.keys() - latest <= finished
                last.wait(timeout=3)
            if key == fault:
                raise OSError("offline timeout")
            receipt = replace(inputs[key], pretrade_decision_id=pretrade_decision_id)
            assert receipt.endpoint == endpoint
            self.raw_response_sink_v1(result=receipt, body=json.dumps(receipt.payload).encode())
            with lock:
                finished.add(key)
            return receipt

    with ExitStack() as stack:
        capture = driver._occupied_market_reader(
            stack, policy, slot, transport_factory=Transport, clock=lambda: now
        )
        if fault:
            with pytest.raises(OSError, match="offline timeout"):
                capture(label="session:poll", output=tmp_path)
        else:
            market = capture(label="session:poll", output=tmp_path)
            assert market.source_hashes.keys() == inputs.keys()
        meta = json.loads((tmp_path / "receipts.json").read_bytes())
        assert set(meta) == finished == started - {fault}
        if fault in ("instrument", "funding"):
            assert not (latest & started)
        for key in meta:
            assert meta[key]["body_sha256"] == inputs[key].body_sha256


def assert_reconnect(c, monkeypatch, helpers):
    from scripts.ops.paper_funding_session_v1 import PaperFundingSession
    from src.ops import opening_funding_ws_v1 as stream

    ws = helpers.ws
    c.mode = "fresh"
    assert c.prepare() == 0
    monkeypatch.setattr(stream, "RECEIVER", c.root.parent)
    helpers.configure(c)
    now = c.clock.time()
    t = round(now * 1000) - 1000
    first = helpers.Socket(wrong=True)
    second = helpers.Socket(helpers.frame(c.slot, t))
    sockets = iter((first, second))
    monkeypatch.setattr(ws, "_connect", lambda: next(sockets))
    with ws.observe(c.root, c.config, c.slot, "run") as original:
        original.thread.join(timeout=3)
        assert original.stop.is_set()
        assert helpers.read(original.folder / "end.json")["failure"].endswith("_WS_ACK")
        reader = PaperFundingSession(ws.ObservedReader(helpers.reader(c), original), c.config)
        try:
            label = c.root.name + ":" + "f" * 32
            assert reader.current_push(label, c.clock.time) is None
            assert second.idle.wait(2)
            pair = reader.current_push(label, c.clock.time)
            assert pair[0].generation == second.request["id"] != original.generation
            assert pair[0].scope["native"] == c.slot.native_id
            # A fresh push racing a stale GET can only replace an independently
            # validated reply with the same session and capture.
            from hashlib import sha256

            receipts, _, _ = helpers.snapshot(c, label="f" * 32)
            old = receipts["funding"]
            row = dict(
                old.payload["data"][0],
                ts=str(t - 181000),
                prevFundingTime=str(t - 3600000),
                fundingTime=str(t + 3600000),
                nextFundingTime=str(t + 7200000),
            )
            payload = dict(old.payload, data=[row])
            body = json.dumps(payload).encode()
            stale = replace(
                old,
                payload=payload,
                body_sha256=sha256(body).hexdigest(),
                acquired_at_utc=stream._utc(now),
            )
            assert reader.late_push(label, c.clock.time, stale, body) == pair
            assert reader.late_push(label, c.clock.time, stale, body + b" ") is None
            assert reader.late_push(label + "a", c.clock.time, stale, body) is None
            reader.floor = t
            assert reader.current_push(label, c.clock.time) is None
            reader.floor = 0
            assert reader.current_push(label, lambda: now + 11) is None
            assert not original.pending
        finally:
            reader.close()
        assert second.done.is_set() and reader.current_push(label, c.clock.time) is None


def test_measurement_distinguishes_stale_signal_and_fresh_mark(tmp_path, monkeypatch):
    from types import SimpleNamespace

    slot = _matched_slots()[0]
    market = fixture._market(slot=slot)
    now = market.observed_unix
    mark = market.market_event_unix
    scope = dict(
        digest="digest",
        mark=dict(event_unix=mark - 60, cycle_id="c", pending_reversal_episode_id="e"),
    )
    host = SimpleNamespace(cursor_root=tmp_path, confirmed_ns=round((now + 0.05) * 1e9))
    monkeypatch.setattr(timing, "read_occupied_scope_mark_snapshot_v1", lambda _: scope)
    packet = dict(
        status="NET_REVERSAL_BOOKED", decision_id="d", fill=dict(fill_id="f", event_time_unix=now)
    )
    timing.record(tmp_path, slot, tmp_path, host, "e", market, packet, 100, 1000100, now + 0.07)
    row = json.loads((tmp_path / "market-timing.json").read_bytes())
    assert row["capture_ms"] == 1
    assert row["trigger_scope"] == "digest" and row["fill_id"] == "f"
    assert row["signal_to_confirmation_ms"] - row["mark_to_confirmation_ms"] == pytest.approx(60000)
    assert row["authority"] == "NONE"
    assert timing.elapsed(now, now - 1) is None


@pytest.mark.parametrize("slot", _matched_slots())
def test_regular_funding_get_expires_even_after_admission(slot):
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
        paper_fill_fresh_v1,
    )

    market = fixture._market(slot=slot)
    now = market.observed_unix
    sources = dict(market.source_observations)
    funding = sources["funding"]
    row = dict(funding.payload["data"][0], ts=str(round(now * 1000) - 179900))
    sources["funding"] = replace(funding, payload=dict(funding.payload, data=[row]))
    market = replace(market, source_observations=sources)
    assert paper_fill_fresh_v1(market, market.funding_deadline)
    assert not paper_fill_fresh_v1(market, market.funding_deadline + 0.001)


@pytest.mark.usefixtures("n1_path_reservation")
def test_driver_timing_matches_real_paper_receipts(tmp_path, monkeypatch, capsys):
    from tests.ops import test_slot2_paper_v1 as scenario

    exercise = scenario.verify_scope_gap

    def verify(root, *args):
        exercise(root, *args)
        attempts = []
        for source in (root / "public").iterdir():
            row = json.loads((source / "market-timing.json").read_bytes())
            assert row["session"] == root.name and row["capture"] == source.name
            assert row["authority"] == "NONE"
            if (source / "blocked.json").exists():
                assert row["reason"] == json.loads((source / "blocked.json").read_bytes())["reason"]
                assert row["confirmed_at"] is None
            if row["status"] == "NET_REVERSAL_BOOKED":
                (proof,) = (root / "confirmations").glob("*.json")
                receipt = json.loads(proof.read_bytes())
                assert row["mark_sha256"] == receipt["execution_mark_sha256"]
                assert row["confirmed_at"] == receipt["confirmed_ns"] / 1e9
                assert row["cycle"] == receipt["cycle_id"]
                assert row["fill_id"] == receipt["fill_id"]
                assert row["volume_1m"]["currency"] == "USDT"
            attempts.append(row["status"])
        assert {"CAPTURE_BLOCKED", "SCOPE_RECHECK", "NET_REVERSAL_BOOKED"} <= set(attempts)

    monkeypatch.setattr(scenario, "verify_scope_gap", verify)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-long"
    )
