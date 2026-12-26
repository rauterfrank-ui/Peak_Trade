"""Read-only BTC Demo card at the flat entry cursor. Execution uses its own reads."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
from urllib.parse import urlencode

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.slot3_demo_card_market_v1 import (
    SOURCE_ALIASES,
    funding_history_query_v1,
    adv_query_v1,
    tier_query_v1,
    card_book_query_v1,
    card_policy_v1,
    card_measurements_v1,
    original_v1,
)
from src.ops.instrument_card_stream_v1 import SCHEMA, _card_assignment, plain
from src.ops.instrument_card_input_observation_v1 import (
    observe_instrument_card_input_v1,
    record_instrument_card_input_v1,
)
from src.ops.master_v2_double_play_instrument_cards_v1 import MASTER_V2_DOUBLE_PLAY_UNIVERSE
from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _fresh,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.entry_execution_cost_v1 import (
    _funding_event_clock_v2,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
    acquisition_age_seconds_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
    immutable_json_v1,
)


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _positive(row, key):
    value = demo._money(row[key])
    _require(value > 0, "BTC_CARD_NONPOSITIVE_" + key)
    return value


@dataclass(frozen=True)
class Slot3InitialMarkHistoryV1:
    venue: str
    instrument_id: str
    venue_native_id: str
    session_id: str
    source_sha256: str
    received: str
    closes: tuple[float, ...]
    last_open_unix: int


def _finalized_pair_open(card, previous):
    """Check both original histories against the mark clock and the prior reviewed market."""
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        _finalized_rows,
    )

    minute = int(card["mark_event_unix"] // 60) * 60000
    histories = {}
    last = None
    for label, count in (("candles", 100), ("g17", 61)):
        source = card["sources"][label]
        rows = _finalized_rows(original_v1(source))
        times = sorted(int(row[0]) for row in rows)
        _require(len(times) >= count, "BTC_CARD_FINAL_WINDOW_MISMATCH")
        end = times[-1]
        _require(
            end % 60000 == 0
            and times[-count:] == list(range(end - (count - 1) * 60000, end + 1, 60000))
            and (last is None or end == last)
            and end + 60000 <= datetime.fromisoformat(source["received"]).timestamp() * 1000,
            "BTC_CARD_FINAL_WINDOW_MISMATCH",
        )
        histories[label] = rows
        last = end
    if last != minute - 60000:
        _require(
            last == minute - 120000
            and previous is not None
            and all(
                previous[k] == card[k]
                for k in (
                    "lane_id",
                    "instrument_id",
                    "venue_native_id",
                    "session_id",
                    "registration_digest",
                )
            )
            and previous["cycle_id"] != card["cycle_id"]
            and previous["observed_unix"] <= card["observed_unix"]
            and previous["mark_event_unix"] <= card["mark_event_unix"]
            and all(
                rows == _finalized_rows(original_v1(previous["sources"][label]))
                for label, rows in histories.items()
            ),
            "BTC_CARD_FINAL_WINDOW_MISMATCH",
        )
    return last // 1000


@dataclass(frozen=True)
class BtcEntryCardV1:
    bound: object
    body: dict
    previous_market: dict | None = None

    def review_v1(self, lane, now):
        from src.ops.slot3_demo_dated_future_v1 import delivery_expiry_v1, ranked_delivery_v1
        from src.ops.slot3_demo_ranked_binding_v1 import validate_ranked_budget_binding_v1

        card = self.body
        native = self.bound.venue_native_id
        base = native.split("-")[0]
        delivery = ranked_delivery_v1(self.bound)
        _require(
            lane == card["lane_id"] == demo._LANE
            and card["source_mode"] == "TESTNET"
            and (native == demo._NATIVE or validate_ranked_budget_binding_v1(self.bound))
            and self.bound.venue_native_id == card["venue_native_id"]
            and self.bound.instrument_id == card["instrument_id"]
            and card["version"] == canonical_digest_v1(dict(card, version=None)),
            "BTC_CARD_IDENTITY_MISMATCH",
        )
        for source in card["sources"].values():
            acquisition_age_seconds_v1(
                acquired_at_utc=source["received"], now_utc=_utc(card["observed_unix"])
            )
            acquisition_age_seconds_v1(acquired_at_utc=source["received"], now_utc=_utc(now))
        sources = card["sources"]

        def row(label):
            raw = bytes.fromhex(sources[label]["original_hex"])
            _require(sha256(raw).hexdigest() == sources[label]["sha256"], "BTC_CARD_HASH_MISMATCH")
            return demo._only(json.loads(raw))

        mark = row("mark")
        _require(
            mark["instId"] == native
            and int(mark["ts"]) / 1000 == card["mark_event_unix"]
            and float(mark["markPx"]) == card["market"]["mark_price"],
            "BTC_CARD_MARK_MISMATCH",
        )
        for label in ("ticker", "interest", "delivery_contract" if delivery else "funding"):
            _require(row(label)["instId"] == native, "BTC_CARD_FOREIGN_MARKET_SOURCE")
        now_utc = _utc(now)
        for label in ("mark", "index", "book", "fx", "ticker", "interest"):
            received = datetime.fromisoformat(sources[label]["received"]).timestamp()
            classify = (
                classify_live_best_bid_ask_freshness_v1
                if label == "book"
                else classify_live_mark_price_freshness_v1
            )
            _fresh(row(label), received, now, classify)
        if delivery:
            private = row("delivery_contract")
            self.bound.check_private_row(private)
            delivery_expiry_v1(private, native, now_utc)
        else:
            if "demo_ws" in sources["funding"]:
                from src.ops.slot3_demo_card_market_v1 import checked_funding_frame

                checked_funding_frame(card, now)
            _funding_event_clock_v2(row("funding")["ts"], sources["funding"]["received"], now_utc)
        _require(row("book").get("instId", native) == native, "BTC_CARD_FOREIGN_BOOK")
        _require(
            row("fx")["instId"] == "USDC-USD" and row("index")["instId"] == base + "-USD",
            "BTC_CARD_INDEX_MISMATCH",
        )
        final_open = _finalized_pair_open(card, self.previous_market)

        contract = row("contract")
        if isinstance(self.bound, RankedDemoBoundV1):
            self.bound.check_private_row(contract)
        if delivery:
            _require(
                contract == row("delivery_contract"), "SLOT3_DEMO_DELIVERY_CARD_CONTRACT_CHANGED"
            )
        _require(
            (
                contract["instId"],
                contract["instType"],
                contract["ctType"],
                contract["ctValCcy"],
                contract["uly"],
                contract["state"],
            )
            == (native, "FUTURES", "linear", base, base + "-USD", "live"),
            "BTC_CARD_CONTRACT_MISMATCH",
        )
        budget = card["budget"]
        from src.ops.master_v2_card_precheck_v1 import _measure_sides

        _require("adv" in sources, "SLOT3_CARD_ADV_REQUIRED")
        market, projection = card_measurements_v1(card, self.bound)
        _require(
            card.get("schema") == SCHEMA
            and card.get("binding") == self.bound.to_dict()
            and all(card.get(k) == v for k, v in projection.items()),
            "SLOT3_CARD_MEASUREMENT_BINDING_MISMATCH",
        )
        _require(
            card["observed_unix"] <= now < projection["valid_until_unix"],
            "SLOT3_CARD_OUTSIDE_REVIEW_WINDOW",
        )
        capital = budget["original_snapshot"]
        _require(
            budget["status"] == "BOUND"
            and budget["lane_id"] == lane
            and budget["currency"] == "USDC"
            and budget["instrument_id"] == self.bound.instrument_id
            and budget["source_digest"] == canonical_digest_v1(capital)
            and capital["revision"] == budget["revision"]
            and capital["account"] == budget["account"]
            and capital["balance_sha256"] == sources["balance"]["sha256"]
            and budget["available_for_new_entry"] == budget["available_usdc"]
            and Decimal(budget["available_usdc"])
            == min(
                demo._money(capital[k])
                for k in ("available_equity_usdc", "slot_allocation_usdc", "entry_limit_usdc")
            ),
            "SLOT3_CARD_BUDGET_BINDING_MISMATCH",
        )
        sides = _measure_sides(market, Decimal(budget["available_usdc"]))
        return dict(
            binding=self.bound.to_dict(),
            lane_id=lane,
            instrument_id=self.bound.instrument_id,
            venue_native_id=native,
            sides=sides,
            reasons=[],
            card_version=card["version"],
            mark_digest=sources["mark"]["sha256"],
            book_digest=sources["book"]["sha256"],
            budget_digest=budget.get("source_digest") or canonical_digest_v1(budget),
            available_usdc=budget["available_usdc"],
            observed_unix=now,
            **(
                {"rollover_previous_version": self.previous_market["version"]}
                if final_open < int(card["mark_event_unix"] // 60) * 60 - 60
                else {}
            ),
            authority="ANALYTICAL_CARD_REVIEW_ONLY",
        )


class BtcEntryCardReviewV1:
    def __init__(self, runtime, observation, sources, *, previous_market=None):
        self.runtime, self.observation = runtime, observation
        self.rows, self.originals = sources
        self.master_input = None
        self.previous_market = previous_market

    @property
    def root(self):
        return self.runtime.root / "instrument-cards" / demo._LANE

    def initial_mark_history_v1(
        self, *, bound, lane, session_id, cycle_id, event, price, version, history
    ) -> Slot3InitialMarkHistoryV1:
        """Resolve the whole cold-start window from the reviewed Demo GET."""
        from src.ops.economic_md_input_producer_v1.public_md_source_v1 import (
            parse_okx_mark_candles_v1,
        )
        from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
            ENDPOINT_HISTORY_MARK_PRICE_CANDLES,
            mark_history_get_query_v1,
        )
        from src.ops.stateful_confirmation_and_c1_productive_binding_v1.constants_v1 import (
            DEFAULT_VENUE,
        )
        from trading.master_v2.canonical_volatility_runtime_mark_history_v1 import (
            REQUIRED_PRICE_OBSERVATIONS,
        )

        card = self.snapshot
        native = bound.venue_native_id
        _require(
            lane == card["lane_id"] == demo._LANE
            and card["source_mode"] == "TESTNET"
            and session_id == card["session_id"] == self.runtime.registration.session_id
            and card["registration_digest"] == self.runtime.registration.digest_v1()
            and cycle_id == card["cycle_id"]
            and bound == self.runtime.bound
            and bound.instrument_id == card["instrument_id"] == history.canonical_instrument_id
            and native == card["venue_native_id"] == history.venue_instrument_id
            and history.venue == DEFAULT_VENUE
            and version
            == canonical_digest_v1(
                dict(
                    card,
                    version=None,
                    mark_event_unix=event,
                    market=dict(card.get("market") or {}, mark_price=price),
                )
            ),
            "SLOT3_INITIAL_MARK_BINDING_MISMATCH",
        )
        source = card["sources"]["g17"]
        query = urlencode(mark_history_get_query_v1(venue_native_id=native))
        _require(
            source["endpoint"] == ENDPOINT_HISTORY_MARK_PRICE_CANDLES + "?" + query,
            "SLOT3_INITIAL_MARK_ENDPOINT_MISMATCH",
        )
        raw = bytes.fromhex(source["original_hex"])
        _require(sha256(raw).hexdigest() == source["sha256"], "SLOT3_INITIAL_MARK_HASH_MISMATCH")
        payload = json.loads(raw)
        _require(
            payload.get("code") == "0"
            and isinstance(payload.get("data"), list)
            and all(
                isinstance(row, list) and len(row) == 6 and row[5] in ("0", "1")
                for row in payload["data"]
            ),
            "SLOT3_INITIAL_MARK_ROW_INVALID",
        )
        received = source["received"]
        acquisition_age_seconds_v1(acquired_at_utc=received, now_utc=_utc(card["observed_unix"]))
        capture = datetime.fromisoformat(received.replace("Z", "+00:00")).timestamp()
        rows = parse_okx_mark_candles_v1(
            payload, venue_native_id=native, receive_or_capture_timestamp=received
        )
        expected_open = int(event // 60) * 60 - 60
        review = getattr(self, "current", {}).get("entry_review", {})
        rollover = review.get("rollover_previous_version") is not None
        if rollover:
            _require(
                review["card_version"] == version
                and self.previous_market is not None
                and review["rollover_previous_version"] == self.previous_market["version"],
                "SLOT3_INITIAL_MARK_BINDING_MISMATCH",
            )
            expected_open = _finalized_pair_open(
                dict(card, mark_event_unix=event), self.previous_market
            )
        points = []
        seen = set()
        for row in rows:
            ms = int(row.ts_ms)
            _require(
                ms > 0 and ms % 60000 == 0 and ms not in seen, "SLOT3_INITIAL_MARK_GRID_INVALID"
            )
            seen.add(ms)
            if row.confirm == "0":
                _require(
                    ms <= capture * 1000 < ms + 60000
                    or (rollover and ms == (expected_open + 60) * 1000 and ms <= capture * 1000),
                    "SLOT3_INITIAL_MARK_OPEN_MINUTE_INVALID",
                )
                continue
            close = float(row.mark_px)
            _require(isfinite(close) and close > 0, "SLOT3_INITIAL_MARK_PRICE_INVALID")
            points.append((ms // 1000, close))
        points.sort()
        _require(
            len(points) >= REQUIRED_PRICE_OBSERVATIONS
            and points[-1][0] == expected_open
            and points[-1][0] + 60 <= capture
            and all(b[0] - a[0] == 60 for a, b in zip(points, points[1:])),
            "SLOT3_INITIAL_MARK_FINAL_WINDOW_INVALID",
        )
        records = history.trailing_window_records_v1()
        _require(
            points[-REQUIRED_PRICE_OBSERVATIONS:]
            == [(record.event_time.unix_seconds, record.mark_price) for record in records],
            "SLOT3_INITIAL_MARK_G17_WINDOW_MISMATCH",
        )
        return Slot3InitialMarkHistoryV1(
            DEFAULT_VENUE,
            bound.instrument_id,
            native,
            session_id,
            source["sha256"],
            received,
            tuple(close for _, close in points),
            points[-1][0],
        )

    def observe_core_v1(self):
        # Preserve any enclosing offline evidence observer when projecting this session.
        parent = copy_context()

        def capture(inp):
            parent.run(record_instrument_card_input_v1, inp)
            values = self.current["market"]
            ctx = inp.canonical_market_context
            from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
                extract_finalized_candle_closes_v1,
            )

            closes, _ = extract_finalized_candle_closes_v1(values["finalized_c1"])
            if (
                inp.instrument_id != self.runtime.bound.instrument_id
                or ctx.instrument_id != inp.instrument_id
                or tuple(inp.price_path) != tuple(closes)
                or (
                    ctx.mark_price,
                    ctx.index_price,
                    ctx.best_bid,
                    ctx.best_ask,
                    ctx.volume,
                    ctx.open_interest,
                    ctx.funding_rate,
                )
                != tuple(
                    values[k]
                    for k in (
                        "mark_price",
                        "index_price",
                        "best_bid",
                        "best_ask",
                        "volume_contracts_24h",
                        "open_interest_contracts",
                        "funding_rate",
                    )
                )
            ):
                raise ValueError("SLOT3_CARD_MASTER_V2_INPUT_MISMATCH")
            self.master_input = dict(
                input_digest=inp.input_digest,
                market_context_digest=ctx.input_digest,
                trading_epoch=inp.trading_epoch,
                prepared_input=plain(inp),
            )

        return observe_instrument_card_input_v1(capture)

    def bind_cursor_v1(self, cursor, review, outcome):
        cursor_digest = canonical_digest_v1(cursor)
        immutable_json_v1(
            self.root / "decisions" / (cursor_digest + ".json"),
            dict(
                cursor_digest=cursor_digest,
                card_version=review["card_version"],
                review_digest=canonical_digest_v1(review),
                decision_outcome=outcome,
            ),
        )

        if self.master_input is not None:
            decision = dict(
                outcome=outcome,
                cursor_digest=cursor_digest,
                entry_assessment_frame=cursor["entry_assessment_frame"],
            )
            self.current.update(
                status="EVALUATED", master_v2=dict(self.master_input, decision=decision)
            )
            record = dict(body=self.current, sha256=canonical_digest_v1(self.current))
            immutable_json_v1(
                self.root / "versions" / review["card_version"] / "decision.json", record
            )
            self.publish_latest_v1()

    def verify_cursor_v1(self, cursor):
        cursor_digest = canonical_digest_v1(cursor)
        receipt_path = self.root / "decisions" / (cursor_digest + ".json")
        _require(receipt_path.is_file(), "BTC_CARD_PRIOR_CURSOR_RELEASE_MISSING")
        receipt = json.loads(receipt_path.read_bytes())
        version = receipt["card_version"]
        _require(
            type(version) is str
            and len(version) == 64
            and all(ch in "0123456789abcdef" for ch in version),
            "BTC_CARD_PRIOR_VERSION_INVALID",
        )
        folder = self.root / "versions" / version
        record = json.loads((folder / "market.json").read_bytes())
        body = record["body"]
        review = json.loads((folder / "review.json").read_bytes())
        carrier = cursor["cap61_confirmation_state"]["confirmation_side_carrier"]
        if any(
            carrier[key]["distinct_confirmation_observation_count"]
            for key in ("bull_confirmation_state", "bear_confirmation_state")
        ):
            _require(
                body.get("schema") == SCHEMA and "adv" in body["sources"] and body.get("liquidity"),
                "SLOT3_CARD_PRIOR_LIQUIDITY_REVIEW_REQUIRED",
            )
        last = cursor["cap61_confirmation_state"]["observation_acceptance_state"][
            "last_accepted_observation_identity"
        ]
        _require(
            receipt["cursor_digest"] == cursor_digest
            and receipt["review_digest"] == canonical_digest_v1(review)
            and record["sha256"] == canonical_digest_v1(body)
            and version
            == review["card_version"]
            == body["version"]
            == canonical_digest_v1(dict(body, version=None))
            and body["source_mode"] == "TESTNET"
            and body["lane_id"] == demo._LANE
            and body["instrument_id"] == self.runtime.bound.instrument_id
            and body["venue_native_id"] == self.runtime.bound.venue_native_id
            and body["registration_digest"] == self.runtime.registration.digest_v1()
            and body["fixed_pin_digest"]
            == self.runtime.config["fixed_pin"].get(
                "instrument_source_sha256", self.runtime.bound.selection_integrity_digest
            )
            and body["mark_event_unix"] == last["venue_event_time"]
            and body["market"]["mark_price"] == last["mark_price"],
            "BTC_CARD_PRIOR_CURSOR_RELEASE_MISMATCH",
        )

        return body, review

    def opening_liquidity_v1(self, host, cycle, book_source, now):
        """Carry the reviewed side's limit forward and reprice it on the entry book."""
        body, review = self.verify_cursor_v1(cycle.outgoing_cursor.to_dict())
        side = {"enter_long": "BUY", "enter_short": "SELL"}[cycle.decision_outcome]
        _require(
            self.runtime.first is host
            and body["version"] == self.version
            and cycle.cycle_id == f"{body['cycle_id']}:{demo._LANE}"
            and tuple(body["budget"]["revision"]) == tuple(host.budget.budget_revision_ref_v1())
            and review["sides"][side]["eligible"] is True,
            "SLOT3_ENTRY_CARD_LIQUIDITY_BINDING_MISMATCH",
        )
        market, projection = card_measurements_v1(body, host.budget.bound)
        original = projection["liquidity"][side]
        _require(original == body["liquidity"][side], "SLOT3_ENTRY_CARD_LIQUIDITY_CHANGED")
        (row,) = book_source.payload["data"]
        _fresh(
            row,
            datetime.fromisoformat(book_source.acquired_at_utc).timestamp(),
            now,
            classify_live_best_bid_ask_freshness_v1,
        )
        fresh = replace(
            market,
            book=PaperBookV1.from_okx_v1(row, tick=market.tick_size, lot=market.lot_size),
            book_event_unix=int(row["ts"]) / 1000,
            source_hashes={**market.source_hashes, "book": book_source.body_sha256},
        ).assess_opening_liquidity_v1(side=side)
        for check in (original, fresh):
            _require(check["risk_admitted"], ",".join(check["reason_codes"]))
        return dict(
            card_version=body["version"],
            side=side,
            card_quantity_cap=original["quantity_cap_contracts"],
            entry_book_quantity_cap=fresh["quantity_cap_contracts"],
            entry_book_sha256=book_source.body_sha256,
        )

    def collect_v1(self, book_result):
        """Capture the card inputs before the decision clock is sampled."""

        rt = self.runtime
        _require(
            rt.transport.execution_environment == "TESTNET", "BTC_CARD_DEMO_TRANSPORT_REQUIRED"
        )
        sources = {}
        for label, receipt in self.rows.items():
            raw = self.originals[label]
            _require(
                receipt.body_sha256 == sha256(raw).hexdigest()
                and json.loads(raw) == receipt.payload
                and receipt.pretrade_decision_id == self.observation.cycle_id
                and not receipt.historical_reuse,
                "BTC_CARD_MARKET_SOURCE_MISMATCH",
            )
            sources[label] = dict(
                endpoint=receipt.endpoint,
                sha256=receipt.body_sha256,
                received=receipt.acquired_at_utc,
                original_hex=raw.hex(),
            )

            if label == "funding":
                from src.ops.independent_funding_ws_v1 import DemoPush

                if isinstance(receipt, DemoPush):
                    sources[label]["demo_ws"] = receipt.metadata()
        revision = rt.first.budget.budget_revision_ref_v1()
        _, assignment = _card_assignment(
            demo._LANE, rt.bound if isinstance(rt.bound, RankedDemoBoundV1) else None, None
        )
        body = dict(
            schema=SCHEMA,
            owner_universe=MASTER_V2_DOUBLE_PLAY_UNIVERSE,
            binding=rt.bound.to_dict(),
            status="OBSERVING",
            reason=None,
            valid_until_unix=None,
            liquidity=None,
            master_v2=None,
            budget=None,
            budget_assessment=None,
            runtime_authorization_effect="NONE",
            productive_entry_admitted=False,
            **assignment,
            version=None,
            lane_id=demo._LANE,
            source_mode="TESTNET",
            session_id=rt.registration.session_id,
            registration_digest=rt.registration.digest_v1(),
            fixed_pin_digest=rt.config["fixed_pin"].get(
                "instrument_source_sha256", rt.bound.selection_integrity_digest
            ),
            instrument_id=rt.bound.instrument_id,
            venue_native_id=rt.bound.venue_native_id,
            cycle_id=self.observation.cycle_id,
            sources=sources,
            source_capture_ids={k: v.pretrade_decision_id for k, v in self.rows.items()},
        )
        try:
            queries = dict(
                tiers=tier_query_v1(rt.bound.venue_native_id),
                adv=adv_query_v1(rt.bound.venue_native_id, card_policy_v1()),
                account=(demo._CONFIG, {}),
                balance=(demo._BALANCE, {"ccy": "USD,USDC"}),
                contract=(
                    "/api/v5/account/instruments"
                    if isinstance(rt.bound, RankedDemoBoundV1)
                    else "/api/v5/public/instruments",
                    dict(instType="FUTURES", instId=rt.bound.venue_native_id),
                ),
                book=card_book_query_v1(rt.bound.venue_native_id),
                fx=(demo._FX, dict(instId="USDC-USD")),
            )
            payloads = {}
            if "funding" in self.rows:
                queries["funding-history"] = funding_history_query_v1(rt.bound.venue_native_id)
            if "delivery_contract" in self.rows:
                # The private contract GET from this acquisition already proves the same terms.
                del queries["contract"]
                payloads["contract"] = demo._only(self.rows["delivery_contract"].payload)
                sources["contract"] = sources["delivery_contract"]
                body["source_capture_ids"]["contract"] = self.observation.cycle_id
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="slot3-card") as pool:
                reads = {
                    name: book_result
                    if name == "book"
                    else pool.submit(rt.reads.read_original_v1, path, **query)
                    for name, (path, query) in queries.items()
                }
                for name, (path, query) in queries.items():
                    payload, received, raw = reads[name].result()
                    _require(json.loads(raw) == payload, "BTC_CARD_DEMO_SOURCE_MISMATCH")
                    sources[name] = dict(
                        endpoint=path + ("?" + urlencode(query) if query else ""),
                        sha256=sha256(raw).hexdigest(),
                        received=received.isoformat(),
                        original_hex=raw.hex(),
                    )
                    body["source_capture_ids"][name] = self.observation.cycle_id
                    if name not in ("adv", "tiers", "funding-history"):
                        payloads[name] = demo._only(payload)
            _require(
                payloads["account"]["uid"] == rt.registration.account_identity
                and payloads["account"]["posMode"] == "net_mode",
                "BTC_CARD_ACCOUNT_MISMATCH",
            )
            _require(
                payloads["book"].get("instId", rt.bound.venue_native_id)
                == rt.bound.venue_native_id,
                "BTC_CARD_FOREIGN_BOOK",
            )
            book = PaperBookV1.from_okx_v1(
                payloads["book"],
                tick=_positive(payloads["contract"], "tickSz"),
                lot=_positive(payloads["contract"], "lotSz"),
            )
            self.observation = replace(
                self.observation, bid_px=float(book.bids[0][0]), ask_px=float(book.asks[0][0])
            )
            (balance,) = [row for row in payloads["balance"]["details"] if row["ccy"] == "USDC"]
            allocation = rt.owner.risk_snapshot_v1()["state"]["slot_capital_allocation"]
            declared = Decimal(allocation["declaration"]["initial_usdc_by_slot"][demo._LANE])
            available = min(
                demo._money(balance["availEq"]), declared, rt.policy.per_entry_notional_limit
            )
            reserved = rt.owner.active_sum_v1()
            _require(available >= 0 and reserved == 0, "BTC_CARD_BUDGET_UNAVAILABLE")
            capital = dict(
                account=rt.registration.account_identity,
                revision=list(revision),
                balance_sha256=sources["balance"]["sha256"],
                available_equity_usdc=balance["availEq"],
                slot_allocation_usdc=str(declared),
                entry_limit_usdc=str(rt.policy.per_entry_notional_limit),
            )
            body["budget"] = dict(
                status="BOUND",
                owner="slot3_testnet_budget_owner",
                lane_id=demo._LANE,
                instrument_id=rt.bound.instrument_id,
                currency="USDC",
                reserved_amount=str(reserved),
                reservation_scope="SLOT3_TESTNET_BUDGET_OWNER",
                available_amount=balance["availEq"],
                available_for_new_entry=str(available),
                original_snapshot=capital,
                source_digest=canonical_digest_v1(capital),
                available_usdc=str(available),
                revision=list(revision),
                account=rt.registration.account_identity,
            )
        except (ValueError, KeyError, IndexError, TypeError, OSError, ArithmeticError) as exc:
            body["source_error"] = str(exc)
        self.observed_unix = rt.clock()
        body["observed_unix"] = self.observed_unix
        if body.get("budget"):
            body["budget"]["observed_unix"] = self.observed_unix
        for source in sources.values():
            source.update(body_sha256=source["sha256"], acquired_at_utc=source["received"])
        for label, original in SOURCE_ALIASES.items():
            if original in sources:
                sources[label] = {k: v for k, v in sources[original].items() if k != "original_hex"}
                body["source_capture_ids"][label] = body["source_capture_ids"][original]
        if not body.get("source_error"):
            try:
                _, projection = card_measurements_v1(body, rt.bound)
                body.update(projection)
            except (ValueError, KeyError, IndexError, TypeError, ArithmeticError) as exc:
                body["source_error"] = str(exc)
        self.snapshot, self.revision = body, revision

    def __call__(self, event, price):
        from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

        rt = self.runtime
        body = dict(
            self.snapshot,
            mark_event_unix=event,
            market=dict(self.snapshot.get("market") or {}, mark_price=price),
        )
        body["version"] = canonical_digest_v1(body)
        self.version = body["version"]
        folder = self.root / "versions" / body["version"]
        for source in body["sources"].values():
            if "original_hex" in source:
                raw = bytes.fromhex(source["original_hex"])
                path = self.root / "sources" / source["sha256"]
                _require(sha256(raw).hexdigest() == source["sha256"], "BTC_CARD_HASH_MISMATCH")
                if path.exists():
                    _require(path.read_bytes() == raw, "CARD_DURABLE_ORIGINAL_BYTES_CONFLICT")
                else:
                    durable_bytes_v1(path, raw)
        immutable_json_v1(folder / "market.json", dict(body=body, sha256=canonical_digest_v1(body)))
        stored = json.loads((folder / "market.json").read_bytes())
        _require(
            stored["sha256"] == canonical_digest_v1(body) and stored["body"] == body,
            "BTC_CARD_PUBLISHED_VERSION_MISMATCH",
        )
        review = review_entry_cards_v1(
            {demo._LANE: BtcEntryCardV1(rt.bound, stored["body"], self.previous_market)},
            now=rt.clock(),
        )[demo._LANE]
        if (
            body.get("source_error")
            or review.get("card_version") != body["version"]
            or (body.get("valid_until_unix") is not None and rt.clock() >= body["valid_until_unix"])
            or rt.first.budget.budget_revision_ref_v1() != self.revision
        ):
            review = dict(
                card_version=body["version"],
                sides={},
                reasons=review.get("reasons")
                or [body.get("source_error") or "BTC_CARD_REVIEW_BINDING_MISMATCH"],
            )
        released = any(s["eligible"] for s in review["sides"].values())
        self.review_reasons = review.get("reasons") or ()
        if not released and not self.review_reasons:
            self.review_reasons = sorted(
                {reason for side in review["sides"].values() for reason in side["reasons"]}
            )
        immutable_json_v1(folder / "review.json", review)
        self.current = dict(body, entry_review=review)
        if not released:
            self.current.update(status="BLOCKED", reason=",".join(self.review_reasons))
        self.publish_latest_v1()
        if review["sides"]:
            # Both sides may fail the spread while the observed market pair is valid.
            rt._previous_entry_market = stored["body"]
        return review

    def record_deferral_v1(self, status):
        """Report the actual side tested by the Mark clock, even if its opposite was eligible."""
        if status not in {"WAITING_FOR_LIQUID_MARKET", "CARD_MARKET_SIDE_NOT_RELEASED"}:
            return
        review = self.current["entry_review"]
        if not review["sides"]:
            return
        side = None
        if status == "CARD_MARKET_SIDE_NOT_RELEASED":
            from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
                load_current_productive_sidestate_confirmation_cursor_v1,
            )

            cursor = load_current_productive_sidestate_confirmation_cursor_v1(self.runtime.cursor)
            frame = cursor["entry_assessment_frame"]
            _require(frame["card_version"] == self.version, "SLOT3_CARD_DEFERRAL_VERSION_MISMATCH")
            side = frame["side"]
        if side:
            self.review_reasons = review["sides"][side]["reasons"]
        self.current.update(
            status="WAITING_ENTRY_CONDITIONS",
            reason=",".join(self.review_reasons),
            entry_review=dict(review, clock_status=status, observed_side=side),
        )
        record = dict(body=self.current, sha256=canonical_digest_v1(self.current))
        immutable_json_v1(self.root / "versions" / self.version / "entry-review.json", record)
        self.publish_latest_v1()

    def publish_latest_v1(self):
        record = dict(body=self.current, sha256=canonical_digest_v1(self.current))
        durable_bytes_v1(
            self.root / "latest.json",
            (json.dumps(record, sort_keys=True, allow_nan=False) + "\n").encode(),
        )
