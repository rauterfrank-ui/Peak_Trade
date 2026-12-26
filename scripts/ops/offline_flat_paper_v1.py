"""Isolated Paper comparison. Replay from the original prefix, never resume a mutable host."""

from dataclasses import replace
from decimal import Decimal as D, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from fractions import Fraction

from scripts.ops.offline_flat_originals_v1 import (
    checked,
    digest,
    followup,
    models,
    require,
    retain,
    study,
    tape_key,
    workspace,
)
from src.ops.master_v2_card_precheck_v1 import EntryCardV1, review_entry_cards_v1
from src.ops import instrument_card_stream_v1 as stream, slot_entry_review_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
    ZkpPaperEntryV1,
    paper_fill_fresh_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    ProductiveFuturesAccountingSessionV1 as Account,
    accounting_decimal_context_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import SimulatedFillInputV1

REPO = Path(__file__).resolve().parents[2]
ARMS = ("before", "after", "wait")


def decision_market(sample, previous):
    """Re-admit raw receipts at the review cut. Never move an exchange or capture clock."""
    m = sample.market
    rebuilt = bind_zkp_paper_market_v1(
        m.source_observations,
        policy=m.policy,
        slot=m.slot,
        observed_unix=sample.reviewed,
        original_bodies=m.original_bodies,
        previous_market=previous,
    )
    require(rebuilt == replace(m, observed_unix=sample.reviewed, funding_selection=None), "CUT")
    return replace(rebuilt, funding_selection=m.funding_selection)


def opening(session, candidate, model, sample, valid, limit):
    inp, card, review = candidate
    now = sample.reviewed
    m = card.market
    require(
        now < valid and sample.booked < valid and paper_fill_fresh_v1(m, sample.booked), "STALE"
    )
    attempts = []
    for _ in range(2):
        p = study.forecast(
            model, session.root.name, card, review, limit=limit, now=now, valid_until=valid
        )
        qty = D(p["card"]["body"]["quantity_contracts"])
        result = study.replay(
            inp, p, model, card, review, quantity=qty, session=session.root.name, at=now
        )
        decision = result.evidence.decision_outcome
        attempts.append(
            dict(
                quantity=str(qty),
                decision=decision,
                source=digest(p),
                replay=result.evidence.semantic_digest,
            )
        )
        row = dict(prediction=p, decision=decision, attempts=attempts)
        if decision not in ("enter_long", "enter_short"):
            return row, None
        require(
            p["choice"] == "ENTER" and (decision == "enter_long") == (p["plan"]["side"] == "BUY"),
            "SIDE",
        )
        original = card.budget["original_snapshot"]
        require(
            session.accounting.position is None
            and original["accounting"] == session.accounting.to_durable_dict()
            and stream.paper_budget_source_v1(lambda: session)(market=m, now=sample.booked)[
                "original_snapshot"
            ]
            == original,
            "ACCOUNT",
        )
        checks = {side: m.assess_opening_liquidity_v1(side=side) for side in ("BUY", "SELL")}
        cycle = SimpleNamespace(cycle_id=inp.replay_id, replay=result, decision_outcome=decision)
        proposal = session._prepare_fill(cycle, m, checks, lambda: sample.booked)
        fill = proposal.pop("fill", None)
        if fill is None:
            return dict(row, blocked=proposal["reason_codes"]), None
        if fill.quantity == qty:
            require(
                fill.side == p["plan"]["side"] and fill.event_time_unix == sample.booked, "FILL"
            )
            return dict(row, intent=proposal["intent"]), fill
        attempts[-1]["proposed"] = str(fill.quantity)
        if fill.quantity > limit or fill.quantity <= 0:
            break
        limit = fill.quantity
    return dict(row, blocked=["QUANTITY_RECHECK_REQUIRED"]), None


def closing(sample, position, source):
    m = sample.market
    p = position["prediction"]
    x = p["card"]["body"]["inputs"]
    entry = position["fill"]
    qty = D(entry["quantity"])
    side = "SELL" if entry["side"] == "BUY" else "BUY"
    book = m.book.execution_v1(side, qty)
    if book is None:
        return None
    price, turnover = book
    value = turnover * D(x["unit"])
    mark_value = qty * m.mark * D(x["unit"])
    return SimulatedFillInputV1(
        fill_id="offline-close-" + source,
        instrument_id=m.slot.native_id,
        side=side,
        quantity=qty,
        mark_price=m.mark,
        fill_price=price,
        fee=value * D(x["fee"]),
        slippage_cost=max(D(0), value - mark_value if side == "BUY" else mark_value - value),
        notional=value,
        reduce_only=True,
        event_time_unix=sample.booked,
    )


