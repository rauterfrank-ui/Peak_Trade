"""One-way research use of B with a chronological split and immutable A receipts."""

import json
import time
from copy import deepcopy
from types import SimpleNamespace
import pytest

from scripts.ops import admit_scheduled_learning_v1 as a
from scripts.ops import scheduled_learning_economics_v1 as bridge
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import scheduled_economics_study_v1 as study

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def offline(tmp_path, monkeypatch):
    state = tmp_path.resolve()
    store = state / "scheduled-learning-v1"
    base = state / "scheduled-test-slots-v1"
    store.mkdir()
    base.mkdir()
    for k, v in dict(STATE=state, SOURCE=base, STORE=state / "scheduled-slot-economics-v1").items():
        monkeypatch.setattr(bridge.b, k, v)
    # Synthetic offsets must follow real filesystem publication times.
    epoch = int(time.time()) + 10
    batches = {}
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(time=lambda: clock.now))
    opened = []

    def replay(root, run, slot, keys, results=None):
        opened.append((run.id, slot))
        assert root == store
        return deepcopy(batches[run.session(slot)])

    monkeypatch.setattr(bridge, "_batch", replay)

    def visit(
        rid,
        slot,
        labels,
        *,
        created=None,
        now=None,
        config="same",
        revision="a" * 40,
        duplicate=None,
    ):
        run = Run(rid, revision, created or epoch + rid * 100, 1)
        clock.now = epoch + now if now is not None else run.created + 80
        session = run.session(slot)
        rows = [
            dict(
                case=session,
                experiment=f"{rid:064x}",
                learning_digest=f"{rid + 1:064x}",
                source=duplicate or f"{session}-{i}",
                scope=dict(config=config, currency="USDT"),
                label=label,
            )
            for i, label in enumerate(labels)
        ]
        keys = [str(i) for i in range(len(rows))]
        batches[session] = dict(
            slot=slot,
            session=session,
            revision=revision,
            attempt=1,
            keys=keys,
            created=run.created,
            completed=run.created + 50,
            rows=rows,
            instrument=f"rotating-{rid}",
        )
        items = [dict(review_key=k) for k in keys]
        report = items[0] if slot in (1, 4) else dict(episodes=items)
        results = [dict(status="RESEARCH_VERIFIED") for k in keys]
        bridge.supplement(base, store, a.APPROVAL, run, slot, report, results)
        return a.read_v1(store / session / bridge.NAME)

    return SimpleNamespace(visit=visit, opened=opened, store=store, batches=batches)


def age(x, y):
    return [dict(age_seconds=x, correct=y)]


def fee(turnover, paid, rate="0.001", currency="USDT"):
    return dict(
        fees=paid,
        costs=dict(
            status="OBSERVED",
            turnover_quote=turnover,
            fees_quote=paid,
            basis=dict(
                family="PAPER_CLOSED_EPISODE",
                currency=currency,
                settlement=currency,
                fee_model="per_notional",
                fee_rate=rate,
            ),
        ),
    )


def test_rotating_shadow_transfer_uses_frozen_rule_and_same_label(offline):
    v = offline.visit
    assert not v(1, 1, age(1, 1))["models"]
    second = v(2, 1, age(3, 0))
    (model,) = second["models"].values()
    assert model == dict(n=2, baseline=0.5, slope=-0.5, mean_age=2)
    # A same-run development receipt and a late prior receipt are both ineligible.
    v(3, 1, age(1, 0), now=401)
    v(4, 1, age(1, 0), now=460)
    offline.opened.clear()
    check = v(4, 4, age(1, 1))
    assert offline.opened == [(4, 4), (1, 1), (2, 1)]
    assert check["frozen_plan"]["session"] == "scheduled-2-s1"
    assert "models" not in check and "representation" not in check
    assert check["scores"] == [
        dict(
            status="PAIRED_REPLAY",
            n=2,
            baseline=0.5,
            with_age=1.0,
            baseline_brier=0.25,
            age_brier=0.0,
        )
    ]
    assert v(4, 4, age(1, 1), now=890) == check
    assert v(5, 4, age(2, None))["scores"] == [dict(status="NO_DIRECTION_TARGET")]
    assert v(6, 4, age(2, 1), config="different")["scores"] == [dict(status="NO_FROZEN_AGE_MODEL")]
    offline.opened.clear()
    latest = v(7, 1, age(2, 0))
    assert all(slot == 1 for _, slot in offline.opened)
    assert next(iter(latest["models"].values()))["n"] == 5


def test_paper_weighted_fees_and_missing_allocation(offline):
    v = offline.visit
    missing = dict(costs=dict(status="UNAVAILABLE"))
    training = v(1, 2, [fee("10", "0.02"), fee("90", "0.09"), missing])
    assert next(iter(training["models"].values())) == dict(n=2, fee_bps="11.00")
    results = v(2, 5, [fee("20", "0.02"), fee("20", "0.02", "other"), missing])
    score, other, absent = results["scores"]
    assert score == dict(
        status="FEE_REPLAY", n=2, expected_bps="11.00", observed_bps="10.00", error_bps="-1.00"
    )
    assert other["status"] == "NO_FROZEN_FEE_MODEL"
    assert absent["status"] == "COST_ALLOCATION_UNAVAILABLE"
    assert "models" not in results and len(training["models"]) == 1
    assert not v(3, 5, [fee("20", "0.02")], revision="b" * 40)["frozen_plan"]


