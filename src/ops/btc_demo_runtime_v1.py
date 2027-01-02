"""Concrete Slot-3 Demo ports: original Core, writer, POST and GET consumers."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock
import time
from urllib.parse import urlencode
from uuid import uuid4

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.slot3_demo_observation_v1 import after_step_v1, note_plan_v1
from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1
from src.ops.btc_demo_bounded_host_v1 import (
    Slot3StaleMarkWithBacklogV1,
    validate_btc_demo_host_config_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_baseline_v1 import (
    EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
)
from src.ops.btc_demo_budget_owner_v3 import BtcDemoBudgetOwnerV3, CONTRACT
from src.ops.btc_demo_budget_reconciliation_host_v1 import BtcDemoBudgetReconciliationHostV1
from src.ops.btc_demo_offline_trading_host_v1 import (
    BtcDemoOfflineTradingHostV1,
    BtcDemoMarketObservationV1,
)
from src.ops.btc_demo_kill_switch_v1 import slot3_demo_gate_path_v1
from src.ops.btc_demo_entry_submit_v1 import (
    BtcDemoEntryPostContextV1,
    btc_demo_entry_reader_v1,
    capture_btc_demo_entry_quantity_v1,
    execute_btc_demo_entry_post_v1,
)
from src.ops.btc_demo_bounded_post_owner_v1 import BtcDemoBoundedPostOwnerV1
from src.ops.btc_demo_session_control_v1 import (
    BoundedDemoSessionRegistrationV1,
    validate_session_control_v1,
)
from src.ops.full_core_live_path_composition_root_v1.checkout_independent_credential_okx_venue_auth_headers_v1 import (
    FullCoreK1BoundVenueAuthHandleV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_post_pending_observation_v1 import (
    capture_current_post_pending_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    extract_ticker_fields_v1,
    extract_open_interest_v1,
    extract_funding_rate_v1,
    extract_finalized_candle_closes_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
    extract_full_core_g17_pt1m_mark_ingest_fields_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_typed_vol_mark_history_checkpoint_v1 import (
    DISPOSITION_RESTORED,
)
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
    K1AccountObservationSourceV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.absolute_movement_cost_v1 import (
    EntryPublicMarkSourceV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import (
    PortfolioBudgetHostV1,
    AuthenticatedEntryEpisodeRequestV1,
    collect_host_account_observation_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.slot_loss_budget_v1 import (
    SlotCapitalAllocationV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
    require_btc_testnet_slot_scope_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1


def _entry_funding_fresh(push, now):
    from src.ops.full_core_live_path_composition_root_v1.constants_v1 import (
        NUMERIC_EQUITY_TTL_SECONDS,
    )

    # Leave one second for card assembly. The card still enforces the actual TTL.
    return 0 <= now - push.received < NUMERIC_EQUITY_TTL_SECONDS - 1


def _align_entry_histories(rows, queries, read):
    """Retry only the lagging original inside this acquisition. Never edit candles."""
    mark = int(rows["mark"].payload["data"][0]["ts"])
    expected = mark // 60000 * 60000 - 60000
    ends = {}
    for key in ("candles", "g17"):
        ends[key] = max(
            (int(row[0]) for row in rows[key].payload["data"] if row and row[-1] == "1"),
            default=None,
        )
    if set(ends.values()) == {expected, expected - 60000}:
        lagging = min(ends, key=ends.get)
        _, rows[lagging] = read((lagging, queries[lagging]))


def _demo_ticker_fields_v1(payload, *, native_id):
    bid, ask, volume, index = extract_ticker_fields_v1(payload, native_id=native_id)
    if volume is None:
        # The single-instrument demo GET can explicitly report no traded contracts.
        match payload:
            case {"data": [{"instId": instrument, "vol24h": raw}]} if instrument == native_id:
                try:
                    if Decimal(str(raw)).is_zero():
                        volume = 0.0
                except InvalidOperation:
                    pass
    return bid, ask, volume, index


def _replay_verified_demo_g17_window_v1(history, receipt):
    """Recompute the cold estimate only for the window confirmed by this GET."""
    identity = dict(
        venue=history.venue,
        canonical_instrument_id=history.canonical_instrument_id,
        venue_instrument_id=history.venue_instrument_id,
    )
    extracted = extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        receipt.payload, receive_or_capture_timestamp=receipt.acquired_at_utc, **identity
    )
    records = history.trailing_window_records_v1()
    if extracted.failure_codes or [
        (sample.event_time_unix_seconds, sample.mark_price) for sample in extracted.samples
    ] != [(record.event_time.unix_seconds, record.mark_price) for record in records]:
        raise ValueError("BTC_DEMO_G17_RESTART_WINDOW_MISMATCH")

    # This producer is in-memory. The original checkpoint owns future appends.
    producer = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(**identity)
    for record in records:
        producer.ingest_finalized_pt1m_mark_sample_v1(sample=record.market_sample_identity)
    return producer


def fixed_demo_pin_v1(pin):
    """Explicit user pin, with no invented economic rank or Cap23 receipt."""
    if (
        type(pin) is not dict
        or set(pin)
        != {
            "kind",
            "instrument_source",
            "instrument_source_sha256",
            "canonical_instrument_id",
            "native_instrument_id",
        }
        or pin["kind"] != "USER_FIXED_TESTNET_INSTRUMENT"
        or pin["native_instrument_id"] != demo._NATIVE
    ):
        raise ValueError("BTC_DEMO_ORIGINAL_FIXED_PIN_REQUIRED")
    source = Path(pin["instrument_source"])
    if (
        not source.is_absolute()
        or source.resolve() != source
        or sha256(source.read_bytes()).hexdigest() != pin["instrument_source_sha256"]
    ):
        raise ValueError("BTC_DEMO_FIXED_PIN_SOURCE_CHANGED")
    original = json.loads(source.read_bytes())
    row = original["instrument"]
    if (
        original["environment"] != "TESTNET"
        or original["purpose"] != "INSTRUMENT_IDENTITY"
        or row["canonical_instrument_id"] != pin["canonical_instrument_id"]
        or row["venue_native_inst_id"] != demo._NATIVE
    ):
        raise ValueError("BTC_DEMO_FIXED_PIN_IDENTITY_MISMATCH")
    evidence = digest(pin)
    return BoundInstrumentV1(
        instrument_id=pin["canonical_instrument_id"],
        venue_native_id=demo._NATIVE,
        ranking_snapshot_id="USER_PIN_NO_ECONOMIC_RANKING",
        ranking_integrity_digest=evidence,
        universe_snapshot_id=pin["instrument_source_sha256"],
        selection_id="USER_FIXED_TESTNET:" + evidence,
        selection_integrity_digest=evidence,
        selection_state="SELECTED",
        ranking_policy_id="USER_PIN_NO_CAP23_RANKING_CLAIM",
        ranking_policy_version="1",
    )


def configured_demo_bound_v1(config):
    from src.ops.slot3_demo_ranked_binding_v1 import KIND, ranked_demo_bound_v1

    pin = config["fixed_pin"]
    if pin.get("kind") == KIND:
        return ranked_demo_bound_v1(pin, config=config)
    return fixed_demo_pin_v1(pin)


class BtcDemoRuntimeV1:
    """One process around the original Slot-3 contracts. No work in __init__."""

    def __init__(
        self,
        *,
        config,
        signing_handle,
        clock=time.time,
        execution_integrity_backend=None,
        opener_factory=None,
        occupied_stream_factory=None,
    ):
        self.config = deepcopy(validate_btc_demo_host_config_v1(config))
        if (
            type(signing_handle) is not FullCoreK1BoundVenueAuthHandleV1
            or signing_handle.execution_environment != "TESTNET"
        ):
            raise ValueError("BTC_DEMO_RUNTIME_TESTNET_SIGNER_REQUIRED")
        self.handle, self.clock = signing_handle, clock
        self.integrity, self.post_opener = execution_integrity_backend, opener_factory
        self.root = Path(config["testnet_root"])
        self.first = self.portfolio = self.post_owner = None
        self.registration = None
        self.funding_websocket = False
        self._funding_feed = None
        self.reads = None
        self.transport = None
        self.inventory = None
        self._g17_final_window = None
        self._opening_g17_replay = None
        self._previous_entry_market = None
        from src.ops.btc_demo_bounded_host_v1 import SLOT3_EVENT_CONFIG

        self._event_clock = self.config["schema"] == SLOT3_EVENT_CONFIG
        self._stream_factory = occupied_stream_factory
        self._stream = None
        self._market_contexts = []
        self._advance_reads = None
        self._retired_reads = None
        self._account_read_lock = Lock()
        self._pretrade_read_lock = Lock()
        self._occupied_ddo_writer = None
        self._observation_clock_id = uuid4().hex if self._event_clock else None
        self._projection_writer = None
        self._projection_losses = []
        self._projected_bookings = {}

    @property
    def owner(self):
        return self.portfolio.owner if self.portfolio is not None else self.first.budget.owner

    def start_or_recover_v1(self, *, operator_start):
        from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_baseline_v1 import (
            resolve_and_assert_live_post_execution_baseline_v1,
        )
        from src.ops.exit_policy_producer_binding_v1.constants_v1 import (
            FROZEN_PROFIT_PROTECTION_DISTANCE,
        )
        from trading.master_v2.layer_c_scope_event_distance_binding_v1 import (
            layer_c_derived_exit_policy_adverse_config_digest_v1,
        )

        self.bound = configured_demo_bound_v1(self.config)
        sha = resolve_and_assert_live_post_execution_baseline_v1(
            declared_baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
            integrity_backend=self.integrity,
        )
        if sha != self.config["repository_sha"]:
            raise ValueError("BTC_DEMO_RUNTIME_SOURCE_REVISION_MISMATCH")
        if self.registration is not None:
            operator_start.validate_v1(
                config=self.config, now_unix=self.clock(), existing_registration=self.registration
            )
            return self.registration
        policy_path = Path(self.config["entry_budget_policy_path"])
        if (
            not policy_path.is_absolute()
            or sha256(policy_path.read_bytes()).hexdigest()
            != self.config["entry_budget_policy_sha256"]
        ):
            raise ValueError("BTC_DEMO_RUNTIME_ORIGINAL_POLICY_CHANGED")
        policy = load_slot_entry_budget_v1(policy_path)
        if policy.require_xperp_liquidation_projection:
            raise ValueError(
                "BTC_DEMO_ADDITIONAL_LIQUIDATION_POLICY_REQUIRES_ITS_ORIGINAL_CUSTODY_BINDING"
            )
        self.policy = replace(
            policy, allowed_slot_ids=("LANE_3",), aggregate_reserved_notional_limit=Decimal(25)
        )
        require_btc_testnet_slot_scope_v1(self.policy, {"LANE_3": self.bound})
        recover = (self.root / "testnet-state/budget-owner/owner/reservations.sqlite3").is_file()
        if not recover:
            operator_start.validate_v1(config=self.config, now_unix=self.clock())
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            from src.ops.slot3_btc_trial_v1 import claim

            claim(self.root, operator_start)
            lane = self.root / "testnet-state/LANE_3"
            lane.mkdir(mode=0o700, parents=True, exist_ok=True)
            immutable_json_v1(
                self.root / "btc-lane3-testnet.json",
                dict(
                    lane="LANE_3",
                    instrument=self.bound.venue_native_id,
                    selection_digest=self.bound.selection_integrity_digest,
                    environment="TESTNET",
                    roots={"lane": str(lane)},
                ),
            )
        lane = demo._demo_lane_root(self.root, bound=self.bound)
        self.cursor = lane / "cursor/LANE_3"
        self.proof_root = lane / "authenticated-execution-proofs"
        self.proof_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.exit_config = layer_c_derived_exit_policy_adverse_config_digest_v1(
            profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
        )
        kwargs = dict(
            durable_root=lane.parent / "budget-owner/owner",
            durable_account_identity=self.config["account_identity"],
            durable_mode="recover" if recover else "create",
            durable_lane_bindings={"LANE_3": self.bound},
            entry_budget_policy=self.policy,
        )
        if not recover:
            kwargs["slot_capital_allocation"] = SlotCapitalAllocationV1(
                self.config["account_identity"],
                "explicit-bounded-demo-start:" + operator_start.digest_v1(),
                (("LANE_3", Decimal(25)),),
            )
        owner = BtcDemoBudgetOwnerV3(**kwargs)
        if recover:
            registration = validate_session_control_v1(owner, owner._bounded_demo_session_control)
            if registration is None:
                owner.close()
                raise ValueError("BTC_DEMO_RUNTIME_ORIGINAL_SESSION_REQUIRED")
            operator_start.validate_v1(
                config=self.config, now_unix=self.clock(), existing_registration=registration
            )
        else:
            now = datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()
            from src.ops.btc_demo_session_control_v1 import ENTRY_PROBE_ACTION
            from src.ops.slot3_btc_trial_v1 import ACTION

            registration = BoundedDemoSessionRegistrationV1(
                single_signal_probe=operator_start.action in (ENTRY_PROBE_ACTION, ACTION),
                native_id=self.bound.venue_native_id,
                session_id=self.config["session_id"],
                account_identity=self.config["account_identity"],
                instrument_id=self.bound.instrument_id,
                started_at_utc=now,
                operator_start_digest=operator_start.digest_v1(),
            )
            owner.register_bounded_demo_session_v1(
                registration, expected_head=owner._store.head, now_utc=now
            )
        self.registration = registration
        budget = BtcDemoBudgetReconciliationHostV1(
            owner=owner,
            bound=self.bound,
            account=self.config["account_identity"],
            testnet_root=self.root,
        )
        self.first = BtcDemoOfflineTradingHostV1(
            budget_host=budget,
            g17_producer=None,
            repository_sha=sha,
            config_digest=self.exit_config,
            writer_session_id=self.config["session_id"],
        )
        self.reads = btc_demo_entry_reader_v1(signing_handle=self.handle, bound=self.bound)
        self.transport = FullCoreProductiveReadOnlyGetTransportV1(
            handle=self.handle, execution_environment="TESTNET", max_request_count=250000
        )
        if self._event_clock:
            from functools import partial
            from src.ops.slot3_demo_observation_v1 import (
                observe_fills_get_v1,
                restore_observed_orders_v1,
            )

            self._observed_order_ids = restore_observed_orders_v1(self)
            self.transport.raw_response_sink_v1 = partial(observe_fills_get_v1, self)
        self.inventory = self._inventory_source_v1(parallel_pending_reads=False)
        self.movement = EntryPublicMarkSourceV1(lane / "public-entry-movement", self.transport)
        self.post_owner = BtcDemoBoundedPostOwnerV1(
            root=lane / "bounded-post-owner", registration=registration, recover=recover
        )
        return registration

    def _inventory_source_v1(self, *, parallel_pending_reads):
        return K1AccountObservationSourceV1(
            credential=self.handle,
            transport=self.transport,
            expected_account_identity=self.config["account_identity"],
            session_id=self.config["session_id"],
            clock=self.clock,
            account_inventory_guard=True,
            slot3_demo_bound=self.bound if isinstance(self.bound, RankedDemoBoundV1) else None,
            inventory_inst_type="FUTURES",
            parallel_pending_reads=parallel_pending_reads,
        )

    def _market_v1(self, *, retain_card_sources=False, retain_occupied_sources=False):
        acquisition = self.config["session_id"] + ":market:" + uuid4().hex
        queries = dict(
            candles=(
                "/api/v5/market/candles",
                dict(
                    instId=self.bound.venue_native_id,
                    bar="1m",
                    limit="105" if retain_card_sources else "101",
                ),
            ),
            g17=(
                "/api/v5/market/history-mark-price-candles",
                dict(instId=self.bound.venue_native_id, bar="1m", limit="100"),
            ),
            mark=(
                "/api/v5/public/mark-price",
                dict(instType="FUTURES", instId=self.bound.venue_native_id),
            ),
            index=(
                "/api/v5/market/index-tickers",
                dict(instId=self.bound.venue_native_id.split("-")[0] + "-USD"),
            ),
            ticker=("/api/v5/market/ticker", dict(instId=self.bound.venue_native_id)),
            interest=(
                "/api/v5/public/open-interest",
                dict(instType="FUTURES", instId=self.bound.venue_native_id),
            ),
            funding=("/api/v5/public/funding-rate", dict(instId=self.bound.venue_native_id)),
        )

        from src.ops.slot3_demo_dated_future_v1 import delivery_expiry_v1, ranked_delivery_v1

        delivery = ranked_delivery_v1(self.bound)
        if delivery:
            queries.pop("funding")
            queries["delivery_contract"] = (
                "/api/v5/account/instruments",
                dict(instId=self.bound.venue_native_id, instType="FUTURES"),
            )
        originals = {}
        pushed = None
        if not delivery and getattr(self, "funding_websocket", False):
            from src.ops.independent_funding_ws_v1 import Subscription, demo_identity, verify_demo

            identity = demo_identity(self.registration)
            if (
                self.transport.execution_environment != "TESTNET"
                or identity["native"] != self.bound.venue_native_id
                or identity["canonical"] != self.bound.instrument_id
                or identity["session"] != self.config["session_id"]
            ):
                raise ValueError("SLOT3_DEMO_FUNDING_BINDING")
            if self._funding_feed is None:
                self._funding_feed = Subscription(identity, self.clock)
                self._funding_feed.start()
                self._funding_feed.ready.wait(3)
            pushed = self._funding_feed.take(identity, acquisition)
            if pushed and retain_card_sources and not _entry_funding_fresh(pushed[0], self.clock()):
                pushed = None
            if pushed:
                funding_query = queries.pop("funding")

        def read(item):
            name, (path, query) = item
            request = dict(
                endpoint=path + "?" + urlencode(query),
                auth_required=name == "delivery_contract",
                pretrade_decision_id=acquisition,
                get_cache_policy=GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
            )
            if retain_card_sources or retain_occupied_sources:
                row, raw = self.transport._get_v1(**request, require_exact_response_url=True)
                originals[name] = raw
            else:
                row = self.transport.get(**request)
            if (
                not row.get_performed
                or row.http_status != 200
                or row.error_class
                or row.payload.get("code") != "0"
            ):
                raise ValueError("BTC_DEMO_MARKET_GET_UNPROVEN:" + name)
            return name, row

        with ThreadPoolExecutor(max_workers=7, thread_name_prefix="btc-demo-market") as worker:
            rows = dict(worker.map(read, queries.items()))
        if retain_card_sources:
            _align_entry_histories(rows, queries, read)
            if pushed and not _entry_funding_fresh(pushed[0], self.clock()):
                _, rows["funding"] = read(("funding", funding_query))
                pushed = None
        now = self.clock()
        if pushed:
            rows["funding"], originals["funding"] = pushed
            verify_demo(*pushed, identity, acquisition, now)
        bid, ask, volume, _ = _demo_ticker_fields_v1(
            rows["ticker"].payload, native_id=self.bound.venue_native_id
        )
        oi = extract_open_interest_v1(
            rows["interest"].payload, native_id=self.bound.venue_native_id
        )
        if delivery:
            receipt = rows["delivery_contract"]
            contract = demo._only(receipt.payload)
            self.bound.check_private_row(contract)
            delivery_expiry_v1(contract, self.bound.venue_native_id, receipt.acquired_at_utc)
            from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
                acquisition_age_seconds_v1,
            )

            acquisition_age_seconds_v1(
                acquired_at_utc=receipt.acquired_at_utc,
                now_utc=datetime.fromtimestamp(now, timezone.utc).isoformat(),
            )
            if not receipt.auth_header_sent or receipt.historical_reuse:
                raise ValueError("SLOT3_DEMO_PRIVATE_DELIVERY_SOURCE_REQUIRED")
            # The core consumes the effective periodic contribution. Preserve its
            # private contract proof on the card instead of inventing a rate event.
            funding = 0.0
        else:
            funding = extract_funding_rate_v1(
                rows["funding"].payload, native_id=self.bound.venue_native_id
            )
        if any(value is None for value in (bid, ask, volume, oi, funding)):
            raise ValueError("BTC_DEMO_MARKET_ORIGINAL_METRICS_REQUIRED")
        final_window = digest(
            [row for row in rows["g17"].payload["data"] if len(row) >= 6 and row[5] == "1"]
        )
        if final_window != self._g17_final_window:
            g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                evidence_store_root=self.root / "g17",
                bound_instrument=self.bound,
                mark_candles_payload=rows["g17"].payload,
                receive_or_capture_timestamp=rows["g17"].acquired_at_utc,
            )
            if g17.fail_closed or g17.producer is None:
                raise ValueError("BTC_DEMO_G17_UNAVAILABLE:" + g17.reason_code)
            producer = g17.producer
            if not g17.estimate_present:
                if (
                    self._g17_final_window is not None
                    or g17.checkpoint_disposition != DISPOSITION_RESTORED
                ):
                    raise ValueError("BTC_DEMO_G17_UNAVAILABLE:ESTIMATE_MISSING")
                producer = _replay_verified_demo_g17_window_v1(producer.history, rows["g17"])
                if producer.output_port_v1().estimate is None:
                    raise ValueError("BTC_DEMO_G17_UNAVAILABLE:ESTIMATE_MISSING")
            self.first.g17 = producer
            self._g17_final_window = final_window
        # Keep the original payload for evidence. Derive only the observation.
        candles = rows["candles"].payload
        if not retain_card_sources:
            data = candles["data"]
            if (
                not isinstance(data, list)
                or len(data) > 101
                or any(
                    not isinstance(row, list)
                    or len(row) < 9
                    or not isinstance(row[0], str)
                    or not row[0].isascii()
                    or not row[0].isdecimal()
                    for row in data
                )
            ):
                raise ValueError("SLOT3_CANDLE_WINDOW_SHAPE")
            closed = data[1:] if data and data[0][8] == "0" else data
            times = [int(row[0]) for row in closed]
            if (
                len(closed) < 100
                or any(row[8] != "1" for row in closed)
                or times[0] != int(rows["mark"].payload["data"][0]["ts"]) // 60000 * 60000 - 60000
                or times[0] % 60000
                or times[0] + 60000 > now * 1000
                or any(a - b != 60000 for a, b in zip(times, times[1:]))
                or (closed is not data and int(data[0][0]) != times[0] + 60000)
            ):
                raise ValueError("SLOT3_CANDLE_WINDOW_INCOMPLETE")
            candles = dict(candles, data=closed[:100])
        obs = BtcDemoMarketObservationV1(
            "USD",
            acquisition,
            now,
            candles,
            rows["mark"].payload,
            rows["mark"].acquired_at_utc,
            bid,
            ask,
            volume,
            oi,
            funding,
            self.portfolio is None,
            index_tickers_payload=rows["index"].payload,
            index_acquired_at_utc=rows["index"].acquired_at_utc,
        )
        return obs, (rows, originals) if retain_card_sources or retain_occupied_sources else rows

    def _ensure_portfolio_v1(self):
        if self.portfolio is None:
            self.first.budget.owner.close()
            self.portfolio = PortfolioBudgetHostV1(
                root=demo._demo_lane_root(self.root, bound=self.bound).parent / "budget-owner",
                private_rest_fetch=self.inventory,
                repository_sha=self.config["repository_sha"],
                session_id=self.config["session_id"],
                expected_account_identity=self.config["account_identity"],
                durable_mode="recover",
                clock=self.clock,
                execution_environment="TESTNET",
                entry_budget_policy=self.policy,
                reconciliation_transport=self.transport,
                execution_incident_state_path=str(slot3_demo_gate_path_v1(self.root)),
                testnet_owner_contract=CONTRACT,
            )
            self.portfolio.recover_owner_for_occupied_execution_v1(
                {"LANE_3": self.bound}, operation="BOUNDED_DEMO_SESSION_RECOVERY"
            )
        return self.portfolio

    def _pair_v1(self):
        from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.topology_v1 import (
            IsolatedLaneSlotV1,
        )

        return IsolatedLaneSlotV1(
            "LANE_3",
            "OCCUPIED",
            self.bound.instrument_id,
            str(self.cursor),
            self.bound.universe_snapshot_id,
            self.bound.ranking_snapshot_id,
            self.bound.ranking_integrity_digest,
        ), self.bound

    def _recovery_v1(self, *, advance=False):
        from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
            recover_submitted_net_reversal_v1,
        )

        host = self._ensure_portfolio_v1()
        recovered = recover_submitted_net_reversal_v1(
            lane_pair=self._pair_v1(), get_budget_host=lambda: host, proof_root=self.proof_root
        )
        if (
            recovered is not None
            and recovered.transport_phase == "MAY_HAVE_SENT"
            and not recovered.booking_digest
        ):
            raise ValueError(
                "BTC_DEMO_NET_RECONCILIATION_REQUIRED:" + str(recovered.reconciliation_blocker)
            )
        # LIVE's global incident writer cannot consume Demo identities. The
        # original Demo proof still fences every unmatched/incident read.
        if advance:
            from src.ops.btc_demo_net_reversal_pretrade_v1 import Slot3OccupiedReadsV1

            previous = None
            for attempt in range(2):
                if self._advance_reads is None:
                    self._advance_reads = Slot3OccupiedReadsV1(self, host)
                try:
                    self._advance_reads.before_poll()
                    # Both sources of the new episode have now passed their
                    # individual barriers. No previous GET remains in flight.
                    if self._retired_reads is not None:
                        self._retired_reads.close()
                        self._retired_reads = None
                        self.owner.require_bounded_demo_risk_window_v1()
                    if previous is not None:
                        previous.require_advanced_journal_v1(host)
                        from src.ops.slot3_demo_observation_v1 import record_stage_v1

                        record_stage_v1(self, "occupied_account_reacquired")
                    break
                except Exception as exc:
                    previous = self._advance_reads
                    self._stop_advance_reads_v1()
                    if attempt or previous.rejected_revision is not exc:
                        raise
                    # Discard both proofs. Reacquire once, before taking a mark
                    # and only for the same confirmed booking. Never retry a POST.
                    previous.require_advanced_journal_v1(host)
                    self.owner.require_bounded_demo_risk_window_v1()
            recovery, prepared = self._advance_reads.account
            proofs = {prepared.proof.reservation_id: prepared.proof}
        else:
            recovery, proofs = host.observe_authenticated_execution_reconciliation_v1(
                {"LANE_3": self.bound},
                proof_root=self.proof_root,
                deliver_authenticated_incidents=False,
            )
        links = host.owner.execution_links_v1(active_only=True)
        if len(links) != 1:
            raise ValueError("BTC_DEMO_ONE_ORIGINAL_ACTIVE_HOLD_REQUIRED")
        rid = next(iter(links))
        proof = proofs.get(rid)
        if proof is None or not recovery.execution_reconciliation.get(rid, {}).get("matched"):
            raise ValueError("BTC_DEMO_ENTRY_RECONCILIATION_REQUIRED")
        if proof.quantity_incident is not None:
            raise ValueError("BTC_DEMO_QUANTITY_INCIDENT_REQUIRES_SCOPED_RECONCILIATION")
        request = AuthenticatedEntryEpisodeRequestV1(self.proof_root, proof)
        recovery.inspect_current_authenticated_entry_v1(lane_id="LANE_3", proof=proof)
        booking = host.owner.read_authenticated_net_reversal_v1(rid)
        if self._event_clock and booking is not None:
            from src.ops.slot3_demo_observation_v1 import record_reversal_booking_v1

            record_reversal_booking_v1(self, booking)
        if booking is None:
            if self._event_clock:
                from src.ops.slot3_demo_observation_v1 import record_entry_booking_v1

                record_entry_booking_v1(self, proof, rid)
                if (
                    self.registration.single_signal_probe
                    and self.registration.first_booking_utc is None
                ):
                    from src.ops.slot3_entry_probe_v1 import bind_first_booking

                    bind_first_booking(self, proof, rid)
            from src.ops.btc_demo_entry_c1_source_v1 import read_original_entry_g17_for_c1_v1

            episode = recovery.bind_current_authenticated_entry_episode_v1(
                lane_id="LANE_3",
                proof_root=self.proof_root,
                proof=proof,
                config_digest=self.exit_config,
            )
            recovery.publish_authenticated_testnet_entry_c1_v1(
                lane_id="LANE_3",
                proof=proof,
                episode=episode,
                cursor_root=self.cursor,
                g17_producer=read_original_entry_g17_for_c1_v1(self, rid),
            )
        return recovery, request

    @after_step_v1
    def step_v1(self):
        self.owner.require_bounded_demo_risk_window_v1()
        links = self.owner.execution_links_v1(active_only=True)
        if any(link["phase"] == "SUBMIT_MAY_HAVE_OCCURRED" for link in links.values()):
            return self._occupied_v1()
        if links:
            from src.ops.btc_demo_unsent_entry_recovery_v1 import cancel_unsent_entry_v1

            return cancel_unsent_entry_v1(self, links)
        if self.owner.has_entry_history_requiring_custody_v1():
            raise ValueError("BTC_DEMO_UNSENT_HOLD_REQUIRES_ORIGINAL_RECOVERY")
        from src.ops.btc_demo_prior_session_v1 import prior_session_entry_guard_v1

        with prior_session_entry_guard_v1(self.root, self.config["account_identity"]):
            return self._flat_entry_v1()

    def _require_flat_inventory_v1(self):
        from src.ops.okx_eea_private_account_state_runtime_v1.rest_baseline_v1 import (
            parallel_account_recovery_gets_v1,
        )

        with closing(self._inventory_source_v1(parallel_pending_reads=True)) as source:
            with parallel_account_recovery_gets_v1():
                inventory = collect_host_account_observation_v1(
                    private_rest_fetch=source,
                    instrument_ids_by_native_id={
                        self.bound.venue_native_id: self.bound.instrument_id
                    },
                    session_id=self.config["session_id"],
                    clock=self.clock,
                    expected_account=self.config["account_identity"],
                )
        if inventory.observed.positions or inventory.pending_orders:
            raise ValueError("BTC_DEMO_FRESH_FIRST_ENTRY_REQUIRES_FLAT_ACCOUNT")

    def _flat_entry_v1(self):
        from src.ops.btc_demo_entry_card_v1 import BtcEntryCardReviewV1
        from src.ops.first_entry_mark_clock_v2 import FirstEntryBudgetBindingV2

        previous_market = self._previous_entry_market
        self._previous_entry_market = None
        self._require_flat_inventory_v1()

        admission = (
            build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
                bound_instrument_id=self.bound.instrument_id,
                session_id=self.config["session_id"],
                repository_sha=self.config["repository_sha"],
            )
        )
        from src.ops.slot3_demo_card_market_v1 import card_book_query_v1

        book_path, book_query = card_book_query_v1(self.bound.venue_native_id)
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="btc-demo-entry-book") as worker:
            book = worker.submit(self.reads.read_original_v1, book_path, **book_query)
            observation, sources = self._market_v1(retain_card_sources=True)
        card = BtcEntryCardReviewV1(self, observation, sources, previous_market=previous_market)
        card.collect_v1(book)
        if self._event_clock:
            from src.ops.slot3_demo_observation_v1 import record_stage_v1

            record_stage_v1(
                self,
                "card_collected",
                cycle=observation.cycle_id,
                mark_sha256=card.snapshot["sources"]["mark"]["sha256"],
            )
        with card.observe_core_v1():
            entry = self.first.prepare_entry_v1(
                observation=replace(card.observation, observed_unix=card.observed_unix),
                reconciliation=admission,
                review_testnet_card=card,
                budget_binding=FirstEntryBudgetBindingV2(
                    str(self.owner._store.root),
                    self.config["account_identity"],
                    self.config["session_id"],
                    False,
                ),
            )
        card.record_deferral_v1(entry.status)
        from src.ops.slot3_demo_observation_v1 import publish_mark_v1

        if self._event_clock:
            publish_mark_v1(
                self,
                observation,
                source_hash=card.snapshot["sources"]["mark"]["sha256"],
                status=entry.status,
                card_version=getattr(card, "version", None),
                reasons=getattr(card, "review_reasons", ())
                or (() if entry.cycle is None else entry.cycle.fail_reasons),
                accepted=entry.status in {"EVALUATED", "ENTRY_DECIDED"},
                book_hash=card.snapshot["sources"].get("book", {}).get("sha256"),
            )
        if entry.status != "ENTRY_DECIDED":
            return dict(
                status="WAITING_FOR_VALID_ENTRY",
                core_status=entry.status,
                core_blocker=None if entry.cycle is None else entry.cycle.input_blocker,
                core_fail_reasons=[] if entry.cycle is None else list(entry.cycle.fail_reasons),
            )
        # A decision is not reusable across a PT1M rollover. Reserve only if
        # the full public Mark lifetime fits into its own finalized minute.
        from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1

        if isinstance(self.bound, RankedDemoBoundV1):
            if self.registration.single_signal_probe:
                side = {"enter_long": "BUY", "enter_short": "SELL"}[entry.cycle.decision_outcome]
                if card.current["entry_review"]["sides"][side]["eligible"] is not True:
                    return dict(
                        status="WAITING_FOR_VALID_ENTRY",
                        core_status="DEFERRED",
                        core_blocker="SLOT3_ENTRY_LIQUIDITY",
                        core_fail_reasons=["SLOT3_ENTRY_LIQUIDITY"],
                    )
            reason = _entry_clock_blocker(card.current["mark_event_unix"], self.clock())
            if reason:
                return dict(
                    status="WAITING_FOR_VALID_ENTRY",
                    core_status="DEFERRED",
                    core_blocker=reason,
                    core_fail_reasons=[reason],
                )
        result, _ = self.first.reserve_testnet_entry_v1(
            entry=entry,
            reads=self.reads,
            movement_input=self.movement,
            clock=self.clock,
            reviewed_card=card,
        )
        rid = result.reservation.reservation_id
        envelope, plan = self.first.plan_testnet_entry_v1(
            entry=entry,
            reservation_id=rid,
            expected_revision=self.first.budget.budget_revision_ref_v1(),
            clock=self.clock,
        )
        from src.ops.btc_demo_entry_c1_source_v1 import retain_original_entry_g17_for_c1_v1

        if self._event_clock:
            note_plan_v1(
                self,
                "entry_plan_bound",
                cycle=observation.cycle_id,
                reservation=rid,
                envelope=envelope.envelope_digest,
            )
        retain_original_entry_g17_for_c1_v1(self, rid)
        with closing(self._inventory_source_v1(parallel_pending_reads=True)) as inventory:
            from src.ops.okx_eea_private_account_state_runtime_v1.rest_baseline_v1 import (
                parallel_account_recovery_gets_v1,
            )

            with parallel_account_recovery_gets_v1():
                collect_host_account_observation_v1(
                    private_rest_fetch=inventory,
                    instrument_ids_by_native_id={
                        self.bound.venue_native_id: self.bound.instrument_id
                    },
                    session_id=self.config["session_id"],
                    clock=self.clock,
                    expected_account=self.config["account_identity"],
                )
            pending = capture_current_post_pending_v1(
                envelope=envelope, source=inventory, execution_environment="TESTNET"
            )
            context = BtcDemoEntryPostContextV1(self.first, entry, rid, envelope, plan, pending)
            quantity = capture_btc_demo_entry_quantity_v1(context=context, reads=self.reads)
            auth = self.post_owner.authorization_v1(envelope, action="ENTER", owner=self.owner)
            from src.ops.slot3_demo_observation_v1 import observe_post_v1

            with observe_post_v1(self, context) as opener:
                execute_btc_demo_entry_post_v1(
                    context=context,
                    authorization=auth,
                    signing_handle=self.handle,
                    quantity_context=quantity,
                    baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
                    perform_real_venue_post=True,
                    execution_integrity_backend=self.integrity,
                    opener_factory=opener,
                )
        return dict(
            status="AWAITING_CONFIRMED_ENTRY",
            reservation_id=rid,
            envelope_digest=envelope.envelope_digest,
        )

    def occupied_stream_ready_v1(self):
        return self._stream is not None

    def _reject_stream_mark_v1(self, source, error):
        from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
            PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
            PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
        )
        from src.ops.slot3_demo_observation_v1 import record_stage_v1

        reason = str(error)
        record_stage_v1(self, "rejected_mark", reason=reason, source=source)
        ready = self._stream.complete_v1("REJECTED:" + reason)
        # Never infer progress from the error string alone. Only an aged
        # public quote/context can yield to the next full risk/recovery cycle.
        if (
            ready
            and type(error) is ValueError
            and reason
            in {
                "ACQUISITION_STALE",
                f"SLOT3_PUSH_STALE_OVER_MAX_AGE_SECONDS:{float(PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS)}",
                f"SLOT3_PUSH_STALE_OVER_MAX_AGE_SECONDS:{float(PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS)}",
            }
        ):
            raise Slot3StaleMarkWithBacklogV1(reason) from error

    def _stream_observation_v1(self):
        from src.ops.slot3_demo_mark_stream_v1 import Slot3DemoMarkStreamV1, bind_quote_v1
        from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
            classify_live_mark_price_freshness_v1,
        )

        first_read = self._stream is None
        if first_read:
            factory = self._stream_factory or Slot3DemoMarkStreamV1
            self._stream = factory(
                root=self.root, bound=self.bound, registration=self.registration, clock=self.clock
            )
            self._stream.process_clock = self._observation_clock_id
        now = self.clock()
        try:
            if not (first_read and self._stream.pending) and (
                not self._market_contexts
                or not classify_live_mark_price_freshness_v1(
                    age_seconds=now - self._market_contexts[-1][0].observed_unix
                ).publishable
                or int(now // 60) != int(self._market_contexts[-1][0].observed_unix // 60)
            ):
                observation, (rows, originals) = self._market_v1(retain_occupied_sources=True)
                self._stream.save_context_v1(observation, rows, originals, self.first.g17)
                self._market_contexts.append((observation, rows, self.first.g17))
                self._market_contexts = self._market_contexts[-2:]
            if first_read:
                self._stream.start_v1()
        except Exception:
            if first_read:
                self._stream.close()
                self._stream = None
            raise
        remaining = (
            datetime.fromisoformat(self.registration.deadline_utc).timestamp() - self.clock()
        )
        quote = self._stream.next_v1(max(0, min(self.config["processing_poll_seconds"], remaining)))
        if quote is None:
            return None
        receipt = self._stream.retain_v1(quote)
        try:
            context = next(
                (
                    c
                    for c in reversed(self._market_contexts)
                    if c[0].observed_unix <= quote.mark.received
                ),
                None,
            )
            if context is None:
                context = self._stream.restore_context_v1(quote.mark.received)
            observation, producer = bind_quote_v1(quote, context, now=self.clock())
            receipt["context_cycle"] = context[0].cycle_id
            receipt["g17_sha256"] = context[1]["g17"].body_sha256
            receipt["index_sha256"] = context[1]["index"].body_sha256
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            self._reject_stream_mark_v1(receipt, exc)
            raise
        return observation, producer, receipt, quote, context

    def _sealed_scope_v1(self, cycle, pretrade_started, started_ns):
        from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
            read_occupied_scope_mark_snapshot_v1,
        )
        from src.ops.slot3_demo_observation_v1 import record_stage_v1

        sealed = read_occupied_scope_mark_snapshot_v1(self.cursor)["mark"]
        record_stage_v1(
            self,
            "l10_seal_read",
            cycle=cycle,
            scope_cycle=sealed["cycle_id"],
            normalized_sha256=sealed["mark_payload_sha256"],
            mark_event_unix=sealed["event_unix"],
            pretrade_started_unix=datetime.fromisoformat(pretrade_started).timestamp(),
            pretrade_started_monotonic_ns=started_ns,
            seal=sealed["seal_id"],
        )

    def _occupied_capture_scope_v1(self):
        from contextlib import nullcontext

        if not self._event_clock:
            return nullcontext()
        from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
        from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
            session_ddo_writer_scope_v1,
        )

        # Only the registered Demo cursor may reuse its validated append index.
        # The capture join clears cycle observations and the ledger checks file
        # identity/version on every append. No session state crosses runtimes.
        path = self.root / "testnet-state/LANE_3/cursor/LANE_3/ddo_learning_capture_v1.jsonl"
        if self.cursor != path.parent:
            raise ValueError("SLOT3_TESTNET_CAPTURE_CURSOR_MISMATCH")
        if self._occupied_ddo_writer is None:
            self._occupied_ddo_writer = DdoCaptureBindingV0(
                ledger_path=path, reuse_validated_append_index=True
            )
        return session_ddo_writer_scope_v1(self._occupied_ddo_writer)

    def _exclude_early_mark_v1(self, quote, episode, proof):
        """Classify only after original recovery. Ingress time cannot order exchange events."""
        identity = episode.identity
        stamp = episode.binding.entry_event_time
        if (
            identity.lane_id != "LANE_3"
            or identity.account_scope.execution_environment != "TESTNET"
            or identity.account_scope.account_identity != self.config["account_identity"]
            or identity.instrument_id != self.bound.instrument_id
            or identity.venue_native_id != self.bound.venue_native_id
            or identity.episode_id != proof.identity_digest
            or type(stamp) not in (int, float)
        ):
            raise ValueError("SLOT3_OPENING_ANCHOR_UNPROVEN")
        # Both entry owners publish fillTime / 1000. Require exact millisecond provenance.
        ms = Decimal(str(stamp)) * 1000
        if not ms.is_finite() or ms <= 0 or ms != ms.to_integral_value():
            raise ValueError("SLOT3_OPENING_TIME_UNPROVEN")
        opening = int(ms)
        event = int(quote.mark.row["ts"])
        if event > opening:
            return None
        reason = "BEFORE" if event < opening else "TIED"
        # One durable update on the original inbox row is both disposition and receipt.
        # An interruption before commit leaves that same row pending for recovery.
        self._stream.complete_v1(f"OPENING_EXCLUDED:{reason}:{identity.episode_id}:{opening}")
        return dict(
            status="WAITING_FOR_DEMO_MARK",
            exclusion=reason,
            episode=identity.episode_id,
            opening_ms=opening,
            event_ms=event,
            mark_sha256=quote.mark.digest,
        )

    def _occupied_v1(self):
        from src.ops.btc_demo_net_reversal_pretrade_v1 import BtcDemoNetReversalPretradeV1
        from src.ops.current_mf_n5_full_autonomy_occupied_lane_governed_cycle_n1_consumer_join_v1.invoke_join_v1 import (
            invoke_occupied_lane_governed_cycle_n1_consumer_v1,
        )
        from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
            CurrentProductiveEnterLive29PInjectedGetV1,
        )
        from trading.master_v2.double_play_entry_exit_policy_v0 import ExistingPositionSide

        stream_mode = self._event_clock
        recovery, request = self._recovery_v1(advance=stream_mode)
        if stream_mode:
            sample = self._stream_observation_v1()
            if sample is None:
                return dict(status="WAITING_FOR_DEMO_MARK")
            observation, producer, source, quote, market_context = sample
        else:
            observation, _ = self._market_v1()
            producer = self.first.g17
        if stream_mode:
            from src.ops.btc_demo_net_reversal_financials_v1 import original_reversal_sources_v1

            if self._advance_reads.pretrade is None:
                raise ValueError("TESTNET_REVERSAL_PREPARED_SOURCES_REQUIRED")
            injected, started_ns = self._advance_reads.pretrade
            acquisition = json.loads(injected.acquisition_decision_id)
            _, _, capital = original_reversal_sources_v1(
                injected,
                account=self.config["account_identity"],
                epoch=acquisition["decision_epoch"],
                now=datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(),
            )
            recovery.recover_v1(self.owner, capital)
        else:
            self._admit_occupied_budget_v1(recovery)
        episode = recovery.bind_current_authenticated_entry_episode_v1(
            lane_id="LANE_3",
            proof_root=self.proof_root,
            proof=request.proof,
            config_digest=self.exit_config,
        )
        closes, c1 = extract_finalized_candle_closes_v1(observation.candles_payload)
        from src.ops.slot3_demo_dated_future_v1 import ranked_delivery_v1

        price = build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
            mark_price_payload=observation.mark_price_payload,
            venue_native_id=self.bound.venue_native_id,
            index_from_index_tickers=observation.index_tickers_payload,
            mark_acquired_at_utc=observation.mark_acquired_at_utc,
            index_acquired_at_utc=observation.index_acquired_at_utc,
            slot3_demo_bound=self.bound if ranked_delivery_v1(self.bound) else None,
        )
        if not stream_mode:
            instruments, _ = self.reads.read(
                "/api/v5/account/instruments", instType="FUTURES", instId=self.bound.venue_native_id
            )
            injected = CurrentProductiveEnterLive29PInjectedGetV1(
                instruments_payload=instruments,
                observed_at=datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(),
                testnet_reversal_pretrade_provider=BtcDemoNetReversalPretradeV1(
                    self.reads,
                    self.bound,
                    self.config["account_identity"],
                    self.clock,
                    self.movement,
                ),
            )
        pair = self._pair_v1()
        if stream_mode:
            from src.ops.slot3_demo_mark_stream_v1 import bind_quote_v1
            from src.ops.slot3_demo_observation_v1 import record_stage_v1

            self.owner.require_bounded_demo_risk_window_v1()
            try:
                bind_quote_v1(quote, market_context, now=self.clock())
            except ValueError as exc:
                self._reject_stream_mark_v1(source, exc)
                raise
            from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
                read_occupied_scope_mark_snapshot_v1,
            )
            from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

            previous = read_occupied_scope_mark_snapshot_v1(self.cursor)
            if previous is not None:
                mark = previous["mark"]
                if (mark["event_unix"], mark["mark_payload_sha256"]) == (
                    quote.mark.event,
                    canonical_digest_v1(observation.mark_price_payload),
                ):
                    if mark.get("pending_reversal_episode_id") == request.proof.identity_digest:
                        return self._post_reversal_v1(
                            pair, recovery, request, observation, source, recover_unsent=True
                        )
                    self._stream.complete_v1("ORIGINAL_SCOPE_ALREADY_EVALUATED")
                    record_stage_v1(
                        self,
                        "recovered_scope",
                        cycle=observation.cycle_id,
                        source=source,
                        seal=mark["seal_id"],
                    )
                    return dict(status="OCCUPIED", blocker="")
            excluded = self._exclude_early_mark_v1(quote, episode, request.proof)
            if excluded is not None:
                return excluded
            from src.ops.slot3_demo_observation_v1 import measure_occupied_v1

            record_stage_v1(
                self, "core_input", cycle=observation.cycle_id, source=source, timing_version=1
            )
        with (
            self._occupied_capture_scope_v1(),
            measure_occupied_v1(self) if stream_mode else nullcontext() as timing,
        ):
            result = invoke_occupied_lane_governed_cycle_n1_consumer_v1(
                {"LANE_3": pair},
                origin_main_sha=self.config["repository_sha"],
                cycle_id_prefix=observation.cycle_id,
                observed_unix=self.clock(),
                mark_px=price.mark_px,
                index_px=price.index_px,
                bid_px=observation.bid_px,
                ask_px=observation.ask_px,
                volume=observation.volume,
                open_interest=observation.open_interest,
                funding_rate=observation.funding_rate,
                finalized_closes=closes,
                last_finalized_event_ts_unix=c1,
                venue_flat=False,
                existing_position_side=ExistingPositionSide(episode.identity.position_side),
                candles_payload=observation.candles_payload,
                g17_typed_vol_producers={"LANE_3": producer},
                canonical_price_provenance=price,
                portfolio_budget_owner=self.owner,
                host_budget_recovery=recovery,
                authenticated_entry=request,
                occupied_scope_mark_lane_id="LANE_3",
                occupied_mark_advance_reads=stream_mode,
                live_29p_injected_by_lane={"LANE_3": injected},
            )["LANE_3"].governed_cycle_result
        if stream_mode and result.position_management_reversal is not None:
            self._sealed_scope_v1(observation.cycle_id, acquisition["decision_epoch"], started_ns)
        if stream_mode:
            from src.ops.slot3_demo_observation_v1 import publish_mark_v1, record_stage_v1

            publish_mark_v1(
                self,
                observation,
                source_hash=source["mark_sha256"],
                book_hash=source["book_sha256"],
                source_family="demo_ws_mark",
                status=result.first_genuine_blocker or "OCCUPIED",
                source_ref=source,
                occupied=True,
                timing=timing,
                reasons=[result.first_genuine_blocker] if result.first_genuine_blocker else [],
            )
        if result.position_management_reversal is None:
            if stream_mode:
                self._stream.complete_v1(result.first_genuine_blocker or "EVALUATED")
            return dict(status="OCCUPIED", blocker=result.first_genuine_blocker)
        return self._post_reversal_v1(
            pair, recovery, request, observation, source if stream_mode else None
        )

    def _post_reversal_v1(
        self, pair, recovery, request, observation, source, *, recover_unsent=False
    ):
        from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
            read_retained_net_reversal_post_context_v1,
        )
        from src.ops.full_core_live_path_composition_root_v1.current_productive_one_shot_fresh_envelope_permit_mint_durable_consume_and_post_join_v1 import (
            execute_authenticated_net_reversal_post_v1,
        )
        from src.ops.slot3_demo_observation_v1 import observe_post_v1

        context = read_retained_net_reversal_post_context_v1(
            lane_pair=pair, recovery=recovery, authenticated_entry=request
        )
        if recover_unsent:
            from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
                load_external_effect_durable_consume_v1,
            )
            from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_owner_go_durable_consume_v1 import (
                load_durable_post_owner_go_consume_v1,
            )

            path = context.store_root_v1()
            if (
                load_external_effect_durable_consume_v1(store_root=path)["present"]
                or load_durable_post_owner_go_consume_v1(store_root=path)["present"]
            ):
                raise ValueError("SLOT3_REVERSAL_PREVIOUS_ATTEMPT_REQUIRES_ORIGINAL_RECOVERY")
            context.inspect_position_v1()
        if self._event_clock:
            note_plan_v1(
                self,
                "reversal_plan_bound",
                cycle=observation.cycle_id,
                envelope=context.envelope.envelope_digest,
                signal=source,
            )
        auth = self.post_owner.authorization_v1(
            context.envelope, action="DIRECT_DOUBLE_PLAY_REVERSAL", owner=self.owner
        )
        if self._advance_reads is not None:
            self._advance_reads.stopped.set()
        try:
            with observe_post_v1(self, context) as opener:
                execute_authenticated_net_reversal_post_v1(
                    lane_pair=pair,
                    recovery=recovery,
                    authenticated_entry=request,
                    authorization=auth,
                    baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
                    perform_real_venue_post=True,
                    testnet_signing_handle=self.handle,
                    execution_integrity_backend=self.integrity,
                    opener_factory=opener,
                )
        finally:
            # Even an unknown POST outcome must enter original reconciliation
            # without a synchronous join of the previous background reads.
            if self._advance_reads is not None:
                self._retired_reads = self._advance_reads
                self._advance_reads = None
                self._retired_reads.retire_v1()
        if self._event_clock:
            self._stream.complete_v1("REVERSAL_SUBMIT_READBACK")
        return dict(
            status="AWAITING_CONFIRMED_NET_REVERSAL",
            envelope_digest=context.envelope.envelope_digest,
        )

    def _admit_occupied_budget_v1(self, recovery):
        from dataclasses import asdict
        from src.ops.btc_demo_entry_financial_inputs_v1 import build_btc_demo_capital_inputs_v1
        from src.ops.portfolio_capital_reservation_budget_v1.entry_execution_cost_v1 import (
            FreshPretradeGetTransportResultV1,
        )

        epoch = datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()
        acquisition = digest(
            dict(session=self.config["session_id"], purpose="OCCUPIED_BUDGET_RECOVERY", epoch=epoch)
        )
        sources = {}
        for name, path in (
            ("account", "/api/v5/account/config"),
            ("balance", "/api/v5/account/balance"),
        ):
            payload, acquired, body = self.reads.read_original_v1(path)
            sources[name] = FreshPretradeGetTransportResultV1(
                get_performed=True,
                method="GET",
                endpoint=path,
                http_status=200,
                payload=payload,
                auth_header_sent=True,
                transport_class="OKX_EEA_DEMO_READ_ONLY_GET",
                venue_live_contact=True,
                historical_reuse=False,
                error_class="",
                body_sha256=sha256(body).hexdigest(),
                pretrade_decision_id=acquisition,
                acquired_at_utc=acquired.isoformat(),
            )
        _, capital, _, _ = build_btc_demo_capital_inputs_v1(
            sources,
            account=self.config["account_identity"],
            epoch=epoch,
            now=datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(),
            config=demo._only(sources["account"].payload),
            minimum_available=Decimal(0),
        )
        immutable_json_v1(
            self.root / "occupied-capital" / (acquisition + ".json"),
            dict(
                sources={k: asdict(v) for k, v in sources.items()},
                capital_recovery_only=True,
                no_additional_slot_funding=True,
            ),
        )
        recovery.recover_v1(self.owner, capital)

    def _stop_advance_reads_v1(self):
        if self._advance_reads is not None:
            self._advance_reads.close()
            self._advance_reads = None
        if self._retired_reads is not None:
            self._retired_reads.close()
            self._retired_reads = None

    @after_step_v1
    def finish_v1(self):
        from src.ops.btc_demo_session_pending_v1 import ENDED_PENDING, pending_session_result_v1

        if (self.owner._bounded_demo_session_control or {}).get("phase") == ENDED_PENDING:
            return pending_session_result_v1(self.owner)
        self._stop_advance_reads_v1()
        from src.ops.btc_demo_session_close_v1 import prepare_btc_demo_session_close_v1
        from src.ops.btc_demo_session_close_submit_v1 import execute_btc_demo_session_close_v1
        from src.ops.btc_demo_session_close_reconciliation_v1 import (
            reconcile_btc_demo_session_close_v1,
        )

        if not self.owner.has_entry_history_requiring_custody_v1():
            from src.ops.btc_demo_runtime_no_entry_v1 import confirm_no_entry_v1

            return confirm_no_entry_v1(runtime=self)
        control = self.owner._bounded_demo_session_control
        if control["phase"] in {"CLOSED", "MANUALLY_CLOSED"}:
            if self._event_clock and control["phase"] == "CLOSED":
                from src.ops.slot3_demo_observation_v1 import record_close_booking_v1

                record_close_booking_v1(self, control["close_receipt"])
            return dict(
                status="CONFIRMED_CLOSED",
                session_result=self.owner.bounded_demo_session_result_v1(),
            )
        if control["phase"] != "CLOSING":
            recovery, request = self._recovery_v1()
            context = prepare_btc_demo_session_close_v1(
                recovery=recovery, entry_request=request, reads=self.reads
            )
            auth = self.post_owner.authorization_v1(
                context.envelope, action="BOUNDED_SESSION_CLOSE", owner=self.owner
            )
            from src.ops.slot3_demo_observation_v1 import observe_post_v1

            with observe_post_v1(self, context) as opener:
                execute_btc_demo_session_close_v1(
                    context=context,
                    authorization=auth,
                    signing_handle=self.handle,
                    baseline_origin_main_sha=EXPECTED_BASELINE_ORIGIN_MAIN_SHA,
                    perform_real_venue_post=True,
                    execution_integrity_backend=self.integrity,
                    opener_factory=opener,
                )
        self._ensure_portfolio_v1()
        receipt = reconcile_btc_demo_session_close_v1(host=self.portfolio)
        if self._event_clock:
            from src.ops.slot3_demo_observation_v1 import record_close_booking_v1

            record_close_booking_v1(self, receipt)
        return dict(
            status="CONFIRMED_CLOSED", session_result=self.owner.bounded_demo_session_result_v1()
        )

    def close(self):
        if getattr(self, "_funding_feed", None) is not None:
            self._funding_feed.close()
        self._opening_g17_replay = None
        self._occupied_ddo_writer = None
        self._stop_advance_reads_v1()
        if self._stream is not None:
            self._stream.close()
        if self.portfolio is not None:
            self.portfolio.close()
        elif self.first is not None:
            self.first.budget.owner.close()
        if self.inventory is not None:
            self.inventory.close()


def _entry_clock_blocker(event, now):
    from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
        PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
    )

    if not 0 <= now - event < PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS:
        return "SLOT3_ENTRY_MARK_CLOCK"
    if event // 60 != (event + PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS) // 60:
        return "SLOT3_ENTRY_MINUTE_ROLLOVER"
    return None
