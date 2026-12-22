"""Isolated learning, measurement, review and selection. No service starts."""

from copy import deepcopy
import json
import pytest
from src.experiments import double_play_online_learning_v1 as online
from src.experiments import double_play_training_evidence_v1 as training
from src.experiments import double_play_model_selection_v1 as selection
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_study_paper_v1 as signed
from tests.ops import test_double_play_forecast_loop_v1 as history
from tests.ops import test_scheduled_shadow_original_v1 as market

NS = 10**9


def test_gradients_and_cold_read():
    v = online.initial("MARK_LOG_RETURN", digest("TEST"))
    for i in range(1, 51):
        value = 0.005 if i % 2 else -0.005
        v = online.learn(v, value, value, i, digest(i))
    future = online.predict(v, 0.005, 51)
    assert future == online.predict(json.loads(json.dumps(v)), 0.005, 51)
    assert all(0 < future["predictions"][k] < 0.006 for k in ("network", "sgd", "adaptive", "ols"))
    net = v["body"]["network"]
    actual = online.gradient(net, 0.4, -0.23)
    approx = []
    for field in ("w", "b", "v", "c"):
        for i in range(1 if field == "c" else 8):

            def loss(delta):
                temp = deepcopy(net)
                if field == "c":
                    temp[field] += delta
                else:
                    temp[field][i] += delta
                return (online._forward(temp, 0.4)[0] + 0.23) ** 2 / 2

            approx.append((loss(1e-6) - loss(-1e-6)) / 2e-6)
    assert actual == pytest.approx(approx, abs=1e-9)
    with pytest.raises(ValueError, match="CUTOFF"):
        online.predict(v, 0.0, 50)
    with pytest.raises(ValueError, match="NUMBER"):
        online.learn(v, 1.0, float("nan"), 51, digest(51))
    v["body"]["network"]["c"] += 0.1
    with pytest.raises(ValueError, match="SEAL"):
        online.predict(v, 0.0, 51)


def test_adaptation_after_change():
    v = online.initial("MARK_LOG_RETURN", digest("TEST"))
    for i in range(1, 181):
        v = online.learn(v, 0.0, 0.01 if i <= 110 else -0.01, i, digest(i))
    values = online.predict(v, 0.0, 181)["predictions"]
    assert values["adaptive"] < 0 < values["ols"]
    assert values["network"] < 0 and values["sgd"] < 0


def test_original_feedback(tmp_path, monkeypatch, n1_path_reservation):
    root = tmp_path.resolve()
    fw = market.future
    args = market._case(root, monkeypatch, 1)
    first = fw._settle(*args)["online"]
    assert first == fw._settle(*args)["online"]
    assert first["training"]
    val = fw._settle(*market._case(root, monkeypatch, 2, 4))["online"]
    assert not val["training"] and val["after"] is None
    assert set(val["absolute_errors"]) == set(online.METHODS) | {"original"}
    args = market._case(root, monkeypatch, 3)
    link = fw.read_v1(root / "market-research-v1/sessions" / args[1].session(1) / "link.json")
    assert link["online"]["prediction"]["version"] == first["after"]
    assert link["online"]["checkpoint"]["body"]["count"] == 1
    assert fw._settle(*args)["online"]["after"] != first["after"]


def episode():
    p, s, t = history.sample(110, 2)
    p.update(
        instrument="TEST", session="scheduled-80-s2", old="1", target="-1", unit="1", mark="100"
    )
    s.update(old="1", target="-1", mark="100")
    t["side"] = "SHORT"
    return dict(packets=[p], sources=[s], targets=[t], group=digest("train80"))


def cohort(p):
    contract = p["development"]["body"]["spec"]["contract"]
    episodes = [episode()]
    models = training.prepare(
        episodes, contract, signed.study.prior.paper.CONTRACT.to_dict(), 295 * NS
    )
    return dict(episodes=episodes, models=models)


@pytest.fixture(scope="module")
def proof():
    return signed.proof.__wrapped__()


