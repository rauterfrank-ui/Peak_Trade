"""SL06. One registered Paper pair, separate diagnostic results and learning feedback."""

from collections import Counter
from decimal import Decimal as D

from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import (
    CONTRACTS,
    binding_digest_v1,
)
from src.experiments import canonical_champion_challenger_v1 as sl06
from src.experiments import double_play_measurement_plan_v1 as plans
from src.experiments import double_play_robustness_v1 as stress
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest

DOMAIN = "optimization_universe"
ROLES = ("baseline", "candidate")
EXCLUDED = {
    "ranking_universe": "The original selection and instrument are fixed.",
    "productive_trading_path": "Only historical Paper accounting is replayed. No productive order.",
    "self_learning": "Read-only recipient. The original native artifact receipts are separate evidence.",
    "market_intelligence": "No MI forecast, calibration or model-store change.",
}


def require(ok, reason):
    if not ok:
        raise ValueError("CHALLENGER_" + reason)


def validate_receipt(receipt, claim, trace):
    system = receipt["system"]
    domain = receipt["domain"]
    plan = system["plan"]
    require(
        receipt["system_id"] == binding_digest_v1("system", system)
        and receipt["domain_id"] == binding_digest_v1("domain", domain)
        and domain["plan_id"] == system["plan_id"] == binding_digest_v1("plan.v1", plan)
        and plan["change_id"] == "double-play:" + digest(claim)
        and plan["source_tree_digest"] == claim["source"]["tree"]
        and system["domains"] == {DOMAIN: dict(receipt_id=receipt["domain_id"], status="PASS")}
        and system["mechanism_status"] == domain["status"] == "PASS"
        and system["economic_quality"]["status"] == "BLOCKED"
        and system["productive_apply_authorized"] is system["full_system_accepted"] is False,
        "RECEIPT",
    )
    req = domain["requirement"]
    require(
        plan["required"] == [req]
        and req["domain"] == DOMAIN
        and req["requirement_id"] == CONTRACTS[DOMAIN][0]
        and len(plan["not_required"]) == len(EXCLUDED)
        and system["not_required"] == plan["not_required"]
        and {v["domain"]: v["impact_reason"] for v in plan["not_required"]} == EXCLUDED,
        "DOMAINS",
    )
    ctx = domain["context"]
    require(
        ctx["replay_trace"] == trace.model_dump(mode="json", by_alias=True)
        and ctx["config_identity"]["config_digest"] == digest(claim)
        and ctx["data_identity"]["data_digest"] == claim["dataset"]
        and ctx["run_manifest"]["domain_evaluator_id"] == claim["evaluator"]
        and ctx["run_manifest"]["experiment_id"] == claim["candidate"],
        "CONTEXT",
    )
    require([c["kind"] for c in domain["calls"]] == list(ROLES) * 2, "CALL_ORDER")
    for role, call, repeat, entry in zip(
        ROLES, domain["calls"][:2], domain["calls"][2:], trace.entries, strict=True
    ):
        result = call["result"]
        require(
            ctx[role + "_identity"] == dict(artifact_ref=claim[role], digest=claim["paths"][role])
            and call == repeat
            and result == domain["record"][role + "_result"]
            and result["domain"] == DOMAIN
            and result["verdict"] == "PASS"
            and result["semantic_digest_deltas"]["optimization_universe"]
            == dict(label=role, parameters=entry["parameters"]),
            "CALL",
        )
    return dict(
        status="PASS",
        scope=CONTRACTS[DOMAIN][0],
        receipt=receipt["system_id"],
        economic_status=system["economic_quality"]["status"],
        excluded=plan["not_required"],
    )


