"""Shadow 4 only: actual spawn/IPC, no exchange connections, unmodified session gates."""

from io import BytesIO
import json
from time import sleep
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.ops import shadow_slot4_market_worker_v1 as worker
from src.ops import shadow_slot4_funding_ws_v1 as funding
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
    real_http_fetcher_v1 as wire,
)
from src.ops.shadow_slot1_capture_deadline_v1 import ACTIVE_CAPTURE, CaptureExpired
from tests.ops import (
    test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 as auth,
)
from tests.ops.test_ranked_shadow_first_purchase_v1 import _check_rotated_global_slot
from tests.ops.test_shadow_slot4_funding_v1 import binding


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
@pytest.mark.parametrize(
    "kind,market_ws,slow_setup",
    [
        ("XPERP", False, False),
        ("SWAP", True, False),
        ("SWAP", False, False),
        ("XPERP", False, True),
    ],
    ids=["xperp-rest", "swap-market-ws", "swap-scheduled-rest", "slow-setup-recovery"],
)
def test_session_through_worker_and_ddo(tmp_path, monkeypatch, kind, market_ws, slow_setup):
    full_window = kind == "SWAP"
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

        # Simulate one independent push on the live selection. Deliberately
        # report a different funding period. It must not enter the decision.
        subscriptions = []
        first = {}

        class Socket:
            def getstatus(self):
                return 101

            def send(self, raw):
                sub = json.loads(raw)
                subscriptions.append(sub)
                arg = dict(channel="funding-rate", instId=bound.instrument.native_id)
                assert sub["args"] == [arg]
                ts = int(first["ts"])
                push = dict(
                    first,
                    method="current_period",
                    prevFundingTime=str(ts - 1000),
                    fundingTime=str(ts + 7200000),
                    nextFundingTime=str(ts + 10800000),
                )
                self.frames = iter(
                    [
                        json.dumps(dict(event="subscribe", arg=arg, id=sub["id"], connId="slot4")),
                        json.dumps(dict(arg=arg, data=[push], connId="slot4")),
                    ]
                )

            def recv(self):
                return next(self.frames)

            def settimeout(self, seconds):
                assert seconds > 0

            def close(self, timeout):
                pass

        monkeypatch.setattr(funding.public, "_connect", Socket)
        monkeypatch.setattr(funding, "time", kw["clock_wall"])

        def dispatch(url, method, headers, timeout):
            result = original(url, method, headers, timeout)
            if ACTIVE_CAPTURE.get() is None:
                return result
            bound.path.with_suffix(".offline-get").write_text(json.dumps([url, result[1].decode()]))
            if "/funding-rate?" in url and not first:
                first.update(json.loads(result[1])["data"][0])
            attempts.append(url)
            return actual(url, method, headers, timeout)

        with (
            worker.market_scope(bound, evidence) as owner,
            funding.funding_scope(bound, evidence, True) as probe,
        ):
            replacement = []
            if slow_setup:
                from tests.ops.test_ranked_shadow_first_purchase_v1 import RecordedQuotes
                from src.ops import shadow_slot1_capture_deadline_v1 as deadlines
                from src.ops import ranked_swap_shadow_observation_v1 as collector

                kw["runtime_config"].max_session_duration_seconds = 110
                prepare = worker._PreparedFacts
                quote = RecordedQuotes.get_json
                pause = []

                def paused_reversal(quotes, path, query):
                    # The short scenario drops one tick per 0.2 s after entry.
                    # Pause that artificial decline across the outage, keeping real event times.
                    if len(pause) == 2:
                        quotes.mark += round((pause[1] - pause[0]) / 0.2) * quotes.tick
                    return quote(quotes, path, query)

                monkeypatch.setattr(RecordedQuotes, "get_json", paused_reversal)
                monkeypatch.setattr(deadlines, "monotonic", kw["clock_mono"])
                monkeypatch.setattr(collector, "monotonic", kw["clock_mono"])

                def delayed_setup(output, instrument, cleanup):
                    facts = prepare(output, instrument, cleanup)
                    if owner.sequence == 6 * 15 and not replacement:
                        pause.append(kw["clock_mono"]())
                        original_sleep(8.031)
                    elif len(pause) == 1:
                        pause.append(kw["clock_mono"]())
                    return facts

                monkeypatch.setattr(worker, "_PreparedFacts", delayed_setup)
                monkeypatch.setattr(worker, "monotonic", kw["clock_mono"])

            def pace(seconds):
                if probe.thread and probe.thread.is_alive():
                    probe.thread.join(timeout=3)
                    assert not probe.thread.is_alive()
                if owner.process is not None and owner.ready_seconds is None:
                    # Synchronize the accelerated clock with the real child startup.
                    if slow_setup and owner.startup_limit == 90:
                        if not replacement:
                            replacement.append(owner.generation)
                            poll = owner.pipe.poll
                            assert poll(10)

                            # Deliver the real child's ready message only after the old cutoff.
                            def late_ready(*args):
                                return kw["clock_mono"]() - owner.started >= 60.157 and poll(*args)

                            monkeypatch.setattr(owner.pipe, "poll", late_ready)
                        original_sleep(seconds)
                        return
                    assert owner.pipe.poll(worker.STARTUP_SECONDS)
                    if full_window:
                        # Keep the existing 800-tick test schedule after bootstrap.
                        return
                original_sleep(seconds)

            transport.fetcher = dispatch
            kw["sleep"] = pace
            sessions.append((evidence, owner))
            result = run(**kw)
        assert len(subscriptions) == 1
        assert funding.verify_comparison(bound, evidence, probe.path) == "DIFFERENT_PERIOD"
        assert not (evidence / probe.path.name).exists()
        assert funding._ACTIVE.get() is None
        return result

    monkeypatch.setattr(auth, "run_productive_wallclock_session_v1", with_worker)
    if market_ws:
        from tests.ops import test_shadow_slot1_ws_v1 as ws_scenario

        ws_scenario.test_ws_session_to_typed_readback(
            tmp_path, monkeypatch, "SWAP", "USDT", "USDT", 4
        )
    else:
        quote, settle = ("USDT", "USDT") if full_window else ("USD", "USDC")
        _check_rotated_global_slot(
            tmp_path, monkeypatch, 4, kind, quote, settle, prepared_ws_scenario=True
        )
    ((root, owner),) = sessions
    assert owner.closed and owner.process is None
    samples = sorted(
        [json.loads(p.read_bytes()) for p in owner.root.glob("*/request-timing.json")],
        key=lambda r: r[0]["requested_at_unix"],
    )
    sources = (
        ["funding", "oi"] if market_ws else ["index", "funding", "oi", "ticker", "book", "mark"]
    )
    if slow_setup:
        (discard,) = owner.root.glob("*/capture-deadline.json")
        loss = json.loads(discard.read_bytes())
        assert loss["phase"] == "EVIDENCE_PREPARATION" and loss["requests"] == []
        assert len(samples) == 43  # One fresh anchor outside the 42 strategy cycles.
        (anchor,) = [
            event
            for event in map(
                json.loads, (root / "connectivity_events.jsonl").read_bytes().splitlines()
            )
            if event["event"] == "shadow_gap_recovery_anchor"
        ]
        assert 68 < anchor["gap_seconds"] < 70
        assert anchor["lane_id"] == "LANE_4"
        stats = json.loads((root / "transport_telemetry.json").read_bytes())
        assert stats["post_reconnect_reconciliation_count"] == 1
        assert stats["post_reconnect_continuation_count"] == 1
        first = samples[15][0]["attempts"][0]
        assert first["worker_request"] == 1 and 60 < first["worker_ready_seconds"] < 90
        assert first["worker_generation"] == owner.generation != loss["worker_generation"]
        assert not list(owner.root.glob("*/.publish-*"))
        return
    assert len(samples) == (800 if full_window else 42)
    assert len(attempts) == len(sources) * len(samples)
    all_requests = []
    for group in samples:
        assert [x["source"] for x in group] == sources
        for req in group:
            (timing,) = req["attempts"]
            assert 0 <= timing["started_after_seconds"] <= timing["ended_after_seconds"] < 5
            assert timing["worker_generation"] == owner.generation
            assert timing["worker_profile_sha256"] == owner.identity[3]
            assert timing["worker_session"] == owner.bound.session
            assert timing["worker_component"] == owner.bound.component
            assert timing["worker_lane"] == "LANE_4"
            assert timing["worker_ready_seconds"] > 0
            all_requests.append(timing["worker_request"])
    assert all_requests == list(range(1, len(attempts) + 1))
    assert not list(owner.root.glob("*/capture-deadline.json"))
    assert (root / "ddo_ledger_v0.jsonl").stat().st_size > 0
    if kind == "XPERP" and not slow_setup:
        _verify_study_decision(root)


