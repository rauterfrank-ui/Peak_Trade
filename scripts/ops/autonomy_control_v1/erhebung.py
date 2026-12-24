"""Finite Paper-2 training collection on regular, successful N5 deliveries only."""

import json
import os
import re
from time import time_ns
from types import SimpleNamespace

from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, host
from scripts.ops.scheduled_test_slots_v1.journal import Run, Journal, DURATION
from src.experiments.double_play_comparison_lock_v1 import digest, stamp, pin
from src.ops.filegate_recovery_authority_v1 import _verify
from . import steuerung as ctl, studien, auftragspruefung as orders
from .entwicklungsakte import check
from . import erhebungsjournal as ledger
from src.ops.ranked_slot_run_source_v1 import _global_paper_slot
from .entwicklung import NS, study

FLAG = "PEAK_TRADE_COLLECTION_ONLY"


def instruments(items):
    check(type(items) is list and items, "INSTRUMENTS")
    for item in items:
        check(
            isinstance(item, dict)
            and set(item) == {"canonical", "native"}
            and all(type(s) is str and s and s.strip() == s for s in item.values()),
            "INSTRUMENT",
        )
        slot = _global_paper_slot({"lane": "LANE_2"}, item["canonical"], item["native"])
        base, quote = slot.base_currency, slot.quote_currency
        suffix = "SWAP" if slot.instrument_type == "SWAP" else r"[0-9]{6}"
        family = f"{base}-{quote}"
        if quote == "USD" and slot.instrument_type == "FUTURES" and "_UM_XPERP-" in slot.native_id:
            family += "_UM_XPERP"
        check(
            quote in ("USD", "USDT")
            and slot.settlement_currency == quote
            and re.fullmatch(re.escape(family) + "-" + suffix, slot.native_id),
            "CONTRACT_IDENTITY",
        )
    for field in ("canonical", "native"):
        check(len({i[field] for i in items}) == len(items), "DUPLICATE_INSTRUMENT")


def validate_order(cfg, roles, revision):
    _check_order(cfg, roles, revision, time_ns())


def _check_order(cfg, roles, revision, at):
    check(
        set(cfg)
        == {
            "revision",
            "identity",
            "instruments",
            "generation",
            "previous",
            "reserve_ns",
            "start_ns",
            "end_ns",
            "max_sessions",
            "authority",
        }
        and cfg["authority"] == "NONE"
        and cfg["identity"] == digest(roles)
        and cfg["revision"] == revision
        and pin(cfg["generation"])
        and (cfg["previous"] is None or pin(cfg["previous"]))
        and stamp(cfg["reserve_ns"])
        and type(cfg["max_sessions"]) is int
        and cfg["max_sessions"] > 0
        and stamp(cfg["start_ns"])
        and stamp(cfg["end_ns"])
        and roles["start_ns"] <= cfg["start_ns"] < cfg["end_ns"] - DURATION * NS - cfg["reserve_ns"]
        and at < cfg["end_ns"] <= roles["expires_ns"],
        "COLLECTION_ORDER",
    )
    instruments(cfg["instruments"])


def manifest(release, revision, slots, *, journal=None):
    check(
        release.get("paper_only") is True
        and not {"study", "development"}.intersection(release)
        and slots == [2],
        "COLLECTION_SCOPE",
    )
    ref = release["collection"]
    roles = orders.load(ref["roles"])["register"]
    doc = orders.load(ref["order"])
    cfg = _verify(doc["mandate"], roles["keys"]["mandate"])
    check(
        _verify(doc["review"], roles["keys"]["reviewer"])
        == dict(collection=digest(doc["mandate"]), roles=digest(roles)),
        "COUNTERSIGN",
    )
    validate_order(cfg, roles, revision)
    generation = cfg["generation"]

    def withdrawn():
        if journal is not None:
            ledger.withdraw(journal, generation)

    check(
        orders.roles(ref["roles"], revision, "COLLECT", generation=generation, withdrawn=withdrawn)
        == roles,
        "ROLES_CHANGED",
    )
    return SimpleNamespace(key=digest(cfg), cfg=cfg)


def authorized(plan, revision, slots, journal):
    c = manifest(ctl.permitted(plan, revision), revision, slots, journal=journal)
    check(plan["expires"] * NS >= c.cfg["end_ns"], "PLAN_TOO_SHORT")
    return c


def current(rev):
    check(
        os.environ.get(FLAG) == "1"
        and os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
        and "PEAK_TRADE_DEVELOPMENT_ONLY" not in os.environ
        and ctl.head() == rev,
        "COLLECTION_HOST",
    )
    host.clean_revision(rev)
    plan = ctl.host_plan(rev)
    data = ctl.deployed()
    check(b"erhebung.poll(" in data["receiver_host.py"], "ADAPTER")
    journal = Journal(ctl.receiver / "receiver")
    c = authorized(plan, rev, ctl.slot_binding(data["active-slots.json"], rev), journal)
    ledger.accept(journal, c)
    return c


def instrument(cfg):
    return dict(native=cfg["native_instrument_id"], canonical=cfg["canonical_instrument_id"])


