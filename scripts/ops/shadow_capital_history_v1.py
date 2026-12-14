"""Branch B child of a verified Shadow packet. Never upgrade historical evidence."""

from decimal import Decimal
from pathlib import Path
import json

from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.prepare_scheduled_learning_v1 import _read
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


class ShadowCapitalHistory:
    """Consume the same pinned stream as the parent. Publish only after its full verification."""

    slot: int
    field: str
    model: str
    marker: str
    guard: str

    def _book(self, manifest):
        raise NotImplementedError

    def _continuity(self, session):
        return {}

    def __init__(self):
        self.book = None
        self.error = None
        self.missing = 0
        self.events = []
        self.last = None
        self.integral = Decimal(0)
        self.occupied_seconds = Decimal(0)

    def observe(self, cycle, evidence):
        if self.error:
            return
        if self.field not in cycle:
            self.missing += 1
            return
        try:
            if self.book is None:
                self.book = self._book(_read(evidence / "session_manifest.json"))
            event = cycle[self.field]
            expected = self.book.advance(cycle)
            require(digest(event) == digest(expected), "B_CAPITAL_EVENT_CHANGED")
            now = self.book.time
            if self.last is None:
                self.start = now
            else:
                elapsed = now - Decimal(self.last["effective_at"])
                held = Decimal(self.last["after"])
                if held:
                    self.occupied_seconds += elapsed
                    self.integral += held * elapsed
            self.last = expected
            if expected["fill"]:
                self.events.append(expected)
        except Exception:
            # Poison this measurement only. The parent still checks the entire manifest.
            self.error = "B_CAPITAL_EVENT_UNVERIFIED"

    def child(self, parent, run):
        require(not self.error, self.error)
        require(self.book is not None, "NO_RESERVATION_HISTORY")
        require(not self.missing and self.last is not None, "B_CAPITAL_INCOMPLETE")
        packet = parent["packet"]
        source = packet["source"]
        session = run.session(self.slot)
        assignment = self.book.assignment
        profile = json.loads(
            (
                Path(__file__).resolve().parents[2]
                / f"docs/ops/specs/B_CAPITAL_LANE_{self.slot}_V1.json"
            ).read_bytes()
        )
        profile.pop("example")
        require(
            profile["contract_id"] == f"B_CAPITAL_LANE_{self.slot}_V1"
            and profile["phase"] == "OFFLINE_SIMULATION_ONLY"
            and profile["model"] == self.model
            and profile["clock"] == "BRIDGE_RETURN_UNIX"
            and profile["measurement"] == "B_CAPITAL_TIME_V1"
            and profile["authority"] == packet["authority"] == "NONE"
            and profile["lane"] == assignment["lane_id"] == f"LANE_{self.slot}"
            and profile["guard"] == self.guard
            and profile["source_marker"] == self.marker
            and packet["identity"] == dict(profile["parent"], session=session, run=run.identity())
            and packet["revision"] == run.sha
            and source["kind"] == profile["source_kind"] == "SHADOW_DECISION_INPUTS"
            and self.book.session == session
            and assignment["canonical_instrument_id"] == packet["instrument"]
            and assignment["venue_native_id"] == packet["native"]
            and assignment["selection_digest"] == source["selection"]
            and digest(packet) == parent["content_digest"]
            and digest(packet["identity"]) == parent["key"],
            "B_CAPITAL_PARENT_MISMATCH",
        )
        require(self.events, "NO_FILL")
        require(
            Decimal(str(source["started_at"]))
            <= self.start
            <= self.book.time
            <= Decimal(str(packet["returned_at"])),
            "B_CAPITAL_CLOCK",
        )
        actions = {
            "ENTRY": "RESERVE",
            "REENTRY": "RESERVE",
            "CLOSE": "RELEASE_CONFIRMED_EXIT",
            "REDUCE": "REDUCE_KEEP_HOLD",
            "NET_REVERSAL": "REPLACE",
        }
        fills = [o for o in source["observations"] if o["simulated_fill"]]
        require(len(self.events) == len(fills), "B_CAPITAL_FILL_COUNT")
        for event, observation in zip(self.events, fills, strict=True):
            action = observation["position_action"]
            require(
                event["reason"] == actions[action["kind"]]
                and event["lane"] == action["lane"]
                and event["fill"] == action["fill_id"]
                and event["cycle"] == action["bridge_cycle_id"]
                and event["portfolio"] == observation["portfolio_ref"],
                "B_CAPITAL_ACTION_MISMATCH",
            )
        identity = dict(
            parent_key=parent["key"],
            parent_digest=parent["content_digest"],
            contract=profile["contract_id"],
            profile_digest=digest(profile),
            model=self.model,
            lane=f"LANE_{self.slot}",
            session=session,
            measurement=profile["measurement"],
            clock=profile["clock"],
            start=str(self.start),
            end=str(self.book.time),
            manifest=source["manifest"],
            **self._continuity(session),
        )
        measurement = dict(
            identity=identity,
            authority="NONE",
            scope=profile["phase"],
            returned_at=packet["returned_at"],
            currency=self.book.currency,
            events=self.events,
            last_checkpoint=self.last,
            occupied_seconds=str(self.occupied_seconds),
            simulated_bound_capital_hours=str(self.integral / 3600),
            right_censored=self.book.active is not None,
        )
        return dict(key=digest(identity), packet=measurement, content_digest=digest(measurement))
