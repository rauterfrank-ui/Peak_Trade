"""Automatic 08c assembly from read-only, independently catalogued offline research feeds."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_storage_v1 as storage
from scripts.ops import offline_schedule_external_v1 as external
from scripts.ops import offline_schedule_observer_v1 as observer
from scripts.ops import offline_schedule_preparation_v1 as preparation
from scripts.ops import offline_schedule_protocol_v1 as protocol
from scripts.ops import offline_schedule_provenance_v1 as trace
from scripts.ops import offline_schedule_research_v1 as research
from src.experiments import scheduled_core_learning_v1 as core

ctx, s, h = research.context, research.s, research.h
custody = research.closure.execution.custody
_check, _read, _save = s._check, research._read, research.roles._save
CHANNELS = (
    "labels",
    "forecast",
    "protocol",
    "execution",
    "reference",
    "failures",
    "books",
    "first",
    "second",
    "statements",
)


def frame_of(data):
    # Native receipts hash CSV bytes. Sorted JSON object keys would change the
    # feature order, so preserve the publisher's ordered columns and index label.
    _check(set(data) == {"columns", "rows", "index_name"}, "SUPPLY_CONTEXT_TABLE")
    columns, rows = data["columns"], data["rows"]
    _check(
        isinstance(columns, list)
        and all(type(k) is str for k in columns)
        and len(set(columns)) == len(columns)
        and {"decision_time", "is_final"} <= set(columns)
        and (data["index_name"] is None or type(data["index_name"]) is str)
        and isinstance(rows, list)
        and rows
        and all(
            isinstance(row, dict)
            and set(row) == set(columns)
            and isinstance(row["decision_time"], str)
            and row["is_final"] is True
            for row in rows
        ),
        "SUPPLY_CONTEXT_BARS",
    )
    frame = pd.DataFrame.from_records(rows, columns=columns)
    frame.index = pd.DatetimeIndex(
        [pd.Timestamp(r["decision_time"]) for r in rows], name=data["index_name"]
    )
    _check(
        str(frame.index.tz) == "UTC"
        and frame.index.is_unique
        and frame.index.is_monotonic_increasing,
        "SUPPLY_CONTEXT_TIME",
    )
    frame["decision_time"] = frame.index
    return frame


def _roots(root, records, register):
    seen = [s._identity(root)]
    result = []
    for path in (Path(records), Path(register)):
        custody.signals._layout(path)
        key = s._identity(path)
        _check(
            all(not key.is_relative_to(v) and not v.is_relative_to(key) for v in seen)
            and not os.path.lexists(path / "PAUSE"),
            "STUDY_ORIGIN",
        )
        seen.append(key)
        result.append(custody._identity(path))
    return result


def bind(root, spec, windows, series=None, first_choices=None):
    """Pin feed identities and the future grid before the first development day."""
    _check(
        set(spec) - {"storage", "journal", "preparation", "qualification", "observation"}
        == {"records", "register", "channels", "windows"},
        "STUDY_POLICY",
    )
    if "storage" in spec:
        storage.bind(spec["storage"], root, spec)
    ids = spec["channels"]
    _check(
        set(ids) == set(CHANNELS)
        and all(s.pin(v) for v in ids.values())
        and len(set(ids.values())) == len(ids)
        and set(spec["windows"]) == set(windows),
        "STUDY_CHANNELS",
    )
    if set(ids.values()) & set(external.ORIGINS.values()):
        _check(all(ids[k] == v for k, v in external.ORIGINS.items()), "STUDY_PUBLIC_PAIR")
    paths = _roots(root, spec["records"], spec["register"])
    days = {}
    last = 0
    for opening in sorted(windows, key=int):
        period = spec["windows"][opening]
        first, final = ctx._at(period["start"]), ctx._at(period["end"])
        boundary = int(opening) + s.DAY
        _check(
            set(period) == {"start", "end"}
            and first % s.MIN == final % s.MIN == 0
            and max(last, boundary + s.master.CRON * ctx.NS) < first < final
            and final + s.MIN < ctx._at(windows[opening]["first_close"]) - s.MIN,
            "STUDY_PERIOD",
        )
        last = final
        if series is not None:
            [(_, day)] = research.planning._selected(series, int(opening))
            window = dict(native=day["native"], **period)
            if "xperp" in day:
                _check(
                    "qualification" in spec
                    and all(ids[k] == v for k, v in external.ORIGINS.items()),
                    "STUDY_XPERP_SOURCES",
                )
                window["xperp"] = day["xperp"]
                external._grid(window)
            days[ctx._iso(boundary)] = window
    result = dict(paths=paths, channels=ids, days=days)
    if "journal" in spec:
        result["journal"] = trace.calendar(spec, windows, ids, days, series, first_choices)
    if "preparation" in spec:
        preparation.bind(result, spec["preparation"], series, first_choices)
    else:
        _check(not set(ids.values()).intersection(preparation.ORIGINS.values()), "PREFIX_REQUIRED")
    if "qualification" in spec:
        protocol.bind(result, spec, first_choices)
    else:
        _check(protocol.ORIGIN not in ids.values(), "SINGLE_REQUIRED")
    if "observation" in spec:
        observer.ticks.bind(result, spec)
    else:
        _check(not set(ids.values()).intersection(observer.ticks.ORIGINS.values()), "OBS_REQUIRED")
    return result


_Pending = trace.Pending


def _prediction(value, known, parent):
    # Reuse the canonical side/epoch interpretation, without importing a past
    # shadow outcome, its horizon or any of the five role sessions.
    _check(
        set(value) == {"label_as_of", "decision_at", "composition", "session"}
        and s.pin(value["session"])
        and value["session"] not in {v["session"] for v in parent["roles"]}
        and ctx._at(value["label_as_of"]) <= ctx._at(value["decision_at"]) <= ctx._at(known)
        and ctx._at(parent["previous_end"]) < ctx._at(value["decision_at"]),
        "STUDY_PREDICTION",
    )
    direction = core._direction(value["composition"])
    _check(direction is not None, "STUDY_DIRECTION")
    return direction


class _Feeds:
    def __init__(self, root, binding, parent, veto):
        self.root, self.binding, self.veto = root, binding, veto
        _check(parent["previous_end"] in binding["days"], "STUDY_DAY")
        self.window = binding["days"][parent["previous_end"]]
        self.ids = binding["channels"]
        self.pins = {}
        self.journal = None
        self.prefix = None
        _check(self.window["native"] == parent["native"], "STUDY_CONTRACT")
        self.check()

    def check(self):
        s._guard(self.veto)
        a, b = self.binding["paths"]
        _check(_roots(self.root, a[0], b[0]) == [a, b], "STUDY_ROOT_CHANGED")

    def get(self, channel, cutoff):
        # The independent register supplies a detached pin, never a copy of our response.
        s._guard(self.veto)
        name = f"{channel}/{s.dg(self.window)}.json"
        data, counter = (Path(p[0]) for p in self.binding["paths"])
        if not os.path.lexists(h._safe(counter, name)):
            if self.journal:
                self.journal.missing(channel)
            raise _Pending
        proof = _read(counter, name)
        record = _read(data, name)
        pin = s.dg(record)
        _check(
            set(record) == {"window", "channel", "origin", "known", "value"}
            and record["window"] == self.window
            and record["channel"] == channel
            and record["origin"] == self.ids[channel]
            and set(proof) == {"record", "known"}
            and proof["record"] == pin
            and ctx._at(record["known"]) <= ctx._at(proof["known"]) <= cutoff,
            "STUDY_SOURCE",
        )
        item = dict(record=pin, witness=s.dg(proof))
        if self.ids[channel] in external.ORIGINS.values():
            if not os.path.lexists(h._safe(counter, external.marker(self.window))):
                if self.journal:
                    self.journal.missing(channel)
                raise _Pending
            item["captures"] = external.check_public(
                self.binding["paths"],
                self.window,
                channel,
                record,
                proof,
                lambda: s._guard(self.veto),
            )
        if channel in preparation.ORIGINS and "preparation" in self.binding:
            item["prefix"] = preparation.verify(self, channel, record, cutoff)
        if channel == "protocol" and "qualification" in self.binding:
            item["studies"] = protocol.verify(self, record)
        if channel in observer.ticks.ORIGINS and "observation" in self.binding:
            item["observation"] = observer.verify(self, record)
        if self.journal:
            item["journal"] = self.journal.record(channel, item, record, proof, cutoff)
        self.pins[channel] = item
        return record["value"], record["known"]

    def design(self, parent, now):
        labels, published = self.get("labels", now)
        forecast, known = self.get("forecast", now)
        spec, registered = self.get("protocol", now)
        _check(
            set(labels) == set(ctx.regimes.REQUIRED_REGIME_FAMILIES)
            and all(
                set(row) == {"event", "value", "known"}
                and ctx._at(row["known"]) <= ctx._at(published)
                for row in labels.values()
            ),
            "STUDY_LABELS",
        )
        profile, reg = spec["profile"], spec["protocol"]
        members = profile["priority"]
        sessions = {r["session"] for r in parent["roles"]}
        _check(
            set(spec) == {"profile", "protocol", "plans"}
            and len(set(members)) == len(members) == 2
            and set(members) == set(profile["instruments"]) == set(reg["single_receipts"])
            and set(profile["instruments"].values()) == {parent["native"]}
            and not sessions.intersection(members)
            and reg["authority"] == "NONE"
            and reg["profile"] == ctx.portfolio.digest(profile)
            and len({r["strategy"] for r in reg["single_receipts"].values()}) == 2
            and all(r["known"] <= reg["issued"] for r in reg["single_receipts"].values())
            and set(spec["plans"]) == set(reg["plans"])
            and spec["plans"]
            and all(
                ctx.portfolio.digest(p) == reg["plans"][name]
                and p["session"] not in sessions
                and p["session"] != forecast["session"]
                and p["rule"] == "FIXED_CASH_NET_V1"
                and reg["issued"] <= p["issued"] <= ctx._at(registered) // ctx.NS
                and now < p["phase_known"] * ctx.NS < p["start"] * ctx.NS
                and ctx._at(self.window["start"]) <= p["start"] * ctx.NS
                and (p["start"] + (p["count"] - 1) * p["stride"]) * ctx.NS
                <= ctx._at(self.window["end"])
                for name, p in spec["plans"].items()
            ),
            "STUDY_PROTOCOL",
        )
        spans = sorted(
            (p["start"], p["start"] + (p["count"] - 1) * p["stride"])
            for p in spec["plans"].values()
        )
        _check(all(a[1] < b[0] for a, b in zip(spans, spans[1:])), "STUDY_OVERLAP")
        if self.journal:
            trace.plans(self.journal.case, spec)
        design = s.sealed(
            dict(
                **self.window,
                labels={
                    k: dict(**row, source=s.dg([self.pins["labels"]["record"], k]))
                    for k, row in labels.items()
                },
                forecast={
                    "class": _prediction(forecast, known, parent),
                    "known": known,
                    "source": self.pins["forecast"]["record"],
                },
                reference=self.ids["reference"],
                execution=self.ids["execution"],
                portfolio=ctx.portfolio.digest(spec),
            )
        )
        lock = ctx._freeze(parent, design, design["sha256"], now)
        return design, lock, spec


def _measure(lock, bars):
    engine = json.loads(s.CONFIG.read_bytes())["engine"]
    symbol = lock["design"]["native"]
    instrument = products.slot(symbol).instrument_id
    args = ctx.forward_args(lock, bars, engine, instrument)
    review = ctx.review
    identity = review.plan._identity(args)
    params = args["strategy_params"]
    cfg = deepcopy(engine)
    cfg["economic_evaluation_v1"]["strategy_params"] = params
    hashes = review.native.native_research_input_hashes_v1(bars, cfg)
    result = review.native.measure_native_research_candidate_v1(
        candidate=dict(
            status="PROPOSED",
            experiment_identity=identity,
            experiment_id=review.plan.sl02.derive_experiment_id_v1(identity["identity_digest"]),
            parameter_region=params,
        ),
        bars=bars,
        cfg=cfg,
        strategy_id="ma_crossover",
        strategy_version="v1",
        expected_dataset_sha256=hashes["dataset_sha256"],
        expected_config_sha256=hashes["config_sha256"],
        instrument_id=instrument,
        instrument_admission_mode=review._ADMISSION,
    )
    return review.native._plain(result.receipt), engine


def _portfolio(feeds, spec, cutoff):
    books, market_time = feeds.get("books", cutoff)
    left, first_time = feeds.get("first", cutoff)
    right, second_time = feeds.get("second", cutoff)
    statements, closed = feeds.get("statements", cutoff)
    plans = spec["plans"]
    a, b = spec["profile"]["priority"]
    symbol = feeds.window["native"]
    _check(
        all(set(rows) == set(plans) for rows in (books, left, right, statements)), "STUDY_PHASES"
    )
    tapes = {}
    for name, p in plans.items():
        session = p["session"]
        for rows, side in ((books, None), (left, a), (right, b)):
            branch = rows[name]
            _check(
                set(branch) == {"session", "member", "ticks"}
                and branch["session"] == session
                and branch["member"] == side
                and len(branch["ticks"]) == p["count"],
                "STUDY_MEMBER",
            )
        data = {k: p[k] for k in ("pool", "currency", "session", "data")}
        tape = []
        for i, (quote, x, y) in enumerate(
            zip(books[name]["ticks"], left[name]["ticks"], right[name]["ticks"], strict=True)
        ):
            at = p["start"] + i * p["stride"]
            _check(
                quote["at"] == at
                and quote["symbol"] == symbol
                and quote["known"] * ctx.NS <= ctx._at(market_time)
                and x["known"] * ctx.NS <= ctx._at(first_time)
                and y["known"] * ctx.NS <= ctx._at(second_time)
                and statements[name]["known"] * ctx.NS <= ctx._at(closed),
                "STUDY_TICK",
            )
            tape.append(dict(**data, quotes={symbol: quote}, orders={a: x, b: y}))
        tapes[name] = tape
    # Statements must be independently supplied. Never attest against our own ledger.
    return dict(
        spec=spec,
        tapes=tapes,
        statements=statements,
        known=max(v["known"] for v in statements.values()),
    )


def _observe(feeds, lock, spec, now):
    d = feeds.window
    final = ctx._at(d["end"]) + s.MIN
    if now <= final:
        raise _Pending
    data, bars_at = feeds.get("execution", now - 1)
    faults, faults_at = feeds.get("failures", now - 1)
    marks, marks_at = feeds.get("reference", now - 1)
    _check(
        min(map(ctx._at, (bars_at, faults_at, marks_at))) >= final
        and set(marks) == {d["start"], d["end"]},
        "STUDY_FINAL",
    )
    bars = frame_of(data)
    expected = pd.date_range(d["start"], d["end"], freq="min")
    times = [ctx._iso(t.value) for t in expected]
    if feeds.journal:
        faults = trace.failure_grid(faults, times, data, lock, bars_at, faults_at)
    _check(
        bars.index.equals(expected)
        and bars.bar_interval.eq("1m").all()
        and set(faults) == set(times)
        and all(type(v) is bool for v in faults.values()),
        "STUDY_GRID",
    )
    portfolio = _portfolio(feeds, spec, now - 1)
    if feeds.journal:
        feeds.journal.close(portfolio)
    feeds.check()
    receipt, engine = _measure(lock["body"], bars)
    if "observation" in feeds.binding:
        observer.replay(feeds, spec, data, receipt)
    feeds.check()
    regime = dict(
        source=feeds.ids["execution"],
        instrument=d["native"],
        known=max(bars_at, faults_at, key=ctx._at),
        receipt=receipt,
        failures=[faults[t] for t in times],
        reference=dict(
            source=feeds.ids["reference"],
            instrument=d["native"],
            known=marks_at,
            start=d["start"],
            end=d["end"],
            first_mark=marks[d["start"]],
            last_mark=marks[d["end"]],
        ),
    )
    packet = s.sealed(dict(lock=lock["sha256"], regime=regime, portfolio=portfolio))
    ctx.evaluate(
        lock,
        packet,
        lock_pin=lock["sha256"],
        observation_pin=packet["sha256"],
        cutoff=ctx._iso(now),
        bars=bars,
        cfg=engine,
    )
    return packet, data


def supply(root, binding, request, address, veto, wake=None, *, read_only=False):
    """No externally prepared context or verdict. Recheck originals on every read."""
    stage, key = request["stage"], request["request"]
    base = f"source/context/{key}"
    folder = h._safe(root, f"{base}/{stage}")
    confirm = f"witness/context/{key}/{stage}.json"
    witness = h._safe(root, confirm)
    accepted = h._safe(folder, "accepted.json")
    provenance = h._safe(folder, "origins.json")
    response = h._safe(folder, "response.json")
    _check(not accepted.exists() or witness.exists(), "STUDY_WITNESS_LOST")
    _check(not witness.exists() or response.exists(), "STUDY_RESPONSE_LOST")
    _check(not response.exists() or provenance.exists(), "STUDY_ORIGINS_LOST")
    lock = request["parent"] if stage == "observation" else None
    if read_only:
        _check(
            lock is not None and accepted.is_file() and "observation" in binding,
            "STUDY_UNCONFIRMED",
        )
    now = research.roles._clock()
    if lock is not None:
        lease = s.read(lock, lock["sha256"])
        parent, issued = lease["parent"], lease["issued"]
        _check(issued <= now, "STUDY_CLOCK")
    else:
        parent, issued = request["parent"], now
    feeds = _Feeds(root, binding, parent, veto)
    journal = None
    if "journal" in binding:
        journal = feeds.journal = trace.Journal(feeds, key, parent, lock, wake, read_only=read_only)
        opening = journal.day["opening_ns"]
        _check(issued < opening, "JOURNAL_LOCK_LATE")
        if lock is None and now < journal.day["preparation_ns"]:
            journal.notice(journal.day["preparation_ns"])
            return False
        journal.open(now)

    def build(design, frozen, spec):
        if lock is None:
            return design, None
        first = h._safe(root, f"{base}/design")
        initial = dict(request=key, stage="design", parent=parent, authority="NONE")
        expected = dict(request=s.dg(initial), packet=design, bars=None)
        paired = dict(request=s.dg(initial), response=s.dg(expected))
        original = dict(binding=s.dg(binding), request=s.dg(initial), pins=feeds.pins)
        if journal:
            original["journal"] = dict(journal.summary(), lock=None)
        _check(
            frozen == lock
            and _read(first, "request.json") == initial
            and _read(first, "response.json") == expected
            and _read(first, "accepted.json")
            == paired
            == _read(root, f"witness/context/{key}/design.json")
            and _read(first, "origins.json") == original,
            "STUDY_DESIGN_CHANGED",
        )
        if journal:
            journal.phases(spec, now)
        return _observe(feeds, lock, spec, now)

    try:
        design, frozen, spec = feeds.design(parent, issued)
    except _Pending:
        _check(lock is None and not provenance.exists(), "STUDY_EVIDENCE_LOST")
        if journal:
            current = research.roles._clock()
            _check(current < opening, "JOURNAL_LOCK_LATE")
            journal.notice(min(opening, current + ctx.NS))
        _check(now < ctx._at(feeds.window["start"]), "STUDY_MISSED")
        return False
    try:
        packet, data = build(design, frozen, spec)
    except _Pending:
        _check(not provenance.exists(), "STUDY_EVIDENCE_LOST")
        if journal:
            _check(research.roles._clock() < journal.day["deadline_ns"], "JOURNAL_EXPIRED")
        return False
    origins = dict(binding=s.dg(binding), request=address, pins=feeds.pins.copy())
    if journal:
        origins["journal"] = journal.summary()
    reply = dict(request=address, packet=packet, bars=data)
    feeds.check()
    # Read each independently archived commitment again before publishing the local pair.
    for channel in origins["pins"]:
        try:
            feeds.get(channel, now)
        except _Pending as exc:
            raise ValueError("STUDY_EVIDENCE_LOST") from exc
    _check(feeds.pins == origins["pins"], "STUDY_ORIGIN_CHANGED")
    if journal:
        if lock:
            journal.phases(spec, now)
        _check(origins["journal"] == journal.summary(), "JOURNAL_CHANGED")
        _check(
            accepted.exists()
            or research.roles._clock() < (journal.day["deadline_ns"] if lock else opening),
            "JOURNAL_LATE",
        )
    feeds.check()
    _check(s.dg(_read(folder, "request.json")) == address, "STUDY_REQUEST")
    if read_only:
        _check(
            _read(folder, "origins.json") == origins
            and _read(folder, "response.json") == reply
            and _read(folder, "accepted.json")
            == _read(root, confirm)
            == dict(request=address, response=s.dg(reply)),
            "STUDY_READBACK",
        )
        return True
    _save(folder, "origins.json", origins, veto)
    pin = _save(folder, "response.json", reply, veto)
    _save(root, confirm, dict(request=address, response=pin), veto)
    return True
