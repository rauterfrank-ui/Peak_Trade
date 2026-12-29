"""Exercise the actual v1 receipts and public market owners with a simulated transport."""

from dataclasses import asdict, replace
from decimal import Decimal
from hashlib import sha256
import json
import shutil
from datetime import datetime, timezone

import pytest

from scripts.ops.scheduled_test_slots_v1 import public_observation as source
from src.learning import stunde_null_slot3_followup_v1 as follow
from tests.learning.test_stunde_null_slot3_public_v1 import (
    ALL,
    NOW,
    approved as approved,
    case as case,
    env as env,
    five as five,
    intake,
    n1_path_reservation as n1_path_reservation,
    plan,
    public,
)
from tests.ops import test_slot3_prelearning_v1 as fixture
from tests.ops.test_zkp_lane1_paper_opening_v1 import _observations

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
RULE = intake.digest_v1(dict(feature="spread", horizon_seconds=60))


@pytest.fixture
def study(five, monkeypatch):
    c = five
    c.offset = 0
    c.mode = "LEARNING"
    c.stamps = {}
    c.job = lambda name: intake._path(c.store, c.run, name + ".json")
    c.book = lambda i: intake._path(c.base, c.run, f"book-{i}.json")
    monkeypatch.setattr(intake, "_stamp", lambda p: c.stamps[p])
    return c


def at(c, t):
    c.clock.now = NOW + c.offset + t
    return c.clock.time_ns()


def save(c, path, data, t):
    intake._save(path, data)
    c.stamps[path] = at(c, t)


def capture(
    c,
    monkeypatch,
    i,
    measurement,
    *,
    ticks=1,
    minimum=1,
    depth=100,
    offset=0,
    thin=None,
    generation=None,
):
    """Use the existing test GET boundary with a new session, ack, frame and clock."""
    scope = measurement["scope"]
    slot = intake.RankedPaperSlotV1(
        "LANE_3",
        scope["native"],
        scope["instrument"],
        scope["instrument"].split(":")[2],
        "USDT",
        "SWAP",
    )

    def book(slot, spread_ticks):
        rows, policy, now = _observations(
            c.offset // 2 + 5 * i,
            slot=slot,
            price=Decimal("0.0335"),
            minimum=minimum,
            depth=depth,
            spread_ticks=ticks,
            book_offset=Decimal(offset) / 10000,
        )
        if thin:
            rows["book"].payload["data"][0][thin].pop()
        return rows, policy, now

    monkeypatch.setattr(fixture, "_observations", book)
    c.clock.calls.clear()
    market = source._capture(slot, scope["session"])
    assert len(c.clock.calls) == 13
    stamp = c.clock.time_ns()
    generation = generation or f"{c.run.id * 10 + i:032x}"
    arg = dict(channel="mark-price", instId=slot.native_id)
    ack = json.dumps(dict(event="subscribe", arg=arg, id=generation, connId="one"))
    request = json.dumps(dict(id=generation, op="subscribe", args=[arg]))
    sub = intake.Slot3SubscriptionV1(
        slot,
        scope["selection"],
        scope["transition"],
        scope["session"],
        source.ws.EEA_PUBLIC_WS_BASE,
        generation,
        "one",
        ack,
        stamp,
        10,
        request,
    )
    raw = json.dumps(
        dict(
            arg=arg,
            data=[
                dict(
                    instType="SWAP",
                    instId=slot.native_id,
                    markPx="0.03361",
                    ts=str((NOW + c.offset + 2 + 10 * i) * 1000),
                )
            ],
        )
    )
    frame = intake.Slot3MarkFrameV1(
        sub.digest, "LANE_3", "one", generation, raw, sha256(raw.encode()).hexdigest(), stamp, 11
    )
    if i == 0:
        c.observer.handoff(sub, frame, context=market)
        c.stamps[public._paths(c.base, c.run)[1]] = at(c, 3)
        return
    packet = dict(
        plan=intake.digest_v1(measurement),
        subscription=asdict(sub),
        frame=asdict(frame),
        sources=intake._record(market),
        observed=market.observed_unix,
        checked_ns=stamp,
    )
    save(c, c.book(i), packet, 10 * i + 3)


def poll(c, t):
    return follow.advance(
        c.base,
        c.run,
        c.frozen,
        plan_pin=c.frozen["sha256"],
        mode=c.mode,
        receipt_pin=c.receipt,
        cutoff_ns=at(c, t),
    )


