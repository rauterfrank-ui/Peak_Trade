"""One fixed instrument across the private daily copies of an offline programme."""

from contextlib import contextmanager
import json
from pathlib import Path

from scripts.ops import offline_schedule_signal_v1 as signals
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_dual_a_v1 as dual
from src.learning import stunde_null_optimization_v1 as direct

core, follow = attribution.core, attribution.follow
dg, read = core.digest_v1, core.read_v1
SLOTS = (1, 2, 4, 5)


def check(ok, reason):
    if not ok:
        raise ValueError("S4_HISTORY_" + reason)


def _store(day):
    return signals._layout(Path(day["root"]) / "copy")[1]


def _clock():
    return signals.h._now().value


def _file(root, name):
    return read(attribution._file(root, name))


def _readers(samples):
    # Both estimates are fixed before launch. The new label cannot change either.
    return dict(full=follow._fit(samples), without_last=follow._fit(samples[:-1]))


def _compare(reader, sample):
    key = dg(sample["context"]) if sample["context"] else None
    outcome = sample["value"]
    result = {}
    for arm, model in reader.items():
        cell = model["by_context"].get(key)
        p = cell["probability"] if cell else None
        loss = None if p is None or outcome is None else (outcome - p) ** 2
        result[arm] = dict(probability=p, brier=loss, model=dg(model))
    a, b = (result[k]["brier"] for k in ("full", "without_last"))
    return dict(result, improvement=None if a is None or b is None else b - a)


def _reference(ref, rows):
    """Use the last development context for BOTH forecasts, never the holdout context."""
    last = rows[-1]
    scope = last["scope"]
    check(
        len(rows) >= 2 and scope["slot"] == ref and all(r["scope"] == scope for r in rows),
        "REFERENCE",
    )
    context = last["context"]
    arms = {}
    reader = _readers(rows)
    for name, key in (("without", "without_last"), ("restored", "full")):
        model = reader[key]
        arms[name] = dict(
            model=dg(model),
            n=model["n"],
            probability=attribution._forecast(dict(model=model), context),
        )
    return dict(
        reference=ref,
        scope=scope,
        context=dg(context),
        lineage=[
            dict(
                case=r["case"],
                decision=r["decision"],
                source=r["source"],
                learning_digest=r["learning_digest"],
                sample=dg(r),
                included=r["value"] is not None and r["context"] is not None,
            )
            for r in rows
        ],
        **arms,
    )


def _holdouts(order, roles):
    results = {}
    for slot, ref in dual.PAIRS.items():
        target = roles[str(slot)]["sample"]
        plan = order["plans"][str(ref)] if order else None
        if plan is None:
            score = dict(status="NO_FROZEN_PLAN")
        else:
            check(
                plan["reference"] == ref
                and dg(dict(plan["scope"], slot=slot)) == dg(target["scope"]),
                "HOLDOUT_SCOPE",
            )
            for row in plan["lineage"]:
                check(
                    row["case"].split("/")[0] != target["case"].split("/")[0]
                    and all(row[k] != target[k] for k in ("decision", "source", "learning_digest")),
                    "HOLDOUT_OVERLAP",
                )
            score = dual.paired_score(plan, dg(target["context"]), target["value"])
        results[str(slot)] = dual._receipt(
            "HOLDOUT",
            receiver=f"CHECK_{ref}_ON_{slot}",
            reference=ref,
            slot=slot,
            plan=dg(plan) if plan else None,
            reservation=dg(order) if order else None,
            case=target["case"],
            decision=target["decision"],
            learning=target["learning_digest"],
            known_at=target["known_at"],
            scope=target["scope"],
            unit="BRIER",
            **score,
        )
    return results


def _repeat(previous, result):
    """Report a later paired difference only for the same research question."""
    fields = ("unit", "slot", "reference", "proposed", "costs")
    for item in reversed(previous):
        if all(item[k] == result[k] for k in fields):
            check(
                item["measurement"] != result["measurement"]
                and core._utc(item["known"]) < core._utc(result["known"]),
                "DUPLICATE",
            )
            return dict(
                previous=item["source"],
                earlier_difference=item["difference"],
                later_difference=result["difference"],
                change=result["difference"] - item["difference"],
                authority="NONE",
            )
    return None


def _summary(measured, slot):
    check(
        measured["authority"] == "NONE" and measured["productive_apply_authorized"] is False,
        "AUTHORITY",
    )
    check(
        measured["reference"]["costs"] == measured["proposed"]["costs"]
        and measured["difference"]
        == measured["proposed"]["observed"] - measured["reference"]["observed"]
        and measured["economic_acceptance"] is False,
        "PAIR",
    )
    return dict(
        slot=slot,
        costs=measured["reference"]["costs"],
        unit=measured["unit"],
        reference=measured["reference"]["parameters"],
        proposed=measured["proposed"]["parameters"],
        difference=measured["difference"],
        known=measured["known"],
        measurement=dg(measured),
    )


def _effect(day, row, parent, issued, confirmed):
    """Report a numerical change separately from the sign of its later score."""
    sample = row["sample"]
    result = row["evaluation"]
    full, omitted = (result[k]["probability"] for k in ("full", "without_last"))
    if sample["value"] is None:
        status = "NO_TARGET"
    elif not parent or result["improvement"] is None:
        status = "NO_PAIRED_FORECAST"
    elif full == omitted:
        status = "UNCHANGED"
    else:
        check(parent["contributes"], "ATTRIBUTION")
        status = "CHANGED"
    return dict(
        day=day,
        parent=parent,
        forecast_ns=issued,
        case=sample["case"],
        decision=sample["decision"],
        decision_at=sample["decision_at"],
        known_at=sample["known_at"],
        confirmed_ns=confirmed,
        label=sample["value"],
        context=dg(sample["context"]) if sample["context"] else None,
        evaluation=result,
        model_after=dg(row["model_after"]),
        status=status,
    )


