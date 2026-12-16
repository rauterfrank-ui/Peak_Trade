"""One independent session subscription. No retries of market packets or preparation."""

from time import monotonic
import logging
import sqlite3


class PaperFundingSession:
    """Rotate a failed subscription only on demand, on the serialized capture path."""

    def __init__(self, reader, config):
        self.reader = reader
        self.slot = reader.slot
        self.config = config
        self.original = reader.hints
        self.active = reader
        self.floor = 0
        self.retry_after = 0.0
        self.backoff = 1.0
        self.closed = False

    def close(self):
        self.closed = True
        # The driver's ExitStack owns the original connection.
        if self.active.hints is not self.original:
            self.active.hints.close()

    def restore(self, root, now):
        return self.active.restore(root, now)

    def choose(self, observations, bodies, now):
        from src.ops.opening_funding_ws_v1 import FundingPush

        source = observations["funding"]
        hints = self.active.hints
        if isinstance(source, FundingPush) and (
            self.closed or hints.stop.is_set() or source.generation != hints.generation
        ):
            raise ValueError("PAPER_FUNDING_GENERATION_ENDED")
        return self.active.choose(observations, bodies, now)

    def late_push(self, label, clock, receipt, body):
        """A push can arrive while a REST fallback is in flight. No extra GET."""
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
            FundingGet,
        )
        from src.ops.opening_funding_ws_v1 import FundingPush

        if isinstance(receipt, FundingPush) or not receipt.get_performed:
            return None
        current = FundingGet(receipt, body)
        try:
            now = clock()
            current.validate(self.original.root.name, self.slot, now, label + ":mark")
            if current.received - current.event_ms / 1000 <= 180:
                return None
            if self.slot.lane_id == "LANE_2":
                from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                    check_terms,
                )
            else:
                from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
                    check_terms,
                )
            check_terms(current, now)
        except (ValueError, KeyError, TypeError, ArithmeticError, IndexError):
            return None  # preserve original rejection and its evidence
        if not self.active.hints.pending:
            return None
        pair = self.current_push(label, clock)
        if pair is None or int(pair[0].payload["data"][0]["ts"]) <= current.event_ms:
            return None
        return pair

    def current_push(self, label, clock):
        old = self.active.hints
        if self.closed or (old.root / "STOP").exists():
            return None
        if old.stop.is_set():
            now = monotonic()
            if old.thread.is_alive() or now < self.retry_after:
                return None
            self.retry_after = now + self.backoff
            self.backoff = min(30.0, self.backoff * 2)
            self.floor = max(self.floor, old.high)
            # Recheck the journal and the original selection before opening another socket.
            try:
                new = type(old)(old.root, self.config, self.slot, old.scope["phase"])
                if new.scope != self.original.scope or new.generation == old.generation:
                    raise ValueError("PAPER_RECONNECT_SCOPE")
                reader = type(self.reader)(self.reader.reader, new)
                new.start()
            except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
                logging.getLogger(__name__).warning(
                    "Paper funding reconnect: %s", type(exc).__name__
                )
                return None
            self.active = reader
            # The next packet can use the new subscription. Never wait for its handshake here.
            return None
        pair = self.active.current_push(label, clock)
        if pair is not None:
            push, _ = pair
            if int(push.payload["data"][0]["ts"]) <= self.floor:
                return None
            self.backoff = 1.0
        return pair
