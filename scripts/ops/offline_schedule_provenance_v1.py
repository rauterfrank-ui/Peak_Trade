"""Prospective 08c provenance. Offline verification only, never hold a signing key."""

from pathlib import Path

from nacl.bindings import crypto_core_ed25519_is_valid_point
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from scripts.ops import offline_schedule_external_v1 as public

s, h, ctx = public.s, public.h, public.ctx
_check, _read = s._check, public._read
roles = public.research.roles
VERSION = "s4.forward.08c.v1"
DESIGN = ("labels", "forecast", "protocol")
OPERATION = "primary.minute.processing.v1"


class Pending(Exception):
    """No first delivery yet. The caller owns the deadline."""


def calendar(spec, windows, channels, days, series, first):
    """Verify the proposed grid, then bind the selected N5 evidence, before development."""
    policy = spec["journal"]
    _check(
        set(policy) == {"schema", "keys", "funding", "lead_ns", "reserve_ns", "operation"}
        and policy["schema"] == VERSION
        and policy["operation"] == OPERATION
        and s.stamp(policy["lead_ns"])
        and s.stamp(policy["reserve_ns"])
        and set(policy["funding"]) == set(windows)
        and set(policy["keys"]) == set(channels)
        and all(channels[k] == v for k, v in public.ORIGINS.items()),
        "JOURNAL_POLICY",
    )
    authors, witnesses = set(), set()
    for pair in policy["keys"].values():
        _check(
            set(pair) == {"author", "witness"}
            and all(
                s.pin(k) and crypto_core_ed25519_is_valid_point(bytes.fromhex(k))
                for k in pair.values()
            ),
            "JOURNAL_KEY",
        )
        authors.add(pair["author"])
        witnesses.add(pair["witness"])
    _check(authors.isdisjoint(witnesses), "JOURNAL_SELF_CONFIRMATION")
    out = {}
    last = 0
    for key in sorted(windows, key=int):
        end = int(key) + s.DAY
        period = spec["windows"][key]
        opening = ctx._at(period["start"]) - s.MIN
        ready = ctx._at(period["end"]) + s.MIN
        before = ctx._at(windows[key]["first_close"]) - s.MIN
        start = opening - policy["lead_ns"]
        _check(
            max(last, end + s.master.CRON * ctx.NS) < start
            and ready + policy["reserve_ns"] < before,
            "JOURNAL_GRID",
        )
        last = ready
        anchors = policy["funding"][key]
        _check(isinstance(anchors, dict) and anchors, "JOURNAL_FUNDING")
        for native, row in anchors.items():
            _check(
                set(row) == {"native", "event", "known", "anchor", "source"}
                and native == row["native"]
                and s.pin(row["source"])
                and ctx._at(row["event"]) <= ctx._at(row["known"]) <= roles._clock()
                and ctx._at(row["known"]) < start
                and ctx._at(row["anchor"]) == opening,
                "JOURNAL_FUNDING",
            )
        if series is None:
            continue
        previous = ctx._iso(end)
        window = days[previous]
        native = window["native"]
        _check(native in anchors, "JOURNAL_FUNDING_CONTRACT")
        seed = first[key]
        [(_, terms)] = public.research.planning._selected(series, int(key))
        _check(
            seed["choice"]["native"] == native
            and seed["choice"]["instrument"] == terms["instrument"]
            and s.pin(seed["choice"]["topology"])
            and seed["known_ns"] <= roles._clock() < terms["development_ns"],
            "JOURNAL_CHOICE",
        )
        out[previous] = dict(
            day=key,
            series=s.dg(series),
            choice=s.dg(seed),
            instrument=terms["instrument"],
            window=window,
            preparation_ns=start,
            opening_ns=opening,
            ready_ns=ready,
            deadline_ns=before,
            funding=anchors[native],
            follow=s.dg(windows[key]),
        )
    return dict(policy=policy, calendar=out)


def case_of(binding, key, parent):
    """Derive the shared fields. The reader also pins the first request time in case.json."""
    day = binding["journal"]["calendar"][parent["previous_end"]]
    _check(
        s.pin(key)
        and day["window"] == binding["days"][parent["previous_end"]]
        and day["window"]["native"] == parent["native"],
        "JOURNAL_CASE",
    )
    return dict(
        schema=VERSION,
        binding=s.dg(binding),
        day=day,
        request=key,
        parent=s.dg(parent),
        case=parent["case"],
        primary=parent["primary"],
        roles=s.dg(parent["roles"]),
        authority="NONE",
    )


def dataset(case, plan):
    """Prospective acquisition identity. It excludes later prices, orders and outcomes."""
    grid = {k: plan[k] for k in ("profile", "phase", "session", "start", "stride", "count")}
    return s.dg([VERSION, "i13.acquisition", s.dg(case), grid])


