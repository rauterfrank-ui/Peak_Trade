"""One prepared Shadow 4 session, including its verified replay exactly once."""

from hashlib import sha256
import json

from scripts.ops.shadow_capital_history_v1 import ShadowCapitalHistory
from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.prepare_scheduled_learning_v1 import _regular
from src.ops.shadow_slot4_capital_v1 import FIELD, MODEL, ShadowSlot4Capital


class Slot4CapitalHistory(ShadowCapitalHistory):
    slot = 4
    field = FIELD
    model = MODEL
    marker = "prepared_slot4_session"
    guard = "VERIFIED_PREFIX_ON_RESUME"

    def __init__(self):
        super().__init__()
        self.link = self.boundary = self.last_fill = None
        self.verified_segment = None
        self.bound_evidence = None

    def _book(self, manifest):
        return ShadowSlot4Capital(manifest["n5_assignment"], manifest["session_id"])

    def bind(self, evidence, pins):
        # Only _shadow may supply a successor, after shadow_evidence checked both trees.
        try:
            path = evidence / "slot4_restart_origin.json"
            if self.verified_segment is not None or path.name in pins or path.exists():
                raw = _regular(path).read_bytes()
                require(
                    self.verified_segment == evidence
                    and sha256(raw).hexdigest() == pins[path.name],
                    "B_SLOT4_PREFIX_REQUIRED",
                )
                link = json.loads(raw)
                require(
                    type(link["count"]) is int
                    and link["count"] > 0
                    and link["observation_root"] == str(evidence),
                    "B_SLOT4_PREFIX_INVALID",
                )
                self.link = link
            self.bound_evidence = evidence
        except Exception:
            self.error = "B_SLOT4_PREFIX_UNVERIFIED"

    def observe(self, cycle, evidence):
        if self.error:
            return
        if self.bound_evidence != evidence:
            self.error = "B_SLOT4_SOURCE_UNBOUND"
            return
        super().observe(cycle, evidence)
        if self.error or self.last is None:
            return
        if self.last["fill"]:
            self.last_fill = self.last["fill"]
        if self.link and self.last["sequence"] == self.link["count"]:
            self.boundary = dict(
                checkpoint=self.last["event_digest"],
                active_id=self.last["active_id"],
                held=self.last["after"],
                last_fill=self.last_fill,
            )

    def _continuity(self, session):
        if self.link is None:
            return {}
        link = self.link
        require(
            self.boundary
            and link["original_session"] == session
            and self.boundary["last_fill"] == link["last_fill"]
            and self.book.sequence > link["count"]
            and self.book.time <= link["original_deadline"],
            "B_SLOT4_PREFIX_MISMATCH",
        )
        return dict(
            restart=dict(
                **self.boundary,
                count=link["count"],
                prefix_sha256=link["prefix_sha256"],
                ddo_prefix_sha256=link["ddo_prefix_sha256"],
            )
        )
