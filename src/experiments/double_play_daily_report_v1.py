"""Step 29. Read-only UTC accounting. No scheduler, database writes or training."""

from datetime import datetime, timedelta, timezone
from math import isfinite

from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin

UTC = timezone.utc
SLOTS = (1, 2, 4, 5)
FAILURES = ("PROCESS", "HOST", "POWER")


def require(ok, reason):
    if not ok:
        raise ValueError("DAILY_" + reason)


def instant(t):
    return type(t) in (int, float) and isfinite(t) and t > 0


def utc(t):
    return (
        datetime.fromtimestamp(t, UTC).isoformat().replace("+00:00", "Z") if t is not None else None
    )


def seconds(text):
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    require(t.utcoffset() == timedelta(0), "UTC")
    return t.timestamp()


def span(day):
    start = seconds(day + "T00:00:00Z")
    return start, start + timedelta(days=1).total_seconds()


def replay(events, *, cutoff, checkpoint=None, anchor=None):
    """Validate the entire prefix before continuing. Source retry is not another receipt."""
    require(instant(cutoff), "CUTOFF")
    events = list(events)
    prior = read(checkpoint, anchor) if checkpoint is not None else None
    require((prior is None) == (anchor is None), "ANCHOR")
    index = {}
    for e in events:
        key = e["case"]
        require(
            pin(key)
            and instant(e["at"])
            and e["stage"] in ("KNOWN", "COMPLETED")
            and pin(e["receipt"])
            and e["session"],
            "EVENT",
        )
        if e["at"] >= cutoff:
            continue
        row = index.setdefault(key, {})
        require(row.setdefault(e["stage"], e) == e, "CONFLICT")
    if prior is not None:
        require(
            prior["cutoff"] <= cutoff and replay(events, cutoff=prior["cutoff"]) == checkpoint,
            "PREFIX",
        )
    for row in index.values():
        require("KNOWN" in row, "ORPHAN")
        if "COMPLETED" in row:
            a, b = row["KNOWN"], row["COMPLETED"]
            require(
                a["at"] <= b["at"]
                and a["session"] == b["session"]
                and type(b["recovered"]) is bool
                and b["parent"] == a["receipt"],
                "ORDER",
            )
    return sealed(dict(cutoff=cutoff, index=index, authority="NONE"))


def recovery(windows, *, start, end, kind, simulated):
    """Only explicit, continuous observations of one failure class support an uptime ratio."""
    require(
        kind in FAILURES
        and type(simulated) is bool
        and instant(start)
        and instant(end)
        and start < end,
        "CLASS",
    )
    stop = None
    down = 0
    restarts = []
    for w in windows:
        require(
            w["kind"] == kind
            and w["simulation"] is simulated
            and pin(w["proof"])
            and instant(w["from"])
            and instant(w["to"])
            and w["from"] < w["to"] <= end
            and (start if stop is None else stop) == w["from"]
            and w["state"] in ("UP", "DOWN"),
            "WINDOW",
        )
        if w["state"] == "DOWN":
            down += w["to"] - w["from"]
            if not restarts or restarts[-1]["first_success"] is not None:
                restarts.append(dict(outage=w["from"], first_success=None))
        elif restarts and restarts[-1]["first_success"] is None:
            require(pin(w["ack"]) and w["from"] <= w["processed"] < w["to"], "RECOVERY")
            restarts[-1].update(
                first_success=w["processed"],
                seconds=w["processed"] - restarts[-1]["outage"],
                ack=w["ack"],
            )
        stop = w["to"]
    require(stop is None or stop == end, "INCOMPLETE")
    return dict(
        kind=kind,
        simulation=simulated,
        start=start,
        end=end,
        downtime=down if stop else None,
        availability=1 - down / (end - start) if stop else None,
        restarts=restarts,
    )


def outages(log, start, end):
    """Intervals between host log changes, never an assumption of continuous downtime."""
    last = 0
    blocked = None
    intervals = []
    for event in log:
        t = event["at"]
        require(
            instant(t)
            and last < t
            and event["state"] in ("POLL_OK", "BLOCKED", "PREFLIGHT_BLOCKED"),
            "LOG",
        )
        last = t
        if t >= end:
            break
        if event["state"] != "POLL_OK":
            if blocked is None:
                blocked = event
        elif blocked is not None:
            if t >= start:
                intervals.append(dict(block=blocked, next_ok=t, elapsed=t - blocked["at"]))
            blocked = None
    if blocked:
        intervals.append(dict(block=blocked, next_ok=None, elapsed=None))
    return intervals


