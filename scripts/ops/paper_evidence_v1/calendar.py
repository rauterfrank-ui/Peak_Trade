"""Plan immutable manual session names before selection. No jobs or activation."""

from pathlib import Path
import os
import re
from hashlib import sha256
from scripts.ops.scheduled_test_slots_v1.journal import DURATION, MANUAL_BASE, encode, require
from scripts.ops.offline_flat_originals_v1 import digest, checked, workspace, retain


def reserved(key, revision):
    require(
        re.fullmatch(r"study:[a-zA-Z0-9._-]{16,56}", key)
        and re.fullmatch("[a-f0-9]{40}", revision),
        "RESERVATION",
    )
    raw = encode(dict(schema="paper.reservation.v1", revision=revision, key=key))
    return MANUAL_BASE + int(sha256(raw.encode()).hexdigest()[:13], 16)


def calendar(revision, development, comparison, replication):
    phases = dict(development=development, comparison=comparison, replication=replication)
    keys = [key for phase in phases.values() for key in phase]
    runs = [reserved(k, revision) for k in keys]
    require(
        len(development) >= 3
        and min(len(comparison), len(replication)) >= 2
        and len(set(runs)) == len(keys),
        "CALENDAR",
    )
    return {
        str(slot): {
            phase: [f"scheduled-{reserved(k, revision)}-s{slot}" for k in names]
            for phase, names in phases.items()
        }
        for slot in (2, 5)
    }


def verify(trust):
    from scripts.ops import offline_paper_study_v1 as study

    batch = trust["batch"]
    keys = trust["keys"]
    schedule = trust["calendar"]
    require(
        set(keys) == set(study.ROLES)
        and len(set(keys.values())) == 3
        and all(study.is_digest_v1(k) for k in keys.values())
        and set(schedule) == {"development", "comparison", "replication"}
        and batch["key"] in sum(schedule.values(), [])
        and reserved(batch["key"], trust["revision"]) == batch["run"]
        and batch["slots"] == [1, 2, 4, 5]
        and batch["authority"] == "NONE"
        and batch["revision"] == trust["revision"]
        and batch["opens"] < batch["expires"] <= trust["shutdown"] <= trust["review_at"]
        and set(trust["shadow"]) == {"1", "4"}
        and all(0 < x["gap"] <= x["duration"] < 7200 for x in trust["shadow"].values())
        and trust["automatic_followup"] is False,
        "SCHEDULE",
    )
    expected = calendar(trust["revision"], **schedule)
    body = {k: v for k, v in trust.items() if k != "signatures"}
    study._signed(keys, trust["signatures"], ("mandate", "reviewer"), body)
    from . import registration
    from math import isfinite

    require(
        all(
            type(x) is int and x > 0 and isfinite(x)
            for x in (batch["opens"], batch["expires"], trust["shutdown"], trust["review_at"])
        )
        and study.is_digest_v1(trust["receiver_sha256"])
        and Path(trust["checkout"]).is_absolute()
        and all(
            type(x["duration"]) is int
            and type(x["gap"]) in (int, float)
            and x["duration"] < batch["expires"] - batch["opens"]
            for x in trust["shadow"].values()
        ),
        "TIME",
    )
    require_series_window(trust, batch["opens"])
    registration.verify(trust, expected)
    return batch


def require_series_window(trust, requested):
    """Check a verified calendar at opening and again at the actual request time.

    All margins are whole seconds from the signed calendar. The receiver may
    dispatch up to its admission deadline. The four slots run concurrently.
    """
    from scripts.ops.scheduled_test_slots_v1.journal import DURATION, RECEIVER_MAX_AGE_S
    from math import isfinite

    batch = trust["batch"]
    timing = trust.get("timing")
    require(
        type(timing) is dict
        and set(timing) == {"startup", "closeout", "stop_reserve"}
        and all(type(v) is int and v > 0 for v in timing.values())
        and type(requested) in (float, int)
        and isfinite(requested)
        and batch["opens"] <= requested,
        "TIMING",
    )
    latest_finish = requested + RECEIVER_MAX_AGE_S + timing["startup"] + DURATION
    require(
        all(v["duration"] + timing["startup"] < DURATION for v in trust["shadow"].values())
        and latest_finish + timing["closeout"] <= batch["expires"]
        and batch["expires"] + timing["stop_reserve"] <= trust["shutdown"],
        "SERIES_WINDOW",
    )


def item(trust, raw):
    from scripts.ops import offline_paper_study_v1 as study

    release = trust["package"]
    require(
        set(release) == {"path", "digest", "from", "paper_only"}
        and release["paper_only"] is True
        and Path(release["path"]).is_absolute()
        and all(study.is_digest_v1(release[k]) for k in ("from", "digest")),
        "PACKAGE",
    )
    return dict(release, evidence_sha256=sha256(raw).hexdigest())


