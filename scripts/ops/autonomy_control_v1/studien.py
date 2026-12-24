"""Approved, prospective study scheduling. No original IDs, signatures or fills are generated."""

from __future__ import annotations
import fcntl
import json
import os
from pathlib import Path
import time

from scripts.ops.autonomy_control_v1 import steuerung as ctl, ressourcen
from src.experiments.double_play_study_frame_v4 import finish_reserve
from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require, encode
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, read, pin
from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

NS = 10**9


def enrollment(journal, revision):
    """The operator's pinned release can only narrow an explicit Paper selection."""
    if journal.root != ctl.receiver / "receiver":
        return None
    gate = ctl.directory / "enabled.json"
    mandatory = os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
    if not os.path.lexists(gate):
        require(not mandatory, "APPROVAL_WITHDRAWN")
        return None
    plan = json.loads(ctl.private(gate))
    release = ctl.permitted(plan, revision)
    if not release.get("paper_only"):
        require(not mandatory and "study" not in release, "STUDY_SCOPE")
        return None
    data = ctl.payload(Path(release["path"]))
    require(
        not ctl.paused()
        and ctl.fingerprint(data) == release["digest"]
        and all(data[k] == v for k, v in ctl.deployed().items()),
        "STUDY_RELEASE",
    )
    selected = ctl.slot_binding(data["active-slots.json"], revision)
    require(3 not in selected, "PAPER_PLAN")
    development = b"entwicklungsbetrieb.poll(" in data.get("receiver_host.py", b"")
    require(development == ("development" in release), "DEVELOPMENT_SCOPE")
    collection = b"erhebung.poll(" in data.get("receiver_host.py", b"")
    require(
        collection == ("collection" in release)
        and collection == (os.environ.get("PEAK_TRADE_COLLECTION_ONLY") == "1"),
        "COLLECTION_SCOPE",
    )
    if collection:
        from . import erhebung

        require(mandatory, "COLLECTION_HOST")
        return erhebung.manifest(release, revision, selected)
    if development:
        require(
            os.environ.get("PEAK_TRADE_DEVELOPMENT_ONLY") == "1" and mandatory, "DEVELOPMENT_HOST"
        )
        from .entwicklungsbetrieb import approved

        return approved(release, revision, selected)
    if "study" not in release:
        return None
    require({4, 5}.issubset(selected), "STUDY_SLOTS")
    binding = release["study"]
    raw = ctl.private(Path(binding["path"]))
    require(ctl.sha(raw) == binding["digest"], "STUDY_MANIFEST")
    cfg = json.loads(raw)
    require(cfg["revision"] == revision and cfg["authority"] == "NONE", "STUDY_MANIFEST")
    from scripts.ops.autonomy_control_v1 import betrieb

    require(isinstance(cfg.get("operations"), dict), "STUDY_OPERATIONS")
    campaign = Campaign(cfg, journal.root)
    study.originals.limits(campaign.p)
    require(study.originals.provenance.active(campaign.p), "STUDY_PROVENANCE_REQUIRED")
    # Only an already committed legacy campaign may use the old release.
    # Transport replays without a release remain available to their readers.
    if not study.originals.frames.active(campaign.p):
        require(campaign.snapshot() is not None, "STUDY_PAPER_MODEL_REQUIRED")
    if "timing" in campaign.p["originals"]:
        from scripts.ops.autonomy_control_v1.paket import study_wait_adapter

        adapter = data["receiver_host.py"]
        require(study_wait_adapter(adapter, require) == adapter, "STUDY_RECEIVER_VERSION")
    from . import eignung, quelle

    if quelle.enabled(campaign) and campaign.snapshot() is None:
        eignung.assess_load(campaign.directory, cfg, campaign.p)
    betrieb.validate(campaign)
    return campaign


def require_drained(journal, revision):
    """The controller may inspect the old release. Only its receiver can retire work."""
    c = enrollment(journal, revision)
    require(c is not None, "STUDY_RELEASE")
    ack = c.snapshot()
    require(ack is None or ack["step"] in study.CLOSED, "STUDY_REVISION_PENDING")
    require(ressourcen.inspect(c, check_released=True) == "RELEASED", "STUDY_BUDGET_PENDING")