def test_validation_never_trains_or_selects_and_duplicates_are_rejected(offline):
    v = offline.visit
    first = v(1, 1, age(1, 1), now=200)
    assert v(2, 4, age(1, 1))["frozen_plan"] is None
    with pytest.raises(ValueError, match="STUDY_SPLIT"):
        v(3, 4, age(1, 0), duplicate="scheduled-1-s1-0")
    with pytest.raises(ValueError, match="STUDY_SPLIT"):
        v(3, 1, age(1, 1), duplicate="scheduled-1-s1-0")
    with pytest.raises(ValueError, match="TRAINING_ROLE"):
        study.fit(1, [dict(first["batch"], slot=4)])
    with pytest.raises(ValueError, match="HOLDOUT"):
        study.fit(5, [])
    offline.batches["scheduled-1-s1"]["rows"][0]["label"]["correct"] = 0
    with pytest.raises(ValueError, match="HISTORY_CHANGED"):
        v(4, 4, age(1, 0))


def test_changed_plan_and_replay_cannot_replace_a_receipt(offline):
    v = offline.visit
    v(1, 1, age(1, 1))
    v(2, 1, age(3, 0))
    original = v(3, 4, age(2, 1))
    path = offline.store / "scheduled-3-s4" / bridge.NAME
    with pytest.raises(Exception, match="IMMUTABLE_CONFLICT"):
        v(3, 4, age(2, 0))
    assert a.read_v1(path) == original
    prior = offline.store / "scheduled-2-s1" / bridge.NAME
    changed = a.read_v1(prior)
    next(iter(changed["models"].values()))["baseline"] = 1
    prior.unlink()
    a.publish_v1(prior, changed)
    with pytest.raises(ValueError, match="STUDY_SPLIT"):
        v(4, 4, age(2, 1))


def test_b_pause_and_path_redirection_do_not_change_a(offline, monkeypatch):
    pause = bridge.b.STORE / "PAUSE"
    pause.parent.mkdir()
    pause.touch()
    run = Run(3, "a" * 40, 300, 1)
    monkeypatch.setattr(a, "STORE", offline.store)
    monkeypatch.setattr(a, "BASE", bridge.b.SOURCE)
    monkeypatch.setattr(a, "checked_run", lambda *_: run)
    monkeypatch.setattr(
        a.review, "prepare", lambda *_: dict(slots={str(i): {} for i in a.SURFACES})
    )
    monkeypatch.setattr(a, "_slot", lambda *args, **kw: [dict(status="RESEARCH_VERIFIED")])
    result = a._series(run.sha, run.id, research=True)
    for (row,) in result.values():
        assert row["status"] == "RESEARCH_VERIFIED"
        assert row["economics_study"] == dict(status="UNAVAILABLE", reason="B_PAUSED_OR_REDIRECTED")
    assert not list(offline.store.iterdir())
    pause.unlink()
    (offline.store / run.session(1)).symlink_to(bridge.b.STORE)
    with pytest.raises(ValueError):
        offline.visit(3, 1, age(2, 1))
    assert not list(bridge.b.STORE.iterdir())


def test_only_measured_development_pair_reaches_learning_consumer(offline):
    v = offline.visit
    v(1, 1, age(1, 1))
    first = v(2, 1, age(3, 0))
    assert first["representation"]["plan"] is None
    second = v(3, 1, age(2, 1))
    report = second["representation"]
    route = report["cycle"]["routing_result"]
    assert route["semantic_routing_class"] == "LEARNING_REPRESENTATION"
    assert route["learning_consumer_invoked"] and not route["optimization_consumer_invoked"]
    assert report["plan"]["productive_apply_authorized"] is False
    assert report["plan"]["evaluation_fixture_label"] == "MEASURED_MARK_AGE_VS_POOLED_BRIER"
    assert "representation" not in v(4, 4, age(3, 1))
    assert v(4, 1, age(2, None))["representation"]["plan"] is None
    later = v(5, 1, age(3, 1))
    (observed,) = later["representation"]["evaluation"]
    assert observed["plan_identity"] == report["plan"]["plan_identity"]
    assert observed["observed_experiment"] == f"{5:064x}"
    assert not observed["independent_quality_proven"]
    assert next(iter(later["models"].values()))["n"] == 4
    after = v(6, 1, age(3, 0))
    assert [x["plan_identity"] for x in after["representation"]["evaluation"]] == [
        later["representation"]["plan"]["plan_identity"]
    ]
    with pytest.raises(ValueError, match="RESEARCH_ROLE"):
        study.development_question(dict(slot=4), [first])


def test_no_variation_no_estimated_age_effect(offline):
    for i in range(1, 4):
        assert offline.visit(i, 1, age(0.1, i % 2))["models"] == {}
    assert offline.visit(4, 4, age(0.1, 1))["scores"] == [dict(status="NO_FROZEN_AGE_MODEL")]


