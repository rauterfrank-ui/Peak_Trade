"""I37. Replay Paper regime evidence, local exposure and veto enforcement offline."""

from collections import Counter
from decimal import Context, Decimal as D, localcontext
from itertools import tee

from src.execution.paper import futures_accounting as kernel
from src.experiments import double_play_effect_costs_v1 as costs
from src.experiments import double_play_outcome_effect_v1 as effect
from src.experiments import double_play_robustness_v1 as stress
from src.experiments import double_play_scope_probe_v1 as scope
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed
from src.experiments.double_play_shadow_signal_v1 import ns, number
from src.ops.feature_regime_pipeline_v1 import compute_feature_regime_from_mid_prices_v1

VERSION = "double_play_effect_risk.i37.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("I37_" + reason)


def _context(history, event, contract, previous_exit, prefix):
    """The book midpoint feeds features. Only marks may move the L8 reference."""
    current = event["exit"]
    side = "bear" if number(event["old"]) < 0 else "bull"
    cutoff = ns(current["known"])
    mids = []
    for raw in [*history, current]:
        require(ns(raw["known"]) <= cutoff, "FUTURE")
        book = effect.paper.PaperBookV1.from_okx_v1(
            raw["book"], tick=contract.tick_size, lot=contract.min_qty
        )
        mids.append(float((book.bids[0][0] + book.asks[0][0]) / 2))
    features = compute_feature_regime_from_mid_prices_v1(mids)
    regime = scope.switch.NakedRegimeV1(side)
    initial = number(previous_exit["mark"])
    exact = D(str(float(initial))) == initial
    ref = scope.switch.RunningReferenceStateV1(contract.symbol, float(initial))
    for raw in history:
        if raw["sequence"] > previous_exit["sequence"]:
            exact &= D(str(float(number(raw["mark"])))) == number(raw["mark"])
            ref = scope.switch.apply_l8_running_reference_step_v1(
                scope.switch.RunningReferenceStepInputV1(regime, float(number(raw["mark"])), ref)
            ).state
    mark, distance = number(current["mark"]), number(event["distance"])
    check = scope.mechanical(
        contract.symbol, side, ref.reference_price_r_t, float(mark), float(distance)
    )
    # A delayed trigger has no dedicated trigger book in this packet.
    # Do not silently substitute the later execution quote for the original.
    if ns(event["trigger"]) != cutoff:
        reason = "UNBOUND_TRIGGER"
    elif not exact or D(str(check["distance"])) != distance or D(str(float(mark))) != mark:
        reason = "PRECISION"
    elif not check["switch"]:
        reason = "NO_SWITCH"
    elif D(str(check["counter"])) != number(event["counter"]):
        reason = "COUNTER_MISMATCH"
    else:
        reason = "MATCH"
    return dict(
        observed_ns=cutoff,
        pre=side,
        reference=ref.reference_price_r_t,
        distance_origin="SUPPLIED",
        trigger_ns=ns(event["trigger"]),
        claimed_counter=event["counter"],
        mechanical=check,
        local=reason,
        consistent_prefix=prefix and reason == "MATCH",
        market=features.regime_id if features.ok else None,
        blockers=list(features.blockers),
        feature_input=digest(mids),
        feature_count=len(mids),
    )


def _permissions(event):
    """Validate both quantities even if the first negative answer stopped the comparison."""
    guards = event["guards"]
    require(set(guards) == {"TURN", "CLOSE"}, "GUARDS")
    probe = dict(
        guards=guards, decision=event["decision"], known=event["exit"]["known"], at=event["at"]
    )
    answers = {}
    for action, target in (("TURN", number(event["target"])), ("CLOSE", D(0))):
        g = guards[action]
        require(
            set(g) == {"decision", "position", "target", "source", "known", "expires", "allowed"}
            and ns(event["exit"]["book_time"]) <= ns(g["known"]),
            "GUARD",
        )
        answers[action] = effect.paper.permitted(probe, action, number(event["old"]), target)
    return answers


def _veto(inputs, source, index, action):
    """Change one ALLOW to a denial. Never relax a real veto or write to the journal."""
    tape = read(inputs["continuation"], inputs["trusted_continuation"])
    guard = tape["steps"][index]["guards"][action]
    require(guard["allowed"] is True, "NOT_ALLOWED")
    guard["allowed"] = False
    changed = sealed(tape)
    result = effect.replay(
        **dict(inputs, continuation=changed, trusted_continuation=changed["sha256"])
    )
    b = result["body"]
    require(
        b["status"] == "BLOCKED"
        and len(b["steps"]) == index
        and digest(b["steps"]) == digest(source["steps"][:index]),
        "VETO",
    )
    return dict(replay=result["sha256"], status=b["status"], preceding_frames=index)


