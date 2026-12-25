"""Non-network Paper replay of precommitted original tapes through the canonical cursor."""

from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
import json

from scripts.ops import offline_flat_paper_v1 as paper
from scripts.ops.offline_flat_originals_v1 import (
    require,
    checked,
    models,
    workspace,
    tape_key,
    retain,
    digest,
)
from src.ops import slot_entry_review_v1 as reviews
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_continuation_v1 as occupied
from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
    read_current_core_entry_assessment_frame_v1,
)
from src.experiments import flat_entry_replay_v1 as replay


from src.ops.exit_policy_producer_binding_v1 import simulated_accounting_close_v1 as close
from src.ops.exit_policy_producer_binding_v1.simulated_accounting_progress_v1 import (
    advance_position_episode_from_simulated_accounting_v1,
)
from scripts.ops.run_zkp_lane1_paper_v1 import _entry_arguments
from scripts.ops.offline_flat_originals_v1 import plain


class Opening(paper.ZkpPaperEntryV1):
    previous = None
    measured_cap = None

    def _initial_evidence_root(self):
        source = Path(self.ranked_config["paper_account_opening"]["path"])
        return source.parents[2] / self.root.name

    def _prepare_fill(self, cycle, market, market_checks, clock):
        if self.measured_cap is not None:
            market_checks = {
                side: dict(
                    check,
                    quantity_cap_contracts=str(
                        min(self.measured_cap, D(check["quantity_cap_contracts"]))
                    ),
                )
                if check["risk_admitted"]
                else check
                for side, check in market_checks.items()
            }
        return super()._prepare_fill(cycle, market, market_checks, clock)

    def _opening_episode(self, args, fill, sources):
        if self.previous is None:
            return super()._opening_episode(args, fill, sources)
        prior = self.previous.episode
        return close.create_successor_after_sealed_simulated_episode_v1(
            prior_identity=prior.identity,
            prior_state_root=Path(prior.binding.state_root),
            prior_repository_sha=prior.binding.repository_sha,
            prior_config_digest=prior.binding.config_digest,
            prior_initial_source_ref=prior.entry_source_ref,
            accounting_session=self.accounting,
            fills=(*self.previous.fills, fill),
            source_archive_root=sources,
            **args,
        )


class Portfolio(paper.Arm):
    entry_type = Opening

    def __init__(self, *args, selections):
        self.selections = selections
        super().__init__(*args)

    def entry_options(self, market):
        from src.ops.ranked_slot_run_source_v1 import (
            read_ranked_paper_slot_v1,
            read_paper_entry_admission_v1,
        )
        from scripts.ops.run_zkp_lane1_paper_v1 import (
            _read_cap24_binding,
            _verify_renewed_paper_cap24,
        )

        if not self.selections:
            require(not occupied.ranked_book_required_v1(market.slot), "RANKING_REQUIRED")
            return {}
        require(self.episode <= len(self.selections), "FRESH_SELECTION_REQUIRED")
        cfg = self.selections[self.episode - 1]
        require(
            all(
                cfg["paper_account_opening"]["digest"] != old["paper_account_opening"]["digest"]
                for old in self.selections[: self.episode - 1]
            ),
            "FRESH_ACCOUNT_REQUIRED",
        )
        require(
            cfg["session_id"] == self.name
            and cfg["authority"] == "NONE"
            and cfg["surface"] == "PAPER_EXCHANGE"
            and cfg["lane"] == market.slot.lane_id
            and all(
                cfg.get(k)
                for k in ("paper_entry_admission", "paper_account_opening", "paper_cap24")
            ),
            "ASSIGNMENT",
        )
        assignment, slot = read_ranked_paper_slot_v1(cfg)
        require(slot == market.slot, "SLOT")
        admission = read_paper_entry_admission_v1(cfg, assignment)
        cap = Path(cfg["paper_cap24"]["root"])
        bound = _read_cap24_binding(cap, entry_repository_sha=admission.selection.repository_sha)
        admission.require_binding_v1(bound)
        admission.require_current_v1(market.observed_unix)
        _verify_renewed_paper_cap24(cfg, cap, assignment, admission, bound)
        return dict(ranked_config=cfg, entry_bound=bound)


