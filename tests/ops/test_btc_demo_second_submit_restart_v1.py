"""Offline process-restart regressions for a submitted BTC net reversal awaiting fills."""

from contextlib import contextmanager, ExitStack
from dataclasses import asdict
from decimal import Decimal
import json

import pytest

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.btc_demo_bounded_host_v1 import BtcDemoHostStartV1
from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1
from tests.ops.test_btc_demo_bounded_host_v1 import (
    runtime_case as runtime_case,
    demo_entry as demo_entry,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


@contextmanager
def _only_closing_fill_visible(venue, monkeypatch):
    """Expose the close leg of the last order until its opening leg fills."""
    order = venue.orders[-1]
    closing, opening = [row for row in venue.fills if row["ordId"] == order["ordId"]]
    assert closing["tradeId"] != opening["tradeId"]
    assert Decimal(closing["fillSz"]) + Decimal(opening["fillSz"]) == Decimal(order["sz"])
    partial = dict(
        order, state="partially_filled", accFillSz=closing["fillSz"], uTime=closing["fillTime"]
    )
    response = venue.response

    def partial_response(path, query):
        if path.endswith("/orders-pending"):
            return [dict(partial)]
        rows = response(path, query)
        if path.endswith("/orders-history"):
            return [row for row in rows if row["ordId"] != order["ordId"]]
        return rows

    with monkeypatch.context() as patch:
        patch.setattr(venue, "response", partial_response)
        patch.setattr(venue, "orders", [*venue.orders[:-1], partial])
        patch.setattr(venue, "fills", [row for row in venue.fills if row != opening])
        patch.setattr(venue, "position", None)
        yield


def _assert_partial_fill_wait(runtime, venue, rid):
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    booking = runtime.owner.read_authenticated_net_reversal_v1(rid)
    assert abs(Decimal(booking["position_contracts"])) == Decimal(venue.orders[-1]["accFillSz"])
    before = restore_layered_core_episode_v1(runtime.cursor)
    posts = venue.post_count
    calls = len(venue.calls)
    with pytest.raises(
        ValueError,
        match=(
            "^BTC_DEMO_NET_RECONCILIATION_REQUIRED:NET_REVERSAL_FULL_FILL_REQUIRED:"
            "CONFIRMED_PARTIALLY_FILLED$"
        ),
    ):
        runtime.step_v1()
    assert any(
        method == "GET" and path.split("?")[0].endswith("/fills")
        for method, path in venue.calls[calls:]
    )
    assert venue.post_count == posts
    assert runtime.owner.read_authenticated_net_reversal_v1(rid) == booking
    assert len(runtime.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][rid]) == 1
    assert restore_layered_core_episode_v1(runtime.cursor) == before


def _exit_after_second_reversal(runtime, start, venue, handoff):
    """Record exchange-side evidence and interrupt the writer without teardown."""
    import os
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    assert venue.net_count == 2 and venue.post_count == 3
    (rid,) = runtime.owner.execution_links_v1(active_only=True)
    booking = runtime.owner.read_authenticated_net_reversal_v1(rid)
    history = runtime.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][rid]
    assert len(history) == 1
    assert booking["client_order_id"] != venue.orders[-1]["clOrdId"]
    snapshot = restore_layered_core_episode_v1(runtime.cursor)
    # Only the simulated exchange and test expectations travel to the reader.
    # The BTC runtime must reopen its own cursor, journal and position proofs.
    packet = dict(
        config=runtime.config,
        start=asdict(start),
        rid=rid,
        booking=booking["booking_digest"],
        episode=booking["envelope_digest"],
        snapshot=snapshot.snapshot_id,
        steps=snapshot.mechanical_step_count,
        window=venue.candles(mark=True),
        clock=venue.clock,
        mark=str(venue.mark),
        position=venue.position,
        orders=venue.orders,
        fills=venue.fills,
        histories=venue.histories,
    )
    handoff.write_text(json.dumps(packet))
    os._exit(73)


def _run_second_reversal_writer(runtime, start, venue, handoff, cut, monkeypatch):
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    runtime.start_or_recover_v1(operator_start=start)
    for _ in range(8):
        runtime.step_v1()
        if venue.position is not None:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 1

    if cut == "before_ack":
        submit = venue.submit

        def interrupt_before_response(body):
            order = submit(body)
            if venue.net_count == 2:
                assert venue.calls[-1] == ("POST", "/api/v5/trade/order")
                _exit_after_second_reversal(runtime, start, venue, handoff)
            return order

        venue.submit = interrupt_before_response

    # Deliver holds up to #8, switch at #9, hold #10, then switch back at #11.
    for number in range(2, 12):
        before = restore_layered_core_episode_v1(runtime.cursor)
        side = 1 if Decimal(venue.position["pos"]) > 0 else -1
        reference = Decimal(str(before.running_reference.reference_price_r_t))
        distance = Decimal(str(before.scope.d_t))
        offset = Decimal("-1.5") if number in (9, 11) else Decimal("0.1")
        venue.mark = reference + side * distance * offset
        venue.clock += 0.25
        result = runtime.step_v1()
        assert venue.net_count == int(number >= 9) + int(number >= 11)
    assert result["status"] == "AWAITING_CONFIRMED_NET_REVERSAL"
    assert venue.calls[-1] == ("POST", "/api/v5/trade/order")
    if cut == "after_closing_fill":
        (rid,) = runtime.owner.execution_links_v1(active_only=True)
        with _only_closing_fill_visible(venue, monkeypatch):
            _assert_partial_fill_wait(runtime, venue, rid)
    else:
        assert cut == "after_ack"
    _exit_after_second_reversal(runtime, start, venue, handoff)