def _checkpoint(position, mark, equity, contract, severity):
    """Adverse mark shock, with maintenance revalued at the shocked price."""

    def margin(price):
        notional = abs(position) * contract.contract_size * price
        return kernel.maintenance_margin_required(
            notional=notional, maintenance_margin_rate=contract.maintenance_margin_rate
        )

    shocked = mark * (1 - severity if position > 0 else 1 + severity) if position else mark
    adverse = equity + position * contract.contract_size * (shocked - mark)
    needed = margin(shocked)
    return dict(
        position=str(position),
        mark=str(mark),
        equity=str(equity),
        maintenance=str(margin(mark)),
        shocked_mark=str(shocked),
        adverse=str(adverse),
        shocked_maintenance=str(needed),
        shortfall=str(max(D(0), needed - adverse)),
        breached=adverse < needed,
    )


def _branch(step, event, action, contract, policy):
    """A local counterfactual starts at the same pre-fill equity for each action."""
    before = step["before"]
    after = step["after"][action]
    execution = step["executions"][action]["fill"]
    terminal = step["outcome"]["body"]["alternatives"][action]["terminal"]
    position = number(after["position"])
    start = number(before["equity"])
    price = number(execution["fill_price"])
    base = number(after["equity"]) - number(after["floating"])
    severity = D(str(policy["crash_severity"]))
    points = []
    for raw in [event["exit"], *(x["market"] for x in event["events"])]:
        mark = number(raw["mark"])
        floating = (
            kernel.unrealized_pnl(
                side=kernel.FuturesSide.LONG if position > 0 else kernel.FuturesSide.SHORT,
                entry_price=price,
                mark_price=mark,
                qty=abs(position),
                contract_size=contract.contract_size,
            )
            if position
            else D(0)
        )
        point = _checkpoint(position, mark, base + floating, contract, severity)
        points.append(
            dict(
                point,
                source=raw["source"],
                book_known_ns=ns(raw["known"]),
                at_ns=ns(event["at"] if not points else raw["known"]),
            )
        )
    require(
        start > 0
        and number(points[0]["equity"]) == number(after["equity"])
        and number(points[0]["maintenance"]) == number(after["maintenance"])
        and all(number(p["equity"]) >= number(p["maintenance"]) for p in points)
        and number(terminal["position"]) == 0,
        "RISK_PATH",
    )
    # Terminal liquidation is a valuation copy. Do not book a second exposure.
    end = number(terminal["equity"])

    def drawdown(field):
        levels = []
        for value in [*(number(p[field]) for p in points), end]:
            levels.append(value)
            if value <= 0:
                break
        return stress.sl04._max_dd(stress.returns(start, levels))

    observations = dict(
        baseline=dict(max_dd=drawdown("equity")), stressed=dict(max_dd=drawdown("adverse"))
    )
    return dict(
        start=str(start),
        points=points,
        terminal=str(end),
        observations=observations,
        test=stress.sl04._eval_risk_stress(observations, policy),
        breach=any(p["breached"] for p in points),
    )


def _contrast(included, omitted):
    """Use the same observed marks on both arms. Positive values mean higher risk with I34."""
    require(
        [(r["source"], r["at_ns"]) for r in included["points"]]
        == [(r["source"], r["at_ns"]) for r in omitted["points"]],
        "CLOCKS",
    )

    def worst(branch):
        return max(number(p["shortfall"]) for p in branch["points"])

    return dict(
        shortfall_delta=str(worst(included) - worst(omitted)),
        stress_drawdown_delta=included["observations"]["stressed"]["max_dd"]
        - omitted["observations"]["stressed"]["max_dd"],
        breach_with=included["breach"],
        breach_without=omitted["breach"],
    )


def _coverage(rows, key, policy):
    counts = Counter(r["context"][key] for r in rows if r["context"][key] is not None)
    sample = dict(regimes={name: dict(sample_size=count) for name, count in counts.items()})
    return dict(
        counts=dict(counts),
        missing=len(rows) - sum(counts.values()),
        test=stress.sl04._eval_regime_stress(sample, policy),
    )


