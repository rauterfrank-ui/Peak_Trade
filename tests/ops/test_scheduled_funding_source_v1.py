"""No external contact. Scheduled preparation, actual market consumer and cold replay."""

from contextlib import ExitStack
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import pytest
from src.ops import opening_funding_ws_v1 as stream
from scripts.ops import run_zkp_lane1_paper_v1 as driver
from src.ops.bounded_peaktrade_system_composition_v1 import (
    slot2_paper_initial_funding_v1 as two,
    slot5_paper_opening_v1 as five,
    slot2_paper_reversal_v1 as reversal,
)
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets


class Socket:
    def __init__(self, row):
        self.row = row
        self.closed = False

    def getstatus(self):
        return 101

    def settimeout(self, t):
        assert 0 < t <= 4

    def send(self, message):
        data = json.loads(message)
        (arg,) = data["args"]
        assert arg == dict(channel="funding-rate", instId=self.row["instId"])
        self.responses = iter(
            [
                json.dumps(dict(id=data["id"], event="subscribe", arg=arg, connId="one")),
                json.dumps(dict(arg=arg, data=[self.row])),
            ]
        )

    def recv(self):
        return next(self.responses)

    def close(self, timeout):
        self.closed = True


def install(monkeypatch, row):
    sock = Socket(row)
    monkeypatch.setattr(stream.public, "require_ws_environment", lambda: None)
    monkeypatch.setattr(stream.public, "_connect", lambda: sock)
    return sock


