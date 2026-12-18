"""I31. Local removal of one known observation on a carried Paper path. No execution rights."""

from collections import Counter
from decimal import Context, Decimal as D, localcontext

from src.experiments import double_play_comparison_v1 as prices
from src.experiments import double_play_forecast_loop_v1 as loop
from src.experiments import double_play_paths_v1 as paths
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("I31_" + reason)


def _signal(case, arm):
    """Deserialize the state and pass its numerical forecast to the original owner."""
    frozen = arm["frozen"]
    choice = loop.model.consume(case, frozen)["base"]
    packet = case["packet"]
    return dict(
        **choice,
        session=packet["session"],
        packet=loop.model.reopening.digest(packet),
        frozen=frozen["sha256"],
    )


def withdrawal(trace, packet, cutoff):
    """Remove only the newest available matching observation, keeping this packet fixed."""
    decision = packet["decision"]
    item = trace["rows"][decision]
    frame = read(item["freeze"], item["anchor"])
    require(frame["entry"] == loop.model.inputs(packet), "PACKET")
    require(packet["observed"] < cutoff == item["reads"]["included"]["fill"], "CUTOFF")
    case = dict(packet=packet, fill_cutoff=cutoff, status="COMMON_EXIT", divergence=None)
    included = frame["included"]
    versions = trace["versions"]
    state = read(versions[included["version"]], included["version"])
    # The receipt queue can have multiple maturities before one read. Rebuild
    # the complete eligible prefix, not just the link to its last element.
    side = frame["entry"]["side"]
    eligible = sorted(
        (r["update"]["known"], key)
        for key, r in trace["rows"].items()
        if r["update"]
        and r["update"]["known"] < packet["observed"]
        and r["freeze"]["body"]["entry"]["side"] == side
    )
    require(
        [(s["known"], s["decision"]) for s in state["samples"]] == eligible
        and frame == loop._observe(packet, frame["seconds"], versions, included["version"])["body"],
        "HISTORY",
    )
    current = _signal(case, included)
    parent = frame["latest"]
    before = None
    if parent is not None:
        update = trace["rows"][parent]["update"]
        before = frame["omitted"]["version"]
        prior = read(versions[before], before)
        require(
            parent == eligible[-1][1]
            and update["before"] == before == state["previous"]
            and update["after"] == included["version"]
            and prior["samples"] == state["samples"][:-1]
            and update["known"] == eligible[-1][0] < packet["observed"] < cutoff,
            "PREDECESSOR",
        )
    else:
        require(not eligible and frame["omitted"] is None, "INITIAL")
    return dict(
        parent=parent,
        known=eligible[-1][0] if parent else None,
        observed=packet["observed"],
        first_use=trace["uses"][parent]["first_read"] == decision if parent else None,
        before=before,
        after=included["version"],
        count=len(eligible),
        sample=state["samples"][-1] if parent else None,
        with_latest=current,
        without_latest=_signal(case, frame["omitted"]) if parent else None,
    )


def _at(path, i):
    return path["events"][i] if i < len(path["events"]) else dict(action="PATH_ENDED")


def _executed(event, point, *, allow_prefix=False):
    """A forecast, a policy decision and an accounting effect are separate facts."""
    prefix = allow_prefix and event["action"] == "PREFIX"
    if not prefix and event["action"] not in ("TURN", "CLOSE"):
        return False
    turn = prefix or event["action"] == "TURN"
    proof = event["confirmation"]
    fill = event["fill"] if turn else proof["fill"]
    target = point.target if turn else D(0)
    if turn:
        require(proof["fill_id"] == fill["fill_id"] and event["accounting"], "REVERSAL")
    else:
        require(
            proof["kind"] == "SIMULATED_REDUCE_CONFIRMED"
            and proof["accounting"]
            and event["closed_episode"] == point.episode
            and event["trading_cursor"] is None,
            "REDUCTION",
        )
    require(
        event["decision"] == point.decision
        and event["observed"] == point.observed
        and D(event["effective"]) == D(str(point.stamp)) <= D(event["known"])
        and D(event["account"]["position"]) == target
        and D(fill["quantity"]) == abs(target - point.old)
        and fill["side"] == ("BUY" if target > point.old else "SELL")
        and fill["reduce_only"] is (not turn),
        "EXECUTION",
    )
    return True


