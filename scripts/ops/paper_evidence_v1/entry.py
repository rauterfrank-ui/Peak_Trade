"""Measured entry on the assigned account. The host clock remains authoritative."""

from dataclasses import replace
from scripts.ops.offline_paper_cycle_v1 import _Entry, paper, require
from .host import Capture, current


class HostEntry(_Entry):
    def validate(self):
        owner = current()
        require(
            type(owner) is Capture
            and owner.pending
            and owner.model is self.model
            and type(self.session) is paper.ZkpPaperEntryV1
            and owner.limit == self.limit,
            "PAPER_ACCOUNT",
        )
        owner.validate(self.session, self.sample.market)
        return owner

    def prepare(self, inp, card, review):
        self.validate()
        from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

        lane = self.session.slot.lane_id
        cut = review_entry_cards_v1({lane: card}, now=self.sample.reviewed)[lane]
        cut["card_version"] = self.version["version"]
        require(
            self.sample.reviewed <= review["observed_unix"]
            and all(k == "observed_unix" or review.get(k) == v for k, v in cut.items()),
            "CARD_DRIFT",
        )
        bound = super().prepare(inp, card, cut)
        if "paper_comparison" in cut:
            review["paper_comparison"] = cut["paper_comparison"]
        return bound

    def verify(self, session, cycle, fill, evidence, clock):
        owner = self.validate()
        require(
            self.proof and self.model is not None and owner.release.current(fill.event_time_unix),
            "PREVIEW",
        )
        # Only the actual host may supply the later execution timestamp.
        estimate, *rest = self.proof
        require(
            estimate.event_time_unix == self.sample.reviewed <= fill.event_time_unix,
            "EXECUTION_TIME",
        )
        self.proof = (replace(estimate, event_time_unix=fill.event_time_unix), *rest)
        super().verify(session, cycle, fill, evidence, clock)
        evidence["measured_paper"].update(order=owner.key, input=owner.pending)
        self.validate()
