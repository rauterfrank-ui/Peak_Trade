"""Fixed cohort evaluated on witnessed paired Paper paths. No execution or promotion."""

from fractions import Fraction as Q
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments import double_play_training_evidence_v1 as training
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.experiments.double_play_online_learning_v1 import METHODS

require = training.require


def closed_at(ctx):
    endings = [
        v["body"]["decision"]
        for v in ctx["captures"].values()
        if v["body"]["choices"]["candidate"] == "CLOSE"
    ]
    require(len(endings) <= 1, "CLOSE_PATH")
    return endings[0] if endings else None


def receipt(ctx, key):
    packet = ctx["captures"].get(key) or ctx["continuations"][key]
    return packet["body"]


def capture(p, ctx, event):
    frozen = receipt(ctx, event["decision"])
    cohort = p["learning"]
    # On a cold review only the witnessed prefix up to this EXIT is admissible.
    prefix = ctx["tape"]["body"]["events"] if "tape" in ctx else ctx.get("prefix")
    prediction = training.forecast(
        cohort["models"], event, ctx["regime"], frozen["captured_ns"], prefix=prefix
    )
    prior = cohort.get("predecessor")
    if prior:
        method = prior["by_regime"][ctx["regime"]]
        prediction["selected"] = None
        if method and prediction["status"] == "FROZEN":
            require(
                prior["models"] == prediction["models"]
                and prior["known_ns"] < prediction["prediction"]["at_ns"],
                "LINEAGE",
            )
            prediction["selected"] = dict(
                method=method,
                version=(
                    prediction["prediction"]["version"]
                    if method in METHODS
                    else prediction["prediction"]["context"]["version"]
                ),
                predecessor=prior["selection"],
                expected_net_quote=prediction["expected_net_quote"][method],
                choice=prediction["choices"][method],
                authority="NONE",
            )
    return prediction


def proposal(study, head, at, result):
    body = result["body"]
    return dict(
        study=study,
        head=head,
        known_ns=at,
        selection=result["sha256"],
        status=body["status"],
        models=body["models"],
        authority="NONE",
        by_regime={k: v["winner"] for k, v in body.get("by_regime", {}).items()},
    )


def _follow(actions):
    """Each method must describe ONE continuously matched account."""
    path = []
    for action in actions:
        if path and path[-1] in ("CLOSE", "PAUSED"):
            path.append("PAUSED")
        elif action in ("TURN", "CLOSE"):
            path.append(action)
        else:
            return None
    return path


