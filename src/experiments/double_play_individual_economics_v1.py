"""Individual Paper/Shadow comparisons. No host adapter, order, model update or permit."""

from dataclasses import replace
from decimal import Decimal as D
from statistics import median
from math import isfinite

from src.experiments import double_play_profit_guard_v1 as guard
from src.experiments import slot_entry_economics_v1 as entry
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, stamp


def require(ok, reason):
    if not ok:
        raise ValueError("INDIVIDUAL_" + reason)


def result(status, **values):
    return sealed(
        dict(
            status=status,
            authority="NONE",
            productive_entry_admitted=False,
            training_allowed=False,
            productive_apply_authorized=False,
            **values,
        )
    )


def entry_trial(card, *, now, side, quantity, evidence, trusted):
    """Prior confirmed flat-to-close durations, same identity. Never optimize over time grids."""
    require(
        type(now) in (float, int)
        and isfinite(now)
        and now > 0
        and side in ("BUY", "SELL")
        and type(quantity) is D
        and quantity.is_finite()
        and quantity > 0,
        "REQUEST",
    )
    packet = read(evidence, trusted)
    require(
        packet["role"] == "DEVELOPMENT"
        and packet["kind"] == "FLAT_ENTRY"
        and packet["decision"]
        and packet["decision_unix"] == now,
        "ROLE",
    )
    review, terms = entry._entry_terms(card, now, side, quantity)
    identity = dict(
        mode=terms["mode"],
        lane=review["lane_id"],
        instrument=review["instrument_id"],
        native=review["venue_native_id"],
        currency=terms["quote"],
        unit=str(terms["unit"]),
        side=side,
    )
    require(
        type(packet["slot"]) is int
        and (packet["slot"], terms["mode"]) in ((1, "SHADOW"), (1, "RANKED_SHADOW"), (2, "PAPER")),
        "DEVELOPMENT_ONLY",
    )
    require(
        packet["identity"] == identity
        and packet["book"] == review["book_digest"]
        and packet["mark"] == review["mark_digest"]
        and packet["budget"] == review["budget_digest"]
        and packet["quantity"] == str(quantity)
        and packet["selection"] == digest(review["binding"]),
        "BINDING",
    )
    at = D(str(now)) * 10**9
    previous = 0
    seen = {packet["decision"]}
    durations = []
    for row in packet["episodes"]:
        start, end, known = (row[k] for k in ("open_ns", "closed_ns", "confirmed_ns"))
        require(
            all(stamp(t) for t in (start, end, known))
            and previous < start < end <= known < at
            and type(row["slot"]) is int
            and row["slot"] == packet["slot"]
            and row["identity"] == identity
            and row["role"] == "DEVELOPMENT"
            and row["kind"] == "FLAT_ENTRY",
            "HISTORY",
        )
        for key in ("episode", "decision", "confirmation"):
            ref = row[key]
            require(isinstance(ref, str) and ref.strip() and ref not in seen, "REUSE")
            seen.add(ref)
        previous = end
        durations.append(D(end - start) / 10**9)
    base = dict(
        source=trusted, identity=identity, decision=packet["decision"], count=len(durations)
    )
    if not durations:
        return result("NO_CONFIRMED_DURATION", **base)
    seconds = median(durations)
    base["median_seconds"] = str(seconds)
    # Both neighbouring minute grids must be observable. No extrapolation or best grid choice.
    lo = int(seconds // 60)
    if len(durations) == 1:
        return result("ONE_DURATION_ONLY", **base)
    if lo == 0:
        return result("BELOW_BAR_RESOLUTION", **base)
    grids = [lo] if seconds == lo * 60 else [lo, lo + 1]
    if grids[-1] >= len(terms["samples"]) or now + 60 * grids[-1] >= terms["deadline"]:
        return result("NO_COMPLETE_HORIZON", **base)
    measurements = []
    for minutes in grids:
        report = entry._measure_entry(card, now, side, quantity, minutes, review, terms)
        b = report["body"]
        require(not b["productive_entry_admitted"] and b["authority"] == "NONE", "AUTHORITY")
        n = b["window_count"]
        values = [
            D(w["gross"]) * D(b["notional_quote"]) - D(b["total_cost_quote"]) for w in b["windows"]
        ]
        require(n == len(values) > 0, "WINDOWS")
        # Worst mean after leaving any one complete window out.
        lower = (sum(values) - max(values)) / (n - 1) if n > 1 else None
        reasons = [r for r in b["reasons"] if r != "UNVALIDATED_HISTORICAL_ESTIMATE"]
        if lower is None or lower <= 0:
            reasons.append("NO_STABLE_NET_ADVANTAGE")
        observations = dict(
            report=report,
            lowest_leave_one_out_net=None if lower is None else str(lower),
            blockers=reasons,
        )
        measurements.append(observations)
    return result(
        "INCONCLUSIVE" if any(m["blockers"] for m in measurements) else "AWAIT_INDEPENDENT_TEST",
        measurements=measurements,
        **base,
    )


def protection_signal(current, history):
    """Use only temporally disjoint completed episodes of this instrument and side."""
    # The confirmation binding is session-wide. Enforce episode, point and time uniqueness.
    prior = []
    seen = {current.episode, current.decision}
    for episode in history:
        first = episode.points[0]
        if episode.confirmed_ns >= current.known_ns or (first.binding, first.side) != (
            current.binding,
            current.side,
        ):
            continue
        for ref in (first.episode, *(p.decision for p in episode.points)):
            require(ref not in seen, "REUSE")
            seen.add(ref)
        prior.append(episode)
    prior.sort(key=lambda e: e.confirmed_ns)
    require(all(a.confirmed_ns < b.points[0].known_ns for a, b in zip(prior, prior[1:])), "OVERLAP")
    return guard.forecast(current, prior)


def confirmed_digest(history, at):
    return digest(
        [
            dict(
                points=[p.record() for p in e.points],
                confirmed_ns=e.confirmed_ns,
                final_cash=str(e.final_cash),
                confirmation=e.confirmation,
            )
            for e in history
            if e.confirmed_ns < at
        ]
    )


def protection_trial(
    data, policy, current, history, *, trusted_input, trusted_observation, trusted_history
):
    """Re-evaluate only protection in an isolated copy. No new side from a close."""
    scope = guard.scope
    original = scope.decide(data, policy)
    require(digest(current.record()) == trusted_observation, "OBSERVATION")
    require(
        original.input_digest == trusted_input
        and not data.venue_flat
        and data.existing_position_side.value == current.side
        and current.consumer == trusted_input,
        "CONSUMER",
    )
    # Keep all independent risk, exit and reduction signals and their priority.
    neutral = replace(
        data, profit_protection_signal=scope.ee.PolicySignalV0(False, "individual_trial")
    )
    before = scope.decide(neutral, policy)
    base = dict(
        source=trusted_input,
        observation=trusted_observation,
        original=original.decision_outcome.value,
        decision=current.decision,
        episode=current.episode,
        baseline=before.input_digest,
    )
    if before.decision_outcome.value != "hold":
        return result("PRESERVE_OTHER_DECISION", outcome=before.decision_outcome.value, **base)
    history = tuple(history)
    require(confirmed_digest(history, current.known_ns) == trusted_history, "HISTORY")
    base["history"] = trusted_history
    obs = replace(current, consumer=before.input_digest)
    forecast = protection_signal(obs, history)
    after = guard.decide(neutral, policy, forecast, anchor=forecast["sha256"], observation=obs)
    require(
        after.decision_outcome.value == "hold"
        or (after.decision_outcome.value == "exit" and after.reduce_only),
        "REDUCE_ONLY",
    )
    return result(
        forecast["body"]["status"], forecast=forecast, outcome=after.decision_outcome.value, **base
    )
