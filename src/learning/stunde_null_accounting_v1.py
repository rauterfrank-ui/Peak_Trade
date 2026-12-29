"""05c. Read-only reconciliation of Paper accounts, B receipts and A cost observations."""

from datetime import datetime, timezone
from decimal import Decimal as D
import json

from scripts.ops import scheduled_learning_economics_v1 as bridge
from scripts.ops import admit_slot_economics_v1 as economics
from src.execution.paper.futures_accounting import FuturesSide, unrealized_pnl
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_v1 as start
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)

VERSION = "stunde_null_accounting.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("ACCOUNTING_" + reason)


def _paper(slot):
    _check(type(slot) is int and slot in (2, 5), "PAPER_ONLY")


def _position(qty, entry, mark, unit):
    return unrealized_pnl(
        side=FuturesSide.LONG if qty > 0 else FuturesSide.SHORT,
        entry_price=D(entry),
        mark_price=D(mark),
        qty=abs(qty),
        contract_size=unit,
    )


def _leg(fill, event, price, qty):
    stamp = datetime.fromisoformat(fill["fill_event_at_utc"].replace("Z", "+00:00"))
    _check(
        fill["fill_id"] == price["fill_id"] == event["fill"]
        and fill["decision_id"] == event["decision"]
        and fill["accounting_output_digest"] == event["accounting_digest"]
        and stamp == datetime.fromtimestamp(float(event["effective_at"]), timezone.utc)
        and D(fill["episode_contracts"]) == abs(qty) > 0
        and price["book_side"] == ("ASK" if event["side"] == "BUY" else "BID"),
        "FILL",
    )


def _scope(p, cap, turns):
    identity = p["identity"]
    slot = identity["slot"]
    _paper(slot)
    run = json.loads(identity["run"])
    original = bridge.Run(run[5], p["revision"], run[7], 1)
    src = p["source"]
    _check(
        digest_v1(identity) == digest_v1(bridge._identity(original, slot))
        and p["scope"] == "OFFLINE_SOURCE_ONLY"
        and p["authority"] == "NONE"
        and src["kind"] == "SIMULATED_CLOSED_EPISODES"
        and src["open_successor_excluded"] is True
        and cap["schema"] == "stunde_null_capital.v1"
        and cap["successor_open"] is True
        and cap["orders"] == cap["permits"] == 0
        and cap["authority"] == turns["authority"] == "NONE"
        and turns["schema"] == "stunde_null_double_play.v1"
        and turns["productive_apply_authorized"] is False
        and turns["slot"] == cap["slot"] == slot
        and cap["session"] == identity["session"] == turns["session"]
        and p["instrument"] == cap["instrument"]
        and p["native"] == cap["native"] == turns["native"]
        and p["revision"] == cap["revision"]
        and cap["quote"] == turns["quote"]
        and original.created <= p["dispatched_at"] <= src["started_at"] <= p["returned_at"],
        "SCOPE",
    )
    events = cap["events"]
    _check(
        len(events) == len(src["episodes"]) + 1 == len(turns["turns"]) + 1 > 1
        and len({r["episode"] for r in events}) == len(events)
        and len({r["event"]["fill"] for r in events}) == len(events),
        "COVERAGE",
    )
    for i, r in enumerate(events):
        e = r["event"]
        _check(
            e["reason"] == ("REPLACE" if i else "RESERVE")
            and e["lane"] == f"LANE_{slot}"
            and e["session"] == cap["session"]
            and e["instrument"] == cap["instrument"]
            and e["native"] == cap["native"]
            and e["currency"] == cap["quote"]
            and e["selection"] == p["initial_selection"] == src["selection"]
            and e["side"] in ("BUY", "SELL"),
            "ACCOUNT",
        )
    return slot


