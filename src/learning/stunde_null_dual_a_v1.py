"""Dual A, offline. One regular lineage per slot and two disjoint, read-only comparisons."""

from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from time import time_ns

from src.experiments import canonical_research_prepared_execution_v1 as store
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_attribution_v1 as original
from src.learning import stunde_null_meta_a_v1 as meta
from src.learning import stunde_null_recovery_v1 as recovery
from src.learning import stunde_null_v1 as start
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

VERSION = "stunde_null_dual_a.v1"
PAIRS = {4: 1, 5: 2}
ROUTES = {
    "PUBLIC": ("FRAGE-V01", "FRAGE-E02"),
    "REGULAR": (
        "FRAGE-E01",
        "FRAGE-E03",
        "FRAGE-E04",
        "FRAGE-E06",
        "FRAGE-E07",
        "FG-14-SL",
        "FG-15-SL",
        "FG-16-SL",
        "FG-17-SL",
    ),
    "FORECAST": ("FRAGE-K15", "FRAGE-Z01"),
    "PLAN": ("FRAGE-E09",),
    "HOLDOUT": ("FRAGE-W01", "FRAGE-W04", "FRAGE-W05"),
}
LIMITS = dict(
    authority="NONE",
    training_allowed=False,
    productive_apply_authorized=False,
    followup_allowed=False,
    independent_quality_proven=False,
)


def _check(ok, reason):
    if not ok:
        raise ValueError("DUAL_A_" + reason)


def _guard(root, veto):
    _check(veto is False, "VETO")
    original._offline()
    _check(root.name == "stunde-null-dual-a" and root.is_dir(), "WORKSPACE")
    require_nonlive_write_paths_v1(root)
    reject_reserved_learning_target(root, directory=True)


@contextmanager
def _write(root, veto):
    _guard(root, veto)
    with recovery.exclusive_v1(root / ".lock"):
        _guard(root, veto)
        yield


def _receipt(purpose, **fields):
    # The purpose and recipient are part of the content address, even for one origin.
    return sealed(
        dict(
            schema=VERSION,
            register=start.REGISTER,
            purpose=purpose,
            routes=list(ROUTES[purpose]),
            **fields,
            **LIMITS,
        )
    )


def _save(path, packet):
    store.publish_v1(path, packet)
    recovery._confirm(path, packet)
    return packet


def _load(path, trusted, purpose):
    _check(pin(trusted), "PIN")
    packet = store.read_v1(path)
    recovery._match(path, packet)
    body = read(packet, trusted)
    _check(
        body["schema"] == VERSION
        and body["purpose"] == purpose
        and body["register"] == start.REGISTER
        and all(body[k] == v for k, v in LIMITS.items()),
        "PURPOSE",
    )
    return body


def _history(entries, slot):
    # No supplied model, learning export, advisory, solo or comparison record is a fit input.
    # Replay every original including the entire parent chain under its own 04c contract.
    _check(type(slot) is int and slot in (1, 2, 4, 5) and entries, "SLOT")
    rows = original._development_rows(entries)
    _check(rows, "EMPTY")
    scope = rows[0]["scope"]
    _check(scope["slot"] == slot and all(row["scope"] == scope for row in rows), "LINEAGE")
    return rows


def _line(row):
    return {
        k: row[k]
        for k in (
            "session",
            "decision",
            "question",
            "experiment",
            "original_digest",
            "archive",
            "learning_digest",
            "context",
            "value",
            "issued_at",
            "deadline",
            "decision_at",
            "observed_at",
            "known_at",
            "frozen_at",
            "model_before",
            "model_after",
            "previous",
            "next_plan",
            "n_before",
            "n_after",
            "included",
        )
    }


def _run(run):
    _check(
        type(run) is start.journal.Run
        and stamp(run.id)
        and (run.id < start.journal.RESEARCH_BASE or run.manual)
        and stamp(run.attempt)
        and start._revision(run.sha)
        and stamp(run.created),
        "RUN",
    )
    return run.created * 10**9


