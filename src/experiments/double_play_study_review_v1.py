"""Independent, read-only study review. Trust roots are supplied by the research owner.

The producer has no write access to the owner's registry by contract. Content
digests check identity, never the truth of a market guarantee or independence.
"""

from pathlib import Path
import json
from fractions import Fraction as Q
from src.experiments.double_play_comparison_lock_v1 import digest, read, pin, sealed, stamp
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments import double_play_study_sources_v1 as sources


from src.experiments import double_play_model_selection_v1 as selection


def check(ok, reason):
    if not ok:
        raise ValueError("REVIEW_" + reason)


class Directory:
    """External owner, public receiver and producer inbox are separate trees."""

    def __init__(self, owner, receiver, inbox):
        paths = [Path(v) for v in (owner, receiver, inbox)]
        for i, v in enumerate(paths):
            check(
                v.is_dir()
                and v.resolve() == v
                and not any(v.is_relative_to(w) or w.is_relative_to(v) for w in paths[:i]),
                "DIRECTORY",
            )
        self.owner, self.receiver, self.inbox = paths

    def get(self, group, key, optional=False):
        check(
            pin(key)
            and group
            in (
                "rules",
                "orders",
                "events",
                "reviews",
                "guarantees",
                "witnesses",
                "programs",
                "phases",
            ),
            "KEY",
        )
        file = self.owner / group / (key + ".json")
        if optional and not file.exists():
            return None
        return json.loads(sources.raw(file))

    def feed(self, task, context):
        file = self.inbox / (task["head"] + ".json")
        return json.loads(sources.raw(file)) if file.exists() else None


def rule(p, authority, now):
    key = digest(p)
    order = authority.get("orders", key)
    r = p["request"]
    locked = read(authority.get("rules", p["rule"]), p["rule"])
    check(
        order["study"] == key
        and order["reviewer"] == p["reviewer"]
        and order["status"] == "ACTIVE_RESEARCH"
        and stamp(order["issued_ns"])
        and order["issued_ns"] <= r["issued_ns"] <= now < r["expiry_ns"] <= order["through_ns"],
        "MANDATE",
    )
    check(
        locked["scope"] == "LINEAR_TERMINAL_PAPER"
        and stamp(locked["known_ns"])
        and locked["known_ns"] <= r["economics"]["known_ns"]
        and stamp(locked["through_ns"])
        and locked["through_ns"] >= r["expiry_ns"]
        and locked["contract"] == r["contract"]
        and locked["risk_policy"] == r["risk_policy"]
        and stamp(locked["fresh_ns"])
        and stamp(locked["max_exits"])
        and type(locked["max_settlements"]) is int
        and locked["max_settlements"] >= 0
        and criteria._amount(locked["max_rate"]) >= 0,
        "RULE",
    )
    # Read the underlying terms separately, including their current withdrawal status.
    ref = locked["guarantee"]
    check(pin(ref), "GUARANTEE")
    evidence = authority.get("guarantees", ref)
    terms = read(evidence["terms"], ref)
    check(
        evidence["status"] == "VALID"
        and terms["kind"] == "BINDING_TERMINAL_LIMITS"
        and terms["issuer"] not in (p["producer"], p["reviewer"])
        and pin(terms["issuer"])
        and terms["coverage"] == {k: v for k, v in locked.items() if k != "guarantee"}
        and terms["units"] == ["NATIVE_CONTRACTS", r["currency"], "ABSOLUTE_RATE", "NS"]
        and terms["covers_unfilled"] is True
        and terms["covers_terminal"] is True,
        "GUARANTEE",
    )
    if hasattr(authority, "verify_coverage"):
        authority.provenance = authority.verify_coverage(p, locked, terms, now, study=key)
    return locked


