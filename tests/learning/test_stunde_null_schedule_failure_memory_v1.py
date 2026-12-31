"""Private 08c and canonical memory fixtures. No venue, service or approval."""

from pathlib import Path
from copy import deepcopy
import pytest

from tests.experiments import test_canonical_automated_offline_research_loop_v1 as trial
from tests.experiments import test_canonical_native_research_session_v1 as native
from tests.experiments.test_canonical_native_research_session_v1 import (
    measured_session as measured_session,
    offline_meta_session as offline_meta_session,
)
from tests.learning import test_stunde_null_schedule_measurement_windows_v1 as windows
from tests.learning.test_stunde_null_schedule_bootstrap_v1 import (
    lab as lab,
    n1_path_reservation as n1_path_reservation,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
cap, h, b, p, s = windows.cap, windows.h, windows.b, windows.p, windows.s
m = b.memory


def research(tmp_path, native=h.ADA):
    base = tmp_path.resolve() / "research"
    experiment = m.experiments.CanonicalExperimentMemoryStoreV1(base / "memory")
    failure = m.failures.CanonicalFailureMemoryStoreV1(base / "failures")
    request = trial._request(
        hypotheses=(trial._hypothesis(market_universe=[native]),),
        champion=trial._candidate(market_universe=[native]),
        experiment_memory_store=experiment,
        failure_memory_store=failure,
        experiment_observations=trial._observations(
            robustness_observations=trial._complete_observations(
                missing_data_stress=dict(missing_fraction=0.1, sharpe=1.2)
            )
        ),
    )
    record = m.loop.canonical_record_payload_v1(
        m.loop.run_canonical_automated_offline_research_loop_v1(request)
    )
    target = base / "trial.json"
    s.publish_v1(target, record)
    return dict(kind="research", root=str(base), head=s.dg(record), trial=str(target))


def test_real_owners_and_market_binding(lab, tmp_path):
    ref = research(tmp_path)
    findings = b._resolve([ref], [h.ADA, h.ETH], p.clock())["questions"]
    assert len(findings) == 1
    (key,) = findings
    assert findings[key]["native"] == h.ADA and findings[key]["role"] == "packet"
    assert findings[key]["reason"] == "REJECTED_DATA_QUALITY"
    assert not b._resolve([ref], [h.ETH], p.clock())["questions"]
    assert b._resolve([ref, ref], [h.ADA], p.clock())["questions"] == findings
    with pytest.raises(ValueError):
        b._resolve([ref], [h.ADA], findings[key]["known_ns"] - 1)
    target = Path(ref["root"]) / "failures" / key / m.failures.RECORD_FILENAME
    target.unlink()
    with pytest.raises(ValueError):
        b._resolve([ref], [h.ADA], p.clock())


def blocked(lab, monkeypatch):
    root, start, _, _ = lab
    with monkeypatch.context() as mp:
        windows.vary_books(lab, mp, {4: 300})
        state = windows.complete(lab, start([h.ADA], minimum=2)["head"])
    assert state["status"] == "BLOCKED" and state["result"] is None
    ref = dict(kind="archive", root=str(root), head=state["head"])
    assert state == b.readback(root, trusted=state["head"])
    return ref


def test_replay_first_disqualifying_page(lab, monkeypatch):
    ref = blocked(lab, monkeypatch)
    facts = b._resolve([ref, ref], [h.ADA], p.clock())["questions"]
    assert len(facts) == 1
    (fact,) = facts.values()
    assert fact["role"] == "book" and fact["stage"] == "control"
    assert fact["distance_ns"] == 2300 * p.MS and fact["limit_ns"] == 2 * b.NS
    assert not b._resolve([ref], [h.ETH], p.clock())["questions"]


def run_study(lab, ref):
    root, _, _, wake = lab
    item = cap.entries(lab)[0]
    pins = []

    def run(pin):
        return b.provision_study(
            root.with_name("next"),
            item["draft"],
            constraints=item["constraints"],
            trusted=pin,
            guard=lambda: None,
            wait_until=wake,
            checkpoint=pins.append,
            failure_memory=[ref],
        )

    state = run(None)
    assert run(pins[-1]) == state
    return state


def test_blocked_archive_changes_next_question_and_measures_effect(lab, monkeypatch):
    ref = blocked(lab, monkeypatch)
    assert b.readback(lab[0], trusted=ref["head"])["failure_memory"] == [ref]
    before = p.clock()
    windows.vary_books(lab, monkeypatch, {7: 351, 9: 375, 11: 375})
    state = run_study(lab, ref)
    assert state["status"] == "PROPOSAL_ONLY" and len(lab[2]) == 12
    assert lab[2][4][1] // s.MIN * s.MIN - 100 * s.MIN > before
    result = state["result"]
    answer = result["followup"]
    assert answer["authority"] == "NONE"
    assert answer["answered"] == list(state["followup"]["questions"])
    assert set(answer["by_native"]) == {h.ADA}
    measured = answer["by_native"][h.ADA]
    assert measured["first"]["book"] == 2000 * p.MS
    assert measured["multiple"]["book"] == 2400 * p.MS
    assert all(
        v["first"] == "S4_SCHEDULE_FRESH_GAP"
        and v["first_exceeded"] == ["book"]
        and v["multiple"] == "PASS"
        for v in measured["controls"]
    )
    assert not b._resolve([ref, *state["failure_memory"]], [h.ADA], p.clock())["questions"]
    assert b.readback(lab[0], trusted=ref["head"])["status"] == "BLOCKED"


def test_failed_retest_keeps_open_history(lab, monkeypatch):
    ref = blocked(lab, monkeypatch)
    windows.vary_books(lab, monkeypatch, {9: 300})
    state = run_study(lab, ref)
    assert state["status"] == "BLOCKED" and state["result"] is None
    questions = b._resolve(state["failure_memory"], [h.ADA], p.clock())["questions"]
    assert set(state["followup"]["questions"]) < set(questions) and len(questions) == 2


def test_bound_joint_capacity_cold_read_and_no_authority(lab, tmp_path, monkeypatch):
    store = b.storage.ledger.store
    monkeypatch.setattr(store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(store, "_memory_pressure", lambda: "NORMAL")
    ref = research(tmp_path)
    items = cap.entries(lab)
    profile = cap.profile(items)
    baseline = cap.plan(items, storage_profile=profile)
    plan = cap.plan(items, storage_profile=profile, failure_memory=[ref])
    assert not lab[2] and plan["sha256"] != baseline["sha256"]
    assert all(len(r["followup"]["questions"]) == 1 for r in plan["body"]["days"])
    for a, z in zip(
        baseline["body"]["storage"]["body"]["days"],
        plan["body"]["storage"]["body"]["days"],
        strict=True,
    ):
        assert a["packets"] == z["packets"] and z["archive_bytes"] > a["archive_bytes"]
    heads = dict.fromkeys(profile["days"])

    def run():
        return b.provision_studies(
            items,
            plan,
            trusted=plan["sha256"],
            heads=heads,
            guard=lambda: None,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
        )

    first = run()
    assert first["authority"] == "NONE" and first["status"] == "PROPOSAL_ONLY" and run() == first
    assert len(lab[2]) == 16
    for day in first["days"]:
        [name] = day["result"]["followup"]["by_native"]
        assert name == h.ADA
        assert all(
            r["first"] == r["multiple"] == "PASS"
            for r in day["result"]["followup"]["by_native"][name]["controls"]
        )
    Path(ref["trial"]).unlink()
    with pytest.raises((OSError, ValueError)):
        run()
    assert len(lab[2]) == 16


@pytest.mark.parametrize(
    "bad", ["pin", "foreign", "normal", "tail", "sequence", "reason", "wrong_native", "wrong_time"]
)
def test_corrupt_gap_cannot_drive_another_study(lab, monkeypatch, bad):
    ref = blocked(lab, monkeypatch)
    path = lab[0] / "3" / "receipt.json"
    item = s.read_v1(path)
    row = item["row"]
    if bad == "pin":
        ref["head"] = s.dg("different")
    elif bad == "foreign":
        row["partial"]["case"]["day"]["window"]["native"] = h.ETH
    elif bad == "normal":
        row["partial"]["failed_page"]["received"] += 10 * b.NS
    elif bad == "tail":
        row["partial"]["raw"]["pages"].pop()
    elif bad == "sequence":
        row["partial"]["raw"]["pages"].reverse()
    elif bad == "reason":
        row["failure"] = "TIMEOUT"
    elif bad == "wrong_native":
        row["native"] = h.ETH
    elif bad == "wrong_time":
        row["finished_ns"] = row["start_ns"]
    if bad != "pin":
        path.unlink()
        s.publish_v1(path, item)
        ref["head"] = s.dg(item)
    with pytest.raises((ValueError, KeyError)):
        cap.plan(cap.entries(lab), failure_memory=[ref])
    assert len(lab[2]) == 4


def test_training_failure_uses_unfitted_policy_even_after_successful_retry(lab, monkeypatch):
    root, start, _, _ = lab
    windows.vary_books(lab, monkeypatch, {1: 1100})
    state = windows.complete(lab, start([h.ADA], minimum=2, attempts=3)["head"])
    assert state["status"] == "PROPOSAL_ONLY" and len(state["failures"]) == 1
    facts = b._resolve(state["failure_memory"], [h.ADA], p.clock())["questions"]
    (fact,) = facts.values()
    assert (
        fact["stage"] == "train"
        and fact["limit_ns"] == 3 * b.NS
        and fact["distance_ns"] == 3100 * p.MS
    )
    assert state["fit"]["by_native"][h.ADA]["book"] == 2 * b.NS
    assert state == b.readback(root, trusted=state["head"])


def test_reference_must_be_bound_before_control(lab, monkeypatch):
    ref = blocked(lab, monkeypatch)
    state = run_study(lab, ref)
    new = lab[0].with_name("next")
    row = s.read_v1(new / "3" / "receipt.json")["row"]
    assert row["baseline_pin"] == state["result"]["followup"]["baseline_pin"]
    assert row["derived_ns"] < s.read_v1(new / "4" / "receipt.json")["row"]["start_ns"]
    assert row["stage"] == "train"
    data = s.read_v1(new / "3" / "receipt.json")
    data["row"]["baseline_pin"] = s.dg("late fit")
    dest = new / "3" / "receipt.json"
    dest.unlink()
    s.publish_v1(dest, data)
    with pytest.raises(ValueError, match="MEMORY_BASELINE"):
        b.readback(new, trusted=state["head"])


@pytest.mark.parametrize("bad", ["parent", "trial", "link", "origin", "authority"])
def test_source_loss_prevents_initial_booking(lab, tmp_path, bad):
    ref = research(tmp_path)
    root = Path(ref["root"])
    if bad == "parent":
        next((root / "memory").glob("*/*.json")).unlink()
    if bad == "trial":
        ref["head"] = s.dg("foreign")
    if bad == "link":
        copy = root / "redirect"
        copy.symlink_to(ref["trial"])
        ref["trial"] = str(copy)
    if bad == "origin":
        del ref["trial"]
    if bad == "authority":
        ref["authority"] = "LIVE"
    items = cap.entries(lab)
    profile = cap.profile(items)
    with pytest.raises((ValueError, OSError)):
        cap.plan(items, storage_profile=profile, failure_memory=[ref])
    assert not list(Path(profile["budget"]).iterdir()) and not lab[2]


def test_native_archive_and_resumed_feedback_share_validated_loop(offline_meta_session, lab):
    # Both archive entries use a separate test market. Neither may target ADA.
    native.test_resume_reads_archived_numerical_evidence(offline_meta_session)
    _, _, archive, _, _, _, root = offline_meta_session
    paths = list(archive.root.glob("*.json"))
    assert len(paths) == 2
    for path in paths:
        ref = dict(kind="research", root=str(root), head=path.stem)
        assert not b._resolve([ref], [h.ADA], p.clock())["questions"]
