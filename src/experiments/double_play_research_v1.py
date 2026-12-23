"""Offline planning and diagnosis for a sealed REOPEN study.

No data supplier, issuer, admission, trading or configuration interface. A new
experiment always requires its own program, partitions and external mandate.
"""

from collections import Counter
from decimal import Decimal, localcontext
from fractions import Fraction as Q
from functools import lru_cache

from src.experiments import double_play_study_coverage_v1 as evidence
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments import double_play_model_selection_v1 as selection
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed

LIMITS = dict(
    authority="NONE",
    registration_allowed=False,
    productive_apply_authorized=False,
    training_allowed=False,
)
VERSION = "double_play_research.v1"


def _check(ok, code):
    if not ok:
        raise ValueError("RESEARCH_" + code)


def _feasibility(plan, models):
    p = read(plan, plan["sha256"])
    r = p["request"]
    test = p["methods"]["uncertainty_method"]
    policy = test["economics"]
    regimes = r["regimes"]
    levels = {"accounts": Q(policy["alpha"])}
    methods = ()
    if models:
        cohort = read(models, models["sha256"])
        methods = tuple(cohort["methods"])
        _check(
            methods
            in (selection.METHODS, selection.METHODS + selection.training.attention.METHODS),
            "METHODS",
        )
        levels["selection"] = selection.comparison_alpha(r, len(methods))
    requirements = {
        group: dict(
            alpha=str(level),
            axes={key: _limits(axis, level) for key, axis in policy["axes"].items()},
        )
        for group, level in levels.items()
    }
    counts = [
        v
        for family in requirements.values()
        for axis in family["axes"].values()
        for v in axis.values()
    ]
    per_phase = None if None in counts else max(counts)
    needed = per_phase * len(regimes) if per_phase is not None else None
    issues = []
    if not policy["loss_support"]:
        issues.append("LOSS_SUPPORT")
    if needed is None:
        issues.append("UNRESOLVED_GRID")
    else:
        if needed > r["design"]["capacity"]:
            issues.append("CAPACITY")
        if needed > len(r["windows"]):
            issues.append("WINDOWS")
    return dict(
        plan=plan["sha256"],
        levels=requirements,
        limits=policy["axes"],
        per_regime=per_phase,
        minimum_blocks=needed,
        planned=len(r["windows"]),
        capacity=r["design"]["capacity"],
        regimes=regimes,
        methods=list(methods),
        blockers=issues,
    )


@lru_cache(maxsize=1024)
def _zero_count(ticks, alpha):
    """Invert the same outward-rounded zero-event bound as extremes.upper.

    The permitted probability is an integer multiple of 1/GRID. Use logs
    only to locate the adjacent integers. Check both endpoints separately.
    No unbounded big-integer powers when an external limit is microscopic.
    """
    if ticks <= 0:
        return None
    grid = criteria.economics.GRID
    if ticks >= grid:
        return 1
    with localcontext() as ctx:
        ctx.prec = 84
        a = Decimal(alpha.numerator) / Decimal(alpha.denominator)
        b = Decimal(grid - ticks) / Decimal(grid)
        n = max(1, int(a.ln() / b.ln()))

        def passes(k):
            if k <= 16384:
                return (grid - ticks) ** k * alpha.denominator <= grid**k * alpha.numerator
            value = b**k
            # At the numerical resolution boundary do not declare feasibility.
            return value.next_plus() < a.next_minus()

        if not passes(n):
            n += 1
        if not passes(n) or (n > 1 and passes(n - 1)):
            return None
        return n