def test_b_cost_owner_supplies_observed_fee_only(offline):
    from tests.ops.test_slot_economics_comparison_v1 import episode, paper_costs

    e = episode()
    first = dict(fees=e["fees"], costs=paper_costs(e))
    offline.visit(1, 2, [first])
    later = dict(e, funding_signed="0.10", net="0.08")
    other = dict(fees=e["fees"], costs=paper_costs(later))
    (score,) = offline.visit(2, 5, [other])["scores"]
    assert score["expected_bps"] == score["observed_bps"] == "5.00"
    assert score["error_bps"] == "0.00"


@pytest.mark.parametrize("lane,slot", [(1, 4), (2, 5), (1, 1)])
def test_late_rule_link_cannot_validate_even_on_retry(offline, monkeypatch, lane, slot):
    import os
    from pathlib import Path

    link = os.link
    prior = offline.store / f"scheduled-1-s{lane}" / bridge.NAME
    cutoff = None

    def delayed(source, target):
        nonlocal cutoff
        if target == prior:
            time.sleep(0.01)
            cutoff = time.time()
            assert not prior.exists() and Path(source).stat().st_mtime < cutoff
            time.sleep(0.01)
        return link(source, target)

    monkeypatch.setattr(os, "link", delayed)
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    first = offline.visit(1, lane, labels, created=int(time.time()) - 200)
    assert first["frozen_at"] < cutoff < prior.stat().st_ctime
    for _ in range(2):
        with pytest.raises(ValueError, match="STUDY_PUBLICATION_CLOCK"):
            offline.visit(2, slot, labels, created=cutoff)
        assert not (offline.store / f"scheduled-2-s{slot}" / bridge.NAME).exists()


@pytest.mark.parametrize("binding", [False, True])
def test_restored_development_directory_blocks_previous_validation(offline, binding):
    created = int(time.time()) - 200
    offline.visit(1, 2, [fee("20", "0.02")], created=created)
    path = (
        bridge._binding_path(offline.store, "scheduled-1-s2")
        if binding
        else offline.store / "scheduled-1-s2" / bridge.NAME
    )
    session = path.parent
    time.sleep(0.01)
    cutoff = time.time()
    previous = offline.visit(2, 5, [fee("20", "0.02")], created=cutoff)
    assert previous["scores"][0]["status"] == "FEE_REPLAY"
    session.rename(offline.store / "away").rename(session)
    assert path.stat().st_ctime < cutoff < session.stat().st_ctime
    with pytest.raises(ValueError, match="STUDY_PUBLICATION_CLOCK"):
        offline.visit(2, 5, [fee("20", "0.02")], created=cutoff)
    assert a.read_v1(offline.store / "scheduled-2-s5" / bridge.NAME) == previous


@pytest.mark.parametrize("lane,slot", [(1, 1), (1, 4), (2, 5)])
def test_store_return_invalidates_prior_but_other_sessions_do_not(offline, lane, slot):
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    offline.visit(1, lane, labels, created=int(time.time()) - 200)
    time.sleep(0.01)
    cutoff = time.time()
    store = offline.store
    time.sleep(0.01)
    (store / "scheduled-99-s5").mkdir()
    previous = offline.visit(2, slot, labels, created=cutoff)
    assert offline.visit(2, slot, labels, created=cutoff) == previous
    store.rename(store.with_name("away")).rename(store)
    for _ in range(2):
        with pytest.raises(ValueError, match="STUDY_PUBLICATION_CLOCK"):
            offline.visit(2, slot, labels, created=cutoff)
    assert a.read_v1(store / f"scheduled-2-s{slot}" / bridge.NAME) == previous


def _pending_poll(offline, monkeypatch, run, slot):
    from scripts.ops import paper_clock_feedback_v1, scheduled_double_play_study_v1
    from scripts.ops import scheduled_rejection_feedback_v1

    slots = {key: dict(status="NOT_REQUESTED") for key in "1245"}
    slots[str(slot)] = (
        dict(status="O4_DUE_UNVERIFIED", review_key="0")
        if slot in (1, 4)
        else dict(status="CLOSED_EPISODES_FOR_REVIEW", episodes=[dict(review_key="0")])
    )
    slots["3"] = dict(status="QUEUED")
    monkeypatch.setattr(a, "_shadow_reviews", lambda *args: None)
    monkeypatch.setattr(a, "BASE", bridge.b.SOURCE)
    monkeypatch.setattr(a, "STORE", offline.store)
    monkeypatch.setattr(a, "_require_current_receiver", lambda rev: None)
    monkeypatch.setattr(a, "checked_run", lambda *args: run)
    monkeypatch.setattr(
        a.review, "prepare", lambda *args: dict(available_run_ids=[run.id], slots=slots)
    )
    monkeypatch.setattr(a, "_slot", lambda *args, **kw: [dict(status="RESEARCH_VERIFIED")])
    monkeypatch.setattr(scheduled_rejection_feedback_v1, "supplement", lambda *args: None)
    monkeypatch.setattr(paper_clock_feedback_v1, "supplement", lambda *args, **kw: None)

    def paper(*args):
        # This fixture isolates economics. Its stand-in uses the same files.
        args[-1]["paper"] = args[-1]["economics"]
        return dict(status="DEVELOPMENT" if slot == 2 else "NO_FROZEN_PLAN")

    monkeypatch.setattr(scheduled_double_play_study_v1, "supplement", paper)
    progress, done = {}, set()

    def poll():
        report = a.poll(run.sha, research=True, completed=done, progress=progress)
        return report["runs"][run.id][str(slot)][0]

    return poll, slots, progress, done


