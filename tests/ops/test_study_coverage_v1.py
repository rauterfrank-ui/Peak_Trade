"""D3.5: fixed prospective windows, native credit, refusal and immutable replay."""

from copy import deepcopy
from types import SimpleNamespace
import pytest

from scripts.ops.autonomy_control_v1 import folge, termine, aufsicht
from src.experiments import double_play_research_v1 as research
from src.experiments.double_play_comparison_lock_v1 import sealed, digest
from tests.ops import test_double_play_research_v1 as fixture
from tests.ops.test_double_play_study_frame_v4 import finish_plan

NS = 10**9


def offer():
    p, ops = finish_plan()
    p["request"].update(expiry_ns=100000 * NS)
    pairs = []
    for offset in (0, 25000, 50000):
        block, w = deepcopy((p["calendar"][0], p["request"]["windows"][0]))
        for field in ("end", "funding_due"):
            block[field] += offset
        for window in (block["shadow"], w):
            for field in ("start_ns", "end_ns"):
                window[field] += offset * NS
            window.update(data=digest(window["start_ns"]), groups=[digest([window["start_ns"]])])
        pairs.append(dict(block=block, window=w))
    return dict(
        pairs=pairs, template=dict(p, calendar=[], request=dict(p["request"], windows=[]))
    ), ops


