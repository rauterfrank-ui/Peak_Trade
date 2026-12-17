"""Step 35. Offline, prefix-only pattern evidence. No signal or execution interface."""

from math import dist, exp, fsum, isfinite, isqrt, log, sqrt
from statistics import fmean, pstdev
from src.experiments.double_play_comparison_lock_v1 import sealed, read

LENGTHS = (5, 3, 8)
CLASSES = ("continue", "reverse", "flat")
ARMS = ("shape", "move", "kalman", "blocks", "change", "profile")


def check(ok, reason):
    if not ok:
        raise ValueError("PATTERN_" + reason)


def sign(x):
    return int(x > 0) - int(x < 0)


def beta(wins, n):
    check(type(wins) is int and type(n) is int and 0 <= wins <= n, "COUNTS")
    if not n:
        return None
    a, b = wins + 1, n - wins + 1
    return dict(
        n=n,
        wins=wins,
        alpha=a,
        beta=b,
        mean=a / (a + b),
        variance=a * b / ((a + b) ** 2 * (a + b + 1)),
    )


def z(values):
    scale = pstdev(values)
    if not scale:
        return None
    mu = fmean(values)
    return [(v - mu) / scale for v in values]


def kalman(closes, tick):
    """Local price level. Estimate process variance from past changes only."""
    check(tick > 0 and closes and all(isfinite(x) and x > 0 for x in closes), "PRICE")
    noise = tick * tick / 12
    level = closes[0]
    var = noise
    squared = 0.0
    out = [dict(level=level, variance=var, innovation=0.0, process=None)]
    for i, x in enumerate(closes[1:], 1):
        q = squared / (i - 1) if i > 1 else tick * tick
        pred = var + q
        gain = pred / (pred + noise)
        residual = x - level
        level += gain * residual
        var = (1 - gain) * pred
        out.append(
            dict(level=level, variance=var, innovation=residual / sqrt(pred + noise), process=q)
        )
        squared += (x - closes[i - 1]) ** 2
    return out


def blocks(counts):
    """Poisson Bayesian Blocks for equal-duration bins. Each endpoint owns its optimum."""
    check(all(type(x) is int and x >= 0 for x in counts), "ACTIVITY")
    sums = [0]
    best = [0.0]
    out = []
    for end, count in enumerate(counts, 1):
        sums.append(sums[-1] + count)

        # Fixed geometric prior with odds 1:2 per additional block.
        def score(start):
            k = sums[end] - sums[start]
            return best[start] + (k * log(k / (end - start)) if k else 0) - log(2)

        start = max(range(end), key=score)
        best.append(score(start))
        rate = (sums[end] - sums[start]) / (end - start)
        prior = sums[start] / start if start else None
        out.append(
            dict(
                start=start,
                rate=rate,
                prior=prior,
                regime="single"
                if not start
                else "higher"
                if rate > prior
                else "lower"
                if rate < prior
                else "equal",
            )
        )
    return out


def change_points(symbols):
    """Run-length posterior for down/flat/up with a reset before the new observation."""
    states = []
    out = []
    for x in symbols:
        check(x in (-1, 0, 1), "SIGN")
        fresh = [1, 1, 1]
        updated = []
        reset = 0.0 if states else 1.0
        for length, (prob, counts) in enumerate(states, 1):
            hazard = 1 / (length + 2)
            reset += prob * hazard
            weights = counts.copy()
            weights[x + 1] += 1
            updated.append((prob * (1 - hazard) * counts[x + 1] / sum(counts), weights))
        fresh[x + 1] += 1
        updated.insert(0, (reset / 3, fresh))
        normal = fsum(w for w, _ in updated)
        states = [(w / normal, c) for w, c in updated]
        out.append(
            dict(
                reset=states[0][0],
                duration=fsum(k * p for k, (p, _) in enumerate(states, 1)),
                mode=1 + max(range(len(states)), key=lambda i: states[i][0]),
            )
        )
    return out


