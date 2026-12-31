"""One explicit private Schedule poll. No background service or authority to trade."""

from dataclasses import dataclass, replace

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_requests_v1 as dispatch
from scripts.ops import offline_schedule_freshness_v1 as fresh
from scripts.ops import offline_schedule_research_v1 as research
from scripts.ops import scheduled_research_market_data_v1 as market

cycle, s, h = research.cycle, research.s, research.h
_read, _check = research._read, research._check


class _MinuteLimiter(market.okx.RateLimiter):
    """The public adapter calls wait before each HTTP attempt, including retries."""

    def __init__(self, close, veto):
        super().__init__()
        self.close = h._utc(close)
        self.veto = veto
        self.sent = None

    def wait(self):
        s._guard(self.veto)
        super().wait()
        s._guard(self.veto)
        end = self.close + h.MINUTE
        _check(self.close <= h._now() < end, "WINDOW_RETRY_CLOCK")
        budget = dispatch.wait(
            end.value,
            lambda: s._guard(self.veto),
            lambda: h._now().value,
            channel="window",
            retry=self.sent is not None,
        )
        self.sent = h._now().value
        _check(self.close.value <= self.sent < end.value, "WINDOW_RETRY_CLOCK")
        return budget


def _pending(role, text, close, native, anchor):
    data = fresh.rows(text)
    target = close // fresh.MS - 60_000
    if role == "funding":
        times = [int(row["fundingTime"]) for row in data]
        _check(
            all(row["instId"] == native for row in data)
            and len(times) == len(set(times))
            and all(x <= target for x in times),
            "WINDOW_FUNDING",
        )
        return anchor and target not in times
    matches = [row for row in data if row[0] == str(target)]
    if not matches:
        _check(all(int(row[0]) < target for row in data), "WINDOW_GRID")
        return True
    [row] = matches
    _check(len(row) == (9 if role == "ohlcv" else 6) and row[-1] in ("0", "1"), "WINDOW_CANDLE")
    return row[-1] == "0"


def _verify_pages(row, limits, anchor):
    if limits is None:
        return
    intervals = fresh.retry_intervals(limits)
    close = h._utc(row["close"]).value
    last = h._utc(row["requested"]).value
    responses = row["responses"]
    for role in market.SERIES:
        reply = responses[role]
        attempts = reply["attempts"]
        _check(
            type(attempts) is list and 1 <= len(attempts) <= limits["attempts"], "WINDOW_ATTEMPTS"
        )
        for i, item in enumerate(attempts):
            _check(
                set(item) == {"sent", "received", "body"}
                and s.stamp(item["sent"])
                and s.stamp(item["received"])
                and last + (intervals["window_" + role] if i else 0)
                <= item["sent"]
                <= item["received"]
                < close + fresh.MIN,
                "WINDOW_RECEIPT",
            )
            final = i == len(attempts) - 1
            _check((item["body"] is None) == final, "WINDOW_BODY")
            text = reply["body"] if final else item["body"]
            _check(_pending(role, text, close, reply["instId"], anchor) != final, "WINDOW_FIRST")
            last = item["received"]
    _check(last <= h._utc(row["received"]).value, "WINDOW_LATE")


def _claim(judge, native, begin, limits):
    name = f"capture-{begin}.json"
    _check(not h._safe(judge.review.vault, name).exists(), "WINDOW_INTERRUPTED")
    judge._save(name, dict(native=native, close=begin, limits=s.dg(limits), started=h._now().value))


def _public(veto, limits=None, anchors=(), judge=None):
    """Repeat only a missing or unfinished close within its original UTC minute."""

    def observe(*, native, underlying, close):
        limiter = _MinuteLimiter(close, veto)
        begin = h._utc(close).value
        anchor = begin in anchors
        if limits is not None:
            intervals = fresh.retry_intervals(limits)
            s._guard(veto)
            _check(begin <= h._now().value < begin + fresh.MIN, "WINDOW_RETRY_CLOCK")
            _claim(judge, native, begin, limits)
        trail = {}

        def read(endpoint, params):
            if limits is None:
                limiter.sent = None
                return market.read_page(endpoint, params, limiter)[0]
            role = next(k for k, (uri, _) in market.SERIES.items() if uri == endpoint)
            attempts = trail[role] = []

            def now():
                return h._now().value

            stop = begin + fresh.MIN
            while True:
                s._guard(veto)
                sent = now()
                _check(begin <= sent < stop, "WINDOW_RETRY_CLOCK")
                limiter.sent = None
                body, _ = market.read_page(endpoint, params, limiter)
                if limiter.sent is not None:
                    sent = limiter.sent
                received = now()
                s._guard(veto)
                _check(sent <= received < stop, "WINDOW_RETRY_CLOCK")
                text = body.decode("utf8")
                pending = _pending(role, text, begin, native, anchor)
                attempts.append(dict(sent=sent, received=received, body=text if pending else None))
                if not pending:
                    return body
                _check(len(attempts) < limits["attempts"], "WINDOW_EXHAUSTED")
                fresh.pause(
                    received + intervals["window_" + role], stop, lambda: s._guard(veto), now
                )

        pages = cycle.minute_reader(read, veto)(native=native, underlying=underlying, close=close)
        for k, attempts in trail.items():
            pages[k]["attempts"] = attempts
        return pages

    return observe