def start(c, mp, comparison=RULE, **options):
    at(c, 1)
    n = plan(c, c.mode)
    c.frozen = public.study_plan(
        c.base, c.run, n, nomination_pin=n["sha256"], mode=c.mode, comparison_pin=comparison
    )
    at(c, 1.05)
    c.observer = intake.ScheduledSlot3ObservationV1(c.base, c.run)
    path, _, result = public._paths(c.base, c.run)
    c.stamps[path] = at(c, 1.1)
    capture(c, mp, 0, c.observer.plan, **options)
    at(c, 4)
    c.receipt = intake.before_learning(c.base, c.store, c.run)["receipt"]
    c.stamps[result] = at(c, 4)
    return poll(c, 4)


def complete(c, mp, books, **kw):
    state = start(c, mp, **books[0], **kw)
    for i in (1, 2):
        t = 4 + (i - 1) * 10
        assert state["body"]["status"] == "JOB_PROPOSED"
        job = state["body"]["proposal"]
        save(c, c.job(f"job-{i}"), job, t)
        pending = poll(c, t)["body"]
        assert pending["status"] == "WAITING_FOR_BOOK"
        capture(c, mp, i, pending["measurement_plan"], **books[i])
        assert poll(c, t + 9)["body"]["status"] == "WAITING_FOR_KNOWLEDGE"
        result = poll(c, t + 10)["body"]
        assert result["status"] == "ANSWER_PROPOSED"
        answer = result["proposal"]
        assert answer["job"] == intake.digest_v1(job)
        save(c, c.job(f"answer-{i}"), answer, t + 10)
        state = poll(c, t + 10)
        if i == 1:
            assert state["body"]["proposal"]["parent"] == intake.digest_v1(answer)
            assert state["body"]["proposal"]["reference"] == answer["measurement"]
            assert state["body"]["proposal"]["target"] == answer["with_return"]
    assert state["body"]["status"] == "RESEARCH_VERIFIED"
    assert "proposal" not in state["body"] and not c.job("job-3").exists()
    assert state == poll(c, 25)
    return state


CASES = {
    "normal": ([{}] * 3, ("V05", "REPEATED", "V05", "REPEATED", "V05")),
    "spread": (
        [dict(ticks=15), {}, dict(ticks=15)],
        ("V04", "CONTRADICTED", "V05", "REPEATED", "V04"),
    ),
    "depth": (
        [dict(minimum=110, depth=n) for n in (100, 2500, 100)],
        ("V07", "CONTRADICTED", "V05", "CONTRADICTED", "V07"),
    ),
    "both": (
        [dict(minimum=110, ticks=15), dict(minimum=110), dict(minimum=110, depth=2500)],
        ("V04", "CONTRADICTED", "V07", "CONTRADICTED", "V05"),
    ),
    "price": (
        [dict(minimum=10, offset=4), dict(minimum=10, depth=0), dict(minimum=10)],
        ("V08", "INCONCLUSIVE", "V07", "CONTRADICTED", "V05"),
    ),
    "volume": ([dict(depth=2500, minimum=2000)] * 3, ("V09", "REPEATED", "V09", "REPEATED", "V09")),
}


@pytest.mark.parametrize("name", CASES)
def test_returns(study, monkeypatch, name):
    c = study
    books, expected = CASES[name]
    result = complete(c, monkeypatch, books)
    body = result["body"]
    a, b = body["rounds"]
    assert (a["target"], a["verdict"], b["target"], b["verdict"], b["next_target"]) == expected
    assert a["choice_changed"] is (a["target"] != b["target"])
    sample = body["initial"]
    assert Decimal(sample["ws_mark"]) == Decimal("0.03361")
    assert Decimal(sample["paper_mark"]) == Decimal("0.03350")
    if name == "both":
        assert sample["findings"] == ["V04", "V07"]
    if name == "volume":
        assert Decimal(sample["metrics"]["adv_participation"]) > Decimal("0.10")
    if name == "normal":
        assert not sample["findings"]
        assert (
            Decimal(sample["metrics"]["slippage_bps"])
            == Decimal("0.00001") / Decimal("0.03350") * 10000
        )
    readers = [
        follow.read_result(
            c.base,
            c.run,
            c.frozen,
            slot=i,
            result_pin=result["sha256"],
            plan_pin=c.frozen["sha256"],
            mode=c.mode,
            receipt_pin=c.receipt,
            cutoff_ns=at(c, 25),
        )["body"]
        for i in ALL
    ]
    assert len({r["consumer"]["session"] for r in readers}) == 5
    assert len({r["consumer"]["case"] for r in readers}) == 1
    assert all(
        r["study"] == result["sha256"]
        and r["measurement"] == body["last"]
        and r["fill_source"] == "NO_FILL"
        and not r["training_allowed"]
        for r in readers
    )