def retire_expired(journal, revision):
    """Never register a program, start a successor or accept measurements on a stale revision."""
    if journal.root != ctl.receiver / "receiver" or not os.path.lexists(
        ctl.directory / "enabled.json"
    ):
        return
    c = enrollment(journal, revision)
    if c is None:
        return
    ack = c.snapshot()
    if ack is None:
        return
    if ack["step"] not in study.CLOSED:
        if study.registration.time_ns() < ack["task"]["end_ns"]:
            return
        ctl.idle()
        require(not ctl.paused(), "LOCAL_PAUSE")
        study.expire_revision(c.root, c.key, ack["head"], c.directory)
        closed = c.snapshot()
        from scripts.ops.autonomy_control_v1 import lieferungen

        deliveries = lieferungen.close(c, closed)
        if "timing" in c.p.get("originals", {}):
            lieferungen.reconcile(c, closed, deliveries)
        require(
            closed["step"] == "STOP" and closed["diagnosis"]["parent"] == ack["head"],
            "STUDY_RETIRE_READBACK",
        )
    ctl.idle()
    require(ressourcen.inspect(c, commit=True, release=True) == "RELEASED", "STUDY_BUDGET_BUSY")


def fresh_measurements(program, cutoff):
    """Admission boundary for a new prospective series. Historical training remains labelled."""
    request = program["request"]
    require(
        type(cutoff) is int
        and cutoff > 0
        and request["issued_ns"] >= cutoff
        and all(
            w["start_ns"] >= cutoff and c["shadow"]["start_ns"] >= cutoff
            for w, c in zip(request["windows"], program["calendar"], strict=True)
        ),
        "STUDY_OLD_GENERATION",
    )


def active_paper(receiver):
    """The host and its child inherit the exclusive lock until both exit."""
    try:
        stream = (receiver / "slot-5.lock").open("rb")
    except FileNotFoundError:
        return False
    with stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


