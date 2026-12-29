"""Isolated controlled CORE probes. Temporary offline stores only."""

from dataclasses import replace
from datetime import datetime

import pytest

from src.learning import stunde_null_core_v1 as x
from src.ops.p5_10_productive_activation_and_binding_v1 import productive_cycle_bind_seam_v1 as host
from tests.ops.test_gge_scope_learning_configuration_cutover_v2 import _input
from trading.market_state import distinct_market_observation_acceptor_v1 as accept
from trading.master_v2 import canonical_market_context_v1 as cm
from trading.master_v2 import golden_geometry_engine_v1 as gge
from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as replay
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1 import durable_state_v1 as layers


def inp():
    return _input(100.0, host.SideState.LONG_ARMED)


key = host.InstrumentObservationKeyV1("okx_eea", inp().instrument_id, "ETH-USDT-SWAP")


def args(closes):
    return dict(
        selected=host.SelectedFutureInputV1(inp().instrument_id, key),
        initialization_observations=host._layered_core_initialization_observations_v1(
            instrument_key=key, finalized_closes=closes, last_finalized_event_ts_unix=1782820740.0
        ),
    )


def make(
    root,
    mark=100.0,
    prior=99.0,
    closes=(99.0, 102.0),
    epochs=2,
    side0=host.SideState.LONG_ARMED,
    **changes,
):
    init = args(closes)
    seed = inp()
    base = replace(
        seed,
        existing_scope=replay.initialize_canonical_scope(
            seed.canonical_market_context,
            seed.policies.scope_initialization,
            seed.scope_prerequisites,
            reinitialization_guard=seed.scope_reinitialization_guard,
        ).scope,
    )
    context = cm.with_computed_input_digest(
        replace(base.canonical_market_context, mark_price=mark, input_digest="")
    )
    event = datetime.fromisoformat(context.market_event_time).timestamp()
    state = accept.initial_observation_acceptance_state_v1(bound_instrument_key=key)
    for t, p in [(event - 1, prior), (event, mark)]:
        cand = host.ObservationCandidateV1(
            venue=key.venue,
            canonical_instrument_id=key.canonical_instrument_id,
            venue_instrument_id=key.venue_instrument_id,
            venue_event_time=t,
            mark_price=p,
        )
        curr = accept.evaluate_distinct_market_observation_v1(state, cand)
        state = curr.state_after
    cap = replay.initial_directional_confirmation_side_state_carrier_v1(
        session_id="test", venue=key.venue, instrument=key
    )
    d = gge.compute_canonical_base_geometry_magnitude_from_market_context_v1(
        context
    ).output.magnitude
    b = host.run_p5_layered_core_authority_seam_v1(
        store_root=root,
        mark_price_m_t=mark,
        mechanical_step=layers.MechanicalStepSpecV1(mark, d),
        restore_existing=False,
        **init,
    )
    assert b.ok, b.failure_codes
    v = replace(
        base,
        side_state=side0,
        canonical_market_context=context,
        current_price=mark,
        price_path=(prior, mark),
        policies=replace(
            base.policies,
            directional=replace(base.policies.directional, confirmation_epochs=epochs),
        ),
        directional_confirmation_progress=cap,
        observation_acceptance_result=curr,
        confirmation_progress_session_id="test",
        confirmation_progress_venue=key.venue,
        confirmation_progress_instrument=key,
        layered_core_authority_seal=b.seal,
        **changes,
    )
    return v, b, init


def evaluate(v, init):
    source = x.origin(**init)
    life = host.fresh_regime_sidestate_projection_lifecycle_v1(instrument_id=v.instrument_id)
    return x.trace(v, life=life, source=source, source_pin=source["sha256"])


def sample(root, **options):
    v, _, init = make(root, **options)
    return evaluate(v, init)


def differences(a, b):
    return x.compare(a, b, original_pin=a["sha256"], variant_pin=b["sha256"])["body"]["changed"]


@pytest.mark.parametrize("bull", [True, False])
def test_equality_switch_is_not_confirmation_or_fill(tmp_path, bull):
    opts = {} if bull else dict(closes=(101.0, 98.0), side0=host.SideState.SHORT_ARMED)
    v, _, init = make(tmp_path, **opts)
    a = evaluate(v, init)
    assert evaluate(v, init) == a
    t = a["body"]
    m = t["mechanics"]
    assert m["d"] == m["cm"] == 2 and m["ratio"] == 1 and m["switch"]
    assert m["post"] == ("bear" if bull else "bull")
    assert t["side"][0] == t["side"][1]
    assert t["side"][2] == ("short_armed_neutral_start" if bull else "long_armed_neutral_start")
    assert t["confirmation"] == ["active", "long", 1]
    assert t["bull"]["direction"] == "candidate" and t["intent"] is None
    assert t["kill_boundary"] == "BOUND_OFFLINE" and t["authority"] == "NONE"
    b = sample(tmp_path / "below", mark=100.5 if bull else 99.5, **opts)
    assert b["body"]["mechanics"]["ratio"] < 1
    diff = differences(a, b)
    assert diff["regime"] and diff["side"] and not diff["decision"] and not diff["intent"]


