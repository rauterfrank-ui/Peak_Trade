"""Offline investigation of the adaptive research path."""

from copy import deepcopy
from fractions import Fraction as Q
import json
import pytest
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments import double_play_research_v1 as research
from src.experiments import double_play_study_control_v1 as control
from src.experiments import double_play_online_learning_v1 as online
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_attention_v1 as at


class Halt(Exception):
    pass


class Prevent(at.Witnessed):
    def enroll(self):
        self.p.pop("purpose")
        super().enroll()

    def tick(self, data=None):
        super().tick(data)
        raise Halt()


def initial(tmp_path, monkeypatch):
    s = Prevent(tmp_path, monkeypatch)
    with pytest.raises(Halt):
        s.sample(monkeypatch, at.prior.proof.__wrapped__())
    return s


def address(s):
    return dict(root=s.root, expected=s.head, trusted_program=s.key, directory=s.d)


def test_refuse_before_spending(tmp_path, monkeypatch):
    s = initial(tmp_path, monkeypatch)
    assert s.ack["step"] == "STOP" and s.ack["action"] == "REPLAN"
    report = loop.study_research(**address(s))
    assert report == s.ack["research"]
    b = report["body"]
    a = b["assessment"]["body"]
    assert a["decision"] == "REPLAN"
    assert a["design"]["blockers"] == ["CAPACITY", "WINDOWS", "SIDE_HISTORY"]
    assert a["allocation"]["minimum_disagreements_per_comparison"] == 21
    for level in a["design"]["levels"].values():
        for key, checks in level["axes"].items():
            axis = a["design"]["limits"][key]
            cap, gain, floor = map(Q, (axis["bound"], axis["gain"], axis["floor"]))
            for name, n in checks.items():
                for j, expected in [(n - 1, False), (n, True)]:
                    u = research.criteria.economics.upper(j, 0, Q(level["alpha"]))
                    ok = {
                        "expectation": gain - (gain + cap) * u > floor,
                        "probability": u <= Q(axis["probability_limit"]),
                        "contribution": cap * u <= Q(axis["contribution_limit"]),
                    }
                    assert ok[name] is expected
    assert a["design"]["minimum_blocks"] == 1447
    assert a["needs"]["sides"]["LONG"]["missing"]
    assert a["allocation"]["additional_blocks"] == 1416
    assert a["allocation"]["additional_capacity"] == 935
    assert b["outcomes"]["account_totals"] is None
    with control.store.reader(s.root) as db:
        assert db.execute("SELECT COUNT(*) FROM used_v1").fetchone() == (0,)
    with pytest.raises(ValueError, match="RESEARCH_HEAD"):
        loop.study_research(**dict(address(s), expected=digest("stale")))
    with pytest.raises(ValueError, match="RESEARCH_HEAD"):
        loop.study_successor(**address(s))
    agenda = b["agenda"]["body"]
    assert [v["body"]["hypothesis"] for v in agenda["experiments"]] == [
        "COVERAGE",
        "FIXED_NEW_PANEL",
    ]
    assert agenda["selected"] == agenda["experiments"][0]["sha256"]
    assert not any(v["body"]["registration_allowed"] for v in agenda["experiments"])


def test_closed_gap_and_recovery(tmp_path, monkeypatch):
    s = at.Witnessed(tmp_path, monkeypatch)
    s.sample(monkeypatch, at.prior.proof.__wrapped__())
    s.head = s.adapter.ack["head"]
    with pytest.raises(ValueError, match="RESEARCH_HEAD"):
        loop.study_research(**address(s))
    control.abort(s.root, s.key, s.head, "PEER_TIMEOUT")
    ack = control.current(s.root, program=sealed(s.p), trusted=s.key)
    s.head = ack["head"]
    b = loop.study_research(**address(s))["body"]
    assert b["action"] == "INVALID_PEER_TIMEOUT"
    assert b["disposition"] == "DIAGNOSTIC_ONLY"
    assert b["agenda"]["body"]["experiments"][0]["body"]["hypothesis"] == "REPRODUCE_STOP"
    assert b["outcomes"]["accounted"] == 0 and b["outcomes"]["unobserved"] == 31


def sample_model(ys):
    old = online.initial("TURN_MINUS_CLOSE", digest("spec"))
    rows = []
    for i, y in enumerate(ys):
        row = (str(i), 3 * i + 1, 3 * i + 2, 10.0, y, digest(i))
        old = online.learn(old, row[3], y, row[2], row[-1])
        rows.append(row)
    return old, rows