def _step(ep, ref, tr, before, after, unit, realized, previous):
    first, last = ep["fills"]
    ex = ep["execution"]
    entry, close = ex["entry"], ex["close"]
    z = ex["account_after"]
    old, new = D(tr["old"]), D(tr["target"])
    e, f = before["event"], after["event"]
    _check(
        ep["episode"] == ref["episode"] == tr["episode"] == before["episode"]
        and tr["successor"] == after["episode"]
        and tr["active"] == f["active_id"]
        and ep["source_digest"] == tr["measurement"] == ref["source"]
        and tr["parent"] == ref["learning"]
        and ref["decision"] == first["decision_id"] == tr["entry"]
        and last["decision_id"] == tr["exit"]
        and last["fill_id"] == tr["fill"]
        and all(pin(ref[k]) for k in ("source", "learning", "experiment", "chain", "case")),
        "PARENT",
    )
    _leg(first, e, entry, old)
    _leg(last, f, close, old)
    _check(
        old * new < 0
        and (e["side"] == "BUY") == (old > 0)
        and (f["side"] == "BUY") == (new > 0)
        and D(after["terms"]["old"]) == old
        and D(after["terms"]["target"]) == new
        and D(close["book_contracts"]) == abs(new - old)
        and D(close["fill_price"]) == D(tr["vwap"])
        and D(ex["base_per_contract"]) == unit
        and D(ex["entry_equity_quote"]) == D(e["equity"])
        and D(z["equity"]) == D(f["equity"])
        and ep["currency"] == ex["currency"] == e["currency"],
        "POSITION",
    )
    _check(
        economics._utc(first["decision_observed_at_utc"])
        <= economics._utc(first["fill_event_at_utc"])
        <= economics._utc(last["decision_observed_at_utc"])
        <= economics._utc(last["fill_event_at_utc"])
        <= economics._utc(ep["observed_at"]),
        "CLOCK",
    )
    if previous:
        _check(
            D(first["fee"]) == D(previous["opened_fee"])
            and D(first["notional"]) == D(previous["opened"])
            and D(entry["fill_price"]) == D(previous["vwap"])
            and old == D(previous["target"]),
            "CARRY",
        )
    costs = economics.paper_costs(ep)
    _check(
        costs["status"] == "OBSERVED"
        and digest_v1(costs) == digest_v1(ep["costs"]) == digest_v1(ref["costs"])
        and D(last["fee"]) == D(tr["closed_fee"])
        and D(last["notional"]) == D(tr["closed"])
        and D(z["reversal_fee"]) == D(tr["fee"])
        and D(z["successor_fee"]) == D(tr["opened_fee"])
        and D(ex["close_fill_rounding_residual_quote"]) == D(tr["rounding"]),
        "COST",
    )
    # The kernel adds the price result to cumulative realized PnL first.
    # paper_returns then checks the exact checkpoint delta, including rounding.
    value = _position(old, entry["fill_price"], close["fill_price"], unit)
    floating = _position(new, close["fill_price"], close["mark_price"], unit)
    _check(realized + value == D(z["realized"]) and floating == D(z["unrealized"]), "MARK")
    return dict(
        episode=ep["episode"],
        successor=tr["successor"],
        source=ref["source"],
        learning=ref["learning"],
        chain=ref["chain"],
        experiment=ref["experiment"],
        case=ref["case"],
        entry=first["fill_id"],
        exit=last["fill_id"],
        decision=tr["exit"],
        old=str(old),
        target=str(new),
        mark=close["mark_price"],
        vwap=tr["vwap"],
        stamp=last["fill_event_at_utc"],
        known=ep["observed_at"],
        realized=ep["realized"],
        price_result=str(value),
        rounding=str(D(ep["realized"]) - value),
        funding=ep["funding_signed"],
        fees=ep["fees"],
        slippage_in_fill=ep["slippage_in_fill"],
        net=ep["net"],
        costs=costs,
        account=z,
        margin=f["after"],
        active=f["active_id"],
    )


def _ledger(p, refs, capital, comparison, capital_pin, comparison_pin):
    cap = read(capital, capital_pin)
    turns = read(comparison, comparison_pin)
    _check(turns["capital"] == capital_pin, "CAPITAL")
    slot = _scope(p, cap, turns)
    src = p["source"]
    episodes = src["episodes"]
    _check(
        len(refs) == len(episodes)
        and all(
            len({r[k] for r in refs}) == len(refs)
            for k in ("source", "learning", "episode", "case", "chain")
        ),
        "PARENTS",
    )
    result = economics.paper_returns(slot, episodes, src["started_at"])
    _check(
        "marked" in result
        and digest_v1(result) == digest_v1(src["account_returns"])
        and D(result["initial_equity_quote"]) == D(cap["opening"]["initial_quote"]),
        "RETURNS",
    )
    unit = D(cap["opening"]["multiplier"])
    events = cap["events"]
    rows = []
    previous = None
    realized = net = D(0)
    _check(
        D(episodes[0]["fills"][0]["episode_contracts"]) == D(cap["opening"]["contracts"])
        and D(episodes[0]["fills"][0]["notional"]) == D(cap["opening"]["notional"]),
        "OPENING",
    )
    for i, (ep, ref, tr) in enumerate(zip(episodes, refs, turns["turns"], strict=True)):
        _check(
            src["started_at"] <= economics._utc(ep["fills"][0]["decision_observed_at_utc"])
            and economics._utc(ep["observed_at"]) <= p["returned_at"],
            "WINDOW",
        )
        row = _step(ep, ref, tr, events[i], events[i + 1], unit, realized, previous)
        z = row["account"]
        realized = D(z["realized"])
        net += D(row["net"])
        marked = D(z["equity"]) - D(z["initial"])
        residual = marked - (net + D(z["unrealized"]) - D(z["successor_fee"]))
        rows.append(dict(row, closed=str(net), marked=str(marked), residual=str(residual)))
        previous = tr
    return dict(
        schema=VERSION,
        authority="NONE",
        productive_apply_authorized=False,
        slot=slot,
        session=cap["session"],
        native=cap["native"],
        currency=cap["quote"],
        projection=economics.digest(p),
        capital=capital_pin,
        comparison=comparison_pin,
        rows=rows,
        returns=result,
        successor_open=True,
        release_authorized=False,
    )


