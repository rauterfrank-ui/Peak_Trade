"""One isolated FLAT rehearsal per study workspace. All clocks are fixture clocks.

The caller supplies independent trust anchors, comparison pin and revocation
status. A signed request scopes two new paired sessions and a single read-only
decision. A separate receipt binds the completed tapes. No model is published.
"""

from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_flat_paper_v1 as paper
from scripts.ops import offline_paper_recovery_v1 as recovery
from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, tape_key

PAIRS = ("trial-1", "trial-2")
PROBE = "readback"
CALENDAR = (*PAIRS, PROBE)


def request(root, comparison, *, keys, issued, expires):
    """Rebuild the proposal and describe the exact scope to sign. No writes."""
    originals.workspace(root)
    require(
        set(keys) == set(study.ROLES)
        and len(set(keys.values())) == 3
        and all(study.is_digest_v1(k) for k in keys.values()),
        "INDEPENDENCE",
    )
    report = checked(root / "comparison.json", comparison)
    require(report["proposal_only"] is True and report["authority"] == "NONE", "PROPOSAL")
    plan_key, dev = report["plan"], report["development"]
    plan = checked(root / "plan.json", plan_key)
    originals.check_design(
        plan["revision"],
        plan["development"],
        plan["comparison"],
        plan["replication"],
        D(plan["minimum_delta"]),
        D(plan["max_drawdown"]),
        D(plan["uncertainty"]),
        D(plan["limit"]),
    )
    names = plan["development"] + plan["comparison"] + plan["replication"]
    require(
        plan["schema"] == "offline_flat_calendar.v1"
        and plan["authority"] == "NONE"
        and plan["target"]["authority"] == "NONE"
        and not set(CALENDAR).intersection(names)
        and all((root / n).resolve() == root / n for n in names),
        "CALENDAR",
    )
    expected = paper.evaluate(root, plan_key, dev, report["results"])
    require(digest(expected) == comparison, "COMPARISON")
    last = plan["replication"][-1]
    end = checked(root / last / "result.json", report["results"][last])["end"]
    require(
        study._time(issued) and study._time(expires) and end < issued < expires <= issued + 7200,
        "WINDOW",
    )
    before, after = originals.models(root, plan_key, dev)
    require(before["versions"][-1]["gross"] != after["versions"][-1]["gross"], "UNCHANGED")
    return dict(
        schema="offline_flat_adoption.v1",
        source="FIXTURE",
        authority="NONE",
        scope="PAIRED_PAPER_AND_ONE_READ",
        keys=digest(keys),
        comparison=comparison,
        plan=plan_key,
        development=dev,
        revision=plan["revision"],
        previous=before["version"],
        candidate=after["version"],
        issued=issued,
        expires=expires,
        pairs=list(PAIRS),
        probe=PROBE,
    )


def receipt(order, tapes):
    """Producer and reviewer sign this independently of the earlier mandate."""
    require(set(tapes) == set(CALENDAR) and all(tapes.values()), "INVENTORY")
    return dict(
        schema="offline_flat_receipt.v1",
        order=digest(order),
        tapes={k: tape_key(k, tapes[k]) for k in CALENDAR},
        authority="NONE",
    )


def _admit(order, plan, tapes, now, revoked_at):
    require(
        study._time(now)
        and order["issued"] < now < order["expires"]
        and (revoked_at is None or study._time(revoked_at) and now < revoked_at),
        "VALIDITY",
    )
    prior = order["issued"]
    for name in CALENDAR:
        previous = None
        for point in tapes[name]:
            require(type(point) is originals.Sample, "SAMPLE")
            point.verify(plan, previous)
            m = point.market
            require(
                prior < min(m.market_event_unix, m.book_event_unix, m.observed_unix)
                and point.booked <= now
                and m.slot.quote_currency == plan["quote"],
                "PARTITION",
            )
            previous = point
        prior = previous.booked


def _session(folder, order, plan, versions, name, tape, pin, journal):
    key = paper._replay_arms(
        folder,
        order["plan"],
        order["development"],
        name,
        tape,
        pin,
        plan,
        versions,
        journal=journal,
    )
    result = checked(folder / name / "result.json", key)
    blocked = set()
    head = result["head"]
    for i in reversed(range(result["count"])):
        state = checked(folder / name / f"{i}.account", head)
        step = checked(folder / name / f"{i}.decision", state["decision"])
        head = step["parent"]
        for label, row in step["arms"].items():
            if "blocked" in row or row["status"] == "BLOCKED":
                blocked.add(label)
    arms = {}
    for label, row in result["arms"].items():
        problems = [row["problem"]] if row["problem"] else []
        if label in blocked:
            problems.append("BLOCKED")
        if row["pending"] or any(x["opportunity"] is None for x in row["opportunities"]):
            problems.append("UNMEASURED")
        arms[label] = dict(
            net=row["net"], drawdown=row["drawdown"], problems=problems, forecasts=row["measured"]
        )
    return dict(result=key, arms=arms)