def _searches(review, result, bindings):
    """Distinguish a routed suggestion from priority, selection and measurement."""
    followup = result.get("follow_up") or {}
    steps = [
        (
            "FIRST",
            result["first_search"],
            result.get("campaign_meta_feedback"),
            result["first_artifact_id"],
        ),
        (
            "NEXT",
            result.get("next_search"),
            result.get("meta_feedback"),
            result.get("next_artifact_id"),
        ),
        (
            "FOLLOW_UP",
            followup.get("search"),
            followup.get("meta_feedback"),
            followup.get("artifact_id"),
        ),
    ]
    rows = {r["stage"]: r for r in review["searches"]}
    check(
        len(rows) == len(review["searches"])
        and set(rows) == {k for k, s, _, _ in steps if s is not None},
        "STAGES",
    )
    consumed = []
    output = {}
    for stage, search, feedback, artifact in steps:
        if search is None:
            check(not feedback and artifact is None, "UNBOUND_SEARCH")
            continue
        row = rows[stage]
        actual, control = row["actual"], row["without_meta"]
        check(
            actual == follow._proposal(search)
            and row["measured_artifact"] == artifact
            and bool(actual) == bool(artifact),
            "CHOICE",
        )
        if not feedback:
            check(
                row["meta_id"] is None
                and not row["proposals"]
                and actual == control
                and row["selection_changed_by_meta"] is None,
                "NO_META",
            )
            output[stage] = dict(status="NO_META", actual=actual, artifact=artifact)
            continue
        binding = feedback["meta_input_binding"]
        meta = binding["meta_learning_record"]
        identity = meta["meta_learning_identity"]
        proposals = [p["proposal_id"] for p in meta["research_proposals"]]
        sources = [r["experiment_id"] for r in binding["source_bindings"]]
        consumed.append(
            dict(
                meta_learning_identity=identity,
                experiment_ids=sources,
                research_proposal_ids=proposals,
            )
        )
        changed = (actual or {}).get("experiment_id") != (control or {}).get("experiment_id")
        check(
            feedback["next_search_record"] == search
            and feedback["productive_apply_authorized"] is False
            and feedback["experiment_execution_performed"] is False
            and row["meta_id"] == identity
            and row["proposals"] == proposals
            and search["input_lineage"]["meta_learning_identity"]
            == (identity if proposals else None)
            and row["selection_changed_by_meta"] is changed
            and (proposals or actual == control),
            "CONSUMPTION",
        )
        # A priority comparison is meaningful only for the same proposed experiment.
        output[stage] = dict(
            status="WITH_PROPOSALS" if proposals else "NO_PROPOSAL",
            sources=sources,
            meta=identity,
            proposals=proposals,
            actual=actual,
            without_meta=control,
            selection_changed=changed,
            artifact=artifact,
            priority_changed=actual["priority"] != control["priority"]
            if actual and not changed
            else None,
        )
    check(consumed == bindings, "BINDINGS")
    return output


def _campaign(work, key, proof):
    """Use only the original research archive and the producer's pinned campaign."""
    from scripts.ops.offline_schedule_research_v1 import _mechanism

    chain = _file(work, "chain.json")
    job = _file(work, f"jobs/{key}.json")
    completed = _file(work, f"completed/{key}.json")
    folder = core._safe(work, "offline-ddo-research/" + key)
    bound, result = (_file(folder, k + ".json") for k in ("request", "result"))
    review = chain["optimization_review"]
    check(
        key
        == chain["learning_digest"]
        == result["learning_evidence_digest"]
        == completed["learning_digest"]
        == review["learning_digest"]
        and result["request_digest"] == dg(bound)
        and completed["result_digest"] == dg(result)
        and chain["evaluation"] == result["evaluation"]
        and chain["prior_campaign"] == job["history"]
        and chain["source"] == job["source"] == completed["source"]
        and chain["source"]["admission"] == dg(_file(work.parent, "admitted.json"))
        and dg(proof)
        == dg(job["forward_test"])
        == dg(chain["forward_test"])
        == dg(completed["forward_test"])
        and review["authority"]
        == chain["authority"]
        == job["authority"]
        == bound["authority"]
        == result["authority"]
        == "NONE"
        and review["scope"] == "OFFLINE_SELECTION_ONLY"
        and review["improvement_proven"]
        is review["productive_apply_authorized"]
        is chain["productive_apply_authorized"]
        is chain["economic_acceptance_inferred"]
        is False,
        "CAMPAIGN",
    )
    units = follow.check_campaign(work, job, bound, result)
    evidence = _mechanism(folder, chain)
    return dict(
        chain=dg(chain),
        market_start=job["market_start"],
        weighted=[link["case"] for link in job["history"]],
        overlap_questions=[
            q["case"] for link in job["history"] for q in link.get("overlap_questions", ())
        ],
        units=len(units),
        gap_ids=job["gap_returns"],
        late_failure_ids=sorted({f["failure_record_id"] for u in units for f in u.late_failures}),
        searches=_searches(review, result, chain["meta_bindings"]),
        gvef=dict(proof=dg(evidence), evaluation=chain["evaluation"]),
        economic_acceptance_inferred=False,
        productive_apply_authorized=False,
        authority="NONE",
    )


def _case(store, relative):
    return core._safe(store, relative)