class _RecordedDecisions:
    """Capture synchronously to the isolated session. Never open the scheduler."""

    def __init__(self, host, turn):
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
            Slot2PaperDdoHandoff,
            Slot2PaperObserverV1,
        )

        self.handoff = Slot2PaperDdoHandoff.for_session(host)
        self.observer = Slot2PaperObserverV1(self.handoff.ledger_path, lane=self.handoff.lane)
        self.turn = turn
        self.capture = None

    def observe(self, host, market, cycle):
        from src.ops.bounded_peaktrade_system_composition_v1 import (
            scheduled_turn_observer_v1 as owner,
        )

        self.capture = dict(decision=cycle.replay.evidence.decision_id)
        try:
            raw = self.handoff._freeze(
                host, market, cycle, self.observer.capture, self.handoff._context()
            )
            self.capture["ddo"] = self.handoff._store(raw)
            row = json.loads(raw)
            if self.turn and row["batch"]["switched"]:
                model = checked(*self.turn)
                require(
                    host.slot.lane_id == "LANE_5"
                    and model["schema"] == "scheduled_turn_net.v1"
                    and model["authority"] == "NONE"
                    and model["productive_apply_authorized"] is False
                    and model["session"].endswith("-s2")
                    and model["contract"] == owner.contract(host.profile)
                    and 0 < model["created"] < model["frozen_at"] < self.cutoff,
                    "TURN_SOURCE",
                )
                self.capture["comparison"] = owner.choice(
                    model, owner.packet(row, market), version=self.turn[1]
                )
        except (
            OSError,
            ValueError,
            TypeError,
            LookupError,
            AttributeError,
            ArithmeticError,
            RuntimeError,
        ) as error:
            self.capture["unavailable"] = type(error).__name__