class Campaign:
    def __init__(self, cfg, receiver):
        self.cfg = cfg
        self.root = Path(cfg["root"])
        self.key = cfg["program"]
        require(pin(self.key), "STUDY_PIN")

        def checkpoint(key):
            # External retention is independent of the study journal and its inbox.
            path = Path(cfg["checkpoints"]) / (key + ".json")
            from src.experiments.double_play_study_sources_v1 import raw

            try:
                return json.loads(raw(path))
            except FileNotFoundError as exc:
                if (
                    os.path.lexists(path)
                    or not path.parent.is_dir()
                    or path.parent.resolve() != path.parent
                ):
                    raise
                from scripts.ops.autonomy_control_v1.deckung import MissingCheckpoint

                raise MissingCheckpoint("STUDY_CHECKPOINT_MISSING") from exc

        self.checkpoint_packet = checkpoint

        def current(key):
            packet = checkpoint(key)
            if "operations" in cfg:
                from scripts.ops.autonomy_control_v1 import deckung

                return deckung.checkpoint(
                    self.directory, key, packet, cfg["operations"], study.registration.time_ns()
                )
            return packet["digest"]

        self.directory = VerifiedDirectory(
            cfg["owner"], receiver, cfg["inbox"], keys=cfg["keys"], checkpoint=current
        )
        for folder in (
            self.directory.owner,
            self.directory.receiver,
            self.directory.inbox,
            self.root,
            Path(cfg["requests"]),
        ):
            cp = Path(cfg["checkpoints"])
            require(
                cp.is_dir()
                and cp.resolve() == cp
                and not (cp.is_relative_to(folder) or folder.is_relative_to(cp)),
                "STUDY_CHECKPOINT_SCOPE",
            )
        box = Path(cfg["requests"])
        require(
            box.is_dir()
            and box.resolve() == box
            and all(
                not (box.is_relative_to(f) or f.is_relative_to(box))
                for f in (
                    self.directory.owner,
                    self.directory.receiver,
                    self.directory.inbox,
                    self.root,
                )
            ),
            "STUDY_MAILBOX_SCOPE",
        )
        self.load()
        if cfg.get("followups"):
            from scripts.ops.autonomy_control_v1.folge import restore

            restore(self)

    def load(self):
        previous = getattr(self, "p", {})
        pinned = study.originals.provenance.active(previous)
        self.signed = self.directory.get("programs", self.key)
        self.p = read(self.signed, self.key)
        require(
            not pinned or study.originals.provenance.active(self.p), "STUDY_PROVENANCE_DOWNGRADE"
        )
        if pinned and "operations" in self.cfg and digest(previous) != self.key:
            require(study.originals.frames.active(self.p), "STUDY_PAPER_MODEL_REQUIRED")
        if study.originals.frames.active(previous):
            study.originals.successor(previous, self.p)
        if "originals" in self.p:
            study.originals.limits(self.p)
        if "measurement_from_ns" in self.cfg:
            fresh_measurements(self.p, self.cfg["measurement_from_ns"])
        if "operations" in self.cfg:
            from scripts.ops.autonomy_control_v1.termine import calendar

            self.schedule = calendar(
                self.p, self.cfg["operations"], timeout=self.cfg.get("timeout")
            )
        rule = self.directory.get("rules", self.p["rule"])
        require(read(rule, self.p["rule"])["revision"] == self.cfg["revision"], "STUDY_REVISION")

    def snapshot(self):
        if not (self.root / "study-v1.sqlite").exists():
            return None
        with study.store.reader(self.root) as db:
            state, panel = study._resume(db, self.key, loop)
            if state is None:
                return None
            require(state["trust"] == self.directory.identity, "STUDY_TRUST")
            study.originals.audit(db, self.p, self.directory)
            return study._view(self.p, state, panel, study.registration.time_ns())

    def advance(self, expected):
        if (
            expected is None
            and "operations" in self.cfg
            and study.originals.provenance.active(self.p)
        ):
            # Also check a lost journal after enrollment and freshly signed successors.
            require(study.originals.frames.active(self.p), "STUDY_PAPER_MODEL_REQUIRED")
            from . import eignung, quelle

            if quelle.enabled(self):
                eignung.policy(self.cfg)
            self.require_timing()
        return loop.study_step(
            self.root, expected=expected, trusted_program=self.key, directory=self.directory
        )

    def require_timing(self, *, create=False):
        from scripts.ops.autonomy_control_v1.termine import local

        if local(self.cfg["operations"]):
            from scripts.ops.autonomy_control_v1 import lieferungen

            from src.experiments.double_play_study_measurement_v1 import policy

            policy(self.p)
            lieferungen.prospect(self, create=create)

    def admit_new(self):
        if "operations" in self.cfg and study.originals.frames.active(self.p):
            self.require_timing(create=True)
            study.originals.limits(self.p)
            rule = study.review.rule(self.p, self.directory, study.registration.time_ns())
            study.originals.frames.validate(self.p, rule)
        ressourcen.admit(self)

    def progress(self, *, session=None, recovery=False, polling=False, continuation=False):
        """Read the real clock and durable input queue. Never replay a Paper event here."""
        ack = self.snapshot()
        if continuation:
            require(ack and ack["step"] not in study.CLOSED, "STUDY_CONTINUATION")
        if recovery and (not ack or ack["step"] in study.CLOSED or ack["step"] == "REGISTER"):
            return ack
        # Before expiry require current authority. After expiry the existing
        # journal transition must be able to record the unmeasured gap even
        # when the checkpoint is gone. It rejects every late measurement.
        if "operations" in self.cfg and (
            not ack or (ack["task"] and study.registration.time_ns() < ack["task"]["end_ns"])
        ):
            from scripts.ops.autonomy_control_v1 import deckung

            deckung.refresh(self, study.registration.time_ns(), polling=polling)
        if ack is None:
            self.admit_new()
            ack = self.advance(None)
        for _ in range(8):
            if recovery and ack["step"] in ("REGISTER", "SHADOW_BIND", "PAPER_BIND"):
                break
            task = ack["task"]
            if not task or (not task["due"] and study.registration.time_ns() < task["end_ns"]):
                break
            if ack["step"] in ("SHADOW_BIND", "PAPER_BIND") and task["due"]:
                if session is None:
                    break
                incoming = self.directory.feed(dict(head=ack["head"]), None)
                if incoming is None:
                    break
                value = read(incoming, incoming["sha256"])
                selected = value["data"]["selection"]["body"]
                require(
                    selected["session"] == session and selected["slot"] == task["slot"],
                    "STUDY_WRONG_SESSION",
                )
            if ack["step"] in ("REVIEW", "PAPER_EVENT") and active_paper(self.directory.receiver):
                break
            if ack["step"] == "REVIEW" and task["due"]:
                from scripts.ops.autonomy_control_v1.pruefung import Bridge

                # Recover a lost notification from the durable report after a crash.
                Bridge(self).notify("VERIFY", ack["head"])
            if ack["step"] == "PAPER_EVENT":
                # Sole writer while the regular Paper observer is attached.
                if study.registration.time_ns() >= task["end_ns"]:
                    ack = self.advance(ack["head"])
                break
            if ack["witness_before_ns"] and ack["step"] == "SHADOW_OUTCOME" and task["due"]:
                from scripts.ops.autonomy_control_v1.pruefung import Bridge

                if self.directory.get("witnesses", ack["head"], optional=True) is None:
                    if study.registration.time_ns() >= ack["witness_before_ns"]:
                        return self.advance(ack["head"])
                    Bridge(self).notify("VERIFY", ack["head"])
                    break
            if task["due"] and ack["step"] in (
                "SHADOW_BIND",
                "PAPER_BIND",
                "SHADOW_COMMIT",
                "SHADOW_OUTCOME",
            ):
                from scripts.ops.autonomy_control_v1.pruefung import Bridge

                bridge = Bridge(self)
                if ack["step"] == "SHADOW_OUTCOME" and study.originals.provenance.active(self.p):
                    # The normal 7200-second observation is not a late mailbox reply.
                    session_id = ack["context"]["selection"]["body"]["session"]
                    if not study.originals.provenance.finished(
                        self.directory.receiver / session_id,
                        self.p["originals"]["shadow_bytes"],
                        study.registration.time_ns(),
                    ):
                        break
                if ack["step"].startswith("SHADOW") and ack["step"] != "SHADOW_BIND":
                    bridge.request(
                        "shadow",
                        ack["head"],
                        dict(
                            task=task,
                            session=ack["context"]["selection"]["body"]["session"],
                            head=ack["head"],
                        ),
                    )
                if not bridge.attest(ack["head"]):
                    break
            before = ack["head"]
            ack = self.advance(before)
            if ack["head"] == before or ack["step"] == "SHADOW_COMMIT" and session is not None:
                break
        if recovery:
            return ack
        if ack["step"] in study.CLOSED and session is None and "operations" in self.cfg:
            if active_paper(self.directory.receiver):
                return ack
            from scripts.ops.autonomy_control_v1 import lieferungen

            ack = dict(ack, deliveries=lieferungen.close(self, ack))
            if "timing" in self.p.get("originals", {}):
                ack = dict(ack, acceptance=lieferungen.reconcile(self, ack, ack["deliveries"]))
            require(
                ressourcen.inspect(self, commit=True, release=True) == "RELEASED",
                "STUDY_BUDGET_BUSY",
            )
        if continuation:
            return ack
        if ack["step"] in study.CLOSED and self.cfg.get("followups") and session is None:
            from scripts.ops.autonomy_control_v1.folge import follow

            status, child = follow(self, ack)
            if child is None:
                if status in (
                    "SUITABILITY_HOLD",
                    "WAIT_ORIGINAL_WINDOWS",
                    "WAIT_MANDATE",
                    "WAIT_WITHDRAWAL",
                    "WAIT_ISSUANCE",
                    "WAIT_COVERAGE",
                    "WAIT_RESOURCES",
                ):
                    from scripts.ops.autonomy_control_v1.folge import note_wait

                    note_wait(self, ack, status)
                return dict(ack, followup=status)
            self.key = child
            self.load()
            existing = self.snapshot()
            if existing:
                return existing
            if "operations" in self.cfg:
                from scripts.ops.autonomy_control_v1 import deckung

                deckung.refresh(self, study.registration.time_ns(), polling=polling)
            self.admit_new()
            return self.advance(None)
        return ack

    def choose(self, ack, run, now, deadline, *, reject=None):
        def refused(reason):
            if reject is not None:
                reject(reason)

        task = ack["task"]
        if not task or not task["due"] or task["step"] not in ("SHADOW_BIND", "PAPER_BIND"):
            return None
        slot = task["slot"]
        require(
            not run.manual
            and run.sha == self.cfg["revision"]
            and slot in (4, 5)
            and task["step"] == ("SHADOW_BIND" if slot == 4 else "PAPER_BIND"),
            "STUDY_RUN",
        )
        block = task["block"]
        w = (
            self.p["calendar"][block]["shadow"]
            if slot == 4
            else self.p["request"]["windows"][block]
        )
        require(w == task["window"], "STUDY_WINDOW")
        if not (w["start_ns"] <= run.created * NS <= now < min(deadline * NS, w["end_ns"])):
            return refused("OUTSIDE_WINDOW")
        if (
            now + DURATION * NS + finish_reserve(self.p, slot, self.cfg.get("timeout"))
            > w["end_ns"]
        ):
            return refused("FINISH_RESERVE")
        if study.originals.provenance.active(self.p):
            try:
                basis = study.originals.provenance.fetch(self.directory, self.p, task, "basis")
            except FileNotFoundError:
                return refused("BASIS_MISSING")
            except (ValueError, TypeError, KeyError, OSError):
                refused("BASIS_INVALID")
                raise
            if "timing" in self.p["originals"]:
                self.require_timing()
                if slot == 4:
                    last = study.originals.timing.shadow_limit(self.p, basis)
                    row = self.schedule[2 * block]
                    if (
                        now + self.cfg["operations"]["preparation_s"] * NS + row["dispatch_ns"]
                        > last
                    ):
                        return refused("SHADOW_WITNESS_MARGIN")
            if basis["published_ns"] >= (now if run.research else run.created * NS):
                return refused("BASIS_LATE")
        if slot == 5:
            item = self.p["calendar"][block]
            due = study.effect.ns(item["funding_due"])
            end = study.effect.ns(item["end"])
            if study.originals.provenance.active(self.p):
                from scripts.ops.autonomy_control_v1.termine import paper_bounds

                earliest, registered = paper_bounds(
                    self.p, item, w, DURATION * NS, timeout=self.cfg.get("timeout")
                )
                if not earliest <= now <= registered < deadline * NS:
                    return refused("REGISTRATION_WINDOW")
            require(now < due < end < w["end_ns"], "STUDY_FUNDING")
            if end > now + DURATION * NS:
                return refused("END_UNREACHABLE")
        if "operations" in self.cfg:
            from scripts.ops.autonomy_control_v1.termine import check_run

            if not check_run(self, task, run, now, deadline):
                return refused("DELIVERY_MARGIN")
            if ressourcen.inspect(self, commit=True) != "OK":
                return refused("RESOURCES")
        return dict(
            study=self.key,
            block=block,
            slot=slot,
            window=digest(w),
            revision=run.sha,
            identity=run.identity(),
            end_ns=w["end_ns"],
            **({"signal": "study_clock_v1"} if run.research else {}),
        )