def extend(data, ctx, *, committed=False):
    """The signed parent fixes the entire history before this one new point."""
    if "append" not in data:
        return data
    kind = data["kind"]
    check(
        kind in ("POINT", "CAPTURE")
        and set(data)
        == (
            {"kind", "append", "ref", "parents"} if kind == "CAPTURE" else {"kind", "append", "ref"}
        ),
        "EXTENSION",
    )
    previous = ctx.get("prefix", [])
    refs = ctx.get("archive", [])
    if committed:
        check(previous and refs, "PREFIX")
        previous, refs = previous[:-1], refs[:-1]
    return dict(data, prefix=[*previous, data["append"]], archive=[*refs, data["ref"]])


def event(p, authority, message, key, parent, now):
    receipt = authority.get("events", parent)
    body = read(message, receipt["digest"])
    check(
        receipt["reviewer"] == p["reviewer"]
        and body["study"] == key
        and body["parent"] == parent
        and body["producer"] == p["producer"]
        and body["rule"] == p["rule"]
        and stamp(receipt["at_ns"])
        and stamp(body["known_ns"])
        and body["known_ns"] <= receipt["at_ns"] <= now,
        "ORIGIN",
    )
    return body["data"]


def adjudicate(p, plan, ctx, native, authority, now, head):
    report = ctx["report"]
    h = report["sha256"]
    facts = authority.get("reviews", h, optional=True)
    if facts is None:
        return None
    if hasattr(authority, "identity"):
        from src.experiments.double_play_study_paper_v1 import reconcile

        check(facts["bookings"] == reconcile(authority.receiver, ctx, program=p), "BOOKINGS")
    phase = authority.get("phases", head)
    from .double_play_study_measurement_v1 import verify_phase

    verify_phase(authority, p, head, phase)
    check(
        facts["head"] == head
        and digest(phase) == facts["phase_record"]
        and phase["head"] == head
        and phase["study"] == digest(p)
        and phase["reviewer"] == p["reviewer"]
        and phase["rule"] == p["rule"]
        and phase["regime"] == ctx["regime"]
        and phase["window"] == ctx["orders"]["5"]["body"]["request"]["windows"]["independent"]
        and ctx["reported_ns"] <= phase["at_ns"] <= facts["at_ns"]
        and all(
            facts[k] == phase[k]
            for k in (
                "phase",
                "dependence_basis",
                "stationarity_basis",
                "stationarity",
                "independent",
            )
        )
        and (facts["risk"] == phase["risk"] or facts["risk"] == "FAIL"),
        "PHASE",
    )
    for token in ctx["witnesses"]:
        check(authority.get("witnesses", token["head"]) == token, "WITNESS")
    r = plan["body"]["request"]
    checked = criteria.effect.verify(report, trusted=h, **native)
    tape = ctx["tape"]["body"]
    rulebook = rule(p, authority, now)
    sources.guard(tape["events"], ctx["archive"], ctx, rulebook, authority, now)
    check(
        facts["reviewer"] == p["reviewer"]
        and facts["study"] == digest(p)
        and facts["report"] == h
        and facts["rule"] == p["rule"]
        and facts["plan"] == plan["sha256"]
        and facts["source"] == digest(ctx["archive"])
        and facts["shadow"] == ctx["shadow"]["sha256"]
        and facts["regime"] == ctx["regime"]
        and facts["risk_policy"] == r["risk_policy"]
        and stamp(facts["at_ns"])
        and tape["completed_ns"] <= ctx["reported_ns"] <= facts["at_ns"] <= now
        and pin(facts["phase"])
        and pin(facts["dependence_basis"])
        and pin(facts["stationarity_basis"]),
        "SCOPE",
    )
    if "learning" in p:
        check(facts["comparison"] == selection.score(p, ctx), "COMPARISON")
    costs = checked["costs"]
    check(costs and costs["currency"] == r["currency"] and costs == facts["accounts"], "ACCOUNTS")
    arms = costs["arms"]
    for row in arms.values():
        check(
            Q(row["net"]) == Q(row["before_fees_and_funding"]) - Q(row["fees"]) + Q(row["funding"]),
            "BALANCE",
        )
    check(
        Q(arms["candidate"]["net"]) - Q(arms["baseline"]["net"]) == Q(checked["account_delta"]),
        "DELTA",
    )
    proof = r["economics"]["support_proof"]
    bounds = criteria.economics.support.derive(r, criteria._amount)
    support = criteria.economics.support.check_tape(proof, native, costs, bounds, criteria._amount)
    check(support == "PASS", "BOUNDS")
    risk = "PASS" if all(Q(v["net"]) >= -Q(r["max_loss"]) for v in arms.values()) else "FAIL"
    verdict = {k: facts[k] for k in ("stationarity", "independent", "risk", "costs", "support")}
    check(all(v in ("PASS", "FAIL", "UNKNOWN") for v in verdict.values()), "VERDICT")
    if risk == "FAIL":
        verdict["risk"] = "FAIL"
    return sealed(
        dict(
            plan=plan["sha256"],
            report=h,
            basis=digest(facts),
            regime=ctx["regime"],
            regime_known_ns=ctx["regime_known_ns"],
            known_ns=facts["at_ns"],
            **verdict,
        )
    ), facts


