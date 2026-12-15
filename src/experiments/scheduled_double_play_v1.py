"""Offline labels for the original Paper decisions. No execution or policy authority."""

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal as D
from typing import Any

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.scheduled_core_learning_v1 import _require

HORIZONS = (30, 60, 180)
MAX_LAG = 5


@dataclass(frozen=True)
class Point:
    decision: str
    episode: str
    cycle: str
    source: str
    observed: float
    book_time: float
    stamp: float
    deadline: float
    mark: D
    distance: D
    counter: D
    old: D
    target: D | None
    switched: bool
    book: Any
    fee: D
    unit: D
    booked: D | None = None
    blocked: tuple = ()

    def cash(self, change):
        result = self.book.execution_v1("BUY" if change > 0 else "SELL", abs(change))
        if result is None:
            return None
        return result[1] * self.unit * ((-1 if change > 0 else 1) - self.fee)

    def inputs(self):
        # The realized fill and subsequent observations never enter these features.
        ratio = self.counter / self.distance
        spread = (self.book.asks[0][0] - self.book.bids[0][0]) * 10000 / self.mark
        return dict(
            action="TURN" if self.switched else "HOLD",
            old_side="LONG" if self.old > 0 else "SHORT",
            cm_over_d=str(ratio),
            spread_bps=str(spread),
            book_age_seconds=self.observed - self.book_time,
        )


def _window(points, times, path, i, horizon):
    start = points[i]
    if start.target is None:
        return dict(status="BLOCKED", reasons=list(start.blocked))
    goal = start.stamp + horizon
    j = bisect_left(times, goal)
    if j == len(times):
        return dict(status="END")
    end = points[j]
    if end.book_time - goal > MAX_LAG:
        return dict(status="LATE")
    if end.observed >= start.deadline or end.deadline != start.deadline:
        return dict(status="FUNDING_UNRESOLVED")
    old, new = start.old, start.target
    enter = start.cash(new - old)
    close = start.cash(-old)
    hold = end.cash(-old)
    finish = end.cash(-new)
    actual_exit = end.cash(-end.old)
    if None in (enter, close, hold, finish, actual_exit):
        return dict(status="DEPTH")
    # Settle every alternative at the same book, before any decision there.
    turn = enter + finish
    actual = path[j] - path[i] + actual_exit
    gain = turn - old * start.mark * start.unit
    advantage = turn - actual
    leave = close - hold
    reopen = turn - close
    won = min(gain, turn - hold, reopen, advantage) > 0
    intervening = start.episode != end.episode
    intervening_seconds = next(
        (p.stamp - start.stamp for p in points[i + 1 : j] if p.switched), None
    )
    label = "NO_ADVANTAGE"
    if start.switched:
        label = "BOOKED_TURN"
    elif won:
        label = "LATER_TURN" if intervening else "MISSED_IN_WINDOW"
    # A sampled crossing is a warning, not a reconstruction of a protective fill.
    adverse = any(
        (p.mark - start.mark) * (1 if new > 0 else -1) <= -start.distance for p in points[i + 1 : j]
    )
    delayed = None
    nxt = points[i + 1]
    if start.stamp < nxt.book_time <= start.stamp + MAX_LAG and nxt.observed < goal:
        cash, flat = nxt.cash(new - old), nxt.cash(-old)
        if cash is not None and flat is not None:
            delayed = cash + finish > max(old * start.mark * start.unit, hold, flat, actual)
    return dict(
        status="MEASURED",
        label=label,
        end=end.decision,
        known_at=end.observed,
        lag_seconds=end.book_time - goal,
        seconds_to_later_turn=intervening_seconds,
        exit_minus_hold=str(leave),
        turn_minus_exit=str(reopen),
        turn_minus_hold=str(turn - hold),
        turn_net_from_mark=str(gain),
        turn_minus_recorded=str(advantage),
        crossed_protection_distance=adverse,
        next_book_advantage=delayed,
    )


def measure(points):
    _require(points and len({p.decision for p in points}) == len(points), "TURN_DUPLICATE")
    path = [D(0)]
    previous = None
    closed = set()
    for p in points:
        _require(
            p.mark > 0
            and p.distance > 0
            and p.counter >= 0
            and p.unit > 0
            and 0 <= p.fee < 1
            and p.old
            and 0 < p.book_time <= p.observed <= p.stamp < p.deadline
            and (p.target is None or p.old * p.target < 0)
            and (p.target is None) == bool(p.blocked)
            and (p.counter >= p.distance) == p.switched
            and p.episode not in closed,
            "TURN_INPUT",
        )
        if previous:
            _require(
                previous.book_time < p.book_time
                and previous.stamp < p.observed
                and previous.unit == p.unit
                and previous.fee == p.fee
                and (previous.episode != p.episode) == previous.switched
                and (previous.target if previous.switched else previous.old) == p.old,
                "TURN_CONTINUITY",
            )
        if p.switched:
            _require(
                p.target and p.booked is not None and p.cash(p.target - p.old) == p.booked,
                "TURN_FILL",
            )
            closed.add(p.episode)
        else:
            _require(p.booked is None, "TURN_UNBOOKED")
        path.append(path[-1] + (p.booked or D(0)))
        previous = p
    times = [p.book_time for p in points]
    rows = []
    for i, p in enumerate(points):
        rows.append(
            dict(
                decision=p.decision,
                episode=p.episode,
                cycle=p.cycle,
                source=p.source,
                observed=p.observed,
                stamp=p.stamp,
                mark=str(p.mark),
                old=str(p.old),
                target=str(p.target) if p.target is not None else None,
                features=p.inputs(),
                windows={str(h): _window(points, times, path, i, h) for h in HORIZONS},
            )
        )
    return rows


