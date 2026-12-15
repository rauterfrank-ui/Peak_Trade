"""Minimum tradable lot preflight for the independent, newly funded Slot 1 Shadow test."""

import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    _decimal,
    _fresh,
    _one,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.integrated_paper_shadow_observation_session_v1.portfolio_economics_model_v1 import (
    PortfolioEconomicsModelParamsV1,
)
from scripts.ops.prepared_five_slot_run_v1 import REPO
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    collect_public_paper_sources_v1,
    retain_public_paper_sources_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    swap_queries_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import (
    _entry_limit_usdc,
    _native_constraints,
    ranked_shadow_book_cost_limit_v1,
)
from src.ops.shadow_slot1_funding_v1 import terms
from src.ops.ranked_swap_shadow_observation_v1 import _quote_fx_v1, ranked_fx_source_v1
from src.ops.governed_productive_monetary_normalization_v1.constants_v1 import USDT_USDC_ENDPOINT


def routes(i):
    n = i.venue_native_inst_id
    original = swap_queries_v1(
        n, f"{i.base_currency}-{i.quote_currency}", instrument_type=i.instrument_type
    )
    return {
        "inventory": ("/api/v5/public/instruments", {"instType": i.instrument_type, "instId": n}),
        **({"funding": original["funding"]} if "funding" in original else {}),
        "fx": (
            USDT_USDC_ENDPOINT,
            {"instId": ranked_fx_source_v1(i.base_currency, i.quote_currency)},
        ),
        "book": original["book"],
        "mark": original["mark"],
    }


def assess(config, slot, payloads, acquired, hashes, *, now):
    instrument = slot.instrument
    native_id = instrument.venue_native_inst_id
    if (
        not slot.global_assignment
        or slot.lane_id != "LANE_1"
        or config["surface"] != "SHADOW"
        or native_id != config["native_instrument_id"]
    ):
        raise ValueError("SHADOW_SLOT1_BUDGET_SCOPE")
    slot.require_current_v1(now)
    if set(payloads) != routes(instrument).keys():
        raise ValueError("SHADOW_SLOT1_SOURCE_SET")
    mark_row = _one(payloads["mark"], native_id)
    book_row = _one(payloads["book"])
    if (
        mark_row["instType"] != instrument.instrument_type
        or book_row.get("instId", native_id) != native_id
    ):
        raise ValueError("SHADOW_SLOT1_INSTRUMENT_CHANGED")
    for label, row, rule in (
        ("mark", mark_row, classify_live_mark_price_freshness_v1),
        ("book", book_row, classify_live_best_bid_ask_freshness_v1),
        (
            "fx",
            _one(
                payloads["fx"],
                ranked_fx_source_v1(instrument.base_currency, instrument.quote_currency),
            ),
            classify_live_mark_price_freshness_v1,
        ),
    ):
        _fresh(row, acquired[label], now, rule)
    if (
        instrument.instrument_type == "FUTURES"
        and now >= datetime.fromisoformat(instrument.expiry_time.replace("Z", "+00:00")).timestamp()
    ):
        raise ValueError("I17_SHADOW_CONTRACT_EXPIRED")
    if "funding" in payloads:
        terms(
            _one(payloads["funding"], native_id),
            native_id,
            instrument.instrument_type,
            acquired["funding"],
            now,
        )
    rate, _ = _quote_fx_v1(
        payloads["fx"],
        datetime.fromtimestamp(now, timezone.utc).isoformat(),
        hashes["fx"],
        instrument.base_currency,
        instrument.quote_currency,
    )
    native = _native_constraints(payloads["inventory"], instrument, global_assignment=True)
    book = PaperBookV1.from_okx_v1(book_row, tick=native.tick_size, lot=native.lot_size)
    policy = load_slot_entry_budget_v1(
        REPO / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json"
    )
    _, limit = _entry_limit_usdc(config, policy.per_slot_reserved_notional_limit, policy, False)
    minimum = (native.minimum_quantity / native.lot_size).to_integral_value(
        rounding=ROUND_CEILING
    ) * native.lot_size
    mark = _decimal(mark_row["markPx"], positive=True)
    sides = {}
    for side in ("BUY", "SELL"):
        try:
            # At preparation there is no trade decision or stop. Only prove that
            # one legal lot can fit; the original CRS sizes each eventual entry.
            capacity, _ = ranked_shadow_book_cost_limit_v1(
                PortfolioEconomicsModelParamsV1(),
                book,
                payloads.get("funding"),
                native_id,
                native,
                mark,
                side,
                Decimal(0),
                limit / rate,
                min(limit, policy.per_slot_test_loss_limit) / rate,
                lane=slot.lane_id,
                delivery_future="funding" not in payloads,
                quote_currency=instrument.quote_currency,
            )
        except ValueError as exc:
            if str(exc) != "SHADOW_FIRST_PURCHASE_MINIMUM_LOT_NOT_ADMITTED":
                raise
            capacity = Decimal(0)
        sides[side] = str(capacity)
    return dict(
        session_id=config["session_id"],
        assignment=slot.reference(),
        budget_usdc=str(limit),
        minimum_contracts=str(minimum),
        minimum_base=str(minimum * native.contract_multiplier),
        minimum_mark_notional_usdc=str(minimum * native.contract_multiplier * mark * rate),
        capacity_contracts=sides,
        eligible=any(Decimal(q) >= minimum for q in sides.values()),
        reviewed_at_unix=now,
        authority="NONE",
    )


