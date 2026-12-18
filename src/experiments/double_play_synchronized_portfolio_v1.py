"""I13. Reconcile a fixed two-member experiment before reading its portfolio metrics."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Context, Decimal as D, localcontext
from time import time

from src.experiments.canonical_experiment_identity_v1 import domain_separated_digest
from src.experiments import canonical_portfolio_learning_v1 as learning
from src.experiments import double_play_full_cycle_v1 as cycle
from src.experiments import double_play_portfolio_effect_v1 as effect
from src.experiments.double_play_comparison_lock_v1 import pin, stamp
from src.experiments.double_play_portfolio_v1 import digest, sealed, number
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    validate_contract_metadata_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1

VERSION = "double_play_synchronized_portfolio.i13.v1"
LIMITS = dict(
    authority="NONE",
    training_allowed=False,
    productive_apply_authorized=False,
    allocation_applied=False,
    search_allowed=False,
    independent_improvement=None,
)
paper = cycle.paper


def require(ok, reason):
    if not ok:
        raise ValueError("I13_" + reason)


def utc(at):
    require(stamp(at), "TIME")
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _contracts(profile):
    result = {}
    for symbol, row in profile["contracts"].items():
        c = ContractMetadataV1(
            **{
                k: v if k in ("symbol", "quote_currency", "contract_type") else number(v)
                for k, v in row.items()
            }
        )
        validate_contract_metadata_v1(c)
        require(
            c.to_dict() == row
            and c.symbol == symbol
            and c.quote_currency == profile["currency"]
            and c.contract_type == "linear",
            "CONTRACT",
        )
        result[symbol] = c
    require(
        result
        and set(result) == set(profile["instruments"].values()) == set(profile["taker"])
        and all(0 <= number(v) < 1 for v in profile["taker"].values()),
        "CONTRACT",
    )
    return result


def _consume(book, change):
    side = "asks" if change > 0 else "bids"
    need = abs(change)
    rest = []
    for price, qty in getattr(book, side):
        take = min(qty, need)
        need -= take
        if qty > take:
            rest.append((price, qty - take))
    require(not need, "SHARED_DEPTH")
    return replace(book, **{side: tuple(rest)})


def _member(account, key, plan, path, quote, order, book, terms, previous, final, booked):
    # One finalized instruction per point. No partial or ambiguous fills.
    old = paper.paths.signed(account)
    start = account.portfolio_state().equity
    require(
        set(order) == {"decision", "target", "stop", "allowance", "known", "experiment"}
        and order["known"] == quote["at"]
        and stamp(order["known"])
        and order["experiment"] == plan["identities"][key]["identity_digest"]
        and pin(order["decision"]),
        "DECISION",
    )
    e = dict(quote, decision=order["decision"], position=str(old))
    point = cycle.market(e, terms, account.contract, previous)
    point = replace(point, book=book, source=digest([path, key, e, order]))
    target = number(order["target"])
    change = target - old
    require(
        not target % account.contract.min_qty
        and (not final or not target)
        and (not change or old * target <= 0),
        "POSITION",
    )
    gross = old * point.unit * (point.mark - account.last_mark) if old else D(0)
    funding = quote["funding"]
    paid = -number(paper.settle(account, funding, point.stamp)) if funding is not None else D(0)
    account.mark_to_market(point.mark)
    paid_fee = impact = turnover = D(0)
    demand = {}
    result = None
    if change:
        book = _consume(book, change)
        account, result = paper.execute(account, point, target)
        require(result["status"] == "FILLED", "FILL")
        fill = result["fill"]
        turnover = number(fill["notional"])
        paid_fee = number(fill["fee"])
        impact = (turnover - abs(change) * point.unit * point.mark) * (1 if change > 0 else -1)
        demand[account.contract.symbol + "/" + fill["side"]] = str(abs(change))
    after = paper.snapshot(account)
    margin = number(after["margin"])
    equity = number(after["equity"])
    require(
        equity == start + gross - impact - paid_fee - paid
        and equity > 0
        and paper.paths.signed(account) == target,
        "CASH",
    )
    costs = order["allowance"]
    require(
        type(costs) is dict
        and set(costs) == {"closing_fee", "closing_slippage", "funding"}
        and all(number(v) >= 0 for v in costs.values()),
        "ALLOWANCE",
    )
    allowance = sum(number(v) for v in costs.values())
    if target:
        stop = number(order["stop"])
        loss = target * point.unit * (point.mark - stop) + allowance
        require(
            stop > 0 and not stop % account.contract.tick_size and loss > allowance >= 0, "STOP"
        )
    else:
        require(order["stop"] is None and not allowance and not margin, "FLAT")
        loss = D(0)
    # A new fill replaces the reservation. A mark alone never releases it.
    if change:
        booked = abs(target) * point.unit * point.mark * account.contract.initial_margin_rate
    held = booked + allowance
    require(max(held, margin + allowance) <= equity and loss <= equity, "MEMBER_BUDGET")
    allocation = plan["allocation"][key]
    record = dict(
        id=key,
        known=point.stamp,
        currency=plan["currency"],
        pool=plan["pool"],
        allocation=allocation,
        booked_margin=str(booked),
        held=str(held),
        loss=str(loss),
        turnover=str(turnover),
        demand=demand,
        cumulative_net=str(equity - number(allocation)),
        mark_gross=str(gross),
        fees=str(paid_fee),
        execution_cost=str(impact),
        funding_paid=str(paid),
        finalized=True,
        flat_reconciled=not target,
        account=after,
        execution=result,
        allowance=str(allowance),
        allowance_parts=costs,
        decision=point.decision,
        experiment=order["experiment"],
    )
    record["receipt"] = digest([path, record])
    return account, book, record


def _ledger(profile, plan, tape):
    keys = profile["priority"]
    contracts = _contracts(profile)
    require(
        len(keys) == len(set(keys)) == 2
        and set(keys)
        == set(profile["instruments"])
        == set(plan["allocation"])
        == set(plan["identities"])
        and "all" not in keys
        and plan["pool"] == profile["pool"]
        and plan["currency"] == profile["currency"]
        and plan["profile"] == digest(profile)
        and pin(plan["data"])
        and pin(plan["session"])
        and stamp(plan["start"])
        and stamp(plan["stride"])
        and stamp(plan["count"])
        and plan["count"] >= 2
        and len(tape) == plan["count"]
        and stamp(plan["issued"])
        and stamp(plan["phase_known"])
        and plan["issued"] <= plan["phase_known"] <= plan["start"]
        and set(plan["funding_due"]) == set(contracts),
        "PLAN",
    )
    due = plan["funding_due"].copy()
    require(all(paper.ns(v) > paper.ns(plan["start"]) for v in due.values()), "FUNDING")

    def fresh(key):
        return paper.paths.pc.ProductiveFuturesAccountingSessionV1(
            contracts[profile["instruments"][key]], number(plan["allocation"][key])
        )

    accounts = {arm: {k: fresh(k) for k in keys if k != arm} for arm in ["all", *keys]}
    frames = []
    seen = set()
    previous = paper.ns(plan["issued"])
    for i, raw in enumerate(tape):
        at = plan["start"] + i * plan["stride"]
        require(
            set(raw) == {"orders", "quotes", "session", "data", "pool", "currency"}
            and all(raw[k] == plan[k] for k in ("session", "data", "pool", "currency"))
            and set(raw["orders"]) == set(keys)
            and set(raw["quotes"]) == set(contracts),
            "FRAME",
        )
        books = {}
        depth = {}
        for sym, c in contracts.items():
            q = raw["quotes"][sym]
            require(
                set(q)
                == {
                    "at",
                    "known",
                    "mark",
                    "mark_time",
                    "book",
                    "book_time",
                    "expires",
                    "funding",
                    "symbol",
                    "source",
                }
                and q["symbol"] == sym
                and stamp(q["at"])
                and stamp(q["known"])
                and q["at"] == q["known"] == at
                and pin(q["source"])
                and q["source"] not in seen
                and previous < paper.ns(q["book_time"])
                and previous < paper.ns(q["mark_time"]),
                "GRID",
            )
            seen.add(q["source"])
            f = q["funding"]
            if f is not None:
                require(
                    previous < paper.ns(f["event"]) == paper.ns(due[sym]) <= paper.ns(at), "FUNDING"
                )
                due[sym] = f["next"]
            require(paper.ns(due[sym]) > paper.ns(at), "FUNDING")
            book = paper.PaperBookV1.from_okx_v1(q["book"], tick=c.tick_size, lot=c.min_qty)
            books[sym] = book
            for side, levels in (("BUY", book.asks), ("SELL", book.bids)):
                depth[sym + "/" + side] = str(sum(size for _, size in levels))
        for order in raw["orders"].values():
            require(order["decision"] not in seen, "REUSE")
            seen.add(order["decision"])
        market = digest(raw["quotes"])
        arms = {}
        for arm, wallets in accounts.items():
            available = books.copy()
            members = {}
            path = [plan["session"], at, market, arm]
            for k, account in wallets.items():
                sym = account.contract.symbol
                terms = dict(
                    session=plan["session"], taker=profile["taker"][sym], funding_due=due[sym]
                )
                wallets[k], available[sym], members[k] = _member(
                    account,
                    k,
                    plan,
                    path,
                    raw["quotes"][sym],
                    raw["orders"][k],
                    available[sym],
                    terms,
                    previous,
                    i == len(tape) - 1,
                    number(frames[-1]["arms"][arm]["members"][k]["booked_margin"]) if i else D(0),
                )

            def total(field):
                return sum(number(m[field]) for m in members.values())

            equity = number(plan["initial"]) + total("cumulative_net")
            held = total("held")
            branch = dict(
                members=members,
                market=market,
                removed=None if arm == "all" else arm,
                reserved=str(held),
                free=str(equity - held),
                equity=str(equity),
                loss=str(total("loss")),
            )
            branch["receipt"] = digest([path, branch])
            arms[arm] = branch
        frames.append(
            dict(
                time=at,
                market=market,
                pool=plan["pool"],
                currency=plan["currency"],
                depth=depth,
                arms=arms,
            )
        )
        previous = paper.ns(at)
    return dict(
        plan=digest(plan),
        profile=plan["profile"],
        authority="NONE",
        session=plan["session"],
        closed_at=at,
        complete=True,
        frames=frames,
    )


def _identity(plan, profile, key, prior):
    identity = plan["identities"][key]
    learning.validate_canonical_experiment_identity_v1(identity)
    sources = dict(
        dataset=plan["data"],
        portfolio=plan["profile"],
        fee_model=digest(profile["taker"]),
        slippage_model=profile["slippage_model"],
        funding_model=profile["funding_model"],
        risk_policy=profile["risk_policy"],
    )
    require(
        all(
            pin(v) and identity[k + "_digest"] == domain_separated_digest(k, {"source_digest": v})
            for k, v in sources.items()
        )
        and prior["strategy"] == identity["strategy_identity"]
        and prior["parameters"] == identity["strategy_params_digest"]
        and prior["core"] == identity["trading_decision_core_digest"],
        "IDENTITY",
    )
    return learning.derive_experiment_id_v1(identity["identity_digest"])


def _consumer(profile, reg, trial, measurement, known):
    plan, ledger = trial["plan"], trial["ledger"]
    paired = measurement["paired"]["body"]
    (pair,) = paired["pairs"]
    # No numerical substitute for either an unknown correlation or an invalid comparison.
    if not measurement["feasible"] or pair["correlation"] is None:
        return None
    ids = {}
    members = []
    refs = []
    records = {}
    initial = number(plan["initial"])
    for key in sorted(plan["allocation"]):
        prior = reg["single_receipts"][key]
        ids[key] = _identity(plan, profile, key, prior)
        allocation = number(plan["allocation"][key])
        candidate = learning.ComparisonCandidateV1(
            experiment_identity=plan["identities"][key],
            experiment_id=ids[key],
            metric_definitions=learning.METRIC_DEFINITION_VERSION,
            robustness_suite_version=learning.ROBUSTNESS_SUITE_VERSION,
            time_horizon=dict(start=utc(plan["start"]), end=utc(ledger["closed_at"])),
            market_universe=sorted(profile["contracts"]),
        )
        rows = [f["arms"]["all"]["members"][key] for f in ledger["frames"]]
        members.append(
            learning.PortfolioMemberV1(
                candidate=candidate,
                weight=float(allocation / initial),
                strategy_layer=learning.StrategyLayerObservationV1(**prior["observation"]),
                marginal_risk=float(paired["contributions"][key]["additional_drawdown"]),
                risk_contribution=float(
                    max(number(r["loss"]) for r in rows) / number(plan["loss_limit"])
                ),
                fee_drag=float(sum(number(r["fees"]) for r in rows) / initial),
                slippage=float(sum(number(r["execution_cost"]) for r in rows) / initial),
            )
        )
        records[ids[key]] = dict(
            identity=plan["identities"][key],
            prior=prior,
            ledger=digest(ledger),
            component=key,
            paired=measurement["paired"]["sha256"],
        )
        refs.append(dict(kind="EXPERIMENT_RECORD", ref=ids[key], digest=digest(records[ids[key]])))
    obs = learning.PairwiseObservationV1(
        ids[pair["left"]], ids[pair["right"]], float(pair["correlation"]), float(pair["covariance"])
    )
    request = learning.CanonicalPortfolioLearningRequestV1(
        members=members,
        pairwise=[obs],
        diversification=float(paired["effective_members"]),
        concentration=float(paired["max_weight"]),
        portfolio_drawdown=-float(paired["drawdown"]),
        turnover=float(number(paired["turnover"]) / initial),
        capacity=float(1 - number(measurement["arms"]["all"]["peak_depth"])),
        allocation_stability=float(
            all(
                f["arms"]["all"]["members"][k]["allocation"] == a
                for f in ledger["frames"]
                for k, a in plan["allocation"].items()
            )
        ),
        policy=learning.PortfolioPolicyV1(**profile["policy"]),
        evidence_refs=refs,
        created_at=utc(known),
    )
    result = learning.canonical_record_payload_v1(
        learning.build_canonical_portfolio_learning_v1(request)
    )
    learning.validate_canonical_portfolio_learning_v1(result)
    require(
        not result["applied_allocation"]
        and not result["portfolio_learning_has_runtime_authority"]
        and result["strategy_and_portfolio_optimization_separated"],
        "AUTHORITY",
    )
    return dict(record=result, experiments=records)


def statement(plan, ledger):
    """Expected projection of the separately attested common-account statement."""
    return dict(
        account=plan["pool"],
        currency=plan["currency"],
        session=plan["session"],
        plan=digest(plan),
        closed_at=ledger["closed_at"],
        points=[
            dict(
                at=f["time"],
                market=f["market"],
                depth=f["depth"],
                arms={
                    k: dict(
                        equity=v["equity"],
                        reserved=v["reserved"],
                        free=v["free"],
                        loss=v["loss"],
                        components={
                            key: dict(
                                account=m["account"],
                                booked_margin=m["booked_margin"],
                                allowance_parts=m["allowance_parts"],
                                held=m["held"],
                                loss=m["loss"],
                                decision=m["decision"],
                                demand=m["demand"],
                                execution=m["execution"],
                            )
                            for key, m in v["members"].items()
                        },
                    )
                    for k, v in f["arms"].items()
                },
            )
            for f in ledger["frames"]
        ],
    )


def evaluate(
    spec, observations, statements, *, trusted_spec, trusted_observations, trusted_statements, known
):
    """Only callers with separately authenticated protocol, tapes and custody records."""
    with localcontext(Context()):
        require(
            stamp(known)
            and known <= time()
            and digest(spec) == trusted_spec
            and digest(observations) == trusted_observations
            and digest(statements) == trusted_statements,
            "SEAL",
        )
        reg = spec["protocol"]
        profile = spec["profile"]
        require(
            set(spec) == {"protocol", "profile", "plans"}
            and reg["authority"] == "NONE"
            and pin(reg["hypothesis"])
            and profile["reservation"] == "INITIAL_AT_FILL_PLUS_ALLOWANCE"
            and type(profile["priority"]) is list
            and all(type(k) is str and k.strip() for k in profile["priority"])
            and stamp(reg["count"])
            and stamp(reg["stride"])
            and set(profile)
            == {
                "reservation",
                "contracts",
                "instruments",
                "priority",
                "taker",
                "currency",
                "pool",
                "allocation",
                "loss_limit",
                "risk_policy",
                "slippage_model",
                "funding_model",
                "policy",
            }
            and set(reg)
            == {
                "profile",
                "hypothesis",
                "stride",
                "count",
                "parameters",
                "pool",
                "allocation",
                "loss_limit",
                "currency",
                "authority",
                "issued",
                "attempts",
                "phases",
                "single_receipts",
                "bounds",
                "plans",
            }
            and set(profile["priority"]) == set(reg["allocation"])
            and reg["profile"] == digest(profile)
            and pin(profile["pool"])
            and reg["currency"] == profile["currency"] in ("USD", "USDT")
            and reg["allocation"] == profile["allocation"]
            and reg["loss_limit"] == profile["loss_limit"]
            and number(reg["loss_limit"]) > 0
            and stamp(reg["issued"])
            and stamp(reg["attempts"])
            and set(reg["plans"]) == set(spec["plans"]) == set(observations) == set(statements)
            and set(reg["single_receipts"]) == set(reg["allocation"]),
            "SCOPE",
        )
        # Even a blocked or constant path must have an explicit, valid policy.
        learning._canonicalize_policy(learning.PortfolioPolicyV1(**profile["policy"]))
        trials = {}
        seen = set()
        for prior in reg["single_receipts"].values():
            require(
                stamp(prior["known"])
                and pin(prior["source"])
                and prior["source"] not in seen
                and digest({k: v for k, v in prior.items() if k != "source"}) == prior["source"],
                "PRIOR",
            )
            seen.add(prior["source"])
        for name, plan in spec["plans"].items():
            require(
                set(plan)
                == {
                    "profile",
                    "hypothesis",
                    "stride",
                    "count",
                    "parameters",
                    "pool",
                    "allocation",
                    "loss_limit",
                    "currency",
                    "issued",
                    "trial",
                    "session",
                    "phase",
                    "initial",
                    "start",
                    "phase_known",
                    "rule",
                    "funding_due",
                    "data",
                    "identities",
                }
                and digest(plan) == reg["plans"][name]
                and plan["trial"] == name
                and plan["profile"] == reg["profile"]
                and plan["pool"] == reg["pool"]
                and plan["allocation"] == reg["allocation"]
                and plan["loss_limit"] == reg["loss_limit"]
                and plan["parameters"] == reg["parameters"],
                "VARIANT",
            )
            ids = [_identity(plan, profile, k, p) for k, p in reg["single_receipts"].items()]
            require(len(set(ids)) == 2, "IDENTITY")
            # No changes across phases other than the registered dataset.
            stable = {
                key: {
                    k: v
                    for k, v in identity.items()
                    if k not in ("dataset_digest", "identity_digest", "integrity")
                }
                for key, identity in plan["identities"].items()
            }
            if not trials:
                baseline = digest(stable)
            require(digest(stable) == baseline, "DRIFT")
            tape = observations[name]
            receipt = statements[name]
            ledger = _ledger(profile, plan, tape)
            require(
                set(receipt) == {"statement", "source", "known", "reconciled"}
                and pin(receipt["source"])
                and receipt["reconciled"] is True
                and stamp(receipt["known"])
                and ledger["closed_at"] <= receipt["known"] <= known
                and digest(statement(plan, ledger)) == digest(receipt["statement"]),
                "ACCOUNT",
            )
            proofs = [receipt["source"], plan["session"], plan["data"]]
            for f in tape:
                proofs.extend(q["source"] for q in f["quotes"].values())
                proofs.extend(o["decision"] for o in f["orders"].values())
            require(len(set(proofs)) == len(proofs) and not seen.intersection(proofs), "REUSE")
            seen.update(proofs)
            ledger["independent_receipt"] = digest(receipt)
            trials[name] = dict(plan=plan, ledger=ledger)
        measured = effect.evaluate(
            reg, trials, trusted_protocol=digest(reg), trusted_trials=digest(trials)
        )
        body = measured["body"]
        reports = {
            k: _consumer(profile, reg, t, body["results"][k], known)
            if not body["edge_parameters"]
            else None
            for k, t in trials.items()
        }
        status = body["status"]
        if any(not r or r["record"]["gate_failures"] for r in reports.values()):
            status = "BLOCKED"
        result = sealed(
            dict(
                schema=VERSION,
                inputs=deepcopy(dict(spec=spec, observations=observations, statements=statements)),
                protocol=trusted_spec,
                observations=trusted_observations,
                statements=trusted_statements,
                ledgers={k: t["ledger"] for k, t in trials.items()},
                measured=measured,
                portfolio=reports,
                known=known,
                status=status,
                **LIMITS,
            )
        )
        require(
            digest(spec) == trusted_spec
            and digest(observations) == trusted_observations
            and digest(statements) == trusted_statements,
            "SOURCE",
        )
        return result


def deliver(index, report, *, trusted, cutoff):
    """Read-only portfolio and Meta feedback. The original measurements stay in the report."""
    b = report["body"]
    require(
        report["sha256"] == trusted == digest(b)
        and b["schema"] == VERSION
        and all(b[k] == v for k, v in LIMITS.items())
        and b["status"] in ("BLOCKED", "DIAGNOSTIC_ONLY")
        and stamp(cutoff)
        and b["known"] <= cutoff <= time(),
        "RETURN",
    )
    require(set(report) == {"body", "sha256"} and "inputs" in b, "RETURN")
    replay = evaluate(
        **b["inputs"],
        trusted_spec=b["protocol"],
        trusted_observations=b["observations"],
        trusted_statements=b["statements"],
        known=b["known"],
    )
    require(replay["sha256"] == trusted, "REPLAY")
    # Resolve both receipts before committing either one to the caller's index.
    pending = dict(index)
    routes = {}
    for purpose in ("PORTFOLIO", "SEARCH_DECISION"):
        expected = effect.feedback.intake(
            {},
            trusted,
            purpose,
            b["measured"]["sha256"],
            b["known"],
            cutoff,
            b["status"],
            "NO_SEARCH_OR_APPLY",
        )
        event = expected["event"]
        routes[purpose] = effect.feedback.receive(
            pending, event, trusted=digest(event), binding=event["binding"], cutoff=cutoff
        )
        require(digest(routes[purpose][0]) == digest(expected["receipt"]), "RECEIPT")
    index.update(pending)
    return routes
