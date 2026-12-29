"""Two generations. Only synthetic pages and existing offline research owners."""

import subprocess
from copy import deepcopy
from hashlib import sha256

import pytest

from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
from src.learning import stunde_null_master_v1 as master
from tests.learning import test_stunde_null_candidate_v1 as first
from tests.learning import test_stunde_null_candidate_return_v1 as second
from tests.learning import test_stunde_null_meta_a_v1 as meta
from tests.ops import test_scheduled_offline_research_v1 as daily
from tests.ops.test_scheduled_research_decision_v1 import case as case

j = master.journal
seal = master.sealed
dg = master.digest_v1
ns = master.candidate._ns
NS = master.replies.NS
H = dg("mandate")
CREATED = "2026-08-14T16:24:30Z"


def github(rid, sha, when, title=j.FIVE_SLOT_TITLE):
    return dict(
        repository=dict(full_name=j.PROJECT),
        head_repository=dict(full_name=j.PROJECT),
        path=j.WORKFLOW,
        workflow_id=j.WORKFLOW_ID,
        event="schedule",
        head_branch="main",
        head_sha=sha,
        status="completed",
        conclusion="success",
        run_attempt=1,
        id=rid,
        created_at=when,
        display_title=title,
    )


def test_two_utc_days_preserve_blockers_and_consume_history(tmp_path, monkeypatch):
    monkeypatch.setattr(daily.market, "read_page", daily.synthetic_public_page)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    previous = prior = prior_id = None
    kind = "TEST_ONLY_SYNTHETIC"
    for rid, when in [(101, "2026-08-02T16:25:00Z"), (102, "2026-08-03T16:26:00Z")]:
        data = tmp_path / f"day-{rid}"
        output = tmp_path / str(rid)
        daily.market.collect(data, run_id=str(rid), revision=revision, run_created_at=when)
        source, bars = daily.read_delivery(data, str(rid), revision)
        result = daily.run_research(
            bars, source, output, evidence_class=kind, previous=previous, previous_run=prior_id
        )
        ref = dict(
            github=github(rid, revision, when, "Scheduled independent offline research"),
            revision=revision,
            previous=prior,
            result=dg(result),
            source_class=kind,
        )

        def verify(row):
            env = seal(row)
            return master.previous_day(
                data, output, evidence=env, trusted=env["sha256"], previous=previous
            )["body"]

        receipt = verify(ref)
        assert not receipt["master_cycle_verified"] and not receipt["productive_apply_authorized"]
        assert receipt["last_close_ns"] - receipt["first_close_ns"] == 1439 * 60 * NS
        assert receipt["evaluation"]["economic_status"] == "BLOCKED"
        assert receipt["meta"]["status"] == "REPLAYED"
        assert receipt["gvef"]["full_system_accepted"] is False
        assert receipt["gvef"]["scope"] == "EXPLICIT_REPLAY_CONTRACTS_ONLY"
        assert len(receipt["experiments"]) == 3
        with pytest.raises(ValueError, match="MASTER_GVEF"):
            master._evaluation(output, result, list(reversed(receipt["experiments"])))
        assert all(
            r["loop"] == "LOOP_INCOMPLETE"
            and r["robustness"] == "BLOCKED"
            and not r["gap_recorded"]
            for r in receipt["experiments"]
        )
        # A foreign search cannot inherit the original record as an effective proposal.
        forged = deepcopy(result)
        forged["feedback"]["next_search_record"]["input_lineage"]["meta_learning_identity"] = H
        with pytest.raises(ValueError, match="MASTER_META_CONSUMER"):
            master._memory(output, forged, deepcopy(receipt["experiments"]))
        if prior:
            assert receipt["prior"] == experiments
            assert receipt["first_close_ns"] == end + 60 * NS
            with pytest.raises(ValueError, match="PREVIOUS"):
                verify(dict(ref, previous=dict(prior, result=dg("foreign"))))
        else:
            assert receipt["prior"] == []
        for change in (
            dict(result=dg("different")),
            dict(source_class="DECLARED_OFFLINE_DATA"),
            dict(github=dict(ref["github"], display_title=j.FIVE_SLOT_TITLE)),
        ):
            with pytest.raises(ValueError, match="MASTER_DAY"):
                verify(dict(ref, **change))
        experiments = [r["experiment"] for r in receipt["experiments"]]
        end = receipt["last_close_ns"]
        previous, prior_id = output, str(rid)
        prior = dict(result=ref["result"], run=prior_id)


