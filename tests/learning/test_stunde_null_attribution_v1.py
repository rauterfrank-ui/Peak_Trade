"""04c. Isolated development cases using the original capture, ledger, SL02 and forward reader."""

import json
from types import SimpleNamespace

import pytest

from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1, digest_v1
from src.learning import stunde_null_attribution_v1 as a
from src.learning.deterministic_decision_outcome_v0 import capture_v0 as cap
from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as producer
from tests.learning.test_ddo_o4_n_bars_productive_chain_v1 import _o4_bar

from tests.ops import test_current_scope_mark_clock_v1 as clocks
from tests.ops._current_productive_natural_mv2_dp_enter_fixture_v1 import (
    natural_enter_long_closes_v1,
)

CODE = a.core.sl01.CanonicalCodeProvenanceV1("1" * 40, "CLEAN")


def _decision(session, at):
    capture = cap.DdoCaptureBindingV0(enabled=True, ledger_path=None)
    cap.bind_host_cycle_capture_context_v0(
        capture,
        event_ts_unix=a._utc(at).timestamp(),
        session_id=session,
        cycle_index=1,
        repository_sha=CODE.git_sha,
    )
    capture.capture_scope_config_hash = "c" * 64
    token = cap.bind_capture_session_v0(capture)
    try:
        producer.evaluate_double_play_entry_exit_policy_v0(
            producer._enter_input(), producer.DoublePlayEntryExitPolicyV0()
        )
    finally:
        cap.reset_capture_session_v0(token)
    all_records = {r["record_id"]: dict(r) for r in capture.captured_records}
    ref = producer._input_records(capture)[0]["decision_event_ref"]
    db = a.shadow.require_current_double_play_bundle_v1(
        records_by_id=all_records, decision_event_ref=ref
    )
    records = {k: all_records[k] for k in (ref, db.observation_ref, db.input_evidence_ref)}
    fields = records[db.input_evidence_ref]["producer_input_fields"]
    original = dict(
        composition=fields["composition_result"],
        policy_input=fields,
        entry=a.core.sl02.canonical_record_payload(db.producer_canonical_payload),
    )
    return records, db, original


def _scope(b, d, kind, horizon, target, currency):
    identity = a.core._identity(
        dict(
            producer=d["code_sha"],
            config=d["config_hash"],
            binding=b,
            outcome={"kind": kind},
            horizon=horizon,
        ),
        CODE,
    )
    return dict(
        slot=b["slot"],
        surface=b["surface"],
        instrument=b["instrument"],
        native=b["native"],
        producer=d["code_sha"],
        config=d["config_hash"],
        horizon=horizon,
        git_sha=CODE.git_sha,
        strategy=identity["strategy_params_digest"],
        target=target,
        currency=currency,
    )


def _shadow_setup(session, slot, at):
    records, db, original = _decision(session, at)
    ref = db.decision_event_ref
    b = dict(
        session=session,
        slot=slot,
        surface="SHADOW",
        instrument=db.instrument_id,
        native="ETH-USDT-SWAP",
        decision=ref,
        review_key=digest_v1([session, ref]),
        authority="NONE",
    )
    return (
        b,
        records,
        db,
        original,
        _scope(b, records[ref], "SHADOW_COUNTERFACTUAL", "N_BARS", a.SHADOW, None),
    )