class Arm:
    entry_type = ZkpPaperEntryV1

    def entry_options(self, market):
        return {}

    def __init__(self, root, name, plan, first, model):
        self.base = root
        self.name = name
        self.plan = plan
        self.model = model
        self.account = None
        self.position = None
        self.issue = None
        self.pending = []
        self.outcomes = []
        self.previous = None
        self.episode = 0
        self.start(first)
        self.initial = self.peak = self.account.initial_equity
        self.drawdown = D(0)
        self.max_margin = D(0)
        self.losses = self.longest_loss_run = 0
        self.last_flat = self.initial

    def start(self, m):
        self.episode += 1
        (self.base / str(self.episode)).mkdir(parents=True)
        self.session = self.entry_type(
            root=self.base / str(self.episode) / self.name,
            repo=REPO,
            revision=self.plan["revision"],
            initial_market=m,
            slot=m.slot,
            duration=7200,
            **self.entry_options(m),
        )
        if self.account is not None:
            require(
                self.account.position is None and self.account.contract == self.session.contract,
                "REENTRY",
            )
            self.session.accounting = self.account
        self.account = self.session.accounting
        self.cards = stream.InstrumentCardStreamV1(
            root=self.session.root,
            bound=self.session.bound,
            lane_id=m.slot.lane_id,
            source_mode="PAPER",
            session_id=self.name,
            budget_source=stream.paper_budget_source_v1(lambda: self.session),
            ranking_bound=self.session.bound if self.session.ranked_assignment else None,
        )

    def step(self, sample, source):
        if self.issue:
            return dict(status=self.issue), None
        m = sample.market
        if self.position:
            self.account.mark_to_market(m.mark)
            if (
                self.account.portfolio_state().equity
                <= self.account.risk_state().maintenance_margin_required
            ):
                self.issue = "MARGIN_EXHAUSTED"
                return dict(status=self.issue), None
            p = self.position["prediction"]
            start = self.position["fill"]["event_time_unix"]
            deadline = p["card"]["body"]["inputs"]["deadline"]
            if m.trade_deadline != deadline or sample.booked >= deadline:
                self.issue = "FUNDING_OR_EXPIRY_UNRESOLVED"
            elif followup(sample, start, p["plan"]):
                fill = closing(sample, self.position, source)
                if fill is not None:
                    return dict(status="CLOSE", opening=self.position["source"]), fill
                self.issue = "DEPTH"
            elif sample.reviewed > start + p["holding_seconds"] + p["plan"]["max_lag"]:
                self.issue = "LATE"
            return dict(status=self.issue or "HOLD"), None
        if self.model is None:
            return dict(status="WAIT"), None
        if self.session is None:
            self.start(m)
        market = decision_market(sample, self.previous)
        self.previous = market
        card = self.cards.update_v1(market, now=sample.reviewed)
        with (
            self.cards.observe_v1(),
            slot_entry_review_v1.collect_offline_candidates_v1() as candidates,
        ):
            result = self.session.step_v1(
                market, clock=lambda: sample.reviewed, paper_card=(self.cards, card["version"])
            )
        self.cards.complete_v1(result)
        require(
            not result.get("fill") and self.account.position is None and len(candidates) <= 1,
            "ISOLATION",
        )
        row = dict(
            status=result["status"], original=result.get("decision_outcome"), card=card["version"]
        )
        if not candidates or row["original"] != "blocked":
            return row, None
        receipt = result["entry_review"]["entry_economics"]
        row["original_source"] = receipt["sha256"]
        require(
            row["original"] == "blocked" and not receipt["body"]["productive_entry_admitted"],
            "ORIGINAL",
        )
        if receipt["body"]["observed_side"] != self.model["plan"]["side"]:
            return dict(row, status="OTHER_DIRECTION"), None
        details, fill = opening(
            self.session,
            candidates[0],
            self.model,
            sample,
            card["valid_until_unix"],
            D(self.plan["limit"]),
        )
        return dict(row, status="OPEN" if fill else "FLAT", **details), fill

    def measure(self, sample):
        # The decision horizon starts at the cut, the account horizon at confirmed fill.
        m = sample.market
        remaining = []
        for prediction, bound, account in self.pending:
            start = prediction["card"]["body"]["decision_unix"]
            target = prediction["plan"]
            if followup(sample, start, target):
                budget = stream.paper_budget_source_v1(lambda: account)(
                    market=m, now=sample.reviewed
                )
                card = EntryCardV1(bound, m, budget)
                lane = m.slot.lane_id
                review = review_entry_cards_v1({lane: card}, now=sample.reviewed)[lane]
                try:
                    score = study.settle(prediction, digest(prediction), card, review)
                except ValueError as exc:
                    if str(exc) != "FLAT_STUDY_UNMEASURED":
                        raise
                    score = None
            elif sample.reviewed <= start + prediction["holding_seconds"] + target["max_lag"]:
                remaining.append((prediction, bound, account))
                continue
            else:
                score = None
            self.outcomes.append(
                dict(
                    source=digest(prediction),
                    known=sample.reviewed,
                    opportunity=score["measurement"] if score else None,
                    training_target=False,
                )
            )
        self.pending = remaining

    def apply(self, row, fill, m, source):
        if "prediction" in row:
            # Keep the hypothetical account separate from any actual simulated booking.
            context = SimpleNamespace(
                bound=self.session.bound,
                slot=m.slot,
                budget=self.session.budget,
                accounting=Account.from_durable_dict(self.account.to_durable_dict()),
            )
            self.pending.append((row["prediction"], self.session.bound, context))
        if fill:
            require(fill.fill_id not in self.account.fill_order, "DUPLICATE")
            self.account.apply_fill(fill)
            if row["status"] == "OPEN":
                self.position = dict(
                    source=source, prediction=row["prediction"], fill=fill.to_dict()
                )
            else:
                self.position = None
                self.session = None
                self.previous = None
        require((self.account.position is None) == (self.position is None), "POSITION")
        self.account.mark_to_market(m.mark)
        state = self.account.to_durable_dict()
        restored = Account.from_durable_dict(state)
        require(
            restored.portfolio_state() == self.account.portfolio_state()
            and restored.risk_state() == self.account.risk_state()
            and restored.fill_order == self.account.fill_order,
            "CURSOR",
        )
        equity = self.account.portfolio_state().equity
        risk = self.account.risk_state()
        self.max_margin = max(self.max_margin, risk.initial_margin_required)
        if self.position and equity < risk.initial_margin_required:
            self.issue = "MARGIN_SHORTFALL"
        if row["status"] == "CLOSE":
            self.losses = self.losses + 1 if equity < self.last_flat else 0
            self.longest_loss_run = max(self.longest_loss_run, self.losses)
            self.last_flat = equity
        self.peak = max(self.peak, equity)
        self.drawdown = max(self.drawdown, self.peak - equity)
        return state

    def report(self):
        state = self.account.portfolio_state()
        problem = self.issue or ("OPEN" if self.position else None)
        return dict(
            opportunities=self.outcomes,
            pending=[digest(item[0]) for item in self.pending],
            initial=str(self.initial),
            net=None if problem else str(state.equity - self.initial),
            drawdown=str(self.drawdown),
            peak_initial_margin=str(self.max_margin),
            longest_loss_run=self.longest_loss_run,
            measured=sum(o["opportunity"] is not None for o in self.outcomes),
            problem=problem,
            portfolio=state.to_dict(),
        )


