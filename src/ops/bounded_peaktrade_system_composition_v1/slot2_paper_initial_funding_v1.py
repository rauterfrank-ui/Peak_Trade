"""One-shot funding handoff for independent Paper 2. Never seed polls with preparation."""

from dataclasses import dataclass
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
from .slot2_paper_funding_v1 import FundingGet, FundingSelection
from .paper_funding_source_v1 import PaperSessionFundingReader, funding_reading, read_opening_bytes
from .zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)

PIN = "slot2_prepared_funding_v1"
PROOF = "slot2_initial_funding_v1"
RESULT = "slot2_initial_funding_digest"


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _read(path):
    _require(
        path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
        "SLOT2_INITIAL_UNSAFE_PATH",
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
        raise ValueError("SLOT2_OPENING_INVALID_RATE") from exc
    previous, due, following = (
        _timestamp(row, name) for name in ("prevFundingTime", "fundingTime", "nextFundingTime")
    )
    used = Decimal(str(now)) * 1000
    received = Decimal(str(funding.received)) * 1000
    _require(
        row["method"] == "current_period"
        and floor <= min(rate, 0) <= max(rate, 0) <= cap
        and previous <= used < due < following
        and funding.event_ms <= received <= used <= received + 15000,
        "SLOT2_OPENING_TERMS_OR_CLOCK",
    )


def stale_at(funding, now):
    return Decimal(str(now)) * 1000 - funding.event_ms > 180000


def _packet(folder, label, slot, policy):
    raw = _read(folder / "receipts.json")
    records = json.loads(raw)
    queries = zkp_public_queries_v1(policy.adv_days, slot=slot)
    _require(records.keys() == queries.keys(), "SLOT2_INITIAL_INCOMPLETE")
    receipts, bodies = {}, {}
    for name, meta in records.items():
        path = folder / (name + ".json")
        _require(
            meta.pop("file") == str(path) and meta["pretrade_decision_id"] == label + ":" + name,
            "SLOT2_INITIAL_CAPTURE_SCOPE",
        )
        body = _read(path)
        _require(sha256(body).hexdigest() == meta["body_sha256"], "SLOT2_INITIAL_BODY_CHANGED")
        receipts[name] = restore_receipt(name, meta, body)
        bodies[name] = body
    return receipts, bodies, sha256(raw).hexdigest()


def read_prepared(root, cfg, slot, policy):
    entry = root.with_name(root.name + "-entry") / root.name
    source = cfg["paper_account_opening"]
    folder = Path(source["market_dir"])
    cap = entry / "cap24" / "LANE_2"
    _require(
        cfg["session_id"] == root.name
        and slot.lane_id == cfg["lane"] == "LANE_2"
        and cfg["surface"] == "PAPER_EXCHANGE"
        and cfg["authority"] == "NONE"
        and cfg["native_instrument_id"] == slot.native_id
        and cfg["canonical_instrument_id"] == slot.instrument_id
        and not slot.delivery_future
        and folder.parent == entry
        and re.fullmatch(r"opening-market-[0-9]{8}T[0-9]{12}Z", folder.name)
        and source["path"] == str(entry / "paper-opening.json")
        and cfg["paper_cap24"]["root"] == str(cap)
        and json.loads(_read(entry / "slot-gebunden.json")) == cfg
        and json.loads(_read(entry / "paper-opening-source.json")) == source,
        "SLOT2_INITIAL_OPENING_SCOPE",
    )
    opened = json.loads(_read(Path(source["path"])))
    _require(opened == read_paper_opening_receipt_v1(cfg), "SLOT2_INITIAL_ACCOUNT_CHANGED")
    at = opened["observed_at_unix"]
    label = root.name + ":slot2-v1-opening-" + folder.name.removeprefix("opening-market-")
    receipts, bodies, digest = _packet(folder, label, slot, policy)
    result = json.loads(_read(cap / BINDING_RESULT_FILENAME))
    _require(
        source[PIN] == result[PIN] == dict(account_digest=source["digest"], receipts_sha256=digest)
        and canonical_digest_v1(result) == cfg["paper_cap24"]["result_digest"]
        and result["session_id"] == root.name
        and result["lane"] == slot.lane_id
        and result["paper_opening_digest"] == source["digest"]
        and result["mark_source"] == str(folder / "mark.json")
        and result["mark_body_sha256"] == receipts["mark"].body_sha256
        and opened["fx_source_sha256"] == receipts["usdc-index"].body_sha256,
        "SLOT2_INITIAL_PREPARATION_CHANGED",
    )
    _require(not (folder / "funding-rejected.json").exists(), "SLOT2_INITIAL_REJECTED_CAPTURE")
    if isinstance(receipts["funding"], FundingPush):
        receipts["funding"].validate(scope(cfg, slot.instrument_type), label, bodies["funding"], at)
    prior = funding_reading(receipts["funding"], bodies["funding"])
    prior.validate(root.name, slot, at, label + ":mark")
    check_terms(prior, at)
    _require(not stale_at(prior, at), "SLOT2_INITIAL_PREPARATION_EXPIRED")
    bind_zkp_paper_market_v1(
        receipts, policy=policy, slot=slot, observed_unix=at, original_bodies=bodies
    )
    return prior, at


@dataclass(frozen=True)
class InitialSelection(FundingSelection):
    opened_at: float

    def validate(self, slot, now, mark_request):
        super().validate(slot, now, mark_request)
        _require(
            mark_request == self.session + ":0:mark"
            and self.selected.receipt.pretrade_decision_id.startswith(
                self.session + ":slot2-v1-opening-"
            )
            and self.selected.received <= self.opened_at <= self.current.received
            and self.selected.received < self.current.received
            and stale_at(self.current, self.current.received)
            and not stale_at(self.selected, now),
            "SLOT2_INITIAL_REPLACEMENT_FORBIDDEN",
        )
        check_terms(self.current, now)
        check_terms(self.selected, now)


class Slot2StartReader(PaperSessionFundingReader):
    def __init__(self, root, cfg, slot, policy):
        super().__init__(root.name, slot)
        self._opening = read_prepared(root, cfg, slot, policy)

    def choose(self, observations, bodies, now):
        opening, self._opening = self._opening, None
        mark = observations["mark"].pretrade_decision_id
        if opening is None:
            _require(mark != self.session + ":0:mark", "SLOT2_INITIAL_ALREADY_CONSUMED")
            return super().choose(observations, bodies, now)
        prior, at = opening
        current = funding_reading(observations["funding"], bodies["funding"])
        current.validate(self.session, self.slot, now, mark)
        _require(
            mark == self.session + ":0:mark"
            and at <= current.received
            and (current.event_ms != prior.event_ms or current.terms() == prior.terms()),
            "SLOT2_INITIAL_CLOCK_OR_TERMS_CONFLICT",
        )
        check_terms(current, now)
        # Match restore(): only the actual :0 GET belongs to the subsequent poll history.
        self.latest = (
            None
            if isinstance(current.receipt, FundingPush)
            else FundingGet(current.receipt, current.body)
        )
        if not stale_at(current, now):
            return None
        _require(not isinstance(prior.receipt, FundingPush), "SLOT2_INITIAL_STALE_FALLBACK")
        choice = InitialSelection(
            self.session,
            self.slot.native_id,
            self.latest,
            FundingGet(prior.receipt, prior.body),
            at,
        )
        choice.validate(self.slot, now, mark)
        return choice


def _replay(root, cfg, slot, policy, now):
    reader = Slot2StartReader(root, cfg, slot, policy)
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
    _require(reconstructed == market, "SLOT2_INITIAL_MARKET_CHANGED")
    return proof


def require_fresh(market, now):
    """Enforce both ages again at the actual card, decision and simulated fill clocks."""
    selected = market.funding_selection
    if selected:
        selected.validate(market.slot, now, market.source_observations["mark"].pretrade_decision_id)
    else:
        current = funding_reading(
            market.source_observations["funding"], market.original_bodies["funding"]
        )
        check_terms(current, now)
        _require(not stale_at(current, now), "SLOT2_INITIAL_EXPIRED")
    _require(now >= market.observed_unix, "SLOT2_INITIAL_CLOCK_REGRESSED")


def verify_initial(root, profile):
    """Replay the initial decision at original knowledge time, before resume or acceptance."""
    from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1

    cfg = profile["ranked_config"]
    if PIN not in cfg.get("paper_account_opening", {}):
        _require(PROOF not in profile, "SLOT2_INITIAL_PIN_MISSING")
        # A partial removal of the new contract cannot opt the session into legacy replay.
        if cfg.get("paper_account_opening"):
            entry = root.with_name(root.name + "-entry") / root.name
            for path, key in (
                (entry / "paper-opening-source.json", PIN),
                (entry / "cap24" / "LANE_2" / BINDING_RESULT_FILENAME, PIN),
                (root / "initial-result.json", RESULT),
            ):
                if path.exists() or path.is_symlink():
                    _require(key not in json.loads(_read(path)), "SLOT2_INITIAL_PIN_MISSING")
        return
    slot = read_recorded_paper_slot_v1(profile)
    _require(PROOF in profile, "SLOT2_INITIAL_PROOF_MISSING")
    proof = profile[PROOF]
    _require(json.loads(_read(root / "paper-profile.json")) == profile, "SLOT2_INITIAL_PROFILE")
    policy = load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[3])
    market, expected = _replay(root, cfg, slot, policy, proof["observed_unix"])
    _require(proof == expected, "SLOT2_INITIAL_PROOF_CHANGED")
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
        "SLOT2_INITIAL_RESULT_CHANGED",
    )
