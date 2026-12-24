"""Finite role handoffs. No private key store, scheduler, permit or host selection."""

import json
import os
from pathlib import Path
from time import time_ns

from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from . import auftragspruefung as orders, entwicklungsakte as records
from .entwicklungsakte import FLOW, ROLES, check


def _once(folder, name, value):
    """Crash after link is an idempotent retry, never a replacement."""
    try:
        records.write(folder, name, value)
    except FileExistsError:
        pass
    check(encode(records.packet(folder / name)) == encode(value), "CONFLICT")


def admitted(ref, revision, keys, *, registry=None, observe=True):
    """A missing or invalid active receipt retires the signed generation permanently."""
    doc = orders.load(ref)
    register = doc["register"]
    check(register["keys"] == keys and register["purpose"] == "DEVELOP", "ROLES")
    proof = _verify(doc["proofs"]["mandate"], keys["mandate"])
    check(proof["register"] == digest(register), "REGISTER")
    generation = orders.load(proof["checks"]["read_original"])["generation"]
    check(pin(generation), "GENERATION")
    root = Path(ref["path"]).parent if registry is None else Path(registry)
    name = "development-withdrawn-" + generation + ".json"

    def current():
        check(not os.path.lexists(root / name), "WITHDRAWN")

    def withdraw():
        require_nonlive_write_paths_v1(root)
        records.private(root)
        _once(root, name, dict(generation=generation, status="WITHDRAWN"))

    current()
    value = orders.roles(
        ref, revision, "DEVELOP", generation=generation, withdrawn=withdraw if observe else None
    )
    current()
    return value


