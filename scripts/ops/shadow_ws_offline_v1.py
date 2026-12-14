"""Offline-only Shadow snapshot comparison. No sockets, trading types or writers."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json

from src.ops.ranked_slot_run_source_v1 import RankedRunSlotV1
from src.ops.ranked_swap_shadow_observation_v1 import (
    PaperBookV1,
    _decimal,
    _timestamp,
    _fresh,
    swap_queries_v1,
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    EEA_PUBLIC_WS_BASE,
    EEA_REST_HOST,
)
from src.ops.peak_trade_public_market_data_runtime_v1.ws_channel_normalizers_v1 import (
    normalize_ticker_row_to_mark_price_fact_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    DEFAULT_MAX_GAP_SECONDS,
    DEFAULT_MAX_RECONNECT_WINDOW_SECONDS,
)


@dataclass(frozen=True)
class Scope:
    lane: str
    session: str
    connection: str
    assignment_sha256: str


@dataclass(frozen=True)
class Receipt:
    scope: Scope
    endpoint: str
    received_us: int
    body: bytes
    digest: str


@dataclass(frozen=True)
class Comparison:
    scope: Scope
    available_us: int
    mark: Decimal
    book: PaperBookV1
    index: Decimal
    volume_contracts: Decimal
    oi_contracts: Decimal
    funding_rate: Decimal | None
    # name, venue milliseconds, original receipt microseconds, original byte hash
    sources: tuple[tuple[str, int, int, str], ...]
    status: str


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "DUPLICATE_FIELD")
        result[key] = value
    return result


class _Replay:
    """One local segment. Input owner is the validated ranked profile reader."""

    def __init__(self, ranked: RankedRunSlotV1, session: str, connection: str):
        i = ranked.instrument
        _require(
            isinstance(ranked, RankedRunSlotV1)
            and ranked.global_assignment
            and ranked.lane_id == self.lane
            and isinstance(session, str)
            and session
            and isinstance(connection, str)
            and connection
            and (ranked.independent_shadow_session, ranked.prepared_slot4_session)
            == self.sessions(session)
            and ranked.selection.instrument_id == i.canonical_instrument_id
            and ranked.selection.venue_native_id == i.venue_native_inst_id
            and i.instrument_type in ("SWAP", "FUTURES")
            and i.settlement_currency,
            "SHADOW_BINDING",
        )
        digest = sha256(json.dumps(ranked.reference(), sort_keys=True).encode()).hexdigest()
        self.scope = Scope(self.lane, session, connection, digest)
        self.instrument = i
        self.queries = swap_queries_v1(
            i.venue_native_inst_id,
            f"{i.base_currency}-{i.quote_currency}",
            instrument_type=i.instrument_type,
        )
        self.previous = None
        self.stopped = False

        self._acks = {}

    def _decode(self, receipt):
        _require(receipt.scope is self.scope, "FOREIGN_SOURCE")
        _require(
            type(receipt.body) is bytes and sha256(receipt.body).hexdigest() == receipt.digest,
            "DIGEST",
        )
        data = json.loads(receipt.body, object_pairs_hook=_unique)
        _require(isinstance(data, dict), "FRAME")
        return data

    def acknowledge(self, receipt: Receipt):
        data = self._decode(receipt)
        arg = data.get("arg")
        _require(
            not self.stopped
            and receipt.endpoint == EEA_PUBLIC_WS_BASE
            and type(receipt.received_us) is int
            and receipt.received_us > 0
            and data.get("event") == "subscribe"
            and data.get("code", "0") == "0"
            and "data" not in data
            and isinstance(arg, dict)
            and arg.get("instId") == self.instrument.venue_native_inst_id
            and arg.get("channel") in ("books5", "mark-price")
            and arg["channel"] not in self._acks,
            "SUBSCRIPTION",
        )
        self._acks[arg["channel"]] = receipt.received_us

    def _row(self, name, receipt, now):
        data = self._decode(receipt)
        path, query = self.queries[name]
        native = query["instId"]
        channel = {"book": "books5", "mark": "mark-price"}.get(name)
        if channel:
            _require(
                channel in self._acks and self._acks[channel] <= receipt.received_us,
                "UNACKNOWLEDGED",
            )
            _require(
                receipt.endpoint == EEA_PUBLIC_WS_BASE
                and data.get("arg") == {"channel": channel, "instId": native}
                and "event" not in data
                and data.get("action", "snapshot") == "snapshot",
                "PUBLIC_SNAPSHOT",
            )
        else:
            _require(
                receipt.endpoint == f"https://{EEA_REST_HOST}{path}" and data.get("code") == "0",
                "REST_CONTEXT",
            )
        _require(
            isinstance(data.get("data"), list)
            and len(data["data"]) == 1
            and isinstance(data["data"][0], dict),
            "SINGLE_ROW",
        )
        (row,) = data["data"]
        _require(row.get("instId", native if name == "book" else None) == native, "INSTRUMENT")
        if name != "index":
            _require(
                row.get("instType", self.instrument.instrument_type if name == "book" else None)
                == self.instrument.instrument_type,
                "TYPE",
            )
        event = _timestamp(row)
        _require(
            type(receipt.received_us) is int and event * 1000 <= receipt.received_us <= now, "CLOCK"
        )
        if name == "funding":
            _require(
                now - event * 1000 <= 180_000_000 and now < _timestamp(row, "fundingTime") * 1000,
                "FUNDING_PERIOD",
            )
        else:
            _fresh(
                row,
                receipt.received_us / 1e6,
                now / 1e6,
                classify_live_best_bid_ask_freshness_v1
                if name == "book"
                else classify_live_mark_price_freshness_v1,
            )
        return row

    def compare(self, receipts: dict[str, Receipt], *, available_us: int) -> Comparison:
        _require(not self.stopped, "SEGMENT_CLOSED")
        _require(type(available_us) is int and receipts.keys() == self.queries.keys(), "INPUT_SET")
        rows = {k: self._row(k, receipts[k], available_us) for k in self.queries}
        i = self.instrument
        mark = normalize_ticker_row_to_mark_price_fact_v1(
            rows["mark"],
            session_id=self.scope.session,
            captured_at=datetime.fromtimestamp(
                receipts["mark"].received_us / 1e6, timezone.utc
            ).isoformat(),
            instrument_ref=dict(
                canonical_instrument_id=i.canonical_instrument_id,
                venue_native_id=i.venue_native_inst_id,
                venue=i.venue,
                instrument_type=i.instrument_type,
                settlement_asset=i.settlement_currency,
                mapping_provenance_digest=self.scope.assignment_sha256,
            ),
        )
        _require(all(1 <= len(rows["book"][k]) <= 5 for k in ("bids", "asks")), "DEPTH")
        book = PaperBookV1.from_okx_v1(
            rows["book"],
            tick=_decimal(i.tick_size, positive=True),
            lot=_decimal(i.lot_size, positive=True),
        )
        funding = None
        if "funding" in rows:
            funding = _decimal(rows["funding"]["fundingRate"])
        else:
            _require(
                datetime.fromisoformat(i.expiry_time.replace("Z", "+00:00")).timestamp()
                > available_us / 1e6,
                "EXPIRED",
            )
        sources = tuple(
            (k, _timestamp(rows[k]), receipts[k].received_us, receipts[k].digest)
            for k in self.queries
        )
        status = "FIRST_MARK"
        if self.previous:
            old = {k: (ts, received, digest) for k, ts, received, digest in self.previous.sources}
            _require(available_us > self.previous.available_us, "TIME_REVERSAL")
            gap = _timestamp(rows["mark"]) - old["mark"][0]
            _require(gap > 0, "NON_ADVANCING_MARK")
            for k, ts, received, digest in sources:
                last, acquired, original = old[k]
                _require(
                    ts >= last and received >= acquired and (ts != last or digest == original),
                    "REGRESSION_OR_CORRECTION",
                )
            status = "CONTIGUOUS"
            if gap > DEFAULT_MAX_GAP_SECONDS * 1000:
                self.stopped = True
                raise ValueError(
                    "DATA_GAP"
                    if gap > DEFAULT_MAX_RECONNECT_WINDOW_SECONDS * 1000
                    else "RECOVERY_PROOF_REQUIRED"
                )
        result = Comparison(
            self.scope,
            available_us,
            Decimal(mark.mark_px),
            book,
            _decimal(rows["index"]["idxPx"], positive=True),
            _decimal(rows["ticker"]["vol24h"], positive=True),
            _decimal(rows["oi"]["oi"], positive=True),
            funding,
            sources,
            status,
        )
        self.previous = result
        return result


class Shadow1(_Replay):
    lane = "LANE_1"

    @staticmethod
    def sessions(session):
        return session, None


class Shadow4(_Replay):
    lane = "LANE_4"

    @staticmethod
    def sessions(session):
        return None, session