class Position(occupied.ZkpPaperContinuationV1):
    def __init__(self, opening):
        self.previous = opening.previous
        super().__init__(
            root=opening.root, repo=paper.REPO, revision=opening.revision, slot=opening.slot
        )

    def _opening_history(self):
        return self.previous.fills if self.previous else ()

    pending = None
    close_lots = None

    def _reverse(self, scope, raw, market, clock, *, review=None):
        if self.close_lots is None:
            return super()._reverse(scope, raw, market, clock, review=review)
        _, _, parent, _, _ = self._validated_switch(scope, raw)
        self.pending = parent["decision_id"]
        return self._reduce(market, clock())

    def _step(self, market, clock):
        if self.pending and market.trade_deadline == self.funding_time:
            return self._reduce(market, clock())
        result = super()._step(market, clock)
        if result.get("reason") == "ZKP_PAPER_NON_REVERSAL_EXIT_REQUIRED":
            scope = occupied.read_occupied_scope_mark_snapshot_v1(self.cursor_root)
            raw = occupied.load_current_productive_sidestate_confirmation_cursor_v1(
                self.cursor_root
            )
            frame = occupied._scope_frame(
                occupied.parse_current_productive_sidestate_confirmation_cursor_v1(raw),
                scope["mark"],
            )
            if (
                frame["entry"]["decision_outcome"] == "exit"
                and scope["mark"]["position_episode_id"] == self.episode.identity.episode_id
            ):
                self.pending = frame["parent"]["decision_id"]
                return self._reduce(market, clock())
        return result

    def _reduce(self, m, now):
        account = self.accounting
        position = account.position
        require(
            m.slot == self.slot
            and m.native_contract == account.contract
            and m.policy == self.policy
            and m.trade_deadline == self.funding_time
            and m.market_event_unix > self.fills[-1].event_time_unix
            and paper.paper_fill_fresh_v1(m, now)
            and now < self.funding_time,
            "EXIT",
        )
        raw = occupied.load_current_productive_sidestate_confirmation_cursor_v1(self.cursor_root)
        occupied.require_current_cursor_continuity_v1(
            episode=self.episode, incoming=raw, store_root=self.cursor_root
        )
        qty = min(position.qty, self.close_lots * m.lot_size) if self.close_lots else position.qty
        side = "SELL" if position.side.value.lower() == "long" else "BUY"
        execution = m.book.execution_v1(side, qty)
        if not execution:
            return dict(status="EXIT_PENDING", decision_id=self.pending)
        average, turnover = execution
        unit = m.native_contract.contract_size
        value = turnover * unit
        cost = (value - qty * unit * m.mark) * (1 if side == "BUY" else -1)
        source = digest([self.pending, m.source_hashes, str(qty), str(position.qty)])
        fill = paper.SimulatedFillInputV1(
            fill_id="offline-reduce-" + source,
            instrument_id=self.slot.native_id,
            side=side,
            quantity=qty,
            fill_price=average,
            fee=value * occupied.PAPER_FEE_RATE,
            notional=value,
            reduce_only=True,
            event_time_unix=now,
            mark_price=m.mark,
            slippage_cost=max(D(0), cost),
        )
        candidate = paper.Account.from_durable_dict(account.to_durable_dict())
        applied = candidate.apply_fill(fill)
        remaining = position.qty - qty
        require(
            (
                candidate.position is None
                if not remaining
                else candidate.position.qty == remaining
                and candidate.position.side == position.side
            ),
            "REDUCTION",
        )
        fills = (*self.fills, fill)
        args = dict(
            episode=self.episode,
            fills=fills,
            expected_scope=self.scope,
            source_archive_root=self.root / "episode-sources",
            cursor_store_root=self.cursor_root,
            writer_session_id=self.root.name,
        )
        record = dict(
            status="PARTIAL" if remaining else "CLOSED",
            decision_id=self.pending,
            episode_id=self.episode.identity.episode_id,
            fill=fill.to_dict(),
            accounting_output_digest=applied.accounting_output_digest,
        )
        occupied.immutable_json_v1(self.root / "reductions" / (source + ".json"), record)
        if remaining:
            advance_position_episode_from_simulated_accounting_v1(session=candidate, **args)
        else:
            # Synchronous simulator. No submitted order survives apply_fill.
            truth = close.PositionTruthV1.from_signed(
                instrument_id=self.slot.instrument_id,
                signed_quantity=str(remaining),
                source_id=fill.fill_id,
            )
            sealed = close.seal_simulated_accounting_episode_flat_v1(
                **args,
                accounting_session=candidate,
                bound=self.bound,
                occupancy_payloads=dict(
                    POSITIONS=dict(
                        code="0",
                        data=[dict(instId=self.slot.native_id, pos=str(remaining), posSide="net")],
                    ),
                    PENDING=dict(code="0", data=[]),
                ),
                observed_portfolio=close.PortfolioTruthSnapshotV1(
                    positions=(truth,),
                    source_id=fill.fill_id,
                    event_time_unix=now,
                    wall_time_unix=now,
                    max_age_seconds=1.0,
                ),
                observed_unix=now,
            )
            require(sealed["source_payload"]["fills"] == [f.to_dict() for f in fills], "SEAL")
        self.accounting, self.fills = candidate, fills
        return record


