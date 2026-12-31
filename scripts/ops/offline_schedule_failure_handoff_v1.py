"""Externally pinned, append-only handoff between independent offline 08c studies."""

from dataclasses import dataclass
import os
from pathlib import Path

from scripts.ops import offline_schedule_storage_v1 as storage
from scripts.ops.offline_schedule_failure_custody_v1 import FailureCustody

s, check = storage.s, storage.check
VERSION = "s4.schedule.failure.handoff.v1"


@dataclass(frozen=True)
class History:
    """One stable private directory and independent write-once keeper per lineage."""

    root: Path
    lineage: str
    keeper: object

    def _identity(self):
        storage.signals._layout(self.root)
        check(s.pin(self.lineage), "HANDOFF_LINE")
        return storage._identity(str(self.root))

    def _address(self, name):
        return f"{VERSION}/{self.lineage}/{name}"

    def _load(self, name, *, pending=False, pins=None):
        path = self.root / name
        pin = self.keeper.lookup(self._address(name)) if pins is None else pins.get(name)
        if not os.path.lexists(path):
            check(pin is None, "HANDOFF_LOST")
            return None
        check(
            path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "HANDOFF_FILE"
        )
        data = s.read_v1(path)
        # Only the very same operation may finish an interrupted keeper write.
        check((pending and pin is None) or pin == s.dg(data), "HANDOFF_PIN")
        return data

    def _put(self, name, data, guard):
        guard()
        s.publish_v1(self.root / name, data)
        guard()
        key = self._address(name)
        if self.keeper.lookup(key) is None:
            self.keeper.keep(key, s.dg(data))
        guard()
        check(self._load(name) == data, "HANDOFF_READBACK")

    def snapshot(self, roots, cutoff, *, resume=None, initial=None):
        """Read a contiguous confirmed prefix. No discovery from the archive directory."""
        identity = self._identity()
        if initial is not None:
            check(type(initial) is list and initial, "HANDOFF_INITIAL")
            initial = list({s.dg(ref): ref for ref in initial}.values())
        custody = pins = None
        if isinstance(self.keeper, FailureCustody):
            custody, pins = self.keeper.binding(identity, self.lineage, roots, initial)
        location = s._identity(self.root)
        for root in roots:
            other = s._identity(Path(root))
            check(
                not location.is_relative_to(other) and not other.is_relative_to(location),
                "HANDOFF_OVERLAP",
            )
        files = {path.name for path in self.root.iterdir()}
        sources = {}
        parent = None
        index = 0
        while True:
            marker = dict(
                schema=VERSION,
                authority="NONE",
                lineage=self.lineage,
                location=identity,
                index=index,
                parent=parent,
            )
            if custody is not None:
                marker["custody"] = custody
            claim, receipt = f"{index}.claim", f"{index}.receipt"
            request = self._load(claim, pending=resume is not None, pins=pins)
            files.discard(claim)
            if request is None:
                check(not files and self._load(receipt, pins=pins) is None, "HANDOFF_CHAIN")
                check(index == 0 or initial is None, "HANDOFF_REPLACE")
                return marker, list(sources.values()) or initial
            check(request["marker"] == marker and s.pin(request["operation"]), "HANDOFF_CHAIN")
            if index == 0:
                for ref in request["initial"] or []:
                    sources[s.dg(ref)] = ref
            if resume is not None and request["operation"] == resume:
                check(files <= {receipt}, "HANDOFF_STALE")
                if self.keeper.lookup(self._address(claim)) is None:
                    check(request["initial"] == initial, "HANDOFF_UNCONFIRMED")
                check(initial is None or initial == request["initial"], "HANDOFF_REPLACE")
                return marker, list(sources.values()) or None
            check(self._load(claim, pins=pins) == request, "HANDOFF_PENDING")
            result = self._load(receipt, pins=pins)
            files.discard(receipt)
            check(
                result is not None
                and result["claim"] == s.dg(request)
                and result["authority"] == "NONE"
                and result["status"] in ("BLOCKED", "PROPOSAL_ONLY"),
                "HANDOFF_PENDING",
            )
            check(s.stamp(result["known_ns"]) and result["known_ns"] <= cutoff, "HANDOFF_FUTURE")
            for ref in result["sources"]:
                sources[s.dg(ref)] = ref
            parent = s.dg(result)
            index += 1

    def _begin(self, marker, operation, sources, guard, *, restarting, roots):
        check(
            marker["location"] == self._identity()
            and marker["lineage"] == self.lineage
            and s.pin(operation),
            "HANDOFF_OWNER",
        )
        key = marker["index"]
        claim = dict(marker=marker, operation=operation, initial=sources if key == 0 else None)
        if "custody" in marker:
            claim["archives"] = [str(root) for root in roots]
        name = f"{key}.claim"
        prior = self._load(name, pending=True)
        check((not restarting and prior is None) or prior == claim, "HANDOFF_CLAIM")
        if restarting:
            check(self._load(name) == claim, "HANDOFF_CLAIM")
        done = self._load(f"{key}.receipt", pending=True)
        check(done is None or (restarting and done["claim"] == s.dg(claim)), "HANDOFF_REPLAY")
        self._put(name, claim, guard)
        return s.dg(claim)

    def _finish(self, marker, claim, states, guard, clock, parse_time):
        """Publish only after cold replay and the caller's final checkpoint."""
        guard()
        check(marker["location"] == self._identity(), "HANDOFF_OWNER")
        key = marker["index"]
        check(s.dg(self._load(f"{key}.claim")) == claim, "HANDOFF_CLAIM")
        status = states[-1]["status"]
        if status not in ("BLOCKED", "PROPOSAL_ONLY"):
            return
        name = f"{key}.receipt"
        prior = self._load(name, pending=True)
        data = terminal(claim, states, clock, parse_time, custody="custody" in marker)
        check(prior is None or prior == data, "HANDOFF_CONFLICT")
        self._put(name, data, guard)


def terminal(claim, states, clock, parse_time, *, custody):
    """One deterministic definition for the submitter and the independent archive reader."""
    status = states[-1]["status"]
    check(status in ("BLOCKED", "PROPOSAL_ONLY"), "HANDOFF_TERMINAL")
    check(all(day["status"] == "PROPOSAL_ONLY" for day in states[:-1]), "HANDOFF_ORDER")
    refs = []
    for state in states:
        # An unaffected study adds no dependency on another copy of its inputs.
        if any("partial" in r for r in state["failures"]) or (state["result"] or {}).get(
            "followup", {}
        ).get("answered"):
            [ref] = state["failure_memory"]
            check(ref["head"] == state["head"], "HANDOFF_ARCHIVE")
            refs.append(ref)
    # Derive the same knowledge time even if custody failed after the local write.
    # Never adopt a timestamp from an unconfirmed file or a later restart.
    known = max(
        parse_time(day["result"]["preparation"]["calibration"]["known"])
        if day["result"]
        else day["failures"][-1]["finished_ns"]
        for day in states
    )
    check(s.stamp(known) and known <= clock(), "HANDOFF_FUTURE")
    data = dict(
        claim=claim,
        authority="NONE",
        status=status,
        known_ns=known,
        heads=[day["head"] for day in states],
        sources=refs,
    )
    if custody:
        data["failure_pins"] = [[s.dg(row) for row in day["failures"]] for day in states]
    return data
