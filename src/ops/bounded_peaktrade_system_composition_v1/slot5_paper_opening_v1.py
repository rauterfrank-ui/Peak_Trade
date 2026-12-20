"""One-shot funding handoff for independent Paper 5. Never seed polls with preparation."""

from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import re

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.opening_funding_ws_v1 import FundingPush, restore_receipt, scope
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import BINDING_RESULT_FILENAME
from .paper_account_opening_v1 import read_paper_opening_receipt_v1
from .paper_market_liquidity_v1 import _decimal, _timestamp
from .paper_funding_source_v1 import funding_reading, read_opening_bytes
from .slot5_paper_funding_v1 import Slot5FundingReader, PIN as RECEIPTS, PROOF
from .zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)

PIN = "slot5_prepared_funding_v1"
RESULT = "slot5_initial_funding_digest"


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _read(path):
    _require(
        path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
        "SLOT5_FUNDING_UNSAFE_PATH",
    )
    return read_opening_bytes(path)


def pin(folder, account_digest):
    return dict(
        account_digest=account_digest,
        receipts_sha256=sha256(_read(folder / "receipts.json")).hexdigest(),
    )


def check_terms(funding, now):
    """Transport, session and native identity must already have been validated."""
    row = funding.row
    try:
        floor, rate, cap = (
            _decimal(row[name]) for name in ("minFundingRate", "fundingRate", "maxFundingRate")
        )
    except InvalidOperation as exc:
        raise ValueError("SLOT5_OPENING_INVALID_RATE") from exc
    previous, due, following = (
        _timestamp(row, name) for name in ("prevFundingTime", "fundingTime", "nextFundingTime")
    )
    used = Decimal(str(now)) * 1000
    received = Decimal(str(funding.received)) * 1000
    _require(
        row["method"] == "current_period"
        and floor <= min(rate, 0) <= max(rate, 0) <= cap
        and previous <= funding.event_ms <= used < due < following
        and funding.event_ms <= received <= used <= received + 15000,
        "SLOT5_OPENING_TERMS_OR_CLOCK",
    )


def stale_at(funding, now):
    return Decimal(str(now)) * 1000 - funding.event_ms > 180000


def _packet(folder, label, slot, policy):
    raw = _read(folder / "receipts.json")
    records = json.loads(raw)
    queries = zkp_public_queries_v1(policy.adv_days, slot=slot)
    _require(records.keys() == queries.keys(), "SLOT5_FUNDING_INCOMPLETE")
    receipts, bodies = {}, {}
    for name, meta in records.items():
        path = folder / (name + ".json")
        _require(
            meta.pop("file") == str(path) and meta["pretrade_decision_id"] == label + ":" + name,
            "SLOT5_FUNDING_CAPTURE_SCOPE",
        )
        body = _read(path)
        _require(sha256(body).hexdigest() == meta["body_sha256"], "SLOT5_FUNDING_BODY_CHANGED")
        receipts[name] = restore_receipt(name, meta, body)
        bodies[name] = body
    return receipts, bodies, sha256(raw).hexdigest()


def read_prepared(root, cfg, slot, policy):
    entry = root.with_name(root.name + "-entry") / root.name
    source = cfg["paper_account_opening"]
    folder = Path(source["market_dir"])
    cap = entry / "cap24" / "LANE_5"
    _require(
        cfg["session_id"] == cfg["independent_slot5_session"] == root.name
        and slot.lane_id == cfg["lane"] == "LANE_5"
        and cfg["surface"] == "PAPER_EXCHANGE"
        and cfg["authority"] == "NONE"
        and cfg["native_instrument_id"] == slot.native_id
        and cfg["canonical_instrument_id"] == slot.instrument_id
        and not slot.delivery_future
        and folder.parent == entry
        and re.fullmatch(r"opening-market-[0-9]{8}T[0-9]{12}Z", folder.name)
        and "slot2_prepared_funding_v1" not in source
        and source["path"] == str(entry / "paper-opening.json")
        and cfg["paper_cap24"]["root"] == str(cap)
        and json.loads(_read(entry / "slot-gebunden.json")) == cfg
        and json.loads(_read(entry / "paper-opening-source.json")) == source,
        "SLOT5_FUNDING_OPENING_SCOPE",
    )
    opened = json.loads(_read(Path(source["path"])))
    _require(opened == read_paper_opening_receipt_v1(cfg), "SLOT5_FUNDING_ACCOUNT_CHANGED")
    at = opened["observed_at_unix"]
    label = root.name + ":slot5-opening-" + folder.name.removeprefix("opening-market-")
    receipts, bodies, digest = _packet(folder, label, slot, policy)
    result = json.loads(_read(cap / BINDING_RESULT_FILENAME))
    _require(
        source[RECEIPTS] == digest
        and source[PIN]
        == result[PIN]
        == dict(account_digest=source["digest"], receipts_sha256=digest)
        and canonical_digest_v1(result) == cfg["paper_cap24"]["result_digest"]
        and result["session_id"] == root.name
        and result["lane"] == slot.lane_id
        and result["n5_assignment"]["selection_digest"] == cfg["n5_source"]["selection_digest"]
        and result["paper_opening_digest"] == source["digest"]
        and result["mark_source"] == str(folder / "mark.json")
        and result["mark_body_sha256"] == receipts["mark"].body_sha256
        and opened["fx_source_sha256"] == receipts["usdc-index"].body_sha256,
        "SLOT5_FUNDING_PREPARATION_CHANGED",
    )
    _require(
        not (folder / "funding-rejected.json").exists()
        and not (folder / "funding-rejected.json").is_symlink(),
        "SLOT5_FUNDING_REJECTED_CAPTURE",
    )
    if isinstance(receipts["funding"], FundingPush):
        receipts["funding"].validate(scope(cfg, slot.instrument_type), label, bodies["funding"], at)
    prior = funding_reading(receipts["funding"], bodies["funding"])
    prior.validate(root.name, slot, at, label + ":mark")
    check_terms(prior, at)
    _require(not stale_at(prior, at), "SLOT5_FUNDING_PREPARATION_EXPIRED")
    bind_zkp_paper_market_v1(
        receipts, policy=policy, slot=slot, observed_unix=at, original_bodies=bodies
    )
    return prior, at


