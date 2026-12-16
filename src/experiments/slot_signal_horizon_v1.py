"""Read-only, chronological L10 Paper diagnostics. Never authorizes a position."""

from collections import Counter
from decimal import Decimal as D
from math import isfinite
from statistics import median

from src.experiments import scheduled_double_play_v1 as dp
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

ARMS = {
    "base": (),
    "spread": ("spread_bps",),
    "scope": ("cm_over_d",),
    "both": ("spread_bps", "cm_over_d"),
}


def _require(ok, reason):
    if not ok:
        raise ValueError("SIGNAL_HORIZON_" + reason)


def _mean(values):
    return sum(values) / len(values) if values else None


def _fit(samples, features, keys, nominal):
    if not samples:
        return dict(status="NO_HISTORY", n=0)
    cuts = {k: _mean([D(x["features"][k]) for x in samples]) for k in keys}
    same = [
        x
        for x in samples
        if all((D(x["features"][k]) > cut) == (D(features[k]) > cut) for k, cut in cuts.items())
    ]
    boundaries = {k: str(v) for k, v in cuts.items()}
    if not same:
        return dict(status="NO_GROUP", n=0, boundaries=boundaries)
    values = [x["net_fraction"] for x in same]
    gains = [y for y in values if y > 0]
    losses = [y for y in values if y < 0]
    n = len(values)
    expected = _mean(values) * nominal
    return dict(
        status="ESTIMATE",
        n=n,
        boundaries=boundaries,
        parents=[x["decision"] for x in same],
        positive=len(gains),
        negative=len(losses),
        zero=n - len(gains) - len(losses),
        probability=len(gains) / n,
        gain_fraction=str(_mean(gains)) if gains else None,
        loss_fraction=str(_mean(losses)) if losses else None,
        range_fraction=[str(min(values)), str(max(values))],
        expected_quote=str(expected),
        choice="TURN" if expected > 0 else "CLOSE",
    )


def _duration(history):
    if not history:
        return None
    return dict(
        parents=[x["entry"] for x in history],
        signal_s=median(x["signal_s"] for x in history),
        holding_s=median(x["holding_s"] for x in history),
    )


def _forecast(*, decision, at, side, features, nominal, durations, samples):
    # No current fill, later book, eventual exit or learned label in this interface.
    closed = [x for x in durations if x["confirmed_ns"] < D(str(at)) * 10**9]
    training = [x for x in samples if x["known"] < at and x["side"] == side]
    body = dict(
        decision=decision,
        as_of=at,
        side=side,
        features=features,
        nominal_quote=str(nominal),
        matched=_duration([x for x in closed if x["side"] == side]),
        pooled=_duration(closed),
        training=[x["decision"] for x in training],
        models={name: _fit(training, features, keys, nominal) for name, keys in ARMS.items()},
    )
    return dict(body, sha256=canonical_digest_v1(body))


def _score(cases, arm):
    predictions = [(c["forecast"]["models"][arm], D(c["window"]["turn_minus_exit"])) for c in cases]
    avoided = [y for pred, y in predictions if pred["choice"] == "CLOSE"]
    return dict(
        n=len(cases),
        positive=sum(y > 0 for _, y in predictions),
        average_probability=_mean([pred["probability"] for pred, _ in predictions]),
        positive_rate=_mean([int(y > 0) for _, y in predictions]),
        brier=_mean([(pred["probability"] - int(y > 0)) ** 2 for pred, y in predictions]),
        mae_quote=str(_mean([abs(D(pred["expected_quote"]) - y) for pred, y in predictions]))
        if cases
        else None,
        close_count=len(avoided),
        missed_gains=str(sum(y for y in avoided if y > 0)),
        avoided_losses=str(-sum(y for y in avoided if y < 0)),
        change_vs_always_turn=str(-sum(avoided)),
    )


def _summary(cases):
    timed = [c for c in cases if c["forecast"]["matched"] and c["duration"]["status"] == "CLOSED"]
    measured = [c for c in cases if c["window"]["status"] == "MEASURED"]
    comparable = [
        c
        for c in measured
        if all(p["status"] == "ESTIMATE" for p in c["forecast"]["models"].values())
    ]
    disjoint = []
    for c in comparable:
        if not disjoint or c["forecast"]["as_of"] > disjoint[-1]["window"]["known_at"]:
            disjoint.append(c)

    def score(rows):
        return {name: _score(rows, name) for name in ARMS}

    return dict(
        windows=dict(Counter(c["window"]["status"] for c in cases)),
        direction_correct=sum(c["window"]["signed_mark_return"] > 0 for c in measured),
        direction_flat=sum(c["window"]["signed_mark_return"] == 0 for c in measured),
        favorable_mark_without_net_gain=sum(
            c["window"]["signed_mark_return"] > 0 and D(c["window"]["turn_minus_exit"]) <= 0
            for c in measured
        ),
        net_positive=sum(D(c["window"]["turn_minus_exit"]) > 0 for c in measured),
        measured=len(measured),
        timed=len(timed),
        mae_seconds={
            group: {
                key: _mean([abs(c["duration"][key] - c["forecast"][group][key]) for c in timed])
                for key in ("signal_s", "holding_s")
            }
            for group in ("matched", "pooled")
        },
        coverage={
            name: dict(Counter(c["forecast"]["models"][name]["status"] for c in cases))
            for name in ARMS
        },
        available={
            name: _score(
                [c for c in measured if c["forecast"]["models"][name]["status"] == "ESTIMATE"], name
            )
            for name in ARMS
        },
        matched_cases=score(comparable),
        nonoverlapping=score(disjoint),
        nonoverlapping_decisions=[c["forecast"]["decision"] for c in disjoint],
    )


