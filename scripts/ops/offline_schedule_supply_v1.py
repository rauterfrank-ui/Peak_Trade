"""Explicit bootstrap and cold entry for the private learning copy. No service installation."""

from dataclasses import dataclass
from copy import deepcopy
import json
import os
from pathlib import Path

import pandas as pd

from scripts.ops import offline_schedule_market_v1 as market
from scripts.ops import offline_schedule_supervision_v1 as watch

s, h, signals, custody = watch.s, watch.h, watch.signals, watch.custody
handoff, cycle = market.handoff, signals.cycle
_check, _read = s._check, watch._read
NS = cycle.NS


@dataclass(frozen=True)
class _Calendar:
    root: Path
    series: dict
    first: dict
    veto: object

    def _booking(self, design, issued):
        plan = self.series["body"]
        d = s._read(design, design["sha256"])
        opening = d["open_ns"]
        [(start, terms)] = signals.planning._selected(plan, opening)
        seed = self.first[str(opening)]
        _check(
            start <= d["frozen_ns"]
            and seed["known_ns"] <= d["frozen_ns"]
            and s.dg(d) == s.dg(s._terms(d["frozen_ns"], **terms))
            and all(seed["choice"][k] == d[k] for k in ("native", "instrument")),
            "SUPPLY_DESIGN",
        )
        term = s.dg([self.series["sha256"], seed, design["sha256"]])
        calendar = s.sealed(
            dict(
                baseline=plan["baseline"],
                mandate=design["sha256"],
                issued=issued,
                until=d["due"] + s.master.DAY - s.master.CRON + s.journal.RECEIVER_MAX_AGE_S,
                slots=sorted(s.journal.SURFACES),
                terms=[
                    dict(
                        id=term,
                        due=d["due"],
                        revision=d["revision"],
                        mode="schedule",
                        manual_id=None,
                        duty="REQUIRED",
                    )
                ],
            )
        )
        booking = dict(
            calendar=calendar,
            term=term,
            calendar_pin=calendar["sha256"],
            design_pin=design["sha256"],
            baseline=plan["baseline"],
        )
        cycle._validate_booking(design, booking, issued * NS)
        return booking

    def lookup(self, opening):
        _check(s.stamp(opening) and str(opening) in self.first, "SUPPLY_DATE")
        name = f"calendar/{opening}.json"
        if not h._safe(self.root, name).exists():
            return None
        row = _read(self.root, name)
        issued = row["booking"]["calendar"]["body"]["issued"]
        expected = self._booking(row["design"], issued)
        _check(
            row["design"]["body"]["open_ns"] == opening
            and issued * NS <= h._now().value
            and expected == row["booking"],
            "SUPPLY_CALENDAR",
        )
        return expected

    def attest(self, design):
        d = s._read(design, design["sha256"])
        issued = h._now().value // NS
        # The calendar has second resolution. Never round a confirmation into the future.
        if issued * NS < d["frozen_ns"]:
            return None
        booking = self._booking(design, issued)
        opening = d["open_ns"]
        cycle.roles._save(
            self.root, f"calendar/{opening}.json", dict(design=design, booking=booking), self.veto
        )
        return self.lookup(opening)


def _provider(inbox, calendar):
    paths = signals._layout(inbox.root)
    worker = inbox._worker(paths)

    def provide(base, run, key):
        _check(base == paths[2] and s.pin(key), "SUPPLY_PATH")
        q, expected = custody._request(inbox, worker, calendar.series["body"], key)
        _check(run == expected and q["attempt"] == run.attempt, "SUPPLY_RUN")

        def guard():
            worker._guard(run.sha)
            _check(
                h._now().value < q["first_before_ns"]
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1",
                "SUPPLY_DEADLINE",
            )

        guard()
        saved = handoff.published_inputs(base, run, key)
        if saved is not None:
            return saved
        folder = "capture-" + key[:32]
        root = h._safe(base, f"inputs/{run.id}/{folder}")
        # A partial acquisition is evidence. Never silently replace it with a later ranking.
        _check(not root.exists(), "SUPPLY_PARTIAL")
        choice = market.produce(root, run.sha, q, guard)
        guard()
        generation = dict(
            identity=run.identity(),
            folder=folder,
            round=choice["round"],
            ranking=choice["ranking"],
            selections=choice["selections"],
        )
        queue = s.journal.Journal(base / "receiver")
        _check(handoff._generation(queue, run, generation) == generation, "SUPPLY_GENERATION")
        item = dict(request=key, attempt=run.attempt, generation=generation)
        cycle.roles._save(base, f"s4-public/{key}/publication.json", item, worker._veto)
        return handoff.published_inputs(base, run, key)

    return provide