def score(p, ctx):
    """Reconstruct every witnessed exit. Outcomes never cross account paths."""
    report = ctx["report"]
    r = report["body"]
    tape = ctx["tape"]["body"]["events"]
    events = [e for e in tape if e["kind"] == "EXIT"]
    row = dict(
        report=report["sha256"],
        session=r["session"],
        regime=ctx["regime"],
        models=p["learning"]["models"]["sha256"],
    )
    keys = [e["decision"] for e in events]
    require(
        len(keys) == len(set(keys))
        and set(keys) == set(ctx["captures"]) | set(ctx.get("continuations", {})),
        "EXIT_CHAIN",
    )
    coverage = r.get("execution_coverage") or {}
    path = {arm: [] for arm in ("candidate", "baseline")}
    forecasts = []
    missing = []
    for e in events:
        k = e["decision"]
        capture_row = receipt(ctx, k)
        f = capture(p, ctx, e)
        require(f == ctx["predictions"][k], "PREDICTION")
        forecasts.append(f)
        if f["status"] != "FROZEN":
            missing.append(dict(decision=k, side=f.get("side"), reason=f["status"]))
        for arm in path:
            path[arm].append(capture_row["choices"][arm])
    row.update(
        exit_count=len(events),
        common=coverage.get("reached", 0),
        filled=coverage.get("filled", 0),
        changed=coverage.get("changed", False),
        paths=path,
        missing=missing,
        decisions=keys,
        sides=[f["side"] for f in forecasts],
        forecast=digest(forecasts[0] if len(events) == 1 else forecasts),
    )
    primary = r.get("primary")
    if (
        not events
        or not primary
        or primary["status"] != "MEASURED"
        or not r.get("costs")
        or not row["changed"]
        or row["filled"] != row["common"]
        or not row["common"]
    ):
        return dict(row, status="UNMEASURED")
    require(primary["decision"] in keys, "PRIMARY")
    i = keys.index(primary["decision"])
    require(
        path["baseline"] == ["TURN"] * len(events)
        and path["candidate"] == ["TURN"] * i + ["CLOSE"] + ["PAUSED"] * (len(events) - i - 1)
        and row["common"] == i + 1,
        "PATH_COMPARISON",
    )
    arms = r["costs"]["arms"]
    values = {"TURN": arms["baseline"]["net"], "CLOSE": arms["candidate"]["net"]}
    actual = Q(primary["turn_minus_close"])
    observations = {}
    for name in p["learning"]["models"]["body"]["methods"]:
        actions = _follow([f.get("choices", {}).get(name) for f in forecasts])
        match = next((k for k, v in path.items() if v == actions), None)
        if match is None:
            observations[name] = dict(path=actions, choice=None, terminal_net=None)
            continue
        action = "TURN" if match == "baseline" else "CLOSE"
        quoted = Q(forecasts[i]["expected_net_quote"][name])
        observations[name] = dict(
            choice=action,
            path=actions,
            absolute_error=str(abs(quoted - actual)),
            primary_net_vs_close=str(actual if action == "TURN" else 0),
            terminal_net=values[action],
        )
    complete = all(item["terminal_net"] is not None for item in observations.values())
    return dict(
        row,
        status="PAIRED" if complete else "UNMATCHED_PATH",
        observations=observations,
        accounts=values,
        selected=forecasts[i].get("selected"),
        primary=primary["turn_minus_close"],
    )


def history(db, key):
    from src.experiments import double_play_study_store_v1 as store

    rows = []
    for item in store.checkpoint_records(db, key):
        if "peer" in item and "record" in item:
            rows.append(item["record"]["comparison"])
    return rows


def _mean(values):
    return sum(values, Q()) / len(values)


def _stable(xs, floor):
    mid = len(xs) // 2
    return mid > 0 and min(_mean(xs[:mid]), _mean(xs[mid:])) > floor


def _contest(xs, ys, alpha, design, floor):
    # Conditional sign test on disagreements. Equal decisions contribute zero
    # to both chronological means. The stopping window never depends on them.
    diff = [a - b for a, b in zip(xs, ys, strict=True)]
    n = sum(d != 0 for d in diff)
    wins = sum(d > 0 for d in diff)
    prob = criteria._tail(n, wins, Q(1, 2))
    critical = criteria._critical(n, alpha) if n else 1
    power = criteria._tail(n, critical, Q(design["alternative"]))
    return dict(
        disagreements=n,
        wins=wins,
        p_value=criteria._ratio(prob),
        power=criteria._ratio(power),
        mean_difference=str(_mean(diff)),
        passed=prob <= alpha and power >= Q(design["power"]) and _stable(diff, floor),
    )


def comparison_alpha(request, count):
    """One shared family correction for prospective planning and the final look."""
    design = request["design"]
    return Q(design["alpha"]) / (
        design["budget"]
        * design["variants"]
        * len(request["regimes"])
        * count
        * (count + 3 * len(criteria.economics.AXES))
    )


