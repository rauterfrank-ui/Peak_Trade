"""Session-local funding receipt selection for independent Slot 5 Paper."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re

from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from .slot2_paper_funding_v1 import FundingGet, FundingSelection
from .paper_funding_source_v1 import PaperSessionFundingReader, funding_reading, read_opening_bytes
from .zkp_paper_market_v1 import IndependentSlot5PaperV1


PIN = "slot5_funding_receipts_sha256"
PROOF = "slot5_initial_funding_v1"


def _read(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("SLOT5_FUNDING_UNSAFE_PATH")
    return read_opening_bytes(path)


def _get(folder, raw, capture):
    records = json.loads(raw)

    def receipt(name):
        meta = records[name]
        path = folder / (name + ".json")
        if meta.pop("file") != str(path) or meta["pretrade_decision_id"] != capture + ":" + name:
            raise ValueError("SLOT5_FUNDING_CAPTURE_SCOPE")
        body = _read(path)
        if sha256(body).hexdigest() != meta["body_sha256"]:
            raise ValueError("SLOT5_FUNDING_SOURCE_CHANGED")
        return FreshPretradeGetTransportResultV1(**meta, payload=json.loads(body)), body

    return FundingGet(*receipt("funding")), receipt("mark")[0]


def _prepared(root, config, slot):
    from .paper_account_opening_v1 import read_paper_opening_receipt_v1

    source = config["paper_account_opening"]
    folder = Path(source["market_dir"])
    entry = root.with_name(root.name + "-entry") / root.name
    if (
        root.name != config["session_id"]
        or root.name != config["independent_slot5_session"]
        or config["lane"] != "LANE_5"
        or config["surface"] != "PAPER_EXCHANGE"
        or config["native_instrument_id"] != slot.native_id
        or config["canonical_instrument_id"] != slot.instrument_id
        or source["path"] != str(entry / "paper-opening.json")
        or folder.parent != entry
        or not re.fullmatch(r"opening-market-[0-9]{8}T[0-9]{12}Z", folder.name)
        or json.loads(_read(entry / "paper-opening-source.json")) != source
    ):
        raise ValueError("SLOT5_FUNDING_OPENING_SCOPE")
    opened = read_paper_opening_receipt_v1(config)
    raw = _read(folder / "receipts.json")
    if sha256(raw).hexdigest() != source[PIN]:
        raise ValueError("SLOT5_FUNDING_RECEIPTS_CHANGED")
    capture = root.name + ":slot5-opening-" + folder.name.removeprefix("opening-market-")
    prior, mark = _get(folder, raw, capture)
    at = opened["observed_at_unix"]
    prior.validate(root.name, slot, at, mark.pretrade_decision_id)
    if prior.received - prior.event_ms / 1000 > 180:
        raise ValueError("SLOT5_FUNDING_OPENING_STALE")
    return prior, at


class Slot5FundingSelection(FundingSelection):
    def validate(self, slot, now, mark_request):
        with _slot5_errors():
            self.current.validate(self.session, slot, now, mark_request)
            self.selected.validate(self.session, slot, now)
        if (
            not isinstance(slot, IndependentSlot5PaperV1)
            or slot.lane_id != "LANE_5"
            or slot.delivery_future
            or slot.native_id != self.native_id
            or self.current.receipt.pretrade_decision_id
            == self.selected.receipt.pretrade_decision_id
            or (
                self.selected.receipt.pretrade_decision_id.startswith(
                    self.session + ":slot5-opening-"
                )
                and self.current.receipt.pretrade_decision_id != self.session + ":0:funding"
            )
            or self.selected.received > self.current.received
            or self.selected.event_ms <= self.current.event_ms
            or now > self.deadline
            or self.selected.terms() != self.current.terms()
        ):
            raise ValueError("SLOT5_FUNDING_SELECTION_MISMATCH_OR_EXPIRED")

    def evidence(self):
        return dict(super().evidence(), lane="LANE_5")


@contextmanager
def _slot5_errors():
    """Keep the original calculation and exception types for non-lane-specific failures."""
    try:
        yield
    except ValueError as exc:
        if str(exc).startswith("SLOT2_FUNDING_"):
            raise ValueError("SLOT5_" + str(exc).removeprefix("SLOT2_")) from exc
        raise


class Slot5FundingReader(PaperSessionFundingReader):
    def __init__(self, session, slot):
        if (
            not isinstance(slot, IndependentSlot5PaperV1)
            or slot.lane_id != "LANE_5"
            or slot.delivery_future
        ):
            raise ValueError("SLOT5_PAPER_FUNDING_INSTRUMENT_REQUIRED")
        self.session = session
        self.slot = slot
        self.latest = None
        self._opening = None
        self._strict = False

    def restore(self, root, now):
        if root.name != self.session or root.resolve() != root:
            raise ValueError("SLOT5_FUNDING_ARCHIVE_SCOPE_MISMATCH")
        with _slot5_errors():
            super().restore(root, now)

    def prepare_initial(self, root, config):
        pointer = config.get("paper_account_opening", {})
        if "slot2_prepared_funding_v1" in pointer or (
            "slot5_prepared_funding_v1" in pointer and PIN not in pointer
        ):
            raise ValueError("SLOT5_FUNDING_PIN_MISMATCH")
        if PIN in pointer:
            if self.latest is not None or self._opening is not None or root.name != self.session:
                raise ValueError("SLOT5_FUNDING_ALREADY_ACTIVE")
            from . import slot5_paper_opening_v1 as opening

            self._strict = opening.PIN in config["paper_account_opening"]
            if self._strict:
                from .zkp_paper_market_v1 import load_paper_liquidity_policy_v1

                policy = load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[3])
                self._opening = opening.read_prepared(root, config, self.slot, policy)
            else:
                self._opening = _prepared(root, config, self.slot)

    def choose(self, observations, bodies, now):
        # Preparation is never installed as ongoing session history.
        opening, self._opening = self._opening, None
        if (
            self._strict
            and opening is None
            and observations["mark"].pretrade_decision_id == self.session + ":0:mark"
        ):
            raise ValueError("SLOT5_FUNDING_ALREADY_CONSUMED")
        with _slot5_errors():
            result = super().choose(observations, bodies, now)
        if opening is None:
            return result
        prior, at = opening
        from src.ops.opening_funding_ws_v1 import FundingPush

        current = (
            funding_reading(observations["funding"], bodies["funding"])
            if isinstance(observations["funding"], FundingPush)
            else self.latest
        )
        if (
            current.receipt.pretrade_decision_id != self.session + ":0:funding"
            or current.received < at
        ):
            raise ValueError("SLOT5_FUNDING_START_SCOPE")
        if self._strict:
            from .slot5_paper_opening_v1 import check_terms, stale_at

            check_terms(current, now)
            if current.event_ms == prior.event_ms and current.terms() != prior.terms():
                raise ValueError("SLOT5_FUNDING_CONFLICT")
            if not stale_at(current, current.received):
                if stale_at(current, now):
                    raise ValueError("SLOT5_FUNDING_START_EXPIRED")
                return None
            if prior.received >= current.received or stale_at(prior, now):
                raise ValueError("SLOT5_FUNDING_PREPARATION_EXPIRED")
            check_terms(prior, now)
        elif current.received - current.event_ms / 1000 <= 180:
            return None
        if isinstance(prior.receipt, FundingPush):
            raise ValueError("SLOT5_INITIAL_STALE_FALLBACK")
        choice = Slot5FundingSelection(
            self.session, self.slot.native_id, current, FundingGet(prior.receipt, prior.body)
        )
        choice.validate(self.slot, now, observations["mark"].pretrade_decision_id)
        return choice

    def _select(self, current, now):
        result = super()._select(current, now)
        if result is None:
            return None
        return Slot5FundingSelection(
            result.session, result.native_id, result.current, result.selected
        )


def initial_proof(market):
    current = (
        market.funding_selection.current
        if market.funding_selection
        else funding_reading(
            market.source_observations["funding"], market.original_bodies["funding"]
        )
    )
    return {
        "current": current.reference(),
        "observed_unix": market.observed_unix,
        "funding_sha256": market.source_hashes["funding"],
        **market.funding_evidence(),
    }


def verify_initial(root, profile):
    """Cold read at original knowledge time. Never seed the next poll or settlement."""
    from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1

    cfg = profile["ranked_config"]
    from . import slot5_paper_opening_v1 as opening

    opening.verify_opening(root, profile)
    if opening.PIN in cfg.get("paper_account_opening", {}):
        return
    if PIN not in cfg.get("paper_account_opening", {}):
        if PROOF in profile:
            raise ValueError("SLOT5_FUNDING_PIN_MISSING")
        return
    slot = read_recorded_paper_slot_v1(profile)
    reader = Slot5FundingReader(root.name, slot)
    reader.prepare_initial(root, cfg)
    folder = root.with_name(root.name + "-inputs")
    current, mark = _get(folder, _read(folder / "receipts.json"), root.name + ":0")
    proof = profile[PROOF]
    now = proof["observed_unix"]
    selected = reader.choose(
        {"funding": current.receipt, "mark": mark}, {"funding": current.body}, now
    )
    used = selected.selected if selected else current
    expected = dict(
        current=current.reference(), observed_unix=now, funding_sha256=used.receipt.body_sha256
    )
    if selected:
        expected["funding_selection"] = selected.evidence()
    if proof != expected:
        raise ValueError("SLOT5_FUNDING_READBACK_CHANGED")
    path = root / "initial-result.json"
    if not path.exists() and not path.is_symlink():
        if (root / "opening-fill.json").exists():
            raise ValueError("SLOT5_FUNDING_RESULT_MISSING")
        return
    result = json.loads(_read(path))
    if "source_hashes" not in result:
        if result.get("status") != "BLOCKED" or "funding_selection" in result:
            raise ValueError("SLOT5_FUNDING_RESULT_INCOMPLETE")
        return
    if (
        result["source_hashes"]["funding"] != proof["funding_sha256"]
        or result["source_hashes"]["mark"] != mark.body_sha256
        or result["observed_unix"] != now
        or result.get("funding_selection") != proof.get("funding_selection")
    ):
        raise ValueError("SLOT5_FUNDING_RESULT_CHANGED")