def selection(slots, held):
    if held and held.get("signal") == "collection_v1":
        require(held["slot"] == 2 and slots == [2], "COLLECTION_SCOPE")
        return [2]
    if held and held.get("signal") == "development_v1":
        require(held["slot"] in (1, 2) and slots in ([1, 2], [held["slot"]]), "DEVELOPMENT_SCOPE")
        return [held["slot"]]
    if held and held.get("signal") == "study_clock_v1":
        require(3 not in slots and held["slot"] in slots and held["slot"] in (4, 5), "STUDY_SCOPE")
        return [held["slot"]]
    require(3 not in slots and (not held or held["slot"] in slots), "STUDY_SCOPE")
    return [s for s in slots if s in (1, 2) or (held and held["slot"] == s)]


def replacement(db, prior, run, record):
    """Keep both original identities. Only a never-prepared, expired delivery is replaceable."""
    db.execute("""CREATE TABLE IF NOT EXISTS study_replacements_v1(
        run INTEGER PRIMARY KEY,prior INTEGER UNIQUE NOT NULL REFERENCES study_slots_v1(run),
        binding TEXT NOT NULL)""")
    existing = db.execute(
        "SELECT run,binding FROM study_replacements_v1 WHERE prior=?", (prior[0],)
    ).fetchone()
    if existing is not None:
        if existing[0] != run.id:
            return False
        require(existing[1] == encode(record), "STUDY_RESERVATION_CHANGED")
        return True
    source = json.loads(prior[1])
    require(source == dict(record, identity=source["identity"]), "STUDY_WINDOW_CHANGED")
    slot = record["slot"]
    job = db.execute(
        """SELECT r.source,r.deadline,j.binding,j.state,j.reason,j.updated
        FROM runs r JOIN jobs j ON j.run=r.id WHERE r.id=? AND j.slot=?""",
        (prior[0], slot),
    ).fetchone()
    require(job and job[0] == source["identity"], "STUDY_PREVIOUS")
    if (
        job[2] is not None
        or job[3] != "EXPIRED"
        or job[4] != "TEST_START_WINDOW_ENDED"
        or not job[1] <= run.created <= time.time()
        or not job[1] <= job[5] <= time.time()
        or db.execute(
            "SELECT 1 FROM events WHERE run=? AND slot=? AND state!='QUEUED'", (prior[0], slot)
        ).fetchone()
    ):
        return False
    require(
        not db.execute("SELECT 1 FROM runs WHERE id=?", (run.id,)).fetchone(), "STUDY_REUSE_RUN"
    )
    db.execute(
        "INSERT INTO study_replacements_v1 VALUES (?,?,?)", (run.id, prior[0], encode(record))
    )
    return True