def test_refit_requires_fresh_confirmation():
    def run(last):
        old, rows = sample_model([0.02, 0.02, 0.02, -0.01, -0.01, last])
        tuned = online.tune_development(old, rows)
        cold = json.loads(json.dumps(tuned))
        assert online.predict(cold, 10.0, 100) == online.predict(tuned, 10.0, 100)
        return old, cold, cold["body"]["tuning"]

    old, good, yes = run(-0.01)
    base, bad, no = run(0.01)
    assert yes["search"] == no["search"] and yes["candidate"] == no["candidate"] != 0
    assert yes["status"] == "REFIT" and yes["sessions"] == 1
    assert len(yes["search"]) == 8 and yes["confirmation"] != yes["selection"]
    assert no["status"] == "RETAIN" and bad["body"]["network"] == base["body"]["network"]
    assert (
        online.predict(good, 10.0, 100)["predictions"]["network"]
        < 0
        < online.predict(old, 10.0, 100)["predictions"]["network"]
    )


def test_tuning_disallows_changes_and_split_leakage():
    v, rows = sample_model([0.01, 0.02])
    assert online.tune_development(v, rows) == v
    v, rows = sample_model([0.01, 0.02, 0.03])
    with pytest.raises(ValueError, match="TUNING_SPLIT"):
        online.tune_development(v, [*rows[:2], ("2", 4, *rows[-1][2:])])
    with pytest.raises(ValueError, match="TUNING_HEAD"):
        online.tune_development(v, [*rows[:2], (*rows[-1][:4], 0.09, rows[-1][-1])])


def test_complete_exit_chains(monkeypatch):
    sel = research.selection
    names = ["follow", "close", "other"]
    p = dict(learning=dict(models=sealed(dict(methods=names))))
    events = [dict(kind="EXIT", decision=str(i)) for i in range(3)]
    row = dict(
        session="s",
        primary=dict(status="MEASURED", decision="1", turn_minus_close="-1"),
        execution_coverage=dict(reached=2, filled=2, changed=True),
        costs=dict(arms=dict(baseline=dict(net="2"), candidate=dict(net="3"))),
    )
    ctx = dict(
        report=sealed(row),
        tape=sealed(dict(events=events)),
        regime="early",
        captures={},
        continuations={},
        predictions={},
    )
    for i, v in enumerate(["TURN", "CLOSE", "PAUSED"]):
        bucket = ctx["captures"] if i < 2 else ctx["continuations"]
        bucket[str(i)] = sealed(dict(decision=str(i), choices=dict(baseline="TURN", candidate=v)))
        ctx["predictions"][str(i)] = dict(
            status="FROZEN",
            side="LONG" if i == 1 else "SHORT",
            expected_net_quote=dict.fromkeys(names, "0"),
            choices=dict(follow="TURN", close="TURN" if i == 0 else "CLOSE", other="CLOSE"),
        )
    monkeypatch.setattr(sel, "capture", lambda p, c, e: c["predictions"][e["decision"]])
    score = sel.score(p, ctx)
    assert score["status"] == "UNMATCHED_PATH" and score["exit_count"] == 3
    assert score["sides"] == ["SHORT", "LONG", "SHORT"]
    obs = score["observations"]
    assert obs["follow"]["terminal_net"] == "2" and obs["close"]["terminal_net"] == "3"
    assert obs["other"]["terminal_net"] is None
    assert obs["close"]["path"] == ["TURN", "CLOSE", "PAUSED"]
    ctx["predictions"]["0"]["choices"]["other"] = "TURN"
    assert sel.score(p, ctx)["status"] == "PAIRED"
    ctx["report"] = sealed(dict(row, execution_coverage=dict(reached=2, filled=1, changed=True)))
    assert sel.score(p, ctx)["status"] == "UNMEASURED"
    ctx["continuations"].clear()
    with pytest.raises(ValueError, match="EXIT_CHAIN"):
        sel.score(p, ctx)


def future(old, n):
    draft = deepcopy(old)
    draft.pop("learning", None)
    draft.pop("purpose", None)
    draft["family"] = digest("new")
    w = at.signed.study.prior.window
    ns = 10**9
    r = draft["request"]
    r["issued_ns"] = 7000 * ns
    r["expiry_ns"] = (7300 + 200 * n) * ns
    r["windows"] = [w(101 + 2 * i, 7200 + 200 * i) for i in range(n)]
    r["design"]["capacity"] = n
    draft["calendar"] = [
        dict(shadow=w(100 + 2 * i, 7100 + 200 * i), funding_due=7235 + 200 * i, end=7282 + 200 * i)
        for i in range(n)
    ]
    return draft