def _stop(root, veto):
    def stopped():
        return (
            veto() is not False
            or os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
            or any(os.path.lexists(p / "PAUSE") for p in (root, root / "witness", root / "source"))
        )

    return stopped


def prepare(root, proposal, *, trusted, veto, originals=None):
    """Select from completed N5 before development. No dispatch. Keep the returned pin externally.

    The sealed proposal contains a series without instrument fields and the research windows.
    Optional originals map each opening to an already published public capture with topology
    digest precommitted in origins. NEW_PUBLIC_N5 requires fresh public data instead.
    """
    h.attribution._offline()
    signals._layout(root)
    plan = s.read(proposal, trusted)
    _check(
        set(plan) == {"series", "windows", "origins"}
        and not root.exists()
        and root.parent.is_dir(),
        "SUPPLY_START",
    )
    series = deepcopy(plan["series"])
    _check(isinstance(series["days"], list), "SUPPLY_DAYS")
    series["days"] = [deepcopy(day) for day in series["days"]]
    revision = series["revision"]
    stop = _stop(root, veto)

    probe = signals.SignalIntake(root / "copy", signals._unavailable, signals._unavailable, stop)
    worker = probe._worker(signals._layout(probe.root))

    def guard():
        _check(
            worker._veto() is False
            and h._now().value < series["first_open_ns"] - series["lead_ns"],
            "SUPPLY_STOP",
        )
        watch.intake.host.clean_revision(revision)
        watch.intake.host.preflight()
        _check(watch.intake.host.kill_switch_should_block_trading() is False, "SUPPLY_KILL")

    days = series["days"]
    keys = [str(series["first_open_ns"] + i * s.DAY) for i in range(len(days))]
    _check(
        isinstance(days, list)
        and days
        and all(set(day) == {"slot", "criteria", "stress"} for day in days)
        and set(plan["windows"]) == set(keys)
        and (
            (originals is None and plan["origins"] == "NEW_PUBLIC_N5")
            or (
                originals is not None
                and set(originals) == set(keys)
                and isinstance(plan["origins"], dict)
                and set(plan["origins"]) == set(keys)
                and all(s.pin(pin) for pin in plan["origins"].values())
            )
        ),
        "SUPPLY_RULE",
    )
    for key in keys:
        watch.research._terms(plan["windows"][key], dict(open_ns=int(key)))
    # Validate instrument-independent plan fields before any public acquisition.
    _check(
        set(series) == {"days", "lead_ns", "first_open_ns", "advance_ns", "baseline", "revision"}
        and all(s.stamp(series[k]) for k in ("lead_ns", "first_open_ns", "advance_ns"))
        and series["first_open_ns"] % s.DAY == 0
        and s.pin(series["baseline"])
        and all(type(d["slot"]) is int and d["slot"] in s.journal.SURFACES for d in days),
        "SUPPLY_SERIES",
    )
    guard()
    root.mkdir(mode=0o700)
    source = root / "source"
    source.mkdir(mode=0o700)
    first = {}
    for key, day in zip(keys, days, strict=True):
        guard()
        if originals is None:
            capture = source / key
            item = market.produce(capture, revision, None, guard)
        else:
            capture = originals[key]
            digest = plan["origins"][key]
            _check(capture.is_absolute() and capture.resolve() == capture, "SUPPLY_ORIGIN")
            item = market.read_first(capture, revision, h._now().value / NS)
            _check(item["topology"] == digest, "SUPPLY_ORIGIN")
        guard()
        known = h._now().value
        _check(item == market.read_first(capture, revision, known / NS), "SUPPLY_CHANGED")
        first[key] = dict(choice=item, known_ns=known, source=str(capture))
        day.update(instrument=item["instrument"], native=item["native"])
    list(signals.planning._windows(series))
    packet = s.sealed(series)
    calendar = _Calendar(source, packet, first, stop)
    inbox = signals.SignalIntake(root / "copy", calendar.attest, calendar.lookup, stop)
    guard()
    copy = inbox.initialize(packet, trusted=packet["sha256"])
    witness = custody.PublicCustody.initialize(
        inbox,
        root / "witness",
        packet,
        trusted=packet["sha256"],
        copy_pin=copy,
        slots=list(s.journal.ALL_SLOTS),
    )
    policy = watch.research.freeze(witness, plan["windows"])
    manifest = dict(
        schema="s4_slot3_supply.v1",
        origin=custody._identity(source),
        proposal=proposal,
        series=packet,
        first=first,
        copy=copy,
        witness=witness.anchor,
        policy=policy,
        authority="NONE",
    )
    guard()
    with s.offline_copy(*signals._layout(inbox.root)[:2]):
        pin = cycle.roles._save(source, "manifest.json", manifest, stop)
    guard()
    return pin


