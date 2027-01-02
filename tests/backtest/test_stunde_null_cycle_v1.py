"""Synthetic marks only, including a real MV2 entry, occupied cursor and flat handoff."""

import json
from decimal import Decimal as D
import socket
import pytest
from src.backtest import stunde_null_cycle_v1 as z
from tests.backtest.test_stunde_null_offline_v1 import _archive as fixture


def case(d, sign=1, mode="switch", count=10, offset=1600, lag=0, quote_age=0):
    fixture(d, sign=sign, times=tuple(400 * i for i in range(count)), lag=lag, quote_age=quote_age)
    path = next(d.glob("attempts/*/capture.json"))
    c = z.read_v1(path)

    def update(p, b):
        p.write_text(json.dumps(dict(body=b, sha256=z.digest_v1(b))))

    t = int(json.loads(c["rows"][0]["raw"])["data"][0]["ts"])
    if offset:
        f = c["context"]["funding"]
        r = json.loads(f["raw"])
        r["data"][0].update(fundingTime=str(t + offset), nextFundingTime=str(t + offset + 28800000))
        f["raw"] = json.dumps(r)
    if mode == "switch":
        for j, row in enumerate(c["rows"][5:]):
            x = json.loads(row["raw"])
            x["data"][0]["markPx"] = str(D("0.11") - sign * D(10 + max(0, j - 1)) / 1000)
            row["raw"] = json.dumps(x)
    update(path, c)
    update(
        path.with_name("context.json"), dict(attempt=c["attempt"], digest=z.digest_v1(c["context"]))
    )
    pin = z.digest_v1(c)
    update(next(d.glob("anchors/*.json")), dict(attempt=c["attempt"], plan=c["plan"], capture=pin))
    return pin


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("network forbidden")

    for op in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, op, deny)


def simulate(root, sign=1, mode="switch", **kw):
    d = root / "sample"
    pin = case(d, sign, mode=mode, **kw)
    if mode == "safety":
        packet, q, r, bound, a = z.entry._prepare(d, pin)
        with z.accounting_decimal_context_v1():
            return z._walk(
                root / "state",
                packet,
                bound,
                a,
                ((e, q, r) for e in packet["events"]),
                z._funding(d, pin),
                6,
            )
    return z.run_stunde_null_cycle_v1(d, capture_sha256=pin)


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("mode", ["switch", "safety"])
def test_cycle(tmp_path, sign, mode):
    report = simulate(tmp_path, sign, mode)
    b = report["body"]
    assert report["sha256"] == z.digest_v1(b)
    assert b["status"] == "CLOSED_FLAT_CONFIRMED" and b["pending"] is None
    assert b["submission_effect"] == b["runtime_authorization_effect"] == "NONE"
    assert not b["economic_evidence"] and b["scope"] == "MODEL_ONLY"
    first, last = b["fills"]
    steps = b["steps"]
    side = "long" if sign == 1 else "short"
    assert steps[2]["decision"]["outcome"] == "enter_" + side
    assert steps[3]["decision"]["outcome"] == steps[4]["decision"]["outcome"] == "hold"
    close = steps[5]["decision"]
    assert close["reduce_only"] and close["outcome"] == "exit"
    assert close["exit_class"] == (
        "strategy_invalidation_exit" if mode == "switch" else "safety_exit"
    )
    assert [first["decision_id"], last["decision_id"]] == [
        steps[i]["decision"]["decision_id"] for i in [2, 5]
    ]
    assert first["event_ms"] == steps[3]["event_ms"] and last["event_ms"] == steps[6]["event_ms"]
    assert D(last["remaining"]) == D(b["remaining"]) == 0 and first["quantity"] == last["quantity"]
    assert steps[7]["decision"]["position_state"] == "flat_reconciled"
    assert steps[7]["decision"]["previous_cursor"] == close["cursor"]
    assert steps[7]["decision"]["c1_time"] == steps[7]["event_ms"] / 1000
    assert close["c1_time"] == steps[2]["event_ms"] / 1000
    if mode == "safety":
        assert b["follow_up"]["outcome"] == "enter_" + side
    else:
        assert steps[7]["decision"]["after"].startswith("short_" if sign == 1 else "long_")
    assert b["follow_up"]["execution"] == "NONE"
    # Independent cash flows. No calls to the accounting owner.
    qty = D(steps[2]["decision"]["simulated_quantity"])
    a = D("0.11") + sign * D("0.003")
    c = D("0.11") + sign * (D("0.006") if mode == "safety" else D("-0.01"))
    x = a * (1 + sign * D("0.001"))
    y = c * (1 - sign * D("0.001"))
    expected = qty * (
        sign * (y - x) - (x + y) / 1000 - sign * (D("0.11") + sign * D("0.004")) / 10000
    )
    assert D(b["result"]["model_net"]) == expected
    assert D(b["result"]["gross"]) == sign * qty * (c - a)
    assert D(b["result"]["spread"]) == D(b["result"]["slippage"]) == qty * (c + a) / 2000


@pytest.mark.parametrize(
    "count,status,n",
    [
        (2, "END_FLAT", 0),
        (3, "ENTRY_PENDING", 0),
        (4, "OPEN", 1),
        (6, "EXIT_PENDING", 1),
        (7, "CLOSED", 2),
    ],
)
def test_no_terminal_liquidation(tmp_path, count, status, n):
    b = simulate(tmp_path, count=count)["body"]
    assert b["status"] == status and len(b["fills"]) == n
    assert (b["result"] is None) == (n < 2)
    assert b["follow_up"] is None
    assert (D(b["remaining"]) > 0) == (n == 1)


