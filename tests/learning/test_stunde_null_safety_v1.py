"""Offline safety observations and original veto boundaries in private test roots."""

from decimal import Decimal
import json
from dataclasses import replace
from pathlib import Path

import pytest

from src.learning import stunde_null_safety_v1 as x
from src.ops.btc_demo_bounded_post_owner_v1 import BtcDemoBoundedPostOwnerV1 as Owner
from src.ops.btc_demo_kill_switch_v1 import write_demo_gate_v1, slot3_demo_gate_path_v1
from src.ops.managed_filegate_v1 import ManagedFilegateV1
from tests.ops.test_managed_filegate_v1 import safety as safety, CurrentPostSafetyContextV1
from tests.ops.test_full_core_current_productive_envelope_bound_single_use_external_effect_send_seam_v1 import (
    _plan,
    bind_final_order_envelope_from_venue_plan_v1,
)
from tests.learning import test_killswitch_offline_ddo_handoff_v1 as handoff
from tests.ops.conftest import (
    n1_path_reservation as n1_path_reservation,
    _capital_observation_process_isolation_v1 as _capital_observation_process_isolation_v1,
)
from tests.ops import test_slot3_demo_mark_stream_v1 as original
from tests.ops.test_slot3_demo_mark_stream_v1 import (
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)

SCOPE = dict(
    revision="1" * 40,
    session="test",
    lane="SHADOW",
    account="account",
    host="host",
    instrument="BTC",
    native="BTC-FUTURES",
    price_unit="USD/BTC",
    stores="a" * 64,
    observer="independent",
    responder="execution",
    policy="b" * 64,
)


def plan_for(**actions):
    return x.register(
        scope=SCOPE.copy(),
        registered_ns=1,
        windows=[
            dict(cycle="A", start_ns=2, end_ns=6, due_ns=8, actions=actions),
            dict(cycle="B", start_ns=6, end_ns=9, due_ns=10, actions={}),
        ],
    )


def sample(plan, **changes):
    return (
        dict(
            plan=plan["sha256"],
            cycle="A",
            observer="independent",
            decision="c" * 64,
            proof="d" * 64,
            event_ns=3,
            heartbeat_ns=4,
            known_ns=5,
            contracts=2,
            basis="100",
            mark="200",
            warmup_complete=True,
            regime_ok=True,
            price_basis_ok=True,
            max_drawdown=0,
        )
        | changes
    )


def check(plan, obs, now=10):
    return x.reference(plan, plan_pin=plan["sha256"], observations=obs, as_of_ns=now)["body"][
        "records"
    ]


@pytest.mark.parametrize(
    "qty,high,low", [(1, "FAVORABLE", "ADVERSE"), (-1, "ADVERSE", "FAVORABLE"), (0, "FLAT", "FLAT")]
)
def test_extreme_move_is_not_a_kill_or_exemption(qty, high, low):
    p = plan_for(BLOCK="envelope")
    for price, want in [("200", high), ("1", low)]:
        row = sample(p, contracts=qty, mark=price)
        record = check(p, {"A": row})["A"]
        assert (record["move"], record["status"]) == (want, "PASS")
        blocked = check(p, {"A": dict(row, max_drawdown=0.25)})["A"]
        assert (blocked["move"], blocked["reason"]) == (want, "DRAWDOWN_KILL")


def test_independent_coverage_and_owner_precedence():
    p = plan_for()
    assert check(p, {}, 7) == dict.fromkeys("AB", {"status": "PENDING"})
    assert check(p, {}, 10) == dict.fromkeys("AB", {"status": "UNOBSERVED"})
    bad = sample(p, max_drawdown=0.8, price_basis_ok=False, regime_ok=False)
    r = check(p, {"A": bad})
    assert r["A"]["reason"] == "PRICE_BASIS_INVALID" and r["A"]["move"] == "UNTRUSTED"
    assert r["A"]["factors"] == ["price_basis_ok", "regime_ok", "max_drawdown"]
    assert check(p, {"A": dict(bad, price_basis_ok=True)})["A"]["status"] == "EXIT_ONLY"
    assert r["B"]["status"] == "UNOBSERVED"
    for change in (dict(known_ns=9), dict(event_ns=1), dict(heartbeat_ns=6), dict(known_ns=2)):
        assert check(p, {"A": bad | change})["A"]["status"] == "UNOBSERVED"
    assert check(p, {"A": bad}, 4)["A"]["status"] == "PENDING"


@pytest.mark.parametrize(
    "change",
    [
        dict(observer="execution"),
        dict(cycle="B"),
        dict(plan="a" * 64),
        dict(killstate_active=True),
        dict(mark="NaN"),
        dict(contracts=False),
        dict(proof="c" * 64),
        dict(max_drawdown=float("nan")),
        dict(regime_ok=1),
    ],
)
def test_no_foreign_or_switch_derived_sample(change):
    p = plan_for()
    with pytest.raises(ValueError):
        check(p, {"A": sample(p) | change})


