"""Step 14. Synthetic packet clocks, forecasts and economic outcomes."""

from copy import deepcopy
from decimal import Decimal as D

import pytest

from src.experiments import double_play_forecast_v1 as study


def packet(t, spread=2, ratio=2, size=1):
    return dict(
        session="s",
        instrument="I",
        currency="USD",
        decision=str(t),
        episode="e" + str(t),
        old=str(-size),
        target=str(size),
        unit="2",
        mark="50",
        fee_rate="0.001",
        trigger_cm=str(ratio),
        trigger_distance="1",
        trigger=t - 3,
        observed=t,
        spread_bps=str(spread),
        book_time=t - 1,
        book="b",
        funding_deadline=99999,
    )


def point(t, net, *, known=None, status="MEASURED", **features):
    p = packet(t, **features)
    fill = t + 1
    case = dict(
        status="COMMON_EXIT", divergence=None, packet=p, decision=p["decision"], fill_cutoff=fill
    )
    source = dict(
        role="EXIT",
        cohort="COMMON_EXIT",
        stamp=fill,
        windows={},
        book_sha256="b",
        book=t - 1,
        deadline=p["funding_deadline"],
        counter=p["trigger_cm"],
        distance=p["trigger_distance"],
        **{k: p[k] for k in ("decision", "observed", "episode", "old", "target", "mark")},
    )
    targets = []
    for h in study.signal.dp.HORIZONS:
        end = fill + h
        receipt = known if known is not None else end + 1
        target = dict(
            decision=str(t),
            observed=t,
            fill=fill,
            horizon_seconds=h,
            window_status=status,
            side="LONG" if int(p["target"]) > 0 else "SHORT",
            nominal=str(abs(int(p["target"])) * 100),
        )
        w = dict(target_time=end, status=status)
        if status == "MEASURED":
            outcome = dict(
                known_at=receipt, end="end" + str(t), turn_minus_exit=str(net), exit_minus_hold="1"
            )
            target.update(outcome)
            w.update(
                outcome,
                book_time=end,
                receipt=receipt,
                turn_minus_recorded="0",
                turn_minus_hold=str(net + 1),
                flows=dict(S="0", H="-1", U=str(net), G=str(net)),
            )
        targets.append(target)
        source["windows"][str(h)] = w
    return case, source, targets


def run(*items):
    return study.timeline(
        [x[0] for x in items], [x[1] for x in items], [x[2][1] for x in items], 60
    )


def test_same_instant_not_available_and_no_future_feature():
    before = point(10, 4, known=100)
    current = point(100, -2)
    a = run(before, current, point(200, 20))
    b = run(point(10, -100, known=100), point(100, 999), point(200, 1))
    assert a[1]["choices"]["base"]["comparison"] == "NO_HISTORY"
    assert a[1]["frozen"] == b[1]["frozen"]
    assert a[2]["frozen"] != b[2]["frozen"]
    c = run(before, current, point(200, -900))
    assert c[2]["frozen"] == a[2]["frozen"]
    assert c[2]["choices"] == a[2]["choices"]
    assert c[2]["scores"] != a[2]["scores"]


def test_normalized_with_zeros_and_conditional_means():
    rows = run(point(10, 8, size=2), point(100, -1), point(200, 0), point(300, -2, size=3))
    model = rows[-1]["frozen"]["body"]["models"]["base"]
    f = model["fit"]
    assert (f["n"], f["positive"], f["negative"], f["zero"]) == (3, 1, 1, 1)
    assert f["probability"] == 1 / 3 and D(f["expected_quote"]) == 3
    assert (D(f["gain_fraction"]), D(f["loss_fraction"])) == (D(".04"), D("-.01"))
    assert [D(x) for x in f["leave_one_out_quote"]] == [D("-1.5"), D("6")]
    assert model["forecast"]["training_known_at"] == 262
    assert model["forecast"]["frozen_at"] == 300
    assert rows[-1]["choices"]["base"]["comparison"] == "SAME"
    assert D(rows[-1]["scores"]["base"]["brier"]) == (D(1) / 3) ** 2
    assert D(rows[-1]["scores"]["base"]["absolute_error"]) == 5


