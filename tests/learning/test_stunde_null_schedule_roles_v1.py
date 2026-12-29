"""Synthetic external archives. Real journal, distribution, four admissions and 01a."""

from dataclasses import replace
from types import SimpleNamespace
from copy import deepcopy
import json

import pandas as pd
import pytest

from src.learning import stunde_null_schedule_roles_v1 as roles
from tests.learning import test_stunde_null_schedule_cycle_v1 as old
from tests.learning.test_ddo_o4_n_bars_productive_chain_v1 import _decision, _o4_bar
from tests.ops.test_admit_scheduled_learning_v1 import case as case

cycle, lab, a = old.cycle, old.lab, old.intake
s = cycle.schedule
inputs = lab.regular.inputs
slots = (1, 4, 2, 5)


def archive(mp, slot, run, contract):
    sample = inputs.sample
    mp.setattr(
        inputs, "sample", lambda k: dict(sample(k), **contract, initial_selection=s.dg(["lane", k]))
    )
    if slot in (1, 4):
        mp.setattr(inputs, "REF", f"decision-{slot}")
        mp.setattr(
            inputs,
            "_decision",
            lambda **kw: _decision(**kw, record_id=inputs.REF, event_time_utc=inputs.START),
        )

        def snapshot():
            bars = []
            for hour in (17, 18):
                bar = _o4_bar(
                    open_iso=f"2026-09-01T{hour}:00:00Z",
                    close_iso=f"2026-09-01T{hour + 1}:00:00Z",
                    close_price=100 + hour,
                )
                ids = dict(
                    canonical_instrument_id=contract["instrument"],
                    venue_instrument_id=contract["native"],
                )
                bar.update(ids, session_id=run.session(slot), repository_sha=run.sha)
                bar["last_observation_identity"].update(ids)
                bars.append(bar)
            return dict(o4_bars=bars)

        mp.setattr(inputs, "_snapshot", snapshot)
        row = inputs.shadow_case(slot, mp)
        row["review_key"] = a.review._review_key(
            run, slot, row["decision_ref"], "MARK_LOG_RETURN", "O4:2:PT1H"
        )
        receipt = a._shadow_outcome_receipt(None)
        receipt["exact_content_digest"] = s.dg(["shadow", slot])
        records, decision, _ = a.shadow._original_records(None, None)
        _, _, measurement, _ = a.shadow._evaluate(
            receipt, records, trading_epoch=decision.trading_epoch
        )
        receipt["market_observation"]["measurement"] = measurement
        mp.setattr(lab.worker, "_read_shadow_outcome_receipt", lambda path: receipt)
        root = a._case_path(run, slot, row)
        if not (root / "outcome.json").exists():
            (root / "outcome.json").write_text("controlled")
            (root / "o4").mkdir()
            (root / "binding.json").write_text("controlled binding")
        return row
    mp.setattr(inputs, "REF", f"dec-paper-000{slot}")
    row = inputs.paper_case(slot, mp)
    item = row["episodes"][0]
    m = a.review.read_paper_episode_outcome_v1()
    m.update(
        authority="NONE",
        execution_environment="INTERNAL_SIMULATED_EXECUTION",
        archive_manifest_sha256="b" * 64,
        simulated_net_pnl=2.5,
        fees=0.5,
        funding_pnl=0,
        realized_pnl=3.0,
        slippage_already_reflected_in_fill_prices=0.1,
        outcome_digest=s.dg(["paper", slot]),
        episode_id="simulated-accounting:" + s.dg(slot),
    )
    item.update(
        episode=m["episode_id"], digest=m["outcome_digest"], closing_decision="close", known_at=None
    )

    def key(ref):
        return a.review._review_key(run, slot, ref, row["metric"], row["horizon"])

    item["review_key"] = key(item["episode"])
    later = "simulated-accounting:" + s.dg(["later", slot])
    # Input order and higher hypothetical outcome must not select the later episode.
    row["episodes"].insert(
        0,
        dict(
            item,
            episode=later,
            review_key=key(later),
            decision_at="2026-09-01T18:00:00Z",
            digest=s.dg(later),
        ),
    )
    row["open_successor_excluded"] = True
    return row


