"""Synthetic schedule. Original DDO, archive, SL04, GVEF and research readers."""

from dataclasses import replace
from hashlib import sha256
import json
from copy import deepcopy
from types import SimpleNamespace
from src.learning import stunde_null_schedule_v1 as s
import math

import pandas as pd
import pytest

from tests.ops.test_admit_scheduled_learning_v1 import case as case
from tests.ops import test_scheduled_learning_research_v1 as regular
from tests.ops import test_offline_trial_cycle_v1 as lab
from tests.learning import test_stunde_null_master_v1 as old
from src.experiments import scheduled_research_family_v1 as family

admit, worker = regular.intake, regular.research
j = old.j
NS = old.NS
ns = old.ns
dg = old.dg
CREATED = "2026-09-01T16:24:30Z"


def market():
    bars = lab._bars(1440).drop(columns=["best_bid", "best_ask", "spread"])
    bars.index = pd.date_range("2026-08-31T00:01Z", periods=len(bars), freq="min")
    bars["decision_time"] = bars.index
    prices = [
        100
        + 0.01 * min(i, 310)
        + 10 * math.sin(min(i, 310) / 24)
        + 0.11 * max(0, i - 310)
        + 2.4 * math.sin(max(0, i - 310) / 13)
        + 0.8 * math.sin(i / 6)
        for i in range(len(bars))
    ]
    for key in ("open", "close", "mark_price", "index_price"):
        bars[key] = prices
    bars["high"] = bars.close + 0.5
    bars["low"] = bars.close - 0.5
    return bars