def _scope(record):
    return {"collection_v1": (2,), "development_v1": (1, 2)}.get(record.get("signal"), (4, 5))


def reserve(db, run, record, selected):
    """Called under the journal transaction, before fan-out. A second delivery cannot spend the same window."""
    require(
        record["identity"] == run.identity()
        and selected == selection(selected, record)
        and record["revision"] == run.sha
        and record["slot"] in _scope(record)
        and not run.manual
        and run.research == (record.get("signal") == "study_clock_v1"),
        "STUDY_IDENTITY",
    )
    db.execute("""CREATE TABLE IF NOT EXISTS study_slots_v1(
        run INTEGER PRIMARY KEY,study TEXT NOT NULL,block INTEGER NOT NULL,slot INTEGER NOT NULL,
        binding TEXT NOT NULL, UNIQUE(study,block,slot))""")
    if record.get("signal") == "collection_v1":
        require(record["block"] == run.id and run.attempt == 1, "COLLECTION_RUN")
        count = db.execute(
            "SELECT COUNT(*) FROM study_slots_v1 WHERE study=?", (record["study"],)
        ).fetchone()[0]
        if count >= record["limit"]:
            return False
    params = (record["study"], record["block"], record["slot"])
    existing = db.execute(
        "SELECT run,binding FROM study_slots_v1 WHERE study=? AND block=? AND slot=?", params
    ).fetchone()
    if existing is not None:
        if existing[0] != run.id:
            if record.get("signal") == "development_v1":
                return False
            return replacement(db, existing, run, record)
        require(existing[1] == encode(record), "STUDY_RESERVATION_CHANGED")
        return True
    require(
        not db.execute("SELECT 1 FROM runs WHERE id=?", (run.id,)).fetchone(), "STUDY_REUSE_RUN"
    )
    db.execute("INSERT INTO study_slots_v1 VALUES(?,?,?,?,?)", (run.id, *params, encode(record)))
    return True