def _verify_study_decision(root):
    """A valid session alone is insufficient to identify one prospective decision."""
    from hashlib import sha256
    from src.experiments import double_play_study_provenance_v3 as source
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1 as verify,
    )

    ref = verify(
        evidence_root=root, select_first_typed_shadow_decision=True
    ).selected_shadow_decision
    revision = (root / "repo_sha.txt").read_text().strip()
    manifest = sha256((root / "evidence_manifest.sha256").read_bytes()).hexdigest()
    record = dict(
        session=ref["session_id"],
        decision=ref["decision_event_ref"],
        identity=dict(compatibility=dict(instrument=ref["venue_instrument_id"])),
        observed_ns=source.sources._utc(ref["decision_event_time_utc"]),
        market=dict(
            source=ref["decision_input_digest"], mark_ns=source.signal.ns(ref["mark_event_ts_unix"])
        ),
    )
    result = verify(evidence_root=root, select_shadow_decision_ref=record["decision"])
    source.selected_decision(result, record, revision, manifest)
    for other in (
        dict(decision="wrong"),
        dict(session="other"),
        dict(observed_ns=record["observed_ns"] + 1),
        dict(market=dict(record["market"], source="0" * 64)),
    ):
        with pytest.raises(ValueError, match="BUNDLE"):
            source.selected_decision(result, dict(record, **other), revision, manifest)
    absent = verify(evidence_root=root, select_shadow_decision_ref="ddo.dec:" + "0" * 24)
    assert absent.verified and absent.selected_shadow_decision is None
    with pytest.raises(ValueError, match="BUNDLE"):
        source.selected_decision(absent, record, revision, manifest)
    # Replay the true final manifest against independently supplied price fixtures.
    ns = source.NS
    start = (record["observed_ns"] // ns + 1) * ns
    record["identity"]["arms"] = {"candidate": {"experiment": source.digest("candidate")}}
    record.update(cutoff_ns=start, target_ns=start + 60 * ns, data=source.digest("series"))

    def price(at, value):
        body = json.dumps(
            {
                "code": "0",
                "data": [
                    {"ts": str(at // 10**6), "markPx": value, "instId": ref["venue_instrument_id"]}
                ],
            }
        )
        return dict(
            response=body,
            body_sha256=sha256(body.encode()).hexdigest(),
            endpoint="/api/v5/public/mark-price",
            method="GET",
            http_status=200,
            auth_header_sent=False,
            historical_reuse=False,
            query={"instId": ref["venue_instrument_id"]},
            known_ns=at + 1,
            valid_until_ns=at + 2,
            final=True,
        )

    data = source.finish(
        root,
        revision,
        source.sealed(record),
        price(start, "100"),
        price(start + 60 * ns, "99"),
        dict(known_ns=record["observed_ns"], decision=record["decision"], reference=None),
        start + 61 * ns,
        10**9,
    )
    actual = data["outcome"]["body"]
    assert (
        actual["manifest"] == manifest and actual["start_mark"] == "100" and actual["mark"] == "99"
    )
    for changed in (dict(start_mark="98"), dict(mark="103"), dict(manifest="0" * 64)):
        proposed = dict(data, outcome=source.sealed(dict(actual, **changed)))
        with pytest.raises(ValueError, match="ORIGINAL"):
            source.compare_original(dict(data=data), dict(data=proposed))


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
    bound = binding(tmp_path)
    monkeypatch.setattr(worker, "ranked_shadow_scope_v1", lambda: bound)
    return bound, tmp_path / bound.session / "evidence", LocalTransport(bound)


def ready_window(owner, transport):
    path = owner.root / uuid4().hex
    try:
        return worker.slot4_window(owner.bound.assignment, path, transport)
    except worker.WorkerStarting:
        assert owner.pipe.poll(worker.STARTUP_SECONDS)
        assert not path.exists()
        return worker.slot4_window(owner.bound.assignment, path, transport)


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


@pytest.mark.parametrize("lane", [1, 2, 3, 5])
def test_foreign_lane_rejected_before_spawn(local, lane):
    b, e, t = local
    b.assignment.lane_id = f"LANE_{lane}"
    with pytest.raises(worker.NetworkBoundaryError), worker.market_scope(b, e):
        pytest.fail("foreign slot")
    b.assignment.lane_id = "LANE_4"
    b.session = b.assignment.prepared_slot4_session = f"scheduled-123-s{lane}"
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


def test_stalled_replacement_after_capture_expiry(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _echo)
    with worker.market_scope(b, e) as owner:
        w = ready_window(owner, t)
        first = owner.generation
        assert w.get(t, "index", "test", "first", lambda: 1) == "first"
        w.close()  # Incomplete capture retires this process.
        assert owner.process is owner.pipe is None
        monkeypatch.setattr(worker, "_serve", _silent)
        output = owner.root / uuid4().hex
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        assert owner.generation != first
        monkeypatch.setattr(worker, "monotonic", lambda: owner.started + 60.157)
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        monkeypatch.setattr(worker, "monotonic", lambda: owner.started + 90)
        with pytest.raises(worker.WorkerUnavailable, match="SHADOW_SLOT4_WORKER_START_TIMEOUT"):
            owner.window(b.assignment, output, t)
        assert not output.exists() and owner.sequence == 0 and owner.active is None
    assert owner.process is None and worker._ACTIVE.get() is None


def test_queued_replacement_after_old_cutoff_gets_fresh_window(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _echo)
    with worker.market_scope(b, e) as owner:
        w = ready_window(owner, t)
        w.close()
        output = owner.root / uuid4().hex
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        assert owner.pipe.poll(10)
        monkeypatch.setattr(worker, "monotonic", lambda: owner.started + 60.157)
        fresh = owner.window(b.assignment, output, t)
        assert owner.ready_seconds == pytest.approx(60.157)
        assert fresh.deadline - fresh.started == 5
        assert fresh.get(t, "index", "test", "new", lambda: 1) == "new"
        timing = fresh.requests[0]["attempts"][0]
        assert timing["worker_start_limit_seconds"] == 90
        assert timing["worker_request"] == 1
        fresh.close()
        assert not list(output.iterdir())


def test_slow_evidence_setup_before_get_and_stale_price_still_rejected(local, monkeypatch):
    from src.ops import shadow_slot1_capture_deadline_v1 as deadlines

    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _echo)
    with worker.market_scope(b, e) as owner:
        output = owner.root / uuid4().hex
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        assert owner.pipe.poll(10)
        now = [owner.started + 1]
        monkeypatch.setattr(worker, "monotonic", lambda: now[0])
        monkeypatch.setattr(deadlines, "monotonic", lambda: now[0])
        reserve = worker.tempfile.mkstemp
        delays = iter([3.855, 0, 0, 4.176, 0, 0, 0, 0, 3.855])

        def slow(**kwargs):
            assert owner.sequence == 0 and owner.active is None
            if owner.process is not None:  # Exclude publication of the discard receipt.
                now[0] += next(delays, 0)
            return reserve(**kwargs)

        monkeypatch.setattr(worker.tempfile, "mkstemp", slow)
        # Both delays from the incident combined. Return to the session guard.
        from src.ops.ranked_swap_shadow_observation_v1 import collect_ranked_swap_observation_v1

        generation = owner.generation
        with pytest.raises(worker.PreparationExpired):
            collect_ranked_swap_observation_v1(b.assignment, output, lambda: 23, transport=t)
        assert owner.process is None and owner.sequence == 0
        receipt = output / "capture-deadline.json"
        assert list(output.iterdir()) == [receipt]
        detail = json.loads(receipt.read_bytes())
        assert detail["phase"] == "EVIDENCE_PREPARATION" and detail["requests"] == []
        assert detail["worker_generation"] == generation and detail["aborted_at_unix"] == 23
        assert detail["deadline_seconds"] == 5
        assert detail["elapsed_seconds"] == pytest.approx(8.031)
        output = owner.root / uuid4().hex
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, output, t)
        assert owner.pipe.poll(10)
        w = owner.window(b.assignment, output, t)
        assert owner.generation != generation
        assert w.remaining() == 5
        assert w.get(t, "index", "test", "index", lambda: 1) == "index"
        timing = w.requests[0]["attempts"][0]
        assert timing["evidence_preparation_seconds"] == pytest.approx(3.855)
        assert timing["worker_start_limit_seconds"] == 90
        w.prepared_facts.publish(output / "index.json", b"raw")
        with pytest.raises(CaptureExpired):
            w.observe_event("index", 1, 6, now[0])
        w.close()
        assert list(output.iterdir()) == [output / "index.json"]
        assert (output / "index.json").read_bytes() == b"raw"


def test_reserved_fact_cannot_replace_existing_evidence(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _echo)
    with worker.market_scope(b, e) as owner:
        w = ready_window(owner, t)
        path = next(owner.root.iterdir()) / "index.json"
        path.write_bytes(b"existing")
        with pytest.raises(worker.NetworkBoundaryError):
            w.prepared_facts.publish(path, b"wrong")
        w.close()
        assert path.read_bytes() == b"existing"
        assert not list(owner.root.glob("*/.publish-*"))


def test_stop_during_boot_never_dispatches(local, monkeypatch):
    b, e, t = local
    monkeypatch.setattr(worker, "_serve", _silent)
    with worker.market_scope(b, e) as owner:
        with pytest.raises(worker.NetworkBoundaryError):
            owner.window(b.assignment, owner.root / "first", t)
        assert owner.process is None
        with pytest.raises(worker.WorkerStarting):
            owner.window(b.assignment, owner.root / uuid4().hex, t)
    assert owner.process is None and owner.sequence == 0 and owner.closed


@pytest.mark.parametrize("change", ["marker", "lane", "session", "alias", "revision"])
def test_profile_mismatch_blocks_both_owners_before_contact(local, change):
    b, evidence, _ = local
    if change == "alias":
        b.path.with_name("alias").hardlink_to(b.path)
    elif change == "revision":
        b.revision = "b" * 40
    else:
        cfg = json.loads(b.path.read_bytes())
        if change == "marker":
            del cfg["slot4_position_binding"]
        elif change == "lane":
            cfg["lane"] = "LANE_1"
        else:
            cfg["slot4_position_binding"]["session_id"] = "scheduled-1-s1"
        b.path.write_text(json.dumps(cfg))
    with pytest.raises(worker.NetworkBoundaryError), worker.market_scope(b, evidence):
        pytest.fail("worker accepted profile drift")
    with pytest.raises(ValueError):
        funding.FundingProbe(b, evidence)
    assert worker._ACTIVE.get() is funding._ACTIVE.get() is None


def test_wrong_scheduled_slot_and_restart_rejected_before_authorization(tmp_path):
    from scripts.ops.slot4_shadow_v1 import start

    for name, restart in [("scheduled-19-s3", False), ("scheduled-19-s4", True)]:
        path = tmp_path.resolve() / name
        with pytest.raises(
            ValueError, match="REPLAY_UNSUPPORTED" if restart else "SESSION_INVALID"
        ):
            start(
                path,
                {},
                duration=7200,
                operator="test",
                approval="test",
                with_restart=restart,
                funding_websocket=True,
            )
        assert not path.exists()
