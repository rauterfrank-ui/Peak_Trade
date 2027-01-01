"""Authenticated, current external S4 heads and delivery from one role at a time."""

from dataclasses import dataclass
import os
import secrets
from typing import Callable

from scripts.ops import offline_schedule_inputs_v1 as inputs

s, duty, check = inputs.s, inputs.duty, inputs.check
m = inputs.api.mandates
VERSION = "s4.schedule.confirmations.v1"


def _guard(veto):
    check(veto() is False, "CONFIRM_VETO")


def _question(query):
    check(
        set(query) == {"schema", "cycle", "generation", "nonce"}
        and query["schema"] == VERSION
        and s.pin(query["nonce"])
        and s.pin(query["cycle"])
        and s.stamp(query["generation"]),
        "CONFIRM_QUERY",
    )


def _state(state):
    check(
        set(state) == {"index", "case"}
        and (s.pin(state["index"]) or state["index"] is state["case"] is None)
        and (state["case"] is None or s.pin(state["case"])),
        "CONFIRM_STATE",
    )


def answer(query, *, lookup, sign, veto):
    """External directory only. Never take a candidate digest from the question."""
    _guard(veto)
    _question(query)
    cycle, generation = query["cycle"], query["generation"]
    state = lookup(cycle, generation)
    _state(state)
    state = dict(state)
    _guard(veto)
    at = duty.now()
    raw = m.trace.message(query, VERSION, "directory", state, at)
    signature = sign(raw)
    _guard(veto)
    check(lookup(cycle, generation) == state, "CONFIRM_CHANGED")
    return dict(state=state, proof=dict(at_ns=at, signature=signature))


@dataclass(frozen=True)
class Directory:
    """The verifier key, generation and maximum round trip come from outside the intake."""

    cycle: str
    generation: int
    public: str
    timeout_ns: int
    exchange: Callable
    veto: Callable

    def state(self, cycle):
        _guard(self.veto)
        check(
            cycle == self.cycle
            and s.pin(self.public)
            and m.trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(self.public))
            and s.stamp(self.timeout_ns),
            "CONFIRM_DIRECTORY",
        )
        query = dict(
            schema=VERSION, cycle=cycle, generation=self.generation, nonce=secrets.token_hex(32)
        )
        _question(query)
        before = duty.now()
        response = self.exchange(dict(query), before + self.timeout_ns)
        _guard(self.veto)
        after = duty.now()
        check(
            before <= after < before + self.timeout_ns and set(response) == {"state", "proof"},
            "CONFIRM_TIMEOUT",
        )
        state = dict(response["state"])
        _state(state)
        m.trace._verify(
            self.public, query, VERSION, "directory", state, response["proof"], before, after
        )
        _guard(self.veto)
        check(after <= duty.now() < before + self.timeout_ns, "CONFIRM_TIMEOUT")
        return state

    def latest(self, cycle):
        return self.state(cycle)["index"]

    def current(self, cycle):
        return self.state(cycle)["case"]

    def independent(self, scope):
        check(
            scope["cycle"] == self.cycle
            and scope["generation"] == self.generation
            and all(self.public not in keys for keys in scope["keys"].values()),
            "CONFIRM_INDEPENDENCE",
        )

    def intake(self, archive, *, supplies, signatures, expected_index=None):
        """Check separation before handing any declared roster to the existing reader."""
        _guard(self.veto)
        saved = archive._load("commission/mandate")
        if saved is not None:
            self.independent(saved["body"]["case"])

        def latest(cycle):
            pin = self.latest(cycle)
            check(expected_index is None or pin == expected_index, "CONFIRM_CHANGED")
            if pin is None:
                return None
            packet = supplies(pin)
            if packet is None:
                return None
            self.independent(s.read(packet, pin))
            return pin

        return inputs.delivered(
            archive,
            veto=self.veto,
            supplies=supplies,
            signatures=signatures,
            latest=latest,
            current=self.current,
        )


def _proofs(case, role, rows, prior, now):
    check(sorted(rows) == case["keys"][role], "CONFIRM_KEYS")
    lower = case["known_ns"]
    if role == "witness":
        lower = max(lower, *(v["at_ns"] for group in prior.values() for v in group.values()))
    for key, proof in rows.items():
        m.trace._verify(key, case, m.VERSION, role, m.content(role, key, prior), proof, lower, now)


def deliver(offer, *, role, expected, directory, signatures, sign):
    """Run at one role's boundary. expected is its independently reviewed case pin."""
    duty.h.attribution._offline()
    _guard(directory.veto)
    check(role in m.ROLES and s.pin(expected), "CONFIRM_ROLE")
    body = s.read(offer, offer["sha256"])
    case = body["case"]
    proposal = s.read(body["proposal"], case["request"])
    check(
        body["status"] == "AWAITING_CONFIRMATIONS"
        and body["authority"] == "NONE"
        and s.dg(case) == expected
        and case["schema"] == m.VERSION
        and case["authority"] == proposal["authority"] == "NONE"
        and case["revision"] == proposal["revision"]
        and case["roles"] == proposal["roles"],
        "CONFIRM_TASK",
    )
    directory.independent(case)

    def guard():
        _guard(directory.veto)
        state = directory.state(case["cycle"])
        check(
            state["index"] == case["origin"] and state["case"] in (None, expected),
            "CONFIRM_CHANGED",
        )
        check(duty.storage._identity(str(signatures.root)) == signatures.identity, "CONFIRM_INBOX")
        check(
            case["known_ns"] <= duty.now() < min(case["inputs_until_ns"], case["until_ns"]),
            "CONFIRM_LATE",
        )

    def path(name):
        return signatures.root / (expected + "-" + name + ".json")

    prior = {}

    def read(name):
        doc = inputs.api.custody.files._file(path(name))
        check(
            set(doc) == {"case", "role", "proofs"}
            and doc["role"] == name
            and doc["case"] == expected,
            "CONFIRM_FILE",
        )
        _proofs(case, name, doc["proofs"], prior, duty.now())
        return doc["proofs"]

    guard()
    if role == "witness":
        for name in m.FIRST:
            prior[name] = read(name)
    if not os.path.lexists(path(role)):
        proofs = {}
        for key in case["keys"][role]:
            guard()
            at = duty.now()
            message = m.trace.message(case, m.VERSION, role, m.content(role, key, prior), at)
            proofs[key] = dict(at_ns=at, signature=sign(key, message))
        guard()
        _proofs(case, role, proofs, prior, duty.now())
        s.publish_v1(path(role), dict(case=expected, role=role, proofs=proofs))
    result = read(role)
    guard()
    return s.dg(result)