def claim_for(pair, registered, trace, comparison, forecast, session, proof, source, primary):
    ids = pair["review"]
    require(
        set(pair["arms"]) == set(proof["arms"]) == set(ROLES)
        and ids["baseline"] != ids["candidate"]
        and pair["review_ref"] == plans.digest(ids) == registered["review"]
        and trace.trace_digest == ids["trace"]
        and ids["requirement"] == CONTRACTS[DOMAIN][0]
        and ids["evaluator"] == plans.reopening.OPTIMIZATION_UNIVERSE_EVALUATOR_ID
        and ids["dataset"] == plans.digest(pair["dataset"])
        and ids["split"] == plans.digest(pair["split"])
        and registered
        == comparison["registration"]
        == proof["registration"]
        == forecast["registration"]
        and registered["session"]
        == proof["session"]
        == session["binding"]["session"]
        == pair["split"]["session"]
        and registered["development"] == pair["split"]["development"]
        and registered["excluded"] == pair["split"]["excluded"],
        "PLAN",
    )
    paths = session["paths"]
    for role, entry in zip(ROLES, trace.entries, strict=True):
        arm = pair["arms"][role]
        evidence = proof["arms"][role]
        require(
            entry["label"] == role
            and entry["kind"] == DOMAIN
            and entry["productive_apply"] is False
            and entry["parameters"] == arm["parameters"]["policy"]
            and entry["request_digest"] == arm["parameters"]["request"]
            and registered[role]
            == arm["experiment_id"]
            == ids[role]
            == evidence["sl04"]["experiment_id"]
            and evidence["sl04"]["experiment_identity"] == arm["identity"]
            and paths[role]["role"] == evidence["observations"]["role"] == role
            and digest(paths[role]) == evidence["observations"]["path"],
            "ROLE",
        )
    require(
        paths["original"]["role"] == "original" and paths["original"]["status"] == "COMPLETE",
        "REFERENCE",
    )
    return dict(
        session=registered["session"],
        baseline=ids["baseline"],
        candidate=ids["candidate"],
        dataset=ids["dataset"],
        split=ids["split"],
        review=pair["review_ref"],
        question=pair["arms"]["baseline"]["parameters"]["question"],
        evaluator=ids["evaluator"],
        trace=ids["trace"],
        source=source,
        paths={k: digest(paths[k]) for k in (*ROLES, "original")},
        measurements=digest(comparison),
        forecast=digest(forecast),
        robustness=digest(proof),
        costs={
            k: arm["identity"][k + "_digest"]
            for k in ("fee_model", "slippage_model", "funding_model")
        },
        target="CANDIDATE_MINUS_BASELINE_NET_SIGN_ZERO_TIE",
        currency=pair["split"]["currency"],
        horizon=dict(forecast_seconds=primary, account_end=pair["split"]["last_recorded_point"]),
    )


def direction(delta):
    return "WIN" if delta > 0 else "LOSS" if delta < 0 else "TIE"


def choices(comparison, forecast, primary):
    """Independently recover the signed estimate from completed, same-side cash flows."""
    history = []
    records = {}
    rows = [r for r in comparison["rows"] if r["cohort"] == "COMMON_EXIT"]
    for row, source in zip(forecast["horizons"][str(primary)]["rows"], rows, strict=True):
        frozen = row["frozen"]["body"]
        p = frozen["entry"]
        key = p["decision"]
        nominal = D(p["nominal"])
        require(
            key == source["decision"]
            and key not in records
            and row["fill"] == source["stamp"] > p["observed"] == source["observed"]
            and nominal == abs(D(source["target"])) * D(comparison["unit"]) * D(source["mark"])
            and p["side"] == ("LONG" if D(source["target"]) > 0 else "SHORT")
            and frozen["horizon_seconds"] == primary,
            "DECISION",
        )
        prior = [v for v in history if v["side"] == p["side"] and v["known"] < p["observed"]]
        estimate = sum(x["fraction"] for x in prior) / len(prior) * nominal if prior else None
        choice = None if estimate is None else "TURN" if estimate > 0 else "CLOSE"
        actual = row["choices"]["base"]
        require(
            [v["decision"] for v in prior] == [v["decision"] for v in frozen["training"]]
            and actual["candidate"] == choice
            and actual["baseline"] == "TURN"
            and actual["read_net_quote"] == (str(estimate) if prior else None),
            "FORECAST",
        )
        window = source["windows"][str(primary)]
        item = dict(
            decision=key,
            freeze=row["frozen"]["sha256"],
            observed=p["observed"],
            fill=row["fill"],
            side=p["side"],
            nominal=str(nominal),
            parents=[x["decision"] for x in prior],
            estimate=actual["read_net_quote"],
            choice=choice,
            window=window["status"],
            status="INSUFFICIENT_EVIDENCE",
            reason="NO_FORECAST" if not prior else window["status"],
        )
        if window["status"] == "MEASURED":
            hold, close, turn = (D(window["flows"][k]) for k in "HSU")
            difference = turn - close
            require(
                window["known_at"] > row["fill"]
                and difference == D(window["turn_minus_exit"])
                and close - hold == D(window["exit_minus_hold"]),
                "OUTCOME",
            )
            history.append(
                dict(
                    decision=key,
                    side=p["side"],
                    known=window["known_at"],
                    fraction=difference / nominal,
                )
            )
            item.update(
                known=window["known_at"],
                exit_minus_hold=str(close - hold),
                turn_minus_close=str(difference),
            )
            if choice:
                delta = -difference if choice == "CLOSE" else D(0)
                require(delta == D(row["scores"]["base"]["delta"]), "DELTA")
                item.update(
                    status=direction(delta), delta=str(delta), reason="ISOLATED_WINDOW_ONLY"
                )
        records[key] = item
    return records


