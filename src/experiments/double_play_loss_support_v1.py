"""Conditional loss support for the I40 linear, terminally valued Paper pair.

These are requirements on the complete population, not fitted extrema. Their
external enforcement and provenance must be independently attested. A breach
invalidates a panel, it never censors an adverse observation.
"""

from fractions import Fraction

from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp


def _check(ok, reason):
    if not ok:
        raise ValueError("SUPPORT_" + reason)


def derive(request, number):
    mandate = request["economics"]
    proof = mandate["support_proof"]
    _check(
        isinstance(proof, dict)
        and set(proof)
        == {
            "contract",
            "spec",
            "basis",
            "known_ns",
            "through_ns",
            "duration_ns",
            "quantity",
            "max_exits",
            "low",
            "high",
            "max_mark",
            "funding_abs_sum",
        }
        and digest(proof) == mandate["basis"]
        and pin(proof["basis"])
        and stamp(proof["known_ns"])
        and proof["known_ns"] <= mandate["known_ns"]
        and stamp(proof["through_ns"])
        and proof["through_ns"] >= request["expiry_ns"]
        and stamp(proof["duration_ns"])
        and proof["duration_ns"] == mandate["duration_ns"],
        "EVIDENCE",
    )
    terms, spec = proof["contract"], proof["spec"]
    _check(
        digest(terms) == request["contract"]
        and digest(spec) == terms["spec"]
        and terms["risk_policy"] == request["risk_policy"]
        and spec["contract_type"] == "linear"
        and spec["symbol"] == terms["instrument"] == request["instrument"]
        and spec["quote_currency"] == terms["currency"] == request["currency"],
        "SCOPE",
    )
    unit, lot, tick = (number(spec[k]) for k in ("contract_size", "min_qty", "tick_size"))
    fee = number(terms["taker"])
    qty, low, high, mark, rates = (
        number(proof[k]) for k in ("quantity", "low", "high", "max_mark", "funding_abs_sum")
    )
    turns = proof["max_exits"]
    _check(
        stamp(turns)
        and min(unit, lot, tick, qty) > 0
        and 0 < low < high
        and mark > 0
        and rates >= 0
        and 0 <= fee < 1
        and qty % lot == low % tick == high % tick == 0,
        "DOMAIN",
    )
    # Open and close contribute at most Q each, each reversal 2Q. Both
    # paths start and end flat including terminal valuation, so bought and
    # sold volume are equal and each is bounded by Q*(1+turns).
    base = unit * qty
    volume = base * (1 + turns)
    swing = volume * (high - low)
    fees = 2 * volume * high * fee
    funding = base * mark * rates
    loss = swing + fees + funding
    upside = swing + funding
    return dict(
        schema="linear_terminal_support.v1",
        proof=mandate["basis"],
        price=str(swing),
        fees=str(fees),
        funding=str(funding),
        candidate=str(loss),
        baseline_gain=str(upside),
        delta=str(loss + upside),
    )


def check_tape(proof, inputs, costs, bounds, number):
    """I40 has already rechecked the actual ledger and terminal executions."""
    if not costs:
        return "MISSING_ACCOUNT"
    if digest(inputs["contract"].to_dict()) != digest(proof["spec"]) or digest(
        inputs["registrations"]["5"]["body"]["request"]["contract"]
    ) != digest(proof["contract"]):
        return "CONTRACT"
    events = inputs["inputs"]["tape"]["body"]["events"]
    if sum(e["kind"] == "EXIT" for e in events) > proof["max_exits"]:
        return "EXITS"
    rates = Fraction()
    for e in events:
        if e["kind"] in ("OPEN", "EXIT") and abs(number(e["target"])) > number(proof["quantity"]):
            return "QUANTITY"
        if not e["book"] or not e["mark"]:
            return "MISSING_MARKET"
        if number(e["mark"]) > number(proof["max_mark"]):
            return "MARK"
        for side in ("bids", "asks"):
            for level in e["book"][side]:
                if not number(proof["low"]) <= number(level[0]) <= number(proof["high"]):
                    return "BOOK"
        f = e["funding"]
        if f is not None:
            if number(f["preceding_mark"]) > number(proof["max_mark"]):
                return "FUNDING_MARK"
            rates += abs(number(f["realized_rate"]))
    if rates > number(proof["funding_abs_sum"]):
        return "FUNDING_RATE"
    for arm in costs["arms"].values():
        if (
            not -Fraction(bounds["candidate"])
            <= number(arm["net"])
            <= Fraction(bounds["baseline_gain"])
        ):
            return "NET"
        if abs(number(arm["funding"])) > Fraction(bounds["funding"]) or not 0 <= number(
            arm["fees"]
        ) <= Fraction(bounds["fees"]):
            return "COSTS"
    return "PASS"
