"""One killable public GET worker per prepared Shadow 4 session.

Only the Python interpreter and the checked public fetcher survive a complete
capture. Transport pacing, retries, budgets, clock and durable facts stay in
the original owners. The child cannot start a request on its own.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from multiprocessing import get_context
from src.ops.shadow_slot4_market_binding_v1 import profile_bytes, profile_digest
import re
from time import monotonic
from urllib.parse import urlencode
from uuid import uuid4

from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_HOST,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportError,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
    NetworkBoundaryError,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_observation_scope_v1,
    ranked_shadow_scope_v1,
    swap_queries_v1,
)
from src.ops.shadow_slot1_capture_deadline_v1 import CaptureExpired, RankedShadowCapture

_ACTIVE = ContextVar("shadow4_market_worker", default=None)
# Cold imports can exceed 28 s under background scheduling. This cap never
# extends the session, a recovery window or the five-second market deadline.
STARTUP_SECONDS = 60.0


class WorkerStarting(Exception):
    """No market capture yet. Return to stop, duration, lock and heartbeat checks."""


class WorkerUnavailable(RuntimeError):
    """The local transport could not start. No price request has been sent."""


def _require(ok):
    if not ok:
        raise NetworkBoundaryError("SHADOW_SLOT4_WORKER_BINDING_INVALID")


def _identity(bound):
    try:
        digest = profile_digest(bound)
    except (OSError, ValueError) as exc:
        raise NetworkBoundaryError("SHADOW_SLOT4_WORKER_BINDING_INVALID") from exc
    return (bound.session, bound.component, bound.revision, digest, bound.instrument.native_id)


def _serve(pipe, profile, identity, generation):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.real_http_fetcher_v1 import (
        make_real_eea_public_md_fetcher_v1,
    )

    with pipe, ranked_shadow_observation_scope_v1(profile) as bound:
        _require(bound is not None and _identity(bound) == identity)
        i = bound.assignment.instrument
        routes = swap_queries_v1(
            i.venue_native_inst_id,
            f"{i.base_currency}-{i.quote_currency}",
            instrument_type=i.instrument_type,
        )
        pipe.send(("ready", generation, identity))
        options = None
        sequence = 0
        while True:
            try:
                ticket, source, requested, args = pipe.recv()
            except EOFError:
                return
            sequence += 1
            _require(ticket == (generation, sequence) and source in routes)
            path, query = routes[source]
            _require(
                args[0] == f"https://{CANONICAL_HOST}{path}?{urlencode(query)}"
                and args[1] == "GET"
                and requested["venue_instrument_id"] == identity[-1]
                and not requested["candidate_last"]
                and requested["resolve_private_check"]
            )
            if options is None:
                options = requested
                fetch, telemetry = make_real_eea_public_md_fetcher_v1(**options)
            _require(options == requested)
            # The canonical fetcher checks the current on-disk generation and
            # network boundary again for every call, including retries.
            try:
                _require(sha256(profile_bytes(profile)).hexdigest() == identity[3])
                result = fetch(*args)
            except Exception as exc:
                pipe.send((ticket, False, exc))
            else:
                pipe.send((ticket, True, result))
                del result
            finally:
                telemetry.events.clear()


class _Worker:
    def __init__(self, bound, evidence):
        self.identity = _identity(bound)
        _require(evidence.name == "evidence" and evidence.parent.name == bound.session)
        self.bound = bound
        self.root = evidence.parent / "swap-public-facts" / bound.session
        self.process = self.pipe = self.transport = self.active = None
        self.closed = False

    def retire(self):
        if self.process is None:
            return
        proc = self.process
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=1)
        self.pipe.close()
        _require(not proc.is_alive())
        proc.close()
        self.process = self.pipe = None

    def _start(self):
        ctx = get_context("spawn")
        self.generation = uuid4().hex
        self.sequence = 0
        self.ready_seconds = None
        self.started = monotonic()
        parent, child = ctx.Pipe()
        proc = ctx.Process(
            target=_serve,
            args=(child, self.bound.path, self.identity, self.generation),
            name="shadow4-public-get",
            daemon=True,
        )
        try:
            proc.start()
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self.pipe, self.process = parent, proc

    def window(self, slot, output, transport):
        _require(
            not self.closed
            and self.active is None
            and ranked_shadow_scope_v1() is self.bound
            and slot.reference() == self.bound.assignment.reference()
            and slot.instrument == self.bound.assignment.instrument
            and slot.global_assignment
            and slot.lane_id == "LANE_4"
            and slot.prepared_slot4_session == self.bound.session
            and slot.independent_shadow_session is None
            and output.parent == self.root
            and re.fullmatch("[a-f0-9]{32}", output.name)
            and transport.opened
            and transport.venue_instrument_id == self.identity[-1]
            and (self.transport is None or transport is self.transport)
        )
        self.transport = transport
        if self.process is None:
            self.bound.check_generation()
            try:
                self._start()
            except (OSError, RuntimeError) as exc:
                raise WorkerUnavailable("SHADOW_SLOT4_WORKER_START_FAILED") from exc
        if self.ready_seconds is None:
            if monotonic() - self.started >= STARTUP_SECONDS:
                raise WorkerUnavailable("SHADOW_SLOT4_WORKER_START_TIMEOUT")
            if not self.pipe.poll():
                if not self.process.is_alive():
                    raise WorkerUnavailable("SHADOW_SLOT4_WORKER_START_FAILED")
                raise WorkerStarting
            try:
                ready = self.pipe.recv()
            except (OSError, EOFError) as exc:
                raise WorkerUnavailable("SHADOW_SLOT4_WORKER_START_FAILED") from exc
            _require(ready == ("ready", self.generation, self.identity))
            self.ready_seconds = monotonic() - self.started
            if self.ready_seconds >= STARTUP_SECONDS:
                raise WorkerUnavailable("SHADOW_SLOT4_WORKER_START_TIMEOUT")
        from src.ops.shadow_slot4_funding_ws_v1 import first_funding

        initial = first_funding(self.bound, output, transport)
        self.active = _Window(self)
        self.active.initial_funding = initial
        return self.active


class _Window(RankedShadowCapture):
    def __init__(self, owner):
        super().__init__(owner.bound.session)
        self.owner = owner
        self.channel = owner.pipe
        self.complete = False

    def _physical_get(self, options, args):
        self.remaining()
        owner = self.owner
        _require(owner.active is self and not owner.closed and owner.transport.opened)
        owner.sequence += 1
        ticket = (owner.generation, owner.sequence)
        request = self.requests[-1]
        timing = dict(
            started_after_seconds=monotonic() - self.started,
            worker_session=owner.bound.session,
            worker_component=owner.bound.component,
            worker_profile_sha256=owner.identity[3],
            worker_lane="LANE_4",
            worker_generation=owner.generation,
            worker_request=owner.sequence,
            worker_ready_seconds=owner.ready_seconds,
        )
        request["attempts"].append(timing)
        try:
            self.channel.send((ticket, request["source"], options, args))
            if not self.channel.poll(self.remaining()):
                raise CaptureExpired(self.slot)
            reply, success, result = self.channel.recv()
        except (OSError, EOFError) as exc:
            self.remaining()
            raise EeaPublicMdTransportError("SHADOW_SLOT4_WORKER_DISCONNECTED") from exc
        self.remaining()
        _require(reply == ticket)
        timing["ended_after_seconds"] = monotonic() - self.started
        if not success:
            raise result
        return result

    def close(self):
        if self.closed.is_set():
            return
        self.closed.set()
        if not self.complete:
            self.owner.retire()
        self.owner.active = None


@contextmanager
def market_scope(bound, evidence):
    _require(_ACTIVE.get() is None and bound is not None and bound is ranked_shadow_scope_v1())
    owner = _Worker(bound, evidence)
    token = _ACTIVE.set(owner)
    try:
        yield owner
    finally:
        _ACTIVE.reset(token)
        owner.closed = True
        owner.retire()


def require_observer(bound, evidence):
    """Only the prepared Slot-4 starter owns this path, never a recovery worker."""
    _require(bound is not None and bound is ranked_shadow_scope_v1())
    _identity(bound)
    _require(
        bound.path.name == "slot-gebunden.json"
        and evidence == bound.path.parent / "sources" / "shadow" / bound.session / "evidence"
        and evidence.resolve() == evidence
    )
    bound.check_generation()


def slot4_window(slot, output, transport):
    owner = _ACTIVE.get()
    if owner is None:
        return RankedShadowCapture(slot.prepared_slot4_session)
    return owner.window(slot, output, transport)