def evaluate(root, *, expected, trusted_program, directory, source=None):
    """Run under the separate review owner, with a read-only journal connection.

    Witness a durable pre-fill head or rebuild the completed account report.
    Only externally judged
    dependence, stationarity and policy scope come from the phase owner.
    The return value must reach the consumer via the review owner's directory.
    """
    from src.experiments import double_play_study_control_v1 as control
    from src.experiments import double_play_economic_loop_v1 as loop
    from src.experiments import double_play_study_store_v1 as store

    p = read(directory.get("programs", trusted_program), trusted_program)
    with store.reader(root) as db:
        state, panel = control._resume(db, trusted_program, loop)
        return _evaluate_snapshot(db, p, state, panel, expected, trusted_program, directory, source)


def _evaluate_snapshot(db, p, state, panel, expected, trusted_program, directory, source=None):
    """Use only the reviewer's already verified, read-only transaction."""
    from src.experiments import double_play_study_control_v1 as control
    from src.experiments import double_play_study_store_v1 as store

    if source is None:
        from scripts.ops.prepare_double_play_preregistration_v1 import source
    check(
        state and state["head"] == expected and (state["step"] == "REVIEW" or "pending" in state),
        "HEAD",
    )
    check(state["trust"] == getattr(directory, "identity", None), "TRUST")
    ctx = state["context"]
    plan = panel["body"]["plan"]
    now = criteria.registration.time_ns()
    task = control._next(p, plan, state, now)
    check(task["due"] and state["at_ns"] <= now and digest(source()) == p["source"], "CLOCK")
    limits = rule(p, directory, now)
    control.originals.audit(db, p, directory)
    sources.recheck(p, plan, limits, directory, now)
    if "pending" in state:
        check(state["step"] in ("SHADOW_OUTCOME", "PAPER_EVENT"), "STEP")
        # Verify the original, externally pinned ingress that produced this
        # committed head. An observer cannot witness an uncommitted write.
        message, parent = store.last_message(db, trusted_program, state["sequence"])
        data = event(p, directory, message, trusted_program, parent, now)
        if state["step"] == "PAPER_EVENT":
            data = extend(data, ctx, committed=True)
            check(ctx["prefix"] == data["prefix"] and ctx["archive"] == data["archive"], "PREFIX")
            originals = sources.guard(
                ctx["prefix"],
                ctx["archive"],
                ctx,
                limits,
                directory,
                now,
                parent=parent,
                attest=True,
            )
            last = ctx["prefix"][-1]
            if last["kind"] == "EXIT":
                if "learning" in p:
                    check(
                        ctx["predictions"][last["decision"]] == selection.capture(p, ctx, last),
                        "PREDICTION",
                    )
                captured = selection.receipt(ctx, last["decision"])
                if last["decision"] in ctx.get("continuations", {}):
                    check(
                        captured["after"] == selection.closed_at(ctx)
                        and captured["choices"] == dict(baseline="TURN", candidate="PAUSED"),
                        "CONTINUATION",
                    )
                check(
                    captured["prefix"] == digest(ctx["prefix"])
                    and captured["captured_ns"] <= state["at_ns"],
                    "CAPTURE",
                )
            deadline = criteria.effect.ns(last["at"])
        else:
            check(ctx["commit"]["body"]["prediction"] == data["prediction"], "PREDICTION")
            deadline = criteria.effect.ns(data["observation"]["body"]["case"]["fill_cutoff"])
        end = criteria.registration.time_ns()
        margin = (
            p.get("originals", {}).get("measurement", {}).get("uncertainty_ns", 0)
            if state["step"] == "SHADOW_OUTCOME"
            else 0
        )
        check(
            state["pending"] == deadline
            and now <= end
            and end + margin < min(deadline, task["end_ns"]),
            "LATE",
        )
        token = dict(head=expected, study=trusted_program, reviewer=p["reviewer"], at_ns=end)
        if "originals" in p:
            token["chain"] = state["original_chain"]
        if state["step"] == "PAPER_EVENT":
            token["originals"] = originals
        return token
    for token in ctx["witnesses"]:
        check(directory.get("witnesses", token["head"]) == token, "WITNESS")
    tape = ctx["tape"]
    sources.guard(tape["body"]["events"], ctx["archive"], ctx, limits, directory, now)
    inputs = control._inputs(ctx, source, tape=tape)
    _, result = criteria.effect.measure(**inputs)
    check(result == ctx["report"], "REPLAY")
    bookings = None
    if state["trust"] is not None:
        from src.experiments.double_play_study_paper_v1 import reconcile

        bookings = reconcile(directory.receiver, ctx, program=p)
    phase = directory.get("phases", expected)
    from .double_play_study_measurement_v1 import verify_phase

    verify_phase(directory, p, expected, phase)
    check(
        phase["head"] == expected
        and phase["reviewer"] == p["reviewer"]
        and phase["study"] == trusted_program
        and phase["regime"] == ctx["regime"]
        and phase["window"] == task["window"]
        and phase["rule"] == p["rule"]
        and stamp(phase["at_ns"])
        and state["at_ns"] <= phase["at_ns"] <= now,
        "PHASE",
    )
    costs = result["body"]["costs"]
    r = plan["body"]["request"]
    bounds = criteria.economics.support.derive(r, criteria._amount)
    status = criteria.economics.support.check_tape(
        r["economics"]["support_proof"], inputs, costs, bounds, criteria._amount
    )
    check(
        status == "PASS"
        and costs
        and all(pin(phase[k]) for k in ("phase", "stationarity_basis", "dependence_basis")),
        "EVIDENCE",
    )
    extra = {}
    if "originals" in p:
        extra["chain"] = state["original_chain"]
    if "learning" in p:
        extra["comparison"] = selection.score(p, ctx)
    risk = phase["risk"]
    if any(Q(v["net"]) < -Q(r["max_loss"]) for v in costs["arms"].values()):
        risk = "FAIL"
    end = criteria.registration.time_ns()
    check(now <= end < task["end_ns"] and rule(p, directory, end) == limits, "LATE")
    return dict(
        study=trusted_program,
        reviewer=p["reviewer"],
        report=result["sha256"],
        rule=p["rule"],
        plan=plan["sha256"],
        source=digest(ctx["archive"]),
        shadow=ctx["shadow"]["sha256"],
        regime=ctx["regime"],
        risk_policy=r["risk_policy"],
        at_ns=end,
        accounts=costs,
        risk=risk,
        support=status,
        costs="PASS",
        phase_record=digest(phase),
        bookings=bookings,
        **extra,
        head=expected,
        **{
            k: phase[k]
            for k in (
                "phase",
                "dependence_basis",
                "stationarity_basis",
                "stationarity",
                "independent",
            )
        },
    )
