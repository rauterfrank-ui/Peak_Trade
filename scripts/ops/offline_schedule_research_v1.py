"""Private Schedule case through prospective research review. No registration or observation of A/B."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import math
import json

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_candidate_shadow_v1 as original
from scripts.ops import offline_schedule_closure_v1 as closure
from scripts.ops import scheduled_learning_research_v1 as research
from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments import learning_research_chain_readback_v1 as archives
from src.experiments.canonical_research_prepared_execution_v1 import decode_request_value_v1
from src.learning import stunde_null_evaluation_v1 as evaluation
from src.learning import stunde_null_research_context_v1 as context

cycle, s, h = closure.cycle, closure.s, closure.h
roles, intake = closure.roles, closure.intake
_read, _check = closure._read, s._check
planning = closure.execution.signals.planning


def _terms(terms, day):
    _check(
        set(terms) == {"first_close", "search_at", "second_close", "extra_fast", "tolerance"},
        "RESEARCH_TERMS",
    )
    first, search, second = (
        context._at(terms[k]) for k in ("first_close", "search_at", "second_close")
    )
    config = json.loads(s.CONFIG.read_bytes())
    reference = config["engine"]["economic_evaluation_v1"]["strategy_params"]
    fast, tolerance = terms["extra_fast"], terms["tolerance"]
    if "native" in day:
        products.verify(
            products.slot(day["native"]), day.get("xperp"), day["open_ns"], second + 360 * s.MIN
        )
    _check(
        first % s.MIN == second % s.MIN == 0
        and day["open_ns"] + s.DAY + s.master.CRON * cycle.NS < first - s.MIN
        and first + 360 * s.MIN < search < second - s.MIN
        and type(fast) is int
        and 0 < fast < reference["slow_window"]
        and fast not in (*config["next_fast_windows"], reference["fast_window"])
        and type(tolerance) in (int, float)
        and math.isfinite(tolerance)
        and tolerance >= 0,
        "RESEARCH_GRID",
    )


def _policy(owner, windows, issued):
    root = _read(owner.root, "policy.json")
    _check(
        s.dg(root) == owner.anchor
        and root["root"] == closure.execution.custody._identity(owner.root),
        "RESEARCH_OWNER",
    )
    series = root["series"]
    days = list(planning._windows(s.read(series, series["sha256"])))
    _check(
        s.stamp(issued)
        and issued <= roles._clock()
        and issued < days[0][1]["development_ns"]
        and isinstance(windows, dict)
        and set(windows) == {str(day["open_ns"]) for _, day in days},
        "RESEARCH_POLICY",
    )
    for _, day in days:
        _terms(windows[str(day["open_ns"])], day)
    return dict(
        schema="s4_research_policy.v1",
        owner=owner.anchor,
        issued=issued,
        windows=windows,
        authority="NONE",
    )


def freeze(owner, windows):
    """Before development. Retain the returned digest outside the copy across restarts."""
    worker = owner.inbox._worker(closure.execution.custody._separate(owner.root, owner.inbox))
    owner._guard(worker)
    with (
        s.offline_copy(worker.receiver, worker.learning),
        intake.exclusive_v1(h._safe(owner.root, "witness.lock")),
    ):
        worker._guard(_read(owner.root, "policy.json")["series"]["body"]["revision"])
        policy = _policy(owner, deepcopy(windows), roles._clock())
        pin = roles._save(owner.root, "research-policy.json", policy, worker._veto)
        owner._guard(worker)
        _policy(owner, windows, roles._clock())
        return pin


def _archive(work):
    """Fingerprint the past research only. Later A/B receipts do not belong to this cut."""
    files = {}
    for root in ("jobs", "completed", "market", "offline-ddo-research", "core", "s4-schedule"):
        folder = h._safe(work, root)
        for file in sorted(folder.rglob("*")):
            name = file.relative_to(work).as_posix()
            _check(not file.is_symlink(), "RESEARCH_PATH")
            if (
                file.is_dir()
                or name
                in (
                    "s4-schedule/reviewed.json",
                    "s4-schedule/context-pin.json",
                    "s4-schedule/cycle.json",
                )
                or file.name.endswith(".lock")
            ):
                continue
            files[name] = sha256(
                intake.review._regular(h._safe(work, name)).read_bytes()
            ).hexdigest()
    for name in ("chain.json", "completion-clock.json"):
        files[name] = s.dg(_read(work, name))
    return s.dg(files)


def _mechanism(folder, chain):
    assessment = chain["evaluation"]
    receipts = archives.EvaluationReceiptArchiveV1(folder / "gvef/evidence")
    system = receipts.get_v1("system", assessment["receipt_id"])
    schema = evaluation.binding
    values = system["plan"]
    plan = schema.EvaluationPlanV1(
        **dict(
            values,
            affected_consumer_edges=tuple(values["affected_consumer_edges"]),
            required=tuple(schema.DomainRequirementV1(**r) for r in values["required"]),
            not_required=tuple(schema.DomainExclusionV1(**r) for r in values["not_required"]),
        )
    )
    proof = evaluation.reproduce(
        receipts, plan, assessment["receipt_id"], plan_pin=system["plan_id"]
    )
    domains = proof["body"]["domains"]
    _check(
        set(domains) == {"self_learning"}
        and domains["self_learning"]["receipt"] == assessment["domain_receipt_id"]
        and proof["body"]["economics"]["status"] == assessment["economic_status"],
        "RESEARCH_GVEF",
    )
    return proof


def _replay(work, run, design, packet, row):
    """Cold read from admissions, pages, all native packets and the original evaluation plan."""
    key = packet["learning_evidence"]["content_hash"]
    slot = packet["binding"]["slot"]
    session = h._safe(intake._research_paths()[0], "receiver/" + run.session(slot))
    (item,) = row.get("episodes", [row])
    with original._original_chain(run, session, slot, row, item, work.parent) as chain:
        return _corpus(work, run, design, packet, chain, key)


def _corpus(work, run, design, packet, chain, key):
    _check(
        chain == _read(work, "chain.json") and chain["source"]["admission"] == s.dg(packet),
        "RESEARCH_CHAIN",
    )
    folder = h._safe(work, f"offline-ddo-research/{key}")
    bound = _read(folder, "request.json")
    venue = research._venue(intake._research_paths()[0], run, packet["binding"]["native"])
    bars, market = research._dataset(work, venue, run, archived_only=True)
    config = json.loads(s.CONFIG.read_bytes())
    hashes = research.scheduled.native_research_input_hashes_v1(bars, config["engine"])
    job = _read(work, f"jobs/{key}.json")
    done = _read(work, f"completed/{key}.json")
    _check(
        s.family.binding(work, packet, run, config, market, bars) == design["sha256"]
        and all(bound["request"][k] == v for k, v in hashes.items())
        and bound["request"]["bars_known_at"] == market["known"]
        and bound["learning_evidence"] == packet["learning_evidence"]
        and job["input_digest"] == done["input_digest"]
        and done["completed_utc"] == _read(work, "completion-clock.json")["end"],
        "RESEARCH_CORPUS",
    )
    archive = archives.NativeResearchExecutionArchiveV1(folder / "native-archive")
    packets = [archive._read_packet(i) for i in done["artifacts"]]
    s.family.verify(packets, job, done)
    funding = s.family.replay(work, packets, bars, config, design["sha256"])
    return chain, bound, dict(market=s.dg(market), hashes=dict(hashes), funding=funding)


def _search(bound, terms):
    identity = decode_request_value_v1(bound["identity"], ())
    request = research.cycle.OfflineDdoResearchRequestV1(**bound["request"])
    _, _, base = research.cycle._searches(
        request, identity, suite.canonical_robustness_policy_v1(), identity.strategy_params
    )
    grid = research.cycle._space(
        request.search_space_id,
        dict(
            request.next_axes, fast_window=[*request.next_axes["fast_window"], terms["extra_fast"]]
        ),
    )
    return replace(base, search_space=grid, created_at=terms["search_at"])


def _parent(back, bound, d):
    facts = back["realization"]["body"]
    evidence = back["proof"]["evidence"]["body"]
    bundle = evidence["bundle"]["body"]
    variant = replace(
        decode_request_value_v1(bound["identity"], ()),
        strategy_params=facts["decision"]["parameters"],
    )
    return dict(
        result=back["realization"]["sha256"],
        primary=facts["experiment"],
        native=d["native"],
        **({"xperp": d["xperp"]} if "xperp" in d else {}),
        roles=[v["body"] for v in bundle["views"]],
        case=bundle["shared"]["sha256"],
        previous_end=context._iso(d["end_ns"]),
        variant=asdict(variant),
        blockers=facts["decision"]["reasons"],
    )


def _approval(back, design, study, chain, bound, terms, at):
    facts = back["realization"]["body"]
    d = design["body"]
    instruction = dict(
        chain=facts["chain"],
        experiment_id=facts["experiment"],
        first_close=terms["first_close"],
        tolerance=terms["tolerance"],
    )
    preflight = s.sealed(
        dict(
            schema="stunde_null_candidate.v2",
            realization=back["realization"]["sha256"],
            instruction=s.dg(instruction),
            question=back["question"],
            answers=back["answers"]["sha256"],
            study=study["sha256"],
            criteria=facts["criteria"],
            frozen_ns=d["frozen_ns"],
            development_ns=d["development_ns"],
            reviewed_ns=at,
            receipt=chain["evaluation"]["receipt_id"],
            status="PASS",
            authority="NONE",
        )
    )
    search = _search(bound, terms)
    parent = h.schedule_parent(
        dict(preflight_pin=preflight["sha256"], design_pin=design["sha256"]), back["proof"]
    )
    mandate = h.mandate(
        source="SCHEDULED_COPY",
        parent=parent,
        first_close=terms["first_close"],
        second_close=terms["second_close"],
        tolerance=terms["tolerance"],
        search=search,
        slot=d["slot"],
        roles_pin=back["proof"]["bundle_pin"],
    )
    return dict(
        study=study,
        preflight=preflight,
        preflight_pin=preflight["sha256"],
        mandate=mandate,
        mandate_pin=mandate["sha256"],
        search=search,
    )


@dataclass(frozen=True)
class _Judge:
    review: closure._Review
    appointment: dict
    signal: dict
    cohort: dict
    readers: cycle.Readers
    receipt: dict
    policy: str
    terms: dict
    context_source: Callable
    windows: bool = False

    def _guard(self):
        r = self.review
        r.guard()
        _check(
            s.dg(_read(r.owner.root, "research-policy.json")) == self.policy
            and _read(r.vault, "closed.json")
            == dict(witness=self.receipt["witness"], complete=self.receipt["complete"])
            and s.dg(_read(r.vault, "answers.json")) == self.receipt["witness"],
            "RESEARCH_CUSTODY",
        )
        roles.confirm(self.cohort, s._receiver(intake), r.batch.run, cycle._receipt)

    def _save(self, name, body):
        self._guard()
        return roles._save(self.review.vault, name, body, self.readers.veto)

    def _study(self, back, bound, request, folder):
        r = self.review
        parent = _parent(back, bound, self.appointment["design"]["body"])
        pin = s.dg(request)
        locked = h._safe(r.vault, "context.json")
        local = h._safe(folder, "context-pin.json")
        _check(not local.exists() or locked.exists(), "RESEARCH_LOCK_LOST")
        if locked.exists():
            lock = _read(r.vault, locked.name)
            lease = s.read(lock, lock["sha256"])
            design = s.sealed(lease["design"])
            _check(
                lease["issued"] <= roles._clock()
                and lock == context._freeze(parent, design, design["sha256"], lease["issued"]),
                "RESEARCH_CONTEXT",
            )
        else:
            _check(not h._safe(r.vault, "study.json").exists(), "RESEARCH_LOCK_LOST")
            incoming = self.context_source(pin, "design", deepcopy(parent))
            self._guard()
            if incoming is None:
                return None
            design, trusted = incoming
            lock = context._freeze(parent, design, trusted, roles._clock())
            _check(
                context._at(lock["body"]["design"]["end"]) + s.MIN
                < context._at(self.terms["first_close"]) - s.MIN,
                "RESEARCH_CONTEXT_OVERLAP",
            )
            self._save(locked.name, lock)
        roles._save(
            folder,
            local.name,
            dict(lock=lock["sha256"], request=pin, authority="NONE"),
            self.readers.veto,
        )
        result = self.context_source(pin, "observation", deepcopy(lock))
        self._guard()
        path = h._safe(r.vault, "study.json")
        if result is None:
            _check(not path.exists(), "RESEARCH_OBSERVATION_LOST")
            return None
        observation, trusted, bars, cfg = result
        at = _read(r.vault, path.name)["body"]["cutoff"] if path.exists() else h._z(h._now())
        _check(context._at(at) <= roles._clock(), "RESEARCH_CUTOFF")
        study = context.evaluate(
            lock,
            observation,
            lock_pin=lock["sha256"],
            observation_pin=trusted,
            bars=bars,
            cfg=cfg,
            cutoff=at,
        )
        self._save(path.name, study)
        return study

    def __call__(self, back):
        self._guard()
        r = self.review
        run = r.batch.run
        design = self.appointment["design"]
        d = design["body"]
        row = self.cohort["row"]
        work = h._safe(
            r.batch.receiver.learning,
            f"{run.session(d['slot'])}/{self.receipt['selected']}/research",
        )
        packet = _read(work.parent, "admitted.json")
        mark = _read(work, "s4-schedule/review-input.json")
        cutoff = mark["as_of"]
        proof = cycle._proof(
            self.signal["proof"],
            self.cohort["receipts"],
            self.cohort["bundle"],
            self.cohort["bundle"]["sha256"],
            cutoff,
            self.cohort,
        )
        args = dict(design=design, design_pin=design["sha256"], proof=proof, veto=self.readers.veto)
        frozen = _archive(work)
        with s._case(row, **args):
            chain, bound, replay = _replay(work, run, design, packet, row)
        replay["mechanism"] = _mechanism(
            h._safe(work, "offline-ddo-research/" + chain["learning_digest"]), chain
        )
        expected = s.readback(row, **args)
        _check(
            s.dg(expected) == s.dg(back)
            and len(back["proof"]["evidence"]["body"]["answers"]["body"]["answers"]) == 10
            and back["proof"]["evidence"]["body"]["role_returns"] == self.cohort["complete"]
            and _read(work, "s4-schedule/design.json") == design,
            "RESEARCH_REVIEW",
        )
        facts = back["realization"]["body"]
        evaluation_time = roles._ns(_read(work, "completion-clock.json")["end"])
        _check(evaluation_time <= cutoff * cycle.NS <= roles._clock(), "RESEARCH_CLOCK")
        decision = facts["decision"]
        request = dict(
            policy=self.policy,
            term=self.appointment["term"],
            request=r.key,
            run=run.identity(),
            attempt=run.attempt,
            complete=self.receipt["complete"],
            witness=self.receipt["witness"],
            review=mark,
            decision=decision,
            replay=replay,
            archive=frozen,
            authority="NONE",
        )
        folder = h._safe(work, "s4-schedule")
        saved = h._safe(r.vault, "verdict.json")
        local = h._safe(folder, "reviewed.json")
        _check(not local.exists() or saved.exists(), "RESEARCH_VERDICT_LOST")
        _check(
            not saved.exists() or h._safe(r.vault, "research.json").exists(), "RESEARCH_PROOF_LOST"
        )
        if saved.exists() and _read(r.vault, saved.name)["approval"] is not None:
            _check(
                h._safe(r.vault, "study.json").is_file()
                and h._safe(folder, "context-pin.json").is_file(),
                "RESEARCH_STUDY_LOST",
            )
        self._save("research.json", request)
        registered = False
        status = "HOLD_RESEARCH"
        approval = None
        reason = decision["next_question"]
        funding = replay["funding"][facts["experiment"]]
        if funding != "MEASURED":
            _check(
                funding
                in (
                    "NO_EVENT",
                    "NO_EXPOSURE",
                    "UNCONFIRMED",
                    "CALENDAR_UNVERIFIED",
                    "CALENDAR_MISMATCH",
                ),
                "FUNDING_STATUS",
            )
            reason = "FUNDING_" + funding
        elif decision["status"] == s.master.candidate.decisions.AWAITING:
            limit = context._at(self.terms["first_close"]) - s.MIN
            if (not saved.exists() and roles._clock() >= limit) or (
                saved.exists() and _read(r.vault, saved.name)["reviewed_ns"] >= limit
            ):
                status, reason = "EXPIRED", "FIRST_OPENING"
            else:
                study = self._study(back, bound, request, folder)
                if study is None:
                    _check(not saved.exists(), "RESEARCH_STUDY_LOST")
                    return None
                if (
                    study["body"]["regime"]["status"] != "OFFLINE_REVIEW"
                    or study["body"]["portfolio"]["status"] != "DIAGNOSTIC_ONLY"
                ):
                    reason = "INCOMPLETE_CONTEXT"
                else:
                    at = (
                        _read(r.vault, saved.name)["reviewed_ns"]
                        if saved.exists()
                        else roles._clock()
                    )
                    approval = _approval(back, design, study, chain, bound, self.terms, at)
                    ticket = cycle._ticket(design, design["sha256"], back, approval, self.readers)
                    reg = ticket["registration"]
                    h._contract(
                        ticket["handoff"],
                        "SCHEDULED_COPY",
                        h.schedule_parent(reg, back["proof"]),
                        360,
                    )
                    base = h._safe(work, "candidate-shadow")
                    prefix = []
                    if self.windows and h._safe(base, "plan.json").exists():
                        _check(
                            saved.exists()
                            and local.exists()
                            and _read(work, "stunde-null-handoff/mandate.json")
                            == approval["mandate"],
                            "RESEARCH_UNOWNED_PLAN",
                        )
                        plan = _read(base, "plan.json")
                        reg = dict(reg, prior_plan=s.dg(plan))
                        prefix, _ = h.shadow.minute_prefix(base, plan, h._now())
                        registered = True
                    check = s.master.next_window(
                        work, packet, chain, reg, **back["proof"], prefix=prefix
                    )
                    duty = check["body"]["duty"]["status"]
                    _check(
                        duty == "REGISTERED"
                        if registered
                        else duty in ("MISSING_FIRST_RECEIPT", "EXPIRED"),
                        "RESEARCH_REGISTERED",
                    )
                    status, reason = "REVIEWED_CANDIDATE", "PENDING_REGISTRATION"
        now = roles._clock()
        reviewed = (
            _read(r.vault, saved.name)["reviewed_ns"]
            if saved.exists()
            else now
            if approval is None
            else at
        )
        _check(cutoff * cycle.NS <= reviewed <= now, "RESEARCH_TIME")
        record = dict(
            request=s.dg(request),
            reviewed_ns=reviewed,
            status=status,
            reason=reason,
            approval=None
            if approval is None
            else dict(approval, search=h.answers.plain(approval["search"])),
            authority="NONE",
        )
        self._guard()
        _check(s.dg(r.originals()) == self.receipt["witness"], "RESEARCH_ROLES_CHANGED")
        _check(
            _archive(work) == frozen
            and _read(work.parent, "admitted.json") == packet
            and _read(r.vault, "research.json") == request,
            "RESEARCH_DRIFT",
        )
        if approval is not None:
            _check(
                _read(r.vault, "study.json") == approval["study"]
                and _read(r.vault, "context.json")["sha256"] == approval["study"]["body"]["lock"],
                "RESEARCH_STUDY",
            )
        key = self._save(saved.name, record)
        roles._save(
            folder,
            local.name,
            dict(verdict=key, request=s.dg(request), authority="NONE"),
            self.readers.veto,
        )
        self._guard()
        _check(
            _read(r.vault, saved.name) == record and _read(folder, local.name)["verdict"] == key,
            "RESEARCH_VERDICT_CHANGED",
        )
        if (
            status == "REVIEWED_CANDIDATE"
            and not registered
            and roles._clock() >= context._at(self.terms["first_close"]) - s.MIN
        ):
            status, reason = "EXPIRED", "FIRST_OPENING"
        return cycle._result(
            status,
            reason=reason,
            **({"approval": approval} if self.windows and status == "REVIEWED_CANDIDATE" else {}),
            verdict=key,
            complete=self.receipt["complete"],
            realization=mark["realization"],
            question=mark["question"],
            experiment=facts["experiment"],
            slot=d["slot"],
        )


@dataclass(frozen=True)
class RoleResearch(closure.RoleClosure):
    """Explicit local calls only. A source supplies 08c inputs, never a PASS or a replacement."""

    policy_pin: str
    context_source: Callable
    _finished = (*s.STOPPED_RESEARCH, "HOLD_RESEARCH", "REVIEWED_CANDIDATE", "EXPIRED")

    def poll(self, series, *, trusted, copy_pin):
        owner = self.handoff.read_pin
        _check(
            type(owner) is closure.execution.custody.PublicCustody
            and callable(self.context_source),
            "RESEARCH_OWNER",
        )
        policy = _read(owner.root, "research-policy.json")
        _check(
            s.dg(policy) == self.policy_pin
            and policy == _policy(owner, policy["windows"], policy["issued"])
            and _read(owner.root, "policy.json")["series"] == series,
            "RESEARCH_POLICY",
        )
        state = super().poll(series, trusted=trusted, copy_pin=copy_pin)
        return dict(state, status="ROLE_RESEARCH")

    def _after_close(self, review, appointment, signal, cohort, readers, receipt):
        owner = review.owner
        policy = _read(owner.root, "research-policy.json")
        d = appointment["design"]["body"]
        terms = policy["windows"][str(d["open_ns"])]
        judge = _Judge(
            review,
            appointment,
            signal,
            cohort,
            readers,
            receipt,
            self.policy_pin,
            terms,
            self.context_source,
        )
        judge._guard()
        work = h._safe(
            review.batch.receiver.learning,
            f"{review.batch.run.session(d['slot'])}/{receipt['selected']}/research",
        )
        evidence = h._safe(review.vault, "research.json")
        _check(
            evidence.exists()
            or not any(
                h._safe(review.vault, name).exists()
                for name in ("context.json", "study.json", "verdict.json")
            ),
            "RESEARCH_PROOF_LOST",
        )
        if evidence.exists():
            _check(
                _read(review.vault, "research.json")["archive"] == _archive(work), "RESEARCH_DRIFT"
            )
        history = s.evaluation.core._day_history.get()
        if history is not None:
            history.returned(review.batch.receiver.learning, review.batch.run, review.root, receipt)
            history.research_inputs(d)
            history.require_obstruction(work, appointment)
        deadline = context._at(terms["first_close"]) - s.MIN
        token = s.family._deadline.set(deadline)
        try:
            state = self._progress(judge, work)
        finally:
            s.family._deadline.reset(token)
        if "obstruction" in state:
            judge._guard()
            item = s.read_obstruction(work, appointment["design"], appointment["design_pin"])
            _check(
                state["obstruction"] == s.dg(item)
                and item["deadline_ns"] == deadline
                and not evidence.exists(),
                "RESEARCH_OBSTRUCTION",
            )
            if item["known_ns"] > h._now().value:
                return dict(state, status="WAIT_READBACK", wake_ns=item["known_ns"])
            if history is not None:
                history.obstructed(work, item, receipt)
            return state
        if history is not None and evidence.exists():
            history.researched(work, _read(review.vault, "research.json"), state)
        if state["status"] == "WAIT_READBACK":
            return dict(
                state,
                reason="RESEARCH_COMPLETION_CLOCK",
                deadline_ns=deadline,
                wake=h._z(h._utc(context._iso(state["end_ns"])).ceil("s")),
            )
        return state

    def _progress(self, judge, work):
        appointment = judge.appointment
        readers = replace(judge.readers, review=judge)
        return cycle._step(
            appointment["design"],
            appointment["design_pin"],
            judge.signal,
            readers,
            closed=judge.cohort,
        )
