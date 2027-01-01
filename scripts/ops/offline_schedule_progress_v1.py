"""Independent offline progress authority. No default store, credentials or transport."""

from copy import deepcopy
from dataclasses import dataclass, field
import json
import re
import secrets
import time
from typing import Callable

from scripts.ops import offline_schedule_provenance_v1 as trace

s, check = trace.s, trace._check
VERSION = "s4.schedule.progress.v1"


def scope(cycle, origin, public):
    check(
        all(s.pin(x) for x in (cycle, origin, public))
        and trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(public)),
        "PROGRESS_SCOPE",
    )
    return dict(schema=VERSION, cycle=cycle, origin=origin, public=public, authority="NONE")


def initial(binding):
    return dict(
        binding=binding,
        sequence=0,
        tip=s.dg(binding),
        opened=False,
        mandate=None,
        addresses={},
        days={},
        pending=None,
    )


def intent(kind, key, pin, *, index=None, previous=None, mandate=None):
    check(type(key) is str and key and key.strip() == key and s.pin(pin), "PROGRESS_INTENT")
    if kind == "day":
        check(
            re.fullmatch("[1-9][0-9]*", key)
            and type(index) is int
            and index >= 0
            and (previous is None if index == 0 else s.pin(previous)),
            "PROGRESS_DAY",
        )
    else:
        check(kind in ("origin", "address") and index is previous is None, "PROGRESS_KIND")
    if key == "commission/mandate" or mandate is not None:
        check(
            kind == "address"
            and type(mandate) is dict
            and set(mandate) == {"generation", "revision", "case", "request"}
            and s.stamp(mandate["generation"])
            and re.fullmatch("[0-9a-f]{40}", mandate["revision"])
            and s.pin(mandate["case"])
            and s.pin(mandate["request"])
            and (
                key == "commission/mandate"
                or (key == "original/" + pin and pin == mandate["request"])
            ),
            "PROGRESS_MANDATE",
        )
    return dict(kind=kind, key=key, pin=pin, index=index, previous=previous, mandate=mandate)


def advance(state, phase, change):
    """Pure transition, replayed by both sides. One outstanding intent per cycle."""
    item = intent(**change)
    key, pin = item["key"], item["pin"]
    check(
        phase in ("prepare", "commit")
        and s.dg(state["pending"]) == s.dg(None if phase == "prepare" else item),
        "PROGRESS_PENDING",
    )
    result = deepcopy(state)
    if item["kind"] == "origin":
        check(
            not state["opened"] and key == "origin" and pin == state["binding"]["origin"],
            "PROGRESS_ORIGIN",
        )
        if phase == "commit":
            result["opened"] = True
    else:
        check(state["opened"], "PROGRESS_CLOSED")
        if item["kind"] == "day" or (key.startswith("commission/") and key != "commission/mandate"):
            check(
                state["mandate"] and "commission/mandate" in state["addresses"], "PROGRESS_MANDATE"
            )
        if item["kind"] == "day":
            pins = state["days"].get(key, [])
            check(
                item["index"] == len(pins) and item["previous"] == (pins[-1] if pins else None),
                "PROGRESS_PARENT",
            )
            if phase == "commit":
                result["days"].setdefault(key, []).append(pin)
        else:
            check(key not in state["addresses"], "PROGRESS_REUSE")
            if key == "commission/mandate":
                check(state["mandate"] == item["mandate"], "PROGRESS_MANDATE")
            elif item["mandate"]:
                check(state["mandate"] is None, "PROGRESS_MANDATE")
            if key == "commission/request":
                check(state["mandate"] and pin == state["mandate"]["request"], "PROGRESS_REQUEST")
            if phase == "commit":
                result["addresses"][key] = pin
                if item["mandate"]:
                    result["mandate"] = item["mandate"]
    result["pending"] = item if phase == "prepare" else None
    result["sequence"] += 1
    result["tip"] = s.dg(
        [state["binding"], result["sequence"], state["tip"], state["mandate"], phase, item]
    )
    return result


