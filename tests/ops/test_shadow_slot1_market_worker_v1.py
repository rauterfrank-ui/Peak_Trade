"""Shadow 1 only: actual spawn/IPC, no exchange connections, unmodified session gates."""

from io import BytesIO
import json
from time import sleep
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.ops import shadow_slot1_market_worker_v1 as worker
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
    real_http_fetcher_v1 as wire,
)
from src.ops.shadow_slot1_capture_deadline_v1 import ACTIVE_CAPTURE, CaptureExpired
from tests.ops import (
    test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
)
from tests.ops.test_ranked_shadow_first_purchase_v1 import _check_rotated_global_slot
from tests.ops.test_shadow_slot1_funding_v1 import binding


def _offline_child(pipe, profile, identity, generation):
    """Replace only the wire with the deterministic fixture from the session test."""

    class LocalExchange:
        def open(self, request, timeout):
            expected, body = json.loads(profile.with_suffix(".offline-get").read_bytes())
            assert request.full_url == expected
            assert request.get_method() == "GET"
            response = BytesIO(body.encode())
            response.status = 200
            response.headers = {"Content-Type": "application/json"}
            return response

    with (
        patch.object(wire, "_build_no_redirect_opener", return_value=LocalExchange()),
        patch.object(wire, "_is_private_or_loopback", return_value=False),
    ):
        worker._serve(pipe, profile, identity, generation)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("market_ws", [False, True])
def test_session_through_worker_and_ddo(tmp_path, monkeypatch, market_ws):
    issue = auth._issue_bundle

    def issue_for_session(folder, **kw):
        session_root = folder / kw["session_id"]
        session_root.mkdir()
        return issue(session_root, **kw)

    monkeypatch.setattr(auth, "_issue_bundle", issue_for_session)
    run = auth.run_productive_wallclock_session_v1
    monkeypatch.setattr(worker, "_serve", _offline_child)
    attempts = []
    sessions = []

    def with_worker(**kw):
        bound = worker.ranked_shadow_scope_v1()
        transport = kw["transport"]
        original = transport.fetcher
        actual, _ = wire.make_real_eea_public_md_fetcher_v1(
            environ={}, venue_instrument_id=bound.instrument.native_id
        )
        evidence = kw["evidence_root"]
        original_sleep = kw["sleep"]

        def dispatch(url, method, headers, timeout):
            result = original(url, method, headers, timeout)
            if ACTIVE_CAPTURE.get() is None:
                return result
            bound.path.with_suffix(".offline-get").write_text(json.dumps([url, result[1].decode()]))
            attempts.append(url)
            return actual(url, method, headers, timeout)

        with worker.market_scope(bound, evidence) as owner:

            def pace(seconds):
                if owner.process is not None and owner.ready_seconds is None:
                    # Synchronize the accelerated clock with the real child startup.
                    assert owner.pipe.poll(worker.STARTUP_SECONDS)
                    if market_ws:
                        # Keep the existing 800-tick test schedule after bootstrap.
                        return
                original_sleep(seconds)

            transport.fetcher = dispatch
            kw["sleep"] = pace
            sessions.append((evidence, owner))
            result = run(**kw)
        return result

    monkeypatch.setattr(auth, "run_productive_wallclock_session_v1", with_worker)
    if market_ws:
        from tests.ops import test_shadow_slot1_ws_v1 as ws_scenario

        ws_scenario.test_ws_session_to_typed_readback(
            tmp_path, monkeypatch, "SWAP", "USDT", "USDT", 1
        )
    else:
        _check_rotated_global_slot(tmp_path, monkeypatch, 1, "XPERP", "USD", "USDC", solo=True)
    ((root, owner),) = sessions
    assert owner.closed and owner.process is None
    samples = sorted(
        [json.loads(p.read_bytes()) for p in owner.root.glob("*/request-timing.json")],
        key=lambda r: r[0]["requested_at_unix"],
    )
    sources = (
        ["funding", "oi"] if market_ws else ["index", "funding", "oi", "ticker", "book", "mark"]
    )
    assert len(samples) == (800 if market_ws else 42)
    assert len(attempts) == len(sources) * len(samples)
    all_requests = []
    for group in samples:
        assert [x["source"] for x in group] == sources
        for req in group:
            (timing,) = req["attempts"]
            assert 0 <= timing["started_after_seconds"] <= timing["ended_after_seconds"] < 5
            assert timing["worker_generation"] == owner.generation
            assert timing["worker_ready_seconds"] > 0
            all_requests.append(timing["worker_request"])
    assert all_requests == list(range(1, len(attempts) + 1))
    assert not list(owner.root.glob("*/capture-deadline.json"))
    assert (root / "ddo_ledger_v0.jsonl").stat().st_size > 0


def _stall(pipe, path, identity, generation):
    with pipe:
        pipe.send(("ready", generation, identity))
        ticket, *_ = pipe.recv()
        sleep(8)
        pipe.send((ticket, True, "late"))


def _echo(pipe, path, identity, generation):
    with pipe:
        pipe.send(("ready", generation, identity))
        while True:
            ticket, _, _, args = pipe.recv()
            pipe.send((ticket, True, args))