class Exchange:
    """One bounded request and one verified response at each immutable address.

    Each party reconstructs the task locally from its own approved inputs. The
    external approver sees the complete request and may decline without signing.
    """

    def __init__(self, folders, register, *, trusted, permitted):
        check(digest(register) == trusted and set(folders) == orders.NAMES, "ROSTER")
        check(
            register["purpose"] in ("COLLECT", "DEVELOP")
            and set(register["keys"]) == orders.NAMES
            and set(register["custodians"]) == orders.NAMES
            and all(pin(v) for v in register["keys"].values())
            and len(set(register["keys"].values())) == 3,
            "KEYS",
        )
        names = {x.strip().casefold() for x in register["custodians"].values()}
        check(len(names) == 3 and "" not in names, "CUSTODIANS")
        self.roster = json.loads(encode(register))
        self.trusted = trusted
        self.permitted = permitted
        self.folders = {k: Path(v) for k, v in folders.items()}
        for k, folder in self.folders.items():
            require_nonlive_write_paths_v1(folder)
            records.private(folder)
            check(
                all(
                    folder != other and folder not in other.parents
                    for role, other in self.folders.items()
                    if role != k
                ),
                "SEPARATION",
            )

    def _evidence(self, role, refs, generation, seen):
        check(set(refs) == set(orders.CHECKS), "CHECKS")
        for name, ref in refs.items():
            entry = orders.load(ref)
            expected = dict(
                role=role,
                check=name,
                key=self.roster["keys"][role],
                generation=generation,
                revision=self.roster["revision"],
                passed=True,
                purpose=self.roster["purpose"],
            )
            check(
                all(encode(entry[k]) == encode(v) for k, v in expected.items())
                and ref["digest"] not in seen,
                "EVIDENCE",
            )
            seen.add(ref["digest"])

    def _route(self, role, kind, body):
        if kind == "PROOF":
            valid = (
                set(body) == {"register", "role", "checks"}
                and body["role"] == role
                and body["register"] == self.trusted
                and set(body["checks"]) == set(orders.CHECKS)
            )
            if valid:
                self._evidence(role, body["checks"], self.gate(), set())
        elif kind == "REGISTER":
            valid = (
                set(body) == {"register", "proofs"}
                and role == "reviewer"
                and body["register"] == self.trusted
                and pin(body["proofs"])
            )
        elif self.roster["purpose"] == "COLLECT":
            if kind == "COLLECT":
                from .erhebung import validate_order

                validate_order(body, self.roster, self.roster["revision"])
                valid = role == "mandate" and body["generation"] == self.gate()
            else:
                valid = (
                    kind == "COLLECT_REVIEW"
                    and set(body) == {"collection", "roles"}
                    and role == "reviewer"
                    and body["roles"] == self.trusted
                    and pin(body["collection"])
                )
        elif kind == "CONFIRM":
            valid = (
                role == "reviewer"
                and set(body) == {"series", "index", "record"}
                and pin(body["series"])
                and type(body["index"]) is int
                and 0 <= body["index"] < len(FLOW)
                and digest(body["record"]["body"]) == body["record"]["sha256"]
            )
        else:
            valid = (
                ROLES.get(kind) == role
                and set(body)
                == {"series", "previous", "action", "issued_ns", "expires_ns", "payload"}
                and kind == body["action"]
                and pin(body["series"])
                and pin(body["previous"])
                and stamp(body["issued_ns"])
                and stamp(body["expires_ns"])
                and body["issued_ns"] <= time_ns() < body["expires_ns"] <= self.roster["expires_ns"]
            )
        check(valid, "ROUTE")

    def gate(self):
        r = self.roster
        check(
            digest(r) == self.trusted
            and stamp(r["start_ns"])
            and stamp(r["expires_ns"])
            and r["start_ns"] <= time_ns() < r["expires_ns"]
            and self.permitted(self.trusted) is True,
            "INACTIVE",
        )
        folder = self.folders["reviewer"]
        records.private(folder)
        name = digest(["withdrawal", r["active"]["digest"]]) + ".withdrawn"
        check(not os.path.lexists(folder / name), "WITHDRAWN")
        try:
            status = orders.load(r["active"])
            check(status["status"] == "ACTIVE" and pin(status["generation"]), "WITHDRAWN")
        except (ValueError, TypeError, KeyError, OSError):
            _once(folder, name, dict(active=r["active"]["digest"]))
            raise
        return status["generation"]

    def request(self, role, kind, body):
        generation = self.gate()
        check(role in orders.NAMES, "ROLE")
        self._route(role, kind, body)
        task = dict(
            register=self.trusted,
            generation=generation,
            purpose=self.roster["purpose"],
            revision=self.roster["revision"],
            role=role,
            kind=kind,
            body=body,
        )
        folder = self.folders[role]
        records.private(folder)
        _once(folder, digest(task) + ".request", task)
        return task

    def _address(self, task):
        role = task["role"]
        self._route(role, task["kind"], task["body"])
        check(
            self.gate() == task["generation"]
            and task["register"] == self.trusted
            and task["revision"] == self.roster["revision"]
            and task["purpose"] == self.roster["purpose"],
            "ADDRESS",
        )
        folder = self.folders[role]
        records.private(folder)
        address = digest(task)
        check(encode(records.packet(folder / (address + ".request"))) == encode(task), "REQUEST")
        return folder / (address + ".reply")

    def reply(self, task):
        path = self._address(task)
        if not os.path.lexists(path):
            return None
        response = records.packet(path)
        body = _verify(response, self.roster["keys"][task["role"]])
        check(encode(body) == encode(task["body"]), "REPLY")
        return response

    def respond(self, role, address, *, approve, sign):
        """One detached worker turn using only the pinned request in its own inbox."""
        check(role in self.folders and pin(address), "ADDRESS")
        folder = self.folders[role]
        records.private(folder)
        task = records.packet(folder / (address + ".request"))
        check(digest(task) == address, "REQUEST")
        return self.serve(role, task, approve=approve, sign=sign)

    def serve(self, role, task, *, approve, sign):
        """One external worker turn. Never take the role or approval from a mailbox."""
        check(task["role"] == role, "ROLE")
        path = self._address(task)
        prior = self.reply(task)
        if prior is not None:
            return prior
        check(approve(json.loads(encode(task))) is True, "REFUSED")
        check(self._address(task) == path, "CHANGED")
        response = sign(json.loads(encode(task["body"])))
        check(encode(_verify(response, self.roster["keys"][role])) == encode(task["body"]), "REPLY")
        check(self._address(task) == path, "CHANGED")
        _once(path.parent, path.name, response)
        return self.reply(task)

    def registration(self, checks):
        """Request the three separate proofs, then the reviewer's countersignature."""
        check(set(checks) == orders.NAMES, "EVIDENCE")
        generation = self.gate()
        seen = set()
        proofs = {}
        for role, refs in checks.items():
            self._evidence(role, refs, generation, seen)
            proofs[role] = self.reply(
                self.request(role, "PROOF", dict(register=self.trusted, role=role, checks=refs))
            )
        if not all(proofs.values()):
            return None
        review = self.reply(
            self.request("reviewer", "REGISTER", dict(register=self.trusted, proofs=digest(proofs)))
        )
        return dict(register=self.roster, proofs=proofs, review=review) if review else None

    def collection(self, roles, body):
        from . import erhebung

        check(
            orders.roles(roles, self.roster["revision"], "COLLECT", generation=self.gate())
            == self.roster
            and body["identity"] == self.trusted
            and body["generation"] == self.gate()
            and body["revision"] == self.roster["revision"]
            and body["authority"] == "NONE",
            "MANDATE",
        )
        erhebung.validate_order(body, self.roster, self.roster["revision"])
        mandate = self.reply(self.request("mandate", "COLLECT", body))
        if mandate is None:
            return None
        review = self.reply(
            self.request(
                "reviewer", "COLLECT_REVIEW", dict(collection=digest(mandate), roles=self.trusted)
            )
        )
        return dict(mandate=mandate, review=review) if review else None

    def step(self, current, *, command=None):
        """Dispatch only the next command/copy. Host-only selections are never fabricated."""
        series = current()

        def gate():
            self.gate()
            active = current()
            check(
                active.key == series.key
                and active.register == self.roster
                and self.roster["purpose"] == "DEVELOP",
                "SERIES",
            )

        gate()
        rows, head, confirmed = series.snapshot()
        i = len(rows)
        if not confirmed:
            index = i - 1
            name = f"{index:02d}-{FLOW[index]}.json"
            record = records.packet(series.root / name)
            check(record["sha256"] == head, "COPY")
            task = self.request(
                "reviewer", "CONFIRM", dict(series=series.key, index=index, record=record)
            )
            response = self.reply(task)
            if response:
                series.confirm(response, gate=gate)
            return task
        if i == len(FLOW):
            result = series.audit()
            gate()
            return result
        action = FLOW[i]
        if action not in ROLES:
            return dict(wait=action, head=head)
        check(
            command is not None
            and command["action"] == action
            and command["previous"] == head
            and command["series"] == series.key
            and stamp(command["issued_ns"])
            and stamp(command["expires_ns"])
            and command["issued_ns"]
            <= time_ns()
            < command["expires_ns"]
            <= series.cfg["expires_ns"],
            "COMMAND",
        )
        task = self.request(ROLES[action], action, command)
        response = self.reply(task)
        if response:
            if action == "OPEN":
                orders.verify_command(series, response)
            series.advance(response, gate=gate)
        return task
