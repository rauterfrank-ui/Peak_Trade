"""Private, offline tapes. The two event clocks are deliberately different."""

from copy import deepcopy
from types import SimpleNamespace
import pytest

from scripts.ops import offline_schedule_stream_v1 as stream
from tests.learning import test_stunde_null_schedule_stream_v1 as legacy
from tests.learning.test_stunde_null_schedule_stream_v1 import (
    example as example,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
p, x, N = legacy.p, legacy.x, legacy.N
fresh = p.fresh


def index(at, latency=0):
    return legacy.record(
        at + latency, "index", data=[dict(ts=str(at // p.MS), instId=x.INDEX, idxPx="0.11")]
    )


def split(example):
    case, policy, raw = deepcopy(example)
    policy["freshness"]["xperp_source"] = fresh.INDEPENDENT_STREAM
    return case, policy, raw


def state_at(example, t):
    case, policy, _ = split(example)
    state = fresh.Capture(case, policy, t)
    state.events["index"] = t
    assert state.gaps["index"] == 3 * N
    return state


def read(replay, state, role, when, until):
    return replay.projection.page(legacy.request(role), when, until, replay.take, state)


def test_index_accumulates_while_book_waits(example):
    t = example[2]["start"]
    state = state_at(example, t)
    tape = legacy.ack(t) + [
        index(t + N),
        index(t + 3 * N, 10 * p.MS),
        index(t + 4 * N),
        legacy.book(t + 5 * N),
    ]
    replay = stream.Replay(x.NATIVE, tape)
    b = read(replay, state, "book", t, t + 6 * N)
    assert b["received"] == t + 5 * N and not replay.tape
    page = read(replay, state, "index", t + 5 * N, t + 6 * N)
    assert page["received"] == t + 5 * N and page["wire_ns"] == t + 3 * N + 10 * p.MS
    assert state.inspect(page, legacy.request("index"))
    assert state.events["index"] == t + 3 * N
    later = read(replay, state, "index", t + 5 * N + 1, t + 6 * N)
    assert later["wire_ns"] == t + 4 * N
    assert state.inspect(later, legacy.request("index"))
    assert not replay.projection.indices
    with pytest.raises(ValueError):
        read(replay, state, "index", t + 5 * N + 2, t + 6 * N)
    old = stream.Replay(x.NATIVE, tape)
    read(old, None, "book", t, t + 6 * N)
    original = read(old, None, "index", t + 5 * N, t + 6 * N)
    assert "wire_ns" not in original and original["body"] == later["body"]


def test_true_gap_does_not_bridge_or_change_threshold(example):
    t = example[2]["start"]
    state = state_at(example, t)
    replay = stream.Replay(x.NATIVE, legacy.ack(t) + [index(t + 3 * N + p.MS), index(t + 4 * N)])
    page = read(replay, state, "index", t + 4 * N, t + 5 * N)
    with pytest.raises(fresh.Gap) as error:
        state.inspect(page, legacy.request("index"))
    assert error.value.distance == 3 * N + p.MS and error.value.limit == 3 * N
    assert state.events["index"] == t


def test_receipt_not_event_controls_availability(example):
    t = example[2]["start"]
    state = state_at(example, t)
    tape = legacy.ack(t) + [index(t + N), index(t + 2 * N, 2 * N)]
    replay = stream.Replay(x.NATIVE, tape)
    first = read(replay, state, "index", t + 3 * N, t + 5 * N)
    assert first["wire_ns"] == t + N and len(replay.tape) == 1
    assert state.inspect(first, legacy.request("index"))
    with pytest.raises(ValueError):
        read(replay, state, "index", t + 3 * N, t + 4 * N)
    assert len(replay.tape) == 1
    next_page = read(replay, state, "index", t + 3 * N, t + 4 * N + 1)
    assert next_page["received"] == next_page["wire_ns"] == t + 4 * N


def test_expired_price_still_rejected(example):
    t = example[2]["start"]
    state = state_at(example, t)
    replay = stream.Replay(x.NATIVE, legacy.ack(t) + [index(t + N)])
    page = read(replay, state, "index", t + N + fresh.PRICE_NS + 1, t + 8 * N)
    assert not state.inspect(page, legacy.request("index"))
    assert state.events["index"] == t and state.count == 1


def materialize(example):
    case, policy, raw = split(example)
    state = fresh.Capture(case, policy, raw["start"])
    replay = stream.Replay(x.NATIVE, raw["stream"])
    for i, req in enumerate(p._requests(x.NATIVE, case["requested_ns"] // p.s.MIN * p.s.MIN, 5)):
        req = stream.route(req)
        page = raw["pages"][i]
        if req[0] in stream.CHANNEL:
            page = raw["pages"][i] = read(
                replay, state, req[0], page["sent"], state.deadline(req[0])
            )
        assert state.inspect(page, req)
    return case, policy, raw


def test_cold_replay_and_price_consumer(example, monkeypatch):
    case, policy, raw = materialize(example)
    seen = []

    cycle = p.run_first_entry_mark_cycle_v2

    def observe(**kw):
        seen.append(kw["index_acquired_at_utc"])
        return cycle(**kw)

    monkeypatch.setattr(p, "run_first_entry_mark_cycle_v2", observe)
    _, frames, _, _ = p._inputs(case, policy, raw, p.clock())
    clocks = [r["wire_ns"] for r in raw["pages"] if r["role"] == "index"]
    assert [r["index_known"] for r in frames] == clocks
    proof, rows = p.derive(case, policy, raw, lambda: None)
    # The canonical consumer stops at the first confirmed direction.
    decisions = proof["forecast"]["decisions"]
    assert len(decisions) == 3
    assert seen == [p.ctx._iso(t) for t in clocks[: len(decisions)]]
    assert p.derive(case, policy, raw, lambda: None, saved=proof, cutoff=p.clock()) == (proof, rows)


@pytest.mark.parametrize("fault", ["wire", "body", "tape", "mode", "missing", "future"])
def test_no_relabelled_replay(example, fault):
    case, policy, raw = materialize(example)
    page = raw["pages"][8]
    if fault == "wire":
        page["wire_ns"] -= 1
    elif fault == "body":
        page["body"] = raw["pages"][11]["body"]
    elif fault == "tape":
        raw["stream"][3]["received"] += 1
    elif fault == "mode":
        policy["freshness"]["xperp_source"] = fresh.STREAM
    elif fault == "missing":
        del page["wire_ns"]
    else:
        page["wire_ns"] = page["received"] + 1
    with pytest.raises(ValueError):
        p._inputs(case, policy, raw, p.clock())


def test_independent_stream_does_not_spend_http_spacing(example, monkeypatch):
    case, policy, _ = split(example)
    calls = []

    class Reader:
        def __init__(self, native, tape, clock, guard, state):
            assert state.independent_stream

        def page(self, req, sent, until):
            calls.append(req[0])
            return {}

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(stream, "Reader", Reader)
    requests = [legacy.request("book"), legacy.request("index")]
    monkeypatch.setattr(p, "_requests", lambda *a: requests)
    monkeypatch.setattr(fresh.Capture, "inspect", lambda *a: True)
    p._capture(
        case, policy, lambda: None, limiter=SimpleNamespace(wait=lambda: pytest.fail("HTTP"))
    )
    assert calls == ["book", "index", "closed"]


def test_book_first_causal_replay(example):
    case, policy, raw = materialize(example)
    old = deepcopy(raw)
    policy["freshness"]["xperp_source"] = fresh.BOOK_FIRST
    with pytest.raises(ValueError):
        p._inputs(case, policy, old, p.clock())
    pages = raw["pages"]
    pages.insert(5, pages.pop(7))
    first = pages[5]["received"]
    for row in pages[6:8]:
        row["sent"] = row["received"] = first
    requests = p.requests_for(x.NATIVE, case["requested_ns"], policy)
    assert [r[0] for r in requests[5:10]] == ["book", "ticker", "oi", "index", "mark"]
    assert p.requests_for("ADA-USDT-SWAP", x.START, policy) == list(
        p._requests("ADA-USDT-SWAP", x.START, 5)
    )
    data, frames, _, _ = p._inputs(case, policy, raw, p.clock())
    assert len(frames) == 5 and all(f["known"] >= pages[7]["received"] for f in frames)
    assert data["oi"] == fresh.rows(pages[7]["body"])[0]
    proof, rows = p.derive(case, policy, raw, lambda: None)
    assert p.derive(case, policy, raw, lambda: None, saved=proof, cutoff=p.clock()) == (proof, rows)
    for fault in ("late", "missing", "relabel", "wire", "prior"):
        bad = deepcopy(raw)
        profile = deepcopy(policy)
        if fault == "late":
            bad["pages"][7]["received"] = pages[9]["received"] + 1
        if fault == "missing":
            bad["pages"].pop(7)
        if fault == "relabel":
            profile["freshness"]["xperp_source"] = fresh.INDEPENDENT_STREAM
        if fault == "wire":
            bad["pages"][8]["wire_ns"] += 1
        if fault == "prior":
            bad["pages"][5]["received"] -= 1
        with pytest.raises(ValueError):
            p._inputs(case, profile, bad, p.clock())
