"""09b. Offline minute receipts, replays, rejection feedback and overlapping cases."""

from copy import deepcopy
from dataclasses import replace
import json

import pytest

from src.experiments import scheduled_learning_continuation_v1 as campaign
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.learning import stunde_null_candidate_return_v1 as r
from tests.learning import test_stunde_null_candidate_v1 as first
from tests.ops.test_scheduled_research_decision_v1 import case as case
from tests.ops import test_offline_trial_cycle_v1 as isolated
from tests.learning.test_offline_ddo_research_cycle_v1 import offline_cycle as offline_cycle

s = r.shadow
dg = r.digest_v1


def setup_plan(case, tmp_path, monkeypatch, slot=1):
    args, req = first.build(case, tmp_path, monkeypatch, slot)
    enrolled = first.deliver(args, req)
    req["prior_plan"] = enrolled["plan"]
    base = args[1] / "candidate-shadow"
    return args, req, enrolled["registration"], base, r.read_v1(base / "plan.json")


def event(f, pins, minute=None):
    value = r.sealed(dict(registration=dg(f[2]), prefix=pins, minute=minute))
    return dict(registration=f[1], delivery=value, trusted=value["sha256"])


def send(f, pins, minute=None):
    return first.deliver(f[0], event(f, pins, minute))


def sample(f, i, monkeypatch):
    x = isolated.minute(f[4], i, "flat")
    now = x.pop("recorded")
    monkeypatch.setattr(s, "_clock", lambda: now)
    return x


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_order_gap_and_expiry(case, tmp_path, monkeypatch, slot):
    f = setup_plan(case, tmp_path, monkeypatch, slot)
    base = f[3]
    assert send(f, [])["next_close"] == first.FIRST
    x = sample(f, 0, monkeypatch)
    item = send(f, [], x)
    pins = item["prefix"]
    assert item["registration"]["slot"] == slot and item["status"] == "WAIT_FOR_ORIGINAL_MINUTES"
    assert len(pins) == 1 and send(f, [], x) == item
    with pytest.raises(ValueError, match="RETRY"):
        send(f, [], dict(x, responses={}))
    with pytest.raises(ValueError, match="PREFIX"):
        send(f, [dg("other")])
    sample(f, 1, monkeypatch)
    assert send(f, pins)["next_close"] == "2026-08-16T01:06:00Z"
    wrong = sample(f, 2, monkeypatch)
    with pytest.raises(ValueError, match="SEQUENCE"):
        send(f, pins, wrong)
    with pytest.raises(ValueError, match="SHADOW_PREFIX"):
        s.record_minute(f[0][1], **{k: v for k, v in wrong.items() if k != "plan"})
    assert len(list((base / "observations").iterdir())) == 1
    expired = send(f, pins)
    assert expired["missing"] == item["next_close"] and expired["status"] == "EXPIRED"
    assert expired["result"] is None and r.read_v1(base / "expired.json")["plan"] == item["plan"]
    assert s.advance(f[0][1], f[0][3])["status"] == "EXPIRED"
    missing = sample(f, 1, monkeypatch)
    with pytest.raises(ValueError, match="SHADOW_EXPIRY"):
        send(f, pins, missing)
    sample(f, 3, monkeypatch)
    assert send(f, pins, missing) == expired
    assert not any(
        (base / k).exists() for k in ("ready.json", "gaps", "failures", "measurement.json")
    )


