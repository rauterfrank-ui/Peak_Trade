"""Small synthetic archive. Never needs the external volume or network."""

import hashlib
import json
import socket
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest

from src.backtest import stunde_null_archive_v1 as a

DAY = "2026-12-01"
START = int(datetime.fromisoformat(DAY + "T00:00:00Z").timestamp()) * 1000
NEXT = START + 28800000
PIN = "a" * 64


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("no network")

    for operation in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, operation, deny)


def _line(kind, ms, delay=0, **fields):
    inst = "ETH-USDT" if kind == "index-tickers" else a.NATIVE
    stamp = datetime.fromtimestamp((ms + delay) / 1000, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%f0Z"
    )
    packet = dict(
        arg=dict(channel=kind, instId=inst), data=[dict(instId=inst, ts=str(ms), **fields)]
    )
    return stamp + " " + json.dumps(packet) + "\n"


def _packet(rows):
    return json.dumps(dict(code="0", data=rows)).encode()


@pytest.fixture
def files():
    data = {
        "funding.json": _packet(
            [
                dict(
                    instId=a.NATIVE,
                    instType="SWAP",
                    fundingTime=str(START + i * 28800000),
                    realizedRate="0.0001",
                )
                for i in (2, 1, 0)
            ]
        )
    }
    for k in ("marks", "candles"):
        for part in range(2):
            rows = []
            for j in range(100):
                n = 75 * part - j - 1
                px = str(199 + n if k == "marks" else D("0.11") * (1 + D(n) * D(".002")))
                rows.append(
                    [
                        str(START + 60000 * n),
                        *[px] * 4,
                        *([] if k == "marks" else ["5", "0.5", "3"]),
                        "1",
                    ]
                )
            data[f"{k}-{part}.json"] = _packet(rows)
    data["000.txt"] = "".join(
        _line("mark-price", START + j * 1000, markPx="0.11", instType="SWAP")
        for j in range(0, 60, 2)
    ).encode()
    t = START + 60000
    context = [
        _line(
            "tickers",
            t,
            bidPx="0.1099",
            askPx="0.1101",
            bidSz="100000",
            askSz="100000",
            vol24h="100",
        ),
        _line("index-tickers", t, idxPx="0.11"),
        _line("open-interest", t, oi="200", oiCcy="20"),
        _line(
            "funding-rate",
            t,
            fundingTime=str(NEXT),
            nextFundingTime=str(NEXT + 28800000),
            fundingRate="0.0002",
            settState="processing",
        ),
    ]
    for j in range(10):
        px = str(D("0.11") + D(j if j < 5 else (-10 if j <= 6 else 0)) / 1000)
        context.append(_line("mark-price", t + 400 * j, markPx=px, instType="SWAP"))
    data["001.txt"] = ("".join(context) + "\n").encode()
    for i in range(2, 75):
        data[f"{i:03}.txt"] = b"unused"
    return data


def _write(root, files):
    hashes = {}
    for name, b in files.items():
        key = ("Tardis" if name.endswith(".txt") else "OKX") + "/" + DAY + "/" + name
        p = root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
        hashes[key] = hashlib.sha256(b).hexdigest()
    return a.digest_v1(hashes)


def _run(root, files):
    return a.run_archive_v1(root, day=DAY, pin=_write(root, files), revision="e" * 40)["body"]


def _frames(files):
    return a._frames(files, START, PIN, a._schedule(files, START), {})


def test_historical_bridge(tmp_path, files):
    report = _run(tmp_path, files)
    core = report["cycle"]["body"]
    assert report["stop"] is None and not report["economic_evidence"]
    assert core["status"] == "CLOSED_FLAT_CONFIRMED" and core["submission_effect"] == "NONE"
    model = report["quote_model"]
    assert model["status"] == "MODEL_ONLY" and model["funding"] == "0"
    buy, sell = model["legs"]
    qty = D(core["fills"][0]["quantity"]) * D("0.1")
    assert D(buy["price"]) == D("0.1101") * D("1.0005")
    assert D(sell["price"]) == D("0.1099") * D("0.9995")
    assert D(model["net"]) == qty * (D(sell["price"]) * D(".999") - D(buy["price"]) * D("1.001"))


def test_disconnect_before_close(tmp_path, files):
    files["001.txt"] = b"\n".join(files["001.txt"].splitlines()[:9]) + b"\n\n"
    report = _run(tmp_path, files)
    assert "disconnect" in report["stop"]
    assert report["quote_model"] is None and D(report["cycle"]["body"]["remaining"]) > 0


def test_depth(tmp_path, files):
    files["001.txt"] = files["001.txt"].replace(b'"100000"', b'"0.01"')
    assert _run(tmp_path, files)["quote_model"]["status"] == "INSUFFICIENT_DISPLAYED_SIZE"


def test_pin(tmp_path, files):
    pin = _write(tmp_path, files)
    (tmp_path / "Tardis" / DAY / "074.txt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        a._read(tmp_path, DAY, pin)


def test_history_cutoff_and_rate(files):
    e, q, r = next(_frames(files))
    assert q == r == START / 1000 + 60
    assert e["funding_rate"] == 0.0002
    for name in ("candles_payload", "mark_candles_payload"):
        assert int(e[name]["data"][0][0]) == START
        assert len(e[name]["data"]) == 100


@pytest.mark.parametrize(
    "kind",
    ["future", "stale", "wrong", "clock", "interest", "settlement", "gap", "changed_rate", "early"],
)
def test_bad_stream(files, kind):
    rows = files["001.txt"].decode().splitlines(keepends=True)
    t = START + 60000
    if kind == "future":
        rows[0] = rows[0].replace(str(t), str(t + 1))
    elif kind == "stale":
        rows[0] = rows[0].replace(str(t), str(t - 5001))
    elif kind == "wrong":
        rows[1] = rows[1].replace("ETH-USDT", "BTC-USDT")
    elif kind == "clock":
        rows[0], rows[5] = rows[5], rows[0]
    elif kind == "interest":
        rows[2] = rows[2].replace('"20"', '"200"')
    elif kind == "settlement":
        rows[3] = rows[3].replace(str(NEXT), str(NEXT + 1))
    elif kind == "gap":
        files["000.txt"] = b"\n".join(files["000.txt"].splitlines()[:-1])
    elif kind == "changed_rate":
        rows.insert(4, rows[3].replace("processing", "settled").replace("0.0002", "0.1"))
    else:
        rows.pop(1)
    files["001.txt"] = "".join(rows).encode()
    with pytest.raises(ValueError):
        next(_frames(files))


def test_settlement_status_does_not_refresh_rate(files):
    rows = files["001.txt"].decode().splitlines(keepends=True)
    rows.insert(4, rows[3].replace("processing", "settled"))
    files["001.txt"] = "".join(rows).encode()
    assert next(_frames(files))[0]["funding_rate"] == 0.0002


@pytest.mark.parametrize("index,value", [(0, "0"), (8, "0"), (6, "5"), (4, "0")])
def test_bad_bar(files, index, value):
    rows = json.loads(files["candles-0.json"])["data"]
    rows[0][index] = value
    files["candles-0.json"] = _packet(rows)
    with pytest.raises(ValueError):
        next(_frames(files))


def test_missing_settlement(files):
    files["funding.json"] = _packet(json.loads(files["funding.json"])["data"][:-1])
    with pytest.raises(ValueError, match="bracket"):
        next(_frames(files))
