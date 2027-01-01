"""Original scheduled DDO writers, native OPT engine, GVEF and causal readback."""

import json
import pytest
from tests.ops import test_admit_scheduled_learning_v1 as inputs
from tests.ops.test_admit_scheduled_learning_v1 import case as case
from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture
from scripts.ops import scheduled_learning_research_v1 as research
from scripts.ops import scheduled_learning_economics_v1 as economics
from scripts.ops import scheduled_double_play_study_v1 as turns
from scripts.ops import admit_scheduled_learning_v1 as intake
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1


def prepare(slot, monkeypatch, *, btc=False):
    monkeypatch.setattr(intake, "_require_current_receiver", lambda rev: None)
    run = inputs.RUN
    native, family, kind = {
        1: ("INIT-USD-SWAP", "linear_perpetual", "SWAP"),
        2: ("UP-USD_UM_XPERP-310919", "linear_dated_future", "FUTURES"),
        4: ("SOPH-USD_UM_XPERP-310912", "linear_dated_future", "FUTURES"),
        5: ("SOL-USD-SWAP", "linear_perpetual", "SWAP"),
    }[slot]
    if btc:
        native = "BTC-" + native.split("-", 1)[1]
    instrument = f"okx_eea:{family}:{native.split('-')[0]}:USD:USD:{native.lower()}"
    sample = inputs.sample
    monkeypatch.setattr(
        inputs, "sample", lambda s: dict(sample(s), native=native, instrument=instrument)
    )
    if slot in (2, 5):
        row = inputs.paper_case(slot, monkeypatch)
        original = intake.review.read_paper_episode_outcome_v1()
        original.update(
            authority="NONE",
            execution_environment="INTERNAL_SIMULATED_EXECUTION",
            archive_manifest_sha256="b" * 64,
            instrument_id=instrument,
            simulated_net_pnl=2.5,
        )
        item = row["episodes"][0]
    else:
        row = inputs.shadow_case(slot, monkeypatch)
        item = row
        receipt = intake._shadow_outcome_receipt(None)
        receipt["shadow_decision"]["canonical_instrument_id"] = instrument
        records, decision, _ = intake.shadow._original_records(None, None)
        _, _, measurement, _ = intake.shadow._evaluate(
            receipt, records, trading_epoch=decision.trading_epoch
        )
        receipt["market_observation"]["measurement"] = measurement
        monkeypatch.setattr(research, "_read_shadow_outcome_receipt", lambda path: receipt)
    row["instrument"] = instrument
    assert intake._slot(run, slot, row, research=True) == [dict(status="WAITING_FOR_ADMISSION")]
    root = intake._case_path(run, slot, item)
    if slot in (1, 4):
        (root / "o4").mkdir()
        (root / "binding.json").write_text("controlled binding")
        (root / "outcome.json").write_text("controlled receipt")
    (out,) = intake._slot(run, slot, row)
    assert out["status"] == "ADMITTED_OFFLINE_ONLY", out
    bars, _, _ = native_research_fixture(instrument, out["evidence_digest"])
    monkeypatch.setattr(
        research, "_venue", lambda base, run, native: dict(instId=native, instType=kind)
    )
    monkeypatch.setattr(
        research, "_dataset", lambda *args: (bars, dict(known="2026-09-02T00:00:00Z"))
    )
    monkeypatch.setattr(
        research.scheduled,
        "inspect_code_provenance_v1",
        lambda path: CanonicalCodeProvenanceV1(run.sha, "CLEAN"),
    )
    from src.experiments import research_public_spread_return_v1 as public
    import time

    def ticker(native, kind):
        time.sleep(0.004)
        return json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId=native,
                        instType=kind,
                        ts=str(time.time_ns() // 1000000),
                        bidPx="99",
                        askPx="101" if slot in (1, 2) else "99.01",
                    )
                ],
            )
        )

    monkeypatch.setattr(public, "_fetch_quote", ticker)
    return row, root