def _projection(slot, entries, rows, issued):
    """The actual forecasts and provenance, independent of any future GitHub ID."""
    _check(type(slot) is int and slot in (1, 2) and stamp(issued), "REFERENCE")
    _check(len(rows) >= 2 and meta._ns(rows[-1]["frozen_at"]) < issued, "PREFIX")
    before, last = rows[-2:]
    plans = [
        original._read_plan(entry[1], row["next_plan"])
        for entry, row in zip(entries[-2:], rows[-2:], strict=True)
    ]
    context = plans[-1]["sample"]["context"]
    arms = {}
    for key, row, plan in zip(("without", "restored"), (before, last), plans, strict=True):
        arms[key] = dict(
            plan=row["next_plan"],
            model=row["model_after"],
            n=row["n_after"],
            probability=original._forecast(plan, context),
        )
    _check(
        arms["without"]["model"] == last["model_before"]
        and arms["without"]["probability"] == last["probability"]
        and digest(context) == last["context"],
        "MODEL",
    )
    return dict(
        reference=slot,
        receiver="SHADOW_4" if slot == 1 else "PAPER_5",
        scope=last["scope"],
        context=last["context"],
        issued_ns=issued,
        lineage=[_line(r) for r in rows],
        **arms,
    )


def _plan(run, slot, entries, rows, issued):
    _check(stamp(issued) and issued < _run(run), "LATE_PLAN")
    return _address(run, _projection(slot, entries, rows, issued))


def _address(run, projection):
    """Attach the delivery to an immutable forecast, without refitting at receipt."""
    slot = projection["reference"]
    _check(
        projection["issued_ns"] < _run(run)
        and projection["scope"]["git_sha"] == run.sha
        and all(row["session"] != run.session(slot) for row in projection["lineage"]),
        "REFERENCE_RUN",
    )
    return _receipt(
        "PLAN", run=run.identity(), attempt=run.attempt, session=run.session(slot), **projection
    )


def scheduled_term(receiver, term, calendar_pin):
    """Read the prospectively booked calendar. Never infer a term from the later run."""
    from src.learning import stunde_null_schedule_cycle_v1 as cycle

    _check(pin(term) and pin(calendar_pin), "TERM")
    _check(
        receiver.is_absolute()
        and receiver.resolve() == receiver
        and not receiver.is_relative_to(Path.home() / ".local/state/peak_trade")
        and not (receiver / "PAUSE").exists()
        and not (receiver / "PAUSE").is_symlink(),
        "COPY",
    )
    require_nonlive_write_paths_v1(receiver)
    reject_reserved_learning_target(receiver)
    path = original._file(receiver, f"s4-calendar/{term}.json")
    appointment = store.read_v1(path)
    booked = appointment.pop("public_booked_ns")
    design = appointment.pop("design")
    d = cycle._validate_booking(design, appointment, booked)
    _check(appointment["calendar_pin"] == calendar_pin and appointment["term"] == term, "TERM")
    return dict(
        **{k: appointment[k] for k in ("calendar_pin", "design_pin", "term", "baseline")},
        until=appointment["calendar"]["body"]["until"],
        booked_ns=booked,
        due=d["due"],
        open_ns=d["open_ns"],
        revision=d["revision"],
        native=d["native"],
        instrument=d["instrument"],
        authority="NONE",
    )


def unclaimed_term(receiver, booked):
    key = digest([booked["calendar_pin"], booked["term"]])
    claim = original.core._safe(receiver, f"receiver/s4-terms/{key}.json")
    _check(not claim.exists() and not claim.is_symlink(), "TERM_ALREADY_RECEIVED")


