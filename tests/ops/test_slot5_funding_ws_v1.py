"""Slot 5 only. No external traffic or actual jobs. The real scheduler journal lives in tmp_path."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from threading import Event

import pytest

from scripts.ops import slot5_funding_ws_v1 as ws
from scripts.ops import slot5_paper_preparation_v1 as prep
from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.scheduled_test_slots_v1 import host
from tests.ops._historical_slot_survival_v1 import historical_slot_scenario
from tests.ops.test_slot5_paper_preparation_v1 import approved, env, job, queued_job  # noqa: F401
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops import test_single_selected_future_runtime_binding_v1 as originals
from types import SimpleNamespace
from scripts.ops import run_zkp_lane1_paper_v1 as paper, slot5_paper_v1 as solo
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
    Slot5FundingReader,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def read(path):
    return json.loads(path.read_bytes())


def change(receipt, **terms):
    payload = dict(receipt.payload, data=[dict(receipt.payload["data"][0], **terms)])
    return replace(
        receipt, payload=payload, body_sha256=sha256(json.dumps(payload).encode()).hexdigest()
    )


def snapshot(case, *, label="0", age=181, **terms):
    receipts, policy, now = markets._observations(2, slot=case.slot, funding_cut=markets.C1 + 1200)
    terms.setdefault("ts", str(round((now - age) * 1000)))
    receipts["funding"] = change(receipts["funding"], **terms)
    receipts = {
        name: replace(r, pretrade_decision_id=f"{case.root.name}:{label}:{name}")
        for name, r in receipts.items()
    }
    bodies = {key: json.dumps(r.payload).encode() for key, r in receipts.items()}
    return receipts, bodies, now


def reader(case):
    reader = Slot5FundingReader(case.root.name, case.slot)
    reader.prepare_initial(case.root, case.config)
    return reader


def bind(case, source, packet):
    receipts, bodies, now = packet
    return bind_zkp_paper_market_v1(
        receipts,
        policy=case.policy,
        slot=case.slot,
        original_bodies=bodies,
        observed_unix=now,
        funding_reader=source,
    )


@pytest.fixture(autouse=True)
def matching_contract_grid(monkeypatch):
    instrument = originals._perp

    def grid(*args, **kwargs):
        return dict(instrument(*args, **kwargs), tickSz="0.00001", maxMktSz="400000")

    monkeypatch.setattr(originals, "_perp", grid)


@historical_slot_scenario()
def run_session(case, monkeypatch, *, interruption=False, primary=False, continuation=None):
    """Only the old fill and crash-recovery comparisons use replay economics."""
    _exercise_session(
        case,
        monkeypatch,
        interruption=interruption,
        primary=primary,
        historical=True,
        continuation=continuation,
    )


def _exercise_session(
    case, monkeypatch, *, interruption=False, primary=False, historical=False, continuation=None
):
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as writer

    root = case.root
    elapsed = [0]
    calls = []

    def capture(policy, *, label, output, slot, funding_reader):
        assert slot == case.slot and len(calls) < 10
        calls.append(label)
        receipts, _, now = markets._observations(
            1 + len(calls), slot=slot, funding_cut=markets.C1 + 1200
        )
        if len(calls) == 1:
            receipts["funding"] = change(receipts["funding"], ts=str(round((now - 301) * 1000)))
        receipts["usdc-index"] = change(receipts["usdc-index"], idxPx="1.01")
        case.clock.now = now
        if primary:
            from tests.ops.test_scheduled_funding_source_v1 import collect_primary

            return collect_primary(case, label, output, funding_reader, receipts, policy)
        bodies = {}
        with retain_public_paper_sources_v1(output) as retain:
            for name, response in receipts.items():
                receipts[name] = replace(response, pretrade_decision_id=label + ":" + name)
                bodies[name] = json.dumps(response.payload).encode()
                retain(name, receipts[name], bodies[name])
        return bind_zkp_paper_market_v1(
            receipts,
            policy=policy,
            slot=slot,
            observed_unix=now,
            original_bodies=bodies,
            funding_reader=funding_reader,
        )

    def wait(seconds):
        elapsed[0] += seconds
        if continuation is not None:
            if continuation.done:
                elapsed[0] = 7200
                case.clock.now = continuation.end
            return
        # A current rejection ends this test after its persisted decision.
        # The historical comparisons must still reach a real simulated fill.
        rejected = not historical and any(
            read(p).get("decision_outcome") == "blocked"
            for p in (root / "public").glob("*/result.json")
        )
        if rejected or (root / "opening-fill.json").exists():
            (root / "STOP").touch()

    def revision(args, **kw):
        assert args[-2:] == ["rev-parse", "HEAD"]
        return case.run.sha

    monkeypatch.setattr(paper, "subprocess", SimpleNamespace(check_output=revision))
    if continuation is not None:
        assert historical
        monkeypatch.setattr(paper, "_occupied_market_reader", lambda *a, **kw: continuation)
    monkeypatch.setattr(paper, "_capture", capture)
    monkeypatch.setattr(paper, "time", case.clock.time)
    monkeypatch.setattr(paper, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(paper, "sleep", wait)
    args = ["start", "--run-root", str(root), "--duration-seconds", "7200"]
    if interruption:

        class Interrupted(Exception):
            pass

        write = writer.immutable_json_v1

        def fail(path, data):
            if path.name == "opening-fill.json":
                raise Interrupted
            return write(path, data)

        with monkeypatch.context() as crash:
            crash.setattr(writer, "immutable_json_v1", fail)
            with pytest.raises(Interrupted):
                solo.main(args)
        assert not (root / "opening-fill.json").exists()
        window = (root / "window.json").read_bytes()
        (root / "STOP").touch()
        assert solo.main(["resume", "--run-root", str(root)]) == 0
        assert (root / "window.json").read_bytes() == window
    else:
        assert solo.main(args) == 0
    assert calls.count(root.name + ":0") == 1
    if historical:
        assert (root / "opening-fill.json").is_file()


@pytest.mark.parametrize("primary", [False, True], ids=["prepared", "websocket"])
def test_current_funding_cannot_authorize_scenario_entry(local, monkeypatch, primary):
    from src.ops import opening_funding_ws_v1 as stream

    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    if primary:
        monkeypatch.setattr(stream, "RECEIVER", c.root.parent)
    obs, _, _ = markets._observations(0, slot=c.slot, funding_cut=markets.C1 + 1200)
    row = obs["funding"].payload["data"][0]
    stamp = round(c.clock.time() * 1000)
    sock = Socket(frame(c.slot, stamp, **{k: v for k, v in row.items() if k != "ts"}))
    monkeypatch.setattr(ws, "_connect", lambda: sock)
    _exercise_session(c, monkeypatch, primary=primary)
    assert sock.done.is_set()
    proof = read(c.root / "paper-profile.json")["slot5_initial_funding_v1"]
    if primary:
        assert proof["current"]["source"] == "WEBSOCKET"
        assert proof["funding_sha256"] == proof["current"]["body_sha256"]
    else:
        assert (
            proof["funding_selection"]["selected"]["body_sha256"]
            == sha256((c.packet / "funding.json").read_bytes()).hexdigest()
        )
        assert (
            read(c.root / "initial-result.json")["funding_selection"] == proof["funding_selection"]
        )
    results = [read(p) for p in (c.root / "public").glob("*/result.json")]
    (blocked,) = [r for r in results if r["decision_outcome"] == "blocked"]
    assert {
        "SURVIVAL_GROSS_EDGE_SOURCE_MISSING",
        "SLOT_ENTRY_NO_FLAT_SIGNAL_DURATION",
        "SLOT_ENTRY_NO_FLAT_FORECAST",
    } <= set(blocked["reason"].split(","))
    assert not (c.root / "opening-fill.json").exists()
    outcome = host.read_completion(
        5, c.root, c.cfg, c.run.sha, ws.canonical_digest_v1(c.config), c.run.created
    )
    assert review._paper(c.root, c.cfg, c.run, 5, outcome) == dict(status="NO_FILL", episodes=[])


def frame(slot, stamp, **updates):
    row = dict(
        instId=slot.native_id,
        instType=slot.instrument_type,
        method="current_period",
        fundingRate="0.0007",
        minFundingRate="-0.01",
        maxFundingRate="0.01",
        ts=str(stamp),
        prevFundingTime=str(stamp - 3600000),
        fundingTime=str(stamp + 3600000),
        nextFundingTime=str(stamp + 7200000),
        settFundingRate="0.099",
        settState="settled",
    )
    row.update(updates)
    return json.dumps(dict(arg={"channel": "funding-rate", "instId": slot.native_id}, data=[row]))


class Socket:
    def __init__(self, content=None, *, wrong=False):
        self.content = content
        self.request = None
        self.done = Event()
        self.idle = Event()
        self.wrong = wrong
        self.step = 0

    def send(self, data):
        self.request = json.loads(data)

    def settimeout(self, t):
        assert t == 1

    def recv(self):
        self.step += 1
        if self.step == 1:
            return json.dumps(
                dict(
                    event="subscribe",
                    id="foreign" if self.wrong else self.request["id"],
                    arg=self.request["args"][0],
                    connId="1aa2",
                )
            )
        if self.step == 2 and self.content:
            return self.content
        self.idle.set()
        if not self.done.wait(4):
            raise OSError("timeout")
        return ""

    def abort(self):
        self.done.set()

    def close(self, timeout):
        self.done.set()


@pytest.fixture
def local(job, monkeypatch):
    monkeypatch.setattr(ws, "RECEIVER", job.j.root)
    monkeypatch.setattr(ws, "time_ns", lambda: round(job.clock.time() * ws.NS))
    return job


def configure(c):
    c.config = read(c.profile)
    c.packet = Path(c.config["paper_account_opening"]["market_dir"])
    from tests.ops import test_zkp_lane1_paper_opening_v1 as markets

    c.policy = markets.load_paper_liquidity_policy_v1(markets.REPO)
    c.j.change(
        c.run,
        5,
        "PREPARING",
        "STARTING",
        binding=dict(
            config=c.cfg, scope=host.SCOPE, profile_digest=ws.canonical_digest_v1(c.config)
        ),
    )


def test_ws_can_wake_only_one_authorized_get_and_never_fill(local, monkeypatch):
    c = local
    sock = Socket(frame(c.slot, round(c.clock.time() * 1000) - 500))
    monkeypatch.setattr(ws, "_connect", lambda: sock)
    sleep = prep.sleep

    def wait(n):
        assert sock.idle.wait(2)
        sleep(n)

    monkeypatch.setattr(prep, "sleep", wait)
    assert c.prepare() == 0
    configure(c)
    retry = read(c.packet / "slot5-retry.json")
    confirmation = read(c.packet / "slot5-retry-result.json")
    assert (
        confirmation["decision_sha256"]
        == sha256((c.packet / "slot5-retry.json").read_bytes()).hexdigest()
    )
    assert confirmation["current"]["request_id"] == retry["next_request_id"]
    assert (
        confirmation["current"]["body_sha256"]
        == sha256((c.packet / "funding.json").read_bytes()).hexdigest()
    )
    assert confirmation["generation"] == retry["generation"]
    assert retry["reason"] == "FRESH_WS_HINT"
    assert retry["scope"]["phase"] == "prepare" and retry["scope"]["run_id"] == c.run.id
    assert retry["scope"]["selection_digest"] == c.cfg["n5_source"]["selection_digest"]
    assert c.waits == [2] and len(c.attempts) == 2 and c.attempts[0] == ["funding"]
    assert len(c.attempts[1]) == 13 and c.attempts[1][0] == "funding"
    assert sock.done.is_set() and sock.request["args"] == [
        dict(channel="funding-rate", instId=c.slot.native_id)
    ]
    assert (
        retry["next_request_id"]
        == read(c.packet / "receipts.json")["funding"]["pretrade_decision_id"]
    )
    assert read(c.packet / "funding.json")["data"][0]["fundingRate"] != "0.0007"
    assert not c.root.exists()
    directory = c.root.with_name(c.root.name + "-funding-ws") / retry["generation"]
    sub = directory / "subscription.json"
    assert ws.sha256(sub.read_bytes()).hexdigest() == retry["hint"]["subscription"]
    (event,) = directory.glob("event-*.json")
    assert ws.sha256(event.read_bytes()).hexdigest() == retry["hint"]["frame"]
    assert read(event)["raw"] == sock.content


@pytest.mark.parametrize("bad", ["ack", "drop"])
def test_failed_stream_preserves_timed_get(local, monkeypatch, bad):
    def public():
        if bad == "drop":
            raise OSError("test")
        return Socket(wrong=True)

    monkeypatch.setattr(ws, "_connect", public)
    assert local.prepare() == 0
    configure(local)
    receipt = read(local.packet / "slot5-retry.json")
    assert receipt["reason"] == "TIMER_FALLBACK" and receipt["hint"] is None
    assert len(local.attempts) == 2 and local.waits == [2]


@pytest.mark.parametrize("mode", ["no-budget", "conflict", "foreign", "fresh"])
def test_no_extra_network_permission_from_ws(local, monkeypatch, mode):
    c = local
    if mode == "no-budget":
        monkeypatch.delenv("PT_SLOT5_FUNDING_EXCLUSIVE_RECEIVER")
        monkeypatch.setenv("PT_SLOT2_FUNDING_EXCLUSIVE_RECEIVER", str(c.j.root))
    if mode == "conflict":
        c.j.change(
            c.run,
            2,
            "QUEUED",
            "PREPARING",
            binding={"config": {"native_instrument_id": c.slot.native_id}},
        )
    if mode in ("foreign", "fresh"):
        c.mode = mode
    attempts = []
    monkeypatch.setattr(ws, "_connect", lambda: attempts.append(1))
    if mode == "fresh":
        assert c.prepare() == 0
    else:
        with pytest.raises(SystemExit):
            c.prepare()
    assert len(c.attempts) == 1 and not c.waits and not attempts
    assert not c.root.with_name(c.root.name + "-funding-ws").exists()


@pytest.mark.parametrize(
    "update",
    [
        dict(instId="OTHER"),
        dict(instType="SPOT"),
        dict(method="next_period"),
        dict(ts="bad"),
        dict(prevFundingTime=""),
        dict(fundingRate="NaN"),
        dict(fundingRate="1.0"),
        dict(nextFundingTime="0"),
        dict(fundingTime="1700000000000"),
    ],
)
def test_untrusted_push(local, update):
    h = ws.FundingHints(local.root, local.cfg, local.slot, "prepare")
    with pytest.raises(ValueError):
        ws._hint(
            frame(local.slot, 1700000000000, **update), h.arg, h.scope["kind"], 1700000000 * ws.NS
        )


def test_cannot_rebind_or_read_another_job(local):
    c = local
    for lane in (1, 2, 3, 4):
        with pytest.raises(ValueError):
            ws.FundingHints(
                c.root,
                dict(c.cfg, lane=f"LANE_{lane}"),
                replace(c.slot, lane_id=f"LANE_{lane}"),
                "prepare",
            )
    for changes in (
        dict(surface="SHADOW"),
        dict(authority="LIVE"),
        dict(session_id="other"),
        dict(canonical_instrument_id="other"),
        dict(n5_source=dict(c.cfg["n5_source"], transition_id="foreign")),
    ):
        with pytest.raises(ValueError):
            ws.FundingHints(c.root, dict(c.cfg, **changes), c.slot, "prepare")
    with pytest.raises(ValueError, match="WS_JOB"):
        ws.FundingHints(c.root, c.cfg, c.slot, "run")
    with pytest.raises(ValueError, match="WS_SCOPE"):
        ws.FundingHints(c.root, c.cfg, replace(c.slot, instrument_type="FUTURES"), "prepare")
    assert not c.root.exists()


def test_ack_generations_clock_and_coalescing(local, monkeypatch):
    c = local
    h = ws.FundingHints(c.root, c.cfg, c.slot, "prepare")
    other = ws.FundingHints(c.root, c.cfg, c.slot, "prepare")
    raw = frame(c.slot, 1700000000000)
    t = 1700000000 * ws.NS
    monkeypatch.setattr(ws, "time_ns", lambda: t + ws.NS)
    with pytest.raises(ValueError):
        h._push(raw, t)
    ack = json.dumps(dict(id=h.generation, event="subscribe", arg=h.arg, connId="id"))
    with pytest.raises(ValueError, match="ACK"):
        other._accept(ack, t)
    h._accept(ack, t)
    with pytest.raises(ValueError, match="DUPLICATE"):
        h._push(raw.replace('"ts":', '"ts":"1","ts":'), t)
    h._push(raw, t)
    h._push(raw, t + 1)
    h._push(frame(c.slot, 1699999999999), t + 1)
    assert h.take(t) is None
    assert h.take(t + 15 * ws.NS)["generation"] == h.generation
    assert h.take(t + 15 * ws.NS) is None
    h._push(frame(c.slot, 1700000000001), t + 1000000)
    assert h.take(t + 15 * ws.NS + 1000001) is None
    h.stop.set()
    with pytest.raises(ValueError):
        h._push(raw, t)


@pytest.mark.parametrize("restart", [False, True])
def test_actual_session_and_learning_boundary(local, monkeypatch, restart):
    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    generations = []

    def connect():
        sock = Socket(frame(c.slot, round(c.clock.time() * 1000) - 1000))
        generations.append(sock)
        return sock

    monkeypatch.setattr(ws, "_connect", connect)
    run_session(c, monkeypatch, interruption=restart)
    assert len(generations) == 1 + restart and all(s.done.is_set() for s in generations)
    assert len({s.request["id"] for s in generations}) == len(generations)
    profile = read(c.root / "paper-profile.json")
    assert profile["authority"] == "NONE"
    assert "slot2_initial_funding_v1" not in profile and "slot5_initial_funding_v1" in profile
    outcome = host.read_completion(
        5, c.root, c.cfg, c.run.sha, ws.canonical_digest_v1(c.config), c.run.created
    )
    assert review._paper(c.root, c.cfg, c.run, 5, outcome) == dict(
        status="OPEN_POSITION_ONLY", episodes=[]
    )
    assert not list(c.root.rglob("*funding-ws*"))
    result = c.root / "initial-result.json"
    assert read(result)["slot5_initial_funding_digest"] == ws.canonical_digest_v1(
        profile["slot5_initial_funding_v1"]
    )
    if restart:
        result.write_bytes(
            ws.canonical_bytes_v1(dict(read(result), slot5_initial_funding_digest="0" * 64))
        )
    else:
        (c.packet / "usdc-index.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        host.read_completion(
            5, c.root, c.cfg, c.run.sha, ws.canonical_digest_v1(c.config), c.run.created
        )


def test_running_hint_only_compares_actual_get(local, monkeypatch):
    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    packet = snapshot(c, age=0.5)
    stamp = round((packet[2] - 1) * 1000)
    monkeypatch.setattr(
        ws, "time_ns", lambda: round(packet[2] * ws.NS) if sock.idle.is_set() else stamp * 1000000
    )
    sock = Socket(frame(c.slot, stamp))
    monkeypatch.setattr(ws, "_connect", lambda: sock)
    with ws.observe(c.root, c.config, c.slot, "run") as h:
        assert sock.idle.wait(2)
        market = bind(c, ws.ObservedReader(reader(c), h), packet)
        assert market.funding_selection is None
        assert market.original_bodies["funding"] == packet[1]["funding"]
    (path,) = h.folder.glob("comparison-*.json")
    result = read(path)
    assert result["comparison"] == "CAUGHT_UP" and result["authority"] == "NONE"
    assert result["current"]["body_sha256"] == market.source_hashes["funding"]
    assert result["hint"]["generation"] == h.generation


@pytest.mark.parametrize("damage", ["ack", "frame", "other-phase", "conflict", "expired"])
def test_verify_before_attribution(local, damage):
    c = local
    h = ws.FundingHints(c.root, c.cfg, c.slot, "prepare")
    t = ws.time_ns()
    stamp = t // 1000000
    h._accept(json.dumps(dict(id=h.generation, event="subscribe", arg=h.arg, connId="a")), t)
    h._push(frame(c.slot, stamp), t)
    hint = h.take(t)
    ws._verify_hint(h.folder, h.scope, hint, t)
    if damage == "conflict":
        with pytest.raises(ValueError, match="CONFLICT"):
            h._push(frame(c.slot, stamp, fundingRate="0.001"), t)
        return
    if damage in ("ack", "frame"):
        path = h.folder / ("subscription.json" if damage == "ack" else f"event-{stamp}.json")
        path.write_bytes(b"{}")
    scope = dict(h.scope, phase="run") if damage == "other-phase" else h.scope
    with pytest.raises(ValueError, match="DIGEST|ATTRIBUTION"):
        ws._verify_hint(h.folder, scope, hint, hint["expires_ns"] + 1 if damage == "expired" else t)


@pytest.mark.parametrize("action", ["next", "limit", "stop"])
def test_older_snapshot_defers_only_bounded_retry(local, monkeypatch, action):
    c = local
    start = c.clock.now
    sock = Socket(frame(c.slot, round(start * 1000) - 301000))
    monkeypatch.setattr(ws, "_connect", lambda: sock)
    wait = prep.sleep
    actual = ws.FundingHints.start
    elapsed = []

    def start_stream(h):
        actual(h)
        assert sock.idle.wait(2)

        def advance(seconds):
            elapsed.append(seconds)
            c.clock.now += seconds
            if action == "next":
                h._push(frame(c.slot, round(c.clock.now * 1000) - 50), ws.time_ns())
            if action == "stop":
                c.root.mkdir()
                (c.root / "STOP").touch()

        monkeypatch.setattr(h.changed, "wait", advance)

    def sync_wait(seconds):
        assert sock.idle.wait(2)
        wait(seconds)

    monkeypatch.setattr(ws.FundingHints, "start", start_stream)
    monkeypatch.setattr(prep, "sleep", sync_wait)
    if action == "stop":
        with pytest.raises(SystemExit):
            c.prepare()
        assert len(c.attempts) == 1 and not c.profile.exists()
    elif action == "limit":
        # The old test packet is late at 90 s and cannot open an account.
        with pytest.raises(SystemExit):
            c.prepare()
        assert sum(elapsed) == 88 and len(c.attempts) == 2 and not c.profile.exists()
        (retry,) = c.profile.parent.glob("opening-market-*/slot5-retry.json")
        assert read(retry)["reason"] == "TIMER_FALLBACK"
    else:
        assert c.prepare() == 0
        configure(c)
        assert elapsed == [2] and len(c.attempts) == 2
        assert read(c.packet / "slot5-retry.json")["reason"] == "FRESH_WS_HINT"
    assert sock.done.is_set()


@pytest.mark.parametrize("age,compared", [(181, "GET_BEHIND"), (0.5, "CAUGHT_UP")])
def test_comparison_distinguishes_selected_and_actual_get(local, monkeypatch, age, compared):
    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    packet = snapshot(c, age=age)
    folder = c.root.with_name(c.root.name + "-inputs")
    with retain_public_paper_sources_v1(folder) as retain:
        for name, response in packet[0].items():
            retain(name, response, packet[1][name])
    stamp = round((packet[2] - 1) * 1000)
    monkeypatch.setattr(
        ws, "time_ns", lambda: round(packet[2] * ws.NS) if sock.idle.is_set() else stamp * 1000000
    )
    sock = Socket(frame(c.slot, stamp))
    monkeypatch.setattr(ws, "_connect", lambda: sock)
    with ws.observe(c.root, c.config, c.slot, "run") as h:
        assert sock.idle.wait(2)
        market = bind(c, ws.ObservedReader(reader(c), h), packet)
    (path,) = h.folder.glob("comparison-*.json")
    result = read(path)
    assert ws.verify_comparison(c.root, c.config, c.slot, path) == result
    assert result["selected_from"] == ("OPENING_GET" if age == 181 else "CURRENT_GET")
    path.write_bytes(ws.canonical_bytes_v1(dict(result, selected_from="EARLIER_GET_SAME_SESSION")))
    with pytest.raises(ValueError, match="WS_MEANING"):
        ws.verify_comparison(c.root, c.config, c.slot, path)
    assert result["comparison"] == compared
    assert result["scope"] == h.scope and result["generation"] == h.generation
    assert result["current"]["request_id"] == c.root.name + ":0:funding"
    chosen = result["selected_get"]
    if age == 181:
        assert result["used_prior_get"]
        assert chosen == market.funding_selection.selected.reference()
        assert chosen["request_id"] != result["current"]["request_id"]
    else:
        assert not result["used_prior_get"] and chosen == result["current"]


@pytest.mark.parametrize("direction", [1, -1])
def test_push_never_books_or_allows_early_reversal(local, direction):
    from decimal import Decimal
    from tests.ops import test_zkp_lane1_paper_opening_v1 as markets

    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
        ZkpPaperContinuationV1,
    )

    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    h = ws.FundingHints(c.root, c.config, c.slot, "run")
    h._accept(
        json.dumps(dict(id=h.generation, event="subscribe", arg=h.arg, connId="b")), ws.time_ns()
    )
    observed = ws.ObservedReader(Slot5FundingReader(c.root.name, c.slot), h)
    args = dict(root=c.root, repo=markets.REPO, revision=c.run.sha, slot=c.slot)

    def packet(step, **changes):
        sources, _, now = markets._observations(
            step, slot=c.slot, direction=direction, funding_cut=markets.C1 + 120, **changes
        )
        c.clock.now = now - 0.5
        if step in (29, 30):
            h._push(frame(c.slot, round(c.clock.now * 1000)), ws.time_ns())
        sources = {
            k: replace(r, pretrade_decision_id=f"{c.root.name}:{step}:{k}")
            for k, r in sources.items()
        }
        bodies = {k: json.dumps(r.payload).encode() for k, r in sources.items()}
        c.clock.now = now
        return bind(c, observed, (sources, bodies, now))

    def apply(session, market):
        return session.step_v1(market, clock=lambda: market.observed_unix + 0.01)

    def restore():
        return ZkpPaperContinuationV1(**args, resume_slot2=True)

    opening = ZkpPaperEntryV1(**args, initial_market=packet(0), duration=7200)
    for step in range(7):
        first = apply(opening, packet(step))
        if first["status"] == "FIRST_FILL_BOOKED":
            break
    assert first["status"] == "FIRST_FILL_BOOKED"
    session = restore()
    assert apply(session, packet(28, price=packet(step + 1).mark))["status"] == "WAIT"
    price = markets._against_position(session.cursor_root, direction)
    incomplete = packet(29, price=price, depth=1000, settled_rate="")
    assert apply(session, incomplete)["status"] == "FUNDING_WAIT"
    assert not session.accounting.funding_events and len(session.fills) == 1
    complete = packet(30, price=price, depth=1000, settled_rate="0.0012")
    receipt = apply(session, complete)
    assert (
        receipt["status"] == "FUNDING_BOOKED"
        and receipt["terms"]["episode_id"] == first["episode_id"]
    )
    assert Decimal(receipt["amount_usdt"]) * direction < 0 and len(session.fills) == 1
    reopened = restore()
    assert reopened.last_funding == receipt
    assert apply(reopened, complete)["status"] == "NET_REVERSAL_BOOKED"
    assert len(restore().accounting.funding_events) == 1
    h._drain()
    assert len(list(h.folder.glob("comparison-*.json"))) == 2


def test_same_instrument_never_admits_slot2_receipt_or_recovery(local):
    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    receipts, bodies, now = snapshot(c, age=1)
    source = reader(c)
    with pytest.raises(ValueError, match="SLOT5_FUNDING_ARCHIVE_SCOPE_MISMATCH"):
        source.restore(c.root.with_name(c.run.session(2)), now)
    receipts["funding"] = replace(
        receipts["funding"], pretrade_decision_id=c.run.session(2) + ":0:funding"
    )
    with pytest.raises(ValueError, match="SLOT5_FUNDING_CAPTURE_MISMATCH"):
        source.choose(receipts, bodies, now)
    assert source.latest is None


@pytest.mark.parametrize("problem", ["conflict", "reused", "future_period", "expired"])
def test_opening_proof_is_one_shot_and_period_bound(local, problem):
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import require_fresh

    c = local
    c.mode = "fresh"
    assert c.prepare() == 0
    configure(c)
    source = reader(c)
    original = read(c.packet / "funding.json")["data"][0]
    if problem == "conflict":
        packet = snapshot(c, ts=original["ts"], fundingRate="0.00087")
        with pytest.raises(ValueError, match="SLOT5_FUNDING_CONFLICT"):
            bind(c, source, packet)
    elif problem == "future_period":
        packet = snapshot(c, prevFundingTime=str(int(original["ts"]) + 1000))
        with pytest.raises(ValueError, match="SLOT5_OPENING_TERMS_OR_CLOCK"):
            bind(c, source, packet)
    else:
        packet = snapshot(c, age=179)
        market = bind(c, source, packet)
        if problem == "reused":
            with pytest.raises(ValueError, match="SLOT5_FUNDING_ALREADY_CONSUMED"):
                bind(c, source, packet)
        else:
            require_fresh(market, packet[2] + 1)
            with pytest.raises(ValueError, match="SLOT5_FUNDING_EXPIRED"):
                require_fresh(market, packet[2] + 1.001)


@pytest.mark.parametrize(
    "mode", ["normal", "stale", "tamper", "corrupt", "disconnect", "session", "session-restart"]
)
def test_scheduled_primary_funding(local, monkeypatch, mode):
    import sys
    from tests.ops.test_scheduled_funding_source_v1 import assert_paper

    assert_paper(local, monkeypatch, sys.modules[__name__], mode)


def test_reconnect_after_failed_ack(local, monkeypatch):
    import sys
    from tests.ops.test_paper_market_supply_v1 import assert_reconnect

    assert_reconnect(local, monkeypatch, sys.modules[__name__])


@pytest.mark.parametrize(
    "mode", ["session", "session-restart", "stale", "tamper", "corrupt", "disconnect"]
)
def test_independent_primary_funding(env, approved, monkeypatch, mode):
    import sys
    from tests.ops.test_slot5_paper_preparation_v1 import preparation_inputs
    from tests.ops.test_scheduled_funding_source_v1 import assert_paper

    case = preparation_inputs(env, approved, monkeypatch, independent=True)
    monkeypatch.setattr(ws, "time_ns", lambda: round(case.clock.time() * ws.NS))
    assert_paper(case, monkeypatch, sys.modules[__name__], mode, independent=True)