@dataclass
class Register:
    """Custodian-owned SQLite connection, independently provisioned and serialized.

    Use a dedicated private durable database opened without create on restart.
    No file or SQL handle ever crosses the client interface.
    """

    db: object
    binding: dict
    _verified: tuple | None = field(default=None, init=False, repr=False)

    def provision(self):
        """Explicit first allocation by the independent holder only. Never called by answer."""
        self._begin()
        with self.db:
            self.db.execute(
                "CREATE TABLE progress (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT, pin TEXT)"
            )
            self.db.execute(
                "CREATE TABLE history (seq INTEGER PRIMARY KEY, phase TEXT, change TEXT, tip TEXT)"
            )
            state = initial(self.binding)
            self.db.execute("INSERT INTO progress VALUES (1,?,?)", (json.dumps(state), s.dg(state)))

    def _begin(self):
        check(
            not self.db.in_transaction
            and self.db.execute("PRAGMA synchronous").fetchone()[0] >= 2
            and self.db.execute("PRAGMA journal_mode").fetchone()[0]
            in ("delete", "truncate", "persist", "wal"),
            "PROGRESS_DURABILITY",
        )
        self.db.execute("BEGIN IMMEDIATE")

    def current(self):
        row = self.db.execute("SELECT body,pin FROM progress WHERE id=1").fetchone()
        check(row is not None, "PROGRESS_MISSING")
        state = json.loads(row[0])
        last = self.db.execute("SELECT seq,tip FROM history ORDER BY seq DESC LIMIT 1").fetchone()
        check(
            s.dg(state) == row[1]
            and state["binding"] == self.binding
            and self.db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == state["sequence"]
            and (
                (last is None and state == initial(self.binding))
                or last == (state["sequence"], state["tip"])
            ),
            "PROGRESS_HISTORY",
        )
        return state

    def _version(self):
        return (self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0])

    def _replay(self):
        state = initial(self.binding)
        for seq, phase, change, tip in self.db.execute("SELECT * FROM history ORDER BY seq"):
            state = advance(state, phase, json.loads(change))
            check((seq, tip) == (state["sequence"], state["tip"]), "PROGRESS_HISTORY")
        check(s.dg(state) == s.dg(self.current()), "PROGRESS_HISTORY")
        return state

    def audit(self):
        """Cold readback before serving a restored connection."""
        self._begin()
        with self.db:
            return self._replay()

    def transact(self, query, authorize, inspect, guard):
        self._begin()
        with self.db:
            # A different database writer or a reopened connection invalidates the replay.
            if self._verified != self._version():
                state = self._replay()
            else:
                state = self.current()
            phase, item = query["phase"], query["change"]
            if phase == "read":
                check(item is query["expected"] is None, "PROGRESS_READ")
            else:
                check(s.dg(state) == query["expected"], "PROGRESS_STALE")
                result = advance(state, phase, item)
            # External policy must independently check permission and, at commit,
            # read back the physical evidence. An echo from the client is insufficient.
            check(authorize(deepcopy(state), phase, deepcopy(item)) is True, "PROGRESS_DENIED")
            guard()
            if phase == "commit":
                check(inspect(deepcopy(state), deepcopy(item)) is True, "PROGRESS_READBACK")
                guard()
            if phase != "read":
                self.db.execute(
                    "INSERT INTO history VALUES (?,?,?,?)",
                    (result["sequence"], phase, json.dumps(item), result["tip"]),
                )
                self.db.execute(
                    "UPDATE progress SET body=?,pin=? WHERE id=1",
                    (json.dumps(result), s.dg(result)),
                )
                state = result
            guard()
            version = self._version()
        self._verified = version
        return state


def answer(query, *, register, authorize, inspect, sign, veto):
    """Called only by the independent holder under its own access policy."""
    query = deepcopy(query)
    check(
        set(query) == {"binding", "nonce", "phase", "change", "expected", "until_ns"}
        and query["binding"] == register.binding
        and s.pin(query["nonce"])
        and s.stamp(query["until_ns"]),
        "PROGRESS_QUERY",
    )

    def guard():
        check(veto() is False and time.time_ns() < query["until_ns"], "PROGRESS_VETO")

    guard()
    state = register.transact(query, authorize, inspect, guard)
    at = time.time_ns()
    guard()
    signature = sign(trace.message(query, VERSION, "progress", state, at))
    guard()
    check(s.dg(register.current()) == s.dg(state), "PROGRESS_CHANGED")
    return dict(state=state, proof=dict(at_ns=at, signature=signature))


@dataclass(frozen=True)
class Progress:
    public: str
    timeout_ns: int
    exchange: Callable
    veto: Callable
    reservation: dict | None = None
    grant: dict | None = None  # Public original, checked against the reservation on cold read.

    def request(self, cycle, origin, *, phase="read", state=None, change=None):
        binding = scope(cycle, origin, self.public)
        check(s.stamp(self.timeout_ns) and self.veto() is False, "PROGRESS_VETO")
        start, before = time.monotonic_ns(), time.time_ns()
        query = dict(
            binding=binding,
            nonce=secrets.token_hex(32),
            phase=phase,
            expected=None if state is None else s.dg(state),
            change=deepcopy(change),
            until_ns=before + self.timeout_ns,
        )
        reply = deepcopy(self.exchange(deepcopy(query)))
        after = time.time_ns()
        check(type(reply) is dict and set(reply) == {"state", "proof"}, "PROGRESS_UNAVAILABLE")
        result = reply["state"]
        trace._verify(
            self.public, query, VERSION, "progress", result, reply["proof"], before, after
        )
        check(
            result["binding"] == binding
            and set(result) == set(initial(binding))
            and type(result["sequence"]) is int
            and result["sequence"] >= 0
            and s.pin(result["tip"])
            and type(result["opened"]) is bool
            and type(result["addresses"]) is dict
            and type(result["days"]) is dict,
            "PROGRESS_STATE",
        )
        count = (
            int(result["opened"])
            + len(result["addresses"])
            + sum(len(pins) for pins in result["days"].values())
        )
        check(
            all(s.pin(pin) for pin in result["addresses"].values())
            and all(
                type(pins) is list and pins and all(s.pin(pin) for pin in pins)
                for pins in result["days"].values()
            )
            and result["sequence"] == 2 * count + int(result["pending"] is not None),
            "PROGRESS_INVENTORY",
        )
        if result["pending"] is not None:
            advance(result, "commit", result["pending"])
        if phase != "read":
            check(s.dg(result) == s.dg(advance(state, phase, change)), "PROGRESS_CHANGED")
        check(
            self.veto() is False
            and after <= time.time_ns() < query["until_ns"]
            and 0 <= time.monotonic_ns() - start < self.timeout_ns,
            "PROGRESS_TIMEOUT",
        )
        return result
