import json
from datetime import datetime
from decimal import Decimal
import pytest
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
    BtcDemoRuntimeV1,
    run_btc_demo_bounded_host_v1,
)


@pytest.mark.parametrize("filled", [False, True])
def test_expired_unknown_session_keeps_hold_and_allows_late_evidence(
    runtime_case, filled, monkeypatch
):
    from scripts.ops.close_btc_demo_expired_unsent_v1 import close_expired_unsent_v1
    from src.ops.btc_demo_session_pending_v1 import ENDED_PENDING
    from src.ops.btc_demo_session_control_v1 import require_risk_window_v1

    runtime, start, venue = runtime_case
    venue.timeout_posts = {1}
    registration = runtime.start_or_recover_v1(operator_start=start)
    for _ in range(10):
        runtime.step_v1()
        if venue.post_count:
            break
        venue.clock += 2
        venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
    assert venue.post_count == 1
    (order,) = venue.orders
    original_position, original_fills = venue.position, list(venue.fills)
    venue.orders.clear()
    venue.position = None
    venue.fills.clear()
    venue.clock = datetime.fromisoformat(registration.deadline_utc).timestamp() + 1
    # The original close path tries to reconcile the unknown submit and retains it.
    progress = run_btc_demo_bounded_host_v1(
        runtime=runtime,
        operator_start=start,
        clock=lambda: venue.clock,
        sleep=lambda _: setattr(
            venue, "clock", datetime.fromisoformat(registration.deadline_utc).timestamp() + 121
        ),
    )
    assert progress["status"] == "CLOSE_UNCONFIRMED_HOLD_RETAINED"
    held = runtime.owner.active_sum_v1()
    assert held > 0
    runtime.close()

    def end():
        return close_expired_unsent_v1(
            runtime.config, start, clock=lambda: venue.clock, end_pending=True
        )

    calls = len(venue.calls)
    path = runtime.root / "bounded-host-progress.json"
    for altered in (
        dict(progress, operator_start_digest="f" * 64),
        dict(progress, status="CONFIRMED_NO_ENTRY"),
        dict(progress, session_id="unrelated"),
        dict(progress, registration_digest="0" * 64),
        dict(progress, observed_at_utc=registration.deadline_utc),
    ):
        path.write_text(json.dumps(altered))
        with pytest.raises(ValueError, match="PENDING_END_EVIDENCE_MISMATCH"):
            end()
    path.write_text(json.dumps(dict(progress, detail="foreign")))
    with pytest.raises(ValueError, match="PENDING_ORIGINAL_EVENT_REQUIRED"):
        end()
    path.write_text(json.dumps(progress))
    with pytest.raises(ValueError, match="FUTURE_RECEIPT"):
        close_expired_unsent_v1(
            runtime.config, start, clock=lambda: venue.clock - 1, end_pending=True
        )
    with pytest.raises(ValueError, match="EXPLICIT_MODE_REQUIRED"):
        close_expired_unsent_v1(runtime.config, start, clock=lambda: venue.clock, end_pending=1)
    event_root = runtime.root / "host-events"
    matches = [p for p in event_root.glob("*.json") if json.loads(p.read_bytes()) == progress]
    assert len(matches) == 1
    original = matches[0]
    moved = original.with_suffix(".missing")
    original.rename(moved)
    try:
        with pytest.raises(ValueError, match="PENDING_ORIGINAL_EVENT_REQUIRED"):
            end()
    finally:
        moved.rename(original)
    with pytest.raises(ValueError, match="ORIGINAL_POLICY_CHANGED"):
        close_expired_unsent_v1(
            dict(runtime.config, entry_budget_policy_sha256="f" * 64),
            start,
            clock=lambda: venue.clock,
            end_pending=True,
        )
    from scripts.ops import reconcile_slot3_manual_close_v1 as manual

    def reject_signer(*args, **kwargs):
        pytest.fail("manual recovery must not request signing access")

    def denied():
        with monkeypatch.context() as m:
            m.setattr(manual, "macos_demo_signer_v1", reject_signer)
            with pytest.raises(ValueError, match="PENDING_END_REQUIRES_ORIGINAL_RECONCILIATION"):
                manual.reconcile(runtime.config, start, "123")

    ended = end()
    denied()
    assert ended["status"] == ENDED_PENDING and ended["hold_retained"]
    assert end() == ended
    assert len(venue.calls) == calls
    from src.ops.btc_demo_prior_session_v1 import prior_session_entry_guard_v1
    from src.ops.btc_demo_manual_close_v1 import book_manual_close_v1

    def sibling():
        return prior_session_entry_guard_v1(
            runtime.root.parent / "other", registration.account_identity
        )

    with pytest.raises(ValueError, match="PRIOR_SESSION_HOLD"), sibling():
        pytest.fail("new exposure allowed")
    cold = BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        assert cold.start_or_recover_v1(operator_start=start) == registration
        assert cold.owner.active_sum_v1() == held
        with pytest.raises(ValueError, match="NEW_RISK_WINDOW_CLOSED"):
            require_risk_window_v1(cold.owner, now_utc=registration.started_at_utc)
        assert (
            run_btc_demo_bounded_host_v1(
                runtime=cold, operator_start=start, clock=lambda: venue.clock
            )
            == ended
        )
        with pytest.raises(ValueError, match="EXPIRED_SESSION_REQUIRED"):
            book_manual_close_v1(cold.owner, close_order_id="123", signing_handle=None)
        assert len(venue.calls) == calls
        assert cold.finish_v1() == ended
        with pytest.raises(ValueError, match="NEW_RISK_WINDOW_CLOSED"):
            cold.step_v1()
        assert len(venue.calls) == calls
        from src.ops.btc_demo_session_pending_v1 import validate_pending_end_v1

        receipt = cold.owner._bounded_demo_session_control["pending_end_receipt"]
        for changes in (
            dict(sequence=True),
            dict(identity_digest="0" * 64),
            dict(reservation_id="unrelated"),
            dict(foreign=True),
        ):
            with pytest.raises(ValueError, match="EVIDENCE_MISMATCH"):
                validate_pending_end_v1(cold.owner, registration, dict(receipt, **changes))
        assert cold.owner.active_sum_v1() == held
        (rid,) = cold.owner.execution_links_v1(active_only=True)
        if filled:
            venue.orders.append(order)
            venue.position, venue.fills = original_position, original_fills
        else:
            venue.orders.append(dict(order, state="canceled", accFillSz="0"))
        host = cold._ensure_portfolio_v1()
        observed, _ = host.observe_authenticated_execution_reconciliation_v1(
            {"LANE_3": cold.bound}, proof_root=cold.proof_root
        )
        evidence = observed.execution_reconciliation[rid]
        assert evidence["matched"] and evidence["reservation_released"] is (not filled)
        assert cold.owner.active_sum_v1() == (held if filled else 0) and venue.post_count == 1
        after = len(venue.calls)
        assert cold.finish_v1()["hold_retained"] is filled
        assert len(venue.calls) == after
        with pytest.raises(ValueError, match="EXPIRED_SESSION_REQUIRED"):
            book_manual_close_v1(cold.owner, close_order_id="123", signing_handle=None)
    finally:
        cold.close()
    denied()
    clarified = end()
    assert clarified["reconciliation_matched"] and clarified["hold_retained"] is filled
    assert clarified["reconciliation_outcome"] == (
        "CONFIRMED_FILLED" if filled else "CONFIRMED_CANCELED"
    )

    if filled:
        with pytest.raises(ValueError, match="PRIOR_SESSION_HOLD"), sibling():
            pytest.fail("new exposure allowed")
    else:
        with sibling():
            pass
    assert end() == clarified
    path.write_text(json.dumps(dict(progress, detail="foreign-after")))
    with pytest.raises(ValueError, match="PENDING_END_RECEIPT_CHANGED"):
        end()
    path.write_text(json.dumps(progress))
    assert end() == clarified
    assert venue.post_count == 1
    assert all("BTC-USD" not in endpoint for _, endpoint in venue.calls) or venue.native.startswith(
        "BTC-"
    )
