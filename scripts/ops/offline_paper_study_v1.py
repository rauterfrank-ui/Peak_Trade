"""Offline-only, prospectively bound Paper study. No scheduler or model publication."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal as D
from hashlib import sha256
from math import isfinite
import json

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, tape_key
from src.ops.filegate_recovery_authority_v1 import _verify, is_digest_v1
from src.ops.instrument_card_stream_v1 import plain
from scripts.ops.offline_flat_paper_v1 import (
    accounting_decimal_context_v1,
    paired_delta,
    paired_margin,
)

ROLES = ("mandate", "producer", "reviewer")
ARMS = ("wait", "before", "after")


def _time(t):
    return type(t) in (float, int) and isfinite(t) and t > 0


def _signed(keys, signatures, roles, body):
    require(set(signatures) == set(roles), "ROLES")
    for role in roles:
        require(
            digest(_verify(signatures[role], keys[role])) == digest(dict(body, role=role)),
            "SIGNATURE_SCOPE",
        )


def check_installation(receiver, checkout, revision, receiver_digest):
    """Inspect an inert receiver without executing it or importing its configuration."""
    import ast
    import subprocess
    from scripts.ops.offline_flat_paper_v1 import REPO

    raw = receiver.read_bytes()
    require(
        receiver.resolve() == receiver and sha256(raw).hexdigest() == receiver_digest, "RECEIVER"
    )
    declarations = [
        n.value
        for n in ast.parse(raw).body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "REV" for t in n.targets)
    ]
    require(len(declarations) == 1 and ast.literal_eval(declarations[0]) == revision, "REVISION")
    for folder in (checkout, REPO):

        def git(*args):
            return subprocess.check_output(["git", "-C", str(folder), *args]).decode().strip()

        require(
            git("rev-parse", "HEAD") == revision and not git("status", "--porcelain"), "CHECKOUT"
        )


def import_packet(
    folder,
    sequence,
    slot,
    policy,
    received,
    reviewed,
    booked,
    *,
    previous=None,
    funding_reader=None,
):
    """Rebuild from the recorded bytes. Times come from the original processing log."""
    from src.ops.opening_funding_ws_v1 import restore_receipt
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        bind_zkp_paper_market_v1,
        zkp_public_queries_v1,
    )

    receipts = {}
    bodies = {}
    manifest = folder / "receipts.json"
    require(manifest.resolve() == manifest, "ARCHIVE_PATH")
    records = json.loads(manifest.read_bytes())
    require(
        set(records) == set(zkp_public_queries_v1(policy.adv_days, slot=slot)), "PUBLIC_INVENTORY"
    )
    for label, record in records.items():
        path = folder / (label + ".json")
        meta = dict(record)
        require(path.resolve() == path and meta.pop("file", str(path)) == str(path), "ARCHIVE_PATH")
        body = path.read_bytes()
        require(sha256(body).hexdigest() == meta["body_sha256"], "BODY")
        receipts[label] = restore_receipt(label, meta, body)
        bodies[label] = body
    market = bind_zkp_paper_market_v1(
        receipts,
        policy=policy,
        observed_unix=received,
        slot=slot,
        original_bodies=bodies,
        previous_market=previous,
        funding_reader=funding_reader,
    )
    return Packet(sequence, received, originals.Sample(market, reviewed, booked))


@dataclass(frozen=True)
class Release:
    """Trust anchors come from the independent reviewer, never the submitted archive."""

    keys: dict
    order: dict
    signatures: dict
    journal: str
    revision: str
    receiver_revision: str
    revoked_at: float | None = None
    receiver: object = None
    checkout: object = None

    def verify(self, plan, name):
        o = self.order
        require(
            set(self.keys) == set(ROLES)
            and all(is_digest_v1(v) for v in self.keys.values())
            and len(set(self.keys.values())) == 3,
            "INDEPENDENCE",
        )
        _signed(self.keys, self.signatures, ("mandate", "reviewer"), o)
        require(
            o["schema"] == "offline_paper_collection.v1"
            and o["authority"] == "NONE"
            and plan["authority"] == "NONE"
            and o["plan"] == digest(plan)
            and self.revision == self.receiver_revision == plan["revision"] == o["revision"]
            and o["journal"] == self.journal
            and is_digest_v1(self.journal)
            and o["keys"] == digest(self.keys)
            and o["lane"] in ("LANE_2", "LANE_5")
            and o["source"] in ("FIXTURE", "PUBLIC")
            and o["session"] == name
            and name in plan["development"] + plan["comparison"] + plan["replication"]
            and type(o["duration"]) is int
            and 0 < o["duration"] <= 7200
            and _time(o["gap"])
            and o["gap"] <= o["duration"]
            and _time(o["issued"])
            and _time(o["expires"])
            and o["issued"] < o["expires"]
            and (self.revoked_at is None or _time(self.revoked_at)),
            "ORDER",
        )
        if o["source"] == "PUBLIC":
            require(self.receiver is not None and self.checkout is not None, "INSTALLATION")
            check_installation(self.receiver, self.checkout, self.revision, o["receiver_sha256"])
        if name in plan["development"]:
            require(
                (
                    o["issued"] <= plan["target"]["registered"]
                    or (
                        o["source"] == "PUBLIC"
                        and "batch" in o
                        and o["batch"]["opens"] <= o["issued"] < plan["target"]["holdout"]
                        and name == f"scheduled-{o['batch']['run']}-s{o['lane'][-1]}"
                        and o["batch"]["revision"] == o["revision"]
                    )
                )
                and o["development"] is None,
                "DEVELOP_ORDER",
            )
        else:
            require(
                o["issued"] >= plan["target"]["holdout"] and is_digest_v1(o["development"]),
                "MODEL_ORDER",
            )
        return o

    def current(self, t):
        return (
            _time(t)
            and self.order["issued"] <= t < self.order["expires"]
            and (self.revoked_at is None or t < self.revoked_at)
        )


@dataclass(frozen=True)
class Packet:
    sequence: int
    received: float
    sample: originals.Sample | None
    rejection: str | None = None
    rejected_bodies: tuple = ()


@dataclass(frozen=True)
class End:
    at: float
    signatures: dict


def _raw(sample, source):
    m = sample.market
    bodies = m.original_bodies or {}
    rows = {}
    for label, receipt in m.source_observations.items():
        raw = bodies.get(label)
        if source == "PUBLIC":
            require(
                receipt.transport_class
                in ("FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1", "PUBLIC_FUNDING_WEBSOCKET_V1")
                and raw is not None,
                "PUBLIC_ORIGINAL",
            )
        if raw is None and receipt.transport_class == "FIXTURE":
            raw = json.dumps(receipt.payload).encode()
        require(type(raw) is bytes and sha256(raw).hexdigest() == receipt.body_sha256, "BODY")
        rows[label] = raw.hex()
    if m.funding_selection:
        current = m.funding_selection.current
        require(sha256(current.body).hexdigest() == current.receipt.body_sha256, "FUNDING_SOURCE")
        rows["funding_current"] = current.body.hex()
    return rows


def completion(order, head, count, end):
    return dict(
        schema="offline_paper_end.v1",
        order=digest(order),
        count=count,
        head=head,
        at=end,
        authority="NONE",
    )


def coverage(times, start, duration, hard, end, gap):
    """The end is a signed clock receipt, never a fabricated market tick."""
    if start is None or not times or start not in times:
        return False
    target = start + duration
    if not (target <= end <= hard and times[-1] <= target):
        return False
    segment = times[times.index(start) :] + [target]
    return all(0 <= b - a <= gap for a, b in zip(segment, segment[1:]))


class Stream:
    """Persist each packet before exposing it. The producer closes the sequence independently."""

    def __init__(self, root, plan, name, packets, release):
        originals.workspace(root)
        self.release = release
        self.plan = plan
        self.name = name
        self.order = release.verify(plan, name)
        self.identity = digest(self.order)
        self.directory = root / "capture" / self.identity
        self.window = None
        if packets != () and "batch" in self.order:
            from scripts.ops.paper_evidence_v1.replay import window

            self.window = window(self.directory, release)
        self.packets = iter(packets)
        self.samples = []
        self.end = None
        self.head = self.identity
        self.count = 0
        self.first = None
        retain(self.directory / "order.json", dict(order=self.order, signatures=release.signatures))

        self.last = 0

    def __iter__(self):
        for packet in self.packets:
            sample = self.accept(packet)
            if self.end is not None:
                return
            if sample is not None:
                yield sample
        raise ValueError("PAPER_END_MISSING")

    def accept(self, packet):
        """Push one real packet through the identical signed stream contract."""
        require(self.end is None, "SEALED")
        previous = self.samples[-1] if self.samples else None
        last = self.last
        if type(packet) is End:
            require(
                self.first is not None
                and self.release.current(packet.at)
                and last <= packet.at <= self.first + 7200
                and not any(True for _ in self.packets),
                "END",
            )
            body = completion(self.order, self.head, self.count, packet.at)
            _signed(self.release.keys, packet.signatures, ("producer", "reviewer"), body)
            self.end = packet.at
            self.seal = retain(
                self.directory / "end.json", dict(body=body, signatures=packet.signatures)
            )
            return
        require(
            type(packet) is Packet
            and type(packet.sequence) is int
            and packet.sequence == self.count
            and self.release.current(packet.received)
            and packet.received > last,
            "SEQUENCE",
        )
        self.first = self.first or packet.received
        require(packet.received < self.first + 7200, "HARD_END")
        s = packet.sample
        if s is None:
            require(
                isinstance(packet.rejection, str)
                and packet.rejection.strip()
                and all(type(b) is bytes for b in packet.rejected_bodies),
                "REJECTION",
            )
            evidence = None
            bodies = [b.hex() for b in packet.rejected_bodies]
            self.last = packet.received
        else:
            require(
                type(s) is originals.Sample
                and not packet.rejected_bodies
                and packet.rejection is None
                and packet.received == s.market.observed_unix
                and s.market.slot.lane_id == self.order["lane"]
                and s.market.market_event_unix > self.order["issued"]
                and self.release.current(s.booked)
                and s.booked < self.first + 7200,
                "PACKET",
            )
            s.verify(self.plan, previous)
            bodies = _raw(s, self.order["source"])
            evidence = s.evidence()
            self.last = s.booked
        row = dict(
            previous=self.head,
            sequence=self.count,
            received=packet.received,
            point=evidence,
            rejection=packet.rejection,
            bodies=bodies,
        )
        if s is not None and s.market.funding_selection:
            row["funding_receipt"] = plain(s.market.funding_selection.current.receipt)
        self.head = retain(self.directory / f"{self.count}.packet", row)
        self.count += 1
        if s is not None:
            self.samples.append(s)
            return s

    def covered(self, processed, start, hard):
        if self.window:
            require(
                self.window["end"] == completion(self.order, self.head, self.count, self.end)
                and self.window["points"] == digest([s.evidence() for s in processed]),
                "SIGNED_WINDOW",
            )
            return True
        return coverage(
            [s.booked for s in processed],
            start,
            self.order["duration"],
            min(hard, self.first + 7200),
            self.end,
            self.order["gap"],
        )

    def finish(self, processed, start, duration, hard):
        require(
            self.end is not None
            and processed
            and len(self.samples) == len(processed)
            and duration == self.order["duration"],
            "TRUNCATED",
        )
        return dict(
            order=self.identity,
            seal=self.seal,
            head=self.head,
            count=self.count,
            tape=tape_key(self.name, processed),
            end=self.end,
            covered=self.covered(processed, start, hard),
        )


def collect_one(root, plan_key, name, release, packets, *, prior=None, on_decision=None):
    """Single development session. Stop before training or requesting another run."""
    originals.workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(name in plan["development"], "DEVELOP_ONLY")
    prior = max(prior or 0, plan["target"]["registered"])
    stream = Stream(root, plan, name, packets, release)
    samples = []
    for sample in stream:
        if not samples:
            decision = retain(
                stream.directory / "decision.json",
                dict(
                    order=stream.identity,
                    session=name,
                    point=sample.evidence(),
                    action="OBSERVE",
                    authority="NONE",
                ),
            )
            if on_decision is not None:
                on_decision(sample, decision)
        samples.append(sample)
    require(
        samples and stream.covered(samples, samples[0].booked, stream.first + 7200),
        "DEVELOP_COVERAGE",
    )
    require(
        samples[0].market.market_event_unix > prior and stream.end < plan["target"]["holdout"],
        "SPLIT",
    )
    row = originals.observe(root, plan_key, name, samples, trusted=tape_key(name, samples))
    link = dict(
        session=name,
        order=stream.identity,
        seal=stream.seal,
        source=row["source"],
        decision=digest(
            checked(
                stream.directory / "decision.json",
                digest(
                    dict(
                        order=stream.identity,
                        session=name,
                        point=row["points"][0],
                        action="OBSERVE",
                        authority="NONE",
                    )
                ),
            )
        ),
        row=row["row"],
    )
    retain(stream.directory / "export.json", link)
    return stream, samples, link


def _check_development(root, proof, keys):
    for item in proof["history"]:
        path = root / "capture" / item["order"]
        checked(path / "export.json", digest(item))
        decision = checked(path / "decision.json", item["decision"])
        order = originals.study.read_v1(path / "order.json")
        require(
            digest(order["order"]) == item["order"] and order["order"]["keys"] == digest(keys),
            "ORDER",
        )
        _signed(keys, order["signatures"], ("mandate", "reviewer"), order["order"])
        end = checked(path / "end.json", item["seal"])
        _signed(keys, end["signatures"], ("producer", "reviewer"), end["body"])
        require(end["body"]["order"] == item["order"], "TRAINING_SOURCE")
        points, _ = _points(path, end["body"])
        o = order["order"]
        name = o["session"]
        if "population" in proof:
            require(
                proof["plan"] == o["plan"]
                and proof["population"] == [o["source"], o["lane"], o["keys"]]
                and o["development"] is None
                and o["authority"] == "NONE",
                "LINEAGE",
            )
        require(item["session"] == name and points[0]["lane"] == o["lane"], "TRAINING_SOURCE")
        plan = checked(root / "plan.json", o["plan"])
        receipt, _ = originals.observation_from_points(plan, name, points)
        require(
            item["source"] == receipt["source"]
            and digest(decision)
            == digest(
                dict(
                    order=item["order"],
                    session=name,
                    point=points[0],
                    action="OBSERVE",
                    authority="NONE",
                )
            )
            and digest(item["row"]) == digest(receipt["row"]),
            "TRAINING_SOURCE",
        )
        checked(root / (name + ".observation"), digest(receipt))


def develop(root, plan_key, batches):
    """Reconstruct development only. No holdout or TURN file enters the training store."""
    originals.workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(set(batches) == set(plan["development"]), "INVENTORY")
    sessions = {}
    anchors = {}
    prior = plan["target"]["registered"]
    history = []
    population = set()
    for name in plan["development"]:
        release, packets = batches[name]
        stream, samples, link = collect_one(root, plan_key, name, release, packets, prior=prior)
        prior = stream.end
        population.add((stream.order["source"], stream.order["lane"], stream.order["keys"]))
        sessions[name] = samples
        anchors[name] = tape_key(name, samples)
        history.append(link)
    require(len(population) == 1, "POPULATION")
    key = originals.develop(root, plan_key, sessions, anchors=anchors)
    before, after = originals.models(root, plan_key, key)
    evidence = dict(
        plan=plan_key,
        development=key,
        history=history,
        population=list(population.pop()),
        versions=[m["version"] for m in (before, after)],
        estimates=[m["versions"][-1] for m in (before, after)],
        authority="NONE",
    )
    retain(root / (key + ".lineage"), evidence)
    return evidence


def check_lineage(root, plan, development, release, versions):
    """Match the full signed calendar to the two independently reconstructed models."""
    order = release.order
    proof = checked(root / (development + ".lineage"), order["lineage"])
    history = proof["history"]
    require(
        proof["authority"] == "NONE"
        and proof["plan"] == order["plan"] == digest(plan)
        and proof["development"] == order["development"] == development
        and proof["population"] == [order["source"], order["lane"], order["keys"]]
        and proof["versions"] == [m["version"] for m in versions]
        and digest(proof["estimates"]) == digest([m["versions"][-1] for m in versions])
        and [row["session"] for row in history] == plan["development"]
        and digest([row["row"] for row in history if row["row"] is not None])
        == digest(versions[1]["rows"]),
        "LINEAGE",
    )
    _check_development(root, proof, release.keys)
    return proof


def drive(root, plan_key, development, name, packets, *, release, assignments, arm):
    """Read each packet only when the previous evaluation has been persisted."""
    from scripts.ops import offline_paper_cycle_v1 as cycle

    originals.workspace(root)
    plan = checked(root / "plan.json", plan_key)
    o = release.verify(plan, name)
    require(
        arm in ARMS
        and name in plan["comparison"] + plan["replication"]
        and o["development"] == development
        and o["assignments"] == digest(assignments)
        and (assignments or o["source"] == "FIXTURE"),
        "RELEASE",
    )
    a, b = originals.models(root, plan_key, development)
    check_lineage(root, plan, development, release, (a, b))
    version = dict(wait=None, before=a["version"], after=b["version"])[arm]
    if assignments:
        from src.ops.ranked_slot_run_source_v1 import (
            read_ranked_paper_slot_v1,
            read_paper_entry_admission_v1,
        )

        for cfg in assignments:
            binding, _ = read_ranked_paper_slot_v1(cfg)
            require(
                read_paper_entry_admission_v1(cfg, binding).selection.repository_sha
                == plan["revision"],
                "SELECTION_REVISION",
            )
    stream = Stream(root, plan, name, packets, release)
    key = cycle.run(
        root,
        plan_key,
        development,
        name,
        stream,
        trusted=stream.identity,
        stream=stream,
        version=version,
        assignments=assignments,
        assignment_key=digest(assignments) if assignments else None,
        duration=o["duration"],
        close_lots=o.get("close_lots"),
        valid_from=o["issued"],
        valid_until=o["expires"],
        revoked_at=release.revoked_at,
    )
    return dict(result=key, folder=stream.folder.name, order=stream.identity, arm=arm)


@accounting_decimal_context_v1()
def _account(events):
    from scripts.ops.offline_flat_paper_v1 import Account

    peak = None
    drawdown = D(0)
    for row in events:
        account = Account.from_durable_dict(row["account"])
        equity = account.portfolio_state().equity
        peak = max(account.initial_equity if peak is None else peak, equity)
        drawdown = max(drawdown, peak - equity)
    # Subtracting initial capital from rounded portfolio equity loses small
    # settlement fractions. Reconcile booked components at owner precision.
    net = account.realized_pnl + account.funding_pnl - account.cumulative_fees
    return net, drawdown


def _action(row):
    result = row["result"]
    fill = result.get("fill") or {}
    return [
        result.get("decision_outcome"),
        result["status"],
        fill.get("side"),
        fill.get("quantity"),
    ]


def _prediction(row):
    return row["result"].get("entry_review", {}).get("paper_comparison", {}).get("prediction")


def _contrast(left, right):
    forecast = None
    effect = None
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        require(a["point"] == b["point"], "PAIR")
        p, q = _prediction(a), _prediction(b)
        if p and q and p["gross"] != q["gross"] and forecast is None:
            forecast = i
        if _action(a) != _action(b):
            if p and q and p["gross"] != q["gross"]:
                x, y = [r["result"]["entry_review"] for r in (a, b)]
                # The final quantity (hence fee) may differ after a legitimate sizing retry.
                # Compare the first decision at the same pre-size instead.
                attempts = [r["paper_comparison"]["attempts"] for r in (x, y)]
                first, second = [steps[0] for steps in attempts]
                if (
                    all(
                        x[k] == y[k]
                        for k in (
                            "book_digest",
                            "mark_digest",
                            "budget_digest",
                            "available_usdc",
                            "sides",
                        )
                    )
                    and first["quantity"] == second["quantity"]
                    and first["decision"] != second["decision"]
                ):
                    effect = dict(
                        index=i,
                        before=_action(a),
                        after=_action(b),
                        initial_quantity=first["quantity"],
                        attempts=attempts,
                    )
            break
        if a["account"] != b["account"]:
            break
    return dict(first_forecast_change=forecast, first_action_change=effect)


def _read_arm(root, ref, arm, order, version):
    from scripts.ops.offline_paper_cycle_v1 import read_cycle

    require(
        is_digest_v1(ref["folder"]) and ref["arm"] == arm and ref["order"] == digest(order), "ARM"
    )
    folder = root / ref["folder"]
    result, events = read_cycle(folder, ref["result"])
    settings = checked(folder / "session.json", result["session"])
    c = result["completion"]
    require(
        result["session"] == ref["folder"]
        and settings["model"] == version
        and settings["requested_version"] == version
        and settings["session"] == order["session"]
        and settings["stream"] == c["order"] == digest(order)
        and settings["plan"] == order["plan"]
        and settings["development"] == order["development"]
        and settings["duration"] == order["duration"]
        and settings["close_lots"] == order.get("close_lots")
        and (settings["assignment_key"] or digest([])) == order["assignments"]
        and settings["valid_from"] == order["issued"]
        and settings["valid_until"] == order["expires"]
        and c["tape"] == digest([order["session"], [r["point"] for r in events]]),
        "PAIR",
    )
    feedback = result["feedback"]
    net, dd = _account(events)
    for row in events:
        p = _prediction(row)
        if p:
            body = p["card"]["body"]
            require(
                p["model"] == version
                and p["expected_net_quote"]
                == p["gross"] * float(body["notional_quote"]) - float(body["total_cost_quote"])
                and p["choice"] == ("ENTER" if p["expected_net_quote"] > 0 else "WAIT"),
                "NET_FORECAST",
            )
    problems = []
    if not result["covered"] or not c["covered"]:
        problems.append("INCOMPLETE")
    if feedback["open_position"]:
        problems.append("OPEN")
    elif net != D(feedback["realized_after_fees_and_funding"]):
        raise ValueError("PAPER_NET")
    if (
        result["pending"]
        or any(x.get("measurement") is None for x in feedback["observations"])
        or any(x.get("error") or x.get("opportunity") is None for x in result["outcomes"])
    ):
        problems.append("UNMEASURED")
    statuses = Counter(r["result"]["status"] for r in events)
    if statuses["BLOCKED"]:
        problems.append("BLOCKED")
    if arm == "wait":
        require(not feedback["observations"] and not statuses["FIRST_FILL_BOOKED"], "CONTROL")
    return (
        events,
        c,
        dict(
            statuses=dict(statuses),
            net=None if feedback["open_position"] else str(net),
            drawdown=str(dd),
            problems=problems,
            forecasts=len(feedback["observations"]),
            openings=statuses["FIRST_FILL_BOOKED"],
        ),
    )


def audit_capture(root, release, plan, c, events):
    o = release.verify(plan, release.order["session"])
    path = root / "capture" / digest(o)
    require(
        checked(path / "order.json", digest(dict(order=o, signatures=release.signatures)))["order"]
        == o,
        "ORDER",
    )
    end = checked(path / "end.json", c["seal"])
    body = completion(o, c["head"], c["count"], c["end"])
    require(end["body"] == body and release.current(c["end"]), "END")
    _signed(release.keys, end["signatures"], ("producer", "reviewer"), body)
    points, first = _points(path, body)
    require(points == [r["point"] for r in events], "CAPTURE")
    if "batch" in o:
        from scripts.ops.paper_evidence_v1.replay import window

        clock = window(path, release)
        require(
            c["covered"] and clock["end"] == body and clock["points"] == digest(points), "CLOCK"
        )
        return first
    times = [p["booked"] for p in points]
    start = next(
        (
            r["point"]["booked"]
            for r in events
            if r["result"]["status"] in ("EVALUATED", "ENTRY_DECIDED", "FIRST_FILL_BOOKED")
        ),
        None,
    )
    require(
        c["covered"] == coverage(times, start, o["duration"], first + 7200, c["end"], o["gap"]),
        "CLOCK",
    )
    return first


def _points(path, body):
    head = body["head"]
    points = []
    for i in reversed(range(body["count"])):
        packet = checked(path / f"{i}.packet", head)
        require(packet["sequence"] == i, "SEQUENCE")
        head = packet["previous"]
        if packet["point"] is not None:
            point = packet["point"]
            for key, receipt in point["receipts"].items():
                require(
                    sha256(bytes.fromhex(packet["bodies"][key])).hexdigest()
                    == receipt["body_sha256"],
                    "BODY",
                )
            points.append(point)
    require(head == body["order"] and points, "CAPTURE")
    return points[::-1], packet["received"]


def _phase(plan, phase, sessions):
    """Keep both paired baselines on the same eligible sessions, in calendar order."""
    deltas = {"before": [], "wait": []}
    reasons = []
    included = []
    for name in plan[phase]:
        arms = sessions[name]["arms"]
        problems = [name + ":" + arm + ":" + p for arm in ARMS for p in arms[arm]["problems"]]
        if not all(arms[k]["forecasts"] for k in ("before", "after")):
            problems.append(name + ":NO_FORECAST")
        reasons.extend(problems)
        if D(arms["after"]["drawdown"]) > D(plan["max_drawdown"]):
            # A risk breach blocks the proposal but must not remove a losing observation.
            reasons.append(name + ":DRAWDOWN")
        if problems:
            continue
        included.append(name)
        for key in deltas:
            deltas[key].append(paired_delta(arms["after"]["net"], arms[key]["net"]))
    stats = {}
    for key, values in deltas.items():
        if len(values) < 2:
            reasons.append(key + ":COVERAGE")
            continue
        stats[key] = dict(n=len(values), **paired_margin(values, plan))
        if not stats[key]["above_minimum"]:
            reasons.append(key + ":MARGIN")
    return dict(
        planned=plan[phase],
        included=included,
        deltas={k: list(map(str, v)) for k, v in deltas.items()},
        stats=stats,
        reasons=reasons,
    )


@accounting_decimal_context_v1()
def _comparison(root, plan_key, development, releases, results):
    """Reconstruct the report from the signed inputs without publishing it."""
    originals.workspace(root)
    plan = checked(root / "plan.json", plan_key)
    originals.check_design(
        plan["revision"],
        plan["development"],
        plan["comparison"],
        plan["replication"],
        D(plan["minimum_delta"]),
        D(plan["max_drawdown"]),
        D(plan["uncertainty"]),
        D(plan["limit"]),
    )
    versions = originals.models(root, plan_key, development)
    names = plan["comparison"] + plan["replication"]
    require(set(releases) == set(results) == set(names), "INVENTORY")
    last = plan["target"]["holdout"]
    sessions = {}
    phases = {}
    for phase in ("comparison", "replication"):
        for name in plan[phase]:
            release = releases[name]
            order = release.verify(plan, name)
            proof = check_lineage(root, plan, development, release, versions)
            require(set(results[name]) == set(ARMS), "ARMS")
            events = {}
            arms = {}
            closure = None
            for arm, version in zip(ARMS, [None, *[m["version"] for m in versions]], strict=True):
                events[arm], c, arms[arm] = _read_arm(root, results[name][arm], arm, order, version)
                require(closure is None or c == closure, "UNEQUAL_TAPE")
                closure = c
            first = audit_capture(root, release, plan, closure, events["wait"])
            require(last < first and last < events["wait"][0]["point"]["event"], "OVERLAP")
            last = closure["end"]
            for arm, model in zip(("before", "after"), versions, strict=True):
                require(
                    all(
                        not _prediction(row)
                        or _prediction(row)["gross"] == model["versions"][-1]["gross"]
                        for row in events[arm]
                    ),
                    "ESTIMATE",
                )
            effect = _contrast(events["before"], events["after"])
            require(
                all(
                    row["account"]["contract"]["quote_currency"] == plan["quote"]
                    and row["account"]["contract"] == row["point"]["contract"]
                    for rows in events.values()
                    for row in rows
                ),
                "ACCOUNT_CONTRACT",
            )
            sessions[name] = dict(
                arms=arms,
                contrast=effect,
                tape=closure["tape"],
                order=digest(order),
                first=first,
                end=last,
                phase=phase,
            )
        phases[phase] = _phase(plan, phase, sessions)
    return dict(
        lineage=digest(proof),
        versions=proof["versions"],
        criteria={k: plan[k] for k in ("minimum_delta", "max_drawdown", "uncertainty")},
        source=proof["population"][0],
        quote=plan["quote"],
        plan=plan_key,
        development=development,
        results=results,
        phases=phases,
        sessions=sessions,
        changed=versions[0]["versions"][-1]["gross"] != versions[1]["versions"][-1]["gross"],
        proposal_only=all(not v["reasons"] for v in phases.values()),
        authority="NONE",
    )


def compare(root, plan_key, development, releases, results):
    """Compare actual E4 accounts. Reference and replication are separate calendars."""
    report = _comparison(root, plan_key, development, releases, results)
    retain(root / (digest(report) + ".comparison"), report)
    return report


def read_comparison(root, key, *, plan_key, development, releases, results):
    """Require the original pinned report and recheck both phases without repairing files."""
    originals.workspace(root)
    require(is_digest_v1(key), "COMPARISON")
    report = checked(root / (key + ".comparison"), key)
    with originals.verify_existing():
        expected = _comparison(root, plan_key, development, releases, results)
    require(digest(expected) == key, "COMPARISON")
    return report