@pytest.mark.parametrize("thin", ["bids", "asks"])
def test_missing_side(study, monkeypatch, thin):
    sample = start(study, monkeypatch, minimum=10, thin=thin)["body"]["initial"]
    assert sample["findings"] == ["V07"]
    prices = sample["metrics"]
    assert (prices["open_price_usdt"] is None) == (thin == "asks")
    assert (prices["close_price_usdt"] is None) == (thin == "bids")


def test_exact_spread_is_not_a_breach(study, monkeypatch):
    state = start(study, monkeypatch, ticks=4, offset=-15)["body"]
    assert Decimal(state["initial"]["metrics"]["spread_bps"]) == 25
    assert state["proposal"]["target"] == "V05"


def new_run(c):
    c.offset = 30
    c.run = replace(c.run, id=c.run.id + 1, created=NOW + c.offset)
    queue = public.journal.Journal(c.base / "receiver")
    public.journal.time.now = c.run.created + 1
    queue.enqueue(c.run, requested=ALL)
    dest = c.capture.parent.parent / str(c.run.id)
    shutil.copytree(c.capture.parent, dest)
    path = dest / "generation.json"
    gen = json.loads(path.read_bytes())
    gen["identity"] = c.run.identity()
    path.write_text(json.dumps(gen))
    path = dest / gen["folder"] / "market-capture.json"
    metadata = json.loads(path.read_bytes())
    metadata.update(
        started_at_utc=datetime.fromtimestamp(c.run.created, timezone.utc).isoformat(),
        final_observed_unix=c.run.created,
    )
    path.write_text(json.dumps(metadata))


def test_new_mandate(study, monkeypatch):
    c = study
    old = complete(c, monkeypatch, CASES["spread"][0])
    args = dict(previous_pin=old["sha256"], comparison_pin=RULE)
    archive = c.base.parent / "offline-return.json"
    intake._save(archive, old)
    old = intake.read_v1(archive)
    bound = follow.continuation_pin(old, **args)
    assert old["body"]["rounds"][1]["next_target"] == "V04"
    with pytest.raises(ValueError):
        follow.compare_later(old, old, current_pin=old["sha256"], **args)
    new_run(c)
    new = start(c, monkeypatch, comparison=bound)
    compared = follow.compare_later(old, new, current_pin=new["sha256"], **args)["body"]
    assert compared["source_answer"] == old["body"]["rounds"][1]["answer"]
    assert compared["target"] == "V04" and compared["verdict"] == "CONTRADICTED"
    assert new["body"]["proposal"]["target"] == "V05"
    assert not c.job("job-1").exists()
    with pytest.raises(ValueError):
        follow.compare_later(
            old, new, current_pin=new["sha256"], **(args | dict(comparison_pin="a" * 64))
        )


def test_window_restart_and_no_third(study, monkeypatch):
    c = study
    c.mode = "TEST"
    result = complete(c, monkeypatch, CASES["spread"][0])
    assert result["body"]["mode"] == "TEST"
    new = c.book(3)
    save(c, new, dict(invalid=True), 26)
    with pytest.raises(ValueError, match="SLOT3_CHAIN"):
        poll(c, 27)


@pytest.mark.parametrize("stage", ["no_job", "no_book", "no_second"])
def test_expiry(study, monkeypatch, stage):
    c = study
    first = start(c, monkeypatch)["body"]["proposal"]
    if stage != "no_job":
        save(c, c.job("job-1"), first, 4)
        if stage == "no_second":
            capture(c, monkeypatch, 1, poll(c, 5)["body"]["measurement_plan"])
            save(c, c.job("answer-1"), poll(c, 14)["body"]["proposal"], 14)
    closed = poll(c, 3600)["body"]
    assert closed["status"] == "WINDOW_CLOSED" and "proposal" not in closed
    assert sum("answer" in x for x in closed["rounds"]) == int(stage == "no_second")
    assert not c.job("job-2").exists()


