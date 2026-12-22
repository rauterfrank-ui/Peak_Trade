"""One causal scalar feature and target per stream. Pure, deterministic research models."""

from math import hypot, isfinite, tanh

from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp

METHODS = ("zero", "persistence", "ols", "sgd", "adaptive", "network")
# Fixed research specification. No random generator or mutable optimizer outside the packet.
SPEC = dict(
    version="online.v1",
    rate=0.05,
    forget=0.98,
    ridge=0.01,
    gradient_limit=1.0,
    feature_scale={"MARK_LOG_RETURN": 0.01, "TURN_MINUS_CLOSE": 10.0},
    target_scale=0.01,
    hidden=8,
)


def check(ok, reason):
    if not ok:
        raise ValueError("ONLINE_" + reason)


def scalar(x):
    check(type(x) in (float, int) and isfinite(x), "NUMBER")
    return float(x)


def initial(kind, scope):
    check(kind in SPEC["feature_scale"] and pin(scope), "SCOPE")
    return sealed(
        dict(
            spec=digest(SPEC),
            kind=kind,
            scope=scope,
            count=0,
            known_ns=0,
            last=None,
            parent=None,
            receipt=None,
            linear=[0.0, 0.0],
            ols=[0.0] * 5,
            adaptive=[0.0] * 5,
            network=dict(
                w=[(i - 3.5) / 4 for i in range(8)],
                b=[(i % 3 - 1) / 5 for i in range(8)],
                v=[0.0] * 8,
                c=0.0,
            ),
        )
    )


def _step(values, gradient, rate=None):
    scale = (SPEC["rate"] if rate is None else rate) / max(
        1.0, scalar(hypot(*gradient)) / SPEC["gradient_limit"]
    )
    return [scalar(a - scale * g) for a, g in zip(values, gradient, strict=True)]


def _linear(weights, x):
    return weights[0] + weights[1] * x


def _moments(values, x, y, forget):
    # Weighted, centered sums. With forgetting this solves a discounted
    # least-squares problem independently of the gradient learners.
    n, mx, my, xx, xy = values
    mass = n * forget + 1
    dx = x - mx
    mx += dx / mass
    my += (y - my) / mass
    return list(
        map(scalar, [mass, mx, my, forget * xx + dx * (x - mx), forget * xy + dx * (y - my)])
    )


def _regress(values, x, ridge):
    n, mx, my, xx, xy = values
    return my + (x - mx) * xy / (xx + ridge) if n and xx + ridge > 0 else my


def _forward(net, x):
    h = [tanh(w * x + b) for w, b in zip(net["w"], net["b"], strict=True)]
    return net["c"] + sum(v * a for v, a in zip(net["v"], h, strict=True)), h


def gradient(net, x, y):
    """Derivative of half squared error. All layers see pre-update weights."""
    prediction, h = _forward(net, x)
    error = prediction - y
    local = [error * v * (1 - a * a) for v, a in zip(net["v"], h, strict=True)]
    return [x * d for d in local] + local + [error * a for a in h] + [error]


def _network(net, x, y, rate=None):
    n = len(net["w"])
    a = _step(net["w"] + net["b"] + net["v"] + [net["c"]], gradient(net, x, y), rate)
    return dict(w=a[:n], b=a[n : 2 * n], v=a[2 * n : 3 * n], c=a[-1])


def predict(version, feature, at_ns):
    s = read(version, version["sha256"])
    check(s["spec"] == digest(SPEC) and stamp(at_ns) and s["known_ns"] < at_ns, "CUTOFF")
    x = tanh(scalar(feature) / SPEC["feature_scale"][s["kind"]])
    scale = SPEC["target_scale"]
    previous = feature if s["kind"] == "MARK_LOG_RETURN" else s["last"]
    values = dict(
        zero=0.0,
        persistence=previous if previous is not None else 0.0,
        ols=scale * _regress(s["ols"], x, 0.0),
        sgd=scale * _linear(s["linear"], x),
        adaptive=scale * _regress(s["adaptive"], x, SPEC["ridge"]),
        network=scale * _forward(s["network"], x)[0],
    )
    return dict(
        version=version["sha256"],
        feature=feature,
        x=x,
        at_ns=at_ns,
        predictions={k: scalar(v) for k, v in values.items()},
    )


