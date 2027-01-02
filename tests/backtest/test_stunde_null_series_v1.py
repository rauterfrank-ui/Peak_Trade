"""Non-authorizing series tests with the original MV2 decision and position owners."""

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal as D
import socket

import pytest

from src.backtest import stunde_null_archive_v1 as archive
from src.backtest import stunde_null_cycle_v1 as z
from tests.backtest.test_stunde_null_cycle_v1 import case
from tests.backtest import test_stunde_null_archive_v1 as fixture

PATH = [0, 1, 2, 3, 4, -10, -10, 0]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("offline only")

    for op in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, op, deny)


def _sample(tmp_path, sign, prices, safety=None, stale=None):
    d = tmp_path / "d"
    pin = case(d, sign=sign, count=10, offset=1600)
    packet, q, r, b, a = z.entry._prepare(d, pin)

    def gen():
        for j, px in enumerate(prices):
            e = deepcopy(packet["events"][0])
            ts = z._event_ms(e) + j * 200
            utc = datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat()
            e["mark_price_payload"]["data"][0].update(
                ts=str(ts), markPx=str(D("0.11") + sign * D(px) / 1000)
            )
            e.update(
                mark_acquired_at_utc=utc, observed_unix=ts / 1000, cycle_id=z.digest_v1([pin, j])
            )
            yield e, q - 6 if stale == j else q, r

    with z.accounting_decimal_context_v1():
        report = z._walk(
            tmp_path / "s", packet, b, a, gen(), z._funding(d, pin), safety, series=True
        )
        assert z.digest_v1(report["body"]) == report["sha256"]
        return report["body"]


@pytest.mark.parametrize("sign", [1, -1])
def test_three_cycles_one_cursor(tmp_path, sign):
    b = _sample(tmp_path, sign, PATH * 3)
    assert b["submission_effect"] == b["runtime_authorization_effect"] == "NONE"
    assert b["status"] == "END_FLAT" and not b["economic_evidence"]
    assert len(b["completed"]) == 3 and len(b["fills"]) == 6 and len(b["steps"]) == 24
    decisions = [s["decision"] for s in b["steps"] if "decision" in s]
    assert [s["epoch"] for s in decisions] == list(range(1, 22))
    assert [s["previous_cursor"] for s in decisions] == [None] + [
        s["cursor"] for s in decisions[:-1]
    ]
    assert len({f["decision_id"] for f in b["fills"]}) == 6
    for j, c in enumerate(b["completed"]):
        assert c["first_fill"] == 2 * j + 1 and c["confirmed_at"] == 8 * (j + 1)
        assert b["steps"][c["confirmed_at"] - 1]["decision"]["position_state"] == "flat_reconciled"
        first, last = b["fills"][j * 2 : j * 2 + 2]
        assert first["side"] == ("BUY" if sign == 1 else "SELL") and last["side"] != first["side"]
        assert D(first["quantity"]) == D(last["quantity"]) and D(last["remaining"]) == 0
        assert D(c["result"]["funding"]) == 0
        assert z.read_v1(tmp_path / "s" / f"fill-{j * 2}.json") == first
        assert (
            tmp_path / "s" / f"position-{j + 1}" / "exit" / "position_episode_identity_v1.json"
        ).is_file()


@pytest.mark.parametrize("sign", [1, -1])
def test_flat_confirmation_can_itself_decide_entry(tmp_path, sign):
    b = _sample(tmp_path, sign, list(range(17)) + [-10, -10, 0], safety=6)
    assert len(b["completed"]) == 2 and b["completed"][0]["confirmed_at"] == 8
    flat = b["steps"][7]["decision"]
    assert flat["position_state"] == "flat_reconciled" and flat["outcome"] == (
        "enter_long" if sign == 1 else "enter_short"
    )
    assert b["fills"][2]["decision_id"] == flat["decision_id"]
    assert b["fills"][2]["event_ms"] / 1000 > z.entry.stamp(flat["decision_time"])
    assert b["steps"][8]["fill"] == 3


@pytest.mark.parametrize(
    ("length", "state", "legs"),
    [(11, "ENTRY_PENDING", 2), (12, "OPEN", 3), (14, "EXIT_PENDING", 3), (15, "CLOSED", 4)],
)
def test_incomplete_second_cycle(tmp_path, length, state, legs):
    b = _sample(tmp_path, 1, (PATH * 2)[:length])
    assert len(b["completed"]) == 1 and len(b["fills"]) == legs
    assert b["status"] == state and (b["result"] is not None) == (state == "CLOSED")
    assert bool(D(b["remaining"])) == (state in ("OPEN", "EXIT_PENDING"))


def test_stale_after_exit_stops_pending_reentry(tmp_path):
    b = _sample(tmp_path, 1, PATH * 3, stale=11)
    assert b["status"] == "INPUT_REJECTED" and b["first_rejection"]["ordinal"] == 12
    assert b["pending"] and len(b["fills"]) == 2 and len(b["completed"]) == 1


def test_second_episode_readback_fails(tmp_path, monkeypatch):
    reader = z.read_v1

    def changed(p):
        return {} if p.name == "fill-2.json" else reader(p)

    monkeypatch.setattr(z, "read_v1", changed)
    with pytest.raises(ValueError, match="fill readback"):
        _sample(tmp_path, 1, PATH * 2)


