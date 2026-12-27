"""Isolated XPERP Paper opening from original Master V2 to one simulated Paper fill."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import time

from src.governance.canonical_order_intent_v1 import (
    CanonicalOrderIntentBuildInputV1,
    build_canonical_order_intent_v1,
    canonical_order_intent_to_semantic_dict,
)
from src.governance.capital_risk_sizing_v1 import (
    CapitalRiskSizingInputV1,
    InstrumentQuantityConstraintsV1,
    evaluate_capital_risk_sizing_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.manifest_v1 import repository_source_digest_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    IndependentSlot5PaperV1,
    standalone_paper_rules_v1,
    PAPER_ALLOCATION_USDC,
    PAPER_FEE_RATE,
    ZKP_PAPER_SLOT,
)
from src.ops.exit_policy_producer_binding_v1.constants_v1 import FROZEN_PROFIT_PROTECTION_DISTANCE
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
    PositionEpisodeIdentityV1,
    PositionEpisodeScopeV1,
)
from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
    bind_simulated_accounting_episode_identity_v1,
    create_position_episode_from_simulated_accounting_v1,
    recover_position_episode_from_simulated_accounting_v1,
    _verify,
)
from src.ops.first_entry_mark_clock_v2 import (
    ENTRY_MARK_STATE_DIRECTORY,
    FirstEntryBudgetBindingV2,
    run_first_entry_mark_cycle_v2,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
    resolve_current_productive_live_29p_adverse_exit_distance_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    canonical_bytes_v1,
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.offline_first_entry_position_v2 import publish_confirmed_first_entry_c1_v2
from src.ops.instrument_card_budget_assessment_v1 import assess_instrument_budget_v1
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    ProductiveFuturesAccountingSessionV1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import SimulatedFillInputV1
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.master_v2.capital_risk_sizing_offline_replay_binding_adapter_v0 import (
    derive_protective_stop_price_from_adverse_exit_v0,
)
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
    layer_c_derived_exit_policy_adverse_config_digest_v1,
)

_MODE = "INTERNAL_SIMULATED_EXECUTION"
_ZERO = Decimal(0)
_MAX_SECONDS = 7200
_BUDGET_POLICY = "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"


def current_paper_slot_capital_v1(accounting, budget, market):
    """Read current original accounting and the same limits used by Paper sizing."""
    capital = ProductiveFuturesAccountingSessionV1.from_durable_dict(accounting.to_durable_dict())
    capital.mark_to_market(market.mark)
    cap = (
        min(
            PAPER_ALLOCATION_USDC,
            budget.per_entry_notional_limit,
            budget.per_slot_reserved_notional_limit,
        )
        * market.quote_per_usdc
    )
    return capital, capital.portfolio_state(), cap


def paper_constraints_v1(market):
    contract = market.native_contract
    return InstrumentQuantityConstraintsV1(
        instrument_id=market.slot.instrument_id,
        market_type="futures",
        contract_kind="LINEAR",
        contract_multiplier=contract.contract_size,
        lot_size=market.lot_size,
        minimum_quantity=market.minimum_order_quantity,
        maximum_quantity=market.maximum_contracts,
        minimum_notional=None,
        tick_size=contract.tick_size,
        instrument_metadata_version=market.source_hashes["instrument"],
    )


def paper_sizing_v1(
    *,
    decision_id,
    input_digest,
    side,
    market,
    stop,
    distance,
    equity,
    cap,
    loss_limit,
    budget,
    config_digest,
    instrument,
    quantity_cap=None,
):
    # The sizer evaluates the resulting exposure. The net fill separately
    # validates and closes the entire old leg in the same accounting operation.
    return CapitalRiskSizingInputV1(
        decision_id=decision_id,
        instrument_id=instrument.instrument_id,
        selected_side=side.upper(),
        reference_price=market.mark,
        protective_stop_price=stop,
        stop_distance=distance,
        account_equity=equity,
        scope_capital_limit=cap,
        per_trade_risk_limit=loss_limit,
        total_capital_limit=cap,
        daily_loss_remaining_budget=loss_limit,
        current_reconciled_exposure=_ZERO,
        maximum_positions=1,
        current_open_positions_count=0,
        current_open_side=None,
        configured_quantity_cap=quantity_cap,
        leverage_ceiling=Decimal(1),
        reconciliation_status="RECONCILED",
        policy_version=budget.policy_id,
        config_digest=config_digest,
        input_digest=input_digest,
        instrument=instrument,
        decision_outcome="enter_" + side.lower(),
    )


def _opening_costs(
    market,
    fill_side,
    quantity,
    price,
    close_price,
    stop,
    distance,
    cap,
    equity,
    loss_limit,
    *,
    turnover=None,
):
    base = quantity * market.native_contract.contract_size
    direction = 1 if fill_side == "BUY" else -1
    notional = base * price if turnover is None else turnover * market.native_contract.contract_size
    fee = notional * PAPER_FEE_RATE
    slip = (
        base * max(_ZERO, direction * (price - market.mark))
        if turnover is None
        else max(_ZERO, direction * (notional - base * market.mark))
    )
    closing_slip = base * max(_ZERO, direction * (market.mark - close_price))
    worst_price = max(market.mark, stop, price, close_price)
    closing_fee = base * worst_price * PAPER_FEE_RATE
    funding = (
        base * worst_price * (market.funding_cap if fill_side == "BUY" else -market.funding_floor)
    )
    reserve = fee + slip + closing_slip + closing_fee + funding
    loss = base * distance + reserve
    covered = (
        notional <= cap
        and max(notional, base * market.mark) + reserve <= min(cap, equity)
        and loss <= loss_limit
    )
    return {
        "entry_notional": notional,
        "entry_fee": fee,
        "entry_slippage": slip,
        "closing_slippage_allowance": closing_slip,
        "closing_fee_allowance": closing_fee,
        "funding_allowance": funding,
        "loss_with_costs": loss,
    }, covered


def _slot2_opening_quantity_cap(market, sizing, fill_side, proposed):
    """Find the largest covered native lot up to the canonical, liquidity-capped proposal."""
    lot = market.lot_size
    minimum = int(market.minimum_order_quantity // lot)
    upper = int(proposed // lot)
    close_side = "SELL" if fill_side == "BUY" else "BUY"

    def prices(units):
        quantity = units * lot
        tick = market.native_contract.tick_size
        return (
            market.book.executable_price_v1(fill_side, quantity, tick),
            market.book.executable_price_v1(close_side, quantity, tick),
        )

    def covered(units, pair):
        _, fits = _opening_costs(
            market,
            fill_side,
            units * lot,
            *pair,
            sizing.protective_stop_price,
            sizing.stop_distance,
            sizing.scope_capital_limit,
            sizing.account_equity,
            sizing.per_trade_risk_limit,
        )
        return fits

    while upper >= minimum:
        pair = prices(upper)
        if None in pair:
            # Contradicts the quantity-bound opening liquidity precheck.
            return None
        if covered(upper, pair):
            return upper * lot
        # Both rounded VWAPs move in one direction on their respective sides.
        # At a fixed pair all costs scale with quantity. Skip only lots proven
        # over budget at that pair; reprice at the next tick boundary.
        lower, rejected = minimum - 1, upper
        while rejected - lower > 1:
            mid = (lower + rejected) // 2
            if covered(mid, pair) or prices(mid) != pair:
                lower = mid
            else:
                rejected = mid
        upper = lower
    return None


def paper_fill_fresh_v1(market, now):
    return (
        market.observed_unix <= now < market.trade_deadline
        and market.index_is_current_v1(now)
        and (market.funding_deadline is None or now <= market.funding_deadline)
        and classify_live_mark_price_freshness_v1(
            age_seconds=now - market.market_event_unix
        ).publishable
        and classify_live_best_bid_ask_freshness_v1(
            age_seconds=now - market.book_event_unix
        ).publishable
    )


def verified_paper_g17_producer_v1(g17, market):
    """Read or rematerialize the estimate for this exact finalized Paper window."""
    window = (market.g17_c1_open_unix, market.g17_window_digest)
    producer = g17.producer
    records = producer.history.trailing_window_records_v1()
    if (
        not records
        or records[-1].event_time.unix_seconds != window[0]
        or canonical_digest_v1(
            [(record.event_time.unix_seconds, record.mark_price) for record in records]
        )
        != window[1]
    ):
        return None
    if not g17.estimate_present:
        # Cold restore leaves the estimate empty for duplicate candles.
        # Replay the verified original window through the same G17 producer.
        producer = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(
            venue=producer.history.venue,
            canonical_instrument_id=market.slot.instrument_id,
            venue_instrument_id=market.slot.native_id,
        )
        for record in records:
            producer.ingest_finalized_pt1m_mark_sample_v1(sample=record.market_sample_identity)
        if producer.output_port_v1().estimate is None:
            return None
    return producer


class ZkpPaperEntryV1:
    """One writer for the flat slot and its opening evidence."""

    def __init__(
        self,
        *,
        root: Path,
        repo: Path,
        revision: str,
        initial_market,
        duration: int,
        slot=ZKP_PAPER_SLOT,
        ranked_config=None,
        entry_bound=None,
        resume_flat=False,
        pending_slot2_profile=None,
    ):
        if not root.is_absolute() or root.resolve() != root or root.is_relative_to(repo):
            raise ValueError("ZKP_PAPER_NEW_ISOLATED_ROOT_REQUIRED")
        if type(duration) is not int or not 1 <= duration <= _MAX_SECONDS:
            raise ValueError("ZKP_PAPER_WINDOW_INVALID")
        self.slot = slot
        self.root = root
        self.revision = revision
        self.budget = load_slot_entry_budget_v1(repo / _BUDGET_POLICY)
        self.minimum_order_quantity = initial_market.minimum_order_quantity
        self.contract = initial_market.native_contract
        if (
            initial_market.slot != slot
            or self.contract.symbol != self.slot.native_id
            or self.contract.quote_currency != slot.quote_currency
            or self.budget.currency != "USDC"
            or self.slot.lane_id not in self.budget.allowed_slot_ids
        ):
            raise ValueError("ZKP_PAPER_CONTRACT_OR_BUDGET_SCOPE_INVALID")
        allocation_fx = initial_market.quote_per_usdc
        fx_source = initial_market.source_hashes["usdc-index"]
        if ranked_config is not None and "paper_entry_admission" in ranked_config:
            from .paper_account_opening_v1 import read_paper_account_opening_v1

            opening_account = read_paper_account_opening_v1(ranked_config, initial_market)
            allocation_fx = Decimal(opening_account[f"{slot.quote_currency.lower()}_per_usdc"])
            fx_source = opening_account["fx_source_sha256"]
        self.initial_equity = PAPER_ALLOCATION_USDC * allocation_fx
        self.accounting = ProductiveFuturesAccountingSessionV1(
            contract=self.contract,
            initial_equity=self.initial_equity,
        )
        self.scope = PositionEpisodeScopeV1(root.name, _MODE)
        self.liquidity_policy = initial_market.policy
        self._resume_flat = resume_flat
        self._g17_window = None
        self._g17_producer = None
        identity = {
            "instrument_id": self.slot.instrument_id,
            "venue_native_id": self.slot.native_id,
            "lane_id": self.slot.lane_id,
            "session_id": root.name,
            "environment": _MODE,
            "budget_digest": self.budget.digest_v1(),
            "contract_digest": self.contract.digest(),
            "fee_rate": str(PAPER_FEE_RATE),
            "spread_limit_bps": str(self.liquidity_policy.spread_limit_bps),
            "slippage_limit_bps": str(self.liquidity_policy.slippage_limit_bps),
            "adv_limit_fraction": str(self.liquidity_policy.adv_participation_limit),
            "adv_days": self.liquidity_policy.adv_days,
        }
        self.binding_digest = canonical_digest_v1(identity)
        self.ranked_config = ranked_config
        self.ranked_assignment = None
        self.entry_admission = None
        self._reconcile_only = pending_slot2_profile is not None
        ranking_evidence = {}
        if self._reconcile_only:
            from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1

            if (
                not resume_flat
                or not standalone_paper_rules_v1(slot)
                or not (root / "opening-plan.json").is_file()
                or pending_slot2_profile["ranked_config"] != ranked_config
                or root.name != ranked_config["session_id"]
                or read_recorded_paper_slot_v1(pending_slot2_profile) != slot
                or entry_bound is None
                or entry_bound.to_dict() != pending_slot2_profile["instrument_binding"]
            ):
                raise ValueError("SLOT2_PAPER_ORIGINAL_OPENING_PLAN_REQUIRED")
            ranking_evidence = {
                "ranked_config": ranked_config,
                "n5_assignment": pending_slot2_profile["n5_assignment"],
                "paper_entry_admission": pending_slot2_profile["paper_entry_admission"],
            }
        elif ranked_config is not None:
            from src.ops.ranked_slot_run_source_v1 import (
                read_paper_entry_admission_v1,
                read_ranked_paper_slot_v1,
            )

            self.ranked_assignment, original_slot = read_ranked_paper_slot_v1(ranked_config)
            if (
                original_slot != slot
                or root.name != ranked_config["session_id"]
                or entry_bound is None
            ):
                raise ValueError("RANKED_PAPER_SESSION_AND_CAP24_REQUIRED")
            self.entry_admission = read_paper_entry_admission_v1(
                ranked_config, self.ranked_assignment
            )
            if self.ranked_assignment.global_assignment:
                i = self.entry_admission.instrument
                if slot.delivery_future and (
                    i.expiry_time is None
                    or initial_market.expiry_unix
                    != datetime.fromisoformat(i.expiry_time.replace("Z", "+00:00")).timestamp()
                ):
                    raise ValueError("RANKED_PAPER_ADMISSION_EXPIRY_CHANGED")
                inventory = initial_market.source_observations["instrument"].payload["data"]
                if len(inventory) != 1 or (
                    i.contract_value_currency,
                    Decimal(i.contract_value),
                    Decimal(i.tick_size),
                    Decimal(i.lot_size),
                    Decimal(i.minimum_order_size),
                ) != (
                    slot.base_currency,
                    Decimal(inventory[0]["ctVal"]),
                    self.contract.tick_size,
                    initial_market.lot_size,
                    self.minimum_order_quantity,
                ):
                    raise ValueError("RANKED_PAPER_ADMISSION_CONTRACT_GRID_CHANGED")
            self.entry_admission.require_binding_v1(entry_bound)
            ranking_evidence = {
                "ranked_config": ranked_config,
                "n5_assignment": self.ranked_assignment.reference(),
            }
            if "paper_entry_admission" in ranked_config:
                ranking_evidence["paper_entry_admission"] = self.entry_admission.reference()
        elif entry_bound is not None:
            raise ValueError("RANKED_PAPER_N5_SOURCE_REQUIRED")
        self.bound = entry_bound or BoundInstrumentV1(
            instrument_id=self.slot.instrument_id,
            venue_native_id=self.slot.native_id,
            ranking_snapshot_id="",
            ranking_integrity_digest="",
            universe_snapshot_id="",
            selection_id=f"paper-fixed:{self.slot.native_id}",
            selection_integrity_digest=self.binding_digest,
            selection_state="EXPLICIT_SINGLE_INSTRUMENT_PAPER",
        )
        self.reconciliation = (
            build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
                bound_instrument_id=self.slot.instrument_id,
                session_id=root.name,
                repository_sha=revision,
            )
        )
        self.cursor_root = root / ENTRY_MARK_STATE_DIRECTORY / self.slot.lane_id
        self.episode_config_digest = layer_c_derived_exit_policy_adverse_config_digest_v1(
            profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
        )
        profile = {
            "schema": "bounded_single_instrument_paper_profile.v1",
            "execution_environment": _MODE,
            "instrument_binding": self.bound.to_dict(),
            **ranking_evidence,
            "duration_seconds": duration,
            "repository_sha": revision,
            "source_tree_sha256": repository_source_digest_v1(),
            f"initial_equity_{slot.quote_currency.lower()}": str(self.initial_equity),
            "opening_allocation_usdc": str(PAPER_ALLOCATION_USDC),
            "allocation_fx": str(allocation_fx),
            "allocation_fx_source": fx_source,
            "entry_budget": self.budget.to_dict_v1(),
            "contract": self.contract.to_dict(),
            **(
                {"venue_minimum": str(self.minimum_order_quantity)}
                if initial_market.venue_minimum is not None
                else {}
            ),
            "fee_rate": str(PAPER_FEE_RATE),
            "fee_model_source": (
                "ISOLATED_PAPER_FEE_ASSUMPTION"
                if "_UM_XPERP-" not in self.slot.native_id
                else "https://www.okx.com/en-eu/help/okx-x-perps-eea-fees-overview"
            ),
            "fee_model": (
                "SIMULATED_BASE_TAKER"
                if "_UM_XPERP-" not in self.slot.native_id
                else "PUBLIC_EEA_BASE_TAKER"
            ),
            "funding_model": (
                "NO_PERIODIC_FUNDING"
                if self.slot.delivery_future
                else "OKX_REALIZED_RATE_PRECEDING_FINAL_MARK_CLOSE"
            ),
            "venue_order_transport": False,
            "authority": "NONE",
            "binding": identity,
        }
        profile_path = root / "paper-profile.json"
        self.slot2_initial_funding = None
        if slot.lane_id == "LANE_2" and ranked_config is not None:
            from . import slot2_paper_initial_funding_v1 as handoff

            if handoff.PIN in ranked_config.get("paper_account_opening", {}):
                self.slot2_initial_funding = handoff.initial_proof(
                    self._initial_evidence_root(), ranked_config, initial_market
                )
                profile[handoff.PROOF] = self.slot2_initial_funding
        self.slot5_initial_funding = None
        self._slot5_capital_enabled = False
        if (
            isinstance(slot, IndependentSlot5PaperV1)
            and ranked_config is not None
            and ranked_config.get("independent_slot5_session") == root.name
        ):
            from .slot5_paper_capital_v1 import RULE_DIGEST, RULE_FIELD
            from .slot5_paper_funding_v1 import PIN, PROOF, initial_proof

            from . import slot5_paper_opening_v1 as opening5

            if opening5.PIN in ranked_config.get("paper_account_opening", {}):
                self.slot5_initial_funding = opening5.initial_proof(
                    self._initial_evidence_root(), ranked_config, initial_market
                )
                profile[PROOF] = self.slot5_initial_funding
            elif PIN in ranked_config.get("paper_account_opening", {}):
                profile[PROOF] = initial_proof(initial_market)

            # Never retrofit a rule to a session that started without one.
            if not resume_flat or RULE_FIELD in json.loads(profile_path.read_bytes()):
                profile[RULE_FIELD] = RULE_DIGEST
                self._slot5_capital_enabled = True
        if resume_flat:
            if profile_path.read_bytes() != canonical_bytes_v1(profile):
                raise ValueError("UP_PAPER_ORIGINAL_FLAT_PROFILE_REQUIRED")
        else:
            root.mkdir(mode=0o700)
            immutable_json_v1(profile_path, profile)
            if (
                self.slot2_initial_funding is not None
                and profile_path.read_bytes() != canonical_bytes_v1(profile)
            ):
                raise ValueError("SLOT2_INITIAL_PROFILE_READBACK")
            if (
                self.slot5_initial_funding is not None
                and profile_path.read_bytes() != canonical_bytes_v1(profile)
            ):
                raise ValueError("SLOT5_FUNDING_PROFILE_READBACK")

    def _initial_evidence_root(self):
        return self.root

    def _require_current_global_assignment(self):
        if self.ranked_assignment is None or not self.ranked_assignment.global_assignment:
            return
        from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1

        if read_ranked_run_slot_v1(self.ranked_config) != self.ranked_assignment:
            raise ValueError("RANKED_PAPER_GENERATION_CHANGED")

    def step_v1(
        self, market, *, clock=time, paper_card=None, prechecked_card=None, prechecked_source=None
    ):
        from src.ops.slot_entry_review_v1 import slot_entry_review_v1

        with exclusive_v1(self.root / ".paper-opening.lock"), slot_entry_review_v1() as bind_review:
            if self._reconcile_only:
                raise ValueError("SLOT2_PAPER_OPENING_RECONCILIATION_ONLY")
            self._require_current_global_assignment()
            if (
                self.ranked_assignment is not None
                and self.ranked_assignment.global_assignment
                and paper_card is None
            ):
                raise ValueError("RANKED_PAPER_CURRENT_CARD_REQUIRED")
            if (self.root / "opening-plan.json").exists():
                raise ValueError("ZKP_PAPER_OPENING_ALREADY_RETAINED")
            if (
                market.slot != self.slot
                or market.minimum_order_quantity != self.minimum_order_quantity
                or market.native_contract != self.contract
                or market.policy != self.liquidity_policy
            ):
                raise ValueError("ZKP_PAPER_CONTRACT_OR_POLICY_DRIFT")
            market_checks = {
                side: market.assess_opening_liquidity_v1(side=side) for side in ("BUY", "SELL")
            }
            evidence = {
                "market_precheck": market_checks,
                "observed_unix": market.observed_unix,
                "mark_event_unix": market.market_event_unix,
                "source_hashes": market.source_hashes,
                **market.funding_evidence(),
            }
            if not paper_fill_fresh_v1(market, clock()):
                return {
                    **evidence,
                    "status": "BLOCKED",
                    "reason": "ZKP_PAPER_MARKET_EXPIRED_AT_CHECK",
                }
            if paper_card is None and not any(
                check["risk_admitted"] for check in market_checks.values()
            ):
                return {**evidence, "status": "WAITING_FOR_LIQUID_MARKET"}
            window = (market.g17_c1_open_unix, market.g17_window_digest)
            if window != self._g17_window:
                if self._g17_window is not None and window[0] <= self._g17_window[0]:
                    return {
                        **evidence,
                        "status": "BLOCKED",
                        "reason": "ZKP_PAPER_FINALIZED_MARK_WINDOW_CHANGED",
                    }
                g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                    evidence_store_root=self.root,
                    bound_instrument=self.bound,
                    mark_candles_payload=market.g17_payload,
                    receive_or_capture_timestamp=market.g17_acquired_at,
                )
                producer = g17.producer
                if self._resume_flat and producer is not None and not g17.fail_closed:
                    producer = verified_paper_g17_producer_v1(g17, market)
                elif not g17.estimate_present:
                    producer = None
                if g17.fail_closed or producer is None:
                    return {
                        **evidence,
                        "status": "BLOCKED",
                        "reason": g17.reason_code or "ZKP_PAPER_G17_ABSENT",
                    }
                self._g17_window, self._g17_producer = window, producer
                self._resume_flat = False
            # Distinct Marks in one minute share the in-process finalized estimate.
            # Restoring a checkpoint alone cannot rematerialize that estimate.
            cycle_id = f"{self.root.name}:paper:{int(market.market_event_unix * 1000)}"
            card_check = None
            if paper_card is not None:
                from .paper_card_deferral_v1 import review_paper_entry_mark_v1

                cards, version = paper_card
                if (
                    cards.root != self.root / "instrument-cards" / self.slot.lane_id
                    or cards.session_id != self.root.name
                    or cards.bound != self.bound
                ):
                    raise ValueError("PAPER_ENTRY_CARD_SESSION_MISMATCH")

                def card_check(event, price):
                    review = review_paper_entry_mark_v1(
                        cards, version, event, price, market=market, clock=clock
                    )
                    if not market.index_is_current_v1(clock()):
                        raise ValueError("PAPER_ENTRY_CARD_PRICE_EXPIRED")
                    evidence["entry_review"] = review
                    bind_review(cards.entry_card_v1(), review, "PAPER")
                    return review
            elif prechecked_card is not None:
                evidence["entry_review"] = prechecked_card
                bind_review(prechecked_source, prechecked_card, "PAPER")

            if card_check is None and not market.index_is_current_v1(clock()):
                return {**evidence, "status": "BLOCKED", "reason": "PAPER_PRICE_EXPIRED_AT_ENTRY"}
            entry = run_first_entry_mark_cycle_v2(
                offline_state_root=self.root,
                lane_id=self.slot.lane_id,
                bound=self.bound,
                cycle_id=cycle_id,
                observed_unix=market.observed_unix,
                candles_payload=market.candles_payload,
                mark_price_payload=market.mark_payload,
                index_tickers_payload=market.index_payload,
                index_acquired_at_utc=market.index_acquired_at,
                dated_paper_contract=self.slot.delivery_future,
                mark_acquired_at_utc=market.mark_acquired_at,
                bid_px=float(market.book.bids[0][0]),
                ask_px=float(market.book.asks[0][0]),
                volume=float(market.volume_contracts),
                open_interest=float(market.oi_contracts),
                funding_rate=float(market.funding_rate),
                venue_flat=self.accounting.position is None,
                g17_producer=self._g17_producer,
                reconciliation=self.reconciliation,
                budget_binding=FirstEntryBudgetBindingV2(
                    str(self.root), self.scope.account_identity, self.root.name, False
                ),
                review_paper_card=card_check,
                paper_card_prechecked=prechecked_card is not None,
            )
            if entry.cycle is None:
                return {**evidence, "status": entry.status}
            cycle = entry.cycle
            evidence.update(
                {
                    "status": entry.status,
                    "cycle_id": cycle.cycle_id,
                    "decision_outcome": cycle.decision_outcome,
                    "reason": cycle.input_blocker,
                    "mark_event_unix": entry.mark_event_unix,
                    "c1_open_unix": entry.candle_open_unix,
                }
            )
            decision_path = self.root / "decisions" / f"{int(market.market_event_unix * 1000)}.json"
            if entry.status != "ENTRY_DECIDED":
                if "entry_review" in evidence:
                    from src.ops.slot_entry_followup_v1 import follow_rejections_v1

                    follow_rejections_v1(
                        self,
                        evidence,
                        market,
                        mode="PAPER",
                        session=self.root.name,
                        replay=cycle.replay,
                    )
                try:
                    immutable_json_v1(decision_path, evidence)
                except BaseException:
                    self._slot_followup = None
                    raise
                return evidence
            if self.entry_admission is not None:
                self.entry_admission.require_current_v1(clock())
            result = self._prepare_fill(cycle, market, market_checks, clock)
            fill = result.pop("fill", None)
            evidence.update(result)
            if fill is not None:
                evidence["fill"] = fill.to_dict()
                from src.ops.slot_entry_review_v1 import verify_measured_opening_v1

                verify_measured_opening_v1(self, cycle, fill, evidence, clock)
            immutable_json_v1(decision_path, evidence)
            if fill is None:
                return evidence
            # Journal the canonical intent and every price/cost binding before accounting.
            if self.entry_admission is not None:
                self.entry_admission.require_current_v1(clock())
            opening = {
                **evidence,
                "authority": "NONE",
                "decision_cursor": cycle.outgoing_cursor.to_dict(),
            }
            self._require_current_global_assignment()
            immutable_json_v1(self.root / "opening-plan.json", opening)
            booked = self._book_opening(cycle.cycle_id, self._g17_producer, opening, fill)
            if "entry_review" in evidence:
                booked = dict(booked, entry_review=evidence["entry_review"])
            return booked

    def _prepare_fill(self, cycle, market, market_checks, clock):
        replay = cycle.replay
        parent = replay.evidence
        side = {"enter_long": "LONG", "enter_short": "SHORT"}[cycle.decision_outcome]
        fill_side = "BUY" if side == "LONG" else "SELL"
        check = market_checks[fill_side]
        cap = getattr(self, "measured_cap", None)
        if cap is not None and check["risk_admitted"]:
            check = dict(
                check,
                quantity_cap_contracts=str(min(cap, Decimal(check["quantity_cap_contracts"]))),
            )
        if not check["risk_admitted"]:
            return {"status": "BLOCKED", "reason_codes": check["reason_codes"]}
        distance, reasons = resolve_current_productive_live_29p_adverse_exit_distance_v1(replay)
        if distance is None:
            return {"status": "BLOCKED", "reason_codes": list(reasons)}
        distance = Decimal(str(distance))
        stop = derive_protective_stop_price_from_adverse_exit_v0(
            selected_side=side, reference_price=market.mark, adverse_exit_distance=distance
        )
        if stop is None:
            return {"status": "BLOCKED", "reason_codes": ["ZKP_PAPER_PROTECTIVE_STOP_INVALID"]}
        _, portfolio, cap = current_paper_slot_capital_v1(self.accounting, self.budget, market)
        equity = portfolio.equity
        loss_limit = min(self.budget.per_slot_test_loss_limit * market.quote_per_usdc, equity)
        sizing = paper_sizing_v1(
            decision_id=parent.decision_id,
            input_digest=parent.input_digest,
            side=side,
            market=market,
            stop=stop,
            distance=distance,
            equity=equity,
            cap=cap,
            loss_limit=loss_limit,
            budget=self.budget,
            config_digest=self.binding_digest,
            instrument=paper_constraints_v1(market),
            quantity_cap=Decimal(check["quantity_cap_contracts"]),
        )
        size = evaluate_capital_risk_sizing_v1(sizing)
        sizing_evidence = {}
        if (
            standalone_paper_rules_v1(self.slot)
            and size.final_quantity > 0
            and size.canonical_position_sizing is not None
        ):
            quantity_cap = _slot2_opening_quantity_cap(
                market, sizing, fill_side, size.final_quantity
            )
            sizing_evidence = {
                "opening_sizing_contracts": {
                    "before_cost_reserve": str(size.final_quantity),
                    "cost_covered_cap": str(quantity_cap) if quantity_cap is not None else None,
                }
            }
            if quantity_cap is None:
                return {
                    "status": "BLOCKED",
                    **sizing_evidence,
                    "reason_codes": ["ZKP_PAPER_ENTRY_NOTIONAL_OR_COST_LIMIT"],
                }
            if quantity_cap < size.final_quantity:
                sizing = replace(sizing, configured_quantity_cap=quantity_cap)
                size = evaluate_capital_risk_sizing_v1(sizing)
        plan = build_canonical_order_intent_v1(
            CanonicalOrderIntentBuildInputV1(
                sizing_input=sizing,
                sizing_decision=size,
                intent_id=f"{cycle.cycle_id}:paper",
                trading_epoch=str(parent.trading_epoch),
                canonical_trading_logic_version="first_entry_mark_clock_v2",
                intent_action=cycle.decision_outcome.upper(),
                policy_digest=self.budget.digest_v1(),
                order_type_policy="MARKET_ONLY",
                price_policy="EXPLICIT_NONE",
                time_in_force_policy="GTC",
                max_slippage_policy="NONE",
                expected_position_side=side,
                current_reconciled_exposure=_ZERO,
            )
        )
        intent = plan.intent
        if intent is None:
            return {
                "status": "BLOCKED",
                **sizing_evidence,
                "reason_codes": list(size.reason_codes) + list(plan.reason_codes),
            }
        if (
            intent.submission_authorized
            or intent.execution_eligible
            or intent.adapter_compatible
            or intent.reduce_only
            or intent.network_effect != "NONE"
            or intent.authority_effect != "NONE"
            or (intent.instrument_id, intent.side, intent.decision_id)
            != (self.slot.instrument_id, side, parent.decision_id)
        ):
            raise ValueError("ZKP_PAPER_INTENT_SCOPE_OR_AUTHORITY_VIOLATION")

        budget_assessment = assess_instrument_budget_v1(
            market=market,
            available_usdc=max(_ZERO, min(cap, equity)) / market.quote_per_usdc,
            side=fill_side,
            quantity_contracts=intent.quantity,
        )
        liquidity = budget_assessment["liquidity"]
        result = {
            "status": "BLOCKED",
            "decision_id": parent.decision_id,
            **sizing_evidence,
            "intent": canonical_order_intent_to_semantic_dict(intent),
            "liquidity": liquidity,
            "budget_assessment": budget_assessment,
            "reason_codes": liquidity["reason_codes"],
        }
        if not liquidity["risk_admitted"]:
            return result
        now = clock()
        if not paper_fill_fresh_v1(market, now):
            return {**result, "reason_codes": ["ZKP_PAPER_MARKET_EXPIRED_AT_FILL"]}
        price, close_price = (
            Decimal(liquidity[f"open_price_{self.slot.quote_currency.lower()}"]),
            Decimal(liquidity[f"close_price_{self.slot.quote_currency.lower()}"]),
        )
        costs, covered = _opening_costs(
            market,
            fill_side,
            intent.quantity,
            price,
            close_price,
            stop,
            distance,
            cap,
            equity,
            loss_limit,
        )
        # Sizing and admission use the conservative quote. For a ranked
        # opening book the actual levels, just as on the net reversal.
        from .slot2_paper_reversal_v1 import opening_book_proof_v1, ranked_book_required_v1

        if covered and ranked_book_required_v1(self.slot):
            execution = market.book.execution_v1(fill_side, intent.quantity)
            if execution is None:
                return {**result, "reason_codes": ["ZKP_PAPER_ENTRY_DEPTH_INSUFFICIENT"]}
            average, turnover = execution
            result["opening_book_v1"] = opening_book_proof_v1(market)
            if price * intent.quantity != turnover:
                price = average
                costs, covered = _opening_costs(
                    market,
                    fill_side,
                    intent.quantity,
                    price,
                    close_price,
                    stop,
                    distance,
                    cap,
                    equity,
                    loss_limit,
                    turnover=turnover,
                )
        result["costs"] = {
            "currency": market.slot.quote_currency,
            **(
                {"settlement_currency": market.slot.settlement_currency}
                if market.slot.settlement_currency != market.slot.quote_currency
                else {}
            ),
            **{name: str(amount) for name, amount in costs.items()},
            **market.cost_deadlines,
            "notional_limit": str(cap),
            "loss_limit": str(loss_limit),
        }
        if not covered:
            return {**result, "reason_codes": ["ZKP_PAPER_ENTRY_NOTIONAL_OR_COST_LIMIT"]}
        if self.slot.lane_id == "LANE_5" and hasattr(clock, "before_paper_fill"):
            clock.before_paper_fill(
                "OPEN", parent.decision_id, intent.quantity if side == "LONG" else -intent.quantity
            )
            now = clock()
            if not paper_fill_fresh_v1(market, now):
                return {**result, "reason_codes": ["ZKP_PAPER_MARKET_EXPIRED_AT_FILL"]}
        return {
            **result,
            "status": "SIMULATED_FILL_ADMITTED",
            "fill": SimulatedFillInputV1(
                fill_id=f"paper:{intent.semantic_digest}",
                instrument_id=self.slot.native_id,
                side=fill_side,
                quantity=intent.quantity,
                mark_price=market.mark,
                fill_price=price,
                fee=costs["entry_fee"],
                slippage_cost=costs["entry_slippage"],
                notional=costs["entry_notional"],
                event_time_unix=now,
            ),
        }

    def reconcile_slot2_opening_v1(self, raw_cursor):
        """Finish a retained, already admitted Paper entry under the driver lock."""
        from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_typed_vol_mark_history_checkpoint_v1 import (
            CHECKPOINT_PER_RUN_DIRNAME,
            current_productive_g17_checkpoint_path_v1,
        )
        from src.ops.portfolio_capital_reservation_budget_v1.slot_economic_source_v1 import _fill

        with exclusive_v1(self.root / ".paper-opening.lock"):
            opening = json.loads((self.root / "opening-plan.json").read_bytes())
            event_ms = int(opening["mark_event_unix"] * 1000)
            decision = json.loads((self.root / "decisions" / f"{event_ms}.json").read_bytes())
            fill = _fill(opening["fill"])
            window = json.loads((self.root / "window.json").read_bytes())
            started_at = window["started_at"]
            if (
                not standalone_paper_rules_v1(self.slot)
                or opening
                != dict(decision, authority="NONE", decision_cursor=opening["decision_cursor"])
                or opening["status"] != "SIMULATED_FILL_ADMITTED"
                or opening["cycle_id"] != f"{self.root.name}:paper:{event_ms}:{self.slot.lane_id}"
                or opening["entry_review"]["binding"] != self.bound.to_dict()
                or opening["intent"]["decision_id"] != opening["decision_id"]
                or fill.fill_id != "paper:" + canonical_digest_v1(opening["intent"])
                or fill.instrument_id != self.slot.native_id
                or not started_at <= fill.event_time_unix < started_at + window["duration_seconds"]
                or any(
                    (self.root / d).exists() for d in ("funding", "reversals", "opening-fill.json")
                )
            ):
                raise ValueError("SLOT2_PAPER_ORIGINAL_OPENING_PLAN_REQUIRED")

            # Restore the decision's finalized G17 history and rematerialize its estimate.
            checkpoint = current_productive_g17_checkpoint_path_v1(
                self.root / CHECKPOINT_PER_RUN_DIRNAME
            )
            history = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.restore_from_persistence_v1(
                persistence_path=checkpoint
            ).history
            producer = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(
                venue=history.venue,
                canonical_instrument_id=self.bound.instrument_id,
                venue_instrument_id=self.slot.native_id,
            )
            for record in history.trailing_window_records_v1():
                producer.ingest_finalized_pt1m_mark_sample_v1(sample=record.market_sample_identity)
            frame = opening["decision_cursor"]["entry_assessment_frame"]
            volatility = json.loads(frame["market_context"]["canonical"])[
                "canonical_volatility_estimate"
            ]
            port = producer.output_port_v1()
            if (
                port.estimate is None
                or port.estimate.source_digest != volatility["source_digest"]
                or port.as_of_event_time.timestamp() != opening["c1_open_unix"]
            ):
                raise ValueError("SLOT2_PAPER_OPENING_G17_MISMATCH")
            self._book_opening(
                opening["cycle_id"], producer, opening, fill, recovery_cursor=raw_cursor
            )

    def _opening_episode(self, args, fill, sources):
        return create_position_episode_from_simulated_accounting_v1(
            **args, session=self.accounting, fills=(fill,), source_archive_root=sources
        )

    def _book_opening(self, cycle_id, producer, opening, fill, *, recovery_cursor=None):
        applied = self.accounting.apply_fill(fill)
        position = self.accounting.position
        side = "long" if fill.side == "BUY" else "short"
        if position is None or position.side.value.lower() != side or position.qty != fill.quantity:
            raise ValueError("ZKP_PAPER_ACCOUNTING_OPEN_POSITION_UNPROVEN")
        identity = bind_simulated_accounting_episode_identity_v1(
            identity=PositionEpisodeIdentityV1(
                self.slot.lane_id,
                self.slot.instrument_id,
                self.slot.native_id,
                "pending",
                side,
                self.scope,
            ),
            opening_fill=fill,
        )
        state = self.root / "episodes" / identity.episode_id
        sources = self.root / "episode-sources"
        args = dict(
            identity=identity,
            state_root=state,
            repository_sha=self.revision,
            config_digest=self.episode_config_digest,
            writer_session_id=self.root.name,
        )
        episode = None
        if recovery_cursor is not None:
            payload, _ = _verify(identity=identity, session=self.accounting, fills=(fill,))
            source = sources / (canonical_digest_v1(payload) + ".json")
            if any(p != source for p in sources.glob("*")) or any(
                p != state for p in state.parent.glob("*")
            ):
                raise ValueError("SLOT2_PAPER_OPENING_ACCOUNT_MISMATCH")
            if state.exists():
                episode = recover_position_episode_from_simulated_accounting_v1(
                    **args, source_path=source
                )
            published = episode.binding.current_cursor_publication if episode else None
            before = opening["decision_cursor"]
            if published and published["incoming_digest"] != canonical_digest_v1(before):
                raise ValueError("SLOT2_PAPER_OPENING_CURSOR_MISMATCH")
            if recovery_cursor != before and (
                not published or recovery_cursor != published["outgoing_payload"]
            ):
                raise ValueError("SLOT2_PAPER_OPENING_CURSOR_MISMATCH")
        if episode is None:
            episode = self._opening_episode(args, fill, sources)
        publication = publish_confirmed_first_entry_c1_v2(
            episode=episode,
            cursor_root=self.cursor_root,
            g17_producer=producer,
            writer_session_id=self.root.name,
            retain_opening=lambda: canonical_digest_v1(opening),
        )
        receipt = {
            "status": "FIRST_FILL_BOOKED",
            "authority": "NONE",
            "execution_environment": _MODE,
            "lane_id": self.slot.lane_id,
            "cycle_id": cycle_id,
            "decision_id": opening["decision_id"],
            "episode_id": identity.episode_id,
            "accounting_output_digest": applied.accounting_output_digest,
            "accounting": self.accounting.portfolio_state().to_dict(),
            "fill": fill.to_dict(),
            "c1_publication": publication,
            "opening_plan_digest": canonical_digest_v1(opening),
            **(
                {"funding_selection": opening["funding_selection"]}
                if "funding_selection" in opening
                else {}
            ),
            "budget_assessment": opening["budget_assessment"],
            "costs": opening["costs"],
            "orders_sent": 0,
            "permits_created": 0,
        }
        if self.slot.lane_id == "LANE_2" and self.ranked_config is not None:
            from .slot2_paper_capital_v1 import record_booking

            record_booking(self.ranked_config, self.accounting, opening, receipt)
        elif self._slot5_capital_enabled:
            from .slot5_paper_capital_v1 import record_booking

            record_booking(self.ranked_config, self.accounting, opening, receipt)
        immutable_json_v1(self.root / "opening-fill.json", receipt)
        return receipt
