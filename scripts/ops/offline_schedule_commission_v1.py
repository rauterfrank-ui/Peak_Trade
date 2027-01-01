"""One explicit offline commission, from preflight to the existing programme owner.

No daemon, signer, operator default, automatic approval or run-time configuration.
"""

from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
import re
import unicodedata

from scripts.ops import offline_schedule_bootstrap_v1 as boot
from scripts.ops import offline_schedule_continuity_v1 as duty
from scripts.ops import offline_schedule_mandate_v1 as mandates
from scripts.ops import offline_schedule_programme_custody_v1 as custody

s, check, q = duty.s, duty.check, duty.qualification
VERSION = "s4.schedule.commission.v1"


def _roles(roles):
    check(
        set(roles) == {"supervisor", "author", "witness", "reader", "custodian"}
        and all(type(v) is str and v.strip() == v and v for v in roles.values())
        and len({unicodedata.normalize("NFKC", v).strip().casefold() for v in roles.values()}) == 5,
        "COMMISSION_ROLES",
    )


def calendar(entries, terms):
    """Price bootstrap against the first booking boundary, not the last day's opening.

    Return a private copy for the planner. Keep the requested constraints intact
    in the commission. This is a timing bound, never a promise of HTTP throughput.
    """
    check(len(entries) == len(terms) >= 2, "COMMISSION_CYCLE")
    rows = []
    pairs = []
    for item in entries:
        draft = item["draft"]
        (day,) = draft["windows"]
        spec = terms[day]
        series = spec["series"]
        opening = series["first_open_ns"]
        check(
            str(opening) == day
            and s.stamp(opening)
            and opening % s.DAY == 0
            and s.stamp(series["lead_ns"])
            and s.stamp(series["advance_ns"])
            and s.stamp(item["constraints"]["before_ns"])
            and item["constraints"]["before_ns"] <= opening,
            "COMMISSION_DAY",
        )
        development = opening - series["lead_ns"]
        start = development - series["advance_ns"]
        # preview requires (floor(max(now,start)/NS)+1)*NS < development.
        latest = ((development - 1) // duty.NS) * duty.NS - 1
        check(0 < start <= latest, "COMMISSION_BOOKING")
        window = spec["windows"][day]
        duty.watch.research._terms(window, dict(open_ns=opening))
        first, second = (q.ctx._at(window[k]) for k in ("first_close", "second_close"))
        period = draft["windows"][day]
        begins, ends = (q.ctx._at(period[k]) for k in ("start", "end"))
        original = (
            draft["preparation"].get("freshness", {}).get("xperp_source") == q.prep.fresh.BOOK_FIRST
        )
        row = dict(
            open_ns=opening,
            start_ns=start,
            development_ns=development,
            latest_preview_ns=latest,
            first_close_ns=first,
            second_close_ns=second,
            observation_start_ns=begins,
            observation_end_ns=ends,
            original=original,
        )
        if original:
            check(begins % s.MIN == 0 and ends - begins == 959 * s.MIN, "ORIGINAL_SCOPE")
        if rows:
            previous = rows[-1]
            check(
                all(
                    row[k] == previous[k] + s.DAY for k in ("open_ns", "start_ns", "development_ns")
                )
                and original == previous["original"],
                "COMMISSION_SEQUENCE",
            )
            if original:
                a, b = previous["first_close_ns"], previous["second_close_ns"]
                check(
                    a == begins and a + 359 * s.MIN < b and b + 359 * s.MIN <= ends, "ORIGINAL_GRID"
                )
                pairs.append(
                    dict(
                        previous_ns=previous["open_ns"],
                        next_ns=opening,
                        A_ns=a,
                        B_ns=b,
                        closes_per_window=360,
                        shared_minutes=720,
                    )
                )
        rows.append(row)
    boundary = rows[0]["latest_preview_ns"]
    priced = deepcopy(entries)
    for item in priced:
        c = item["constraints"]
        c["before_ns"] = min(c["before_ns"], boundary)
    return priced, dict(days=rows, pairs=pairs, latest_preview_ns=boundary, authority="NONE")


def _layout(order, archive):
    _roles(order["roles"])
    priced, grid = calendar(order["entries"], order["terms"])
    plan = s.read(order["plan"], order["plan"]["sha256"])
    check(
        order["schema"] == VERSION
        and order["custody"] == archive.trusted
        and plan["inputs"] == s.dg(priced)
        and grid == order["calendar"]
        and plan["finish_ns"] <= grid["latest_preview_ns"]
        and order["authority"] == plan["authority"] == "NONE"
        and plan["status"] == "PLAN_ONLY"
        and plan.get("window_method") == q.prep.fresh.WINDOWS
        and re.fullmatch("[0-9a-f]{40}", order["revision"]),
        "COMMISSION_BINDING",
    )
    ticket = plan["storage"]
    profile = s.read(ticket, ticket["sha256"])["profile"]
    check(
        profile["cycle"] == archive.cycle
        and set(profile["days"]) == set(order["terms"])
        and len(plan["days"]) == len(profile["days"]) >= 2,
        "COMMISSION_CYCLE",
    )
    escrow = profile.get("custody", {})
    check(
        escrow.get("primary") == str(archive.root)
        and escrow.get("witness") == str(archive.witness)
        and escrow.get("progress") == archive.progress.reservation,
        "COMMISSION_CUSTODY",
    )
    paths = [archive.root, archive.witness]
    paths.extend(Path(profile[key]) for key in ("office", "vault", "effects", "budget"))
    for entry, slot in zip(order["entries"], plan["days"], strict=True):
        day = slot["day"]
        template = order["terms"][day]
        series = template["series"]
        draft = entry["draft"]
        check(
            set(template) == {"series", "windows", "comparison"}
            and set(template["windows"]) == {day}
            and str(series["first_open_ns"]) == day
            and series["revision"] == order["revision"]
            and len(series["days"]) == 1
            and set(series["days"][0]) == {"slot", "criteria", "stress"}
            and set(draft["windows"]) == {day}
            and "storage" not in draft,
            "COMMISSION_DAY",
        )
        q._comparison(series, template["comparison"])
        s.validate_stress(series["days"][0]["stress"])
        check(
            s.stamp(series["lead_ns"])
            and s.stamp(series["advance_ns"])
            and type(series["days"][0]["slot"]) is int
            and series["days"][0]["slot"] in s.journal.SURFACES
            and plan["finish_ns"] < int(day) - series["lead_ns"],
            "COMMISSION_DEVELOPMENT",
        )
        options = draft["qualification"]["days"][day]
        check(entry["universe"] == sorted(options) and options, "COMMISSION_OPTIONS")
        for native, rule in options.items():
            product = duty.ready.products.slot(native)
            choice = dict(series["days"][0], native=native, instrument=product.instrument_id)
            if product.instrument_type == "FUTURES":
                if "xperp" not in rule:
                    # An unseen future must obtain its terms in bootstrap. No
                    # provisional choice or invented expiry can enter a preview.
                    continue
                choice["xperp"] = rule["xperp"]
            list(duty.signals.planning._windows(dict(series, days=[choice])))
        paths.extend(
            Path(x)
            for x in (profile["days"][day], entry["root"], draft["records"], draft["register"])
        )
    duty._separate(paths)
    return profile


def proposal(entries, terms, *, revision, release, roles, archive, timing, history=None):
    """Price the entire request, including every option. No booking or acquisition."""
    duty.h.attribution._offline()
    archive.verify()
    _roles(roles)
    check(
        "storage_profile" in timing and not any(k.startswith("_") for k in timing),
        "COMMISSION_TIMING",
    )
    priced, grid = calendar(entries, terms)
    plan = boot.plan_studies(priced, **timing, history=history)
    packet = s.sealed(
        dict(
            schema=VERSION,
            revision=revision,
            release=release,
            roles=roles,
            custody=archive.trusted,
            entries=entries,
            calendar=grid,
            terms=terms,
            plan=plan,
            authority="NONE",
        )
    )
    _layout(s.read(packet, packet["sha256"]), archive)
    return packet


def _offers(order, profile, results):
    plan = order["plan"]
    check(
        results["authority"] == "NONE" and results["programme"] == plan["sha256"],
        "COMMISSION_SUPPLY",
    )
    entries = []
    for slot, item, source in zip(
        plan["body"]["days"], results["days"], order["entries"], strict=True
    ):
        day = slot["day"]
        study = item["study"]
        check(
            item["status"] == "PROPOSAL_ONLY"
            and study["storage"] == plan["body"]["storage"]
            and set(study["windows"]) == {day}
            and study["preparation"] == item["result"]["preparation"],
            "COMMISSION_STUDY",
        )
        expected = deepcopy(source["draft"])
        expected.update(storage=plan["body"]["storage"], preparation=item["result"]["preparation"])
        for native, rule in expected["qualification"]["days"][day].items():
            product = duty.ready.products.slot(native)
            if product.instrument_type == "FUTURES" and "xperp" not in rule:
                rule["xperp"] = item["result"]["options"][native]["xperp"]
                duty.ready.products.verify(product, rule["xperp"], int(day), int(day) + s.DAY)
        check(s.dg(expected) == s.dg(study), "COMMISSION_DRAFT")
        terms = order["terms"][day]
        packet = s.sealed(
            dict(
                series=terms["series"],
                windows=terms["windows"],
                origins="NEW_PUBLIC_N5",
                study=study,
            )
        )
        entries.append((Path(profile["days"][day]), packet, packet["sha256"]))
    return entries


def _propose(order, profile, entries):
    packet = duty.propose(
        Path(profile["office"]),
        Path(profile["vault"]),
        entries,
        revision=order["revision"],
        operator=order["roles"]["supervisor"],
    )
    check(
        duty.storage.check_programme(packet["body"]) == order["plan"]["body"]["storage"],
        "COMMISSION_STORAGE",
    )
    return packet


def _source(archive, item):
    (day,) = item["draft"]["windows"]
    head = archive.heads(day)[1]
    check(s.pin(head), "COMMISSION_HEAD")
    return dict(root=item["root"], head=head)


def challenge(packet, order, archive):
    """Public assignments exclude checked_ns. Repreview after originals arrive."""
    plan = packet["body"]
    return s.sealed(
        dict(
            authority="NONE",
            request=s.dg(order),
            days=[
                dict(
                    address=q.address(plan, entry),
                    case=q.assignment(
                        plan["operator"], entry["preview"], entry["proposal"], order["roles"]
                    ),
                    proposal=entry["proposal"],
                    archive=_source(archive, item),
                    comparison=order["terms"][str(entry["preview"]["body"]["open_ns"])][
                        "comparison"
                    ],
                )
                for entry, item in zip(plan["days"], order["entries"], strict=True)
            ],
        )
    )


def deposit(archive, request, *, address, packet, trusted):
    """Custodian interface. The daily original and ALL independent anchor pins are inputs."""
    order = s.read(archive.original(request), request)
    check(archive.lookup("commission/request") == request, "COMMISSION_REUSE")
    preview = archive._load("commission/previews")
    check(preview is not None, "COMMISSION_PREVIEW")
    plan = preview["body"]
    entries = [entry for entry in plan["days"] if q.address(plan, entry) == address]
    check(len(entries) == 1, "COMMISSION_ADDRESS")
    entry = entries[0]
    p = entry["preview"]["body"]
    body = s.read(packet, trusted)
    check(
        body["address"] == address
        and body["schema"] == q.VERSION
        and body["authority"] == "NONE"
        and body["roles"] == order["roles"]
        and body["release"] == order["release"],
        "COMMISSION_ASSIGNMENT",
    )
    check(
        s.stamp(body["known_ns"]) and body["known_ns"] <= duty.now() < p["development_ns"],
        "COMMISSION_TIME",
    )
    for key, pin in q.anchors(p, body).items():
        check(archive.lookup(key) == pin, "COMMISSION_ANCHOR")
    archive.retain(packet, trusted=trusted)
    archive.attest(address, trusted)


@dataclass(frozen=True)
class Commission:
    archive: custody.Archive
    trusted: str
    veto: object
    mandate: mandates.Mandate

    def _stop(self):
        if self.veto() is not False:
            return True
        check(type(self.mandate) is mandates.Mandate, "MANDATE_MISSING")
        self.mandate.active(self.archive, duty.now)
        return self.veto() is not False

    def _guard(self):
        check(self._stop() is False, "COMMISSION_VETO")
        self.archive.verify()

    def _request(self):
        duty.h.attribution._offline()
        self._guard()
        order = s.read(self.archive.original(self.trusted), self.trusted)
        profile = _layout(order, self.archive)
        case = self.mandate.reopen(self.archive, order, duty.now)
        if self.archive.lookup("commission/previews") is None:
            first = str(order["calendar"]["days"][0]["open_ns"])
            if self.archive.heads(first)[0] == 0:
                plan = order["plan"]["body"]
                self.mandate.initial(self.archive, case, duty.now)
                check(plan["start_ns"] < case["inputs_until_ns"], "MANDATE_INPUT_TIME")
                check(duty.now() <= plan["latest_start_ns"], "MANDATE_LATE")
        check(self.archive.lookup("commission/request") in (None, self.trusted), "COMMISSION_REUSE")
        for key in ("office", "vault", "budget", "effects"):
            duty.storage._identity(profile[key])
        return order, profile

    def _prepare(self, order, profile, wait_until, history):
        saved = self.archive._load("commission/previews")
        if saved is not None:
            return saved
        plan = order["plan"]
        priced, grid = calendar(order["entries"], order["terms"])
        deadline = grid["latest_preview_ns"]
        case = self.mandate.reopen(self.archive, order, duty.now)
        tips = {key: self.archive.heads(key) for key in profile["days"]}
        first = str(grid["days"][0]["open_ns"])

        def before_development():
            self._guard()
            check(duty.now() <= deadline, "COMMISSION_DEVELOPMENT")
            if tips[first][0] == 0:
                self.mandate.initial(self.archive, case, duty.now)

        before_development()

        def checkpoint(day, pin):
            before_development()
            index, previous = tips[day]
            self.archive.checkpoint(day, index, previous, pin)
            tips[day] = (index + 1, pin)

        result = boot.provision_studies(
            priced,
            plan,
            trusted=plan["sha256"],
            heads={day: head for day, (_, head) in tips.items()},
            guard=before_development,
            wait_until=wait_until,
            checkpoint=checkpoint,
            history=history,
        )
        self._guard()
        if result["status"] != "PROPOSAL_ONLY":
            check(result["authority"] == "NONE", "COMMISSION_SUPPLY")
            fault = s.sealed(result)
            self.archive._store("commission/hold", fault)
            return fault
        for key, item in zip((r["day"] for r in plan["body"]["days"]), result["days"], strict=True):
            check(
                item["head"] == tips[key][1] and tips[key] == self.archive.heads(key),
                "COMMISSION_HEAD",
            )
        packet = _propose(order, profile, _offers(order, profile, result))
        self._guard()
        self.archive._store("commission/assignment", challenge(packet, order, self.archive))
        self.archive._store("commission/previews", packet)
        return packet

    def advance(self, *, wait_until, provide, history=None):
        """One resumable intake. The independent provider deposits originals, never approvals."""
        order, profile = self._request()
        q._release(order["revision"], order["release"])
        self._guard()
        with duty.watch.intake.exclusive_v1(self.archive.root / "intake.lock"):
            self.archive._store("commission/request", s.sealed(order))
            hold = self.archive._load("commission/hold")
            if hold is not None:
                return hold
            check(self.archive.lookup("programme") is None, "COMMISSION_REGISTERED")
            packet = self.archive._load("commission/programme")
            if packet is None:
                first = self._prepare(order, profile, wait_until, history)
                if self.archive.lookup("commission/hold") is not None:
                    return first
                request = challenge(first, order, self.archive)
                bound = request["sha256"]
                check(self.archive.lookup("commission/assignment") == bound, "COMMISSION_CHANGED")
                previous = first["body"]["days"]
                self._preflight(first["body"])
                missing = [
                    row["address"]
                    for row in request["body"]["days"]
                    if self.archive.lookup(row["address"]) is None
                ]
                if missing:
                    self._guard()
                    provide(request, tuple(missing))
                    self._guard()
                    missing = [key for key in missing if self.archive.lookup(key) is None]
                    if missing:
                        self._preflight(first["body"])
                        return s.sealed(
                            dict(
                                status="AWAITING_ORIGINALS",
                                missing=missing,
                                request=self.trusted,
                                authority="NONE",
                            )
                        )
                entries = [
                    (Path(e["preview"]["body"]["root"]), e["proposal"], e["proposal"]["sha256"])
                    for e in previous
                ]
                packet = _propose(order, profile, entries)
                check(
                    challenge(packet, order, self.archive)["sha256"] == bound, "COMMISSION_CHANGED"
                )
            return self._review(packet, order)

    def _preflight(self, plan):
        for entry in plan["days"]:
            p = entry["preview"]["body"]
            self._guard()
            duty._guard(plan, self._stop, p)
            check((duty.now() // duty.NS + 1) * duty.NS < p["development_ns"], "DUTY_LATE")

    def _assignment(self, packet, order):
        saved = self.archive._load("commission/assignment")
        check(
            saved is not None and saved == challenge(packet, order, self.archive),
            "COMMISSION_CHANGED",
        )

    def _review(self, packet, order):
        plan = s.read(packet, packet["sha256"])
        self._preflight(plan)
        self._assignment(packet, order)
        result = duty.review(packet, trusted=packet["sha256"], keeper=self.archive)
        for entry, row, item in zip(
            plan["days"], result["body"]["days"], order["entries"], strict=True
        ):
            pin = row["qualification"]
            original = s.read(self.archive.original(pin), pin)
            check(
                original["roles"] == order["roles"] and original["release"] == order["release"],
                "COMMISSION_ASSIGNMENT",
            )
            day = str(entry["preview"]["body"]["open_ns"])
            check(
                s.dg(original["comparison"]) == s.dg(order["terms"][day]["comparison"]),
                "COMMISSION_COMPARISON",
            )
            if duty._original_contract(entry):
                check(original["archive"] == _source(self.archive, item), "COMMISSION_ARCHIVE")
            self.archive._store("commission/qualified/" + row["preview"], s.sealed(original))
        self._preflight(plan)
        self.archive._store("commission/programme", packet)
        self.archive._store("commission/review", result)
        return result

    def coordinate(self, *, wait_until, provide, authorize, history=None):
        """One external event. The authority may decline or defer without any registration."""
        order, _ = self._request()
        review = self.archive._load("commission/review")
        cached = review is not None
        if review is None:
            review = self.advance(wait_until=wait_until, provide=provide, history=history)
        body = s.read(review, review["sha256"])
        if body["status"] != "REVIEW_ONLY":
            return review
        q._release(order["revision"], order["release"])
        if self.archive.lookup("programme") is None:
            packet = self.archive.original(body["programme"])
            self._preflight(packet["body"])
            if cached:
                self._assignment(packet, order)
                check(
                    duty.review(packet, trusted=body["programme"], keeper=self.archive) == review,
                    "COMMISSION_REVIEW",
                )
        check(
            body["authority"] == "NONE"
            and body["programme"] == self.archive.lookup("commission/programme")
            and self.archive.lookup("commission/request") == self.trusted,
            "COMMISSION_APPROVAL",
        )
        self._guard()
        decision = authorize(s.sealed(body))
        self._guard()
        if decision is None:
            return s.sealed(body)
        approved, approval = decision
        return self.admit(approved=approved, approval=approval)

    def admit(self, *, approved, approval):
        """External programme pin AND local operator required. Never starts a role."""
        order, profile = self._request()
        check(
            self.archive.lookup("commission/request") == self.trusted
            and s.pin(approved)
            and approved == self.archive.lookup("commission/programme"),
            "COMMISSION_APPROVAL",
        )
        packet = self.archive.original(approved)
        self._assignment(packet, order)
        review = self.archive._load("commission/review")
        check(
            review is not None
            and review["body"]["programme"] == approved
            and review["body"]["status"] == "REVIEW_ONLY",
            "COMMISSION_APPROVAL",
        )
        plan = s.read(packet, approved)
        duty._approval(approval, plan)
        journal = custody.Journal(self.archive, approved)
        office, vault = (Path(profile[k]) for k in ("office", "vault"))
        check(
            plan["revision"] == order["revision"]
            and plan["operator"] == order["roles"]["supervisor"]
            and plan["office"] == duty._identity(office)
            and plan["vault"] == duty._identity(vault)
            and duty.storage.check_programme(plan) == order["plan"]["body"]["storage"],
            "COMMISSION_PLAN",
        )
        q._release(order["revision"], order["release"])
        self._guard()
        registered = self.archive.lookup("commission/registered")
        check(registered in (None, approved), "COMMISSION_REGISTERED")
        if registered is None:
            if not os.path.lexists(office / "programme.json"):
                self._preflight(plan)
                self.archive._store(
                    "commission/consent",
                    s.sealed(
                        dict(
                            programme=approved,
                            operator=approval.operator,
                            reference=s.dg(approval.approval),
                        )
                    ),
                )
                duty.register(
                    packet,
                    trusted=approved,
                    revision=order["revision"],
                    approval=approval,
                    veto=self._stop,
                    keeper=journal,
                    resume=True,
                )
        consent = self.archive._load("commission/consent")
        check(
            consent is not None
            and consent["body"]["programme"] == approved
            and consent["body"]["operator"] == approval.operator,
            "COMMISSION_APPROVAL",
        )
        host = duty.Programme(office, vault, approved, self._stop, journal)
        check(host._plan() == plan, "COMMISSION_PLAN")
        duty.dispatch.verify(office, approved, journal)
        for entry in plan["days"]:
            duty._guard(plan, self._stop, entry["preview"]["body"])
            duty._reopen(plan, entry, journal, full=True)
        self._guard()
        self.archive._store("commission/registered", packet)
        return host
