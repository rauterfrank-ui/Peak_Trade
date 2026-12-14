"""Original scheduled DDO writers, native OPT engine, GVEF and causal readback."""

import json
import pytest
from tests.ops import test_admit_scheduled_learning_v1 as inputs
from tests.ops.test_admit_scheduled_learning_v1 import case as case
from tests.learning.test_offline_ddo_research_cycle_v1 import native_research_fixture
from scripts.ops import scheduled_learning_research_v1 as research
from scripts.ops import admit_scheduled_learning_v1 as intake
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1


def prepare(slot, monkeypatch, *, swap="SOL-USD-SWAP"):
    monkeypatch.setattr(intake, "_require_current_receiver", lambda rev: None)
    run = inputs.RUN
    native, family, kind = {
        1: ("INIT-USD-SWAP", "linear_perpetual", "SWAP"),
        2: ("UP-USD_UM_XPERP-310919", "linear_dated_future", "FUTURES"),
        4: ("SOPH-USD_UM_XPERP-310912", "linear_dated_future", "FUTURES"),
        5: (swap, "linear_perpetual", "SWAP"),
    }[slot]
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
def test_native_research(case, monkeypatch, slot):
    row, root = prepare(slot, monkeypatch)
    item = row["episodes"][0] if slot in (2, 5) else row
    session = intake.BASE / "receiver" / inputs.RUN.session(slot)
    fn = intake._paper if slot in (2, 5) else intake._shadow

    def execute():
        prepared = fn(inputs.RUN, slot, row, *([item] if slot in (2, 5) else []), session, root)
        return intake._consume(inputs.RUN, slot, row, item, root, prepared, research=True)

    result = execute()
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
    done = set()
    for expected in [4, 8, 8]:
        intake.poll(run.sha, completed=done, research=True)
        assert len(visited) == expected
    assert visited == [1, 4, 2, 5] * 2 and done == {run.id}


def test_rejected_instrument_never_substituted(case, monkeypatch):
    from src.experiments import research_public_spread_return_v1 as public

    row, root = prepare(5, monkeypatch, swap="BTC-USD-SWAP")
    monkeypatch.setattr(public, "_fetch_quote", lambda *_: pytest.fail("substitute quote"))
    item = row["episodes"][0]
    session = intake.BASE / "receiver" / inputs.RUN.session(5)
    prepared = intake._paper(inputs.RUN, 5, row, item, session, root)
    with pytest.raises(ValueError, match="bitcoin_instrument_forbidden"):
        intake._consume(inputs.RUN, 5, row, item, root, prepared, research=True)
    assert not (root / "research/chain.json").exists()
