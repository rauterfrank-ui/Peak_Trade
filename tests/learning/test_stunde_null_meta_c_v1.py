"""10c. Five-role development fixtures, strictly offline."""

import pytest

from src.learning import stunde_null_meta_c_v1 as c
from tests.learning import test_stunde_null_meta_a_v1 as parent
from tests.ops.test_double_play_forecast_v1 import point

dg = c.dg
sealed = c.sealed


def study(mp, slot=2, *, seed=17, net=-1, late=False, budget=1):
    b = parent.bundle()
    run = parent.RUN
    (role,) = [v["body"] for v in b["body"]["views"] if v["body"]["slot"] == slot]
    scope = dict(
        slot=slot,
        native="ETH-USDT-SWAP",
        instrument="inst-eth-usdt-perp",
        git_sha=run.sha,
        surface=role["surface"],
    )
    t = parent.BEFORE // 10**9 + 1
    cases, sources, targets = [], [], []
    for i, (profit, x) in enumerate([(1, 1), (-1, 3), (net, 1)]):
        case, source, windows = point(
            t + 100 * i, profit, spread=x, ratio=2, status="LATE" if late and i == 2 else "MEASURED"
        )
        case["packet"].update(
            session=role["session"],
            instrument=scope["native"],
            currency="USDT",
            funding_deadline=t + 10000,
        )
        source["deadline"] = t + 10000
        cases.append(case)
        sources.append(source)
        targets.append(windows[1])
    candidate = dg("candidate")
    cohort = dg(
        dict(
            candidate=candidate,
            side="LONG",
            session=role["session"],
            currency="USDT",
            instrument=scope["native"],
            seconds=60,
        )
    )
    plan = sealed(
        dict(
            rule=c.owner.study.RULE,
            lane="C",
            metric="BRIER",
            unit="1",
            seed=seed,
            budget=budget,
            role=role,
            bundle=b["sha256"],
            candidate=candidate,
            cohort=cohort,
            frozen_ns=parent.BEFORE,
            decision=cases[-1]["decision"],
            candidates=[
                dict(id=dg([candidate, k]), feature=k, question="DOUBLE_PLAY_SINGLE_FEATURE_" + a)
                for a, k in (("SCOPE", "cm_over_d"), ("SPREAD", "spread_bps"))
            ],
        )
    )
    data = sealed(
        dict(
            plan=plan["sha256"],
            authority="NONE",
            role="DEVELOPMENT",
            training_allowed=False,
            registration_allowed=False,
            productive_apply_authorized=False,
            cases=cases,
            sources=sources,
            targets=targets,
            feedback21=dg("feedback"),
            ack22=dg("ack"),
            cutoff_ns=(t + 280) * 10**9,
        )
    )
    mp.setattr(c.start, "time_ns", lambda: parent.AFTER)
    return dict(
        bundle=b,
        run=run,
        scope=scope,
        plan=plan,
        study=data,
        bundle_pin=b["sha256"],
        plan_pin=plan["sha256"],
        study_pin=data["sha256"],
    )


def retest(root, mp, slot, price=102):
    entries, b, lock = parent.series(root, mp, slot, (103, 98, price))
    mp.setattr(c.start, "time_ns", lambda: parent.AFTER)
    return c.retests(
        entries, b, lock, bundle_pin=b["sha256"], run=parent.RUN, lock_pin=lock["sha256"]
    )


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
def test_one_match_per_open_plan(tmp_path, monkeypatch, slot):
    v = retest(tmp_path.resolve(), monkeypatch, slot)["body"]
    (r,) = v["evaluations"]
    assert r["status"] == "MEASURED" and r["plan_identity"] not in v["outstanding"]
    assert v["session"] == parent.RUN.session(slot)
    assert r["pooled_minus_context"] == 0 and v["action"] == "HOLD"


def test_missing_observation_keeps_plan_open(tmp_path, monkeypatch):
    v = retest(tmp_path.resolve(), monkeypatch, 1, 100)["body"]
    (r,) = v["evaluations"]
    assert r["status"] == "WAITING_FOR_PAIRED_OBSERVATION"
    assert r["plan_identity"] in v["outstanding"] and "pooled_minus_context" not in r


@pytest.mark.parametrize("slot", [2, 5])
@pytest.mark.parametrize("seed,status", [(17, "SAME_CHOICE"), (2, "CHOICE_CHANGED")])
def test_distinguish_signal_and_choice(monkeypatch, slot, seed, status):
    args = study(monkeypatch, slot, seed=seed)
    x = c.question(**args)["body"]
    assert x["agenda"]["body"]["status"] == status
    assert x["action"] == "HOLD" and x["benefit"] is None
    scope, spread = x["pairs"]
    assert scope["request"]["body"]["freeze"] == spread["request"]["body"]["freeze"]
    a, b = [r["finding"]["body"] for r in (scope, spread)]
    assert a["known"] == b["known"] and a["base"] == b["base"]
    assert a["brier_reduction"] == "0.00" and b["brier_reduction"] == "-0.75"
    chosen = x["selected"]["selected"]
    assert chosen == x["without"]["scope"] == [dg([dg("candidate"), "spread_bps"])]
    assert x["without"]["spread"] == [dg([dg("candidate"), "cm_over_d"])]
    assert (chosen != x["without"]["all"]) == (status == "CHOICE_CHANGED")
    if seed == 2:
        assert (
            c.owner.feedback(x["agenda"], trusted_agenda=x["agenda"]["sha256"])["body"]["status"]
            == "WAIT_FOR_PAIRED_MEASUREMENT"
        )


