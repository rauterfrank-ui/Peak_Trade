"""Offline contracts for the first missing reply, with no scheduler or market access."""

from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from src.learning import stunde_null_replies_v1 as r, stunde_null_v1 as x

NS = r.NS
H = x.digest("root")
SESSION = "scheduled-5-s1"


def sample(state="RETURNED", now=9000):
    plan = dict(
        baseline=H,
        mandate=H,
        issued=90,
        until=9500,
        slots=[1, 2, 4, 5],
        terms=[
            dict(id=H, due=100, revision="a" * 40, mode="schedule", manual_id=None, duty="REQUIRED")
        ],
    )
    run = x.journal.Run(5, "a" * 40, 110, 1)
    src = dict(term=H, run=5, revision=run.sha, created=110, attempt=1)
    item = dict(
        run=5,
        slot=1,
        identity=run.identity(),
        attempt=1,
        session=SESSION,
        role=x.journal.ROLES[1],
        known_ns=119 * NS,
        last_ns=120 * NS,
        state=state,
        evidence=H,
    )
    obs = dict(as_of=now, sources=[src], receipts=[item], calendar=x.digest(plan))
    delivery = x.reconcile(
        x.sealed(plan),
        x.sealed(obs),
        trusted_calendar=x.digest(plan),
        trusted_observations=x.digest(obs),
        baseline=H,
    )
    parent = next(t for t in delivery["body"]["rows"] if t["slot"] == 1)
    common = dict(session=SESSION, native="X", selection=H, obligation=parent["obligation"])
    a = dict(
        **common,
        kind="RESEARCH",
        origin=x.digest("admission"),
        start_ns=300 * NS,
        end_ns=500 * NS,
        known_ns=510 * NS,
        ttl_s=None,
    )
    b = dict(
        **common,
        kind="MARKET",
        origin=x.digest("target"),
        start_ns=200 * NS,
        end_ns=7400 * NS,
        known_ns=140 * NS,
        ttl_s=600,
    )
    return delivery, a, b


def answer(q, stage, at, ok=True):
    return dict(
        question=r.question_id(q),
        origin=q["origin"],
        stage=stage,
        proof=x.digest([stage, q["origin"]]),
        known_ns=at,
        readable=ok,
    )


def sequence(q):
    times = [510, 511, 512, 513, 514, 520, 521, 522, 523, 524]
    return [answer(q, s, t * NS) for (s, _, _), t in zip(r.RESEARCH, times, strict=True)]


def view(parent, qs, answers):
    plan = x.sealed(dict(delivery=parent["sha256"], questions=qs))
    evidence = x.sealed(dict(plan=plan["sha256"], answers=answers))
    return r.review(
        parent,
        plan,
        evidence,
        delivery_pin=parent["sha256"],
        questions_pin=plan["sha256"],
        observations_pin=evidence["sha256"],
    )


@pytest.mark.parametrize("index", range(len(r.RESEARCH)))
def test_finished_is_not_a_reply(index):
    d, q, _ = sample("FINISHED")
    answers = sequence(q)
    missing = answers.pop(index)
    result = view(d, [q], answers)["body"]["cases"][r.question_id(q)]
    assert result["first"] == missing["stage"] and result["authority"] == "NONE"
    assert result["disposition"] == "OPEN"
    assert not any(v["reachable"] for v in result["trace"][index + 1 :])


def test_absent_directory_and_partial_reader():
    d, q, m = sample()
    answers = [answer(m, "O4", 7500 * NS)]
    report = view(d, [q, m], answers)["body"]
    a, b = [report["cases"][r.question_id(v)] for v in (q, m)]
    assert a["first"] == "ADMISSION" and b["disposition"] == "TARGET_READ"
    assert report["authority"] == "NONE" and len(report["without_trigger"]) == 4
    a = view(d, [q], sequence(q)[:1])["body"]["cases"][r.question_id(q)]
    assert a["first"] == "REQUEST" and a["trace"][6]["limit_ns"] is None