class Series(signed.SignedSeries):
    def enroll(self):
        self.p["learning"] = cohort(self.p)
        self.p["request"]["design"].update(variants=2, alternative=".95")
        super().enroll()


def test_signed_cohort(tmp_path, monkeypatch, proof):
    s = Series(tmp_path, monkeypatch)
    signed.complete(s, monkeypatch, proof)
    ack = s.adapter.ack
    assert ack["comparison"]["body"]["status"] == "HOLD"
    current = signed.study.c.current(s.root, program=sealed(s.p), trusted=s.key)
    assert current["comparison"] == ack["comparison"]
    with signed.study.c.store.reader(s.root) as db:
        assert selection.history(db, s.key) == [ack["comparison"]["body"]["latest"]]
    fact = next((s.d.owner / "reviews").glob("*.json"))
    row = s.d.get("reviews", fact.stem)["comparison"]
    assert row["status"] == "PAIRED"
    assert row["observations"]["zero"]["choice"] == "CLOSE"
    assert row["observations"]["sgd"]["choice"] == "TURN"
    assert len(row["observations"]) == 6
    with pytest.raises(ValueError, match="RESEARCH_HEAD"):
        signed.paper.loop.study_successor(
            s.root,
            expected=ack["head"],
            trusted_program=s.key,
            directory=s.d,
        )


def panel():
    """Only deterministic numeric fixtures, not a study approval or original evidence."""
    n = 300
    request = dict(
        design=dict(alpha=".05", variants=2, budget=1, power=".8", alternative=".9"),
        windows=list(range(2 * n)),
        regimes=["early", "late"],
        floor="0",
        max_loss="4",
    )
    axis = dict(
        threshold=".5",
        bound="4",
        gain="1",
        floor="0",
        probability_limit=".1",
        contribution_limit="1",
    )
    policy = dict(loss_support=dict(test=True), axes={"candidate": dict(axis), "delta": dict(axis)})
    methods = dict(uncertainty_method=dict(economics=policy), cost_stress=dict(extra="0"))
    models = sealed(dict(test=True))
    plan = sealed(dict(request=request, methods=methods))
    scores = []
    evidence = []
    for i in request["windows"]:
        regime = "early" if i < n else "late"
        correct = "sgd" if regime == "early" else "adaptive"
        turn = i % 5 == 0
        values = dict(CLOSE="2", TURN="3" if turn else "1")
        keys = dict(session=str(i), report=digest(i), regime=regime)
        obs = {}
        for name in online.METHODS:
            choice = "TURN" if name == correct and turn else "CLOSE"
            obs[name] = dict(
                choice=choice,
                terminal_net=values[choice],
                primary_net_vs_close=str(int(choice == "TURN")),
                absolute_error="1",
            )
        scores.append(
            dict(keys, models=models["sha256"], status="PAIRED", observations=obs, accounts=values)
        )
        evidence.append(
            sealed(
                dict(
                    keys,
                    accounts=dict(
                        arms=dict(candidate=dict(net="2"), baseline=dict(net=values["TURN"]))
                    ),
                )
            )
        )
    result = sealed(dict(next_step="REQUIRE_INDEPENDENT_ADJUDICATION", observations=evidence))
    return plan, result, scores, models


def test_regime_selection_tie_and_hold():
    plan, result, rows, models = panel()
    selected = selection.select(plan, result, rows, models, True)["body"]
    assert selected["status"] == "RESEARCH_PROPOSAL"
    assert selected["authority"] == "NONE" and not selected["productive_apply_authorized"]
    assert {k: v["winner"] for k, v in selected["by_regime"].items()} == dict(
        early="sgd", late="adaptive"
    )
    assert selection.select(plan, result, rows, models, False)["body"]["status"] == "HOLD"
    for r in rows:
        obs = r["observations"]
        obs["network"] = dict(obs["sgd" if r["regime"] == "early" else "adaptive"])
    assert selection.select(plan, result, rows, models, True)["body"]["status"] == "HOLD"
    rows[-1]["status"] = "UNMEASURED"
    assert selection.select(plan, result, rows, models, True)["body"]["status"] == "HOLD"