@pytest.mark.parametrize(
    "change",
    [
        "foreign",
        "stamp",
        "before",
        "after",
        "future",
        "anchor",
        "mark",
        "index",
        "ohlcv",
        "funding",
        "partial",
        "double",
        "pin",
        "parent",
        "slot",
        "extra",
    ],
)
def test_before_publication(case, tmp_path, monkeypatch, change):
    f = setup_plan(case, tmp_path, monkeypatch)
    row = sample(f, 0, monkeypatch)
    if change == "foreign":
        row["plan"] = dg("x")
    if change == "stamp":
        row["recorded"] = row["close"]
    if change == "before":
        row["requested"] = first.NOW
    if change == "after":
        row["received"] = "2026-08-16T01:06:00Z"
    if change == "future":
        monkeypatch.setattr(s, "_clock", lambda: first.NOW)
    if change in row["responses"]:
        row["responses"][change]["instId"] = "WRONG"
    if change == "partial":
        row["responses"].pop("mark")
    if change in ("anchor", "double"):
        reply = row["responses"]["funding" if change == "anchor" else "mark"]
        raw = json.loads(reply["body"])
        if change == "anchor":
            raw["data"][0]["fundingTime"] = "1"
        else:
            raw["data"] *= 2
        reply["body"] = json.dumps(raw)
    req = event(f, [], row)
    if change == "parent":
        req["delivery"]["body"]["registration"] = dg("x")
    if change == "pin":
        req["trusted"] = dg("foreign")
    if change == "slot":
        f[0][2]["binding"]["slot"] = 3
    if change == "extra":
        req["clock"] = first.FIRST
    with pytest.raises(ValueError):
        first.deliver(f[0], req)
    assert {p.name for p in f[3].iterdir()} == {"plan.json"}


def test_readback_and_funding(case, tmp_path, monkeypatch):
    f = setup_plan(case, tmp_path, monkeypatch)
    row = sample(f, 0, monkeypatch)
    row["received"] = "2026-08-16T01:05:02Z"
    monkeypatch.setattr(s, "_clock", lambda: "2026-08-16T01:05:59.999999999Z")
    pins = send(f, [], row)["prefix"]
    (path,) = (f[3] / "observations").iterdir()
    saved = r.read_v1(path)
    assert saved["received"] == row["received"] and saved["recorded"] != saved["received"]
    newer = sample(f, 1, monkeypatch)
    newer["responses"]["funding"]["body"] = newer["responses"]["funding"]["body"].replace(
        "-0.00015", "-0.00025"
    )
    with pytest.raises(ValueError, match="SHADOW_REVISED_POINT"):
        send(f, pins, newer)
    assert len(list(path.parent.iterdir())) == 1
    path.write_text(json.dumps(r.sealed(dict(saved, received=row["close"]))))
    with pytest.raises(ValueError, match="PREFIX"):
        send(f, pins)


def test_full_tape_needs_its_own_confirmation_and_native_inputs(case, tmp_path, monkeypatch):
    f = setup_plan(case, tmp_path, monkeypatch)
    pins = []
    for i in range(f[4]["count"]):
        state = send(f, pins, sample(f, i, monkeypatch))
        pins = state["prefix"]
        assert len(pins) == i + 1
    assert state["next_close"] is None and state["result"] is None
    with pytest.raises(ValueError, match="PREFIX"):
        send(f, pins[::-1])
    assert not (f[3] / "tape.json").exists()
    assert send(f, pins)["result"] is None
    assert r.read_v1(f[3] / "tape.json") == dict(plan=dg(f[4]), tape=dg(pins))
    assert s._frame(f[3], f[4])[1] == dg(pins)
    monkeypatch.setattr(s, "_clock", lambda: "2026-08-16T02:05:00Z")
    with pytest.raises(ValueError, match="SHADOW_NATIVE_ARCHIVE"):
        send(f, pins)
    assert not (f[3] / "ready.json").exists()


@pytest.mark.parametrize(
    "observed,failed", [(0.011, False), (0.009, False), (0.011000001, True), (0.008999999, True)]
)
def test_ratio_boundary(observed, failed):
    plan = dict(expected=0.01, tolerance=0.001, question=dict(experiment_id="E"))
    data = dict(observed=observed, plan=dg(plan), authority="NONE", known="2026-08-16T02:05:00Z")
    ready = dict(
        candidate_shadow_evidence=dg(data),
        plan=dg(plan),
        experiment="E",
        known=data["known"],
        gap="G",
        failure="F" if failed else None,
        disposition="REJECTED_REALITY_GAP" if failed else "WITHIN_THRESHOLD",
        next_question="INVESTIGATE_MODEL_DIVERGENCE" if failed else "REPLICATE_INDEPENDENTLY",
        authority="NONE",
        funding_cashflow_proven=False,
        economic_acceptance=False,
    )
    assert r.comparison(plan, data, ready)["gap"] == "G"
    with pytest.raises(ValueError, match="SL07"):
        r.comparison(plan, dict(data, observed=0.0), ready)