@pytest.mark.parametrize("delta,expected", [(-1, "PENDING"), (0, "EXPIRED"), (1, "EXPIRED")])
def test_exclusive_deadline(delta, expected):
    d, q, _ = sample(now=580)
    items = sequence(q)[:6]
    items[5]["known_ns"] -= delta
    row = view(d, [q], items)["body"]["cases"][r.question_id(q)]
    assert row["first"] == "QUOTE" and row["trace"][6]["status"] == expected


@pytest.mark.parametrize(
    "t,expected",
    [
        (520 * NS, "OUTSIDE_MINUTE"),
        (580 * NS - 1, "READ"),
        (580 * NS, "OUTSIDE_MINUTE"),
        (580 * NS + 1, "OUTSIDE_MINUTE"),
    ],
)
def test_no_backfill(t, expected):
    d, q, _ = sample()
    items = sequence(q)[:7]
    items[6]["known_ns"] = t
    assert view(d, [q], items)["body"]["cases"][r.question_id(q)]["trace"][6]["status"] == expected


@pytest.mark.parametrize(
    "t,expected",
    [
        (7400 * NS - 1, "OUTSIDE_TARGET"),
        (7400 * NS, "READ"),
        (8000 * NS, "READ"),
        (8000 * NS + 1, "OUTSIDE_TARGET"),
    ],
)
def test_inclusive_target(t, expected):
    d, _, q = sample()
    result = view(d, [q], [answer(q, "O4", t)])["body"]["cases"][r.question_id(q)]
    assert result["trace"][0]["status"] == expected


@pytest.mark.parametrize("now,expected", [(7300, "NOT_DUE"), (8000, "PENDING"), (8001, "EXPIRED")])
def test_unanswered_market(now, expected):
    d, _, q = sample(now=now)
    assert view(d, [q], [])["body"]["cases"][r.question_id(q)]["trace"][0]["status"] == expected


def test_aborted_forecast_is_not_a_missed_obligation():
    d, q, m = sample("SHADOW1_ABORT_VERIFIED")
    case = view(d, [m], [])["body"]["cases"][r.question_id(m)]
    assert case["trace"][0]["status"] == "NO_ADMISSION_CONFIRMED"
    with pytest.raises(ValueError, match="RESEARCH"):
        view(d, [q], [])


def test_chain_does_not_hide_unreadable_packet():
    d, q, _ = sample()
    items = sequence(q)
    items[2]["readable"] = False
    body = view(d, [q], items)["body"]
    row = body["cases"][r.question_id(q)]
    assert row["first"] == "FIRST"
    assert row["trace"][-1]["status"] == "READ" and not row["trace"][-1]["reachable"]
    assert len(body["packets"]) == 3 and body["packets"][items[2]["proof"]]["stage"] == "FIRST"


def test_replay_and_conflict():
    d, q, _ = sample()
    items = sequence(q)
    report = view(d, [q], items)
    assert report == view(d, [q], items)
    repeated = view(d, [q, q], items[::-1] + items)
    assert repeated["body"]["parents"] != report["body"]["parents"]
    for field in ("cases", "packets", "without_trigger"):
        assert repeated["body"][field] == report["body"][field]
    assert report["body"]["cases"][r.question_id(q)]["disposition"] == "CHAIN_READ"
    with pytest.raises(ValueError, match="CONFLICT"):
        view(d, [q], items + [dict(items[0], proof=H)])
    with pytest.raises(ValueError, match="REUSED_PROOF"):
        view(d, [q], [items[0], dict(items[1], proof=items[0]["proof"])])
    with pytest.raises(ValueError, match="SEAL"):
        r.project(b"", report, report_pin=H)


