"""Explicit, signed Paper-only study scope. Never obtains permissions or starts a worker."""

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from scripts.ops.offline_flat_paper_v1 import decision_market as decision_market
from time import time
from pathlib import Path
import json
import os
from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import (
    Sample,
    checked,
    digest,
    require,
    retain,
    models,
    workspace,
)
from scripts.ops.scheduled_test_slots_v1 import manual
from . import series

_active = ContextVar("paper_public_capture_v1", default=None)


def current():
    return _active.get()


def load_model(root, plan_key, plan, release):
    o = release.order
    if o["session"] in plan["development"]:
        require(o["arm"] == "wait" and o["development"] is None, "OBSERVATION_ONLY")
        return None
    require(o["arm"] in ("before", "after"), "ARM")
    key = o["development"]
    a, b = models(root, plan_key, key)
    proof = checked(root / (key + ".lineage"), o["lineage"])
    require(
        proof["plan"] == plan_key
        and proof["development"] == key
        and proof["versions"] == [a["version"], b["version"]]
        and proof["population"] == ["PUBLIC", o["lane"], o["keys"]]
        and [row["session"] for row in proof["history"]] == plan["development"],
        "HISTORY",
    )
    study._check_development(root, proof, release.keys)
    result = a if o["arm"] == "before" else b
    require(result["version"] == o["model"], "MODEL")
    return result


