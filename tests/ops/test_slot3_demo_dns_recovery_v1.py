"""Slot 3 continues its own Demo session after losing the first submit response."""

import socket
from contextlib import contextmanager
from decimal import Decimal

from src.ops.btc_demo_bounded_host_v1 import run_btc_demo_bounded_host_v1
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    no_network as no_network,
    runtime_case as runtime_case,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def test_slot3_dns_outage_after_unconfirmed_demo_submit(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    venue.timeout_posts = {1}
    runtime.start_or_recover_v1(operator_start=start)
    for _ in range(8):
        runtime.step_v1()
        if venue.post_count:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 1 and venue.position is not None
    original_order = dict(venue.orders[0])
    original_position = dict(venue.position)
    held = runtime.owner.local_commitment_readback_v1().active_commitment_sum
    assert held > 0
    restored_at = venue.clock + 49
    open_original = venue.open
    failures = []
    matched = []

    @contextmanager
    def open_after_gap(request, timeout):
        if venue.clock < restored_at:
            assert request.get_method() == "GET"
            failures.append(venue.clock)
            raise socket.gaierror(socket.EAI_AGAIN, "offline DNS outage")
        with open_original(request, timeout) as response:
            yield response

    monkeypatch.setattr(venue, "open", open_after_gap)

    def sleep(seconds):
        assert venue.post_count == 1 and venue.orders == [original_order]
        assert venue.position == original_position
        if venue.clock < restored_at:
            assert runtime.owner.local_commitment_readback_v1().active_commitment_sum == held
            venue.clock = min(restored_at, venue.clock + 10)
            return
        links = runtime.owner.execution_links_v1()
        assert links and all(row["reconciliation"]["matched"] for row in links.values())
        matched.append(venue.clock)
        venue.clock = venue.start + 3600

    result = run_btc_demo_bounded_host_v1(
        runtime=runtime, operator_start=start, clock=lambda: venue.clock, sleep=sleep
    )
    assert len(failures) >= 2 and matched
    assert result["status"] == "CONFIRMED_CLOSED"
    assert venue.post_count == 2 and venue.net_count == 0
    assert result["result"]["session_result"]["reversal_count"] == 0
