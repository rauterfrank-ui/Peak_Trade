"""Small causal sequence learners. One last-token query, no future tokens or live actions."""

from math import log
import numpy as np

from src.experiments import double_play_market_memory_v1 as memory
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, stamp, pin

# Every head reads the same input sequence. Only the query of the final token
# is needed. Earlier outputs would require their own, shorter prefix.
METHODS = ("context_ff", "attention", "multi_head", "multi_scale", "pretrained")
WIDTH = len(memory.FEATURES)
DIM = 4
HIDDEN = 8
SPEC = dict(
    schema="context.v1",
    features=list(memory.FEATURES),
    limit=memory.LIMIT,
    spans={k: list(v) for k, v in memory.SPANS.items()},
    methods=list(METHODS),
    width=DIM,
    hidden=HIDDEN,
    seed=1729,
    rate=0.025,
    clip=1.0,
    target_scale=0.01,
)
check = memory.check


def _initial(name):
    rng = np.random.Generator(np.random.PCG64(SPEC["seed"]))

    def weights(*shape):
        return rng.uniform(-0.25, 0.25, shape)

    heads = 1 if name == "attention" else 2
    bands = 3 if name in ("multi_scale", "pretrained") else 1
    net = {}
    if name == "context_ff":
        # Explicit ordered history with a zero padding mask (last column).
        width = WIDTH * memory.LIMIT
    else:
        for param in ("query", "key", "value"):
            net[param] = weights(heads, WIDTH, DIM)
        width = WIDTH + bands * heads * DIM
    net.update(
        hidden=weights(width, HIDDEN),
        bias=np.zeros(HIDDEN),
        out=weights(2, HIDDEN),
        intercept=np.zeros(2),
    )
    return net


def _export(net):
    return {k: v.tolist() for k, v in net.items()}


def _arrays(net):
    return {k: np.asarray(v, dtype=np.float64) for k, v in net.items()}


def _hidden(net, x, counts):
    saved = []
    if "query" not in net:
        data = np.zeros((memory.LIMIT, WIDTH))
        data[-len(x) :] = x
        return data.ravel(), saved
    q = x[-1] @ net["query"]
    parts = [x[-1]]
    for count in counts:
        seq = x[-count:]
        k = seq @ net["key"]
        v = seq @ net["value"]
        logits = np.sum(q[:, None, :] * k, axis=-1) / np.sqrt(DIM)
        a = np.exp(logits - logits.max(axis=1, keepdims=True))
        a /= a.sum(axis=1, keepdims=True)
        parts.append(np.sum(a[:, :, None] * v, axis=1).ravel())
        saved.append((seq, q, k, v, a))
    return np.concatenate(parts), saved


def _forward(net, name, window):
    x = np.asarray(window["vectors"], dtype=np.float64)
    counts = window["counts"] if name in ("multi_scale", "pretrained") else [len(x)]
    z, cache = _hidden(net, x, counts)
    h = np.tanh(z @ net["hidden"] + net["bias"])
    y = net["out"] @ h + net["intercept"]
    check(np.isfinite(y).all(), "OUTPUT")
    return y, (z, h, cache)


def _gradient(net, cache, error, index):
    """Exact reverse pass through the output, MLP and all scaled softmax heads."""
    z, h, items = cache
    g = {k: np.zeros_like(v) for k, v in net.items()}
    g["out"][index] = error * h
    g["intercept"][index] = error
    dh = error * net["out"][index] * (1 - h * h)
    g["hidden"] = np.outer(z, dh)
    g["bias"] = dh
    dz = net["hidden"] @ dh
    offset = WIDTH
    for seq, q, k, v, a in items:
        d = dz[offset : offset + q.size].reshape(q.shape)
        offset += q.size
        da = np.sum(v * d[:, None, :], axis=2)
        ds = a * (da - np.sum(a * da, axis=1, keepdims=True)) / np.sqrt(DIM)
        dq = np.sum(ds[:, :, None] * k, axis=1)
        g["query"] += seq[-1][None, :, None] * dq[:, None, :]
        g["key"] += seq.T @ (ds[:, :, None] * q[:, None, :])
        g["value"] += seq.T @ (a[:, :, None] * d[:, None, :])
    return g


def _fit(net, name, window, target, index):
    y, cache = _forward(net, name, window)
    g = _gradient(net, cache, y[index] - target / SPEC["target_scale"], index)
    norm = np.sqrt(sum(np.sum(v * v) for v in g.values()))
    check(np.isfinite(norm), "GRADIENT")
    rate = SPEC["rate"] / max(1.0, norm / SPEC["clip"])
    for k in net:
        net[k] -= rate * g[k]


def initial(kind, scope):
    check(kind in memory.SPANS and pin(scope), "IDENTITY")
    return sealed(
        dict(
            spec=digest(SPEC),
            kind=kind,
            scope=scope,
            known_ns=0,
            count=0,
            parent=None,
            receipt=None,
            auxiliary=0,
            weights={name: _export(_initial(name)) for name in METHODS},
        )
    )


def _version(version):
    s = read(version, version["sha256"])
    check(s["spec"] == digest(SPEC) and set(s["weights"]) == set(METHODS), "VERSION")
    return s


def predict(version, rows, at):
    s = _version(version)
    check(stamp(at) and s["known_ns"] < at, "LOOKAHEAD")
    window = memory.features(s["kind"], rows, at)
    if len(window["vectors"]) < 2 or not s["count"] or not s["auxiliary"]:
        return dict(status="INSUFFICIENT_HISTORY", input=window["input"], version=version["sha256"])
    predictions = {}
    for name in METHODS:
        y, _ = _forward(_arrays(s["weights"][name]), name, window)
        predictions[name] = float(y[0]) * SPEC["target_scale"]
    return dict(
        status="FROZEN",
        version=version["sha256"],
        input=window["input"],
        spec=s["spec"],
        counts=window["counts"],
        predictions=predictions,
    )


def advance(version, *, paths, labels, at, receipt):
    """Train only after development admission. Pretrain the shared layers on
    next-quote log changes. The auxiliary and economic output rows are distinct.
    The matched multi_scale model has identical initialization but no auxiliary task.
    """
    s = _version(version)
    check(stamp(at) and at > s["known_ns"] and pin(receipt) and receipt != s["receipt"], "ORDER")
    kind = s["kind"]
    models = {k: _arrays(v) for k, v in s["weights"].items()}
    aux = s["auxiliary"]
    n = s["count"]
    for path in paths:
        memory.validate(kind, path, at)
        for i in range(1, len(path)):
            before = path[max(0, i - memory.LIMIT) : i]
            window = memory.features(kind, before, at)
            if path[i]["time"] - before[-1]["time"] > memory.SPANS[kind][-1] * memory.NS:
                continue
            change = log(float(path[i]["mark"]) / float(before[-1]["mark"]))
            _fit(models["pretrained"], "pretrained", window, change, 1)
            aux += 1
    for rows, target in labels:
        check(rows[-1]["known"] < at and np.isfinite(target), "TARGET")
        window = memory.features(kind, rows, rows[-1]["known"] if kind == "PAPER" else at)
        if len(window["vectors"]) < 2:
            continue
        for name, net in models.items():
            _fit(net, name, window, target, 0)
        n += 1
    return sealed(
        dict(
            s,
            weights={k: _export(v) for k, v in models.items()},
            known_ns=at,
            count=n,
            auxiliary=aux,
            parent=version["sha256"],
            receipt=receipt,
        )
    )
