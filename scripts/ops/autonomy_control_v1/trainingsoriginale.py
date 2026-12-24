"""Read-only conversion of regular Paper 2 receipts into development evidence."""

from collections import Counter
from decimal import Context, Decimal, localcontext
from pathlib import Path
import re

from scripts.ops import scheduled_double_play_source_v1 as tape
from scripts.ops import scheduled_double_play_study_v1 as turn
from src.experiments import double_play_comparison_v1 as comparison
from src.experiments import double_play_forecast_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, pin
from src.ops.bounded_peaktrade_system_composition_v1.paper_switch_review_v1 import (
    review_pending_switch,
)
from . import steuerung as ctl
from .entwicklung import study, NS
from .entwicklungsakte import check


@turn.accounting_decimal_context_v1()
def proofs(root, points):
    """Independently replay the trigger chain, including delayed executions."""
    lane = "LANE_2"
    ar = tape._Archive(root, lane)
    handoff = tape.Slot2PaperDdoHandoff(root, tape.canonical_digest_v1(ar.profile), lane)
    context = handoff._context()
    booked = handoff._bookings(context)[0]
    opening, decisions = tape._index(root)
    policy = tape.pc.load_paper_liquidity_policy_v1(Path(tape.__file__).resolve().parents[2])
    last = tape.read_occupied_scope_mark_snapshot_v1(handoff.ledger_path.parent)
    cache = {}
    state = tape._initial(ar, opening, last, len(points), cache)
    blocked = tape._blocked_sources(root)
    result = {}
    for p, path in zip(points, sorted((handoff.directory / "cycles").glob("*.json")), strict=True):
        payload = handoff._read_packet(tape.source._input(path), context)
        b = payload["batch"]
        record = booked.get(p.decision)
        folder, row = decisions.pop(p.decision)
        market, stamp = tape._market(ar, policy, folder, row, b, record)
        check(
            b["decision"] == p.decision
            and b["episode"] == p.episode
            and stamp == p.stamp
            and p.source
            == tape.canonical_digest_v1(
                dict(ddo=payload["digest"], inputs=market.source_hashes, result=row)
            )
            and p.observed == market.observed_unix
            and p.book == market.book
            and p.mark == market.mark,
            "TAPE",
        )
        trigger = tape._trigger(ar, policy, folder, b, market, record, blocked)
        state = tape._advance(state, b, trigger, cache)
        if not p.switched:
            continue
        review = None
        execution = market.source_hashes["mark"]
        if execution != b["mark_hash"]:
            review = review_pending_switch(
                state, market, p.episode, "long" if p.old > 0 else "short"
            )
            review.pop("scope")
            check(
                review["mark_sha256"] == execution
                and b["event"] < review["event"] <= p.observed
                and review["confirmed"] is (review["counter_move"] >= review["distance"] > 0),
                "REVIEW",
            )
        result[p.decision] = dict(
            trigger=b["event"],
            trigger_mark=b["mark_hash"],
            execution_mark=execution,
            book=market.source_hashes["book"],
            review=review,
        )
    check(not decisions and state == last and set(result) == set(booked), "COVERAGE")
    return result


def export(name, meta, points, evidence):
    with localcontext(Context(prec=28)):
        return _measure(name, meta, points, evidence)