@pytest.mark.parametrize("epochs", [1, 2])
def test_one_mark_opposite_direction(tmp_path, epochs):
    a = sample(tmp_path / "a", epochs=epochs)
    b = sample(tmp_path / "b", epochs=epochs, mark=98.0)
    diff = differences(a, b)
    assert diff["signal"] and diff["direction"] and diff["confirmation"]
    assert diff["decision"] == diff["composition"] == (epochs == 1)
    assert not diff["intent"]
    assert a["body"]["decision"][0] == ("enter_long" if epochs == 1 else "observe")
    assert b["body"]["decision"][0] == ("no_action" if epochs == 1 else "observe")
    assert a["body"]["quantity"] == "NOT_BOUND" and b["body"]["intent"] is None


def test_flat_path_is_inactive(tmp_path):
    t = sample(tmp_path, mark=99.0)["body"]
    assert t["confirmation"] == ["inactive", None, None]
    assert (
        t["decision"][0] == "no_action"
        and t["bull"]["survival"] is t["bear"]["suitability"] is None
    )


@pytest.mark.parametrize("gate", ["survival", "suitability"])
def test_failed_gate_is_visible(tmp_path, gate):
    v, _, init = make(tmp_path, epochs=1)
    if gate == "survival":
        v = replace(
            v,
            policies=replace(v.policies, survival=replace(v.policies.survival, min_net_edge=999.0)),
        )
    else:
        v = replace(v, strategy_registry=replace(v.strategy_registry, entries=()))
    t = evaluate(v, init)["body"]
    assert t["bull"]["direction"] == "confirmed" and t["bull"][gate] in {
        "blocked",
        "fail",
        "no_match",
    }
    assert t["decision"][0] != "enter_long" and t["intent"] is None


@pytest.mark.parametrize(
    "alter",
    [
        dict(epochs=1),
        dict(prior=99.5),
        dict(closes=(98.0, 102.0)),
        dict(side0=host.SideState.SHORT_ARMED),
    ],
)
def test_two_changes_do_not_compare(tmp_path, alter):
    a = sample(tmp_path / "a")
    b = sample(tmp_path / "b", mark=98.0, **alter)
    with pytest.raises(ValueError, match="CORE_PAIR"):
        differences(a, b)


def test_separate_pins_and_no_retrospective_relabelling(tmp_path):
    a = sample(tmp_path / "a")
    b = sample(tmp_path / "b", mark=98.0)
    with pytest.raises(ValueError, match="CORE_PAIR"):
        differences(a, a)
    a["body"]["decision"][0] = "profitable"
    with pytest.raises(ValueError, match="SEAL"):
        differences(a, b)


@pytest.mark.parametrize(
    "field",
    [
        "regime_bull_bear_switch_evidence_path",
        "current_instrument_capital_risk_sizing_boundary_state_file",
        "productive_offline_simulated_portfolio_position_observation_v1",
        "governed_authorized_productive_parameter_seam_record",
    ],
)
def test_no_external_effects(tmp_path, field):
    v, _, init = make(tmp_path)
    with pytest.raises(ValueError, match="CORE_OFFLINE"):
        evaluate(replace(v, **{field: str(tmp_path / "forbidden")}), init)
    assert not (tmp_path / "forbidden").exists()


def test_stop_before_replay_with_context(tmp_path, monkeypatch):
    v, _, init = make(tmp_path)
    monkeypatch.setattr(x.capture, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="CORE_OFFLINE"):
        evaluate(v, init)