@pytest.mark.parametrize(
    "prior,net,choice,missed,avoided",
    [(0, 5, "CLOSE", 5, 0), (-1, -2, "CLOSE", 0, 2), (1, 0, "TURN", 0, 0)],
)
def test_real_consumer_reads_value_and_no_fallback(
    monkeypatch, prior, net, choice, missed, avoided
):
    original = study.reopening.compare_choice
    seen = []

    def record(case, *, forecast):
        seen.append(deepcopy(forecast))
        return original(case, forecast=forecast)

    monkeypatch.setattr(study.reopening, "compare_choice", record)
    _, r = run(point(10, prior), point(100, net, spread=3))
    assert seen[:4] == [None] * 4
    assert D(seen[4]["expected_net_quote"]) == prior
    assert seen[5] is None
    assert r["choices"]["spread"]["comparison"] == "NO_GROUP"
    assert r["choices"]["base"]["candidate"] == choice
    score = r["scores"]["base"]
    assert D(score["missed_gain"]) == missed and D(score["avoided_loss"]) == avoided
    assert D(score["delta"]) == avoided - missed
    assert r["frozen"]["body"]["models"]["base"]["fit"]["leave_one_out_quote"] is None


def test_individual_and_joint_groups_cut_on_prior_only_equality_in_lower_group():
    r = run(point(10, -4, spread=1, ratio=3), point(100, 2, spread=3, ratio=1), point(200, 5))[-1]
    fits = {k: v["fit"] for k, v in r["frozen"]["body"]["models"].items()}
    assert fits["base"]["parents"] == ["10", "100"]
    assert fits["spread"]["parents"] == ["10"]
    assert fits["scope"]["parents"] == ["100"]
    assert fits["both"]["status"] == "NO_GROUP"
    assert fits["both"]["boundaries"] == {"spread_bps": "2", "cm_over_d": "2"}
    assert r["choices"]["scope"]["candidate"] == "TURN"
    assert r["choices"]["base"]["candidate"] == "CLOSE"


@pytest.mark.parametrize("reason", ["LATE", "END", "BLOCKED", "DEPTH", "FUNDING_UNRESOLVED"])
def test_missing_windows_remain_unscored_and_do_not_train(reason):
    rows = run(
        point(10, -2), point(100, 999, status=reason), point(200, -1, size=-1), point(300, 3)
    )
    assert not rows[1]["scores"] and rows[1]["choices"]["base"]["candidate"] == "CLOSE"
    assert rows[2]["choices"]["base"]["candidate"] is None
    assert rows[3]["frozen"]["body"]["models"]["base"]["fit"]["parents"] == ["10"]
    summary = study.summarize(rows)
    assert summary["windows"][reason] == 1
    assert summary["comparisons"]["base"]["paired"]["coverage"] == "0.25"


def test_identical_paired_roster_and_strict_nonoverlap():
    rows = run(point(10, 1), point(100, -1, known=200), point(200, -1), point(300, 2, ratio=9))
    summary = study.summarize(rows)
    assert summary["common"]["paired"]["decisions"] == ["100", "200"]
    assert summary["common"]["nonoverlapping"]["decisions"] == ["100"]
    assert summary["comparisons"]["spread"]["paired"]["decisions"] == ["100", "200", "300"]
    assert summary["comparisons"]["scope"]["paired"]["decisions"] == ["100", "200"]
    for m in summary["common"]["paired"]["metrics"].values():
        assert m["n"] == 2 and m["means"]["brier"] == "1"
        assert m["calibration"] == [dict(predicted="1", n=2, positive=0, observed="0")]
    assert summary["comparisons"]["base"]["first_vs_always"] == "300"


@pytest.mark.parametrize(
    "key,value",
    [
        ("trigger_distance", "0"),
        ("spread_bps", "-1"),
        ("target", "0"),
        ("mark", "NaN"),
        ("unit", "0"),
        ("book_time", 101),
        ("trigger", 101),
        ("trigger_cm", "0.1"),
    ],
)
def test_bad_pre_fill_value(key, value):
    p = packet(100)
    p[key] = value
    with pytest.raises(ValueError, match="PACKET"):
        study.inputs(p)