def delivered_term(receiver, booked, run, now):
    """Both the unique calendar claim and the run receipt must match the same attempt."""
    from src.learning import stunde_null_schedule_cycle_v1 as cycle

    created = _run(run)
    s = cycle.schedule
    _check(
        not run.manual
        and run.sha == booked["revision"]
        and booked["due"] <= run.created < booked["due"] + s.master.DAY - s.master.CRON
        and scheduled_term(receiver, booked["term"], booked["calendar_pin"]) == booked,
        "TERM_RUN",
    )
    db = receiver / "receiver"
    key = s.dg([booked["calendar_pin"], booked["term"]])
    claim = store.read_v1(original._file(db, f"s4-terms/{key}.json"))
    receipt = store.read_v1(original._file(db, f"s4-receipts/{run.id}.json"))
    at = receipt["received_ns"]
    expected = s._signal_receipt(run, booked, booked["design_pin"], booked["calendar_pin"])
    _check(
        stamp(at)
        and created <= at <= now
        and at < min(booked["until"], run.created + s.journal.RECEIVER_MAX_AGE_S) * cycle.NS
        and digest(receipt) == digest(claim) == digest(dict(expected, received_ns=at)),
        "TERM_DELIVERY",
    )
    return digest(receipt)


def freeze(root: Path, run, slot, entries, *, veto):
    """Fix the two existing 04c forecasts before creating a future run. Retain the pin externally."""
    with _write(root, veto):
        _check(type(slot) is int and slot in (1, 2), "REFERENCE")
        path = root / f"plan-{slot}.json"
        entries = tuple(entries)
        rows = _history(entries, slot)
        now = time_ns()
        if path.exists():
            issued = store.read_v1(path)["body"]["issued_ns"]
            _check(issued <= now, "CLOCK")
        else:
            _check(not (root / "case.json").exists(), "CLOSED")
            issued = now
        return _save(path, _plan(run, slot, entries, rows, issued))


def _case(run, bundle, bundle_pin, plans, locks, bound):
    _check(
        stamp(bound) and _run(run) <= bound <= time_ns(),
        "CLOCK",
    )
    data = read(bundle, bundle_pin)
    _check(data["runtime_verified"] is False, "RUNTIME")
    shared = data["shared"]["body"]
    # Reconstruct the public receipt as produced by 07a, including its first cutoff.
    expected = dict(
        input=dict(question=shared["question"], known_ns=shared["known_ns"]),
        cutoff_ns=shared["cutoff_ns"],
    )
    _check(store.digest_v1(expected) == shared["receipt"], "PUBLIC_RECEIPT")
    source = shared["question"]["scope"]
    _check(
        shared["known_ns"] >= run.created * 10**9
        and all(isinstance(source[k], str) and source[k] for k in ("native", "instrument")),
        "QUESTION",
    )
    scope = dict(source, slot=1, surface="SHADOW", git_sha=run.sha)
    roles = meta._roles(bundle, bundle_pin, run, scope, bound)
    _check(
        all(
            type(r["slot"]) is int
            and set(r) == {"slot", "session", "surface", "role", "case", "authority"}
            for r in roles
        ),
        "ROLE",
    )
    _check(set(plans) == {"1", "2"} and all(p is None or pin(p) for p in plans.values()), "PLANS")
    _check(set(locks) == {"1", "2", "4", "5"}, "LOCKS")
    for slot, lock in locks.items():
        if lock is None:
            continue
        own = read(lock, lock["sha256"])
        _check(
            own.get("schema") == meta.VERSION
            and own["bundle"] == bundle_pin
            and digest(own["roles"]) == digest(roles)
            and all(own[k] == v for k, v in meta.LIMITS.items())
            and all(own["scope"][k] == scope[k] for k in ("native", "instrument", "git_sha"))
            and own["session"] == run.session(int(slot))
            and own["scope"]["slot"] == int(slot)
            and stamp(own["issued_ns"])
            and shared["cutoff_ns"] <= own["issued_ns"] <= bound,
            "LOCK",
        )
    return _receipt(
        "PUBLIC",
        receiver="A",
        run=run.identity(),
        attempt=run.attempt,
        revision=run.sha,
        bundle=bundle_pin,
        case=roles[0]["case"],
        roles=roles,
        bound_ns=bound,
        native=scope["native"],
        instrument=scope["instrument"],
        plans=dict(plans),
        locks={
            s: sealed(read(v, v["sha256"])) if v is not None else None for s, v in locks.items()
        },
    )