class Day:
    """Only indexed, confirmed parents. No cross-copy writes or clock extension."""

    def __init__(self, owner, plan, day, guard):
        self.owner, self.day, self.guard = owner, day, guard
        self.programme = plan
        self.store = _store(day)
        self.key = str(day["open_ns"])
        self.earlier = {
            str(p["open_ns"]): p
            for e in plan["days"]
            if (p := e["preview"]["body"])["open_ns"] < day["open_ns"]
        }
        self.roots = {}

    def _save(self, suffix, value):
        key = self.key + "/" + suffix
        old = self.owner._get(key)
        if old is None:
            self.guard()
            self.owner._put(key, value, self.guard)
        else:
            check(old == value, "RETRY")
        return value

    def _load(self, day, kind):
        key = day + "/" + kind
        row = self.owner._get(key)
        if row is None:
            return None
        stamp = _file(self.owner.vault, key + ".json")
        check(stamp["value"] == row and self.owner.keeper.lookup(key) == dg(stamp), "PIN")
        return dict(at_ns=stamp["at_ns"], digest=dg(row))

    def _cut(self):
        cut = self.owner._get(self.key + "/forecast")
        check(cut and cut["authority"] == "NONE", "UNBOUND")
        return cut

    def _prior(self, cut, kind):
        for day in sorted(cut["previous"], key=int):
            refs = cut["previous"][day]
            if kind not in refs:
                continue
            ref = refs[kind]
            check(
                day in self.earlier
                and self._load(day, kind) == ref
                and ref["at_ns"] < cut["at_ns"],
                "PREVIOUS",
            )
            item = self.owner._get(day + "/" + kind)
            check(item["origin"] == cut["origin"] and item["authority"] == "NONE", "ORIGIN")
            yield day, item, ref["at_ns"]

    def _samples(self, cut):
        samples = {str(k): [] for k in SLOTS}
        for day, old, at in self._prior(cut, "outcomes"):
            store = _store(self.earlier[day])
            for role, rows in samples.items():
                entry = old["roles"][role]
                sample = entry["sample"]
                path = _case(store, sample["case"])
                check(
                    attribution.archive_pin(path, path / "research", admission_only=True)
                    == entry["archive"]
                    and core._utc(sample["known_at"]).value <= at
                    and sample["scope"]["slot"] == int(role),
                    "ANCESTOR",
                )
                rows.append(sample)
        return samples

    def _plan(self, term, origin, previous, issued, *, verified=None):
        cut = dict(origin=dg(origin), previous=previous, at_ns=issued)
        check(
            term["open_ns"] == self.day["open_ns"]
            and term["due"] * signals.cycle.NS == self.day["due_ns"]
            and term["booked_ns"] <= issued < self.day["due_ns"]
            and term["revision"] == origin["scope"]["revision"] == self.day["revision"]
            and all(term[k] == origin["scope"][k] for k in ("native", "instrument")),
            "TERM",
        )
        # On cold replay the earlier admissions were already checked in this pass.
        # Only the two reference roles enter the comparison, never the holdout samples.
        history = []
        for day in sorted(previous, key=int):
            ref = previous[day]["outcomes"]
            check(day in self.earlier and ref["at_ns"] < issued, "PLAN_PARENT")
            if verified is not None:
                check(day in verified and verified[day][0] == ref, "PLAN_PARENT")
                history.append(verified[day][1])
                continue
            check(self._load(day, "outcomes") == ref, "PLAN_PARENT")
            outcome = self.owner._get(day + "/outcomes")
            forecast = self.owner._get(day + "/forecast")
            check(
                outcome["origin"] == cut["origin"]
                and outcome["forecast"] == dg(forecast)
                and outcome["authority"] == "NONE",
                "PLAN_ORIGIN",
            )
            store = _store(self.earlier[day])
            for role in ("1", "2"):
                entry = outcome["roles"][role]
                sample = entry["sample"]
                case = _case(store, sample["case"])
                check(
                    dg(attribution.admitted_sample(case, trusted=entry["archive"])) == dg(sample)
                    and core._utc(sample["known_at"]).value <= ref["at_ns"]
                    and _file(case, "admitted.json")["binding"]["run"] == forecast["run"],
                    "REFERENCE_ORIGINAL",
                )
            history.append(outcome["roles"])
        check(len(history) >= 2, "PLAN_HISTORY")
        plans = {}
        for ref in dual.PAIRS.values():
            role = str(ref)
            plan = _reference(ref, [item[role]["sample"] for item in history])
            check(all(plan["scope"][k] == term[k] for k in ("native", "instrument")), "REFERENCE")
            check(
                dg(history[-1][role]["model_after"]) == plan["restored"]["model"]
                and dg(history[-2][role]["model_after"]) == plan["without"]["model"],
                "REFERENCE_MODEL",
            )
            plans[role] = plan
        return dict(cut, term=term, plans=plans, **dual.LIMITS)

    def reserve(self, receiver, booking):
        """Called by the existing booked-day poll, under the programme capacity lease."""
        now = _clock()
        if len(self.earlier) < 2 or now >= self.day["due_ns"]:
            return
        self.guard()
        check(receiver == self._receiver(self.day), "RECEIVER")
        saved = self.owner._get(self.key + "/holdout-plan")
        confirmed = self.owner._get(self.key + "/holdout-confirmed")
        if confirmed is not None:
            check(
                saved
                and confirmed == dict(plan=dg(saved), authority="NONE")
                and all(saved["term"][k] == v for k, v in booking["pins"].items()),
                "CONFIRMATION",
            )
            return
        if saved is not None:
            # Interrupted after independent storage. Only finish that exact order, on time.
            check(
                all(saved["term"][k] == v for k, v in booking["pins"].items())
                and dual.scheduled_term(
                    receiver, saved["term"]["term"], saved["term"]["calendar_pin"]
                )
                == saved["term"],
                "BOOKING",
            )
            return self._confirm_order(receiver, saved)
        previous = {}
        for day in self.earlier:
            ref = self._load(day, "outcomes")
            if ref is not None:
                if ref["at_ns"] >= now:
                    return
                previous[day] = dict(outcomes=ref)
            elif self.owner._get(day + "/end") is None:
                return
        if len(previous) < 2:
            return
        pins = booking["pins"]
        term = dual.scheduled_term(receiver, pins["term"], pins["calendar_pin"])
        check(
            all(term[k] == v for k, v in pins.items())
            and term["booked_ns"] == booking["booked_ns"],
            "BOOKING",
        )
        order = self._plan(term, self.owner._get("learning-origin"), previous, now)
        self.guard()
        check(_clock() < self.day["due_ns"], "LATE_PLAN")
        dual.unclaimed_term(receiver, term)
        self._save("holdout-plan", order)
        self._confirm_order(receiver, order)

    def _confirm_order(self, receiver, order):
        # Only the independently acknowledged plan is eligible. No late completion on retry.
        self.guard()
        dual.unclaimed_term(receiver, order["term"])
        check(_clock() < self.day["due_ns"], "LATE_CONFIRMATION")
        self._save("holdout-confirmed", dict(plan=dg(order), authority="NONE"))

    @staticmethod
    def _receiver(day):
        return signals._layout(Path(day["root"]) / "copy")[0]

    def _binding(self, run, cutoff):
        order = self.owner._get(self.key + "/holdout-plan")
        confirmed = self.owner._get(self.key + "/holdout-confirmed")
        if order is None:
            check(confirmed is None, "PLAN_LOST")
            return None, None
        pin = self._load(self.key, "holdout-plan")
        stamp = self._load(self.key, "holdout-confirmed")
        check(
            confirmed == dict(plan=pin["digest"], authority="NONE")
            and order["at_ns"] <= pin["at_ns"] <= stamp["at_ns"] < self.day["due_ns"],
            "CONFIRMATION",
        )
        receipt = dual.delivered_term(self._receiver(self.day), order["term"], run, cutoff)
        return order, dict(plan=pin, confirmed=stamp, receipt=receipt, attempt=run.attempt)

    def _holds(self, cut, *, verified=None):
        """Only completed research holds visible before this forecast, never a later answer."""
        held = []
        for day, refs in cut["previous"].items():
            if "held" not in refs:
                continue
            end = self.owner._get(day + "/end")
            check(
                day in self.earlier
                and self._load(day, "end") == refs["held"]
                and end["status"] == "HOLD_RESEARCH"
                and "comparison" not in refs
                and "obstruction" not in refs
                and self._load(day, "research") == refs["research"]
                and refs["research"]["at_ns"] <= refs["held"]["at_ns"] < cut["at_ns"],
                "HOLD_TIME",
            )
            [entry] = [
                e for e in self.programme["days"] if e["preview"]["body"]["open_ns"] == int(day)
            ]
            # Reuse only within this single cold read of overlapping forecast prefixes.
            if verified is None or day not in verified:
                row, request = self.owner._final(entry, end)
                if verified is not None:
                    verified[day] = (row, request)
            else:
                row, request = verified[day]
            source = self.owner._get(day + "/research")
            origin = self.owner._get("learning-origin")
            check(
                request
                and source["archive"] == request["archive"]
                and dg(origin) == source["origin"] == cut["origin"]
                and all(row[k] == origin["scope"][k] for k in ("native", "instrument")),
                "HOLD_ORIGIN",
            )
            held.append(
                dict(
                    day=day,
                    slot=row["slot"],
                    pin=refs["held"]["digest"],
                    reason=end["reason"],
                    source="research",
                    verdict=row["verdict"],
                    request=dg(request),
                    decision=request["decision"],
                    funding=request["replay"]["funding"],
                )
            )
        return sorted(held, key=lambda item: int(item["day"]))

    def _insight(self, work, case, outcomes, archive):
        from scripts.ops.offline_schedule_research_v1 import _archive
        from src.learning import stunde_null_schedule_v1 as schedule

        self.guard()
        check(_archive(work) == archive, "OPT_ARCHIVE")
        design = _file(work, "s4-schedule/design.json")
        d = schedule._read(design, design["sha256"])
        chain = _file(work, "chain.json")
        realized = schedule.resolve(work, chain, design, design["sha256"])
        check(
            d["open_ns"] == int(self.key)
            and d["revision"] == self.day["revision"]
            and _file(work, "s4-schedule/realization.json") == realized,
            "OPT_REALIZATION",
        )
        sample = outcomes["roles"][str(d["slot"])]["sample"]
        check(sample["case"] == case, "OPT_CASE")
        key = sample["learning_digest"]
        return direct.receive(
            sample,
            follow._sample(work),
            chain,
            _file(work, f"jobs/{key}.json"),
            d,
            _file(work, "completion-clock.json")["end"],
        )

    def _optimization(self, cut, *, verified=None):
        previous = []
        sources = []
        for day, outcome, at in self._prior(cut, "outcomes"):
            previous.append((day, outcome["roles"]))
        for day, source, at in self._prior(cut, "research"):
            if "insight" not in source:
                continue  # historical custody records remain unchanged
            refs = cut["previous"][day]
            check("outcomes" in refs and refs["outcomes"]["at_ns"] <= at, "OPT_PARENT")
            cache_key = dg(source)
            if verified is None or cache_key not in verified:
                outcome = self.owner._get(day + "/outcomes")
                path = _case(_store(self.earlier[day]), source["case"]) / "research"
                reader = Day(self.owner, self.programme, self.earlier[day], self.guard)
                check(
                    outcome["forecast"] == source["forecast"]
                    and dg(reader._insight(path, source["case"], outcome, source["archive"]))
                    == dg(source["insight"]),
                    "OPT_PARENT",
                )
                if verified is not None:
                    verified.add(cache_key)
            sources.append((day, source, at))
        return direct.freeze(sources, previous, cut["at_ns"]) if sources else {}

    def _protection_inputs(self, cut):
        """Freeze only externally confirmed previous roles, never scan neighbouring copies."""
        index = {}
        for key, outcome, at in self._prior(cut, "outcomes"):
            for role in ("1", "4"):
                entry = outcome["roles"][role]
                proof = entry.get("protection")
                if proof and proof["status"] == "REVIEWED":
                    case = entry["sample"]["case"]
                    check(case not in index and proof["available_ns"] <= at, "PROTECTION_TIME")
                    index[case] = dict(day=key, at_ns=at, pin=proof["pin"], task=proof["task"])
        return index

    def _protection_index(self, cut):
        index = self._protection_inputs(cut)
        check(index == cut.get("protection", {}), "PROTECTION_PREFIX")
        return {
            _case(_store(self.earlier[row["day"]]), case) / "research": row
            for case, row in index.items()
        }

    def protect(self, run, root, packet, case):
        """Use the verified admission under its lease. Do not start a market study."""
        from scripts.ops import scheduled_learning_research_v1 as worker
        from scripts.ops.admit_scheduled_learning_v1 import shadow, _research_paths
        from src.experiments import scheduled_shadow_original_v1 as original
        from src.learning import stunde_null_protection_review_v1 as protection

        self.guard()
        cut = self._cut()
        b = packet["binding"]
        work = core._safe(root, "research")
        check(
            _research_paths()[1] == self.store
            and root == self.store / b["session"] / b["review_key"]
            and b["run"] == cut["run"] == run.identity()
            and b["slot"] in (1, 4)
            and b["session"] == run.session(b["slot"])
            and protection.offline(work)
            and case.surface == b["surface"] == "SHADOW"
            and case.source[2] == root / "outcome.json",
            "PROTECTION_ORIGIN",
        )
        clock = worker.scheduled.inspect_code_provenance_v1(worker.scheduled.ROOT)
        check(
            clock.git_sha == run.sha and clock.working_tree_status == "CLEAN", "PROTECTION_REVISION"
        )
        receipt = worker._read_shadow_outcome_receipt(attribution._file(root, "outcome.json"))
        records, bundle, fixture = shadow._original_records(
            case.source[0], receipt["shadow_decision"]
        )
        check(not fixture, "PROTECTION_FIXTURE")
        observed = core.shadow_observation(b, records, bundle, receipt)
        self.guard()
        experiment = worker._experiment_identity_code(work, run, packet, clock)
        core.record_core_observation(
            work, packet, case, experiment, *observed, now=worker.scheduled.now
        )
        source = original.audit(work, case.source[0], b["measurement"], run)
        check(source["status"] == "ORIGINAL_CYCLES_VERIFIED", "PROTECTION_CYCLES")
        self.guard()
        with protection.bound(self._protection_index(cut)):
            review = protection.shadow.review(work, "safety", run.created)
        self.guard()
        summary = dict(
            case=b["session"] + "/" + b["review_key"], cycles=source["digest"], authority="NONE"
        )
        if review["status"] == "NO_INDEPENDENT_REVIEW":
            summary.update(status="NO_INDEPENDENT_REVIEW")
        else:
            result = review["protection_review"]
            summary.update(
                status="REVIEWED",
                pin=dg(result),
                available_ns=result["available_ns"],
                task=result["ticket"],
                answers=result["answers"],
            )
        self._save("protection-" + str(b["slot"]), summary)

    def _protection_receipt(self, cut, store, sample):
        from src.learning import stunde_null_protection_review_v1 as protection

        slot = sample["scope"]["slot"]
        key = self.key + "/protection-" + str(slot)
        stored = self.owner._get(key)
        path = _case(store, sample["case"])
        binding = _file(path, "admitted.json")["binding"]
        if stored is None:
            check("manifest_digest" not in binding["measurement"], "PROTECTION_LOST")
            return dict(status="NO_ORIGINAL_MANIFEST", authority="NONE")
        work = path / "research"
        check(
            stored["case"] == sample["case"]
            and stored["authority"] == "NONE"
            and stored["cycles"] == dg(_file(work, "core/original-cycles.json")),
            "PROTECTION_CASE",
        )
        if stored["status"] == "NO_INDEPENDENT_REVIEW":
            check(not core._safe(work, "core/safety-review.json").exists(), "PROTECTION_ORPHAN")
        else:
            with protection.bound(self._protection_index(cut)):
                result = protection.readback(work, trusted=stored["pin"])
            check(
                stored["status"] == "REVIEWED"
                and result["source"]["decision"] == sample["decision"]
                and result["source"]["learning"] == sample["learning_digest"]
                and stored["task"] == result["ticket"]
                and stored["answers"] == result["answers"]
                and stored["available_ns"]
                == result["available_ns"]
                <= self._load(self.key, "protection-" + str(slot))["at_ns"],
                "PROTECTION_ANSWER",
            )
        return stored

    def before(self, store, run, case, *, starting):
        check(
            store == self.store
            and run.sha == self.day["revision"]
            and case["run"] == run.identity()
            and case["attempt"] == run.attempt
            and case["authority"] == "NONE",
            "RUN",
        )
        origin = self.owner._get("learning-origin")
        scope = dict(native=case["native"], instrument=case["instrument"], revision=run.sha)
        if origin is None:
            check(
                starting
                and all(self.owner._get(day + "/forecast") is None for day in self.earlier),
                "LOST",
            )
            origin = dict(
                scope=scope, run=run.identity(), selection=case["selection"], authority="NONE"
            )
            self.owner._put("learning-origin", origin, self.guard)
        check(scope == origin["scope"], "INSTRUMENT")
        saved = self.owner._get(self.key + "/forecast")
        if saved is not None:
            check(saved["case"] == dg(case) and saved["origin"] == dg(origin), "REBIND")
            check(self._binding(run, saved["at_ns"])[1] == saved.get("holdout"), "REBIND")
            return saved
        check(starting and all(not (store / run.session(k)).exists() for k in SLOTS), "LATE")
        previous = {}
        for day in self.earlier:
            previous[day] = {
                k: v
                for k in ("outcomes", "research", "comparison", "obstruction")
                if (v := self._load(day, k)) is not None
            }
            if self.programme.get("closure") and "research" in previous[day]:
                end = self.owner._get(day + "/end")
                if end and end["status"] == "HOLD_RESEARCH":
                    previous[day]["held"] = self._load(day, "end")
        cut = dict(
            origin=dg(origin),
            case=dg(case),
            run=run.identity(),
            previous=previous,
            at_ns=_clock(),
            authority="NONE",
        )
        if any("held" in refs for refs in previous.values()):
            cut["deferred"] = self._holds(cut)
        order, binding = self._binding(run, cut["at_ns"])
        if order:
            check(cut["origin"] == order["origin"], "PLAN_ORIGIN")
        # A missing key marks a historic forecast. Preserve its exact readback.
        cut["holdout"] = binding
        cut["protection"] = self._protection_inputs(cut)
        optimization = self._optimization(cut)
        if optimization:
            cut["optimization"] = optimization
        rows = self._samples(cut)
        readers = {slot: _readers(history) for slot, history in rows.items()}
        for _, previous_result, _ in self._prior(cut, "outcomes"):
            for slot, item in previous_result["roles"].items():
                if item["sample"] == rows[slot][-1]:
                    check(readers[slot]["full"] == item["model_after"], "MODEL")
                    readers[slot]["full"] = item["model_after"]
        # B is a separate, prospective research comparison. Never feed B into its own MA day.
        comparisons = []
        for day, old, at in self._prior(cut, "comparison"):
            parent = _case(_store(self.earlier[day]), old["case"])
            result = old["result"]
            check(
                dg(_file(parent, "research/stunde-null-handoff/measurement.json"))
                == result["measurement"]
                and core._utc(result["known"]).value <= at,
                "COMPARISON",
            )
            comparisons.append(old)
        return self._save(
            "forecast",
            dict(
                cut,
                readers=readers,
                comparisons=[dict(source=dg(r), **r["result"]) for r in comparisons],
            ),
        )

    def returned(self, store, run, root, receipt):
        cut = self._cut()
        check(
            store == self.store
            and cut["run"] == run.identity()
            and dg(_file(root, "execution.json")) == cut["case"],
            "RETURN",
        )
        complete = _file(root, "complete.json")
        check(dg(complete) == receipt["complete"], "COMPLETE")
        order, binding = self._binding(run, cut["at_ns"])
        check(binding == cut.get("holdout"), "DELIVERY")
        old = self.owner._get(self.key + "/outcomes")
        if old is not None:
            check(old["complete"] == receipt["complete"] and old["forecast"] == dg(cut), "CLOSED")
            check(
                old.get("holdouts") == (_holdouts(order, old["roles"]) if order else None),
                "HOLDOUT",
            )
            for role in ("1", "4"):
                entry = old["roles"][role]
                if "protection" in entry:
                    check(
                        self._protection_receipt(cut, store, entry["sample"])
                        == entry["protection"],
                        "PROTECTION_RETRY",
                    )
            return old
        available = self._load(self.key, "forecast")["at_ns"]
        history = self._samples(cut)
        check(dg(self._optimization(cut)) == dg(cut.get("optimization", {})), "OPT_READER")
        roles = {}
        for slot in SLOTS:
            role = str(slot)
            entry = complete["returns"][role]
            check(attribution.pin(entry["selected"]), "CASE")
            case = _case(store, run.session(slot) + "/" + entry["selected"])
            pin = attribution.archive_pin(case, case / "research", admission_only=True)
            sample = attribution.admitted_sample(case, trusted=pin)
            binding = _file(case, "admitted.json")["binding"]
            rows = history[role]
            scope = sample["scope"]
            original = self.owner._get("learning-origin")
            check(
                dg(original) == cut["origin"]
                and all(scope[k] == original["scope"][k] for k in ("native", "instrument"))
                and scope["slot"] == slot
                and binding["run"] == run.identity()
                and sample["learning_digest"] == entry["evidence"]
                and sample["decision"] == entry["decision"]
                and cut["at_ns"]
                <= available
                < core._utc(sample["decision_at"]).value
                < core._utc(sample["known_at"]).value
                <= _clock()
                and all(
                    r["scope"] == scope
                    and all(
                        r[k] != sample[k] for k in ("case", "decision", "source", "learning_digest")
                    )
                    for r in rows
                ),
                "SAMPLE",
            )
            reader = cut["readers"][role]
            check(reader == _readers(rows), "READER")
            evaluation = _compare(reader, sample)
            roles[role] = dict(
                sample=sample,
                archive=pin,
                evaluation=evaluation,
                model_after=follow._fit([*rows, sample]),
            )
            if slot in (1, 4):
                roles[role]["protection"] = self._protection_receipt(cut, store, sample)
            if role in cut.get("optimization", {}):
                roles[role]["optimization"] = direct.evaluate(
                    cut["optimization"][role], sample, available
                )
        return self._save(
            "outcomes",
            dict(
                origin=cut["origin"],
                forecast=dg(cut),
                complete=receipt["complete"],
                roles=roles,
                **({"holdouts": _holdouts(order, roles)} if order else {}),
                authority="NONE",
            ),
        )

    def require_obstruction(self, work, appointment):
        from src.learning import stunde_null_schedule_v1 as schedule

        saved = self.owner._get(self.key + "/obstruction")
        if saved is not None:
            item = schedule.read_obstruction(work, appointment["design"], appointment["design_pin"])
            check(dg(item) == saved["pin"], "OBSTRUCTION_LOST")

    def obstructed(self, work, item, receipt):
        """One custody entry, separate from outcomes, completed studies and strategy scores."""
        cut = self._cut()
        returns = self.owner._get(self.key + "/outcomes")
        case = work.parent.relative_to(self.store).as_posix()
        check(
            returns["forecast"] == dg(cut)
            and receipt["complete"] == returns["complete"]
            and case == returns["roles"][str(item["slot"])]["sample"]["case"]
            and receipt["selected"] == item["case"]
            and receipt["slot"] == item["slot"]
            and item["open_ns"] == int(self.key)
            and item["known_ns"] <= _clock()
            and self.owner._get(self.key + "/research") is None,
            "OBSTRUCTION",
        )
        self._save(
            "obstruction",
            dict(
                origin=cut["origin"],
                case=case,
                pin=dg(item),
                forecast=dg(cut),
                slot=item["slot"],
                reason=item["detail"]["reason"],
                authority="NONE",
            ),
        )

    def research_inputs(self, design, *, verify_only=False):
        """Resolve only previously confirmed, same-role research incidents at the frozen cut."""
        from src.learning import stunde_null_schedule_v1 as schedule

        cut = self._cut()
        parents = []
        for item in cut.get("deferred", []):
            if item["slot"] != design["slot"]:
                continue
            origin = self.owner._get("learning-origin")
            check(
                design["open_ns"] == int(self.key)
                and dg(origin) == cut["origin"]
                and all(design[k] == origin["scope"][k] for k in ("native", "instrument"))
                and self._load(item["day"], "end") == cut["previous"][item["day"]]["held"],
                "HOLD_PARENT",
            )
            parents.append(item)
        for day, old, at in self._prior(cut, "obstruction"):
            if old["slot"] != design["slot"]:
                continue
            work = _case(_store(self.earlier[day]), old["case"]) / "research"
            plan = _file(work, "s4-schedule/design.json")
            item = schedule.read_obstruction(work, plan, plan["sha256"])
            check(
                old["forecast"] == dg(self.owner._get(day + "/forecast"))
                and old["pin"] == dg(item)
                and item["detail"]["reason"] == old["reason"]
                and item["known_ns"] <= at
                and item["open_ns"] == int(day)
                and item["open_ns"] < design["open_ns"] == int(self.key)
                and all(item[k] == design[k] for k in ("slot", "native", "instrument"))
                and item["status"] != "RESEARCH_UNRESOLVED",
                "OBSTRUCTION_PARENT",
            )
            parents.append(
                dict(
                    day=day,
                    pin=old["pin"],
                    reason=old["reason"],
                    source=item["detail"]["source"],
                    **{
                        k: item["inputs"][k]
                        for k in ("rejection", "retries")
                        if k in item["inputs"]
                    },
                )
            )
        expected = None
        if parents:
            parents.sort(key=lambda item: int(item["day"]))
            expected = dict(
                forecast=dg(cut),
                parents=parents,
                design=dg(design),
                requirement="NEW_ORIGINAL_DAY",
                authority="NONE",
            )
        if verify_only:
            check(self.owner._get(self.key + "/research-inputs") == expected, "INPUTS")
        elif expected is not None:
            self._save("research-inputs", expected)
        return parents

    def _verify_inputs(self, cut, case):
        from src.learning import stunde_null_schedule_v1 as schedule

        if not cut.get("deferred") and not any(
            "obstruction" in v for v in cut["previous"].values()
        ):
            return
        work = _case(self.store, case) / "research"
        plan = _file(work, "s4-schedule/design.json")
        design = schedule.read(plan, plan["sha256"])
        parents = self.research_inputs(design, verify_only=True)
        if parents:
            received = self._load(self.key, "research-inputs")["at_ns"]
            check(self._load(self.key, "forecast")["at_ns"] <= received, "INPUT_TIME")
            for kind in ("research", "obstruction"):
                ref = self._load(self.key, kind)
                check(ref is None or received <= ref["at_ns"], "INPUT_TIME")

    def researched(self, work, evidence, state):
        cut = self._cut()
        result = self.owner._get(self.key + "/outcomes")
        check(
            result["forecast"] == dg(cut)
            and result["complete"] == evidence["complete"]
            and work.parents[2] == self.store,
            "RESEARCH",
        )
        case = work.parent.relative_to(self.store).as_posix()
        check(case in {r["sample"]["case"] for r in result["roles"].values()}, "CASE")
        existing = self.owner._get(self.key + "/research")
        extra = {}
        # Only the independently reviewed schedule supplies this native proof.
        if (existing is not None and "insight" in existing) or (
            existing is None and ("review" in evidence or (work / "s4-schedule").exists())
        ):
            check("review" in evidence, "OPT_REVIEW")
            check(
                evidence["authority"] == "NONE"
                and evidence["review"] == _file(work, "s4-schedule/review-input.json")
                and evidence["review"]["realization"]
                == _file(work, "s4-schedule/realization.json")["sha256"],
                "OPT_REVIEW",
            )
            extra["insight"] = (
                self._insight(work, case, result, evidence["archive"])
                if existing is None
                else existing["insight"]
            )
        self._save(
            "research",
            dict(
                origin=cut["origin"],
                case=case,
                archive=evidence["archive"],
                **extra,
                forecast=dg(cut),
                authority="NONE",
            ),
        )
        if state["status"] == "MEASURED":
            measured = _file(work, "stunde-null-handoff/measurement.json")
            check(
                dg(measured) == state["cycle"]["body"]["measurement"]
                and measured["authority"] == "NONE"
                and not measured["productive_apply_authorized"]
                and core._utc(measured["known"]).value <= _clock(),
                "MEASUREMENT",
            )
            (slot,) = (int(k) for k, v in result["roles"].items() if v["sample"]["case"] == case)
            summary = _summary(measured, slot)
            self._save(
                "comparison",
                dict(
                    origin=cut["origin"],
                    case=case,
                    result=summary,
                    repeated=_repeat(cut["comparisons"], summary),
                    authority="NONE",
                ),
            )

    def _execution(self, day, plan, outcome, origin):
        """Match every original four-role handoff to the pre-launch run and its first choice."""
        info = self.day if day == self.key else self.earlier[day]
        root = signals._layout(Path(info["root"]) / "copy")[0]
        identity = json.loads(plan["run"])
        run_id = identity[5]
        check(type(run_id) is int and run_id > 0, "RUN")
        folder = core._safe(root, f"receiver/s4-roles/{run_id}")
        execution = _file(folder, "execution.json")
        complete = _file(folder, "complete.json")
        run = signals.s.journal.Run(run_id, identity[6], identity[7], execution["attempt"])
        check(
            run.identity() == plan["run"] == execution["run"]
            and dg(execution) == plan["case"]
            and run.sha == info["revision"] == origin["scope"]["revision"]
            and execution["authority"] == origin["authority"] == "NONE"
            and all(execution[k] == origin["scope"][k] for k in ("native", "instrument"))
            and (run.identity() != origin["run"] or execution["selection"] == origin["selection"])
            and dg(complete) == outcome["complete"]
            and set(complete["returns"]) == set(outcome["roles"]),
            "EXECUTION",
        )
        for role, receipt in complete["returns"].items():
            sample = outcome["roles"][role]["sample"]
            check(
                sample["case"] == run.session(int(role)) + "/" + receipt["selected"]
                and sample["decision"] == receipt["decision"]
                and sample["learning_digest"] == receipt["evidence"],
                "HANDOFF",
            )
        return run

    def _effects(self, cut, returns):
        """Rebuild each frozen history, using only receipts known at its own cutoff."""
        roles = {str(k): [] for k in SLOTS}
        verified = {}
        holds = {}
        insights = set()
        chain = [
            *self._prior(cut, "outcomes"),
            (self.key, returns, self._load(self.key, "outcomes")["at_ns"]),
        ]
        origin = self.owner._get("learning-origin")
        for day, outcome, confirmed in chain:
            self.guard()
            plan = self.owner._get(day + "/forecast")
            issued = self._load(day, "forecast")["at_ns"]
            store = self.store if day == self.key else _store(self.earlier[day])
            check(
                plan["origin"] == dg(origin) == outcome["origin"]
                and outcome["forecast"] == dg(plan)
                and plan["authority"] == outcome["authority"] == "NONE"
                and set(plan["readers"]) == set(outcome["roles"]) == set(roles)
                and plan["at_ns"] <= issued < confirmed,
                "LINEAGE",
            )
            run = self._execution(day, plan, outcome, origin)
            reader_day = (
                self
                if day == self.key
                else Day(self.owner, self.programme, self.earlier[day], self.guard)
            )
            check(
                reader_day._holds(plan, verified=holds) == plan.get("deferred", []), "HOLD_REPLAY"
            )
            optimization = reader_day._optimization(plan, verified=insights)
            check(dg(optimization) == dg(plan.get("optimization", {})), "OPT_READER")
            order, binding = reader_day._binding(run, plan["at_ns"])
            check(binding == plan.get("holdout"), "PLAN_BINDING")
            if order:
                expected = reader_day._plan(
                    order["term"], origin, order["previous"], order["at_ns"], verified=verified
                )
                check(
                    dg(expected) == dg(order)
                    and all(
                        plan["previous"][k].get("outcomes") == v["outcomes"]
                        for k, v in order["previous"].items()
                    ),
                    "PLAN_REPLAY",
                )
            check(
                dg(outcome.get("holdouts"))
                == dg(_holdouts(order, outcome["roles"]) if order else None),
                "HOLDOUT",
            )
            parents = []
            for key in sorted(plan["previous"], key=int):
                if "outcomes" in plan["previous"][key]:
                    check(
                        key in verified
                        and verified[key][0] == plan["previous"][key]["outcomes"]
                        and verified[key][0]["at_ns"] < plan["at_ns"],
                        "PREVIOUS",
                    )
                    parents.append(key)
            for role, log in roles.items():
                entry = outcome["roles"][role]
                sample = entry["sample"]
                path = _case(store, sample["case"])
                rows = [verified[k][1][role]["sample"] for k in parents]
                reader = plan["readers"][role]
                scope = sample["scope"]
                check(
                    dg(attribution.admitted_sample(path, trusted=entry["archive"])) == dg(sample)
                    and _file(path, "admitted.json")["binding"]["run"] == plan["run"]
                    and scope["slot"] == int(role)
                    and all(scope[k] == origin["scope"][k] for k in ("native", "instrument"))
                    and issued
                    < core._utc(sample["decision_at"]).value
                    < core._utc(sample["known_at"]).value
                    <= confirmed
                    and all(
                        r["scope"] == scope
                        and all(
                            r[k] != sample[k]
                            for k in ("case", "decision", "source", "learning_digest")
                        )
                        for r in rows
                    )
                    and dg(reader) == dg(_readers(rows))
                    and dg(entry["evaluation"]) == dg(_compare(reader, sample))
                    and dg(entry["model_after"]) == dg(follow._fit([*rows, sample])),
                    "READBACK",
                )
                parent = None
                if parents:
                    key = parents[-1]
                    ref, prior = verified[key]
                    check(dg(reader["full"]) == dg(prior[role]["model_after"]), "MODEL")
                    parent = dict(
                        day=key,
                        case=rows[-1]["case"],
                        receipt=ref,
                        contributes=bool(sample["context"])
                        and rows[-1]["value"] is not None
                        and rows[-1]["context"] == sample["context"],
                    )
                effect = _effect(day, entry, parent, issued, confirmed)
                if role in optimization:
                    actual = direct.evaluate(optimization[role], sample, issued)
                    check(dg(actual) == dg(entry.get("optimization")), "OPT_SCORE")
                    effect["optimization"] = actual
                else:
                    check("optimization" not in entry, "OPT_UNPLANNED")
                if "protection" in entry:
                    checked = reader_day._protection_receipt(plan, store, sample)
                    check(checked == entry["protection"], "PROTECTION_REPLAY")
                    effect["protection"] = checked
                log.append(effect)
            verified[day] = (dict(at_ns=confirmed, digest=dg(outcome)), outcome["roles"])
        report = {}
        for role, log in roles.items():
            pairs = [
                [a["day"], b["day"]]
                for a, b in zip(log, log[1:])
                if a["status"] == b["status"] == "CHANGED" and b["parent"]["day"] == a["day"]
            ]
            report[role] = dict(
                scope=returns["roles"][role]["sample"]["scope"],
                history=log,
                successive_changes=pairs,
            )
        return report

    def _comparison(self, day, record, at):
        store = self.store if day == self.key else _store(self.earlier[day])
        research = self.owner._get(day + "/research")
        outcome = self.owner._get(day + "/outcomes")
        case = record["case"]
        path = _case(store, case)
        measured = _file(path, "research/stunde-null-handoff/measurement.json")
        slots = [int(k) for k, r in outcome["roles"].items() if r["sample"]["case"] == case]
        check(
            len(slots) == 1
            and research["case"] == case
            and research["forecast"] == outcome["forecast"]
            and research["origin"] == record["origin"] == outcome["origin"]
            and record["authority"] == research["authority"] == "NONE"
            and self._load(day, "outcomes")["at_ns"] <= self._load(day, "research")["at_ns"] <= at
            and core._utc(measured["known"]).value <= at
            and dg(_summary(measured, slots[0])) == dg(record["result"]),
            "MEASUREMENT",
        )
        return dict(source=dg(record), **record["result"])

    def _forward(self, case, sample, campaign):
        """Reopen the research consumer, which may have fewer predecessors than its role."""
        work = _case(self.store, case) / "research"
        plan = _file(work, "core/forward.json")
        current = core._day_history.get()
        check(
            current is None
            or (
                current.store == self.store
                and current.owner == self.owner
                and current.key == self.key
            ),
            "NESTED",
        )
        token = core._day_history.set(self)
        try:
            proof = follow.forward_test(work)
            research = _campaign(work, sample["learning_digest"], proof) if campaign else None
        finally:
            core._day_history.reset(token)
        check(
            dg(plan) == proof["digest"]
            and plan["action"] == "HOLD"
            and plan["authority"] == "NONE"
            and plan["productive_apply_authorized"] is False
            and all(plan["sample"][k] == v for k, v in sample.items() if k != "scope")
            and all(plan["sample"]["scope"][k] == v for k, v in sample["scope"].items()),
            "FORWARD",
        )
        history = []
        for ref in plan["previous"]:
            path, stamp = self.roots[ref["case"]]
            prior = _file(path, "research/core/forward.json")
            check(
                dg(prior) == ref["digest"]
                and core._utc(prior["frozen_at"]).value
                <= stamp
                < core._utc(sample["decision_at"]).value,
                "FORWARD_PARENT",
            )
            history.append(prior["sample"])
        expected = _compare(_readers(history), sample)
        measured = proof["measurement"]
        check(
            (measured is None and expected["full"]["brier"] is None)
            or (
                measured is not None
                and history
                and measured["source_plan"] == plan["previous"][-1]["digest"]
                and all(measured[k] == expected["full"][k] for k in ("probability", "brier"))
            ),
            "FORWARD_MEASUREMENT",
        )
        return dict(
            case=case,
            previous=plan["previous"],
            plan=proof["digest"],
            evaluation=expected,
            measurement=measured,
            model=dg(proof["model"]),
            next_hypothesis=proof["next_hypothesis"],
            campaign=research,
            authority="NONE",
        )

    def deferred(self, row, request):
        """Reopen actual roles and the full research verdict without creating a comparison."""
        cut = self._cut()
        returns, research, incident, comparison = (
            self.owner._get(self.key + "/" + k)
            for k in ("outcomes", "research", "obstruction", "comparison")
        )
        check(returns and comparison is None and int(self.key) == row["open_ns"], "DEFERRED")
        roles = self._effects(cut, returns)
        origin = self.owner._get("learning-origin")
        sample = returns["roles"][str(row["slot"])]["sample"]
        check(all(origin["scope"][k] == row[k] for k in ("native", "instrument")), "ORIGIN")
        self._verify_inputs(cut, sample["case"])
        source = dict(origin=dg(origin), forecast=dg(cut), case=sample["case"], authority="NONE")
        if row["status"] == "HOLD_RESEARCH":
            check(
                request
                and incident is None
                and request["complete"] == returns["complete"]
                and research
                == dict(
                    source,
                    archive=request["archive"],
                    **(
                        {
                            "insight": self._insight(
                                _case(self.store, sample["case"]) / "research",
                                sample["case"],
                                returns,
                                request["archive"],
                            )
                        }
                        if "insight" in research
                        else {}
                    ),
                ),
                "DEFERRED_RESEARCH",
            )
            evidence = dict(
                verdict=row["verdict"],
                request=dg(request),
                archive=request["archive"],
                decision=request["decision"],
                funding=request["replay"]["funding"],
            )
        else:
            check(
                request is None
                and research is None
                and incident
                == dict(source, slot=row["slot"], pin=row["obstruction"], reason=row["reason"]),
                "DEFERRED_INCIDENT",
            )
            evidence = dict(
                obstruction=incident["pin"], source=row["source"], known_ns=row["known_ns"]
            )
        self._index()
        return dict(**source, outcomes=dg(returns), roles=dg(roles), evidence=evidence)

    def readback(self, *, campaign=False):
        """Cold verification only. Never repair missing receipts on the reader path."""
        from scripts.ops.offline_schedule_research_v1 import _archive

        cut = self._cut()
        returns, research, comparison = (
            self.owner._get(self.key + "/" + k) for k in ("outcomes", "research", "comparison")
        )
        check(returns and research and comparison and dg(cut) == returns["forecast"], "CUSTODY")
        self._verify_inputs(cut, research["case"])
        if "insight" in research:
            work = _case(self.store, research["case"]) / "research"
            check(
                dg(self._insight(work, research["case"], returns, research["archive"]))
                == dg(research["insight"]),
                "OPT_REPLAY",
            )
        roles = self._effects(cut, returns)
        previous = [
            self._comparison(day, row, at) for day, row, at in self._prior(cut, "comparison")
        ]
        actual = self._comparison(self.key, comparison, self._load(self.key, "comparison")["at_ns"])
        check(
            dg(previous) == dg(cut["comparisons"])
            and dg(comparison["repeated"]) == dg(_repeat(previous, comparison["result"]))
            and _archive(_case(self.store, research["case"]) / "research") == research["archive"],
            "MEASUREMENT",
        )
        self._index()
        return dict(
            origin=cut["origin"],
            run_id=json.loads(cut["run"])[5],
            forecast=dg(cut),
            outcomes=dg(returns),
            roles=roles,
            **(
                {"holdouts": returns.get("holdouts") or _holdouts(None, returns["roles"])}
                if "holdout" in cut
                else {}
            ),
            comparison=actual,
            repeated=comparison["repeated"],
            forward=self._forward(
                research["case"], returns["roles"][str(actual["slot"])]["sample"], campaign
            ),
            authority="NONE",
        )

    def _index(self):
        from scripts.ops.offline_schedule_research_v1 import _archive

        cut = self._cut()
        for day, item, at in self._prior(cut, "research"):
            case = item["case"]
            path = _case(_store(self.earlier[day]), case)
            if case not in self.roots:
                check(_archive(path / "research") == item["archive"], "ARCHIVE")
                self.roots[case] = (path, at)
            check(self.roots[case] == (path, at), "DUPLICATE")
        return self.roots

    def cases(self, work, slot):
        check(work.parents[2] == self.store and slot in SLOTS, "ROOT")
        return [k for k in self._index() if k.split("/")[0].endswith(f"-s{slot}")]

    def resolve(self, store, relative):
        check(store == self.store and relative in self._index(), "PARENT")
        return self.roots[relative][0]

    def available(self, root, cutoff):
        return any(
            root == path / "research" and at < cutoff.value for path, at in self._index().values()
        )


@contextmanager
def bind(owner, plan, day, guard):
    check(core._day_history.get() is None, "NESTED")
    token = core._day_history.set(Day(owner, plan, day, guard))
    try:
        yield
    finally:
        core._day_history.reset(token)
