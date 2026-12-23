"""One private peer of rollen.channel. Uses externally approved facts and role services."""

import fcntl
import json
import os
from pathlib import Path
import re
import socket
import time

from src.experiments.double_play_study_trust_v1 import ROLE, DOMAIN
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from scripts.ops.scheduled_test_slots_v1.journal import require
from . import rollen, steuerung as ctl

LIMIT = 16 * 1024 * 1024


def binding(c, role, expires_ns, *, previous=None):
    """Only a proposed scope. A live external authorization is mandatory for every call."""
    require(
        role in rollen.ROLES
        and digest(c.p) == c.key
        and stamp(expires_ns)
        and expires_ns <= c.p["request"]["expiry_ns"]
        and (previous is None or pin(previous)),
        "STUDY_PEER_SCOPE",
    )
    spec = rollen.quelle.m.policy(c.p)
    keys = rollen.partners(c.directory, spec)
    public = (
        spec["source_key"]
        if role == "supplier"
        else (c.directory.keys[role] if role in rollen.PROCESSES else keys[role])
    )
    return dict(
        revision=c.cfg["revision"],
        study=c.key,
        role=role,
        trust=c.directory.identity,
        public=public,
        expires_ns=expires_ns,
        previous=previous,
        authority="NONE",
    )


def _input(b, action, value, now):
    role = b["role"]
    if role in rollen.PROCESSES:
        require(action == "SIGN" and value["trust"] == b["trust"], "STUDY_PEER_SIGNER")
        if role == "supplier":
            require(
                value["schema"]
                in (rollen.quelle.m.supplier.VERSION, "study.role.v2", "study.delivery.v2")
                and value["authority"] == "NONE",
                "STUDY_PEER_SUPPLIER",
            )
        else:
            require(
                value["domain"] == DOMAIN and ROLE[value["group"]] == role and pin(value["key"]),
                "STUDY_PEER_GROUP",
            )
        if "study" in value:
            require(value["study"] == b["study"], "STUDY_PEER_SIGNER")
    else:
        require(action == "FACT", "STUDY_PEER_ACTION")
        fact = value["scope"]
        kind = value["kind"]
        group = kind + str(value["task"]["slot"]) if kind == "basis" else kind
        require(
            fact["study"] == b["study"]
            and fact["trust"] == b["trust"]
            and fact["authority"] == "NONE"
            and rollen.FACTS[group][fact["component"]] == role
            and stamp(value["deadline_ns"])
            and now < value["deadline_ns"],
            "STUDY_PEER_FACT",
        )


def serve(stream, home, scope, *, permitted, resolve, clock=time.time_ns):
    """Serve one inherited connection. Resolve must independently approve the exact payload.

    No key material or signing implementation here. Persist only the binding digest,
    not authority. An identical restart needs fresh permission as well.
    """
    home = Path(home)
    b = dict(scope)
    role = b["role"]
    require(
        home.resolve(strict=True) == home
        and home.is_dir()
        and home.stat().st_uid == os.getuid()
        and not home.stat().st_mode & 0o077
        and stream.family == socket.AF_UNIX
        and stream.type == socket.SOCK_STREAM
        and role in rollen.ROLES
        and set(b)
        == {"study", "role", "public", "trust", "previous", "expires_ns", "authority", "revision"}
        and b["authority"] == "NONE"
        and re.fullmatch("[0-9a-f]{40}", b["revision"])
        and all(pin(b[k]) for k in ("study", "trust", "public"))
        and stamp(b["expires_ns"])
        and (b["previous"] is None or pin(b["previous"])),
        "STUDY_PEER_BINDING",
    )
    path = home / (role + ".json")
    require_nonlive_write_paths_v1(path)
    identity = digest(b)

    def active():
        return permitted(dict(b)) is True and clock() < b["expires_ns"]

    def receive(size, end, *, header=False):
        buf = bytearray()
        while len(buf) < size:
            left = end - time.monotonic()
            require(left > 0, "STUDY_PEER_TIMEOUT")
            stream.settimeout(left)
            try:
                chunk = stream.recv(min(65536, size - len(buf)))
            except TimeoutError:
                if not header or buf:
                    raise ValueError("STUDY_PEER_TIMEOUT") from None
                raise
            if not chunk and not buf and header:
                return None
            require(chunk, "STUDY_PEER_EOF")
            buf.extend(chunk)
        return bytes(buf)

    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = json.loads(ctl.private(path)) if os.path.lexists(path) else None
        if current is not None:
            require(pin(current), "STUDY_PEER_HISTORY")
        require(current == identity or current == b["previous"], "STUDY_PEER_STALE")
        if not active():
            return "STOPPED"
        if current != identity:
            ctl.dump(path, identity)
        require(json.loads(ctl.private(path)) == identity, "STUDY_PEER_HISTORY")
        seen = set()
        while True:
            end = time.monotonic() + 5
            try:
                size = receive(4, end, header=True)
            except TimeoutError:
                if not active():
                    return "STOPPED"
                continue
            if size is None:
                return "STOPPED"
            count = int.from_bytes(size, "big")
            require(0 < count <= LIMIT, "STUDY_PEER_SIZE")
            raw = receive(count, end)
            msg = rollen.quelle.m.market.decode(raw)
            action, value = msg["action"], msg["value"]
            nonce = msg["nonce"]
            require(
                raw == encode(msg)
                and re.fullmatch("[0-9a-f]{32}", nonce)
                and nonce not in seen
                and msg
                == dict(
                    schema="study.role.request.v1",
                    revision=b["revision"],
                    study=b["study"],
                    role=role,
                    authority="NONE",
                    nonce=nonce,
                    action=action,
                    value=value,
                ),
                "STUDY_PEER_REQUEST",
            )
            seen.add(nonce)
            if action == "PERMIT":
                require(value is None, "STUDY_PEER_REQUEST")
                answer = active()
            else:
                require(active(), "STUDY_PEER_PAUSED")
                _input(b, action, value, clock())
                answer = resolve(dict(b), action, json.loads(encode(value)))
                if answer is not None:
                    body = _verify(answer, b["public"])
                    if action == "SIGN":
                        require(encode(body) == encode(value), "STUDY_PEER_RESPONSE")
                    else:
                        require(
                            body
                            == dict(value["scope"], known_ns=body["known_ns"], value=body["value"])
                            and stamp(body["known_ns"])
                            and body["known_ns"] <= clock(),
                            "STUDY_PEER_RESPONSE",
                        )
                require(active(), "STUDY_PEER_PAUSED")
                _input(b, action, value, clock())
            out = encode(dict(request=digest(msg), value=answer))
            left = end - time.monotonic()
            require(len(out) <= LIMIT and left > 0, "STUDY_PEER_REPLY")
            stream.settimeout(left)
            stream.sendall(len(out).to_bytes(4, "big") + out)
            if action == "PERMIT" and not answer:
                return "STOPPED"
    finally:
        os.close(fd)