def reservation(c, run, cfg):
    return dict(
        study=c.key,
        block=run.id,
        slot=2,
        signal="collection_v1",
        identity=run.identity(),
        revision=run.sha,
        limit=c.cfg["max_sessions"],
        instrument=instrument(cfg),
        selection=digest(cfg),
    )


def eligible(c, run, deadline):
    now = time_ns()
    return (
        not run.manual
        and not run.research
        and run.attempt == 1
        and run.sha == c.cfg["revision"]
        and str(run.id) not in (*study.EXCLUDED, "49845966406")
        and c.cfg["start_ns"] <= run.created * NS <= now < deadline * NS
        and now + DURATION * NS + c.cfg["reserve_ns"] < c.cfg["end_ns"]
    )


def preview(journal, run, inputs):
    check(
        receiver.checked_run(run.id, run.sha, five=True) == run
        and receiver.requested_slots(journal, run) == [2],
        "SOURCE",
    )
    cfg = host.selection(run, 2, inputs.preview(journal, run).sources(journal))
    check(
        cfg["session_id"] == run.session(2)
        and cfg["lane"] == "LANE_2"
        and cfg["surface"] == "PAPER_EXCHANGE"
        and cfg["authority"] == "NONE"
        and cfg["n5_source"]["repository_sha"] == run.sha,
        "N5",
    )
    return cfg


def close_preparation(journal, run, state):
    with ledger.lane(journal):
        if state == "PREPARING":
            journal.unfinished_preparation(run, 2)
        check(not os.path.lexists(journal.root / run.session(2)), "SESSION_PRESENT")
        journal.change(run, 2, state, "EXPIRED", reason="COLLECTION_WINDOW_ENDED")


def poll(journal, revision, inputs):
    check(journal.root == ctl.receiver / "receiver", "HOST")
    with ctl.work_section(
        ctl.receiver,
        "test-slots",
        revision,
        safe=lambda: all(f.done() for f in inputs.workers.active.values()),
    ):
        worker = inputs.workers.active.get(2)
        if worker and not worker.done():
            return {}
        activated = journal.sweep()
        pending = ledger.outstanding(journal)
        for run, held, state in pending:
            if state == "PREPARING" and time_ns() >= journal.deadline(run) * NS:
                close_preparation(journal, run, state)
            elif state in ("STARTING", "UNCERTAIN"):
                if ledger.retire(journal, run):
                    continue
                if (
                    run.sha == revision
                    and (journal.root / run.session(2) / "closeout.json").is_file()
                ):
                    host.drive(journal, run, 2, None, reconcile=True)
                return {}
        c = current(revision)
        for run, held, state in ledger.outstanding(journal):
            if state not in ("QUEUED", "PREPARING"):
                return {}
            if held["study"] != c.key or not eligible(c, run, journal.deadline(run)):
                close_preparation(journal, run, state)
                continue
            cfg = preview(journal, run, inputs)
            check(
                held == reservation(c, run, cfg) and journal.plan(run)["requested"] == [2],
                "CHANGED",
            )
            check(
                current(revision).key == c.key and eligible(c, run, journal.deadline(run)),
                "CHANGED",
            )
            return {run.id: inputs.schedule(journal, run, None)}
        for item in reversed(receiver._deliveries(revision)["workflow_runs"]):
            if (
                item["head_sha"] != revision
                or item.get("display_title") != receiver.FIVE_SLOT_TITLE
            ):
                continue
            run = Run.from_github(item, revision)
            if (
                run.created < activated
                or not eligible(c, run, journal.deadline(run))
                or studien.reservation(journal, run)
            ):
                continue
            with journal.transaction() as db:
                if not ledger.available(db, c.key, run.id):
                    continue
            cfg = preview(journal, run, inputs)
            check(
                current(revision).key == c.key and eligible(c, run, journal.deadline(run)),
                "CHANGED",
            )
            if instrument(cfg) not in c.cfg["instruments"]:
                ledger.skip(journal, run, c, instrument(cfg), digest(cfg))
                continue
            if journal.enqueue(run, requested=[2], study=reservation(c, run, cfg)):
                return {run.id: inputs.schedule(journal, run, None)}
        return {}