def assert_paper(c, monkeypatch, helpers, mode, *, independent=False):
    ws = helpers.ws
    number = c.slot.lane_id[-1]
    opening = two if number == "2" else five
    if not independent:
        monkeypatch.setattr(stream, "RECEIVER", c.root.parent)
    monkeypatch.delenv(f"PT_SLOT{number}_FUNDING_EXCLUSIVE_RECEIVER", raising=False)
    obs, _, _ = markets._observations(0, slot=c.slot, funding_cut=markets.C1 + 1200)
    row = dict(obs["funding"].payload["data"][0], fundingRate="-0.0007")
    if mode == "stale":
        row["ts"] = str(round(c.clock.time() * 1000) - 180001)
    sock = install(monkeypatch, row)
    c.mode = "fresh"
    assert c.prepare() == 0
    assert sock.closed and len(c.attempts) == 1
    if independent:
        c.config = helpers.read(c.profile)
        c.packet = Path(c.config["paper_account_opening"]["market_dir"])
        c.policy = markets.load_paper_liquidity_policy_v1(markets.REPO)
        assert c.config["independent_funding_websocket"] is True
        assert c.root.parent != stream.RECEIVER
        with pytest.raises(ValueError):
            ws.FundingHints(c.root, dict(c.config, authority="OTHER"), c.slot, "run")
        with pytest.raises(ValueError):
            ws.FundingHints(
                c.root,
                dict(c.config, n5_source=dict(c.config["n5_source"], transition_id="foreign")),
                c.slot,
                "resume",
            )
    else:
        helpers.configure(c)
    meta = helpers.read(c.packet / "receipts.json")["funding"]
    if mode == "stale":
        assert meta["method"] == "GET" and c.attempts[0][0] == "funding"
        assert helpers.read(c.packet / "funding-fallback.json")["next_source"] == "REST"
        return
    assert "funding" not in c.attempts[0] and "funding-history" in c.attempts[0]
    assert meta["schema"] == stream.SCHEMA and "get_performed" not in meta
    prior, _ = opening.read_prepared(c.root, c.config, c.slot, c.policy)
    assert prior.row["fundingRate"] == "-0.0007" and prior.reference()["source"] == "WEBSOCKET"
    if mode == "tamper":
        file = c.packet / "funding.json"
        file.write_bytes(file.read_bytes() + b" ")
        with pytest.raises(ValueError):
            opening.read_prepared(c.root, c.config, c.slot, c.policy)
        return
    if mode.startswith("session"):

        def connect():
            # The first simulated REST answer is stale. No funding GET should be made.
            data = dict(row, ts=str(round(c.clock.time() * 1000)), fundingRate="0.0017")
            return helpers.Socket(
                json.dumps(
                    dict(arg={"channel": "funding-rate", "instId": c.slot.native_id}, data=[data])
                )
            )

        monkeypatch.setattr(ws, "_connect", connect)
        helpers.run_session(c, monkeypatch, interruption=mode == "session-restart", primary=True)
        proof = helpers.read(c.root / "paper-profile.json")[f"slot{number}_initial_funding_v1"]
        assert proof["current"]["source"] == "WEBSOCKET"
        assert proof["current"]["terms"]["fundingRate"] == "0.0017"
        outcome = helpers.host.read_completion(
            int(number), c.root, c.cfg, c.run.sha, ws.canonical_digest_v1(c.config), c.run.created
        )
        if independent:
            assert outcome == "WINDOW_ENDED_OCCUPIED"
            return
        assert helpers.review._paper(c.root, c.cfg, c.run, int(number), outcome) == dict(
            status="OPEN_POSITION_ONLY", episodes=[]
        )
        return
    receipts, bodies, now = helpers.snapshot(c, age=0.25)
    c.clock.now = now
    hints = ws.FundingHints(c.root, c.config, c.slot, "run")
    hints.folder.mkdir(parents=True)
    arg = hints.arg
    ack = json.dumps(dict(id=hints.generation, event="subscribe", arg=arg, connId="active"))
    hints._accept(ack, round((now - 0.2) * ws.NS))
    event = dict(receipts["funding"].payload["data"][0], fundingRate="0.0017")
    frame = json.dumps(dict(arg=arg, data=[event]))
    hints._push(frame, round((now - 0.1) * ws.NS))
    reader = ws.ObservedReader(helpers.reader(c), hints)
    got = []

    class Transport:
        def __init__(self, **kw):
            pass

        def get(self, *, endpoint, pretrade_decision_id, **kw):
            name = pretrade_decision_id.rsplit(":", 1)[1]
            got.append(name)
            receipt = replace(receipts[name], pretrade_decision_id=pretrade_decision_id)
            assert receipt.endpoint == endpoint
            self.raw_response_sink_v1(result=receipt, body=bodies[name])
            return receipt

    if mode == "corrupt":
        (hints.folder / f"event-{hints.high}.json").write_text("{}")
        with pytest.raises(ValueError, match="DIGEST"):
            reader.current_push(c.root.name + ":0", c.clock.time)
        return
    if mode == "disconnect":
        hints.stop.set()
    inputs = Path(str(c.root) + "-inputs")
    with driver.retain_public_paper_sources_v1(inputs) as retain:
        market = driver.collect_zkp_paper_market_v1(
            Transport(),
            policy=c.policy,
            capture_id=c.root.name + ":0",
            retain=retain,
            slot=c.slot,
            clock=c.clock.time,
            funding_reader=reader,
        )
    if mode == "disconnect":
        assert "funding" in got and market.funding_rate == Decimal("0.0001")
        return
    assert market.funding_rate == Decimal("0.0017") and "funding" not in got
    assert "funding-history" in got and (inputs / "funding.json").read_text() == frame
    assert opening.initial_proof(c.root, c.config, market)["current"]["source"] == "WEBSOCKET"
    opening.require_fresh(market, now)
    with pytest.raises(ValueError):
        opening.require_fresh(market, now + 16)
    with ExitStack() as stack:
        capture = driver._occupied_market_reader(
            stack,
            c.policy,
            c.slot,
            funding_reader=reader,
            transport_factory=Transport,
            clock=c.clock.time,
        )
        poll = "a" * 32
        running = capture(label=c.root.name + ":" + poll, output=c.root / "public" / poll)
    assert running.funding_rate == Decimal("0.0017") and "funding" not in got
    assert running.source_hashes["funding"] == market.source_hashes["funding"]
    plan = {
        f"slot{number}_book": reversal._evidence(running),
        "source_hashes": running.source_hashes,
    }
    replay = reversal.read_slot2_reversal_market_v1(
        plan, slot=c.slot, session=c.root.name, policy=c.policy, stamp=now
    )
    assert replay.funding_rate == running.funding_rate
    # A recent, older GET must not reappear after the newer push reset the cache.
    old, old_bodies, _ = helpers.snapshot(c, label="b" * 32, age=2)
    with driver.retain_public_paper_sources_v1(c.root / "public" / ("b" * 32)) as retain:
        for name, result in old.items():
            retain(name, replace(result, acquired_at_utc=stream._utc(now - 1)), old_bodies[name])
    reader.restore(c.root, now)
    assert reader.reader.latest is None
    # A genuine later fallback is still eligible for ordinary GET comparison.
    later, later_bodies, _ = helpers.snapshot(c, label="c" * 32, age=0.25)
    with driver.retain_public_paper_sources_v1(c.root / "public" / ("c" * 32)) as retain:
        for name, result in later.items():
            retain(name, replace(result, acquired_at_utc=stream._utc(now + 1)), later_bodies[name])
    reader.restore(c.root, now + 1)
    assert (
        reader.reader.latest.receipt.pretrade_decision_id
        == c.root.name + ":" + ("c" * 32) + ":funding"
    )
    assert reader.current_push(c.root.name + ":" + poll, lambda: now + 9) is not None
    assert reader.current_push(c.root.name + ":" + poll, lambda: now + 11) is None
    assert reader.current_push(c.root.name + ":" + poll, lambda: now + 16) is None
    hints.stop.set()
    assert reader.current_push(c.root.name + ":" + poll, c.clock.time) is None


