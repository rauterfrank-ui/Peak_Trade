"""One-request Mac service interlock. No listener, key access, clearance writer or start path."""

import base64
from contextlib import contextmanager
import fcntl
import re
import hashlib
import json
import os
from pathlib import Path
from copy import deepcopy
import pwd
import secrets
import socket
import stat
import time

from nacl.signing import VerifyKey

from scripts.ops import offline_schedule_admission_v1 as admission
from scripts.ops import offline_schedule_progress_host_v1 as host

s, check = host.s, host.check
VERSION = "s4.schedule.service.control.v1"
PAUSES = ("scheduled-learning-v1", "scheduled-test-slots-v1")
SECOND = 10**9
LIMIT = 65536


def pauses(uid):
    """Only the observer reads these paths. Never infer the client home from the service."""
    home = Path(pwd.getpwuid(uid).pw_dir)
    check(home.is_absolute() and home != Path("/"), "CONTROL_HOME")
    result = {}
    seen = []
    for name in PAUSES:
        path = home / ".local/state/peak_trade" / name
        before = path.lstat()
        check(
            path.resolve(strict=True) == path
            and stat.S_ISDIR(before.st_mode)
            and before.st_uid == uid
            and stat.S_IMODE(before.st_mode) == 0o700,
            "CONTROL_PAUSE_PATH",
        )
        try:
            (path / "PAUSE").lstat()
        except FileNotFoundError:
            result[name] = False
        else:
            result[name] = True
        seen.append((path, before))
    for path, before in seen:
        after = path.lstat()
        check(
            os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
            "CONTROL_PAUSE_CHANGED",
        )
    return result


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _record(path):
    before = path.lstat()
    check(
        stat.S_ISREG(before.st_mode)
        and before.st_uid == before.st_gid == 0
        and stat.S_IMODE(before.st_mode) == 0o444
        and before.st_nlink == 1
        and 0 < before.st_size <= LIMIT,
        "CONTROL_FILE",
    )
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        check(os.path.samestat(before, os.fstat(f.fileno())), "CONTROL_REPLACED")
        raw = f.read(LIMIT + 1)
        after = path.lstat()
        check(
            len(raw) == before.st_size
            and os.path.samestat(before, after)
            and before.st_ctime_ns == after.st_ctime_ns,
            "CONTROL_REPLACED",
        )
    return raw


def _files():
    root = host.SYSTEM / "assignments-v1"
    for folder in (host.SYSTEM, root):
        st = folder.lstat()
        check(
            folder.resolve(strict=True) == folder
            and stat.S_ISDIR(st.st_mode)
            and st.st_uid == st.st_gid == 0
            and stat.S_IMODE(st.st_mode) == 0o711,
            "CONTROL_ROOT",
        )
    return tuple(
        _record(root / name) for name in ("assignment.json", "release-v1.json", "policy-v1.json")
    )


def _packet(raw):
    obj = json.loads(raw)
    check(set(obj) == {"body", "sha256"} and s.pin(obj["sha256"]), "CONTROL_PACKET")
    return s.read(obj, obj["sha256"])