def plans(case, spec):
    profile, reg, items = spec["profile"], spec["protocol"], spec["plans"]
    _check(
        len(items) >= 2
        and len({p["session"] for p in items.values()}) == len(items)
        and len(reg["phases"]) == len(items)
        and set(reg["phases"]) == set(items)
        and all(0 < r["known"] < reg["issued"] for r in reg["single_receipts"].values()),
        "JOURNAL_PROTOCOL",
    )
    for name, p in items.items():
        _check(
            p["phase"] == name == p["trial"]
            and p["data"] == dataset(case, p)
            and all(s.stamp(p[k]) for k in ("start", "count", "stride", "phase_known"))
            and p["count"] >= 2
            and p["phase_known"] + 1 <= p["start"]
            and p["profile"] == reg["profile"]
            and p["stride"] == reg["stride"]
            and p["count"] == reg["count"],
            "JOURNAL_DATASET",
        )
        for member, prior in reg["single_receipts"].items():
            ctx.portfolio._identity(p, profile, member, prior)


def processing_receipt(lock, minute, row, known, status):
    """Encode an observed terminal result. Absence, veto, PnL and transport are not results."""
    _check(status in ("COMPLETE", "PROCESSING_ERROR", "INVALID_OUTPUT"), "JOURNAL_PROCESSING")
    key = s.dg([OPERATION, lock["sha256"], minute, row])
    return dict(input=key, status=status, known=known, receipt=s.dg([key, known, status]))


def failure_grid(raw, times, data, lock, bars_at, published):
    """One final processing receipt per original UTC minute, never a transport metric."""
    _check(isinstance(raw, dict) and set(raw) == set(times), "JOURNAL_COVERAGE")
    faults = {}
    for minute, row in zip(times, data["rows"], strict=True):
        entry = raw[minute]
        _check(
            isinstance(entry, dict)
            and set(entry) == {"input", "known", "status", "receipt"}
            and ctx._at(row["decision_time"]) == ctx._at(minute)
            and ctx._at(bars_at) <= ctx._at(entry["known"]) <= ctx._at(published)
            and entry == processing_receipt(lock, minute, row, entry["known"], entry["status"]),
            "JOURNAL_PROCESSING",
        )
        faults[minute] = entry["status"] != "COMPLETE"
    return faults


def path_for(case, topic):
    return f"journal/{s.dg(case)}/{s.dg(topic)}.json"


def message(case, topic, role, content, at_ns):
    """Bytes for an external signer. A witness signs the complete signed author entry."""
    return bytes.fromhex(s.dg([VERSION, s.dg(case), topic, role, content, at_ns]))


def _verify(key, case, topic, role, content, entry, lower, upper):
    at = entry["at_ns"]
    _check(
        set(entry) == {"at_ns", "signature"} and s.stamp(at) and lower <= at <= upper,
        "JOURNAL_TIME",
    )
    try:
        signature = bytes.fromhex(entry["signature"])
        VerifyKey(bytes.fromhex(key)).verify(message(case, topic, role, content, at), signature)
    except (BadSignatureError, ValueError, TypeError) as exc:
        raise ValueError("S4_SCHEDULE_JOURNAL_SIGNATURE") from exc
    return at


