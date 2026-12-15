"""Session-local comparison of two original public funding GETs for ranked Paper lane 2."""

import json
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)

from .paper_market_liquidity_v1 import _decimal, _one, _timestamp, validate_public_paper_sources_v1


_TERMS = (
    "instType",
    "instId",
    "method",
    "prevFundingTime",
    "fundingTime",
    "nextFundingTime",
)


@dataclass(frozen=True)
class FundingGet:
    receipt: FreshPretradeGetTransportResultV1
    body: bytes

    @property
    def received(self):
        return datetime.fromisoformat(
            self.receipt.acquired_at_utc.replace("Z", "+00:00")
        ).timestamp()

    @property
    def row(self):
        return _one(self.receipt.payload)

    @property
    def event_ms(self):
        return _timestamp(self.row)

    def terms(self):
        row = self.row
        return (
            tuple(row[k] for k in _TERMS),
            tuple(_decimal(row[k]) for k in ("fundingRate", "minFundingRate", "maxFundingRate")),
        )

    def validate(self, session, slot, now, mark_request=None):
        capture, sep, label = self.receipt.pretrade_decision_id.rpartition(":")
        if (
            not sep
            or label != "funding"
            or capture.rpartition(":")[0] != session
            or (mark_request is not None and mark_request != capture + ":mark")
            or sha256(self.body).hexdigest() != self.receipt.body_sha256
            or json.loads(self.body) != self.receipt.payload
        ):
            raise ValueError("SLOT2_FUNDING_CAPTURE_MISMATCH")
        validate_public_paper_sources_v1(
            {"funding": self.receipt},
            queries={"funding": ("/api/v5/public/funding-rate", {"instId": slot.native_id})},
            observed_unix=now,
        )
        row = _one(self.receipt.payload, slot.native_id)
        if row["instType"] != slot.instrument_type or self.event_ms / 1000 > self.received:
            raise ValueError("ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID")

    def reference(self):
        return dict(
            request_id=self.receipt.pretrade_decision_id,
            body_sha256=self.receipt.body_sha256,
            acquired_at_utc=self.receipt.acquired_at_utc,
            exchange_ms=self.event_ms,
            terms={
                key: self.row[key]
                for key in (*_TERMS, "fundingRate", "minFundingRate", "maxFundingRate")
            },
        )


@dataclass(frozen=True)
class FundingSelection:
    session: str
    native_id: str
    current: FundingGet
    selected: FundingGet

    @property
    def deadline(self):
        return min(self.selected.received + 15, self.selected.event_ms / 1000 + 180)

    def validate(self, slot, now, mark_request):
        self.current.validate(self.session, slot, now, mark_request)
        self.selected.validate(self.session, slot, now)
        if (
            slot.lane_id != "LANE_2"
            or slot.delivery_future
            or slot.native_id != self.native_id
            or self.current.receipt.pretrade_decision_id
            == self.selected.receipt.pretrade_decision_id
            or self.selected.received > self.current.received
            or self.selected.event_ms <= self.current.event_ms
            or now > self.deadline
            or self.selected.terms() != self.current.terms()
        ):
            raise ValueError("SLOT2_FUNDING_SELECTION_MISMATCH_OR_EXPIRED")

    def evidence(self):
        return dict(
            session=self.session,
            lane="LANE_2",
            native_id=self.native_id,
            current=self.current.reference(),
            selected=self.selected.reference(),
        )


class FundingAdmissionError(ValueError):
    def __init__(self, reason, comparison):
        super().__init__(reason)
        self.comparison = comparison


class Slot2FundingReader:
    def __init__(self, session, slot):
        if slot.lane_id != "LANE_2" or slot.delivery_future:
            raise ValueError("SLOT2_PAPER_FUNDING_INSTRUMENT_REQUIRED")
        self.session = session
        self.slot = slot
        self.latest = None

    def restore(self, root, now):
        """Rebuild the recent session context from its original GET receipts under the driver lock."""
        recent = []
        initial = root.with_name(root.name + "-inputs")
        for manifest in (initial / "receipts.json", *(root / "public").glob("*/receipts.json")):
            if not manifest.is_file():
                continue
            records = json.loads(manifest.read_bytes())
            if not {"funding", "mark"} <= records.keys():
                continue
            meta = dict(records["funding"])
            received = datetime.fromisoformat(
                meta["acquired_at_utc"].replace("Z", "+00:00")
            ).timestamp()
            if now - received > 15:
                continue
            poll = "0" if manifest.parent == initial else manifest.parent.name
            expected = f"{self.session}:{poll}"
            path = manifest.parent / "funding.json"
            if (
                root.name != self.session
                or received > now
                or path.resolve() != path
                or meta.pop("file") != str(path)
                or meta["pretrade_decision_id"] != expected + ":funding"
                or records["mark"]["pretrade_decision_id"] != expected + ":mark"
            ):
                raise ValueError("SLOT2_FUNDING_ARCHIVE_SCOPE_MISMATCH")
            body = path.read_bytes()
            get = FundingGet(
                FreshPretradeGetTransportResultV1(payload=json.loads(body), **meta), body
            )
            get.validate(self.session, self.slot, now, expected + ":mark")
            recent.append(get)
        for get in sorted(recent, key=lambda source: source.received):
            self._select(get, now)

    def choose(self, observations, bodies, now):
        receipt = observations["funding"]
        current = FundingGet(receipt, bodies["funding"])
        current.validate(self.session, self.slot, now, observations["mark"].pretrade_decision_id)
        return self._select(current, now)

    def _select(self, current, now):
        prior = self.latest
        if prior is not None and current.received < prior.received:
            raise ValueError("SLOT2_FUNDING_RECEIPT_CLOCK_REGRESSED")
        if prior is None or current.event_ms >= prior.event_ms:
            self.latest = current
            return None
        if prior.terms() != current.terms():
            # A change in the reported terms ends continuity with the prior period/rate.
            self.latest = None
            return None
        if now - prior.event_ms / 1000 > 180:
            return None
        if now - prior.received > 15:
            if current.received - current.event_ms / 1000 > 180:
                raise FundingAdmissionError(
                    "ZKP_PAPER_CAPTURE_OUTSIDE_OBSERVATION:funding",
                    dict(current=current.reference(), candidate=prior.reference()),
                )
            # The current GET can still pass its own ordinary admission.
            return None
        return FundingSelection(self.session, self.slot.native_id, current, prior)