@pytest.mark.parametrize(
    "change", ["store", "session", "missing", "extra", "receipt", "replaced", "batch"]
)
def test_pending_sibling_revalidates_economics_before_completion(offline, monkeypatch, change):
    labels = [fee("20", "0.02")]
    offline.visit(1, 2, labels, created=int(time.time()) - 200)
    time.sleep(0.01)
    run = Run(2, "a" * 40, time.time(), 1)
    store = offline.store
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, 5)
    previous = offline.visit(2, 5, labels, created=run.created)
    first = poll()
    assert first["economics_study"]["scores"] == ["FEE_REPLAY"]
    assert "digest" not in first["economics_study"]
    assert progress[run.id]["receipts"][run.session(5)]["digest"] == bridge.digest_v1(previous)
    assert poll() == first and "5" in progress[run.id]
    prior = store / "scheduled-1-s2"
    receipt = store / run.session(5) / bridge.NAME
    time.sleep(0.01)
    if change in ("store", "session"):
        target = store if change == "store" else prior
        target.rename(target.with_name("away")).rename(target)
    elif change == "missing":
        (prior / bridge.NAME).unlink()
    elif change == "extra":
        (prior / "extra").touch()
    elif change in ("receipt", "replaced"):
        receipt.unlink()
        if change == "replaced":
            previous = dict(previous, frozen_at=previous["frozen_at"] - 1)
            bridge.publish_v1(receipt, previous)
    else:
        offline.batches[prior.name]["rows"][0]["source"] = "changed"
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    result = poll()
    assert result["economics_study"]["status"] == "UNAVAILABLE"
    if change in ("receipt", "replaced"):
        assert result["economics_study"]["reason"] == "STUDY_RECEIPT_CHANGED"
    assert "double_play_study" not in result and not done and "5" not in progress[run.id]
    assert first["economics_study"]["status"] == "OFFLINE_VERIFIED"
    if change == "receipt":
        assert not receipt.exists()
    else:
        assert a.read_v1(receipt) == previous


@pytest.mark.parametrize(
    "slot,due", [(1, False), (4, False), (2, False), (5, False), (1, True), (4, True)]
)
@pytest.mark.parametrize("replacement", [False, True])
def test_original_receipt_required_until_run_finishes(offline, monkeypatch, slot, due, replacement):
    from scripts.ops import scheduled_shadow_effect_v1 as effect

    run = Run(2, "a" * 40, time.time(), 1)
    labels = age(1, 1) if slot in (1, 4) else [fee("20", "0.02")]
    original = offline.visit(run.id, slot, labels, created=run.created)
    path = offline.store / run.session(slot) / bridge.NAME
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, slot)
    first = poll()
    assert first["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert poll() == first and str(slot) in progress[run.id]
    if due:
        work = path.parent / "0/research"
        end = effect.fw._now().isoformat().replace("+00:00", "Z")
        bridge.publish_v1(work / "core/entry-schedule.json", dict(ends=[end]))
        assert a._shadow_due(work, slot)

    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    path.unlink()
    if replacement:
        changed = dict(original, frozen_at=original["frozen_at"] - 1)
        bridge.publish_v1(path, changed)
    for _ in range(3):
        row = poll()
        assert row["economics_study"] == dict(status="UNAVAILABLE", reason="STUDY_RECEIPT_CHANGED")
        assert "double_play_study" not in row and not done
        assert str(slot) not in progress[run.id]
        if replacement:
            assert a.read_v1(path) == changed
        else:
            assert not path.exists()

    if replacement:
        path.unlink()
    bridge.publish_v1(path, original)
    assert poll() == first and done == {run.id} and not progress


def test_unfinished_shadow_keeps_receipt_through_blocked_retry(offline, monkeypatch):
    run = Run(2, "a" * 40, time.time(), 1)
    original = offline.visit(run.id, 4, age(1, 1), created=run.created)
    path = offline.store / run.session(4) / bridge.NAME
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, 4)
    with monkeypatch.context() as mp:

        def pending(r, slot, item, row):
            row["prospective"] = dict(retry_pending=True)

        mp.setattr(a, "_shadow_reviews", pending)
        assert poll()["economics_study"]["status"] == "OFFLINE_VERIFIED"
        assert "4" not in progress[run.id] and not done
        mp.setattr(a, "_slot", lambda *args, **kw: [dict(status="WAITING_FOR_ADMISSION")])
        assert poll()["status"] == "WAITING_FOR_ADMISSION"

    retry = Run(run.id, run.sha, run.created, 2)
    monkeypatch.setattr(a, "checked_run", lambda *args: retry)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    path.unlink()
    assert poll()["economics_study"]["reason"] == "STUDY_RECEIPT_CHANGED"
    assert not path.exists() and not done
    bridge.publish_v1(path, original)
    assert poll()["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert done == {run.id} and not progress


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
@pytest.mark.parametrize("change", ["lost", "replaced", "both", "prior", "rule"])
def test_cold_poll_cannot_rebind_study_or_prior(offline, monkeypatch, slot, change):
    lane = study.DEVELOPMENT[slot]
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    offline.visit(1, lane, labels)
    original = offline.visit(2, slot, labels)
    run = Run(2, "a" * 40, original["batch"]["created"], 2)
    path = offline.store / run.session(slot) / bridge.NAME
    prior = offline.store / f"scheduled-1-s{lane}" / bridge.NAME

    def restart():
        poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, slot)
        slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
        return poll(), done

    row, done = restart()
    assert done == {run.id} and row["economics_study"]["status"] == "OFFLINE_VERIFIED"
    if change != "prior":
        path.unlink()
    if change == "replaced":
        bridge.publish_v1(path, dict(original, frozen_at=original["frozen_at"] - 1))
    if change == "rule":
        field = dict(previous=[]) if slot == lane else dict(frozen_plan=None)
        bridge.publish_v1(path, dict(original, **field))
    if change in ("prior", "both"):
        prior.unlink()
    before = path.read_bytes() if path.exists() else None
    for _ in range(2):
        row, done = restart()
        assert not done and row["status"] == "RESEARCH_VERIFIED"
        assert row["economics_study"]["status"] == "UNAVAILABLE"
        assert "double_play_study" not in row
        assert (path.read_bytes() if path.exists() else None) == before


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
def test_first_use_cannot_silently_drop_missing_development(offline, slot):
    lane = study.DEVELOPMENT[slot]
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    offline.visit(1, lane, labels)
    (offline.store / f"scheduled-1-s{lane}" / bridge.NAME).unlink()
    with pytest.raises(ValueError, match="STUDY_HISTORY_CHANGED"):
        offline.visit(2, slot, labels)
    assert not (offline.store / f"scheduled-2-s{slot}" / bridge.NAME).exists()