def _shadow_measure(case, b, records, db, clock, price):
    selected = dict(
        session_id=b["session"],
        decision_event_ref=b["decision"],
        canonical_instrument_id=b["instrument"],
        venue_instrument_id=b["native"],
        decision_semantic_digest=db.semantic_digest,
        decision_input_digest=db.input_digest,
        input_evidence_ref=db.input_evidence_ref,
        observation_ref=db.observation_ref,
        lane_id=f"LANE_{b['slot']}",
    )
    bars = []
    for i, close in enumerate([100.0, price]):
        row = _o4_bar(open_iso=clock(16 + i), close_iso=clock(17 + i), close_price=float(close))
        for view in (row, row["last_observation_identity"]):
            view.update(canonical_instrument_id=b["instrument"], venue_instrument_id=b["native"])
        row["session_id"] = b["session"]
        row["last_observation_identity"]["mark_price"] = float(close)
        bars.append(dict(original_bar_json=json.dumps(row)))
    market = dict(
        request=dict(n_bars=2, horizon_start_time_utc=clock(16), o4_interval_id="PT1H"),
        measurement={},
        evaluated_at_utc=clock(18, 1),
        source_receipts=bars,
    )
    receipt = dict(
        shadow_decision=selected,
        market_observation=market,
        exact_content_digest=digest_v1([selected, bars]),
    )
    bundle, _, measurement, info = a.shadow._evaluate(
        receipt, records, trading_epoch=db.trading_epoch
    )
    market["measurement"] = measurement
    (case / "outcome.json").write_text(json.dumps(receipt))
    b.update(
        source_digest=receipt["exact_content_digest"],
        measurement=dict(decision_at=clock(16)),
        known_at=clock(18, 2),
        observed_at=clock(18),
        provenance=bundle["outcome"]["outcome_evidence_provenance"]["provenance_digest"],
    )
    original, outcome = a.core.shadow_observation(b, records, db, receipt)
    folder = a._folder(case, b)
    scope = a.ingest.derive_learning_state_scope_id_v1(
        session_id=b["session"],
        code_sha=bundle["outcome"]["code_sha"],
        config_hash=bundle["outcome"]["config_hash"],
    )
    state = _ledger(folder, records, bundle, scope)
    binding = dict(
        authority="NONE",
        source_class="TEST_ONLY_SYNTHETIC",
        cycle_key=b["review_key"],
        original_record_hashes={k: r["content_hash"] for k, r in records.items()},
        outcome_receipt_digest=b["source_digest"],
        measurement=measurement,
        evaluation_information_set=info,
        learning_state_record_ref=state["record_id"],
        evaluation_bundle_fingerprint=state["evaluation_bundle_fingerprint"],
    )
    publish_v1(folder / "binding.json", binding)
    result = a.shadow._result(binding, digest_v1(binding), state)
    publish_v1(folder / "result.json", result)
    return original, outcome, state, result["learning_evidence"]


def _paper_decision(session, at):
    runtime = clocks.core
    start = a._utc(at).timestamp() - 180
    path = runtime._strong_uptrend_closes()
    with pytest.MonkeyPatch.context() as mp:
        clocks.source_cycles(mp)
        seed = runtime._cycle(cycle_id=session + "-seed", event_ts_unix=start, mark_px=path[0])
        armed = runtime._cycle(
            cycle_id=session + "-arm",
            event_ts_unix=start + 60,
            mark_px=path[-1],
            incoming_cursor=seed.outgoing_cursor,
        )
        event = runtime._cycle(
            cycle_id=session + "-enter",
            event_ts_unix=start + 80,
            closes=natural_enter_long_closes_v1(
                path, mark_increment=5.0 + a._utc(at).day + int(session[-1])
            ),
            incoming_cursor=armed.outgoing_cursor,
        )
    assert event.decision_outcome == "enter_long"
    cursor = event.outgoing_cursor
    parts = clocks.frames.read_current_core_entry_assessment_frame_v1(cursor)
    return cursor, parts


def _paper_setup(session, slot, at):
    cursor, parts = _paper_decision(session, at)
    ref = parts["parent"]["decision_id"]
    b = dict(
        session=session,
        slot=slot,
        surface="PAPER_EXCHANGE",
        instrument=cursor.instrument_id,
        native=cursor.venue_native_id,
        decision=ref,
        review_key=digest_v1([session, ref]),
        authority="NONE",
    )
    source = dict(code_sha="a" * 64, config_hash=parts["parent"]["config_digest"])
    original = dict(parent=parts["parent"], composition=parts["composition"], entry=parts["entry"])
    return (
        b,
        cursor,
        parts,
        original,
        _scope(
            b,
            source,
            "PAPER_SIMULATED_POSITION_OUTCOME",
            "SIMULATED_POSITION_LIFECYCLE",
            a.PAPER,
            "USDT",
        ),
    )


