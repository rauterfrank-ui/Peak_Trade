"""Offline development intake. No key generation, signing, installation or activation."""

import argparse
import json
from pathlib import Path
from time import time_ns

from scripts.ops.scheduled_test_slots_v1.journal import DURATION
from src.experiments.double_play_comparison_lock_v1 import digest, encode, sealed, stamp, pin
from src.ops.filegate_recovery_authority_v1 import _verify
from . import entwicklung as dev, steuerung as ctl, trainingsoriginale as originals
from .entwicklungsakte import Series, check
from .rollenplan import CHECKS

NAMES = {"mandate", "producer", "reviewer"}


def unique(items):
    result = dict(items)
    check(len(result) == len(items), "DUPLICATE_FIELD")
    return result


def load(ref):
    raw = ctl.private(Path(ref["path"]))
    check(ctl.sha(raw) == ref["digest"], "INPUT_CHANGED")
    body = json.loads(raw, object_pairs_hook=unique)
    encode(body)
    return body


def roles(ref, revision, purpose, *, generation=None, withdrawn=None):
    """The operator pins this register separately. Removing its active receipt withdraws it."""
    return _check_roles(ref, revision, purpose, generation, withdrawn, load, time_ns())


def _check_roles(ref, revision, purpose, generation, withdrawn, load, at):
    doc = load(ref)
    r = doc["register"]
    keys = r["keys"]
    check(
        set(r) == {"purpose", "revision", "keys", "custodians", "active", "start_ns", "expires_ns"}
        and r["revision"] == revision
        and r["purpose"] == purpose
        and purpose in ("COLLECT", "DEVELOP")
        and set(keys) == set(r["custodians"]) == set(doc["proofs"]) == NAMES
        and all(pin(v) for v in keys.values())
        and len(set(keys.values())) == 3
        and all(isinstance(v, str) and v.strip() for v in r["custodians"].values())
        and len({v.strip().casefold() for v in r["custodians"].values()}) == 3
        and stamp(r["start_ns"])
        and stamp(r["expires_ns"])
        and r["start_ns"] <= at < r["expires_ns"],
        "ROLES",
    )
    try:
        active = load(r["active"])
        check(
            set(active) == {"status", "generation"}
            and active["status"] == "ACTIVE"
            and pin(active["generation"])
            and (generation is None or generation == active["generation"]),
            "WITHDRAWN",
        )
    except (OSError, ValueError, TypeError, KeyError):
        if withdrawn is not None:
            withdrawn()
        raise
    evidence = set()
    for name, key in keys.items():
        b = _verify(doc["proofs"][name], key)
        check(
            set(b) == {"register", "role", "checks"}
            and b["register"] == digest(r)
            and b["role"] == name
            and set(b["checks"]) == set(CHECKS),
            "ROLE_PROOF",
        )
        for task, proof in b["checks"].items():
            record = load(proof)
            check(
                record["role"] == name
                and record["check"] == task
                and record["passed"] is True
                and record["key"] == key
                and record["generation"] == active["generation"]
                and record["revision"] == revision
                and record["purpose"] == purpose
                and proof["digest"] not in evidence,
                "EVIDENCE",
            )
            if "protocol" in record:
                load(record["protocol"])
            evidence.add(proof["digest"])
    check(
        _verify(doc["review"], keys["reviewer"])
        == dict(register=digest(r), proofs=digest(doc["proofs"])),
        "COUNTERSIGN",
    )
    try:
        check(load(r["active"]) == active, "WITHDRAWN")
    except (OSError, ValueError, TypeError, KeyError):
        if withdrawn is not None:
            withdrawn()
        raise
    check(load(ref) == doc, "WITHDRAWN")
    return r