def _foreign(pipe, path, identity, generation):
    with pipe:
        pipe.send(("ready", generation, identity))
        ticket, *_ = pipe.recv()
        pipe.send(((ticket[0], ticket[1] + 1), True, "late"))


def _gone(pipe, path, identity, generation):
    with pipe:
        pipe.send(("ready", generation, identity))
        pipe.recv()


class LocalTransport:
    opened = True

    def __init__(self, b):
        self.venue_instrument_id = b.instrument.native_id

    def get_json(self, path, query):
        return ACTIVE_CAPTURE.get().physical_get({}, query)


@pytest.fixture
def local(tmp_path, monkeypatch):
    bound = binding()
    bound.path = tmp_path / "slot.json"
    monkeypatch.setattr(worker, "ranked_shadow_scope_v1", lambda: bound)
    return bound, tmp_path / bound.session / "evidence", LocalTransport(bound)


def ready_window(owner, transport):
    path = owner.root / uuid4().hex
    try:
        return worker.slot1_window(owner.bound.assignment, path, transport)
    except worker.WorkerStarting:
        assert owner.pipe.poll(worker.STARTUP_SECONDS)
        assert not path.exists()
        return worker.slot1_window(owner.bound.assignment, path, transport)


@pytest.mark.parametrize(
    "target,exception",
    [
        (_stall, CaptureExpired),
        (_foreign, worker.NetworkBoundaryError),
        (_gone, worker.EeaPublicMdTransportError),
    ],
)
def test_failure_retires_entire_generation(local, monkeypatch, target, exception):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", target)
    with worker.market_scope(b, e) as owner:
        w = ready_window(owner, t)
        first = owner.generation
        assert w.deadline - w.started == 5
        try:
            with pytest.raises(exception):
                w.get(t, "index", "test", "old", lambda: 1)
        finally:
            w.close()
        assert owner.process is owner.pipe is None
        monkeypatch.setattr(worker, "_serve", _echo)
        w2 = ready_window(owner, t)
        assert owner.generation != first
        assert w2.get(t, "index", "test", "fresh", lambda: 2) == "fresh"
        with pytest.raises(CaptureExpired):
            w.get(t, "index", "test", "late", lambda: 3)
        w2.complete = True
        w2.close()
        assert owner.sequence == 1
    assert owner.process is None and worker._ACTIVE.get() is None


@pytest.mark.parametrize("lane", [2, 3, 4, 5])
def test_foreign_lane_rejected_before_spawn(local, lane):
    b, e, t = local
    b.assignment.lane_id = f"LANE_{lane}"
    with pytest.raises(worker.NetworkBoundaryError), worker.market_scope(b, e):
        pytest.fail("foreign slot")
    b.assignment.lane_id = "LANE_1"
    b.session = b.assignment.independent_shadow_session = f"scheduled-123-s{lane}"
    with (
        pytest.raises(worker.NetworkBoundaryError),
        worker.market_scope(b, e.parent.parent / b.session / "evidence"),
    ):
        pytest.fail("foreign scheduled session")


def test_no_worker_until_open_and_bound_or_after_scope(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _echo)
    with worker.market_scope(b, e) as owner:
        with pytest.raises(worker.NetworkBoundaryError), worker.market_scope(b, e):
            pytest.fail("nested")
        with pytest.raises(worker.NetworkBoundaryError):
            owner.window(b.assignment, e / "other", t)
        t.opened = False
        with pytest.raises(worker.NetworkBoundaryError):
            ready_window(owner, t)
        assert owner.process is None
        t.opened = True
        w = ready_window(owner, t)
        with pytest.raises(worker.NetworkBoundaryError):
            ready_window(owner, t)
        w.complete = True
        w.close()
        with pytest.raises(worker.NetworkBoundaryError):
            ready_window(owner, LocalTransport(b))
        monkeypatch.setattr(worker, "ranked_shadow_scope_v1", lambda: None)
        with pytest.raises(worker.NetworkBoundaryError):
            ready_window(owner, t)
    assert owner.closed and owner.process is None
    with pytest.raises(worker.NetworkBoundaryError):
        owner.window(b.assignment, owner.root / "closed", t)


def _silent(pipe, path, identity, generation):
    with pipe:
        pipe.recv()


def test_stalled_start_has_no_market_window_or_get(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _silent)
    with worker.market_scope(b, e) as owner:
        output = owner.root / uuid4().hex
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        # Separate simulated bootstrap time from the actual monotonic market clock.
        monkeypatch.setattr(worker, "monotonic", lambda: owner.started + 28.317)
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        monkeypatch.setattr(worker, "monotonic", lambda: owner.started + worker.STARTUP_SECONDS)
        with pytest.raises(worker.WorkerUnavailable, match="START_TIMEOUT"):
            owner.window(b.assignment, output, t)
        assert not output.exists() and owner.sequence == 0 and owner.active is None
    assert owner.process is None


def test_stop_during_boot_never_dispatches(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _silent)
    with worker.market_scope(b, e) as owner:
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, owner.root / "first", t)
    assert owner.process is None and owner.sequence == 0 and owner.closed