@pytest.fixture
def day(case, monkeypatch):
    mp = monkeypatch

    def fail(exc):
        raise exc

    mp.setattr(a.host, "reason", fail)
    args, clock, db, run = old.example(case, mp)
    initial = args["readers"]
    contract = lab.scheduled()[1]
    mp.setattr(inputs, "RUN", run)
    mp.setattr(inputs, "START", "2026-09-01T17:00:00Z")
    mp.setattr(inputs, "END", "2026-09-01T19:00:00Z")
    mp.setattr(a, "time", SimpleNamespace(time=lambda: a._stamp("2026-09-01T19:00:30Z")))
    mp.setattr(a.host, "clean_revision", lambda rev: None)
    mp.setattr(a, "github", initial.get)
    (a.BASE / "status.json").write_text(
        json.dumps(dict(state="POLL_OK", revision=run.sha, utc="2026-09-01T19:00:30Z"))
    )
    bundle = old.roles(mp, run, contract)["body"]
    shared = bundle["shared"]["body"]
    shared["question"]["scope"]["selection"] = s.dg("selection")
    shared["comparison"] = args["design"]["body"]["criteria"]["comparison"]
    shared["receipt"] = s.dg(
        dict(
            input=dict(question=shared["question"], known_ns=shared["known_ns"]),
            cutoff_ns=shared["cutoff_ns"],
        )
    )
    bundle["shared"] = s.sealed(shared)
    bundle["views"] = [
        s.sealed(dict(x["body"], case=bundle["shared"]["sha256"])) for x in bundle["views"]
    ]
    public = cycle.JournalEpisode(
        case / "public", {}, shared["plan"], shared["receipt"], object(), lab.no
    )
    mp.setattr(cycle.JournalEpisode, "public_bundle", lambda self, r: s.sealed(deepcopy(bundle)))
    tasks = {}
    missed = set()
    fault = {}
    originals = {}

    def accept(task):
        slot = task["body"]["view"]["slot"]
        assert (
            slot not in tasks and task["body"]["question"]["scope"]["native"] == contract["native"]
        )
        tasks[slot] = task
        return task["sha256"]

    def reply(task):
        slot = task["body"]["view"]["slot"]
        assert task == tasks[slot]
        if slot in missed:
            return None
        row = archive(mp, slot, run, contract)
        if slot in (2, 5):
            originals[slot] = {
                k: deepcopy(row[k])
                for k in ("episodes", "horizon", "metric", "open_successor_excluded", "status")
            }
        if slot in fault:
            fault[slot](row)
        out = s.sealed(dict(task=task["sha256"], row=row, authority="NONE"))
        return out, out["sha256"]

    mp.setattr(a.review, "_paper", lambda root, cfg, r, k, status: originals[k])
    group = roles.FiveRoles(public, accept, reply)
    args["readers"] = replace(initial, episode=group)
    clock[0] += pd.Timedelta(seconds=4)
    root = db.root / f"s4-roles/{run.id}"

    def arrive():
        first = cycle.run_cycle(**args)
        assert first["status"] == "WAIT_ROLES" and first["received"] == []
        assert sorted(tasks) == [1, 2, 4, 5] and db.plan(run)["state"] == "NOT_REQUESTED"
        assert len({v["body"]["view"]["case"] for v in tasks.values()}) == 1
        for k in slots:
            db.change(run, k, "QUEUED", "PREPARING")
            cfg = dict(
                session_id=run.session(k),
                lane=f"LANE_{k}",
                surface=a.SURFACES[k],
                authority="NONE",
                canonical_instrument_id=contract["instrument"],
                native_instrument_id=contract["native"],
                n5_source=dict(selection_digest=s.dg(["lane", k])),
            )
            with s.offline_copy(a.BASE, a.STORE):
                binding = roles.bind_task(tasks[k], run, k, dict(config=cfg), veto=lab.no)
            db.change(run, k, "PREPARING", "STARTING", binding=binding)
        clock[0] = pd.Timestamp("2026-09-01T19:00:01Z")
        for k in slots:
            db.change(
                run,
                k,
                "STARTING",
                "RETURNED",
                reason="SHADOW_BUNDLE_VERIFIED" if k in (1, 4) else "WINDOW_ENDED_OCCUPIED",
            )
        clock[0] = pd.Timestamp("2026-09-02T00:01Z")

    return SimpleNamespace(**locals())