def cost(fill, unit, rate, symbol):
    require(
        all(
            fill.get(k) is not None
            for k in ("fee", "slippage_cost", "notional", "mark_price", "fill_price", "quantity")
        ),
        "COST_MISSING",
    )
    qty = D(fill["quantity"])
    amount = D(fill["notional"])
    fee = D(fill["fee"])
    side = fill["side"]
    sign = 1 if side == "BUY" else -1
    slip = sign * (amount - qty * unit * D(fill["mark_price"]))
    require(
        side in ("BUY", "SELL")
        and fill["instrument_id"] == symbol
        and qty > 0
        and amount > 0
        and unit > 0
        and rate >= 0
        and D(fill["fill_price"]) == amount / (qty * unit)
        and fee == amount * rate
        and D(fill["slippage_cost"]) == max(D(0), slip),
        "COST",
    )
    return sign * qty, -sign * amount - fee, fee


def verify_action(role, row, event, decisions, position, last, started):
    """Derive the permitted action from the pre-fill evidence and this account's own state."""
    expected = "HOLD"
    if not position:
        expected = "PAUSED"
    elif last:
        expected = "VALUE_BEFORE_ACTION"
    elif row["role"] == "EXIT":
        require(event["decision"] == row["decision"] and D(row["old"]) == position, "EXIT")
        if role == "original":
            expected = "TURN"
        elif row["cohort"] != "COMMON_EXIT":
            expected = "VETO_PENDING"
        else:
            decision = decisions[row["decision"]]
            if decision["choice"] is None:
                expected = (
                    "NO_FORECAST"
                    if started and role == "candidate"
                    else "TURN"
                    if started
                    else "PREFIX"
                )
            else:
                started = True
                expected = "TURN" if role == "baseline" else decision["choice"]
            if role == "candidate":
                require(
                    event["signal"]["frozen"] == decision["freeze"]
                    and event["signal"]["read_net_quote"] == decision["estimate"],
                    "SIGNAL",
                )
    require(
        event["action"] == expected and ("fill" in event) == (expected in ("PREFIX", "TURN")),
        "ACTION",
    )
    return started


