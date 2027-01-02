"""One bounded ETH research subscription per experiment, with fresh attempts after gaps."""

import argparse
import concurrent.futures
import fcntl
import json
import math
import subprocess
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.eth_research_mark_entry_v1 import replay_eth_mark_entry_v1

REPO = Path(__file__).resolve().parents[2]
INSTRUMENT = "ETH-USDT-SWAP"
CHANNEL = "mark-price"
WS = "wss://wseea.okx.com/ws/v5/public"
BASE = "https://eea.okx.com/api/v5/"
URLS = {
    "ticker": BASE + "market/ticker?instId=ETH-USDT-SWAP",
    "index": BASE + "market/index-tickers?instId=ETH-USDT",
    "oi": BASE + "public/open-interest?instType=SWAP&instId=ETH-USDT-SWAP",
    "funding": BASE + "public/funding-rate?instId=ETH-USDT-SWAP",
    "candles": BASE + "market/candles?bar=1m&instId=ETH-USDT-SWAP&limit=110",
    "marks": BASE + "market/history-mark-price-candles?bar=1m&instId=ETH-USDT-SWAP&limit=100",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def plan_for(experiment, revision, count):
    require(bool(experiment.strip()) and 2 <= count <= 64, "invalid experiment or frame count")
    return dict(
        schema="eth_public_mark_research.v1",
        experiment_id=experiment,
        repository_sha=revision,
        instrument=INSTRUMENT,
        channel=CHANNEL,
        source=WS,
        context_urls=URLS,
        count=count,
        max_gap_ms=2000,
    )


def context_for_attempt():
    def fetch(item):
        name, url = item
        raw = subprocess.check_output(["curl", "-qfsS", "--max-time", "10", url], text=True)
        return name, dict(url=url, received=now(), raw=raw)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(URLS)) as executor:
        return dict(executor.map(fetch, URLS.items()))


def capture_rows(count, observer=None):
    from websocket import WebSocketException, create_connection

    arg = dict(channel=CHANNEL, instId=INSTRUMENT)
    rows = []
    try:
        # Fixed source. A redirect would break the source commitment.
        with closing(create_connection(WS, timeout=10, redirect_limit=0)) as socket:
            require(socket.getstatus() == 101, "public socket upgrade")
            socket.send(json.dumps(dict(op="subscribe", args=[arg])))
            ack = json.loads(socket.recv())
            require(ack.get("event") == "subscribe" and ack.get("arg") == arg, "subscription ack")
            socket.settimeout(2)
            for _ in range(count):
                raw = socket.recv()
                if not raw:
                    raise ConnectionError("public socket closed")
                rows.append(dict(utc=now(), mono=str(time.monotonic_ns()), raw=raw))
                if observer is not None:
                    observer(len(rows) - 1, rows[-1])
    except (OSError, WebSocketException, ConnectionError) as exc:
        last = rows[-1]["utc"] if rows else None
        raise ConnectionError(
            f"public socket interrupted after {len(rows)} frames, last {last}: {exc}"
        ) from exc
    return rows


