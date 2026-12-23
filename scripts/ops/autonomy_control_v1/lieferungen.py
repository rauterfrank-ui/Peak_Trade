"""Reconcile prospective delivery opportunities with receiver evidence at study closure."""

from pathlib import Path
import json

from scripts.ops.scheduled_test_slots_v1.journal import Journal, require, encode, plan_for
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read
from src.experiments import double_play_study_peer_v1 as peer
from src.experiments.double_play_study_sources_v1 import raw

VERSION = "study_deliveries.v1"


def _exists(db, table):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()


def refused(queue, c, task, mark, now, reason, run=None):
    """The first occurrence per reason and opportunity survives repeated polling."""
    if task["slot"] not in (4, 5):
        return
    record = dict(
        study=c.key,
        revision=c.cfg["revision"],
        block=task["block"],
        slot=task["slot"],
        window=digest(task["window"]),
        mark_ns=mark,
        reason=reason,
        run=run,
    )
    identity = digest(record)
    with queue.transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS study_refusals_v1(
            study TEXT NOT NULL,identity TEXT PRIMARY KEY,packet TEXT NOT NULL)""")
        db.execute(
            "INSERT OR IGNORE INTO study_refusals_v1 VALUES(?,?,?)",
            (c.key, identity, encode(sealed(dict(record, at_ns=now)))),
        )
        prior = json.loads(
            db.execute(
                "SELECT packet FROM study_refusals_v1 WHERE identity=?", (identity,)
            ).fetchone()[0]
        )
        value = read(prior, prior["sha256"])
        require(
            value == dict(record, at_ns=value["at_ns"]) and value["at_ns"] <= now, "STUDY_REFUSAL"
        )


def _attempt(db, c, index, slot, window, run, binding, prior):
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    source = json.loads(binding)
    row = db.execute(
        """SELECT r.source,r.first_attempt,r.deadline,j.session,j.binding,j.state,j.reason
                 FROM runs r JOIN jobs j ON j.run=r.id WHERE r.id=? AND j.slot=?""",
        (run, slot),
    ).fetchone()
    require(
        row
        and row["source"] == source["identity"]
        and source["study"] == c.key
        and source["block"] == index
        and source["slot"] == slot
        and source["window"] == window
        and source["revision"] == c.cfg["revision"],
        "STUDY_DELIVERY_BINDING",
    )
    actual = Run(
        run,
        source["revision"],
        int(row["deadline"]) - c.cfg["operations"]["max_age_s"],
        row["first_attempt"],
    )
    require(
        actual.identity() == row["source"] and slot in plan_for(db, actual)["requested"],
        "STUDY_DELIVERY_PLAN",
    )
    changes = [
        dict(state=e[0], at_ns=int(e[1] * 10**9))
        for e in db.execute(
            "SELECT state,at FROM events WHERE run=? AND slot=? ORDER BY rowid", (run, slot)
        )
    ]
    return dict(
        run=run,
        prior=prior,
        session=row["session"],
        source=digest(source),
        state=row["state"],
        binding=digest(row["binding"]) if row["binding"] else None,
        expired_unused=row["reason"] == "TEST_START_WINDOW_ENDED"
        and row["state"] == "EXPIRED"
        and row["binding"] is None
        and all(x["state"] == "QUEUED" for x in changes),
        reason=row["reason"],
        events=changes,
    )


def _collect(db, c, table):
    slots = {}
    require(len(c.schedule) == 2 * len(table["windows"]), "STUDY_DELIVERY_SCHEDULE")
    for row in c.schedule:
        i, slot = row["block"], row["slot"]
        require(
            slot in (4, 5) and 0 <= i < len(table["windows"]) and (i, slot) not in slots,
            "STUDY_DELIVERY_SCHEDULE",
        )
        b = table["windows"][i]
        window = b["shadow" if slot == 4 else "paper"]
        slots[i, slot] = dict(row, window=window, refusals=[], attempts=[], status=b["status"])
    if _exists(db, "study_refusals_v1"):
        for identity, packet in db.execute(
            "SELECT identity,packet FROM study_refusals_v1 WHERE study=? ORDER BY identity",
            (c.key,),
        ):
            p = json.loads(packet)
            item = read(p, p["sha256"])
            target = slots[item["block"], item["slot"]]
            require(
                item["study"] == c.key
                and item["revision"] == c.cfg["revision"]
                and item["window"] == target["window"]
                and digest({k: v for k, v in item.items() if k != "at_ns"}) == identity,
                "STUDY_REFUSAL",
            )
            target["refusals"].append(item)
    if _exists(db, "study_slots_v1"):
        second = _exists(db, "study_replacements_v1")
        for run, i, slot, binding in db.execute(
            "SELECT run,block,slot,binding FROM study_slots_v1 WHERE study=?", (c.key,)
        ):
            target = slots[i, slot]
            target["attempts"].append(
                _attempt(db, c, i, slot, target["window"], run, binding, None)
            )
            if second:
                for other, repl in db.execute(
                    "SELECT run,binding FROM study_replacements_v1 WHERE prior=?", (run,)
                ):
                    require(target["attempts"][0]["expired_unused"], "STUDY_REPLACEMENT")
                    target["attempts"].append(
                        _attempt(db, c, i, slot, target["window"], other, repl, run)
                    )
    for (i, slot), entry in slots.items():
        b = table["windows"][i]
        if entry["attempts"]:
            entry["delivery"] = "RECORDED"
        elif entry["refusals"]:
            entry["delivery"] = "REFUSED"
        elif b["status"] in ("DESIGN_REJECTED", "NOT_REACHED"):
            entry["delivery"] = b["status"]
        elif slot == 5 and b.get("step", "").startswith(("REGISTER", "SHADOW")):
            entry["delivery"] = "NOT_REACHED"
        elif b.get("reason") in ("MISSED_SHADOW_BIND", "MISSED_PAPER_BIND") and b["step"] == (
            "SHADOW_BIND" if slot == 4 else "PAPER_BIND"
        ):
            entry["delivery"] = "EXPIRED_NO_RECEIPT"
        else:
            entry["delivery"] = "UNKNOWN"
    return list(slots.values())


def close(c, ack):
    """Freeze once at the receiver. A lost publication is replayed from the same bytes."""
    report = ack["research"]
    body = read(report, report["sha256"])
    require(ack["task"] is None and body["study"] == c.key == digest(c.p), "STUDY_DELIVERY_SCOPE")
    table = read(body["coverage"], body["coverage"]["sha256"])
    scope = dict(
        schema=VERSION,
        study=c.key,
        head=ack["head"],
        report=report["sha256"],
        coverage=body["coverage"]["sha256"],
        revision=c.cfg["revision"],
        authority="NONE",
    )
    address = digest(scope)
    folder = Path(c.cfg["requests"])
    queue = Journal(c.directory.receiver)
    with queue.transaction() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS study_deliveries_v1(study TEXT PRIMARY KEY,packet TEXT NOT NULL)"
        )
        saved = db.execute(
            "SELECT packet FROM study_deliveries_v1 WHERE study=?", (c.key,)
        ).fetchone()
        if not saved:
            packet = sealed(dict(scope, slots=_collect(db, c, table)))
            db.execute("INSERT INTO study_deliveries_v1 VALUES(?,?)", (c.key, encode(packet)))
        else:
            packet = json.loads(saved[0])
        value = read(packet, packet["sha256"])
        require(value == dict(scope, slots=value["slots"]), "STUDY_DELIVERY_READBACK")
    target = folder / (address + ".json")
    if not target.exists():
        peer.publish(folder, address, packet)
    require(json.loads(raw(target)) == packet, "STUDY_DELIVERY_READBACK")
    return dict(address=address, sha256=packet["sha256"])
