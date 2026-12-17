"""Step 33. Isolate ranking time from lagged Kaufman efficiency on archived marks."""

from dataclasses import asdict
from decimal import Decimal as D
import math

from src.experiments.double_play_comparison_lock_v1 import sealed, read
from src.ops.peak_trade_economic_ranking_runtime_v1.score_construction_v1 import (
    build_balanced_movement_scores_v1,
)
from src.ops.peak_trade_ranking_feature_production_v1 import pure_compute_v1 as movement
from src.research import cross_sectional_path_efficiency_continuation_v1_score_v1 as research

MINUTE = 60000
HORIZON = 15
LIMIT = 20
N = research.DEFAULT_LOOKBACK_N
LAG = research.DEFAULT_SIGNAL_LAG_BARS


def check(ok, reason):
    if not ok:
        raise ValueError("PATH_STUDY_" + reason)


def series(marks, received_ms):
    result = {}
    for m in marks:
        check(m.confirm in ("0", "1"), "CONFIRM")
        if m.confirm == "0":
            continue
        t = int(m.ts_ms)
        x = D(m.mark_px)
        check(
            t > 0
            and t % MINUTE == 0
            and t + MINUTE <= received_ms
            and t not in result
            and x.is_finite()
            and x > 0,
            "MARK",
        )
        result[t] = m.mark_px
    check(result, "EMPTY")
    return result


def efficiency(prices):
    check(len(prices) >= N + LAG + 1, "WARMUP")
    values = [D(v) for v in prices[-(N + LAG + 1) :]]
    check(all(v.is_finite() and v > 0 for v in values), "PRICE")
    raw = research.compute_net_and_path_sum_v1(
        tuple(map(float, values)), lookback_n=N, signal_lag_bars=LAG, epoch_index=len(values) - 1
    )
    check(raw is not None, "CORE")
    net, path = raw
    first, last = values[0], values[-1 - LAG]
    side = int(last > first) - int(last < first)
    if side:
        check(path > 0 and net * side > 0 and abs(net) <= path, "SIGN")
    return dict(
        first=str(first),
        last=str(last),
        raw_net=net,
        path=path,
        direction=side,
        efficiency=abs(net) / path if side else None,
        status="DIRECTION" if side else "ZERO_PATH" if not path else "TIE",
    )


def rank(identities, data, ends):
    check(
        set(identities) == set(data) == set(ends) and len(set(identities.values())) == len(data),
        "UNIVERSE",
    )
    vol, amp, prices = {}, {}, {}
    for key, points in data.items():
        end = ends[key]
        times = range(end - (movement.MARK_COUNT - 1) * MINUTE, end + MINUTE, MINUTE)
        check(all(t in points for t in times), "GAP")
        x = tuple(points[t] for t in times)
        vol[key] = float(movement.population_sigma_log_returns_v1(x))
        amp[key] = float(movement.pt1m_mid_relative_range_v1(x))
        prices[key] = x
    scores = build_balanced_movement_scores_v1(
        identities=identities, volatility_raw_by_id=vol, amplitude_raw_by_id=amp
    )
    return [
        dict(
            **asdict(score),
            rank=i,
            end=ends[score.canonical_instrument_id],
            signal=efficiency(prices[score.canonical_instrument_id]),
            historical_filter=research.is_eligible_universe_instrument_v1(
                score.canonical_instrument_id
            ),
        )
        for i, score in enumerate(scores, 1)
    ]


def freeze(identities, prefix, at):
    check(all(max(v) == at for v in prefix.values()), "CUTOFF")
    ranking = rank(identities, prefix, dict.fromkeys(prefix, at))
    top = ranking[:LIMIT]
    check(len(top) == LIMIT and all(r["signal"]["direction"] for r in top), "GROUP_UNAVAILABLE")
    ordered = sorted(top, key=lambda r: (-r["signal"]["efficiency"], r["canonical_instrument_id"]))
    members = [
        dict(
            id=r["canonical_instrument_id"],
            rank=r["rank"],
            direction=r["signal"]["direction"],
            start=prefix[r["canonical_instrument_id"]][at],
            group="straighter" if i < LIMIT // 2 else "other",
        )
        for i, r in enumerate(ordered)
    ]
    return sealed(dict(at=at, ranking=ranking, members=members))


def measure(packet, anchor, future):
    frozen = read(packet, anchor)
    at = frozen["at"]
    times = [at + k * MINUTE for k in range(1, HORIZON + 1)]
    results = []
    for m in frozen["members"]:
        p = future[m["id"]]
        check(
            sorted(p) == times and all(D(v).is_finite() and D(v) > 0 for v in p.values()),
            "FOLLOWUP",
        )
        start, end = D(m["start"]), D(p[times[-1]])
        move = int(end > start) - int(end < start)
        results.append(
            dict(
                **m,
                finish=str(end),
                continued=move * m["direction"] > 0,
                flat=move == 0,
                gross_bp=10000 * m["direction"] * math.log(float(end / start)),
            )
        )
    groups = {}
    for name in ("straighter", "other"):
        subset = [r for r in results if r["group"] == name]
        groups[name] = dict(
            continued=sum(r["continued"] for r in subset),
            mean_bp=math.fsum(r["gross_bp"] for r in subset) / len(subset),
        )
    return dict(anchor=anchor, end=times[-1], rows=results, groups=groups)


def synchronize(identities, data, original):
    end = min(max(points) for points in data.values())
    common = rank(identities, data, dict.fromkeys(data, end))
    a, b = ([r["venue_native_id"] for r in rows[:LIMIT]] for rows in (original, common))
    at = end - HORIZON * MINUTE
    prefix = {k: {t: v for t, v in values.items() if t <= at} for k, values in data.items()}
    packet = freeze(identities, prefix, at)
    future = {k: {t: v for t, v in values.items() if at < t <= end} for k, values in data.items()}
    return dict(
        common=common,
        end=end,
        removed=sorted(set(a) - set(b)),
        added=sorted(set(b) - set(a)),
        changed_first_five=sum(x != y for x, y in zip(a[:5], b[:5])),
        earlier=packet,
        comparison=measure(packet, packet["sha256"], future),
    )
