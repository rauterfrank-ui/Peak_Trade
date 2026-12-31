"""05b. Offline Paper reversals and witnessed readback of a pre-existing Paper 2 study."""

from bisect import bisect_left
from decimal import Decimal as D

from scripts.ops import scheduled_double_play_study_v1 as study
from src.experiments import double_play_comparison_v1 as depth
from src.experiments import scheduled_double_play_v1 as dp
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_v1 as start
from src.ops.bounded_peaktrade_system_composition_v1 import scheduled_turn_observer_v1 as turn
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    accounting_decimal_context_v1,
)

VERSION = "stunde_null_double_play.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("DOUBLE_PLAY_" + reason)


def _exit(points, times, i, seconds):
    """Old position alone can still be priced when a turn is inadmissible."""
    p = points[i]
    goal = p.stamp + seconds
    j = bisect_left(times, goal)
    if j == len(times):
        return dict(status="END")
    end = points[j]
    if end.book_time - goal > dp.MAX_LAG:
        return dict(status="LATE")
    if end.observed >= p.deadline or p.deadline != end.deadline:
        return dict(status="FUNDING_UNRESOLVED")
    close, hold = p.cash(-p.old), end.cash(-p.old)
    if close is None or hold is None:
        return dict(status="DEPTH")
    return dict(
        status="BOOK_ONLY", end=end.decision, known=end.observed, exit_minus_hold=str(close - hold)
    )


@accounting_decimal_context_v1()
def measure(points):
    """Run both readers, including the independent repricing of each level."""
    attribution._offline()
    rows = dp.measure(points)
    times = [p.book_time for p in points]
    for i, row in enumerate(rows):
        for h in dp.HORIZONS:
            w = depth.window(points, times, i, h)
            official = row["windows"][str(h)]
            depth.check_window(w, official, _exit(points, times, i, h))
            official.update(w)
    return rows


def _restore(row):
    fields = dict(row)
    for k in ("mark", "distance", "counter", "old", "target", "fee", "unit", "booked"):
        if fields[k] is not None:
            fields[k] = D(fields[k])
    fields["blocked"] = tuple(fields["blocked"])
    fields["book"] = PaperBookV1(
        **{
            k: tuple(tuple(map(D, level)) for level in levels)
            for k, levels in fields["book"].items()
        }
    )
    return dp.Point(**fields)


def _split(p, source, before, after):
    """Allocate the one booked fill, independently of the hypothetical close-only trade."""
    e, t = after["event"], after["terms"]
    gross, fee, vwap = map(D, (source["total"], source["fee"], source["vwap"]))
    closed, opened = abs(p.old) * p.unit * vwap, abs(p.target) * p.unit * vwap
    old_fee, new_fee = D(source["closed_fee"]), D(source["opened_fee"])
    _check(
        before["episode"] == p.episode == source["episode"]
        and before["event"]["decision"] == source["entry"]
        and before["event"]["active_id"] == e["prior_id"]
        and e["active_id"] == source["active"]
        and e["reason"] == "REPLACE"
        and e["fill"] == source["fill"]
        and e["decision"] == p.decision == source["exit"]
        and D(t["old"]) == p.old
        and D(t["target"]) == p.target
        and D(t["net"]) == abs(p.target - p.old)
        and D(t["turnover"]) == gross
        and e["side"] == ("BUY" if p.target > 0 else "SELL"),
        "REPLACEMENT",
    )
    _check(
        vwap == gross / (abs(p.target - p.old) * p.unit)
        and old_fee == closed * p.fee
        and closed == D(source["closed"])
        and gross - (closed + opened) == D(source["rounding"])
        and gross * p.fee == fee == old_fee + new_fee
        and min(old_fee, new_fee) >= 0
        and gross * (-1 if p.target > 0 else 1) - fee == p.booked,
        "ALLOCATION",
    )
    return dict(
        **source,
        successor=after["episode"],
        old=str(p.old),
        target=str(p.target),
        opened=str(opened),
        booked=str(p.booked),
        observed=p.observed,
        stamp=p.stamp,
    )