@pytest.mark.parametrize("slot", [2, 1, 5, 4])
@pytest.mark.parametrize("btc", [True, False])
def test_native_research(case, monkeypatch, slot, btc):
    row, root = prepare(slot, monkeypatch, btc=btc)
    item = row["episodes"][0] if slot in (2, 5) else row
    session = intake.BASE / "receiver" / inputs.RUN.session(slot)
    fn = intake._paper if slot in (2, 5) else intake._shadow

    def execute():
        prepared = fn(inputs.RUN, slot, row, *([item] if slot in (2, 5) else []), session, root)
        return intake._consume(inputs.RUN, slot, row, item, root, prepared, research=True)

    result = execute()
    from src.backtest.mv2_research_wiring_v1 import _scheduled_research_binding

    assert _scheduled_research_binding.get() is None
    assert result["status"] == "RESEARCH_VERIFIED"
    chain = research.read_v1(root / "research/chain.json")
    assert chain["evaluation"]["economic_status"] == "BLOCKED"
    assert chain["status"] == "MECHANISM_PASS"
    assert chain["follow_up_status"] == "MEASURED"
    assert len(chain["measurements"]) == 3
    assert not chain["economic_acceptance_inferred"] and not chain["productive_apply_authorized"]
    assert intake.gate._scheduled_case.get() is research.cycle._scheduled_research.get() is None
    spread = chain["spread_return"]
    assert spread["contract"]["native"] == row["native"]
    assert spread["artifact"] == chain["measurements"][1]["artifact_id"]
    assert spread["expected_bps"] == spread["contract"]["tolerance_bps"] == 5
    assert bool(spread["failure_ids"]) == (slot in (1, 2))
    assert spread["disposition"] == (
        "REJECTED_REALITY_GAP" if slot in (1, 2) else "WITHIN_THRESHOLD"
    )
    decision = result["research_decision"]
    assert decision["authority"] == "NONE"
    assert decision["action"] == "HOLD"
    assert decision["productive_apply_authorized"] is decision["economic_acceptance"] is False
    assert decision["system_receipt"] == chain["evaluation"]["receipt_id"]
    assert decision["economic_status"] == "BLOCKED"
    assert decision["learning_digest"] == chain["learning_digest"]
    assert decision["slot"] == slot
    assert len(decision["trials"]) == 3
    assert len({trial["window"] for trial in decision["trials"]}) == 1
    for trial, original in zip(decision["trials"], chain["research_panel"]["trials"], strict=True):
        assert trial["experiment_id"] == original["experiment_id"]
        assert trial["status"] == "HOLD_RESEARCH"
        assert trial["next_question"] == "REVIEW_MISSING_EVIDENCE"
        # The measured references are negative. SL04 must keep them open,
        # now for that reason rather than for missing windows.
        assert "WALK_FORWARD" in trial["open_tests"]
        extra = original["supplemental"]
        (walk,) = (r for r in extra["test_results"] if r["test_id"] == "WALK_FORWARD")
        assert walk["status"] == "BLOCKED"
        obs = extra["observations"]
        assert "rolling_holdout_returns" not in obs
        windows = obs["walk_forward_windows"]
        assert len(windows) == 2
        for w, (left, right) in zip(
            windows, (("train", "validation"), ("validation", "holdout")), strict=True
        ):
            assert w["train_sharpe"] == obs["split_metrics"][left]["sharpe"]
            assert w["test_sharpe"] == obs["split_metrics"][right]["sharpe"]
            assert w["sample_size"] == obs["split_metrics"][right]["sample_size"]
            assert w["selected_before"] < w["test_start"]
        assert not trial["failed_tests"]
    refusals = decision["retest_feedback"]
    if slot in (1, 2):
        (refusal,) = refusals
        assert refusal["stage"] == "FOLLOW_UP"
        assert refusal["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
        assert refusal["prior_artifact"] == chain["measurements"][1]["artifact_id"]
        assert refusal["failure_ids"] == spread["failure_ids"]
        assert refusal["measured_instead"] == chain["measurements"][2]["experiment_id"]
        assert refusal["new_market_observations"] == 0
    else:
        assert not refusals
    from src.experiments import research_public_spread_return_v1 as public

    monkeypatch.setattr(public, "_fetch_quote", lambda *_: pytest.fail("duplicate observation"))
    key = chain["learning_digest"]
    if slot == 2:
        (root / "research/completed" / (key + ".json")).unlink()
        assert execute() == result
    before = inputs.hashes(root)
    assert intake._slot(inputs.RUN, slot, row, research=True) == [result]
    with pytest.raises(ValueError, match="RESEARCH_ORIGINAL_HANDOFF_REQUIRED"):
        research.continue_admission(inputs.RUN, root, research.read_v1(root / "admitted.json"), {})
    assert inputs.hashes(root) == before
    path = root / "research/offline-ddo-research" / key / "observation.json"
    proof = research.read_v1(path)
    path.unlink()
    research.publish_v1(path, dict(proof, plan=dict(proof["plan"], tolerance_bps=1000)))
    with pytest.raises(ValueError, match="PROOF_CHANGED"):
        execute()


def test_tampered_admission_cannot_trigger_research(case, monkeypatch):
    row, root = prepare(2, monkeypatch)
    packet = research.read_v1(root / "admitted.json")
    packet["binding"]["slot"] = 5
    (root / "admitted.json").unlink()
    research.publish_v1(root / "admitted.json", packet)
    (result,) = intake._slot(inputs.RUN, 2, row, research=True)
    assert result["status"] == "BLOCKED" and not (root / "research").exists()
    assert intake.gate._scheduled_case.get() is None


def test_gvef_block_is_a_hold(case, monkeypatch):
    from src.evaluation.golden_vectors.evaluators.self_learning_v1 import SelfLearningEvaluatorV1

    row, root = prepare(5, monkeypatch)
    monkeypatch.setattr(
        SelfLearningEvaluatorV1, "_authority_violation", lambda *_: "controlled rejection"
    )
    (result,) = intake._slot(inputs.RUN, 5, row, research=True)
    assert result.get("mechanism") == "MECHANISM_BLOCKED", result
    assert result["follow_up"] == "HELD_BY_EVALUATION"
    chain = research.read_v1(root / "research/chain.json")
    assert "spread_return" not in chain
    assert len(chain["measurements"]) == 2 and chain["authority"] == "NONE"
    assert research.cycle._scheduled_research.get() is None


@pytest.mark.parametrize("surface", ["SHADOW", "PAPER_EXCHANGE", "TESTNET"])
def test_no_standalone_grant(surface):
    with pytest.raises(ValueError, match=intake.gate.TEST_SOURCE_EXCLUDED):
        research.cycle._require_research_source(surface, {}, None)


def test_wrong_funding_and_duplicate_minute(tmp_path, monkeypatch):
    venue = dict(instId="FOO-USDT-SWAP", uly="FOO-USDT")

    def duplicate(endpoint, params, limiter):
        stamp = int(params["after"]) - 60000
        bar = [str(stamp), "1", "2", "1", "2", "1", "1", "1", "1"]
        return json.dumps(dict(code="0", data=[bar, bar])).encode(), []

    monkeypatch.setattr(research.public, "read_page", duplicate)
    with pytest.raises(ValueError, match="AMBIGUOUS_MARKET_PAGE"):
        research._dataset(tmp_path.resolve(), venue, inputs.RUN)
    monkeypatch.setattr(research.public, "SERIES", dict(funding=research.public.SERIES["funding"]))
    monkeypatch.setattr(
        research.public, "read_page", lambda *a: (b'{"code":"0","data":[{"instId":"OTHER"}]}', [])
    )
    with pytest.raises(ValueError, match="WRONG_FUNDING_SERIES"):
        research._dataset(tmp_path.resolve(), venue, inputs.RUN)
    assert not (tmp_path / "market").exists()


def test_research_poll_requires_admission_and_caches_only_verified_run(case, monkeypatch):
    run = inputs.RUN
    monkeypatch.setattr(intake, "_require_current_receiver", lambda rev: None)
    monkeypatch.setattr(intake, "checked_run", lambda rid, rev: run)

    def review_snapshot(*args):
        if len(args) == 3:
            return dict(available_run_ids=[run.id])
        return dict(slots={str(slot): inputs.sample(slot) for slot in intake.SURFACES})

    monkeypatch.setattr(intake.review, "prepare", review_snapshot)
    visited = []

    def visit(r, s, row, *, research=False):
        assert research and r == run
        visited.append(s)
        return [dict(status="WAITING_FOR_ADMISSION" if len(visited) <= 4 else "RESEARCH_VERIFIED")]

    monkeypatch.setattr(intake, "_slot", visit)

    def measure(*args):
        args[-1]["digest"] = "mock"
        return dict(status="OFFLINE_VERIFIED")

    monkeypatch.setattr(economics, "supplement", measure)
    monkeypatch.setattr(economics, "_paths", lambda *args: None)
    monkeypatch.setattr(economics, "verify_receipt", lambda *args: None)
    monkeypatch.setattr(economics, "check_snapshot", lambda *args: None)
    monkeypatch.setattr(
        turns,
        "supplement",
        lambda *args: dict(status="DEVELOPMENT" if args[4] == 2 else "NO_MATCH"),
    )
    done = set()
    for expected in [4, 8, 8]:
        intake.poll(run.sha, completed=done, research=True)
        assert len(visited) == expected
    assert visited == [1, 4, 2, 5] * 2 and done == {run.id}


@pytest.mark.parametrize("failed", [1, 2, 4, 5])
def test_serve_reuses_research_but_rechecks_studies_before_completion(case, monkeypatch, failed):
    from scripts.ops import paper_clock_feedback_v1, scheduled_rejection_feedback_v1

    run = inputs.RUN
    monkeypatch.setattr(intake, "_require_current_receiver", lambda rev: None)
    monkeypatch.setattr(intake, "checked_run", lambda rid, rev: run)
    items = {str(s): dict(inputs.sample(s), review_key="d" * 64) for s in intake.SURFACES}
    items["3"] = dict(status="QUEUED", learning_export=False)
    monkeypatch.setattr(
        intake.review,
        "prepare",
        lambda *args: dict(available_run_ids=[run.id]) if len(args) == 3 else dict(slots=items),
    )
    monkeypatch.setattr(scheduled_rejection_feedback_v1, "supplement", lambda *args: None)
    monkeypatch.setattr(paper_clock_feedback_v1, "supplement", lambda *args, **kw: None)
    monkeypatch.setattr(intake, "_shadow_reviews", lambda *args: None)
    visited, studies, comparisons = [], [], []

    def verified(r, s, item, *, research):
        assert r == run and research and s != 3
        visited.append(s)
        return [dict(status="RESEARCH_VERIFIED") for _ in range(2 if s in (2, 5) else 1)]

    def measure(base, store, approval, r, s, item, rows, receipt):
        receipt["digest"] = "mock"
        studies.append(s)
        if s == failed and studies.count(s) == 1:
            raise ValueError("STUDY_SOURCE_NOT_READY")
        return dict(status="OFFLINE_VERIFIED")

    monkeypatch.setattr(economics, "_paths", lambda *args: None)
    monkeypatch.setattr(economics, "verify_receipt", lambda *args: None)
    monkeypatch.setattr(economics, "check_snapshot", lambda *args: None)

    def compare(base, store, approval, r, s, admission, completion):
        comparisons.append(s)
        if s == failed and comparisons.count(s) == 1:
            raise ValueError("TURN_BINDING")
        return dict(status="DEVELOPMENT" if s == 2 else "NO_FROZEN_PLAN")

    monkeypatch.setattr(intake, "_slot", verified)
    monkeypatch.setattr(economics, "supplement", measure)
    monkeypatch.setattr(turns, "supplement", compare)
    done, progress = set(), {}

    def tick():
        return intake.poll(run.sha, completed=done, progress=progress, research=True)["runs"]

    first = tick()[run.id]
    key = str(failed)
    assert not done and failed not in comparisons
    assert all(
        row["status"] == "RESEARCH_VERIFIED"
        and row["economics_study"]["status"] == "UNAVAILABLE"
        and "double_play_study" not in row
        for row in first[key]
    )
    second = tick()[run.id]
    assert not done and all(
        r["economics_study"]["status"] == "OFFLINE_VERIFIED" for r in second[key]
    )
    expected = [1, 4, 2, 5, failed]
    assert visited == expected
    if failed in (2, 5):
        assert all(r["double_play_study"]["status"] == "UNAVAILABLE" for r in second[key])
        tick()
        expected.append(failed)
        assert comparisons.count(failed) == 2 and not done
    assert visited == expected
    rounds = 3 if failed in (2, 5) else 2
    assert studies == [1, 4, 2, 5] * rounds
    # A pending sibling must not let a timed Shadow measurement expire.
    with monkeypatch.context() as mp:
        mp.setattr(intake, "_shadow_due", lambda work, slot: slot == 4)
        tick()
        expected.append(4)
        assert visited == expected and not done
        assert studies == [1, 4, 2, 5] * (rounds + 1)
    # A changed sibling must invalidate its cached success, even in the same process.
    changed = 4 if failed == 1 else 1
    items[str(changed)]["initial_selection"] = "new-source"
    items["3"]["status"] = "TESTNET_DIAGNOSTIC"
    last = tick()[run.id]
    assert visited == expected + [changed]
    assert studies == [1, 4, 2, 5] * (rounds + 2)
    assert last["3"] == [items["3"]] and done == {run.id} and not progress and not tick()
    done.clear()
    assert tick()[run.id] == last and done == {run.id}
    assert visited == expected + [changed, 1, 4, 2, 5]
    assert studies == [1, 4, 2, 5] * (rounds + 3)


@pytest.mark.parametrize(
    "slot,terminal", [("2", "DEVELOPMENT"), ("5", "NO_MATCH"), ("5", "SCORED")]
)
def test_each_paper_episode_must_have_both_studies(slot, terminal):
    row = dict(status="RESEARCH_VERIFIED", economics_study=dict(status="OFFLINE_VERIFIED"))
    valid = dict(row, double_play_study=dict(status=terminal))
    assert intake._finished(slot, [valid, valid], research=True)
    for incomplete in (
        row,
        dict(status="RESEARCH_VERIFIED"),
        dict(valid, economics_study=dict(status="UNAVAILABLE")),
        dict(valid, double_play_study=dict(status="UNKNOWN")),
        dict(valid, double_play_study=dict(status="SCORED" if slot == "2" else "DEVELOPMENT")),
        dict(valid, market_delivery=dict(status="WAIT_FOR_CAPTURE")),
    ):
        assert not intake._finished(slot, [valid, incomplete], research=True)


def test_btc_admission_cannot_be_reused():
    from src.backtest import mv2_research_wiring_v1 as owner

    selected = "okx_eea:linear_dated_future:BTC:USD:USD:btc-usd_um_xperp-310404"
    other = selected[:-1] + "5"
    check = owner._ensure_supported_instrument
    scope = owner._scheduled_research_binding
    assert scope.get() is None
    with pytest.raises(ValueError, match="bitcoin_instrument_forbidden"):
        check(
            selected,
            admission_mode=owner.STEP29L_INSTRUMENT_ADMISSION_CURRENT_SELECTED_INSTRUMENT_V1,
        )
    with pytest.raises(ValueError, match="btc_demo_instrument_mismatch"):
        check(selected, admission_mode=owner.STEP29L_INSTRUMENT_ADMISSION_BTC_DEMO_V1)
    check(
        owner.BTC_DEMO_RESEARCH_INSTRUMENT_V1,
        admission_mode=owner.STEP29L_INSTRUMENT_ADMISSION_BTC_DEMO_V1,
    )
    token = scope.set((selected, "a" * 64))
    try:
        mode = owner.scheduled_btc_admission_v1(selected)
        check(selected, admission_mode=mode)
        with pytest.raises(ValueError, match="original_admission_required"):
            check(other, admission_mode=mode)
        for wrong in (
            "BTC-USDT",
            selected.replace("linear", "inverse"),
            selected.replace("btc-", "eth-"),
            selected.replace(":BTC:", ":XBT:"),
            selected.replace("okx_eea", "other"),
        ):
            with pytest.raises(ValueError, match="contract_invalid"):
                check(wrong, admission_mode=mode)
    finally:
        scope.reset(token)
    with pytest.raises(ValueError, match="original_admission_required"):
        check(selected, admission_mode=mode)
    token = scope.set((selected, "b" * 64))
    try:
        with pytest.raises(ValueError, match="contract_mismatch"):
            check(selected, admission_mode=mode)
    finally:
        scope.reset(token)


def test_research_releases_admission_during_worker(case, monkeypatch):
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        OutcomeRetentionError,
    )

    row, root = prepare(2, monkeypatch)
    seen = []

    def inspect(*args):
        with intake.exclusive_v1(root / ".lock"):
            seen.append(True)
        with pytest.raises(OutcomeRetentionError, match="WRITER_BUSY"):
            with intake.exclusive_v1(root / ".research.lock"):
                pytest.fail("second worker")
        raise ValueError("INTERRUPTED")

    monkeypatch.setattr(research, "_dataset", inspect)
    result = intake._slot(inputs.RUN, 2, row, research=True)
    assert seen and result[0]["status"] == "BLOCKED"
    assert not intake._finished("2", result, research=True)
    assert not (root / "research/chain.json").exists()
    packet = research.read_v1(root / "admitted.json")
    pins = research._source_pins(root, 2)
    (root / "first-observed.json").write_text("different")
    with pytest.raises(ValueError, match="ADMISSION_CHANGED"):
        research._publish_checked(
            root / "research", packet, root / "research/chain.json", {}, True, pins
        )
    assert not (root / "research/chain.json").exists()