class _Entry:
    def __init__(self, session, sample, model, limit, version):
        self.session = session
        self.sample = sample
        self.model = model
        self.limit = limit
        self.version = version
        self.proof = None

    def prepare(self, inp, card, review):
        session = self.session
        sample = self.sample
        require(
            session.slot.lane_id in ("LANE_2", "LANE_5")
            and session.slot == card.market.slot
            and session.bound == card.bound
            and review["card_version"] == self.version["version"]
            and inp.instrument_id == card.bound.instrument_id
            and not self.proof,
            "SCOPE",
        )
        if self.model is None:
            return None
        if sample.reviewed + self.model["plan"]["minutes"] * 60 >= card.market.trade_deadline:
            review["paper_comparison"] = {"blocked": ["HORIZON_CROSSES_FUNDING_OR_EXPIRY"]}
            return None
        observed = {}
        reviews._compare(inp, card, review, "PAPER", observed)
        if observed.get("observed_side") != self.model["plan"]["side"]:
            return None
        limit = self.limit
        session.measured_cap = None
        for attempt in range(2):
            try:
                row, fill = paper.opening(
                    session,
                    (inp, card, review),
                    self.model,
                    sample,
                    self.version["valid_until_unix"],
                    limit,
                )
                break
            except ValueError as exc:
                if str(exc) != "FLAT_STUDY_FUNDS_OR_DEADLINE":
                    raise
                capacity = review["sides"][observed["observed_side"]]
                limit = min(limit, D(capacity["capacity_contracts"])) - card.market.lot_size
                if (
                    attempt
                    or limit < D(capacity["minimum_contracts"])
                    or self.version["valid_until_unix"] >= card.market.trade_deadline
                ):
                    review["paper_comparison"] = {"blocked": [str(exc)]}
                    return None
                session.measured_cap = limit
        if session.measured_cap is not None:
            row["capital_recheck"] = str(limit)
        review["paper_comparison"] = {k: v for k, v in row.items() if k != "intent"}
        if not fill:
            return None
        p = row["prediction"]
        bound = paper.study.bind(
            inp,
            p,
            self.model,
            card,
            review,
            quantity=fill.quantity,
            session=session.root.name,
            at=sample.reviewed,
        )
        preview = replay.evaluate(bound)
        self.proof = (fill, card, preview, bound, p)
        return replace(inp, input_digest=bound.input_digest)

    def survival(self, inp, scenario):
        if not self.proof:
            return scenario
        _, _, preview, bound, _ = self.proof
        mid = preview.intermediate
        require(
            inp.input_digest == bound.input_digest
            and inp.instrument_id == bound.original.instrument_id
            and inp.canonical_market_context == bound.original.canonical_market_context
            and inp.policies == bound.original.policies
            and scenario.directional_assessment == (mid.bull_assessment or mid.bear_assessment),
            "ASSESSMENT",
        )
        return replay.resolve(bound, scenario)

    def verify(self, session, cycle, fill, evidence, clock):
        require(session is self.session and self.proof, "MISSING_PREVIEW")
        estimate, card, preview, bound, p = self.proof
        raw = occupied.load_current_productive_sidestate_confirmation_cursor_v1(session.cursor_root)
        require(raw == cycle.outgoing_cursor.to_dict(), "CURSOR")
        from src.ops.offline_first_entry_position_v2 import _frame_timestamp

        cursor = cycle.outgoing_cursor
        context = json.loads(cursor.entry_assessment_frame["market_context"]["canonical"])
        volatility = context["canonical_volatility_estimate"]
        port = session._g17_producer.output_port_v1()
        (latest,) = session._g17_producer.history.trailing_window_records_v1(count=1)
        last = cursor.cap61_confirmation_state.observation_acceptance_state.last_accepted_observation_identity
        env = session.scope.execution_environment
        require(
            port.estimate
            and port.estimate.source_digest == volatility["source_digest"]
            and port.as_of_event_time.timestamp()
            == latest.event_time.unix_seconds
            == _frame_timestamp(volatility["as_of_event_time"], env)
            and (latest.canonical_instrument_id, latest.venue_instrument_id)
            == (cursor.instrument_id, cursor.venue_native_id)
            and last
            and last.venue_event_time <= _frame_timestamp(context["market_event_time"], env)
            and card.market.source_hashes == evidence["source_hashes"],
            "G17",
        )
        frame = read_current_core_entry_assessment_frame_v1(cycle.outgoing_cursor)
        decision = cycle.decision_outcome
        require(
            cycle.replay.evidence.input_digest == bound.input_digest
            and replay.owner.derive_decision_id(
                replay_id=bound.original.replay_id,
                instrument_id=bound.original.instrument_id,
                trading_epoch=bound.original.trading_epoch,
                input_digest=bound.input_digest,
            )
            == evidence["decision_id"]
            and estimate == replace(fill, fill_id=estimate.fill_id)
            and frame["entry"]["decision_outcome"]
            == frame["parent"]["decision_outcome"]
            == decision
            == preview.evidence.decision_outcome
            and frame["parent"]["decision_id"]
            == evidence["decision_id"]
            == evidence["intent"]["decision_id"]
            and frame["parent"]["trading_epoch"]
            == bound.original.trading_epoch
            == raw["last_evaluated_trading_epoch"]
            and cycle.replay.intermediate.entry_exit_decision
            == preview.intermediate.entry_exit_decision
            and session.accounting.to_durable_dict()
            == card.budget["original_snapshot"]["accounting"]
            and self.sample.reviewed <= fill.event_time_unix <= clock() < p["valid_until"]
            and card.market.market_event_unix == evidence["mark_event_unix"],
            "PREFLIGHT",
        )
        evidence["measured_paper"] = dict(
            source=bound.input_digest,
            model=self.model["version"],
            cut=self.sample.reviewed,
            quantity=str(fill.quantity),
            authority="NONE",
        )


