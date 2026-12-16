"""Rejection feedback stays isolated from native outcomes and productive authority."""

from copy import deepcopy
from decimal import Decimal as D
from hashlib import sha256
import json
import os
from types import SimpleNamespace

import pytest

from scripts.ops import admit_scheduled_learning_v1 as a
from scripts.ops import scheduled_rejection_feedback_v1 as worker
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import slot_rejection_feedback_v1 as feedback
from tests.ops import test_zkp_lane1_paper_opening_v1 as source
from tests.ops.test_slot_entry_followup_v1 import FIELD, _paper

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def offline(tmp_path, monkeypatch):
    state = tmp_path.resolve()
    base = state / "scheduled-test-slots-v1"
    store = state / "scheduled-learning-v1"
    for k, v in dict(STATE=state, SOURCE=base, STORE=state / "scheduled-slot-economics-v1").items():
        monkeypatch.setattr(worker.bridge.b, k, v)
    monkeypatch.setattr(a, "BASE", base)
    monkeypatch.setattr(a, "STORE", store)
    (base / "receiver").mkdir(parents=True)
    reports = {}
    original = source.C1
    observations = source._observations
    monkeypatch.setattr(
        source,
        "_observations",
        lambda *args, **kw: observations(*args, funding_cut=source.C1 + 1200, **kw),
    )
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(worker, "time", SimpleNamespace(time=lambda: clock.now))
    monkeypatch.setattr(a.review, "prepare", lambda b, sha, approval, run: reports[run.id])
    monkeypatch.setattr(a, "checked_run", lambda rid, sha: reports[rid]["run"])

    def session(rid, steps):
        started = original + rid * 10800
        monkeypatch.setattr(source, "C1", started)
        run = Run(rid, "f" * 40, started - 10, 1)
        clock.now = started + 7210
        root = base / "receiver" / run.session(5)
        tick = _paper(root)
        for step in steps:
            row, path = tick(step)
        (root / "window.json").write_text(json.dumps(dict(started_at=started)))
        slots = {str(k): dict(status="NO_CONFIRMED_RETURN") for k in worker.SURFACES}
        item = slots["5"] = dict(
            status="NO_FILL",
            admitted=False,
            session=root.name,
            job_state="RETURNED",
            initial_selection="a" * 64,
            policy=a.review.TEST_SOURCE_EXCLUDED,
            surface="PAPER_EXCHANGE",
            instrument=source.UP_PAPER_SLOT.instrument_id,
            native=source.UP_PAPER_SLOT.native_id,
        )
        reports[rid] = dict(slots=slots, run=run)
        return SimpleNamespace(
            run=run,
            item=item,
            path=path,
            row=row,
            packet=store / root.name / worker.NAME,
            visit=lambda: worker.supplement(base, store, a.APPROVAL, run, 5, item),
            series=lambda research: a._series(run.sha, rid, research=research)["5"][0],
        )

    return session


def test_no_fill_research_only_and_prior_readback(offline):
    first = offline(1, [0, 1, 2, 3, 33, 34, 64, 95])
    original = first.path.read_bytes()
    assert first.series(False)["status"] == "NO_FILL" and not first.packet.exists()
    result = first.series(True)
    assert result["status"] == "NO_FILL"
    summary = result["rejection_feedback"]
    assert summary["status"] == "OFFLINE_VERIFIED", summary
    assert summary["plans"] >= 1 and summary["forward_pairs"] == 0
    assert first.visit() == summary and first.path.read_bytes() == original
    assert not (first.packet.parent / "admitted.json").exists()
    record = a.read_v1(first.packet)
    local = record["local"]
    assert record["admitted"] is record["optimization_input"] is local["training_target"] is False
    assert record["forward"] is None and local["authority"] == "NONE"
    counts = local["counts"]
    assert counts["open_windows"] and counts["excluded"]["OVERLAP"]
    assert counts["windows"] == counts["open_windows"] + sum(counts["statuses"].values())
    key = next(k for k, g in local["groups"].items() if g["terms"]["minutes"] == 1)
    g = local["groups"][key]
    assert g["model"]["n"] == 2 and g["model"]["baseline"] == 1
    assert g["replay"][0]["population_n"] == 1
    assert g["samples"][0]["known_at"] < g["samples"][1]["start"]
    assert g["samples"][0]["timing"] == "AFTER_TARGET"
    plan = g["representation"]["plan"]
    assert (
        plan["productive_apply_authorized"] is plan["learning_state_mutation_authorized"] is False
    )
    assert (
        g["representation"]["cycle"]["routing_result"]["route"]
        == "LEARNING_RESEARCH_ADAPTATION_INPUT"
    )
    frozen = local["frozen_at"]
    os.utime(first.packet, (frozen, frozen))
    second = offline(2, [0, 1, 2, 33])
    later = second.visit()
    assert later["forward_pairs"] == later["forward_plans"] == 1
    assert second.visit() == later
    check = a.read_v1(second.packet)["forward"]["checks"][key]
    assert check["plan_identity"] == plan["plan_identity"]
    assert check["scores"][0]["population_n"] == 2
    assert check["scores"][0]["frozen_at"] == frozen < second.run.created
    unchanged = second.packet.read_bytes()
    first.path.write_text("{}")
    with pytest.raises((KeyError, ValueError)):
        second.visit()
    assert second.packet.read_bytes() == unchanged


