"""One role, one pinned local decision and one request. No listener or private key store."""

import argparse
import os
import socket
from pathlib import Path
from types import SimpleNamespace
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp, sealed
from src.ops.filegate_recovery_authority_v1 import _verify
from . import rollendienst as wire, rollenakte, auftragspruefung as orders, steuerung as ctl
from . import erhebung, machbarkeit, pruefarchiv
from .entwicklungsakte import check, private, packet, FLOW, ROLES, Series


def _development(local, role, kind, roster, now):
    manifest = local["manifest"]
    rows = local["rows"]
    check(
        roster["purpose"] == "DEVELOP"
        and manifest["keys"] == roster["keys"]
        and manifest["revision"] == roster["revision"]
        and manifest["authority"] == "NONE"
        and now < manifest["expires_ns"] <= roster["expires_ns"]
        and set(rows) == set(FLOW[: len(rows)]),
        "DEVELOPMENT",
    )
    copies = local["confirmations"]
    confirmed = len(rows) - int(kind == "CONFIRM")
    check(confirmed >= 0 and set(copies) == set(FLOW[:confirmed]), "CONFIRMATIONS")
    key = digest(manifest)
    prior = key
    at = 0
    for index, action in enumerate(FLOW[: len(rows)]):
        row = rows[action]
        command = Series.verify(
            SimpleNamespace(key=key, cfg=manifest, keys=roster["keys"]),
            row["event"],
            action,
            prior,
            row["accepted_ns"],
        )
        check(at <= command["issued_ns"] <= row["accepted_ns"] <= now, "CLOCK")
        if index < confirmed:
            ack = _verify(copies[action], roster["keys"]["reviewer"])
            check(
                encode(ack) == encode(dict(series=key, index=index, record=sealed(row))),
                "CONFIRMATIONS",
            )
        at = row["accepted_ns"]
        prior = digest(row)
    if kind == "CONFIRM":
        check(role == "reviewer" and rows, "REVIEW")
        index = len(rows) - 1
        body = dict(series=key, index=index, record=sealed(rows[FLOW[index]]))
    else:
        body = local["command"]
        check(
            len(rows) < len(FLOW)
            and kind == FLOW[len(rows)]
            and ROLES.get(kind) == role
            and set(body) == {"series", "previous", "action", "issued_ns", "expires_ns", "payload"}
            and body["series"] == key
            and body["previous"] == prior
            and body["action"] == kind
            and stamp(body["issued_ns"])
            and stamp(body["expires_ns"])
            and at <= body["issued_ns"] <= now < body["expires_ns"] <= manifest["expires_ns"],
            "COMMAND",
        )
    if rows or kind == "OPEN":
        payload = rows["OPEN"]["event"]["body"]["payload"] if rows else body["payload"]
        check(
            "collection" in payload["basis"]["approval"]
            and manifest["identity"] == digest(dict(roles=digest(roster), payload=digest(payload))),
            "OPEN",
        )
    return body, dict(manifest=manifest, rows=rows, head=prior, confirmed=kind != "CONFIRM")


def expected(local, role, trusted, now):
    """Derive the complete request from the office's own copies, never from wire input."""
    roster = local["register"]
    kind = local["kind"]
    check(
        role in orders.NAMES
        and role == local["role"]
        and pin(trusted)
        and digest(roster) == trusted
        and roster["purpose"] in ("COLLECT", "DEVELOP")
        and set(roster["custodians"]) == orders.NAMES
        and all(isinstance(v, str) and v.strip() for v in roster["custodians"].values())
        and len({v.strip().casefold() for v in roster["custodians"].values()}) == 3
        and set(roster["keys"]) == orders.NAMES
        and len(set(roster["keys"].values())) == 3
        and all(pin(v) for v in roster["keys"].values())
        and roster["start_ns"] <= now < roster["expires_ns"]
        and local["authority"] == "NONE",
        "OFFICE",
    )

    def load(ref):
        return pruefarchiv._file(local["files"], ref)

    active = load(roster["active"])
    generation = active["generation"]
    check(pin(generation) and active == dict(status="ACTIVE", generation=generation), "STATUS")

    def evidence(refs):
        return wire._evidence(refs, roster, generation, load, now)

    if kind == "PROOF":
        refs = local["checks"]
        body = dict(register=trusted, role=role, checks=refs)
        support = evidence({role: refs})
    elif kind == "REGISTER":
        proofs = local["proofs"]
        check(role == "reviewer" and set(proofs) == orders.NAMES, "REGISTER")
        refs = {}
        for name, value in proofs.items():
            signed = _verify(value, roster["keys"][name])
            check(signed == dict(register=trusted, role=name, checks=signed["checks"]), "PROOF")
            refs[name] = signed["checks"]
        body = dict(register=trusted, proofs=digest(proofs))
        support = dict(proofs=proofs, originals=evidence(refs))
    else:
        ref = local["roles"]
        check(
            orders._check_roles(
                ref, roster["revision"], roster["purpose"], generation, None, load, now
            )
            == roster,
            "ROLES",
        )
        doc = load(ref)
        originals = evidence({k: v["body"]["checks"] for k, v in doc["proofs"].items()})
        if kind in ("COLLECT", "COLLECT_REVIEW"):
            cfg = local["order"]
            revision = roster["revision"]
            check(
                roster["purpose"] == "COLLECT"
                and now < cfg["start_ns"]
                and cfg["generation"] == generation,
                "STALE",
            )
            erhebung._check_order(cfg, roster, revision, now)
            account = erhebung.ledger.account(
                local["journal"], SimpleNamespace(key=digest(cfg), cfg=cfg)
            )
            plan, sources = local["plan"], local["sources"]
            fit = machbarkeit.require_fit(plan, cfg, account, revision, sources)
            mandate = None
            if kind == "COLLECT":
                check(role == "mandate", "ROLE")
                body = cfg
            else:
                mandate = local["mandate"]
                check(
                    role == "reviewer"
                    and encode(_verify(mandate, roster["keys"]["mandate"])) == encode(cfg),
                    "MANDATE",
                )
                body = dict(collection=digest(mandate), roles=trusted)
            support = dict(
                order=cfg,
                mandate=mandate,
                account=account,
                planning=fit,
                plan=plan,
                sources=sources,
            )
        else:
            body, support = _development(local, role, kind, roster, now)
        support.update(roles=doc, originals=originals)
    task = dict(
        role=role,
        register=trusted,
        purpose=roster["purpose"],
        revision=roster["revision"],
        kind=kind,
        generation=generation,
        body=body,
    )
    return dict(
        schema="offline.roles.v1", task=task, register=roster, support=support, authority="NONE"
    )


