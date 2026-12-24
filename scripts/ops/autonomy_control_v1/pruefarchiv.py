"""Immutable, portable evidence for an offline review. Never restore into live addresses."""

import argparse
import base64
import json
from pathlib import Path
from types import SimpleNamespace
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from . import (
    auftragspruefung as orders,
    erhebung,
    machbarkeit,
    rollenakte,
    steuerung as ctl,
    trainingsplan,
)
from .entwicklungsakte import check, private

VERSION = "offline.collection.archive.v1"


def _file(files, ref):
    raw = base64.b64decode(files[ref["path"]], validate=True)
    check(ctl.sha(raw) == ref["digest"], "ARCHIVE_FILE")
    value = json.loads(raw, object_pairs_hook=orders.unique)
    encode(value)
    return value


def _journal(state, revision):
    orders = state["orders"]
    check(
        type(state["spent"]) is int
        and state["spent"] >= 0
        and all(digest(v) == k for k, v in orders.items()),
        "ARCHIVE_ACCOUNT",
    )
    key = state["head"]
    visited = set()
    while key is not None:
        check(key in orders and key not in visited, "ARCHIVE_PREDECESSOR")
        visited.add(key)
        key = orders[key]["previous"]
    check(visited == set(orders), "ARCHIVE_HISTORY")
    names = [s for g in state["groups"] for s in g["sessions"]]
    returned = {s for s, r in state["rows"].items() if r["state"] in ("RETURNED", "RECONCILED")}
    current = {
        name for name in returned if orders[state["rows"][name]["order"]]["revision"] == revision
    }
    check(
        len(names) == len(current)
        and set(names) == current
        and all(r["order"] in orders and pin(r["selection"]) for r in state["rows"].values())
        and len(returned)
        <= state["spent"]
        <= sum(r["state"] != "SKIPPED" for r in state["rows"].values()),
        "ARCHIVE_ACCOUNT",
    )


def _check_base(data, revision, trusted, load):
    from .rollendienst import _evidence

    check(
        set(data)
        == {
            "release",
            "plan",
            "sources",
            "journal",
            "at_ns",
            "revision",
            "authority",
            "schema",
            "files",
        }
        and data["schema"] == VERSION
        and data["revision"] == revision
        and data["authority"] == "NONE"
        and stamp(data["at_ns"]),
        "ARCHIVE_HEADER",
    )
    release = data["release"]
    refs = release["collection"]
    check(
        set(refs) == {"roles", "order"}
        and set(release) == {"collection", "paper_only"}
        and release["paper_only"] is True,
        "ARCHIVE_SCOPE",
    )
    at = data["at_ns"]
    plan = data["plan"]
    roster = orders._check_roles(refs["roles"], revision, "COLLECT", digest(plan), None, load, at)
    check(digest(roster) == trusted, "ARCHIVE_REGISTER")
    doc = load(refs["roles"])
    _evidence(
        {k: v["body"]["checks"] for k, v in doc["proofs"].items()}, roster, digest(plan), load, at
    )
    order = load(refs["order"])
    mandate = order["mandate"]
    cfg = _verify(mandate, roster["keys"]["mandate"])
    check(
        _verify(order["review"], roster["keys"]["reviewer"])
        == dict(collection=digest(mandate), roles=trusted)
        and at < cfg["start_ns"],
        "ARCHIVE_COUNTERSIGN",
    )
    erhebung._check_order(cfg, roster, revision, at)
    key = digest(cfg)
    _journal(data["journal"], revision)
    account = erhebung.ledger.account(data["journal"], SimpleNamespace(key=key, cfg=cfg))
    return machbarkeit.require_fit(plan, cfg, account, revision, data["sources"])


def freeze(release, plan, sources, journal, trusted, revision, *, previous=None):
    files = {}

    def capture(ref):
        path = ref["path"]
        blob = base64.b64encode(ctl.private(Path(path))).decode()
        check(files.setdefault(path, blob) == blob, "ARCHIVE_CHANGED")
        return _file(files, ref)

    at = rollenakte.time_ns() if previous is None else previous["body"]["at_ns"]
    data = dict(
        schema=VERSION,
        revision=revision,
        authority="NONE",
        release=release,
        plan=plan,
        sources=sources,
        journal=journal,
        at_ns=at,
        files=files,
    )
    _check_base(data, revision, trusted, capture)
    for name, value in files.items():
        check(ctl.private(Path(name)) == base64.b64decode(value), "ARCHIVE_CHANGED")
    result = sealed(json.loads(encode(data)))
    check(previous is None or encode(previous) == encode(result), "ARCHIVE_CONFLICT")
    return result