def setup(mp, slot=5):
    inputs = regular.inputs
    run = replace(inputs.RUN, created=ns(CREATED) // NS)
    mp.setattr(inputs, "RUN", run)
    mp.setattr(inputs, "START", "2026-09-01T17:00:00Z")
    mp.setattr(inputs, "END", "2026-09-01T19:00:00Z")
    sample = inputs.sample
    mp.setattr(inputs, "sample", lambda slot: dict(sample(slot), initial_selection=dg("selection")))
    row, root = regular.prepare(slot, mp)
    bars = market()
    native = row["native"]
    venue = dict(
        instType="SWAP",
        instId=native,
        ctType="linear",
        ctVal="0.1",
        ctMult="1",
        ctValCcy=native.split("-")[0],
        settleCcy="USD",
        uly=native.removesuffix("-SWAP"),
    )
    source = dict(run=run.identity(), venue=venue, known="2026-09-02T00:00:00Z")
    mp.setattr(worker, "_venue", lambda *a: venue)
    mp.setattr(worker, "_dataset", lambda *a: (bars, source))
    work = root / "research"
    page = "ohlcv_p0000.json"
    payload = json.dumps(
        dict(
            code="0",
            data=[
                [
                    str(t.value // 1_000_000 - 60000),
                    str(r.open),
                    str(r.high),
                    str(r.low),
                    str(r.close),
                    "1000",
                    "100",
                    str(100 * r.close),
                    "1",
                ]
                for t, r in bars.iterrows()
            ],
        )
    ).encode()
    source["pages"] = {
        page: dict(params=dict(instId=native, bar="1m"), sha256=sha256(payload).hexdigest())
    }
    start = bars.index[0].value // 1_000_000 - 60000
    funding = json.dumps(
        dict(
            code="0",
            data=[
                dict(
                    instId=native,
                    instType="SWAP",
                    fundingRate=str(bars.funding_rate.iloc[0]),
                    realizedRate="0.0001",
                    fundingTime=str(start + i * 28800000),
                )
                for i in (3, 2, 1, 0)
            ],
        )
    ).encode()
    source["pages"]["funding_p0000.json"] = dict(
        endpoint="/api/v5/public/funding-rate-history",
        params=dict(instId=native, limit="100", after=str(start + 86400001)),
        received=source["known"],
        sha256=sha256(funding).hexdigest(),
    )
    (work / "market").mkdir(parents=True, exist_ok=True)
    (work / "market/funding_p0000.json").write_bytes(funding)
    cursor = start + 86400001
    source["pages"]["funding_p0000.json"]["requested"] = source["known"]
    for i, record in enumerate(json.loads(funding)["data"]):
        name = f"settlement_{i:04d}.json"
        raw = json.dumps(dict(code="0", data=[record])).encode()
        source["pages"][name] = dict(
            endpoint="/api/v5/public/funding-rate-history",
            params=dict(instId=native, limit="1", after=str(cursor)),
            requested=source["known"],
            received=source["known"],
            sha256=sha256(raw).hexdigest(),
        )
        (work / "market" / name).write_bytes(raw)
        cursor = int(record["fundingTime"])
    worker.publish_v1(work / "market/source.json", source)
    (work / "market" / page).write_bytes(payload)
    return run, row, work, bars


def no():
    return False


def arrival(mp, row, run, slot=5, *, fault=None):
    clock = [pd.Timestamp("2026-08-29T00:00Z")]
    mp.setattr(s.bridge.shadow, "_clock", lambda: s.bridge._z(clock[0]))
    design = s.freeze(
        development_ns=ns("2026-08-30T00:00Z"),
        open_ns=ns("2026-08-31T00:00Z"),
        slot=slot,
        instrument=row["instrument"],
        native=row["native"],
        revision=run.sha,
        stress=lab.POLICY,
        criteria={k: dg(k) for k in ("minimum_edge", "comparison", "replication", "uncertainty")},
    )
    data = old.event(slot)
    data["listed"] = data["fetched"] = old.github(run.id, run.sha, CREATED)
    cal = data["calendar"]["body"]
    (term,) = cal["terms"]
    due = design["body"]["due"]
    term.update(revision=run.sha, due=due)
    cal.update(mandate=design["sha256"], issued=ns("2026-08-29T01:00Z") // NS, until=due + 86400)
    data["calendar"] = old.seal(cal)
    observed = data["observations"]["body"]
    (receipt,) = observed["receipts"]
    observed.update(
        calendar=data["calendar"]["sha256"],
        receipts=[],
        as_of=run.created + 2,
        sources=[
            dict(run=run.id, created=run.created, term=term["id"], revision=run.sha, attempt=1)
        ],
    )
    data["observations"] = old.seal(observed)
    base, _ = admit._research_paths()
    db = j.Journal(base / "receiver")
    mp.setattr(j, "time", SimpleNamespace(time=lambda: clock[0].timestamp()))
    base.mkdir(exist_ok=True)
    db.initialize(j.RECEIVER_MAX_AGE_S)
    clock[0] = pd.Timestamp(CREATED) + pd.Timedelta(seconds=3)
    params = dict(design_pin=design["sha256"], proof=old.pins(data), veto=no)
    if fault == "late":
        clock[0] += pd.Timedelta(seconds=j.RECEIVER_MAX_AGE_S)
    if fault == "manual":
        data["fetched"]["event"] = "workflow_dispatch"
    if fault == "rerun":
        data["fetched"] = dict(data["fetched"], run_attempt=2)
    reads = []

    def get(path):
        reads.append(path)
        if path == "branches/main":
            return dict(
                commit=dict(sha=("0" * 40 if fault == "drift" and len(reads) > 1 else run.sha))
            )
        if path.startswith("actions/workflows/"):
            return dict(
                workflow_runs=[data["listed"]] * {"duplicate": 2, "missing": 0}.get(fault, 1)
            )
        assert path == f"actions/runs/{run.id}"
        return data["fetched"]

    collected = s.collect(
        design,
        design_pin=design["sha256"],
        calendar=data["calendar"],
        calendar_pin=data["calendar"]["sha256"],
        baseline=old.H,
        term=term["id"],
        get=get,
        veto=no,
    )
    assert s.receive(design, **params) == collected["receipt"]
    assert db.plan(run)["state"] == "NOT_REQUESTED"
    for prev, nxt in zip(
        ("QUEUED", "PREPARING", "STARTING"), ("PREPARING", "STARTING", "RETURNED")
    ):
        db.change(run, slot, prev, nxt)
    receipt.update(
        run=run.id,
        session=run.session(slot),
        identity=run.identity(),
        known_ns=clock[0].value,
        last_ns=ns("2026-09-01T19:00Z"),
    )
    observed.update(receipts=[receipt], as_of=ns("2026-09-02T00:00Z") // NS)
    data["observations"] = old.seal(observed)
    mp.setattr(old.meta, "RUN", run)
    bundle = old.meta.bundle()["body"]
    shared = bundle["shared"]["body"]
    shared["question"]["scope"].update(
        native=row["native"],
        instrument=row["instrument"],
        session=f"slot3-public-scheduled-{run.id}",
    )
    shared.update(known_ns=clock[0].value + 1, cutoff_ns=clock[0].value + 2)
    bundle["shared"] = old.seal(shared)
    bundle["views"] = [
        old.seal(dict(r["body"], case=bundle["shared"]["sha256"])) for r in bundle["views"]
    ]
    data["bundle"] = old.seal(bundle)
    clock[0] = pd.Timestamp("2026-09-02T00:01Z")
    return dict(
        design=design,
        design_pin=design["sha256"],
        proof=dict(**old.pins(data), bundle_pin=data["bundle"]["sha256"]),
        veto=no,
    ), clock


def test_full(tmp_path, monkeypatch):
    monkeypatch.setattr(
        admit, "time", SimpleNamespace(time=lambda: admit._stamp(regular.inputs.END) + 30)
    )
    restore = admit._require_current_receiver
    destinations = admit.BASE, admit.STORE
    base = tmp_path.resolve() / "receiver-deployment"
    store = tmp_path.resolve() / "store"
    # Prepare the original case under test data. Exercise the copy entry point with default roots.
    with monkeypatch.context() as paths:
        paths.setattr(admit, "BASE", base)
        paths.setattr(admit, "STORE", store)
        run, row, work, _ = setup(monkeypatch)
    monkeypatch.setattr(admit, "_require_current_receiver", restore)
    monkeypatch.setattr(admit.host, "clean_revision", lambda revision: None)
    monkeypatch.setattr(
        admit,
        "github",
        lambda path: {"commit": {"sha": run.sha}} if path == "branches/main" else {},
    )
    utc = "2026-09-01T19:00:30Z"
    monkeypatch.setattr(admit, "time", SimpleNamespace(time=lambda: admit._stamp(utc)))
    base.mkdir(exist_ok=True)
    (base / "status.json").write_text(json.dumps(dict(state="POLL_OK", revision=run.sha, utc=utc)))
    with s.offline_copy(base, store):
        assert (admit.BASE, admit.STORE) == destinations
        _full(run, row, work, monkeypatch)
    assert admit._research_paths() == destinations


def _full(run, row, work, monkeypatch):
    params, clock = arrival(monkeypatch, row, run)
    result = s.research(row, **params)
    assert "body" in result, result
    chain = worker.read_v1(work / "chain.json")
    trials = {
        t["holdout"]["parameters"]["fast_window"]: t for t in chain["research_panel"]["trials"]
    }
    assert {k: t["native_robustness"] for k, t in trials.items()} == {
        5: "PASS",
        20: "FAIL",
        30: "PASS",
    }
    assert trials[20]["unresolved"] == ["MULTIPLE_TESTING_CONTROLS"]
    required = set(lab.suite.REQUIRED_ROBUSTNESS_TESTS)
    assert len(required) == 21
    for fast, t in trials.items():
        scores = {r["test_id"]: r["status"] for r in t["supplemental"]["test_results"]}
        assert not t["missing_metrics"] and set(
            t["supplemental"]["observations"]["metrics"]
        ) >= set(lab.suite.REQUIRED_EVIDENCE_DIMENSIONS)
        assert {k for k in required if scores[k] != "PASS"} == (
            {"MULTIPLE_TESTING_CONTROLS"} if fast == 20 else set()
        )
    assert result["body"]["experiment"] == trials[5]["experiment_id"]
    assert result["body"]["decision"]["supplemental_robustness"] == "PASS"
    assert chain["status"] == "MECHANISM_PASS"
    assert result["body"]["decision"]["status"] == s.master.candidate.decisions.AWAITING

    assert family._active.get() is None
    clock[0] = (
        pd.Timestamp(worker.read_v1(work / "completion-clock.json")["end"]).ceil("min")
        + s.bridge.MINUTE
    )
    proof = params["proof"]
    data = proof["evidence"]["body"]
    data["observations"] = old.seal(dict(data["observations"]["body"], as_of=clock[0].value // NS))
    params["proof"] = dict(**old.pins(data), bundle_pin=data["bundle"]["sha256"])
    back = s.readback(row, **params)
    assert back["realization"] == result
    ticket = approved(run, work, back, params, clock)
    assert len(back["proof"]["evidence"]["body"]["answers"]["body"]["answers"]) == 10
    packet = worker.read_v1(work.parent / "admitted.json")
    bad = deepcopy(ticket["registration"])
    bad["preflight"] = old.seal(dict(bad["preflight"]["body"], realization=dg("foreign")))
    bad["preflight_pin"] = bad["preflight"]["sha256"]
    with pytest.raises(ValueError):
        s.master.candidate.inspect(run, work, packet, chain, **bad)
    with pytest.raises(ValueError, match="ADMISSION_CHANGED"):
        s.readback(dict(row, initial_selection=dg("other")), **params)
    with pytest.raises(ValueError, match="ORIGIN"):
        s.readback(dict(row, native="OTHER-USD-SWAP"), **params)
    with pytest.raises(ValueError, match="COMPLETION"):
        family.verify([], {"family_design": params["design_pin"]}, {"family_design": None})
    assert family._active.get() is None
    first = s.drive(row, ticket)
    assert first["research_decision"]["candidate_handoff"]["status"] == "REGISTERED", first


def approved(run, work, back, params, clock):
    from dataclasses import asdict
    from src.experiments.canonical_research_prepared_execution_v1 import decode_request_value_v1
    from tests.learning.test_stunde_null_handoff_v1 import sensor
    from src.experiments.offline_ddo_research_cycle_v1 import OfflineDdoResearchRequestV1, _searches

    h = s.bridge
    facts = back["realization"]["body"]
    design = params["design"]
    d = design["body"]
    chain = worker.read_v1(work / "chain.json")
    request = worker.read_v1(
        work / "offline-ddo-research" / chain["learning_digest"] / "request.json"
    )
    identity = decode_request_value_v1(request["identity"], ())
    first = h._z(clock[0] + 5 * h.MINUTE)
    search_at = h._z(clock[0] + 370 * h.MINUTE)
    second = h._z(clock[0] + 375 * h.MINUTE)
    roles = back["proof"]["evidence"]["body"]["bundle"]["body"]["views"]
    variant = asdict(replace(identity, strategy_params=facts["decision"]["parameters"]))
    ctx = s.master.candidate.context
    study = old.seal(
        dict(
            schema=ctx.VERSION,
            **ctx.LIMITS,
            parent=dict(
                primary=facts["experiment"],
                variant=variant,
                native=d["native"],
                case=dg("case"),
                roles=[r["body"] for r in roles],
                blockers=[],
            ),
            cutoff=h._z(clock[0]),
            regime=dict(status="OFFLINE_REVIEW"),
            portfolio=dict(status="DIAGNOSTIC_ONLY"),
        )
    )
    instruction = dict(
        chain=dg(chain), experiment_id=facts["experiment"], first_close=first, tolerance=0.01
    )
    preflight = old.seal(
        dict(
            schema="stunde_null_candidate.v2",
            realization=back["realization"]["sha256"],
            instruction=dg(instruction),
            question=back["question"],
            answers=back["answers"]["sha256"],
            study=study["sha256"],
            criteria=facts["criteria"],
            frozen_ns=d["frozen_ns"],
            development_ns=d["development_ns"],
            reviewed_ns=clock[0].value,
            receipt=chain["evaluation"]["receipt_id"],
            status="PASS",
            authority="NONE",
        )
    )
    reg = dict(
        instruction=instruction,
        trusted=dg(instruction),
        study=study,
        answers=back["answers"],
        preflight=preflight,
        preflight_pin=preflight["sha256"],
        design=design,
        design_pin=design["sha256"],
    )
    _, _, search = _searches(
        OfflineDdoResearchRequestV1(**request["request"]),
        identity,
        lab.suite.canonical_robustness_policy_v1(),
        identity.strategy_params,
    )
    grid = lab.SearchSpaceV1(
        search.search_space.search_space_id,
        (lab.SearchAxisV1("fast_window", (5, 20, 30, 7)), lab.SearchAxisV1("slow_window", (50,))),
    )
    search = replace(search, search_space=grid, created_at=search_at)
    mandate = h.mandate(
        source="SCHEDULED_COPY",
        parent=h.schedule_parent(reg, back["proof"]),
        first_close=first,
        second_close=second,
        tolerance=0.01,
        search=search,
        slot=d["slot"],
        roles_pin=back["proof"]["bundle_pin"],
    )
    return dict(
        registration=reg,
        proof=back["proof"],
        handoff=h.Handoff(mandate, mandate["sha256"], search, sensor(first, second, []), no),
    )


def scheduled():
    run = replace(regular.inputs.RUN, created=ns(CREATED) // NS)
    return run, dict(
        instrument="okx_eea:linear_perpetual:SOL:USD:USD:sol-usd-swap", native="SOL-USD-SWAP"
    )


@pytest.mark.parametrize("fault", ["late", "missing", "duplicate", "drift", "manual", "rerun"])
def test_signal_rejected_before_delivery(case, monkeypatch, fault):
    run, row = scheduled()
    admit.STORE.mkdir()
    with pytest.raises(ValueError):
        arrival(monkeypatch, row, run, fault=fault)
    assert not list(admit.BASE.rglob("s4-receipts/*.json"))
    assert not list(admit.STORE.iterdir())


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_exclusive_binding_and_stop(case, monkeypatch, slot):
    run, row = scheduled()
    admit.STORE.mkdir()
    params, clock = arrival(monkeypatch, row, run, slot)
    d = params["design"]["body"]
    assert d["slot"] == slot and d["frozen_ns"] < d["development_ns"] < d["open_ns"]
    assert s.receive(**params)["body"]["attempt"] == 1
    for v in (None, True):
        with pytest.raises(ValueError, match="VETO"):
            s.receive(**dict(params, veto=lambda: v))
    for root in (admit.BASE, admit.STORE):
        stop = root / "PAUSE"
        stop.touch()
        with pytest.raises(ValueError, match="COPY_STOP"):
            s.receive(**params)
        stop.unlink()
    with pytest.raises(ValueError):
        s.receive(**dict(params, design=old.seal(dict(d, slot=3))))
    for change in (dict(slot=3), dict(frozen_ns=d["open_ns"]), dict(native="SOL-USD-260925")):
        bad = old.seal(dict(d, **change))
        with pytest.raises(ValueError, match="DESIGN"):
            s._read(bad, bad["sha256"])
    foreign = old.seal(dict(d, stress=dict(d["stress"], alpha=0.07)))
    with pytest.raises(ValueError, match="CALENDAR"):
        s.receive(**dict(params, design=foreign, design_pin=foreign["sha256"]))


def test_units_and_raw_digest(case, monkeypatch):
    _, _, work, bars = setup(monkeypatch)
    frame = family._stress_frame(work, bars)
    assert (bars.volume == 1000).all() and (frame.volume == 100).all()
    with pytest.raises(ValueError, match="VOLUME"):
        family._stress_frame(work, frame)
    page = work / "market/ohlcv_p0000.json"
    page.write_bytes(page.read_bytes() + b" ")
    with pytest.raises(ValueError, match="PAGE_HASH"):
        family._stress_frame(work, bars)


def test_copy_context_restores_and_rejects_stale_status(tmp_path, monkeypatch):
    roots = admit.BASE, admit.STORE
    base = tmp_path.resolve() / "receiver"
    learning = tmp_path.resolve() / "learning"
    base.mkdir()
    learning.mkdir()
    monkeypatch.setattr(admit.host, "clean_revision", lambda revision: None)
    monkeypatch.setattr(admit, "github", lambda path: {"commit": {"sha": "a" * 40}})
    (base / "status.json").write_text(
        json.dumps(dict(state="POLL_OK", revision="a" * 40, utc="2020-01-01T00:00:00Z"))
    )
    with pytest.raises(ValueError, match="RECEIVER_NOT_CURRENT"):
        with s.offline_copy(base, learning):
            with pytest.raises(ValueError, match="COPY_SCOPE"):
                with s.offline_copy(base, learning):
                    pytest.fail("nested copy")
            admit._require_current_receiver("a" * 40)
    assert admit._research_paths() == roots
    (base / "PAUSE").touch()
    with pytest.raises(ValueError, match="COPY_STOP"):
        with s.offline_copy(base, learning):
            pytest.fail("pause")
    assert admit._research_paths() == roots


def test_final_zero_and_source_units(case, monkeypatch):
    _, _, work, bars = setup(monkeypatch)
    src = work / "market/source.json"
    page = work / "market/ohlcv_p0000.json"
    body = json.loads(page.read_bytes())
    original = worker.read_v1(src)
    row = body["data"][0]
    bars = bars.copy()
    bars.iloc[0, bars.columns.get_loc("volume")] = 0

    def write():
        raw = json.dumps(body).encode()
        page.write_bytes(raw)
        original["pages"][page.name]["sha256"] = sha256(raw).hexdigest()
        src.write_text(json.dumps(dict(body=original, sha256=worker.digest_v1(original))))

    for v, reason in [
        (["0", "", "0", "1"], "MISSING"),
        (["0", "1", "0", "1"], "UNIT"),
        (["0", "0", "1", "1"], "UNIT"),
        (["0", "0", "0", "0"], "CANDLE"),
        (["-1", "-0.1", "0", "1"], "VOLUME"),
        (["0", "NaN", "0", "1"], "VOLUME"),
    ]:
        row[5:] = v
        write()
        with pytest.raises(ValueError, match=reason):
            family._stress_frame(work, bars)
    row[5:] = ["0", "0", "0", "1"]
    write()
    frame = family._stress_frame(work, bars)
    assert frame.index.equals(bars.index) and frame.volume.iloc[0] == 0
    assert (frame.volume.iloc[1:] == 100).all() and (bars.volume.iloc[1:] == 1000).all()
    original["pages"][page.name]["params"]["instId"] = "FOREIGN-USD-SWAP"
    write()
    with pytest.raises(ValueError, match="PAGE"):
        family._stress_frame(work, bars)


def test_xperp_and_swap_zero_with_nonunit_multiplier():
    for kind in ("FUTURES", "SWAP"):
        terms = dict(instType=kind, ctVal="0.05", ctMult="10")
        candle = ["0", "10", "10", "10", "10", "0", "0", "0", "1"]
        assert family.products.base_volume(terms, candle, "VOLUME") == 0
        candle[5:8] = ["4", "2", "20"]
        assert family.products.base_volume(terms, candle, "VOLUME") == 2
        for key in ("ctMult", "ctVal"):
            with pytest.raises(ValueError, match="UNIT"):
                family.products.base_volume(dict(terms, **{key: "1"}), candle, "VOLUME")


def test_funding_source_binding(case, monkeypatch):
    _, row, work, bars = setup(monkeypatch)

    def read():
        return family.funding_calendar(work, bars, row["native"])

    result = read()
    assert result["includes_end"] and result["events"][-1]["at_ns"] == bars.index[-1].value
    assert all(v["published_ns"] is None for v in result["events"])
    with pytest.raises(ValueError, match="FUNDING_CLOCK"):
        family.funding_calendar(work, bars.drop(bars.index[1]), row["native"])
    manifest = work / "market/source.json"
    page = work / "market/funding_p0000.json"
    raw = page.read_bytes()
    source = worker.read_v1(manifest)
    page.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="FUNDING_HASH"):
        read()
    for change in (
        dict(instId="OTHER"),
        dict(instType="FUTURES"),
        dict(fundingRate="NaN"),
        dict(realizedRate="inf"),
        dict(fundingTime=str(bars.index[1].value // 1000000 + 1)),
        dict(fundingRate="0.015"),
    ):
        data = json.loads(raw)
        data["data"][1].update(change)
        payload = json.dumps(data).encode()
        page.write_bytes(payload)
        source["pages"][page.name]["sha256"] = sha256(payload).hexdigest()
        manifest.write_text(json.dumps(dict(body=source, sha256=worker.digest_v1(source))))
        with pytest.raises(ValueError, match="FUNDING_"):
            read()


def test_settlement_comparison(case, monkeypatch):
    from scripts.ops import offline_trial_evidence_v1 as evidence

    _, row, work, bars = setup(monkeypatch)
    folder = work / "market"
    manifest = folder / "source.json"
    initial = worker.read_v1(manifest)
    original = {
        n: json.loads((folder / n).read_bytes())
        for n in initial["pages"]
        if n.startswith(("funding_", "settlement_"))
    }
    bulk = "funding_p0000.json"
    single = "settlement_0001.json"
    when = int(original[single]["data"][0]["fundingTime"]) * 1000000

    def compare(change, *, xperp=False):
        data, source = deepcopy(original), deepcopy(initial)
        refs = source["pages"]
        native = row["native"]
        if xperp:
            native = "ADA-USD_UM_XPERP-310919"
            source["venue"].update(instId=native, instType="FUTURES", settleCcy="USD")
            for n, page in data.items():
                refs[n]["params"]["instId"] = native
                for event in page["data"]:
                    event.update(instId=native, instType="FUTURES")
        change(data, refs)
        for n, page in data.items():
            raw = json.dumps(page).encode()
            (folder / n).write_bytes(raw)
            refs[n]["sha256"] = sha256(raw).hexdigest()
        manifest.write_text(json.dumps(dict(body=source, sha256=worker.digest_v1(source))))
        return family.funding_calendar(work, bars, native)

    def equivalent(data, refs):
        data[single]["data"][0]["realizedRate"] = "0.000100"

    assert evidence.funding_status(compare(equivalent, xperp=True)) == "MATCHED"
    gap = compare(lambda d, r: d[bulk]["data"].pop(0))
    assert gap["reconciliation"]["missing_ns"] == [bars.index[-1].value]

    def skip(data, refs):
        for i in (1, 2):
            data[f"settlement_{i:04d}.json"] = data[f"settlement_{i + 1:04d}.json"]
        refs["settlement_0002.json"]["params"] = refs["settlement_0003.json"]["params"]
        del data["settlement_0003.json"], refs["settlement_0003.json"]

    extra = compare(skip)
    assert extra["reconciliation"]["unexpected_ns"] == [when]
    for different in (
        dict(realizedRate="0"),
        dict(realizedRate=""),
        dict(fundingRate="0.0001000000000000000001"),
    ):
        result = compare(lambda d, r: d[single]["data"][0].update(different))
        assert result["reconciliation"]["conflicting_ns"] == [when]
        assert evidence.funding_status(result) == "CALENDAR_MISMATCH"
        result["reconciliation"].update(status="MATCHED", conflicting_ns=[])
        with pytest.raises(ValueError, match="FUNDING_CALENDAR"):
            evidence.funding_status(result)

    def absent(data, refs):
        for n in list(data):
            if n.startswith("settlement_"):
                del data[n], refs[n]

    unknown = compare(absent)
    assert evidence.funding_status(unknown) == "CALENDAR_UNVERIFIED"
    for corrupt in (
        lambda d, r: r[single]["params"].update(limit="100"),
        lambda d, r: r[single].update(requested="2001-01-01T00:00:00Z"),
        lambda d, r: d[single]["data"][0].update(instId="OTHER"),
        lambda d, r: d[single]["data"].append(d[single]["data"][0]),
        lambda d, r: d[single]["data"][0].update(fundingTime=d[bulk]["data"][0]["fundingTime"]),
    ):
        with pytest.raises(ValueError, match="FUNDING_"):
            compare(corrupt)
