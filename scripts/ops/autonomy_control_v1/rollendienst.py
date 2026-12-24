"""Finite offline courier for operator-owned signers. No listeners, launchers or private keys."""

import argparse
import json
import secrets
import socket
import time
from pathlib import Path
from types import SimpleNamespace

from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from . import rollenakte as record, auftragspruefung as orders, erhebung
from .entwicklungsakte import check, private
from . import steuerung as ctl, machbarkeit

LIMIT = 16 * 1024 * 1024


def send(stream, value):
    raw = encode(value)
    check(len(raw) <= LIMIT, "MESSAGE_SIZE")
    stream.settimeout(10)
    stream.sendall(len(raw).to_bytes(4, "big") + raw)


def receive(stream):
    end = time.monotonic() + 10

    def read(n):
        data = bytearray()
        while len(data) < n:
            left = end - time.monotonic()
            check(left > 0, "TIMEOUT")
            stream.settimeout(left)
            chunk = stream.recv(min(65536, n - len(data)))
            check(chunk, "DISCONNECTED")
            data.extend(chunk)
        return bytes(data)

    n = int.from_bytes(read(4), "big")
    check(0 < n <= LIMIT, "MESSAGE_SIZE")
    raw = read(n)
    value = json.loads(raw, object_pairs_hook=orders.unique)
    check(encode(value) == raw, "ENCODING")
    return value


def local(stream):
    check(stream.family == socket.AF_UNIX and stream.type == socket.SOCK_STREAM, "CHANNEL")


def serve_one(stream, role, register, *, expected, approve, sign):
    """External side. expected() re-derives a receipt digest from the role's own materials."""
    local(stream)
    msg = receive(stream)
    packet = msg["packet"]
    task = packet["task"]
    check(
        set(msg) == {"nonce", "packet"}
        and pin(msg["nonce"])
        and packet["authority"] == "NONE"
        and packet["schema"] == "offline.roles.v1"
        and role in orders.NAMES
        and role == task["role"]
        and pin(register)
        and task["register"] == register == digest(packet["register"])
        and task["revision"] == packet["register"]["revision"]
        and task["purpose"] == packet["register"]["purpose"],
        "DESTINATION",
    )
    anchor = digest(packet)
    check(expected() == anchor, "INDEPENDENT_COPY")
    if approve(json.loads(encode(packet))) is not True:
        send(stream, dict(request=digest(msg), reply=None))
        return
    check(expected() == anchor, "STALE")
    reply = sign(json.loads(encode(task["body"])))
    check(
        encode(_verify(reply, packet["register"]["keys"][role])) == encode(task["body"])
        and expected() == anchor,
        "SIGNER",
    )
    send(stream, dict(request=digest(msg), reply=reply))


def channel(stream):
    local(stream)

    def exchange(packet):
        msg = dict(nonce=secrets.token_hex(32), packet=packet)
        send(stream, msg)
        answer = receive(stream)
        check(set(answer) == {"request", "reply"} and answer["request"] == digest(msg), "RESPONSE")
        return answer["reply"]

    return exchange


def evidence(refs, roles, generation):
    """Require the actual protocol under each signed reference, including its observed result."""
    return _evidence(refs, roles, generation, orders.load, record.time_ns())


def _evidence(refs, roles, generation, load, at):
    seen = set()
    materials = {}
    for role, checks in refs.items():
        check(set(checks) == set(orders.CHECKS), "CHECKS")
        materials[role] = {}
        for name, ref in checks.items():
            entry = load(ref)
            protocol = load(entry["protocol"])
            check(
                entry["role"] == role
                and entry["check"] == name
                and entry["passed"] is True
                and entry["key"] == roles["keys"][role]
                and entry["generation"] == generation
                and entry["revision"] == roles["revision"]
                and entry["purpose"] == roles["purpose"]
                and all(
                    protocol[k] == entry[k]
                    for k in ("role", "check", "key", "generation", "revision", "purpose")
                )
                and stamp(protocol["observed_ns"])
                and protocol["observed_ns"] <= at
                and isinstance(protocol["source"], str)
                and protocol["source"].strip()
                and isinstance(protocol["result"], str)
                and protocol["result"].strip()
                and digest(protocol) not in seen,
                "PROTOCOL",
            )
            seen.add(digest(protocol))
            materials[role][name] = dict(entry=entry, protocol=protocol)
    return materials


