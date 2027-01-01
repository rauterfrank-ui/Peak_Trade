"""Inactive local role connections. No listener, process, key, activation or grant writer."""

from copy import deepcopy
from dataclasses import dataclass, replace
import secrets
import time
from typing import Callable

from scripts.ops import offline_schedule_custodian_v1 as holder

mac, control, s, check = holder.mac, holder.control, holder.s, holder.check
VERSION = "s4.mac.custody-roles.v1"


@dataclass(frozen=True)
class Connections:
    """Transport owner supplies distinct, already authenticated one-use role streams."""

    assignment: holder.Assignment
    registrar: Callable
    client: Callable | None = None
    physical_reader: Callable | None = None

    def _ask(self, role, question, original=None):
        start, tick = time.time_ns(), time.monotonic_ns()
        files = control._files()
        binding = control._binding(self.assignment, *control.inspect_rules(files))
        end = min(question["until_ns"], start + control.SECOND, binding["calendar_end_ns"])
        check(binding["known_ns"] <= start < end, "ROLE_TIME")
        route = getattr(self, role)
        check(callable(route), "ROLE_ROUTE")
        request = dict(
            schema=VERSION,
            nonce=secrets.token_hex(32),
            role=role,
            until_ns=end,
            binding=binding,
            packet=deepcopy(self.assignment.packet),
            question=deepcopy(question),
            original=deepcopy(original),
        )
        with route() as channel:
            control._peer(channel, 0)
            control._clock(start, tick, end)
            mac._frame(channel, end, 2**24, request)
            result = mac._frame(channel, end, 4096)
        check(
            set(result) == {"request", "proof"} and result["request"] == s.dg(request), "ROLE_REPLY"
        )
        check(files == control._files() and self.assignment.veto() is False, "ROLE_CHANGED")
        control._clock(start, tick, end)
        return result["proof"]

    def archive_client(self, connect):
        check(self.physical_reader is None, "ROLE_SEPARATION")

        def permit(question):
            check(question["phase"] in ("reserve", "origin"), "ROLE_PHASE")
            return self._ask("registrar", question)

        def approve(query, grant):
            check(grant == self.assignment.read()[0]["grant"]["sha256"], "ROLE_GRANT")
            return self._ask("client", query)

        return holder.Client(
            replace(self.assignment, decide=permit), mac.ClientApproval(approve), connect
        )

    def allocate(self, observer, progress):
        """For the separate provisioner only. Never dispatched by a client message."""
        check(self.client is None, "ROLE_SEPARATION")

        def permit(question):
            check(question["phase"] == "allocate", "ROLE_PHASE")
            return self._ask("registrar", question)

        service = holder.Custodian(
            replace(self.assignment, decide=permit), progress, None, observer
        )
        return service.allocate(budget_reader=lambda q: self._ask("physical_reader", q))

    def serve(self, client, observer, issuer, progress):
        check(self.client is None, "ROLE_SEPARATION")

        def inspect(message, state):
            q = message["query"]
            check(q["phase"] == "commit" and q["expected"] == s.dg(state), "ROLE_READER")
            return self._ask("physical_reader", q, message)

        custodian = holder.Custodian(self.assignment, progress, inspect, observer)
        _serve_one(custodian, client, issuer, self)


def _serve_one(custodian, client, issuer, roles):
    """Use separate, pre-connected client, observer, issuer and progress channels."""
    control._peer(issuer, 0)
    channels = [client, issuer, custodian.observer, custodian.sign]
    check(len({c.fileno() for c in channels}) == len(channels), "ISSUER_SEPARATION")
    evidence = {}
    sent = False

    def submit(reader):
        nonlocal sent
        check(not sent, "ISSUER_REUSE")
        sent = True
        gate = host.veto
        gate()
        wall, tick = time.time_ns(), time.monotonic_ns()
        end = min(wall + control.SECOND, gate.end, evidence["phase"]["question"]["until_ns"])
        row = dict(
            evidence,
            reader=reader,
            head=gate.epoch,
            schema=control.VERSION,
            nonce=secrets.token_hex(32),
            until_ns=end,
        )
        control._clock(wall, tick, end)
        mac._frame(issuer, end, gate.limit, row)
        result = mac._frame(issuer, end, 4096)
        check(
            set(result) == {"request", "query", "authority"}
            and result["authority"] == "NONE"
            and result["request"] == s.dg(row)
            and result["query"] == s.dg(row["original"]["query"]),
            "ISSUER_REPLY",
        )
        gate()
        control._clock(wall, tick, end)

    def decide(question):
        phase = question["phase"]
        check(phase in ("open", "read", "prepare", "commit"), "ISSUER_PHASE")
        key = "opened" if phase == "open" else "phase"
        check(key not in evidence, "ISSUER_REPEAT")
        proof = roles._ask("registrar", question, evidence["original"])
        if proof is not None:
            evidence[key] = dict(question=deepcopy(question), proof=deepcopy(proof))
        return proof

    def permit(*args):
        allowed = host.authorize(*args)
        if allowed is True and args[2] in ("read", "prepare"):
            submit(None)
        return allowed

    def inspect(message, state):
        result = custodian.inspect(message, state)
        submit(deepcopy(result))
        return result

    class Captured(mac.Host):
        def handle(self, message):
            check(not evidence, "ISSUER_REUSE")
            evidence["original"] = deepcopy(message)
            return super().handle(message)

    assignment = replace(custodian.assignment, decide=decide)
    host = replace(custodian, assignment=assignment)._host()
    wrapped = replace(host, authorize=permit, inspect=inspect)
    Captured(**vars(wrapped)).serve_one(client)