def _limits(axis, alpha):
    grid = criteria.economics.GRID
    cap, gain, floor = map(Q, (axis["bound"], axis["gain"], axis["floor"]))
    # The lower expectation test is strict. Exact equality is insufficient.
    net = grid * (gain - floor) / (gain + cap)
    return dict(
        probability=_zero_count(int(grid * Q(axis["probability_limit"])), alpha),
        contribution=_zero_count(int(grid * Q(axis["contribution_limit"]) / cap), alpha),
        expectation=_zero_count((net.numerator - 1) // net.denominator, alpha),
    )


def _allocation(design, r):
    # The sign test is conditional on differing account outcomes, not on all ticks.
    contrast = None
    if "selection" in design["levels"]:
        try:
            contrast, _ = criteria._design(
                Q(design["levels"]["selection"]["alpha"]),
                Q(r["design"]["alternative"]),
                Q(r["design"]["power"]),
                design["capacity"],
            )
        except ValueError as exc:
            if str(exc) != "CRITERIA_INSUFFICIENT_CAPACITY":
                raise
            design["blockers"].append("POWER")
    count = design["per_regime"]
    if count is not None and contrast is not None:
        count = max(count, contrast)
    minimum = count * len(r["regimes"]) if count is not None else None
    if (
        minimum is not None
        and minimum > design["capacity"]
        and "CAPACITY" not in design["blockers"]
    ):
        design["blockers"].append("CAPACITY")
    if minimum is not None and minimum > design["planned"] and "WINDOWS" not in design["blockers"]:
        design["blockers"].append("WINDOWS")
    return dict(
        blocks={phase: count for phase in r["regimes"]},
        total=minimum,
        shadow_paper_pairs=minimum,
        minimum_disagreements_per_comparison=contrast,
        additional_blocks=None if minimum is None else max(0, minimum - design["planned"]),
        additional_capacity=None if minimum is None else max(0, minimum - design["capacity"]),
        fixed_design=True,
        best_case_only=True,
        extend_current=False,
    )


def _needs(models):
    if not models:
        return {}
    cohort = read(models, models["sha256"])
    sequence = cohort.get("sequence")
    sides = {}
    for side in ("LONG", "SHORT"):
        version = cohort["versions"].get(side)
        context = (sequence or {}).get(side)
        learned = read(version, version["sha256"]) if version else {}
        labels = learned.get("count", 0)
        history = read(context, context["sha256"]) if context else {}
        missing = []
        if not labels:
            missing.append("BOOKED_TURN")
        if sequence is not None:
            if not history.get("count"):
                missing.append("SEQUENCE_LABEL")
            if not history.get("auxiliary"):
                missing.append("NEXT_QUOTE")
        sides[side] = dict(
            labels=labels,
            tuning=learned.get("tuning", {}).get("status", "INSUFFICIENT_SESSIONS"),
            sequence_labels=history.get("count", 0),
            auxiliary=history.get("auxiliary", 0),
            missing=missing,
        )
    return dict(
        sides=sides,
        excluded=dict(Counter(x[-1] for x in cohort.get("excluded", []))),
        runs=len(cohort["runs"]),
        training=cohort["training"],
        models=models["sha256"],
    )


def preflight(plan, program):
    """Call only after study_control._setup has replayed the signed cohort."""
    models = program.get("learning", {}).get("models")
    design = _feasibility(plan, models)
    allocation = _allocation(design, plan["body"]["request"])
    needs = _needs(models)
    if needs and any(v["missing"] for v in needs["sides"].values()):
        design["blockers"].append("SIDE_HISTORY")
    purpose = program.get("purpose", "ECONOMIC")
    _check(purpose in ("ECONOMIC", "DIAGNOSTIC"), "PURPOSE")
    return sealed(
        dict(
            schema=VERSION,
            purpose=purpose,
            study=digest(program),
            decision="DIAGNOSTIC_ONLY"
            if purpose == "DIAGNOSTIC"
            else "REPLAN"
            if design["blockers"]
            else "ELIGIBLE_FOR_REVIEW",
            design=design,
            allocation=allocation,
            needs=needs,
            **LIMITS,
        )
    )


def _outcomes(plan, result, rows, models, *, primary=None):
    """Report all scheduled opportunities, including absences. Never impute P&L."""
    p = plan["body"]
    native = read(result, result["sha256"])
    items = native["observations"]
    if models:
        _check(len(items) == len(rows), "INCOMPLETE_HISTORY")
    methods = models["body"]["methods"] if models else ()
    totals = Counter()
    phases = Counter()
    exposures = Counter()
    paired = Counter()
    missing = Counter()
    accounts = []
    scores = {name: [] for name in methods}
    identities = []
    for i, packet in enumerate(items):
        obs = read(packet, packet["sha256"])
        _check(obs["index"] == i and obs["plan"] == plan["sha256"], "OBSERVATION")
        phase = obs["regime"]
        phases[phase] += 1
        cov = obs["coverage"]
        if cov:
            totals["reached"] += cov["reached"]
            totals["filled"] += cov["filled"]
            totals["changed"] += int(cov["changed"])
        if obs["accounts"] and obs["net"] is not None:
            arms = obs["accounts"]["arms"]
            c, b = arms["candidate"], arms["baseline"]
            raw, fee, funding = (
                Q(c[k]) - Q(b[k]) for k in ("before_fees_and_funding", "fees", "funding")
            )
            delta = Q(c["net"]) - Q(b["net"])
            _check(raw - fee + funding == delta == Q(obs["net"]), "BALANCE")
            accounts.append(
                dict(net=delta, gross=raw, fees=fee, funding=funding, candidate=Q(c["net"]))
            )
        if not models:
            continue
        row = rows[i]
        _check(
            row["models"] == models["sha256"]
            and all(row[k] == obs[k] for k in ("session", "report", "regime")),
            "JOIN",
        )
        totals["exits"] += row["exit_count"]
        totals[row["status"]] += 1
        for issue in row["missing"]:
            missing[(issue["side"], issue["reason"])] += 1
        _check(len(row["sides"]) == row["exit_count"], "EXIT_COUNT")
        for side in row["sides"]:
            exposures[(phase, side)] += 1
        # The primary divergence is the one exit matched on the two continuous
        # accounts. Reversals after CLOSE cannot earn another independent pair.
        if row["status"] == "PAIRED" and not row["missing"] and obs["net"] is not None:
            common = row.get("common", cov["reached"])
            _check(
                type(common) is int
                and 0 < common <= row["exit_count"]
                and common == cov["reached"] == cov["filled"]
                and cov["changed"],
                "PRIMARY_PAIR",
            )
            side = row["sides"][common - 1]
            _check(side in ("SHORT", "LONG"), "PRIMARY_SIDE")
            if primary is not None:
                primary[i] = side
            if i < native["blocks"]:
                paired[(phase, side)] += 1
        identities.append(row["forecast"])
        for name, value in row.get("observations", {}).items():
            if value["terminal_net"] is not None:
                role = {"TURN": "baseline", "CLOSE": "candidate"}[value["choice"]]
                _check(
                    value["terminal_net"] == obs["accounts"]["arms"][role]["net"], "MODEL_ACCOUNT"
                )
                scores[name].append((phase, Q(value["terminal_net"]), value["choice"]))
    summary = {}
    for name, values in scores.items():
        summary[name] = dict(
            measured=len(values),
            unmatched=len(items) - len(values),
            turns=sum(v == "TURN" for _, _, v in values),
            net_sum=str(sum(v for _, v, _ in values)) if values else None,
        )
    pairs = []
    methods = [*methods]
    if models:
        methods.append("always_turn")
        scores["always_turn"] = [
            (r["regime"], Q(r["accounts"]["TURN"]), "TURN") for r in rows if "accounts" in r
        ]
    for i, name in enumerate(methods):
        for other in methods[i + 1 :]:
            if len(scores[name]) == len(scores[other]) == len(items) and items:
                different = Counter(
                    a[0] for a, b in zip(scores[name], scores[other], strict=True) if a[1] != b[1]
                )
                for phase in sorted(phases):
                    pairs.append(
                        dict(regime=phase, methods=[name, other], different=different[phase])
                    )
    booked = (
        {field: str(sum(item[field] for item in accounts)) for field in accounts[0]}
        if accounts
        else None
    )
    return dict(
        planned=len(p["request"]["windows"]),
        observed=len(items),
        unobserved=len(p["request"]["windows"]) - len(items),
        accounted=len(accounts),
        currency=p["request"]["currency"],
        account_totals=booked,
        adverse=dict(
            candidate_losses=sum(a["candidate"] < 0 for a in accounts),
            below_control=sum(a["net"] < 0 for a in accounts),
        )
        if accounts
        else None,
        paired_exposures=[
            dict(regime=r, side=s, count=paired[(r, s)])
            for r in sorted(p["request"]["regimes"])
            for s in ("LONG", "SHORT")
        ],
        missing_exposures=[
            dict(regime=r, side=s)
            for r in sorted(p["request"]["regimes"])
            for s in ("LONG", "SHORT")
            if models and not paired[(r, s)]
        ],
        coverage=dict(totals),
        by_regime=dict(phases),
        exposures=[dict(regime=r, side=s, count=n) for (r, s), n in sorted(exposures.items())],
        gaps=[dict(side=s, reason=r, count=n) for (s, r), n in sorted(missing.items())],
        methods=summary,
        contrasts=pairs,
        forecasts=digest(identities),
        scores=digest(rows),
    )


def _causes(design, result, outcomes, action, allocation):
    native = result["body"]
    reasons = [dict(cause=x, source="DESIGN") for x in design["blockers"]]
    econ = native.get("economics")
    if econ:
        axes = design["levels"]["accounts"]["axes"]
        for phase, both in econ["by_regime"].items():
            for axis, row in both.items():
                thresholds = axes[axis]
                for field, estimate, limit, strict in (
                    ("probability", "probability_upper", "probability_limit", False),
                    ("contribution", "loss_contribution_upper", "contribution_limit", False),
                    ("expectation", "net_lower", "floor", True),
                ):
                    value = row[estimate]
                    boundary = design["limits"][axis][limit]
                    if Q(value) <= Q(boundary) if strict else Q(value) > Q(boundary):
                        minimum = thresholds[field]
                        reasons.append(
                            dict(
                                cause=field.upper(),
                                source="ECONOMICS",
                                regime=phase,
                                axis=axis,
                                events=row["events"],
                                blocks=row["blocks"],
                                observed_bound=value,
                                limit=boundary,
                                impossible_even_at_best=minimum is None or row["blocks"] < minimum,
                            )
                        )
    for phase in design["regimes"]:
        n = outcomes["credited_by_regime"][phase]
        minimum = allocation["blocks"][phase]
        if minimum is not None and n < minimum:
            reasons.append(
                dict(
                    cause="REGIME_SHORTFALL",
                    regime=phase,
                    observed=n,
                    minimum=minimum,
                    missing=minimum - n,
                    source="SAMPLING",
                )
            )
    if outcomes["gaps"] or any(v["unmatched"] for v in outcomes["methods"].values()):
        reasons.append(dict(cause="INCOMPLETE_PATH", source="ACCOUNTS"))
    if any(v["different"] == 0 for v in outcomes["contrasts"]):
        reasons.append(dict(cause="IDENTICAL_PAYOFFS", source="COMPARISON"))
    needed = allocation["minimum_disagreements_per_comparison"]
    if needed and any(v["different"] < needed for v in outcomes["contrasts"]):
        reasons.append(dict(cause="TOO_FEW_DISAGREEMENTS", source="COMPARISON", minimum=needed))
    if action not in ("REQUIRE_INDEPENDENT_ADJUDICATION", "REPLAN", "DIAGNOSTIC_COMPLETE"):
        reasons.append(dict(cause=action, source="CONTROLLER"))
    return reasons


def _experiments(program, assessment, causes, outcome, disposition, winners):
    """Deterministic queue of unsigned, falsifiable next experiments."""
    r = program["request"]
    codes = {c["cause"] for c in causes}
    queue = []

    def add(hypothesis, metric, test, **inputs):
        queue.append(
            sealed(
                dict(
                    hypothesis=hypothesis,
                    metric=metric,
                    comparison=test,
                    inputs=inputs,
                    priority=len(queue) + 1,
                    **LIMITS,
                )
            )
        )

    if any(c.startswith(("STOP_", "MISSED_", "INVALID_", "EXPIRED")) for c in codes):
        add(
            "REPRODUCE_STOP",
            "first_failed_check",
            "isolated_fault_vs_intact_control",
            reasons=sorted(codes),
        )
    if disposition == "REPLICATE":
        add(
            "INDEPENDENT_REPLICATION",
            "terminal_net_and_tail",
            "same_version_fresh_windows",
            winners=winners,
        )
    elif disposition == "REPLICATED":
        add(
            "INDEPENDENT_ADJUDICATION",
            "replication_agreement",
            "two_separate_approved_studies",
            winners=winners,
        )
    elif disposition == "WITHDRAW_PROPOSAL":
        add(
            "REVIEW_FAILED_REPLICATION",
            "paired_net_by_regime",
            "prior_vs_new_disjoint_panel",
            predecessor=program["learning"]["predecessor"]["selection"],
        )
    if "LOSS_SUPPORT" in codes:
        add("VERIFY_SUPPORT", "scope_and_validity", "complete_guarantee_vs_observed_bounds")
    if codes & {"SIDE_HISTORY", "INCOMPLETE_PATH"}:
        add(
            "COVERAGE",
            "eligible_paths_by_side",
            "new_slot2_sessions_vs_frozen_coverage",
            development=assessment["needs"],
            unmatched=outcome["gaps"],
        )
    if codes & {"CAPACITY", "WINDOWS", "POWER", "REGIME_SHORTFALL", "UNRESOLVED_GRID"}:
        add(
            "FIXED_NEW_PANEL",
            "independent_blocks_by_regime",
            "new_plan_vs_minimum",
            allocation=assessment["allocation"],
            observed=outcome["by_regime"],
            credited=outcome["credited_by_regime"],
        )
    if codes & {
        "PROBABILITY",
        "CONTRIBUTION",
        "EXPECTATION",
        "REVIEW_COSTS_OR_REGIME",
        "HOLD_ABSOLUTE_DETERIORATION",
    }:
        add(
            "DOWNSIDE_ATTRIBUTION",
            "stressed_net_and_tail_by_regime",
            "matched_accounts_with_fees_funding_and_fixed_stress",
            costs=outcome["account_totals"],
        )
    if codes & {"IDENTICAL_PAYOFFS", "TOO_FEW_DISAGREEMENTS"}:
        add(
            "MODEL_DISAGREEMENTS",
            "independent_disagreements",
            "development_ablation_vs_fixed_cohort",
            minimum=assessment["allocation"]["minimum_disagreements_per_comparison"],
        )
    if "NO_MODEL_WINNER" in codes or not queue:
        add("MODEL_ABLATION", "terminal_net_vs_turn", "development_only_then_fresh_holdout")
    return sealed(
        dict(
            study=digest(program),
            previous_design=assessment["design"]["plan"],
            contract=r["contract"],
            risk_policy=r["risk_policy"],
            frozen_policy=policy_id(r),
            allocation=assessment["allocation"],
            experiments=queue,
            selected=queue[0]["sha256"],
            new_windows_required=disposition != "REPLICATED",
            external_approval_required=True,
            **LIMITS,
        )
    )


def policy_id(r):
    # Capacity, partition ids and future dates may change in a new mandate.
    e = r["economics"]
    return digest(
        [
            r["contract"],
            r["instrument"],
            r["currency"],
            r["risk_policy"],
            r["regimes"],
            r["floor"],
            r["coverage"],
            r["stress_floor"],
            r["max_loss"],
            r["embargo_ns"],
            {k: v for k, v in r["design"].items() if k != "capacity"},
            {k: e[k] for k in ("duration_ns", "min_span_ns", "candidate", "delta")},
        ]
    )


def conclude(program, plan, result, rows, action, comparison, authenticated, *, interruption=None):
    """Terminal readback only. No peeking at partial successes during a trial."""
    assessment = preflight(plan, program)
    check = assessment["body"]
    models = program.get("learning", {}).get("models")
    _check(result["body"]["plan"] == plan["sha256"], "WRONG_PLAN")
    primary = {}
    outcomes = _outcomes(plan, result, rows, models, primary=primary)
    ledger = evidence.ledger(
        program, plan, result["body"], rows, primary, check["allocation"], action, interruption
    )
    outcomes["credited_by_regime"] = {
        r: v["credited"] for r, v in ledger["body"]["by_regime"].items()
    }
    causes = _causes(check["design"], result, outcomes, action, check["allocation"])
    prior = program.get("learning", {}).get("predecessor")
    disposition = "REPLAN"
    winners = {}
    if (
        authenticated
        and check["decision"] == "ELIGIBLE_FOR_REVIEW"
        and action == "REQUIRE_INDEPENDENT_ADJUDICATION"
        and models
    ):
        verified = selection.select(plan, result, rows, models, True)
        _check(comparison == verified, "SELECTION")
        for regime, ranking in verified["body"].get("by_regime", {}).items():
            if ranking["winner"] is None:
                metrics = ranking["metrics"]
                causes.append(
                    dict(
                        cause="NO_MODEL_WINNER",
                        source="COMPARISON",
                        regime=regime,
                        failed_contests={
                            k: [other for other, t in m["comparisons"].items() if not t["passed"]]
                            for k, m in metrics.items()
                        },
                        failed_bounds={k: m["economics"]["failures"] for k, m in metrics.items()},
                    )
                )
        if verified["body"]["status"] == "RESEARCH_PROPOSAL":
            winners = {r: v["winner"] for r, v in verified["body"]["by_regime"].items()}
            disposition = "REPLICATE"
    if prior:
        confirmed = bool(
            winners and winners == prior["by_regime"] and models["sha256"] == prior["models"]
        )
        disposition = "REPLICATED" if confirmed else "WITHDRAW_PROPOSAL"
        if not confirmed:
            causes.append(dict(cause="REPLICATION_NOT_CONFIRMED", source="REPLICATION"))
    elif check["purpose"] == "DIAGNOSTIC":
        disposition = "DIAGNOSTIC_ONLY"
    agenda = _experiments(program, check, causes, outcomes, disposition, winners)
    return sealed(
        dict(
            schema="double_play_research.v2",
            coverage=ledger,
            study=digest(program),
            plan=plan["sha256"],
            result=result["sha256"],
            action=action,
            assessment=assessment,
            outcomes=outcomes,
            causes=causes,
            disposition=disposition,
            winners=winners,
            agenda=agenda,
            withdrawn=prior["selection"] if prior and disposition == "WITHDRAW_PROPOSAL" else None,
            **LIMITS,
        )
    )


def fresh(program, draft):
    old, new = program["request"], draft["request"]

    def stress(q):
        return max([Q(q["stress_floor"]), *(Q(r["shortfall"]) for r in q["history"])])

    _check(stress(new) >= stress(old), "STRESS")
    _check(
        len(new["windows"]) == len(draft["calendar"]) > 0
        and old["issued_ns"] < new["issued_ns"]
        and draft["calendar"][0]["shadow"]["start_ns"]
        > max(new["issued_ns"], old["windows"][-1]["end_ns"]) + old["embargo_ns"],
        "CUTOFF",
    )

    def ids(q):
        return {
            key
            for w in [*q["request"]["windows"], *(x["shadow"] for x in q["calendar"])]
            for key in [w["data"], *w["groups"]]
        }

    windows = [
        v for w, b in zip(new["windows"], draft["calendar"], strict=True) for v in (b["shadow"], w)
    ]
    previous = new["issued_ns"]
    for window in windows:
        _check(
            previous + new["embargo_ns"] < window["start_ns"] < window["end_ns"] < new["expiry_ns"],
            "CUTOFF",
        )
        previous = window["end_ns"]
    unique = ids(draft)
    _check(
        len(unique) == sum(1 + len(w["groups"]) for w in windows)
        and ids(program).isdisjoint(unique),
        "REUSE",
    )
    return True


def reformulate(program, report, draft):
    """Validate an owner's new unsigned inputs; never mint windows or guarantees."""
    import copy

    packet = read(report, report["sha256"])
    old = program["request"]
    new = draft["request"]
    _check(
        packet["study"] == digest(program)
        and "sha256" not in draft
        and draft.get("purpose", "ECONOMIC") == "ECONOMIC"
        and not set(draft).intersection(("learning", "research_parent")),
        "DRAFT",
    )
    _check(
        policy_id(old) == policy_id(new)
        and draft["source"] == program["source"]
        and draft["family"] != program["family"],
        "POLICY",
    )
    agenda = read(packet["agenda"], packet["agenda"]["sha256"])
    need = agenda["allocation"]["total"]
    _check(
        need is not None and need <= len(new["windows"]) <= new["design"]["capacity"], "CAPACITY"
    )
    fresh(program, draft)
    _check(packet["disposition"] not in ("REPLICATED", "WITHDRAW_PROPOSAL"), "CLOSED")
    return copy.deepcopy(draft)


def parent(program, head, report):
    return dict(
        study=digest(program),
        head=head,
        report=report["sha256"],
        experiment=report["body"]["agenda"]["body"]["selected"],
    )