def stamp(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    require(value.utcoffset() is not None, "missing UTC offset")
    return value.timestamp()


def bind_observed_index_rows_v1(rows, index_records):
    """Pure offline join of evidence from the same observation period.
    Preserve both clocks. Never query, interpolate or backdate an index.
    """
    ordered = list(index_records)
    times = [stamp(r["received"]) for r in ordered]
    require(all(a < b for a, b in zip(times, times[1:])), "ambiguous index ordering")
    result = []
    pos = -1
    for row in rows:
        t = stamp(row["utc"])
        require("index" not in row, "competing frame index")
        while pos + 1 < len(ordered) and times[pos + 1] <= t:
            pos += 1
        require(pos >= 0, "no index known at mark")
        result.append(dict(row, index=dict(ordered[pos])))
    return result


def verified_packet(root, plan, attempt):
    anchor = read_v1(root / "anchors" / (attempt + ".json"))
    capture = read_v1(root / "attempts" / attempt / "capture.json")
    require(
        anchor == dict(plan=digest_v1(plan), attempt=attempt, capture=digest_v1(capture)),
        "capture anchor mismatch",
    )
    require(
        capture["plan"] == digest_v1(plan) and capture["attempt"] == attempt,
        "capture provenance mismatch",
    )
    path = root / "attempts" / attempt
    require(not (path / "gap.json").exists(), "abandoned attempt")
    require(
        read_v1(path / "start.json")
        == dict(attempt=attempt, started=capture["started"], plan=digest_v1(plan)),
        "attempt start mismatch",
    )
    context = capture["context"]
    require(
        read_v1(path / "context.json") == dict(attempt=attempt, digest=digest_v1(context)),
        "context commitment mismatch",
    )
    require(set(context) == set(URLS), "incomplete context")
    payloads = {}
    for key, url in URLS.items():
        rec = context[key]
        payload = json.loads(rec["raw"])
        require(rec["url"] == url and payload["code"] == "0" and payload["data"], "context source")
        if key in ("marks", "candles"):
            payload = dict(code="0", data=[r for r in payload["data"] if r[-1] == "1"])
            require(
                payload["data"]
                and all(
                    int(r[0]) + 60000 <= stamp(rec["received"]) * 1000 for r in payload["data"]
                ),
                "context close",
            )
        else:
            native = "ETH-USDT" if key == "index" else INSTRUMENT
            require(
                len(payload["data"]) == 1 and payload["data"][0]["instId"] == native,
                "context instrument",
            )
        payloads[key] = payload
    events = []
    previous = None
    require(len(capture["rows"]) == plan["count"], "incomplete sample")
    with_index = any("index" in r for r in capture["rows"])
    previous_index = None
    if with_index:
        from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
            build_cmc_mark_provenance_from_okx_mark_price_payload_v1 as provenance,
        )

        initial = payloads["index"]["data"][0]
        previous_index = (int(initial["ts"]), stamp(context["index"]["received"]), initial["idxPx"])
    for row in capture["rows"]:
        msg = json.loads(row["raw"])
        require(
            msg["arg"] == dict(instId=INSTRUMENT, channel=CHANNEL) and len(msg["data"]) == 1,
            "frame subscription",
        )
        data = msg["data"][0]
        require(
            data["instId"] == INSTRUMENT
            and data["instType"] == "SWAP"
            and not isinstance(data["markPx"], bool)
            and 0 < float(data["markPx"]) < math.inf,
            "frame instrument or price",
        )
        received = stamp(row["utc"])
        require(
            all(
                stamp(capture["started"]) <= stamp(rec["received"]) <= received
                for rec in context.values()
            ),
            "context outside attempt",
        )
        clocks = int(data["ts"]), int(row["mono"]), received
        if previous:
            require(
                0 < clocks[0] - previous[0] <= plan["max_gap_ms"]
                and 0 < clocks[1] - previous[1] <= plan["max_gap_ms"] * 1000000
                and received >= previous[2],
                "mark clock gap",
            )
        previous = clocks
        index_rec, index_payload = context["index"], payloads["index"]
        if with_index:
            index_rec = row.get("index")
            require(
                isinstance(index_rec, dict)
                and index_rec.get("url") == URLS["index"]
                and stamp(context["index"]["received"]) <= stamp(index_rec["received"]) <= received,
                "frame index source or acquisition",
            )
            index_payload = json.loads(index_rec["raw"])
            require(
                index_payload.get("code") == "0"
                and len(index_payload["data"]) == 1
                and index_payload["data"][0]["instId"] == "ETH-USDT"
                and "idxPx" not in data,
                "frame index instrument or competing source",
            )
            tick = index_payload["data"][0]
            exchange = tick.get("ts")
            require(
                isinstance(exchange, str)
                and exchange.isascii()
                and exchange.isdecimal()
                and 0 < int(exchange) <= round(stamp(index_rec["received"]) * 1000)
                and not isinstance(tick.get("idxPx"), bool)
                and 0 < float(tick["idxPx"]) < math.inf,
                "frame index clock or price",
            )
            current = (int(exchange), stamp(index_rec["received"]), tick["idxPx"])
            if previous_index is not None:
                require(
                    current[0] >= previous_index[0]
                    and current[1] >= previous_index[1]
                    and (current[0] != previous_index[0] or current[2] == previous_index[2]),
                    "frame index regression or revision",
                )
            require(
                current[1] != previous_index[1] or current == previous_index,
                "ambiguous acquisition identity",
            )
            original = provenance(
                mark_price_payload=dict(code="0", data=msg["data"]),
                venue_native_id=INSTRUMENT,
                index_from_index_tickers=index_payload,
                mark_acquired_at_utc=row["utc"],
                index_acquired_at_utc=index_rec["received"],
            )
            original.require_current_mark_clock_v1(observed_unix=received)
            previous_index = current
        ticker = payloads["ticker"]["data"][0]
        events.append(
            dict(
                cycle_id=digest_v1([anchor, len(events), row]),
                mark_acquired_at_utc=row["utc"],
                index_acquired_at_utc=index_rec["received"],
                observed_unix=received,
                mark_price_payload=dict(code="0", data=msg["data"]),
                candles_payload=payloads["candles"],
                mark_candles_payload=payloads["marks"],
                index_tickers_payload=index_payload,
                bid_px=float(ticker["bidPx"]),
                ask_px=float(ticker["askPx"]),
                volume=float(ticker["vol24h"]),
                funding_rate=float(payloads["funding"]["data"][0]["fundingRate"]),
                open_interest=float(payloads["oi"]["data"][0]["oi"]),
            )
        )
    bound = dict(
        instrument_id="okx_eea:linear_perpetual:ETH:USDT:USDT:eth-usdt-swap",
        venue_native_id=INSTRUMENT,
        selection_id=digest_v1(plan),
        selection_state="SELECTED",
        selection_integrity_digest=digest_v1(plan),
        ranking_snapshot_id="",
        ranking_integrity_digest="",
        universe_snapshot_id="",
    )
    return dict(
        experiment_id=plan["experiment_id"],
        repository_sha=plan["repository_sha"],
        source_anchor=anchor,
        bound=bound,
        events=events,
    )


