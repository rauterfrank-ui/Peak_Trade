"""Externally anchored role confirmations for one offline research request. No signer."""

from dataclasses import dataclass
from typing import Callable

from scripts.ops import offline_schedule_qualification_v1 as q

check, s, trace = q.check, q.s, q.trace
VERSION = "s4.schedule.mandate.v1"
FIRST = ("author", "reader", "custodian", "supervisor")
ROLES = (*FIRST, "witness")


def challenge(order, archive, *, generation, origin, keys, known_ns, until_ns, inputs_until_ns):
    """The authority retains the expected digest OUTSIDE both copies and the signers."""
    check(
        s.pin(origin)
        and s.stamp(generation)
        and s.stamp(known_ns)
        and s.stamp(until_ns)
        and s.stamp(inputs_until_ns)
        and known_ns < inputs_until_ns <= until_ns
        and set(keys) == set(order["roles"]) == set(ROLES)
        and order["custody"] == archive.trusted
        and order["authority"] == "NONE",
        "MANDATE_SCOPE",
    )
    used = set()
    for role, public in keys.items():
        check(
            type(public) is list
            and public
            and all(
                s.pin(k) and trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(k))
                for k in public
            )
            and public == sorted(set(public))
            and used.isdisjoint(public),
            "MANDATE_KEYS",
        )
        used.update(public)
    check(archive.progress.public not in used, "PROGRESS_INDEPENDENCE")
    # A role can have several journal keys. Each must confirm, across all days.
    journal = {"author": set(), "witness": set()}
    for item in order["entries"]:
        channels = item["draft"]["journal"]["keys"]
        check(set(channels) == set(q.ready.study.CHANNELS), "MANDATE_CHANNELS")
        for pair in channels.values():
            check(set(pair) == set(journal), "MANDATE_CHANNELS")
            for role in journal:
                journal[role].add(pair[role])
    check(all(sorted(v) == keys[k] for k, v in journal.items()), "MANDATE_CHANNELS")
    return dict(
        schema=VERSION,
        authority="NONE",
        cycle=archive.cycle,
        custody=archive.trusted,
        generation=generation,
        origin=origin,
        revision=order["revision"],
        request=s.dg(order),
        roles=order["roles"],
        keys=keys,
        known_ns=known_ns,
        until_ns=until_ns,
        inputs_until_ns=inputs_until_ns,
    )


def content(role, key, proofs):
    """For trace.message(case, VERSION, role, content(...), at_ns)."""
    value = dict(key=key)
    if role == "witness":
        value["confirmed"] = s.dg({k: proofs[k] for k in FIRST})
    return value


def verify(order, archive, original, *, trusted, now):
    case, proofs = original["case"], original["proofs"]
    check(
        set(original) == {"case", "proofs"}
        and s.pin(trusted)
        and s.dg(case) == trusted
        and set(proofs) == set(ROLES),
        "MANDATE_ORIGIN",
    )
    fields = {
        k: case[k]
        for k in ("generation", "origin", "keys", "known_ns", "until_ns", "inputs_until_ns")
    }
    check(s.dg(challenge(order, archive, **fields)) == trusted, "MANDATE_REQUEST")
    check(s.stamp(now) and case["known_ns"] <= now < case["until_ns"], "MANDATE_TIME")
    latest = case["known_ns"]
    for role in ROLES:
        public = case["keys"][role]
        check(sorted(proofs[role]) == public, "MANDATE_SIGNERS")
        lower = latest if role == "witness" else case["known_ns"]
        for key in public:
            at = trace._verify(
                key, case, VERSION, role, content(role, key, proofs), proofs[role][key], lower, now
            )
            latest = max(latest, at)
    check(latest < case["inputs_until_ns"], "MANDATE_INPUT_TIME")
    return latest


@dataclass(frozen=True)
class Mandate:
    """The independent current head must remain available, including after restart."""

    trusted: str
    confirmed_ns: int
    until_ns: int
    current: Callable[[str], str]
    latest: Callable[[str], str]

    def initial(self, archive, case, clock):
        check(self.latest(archive.cycle) == case["origin"], "MANDATE_SOURCE_CHANGED")
        check(clock() < case["inputs_until_ns"], "MANDATE_INPUT_TIME")

    def active(self, archive, clock):
        check(
            s.pin(self.trusted) and self.current(archive.cycle) == self.trusted, "MANDATE_REVOKED"
        )
        now = clock()
        check(s.stamp(now) and self.confirmed_ns <= now < self.until_ns, "MANDATE_TIME")

    def reopen(self, archive, order, clock):
        self.active(archive, clock)
        packet = archive._load("commission/mandate")
        check(packet is not None, "MANDATE_MISSING")
        original = packet["body"]
        confirmed = verify(order, archive, original, trusted=self.trusted, now=clock())
        check(
            confirmed == self.confirmed_ns and self.until_ns == original["case"]["until_ns"],
            "MANDATE_TIME",
        )
        return original["case"]


def bind(archive, packet, original, *, current, latest, clock, veto):
    """Store only an independently confirmed exact order. No booking or acquisition."""

    def guard():
        check(veto() is False, "COMMISSION_VETO")
        archive.verify()

    guard()
    order = s.read(packet, packet["sha256"])
    proof = s.read(original, original["sha256"])
    trusted = current(archive.cycle)
    at = verify(order, archive, proof, trusted=trusted, now=clock())
    mandate = Mandate(trusted, at, proof["case"]["until_ns"], current, latest)
    guard()
    mandate.active(archive, clock)
    mandate.initial(archive, proof["case"], clock)
    archive.retain(packet, trusted=packet["sha256"], case=proof["case"])
    guard()
    mandate.active(archive, clock)
    archive._store("commission/mandate", original)
    guard()
    mandate.initial(archive, mandate.reopen(archive, order, clock), clock)
    return mandate
