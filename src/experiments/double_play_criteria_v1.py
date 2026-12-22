"""Offline design for one fixed family of paired REOPEN account comparisons."""

from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from src.experiments import double_play_extremes_v1 as economics
from src.experiments import double_play_preregistration_v1 as registration
from src.experiments import double_play_independent_effect_v1 as effect
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp

LIMITS = effect.LIMITS
VERSION = "double_play_criteria.v3"


def _require(ok, reason):
    if not ok:
        raise ValueError("CRITERIA_" + reason)


@lru_cache(maxsize=256)
def _tail(n, wins, probability):
    """Exact P[X >= wins], including the observed outcome."""
    a, b = probability.numerator, probability.denominator
    if wins > n:
        return Fraction()
    term = total = a**n
    for j in range(1, n - wins + 1):
        term = term * (n - j + 1) * (b - a) // (j * a)
        total += term
    return Fraction(total, b**n)


def _ratio(value):
    # Decimal(int) is exact even when the ratio exceeds Python's int-to-str
    # digit limit. Never change interpreter limits for a research plan.
    return (
        f"{Decimal(value.numerator)}/{Decimal(value.denominator)}"
        if value.denominator != 1
        else str(Decimal(value.numerator))
    )


def _critical(n, alpha):
    # Accumulate the upper tail from n. n+1 denotes an unattainable test.
    count, term = 0, 1
    for wins in range(n, -1, -1):
        count += term
        term = term * wins // (n - wins + 1)
        if count * alpha.denominator > (1 << n) * alpha.numerator:
            return wins + 1
    raise ValueError("CRITERIA_ALPHA")


@lru_cache(maxsize=64, typed=True)
def _design(alpha, alternative, power, capacity):
    _require(0 < alpha < Fraction(1, 2) < alternative < 1 and alpha < power < 1, "PROBABILITY")
    _require(type(capacity) is int and 0 < capacity, "CAPACITY")
    for n in range(1, capacity + 1):
        k = _critical(n, alpha)
        if k <= n and _tail(n, k, alternative) >= power:
            return n, k
    raise ValueError("CRITERIA_INSUFFICIENT_CAPACITY")


def _amount(x):
    _require(isinstance(x, str), "DECIMAL")
    try:
        v = Decimal(x)
    except InvalidOperation as exc:
        raise ValueError("CRITERIA_DECIMAL") from exc
    _require(v.is_finite(), "DECIMAL")
    return Fraction(v)


def size(*, alpha, variants, budget, alternative, power, capacity):
    """Minimum fixed number of independent blocks for the frequency test alone."""
    _require(stamp(variants) and stamp(budget), "FAMILY")
    level = _amount(alpha)
    _require(0 < level < Fraction(1, 2), "ALPHA")
    adjusted = level / (variants * budget)
    q = _amount(alternative)
    n, w = _design(adjusted, q, _amount(power), capacity)
    return dict(
        blocks=n,
        wins=w,
        alpha=str(adjusted),
        size=_ratio(_tail(n, w, Fraction(1, 2))),
        power=_ratio(_tail(n, w, q)),
    )


