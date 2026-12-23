"""Ranked study inputs. Reconstruct the owner's market from bytes at observation time."""

from hashlib import sha256
from pathlib import Path
import json
import os
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode

from src.experiments.double_play_independent_effect_v1 import ns
from src.experiments.double_play_comparison_lock_v1 import digest
from src.ops import ranked_slot_run_source_v1 as ranked
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_market_v1 as market
from src.ops.bounded_peaktrade_system_composition_v1 import slot5_originals_v2 as archive
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    load_paper_liquidity_policy_v1,
)
from src.ops.opening_funding_ws_v1 import restore_receipt, FundingPush

VERSION = "study.market.v2"


def require(ok, code):
    if not ok:
        raise ValueError("ORIGINAL_" + code)


def _unique(items):
    result = dict(items)
    require(len(items) == len(result), "DUPLICATE")
    return result


def decode(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def pin(folder, raw):
    f = folder / "observation.json"
    if not os.path.lexists(f):
        return None
    return sha256(raw(f)).hexdigest()


def _receipt(folder, name, record, label, query, raw):
    meta = dict(record)
    path = folder / (name + ".json")
    body = raw(path)
    require(
        meta.pop("file") == str(path)
        and meta["pretrade_decision_id"] == label + ":" + name
        and sha256(body).hexdigest() == meta["body_sha256"],
        "RECEIPT",
    )
    receipt = restore_receipt(name, meta, body)
    if not isinstance(receipt, FundingPush):
        route, args = query
        require(
            receipt.endpoint == route + "?" + urlencode(args)
            and receipt.data_safety_source_kind == "real"
            and receipt.venue_live_contact is True
            and receipt.http_status == 200
            and receipt.auth_header_sent is False
            and receipt.get_performed is True
            and receipt.method == "GET"
            and receipt.historical_reuse is False
            and not receipt.error_class
            and decode(body) == receipt.payload
            and receipt.payload["code"] == "0",
            "RECEIPT",
        )
    return receipt, body


def _assignment(profile, observed, opening):
    cfg = profile["ranked_config"]
    recorded = ranked.read_recorded_paper_slot_v1(profile)
    a, slot = ranked.read_ranked_paper_slot_v1(cfg)
    admission = ranked.read_paper_entry_admission_v1(cfg, a)
    b = profile["binding"]
    require(
        not slot.delivery_future
        and slot == recorded
        and cfg["session_id"] == b["session_id"]
        and cfg["n5_source"]["repository_sha"] == profile["repository_sha"]
        and b["lane_id"] == slot.lane_id
        and b["instrument_id"] == slot.instrument_id
        and profile["n5_assignment"] == a.reference()
        and profile["paper_entry_admission"] == admission.reference(),
        "N5",
    )
    if opening:
        admission.require_current_v1(observed)
    return slot


def _prior(receiver, session, ref, observed):
    from . import double_play_study_sources_v1 as sources

    require(ref["session"] == session and ref.get("observation"), "CANDLE_PARENT")
    old = sources.capture(receiver, ref)
    require(old["known_ns"] <= ns(observed), "CANDLE_PARENT")
    return SimpleNamespace(
        slot=old["slot"],
        observed_unix=old["observed"],
        market_event_unix=old["event"],
        g17_c1_open_unix=old["c1"],
        candles_payload=dict(data=old["raw"]["trade-candles"]),
        g17_payload=dict(data=old["raw"]["mark-candles"]),
    )


def replay(
    receiver, folder, ref, p, records, used, proof, known, times, data, hashes, *, assignments=None
):
    from . import double_play_study_sources_v1 as sources

    raw = sources.raw
    session = ref["session"]
    label = session + ":" + ref["capture"]
    binding = p["binding"]
    policy = load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
    require(
        type(binding["adv_days"]) is int
        and binding["adv_days"] == policy.adv_days
        and Decimal(binding["adv_limit_fraction"]) == policy.adv_participation_limit
        and Decimal(binding["spread_limit_bps"]) == policy.spread_limit_bps
        and Decimal(binding["slippage_limit_bps"]) == policy.slippage_limit_bps,
        "POLICY",
    )
    for name, row in records.items():
        times.setdefault(name, sources._utc(row["acquired_at_utc"]))
    known = max(known, max(times.values()))
    actual = None
    require(ref["observation"] == pin(folder, raw), "OBSERVATION")
    if ref["observation"] is not None:
        packet = raw(folder / "observation.json")
        require(sha256(packet).hexdigest() == ref["observation"], "OBSERVATION")
        actual = decode(packet)
    observed = (
        actual["observed"]
        if actual is not None
        else (proof["observed_unix"] if proof else known / 10**9)
    )
    require(ns(observed) >= known and (not proof or observed == proof["observed_unix"]), "CLOCK")
    # A single final pass has one N5 authority per pinned profile. The opening
    # additionally checks time-specific admission and is never shared.
    if assignments is None or ref["capture"] == "0":
        slot = _assignment(p, observed, ref["capture"] == "0")
    else:
        identity = (session, ref["profile"])
        if identity not in assignments:
            assignments[identity] = _assignment(p, observed, False)
        slot = assignments[identity]
    queries = market.zkp_public_queries_v1(policy.adv_days, slot=slot)
    require(queries.keys() == records.keys(), "INCOMPLETE")
    receipts, bodies = {}, {}
    for name, query in queries.items():
        r, body = _receipt(folder, name, records[name], label, query, raw)
        if name == "funding" and used is not None:
            r, body = used.receipt, used.body
            if not isinstance(r, FundingPush):
                require(decode(body) == r.payload, "FUNDING_JSON")
        receipts[name], bodies[name] = r, body
        require(name not in hashes or r.body_sha256 == hashes[name], "RECEIPT")
        hashes[name] = r.body_sha256
        if not isinstance(r, FundingPush):
            require(r.payload["data"] == data.get(name, r.payload["data"]), "RECEIPT")
            data[name] = r.payload["data"]
    prior = None
    if actual is not None:
        require(
            set(actual)
            == {
                "schema",
                "label",
                "manifest",
                "profile",
                "sources",
                "observed",
                "funding",
                "previous",
            }
            and actual["schema"] == VERSION
            and actual["label"] == label
            and actual["manifest"] == ref["receipts"]
            and actual["profile"] == ref["profile"]
            and actual["sources"] == hashes
            and actual["funding"] == ref.get("funding"),
            "OBSERVATION",
        )
        if actual["previous"] is not None:
            parent = actual["previous"]
            require(
                parent["capture"] != ref["capture"] and parent["profile"] == ref["profile"],
                "CANDLE_PARENT",
            )
            prior = _prior(receiver, session, parent, observed)
    rejected = folder / "stale-get"
    if "rejected" in ref:
        require(
            not any(
                os.path.lexists(rejected / name) for name in ("incomplete.json", "blocked.json")
            ),
            "REJECTED",
        )
        stale = raw(rejected / "receipts.json")
        require(
            sha256(stale).hexdigest() == ref["rejected"]
            and isinstance(receipts["funding"], FundingPush),
            "REJECTED",
        )
        entries = decode(stale)
        require(set(entries) == {"funding"}, "REJECTED")
        get, _ = _receipt(rejected, "funding", entries["funding"], label, queries["funding"], raw)
        require(
            not isinstance(get, FundingPush) and sources._utc(get.acquired_at_utc) <= ns(observed),
            "REJECTED",
        )
    require(os.path.lexists(rejected) == ("rejected" in ref), "REJECTED")
    current = market.bind_zkp_paper_market_v1(
        receipts,
        policy=policy,
        observed_unix=observed,
        slot=slot,
        original_bodies=bodies,
        previous_market=prior,
    )
    require(
        current.native_contract.to_dict() == p["contract"]
        and current.source_hashes == hashes
        and current.maximum_contracts >= current.minimum_order_quantity > 0,
        "SPEC",
    )
    prices = market.build_paper_mark_provenance_v1(
        mark_price_payload=current.mark_payload,
        venue_native_id=slot.native_id,
        index_from_index_tickers=current.index_payload,
        mark_acquired_at_utc=current.mark_acquired_at,
    )
    (ticker,) = data["ticker"]
    (index,) = data["index"]
    (fx,) = data["usdc-index"]
    last = Decimal(ticker["last"])
    require(
        last.is_finite()
        and last > 0
        and Decimal(index["idxPx"]).is_finite()
        and Decimal(index["idxPx"]) > 0
        and data["book"][0].get("instId", slot.native_id) == slot.native_id,
        "PRICE",
    )
    for k in ("book", "ticker", "index", "usdc-index", "open-interest", "mark"):
        require(0 < int(data[k][0]["ts"]) * 10**6 <= times[k], "EVENT_CLOCK")
    return dict(
        observed=observed,
        event=current.market_event_unix,
        c1=current.g17_c1_open_unix,
        slot=slot,
        selection=digest([p["n5_assignment"], p["paper_entry_admission"]]),
        quantities=dict(
            minimum=str(current.minimum_order_quantity),
            maximum=str(current.maximum_contracts),
            lot=str(current.lot_size),
        ),
        prices=dict(
            mark=data["mark"][0]["markPx"],
            index=str(prices.index_px),
            index_source=prices.index_source,
            index_id=index["instId"],
            index_quote=index["idxPx"],
            last=ticker["last"],
            ticker_time=ticker["ts"],
            fx_id=fx["instId"],
            fx=fx["idxPx"],
            quote_per_usdc=str(current.quote_per_usdc),
            adv_quote=str(current.adv_quote),
            volume=str(current.volume_contracts),
            interest=str(current.oi_contracts),
        ),
    )


def observe(root, cid, packet, previous):
    """Persist the market owner's actual input, before any result is issued."""
    from . import double_play_study_sources_v1 as sources

    profile, folder = sources._paths(root.parent, root.name, cid)
    choice = None
    if cid != "0" and packet.funding_selection is not None:
        choice = dict(observed_unix=packet.observed_unix, **packet.funding_evidence())
    parent = None
    if packet.market_event_unix - (packet.g17_c1_open_unix + 60) >= 60:
        require(previous is not None, "CANDLE_PARENT")
        parent = previous
    row = dict(
        schema=VERSION,
        label=root.name + ":" + cid,
        manifest=sha256(sources.raw(folder / "receipts.json")).hexdigest(),
        profile=sha256(sources.raw(profile)).hexdigest(),
        sources=packet.source_hashes,
        observed=packet.observed_unix,
        funding=choice,
        previous=parent,
    )
    from . import double_play_study_store_v1 as store

    payload = archive.canonical_bytes_v1(row)
    store.require_capacity(folder, planned=len(payload))
    archive.publish_once(folder / "observation.json", payload)
    return sources.reference(root.parent, root.name, cid, funding=choice)
