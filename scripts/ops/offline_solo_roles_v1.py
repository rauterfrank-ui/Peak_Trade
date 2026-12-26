"""Offline-only role rehearsal for one owner. No operational signatures or grants."""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets

from scripts.ops import offline_paper_study_v1 as study
from src.ops.filegate_recovery_authority_v1 import canonical_json_dumps, is_digest_v1


def _require(ok, reason):
    if not ok:
        raise ValueError(f"SOLO_{reason}")


def _roles(items):
    return (
        type(items) is dict
        and set(items) == set(study.ROLES)
        and all(is_digest_v1(value) for value in items.values())
        and len(set(items.values())) == len(study.ROLES)
    )


def roster(*, owner, revision, plan, keys, programs, starts, expires):
    """Public pins only. Times are whole Unix seconds, with an exclusive end."""
    _require(is_digest_v1(owner) and is_digest_v1(plan), "IDENTITY")
    _require(type(revision) is str and re.fullmatch("[0-9a-f]{40}", revision), "REVISION")
    _require(type(starts) is type(expires) is int and 0 < starts < expires, "WINDOW")
    _require(_roles(keys) and _roles(programs), "ROLES")
    return dict(
        schema="solo.paper.rehearsal.v1",
        owner=owner,
        revision=revision,
        plan=plan,
        keys=keys.copy(),
        programs=programs.copy(),
        starts=starts,
        expires=expires,
        control="SINGLE_OWNER",
        independent_custody=False,
        scope=dict(shadow=[1, 4], paper=[2, 5], arm="wait", action="OBSERVE"),
        automatic_followup=False,
        authority="NONE",
    )


def fingerprint(record):
    return sha256(canonical_json_dumps(record).encode()).hexdigest()


@dataclass(frozen=True)
class Snapshot:
    """Trusted inputs supplied outside the roster. A withdrawn pin is None."""

    active_pin: str | None
    revision: str
    plan: str
    programs: dict
    now: int


def _check(record, pin, state):
    _require(type(state) is Snapshot and state.active_pin == pin, "WITHDRAWN")
    _require(
        state.revision == record["revision"]
        and state.plan == record["plan"]
        and state.programs == record["programs"],
        "CHANGED",
    )
    _require(type(state.now) is int and record["starts"] <= state.now < record["expires"], "TIME")
    return state.now


def validated(record):
    """Return a detached, schema-checked roster and its public fingerprint."""
    record = deepcopy(record)
    fields = ("owner", "revision", "plan", "keys", "programs", "starts", "expires")
    _require(type(record) is dict and set(fields) <= record.keys(), "SCHEMA")
    expected = roster(**{k: record[k] for k in fields})
    pin = fingerprint(expected)
    _require(set(record) == set(expected) and fingerprint(record) == pin, "SCHEMA")
    return record, pin


def rehearse(record, *, snapshot, respond):
    """Probe possession once. The caller supplies independent pins and measured binaries."""
    record, pin = validated(record)
    start = end = _check(record, pin, snapshot())
    body = dict(
        schema="solo.possession.v1",
        authority="NONE",
        challenge=secrets.token_hex(32),
        profile=pin,
    )
    proofs = {}
    for role in study.ROLES:
        payload = dict(body, role=role)
        signature = respond(role, pin, body["challenge"])
        _require(type(signature) is str and re.fullmatch("[a-f0-9]{128}", signature), "PROOF")
        proofs[role] = dict(body=payload, signature=signature)
        previous = end
        end = _check(record, pin, snapshot())
        _require(end >= previous, "CLOCK")
    study._signed(record["keys"], proofs, study.ROLES, body)
    return dict(
        schema="solo.possession_receipt.v1",
        profile=pin,
        started=start,
        ended=end,
        proofs=proofs,
        authority="NONE",
        independent_custody=False,
        automatic_followup=False,
    )
