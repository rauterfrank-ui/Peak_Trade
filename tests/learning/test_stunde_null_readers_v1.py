"""02c contracts. Synthetic offers have no scheduler or execution effect."""

from copy import deepcopy
import pytest
from src.learning import stunde_null_readers_v1 as x
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1

NS = x.NS
T = 1797534000 * NS


def plan(slot=1):
    shadow = slot in (1, 4)
    scope = dict(
        slot=slot,
        surface="SHADOW" if shadow else "PAPER_EXCHANGE",
        target="O4_CONFIRMED_DIRECTION_CORRECT" if shadow else "PAPER_CLOSED_EPISODE_NET_POSITIVE",
        horizon="N_BARS" if shadow else "SIMULATED_POSITION_LIFECYCLE",
        currency=None if shadow else "USDT",
        native="A-USDT-SWAP",
        instrument="A",
        git_sha="1" * 40,
        producer="2" * 64,
        config="3" * 64,
        strategy="4" * 64,
    )
    sample = dict(
        scope=scope,
        case=f"scheduled-11-s{slot}/" + "a" * 64,
        decision_at="2026-12-17T15:00:00Z",
        known_at="2026-12-17T18:50:00Z",
        created_at="2026-12-17T18:59:59Z",
        source="a" * 64,
        experiment="b" * 64,
        learning_digest="c" * 64,
        decision="D",
    )
    return dict(
        schema="scheduled_core_forward_test.v1",
        authority="NONE",
        productive_apply_authorized=False,
        action="HOLD",
        frozen_at="2026-12-17T19:00:00Z",
        sample=sample,
    )


def offer(run=12, slot=1, **kwargs):
    fields = dict(
        store="A",
        session=f"scheduled-{run}-s{slot}",
        run=run,
        scope=plan(slot)["sample"]["scope"],
        reader_revision="1" * 40,
        role=x.start.journal.ROLES[slot],
        obligation=x.digest([run, slot]),
        start_ns=T,
        end_ns=T + 300 * NS,
        deadline_ns=T + 190 * NS,
        valid_from_ns=T,
        valid_until_ns=T + 7500 * NS,
        fresh_until_ns=T + 200 * NS,
    )
    return dict(fields, **kwargs)


def inspect(*offers, slot=1, known=T, now=T, wrong=False):
    p = plan(slot)
    body = dict(
        schema=x.VERSION,
        authority="NONE",
        parent=x.digest(p),
        store="A",
        known_ns=known,
        readers=offers,
    )
    c = x.sealed(body)
    return x.next_core(
        p,
        store="A",
        plan_pin=x.digest(p),
        calendar=c,
        calendar_pin="0" * 64 if wrong else c["sha256"],
        as_of_ns=now,
    )["body"]


def test_order_independent_first_window_with_ties():
    candidates = [offer(13, start_ns=T + 100), offer(14), offer()]
    a = inspect(*candidates)
    assert (
        a["earliest"]
        == inspect(*reversed(candidates))["earliest"]
        == ["scheduled-12-s1", "scheduled-14-s1"]
    )
    assert a["status"] == "WINDOW_ONLY" and a["authority"] == "NONE"
    w = a["checks"]["scheduled-12-s1"]
    assert (w["first_ns"], w["last_ns"]) == (T + 1, T + 100 * NS - 1)
    assert inspect()["status"] == "NO_WINDOW"


@pytest.mark.parametrize("slot,margin", [(1, 90), (2, 0), (4, 7290), (5, 0)])
def test_reserve_and_inclusive_cap23_end(slot, margin):
    def w(delta):
        return x.host_window(
            slot=slot,
            earliest_ns=T,
            deadline_ns=T + 400 * NS,
            valid_from_ns=T,
            valid_until_ns=T + margin * NS + delta,
        )

    assert w(0) == dict(first_ns=T, last_ns=T, block=None)
    if margin:
        assert w(-1)["block"] == "VALIDITY"
    assert (
        inspect(
            offer(slot=slot, deadline_ns=T + (90 if slot in (1, 4) else 0) * NS + 1), slot=slot
        )["status"]
        == "NO_WINDOW"
    )


@pytest.mark.parametrize(
    "changes,reason",
    [
        (dict(store="archive"), "STORE"),
        (dict(run=11), "SESSION"),
        (dict(slot=4), "SLOT"),
        (dict(fresh_until_ns=None), "FRESHNESS_UNKNOWN"),
        (dict(fresh_until_ns=T), "STALE"),
        (dict(end_ns=T), "CLOSED"),
        (dict(deadline_ns=T + 90 * NS), "DEADLINE"),
        (dict(valid_until_ns=T + 90 * NS), "VALIDITY"),
    ],
)
def test_first_block(changes, reason):
    a = inspect(offer(**changes))
    assert not a["earliest"] and next(iter(a["checks"].values()))["block"] == reason


@pytest.mark.parametrize(
    "key,reason",
    [
        ("native", "INSTRUMENT"),
        ("instrument", "INSTRUMENT"),
        ("producer", "CONTRACT"),
        ("git_sha", "REVISION"),
        ("strategy", "CONTRACT"),
        ("config", "CONTRACT"),
        ("currency", "CONTRACT"),
    ],
)
def test_contract_is_never_reduced_to_symbol(key, reason):
    o = offer(slot=2)
    scope = o["scope"]
    scope[key] = "e" * len(scope[key])
    o["reader_revision"] = scope["git_sha"]
    assert inspect(o, slot=2)["checks"][o["session"]]["block"] == reason