def indicators(bars, tick):
    closes = [float(v[3]) for v in bars]
    activity = [v[4] for v in bars]
    check(all(v == int(v) for v in activity), "COUNT_UNIT")
    levels = kalman(closes, float(tick))
    rates = blocks([int(v) for v in activity])
    runs = change_points([sign(b[3] - a[3]) for a, b in zip(bars, bars[1:])])
    return levels, rates, [None] + runs


def feature(bars, ind, i, n):
    check(n in LENGTHS and n - 1 <= i < len(bars), "WINDOW")
    seq = bars[i - n + 1 : i + 1]
    first, last = seq[0][0], seq[-1][3]
    side = sign(last - first)
    levels, rates, runs = ind
    values = [float(v) for bar in seq for v in bar[:4]]
    profile = z([float(v[3]) for v in seq])
    volume = z([float(v[4]) for v in seq])
    return dict(
        i=i,
        start=i - n + 1,
        side=side,
        shape=z(values),
        move=[abs(10000 * log(float(last / first)))],
        kalman=[levels[i]["innovation"]],
        blocks=[log(1 + rates[i]["rate"])],
        change=[runs[i]["duration"], runs[i]["reset"]],
        profile=profile,
        volume=volume,
        regime=rates[i]["regime"],
    )


def distances(query, history):
    """Exact left matrix profile, with the historical outcome also outside the query."""
    candidates = []
    for p in history:
        if p["i"] + 1 >= query["start"]:
            continue
        scores = {
            k: dist(p[k], query[k]) for k in ARMS if p[k] is not None and query[k] is not None
        }
        if "profile" in scores and p["volume"] is not None and query["volume"] is not None:
            scores["profile_volume"] = sqrt(
                scores["profile"] ** 2 + dist(p["volume"], query["volume"]) ** 2
            )
        candidates.append((p, scores))
    return candidates


def left_profile(features):
    """Complete one-sided profile. Reserve one extra bar for the neighbor outcome."""
    records = []
    previous = []
    for i, query in enumerate(features):
        scores = distances(query, features[:i])
        eligible = [(s["profile"], -p["i"]) for p, s in scores if "profile" in s]
        if not eligible:
            records.append(None)
            continue
        distance, parent = min(eligible)
        records.append(
            dict(
                distance=distance,
                index=-parent,
                record_high=distance > max(previous) if previous else None,
            )
        )
        previous.append(distance)
    return records


def target(side, delta):
    check(side in (-1, 1), "DIRECTION")
    return ("continue" if sign(delta) == side else "reverse") if delta else "flat"


def select(candidates, key, n):
    available = [(p, score.get(key)) for p, score in candidates if key is None or key in score]
    available.sort(key=lambda pair: (pair[1] or 0, -pair[0]["i"]))
    chosen = []
    for p, d in available:
        if all(abs(p["i"] - x["i"]) > n for x, _ in chosen):
            chosen.append((p, d))
    return chosen, len(available)


def estimate(chosen, bars):
    labels = [target(p["side"], bars[p["i"] + 1][3] - bars[p["i"]][3]) for p, _ in chosen]
    if not labels:
        return None
    counts = [labels.count(k) for k in CLASSES]
    return dict(
        parents=[p["i"] for p, _ in chosen],
        distances=[d for _, d in chosen],
        counts=counts,
        n=len(labels),
        prob=[(v + 1) / (len(labels) + 3) for v in counts],
        binary=beta(counts[0], len(labels)),
    )


