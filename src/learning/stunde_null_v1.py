"""Stunde null. Offline projections only, with no scheduler, store or apply authority."""

from hashlib import sha256
from pathlib import Path
import re
from time import time_ns

from scripts.ops.scheduled_test_slots_v1 import journal
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp

REGISTER = "538600fd511cd6d60e3f068de440ae897e069c186e16e8f00bd69542cbdd790c"
VERSION = "learning_stunde_null.v1"
SCOPE = ("00a", "11a", "01a")


def _require(ok, reason):
    if not ok:
        raise ValueError("STUNDE_NULL_" + reason)


def _revision(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{40}", value)


def _record(case, parents, **values):
    return sealed(
        dict(
            schema=VERSION,
            case=case,
            parents=parents,
            authority="NONE",
            register=REGISTER,
            **values,
        )
    )


def routes(raw: bytes):
    """The protected commitment covers every byte, including order and historical limits."""
    _require(sha256(raw).hexdigest() == REGISTER, "REGISTER")
    head, *lines = raw.decode("utf8").splitlines()
    result = {}
    for line in lines:
        r = dict(zip(head.split("\t"), line.split("\t"), strict=True))
        key = r["ID"]
        _require(key not in result and all(r.values()), "ROUTE")
        result[key] = dict(
            first_case=r["Fall"],
            scope=r["Fall"] in SCOPE,
            cause=r["Kausalkette"],
            meaning=r["Semantikkette"],
            source=r["Quelle"],
            limit=r["Grenze"],
            row=sha256(line.encode()).hexdigest(),
        )
    _require(len(result) == 2093, "COVERAGE")
    return result


# Groups refer to external, pre-enumerated evidence. No path is discovered or executed.
GROUPS = frozenset(
    {
        "source",
        "installed",
        "pause",
        "absent",
        "roles",
        "calendar",
        "models",
        "exposure",
        "questions",
        "values",
        "writers",
    }
)


def inventory(packet, *, trusted, root: Path, revision, loaded, as_of):
    """00a. Compare to a separately pinned inventory, never refresh pins from observations."""
    b = read(packet, trusted)
    _require(
        set(b) == {"revision", "loaded", "as_of", "groups", "open_items", "roles", "until"},
        "BASELINE",
    )
    _require(
        _revision(revision)
        and _revision(loaded)
        and revision == b["revision"]
        and loaded == b["loaded"],
        "REVISION",
    )
    _require(
        stamp(b["as_of"]) and stamp(b["until"]) and stamp(as_of) and b["as_of"] <= as_of, "TIME"
    )
    _require(digest(b["roles"]) == digest(journal.assignments([1, 2, 4, 5])), "ROLES")
    _require(
        isinstance(b["open_items"], list)
        and all(isinstance(s, str) and s.strip() for s in b["open_items"]),
        "OPEN_ITEMS",
    )
    groups = b["groups"]
    _require(
        set(groups) == GROUPS and len(groups["pause"]) == 2 and len(groups["absent"]) == 2, "GROUPS"
    )
    _require(root.is_absolute() and root.resolve() == root and root.is_dir(), "ROOT")
    seen = set()
    observed = {}
    for group, files in sorted(groups.items()):
        _require(isinstance(files, dict) and files, "NO_FILES")
        for name, expected in sorted(files.items()):
            path = root / name
            _require(
                name
                and name not in seen
                and not Path(name).is_absolute()
                and ".." not in Path(name).parts
                and Path(name).as_posix() == name
                and path.resolve() == path
                and not path.is_symlink(),
                "PATH",
            )
            seen.add(name)
            if group == "absent":
                _require(
                    expected is None and path.parent.is_dir() and not path.exists(), "ACTIVE_MARKER"
                )
                observed[name] = None
                continue
            _require(pin(expected) and path.is_file() and path.stat().st_size > 0, "FILE")
            observed[name] = sha256(path.read_bytes()).hexdigest()
            _require(observed[name] == expected, "DRIFT")
    return _record(
        "00a",
        [trusted],
        revision=revision,
        loaded=loaded,
        as_of=as_of,
        expired=as_of >= b["until"],
        open_items=b["open_items"],
        files=observed,
        roles=b["roles"],
        status="PAUSED",
    )


def precommit(question, *, baseline, design=None, trusted=None, development_ns=None):
    """11a. Freeze the existing owner's single-question comparison, before its first window."""
    _require(pin(baseline), "BASELINE")
    rules = criteria.registration.protocol(question)
    unresolved = rules["unresolved"]
    _require(len(unresolved) == 12, "CRITERIA_DRIFT")
    if design is None:
        _require(trusted is None and development_ns is None, "DESIGN")
        return _record(
            "11a",
            [baseline],
            protocol=rules,
            criteria=unresolved,
            status="MISSING_INDEPENDENT_DESIGN",
            independent_test_allowed=False,
        )
    request = read(design, trusted)
    _require(request["question"] == question, "QUESTION")
    proposal = criteria.propose(design, trusted=trusted)
    body = read(proposal, proposal["sha256"])
    _require(
        set(body["criteria"]) == set(unresolved) and body["status"] == "PROPOSAL_ONLY", "CRITERIA"
    )
    now = time_ns()
    _require(
        stamp(development_ns)
        and request["issued_ns"] <= now < development_ns < request["windows"][0]["start_ns"],
        "WINDOW",
    )
    return _record(
        "11a",
        [baseline, trusted],
        protocol=rules,
        criteria=body["criteria"],
        proposal=proposal,
        frozen_ns=now,
        development_ns=development_ns,
        status="PROPOSAL_ONLY",
        independent_test_allowed=False,
    )


def verify_precommit(packet, *, trusted, baseline):
    """Reconstruct without advancing the clock or registering a trial."""
    body = read(packet, trusted)
    _require(pin(baseline) and body["parents"][0] == baseline, "BASELINE")
    if body["status"] == "MISSING_INDEPENDENT_DESIGN":
        other = precommit(body["protocol"]["question"], baseline=baseline)
    else:
        p = body["proposal"]
        original = criteria._plan(p, p["sha256"])
        req = original["request"]
        when = body["frozen_ns"]
        _require(
            stamp(when)
            and stamp(body["development_ns"])
            and req["issued_ns"] <= when < body["development_ns"] < req["windows"][0]["start_ns"]
            and when <= time_ns(),
            "WINDOW",
        )
        other = _record(
            "11a",
            [baseline, digest(req)],
            protocol=criteria.registration.protocol(req["question"]),
            criteria=original["criteria"],
            proposal=p,
            frozen_ns=when,
            development_ns=body["development_ns"],
            status="PROPOSAL_ONLY",
            independent_test_allowed=False,
        )
    _require(other["sha256"] == trusted, "PLAN")
    return body


def _index(rows, fields, key):
    """Exact replay is idempotent. Divergent copies have no tie breaker."""
    result = {}
    for row in rows:
        _require(isinstance(row, dict) and set(row) == set(fields.split()), "FIELDS")
        name = tuple(row[k] for k in key.split())
        _require(name not in result or digest(result[name]) == digest(row), "CONFLICT")
        result[name] = row
    return result


def _source(row):
    run = journal.Run(row["run"], row["revision"], row["created"], row["attempt"])
    _require(
        stamp(run.id)
        and (run.id < journal.RESEARCH_BASE or run.manual)
        and stamp(run.created)
        and stamp(run.attempt)
        and _revision(run.sha),
        "SOURCE",
    )
    return run


def _receipt(run, slot, row, as_of):
    _require(
        row["session"] == run.session(slot)
        and row["role"] == journal.ROLES[slot]
        and row["identity"] == run.identity()
        and stamp(row["attempt"])
        and row["attempt"] <= run.attempt,
        "RECEIPT",
    )
    _require(
        stamp(row["known_ns"])
        and run.created * 10**9 <= row["known_ns"] <= row["last_ns"] <= as_of * 10**9
        and stamp(row["last_ns"])
        and isinstance(row["state"], str)
        and row["state"].strip()
        and pin(row["evidence"]),
        "OBSERVATION",
    )


def reconcile(calendar, observations, *, trusted_calendar, trusted_observations, baseline):
    """01a. Explicit UTC obligations, successful source observations and local evidence.

    Inputs are pre-bound by their respective owners. A day alone is never a join key.
    No clock, GitHub, SQLite write, dispatch, recovery or trading calls.
    """
    plan = read(calendar, trusted_calendar)
    data = read(observations, trusted_observations)
    _require(
        set(plan) == {"baseline", "mandate", "issued", "until", "slots", "terms"}
        and pin(baseline)
        and plan["baseline"] == baseline
        and pin(plan["mandate"]),
        "CALENDAR",
    )
    _require(
        set(data) == {"as_of", "sources", "receipts", "calendar"}
        and data["calendar"] == trusted_calendar,
        "OBSERVATIONS",
    )
    now = data["as_of"]
    _require(
        all(stamp(x) for x in (plan["issued"], plan["until"], now))
        and plan["issued"] <= now
        and plan["issued"] < plan["until"],
        "CLOCK",
    )
    historical = plan["mandate"] == digest("RETROSPECTIVE_ONLY")
    slots = journal.selection(plan["slots"])
    _require(set(slots) <= set(journal.SURFACES), "NONLIVE_ONLY")
    terms = _index(plan["terms"], "id due revision mode manual_id duty", "id")
    _require(terms and len(terms) == len(plan["terms"]), "TERMS")
    sources = _index(data["sources"], "term run revision created attempt", "term")
    receipts = _index(
        data["receipts"],
        "run slot identity attempt session role known_ns last_ns state evidence",
        "run slot",
    )
    runs = {}
    for (term,), row in sources.items():
        run = _source(row)
        _require(pin(term) and run.created <= now and run.id not in runs, "AMBIGUOUS_SOURCE")
        runs[run.id] = run
    for (rid, slot), row in receipts.items():
        _require(stamp(rid) and type(slot) is int and slot in journal.ALL_SLOTS, "SLOT")
        _require(
            stamp(row["attempt"])
            and pin(row["evidence"])
            and stamp(row["known_ns"])
            and stamp(row["last_ns"])
            and row["known_ns"] <= row["last_ns"] <= now * 10**9,
            "OBSERVATION",
        )
        if rid in runs:
            _receipt(runs[rid], slot, row, now)
    matched = set()
    output = []
    instants = set()
    manual = set()
    for (key,), term in sorted(terms.items()):
        due = term["due"]
        mode = term["mode"]
        duty = term["duty"]
        mid = term["manual_id"]
        _require(
            pin(key)
            and _revision(term["revision"])
            and stamp(due)
            and plan["issued"] < due < plan["until"]
            and mode in ("manual", "schedule")
            and duty in ("REQUIRED", "UNKNOWN", "PAUSED", "BEFORE_ACTIVATION")
            and not (historical and duty == "REQUIRED"),
            "TERM",
        )
        if mode == "manual":
            _require(
                stamp(mid)
                and journal.MANUAL_BASE <= mid < journal.MANUAL_LIMIT
                and mid not in manual,
                "MANUAL",
            )
            manual.add(mid)
        else:
            _require(mid is None and due not in instants, "SCHEDULE")
            instants.add(due)
        source = sources.get((key,))
        run = runs[source["run"]] if source else None
        deadline = None
        if run:
            _require(
                run.sha == term["revision"]
                and due <= run.created < plan["until"]
                and (run.id if run.manual else None) == mid,
                "SOURCE_BINDING",
            )
            deadline = run.created + journal.RECEIVER_MAX_AGE_S
        for slot in journal.ALL_SLOTS:
            receipt = receipts.get((run.id, slot)) if run else None
            if slot not in slots:
                state = "TOPOLOGY_ONLY"
            elif receipt:
                matched.add((run.id, slot))
                if duty in ("PAUSED", "BEFORE_ACTIVATION"):
                    state = "CONFLICT_WITH_MANDATE"
                elif receipt["known_ns"] >= min(deadline, plan["until"]) * 10**9:
                    state = "LATE_FIRST_OBSERVATION"
                else:
                    state = "OBSERVED"
            elif duty != "REQUIRED":
                state = duty
            elif now < due:
                state = "NOT_DUE"
            elif not run:
                state = "NO_SOURCE_OBSERVED"
            else:
                state = "MISSING_RECEIPT" if now >= min(deadline, plan["until"]) else "PENDING"
            obligation = digest([trusted_calendar, key, slot, journal.ROLES[slot]])
            output.append(
                dict(
                    term=key,
                    slot=slot,
                    role=journal.ROLES[slot],
                    mode=mode,
                    revision=term["revision"],
                    due=due,
                    duty=duty,
                    obligation=obligation,
                    source=source,
                    deadline=deadline,
                    receipt=receipt if slot in slots else None,
                    status=state,
                )
            )
    return _record(
        "01a",
        [baseline, trusted_calendar, trusted_observations],
        as_of=now,
        historical=historical,
        rows=output,
        unmatched_sources=[sources[k] for k in sorted(sources.keys() - terms.keys())],
        unmatched_receipts=[receipts[k] for k in sorted(receipts.keys() - matched)],
    )


def audit(
    raw,
    inventory_pin,
    criteria_pin,
    calendar_pin,
    observations_pin,
    *,
    inventory_record,
    criteria_record,
    calendar,
    observations,
):
    """Report closure of this offline join only. Other S4 cases retain their limits."""
    paths = routes(raw)
    base = read(inventory_record, inventory_pin)
    _require(
        base["case"] == "00a"
        and base["schema"] == VERSION
        and base["register"] == REGISTER
        and base["authority"] == "NONE"
        and base["status"] == "PAUSED",
        "SNAPSHOT",
    )
    rule = verify_precommit(criteria_record, trusted=criteria_pin, baseline=inventory_pin)
    summary = reconcile(
        calendar,
        observations,
        trusted_calendar=calendar_pin,
        trusted_observations=observations_pin,
        baseline=inventory_pin,
    )
    plan = read(calendar, calendar_pin)
    if summary["body"]["historical"]:
        _require(
            summary["body"]["as_of"] == base["as_of"]
            and rule["status"] == "MISSING_INDEPENDENT_DESIGN",
            "CUT",
        )
    else:
        _require(base["as_of"] <= plan["issued"], "LATE_BASELINE")
        if "frozen_ns" in rule:
            _require(
                base["as_of"] * 10**9 <= rule["frozen_ns"] <= plan["issued"] * 10**9
                and rule["development_ns"] <= min(t["due"] for t in plan["terms"]) * 10**9,
                "LATE_DESIGN",
            )
    parents = {"00a": inventory_pin, "11a": criteria_pin, "01a": summary["sha256"]}
    return _record(
        "00a/11a/01a",
        parents,
        criteria_status=rule["status"],
        summary=summary,
        paths={k: dict(**p, projection=parents.get(p["first_case"])) for k, p in paths.items()},
    )
