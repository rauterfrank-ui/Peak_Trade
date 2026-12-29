from decimal import Decimal as D

import pytest

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_flat_paper_v1 as paper
from src.learning import stunde_null_flat_v1 as x
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    UP_PAPER_ARCHIVED_SLOT2,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import C1, UP_PAPER_SLOT, _market


def build(root, lane, limit="100"):
    slot = UP_PAPER_SLOT if lane == 5 else UP_PAPER_ARCHIVED_SLOT2
    shift = 300 if lane == 5 else 0

    def sample(i, price):
        m = _market(i + shift, slot=slot, price=price)
        return originals.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06)

    names = [f"scheduled-{17001 + i + shift}-s{lane}" for i in range(7)]
    data = {}
    base = D(".2") if lane == 5 else D(".035")
    for i, rate in enumerate([".03", ".02", "-.1"]):
        data[names[i]] = [sample(i * 36, base), sample(i * 36 + 31, base * (1 + D(rate)))]
    for i, name in enumerate(names[3:]):
        data[name] = [
            sample(
                112 + i * 40 + j,
                (D(".2032") + D(".0018") * min(2, j))
                if lane == 5
                else (D(".03350") + D(".00030") * min(2, j)),
            )
            for j in (0, 1, 2, 3, 33)
        ]
    plan = originals.register(
        data[names[0]][0].market,
        revision="f" * 40,
        side="BUY",
        minutes=1,
        registered=C1 + 2 * shift,
        holdout=C1 + 280 + 2 * shift,
        max_lag=3,
        limit=D(limit),
        development=names[:3],
        comparison=names[3:5],
        replication=names[5:],
        minimum_delta=D("0"),
        max_drawdown=D(1),
        uncertainty=D(2),
    )
    key = originals.retain(root / "plan.json", plan)
    anchors = {k: originals.tape_key(k, t) for k, t in data.items()}
    return key, plan, data, anchors


def source_rows(p, t):
    sources = {}
    for name, samples in t.items():
        run = x.start.journal.Run(
            int(name.split("-")[1]), p["revision"], int(samples[0].market.market_event_unix) - 1, 1
        )
        sources[name] = dict(
            profile=p["market"],
            mode="schedule",
            run=run.id,
            revision=run.sha,
            created=run.created,
            attempt=run.attempt,
            identity=run.identity(),
        )
    return sources


def prepare(root, lane, limit):
    key, p, t, a = build(root, lane, limit)
    registration = x.sealed(
        dict(
            schema=x.VERSION,
            authority="NONE",
            lane=f"LANE_{lane}",
            profile=p["market"],
            revision=p["revision"],
            plan=key,
        )
    )
    sources = source_rows(p, t)
    stamp = paper.compare(root, key, t, anchors=a)
    evidence = x.sealed(
        dict(
            authority="NONE",
            registration=registration["sha256"],
            sources=sources,
            tapes=a,
            comparison=stamp,
        )
    )
    return t, dict(
        registration=registration,
        registration_pin=registration["sha256"],
        evidence=evidence,
        evidence_pin=evidence["sha256"],
    )


@pytest.mark.parametrize("lane,limit,opened", [(2, "72", True), (5, "2", False)])
def test_original_and_comparison(tmp_path, lane, limit, opened):
    root = tmp_path.resolve()
    tapes, opts = prepare(root, lane, limit)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    result = x.audit(root, tapes, **opts)
    ledger = x.read(result, result["sha256"])
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert ledger["lane"] == f"LANE_{lane}" and ledger["authority"] == "NONE"
    assert ledger["training_allowed"] is False and ledger["realized_pnl"] is None
    assert len(ledger["development"]) == 3 and len(ledger["measurements"]) == 4
    assert [w["phase"] for w in ledger["measurements"]] == ["comparison"] * 2 + ["replication"] * 2
    for w in ledger["measurements"]:
        assert w["choices"] == ["ENTER", "WAIT"] and w["quantity"] == limit
        assert w["versions"] == ledger["versions"] and w["training_target"] is False
        assert w["status"] == "MEASURED" and w["start"] < w["due"] <= w["observed"] <= w["known"]
        assert D(w["hypothetical_net_quote"]) == D(w["gross_quote"]) - D(w["cost_quote"])
        assert w["versus_flat"] == "AVOIDED_LOSS"
    for i in range(0, 20, 5):
        seq = [r["arms"] for r in ledger["events"][i : i + 5]]
        assert [r["before"]["effect"] for r in seq[:2]] == ["NO_ACTION", "OBSERVE"]
        assert all(r["wait"]["effect"] == "WAIT" for r in seq)
        b, a = seq[2]["before"], seq[2]["after"]
        assert b["terminal"] == a["terminal"] == "REJECTED_ENTRY"
        assert a["effect"] == "WAIT" and not a["fill"]
        if opened:
            assert b["effect"] == "SIMULATED_OPEN" and seq[3]["before"]["effect"] == "HOLD"
        else:
            assert b["effect"] == "NO_FILL" and b["blocked"] == ["QUANTITY_RECHECK_REQUIRED"]
    first = root / (next(iter(tapes)) + ".start")
    first.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        x.audit(root, tapes, **opts)
    assert not first.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "manual",
        "foreign",
        "mode",
        "lane",
        "missing",
        "wrong_tape",
        "revision",
        "late_start",
        "identity",
        "profile",
    ],
)
def test_foreign_or_unbound_input(tmp_path, fault):
    root = tmp_path.resolve()
    key, p, t, a = build(root, 2)
    name = next(iter(t))
    sources = source_rows(p, t)
    run = x.start._source(sources[name])
    reg = dict(
        authority="NONE", plan=key, profile=p["market"], revision=p["revision"], lane="LANE_2"
    )
    assert x._calendar(p, reg, t, dict(sources=sources, tapes=a, authority="NONE")) == "LANE_2"
    s = sources[name]
    if fault == "manual":
        manual = x.start.journal.Run(x.start.journal.MANUAL_BASE + 1, run.sha, run.created, 1)
        s.update(run=manual.id, identity=manual.identity())
    elif fault == "foreign":
        s.update(profile="a" * 64)
    elif fault == "mode":
        s.update(mode="manual")
    elif fault == "lane":
        reg.update(lane="LANE_5")
    elif fault == "missing":
        del t[name]
    elif fault == "wrong_tape":
        a[name] = "0" * 64
    elif fault == "revision":
        s.update(revision="b" * 40)
    elif fault == "late_start":
        s.update(created=C1 + 200)
    elif fault == "identity":
        s.update(identity="manual")
    else:
        reg.update(profile="a" * 64)
    with pytest.raises(ValueError, match="STUNDE_NULL_FLAT_(PROFILE|INVENTORY|SOURCE|TAPE)"):
        x._calendar(p, reg, t, dict(sources=sources, tapes=a, authority="NONE"))


