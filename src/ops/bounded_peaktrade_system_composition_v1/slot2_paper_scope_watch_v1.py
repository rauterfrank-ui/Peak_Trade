"""Observation-only Dynamic Scope for ranked Slot 2 and independent Slot 5 during a Paper funding interruption."""

from hashlib import sha256
import json

from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
    g17_ingest_kwargs_from_extracted_sample_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from trading.master_v2.golden_geometry_engine_v1 import (
    compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
    MechanicalStepSpecV1,
    episode_from_snapshot_v1,
    episode_to_snapshot_v1,
    execute_naked_layered_core_mechanical_step_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l6_dynamic_scope_generator_v1 import (
    ExplicitPassthroughDynamicScopeGeneratorV1,
)

from . import zkp_paper_market_v1 as mk
from .slot2_paper_reversal_v1 import ranked_book_required_v1

PRICES = ("index", "mark")
CANDLES = ("mark-candles", "trade-candles")


def _scope_root(host):
    return host.root / ("slot5-scope" if host.slot.lane_id == "LANE_5" else "slot2-scope")


def watches_slot2(host):
    """The Slot 2 observation policy is shared only by explicitly independent Slot 5."""

    return (
        host is not None
        and ranked_book_required_v1(host.slot)
        and not host.slot.delivery_future
        and host.profile.get("ranked_config") is not None
    )


def _sources(folder, names, session):
    records = json.loads((folder / "receipts.json").read_bytes())
    for name in names:
        path = folder / f"{name}.json"
        data = path.read_bytes()
        meta = dict(records[name])
        if (
            path.resolve() != path
            or meta.pop("file") != str(path)
            or meta["pretrade_decision_id"] != f"{session}:{folder.name}:{name}"
            or sha256(data).hexdigest() != meta["body_sha256"]
        ):
            raise ValueError("SLOT2_SCOPE_SOURCE_MISMATCH")
        yield name, FreshPretradeGetTransportResultV1(payload=json.loads(data), **meta)


def _step(snapshot, instrument, price, distance):
    result = execute_naked_layered_core_mechanical_step_v1(
        episode=episode_from_snapshot_v1(snapshot, expected_instrument_id=instrument),
        step=MechanicalStepSpecV1(mark_price_m_t=price, proposed_d_t=distance),
        scope_generator=ExplicitPassthroughDynamicScopeGeneratorV1(),
    )
    if result.fail_closed:
        raise ValueError("SLOT2_SCOPE_MEASUREMENT_BLOCKED")
    return result


def _distance(slot, samples, c1, price, lineage):
    # The observation must never advance the execution owner's G17 checkpoint.
    producer = CanonicalVolatilityTypedRuntimeProducerScaffoldV1.create(
        venue="okx_eea",
        canonical_instrument_id=slot.instrument_id,
        venue_instrument_id=slot.native_id,
    )
    for sample in samples:
        producer.ingest_finalized_pt1m_mark_sample_v1(
            **g17_ingest_kwargs_from_extracted_sample_v1(sample)
        )
    estimate = producer.output_port_v1().estimate
    if not estimate or estimate.fallback_used or estimate.as_of_event_time.timestamp() != c1:
        raise ValueError("SLOT2_SCOPE_G17_UNPROVEN")
    geometry = compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1(
        instrument_id=slot.instrument_id,
        mark_price=price,
        volatility_estimate=estimate.value,
        observation_lineage_id=lineage,
    )
    if not geometry.ok:
        raise ValueError("SLOT2_SCOPE_GGE_UNPROVEN")
    return geometry.output.magnitude


def _measure(host, inputs, now, prior):
    slot = host.slot
    queries = mk.zkp_public_queries_v1(host.policy.adv_days, slot=slot)
    p, times, hashes = mk.validate_public_paper_sources_v1(
        inputs, queries={k: queries[k] for k in (*PRICES, *CANDLES)}, observed_unix=now
    )
    for key, native in (("mark", slot.native_id), ("index", slot.index_id)):
        mk._fresh(mk._one(p[key], native), times[key], now, mk._MARK)
    prices = mk.build_paper_mark_provenance_v1(
        mark_price_payload=p["mark"],
        venue_native_id=slot.native_id,
        index_from_index_tickers=p["index"],
        index_acquired_at_utc=inputs["index"].acquired_at_utc,
        mark_acquired_at_utc=inputs["mark"].acquired_at_utc,
    )
    event = prices.require_current_mark_clock_v1(observed_unix=now)
    if event <= prior["event"] or now < prior["known"]:
        raise ValueError("SLOT2_SCOPE_DUPLICATE_OR_REORDER")
    if mk.finalized_candidate_candle_history_rejection_codes_v1(p["trade-candles"]):
        raise ValueError("SLOT2_SCOPE_TRADE_HISTORY_INVALID")
    _, c1 = mk.extract_finalized_candle_closes_v1(p["trade-candles"])
    g17 = mk.extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        p["mark-candles"],
        venue="okx_eea",
        canonical_instrument_id=slot.instrument_id,
        venue_instrument_id=slot.native_id,
        receive_or_capture_timestamp=inputs["mark-candles"].acquired_at_utc,
    )
    pair = mk.canonical_digest_v1([mk._finalized_rows(p[k]) for k in CANDLES])
    if (
        c1 is None
        or c1 % 60
        or c1 < prior["c1"]
        or (c1 == prior["c1"] and pair != prior["pair"])
        or c1 + 60 > min(times[k] for k in CANDLES)
        or not 0 <= event - (c1 + 60) < (120 if pair == prior["pair"] else 60)
        or g17.failure_codes
        or not g17.samples
        or g17.samples[-1].event_time_unix_seconds != c1
    ):
        raise ValueError("SLOT2_SCOPE_FINAL_PAIR_UNPROVEN")
    price = prices.mark_px
    distance = _distance(slot, g17.samples, c1, price, hashes["mark"])
    result = _step(prior["snapshot"], slot.instrument_id, price, distance)
    return dict(
        event=event,
        known=now,
        mark=price,
        c1=c1,
        pair=pair,
        hashes=hashes,
        captures={k: v.pretrade_decision_id for k, v in inputs.items()},
        cm=result.cm_t,
        d=result.d_t,
        switched=result.switch_condition_met,
        snapshot=episode_to_snapshot_v1(result.episode),
    )


