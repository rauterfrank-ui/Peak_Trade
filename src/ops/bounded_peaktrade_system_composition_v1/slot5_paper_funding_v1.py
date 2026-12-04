"""Session-local funding receipt selection for independent Slot 5 Paper."""

from .slot2_paper_funding_v1 import FundingSelection, Slot2FundingReader
from .zkp_paper_market_v1 import IndependentSlot5PaperV1


class Slot5FundingSelection(FundingSelection):
    def validate(self, slot, now, mark_request):
        self.current.validate(self.session, slot, now, mark_request)
        self.selected.validate(self.session, slot, now)
        if (
            not isinstance(slot, IndependentSlot5PaperV1)
            or slot.lane_id != "LANE_5"
            or slot.delivery_future
            or slot.native_id != self.native_id
            or self.current.receipt.pretrade_decision_id
            == self.selected.receipt.pretrade_decision_id
            or self.selected.received > self.current.received
            or self.selected.event_ms <= self.current.event_ms
            or now > self.deadline
            or self.selected.terms() != self.current.terms()
        ):
            raise ValueError("SLOT5_FUNDING_SELECTION_MISMATCH_OR_EXPIRED")

    def evidence(self):
        return dict(super().evidence(), lane="LANE_5")


class Slot5FundingReader(Slot2FundingReader):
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

    def _select(self, current, now):
        result = super()._select(current, now)
        if result is None:
            return None
        return Slot5FundingSelection(
            result.session, result.native_id, result.current, result.selected
        )