@accounting_decimal_context_v1()
def replay(root, plan_key, development, name, samples, *, trusted):
    """Three independent portfolios. Retry from event zero after any interrupted publication."""
    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(
        name in plan["comparison"] + plan["replication"]
        and samples
        and samples[0].market.market_event_unix > plan["target"]["holdout"]
        and samples[-1].booked - samples[0].market.observed_unix <= 7200
        and tape_key(name, samples) == trusted,
        "HOLDOUT",
    )
    versions = models(root, plan_key, development)
    require(all(v["plan"] == plan["target"] for v in versions), "PLAN")
    return _replay_arms(root, plan_key, development, name, samples, trusted, plan, versions)


@accounting_decimal_context_v1()
def _replay_arms(
    root, plan_key, development, name, samples, trusted, plan, versions, *, journal=None
):
    """Shared accounting for an already admitted calendar and its exact model pair."""
    publish = journal.publish if journal else retain
    workspace(root)
    require(samples and tape_key(name, samples) == trusted, "HOLDOUT")
    address = root / name
    require(address.resolve() == address and address.parent == root, "ROOT")
    previous = None
    parent = publish(
        address / "session.json",
        dict(plan=plan_key, development=development, session=name, tape=trusted, authority="NONE"),
    )
    with TemporaryDirectory() as work:
        arms = {
            k: Arm(Path(work).resolve() / k, name, plan, samples[0].market, v)
            for k, v in zip(ARMS, (*versions, None), strict=True)
        }
        require(len({a.initial for a in arms.values()}) == 1, "CAPITAL")
        for i, sample in enumerate(samples):
            sample.verify(plan, previous)
            m = sample.market
            source = digest(sample.evidence())
            for arm in arms.values():
                arm.measure(sample)
            proposals = {k: a.step(sample, source) for k, a in arms.items()}
            proposals = {
                k: project(address / f"{i}.{k}.owner", row, fill, journal=journal)
                for k, (row, fill) in proposals.items()
            }
            rows = {
                k: dict(**row, fill=fill.to_dict() if fill else None)
                for k, (row, fill) in proposals.items()
            }
            decision = publish(
                address / f"{i}.decision", dict(parent=parent, sample=sample.evidence(), arms=rows)
            )
            states = {k: a.apply(*proposals[k], m, source) for k, a in arms.items()}
            parent = publish(address / f"{i}.account", dict(decision=decision, states=states))
            previous = sample
        reports = {k: a.report() for k, a in arms.items()}
    return publish(
        address / "result.json",
        dict(
            plan=plan_key,
            development=development,
            session=name,
            tape=trusted,
            start=samples[0].market.market_event_unix,
            end=samples[-1].booked,
            head=parent,
            count=len(samples),
            arms=reports,
            authority="NONE",
        ),
    )


