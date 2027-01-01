"""Read-only aggregation of independently published inputs for an offline commission."""

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from scripts.ops import offline_schedule_commission_v1 as api

q, s, check, duty = api.q, api.s, api.check, api.duty
VERSION = "s4.schedule.inputs.v1"
SOURCES = ("comparison", "candidates", "calendar", "capacity")


@dataclass(frozen=True)
class Inbox:
    """Read immutable packets by digest from an existing private delivery directory."""

    root: Path
    identity: list

    def __call__(self, pin):
        check(s.pin(pin) and duty.storage._identity(str(self.root)) == self.identity, "INPUT_INBOX")
        path = self.root / (pin + ".json")
        try:
            packet = s.sealed(api.custody.files._file(path))
        except FileNotFoundError:
            # Missing input is pending. A lost directory is a fault.
            check(duty.storage._identity(str(self.root)) == self.identity, "INPUT_INBOX")
            return None
        check(duty.storage._identity(str(self.root)) == self.identity, "INPUT_INBOX")
        s.read(packet, pin)
        return packet


def _comparison(policy):
    check(
        set(policy) == {"minimum_edge", "stress", "baseline", "rationale"}
        and type(policy["baseline"]) is dict
        and policy["baseline"],
        "INPUT_POLICY",
    )
    minimum = policy["minimum_edge"]
    criteria = q.comparison_criteria(minimum["minimum"])
    check(s.dg(minimum) == s.dg(criteria["minimum_edge"]), "INPUT_UNIT")
    stress = policy["stress"]
    s.validate_stress(stress)
    reasons = policy["rationale"]
    check(
        set(reasons) == {"minimum_edge", *stress}
        and all(type(v) is str and v.strip() for v in reasons.values()),
        "INPUT_RATIONALE",
    )
    engine = json.loads(s.CONFIG.read_bytes())["engine"]
    return dict(
        baseline=policy["baseline"],
        strategy=engine["economic_evaluation_v1"]["strategy_params"],
        risk=engine["risk"],
        costs=engine["backtest"],
        split=[720, 360, 360],
        stress=stress,
        criteria=criteria,
    )


def scope(archive, targets, locations, roster):
    """Public measurement scope, including the complete candidate set and target identities."""
    fixed = [locations[k] for k in ("budget", "office", "vault", "effects")]
    fixed.extend(row[k] for row in targets.values() for k in ("records", "register"))
    future = list(locations["days"].values()) + [row["root"] for row in targets.values()]
    identities = {name: duty.storage._identity(name) for name in fixed}
    identities.update({name: duty.storage._future(name) for name in future})
    values = [archive.trusted, targets, locations, identities, roster]
    if archive.progress.reservation is not None:
        values.append(archive.progress.reservation)
    return s.dg(values)


def _timing(capacity, archive, roster, cutoff):
    timing = deepcopy(capacity["timing"])
    profile = timing["storage_profile"]
    measured = capacity["measurement"]
    check(
        set(timing) == {"start_ns", "occupied", "storage_profile"}
        and set(profile) == {"budget", "office", "vault", "effects", "days"}
        and type(measured) is dict
        and set(measured)
        == {
            "source",
            "scope",
            "known_ns",
            "bytes",
            "primary_bytes",
            "witness_bytes",
            "overhead_ns",
            "replay_ns",
        }
        and s.pin(measured["source"])
        and s.stamp(measured["known_ns"])
        and measured["known_ns"] <= cutoff
        and measured["scope"] == scope(archive, capacity["targets"], profile, roster),
        "INPUT_MEASUREMENT",
    )
    profile.update(
        cycle=archive.cycle,
        basis=s.dg(measured),
        bytes=measured["bytes"],
        custody=dict(
            primary=str(archive.root),
            witness=str(archive.witness),
            primary_bytes=measured["primary_bytes"],
            witness_bytes=measured["witness_bytes"],
        ),
    )
    if archive.progress.reservation is not None:
        profile["custody"]["progress"] = deepcopy(archive.progress.reservation)
    timing.update(overhead_ns=measured["overhead_ns"], replay_ns=measured["replay_ns"])
    return timing


