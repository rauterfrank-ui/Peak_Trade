"""One prospective successor per closed report, serialized with study registration."""

import json
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin


def check(ok):
    if not ok:
        raise ValueError("STUDY_SUCCESSION")


def pending(db, study):
    """The release digest names a new round. Only the original round uses the old addresses."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_successions_v1'"
    ).fetchone():
        return None, None
    attempt, active = None, None
    for packet, proof in db.execute(
        "SELECT packet,proof FROM study_successions_v1 WHERE study=? ORDER BY seq", (study,)
    ):
        event = json.loads(packet)
        check(event["study"] == study and digest(event) == proof and event["round"] == attempt)
        step = event["event"]
        if active:
            check(
                active["event"] != "REGISTERED"
                and step in ("EXPIRED", "LINKED" if active["event"] == "SELECTED" else "REGISTERED")
            )
            check(all(event.get(k) == v for k, v in active.items() if k != "event"))
        else:
            check(step in ("EXPIRED", "SELECTED"))
        if step == "EXPIRED":
            attempt, active = proof, None
        else:
            active = event
    return attempt, active


def record(db, study, expected, event):
    db.execute("""CREATE TABLE IF NOT EXISTS study_successions_v1(
        seq INTEGER PRIMARY KEY,study TEXT NOT NULL,packet BLOB NOT NULL,proof TEXT UNIQUE NOT NULL)""")
    check(
        expected == pending(db, study) and event["study"] == study and event["round"] == expected[0]
    )
    check(pin(event["report"]) and pin(event["head"]))
    proof = digest(event)
    db.execute(
        "INSERT INTO study_successions_v1(study,packet,proof) VALUES(?,?,?)",
        (study, encode(event), proof),
    )
    check(
        pending(db, study)
        == ((proof, None) if event["event"] == "EXPIRED" else (expected[0], event))
    )


def require_unused(db, link, child):
    # A missing child alone is insufficient. Verify the closed parent and durable usage as well.
    from src.experiments import double_play_study_store_v1 as store

    state = store.latest(db, link["study"])
    check(state and state["head"] == link["head"] and state["research"]["sha256"] == link["report"])
    check(
        not db.execute(
            "SELECT 1 FROM used_v1 WHERE kind='followup' AND value=?", (link["report"],)
        ).fetchone()
    )
    if child:
        check(not db.execute("SELECT 1 FROM study_v1 WHERE study=?", (child,)).fetchone())


def register(db, program, directory, now):
    """Called under the very same BEGIN IMMEDIATE as the original followup claim."""
    link = program["research_parent"]
    key = link["study"]
    attempt, active = pending(db, key)
    if active is None and attempt is None:
        return  # independent direct registration without the operations planner
    child = digest(program)
    check(
        active
        and active["event"] == "LINKED"
        and active["child"] == child
        and active["head"] == link["head"]
        and active["report"] == link["report"]
        and active["linked_ns"] <= now < active["deadline_ns"]
    )
    check(
        directory.get("withdrawals", child, optional=True) is None
        and digest(directory.get("orders", child)) == active["order"]
    )
    record(db, key, (attempt, active), dict(active, event="REGISTERED", registered_ns=now))
