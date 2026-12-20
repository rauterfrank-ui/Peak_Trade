"""Typed current funding and the separate session-local REST fallback history."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from src.ops.opening_funding_ws_v1 import FundingPush, check_paper, restore_receipt
from .paper_market_liquidity_v1 import _decimal, _one, _timestamp
from .slot2_paper_funding_v1 import FundingGet, Slot2FundingReader, _TERMS


# The offline replay observes the files selected by the original reader.
# Live preparation and funding selection have no learning dependency.
_opening_observer = ContextVar("paper_opening_observer", default=None)


@contextmanager
def observe_opening_sources(observer):
    token = _opening_observer.set(observer)
    try:
        yield
    finally:
        _opening_observer.reset(token)


def read_opening_bytes(path):
    observer = _opening_observer.get()
    if observer is not None:
        observer(path)
    return path.read_bytes()


@dataclass(frozen=True)
class PushReading:
    receipt: FundingPush
    body: bytes

    @property
    def received(self):
        return self.receipt.received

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
        self.receipt.validate(check_paper(self.receipt, slot, session), capture, self.body, now)

    def reference(self):
        return dict(
            source="WEBSOCKET",
            generation=self.receipt.generation,
            known_at=self.receipt.known,
            scope=self.receipt.scope,
            request_id=self.receipt.pretrade_decision_id,
            body_sha256=self.receipt.body_sha256,
            acquired_at_utc=self.receipt.acquired_at_utc,
            exchange_ms=self.event_ms,
            terms={
                key: self.row[key]
                for key in (*_TERMS, "fundingRate", "minFundingRate", "maxFundingRate")
            },
        )


def funding_reading(receipt, body) -> FundingGet | PushReading:
    if isinstance(receipt, FundingPush):
        return PushReading(receipt, body)
    return FundingGet(receipt, body)


class PaperSessionFundingReader(Slot2FundingReader):
    """Keep pushes out of the frozen REST comparison, including after a restart."""

    def restore(self, root, now):
        """Rebuild the recent session context from the original REST and WebSocket receipts under the driver lock."""
        recent = []
        last_push_through = None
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
            source = restore_receipt("funding", meta, body)
            if isinstance(source, FundingPush):
                # A push clears the REST cache in choose(). Honour the same boundary
                # on cold replay, even when the push served several captures.
                source.validate(
                    check_paper(source, self.slot, self.session), expected, body, source.known
                )
                mark = datetime.fromisoformat(
                    records["mark"]["acquired_at_utc"].replace("Z", "+00:00")
                )
                if mark.utcoffset() is None or max(mark.timestamp(), source.known) > now:
                    raise ValueError("SLOT2_FUNDING_ARCHIVE_SCOPE_MISMATCH")
                last_push_through = max(last_push_through or 0, mark.timestamp(), source.known)
                continue
            get = FundingGet(source, body)
            get.validate(self.session, self.slot, now, expected + ":mark")
            recent.append(get)
        if last_push_through is not None:
            self.latest = None
            recent = [r for r in recent if r.received > last_push_through]
        for get in sorted(recent, key=lambda source: source.received):
            self._select(get, now)

    def choose(self, observations, bodies, now):
        receipt = observations["funding"]
        if isinstance(receipt, FundingPush):
            current = PushReading(receipt, bodies["funding"])
            current.validate(
                self.session, self.slot, now, observations["mark"].pretrade_decision_id
            )
            self.latest = None
            return None
        return super().choose(observations, bodies, now)
