"""Prospective FLAT observations for local comparisons. No scheduled intake or runtime grants."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from types import SimpleNamespace
import re
from pathlib import Path

from scripts.ops.autonomy_control_v1.entwicklungsakte import private
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

from src.experiments import flat_entry_study_v1 as study
from src.ops.instrument_card_stream_v1 import plain, validate_card_market_v1

digest = study.digest


def require(ok, code):
    if not ok:
        raise ValueError("OFFLINE_FLAT_" + code)


@dataclass(frozen=True)
class Sample:
    market: object
    reviewed: float
    booked: float

    def evidence(self):
        m = self.market
        return dict(
            sources=m.source_hashes,
            native=m.slot.native_id,
            instrument=m.slot.instrument_id,
            lane=m.slot.lane_id,
            event=m.market_event_unix,
            book=m.book_event_unix,
            received=m.observed_unix,
            reviewed=self.reviewed,
            booked=self.booked,
            mark=str(m.mark),
            deadline=m.trade_deadline,
            contract=plain(m.native_contract),
            policy=plain(m.policy),
            receipts={k: plain(v) for k, v in m.source_observations.items()},
        )

    def verify(self, plan, previous=None):
        m = self.market
        target = plan["target"]
        require(
            m.slot.lane_id in {"LANE_2", "LANE_5"}
            and (m.slot.instrument_id, m.slot.native_id) == (target["instrument"], target["native"])
            and scope(m) == plan["market"],
            "MARKET",
        )
        require(
            all(type(t) in (float, int) and isfinite(t) for t in (self.reviewed, self.booked))
            and m.observed_unix <= self.reviewed <= self.booked < m.trade_deadline
            and (
                previous is None
                or (
                    previous.booked < m.observed_unix
                    and previous.market.market_event_unix < m.market_event_unix
                )
            ),
            "TIME",
        )
        validate_card_market_v1(
            m,
            bound=SimpleNamespace(
                instrument_id=target["instrument"], venue_native_id=target["native"]
            ),
            lane_id=m.slot.lane_id,
            now=self.booked,
            previous_market=previous.market if previous else None,
        )


def scope(market):
    return digest(
        plain(dict(slot=market.slot, contract=market.native_contract, policy=market.policy))
    )


def check_design(
    revision, development, comparison, replication, minimum_delta, max_drawdown, uncertainty, limit
):
    """Apply the same calendar and economic constraints on registration and cold reads."""
    names = [*development, *comparison, *replication]
    require(
        re.fullmatch("[0-9a-f]{40}", revision)
        and len(development) >= 3
        and min(len(comparison), len(replication)) >= 2
        and len(set(names)) == len(names)
        and all(re.fullmatch("[A-Za-z0-9_-]{1,80}", name) for name in names)
        and all(
            type(v) is Decimal and v.is_finite() and v >= 0
            for v in (minimum_delta, max_drawdown, uncertainty, limit)
        )
        and limit > 0
        and uncertainty > 0,
        "DESIGN",
    )


def register(
    market,
    *,
    revision,
    side,
    minutes,
    registered,
    holdout,
    max_lag,
    limit,
    development,
    comparison,
    replication,
    minimum_delta,
    max_drawdown,
    uncertainty,
):
    """Calendars contain ordered, independent session IDs. Delta and drawdown in quote."""
    target = study.register(
        market.slot.instrument_id,
        market.slot.native_id,
        side,
        minutes,
        registered,
        holdout,
        max_lag,
    )
    check_design(
        revision,
        development,
        comparison,
        replication,
        minimum_delta,
        max_drawdown,
        uncertainty,
        limit,
    )
    return dict(
        schema="offline_flat_calendar.v1",
        revision=revision,
        target=target,
        market=scope(market),
        development=list(development),
        comparison=list(comparison),
        replication=list(replication),
        minimum_delta=str(minimum_delta),
        max_drawdown=str(max_drawdown),
        uncertainty=str(uncertainty),
        limit=str(limit),
        quote=market.slot.quote_currency,
        authority="NONE",
    )


def workspace(root):
    private(root)
    require(
        not root.is_relative_to(Path(__file__).resolve().parents[2])
        and not root.is_relative_to(Path.home() / ".local/state/peak_trade"),
        "ROOT",
    )
    require_nonlive_write_paths_v1(root)


_verify_existing = ContextVar("offline_flat_verify_existing", default=False)


@contextmanager
def verify_existing():
    """Replay retain calls as mandatory readbacks. Never repair missing evidence."""
    token = _verify_existing.set(True)
    try:
        yield
    finally:
        _verify_existing.reset(token)


_draft = ContextVar("offline_flat_draft", default=None)


@contextmanager
def preview_outputs(paths):
    """Compute specified derivatives in memory. All other retains require originals."""
    require(not _verify_existing.get() and _draft.get() is None, "PREVIEW")
    outputs = {}
    token = _draft.set((frozenset(paths), outputs))
    try:
        yield outputs
    finally:
        _draft.reset(token)


def retain(path, value):
    if path.name == "plan.json":
        workspace(path.parent)
    draft = _draft.get()
    if _verify_existing.get() or draft is not None:
        pin = digest(value)
        if not _verify_existing.get() and path in draft[0]:
            require(path not in draft[1], "DUPLICATE_OUTPUT")
            draft[1][path] = value
        else:
            checked(path, pin)
        return pin
    study.publish_v1(path, value)
    require(study.read_v1(path) == value, "READBACK")
    return digest(value)


def checked(path, anchor):
    draft = _draft.get()
    if not _verify_existing.get() and draft is not None and path in draft[1]:
        value = draft[1][path]
    else:
        value = study.read_v1(path)
    require(digest(value) == anchor, "ANCHOR")
    return value


def tape_key(name, samples):
    return digest([name, [s.evidence() for s in samples]])


def _at_target(event, book, reviewed, due, max_lag):
    return min(event, book) >= due and reviewed <= due + max_lag


def followup(sample, start, target):
    m = sample.market
    return _at_target(
        m.market_event_unix,
        m.book_event_unix,
        sample.reviewed,
        start + 60 * target["minutes"],
        target["max_lag"],
    )


def _verify_points(target, points, *, shadow=False):
    first = points[0]
    previous = None
    for point in points:
        require(
            point["lane"] == first["lane"]
            and point["lane"] in (("LANE_1", "LANE_4") if shadow else ("LANE_2", "LANE_5"))
            and point["instrument"] == target["instrument"]
            and point["native"] == target["native"],
            "MARKET",
        )
        require(
            all(
                type(point[k]) in (int, float) and isfinite(point[k])
                for k in ("event", "book", "received", "reviewed", "booked", "deadline")
            )
            and max(point["event"], point["book"])
            <= point["received"]
            <= point["reviewed"]
            <= point["booked"]
            < point["deadline"]
            and (
                previous is None
                or (previous["booked"] < point["received"] and previous["event"] < point["event"])
            ),
            "TIME",
        )
        previous = point


def observation_from_points(plan, name, points, *, shadow=False):
    """Derive one observation and its timing from the ordered, anchored points."""
    target = plan["target"]
    require(name in plan["development"] and points, "ORIGINAL")
    _verify_points(target, points, shadow=shadow)
    first = points[0]
    start = first["reviewed"]
    due = start + 60 * target["minutes"]
    latest = due + target["max_lag"]
    deadline = first["deadline"]
    require(
        target["registered"] < first["event"] and points[-1]["booked"] < target["holdout"], "SPLIT"
    )
    source = digest([name, points])
    timing = dict(
        start=start,
        due=due,
        latest=latest,
        deadline=deadline,
        decision_point=digest(first),
        observation=None,
        reason=None,
    )
    row = None
    # All rows, including those after the outcome, have already been checked.
    for index, point in enumerate(points):
        if not index:
            continue
        if point["reviewed"] >= deadline:
            timing["reason"] = "TRADE_DEADLINE"
            break
        if point["reviewed"] > latest:
            timing["reason"] = "LATE"
            break
        if not _at_target(point["event"], point["book"], point["reviewed"], due, target["max_lag"]):
            continue
        timing["observation"] = dict(
            index=index,
            point=digest(point),
            event=point["event"],
            book=point["book"],
            known=point["reviewed"],
            lag_seconds=point["reviewed"] - due,
        )
        row = dict(
            session=name,
            plan=digest(target),
            start=start,
            end=due,
            known=point["reviewed"],
            source=source,
            first=float(first["mark"]),
            last=float(point["mark"]),
        )
        break
    else:
        timing["reason"] = "TRADE_DEADLINE" if due >= deadline else "NO_MATURE_POINT"
    receipt = dict(
        plan=digest(plan),
        session=name,
        source=source,
        action="OBSERVE",
        authority="NONE",
        points=points,
        status="MEASURED" if row else "UNMEASURED",
        row=row,
    )
    return receipt, timing


def observe(root, plan_key, name, samples, *, trusted):
    """One registered observation per training session, including failures. No fill needed."""
    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(
        name in plan["development"] and samples and tape_key(name, samples) == trusted, "ORIGINAL"
    )
    first = samples[0]
    target = plan["target"]
    require(
        target["registered"] < first.market.market_event_unix
        and samples[-1].booked < target["holdout"],
        "SPLIT",
    )
    previous = None
    for sample in samples:
        sample.verify(plan, previous)
        if previous is None:
            retain(
                root / (name + ".start"),
                dict(
                    plan=plan_key,
                    session=name,
                    action="OBSERVE",
                    point=first.evidence(),
                    authority="NONE",
                ),
            )
        previous = sample
    receipt, _ = observation_from_points(plan, name, [sample.evidence() for sample in samples])
    require(receipt["source"] == trusted, "ORIGINAL")
    retain(root / (name + ".observation"), receipt)
    return receipt


def verify_estimates(target, rows, model):
    """Check the persisted Flat series without calling the fitting routine."""
    from fractions import Fraction
    from math import sqrt
    from statistics import stdev

    require(target["side"] in ("BUY", "SELL") and len(rows) >= 2, "ESTIMATE")
    parent = digest(target)
    total = Fraction()
    values = []
    steps = []
    sessions = set()
    for count, row in enumerate(rows, 1):
        require(row["session"] not in sessions and row["plan"] == digest(target), "ESTIMATE")
        sessions.add(row["session"])
        first, last = row["first"], row["last"]
        require(
            all(type(x) in (float, int) and isfinite(x) and x > 0 for x in (first, last)),
            "ESTIMATE",
        )
        change = (last - first) if target["side"] == "BUY" else (first - last)
        value = change / first
        require(isfinite(value), "ESTIMATE")
        values.append(value)
        # Match the owner's binary price returns. Sum them exactly, then
        # round the sum once before dividing by the observation count.
        total += Fraction.from_float(value)
        step = dict(
            parent=parent,
            receipt=digest(row),
            known=row["known"],
            count=count,
            gross=float(total) / count,
            standard_error=stdev(values) / sqrt(count) if count > 1 else None,
        )
        steps.append(step)
        parent = digest(step)
    expected = dict(
        plan=target, rows=rows, versions=steps, version=parent, sessions=sorted(sessions)
    )
    require(digest(model) == digest(expected), "ESTIMATE")


def save_estimate(root, target, rows, model):
    """Require the same independently checked model on disk before publishing its pin."""
    verify_estimates(target, rows, model)
    version = model["version"]
    expected = digest(model)
    stored = study.save(root / (version + ".model"), model)
    require(digest(stored) == expected, "ESTIMATE_READBACK")
    return version


def develop(root, plan_key, sessions, *, anchors):
    """Reconstruct every admitted point from original receipts, even on a cold read."""
    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    require(set(sessions) == set(anchors) == set(plan["development"]), "INVENTORY")
    rows = []
    latest = plan["target"]["registered"]
    for name in plan["development"]:
        samples = sessions[name]
        report = observe(root, plan_key, name, samples, trusted=anchors[name])
        require(samples[0].market.market_event_unix > latest, "OVERLAP")
        latest = samples[-1].booked
        if report["row"]:
            rows.append(report["row"])
    require(len(rows) >= 3, "COLD_START")
    versions = []
    for size in (len(rows) - 1, len(rows)):
        model = study.fit(plan["target"], rows[:size])
        versions.append(save_estimate(root, plan["target"], rows[:size], model))
    return retain(
        root / "development.json",
        dict(plan=plan_key, originals=anchors, versions=versions, authority="NONE"),
    )


def models(root, plan_key, development):
    workspace(root)
    manifest = checked(root / "development.json", development)
    require(manifest["plan"] == plan_key, "PLAN")
    a, b = [study.load(root / (v + ".model"), v) for v in manifest["versions"]]
    require(a["rows"] == b["rows"][:-1] and b["versions"][-1]["parent"] == a["version"], "PARENT")
    rows = []
    plan = checked(root / "plan.json", plan_key)
    latest = plan["target"]["registered"]
    for name in plan["development"]:
        receipt = study.read_v1(root / (name + ".observation"))
        points = receipt["points"]
        expected, _ = observation_from_points(plan, name, points)
        require(manifest["originals"][name] == expected["source"], "SOURCE")
        require(digest(receipt) == digest(expected), "ATTRIBUTION")
        checked(
            root / (name + ".start"),
            digest(
                dict(
                    plan=plan_key, session=name, action="OBSERVE", point=points[0], authority="NONE"
                )
            ),
        )
        require(points[0]["event"] > latest, "OVERLAP")
        latest = points[-1]["booked"]
        if expected["row"] is not None:
            rows.append(expected["row"])
    require(a["plan"] == b["plan"] == plan["target"] and digest(rows) == digest(b["rows"]), "MODEL")
    verify_estimates(plan["target"], rows[:-1], a)
    verify_estimates(plan["target"], rows, b)
    return a, b