def forecast(bars, features, n, weights, nearest, *, source):
    check(
        source
        and n in LENGTHS
        and len(features) == len(bars) - n + 1
        and all(v["i"] == i and v["start"] == i - n + 1 for i, v in enumerate(features, n - 1)),
        "SEQUENCE",
    )
    q = features[-1]
    check(q["i"] == len(bars) - 1 and q["start"] == len(bars) - n, "PREFIX")
    candidates = distances(q, features[:-1])
    best = min(((s["profile"], -p["i"]) for p, s in candidates if "profile" in s), default=None)
    check(best == ((nearest["distance"], -nearest["index"]) if nearest else None), "PROFILE")
    arms = {}
    matches = [(p, s) for p, s in candidates if p["side"] == q["side"] != 0]
    for key in ("frequency", *ARMS, "profile_volume"):
        sample, count = select(matches, None if key == "frequency" else key, n)
        disjoint = len(sample)
        if key != "frequency":
            sample = sample[: isqrt(len(sample))]
        arms[key] = dict(candidates=count, disjoint=disjoint, estimate=estimate(sample, bars))
    # Compare predictive likelihoods only on common, previously resolved cases.
    if all(v["estimate"] for v in arms.values()):
        total = fsum(exp(weights[k] - max(weights.values())) for k in arms)
        mix = {k: exp(weights[k] - max(weights.values())) / total for k in arms}
        pooled = [
            fsum(mix[k] * v["estimate"]["prob"][j] for k, v in arms.items()) for j in range(3)
        ]
    else:
        mix = pooled = None
    return sealed(
        dict(
            source=source,
            query=q,
            profile=nearest,
            arms=arms,
            weights=mix,
            pooled=pooled,
            status="NO_DIRECTION"
            if not q["side"]
            else "NO_NEIGHBOR"
            if not matches
            else "OBSERVED",
        )
    )


def score(packet, anchor, delta):
    body = read(packet, anchor)
    actual = target(body["query"]["side"], delta)
    index = CLASSES.index(actual)
    multiclass = {}
    errors = {}
    likelihood = {}
    for k, v in body["arms"].items():
        if v["estimate"] is None:
            continue
        est = v["estimate"]
        p = est["prob"]
        multiclass[k] = fsum((v - int(j == index)) ** 2 for j, v in enumerate(p))
        errors[k] = (p[0] - int(index == 0)) ** 2
        if body["pooled"]:
            likelihood[k] = log(p[index])
        if k == "frequency":
            errors["empirical"] = (est["counts"][0] / est["n"] - int(index == 0)) ** 2
            errors["beta"] = (est["binary"]["mean"] - int(index == 0)) ** 2
    if body["pooled"]:
        multiclass["pooled"] = fsum(
            (v - int(j == index)) ** 2 for j, v in enumerate(body["pooled"])
        )
        errors["pooled"] = (body["pooled"][0] - int(index == 0)) ** 2
    return dict(actual=actual, multiclass=multiclass, errors=errors, log_likelihood=likelihood)


def economics(current, history):
    """Only independent past intervals inside the same session, proposal side and regime."""
    eligible = []
    seen = set()
    for r in history:
        check(
            r["symbol"] == current["symbol"]
            and r["id"] not in seen
            and r["id"] != current["id"]
            and r["time"] < r["resolved"],
            "CASH_SOURCE",
        )
        seen.add(r["id"])
        if (
            r["resolved"] < current["time"]
            and r["end"] < current["start"]
            and r["side"] == current["side"]
        ):
            eligible.append(r)
    samples = {}
    for name in ("side", "regime", "pattern", "spread"):
        rows = [r for r in eligible if name == "side" or r["regime"] == current["regime"]]
        if name == "pattern":
            rows = [r for r in rows if current["shape"] and r["shape"]]
            rows.sort(key=lambda r: dist(current["shape"], r["shape"]))
        elif name == "spread":
            rows.sort(key=lambda r: abs(current["spread"] - r["spread"]))
        else:
            rows.sort(key=lambda r: -r["time"])
        subset = []
        for r in rows:
            if all(r["end"] < v["start"] or r["start"] > v["end"] for v in subset):
                subset.append(r)
        if name in ("pattern", "spread"):
            subset = subset[: isqrt(len(subset))]
        if not subset:
            samples[name] = None
            continue
        values = [r["net_bp"] for r in subset]
        gains = [v for v in values if v > 0]
        losses = [v for v in values if v < 0]
        samples[name] = dict(
            parents=[r["id"] for r in subset],
            candidate_count=len(rows),
            positive=beta(len(gains), len(values)),
            expected_bp=fmean(values),
            gain_bp=fmean(gains) if gains else None,
            loss_bp=fmean(losses) if losses else None,
            mean_cost_bp=fmean(r["cost_bp"] for r in subset),
            max_cost_bp=max(r["cost_bp"] for r in subset),
        )
    return sealed(dict(query=current, samples=samples))