def _measure(name, meta, points, evidence):
    counts = {
        side: Counter(raw=0, common=0, measured=0, late=0, excluded=0) for side in ("LONG", "SHORT")
    }
    batch = dict(session=name, packets=[], sources=[], targets=[])
    times = [p.book_time for p in points]
    check(
        times == sorted(times) and set(evidence) == {p.decision for p in points if p.switched},
        "ORDER",
    )
    diverged = False
    for i, p in enumerate(points):
        if not p.switched:
            continue
        side = "LONG" if p.target > 0 else "SHORT"
        c = counts[side]
        c["raw"] += 1
        proof = evidence[p.decision]
        review = proof["review"]
        close = p.cash(-p.old)
        cash = p.cash(p.target - p.old)
        check(
            close is not None and cash is not None and cash == p.booked and p.old * p.target < 0,
            "BOOKING",
        )
        if diverged or (review is not None and review["confirmed"] is not True):
            c["after_veto" if diverged else "veto"] += 1
            c["excluded"] += 1
            diverged = True
            continue
        c["common"] += 1
        shared = dict(
            decision=p.decision,
            episode=p.episode,
            observed=p.observed,
            old=str(p.old),
            target=str(p.target),
            mark=str(p.mark),
        )
        packet = dict(
            **shared,
            **proof,
            session=name,
            instrument=meta["symbol"],
            currency=meta["quote_currency"],
            trigger_cm=str(p.counter),
            trigger_distance=str(p.distance),
            book_time=p.book_time,
            spread_bps=p.inputs()["spread_bps"],
            unit=str(p.unit),
            fee_rate=str(p.fee),
            funding_deadline=p.deadline,
            close_cash=str(close),
            turn_cash=str(cash),
        )
        w = comparison.window(points, times, i, 60)
        source = dict(
            **shared,
            role="EXIT",
            cohort="COMMON_EXIT",
            counter=str(p.counter),
            distance=str(p.distance),
            book_sha256=proof["book"],
            book=p.book_time,
            deadline=p.deadline,
            stamp=p.stamp,
            windows={"60": w},
        )
        target = dict(
            decision=p.decision,
            horizon_seconds=60,
            window_status=w["status"],
            side=side,
            nominal=str(abs(p.target) * p.unit * p.mark),
            observed=p.observed,
            fill=p.stamp,
        )
        c[w["status"].lower()] += 1
        if w["status"] == "MEASURED":
            target.update(
                {k: w[k] for k in ("end", "known_at", "exit_minus_hold", "turn_minus_exit")}
            )
        else:
            c["excluded"] += 1
        batch["packets"].append(packet)
        batch["sources"].append(source)
        batch["targets"].append(target)
    if batch["packets"]:
        trace = loop.replay(batch["packets"], batch["sources"], batch["targets"], 60)
        for side, head in trace["heads"].items():
            check(
                len(trace["versions"][head]["body"]["samples"]) == counts[side]["measured"],
                "LABELS",
            )
    return batch, counts


def compare_receipt(batch, rows):
    """Match the independent level-by-level repricing against the published owner."""
    exits = {r["decision"]: r for r in rows if r["features"]["action"] == "TURN"}
    for packet, target in zip(batch["packets"], batch["targets"], strict=True):
        row = exits[packet["decision"]]
        window = row["windows"]["60"]
        check(
            row["episode"] == packet["episode"]
            and row["stamp"] == target["fill"]
            and row["observed"] == packet["observed"]
            and row["target"] == packet["target"]
            and window["status"] == target["window_status"],
            "OWNER",
        )
        if window["status"] == "MEASURED":
            check(
                all(target[k] == window[k] for k in ("end", "known_at"))
                and all(
                    Decimal(target[k]) == Decimal(window[k])
                    for k in ("turn_minus_exit", "exit_minus_hold")
                ),
                "CASH",
            )