class Courier(record.Exchange):
    """One bounded exchange per action. Signers never open each other's directories."""

    def __init__(self, folders, register, *, trusted, permitted, peers):
        super().__init__(folders, register, trusted=trusted, permitted=permitted)
        check(set(peers) == orders.NAMES, "PEERS")
        self.peers = peers

    def request(self, role, kind, body):
        task = super().request(role, kind, body)

        def packet():
            self._address(task)
            support = self.material(task)
            return dict(
                schema="offline.roles.v1",
                task=task,
                register=self.roster,
                support=support,
                authority="NONE",
            )

        original = encode(packet())
        # Reuse only a receipt that was issued against these exact supporting originals.
        address = self._address(task)
        record._once(
            address.parent, digest(task) + ".context", dict(packet=digest(json.loads(original)))
        )
        if self.reply(task) is None:
            reply = self.peers[role](json.loads(original))
            check(reply is not None, "REFUSED")
            check(encode(_verify(reply, self.roster["keys"][role])) == encode(body), "REPLY")
            check(encode(packet()) == original, "STALE")
            path = self._address(task)
            record._once(path.parent, path.name, reply)
        check(encode(packet()) == original and self.reply(task) is not None, "STALE")
        return task

    def enroll(self, checks):
        check(set(checks) == orders.NAMES, "EVIDENCE")

        def material(task):
            if task["kind"] == "PROOF":
                role = task["role"]
                return evidence({role: checks[role]}, self.roster, self.gate())
            proofs = {}
            for role, refs in checks.items():
                body = dict(register=self.trusted, role=role, checks=refs)
                request = super(Courier, self).request(role, "PROOF", body)
                proofs[role] = self.reply(request)
            check(all(proofs.values()) and digest(proofs) == task["body"]["proofs"], "REGISTER")
            return dict(proofs=proofs, originals=evidence(checks, self.roster, self.gate()))

        self.material = material
        return self.registration(checks)

    def collect(self, roles, body, plan, sources):
        candidate = SimpleNamespace(cfg=body, key=digest(body))
        self.account = erhebung.ledger.preflight(
            ctl.receiver / "receiver" / "jobs.sqlite", candidate
        )

        self.journal = erhebung.ledger.balance(
            ctl.receiver / "receiver" / "jobs.sqlite", body["revision"]
        )
        check(self.account == erhebung.ledger.account(self.journal, candidate), "STALE")
        self.fit = machbarkeit.require_fit(
            plan, body, self.account, self.roster["revision"], sources
        )

        def material(task):
            check(
                machbarkeit.require_fit(plan, body, self.account, self.roster["revision"], sources)
                == self.fit,
                "STALE",
            )
            check(
                orders.roles(roles, self.roster["revision"], "COLLECT", generation=self.gate())
                == self.roster,
                "ROLES",
            )
            doc = orders.load(roles)
            proofs = {k: v["body"]["checks"] for k, v in doc["proofs"].items()}
            originals = evidence(proofs, self.roster, self.gate())
            account = erhebung.ledger.preflight(
                ctl.receiver / "receiver" / "jobs.sqlite", candidate
            )
            check(account == self.account and record.time_ns() < body["start_ns"], "STALE")
            mandate = None
            if task["kind"] == "COLLECT_REVIEW":
                req = super(Courier, self).request("mandate", "COLLECT", body)
                mandate = self.reply(req)
                check(mandate and digest(mandate) == task["body"]["collection"], "MANDATE")
            return dict(
                roles=doc,
                originals=originals,
                account=account,
                planning=self.fit,
                sources=sources,
                plan=plan,
                order=body,
                mandate=mandate,
            )

        self.material = material
        return self.collection(roles, body)

    def advance(self, current, command=None, *, roles):
        def material(task):
            series = current()
            rows, head, confirmed = series.snapshot()
            body = task["body"]
            check(series.register == self.roster and series.key == body["series"], "SERIES")
            if task["kind"] == "CONFIRM":
                check(not confirmed and body["record"]["sha256"] == head, "COPY")
            else:
                check(confirmed and body["previous"] == head, "HEAD")
            if task["kind"] == "OPEN":
                check("collection" in body["payload"]["basis"]["approval"], "UNBOUND_TRAINING")
                orders.verify_open(series.cfg, body["payload"], self.roster)
            doc = orders.load(roles)
            proofs = {k: v["body"]["checks"] for k, v in doc["proofs"].items()}
            originals = evidence(proofs, self.roster, self.gate())
            return dict(
                manifest=series.cfg,
                head=head,
                confirmed=confirmed,
                rows=rows,
                roles=doc,
                originals=originals,
            )

        self.material = material
        return self.step(current, command=command)


