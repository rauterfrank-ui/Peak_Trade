"""31b. Chronological Beta-Bernoulli forecasts for first Paper protection signals."""

from decimal import Decimal as D
from src.experiments import double_play_profit_guard_v1 as guard
from src.experiments import slot_signal_horizon_v1 as groups
from src.experiments.double_play_comparison_lock_v1 import read, sealed

ARMS = {
    "side": (),
    "counter": ("counter_d",),
    "profit": ("net_d",),
    "joint": ("counter_d", "net_d"),
}


def check(condition, reason):
    if not condition:
        raise ValueError("PROFIT_PATTERN_" + reason)


def features(p):
    return dict(counter_d=str(p.counter_d), net_d=str(p.net / p.cash_d))


def fit(samples, current, keys):
    """Use only the existing expanding mean partition, never the entry choice."""
    values = features(current)
    group = groups._fit(samples, values, keys, current.cash_d)
    cuts = group.get("boundaries", {})
    parents = group.get("parents", [])
    matches = [s for s in samples if s["decision"] in parents]
    check(len(matches) == len(parents), "PARENTS")
    gains = [x["net_fraction"] for x in matches if x["net_fraction"] > 0]
    losses = [-x["net_fraction"] for x in matches if x["net_fraction"] < 0]
    n = len(matches)
    # Strict improvement is a success. Ties are failures with zero cost.
    a = 1 + len(gains)
    b = 1 + n - len(gains)
    p = D(a) / (a + b)
    out = dict(
        status=group["status"],
        cuts=cuts,
        above={k: D(values[k]) > D(v) for k, v in cuts.items()},
        parents=parents,
        n=n,
        wins=len(gains),
        losses=len(losses),
        ties=n - len(gains) - len(losses),
        alpha=a,
        beta=b,
        probability=str(p) if n else None,
        posterior_variance=str(D(a * b) / ((a + b) ** 2 * (a + b + 1))) if n else None,
        expected_advantage=None,
        veto=False,
    )
    if n:
        out["empirical_advantage"] = group["expected_quote"]
        if not gains or not losses:
            out["status"] = "MISSING_MAGNITUDE"
        else:
            win = sum(gains) * current.cash_d / len(gains)
            cost = sum(losses) * current.cash_d / (n - len(gains))
            expected = (a * win - b * cost) / (a + b)
            out.update(
                status="ESTIMATE",
                mean_win=str(win),
                mean_nonwin_cost=str(cost),
                expected_advantage=str(expected),
                veto=expected < 0,
            )
    return out


def freeze(current, history):
    samples = []
    seen = {current.episode}
    decisions = {current.decision}
    receipts = set()
    for old, label in history:
        check(
            old.episode not in seen
            and old.decision not in decisions
            and old.binding == current.binding
            and old.side == current.side
            and type(label["known_ns"]) is int
            and old.known_ns < label["known_ns"] < current.known_ns
            and label["confirmation"]
            and label["confirmation"] not in receipts,
            "PREFIX",
        )
        seen.add(old.episode)
        decisions.add(old.decision)
        receipts.add(label["confirmation"])
        delta = D(label["close_advantage"])
        check(delta.is_finite() and delta == -D(label["hold_extra"]), "DELTA")
        samples.append(
            dict(
                decision=old.decision,
                episode=old.episode,
                features=features(old),
                confirmation=label["confirmation"],
                known_ns=label["known_ns"],
                net_fraction=delta / old.cash_d,
            )
        )
    samples.sort(key=lambda s: s["known_ns"])
    models = {name: fit(samples, current, keys) for name, keys in ARMS.items()}
    return sealed(
        dict(
            source=current.record(),
            features=features(current),
            training=[dict(x, net_fraction=str(x["net_fraction"])) for x in samples],
            models=models,
        )
    )


def consume(frozen, anchor, obs, data, policy, baseline):
    model = read(frozen, anchor)
    check(
        model["source"] == obs.record()
        and baseline["first"] is True
        and baseline["decision"] == obs.decision
        and baseline["status"] == "PROTECT"
        and baseline["simulation"]["kind"] == "SIMULATED_REDUCE_CONFIRMED",
        "SOURCE",
    )
    original = guard.decide(
        data, policy, baseline["forecast"], anchor=baseline["forecast"]["sha256"], observation=obs
    )
    check(
        original.input_digest == baseline["consumer"]
        and original.reduce_only
        and original.decision_outcome.value == "exit",
        "ORIGINAL",
    )
    actions = {}
    for name, m in model["models"].items():
        proposal = sealed(dict(source=obs.record(), protect=not m["veto"], arm=name, model=anchor))
        result = guard.decide(data, policy, proposal, anchor=proposal["sha256"], observation=obs)
        check(
            result.input_digest == (obs.consumer if m["veto"] else original.input_digest)
            and result.decision_outcome.value == ("hold" if m["veto"] else "exit"),
            "ACTION",
        )
        actions[name] = dict(
            outcome=result.decision_outcome.value,
            consumer=result.input_digest,
            accounting=None if m["veto"] else baseline["simulation"]["accounting"],
        )
    return sealed(dict(forecast=anchor, actions=actions))


def evaluate(frozen, actions, label):
    forecast = read(frozen, actions["body"]["forecast"])
    chosen = read(actions, actions["sha256"])["actions"]
    check(label["known_ns"] > forecast["source"]["known_ns"] and label["confirmation"], "CLOCK")
    delta = D(label["close_advantage"])
    check(delta.is_finite() and delta == -D(label["hold_extra"]), "LABEL")
    scores = {}
    for name, m in forecast["models"].items():
        close = chosen[name]["outcome"] == "exit"
        check(close is (not m["veto"]), "DECISION")
        p = m["probability"]
        expected = m["expected_advantage"]
        scores[name] = dict(
            brier=str((D(p) - int(delta > 0)) ** 2) if p else None,
            error=str(D(expected) - delta) if expected is not None else None,
            versus_hold=str(delta if close else D(0)),
            versus_guard=str(D(0) if close else -delta),
        )
    return scores
