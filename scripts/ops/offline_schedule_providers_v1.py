"""Supply the existing offline intake from independently pinned original records."""

from dataclasses import dataclass, replace
from typing import Callable

from scripts.ops import offline_schedule_admission_v1 as admission
from scripts.ops import offline_schedule_measurement_v1 as meter
from scripts.ops import offline_schedule_inputs_v1 as inputs
from scripts.ops import offline_schedule_confirmations_v1 as auth

s, duty, check, q = inputs.s, inputs.duty, inputs.check, inputs.q
VERSION = "s4.schedule.providers.v1"
COSTS = admission.COSTS


def comparison(value):
    """Use only the prospective policy owner's stated edge, units and stress decisions."""
    check(set(value) == {"baseline", "edge", "stress"} and value["stress"], "SUPPLIER_POLICY")
    edge = value["edge"]
    check(set(edge) == {"minimum", "metric", "unit", "direction", "reason"}, "SUPPLIER_EDGE")
    stress, reasons = {}, {"minimum_edge": edge["reason"]}
    for name, row in value["stress"].items():
        check(set(row) == {"value", "reason"}, "SUPPLIER_STRESS")
        stress[name], reasons[name] = row["value"], row["reason"]
    result = dict(
        baseline=value["baseline"],
        minimum_edge={k: v for k, v in edge.items() if k != "reason"},
        stress=stress,
        rationale=reasons,
    )
    inputs._comparison(result)
    return result


def candidates(days):
    result = {}
    for key, day in days.items():
        check(set(day) == {"eligible", "contracts"} and day["eligible"], "SUPPLIER_ROSTER")
        options, funding = {}, {}
        for record in day["contracts"]:
            native = record["native"]
            product = duty.ready.products.slot(native)
            check(
                set(record) == {"native", "instrument", "option", "funding"}
                and product.native_id == native
                and product.instrument_id == record["instrument"]
                and native not in options,
                "SUPPLIER_PRODUCT",
            )
            options[native], funding[native] = record["option"], record["funding"]
            if funding[native] is not None:
                check(funding[native]["native"] == native, "SUPPLIER_FUNDING")
        check(sorted(day["eligible"]) == sorted(options), "SUPPLIER_ROSTER")
        result[key] = dict(universe=sorted(options), options=options, funding=funding)
    return result


def calendar(value):
    check(
        set(value) == {"lead_ns", "advance_ns", "openings"} and len(value["openings"]) >= 2,
        "SUPPLIER_CALENDAR",
    )
    days = []
    for row in value["openings"]:
        opening = row["open_ns"]
        check(
            set(row) == {"open_ns", "slot", "window", "draft", "constraints"}
            and s.stamp(opening)
            and opening % s.DAY == 0
            and (not days or opening == first + len(days) * s.DAY),
            "SUPPLIER_SEQUENCE",
        )
        if not days:
            first = opening
        days.append({k: v for k, v in row.items() if k != "open_ns"})
    return dict(
        first_open_ns=first, lead_ns=value["lead_ns"], advance_ns=value["advance_ns"], days=days
    )


def prebind(*, schedule, eligible, **terms):
    """Project a draft from day grids and eligible lists before the archive has inodes."""
    grid = calendar(schedule)
    days = []
    for row in schedule["openings"]:
        opening = row["open_ns"]
        key = str(opening)
        roster = eligible[key]
        check(roster and len(set(roster)) == len(roster), "CALENDAR_ROSTER")
        draft = row["draft"]
        window = row["window"]
        observation = draft["windows"][key]
        development = opening - grid["lead_ns"]
        days.append(
            dict(
                open_ns=opening,
                start_ns=development - grid["advance_ns"],
                development_ns=development,
                journal_lead_ns=draft["journal"]["lead_ns"],
                observation_start_ns=q.ctx._at(observation["start"]),
                observation_end_ns=q.ctx._at(observation["end"]),
                first_close_ns=q.ctx._at(window["first_close"]),
                second_close_ns=q.ctx._at(window["second_close"]),
                search_ns=q.ctx._at(window["search_at"]),
                slot=row["slot"],
                universe=s.dg(sorted(roster)),
            )
        )
    check(set(eligible) == {str(d["open_ns"]) for d in days}, "CALENDAR_ROSTER")
    return admission.propose(days=days, **terms)