def preflight(config, slot, output, clock, *, funding_websocket=False):
    i = slot.instrument
    session = config["session_id"]
    if not (
        slot.global_assignment
        and slot.lane_id == "LANE_1"
        and session
        and slot.independent_shadow_session == session
        and slot.prepared_slot4_session is None
        and config["lane"] == "LANE_1"
        and config["surface"] == "SHADOW"
        and config["authority"] == "NONE"
        and config["native_instrument_id"]
        == i.venue_native_inst_id
        == slot.selection.venue_native_id
        and config["canonical_instrument_id"] == i.canonical_instrument_id
    ):
        raise ValueError("SHADOW_SLOT1_BUDGET_SCOPE")
    slot.require_current_v1(clock())
    queries = routes(i)
    remaining = queries.copy()
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        timeout_seconds=5, max_request_count=len(queries)
    )
    from src.ops import opening_funding_ws_v1 as stream

    observations = {}
    extra = {}
    with retain_public_paper_sources_v1(output) as retain:
        if "funding" in remaining:
            first = {"funding": remaining.pop("funding")}
            push = None
            if funding_websocket and session.startswith("scheduled-"):

                def guard():
                    slot.require_current_v1(clock())
                    if json.loads((output.parent / "slot.json").read_bytes()) != config:
                        raise ValueError("SHADOW_SLOT1_PREPARATION_CHANGED")

                push = stream.before_open(config, i.instrument_type, session, output, clock, guard)
            if push is None:
                observations.update(
                    collect_public_paper_sources_v1(
                        transport, queries=first, capture_id=session, retain=retain
                    )
                )
            else:
                result, body = push
                observations["funding"] = result
                retain("funding", result, body)
                extra = dict(
                    body=body, expected=stream.scope(config, i.instrument_type), label=session
                )
            seen = clock()
            payloads, acquired, _ = stream.validate_sources(
                observations, queries=first, observed_unix=seen, **extra
            )
            terms(
                _one(payloads["funding"], i.venue_native_inst_id),
                i.venue_native_inst_id,
                i.instrument_type,
                acquired["funding"],
                seen,
            )
        observations.update(
            collect_public_paper_sources_v1(
                transport, queries=remaining, capture_id=session, retain=retain
            )
        )
    now = clock()
    if extra:
        raw = (output / "funding.json").read_bytes()
        meta = json.loads((output / "receipts.json").read_bytes())["funding"]
        if raw != extra["body"] or meta != dict(
            observations["funding"].metadata(), file=str(output / "funding.json")
        ):
            raise ValueError("SHADOW_SLOT1_FUNDING_READBACK")
    payloads, acquired, hashes = stream.validate_sources(
        observations, queries=queries, observed_unix=now, **extra
    )
    receipt = assess(config, slot, payloads, acquired, hashes, now=now)
    immutable_json_v1(output / "minimum-lot.json", dict(receipt, sources=hashes))
    return receipt["eligible"]