def ledger(path, comparison, pair, decisions, stress_arm=None):
    """Reconcile every mark using the kernel's operation order and every settled cash flow separately."""
    role = path["role"]
    bindings = pair["bindings"]
    contract = bindings["market_context_contract"]["contract"]
    initial = D(bindings["portfolio"]["initial"])
    unit = D(comparison["unit"])
    rate = D(comparison["fee_rate"])
    symbol = comparison["instrument"]
    require(
        contract["contract_type"] == "linear"
        and symbol == contract["symbol"]
        and unit == D(contract["contract_size"])
        and rate == D(bindings["fee_model"]["rate"])
        and comparison["currency"]
        == bindings["portfolio"]["currency"]
        == contract["quote_currency"],
        "TERMS",
    )
    first = comparison["bookings"][0]
    position = D(first["change"])
    entry = D(first["price"])
    cash = D(first["net"])
    fees = D(first["fee"])
    turnover = D(first["notional"])
    require(
        position
        and fees == rate * turnover
        and cash == (turnover if position < 0 else -turnover) - fees
        and D(first["funding"]) == 0
        and turnover / (abs(position) * unit) == entry,
        "OPEN",
    )
    fills = [first["fill"]]
    gross = D(0)
    started = False
    seen = {}
    hits = []
    waiting = []
    residual = Counter()
    events = path["events"]

    def book(f, at, target):
        nonlocal position, entry, fees, gross, cash, turnover
        size, change, fee = cost(f, unit, rate, symbol)
        require(
            f["fill_id"] not in fills
            and f["event_time_unix"] == at
            and position + size == target
            and position * size < 0
            and position * target <= 0
            and f["reduce_only"] == (target == 0),
            "FILL",
        )
        fills.append(f["fill_id"])
        turnover += D(f["notional"])
        price = D(f["fill_price"])
        gross += (price - entry) * (position * unit)
        fees += fee
        cash += change
        position, entry = target, price

    def check(a, mark):
        floating = (mark - entry) * (position * unit)
        equity = initial + gross + floating - fees
        require(
            a.get("funding") is not None
            and D(a["funding"]) == 0
            and D(a["position"]) == position
            and D(a["floating"]) == floating
            and D(a["realized"]) == gross
            and D(a["fees"]) == fees
            and D(a["equity"]) == equity
            and a["fills"] == len(fills)
            and D(a["free"]) + D(a["booked_margin"]) == equity
            and D(a["maintenance"]) < equity
            and (bool(position) == (a["stop"] is not None))
            and a["stop_crossed"] is bool(position and (mark - D(a["stop"])) * position <= 0),
            "LEDGER",
        )
        residual[str((initial + cash + mark * position * unit - equity).normalize())] += 1

    check(path["opening"], D(first["mark"]))
    for i, e in enumerate(events):
        before = events[i - 1]["account"] if i else path["opening"]
        require(
            e["prior_stop_crossed"]
            is bool(position and (D(e["mark"]) - D(before["stop"])) * position <= 0),
            "PROTECTION",
        )
        r = comparison["rows"][i]
        require(
            e["index"] == i and e["observed"] == r["observed"] and D(r["mark"]) == D(e["mark"]),
            "CLOCK",
        )
        for w in e["waiting"]:
            require(position and w["reasons"] and D(w["at"]) <= D(str(e["observed"])), "WAIT")
            check(w["account"], D(w["mark"]))
            if w["account"]["stop_crossed"]:
                waiting.append(w["source"])
        started = verify_action(
            role, r, e, decisions, position, i == len(comparison["rows"]) - 1, started
        )
        if e["prior_stop_crossed"]:
            hits.append(r["decision"])
        if r["role"] == "EXIT":
            seen[r["decision"]] = e["action"]
        if "fill" in e:
            book(e["fill"], r["stamp"], D(r["target"]))
            original = comparison["bookings"][len(fills) - 1]
            require(
                fills[-1] == original["fill"] and fees == D(original["fees_total"]), "ORIGINAL_FILL"
            )
        elif e["action"] == "CLOSE":
            book(e["confirmation"]["fill"], r["stamp"], D(0))
        check(e["account"], D(r["mark"]))
        if position:
            require(D(e["known"]) < D(str(e["deadline"])) == D(str(r["deadline"])), "FUNDING")
    require(
        len(fills) == path["activity"]["fills"]
        and (path["terminal"] is not None) == (path["status"] == "COMPLETE"),
        "COVERAGE",
    )
    booked = len(fills)
    if path["terminal"]:
        require(
            len(events) == len(comparison["rows"])
            and path["terminal_observed"] == events[-1]["observed"],
            "END",
        )
        if position:
            book(path["terminal"]["fill"], path["terminal_observed"], D(0))
        require(
            not position
            and cash == D(path["net"]) == D(path["terminal"]["equity"]) - initial
            and initial + gross - fees == D(path["terminal"]["equity"]),
            "SETTLED",
        )
    else:
        require(path["net"] is None and events[-1]["action"] == path["status"], "UNFINISHED")
    if stress_arm is not None:
        details = stress_arm["details"]
        require(
            fills == [x["fill"] for x in details["executions"]]
            and D(details["turnover"]) == turnover
            and D(details["fees"]) == fees
            and details["net"] == path["net"]
            and details["stop_observations"] == len(hits),
            "STRESS",
        )
    return dict(
        role=role,
        status=path["status"],
        net=path["net"],
        turnover=str(turnover),
        fees=str(fees),
        gross=str(gross),
        funding="0",
        remaining=str(position),
        booked=booked,
        fills=fills,
        packets=len(events),
        waits=sum(len(e["waiting"]) for e in events),
        stop_observations=hits,
        waiting_stop_observations=waiting,
        mark_cash_residuals=dict(residual),
        actions=seen,
    )


