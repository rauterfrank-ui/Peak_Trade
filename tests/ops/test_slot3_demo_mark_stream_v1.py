"""Slot 3 public Demo input and both full offline position cycles under v2."""

from dataclasses import replace
from decimal import Decimal
import json
import pytest
from src.ops import btc_demo_runtime_v1 as runtime_module
from src.ops.slot3_demo_mark_stream_v1 import Slot3DemoMarkStreamV1
from src.ops.slot3_demo_observation_v1 import read_slot3_mark_view_v1
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    restore_layered_core_episode_v1,
)
from tests.ops.test_slot3_ranked_xperp_session_v1 import (
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from tests.ops.test_btc_demo_bounded_host_v1 import digest, run_btc_demo_bounded_host_v1


# Captured OKX Demo control frame, SHA-256 e60f80e76ae1f99242eb3a5a65ac8529103b7b6f3b75ef0f2554910d72ce3d03.
PORT_NOTICE = (
    b'{"event":"notice","msg":"WebSocket port 8443 will be retired soon. '
    b'Please migrate to port 443.","code":"64010","connId":"7d2594c0"}'
)


def acknowledge(stream):
    stream.connect_generation_v1()
    for channel in ("books5", "mark-price"):
        stream.accept_frame_v1(
            json.dumps(dict(event="subscribe", arg=dict(channel=channel, instId=stream.native)))
        )


def frames(stream, venue, price):
    ts = str(int(venue.clock * 1000))

    def push(channel, row):
        stream.accept_frame_v1(
            json.dumps(dict(arg=dict(channel=channel, instId=stream.native), data=[row]))
        )

    push(
        "books5",
        dict(
            ts=ts, bids=[[str(price - venue.tick), "100"]], asks=[[str(price + venue.tick), "100"]]
        ),
    )
    push("mark-price", dict(ts=ts, instId=stream.native, instType="FUTURES", markPx=str(price)))


@pytest.mark.parametrize(
    "interrupt",
    [
        "continuous",
        "single_signal",
        "queued",
        "plan_bound",
        "partial_after_timeout",
        "expired_sources",
    ],
)
def test_two_flips_from_queued_demo_marks_and_terminal_readback(
    runtime_case, interrupt, monkeypatch
):
    fixture, start, venue = runtime_case
    config = dict(fixture.config, schema="btc_demo_bounded_host_preparation.v2")
    probe = interrupt == "single_signal"
    if probe:
        from src.ops.btc_demo_session_control_v1 import ENTRY_PROBE_ACTION, utc_v1

        start = replace(start, action=ENTRY_PROBE_ACTION)
        interrupt = "continuous"

    def end():
        return (
            utc_v1(runtime.registration.deadline_utc).timestamp()
            if probe
            else venue.start + 7200 + lost
        )

    lost = 65 if interrupt == "scheduled" else 0
    if lost:
        from copy import deepcopy

        config = deepcopy(config)
        config["session_id"] = "slot3-demo-scheduled-124"
        config["testnet_root"] = str(fixture.root.parent / config["session_id"])
        pin = config["fixed_pin"]
        pin["receipt"]["session"] = config["session_id"]
        pin["receipt_digest"] = digest(pin["receipt"])
        start = replace(start, session_id=config["session_id"])
    first_pulse = True
    clocks = []
    expected = {}

    class Interrupted(Exception):
        pass

    class RecordedStream(Slot3DemoMarkStreamV1):
        def start_v1(self):
            acknowledge(self)
            self.accept_frame_v1(PORT_NOTICE)
            if self.overlap:
                oldclock = venue.clock
                venue.clock = self.overlap[0] / 1000
                frames(self, venue, Decimal(str(self.overlap[1])))
                venue.clock = oldclock

        def next_v1(self, timeout):
            nonlocal first_pulse
            if len(clocks) > 15:
                pytest.fail("occupied reader did not complete two reversals")
            if venue.net_count >= 2:
                venue.clock = end()
                return None
            if not self.pending:
                episode = restore_layered_core_episode_v1(
                    runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
                )
                ref = Decimal(str(episode.running_reference.reference_price_r_t))
                distance = Decimal(str(episode.scope.d_t))
                sign = 1 if Decimal(venue.position["pos"]) > 0 else -1
                if first_pulse:
                    # Both events reach the feed before the first is dispatched.
                    venue.clock += 0.02
                    frames(self, venue, ref)
                    first_pulse = False
                venue.clock += 0.04
                venue.mark = ref - sign * distance * Decimal("1.5")
                frames(self, venue, venue.mark)
            quote = super().next_v1(0)
            previous = restore_layered_core_episode_v1(
                runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
            )
            _, _, producer = self.restore_context_v1(quote.mark.received)
            m = float(quote.mark.row["markPx"])
            sigma = producer.output_port_v1().estimate.value
            d = m * float(sigma)
            old_r = previous.running_reference.reference_price_r_t
            bull = previous.regime.value == "bull"
            extreme = max(old_r, m) if bull else min(old_r, m)
            counter = abs(extreme - m)
            switch = counter >= d
            if quote.mark.event not in expected:
                expected[quote.mark.event] = (d, m if switch else extreme, counter, switch)
                clocks.append(quote.mark.event)
            return quote

    def new_runtime():
        return runtime_module.BtcDemoRuntimeV1(
            config=config,
            signing_handle=fixture.handle,
            clock=lambda: venue.clock,
            execution_integrity_backend=fixture.integrity,
            opener_factory=lambda: venue,
            occupied_stream_factory=RecordedStream,
        )

    runtime = new_runtime()

    def advance(seconds):
        venue.clock += seconds
        if venue.position is None and not venue.net_count:
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        if venue.net_count >= 2:
            venue.clock = max(end(), venue.clock)
        if 45 + lost < venue.clock - venue.start < 3500:
            pytest.fail((runtime.root / "bounded-host-progress.json").read_text())
        if venue.clock - venue.start > 3700:
            pytest.fail("unexpected close retry")

    try:
        if interrupt == "expired_sources":
            # Advance the simulated clock after both workers delivered their originals,
            # before collecting market context and delivering a fresh crossing tick.
            first_pulse = False
            observe = runtime._stream_observation_v1

            def delayed_quote():
                venue.clock += 5.001
                return observe()

            monkeypatch.setattr(runtime, "_stream_observation_v1", delayed_quote)
            runtime.start_or_recover_v1(
                operator_start=replace(start, prepared_config_digest=digest(config))
            )
            while venue.position is None and venue.clock < venue.start + 45:
                runtime.step_v1()
                advance(2)
            assert venue.position is not None
            before = runtime.owner.active_sum_v1()
            with pytest.raises(ValueError, match="ACQUISITION_STALE"):
                runtime.step_v1()
            assert len(clocks) == 1 and expected[clocks[0]][3]
            assert venue.net_count == 0 and venue.post_count == 1
            assert runtime.owner.active_sum_v1() == before
            return
        if interrupt != "continuous":
            if interrupt == "partial_after_timeout":
                venue.timeout_posts = {2}
            if interrupt == "plan_bound":
                from src.ops.btc_demo_bounded_post_owner_v1 import BtcDemoBoundedPostOwnerV1

                authorize = BtcDemoBoundedPostOwnerV1.authorization_v1

                def halt_after_plan(post_owner, envelope, *, action, **kw):
                    if action == "DIRECT_DOUBLE_PLAY_REVERSAL":
                        monkeypatch.setattr(
                            BtcDemoBoundedPostOwnerV1, "authorization_v1", authorize
                        )
                        raise Interrupted
                    return authorize(post_owner, envelope, action=action, **kw)

                monkeypatch.setattr(BtcDemoBoundedPostOwnerV1, "authorization_v1", halt_after_plan)
            step = runtime.step_v1

            def interrupted_step():
                result = step()
                if lost and venue.post_count == 1 and venue.position is not None:
                    raise Interrupted
                if (
                    interrupt == "partial_after_timeout"
                    and result["status"] == "AWAITING_CONFIRMED_NET_REVERSAL"
                ):
                    from tests.ops.test_btc_demo_second_submit_restart_v1 import (
                        _only_closing_fill_visible,
                    )

                    with _only_closing_fill_visible(venue, monkeypatch):
                        with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
                            step()
                        assert venue.post_count == 2
                    raise Interrupted
                if (
                    interrupt == "queued"
                    and result["status"] == "OCCUPIED"
                    and runtime._stream.pending
                ):
                    raise Interrupted
                return result

            runtime.step_v1 = interrupted_step
            with pytest.raises(Interrupted):
                run_btc_demo_bounded_host_v1(
                    runtime=runtime,
                    operator_start=replace(start, prepared_config_digest=digest(config)),
                    clock=lambda: venue.clock,
                    sleep=advance,
                )
            if lost:
                from src.ops.btc_demo_bounded_host_v1 import scheduled_interruption_v1

                scheduled_interruption_v1(
                    runtime.root,
                    runtime.registration,
                    runtime.owner._store.head,
                    observed_exit=venue.clock,
                )
                venue.clock += lost
            runtime.close()
            runtime = new_runtime()
            if interrupt == "partial_after_timeout":
                from tests.ops.test_btc_demo_second_submit_restart_v1 import (
                    _only_closing_fill_visible,
                )

                resume = runtime.step_v1

                def resume_after_partial():
                    runtime.step_v1 = resume
                    with _only_closing_fill_visible(venue, monkeypatch):
                        with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
                            resume()
                        assert venue.post_count == 2
                    return resume()

                runtime.step_v1 = resume_after_partial
        result = run_btc_demo_bounded_host_v1(
            runtime=runtime,
            operator_start=replace(start, prepared_config_digest=digest(config)),
            clock=lambda: venue.clock,
            sleep=advance,
        )
        assert result["status"] == "CONFIRMED_CLOSED", result
        if probe:
            reg = runtime.registration
            assert reg.single_signal_probe and reg.first_booking_source
            assert 0 < utc_v1(reg.first_booking_utc).timestamp() - venue.start < 3600
            assert end() == utc_v1(reg.first_booking_utc).timestamp() + 7200
        if lost:
            from src.ops.btc_demo_session_control_v1 import utc_v1

            assert (
                utc_v1(runtime.registration.deadline_utc).timestamp() == venue.start + 7200 + lost
            )
            assert venue.clock >= venue.start + 7200 + lost
        assert venue.net_count == 2 and venue.post_count == 4
        assert len(clocks) >= 3 and 0 < clocks[1] - clocks[0] < 0.1
        view = read_slot3_mark_view_v1(runtime.root, now=venue.clock)
        assert not view["fresh"] and view["source_family"] == "demo_ws_mark"
        events = [
            json.loads(path.read_bytes())
            for path in (runtime.root / "slot3-observations/events").glob("*.json")
        ]
        scopes = [r for r in events if r.get("scope") and "switched" in r["scope"]]
        assert [x["event_unix"] for x in sorted(scopes, key=lambda r: r["event_unix"])] == clocks
        assert sum(r["scope"]["switched"] for r in scopes) == 2
        for r in scopes:
            s = r["scope"]
            d, ref, cm, switched = expected[r["event_unix"]]
            assert (s["distance"], s["running_reference"], s["counter_move"]) == pytest.approx(
                (d, ref, cm)
            )
            assert s["switched"] == switched
            if s["switched"]:
                assert s["running_reference"] == r["mark"]
        assert view["last_valid"]["scope"] and not view["last_valid"]["fresh"]
        import shutil

        foreign = runtime.root.parent / "foreign-view"
        foreign.mkdir()
        shutil.copyfile(runtime.root / "btc-lane3-testnet.json", foreign / "btc-lane3-testnet.json")
        with pytest.raises(ValueError, match="STATE_ROOT_MISMATCH"):
            read_slot3_mark_view_v1(foreign, now=venue.clock)
        bookings = [
            json.loads(path.read_bytes())
            for path in (runtime.root / "slot3-observations/bookings").glob("*.json")
        ]
        assert len(bookings) == 4 and len({b["envelope"] for b in bookings}) == 4
        reversal_bookings = [b for b in bookings if b["kind"] == "reversal"]
        assert len(reversal_bookings) == 2
        for b in reversal_bookings:
            order = next(o for o in venue.orders if o["ordId"] == b["order_id"])
            assert sum(Decimal(f["fillSz"]) for f in b["fills"]) == Decimal(order["sz"])
            assert b["first_fill_ms"] < b["full_fill_ms"] and all(
                f["side"] == order["side"] for f in b["fills"]
            )
        seals = [r for r in events if r["stage"] == "l10_seal_read"]
        assert len(seals) == 2
        if interrupt == "continuous":
            assert all(r["pretrade_started_unix"] < r["mark_event_unix"] for r in seals)
            assert len(clocks) == 3
            assert [expected[t][3] for t in clocks] == [False, True, True]
        outcomes = {r["outcome"] for r in events if r["stage"] == "transport_readback"}
        assert outcomes == (
            {"ACKNOWLEDGED", "UNKNOWN"}
            if interrupt == "partial_after_timeout"
            else {"ACKNOWLEDGED"}
        )
        assert {r["scope"]["regime_before"] for r in scopes if r["scope"]["switched"]} == {
            "bull",
            "bear",
        }
    finally:
        runtime.close()


def test_registered_inbox_recovers_inflight_and_fences_gap(runtime_case):
    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    args = dict(
        root=runtime.root,
        bound=runtime.bound,
        registration=registration,
        clock=lambda: venue.clock,
        capacity=2,
    )
    stream = Slot3DemoMarkStreamV1(**args)
    price = venue.mark
    try:
        stream.connect_generation_v1()
        stream.accept_frame_v1(PORT_NOTICE)
        assert not stream.ack and stream.pending == 0 and stream.book is None
        for changes in ({"event": "error"}, {"code": "64011"}, {"data": [{}]}):
            frame = dict(json.loads(PORT_NOTICE), **changes)
            with pytest.raises(ValueError, match="SLOT3_PUSH_FRAME_SHAPE"):
                stream.accept_frame_v1(json.dumps(frame))
        acknowledge(stream)
        frames(stream, venue, price)
        expected = stream.next_v1(0)
        expected.validate_v1(venue.clock)
        frames(stream, venue, price)
        assert stream.pending == 1
        venue.clock -= 0.02
        frames(stream, venue, price)
        assert stream.pending == 1
        venue.clock += 0.02
        assert stream.next_v1(0) == expected
    finally:
        stream.close()
    with pytest.raises(ValueError, match="REGISTRATION_MISMATCH"):
        Slot3DemoMarkStreamV1(
            **dict(args, registration=replace(registration, session_id="different"))
        )
    stream = Slot3DemoMarkStreamV1(**args)
    try:
        acknowledge(stream)
        assert stream.next_v1(0) == expected
        stream.complete_v1("EVALUATED")
        frames(stream, venue, price)
        assert stream.pending == 0 and stream.overlap is None
        venue.clock += 0.10
        frames(stream, venue, price)
        venue.clock += 0.10
        frames(stream, venue, price)
        venue.clock += 0.10
        with pytest.raises(ValueError, match="BACKLOG_GAP"):
            frames(stream, venue, price)
        assert stream.pending == 2
        acknowledge(stream)
        with pytest.raises(ValueError, match="RECONNECT_GAP"):
            frames(stream, venue, price)
    finally:
        stream.close()
        runtime.close()


def test_mark_requires_eligible_book_and_exchange_clock(runtime_case):
    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    stream = Slot3DemoMarkStreamV1(
        root=runtime.root, bound=runtime.bound, registration=registration, clock=lambda: venue.clock
    )
    try:
        acknowledge(stream)
        now = int(venue.clock * 1000)

        def push(channel, row):
            stream.accept_frame_v1(
                json.dumps(dict(arg=dict(channel=channel, instId=stream.native), data=[row]))
            )

        mark = dict(instType="FUTURES", instId=stream.native, markPx="12", ts=str(now - 100))
        push("mark-price", mark)
        assert stream.pending == 0
        with pytest.raises(ValueError, match="INVALID_BOOK"):
            push("books5", dict(bids=[["11", "Infinity"]], asks=[["13", "2"]], ts=str(now)))
        push("books5", dict(bids=[["11", "2"]], asks=[["13", "2"]], ts=str(now)))
        push("mark-price", mark)
        with pytest.raises(ValueError, match="BOOK_GENERATION"):
            stream.next_v1(0).validate_v1(venue.clock)
        stream.complete_v1("REJECTED")
        push("mark-price", dict(mark, ts=str(now + 100)))
        quote = stream.next_v1(0)
        with pytest.raises(ValueError, match="FUTURE"):
            quote.validate_v1(venue.clock)
        with pytest.raises(ValueError, match="STALE"):
            replace(quote, mark=replace(quote.mark, received=quote.mark.event)).validate_v1(
                venue.clock + 60
            )
        with pytest.raises(ValueError, match="INVALID_MARK"):
            push("mark-price", dict(mark, instId="OTHER"))
    finally:
        stream.close()
        runtime.close()


def test_unseen_intraperiod_crossing_matches_independent_price_rule(runtime_case):
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.contracts_v1 import (
        RunningReferenceStateV1,
        ScopeStateV1,
    )
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.running_mechanics_pipeline_v1 import (
        run_running_mechanics_l8_through_l10_v1,
    )
    from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1

    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    stream = Slot3DemoMarkStreamV1(
        root=runtime.root, bound=runtime.bound, registration=registration, clock=lambda: venue.clock
    )
    instrument = runtime.bound.instrument_id
    scope = ScopeStateV1(
        instrument_id=instrument,
        d_t=2.0,
        nullline_price=100.0,
        nullline_provenance_epoch=1,
        generator_id="original-distance-control",
        valid=True,
    )
    bull = venue.direction > 0
    pre = NakedRegimeV1.BULL if bull else NakedRegimeV1.BEAR
    reg = pre
    ref = 100.0
    sign = 1 if bull else -1
    steps = [(100 + sign * 2, False), (100 + sign, False), (100, True), (100 + 3 * sign, True)]
    try:
        acknowledge(stream)
        for price, _ in steps:
            venue.clock += 0.04
            frames(stream, venue, Decimal(price))
        # One snapshot at the next poll sees only the favorable extreme.
        single = run_running_mechanics_l8_through_l10_v1(
            scope=scope,
            regime=pre,
            mark_price_m_t=steps[-1][0],
            running_reference=RunningReferenceStateV1(
                instrument_id=instrument, reference_price_r_t=100.0
            ),
        )
        assert not single.switch_condition_met
        for price, switch in steps:
            quote = stream.next_v1(0)
            quote.validate_v1(venue.clock)
            assert quote.mark.event <= venue.clock and float(quote.mark.row["markPx"]) == price
            extreme = max(ref, price) if reg == NakedRegimeV1.BULL else min(ref, price)
            counter = abs(extreme - price)
            step = run_running_mechanics_l8_through_l10_v1(
                scope=scope,
                regime=reg,
                mark_price_m_t=price,
                running_reference=RunningReferenceStateV1(
                    instrument_id=instrument, reference_price_r_t=ref
                ),
            )
            assert (step.instrument_id, step.r_t_pre, step.r_t_post, step.cm_t, step.d_t) == (
                instrument,
                ref,
                extreme,
                counter,
                2,
            )
            assert step.switch_condition_met == switch == (counter >= 2)
            assert step.r_t_reset_performed == switch
            other = NakedRegimeV1.BEAR if reg == NakedRegimeV1.BULL else NakedRegimeV1.BULL
            assert step.state_post == (other if switch else reg)
            reg = step.state_post
            ref = price if switch else extreme
            stream.complete_v1("EVALUATED")
        assert reg == pre and stream.pending == 0
    finally:
        stream.close()
        runtime.close()


def test_preparation_renders_event_clock_without_start(runtime_case, tmp_path, monkeypatch, capsys):
    from scripts.ops import run_btc_demo_bounded_host_v1 as cli

    runtime, _, venue = runtime_case
    path = tmp_path / "input.json"
    original = json.dumps(runtime.config)
    path.write_text(original)

    def forbidden(*args, **kwargs):
        pytest.fail("offline preparation touched the signer or session")

    monkeypatch.setattr(cli, "macos_demo_signer_v1", forbidden)
    monkeypatch.setattr(cli, "BtcDemoRuntimeV1", forbidden)
    assert cli.main(["--config", str(path), "--prepare-event-clock"]) == 0
    packet = json.loads(capsys.readouterr().out)
    config = packet["prepared_config"]
    receipt = packet["preparation"]
    assert config == dict(runtime.config, schema="btc_demo_bounded_host_preparation.v2")
    assert receipt["config_digest"] == digest(config)
    assert receipt["duration_seconds"] == 7200
    assert receipt["close_confirmation_tail_seconds"] == 120
    assert receipt["occupied_market_source"] == "DEMO_PUBLIC_WS_MARK_AND_BOOKS5"
    assert receipt["orders_sent"] == 0 and not receipt["session_started"] and not venue.calls
    assert path.read_text() == original and not runtime.root.exists()


@pytest.mark.parametrize("outcome", ["REJECTED", "UNKNOWN"])
def test_failed_entry_transport_and_restart_keep_original_attempt(runtime_case, outcome):
    from contextlib import contextmanager
    from types import SimpleNamespace

    fixture, start, venue = runtime_case
    config = dict(fixture.config, schema="btc_demo_bounded_host_preparation.v2")
    operator_start = replace(start, prepared_config_digest=digest(config))
    submitted = []

    class RecordedFailure:
        @contextmanager
        def open(self, request, *, timeout):
            order = json.loads(request.data)
            submitted.append(order["clOrdId"])
            if outcome == "UNKNOWN":
                raise TimeoutError("offline timeout after dispatch")
            body = json.dumps(
                dict(code="1", data=[dict(sCode="51000", ordId="", clOrdId=order["clOrdId"])])
            ).encode()
            yield SimpleNamespace(status=200, url=request.full_url, read=lambda: body)

    def create():
        return runtime_module.BtcDemoRuntimeV1(
            config=config,
            signing_handle=fixture.handle,
            clock=lambda: venue.clock,
            execution_integrity_backend=fixture.integrity,
            opener_factory=RecordedFailure,
        )

    r = create()
    try:
        reg = r.start_or_recover_v1(operator_start=operator_start)
        for _ in range(8):
            r.step_v1()
            if submitted:
                break
            venue.clock += 1
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        rows = [
            json.loads(p.read_bytes())
            for p in (r.root / "slot3-observations/events").glob("*.json")
        ]
        (transport,) = [x for x in rows if x["stage"] == "transport_readback"]
        assert transport["outcome"] == outcome and transport["client_order_id"] == submitted[0]
        assert transport["socket_call_monotonic_ns"] <= transport["transport_end_monotonic_ns"]
        assert ("response_read_end_monotonic_ns" in transport) == (outcome == "REJECTED")
        (rid,) = r.owner.execution_links_v1(active_only=True)
        for cold in (False, True):
            if cold:
                r.close()
                r = create()
                assert r.start_or_recover_v1(operator_start=operator_start) == reg
            with pytest.raises(ValueError):
                r.step_v1()
            assert r.owner.read_authenticated_net_reversal_v1(rid) is None
            assert len(submitted) == 1 and not venue.fills and not venue.orders
        assert not list((r.root / "slot3-observations/bookings").glob("*.json"))
    finally:
        r.close()