def process(seed, revision, trusted, peers):
    from . import entwicklungsbetrieb

    register = seed["register"]
    check(register["revision"] == revision and digest(register) == trusted, "REVISION")
    output = Path(seed["output"])
    private(output)
    record.require_nonlive_write_paths_v1(output)

    def put(name, data):
        record._once(output, name, data)
        path = output / name
        return dict(path=str(path), digest=ctl.sha(ctl.private(path)))

    def permitted(value):
        return orders.load(seed["permission"]) == dict(
            register=value, authority="NONE", scope="OFFLINE_REVIEW"
        )

    courier = Courier(seed["folders"], register, trusted=trusted, permitted=permitted, peers=peers)
    action = seed["action"]
    if action == "enroll":
        doc = courier.enroll(seed["checks"])
        ref = put("Rollen.json", doc)
        check(
            orders.roles(ref, revision, register["purpose"], generation=courier.gate()) == register,
            "REGISTER",
        )
        return ref
    if action == "collect":
        from . import pruefarchiv

        order = courier.collect(seed["roles"], seed["body"], seed["plan"], seed["sources"])
        release = dict(
            paper_only=True, collection=dict(roles=seed["roles"], order=put("Auftrag.json", order))
        )
        candidate = erhebung.manifest(release, revision, [2])
        result = erhebung.ledger.preflight(ctl.receiver / "receiver" / "jobs.sqlite", candidate)
        check(result == courier.account and record.time_ns() < candidate.cfg["start_ns"], "STALE")
        courier.gate()
        prior = output / "Erhebung.json"
        archive = pruefarchiv.freeze(
            release,
            seed["plan"],
            seed["sources"],
            courier.journal,
            trusted,
            revision,
            previous=record.records.packet(prior) if prior.exists() else None,
        )
        receipt = put("Erhebung.json", archive)
        check(
            pruefarchiv.reopen(orders.load(receipt), archive["sha256"], revision, trusted)["order"]
            == candidate.key,
            "ARCHIVE",
        )
        check(
            erhebung.ledger.preflight(ctl.receiver / "receiver" / "jobs.sqlite", candidate)
            == result
            and record.time_ns() < candidate.cfg["start_ns"],
            "STALE",
        )
        courier.gate()
        return dict(**result, input=put("Pruefeingang.json", release), archive=receipt)
    check(action == "advance" and register["purpose"] == "DEVELOP", "ACTION")

    def current():
        series = entwicklungsbetrieb.approved(seed["release"], revision, [1, 2], registry=output)
        check(series.register == register, "REGISTER")
        return series

    courier.gate()
    result = courier.advance(
        current, seed.get("command"), roles=seed["release"]["development"]["roles"]
    )
    courier.gate()
    rows, head, confirmed = current().snapshot()
    return dict(
        head=head, confirmed=confirmed, steps=list(rows), wait=result.get("wait"), authority="NONE"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("digest")
    parser.add_argument("trusted")
    for role in sorted(orders.NAMES):
        parser.add_argument("--" + role, type=int, required=True)
    args = parser.parse_args()
    check(not ctl.command("git", "status", "--porcelain"), "CHECKOUT")
    revision = ctl.command("git", "rev-parse", "HEAD")
    fds = {r: getattr(args, r) for r in orders.NAMES}
    check(min(fds.values()) >= 3 and len(set(fds.values())) == 3, "CHANNEL")
    sockets = {r: socket.socket(fileno=fd) for r, fd in fds.items()}
    try:
        seed = orders.load(dict(path=args.input, digest=args.digest))
        result = process(seed, revision, args.trusted, {r: channel(s) for r, s in sockets.items()})
        print(encode(result).decode())
    finally:
        for stream in sockets.values():
            stream.close()


if __name__ == "__main__":
    main()