def _validate(points, session):
    # The existing measurement owner checks depth, signed turns, sequence and booked cash.
    dp.measure(points)
    books, links = session["books"], session["links"]
    _require(
        len(books) == len(links) + 1
        and len(points) == len(session["points"])
        and sum(p.switched for p in points) == len(links),
        "SIZE",
    )
    n = 0
    for p, row in zip(points, session["points"], strict=True):
        _require(
            all(isfinite(t) for t in (p.book_time, p.observed, p.stamp, p.deadline))
            and p.decision == row["decision"]
            and p.episode == row["episode"] == books[n]["episode_after"]
            and p.old == D(books[n]["target"])
            and p.cycle == row["cycle"]
            and p.stamp == row["stamp"]
            and row["role"]
            == ("EXIT" if p.switched else "HOLD_OPEN" if n == len(links) else "HOLD_CLOSED"),
            "POINT",
        )
        if not p.switched:
            continue
        link = links[n]
        prev, book = books[n : n + 2]
        _require(
            link["episode"] == p.episode
            and link["successor"] == book["episode_after"]
            and link["decision"] == book["decision"] == p.decision
            and link["fill"] == book["fill"]
            and link["research"]["entry"] == prev["decision"]
            and p.old == D(link["old"])
            and p.target == D(link["new"]) == D(book["target"])
            and D(book["mark"]) == p.mark
            and D(book["funding"]) == 0
            and p.stamp == link["booking"] == book["time"]
            and 0 < prev["time"] < link["event"] <= p.observed < p.stamp
            and type(link["confirmed_ns"]) is int
            and D(str(p.stamp)) * 10**9 <= link["confirmed_ns"],
            "FILL_OR_CLOCK",
        )
        n += 1
    _require(n == len(links) and session["open_episode"] == books[-1]["episode_after"], "CHAIN")


def compare_signal_horizons_v1(points, session):
    """Use one verified session per call. Labels mature before a later packet can use them."""
    _validate(points, session)
    links = session["links"]
    cases, closed, samples, pending = [], [], [], []
    path, times = [D(0)], []
    initial = None
    for i, p in enumerate(points):
        times.append(p.book_time)
        # Resolve at the first qualifying book. Its receipt time gates subsequent fits.
        for start, case in pending.copy():
            forecast = case["forecast"]
            h = forecast["matched"]["signal_s"]
            entry = points[start]
            if p.book_time < entry.stamp + h:
                continue
            window = dp._window(points[: i + 1], times, path, start, h)
            window.update(
                goal_unix=entry.stamp + h, first_book_unix=p.book_time, first_observed=p.observed
            )
            case["window"] = window
            pending.remove((start, case))
            if window["status"] != "MEASURED":
                continue
            net = D(window["turn_minus_exit"])
            _require(D(window["exit_minus_hold"]) + net == D(window["turn_minus_hold"]), "CASH")
            window["signed_mark_return"] = float(
                (p.mark - entry.mark) / entry.mark * (1 if entry.target > 0 else -1)
            )
            window["other_turn_before_end"] = any(q.switched for q in points[start + 1 : i])
            samples.append(
                dict(
                    decision=entry.decision,
                    known=window["known_at"],
                    side=forecast["side"],
                    features=forecast["features"],
                    net_fraction=net / D(forecast["nominal_quote"]),
                )
            )
        path.append(path[-1] + (p.booked or D(0)))
        if not p.switched:
            continue
        link = links[len(cases)]
        prev = session["books"][len(cases)]
        duration = dict(
            status="CLOSED",
            entry=prev["decision"],
            exit=p.decision,
            side="BUY" if p.old > 0 else "SELL",
            signal_s=link["event"] - prev["time"],
            holding_s=p.stamp - prev["time"],
            delay_s=p.stamp - link["event"],
            confirmed_ns=link["confirmed_ns"],
            booked_net_quote=link["old_net"],
        )
        if cases:
            cases[-1]["duration"] = duration
            closed.append(duration)
        else:
            initial = duration
        forecast = _forecast(
            decision=p.decision,
            at=p.observed,
            side="BUY" if p.target > 0 else "SELL",
            features=p.inputs(),
            nominal=abs(p.target) * p.mark * p.unit,
            durations=closed,
            samples=samples,
        )
        case = dict(
            forecast=forecast,
            source=p.source,
            episode=link["successor"],
            trigger=link["event"],
            fill=p.stamp,
            window=dict(status="NO_DURATION"),
        )
        cases.append(case)
        if forecast["matched"]:
            case["window"] = dict(status="END", goal_unix=p.stamp + forecast["matched"]["signal_s"])
            pending.append((i, case))
    if cases:
        cases[-1]["duration"] = dict(
            status="OPEN", lower_bound_s=points[-1].stamp - cases[-1]["fill"]
        )
    return dict(
        session=session["session"],
        revision=session["revision"],
        currency=session["currency"],
        status="DEVELOPMENT_ONLY",
        authority="NONE",
        points=len(points),
        initial=initial,
        cases=cases,
        summary=_summary(cases),
    )