def test_replan_to_fresh_draft(tmp_path, monkeypatch):
    class Plain(Prevent):
        def enroll(self):
            self.p.pop("purpose")
            at.signed.SignedSeries.enroll(self)

    s = Plain(tmp_path, monkeypatch)
    with pytest.raises(Halt):
        s.sample(monkeypatch, at.prior.proof.__wrapped__())
    report = loop.study_research(**address(s))
    n = report["body"]["agenda"]["body"]["allocation"]["total"]
    args = dict(previous=address(s), base=None, store=None, scope=None)
    draft = future(s.p, n)
    new = loop.study_prepare_followup(draft, **args)
    assert "research_parent" not in draft and "sha256" not in new
    assert new["research_parent"] == research.parent(s.p, s.head, report)
    with control.store.reader(s.root) as db:
        control._check_parent(db, new, s.d, s.d.identity)
        broken = deepcopy(new)
        broken["research_parent"]["experiment"] = digest("fake")
        with pytest.raises(ValueError, match="RESEARCH_PARENT"):
            control._check_parent(db, broken, s.d, s.d.identity)
    with pytest.raises(ValueError, match="CAPACITY"):
        loop.study_prepare_followup(future(s.p, n - 1), **args)
    forged = deepcopy(draft)
    forged["request"]["risk_policy"] = digest("other")
    with pytest.raises(ValueError, match="POLICY"):
        loop.study_prepare_followup(forged, **args)
    draft["request"]["windows"][0]["data"] = s.p["calendar"][1]["shadow"]["data"]
    with pytest.raises(ValueError, match="REUSE"):
        loop.study_prepare_followup(draft, **args)
    # Only the test issuers supply a new mandate and sufficient guarantee duration.
    end = new["request"]["expiry_ns"]
    terms = s.d.get("guarantees", s.rule["guarantee"])["terms"]["body"]
    replacement = sealed(dict(terms, coverage=dict(terms["coverage"], through_ns=end)))
    ref = replacement["sha256"]
    rule = sealed(dict(s.rule, through_ns=end, guarantee=ref))
    new["rule"] = rule["sha256"]
    key = digest(new)
    s.issue("rules", new["rule"], rule)
    s.issue("guarantees", ref, dict(status="VALID", terms=replacement))
    s.issue(
        "coverage",
        ref,
        dict(s.coverage, terms=ref, limits=replacement["body"]["coverage"], through_ns=end),
    )
    s.issue("programs", key, sealed(new))
    s.issue("orders", key, dict(s.order, study=key, reviewer=new["reviewer"], through_ns=end))
    status = dict(s.status, terms=ref, study=key, expires_ns=end)
    s.latest = digest(status)
    s.issue("status", key, status)
    s.clock[0] = 7000
    ack = loop.study_step(s.root, expected=None, trusted_program=key, directory=s.d)
    assert n > 512 and ack["step"] == "REGISTER"
    assert ack["preflight"]["body"]["decision"] == "ELIGIBLE_FOR_REVIEW"
    with control.store.reader(s.root) as db:
        assert db.execute(
            "SELECT study FROM used_v1 WHERE kind='followup' AND value=?", (report["sha256"],)
        ).fetchone() == (key,)


def selection_fixture():
    # Numerical control with two regimes. No issuer or original market data.
    previous, original, rows, _ = at.prior.panel()
    request = at.signed.study.t.economic_mandate(regimes=("early", "late"))
    request.update(previous["body"]["request"])
    request["design"]["capacity"] = len(rows)
    methods = previous["body"]["methods"]
    methods["uncertainty_method"]["economics"]["alpha"] = "1/520"
    plan = sealed(dict(request=request, methods=methods))
    models = sealed(
        dict(
            methods=list(online.METHODS),
            training=digest("sample"),
            runs=["r"],
            versions={k: sealed(dict(count=3)) for k in ("LONG", "SHORT")},
        )
    )
    program = dict(request=request, learning=dict(models=models))
    items = []
    for i, (r, o) in enumerate(zip(rows, original["body"]["observations"], strict=True)):
        r.update(
            forecast=digest(["test", i]),
            exit_count=1,
            missing=[],
            sides=["LONG"],
            models=models["sha256"],
        )
        x = o["body"]
        arms = x["accounts"]["arms"]
        for a in arms.values():
            a.update(before_fees_and_funding=a["net"], fees="0", funding="0")
        items.append(
            sealed(
                dict(
                    x,
                    index=i,
                    plan=plan["sha256"],
                    net=str(Q(arms["candidate"]["net"]) - Q(arms["baseline"]["net"])),
                    coverage=dict(reached=1, filled=1, changed=True),
                )
            )
        )
    panel = sealed(
        dict(original["body"], plan=plan["sha256"], observations=items, blocks=len(items))
    )
    return program, plan, panel, rows, models