def reservation(journal, run):
    with journal.transaction() as db:
        return reservation_in(db, run)


def reservation_in(db, run):
    """Same original or approved replacement inside the caller's read transaction."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_slots_v1'"
    ).fetchone():
        return None
    row = db.execute(
        "SELECT study,block,slot,binding FROM study_slots_v1 WHERE run=?", (run.id,)
    ).fetchone()
    if (
        not row
        and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_replacements_v1'"
        ).fetchone()
    ):
        row = db.execute(
            """SELECT s.study,s.block,s.slot,r.binding FROM study_replacements_v1 r
            JOIN study_slots_v1 s ON s.run=r.prior WHERE r.run=?""",
            (run.id,),
        ).fetchone()
    if not row:
        return None
    value = json.loads(row[3])
    require(
        tuple(row[:3]) == (value["study"], value["block"], value["slot"])
        and value["identity"] == run.identity()
        and value["revision"] == run.sha
        and value["slot"] in _scope(value),
        "STUDY_RESERVATION",
    )
    return value


def prepared(journal, run, slot, cfg, root, *, recheck=None):
    """Bind the selected original session before the existing host enters STARTING."""
    if slot not in (4, 5) or run.manual:
        return None
    held = reservation(journal, run)
    campaign = enrollment(journal, run.sha)
    if not held:
        require(campaign is None, "STUDY_RESERVATION_MISSING")
        return None
    require(
        campaign
        and campaign.key == held["study"]
        and slot == held["slot"]
        and cfg["session_id"] == run.session(slot) == root.name
        and root.parent == campaign.directory.receiver
        and root.resolve() == root,
        "STUDY_SESSION",
    )
    from scripts.ops.autonomy_control_v1.pruefung import Bridge

    bridge = Bridge(campaign)
    before = campaign.snapshot()
    require(
        before is not None
        and before["task"]
        and before["task"]["block"] == held["block"]
        and before["task"]["due"]
        and before["task"]["slot"] == slot
        and digest(before["task"]["window"]) == held["window"]
        and before["task"]["window"]["end_ns"] == held["end_ns"]
        and cfg["native_instrument_id"] == campaign.p["request"]["instrument"],
        "STUDY_ORIGINAL",
    )
    if slot == 5:
        block = campaign.p["calendar"][held["block"]]
        now = study.registration.time_ns()
        require(
            now
            < study.effect.ns(block["funding_due"])
            < study.effect.ns(block["end"])
            <= now + DURATION * NS,
            "STUDY_FUNDING",
        )
    timing = study.originals.timing.contract(campaign.p)
    registered = 0
    if timing and slot == 5:
        registered = study.originals.provenance.registered_start_ns(campaign.p, block)
    if before["step"].endswith("_BIND"):
        if study.originals.provenance.active(campaign.p):
            v = study.originals.provenance
            basis = v.fetch(campaign.directory, campaign.p, before["task"], "basis")
            v.remember(
                journal,
                run,
                before["task"],
                cfg,
                campaign.key,
                basis,
                study.registration.time_ns(),
                select_by=registered or None,
            )
        bridge.request(
            "selection",
            before["head"],
            dict(reservation=held, config=cfg, session=run.session(slot), study=campaign.key),
        )
    wait = campaign.cfg.get("selection_wait", bridge.timeout)
    require(type(wait) in (float, int) and 0 <= wait <= bridge.timeout, "STUDY_WAIT_BUDGET")
    # A planned wait before S is not transport time. Both clocks are bounded.
    begin = study.registration.time_ns()
    stop = time.monotonic() + wait + max(0, registered - begin) / NS
    reserve_ns = finish_reserve(campaign.p, slot, bridge.timeout)
    deadline = min(journal.deadline(run) * NS, held["end_ns"] - DURATION * NS - reserve_ns + 1)
    if slot == 5:
        deadline = min(deadline, study.effect.ns(block["funding_due"]))
    if timing:
        row = campaign.schedule[2 * held["block"] + slot - 4]
        deadline = min(deadline, row["start_by_ns"] + 1)
        if slot == 4:
            basis = study.originals.provenance.fetch(
                campaign.directory, campaign.p, before["task"], "basis"
            )
            deadline = min(deadline, study.originals.timing.shadow_limit(campaign.p, basis) + 1)
    ack = before
    while before["step"].endswith("_BIND"):
        current_ns = study.registration.time_ns()
        if current_ns < registered:
            remaining = stop - time.monotonic()
            require(begin <= current_ns < deadline and remaining > 0, "STUDY_WAIT_EXPIRED")
            time.sleep(min(0.1, remaining, (registered - current_ns) / NS))
            continue
        require(study.registration.time_ns() < deadline, "STUDY_WAIT_EXPIRED")
        ack = campaign.progress(session=run.session(slot))
        if ack["head"] != before["head"] or not ack["step"].endswith("_BIND"):
            break
        remaining = stop - time.monotonic()
        require(remaining > 0, "STUDY_WAIT_SELECTION")
        time.sleep(min(0.02, remaining))
    if wait:
        require(time.monotonic() < stop, "STUDY_WAIT_SELECTION")
    if recheck is not None:
        recheck()
    current = enrollment(journal, run.sha)
    require(
        current and current.key == campaign.key and current.cfg == campaign.cfg, "STUDY_RELEASE"
    )
    require(study.registration.time_ns() < deadline, "STUDY_WAIT_EXPIRED")
    require(
        ack["step"] == ("PAPER_EVENT" if slot == 5 else "SHADOW_COMMIT")
        and ack["context"]["selection"]["body"]["session"] == run.session(slot)
        and ack["task"]["due"]
        and study.registration.time_ns() + DURATION * NS + reserve_ns <= held["end_ns"],
        "STUDY_WAIT_SELECTION",
    )
    from scripts.ops.autonomy_control_v1 import betrieb

    betrieb.ready(campaign)
    study.review.rule(campaign.p, campaign.directory, study.registration.time_ns())
    require(study.registration.time_ns() < deadline, "STUDY_WAIT_EXPIRED")
    if slot == 4:
        return None
    from src.experiments.double_play_study_paper_v1 import PaperSession

    if study.originals.frames.active(campaign.p):
        # The worker acquires the first book before it calls PaperSession.begin.
        study.originals.frames.load(
            campaign.directory, campaign.p, ack["task"], ack["context"], create=True
        )
        require(study.registration.time_ns() < deadline, "STUDY_WAIT_EXPIRED")
    return PaperSession(
        campaign.root,
        ack["head"],
        campaign.key,
        campaign.directory,
        bridge.frame,
        bridge.exchange(),
    ), bridge


def dispatch(observer, root, start):
    """Consume one channel. Never rerun the starter to repair an absent research receipt."""
    if os.environ.get("PEAK_TRADE_COLLECTION_ONLY") == "1":
        from . import erhebung

        require(
            not observer and os.environ.get("PEAK_TRADE_DEVELOPMENT_ONLY") is None,
            "COLLECTION_SCOPE",
        )
        erhebung.before_start(root)
    if os.environ.get("PEAK_TRADE_DEVELOPMENT_ONLY") == "1":
        from .entwicklungsbetrieb import before_start

        require(not observer, "DEVELOPMENT_SCOPE")
        before_start(root)
    if not observer:
        return start()
    session, bridge = observer
    with session.scheduled(root, timeout=bridge.timeout):
        result = start()
    bridge.request(
        "completion",
        session.head,
        dict(
            study=session.key,
            session=root.name,
            head=session.head,
            completed=session.done,
            failure=session.failure,
            diagnosis=getattr(session, "diagnosis", None),
        ),
    )
    if session.done and hasattr(bridge, "comparison"):
        bridge.comparison.settle(root.name)
    return result