def test_reject_foreign_seal_and_clock(tmp_path):
    v, _, init = make(tmp_path / "a")
    other, _, _ = make(tmp_path / "b", mark=100.5)
    with pytest.raises(ValueError, match="CORE_POST"):
        evaluate(replace(v, layered_core_authority_seal=other.layered_core_authority_seal), init)
    with pytest.raises(ValueError, match="CORE_TIME"):
        evaluate(
            replace(
                v,
                canonical_market_context=replace(
                    v.canonical_market_context, decision_time="2026-06-30T11:59:59Z"
                ),
            ),
            init,
        )
    with pytest.raises(ValueError, match="CORE_DISTINCT"):
        evaluate(
            replace(v, observation_acceptance_result=other.observation_acceptance_result), init
        )
    with pytest.raises(ValueError, match="CORE_PRIOR"):
        evaluate(replace(v, price_path=(98.0, 100.0)), init)
    with pytest.raises(ValueError, match="CORE_BINDING"):
        evaluate(replace(v, confirmation_progress_session_id="other"), init)
    with pytest.raises(ValueError, match="CORE_HISTORY"):
        x.origin(
            selected=init["selected"],
            initialization_observations=init["initialization_observations"][::-1],
        )


def test_report_rejects_authority():
    p = x.sealed(
        dict(
            schema=x.VERSION,
            register=x.start.REGISTER,
            authority="LIVE",
            archive="a" * 64,
            tests="b" * 64,
            matrix="c" * 64,
            n1="d" * 64,
        )
    )
    with pytest.raises(ValueError, match="CORE_REPORT"):
        x.project(b"", p, report_pin=p["sha256"])


def carry(root, mark=100.0):
    # Isolate confirmation memory only. This is not a continued L10 episode.
    first, _, _ = make(root / "first", mark=99.0, prior=98.0)
    ctx = cm.with_computed_input_digest(
        replace(
            first.canonical_market_context,
            trading_epoch=43,
            context_id="prior-confirmation",
            market_event_time="2026-06-30T11:59:59+00:00",
            decision_time="2026-06-30T11:59:59+00:00",
            input_digest="",
        )
    )
    state = accept.initial_observation_acceptance_state_v1(bound_instrument_key=key)
    for t, p in [(1782820798.0, 98.0), (1782820799.0, 99.0), (1782820800.0, mark)]:
        a = accept.evaluate_distinct_market_observation_v1(
            state,
            host.ObservationCandidateV1(
                venue=key.venue,
                canonical_instrument_id=key.canonical_instrument_id,
                venue_instrument_id=key.venue_instrument_id,
                venue_event_time=t,
                mark_price=p,
            ),
        )
        state = a.state_after
        if t == 1782820799.0:
            result = replay.run_integrated_offline_trading_logic_replay_v1(
                replace(
                    first,
                    trading_epoch=43,
                    canonical_market_context=ctx,
                    observation_acceptance_result=a,
                )
            )
            assert result.replay_pass
            cap = result.intermediate.directional_confirmation_progress_after
    v, _, init = make(root / "second", mark=mark)
    return evaluate(
        replace(v, directional_confirmation_progress=cap, observation_acceptance_result=a), init
    )


def test_previous_distinct_candidate_cannot_confirm_opposite(tmp_path):
    a = carry(tmp_path / "a")
    b = carry(tmp_path / "b", 98.0)
    assert a["body"]["confirmation"] == ["active", "long", 2]
    assert b["body"]["confirmation"] == ["active", "short", 1]
    assert a["body"]["bull"]["direction"] == "confirmed"
    assert b["body"]["bear"]["direction"] == "candidate"
    changes = differences(a, b)
    assert changes["decision"] and not changes["intent"]


def test_no_ambient_n1(tmp_path):
    v, _, init = make(tmp_path)
    source = x.origin(**init)
    life = host.fresh_regime_sidestate_projection_lifecycle_v1(instrument_id=v.instrument_id)
    token = layers.SLOT3_TESTNET_L10_V1.set(object())
    try:
        with pytest.raises(ValueError, match="CORE_OFFLINE"):
            x.trace(v, life=life, source=source, source_pin=source["sha256"])
    finally:
        layers.SLOT3_TESTNET_L10_V1.reset(token)


def test_order_semantics_exclude_ids_and_block_submission():
    from decimal import Decimal
    from types import SimpleNamespace

    order = SimpleNamespace(
        execution_eligible=False,
        adapter_compatible=False,
        submission_authorized=False,
        submission_effect="NONE",
        quantity=Decimal("1.000"),
        side="short",
        intent_action="open",
        quantity_unit="contracts",
        reduce_only=False,
        position_effect="open",
        order_type_policy="market",
        price_policy="market",
        time_in_force_policy="ioc",
        max_slippage_policy="fixture",
        expected_position_side="flat",
    )
    a = x._intent(order)
    order.intent_id = "different"
    order.quantity = Decimal("1")
    assert a == x._intent(order)
    order.quantity = Decimal("1.0000000000000000000000000000001")
    assert a != x._intent(order)
    order.submission_authorized = True
    with pytest.raises(ValueError, match="CORE_ORDER"):
        x._intent(order)