def _assert_unconfirmed_submit_waits(resume, venue, saved, before, monkeypatch):
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    order_id = venue.orders[-1]["ordId"]
    fills = [f for f in venue.fills if f["ordId"] == order_id]
    assert len(fills) == 2
    assert sum(Decimal(f["fillSz"]) for f in fills) == Decimal(venue.orders[-1]["sz"])
    with monkeypatch.context() as patch:
        patch.setattr(venue, "fills", [f for f in venue.fills if f["ordId"] != order_id])
        with pytest.raises(ValueError, match="^BTC_DEMO_NET_RECONCILIATION_REQUIRED:"):
            resume.step_v1()
    booking = resume.owner.read_authenticated_net_reversal_v1(saved["rid"])
    assert booking["booking_digest"] == saved["booking"]
    assert (
        len(resume.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][saved["rid"]])
        == 1
    )
    assert restore_layered_core_episode_v1(resume.cursor) == before
    assert venue.post_count == 0


@pytest.mark.parametrize("cut", ["before_ack", "after_ack", "after_closing_fill"])
def test_process_restart_after_second_submit_before_confirmed_fill(
    runtime_case, tmp_path, tmp_path_factory, request, monkeypatch, cut
):
    import os
    from pathlib import Path
    import subprocess
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        read_occupied_scope_mark_snapshot_v1,
        restore_layered_core_episode_v1,
    )

    runtime, start, venue = runtime_case
    if os.environ.get("PEAKTRADE_TEST_SECOND_FILL_WRITER") == "1":
        handoff = tmp_path_factory.getbasetemp().parent / "synthetic-venue.json"
        _run_second_reversal_writer(runtime, start, venue, handoff, cut, monkeypatch)

    handoff = tmp_path / "synthetic-venue.json"
    repo = Path(__file__).resolve().parents[2]
    writer = subprocess.run(
        [
            str(repo / "scripts/pt"),
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "writer"),
            request.node.nodeid,
        ],
        cwd=repo,
        env={**os.environ, "PEAKTRADE_TEST_SECOND_FILL_WRITER": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert writer.returncode == 73, writer.stdout + writer.stderr
    saved = json.loads(handoff.read_text())
    venue.position, venue.orders, venue.fills, venue.histories = (
        saved[key] for key in ("position", "orders", "fills", "histories")
    )
    venue.clock, venue.mark = saved["clock"], Decimal(saved["mark"])
    position = Decimal(venue.position["pos"])
    assert venue.direction * position > 0 and venue.position["instId"] == demo._NATIVE
    resume = BtcDemoRuntimeV1(
        config=saved["config"],
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        # Freeze the exchange event while GET acquisition time advances.
        response = venue.response
        tick = dict(response("/api/v5/public/mark-price", {})[0])

        def exchange_response(path, query):
            return [dict(tick)] if path.endswith("/mark-price") else response(path, query)

        monkeypatch.setattr(venue, "response", exchange_response)
        with ExitStack() as pending:
            if cut == "after_closing_fill":
                pending.enter_context(_only_closing_fill_visible(venue, monkeypatch))
            resume.start_or_recover_v1(operator_start=BtcDemoHostStartV1(**saved["start"]))
            before = restore_layered_core_episode_v1(resume.cursor)
            assert (before.snapshot_id, before.mechanical_step_count) == (
                saved["snapshot"],
                saved["steps"],
            )
            assert venue.candles(mark=True) == saved["window"]
            if cut == "after_closing_fill":
                for _ in range(2):
                    _assert_partial_fill_wait(resume, venue, saved["rid"])
            else:
                _assert_unconfirmed_submit_waits(resume, venue, saved, before, monkeypatch)
        order = venue.orders[-1]
        for number in (12, 12, 13):
            previous = restore_layered_core_episode_v1(resume.cursor)
            previous_mark = read_occupied_scope_mark_snapshot_v1(resume.cursor)
            if number == 13:
                tick["ts"] = str(int(venue.clock * 1000))
            result = resume.step_v1()
            core = restore_layered_core_episode_v1(resume.cursor)
            record = read_occupied_scope_mark_snapshot_v1(resume.cursor)
            if number == 12 and previous.mechanical_step_count == before.mechanical_step_count + 1:
                assert core == previous and record == previous_mark
                continue
            assert result == dict(status="OCCUPIED", blocker="")
            assert core.mechanical_step_count == previous.mechanical_step_count + 1
            assert core.instrument_id == resume.bound.instrument_id == before.instrument_id
            assert core.regime.value == ("bull" if position > 0 else "bear")
            mark = record["mark"]
            assert mark["previous_snapshot_id"] == previous.snapshot_id
            booking = resume.owner.read_authenticated_net_reversal_v1(saved["rid"])
            assert booking["venue_order_id"] == order["ordId"]
            assert booking["client_order_id"] == order["clOrdId"]
            assert mark["position_episode_id"] == booking["envelope_digest"]
            if number == 12:
                second_digest = booking["booking_digest"]
                assert second_digest != saved["booking"]
                assert booking["previous_episode_id"] == saved["episode"]
            assert mark["event_unix"] == int(tick["ts"]) / 1000
            assert mark["prices"][-1] == float(tick["markPx"])
        booking = resume.owner.read_authenticated_net_reversal_v1(saved["rid"])
        assert booking["booking_digest"] == second_digest
        assert Decimal(booking["position_contracts"]) == position
        assert (
            len(
                resume.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][saved["rid"]]
            )
            == 2
        )
        assert venue.post_count == 0
    finally:
        resume.close()