@pytest.mark.parametrize("change", ["legacy", "empty", "redirect", "linked", "revision", "late"])
def test_binding_cannot_be_rebuilt_or_hide_prior(offline, change):
    original = offline.visit(1, 1, age(1, 1))
    session = original["batch"]["session"]
    path = offline.store / session / bridge.NAME
    pin = bridge._binding_path(offline.store, session)
    backup = offline.store / "backup"
    pin.rename(backup)
    if change == "legacy":
        pin.parent.rmdir()
    elif change == "empty":
        path.unlink()
    elif change == "redirect":
        pin.symlink_to(backup)
    elif change == "linked":
        pin.hardlink_to(backup)
    else:
        binding = bridge._read(backup)
        if change == "revision":
            binding["revision"] = "b" * 40
        else:
            binding["frozen_at"] += 500
        bridge.publish_v1(pin, binding)
    for rid, slot in ((1, 1), (2, 4)):
        with pytest.raises(ValueError, match="STUDY_|UNBOUND_SOURCE_FILE|N1_TEST_WRITE_ALIAS"):
            offline.visit(rid, slot, age(1, 1))
    assert not (offline.store / "scheduled-2-s4" / bridge.NAME).exists()
    assert (bridge._read(path) if path.exists() else None) == (
        None if change == "empty" else original
    )
    if change in ("legacy", "empty"):
        assert not pin.exists()


def test_interrupted_publication_never_chooses_another_freeze(offline, monkeypatch):
    path = offline.store / "scheduled-1-s1" / bridge.NAME
    pin = bridge._binding_path(offline.store, path.parent.name)
    publish = bridge.publish_v1

    def stop(target, record, **kwargs):
        if target == path:
            raise OSError("interrupted")
        publish(target, record, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(bridge, "publish_v1", stop)
        with pytest.raises(OSError, match="interrupted"):
            offline.visit(1, 1, age(1, 1))
    before = pin.read_bytes()
    with pytest.raises(ValueError, match="STUDY_RECEIPT_CHANGED"):
        offline.visit(1, 1, age(1, 1), now=190)
    assert pin.read_bytes() == before and not path.exists()


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
@pytest.mark.parametrize("edge", ["calculation", "binding", "receipt", "readback"])
@pytest.mark.parametrize("lost", ["rule", "pin"])
def test_publication_requires_history_through_readback(offline, monkeypatch, slot, edge, lost):
    lane = study.DEVELOPMENT[slot]
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    original = offline.visit(1, lane, labels)
    session = original["batch"]["session"]
    source = (
        offline.store / session / bridge.NAME
        if lost == "rule"
        else bridge._binding_path(offline.store, session)
    )
    target = offline.store / f"scheduled-2-s{slot}" / bridge.NAME
    pin = bridge._binding_path(offline.store, target.parent.name)
    calculate, publish = bridge._result, bridge.publish_v1

    def result(*args):
        value = calculate(*args)
        if edge == "calculation":
            source.unlink()
        return value

    def write(path, body, **kwargs):
        if (edge == "binding" and path == pin) or (edge == "receipt" and path == target):
            source.unlink()
        publish(path, body, **kwargs)
        if edge == "readback" and path == target:
            source.unlink()

    monkeypatch.setattr(bridge, "_result", result)
    monkeypatch.setattr(bridge, "publish_v1", write)
    with pytest.raises(ValueError, match="STUDY_(HISTORY_CHANGED|BINDING_MISSING)"):
        offline.visit(2, slot, labels)
    assert not source.exists()
    assert pin.exists() == (edge in ("receipt", "readback"))
    assert target.exists() == (edge == "readback")
    assert not list(target.parent.glob(".prepared-*"))
    assert not list(pin.parent.glob(".prepared-*"))


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
@pytest.mark.parametrize("loss", ["current", "prior"])
def test_final_gate_invalidates_cached_verdict(offline, monkeypatch, slot, loss):
    lane = study.DEVELOPMENT[slot]
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    prior = offline.visit(1, lane, labels)
    current = offline.visit(2, slot, labels)
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, slot)
    assert poll()["economics_study"]["status"] == "OFFLINE_VERIFIED"
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    source = current if loss == "current" else prior
    pin = bridge._binding_path(offline.store, source["batch"]["session"])
    finished = a._finished

    def finish(key, rows, **kwargs):
        ready = finished(key, rows, **kwargs)
        if key == "3" and ready and pin.exists():
            pin.unlink()
        return ready

    monkeypatch.setattr(a, "_finished", finish)
    row = poll()
    assert not pin.exists() and not done and str(slot) not in progress[run.id]
    assert row["economics_study"]["status"] == "UNAVAILABLE"
    assert "double_play_study" not in row
    assert progress[run.id]["receipts"][run.session(slot)]["digest"] == bridge.digest_v1(current)
    assert poll()["economics_study"]["status"] == "UNAVAILABLE" and not done