def prepare_test(folder, source, attempt, *, clock, funding_websocket=False):
    """Emit the existing single-session producer only after a fresh, affordable selection."""
    from scripts.ops import prepared_five_slot_run_v1 as runner
    from scripts.ops.prepare_ranked_shadow_entry_v1 import prepare
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
    from src.ops.ranked_slot_run_source_v1 import (
        current_global_run_config_v1,
        read_ranked_run_slot_v1,
    )

    if (
        folder != folder.resolve()
        or attempt.parent != folder.parent
        or source.parent != folder.parent
    ):
        raise ValueError("SHADOW_SLOT1_LOCAL_PREPARATION_REQUIRED")
    from .selection import seed_reference

    template = runner.read(folder / "slot.json")
    seed = seed_reference(folder, template)
    prepared = runner.read(folder / "vorbereitung.json")
    session = template["session_id"]
    instrument = template["native_instrument_id"]
    producer = prepared["producer"]
    if (
        folder.name,
        template["lane"],
        template["surface"],
        template["authority"],
        prepared["slot"],
        prepared["modus"],
        prepared["sitzung"],
        prepared["instrument"],
        producer["module"],
        producer["mode"],
    ) != (
        "LANE_1",
        "LANE_1",
        "SHADOW",
        "NONE",
        1,
        "SHADOW",
        session,
        instrument,
        runner.MODULES["SHADOW"],
        "observe",
    ):
        raise ValueError("SHADOW_SLOT1_PREPARATION_SCOPE")
    args = producer["arguments"]
    archive = Path(args["--evidence-root"])
    state = runner.session_state_v1(archive, session, "SHADOW")
    if state.exists() or prepared["startzeit"] is not None or prepared["laufzeit_min"] != 120:
        raise ValueError("SHADOW_SLOT1_NEW_TEST_REQUIRED")
    code = runner.inspect_code_provenance_v1(runner.REPO)
    if not (source / "zulassungspruefung.json").exists():
        from .selection import publish as select

        select(folder, source, code, clock)
    report = runner.read(source / "zulassungspruefung.json")
    runner.require(
        code.working_tree_status == "CLEAN"
        and code.git_sha == report["repository_sha"] == args["--expected-repository-sha"],
        "SHADOW_SLOT1_CURRENT_REVISION_REQUIRED",
    )
    if (
        report.get("scope") != "PREPARED_NONLIVE_TEST_COHORT"
        or report["prepared_instruments"]["LANE_1"]["original"] != seed
        or any(Path(report[key]).parent != source for key in ("cap21_root", "cap22_root"))
    ):
        raise ValueError("SHADOW_SLOT1_PREPARED_SOURCE_CHANGED")
    rows = [
        r
        for r in report["shadow_slots"]
        if r.get("lane", r.get("zuweisung", {}).get("lane_id")) == "LANE_1"
    ]
    if len(rows) != 1 or rows[0]["status"] != "CAP23_ACTIVE" or rows[0]["session"] != session:
        raise ValueError("SHADOW_SLOT1_CURRENT_SELECTION_REQUIRED")
    assignment = current_global_run_config_v1(
        template,
        topology_root=source / "topology",
        ranking_root=Path(report["cap22_root"]),
        universe_root=Path(report["cap21_root"]),
        revision=code.git_sha,
    )
    current = read_ranked_run_slot_v1(assignment)
    if (
        current.reference() != rows[0]["zuweisung"]
        or assignment != rows[0]["slot_config"]
        or current.selection.venue_native_id != instrument
    ):
        raise ValueError("SHADOW_SLOT1_PREPARED_INSTRUMENT_CHANGED")
    current.require_current_v1(clock())
    require_nonlive_write_paths_v1(
        attempt, source / "Shadowbindung" / current.selection.integrity_digest / session
    )
    attempt.mkdir(mode=0o700, parents=True, exist_ok=False)
    immutable_json_v1(attempt / "slot.json", assignment)
    if not preflight(
        assignment, current, attempt / "public-facts", clock, funding_websocket=funding_websocket
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_MINIMUM_LOT_NOT_ADMITTED")
    args["--ranked-slot-config"] = str(attempt / "slot.json")
    immutable_json_v1(attempt / "vorbereitung.json", prepared)
    prepare(attempt, source)
