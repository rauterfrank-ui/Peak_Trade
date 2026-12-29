"""05c. Local synthetic Paper books only. No account or receiver connection."""

from decimal import Decimal as D
import json

import pytest

from src.learning import stunde_null_accounting_v1 as x

a = x.bridge
b = x.economics


def inputs(slot):
    run = a.Run(37, "a" * 40, 1, 1)
    session = run.session(slot)
    name = dict(session=session, instrument="X", native="X-USD")
    lane = f"LANE_{slot}"
    common = dict(lane=lane, **name, currency="USD", selection="chosen")
    start = dict(
        **common,
        reason="RESERVE",
        decision="enter",
        fill="first",
        equity="24.99",
        effective_at="10",
        side="BUY",
        accounting_digest="A",
    )
    finish = dict(
        **common,
        reason="REPLACE",
        decision="turn",
        fill="second",
        equity="24.868",
        effective_at="20",
        side="SELL",
        accounting_digest="B",
        active_id="active",
        after="1.2",
    )
    cap = dict(
        schema="stunde_null_capital.v1",
        slot=slot,
        **name,
        quote="USD",
        revision=run.sha,
        authority="NONE",
        orders=0,
        permits=0,
        successor_open=True,
        opening=dict(contracts="1", multiplier="1", initial_quote="25", notional="10"),
        events=[
            dict(episode="old", event=start),
            dict(episode="new", event=finish, terms=dict(old="1", target="-1")),
        ],
    )
    turn = dict(
        episode="old",
        successor="new",
        active="active",
        entry="enter",
        exit="turn",
        fill="second",
        old="1",
        target="-1",
        vwap="11",
        fee=".022",
        closed="11",
        closed_fee=".011",
        opened_fee=".011",
        rounding="0",
        measurement="1" * 64,
        parent="2" * 64,
    )
    turns = dict(
        schema="stunde_null_double_play.v1",
        slot=slot,
        native=name["native"],
        session=session,
        quote="USD",
        authority="NONE",
        productive_apply_authorized=False,
        turns=[turn],
    )
    checkpoint = dict(
        lane=lane,
        initial="25",
        equity=finish["equity"],
        realized="1",
        unrealized="-1",
        funding_signed="-.1",
        fees=".032",
        last_fill="second",
        successor_fee=".011",
        reversal_fee=".022",
    )

    def leg(event, role, t, notional, fee):
        return dict(
            episode_fill_role=role,
            episode_contracts="1",
            decision_id=event["decision"],
            fill_id=event["fill"],
            accounting_output_digest=event["accounting_digest"],
            fee=fee,
            slippage=".1",
            notional=notional,
            decision_observed_at_utc=f"1970-01-01T00:00:{t - 1:02}Z",
            fill_event_at_utc=f"1970-01-01T00:00:{t}Z",
        )

    ex = dict(
        account_after=checkpoint,
        entry_equity_quote=start["equity"],
        entry_limit_quote="25",
        fee_model="linear",
        fee_rate=".001",
        funding_model="fixed",
        currency="USD",
        settlement_currency="USD",
        base_per_contract="1",
        tick_size=".1",
        opened_notional_quote="10",
        closed_notional_quote="11",
        close_fill_rounding_residual_quote="0",
        entry=dict(
            book_side="ASK",
            price_source="BOOK_EXACT_VWAP",
            book_contracts="1",
            fill_price="10",
            fill_id="first",
        ),
        close=dict(
            book_side="BID",
            price_source="BOOK_NET_DELTA_VWAP",
            book_contracts="2",
            fill_price="11",
            mark_price="12",
            fill_id="second",
        ),
    )
    ep = dict(
        episode="old",
        source_digest=turn["measurement"],
        currency="USD",
        realized="1",
        fees=".021",
        funding_signed="-.1",
        slippage_in_fill=".2",
        net=".879",
        observed_at="1970-01-01T00:00:21Z",
        execution=ex,
        fills=[leg(start, "OPEN", 10, "10", ".01"), leg(finish, "CLOSE", 20, "11", ".011")],
    )
    ep["costs"] = b.paper_costs(ep)
    src = dict(
        kind="SIMULATED_CLOSED_EPISODES",
        open_successor_excluded=True,
        started_at=4,
        selection="chosen",
        episodes=[ep],
        account_returns=b.paper_returns(slot, [ep], 4),
    )
    p = dict(
        identity=a._identity(run, slot),
        revision=run.sha,
        instrument="X",
        native="X-USD",
        scope="OFFLINE_SOURCE_ONLY",
        authority="NONE",
        initial_selection="chosen",
        source=src,
        dispatched_at=3,
        returned_at=22,
    )
    ref = dict(
        case="3" * 64,
        chain="4" * 64,
        experiment="5" * 64,
        learning=turn["parent"],
        source=turn["measurement"],
        episode="old",
        decision="enter",
        costs=ep["costs"],
    )
    data = dict(
        packet=p,
        refs=[ref],
        a_projection=b.digest(p),
        origin="CONTROL",
        admission_error="NO_RECEIPT",
    )
    return run, data, cap, turns