@pytest.mark.parametrize("with_progress", [False, True])
def test_clock_feedback_cannot_leave_a_stale_paper_result(offline, monkeypatch, with_progress):
    from scripts.ops import paper_clock_feedback_v1

    labels = [fee("20", "0.02")]
    prior = offline.visit(1, 2, labels)
    current = offline.visit(2, 5, labels)
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    _, slots, progress, done = _pending_poll(offline, monkeypatch, run, 5)
    path = offline.store / prior["batch"]["session"] / bridge.NAME

    def feedback(*args, **kwargs):
        path.unlink()
        return dict(status="OBSERVED")

    monkeypatch.setattr(paper_clock_feedback_v1, "supplement", feedback)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    result = a.poll(
        run.sha, completed=done, research=True, progress=progress if with_progress else None
    )
    row = result["runs"][run.id]["5"][0]
    assert row["market_delivery"]["status"] == "OBSERVED"
    assert row["economics_study"]["status"] == "UNAVAILABLE"
    assert "double_play_study" not in row and not done
    assert "5" not in progress.get(run.id, {})


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
@pytest.mark.parametrize("binding", [False, True])
def test_loss_after_final_history_read_blocks_completion(offline, monkeypatch, slot, binding):
    lane = study.DEVELOPMENT[slot]
    labels = age(1, 1) if lane == 1 else [fee("20", "0.02")]
    prior = offline.visit(1, lane, labels)["batch"]["session"]
    current = offline.visit(2, slot, labels)
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, slot)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    path = (
        bridge._binding_path(offline.store, prior)
        if binding
        else offline.store / prior / bridge.NAME
    )
    finished, read = a._finished, bridge._bound_study
    reads = None

    def final(key, rows, **kwargs):
        nonlocal reads
        if key == "3":
            reads = 0
        return finished(key, rows, **kwargs)

    def interrupted(store, session):
        nonlocal reads
        if reads is not None and session == run.session(slot):
            reads += 1
            if reads == 2:
                path.unlink()
        return read(store, session)

    monkeypatch.setattr(a, "_finished", final)
    monkeypatch.setattr(bridge, "_bound_study", interrupted)
    row = poll()
    assert not path.exists() and not done and str(slot) not in progress[run.id]
    assert row["economics_study"]["status"] == "UNAVAILABLE"
    assert "double_play_study" not in row


def test_later_slot_cannot_invalidate_already_verified_sibling(offline, monkeypatch):
    first = offline.visit(1, 1, age(1, 1))
    offline.visit(1, 4, age(1, 1))
    run = Run(1, "a" * 40, first["batch"]["created"], 1)
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, 1)
    slots["4"] = dict(slots["1"])
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    pin = bridge._binding_path(offline.store, run.session(1))
    verify = a._verify_study

    def interrupt(r, key, rows, receipts):
        result = verify(r, key, rows, receipts)
        # After the series has populated the cache and before the marker.
        if key == "4" and "4" in progress[run.id] and not done:
            pin.unlink()
        return result

    monkeypatch.setattr(a, "_verify_study", interrupt)
    assert poll()["economics_study"]["status"] == "UNAVAILABLE"
    assert not pin.exists() and not done
    assert "1" not in progress[run.id] and "4" in progress[run.id]