def _anchor(host, scope):
    identity = host.episode.identity
    position = host.accounting.position
    if (
        not watches_slot2(host)
        or not scope
        or not position
        or position.side.value != identity.position_side
        or position.qty <= 0
        or identity.venue_native_id != host.slot.native_id
        or scope["mark"]["position_episode_id"] != identity.episode_id
        or scope["mark"]["pending_close_episode_id"]
    ):
        raise ValueError("SLOT2_SCOPE_OPEN_EPISODE_REQUIRED")
    return dict(
        authority="NONE",
        session=host.root.name,
        revision=host.revision,
        lane=host.slot.lane_id,
        instrument=host.slot.native_id,
        binding=host.bound.selection_integrity_digest,
        episode=identity.episode_id,
        side=identity.position_side,
        quantity=str(position.qty),
        scope=scope["digest"],
    )


def _advance(host, scope, inputs, now, prior_market=None):
    context = _anchor(host, scope)
    previous = mk.canonical_digest_v1(context)
    folder = _scope_root(host) / previous
    prior = dict(
        snapshot=scope["snapshot"], event=scope["mark"]["event_unix"], known=0, c1=0, pair=None
    )
    if (
        prior_market is not None
        and prior_market.slot == host.slot
        and prior_market.market_event_unix == prior["event"]
        and prior_market.observed_unix <= now
        and mk.canonical_digest_v1(prior_market.mark_payload)
        == scope["mark"]["mark_payload_sha256"]
    ):
        prior.update(
            c1=prior_market.g17_c1_open_unix,
            pair=mk.canonical_digest_v1(
                [
                    mk._finalized_rows(p)
                    for p in (prior_market.g17_payload, prior_market.candles_payload)
                ]
            ),
        )
    # Immutable single-successor records. Resume from this exact P5 parent only.
    cached = getattr(host, "_slot2_observation", None)
    cold = not cached or cached[0] != context
    count = 0
    if not cold:
        _, previous, prior = cached
        if json.loads((folder / (prior["previous"] + ".json")).read_bytes()) != dict(
            body=prior, sha256=previous
        ):
            raise ValueError("SLOT2_SCOPE_CHAIN_MISMATCH")
    while (path := folder / f"{previous}.json").exists():
        count += 1
        stored = json.loads(path.read_bytes())
        prior = stored["body"]
        if (
            prior["context"] != context
            or prior["previous"] != previous
            or stored["sha256"] != mk.canonical_digest_v1(prior)
        ):
            raise ValueError("SLOT2_SCOPE_CHAIN_MISMATCH")
        previous = stored["sha256"]
    if cold and folder.exists() and (not count or count != len(list(folder.glob("*.json")))):
        raise ValueError("SLOT2_SCOPE_CHAIN_INCOMPLETE")
    row = dict(_measure(host, inputs, now, prior), context=context, previous=previous)
    digest = mk.canonical_digest_v1(row)
    record = dict(body=row, sha256=digest)
    immutable_json_v1(path, record)
    if json.loads(path.read_bytes()) != record:
        raise ValueError("SLOT2_SCOPE_READBACK_MISMATCH")
    host._slot2_observation = context, digest, row
    return row, digest