def paired_delta(after, reference):
    """Align the two booked quote amounts before subtracting, including a carry digit."""
    a, b = D(after), D(reference)
    require(a.is_finite() and b.is_finite(), "AMOUNT")
    with localcontext() as ctx:
        ctx.prec = (
            max(a.adjusted(), b.adjusted()) - min(a.as_tuple().exponent, b.as_tuple().exponent) + 2
        )
        return a - b


def paired_margin(values, plan):
    """Compare mean minus uncertainty times standard error strictly to the minimum."""
    n = len(values)
    factor, minimum = D(plan["uncertainty"]), D(plan["minimum_delta"])
    require(
        n >= 2 and factor.is_finite() and factor > 0 and minimum.is_finite() and minimum >= 0,
        "DESIGN",
    )
    exact = [Fraction(x) for x in values]
    average = sum(exact) / n
    variance_of_mean = sum((x - average) ** 2 for x in exact) / (n * (n - 1))
    # Compare before rounding either square root. Squaring preserves the strict
    # ordering only after ruling out zero and negative headroom.
    headroom = average - Fraction(minimum)
    passed = headroom > 0 and headroom**2 > Fraction(factor) ** 2 * variance_of_mean
    with localcontext() as ctx:
        ctx.prec *= 2
        center = D(average.numerator) / D(average.denominator)
        error = (D(variance_of_mean.numerator) / D(variance_of_mean.denominator)).sqrt()
        lower = center - factor * error
    return dict(
        mean=str(+center), standard_error=str(+error), lower=str(+lower), above_minimum=passed
    )


@accounting_decimal_context_v1()
def evaluate(root, plan_key, development, results):
    models(root, plan_key, development)
    plan = checked(root / "plan.json", plan_key)
    names = plan["comparison"] + plan["replication"]
    require(set(results) == set(names), "INVENTORY")
    end = plan["target"]["holdout"]
    phases = {}
    for phase in ("comparison", "replication"):
        deltas = {"before": [], "wait": []}
        reasons = []
        for name in plan[phase]:
            folder = root / name
            r = checked(folder / "result.json", results[name])
            require(
                r["session"] == name
                and r["plan"] == plan_key
                and r["development"] == development
                and end < r["start"] <= r["end"],
                "PARTITION",
            )
            end = r["end"]
            head = r["head"]
            points = []
            require(r["count"] > 0, "EMPTY")
            for i in reversed(range(r["count"])):
                state = checked(folder / f"{i}.account", head)
                decision = checked(folder / f"{i}.decision", state["decision"])
                points.append(decision["sample"])
                if i == r["count"] - 1:
                    for arm in ARMS:
                        account = Account.from_durable_dict(state["states"][arm])
                        require(
                            account.portfolio_state().to_dict() == r["arms"][arm]["portfolio"],
                            "BALANCE",
                        )
                for arm, row in decision["arms"].items():
                    if "owner" in row:
                        checked(folder / f"{i}.{arm}.owner", row["owner"])
                head = decision["parent"]
            require(checked(folder / "session.json", head)["tape"] == r["tape"], "TAPE")
            require(
                digest([name, points[::-1]]) == r["tape"]
                and points[0]["booked"] == r["end"]
                and points[-1]["event"] == r["start"],
                "SOURCE",
            )
            arms = r["arms"]
            if any(
                a["problem"]
                or a["pending"]
                or any(v["opportunity"] is None for v in a["opportunities"])
                for a in arms.values()
            ):
                reasons.append(name + ":UNMEASURED")
                continue
            if D(arms["after"]["drawdown"]) > D(plan["max_drawdown"]):
                reasons.append(name + ":DRAWDOWN")
            for k, values in deltas.items():
                values.append(paired_delta(arms["after"]["net"], arms[k]["net"]))
        stats = {}
        for k, values in deltas.items():
            if len(values) < 2:
                reasons.append(k + ":COVERAGE")
                continue
            stats[k] = dict(count=len(values), **paired_margin(values, plan))
            if not stats[k]["above_minimum"]:
                reasons.append(k + ":MARGIN")
        phases[phase] = dict(stats=stats, reasons=reasons)
    return dict(
        plan=plan_key,
        development=development,
        quote=plan["quote"],
        results=results,
        phases=phases,
        proposal_only=all(not p["reasons"] for p in phases.values()),
        authority="NONE",
    )