@pytest.mark.parametrize("start,weight", [("00:00", 1), ("01:00", 1), ("01:01", 2)])
def test_keep_question_without_double_weight(tmp_path, monkeypatch, start, weight):
    cutoff = s._utc("2026-09-11T00:00:00Z")
    links = {}
    for key, at in [("A", "00:00"), ("B", start)]:
        path = tmp_path / key
        path.mkdir()
        (path / "chain.json").write_text("{}")
        links[key] = dict(
            case=key,
            chain=dg(key),
            window=dict(
                start=f"2026-09-09T{at}:00Z",
                end="2026-09-09T01:00:00Z" if key == "A" else "2026-09-09T02:00:00Z",
            ),
            candidate_return=None,
            reviews=[],
        )
    links["B"]["panel_rejections"] = {"experiment": ["failure"]}
    monkeypatch.setattr(campaign, "_sample", lambda _: dict(decision_at=cutoff))
    monkeypatch.setattr(campaign, "_candidates", lambda *_: ["B", "A"])
    monkeypatch.setattr(
        campaign,
        "_prior",
        lambda w, sample, path: (w / path, dict(created_at="2026-09-10T00:00:00Z")),
    )
    monkeypatch.setattr(
        campaign, "_previous_research", lambda root, *_: (deepcopy(links[root.name]), [root.name])
    )
    monkeypatch.setattr(cycle, "prior_market", lambda *_: None)

    def run(pinned=None):
        return campaign.campaign(tmp_path, cutoff, "TEST", pinned)

    history, units = run()
    assert len(units) == weight
    assert run(history) == (history, units)
    (q,) = r.decision._prior_questions(history)
    assert q["source"] == links["B"]["chain"] and q["failure_ids"] == ["failure"]
    if weight == 1:
        # A separate panel failure must not mask a missing candidate receipt.
        partial = deepcopy(history)
        links["B"]["candidate_return"] = {"failure": None}
        partial[0]["overlap_questions"][0]["candidate_return"] = {"failure": None}
        with pytest.raises(ValueError, match="CANDIDATE_FEEDBACK_MISSING"):
            run(partial)
        with pytest.raises(ValueError, match="RESEARCH_OVERLAP_SOURCE"):
            r.decision._prior_questions(partial)
        links["B"]["candidate_return"] = None
        original = deepcopy(history)
        original[0].pop("overlap_questions")
        assert run(original) == (original, units)
        assert not r.decision._prior_questions(original)
    links["B"]["panel_rejections"] = {}
    with pytest.raises(ValueError, match="PINNED_CAMPAIGN"):
        run(history)