def day_report(day, sources, *, checkpoint=None, anchor=None):
    start, end = span(day)
    cut = replay(sources["receipts"], cutoff=end, checkpoint=checkpoint, anchor=anchor)
    received = cut["body"]["index"]
    jobs = sources["jobs"]
    rows = []
    series = set()
    sessions = set()
    available = set()
    for run in sources["runs"]:
        require(
            type(run["id"]) is int
            and run["id"] > 0
            and instant(run["deadline"])
            and run["id"] not in series
            and instant(run["created"])
            and run["origin"] in ("schedule", "manual")
            and run["deadline"] > run["created"],
            "RUN",
        )
        series.add(run["id"])
        for slot in SLOTS:
            session = f"scheduled-{run['id']}-s{slot}"
            sessions.add(session)
            if run["created"] >= end:
                continue
            available.add(session)
            j = jobs.get(session)
            events = j["events"] if j else []
            last = run["created"]
            for e in events:
                require(instant(e["at"]) and e["at"] >= last, "TIMELINE")
                last = e["at"]
            events = [e for e in events if e["at"] < end]
            state = (
                events[-1]["state"]
                if events
                else "MISSING"
                if run["deadline"] <= end
                else "PENDING"
            )
            launch = next((e["at"] for e in events if e["state"] == "STARTING"), None)
            ack = events[-1]["at"] if events else None
            require(
                state
                in (
                    "QUEUED",
                    "PREPARING",
                    "STARTING",
                    "BLOCKED",
                    "UNCERTAIN",
                    "RECONCILED",
                    "RETURNED",
                    "PENDING",
                    "MISSING",
                    "EXPIRED",
                    "SHADOW1_ABORT_VERIFIED",
                    "SHADOW4_ABORT_VERIFIED",
                    "SHADOW1_PRESTART_REJECTION_VERIFIED",
                    "PAPER5_PRESTART_REJECTION_VERIFIED",
                ),
                "STATE",
            )
            if state.endswith("_VERIFIED"):
                require(
                    state.startswith(("SHADOW" if slot in (1, 4) else "PAPER") + str(slot) + "_"),
                    "ROLE",
                )
            returned = state == "RETURNED"
            result = (
                j.get("result") if j and ack and (returned or state.endswith("_VERIFIED")) else None
            )
            require(
                not returned
                or (
                    result
                    and slot in (2, 5)
                    and launch
                    and launch <= result["start"] <= ack
                    and result["kind"]
                    in ("WINDOW_ENDED_OCCUPIED", "WINDOW_ENDED_BEFORE_FIRST_FILL")
                ),
                "RETURN",
            )
            cases = [r for r in received.values() if r["KNOWN"]["session"] == session]
            times = [r["COMPLETED"]["at"] for r in cases if "COMPLETED" in r]
            require(
                not cases
                or (
                    returned
                    and result
                    and result["kind"] == "WINDOW_ENDED_OCCUPIED"
                    and slot in (2, 5)
                    and all(ack <= v["KNOWN"]["at"] for v in cases)
                ),
                "CASE_SESSION",
            )
            rows.append(
                dict(
                    session=session,
                    slot=slot,
                    origin=run["origin"],
                    today=start <= run["created"],
                    state=state,
                    launch=launch,
                    last_ack=ack,
                    reason=events[-1]["reason"] if events else None,
                    result=result,
                    cases=len(cases),
                    completed=len(times),
                    backlog=len(cases) - len(times),
                    last_success=max(times, default=None),
                )
            )
    require(
        set(jobs) <= sessions
        and all(row["KNOWN"]["session"] in available for row in received.values()),
        "ORPHAN",
    )
    today = [r for r in rows if r["today"]]
    scheduled = [r for r in today if r["origin"] == "schedule"]
    require(len(scheduled) <= len(SLOTS), "DUPLICATE_IMPULSE")
    accepted = sum(r["last_ack"] is not None for r in scheduled)
    due = [v for v in received.values() if start <= v["KNOWN"]["at"]]
    completed = [
        v["COMPLETED"]
        for v in received.values()
        if "COMPLETED" in v and start <= v["COMPLETED"]["at"]
    ]
    ledger = {}
    stages = {}
    for title, times in {
        "trigger": [
            r["created"]
            for r in sources["runs"]
            if r["origin"] == "schedule" and r["created"] < end
        ],
        "dispatch": [r["launch"] for r in rows if r["launch"]],
        "feedback": [
            r["last_ack"]
            for r in rows
            if r["state"] == "RETURNED" or r["state"].endswith("_VERIFIED")
        ],
        "observation": [r["KNOWN"]["at"] for r in received.values()],
        "research": [r["COMPLETED"]["at"] for r in received.values() if "COMPLETED" in r],
    }.items():
        stages[title] = dict(
            last=max(times, default=None), count=len(times), today=sum(t >= start for t in times)
        )
    stages["trigger"]["missing_today"] = not scheduled
    stages["dispatch"]["absent_today"] = len(SLOTS) - accepted
    stages["feedback"]["pending"] = sum(
        r["state"] in ("QUEUED", "PREPARING", "STARTING", "UNCERTAIN", "PENDING") for r in rows
    )
    stages["feedback"]["blocked"] = sum(r["state"] in ("BLOCKED", "EXPIRED") for r in rows)
    stages["observation"]["unobserved"] = None
    stages["research"]["pending"] = sum("COMPLETED" not in r for r in received.values())
    for slot in SLOTS:
        group = [r for r in rows if r["slot"] == slot]
        ledger[str(slot)] = dict(
            last_return=max(
                (r["last_ack"] for r in group if r["state"] == "RETURNED"), default=None
            ),
            last_processed=max(
                (r["last_success"] for r in group if r["last_success"]), default=None
            ),
            pending=sum(r["backlog"] for r in group),
            missing=sum(r["state"] == "MISSING" for r in group),
        )
    return sealed(
        dict(
            day=day,
            ledger=ledger,
            stages=stages,
            cutoff=end,
            expected=len(SLOTS),
            scheduled=accepted,
            availability=accepted / len(SLOTS),
            missing_impulse=not scheduled,
            manual=sum(r["origin"] == "manual" and r["last_ack"] is not None for r in today),
            received=len(due),
            processed=len(completed),
            recovered=sum(r["recovered"] for r in completed),
            last_success=max((r["last_success"] for r in rows if r["last_success"]), default=None),
            pending=sum(r["backlog"] for r in rows),
            missing=[r["session"] for r in rows if r["state"] == "MISSING"],
            unsettled=[
                r["session"]
                for r in rows
                if r["state"] in ("QUEUED", "PREPARING", "STARTING", "UNCERTAIN", "PENDING")
            ],
            slots=rows,
            checkpoint=cut["sha256"],
            poll_intervals=outages(sources["log"], start, end),
            authority="NONE",
        )
    )