@pytest.mark.parametrize(
    "key,value",
    [
        ("known", 100),
        ("decision", "100"),
        ("horizon_seconds", 30),
        ("session", "other"),
        ("instrument", "other"),
        ("currency", "USDT"),
        ("side", "SHORT"),
    ],
)
def test_wrong_training_parent(key, value):
    entry = study.inputs(packet(100))
    x = dict(study.inputs(packet(10)), horizon_seconds=60, known=72, net_fraction=D(0))
    x[key] = value
    with pytest.raises(ValueError, match="PREFIX"):
        study.freeze(entry, 60, [x])


def test_mutation_between_freeze_and_read_is_rejected():
    cur = point(100, -2)
    r = run(point(10, 2), cur)[-1]
    r["frozen"]["body"]["models"]["base"]["forecast"]["expected_net_quote"] = "-1"
    with pytest.raises(ValueError, match="FREEZE"):
        study.consume(cur[0], r["frozen"])


def fixture():
    items = [point(10, -2), point(300, 3)]
    cases, sources, targets = zip(*items)
    common = dict(session="s", revision="r", instrument="I", currency="USD")
    split = dict(
        **common,
        development=["10", "300"],
        excluded=[],
        decision_cutoffs=[dict(decision=str(t), observed=t, fill=t + 1) for t in (10, 300)],
    )
    original = dict(**common, cases=list(cases))
    pair = dict(
        split=split,
        review_ref="rev",
        arms={k: dict(experiment_id=k) for k in ("baseline", "candidate")},
    )
    reg = dict(
        session="s",
        review="rev",
        baseline="baseline",
        candidate="candidate",
        development=["10", "300"],
        excluded=[],
        disposition="DIAGNOSTIC_ONLY",
    )
    session = dict(
        **common,
        unit="2",
        fee_rate="0.001",
        registration=reg,
        rows=list(sources),
        targets=targets[0] + targets[1],
    )
    return original, session, pair


def test_all_horizons_and_readback_reject_resealed_change():
    result = study.evaluate(*fixture())
    for h in ("30", "60", "180"):
        rows = result["horizons"][h]["rows"]
        assert rows[1]["choices"]["base"]["comparison"] == "DIFFERENT"
        assert rows[1]["frozen"]["body"]["training"][0]["horizon_seconds"] == int(h)
    body = dict(sessions=[result])
    expected = dict(body=body, sha256=study.digest(body))
    saved = deepcopy(expected)
    assert study.read_report(saved, expected, expected["sha256"])["authority"] == "NONE"
    saved["body"]["sessions"][0]["horizons"]["60"]["rows"][1]["choices"]["base"]["candidate"] = (
        "TURN"
    )
    saved["sha256"] = study.digest(saved["body"])
    with pytest.raises(ValueError, match="READBACK"):
        study.read_report(saved, expected, saved["sha256"])


@pytest.mark.parametrize(
    "field",
    [
        "cohort",
        "fee_rate",
        "review",
        "book",
        "session",
        "time",
        "target",
        "nominal",
        "outcome",
        "coverage",
        "receipt",
        "duplicate",
        "veto",
    ],
)
def test_conflicting_lineage_rejected(field):
    original, s, pair = fixture()
    if field == "cohort":
        s["rows"][0]["cohort"] = "EXIT_VETO"
    elif field == "fee_rate":
        s["fee_rate"] = "0"
    elif field == "review":
        s["registration"]["review"] = "other"
    elif field == "book":
        s["rows"][1]["book_sha256"] = "other"
    elif field == "session":
        s["session"] = "other"
    elif field == "time":
        pair["split"]["decision_cutoffs"][0]["fill"] = 12
    elif field == "target":
        s["targets"][1]["side"] = "SHORT"
    elif field == "nominal":
        s["targets"][0]["nominal"] = "1000"
    elif field == "outcome":
        s["rows"][1]["windows"]["60"]["flows"]["U"] = "99"
    elif field == "coverage":
        s["targets"].pop()
    elif field == "receipt":
        s["rows"][0]["windows"]["60"]["receipt"] = 5
    elif field == "duplicate":
        s["targets"][3] = s["targets"][0]
    elif field == "veto":
        original["cases"][0]["status"] = s["rows"][0]["cohort"] = "EXIT_VETO"
    with pytest.raises(ValueError):
        study.evaluate(original, s, pair)
