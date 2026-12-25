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


def retain(path, value):
    if path.name == "plan.json":
        workspace(path.parent)
    if _verify_existing.get():
        pin = digest(value)
        checked(path, pin)
        return pin
    study.publish_v1(path, value)
    require(study.read_v1(path) == value, "READBACK")
    return digest(value)


def checked(path, anchor):
    value = study.read_v1(path)
    require(digest(value) == anchor, "ANCHOR")
    return value


def tape_key(name, samples):
    return digest([name, [s.evidence() for s in samples]])


def followup(sample, start, target):
    goal = start + 60 * target["minutes"]
    m = sample.market
    return (
        min(m.market_event_unix, m.book_event_unix) >= goal
        and sample.reviewed <= goal + target["max_lag"]
    )


def observe(root, plan_key, name, samples, *, trusted):
    """One registered observation per training session, including failures. No fill needed."""
    workspace(root)
    plan = checked(root / "plan.json", plan_key)
    target = plan["target"]
    require(
        name in plan["development"] and samples and tape_key(name, samples) == trusted, "ORIGINAL"
    )
    first = samples[0]
    start = first.reviewed
    require(
        target["registered"] < first.market.market_event_unix
        and samples[-1].booked < target["holdout"],
        "SPLIT",
    )
    first.verify(plan)
    retain(
        root / (name + ".start"),
        dict(
            plan=plan_key, session=name, action="OBSERVE", point=first.evidence(), authority="NONE"
        ),
    )
    previous = None
    measured = None
    for sample in samples:
        sample.verify(plan, previous)
        if measured is None and followup(sample, start, target):
            measured = sample
        previous = sample
    receipt = dict(
        plan=plan_key,
        session=name,
        source=trusted,
        action="OBSERVE",
        authority="NONE",
        points=[s.evidence() for s in samples],
        status="UNMEASURED",
        row=None,
    )
    if measured and measured.reviewed < first.market.trade_deadline:
        receipt.update(
            status="MEASURED",
            row=dict(
                session=name,
                plan=digest(target),
                start=start,
                end=start + 60 * target["minutes"],
                known=measured.reviewed,
                source=trusted,
                first=float(first.market.mark),
                last=float(measured.market.mark),
            ),
        )
    retain(root / (name + ".observation"), receipt)
    return receipt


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
        study.save(root / (model["version"] + ".model"), model)
        versions.append(model["version"])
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
    for name in checked(root / "plan.json", plan_key)["development"]:
        receipt = study.read_v1(root / (name + ".observation"))
        start = study.read_v1(root / (name + ".start"))
        require(
            start["plan"] == receipt["plan"] == plan_key
            and start["session"] == receipt["session"] == name
            and start["point"] == receipt["points"][0]
            and manifest["originals"][name]
            == digest([name, receipt["points"]])
            == receipt["source"],
            "SOURCE",
        )
        if receipt["row"] is not None:
            rows.append(receipt["row"])
    require(rows == b["rows"], "MODEL")
    return a, b