def _assemble(index, data, archive, history):
    policy, roster, grid, capacity = (data[key] for key in SOURCES)
    comparison = _comparison(policy)
    criteria = {key: s.dg(v) for key, v in comparison["criteria"].items()}
    check(
        set(grid) == {"first_open_ns", "lead_ns", "advance_ns", "days"}
        and s.stamp(grid["first_open_ns"])
        and type(grid["days"]) is list
        and len(grid["days"]) >= 2,
        "INPUT_CALENDAR",
    )
    days = [str(grid["first_open_ns"] + i * s.DAY) for i in range(len(grid["days"]))]
    check(
        set(capacity) == {"timing", "targets", "measurement"}
        and set(capacity["targets"]) == set(roster) == set(days),
        "INPUT_CAPACITY",
    )
    entries, terms = [], {}
    for day, schedule in zip(days, grid["days"], strict=True):
        check(
            set(schedule) == {"slot", "window", "draft", "constraints"}
            and set(schedule["draft"]["windows"]) == {day},
            "INPUT_DAY",
        )
        row, target = roster[day], capacity["targets"][day]
        check(
            set(row) == {"universe", "options", "funding"}
            and row["universe"] == sorted(row["options"]) == sorted(row["funding"])
            and row["universe"],
            "INPUT_UNIVERSE",
        )
        check(set(target) == {"root", "records", "register"}, "INPUT_TARGET")
        # No preselection, silent replacements, or overriding frozen destination paths.
        draft = deepcopy(schedule["draft"])
        check(
            not {"storage", "records", "register"} & draft.keys()
            and "days" not in draft["qualification"]
            and "funding" not in draft["journal"],
            "INPUT_OVERRIDE",
        )
        draft["qualification"]["days"] = {day: row["options"]}
        draft["journal"]["funding"] = {day: row["funding"]}
        draft.update(records=target["records"], register=target["register"])
        constraints = schedule["constraints"]
        api.boot._terms(draft, constraints)
        entries.append(
            dict(
                root=target["root"], universe=row["universe"], draft=draft, constraints=constraints
            )
        )
        series = dict(
            first_open_ns=int(day),
            lead_ns=grid["lead_ns"],
            advance_ns=grid["advance_ns"],
            revision=index["revision"],
            baseline=s.dg(comparison["baseline"]),
            days=[dict(slot=schedule["slot"], criteria=criteria, stress=policy["stress"])],
        )
        terms[day] = dict(series=series, windows={day: schedule["window"]}, comparison=comparison)
    timing = _timing(capacity, archive, roster, index["known_ns"])
    return api.proposal(
        entries,
        terms,
        revision=index["revision"],
        release=index["release"],
        roles=index["roles"],
        archive=archive,
        timing=timing,
        history=history,
    )


def _pending(kind, missing):
    return s.sealed(dict(status=kind, missing=missing, authority="NONE"))