def pair_check(claim, spec, session, proof):
    """Use SL06's pair stage. Its scoring stage requires scores even for rejected pairs."""
    comparison = proof["comparison"]
    central = comparison["sl05"]
    stress.sl05.validate_canonical_comparison_result_v1(central)
    require(
        central["left_experiment_id"] == claim["baseline"]
        and central["right_experiment_id"] == claim["candidate"]
        and spec["session"] == claim["session"]
        and comparison["decision"] == "COMPARISON_REJECTED"
        and comparison["ranking"] is None
        and comparison["reasons"]
        and comparison["productive_apply_authorized"] is False
        and sl06.AUTONOMOUS_CHAMPION_SWAP is False,
        "RANKING",
    )
    a, b = [stress.candidate(proof["arms"][role], spec, session) for role in ROLES]
    pairs, comparable, rejected = sl06._compare_challengers(
        champion=a,
        champion_id=claim["baseline"],
        challengers=[b],
        challenger_ids=[claim["candidate"]],
        created_at=central["created_at"],
        compatibility_contract=None,
    )
    require(
        len(pairs) == len(comparable) + len(rejected) == 1
        and all(
            pairs[0][key] == central[key]
            for key in ("comparison_identity", "overall_comparability", "rejection_reasons")
        ),
        "PAIR",
    )
    return dict(
        schema=sl06.SCHEMA_VERSION,
        stage="PAIR_ONLY",
        pair=pairs[0],
        champion=claim["baseline"],
        challenger=claim["candidate"],
        original=claim["paths"]["original"],
        status=sl06.DISPOSITION_REJECTED_COMPARABILITY if rejected else "INSUFFICIENT_EVIDENCE",
        exclusions=comparison["reasons"],
        scores=None,
        ranking=None,
        swapped=False,
    )


def casebook(pair, accounts, decisions, archive, cases):
    split = pair["split"]
    excluded = {x["decision"]: x["reason"] for x in split["excluded"]}
    require(
        list(decisions) == split["development"]
        and len(excluded) == len(split["excluded"])
        and not set(decisions).intersection(excluded),
        "POPULATION",
    )
    rows = []
    for key, source in zip([*decisions, *excluded], archive["records"], strict=True):
        historical = cases[source["parent"]]
        verdict = historical["verdict"]
        ev = verdict["evaluation"]
        require(
            historical["session"] == split["session"]
            and historical["chain"] == source["chain"]
            and historical["case"] == source["case"]
            and historical["closing_decision"] == key
            and ev["mechanism_status"] == "PASS"
            and ev["economic_status"] == "BLOCKED"
            and verdict["scope"] == "ARCHIVED_ONLY",
            "HISTORICAL_RECEIPT",
        )
        item = (
            decisions[key]
            if key in decisions
            else dict(decision=key, status="INADMISSIBLE", reason=excluded[key])
        )
        actions = {k: a["actions"].get(key, "PATH_ENDED") for k, a in accounts.items()}
        require(actions["original"] == "TURN", "ORIGINAL")
        rows.append(
            dict(
                **item,
                actions=actions,
                reached=actions["candidate"] in ("TURN", "CLOSE"),
                historical=dict(
                    parent=source["parent"],
                    chain=source["chain"],
                    scope="self_learning",
                    archived=ev,
                    selection=source["status"],
                ),
            )
        )
    return rows


def net_effect(accounts, session):
    base, new = (accounts[k] for k in ROLES)
    if base["net"] is None or new["net"] is None:
        require(session["comparison"]["status"] == "UNPAIRED", "MISSING_ENDPOINT")
        return dict(status="INSUFFICIENT_EVIDENCE", reason="NO_COMMON_END", delta=None)
    delta = D(new["net"]) - D(base["net"])
    require(
        session["comparison"]["status"] == "DIAGNOSTIC_ONLY"
        and delta == D(session["comparison"]["delta"]),
        "ACCOUNT_DELTA",
    )
    saved = D(base["fees"]) - D(new["fees"])
    return dict(
        status="DIAGNOSTIC_ONLY",
        direction=direction(delta),
        delta=str(delta),
        fees_saved=str(saved),
        before_fees=str(delta - saved),
        economic_confirmation="BLOCKED",
    )