def test_empty_open_duplicates_and_damaged_archives(offline):
    empty = offline(1, [0, 1])
    assert empty.visit() is None and not empty.packet.exists()
    waiting = offline(2, [0, 1, 2])
    report = waiting.visit()
    assert report["counts"]["open_cases"] == 1 and not report["plans"]
    assert a.read_v1(waiting.packet)["local"]["groups"] == {}
    late = offline(3, [0, 1, 2, 95])
    counts = late.visit()["counts"]
    assert counts["excluded"]["SAME_EXIT_BOOK"] == 2 and counts["used_windows"] == 1
    removed = dict(late.row)
    del removed[FIELD]
    late.path.write_text(json.dumps(removed))
    with pytest.raises(ValueError, match="REJECTION_MISSING"):
        late.visit()
    late.row[FIELD]["body"]["results"][0]["net_quote"] = "50000"
    late.row[FIELD]["sha256"] = worker.digest(late.row[FIELD]["body"])
    late.path.write_text(json.dumps(late.row))
    with pytest.raises(ValueError, match="REJECTION_CARD"):
        late.visit()
    assert late.series(True)["rejection_feedback"]["status"] == "UNAVAILABLE"


def test_replay_scores_before_update_and_rechecks_worse_feature():
    def sample(i, prior, net):
        return feedback._sample(
            dict(
                source=str(i),
                start=i * 100,
                known_at=i * 100 + 61,
                status="AFTER_TARGET",
                book_lag_s=1,
                mark_lag_s=1,
                prior_mean_quote=str(prior),
                net_quote=str(net),
                versus_flat="EVEN" if not net else "MISSED_GAIN" if net > 0 else "AVOIDED_LOSS",
            )
        )

    samples = [sample(1, 1, 2), sample(2, -1, -2), sample(3, 1, 0)]
    g = feedback._local(dict(samples=samples, terms={}), dict(slot=5), "a" * 64, 400)
    assert g["outcomes"] == dict(MISSED_GAIN=1, AVOIDED_LOSS=1, EVEN=1)
    assert D(g["mean_net_quote"]) == 0 and g["model"]["baseline"] == 1 / 3
    (score,) = g["replay"]
    assert score["probability"] == 1 and score["baseline"] == 0.5
    assert score["brier"] == 1 and score["baseline_brier"] == 0.25
    assert g["representation"]["recheck_stages"] == [feedback.FEATURE]
    old = dict(
        groups=dict(k=g), scope=dict(session="one"), comparison_scope=dict(slot=5), frozen_at=400
    )
    new = dict(
        groups=dict(k=dict(terms={}, samples=[sample(6, 1, 1), sample(7, 0, -1)])),
        scope=dict(session="two"),
        comparison_scope=dict(slot=5),
    )
    check = feedback.evaluate(old, new, 500)["checks"]["k"]
    assert check["unseen_contexts"] == 1
    assert check["scores"][0]["rechecked"][feedback.FEATURE]["probability"] == 0.5
    with pytest.raises(ValueError):
        feedback.evaluate(old, new, 400)
    for field in ("mode", "revision", "native", "lane"):
        with pytest.raises(ValueError):
            feedback.evaluate(old, dict(new, comparison_scope={field: "changed"}), 500)