def summary(rows):
    result = {}
    for h in map(str, HORIZONS):
        counts = Counter()
        for row in rows:
            w = row["windows"][h]
            counts[w.get("label", w["status"])] += 1
            if (
                w.get("label") == "BOOKED_TURN"
                and D(w["exit_minus_hold"]) > 0
                and D(w["turn_minus_exit"]) < 0
            ):
                counts["EXIT_HELPED_ENTRY_HURT"] += 1
        result[h] = dict(counts)
    return result


def _samples(rows):
    # Fixed chronological thinning, never select on return or on future success.
    until = {}
    for r in rows:
        f = r["features"]
        for h, w in r["windows"].items():
            if w["status"] != "MEASURED" or r["observed"] <= until.get(h, 0):
                continue
            until[h] = w["known_at"]
            labels = dict(
                EXIT_POSITIVE=D(w["exit_minus_hold"]) > 0,
                ENTRY_POSITIVE=D(w["turn_minus_exit"]) > 0,
            )
            if f["action"] == "HOLD":
                for name in ("MISSED_IN_WINDOW", "LATER_TURN"):
                    labels[name] = w["label"] == name
            for name, outcome in labels.items():
                key = "/".join((h, f["action"], f["old_side"], name))
                yield key, f, int(outcome)


def fit(batch):
    """Fixed research comparison. Costs and future labels are never input features."""
    _require(batch["slot"] == 2, "TURN_DEVELOPMENT_ONLY")
    cells = {}
    for key, f, y in _samples(batch["rows"]):
        # Conditional frequencies use the historic spread and fraction of the existing
        # distance. No learned threshold is sent back to L10.
        cell = cells.setdefault(key, dict(n=0, positive=0, spread_sum="0", ratio_sum="0"))
        cell["n"] += 1
        cell["positive"] += y
        for field, k in (("spread_sum", "spread_bps"), ("ratio_sum", "cm_over_d")):
            cell[field] = str(D(cell[field]) + D(f[k]))
    models = {}
    for key, cell in cells.items():
        n = cell["n"]
        models[key] = dict(
            n=n,
            base=cell["positive"] / n,
            spread_mean=str(D(cell["spread_sum"]) / n),
            ratio_mean=str(D(cell["ratio_sum"]) / n),
            groups={},
        )
    for key, f, y in _samples(batch["rows"]):
        model = models[key]
        group = model["groups"].setdefault(_group(model, f), dict(n=0, positive=0))
        group["n"] += 1
        group["positive"] += y
    return models


def _group(model, f):
    return str(int(D(f["spread_bps"]) > D(model["spread_mean"]))) + str(
        int(D(f["cm_over_d"]) > D(model["ratio_mean"]))
    )


def evaluate(batch, prior=None):
    """Only score an already frozen, compatible Paper 2 plan on Paper 5."""
    if batch["slot"] == 2:
        return dict(status="DEVELOPMENT", models=fit(batch))
    _require(batch["slot"] == 5, "TURN_PAPER_ONLY")
    if not prior:
        return dict(status="NO_FROZEN_PLAN")
    source = prior["batch"]
    _require(
        source["slot"] == 2
        and source["scope"] == batch["scope"]
        and source["session"] != batch["session"]
        and source["completed"] <= prior["frozen_at"] < batch["created"]
        and source["projection"] != batch["projection"]
        and {r["decision"] for r in source["rows"]}.isdisjoint(r["decision"] for r in batch["rows"])
        and prior["result"] == dict(status="DEVELOPMENT", models=fit(source)),
        "TURN_SPLIT",
    )
    scores = {}
    for key, f, y in _samples(batch["rows"]):
        model = prior["result"]["models"].get(key)
        group = model and model["groups"].get(_group(model, f))
        score = scores.setdefault(
            key, dict(n=0, missing=0, base_brier_sum=0.0, conditional_brier_sum=0.0)
        )
        if not group:
            score["missing"] += 1
            continue
        score["n"] += 1
        score["base_brier_sum"] += (y - model["base"]) ** 2
        score["conditional_brier_sum"] += (y - group["positive"] / group["n"]) ** 2
    return dict(
        status="SCORED" if any(v["n"] for v in scores.values()) else "NO_MATCH",
        frozen=digest_v1(prior),
        scores=scores,
    )