def _build(request):
    r = request
    _require(
        set(r) - {"economics"}
        == {
            "question",
            "contract",
            "currency",
            "instrument",
            "model",
            "basis",
            "issued_ns",
            "expiry_ns",
            "embargo_ns",
            "design",
            "coverage",
            "floor",
            "max_loss",
            "stress_floor",
            "risk_policy",
            "regimes",
            "history",
            "windows",
        },
        "FIELDS",
    )
    _require(
        r["question"] == registration.REOPEN
        and r["currency"] in ("USD", "USDT")
        and isinstance(r["instrument"], str)
        and r["instrument"].strip()
        and all(pin(r[k]) for k in ("basis", "model", "contract", "risk_policy"))
        and stamp(r["issued_ns"])
        and stamp(r["expiry_ns"])
        and type(r["embargo_ns"]) is int
        and r["embargo_ns"] >= 0
        and 0 < _amount(r["coverage"]) <= 1
        and all(_amount(r[k]) >= 0 for k in ("floor", "max_loss", "stress_floor")),
        "MANDATE",
    )
    regimes = r["regimes"]
    _require(
        type(regimes) is list
        and regimes
        and all(isinstance(v, str) and v.strip() for v in regimes)
        and len(set(regimes)) == len(regimes),
        "REGIMES",
    )
    design = r["design"]
    _require(
        set(design) == {"alpha", "alternative", "power", "variants", "budget", "capacity"}, "DESIGN"
    )
    test = size(**design)
    n = test["blocks"]
    if "economics" in r:
        # Fixed in advance. Do not select the best prefix or silently add windows.
        _require(type(r["windows"]) is list, "WINDOW_COUNT")
        n = len(r["windows"])
        _require(test["blocks"] <= n <= design["capacity"], "WINDOW_COUNT")
        # One frequency check plus three bounds per phase and per monetary series.
        comparisons = 1 + 3 * len(economics.AXES) * len(regimes)
        alpha = Fraction(test["alpha"]) / comparisons
        k = _critical(n, alpha)
        power = _tail(n, k, _amount(design["alternative"]))
        _require(k <= n and power >= _amount(design["power"]), "ECONOMIC_POWER")
        test.update(
            blocks=n,
            wins=k,
            alpha=str(alpha),
            size=_ratio(_tail(n, k, Fraction(1, 2))),
            power=_ratio(power),
            comparisons=comparisons,
        )
    _require(
        type(r["windows"]) is list and len(r["windows"]) == n and len(regimes) <= n, "WINDOW_COUNT"
    )
    # Only incremental adverse cost errors, in quote currency at the frozen
    # size. Costs already booked in the paired account are never charged again.
    stress = r["stress_floor"]
    seen = set()
    _require(type(r["history"]) is list, "HISTORY")
    for row in r["history"]:
        _require(
            set(row) == {"data", "groups", "contract", "known_ns", "shortfall"}
            and row["contract"] == r["contract"]
            and stamp(row["known_ns"])
            and row["known_ns"] < r["issued_ns"]
            and _amount(row["shortfall"]) >= 0,
            "HISTORY",
        )
        if _amount(row["shortfall"]) > _amount(stress):
            stress = row["shortfall"]
    previous = r["issued_ns"]
    for row in r["windows"]:
        _require(
            set(row) == {"start_ns", "end_ns", "data", "groups"}
            and stamp(row["start_ns"])
            and stamp(row["end_ns"])
            and row["end_ns"] - row["start_ns"] > 60 * effect.NS
            and previous + r["embargo_ns"] < row["start_ns"] < row["end_ns"] < r["expiry_ns"],
            "WINDOW",
        )
        previous = row["end_ns"]
    for row in r["history"] + r["windows"]:
        _require(type(row["groups"]) is list and row["groups"], "GROUP")
        for key in [row["data"], *row["groups"]]:
            _require(pin(key) and key not in seen, "REUSE")
            seen.add(key)
    methods = dict(
        uncertainty_method=dict(
            name="ONE_SIDED_EXACT_BINOMIAL", null="1/2", ties="NON_SUCCESS", **test
        ),
        decision_boundary=dict(
            name="STRICT_ABOVE_FLOOR_AND_STRESSED_MEAN_BY_REGIME_AND_HALF",
            regimes=regimes,
            floor=r["floor"],
        ),
        risk_acceptance=dict(external=r["risk_policy"], max_relative_loss=r["max_loss"]),
        cost_stress=dict(
            name="MAX_ADDITIONAL_SHORTFALL", extra=stress, source=digest(r["history"])
        ),
        multiplicity_correction=dict(
            name="BONFERRONI", variants=design["variants"], budget=design["budget"]
        ),
        independent_stopping_rule=dict(
            name="FIXED_N_NO_EARLY_WIN", stop=["RISK", "INVALID", "FUTILITY", "EXPIRY"], n=n
        ),
    )
    if "economics" in r:
        policy = economics.prepare(r, _amount(stress), alpha, _amount)
        methods["uncertainty_method"]["economics"] = policy
        methods["risk_acceptance"]["economic_basis"] = policy["basis"]
        methods["multiplicity_correction"]["comparisons"] = comparisons
        methods["decision_boundary"].update(
            economic_method=digest(policy),
            absolute="POSITIVE_STRESSED_MEAN_EACH_HALF_AND_POSITIVE_LOWER_BOUND_EACH_REGIME",
        )
    values = dict(
        minimum_coverage=r["coverage"],
        minimum_net_improvement=r["floor"],
        effective_sample_size=str(n),
        independent_sessions=n,
        independent_trial_budget=design["budget"],
        independent_expiry=r["expiry_ns"],
        **{k: digest(v) for k, v in methods.items()},
    )
    engine = digest(
        [
            VERSION,
            sha256(Path(__file__).read_bytes()).hexdigest(),
            sha256(Path(economics.__file__).read_bytes()).hexdigest(),
            sha256(Path(economics.support.__file__).read_bytes()).hexdigest(),
            effect.VERSION,
            registration.protocol(r["question"]),
        ]
    )
    basis = digest([engine, r])
    criteria = {
        k: dict(value=v, basis=basis if k != "independent_trial_budget" else r["basis"])
        for k, v in values.items()
    }
    registration._controls(criteria, r["expiry_ns"])
    return sealed(
        dict(
            schema=VERSION,
            request=r,
            methods=methods,
            criteria=criteria,
            engine=engine,
            status="PROPOSAL_ONLY",
            **LIMITS,
        )
    )