def test_replication_state_machine():
    program, plan, panel, rows, models = selection_fixture()
    action = panel["body"]["next_step"]
    result = research.selection.select(plan, panel, rows, models, True)

    def conclude():
        return research.conclude(program, plan, panel, rows, action, result, True)["body"]

    first = conclude()
    assert first["winners"] == dict(early="sgd", late="adaptive")
    assert first["disposition"] == "REPLICATE"
    assert (
        first["agenda"]["body"]["experiments"][0]["body"]["hypothesis"] == "INDEPENDENT_REPLICATION"
    )
    prior = research.selection.proposal(digest(program), digest("head"), 1, result)
    program["learning"]["predecessor"] = prior
    assert conclude()["disposition"] == "REPLICATED"
    prior["by_regime"]["early"] = "ols"
    failed = conclude()
    assert failed["disposition"] == "WITHDRAW_PROPOSAL"
    assert failed["withdrawn"] == result["sha256"] and not failed["productive_apply_authorized"]
    with pytest.raises(ValueError, match="SELECTION"):
        research.conclude(program, plan, panel, rows, action, sealed({}), True)


def test_grid_endpoints():
    grid = research.criteria.economics.GRID
    assert research._zero_count(0, Q(1, 2)) is None
    assert research._zero_count(grid // 2, Q(1, 8)) == 3
    assert research._zero_count(1, Q(1, 10)) > 16384


def test_signed_reversal_after_closure(tmp_path, monkeypatch):
    """The second reversal is witnessed even when only the reference trades."""
    t = at.signed

    class Double(at.Witnessed):
        def enroll(self):
            value = self.a.get("guarantees", self.rule["guarantee"])
            terms = value["terms"]["body"]
            self.rule["max_exits"] = 2
            proof = sealed(dict(terms, coverage=dict(terms["coverage"], max_exits=2)))
            self.rule["guarantee"] = proof["sha256"]
            self.owner("guarantees", proof["sha256"], dict(status="VALID", terms=proof))
            super().enroll()

    native = t.study.native
    setup = native.setup
    monkeypatch.setattr(native, "setup", lambda *a, **kw: setup(*a, at=420, **kw))
    s = Double(tmp_path, monkeypatch)
    run, data, _ = s.sample(monkeypatch, at.prior.proof.__wrapped__())
    run.clock[0] = 480
    ctx = s.adapter.ack["context"]
    assert research.selection.closed_at(ctx) == "EXIT"
    event = deepcopy(ctx["prefix"][-1])
    event.update(
        kind="EXIT",
        decision="BACK",
        known=480,
        at=481,
        expires=481,
        target="1",
        mark="107",
        book=dict(bids=[["106", "4"]], asks=[["108", "7"]]),
        parents=ctx["parents"],
        funding=None,
        forecast=None,
    )
    event["guards"]["baseline"].update(
        decision="BACK", position="-1", target="1", known=480, expires=481
    )
    ref = t.study.archive(s.a, "scheduled-105-s5", 480, 0, event)
    s.frame = event
    s.market(ref)
    s.adapter.before("EXIT", "BACK", "1")
    assert not s.adapter.failure, (s.adapter.failure, s.adapter.ack["action"])
    ctx = s.adapter.ack["context"]
    assert set(ctx["captures"]) == {"EXIT"} and set(ctx["continuations"]) == {"BACK"}
    assert ctx["predictions"]["BACK"]["status"] == "NO_SIDE_HISTORY"
    fill = dict(
        instrument_id="TEST",
        quantity="2",
        mark_price="107",
        fill_price="108",
        notional="216",
        fee=".216",
        slippage_cost="2",
        side="BUY",
        event_time_unix=480.1,
    )
    result = dict(
        status="NET_REVERSAL_BOOKED",
        decision_id="BACK",
        lane_id="LANE_5",
        authority="NONE",
        orders_sent=0,
        permits_created=0,
        fill=fill,
        accounting_output_digest=digest(fill),
        previous_episode_id="next",
        current_contracts="-1",
        target_contracts="1",
    )
    plan = dict(source_hashes=s.snap["hashes"], decision_id="BACK")
    t.study.put(s.d.receiver / ref["session"] / "reversals" / "next.json", dict(result, plan=plan))
    file = t.paper._path(s.d.receiver, ref)
    t.study.put(file, result)
    s.adapter.after(file)
    run.clock[0] = 481
    s.frame = data["tape"]["body"]["events"][-1]
    ref = data["archive"][-1]
    s.market(ref)
    file = t.paper._path(s.d.receiver, ref)
    t.study.put(file, dict(status="WAIT", decision_id="FINAL_HOLD", source_hashes=s.snap["hashes"]))
    s.adapter.after(file)
    run.clock[0] = 484
    s.adapter.finish()
    ack = s.adapter.ack
    assert not s.adapter.failure, (s.adapter.failure, ack["action"])
    row = ack["comparison"]["body"]["latest"]
    assert row["paths"] == dict(baseline=["TURN", "TURN"], candidate=["CLOSE", "PAUSED"])
    assert row["common"] == 1 and row["exit_count"] == 2
    assert row["missing"] == [dict(decision="BACK", side="LONG", reason="NO_SIDE_HISTORY")]
    assert row["status"] == "UNMATCHED_PATH"