def serve(stream, role, trusted, decision, home, sign):
    """A local operator pins the decision file separately. Loss of the local status retires it."""
    home = Path(home)
    private(home)
    rollenakte.require_nonlive_write_paths_v1(home)
    check(not any(home.is_relative_to(p) for p in (ctl.store, ctl.agents)), "OFFICE_ROOT")
    initial = orders.load(decision)
    check(
        initial["role"] == role
        and initial["register"] == trusted
        and initial["authority"] == "NONE"
        and type(initial["approve"]) is bool
        and stamp(initial["expires_ns"]),
        "DECISION",
    )
    local = orders.load(initial["materials"])
    ref = local["register"]["active"]
    retired = digest([role, ref["digest"]]) + ".withdrawn"

    def current():
        now = rollenakte.time_ns()
        check(
            not os.path.lexists(home / retired)
            and now < initial["expires_ns"]
            and orders.load(decision) == initial
            and orders.load(initial["materials"]) == local,
            "INACTIVE",
        )
        try:
            check(
                initial["status"]["digest"] == ref["digest"]
                and orders.load(initial["status"]) == pruefarchiv._file(local["files"], ref),
                "STATUS",
            )
        except (ValueError, KeyError, OSError, TypeError):
            rollenakte._once(home, retired, dict(status="WITHDRAWN", role=role))
            raise
        return digest(expected(local, role, trusted, now))

    anchor = current()
    name = anchor + ".decision"

    def approve(_):
        check(current() == anchor, "CHANGED")
        rollenakte._once(
            home, name, dict(packet=anchor, decision=decision["digest"], approve=initial["approve"])
        )
        return initial["approve"]

    def issue(body):
        path = home / (anchor + ".signature")
        check(current() == anchor, "CHANGED")
        if not os.path.lexists(path):
            reference = encode(body)
            response = sign(body)
            check(
                encode(_verify(response, local["register"]["keys"][role])) == reference
                and current() == anchor,
                "SIGNER",
            )
            rollenakte._once(home, path.name, response)
        signed = packet(path)
        check(encode(_verify(signed, local["register"]["keys"][role])) == encode(body), "REPLAY")
        return signed

    wire.serve_one(stream, role, trusted, expected=current, approve=approve, sign=issue)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=sorted(orders.NAMES))
    for arg in ("register", "decision", "digest", "home"):
        parser.add_argument(arg)
    parser.add_argument("--next", action="append", nargs=2, metavar=("PATH", "DIGEST"), default=[])
    parser.add_argument("--courier", type=int, required=True)
    parser.add_argument("--signer", type=int, required=True)
    args = parser.parse_args()
    check(min(args.courier, args.signer) >= 3 and args.courier != args.signer, "CHANNEL")
    with socket.socket(fileno=args.courier) as stream, socket.socket(fileno=args.signer) as peer:
        sign = wire.channel(peer)
        for path, anchor in [(args.decision, args.digest), *args.next]:
            decision = dict(path=path, digest=anchor)
            serve(stream, args.role, args.register, decision, args.home, sign)
            if not orders.load(decision)["approve"]:
                break


if __name__ == "__main__":
    main()