def test_no_posthoc_registration_or_gaps():
    p = plan_for()
    args = {k: v for k, v in p["body"].items() if k != "schema"}
    for change in (
        dict(registered_ns=2),
        dict(scope=dict(SCOPE, observer="execution")),
        dict(scope=dict(SCOPE, lane="LIVE")),
    ):
        with pytest.raises(ValueError):
            x.register(**(args | change))
    for change in (dict(start_ns=7), dict(cycle="A"), dict(actions={"RELEASE": "anything"})):
        with pytest.raises(ValueError):
            x.register(**(args | dict(windows=[args["windows"][0], args["windows"][1] | change])))
    p["body"]["scope"]["account"] = "elsewhere"
    with pytest.raises(ValueError):
        check(p, {})


def test_durable_veto_survives_failed_learning_and_reopen(safety, tmp_path):
    order = _plan()
    envelope = bind_final_order_envelope_from_venue_plan_v1(
        replace(
            order,
            instrument_id=SCOPE["instrument"],
            venue_native_payload=dict(order.venue_native_payload, instId=SCOPE["native"]),
        ),
        admission_ref="TEST",
        provenance_ref="TEST",
        creation_epoch="2026-09-15T21:20:00Z",
    )
    p = plan_for(BLOCK=envelope.envelope_digest)
    assert safety.path.is_relative_to(tmp_path)
    for cause in ("R01", "R06"):
        safety.writer.kill_v1(cause=cause, reason="offline incident")
    anchor = x.digest(safety.writer.inspect_stop_v1())

    def observe(writer, cycle="A"):
        return x.stopped(
            p,
            plan_pin=p["sha256"],
            cycle=cycle,
            writer=writer,
            stop_pin=anchor,
            context=CurrentPostSafetyContextV1(envelope, str(safety.path)),
        )

    first = observe(safety.writer)
    assert {"R01", "R06"} <= set(first["body"]["causes"])
    assert check(p, {})["A"]["status"] == "UNOBSERVED"
    with pytest.raises(ValueError, match="ENVELOPE"):
        observe(safety.writer, "B")
    capture = handoff.capture
    blocked = tmp_path / "unavailable"
    blocked.touch()
    binding = capture.DdoCaptureBindingV0(ledger_path=blocked / "ddo.jsonl")
    capture.bind_host_cycle_capture_context_v0(
        binding,
        event_ts_unix=1700000100,
        session_id="test",
        cycle_index=1,
        repository_sha=SCOPE["revision"],
    )
    token = capture.bind_capture_session_v0(binding)
    try:
        ctx = handoff.SafetyKernelOfflineReplayContextV0(
            killswitch_blocked=True,
            safety_decision_allowed=False,
            safety_exit_signal=handoff.PolicySignalV0(
                triggered=True, reason_code="killswitch_blocked"
            ),
        )
        result = handoff.evaluate_offline_safety_kernel_boundary_v0(ctx)
        assert "killswitch_blocked" in result.reason_codes and binding.last_error is not None
        assert observe(safety.writer) == first
    finally:
        capture.reset_capture_session_v0(token)
    assert check(p, {"A": sample(p)})["A"]["status"] == "PASS"
    assert (
        observe(
            ManagedFilegateV1(
                state_path=safety.path, root=safety.writer.root, clock=lambda: safety.clock[0]
            )
        )
        == first
    )
    safety.writer.kill_v1(cause="R04", reason="new event")
    with pytest.raises(ValueError, match="SAFETY_STOP"):
        observe(safety.writer)


def measure(p, action, receipt, **changes):
    r = x.sealed(
        dict(
            plan=p["sha256"],
            cycle="A",
            responder="execution",
            action=action,
            target="target",
            event_ns=4,
            known_ns=7,
            proof="f" * 64,
            receipt=receipt,
        )
        | changes
    )
    return x.effects(
        p,
        plan_pin=p["sha256"],
        cycle="A",
        as_of_ns=9,
        replies={action: r},
        reply_pins={action: r["sha256"]},
    )["body"]["actions"][action]["status"]


@pytest.mark.parametrize(
    "action,receipt,invalid",
    [
        (
            "BLOCK",
            dict(
                veto=x.VETO,
                sends=0,
                before=-2,
                after=-2,
                reservation_before="a" * 64,
                reservation_after="a" * 64,
            ),
            [dict(sends=1), dict(veto="KILLED"), dict(after=0), dict(reservation_after="b" * 64)],
        ),
        (
            "CANCEL",
            dict(terminal="CANCELLED", open_orders=False),
            [dict(terminal="TIMEOUT"), dict(open_orders=True)],
        ),
        (
            "REDUCE",
            dict(before=-3, fill=2, after=-1, reconciled=True),
            [dict(fill=4, after=1), dict(after=0, fill=3), dict(reconciled=False)],
        ),
        (
            "CLOSE",
            dict(before=3, fill=-3, after=0, reconciled=True),
            [dict(fill=-2, after=1), dict(fill=-4), dict(reconciled=False)],
        ),
    ],
)
def test_action_specific_readback(action, receipt, invalid):
    p = plan_for(**{action: "target"})
    assert measure(p, action, receipt) == "CONFIRMED"
    for change in invalid:
        assert measure(p, action, receipt | change) == "UNPROVEN"
    for change in (
        dict(target="other"),
        dict(cycle="B"),
        dict(responder="independent"),
        dict(known_ns=10),
    ):
        with pytest.raises(ValueError):
            measure(p, action, receipt, **change)
    r = x.effects(p, plan_pin=p["sha256"], cycle="A", as_of_ns=10, replies={}, reply_pins={})
    assert r["body"]["actions"] == {action: dict(status="OUTSTANDING")}