def test_reversal_and_risk():
    plan, result, rows, models = panel()
    for r in rows[150:300]:
        r["observations"]["sgd"] = dict(r["observations"]["zero"])
    evaluated = selection.select(plan, result, rows, models, True)["body"]["by_regime"]
    assert evaluated["early"]["winner"] is None and evaluated["late"]["winner"] == "adaptive"
    policy = plan["body"]["methods"]["uncertainty_method"]["economics"]
    policy["axes"]["candidate"]["probability_limit"] = "0.000001"
    assert (
        selection.select(sealed(plan["body"]), result, rows, models, True)["body"]["status"]
        == "HOLD"
    )
    for action in ("HOLD_NET_EXPECTATION", "STOP_RISK", "WAIT_FOR_REGISTERED_BLOCK", "EXPIRED"):
        assert (
            selection.select(plan, sealed(dict(next_step=action)), rows, models, True)["body"][
                "status"
            ]
            == "HOLD"
        )


@pytest.mark.parametrize("fault", ["reused", "missing", "amount", "order"])
def test_bad_panel(fault):
    plan, result, rows, models = panel()
    if fault == "reused":
        rows[-1] = rows[-2]
    elif fault == "missing":
        rows.pop()
    elif fault == "amount":
        rows[0]["observations"]["sgd"]["terminal_net"] = "999"
    else:
        rows.reverse()
    with pytest.raises(ValueError, match="COHORT_"):
        selection.select(plan, result, rows, models, True)


@pytest.mark.parametrize(
    "fault",
    [
        "slot5",
        "wrong_currency",
        "future",
        "reused",
        "altered",
        "late_model",
        "overlap",
        "no_budget",
    ],
)
def test_bad_cohort(tmp_path, monkeypatch, proof, fault):
    class Faulty(Series):
        def enroll(self):
            self.p["learning"] = cohort(self.p)
            c = self.p["learning"]
            batch = c["episodes"][0]
            p = batch["packets"][0]
            self.p["request"]["design"].update(variants=2, alternative=".95")
            if fault == "slot5":
                p["session"] = "scheduled-80-s5"
            elif fault == "wrong_currency":
                p["currency"] = "USDT"
            elif fault == "future":
                p["observed"] = 298
            elif fault == "reused":
                c["episodes"].append(batch)
            elif fault == "altered":
                batch["targets"][0]["turn_minus_exit"] = "100"
            elif fault == "late_model":
                c["models"]["body"]["versions"]["SHORT"]["body"]["known_ns"] = 300 * NS
            elif fault == "overlap":
                p["trigger"] = 90
                c["models"] = training.prepare(
                    c["episodes"],
                    self.p["development"]["body"]["spec"]["contract"],
                    signed.study.prior.paper.CONTRACT.to_dict(),
                    295 * NS,
                )
            elif fault == "no_budget":
                self.p["request"]["design"]["variants"] = 1
            signed.SignedSeries.enroll(self)

    s = Faulty(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="COHORT_|FORECAST_MEASUREMENT"):
        s.sample(monkeypatch, proof)


def test_selected_model_is_read_from_next_capture():
    spec = signed.study.prior.paper.CONTRACT.to_dict()
    contract = dict(spec=digest(spec), instrument="TEST", currency="USD", taker=".001")
    models = training.prepare([episode()], contract, spec, 295 * NS)
    plan, result, rows, _ = panel()
    for r in rows:
        r["models"] = models["sha256"]
    decision = selection.select(plan, result, rows, models, True)
    prior = selection.proposal(digest("study"), digest("head"), 500 * NS, decision)
    program = json.loads(json.dumps(dict(learning=dict(models=models, predecessor=prior))))
    event = dict(
        kind="EXIT",
        decision="EXIT",
        known=510,
        mark_time=510,
        book_time=510,
        mark="110",
        target="-1",
        book=dict(bids=[["109", "1"]], asks=[["111", "1"]]),
        at=511,
        expires=512,
    )
    ctx = dict(regime="early", captures=dict(EXIT=sealed(dict(captured_ns=510 * NS))))
    for phase, key in (("early", "sgd"), ("late", "adaptive")):
        prediction = selection.capture(program, dict(ctx, regime=phase), event)
        selected = prediction["selected"]
        assert selected["method"] == key
        assert selected["version"] == models["body"]["versions"]["SHORT"]["sha256"]
        assert selected["expected_net_quote"] == prediction["expected_net_quote"][key]
        assert selected["choice"] == prediction["choices"][key]
        assert selected["authority"] == "NONE"
    assert selection.capture(program, ctx, dict(event, target="1"))["selected"] is None
    with pytest.raises(ValueError, match="CLOCK"):
        selection.capture(program, ctx, dict(event, at=510))
    program["learning"]["predecessor"]["models"] = digest("other")
    with pytest.raises(ValueError, match="LINEAGE"):
        selection.capture(program, ctx, event)