def test_all_returns(day, monkeypatch):
    d = day
    d.arrive()
    d.missed.add(4)
    partial = cycle.run_cycle(**d.args)
    assert partial["pending"] == {4: "WAIT_EPISODE"} and partial["received"] == [1, 2, 5]
    assert not (d.root / "complete.json").exists()
    assert not list(a.STORE.rglob("chain.json"))
    d.missed.clear()
    evidence = []

    def research(row, **args):
        proof = args["proof"]["evidence"]["body"]
        evidence.append(proof["observations"]["body"]["receipts"])
        assert len(row["episodes"]) == 1 and row["episodes"][0] == d.originals[5]["episodes"][1]
        return dict(status="WAITING_FOR_EVALUATION")

    monkeypatch.setattr(s, "research", research)
    for _ in range(2):
        assert cycle.run_cycle(**d.args)["status"] == "WAITING_FOR_EVALUATION"
    assert evidence[0] == evidence[1] and [x["slot"] for x in evidence[0]] == list(slots)
    all_roles = s.read_v1(d.root / "complete.json")
    assert len({r["evidence"] for r in all_roles["returns"].values()}) == 4
    for k in slots:
        r = all_roles["returns"][str(k)]
        assert len(r["keys"]) == (1 if k in (1, 4) else 2)
        assert r["selected"] == r["keys"][0]
    assert len(list(a.STORE.rglob("admitted.json"))) == 4
    d.missed.add(2)
    with pytest.raises(ValueError, match="MISSING_ROLE_RETURN"):
        cycle.run_cycle(**d.args)


@pytest.mark.parametrize(
    "reason",
    [
        "instrument",
        "session",
        "late",
        "missing",
        "wrong_key",
        "veto",
        "downgrade",
        "corrupt",
        "foreign",
    ],
)
def test_blocked(day, reason):
    d = day
    d.arrive()
    if reason == "late":
        d.fault[1] = lambda row: row.update(decision_at=lab.CREATED)
    if reason == "instrument":
        d.fault[1] = lambda row: row.update(native="OTHER-USD-SWAP")
    if reason == "session":
        d.fault[1] = lambda row: row.update(session=d.run.session(4))
    if reason == "missing":
        d.fault[2] = lambda row: row["episodes"].pop()
    if reason == "wrong_key":
        d.fault[1] = lambda row: row.update(review_key=s.dg("other"))
    if reason == "veto":
        d.args["readers"] = replace(d.initial, episode=d.group, veto=lambda: None)
    if reason == "downgrade":
        d.args["readers"] = d.initial
    if reason == "corrupt":
        (d.root / "accepted-1.json").write_text("{}")
    if reason == "foreign":

        def reply(task):
            return d.reply(d.tasks[4])

        d.args["readers"] = replace(d.initial, episode=replace(d.group, reply=reply))
    from src.experiments.canonical_research_prepared_execution_v1 import ResearchRecoveryError

    with pytest.raises((ValueError, ResearchRecoveryError)):
        cycle.run_cycle(**d.args)
    assert not (d.root / "complete.json").exists() and not list(a.STORE.rglob("chain.json"))


def test_first_minute(day, monkeypatch):
    extended(day, monkeypatch, complete=False)


def extended(d, mp, *, complete):
    """Through the original native family and review. Only external sources are controlled."""
    import time
    from src.experiments import research_public_spread_return_v1 as public

    d.arrive()
    received = d.reply(d.tasks[5])[0]["body"]["row"]
    root = a._case_path(d.run, 5, received["episodes"][-1])
    mp.setattr(lab.regular, "prepare", lambda slot, mp: (received, root))
    run, row, work, _ = lab.setup(mp)
    assert run == d.run
    mp.setattr(
        lab.worker.scheduled,
        "inspect_code_provenance_v1",
        lambda path: lab.regular.CanonicalCodeProvenanceV1(run.sha, "CLEAN"),
    )

    def ticker(native, kind):
        time.sleep(0.004)
        return json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId=native,
                        instType=kind,
                        ts=str(time.time_ns() // 1_000_000),
                        bidPx="99",
                        askPx="99.01",
                    )
                ],
            )
        )

    mp.setattr(public, "_fetch_quote", ticker)
    original = s.bridge.shadow._clock

    def tick():
        path = work / "completion-clock.json"
        if path.is_file():
            d.clock[0] = max(
                d.clock[0], pd.Timestamp(s.read_v1(path)["end"]).ceil("min") + s.bridge.MINUTE
            )
        return original()

    mp.setattr(s.bridge.shadow, "_clock", tick)
    issued = []
    calls = []

    def review(back):
        doc = back["proof"]["evidence"]["body"]
        assert doc["role_returns"] == s.read_v1(d.root / "complete.json")
        assert len(doc["answers"]["body"]["answers"]) == 10
        assert {x["slot"] for x in doc["observations"]["body"]["receipts"]} == set(slots)
        if not issued:
            ticket = lab.approved(run, work, back, d.args, d.clock)
            reg = ticket["registration"]
            owner = ticket["handoff"]
            m = owner.mandate["body"]
            issued.append(
                (
                    dict(
                        study=reg["study"],
                        preflight=reg["preflight"],
                        preflight_pin=reg["preflight_pin"],
                        mandate=owner.mandate,
                        mandate_pin=owner.trusted,
                        search=owner.search,
                    ),
                    old.sensor(m["first_close"], m["second_close"], calls),
                )
            )
        return issued[0][0]

    def wait(due):
        if complete and len(calls) % 60 == 0:
            print("minute", len(calls), due, flush=True)
        if complete or not calls:
            d.clock[0] = due

    d.args["readers"] = replace(
        d.args["readers"], wait=wait, review=review, observe=lambda **kw: issued[0][1](**kw)
    )
    result = cycle.run_cycle(**d.args)
    cohort = s.read_v1(d.root / "complete.json")
    assert s.read_v1(d.db.root / f"s4-cycles/{run.id}.json")["roles"] == s.dg(cohort)
    if complete:
        assert result["status"] == "MEASURED", result
        assert result["cycle"]["body"]["roles"] == s.dg(cohort)
        assert cycle.run_cycle(**d.args) == result and len(set(calls)) == len(calls) == 720
    else:
        assert result["status"] == "RECEIVED", result
        assert cycle.run_cycle(**d.args)["status"] == "WAIT_CLOSE"
        assert len(calls) == 1


