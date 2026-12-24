"""Narrow a separately approved Paper receiver. No manual start, retries or clock source."""

import json
import os
import re
from pathlib import Path
from time import time_ns

from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, host
from scripts.ops.scheduled_test_slots_v1.journal import Run, Journal, DURATION
from src.experiments.double_play_comparison_lock_v1 import digest
from . import steuerung as ctl, studien
from .entwicklungsakte import Series, FLOW, check
from .entwicklung import NS, study

FLAG = "PEAK_TRADE_DEVELOPMENT_ONLY"


def manifest(release, revision, slots):
    check(release.get("paper_only") is True and "study" not in release and slots == [1, 2], "SCOPE")
    ref = release["development"]
    raw = ctl.private(Path(ref["path"]))
    check(ctl.sha(raw) == ref["digest"], "MANIFEST")
    series = Series(json.loads(raw), revision)
    check(time_ns() < series.cfg["expires_ns"], "EXPIRED")
    return series


def approved(release, revision, slots, *, registry=None, observe=True):
    series = manifest(release, revision, slots)
    from .rollenakte import admitted

    ref = release["development"]["roles"]
    register = admitted(ref, revision, series.keys, registry=registry, observe=observe)
    check(
        series.cfg["keys"] == register["keys"]
        and series.cfg["expires_ns"] <= register["expires_ns"]
        and "collection" not in release,
        "ROLES",
    )
    series.register = register
    rows, _, _ = series.snapshot()
    if rows:
        payload = rows["OPEN"]["event"]["body"]["payload"]
        check(
            series.cfg["identity"] == digest(dict(roles=digest(register), payload=digest(payload))),
            "IDENTITY",
        )
    return series


def current(rev):
    host.clean_revision(rev)
    release = ctl.permitted(ctl.host_plan(rev), rev)
    data = ctl.deployed()
    check(b"entwicklungsbetrieb.poll(" in data["receiver_host.py"], "ADAPTER")
    return approved(
        release, rev, ctl.slot_binding(data["active-slots.json"], rev), registry=ctl.directory
    )


def gate(series):
    rev = series.cfg["revision"]
    check(ctl.head() == rev and current(rev).key == series.key, "REVISION")


def deadline(series, rows, run, slot, expires):
    init = rows["OPEN"]["result"]
    spec = init["state"]["body"]["spec"]
    w = spec["windows"][str(slot)]
    issued = rows[f"ORDER{slot}"]
    now = time_ns()
    end = min(expires * NS, w["end_ns"] - DURATION * NS - series.cfg["reserve_ns"])
    if slot == 1:
        target = issued["result"]["prediction"]["body"]["target_ns"]
        end = min(end, target - spec["pair"]["compatibility"]["horizon_seconds"] * NS)
        check(target < now + DURATION * NS, "TARGET")
    else:
        terms = spec["terms"]
        end = min(end, study.shadow.ns(terms["funding_due"]))
        check(study.shadow.ns(terms["end"]) <= now + DURATION * NS, "PAPER_END")
    check(
        str(run.id) not in (*study.EXCLUDED, *init["runs"])
        and not run.manual
        and not run.research
        and run.attempt == 1
        and run.sha == series.cfg["revision"]
        and issued["accepted_ns"] < run.created * NS <= now
        and w["start_ns"] <= now < end,
        "WINDOW",
    )
    return int(end)


def poll(journal, revision, inputs):
    check(
        os.environ.get(FLAG) == "1"
        and os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
        and journal.root == ctl.receiver / "receiver",
        "HOST",
    )
    with ctl.work_section(
        ctl.receiver,
        "test-slots",
        revision,
        safe=lambda: all(f.done() for f in inputs.workers.active.values()),
    ):
        series = current(revision)
        rows, head, confirmed = series.snapshot()
        slot = {2: 1, 6: 2}.get(len(rows))
        if not confirmed or slot is None:
            return {}
        response = receiver._deliveries(revision)
        activated = journal.sweep()
        after = rows[f"ORDER{slot}"]["accepted_ns"]
        for item in reversed(response["workflow_runs"]):
            if (
                item["head_sha"] != revision
                or item.get("display_title") != receiver.FIVE_SLOT_TITLE
            ):
                continue
            run = Run.from_github(item, revision)
            if run.created < activated or run.created * NS <= after or run.attempt != 1:
                continue
            expires = journal.deadline(run)
            if time_ns() >= expires * NS:
                continue
            check(
                receiver.checked_run(run.id, revision, five=True) == run
                and receiver.requested_slots(journal, run) == [1, 2],
                "SOURCE",
            )
            held = dict(
                study=series.key,
                block=0,
                slot=slot,
                signal="development_v1",
                identity=run.identity(),
                revision=revision,
                head=head,
            )
            gate(series)
            deadline(series, rows, run, slot, expires)
            check(series.snapshot()[1:] == (head, True), "CHANGED")
            if journal.enqueue(run, requested=[slot], study=held) is None:
                return {}
            return {run.id: inputs.schedule(journal, run, None)}
        return {}


