"""Finite UTC windows, replay on a fresh process, no host changes."""

import json
import subprocess

import pytest

from src.experiments import double_play_daily_report_v1 as report
from src.experiments.double_play_daily_report_v1 import digest, sealed

DAY = "2026-12-15"
NEXT = "2026-12-16"
START, END = report.span(DAY)


def source():
    session = "scheduled-1-s2"
    cases = [
        dict(
            case=digest("one"),
            session=session,
            stage="KNOWN",
            at=END - 10,
            receipt=digest("admission"),
        ),
        dict(
            case=digest("one"),
            session=session,
            stage="COMPLETED",
            at=END,
            receipt=digest("done"),
            parent=digest("admission"),
            recovered=False,
        ),
    ]
    events = [
        dict(state="STARTING", at=START + 12, reason=None),
        dict(state="RETURNED", at=START + 120, reason="WINDOW_ENDED_OCCUPIED"),
    ]
    jobs = {
        session: dict(events=events, result=dict(start=START + 13, kind="WINDOW_ENDED_OCCUPIED"))
    }
    return dict(
        runs=[dict(id=1, created=START + 10, deadline=START + 100, origin="schedule")],
        jobs=jobs,
        receipts=cases,
        log=[],
    )


def test_cutoff_and_manual_separation():
    data = source()
    data["runs"].append(dict(id=2, created=END + 10, deadline=END + 100, origin="manual"))
    data["jobs"]["scheduled-2-s1"] = dict(
        events=[dict(state="BLOCKED", at=END + 12, reason="NO_DATA")]
    )
    result = report.prepare([DAY, NEXT], sealed(data), trusted=digest(data))
    a, b = [d["body"] for d in result["body"]["days"]]
    assert (a["processed"], a["pending"], a["scheduled"], a["availability"]) == (0, 1, 1, 0.25)
    assert b["processed"] == 1 and b["last_success"] == END and b["pending"] == 0
    assert b["ledger"]["2"]["last_processed"] == END
    assert b["manual"] == 1 and b["missing_impulse"] and b["scheduled"] == 0
    assert len(a["missing"]) == 3


def test_resume_in_new_process_and_exact_retry():
    events = source()["receipts"]
    checkpoint = report.replay(events, cutoff=END)
    code = """import json,sys
from src.experiments.double_play_daily_report_v1 import replay
print(json.dumps(replay(**json.load(sys.stdin)),sort_keys=True))"""
    kwargs = dict(
        events=events + events, cutoff=END + 1, checkpoint=checkpoint, anchor=checkpoint["sha256"]
    )
    out = subprocess.run(
        ["./scripts/pt", "-B", "-c", code],
        input=json.dumps(kwargs),
        capture_output=True,
        check=True,
        text=True,
    )
    assert json.loads(out.stdout.splitlines()[-1]) == report.replay(events, cutoff=END + 1)


@pytest.mark.parametrize(
    "fault", ["deleted", "edited", "wrong_anchor", "backdated", "backwards", "collision"]
)
def test_checkpoint(fault):
    events = source()["receipts"]
    c = report.replay(events, cutoff=END)
    key = c["sha256"]
    if fault == "deleted":
        events = []
    if fault == "edited":
        events[0]["at"] -= 1
    if fault == "wrong_anchor":
        key = digest("else")
    if fault == "backdated":
        events.append(dict(events[0], case=digest("late")))
    if fault == "collision":
        events.append(dict(events[1], receipt=digest("forged")))
    with pytest.raises(ValueError):
        report.replay(
            events, cutoff=END - 1 if fault == "backwards" else END + 1, checkpoint=c, anchor=key
        )


