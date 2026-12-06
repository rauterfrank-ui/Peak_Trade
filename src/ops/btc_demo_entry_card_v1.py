"""Read-only BTC Demo card at the flat entry cursor. Execution uses its own reads."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
from urllib.parse import urlencode

from src.ops import btc_demo_lane3_v2 as demo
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


@dataclass(frozen=True)
class BtcEntryCardV1:
    bound: object
    body: dict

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
            _funding_event_clock_v2(row("funding")["ts"], sources["funding"]["received"], now_utc)
        _require(row("book").get("instId", native) == native, "BTC_CARD_FOREIGN_BOOK")
        _require(
            row("fx")["instId"] == "USDC-USD" and row("index")["instId"] == base + "-USD",
            "BTC_CARD_INDEX_MISMATCH",
        )
        minute = int(card["mark_event_unix"] // 60) * 60000
        for label, count in (("candles", 100), ("g17", 61)):
            data = json.loads(bytes.fromhex(sources[label]["original_hex"]))["data"]
            times = sorted(int(r[0]) for r in data if r[-1] == "1")
            _require(
                times[-count:] == list(range(minute - count * 60000, minute, 60000)),
                "BTC_CARD_FINAL_WINDOW_MISMATCH",
            )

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
        tick, lot, minimum = (_positive(contract, key) for key in ("tickSz", "lotSz", "minSz"))
        _require(
            minimum % lot == 0 and minimum <= _positive(contract, "maxMktSz"),
            "BTC_CARD_MINIMUM_INVALID",
        )
        book = PaperBookV1.from_okx_v1(row("book"), tick=tick, lot=lot)
        units = minimum * _positive(contract, "ctMult") * _positive(contract, "ctVal")
        budget = card["budget"]
        available_usd = Decimal(budget["available_usdc"]) * _positive(row("fx"), "idxPx")
        sides = {}
        for side in ("BUY", "SELL"):
            price = book.executable_price_v1(side, minimum, tick)
            fits = (
                price is not None and units * max(price, _positive(mark, "markPx")) <= available_usd
            )
            sides[side] = dict(
                eligible=fits,
                minimum_contracts=str(minimum),
                reasons=[] if fits else ["BTC_CARD_MINIMUM_DEPTH_OR_BUDGET"],
            )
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
            budget_digest=canonical_digest_v1(budget),
            authority="ANALYTICAL_CARD_REVIEW_ONLY",
        )


class BtcEntryCardReviewV1:
    def __init__(self, runtime, observation, sources):
        self.runtime, self.observation = runtime, observation
        self.rows, self.originals = sources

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
                dict(card, version=None, mark_event_unix=event, market=dict(mark_price=price))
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
                    ms <= capture * 1000 < ms + 60000, "SLOT3_INITIAL_MARK_OPEN_MINUTE_INVALID"
                )
                continue
            close = float(row.mark_px)
            _require(isfinite(close) and close > 0, "SLOT3_INITIAL_MARK_PRICE_INVALID")
            points.append((ms // 1000, close))
        points.sort()
        _require(
            len(points) >= REQUIRED_PRICE_OBSERVATIONS
            and points[-1][0] == int(event // 60) * 60 - 60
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

        revision = rt.first.budget.budget_revision_ref_v1()
        body = dict(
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
        )
        try:
            queries = dict(
                account=(demo._CONFIG, {}),
                balance=(demo._BALANCE, {"ccy": "USD,USDC"}),
                contract=(
                    "/api/v5/account/instruments"
                    if isinstance(rt.bound, RankedDemoBoundV1)
                    else "/api/v5/public/instruments",
                    dict(instType="FUTURES", instId=rt.bound.venue_native_id),
                ),
                book=demo.demo_pretrade_queries_v1(rt.bound)["book"],
                fx=(demo._FX, dict(instId="USDC-USD")),
            )
            payloads = {}
            if "delivery_contract" in self.rows:
                # The private contract GET from this acquisition already proves the same terms.
                del queries["contract"]
                payloads["contract"] = demo._only(self.rows["delivery_contract"].payload)
                sources["contract"] = sources["delivery_contract"]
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
            _require(
                available >= 0 and rt.owner.active_sum_v1() == 0, "BTC_CARD_BUDGET_UNAVAILABLE"
            )
            body["budget"] = dict(
                available_usdc=str(available),
                revision=list(revision),
                account=rt.registration.account_identity,
            )
        except (ValueError, KeyError, IndexError, TypeError, OSError, ArithmeticError) as exc:
            body["source_error"] = str(exc)
        self.observed_unix = rt.clock()
        body["observed_unix"] = self.observed_unix
        self.snapshot, self.revision = body, revision

    def __call__(self, event, price):
        from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

        rt = self.runtime
        body = dict(self.snapshot, mark_event_unix=event, market=dict(mark_price=price))
        body["version"] = canonical_digest_v1(body)
        self.version = body["version"]
        folder = self.root / "versions" / body["version"]
        immutable_json_v1(folder / "market.json", dict(body=body, sha256=canonical_digest_v1(body)))
        stored = json.loads((folder / "market.json").read_bytes())
        _require(
            stored["sha256"] == canonical_digest_v1(body) and stored["body"] == body,
            "BTC_CARD_PUBLISHED_VERSION_MISMATCH",
        )
        review = review_entry_cards_v1(
            {demo._LANE: BtcEntryCardV1(rt.bound, stored["body"])}, now=rt.clock()
        )[demo._LANE]
        if (
            body.get("source_error")
            or review.get("card_version") != body["version"]
            or rt.first.budget.budget_revision_ref_v1() != self.revision
        ):
            review = dict(
                card_version=body["version"],
                sides={},
                reasons=review.get("reasons")
                or [body.get("source_error") or "BTC_CARD_REVIEW_BINDING_MISMATCH"],
            )
        self.review_reasons = review.get("reasons", ())
        immutable_json_v1(folder / "review.json", review)
        return review
