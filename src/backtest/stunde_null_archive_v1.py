"""Pinned ETH-USDT-SWAP archive replay. No downloader, order port or learning."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from src.backtest import stunde_null_cycle_v1 as cycle
from src.backtest import stunde_null_offline_v1 as entry
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

NATIVE = "ETH-USDT-SWAP"
INSTRUMENT = "okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap"
UNIT = D("0.1")
MINUTE = 60000


def _check(ok, message):
    if not ok:
        raise ValueError("ETH archive: " + message)


def _read(root, day, pin):
    midnight = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    _check(day == midnight.date().isoformat() and midnight.day == 1, "day")
    names = ["funding.json"] + [f"{k}-{i}.json" for k in ("candles", "marks") for i in range(2)]
    paths = [f"OKX/{day}/{n}" for n in names] + [f"Tardis/{day}/{i:03}.txt" for i in range(75)]
    blobs = {}
    root = root.resolve(strict=True)
    total = 0
    for name in paths:
        path = root / name
        _check(path.resolve(strict=True) == path and path.is_file(), "source path")
        with path.open("rb") as f:
            data = f.read(8000001)
        total += len(data)
        _check(0 < len(data) <= 8000000 and total <= 128000000, "source size")
        blobs[name] = data
    _check(
        digest_v1({n: hashlib.sha256(b).hexdigest() for n, b in blobs.items()}) == pin,
        "source digest",
    )
    return int(midnight.timestamp()) * 1000, {Path(n).name: b for n, b in blobs.items()}


def _rows(data):
    packet = json.loads(data)
    _check(packet["code"] == "0" and packet["data"], "OKX response")
    return packet["data"]


def _bars(files, start, kind):
    bars = {}
    for part in range(2):
        rows = _rows(files[f"{kind}-{part}.json"])
        _check(len(rows) == 100, "history length")
        for j, r in enumerate(rows):
            ms = start + (75 * part - j - 1) * MINUTE
            _check(
                len(r) == (6 if kind == "marks" else 9) and r[-1] == "1" and r[0] == str(ms),
                "bar clock or finality",
            )
            o, h, low, c = map(D, r[1:5])
            _check(0 < low <= min(o, c) <= max(o, c) <= h and h.is_finite(), "OHLC")
            if kind == "candles":
                _check(0 < D(r[5]) * UNIT == D(r[6]) and D(r[6]).is_finite(), "contract volume")
            _check(bars.setdefault(ms, r) == r, "history disagreement")
    return bars


def _schedule(files, start):
    rows = _rows(files["funding.json"])
    times = [int(a["fundingTime"]) for a in rows]
    _check(
        times == sorted(set(times), reverse=True)
        and all(
            a["instId"] == NATIVE and a["instType"] == "SWAP" and D(a["realizedRate"]).is_finite()
            for a in rows
        ),
        "settlements",
    )
    _check(start in times and times.index(start) >= 2, "funding bracket")
    j = times.index(start) - 1
    _check(times[j] > start + 75 * MINUTE, "settlement in window")
    return dict(at_ms=times[j], rate=rows[j]["realizedRate"], next_ms=times[j - 1])


class CollectorDisconnect(ValueError):
    """Stop the replay at the first feed break, retaining outstanding positions."""


def _frames(files, start, pin, schedule, quotes, *, after=None):
    history = {k: _bars(files, start, k) for k in ("marks", "candles")}
    cache = {}
    previous = 0
    bars = {}
    window = None
    origin = start if after is None else None
    for minute in range(75):
        lines = files[f"{minute:03}.txt"].decode("utf-8").splitlines()
        _check(lines, "empty minute")
        for line_no, line in enumerate(lines, 1):
            if after is not None and (minute, line_no) <= after:
                continue
            if not line:
                gap = CollectorDisconnect(f"collector disconnect at minute {minute}")
                gap.location = (minute, line_no)
                raise gap
            stamp, raw = line.split(" ", 1)
            _check(
                re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{7}Z", stamp), "collector clock"
            )
            ticks = int(entry.stamp(stamp[:19] + "Z")) * 10000000 + int(stamp[20:27])
            _check(
                previous <= ticks
                and (start + minute * MINUTE) * 10000
                <= ticks
                < (start + (minute + 1) * MINUTE) * 10000,
                "receipt order",
            )
            previous = ticks
            packet = json.loads(raw)
            channel = packet["arg"]["channel"]
            if origin is None:
                # A separate diagnostic segment, never carry quotes across a gap.
                origin = (ticks + 9999) // 10000
            if after is not None and packet.get("event") == "subscribe" and "data" not in packet:
                continue
            (row,) = packet["data"]
            native = "ETH-USDT" if channel == "index-tickers" else NATIVE
            _check(
                channel
                in ("mark-price", "index-tickers", "tickers", "open-interest", "funding-rate")
                and packet["arg"]["instId"] == row["instId"] == native,
                "instrument",
            )
            event = int(row["ts"])
            _check(row.get("instType", "SWAP") == "SWAP", "market type")
            if after is not None and event < origin and channel not in cache:
                continue
            if channel in cache:
                prior = cache[channel][0]
                # OKX can finalize a settlement without a new rate timestamp.
                if (
                    channel == "funding-rate"
                    and prior.get("settState") == "processing"
                    and row == dict(prior, settState="settled")
                ):
                    continue
                _check(event > int(prior["ts"]), "venue clock")
            _check(event * 10000 <= ticks, "future event")
            if channel == "mark-price":
                _check(D(row["markPx"]).is_finite() and D(row["markPx"]) > 0, "mark")
                if "mark-price" not in cache:
                    _check(event <= origin + MINUTE, "missing initial marks")
                else:
                    _check(event - int(cache[channel][0]["ts"]) <= 2000, "mark gap")
            if channel == "open-interest":
                _check(0 < D(row["oi"]) * UNIT == D(row["oiCcy"]), "contract interest")
            cache[channel] = row, stamp, ticks
            if channel != "mark-price" or event < origin + MINUTE:
                continue
            _check(len(cache) == 5, "incomplete warmup")
            idx, idx_at, _ = cache["index-tickers"]
            quote, got, _ = cache["tickers"]
            funding = cache["funding-rate"][0]
            interest = cache["open-interest"][0]
            for key, limit in (
                ("mark-price", 5),
                ("index-tickers", 5),
                ("tickers", 5),
                ("funding-rate", 120),
                ("open-interest", 30),
            ):
                _check(ticks - int(cache[key][0]["ts"]) * 10000 <= limit * 10000000, "stale " + key)
            _check(
                int(funding["fundingTime"]) == schedule["at_ms"]
                and int(funding["nextFundingTime"]) == schedule["next_ms"],
                "funding clock",
            )
            boundary = event // MINUTE * MINUTE
            if boundary != window:
                # Model availability at bar end. No receipt times exist for REST bars.
                bars = {
                    k: dict(code="0", data=[tab[boundary - j * MINUTE] for j in range(1, 101)])
                    for k, tab in history.items()
                }
                window = boundary
            _check(
                all(
                    D(quote[k]).is_finite() and D(quote[k]) > 0
                    for k in ("askPx", "bidPx", "vol24h")
                ),
                "quote",
            )
            _check(
                D(funding["fundingRate"]).is_finite() and D(interest["oi"]).is_finite(), "context"
            )
            _check(D(idx["idxPx"]).is_finite() and D(idx["idxPx"]) > 0, "index")
            quotes[event] = quote, got
            e = dict(
                cycle_id=digest_v1([pin, stamp, event]),
                observed_unix=entry.stamp(stamp),
                mark_acquired_at_utc=stamp,
                index_acquired_at_utc=idx_at,
                mark_price_payload=dict(code="0", data=[row]),
                index_tickers_payload=dict(code="0", data=[idx]),
                candles_payload=bars["candles"],
                mark_candles_payload=bars["marks"],
                bid_px=float(quote["bidPx"]),
                ask_px=float(quote["askPx"]),
                volume=float(quote["vol24h"]),
                open_interest=float(interest["oi"]),
                funding_rate=float(funding["fundingRate"]),
            )
            yield e, int(quote["ts"]) / 1000, entry.stamp(got)


def _prepare_archive(root, day, pin, revision):
    if (
        entry.current_capture_binding_v0() is not None
        or entry.SLOT3_TESTNET_L10_V1.get() is not None
    ):
        raise ValueError("ambient capture or testnet binding")
    entry._existing_configuration()
    _check(re.fullmatch("[0-9a-f]{40}", revision), "revision")
    start, files = _read(root, day, pin)
    session = digest_v1([day, pin, INSTRUMENT])
    bound = entry.BoundInstrumentV1(
        instrument_id=INSTRUMENT,
        venue_native_id=NATIVE,
        selection_id=session,
        selection_state="SELECTED",
        selection_integrity_digest=session,
        ranking_snapshot_id="",
        ranking_integrity_digest="",
        universe_snapshot_id="",
    )
    packet = dict(repository_sha=revision, source_anchor=dict(capture=pin), experiment_id=session)
    admission = (
        entry.build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
            bound_instrument_id=bound.instrument_id, session_id=session, repository_sha=revision
        )
    )
    return start, files, packet, bound, admission


def run_archive_v1(root: Path, *, day: str, pin: str, revision: str):
    start, files, packet, bound, admission = _prepare_archive(root, day, pin, revision)
    with TemporaryDirectory(prefix="eth-archive-") as folder, cycle.accounting_decimal_context_v1():
        schedule = _schedule(files, start)
        quotes = {}
        frames = _frames(files, start, pin, schedule, quotes)
        breaks = []

        def contiguous():
            try:
                yield from frames
            except CollectorDisconnect as exc:
                breaks.append(str(exc))

        result = cycle._walk(Path(folder), packet, bound, admission, contiguous(), schedule, None)
        body = result["body"]
        _check(body["steps"] or breaks or body["rejected"], "no marks")
        model = None
        if not breaks and not body["rejected"] and body["status"] == "CLOSED_FLAT_CONFIRMED":
            model = _reprice(body, quotes, start)
        report = dict(
            schema="stunde_null_archive.v1",
            day=day,
            day_sha256=pin,
            stop=breaks[0] if breaks else body["rejected"],
            cycle=result,
            quote_model=model,
            bar_time_assumption="FINAL_AT_MINUTE_END",
            receipt_clock="TARDIS_COLLECTOR",
            economic_evidence=False,
            runtime_authorization_effect="NONE",
            submission_effect="NONE",
        )
        return dict(body=report, sha256=digest_v1(report))


def _reprice(body, quotes, start):
    """Counterfactual only. Keep the model contract count, never resize the core."""
    first, last = body["fills"]
    _check(
        start < first["event_ms"] < last["event_ms"] < body["funding_schedule"]["at_ms"]
        and body["payment"] is None
        and D(body["result"]["funding"]) == 0,
        "funding exposure",
    )
    _check(
        first["side"] != last["side"]
        and first["quantity"] == last["quantity"]
        and D(last["remaining"]) == 0,
        "unbalanced legs",
    )
    costs = body["costs"]
    cash = D(0)
    legs = []
    for fill, key in ((first, "entry_bps"), (last, "exit_bps")):
        row, stamp = quotes[fill["event_ms"]]
        sign = 1 if fill["side"] == "BUY" else -1
        side = "ask" if sign == 1 else "bid"
        qty = D(fill["quantity"])
        displayed = D(row[side + "Sz"])
        if not displayed.is_finite() or not 0 < qty <= displayed:
            return dict(status="INSUFFICIENT_DISPLAYED_SIZE", event_ms=fill["event_ms"], net=None)
        px = D(row[side + "Px"])
        # Bid/ask already includes the spread. Apply only adverse slippage and fee.
        price = px * (1 + sign * D(costs[key]) / 10000)
        value = cycle.paper.notional_value(mark_price=price, qty=qty, contract_size=UNIT)
        fee = cycle.paper.apply_fee_on_notional(notional=value, fee_bps=D(costs["fee_bps"]))
        cash -= sign * value + fee
        legs.append(
            dict(
                side=fill["side"],
                event_ms=fill["event_ms"],
                quote_ms=int(row["ts"]),
                received=stamp,
                displayed=str(displayed),
                contracts=str(qty),
                quote=str(px),
                price=str(price),
                fee=str(fee),
                notional=str(value),
            )
        )
    return dict(
        status="MODEL_ONLY",
        basis="UNCHANGED_CONTRACT_COUNT",
        eth_per_contract=str(UNIT),
        currency="USDT",
        legs=legs,
        funding="0",
        net=str(cash),
    )


def _series_segment(root, packet, bound, admission, files, start, schedule, after):
    quotes = {}
    gaps = []

    def stream():
        try:
            yield from _frames(
                files, start, packet["source_anchor"]["capture"], schedule, quotes, after=after
            )
        except CollectorDisconnect as exc:
            gaps.append(exc.location)

    replay = cycle._walk(root, packet, bound, admission, stream(), schedule, None, series=True)
    b = replay["body"]
    steps = b["steps"]
    _check(steps or gaps or b["rejected"], "empty segment")
    if not gaps and b["status"] in ("END_FLAT", "OPEN", "CLOSED", "ENTRY_PENDING", "EXIT_PENDING"):
        _check(steps and 0 < start + 75 * MINUTE - steps[-1]["event_ms"] <= 2000, "truncated tail")
    prices = []
    for trade in b["completed"]:
        first = trade["first_fill"] - 1
        legs = b["fills"][first : first + 2]
        prices.append(
            _reprice(
                dict(
                    fills=legs,
                    costs=b["costs"],
                    funding_schedule=schedule,
                    payment=trade["payment"],
                    result=trade["result"],
                ),
                quotes,
                start,
            )
        )
    covered = all(model["net"] is not None for model in prices)
    net = sum((D(m["net"]) for m in prices), D(0)) if covered and prices else None
    clean = b["status"] == "END_FLAT" and not gaps and covered
    return dict(
        replay=replay,
        quote_models=prices,
        closed_net=str(net) if net is not None else None,
        after_disconnect=after,
        disconnect=gaps[0] if gaps else None,
        first_event_ms=steps[0]["event_ms"] if steps else None,
        last_event_ms=steps[-1]["event_ms"] if steps else None,
        complete=clean,
    )


def run_series_v1(root: Path, *, day: str, pin: str, revision: str):
    """Continue through flat confirmations. A reconnect always starts a separate trial."""
    start, files, packet, bound, admission = _prepare_archive(root, day, pin, revision)
    segments = []
    with TemporaryDirectory(prefix="eth-series-") as folder, cycle.accounting_decimal_context_v1():
        schedule = _schedule(files, start)
        after = None
        while True:
            segment = _series_segment(
                Path(folder) / str(len(segments)),
                packet,
                bound,
                admission,
                files,
                start,
                schedule,
                after,
            )
            segments.append(segment)
            after = segment["disconnect"]
            if not after:
                break
    complete = len(segments) == 1 and segments[0]["complete"]
    body = dict(
        schema="stunde_null_archive_series.v1",
        day=day,
        day_sha256=pin,
        segments=segments,
        complete=complete,
        window_net=segments[0]["closed_net"] if complete else None,
        bar_time_assumption="FINAL_AT_MINUTE_END",
        receipt_clock="TARDIS_COLLECTOR",
        warmup_ms=MINUTE,
        scope="MODEL_ONLY",
        economic_evidence=False,
        runtime_authorization_effect="NONE",
        submission_effect="NONE",
    )
    return dict(body=body, sha256=digest_v1(body))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--day", required=True)
    parser.add_argument("--pin", required=True)
    parser.add_argument("--model-revision", required=True)
    parser.add_argument("--series", action="store_true")
    args = parser.parse_args()
    try:
        result = entry._isolated(
            run_series_v1 if args.series else run_archive_v1,
            args.archive,
            day=args.day,
            pin=args.pin,
            revision=args.model_revision,
        )
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, OSError) as exc:
        parser.exit(1, f"Invalid archive: {exc}\n")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    if args.series:
        return 0 if result["body"]["complete"] else 2
    model = result["body"]["quote_model"]
    return 0 if model and model["net"] is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
