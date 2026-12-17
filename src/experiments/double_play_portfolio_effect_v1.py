"""Step 38. Separate overlap, portfolio attribution and research feedback."""

from decimal import Decimal as D
from itertools import combinations
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments.double_play_portfolio_v1 import paired_series, number, digest, sealed, require


def overlaps(sessions):
    """Window timestamps never imply execution, marks or common custody."""
    result = []
    require(len({s["session"] for s in sessions}) == len(sessions), "SESSION")
    for a, b in combinations(sessions, 2):
        if a["run"] != b["run"]:
            continue

        def common(left, right):
            if not left or not right:
                return None
            return str(
                max(
                    D(0),
                    min(D(str(left[-1])), D(str(right[-1])))
                    - max(D(str(left[0])), D(str(right[0]))),
                )
            )

        x, y = a["samples"], b["samples"]
        result.append(
            dict(
                left=a["session"],
                right=b["session"],
                window_seconds=common(a["window"], b["window"]),
                observed_span_seconds=common([r["known"] for r in x], [r["known"] for r in y]),
                equal_marks=len({r["mark_time"] for r in x} & {r["mark_time"] for r in y}),
                equal_read_times=len({r["known"] for r in x} & {r["known"] for r in y}),
                common_account_proven=False,
                combined_net=None,
            )
        )
    return result


def describe(rows, initial):
    require(initial > 0 and rows, "ACCOUNT")
    peak = last = initial
    previous = 0
    worst = D(0)
    worst_step = D(0)
    phases = {}
    for r in rows:
        require(previous < r["known"] and r["mark_time"] <= r["known"], "CLOCK")
        v = number(r["equity"])
        peak = max(peak, v)
        dd = (peak - v) / peak
        if "drawdown" in r:
            require(dd == number(r["drawdown"]), "DRAWDOWN")
        delta = v - last
        worst = max(worst, dd)
        worst_step = min(worst_step, delta)
        group = phases.setdefault(
            r["market"], dict(count=0, worst_drawdown="0", lowest_equity=str(v))
        )
        group.update(
            count=group["count"] + 1,
            worst_drawdown=str(max(dd, D(group["worst_drawdown"]))),
            lowest_equity=str(min(v, D(group["lowest_equity"]))),
        )
        previous, last = r["known"], v
    return dict(
        observed=len(rows),
        last_change=str(last - initial),
        worst_step=str(worst_step),
        drawdown=str(worst),
        phases=phases,
    )


def feedback_report(evidence, *, trusted, known):
    """Route missing proof as a local diagnostic through the existing step 21 reader."""
    require(digest(evidence["body"]) == evidence["sha256"] == trusted, "SOURCE")
    e = evidence["body"]
    require(
        e["portfolio"]["combined"] is None
        and e["portfolio"]["missing"]
        and e["registered_pairs"] == 0
        and all(m["economic_status"] == "BLOCKED" for m in e["mechanisms"])
        and e["mechanisms"]
        and all(m["receipt"] for m in e["mechanisms"])
        and known > max(s["terminal"] for s in e["sessions"]),
        "NOT_BLOCKED",
    )
    review = sealed(
        dict(
            source=trusted,
            status="INSUFFICIENT_EVIDENCE",
            economic="BLOCKED",
            missing=e["portfolio"]["missing"],
            independent_confirmation=None,
            combination=None,
            search="NOT_RUN_NO_COMMON_BASELINE",
            authority="NONE",
        )
    )
    index = {}
    routes = []
    for purpose in ("MISSING", "PORTFOLIO", "SEARCH_DECISION"):
        result = feedback.intake(
            index,
            trusted,
            purpose,
            review["sha256"],
            known,
            known,
            "NO_SYNCHRONIZED_COMPLETE_PORTFOLIO",
            "WAIT_FOR_NEW_EVIDENCE",
        )
        event = result["event"]
        receipt, fresh = feedback.receive(
            index, event, trusted=digest(event), binding=event["binding"], cutoff=known
        )
        require(not fresh and receipt == result["receipt"], "RETRY")
        routes.append(result)
    return dict(
        review=review,
        readbacks=routes,
        meta=routes[-1]["receipt"],
        training_allowed=False,
        productive_apply_authorized=False,
    )