@pytest.mark.parametrize(
    "now,parent,expected",
    [
        (19 * NS - 1, 0, 20),
        (19 * NS, 0, 25020),
        (19 * NS + 1, 0, 25020),
        (2 * NS, 20100 * NS, 25020),
        (21000 * NS, 0, 25020),
        (60000 * NS, 0, None),
    ],
)
def test_strict_offer(now, parent, expected):
    packet, ops = offer()
    before = digest(packet)
    selected = termine.select(packet, 1, ops, timeout=2, now_ns=now, parent_end_ns=parent)
    assert digest(packet) == before
    assert (selected["calendar"][0]["shadow"]["start_ns"] // NS if selected else None) == expected


def test_unused_tail_cannot_hide_reuse():
    packet, ops = offer()
    packet["pairs"].append(packet["pairs"][-1])
    with pytest.raises(ValueError, match="STUDY_OFFER_REUSE"):
        termine.select(packet, 1, ops, timeout=2)


def test_tied_offer_and_reserve():
    packet, ops = offer()
    pair = deepcopy(packet["pairs"][0])
    for w in (pair["block"]["shadow"], pair["window"]):
        w.update(data=digest(["b", w["start_ns"]]), groups=[digest(["group", w["start_ns"]])])
    packet["pairs"].insert(0, pair)
    first = termine.select(packet, 1, ops, timeout=2)
    packet["pairs"].reverse()
    assert first == termine.select(packet, 1, ops, timeout=2)
    assert termine.select(packet, 1, ops, timeout=3) is None


def test_preflight_has_no_lost_deliveries(tmp_path, monkeypatch):
    s = fixture.initial(tmp_path, monkeypatch)
    report = fixture.loop.study_research(**fixture.address(s))
    need = folge.demand(report)
    assert need["unobserved"] == 31
    assert [b["status"] for b in need["coverage"]["windows"]] == ["DESIGN_REJECTED"] * 31
    assert need["coverage"]["by_regime"]["early"]["credited"] == 0


def test_break_has_exactly_one_started_block(tmp_path, monkeypatch):
    s = fixture.at.Witnessed(tmp_path, monkeypatch)
    s.sample(monkeypatch, fixture.at.prior.proof.__wrapped__())
    fixture.control.abort(s.root, s.key, s.adapter.ack["head"], "PEER_TIMEOUT")
    ack = fixture.control.current(s.root, program=sealed(s.p), trusted=s.key)
    s.head = ack["head"]
    report = fixture.loop.study_research(**fixture.address(s))
    assert ack["research"] == report
    w = folge.demand(report)["coverage"]["windows"]
    assert w[0]["status"] == "INTERRUPTED" and w[0]["reason"] == "INVALID_PEER_TIMEOUT"
    assert [b["status"] for b in w[1:]] == ["NOT_REACHED"] * 30


@pytest.mark.parametrize(
    "field,value,action",
    [
        ("independent", "UNKNOWN", "STOP_UNVERIFIED"),
        ("risk", "FAIL", "STOP_RISK"),
        ("stationarity", "UNKNOWN", "STOP_UNVERIFIED_ECONOMICS"),
    ],
)
def test_signed_veto_never_closes_direction(tmp_path, monkeypatch, field, value, action):
    a = fixture.at

    class Veto(a.Witnessed):
        def issue(self, group, key, body):
            if group == "phases":
                body = dict(body, **{field: value})
            return super().issue(group, key, body)

    s = Veto(tmp_path, monkeypatch)
    run, data, _ = s.sample(monkeypatch, a.prior.proof.__wrapped__())
    run.clock[0] = 481
    s.frame = data["tape"]["body"]["events"][-1]
    ref = data["archive"][-1]
    s.market(ref)
    path = a.signed.paper._path(s.d.receiver, ref)
    a.signed.study.put(
        path, dict(status="WAIT", decision_id="FINAL_HOLD", source_hashes=s.snap["hashes"])
    )
    s.adapter.after(path)
    run.clock[0] = 484
    s.adapter.finish()
    ack = s.adapter.ack
    s.head = ack["head"]
    assert ack["action"] == action
    report = fixture.loop.study_research(**fixture.address(s))
    demand = folge.demand(report)
    assert report == ack["research"] and demand["authority"] == "NONE"
    assert len(demand["missing_exposures"]) == 2
    table = demand["coverage"]
    assert table["by_regime"]["early"]["credited"] == 0
    assert table["windows"][0]["reason"] == action
    assert table["windows"][0]["side"] == "SHORT"
    assert table["cells"][1]["technical"] == 1 and table["cells"][1]["credited"] == 0


def test_partial_winner_is_not_a_direction_problem():
    b = dict(
        disposition="REPLICATED",
        winners=dict(early="sgd", late=None),
        outcomes=dict(missing_exposures=[]),
    )
    c = SimpleNamespace(cfg={}, snapshot=lambda: dict(task=None, research=sealed(b)))
    assert aufsicht.study_state(c, 0) == {"STUDY_NO_MODEL_WINNER"}
    b["outcomes"]["missing_exposures"] = [dict(regime="early", side="LONG")]
    assert aufsicht.study_state(c, 0) == {"STUDY_NO_MODEL_WINNER", "STUDY_UNPAIRED_DIRECTIONS"}


@pytest.mark.parametrize(
    "slot,mode",
    [
        (4, "unused"),
        (4, "prepared"),
        (4, "missing"),
        (4, "late"),
        (4, "denied"),
        (5, "unused"),
        (5, "miss"),
    ],
)
def test_receiver_evidence_survives_restart(tmp_path, monkeypatch, slot, mode):
    from tests.ops.test_double_play_study_paper_v1 import SignedSeries
    from scripts.ops.autonomy_control_v1 import (
        studien,
        forschungszeit as clock,
        ressourcen,
        lieferungen,
    )
    from scripts.ops.scheduled_test_slots_v1 import journal
    from src.experiments import double_play_study_provenance_v3 as prov
    import time
    import json

    path, mp, ns = tmp_path, monkeypatch, NS
    signed = SignedSeries(path, mp)
    p, ops = finish_plan()
    p["originals"]["packet_bytes"] = 65536
    b = p["calendar"][0]
    b["shadow"]["end_ns"] = 20000 * ns
    w = p["request"]["windows"][0]
    for k in ("start_ns", "end_ns"):
        w[k] += 12000 * ns
    for k in ("end", "funding_due"):
        b[k] += 12000
    p["request"]["expiry_ns"] = 50000 * ns
    now = [2]
    mp.setattr(time, "time", lambda: now[0])
    mp.setattr(time, "time_ns", lambda: now[0] * ns)
    from src.experiments import double_play_preregistration_v1 as registration

    mp.setattr(registration, "time_ns", lambda: now[0] * ns)
    mp.setattr(ressourcen, "inspect", lambda *a, **kw: "OK")
    q = journal.Journal(path / "jobs")
    q.initialize(3600)
    c = studien.Campaign.__new__(studien.Campaign)
    c.p = p
    c.key = digest(p)
    c.cfg = dict(operations=ops, revision="a" * 40, timeout=2)
    c.directory = signed.d
    c.schedule = termine.calendar(p, ops, timeout=2)
    row = c.schedule[slot - 4]
    first = row["first_ns"] // ns
    if slot == 5:
        assert row["last_ns"] == row["first_ns"]
    window = b["shadow"] if slot == 4 else w
    task = dict(
        step="SHADOW_BIND" if slot == 4 else "PAPER_BIND",
        block=0,
        due=True,
        slot=slot,
        window=window,
        end_ns=window["end_ns"],
    )
    if mode == "late":
        now[0] = first
    if mode == "denied":
        mp.setattr(journal.Journal, "enqueue", lambda *args, **kwargs: None)
    if mode != "missing":
        prov.supply(signed.d, p, task, "basis", None, dict(known_ns=ns), signed.sign("assessor"))

    def tick(t):
        now[0] = t
        cold = journal.Journal(q.root)
        cold.sweep()
        return clock.issue(cold, c, dict(task=task), c.cfg["revision"])

    def size():
        with q.transaction() as db:
            assert (
                db.execute("pragma integrity_check").fetchone()[0] == "ok"
                and not db.execute("pragma foreign_key_check").fetchall()
            )
            return db.execute("select count(*) from runs").fetchone()[0]

    refusal = {
        "miss": "DELIVERY_ELAPSED",
        "missing": "BASIS_MISSING",
        "late": "BASIS_LATE",
        "denied": "RESERVATION_DENIED",
    }
    if mode in refusal:
        offset = 121 if mode == "miss" else 0
        assert tick(first + offset) is None
        assert tick(first + offset + int(mode != "late")) is None
        assert size() == 0
    else:
        a = tick(first)
        assert a and tick(first + 1) == a
        if mode == "prepared":
            q.change(a, slot, "QUEUED", "PREPARING", binding=dict(started=True))
            q.change(a, slot, "PREPARING", "EXPIRED", reason="TEST_START_WINDOW_ENDED")
        new = tick(first + 3600)
        assert q.job(a, slot)["state"] == "EXPIRED"
        if new:
            assert new.id != a.id and tick(first + 3601) == new
        assert tick(first + 7200) is None and bool(new) == (slot == 4 and mode == "unused")
        assert size() == 1 + int(bool(new))
    box = path / "requests"
    box.mkdir()
    c.cfg["requests"] = str(box)
    c.directory = SimpleNamespace(receiver=q.root)
    block = dict(
        paper=digest(w),
        shadow=digest(b["shadow"]),
        status="EXPIRED_UNSTARTED",
        reason="MISSED_" + task["step"],
        step=task["step"],
    )
    report = sealed(dict(study=c.key, coverage=sealed(dict(windows=[block]))))
    ack = dict(task=None, head=digest("closed"), research=report)
    publish = lieferungen.peer.publish

    def fail(*args):
        raise OSError("lost publication")

    with mp.context() as cut:
        cut.setattr(lieferungen.peer, "publish", fail)
        with pytest.raises(OSError, match="lost publication"):
            lieferungen.close(c, ack)
    assert lieferungen.peer.publish == publish
    result = lieferungen.close(c, ack)
    assert result == lieferungen.close(c, ack)
    packet = json.loads((box / (result["address"] + ".json")).read_bytes())
    assert result["sha256"] == digest(packet["body"])
    entry = packet["body"]["slots"][slot - 4]
    if mode in refusal:
        assert [x["reason"] for x in entry["refusals"]] == [refusal[mode]]
        assert entry["delivery"] == "REFUSED" and not entry["attempts"]
    else:
        assert len(entry["attempts"]) == size()
        assert entry["attempts"][0]["expired_unused"] == (mode != "prepared")
        if new:
            assert entry["attempts"][1]["prior"] == a.id
    with q.transaction() as db:
        db.execute("UPDATE study_deliveries_v1 SET packet=replace(packet,'NONE','BAD')")
    with pytest.raises(ValueError):
        lieferungen.close(c, ack)


@pytest.mark.parametrize(
    "case,counts",
    [
        ("LONG", [300, 0, 300, 0]),
        ("SHORT", [0, 300, 0, 300]),
        ("split", [300, 0, 0, 300]),
        ("reverse", [0, 300, 300, 0]),
        ("second", [0, 300, 0, 300]),
        ("tail", [0, 300, 0, 300]),
        ("balanced", [150, 150, 150, 150]),
        ("partial", [150, 150, 150, 150]),
    ],
)
def test_one_native_pair_per_block(case, counts):
    program, plan, panel, rows, models = fixture.selection_fixture()
    seen = {"early": 0, "late": 0}
    raw = panel["body"]
    for i, x in enumerate(rows):
        phase = x["regime"]
        seen[phase] += 1
        if (
            case == "SHORT"
            or (case == "split" and phase == "late")
            or (case == "reverse" and phase == "early")
            or (case in ("balanced", "partial") and seen[phase] % 2 == 0)
        ):
            x["sides"] = ["SHORT"]
        if case in ("second", "tail"):
            common = 2 if case == "second" else 1
            x.update(
                common=common,
                exit_count=3,
                sides=["LONG", "SHORT", "LONG"] if common == 2 else ["SHORT", "LONG", "SHORT"],
            )
            raw["observations"][i] = sealed(
                dict(
                    raw["observations"][i]["body"],
                    coverage=dict(reached=common, filled=common, changed=True),
                )
            )
        if case == "partial" and phase == "late":
            for m in x["observations"].values():
                m.update(choice="TURN", terminal_net=x["accounts"]["TURN"])
    panel = sealed(raw)
    comparison = research.selection.select(plan, panel, rows, models, True)
    program["learning"]["predecessor"] = research.selection.proposal(
        digest(program), digest("head"), 1, comparison
    )
    report = research.conclude(program, plan, panel, rows, raw["next_step"], comparison, True)
    d = folge.demand(report)
    assert [v["credited"] for v in d["coverage"]["cells"]] == counts
    assert len(d["missing_exposures"]) == counts.count(0)
    assert d["adverse"] == dict(below_control=120, candidate_losses=0)
    assert d["holds"] == (
        ["NO_MODEL_WINNER"] if case == "partial" else ["UNPAIRED_DIRECTIONS"] if 0 in counts else []
    )
    assert not d["requirements"]["extend_current"]
    assert d["requirements"]["total"] == 166
    assert all(w["primary_index"] == int(case == "second") for w in d["coverage"]["windows"])


@pytest.mark.parametrize(
    "delta,change,flags,expected,credit",
    [
        (-2, True, {}, "WAIT_FOR_REGISTERED_BLOCK", 1),
        (-5, True, {}, "STOP_LOSS", 0),
        (1, False, {}, "STOP_NO_PAIRED_CHANGE", 0),
        (1, True, dict(costs="UNKNOWN"), "STOP_UNVERIFIED", 0),
    ],
)
def test_native_loss_accounting_preserves_the_original(delta, change, flags, expected, credit):
    from tests.ops import test_double_play_criteria_v1 as f

    _, _, _, rows, models = fixture.selection_fixture()
    req = f.economic_mandate(regimes=("early", "late"))
    req["design"].update(variants=2, alternative=".95")
    p, samples = f.panel(req)

    def arm(net, fee, funding):
        return dict(
            net=str(net),
            before_fees_and_funding=str(net + fee - funding),
            fees=str(fee),
            funding=str(funding),
        )

    obs = samples[:1]
    f.edit(
        obs,
        0,
        support="PASS",
        support_check="PASS",
        stationarity="PASS",
        net=str(delta),
        coverage=dict(reached=1, filled=1, changed=change),
        accounts=dict(
            currency=req["currency"],
            arms=dict(candidate=arm(1 + delta, 2, -1), baseline=arm(1, 1, 1)),
        ),
        **flags,
    )
    b = obs[0]["body"]
    result = f.c._evaluate(p, obs, b["known_ns"])
    assert result["body"]["next_step"] == expected
    score = dict(
        rows[0],
        session=b["session"],
        report=b["report"],
        regime=b["regime"],
        observations={},
        status="PAIRED" if change else "UNMEASURED",
    )
    out = research._outcomes(sealed(p), result, [score], models)
    assert sum(x["count"] for x in out["paired_exposures"]) == credit
    assert out["adverse"]["candidate_losses"] == out["adverse"]["below_control"] == int(delta < 0)
    assert out["account_totals"]["net"] == str(delta)
    assert out["account_totals"]["funding"] == "-2"
    assert out["account_totals"]["fees"] == "1"


@pytest.mark.parametrize("record", ["PHASE_MISSING", "REVIEW_MISSING", "REVIEW_AFTER_CUTOFF"])
def test_missed_review_records_only_availability(tmp_path, monkeypatch, record):
    from tests.ops import test_double_play_study_control_v1 as study

    series = study.Series(tmp_path)
    run, data, inputs = series.sample(monkeypatch, study.proof.__wrapped__())
    series.review(data, inputs)
    if record == "PHASE_MISSING":
        (series.a.owner / "phases" / (series.head + ".json")).unlink()
    if record == "REVIEW_MISSING":
        (series.a.owner / "reviews" / (series.facts["report"] + ".json")).unlink()
    run.clock[0] = 494
    closed = series.tick()
    assert closed["action"] == "MISSED_REVIEW"
    w = closed["research"]["body"]["coverage"]["body"]["windows"]
    assert w[0]["receipt"] == record and w[0]["status"] == "INTERRUPTED"
    assert all(row["status"] == "NOT_REACHED" for row in w[1:])
    assert closed["research"]["body"]["coverage"]["body"]["by_regime"]["early"]["credited"] == 0