def event(slot=1):
    run = j.Run(5, first.RUN.sha, ns(CREATED) // NS, 1)
    item = github(run.id, run.sha, CREATED)
    due = run.created - 90
    calendar = seal(
        dict(
            baseline=H,
            mandate=H,
            issued=due - 100,
            until=due + 86400,
            slots=[1, 2, 4, 5],
            terms=[
                dict(
                    id=H,
                    mode="schedule",
                    manual_id=None,
                    revision=run.sha,
                    duty="REQUIRED",
                    due=due,
                )
            ],
        )
    )
    source = dict(term=H, revision=run.sha, run=run.id, created=run.created, attempt=1)
    receipt = dict(
        run=run.id,
        attempt=1,
        slot=slot,
        role=j.ROLES[slot],
        session=run.session(slot),
        identity=run.identity(),
        state="RETURNED",
        evidence=H,
        known_ns=(run.created + 1) * NS,
        last_ns=(run.created + 7201) * NS,
    )
    observations = seal(
        dict(
            calendar=calendar["sha256"],
            as_of=ns("2026-08-16T01:02:00Z") // NS,
            sources=[source],
            receipts=[receipt],
        )
    )
    return dict(
        listed=item,
        fetched=deepcopy(item),
        term=H,
        calendar=calendar,
        observations=observations,
        slots_paused=False,
        learning_paused=False,
        veto=False,
    )


def pins(data):
    proof = seal(data)
    return dict(
        evidence=proof, trusted=proof["sha256"], baseline=H, calendar_pin=data["calendar"]["sha256"]
    )


@pytest.mark.parametrize("key", ["slots_paused", "learning_paused", "veto"])
@pytest.mark.parametrize("value", [None, True, 0])
def test_stop_first(key, value):
    data = event()
    data[key] = value
    data["calendar"] = None
    with pytest.raises(ValueError, match="STOP"):
        master.schedule(
            evidence=seal(data), trusted=seal(data)["sha256"], baseline=H, calendar_pin=H
        )


@pytest.mark.parametrize(
    "change",
    [
        dict(run_attempt=2),
        dict(head_sha="0" * 40),
        dict(event="workflow_dispatch"),
        dict(id=6),
        dict(display_title="Scheduled independent offline research"),
        dict(conclusion="cancelled"),
        dict(created_at="2026-08-14T16:22:59Z"),
        dict(created_at="2026-08-15T16:24:30Z"),
    ],
)
def test_no_foreign_event_or_replay(change):
    data = event()
    data["fetched"].update(change)
    with pytest.raises(ValueError):
        master.schedule(**pins(data))


def test_deadline_is_not_session_or_research_clock():
    data = event()
    obs = data["observations"]["body"]
    obs["receipts"][0]["known_ns"] = ns(CREATED) + 3600 * NS
    data["observations"] = seal(obs)
    _, delivery = master.schedule(**pins(data))
    assert [r["status"] for r in delivery["body"]["rows"]] == [
        "LATE_FIRST_OBSERVATION",
        "MISSING_RECEIPT",
        "TOPOLOGY_ONLY",
        "MISSING_RECEIPT",
        "MISSING_RECEIPT",
    ]


def link(case, tmp_path, mp, slot):
    data = event(slot)
    run, delivery = master.schedule(**pins(data))
    # Bind the original 09a qualification fixture to this run's real 01a/01b receipts.
    mp.setattr(first, "RUN", run)
    (_, old, packet, chain), req = first.build(case, tmp_path, mp, slot)
    work = tmp_path.resolve() / "scheduled/research"
    b = packet["binding"]
    b.update(
        measurement=dict(decision_at="2026-08-14T17:00:00Z"),
        observed_at="2026-08-14T19:00:00Z",
        known_at="2026-08-14T19:00:15Z",
    )
    chain["source"]["admission"] = dg(packet)
    publish_v1(work.parent / "admitted.json", packet)
    publish_v1(work / "chain.json", chain)
    for name in ("completion-clock.json", "market/source.json"):
        publish_v1(work / name, master.read_v1(old / name))
    parent = next(r for r in delivery["body"]["rows"] if r["slot"] == slot)
    q = dict(
        obligation=parent["obligation"],
        kind="RESEARCH",
        origin=chain["learning_digest"],
        session=b["session"],
        native=b["native"],
        selection=b["initial_selection"],
        ttl_s=None,
        start_ns=ns(b["measurement"]["decision_at"]),
        end_ns=ns(b["observed_at"]),
        known_ns=ns(b["known_at"]),
    )
    trace = first.initial.sequence(q)
    for t in trace:
        t["known_ns"] += q["known_ns"] - 510 * NS
    trace[0]["proof"] = sha256((work.parent / "admitted.json").read_bytes()).hexdigest()
    trace[-1].update(
        known_ns=ns("2026-08-16T01:01:00Z"),
        proof=sha256((work / "chain.json").read_bytes()).hexdigest(),
    )
    data["questions"] = seal(dict(delivery=delivery["sha256"], questions=[q]))
    data["answers"] = seal(dict(plan=data["questions"]["sha256"], answers=trace))
    answers = first.initial.view(delivery, [q], trace)
    mp.setattr(meta, "RUN", run)
    bundle = meta.bundle()["body"]
    shared = bundle["shared"]["body"]
    shared["question"]["scope"].update(
        native=b["native"], instrument=b["instrument"], session="slot3-public-scheduled-5"
    )
    shared.update(known_ns=ns(CREATED) + 2 * NS, cutoff_ns=ns(CREATED) + 3 * NS)
    bundle["shared"] = seal(shared)
    roles = [dict(r["body"], case=bundle["shared"]["sha256"]) for r in bundle["views"]]
    bundle["views"] = list(map(seal, roles))
    data["bundle"] = seal(bundle)
    study = req["study"]["body"]
    study["parent"]["roles"] = roles
    req["study"] = seal(study)
    req["instruction"]["chain"] = dg(chain)
    req["trusted"] = dg(req["instruction"])
    req["answers"] = answers
    p = req["preflight"]["body"]
    p.update(
        question=master.replies.question_id(q),
        instruction=req["trusted"],
        study=req["study"]["sha256"],
        answers=answers["sha256"],
    )
    req["preflight"] = seal(p)
    req["preflight_pin"] = req["preflight"]["sha256"]
    return (run, work, packet, chain), req, data


def inspect(args, req, data, prefix):
    return master.next_window(
        *args[1:], req, **pins(data), bundle_pin=data["bundle"]["sha256"], prefix=prefix
    )["body"]


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_single_contract_transition_to_first_original_minute(case, tmp_path, monkeypatch, slot):
    args, req, data = link(case, tmp_path, monkeypatch, slot)
    receipt = inspect(args, req, data, [])
    assert receipt["duty"]["slot"] == slot and receipt["session_seconds"] == 7200
    assert receipt["window"] == dict(
        status="MISSING_FIRST_RECEIPT", register_before_ns=ns(first.FIRST) - 60 * NS
    )
    base = args[1] / "candidate-shadow"
    assert not base.exists()
    registered = first.deliver(args, req)
    req["prior_plan"] = registered["plan"]
    f = args, req, registered["registration"], base, master.read_v1(base / "plan.json")
    assert inspect(args, req, data, [])["window"]["status"] == "WAIT_CLOSE"
    minute = second.sample(f, 0, monkeypatch)
    assert inspect(args, req, data, [])["window"]["status"] == "ORIGINAL_MINUTE_DUE"
    ack = second.send(f, [], minute)
    expected = inspect(args, req, data, ack["prefix"])
    assert expected["window"]["close_ns"] == ns(first.FIRST) + 60 * NS
    assert expected["window"]["evaluate_ns"] == ns(first.FIRST) + 60 * 60 * NS
    assert not expected["master_cycle_verified"]
    assert inspect(args, req, data, ack["prefix"]) == expected
    with pytest.raises(ValueError, match="PREFIX"):
        inspect(args, req, data, [])
    monkeypatch.setattr(master.shadow, "_clock", lambda: "2026-08-16T01:07:00Z")
    assert inspect(args, req, data, ack["prefix"])["window"]["status"] == "EXPIRED"
    assert not (base / "expired.json").exists()


def test_registration_boundary_and_wrong_question(case, tmp_path, monkeypatch):
    args, req, data = link(case, tmp_path, monkeypatch, 1)
    monkeypatch.setattr(master.shadow, "_clock", lambda: "2026-08-16T01:04:00Z")
    assert inspect(args, req, data, [])["window"]["status"] == "EXPIRED"
    data["answers"] = seal(dict(data["answers"]["body"], answers=[]))
    with pytest.raises(ValueError, match="01B"):
        inspect(args, req, data, [])


def test_tape_requires_confirmation_settlement_and_archive(case, tmp_path, monkeypatch):
    args, req, data = link(case, tmp_path, monkeypatch, 4)
    registered = first.deliver(args, req)
    req["prior_plan"] = registered["plan"]
    base = args[1] / "candidate-shadow"
    f = args, req, registered["registration"], base, master.read_v1(base / "plan.json")
    prefix = []
    for i in range(f[4]["count"]):
        prefix = second.send(f, prefix, second.sample(f, i, monkeypatch))["prefix"]

    def check():
        return inspect(args, req, data, prefix)

    assert check()["window"]["status"] == "CONFIRM_TAPE"
    assert not (base / "tape.json").exists()
    assert second.send(f, prefix)["result"] is None
    packet = seal(check())
    assert packet["body"]["window"]["status"] == "WAIT_SETTLEMENT"
    with pytest.raises(ValueError, match="SETTLEMENT"):
        master.feedback(
            args[1], args[3], None, window=packet, window_pin=packet["sha256"], search_pin=H
        )
    monkeypatch.setattr(master.shadow, "_clock", lambda: "2026-08-16T02:05:00Z")
    packet = seal(check())
    assert packet["body"]["window"]["status"] == "VERIFY_09B"
    with pytest.raises(FileNotFoundError):
        master.feedback(
            args[1], args[3], None, window=packet, window_pin=packet["sha256"], search_pin=H
        )
    assert not (base / "ready.json").exists()


def test_role_from_another_study_cannot_substitute(case, tmp_path, monkeypatch):
    args, req, data = link(case, tmp_path, monkeypatch, 5)
    b = data["bundle"]["body"]
    other = seal(dict(b["shared"]["body"], receipt=dg("other")))
    b.update(shared=other, views=[seal(dict(r["body"], case=other["sha256"])) for r in b["views"]])
    data["bundle"] = seal(b)
    with pytest.raises(ValueError, match="ROLES"):
        inspect(args, req, data, [])


def test_current_workflow_issues_only_the_signal():
    # A change in the scheduler requires a fresh audit of the consuming generation.
    import yaml

    doc = yaml.safe_load((master.history.ROOT / j.WORKFLOW).read_text())
    assert doc.get("on", doc.get(True)) == {"schedule": [{"cron": "23 16 * * *"}]}
    assert doc["run-name"] == j.FIVE_SLOT_TITLE and doc["permissions"] == {}
    assert list(doc["jobs"]) == ["schedule"]
    (step,) = doc["jobs"]["schedule"]["steps"]
    assert "uses" not in step and "GITHUB_RUN_ID" in step["run"]
    assert (
        sha256(step["run"].encode()).hexdigest()
        == "eda6fca68c5684da31884a167892dea0a704789089282e35c80fc1bdff7fb8ea"
    )


def test_routes_do_not_share_an_answer():
    report = seal(
        dict(
            schema=master.VERSION,
            register=master.start.REGISTER,
            authority="NONE",
            master_cycle_verified=False,
            evidence={name: H for name in master.PURPOSES.values()},
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        master.project(b"", report, report_pin=report["sha256"])