def paired_trial(plan, ledger, *, trusted_plan, trusted_ledger):
    """A two-component plan makes each leave-one-out arm a measured singleton."""
    require(
        len(plan["allocation"]) == 2
        and all(plan[k] for k in ("phase", "profile", "session", "trial", "hypothesis"))
        and plan["issued"] <= plan["phase_known"] <= plan["start"]
        and ledger["session"] == plan["session"]
        and ledger["complete"] is True
        and ledger["profile"] == plan["profile"]
        and ledger["closed_at"] == plan["start"] + (plan["count"] - 1) * plan["stride"],
        "SESSION",
    )
    base = paired_series(plan, ledger, trusted_plan=trusted_plan, trusted_ledger=trusted_ledger)
    keys = sorted(plan["allocation"])
    summary = {}
    for arm in ["all", *keys]:
        gross = fees = impact = funding = last = worst = D(0)
        running = {k: D(0) for k in keys}
        minimum_free = minimum_loss = None
        peak_depth = peak_utilization = D(0)
        collisions = []
        for frame, point in zip(ledger["frames"], base["body"]["series"], strict=True):
            branch = frame["arms"][arm]
            for member in branch["members"].values():
                # Signed costs per interval. Execution impact is measured against gross marks.
                gross += number(member["mark_gross"])
                fees += number(member["fees"])
                impact += number(member["execution_cost"])
                funding += number(member["funding_paid"])
                running[member["id"]] += (
                    number(member["mark_gross"])
                    - number(member["fees"])
                    - number(member["execution_cost"])
                    - number(member["funding_paid"])
                )
                require(running[member["id"]] == number(member["cumulative_net"]), "MEMBER_NET")
                require(
                    number(member["fees"]) >= 0
                    and member["finalized"] is True
                    and (
                        frame["time"] != ledger["closed_at"]
                        or (number(member["held"]) == 0 and member["flat_reconciled"] is True)
                    ),
                    "COST_OR_CUSTODY",
                )
            net = number(branch["equity"]) - number(plan["initial"])
            require(net == gross - fees - impact - funding, "COST_BRIDGE")
            worst = min(worst, net - last)
            last = net
            rec = point["arms"][arm]
            free, loss = number(rec["free"]), number(rec["risk_left"])
            minimum_free = free if minimum_free is None else min(minimum_free, free)
            minimum_loss = loss if minimum_loss is None else min(minimum_loss, loss)
            peak_utilization = max(peak_utilization, number(rec["utilization"]))
            for resource, left in rec["depth_left"].items():
                peak_depth = max(peak_depth, 1 - number(left) / number(frame["depth"][resource]))
                if number(left) < 0:
                    collisions.append([frame["time"], resource])
        summary[arm] = dict(
            gross=str(gross),
            fees=str(fees),
            execution_cost=str(impact),
            funding_paid=str(funding),
            net=str(last),
            worst_step=str(worst),
            minimum_free=str(minimum_free),
            minimum_loss_left=str(minimum_loss),
            peak_depth=str(peak_depth),
            peak_utilization=str(peak_utilization),
            collisions=collisions,
            feasible=not collisions and min(minimum_free, minimum_loss) >= 0,
        )
    return dict(paired=base, arms=summary, feasible=all(v["feasible"] for v in summary.values()))


def evaluate(protocol, trials, *, trusted_protocol, trusted_trials):
    """Evaluate every registered attempt. No parameter selection or promotion."""
    require(
        digest(protocol) == trusted_protocol
        and digest(trials) == trusted_trials
        and protocol["authority"] == "NONE"
        and protocol["single_receipts"]
        and len(set(protocol["phases"])) == len(protocol["phases"]) >= 2
        and set(protocol["plans"]) == set(trials)
        and trials
        and protocol["parameters"]
        and protocol["attempts"] == len(trials),
        "PROTOCOL",
    )
    seen = set()
    for k, item in protocol["single_receipts"].items():
        require(
            item["component"] == k
            and item["source"]
            and item["source"] not in seen
            and 0 < item["known"] < protocol["issued"]
            and item["profile"] == protocol["profile"],
            "PRIOR",
        )
        seen.add(item["source"])
    periods = []
    results = {}
    for name, pin in protocol["plans"].items():
        plan, ledger = trials[name]["plan"], trials[name]["ledger"]
        require(
            name == plan["trial"]
            and 0 < protocol["issued"] <= plan["issued"]
            and plan["hypothesis"] == protocol["hypothesis"]
            and plan["profile"] == protocol["profile"]
            and plan["pool"] == protocol["pool"]
            and plan["currency"] == protocol["currency"]
            and plan["allocation"] == protocol["allocation"]
            and plan["loss_limit"] == protocol["loss_limit"]
            and plan["stride"] == protocol["stride"]
            and plan["count"] == protocol["count"]
            and plan["parameters"] == protocol["parameters"]
            and set(protocol["single_receipts"]) == set(plan["allocation"])
            and plan["phase"] in protocol["phases"],
            "VARIANT",
        )
        ids = [plan["session"], plan["data"], ledger["independent_receipt"]]
        for frame in ledger["frames"]:
            for arm in frame["arms"].values():
                ids.append(arm["receipt"])
                ids.extend(m["receipt"] for m in arm["members"].values())
        require(all(ids) and len(ids) == len(set(ids)) and not seen.intersection(ids), "REUSE")
        seen.update(ids)
        periods.append((plan["start"], ledger["closed_at"]))
        results[name] = paired_trial(plan, ledger, trusted_plan=pin, trusted_ledger=digest(ledger))
    periods.sort()
    require(
        all(b < c for (_, b), (c, _) in zip(periods, periods[1:]))
        and {t["plan"]["phase"] for t in trials.values()} == set(protocol["phases"]),
        "PHASES",
    )
    edge = []
    require(set(protocol["parameters"]) == set(protocol["bounds"]), "BOUNDS")
    for k, v in protocol["parameters"].items():
        low, high = map(number, protocol["bounds"][k])
        require(low <= number(v) <= high, "RANGE")
        if number(v) in (low, high):
            edge.append(k)
    return sealed(
        dict(
            protocol=trusted_protocol,
            trials=trusted_trials,
            attempts=len(trials),
            results=results,
            edge_parameters=edge,
            status="DIAGNOSTIC_ONLY"
            if not edge and all(r["feasible"] for r in results.values())
            else "BLOCKED",
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )
