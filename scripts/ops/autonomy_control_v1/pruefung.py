"""Bound research mailboxes. Only the independent reviewer can supply the reviewer callback."""

import json
from pathlib import Path
import time
from dataclasses import dataclass

from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_study_sources_v1 import raw
from src.experiments.double_play_comparison_lock_v1 import digest, pin


class _RetryExpired(Exception):
    """Stop only this producer turn, never a peer or a different head."""


@dataclass
class _ProducerRetry:
    study: str
    head: str | None
    deadline: float
    resume: float = 0
    failures: int = 0

    def defer(self):
        # Even repeated wakeups, missing originals or a successful readback
        # must not reset the budget for an unchanged journal head.
        self.failures += 1
        self.resume = time.monotonic() + 0.02 * 2 ** (self.failures - 1)
        if self.failures >= 8 or self.resume >= self.deadline:
            self.deadline = float("-inf")
            return "CAPACITY_EXHAUSTED"
        return "WAIT_CAPACITY"

    def check(self):
        peer.check_time()
        if time.monotonic() >= self.deadline:
            raise _RetryExpired


class Bridge:
    def __init__(self, campaign):
        self.c = campaign
        self._retry = None
        self.timeout = campaign.cfg["timeout"]
        self.folder = Path(campaign.cfg["requests"])
        peer.check(
            self.folder.is_dir()
            and self.folder.resolve() == self.folder
            and type(self.timeout) in (int, float)
            and 0 < self.timeout <= peer.TIMEOUT_MAX,
            "MAILBOX",
        )

    def pulse(self, role, signer):
        """One bounded status file per role. This confirms a loop turn, never a review."""
        from scripts.ops.autonomy_control_v1.steuerung import dump
        from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

        peer.check(role in ("producer", "reviewer"), "ROLE")
        now = study.registration.time_ns()
        last = getattr(self, "_pulse", None)
        if last and last[:2] == (self.c.key, role) and 0 <= now - last[2] < 60 * 10**9:
            return
        group = role + "_health"
        target = self.folder / (group + ".json")
        require_nonlive_write_paths_v1(target)
        body = dict(
            study=self.c.key,
            role=role,
            at_ns=now,
            revision=self.c.cfg["revision"],
            authority="NONE",
        )
        packet = self.c.directory.wrap(group, self.c.key, body, signer)
        study.store.require_capacity(self.folder, planned=len(json.dumps(packet)))
        dump(target, packet)
        peer.check(json.loads(raw(target)) == packet, "PULSE")
        self._pulse = (self.c.key, role, now)

    def alerts(self, now_ns):
        from . import quelle

        result = quelle.alerts(self.c, now_ns)
        for role in ("producer", "reviewer"):
            group = role + "_health"
            try:
                packet = json.loads(raw(self.folder / (group + ".json")))
                value = self.c.directory.unwrap(group, self.c.key, packet)
                at = value["at_ns"]
                peer.check(
                    type(at) is int
                    and 0 < at <= now_ns
                    and now_ns - at <= 180 * 10**9
                    and value
                    == dict(
                        study=self.c.key,
                        role=role,
                        at_ns=at,
                        revision=self.c.cfg["revision"],
                        authority="NONE",
                    ),
                    "PULSE",
                )
            except (OSError, ValueError, TypeError, LookupError):
                result.add("STUDY_" + role.upper() + "_UNVERIFIED")
        return result

    def overdue(self, ack, now):
        """Check outstanding work independently of signed loop pulses."""
        head = ack["head"]

        def overdue(kind):
            key = digest([self.c.key, kind, head])
            file = self.folder / kind / (key + ".json")
            if not file.exists():
                return False
            age = now - file.stat().st_mtime_ns
            return age < 0 or age > self.timeout * 10**9

        d = self.c.directory
        from . import quelle

        issues = quelle.progress(self.c, ack, now)
        if overdue("RECEIVE") and d.get("events", head, optional=True) is None:
            issues.add("STUDY_RECEIPT_MISSING")
        if overdue("VERIFY"):
            final = ack["step"] == "REVIEW"
            if final and d.get("phases", head, optional=True) is None:
                issues.add("STUDY_PHASE_MISSING")
            elif (
                d.get(
                    "reviews" if final else "witnesses",
                    ack["context"]["report"]["sha256"] if final else head,
                    optional=True,
                )
                is None
            ):
                issues.add("STUDY_REVIEW_OVERDUE")
        for kind in ("selection", "shadow", "frame", "producer"):
            if not overdue(kind):
                continue
            address = digest([self.c.key, kind, head])
            try:
                request = json.loads(raw(self.folder / kind / (address + ".json")))
                value = request["value"]
                peer.check(
                    request
                    == dict(study=self.c.key, kind=kind, key=head, trust=d.identity, value=value),
                    "REQUEST",
                )
                inbox = d.get("inbox", head, optional=True)
                if kind in ("selection", "shadow"):
                    if inbox is None:
                        issues.add("STUDY_ORIGINAL_OVERDUE")
                    elif d.get("events", head, optional=True) is not None:
                        issues.add("STUDY_ORIGINAL_NOT_CONSUMED")
                elif kind == "frame":
                    reply = d.get("frames", digest(value), optional=True)
                    if reply is None:
                        issues.add("STUDY_FRAME_MISSING")
                        continue
                    peer.check(
                        value["study"] == self.c.key
                        and value["head"] == head
                        and reply["request"] == value,
                        "FRAME",
                    )
                    if "originals" in self.c.p:
                        row = study.originals.row_for(d, self.c.key, head, "frame", self.c.p)
                        peer.check(
                            row["data"] == dict(ref=value["ref"], model=reply["model"]),
                            "FRAME_ORIGINAL",
                        )
                    if (
                        inbox is None
                        and not (
                            self.folder
                            / "producer"
                            / (digest([self.c.key, "producer", head]) + ".json")
                        ).exists()
                    ):
                        issues.add("STUDY_FRAME_NOT_CONSUMED")
                else:
                    path = self.folder / "signatures" / (address + ".json")
                    if not path.exists():
                        issues.add("STUDY_SIGNATURE_MISSING")
                        continue
                    signed = json.loads(raw(path))
                    result = d.unwrap("inbox", head, signed)
                    peer.check(
                        signed["body"] == value
                        and result == value["value"]
                        and result["body"]["study"] == self.c.key
                        and result["body"]["parent"] == head,
                        "SIGNATURE",
                    )
                    if inbox is None:
                        issues.add("STUDY_SIGNATURE_NOT_CONSUMED")
                    else:
                        peer.check(result == inbox, "INBOX")
            except (OSError, ValueError, TypeError, LookupError):
                issues.add("STUDY_" + kind.upper() + "_UNVERIFIED")
        return issues

    def request(self, kind, key, value):
        peer.check(pin(key), "ADDRESS")
        packet = dict(
            study=self.c.key, kind=kind, key=key, trust=self.c.directory.identity, value=value
        )
        address = digest([self.c.key, kind, key])
        peer.publish(self.folder / kind, address, packet)
        return address

    def sign(self, body):
        # The producer's independently managed signer only sees the scoped inbox envelope.
        peer.check(
            body["group"] == "inbox" and body["value"]["body"]["study"] == self.c.key, "PRODUCER"
        )
        address = self.request("producer", body["key"], body)
        path = self.folder / "signatures" / (address + ".json")
        end = time.monotonic() + self.timeout
        with peer.mailbox_wait(path.parent) as wait:
            while not path.exists():
                peer.check_time()
                peer.check(time.monotonic() < end, "SIGNATURE_TIMEOUT")
                wait(min(0.002, max(0, end - time.monotonic())))
            peer.check_time()
            peer.check(time.monotonic() < end, "SIGNATURE_TIMEOUT")
        return json.loads(raw(path))  # VerifiedDirectory.wrap verifies identity and exact content.

    def notify(self, kind, head):
        peer.check(kind in ("RECEIVE", "VERIFY"), "KIND")
        self.request(kind, head, dict(head=head))

    def exchange(self):
        exchange = peer.Exchange(self.c.directory, self.sign, self.notify, self.timeout)
        if self.c.cfg.get("paper_trial") and self.c.key == self.c.cfg["program"]:
            from scripts.ops.autonomy_control_v1.papiermodell import Comparison

            self.comparison = Comparison(self)
            exchange.observe = self.comparison.observe
        return exchange

    def frame(self, kind, decision, target, ref, ctx):
        payload = dict(
            study=self.c.key,
            kind=kind,
            decision=decision,
            target=target,
            ref=ref,
            selection=ctx["selection"]["sha256"],
        )
        head = self.head()
        payload["head"] = head
        address = digest(payload)
        self.request("frame", head, payload)
        end = time.monotonic() + self.timeout
        with peer.mailbox_wait(self.c.directory.owner / "frames") as wait:
            while True:
                peer.check_time()
                frame = self.c.directory.get("frames", address, optional=True)
                peer.check(time.monotonic() < end, "FRAME_TIMEOUT")
                if frame is not None:
                    peer.check(frame["request"] == payload, "FRAME")
                    if "originals" in self.c.p:
                        row = study.originals.row_for(
                            self.c.directory, self.c.key, head, "frame", self.c.p
                        )
                        peer.check(
                            row["data"] == dict(ref=ref, model=frame["model"]), "FRAME_ORIGINAL"
                        )
                    return frame["model"]
                wait(min(0.002, max(0, end - time.monotonic())))

    def attest(self, head):
        message = self.c.directory.feed(dict(head=head), None)
        if message is None:
            return False
        if self.c.directory.get("events", head, optional=True) is None:
            self.notify("RECEIVE", head)
            return False
        return True

    def head(self):
        # Discovery never writes or locks the writer database. Each consumer verifies the head again.
        if self.c.cfg.get("followups"):
            from scripts.ops.autonomy_control_v1.folge import restore

            restore(self.c)
        return self._journal_head()

    def _journal_head(self):
        file = self.c.root / "study-v1.sqlite"
        if not file.exists() or file.stat().st_size == 0:
            return None
        with study.store.reader(self.c.root) as db:
            # The file becomes visible before the writer publishes the initial schema.
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                return None
            row = db.execute(
                "SELECT head FROM study_v1 WHERE study=? ORDER BY seq DESC LIMIT 1", (self.c.key,)
            ).fetchone()
        return row[0] if row else None

    def supply_once(self, source, sign_producer):
        """One writer for discovery, readback and the retry budget, even across instances."""
        import fcntl
        import os
        from scripts.ops.autonomy_control_v1 import steuerung as ctl
        from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

        home = self.c.directory.owner / "producer-retry"
        require_nonlive_write_paths_v1(home)
        home.mkdir(mode=0o700, exist_ok=True)
        peer.check(
            home.resolve() == home
            and home.stat().st_uid == os.getuid()
            and home.stat().st_mode & 0o077 == 0,
            "RETRY_HOME",
        )
        fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path = home / (digest(self.c.key) + ".json")
            before = None
            if os.path.lexists(path):
                before = json.loads(ctl.private(path))
                self._restore_retry(before, ctl)
            elif self._retry and self._retry.study == self.c.key:
                raise ValueError("PEER_RETRY_MISSING")
            status = self._attempt(source, sign_producer)
            retry = self._retry
            if retry:
                path = home / (digest(retry.study) + ".json")
                if not hasattr(self, "_boot"):
                    self._boot = ctl.boot_session()
                now, wall = time.monotonic(), time.time_ns()
                if status == "CAPACITY_EXHAUSTED":
                    retry.deadline = float("-inf")
                expiry = retry.deadline
                record = dict(
                    schema="producer.retry.v1",
                    study=retry.study,
                    head=retry.head,
                    boot=self._boot,
                    failures=retry.failures,
                    resume=retry.resume,
                    deadline=None if expiry == float("inf") else max(0, expiry),
                    wall=wall,
                    mono=now,
                )
                if before is None or any(
                    before[k] != v for k, v in record.items() if k not in ("wall", "mono")
                ):
                    ctl.dump(path, record)
                    peer.check(json.loads(ctl.private(path)) == record, "RETRY_READBACK")
            return status
        finally:
            os.close(fd)

    def _restore_retry(self, row, ctl):
        import math

        if not hasattr(self, "_boot"):
            self._boot = ctl.boot_session()
        end = row["deadline"]
        peer.check(
            row["schema"] == "producer.retry.v1"
            and row["study"] == self.c.key
            and (row["head"] is None or pin(row["head"]))
            and type(row["failures"]) is int
            and 1 <= row["failures"] <= 8
            and type(row["wall"]) is int
            and row["wall"] > 0
            and all(
                type(v) in (float, int) and math.isfinite(v) and v >= 0
                for v in (row["mono"], row["resume"], 0 if end is None else end)
            ),
            "RETRY_STATE",
        )
        now, wall = time.monotonic(), time.time_ns()
        deadline = float("inf") if end is None else end
        if (
            row["failures"] >= 8
            or row["boot"] != self._boot
            or now < row["mono"]
            or wall < row["wall"]
        ):
            deadline = 0
        elif end:
            # Sleep or a wall-clock jump can shorten but never extend this window.
            deadline = min(end, now + (end - row["mono"]) - (wall - row["wall"]) / 10**9)
        self._retry = _ProducerRetry(
            self.c.key, row["head"], deadline, row["resume"], row["failures"]
        )

    def _attempt(self, source, sign_producer):
        """External producer. source must independently recover the requested original.
        A Paper signature is returned only on exact agreement with that original.
        """
        started = time.monotonic()
        head = None
        self._requested_ns = None
        try:
            # Follow-up discovery itself may audit the previous campaign.
            # While it is blocked, only inspect the stored cursor for progress.
            if self._retry and self.c.cfg.get("followups"):
                if status := self._paused(self._journal_head()):
                    return status
            head = self.head()
            if status := self._paused(head):
                return status
            if not head:
                return "IDLE"
            status = self._supply(head, source, sign_producer)
            if self._retry:
                self._retry.check()
                if status in ("PUBLISHED", "WAIT") and self._requested_ns is not None:
                    # A completed read must not disable later work on this head.
                    # Retain the failure count even after successful recovery.
                    self._retry.deadline = float("inf")
            return status
        except study.originals.CapacityUnstable:
            peer.check_time()
            if head is None:
                head = self._journal_head()
            if not self._retry or self._retry.study != self.c.key:
                self._retry = _ProducerRetry(self.c.key, head, started + self.timeout)
            self._retry.deadline = min(self._retry.deadline, started + self.timeout)
            # Never grant a fresh transport window for an old mailbox item.
            if self._requested_ns is not None:
                age = (time.time_ns() - self._requested_ns) / 10**9
                cutoff = time.monotonic() + self.timeout - age if age >= 0 else float("-inf")
                self._retry.deadline = min(self._retry.deadline, cutoff)
            return self._retry.defer()
        except _RetryExpired:
            return "CAPACITY_EXHAUSTED"

    def _paused(self, head):
        retry = self._retry
        if retry is None:
            return None
        if retry.study == self.c.key and head is None and retry.head is not None:
            retry.check()
            return "WAIT_CAPACITY"
        if retry.study != self.c.key or retry.head != head:
            self._retry = None
            return None
        retry.check()
        if time.monotonic() < retry.resume:
            return "WAIT_CAPACITY"
        return None

    def _check_retry(self):
        if self._retry:
            self._retry.check()

    def _supply(self, head, source, sign_producer):
        from src.experiments.double_play_comparison_lock_v1 import read

        d = self.c.directory
        verified_frame = None
        for kind in ("producer", "frame", "selection", "shadow"):
            address = digest([self.c.key, kind, head])
            file = self.folder / kind / (address + ".json")
            try:
                self._requested_ns = file.stat().st_mtime_ns
            except FileNotFoundError:
                continue
            request = json.loads(raw(file))
            value = request["value"]
            peer.check(
                request
                == dict(study=self.c.key, kind=kind, key=head, trust=d.identity, value=value),
                "REQUEST",
            )
            if kind == "frame":
                group, key = "frames", digest(value)
                folder = d.owner / group
            else:
                group, key = "inbox", head
                folder = d.inbox
            target = self.folder / "signatures" if kind == "producer" else folder
            name = address if kind == "producer" else key
            if (target / (name + ".json")).exists():
                if "originals" in self.c.p:
                    original = "frame" if kind == "producer" else kind
                    row = study.originals.row_for(d, self.c.key, head, original, self.c.p)
                    if kind in ("frame", "producer") and study.originals.frames.active(self.c.p):
                        # Both response files bind the very same signed frame.
                        # Reopen both. Only share the check in this single poll.
                        if verified_frame is None:
                            ack = self.c.snapshot()
                            if ack["head"] != head:
                                # This response is already on disk. A concurrent consumer can
                                # advance while we reopen it. Never replay it at the new head.
                                peer.check(pin(ack["head"]) and ack["head"] == self.head(), "HEAD")
                                return "WAIT"
                            study.originals.frames.compare(
                                d, self.c.p, ack["task"], ack["context"], row
                            )
                            verified_frame = digest(row)
                        else:
                            peer.check(verified_frame == digest(row), "FRAME_ORIGINAL")
                    if kind == "frame":
                        peer.check(
                            d.get(group, key) == dict(request=value, model=row["data"]["model"])
                            and row["data"]["ref"] == value["ref"],
                            "FRAME_ORIGINAL",
                        )
                    elif kind in ("selection", "shadow"):
                        current = d.get(group, key)
                        peer.check(
                            read(current, current["sha256"])["data"] == row["data"],
                            "ORIGINAL_CHANGED",
                        )
                if kind in ("selection", "shadow"):
                    ticket = digest([self.c.key, "RECEIVE", head])
                    if not (self.folder / "RECEIVE" / (ticket + ".json")).exists():
                        self._check_retry()
                        self.notify("RECEIVE", head)
                continue
            self._check_retry()
            independent = source(kind, head, value)
            self._check_retry()
            if independent is None:
                return "WAIT_ORIGINAL"
            peer.check(self.head() == head, "HEAD")
            if kind == "frame":
                peer.check(value["study"] == self.c.key and value["head"] == head, "FRAME")
                answer = dict(request=value, model=independent)
            else:
                body = read(independent, independent["sha256"])
                peer.check(
                    body["study"] == self.c.key
                    and body["parent"] == head
                    and body["rule"] == self.c.p["rule"]
                    and body["producer"] == self.c.p["producer"]
                    and body["known_ns"] <= study.registration.time_ns(),
                    "ORIGINAL",
                )
                if kind == "producer":
                    peer.check(
                        value["value"] == independent
                        and value["key"] == head
                        and value["group"] == group
                        and value["trust"] == d.identity,
                        "ORIGINAL",
                    )
                answer = independent
            study.review.rule(self.c.p, d, study.registration.time_ns())
            self._check_retry()
            packet = d.wrap(group, key, answer, sign_producer)
            study.review.rule(self.c.p, d, study.registration.time_ns())
            peer.check(self.head() == head, "HEAD")
            if kind == "frame" and study.originals.frames.active(self.c.p):
                peer.check(
                    len(study.originals.encode(packet)) <= self.c.p["originals"]["packet_bytes"],
                    "FRAME_SIZE",
                )
                peer.check(
                    independent["kind"] == "END"
                    or study.registration.time_ns() < study.effect.ns(independent["at"]),
                    "FRAME_LATE",
                )
            self._check_retry()
            peer.publish(target, name, packet)
            if kind in ("selection", "shadow"):
                self.notify("RECEIVE", head)
            return "PUBLISHED"
        return "WAIT"

    def review_once(self, sign_reviewer):
        """One external reviewer turn. Select the sole current request from cold state.
        Repeating after a lost reply reads the original signed receipt.
        """
        head = self.head()
        if head is None:
            return "IDLE"
        if (
            "measurement" in self.c.p.get("originals", {})
            and getattr(self, "_idle_mark", None) != head
        ):
            from scripts.ops.autonomy_control_v1 import messung

            # Discovery is read-only. Only a pending Shadow start warrants a full
            # evidence audit. Never cache authorization or a positive receipt.
            with study.store.reader(self.c.root) as db:
                current = study.store.latest(db, self.c.key)
            if current and current["head"] == head:
                if current["step"] == "SHADOW_OUTCOME":
                    messung.confirm(self.c, sign_reviewer)
                else:
                    self._idle_mark = head
        for kind in ("RECEIVE", "VERIFY"):
            key = digest([self.c.key, kind, head])
            path = self.folder / kind / (key + ".json")
            if path.exists():
                break
        else:
            return "WAIT"
        req = json.loads(raw(path))
        peer.check(
            req
            == dict(
                study=self.c.key,
                kind=kind,
                key=head,
                trust=self.c.directory.identity,
                value=dict(head=head),
            ),
            "REQUEST",
        )
        if "originals" not in self.c.p and getattr(self, "_previous", None) == key:
            current = self.c.directory.get(*self._target, optional=True)
            if current is not None:
                peer.check(current == self._receipt, "RECEIPT_CHANGED")
                return current
        try:
            response = peer.process(
                self.c.root,
                retain=True,
                # Every original reader can race a newer durable head. Do no work
                # for the stale request and rediscover the head on the next turn.
                defer_moved="originals" in self.c.p,
                directory=self.c.directory,
                trusted=self.c.key,
                expected=head,
                kind=kind,
                sign_reviewer=sign_reviewer,
            )
        except study.originals.CapacityUnstable:
            # No receipt from an unstable view. Rediscover the head on the next
            # mailbox turn, with the original delivery window still in force.
            peer.check_time()
            return "WAIT"
        except FileNotFoundError as exc:
            # Final review requires the independently issued phase classification.
            if kind == "VERIFY" and Path(
                exc.filename or ""
            ) == self.c.directory.owner / "phases" / (head + ".json"):
                return "WAIT_PHASE"
            raise
        if response is None:
            return "WAIT"
        group, target, receipt = response
        self._previous, self._receipt, self._target = key, receipt, (group, target)
        return receipt