def reopen(packet, anchor, revision, trusted):
    """The root digest and public register anchor must be supplied separately."""
    check(pin(anchor) and pin(trusted) and set(packet) == {"body", "sha256"}, "ARCHIVE_PIN")
    data = read(packet, anchor)
    used = set()

    def load(ref):
        used.add(ref["path"])
        return _file(data["files"], ref)

    result = _check_base(data, revision, trusted, load)
    check(used == set(data["files"]), "ARCHIVE_EXTRA")
    return result


def extend(base, anchor, revision, trusted, report, payload, program, rule, comparison):
    bundle = sealed(
        dict(
            schema="offline.learning.archive.v1",
            authority="NONE",
            base=base,
            report=report,
            payload=payload,
            program=program,
            rule=rule,
            comparison=comparison,
        )
    )
    replay(bundle, bundle["sha256"], anchor, revision, trusted)
    return bundle


def replay(bundle, expected, anchor, revision, trusted):
    """Historical reproduction only. Never load a path from the archive or consult a running host."""
    check(set(bundle) == {"body", "sha256"} and pin(expected), "ARCHIVE_PIN")
    data = read(bundle, expected)
    check(
        set(data)
        == {"schema", "authority", "base", "report", "payload", "program", "rule", "comparison"}
        and data["schema"] == "offline.learning.archive.v1"
        and data["authority"] == "NONE",
        "ARCHIVE_HEADER",
    )
    first = reopen(data["base"], anchor, revision, trusted)
    initial = data["base"]["body"]
    payload = data["payload"]
    spec = payload["request"]["body"]
    receipt = payload["basis"]["approval"]["collection"]
    report = data["report"]
    plan = receipt["plan"]
    check(
        plan == initial["plan"]
        and first["order"] == receipt["order"]
        and digest(report) == receipt["inventory"]
        and not report["blocked"]
        and report["cutoff_ns"] == spec["trained_ns"]
        and spec["contract"] == initial["sources"]["contract"]
        and payload["metadata"] == initial["sources"]["metadata"]
        and data["rule"] == initial["sources"]["rule"]
        and report["authority"] == "NONE",
        "ARCHIVE_LINK",
    )
    _journal(report, revision)
    prior = initial["journal"]
    order = receipt["order"]
    check(
        report["orders"] == {**prior["orders"], order: report["orders"][order]}
        and prior["spent"] <= report["spent"] <= report["orders"][order]["max_sessions"]
        and set(prior["revoked"]) <= set(report["revoked"])
        and all(report["rows"].get(k) == v for k, v in prior["rows"].items())
        and all(v["order"] == order or k in prior["rows"] for k, v in report["rows"].items()),
        "ARCHIVE_HISTORY",
    )
    read(payload["request"], digest(spec))
    result = trainingsplan.split(report, plan, receipt["order"], spec["contract"])
    trainingsplan._verify_split(payload, spec, result)
    batches = {b["session"]: b for group in report["training"] for b in group["batches"]}
    check(
        encode(payload["originals"]) == encode([batches[name] for name in result["sessions"]]),
        "ARCHIVE_ORIGINALS",
    )
    candidate = trainingsplan._comparison(payload, data["program"], data["rule"], result)
    check(encode(candidate) == encode(data["comparison"]), "ARCHIVE_COMPARISON")
    return candidate


def restore(packet, expected, anchor, revision, trusted, destination):
    """Reconstruct a single inactive copy, never any embedded file name."""
    if packet["body"]["schema"] == VERSION:
        check(expected == anchor, "ARCHIVE_PIN")
        reopen(packet, anchor, revision, trusted)
    else:
        replay(packet, expected, anchor, revision, trusted)
    out = Path(destination)
    private(out)
    rollenakte.require_nonlive_write_paths_v1(out)
    check(not any(out.is_relative_to(p) for p in (ctl.store, ctl.agents)), "ARCHIVE_LOCATION")
    name = expected + ".archive"
    rollenakte._once(out, name, packet)
    check(ctl.private(out / name) == encode(packet), "ARCHIVE_READBACK")
    return dict(archive=expected, authority="NONE", path=str(out / name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("path", "digest", "base", "revision", "register", "destination"):
        parser.add_argument(name)
    a = parser.parse_args()
    packet = json.loads(ctl.private(Path(a.path)), object_pairs_hook=orders.unique)
    print(encode(restore(packet, a.digest, a.base, a.revision, a.register, a.destination)).decode())


if __name__ == "__main__":
    main()