@dataclass(frozen=True)
class Intake:
    """One explicit external event per poll. Neither a service nor a signing authority."""

    archive: api.custody.Archive
    veto: Callable
    latest: Callable
    read: Callable
    current: Callable
    confirmations: Callable

    def _guard(self):
        duty.h.attribution._offline()
        check(self.veto() is False, "COMMISSION_VETO")
        self.archive.verify()

    def _collect(self, origin):
        packet = self.read(origin)
        if packet is None:
            return None, _pending("AWAITING_INPUTS", ["index"])
        index = s.read(packet, origin)
        check(
            set(index) - {"originals"}
            == {
                "schema",
                "authority",
                "cycle",
                "generation",
                "custody",
                "revision",
                "release",
                "keys",
                "roles",
                "sources",
                "known_ns",
                "until_ns",
            }
            and ("originals" not in index or s.pin(index["originals"]))
            and index["schema"] == VERSION
            and index["authority"] == "NONE"
            and index["cycle"] == self.archive.cycle
            and index["custody"] == self.archive.trusted
            and s.stamp(index["generation"])
            and s.stamp(index["known_ns"])
            and s.stamp(index["until_ns"])
            and index["known_ns"] <= duty.now() < index["until_ns"]
            and set(index["sources"]) == set(SOURCES)
            and all(s.pin(x) for x in index["sources"].values()),
            "INPUT_INDEX",
        )
        q._release(index["revision"], index["release"])
        api._roles(index["roles"])
        values, missing = {}, []
        expiry = index["until_ns"]
        for kind in SOURCES:
            self._guard()
            pin = index["sources"][kind]
            packet = self.read(pin)
            if packet is None:
                missing.append(kind)
                continue
            record = s.read(packet, pin)
            check(
                set(record)
                == {
                    "source",
                    "cycle",
                    "generation",
                    "revision",
                    "known_ns",
                    "until_ns",
                    "authority",
                    "value",
                }
                and record["source"] == kind
                and record["authority"] == "NONE"
                and all(
                    s.dg(record[k]) == s.dg(index[k]) for k in ("cycle", "generation", "revision")
                )
                and s.stamp(record["known_ns"])
                and s.stamp(record["until_ns"])
                and record["known_ns"] <= index["known_ns"] < record["until_ns"]
                and duty.now() < record["until_ns"],
                "INPUT_SOURCE",
            )
            expiry = min(expiry, record["until_ns"])
            values[kind] = record["value"]
        if missing:
            return None, _pending("AWAITING_INPUTS", missing)
        return dict(index, inputs_until_ns=expiry), values

    def _fresh(self, origin, index, packet):
        self._guard()
        check(self.latest(self.archive.cycle) == origin, "INPUT_CHANGED")
        plan = packet["body"]["plan"]["body"]
        now = duty.now()
        check(
            index["known_ns"] <= now < index["inputs_until_ns"]
            and index["known_ns"] <= plan["start_ns"] < index["inputs_until_ns"]
            and now <= plan["latest_start_ns"],
            "INPUT_LATE",
        )
        duty.storage._access(plan["storage"], preview=True)

    def poll(self, *, history=None):
        """Return missing evidence, a signable proposal, or a confirmed idle Commission."""
        self._guard()
        saved = self.archive._load("commission/mandate")
        if saved is not None:
            case = saved["body"]["case"]
            ref = api.mandates.Mandate(
                self.current(self.archive.cycle),
                max(
                    v["at_ns"] for group in saved["body"]["proofs"].values() for v in group.values()
                ),
                case["until_ns"],
                self.current,
                self.latest,
            )
            owner = api.Commission(self.archive, case["request"], self.veto, ref)
            order, _ = owner._request()
            q._release(order["revision"], order["release"])
            return owner
        check(self.archive.lookup("commission/request") is None, "MANDATE_MISSING")
        origin = self.latest(self.archive.cycle)
        if origin is None:
            return _pending("AWAITING_INPUTS", ["index"])
        check(s.pin(origin), "INPUT_ORIGIN")
        index, data = self._collect(origin)
        if index is None:
            return data
        self._guard()
        packet = _assemble(index, data, self.archive, history)
        self._fresh(origin, index, packet)
        case = api.mandates.challenge(
            packet["body"],
            self.archive,
            generation=index["generation"],
            origin=origin,
            keys=index["keys"],
            known_ns=index["known_ns"],
            until_ns=index["until_ns"],
            inputs_until_ns=index["inputs_until_ns"],
        )
        proofs = deepcopy(self.confirmations(s.dg(case)))
        self._guard()
        if proofs is None:
            proofs = {}
        check(type(proofs) is dict and set(proofs) <= set(api.mandates.ROLES), "INPUT_SIGNATURE")
        missing = [role for role in api.mandates.ROLES if role not in proofs]
        current = self.current(self.archive.cycle)
        if current is None:
            missing.append("independent_head")
        else:
            check(current == s.dg(case), "MANDATE_ORIGIN")
        self._fresh(origin, index, packet)
        if missing:
            return s.sealed(
                dict(
                    status="AWAITING_CONFIRMATIONS",
                    case=case,
                    proposal=packet,
                    missing=missing,
                    authority="NONE",
                )
            )
        ref = api.mandates.bind(
            self.archive,
            packet,
            s.sealed(dict(case=case, proofs=proofs)),
            current=self.current,
            latest=self.latest,
            clock=duty.now,
            veto=self.veto,
        )
        return api.Commission(self.archive, packet["sha256"], self.veto, ref)


def delivered(archive, *, veto, supplies, signatures, latest, current):
    """Private, read-only S4 delivery. Only the two external heads are trusted."""
    check(type(supplies) is Inbox and type(signatures) is Inbox, "INPUT_INBOX")
    folders = [supplies.root, signatures.root, archive.root, archive.witness]
    for i, folder in enumerate(folders):
        for other in folders[:i]:
            api.custody.files._separate(folder, other)

    def confirmations(pin):
        check(
            s.pin(pin) and duty.storage._identity(str(signatures.root)) == signatures.identity,
            "INPUT_INBOX",
        )
        proofs = {}
        for role in api.mandates.ROLES:
            check(veto() is False, "COMMISSION_VETO")
            path = signatures.root / (pin + "-" + role + ".json")
            try:
                doc = api.custody.files._file(path)
            except FileNotFoundError:
                continue
            check(
                set(doc) == {"case", "role", "proofs"}
                and doc["case"] == pin
                and doc["role"] == role,
                "INPUT_SIGNATURE",
            )
            proofs[role] = doc["proofs"]
        check(duty.storage._identity(str(signatures.root)) == signatures.identity, "INPUT_INBOX")
        return proofs

    return Intake(archive, veto, latest, supplies, current, confirmations)
