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


def _step(values, gradient):
    scale = SPEC["rate"] / max(1.0, scalar(hypot(*gradient)) / SPEC["gradient_limit"])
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


def _network(net, x, y):
    n = SPEC["hidden"]
    a = _step(net["w"] + net["b"] + net["v"] + [net["c"]], gradient(net, x, y))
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
            network=_network(s["network"], x, y),
        )
    )