def bind(root: Path, run, bundle, *, bundle_pin, plans, locks, veto):
    """Reserve one isolated generation before decisions. An absent study is explicitly None."""
    with _write(root, veto):
        path = root / "case.json"
        bound = store.read_v1(path)["body"]["bound_ns"] if path.exists() else time_ns()
        if not path.exists():
            _check(
                not any(root.glob("regular-*.json")) and not any(root.glob("holdout-*.json")),
                "ORPHAN",
            )
        return _save(path, _case(run, bundle, bundle_pin, plans, locks, bound))


def _bound(root, run, bundle, trusted):
    path = root / "case.json"
    case = _load(path, trusted, "PUBLIC")
    expected = _case(run, bundle, case["bundle"], case["plans"], case["locks"], case["bound_ns"])
    _check(expected["sha256"] == trusted, "CASE")
    return case


def _regular(case, trusted, slot, entries):
    rows = _history(entries, slot)
    row = rows[-1]
    scope = row["scope"]
    (role,) = [r for r in case["roles"] if r["slot"] == slot]
    _check(
        row["session"] == role["session"]
        and scope["surface"] == role["surface"]
        and all(scope[k] == case[k] for k in ("instrument", "native"))
        and scope["git_sha"] == case["revision"],
        "BINDING",
    )
    _check(
        case["bound_ns"] < meta._ns(row["decision_at"]) and meta._ns(row["frozen_at"]) <= time_ns(),
        "DECISION_TIME",
    )
    return _receipt(
        "REGULAR",
        receiver=f"A_{slot}",
        generation=trusted,
        scope=scope,
        context=row["context"],
        lineage=[_line(r) for r in rows],
        value=row["value"],
        unit="BINARY_EVENT",
        lock=case["locks"][str(slot)] and case["locks"][str(slot)]["sha256"],
    )


def regular(root: Path, run, bundle, slot, entries, *, trusted, veto):
    """Commit this slot's independently rechecked receipt. Never consult a sibling or fit again."""
    with _write(root, veto):
        case = _bound(root, run, bundle, trusted)
        packet = _regular(case, trusted, slot, entries)
        path = root / f"regular-{slot}.json"
        _check(path.exists() or not (root / f"holdout-{slot}.json").exists(), "ORPHAN")
        return _save(path, packet)


def _compare(reference, plan, row, scope, context, value, created_ns):
    _check(plan["reference"] == reference and plan["issued_ns"] < created_ns, "LATE_PLAN")
    _check(digest(dict(plan["scope"], slot=scope["slot"])) == digest(scope), "SCOPE")
    for earlier in plan["lineage"]:
        _check(
            meta._ns(earlier["known_at"]) < created_ns
            and all(
                earlier[k] != row[k]
                for k in ("session", "decision", "archive", "learning_digest", "experiment")
            ),
            "OVERLAP",
        )
    return paired_score(plan, context, value)


def paired_score(plan, context, value):
    """Same two locked probabilities, same target and Brier units on both offline paths."""
    if value is None:
        return dict(status="NO_TARGET")
    if context != plan["context"]:
        return dict(status="OTHER_CONTEXT")
    if not plan["lineage"][-1]["included"] or any(
        plan[k]["probability"] is None for k in ("without", "restored")
    ):
        return dict(status="NO_PAIRED_FORECAST")
    _check(type(value) is int and value in (0, 1), "LABEL")
    losses = {
        k: (Fraction(str(plan[k]["probability"])) - value) ** 2 for k in ("without", "restored")
    }
    return dict(
        status="SCORED",
        observed=value,
        without=str(losses["without"]),
        restored=str(losses["restored"]),
        reduction=str(losses["without"] - losses["restored"]),
    )