def _enter(session, cards, sample, model, limit, deferred):
    require(type(session) is Opening, "OFFLINE")
    if session.ranked_config:
        session.entry_admission.require_current_v1(sample.booked)
        for initial, module in (
            (session.slot2_initial_funding, "slot2_paper_initial_funding_v1"),
            (session.slot5_initial_funding, "slot5_paper_opening_v1"),
        ):
            if initial and cards.market is None:
                from importlib import import_module

                import_module(occupied.__package__ + "." + module).require_fresh(
                    sample.market, sample.booked
                )
    market = paper.decision_market(sample, cards.market)
    version = cards.update_v1(market, now=sample.reviewed)
    review, kwargs = _entry_arguments(
        None, session, cards, version, deferred, lambda: sample.reviewed
    )
    if review is not None and not any(side["eligible"] for side in review["sides"].values()):
        cards.defer_entry_v1(review)
        return dict(status="WAITING_FOR_LIQUID_MARKET", entry_review=review)
    entry = _Entry(session, sample, model, limit, version)
    from scripts.ops.run_zkp_lane1_paper_v1 import _paper_step

    with cards.observe_v1():
        result = _paper_step(
            session,
            market,
            lambda: sample.booked if entry.proof else sample.reviewed,
            kwargs,
            measurement=entry,
        )
    cards.complete_v1(result)
    return result


def _inventory(folder):
    from hashlib import sha256

    result = {}
    for path in folder.rglob("*"):
        require(not path.is_symlink(), "LINK")
        if path.is_file():
            result[str(path.relative_to(folder))] = sha256(path.read_bytes()).hexdigest()
    return result


def read_cycle(folder, key):
    """Cold, pinned read. Only a published generation is a completed replay."""
    result = checked(folder / "result.json", key)
    generation = folder / result["generation"]
    require(
        folder.resolve() == folder
        and generation.name.startswith("attempt-")
        and generation.parent == folder
        and generation.resolve() == generation
        and _inventory(generation) == result["files"],
        "ARCHIVE",
    )
    events = [checked(generation / f"{i}.event", pin) for i, pin in enumerate(result["events"])]
    require(
        events
        and all(
            row["previous"] == prev
            for row, prev in zip(events, [result["session"], *result["events"][:-1]], strict=True)
        ),
        "CHAIN",
    )
    from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (
        recorded_paper_feedback_v1,
    )

    settings = checked(folder / "session.json", result["session"])
    require(
        all(
            row["point"] == paper.study.read_v1(generation / f"{i}.market")
            for i, row in enumerate(events)
        ),
        "MARKET_READBACK",
    )
    require(
        result["feedback"] == recorded_paper_feedback_v1(events, result["outcomes"]), "FEEDBACK"
    )
    require(
        all(entry["model"] == settings["model"] for entry in result["feedback"]["observations"]),
        "MODEL",
    )
    if result["started_at"] is not None:
        start = checked(folder / "start.json", result["start_pin"])
        require(
            start["session"] == result["session"]
            and start["started_at"] == result["started_at"]
            and start["point"]
            == next(
                row["point"] for row in events if row["point"]["booked"] == result["started_at"]
            ),
            "START",
        )
    return result, events