def test_lost_reply_and_cold_read(tmp_path, monkeypatch, n1_path_reservation):
    root = tmp_path.resolve()
    fw = market.future
    args = market._case(root, monkeypatch, 1)
    publish = fw.feedback.publish_v1

    def interrupt(path, row):
        publish(path, row)
        raise OSError("lost response")

    with monkeypatch.context() as patch:
        patch.setattr(fw.feedback, "publish_v1", interrupt)
        with pytest.raises(OSError, match="lost response"):
            fw._settle(*args)
    assert fw._settle(*args)["online"]["training"]
    path = root / "market-research-v1" / "online-v1"
    records = list(path.glob("*/*.json"))
    assert len(records) == 1
    with monkeypatch.context() as patch:

        def reject(*args):
            raise AssertionError("fit on dispatch")

        patch.setattr(online, "learn", reject)
        market._case(root, monkeypatch, 2, 4)
    data = json.loads(records[0].read_text())
    data["body"]["after"]["body"]["network"]["c"] += 0.1
    records[0].write_text(json.dumps(data))
    with pytest.raises(ValueError, match="PACKET_DIGEST_MISMATCH"):
        market._case(root, monkeypatch, 3)


def test_unregistered_predecessor(tmp_path, monkeypatch, proof):
    class Bad(Series):
        def enroll(self):
            self.p["learning"] = cohort(self.p)
            self.p["learning"]["predecessor"] = dict(study=digest("absent"), head=digest("old"))
            self.p["request"]["design"].update(variants=2, alternative=".95")
            signed.SignedSeries.enroll(self)

    s = Bad(tmp_path, monkeypatch)
    with pytest.raises((OSError, ValueError)):
        s.sample(monkeypatch, proof)


def test_scheduled_owner_rebuild(tmp_path, monkeypatch, n1_path_reservation):
    from tests.ops import test_scheduled_double_play_v1 as regular

    s = regular._series_fixture(tmp_path, monkeypatch)
    plan = regular.study.bridge._read(s.store / "scheduled-2-s2" / regular.study.NAME)
    contract = dict(
        instrument="X", spec=digest(s.contract["contract"]), currency="USD", taker=".001"
    )
    args = dict(
        base=s.store.parent / "scheduled-test-slots-v1",
        store=s.store,
        contract=contract,
        scope=plan["batch"]["scope"],
        cutoff_ns=s.t * NS,
    )
    actual = training.from_scheduled(**args)
    assert {k: v["body"]["count"] for k, v in actual["models"]["body"]["versions"].items()} == {
        "LONG": 1,
        "SHORT": 2,
    }
    assert training.from_scheduled(**args) == actual
    raw = actual["scheduled"]
    raw[0]["model"]["arms"]["SHORT"]["samples"][0]["net"] = "999"
    with pytest.raises(ValueError, match="SCHEDULED_SAMPLE"):
        training._scheduled(raw, contract, s.t * NS)
    raw[0]["plan"]["batch"]["slot"] = 5
    with pytest.raises(ValueError, match="COHORT_SCHEDULED"):
        training._scheduled(raw, contract, s.t * NS)
