"""Approved, prospective study scheduling. No original IDs, signatures or fills are generated."""

from __future__ import annotations
import json
import os
from pathlib import Path
import time

from scripts.ops.autonomy_control_v1 import steuerung as ctl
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
    if "study" not in release:
        return None
    require({4, 5}.issubset(selected), "STUDY_SLOTS")
    binding = release["study"]
    raw = ctl.private(Path(binding["path"]))
    require(ctl.sha(raw) == binding["digest"], "STUDY_MANIFEST")
    cfg = json.loads(raw)
    require(cfg["revision"] == revision and cfg["authority"] == "NONE", "STUDY_MANIFEST")
    return Campaign(cfg, journal.root)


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

            return json.loads(raw(path))["digest"]

        self.directory = VerifiedDirectory(
            cfg["owner"], receiver, cfg["inbox"], keys=cfg["keys"], checkpoint=checkpoint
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
        self.signed = self.directory.get("programs", self.key)
        self.p = read(self.signed, self.key)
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
            return study._view(self.p, state, panel, study.registration.time_ns())

    def advance(self, expected):
        return loop.study_step(
            self.root, expected=expected, trusted_program=self.key, directory=self.directory
        )

    def progress(self, *, session=None):
        """Read the real clock and durable input queue. Never replay a Paper event here."""
        ack = self.snapshot()
        if ack is None:
            ack = self.advance(None)
        for _ in range(8):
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
        if ack["step"] in study.CLOSED and self.cfg.get("followups") and session is None:
            from scripts.ops.autonomy_control_v1.folge import follow

            status, child = follow(self, ack)
            if child is None:
                return dict(ack, followup=status)
            self.key = child
            self.load()
            existing = self.snapshot()
            return existing if existing else self.advance(None)
        return ack

    def choose(self, ack, run, now, deadline):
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
            return None
        if now + DURATION * NS > w["end_ns"]:
            return None
        if slot == 5:
            due = study.effect.ns(self.p["calendar"][block]["funding_due"])
            require(now < due, "STUDY_FUNDING")
        return dict(
            study=self.key,
            block=block,
            slot=slot,
            window=digest(w),
            revision=run.sha,
            identity=run.identity(),
            end_ns=w["end_ns"],
        )


def selection(slots, held):
    require(3 not in slots and (not held or held["slot"] in slots), "STUDY_SCOPE")
    return [s for s in slots if s in (1, 2) or (held and held["slot"] == s)]


def reserve(db, run, record, selected):
    """Called under the journal transaction, before fan-out. A second delivery cannot spend the same window."""
    require(
        record["identity"] == run.identity()
        and selected == selection(selected, record)
        and record["revision"] == run.sha
        and record["slot"] in (4, 5)
        and not run.manual,
        "STUDY_IDENTITY",
    )
    db.execute("""CREATE TABLE IF NOT EXISTS study_slots_v1(
        run INTEGER PRIMARY KEY,study TEXT NOT NULL,block INTEGER NOT NULL,slot INTEGER NOT NULL,
        binding TEXT NOT NULL, UNIQUE(study,block,slot))""")
    params = (record["study"], record["block"], record["slot"])
    existing = db.execute(
        "SELECT run,binding FROM study_slots_v1 WHERE study=? AND block=? AND slot=?", params
    ).fetchone()
    if existing is not None:
        if existing[0] != run.id:
            return False
        require(existing[1] == encode(record), "STUDY_RESERVATION_CHANGED")
        return True
    require(
        not db.execute("SELECT 1 FROM runs WHERE id=?", (run.id,)).fetchone(), "STUDY_REUSE_RUN"
    )
    db.execute("INSERT INTO study_slots_v1 VALUES(?,?,?,?,?)", (run.id, *params, encode(record)))
    return True


def reservation(journal, run):
    with journal.transaction() as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_slots_v1'"
        ).fetchone():
            return None
        row = db.execute(
            "SELECT study,block,slot,binding FROM study_slots_v1 WHERE run=?", (run.id,)
        ).fetchone()
        if not row:
            return None
        value = json.loads(row[3])
        require(
            tuple(row[:3]) == (value["study"], value["block"], value["slot"])
            and value["identity"] == run.identity()
            and value["revision"] == run.sha
            and value["slot"] in (4, 5),
            "STUDY_RESERVATION",
        )
        return value


def prepared(journal, run, slot, cfg, root):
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
        and cfg["native_instrument_id"] == campaign.p["request"]["instrument"],
        "STUDY_ORIGINAL",
    )
    if before["step"].endswith("_BIND"):
        bridge.request(
            "selection",
            before["head"],
            dict(reservation=held, config=cfg, session=run.session(slot), study=campaign.key),
        )
    ack = campaign.progress(session=run.session(slot))
    require(
        ack["step"] == ("PAPER_EVENT" if slot == 5 else "SHADOW_COMMIT")
        and ack["context"]["selection"]["body"]["session"] == run.session(slot)
        and ack["task"]["due"]
        and study.registration.time_ns() + DURATION * NS <= held["end_ns"],
        "STUDY_WAIT_SELECTION",
    )
    study.review.rule(campaign.p, campaign.directory, study.registration.time_ns())
    if slot == 4:
        return None
    from src.experiments.double_play_study_paper_v1 import PaperSession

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
        ),
    )
    if session.done and hasattr(bridge, "comparison"):
        bridge.comparison.settle(root.name)
    return result
