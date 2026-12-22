"""Bound research mailboxes. Only the independent reviewer can supply the reviewer callback."""

import json
from pathlib import Path
import time

from src.experiments import double_play_study_peer_v1 as peer
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_study_sources_v1 import raw
from src.experiments.double_play_comparison_lock_v1 import digest, pin


class Bridge:
    def __init__(self, campaign):
        self.c = campaign
        self.timeout = campaign.cfg["timeout"]
        self.folder = Path(campaign.cfg["requests"])
        peer.check(
            self.folder.is_dir()
            and self.folder.resolve() == self.folder
            and type(self.timeout) in (int, float)
            and 0 < self.timeout <= peer.TIMEOUT_MAX,
            "MAILBOX",
        )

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
        while not path.exists():
            peer.check_time()
            peer.check(time.monotonic() < end, "SIGNATURE_TIMEOUT")
            time.sleep(0.002)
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
        while True:
            peer.check_time()
            frame = self.c.directory.get("frames", address, optional=True)
            peer.check(time.monotonic() < end, "FRAME_TIMEOUT")
            if frame is not None:
                peer.check(frame["request"] == payload, "FRAME")
                return frame["model"]
            time.sleep(0.002)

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
        if not (self.c.root / "study-v1.sqlite").exists():
            return None
        with study.store.reader(self.c.root) as db:
            row = db.execute(
                "SELECT head FROM study_v1 WHERE study=? ORDER BY seq DESC LIMIT 1", (self.c.key,)
            ).fetchone()
        return row[0] if row else None

    def supply_once(self, source, sign_producer):
        """External producer. source must independently recover the requested original.
        A Paper signature is returned only on exact agreement with that original.
        """
        from src.experiments.double_play_comparison_lock_v1 import read

        head = self.head()
        if not head:
            return "IDLE"
        d = self.c.directory
        for kind in ("producer", "frame", "selection", "shadow"):
            address = digest([self.c.key, kind, head])
            file = self.folder / kind / (address + ".json")
            if not file.exists():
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
                continue
            independent = source(kind, head, value)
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
            packet = d.wrap(group, key, answer, sign_producer)
            peer.check(self.head() == head, "HEAD")
            peer.publish(target, name, packet)
            return "PUBLISHED"
        return "WAIT"

    def review_once(self, sign_reviewer):
        """One external reviewer turn. Select the sole current request from cold state.
        Repeating after a lost reply reads the original signed receipt.
        """
        head = self.head()
        if head is None:
            return "IDLE"
        for kind in ("RECEIVE", "VERIFY"):
            key = digest([self.c.key, kind, head])
            path = self.folder / kind / (key + ".json")
            if path.exists():
                break
        else:
            return "WAIT"
        if getattr(self, "_previous", None) == key:
            return self._receipt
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
        try:
            receipt = peer.process(
                self.c.root,
                directory=self.c.directory,
                trusted=self.c.key,
                expected=head,
                kind=kind,
                sign_reviewer=sign_reviewer,
            )
        except FileNotFoundError as exc:
            # Final review requires the independently issued phase classification.
            if kind == "VERIFY" and Path(
                exc.filename or ""
            ) == self.c.directory.owner / "phases" / (head + ".json"):
                return "WAIT_PHASE"
            raise
        self._previous, self._receipt = key, receipt
        return receipt


def serve(campaign, sign_reviewer, stop, *, interval=0.02):
    """Supervisor entry in the separately provisioned reviewer process. No key material in the receiver."""
    peer.check(0 < interval <= 1, "INTERVAL")
    bridge = Bridge(campaign)
    while not stop.is_set():
        bridge.review_once(sign_reviewer)
        stop.wait(interval)


def serve_producer(campaign, source, sign_producer, stop, *, interval=0.02):
    """External original reader. Missing originals leave the request pending."""
    peer.check(0 < interval <= 1, "INTERVAL")
    bridge = Bridge(campaign)
    while not stop.is_set():
        bridge.supply_once(source, sign_producer)
        stop.wait(interval)
