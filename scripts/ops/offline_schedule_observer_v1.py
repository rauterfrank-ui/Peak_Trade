"""Bounded external 08c observation polls and read-only verification in the study."""

import math
import os
from pathlib import Path

import pandas as pd

from scripts.ops import offline_schedule_accounts_v1 as accounts
from scripts.ops import offline_schedule_ticks_v1 as ticks

prep, ctx, s, NS, sync, check = ticks.prep, ticks.ctx, ticks.s, ticks.NS, ticks.sync, ticks.check
trace, read, clock = prep.trace, prep.read, prep.clock
public = trace.public


def _minute(signal, equity, previous):
    """Terminal processing of an original full-run minute, after dataset finalization."""
    if type(signal) is not int or signal not in (-1, 0, 1) or type(equity) not in (int, float):
        return "INVALID_OUTPUT", None
    if not math.isfinite(equity) or equity <= 0:
        return "INVALID_OUTPUT", None
    try:
        change = None if previous is None else equity / previous - 1
    except ArithmeticError:
        return "PROCESSING_ERROR", None
    if change is not None and not math.isfinite(change):
        return "INVALID_OUTPUT", None
    return "COMPLETE", dict(mapped_position=signal, equity=equity, change=change)


def failures(lock, table, receipt, guard, saved=None):
    """An absent input or missing terminal row aborts the grid, never emits False."""
    [run] = [x for x in receipt["runs"] if x["split"] == "full"]
    design = lock["body"]["design"]
    start, end = ctx._at(design["start"]), ctx._at(design["end"])
    check(len(table["rows"]) * s.MIN == end - start + s.MIN, "OBS_COVERAGE")
    records = {}
    outputs = {}
    # Native equity starts with the opening balance at the first bar's timestamp.
    initial, *balances = run["equity"]
    previous = initial["value"]
    first = pd.Timestamp(initial["timestamp"])
    check(
        first.tz is not None
        and first.value == start
        and type(previous) in (float, int)
        and math.isfinite(previous)
        and previous > 0
        and run["return_observations"] == len(balances),
        "OBS_OPENING",
    )
    last = 0
    for i, (row, position, point) in enumerate(
        zip(table["rows"], run["mapped_signal_values"], balances, strict=True)
    ):
        if not i % 64:
            guard()
        at = start + i * s.MIN
        minute = ctx._iso(at)
        stamp = pd.Timestamp(point["timestamp"])
        check(
            row["is_final"] is True
            and ctx._at(row["decision_time"]) == at
            and stamp.value == at
            and stamp.tz is not None,
            "OBS_MINUTE",
        )
        status, result = _minute(position, point["value"], previous)
        known = ctx._iso(clock()) if saved is None else saved[minute]["known"]
        check(last <= ctx._at(known) <= clock(), "OBS_KNOWN")
        last = ctx._at(known)
        records[minute] = trace.processing_receipt(lock, minute, row, known, status)
        outputs[minute] = dict(
            input=records[minute]["input"],
            position=position,
            equity=point,
            output=result,
            status=status,
        )
        previous = point["value"] if result is not None else None
    return records, outputs