def observe_slot2_gap(host, folder, *, candles, now, previous=None):
    scope = read_occupied_scope_mark_snapshot_v1(host.cursor_root)
    inputs = dict(_sources(folder, PRICES, host.root.name))
    inputs.update(_sources(candles, CANDLES, host.root.name))
    row, digest = _advance(host, scope, inputs, now, previous)
    return dict(
        status="OBSERVED",
        authority="NONE",
        observation=digest,
        regime=row["snapshot"]["regime"],
        switched=row["switched"],
    )


def reconcile_slot2_scope(host, scope, market):
    """Only veto. The ordinary P5/L10, policy and execution owners retain every grant."""
    if not watches_slot2(host) or not _scope_root(host).exists() or not scope:
        return None
    if scope["mark"]["position_episode_id"] != host.episode.identity.episode_id:
        return None
    context = _anchor(host, scope)
    anchor = mk.canonical_digest_v1(context)
    if (
        not (_scope_root(host) / anchor).exists()
        and getattr(host, "_slot2_observation", (None,))[0] != context
    ):
        return None
    inputs = {k: market.source_observations[k] for k in (*PRICES, *CANDLES)}
    capture = inputs["mark"].pretrade_decision_id.rpartition(":")[0]
    for name, receipt in inputs.items():
        raw = market.original_bodies[name]
        if (
            capture.rpartition(":")[0] != host.root.name
            or receipt.pretrade_decision_id != f"{capture}:{name}"
            or sha256(raw).hexdigest() != receipt.body_sha256
            or json.loads(raw) != receipt.payload
            or market.source_hashes[name] != receipt.body_sha256
        ):
            raise ValueError("SLOT2_SCOPE_HANDOFF_MISMATCH")
    row, digest = _advance(host, scope, inputs, market.observed_unix)
    if row["event"] != market.market_event_unix or row["mark"] != float(market.mark):
        raise ValueError("SLOT2_SCOPE_MARK_MISMATCH")
    observed = row["snapshot"]
    held = "bull" if context["side"] == "long" else "bear"
    pending = scope["mark"].get("pending_reversal_episode_id") == context["episode"]
    projected = (
        scope["snapshot"]
        if pending
        else episode_to_snapshot_v1(
            _step(scope["snapshot"], host.slot.instrument_id, row["mark"], row["d"]).episode
        )
    )
    mismatch = projected["regime"] != observed["regime"] or (
        observed["regime"] == held
        and (pending or projected["running_reference"] != observed["running_reference"])
    )
    immutable_json_v1(
        _scope_root(host) / "reviews" / f"{digest}.json",
        dict(
            authority="NONE",
            observation=digest,
            mark_sha256=row["hashes"]["mark"],
            episode=context["episode"],
            scope=scope["digest"],
            held=context["side"],
            projected=projected["regime"],
            observed=observed["regime"],
            veto=mismatch,
        ),
    )
    if mismatch:
        return dict(
            status="SCOPE_RECHECK",
            reason="SLOT5_SCOPE_NOT_ALIGNED"
            if host.slot.lane_id == "LANE_5"
            else "SLOT2_SCOPE_NOT_ALIGNED",
            episode_id=context["episode"],
            observation=digest,
            held=context["side"],
            observed=observed["regime"],
            projected=projected["regime"],
        )
    return None