def measure(*, archive, roster, targets, timing, specimens, veto):
    """Capture registered units for every day. Return an unsigned capacity original only."""
    duty.h.attribution._offline()
    check(veto() is False and archive.progress.reservation is not None, "METER_VETO")
    grant = s.read(archive.progress.grant, archive.progress.reservation["grant"])
    approved = admission.bound(grant)
    deadline = approved["start_ns"] - approved["limits"]["start_reserve_ns"]

    def stopped():
        return veto() is not False or not grant["known_ns"] <= duty.now() <= deadline

    check(not stopped(), "METER_VETO")
    profile = timing["storage_profile"]
    scope = inputs.scope(archive, targets, profile, roster)
    days = {str(d["open_ns"]): d["universe"] for d in approved["days"]}
    check(
        set(days) == set(targets) == set(roster) == set(specimens) == set(profile["days"])
        and all(s.dg(sorted(roster[k]["universe"])) == v for k, v in days.items())
        and all(s.dg(timing[k]) == s.dg(approved[k]) for k in ("occupied", "start_ns")),
        "METER_SCOPE",
    )
    samples = []
    for day in days:
        check(specimens[day], "METER_DAYS")
        for spec in specimens[day]:
            samples.append(meter.capture(scope=scope, day=int(day), veto=stopped, **spec))
    check(
        not stopped() and inputs.scope(archive, targets, profile, roster) == scope,
        "METER_CHANGED",
    )
    meter.observations(
        samples,
        approved,
        scope,
        min(duty.now(), deadline),
        grant,
    )
    return dict(
        targets=targets, timing=timing, scope=scope, samples=samples, reserve=approved["reserve"]
    )


def capacity(value, archive, roster, cutoff, source):
    """Scope-specific observed peaks plus explicit owner reserves. No extrapolation."""
    check(
        set(value) == {"targets", "timing", "scope", "samples", "reserve"} and value["samples"],
        "SUPPLIER_MEASUREMENTS",
    )
    targets, timing = value["targets"], value["timing"]
    scope = inputs.scope(archive, targets, timing["storage_profile"], roster)
    check(value["scope"] == scope, "SUPPLIER_SCOPE")
    previous = 0
    bounds = set(duty.storage.BOUNDS)

    admission.units(value["reserve"], 0)
    samples = value["samples"]
    if archive.progress.reservation is not None:
        grant = s.read(archive.progress.grant, archive.progress.reservation["grant"])
        approved = admission.bound(grant)
        check(s.dg(value["reserve"]) == s.dg(approved["reserve"]), "METER_RESERVE")
        deadline = approved["start_ns"] - approved["limits"]["start_reserve_ns"]
        samples = meter.observations(samples, approved, scope, min(cutoff, deadline), grant)
    for sample in samples:
        check(
            set(sample) == {"known_ns", "scope", "observed"}
            and sample["scope"] == scope
            and s.stamp(sample["known_ns"])
            and previous < sample["known_ns"] <= cutoff,
            "SUPPLIER_SAMPLE",
        )
        previous = sample["known_ns"]
        admission.units(sample["observed"], 1)

    def peak(key, unit=None):
        def read(row):
            return row[unit][key] if unit else row[key]

        return max(read(v["observed"]) for v in samples) + read(value["reserve"])

    measurement = dict(
        source=source,
        scope=scope,
        known_ns=previous,
        bytes={k: peak(k, "bytes") for k in sorted(bounds)},
        **{k: peak(k) for k in COSTS},
    )
    return dict(targets=targets, timing=timing, measurement=measurement)


