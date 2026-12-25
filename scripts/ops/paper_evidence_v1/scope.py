"""Consume a separately approved generation in the child. Never create or enable one."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from time import time
from scripts.ops.autonomy_control_v1 import steuerung as ctl
from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.offline_flat_originals_v1 import digest, workspace
from . import series


def enrolled(revision):
    marker = ctl.directory / "paper-evidence.json"
    if not os.path.lexists(marker):
        gate = ctl.directory / "enabled.json"
        if os.path.lexists(gate):
            plan = json.loads(ctl.private(gate))
            require(
                not any("evidence_sha256" in entry for entry in plan["releases"].values()),
                "MISSING_SCOPE",
            )
        return None
    raw = ctl.private(marker)
    plan = json.loads(ctl.private(ctl.directory / "enabled.json"))
    release = ctl.permitted(plan, revision)
    require(
        not ctl.paused()
        and release.get("paper_only") is True
        and release["evidence_sha256"] == ctl.sha(raw),
        "INACTIVE",
    )
    from .calendar import verify

    trust = json.loads(raw)
    verify(trust)
    batch = trust["batch"]
    require(
        batch["revision"] == trust["revision"] == revision
        and batch["opens"] <= time() < batch["expires"] <= plan["expires"]
        and batch["slots"] == [1, 2, 4, 5]
        and batch["authority"] == "NONE"
        and trust["receiver_sha256"] == ctl.sha(ctl.private(ctl.receiver / "receiver_host.py")),
        "SCOPE",
    )
    location = Path(trust["series"])
    workspace(location)
    require(not os.path.lexists(location / "closed.json"), "REVIEW_REQUIRED")
    return trust


def check_run(root, run):
    if root != ctl.receiver / "receiver":
        return None
    trust = enrolled(run.sha)
    if trust:
        require(run.manual and run.id == trust["batch"]["run"], "ONE_SERIES")
    return trust


def require_study(queue, run, trust):
    from scripts.ops.scheduled_test_slots_v1 import manual

    with manual._reader(queue) as db:
        row = db.execute(
            "select request_key from manual_requests_v1 where run=?", (run.id,)
        ).fetchone()
        require(
            row and (not row[0].startswith("study:") or trust and trust["batch"]["key"] == row[0]),
            "STUDY_REQUIRED",
        )


def before_child(queue, run, slot):
    trust = check_run(queue.root, run)
    if run.manual and queue.root == ctl.receiver / "receiver":
        require_study(queue, run, trust)
    if trust:
        facts = series.journal(run.id, run.sha, slot)
        series.claim(Path(trust["series"]), trust["batch"], facts, time())
        if slot in (2, 5):
            read_order(trust, facts)


def read_order(trust, facts, *, cold=False):
    from scripts.ops.offline_paper_study_v1 import Release
    from scripts.ops.offline_flat_originals_v1 import checked

    directory = Path(trust["archives"][str(facts["slot"])])
    workspace(directory)
    folder = directory / "requests" / facts["session"]
    grant = json.loads(ctl.private(folder / "release.json"))
    o = grant["order"]
    require(
        o["source"] == "PUBLIC"
        and o["batch"] == trust["batch"]
        and o["plan"] == trust["plans"][str(facts["slot"])]
        and o["lane"] == f"LANE_{facts['slot']}"
        and not os.path.lexists(Path(trust["series"]) / (digest(o) + ".revoked"))
        and o["run"] == facts["run"]
        and o["session"] == facts["session"]
        and o["assignments"] == facts["assignments"]
        and o["journal"] == series.anchor(facts)
        and o["receiver_sha256"] == trust["receiver_sha256"],
        "ORDER",
    )
    rev = trust["revision"]
    release = Release(
        trust["keys"],
        o,
        grant["signatures"],
        series.anchor(facts),
        rev,
        rev,
        receiver=ctl.receiver / "receiver_host.py",
        checkout=Path(trust["checkout"]),
    )
    release.verify(checked(directory / "plan.json", o["plan"]), facts["session"])
    if not cold:
        require(release.current(time()), "EXPIRED")
    return directory, release


@contextmanager
def child(root, revision, lane):
    if root.parent != ctl.receiver / "receiver":
        yield
        return
    trust = enrolled(revision)
    if trust is None and root.name.startswith("scheduled-"):
        from scripts.ops.scheduled_test_slots_v1 import manual
        from scripts.ops.scheduled_test_slots_v1.journal import MANUAL_BASE, Journal

        rid = int(root.name.split("-")[1])
        if rid >= MANUAL_BASE:
            require_study(Journal(root.parent), manual.checked(rid, revision), trust)
    if trust is None:
        yield
        return
    from .host import bind

    slot = int(lane[-1])
    require(lane in ("LANE_2", "LANE_5"), "PAPER_ONLY")
    facts = series.journal(trust["batch"]["run"], revision, slot)
    require(facts["session"] == root.name, "SESSION")
    directory, release = read_order(trust, facts)
    pin = digest(trust)

    def revoked(key):
        return digest(enrolled(revision)) != pin or os.path.lexists(
            Path(trust["series"]) / (key + ".revoked")
        )

    with bind(directory, release, trust=trust, revoked=revoked) as capture:
        yield
        if not capture.frozen and not capture.failed:
            capture.freeze()


def prepare_order(queue, run, slot, cfg, profile, deadline):
    """Expose the exact binding before STARTING. No release can be synthesized here."""
    trust = check_run(queue.root, run)
    if not trust or slot not in (2, 5):
        return
    from hashlib import sha256
    from time import sleep, monotonic
    from scripts.ops.scheduled_test_slots_v1 import host, manual
    from scripts.ops.offline_flat_originals_v1 import retain

    with manual._reader(queue) as db:
        require(manual._read(db, run.id, run.sha) == run, "MANUAL")
        job = queue._verify(db, run)[slot]
    require(job["state"] == "PREPARING", "STATE")
    path = host.profile_path(queue.root / run.session(slot))
    require(path.resolve() == path and host.verify_profile(path, cfg) == profile, "PROFILE")
    config = json.loads(path.read_bytes())
    facts = dict(
        run=run.id,
        source=sha256(run.identity().encode()).hexdigest(),
        revision=run.sha,
        session=job["session"],
        slot=slot,
        surface=job["surface"],
        seconds=job["seconds"],
        profile=profile,
        config=digest(config),
        assignments=digest([config]),
    )
    directory = Path(trust["archives"][str(slot)])
    workspace(directory)
    directory = directory / "requests" / facts["session"]
    retain(
        directory / "request.json",
        dict(facts=facts, journal=series.anchor(facts), batch=trust["batch"], authority="NONE"),
    )
    stop = min(deadline, trust["batch"]["expires"])
    hard = monotonic() + max(0, stop - time())
    while not os.path.lexists(directory / "release.json"):
        require(
            monotonic() < hard and time() < stop and check_run(queue.root, run) == trust,
            "RELEASE_TIMEOUT",
        )
        sleep(min(0.25, max(0, stop - time())))
    require(
        monotonic() < hard and time() < stop and check_run(queue.root, run) == trust,
        "RELEASE_TIMEOUT",
    )
    _, release = read_order(trust, facts)
    require(
        release.order["issued"] >= run.created and host.verify_profile(path, cfg) == profile,
        "STALE",
    )