def propose(mandate, *, trusted):
    """Translate a separately pinned design into I07 fields. Does not issue an order."""
    request = read(mandate, trusted)
    packet = _build(request)
    _require(
        request["issued_ns"] <= registration.time_ns() < request["windows"][0]["start_ns"], "LATE"
    )
    return packet


def _plan(plan, trusted):
    p = read(plan, trusted)
    _require(_build(p["request"])["sha256"] == trusted, "PLAN_CHANGED")
    return p


def _exclude_panel_inputs(request, registrations):
    # A study can pass I07 locally and still recycle another block of this
    # panel as development data. Check both registrations against ALL blocks.
    held = {v for window in request["windows"] for v in [window["data"], *window["groups"]]}
    for slot in ("4", "5"):
        windows = registrations[slot]["body"]["request"]["windows"]
        for role, w in windows.items():
            if slot == "5" and role == "independent":
                continue
            _require(held.isdisjoint([w["data"], *w["groups"]]), "PANEL_LEAKAGE")
            if role != "independent":
                _require(w["end_ns"] <= request["issued_ns"], "DEVELOPMENT_CUTOFF")


def _origin(inputs, shadow):
    """Only fields from the remeasured I40 parents. Keep the primary source IDs
    even if two different tapes have different envelope hashes.
    """
    raw = inputs["inputs"]
    state = inputs["state"]["body"]
    completed = state["completed"]
    development = set()
    for order in inputs["registrations"].values():
        for role, w in order["body"]["request"]["windows"].items():
            if role != "independent":
                development.update([w["data"], *w["groups"]])
    for event in raw["prior"]["body"]["arms"]["baseline"]["events"]:
        development.add(event["source"])
    return dict(
        generation=state["source"],
        development=sorted(development),
        development_runs=[completed[k]["run"] for k in ("1", "2")],
        shadow_start=shadow["start_ns"],
        shadow_end=shadow["end_ns"],
        sources=[event["source"] for event in raw["tape"]["body"]["events"]],
        shadow_result=inputs["anchors"]["shadow"],
        shadow_order=state["orders"]["4"],
        captures=digest(inputs["trusted_captures"]),
    )


def _check_origin(r, index, row, used, runs, dev, dev_runs, generation):
    origin = row["origin"]
    gap = r["embargo_ns"]
    cutoff = r["windows"][index - 1]["end_ns"] if index else r["issued_ns"]
    _require(
        cutoff + gap < origin["shadow_start"] < origin["shadow_end"]
        and origin["shadow_end"] + gap < row["window"]["start_ns"],
        "SHADOW_WINDOW",
    )
    _require(pin(origin["generation"]) and origin["generation"] == generation, "SOURCE_DRIFT")
    dev.update(origin["development"])
    dev_runs.update(origin["development_runs"])
    _require(not (runs & dev_runs) and not (runs & set(effect.study.EXCLUDED)), "DEPENDENT_RUN")
    _require(origin["sources"], "NO_SOURCES")
    for value in [
        *origin["sources"],
        origin["shadow_result"],
        origin["shadow_order"],
        origin["captures"],
    ]:
        _require(pin(value) and value not in used, "SOURCE_REUSE")
        used.add(value)
    _require(used.isdisjoint(dev), "DEVELOPMENT_REUSE")


