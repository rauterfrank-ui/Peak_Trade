"""Research forecasts from consecutive public ETH marks, isolated per capture attempt."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from src.experiments import canonical_regime_aware_evaluation_v1 as sl08
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

RULE = dict(
    version="eth_two_mark_direction_v1",
    signal="two consecutive strictly rising or falling OKX mark price changes",
    horizon_ms=1000,
    tolerance_ms=500,
    overlap="three fresh marks after target",
    equal="FLAT",
    missing="UNAVAILABLE",
)


class ForecastWindow:
    def __init__(self, plan, attempt):
        if plan["forecast_rule"] != RULE:
            raise ValueError("unrecognized ETH forecast rule")
        self.binding = dict(
            plan=digest_v1(plan), acquisition=plan["experiment_id"], attempt=attempt
        )
        self.recent = []
        self.pending = None
        self.targets = {}
        self.last_event = None

    def observe(self, ordinal, row):
        msg = json.loads(row["raw"])
        (data,) = msg["data"]
        if (
            msg["arg"] != {"instId": "ETH-USDT-SWAP", "channel": "mark-price"}
            or data["instId"] != "ETH-USDT-SWAP"
            or data["instType"] != "SWAP"
        ):
            raise ValueError("wrong ETH forecast source")
        if not (
            isinstance(data["ts"], str)
            and re.fullmatch(r"[0-9]{1,15}", data["ts"])
            and isinstance(data["markPx"], str)
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", data["markPx"])
        ):
            raise ValueError("invalid mark event")
        price = Decimal(data["markPx"])
        if not price.is_finite() or price <= 0:
            raise ValueError("invalid mark price")
        point = dict(
            ordinal=ordinal,
            ts=int(data["ts"]),
            price=str(price),
            received=row["utc"],
            row_digest=digest_v1(row),
        )
        if self.last_event is not None and point["ts"] <= self.last_event:
            raise ValueError("unordered mark events")
        self.last_event = point["ts"]
        if self.pending is not None:
            key, due = self.pending
            if point["ts"] >= due:
                if point["ts"] <= due + RULE["tolerance_ms"]:
                    self.targets[key] = point
                self.pending = None
            return None
        self.recent = (self.recent + [point])[-3:]
        if len(self.recent) < 3:
            return None
        a, b, c = (Decimal(p["price"]) for p in self.recent)
        if not (a < b < c or a > b > c):
            return None
        body = dict(
            **self.binding,
            points=self.recent,
            signal_ordinal=ordinal,
            predicted="bull" if c > b else "bear",
            target_ms=point["ts"] + RULE["horizon_ms"],
        )
        key = digest_v1(body)
        self.pending = key, body["target_ms"]
        self.targets[key] = None
        self.recent = []
        return key, body


def live_observer(folder, plan, attempt):
    window = ForecastWindow(plan, attempt)

    def observe(ordinal, row):
        forecast = window.observe(ordinal, row)
        if forecast:
            key, body = forecast
            publish_v1(folder / (key + ".json"), body)
            # Timestamp after durable publication and before receiving another frame.
            publish_v1(
                folder / (key + ".seal.json"),
                dict(forecast=key, persisted=datetime.now(timezone.utc).isoformat()),
            )

    return observe


def checked_forecasts(root, plan, attempt):
    capture = read_v1(root / "attempts" / attempt / "capture.json")
    window = ForecastWindow(plan, attempt)
    found = {}
    from src.experiments.high_vol_research_followup_v1 import instant

    previous = None
    for i, row in enumerate(capture["rows"]):
        received = instant(row["utc"])
        if previous is not None and received < previous:
            raise ValueError("unordered mark receipts")
        previous = received
        forecast = window.observe(i, row)
        if forecast:
            key, body = forecast
            folder = Path("attempts") / attempt / "forecasts"
            path = folder / (key + ".json")
            seal_path = folder / (key + ".seal.json")
            seal = read_v1(root / seal_path)
            if digest_v1(read_v1(root / path)) != key or seal["forecast"] != key:
                raise ValueError("live forecast differs from sealed capture")
            found[key] = (path, body, seal_path, seal)
    return found, window.targets


def evaluate_from_memory(base, root, saved, plan, attempt, decisions):
    from src.experiments.high_vol_research_followup_v1 import instant

    found, targets = checked_forecasts(root, plan, attempt)
    cutoff = instant(saved["created_at"])
    refs = {r["ref"]: r["digest"] for r in saved["artifacts"]}
    results = []
    for key, (path, body, seal_path, seal) in found.items():
        for name, expected in ((path, body), (seal_path, seal)):
            rel = (root / name).relative_to(base).as_posix()
            if refs.get(rel) != digest_v1(expected) or read_v1(base / rel) != expected:
                raise ValueError("forecast missing from SL02 or digest mismatch")
        start = body["points"][-1]
        decision_time = seal["persisted"]
        persisted = instant(decision_time)
        if not instant(start["received"]) <= persisted <= cutoff:
            raise ValueError("invalid forecast persistence time")
        target = targets[key]
        i = body["signal_ordinal"]
        core_id = decisions[i]["decision_id"] if i < len(decisions) else None
        result = dict(
            forecast_id=key,
            core_decision_id=core_id,
            predicted=body["predicted"],
            signal=start,
            persisted=decision_time,
            target=target,
            quality=None,
            status="UNAVAILABLE",
        )
        if target:
            if instant(target["received"]) > cutoff:
                raise ValueError("forecast target after SL02")
            # Backlogged data must never give retrospective predictions credit.
            if persisted.value >= body["target_ms"] * 1_000_000 or persisted >= instant(
                target["received"]
            ):
                result["status"] = "LATE"
            else:
                change = Decimal(target["price"]) - Decimal(start["price"])
                result["status"] = "FLAT"
                if change:
                    realized = "bull" if change > 0 else "bear"
                    result["quality"] = sl08.evaluate_direction_forecast_v1(
                        body["predicted"],
                        realized,
                        decision_time.replace("+00:00", "Z"),
                        start["received"].replace("+00:00", "Z"),
                        target["received"].replace("+00:00", "Z"),
                    )
                    result["status"] = result["quality"]["quality"]
        results.append(result)
    return results