def _report(inputs, receipt):
    report = receipt["body"]
    replay = effect.replay(**inputs)
    require(report["source"] == replay["sha256"], "SOURCE")
    source = replay["body"]
    policy = stress.sl04.canonical_robustness_policy_v1()
    proof = inputs["proof"]
    contract = proof["contract"]
    origin = proof["source"]["body"]
    previous = origin["exit"]
    history = [
        origin["opening"],
        previous,
        *(e["market"] for e in proof["followup"]["body"]["events"]),
    ]
    events = read(inputs["continuation"], inputs["trusted_continuation"])["steps"]
    frames = source["steps"]
    # A permission veto is before a frame. A capital block occurs inside the fork.
    before_frame = (not frames or frames[-1]["outcome"] is not None) and len(frames) < len(events)
    stopped = before_frame and source["status"] in (
        "INTERRUPTED",
        "EXPIRED",
        "FUNDING_UNRESOLVED",
        "BLOCKED",
        "MAINTENANCE",
    )
    denied = stopped and source["status"] == "BLOCKED"
    rows = []
    prefix = True
    for i in range(len(frames) + int(denied)):
        event = events[i]
        answers = _permissions(event)
        ctx = _context(history, event, contract, previous, prefix)
        prior_market = rows[-1]["context"]["market"] if rows else None
        ctx["market_changed"] = (
            None if None in (prior_market, ctx["market"]) else prior_market != ctx["market"]
        )
        prefix = ctx["consistent_prefix"]
        entry = dict(
            decision=event["decision"],
            context=ctx,
            permissions=answers,
            guard_sources={k: v["source"] for k, v in event["guards"].items()},
            frame=None,
            selected=None,
            fills={},
            controls={},
            branches=None,
            effect=None,
            with_branch=None,
            without_branch=None,
            risk_change=None,
        )
        rows.append(entry)
        if i == len(frames):
            require(not all(answers.values()), "MISSING_VETO")
            entry["stop"] = "PERMISSION"
            break
        step = frames[i]
        row = report["rows"][i]
        require(
            all(answers.values())
            and row["frame"] == step["frame"]["sha256"]
            and event["decision"] == row["decision"],
            "CONSUMER",
        )
        entry["frame"] = row["frame"]
        entry["controls"] = {role: _veto(inputs, source, i, role) for role in answers}
        entry["fills"] = {k: v["status"] for k, v in step.get("executions", {}).items()}
        if "after" in step:
            entry["selected"] = "TURN" if step["policy"] == "PREFIX" else step["policy"]
        if row["result"] is None:
            entry["stop"] = (
                "CAPITAL_OR_ACCOUNTING" if source["status"] == "BLOCKED" else source["status"]
            )
            break
        branches = {action: _branch(step, event, action, contract, policy) for action in answers}
        entry.update(branches=branches, stop=None)
        result = row["result"]
        if result["effect"] is not None:
            new, old = row["included"], row["omitted"]
            require(
                row["paired"]
                and new == entry["selected"]
                and number(branches[new]["terminal"]) - number(branches[old]["terminal"])
                == number(result["effect"])
                + result["weight"] * number(result["account_minus_cash"]),
                "PAIR",
            )
            entry.update(
                with_branch=new,
                without_branch=old,
                effect=result["effect"],
                risk_change=_contrast(branches[new], branches[old]),
            )
        previous = event["exit"]
        history.extend([previous, *(e["market"] for e in event["events"])])
    matched = [r for r in rows if r["context"]["consistent_prefix"]]
    pairs = [r for r in matched if r["effect"] is not None]
    return sealed(
        dict(
            schema=VERSION,
            costs=receipt["sha256"],
            source=replay["sha256"],
            policy=stress.sl04.derive_robustness_policy_digest_v1(policy),
            severity=policy["crash_severity"],
            max_drawdown_limit=policy["crash_max_dd_limit"],
            minimum_share=policy["regime_min_share"],
            stop_before_frame=events[len(frames)]["decision"] if stopped else None,
            session=report["session"],
            instrument=report["instrument"],
            currency=report["currency"],
            horizon_seconds=report["horizon_seconds"],
            status=source["status"],
            rows=rows,
            counts=dict(
                supplied=len(events),
                reviewed=len(rows),
                frames=len(frames),
                permission_stops=int(denied),
                controls=sum(len(r["controls"]) for r in rows),
                consistent=len(matched),
                valued_pairs=report["counts"]["valued_pairs"],
                consistent_pairs=len(pairs),
                changed_pairs=sum(r["with_branch"] != r["without_branch"] for r in pairs),
            ),
            coverage=dict(
                pre=_coverage(matched, "pre", policy),
                market=_coverage(matched, "market", policy),
                paired_pre=_coverage(pairs, "pre", policy),
                paired_market=_coverage(pairs, "market", policy),
            ),
            independent_regime_reference=None,
            protection_quality="UNRESOLVED",
            avoided_loss=None,
            authority="NONE",
            trainable=False,
            productive_apply_authorized=False,
            **effect.first.journal.LIMITS,
        )
    )


def evaluate(**inputs):
    """Strict single read. No activation, refit, parameter search or submission."""
    with localcontext(Context()):
        return _report(inputs, costs.evaluate(**inputs))


def follow(updates):
    """Retain the I36 history and repair checks on each replacement snapshot."""
    stream, original = tee(updates)
    for result, inputs in zip(costs.follow(stream), original, strict=True):
        with localcontext(Context()):
            report = _report(dict(inputs, saved=result["saved"]), result["report"])
        yield dict(result, costs=result["report"], report=report)


def verify(report, *, trusted, **inputs):
    result = read(report, trusted)
    require(evaluate(**inputs)["sha256"] == trusted, "READBACK")
    return result