def observe(plan, *, trusted, report, trusted_report, inputs, review, trusted_review):
    """Reverify one original I40 account before its order expires. The peer
    attests the pre-choice regime, the independent block, risk and cost scope.
    A positive method result can only request independent adjudication.
    """
    p = _plan(plan, trusted)
    r = p["request"]
    body = effect.verify(report, trusted=trusted_report, **inputs)
    order = inputs["registrations"]["5"]["body"]
    native = order["request"]
    window = native["windows"]["independent"]
    _require(
        window in r["windows"]
        and digest(body["criteria"]) == digest(p["criteria"])
        and body["model"] == r["model"]
        and body["instrument"] == r["instrument"]
        and body["currency"] == r["currency"]
        and body["data"] == window["data"]
        and digest(native["contract"]) == r["contract"]
        and native["contract"]["risk_policy"] == r["risk_policy"]
        and native["embargo_ns"] >= r["embargo_ns"]
        and r["issued_ns"] <= native["registered_ns"] < order["issued_ns"]
        and native["trial"] == 1
        and native["predecessor"] is None,
        "ORDER",
    )
    _exclude_panel_inputs(r, inputs["registrations"])
    aux = inputs["registrations"]["4"]["body"]["request"]["windows"]["independent"]
    peer = read(review, trusted_review)
    now = registration.time_ns()
    complete = inputs["inputs"]["tape"]["body"]["completed_ns"]
    support_check = None
    extra_fields = set()
    if "economics" in r:
        extra_fields = {"support", "stationarity"}
        policy = p["methods"]["uncertainty_method"]["economics"]
        if policy["loss_support"] is not None:
            support_check = economics.support.check_tape(
                r["economics"]["support_proof"],
                inputs,
                body["costs"],
                policy["loss_support"],
                _amount,
            )
        start = inputs["inputs"]["selection"]["body"]["start_ns"]
        end = effect.ns(inputs["state"]["body"]["test_terms"]["end"])
        _require(end - start == r["economics"]["duration_ns"], "DURATION")
    _require(
        set(peer)
        == extra_fields
        | {
            "plan",
            "report",
            "basis",
            "regime",
            "regime_known_ns",
            "known_ns",
            "risk",
            "costs",
            "independent",
        }
        and peer["plan"] == trusted
        and peer["report"] == trusted_report
        and pin(peer["basis"])
        and peer["regime"] in r["regimes"]
        and stamp(peer["regime_known_ns"])
        and window["start_ns"]
        <= peer["regime_known_ns"]
        <= inputs["inputs"]["load"]["body"]["loaded_ns"]
        and stamp(peer["known_ns"])
        and complete <= peer["known_ns"] <= now < window["end_ns"] <= r["expiry_ns"]
        and all(
            peer[k] in ("PASS", "FAIL", "UNKNOWN")
            for k in ("risk", "costs", "independent", *extra_fields)
        ),
        "PEER",
    )
    return sealed(
        dict(
            plan=trusted,
            index=r["windows"].index(window),
            window=window,
            report=trusted_report,
            review=trusted_review,
            shadow=[aux["data"], *aux["groups"]],
            origin=_origin(inputs, aux),
            shadow_run=inputs["state"]["body"]["completed"]["4"]["run"],
            session=body["session"],
            tape=body["tape"],
            order=body["orders"]["5"],
            coverage=body["execution_coverage"],
            net=body["account_delta"],
            accounts=body["costs"],
            support_check=support_check,
            **{key: peer[key] for key in extra_fields},
            unmet=body["unmet"],
            primary=(body["primary"] or {}).get("status"),
            regime=peer["regime"],
            known_ns=now,
            risk=peer["risk"],
            costs=peer["costs"],
            independent=peer["independent"],
            **LIMITS,
        )
    )