@pytest.mark.parametrize(
    "start,book,reason",
    [
        (11, "b", "OVERLAP"),
        (12, "b", "OVERLAP"),
        (13, "a", "REUSED_BOOK"),
        (float("nan"), "b", "TIME"),
    ],
)
def test_cross_group_independence(start, book, reason):
    first = dict(start=10, known=12, book="a" * 64, group=1)
    second = dict(start=start, known=15, book=book * 64, group=2)
    with pytest.raises(ValueError, match=reason):
        x.independent([first, second])


def test_late_development_is_not_zero(tmp_path):
    root = tmp_path.resolve()
    _, p, t, _ = build(root, 2)
    p["target"]["max_lag"] = 0
    for name in p["development"]:
        receipt, _ = originals.observation_from_points(p, name, [s.evidence() for s in t[name]])
        originals.retain(root / (name + ".observation"), receipt)
    rows = x._development(root, p, t)
    assert all(
        r["status"] == "UNMEASURED" and r["reason"] == "LATE" and "book" not in r for r in rows
    )


def test_no_assumption_from_silence():
    assert x._action(dict(status="OTHER", fill=None), False)["effect"] == "UNRESOLVED"
    with pytest.raises(ValueError, match="HOLD"):
        x._action(dict(status="HOLD", fill=None), False)
    with pytest.raises(ValueError, match="NO_FILL"):
        x._action(dict(status="FLAT", decision="enter_short", fill=None), False)


def test_no_authority_or_active_capture(tmp_path, monkeypatch):
    record = x.sealed(
        dict(
            schema=x.VERSION,
            register=x.start.REGISTER,
            authority="LIVE",
            archive="a" * 64,
            tests="a" * 64,
            n1="a" * 64,
            matrix="a" * 64,
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        x.project(b"", record, report_pin=record["sha256"])
    monkeypatch.setattr(x.capture, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="OFFLINE"):
        x.audit(tmp_path, {}, registration={}, registration_pin="", evidence={}, evidence_pin="")


def test_unequal_terms_are_not_paired():
    def arm(q):
        prediction = dict(
            card_version="card",
            card=dict(
                body=dict(
                    quantity_contracts=q, decision_unix=100, side="BUY", costs_quote="1", inputs={}
                )
            ),
        )
        return dict(original_source="same", prediction=prediction)

    item = x._measurement(
        {}, "session", "comparison", 0, dict(before=arm("1"), after=arm("2")), [], {}
    )
    assert item["status"] == "UNPAIRED" and "hypothetical_net_quote" not in item


def test_pending_is_not_a_completed_opportunity(tmp_path):
    _, p, t, _ = build(tmp_path.resolve(), 5)
    name = p["comparison"][0]
    at = t[name][0].reviewed
    prediction = dict(
        session=name,
        plan=p["target"],
        model="model",
        authority="NONE",
        choice="WAIT",
        card_version="v",
        card=dict(
            body=dict(
                quantity_contracts="1", decision_unix=at, side="BUY", costs_quote="1", inputs={}
            )
        ),
    )
    row = dict(original_source="same", prediction=prediction)
    arm = dict(opportunities=[], pending=[originals.digest(prediction)])
    m = x._measurement(
        p, name, "comparison", 0, dict(before=row, after=row), t[name], dict(before=arm, after=arm)
    )
    assert (
        m["status"] == "UNMEASURED"
        and m["reason"] == "PENDING"
        and "hypothetical_net_quote" not in m
    )


def test_tampered_packet_rejected(tmp_path):
    p = x.sealed(dict(plan="initial"))
    p["body"]["plan"] = "changed"
    with pytest.raises(ValueError, match="SEAL"):
        x.audit(
            tmp_path, {}, registration=p, registration_pin=p["sha256"], evidence={}, evidence_pin=""
        )
