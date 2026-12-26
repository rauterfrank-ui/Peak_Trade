"""Final PT1M marks for one independent analytical session. No venue authority."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isfinite
from statistics import fmean

from scripts.ops.independent_paper_model_v1 import MINUTES, MIN_WINDOWS, digest
from src.experiments.slot_entry_economics_v1 import _marks


def check(ok):
    if not ok:
        raise ValueError("SHADOW_HISTORY_BINDING")


def history(card, now):
    window = card.entry.card_window
    inputs = card.inputs
    stamp = inputs["c1_open_unix"]
    source = inputs["windows"]["mark-candles"]
    check(
        window.directory.name == inputs["window_directory"]
        and window.sources == inputs["windows"]
        and window.key[0] == card.state.session_id
        and window.key[3] == card.market.native_id
        and window.key[4] == stamp == int(card.market.market_event_unix // 60) * 60 - 60
        and now < card.body["valid_until_unix"]
    )
    raw = (window.directory / "mark-candles.json").read_bytes()
    check(
        sha256(raw).hexdigest() == source["sha256"]
        and stamp + 60 <= source["received_at_unix"] <= now
    )
    received = datetime.fromtimestamp(source["received_at_unix"], timezone.utc).isoformat()
    samples = _marks(card.bound, json.loads(raw), received, stamp, now, "OKX")
    return [float(s.mark_price) for s in samples], stamp, source["sha256"]


def fit_prior(plan, marks):
    """One historical batch known on receipt. Never backdate individual forecasts."""
    check(
        plan["side"] in ("BUY", "SELL")
        and plan["minutes"] == MINUTES
        and len(marks) == MIN_WINDOWS * MINUTES + 1
        and all(type(x) in (float, int) and isfinite(x) and x > 0 for x in marks)
        and 0 < plan["end"] <= plan["holdout"] < float("inf")
    )
    direction = 1 if plan["side"] == "BUY" else -1
    gross = fmean(
        direction * (marks[i + MINUTES] - marks[i]) / marks[i]
        for i in range(0, len(marks) - 1, MINUTES)
    )
    check(isfinite(gross))
    body = dict(plan=plan, marks=marks, versions=[dict(gross=gross, count=MIN_WINDOWS)])
    return dict(body, version=digest(body))


def prepare(windows, card, review):
    """Exclude the entire directional lookback from the historical training set."""
    check(windows.key == digest(windows.plan) == digest(windows.read("plan")))
    now = review["observed_unix"]
    prices, stamp, source = history(card, now)
    check(
        len(prices) > MINUTES and isfinite(float(card.market.mark)) and float(card.market.mark) > 0
    )
    # Five complete PT1M intervals plus the current distinct mark.
    path = (*prices[-MINUTES - 1 :], float(card.market.mark))
    measurement = review["shadow_measurement"]
    measurement["direction"] = dict(path=path, source=source, c1=stamp, minutes=MINUTES)
    if windows.ready:
        measurement["basis"] = "SESSION"
        return windows.load(card.market)
    if not hasattr(windows, "history_key"):
        train = prices[: -MINUTES - 1][-(MIN_WINDOWS * MINUTES + 1) :]
        if len(train) < MIN_WINDOWS * MINUTES + 1:
            measurement["basis"] = "INSUFFICIENT_HISTORY"
            return None
        record = dict(
            plan=windows.key,
            source=source,
            end=stamp - MINUTES * 60,
            holdout=now,
            marks=train,
            card=review["card_version"],
            authority="NONE",
        )
        key = digest(record)
        windows.store("history-" + key, record)
        windows.history_key = key
    key = windows.history_key
    record = windows.read("history-" + key)
    check(digest(record) == key and record["plan"] == windows.key and record["holdout"] <= now)
    measurement.update(basis="HISTORICAL", history=key, history_cutoff=record["holdout"])
    if min(card.market.market_event_unix, card.market.book_event_unix) <= record["holdout"]:
        return None
    b = windows.plan["binding"]
    return {
        side: fit_prior(
            dict(
                instrument=b["instrument"],
                native=b["native"],
                side=side,
                minutes=MINUTES,
                history=key,
                end=record["end"],
                holdout=record["holdout"],
            ),
            record["marks"],
        )
        for side in windows.plan["sides"]
    }