def collect_primary(case, label, output, funding_reader, receipts, policy):
    class Transport:
        def get(self, *, endpoint, pretrade_decision_id, **kw):
            name = pretrade_decision_id.rsplit(":", 1)[1]
            assert name != "funding"
            receipt = replace(receipts[name], pretrade_decision_id=pretrade_decision_id)
            assert receipt.endpoint == endpoint
            self.raw_response_sink_v1(result=receipt, body=json.dumps(receipt.payload).encode())
            return receipt

    with driver.retain_public_paper_sources_v1(output) as retain:
        return driver.collect_zkp_paper_market_v1(
            Transport(),
            policy=policy,
            capture_id=label,
            retain=retain,
            slot=case.slot,
            clock=case.clock.time,
            funding_reader=funding_reader,
        )


def identity(number, native):
    return dict(
        lane="LANE_" + number,
        session_id="scheduled-123-s" + number,
        surface="SHADOW" if number in ("1", "4") else "PAPER_EXCHANGE",
        authority="NONE",
        native_instrument_id=native,
        canonical_instrument_id=native + ":OKX",
        n5_source=dict(
            repository_sha="a" * 40, selection_digest="b" * 64, transition_id="transition"
        ),
    )


@pytest.mark.parametrize(
    "offset,accepted", [(-180000, True), (-180001, False), (1, False), (0, True)]
)
def test_rotation_and_exact_event_boundary(tmp_path, monkeypatch, offset, accepted):
    from tests.ops.test_shadow_slot1_funding_v1 import NOW, row

    native = "SECOND-USDT-SWAP"
    config = identity("1", native)
    sock = install(monkeypatch, row(instId=native, ts=str(1000 * NOW + offset)))
    guards = []
    pair = stream.before_open(
        config, "SWAP", "capture", tmp_path, lambda: NOW, lambda: guards.append(True)
    )
    assert sock.closed and len(guards) == 2 and bool(pair) == accepted
    if pair:
        push, body = pair
        assert push.scope["native"] == native
        with pytest.raises(ValueError):
            push.validate(
                stream.scope(identity("1", "THIRD-USDT-SWAP"), "SWAP"), "capture", body, NOW
            )
        with pytest.raises(ValueError):
            push.validate(push.scope, "capture", body, NOW + 15.001)
    else:
        assert (
            json.loads((tmp_path / "funding-fallback.json").read_bytes())["next_source"] == "REST"
        )


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_ack",
        "different_connection",
        "wrong_instrument",
        "duplicate_key",
        "down",
        "short_window",
    ],
)
def test_failed_socket_uses_only_regular_fallback(tmp_path, monkeypatch, fault):
    from tests.ops.test_shadow_slot1_funding_v1 import NOW, NATIVE, row

    config = identity("5", NATIVE)
    sock = install(
        monkeypatch, row(ts=str(1000 * NOW - (176000 if fault == "short_window" else 0)))
    )
    recv = sock.recv

    def modified():
        if fault == "down":
            raise TimeoutError
        data = json.loads(recv())
        if "event" in data and fault == "wrong_ack":
            data["id"] = "foreign"
        if "data" in data:
            if fault == "different_connection":
                data["connId"] = "foreign"
            if fault == "wrong_instrument":
                data["data"][0]["instId"] = "foreign"
            if fault == "duplicate_key":
                return '{"arg":{},' + json.dumps(data)[1:]
        return json.dumps(data)

    monkeypatch.setattr(sock, "recv", modified)
    assert (
        stream.before_open(config, "SWAP", "capture", tmp_path, lambda: NOW, lambda: None) is None
    )
    assert sock.closed
    assert json.loads((tmp_path / "funding-fallback.json").read_bytes())["next_source"] == "REST"


def test_excluded_lane_and_revocation_never_grant_a_get(tmp_path, monkeypatch):
    from tests.ops.test_shadow_slot1_funding_v1 import NOW, NATIVE, row

    sock = install(monkeypatch, row())
    with pytest.raises(ValueError):
        stream.before_open(
            identity("3", NATIVE), "SWAP", "capture", tmp_path, lambda: NOW, lambda: None
        )
    assert not sock.closed

    def guard():
        if sock.closed:
            raise RuntimeError("assignment revoked")

    with pytest.raises(RuntimeError, match="assignment revoked"):
        stream.before_open(identity("2", NATIVE), "SWAP", "capture", tmp_path, lambda: NOW, guard)
    assert sock.closed and not list(tmp_path.iterdir())