def _replay(root, cfg, slot, policy, now):
    reader = Slot5FundingReader(root.name, slot)
    reader.prepare_initial(root, cfg)
    folder = root.with_name(root.name + "-inputs")
    receipts, bodies, digest = _packet(folder, root.name + ":0", slot, policy)
    if isinstance(receipts["funding"], FundingPush):
        receipts["funding"].validate(
            scope(cfg, slot.instrument_type), root.name + ":0", bodies["funding"], now
        )
    market = bind_zkp_paper_market_v1(
        receipts,
        slot=slot,
        policy=policy,
        observed_unix=now,
        original_bodies=bodies,
        funding_reader=reader,
    )
    proof = dict(
        observed_unix=now,
        inputs_sha256=digest,
        prepared=cfg["paper_account_opening"][PIN],
        current=funding_reading(receipts["funding"], bodies["funding"]).reference(),
        funding_sha256=market.source_hashes["funding"],
        mark_sha256=market.source_hashes["mark"],
        **market.funding_evidence(),
    )
    return market, proof


def initial_proof(root, cfg, market):
    reconstructed, proof = _replay(root, cfg, market.slot, market.policy, market.observed_unix)
    _require(reconstructed == market, "SLOT5_FUNDING_MARKET_CHANGED")
    return proof


def require_fresh(market, now):
    """Enforce both ages again at the actual card, decision and simulated fill clocks."""
    selected = market.funding_selection
    if selected:
        check_terms(selected.selected, now)
        check_terms(selected.current, now)
        _require(not stale_at(selected.selected, now), "SLOT5_FUNDING_EXPIRED")
        selected.validate(market.slot, now, market.source_observations["mark"].pretrade_decision_id)
    else:
        current = funding_reading(
            market.source_observations["funding"], market.original_bodies["funding"]
        )
        check_terms(current, now)
        _require(not stale_at(current, now), "SLOT5_FUNDING_EXPIRED")
    _require(now >= market.observed_unix, "SLOT5_FUNDING_CLOCK_REGRESSED")


def verify_opening(root, profile):
    """Replay the initial decision at original knowledge time, before resume or acceptance."""
    from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1

    cfg = profile["ranked_config"]
    _require(
        "slot2_initial_funding_v1" not in profile
        and "slot2_prepared_funding_v1" not in cfg.get("paper_account_opening", {}),
        "SLOT5_FUNDING_FOREIGN_LANE",
    )
    if PIN not in cfg.get("paper_account_opening", {}):
        _require("prepared" not in profile.get(PROOF, {}), "SLOT5_FUNDING_PIN_MISSING")
        # A partial removal of the new contract cannot opt the session into legacy replay.
        if cfg.get("paper_account_opening"):
            entry = root.with_name(root.name + "-entry") / root.name
            for path, key in (
                (entry / "paper-opening-source.json", PIN),
                (entry / "cap24" / "LANE_5" / BINDING_RESULT_FILENAME, PIN),
                (root / "initial-result.json", RESULT),
            ):
                if path.exists() or path.is_symlink():
                    _require(key not in json.loads(_read(path)), "SLOT5_FUNDING_PIN_MISSING")
        return
    slot = read_recorded_paper_slot_v1(profile)
    _require(PROOF in profile, "SLOT5_FUNDING_PROOF_MISSING")
    proof = profile[PROOF]
    _require(json.loads(_read(root / "paper-profile.json")) == profile, "SLOT5_FUNDING_PROFILE")
    policy = load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[3])
    market, expected = _replay(root, cfg, slot, policy, proof["observed_unix"])
    _require(proof == expected, "SLOT5_FUNDING_PROOF_CHANGED")
    result = json.loads(_read(root / "initial-result.json"))
    _require(
        result.get(RESULT) == canonical_digest_v1(proof)
        and (
            (
                "source_hashes" in result
                and result["source_hashes"] == market.source_hashes
                and result["observed_unix"] == market.observed_unix
                and result.get("funding_selection") == proof.get("funding_selection")
            )
            or (
                "source_hashes" not in result
                and result.get("status") == "BLOCKED"
                and "funding_selection" not in result
            )
        ),
        "SLOT5_FUNDING_RESULT_CHANGED",
    )