def _second(work, folder, row, first, ticket):
    ready = _read(work, "candidate-shadow/ready.json")
    feedback = s.read(_read(folder, "feedback.json"), row["proposal"])
    choice = feedback["with_failure"] or feedback["control"]
    search = h._utc(ticket["search"]["created_at"])
    _check(
        first is not None
        and row == _read(folder, "second.json")
        and row["first"] == first == ready["plan"]
        and row["mandate"] == ticket["mandate_pin"]
        and row["answer"] == s.dg(ready)
        and row["original"] == ready["experiment"] == feedback["hypothesis"]["original"]
        and row["variant"] == choice["selected"] == feedback["hypothesis"]["proposed"]
        and s.pin(row["variant"])
        and row["variant"] != row["original"]
        and row["parameters"] == choice["parameters"]
        and row["search"] == choice["proof"]
        and row["unit"] == feedback["comparison"]["unit"]
        and row["meta"] is None
        and all(row[k] == v for k, v in h.LIMITS.items())
        and h._utc(ready["known"]) < search <= h._utc(row["registered"]) <= h._now(),
        "WINDOW_SECOND",
    )


def _plans(work, judge, *, publish):
    """Keep the original registrations outside the measurement copy, across restarts."""
    vault = judge.review.vault
    folder = h._safe(work, "stunde-null-handoff")
    prior = None
    for phase, base, name in (
        ("A", work, "first.json"),
        ("B", h._safe(folder, "successor"), "second.json"),
    ):
        marker = h._safe(vault, f"window-{phase}.json")
        plan = h._safe(base, "candidate-shadow/plan.json")
        if not plan.exists():
            # second.json alone can be the uncommitted B intent. The original owner
            # may complete it only while B registration is still timely.
            _check(
                not marker.exists()
                and (phase == "B" or not h._safe(folder, name).exists())
                and not h._safe(plan.parent, "observations").exists(),
                "WINDOW_PLAN_LOST",
            )
            continue
        verdict = _read(vault, "verdict.json")
        ticket = verdict["approval"]
        _check(verdict["status"] == "REVIEWED_CANDIDATE" and ticket is not None, "WINDOW_VERDICT")
        mandate = s.read(ticket["mandate"], ticket["mandate_pin"])
        row = _read(plan.parent, plan.name)
        d = judge.appointment["design"]["body"]
        _check(
            _read(work, "s4-schedule/reviewed.json")["verdict"] == s.dg(verdict)
            and ticket["mandate"] == _read(folder, "mandate.json")
            and mandate["slot"] == d["slot"]
            and mandate["roles"] == judge.cohort["bundle"]["sha256"]
            and row["native"] == d["native"]
            and row["underlying"] == products.slot(d["native"]).index_id
            and row["count"] == 360
            and h._utc(row["registered"]) <= h._now()
            and row["first_close"] == mandate["first_close" if phase == "A" else "second_close"]
            and h._utc(row["registered"]) < h._utc(row["first_close"]) - h.MINUTE,
            "WINDOW_BINDING",
        )
        key = s.dg(row)
        if phase == "A":
            first = h._safe(folder, name)
            if not first.exists():
                _check(
                    not marker.exists()
                    and not publish
                    and {f.name for f in plan.parent.iterdir()} == {"plan.json"},
                    "WINDOW_FIRST",
                )
                continue
            _check(
                _read(folder, name) == dict(plan=key, mandate=ticket["mandate_pin"], **h.LIMITS),
                "WINDOW_FIRST",
            )
        else:
            _check(
                row["instrument"] == d["instrument"]
                and row["reference"] == _read(vault, "research.json")["decision"]["parameters"],
                "WINDOW_REFERENCE",
            )
            _second(work, folder, row, prior, ticket)
        proof = dict(
            phase=phase,
            prior=prior,
            plan=key,
            verdict=s.dg(verdict),
            complete=judge.receipt["complete"],
            authority="NONE",
        )
        if marker.exists():
            _check(_read(vault, marker.name) == proof, "WINDOW_CUSTODY")
        else:
            _check(not h._safe(plan.parent, "observations").exists(), "WINDOW_MARKER_LOST")
            judge._save(marker.name, proof)
        prior = key