def _context(root, veto):
    """The study producer and its separate witness supply evidence, never a verdict."""

    def receive(key, stage, parent):
        _check(s.pin(key) and stage in ("design", "observation"), "SUPPLY_CONTEXT")
        s._guard(veto)
        folder = h._safe(root, f"source/context/{key}/{stage}")
        request = dict(request=key, stage=stage, parent=parent, authority="NONE")
        address = cycle.roles._save(folder, "request.json", request, veto)
        confirm = f"witness/context/{key}/{stage}.json"
        proof = h._safe(root, confirm)
        accepted = h._safe(folder, "accepted.json")
        if not proof.exists():
            _check(not accepted.exists(), "SUPPLY_CONTEXT_LOST")
            return None
        witness = _read(root, confirm)
        reply = _read(folder, "response.json")
        _check(
            set(reply) == {"request", "packet", "bars"}
            and reply["request"] == address
            and witness == dict(request=address, response=s.dg(reply))
            and (not accepted.exists() or _read(folder, "accepted.json") == witness),
            "SUPPLY_CONTEXT_CHANGED",
        )
        packet = reply["packet"]
        body = s.read(packet, packet["sha256"])
        data = reply["bars"]
        result = (packet, packet["sha256"])
        if stage == "design":
            _check(data is None and body["native"] == parent["native"], "SUPPLY_CONTEXT_DESIGN")
        else:
            _check(
                body["lock"] == parent["sha256"] and ((body["regime"] is None) == (data is None)),
                "SUPPLY_CONTEXT_LOCK",
            )
            frame = None
            if data is not None:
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
            result += (frame, json.loads(s.CONFIG.read_bytes())["engine"])
        s._guard(veto)
        _check(
            witness == _read(root, confirm)
            and s.dg(_read(folder, "response.json")) == witness["response"],
            "SUPPLY_CONTEXT_CHANGED",
        )
        cycle.roles._save(folder, "accepted.json", witness, veto)
        return result

    return receive


def advance(root, *, trusted, veto, approval, event=None):
    """A single autonomous poll or a bounded series driven by an external wake event."""
    h.attribution._offline()
    signals._layout(root)
    source = h._safe(root, "source")
    manifest = _read(source, "manifest.json")
    _check(
        s.pin(trusted)
        and s.dg(manifest) == trusted
        and manifest["authority"] == "NONE"
        and manifest["schema"] == "s4_slot3_supply.v1"
        and manifest["origin"] == custody._identity(source)
        and type(approval) is watch.execution.host.LocalApproval
        and approval.approval.strip()
        and approval.operator.strip(),
        "SUPPLY_PIN",
    )
    series = manifest["series"]
    stop = _stop(root, veto)
    calendar = _Calendar(source, series, manifest["first"], stop)
    inbox = signals.SignalIntake(root / "copy", calendar.attest, calendar.lookup, stop)
    witness = custody.PublicCustody(inbox, root / "witness", manifest["witness"])
    hand = handoff.PublicHandoff(inbox, witness, _provider(inbox, calendar))
    worker = inbox._worker(signals._layout(inbox.root))
    windows = watch.windows.RoleWindows(
        hand, approval, manifest["policy"], _context(root, worker._veto)
    )
    supervisor = watch.ScheduleSupervisor(windows)
    run = supervisor.poll if event is None else supervisor.drive
    return run(
        series,
        trusted=series["sha256"],
        copy_pin=manifest["copy"],
        **({} if event is None else {"event": event}),
    )