@pytest.mark.parametrize("trend", ["moderate", "strong"])
def test_real_owners_pair_and_search(offline_cycle, trend):
    from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
    from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1

    trial = isolated.trial
    root, _, _, key, _, _, profile = offline_cycle
    learning = isolated.follow_up.export_completed_offline_learning_evidence_v1(
        root, "first", plan_digest=key
    )
    search, provider = isolated.inputs(learning, profile.instrument_id)
    args = (
        search,
        provider,
        learning,
        isolated.POLICY,
        profile.protected_digest_baseline,
        "2026-09-02T18:01:00Z",
    )
    qualification = trial.qualify(root, *args, trusted=dg(trial.binding(*args)))
    window = dict(
        underlying="ETH-USDT",
        registered="2026-09-02T18:02:00Z",
        first_close="2026-09-02T18:04:00Z",
        tolerance=0.01,
    )
    order = trial.instruction(root, window, trusted_qualification=qualification["pin"])
    plan = trial.dispatch(root, order, trusted=dg(order))
    request = isolated.next_search(search)
    rows = [isolated.minute(plan, i, trend) for i in range(plan["count"])]
    answer = trial.supply(
        root,
        rows,
        trusted_order=dg(order),
        trusted_rows=[dg(i) for i in rows],
        as_of=rows[-1]["close"],
    )
    work = trial._root(root)
    base = work / "candidate-shadow"
    ready = r.read_v1(base / "ready.json")
    assert answer["ready"] == ready
    measurement = r.read_v1(base / "measurement.json")
    chain = r.read_v1(work / "qualification.json")["chain"]
    archive = {m["experiment_id"]: m["artifact"] for m in chain["measurements"]}
    store = trial.NativeResearchExecutionArchiveV1(work / "native")
    units = [store.get(v).next_meta_input for v in archive.values()]
    index = list(archive).index(ready["experiment"])
    gap = CanonicalRealityGapStoreV1(base / "gaps").get(ready["gap"])
    failures = (
        (CanonicalFailureMemoryStoreV1(base / "failures").get(ready["failure"]),)
        if ready["failure"]
        else ()
    )
    paired = list(units)
    paired[index] = replace(units[index], late_gaps=(gap,), late_failures=failures)

    def compare(req=request, proof=ready):
        trusted = dg(dict(plan=dg(plan), archive=archive, answer=dg(proof), request=r.plain(req)))
        return r.contrast(plan, measurement, proof, paired, archive, req, trusted=trusted)

    out = compare()
    assert compare() == out and units[index].late_gaps == ()
    value = r.read(out, out["sha256"])
    assert value["control"]["status"] == "ALREADY_MEASURED"
    assert value["question"]["action"] == ready["next_question"]
    assert value["question"]["receipt"]["status"] == "READ_OFFLINE"
    assert value["hypothesis"]["requires_new_window"] and not value["registration_allowed"]
    if trend == "moderate":
        assert measurement["observed"] > 0 and ready["failure"]
        assert value["with_failure"]["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
        assert value["selection_changed"] is False
    else:
        assert ready["failure"] is None and value["with_failure"] is None
    with pytest.raises(ValueError, match="CUTOFF"):
        compare(replace(request, created_at=ready["known"]))
    with pytest.raises(ValueError, match="SL07"):
        compare(proof=dict(ready, candidate_shadow_evidence=dg("forged")))
    with pytest.raises(ValueError, match="SEARCH"):
        compare(replace(request, budget=2))


def test_first_close_expires_without_data(case, tmp_path, monkeypatch):
    f = setup_plan(case, tmp_path, monkeypatch)
    monkeypatch.setattr(s, "_clock", lambda: "2026-08-16T01:05:59.999999999Z")
    assert send(f, [])["status"] == "WAIT_FOR_ORIGINAL_MINUTES"
    monkeypatch.setattr(s, "_clock", lambda: "2026-08-16T01:06:00Z")
    assert send(f, [])["status"] == "EXPIRED"
    assert not (f[3] / "observations").exists()
    with pytest.raises(ValueError, match="SHADOW_SEARCH_PARENT"):
        first.deliver(f[0], dict(registration=f[1], search={}, trusted=dg("request")))
    with pytest.raises(ValueError, match="SHADOW_BOUND_DELIVERY"):
        s.advance(
            f[0][1], f[0][3], instruction=f[1]["instruction"], trusted=f[1]["trusted"], minute={}
        )


def test_project_requires_separate_proofs():
    values = dict(
        schema=r.VERSION,
        register=r.start.REGISTER,
        authority="NONE",
        **{k: dg(k) for k in ("minutes", "return", "roles", "tests", "n1")},
    )
    data = r.sealed(values)
    with pytest.raises(ValueError, match="STUNDE_NULL_REGISTER"):
        r.project(b"", data, report_pin=data["sha256"])
    values["roles"] = values["tests"]
    data = r.sealed(values)
    with pytest.raises(ValueError, match="S4_RETURN_REPORT"):
        r.project(b"", data, report_pin=data["sha256"])