@accounting_decimal_context_v1()
def archive(packet, capital, comparison, *, source_pin, capital_pin, comparison_pin):
    """Pinned historical reconstruction. A matching archived projection grants no admission."""
    attribution._offline()
    data = read(packet, source_pin)
    p = data["packet"]
    _check(economics.digest(p) == data["a_projection"], "PROJECTION")
    result = _ledger(p, data["refs"], capital, comparison, capital_pin, comparison_pin)
    return sealed(
        dict(
            result,
            source=source_pin,
            status="ARCHIVE_ONLY",
            origin=data["origin"],
            admission_error=data["admission_error"],
            regular_pair_verified=False,
        )
    )


def _parents(batch, p):
    """Match by immutable source, never by order of presentation in A."""
    episodes = p["source"]["episodes"]
    rows = batch["rows"]
    _check(
        batch["b_projection"] == economics.digest(p)
        and len(episodes) == len(batch["keys"]) == len(rows) == len({r["source"] for r in rows})
        and batch["session"] == p["identity"]["session"]
        and batch["slot"] == p["identity"]["slot"]
        and all(batch[k] == p[k] for k in ("instrument", "native", "revision")),
        "PROJECTION",
    )
    index = {}
    for key, r in zip(batch["keys"], rows, strict=True):
        _check(
            r["case"] == batch["session"] + "/" + key
            and r["scope"]["target"] == "PAPER_FEES_BPS_ON_TURNOVER",
            "CASE",
        )
        index[r["source"]] = (key, r)
    refs = []
    for ep in episodes:
        _check(ep["source_digest"] in index, "SOURCE")
        key, r = index[ep["source_digest"]]
        label = {
            k: ep[k]
            for k in (
                "episode",
                "realized",
                "funding_signed",
                "fees",
                "slippage_in_fill",
                "net",
                "costs",
            )
        }
        _check(digest_v1(r["label"]) == digest_v1(label), "LABEL")
        refs.append(
            dict(
                episode=ep["episode"],
                source=r["source"],
                experiment=r["experiment"],
                decision=r["decision"],
                learning=r["learning_digest"],
                chain=r["chain_digest"],
                case=key,
                costs=r["label"]["costs"],
            )
        )
    return refs


def _regular(store, run, slot, a_pin, b_pin):
    session = run.session(slot)
    key = economics.digest(bridge._identity(run, slot))
    path = economics.STORE / session / (key + ".json")
    _check(path.resolve() == path and path.is_file(), "B_RECEIPT")
    files = bridge.file_snapshot(
        [path, store / session / bridge.NAME, bridge._binding_path(store, session)]
    )
    record = bridge._bound_study(store, session)
    _check(digest_v1(record) == a_pin and record["batch"]["slot"] == slot, "A_RECEIPT")
    verified, batch = bridge.replay_batch(store, run, record)
    case = bridge._projection(verified, slot)
    p = case["packet"]
    receipt = economics.source._read(path)
    _check(
        receipt["receipt_digest"]
        == b_pin
        == economics.digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
        and receipt["key"] == key == case["key"]
        and receipt["content_digest"]
        == case["content_digest"]
        == economics.digest(receipt["packet"])
        == economics.digest(p)
        and economics.valid_first_attempt(receipt, verified)
        and economics._valid_known_at(receipt, p["returned_at"], None),
        "B_RECEIPT",
    )
    frozen = record["frozen_at"]
    cutoff = frozen if slot == 2 else run.created
    _check(
        batch["created"] == run.created <= batch["completed"] <= frozen <= bridge.time.time(),
        "FREEZE",
    )
    history = bridge._history(store, run, slot, cutoff)
    expected = dict(
        schema="scheduled_economics_study.v1",
        authority="NONE",
        role=economics.ROLES[slot],
        batch=batch,
        frozen_at=frozen,
        action="HOLD",
        productive_apply_authorized=False,
        independent_quality_proven=False,
        **bridge._result(batch, history),
    )
    _check(digest_v1(expected) == a_pin, "REPLAY")
    bridge.verify_receipt(store, run, slot, a_pin)
    bridge.check_snapshot(files, "ACCOUNTING_CHANGED")
    return p, _parents(batch, p), files


@accounting_decimal_context_v1()
def replay(store, run, slot, capital, comparison, *, a_pin, b_pin, capital_pin, comparison_pin):
    """Require both published originals, even when A alone permits a missing B receipt."""
    attribution._offline()
    _paper(slot)
    with bridge.original_inputs("ACCOUNTING_CHANGED"):
        p, refs, files = _regular(store, run, slot, a_pin, b_pin)
        result = _ledger(p, refs, capital, comparison, capital_pin, comparison_pin)
        bridge.check_snapshot(files, "ACCOUNTING_CHANGED")
        return sealed(
            dict(
                result,
                status="REGULAR_PAIR",
                study=a_pin,
                receipt=b_pin,
                regular_pair_verified=True,
            )
        )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("paper2", "paper5", "parents", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "05c" else None)
        for k, v in start.routes(raw).items()
    }