def prepare(days, sources, *, trusted):
    data = read(sources, trusted)
    require(
        len(days) >= 2 and all(span(a)[1] == span(b)[0] for a, b in zip(days, days[1:])), "DAYS"
    )
    reports = []
    checkpoint = None
    for day in days:
        result = day_report(
            day, data, checkpoint=checkpoint, anchor=checkpoint and checkpoint["sha256"]
        )
        reports.append(result)
        checkpoint = replay(data["receipts"], cutoff=span(day)[1])
    end = span(days[-1])[1]
    return sealed(
        dict(
            source=trusted,
            days=reports,
            checkpoint=checkpoint,
            recovery=[
                recovery(
                    data.get("uptime", {}).get(k, []),
                    start=span(days[0])[0],
                    end=end,
                    kind=k,
                    simulated=False,
                )
                for k in FAILURES
            ],
            training_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def summary(report, *, trusted):
    body = read(report, trusted)
    old, new = (item["body"] for item in body["days"][-2:])
    change = new["scheduled"] - old["scheduled"]
    trend = "verbessert" if change > 0 else "verschlechtert" if change < 0 else "unverändert"
    return (
        f"Planmäßige Auftragsannahme {trend} ({old['scheduled']}/{old['expected']} → {new['scheduled']}/{new['expected']}). "
        f"Offen sind {new['expected'] - new['scheduled']} planmäßige Aufträge des Tages, "
        f"{len(new['unsettled'])} ungeklärte Vorgänge und {new['pending']} bekannte Lernfälle ohne Abschluss."
    )