@dataclass(frozen=True)
class Suppliers:
    archive: inputs.api.custody.Archive
    originals: Callable
    published: Callable
    destination: inputs.Inbox
    veto: Callable
    evidence: str | None = None

    def _guard(self, pin):
        check(self.veto() is False, "SUPPLIER_VETO")
        self.archive.verify()
        check(self.published(self.archive.cycle) == pin, "SUPPLIER_CHANGED")
        check(
            duty.storage._identity(str(self.destination.root)) == self.destination.identity,
            "SUPPLIER_INBOX",
        )
        check(self.veto() is False, "SUPPLIER_VETO")

    def supply(self, *, history=None):
        """One intent. Re-read all inputs, commit immutable deliveries, publish the index last."""
        duty.h.attribution._offline()
        check(self.veto() is False, "SUPPLIER_VETO")
        pin = self.published(self.archive.cycle)
        if pin is None:
            return inputs._pending("AWAITING_ORIGINALS", ["catalogue"])
        check(s.pin(pin) and type(self.destination) is inputs.Inbox, "SUPPLIER_ORIGIN")
        if type(self.originals) is inputs.Inbox:
            for other in (self.destination.root, self.archive.root, self.archive.witness):
                inputs.api.custody.files._separate(self.originals.root, other)
        for root in (self.archive.root, self.archive.witness):
            inputs.api.custody.files._separate(self.destination.root, root)
        self._guard(pin)
        packet = self.originals(pin)
        if packet is None:
            return inputs._pending("AWAITING_ORIGINALS", ["catalogue"])
        header = s.read(packet, pin)
        retained = ()
        if self.evidence is not None:
            # The synthesized catalogue has no separate raw file. Its digest is bound by the index.
            check(
                s.pin(self.evidence) and s.dg(header.pop("evidence")) == self.evidence,
                "SUPPLIER_EVIDENCE",
            )
            retained = (packet,)
        refs = header.pop("originals")
        check(
            set(header)
            == {
                "schema",
                "cycle",
                "custody",
                "generation",
                "revision",
                "roles",
                "keys",
                "release",
                "known_ns",
                "until_ns",
                "authority",
            }
            and header["schema"] == VERSION
            and header["authority"] == "NONE"
            and header["cycle"] == self.archive.cycle
            and header["custody"] == self.archive.trusted
            and s.stamp(header["generation"])
            and s.stamp(header["known_ns"])
            and s.stamp(header["until_ns"])
            and header["known_ns"] <= duty.now() < header["until_ns"]
            and set(refs) == set(inputs.SOURCES)
            and all(s.pin(x) for x in refs.values()),
            "SUPPLIER_HEADER",
        )
        q._release(header["revision"], header["release"])
        raw, missing = {}, []
        for name in inputs.SOURCES:
            self._guard(pin)
            item = self.originals(refs[name])
            if item is None:
                missing.append(name)
                continue
            row = s.read(item, refs[name])
            check(
                set(row)
                == {
                    "source",
                    "authority",
                    "cycle",
                    "generation",
                    "revision",
                    "known_ns",
                    "until_ns",
                    "value",
                }
                and row["source"] == name
                and all(
                    s.dg(row[k]) == s.dg(header[k])
                    for k in ("cycle", "generation", "revision", "authority")
                )
                and s.stamp(row["known_ns"])
                and s.stamp(row["until_ns"])
                and row["known_ns"] <= header["known_ns"] <= duty.now() < row["until_ns"],
                "SUPPLIER_SOURCE",
            )
            if name == "capacity" and self.archive.progress.reservation is not None:
                retained = (*retained, item)
            raw[name] = row
        if missing:
            return inputs._pending("AWAITING_ORIGINALS", missing)
        roster = candidates(raw["candidates"]["value"])
        values = dict(
            candidates=roster,
            comparison=comparison(raw["comparison"]["value"]),
            calendar=calendar(raw["calendar"]["value"]),
            capacity=capacity(
                raw["capacity"]["value"],
                self.archive,
                roster,
                raw["capacity"]["known_ns"],
                refs["capacity"],
            ),
        )
        rows = {k: s.sealed(dict(raw[k], value=v)) for k, v in values.items()}
        index = dict(
            header,
            schema=inputs.VERSION,
            originals=pin,
            sources={k: v["sha256"] for k, v in rows.items()},
        )
        self._guard(pin)
        order = inputs._assemble(index, values, self.archive, history)
        if self.archive.progress.reservation is not None:
            grant = s.read(self.archive.progress.grant, self.archive.progress.reservation["grant"])
            admission.match(order["body"], grant, q.ctx._at)
        plan = order["body"]["plan"]["body"]
        expiry = min(header["until_ns"], *(v["until_ns"] for v in raw.values()))
        # Validate all role/channel and time bindings before the first publication.
        inputs.api.mandates.challenge(
            order["body"],
            self.archive,
            generation=header["generation"],
            origin=s.dg(index),
            keys=header["keys"],
            known_ns=header["known_ns"],
            until_ns=header["until_ns"],
            inputs_until_ns=expiry,
        )
        for out in (*retained, *rows.values(), s.sealed(index)):
            self._guard(pin)
            check(
                header["known_ns"] <= plan["start_ns"] < expiry
                and header["known_ns"] <= duty.now() < min(expiry, plan["latest_start_ns"] + 1),
                "SUPPLIER_LATE",
            )
            path = self.destination.root / (out["sha256"] + ".json")
            s.publish_v1(path, out["body"])
            check(self.destination(out["sha256"]) == out, "SUPPLIER_READBACK")
        self._guard(pin)
        return s.sealed(
            dict(
                status="SUPPLIED",
                index=s.dg(index),
                request=order["sha256"],
                originals=pin,
                authority="NONE",
            )
        )

    def poll(self, directory, signatures, *, history=None):
        """One external event, from supply through confirmed custody. Never call advance."""
        duty.h.attribution._offline()
        check(
            type(directory) is auth.Directory
            and directory.cycle == self.archive.cycle
            and directory.public != self.archive.progress.public,
            "SUPPLIER_DIRECTORY",
        )

        def veto():
            return self.veto() is not False or directory.veto() is not False

        check(not veto(), "SUPPLIER_VETO")
        verified = replace(directory, veto=veto)
        expected = None
        check(type(signatures) is inputs.Inbox, "SUPPLIER_SIGNATURES")
        for root in (self.destination.root, self.archive.root, self.archive.witness):
            inputs.api.custody.files._separate(signatures.root, root)
        if type(self.originals) is inputs.Inbox:
            inputs.api.custody.files._separate(self.originals.root, signatures.root)
        if self.archive.lookup("commission/mandate") is None:
            check(self.archive.lookup("commission/request") is None, "MANDATE_MISSING")
            packet = replace(self, veto=veto).supply(history=history)
            if packet["body"]["status"] != "SUPPLIED":
                return packet
            expected = packet["body"]["index"]
            if verified.latest(self.archive.cycle) != expected:
                return s.sealed(
                    dict(status="AWAITING_INDEPENDENT_INDEX", authority="NONE", proposal=packet)
                )

        intake = verified.intake(
            self.archive, supplies=self.destination, signatures=signatures, expected_index=expected
        )
        return intake.poll(history=history)