def _evaluate(p, observations, now):
    """Fixed denominator, one ordered, externally attested block per account.
    A prefix can veto. Only the complete panel can reach peer review.
    """
    r = p["request"]
    windows = r["windows"]
    n = len(windows)
    test = p["methods"]["uncertainty_method"]
    limit = _amount(r["max_loss"])
    extra = _amount(p["methods"]["cost_stress"]["extra"])
    floor = _amount(r["floor"])
    report = dict(
        schema=VERSION,
        plan=digest(p),
        observations=observations,
        needed=n,
        blocks=0,
        wins=0,
        critical=test["wins"],
        p_value=None,
        stressed_mean=None,
        economics=None,
        screen_passed=False,
        by_regime=None,
        by_half=None,
        **LIMITS,
    )

    def finish(step):
        return sealed(dict(report, next_step=step))

    _require(stamp(now) and now >= r["issued_ns"] and len(observations) <= n, "CLOCK")
    previous = r["issued_ns"]
    used = {v for h in r["history"] for v in [h["data"], *h["groups"]]}
    runs = set()
    dev, dev_runs = set(), set()
    generation = None
    net = []
    groups = {k: [] for k in r["regimes"]}
    samples = {k: [] for k in r["regimes"]}
    absolute = []
    policy = test.get("economics")
    for index, item in enumerate(observations):
        row = read(item, item["sha256"])
        w = windows[index]
        _require(
            row["plan"] == report["plan"]
            and type(row["index"]) is int
            and row["index"] == index
            and digest(row["window"]) == digest(w)
            and stamp(row["known_ns"])
            and previous <= row["known_ns"] <= now
            and w["start_ns"] <= row["known_ns"] < w["end_ns"]
            and row["regime"] in groups
            and all(row[k] == v if isinstance(v, str) else row[k] is v for k, v in LIMITS.items()),
            "OBSERVATION",
        )
        previous = row["known_ns"]
        _require(
            isinstance(row["session"], str) and row["session"] and row["session"] not in used,
            "REUSE",
        )
        used.add(row["session"])
        paper_run = row["session"].split("-")[1]
        shadow_run = row["shadow_run"]
        _require(
            shadow_run != paper_run and runs.isdisjoint([paper_run, shadow_run]), "DEPENDENT_RUN"
        )
        runs.update((paper_run, shadow_run))
        for value in row["shadow"]:
            _require(pin(value) and value not in used, "DEPENDENT_SHADOW")
            used.add(value)
        for k in ("report", "order", "tape", "review"):
            _require(pin(row[k]) and row[k] not in used, "REUSE")
            used.add(row[k])
        if index == 0:
            generation = row["origin"]["generation"]
        _check_origin(r, index, row, used, runs, dev, dev_runs, generation)
        if row["risk"] != "PASS":
            return finish("STOP_RISK")
        if row["costs"] != "PASS" or row["independent"] != "PASS":
            return finish("STOP_UNVERIFIED")
        cov = row["coverage"]
        if row["net"] is None or not cov or not stamp(cov["reached"]) or not stamp(cov["filled"]):
            return finish("STOP_INCOMPLETE")
        _require(cov["filled"] <= cov["reached"] and type(cov["changed"]) is bool, "COVERAGE")
        if Fraction(cov["filled"], cov["reached"]) < _amount(r["coverage"]):
            return finish("STOP_COVERAGE")
        # Never turn missing books into a zero. Session count and net sign are
        # re-evaluated at the panel level. All native unmet flags remain visible.
        if (
            row["primary"] != "MEASURED"
            or not cov["changed"]
            or set(row["unmet"]) - {"SESSIONS", "SAMPLE_CAPACITY", "POSITIVE_REGISTERED_NET"}
        ):
            return finish("STOP_NO_PAIRED_CHANGE")
        x = _amount(row["net"])
        if x < -limit:
            return finish("STOP_LOSS")
        if policy is not None:
            if row["support"] != "PASS" or row["stationarity"] != "PASS":
                return finish("STOP_UNVERIFIED_ECONOMICS")
            if policy["loss_support"] is not None and row.get("support_check") != "PASS":
                return finish("STOP_SUPPORT_VIOLATION")
            account = row["accounts"]
            if not account or account["currency"] != r["currency"]:
                return finish("STOP_ACCOUNT_SCOPE")
            arms = account["arms"]
            candidate = _amount(arms["candidate"]["net"])
            if candidate - _amount(arms["baseline"]["net"]) != x:
                return finish("STOP_ACCOUNT_SCOPE")
            pair = dict(candidate=candidate - extra, delta=x - extra)
            if any(value < -Fraction(policy["axes"][key]["bound"]) for key, value in pair.items()):
                return finish("STOP_SUPPORT_BREACH")
            samples[row["regime"]].append(pair)
            absolute.append(pair["candidate"])
        net.append(x - extra)
        groups[row["regime"]].append(x - extra)
        report["blocks"] += 1
        report["wins"] += int(x > floor)
        if report["wins"] + n - len(net) < test["wins"]:
            return finish("STOP_FUTILITY")
    if now >= r["expiry_ns"]:
        return finish("EXPIRED")
    if len(net) < n:
        # I40 can verify only during the original window. A later account
        # cannot fill this hole, even if the overall mandate has not expired.
        if now >= windows[len(net)]["end_ns"]:
            return finish("MISSED_WINDOW")
        return finish("WAIT_FOR_REGISTERED_BLOCK")

    def mean(xs):
        return sum(xs, Fraction(0)) / len(xs)

    report["p_value"] = _ratio(_tail(n, report["wins"], Fraction(1, 2)))
    report["stressed_mean"] = str(mean(net))
    report["by_regime"] = {k: str(mean(v)) if v else None for k, v in groups.items()}
    if not all(groups.values()):
        return finish("MISSING_REGIME")
    if n < 2:
        return finish("INSUFFICIENT_BLOCKS")
    halves = [mean(net[: n // 2]), mean(net[n // 2 :])]
    report["by_half"] = list(map(str, halves))
    if min(halves) <= floor or any(mean(v) <= floor for v in groups.values()):
        return finish("REVIEW_COSTS_OR_REGIME")
    report["screen_passed"] = True
    if policy is None:
        return finish("HOLD_ECONOMIC_MANDATE")
    result = economics.evaluate(policy, samples)
    candidate_halves = [mean(absolute[: n // 2]), mean(absolute[n // 2 :])]
    result["candidate_by_half"] = list(map(str, candidate_halves))
    report["economics"] = result
    if any(item["check"] == "tail_ok" for item in result["failures"]):
        return finish("HOLD_EXTREME_RISK")
    if result["failures"]:
        return finish("HOLD_NET_EXPECTATION")
    if min(candidate_halves) <= 0:
        return finish("HOLD_ABSOLUTE_DETERIORATION")
    if policy["loss_support"] is None:
        return finish("HOLD_UNPROVEN_SUPPORT")
    return finish("REQUIRE_INDEPENDENT_ADJUDICATION")


def advance(plan, *, trusted, previous=None, trusted_previous=None, measurement=None):
    """The parent retains the last digest outside the stream. Never self-register,
    replace an earlier observation, or authorize a trial from a panel verdict.
    """
    p = _plan(plan, trusted)
    _require((previous is None) == (trusted_previous is None), "PARENT")
    old = read(previous, trusted_previous) if previous is not None else None
    _require(old is None or old["plan"] == trusted, "PARENT")
    rows = [] if old is None else old["observations"]
    before = _evaluate(p, rows, registration.time_ns())
    if old and old["next_step"] in ("MISSED_WINDOW", "EXPIRED"):
        _require(before["body"]["next_step"] in (old["next_step"], "EXPIRED"), "CLOCK")
    if measurement is None:
        return before
    item = observe(plan, trusted=trusted, **measurement)
    if rows and rows[-1]["body"]["report"] == item["body"]["report"]:
        a, b = rows[-1]["body"], item["body"]
        _require(digest(dict(b, known_ns=a["known_ns"])) == digest(a), "REPLACEMENT")
        return before
    _require(before["body"]["next_step"] == "WAIT_FOR_REGISTERED_BLOCK", "TERMINAL")
    return _evaluate(p, rows + [item], registration.time_ns())