def run(
    root,
    plan_key,
    development,
    name,
    samples,
    *,
    trusted,
    version,
    close_lots=None,
    deferred=True,
    duration=7200,
    assignments=(),
    assignment_key=None,
    turn_key=None,
    valid_from=None,
    valid_until=None,
    revoked_at=None,
    stream=None,
):
    """Offline only. Version is an independent pin or None for observation.

    close_lots selects an exit-only L10 policy with a per-packet lot cap.
    All clocks use recorded logical time. Interrupted, unpublished simulations
    have no external effects and are never reused as account checkpoints.
    """
    import os
    from tempfile import mkdtemp

    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    if stream is None:
        samples = tuple(samples)
        packets = samples
    else:
        from scripts.ops.offline_paper_study_v1 import Stream
        from itertools import chain

        require(
            type(stream) is Stream and samples is stream and trusted == stream.identity, "STREAM"
        )
        iterator = iter(samples)
        first = next(iterator, None)
        samples = () if first is None else (first,)
        packets = chain(samples, iterator)
    require(
        not os.environ.get("PEAK_TRADE_UP_PAPER_CONFIRMATION_DIR")
        and name in plan["comparison"] + plan["replication"]
        and samples
        and samples[0].market.market_event_unix > plan["target"]["holdout"]
        and (stream is not None or tape_key(name, samples) == trusted)
        and type(duration) is int
        and 0 < duration <= 7200
        and type(deferred) is bool
        and (close_lots is None or type(close_lots) is int and close_lots > 0),
        "SESSION",
    )
    previous = None
    for sample in samples:
        sample.verify(plan, previous)
        previous = sample
    from math import isfinite

    require(
        all(
            v is None or type(v) in (float, int) and isfinite(v) and v > 0
            for v in (valid_from, valid_until, revoked_at)
        )
        and (valid_from is None or valid_until is None or valid_from < valid_until),
        "VALIDITY",
    )
    model = None
    if version is not None:
        candidates = models(root, plan_key, development)
        model = next(
            (v for v in candidates if v["version"] == version and v["plan"] == plan["target"]), None
        )
    selections = json.loads(json.dumps(assignments))
    require(
        (not selections and assignment_key is None)
        or (
            type(selections) is list
            and selections
            and digest(selections) == assignment_key
            and deferred
        ),
        "ASSIGNMENT_PIN",
    )
    settings = dict(
        assignment_key=assignment_key,
        requested_version=version,
        valid_from=valid_from,
        valid_until=valid_until,
        revoked_at=revoked_at,
        turn_key=turn_key,
        plan=plan_key,
        development=development,
        session=name,
        tape=trusted,
        model=model["version"] if model else None,
        close_lots=close_lots,
        deferred=deferred,
        duration=duration,
        authority="NONE",
    )
    if stream is not None:
        settings["stream"] = stream.identity
    folder = root / digest(settings)
    require(folder.resolve() == folder, "ROOT")
    session = retain(folder / "session.json", settings)
    with occupied.exclusive_v1(folder / ".replay.lock"):
        path = folder / "result.json"
        if stream is not None:
            stream.folder = folder
        if path.exists():
            key = digest(paper.study.read_v1(path))
            result, _ = read_cycle(folder, key)
            require(result["session"] == session, "SESSION")
            if stream is not None:
                rows = list(packets)
                require(
                    result["completion"]
                    == stream.finish(rows, result["started_at"], duration, result["hard_end"]),
                    "RETRY",
                )
            return key
        work = Path(mkdtemp(dir=folder, prefix="attempt-"))
        arm = Portfolio(work, name, plan, samples[0].market, model, selections=selections)
        host = prior = None
        turn = None
        if turn_key is not None:
            require(selections and samples[0].market.slot.lane_id == "LANE_5", "TURN_LANE")
            turn = (root / "turn.model", turn_key)
            checked(*turn)
        pins = []
        start = start_pin = None
        hard = samples[0].market.observed_unix + 7200
        processed = []
        for i, sample in enumerate(packets):
            if sample.booked >= hard or start is not None and sample.booked > start + duration:
                break
            processed.append(sample)
            market = sample.market
            point = sample.evidence()
            retain(work / f"{i}.market", point)
            if arm.session is None:
                arm.start(market)
                arm.session.previous = prior
                if selections:
                    from src.ops.bounded_peaktrade_system_composition_v1.paper_account_opening_v1 import (
                        read_paper_opening_receipt_v1,
                    )

                    # The renewed allocation pins the original denomination. Only
                    # the closed account owns accrued PnL, fees and available funds.
                    fresh = read_paper_opening_receipt_v1(arm.session.ranked_config)
                    require(
                        prior.fills[-1].event_time_unix
                        < fresh["observed_at_unix"]
                        <= market.observed_unix
                        and arm.session.initial_equity == prior.accounting.initial_equity
                        and prior.accounting.position is None
                        and prior.accounting.portfolio_state().equity > 0
                        and prior.accounting.fill_order == [fill.fill_id for fill in prior.fills],
                        "RECONCILED_CAPITAL",
                    )
                    arm.session.accounting = arm.account = paper.Account.from_durable_dict(
                        prior.accounting.to_durable_dict()
                    )
                    retain(
                        arm.session.root / "opening-balance.json",
                        dict(
                            previous=prior.episode.identity.episode_id,
                            checkpoint=arm.account.to_durable_dict(),
                            allocation=digest(fresh),
                            authority="NONE",
                        ),
                    )
            if host is None:
                available = (valid_from is None or sample.reviewed >= valid_from) and all(
                    t is None or sample.booked < t for t in (valid_until, revoked_at)
                )
                before = paper.Account.from_durable_dict(arm.session.accounting.to_durable_dict())
                result = _enter(
                    arm.session,
                    arm.cards,
                    sample,
                    model if available else None,
                    D(plan["limit"]),
                    deferred,
                )
                comparison = result.get("entry_review", {}).get("paper_comparison", {})
                if "prediction" in comparison:
                    from types import SimpleNamespace

                    context = SimpleNamespace(
                        bound=arm.session.bound,
                        slot=market.slot,
                        budget=arm.session.budget,
                        accounting=before,
                    )
                    arm.pending.append((comparison["prediction"], arm.session.bound, context))
                if result["status"] == "FIRST_FILL_BOOKED":
                    host = Position(arm.session)
                    host.close_lots = close_lots
                    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_scope_watch_v1 import (
                        watches_slot2,
                    )

                    if watches_slot2(host):
                        host._slot2_ddo = _RecordedDecisions(host, turn)
                        host._slot2_ddo.cutoff = samples[0].market.observed_unix
                    require(host.last_receipt["fill"] == result["fill"], "OPENING")
            else:
                current = paper.decision_market(sample, arm.cards.market)
                arm.cards.update_v1(current, now=sample.reviewed)
                if host._slot2_ddo:
                    host._slot2_ddo.capture = None
                with arm.cards.observe_v1():
                    result = host.step_v1(current, clock=lambda: sample.booked)
                arm.cards.complete_v1(result)
                if host._slot2_ddo and host._slot2_ddo.capture:
                    result = dict(result, recorded_decision=host._slot2_ddo.capture)
            arm.account = (host or arm.session).accounting
            row = dict(
                point=point,
                previous=pins[-1] if pins else session,
                result=plain(result),
                account=arm.account.to_durable_dict(),
            )
            pins.append(retain(work / f"{i}.event", row))
            if start is None and result["status"] in (
                "EVALUATED",
                "ENTRY_DECIDED",
                "FIRST_FILL_BOOKED",
            ):
                start = sample.booked
                start_pin = retain(
                    folder / "start.json",
                    dict(session=session, point=point, started_at=start, hard_end=hard),
                )
            try:
                arm.measure(sample)
            except (ValueError, ArithmeticError, KeyError) as error:
                # A failed label cannot delay the next required exit.
                arm.outcomes.append(
                    dict(known=sample.reviewed, error=type(error).__name__, training_target=False)
                )
                arm.pending.clear()
            if result["status"] == "CLOSED":
                prior, host, arm.session = host, None, None
            if result["status"] == "BLOCKED":
                break
        require(pins and (stream is not None or tape_key(name, samples) == trusted), "SOURCE")
        elapsed = 0 if start is None else processed[-1].booked - start
        extra = {}
        if stream is not None:
            if processed[-1] is stream.samples[-1] and stream.end is None:
                require(next(packets, None) is None, "TRUNCATED")
            completion = stream.finish(processed, start, duration, hard)
            extra = dict(completion=completion)
            if completion["covered"]:
                elapsed = duration
        from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (
            recorded_paper_feedback_v1,
        )

        feedback = recorded_paper_feedback_v1(
            [checked(work / f"{i}.event", key) for i, key in enumerate(pins)], arm.outcomes
        )
        key = retain(
            path,
            dict(
                **extra,
                session=session,
                feedback=feedback,
                generation=work.name,
                files=_inventory(work),
                events=pins,
                start_pin=start_pin,
                started_at=start,
                elapsed=elapsed,
                hard_end=hard,
                covered=elapsed >= duration if stream is None else completion["covered"],
                outcomes=arm.outcomes,
                pending=[digest(p) for p, _, _ in arm.pending],
                authority="NONE",
            ),
        )
        read_cycle(folder, key)
        return key