def assignment(seed, revision):
    meta = seed["metadata"]
    terms = seed["terms"]
    judgment = seed["judgment"]
    claim = judgment["claim"]
    model = seed["model"]
    approval = seed["approval"]
    check(
        isinstance(model, dict)
        and all(model.get(k) for k in ("method", "version", "source"))
        and pin(model["source"])
        and stamp(model["known_ns"])
        and model["known_ns"] <= seed["trained_ns"]
        and approval["question"] == claim["question"]
        and approval["revision"] == revision
        and approval["purpose"] == "DEVELOP"
        and approval["authority"] == "NONE"
        and approval["instrument"] == meta["symbol"]
        and approval["model"] == digest(model),
        "MODEL_APPROVAL",
    )
    lock = dev.study.lock
    arms = {}
    for role in lock.ROLES:
        a = seed["arms"][role]
        params = a["parameters"]
        policy = lock.policy_bytes(role)
        check(
            a["experiment_id"] == claim[role]
            and params["question"] == claim["question"]
            and encode(params["policy"]) == policy,
            "ARM",
        )
        arms[role] = dict(experiment=claim[role], parameters=digest(params), sha256=ctl.sha(policy))
    common = dict(
        instrument=meta["symbol"],
        spec=digest(meta),
        currency=meta["quote_currency"],
        profile=digest(terms["profile"]),
    )
    pair = dict(
        source17=digest(judgment),
        question=claim["question"],
        revision=revision,
        engine=lock.engine(),
        arms=arms,
        compatibility=dict(
            **common, costs=digest(terms["costs"]), version=seed["version"], horizon_seconds=60
        ),
    )
    contract = dict(**common, **terms["costs"], **seed["policies"])
    return dict(
        pair=pair,
        contract=contract,
        terms=terms,
        model=digest(seed["model"]),
        approval=digest(seed["approval"]),
        trained_ns=seed["trained_ns"],
        registered_ns=seed["registered_ns"],
        windows=seed["windows"],
    )


def verify_open(cfg, p, register):
    check(
        cfg["identity"] == digest(dict(roles=digest(register), payload=digest(p)))
        and cfg["keys"] == register["keys"]
        and cfg["expires_ns"] <= register["expires_ns"],
        "IDENTITY",
    )
    spec = p["request"]["body"]
    basis = dict(
        **p["basis"],
        metadata=p["metadata"],
        judgment=p["judgment"],
        **{k: spec[k] for k in ("terms", "trained_ns", "registered_ns", "windows")},
    )
    check(encode(assignment(basis, cfg["revision"])) == encode(spec), "ASSIGNMENT")
    for window in spec["windows"].values():
        check(
            window["end_ns"] - window["start_ns"] > DURATION * dev.NS + cfg["reserve_ns"],
            "DURATION",
        )
    check(spec["trained_ns"] <= p["train"]["end_ns"] <= spec["registered_ns"], "CUTOFF")
    batches, report = originals.collect(
        [b["session"] for b in p["originals"]],
        cfg["revision"],
        cfg["canonical"],
        p["metadata"],
        spec["trained_ns"],
    )
    check(encode(batches) == encode(p["originals"]), "ORIGINALS")
    if "collection" in basis["approval"]:
        from . import trainingsplan

        trainingsplan.verify(p, spec)
    result = dev.begin(cfg, p)
    return dict(training=result["training"], runs=result["runs"], sessions=report)


def prepare(seed, revision):
    register = roles(seed["roles"], revision, "DEVELOP")
    if "collection_plan" in seed:
        from . import trainingsplan, erhebung

        plan = seed["collection_plan"]
        check("collection" not in seed["approval"] and plan["revision"] == revision, "PLAN")
        inventory = erhebung.report(revision, seed["trained_ns"])
        split = trainingsplan.split(
            inventory, plan, seed["collection_order"], assignment(seed, revision)["contract"]
        )
        check(seed.get("sessions", split["sessions"]) == split["sessions"], "COLLECTION_SPLIT")
        receipt = dict(
            plan=plan,
            order=split["order"],
            inventory=split["inventory"],
            models=split["learning"]["models"]["sha256"],
        )
        seed = dict(
            seed, sessions=split["sessions"], approval=dict(seed["approval"], collection=receipt)
        )
    spec = assignment(seed, revision)
    batches, report = originals.collect(
        seed["sessions"], revision, seed["canonical"], seed["metadata"], spec["trained_ns"]
    )
    train = dict(seed["train"], groups=[b["group"] for b in batches])
    groups = seed["groups"].copy()
    for b in batches:
        check(b["group"] not in groups, "REUSE")
        groups[b["group"]] = [digest({k: v for k, v in b.items() if k != "group"})]
    payload = dict(
        request=sealed(spec),
        basis={k: seed[k] for k in ("model", "approval", "policies", "arms", "version")},
        groups=groups,
        originals=batches,
        train=train,
        **{k: seed[k] for k in ("judgment", "trace", "embargo_ns", "validation", "metadata")},
    )
    cfg = dict(
        revision=revision,
        authority="NONE",
        identity=digest(dict(roles=digest(register), payload=digest(payload))),
        keys=register["keys"],
        request=digest(spec),
        groups=digest(groups),
        **{k: seed[k] for k in ("control", "records", "canonical", "expires_ns", "reserve_ns")},
    )
    series = Series(cfg, revision)
    check(series.snapshot() == ({}, series.key, True), "STARTED")
    audit = verify_open(cfg, payload, register)
    check(
        encode(report) == encode(audit["sessions"])
        and roles(seed["roles"], revision, "DEVELOP") == register,
        "CHANGED",
    )
    now = time_ns()
    check(
        spec["registered_ns"] < now < seed["open_expires_ns"] <= spec["windows"]["1"]["start_ns"],
        "OPEN_CLOCK",
    )
    command = dict(
        series=series.key,
        previous=series.key,
        action="OPEN",
        issued_ns=now,
        expires_ns=seed["open_expires_ns"],
        payload=payload,
    )
    return sealed(dict(manifest=cfg, command=command, audit=audit, authority="NONE"))


