"""Synthetic, sealed SL01 to SL10 handoff for a single Slot 3 selection."""

from dataclasses import asdict

import pytest

from src.learning import stunde_null_research_plan_v1 as x
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as trial
from tests.experiments import test_canonical_failure_memory_v1 as rejected
from tests.learning import test_stunde_null_slot3_gaps_v1 as gap
from tests.learning.test_stunde_null_slot3_gaps_v1 import (
    approved as approved,
    case as case,
    env as env,
    five as five,
    n1_path_reservation as n1_path_reservation,
    sample as sample,
    iso,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def study(sample, monkeypatch):
    c = sample
    c.report = gap.evaluate(c)
    c.bind = gap.keep(c, c.report)
    c.clock.now = gap.NOW + 30
    monkeypatch.setattr(x.start, "time_ns", c.clock.time_ns)
    parent = c.evidence["body"]["memory"]
    c.history = dict(
        experiments=[parent], failures=[], as_of=iso(29), quote=c.report["body"]["quote"]
    )
    ref = asdict(
        gap.adv._identity_request(git_sha=c.run.sha, strategy_params={"fast": 10, "slow": 100})
    )
    c.order = dict(
        field="STRATEGY",
        goal="Compare window 50 with 100 on the same series",
        case=c.report["sha256"],
        reference=ref,
        variant=dict(ref, strategy_params={"fast": 10, "slow": 50}),
        excluded=[parent["experiment_identity"]["identity_digest"]],
        budget=1,
        hypothesis="hyp.window.v1",
        family=parent["strategy_family"],
        regime="mixed",
        horizon=dict(start=iso(-900), end=iso(-120)),
        dataset=parent["experiment_identity"]["dataset_digest"],
        known=iso(-60),
        history=iso(29),
        retest=None,
        policy=trial.canonical_robustness_policy_v1(),
        threshold=trial._digest("threshold"),
        stop="AFTER_ONE_OR_BLOCK",
        native=c.scope["native"],
        metric="sharpe",
        unit="ratio",
    )
    return c


def freeze(c):
    c.q = x.sealed(c.order)
    c.h = x.sealed(c.history)
    c.p = x.freeze(
        c.report, c.q, c.h, order_pin=c.q["sha256"], history_pin=c.h["sha256"], run=c.run, **c.bind
    )
    return c.p["body"]["check"]


def observe(c):
    b = c.p["body"]["check"]
    c.clock.now = gap.NOW + 45
    return dict(
        plan=c.p["sha256"],
        reference=b["reference"],
        identity=b["identity"],
        dataset=c.order["dataset"],
        native=c.order["native"],
        metric="sharpe",
        unit="ratio",
        created=iso(38),
        observed=iso(36),
        observations=asdict(trial._observations()),
        reference_score=1.25,
        candidate_score=1.25,
    )


def run(c, data=None):
    if data is None:
        return x.evaluate(c.p, c.q, c.h, plan_pin=c.p["sha256"])["body"]
    m = x.sealed(data)
    return x.evaluate(c.p, c.q, c.h, m, plan_pin=c.p["sha256"], measurement_pin=m["sha256"])["body"]


def test_single(study, monkeypatch):
    c = study
    calls = []

    def forbidden(*args, **kw):
        pytest.fail("unrequested SL12")

    monkeypatch.setattr(x.previous.search, "build_canonical_advanced_search_v1", forbidden)
    orig = x.loop.run_canonical_automated_offline_research_loop_v1

    def track(r):
        calls.append(r)
        return orig(r)

    monkeypatch.setattr(x.loop, "run_canonical_automated_offline_research_loop_v1", track)
    b = freeze(c)
    assert b["status"] == "READY"
    roles = [
        x.read_role(c.p, plan_pin=c.p["sha256"], slot=i, run=c.run)["body"] for i in (3, 1, 4, 2, 5)
    ]
    assert len({r["plan"] for r in roles}) == len({r["question"] for r in roles}) == 1
    assert len({r["role"]["session"] for r in roles}) == 5
    assert run(c)["status"] == "MISSING_OBSERVATIONS" and not calls
    result = run(c, observe(c))
    assert result["status"] == "LOOP_INCOMPLETE" and result["trials"] == len(calls) == 1
    assert result["record"]["failure_records"] == [] and not result["productive_apply_authorized"]
    assert calls[0].experiment_memory_store is None and len(calls[0].hypotheses) == 1
    assert tuple(calls[0].hypotheses[0].market_universe) == (c.order["native"],)


def prior(c):
    ident = x._identity(c.order["variant"])
    label = "hyp.original.v1"
    fp = x.sl03.derive_hypothesis_fingerprint_v1(
        identity_digest=ident["identity_digest"],
        hypothesis_id=label,
        parameter_region=c.order["variant"]["strategy_params"],
        regime=c.order["regime"],
        robustness_policy_digest=x.loop.derive_robustness_policy_digest_v1(c.order["policy"]),
        parent_lineage_ref=None,
    )
    record = x.sl02.canonical_record_payload(
        x.sl02.build_canonical_experiment_memory_record_v1(
            gap.memory._request(
                ident, created_at=iso(24), hypothesis_id=label, hypothesis_fingerprint=fp
            )
        )
    )
    req = rejected._request(
        ident,
        hypothesis_id=label,
        created_at=iso(25),
        regime=c.order["regime"],
        robustness_policy_digest=x.loop.derive_robustness_policy_digest_v1(c.order["policy"]),
        evidence_refs=[
            dict(
                kind="EXPERIMENT_RECORD",
                ref=record["experiment_id"],
                digest=record["integrity"]["content_sha256"],
            )
        ],
    )
    reject = x.sl03.canonical_record_payload(x.sl03.build_canonical_failure_memory_record_v1(req))
    c.history["experiments"].append(record)
    c.history["failures"].append(reject)
    return record, reject


def test_retest(study):
    c = study
    memory, f = prior(c)
    c.order["hypothesis"] = memory["hypothesis_id"]
    old = freeze(c)
    assert old["fingerprint"] == f["hypothesis_fingerprint"]
    assert old["status"] == "REQUIRE_EXPLICIT_RETEST_REASON" and not old["history"]["alias"]
    c.order["hypothesis"] = "hyp.renamed.v1"
    alias = freeze(c)
    assert alias["status"] == old["status"] and alias["fingerprint"] != old["fingerprint"]
    assert alias["history"]["alias"] and alias["history"]["failures"] == old["history"]["failures"]
    c.order["regime"] = "different"
    separate = freeze(c)
    assert separate["status"] == "ALREADY_MEASURED" and not separate["history"]["alias"]
    c.order["regime"] = "mixed"
    freeze(c)
    assert run(c)["trials"] == 0
    with pytest.raises(ValueError, match="REPEAT"):
        run(c, observe(c))
    c.history["failures"] = []
    c.order["retest"] = None
    assert freeze(c)["status"] == "ALREADY_MEASURED"
    c.order["variant"]["strategy_params"]["slow"] = 60
    assert freeze(c)["status"] == "READY"


def test_retest_with_explicit_reason(study):
    c = study
    _, bad = prior(c)
    c.order["retest"] = "inspect sensitivity to the original overfit gate"
    check = freeze(c)
    out = run(c, observe(c))
    assert check["history"]["alias"] and out["trials"] == 1
    assert bad["failure_record_id"] in out["check"]["history"]["failures"]
    assert out["record"]["research_metadata"]["retest_reason"] == c.order["retest"]


def test_axes(study):
    c = study
    keys = set()
    for field, cols in x.FIELDS.items():
        for col in cols:
            value = trial._digest("variant") if field != "STRATEGY" else dict(fast=10, slow=50)
            c.order.update(
                field=field,
                goal="Compare " + col,
                variant=dict(c.order["reference"], **{col: value}),
            )
            c.clock.now = gap.NOW + 30
            p = freeze(c)
            assert p["axis"] == col and p["status"] == "READY"
            result = run(c, observe(c))
            assert result["trials"] == 1 and not result["sl12_requested"]
            keys.add(p["identity"])
    assert len(keys) == 7


def test_limits(study):
    c = study
    base = c.order
    checks = [dict(budget=v) for v in (0, True, 2, 1.0)]
    checks.extend(
        [
            dict(goal=" "),
            dict(case="a" * 64),
            dict(native="ETH-USDT-SWAP"),
            dict(dataset="b" * 64),
            dict(field="DOUBLE_PLAY"),
            dict(sl12=True),
            dict(hypothesis=""),
            dict(family="other"),
            dict(unit="USD"),
            dict(stop="UNTIL_GREEN"),
            dict(known=iso(31)),
            dict(known=iso(-901)),
            dict(horizon=dict(start=iso(-10), end=iso(-20))),
            dict(excluded=[]),
            dict(retest="unknown"),
            dict(history=iso(30)),
            dict(variant=base["reference"]),
            dict(reference=base["variant"]),
        ]
    )
    for name in (
        "seed",
        "git_sha",
        "fee_model_digest",
        "dataset_digest",
        "feature_pipeline_digest",
        "risk_policy_digest",
        "split_policy_digest",
        "double_play_logic_digest",
    ):
        checks.append(dict(variant=dict(base["variant"], **{name: trial._digest("other")})))
    ident = x._identity(base["variant"])["identity_digest"]
    checks.append(dict(excluded=[*base["excluded"], ident]))
    checks.append(dict(variant=dict(base["variant"], strategy_params={"fast": 12, "slow": 50})))
    for change in checks:
        c.order = dict(base, **change)
        with pytest.raises(ValueError):
            freeze(c)


def test_parent_and_time(study):
    c = study
    mem, f = prior(c)
    base = c.history
    for changes in (
        dict(experiments=[mem]),
        dict(experiments=base["experiments"][:1]),
        dict(experiments=base["experiments"] + [mem]),
        dict(failures=[f, f]),
        dict(quote={}),
        dict(failures=[dict(f, created_at=iso(31))]),
        dict(experiments=[base["experiments"][0], dict(mem, metrics={})]),
    ):
        c.history = dict(base, **changes)
        with pytest.raises(ValueError):
            freeze(c)
    c.history = base
    c.order["history"] = c.history["as_of"] = iso(24)
    with pytest.raises(ValueError, match="FAILURE"):
        freeze(c)
    c.order["history"] = c.history["as_of"] = iso(29)
    c.order["retest"] = "none"
    with pytest.raises(ValueError):
        freeze(c)


def test_consumption(study):
    c = study
    freeze(c)
    m = observe(c)
    for k in ("native", "reference", "identity", "dataset", "unit", "metric", "plan"):
        with pytest.raises(ValueError, match="MEASUREMENT"):
            run(c, dict(m, **{k: "changed"}))
    for changes in (
        dict(observed=iso(30)),
        dict(created=iso(46)),
        dict(created=iso(35)),
        dict(reference_score=3),
        dict(candidate_score=3),
        dict(sl12=True),
        dict(observations=dict(m["observations"], robustness_policy=None)),
    ):
        with pytest.raises(ValueError):
            run(c, dict(m, **changes))
    for key in ("q", "h", "p"):
        old = getattr(c, key)
        setattr(c, key, x.sealed(dict(old["body"], extra=1)))
        with pytest.raises(ValueError):
            run(c, m)
        setattr(c, key, old)
    for slot in (True, 0, 6):
        with pytest.raises(ValueError):
            x.read_role(c.p, plan_pin=c.p["sha256"], slot=slot, run=c.run)
    with gap.x.gate.offline_test_intake_v1("TESTNET"), pytest.raises(ValueError, match="OFFLINE"):
        run(c, m)