@pytest.mark.parametrize(
    "fault",
    [
        "run",
        "orphan",
        "time",
        "receipt",
        "surface",
        "result",
        "zone",
        "gap",
        "conflict",
        "session",
        "early",
        "order",
    ],
)
def test_invalid(fault):
    data = source()
    days = [DAY, NEXT]
    session = "scheduled-1-s2"
    job = data["jobs"][session]
    if fault == "run":
        data["runs"] *= 2
    if fault == "orphan":
        data["receipts"].pop(0)
    if fault == "time":
        data["receipts"][1]["at"] = float("nan")
    if fault == "receipt":
        data["receipts"][1]["parent"] = digest("unrelated")
    if fault == "surface":
        data["jobs"]["scheduled-1-s3"] = job
    if fault == "result":
        job["result"] = None
    if fault == "zone":
        days[0] = "2026-12-15T10:00"
    if fault == "gap":
        days[1] = "2026-12-17"
    if fault == "conflict":
        job["events"][-1]["state"] = "UNKNOWN"
    if fault == "session":
        data["receipts"][1]["session"] = "another"
    if fault == "early":
        data["receipts"][0]["at"] = START
    if fault == "order":
        job["events"].reverse()
    with pytest.raises(ValueError):
        report.prepare(days, sealed(data), trusted=digest(data))


def test_poll_change_is_not_uptime():
    events = [
        dict(at=5, state="BLOCKED"),
        dict(at=6, state="BLOCKED"),
        dict(at=9, state="POLL_OK"),
        dict(at=12, state="BLOCKED"),
    ]
    a, b = report.outages(events, 6, 13)
    assert a["elapsed"] == 4 and b["elapsed"] is None
    assert (
        report.recovery([], start=6, end=13, kind="PROCESS", simulated=False)["availability"]
        is None
    )


def windows(kind):
    return [
        dict(
            kind=kind,
            simulation=True,
            proof=digest(a),
            state=s,
            to=b,
            processed=b - 1,
            ack=digest(b),
            **{"from": a},
        )
        for a, b, s in [(1, 4, "UP"), (4, 6, "DOWN"), (6, 7, "DOWN"), (7, 11, "UP")]
    ]


@pytest.mark.parametrize("kind", report.FAILURES)
def test_distinct_recovery(kind):
    w = windows(kind)
    r = report.recovery(w, start=1, end=11, kind=kind, simulated=True)
    assert r["simulation"] and r["downtime"] == 3 and r["availability"] == 0.7
    assert r["restarts"][0]["seconds"] == 6
    with pytest.raises(ValueError):
        report.recovery(w, start=1, end=11, kind=kind, simulated=False)


@pytest.mark.parametrize(
    "key,value",
    [
        ("kind", "POWER"),
        ("from", 8),
        ("to", 12),
        ("ack", ""),
        ("processed", 11),
        ("proof", "unknown"),
    ],
)
def test_unproven_recovery(key, value):
    w = windows("PROCESS")
    w[-1][key] = value
    with pytest.raises(ValueError):
        report.recovery(w, start=1, end=11, kind="PROCESS", simulated=True)


def test_summary_and_last_stage():
    s = source()
    report_packet = report.prepare([DAY, NEXT], sealed(s), trusted=digest(s))
    assert "verschlechtert" in report.summary(report_packet, trusted=report_packet["sha256"])
    last = report_packet["body"]["days"][-1]["body"]
    assert last["stages"]["research"]["last"] == END
    assert last["stages"]["dispatch"]["absent_today"] == 4
    with pytest.raises(ValueError):
        report.summary(report_packet, trusted=digest("wrong"))


def test_separate_proof_coverage():
    s = source()
    s["uptime"] = {
        "HOST": [
            dict(
                kind="HOST",
                simulation=False,
                proof=digest("sample"),
                state="UP",
                to=report.span(NEXT)[1],
                **{"from": START},
            )
        ]
    }
    result = report.prepare([DAY, NEXT], sealed(s), trusted=digest(s))
    assert [r["availability"] for r in result["body"]["recovery"]] == [None, 1, None]


def test_following_day_without_economic_observation():
    from scripts.ops import prepare_double_play_daily_report_v1 as cli

    data = dict(
        days=[DAY, NEXT],
        sources=source(),
        authority="NONE",
        training_allowed=False,
        notes=dict(
            next=dict(known=END, source=digest("plan"), owner="Review", finding="Abwarten.")
        ),
    )
    out = cli.snapshot_report(sealed(data), trusted=digest(data))
    text = cli.snapshot_markdown(out)
    assert (
        text.count("## ") >= 6
        and "Abwarten." in text
        and text.count("Kein zugeordneter Beleg") == 4
    )
    data["notes"]["next"]["known"] = report.span(NEXT)[1]
    with pytest.raises(ValueError, match="NOTE"):
        cli.snapshot_report(sealed(data), trusted=digest(data))