@pytest.mark.parametrize(
    "attack",
    [
        "pause",
        "orphan",
        "quantity",
        "foreign",
        "clock",
        "reuse",
        "answer",
        "early",
        "order",
        "missing",
        "changed",
        "mode",
        "late",
        "receipt",
    ],
)
def test_invalid_chain(study, monkeypatch, attack):
    c = study
    first = start(c, monkeypatch, ticks=15)["body"]
    job = c.job("job-1")
    if attack == "orphan":
        save(c, c.book(1), dict(orphan=True), 10)
        with pytest.raises(ValueError, match="SLOT3_CHAIN"):
            poll(c, 14)
        return
    save(c, job, first["proposal"], 4)
    request = poll(c, 5)["body"]["measurement_plan"]
    capture(
        c,
        monkeypatch,
        1,
        request,
        minimum=2 if attack == "quantity" else 1,
        generation=first["initial"]["generation"] if attack == "reuse" else None,
    )

    def revise(p, key, value):
        body = intake.read_v1(p)
        body[key] = value
        p.write_text(json.dumps(dict(body=body, sha256=intake.digest_v1(body))))

    if attack == "pause":
        (c.store / "PAUSE").touch()
    elif attack == "foreign":
        sub = intake.read_v1(c.book(1))["subscription"]
        sub["slot"]["native_id"] = "FOREIGN"
        revise(c.book(1), "subscription", sub)
    elif attack == "clock":
        c.stamps[c.book(1)] = at(c, 11)
    elif attack == "late":
        c.stamps[c.book(1)] = at(c, 3600)
    elif attack == "changed":
        revise(job, "target", "V09")
    elif attack == "mode":
        c.mode = "TEST"
    elif attack == "receipt":
        c.receipt = "0" * 64
    elif attack in ("answer", "early", "order", "missing"):
        answer = c.job("answer-1")
        save(c, answer, poll(c, 14)["body"]["proposal"], 14)
        if attack == "answer":
            revise(answer, "with_return", "V09")
        elif attack == "early":
            c.stamps[answer] = at(c, 13)
        else:
            second = c.job("job-2")
            save(c, second, poll(c, 15)["body"]["proposal"], 15)
            if attack == "order":
                revise(second, "parent", first["proposal"]["parent"])
            else:
                answer.unlink()
    with pytest.raises(ValueError):
        poll(c, 16)
    assert not c.job("answer-2").exists()


def test_readback_and_recovery(study, monkeypatch):
    c = study
    first = start(c, monkeypatch)["body"]["proposal"]
    save(c, c.job("job-1"), first, 4)
    capture(c, monkeypatch, 1, poll(c, 5)["body"]["measurement_plan"], ticks=15)
    p = c.job("answer-1")
    save(c, p, poll(c, 14)["body"]["proposal"], 14)
    before = p.read_bytes()
    proposed = poll(c, 15)
    assert proposed == poll(c, 16) and proposed["body"]["proposal"]["target"] == "V04"
    assert p.read_bytes() == before and not c.job("job-2").exists()
    with pytest.raises(ValueError, match="INCOMPLETE"):
        follow.continuation_pin(proposed, previous_pin=proposed["sha256"], comparison_pin=RULE)


def test_foreign_result_pin(study, monkeypatch):
    c = study
    result = complete(c, monkeypatch, CASES["normal"][0])
    with pytest.raises(ValueError):
        follow.read_result(
            c.base,
            c.run,
            c.frozen,
            slot=1,
            result_pin=result["body"]["rounds"][1]["answer"],
            plan_pin=c.frozen["sha256"],
            mode=c.mode,
            receipt_pin=c.receipt,
            cutoff_ns=at(c, 25),
        )


def test_generation_cannot_return_in_round_two(study, monkeypatch):
    c = study
    begin = start(c, monkeypatch)["body"]
    save(c, c.job("job-1"), begin["proposal"], 4)
    capture(c, monkeypatch, 1, poll(c, 5)["body"]["measurement_plan"])
    save(c, c.job("answer-1"), poll(c, 14)["body"]["proposal"], 14)
    save(c, c.job("job-2"), poll(c, 15)["body"]["proposal"], 15)
    capture(
        c,
        monkeypatch,
        2,
        poll(c, 16)["body"]["measurement_plan"],
        generation=begin["initial"]["generation"],
    )
    with pytest.raises(ValueError, match="REUSED_GENERATION"):
        poll(c, 24)


def test_late_or_rewritten_prior(study, monkeypatch):
    c = study
    start(c, monkeypatch)
    path = public._paths(c.base, c.run)[2]
    c.stamps[path] = at(c, 8)
    with pytest.raises(ValueError, match="SLOT3_PRIOR"):
        poll(c, 7)
    body = intake.read_v1(path)
    body["input"]["question"]["question"] = "CHECK_SPREAD_LIMIT"
    path.write_text(json.dumps(dict(body=body, sha256=intake.digest_v1(body))))
    with pytest.raises(ValueError):
        poll(c, 9)
