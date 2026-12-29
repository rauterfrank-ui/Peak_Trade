"""12a. Offline supervision evidence. Never start, signal or rearm a service."""

import os
from pathlib import Path
from subprocess import Popen

from scripts.ops.paper_evidence_v1 import calendar, handover, registration, supervisor
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_meta_a_v1 as roles
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_supervision.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("SUPERVISION_" + reason)


def _instrument(trust, scope):
    contracts = []
    for lane in ("2", "5"):
        entries = trust["candidates"][lane]
        _check(len(entries) == 1, "AMBIGUOUS")
        candidate = registration.reconstruct(entries[0])
        _check(
            candidate.slot.native_id == scope["native"]
            and candidate.slot.instrument_id == scope["instrument"],
            "INSTRUMENT",
        )
        contracts.append(candidate.native_contract.to_dict())
    _check(contracts[0] == contracts[1], "CONTRACT")
    return digest(contracts[0])


def _obligations(trust, generation, plan, observations, pins, now):
    batch = trust["batch"]
    report = start.reconcile(
        plan,
        observations,
        trusted_calendar=pins["plan"],
        trusted_observations=pins["observations"],
        baseline=pins["baseline"],
    )["body"]
    mandate = read(plan, pins["plan"])
    (term,) = mandate["terms"]
    _check(
        mandate["mandate"] == generation
        and mandate["until"] == batch["expires"]
        and mandate["slots"] == batch["slots"]
        and term["due"] == batch["opens"]
        and term["revision"] == trust["revision"]
        and term["manual_id"] == batch["run"]
        and term["duty"] == "REQUIRED"
        and report["as_of"] == now
        and not report["unmatched_sources"]
        and not report["unmatched_receipts"],
        "MANDATE",
    )
    rows = {r["slot"]: r for r in report["rows"]}
    _check(rows[3]["status"] == "TOPOLOGY_ONLY" and rows[1]["source"], "SOURCE")
    run = start._source(rows[1]["source"])
    calendar.require_series_window(trust, run.created)
    return run, rows


def inspect(root: Path, *, pins, plan, observations, bundle, effects, now, veto):
    """Read an existing exercise at a trusted UTC second, never in the stop or N1 path.

    The caller supplies independent pins and a current veto. Only an explicitly
    non-sending exercise can be replayed. A receipt alone says nothing about fills.
    """
    _check(veto is False, "VETO")
    roles.original._offline()
    _check(stamp(now), "CLOCK")
    _check(
        set(pins)
        == {"generation", "schedule", "plan", "baseline", "bundle", "effects", "observations"}
        and all(pin(v) for v in pins.values()),
        "PINS",
    )
    trust = supervisor._schedule(root, pins["schedule"])["trust"]
    generation = handover.digest(trust)
    _check(generation == pins["generation"], "GENERATION")
    calendar.verify(trust)
    run, rows = _obligations(trust, generation, plan, observations, pins, now)
    shared = read(bundle, pins["bundle"])["shared"]["body"]
    source = shared["question"]["scope"]
    scope = dict(source, slot=1, surface=roles.public._ROLES[1][0], git_sha=run.sha)
    views = roles._roles(bundle, pins["bundle"], run, scope, now * 10**9)
    _check(shared["known_ns"] >= run.created * 10**9, "EARLY")
    contract = _instrument(trust, source)
    case = views[0]["case"]
    evidence = read(effects, pins["effects"])
    _check(
        evidence
        == dict(
            generation=generation,
            case=case,
            observations=pins["observations"],
            sessions={v["session"]: "NO_SUBMIT" for v in views},
            authority="NONE",
        ),
        "UNRESOLVED_EFFECT",
    )
    # A missing receipt is local to its role. Never infer a successful learning cycle.
    paths = []
    for view in views:
        slot = view["slot"]
        row = rows[slot]
        receipt = row["receipt"]
        paths.append(
            dict(
                slot=slot,
                session=view["session"],
                role=view["role"],
                surface=view["surface"],
                obligation=row["obligation"],
                status=row["status"],
                evidence=shared["receipt"]
                if slot == 3
                else receipt["evidence"]
                if receipt
                else None,
            )
        )
    beat = supervisor.read_heartbeat(trust)
    _check(beat["schedule"] == pins["schedule"], "SCHEDULE")
    handover.guard(trust, beat, now)
    folder = Path(trust["series"])
    _check(
        not any(
            os.path.lexists(p)
            for p in (
                folder / "closed.json",
                folder / "shutdown.json",
                folder / "shutdown",
                folder / "review-started",
                root / "review-intent.json",
            )
        ),
        "TERMINAL",
    )
    return sealed(
        dict(
            schema=VERSION,
            parents=pins.copy(),
            generation=generation,
            timers=handover.timers(trust),
            run=run.identity(),
            case=case,
            native=source["native"],
            instrument=source["instrument"],
            contract=contract,
            as_of=now,
            pulse=handover.digest(beat),
            paths=paths,
            observations_complete=all(
                rows[i]["status"] == "OBSERVED" for i in trust["batch"]["slots"]
            ),
            authority="NONE",
            resend_authorized=False,
            automatic_followup=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


class ExitWitness:
    """Hold direct child handles across loss of the series. No PID lookup or control."""

    def __init__(self, snapshot, *, trusted, stop, children):
        body = read(snapshot, trusted)
        self._generation = body["generation"]
        _check(
            body["schema"] == VERSION
            and body["authority"] == "NONE"
            and type(stop) is handover.GenerationStop
            and not stop.requested
            and stop.confirmation == self._generation,
            "GENERATION",
        )
        sessions = {p["session"]: p["slot"] for p in body["paths"]}
        _check(
            len(sessions) == 5
            and set(sessions.values()) == {1, 2, 3, 4, 5}
            and set(sessions) == set(children),
            "SESSIONS",
        )
        self._children = [(slot, session, children[session]) for session, slot in sessions.items()]
        _check(
            all(isinstance(p, Popen) and p.poll() is None for _, _, p in self._children)
            and len({p.pid for _, _, p in self._children}) == 5,
            "CHILDREN",
        )
        self._trusted = trusted
        self._stop = stop

    def quiescent(self, generation):
        """Additional condition for the owner's verify callback, before archival."""
        return (
            generation == self._generation
            and self._stop.requested
            and all(p.poll() is not None for _, _, p in self._children)
        )

    def receipt(self):
        stop = self._stop
        _check(
            stop.confirmation == self._generation and stop.requested and stop.confirmed,
            "UNCONFIRMED",
        )
        exits = [
            dict(slot=i, session=s, pid=p.pid, returncode=p.poll()) for i, s, p in self._children
        ]
        _check(all(e["returncode"] is not None for e in exits), "RUNNING")
        return sealed(
            dict(
                schema=VERSION,
                generation=self._generation,
                snapshot=self._trusted,
                exits=exits,
                authority="NONE",
                automatic_followup=False,
            )
        )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("timing", "roles", "stop", "recovery", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "12a" else None)
        for k, v in start.routes(raw).items()
    }