def packets(cap, turns):
    c = x.sealed(cap)
    d = x.sealed(dict(turns, capital=c["sha256"]))
    return c, d, dict(capital_pin=c["sha256"], comparison_pin=d["sha256"])


def archive(data, cap, turns):
    source = x.sealed(data)
    c, d, pins = packets(cap, turns)
    return x.archive(source, c, d, source_pin=source["sha256"], **pins)["body"]


@pytest.mark.parametrize("slot", [2, 5])
def test_account_and_cost_observation_are_separate(slot):
    _, data, cap, turns = inputs(slot)
    report = archive(data, cap, turns)
    assert not report["regular_pair_verified"] and not report["release_authorized"]
    (row,) = report["rows"]
    assert D(row["closed"]) == D("1") - D(".1") - D(".021")
    assert D(row["marked"]) == D(row["closed"]) - 1 - D(".011")
    assert D(row["residual"]) == 0 and D(row["slippage_in_fill"]) == D(".2")
    assert report["successor_open"] and report["returns"]["executable"]["status"] == "UNAVAILABLE"


@pytest.mark.parametrize(
    "fault",
    [
        "slot",
        "gap",
        "account",
        "mark",
        "parent",
        "fee",
        "stale",
        "source",
        "equity",
        "clock",
        "label",
        "duplicate",
        "successor",
        "slippage",
    ],
)
def test_resigned_conflicts_are_rejected(fault):
    _, data, cap, turns = inputs(2)
    p = data["packet"]
    ep = p["source"]["episodes"][0]
    z = ep["execution"]["account_after"]
    if fault == "slot":
        p["identity"]["slot"] = 3
    if fault == "gap":
        p["source"]["episodes"] = []
    if fault == "account":
        z["lane"] = "LANE_5"
    if fault == "mark":
        ep["execution"]["close"]["mark_price"] = "11"
    if fault == "parent":
        data["refs"][0]["learning"] = "f" * 64
    if fault == "fee":
        z["successor_fee"] = "0"
    if fault == "stale":
        cap["events"][1]["event"]["accounting_digest"] = "A"
    if fault == "source":
        data["refs"][0]["source"] = "e" * 64
    if fault == "equity":
        z["equity"] = "25"
    if fault == "clock":
        ep["observed_at"] = "1970-01-01T00:00:18Z"
    if fault == "label":
        data["refs"][0]["costs"] = dict(ep["costs"], fees_quote="1")
    if fault == "duplicate":
        p["source"]["episodes"].append(ep)
    if fault == "successor":
        turns["turns"][0]["successor"] = "old"
    if fault == "slippage":
        ep["net"] = ".679"
    data["a_projection"] = b.digest(p)
    with pytest.raises(ValueError):
        archive(data, cap, turns)