@pytest.mark.parametrize("restore_directory", [False, True])
def test_receipt_must_survive_the_completion_transition(offline, monkeypatch, restore_directory):
    prior = offline.visit(1, 1, age(1, 1), created=int(time.time()) - 200)
    time.sleep(0.01)
    current = offline.visit(2, 4, age(1, 1), created=time.time())
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    _, slots, progress, _ = _pending_poll(offline, monkeypatch, run, 4)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    path = offline.store / prior["batch"]["session"] / bridge.NAME

    class Interrupted(set):
        def add(self, value):
            if restore_directory:
                path.parent.rename(offline.store / "away").rename(path.parent)
            else:
                path.unlink()
            super().add(value)

    done = Interrupted()
    result = a.poll(run.sha, completed=done, research=True, progress=progress)
    assert path.exists() == restore_directory and not done
    verdict = result["runs"][run.id]["4"][0]["economics_study"]
    assert verdict["status"] == "UNAVAILABLE"
    if restore_directory:
        assert verdict["reason"] == "STUDY_PUBLICATION_CLOCK"
    assert "4" not in progress[run.id]


@pytest.mark.parametrize("binding", [False, True])
def test_completion_binds_earlier_sibling_during_last_review(offline, monkeypatch, binding):
    prior = offline.visit(1, 1, age(1, 1))
    current = offline.visit(2, 1, age(1, 1))
    validation = offline.visit(2, 4, age(1, 1))
    assert validation["frozen_plan"]["session"] == prior["batch"]["session"]
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, 1)
    slots["4"] = dict(slots["1"])
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    session = run.session(1)
    path = (
        bridge._binding_path(offline.store, session)
        if binding
        else offline.store / session / bridge.NAME
    )
    verify = a._verify_study

    def interrupt(r, key, rows, receipts):
        if key == "4" and done and path.exists():
            path.unlink()
        return verify(r, key, rows, receipts)

    monkeypatch.setattr(a, "_verify_study", interrupt)
    for _ in range(2):
        assert poll()["economics_study"]["status"] == "UNAVAILABLE"
        assert not done and not path.exists()
        assert "1" not in progress[run.id] and "4" in progress[run.id]
        assert session in progress[run.id]["receipts"]


@pytest.mark.parametrize("move", [False, True])
def test_final_confirmation_binds_store_but_allows_other_sessions(offline, monkeypatch, move):
    offline.visit(1, 1, age(1, 1), created=int(time.time()) - 200)
    time.sleep(0.01)
    current = offline.visit(2, 4, age(1, 1), created=time.time())
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    poll, slots, progress, done = _pending_poll(offline, monkeypatch, run, 4)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    verify = a._verify_study
    store = offline.store
    changed = False

    def interrupt(*args):
        nonlocal changed
        result = verify(*args)
        if done and not changed:
            changed = True
            if move:
                store.rename(store.with_name("away")).rename(store)
            else:
                (store / "scheduled-99-s5").mkdir()
        return result

    monkeypatch.setattr(a, "_verify_study", interrupt)
    verdict = poll()["economics_study"]
    assert changed
    if move:
        assert verdict == dict(status="UNAVAILABLE", reason="STUDY_PUBLICATION_CLOCK")
        assert not done and "4" not in progress[run.id]
        assert poll()["economics_study"] == verdict and not done
    else:
        assert verdict["status"] == "OFFLINE_VERIFIED" and done == {run.id} and not progress