def test_later_outcome_does_not_change_frozen_inputs(monkeypatch):
    a, b = [c.question(**study(monkeypatch, net=n, seed=2))["body"] for n in (1, -1)]
    assert a["freeze"] == b["freeze"] and a["selected"] != b["selected"]
    assert a["pairs"][1]["finding"]["body"]["brier_reduction"] == "0.25"


@pytest.mark.parametrize(
    "late,budget,status", [(True, 1, "CHECK_MEASUREMENT"), (False, 0, "WAIT_BUDGET")]
)
def test_no_imputation(monkeypatch, late, budget, status):
    x = c.question(**study(monkeypatch, late=late, budget=budget))["body"]
    assert x["agenda"]["body"]["status"] == status and not any(x["without"].values())
    assert not x["selected"]["selected"]


@pytest.mark.parametrize("slot", [1, 3, 4])
def test_no_paper_proxy_for_shadow_or_public(monkeypatch, slot):
    with pytest.raises(ValueError):
        c.question(**study(monkeypatch, slot))


@pytest.mark.parametrize(
    "kind",
    [
        "source",
        "side",
        "instrument",
        "future",
        "budget",
        "target",
        "session",
        "role",
        "late",
        "book",
        "duplicate",
        "authority",
        "cohort",
        "rename",
        "pin",
    ],
)
def test_block_splices(monkeypatch, kind):
    args = study(monkeypatch)
    data = args["study"]["body"]
    p = args["plan"]["body"]
    if kind == "source":
        data["sources"][-1]["decision"] = "other"
    if kind == "side":
        data["targets"][-1]["side"] = "SHORT"
    if kind == "instrument":
        data["cases"][0]["packet"]["instrument"] = "OTHER"
    if kind == "future":
        data["cutoff_ns"] = parent.AFTER + 1
    if kind == "budget":
        p["budget"] = 2
    if kind == "target":
        data["targets"][-1]["turn_minus_exit"] = "100"
    if kind == "session":
        data["cases"][-1]["packet"]["session"] = "foreign"
    if kind == "role":
        data["role"] = "INDEPENDENT"
    if kind == "late":
        data["cutoff_ns"] -= 30 * 10**9
    if kind == "book":
        data["sources"][-1]["book_sha256"] = "other"
    if kind == "duplicate":
        data["cases"][1] = data["cases"][0]
    if kind == "authority":
        data["registration_allowed"] = True
    if kind == "cohort":
        p["cohort"] = dg("other")
    if kind == "rename":
        p["candidates"][0]["question"] = "DOUBLE_PLAY_SINGLE_FEATURE_SPREAD"
    args.update(plan=sealed(p), plan_pin=dg(p))
    data["plan"] = dg(p)
    args.update(study=sealed(data), study_pin=dg(data) if kind != "pin" else dg("other"))
    with pytest.raises(ValueError):
        c.question(**args)


def test_archive_requires_anchor():
    with pytest.raises(ValueError, match="SOURCE"):
        c.replay({}, {}, {}, {}, trusted=dg("other"))


def archived():
    items = [point(t, 1, spread=2, ratio=2) for t in (10, 110, 210, 310)]
    cases, sources, windows = zip(*items)
    rows = c.feedback.model.timeline(cases, sources, [r[1] for r in windows], 60)
    p = dict(
        session="s",
        instrument="I",
        currency="USD",
        packets=[r["packet"] for r in cases],
        horizons={"60": dict(rows=rows)},
    )
    m = dict(session="s", rows=sources)
    gap = dict(session="s", timing=dict(primary_seconds=60), claim=dict(candidate=dg("candidate")))
    results = c.feedback.replay(p, m, gap)
    session = dict(
        session="s",
        cases=[
            sealed(
                dict(
                    **v,
                    decision=k,
                    original=dg(k),
                    status="NO_FORECAST" if i == 0 else "ISOLATED_WINDOW_ONLY",
                )
            )
            for i, (k, v) in enumerate(results.items())
        ],
    )
    return [session, p, m, gap]


def test_recheck_lineage_is_not_a_new_feature():
    group = archived()
    v = c.replay(*group, trusted=dg(group))["body"]
    used = [r for r in v["rows"] if r["read"]]
    assert len(used) == 4
    for r in used:
        assert r["settlement"] == "MEASURED" and r["meaning"] == r["meaning_without"]
        assert r["request"] != r["without"] and r["plan"] != r["without_plan"]
        assert v["ledger"][r["read"]]["settled_by"] == r["finding"]


@pytest.mark.parametrize(
    "field", ["previous_plan", "prior_error_reduction", "read", "freeze", "decision"]
)
def test_resealed_parent_splice_rejected(field):
    group = archived()
    cases = group[0]["cases"]
    body = cases[-1]["body"]
    pair = body["C"]["spread"]
    pair["request"] = sealed(dict(pair["request"]["body"], **{field: dg("foreign")}))
    pair["finding"] = sealed(dict(pair["finding"]["body"], request=pair["request"]["sha256"]))
    cases[-1] = sealed(body)
    with pytest.raises(ValueError, match="NATIVE"):
        c.replay(*group, trusted=dg(group))