@pytest.mark.parametrize("slot", [1, 4])
def test_shadow_retry_during_concurrent_admission(case, monkeypatch, slot):
    """Simulated timeout while another admission rereads the same original."""
    from concurrent.futures import ThreadPoolExecutor
    from src.experiments import research_public_spread_return_v1 as public
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        OutcomeRetentionError,
    )

    row, root = prepare(slot, monkeypatch)
    original = (root / "admitted.json").read_bytes()
    quote = public._fetch_quote
    calls = []

    def retry(native, kind):
        assert row["native"] == native
        calls.append(public._remaining.get())
        if len(calls) == 1:
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(intake._slot, inputs.RUN, slot, row).result(timeout=10)
            assert result[0]["status"] == "ADMITTED_OFFLINE_ONLY", result
            assert (root / "admitted.json").read_bytes() == original
            with pytest.raises(OutcomeRetentionError, match="RETENTION_WRITER_BUSY"):
                with intake.exclusive_v1(root / ".research.lock"):
                    pytest.fail("overlapping research")
            raise TimeoutError
        return quote(native, kind)

    monkeypatch.setattr(public, "_fetch_quote", retry)
    (out,) = intake._slot(inputs.RUN, slot, row, research=True)
    assert out["status"] == "RESEARCH_VERIFIED", out
    assert len(calls) == 2 and 0 < calls[1] < calls[0] <= 60
    assert out["research_decision"]["action"] == "HOLD"
    assert out["research_decision"]["productive_apply_authorized"] is False
    assert (root / "admitted.json").read_bytes() == original