def _rank(regime, rows, methods, request, candidates):
    test = methods["uncertainty_method"]
    design = request["design"]
    # One additional pre-reserved family share. Each method faces all others,
    # always TURN, and simultaneous stress/tail bounds for both economic axes.
    alpha = comparison_alpha(request, len(candidates))
    policy = dict(test["economics"], alpha=str(alpha))
    extra = Q(methods["cost_stress"]["extra"])
    floor = Q(request["floor"])
    terminal = {k: [Q(r["observations"][k]["terminal_net"]) for r in rows] for k in candidates}
    control = terminal["always_turn"] = [Q(r["accounts"]["TURN"]) for r in rows]
    metrics = {}
    winners = []
    for k in candidates:
        xs = terminal[k]
        values = [
            dict(candidate=x - extra, delta=x - y - extra) for x, y in zip(xs, control, strict=True)
        ]
        require(
            all(v[a] >= -Q(axis["bound"]) for v in values for a, axis in policy["axes"].items()),
            "BOUND",
        )
        economic = criteria.economics.evaluate(policy, {regime: values})
        contests = {
            other: _contest(xs, ys, alpha, design, floor)
            for other, ys in terminal.items()
            if other != k
        }
        details = [r["observations"][k] for r in rows]
        metrics[k] = dict(
            comparisons=contests,
            economics=economic,
            mean_absolute_error=str(_mean([Q(v["absolute_error"]) for v in details])),
            primary_total_vs_close=str(sum(Q(v["primary_net_vs_close"]) for v in details)),
            turns=sum(v["choice"] == "TURN" for v in details),
            mean_net=str(_mean(xs)),
            worst_net=str(min(xs)),
        )
        if (
            policy["loss_support"]
            and not economic["failures"]
            and all(v["passed"] for v in contests.values())
            and _stable([v["candidate"] for v in values], 0)
            and _stable([v["delta"] for v in values], floor)
            and min(v["delta"] + extra for v in values) >= -Q(request["max_loss"])
        ):
            winners.append(k)
    return dict(
        blocks=len(rows),
        alpha=str(alpha),
        metrics=metrics,
        winner=winners[0] if len(winners) == 1 else None,
    )


def select(plan, result, rows, models, authenticated):
    native = result["body"]
    p = plan["body"]
    request = p["request"]
    status = native["next_step"]
    evidence = dict(
        panel=result["sha256"],
        models=models["sha256"],
        scores=digest(rows),
        blocks=len(rows),
        authority="NONE",
        productive_apply_authorized=False,
    )
    if status != "REQUIRE_INDEPENDENT_ADJUDICATION" or not authenticated:
        return sealed(dict(evidence, status="HOLD", native=status))
    require(
        len(rows) == len(request["windows"]) == len(native["observations"])
        and len({r["session"] for r in rows}) == len(rows),
        "SIZE",
    )
    candidates = tuple(models["body"].get("methods", METHODS))
    require(candidates in (METHODS, METHODS + training.attention.METHODS), "METHODS")
    groups = {k: [] for k in request["regimes"]}
    for item, row in zip(native["observations"], rows, strict=True):
        obs = item["body"]
        require(
            row["models"] == models["sha256"]
            and all(row[k] == obs[k] for k in ("regime", "session", "report")),
            "JOIN",
        )
        if row["status"] != "PAIRED":
            return sealed(dict(evidence, status="HOLD", native=row["status"]))
        require(
            set(row["observations"]) == set(candidates)
            and row["accounts"]
            == dict(
                TURN=obs["accounts"]["arms"]["baseline"]["net"],
                CLOSE=obs["accounts"]["arms"]["candidate"]["net"],
            )
            and all(
                row["observations"][k]["terminal_net"]
                == row["accounts"][row["observations"][k]["choice"]]
                for k in candidates
            ),
            "ACCOUNT",
        )
        groups[row["regime"]].append(row)
    require(all(groups.values()), "REGIMES")
    by_regime = {
        k: _rank(k, values, p["methods"], request, candidates) for k, values in groups.items()
    }
    return sealed(
        dict(
            evidence,
            status="RESEARCH_PROPOSAL" if any(v["winner"] for v in by_regime.values()) else "HOLD",
            by_regime=by_regime,
        )
    )