def _finish(work, judge, state):
    """Independently bind both complete tapes and the original cycle after native readback."""
    root = h._safe(work, "stunde-null-handoff")
    vault = judge.review.vault
    final = state["cycle"]
    body = s.read(final, final["sha256"])
    lineage = s.read(_read(root, "lineage.json"), state["lineage"])
    _check(
        body == _read(work, "s4-schedule/cycle.json")
        and body["roles"] == judge.receipt["complete"]
        and body["lineage"] == state["lineage"]
        and body["measurement"] == s.dg(_read(root, "measurement.json"))
        and body["native"] == lineage["native"] == judge.cohort["row"]["native"]
        and s.dg(judge.review.originals()) == judge.receipt["witness"],
        "WINDOW_CYCLE",
    )
    proof = _window_proof(work, vault, final, getattr(judge.context_source, "freshness", None))
    pin = judge._save("windows.json", proof)
    _check(_read(vault, "windows.json") == proof, "WINDOW_READBACK")
    return dict(state, windows=pin)


def _window_proof(work, vault, final, limits=None):
    """Reconstruct both complete tapes without publishing or repairing a receipt."""
    root = h._safe(work, "stunde-null-handoff")
    body = s.read(final, final["sha256"])
    tapes = {}
    for phase, base in (("A", work), ("B", h._safe(root, "successor"))):
        folder = h._safe(base, "candidate-shadow")
        plan = _read(folder, "plan.json")
        key = s.dg(plan)
        pins, _ = h.shadow.minute_prefix(folder, plan, h._now())
        tape = _read(root, phase + "-tape.json")
        _check(
            len(pins) == 360
            and tape == dict(plan=key, tape=s.dg(pins), mandate=body["mandate"])
            and key == _read(vault, f"window-{phase}.json")["plan"],
            "WINDOW_TAPE",
        )
        parent = key
        first = h._utc(plan["first_close"])
        for i, pin in enumerate(pins):
            row = _read(folder, f"observations/{(first + i * h.MINUTE).value}.json")
            _verify_pages(row, limits, i == 0)
            if limits is not None:
                begin = (first + i * h.MINUTE).value
                claim = _read(vault, f"capture-{begin}.json")
                _check(
                    claim["native"] == plan["native"]
                    and claim["close"] == begin
                    and claim["limits"] == s.dg(limits)
                    and h._utc(row["requested"]).value
                    <= claim["started"]
                    <= row["responses"]["ohlcv"]["attempts"][0]["sent"],
                    "WINDOW_CLAIM",
                )
            intent = _read(root, f"{phase}-intent/{i}.json")
            ack = _read(root, f"{phase}/{i}.json")
            _check(
                s.dg(row) == pin
                and intent
                == dict(
                    parent=parent,
                    event={k: v for k, v in row.items() if k != "recorded"},
                    mandate=body["mandate"],
                )
                and ack == dict(parent=parent, minute=pin, number=i, mandate=body["mandate"]),
                "WINDOW_ACK",
            )
            parent = s.dg(ack)
        tapes[phase] = dict(tape=tape["tape"], last=parent, plan=key)
    _check(tapes["A"]["tape"] != tapes["B"]["tape"], "WINDOW_DUPLICATE")
    return dict(
        cycle=final["sha256"], tapes=tapes, verdict=s.dg(_read(vault, "verdict.json")), **h.LIMITS
    )


@dataclass(frozen=True)
class RoleWindows(research.RoleResearch):
    """Explicit extension of the reviewed case. drive waits outside the copy leases."""

    _finished = (*s.STOPPED_RESEARCH, "HOLD_RESEARCH", "EXPIRED", "NO_NEW_PROPOSAL", "MEASURED")

    def poll(self, series, *, trusted, copy_pin):
        return dict(super().poll(series, trusted=trusted, copy_pin=copy_pin), status="ROLE_WINDOWS")

    def _progress(self, judge, work):
        final = h._safe(judge.review.vault, "windows.json")
        _check(
            not final.exists() or h._safe(work, "s4-schedule/cycle.json").is_file(),
            "WINDOW_CYCLE_LOST",
        )
        if final.exists():
            _check(
                s.dg(_read(work, "s4-schedule/cycle.json"))
                == _read(judge.review.vault, "windows.json")["cycle"],
                "WINDOW_CYCLE_CHANGED",
            )
        _plans(work, judge, publish=False)
        limits = getattr(judge.context_source, "freshness", None)
        anchors = tuple(h._utc(judge.terms[k]).value for k in ("first_close", "second_close"))
        readers = replace(
            judge.readers, observe=_public(judge.readers.veto, limits, anchors, judge)
        )
        owner = replace(judge, readers=readers, windows=True)
        a = judge.appointment
        state = cycle._step(
            a["design"],
            a["design_pin"],
            judge.signal,
            replace(readers, review=owner),
            closed=judge.cohort,
            windows=True,
        )
        judge._guard()
        _check(not final.exists() or state["status"] == "MEASURED", "WINDOW_REGRESSION")
        if state["status"] in ("REGISTERED", "FOLLOWUP_REGISTERED", "MEASURED"):
            _plans(work, judge, publish=True)
        if state["status"] == "MEASURED":
            return _finish(work, judge, state)
        return state