def stage(root, trust, release, *, anchors):
    """Only return inert configuration for separate operator review."""
    workspace(root)
    require(
        trust["keys"] == anchors and release == trust["package"] and root == Path(trust["preview"]),
        "ANCHORS",
    )
    verify(trust)
    import json

    raw = json.dumps(trust, sort_keys=True, indent=2).encode()
    return retain(
        root / "preview.json",
        dict(trust=trust, release=item(trust, raw), authority="NONE"),
    )


def close(root, batch):
    """Seal partial series as well. No missing slot may be counted as complete."""
    from . import series

    workspace(root)
    retain(root / "batch.json", batch)
    key = series.stop(root, batch)
    sources = {}
    for slot in (1, 2, 4, 5):
        path = root / f"slot-{slot}" / "source.json"
        if os.path.lexists(path):
            from scripts.ops.offline_flat_originals_v1 import study

            row = study.read_v1(path)
            require(
                row["slot"] == slot
                and row["run"] == batch["run"]
                and row["revision"] == batch["revision"]
                and row["session"] == f"scheduled-{batch['run']}-s{slot}",
                "SOURCE",
            )
            sources[str(slot)] = digest(row)
    return retain(
        root / "inventory.json",
        dict(
            closed=key,
            claims=sources,
            all_claimed=len(sources) == 4,
            status="LEARNING_REVIEW_REQUIRED",
            automatic_followup=False,
            authority="NONE",
        ),
    )


def paper_window(start, duration, booked):
    """Report exactly the interval tested by the signed Paper coverage check."""
    from .series import window_points

    measured = window_points(start, duration, booked)
    require(measured, "INCOMPLETE")
    times = [start, *measured, start + duration]
    return dict(
        start=start,
        end=times[-1],
        count=len(measured),
        first_booked=measured[0],
        last_booked=measured[-1],
        after_window=sum(t > times[-1] for t in booked),
        max_gap=max(b - a for a, b in zip(times, times[1:])),
    )


def shadow_window(folder, facts, duration, gap):
    """Cold gap check after normal bundle verification. No credit before append."""
    import json
    from math import isfinite

    start_raw = (folder / "measurement-start.json").read_bytes()
    start = json.loads(start_raw)
    end = json.loads((folder / "measurement-end.json").read_bytes())
    manifest = json.loads((folder / "session_manifest.json").read_bytes())
    timing = json.loads((folder / "planned_actual_timestamps.json").read_bytes())
    t = start["started_at"]
    opened = timing["started_wall"]
    expires = timing["expires_at"]

    def finite(*values):
        return all(type(x) in (float, int) and isfinite(x) for x in values)

    require(
        facts["slot"] in (1, 4)
        and manifest["session_id"] == start["session"] == facts["session"]
        and manifest["lane_id"] == start["lane"] == f"LANE_{facts['slot']}"
        and manifest["venue_instrument_id"] == start["instrument"]
        and manifest["canonical_instrument_id"]
        and start["revision"] == facts["revision"]
        and start["authority"] == end["authority"] == "NONE"
        and end["start"] == sha256(start_raw).hexdigest()
        and end["status"] == "DATA_AUDIT_REQUIRED"
        and finite(
            gap,
            duration,
            t,
            start["mono"],
            facts["dispatch"],
            opened,
            timing["earliest_start"],
            expires,
            end["hard_end"],
            end["ended_at"],
            end["elapsed"],
        )
        and 0 < gap <= duration < DURATION
        and timing["planned_duration_seconds"] == facts["seconds"] == DURATION
        and max(facts["dispatch"], timing["earliest_start"]) <= opened <= t
        and end["hard_end"] <= opened + DURATION
        and duration <= end["elapsed"] <= min(end["hard_end"], end["ended_at"], expires) - t,
        "CLOCK",
    )
    ledger = sha256()
    first = last = None
    after = 0
    largest = 0
    previous = t
    count = 0
    with (folder / "market_data_sequence.jsonl").open("rb") as stream:
        for i, raw in enumerate(stream):
            ledger.update(raw)
            row = json.loads(raw)
            stamp = row["receive_ts_unix"]
            require(
                raw.endswith(b"\n")
                and row["venue_instrument_id"] == start["instrument"]
                and row["canonical_instrument_id"] == manifest["canonical_instrument_id"]
                and type(row["sequence"]) is int
                and row["sequence"] == i + 1
                and finite(stamp, row["mid_price"], row["event_ts_unix"])
                and 0 < row["mid_price"]
                and row["event_ts_unix"] > 0
                and opened <= stamp <= end["ended_at"],
                "MARKET",
            )
            require(last is None or stamp >= last, "CLOCK")
            last = stamp
            if i == 0:
                require(sha256(raw).hexdigest() == start["source"] and stamp <= t, "FIRST")
            elif stamp <= t + duration:
                require(0 <= stamp - previous <= gap, "GAP")
                if first is None:
                    first = stamp
                largest = max(largest, stamp - previous)
                previous = stamp
                count += 1
            else:
                after += 1
    require(count and 0 <= t + duration - previous <= gap, "INCOMPLETE")
    return dict(
        start=t,
        end=t + duration,
        elapsed=end["elapsed"],
        duration=duration,
        count=count,
        first_received=first,
        last_received=previous,
        after_window=after,
        market_sha256=ledger.hexdigest(),
        hard_end=min(end["hard_end"], expires),
        instrument=start["instrument"],
        max_gap=max(largest, t + duration - previous),
        authority="NONE",
    )


