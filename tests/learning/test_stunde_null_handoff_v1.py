"""Future observations are synthetic. No network, scheduler, wall clock or service."""

from dataclasses import replace
import shutil

import pytest

from src.learning import stunde_null_handoff_v1 as h
from tests.learning import test_stunde_null_master_v1 as original
from tests.learning import test_stunde_null_meta_a_v1 as meta
from tests.learning.test_offline_ddo_research_cycle_v1 import offline_cycle as offline_cycle
from tests.ops.test_scheduled_research_decision_v1 import case as case
from tests.experiments.test_canonical_advanced_search_v1 import _request
from tests.ops import test_offline_trial_cycle_v1 as sample

FIRST = "2026-09-02T18:04:00Z"
SECOND = "2026-09-03T02:04:00Z"


def sensor(first, second, calls, trend="flat"):
    def observe(*, native, underlying, close):
        start = second if h._utc(close) >= h._utc(second) else first
        index = int((h._utc(close) - h._utc(start)) // h.MINUTE)
        calls.append((native, close))
        return sample.minute(
            dict(native=native, underlying=underlying, first_close=start),
            index,
            "moderate" if start == first and trend == "flat" else trend,
        )["responses"]

    return observe


@pytest.mark.parametrize("trend", ["flat", "strong"])
def test_qualified_to_measured_and_cold_readback(offline_cycle, monkeypatch, trend):
    root, _, _, key, _, _, profile = offline_cycle
    trial = h.trial
    learning = sample.follow_up.export_completed_offline_learning_evidence_v1(
        root, "first", plan_digest=key
    )
    search, provider = sample.inputs(learning, profile.instrument_id)
    args = (
        search,
        provider,
        learning,
        sample.POLICY,
        profile.protected_digest_baseline,
        "2026-09-02T18:01:00Z",
    )
    q = trial.qualify(root, *args, trusted=h.dg(trial.binding(*args)))
    assert q["decision"]["status"] == trial.AWAITING
    req = sample.next_search(search)
    # Separate replay through the historical owners, without the new handoff.
    baseline = root / "control"
    shutil.copytree(trial._root(root), trial._root(baseline))
    package = h.read_v1(trial._root(root) / "qualification.json")["chain"]
    identity = package["research_panel"]["trials"][package["primary"]]["supplemental"][
        "experiment_identity"
    ]
    monkeypatch.setattr(meta, "RUN", replace(meta.RUN, sha=identity["git_sha"]))
    b = meta.bundle()["body"]
    shared = b["shared"]["body"]
    native = profile.instrument_id.split(":")[-1].upper()
    shared["question"]["scope"].update(native=native, instrument=profile.instrument_id)
    b["shared"] = h.sealed(shared)
    b["views"] = [h.sealed(dict(v["body"], case=b["shared"]["sha256"])) for v in b["views"]]
    bundle = h.sealed(b)
    mandate = h.mandate(
        source=trial.SOURCE,
        parent=q["pin"],
        first_close=FIRST,
        second_close=SECOND,
        tolerance=0.01,
        search=req,
        slot=1,
        meta_at="2026-09-03T01:00:00Z",
        roles_pin=bundle["sha256"],
    )
    calls = []
    handoff = h.Handoff(
        mandate, mandate["sha256"], req, sensor(FIRST, SECOND, calls, trend), lambda: False
    )
    clock = [h._utc("2026-09-02T18:02:00Z")]
    monkeypatch.setattr(h.shadow, "_clock", lambda: h._z(clock[0]))

    def drive(ticket=handoff, wait=None):
        return h.isolated(root, ticket, run=meta.RUN, bundle=bundle, original=search, wait=wait)

    def advance(due):
        assert due > clock[0]
        clock[0] = due

    with pytest.raises(ValueError, match="VETO"):
        drive(replace(handoff, veto=lambda: True))
    assert drive()["status"] == "WAIT_CLOSE" and not calls
    assert (trial._root(root) / "meta-b/plan.json").is_file()
    result = drive(wait=advance)
    assert result["status"] == "MEASURED" and result["authority"] == "NONE"
    folder = trial._root(root) / "stunde-null-handoff"
    follow = h.read_v1(folder / "successor/candidate-shadow/plan.json")
    receipt = h.read_v1(folder / "measurement.json")
    assert result["measurement"] == receipt
    assert receipt["reference"]["parameters"] == follow["reference"]
    assert receipt["proposed"]["parameters"] == follow["parameters"] != follow["reference"]
    assert (receipt["reference"]["signals"] != receipt["proposed"]["signals"]) == (trend == "flat")
    assert (receipt["difference"] == 0) == (trend == "strong")
    assert len(set(calls)) == len(calls) == 480 and {r[0] for r in calls} == {native}
    trace = h.read(h.read_v1(folder / "lineage.json"), result["lineage"])["routes"]
    pair = h.read_v1(folder.parent / "meta-b/result.json")
    assert trace["FRAGE-R06"]["plan"] == trace["FRAGE-R07"]["source"]
    assert (
        trace["FRAGE-R07"]["answer"]
        == trace["FRAGE-R08"]["source"]
        == trace["REPO-7241-META-OPT"]["source"]
    )
    assert trace["REPO-7241-META-OPT"]["search"] == trace["FRAGE-Z02"]["source"]
    assert trace["FRAGE-Z02"]["result"] == trace["FG-26-OPT"]["source"] == h.dg(pair)
    assert pair["selected"] == result["variant"] == trace["FRAGE-Z02"]["selected"]
    assert trace["FG-26-OPT"]["measurement"] == h.dg(receipt)
    assert pair["priorities_changed_by_reply"] == (trend == "flat")
    assert bool(result["failure"]) == (trend == "flat")
    assert drive() == result and len(calls) == 480
    order = trial.instruction(
        baseline,
        dict(
            registered="2026-09-02T18:02:00Z",
            underlying="ETH-USDT",
            first_close=FIRST,
            tolerance=0.01,
        ),
        trusted_qualification=q["pin"],
    )
    plan = trial.dispatch(baseline, order, trusted=h.dg(order))
    frozen = h.meta_b.freeze(
        baseline, search, req, trusted_order=h.dg(order), meta_at="2026-09-03T01:00:00Z"
    )
    rows = [sample.minute(plan, i, "moderate" if trend == "flat" else trend) for i in range(240)]
    pins = list(map(h.dg, rows))
    answer = trial.supply(
        baseline, rows, trusted_order=h.dg(order), trusted_rows=pins, as_of="2026-09-02T22:04:00Z"
    )
    old = h.meta_b.compare(
        baseline, req, answer, trusted_plan=frozen, trusted_answer=h.dg(answer), trusted_rows=pins
    )
    assert pair == old
    for name in (
        "order.json",
        "qualification.json",
        "candidate-shadow/plan.json",
        "candidate-shadow/measurement.json",
        "candidate-shadow/ready.json",
        "meta-b/plan.json",
        "meta-b/result.json",
    ):
        assert (trial._root(baseline) / name).read_bytes() == (folder.parent / name).read_bytes()
    target = folder / "measurement.json"
    before = target.read_bytes()
    target.unlink()
    trial.store.save(target, dict(receipt, difference=1))
    with pytest.raises(ValueError):
        drive()
    assert h.read_v1(target)["difference"] == 1 and len(calls) == 480
    # Return only this synthetic output to its verified state for the final cold read.
    target.write_bytes(before)
    assert drive() == result and len(calls) == 480


def scheduled_case(case, tmp_path, mp, slot):
    args, req, data = original.link(case, tmp_path, mp, slot)
    proof = dict(**original.pins(data), bundle_pin=data["bundle"]["sha256"])
    search = _request(budget=1, created_at="2026-08-16T02:10:00Z")
    parent = h.schedule_parent(req, proof)
    first, second = original.first.FIRST, "2026-08-16T02:15:00Z"
    order = h.mandate(
        source="SCHEDULED_COPY",
        parent=parent,
        first_close=first,
        second_close=second,
        tolerance=req["instruction"]["tolerance"],
        search=search,
        slot=slot,
        roles_pin=proof["bundle_pin"],
    )
    calls = []
    clock = [h._utc(original.first.NOW)]
    mp.setattr(h.shadow, "_clock", lambda: h._z(clock[0]))
    ticket = dict(
        registration=req,
        proof=proof,
        handoff=h.Handoff(
            order, order["sha256"], search, sensor(first, second, calls), lambda: False
        ),
    )

    def tick():
        return h.scheduled(
            args[0], args[1].parent, lambda event: original.first.deliver(args, event), **ticket
        )

    return args, ticket, calls, clock, tick


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_schedule_register_and_deliver_once(case, tmp_path, monkeypatch, slot):
    args, _, calls, clock, tick = scheduled_case(case, tmp_path, monkeypatch, slot)
    assert tick()["status"] == "REGISTERED"
    assert tick()["status"] == "WAIT_CLOSE"
    assert not calls
    clock[0] = h._utc(original.first.FIRST)
    assert tick()["status"] == "RECEIVED"
    ack = args[1] / "stunde-null-handoff/A/0.json"
    previous = ack.read_bytes()
    ack.unlink()
    assert tick()["status"] == "WAIT_CLOSE" and ack.read_bytes() == previous
    clock[0] += 2 * h.MINUTE
    assert tick()["status"] == "EXPIRED"
    assert calls == [("TEST-USD-SWAP", original.first.FIRST)]
    assert not (args[1] / "candidate-shadow/ready.json").exists()


@pytest.mark.parametrize(
    "kind",
    [
        "parent",
        "overlap",
        "budget",
        "slot3",
        "veto",
        "foreign_role",
        "late",
        "missing",
        "clock",
        "attempt",
    ],
)
def test_block_before_registration(case, tmp_path, monkeypatch, kind):
    args, ticket, calls, clock, tick = scheduled_case(case, tmp_path, monkeypatch, 2)
    item = ticket["handoff"]
    body = dict(item.mandate["body"])
    if kind == "attempt":
        with pytest.raises(ValueError):
            h.scheduled(
                replace(args[0], attempt=2), args[1].parent, lambda _: pytest.fail(), **ticket
            )
        return
    if kind == "veto":
        item = replace(item, veto=lambda: None)
    if kind == "parent":
        body.update(parent=h.dg("other"))
    if kind == "foreign_role":
        body.update(roles=h.dg("other"))
    if kind == "overlap":
        body.update(second_close=body["first_close"])
    if kind == "clock":
        body.update(first_close="2026-08-16T01:05:01Z")
    if kind == "budget":
        item = replace(item, search=replace(item.search, budget=2))
        body.update(search=h.dg(h.answers.plain(item.search)))
    if kind == "slot3":
        body.update(slot=3)
    if kind == "missing":
        body.pop("roles")
    envelope = h.sealed(body)
    ticket["handoff"] = replace(item, mandate=envelope, trusted=envelope["sha256"])
    if kind == "late":
        clock[0] += h.MINUTE
        assert tick()["status"] == "EXPIRED"
    else:
        with pytest.raises((KeyError, ValueError)):
            tick()
    assert not calls and not (args[1] / "candidate-shadow").exists()


@pytest.mark.parametrize("kind", ["veto", "late", "revised", "ack", "intent", "new_mandate"])
def test_no_fabricated_minute(case, tmp_path, monkeypatch, kind):
    args, ticket, calls, clock, tick = scheduled_case(case, tmp_path, monkeypatch, 4)
    item = ticket["handoff"]
    assert tick()["status"] == "REGISTERED"
    clock[0] = h._utc(original.first.FIRST)
    folder = args[1] / "stunde-null-handoff"
    stop = [False]

    def observe(**kw):
        raw = item.observe(**kw)
        if kind == "veto":
            stop[0] = True
        if kind == "late":
            clock[0] += h.MINUTE
        return raw

    ticket["handoff"] = replace(item, observe=observe, veto=lambda: stop[0])
    if kind in ("late", "veto"):
        with pytest.raises(ValueError, match="LATE|VETO"):
            tick()
        assert not (args[1] / "candidate-shadow/observations").exists()
        return
    assert tick()["status"] == "RECEIVED"
    if kind == "new_mandate":
        other = h.sealed(dict(item.mandate["body"], second_close="2026-08-17T01:00:00Z"))
        ticket["handoff"] = replace(item, mandate=other, trusted=other["sha256"])
    else:
        path = folder / "A/0.json"
        if kind == "revised":
            path = next((args[1] / "candidate-shadow/observations").iterdir())
        if kind == "intent":
            path.unlink()
            path = folder / "A-intent/0.json"
        old = h.read_v1(path)
        path.unlink()
        h.trial.store.save(path, dict(old, unexpected=True))
    with pytest.raises(ValueError):
        tick()
    assert len(calls) == 1 and not (folder / "measurement.json").exists()


def test_original_intake_in_prepared_copy(case, tmp_path, monkeypatch):
    from scripts.ops import admit_scheduled_learning_v1 as admit

    args, ticket, calls, clock, _ = scheduled_case(case, tmp_path, monkeypatch, 2)
    run, work, packet, _ = args
    b = packet["binding"]
    row = dict(
        session=run.session(2),
        native=b["native"],
        instrument=b["instrument"],
        surface=admit.SURFACES[2],
        job_state="RETURNED",
        policy=admit.gate.TEST_SOURCE_EXCLUDED,
        status="CLOSED_EPISODES_FOR_REVIEW",
        episodes=[dict(review_key=b["review_key"])],
    )
    base = tmp_path.resolve() / "slots"
    store = tmp_path.resolve() / "learning"
    base.mkdir()
    target = store / row["session"] / b["review_key"]
    target.parent.mkdir(parents=True)
    work.parent.rename(target)
    (target / "ledger").mkdir()
    (target / "first-observed.json").write_text("{}")
    monkeypatch.setattr(admit, "BASE", base)
    monkeypatch.setattr(admit, "STORE", store)
    monkeypatch.setattr(admit, "_paper", lambda *_: None)
    events = []

    def consume(run, slot, row, item, root, prepared, *, research, lease, candidate):
        assert research and slot == 2 and root == target
        events.append(candidate)
        lease.close()
        ack = original.first.deliver((run, root / "research", *args[2:]), candidate)
        return dict(status="RESEARCH_VERIFIED", research_decision=dict(candidate_shadow=ack))

    monkeypatch.setattr(admit, "_consume", consume)

    def stop_after_one(due):
        if not calls:
            clock[0] = due

    result = admit.drive_offline_candidate(run, 2, row, ticket, wait=stop_after_one)
    assert result["research_decision"]["candidate_handoff"]["status"] == "RECEIVED", result
    assert (
        len(calls) == 1 and len(events) == 2 and not admit._finished("2", [result], research=True)
    )
    for path in (base, store):
        (path / "PAUSE").touch()
        with pytest.raises(ValueError, match="VETO"):
            admit.drive_offline_candidate(run, 2, row, ticket, wait=None)
        (path / "PAUSE").unlink()


def test_retry_after_staged_input_does_not_read_twice(case, tmp_path, monkeypatch):
    args, _, calls, clock, tick = scheduled_case(case, tmp_path, monkeypatch, 1)
    assert tick()["status"] == "REGISTERED"
    initial = args[1] / "stunde-null-handoff/first.json"
    initial.unlink()
    assert tick()["status"] == "REGISTERED"
    clock[0] = h._utc(original.first.FIRST)
    with monkeypatch.context() as mp:

        def interrupt(*args, **kwargs):
            raise RuntimeError("interrupt")

        mp.setattr(h.shadow, "record_minute", interrupt)
        with pytest.raises(RuntimeError, match="interrupt"):
            tick()
    assert tick()["status"] == "RECEIVED" and len(calls) == 1


def test_full_schedule_requires_native_archive(case, tmp_path, monkeypatch):
    args, _, calls, clock, tick = scheduled_case(case, tmp_path, monkeypatch, 5)
    assert tick()["status"] == "REGISTERED"
    for i in range(60):
        clock[0] = h._utc(original.first.FIRST) + i * h.MINUTE
        state = tick()
        assert state["minutes"] == i + 1
    assert state["status"] == "WAIT_SETTLEMENT"
    clock[0] += h.MINUTE
    with pytest.raises(ValueError, match="SHADOW_NATIVE_ARCHIVE"):
        tick()
    assert len(calls) == 60
    assert not (args[1] / "candidate-shadow/ready.json").exists()
    assert not (args[1] / "stunde-null-handoff/second.json").exists()


def test_only_the_six_routes_with_separate_evidence(monkeypatch):
    names = {
        "FRAGE-R06": "order",
        "FRAGE-R07": "measurement",
        "FRAGE-R08": "feedback",
        "REPO-7241-META-OPT": "meta",
        "FRAGE-Z02": "choice",
        "FG-26-OPT": "successor",
    }
    monkeypatch.setattr(
        h.master.start, "routes", lambda _: dict.fromkeys([*names, "SYSTEM-E32"], {})
    )
    proofs = {k: h.dg(k) for k in names.values()}

    def view(**change):
        body = dict(schema=h.VERSION, register=h.master.start.REGISTER, evidence=proofs, **h.LIMITS)
        report = h.sealed(dict(body, **change))
        return h.project(b"", report, report_pin=report["sha256"])

    rows = view()
    assert {k: v["purpose"] for k, v in rows.items() if v["check"]} == names
    assert rows["SYSTEM-E32"]["check"] is None
    with pytest.raises(ValueError, match="REPORT"):
        view(evidence=dict(proofs, choice=proofs["feedback"]))
    with pytest.raises(ValueError, match="REPORT"):
        view(productive_apply_authorized=True)