@accounting_decimal_context_v1()
def archive(packet, capital, *, trusted, capital_pin):
    """Replay closed parents. The unmeasured successor supplies end books only."""
    attribution._offline()
    s = read(packet, trusted)
    b = read(capital, capital_pin)
    c = s["contract"]
    _check(
        s["capital"] == capital_pin
        and b["schema"] == "stunde_null_capital.v1"
        and b["authority"] == "NONE"
        and b["successor_open"] is True
        and s["slot"] == b["slot"] in (2, 5)
        and s["session"] == b["session"]
        and b["revision"] == c["revision"]
        and b["instrument"] == c["binding"]["instrument_id"]
        and b["native"] == c["binding"]["venue_native_id"]
        and b["quote"] == c["contract"]["quote_currency"],
        "SCOPE",
    )
    points = [_restore(row) for row in s["points"]]
    _check(digest_v1(dp.measure(points)) == s["original"], "ORIGINAL")
    rows = measure(points)
    switches = s["switches"]
    events = b["events"]
    parents = {r["episode"]: r for r in s["sources"]}
    _check(
        len(parents)
        == len(s["sources"])
        == len({r["parent"] for r in s["sources"]})
        == len(events) - 1
        > 0
        and set(switches) == {p.decision for p in points if p.switched}
        and len({r["episode"] for r in events}) == len(events)
        and len({r["event"]["fill"] for r in events}) == len(events)
        and events[0]["event"]["reason"] == "RESERVE"
        and points[0].episode == events[0]["episode"]
        and D(c["contract"]["contract_size"]) == points[0].unit
        and D(c["binding"]["fee_rate"]) == points[0].fee,
        "SERIES",
    )
    turns = []
    closed = []
    for p, row in zip(points, rows, strict=True):
        i = len(turns)
        _check(p.episode == events[i]["episode"], "SUCCESSION")
        if i == len(parents):
            _check(not p.switched and p.episode not in parents, "TAIL")
            continue
        r = parents[p.episode]
        _check(pin(r["parent"]) and pin(r["measurement"]), "PARENT")
        closed.append(dict(row, parent=r["parent"], measurement=r["measurement"]))
        if p.switched:
            evidence = switches[p.decision]
            trigger = evidence["packet"]
            _check(
                evidence["contract"] == c
                and D(evidence["unit"]) == p.unit
                and type(evidence["retry"]) is bool
                and trigger["session"] == b["session"]
                and trigger["instrument"] == b["native"]
                and trigger["observed"] == p.observed
                and trigger["decision"] == p.decision
                and trigger["side"] == ("LONG" if p.target > 0 else "SHORT")
                and trigger["funding_deadline"] == p.deadline
                and pin(trigger["ddo"])
                and float(events[i + 1]["event"]["effective_at"]) == p.stamp,
                "TRIGGER",
            )
            turns.append(
                dict(
                    _split(p, r, events[i], events[i + 1]),
                    retry=evidence["retry"],
                    ddo=trigger["ddo"],
                )
            )
    _check(len(turns) == len(parents), "OPEN_PARENT")
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            productive_apply_authorized=False,
            slot=b["slot"],
            session=b["session"],
            native=b["native"],
            quote=b["quote"],
            source=trusted,
            capital=capital_pin,
            rows=closed,
            turns=turns,
            open_tail_excluded=len(rows) - len(closed),
        )
    )


def _replay(base, store, run, slot, anchor, prior):
    session = run.session(slot)
    binding = study._binding_path(store, session)
    path = store / session / study.NAME
    result = path.with_name(turn.MODEL if slot == 2 else study.COMPARISON)
    bridge = study.bridge
    files = bridge.file_snapshot([binding, path, result])
    _check(pin(anchor) and digest_v1(bridge._read(binding)) == anchor, "BINDING")
    batch = study._batch(base, store, run, slot)
    _check(batch["created"] == run.created and batch["switches"], "SESSION")
    first = next(study._turns(batch))[1]
    contract = first["contract"]
    _check(all(e["contract"] == contract for _, e in study._turns(batch)), "CONTRACT")
    selected = study._selected(store, batch)
    if prior is not None:
        previous = prior["batch"]
        model = turn.latest(store, contract, batch["created"])
        _check(
            selected
            and digest_v1(selected[2]) == digest_v1(prior)
            and model
            and model["study"] == digest_v1(prior)
            and previous["admission"] != batch["admission"]
            and {r["parent"] for r in previous["rows"]}.isdisjoint(
                r["parent"] for r in batch["rows"]
            ),
            "SPLIT",
        )
    record = study._record(batch, bridge._read(path)["frozen_at"], prior)
    study._require_packet(path, record, "TURN_STUDY")
    body, decision, sources, missing, check = study._prepare_decision(
        base, store, batch, record, result
    )
    _check(body is not None, "DECISION")
    if sources:
        files.update(bridge.file_snapshot(sources))
    files.update(dict.fromkeys(missing))
    check(bridge.verify_receipt(store, run, slot, batch["admission"]))
    study._require_packet(result, body, "TURN_RESULT")
    study._require_packet(binding, study._binding(record, prior, body), "TURN_BINDING")
    bridge.check_snapshot(files, "TURN_CHANGED")
    return record, decision, files


@accounting_decimal_context_v1()
def replay(base, store, development, independent, *, binding2, binding5):
    """Cold read only. Require the selected plan and read model to share one origin."""
    attribution._offline()
    with study.bridge.original_inputs("TURN_CHANGED"):
        prior, model, files = _replay(base, store, development, 2, binding2, None)
        current, decision, later = _replay(base, store, independent, 5, binding5, prior)
        study.bridge.check_snapshot(files, "TURN_CHANGED")
        study.bridge.check_snapshot(later, "TURN_CHANGED")
        return sealed(
            dict(
                schema=VERSION,
                authority="NONE",
                productive_apply_authorized=False,
                training_allowed=False,
                independent_quality_proven=False,
                binding2=binding2,
                binding5=binding5,
                plan=digest_v1(prior),
                study=digest_v1(current),
                model=model,
                score=current["result"],
                reversal_activity={
                    str(record["batch"]["slot"]): study.reversal_activity(record["batch"]["rows"])
                    for record in (prior, current)
                },
                decision=decision,
            )
        )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("paper2", "paper5", "study", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "05b" else None)
        for k, v in start.routes(raw).items()
    }