def inspect_rules(files):
    """Read public material only. Possession proofs do not authorize any operation."""
    original, release, policy = files
    a = json.loads(original)
    data = base64.b64decode(a["body"], validate=True)
    allocation = json.loads(data)
    r, p = _packet(release), _packet(policy)
    check(
        set(a) == {"body", "sha256", "proofs"}
        and allocation["schema"] == "peaktrade.s4.offline.allocation.v1"
        and r["schema"] == "peaktrade.s4.offline.release-binding.v1"
        and p["schema"] == "peaktrade.s4.offline.assignment-rules.v1"
        and p["scope"] == "OFFLINE_THROUGH_12A_RULES_ONLY"
        and p["live"] is False
        and r["scope"] == "SOURCE_ONLY"
        and allocation["state"] == r["state"] == "DORMANT"
        and allocation["authority"] == r["authority"] == p["authority"] == "NONE"
        and p["assignment_file_sha256"] == r["assignment_file_sha256"] == _sha(original)
        and p["assignment_sha256"] == r["assignment_sha256"] == a["sha256"] == _sha(data)
        and p["release_file_sha256"] == _sha(release)
        and p["release_sha256"] == s.dg(r)
        and r["source_candidate"] == allocation["source_candidate"]
        and all(s.dg(p[k]) == s.dg(r[k]) == s.dg(allocation[k]) for k in ("cycle", "generation"))
        and p["revision"] == r["revision"]
        and p["tree"] == r["tree"],
        "CONTROL_BINDING",
    )
    source = s.read(r["source"], r["source"]["sha256"])
    check(
        source["status"] == "SOURCE_ONLY"
        and source["authority"] == source["release"]["authority"] == "NONE"
        and all(
            source["release"][k] == p["revision"] for k in ("main", "signal", "copy", "reader")
        ),
        "CONTROL_RELEASE",
    )
    routes = p["signing"]["routes"]
    keys = allocation["public_keys"]
    names = {
        "client",
        "progress",
        "physical_reader",
        "directory",
        "auditor",
        "registrar",
        "role_author",
        "role_reader",
        "role_witness",
        "role_supervisor",
        "role_custodian",
    }
    check(
        set(keys) == set(routes) == set(a["proofs"]) == names
        and len(set(keys.values())) == 11
        and all(len({route[k] for route in routes.values()}) == 11 for k in ("principal", "handle"))
        and p["signing"]["default"] == p["veto"]["default"] == "DENY"
        and p["validity"]["renew"] is p["validity"]["pause_extends"] is False
        and p["validity"]["until"] == "prebound.calendar_end_ns+host_timeout_ns"
        and routes["progress"]["operations"] == [[host.proof.VERSION, "progress", "register.state"]]
        and p["signing"]["channels"] == allocation["channels"],
        "CONTROL_ROLES",
    )
    for name, key in keys.items():
        check(
            s.pin(key)
            and routes[name]["public"] == key
            and routes[name]["handle"] == f"g{p['generation']}/{name}"
            and host.proof.trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(key)),
            "CONTROL_KEY",
        )
        msg = f"PeakTrade/OfflineAssignment/KeyPossession/v1|{name}|{a['sha256']}".encode("ascii")
        VerifyKey(bytes.fromhex(key)).verify(msg, bytes.fromhex(a["proofs"][name]))
    d = p["deadlines"]
    check(
        all(
            type(d[k]) is int and d[k] == v
            for k, v in (
                ("host_timeout_ns", 5 * SECOND),
                ("directory_timeout_ns", SECOND),
                ("signer_timeout_ns", SECOND),
            )
        ),
        "CONTROL_LIMITS",
    )
    return allocation, p


def _binding(assignment, allocation, p):
    routes = p["signing"]["routes"]
    check(
        p["state"] == "ISSUED"
        and p["issuance"] is True
        and all(
            routes[k]["enabled"] is True
            for k in ("progress", "client", "physical_reader", "registrar")
        ),
        "CONTROL_DORMANT",
    )
    packet, grant, origin = assignment.read()
    for key in ("generation", "client_uid", "service_uid", "budget"):
        check(s.dg(grant[key]) == s.dg(allocation[key]), "CONTROL_GRANT")
    locations = dict(
        primary=grant["primary"], recovery=grant["recovery"], issuance=packet["issuance"]
    )
    limits = {k: grant[k] for k in ("pages", "journal_bytes", "scratch_bytes")}
    check(
        grant["revision"] == p["revision"]
        and origin["cycle"] == p["cycle"]
        and grant["timeout_ns"] == p["deadlines"]["host_timeout_ns"]
        and s.dg(locations) == s.dg(allocation["service_locations"])
        and s.dg(limits) == s.dg(allocation["register_limits"])
        and host.reservation(packet["grant"], packet["grant"]["sha256"])["bytes"]
        == allocation["register_bytes"]
        and Path(origin["root"][0]).parent.parent == Path(allocation["archive_parent"][0])
        and routes["progress"]["public"] == origin["progress"]
        and routes["client"]["public"] == grant["client"]
        and routes["physical_reader"]["public"] == grant["reader"]
        and routes["registrar"]["public"] == packet["registrar"],
        "CONTROL_GRANT",
    )
    admission.confirm(grant, p.get("calendar_pin"))
    return dict(
        schema=VERSION,
        client_uid=allocation["client_uid"],
        service_uid=allocation["service_uid"],
        assignment=assignment.trusted,
        grant=packet["grant"]["sha256"],
        policy=s.dg(p),
        revision=p["revision"],
        tree=p["tree"],
        cycle=p["cycle"],
        generation=p["generation"],
        known_ns=grant["known_ns"],
        calendar_end_ns=grant["until_ns"] - grant["timeout_ns"],
        until_ns=grant["until_ns"],
    )


def _clear(flags):
    check(set(flags) == set(PAUSES) and all(flags[k] is False for k in PAUSES), "CONTROL_PAUSE")