class Journal:
    def __init__(self, feeds, key, parent, lock, wake, *, read_only=False):
        self.read_only = read_only
        self.feeds = feeds
        self.case = case_of(feeds.binding, key, parent)
        self.day = self.case["day"]
        self.lock = lock
        self.wake = wake
        self.root = h._safe(feeds.root, f"source/context/{key}/journal")
        self.mirror = h._safe(feeds.root, f"witness/context/{key}/journal")
        self.entries = {}
        self.content = {}

    def open(self, now):
        name = "case.json"
        row = h._safe(self.root, name)
        mirror = h._safe(self.mirror, name)
        _check(
            (self.lock is None and not self.read_only) or (row.exists() and mirror.exists()),
            "JOURNAL_CASE_LOST",
        )
        _check(not mirror.exists() or row.exists(), "JOURNAL_CASE_LOST")
        if self.read_only or row.exists():
            saved = _read(self.root, name)
            self.started = saved["requested_ns"]
        else:
            self.started = now
        _check(
            self.day["preparation_ns"] <= self.started <= now
            and self.started < self.day["opening_ns"],
            "JOURNAL_REQUEST_TIME",
        )
        self.case["requested_ns"] = self.started
        if self.read_only or row.exists():
            _check(saved == self.case, "JOURNAL_CASE_CHANGED")
        else:
            roles._save(self.root, name, self.case, self.feeds.veto)
        if self.read_only:
            _check(
                _read(self.mirror, name) == dict(pin=s.dg(self.case))
                and row.is_file()
                and _read(self.root, name) == self.case,
                "JOURNAL_CASE_CHANGED",
            )
        else:
            roles._save(self.mirror, name, dict(pin=s.dg(self.case)), self.feeds.veto)

    def notice(self, at):
        if self.wake is not None:
            self.wake(self.day["day"], at)

    def channel_topic(self, channel):
        return ["channel", channel, None if channel in DESIGN else self.lock["sha256"]]

    def missing(self, channel):
        name = s.dg(self.channel_topic(channel)) + ".json"
        _check(not any(h._safe(p, name).exists() for p in (self.root, self.mirror)), "JOURNAL_LOST")

    def verify(self, channel, topic, content, earliest, latest, cutoff, *, phase=False):
        self.feeds.check()
        name = path_for(self.case, topic)
        a, b = (Path(p[0]) for p in self.feeds.binding["paths"])
        keys = self.feeds.binding["journal"]["policy"]["keys"][channel]
        local = s.dg(topic) + ".json"
        seen = h._safe(self.root, local).exists()
        mirrored = h._safe(self.mirror, local).exists()
        _check(not self.read_only or mirrored, "JOURNAL_LOST")
        _check(not mirrored or seen, "JOURNAL_LOST")
        if not h._safe(b, name).exists():
            _check(not seen, "JOURNAL_LOST")
            raise Pending
        source, proof = _read(a, name), _read(b, name)
        at = _verify(
            keys["author"],
            self.case,
            topic,
            "author",
            content,
            source,
            earliest,
            min(latest, cutoff),
        )
        confirmed = _verify(
            keys["witness"],
            self.case,
            topic,
            "witness",
            s.dg([content, source]),
            proof,
            at,
            min(latest, cutoff),
        )
        row = dict(
            scope=s.dg(self.case), topic=topic, content=content, author=source, witness=proof
        )
        if phase:
            _check(at // ctx.NS == earliest // ctx.NS, "JOURNAL_PHASE_TIME")
        now = roles._clock()
        observed = _read(self.root, local)["observed_ns"] if seen else now
        _check(
            confirmed <= observed <= min(now, latest) and (mirrored or now <= latest),
            "JOURNAL_OBSERVED",
        )
        row["observed_ns"] = observed
        if mirrored:
            _check(_read(self.mirror, local) == dict(pin=s.dg(row)), "JOURNAL_CHANGED")
        else:
            _check(not seen or _read(self.root, local) == row, "JOURNAL_CHANGED")
            roles._save(self.root, local, row, self.feeds.veto)
            _check(roles._clock() <= latest, "JOURNAL_LATE")
            roles._save(self.mirror, local, dict(pin=s.dg(row)), self.feeds.veto)
        _check(
            _read(self.root, local) == row and _read(self.mirror, local) == dict(pin=s.dg(row)),
            "JOURNAL_CHANGED",
        )
        self.entries[s.dg(topic)] = s.dg(row)
        self.feeds.check()
        return s.dg(row)

    def record(self, channel, item, record, proof, cutoff):
        prior = channel in DESIGN
        limit = self.day["opening_ns"] if prior else self.day["deadline_ns"]
        lower = ctx._at(record["known"])
        if not prior:
            _check(lower > self.lock["body"]["issued"], "JOURNAL_AFTER_LOCK")
        topic = self.channel_topic(channel)
        # Both sign the association of the record, its detached proof and any public captures.
        return self.verify(
            channel,
            topic,
            s.dg(item),
            max(self.started, ctx._at(proof["known"])),
            limit - 1,
            cutoff,
        )

    def phases(self, spec, now):
        issued = self.lock["body"]["issued"]
        _check(issued < self.day["opening_ns"], "JOURNAL_LOCK_LATE")
        for p in sorted(spec["plans"].values(), key=lambda v: v["start"]):
            at = p["phase_known"] * ctx.NS
            stop = p["start"] * ctx.NS
            topic = ["phase", p["session"], self.lock["sha256"]]
            if now < at:
                self.notice(at)
                raise Pending
            try:
                self.verify("protocol", topic, s.dg(p), at, stop - 1, now, phase=True)
            except Pending:
                _check(roles._clock() < stop, "JOURNAL_PHASE_MISSED")
                self.notice(min(stop, roles._clock() + ctx.NS))
                raise
        if now <= self.day["ready_ns"]:
            self.notice(self.day["ready_ns"] + 1)

    def close(self, portfolio):
        for name, tape in portfolio["tapes"].items():
            plan = portfolio["spec"]["plans"][name]
            self.content[name] = dict(
                acquisition=plan["data"],
                actual=s.dg(tape),
                statement=s.dg(portfolio["statements"][name]),
            )

    def summary(self):
        return dict(
            case=self.case,
            entries=dict(self.entries),
            datasets=self.content,
            lock=self.lock["sha256"] if self.lock else None,
        )