def calibration(pairs):
    if not pairs:
        return None
    p, y = zip(*pairs)
    errors = [(x - v) ** 2 for x, v in pairs]
    half = len(p) // 2
    return dict(
        n=len(p),
        forecast=fmean(p),
        observed=fmean(y),
        brier=fmean(errors),
        later_minus_earlier_brier=fmean(errors[-half:]) - fmean(errors[:half]) if half else None,
    )


def summarize(rows):
    reports = {}
    for regime in ["all"] + sorted({r["regime"] for r in rows}):
        section = [r for r in rows if regime == "all" or r["regime"] == regime]
        resolved = [r for r in section if r["outcome"]]
        common = [r for r in resolved if "pooled" in r["outcome"]["errors"]]
        directional = {}
        for name in ("empirical", "beta", "frequency", *ARMS, "profile_volume", "pooled"):
            pairs = []
            for row in common:
                f = row["forecast"]["body"]
                base = f["arms"]["frequency"]["estimate"]
                if name == "empirical":
                    prob = base["counts"][0] / base["n"]
                elif name == "beta":
                    prob = base["binary"]["mean"]
                elif name == "pooled":
                    prob = f["pooled"][0]
                else:
                    prob = f["arms"][name]["estimate"]["prob"][0]
                pairs.append((prob, int(row["outcome"]["actual"] == "continue")))
            directional[name] = calibration(pairs)
        money = {}
        for name in ("side", "regime", "pattern", "spread"):
            pairs = []
            for row in section:
                sample = row["economic"]["body"]["samples"][name]
                if sample and row["cash"]:
                    pairs.append((sample["positive"]["mean"], int(row["cash"]["net_bp"] > 0)))
            money[name] = calibration(pairs)
        cash_common = [
            r for r in section if r["cash"] and all(r["economic"]["body"]["samples"].values())
        ]
        paired_profit = {}
        for name in ("frequency", "side", "regime", "pattern", "spread"):
            pairs = []
            for row in cash_common:
                est = row["economic"]["body"]["samples"]["side" if name == "frequency" else name][
                    "positive"
                ]
                pairs.append(
                    (
                        est["wins"] / est["n"] if name == "frequency" else est["mean"],
                        int(row["cash"]["net_bp"] > 0),
                    )
                )
            paired_profit[name] = calibration(pairs)
        counts = {}
        nonoverlap = []
        for r in common:
            forecast = r["forecast"]["body"]
            if not nonoverlap or forecast["query"]["start"] > nonoverlap[-1]["index"] + 1:
                nonoverlap.append(r)
            for parent in forecast["arms"]["shape"]["estimate"]["parents"]:
                counts[parent] = counts.get(parent, 0) + 1
        reports[regime] = dict(
            multiclass_brier={
                key: fmean(r["outcome"]["multiclass"][key] for r in common)
                for key in common[0]["outcome"]["multiclass"]
            }
            if common
            else {},
            paired_profit=paired_profit,
            reused_shape_parents=sum(v > 1 for v in counts.values()),
            disjoint_queries=len(nonoverlap),
            bookings=len(section),
            resolved=len(resolved),
            paired=len(common),
            direction=directional,
            profit=money,
        )
    return reports