@pytest.mark.parametrize("with_progress", [False, True])
@pytest.mark.parametrize("shared", [False, True])
def test_completed_run_rechecks_prior_receipt_before_skip(
    offline, monkeypatch, with_progress, shared
):
    prior = offline.visit(1, 1, age(1, 1))
    current = offline.visit(2, 1, age(1, 1))
    validation = offline.visit(2, 4, age(1, 1))
    assert validation["frozen_plan"]["session"] == prior["batch"]["session"]
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    _, slots, progress, done = _pending_poll(offline, monkeypatch, run, 1)
    slots["4"] = dict(slots["1"])
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    # Both histories include the older development. Slot 4 cannot use the
    # development of its own run as the frozen rule.
    path = offline.store / (prior if shared else current)["batch"]["session"] / bridge.NAME

    def tick():
        return a.poll(
            run.sha, research=True, completed=done, progress=progress if with_progress else None
        )["runs"]

    done.add(run.id)
    assert tick()[run.id]["4"][0]["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert not tick() and done == {run.id} and not progress
    path.unlink()
    for _ in range(2):
        result = tick()[run.id]
        assert result["1"][0]["economics_study"]["status"] == "UNAVAILABLE"
        assert result["4"][0]["economics_study"]["status"] == (
            "UNAVAILABLE" if shared else "OFFLINE_VERIFIED"
        )
        assert not done and not path.exists()
        if with_progress:
            assert "1" not in progress[run.id] and ("4" in progress[run.id]) == (not shared)


def test_original_inputs_include_forward_ancestors(tmp_path, monkeypatch):
    from src.experiments import scheduled_learning_continuation_v1 as follow
    from tests.ops.test_scheduled_learning_continuation_v1 import event

    first, _ = event(monkeypatch, tmp_path.resolve(), 0, 0.01)
    second, plan = event(monkeypatch, tmp_path.resolve(), 1, -0.01)
    with bridge.original_inputs("CHANGED") as files:
        assert follow.forward_test(second) == plan
    expected = set()
    for work in (first, second):
        expected.add(work.parent / "admitted.json")
        expected.update(
            work / "core" / name for name in ("observation.json", "intake.json", "forward.json")
        )
        expected.add(next((work / "core").glob("*/canonical_experiment_memory_record_v1.json")))
    assert files.keys() == expected
    original = first / "core/forward.json"
    with pytest.raises(ValueError, match="CHANGED"):
        with bridge.original_inputs("CHANGED"):
            follow.forward_test(second)
            original.write_bytes(original.read_bytes())
    with pytest.raises(ValueError, match="CHANGED"):
        bridge.check_snapshot(files, "CHANGED")


@pytest.mark.parametrize("stage", ["completion", "skip"])
@pytest.mark.parametrize("history", [False, True])
@pytest.mark.parametrize("change", ["loss", "rewrite", "replacement"])
def test_original_change_blocks_confirmation_and_reuse(
    offline, monkeypatch, stage, history, change
):
    from src.experiments.scheduled_learning_continuation_v1 import original_source

    prior = offline.visit(1, 1, age(1, 1))
    current = offline.visit(2, 1, age(1, 1))
    run = Run(2, "a" * 40, current["batch"]["created"], 1)
    _, slots, _, done = _pending_poll(offline, monkeypatch, run, 1)
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
    selected = (prior if history else current)["batch"]["session"]
    source = offline.store / selected / "research/chain.json"
    source.parent.mkdir()
    source.write_bytes(b"original")
    batch = bridge._batch

    def replay(store, origin, slot, *args):
        if origin.session(slot) == selected:
            original_source(source).read_bytes()
        return batch(store, origin, slot, *args)

    def interrupt():
        if change == "loss":
            source.unlink()
        elif change == "rewrite":
            source.write_bytes(b"modified")
        else:
            copy = source.with_suffix(".copy")
            copy.write_bytes(source.read_bytes())
            copy.replace(source)

    class Progress(dict):
        def pop(self, key):
            result = super().pop(key)
            if stage == "completion":
                interrupt()
            return result

    monkeypatch.setattr(bridge, "_batch", replay)
    progress = Progress()

    def tick():
        return a.poll(run.sha, research=True, completed=done, progress=progress)["runs"]

    if stage == "skip":
        assert tick()[run.id]["1"][0]["economics_study"]["status"] == "OFFLINE_VERIFIED"
        assert not tick() and done == {run.id}
        interrupt()
    assert tick()[run.id]["1"][0]["economics_study"]["status"] == "UNAVAILABLE"
    assert not done and source.exists() == (change != "loss")


def test_interrupted_retry_publication_can_resume_but_deleted_proof_cannot(tmp_path, monkeypatch):
    store = tmp_path / "scheduled-learning-v1"
    store.mkdir()
    run = Run(1, "a" * 40, 100, 2)
    session = run.session(2)
    monkeypatch.setattr(bridge.b, "STORE", tmp_path / "scheduled-slot-economics-v1")
    key = bridge.b.digest(bridge._identity(run, 2))
    source = bridge.b.STORE / session / (key + ".json")
    source.parent.mkdir(parents=True)
    source.write_text(
        json.dumps(dict(first_attempt_seen=2, key=key, content_digest="abc", known_at_unix=101))
    )
    record = dict(batch=dict(slot=2, attempt=1, b_projection="abc"))
    pin = bridge._retry_path(store, session)
    verified = bridge.file_snapshot([source])

    def attest():
        return bridge._retry_evidence(store, run, record, verified=verified)

    def interrupt(*args, **kwargs):
        raise OSError("interrupted publication")

    with monkeypatch.context() as mp:
        mp.setattr(bridge.os, "link", interrupt)
        with pytest.raises(OSError, match="interrupted publication"):
            attest()
    assert not pin.parent.exists()
    assert attest() == run
    before = bridge.file_snapshot([pin])
    assert attest() == run and bridge.file_snapshot([pin]) == before
    pin.unlink()
    with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
        attest()
    assert not pin.exists()


def test_retry_publication_checks_sources_and_never_replaces_a_competing_directory(
    tmp_path, monkeypatch
):
    from src.meta.learning_loop import evidence_output_v1 as evidence

    store = tmp_path / "scheduled-learning-v1"
    store.mkdir()
    source = tmp_path / "receipt.json"
    source.write_bytes(b"original")
    pin = bridge._retry_path(store, "scheduled-1-s2")
    verified = bridge.file_snapshot([source])
    source.write_bytes(b"changed")
    with pytest.raises(ValueError, match="STUDY_RECEIPT_CHANGED"):
        bridge._publish_retry(pin, {}, verified)
    assert not list(store.iterdir())

    rename = evidence._rename_exclusive

    def race(parent, staging, destination):
        assert not pin.parent.exists() and bridge._read(store / staging / pin.name) == {}
        pin.parent.mkdir()
        rename(parent, staging, destination)

    monkeypatch.setattr(evidence, "_rename_exclusive", race)
    with pytest.raises(ValueError, match="Evidence publication refused"):
        bridge._publish_retry(pin, {}, bridge.file_snapshot([source]))
    assert list(store.iterdir()) == [pin.parent] and not list(pin.parent.iterdir())
