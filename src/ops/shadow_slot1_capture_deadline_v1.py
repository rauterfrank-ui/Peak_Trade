"""One acquisition deadline for the public facts of a ranked Shadow capture."""

from concurrent.futures import Future, wait
from contextvars import ContextVar, copy_context
from multiprocessing import get_context
from threading import Event, Thread
from time import monotonic

from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)

ACTIVE_CAPTURE = ContextVar("slot1_public_facts_capture", default=None)


class CaptureExpired(ValueError):
    def __init__(self, slot=1):
        super().__init__(f"SHADOW_SLOT{slot}_MARKET_CAPTURE_DEADLINE")


class _StopPhysicalFetch(BaseException):
    """Unwind the expired worker past the transport's ordinary retry handling."""


def _matches_capture_scope(bound, slot4_session):
    if bound is None:
        return False
    if slot4_session is None:
        return bound.assignment.lane_id == "LANE_1"
    return (
        bound.assignment.lane_id == "LANE_4"
        and bound.assignment.global_assignment
        and bound.assignment.prepared_slot4_session == bound.session == slot4_session
    )


def _network_worker(connection, options, profile, component, slot4_session=None):
    # The normal fetcher owns all URL, DNS, HTTP and response validation. Spawn
    # gives this worker a fresh context. The caller retains its transport,
    # pacing, per-session budgets and retry policy.
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.real_http_fetcher_v1 import (
        make_real_eea_public_md_fetcher_v1,
    )

    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_observation_scope_v1,
    )

    try:
        with ranked_shadow_observation_scope_v1(profile) as bound:
            if (
                not _matches_capture_scope(bound, slot4_session)
                or bound.component != component
                or bound.instrument.native_id != options["venue_instrument_id"]
            ):
                raise ValueError(f"SHADOW_SLOT{4 if slot4_session else 1}_MARKET_PROFILE_CHANGED")
            fetch, _ = make_real_eea_public_md_fetcher_v1(**options)
            while True:
                request = connection.recv()
                try:
                    result = fetch(*request)
                except Exception as exc:
                    connection.send((False, exc))
                else:
                    connection.send((True, result))
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        connection.send((False, exc))
    finally:
        connection.close()


class RankedShadowCapture:
    def __init__(self, slot4_session=None):
        self.slot4_session = slot4_session
        self.slot = 4 if slot4_session else 1
        self.started = monotonic()
        self.deadline = self.started + min(
            PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS, PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS
        )
        self.closed = Event()
        self.process = None
        self.connection = None
        self.requests = []

    def remaining(self):
        remaining = self.deadline - monotonic()
        if self.closed.is_set() or remaining <= 0:
            raise CaptureExpired(self.slot)
        return remaining

    def observe_event(self, name, event_unix, received_unix, received_mono):
        if name == "funding":
            return  # Funding has its own cost-context window.
        limit = (
            PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS
            if name == "book"
            else PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS
        )
        age = received_unix - event_unix
        if age < 0:
            raise ValueError("ZKP_PAPER_SOURCE_STALE_OR_FUTURE")
        self.deadline = min(self.deadline, received_mono + limit - age)
        self.remaining()

    def get(self, transport, name, path, query, clock):
        self.remaining()
        request = dict(source=name, path=path, requested_at_unix=clock(), attempts=[])
        self.requests.append(request)
        result = Future()

        def run():
            token = ACTIVE_CAPTURE.set(self)
            try:
                self.remaining()
                result.set_result(transport.get_json(path, query))
            except _StopPhysicalFetch:
                result.set_exception(CaptureExpired(self.slot))
            except BaseException as exc:
                result.set_exception(exc)
            finally:
                ACTIVE_CAPTURE.reset(token)

        Thread(target=copy_context().run, args=(run,), daemon=True).start()
        done, _ = wait([result], timeout=self.remaining())
        self.remaining()
        if not done:
            raise CaptureExpired(self.slot)
        response = result.result()
        request["received_at_unix"] = clock()
        return response

    def physical_get(self, options, args):
        # A DNS lookup or read may outlive a socket timeout. Keep the actual
        # wire call in a killable child, with at most one outstanding request.
        try:
            return self._physical_get(options, args)
        except CaptureExpired:
            raise _StopPhysicalFetch() from None
        except (OSError, EOFError):
            if self.closed.is_set():
                raise _StopPhysicalFetch() from None
            raise

    def _physical_get(self, options, args):
        self.remaining()
        if self.process is None:
            from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
                ranked_shadow_scope_v1,
            )

            bound = ranked_shadow_scope_v1()
            if not _matches_capture_scope(bound, self.slot4_session):
                raise ValueError(f"SHADOW_SLOT{self.slot}_MARKET_PROFILE_REQUIRED")
            ctx = get_context("spawn")
            self.connection, child = ctx.Pipe()
            proc = ctx.Process(
                target=_network_worker,
                args=(child, options, bound.path, bound.component, self.slot4_session),
                daemon=True,
            )
            try:
                proc.start()
            finally:
                child.close()
            self.process = proc
            if self.closed.is_set():
                self.close()
                raise CaptureExpired(self.slot)
        self.remaining()
        timing = {"started_after_seconds": monotonic() - self.started}
        self.requests[-1]["attempts"].append(timing)
        self.connection.send(args)
        if not self.connection.poll(self.remaining()):
            raise CaptureExpired(self.slot)
        success, value = self.connection.recv()
        self.remaining()
        timing["ended_after_seconds"] = monotonic() - self.started
        if not success:
            raise value
        return value

    def close(self):
        self.closed.set()
        if self.process is not None and self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=0.1)
        if self.connection is not None:
            self.connection.close()


Slot1Capture = RankedShadowCapture