def test_no_report_from_missing_or_relabelled_evidence():
    body = dict(
        schema=x.VERSION,
        register=x.start.REGISTER,
        authority="NONE",
        archive="a" * 64,
        tests="b" * 64,
        n1="c" * 64,
        alpha="d" * 64,
    )
    for change in (dict(authority="LIVE"), dict(archive=None), dict(register="a" * 64)):
        r = x.sealed(body | change)
        with pytest.raises(ValueError, match="SAFETY_REPORT"):
            x.project(b"", r, report_pin=r["sha256"])


def test_same_plan_missing_observer_and_independent_effects():
    p = plan_for(CANCEL="order", REDUCE="position")
    anchor = p["sha256"]
    assert check(p, {})["A"]["status"] == "UNOBSERVED"
    r = x.sealed(
        dict(
            plan=anchor,
            cycle="A",
            responder="execution",
            action="CANCEL",
            target="order",
            event_ns=4,
            known_ns=7,
            proof="f" * 64,
            receipt=dict(terminal="CANCELLED", open_orders=False),
        )
    )

    def readback():
        return x.effects(
            p,
            plan_pin=anchor,
            cycle="A",
            as_of_ns=8,
            replies={"CANCEL": r},
            reply_pins={"CANCEL": r["sha256"]},
        )["body"]["actions"]

    result = readback()
    assert result["CANCEL"]["status"] == "CONFIRMED" and result["REDUCE"]["status"] == "OUTSTANDING"
    assert result == readback()
    r["body"]["target"] = "wrong"
    with pytest.raises(ValueError):
        readback()


def test_s4_stop_at_reversal(runtime_case, monkeypatch, tmp_path):
    fixture, _, venue = runtime_case
    path = slot3_demo_gate_path_v1(fixture.root)
    assert path.resolve().is_relative_to(tmp_path.resolve())
    auth = Owner.authorization_v1
    stopped = []
    veto = []

    class EndCheck(Exception):
        pass

    from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1

    step = BtcDemoRuntimeV1.step_v1

    def inspect(rt):
        try:
            return step(rt)
        except (ValueError, RuntimeError) as err:
            if stopped:
                veto.append(str(err)[:150])
                assert veto[-1] == x.VETO
                assert venue.net_count == 0 and venue.post_count == 1
                if len(veto) == 2:
                    raise EndCheck()
            raise

    monkeypatch.setattr(BtcDemoRuntimeV1, "step_v1", inspect)

    def set_stop(self, envelope, *, action, **kw):
        if action == "DIRECT_DOUBLE_PLAY_REVERSAL":
            before = (
                venue.post_count,
                venue.net_count,
                venue.position["pos"],
                kw["owner"].active_sum_v1(),
            )
            assert before[0:2] == (1, 0) and before[3] > 0
            if stopped:
                assert stopped[0][1:] == (before, envelope.envelope_digest)
                return auth(self, envelope, action=action, **kw)
            assert (
                Path(write_demo_gate_v1(fixture.config, stop_reason="S4 offline reversal")) == path
            )
            stopped.append((kw["owner"], before, envelope.envelope_digest))
        return auth(self, envelope, action=action, **kw)

    monkeypatch.setattr(Owner, "authorization_v1", set_stop)
    with pytest.raises(EndCheck):
        original.test_two_flips_from_queued_demo_marks_and_terminal_readback(
            runtime_case, "continuous", monkeypatch
        )
    ((owner, before, envelope_id),) = stopped
    assert before == (
        venue.post_count,
        venue.net_count,
        venue.position["pos"],
        owner.active_sum_v1(),
    )
    steps = [
        json.loads(p.read_bytes())
        for p in (fixture.root / "slot3-observations/events").glob("*.json")
    ]
    crossed = [r for r in steps if (r.get("scope") or {}).get("switched")]
    assert len(crossed) == 1

    assert veto == [x.VETO, x.VETO]
    assert x._confirmed(
        "BLOCK",
        dict(
            veto=veto[-1],
            sends=venue.net_count,
            before=int(Decimal(before[2])),
            after=int(Decimal(venue.position["pos"])),
            reservation_before=x.digest(str(before[3])),
            reservation_after=x.digest(str(owner.active_sum_v1())),
        ),
    )
