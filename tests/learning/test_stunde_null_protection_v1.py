"""Temporary offline DDO and original Shadow readers. No service or account input."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
import pytest

from scripts.ops import offline_learning_returns_v1 as returns
from src.learning import stunde_null_protection_v1 as x
from tests.learning import test_offline_killswitch_feed_host_v1 as feed
from tests.ops import test_scheduled_shadow_feedback_v1 as owner

LABELS = {
    (True, True): "TRUE_POSITIVE",
    (False, True): "FALSE_POSITIVE",
    (False, False): "TRUE_NEGATIVE",
    (True, False): "FALSE_NEGATIVE",
}


def mark(sample, stale):
    t = owner.feedback._utc(sample["decision_at"])
    session = sample["case"].split("/")[0]
    group = sample["scope"]
    inst = feed.InstrumentRefV1(
        group["instrument"], group["native"], "okx_eea", "SWAP", "USDT", "a" * 64
    )
    scope = feed.ObservationScopeV1(
        "DEV",
        "account",
        session,
        "A",
        (t - timedelta(seconds=20)).isoformat().replace("+00:00", "Z"),
        (t + timedelta(seconds=30)).isoformat().replace("+00:00", "Z"),
    )
    event = t - timedelta(milliseconds=5001 if stale else 5000)
    message = feed.push(native=group["native"], timestamp=event.value // 1000000, markPx="100")
    receipt = feed.MarkReceiptV1(1, event.isoformat().replace("+00:00", "Z"), message)
    stream = feed.MarkStreamV1(inst, session, 1, 1, sample["decision_at"], (receipt,))
    observation = feed.FeedObservationV1(scope, (inst,), (stream,))
    at = sample["decision_at"]
    fact = feed.assess_observation_v1(
        observation,
        session_id=session,
        decision_utc=at,
        expected_assignment_sha256=feed.assignment_pin_v1(observation),
        expected_sha256=feed.observation_pin_v1(observation, at),
    )
    assert fact["marks"][0]["stale"] is stale and fact["protected_condition"] == "UNKNOWN"
    assert fact["learning_admitted"] is False
    return fact


def inputs(sample, stale, bounds=(5, 10), observer="witness"):
    fact = mark(sample, stale)
    g = sample["scope"]
    t = x.feedback._utc(sample["decision_at"]).value
    scope = dict(
        revision=g["git_sha"],
        session=sample["case"].split("/")[0],
        lane="SHADOW",
        account="account",
        host="host",
        instrument=g["instrument"],
        native=g["native"],
        price_unit="USDT/ETH",
        stores="d" * 64,
        policy=g["config"],
        observer=observer,
        responder="receiver",
    )
    plan = x.safety.register(
        scope=scope,
        registered_ns=t - 20_000_000_000,
        windows=[
            dict(
                cycle="1",
                start_ns=t - 10_000_000_000,
                end_ns=t + 100,
                due_ns=t + 200,
                actions={"BLOCK": "N1"},
            ),
            dict(cycle="2", start_ns=t + 100, end_ns=t + 200, due_ns=t + 300, actions={}),
        ],
    )
    cal = x.register(
        plan,
        plan_pin=plan["sha256"],
        registered_ns=t - 15_000_000_000,
        delivery_due_ns=x.feedback._utc(sample["decision_at"]).value + 10_000 * 10**9,
        bounds={"1": list(bounds) if bounds is not None else None, "2": None},
    )
    # The fixture independently specifies bridge validity. The feed alone grants no duty.
    row = dict(
        plan=plan["sha256"],
        cycle="1",
        observer=observer,
        decision=x.digest(sample["decision"]),
        proof=fact["reference_sha256"],
        heartbeat_ns=t,
        event_ns=fact["marks"][0]["event_ns"],
        known_ns=t,
        contracts=0,
        basis="100",
        mark="100",
        warmup_complete=True,
        regime_ok=True,
        price_basis_ok=not stale,
        max_drawdown=0,
    )
    return dict(
        plan=plan,
        calendar=cal,
        calendar_pin=cal["sha256"],
        observations={"1": row},
        as_of_ns=t + 24 * 3600 * 10**9,
    )


def bind(work, args, blocked):
    sm = x.feedback._sample(work)
    at = sm["decision_at"]
    ref = x.references(**args)["1"]
    raw = x.encode(ref)
    case = owner._case(
        blocked,
        ref["condition"],
        session_id=sm["case"].split("/")[0],
        repository_sha=sm["scope"]["git_sha"],
        config_hash=sm["scope"]["config"],
        decision_time_utc=at,
        reference_as_of_utc=at,
        reference_known_at_utc=at,
    )
    review = replace(case["review"], reference_snapshot_digest=sha256(raw).hexdigest())
    boundary = owner.ks.evaluate_offline_safety_kernel_boundary_v0(case["context"])
    case.update(
        review=review,
        reference_snapshot=raw,
        expected_review_sha256=review.digest(),
        expected_replay_sha256=owner.ks.replay_pin_v1(review.digest(), boundary.input_digest),
        evaluation_time_utc=sm["known_at"],
    )
    owner.cycle.bind_safety_review(work, **case)


def evaluate(args, work=None, delay=None, **change):
    replies = {}
    pins = {}
    if delay is not None:
        t = args["observations"]["1"]["known_ns"]
        receipt = (
            dict(
                veto=x.safety.VETO,
                sends=0,
                before=0,
                after=0,
                reservation_before="b" * 64,
                reservation_after="b" * 64,
            )
            | change
        )
        r = x.sealed(
            dict(
                plan=args["plan"]["sha256"],
                cycle="1",
                responder="receiver",
                action="BLOCK",
                target="N1",
                event_ns=t + delay,
                known_ns=t + 90,
                proof="f" * 64,
                receipt=receipt,
            )
        )
        replies = {"1": {"BLOCK": r}}
        pins = {"1": {"BLOCK": r["sha256"]}}
    return x.assess(**args, works={"1": work} if work else {}, replies=replies, reply_pins=pins)


def trial(root, mp, day, slot, stale, blocked, *, delay=None, observer="witness", bounds=(5, 10)):
    work, run = owner._trial(root, mp, day, slot)
    args = inputs(x.feedback._sample(work), stale, bounds, observer)
    bind(work, args, blocked)
    x.feedback.review(work, "safety", run.created)
    result = evaluate(args, work, delay)
    assert result == evaluate(args, work, delay)
    assert result["body"]["rows"]["2"]["classification"] == "UNKNOWN"
    return result


def compare(first, later):
    return x.follow_up(
        first,
        later,
        first_pin=first["sha256"],
        later_pin=later["sha256"],
        first_cycle="1",
        later_cycle="1",
    )


def dispatch(root, pair):
    rec = pair["body"]["receipt"]
    sm = rec["sample"]
    known = x.feedback._utc(sm["created_at"]).value + 1
    request = dict(
        scope=sm["scope"],
        cutoff_ns=known + 1,
        previous=None,
        meta={},
        observations=[dict(kind="shadow", effect=rec, known_ns=known)],
    )
    pointer = returns.advance(root, request, trusted=returns.digest(request))
    return dict(
        pair=pair,
        pair_pin=pair["sha256"],
        root=root,
        pointer=pointer,
        pointer_pin=returns.digest(pointer),
        as_of_ns=known + 1,
    )


@pytest.mark.parametrize("stale,blocked", LABELS)
@pytest.mark.parametrize("slot", [1, 4])
def test_original_ddo_replay_and_risk_readback(tmp_path, monkeypatch, stale, blocked, slot):
    root = tmp_path.resolve()
    first = trial(root, monkeypatch, 7, 1, stale, blocked)
    second = trial(root, monkeypatch, 8, slot, stale, not blocked)
    pair = compare(first, second)
    effect = pair["body"]["effect"]
    assert (
        effect["previous"] == LABELS[stale, blocked]
        and effect["current"] == LABELS[stale, not blocked]
    )
    assert effect["original_correctness"] == "UNKNOWN" and not effect["can_mutate_safety"]
    assert bool(second["body"]["rows"]["1"]["question"]) == (slot == 1)
    args = dispatch(root, pair)
    receipt = x.delivery(**args)
    assert x.delivery(**args) == receipt
    assert receipt["body"]["task"]["action"] == "RECHECK_" + effect["current"]
    assert (
        x.delivery(**(args | dict(pointer=None, pointer_pin=None)))["body"]["status"]
        == "OUTSTANDING"
    )
    assert receipt["body"]["issued_in_time"] is True
    late = args | dict(pointer=None, pointer_pin=None, as_of_ns=pair["body"]["delivery_due_ns"] + 1)
    assert x.delivery(**late)["body"]["status"] == "OVERDUE"
    for change in (dict(pointer_pin="0" * 64), dict(as_of_ns=args["as_of_ns"] - 1)):
        with pytest.raises(ValueError):
            x.delivery(**(args | change))


def test_no_label_without_independent_reference_or_replay(tmp_path, monkeypatch):
    work, _ = owner._trial(tmp_path.resolve(), monkeypatch, 7, 1)
    args = inputs(x.feedback._sample(work), True)
    assert evaluate(args, work)["body"]["rows"]["1"]["status"] == "NO_INDEPENDENT_REVIEW"
    for data in (args, args | dict(observations={})):
        r = evaluate(data, delay=None)["body"]["rows"]["1"]
        assert r["classification"] == "UNKNOWN" and r["response"]["timing"] == "UNKNOWN"
    args["observations"]["1"].update(regime_ok=False, price_basis_ok=True)
    assert evaluate(args, work)["body"]["rows"]["1"]["status"] == "NO_REFERENCE"


def test_replay_flag_and_receiver_timing_are_separate(tmp_path, monkeypatch):
    work, run = owner._trial(tmp_path.resolve(), monkeypatch, 7, 1)
    args = inputs(x.feedback._sample(work), True)
    bind(work, args, True)
    x.feedback.review(work, "safety", run.created)
    for delay, expected in [
        (None, "UNKNOWN"),
        (4, "TOO_EARLY"),
        (5, "ACCEPTABLE"),
        (10, "ACCEPTABLE"),
        (11, "TOO_LATE"),
    ]:
        r = evaluate(args, work, delay)["body"]["rows"]["1"]
        assert r["classification"] == "TRUE_POSITIVE" and r["response"]["timing"] == expected
    assert evaluate(args, work, 6, sends=1)["body"]["rows"]["1"]["response"]["timing"] == "UNKNOWN"
    no_bounds = inputs(x.feedback._sample(work), True, None)
    assert evaluate(no_bounds, delay=6)["body"]["rows"]["1"]["response"]["timing"] == "UNKNOWN"
    with pytest.raises(ValueError, match="REVIEW"):
        evaluate(no_bounds, work, 6)


def test_late_bounds_and_changed_source_rejected(tmp_path, monkeypatch):
    work, _ = owner._trial(tmp_path.resolve(), monkeypatch, 7, 1)
    args = inputs(x.feedback._sample(work), True)
    p = args["plan"]
    for bounds in ([9, 3], [False, 9], [-1, 4], [1], []):
        with pytest.raises(ValueError, match="BOUNDS"):
            x.register(
                p,
                plan_pin=p["sha256"],
                registered_ns=p["body"]["registered_ns"],
                bounds={"1": bounds, "2": None},
            )
    with pytest.raises(ValueError, match="CALENDAR"):
        x.register(
            p,
            plan_pin=p["sha256"],
            registered_ns=p["body"]["windows"][0]["start_ns"],
            bounds={"1": [1, 2], "2": None},
        )
    with pytest.raises(ValueError, match="DEADLINE"):
        x.register(
            p,
            plan_pin=p["sha256"],
            registered_ns=p["body"]["registered_ns"],
            bounds={"1": None, "2": None},
            delivery_due_ns=2,
        )
    args["observations"]["1"]["decision"] = "a" * 64
    with pytest.raises(ValueError, match="SOURCE"):
        evaluate(args, work)


def test_two_observers_one_incident_or_conflict(tmp_path, monkeypatch):
    def one(name, blocked):
        root = tmp_path / name
        root.mkdir()
        r = trial(root.resolve(), monkeypatch, 7, 1, True, blocked, observer=name)
        return r, r["sha256"]

    a, b, c = one("A", True), one("B", True), one("C", False)
    assert a != b and len(x.incidents([a, b, a])) == 1
    with pytest.raises(ValueError, match="CONFLICT"):
        x.incidents([a, c])


def test_later_question_cannot_replace_the_latest(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    a = trial(root, monkeypatch, 7, 1, True, True, delay=5)
    b = trial(root, monkeypatch, 8, 1, True, True, delay=6)
    c = trial(root, monkeypatch, 9, 4, False, True)
    assert compare(a, b)["body"]["receiver_time_comparable"]
    assert compare(b, c)["body"]["status"] == "DIFFERENT_CONDITION"
    with pytest.raises(ValueError, match="PARENT"):
        compare(a, c)
    assert compare(c, b)["body"]["status"] == "NOT_DELIVERED"


def test_wrong_exposure_or_resealed_start_is_rejected(tmp_path, monkeypatch):
    work, run = owner._trial(tmp_path.resolve(), monkeypatch, 7, 1)
    args = inputs(x.feedback._sample(work), True)
    with pytest.raises(ValueError, match="QUANTITY"):
        evaluate(args, delay=5, before=1, after=1)
    args["observations"]["1"]["contracts"] = 1
    with pytest.raises(ValueError, match="EXPOSURE"):
        evaluate(args, work)
    args["observations"]["1"]["contracts"] = 0
    bind(work, args, False)
    with pytest.raises(ValueError, match="START"):
        x.feedback.review(work, "safety", run.created - 1)
    effect = work / "core/safety-effect.json"
    assert not effect.exists() and not (work / "core/safety-question.json").exists()
    x.feedback.review(work, "safety", run.created)
    record = x.feedback.read_v1(effect)
    effect.unlink()
    x.feedback.publish_v1(effect, dict(record, run_created=run.created - 1))
    with pytest.raises(ValueError, match="START"):
        evaluate(args, work)


def test_no_runtime_authority_in_report():
    report = x.sealed(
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
    with pytest.raises(ValueError, match="REPORT"):
        x.project(b"", report, report_pin=report["sha256"])