def collect(sessions, revision, canonical, meta, cutoff, *, snapshot=None):
    """Replay the actual admission chain and pin all sessions across the entire read."""
    files = {}
    batches = []
    reports = {}
    store = ctl.learning
    reason = "TRAINING_CHANGED"
    for name in sessions:
        match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", name)
        check(
            match and match[1] not in (*study.EXCLUDED, "49845966406") and name not in reports,
            "SESSION",
        )
        model = turn.bridge._read(store / name / turn.turn.MODEL)
        check(
            model["session"] == name
            and model["contract"]["revision"] == revision
            and model["contract"]["contract"] == meta,
            "PROFILE",
        )
        model_files = turn.model_snapshot(ctl.receiver, store, model, cutoff // NS)
        with turn.bridge.original_inputs(reason) as inputs:
            plan = turn.bridge._read(store / name / turn.NAME)
            b = plan["batch"]
            run = turn.Run(int(match[1]), revision, b["created"], b["attempt"])
            check(
                not run.manual
                and not run.research
                and run.attempt == 1
                and b["instrument"] == canonical
                and b["native"] == meta["symbol"]
                and turn.digest_v1(plan) == model["study"],
                "SCOPE",
            )
            projection = turn.bridge._projection(run, 2)
            check(
                projection["content_digest"] == b["projection"] and pin(b["projection"]),
                "PROJECTION",
            )
            root = ctl.receiver / "receiver" / name
            with turn.accounting_decimal_context_v1():
                points = list(turn.capture(root, projection["packet"]))
            proof = proofs(root, points)
            batch, counts = export(name, meta, points, proof)
            compare_receipt(batch, b["rows"])
            group = digest(
                dict(
                    session=name,
                    revision=revision,
                    projection=b["projection"],
                    admission=b["admission"],
                    model=turn.digest_v1(model),
                    originals=digest([p.source for p in points]),
                    proof=digest(proof),
                )
            )
            reports[name] = dict(
                created=run.created,
                completed=b.get("completed"),
                group=group,
                counts=counts,
                study=model["study"],
                admission=b["admission"],
                projection=b["projection"],
            )
            batches.append(dict(batch, group=group))
        for source in (model_files, inputs):
            for path, identity in source.items():
                check(files.setdefault(path, identity) == identity, reason)
    turn.bridge.check_snapshot(files, reason)
    if snapshot is not None:
        for path, identity in files.items():
            check(snapshot.setdefault(path, identity) == identity, reason)
    return batches, reports


def no_model(name, revision, instrument, cutoff):
    """An empty result needs the writer's explicit null decision and a replay of the source."""
    store = ctl.learning
    root = store / name
    plan_path = root / turn.NAME
    binding = turn._binding_path(store, name)
    model = root / turn.turn.MODEL
    paths = (plan_path, binding, model)
    check(all(p.resolve() == p for p in paths) and not model.exists(), "MODEL_PATH")
    if not any(p.exists() for p in paths):
        return dict(status="PENDING", samples=0), dict.fromkeys(paths)
    check(plan_path.is_file() and binding.is_file(), "INCOMPLETE_PUBLICATION")
    files = turn.bridge.file_snapshot([plan_path, binding])
    files[model] = None
    plan = turn.bridge._read(plan_path)
    b = plan["batch"]
    origin = turn.Run(int(name.split("-")[1]), revision, b["created"], b["attempt"])
    check(
        origin.session(2) == name == b["session"]
        and not origin.manual
        and not origin.research
        and origin.attempt == 1
        and str(origin.id) not in (*study.EXCLUDED, "49845966406")
        and b["scope"]["implementation"] == revision
        and b["slot"] == 2
        and b["instrument"] == instrument["canonical"]
        and b["native"] == instrument["native"]
        and plan["frozen_at"] * NS < cutoff,
        "EMPTY_SCOPE",
    )
    expected = turn._binding(plan, None, None)
    turn._require_packet(binding, expected, "TURN_MODEL_MISSING")
    for path, body in ((plan_path, plan), (binding, expected)):
        turn.turn.require_publication(path, body, cutoff, "TURN_PLAN_CLOCK")
    receipt = {}
    turn.bridge.verify_receipt(store, origin, 2, b["admission"], completion=receipt)
    files.update(receipt["economics"])
    with turn.bridge.original_inputs("TRAINING_CHANGED") as originals:
        source = turn._batch(ctl.receiver, store, origin, 2)
        check(next(turn._turns(source), None) is None, "TURN_MODEL_MISSING")
        turn._require_packet(
            plan_path, turn._record(source, plan["frozen_at"], None), "EMPTY_REPLAY"
        )
    for path, identity in originals.items():
        check(files.setdefault(path, identity) == identity, "TRAINING_CHANGED")
    turn.bridge.check_snapshot(files, "TRAINING_CHANGED")
    return dict(
        status="NO_TURN",
        samples=0,
        study=expected["study"],
        admission=b["admission"],
        created=origin.created,
    ), files