def verify_command(series, event):
    b = series.verify(event, "OPEN", series.key, time_ns())
    check(
        series.register["start_ns"] <= b["issued_ns"]
        and b["payload"]["request"]["body"]["registered_ns"] < b["issued_ns"]
        and b["expires_ns"] <= b["payload"]["request"]["body"]["windows"]["1"]["start_ns"],
        "OPEN_CLOCK",
    )
    report = verify_open(series.cfg, b["payload"], series.register)
    series.verify(event, "OPEN", series.key, time_ns())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation", choices=["prepare", "verify", "collect", "export", "comparison"]
    )
    parser.add_argument("path", type=Path)
    parser.add_argument("digest")
    args = parser.parse_args()
    rev = ctl.command("git", "rev-parse", "HEAD")
    check(not ctl.command("git", "status", "--porcelain"), "CHECKOUT")
    ref = dict(path=str(args.path), digest=args.digest)
    seed = load(ref)
    if args.operation == "prepare":
        result = prepare(seed, rev)
    elif args.operation == "comparison":
        from . import trainingsplan
        from .entwicklungsbetrieb import approved

        series = approved(seed["release"], rev, [1, 2], registry=ctl.directory, observe=False)
        audit = series.audit()
        rows, head, confirmed = series.snapshot()
        check(head == audit["head"] and confirmed, "CHAIN")
        p = rows["OPEN"]["event"]["body"]["payload"]
        program = load(seed["program"])
        export = audit["program"]
        check(
            all(
                encode(program[k]) == encode(export[k])
                for k in ("development", "train", "validation", "rule")
            )
            and encode(program["originals"]["paper"]) == encode(export["originals"]["paper"]),
            "EXPORT",
        )
        rule = load(seed["rule"])
        result = trainingsplan.comparison(p, program, rule)
        if "planning" in p["basis"]["approval"]["collection"]["plan"]:
            from . import pruefarchiv, erhebung

            source = seed["archive"]
            report = erhebung.report(rev, p["request"]["body"]["trained_ns"])
            result = pruefarchiv.extend(
                load(source["file"]),
                source["anchor"],
                rev,
                source["register"],
                report,
                p,
                program,
                rule,
                result,
            )
        check(
            approved(seed["release"], rev, [1, 2], registry=ctl.directory, observe=False).audit()
            == audit,
            "CHANGED",
        )
    elif args.operation == "export":
        batches, report = originals.collect(
            seed["sessions"], rev, seed["canonical"], seed["metadata"], seed["trained_ns"]
        )
        result = sealed(dict(originals=batches, sessions=report, authority="NONE"))
    elif args.operation == "collect":
        from .erhebung import manifest

        result = dict(collection=manifest(seed, rev, [2]).key, authority="NONE")
    else:
        from .entwicklungsbetrieb import approved

        series = approved(seed["release"], rev, [1, 2], registry=ctl.directory, observe=False)
        check(series.snapshot() == ({}, series.key, True), "STARTED")
        result = dict(
            series=series.key, audit=verify_command(series, load(seed["event"])), authority="NONE"
        )
        check(
            approved(seed["release"], rev, [1, 2], registry=ctl.directory, observe=False).key
            == series.key,
            "CHANGED",
        )
    check(load(ref) == seed, "CHANGED")
    print(encode(result).decode())


if __name__ == "__main__":
    main()