def _data(files):
    lines = files["001.txt"].decode().splitlines(keepends=True)[:4]
    for j, px in enumerate(PATH * 3):
        lines.append(
            fixture._line(
                "mark-price",
                fixture.START + 60000 + j * 200,
                markPx=str(D("0.11") + D(px) / 1000),
                instType="SWAP",
            )
        )
    files["001.txt"] = ("".join(lines) + "\n").encode()
    return files


def _segment(tmp_path, files):
    start, fs, p, b, ad = archive._prepare_archive(
        tmp_path, fixture.DAY, fixture._write(tmp_path, files), "e" * 40
    )
    with z.accounting_decimal_context_v1():
        return archive._series_segment(
            tmp_path / "test", p, b, ad, fs, start, archive._schedule(fs, start), None
        )


@pytest.fixture
def files():
    return _data(fixture.files.__wrapped__())


def test_three_repriced_trades_before_disconnect(tmp_path, files):
    segment = _segment(tmp_path, files)
    assert segment["disconnect"] == (1, 29) and not segment["complete"]
    assert len(segment["quote_models"]) == 3
    assert D(segment["closed_net"]) == sum(D(q["net"]) for q in segment["quote_models"])


def test_missing_depth_does_not_contribute_zero(tmp_path, files):
    files["001.txt"] = files["001.txt"].replace(b'"100000"', b'"0.01"')
    segment = _segment(tmp_path, files)
    assert len(segment["quote_models"]) == 3 and segment["closed_net"] is None
    assert all(m["status"] == "INSUFFICIENT_DISPLAYED_SIZE" for m in segment["quote_models"])


def test_reconnect_needs_new_inputs(files):
    t = fixture.START + 65000
    files["001.txt"] += "".join(
        fixture._line("mark-price", t + 2000 * j, markPx="0.11") for j in range(28)
    ).encode()
    files["002.txt"] = "".join(
        fixture._line("mark-price", t + 2000 * j, markPx="0.11") for j in range(28, 32)
    ).encode()
    frames = archive._frames(
        files,
        fixture.START,
        fixture.PIN,
        archive._schedule(files, fixture.START),
        {},
        after=(1, 29),
    )
    with pytest.raises(ValueError, match="warmup"):
        next(frames)


@pytest.mark.slow
@pytest.mark.parametrize("sign", [1, -1])
def test_opposite_direction_with_continuous_history(tmp_path, sign):
    """A controlled trend reversal. Roll the history only at a closed minute."""
    d = tmp_path / str(sign)
    pin = case(d, sign=sign, count=10, offset=1600)
    packet, q, r, b, a = z.entry._prepare(d, pin)
    for e in packet["events"]:
        for i, row in enumerate(e["mark_candles_payload"]["data"]):
            row[1:5] = [str(D(".11") - sign * D(".0001") * i + D(".00003") * (i % 2))] * 4

    def gen():
        for e in packet["events"][:8]:
            yield e, q, r
        last = e
        for j in range(1, 621):
            nxt = deepcopy(last)
            t = z._event_ms(last) + 2000
            at = datetime.fromtimestamp(t / 1000, timezone.utc).isoformat()
            px = D("0.11") - sign * (D("0.01") + D(j) * D("0.00002") if j < 600 else D("-0.01"))
            nxt.update(
                mark_acquired_at_utc=at,
                index_acquired_at_utc=at,
                observed_unix=t / 1000,
                cycle_id=z.digest_v1([pin, j]),
                bid_px=float(px) - 0.0001,
                ask_px=float(px) + 0.0001,
            )
            nxt["mark_price_payload"]["data"][0].update(ts=str(t), markPx=str(px))
            nxt["index_tickers_payload"]["data"][0].update(ts=str(t), idxPx=str(px))
            for key in ["candles_payload", "mark_candles_payload"]:
                rows = nxt[key]["data"]
                rows.sort(key=lambda r: int(r[0]), reverse=True)
                if int(rows[0][0]) + 120000 <= t:
                    value = last["mark_price_payload"]["data"][0]["markPx"]
                    rows.insert(0, [str(int(rows[0][0]) + 60000)] + [value] * 4 + rows[0][5:])
                    rows.pop()
            yield nxt, t / 1000, t / 1000
            last = nxt

    with z.accounting_decimal_context_v1():
        report = z._walk(
            tmp_path / ("s" + str(sign)), packet, b, a, gen(), z._funding(d, pin), None, series=True
        )
        body = report["body"]
    assert body["status"] == "END_FLAT" and len(body["completed"]) == 2
    assert len(body["steps"]) == 628
    opening, closing, reopening, second_close = body["fills"]
    assert opening["side"] == second_close["side"] == ("BUY" if sign == 1 else "SELL")
    assert closing["side"] == reopening["side"] != opening["side"]
    assert (
        opening["event_ms"] < closing["event_ms"] < reopening["event_ms"] < second_close["event_ms"]
    )
    prev = None
    for row in body["steps"]:
        if "decision" in row:
            step = row["decision"]
            assert step["previous_cursor"] == prev
            prev = step["cursor"]
    for trade in body["completed"]:
        assert (
            body["steps"][trade["confirmed_at"] - 1]["decision"]["position_state"]
            == "flat_reconciled"
        )