def project(path, row, fill, *, journal=None):
    """Retain the first owner's output verbatim. Compare economic content across fresh replay seals."""
    if "attempts" not in row:
        return row, fill

    def terms(body):
        data = body["row"]
        intent = data.get("intent", {})
        # These references descend from a new per-process layered-core seal.
        refs = {"decision_id", "provenance_digest", "capital_envelope_ref", "quantity_provenance"}
        return dict(
            row={k: v for k, v in data.items() if k not in ("attempts", "intent")},
            attempts=[{k: v for k, v in a.items() if k != "replay"} for a in data["attempts"]],
            intent={k: v for k, v in intent.items() if k not in refs},
            execution={k: v for k, v in (body["fill"] or {}).items() if k != "fill_id"},
        )

    actual = dict(row=row, fill=fill.to_dict() if fill else None)
    if journal:
        first = journal.owner(path, actual)
    else:
        if not path.exists():
            retain(path, actual)
        first = study.read_v1(path)
    require(terms(first) == terms(actual), "REPLAY_DRIFT")
    if journal:
        journal.publish(path, first)
    if fill:
        fill = replace(fill, fill_id=first["fill"]["fill_id"])
    return dict(first["row"], owner=digest(first)), fill


def turn_report(trial, tape, *, trusted, decisions):
    """Settle only the separately signed TURN study. Never pool it with FLAT sessions."""
    from scripts.ops import offline_neural_paper_v1 as neural

    require(type(trial) is neural.Rehearsal and decisions, "TURN")
    recorded = []
    for i, anchor in enumerate(decisions, 1):
        packet = neural.files.packet(trial.root / (trial.address + f"-{i}.decision"))
        recorded.append(neural.read(packet, anchor))
    outcome = trial.settle(tape, trusted_tape=trusted)
    body = neural.read(outcome, outcome["sha256"])
    require(
        body["decisions"] == list(decisions)
        and not body["training_allowed"]
        and not body["productive_apply_authorized"]
        and body["authority"] == "NONE",
        "TURN_SCOPE",
    )
    rows = {}
    for method, packet in body["accounts"].items():
        arms = neural.read(packet, packet["sha256"])["arms"]
        rows[method] = dict(
            control=arms["baseline"]["net"],
            net=arms["candidate"]["net"],
            actions=[event["action"] for event in arms["candidate"]["events"]],
        )
    return dict(
        scope=body["scope"],
        session=body["session"],
        models=body["models"],
        source=outcome["sha256"],
        consumed=[row["choice"] for row in recorded],
        accounts=rows,
        delta=body["delta"],
        next_method=body["next_method"],
        authority="NONE",
    )


def compare(root, plan_key, sessions, *, anchors):
    """Run the entire offline calendar with independent, caller-pinned original tapes."""
    from scripts.ops.offline_flat_originals_v1 import develop

    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    train = plan["development"]
    holdout = plan["comparison"] + plan["replication"]
    require(set(sessions) == set(anchors) == set(train + holdout), "INVENTORY")
    development = develop(
        root, plan_key, {k: sessions[k] for k in train}, anchors={k: anchors[k] for k in train}
    )
    results = {}
    end = plan["target"]["holdout"]
    for name in holdout:
        samples = sessions[name]
        require(samples and samples[0].market.market_event_unix > end, "PARTITION")
        results[name] = replay(root, plan_key, development, name, samples, trusted=anchors[name])
        end = samples[-1].booked
    report = evaluate(root, plan_key, development, results)
    return retain(root / "comparison.json", report)
