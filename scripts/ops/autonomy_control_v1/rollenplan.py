"""Public role assignments and independently signed rehearsal receipts. No permits."""

from pathlib import Path

from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp
from src.experiments.double_play_study_trust_v1 import ROLE
from src.ops.filegate_recovery_authority_v1 import _verify
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import (
    double_play_study_market_v2 as market,
    double_play_study_sources_v1 as sources,
    double_play_study_supplier_v1 as supplier,
)
from . import gegenstelle, rollen, steuerung as ctl

NAMES = set(ROLE.values()) | {"supplier"} | supplier.PARTNERS
CHECKS = ("read_original", "foreign_write_denied", "withdraw", "renew", "restart", "stale_denied")


def responsibilities():
    return {
        role: dict(
            process=role in rollen.ROLES,
            groups=sorted(k for k, v in ROLE.items() if v == role),
            parts=sorted(
                f"{phase}/{name}"
                for phase, entries in rollen.FACTS.items()
                for name, owner in entries.items()
                if owner == role
            ),
            checks=list(CHECKS),
            channel="LOCAL_STREAM" if role in rollen.ROLES else "EXTERNAL",
        )
        for role in sorted(NAMES)
    }


def assignments(directory, spec):
    require(spec["schema"] == supplier.VERSION, "STUDY_PARTNERS")
    keys = dict(directory.keys, supplier=spec["source_key"], **supplier.partners(directory, spec))
    require(
        set(keys) == NAMES
        and all(map(pin, keys.values()))
        and len(set(keys.values())) == len(NAMES)
        and set(spec["methods"]) == {"phase", "stationarity_basis", "dependence_basis", "finality"}
        and all(map(pin, spec["methods"].values()))
        and stamp(spec["uncertainty_ns"]),
        "STUDY_ROLE_ASSIGNMENTS",
    )
    return keys


def requests(directory, spec, scope, roster):
    """The owner pins the roster separately. References identify evidence, never secrets."""
    keys = assignments(directory, spec)
    require(pin(scope) and set(roster) == NAMES, "STUDY_ROSTER")
    roles = responsibilities()
    for entry in roster.values():
        require(
            set(entry) == {"operator", "principal", "service", "revocation", "home"}
            and all(map(pin, entry.values())),
            "STUDY_ROLE_ADDRESS",
        )
    for field in ("principal", "home"):
        require(len({v[field] for v in roster.values()}) == len(roster), "STUDY_ROLE_SEPARATION")
    return {
        role: dict(
            schema="study.rehearsal.v1",
            scope=scope,
            trust=directory.identity,
            roster=digest(roster),
            role=role,
            public=keys[role],
            duties=roles[role],
            measurement=digest(spec),
            authority="NONE",
        )
        for role in sorted(NAMES)
    }


def verify(requests_by_role, folder, now):
    """Reopen each original, including the independent evidence behind each digest."""
    require(set(requests_by_role) == NAMES and stamp(now), "STUDY_REHEARSAL")
    proofs = {}
    results = {}
    for role, request in requests_by_role.items():
        path = Path(folder) / role / "receipt.json"
        packet = market.decode(sources.raw(path))
        body = _verify(packet, request["public"])
        require(
            set(body) == {"request", "at_ns", "expires_ns", "checks", "authority"}
            and body["authority"] == "NONE"
            and body["request"] == digest(request)
            and stamp(body["at_ns"])
            and stamp(body["expires_ns"])
            and body["at_ns"] <= now < body["expires_ns"]
            and set(body["checks"]) == set(CHECKS),
            "STUDY_REHEARSAL_RECEIPT",
        )
        stamps = {}
        for name, ref in body["checks"].items():
            require(pin(ref) and ref not in proofs, "STUDY_REHEARSAL_REUSE")
            event = market.decode(sources.raw(path.with_name(name + ".json")))
            require(
                digest(event) == ref
                and set(event) == {"request", "check", "at_ns", "result", "source"}
                and event["request"] == body["request"]
                and event["check"] == name
                and stamp(event["at_ns"])
                and event["at_ns"] <= body["at_ns"]
                and event["result"] == "PASS"
                and pin(event["source"]),
                "STUDY_REHEARSAL_EVENT",
            )
            stamps[name] = event["at_ns"]
            raw = sources.raw(path.with_name(name + ".evidence"))
            require(
                raw and ctl.sha(raw) == event["source"] and event["source"] not in proofs,
                "STUDY_REHEARSAL_SOURCE",
            )
            proofs[ref] = proofs[event["source"]] = role
        require(
            stamps["withdraw"] < stamps["renew"] < stamps["restart"] < stamps["stale_denied"],
            "STUDY_REHEARSAL_ORDER",
        )
        results[role] = dict(receipt=digest(body), expires_ns=body["expires_ns"])
    return results


def peers(campaign, expires_ns):
    """New first-study bindings only. A successor needs previous digests and fresh grants."""
    return {role: gegenstelle.binding(campaign, role, expires_ns) for role in sorted(rollen.ROLES)}