@pytest.mark.parametrize(
    "field,value",
    [
        ("session", "other"),
        ("selection", "wrong"),
        ("obligation", H),
        ("end_ns", True),
        ("kind", "OTHER"),
        ("known_ns", 9001 * NS),
        ("ttl_s", 1),
    ],
)
def test_wrong_trigger(field, value):
    d, q, _ = sample()
    with pytest.raises(ValueError):
        view(d, [dict(q, **{field: value})], [])


@pytest.mark.parametrize(
    "field,value",
    [
        ("question", H),
        ("origin", H),
        ("proof", "no"),
        ("known_ns", None),
        ("known_ns", 509 * NS),
        ("known_ns", 511 * NS),
        ("readable", 1),
        ("stage", "O4"),
    ],
)
def test_foreign_or_missing_evidence(field, value):
    d, q, _ = sample()
    with pytest.raises(ValueError):
        view(d, [q], [dict(sequence(q)[0], **{field: value})])


def test_generation_and_time_order():
    d, q, m = sample()
    with pytest.raises(ValueError, match="SELECTION"):
        view(d, [q, dict(m, selection=x.digest("other"))], [])
    for t in (1, 9001 * NS):
        with pytest.raises(ValueError, match="ORDER"):
            view(d, [q], [answer(q, "FIRST", t)])
    with pytest.raises(ValueError, match="SEAL"):
        view(dict(d, body=dict(d["body"], as_of=9001)), [q], [])


def test_market_owner_and_generation(monkeypatch):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        offline_recorded_market_replay_v1 as market,
    )
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1 import (
        i17_shadow_instrument_v1 as binding,
    )
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

    d, _, m = sample()
    revision = "a" * 40
    req = dict(
        market_identity=dict(
            native_instrument_ref="X",
            instrument_ref="TEST",
            dataset_generation="scheduled.mark.v1." + revision,
        ),
        price_family="MARK_PRICE",
        expected_price_basis_kind="O4_BAR_CLOSE_FINALIZED",
        n_bars=2,
        o4_interval_id="PT1H",
        horizon_start_time_utc="1970-01-01T00:03:20Z",
        max_end_age_seconds=600,
    )
    q = dict(m, origin=digest_v1(req))
    scope = SimpleNamespace(
        session=SESSION,
        revision=revision,
        n5_source=dict(selection_digest=H),
        instrument=SimpleNamespace(native_id="X", canonical_id="TEST"),
        check_generation=lambda: None,
    )

    @contextmanager
    def bound(path):
        yield scope

    monkeypatch.setattr(binding, "ranked_shadow_observation_scope_v1", bound)
    measurement = dict(log_return=0.1)
    monkeypatch.setattr(
        market, "measure_recorded_market_horizon_v1", lambda **kw: dict(measurement=measurement)
    )
    args = dict(
        request=req,
        archive=SimpleNamespace(repository_sha=revision),
        selection_path=None,
        evaluated_at_utc="1970-01-01T02:05:00Z",
        expected_measurement=digest_v1(measurement),
    )
    item = r.read_o4(q, **args)
    assert view(d, [q], [item])["body"]["cases"][r.question_id(q)]["first"] is None
    with pytest.raises(ValueError, match="MEASUREMENT"):
        r.read_o4(q, **dict(args, expected_measurement=H))
    with pytest.raises(ValueError, match="SELECTION"):
        r.read_o4(dict(q, session="other"), **args)
    with pytest.raises(ValueError, match="TARGET"):
        r.read_o4(dict(q, origin=H), **args)


def test_projection_has_no_foreign_case_effect(monkeypatch):
    d, q, _ = sample()
    report = view(d, [q], [])
    monkeypatch.setattr(
        x,
        "routes",
        lambda _: {
            "one": dict(first_case="01b", cause="c", meaning="m"),
            "two": dict(first_case="01c"),
        },
    )
    p = r.project(b"", report, report_pin=report["sha256"])
    assert p["one"]["check"] == report["sha256"] and p["two"]["check"] is None
    assert (p["one"]["cause"], p["one"]["meaning"]) == ("c", "m")
