"""Slot 3 observation only. No trading decisions, latency limits or synthetic times."""

from collections import defaultdict

from .sources import digest, one, require, token


def point(clock, ns):
    require(type(ns) is int and ns >= 0, "INVALID_MONOTONIC_TIME")
    return dict(process_clock=token(clock, 32), monotonic_ns=ns)


def elapsed_ms(start, end):
    if start is None or end is None or start["process_clock"] != end["process_clock"]:
        return None
    ns = end["monotonic_ns"] - start["monotonic_ns"]
    require(ns >= 0, "REACTION_TIME_ORDER")
    return ns / 1_000_000


def decision_measurements(s, mark, core, row, seals):
    """Match the two in-memory samples to the exact reviewed FIFO mark."""
    if "timing_version" not in core:
        require("timing" not in row and mark.process_clock is None, "TIMING_PARENT_MISSING")
        return dict(decision_time=None)  # No backfilling from seal or plan readbacks.
    require(type(core["timing_version"]) is int and core["timing_version"] == 1, "TIMING_VERSION")
    clock = core["process_clock"]
    require(
        row["process_clock"] == clock and all(e["process_clock"] == clock for e in seals),
        "DECISION_PROCESS_MISMATCH",
    )
    received = (
        point(mark.process_clock, mark.monotonic_ns) if mark.process_clock is not None else None
    )
    start = point(clock, core["monotonic_ns"])
    review = point(clock, row["monotonic_ns"])
    upper = point(clock, seals[0]["monotonic_ns"]) if seals else review
    elapsed_ms(upper, review)
    samples = row.get("timing", {"l10": [], "net_order": []})
    require(
        isinstance(samples, dict)
        and set(samples) == {"l10", "net_order"}
        and all(type(v) is list and len(v) <= 1 for v in samples.values()),
        "AMBIGUOUS_TIMING",
    )
    decision = ready = envelope = None
    if samples["l10"]:
        sample = samples["l10"][0]
        require(
            type(sample) is list
            and len(sample) == 3
            and type(sample[1]) in (int, float)
            and sample[1] == row["mark"]
            and sample[2] is row["scope"]["switched"],
            "L10_SAMPLE_PARENT",
        )
        decision = point(clock, sample[0])
        elapsed_ms(decision, upper)
    else:
        s.gaps.add("MISSING_L10_TIME")
    if samples["net_order"]:
        sample = samples["net_order"][0]
        require(
            row["scope"]["switched"] and type(sample) is list and len(sample) == 2,
            "UNEXPECTED_NET_ORDER_TIME",
        )
        ready = point(clock, sample[0])
        envelope = token(sample[1])
        elapsed_ms(start, ready)
        elapsed_ms(ready, upper)
    return dict(
        decision_time=decision,
        timing=dict(
            received=received,
            core_input=start,
            review=review,
            n1_ready=ready,
            envelope=envelope,
            receipt_to_core_ms=elapsed_ms(received, start),
            core_to_l10_ms=elapsed_ms(start, decision),
            receipt_to_l10_ms=elapsed_ms(received, decision),
            l10_to_n1_ms=elapsed_ms(decision, ready),
        ),
    )


def bind_order_time(s, mark):
    timing = mark.get("timing")
    if timing is None:
        return
    if timing["n1_ready"] is None:
        if "assessed" in mark:
            s.gaps.add("MISSING_NET_ORDER_TIME")
    elif "assessed" in mark:
        require(mark["assessed"]["envelope"] == timing["envelope"], "NET_ORDER_TIME_PARENT")
    else:
        s.gaps.add("NET_ORDER_TIME_UNBOUND")