def test_integrity_and_restrictions(offline):
    case = offline(1, [0, 1, 2, 33])
    for key, value in dict(
        admitted=True,
        session="other",
        native="other",
        policy="other",
        surface="SHADOW",
        job_state="STARTING",
    ).items():
        before = case.item[key]
        case.item[key] = value
        with pytest.raises(ValueError):
            case.visit()
        case.item[key] = before
    assert not case.packet.exists()
    c = deepcopy(case.row["entry_review"]["entry_economics"]["body"]["comparison"])
    c["total_cost_quote"] = "0"
    x = c["inputs"]
    with pytest.raises(ValueError, match="REJECTION_COSTS"):
        feedback._verify_costs(
            c, D(c["quantity_contracts"]), D(x["unit"]), D(x["fee"]), D(x["slip"])
        )
    case.visit()
    case.packet.write_text("{}")
    with pytest.raises(ValueError, match="RESEARCH_PACKET_DIGEST_MISMATCH"):
        case.visit()
    assert case.packet.read_text() == "{}"


@pytest.mark.parametrize("fixed", [False, True])
def test_shadow_ledger_funding_and_tamper(tmp_path, monkeypatch, fixed):
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "UP")
    row = dict(
        ranked._perp(scope.native_id, base="UP", ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    cfg, assignment = ranked.ranked_config(tmp_path, monkeypatch, row, scope)
    begin = ranked.OBSERVED_UNIX
    slot = int(scope.lane_id.split("_")[-1])
    run = Run(8, "f" * 40, int(begin) - 1, 1)
    cfg.write_text(json.dumps(dict(json.loads(cfg.read_text()), session_id=run.session(slot))))
    observe, cycles, state, t, move = ranked.prepare_ranked_entry(
        tmp_path, cfg, assignment, row, short=True, start=begin, price=D(2)
    )
    read = t.get_json

    def quote(path, query):
        response = read(path, query)
        if fixed and path.endswith("/funding-rate"):
            response.payload["data"][0]["fundingTime"] = str(int((begin + 3600) * 1000))
            response.body = json.dumps(response.payload).encode()
        return response

    t.get_json = quote
    for j, offset in enumerate([0, 0.2, 0.4, 0.6, 0.8, 1, 59, 61, 62]):
        t.now = begin + offset
        t.mark = D(2) - j * move
        assert observe(j).bridge_cycle
    base = tmp_path.resolve()
    evidence = worker.shadow_evidence(base / "receiver" / run.session(slot), slot)
    evidence.mkdir(parents=True)
    (evidence / "planned_actual_timestamps.json").write_text(json.dumps(dict(started_wall=begin)))
    path = evidence / "bridge_cycle_ledger.jsonl"
    path.write_text("".join(json.dumps(c) + "\n" for c in cycles))
    raw = (sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n").encode()
    (evidence / "evidence_manifest.sha256").write_bytes(raw)
    item = dict(
        status="O4_PENDING",
        surface="SHADOW",
        session=run.session(slot),
        job_state="RETURNED",
        instrument=scope.canonical_id,
        native=scope.native_id,
        manifest_digest=sha256(raw).hexdigest(),
        initial_selection="b" * 64,
        policy=a.review.TEST_SOURCE_EXCLUDED,
        admitted=False,
    )
    monkeypatch.setattr(worker, "time", SimpleNamespace(time=lambda: begin + 8000))
    local = worker._local(base, run, slot, item, begin + 7500)
    assert local["scope"]["mode"] == "RANKED_SHADOW" and state.venue_flat
    if fixed:
        assert local["counts"]["used_windows"] == 1
        assert next(iter(local["groups"].values()))["terms"]["side"] == "SELL"
    else:
        assert local["counts"]["statuses"]["FUNDING_OR_EXPIRY_UNRESOLVED"] > 0
        assert not local["groups"]
    path.write_bytes(path.read_bytes().rstrip())
    with pytest.raises(ValueError, match="REJECTION_LEDGER"):
        worker._local(base, run, slot, item, begin + 7500)


def test_failed_feedback_is_retried_without_admission(monkeypatch):
    completed = set()
    monkeypatch.setattr(a, "_require_current_receiver", lambda sha: None)
    monkeypatch.setattr(a.review, "prepare", lambda *args: dict(available_run_ids=[1]))
    rows = {"5": [dict(status="NO_FILL", rejection_feedback=dict(status="UNAVAILABLE"))]}
    monkeypatch.setattr(a, "_series", lambda *args, **kw: rows)
    a.poll("f" * 40, completed=completed, research=True)
    assert not completed
    rows["5"][0]["rejection_feedback"]["status"] = "OFFLINE_VERIFIED"
    a.poll("f" * 40, completed=completed, research=True)
    assert completed == {1}