def _prefix(ctx, i, stop, role, original):
    """End valuation before the end book's own action and never force re-entry."""
    path = paths.run(dict(ctx, points=ctx["points"][: stop + 1]), role)
    require(path["events"][: i + 1] == original["events"][: i + 1], "PREFIX")
    return path


def _net(left, right, known, expected):
    if left["terminal"] is None or right["terminal"] is None:
        return None
    require(
        left["terminal_observed"] == right["terminal_observed"] == known
        and left["opening"] == right["opening"],
        "END_BOOK",
    )
    delta = D(left["terminal"]["equity"]) - D(right["terminal"]["equity"])
    require(delta == D(left["net"]) - D(right["net"]) == expected, "ACCOUNT")
    return str(delta)


def _effect(ctx, i, indices, window, change, candidate, baseline):
    point = ctx["points"][i]
    actual = _at(candidate, i)
    reached = _executed(actual, point)
    require(change["with_latest"] == ctx["signals"][point.decision], "SIGNAL")
    if reached:
        require(
            actual["signal"] == change["with_latest"]
            and _executed(_at(baseline, i), point)
            and _at(baseline, i)["action"] == "TURN",
            "CONSUMPTION",
        )
    result = dict(
        reached=reached,
        without_action=None,
        fork=None,
        end_equity=None,
        paired=False,
        changed=None,
        versus_always_turn=None,
        versus_default=None,
        knowledge_net=None,
        improved=None,
    )
    old = change["without_latest"]
    if old is None:
        require(not reached, "NO_HISTORY")
        return result
    # A formerly open path can be flat at this packet. Challenge even an
    # unreachable sign flip against the actual cursor instead of resetting it.
    if not reached and old["candidate"] == change["with_latest"]["candidate"]:
        return result
    measurable = window["status"] == "MEASURED"
    end = indices[window["end"]] if measurable else i + 1
    require(i < end < len(ctx["points"]), "END")
    altered = dict(
        ctx, points=ctx["points"][: end + 1], signals={**ctx["signals"], point.decision: old}
    )
    other = paths.run(altered, "candidate")
    alternative = _at(other, i)
    require(other["events"][:i] == candidate["events"][:i], "FORK")
    result["without_action"] = alternative["action"]
    if not reached:
        require(alternative == actual, "UNREACHED")
        return result
    require(
        alternative["signal"] == old
        and all(
            alternative[k] == actual[k]
            for k in (
                "parent",
                "market",
                "mark",
                "observed",
                "decision",
                "pre_equity",
                "prior_margin",
                "prior_stop_crossed",
                "waiting",
            )
        ),
        "SAME_STATE",
    )
    result["fork"] = dict(
        parent=actual["parent"],
        pre_equity=actual["pre_equity"],
        prior_margin=actual["prior_margin"],
        with_cursor=actual["cursor"],
        without_cursor=alternative["cursor"],
        position=actual["account"]["position"],
        without_position=alternative["account"]["position"],
        confirmed=actual["known"],
    )
    paired = _executed(alternative, point)
    default = alternative["action"] == "PREFIX"
    if default:
        require(
            old["candidate"] is None and _executed(alternative, point, allow_prefix=True), "DEFAULT"
        )
    result.update(
        paired=paired, changed=alternative["action"] != actual["action"] if paired else None
    )
    if (
        not measurable
        or window["recorded_fills"] != [point.decision]
        or window["protection_warning"]
    ):
        return result
    with_latest = _prefix(ctx, i, end, "candidate", candidate)
    control = _prefix(ctx, i, end, "baseline", baseline)
    result["end_equity"] = {
        role: path["terminal"]["equity"] if path["terminal"] else None
        for role, path in (("with_latest", with_latest), ("always_turn", control))
    }
    net = D(window["turn_minus_exit"])
    current = int(actual["action"] == "TURN")
    result["versus_always_turn"] = _net(
        with_latest, control, window["known_at"], net * (current - 1)
    )
    if paired or default:
        result["end_equity"]["without_latest"] = (
            other["terminal"]["equity"] if other["terminal"] else None
        )
        effect = _net(
            with_latest,
            other,
            window["known_at"],
            net * (current - int(default or alternative["action"] == "TURN")),
        )
        if default:
            result["versus_default"] = effect
        else:
            result.update(
                knowledge_net=effect, improved=D(effect) > 0 if effect is not None else None
            )
    return result


