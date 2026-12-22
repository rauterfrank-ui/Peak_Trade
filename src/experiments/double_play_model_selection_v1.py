"""Fixed cohort evaluated on witnessed paired Paper paths. No execution or promotion."""

from fractions import Fraction as Q
import json
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments import double_play_training_evidence_v1 as training
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.experiments.double_play_online_learning_v1 import METHODS

require = training.require


def capture(p, ctx, event):
    receipt = ctx["captures"][event["decision"]]["body"]
    cohort = p["learning"]
    # On a cold review only the witnessed prefix up to this EXIT is admissible.
    prefix = ctx["tape"]["body"]["events"] if "tape" in ctx else ctx.get("prefix")
    prediction = training.forecast(
        cohort["models"], event, ctx["regime"], receipt["captured_ns"], prefix=prefix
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


def score(p, ctx):
    """Only transport an observed strategy payoff when its entire path matches.
    Multiple exits can diverge after the first choice. Never splice those paths.
    """
    report = ctx["report"]
    r = report["body"]
    events = [e for e in ctx["tape"]["body"]["events"] if e["kind"] == "EXIT"]
    row = dict(
        report=report["sha256"],
        session=r["session"],
        regime=ctx["regime"],
        models=p["learning"]["models"]["sha256"],
    )
    if len(events) != 1:
        return dict(row, status="UNMATCHED_PATH")
    event = events[0]
    key = event["decision"]
    forecasts = capture(p, ctx, event)
    require(forecasts == ctx["predictions"][key], "PREDICTION")
    primary = r["primary"]
    choices = ctx["captures"][key]["body"]["choices"]
    if (
        forecasts["status"] != "FROZEN"
        or not primary
        or primary["status"] != "MEASURED"
        or primary["decision"] != key
        or choices["candidate"] != "CLOSE"
        or choices["baseline"] != "TURN"
        or not r["costs"]
        or r["execution_coverage"] != dict(reached=1, filled=1, changed=True)
    ):
        return dict(row, status="UNMEASURED")
    arms = r["costs"]["arms"]
    values = {"TURN": arms["baseline"]["net"], "CLOSE": arms["candidate"]["net"]}
    actual = Q(primary["turn_minus_close"])
    observations = {}
    for name in p["learning"]["models"]["body"]["methods"]:
        action = forecasts["choices"][name]
        quoted = Q(forecasts["expected_net_quote"][name])
        observations[name] = dict(
            choice=action,
            absolute_error=str(abs(quoted - actual)),
            primary_net_vs_close=str(actual if action == "TURN" else 0),
            terminal_net=values[action],
        )
    return dict(
        row,
        status="PAIRED",
        observations=observations,
        accounts=values,
        selected=forecasts.get("selected"),
        forecast=digest(forecasts),
        primary=primary["turn_minus_close"],
    )


def history(db, key):
    # The store owner has checked the complete journal hash chain at resume.
    rows = []
    for (raw,) in db.execute("SELECT payload FROM study_v1 WHERE study=? ORDER BY seq", (key,)):
        item = json.loads(raw)["record"]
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


def _rank(regime, rows, methods, request, candidates):
    test = methods["uncertainty_method"]
    design = request["design"]
    # One additional pre-reserved family share. Each method faces all others,
    # always TURN, and simultaneous stress/tail bounds for both economic axes.
    alpha = Q(design["alpha"]) / (
        design["budget"]
        * design["variants"]
        * len(request["regimes"])
        * len(candidates)
        * (len(candidates) + 3 * len(criteria.economics.AXES))
    )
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