def _paper_measure(case, b, cursor, parts, clock, price):
    parent = parts["parent"]
    session = b["session"]
    opening = dict(
        decision_id=b["decision"],
        decision_config_sha256=parent["config_digest"],
        decision_sha256=cursor.entry_assessment_frame["components"]["parent"]["semantic_digest"],
        decision_evidence=dict(
            cursor=cursor.to_dict(),
            schema="paper_original_decision_cursor.v1",
            scope="ORIGINAL_ASSESSMENT_AND_POST_DECISION_CURSOR",
        ),
        decision_observed_at_utc=clock(16),
        decision_outcome=parent["decision_outcome"],
        cycle_id=session + "-enter",
        fill_event_at_utc=clock(16, 2),
        fill_id=session + "-open",
        episode_fill_role="OPEN",
        trading_epoch=str(parent["trading_epoch"]),
        fee="0.5",
    )
    closing = dict(
        decision_id=session + "-close-decision",
        decision_observed_at_utc=clock(17),
        fill_event_at_utc=clock(18),
        fill_id=session + "-close",
        episode_fill_role="CLOSE",
        fee="0.5",
    )
    episode = "simulated-accounting:" + digest_v1([session, b["decision"]])
    m = dict(
        authority="NONE",
        execution_environment="INTERNAL_SIMULATED_EXECUTION",
        session_id=session,
        lane_id=f"LANE_{b['slot']}",
        instrument_id=b["instrument"],
        venue_native_id=b["native"],
        source_tree_sha256="a" * 64,
        observed_at_utc=clock(18),
        currency="USDT",
        episode_id=episode,
        fill_bindings=[opening, closing],
        realized_pnl=str(price - 100),
        fees="1",
        funding_pnl="0",
        simulated_net_pnl=str(price - 101),
        slippage_already_reflected_in_fill_prices="0.1",
    )
    m["outcome_digest"] = digest_v1(m)
    decision, bundle, scope = a.paper._evaluation(m)
    item = dict(
        decision_at=clock(16),
        opening_decision=b["decision"],
        closing_decision=closing["decision_id"],
        episode=episode,
        digest=m["outcome_digest"],
        currency="USDT",
        close_at=clock(18),
    )
    b.update(
        source_digest=m["outcome_digest"],
        measurement=item,
        known_at=clock(18, 2),
        observed_at=clock(18),
        provenance=bundle["outcome"]["outcome_evidence_provenance"]["provenance_digest"],
    )
    folder = a._folder(case, b)
    publish_v1(folder / "measurement.json", m)
    state = _ledger(folder, {b["decision"]: decision}, bundle, scope)
    ledger = a.paper.AppendOnlyDdoLedgerV0(folder / a.paper.LEDGER_FILENAME_DEFAULT)
    result = a.paper._read_result(ledger, decision, bundle, scope, m)
    publish_v1(folder / "result.json", result)
    original, outcome = a.core.paper_observation(b, m, a.paper)
    return original, outcome, state, result["learning_evidence"]


def _ledger(folder, records, bundle, scope):
    ledger = a.paper.AppendOnlyDdoLedgerV0(folder / a.paper.LEDGER_FILENAME_DEFAULT)
    for row in records.values():
        ledger.append(row)
    a.shadow.persist_evaluation_bundle_v0(ledger, **bundle)
    o = bundle["outcome"]
    return a.ingest.ingest_evaluation_bundle_into_learning_state_v1(
        ledger,
        state_scope_id=scope,
        **bundle,
        event_time_utc=o["event_time_utc"],
        correlation_id=o["correlation_id"],
        cycle_id=o["cycle_id"],
        expected_prior_state_record_ref=None,
    )["learning_state_record"]


def _one(root, slot, index, price, previous):
    def clock(hour, second=0):
        return f"2025-09-{8 + index:02}T{hour:02}:00:{second:02}Z"

    session = f"scheduled-{1700 + index}-s{slot}"
    setup, measure = (
        (_shadow_setup, _shadow_measure) if slot in (1, 4) else (_paper_setup, _paper_measure)
    )
    b, records, db, original, scope = setup(session, slot, clock(16))
    case = root / session / b["review_key"]
    work = case / "research"
    question = a.pending(
        scope=scope,
        session=session,
        decision=b["decision"],
        decision_at=clock(16),
        original=original,
        issued_at=clock(16),
        deadline=clock(19),
        role="development",
        previous=previous,
    )
    publish_v1(case / "pending.json", question["body"])
    qpin = digest_v1(question["body"])
    assert read_v1(case / "pending.json") == question["body"]
    plan = _deliver(case, b, records, db, measure, clock, price)
    return (case, work, qpin, a.archive_pin(case, work)), (work, plan["digest"])