@pytest.mark.parametrize("slot", [2, 5])
def test_regular_receipts_and_loss(tmp_path, monkeypatch, slot):
    run, data, cap, turns = inputs(slot)
    p = data["packet"]
    ref = data["refs"][0]
    store = tmp_path.resolve() / "learning"
    session = run.session(slot)
    key = b.digest(p["identity"])
    case = dict(key=key, packet=p, content_digest=b.digest(p))
    receipt = dict(case, first_attempt_seen=1, known_at_unix=25)
    receipt["receipt_digest"] = b.digest(receipt)
    monkeypatch.setattr(b, "STORE", tmp_path.resolve() / "economics")
    path = b.STORE / session / (key + ".json")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(receipt))
    ep = p["source"]["episodes"][0]
    # Synthetic source and core sample. The original observation, cost join, completion,
    # receipt pair, binding and history are read through the regular owners.
    monkeypatch.setattr(b, "_require_budget", lambda: None)
    monkeypatch.setattr(b, "_source_jobs", lambda run: ({slot: {}}, 3601))
    monkeypatch.setattr(b, "_collect", lambda *args: case)
    work = store / session / ref["case"] / "research"
    sample = dict(
        case=session + "/" + ref["case"],
        scope=dict(git_sha=run.sha, currency="USD"),
        decision_at=ep["fills"][0]["decision_observed_at_utc"],
        known_at=ep["observed_at"],
        created_at="1970-01-01T00:00:22Z",
        learning_digest=ref["learning"],
        **{k: ref[k] for k in ("decision", "experiment", "source")},
    )
    monkeypatch.setattr(a, "_sample", lambda source: sample)
    measurement = dict(
        episode="old",
        digest=ref["source"],
        opening_decision="enter",
        closing_decision="turn",
        decision_at=sample["decision_at"],
        close_at=ep["observed_at"],
        currency="USD",
    )
    binding = dict(
        p["identity"],
        initial_selection=p["initial_selection"],
        instrument="X",
        native="X-USD",
        source_digest=ref["source"],
        decision="enter",
        measurement=measurement,
    )
    outcome = dict(
        currency="USD",
        realized_pnl="1",
        funding_pnl="-.1",
        fees=".021",
        slippage_already_reflected_in_fill_prices=".2",
        simulated_net_pnl=".879",
    )
    observation = dict(binding=binding, outcome=outcome, learning_digest=ref["learning"])
    a.publish_v1(work / "core" / "observation.json", observation)
    link = dict(learning_digest=ref["learning"], core_observation=x.digest_v1(observation))
    a.publish_v1(
        work / "chain.json",
        dict(
            link,
            status="MECHANISM_PASS",
            authority="NONE",
            productive_apply_authorized=False,
            decision_event_ref="enter",
        ),
    )
    a.publish_v1(
        work / "completed" / (ref["learning"] + ".json"),
        dict(link, completed_utc="1970-01-01T00:00:23Z"),
    )
    batch = a._batch(store, run, slot, [ref["case"]])
    (row,) = batch["rows"]
    record = dict(
        schema="scheduled_economics_study.v1",
        role=b.ROLES[slot],
        batch=batch,
        frozen_at=24,
        action="HOLD",
        authority="NONE",
        productive_apply_authorized=False,
        independent_quality_proven=False,
        **a._result(batch, []),
    )
    a.publish_v1(a._binding_path(store, session), a._binding(record))
    a.publish_v1(store / session / a.NAME, record)
    c, d, pins = packets(cap, turns)

    def verify():
        return x.replay(
            store,
            run,
            slot,
            c,
            d,
            a_pin=x.digest_v1(record),
            b_pin=receipt["receipt_digest"],
            **pins,
        )

    report = verify()
    assert verify() == report and report["body"]["regular_pair_verified"]
    assert not report["body"]["productive_apply_authorized"]
    with pytest.raises(ValueError, match="PROJECTION"):
        x._parents(dict(batch, b_projection="0" * 64), p)
    with pytest.raises(ValueError, match="LABEL"):
        x._parents(dict(batch, rows=[dict(row, label=dict(row["label"], net="0"))]), p)
    changed = dict(receipt, known_at_unix=26)
    changed["receipt_digest"] = b.digest(
        {k: v for k, v in changed.items() if k != "receipt_digest"}
    )
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="B_RECEIPT"):
        verify()
    path.unlink()
    with pytest.raises(ValueError, match="B_RECEIPT"):
        verify()
    path.write_text(json.dumps(receipt))
    a._binding_path(store, session).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        verify()


def test_no_active_context(monkeypatch):
    monkeypatch.setattr(x.attribution.capture, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="OFFLINE"):
        x.archive(None, None, None, source_pin=None, capital_pin=None, comparison_pin=None)