def learn(version, feature, target, known_ns, receipt):
    """Only call with eligible development receipts in strict knowledge order."""
    s = read(version, version["sha256"])
    check(pin(receipt) and receipt != s["receipt"], "REPLAY")
    x = predict(version, feature, known_ns)["x"]
    y = scalar(target) / SPEC["target_scale"]
    error = _linear(s["linear"], x) - y
    return sealed(
        dict(
            s,
            count=s["count"] + 1,
            known_ns=known_ns,
            last=target,
            parent=version["sha256"],
            receipt=receipt,
            linear=_step(s["linear"], [error, error * x]),
            ols=_moments(s["ols"], x, y, 1.0),
            adaptive=_moments(s["adaptive"], x, y, SPEC["forget"]),
            network=_network(s["network"], x, y, s.get("tuning", {}).get("rate")),
        )
    )


def tune_development(version, rows):
    """Select only the feed-forward component. One row per admitted Slot 2 label.

    Separate whole sessions for fitting, search and confirmation. No study
    outcome can reach this function from either cohort builder. Pooling
    across directions, online retuning of a witnessed model and partial
    episode splits are excluded.
    """
    s = read(version, version["sha256"])
    check(s["kind"] == "TURN_MINUS_CLOSE" and len(rows) == s["count"] and rows, "TUNING")
    groups = []
    last = 0
    boundary = 0
    replay = initial(s["kind"], s["scope"])
    sources = set()
    for run, observed, known, feature, target, receipt in rows:
        check(
            stamp(observed)
            and observed < known
            and known > last
            and pin(receipt)
            and receipt not in sources,
            "TUNING_ORDER",
        )
        if not groups or groups[-1] != run:
            check(run not in groups and observed > last, "TUNING_SPLIT")
            boundary = last
            groups.append(run)
        check(observed > boundary, "TUNING_SPLIT")
        sources.add(receipt)
        replay = learn(replay, feature, target, known, receipt)
        last = known
    check(replay == version, "TUNING_HEAD")
    if len(groups) < 3:
        return version
    # Fixed grid. Score realized, normalized TURN vs CLOSE, then absolute
    # forecasting error. Exact ties retain the unmodified incumbent.
    default = (SPEC["rate"], SPEC["hidden"], 0)
    grid = [
        (rate, width, window)
        for rate in (default[0], default[0] / 2)
        for width in (default[1], 4)
        for window in (0, 1)
    ]

    def fit(config, sessions):
        rate, width, window = config
        use = set(sessions[-window:] if window else sessions)
        net = initial(s["kind"], s["scope"])["body"]["network"]
        for field in ("w", "b", "v"):
            first = (len(net[field]) - width) // 2
            net[field] = net[field][first : first + width]
        for run, _, _, feature, target, _ in rows:
            if run in use:
                x = tanh(scalar(feature) / SPEC["feature_scale"][s["kind"]])
                net = _network(net, x, scalar(target) / SPEC["target_scale"], rate)
        return net

    def score(config, split):
        net = fit(config, groups[:split])
        gain = error = 0.0
        count = 0
        for run, _, _, feature, target, _ in rows:
            if run == groups[split]:
                x = tanh(scalar(feature) / SPEC["feature_scale"][s["kind"]])
                prediction = scalar(_forward(net, x)[0] * SPEC["target_scale"])
                gain += target if prediction > 0 else 0
                error += abs(target - prediction)
                count += 1
        return (scalar(gain / count), -scalar(error / count))

    scores = [score(c, -2) for c in grid]
    best = max(range(len(grid)), key=scores.__getitem__)
    confirm, control = score(grid[best], -1), score(default, -1)
    accept = best != 0 and confirm > control and confirm[0] >= control[0]
    chosen = grid[best] if accept else default
    net = fit(chosen, groups) if accept else s["network"]
    tuning = dict(
        rate=chosen[0],
        hidden=chosen[1],
        sessions=chosen[2] or len(groups),
        source=digest(rows),
        parent=version["sha256"],
        selection=groups[-2],
        confirmation=groups[-1],
        search=[
            dict(config=list(c), gain=g, mae=-e) for c, (g, e) in zip(grid, scores, strict=True)
        ],
        candidate=best,
        confirmed_gain=confirm[0],
        control_gain=control[0],
        confirmed_mae=-confirm[1],
        control_mae=-control[1],
        status="REFIT" if accept else "RETAIN",
        authority="NONE",
    )
    return sealed(dict(s, network=net, tuning=tuning))
