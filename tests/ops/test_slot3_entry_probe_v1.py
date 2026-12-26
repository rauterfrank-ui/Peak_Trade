"""Offline checks for an independently authorized, ranked testnet entry."""

from datetime import datetime, timedelta, timezone
from dataclasses import replace
from threading import Event
import pytest
from tests.ops.test_slot3_ranked_xperp_session_v1 import (
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from src.ops.btc_demo_session_control_v1 import BoundedDemoSessionRegistrationV1, utc_v1
from src.ops.btc_demo_runtime_v1 import _entry_clock_blocker


def test_exchange_minute_boundary_and_freshness():
    assert _entry_clock_blocker(54.99, 55) is None
    assert _entry_clock_blocker(55, 56) == "SLOT3_ENTRY_MINUTE_ROLLOVER"
    assert _entry_clock_blocker(60, 65) == "SLOT3_ENTRY_MARK_CLOCK"
    assert _entry_clock_blocker(60, 59) == "SLOT3_ENTRY_MARK_CLOCK"


def test_account_first_and_balance_waits_for_settlement():
    from src.ops.btc_demo_lane3_v2 import _entry_reads
    from src.ops.slot3_demo_ranked_binding_v1 import RankedDemoBoundV1

    bound = object.__new__(RankedDemoBoundV1)
    fees = Event()
    instruments = Event()
    calls = []

    class Reader:
        def read_original_v1(self, key):
            calls.append(key)
            if key == "instruments":
                assert fees.wait(3)
                instruments.set()
            elif key == "fees":
                fees.set()
            elif key == "balance":
                assert instruments.is_set()
            return {}, datetime.now(timezone.utc), b"{}"

    keys = ("account", "instruments", "balance", "fees", "positions", "pending", "book")
    stream = _entry_reads(Reader(), {k: (k, {}) for k in keys}, bound)
    assert next(stream)[0] == "account" and calls == ["account"]
    rows = dict(stream)
    assert set(rows) == set(keys[1:])
    assert rows["balance"][1] >= rows["instruments"][1]


def test_demo_clock_integrity_and_scope():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    r = BoundedDemoSessionRegistrationV1(
        session_id="slot3-demo-one",
        account_identity="demo",
        instrument_id="okx-demo",
        native_id="BTC-USD_UM_XPERP-271231",
        started_at_utc=start.isoformat(),
        operator_start_digest="a" * 64,
    )
    assert "single_signal_probe" not in r.record_v1()
    probe = replace(r, single_signal_probe=True)
    assert utc_v1(probe.deadline_utc) == start + timedelta(seconds=3600)
    assert probe.digest_v1() != r.digest_v1()
    timed = replace(
        probe,
        first_booking_utc=(start + timedelta(seconds=3599)).isoformat(),
        first_booking_source="b" * 64,
    )
    verified = replace(timed, clock_digest=timed._clock_digest())
    assert BoundedDemoSessionRegistrationV1(**verified.record_v1()) == verified
    assert verified.digest_v1() == probe.digest_v1()
    assert utc_v1(verified.deadline_utc) == start + timedelta(seconds=10799)
    late = replace(timed, first_booking_utc=probe.deadline_utc)
    for wrong in (
        timed,
        replace(verified, first_booking_source="c" * 64),
        replace(probe, session_id="slot3-demo-scheduled-2"),
        replace(late, clock_digest=late._clock_digest()),
    ):
        with pytest.raises(ValueError):
            wrong.validate_v1()


def test_one_confirmed_direction_before_reservation(runtime_case):
    from decimal import Decimal
    from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1
    from src.ops.btc_demo_session_control_v1 import ENTRY_PROBE_ACTION
    from src.ops.btc_demo_bounded_host_v1 import digest
    from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
        load_current_productive_sidestate_confirmation_cursor_v1 as read_cursor,
    )
    from tests.ops.test_slot3_demo_mark_stream_v1 import Slot3DemoMarkStreamV1, acknowledge

    class IdleStream(Slot3DemoMarkStreamV1):
        def start_v1(self):
            acknowledge(self)

        def next_v1(self, timeout):
            return None

    fixture, start, venue = runtime_case
    config = dict(fixture.config, schema="btc_demo_bounded_host_preparation.v2")
    operator = replace(start, action=ENTRY_PROBE_ACTION, prepared_config_digest=digest(config))

    def create():
        return BtcDemoRuntimeV1(
            config=config,
            signing_handle=fixture.handle,
            clock=lambda: venue.clock,
            execution_integrity_backend=fixture.integrity,
            opener_factory=lambda: venue,
            occupied_stream_factory=IdleStream,
        )

    runtime = create()
    try:
        initial = runtime.start_or_recover_v1(operator_start=operator)
        assert not initial.first_booking_utc
        with pytest.raises(ValueError):
            replace(operator, action=start.action).validate_v1(
                config=config, now_unix=venue.clock, existing_registration=initial
            )
        for _ in range(10):
            runtime.step_v1()
            if venue.post_count:
                break
            venue.clock += 1
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        assert venue.post_count == 1 and runtime.registration == initial
        carrier = read_cursor(runtime.cursor)["cap61_confirmation_state"][
            "confirmation_side_carrier"
        ]
        side = carrier[
            "bull_confirmation_state" if venue.direction == 1 else "bear_confirmation_state"
        ]
        assert side["assessment_state"] == "confirmed"
        assert side["distinct_confirmation_observation_count"] == 1
        venue.clock += 1
        runtime.step_v1()
        booked = runtime.registration
        assert booked.first_booking_source and booked.digest_v1() == initial.digest_v1()
    finally:
        runtime.close()
    cold = create()
    try:
        assert cold.start_or_recover_v1(operator_start=operator) == booked
        assert venue.post_count == 1
    finally:
        cold.close()
