"""Offline overlap test. Controlled archive readers, real A/B gates, ledgers and exports."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import json
import pytest
from scripts.ops import admit_scheduled_learning_v1 as a
from tests.ops.test_admit_slot_economics_v1 import (
    tmp_path as tmp_path,
    approved as approved,
    env as env,
    series as series,
    branch as branch,
    closed,
    hashes,
    run,
    b,
    GO,
    REV,
    utc,
    save,
    report,
    evidence,
    cli,
)
from tests.ops.test_admit_scheduled_learning_v1 import _decision, _snapshot, build_decision_event_v0

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def setup_downstream(s, mp, receipts, overlap=None):
    from tests.ops.test_scheduled_learning_research_v1 import (
        research,
        native_research_fixture,
        CanonicalCodeProvenanceV1,
    )
    from src.experiments import research_public_spread_return_v1 as public
    from datetime import datetime, timezone, timedelta
    from itertools import count

    tick = count()

    def now():
        return (
            (datetime(2026, 9, 3, tzinfo=timezone.utc) + timedelta(milliseconds=10 * next(tick)))
            .isoformat()
            .replace("+00:00", "Z")
        )

    def ticker(native, kind):
        if overlap is not None and not overlap.is_set():
            overlap.set()
        return json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId=native,
                        instType=kind,
                        ts=str(int(a._stamp(now()) * 1000)),
                        bidPx="99",
                        askPx="101" if native in wide else "99.01",
                    )
                ],
            )
        )

    wide = {report(s)[str(k)]["native"] for k in (1, 2)}
    mp.setattr(public, "_fetch_quote", ticker)
    mp.setattr(public, "_now", now)
    mp.setattr(research.scheduled, "now", now)
    mp.setattr(
        research.scheduled,
        "inspect_code_provenance_v1",
        lambda path: CanonicalCodeProvenanceV1(REV, "CLEAN"),
    )
    mp.setattr(research, "_venue", lambda base, run, native: dict(instId=native, instType="SWAP"))

    def market(work, venue, run):
        packet = a.read_v1(work.parent / "admitted.json")
        bars, _, _ = native_research_fixture(
            packet["binding"]["instrument"], packet["learning_evidence"]["content_hash"]
        )
        return bars, dict(known="2026-09-02T00:00:00Z")

    mp.setattr(research, "_dataset", market)
    lookup = {r["shadow_decision"]["session_id"]: r for r in receipts.values()}
    mp.setattr(
        research, "_read_shadow_outcome_receipt", lambda path: lookup[path.parent.parent.name]
    )
    for p in s.a.rglob("window.json"):
        (p.parent / "o4").mkdir(exist_ok=True)
        for name in ("binding.json", "outcome.json"):
            (p.parent / name).write_text("controlled archive")
    return wide


def downstream(s, mp, receipts, overlap=None):
    wide = setup_downstream(s, mp, receipts, overlap)
    results = a.poll(REV, research=True)["runs"][s.run.id]
    if "3" in results:
        # The isolated A/B fixture has no public Slot 3 features packet.
        (third,) = results.pop("3")
        expected = report(s)["3"]
        assert third == dict(
            expected, prior_observation=dict(status="UNAVAILABLE", reason="SOURCE_PENDING")
        )
        assert not third["learning_export"]
        assert not (s.a / "slot3-public-v1" / str(s.run.id) / "question.json").exists()
    chains = {}
    for path in s.a.rglob("chain.json"):
        if path.parent.name == "research":
            chain = a.read_v1(path)
            assert chain["status"] == "MECHANISM_PASS" and chain["follow_up_status"] == "MEASURED"
            assert (
                not chain["productive_apply_authorized"]
                and not chain["economic_acceptance_inferred"]
            )
            chains[path.parent.parent.name] = chain
    assert all(
        item["status"] == "RESEARCH_VERIFIED" for items in results.values() for item in items
    ), results
    for chain in chains.values():
        spread = chain["spread_return"]
        assert (
            chain["evaluation"]["economic_status"] == "BLOCKED" and len(chain["measurements"]) == 3
        )
        assert spread["disposition"] == (
            "REJECTED_REALITY_GAP" if spread["contract"]["native"] in wide else "WITHIN_THRESHOLD"
        )
    assert len(chains) == 6, results
    return results, chains


def archives(s, mp):
    original = b.source.verify_wallclock_evidence_bundle_v1

    def verify(**kw):
        result = original(**kw)
        result.selected_shadow_decision["decision_event_ref"] = "dec-chain-0001"
        return result

    mp.setattr(b.source, "verify_wallclock_evidence_bundle_v1", verify)
    for slot in (1, 4):
        folder = evidence(s, slot)
        ledger = folder / b.BRIDGE_CYCLE_LEDGER_FILENAME
        import hashlib

        pins = folder / "evidence_manifest.sha256"
        old = hashlib.sha256(ledger.read_bytes()).hexdigest()
        body = b.source._read(ledger)
        body["ddo_capture"]["record_ids"] = ["dec-chain-0001"]
        save(ledger, body)
        pins.write_text(
            pins.read_text().replace(old, hashlib.sha256(ledger.read_bytes()).hexdigest())
        )
    data = closed(s, mp)
    for root, episodes in data.items():
        # The synthetic episode reader has no archive writer. Seal its actual
        # input files so the projection can bind the same inventory on replay.
        manifest = root / "MANIFEST.sha256"
        manifest.write_text(
            "".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                for path in sorted(root.glob("*.json"))
            )
        )
        for key in list(episodes):
            m = episodes.pop(key)
            eid = "simulated-accounting:" + b.digest([root.name, key])
            m["observed_at_utc"] = m["observed_at_utc"].replace("+00:00", "Z")
            m["archive_manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
            m.update(episode_id=eid, source_tree_sha256="a" * 64)
            for f in m["fill_bindings"]:
                f["decision_id"] = "dec-chain-000" + f["decision_id"][-1]
                for field in ("decision_observed_at_utc", "fill_event_at_utc"):
                    f[field] = f[field].replace("+00:00", "Z")
                code = b.digest([root.name, f["decision_id"]])
                f.update(
                    decision_sha256=code,
                    decision_config_sha256="c" * 64,
                    trading_epoch="1",
                    cycle_id="cycle-" + code[:12],
                    decision_outcome="ENTER",
                )
                f["decision_evidence"]["cursor"] = dict(
                    instrument_id=m["instrument_id"],
                    venue_native_id=m["venue_native_id"],
                    entry_assessment_frame=dict(
                        components=dict(parent=dict(semantic_digest=code)),
                        digest=code,
                        market_context=dict(input_digest=code),
                    ),
                    parent=dict(
                        decision_id=f["decision_id"],
                        config_digest="c" * 64,
                        trading_epoch=1,
                        decision_outcome="ENTER",
                    ),
                )
            m["outcome_digest"] = b.digest(m)
            episodes[eid] = m
    mp.setattr(a.paper, "read_paper_episode_outcome_v1", a.review.read_paper_episode_outcome_v1)
    mp.setattr(
        a.paper,
        "parse_current_productive_sidestate_confirmation_cursor_v1",
        lambda c: SimpleNamespace(**c),
    )
    mp.setattr(
        a.paper, "read_current_core_entry_assessment_frame_v1", lambda c: dict(parent=c.parent)
    )
    # Replace public capture and external archive verification, not O4 evaluation.
    receipts = {}
    rows = report(s)
    for slot in (1, 4):
        r = rows[str(slot)]
        selected = dict(
            session_id=r["session"],
            repository_sha=REV,
            canonical_instrument_id=r["instrument"],
            venue_instrument_id=r["native"],
            decision_event_ref=r["decision_ref"],
            shadow_manifest_sha256=r["manifest_digest"],
            decision_semantic_digest=r["decision_digest"],
            decision_input_digest=r["input_digest"],
        )
        bars = _snapshot()["o4_bars"]
        for i, bar in enumerate(bars):
            start = a._stamp(r["measurement_start"]) + 3600 * i
            for obj in (bar, bar["last_observation_identity"]):
                obj.update(canonical_instrument_id=r["instrument"], venue_instrument_id=r["native"])
            bar.update(
                bar_open_time=start,
                bar_close_time=start + 3600,
                repository_sha=REV,
                session_id=r["session"],
            )
            bar["last_observation_identity"]["venue_event_time"] = start + 3600
        market = dict(
            request=dict(
                n_bars=2,
                horizon_start_time_utc=r["measurement_start"],
                o4_interval_id="PT1H",
                max_end_age_seconds=600,
            ),
            evaluated_at_utc=r["measurement_end"],
            measurement={},
            source_receipts=[dict(original_bar_json=json.dumps(bar)) for bar in bars],
        )
        receipts[evidence(s, slot)] = dict(
            shadow_decision=selected,
            market_observation=market,
            exact_content_digest=b.digest([selected, market]),
        )

    def records(path, selected):
        assert selected == receipts[path]["shadow_decision"]
        ref = selected["decision_event_ref"]
        record = build_decision_event_v0(
            _decision(
                record_id=ref,
                event_time_utc=s.decision,
                code_sha="a" * 64,
                config_hash="c" * 64,
                cycle_id="cycle-000001",
            )
        )
        return {ref: dict(record)}, SimpleNamespace(trading_epoch=1), False

    mp.setattr(a.shadow, "_original_records", records)
    mp.setattr(a, "_binding", lambda *args: (None, "a" * 64))
    mp.setattr(
        a,
        "capture_public_mark_window_v1",
        lambda **kw: dict(available_at_utc=rows["1"]["measurement_end"]),
    )
    mp.setattr(a, "_shadow_outcome_receipt", lambda args: receipts[args.evidence_root])
    mp.setattr(
        a.shadow, "reverify_shadow_outcome_receipt_v1", lambda **kw: receipts[kw["evidence_root"]]
    )
    for path, receipt in receipts.items():
        events, decision, _ = records(path, receipt["shadow_decision"])
        receipt["market_observation"]["measurement"] = a.shadow._evaluate(
            receipt, events, trading_epoch=1
        )[2]
        receipt["exact_content_digest"] = b.digest(receipt["market_observation"])
    return data, receipts


def setup_sources(branch, monkeypatch):
    s = branch
    for name, value in dict(
        BASE=s.folder, STORE=s.a, time=s.clock, github=cli.github, APPROVAL=GO
    ).items():
        monkeypatch.setattr(a, name, value)
    monkeypatch.setattr(
        b.host, "call_starter", lambda *args, **kw: pytest.fail("unexpected new start")
    )
    (s.a / "admitted.json").unlink()  # synthetic sentinel from the B-only fixture
    return archives(s, monkeypatch)


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_five_slot_studies_reopen_original_receipts(branch, monkeypatch):
    s = branch
    _, receipts = setup_sources(s, monkeypatch)
    s.clock.now = a._stamp(report(s)["1"]["measurement_end"]) + 30
    save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(s.clock.now)))
    original = hashes(s.folder)
    admitted = a.poll(REV)["runs"][s.run.id]
    assert admitted["3"][0]["learning_export"] is False
    sources = run(s)
    assert set(sources) == {"1", "2", "4", "5"}
    assert all(r["admitted"] for r in sources.values())
    with monkeypatch.context() as mp:
        results, _ = downstream(s, mp, receipts)
    assert set(results) == set(sources)
    for key, rows in results.items():
        slot = int(key)
        assert all(r["economics_study"]["status"] == "OFFLINE_VERIFIED" for r in rows)
        record = a.read_v1(s.a / s.run.session(slot) / "economics-study-v1.json")
        assert record["batch"]["b_projection"] == sources[key]["digest"]
        assert record["role"] == b.ROLES[slot] and record["authority"] == "NONE"
        assert record["action"] == "HOLD" and not record["productive_apply_authorized"]
    assert not any((root / s.run.session(3)).exists() for root in (s.a, b.STORE))
    assert hashes(s.folder) == original


def test_parallel(branch, monkeypatch):
    s = branch
    data, receipts = setup_sources(s, monkeypatch)
    early = s.clock.now
    mature = a._stamp(report(s)["1"]["measurement_end"]) + 30

    def at(t):
        s.clock.now = t
        save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(t)))

    def frozen():
        return hashes(s.folder), b.digest(list(data.values())), b.digest(list(receipts.values()))

    def poll():
        assert a.gate._scheduled_case.get() is None
        result = a.poll(REV, completed=set())["runs"][s.run.id]
        assert a.gate._scheduled_case.get() is None
        return result

    def snapshot():
        packets = {}
        for path in s.a.rglob("admitted.json"):
            packet = a.read_v1(path)
            binding = packet["binding"]
            key = binding["review_key"]
            assert key == path.parent.name and key not in packets
            assert binding["session"] == s.run.session(binding["slot"])
            assert binding["authority"] == packet["authority"] == "NONE"
            export = packet["learning_evidence"]
            acceptance = packet["optimization_admission"]
            assert acceptance["status"] == a.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
            assert acceptance["learning_evidence_digest"] == export["content_hash"]
            assert export["outcome_semantic_class"] == (
                "SHADOW_COUNTERFACTUAL"
                if binding["slot"] in (1, 4)
                else "PAPER_SIMULATED_POSITION_OUTCOME"
            )
            assert not a.gate.evaluate_self_learning_provenance_eligibility_v1(export).admitted
            packets[key] = packet
        return packets

    at(early)
    initial = frozen()
    first = poll()
    assert all(first[str(k)][0]["status"] == "O4_PENDING" for k in (1, 4)), first
    pending = snapshot()
    assert len(pending) == 4 and frozen() == initial
    at(mature)
    original = frozen()
    expected = poll()
    assert set(expected) == {"1", "2", "4", "5"}
    for slot, items in expected.items():
        assert len(items) == (1 if slot in ("1", "4") else 2)
        for item in items:
            assert item["status"] == "ADMITTED_OFFLINE_ONLY", (slot, item)
    reference = snapshot()
    assert len(reference) == 6 and frozen() == original and not b.STORE.exists()
    with monkeypatch.context() as mp:
        baseline = downstream(s, mp, receipts)
    s.a.rename(s.a.with_name("reference"))
    at(early)
    assert frozen() == initial
    assert all(r["status"] == "B_SOURCE_VERIFIED" for r in run(s, False).values())
    assert poll() == first and snapshot() == pending and frozen() == initial
    at(mature)
    assert frozen() == original
    waiting, release = Event(), Event()
    write = b.immutable_json_v1

    def backlog(path, receipt):
        assert a.gate._scheduled_case.get() is None
        if not waiting.is_set():
            waiting.set()
            if not release.wait(25):
                raise TimeoutError("A stalled")
        return write(path, receipt)

    with monkeypatch.context() as mp, ThreadPoolExecutor(max_workers=2) as pool:
        mp.setattr(b, "immutable_json_v1", backlog)
        task = pool.submit(run, s)
        try:
            assert waiting.wait(10)
            assert pool.submit(poll).result(timeout=12) == expected
            assert not task.done() and snapshot() == reference
        finally:
            release.set()
        result = task.result(timeout=12)
    assert len(result) == 4 and all(r["admitted"] for r in result.values()), result
    for slot, r in result.items():
        path = b.STORE / s.run.session(int(slot)) / (r["key"] + ".json")
        packet = b.source._read(path)["packet"]
        source = packet["source"]
        cases = [p["binding"] for p in reference.values() if p["binding"]["slot"] == int(slot)]
        assert all(
            c["instrument"] == packet["instrument"]
            and c["initial_selection"] == packet["initial_selection"]
            and c["native"] == packet["native"]
            for c in cases
        )
        assert r["key"] not in reference and packet["authority"] == "NONE"
        if slot in ("1", "4"):
            assert source["outcome"] is None and source["first_decision"] == cases[0]["decision"]
            assert source["manifest"] == cases[0]["measurement"]["manifest_digest"]
        else:
            assert {e["source_digest"] for e in source["episodes"]} == {
                c["source_digest"] for c in cases
            }
            assert all(e["net"] == "0.95" and e["currency"] == "USDT" for e in source["episodes"])
    stable = hashes(b.STORE)
    assert run(s) == result and hashes(b.STORE) == stable
    assert poll() == expected and snapshot() == reference and frozen() == original
    overlap = Event()

    def retry():
        assert overlap.wait(90)
        return run(s)

    with monkeypatch.context() as mp, ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(retry)
        actual = downstream(s, mp, receipts, overlap)
        assert future.result(timeout=12) == result
    from copy import deepcopy
    from scripts.ops import scheduled_learning_economics_v1 as bridge

    assert actual == baseline
    for slot, cases in actual[0].items():
        study = cases[0]["economics_study"]
        assert study["status"] == "OFFLINE_VERIFIED", (slot, study)
        assert study["cases"] == len(cases)
        extra = a.read_v1(s.a / s.run.session(int(slot)) / "economics-study-v1.json")
        assert extra["batch"]["b_projection"] == result[slot]["digest"]
        packet = bridge._projection(s.run, int(slot))["packet"]
        for item in extra["batch"]["rows"]:
            work = s.a / item["case"] / "research"
            observation = a.read_v1(work / "core/observation.json")
            sample = bridge._sample(work)
            for field in (
                "slot",
                "session",
                "run",
                "surface",
                "instrument",
                "native",
                "initial_selection",
                "decision",
            ):
                altered = dict(
                    observation, binding=dict(observation["binding"], **{field: "unrelated"})
                )
                with pytest.raises(ValueError, match="STUDY_JOIN"):
                    bridge.study.observation(altered, sample, packet)

            wrong = deepcopy(packet)
            if slot in ("1", "4"):
                clock = wrong["source"]["observations"][0]["clock"]
                clock["mark_receive_ts_unix"] = clock["decision_cycle_ts_unix"] + 1
            else:
                episode = next(
                    e for e in wrong["source"]["episodes"] if e["source_digest"] == item["source"]
                )
                episode["funding_signed"] = "0.10"
            with pytest.raises(ValueError, match="STUDY_SHADOW|STUDY_PAPER"):
                bridge.study.observation(observation, sample, wrong)
        previous = (s.a / s.run.session(int(slot)) / bridge.NAME).read_bytes()
        replay = bridge.supplement(a.BASE, s.a, GO, s.run, int(slot), report(s)[slot], cases)
        assert (
            replay == study
            and previous == (s.a / s.run.session(int(slot)) / bridge.NAME).read_bytes()
        )
        assert ("models" in extra) == (slot in ("1", "2"))
        if slot in ("4", "5"):
            assert extra["frozen_plan"] is None
        for row in extra["batch"]["rows"]:
            if slot in ("1", "4"):
                assert row["label"]["age_seconds"] == pytest.approx(0.2)
            else:
                assert row["label"]["net"] == "0.95"
                assert row["label"]["funding_signed"] == "-0.10"
                assert row["label"]["costs"]["status"] == "UNAVAILABLE"
    with monkeypatch.context() as mp:
        collect = b._collect

        def inconsistent(*args):
            source = collect(*args)
            source["packet"]["native"] = "foreign-contract"
            source["content_digest"] = b.digest(source["packet"])
            return source

        mp.setattr(b, "_collect", inconsistent)
        with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
            bridge._projection(s.run, 1)
    assert set(actual[1]) == set(reference)
    assert frozen() == original and snapshot() == reference and hashes(b.STORE) == stable


@pytest.mark.parametrize("fault", ["pause", "approval", "foreign", "redirect", "interrupted"])
def test_b_failure_during_a_admission(branch, monkeypatch, fault):
    """Run B while A's scoped admission is active. No shared grant or extra review."""
    s = branch
    setup_sources(s, monkeypatch)
    s.clock.now = a._stamp(report(s)["1"]["measurement_end"]) + 30
    save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(s.clock.now)))
    before = hashes(s.folder)
    baseline = a.poll(REV)
    expected = {p.parent.name: a.read_v1(p) for p in s.a.rglob("admitted.json")}
    assert len(expected) == 6 and hashes(s.folder) == before
    s.a.rename(s.a.with_name("reference"))
    entered, finished = Event(), Event()
    validate = a.validate_canonical_optimization_universe_learning_input_v1

    class Abort(BaseException):
        pass

    write = b.immutable_json_v1

    def abort_after_write(path, receipt):
        write(path, receipt)
        raise Abort

    def probe():
        assert entered.wait(10)
        try:
            assert a.gate._scheduled_case.get() is None
            if fault == "pause":
                b.STORE.mkdir()
                (b.STORE / "PAUSE").touch()
                with pytest.raises(ValueError, match="B_PAUSED"):
                    run(s)
            elif fault == "approval":
                with monkeypatch.context() as mp:
                    mp.setattr(b, "APPROVAL", b.host.LocalApproval("unknown", "unknown"))
                    rejected = run(s)
                    assert len(rejected) == 4 and all(
                        v["status"] == "BLOCKED" for v in rejected.values()
                    )
            elif fault == "redirect":
                with monkeypatch.context() as mp:
                    mp.setattr(b, "STORE", s.a)
                    with pytest.raises(ValueError, match="B_PAUSED_OR_REDIRECTED"):
                        run(s)
            elif fault == "foreign":
                github = cli.github
                monkeypatch.setattr(
                    cli,
                    "github",
                    lambda path: s.data if path == f"actions/runs/{s.run.id + 1}" else github(path),
                )
                with pytest.raises(ValueError, match="WORKFLOW_RUN_ID_MISMATCH"):
                    b.inspect_series(s.run.id + 1, REV, publish=True)
            else:
                with monkeypatch.context() as mp:
                    mp.setattr(b, "immutable_json_v1", abort_after_write)
                    with pytest.raises(Abort):
                        run(s)
                (only,) = b.STORE.rglob("*.json")
                pinned = only.read_bytes()
                assert all(item["admitted"] for item in run(s).values())
                assert only.read_bytes() == pinned and len(list(b.STORE.rglob("*.json"))) == 4
            if fault != "interrupted":
                assert not list(b.STORE.rglob("*.json"))
            assert a.gate._scheduled_case.get() is None
        finally:
            finished.set()

    def while_admitting(request):
        case = a.gate._scheduled_case.get()
        assert case is not None
        entered.set()
        assert finished.wait(10) and a.gate._scheduled_case.get() is case
        return validate(request)

    monkeypatch.setattr(
        a, "validate_canonical_optimization_universe_learning_input_v1", while_admitting
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(probe)
        observed = a.poll(REV)
        future.result(timeout=12)
    assert observed == baseline and hashes(s.folder) == before
    assert {p.parent.name: a.read_v1(p) for p in s.a.rglob("admitted.json")} == expected


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_projection_binds_selection_and_optional_b_receipt(branch, monkeypatch):
    from scripts.ops import scheduled_learning_economics_v1 as economics

    s = branch
    setup_sources(s, monkeypatch)
    sources = run(s)
    generation = s.folder / "inputs" / str(s.run.id) / "generation.json"
    receipt = b.STORE / s.run.session(4) / (sources["4"]["key"] + ".json")
    with economics.original_inputs("CHANGED") as files:
        economics._projection(s.run, 4)
    assert generation in files and receipt in files
    assert any(p.name == "market-capture.json" for p in files)
    data = receipt.read_bytes()
    receipt.unlink()
    with pytest.raises(ValueError):
        economics.check_snapshot(files, "CHANGED")
    with economics.original_inputs("CHANGED") as missing:
        economics._projection(s.run, 4)
    assert missing[receipt] is None
    receipt.write_bytes(data)
    with pytest.raises(ValueError, match="CHANGED"):
        economics.check_snapshot(missing, "CHANGED")


@pytest.mark.parametrize("series", ["five"], indirect=True)
@pytest.mark.parametrize("pending", [True, False])
def test_late_b_requires_replay_and_remains_bound(branch, monkeypatch, pending):
    from scripts.ops import scheduled_rejection_feedback_v1 as rejection

    s = branch
    _, receipts = setup_sources(s, monkeypatch)
    s.clock.now = a._stamp(report(s)["1"]["measurement_end"]) + 30
    save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(s.clock.now)))
    a.poll(REV)
    sources = run(s)
    setup_downstream(s, monkeypatch, receipts)
    prepare = a.review.prepare

    def isolate(*args, **kwargs):
        data = prepare(*args, **kwargs)
        if "slots" in data:
            for key in ("1", "2", "5"):
                data["slots"][key] = dict(status="NOT_REQUESTED")
            data["slots"]["3"] = dict(status="QUEUED" if pending else "TESTNET_DIAGNOSTIC")
        return data

    monkeypatch.setattr(a.review, "prepare", isolate)
    monkeypatch.setattr(rejection, "supplement", lambda *args: None)
    monkeypatch.setattr(a, "_shadow_reviews", lambda *args: None)
    done, progress = set(), {}

    def poll():
        return a.poll(REV, research=True, completed=done, progress=progress)["runs"]

    receipt = b.STORE / s.run.session(4) / (sources["4"]["key"] + ".json")
    original = receipt.read_bytes()
    receipt.unlink()
    assert poll()[s.run.id]["4"][0]["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert bool(done) != pending
    study = s.a / s.run.session(4) / "economics-study-v1.json"
    frozen = study.read_bytes()
    pending = False
    changed = json.loads(original)
    changed["packet"]["identity"]["slot"] = 4.0
    changed["receipt_digest"] = b.digest(
        {k: v for k, v in changed.items() if k != "receipt_digest"}
    )
    assert changed["packet"] == json.loads(original)["packet"]
    assert b.digest(changed["packet"]) != changed["content_digest"]
    save(receipt, changed)
    for _ in range(2):
        assert poll()[s.run.id]["4"][0]["economics_study"]["status"] == "UNAVAILABLE"
        assert not done
    receipt.write_bytes(b"{}")
    for _ in range(2):
        assert poll()[s.run.id]["4"][0]["economics_study"]["status"] == "UNAVAILABLE"
        assert not done
    receipt.unlink()
    assert run(s)["4"]["digest"] == sources["4"]["digest"]
    assert receipt.read_bytes() == original
    assert poll()[s.run.id]["4"][0]["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert done == {s.run.id} and not poll() and study.read_bytes() == frozen
    receipt.unlink()
    assert poll()[s.run.id]["4"][0]["economics_study"]["status"] == "UNAVAILABLE"
    assert not done


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_retry_corroborates_frozen_studies_without_rewriting_history(branch, monkeypatch):
    from scripts.ops import scheduled_double_play_study_v1 as paper
    from scripts.ops import scheduled_learning_economics_v1 as econ

    s = branch
    _, receipts = setup_sources(s, monkeypatch)
    s.clock.now = a._stamp(report(s)["1"]["measurement_end"]) + 30
    save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(s.clock.now)))
    a.poll(REV)
    setup_downstream(s, monkeypatch, receipts)
    initial = a.poll(REV, research=True)["runs"][s.run.id]
    slots = (1, 2, 4, 5)
    frozen = {i: econ._bound_study(s.a, s.run.session(i)) for i in slots}
    assert not list(b.STORE.glob("scheduled-*/*.json"))
    cached = {}
    for slot in slots:
        key = str(slot)
        cached[slot] = {}
        econ.supplement(a.BASE, s.a, GO, s.run, slot, report(s)[key], initial[key], cached[slot])
    s.data["run_attempt"] = 2
    sources = run(s)
    latest = a.checked_run(s.run.id, REV)
    assert latest.attempt == 2

    class Joined(Exception):
        pass

    def stop(*args, quotes=None):
        raise Joined

    monkeypatch.setattr(paper, "_join", stop)
    cutoff = int(econ.time.time()) + 10
    later = econ.Run(latest.id + 1, REV, cutoff, 1)
    for slot in slots:
        key = str(slot)
        batch = frozen[slot]["batch"]
        assert batch["attempt"] == 1 and sources[key]["digest"] == batch["b_projection"]
        with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
            econ._projection(s.run, slot)
        if slot in (2, 5):
            with pytest.raises(Joined):
                paper._batch(s.folder, s.a, latest, slot)
        receipt = cached[slot]
        if slot == 2:
            # Publication succeeded but the caller never observed the acknowledgement.
            proof = econ._retry_path(s.a, latest.session(slot))
            sync = econ.packets._sync_dir

            def interrupted(directory):
                if directory == s.a and proof.exists():
                    raise OSError("after publication")
                sync(directory)

            with monkeypatch.context() as mp:
                mp.setattr(econ.packets, "_sync_dir", interrupted)
                with pytest.raises(OSError, match="after publication"):
                    econ.supplement(
                        a.BASE, s.a, GO, latest, slot, report(s)[key], initial[key], receipt
                    )
            assert proof not in receipt["originals"]
            published = econ.file_snapshot([proof])
        for _ in range(2):
            econ.supplement(a.BASE, s.a, GO, latest, slot, report(s)[key], initial[key], receipt)
        session = latest.session(slot)
        assert econ._bound_study(s.a, session) == frozen[slot]
        pin = econ._retry_path(s.a, session)
        if slot == 2:
            assert econ.file_snapshot([pin]) == published
        assert pin in receipt["originals"] and econ._read(pin)["first_attempt_seen"] == 2
        assert econ._history(s.a, later, slot, cutoff) == [frozen[1 if slot in (1, 4) else 2]]
        if slot in (2, 5):
            with pytest.raises(Joined):
                paper._batch(s.folder, s.a, s.run, slot)
    proof = econ._retry_path(s.a, latest.session(2))
    source = b.STORE / latest.session(2) / (sources["2"]["key"] + ".json")
    raw = source.read_bytes()
    altered = json.loads(raw)
    altered["first_attempt_seen"] = 3
    altered["receipt_digest"] = b.digest(
        {k: v for k, v in altered.items() if k != "receipt_digest"}
    )
    save(source, altered)
    with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
        econ._history(s.a, later, 5, cutoff)
    source.write_bytes(raw)
    proof.unlink()
    with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
        econ._history(s.a, later, 5, cutoff)