def judge(pair, claim, trace, receipt, spec, comparison, forecast, session, proof, cases):
    mechanism = validate_receipt(receipt, claim, trace)
    match = pair_check(claim, spec, session, proof)
    decisions = choices(comparison, forecast, claim["horizon"]["forecast_seconds"])
    accounts = {
        role: ledger(session["paths"][role], comparison, pair, decisions, proof["arms"].get(role))
        for role in ("original", *ROLES)
    }
    rows = casebook(pair, accounts, decisions, proof["history"], cases)
    protection = {
        k: dict(
            status="UNRESOLVED",
            stop_observations=len(a["stop_observations"]),
            wait_observations=len(a["waiting_stop_observations"]),
            reason="NO_INDEPENDENT_STOP_OR_SAFETY_REFERENCE",
        )
        for k, a in accounts.items()
    }
    judgements = dict(
        mechanism=mechanism,
        decision_fidelity=dict(
            status="REPLAY_MATCH",
            scope="REGISTERED_POLICY_ONLY",
            excluded=pair["split"]["excluded"],
            counts={k: dict(Counter(a["actions"].values())) for k, a in accounts.items()},
        ),
        protection=dict(status="UNRESOLVED", accounts=protection),
        execution=dict(
            status="PAPER_RECONCILED",
            scope="OBSERVED_PREFIX_AND_SEPARATE_END_VALUATION",
            accounts={
                k: dict(
                    status=a["status"],
                    booked=a["booked"],
                    end_valuation=len(a["fills"]) - a["booked"],
                    fills=digest(a["fills"]),
                    fees=a["fees"],
                    funding=a["funding"],
                    turnover=a["turnover"],
                )
                for k, a in accounts.items()
            },
        ),
        net_effect=net_effect(accounts, session),
    )
    return dict(
        claim=claim,
        match=match,
        accounts=accounts,
        cases=rows,
        judgements=judgements,
        gvef=receipt,
        authority="NONE",
        productive_apply_authorized=False,
    )


def learning_input(result, expected):
    """Return all exclusions and reversibly indexed observations. No training or state mutation."""
    require(digest(result) == expected, "RETURN_BINDING")
    claim = result["claim"]
    judgements = result["judgements"]
    match = result["match"]
    require(
        set(judgements)
        == {"mechanism", "decision_fidelity", "protection", "execution", "net_effect"}
        and match["champion"] == claim["baseline"]
        and match["challenger"] == claim["candidate"]
        and claim["baseline"] != claim["candidate"]
        and match["original"] == claim["paths"]["original"]
        and match["ranking"] is None
        and match["swapped"] is False
        and match["exclusions"]
        and result["authority"] == "NONE"
        and result["productive_apply_authorized"] is False
        and judgements["mechanism"]["economic_status"] == "BLOCKED",
        "FEEDBACK",
    )
    by_status = {}
    seen = set()
    for row in result["cases"]:
        key = row["decision"]
        status = row["status"]
        require(
            key not in seen and status in plans._rules()["evaluation"]["decisions"], "DUPLICATE"
        )
        seen.add(key)
        if status in ("WIN", "LOSS", "TIE"):
            require(row["window"] == "MEASURED" and direction(D(row["delta"])) == status, "LABEL")
        else:
            require("delta" not in row, "UNMEASURED")
        by_status.setdefault(status, []).append(
            dict(
                decision=key,
                source=digest(row),
                reason=row["reason"],
                reached=row["reached"],
                delta=row.get("delta"),
            )
        )
    return dict(
        recipient="SELF_LEARNING",
        scope="OFFLINE_RESEARCH_ONLY",
        session=claim["session"],
        question=claim["question"],
        review=claim["review"],
        source=digest(result),
        currency=claim["currency"],
        horizon=claim["horizon"],
        roles={k: claim[k] for k in ROLES},
        original=match["original"],
        judgements=judgements,
        excluded=match["exclusions"],
        outcomes=by_status,
        follow_up=dict(
            LOSS="REVIEW_MISSED_GAIN_AT_ORIGINAL_CLOCK",
            INSUFFICIENT_EVIDENCE="RETAIN_MISSING_REASON_FOR_INDEPENDENT_RETEST",
            INADMISSIBLE="EXCLUDE_FROM_FIT_AND_RETAIN_VETO_CHAIN",
            WIN="RECHECK_ON_UNSEEN_MATCHED_EXPOSURE",
            TIE="RETAIN_AS_ZERO_DELTA",
        )
        if by_status
        else {},
        status=match["status"],
        trainable=False,
        authority="NONE",
        productive_apply_authorized=False,
    )
