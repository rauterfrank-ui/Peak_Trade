"""Monitor issuer, independent assessment and expiring research authority."""

from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import double_play_study_control_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, pin, stamp

NS = 10**9


class MissingCheckpoint(FileNotFoundError):
    """Only the external checkpoint file is absent."""


class ExpiredCheckpoint(ValueError):
    """The assessor's verified checkpoint no longer covers the current time."""


class CoverageHold(Exception):
    """The polling receiver may continue independent lanes after requesting renewal."""


def checkpoint(directory, key, packet, ops, now):
    value = directory.unwrap("checkpoints", key, packet)
    require(
        value["study"] == key
        and pin(value["digest"])
        and stamp(value["at_ns"])
        and stamp(value["expires_ns"])
        and value["at_ns"] <= now
        and value["at_ns"] < value["expires_ns"],
        "STUDY_CHECKPOINT_STALE",
    )
    if now >= min(value["expires_ns"], value["at_ns"] + ops["checkpoint_age_s"] * NS):
        raise ExpiredCheckpoint("STUDY_CHECKPOINT_STALE")
    return value["digest"]


def inspect(c, now, *, include_all=False):
    """Read the three originals again. A new request never extends any expiry."""
    rule = study.review.rule(c.p, c.directory, now)
    status = c.directory.get("status", c.key)
    require(digest(status) == c.directory.provenance["status"], "STUDY_STATUS_CHANGED")
    ops = c.cfg["operations"]
    cp = c.checkpoint_packet(c.key)
    require(
        checkpoint(c.directory, c.key, cp, ops, now) == digest(status), "STUDY_CHECKPOINT_CHANGED"
    )
    latest = c.directory.unwrap("checkpoints", c.key, cp)
    require(latest["at_ns"] >= status["known_ns"], "STUDY_CHECKPOINT_ORDER")
    limits = {
        "STATUS": status["expires_ns"],
        "RULE": rule["through_ns"],
        "MANDATE": c.p["request"]["expiry_ns"],
        "CHECKPOINT": min(latest["expires_ns"], latest["at_ns"] + ops["checkpoint_age_s"] * NS),
    }
    return {
        name: dict(
            study=c.key,
            revision=c.cfg["revision"],
            name=name,
            expires_ns=expires,
            terms=rule["guarantee"],
            status=digest(status),
            authority="NONE",
        )
        for name, expires in limits.items()
        if include_all or expires - now <= ops["renew_before_s"] * NS
    }


def refresh(c, now, *, polling=False):
    from scripts.ops.autonomy_control_v1.pruefung import Bridge

    bridge = Bridge(c)
    try:
        notices = inspect(c, now)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        # Even an expired or unavailable proof must remain observable without granting a grace period.
        body = dict(
            study=c.key,
            revision=c.cfg["revision"],
            name="UNVERIFIED",
            rule=c.p["rule"],
            authority="NONE",
        )
        bridge.request("renewal", digest(body), body)
        if polling and isinstance(exc, (MissingCheckpoint, ExpiredCheckpoint)):
            raise CoverageHold from exc
        raise
    for value in notices.values():
        bridge.request("renewal", digest(value), value)
    return notices
