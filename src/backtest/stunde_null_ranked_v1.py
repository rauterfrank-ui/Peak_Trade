"""Research only. Rebuild historical selection and settle one bounded offline lane."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, replace
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from src.backtest import stunde_null_cycle_v1 as cycle
from src.backtest import stunde_null_offline_v1 as entry
from src.ops.bounded_peaktrade_system_composition_v1 import paper_market_liquidity_v1 as liq
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as paper
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.economic_md_input_producer_v1.public_md_source_v1 import (
    InjectedEconomicMdPublicSourceV1 as Source,
    InstrumentPublicMdBundleV1 as Bundle,
    RawMarkCandleV1 as Mark,
    RawTickerQuoteV1 as Tick,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_entry_budget_policy_v1 import (
    load_entry_budget_policy_v1,
)
from src.ops.governed_futures_universe_producer_v1.producer_v1 import (
    produce_governed_futures_universe_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_cap21_to_cap23_productive_persistence_v1 import (
    build_cap22_feature_production_snapshot_for_cap21_universe_only_v1,
)
from src.ops.productive_futures_ranking_producer_v1.producer_v1 import (
    produce_productive_futures_ranking_v1,
)
from src.ops.single_selected_future_policy_v1.selection_v1 import produce_single_selected_future_v1

require = cycle._require
digest = cycle.digest_v1
FILES = (
    "market-capture.json",
    "universe-acquisition-2.json",
    "cap21-2/governed_futures_universe_snapshot_v1.json",
    "economic-md-bundles.json.gz",
    "features.json",
    "ranking/productive_futures_ranking_snapshot_v1.json",
)


def _offline():
    require(
        entry.current_capture_binding_v0() is None and entry.SLOT3_TESTNET_L10_V1.get() is None,
        "ambient capture or testnet binding",
    )
    entry._existing_configuration()
    budget = load_entry_budget_policy_v1()
    require(
        budget.currency == "USDC"
        and budget.per_entry_notional_limit
        == budget.aggregate_reserved_notional_limit
        == paper.PAPER_ALLOCATION_USDC
        == D(25)
        and budget.automatic_increase_allowed is False,
        "25 USDC policy",
    )
    return budget


def _read(root, name, pin):
    file = root / name
    require(not file.is_symlink() and file.resolve().is_relative_to(root.resolve()), "archive path")
    data = file.read_bytes()
    require(sha256(data).hexdigest() == pin, "archive hash " + name)
    return json.loads(gzip.decompress(data) if name.endswith(".gz") else data)


def _one(payload, native):
    rows = [r for r in payload["data"] if r["instId"] == native]
    require(len(rows) == 1, "missing or duplicate instrument")
    return rows[0]


def selection_v1(root: Path, pins: dict, *, at_ms: int):
    """Cold start from a pinned, point-in-time market capture, never a fixed symbol."""
    _offline()
    require(set(pins) == set(FILES), "selection pins")
    cap, a, old, bundles, ft, rank = (_read(root, n, pins[n]) for n in FILES)
    revision = cap["revision"]
    end = cap["final_observed_unix"]
    require(
        rank.get("snapshot_state") == "VALID" and rank.get("produced_at_wall_time"),
        "ranking mismatch",
    )
    observed = entry.stamp(rank["produced_at_wall_time"])
    require(
        observed <= end < observed + 1
        and end <= at_ms / 1000
        and cap["final_cap21_round"] == 2
        and not cap["orders_sent"]
        and not cap["private_gets"]
        and not cap["permits_created"],
        "capture provenance or future ranking",
    )
    result = produce_governed_futures_universe_v1(
        source_payload=a["instruments_payload"],
        mark_price_payload=a["mark_price_payload"],
        repository_sha=revision,
        producer_observed_at_unix=end,
        source_event_time=a["source_event_time"],
        source_kind=a["source_kind"],
    )
    require(
        result.snapshot
        and result.snapshot.to_dict() == old
        and set(bundles) == set(cap["final_cap21_native_ids"])
        and len(bundles) == old["eligible_instrument_count"],
        "universe mismatch",
    )
    source = Source(
        {
            n: Bundle(
                venue_native_id=n,
                marks=tuple(Mark(**m) for m in r["marks"]),
                ticker=Tick(**r["ticker"]),
                failure_codes=tuple(r["failure_codes"]),
            )
            for n, r in bundles.items()
        }
    )
    computed = build_cap22_feature_production_snapshot_for_cap21_universe_only_v1(
        universe_snapshot=old,
        public_md_source=source,
        collection_started_at_unix=entry.stamp(cap["started_at_utc"]),
        collection_completed_at_unix=end,
    ).to_dict()
    require(computed == ft, "feature mismatch")
    rebuilt = produce_productive_futures_ranking_v1(
        universe_snapshot=old,
        feature_production_snapshot=computed,
        repository_sha=revision,
        producer_observed_at_unix=end,
    )
    require(rebuilt.ok and rebuilt.snapshot.to_dict() == rank, "ranking mismatch")
    answer = produce_single_selected_future_v1(
        ranking_snapshot=rank, repository_sha=revision, producer_observed_at_unix=at_ms / 1000
    )
    sel = answer.selection
    require(
        answer.ok
        and sel
        and sel.state == "SELECTED_ACTIVE"
        and not sel.manual_override_used
        and not sel.allowlist_input_used
        and sel.selected_rank == 1
        and sel.selected_future_count == sel.max_positions_effective == 1
        and entry.stamp(sel.valid_from) <= at_ms / 1000 < entry.stamp(sel.valid_until),
        "selection unavailable",
    )
    native = sel.venue_native_id
    bound = entry.BoundInstrumentV1(
        instrument_id=sel.instrument_id,
        venue_native_id=native,
        ranking_snapshot_id=sel.ranking_snapshot_id,
        ranking_integrity_digest=sel.ranking_integrity_digest,
        universe_snapshot_id=old["snapshot_id"],
        selection_id=sel.selection_id,
        selection_integrity_digest=sel.integrity_digest,
        selection_state=sel.state,
        ranking_policy_id=sel.ranking_policy_id,
        ranking_policy_version=sel.ranking_policy_version,
        upstream_rank_order_witness=sel.upstream_rank_order_witness,
    )
    contract = _one(a["instruments_payload"], native)
    mark = _one(a["mark_price_payload"], native)
    require(int(mark["ts"]) <= at_ms, "future mark")
    return dict(
        bound=bound.to_dict(),
        contract=contract,
        mark=mark,
        eligible=len(bundles),
        rank=sel.selected_rank,
        revision=revision,
        at_ms=at_ms,
        until=sel.valid_until,
        inputs=digest(pins),
        runtime_authorization_effect="NONE",
    )


def _positive(value):
    number = D(str(value))
    require(number.is_finite() and number > 0, "invalid amount")
    return number


@dataclass(frozen=True)
class _Contract:
    instrument_id: str
    native: str
    quote: str
    contract_size: D
    tick_size: D
    lot: D
    minimum: D
    maximum: D
    metadata: str

    @classmethod
    def parse(cls, pick):
        raw = pick["contract"]
        b = pick["bound"]
        parts = b["instrument_id"].split(":")
        require(
            len(parts) == 6
            and parts[0] == "okx_eea"
            and raw["instId"] == b["venue_native_id"]
            and raw["instId"].lower() == parts[-1]
            and raw["state"] == "live"
            and raw["ctType"] == "linear"
            and raw["ctValCcy"] == parts[2]
            and raw["uly"] == "-".join(parts[2:4])
            and raw["settleCcy"] == parts[3] == parts[4]
            and parts[3] in ("USD", "USDT", "USDC")
            and (parts[1], raw["instType"])
            in {("linear_perpetual", "SWAP"), ("linear_dated_future", "FUTURES")},
            "contract identity",
        )
        lot, minimum, maximum, tick, val, mult = (
            _positive(raw[k]) for k in ("lotSz", "minSz", "maxMktSz", "tickSz", "ctVal", "ctMult")
        )
        require(minimum >= lot and minimum % lot == 0 and maximum >= minimum, "contract grid")
        return cls(
            b["instrument_id"],
            raw["instId"],
            parts[3],
            val * mult,
            tick,
            lot,
            minimum,
            maximum,
            digest(raw),
        )


def indicative_limit_v1(pick, *, pair, candles):
    """Only a mark-based ceiling. A finalized FX minute never qualifies as a fill quote."""
    c = _Contract.parse(pick)
    budget = _offline()
    t = pick["at_ms"] // 60000 * 60000 - 60000
    require(pair == "USDC-" + c.quote and candles["code"] == "0", "FX identity")
    rows = [r for r in candles["data"] if int(r[0]) == t]
    require(len(rows) == 1 and rows[0][-1] == "1", "last final FX minute")
    fx = _positive(rows[0][4])
    require(
        pick["mark"]["instId"] == c.native and int(pick["mark"]["ts"]) <= pick["at_ms"],
        "mark identity",
    )
    price = _positive(pick["mark"]["markPx"])
    cap = budget.per_entry_notional_limit * fx
    lots = min(c.maximum, cap / (price * c.contract_size)) // c.lot
    quantity = lots * c.lot if lots * c.lot >= c.minimum else D(0)
    require(quantity * price * c.contract_size <= cap, "nominal ceiling")
    return dict(
        native=c.native,
        pair=pair,
        fx=str(fx),
        minute=t,
        mark=str(price),
        multiplier=str(c.contract_size),
        lot=str(c.lot),
        ceiling=str(quantity),
        notional_usdc=str(quantity * price * c.contract_size / fx),
        executable=False,
    )


class _Lane:
    """One position. Size on decision, reject uncovered next-event fills, carry realized USDC."""

    def __init__(self, pick, adv):
        self.budget = _offline()
        self.cap = self.cash = self.budget.per_entry_notional_limit
        self.pick = pick
        self.c = _Contract.parse(pick)
        self.policy = liq.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
        self.adv = adv
        self.costs = dict(
            fee_bps=str(paper.PAPER_FEE_RATE * 10000),
            execution="DEPTH_VWAP",
            policy=self.budget.digest_v1(),
            liquidity=digest({k: str(v) for k, v in vars(self.policy).items()}),
        )
        self.config = digest([self.costs, self.c.metadata, pick["inputs"]])

    def market(self, e, opening):
        c = self.c
        now = e["observed_unix"]
        row = e["mark_price_payload"]["data"][0]
        require(
            row["instId"] == c.native
            and row["instType"] == self.pick["contract"]["instType"]
            and e["index_tickers_payload"]["data"][0]["instId"] == self.pick["contract"]["uly"],
            "selected market",
        )
        require(
            self.pick["at_ms"] <= int(row["ts"]) <= now * 1000
            and now < entry.stamp(self.pick["until"]),
            "selection expired or future",
        )
        exp = self.pick["contract"]["expTime"]
        require(not exp or int(exp) > now * 1000, "expired contract")
        depth = e["book"]
        require(depth["instId"] == c.native, "book identity")
        liq._fresh(depth, depth["received"], now, liq.classify_live_best_bid_ask_freshness_v1)
        book = PaperBookV1.from_okx_v1(depth, tick=c.tick_size, lot=c.lot)
        require(
            book.bids[0][0] == D(str(e["bid_px"])) and book.asks[0][0] == D(str(e["ask_px"])),
            "top of book mismatch",
        )
        if c.quote == "USDC":
            fx = D(1)
        else:
            index = e["fx"]
            require(index["instId"] == "USDC-" + c.quote, "FX identity")
            liq._fresh(index, index["received"], now, liq.classify_live_mark_price_freshness_v1)
            fx = _positive(index["idxPx"])
        tier = e["tier"]
        require(
            tier["instFamily"] == self.pick["contract"]["instFamily"]
            and tier["tier"] == "1"
            and self.pick["at_ms"] >= int(tier["as_of_ms"]),
            "tier identity or future",
        )
        floor = cap = D(0)
        if opening and (
            row["instType"] == "SWAP" or self.pick["contract"].get("ruleType") == "xperp"
        ):
            f = e["funding"]
            floor, cap = D(f["minFundingRate"]), D(f["maxFundingRate"])
            require(
                f["instId"] == c.native
                and floor <= min(D(0), D(f["fundingRate"])) <= max(D(0), D(f["fundingRate"])) <= cap
                and 0 <= now * 1000 - int(f["ts"]) <= 180000
                and now * 1000 < int(f["fundingTime"]),
                "funding bounds",
            )
        return SimpleNamespace(
            slot=c,
            native_contract=c,
            lot_size=c.lot,
            minimum_order_quantity=c.minimum,
            maximum_contracts=min(c.maximum, _positive(tier["maxSz"])),
            mark=_positive(row["markPx"]),
            source_hashes={
                "instrument": c.metadata,
                "book": digest(depth),
                "adv": digest(self.adv),
            },
            book=book,
            quote_per_usdc=fx,
            funding_floor=floor,
            funding_cap=cap,
        )

    def liquidity(self, e, m):
        c = self.c
        require(self.adv["instId"] == c.native, "volume identity")
        adv = liq._adv(
            self.adv,
            now=e["observed_unix"],
            days=self.policy.adv_days,
            contract_size=c.contract_size,
        )
        return liq.PaperLiquiditySnapshotV1(
            c.minimum,
            m.maximum_contracts,
            c.lot,
            c.tick_size,
            c.contract_size,
            m.mark,
            m.book,
            int(e["book"]["ts"]) / 1000,
            adv,
            self.policy,
            m.source_hashes,
        )

    def size(self, e, order, i):
        m = self.market(e, True)
        require(order.instrument_id == self.c.instrument_id and self.cash > 0, "entry eligibility")
        side = "BUY" if order.side == "LONG" else "SELL"
        check = self.liquidity(e, m).assess_opening_liquidity_v1(side=side)
        require(check["risk_admitted"], "opening liquidity")
        distance, _ = paper.resolve_current_productive_live_29p_adverse_exit_distance_v1(
            SimpleNamespace(intermediate=i)
        )
        require(distance is not None, "scope stop")
        distance = D(str(distance))
        stop = paper.derive_protective_stop_price_from_adverse_exit_v0(
            selected_side=order.side, reference_price=m.mark, adverse_exit_distance=distance
        )
        require(stop is not None, "protective stop")
        cap = min(self.cap, self.cash) * m.quote_per_usdc
        sizing = paper.paper_sizing_v1(
            decision_id=order.decision_id,
            input_digest=digest(e),
            side=order.side,
            market=m,
            stop=stop,
            distance=distance,
            equity=self.cash * m.quote_per_usdc,
            cap=cap,
            loss_limit=cap,
            budget=self.budget,
            config_digest=self.config,
            instrument=paper.paper_constraints_v1(m),
            quantity_cap=D(check["quantity_cap_contracts"]),
        )
        size = paper.evaluate_capital_risk_sizing_v1(sizing)
        require(
            size.final_quantity > 0 and size.canonical_position_sizing is not None, "native sizing"
        )
        qty = paper._slot2_opening_quantity_cap(m, sizing, side, size.final_quantity)
        require(qty is not None, "cost reserve")
        size = paper.evaluate_capital_risk_sizing_v1(replace(sizing, configured_quantity_cap=qty))
        require(
            size.canonical_position_sizing is not None and size.final_quantity == qty,
            "native resizing",
        )
        self.stop = stop
        # The original intent identifies the decision only. No replacement order is issued.
        self.qty = qty
        return dict(
            contracts=str(qty),
            stop=str(stop),
            available_usdc=str(self.cash),
            cap_quote=str(cap),
            fx=str(m.quote_per_usdc),
            inputs=digest(e),
        )

    def execution(self, e, buying, opening, quantity):
        m = self.market(e, opening)
        side = "BUY" if buying else "SELL"
        c = self.c
        require(c.minimum <= quantity <= m.maximum_contracts and not quantity % c.lot, "fill grid")
        execution = m.book.execution_v1(side, quantity)
        require(execution is not None, "insufficient depth")
        price, turnover = execution
        if opening:
            require(
                self.liquidity(e, m).assess_quantity_v1(side=side, quantity=quantity)[
                    "risk_admitted"
                ],
                "fill liquidity",
            )
            close = m.book.executable_price_v1("SELL" if buying else "BUY", quantity, c.tick_size)
            cap = min(self.cap, self.cash) * m.quote_per_usdc
            distance = (price - self.stop) * (1 if buying else -1)
            require(distance > 0 and close is not None, "stop crossed or no close")
            _, ok = paper._opening_costs(
                m,
                side,
                quantity,
                price,
                close,
                self.stop,
                distance,
                cap,
                cap,
                cap,
                turnover=turnover,
            )
            require(ok, "next fill exceeds capital")
        return price, turnover * c.contract_size, m.quote_per_usdc

    def settle(self, result, fills):
        require(result["model_net"] is not None, "uncovered funding")
        start = self.cash
        # Quote-denominated trade P&L is converted as a whole on closing.
        self.cash += D(result["model_net"]) / D(fills[-1]["fx"])
        result.update(
            before_usdc=str(start), after_usdc=str(self.cash), net_usdc=str(self.cash - start)
        )


def _stream(pick, frames, settlement):
    c = _Contract.parse(pick)
    for e in frames:
        m = e["mark_price_payload"]["data"][0]
        require(
            pick["at_ms"] <= cycle._event_ms(e) <= e["observed_unix"] * 1000
            and e["observed_unix"] < entry.stamp(pick["until"]),
            "outside selection",
        )
        require(
            m["instId"] == c.native
            and m["instType"] == pick["contract"]["instType"]
            and e["index_tickers_payload"]["data"][0]["instId"] == pick["contract"]["uly"],
            "foreign frame",
        )
        for field in ("candles_payload", "mark_candles_payload"):
            require(e[field]["instId"] == c.native, "foreign candles")
        # Do not let the signal path observe a different rate or funding clock.
        funding = e["funding"]
        expected = (
            settlement["at_ms"]
            if e["observed_unix"] * 1000 < settlement["at_ms"]
            else settlement["next_ms"]
        )
        require(
            funding["instId"] == c.native
            and int(funding["fundingTime"]) == expected
            and D(funding["fundingRate"]) == D(str(e["funding_rate"]))
            and 0 <= e["observed_unix"] * 1000 - int(funding["ts"]) <= 180000
            and e["observed_unix"] * 1000 < expected,
            "funding clock or rate",
        )
        yield e, int(e["book"]["ts"]) / 1000, e["book"]["received"]


def run_ranked_series_v1(root: Path, pins: dict, *, tape_sha256: str):
    """Research tape with a pinned selection time, ADV, full frames and funding interval."""
    _offline()
    tape = _read(root, "tape.json.gz", tape_sha256)
    pick = selection_v1(root, pins, at_ms=tape["at_ms"])
    return _run_selected(pick, tape, tape_sha256)


def _run_selected(pick, tape, pin):
    bound = entry.BoundInstrumentV1(**pick["bound"])
    require(
        tape["native"] == bound.venue_native_id
        and tape["frames"]
        and tape["at_ms"] == pick["at_ms"],
        "tape identity",
    )
    settlement = tape["settlement"]
    require(
        settlement["instId"] == bound.venue_native_id
        and D(settlement["rate"]).is_finite()
        and pick["at_ms"] < settlement["at_ms"] < settlement["next_ms"],
        "settlement",
    )
    packet = dict(repository_sha=pick["revision"], source_anchor=dict(capture=pin))
    admission = (
        entry.build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
            bound_instrument_id=bound.instrument_id,
            session_id="offline-" + pin,
            repository_sha=pick["revision"],
        )
    )
    with TemporaryDirectory() as td, cycle.accounting_decimal_context_v1():
        lane = _Lane(pick, tape["adv"])
        return cycle._walk(
            Path(td),
            packet,
            bound,
            admission,
            _stream(pick, tape["frames"], settlement),
            settlement,
            None,
            series=True,
            lane=lane,
        )


def main():
    """Pass the independently held capture pins. The tape is optional for selection only."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("pins", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--selection-at-ms", type=int)
    mode.add_argument("--tape-sha256")
    args = parser.parse_args()
    pins = json.loads(args.pins.read_bytes())
    if args.selection_at_ms is not None:
        result = entry._isolated(selection_v1, args.archive, pins, at_ms=args.selection_at_ms)
    else:
        result = entry._isolated(
            run_ranked_series_v1, args.archive, pins, tape_sha256=args.tape_sha256
        )
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