def _clock(wall, tick, end):
    now = time.time_ns()
    check(wall <= now < end and 0 <= time.monotonic_ns() - tick < end - wall, "CONTROL_TIMEOUT")
    return now


def _head(row, binding):
    # The independent owner supplies its own externally pinned current head.
    check(
        set(row)
        == {"binding", "epoch", "status", "kill_switch", "revoked", "unresolved", "authority"}
        and s.dg(row["binding"]) == s.dg(binding)
        and s.stamp(row["epoch"])
        and row["status"] == "CLEARED"
        and row["authority"] == "NONE"
        and row["kill_switch"] is row["revoked"] is row["unresolved"] is False,
        "CONTROL_HEAD",
    )
    return s.dg(row)


def _peer(channel, uid):
    check(type(channel) is socket.socket, "CONTROL_CHANNEL")
    host._peer(channel, uid)


def _history(binding):
    """Pre-staged, observer-only directory. The service must not own this witness."""
    check(s.pin(binding["cycle"]) and s.stamp(binding["generation"]), "CONTROL_CYCLE")
    base = host.SYSTEM / "control-v1"
    folder = base / binding["cycle"] / str(binding["generation"])
    check(
        os.getuid() == os.geteuid() == 0 and folder.resolve(strict=True) == folder,
        "CONTROL_OBSERVER",
    )
    for d in (host.SYSTEM, base, folder.parent, folder):
        info = d.lstat()
        check(
            stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            "CONTROL_LOCATION",
        )
    check(stat.S_IMODE(folder.stat().st_mode) == 0o700, "CONTROL_LOCATION")
    return folder


def _latch(folder, name):
    # Only negative evidence. Even an interrupted or malformed marker blocks reuse.
    path = folder / name
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return
    os.close(fd)
    host._sync(path)
    host._sync(folder)


def _observe(row, current, uid):
    """A fresh external head AND its pre-staged local pin are required. No grant writer."""
    folder = _history(row["binding"])
    pin = s.dg(row)
    epoch = row["epoch"]
    check(s.stamp(epoch), "CONTROL_EPOCH")
    with closing_fd(folder) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        entries = set(os.listdir(fd))
        if row["revoked"] is True:
            _latch(folder, "retired")
        check("retired" not in entries and row["revoked"] is False, "CONTROL_RETIRED")
        if (
            row["kill_switch"] is not False
            or row["unresolved"] is not False
            or row["status"] != "CLEARED"
        ):
            _latch(folder, f"hold-{epoch}")
            check(False, "CONTROL_HEAD")
        # No deleting or reusing an old clearance after restart. A higher epoch
        # must be authorized independently, while retirement spans all epochs.
        check(f"clear-{epoch}-{pin}" in entries, "CONTROL_CLEARANCE")
        for entry in entries:
            marker = os.stat(entry, dir_fd=fd, follow_symlinks=False)
            check(
                stat.S_ISREG(marker.st_mode)
                and marker.st_nlink == 1
                and marker.st_size == 0
                and marker.st_uid == os.geteuid()
                and not marker.st_mode & 0o022,
                "CONTROL_MARKER",
            )
            match = re.fullmatch(r"(?:clear-([1-9][0-9]*)-[0-9a-f]{64}|hold-([1-9][0-9]*))", entry)
            check(match is not None, "CONTROL_HISTORY")
            issued, held = match.groups()
            if held is not None:
                check(int(held) < epoch, "CONTROL_HOLD")
            else:
                check(int(issued) < epoch or entry == f"clear-{epoch}-{pin}", "CONTROL_ROLLBACK")
        try:
            _head(row, row["binding"])
            flags = pauses(uid)
            _clear(flags)
            latest = current()
            if latest["revoked"] is True:
                _latch(folder, "retired")
            check(
                pin == s.dg(latest) and os.path.samestat(os.fstat(fd), folder.lstat()),
                "CONTROL_CHANGED",
            )
            return flags
        except Exception:
            _latch(folder, f"hold-{epoch}")
            raise