def _deliver(case, b, records, db, measure, clock, price):
    work = case / "research"
    with a.gate.offline_test_intake_v1(b["surface"]):
        original, outcome, state, evidence = measure(case, b, records, db, clock, price)
        admission = dict(
            a.paper.validate_canonical_optimization_universe_learning_input_v1(
                a.paper.CanonicalOptimizationUniverseLearningInputRequestV1(
                    learning_evidence=evidence
                )
            )
        )
    publish_v1(case / "first-observed.json", b)
    packet = dict(
        schema="scheduled_offline_learning.v1",
        binding=b,
        learning_evidence=evidence,
        optimization_admission=admission,
        authority="NONE",
    )
    publish_v1(case / "admitted.json", packet)
    model_case = SimpleNamespace(
        surface=b["surface"],
        decision_ref=b["decision"],
        provenance_digest=b["provenance"],
        code_sha=state["code_sha"],
        config_hash=state["config_hash"],
    )
    a.core.record_core_observation(
        work, packet, model_case, CODE, original, outcome, now=lambda: clock(18, 3)
    )
    plan = a.follow.forward_test(work, now=lambda: clock(18, 4))
    return plan


def series(root, slot=1, prices=(103, 98, 102)):
    previous = None
    entries = []
    for i, price in enumerate(prices):
        entry, previous = _one(root, slot, i, price, previous)
        entries.append(entry)
    return entries


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
def test_forward(tmp_path, slot):
    entries = series(tmp_path.resolve(), slot)
    rows = a.development(entries)["body"]["rows"]
    assert [r["value"] for r in rows] == [1, 0, 1]
    assert [r["probability"] for r in rows] == [None, 1, 0.5]
    assert rows[-1]["without_probability"] == 1
    assert rows[-1]["brier_improvement"] == -0.25

    assert [r["n_after"] for r in rows] == [1, 2, 3]
    assert rows[-1]["action"] == rows[-1]["without_action"] == "HOLD"
    assert rows[1]["model_after"] == rows[2]["model_before"] != rows[1]["model_before"]
    assert rows[-1]["measurement"]["source_plan"] == rows[1]["next_plan"]
    assert rows[-1]["without_measurement"]["source_plan"] == rows[0]["next_plan"]


@pytest.fixture(scope="module")
def sequence(tmp_path_factory):
    return series(tmp_path_factory.mktemp("attribution").resolve())


def _args(sequence):
    case, work, _, _ = sequence[1]
    q = read_v1(case / "pending.json")
    return dict(
        scope=q["scope"],
        session=q["session"],
        decision=q["decision"],
        decision_at=q["decision_at"],
        issued_at=q["issued_at"],
        deadline=q["deadline"],
        original=read_v1(work / "core/observation.json")["original"],
        role=q["role"],
        previous=(sequence[0][1], q["previous"]),
    )


@pytest.mark.parametrize("role", ["comparison", "replication", "LIVE"])
def test_no_blind_or_live(sequence, role):
    args = _args(sequence)
    args["role"] = role
    with pytest.raises(ValueError, match="QUESTION"):
        a.pending(**args)


@pytest.mark.parametrize(
    "key",
    [
        "native",
        "instrument",
        "producer",
        "config",
        "strategy",
        "git_sha",
        "currency",
        "horizon",
        "surface",
        "target",
        "slot",
    ],
)
def test_no_pool(sequence, key):
    args = _args(sequence)
    args["scope"][key] = 4 if key == "slot" else "OTHER"
    if key == "slot":
        args["session"] = "scheduled-1701-s4"
    with pytest.raises(ValueError, match="PREDECESSOR|QUESTION"):
        a.pending(**args)


def test_same_session_or_unfrozen(sequence):
    work = sequence[0][1]
    frozen = read_v1(work / "core/forward.json")["frozen_at"]
    for change in (
        dict(session=work.parent.parent.name),
        dict(decision_at=frozen),
        dict(previous=(work, "0" * 64)),
    ):
        with pytest.raises(ValueError, match="PREDECESSOR|PLAN"):
            a.pending(**(_args(sequence) | change))
    with pytest.raises(ValueError, match="TIMELINE"):
        a.development([sequence[0], *sequence])
    with pytest.raises(ValueError, match="QUESTION_BINDING"):
        a.development(sequence[1:])


def test_unanswered(sequence):
    question = a.pending(**_args(sequence))
    expected = sequence[1][2]
    for at, status in [
        (question["body"]["deadline"], "PENDING"),
        ("2025-09-10T00:00:00Z", "EXPIRED"),
    ]:
        result = a.unanswered(question, trusted=expected, as_of=at)["body"]
        assert result["status"] == status and result["value"] is None
    with pytest.raises(ValueError, match="PENDING"):
        a.unanswered(question, trusted=expected, as_of="2025-09-08T00:00:00Z")
    with pytest.raises(ValueError, match="SEAL"):
        a.unanswered(question, trusted="a" * 64, as_of=at)