def test_untrusted_or_ambiguous_offers():
    for o in (
        offer(role="OTHER"),
        offer(reader_revision="f" * 40),
        offer(session="scheduled-22-s1"),
        offer(run=True),
    ):
        with pytest.raises(ValueError, match="ADDRESS"):
            inspect(o)
    with pytest.raises(ValueError, match="ADDRESS"):
        inspect(offer(), offer())
    with pytest.raises(ValueError, match="ADDRESS"):
        inspect(offer(), offer(13, obligation=offer()["obligation"]))
    with pytest.raises(ValueError, match="SEAL"):
        inspect(offer(), wrong=True)
    with pytest.raises(ValueError, match="CALENDAR"):
        inspect(offer(), known=T + 1)
    with pytest.raises(ValueError, match="CALENDAR"):
        inspect(offer(), known=T - 1)
    with pytest.raises(ValueError, match="WINDOW"):
        x.host_window(slot=3, earliest_ns=T, deadline_ns=T, valid_from_ns=T, valid_until_ns=T)


def test_prior_strict_knowledge_and_independence():
    a = x.source(plan(), store="A")
    assert a["available_ns"] == T
    b = dict(
        a,
        session="scheduled-12-s1",
        decision_ns=T + 1,
        source="s",
        decision="d",
        experiment="e",
        learning_digest="l",
    )
    assert x.prior(a, b) == "CANDIDATE"
    assert x.prior(a, dict(b, decision_ns=T)) == "LATE"
    for k in ("source", "decision", "experiment", "learning_digest"):
        assert x.prior(a, dict(b, **{k: a[k]})) == "DUPLICATE"
    with pytest.raises(ValueError, match="PLAN"):
        x.source(dict(plan(), productive_apply_authorized=True), store="A")
    with pytest.raises(ValueError, match="SCOPE"):
        x.source(plan(3), store="A")
    bad = plan()
    bad["sample"]["scope"]["target"] = "profit"
    with pytest.raises(ValueError, match="TARGET"):
        x.source(bad, store="A")


def test_original_market_question_has_no_inherited_slot():
    identity = dict(
        dataset_generation="scheduled.mark.v1." + "1" * 40,
        instrument_ref="A",
        native_instrument_ref="A-USDT-SWAP",
        venue="OKX",
    )
    req = dict(
        expected_price_basis_kind="O4_BAR_CLOSE_FINALIZED",
        horizon_start_time_utc="2026-12-17T17:00:00Z",
        market_identity=identity,
        max_end_age_seconds=600,
        n_bars=2,
        o4_interval_id="PT1H",
        price_family="MARK_PRICE",
        price_unit="USDT per A",
        schema_version="independent_market_n_bars_request_v1",
        source_kind="RECORDED_PUBLIC_MD",
    )
    parent = dict(
        status="OBSERVED",
        source=dict(run=11),
        receipt=dict(session="scheduled-11-s1"),
        slot=1,
        revision="1" * 40,
        obligation="f" * 64,
        due=T // NS - 8000,
    )
    q = dict(
        kind="MARKET",
        selection="d" * 64,
        obligation=parent["obligation"],
        session="scheduled-11-s1",
        origin=digest_v1(req),
        native=identity["native_instrument_ref"],
        known_ns=T - 7300 * NS,
        start_ns=T - 7200 * NS,
        end_ns=T,
        ttl_s=600,
    )

    def check(now, trace=None):
        return x.observation(
            q,
            parent=parent,
            request=req,
            canonical="A",
            selection=q["selection"],
            trace=trace,
            trace_pin=trace and trace["sha256"],
            as_of_ns=now,
        )["body"]

    end = T + 600 * NS
    assert check(end)["status"] == "OPEN" and check(end + 1)["status"] == "MISSING"
    reply = dict(
        question=x.market.replies.question_id(q),
        origin=q["origin"],
        stage="O4",
        proof="e" * 64,
        readable=True,
        known_ns=end,
    )
    body = dict(
        schema=x.market.VERSION,
        authority="NONE",
        register=x.start.REGISTER,
        kind="O4",
        field="MARK_PRICE",
        native=q["native"],
        session=q["session"],
        selection=q["selection"],
        answer=reply,
        end_ns=T,
        last=dict(capture="2026-12-17T19:01:00Z"),
    )
    result = check(end, x.sealed(body))
    assert (
        result["status"] == "MARKET_ONLY"
        and not {"slot", "session", "fill", "position"} & result.keys()
    )
    with pytest.raises(ValueError, match="REPLY"):
        check(end - 1, x.sealed(body))
    expired = deepcopy(body)
    expired["answer"]["known_ns"] += 1
    with pytest.raises(ValueError, match="REPLY"):
        check(end + 1, x.sealed(expired))
    with pytest.raises(ValueError, match="REPLY"):
        check(end, x.sealed(dict(body, session="scheduled-12-s1")))


def test_no_report_from_duplicated_obligations():
    pkt = x.sealed(
        dict(
            schema=x.VERSION,
            authority="NONE",
            register=x.start.REGISTER,
            orders=["f" * 64] * 20,
            pairs="a" * 64,
            questions="b" * 64,
            delivery="c" * 64,
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        x.project(b"", pkt, report_pin=pkt["sha256"])