@pytest.mark.parametrize("slot", [1, 4])
def test_private_admission_accounts_for_missing_guard(case, monkeypatch, slot):
    """No synthetic safety verdict for a returned role without a guard."""
    from scripts.ops import offline_schedule_history_v1 as history
    from src.experiments import scheduled_shadow_original_v1 as original

    row, root = prepare(slot, monkeypatch)
    run = inputs.RUN
    cut = dict(run=run.identity(), previous={}, protection={})
    day = history.Day.__new__(history.Day)
    day.store = intake.STORE
    day.guard = lambda: None
    day._cut = lambda: cut
    saved = {}
    day._save = lambda key, value: saved.setdefault(key, value)

    def no_guard(work, evidence, item, actual):
        assert actual == run and item["decision_ref"] == row["decision_ref"]
        assert history.follow._sample(work)["scope"]["slot"] == slot
        return dict(status="ORIGINAL_CYCLES_VERIFIED", digest="d" * 64)

    monkeypatch.setattr(original, "audit", no_guard)
    token = intake._research_copy.set((intake.BASE, intake.STORE))
    bound = history.core._day_history.set(day)
    try:
        for _ in range(2):
            (result,) = intake._slot(run, slot, row)
            assert result["status"] == "ADMITTED_OFFLINE_ONLY", result
        assert saved["protection-" + str(slot)]["status"] == "NO_INDEPENDENT_REVIEW"
        assert not (root / "research/core/safety-question.json").exists()
        assert not (root / "research/protection-review/result.json").exists()
    finally:
        history.core._day_history.reset(bound)
        intake._research_copy.reset(token)