@contextmanager
def closing_fd(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def answer_one(channel, *, service_uid, current):
    """Observer adapter for one connected local request. Trusted inputs never come from the client.

    current() must read the separately retained, non-rollback decision including an explicit
    clearance epoch. No fallback to a local copy. No paths or commands supplied by the request.
    """
    _peer(channel, service_uid)
    wall, tick = time.time_ns(), time.monotonic_ns()
    query = host._frame(channel, wall + SECOND, 4096)
    check(
        set(query) == {"schema", "binding", "nonce", "until_ns"}
        and query["schema"] == VERSION
        and s.pin(query["nonce"])
        and s.pin(query["binding"])
        and s.stamp(query["until_ns"])
        and query["until_ns"] <= wall + SECOND,
        "CONTROL_QUERY",
    )
    end = query["until_ns"]
    _clock(wall, tick, end)
    row = current()
    check(s.dg(row["binding"]) == query["binding"], "CONTROL_REQUEST")
    binding = row["binding"]
    check(
        binding["service_uid"] == service_uid
        and s.stamp(binding["client_uid"])
        and binding["client_uid"] != service_uid,
        "CONTROL_ACCOUNT",
    )
    flags = _observe(row, current, binding["client_uid"])
    at = _clock(wall, tick, end)
    host._frame(channel, end, 4096, dict(query=s.dg(query), head=row, pauses=flags, at_ns=at))


class Guard:
    """One bounded operation. Any broken check poisons it, including on exceptions."""

    def __init__(self, assignment, channel, extra):
        self.wall, self.tick = time.time_ns(), time.monotonic_ns()
        self.files = _files()
        allocation, p = inspect_rules(self.files)
        self.binding = _binding(assignment, allocation, p)
        self.limit = allocation["register_limits"]["pages"] * host.PAGE
        self.route = p["signing"]["routes"]["progress"]
        self.channel, self.extra = channel, extra
        self.epoch = None
        self.last = self.wall
        self.blocked = False
        self.end = min(
            self.wall + p["deadlines"]["host_timeout_ns"], self.binding["calendar_end_ns"]
        )
        check(self.binding["known_ns"] <= self.wall < self.end, "CONTROL_CALENDAR")
        self()

    def restrict(self, until):
        self.end = min(self.end, until)
        _clock(self.wall, self.tick, self.end)

    def signer(self, channel):
        _peer(channel, 0)
        check(channel.fileno() != self.channel.fileno(), "CONTROL_SIGNER")

    def signed(self, channel, query, state, at):
        self()
        wall, tick = time.time_ns(), time.monotonic_ns()
        end = min(self.end, wall + SECOND, query["until_ns"])
        _clock(wall, tick, end)
        self.signer(channel)
        request = dict(
            schema=VERSION,
            nonce=secrets.token_hex(32),
            principal=self.route["principal"],
            handle=self.route["handle"],
            binding=dict(self.binding),
            head=self.epoch,
            topic=host.proof.VERSION,
            role="progress",
            query=deepcopy(query),
            state=deepcopy(state),
            at_ns=at,
            until_ns=end,
        )
        host._frame(channel, end, self.limit, request)
        reply = host._frame(channel, end, 4096)
        check(
            set(reply) == {"request", "signature"} and reply["request"] == s.dg(request),
            "CONTROL_SIGNER",
        )
        signature = reply["signature"]
        host.proof.trace._verify(
            query["binding"]["public"],
            query,
            host.proof.VERSION,
            "progress",
            state,
            dict(signature=signature, at_ns=at),
            at,
            at,
        )
        self()
        _clock(wall, tick, end)
        return signature

    def __call__(self):
        check(not self.blocked, "CONTROL_STOPPED")
        self.blocked = True
        check(self.extra() is False and _files() == self.files, "CONTROL_CHANGED")
        _peer(self.channel, 0)
        wall, tick = _clock(self.wall, self.tick, self.end), time.monotonic_ns()
        check(wall >= self.last, "CONTROL_TIMEOUT")
        end = min(self.end, wall + SECOND)
        q = dict(
            schema=VERSION, binding=s.dg(self.binding), nonce=secrets.token_hex(32), until_ns=end
        )
        host._frame(self.channel, end, 4096, q)
        reply = host._frame(self.channel, end, 4096)
        now = _clock(wall, tick, end)
        check(
            set(reply) == {"query", "head", "pauses", "at_ns"}
            and reply["query"] == s.dg(q)
            and s.stamp(reply["at_ns"])
            and wall <= reply["at_ns"] <= now,
            "CONTROL_REPLY",
        )
        _clear(reply["pauses"])
        pin = _head(reply["head"], self.binding)
        check(
            self.epoch in (None, pin) and self.extra() is False and _files() == self.files,
            "CONTROL_CHANGED",
        )
        self.last = _clock(wall, tick, end)
        check(self.last >= now, "CONTROL_TIMEOUT")
        _clock(self.wall, self.tick, self.end)
        self.epoch = pin
        self.blocked = False
        return False