class Observer:
    def __init__(self, root, binding, case, lock, spec, guard, role=None, sign=None):
        self.root, self.binding, self.case, self.lock, self.spec = root, binding, case, lock, spec
        self.guard, self.role, self.sign = guard, role, sign
        self.source, self.counter, self.exists, self.save = prep._storage(binding, role, guard)
        self.day = case["day"]
        self.window = self.day["window"]
        self.rule = binding["qualification"]["days"][self.day["day"]]
        self.policy = binding["preparation"]
        self.span = ticks.capture_span(self.policy)
        self.config = binding["observation"]
        self.plans = sorted(spec["plans"].values(), key=lambda p: p["start"])
        self.base = f"observation/{s.dg(case)}/{lock['sha256']}"
        check(
            sync.digest(spec) == lock["body"]["design"]["portfolio"]
            and spec["profile"] == self.rule["profile"],
            "OBS_SPEC",
        )
        trace.plans(case, spec)

    def proof(self, channel, topic, content, lower, limit, *, write=False, author_limit=None):
        """One detached author signature and a counter over that exact signed message."""
        path = trace.path_for(self.case, topic)
        keys = self.binding["journal"]["policy"]["keys"][channel]
        check(
            self.exists(self.source, path) or not self.exists(self.counter, path),
            "OBS_SIGNATURE_LOST",
        )
        stamps = []
        for role, root in (("author", self.source), ("witness", self.counter)):
            self.guard()
            present = self.exists(root, path)
            if present:
                row = read(root, path)
            elif write and self.role == role:
                at = clock()
                check(
                    lower <= at < limit
                    and (role != "author" or not author_limit or at < author_limit),
                    "OBS_EXPIRED",
                )
                row = dict(
                    at_ns=at,
                    signature=self.sign(
                        channel, trace.message(self.case, topic, role, content, at)
                    ),
                )
            else:
                check(
                    write
                    and clock() < limit
                    and (role != "author" or not author_limit or clock() < author_limit),
                    "OBS_SIGNATURE_LOST",
                )
                return None
            lower = trace._verify(
                keys[role],
                self.case,
                topic,
                role,
                content,
                row,
                lower,
                min(
                    clock(),
                    limit - 1,
                    author_limit - 1 if role == "author" and author_limit else limit - 1,
                ),
            )
            if not present:
                self.save(path, row)
                check(clock() < limit, "OBS_EXPIRED")
            stamps.append(row)
            content = s.dg([content, row])
        return stamps

    def phase(self, plan, write):
        topic = ["phase", plan["session"], self.lock["sha256"]]
        start = plan["phase_known"] * NS
        until = plan["start"] * NS - self.config["lead_ns"]
        proofs = self.proof(
            "protocol", topic, s.dg(plan), start, until, write=write, author_limit=start + NS
        )
        if not proofs:
            return False
        path = f"context/{self.case['request']}/journal/{s.dg(topic)}.json"
        if not self.exists(self.root, "witness/" + path):
            check(write and clock() < until, "OBS_PHASE_MISSING")
            return False
        row = read(self.root, "source/" + path)
        expected = dict(
            scope=s.dg(self.case),
            topic=topic,
            content=s.dg(plan),
            author=proofs[0],
            witness=proofs[1],
            observed_ns=row["observed_ns"],
        )
        check(
            row == expected
            and read(self.root, "witness/" + path) == dict(pin=s.dg(row))
            and proofs[1]["at_ns"] <= row["observed_ns"] < until
            and row["observed_ns"] <= clock(),
            "OBS_PHASE",
        )
        return True

    def scope(self, plan, i):
        return ticks.sample(self.case, self.lock, self.rule, self.config, plan, i)

    def path(self, scope):
        return self.base + "/" + s.dg(scope)

    def _previous(self, scope):
        if "freshness" not in self.policy:
            return None
        index = scope["index"]
        pos = next(i for i, plan in enumerate(self.plans) if s.dg(plan) == scope["plan"])
        if index or pos:
            plan = self.plans[pos if index else pos - 1]
            prior = self.scope(plan, index - 1 if index else plan["count"] - 1)
            path = self.path(prior) + "/raw.json"
        else:
            path = prep._paths(self.case)[0]
        return prep.fresh.prior_funding(read(self.source, path))

    def capture(self, scope, start, stop):
        path = self.path(scope)
        if self.exists(self.source, path + "/raw.json"):
            return
        check(
            not self.exists(self.source, path + "/claim.json")
            and not self.exists(self.source, path + "/tick.json"),
            "OBS_INTERRUPTED",
        )
        now = clock()
        check(start <= now < stop - self.span, "OBS_LATE_CAPTURE")
        self.save(path + "/claim.json", dict(sample=s.dg(scope), started=now))

        def bounded():
            self.guard()
            check(clock() < stop, "OBS_LATE_CAPTURE")

        check(clock() < stop - self.span, "OBS_LATE_CAPTURE")
        raw = (
            prep._capture(scope, self.policy, bounded, previous=self._previous(scope))
            if "freshness" in self.policy
            else prep._capture(scope, self.policy, bounded)
        )
        self.save(path + "/raw.json", raw)
        check(clock() <= scope["at"] * NS, "OBS_LATE_CAPTURE")

    def tick(self, plan, scope, prior, *, write=False, fast=False, history=None):
        at = scope["at"] * NS
        limit = at + plan["stride"] * NS - self.config["lead_ns"]
        if scope["index"] == plan["count"] - 1:
            limit = min(
                [self.day["deadline_ns"]]
                + [p["phase_known"] * NS for p in self.plans if p["start"] > scope["at"]]
            )
        base = self.path(scope)
        path = base + "/tick.json"
        topic = ["tick", self.lock["sha256"], s.dg(scope)]
        if not self.exists(self.source, path):
            check(
                write
                and not fast
                and clock() < at + NS
                and not self.exists(self.source, trace.path_for(self.case, topic)),
                "OBS_TICK_MISSING",
            )
            if self.role != "author":
                return None
            prior_tick = None
        else:
            prior_tick = read(self.source, path)
        raw = read(self.source, base + "/raw.json")
        if "freshness" in self.policy:
            check(raw["previous"] == self._previous(scope), "OBS_PREVIOUS")
        if history is not None:
            ticks.compare_history(raw, history)
        claim = read(self.source, base + "/claim.json")
        start, stop = ticks.capture_window(scope["requested_ns"], at, self.span)
        check(
            claim["sample"] == s.dg(scope)
            and start <= claim["started"] <= raw["start"] < stop - self.span
            and raw["pages"][-1]["received"] < stop,
            "OBS_ACQUISITION",
        )
        if fast:
            tick = prior_tick
        else:
            tick = ticks.decide(
                scope, raw, self.policy, self.rule, self.config, plan, prior, self.guard, prior_tick
            )
            if prior_tick is None:
                self.save(path, tick)
            else:
                check(s.dg(tick) == s.dg(prior_tick), "OBS_CHANGED")
        digest = s.dg([claim, raw, tick])
        stamps = self.proof(
            "books", topic, digest, tick["known_ns"], limit, write=write, author_limit=at + NS
        )
        return tick if stamps else None

    def poll(self):
        for plan in self.plans:
            at = plan["phase_known"] * NS
            if clock() < at:
                return dict(status="WAIT_PHASE", wake_ns=at)
            if not self.phase(plan, True):
                return dict(
                    status="WAIT_PHASE_CONFIRMATION",
                    until_ns=plan["start"] * NS - self.config["lead_ns"],
                )
            prior = None
            for i in range(plan["count"]):
                scope = self.scope(plan, i)
                at = scope["at"] * NS
                start, stop = ticks.capture_window(scope["requested_ns"], at, self.span)
                if clock() < start:
                    return dict(status="WAIT_CAPTURE", wake_ns=start)
                if clock() < at:
                    if self.role == "author":
                        self.capture(scope, start, stop)
                    return dict(status="WAIT_TICK", wake_ns=at)
                topic = ["tick", self.lock["sha256"], s.dg(scope)]
                complete = self.exists(self.counter, trace.path_for(self.case, topic))
                prior = self.tick(plan, scope, prior, write=True, fast=complete)
                if prior is None:
                    return dict(status="WAIT_TICK_CONFIRMATION", at_ns=at)
        if clock() <= self.day["ready_ns"]:
            return dict(status="WAIT_CLOSE", wake_ns=self.day["ready_ns"] + 1)
        return dict(status=self.finish())

    def assemble(self, table, receipt, saved):
        spec = self.spec
        a, b = spec["profile"]["priority"]
        native = self.window["native"]
        contract = sync._contracts(spec["profile"])[native]
        values = {k: {} for k in ticks.ORIGINS}
        history = {ctx._at(r["decision_time"]): r for r in table["rows"]}
        audits = {}
        for plan in self.plans:
            self.phase(plan, False)
            name = plan["phase"]
            tape = []
            prior = None
            for i in range(plan["count"]):
                scope = self.scope(plan, i)
                prior = self.tick(plan, scope, prior, history=history)
                row = {k: plan[k] for k in ("pool", "currency", "session", "data")}
                tape.append(dict(row, quotes={native: prior["quote"]}, orders=prior["orders"]))
            for channel, key in (("books", None), ("first", a), ("second", b)):
                items = [r["orders"][key] if key else r["quotes"][native] for r in tape]
                values[channel][name] = dict(member=key, session=plan["session"], ticks=items)
            statement, audit = accounts.reconcile(spec["profile"], contract, plan, tape, self.guard)
            audits[name] = audit
            known = clock() // NS if saved is None else saved["values"]["statements"][name]["known"]
            check(s.stamp(known) and statement["closed_at"] <= known <= clock() // NS, "OBS_CLOSED")
            values["statements"][name] = dict(
                statement=statement,
                reconciled=True,
                known=known,
                source=s.dg([self.lock["sha256"], s.dg(tape), audit, statement]),
            )
        earlier = None if saved is None else saved["values"]["failures"]
        values["failures"], minutes = failures(self.lock, table, receipt, self.guard, earlier)
        known = ctx._iso(clock()) if saved is None else saved["known"]
        check(
            max(ctx._at(v["known"]) for v in values["failures"].values())
            <= ctx._at(known)
            <= clock()
            and all(r["known"] * NS <= ctx._at(known) for r in values["statements"].values()),
            "OBS_RELEASE",
        )
        result = dict(
            schema=ticks.VERSION,
            lock=self.lock["sha256"],
            known=known,
            values=values,
            minutes=minutes,
            primary=s.dg(receipt),
            accounts=audits,
            authority="NONE",
        )
        check(saved is None or s.dg(saved) == s.dg(result), "OBS_REPLAY")
        return result

    def files(self):
        return {k: f"{k}/{s.dg(self.window)}.json" for k in (*public.ORIGINS, *ticks.ORIGINS)}

    def finish(self):
        from scripts.ops import offline_schedule_study_v1 as study

        author = self.role == "author"

        def stopped():
            self.guard()
            return False

        public.deliver(
            self.root,
            self.binding,
            self.lock["body"]["parent"]["previous_end"],
            trusted=s.dg(self.binding),
            veto=stopped,
            second=not author,
        )
        if not self.exists(self.counter, public.marker(self.window)):
            return "WAIT_PUBLIC"
        files = self.files()
        items = {}
        times = {}
        for k in public.ORIGINS:
            record = read(self.source, files[k])
            proof = read(self.counter, files[k])
            pin = public.check_public(
                self.binding["paths"], self.window, k, record, proof, self.guard
            )
            items[k] = dict(record=s.dg(record), witness=s.dg(proof), captures=pin)
            times[k] = ctx._at(proof["known"])
            if k == "execution":
                table = record["value"]
                bars_at = record["known"]
        path = self.base + "/study.json"
        present = self.exists(self.source, path)
        if not present:
            check(
                not any(
                    self.exists(root, files[k])
                    for k in ticks.ORIGINS
                    for root in (self.source, self.counter)
                ),
                "OBS_REPORT_LOST",
            )
            if not author:
                return "WAIT_REPORT"
        original = read(self.source, path) if present else None
        self.guard()
        receipt, _ = study._measure(self.lock["body"], study.frame_of(table))
        result = self.assemble(table, receipt, original)
        check(max(times.values()) <= ctx._at(result["known"]), "OBS_PUBLIC_TIME")
        trace.failure_grid(
            result["values"]["failures"],
            list(result["values"]["failures"]),
            table,
            self.lock,
            bars_at,
            result["known"],
        )
        if not present:
            self.save(path, result)
        report_pin = s.dg(result)
        for k, origin in ticks.ORIGINS.items():
            row = dict(
                channel=k,
                window=self.window,
                origin=origin,
                known=result["known"],
                value=result["values"][k],
            )
            if author:
                self.save(files[k], row)
            if not self.exists(self.source, files[k]):
                check(not self.exists(self.counter, files[k]), "OBS_RECORD_LOST")
                return "WAIT_REPORT"
            check(s.dg(read(self.source, files[k])) == s.dg(row), "OBS_RECORD")
            if not author and not self.exists(self.counter, files[k]):
                self.save(files[k], dict(record=s.dg(row), known=ctx._iso(clock())))
            if not self.exists(self.counter, files[k]):
                continue
            proof = read(self.counter, files[k])
            times[k] = ctx._at(proof["known"])
            check(
                proof == dict(record=s.dg(row), known=proof["known"])
                and ctx._at(row["known"]) <= times[k] <= clock(),
                "OBS_PROOF",
            )
            items[k] = dict(record=s.dg(row), witness=s.dg(proof), observation=report_pin)
        if set(items) != set(files):
            return "WAIT_REGISTER"
        confirmed = True
        for k, item in items.items():
            topic = ["channel", k, self.lock["sha256"]]
            signed = self.proof(k, topic, s.dg(item), times[k], self.day["deadline_ns"], write=True)
            confirmed &= bool(signed)
        if confirmed:
            return "CONFIRMED"
        return "SIGNED" if author else "WAIT_AUTHOR"


def archive(feeds):
    if not hasattr(feeds, "observation"):
        j = feeds.journal
        folder = Path(feeds.binding["paths"][0][0])
        feeds.observation = read(
            folder, f"observation/{s.dg(j.case)}/{j.lock['sha256']}/study.json"
        )
    return feeds.observation


def verify(feeds, record):
    original = archive(feeds)
    check(
        record["known"] == original["known"]
        and s.dg(record["value"]) == s.dg(original["values"][record["channel"]]),
        "OBS_CONTENT",
    )
    return s.dg(original)


def replay(feeds, spec, table, receipt):
    j = feeds.journal
    reader = Observer(feeds.root, feeds.binding, j.case, j.lock, spec, feeds.check)
    reader.assemble(table, receipt, archive(feeds))


def requested(root, *, trusted, veto, role, sign):
    """External key-holder polling. No worker registration or learner-side acquisition."""
    from scripts.ops import offline_schedule_study_v1 as study

    prep.h.attribution._offline()
    study.custody.signals._layout(root)
    manifest = read(root, "source/manifest.json")
    check(
        role in ("author", "witness")
        and callable(sign)
        and s.pin(trusted)
        and s.dg(manifest) == trusted
        and manifest["authority"] == "NONE"
        and manifest["schema"] == "s4_slot3_supply.v1"
        and manifest["origin"] == study.custody._identity(root / "source"),
        "OBS_MANDATE",
    )
    binding = manifest["study"]
    check("observation" in binding, "OBS_REQUIRED")
    answers = {}
    folder = prep.h._safe(root, "source/context")
    if not folder.exists():
        return answers
    for path in sorted(folder.iterdir()):
        key = path.name
        check(s.pin(key) and path.resolve() == path, "OBS_ROOT")
        if not prep.h._safe(path, "observation/request.json").exists():
            continue
        request = read(path, "observation/request.json")
        lock = request["parent"]
        lease = s.read(lock, lock["sha256"])
        parent = lease["parent"]
        case = read(path, "journal/case.json")
        day = case["day"]
        paired = read(path, "design/accepted.json")
        packet = read(path, "design/response.json")
        initial = dict(request=key, stage="design", parent=parent, authority="NONE")
        design = s.sealed(lease["design"])
        check(
            request == dict(request=key, stage="observation", parent=lock, authority="NONE")
            and case == dict(trace.case_of(binding, key, parent), requested_ns=case["requested_ns"])
            and day["preparation_ns"] <= case["requested_ns"] <= lease["issued"] < day["opening_ns"]
            and lease["issued"] <= clock()
            and lock == ctx._freeze(parent, design, design["sha256"], lease["issued"])
            and read(path, "design/request.json") == initial
            and packet == dict(request=s.dg(initial), packet=design, bars=None)
            and paired == dict(request=s.dg(initial), response=s.dg(packet))
            and paired == read(root, f"witness/context/{key}/design.json")
            and read(path, "design/origins.json")["binding"] == s.dg(binding)
            and day["choice"] == s.dg(manifest["first"][day["day"]])
            and day["selection"] == manifest["first"][day["day"]]["choice"]
            and day["series"] == manifest["series"]["sha256"],
            "OBS_CASE",
        )
        if clock() >= day["deadline_ns"]:
            answers[key] = dict(status="CLOSED")
            continue

        def guard():
            prep.h.attribution._offline()
            check(
                veto() is False
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1"
                and not any(os.path.lexists(root / p / "PAUSE") for p in ("", "source", "witness"))
                and study._roots(root, *(p[0] for p in binding["paths"])) == binding["paths"]
                and lease["issued"] <= clock() < day["deadline_ns"]
                and read(path, "observation/request.json") == request
                and read(path, "journal/case.json") == case
                and read(root, f"witness/context/{key}/journal/case.json") == dict(pin=s.dg(case))
                and s.dg(read(root, "source/manifest.json")) == trusted,
                "OBS_STOP",
            )

        guard()
        study.custody.handoff.intake.host.clean_revision(day["selection"]["revision"])
        source = Path(binding["paths"][0][0])
        spec = read(source, f"protocol/{s.dg(day['window'])}.json")["value"]
        task = Observer(root, binding, case, lock, spec, guard, role, sign)
        answers[key] = task.poll()
    return answers