@paper.accounting_decimal_context_v1()
def _probe(plan, model, tape):
    """Consume the retained version at the next decision cut without booking a fill."""
    with TemporaryDirectory() as work:
        arm = paper.Arm(Path(work).resolve(), PROBE, plan, tape[0].market, model)
        for i, sample in enumerate(tape):
            row, _ = arm.step(sample, digest(sample.evidence()))
            if "prediction" in row:
                p = row["prediction"]
                require(
                    p["model"] == model["version"]
                    and p["gross"] == model["versions"][-1]["gross"]
                    and i == len(tape) - 1,
                    "READER",
                )
                return dict(
                    index=i,
                    model=p["model"],
                    gross=p["gross"],
                    prediction=digest(p),
                    decision=row["decision"],
                )
    raise ValueError("OFFLINE_FLAT_NO_READER")


def run(
    root,
    comparison,
    *,
    keys,
    issued,
    expires,
    approval,
    holdouts,
    tapes,
    confirmation,
    now,
    revoked_at,
):
    """Verify signatures and originals before binding one immutable rehearsal."""
    order = request(root, comparison, keys=keys, issued=issued, expires=expires)
    study._signed(keys, approval, ("mandate", "reviewer"), order)
    tapes = {name: tuple(rows) for name, rows in tapes.items()}
    packet = receipt(order, tapes)
    study._signed(keys, confirmation, ("producer", "reviewer"), packet)
    plan = checked(root / "plan.json", order["plan"])
    _admit(order, plan, tapes, now, revoked_at)
    results = checked(root / "comparison.json", comparison)["results"]
    require(set(holdouts) == set(results), "HOLDOUTS")
    with originals.verify_existing():
        for name, key in results.items():
            samples = tuple(holdouts[name])
            trusted = checked(root / name / "result.json", key)["tape"]
            require(
                paper.replay(
                    root, order["plan"], order["development"], name, samples, trusted=trusted
                )
                == key,
                "ORIGINAL",
            )
    folder = root / "adoption.v1"
    require(folder.resolve() == folder, "ROOT")
    with recovery.exclusive(root):
        bound = dict(
            order=order,
            approval=approval,
            receipt=packet,
            confirmation=confirmation,
            now=now,
            revoked_at=revoked_at,
        )
        # V1 completions from before the journal are audit-only. An interrupted
        # legacy trial cannot prove its committed prefix.
        log = root / recovery.JOURNAL
        if not log.exists() and (folder / "result.json").exists():
            originals.workspace(folder)
            with originals.verify_existing():
                return _measure(root, folder, bound, tapes, None)
        bound["journal"] = recovery.JOURNAL
        require(log.resolve() == log, "ROOT")
        if (log / "generation.json").is_file():
            previous = originals.study.read_v1(log / "generation.json")
            require(study._time(previous["now"]) and previous["now"] <= now, "CLOCK")
            bound["now"] = previous["now"]
            _admit(order, plan, tapes, bound["now"], revoked_at)
        journal = recovery.Journal(folder, bound)
        result = _measure(root, folder, bound, tapes, journal)
        journal.finish()
        return result


def _measure(root, folder, bound, tapes, journal):
    publish = journal.publish if journal else retain
    order, packet = bound["order"], bound["receipt"]
    plan = checked(root / "plan.json", order["plan"])
    binding = publish(folder / "bound.json", bound)
    versions = originals.models(root, order["plan"], order["development"])
    sessions = {}
    for name in PAIRS:
        sessions[name] = _session(
            folder, order, plan, versions, name, tapes[name], packet["tapes"][name], journal
        )
        if stop_trial(plan, sessions[name]["arms"]):
            break
    verdict = verdict_for(plan, order, binding, sessions)
    pin = publish(folder / "measurement.json", verdict)
    choice = checked(folder / "measurement.json", pin)["selected"]
    model = originals.study.load(root / (choice + ".model"), choice)
    reader = _probe(plan, model, tapes[PROBE])
    require(digest(receipt(order, tapes)) == digest(packet), "TAPES")
    return publish(folder / "result.json", dict(measurement=pin, reader=reader, authority="NONE"))


def stop_trial(plan, arms):
    return (
        any(a["problems"] for a in arms.values())
        or not all(arms[k]["forecasts"] for k in ("before", "after"))
        or D(arms["after"]["drawdown"]) > D(plan["max_drawdown"])
    )


def verdict_for(plan, order, binding, sessions):
    """Same paired thresholds and previous-version fallback for isolated Paper trials."""
    require(list(sessions) == list(PAIRS[: len(sessions)]) and sessions, "TRIAL_ORDER")
    phase = study._phase(dict(plan, trial=list(sessions)), "trial", sessions)
    keep = len(sessions) == len(PAIRS) and not phase["reasons"]
    selected = order["candidate"] if keep else order["previous"]
    return dict(
        binding=binding,
        skipped=[k for k in PAIRS if k not in sessions],
        sessions=sessions,
        phase=phase,
        quote=plan["quote"],
        outcome="KEEP_IN_TEST" if keep else "ROLLBACK",
        selected=selected,
        authority="NONE",
        training_target=False,
    )


def read(root, key, comparison, **inputs):
    """Cold audit. A missing original or intermediate record must never be repaired."""
    originals.workspace(root)
    folder = root / "adoption.v1"
    require(folder.resolve() == folder, "ROOT")
    result = checked(folder / "result.json", key)
    with originals.verify_existing():
        require(run(root, comparison, **inputs) == key, "RESULT")
    return checked(folder / "measurement.json", result["measurement"]), result["reader"]