def deliver(root, plan, attempt, *, archive_core=False):
    packet = verified_packet(root, plan, attempt)
    options = {}
    if archive_core:
        from src.experiments.eth_mark_core_evidence_v1 import (
            core_directory,
            core_filename,
            verify_core,
        )

        if (root / "receipt.json").exists():
            receipt = read_v1(root / "receipt.json")
            source = digest_v1(packet)
            rows = receipt["decisions"]
            require(
                receipt["experiment_id"] == plan["experiment_id"]
                and receipt["source_digest"] == source
                and 0 < len(rows) <= len(packet["events"]),
                "completed replay binding mismatch",
            )
            folder = core_directory(root, receipt)
            for ordinal, row in enumerate(rows):
                if row["decision_id"] is not None:
                    body = read_v1(folder / core_filename(row["decision_id"]))
                    require(digest_v1(body) == row["core_digest"], "original Core digest mismatch")
                    verify_core(
                        body, row, packet["events"][ordinal], plan["experiment_id"], source, ordinal
                    )
            return receipt
        # A partial execution must never be joined to a new Core replay.
        execution = uuid4().hex
        options["core_folder"] = root / "core" / execution
    receipt = replay_eth_mark_entry_v1(packet, experiment_id=plan["experiment_id"], **options)
    if archive_core:
        receipt["core_execution"] = execution
    publish_v1(root / "receipt.json", receipt)
    return receipt


def run(root, plan, retries, *, archive_core=False):
    root = root / digest_v1(plan["experiment_id"])
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        publish_v1(root / "plan.json", plan)
        selected = root / "selected.json"
        if selected.exists():
            return deliver(root, plan, read_v1(selected)["attempt"], archive_core=archive_core)
        attempts = root / "attempts"
        for path in sorted(attempts.glob("*")):
            if not (path / "gap.json").exists():
                publish_v1(path / "gap.json", dict(reason="interrupted before selection", at=now()))
        for index in range(retries + 1):
            attempt = uuid4().hex
            path = attempts / attempt
            started = now()
            publish_v1(
                path / "start.json", dict(attempt=attempt, started=started, plan=digest_v1(plan))
            )
            try:
                context = context_for_attempt()
                publish_v1(path / "context.json", dict(attempt=attempt, digest=digest_v1(context)))
                if "forecast_rule" in plan:
                    from src.experiments.eth_mark_second_forecast_v1 import live_observer

                    rows = capture_rows(
                        plan["count"], live_observer(path / "forecasts", plan, attempt)
                    )
                else:
                    rows = capture_rows(plan["count"])
                capture = dict(
                    attempt=attempt,
                    started=started,
                    plan=digest_v1(plan),
                    context=context,
                    rows=rows,
                )
                publish_v1(path / "capture.json", capture)
                publish_v1(
                    root / "anchors" / (attempt + ".json"),
                    dict(attempt=attempt, plan=digest_v1(plan), capture=digest_v1(capture)),
                )
                verified_packet(root, plan, attempt)
            except (
                ConnectionError,
                subprocess.SubprocessError,
                ValueError,
                KeyError,
                IndexError,
            ) as exc:
                publish_v1(path / "gap.json", dict(reason=str(exc), at=now()))
                if index == retries:
                    raise
                time.sleep(1)
                continue
            publish_v1(selected, dict(attempt=attempt))
            return deliver(root, plan, attempt, archive_core=archive_core)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--count", type=int, default=32)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True
    ).strip()
    receipt = run(args.root, plan_for(args.experiment_id, revision, args.count), 3)
    print(
        json.dumps({"experiment": receipt["experiment_id"], "decisions": len(receipt["decisions"])})
    )


if __name__ == "__main__":
    main()