def replay(ctx, measure, prediction, seconds, *, expected_trace, expected_paths):
    """Verify a bound diagnostic session. Never add a path label to the training set."""
    with localcontext(Context(prec=28)):
        points = ctx["points"]
        indices = {p.decision: i for i, p in enumerate(points)}
        binding = ctx["binding"]
        require(
            len(indices) == len(points) == len(measure["rows"])
            and binding["session"] == measure["session"] == prediction["session"]
            and binding["native"] == measure["instrument"] == prediction["instrument"]
            and binding["currency"] == measure["currency"] == prediction["currency"]
            and measure["registration"] == prediction["registration"]
            and measure["registration"]["session"] == binding["session"]
            and measure["registration"]["disposition"] == "DIAGNOSTIC_ONLY",
            "SCOPE",
        )
        times = [p.book_time for p in points]
        common = [r for r in measure["rows"] if r["cohort"] == "COMMON_EXIT"]
        targets = [t for t in measure["targets"] if t["horizon_seconds"] == seconds]
        packets = prediction["packets"]
        trace = loop.replay(packets, common, targets, seconds)
        require(digest(trace) == expected_trace, "TRACE")
        changes = {
            p["decision"]: withdrawal(trace, p, r["stamp"])
            for p, r in zip(packets, common, strict=True)
        }
        signals = {k: v["with_latest"] for k, v in changes.items()}
        require(digest(signals) == digest(ctx["signals"]), "SIGNALS")
        ctx = dict(ctx, signals=signals)
        arms = {role: paths.run(ctx, role) for role in ("original", "baseline", "candidate")}
        require({role: digest(a) for role, a in arms.items()} == expected_paths, "PATHS")
        cases = []
        for i, (p, r) in enumerate(zip(points, measure["rows"], strict=True)):
            require(p.decision == r["decision"] and p.switched == (r["role"] == "EXIT"), "ORDER")
            if not p.switched:
                continue
            window = prices.window(points, times, i, seconds)
            require(digest(window) == digest(r["windows"][str(seconds)]), "WINDOW")
            change = changes.get(p.decision)
            effect = (
                _effect(ctx, i, indices, window, change, arms["candidate"], arms["baseline"])
                if change
                else None
            )
            if effect and effect["paired"]:
                isolated = trace["rows"][p.decision]["change"]
                require(
                    isolated["paired"]
                    and isolated["choice_changed"] is effect["changed"]
                    and (
                        effect["knowledge_net"] is None
                        or D(effect["knowledge_net"]) == D(isolated["net_effect"])
                    ),
                    "COUNTERFACTUAL",
                )
            event = _at(arms["candidate"], i)
            cases.append(
                dict(
                    decision=p.decision,
                    index=i,
                    cohort=r["cohort"],
                    episode=p.episode,
                    market=ctx["markets"][i],
                    cursor=event.get("cursor"),
                    actions={role: _at(path, i)["action"] for role, path in arms.items()},
                    window=window["status"],
                    end=window.get("end"),
                    known=window.get("known_at"),
                    turn_minus_close=window.get("turn_minus_exit"),
                    withdrawal=change,
                    effect=effect,
                    isolated=trace["rows"][p.decision]["change"] if change else None,
                )
            )
        require(sum(c["withdrawal"] is not None for c in cases) == len(changes), "COVERAGE")
        reached = [c["effect"] for c in cases if c["effect"] and c["effect"]["reached"]]
        fresh = [
            c["effect"]
            for c in cases
            if c["withdrawal"] and c["withdrawal"]["first_use"] and c["effect"]["reached"]
        ]
        return sealed(
            dict(
                binding=binding,
                revision=measure["revision"],
                seconds=seconds,
                paths=expected_paths,
                trace=expected_trace,
                observations=len(points),
                cases=cases,
                windows=dict(Counter(c["window"] for c in cases if c["withdrawal"])),
                receipts=len(trace["uses"]),
                first_reads=sum(bool(u["first_read"]) for u in trace["uses"].values()),
                reached=len(reached),
                first_use_reached=len(fresh),
                first_use_paired=sum(e["paired"] for e in fresh),
                first_use_changed_measured=sum(
                    e["changed"] is True and e["knowledge_net"] is not None for e in fresh
                ),
                paired=sum(e["paired"] for e in reached),
                changed=sum(e["changed"] is True for e in reached),
                measured=sum(e["knowledge_net"] is not None for e in reached),
                authority="NONE",
                training_allowed=False,
                productive_apply_authorized=False,
            )
        )