def http_call(s, mark, attempts, plans, *, position_confirmed):
    """A local HTTP call may be observable even when execution is still unresolved."""
    if not attempts or not plans:
        return None
    attempt = one(attempts, "AMBIGUOUS_HTTP_CALL")
    if attempt["stage"] == "transport_readback":
        require(
            digest(attempt["client_order_id"]) == mark["assessed"]["client_digest"],
            "HTTP_CLIENT_PARENT",
        )
    clock = attempt["process_clock"]
    sent = None
    if "socket_call_monotonic_ns" in attempt:
        sent = point(clock, attempt["socket_call_monotonic_ns"])
        end = point(clock, attempt["transport_end_monotonic_ns"])
        elapsed_ms(sent, end)
        elapsed_ms(end, point(clock, attempt["monotonic_ns"]))
    else:
        s.gaps.add("MISSING_SOCKET_TIME")
    observed_clocks = {token(p["process_clock"], 32) for p in plans}
    # A retained plan cannot also be the reported loss on that same clock.
    if s.lost_plan_observations:
        require(
            not any(s.lost_plan_in_process(mark, c) for c in observed_clocks),
            "HTTP_PROCESS_MISMATCH",
        )
    if clock not in observed_clocks:
        # A plan retained before restart cannot time the recovered POST.
        # Only the sending process's exact loss and an independently verified
        # booking allow an incomplete reaction. Never join separate clocks.
        original = mark["timing"]["core_input"]["process_clock"]
        require(
            position_confirmed
            and attempt["stage"] == "transport_readback"
            and original != clock
            and (original in observed_clocks or s.lost_plan_in_process(mark, original))
            and s.lost_plan_in_process(mark, clock),
            "HTTP_PROCESS_MISMATCH",
        )
        s.gaps.add("MISSING_REVERSAL_PLAN_OBSERVATION")
        return None
    return sent


def switch_reactions(s, marks, orders):
    """Only orders verified against the original permit, fills and booking prove execution."""
    booked = {o["envelope"]: o for o in orders if o["kind"] == "reversal" and o["confirmed"]}
    calls = defaultdict(list)
    for event in s.events:
        if event["stage"] in ("transport_readback", "post_interrupted"):
            calls[event["envelope"]].append(event)
    reactions = []
    for mark in marks:
        if not mark["recorded"]["switched"] or "timing" not in mark:
            continue
        timing = mark["timing"]
        received, decision = timing["received"], mark["decision_time"]
        oid = mark.get("assessed", {}).get("envelope")
        ready = timing["n1_ready"] if oid else None
        order = booked.get(oid)
        booking = None
        if order:
            require(
                order["cycle"] == mark["cycle"] and mark["envelope"] == oid, "REACTION_ORDER_PARENT"
            )
            booking = point(order["booking_process_clock"], order["booking_observed_monotonic_ns"])
        plans = s.by_cycle[("reversal_plan_bound", mark["cycle"])]
        socket = None
        if oid:
            socket = http_call(
                s,
                mark,
                calls[oid],
                plans,
                position_confirmed=order is not None and "contracts_after" in order,
            )
        for plan in plans:
            require(
                digest(plan["signal"]) == mark["source_digest"]
                and (not oid or plan["envelope"] == oid),
                "REACTION_PLAN_PARENT",
            )
            bound = point(plan["process_clock"], plan["monotonic_ns"])
            elapsed_ms(timing["review"], bound)
            elapsed_ms(bound, socket)
        stages = (received, decision, ready, socket, booking)
        observed = all(stages) and mark["replay"] == "MATCH" and bool(plans)
        continuous = observed and len({p["process_clock"] for p in stages}) == 1
        reactions.append(
            dict(
                sequence=mark["sequence"],
                cycle=mark["cycle"],
                episode=mark["episode"],
                from_regime=mark["recorded"]["regime_before"],
                to_regime=mark["recorded"]["regime"],
                event_ms=mark["event_ms"],
                mark=mark["mark"],
                boundary_price=mark.get("boundary_price"),
                envelope=oid,
                n1_reason=mark.get("n1_reason"),
                observed_status=mark["observed"],
                received=received,
                l10=decision,
                n1_ready=ready,
                http_call=socket,
                booking_readback=booking,
                transport=order["transport"] if order else None,
                confirmed=order is not None,
                last_observed_stage=(
                    "BOOKING_READBACK"
                    if booking
                    else "HTTP_CALL"
                    if socket
                    else "NET_ORDER_READY"
                    if ready
                    else "L10"
                    if decision
                    else "MARK"
                ),
                all_stages_observed=observed,
                continuous_clock=continuous,
                receipt_to_l10_ms=timing["receipt_to_l10_ms"],
                l10_to_n1_ms=elapsed_ms(decision, ready),
                n1_to_http_ms=elapsed_ms(ready, socket),
                l10_to_http_ms=elapsed_ms(decision, socket),
                http_to_booking_ms=elapsed_ms(socket, booking),
                receipt_to_booking_ms=elapsed_ms(received, booking) if continuous else None,
            )
        )
    return reactions