def before_start(root):
    match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s2", root.name)
    check(match and root.parent == ctl.receiver / "receiver" and root.resolve() == root, "SESSION")
    journal = Journal(root.parent)
    candidates = [
        r
        for r, _, state in ledger.outstanding(journal)
        if r.id == int(match[1]) and state == "STARTING"
    ]
    check(len(candidates) == 1, "STARTING")
    run = candidates[0]
    job = journal.job(run, 2)
    try:
        rev = json.loads(ctl.private(root.parent / "active-slots.json"))["revision"]
        check(run.sha == rev and receiver.checked_run(run.id, rev, five=True) == run, "SOURCE")
        cfg = json.loads(job["binding"])["config"]
        c = current(rev)
        held = reservation(c, run, cfg)
        check(
            journal.plan(run)["requested"] == [2]
            and cfg["lane"] == "LANE_2"
            and cfg["session_id"] == root.name
            and instrument(cfg) in c.cfg["instruments"]
            and studien.reservation(journal, run) == held,
            "COLLECTION_BINDING",
        )
        deadline = journal.deadline(run)
        check(current(rev).key == c.key, "CHANGED")
        with journal.transaction() as db:
            check(
                ledger.valid(db, c.key) == c.cfg
                and studien.reservation_in(db, run) == held
                and journal._verify(db, run)[2] == job
                and not db.execute(
                    "SELECT 1 FROM collection_refusal_v2 WHERE run=?", (run.id,)
                ).fetchone(),
                "RESERVATION",
            )
            check(eligible(c, run, deadline) and not ctl.paused(), "WITHDRAWN")
            check(
                db.execute(
                    "INSERT OR IGNORE INTO collection_dispatch_v1 VALUES(?,?)", (run.id, c.key)
                ).rowcount
                == 1,
                "ALREADY_STARTED",
            )
    except Exception as exc:
        ledger.refusal(journal, run, host.reason(exc))
        raise


def training(inventory, revision, cutoff, *, exclusions=None, snapshot=None):
    from . import trainingsoriginale as originals

    check(stamp(cutoff) and cutoff <= time_ns(), "CUTOFF")
    files = {}
    for group in inventory["groups"]:
        profiles = {}
        for name in group["sessions"]:
            check(re.fullmatch(r"scheduled-[1-9][0-9]*-s2", name), "SESSION")
            path = ctl.learning / name / originals.turn.turn.MODEL
            try:
                model = originals.turn.bridge._read(path)
            except (FileNotFoundError, ValueError):
                if os.path.lexists(path):
                    raise
                detail, inputs = originals.no_model(name, revision, group, cutoff)
                for source, identity in inputs.items():
                    check(files.setdefault(source, identity) == identity, "TRAINING_CHANGED")
                if exclusions is None:
                    check(detail["status"] == "NO_TURN", "PENDING")
                else:
                    exclusions[name] = detail
                continue
            meta = model["contract"]["contract"]
            check(meta["symbol"] == group["native"], "PROFILE")
            profiles.setdefault(digest(meta), (meta, []))[1].append(name)
        for profile, (meta, names) in profiles.items():
            opts = {} if exclusions is None and snapshot is None else dict(snapshot=files)
            batches, reports = originals.collect(
                names, revision, group["canonical"], meta, cutoff, **opts
            )
            yield dict(
                revision=revision,
                canonical=group["canonical"],
                native=group["native"],
                profile=profile,
                metadata=meta,
                cutoff_ns=cutoff,
                batches=batches,
                reports=reports,
                authority="NONE",
            )

    if files:
        originals.turn.bridge.check_snapshot(files, "TRAINING_CHANGED")
        if snapshot is not None:
            for path, identity in files.items():
                check(snapshot.setdefault(path, identity) == identity, "TRAINING_CHANGED")


def report(revision, cutoff, *, diagnose=False):
    from . import trainingsoriginale as originals

    check(stamp(cutoff) and cutoff <= time_ns(), "CUTOFF")
    path = ctl.receiver / "receiver" / "jobs.sqlite"
    roster = ledger.balance(path, revision)
    excluded = {}
    profiles = {}
    snapshot = {}
    blocked = {}
    for group in roster["groups"]:
        for name in group["sessions"]:
            single = dict(groups=[dict(group, sessions=[name])])
            try:
                items = list(
                    training(single, revision, cutoff, exclusions=excluded, snapshot=snapshot)
                )
            except (ValueError, OSError, TypeError, KeyError, IndexError, ArithmeticError) as err:
                if not diagnose:
                    raise
                blocked[name] = (
                    str(err) if re.fullmatch("[A-Z0-9_]+", str(err)) else type(err).__name__
                )
                continue
            for item in items:
                index = (item["canonical"], item["native"], item["profile"])
                if index in profiles:
                    profiles[index]["batches"].extend(item["batches"])
                    profiles[index]["reports"].update(item["reports"])
                else:
                    profiles[index] = item
    if snapshot:
        originals.turn.bridge.check_snapshot(snapshot, "TRAINING_CHANGED")
    groups = [] if blocked else list(profiles.values())
    check(roster == ledger.balance(path, revision), "INVENTORY_CHANGED")
    return dict(
        **roster,
        training=groups,
        blocked=blocked,
        exclusions=excluded,
        revision=revision,
        cutoff_ns=cutoff,
        authority="NONE",
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Read-only collection inventory and verified originals"
    )
    parser.add_argument("revision")
    parser.add_argument("--cutoff-ns", type=int)
    args = parser.parse_args()
    roster = (
        ledger.balance(ctl.receiver / "receiver" / "jobs.sqlite", args.revision)
        if args.cutoff_ns is None
        else report(args.revision, args.cutoff_ns, diagnose=True)
    )
    print(json.dumps(roster, sort_keys=True, allow_nan=False))
    if roster.get("blocked"):
        raise SystemExit(2)