@pytest.mark.parametrize("offset", [None, 1200, 1550, 2400])
def test_unconfirmed_funding_never_zeroed(tmp_path, offset):
    b = simulate(tmp_path, offset=offset)["body"]
    assert b["payment"] is None and b["result"]["model_net"] is None
    assert b["result"]["funding"] is None and b["result"]["before_funding"]


def test_no_funding_event_while_open(tmp_path):
    b = simulate(tmp_path, offset=10000)["body"]
    assert (
        D(b["result"]["funding"]) == 0 and b["result"]["model_net"] == b["result"]["before_funding"]
    )


def test_last_fresh_event_may_decide_but_never_fill_same_mark(tmp_path):
    b = simulate(tmp_path, quote_age=3000)["body"]
    assert b["status"] == "INPUT_REJECTED" and b["rejected"].startswith("QUOTE:")
    assert b["steps"][-1]["decision"]["outcome"] == "exit"
    assert len(b["fills"]) == 1 and b["pending"] and b["result"] is None


def test_latency_skips_already_known_mark(tmp_path):
    b = simulate(tmp_path, lag=400)["body"]
    assert b["steps"][3]["wait"] == "EVENT_NOT_AFTER_DECISION"
    assert b["fills"][0]["event_ms"] == b["steps"][4]["event_ms"]
    assert b["steps"][6]["wait"] == "EVENT_NOT_AFTER_DECISION"
    assert b["fills"][1]["event_ms"] == b["steps"][7]["event_ms"]


def test_corrupt_fill_readback_fails(tmp_path, monkeypatch):
    orig = z.read_v1

    def changed(p):
        return {} if p.name.startswith("fill-") else orig(p)

    monkeypatch.setattr(z, "read_v1", changed)
    with pytest.raises(ValueError, match="fill readback"):
        simulate(tmp_path)


def test_wrong_pin(tmp_path):
    case(tmp_path)
    with pytest.raises(ValueError, match="untrusted"):
        z.run_stunde_null_cycle_v1(tmp_path, capture_sha256="0" * 64)


def _hour(packet, pin, q, r, sign):
    """Emit every two seconds, with a new quote, index and rolling finalized history."""
    from copy import deepcopy
    from datetime import datetime, timezone

    for event in packet["events"]:
        yield event, q, r
    last = packet["events"][-1]
    start = z._event_ms(last)
    for step in range(1, 1803):
        ts = start + step * 2000
        utc = datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat()
        nxt = deepcopy(last)
        nxt.update(
            observed_unix=ts / 1000,
            mark_acquired_at_utc=utc,
            index_acquired_at_utc=utc,
            cycle_id=z.digest_v1([pin, step]),
        )
        price = D("0.11") + sign * D("0.003") + D("0.00000001") * (step // 30 % 2)
        nxt["mark_price_payload"]["data"][0].update(ts=str(ts), markPx=str(price))
        nxt["index_tickers_payload"]["data"][0].update(ts=str(ts), idxPx=str(price))
        for key in ("candles_payload", "mark_candles_payload"):
            rows = nxt[key]["data"]
            if int(rows[0][0]) + 120000 <= ts:
                value = last["mark_price_payload"]["data"][0]["markPx"]
                rows.insert(0, [str(int(rows[0][0]) + 60000)] + [value] * 4 + rows[0][5:])
                rows.pop()
        yield nxt, ts / 1000, ts / 1000
        last = nxt


def held_hour(root, sign):
    d = root / "hour"
    pin = case(d, sign, mode="time", count=4, offset=3200)
    packet, q, r, bound, a = z.entry._prepare(d, pin)
    with z.accounting_decimal_context_v1():
        return z._walk(
            root / "time",
            packet,
            bound,
            a,
            _hour(packet, pin, q, r, sign),
            z._funding(d, pin),
            None,
        )


@pytest.mark.slow
def test_time_exit_from_first_fill_not_intent(tmp_path):
    b = held_hour(tmp_path, 1)["body"]
    first, last = b["fills"]
    steps = b["steps"]
    assert b["status"] == "CLOSED_FLAT_CONFIRMED"
    assert steps[-4]["decision"]["outcome"] == "hold"
    assert steps[-3]["decision"]["exit_class"] == "time_exit"
    assert steps[-3]["event_ms"] - first["event_ms"] == 3600000
    assert last["event_ms"] - first["event_ms"] == 3602000
    assert D(b["result"]["funding"]) < 0 and b["result"]["model_net"] is not None


def test_safety_precedes_switch(tmp_path):
    d = tmp_path / "both"
    pin = case(d)
    packet, q, r, bound, a = z.entry._prepare(d, pin)
    b = z._walk(
        tmp_path / "work",
        packet,
        bound,
        a,
        ((e, q, r) for e in packet["events"]),
        z._funding(d, pin),
        6,
    )["body"]
    assert b["steps"][5]["decision"]["exit_class"] == "safety_exit"
    assert b["status"] == "CLOSED_FLAT_CONFIRMED" and len(b["fills"]) == 2


def test_reject_broken_occupied_clock(tmp_path, monkeypatch):
    prior = z.entry.load_current_productive_sidestate_confirmation_cursor_v1

    def changed(p):
        current = prior(p)
        if current and current.get("last_evaluated_trading_epoch") == 4:
            current["last_evaluated_trading_epoch"] = 3
        return current

    monkeypatch.setattr(
        z.entry, "load_current_productive_sidestate_confirmation_cursor_v1", changed
    )
    with pytest.raises(ValueError, match="CURSOR|cursor|handoff"):
        simulate(tmp_path)