def closed_inventory(trust, *, anchors, preview_pin):
    """Require the original calendar, shutdown, markers and all four claims."""
    from time import time
    from . import maintenance, handover

    maintenance.stopped()
    batch = verify(trust)
    require(
        trust["keys"] == anchors
        and checked(Path(trust["preview"]) / "preview.json", preview_pin)["trust"] == trust,
        "ANCHORS",
    )
    require(time() >= trust["review_at"], "REVIEW")
    root = Path(trust["series"])
    inventory = checked(root / "inventory.json", close(root, batch))
    require(inventory["all_claimed"], "PARTIAL")
    checked(
        root / "shutdown.json",
        digest(
            dict(
                inventory=digest(inventory),
                markers={k: sha256(v).hexdigest() for k, v in handover.markers(trust).items()},
                series=digest(trust),
                authority="NONE",
                automatic_followup=False,
            )
        ),
    )
    for k, v in handover.markers(trust).items():
        require(maintenance._file(root / "shutdown" / k) == v, "ARCHIVE")
    return inventory


def review(trust, certificates, *, anchors, preview_pin, training=None):
    """One cold four-slot report. Missing or partial runs remain closed."""
    from . import maintenance, audit, scope, handover, replay, supervisor
    from scripts.ops.scheduled_test_slots_v1 import host, manual
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

    require(set(certificates) == {"2", "5"}, "REVIEW")
    inventory = closed_inventory(trust, anchors=anchors, preview_pin=preview_pin)
    batch = trust["batch"]
    root = Path(trust["series"])
    require(not os.path.lexists(root / "excluded.json"), "REVIEW")
    report = {}
    with manual._reader(manual.Journal(manual.BASE / "receiver")) as db:
        run = manual._read(db, batch["run"], batch["revision"])
        require_series_window(trust, run.created)
        handoff = supervisor.audit_handoff(trust, run, preview_pin)
        jobs = manual.Journal._verify(db, run)
        for label, pin in inventory["claims"].items():
            slot = int(label)
            row = jobs[slot]
            facts = checked(root / f"slot-{slot}" / "source.json", pin)
            require(row["state"] == "RETURNED" and row["session"] == facts["session"], "TERMINAL")
            handover.verify_dispatch(db, run, row, facts)
            import json

            info = json.loads(row["binding"])
            path = manual.BASE / "receiver" / row["session"]
            status = host.read_completion(
                slot, path, info["config"], run.sha, info["profile_digest"], info["dispatch_at"]
            )
            require(
                status == row["reason"]
                and facts["dispatch"] == info["dispatch_at"]
                and facts["profile"] == info["profile_digest"],
                "JOB",
            )
            if slot in (1, 4):
                report[label] = shadow_window(
                    shadow_evidence(path, slot), facts, **trust["shadow"][label]
                )
                report[label]["terminal"] = status
                require(report[label]["end"] <= batch["expires"], "EXPIRED")
            else:
                folder, release = scope.read_order(trust, facts, cold=True)
                location = folder / "capture" / digest(release.order)
                cert = checked(location / "host.json", certificates[label])
                require(
                    audit.certify(
                        folder,
                        release,
                        cert["request"],
                        signatures=cert["signatures"],
                        end_signatures=cert["end_signatures"],
                        account_root=path,
                    )
                    == certificates[label],
                    "CERT",
                )
                o = release.order
                body = checked(location / "closure-request.json", cert["request"])
                start = body["start"]["wall"]
                points, _ = audit.study._points(location, body["completion"])
                entry = next(e for e in trust["candidates"][label] if e["plan"] == o["plan"])
                learning = None
                if batch["key"] in trust["calendar"]["development"]:
                    require(cert["host_fills"] == 0 and not cert["open_position"], "OBSERVATION")
                    learning = replay.observation(folder, release, certificates[label], path, entry)
                report[label] = dict(
                    **paper_window(start, o["duration"], [x["booked"] for x in points]),
                    elapsed=body["audit"]["elapsed"],
                    plan=o["plan"],
                    learning=learning,
                    certificate=certificates[label],
                    measured_fills=cert["host_fills"],
                    measured_open=cert["open_position"],
                    terminal=status,
                    final_receipt=sha256((path / "closeout.json").read_bytes()).hexdigest(),
                )
    maintenance.stopped()
    pin = retain(
        root / "review.json",
        dict(
            inventory=digest(inventory),
            slots=report,
            handoff=handoff,
            authority="NONE",
            automatic_followup=False,
            status="LEARNING_REVIEW_REQUIRED",
        ),
    )
    if training is not None:
        from scripts.ops.solo_paper_v1.training import advance

        advance(training, dict(preview=trust["preview"], pin=preview_pin, review=pin))
    return pin