class Capture:
    def __init__(self, root, release, trust, revoked):
        workspace(root)
        o = release.order
        self.key = digest(o)
        self.root = root
        self.release = release
        self.revoked = revoked
        self.plan = checked(root / "plan.json", o["plan"])
        self.name = o["session"]
        require(
            o["source"] == "PUBLIC"
            and o["revision"] == trust["revision"]
            and o["receiver_sha256"] == trust["receiver_sha256"]
            and o["keys"] == digest(trust["keys"])
            and release.keys == trust["keys"]
            and release.receiver == manual.BASE / "receiver_host.py"
            and release.checkout == Path(trust["checkout"])
            and o["lane"] in ("LANE_2", "LANE_5"),
            "TRUST",
        )
        release.verify(self.plan, self.name)
        self.facts = series.journal(o["run"], o["revision"], int(o["lane"][-1]))
        require(
            series.anchor(self.facts) == o["journal"]
            and self.facts["session"] == self.name
            and o["assignments"] == self.facts["assignments"]
            and o["issued"] <= self.facts["dispatch"]
            and o["duration"] < 7200
            and o["expires"] <= o["batch"]["expires"],
            "SOURCE",
        )
        self.series = Path(trust["series"])
        workspace(self.series)
        require(
            o["batch"] == trust["batch"]
            and checked(
                self.series / f"slot-{self.facts['slot']}" / "source.json", digest(self.facts)
            )
            == self.facts,
            "CLAIM",
        )
        self.check()
        self.model = load_model(root, o["plan"], self.plan, release)
        self.model_digest = digest(self.model)
        self.limit = Decimal(self.plan["limit"])
        self.stream = study.Stream(root, self.plan, self.name, (), release)
        self.failed = False
        self.pending = None
        self.start = None
        self.readbacks = []
        self.sequences = []
        self.host_root = manual.BASE / "receiver" / self.name
        self.frozen = False
        (self.series / f"slot-{self.facts['slot']}" / "consumed").mkdir(mode=0o700)

    def check(self):
        o = self.release.order
        now = time()
        require(
            self.key == digest(o)
            and self.release.current(now)
            and self.revoked(self.key) is False
            and now < o["batch"]["expires"]
            and digest(self.release.keys) == o["keys"]
            and not os.path.lexists(self.series / "closed.json"),
            "REVOKED",
        )

    def validate(self, session, market):
        self.check()
        o = self.release.order
        require(
            not self.failed
            and self.model_digest == digest(self.model)
            and self.stream.end is None
            and session.root == self.host_root
            and session.root.resolve() == session.root
            and session.slot == market.slot
            and market.slot.lane_id == o["lane"]
            and digest(session.ranked_config) == self.facts["config"]
            and self.key == self.stream.identity
            and digest(self.plan) == o["plan"],
            "HOST",
        )
        session.entry_admission.require_current_v1(time())
        session._require_current_global_assignment()

    def before(self, session, market, reviewed):
        self.validate(session, market)
        require(self.pending is None, "INCOMPLETE")
        sample = Sample(market, reviewed, reviewed)
        sample.verify(self.plan, self.stream.samples[-1] if self.stream.samples else None)
        require(
            market.market_event_unix
            > max(self.release.order["issued"], self.plan["target"]["registered"])
            and self.release.current(market.observed_unix)
            and market.observed_unix > self.stream.last,
            "EVENT",
        )
        self.pending = retain(
            self.stream.directory / f"{self.stream.count}.input",
            dict(
                order=self.key,
                market={k: v for k, v in sample.evidence().items() if k != "booked"},
                bodies=study._raw(sample, "PUBLIC"),
                model=self.model_digest,
            ),
        )
        return sample

    def after(self, market, reviewed, path, result, account):
        self.check()
        require(
            self.pending
            and path.resolve() == path
            and path.is_relative_to(self.host_root)
            and json.loads(path.read_bytes()) == result,
            "READBACK",
        )
        stamp = time()
        point = Sample(market, reviewed, stamp)
        n = self.stream.count
        self.stream.accept(study.Packet(n, market.observed_unix, point))
        if self.model is None and len(self.stream.samples) == 1:
            retain(
                self.stream.directory / "decision.json",
                dict(
                    order=self.key,
                    session=self.name,
                    point=point.evidence(),
                    action="OBSERVE",
                    authority="NONE",
                ),
            )
        pin = retain(
            self.stream.directory / f"{n}.result",
            dict(
                input=self.pending,
                packet=self.stream.head,
                result=result,
                account=account,
                previous=self.readbacks[-1] if self.readbacks else self.key,
            ),
        )
        self.readbacks.append(pin)
        self.sequences.append(n)
        self.pending = None
        if self.start is None and (
            self.model is None
            or result["status"] in ("FIRST_FILL_BOOKED", "EVALUATED", "ENTRY_DECIDED")
            and result.get("entry_review")
        ):
            from time import monotonic

            self.start = dict(wall=time(), mono=monotonic(), result=pin)
            retain(self.stream.directory / "write-start.json", self.start)

    def rejected(self, folder, reason, received):
        self.check()
        if folder == self.host_root:
            folder = folder.with_name(folder.name + "-inputs")
        require(
            folder.resolve() == folder
            and folder.is_dir()
            and (
                folder.parent == self.host_root / "public"
                or folder == self.host_root.with_name(self.name + "-inputs")
            ),
            "REJECTION_PATH",
        )
        files = {}
        for path in sorted(folder.rglob("*")):
            require(path.resolve() == path, "PATH")
            if path.is_file():
                require(path.stat().st_nlink == 1, "LINK")
                files[str(path.relative_to(folder))] = path.read_bytes().hex()
        self.stream.accept(
            study.Packet(
                self.stream.count,
                received,
                None,
                reason,
                (json.dumps(files, sort_keys=True).encode(),),
            )
        )

    def freeze(self):
        """Publish the actual immutable cutoff for independent external signatures."""
        from time import monotonic

        self.check()
        require(
            not self.failed and not self.frozen and self.pending is None and self.start,
            "UNFINISHED",
        )
        stream = self.stream
        self.frozen = True
        at = time()
        completion = study.completion(stream.order, stream.head, stream.count, at)
        o = self.release.order
        window = json.loads((self.host_root / "window.json").read_bytes())
        hard = min(
            window["started_at"] + window["duration_seconds"], stream.first + 7200, o["expires"]
        )
        start = self.start
        end_mono = monotonic()
        audit = series.coverage(
            start["wall"],
            start["mono"],
            at,
            end_mono,
            [s.booked for s in stream.samples if s.booked >= start["wall"]],
            hard=hard,
            duration=o["duration"],
            gap=o["gap"],
        )
        body = dict(
            order=self.key,
            completion=completion,
            results=self.readbacks,
            sequences=self.sequences,
            window=window,
            end_mono=end_mono,
            start=start,
            audit=audit,
            authority="NONE",
        )
        return retain(stream.directory / "closure-request.json", body)


@contextmanager
def bind(root, release, *, trust, revoked):
    require(current() is None, "NESTED")
    capture = Capture(root, release, trust, revoked)
    token = _active.set(capture)
    try:
        yield capture
    finally:
        _active.reset(token)


def opening_step(session, market, clock, kwargs, version, sample):
    from scripts.ops.offline_paper_cycle_v1 import reviews
    from scripts.ops.paper_evidence_v1.entry import HostEntry
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1

    owner = current()
    require(
        type(owner) is Capture
        and type(session) is ZkpPaperEntryV1
        and owner.pending
        and market.observed_unix == sample.reviewed
        and market.source_hashes == sample.market.source_hashes
        and market.slot == sample.market.slot
        and reviews._offline.get() is None,
        "SCOPE",
    )
    owner.validate(session, market)
    entry = HostEntry(session, sample, owner.model, owner.limit, version)
    token = reviews._offline.set(entry)
    try:
        return session.step_v1(market, clock=clock, **kwargs)
    finally:
        reviews._offline.reset(token)
        session.measured_cap = None