def _review(root, run, case, trusted, slot, receipt, prefix):
    _check(type(slot) is int and slot in PAIRS, "CONTROL")
    reference = PAIRS[slot]
    prior = case["plans"][str(reference)]
    body = receipt["body"]
    row = body["lineage"][-1]
    if prior is None:
        _check(not prefix, "UNREGISTERED")
        score = dict(status="NO_FROZEN_PLAN")
    else:
        stored = _load(root / f"plan-{reference}.json", prior, "PLAN")
        rows = _history(prefix, reference)
        expected = _plan(run, reference, prefix, rows, stored["issued_ns"])
        _check(expected["sha256"] == prior, "FIT_CHANGED")
        score = _compare(
            reference,
            stored,
            row,
            body["scope"],
            body["context"],
            body["value"],
            run.created * 10**9,
        )
    return _receipt(
        "HOLDOUT",
        receiver=f"CHECK_{reference}_ON_{slot}",
        generation=trusted,
        plan=prior,
        reference=reference,
        slot=slot,
        scope=body["scope"],
        session=row["session"],
        decision=row["decision"],
        learning=row["learning_digest"],
        known_at=row["known_at"],
        regular=receipt["sha256"],
        unit="BRIER",
        **score,
    )


def _replay(root, run, bundle, slot, entries, trusted, receipt_pin):
    case = _bound(root, run, bundle, trusted)
    receipt = _regular(case, trusted, slot, entries)
    _check(receipt["sha256"] == receipt_pin, "REGULAR")
    recovery._match(root / f"regular-{slot}.json", receipt)
    return case, receipt


def forecast(root: Path, run, bundle, slot, entries, *, trusted, receipt_pin, veto):
    """Measure a separately registered 10a forecast. No lock means no retroactive evidence."""
    _guard(root, veto)
    entries = tuple(entries)
    case, receipt = _replay(root, run, bundle, slot, entries, trusted, receipt_pin)
    lock = case["locks"][str(slot)]
    _check(lock is not None, "NO_LOCK")
    result = meta.evaluate(
        entries, bundle, lock, bundle_pin=case["bundle"], run=run, lock_pin=receipt["body"]["lock"]
    )
    row = receipt["body"]["lineage"][-1]
    measured = read(result, result["sha256"])
    _check(
        measured["learning"] == row["learning_digest"]
        and measured["next_model"] == row["model_after"]
        and measured["session"] == row["session"],
        "FORECAST",
    )
    return _receipt(
        "FORECAST",
        receiver=f"A_{slot}",
        generation=trusted,
        regular=receipt_pin,
        unit="BRIER",
        measurement=result,
    )


def review(root: Path, run, bundle, slot, entries, prefix, *, trusted, receipt_pin, veto):
    """Read only the preregistered reference prefix and the exact control. Never consume a new fit."""
    with _write(root, veto):
        case, receipt = _replay(root, run, bundle, slot, entries, trusted, receipt_pin)
        result = _review(root, run, case, trusted, slot, receipt, tuple(prefix))
        return _save(root / f"holdout-{slot}.json", result)


def reopen(
    root: Path,
    run,
    bundle,
    slot,
    entries,
    *,
    trusted,
    receipt_pin,
    veto,
    comparison_pin=None,
    prefix=(),
):
    """Read-only recovery. Missing or corrupt evidence must not be reconstructed on read."""
    _guard(root, veto)
    case, receipt = _replay(root, run, bundle, slot, entries, trusted, receipt_pin)
    if comparison_pin is None:
        _check(not prefix, "UNREQUESTED")
        return receipt
    result = _review(root, run, case, trusted, slot, receipt, tuple(prefix))
    _check(result["sha256"] == comparison_pin, "REVIEW")
    recovery._match(root / f"holdout-{slot}.json", result)
    return result


def project(raw, report, *, report_pin):
    """Overlay only named edges. A second use cannot change a route or its original first case."""
    data = read(report, report_pin)
    routes = start.routes(raw)
    _check(
        set(data) == {"schema", "register", "authority", "evidence"}
        and data["schema"] == VERSION
        and data["register"] == start.REGISTER
        and data["authority"] == "NONE"
        and set(data["evidence"]) == set(ROUTES)
        and all(pin(v) for v in data["evidence"].values())
        and len(set(data["evidence"].values())) == len(ROUTES),
        "REPORT",
    )
    uses = {key: purpose for purpose, keys in ROUTES.items() for key in keys}
    _check(len(uses) == sum(map(len, ROUTES.values())) and uses.keys() <= routes.keys(), "ROUTES")
    return {
        key: dict(row, purpose=uses.get(key), check=data["evidence"].get(uses.get(key)))
        for key, row in routes.items()
    }