def test_wait_for_consumer(day):
    d = day
    seen = []

    def receive(task):
        k = task["body"]["view"]["slot"]
        seen.append(k)
        if k == 2 and seen.count(k) == 1:
            return None
        return d.accept(task)

    d.args["readers"] = replace(d.initial, episode=replace(d.group, accept=receive))
    first = cycle.run_cycle(**d.args)
    assert first["pending"][2] == "WAIT_CONSUMER"
    d.clock[0] += pd.Timedelta(seconds=1)
    assert cycle.run_cycle(**d.args)["pending"] == dict.fromkeys(slots, "QUEUED")
    assert seen == [1, 4, 2, 5, 2]


def test_veto_between_consumers(day):
    d = day
    d.args["readers"] = replace(d.initial, episode=d.group, veto=lambda: bool(d.tasks))
    with pytest.raises(ValueError, match="VETO"):
        cycle.run_cycle(**d.args)
    assert list(d.tasks) == [1] and not list(d.root.glob("accepted-*.json"))


@pytest.mark.parametrize("file", ["bound-2.json", "accepted-4.json", "dispatch.json"])
def test_missing_parent(day, file):
    d = day
    d.arrive()
    (d.root / file).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        cycle.run_cycle(**d.args)
    assert not list(a.STORE.rglob("chain.json"))


def test_wrong_comparison(day):
    day.shared["comparison"] = s.dg("different")
    with pytest.raises(ValueError, match="PUBLIC_ROLE"):
        cycle.run_cycle(**day.args)
    assert not day.tasks


def test_frozen_market_reader(day):
    d = day
    requests = []
    design = d.args["design"]
    shared = d.bundle["shared"]["body"]
    bundle = s.sealed(d.bundle)
    evidence = s.sealed(dict(bundle=bundle, role_returns=dict(public=shared["receipt"])))
    proof = dict(evidence=evidence, trusted=evidence["sha256"], bundle_pin=bundle["sha256"])

    def sensor(**kw):
        requests.append(kw)

    observe = cycle._fixed_observer(design, design["sha256"], proof, sensor)
    for native, index in [("ETH-USD-SWAP", "ETH-USD"), ("SOL-USD-SWAP", "ETH-USD")]:
        with pytest.raises(ValueError, match="INSTRUMENT_CHANGE"):
            observe(native=native, underlying=index, close="2027-01-01T00:00:00Z")
    assert not requests
    for close in ["2027-01-01T00:00:00Z", "2027-03-01T00:00:00Z"]:
        observe(native="SOL-USD-SWAP", underlying="SOL-USD", close=close)
    assert len(requests) == 2
    changed = deepcopy(bundle["body"])
    changed["shared"]["body"]["question"]["scope"]["native"] = "ETH-USD-SWAP"
    changed["shared"] = s.sealed(changed["shared"]["body"])
    other = s.sealed(changed)
    data = s.sealed(dict(evidence["body"], bundle=other))
    with pytest.raises(ValueError, match="ORIGINAL_CHOICE"):
        cycle._fixed_observer(
            design,
            design["sha256"],
            dict(evidence=data, trusted=data["sha256"], bundle_pin=other["sha256"]),
            sensor,
        )
