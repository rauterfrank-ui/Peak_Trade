"""One-sided, fixed-design downside estimates for paired Paper accounts only."""

from fractions import Fraction
from functools import lru_cache

from src.experiments import double_play_loss_support_v1 as support
from src.experiments.double_play_comparison_lock_v1 import pin, stamp

AXES = ("candidate", "delta")
GRID = 1 << 40


def _require(ok, reason):
    if not ok:
        raise ValueError("ECONOMICS_" + reason)


def _cdf_at_most(n, events, point, alpha):
    """Integer comparison of P[Bin(n, point / GRID) <= events] with alpha."""
    complement = GRID - point
    term = total = complement**n
    for j in range(1, events + 1):
        term = term * (n - j + 1) * point // (j * complement)
        total += term
    return total * alpha.denominator <= alpha.numerator * GRID**n


@lru_cache(maxsize=4096, typed=True)
def upper(n, events, alpha):
    """Upper Clopper-Pearson endpoint rounded outwards, including zero events."""
    _require(stamp(n) and type(events) is int and 0 <= events <= n, "COUNT")
    _require(isinstance(alpha, Fraction) and 0 < alpha < 1, "ALPHA")
    if events == n:
        return Fraction(1)
    lo, hi = 0, GRID
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if _cdf_at_most(n, events, mid, alpha):
            hi = mid
        else:
            lo = mid
    return Fraction(hi, GRID)


def extremes(xs, *, threshold, bound, alpha):
    """Inputs include incremental stress. Bound is independent of observed losses."""
    _require(xs and 0 < threshold <= bound, "SUPPORT")
    _require(min(xs) >= -bound, "SUPPORT_BREACH")
    losses = [-x for x in xs if x <= -threshold]
    probability = upper(len(xs), len(losses), alpha)
    return dict(
        events=len(losses),
        worst_loss=str(max([Fraction(0), -min(xs)])),
        mean_loss_when_extreme=str(sum(losses, Fraction()) / len(losses)) if losses else None,
        probability_upper=str(probability),
        loss_contribution_upper=str(bound * probability),
    )


def _ideal_count(axis, alpha, capacity):
    """Minimum per regime in the best possible case. Never extend a running panel."""
    cap, gain, floor = map(Fraction, (axis["bound"], axis["gain"], axis["floor"]))

    def feasible(n):
        q = upper(n, 0, alpha)
        return (
            q <= Fraction(axis["probability_limit"])
            and cap * q <= Fraction(axis["contribution_limit"])
            and gain - (gain + cap) * q > floor
        )

    lo, hi = 0, 1
    while not feasible(hi):
        if hi == capacity:
            return None
        lo, hi = hi, min(2 * hi, capacity)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if feasible(mid):
            hi = mid
        else:
            lo = mid
    return hi


def prepare(request, extra, alpha, number):
    """Bind the physical loss envelopes and comparison bins BEFORE any observation."""
    m = request["economics"]
    windows = request["windows"]
    _require(
        isinstance(m, dict)
        and set(m) - {"support_proof"}
        == {
            "basis",
            "contract",
            "currency",
            "risk_policy",
            "known_ns",
            "min_span_ns",
            "duration_ns",
            *AXES,
        }
        and pin(m["basis"])
        and all(m[key] == request[key] for key in ("contract", "risk_policy", "currency"))
        and stamp(m["known_ns"])
        and m["known_ns"] <= request["issued_ns"]
        and stamp(m["min_span_ns"])
        and stamp(m["duration_ns"])
        and windows[-1]["start_ns"] - windows[0]["start_ns"] >= m["min_span_ns"]
        and all(w["end_ns"] - w["start_ns"] > m["duration_ns"] for w in windows),
        "MANDATE",
    )
    bounds = support.derive(request, number) if "support_proof" in m else None
    axes = {}
    capacity = request["design"]["capacity"]
    for key in AXES:
        row = m[key]
        _require(
            isinstance(row, dict)
            and set(row) - {"raw_loss_bound"}
            == {"threshold", "gain", "probability_limit", "contribution_limit"}
            and ("raw_loss_bound" in row or bounds is not None),
            "FIELDS",
        )
        values = {k: number(v) for k, v in row.items()}
        minimum = Fraction(bounds[key]) if bounds else Fraction()
        raw = values.pop("raw_loss_bound", minimum)
        _require(raw >= minimum, "UNDERSTATED_BOUND")
        bound = raw + extra
        floor = number(request["floor"]) if key == "delta" else Fraction(0)
        _require(
            bound > extra
            and 0 < values["threshold"] <= bound
            and values["gain"] > floor
            and 0 < values["probability_limit"] < 1
            and 0 < values["contribution_limit"] <= bound,
            "LIMITS",
        )
        axis = dict(bound=str(bound), floor=str(floor), **{k: str(v) for k, v in values.items()})
        axis["best_case_blocks_per_regime"] = _ideal_count(axis, alpha, capacity)
        axes[key] = axis
    counts = [a["best_case_blocks_per_regime"] for a in axes.values()]
    minimum = None if None in counts else max(counts) * len(request["regimes"])
    return dict(
        loss_support=bounds,
        minimum_economic_blocks=minimum,
        feasible_at_best=minimum is not None and minimum <= len(windows),
        name="FIXED_REGIME_NET_LOWER_BOUND",
        basis=m["basis"],
        axes=axes,
        alpha=str(alpha),
        grid=GRID,
        assumption="IID_WITHIN_REGIME",
    )


def estimate(xs, axis, alpha):
    """Simultaneous one-sided bounds, with no upper support assumption on gains.

    X >= G - G*I(X<G) - T*I(X<0) - (L-T)*I(X<=-T) if X >= -L.
    The same extreme probability enters both checks, never two loss charges.
    """
    t, cap, gain = map(Fraction, (axis["threshold"], axis["bound"], axis["gain"]))
    risk = extremes(xs, threshold=t, bound=cap, alpha=alpha)
    tail = Fraction(risk["probability_upper"])
    negative = upper(len(xs), sum(x < 0 for x in xs), alpha)
    below = upper(len(xs), sum(x < gain for x in xs), alpha)
    lower = gain * (1 - below) - t * negative - (cap - t) * tail
    return dict(
        blocks=len(xs),
        **risk,
        negative_upper=str(negative),
        below_gain_upper=str(below),
        stressed_mean=str(sum(xs, Fraction()) / len(xs)),
        net_lower=str(lower),
        tail_ok=tail <= Fraction(axis["probability_limit"])
        and cap * tail <= Fraction(axis["contribution_limit"]),
        net_ok=lower > Fraction(axis["floor"]),
    )


def evaluate(method, samples):
    """One final look only. No weights inferred from the most favorable regime."""
    axes = method["axes"]
    alpha = Fraction(method["alpha"])
    results = {}
    failures = []
    for regime, rows in samples.items():
        results[regime] = {}
        for key in AXES:
            result = estimate([row[key] for row in rows], axes[key], alpha)
            results[regime][key] = result
            for check in ("tail_ok", "net_ok"):
                if not result[check]:
                    failures.append(dict(regime=regime, axis=key, check=check))
    worst = {key: str(min(Fraction(r[key]["net_lower"]) for r in results.values())) for key in AXES}
    return dict(by_regime=results, worst_net_lower=worst, failures=failures)