@pytest.mark.parametrize(
    "change",
    [
        dict(previous=None),
        dict(original_digest="2" * 64),
        dict(probability=0),
        dict(decision="foreign"),
        dict(issued_at="2025-09-09T17:01:00Z"),
        dict(deadline="2025-09-09T18:00:00Z"),
        dict(role="comparison"),
        dict(authority="APPLY"),
    ],
)
def test_resealed_pending(tmp_path, change):
    first, second = series(tmp_path.resolve(), prices=(103, 98))
    case, work, _, source = second
    path = case / "pending.json"
    body = read_v1(path) | change
    path.unlink()
    publish_v1(path, body)
    with pytest.raises(ValueError, match="QUESTION_PIN"):
        a.development([first, second])
    with pytest.raises(ValueError, match="QUESTION|TIMELINE"):
        a.development([first, (case, work, digest_v1(body), source)])


def test_old_pin_and_active_context(sequence):
    case, work, _, source = sequence[0]
    with pytest.raises(ValueError, match="SL_A_PIN"):
        a.audit(case, work, trusted="0" * 64)
    with a.gate.offline_test_intake_v1("SHADOW"), pytest.raises(ValueError, match="OFFLINE"):
        a.audit(case, work, trusted=source)
    with pytest.raises(ValueError, match="QUESTION_PIN"):
        a.development([(case, work, "0" * 64, source)])


def test_missing_memory(tmp_path):
    case, work, _, source = series(tmp_path.resolve(), prices=(102,))[0]
    work.rename(case / "elsewhere")
    with pytest.raises(ValueError, match="SL_A_PIN"):
        a.audit(case, work, trusted=source)
    proof = a.audit(case, work, trusted=a.archive_pin(case, work))["body"]
    assert proof["status"] == "MEMORY_ABSENT" and proof["sample"] is proof["plan"] is None
    work.symlink_to(case / "elsewhere")
    with pytest.raises(ValueError, match="REDIRECTED"):
        a.archive_pin(case, work)


@pytest.mark.parametrize("slot,price,expected", [(1, 100, None), (2, 101, 0)])
def test_flat_is_not_positive(tmp_path, slot, price, expected):
    rows = a.development(series(tmp_path.resolve(), slot, (103, price, 102)))["body"]["rows"]
    assert rows[1]["value"] == expected
    assert rows[1]["included"] == (expected is not None)
    if expected is None:
        assert rows[1]["measurement"] is None
        assert rows[1]["model_after"] == rows[1]["model_before"]


def test_resealed_wrong_cash(tmp_path):
    case, work, _, _ = series(tmp_path.resolve(), 2, (103,))[0]
    path = a._folder(case, read_v1(case / "first-observed.json")) / "measurement.json"
    changed = read_v1(path) | dict(simulated_net_pnl="-2")
    path.unlink()
    publish_v1(path, changed)
    with pytest.raises(ValueError, match="PAPER"):
        a.audit(case, work, trusted=a.archive_pin(case, work))


def test_report_requires_every_pin():
    report = a.sealed(dict(schema=a.VERSION, register=a.start.REGISTER, authority="NONE"))
    with pytest.raises(ValueError, match="REPORT"):
        a.project(b"", report, report_pin=report["sha256"])
    with pytest.raises(ValueError, match="SEAL"):
        a.project(b"", report, report_pin="f" * 64)


def test_retry_no_second_consumption(sequence):
    case, work, qpin, source = sequence[1]
    packet = a.pending(**_args(sequence))
    assert packet["sha256"] == qpin
    before = a.development(sequence)
    publish_v1(case / "pending.json", packet["body"])
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        publish_v1(case / "pending.json", packet["body"] | dict(previous=None))
    assert a.archive_pin(case, work) == source
    assert a.development(sequence) == before


def test_foreign_pending_cannot_seed_prediction(tmp_path):
    entries = series(tmp_path.resolve(), prices=(103, 98))
    path = entries[0][0] / "pending.json"
    changed = read_v1(path) | dict(role="replication")
    path.unlink()
    publish_v1(path, changed)
    with pytest.raises(ValueError, match="PREDECESSOR"):
        a.pending(**_args(entries))


def test_plan_and_question_are_both_required(sequence):
    with pytest.raises(ValueError, match="SERIES"):
        a.development(sequence[:2])
    args = _args(sequence)
    args["previous"] = None
    assert a.pending(**args)["body"]["probability"] is None