def binding(journal, run, slot, series, head, expected):
    check(
        studien.reservation(journal, run)
        == dict(
            study=series.key,
            block=0,
            slot=slot,
            signal="development_v1",
            identity=run.identity(),
            revision=run.sha,
            head=head,
        )
        and journal.plan(run)["requested"] == [slot],
        "RESERVATION",
    )
    job = journal.job(run, slot)
    check(job["state"] in expected, "JOB")
    return json.loads(job["binding"])


def before_start(root):
    match = re.fullmatch(r"scheduled-([1-9][0-9]*)-s([12])", root.name)
    check(match and root.parent == ctl.receiver / "receiver" and root.resolve() == root, "SESSION")
    journal = Journal(root.parent)
    revision = json.loads(ctl.private(root.parent / "active-slots.json"))["revision"]
    series = current(revision)
    slot = int(match[2])
    run = receiver.checked_run(int(match[1]), revision, five=True)
    rows, head, confirmed = series.snapshot()
    check(confirmed and FLOW[len(rows)] == f"SELECT{slot}", "START")
    bound = binding(journal, run, slot, series, head, {"STARTING"})
    cfg = bound["config"]
    spec = rows["OPEN"]["result"]["state"]["body"]["spec"]
    c = spec["contract"]
    check(
        cfg["lane"] == f"LANE_{slot}"
        and cfg["session_id"] == run.session(slot) == root.name
        and cfg["native_instrument_id"] == c["instrument"]
        and cfg["canonical_instrument_id"] == series.cfg["canonical"],
        "LANE",
    )
    expiry = deadline(series, rows, run, slot, journal.deadline(run))
    now = time_ns()
    mode, role = study.lock.SLOTS[slot]
    selection = dict(
        order=rows[f"ORDER{slot}"]["result"]["order"]["sha256"],
        session=root.name,
        created_ns=run.created * NS,
        selected_ns=int(bound["dispatch_at"] * NS),
        slot=slot,
        role=role,
        mode=mode,
        selector=c["selector"],
        rotation=c["rotation"],
        compatibility=spec["pair"]["compatibility"],
        data=spec["windows"][str(slot)]["data"],
        start_ns=now,
    )
    event = dict(
        series=series.key,
        previous=head,
        action=f"SELECT{slot}",
        issued_ns=now,
        expires_ns=expiry,
        payload=dict(selection=selection, binding=bound, run=vars(run)),
    )
    series.advance(event, gate=lambda: gate(series), select=True)
    check(not ctl.paused() and time_ns() < expiry, "START_EXPIRED")


def returned(series, rows, slot):
    event = rows[f"SELECT{slot}"]["event"]
    payload = event["payload"]
    run = Run(**payload["run"])
    journal = Journal(ctl.receiver / "receiver")
    b = binding(journal, run, slot, series, event["previous"], {"RETURNED", "RECONCILED"})
    check(b == payload["binding"], "CHANGED")
    root = journal.root / run.session(slot)
    check(root.resolve() == root, "ROOT")
    result = host.read_completion(
        slot, root, b["config"], run.sha, b["profile_digest"], b["dispatch_at"]
    )
    check(result == ("SHADOW_BUNDLE_VERIFIED" if slot == 1 else "WINDOW_ENDED_OCCUPIED"), "RETURN")
    if slot == 2:
        from hashlib import sha256

        files = {}
        for name in ("window.json", "closeout.json", "paper-profile.json"):
            path = root / name
            check(path.resolve() == path and path.is_file(), "ARCHIVE")
            files[name] = sha256(path.read_bytes()).hexdigest()
        window = json.loads((root / "window.json").read_bytes())
        check(window["started_at"] + DURATION <= time_ns() / NS, "EARLY_END")

        return files
    return result


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("operation", choices=["status", "advance", "confirm", "audit"])
    parser.add_argument("file", type=Path, nargs="?")
    args = parser.parse_args()
    if args.operation == "audit":
        series = Series(json.loads(ctl.private(args.file)), args.revision)
        proof = series.audit()
        print(
            json.dumps(
                dict(
                    head=proof["head"],
                    series=series.key,
                    receipt=proof["receipt"],
                    authority="NONE",
                )
            )
        )
        return
    series = current(args.revision)
    if args.operation == "advance":
        from . import auftragspruefung as orders

        event = json.loads(ctl.private(args.file), object_pairs_hook=orders.unique)
        if event["body"]["action"] == "OPEN" and not series.snapshot()[0]:
            orders.verify_command(series, event)
        series.advance(event, gate=lambda: gate(series))
    if args.operation == "confirm":
        gate(series)
        series.confirm(json.loads(ctl.private(args.file)), gate=lambda: gate(series))
    rows, head, confirmed = series.snapshot()
    print(
        json.dumps(
            dict(
                series=series.key,
                head=head,
                confirmed=confirmed,
                steps=list(rows),
                authority="NONE",
            )
        )
    )


if __name__ == "__main__":
    main()
