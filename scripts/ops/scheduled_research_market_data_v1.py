"""Collect a closed OKX futures research window for one scheduled GitHub run."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
from urllib.parse import urlencode

from scripts.ops import ingest_okx_futures_public_market_data_canonical_dataset_staging_v1 as okx

NATIVE = okx.NATIVE_INSTRUMENT_ID
SERIES = {
    "ohlcv": ("/api/v5/market/history-candles", NATIVE),
    "mark": ("/api/v5/market/history-mark-price-candles", NATIVE),
    "index": ("/api/v5/market/history-index-candles", okx.OKX_INDEX_CANDLE_INST_ID),
    "funding": ("/api/v5/public/funding-rate-history", NATIVE),
}


def utc_text(value):
    return value.isoformat().replace("+00:00", "Z")


def read_page(path, params, limiter):
    url = okx.OKX_API_BASE_URL + path + "?" + urlencode(params)
    status, body, _ = okx.fetch_with_retry(
        url, timeout_seconds=15, max_response_bytes=2_000_000, rate_limiter=limiter
    )
    if status != 200:
        raise ValueError(f"OKX_PUBLIC_GET_FAILED:{status}")
    payload = json.loads(body)
    if payload["code"] != "0" or not isinstance(payload["data"], list) or not payload["data"]:
        raise ValueError("OKX_DATA_REQUIRED")
    return body, payload["data"]


def collect(output, *, run_id, revision, run_created_at):
    created = datetime.fromisoformat(run_created_at.replace("Z", "+00:00")).astimezone(timezone.utc)
    stop = created.replace(hour=0, minute=0, second=0, microsecond=0)
    start = stop - timedelta(days=1)
    if stop > datetime.now(timezone.utc):
        raise ValueError("CLOSED_WINDOW_REQUIRED")
    start_ms, stop_ms = (int(v.timestamp()) * 1000 for v in (start, stop))
    output.mkdir(parents=True, exist_ok=False)
    pages = []
    limiter = okx.RateLimiter()

    def fetch(name, page, path, params):
        requested = utc_text(datetime.now(timezone.utc))
        body, rows = read_page(path, params, limiter)
        received = utc_text(datetime.now(timezone.utc))
        name = f"{name}_p{page:04d}.json"
        (output / name).write_bytes(body)
        pages.append(
            dict(
                name=name,
                path=path,
                params=params,
                requested=requested,
                received=received,
                sha256=sha256(body).hexdigest(),
            )
        )
        return rows

    instruments = fetch(
        "instrument", 0, "/api/v5/public/instruments", {"instId": NATIVE, "instType": "SWAP"}
    )
    if len(instruments) != 1:
        raise ValueError("AMBIGUOUS_INSTRUMENT")
    okx.validate_eth_usdt_swap_instrument(instruments[0])
    for series, (path, instrument) in SERIES.items():
        cursor = stop_ms
        for page in range(40):
            params = {"instId": instrument, "limit": "100", "after": str(cursor)}
            if series != "funding":
                params["bar"] = "1m"
            rows = fetch(series, page, path, params)
            earliest = min(
                int(row["fundingTime"] if series == "funding" else row[0]) for row in rows
            )
            if earliest >= cursor:
                raise ValueError("PAGINATION_NOT_ADVANCING")
            if earliest <= start_ms:
                break
            cursor = earliest
        else:
            raise ValueError("SOURCE_WINDOW_INCOMPLETE")
    manifest = dict(
        schema="github_scheduled_okx_research_v1",
        run_id=run_id,
        revision=revision,
        start=utc_text(start),
        end=utc_text(stop - timedelta(minutes=1)),
        instrument=NATIVE,
        run_created_at=run_created_at,
        pages=pages,
    )
    (output / "source.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--run-created-at", required=True)
    args = parser.parse_args()
    if (os.environ.get("GITHUB_EVENT_NAME"), os.environ.get("GITHUB_REF")) != (
        "schedule",
        "refs/heads/main",
    ):
        parser.error("Scheduled default-branch delivery required")
    collect(
        args.output,
        run_id=os.environ["GITHUB_RUN_ID"],
        revision=os.environ["GITHUB_SHA"],
        run_created_at=args.run_created_at,
    )