def serve(campaign, sign_reviewer, stop, *, interval=0.02):
    """Supervisor entry in the separately provisioned reviewer process. No key material in the receiver."""
    peer.check(0 < interval <= 1, "INTERVAL")
    bridge = Bridge(campaign)
    folders = [bridge.folder / kind for kind in ("RECEIVE", "VERIFY")]
    if "measurement" in campaign.p.get("originals", {}):
        folders.append(campaign.directory.owner / "measurements")
    with peer.mailbox_wait(*folders, fallback=stop.wait) as wait:
        while not stop.is_set():
            bridge.review_once(sign_reviewer)
            bridge.pulse("reviewer", sign_reviewer)
            if not stop.is_set():
                wait(interval)


def serve_producer(campaign, source, sign_producer, stop, *, interval=0.02):
    """External original reader. Missing originals leave the request pending."""
    peer.check(0 < interval <= 1, "INTERVAL")
    bridge = Bridge(campaign)
    if source is None:
        from scripts.ops.autonomy_control_v1.originale import Archive

        def sign_original(body):
            bridge._check_retry()
            signature = sign_producer(body)
            bridge._check_retry()
            return signature

        source = Archive(campaign, sign_original)
    folders = [bridge.folder / kind for kind in ("producer", "frame", "selection", "shadow")]
    with peer.mailbox_wait(*folders, fallback=stop.wait) as wait:
        while not stop.is_set():
            status = bridge.supply_once(source, sign_producer)
            if status in ("WAIT_CAPACITY", "CAPACITY_EXHAUSTED"):
                # A mailbox notification is not evidence that storage settled.
                # Never spin, sign a health pulse or restart for this condition.
                if not stop.is_set():
                    stop.wait(interval)
                continue
            bridge.pulse("producer", sign_producer)
            if not stop.is_set():
                wait(interval)
