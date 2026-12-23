"""One event at a time for the prospective REOPEN study. No slot starts or permits."""

from copy import deepcopy
import re
from pathlib import Path
from src.experiments import double_play_criteria_v1 as criteria
from src.experiments import double_play_independent_effect_v1 as effect
from src.experiments import double_play_independent_study_v1 as study
from src.experiments import double_play_preregistration_v1 as registration
from src.experiments import double_play_study_store_v1 as store
from src.experiments import double_play_study_sources_v1 as sources
from src.experiments import double_play_study_originals_v2 as originals
from src.experiments import double_play_study_review_v1 as review
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, stamp, pin

from src.experiments import double_play_model_selection_v1 as selection
from src.experiments import double_play_research_v1 as research
from src.experiments import double_play_study_successor_v1 as succession

VERSION = "double_play_study_control.v1"
CLOSED = ("DONE", "STOP")


def require(ok, reason):
    if not ok:
        raise ValueError("STUDY_" + reason)


def calendar(windows, *, shadow_duration, gap, funding, end):
    """Build the latest non-overlapping Shadow slot for each frozen Paper slot."""
    require(stamp(shadow_duration) and type(gap) is int and gap >= 0, "SCHEDULE")
    result = []
    for paper, due, at in zip(windows, funding, end, strict=True):
        stop = paper["start_ns"] - gap - 1
        start = stop - shadow_duration
        require(start > 0, "SCHEDULE")
        # Prospective identities bind the window. Original event identities are
        # recorded independently at intake and never inferred from this label.
        tag = [VERSION, "SHADOW", paper["data"], start, stop]
        result.append(
            dict(
                shadow=dict(
                    start_ns=start, end_ns=stop, data=digest(tag), groups=[digest([tag, "group"])]
                ),
                funding_due=due,
                end=at,
            )
        )
    return result


def _setup(program, source, authority, now):
    if "originals" in program:
        originals.limits(program)
        require(hasattr(authority, "identity"), "ORIGINAL_TRUST")
    require(
        set(program) - {"learning", "purpose", "research_parent", "originals"}
        == {
            "request",
            "development",
            "calendar",
            "train",
            "validation",
            "embargo_basis",
            "source",
            "rule",
            "archive",
            "family",
            "producer",
            "reviewer",
        },
        "PROGRAM",
    )
    require(
        all(
            pin(program[k])
            for k in ("source", "rule", "family", "producer", "reviewer", "embargo_basis")
        )
        and program["producer"] != program["reviewer"]
        and digest(source()) == program["source"],
        "SOURCE",
    )
    dev = program["development"]
    b = study._state(dev, dev["sha256"], "FREEZE")
    r = deepcopy(program["request"])
    require(
        "economics" in r
        and digest(b["spec"]["contract"]) == r["contract"]
        and r["model"] == b["spec"]["model"]
        and set(b["completed"]) == {"1", "2"},
        "DEVELOPMENT",
    )
    require(
        b["completed"]["2"]["accepted_ns"] < program["validation"]["start_ns"]
        and program["validation"]["end_ns"] <= r["issued_ns"] <= now,
        "CUTOFF",
    )
    rule = review.rule(program, authority, now)
    if originals.frames.active(program):
        originals.frames.validate(program, rule)
    require(source()["revision"] == rule["revision"], "REVISION")
    require("support_proof" not in r["economics"], "SUPPLIED_PROOF")
    study._separate(
        [
            program["train"],
            b["spec"]["windows"]["1"],
            b["spec"]["windows"]["2"],
            program["validation"],
        ]
    )
    sources.bind(r, b["spec"], rule, authority, program["archive"], now)
    plan = criteria.propose(sealed(r), trusted=digest(r))
    cutoff = now
    windows = [program["train"], *b["spec"]["windows"].values(), program["validation"]]
    for w, block in zip(r["windows"], program["calendar"], strict=True):
        shadow = block["shadow"]
        study._window(shadow)
        require(
            w["start_ns"] + r["economics"]["duration_ns"] <= effect.ns(block["end"]), "DURATION"
        )
        require(
            research.evidence.before_start(cutoff, r["embargo_ns"], shadow["start_ns"])
            and shadow["end_ns"] + r["embargo_ns"] < w["start_ns"]
            and w["start_ns"] < effect.ns(block["end"]) < w["end_ns"]
            and w["start_ns"] < effect.ns(block["funding_due"]) < effect.ns(block["end"]),
            "CALENDAR",
        )
        windows.extend((shadow, w))
        cutoff = w["end_ns"]
    ids = [v for w in windows + r["history"] for v in [w["data"], *w["groups"]]]
    if "learning" in program:
        cohort = selection.training.admit(program, r)
        ids.extend([cohort["training"], *cohort["groups"]])
        require(
            not set(cohort["runs"]).intersection(v["run"] for v in b["completed"].values()),
            "TRAIN_RUN",
        )
    require(len(ids) == len(set(ids)) and all(pin(v) for v in ids), "OVERLAP")
    return plan


def _register(program, plan, index, source, registered):
    dev = program["development"]
    b = dev["body"]
    r = plan["body"]["request"]
    spec = b["spec"]
    block = program["calendar"][index]
    snapshot = source()
    orders = {}
    for slot, independent in ((4, block["shadow"]), (5, r["windows"][index])):
        devslot = str(slot - 3)
        request = sealed(
            dict(
                question=r["question"],
                draft=registration.draft(r["question"], snapshot)["sha256"],
                contract=spec["contract"],
                slot=slot,
                development_slot=slot - 3,
                windows=dict(
                    train=program["train"],
                    development=spec["windows"][devslot],
                    validation=program["validation"],
                    independent=independent,
                ),
                embargo_ns=r["embargo_ns"],
                embargo_basis=program["embargo_basis"],
                completed_ns=program["validation"]["end_ns"],
                registered_ns=registered,
                expires_ns=r["expiry_ns"],
                criteria=plan["body"]["criteria"],
                predecessor=None,
                trial=1,
                development=b["completed"][devslot]["result"],
            )
        )
        orders[str(slot)] = registration.register(
            source, request, trusted_request=request["sha256"]
        )
    terms = dict(spec["terms"], end=block["end"], funding_due=block["funding_due"])
    state = study.freeze(
        dev,
        orders,
        source,
        terms,
        trusted_state=dev["sha256"],
        trusted_orders=_pins(orders),
        trusted_terms=digest(terms),
    )
    require(state["body"]["source"] == program["source"], "REGISTRATION_DRIFT")
    return dict(native=state, orders=orders, captures={})


def _pins(group):
    return {k: v["sha256"] for k, v in group.items()}


def _inputs(ctx, source, *, tape=None):
    raw = ctx["parents"]
    if tape is not None:
        raw = dict(raw, tape=tape)
    args = dict(
        state=ctx["native"],
        trusted_state=ctx["native"]["sha256"],
        registrations=ctx["orders"],
        anchors=_pins(raw),
        source=source,
        link=ctx["link"],
        link_pin=ctx["link"]["sha256"],
    )
    if tape is None:
        return dict(args, parents=raw)
    return dict(
        args,
        inputs=raw,
        captures=ctx["captures"],
        trusted_captures=_pins(ctx["captures"]),
        contract=sources.metadata(ctx["spec"]),
    )


def _bind(ctx, body, slot, source, claim):
    selection = body["selection"]
    s = read(selection, selection["sha256"])
    match = re.fullmatch(rf"scheduled-([1-9][0-9]*)-s{slot}", s["session"])
    require(
        match
        and s["slot"] == slot
        and match[1] not in (*study.EXCLUDED, "49845966406")
        and all(a["run"] != match[1] for a in ctx["native"]["body"]["completed"].values()),
        "RUN",
    )
    claim("run", match[1])
    order = ctx["orders"][str(slot)]
    ctx["link"] = study.bind_independent(
        ctx["native"],
        order,
        selection,
        body["group"],
        source,
        trusted_state=ctx["native"]["sha256"],
        trusted_selection=selection["sha256"],
    )
    ctx["selection"] = selection


def _shadow(ctx, stage, data):
    if stage == "SHADOW_COMMIT":
        require(set(data) == {"observation", "order", "prediction"}, "SHADOW_INPUT")
        args = dict(data, selection=ctx["selection"])
        anchors = _pins(dict(args, load=args["observation"]["body"]["load"]))
        ctx["commit"] = study.commit_signal(
            ctx["native"],
            **args,
            trusted_state=ctx["native"]["sha256"],
            anchors=anchors,
            link=ctx["link"],
            link_pin=ctx["link"]["sha256"],
        )
        return "SHADOW_OUTCOME"
    commit = ctx["commit"]
    rec = commit["body"]["record"]
    pred = commit["body"]["prediction"]
    ref = data["reference"]
    outcome = data["outcome"]
    shadow = study.shadow.settle(
        rec,
        pred,
        outcome,
        trusted_record=rec["sha256"],
        trusted_prediction=pred["sha256"],
        trusted_outcome=outcome["sha256"],
        reference=ref,
        trusted_reference=digest(ref),
    )
    state, result, trace = study.settle_signal(
        ctx["native"],
        commit,
        outcome,
        trusted_state=ctx["native"]["sha256"],
        trusted_commit=commit["sha256"],
        trusted_outcome=outcome["sha256"],
        verified_result=shadow["sha256"],
        reference=ref,
        trusted_reference=digest(ref),
    )
    ctx.update(native=state, shadow=result, trace=trace)
    require(state["body"]["next"] == 5, "SHADOW_NOT_MEASURED")
    return "PAPER_BIND"


def _event(ctx, stage, data, source, claim, plan, now):
    if stage in ("SHADOW_BIND", "PAPER_BIND"):
        slot = 4 if stage == "SHADOW_BIND" else 5
        _bind(ctx, data, slot, source, claim)
        if slot == 4:
            return "SHADOW_COMMIT"
        require(
            effect.ns(ctx["native"]["body"]["test_terms"]["end"])
            - ctx["selection"]["body"]["start_ns"]
            == plan["body"]["request"]["economics"]["duration_ns"],
            "DURATION",
        )
        require(data["regime"] in plan["body"]["request"]["regimes"], "REGIME")
        ctx.update(
            regime=data["regime"],
            regime_known_ns=now,
            spec=plan["body"]["request"]["economics"]["support_proof"]["spec"],
        )
        return "PAPER_EVENT"
    if stage.startswith("SHADOW"):
        return _shadow(ctx, stage, data)
    require(stage == "PAPER_EVENT", "STAGE")
    if data["kind"] == "POINT":
        return stage
    if data["kind"] == "CAPTURE":
        parents = data["parents"]
        require(
            parents["selection"] == ctx["selection"]
            and parents["shadow"] == ctx["shadow"]
            and parents == ctx.get("parents", parents),
            "PARENTS",
        )
        ctx["parents"] = parents
        prefix = data["prefix"]
        # After the candidate has closed, only the baseline is still
        # active. Preserve the observed reversal and freeze its prediction
        # without inventing another common exit in the native account.
        closing = selection.closed_at(ctx)
        if closing is not None:
            decision = prefix[-1]["decision"]
            require(
                decision not in ctx["captures"] and decision not in ctx.get("continuations", {}),
                "DUPLICATE_EXIT",
            )
            ctx.setdefault("continuations", {})[decision] = sealed(
                dict(
                    decision=decision,
                    captured_ns=now,
                    prefix=digest(prefix),
                    after=closing,
                    choices=dict(baseline="TURN", candidate="PAUSED"),
                )
            )
            return stage
        receipt = effect.capture(
            **_inputs(ctx, source), prefix=prefix, trusted_prefix=digest(prefix)
        )
        decision = receipt["body"]["decision"]
        require(decision not in ctx["captures"], "DUPLICATE_EXIT")
        ctx["captures"][decision] = receipt
        return stage
    require(data["kind"] == "END" and ctx["captures"], "NO_CAPTURE")
    tape = data["tape"]
    args = _inputs(ctx, source, tape=tape)
    _, report = effect.measure(**args)
    ctx.update(
        tape=tape, report=report, archive=data["archive"], reported_ns=registration.time_ns()
    )
    return "REVIEW"


def _next(program, plan, state, now):
    i = state["block"]
    step = state["step"]
    if step in CLOSED:
        return None
    r = plan["body"]["request"]
    shadow = program["calendar"][i]["shadow"]
    w = shadow if step.startswith("SHADOW") else r["windows"][i]
    start, stop = w["start_ns"], w["end_ns"]
    if step == "REGISTER":
        w = shadow
        start, stop = state["registered_ns"] + 1, shadow["start_ns"]
    return dict(
        step=step,
        block=i,
        slot=4 if step.startswith("SHADOW") else 5 if step.startswith("PAPER") else None,
        start_ns=start,
        end_ns=stop,
        due=start <= now < stop,
        window=w,
        authority="NONE",
    )


def _finish(state, reason):
    state["interruption"] = dict(step=state["step"], block=state["block"])
    if state.pop("pending", None) is not None:
        state["interruption"]["receipt"] = "WITNESS_OUTSTANDING"
    state.update(step="STOP", action=reason)


def _witness_in_time(token, key, program, state, now):
    if "originals" in program:
        require(token["chain"] == state["original_chain"], "ORIGINAL_CHAIN")
    require(
        token["head"] == state["head"]
        and token["reviewer"] == program["reviewer"]
        and token["study"] == key
        and stamp(token["at_ns"])
        and state["at_ns"] <= token["at_ns"] <= now,
        "WITNESS",
    )
    margin = (
        program["originals"]["measurement"]["uncertainty_ns"]
        if state["step"] == "SHADOW_OUTCOME" and "measurement" in program.get("originals", {})
        else 0
    )
    return token["at_ns"] + margin < state["pending"]


def _shadow_gap(authority, key, program, state, task, now):
    from . import double_play_study_measurement_v1 as measurement

    # Without an outcome the previous turn committed no state change. Pending
    # alone says nothing about whether the reviewer supplied a valid witness.
    if "pending" in state:
        try:
            token = authority.get("witnesses", state["head"])
            if not _witness_in_time(token, key, program, state, now):
                return dict(receipt="WITNESS_LATE")
        except FileNotFoundError:
            return dict(receipt="WITNESS_OUTSTANDING")
        except (TypeError, KeyError, OSError, ValueError):
            return dict(receipt="WITNESS_UNVERIFIED")
    return measurement.gap(authority, program, task, state["context"], now)


def _expire(authority, key, program, state, task, now):
    # Observe availability, never accept or replay a late delivery.
    step = state["step"]
    gap = {}
    if step == "SHADOW_OUTCOME" and "measurement" in program.get("originals", {}):
        gap = _shadow_gap(authority, key, program, state, task, now)
    _finish(state, "MISSED_" + step)
    state["interruption"].update(gap)


def _transition(db, key, program, plan, state, source, authority, feed, now, loop):
    task = _next(program, plan, state, now)
    ctx = state["context"]
    step = task["step"]
    i = task["block"]
    if now >= task["end_ns"]:
        _expire(authority, key, program, state, task, now)
        if step == "REVIEW":
            try:
                phase = authority.get("phases", state["head"], optional=True)
                decision = authority.get("reviews", ctx["report"]["sha256"], optional=True)
                state["interruption"]["receipt"] = (
                    "PHASE_MISSING"
                    if phase is None
                    else "REVIEW_MISSING"
                    if decision is None
                    else "REVIEW_AFTER_CUTOFF"
                )
            except (TypeError, KeyError, OSError, ValueError):
                state["interruption"]["receipt"] = "REVIEW_UNVERIFIED"
        return dict(failed=step, reason=state["action"])
    if now < task["start_ns"]:
        return None
    if "pending" in state:
        token = authority.get("witnesses", state["head"], optional=True)
        if token is None:
            require(now < state["pending"], "WITNESS_MISSED")
            return None
        require(_witness_in_time(token, key, program, state, now), "WITNESS")
        state.pop("pending")
        ctx.setdefault("witnesses", []).append(token)
    if step == "REGISTER":
        state.update(
            context=_register(program, plan, i, source, state["registered_ns"]), step="SHADOW_BIND"
        )
        return {}
    if step == "REVIEW":
        native = _inputs(ctx, source, tape=ctx["tape"])
        decision = review.adjudicate(program, plan, ctx, native, authority, now, state["head"])
        if decision is None:
            return None
        peer, record = decision
        if "originals" in program:
            require(record["chain"] == state["original_chain"], "ORIGINAL_CHAIN")
        store.claim(db, key, "phase", record["phase"])
        previous = loop._panel_read(db, key)
        require(previous["sha256"] == state["panel"], "PANEL_HEAD")
        prior = previous["body"]["result"]
        measurement = dict(
            report=ctx["report"],
            trusted_report=ctx["report"]["sha256"],
            inputs=native,
            review=peer,
            trusted_review=peer["sha256"],
        )
        result = criteria.advance(
            plan,
            trusted=plan["sha256"],
            previous=prior,
            trusted_previous=prior["sha256"],
            measurement=measurement,
        )
        saved = loop._panel_append(db, key, plan, previous["body"]["frozen_ns"], previous, result)
        action = result["body"]["next_step"]
        if program.get("purpose") == "DIAGNOSTIC" and action == "REQUIRE_INDEPENDENT_ADJUDICATION":
            action = "DIAGNOSTIC_COMPLETE"
        if "learning" in program:
            # Keep each reviewed score once, inside its original audit record.
            # Only the fixed final look reads the cohort. No repeated prefix copies.
            models = program["learning"]["models"]
            if action == "REQUIRE_INDEPENDENT_ADJUDICATION":
                rows = selection.history(db, key) + [record["comparison"]]
                state["comparison"] = selection.select(
                    plan, result, rows, models, state["trust"] is not None
                )
            else:
                state["comparison"] = sealed(
                    dict(
                        blocks=i + 1,
                        status="HOLD",
                        native=action,
                        latest=record["comparison"],
                        models=models["sha256"],
                        authority="NONE",
                        productive_apply_authorized=False,
                    )
                )
        state.update(panel=saved["sha256"], action=action)
        if action == "WAIT_FOR_REGISTERED_BLOCK":
            state.update(step="REGISTER", block=i + 1, context={}, registered_ns=now)
        else:
            state.update(step="DONE" if action == "REQUIRE_INDEPENDENT_ADJUDICATION" else "STOP")
        return dict(peer=peer, record=record)
    message = feed(deepcopy(dict(task, head=state["head"], study=key)), ctx)
    if message is None:
        return None
    event = review.event(program, authority, message, key, state["head"], now)
    if "originals" in program:
        origin = originals.verify(program, authority, task, ctx, message["body"], now)
        require(authority.get("events", state["head"])["origin"] == origin, "ORIGINAL_RECEIPT")
        if step.endswith("_BIND"):
            ctx["original_selection"] = origin["selection"]
        state["original_chain"] = digest([state["original_chain"], state["head"], origin])
        message = dict(message, origin=origin)
    if step == "SHADOW_COMMIT":
        store.claim(db, key, "event", event["observation"]["body"]["market"]["source"])
    if step == "SHADOW_OUTCOME":
        store.claim(db, key, "manifest", event["outcome"]["body"]["manifest"])
    if step == "PAPER_EVENT":
        event = review.extend(event, ctx)
        events = event["prefix"] if event["kind"] != "END" else event["tape"]["body"]["events"]
        refs = event["archive"]
        old = ctx.get("archive", [])
        previous = ctx.get("prefix", [])
        require(len(events) == len(old) + 1 and events[:-1] == previous, "PREFIX")
        last = events[-1]
        mode = {"OPEN": "POINT", "HOLD": "POINT", "EXIT": "CAPTURE", "END": "END"}
        require(
            event["kind"] == mode[last["kind"]] and (last["kind"] == "OPEN") == (not old), "EVENT"
        )
        require(
            not previous or effect.ns(previous[-1]["at"]) <= effect.ns(last["known"]), "SEQUENCE"
        )
        if event["kind"] != "END":
            require(
                now
                < effect.ns(last["at"])
                <= effect.ns(ctx["native"]["body"]["test_terms"]["end"]),
                "FILL_DEADLINE",
            )
            state["pending"] = effect.ns(last["at"])
        ctx["prefix"] = events
        store.claim(db, key, "event", last["source"])
        store.claim(
            db,
            key,
            "market",
            digest(
                [
                    plan["body"]["request"]["instrument"],
                    last["mark_time"],
                    last["book_time"],
                    last["book"],
                    last["mark"],
                ]
            ),
        )
        if event["kind"] == "CAPTURE":
            for row in event["parents"]["prior"]["body"]["arms"]["baseline"]["events"]:
                store.reserve(db, "event", row["source"], key)
        require(old == refs[: len(old)], "ARCHIVE_DRIFT")
        sources.guard(
            events,
            refs,
            ctx,
            review.rule(program, authority, now),
            authority,
            now,
            parent=state["head"],
        )
        for ref in refs[len(old) :]:
            store.claim(db, key, "capture", ref["receipts"])
        ctx["archive"] = refs
    state["step"] = _event(
        ctx, step, event, source, lambda kind, value: store.claim(db, key, kind, value), plan, now
    )
    if "learning" in program and step == "PAPER_EVENT" and event["kind"] == "CAPTURE":
        exit_event = event["prefix"][-1]
        ctx.setdefault("predictions", {})[exit_event["decision"]] = selection.capture(
            program, ctx, exit_event
        )
    if step == "SHADOW_COMMIT":
        state["pending"] = effect.ns(event["observation"]["body"]["case"]["fill_cutoff"])
    if "pending" in state:
        require(registration.time_ns() < state["pending"], "FILL_DEADLINE")
    return message


def _build():
    from hashlib import sha256

    from src.experiments import (
        double_play_study_trust_v1,
        double_play_study_peer_v1,
        double_play_study_paper_v1,
    )

    from scripts.ops.autonomy_control_v1 import (
        originale,
        quelle,
        lieferungen,
        folge,
        termine,
        forschungszeit,
        studien,
        papiermodell,
        messung,
        empfang,
        pruefung,
    )
    from scripts.ops.scheduled_test_slots_v1 import (
        shadow_evidence,
        host,
        journal,
        __main__ as receiver,
    )
    from src.learning.deterministic_decision_outcome_v0 import current_decision_consumer_v1
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
        bundle_verifier_v1,
    )

    modules = (
        originals,
        originals.provenance,
        originals.frames,
        originals.timing,
        messung,
        messung.m,
        messung.m.supplier,
        host,
        journal,
        receiver,
        empfang,
        pruefung,
        shadow_evidence,
        current_decision_consumer_v1,
        bundle_verifier_v1,
        originale,
        quelle,
        lieferungen,
        folge,
        termine,
        forschungszeit,
        studien,
        papiermodell,
        sources.ranked,
        sources.ranked.archive,
        sources.ranked.market,
        sources.ranked.ranked,
        double_play_study_trust_v1,
        double_play_study_peer_v1,
        double_play_study_paper_v1,
        selection,
        research,
        research.evidence,
        succession,
        selection.training,
        selection.training.online,
        selection.training.attention,
        selection.training.attention.memory,
        selection.training.replay,
        store,
        sources,
        review,
        criteria,
        criteria.economics,
        criteria.economics.support,
        effect,
    )
    return digest(
        [
            study.implementation(),
            *[
                sha256(Path(f).read_bytes()).hexdigest()
                for f in [__file__, *(m.__file__ for m in modules)]
            ],
        ]
    )


def _view(program, state, panel, now):
    return dict(
        head=state["head"],
        action=state["action"],
        task=_next(program, panel["body"]["plan"], state, now),
        authenticated=state["trust"] is not None,
        witness_before_ns=state.get("pending") if state["step"] not in CLOSED else None,
        **{k: state[k] for k in ("comparison", "preflight", "research", "diagnosis") if k in state},
        context=state["context"],
        receipt=panel,
        step=state["step"],
        sequence=state["sequence"],
        training_allowed=False,
        productive_apply_authorized=False,
        authority="NONE",
    )


def _resume(db, key, loop):
    state = store.latest(db, key)
    panel = loop._panel_read(db, key)
    if state is None:
        require(panel is None, "ORPHAN")
    else:
        require(
            state["build"] == _build() and panel and panel["sha256"] == state["panel"], "RESUME"
        )
    return state, panel


def _conclusion(db, program, panel, state, record=None):
    rows = []
    if "learning" in program:
        rows = selection.history(db, digest(program))
        if record and "peer" in record:
            rows.append(record["record"]["comparison"])
    return research.conclude(
        program,
        panel["body"]["plan"],
        panel["body"]["result"],
        rows,
        state["action"],
        state.get("comparison"),
        state["trust"] is not None,
        interruption=state.get("interruption"),
    )


def research_readback(db, program, expected, trust):
    from src.experiments import double_play_economic_loop_v1 as loop

    state, panel = _resume(db, digest(program), loop)
    require(
        trust
        and state
        and state["head"] == expected
        and state["trust"] == trust
        and state["step"] in CLOSED,
        "RESEARCH_HEAD",
    )
    report = _conclusion(db, program, panel, state)
    require(state.get("research") == report, "RESEARCH_READBACK")
    return report, state["at_ns"]


def _check_parent(db, program, authority, trust):
    link = program["research_parent"]
    old = read(authority.get("programs", link["study"]), link["study"])
    originals.successor(old, program)
    originals.audit(db, old, authority)
    report, at = research_readback(db, old, link["head"], trust)
    require(
        at < program["request"]["issued_ns"] and link == research.parent(old, link["head"], report),
        "RESEARCH_PARENT",
    )
    draft = {k: v for k, v in program.items() if k not in ("learning", "research_parent")}
    research.reformulate(old, report, draft)
    require(
        program.get("purpose", "ECONOMIC") == "ECONOMIC"
        and (("learning" in program) == ("learning" in old))
        and (
            ("predecessor" in program.get("learning", {}))
            == (report["body"]["disposition"] == "REPLICATE")
        ),
        "RESEARCH_FOLLOWUP",
    )
    if report["body"]["disposition"] == "REPLICATE":
        require(program["learning"]["predecessor"]["study"] == link["study"], "RESEARCH_PARENT")


def successor(db, program, expected, trust):
    """Verify once during registration, outside the prospective fill deadline."""
    from src.experiments import double_play_economic_loop_v1 as loop

    key = digest(program)
    state, panel = _resume(db, key, loop)
    require(
        trust
        and state
        and state["head"] == expected
        and state["trust"] == trust
        and state["step"] == "DONE"
        and "learning" in program,
        "RESEARCH_HEAD",
    )
    # Includes deterministic reconstruction of the selection against the sealed panel.
    report = _conclusion(db, program, panel, state)
    require(state.get("research") == report, "RESEARCH_READBACK")
    require(report["body"]["disposition"] == "REPLICATE", "RESEARCH_CLOSED")
    require(
        not db.execute(
            "SELECT 1 FROM used_v1 WHERE kind='replication' AND value=?", (key,)
        ).fetchone(),
        "REPLICATION_USED",
    )
    return selection.proposal(key, expected, state["at_ns"], state["comparison"])


def current(root, *, program, trusted, directory=None):
    """Read the last committed checkpoint after reconnect, including a lost response."""
    from src.experiments import double_play_economic_loop_v1 as loop

    p = read(program, trusted)
    with store.locked(root) as db:
        state, panel = _resume(db, trusted, loop)
        require(state is not None, "EMPTY")
        if "originals" in p:
            require(directory and directory.identity == state["trust"], "TRUST")
            originals.audit(db, p, directory)
        return _view(p, state, panel, registration.time_ns())


def tick(root, expected, *, program, trusted, authority, feed, source=None):
    from src.experiments import double_play_economic_loop_v1 as loop

    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

    if source is None:
        require(isinstance(authority, VerifiedDirectory), "AUTHENTICATION")
        from scripts.ops.prepare_double_play_preregistration_v1 import source
    else:
        require(not isinstance(authority, VerifiedDirectory), "SOURCE_OVERRIDE")
    p = read(program, trusted)
    require(
        all(
            not (Path(root).is_relative_to(v) or v.is_relative_to(Path(root)))
            for v in (authority.owner, authority.receiver, authority.inbox)
        ),
        "STORE_LOCATION",
    )
    store.require_capacity(root)
    with store.locked(root) as db:
        state, panel = _resume(db, trusted, loop)
        now = registration.time_ns()
        require(expected == (state and state["head"]), "STALE")
        trust = getattr(authority, "identity", None)
        require(not state or state["trust"] == trust, "TRUST_CHANGED")
        store.audit_others(db, trusted)
        if "originals" in p and state:
            originals.audit(db, p, authority)
        old = None
        if state is None:
            plan = _setup(p, source, authority, now)
            preflight = research.preflight(plan, p)
            if "research_parent" in p:
                _check_parent(db, p, authority, trust)
                succession.register(db, p, authority, registration.time_ns())
            if "predecessor" in p.get("learning", {}):
                require(
                    preflight["body"]["decision"] == "ELIGIBLE_FOR_REVIEW", "REPLICATION_DESIGN"
                )
            if preflight["body"]["decision"] == "REPLAN":
                # No run, family or independent partition is spent on a rejected design.
                result = criteria.advance(plan, trusted=plan["sha256"])
                panel = loop._panel_append(db, trusted, plan, now, None, result)
                state = dict(
                    build=_build(),
                    trust=trust,
                    step="STOP",
                    registered_ns=now,
                    block=0,
                    context={},
                    panel=panel["sha256"],
                    action="REPLAN",
                    preflight=preflight,
                )
                state["research"] = _conclusion(db, p, panel, state)
                state = store.append(
                    db, trusted, state, dict(program=program, preflight=preflight), now
                )
                return _view(p, state, panel, now)
            store.claim(db, trusted, "family", p["family"])
            if "research_parent" in p:
                store.claim(db, trusted, "followup", p["research_parent"]["report"])
            if "learning" in p:
                if "predecessor" in p["learning"]:
                    prior = p["learning"]["predecessor"]
                    predecessor = read(authority.get("programs", prior["study"]), prior["study"])
                    originals.successor(predecessor, p)
                    originals.audit(db, predecessor, authority)
                    require(
                        trust
                        and prior == successor(db, predecessor, prior["head"], trust)
                        and prior["status"] == "RESEARCH_PROPOSAL"
                        and prior["known_ns"] < p["request"]["issued_ns"]
                        and predecessor["source"] == p["source"]
                        and predecessor["request"]["risk_policy"] == p["request"]["risk_policy"]
                        and predecessor["request"]["regimes"] == p["request"]["regimes"]
                        and research.policy_id(predecessor["request"])
                        == research.policy_id(p["request"])
                        and research.fresh(predecessor, p)
                        and prior["models"] == p["learning"]["models"]["sha256"],
                        "PREDECESSOR",
                    )
                    store.claim(db, trusted, "replication", prior["study"])
                cohort = p["learning"]["models"]["body"]
                for run in cohort["runs"]:
                    store.reserve(db, "run", run, trusted)
                for value in [cohort["training"], *cohort["groups"]]:
                    store.reserve(db, "partition", value, trusted)
            for item in p["development"]["body"]["completed"].values():
                store.reserve(db, "run", item["run"], trusted)
            for part in (
                p["train"],
                p["validation"],
                *p["development"]["body"]["spec"]["windows"].values(),
                *p["request"]["history"],
            ):
                for v in [part["data"], *part["groups"]]:
                    store.reserve(db, "partition", v, trusted)
            for i, w in enumerate(p["request"]["windows"]):
                for window in (p["calendar"][i]["shadow"], w):
                    for value in (window["data"], *window["groups"]):
                        store.claim(db, trusted, "partition", value)
            require(registration.time_ns() < p["calendar"][0]["shadow"]["start_ns"], "LATE")
            result = criteria.advance(plan, trusted=plan["sha256"])
            panel = loop._panel_append(db, trusted, plan, now, None, result)
            state = dict(
                build=_build(),
                trust=trust,
                step="REGISTER",
                preflight=preflight,
                registered_ns=now,
                block=0,
                context={},
                panel=panel["sha256"],
                action=result["body"]["next_step"],
            )
            record = dict(
                program=program,
                rule=review.rule(p, authority, now),
                guarantee=authority.get("guarantees", review.rule(p, authority, now)["guarantee"]),
            )
        else:
            if state["step"] in CLOSED:
                return _view(p, state, panel, now)
            require(now >= state["at_ns"], "CLOCK")
            plan = panel["body"]["plan"]
            old = deepcopy(state)
            state.pop("preflight", None)
            attempt = {}

            def receive(task, context):
                # The verified inbox reads only the task head. Preserve full
                # defensive copies for every custom receiver.
                inbox = (
                    getattr(feed, "__self__", None) is authority
                    and getattr(feed, "__func__", None) is VerifiedDirectory.feed
                )
                message = feed(task, None if inbox else deepcopy(context))
                if message is not None:
                    attempt["message"] = digest(message)
                return message

            db.execute("SAVEPOINT step")
            try:
                require(digest(source()) == p["source"], "SOURCE_CHANGED")
                rule = review.rule(p, authority, now)
                sources.recheck(p, plan, rule, authority, now)
                record = _transition(
                    db, trusted, p, plan, state, source, authority, receive, now, loop
                )
                if record is None:
                    return _view(p, old, panel, now)
                end = registration.time_ns()
                require(end >= now, "CLOCK")
                if not state["action"].startswith("MISSED_"):
                    require(end < _next(p, plan, old, now)["end_ns"], "LATE")
                    review.rule(p, authority, end)
                if state["step"] not in CLOSED and "pending" in state:
                    require(end < state["pending"], "FILL_DEADLINE")
                now = end
            except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, OSError) as exc:
                db.execute("ROLLBACK TO step")
                state = old
                reason = (
                    str(exc)
                    if isinstance(exc, ValueError) and re.fullmatch("[A-Z0-9_]+", str(exc))
                    else type(exc).__name__
                )
                record = dict(failed=state["step"], reason=reason, rejected=attempt)
                _finish(state, "INVALID_" + reason)
            if state["panel"] != panel["sha256"]:
                panel = loop._panel_read(db, trusted)
        if "originals" in p and not old:
            state["original_chain"] = digest([p["originals"]["schema"], trusted, trust])
        if trust is not None and state["step"] != "STOP":
            record = dict(record, contract_provenance=authority.provenance)
        if state["step"] in CLOSED:
            state["research"] = _conclusion(db, p, panel, state, record)
        state = store.append(
            db,
            trusted,
            state,
            record,
            now,
            previous=old,
            close_block=bool(old and old["step"] == "REVIEW" and "peer" in record),
        )
        if old is None:
            require(
                research.evidence.before_start(
                    registration.time_ns(),
                    p["request"]["embargo_ns"],
                    p["calendar"][0]["shadow"]["start_ns"],
                ),
                "LATE",
            )
        return _view(p, state, panel, now)


def expire_revision(root, key, expected, directory):
    """Close only an expired task of the original build. Never consume a late message."""
    from src.experiments import double_play_economic_loop_v1 as loop
    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory
    from src.experiments.double_play_study_paper_v1 import diagnosis

    require(isinstance(directory, VerifiedDirectory), "AUTHENTICATION")
    store.require_capacity(root)
    with store.locked(root) as db:
        state, panel = _resume(db, key, loop)
        require(state and state["head"] == expected and state["step"] not in CLOSED, "STALE")
        require(state["trust"] == directory.identity, "TRUST_CHANGED")
        store.audit_others(db, key)
        initial, _ = store.last_message(db, key, 1)
        p = read(initial["program"], key)
        now = registration.time_ns()
        task = _next(p, panel["body"]["plan"], state, now)
        require(now >= max(state["at_ns"], task["end_ns"]), "NOT_EXPIRED")
        cause = dict(
            code="MAIN_REVISION_MISMATCH",
            component="SCHEDULE",
            phase=state["step"],
            parent=expected,
            at_ns=now,
            end_ns=task["end_ns"],
            remedy="REVIEW_ORIGINAL_WINDOW",
            authority="NONE",
        )
        try:
            review.rule(p, directory, now)
        except (ValueError, TypeError, LookupError, OSError) as exc:
            cause["coverage"] = diagnosis(exc, state["step"])["code"]
        record = dict(failed=state["step"], reason=cause["code"], diagnosis=cause)
        state["diagnosis"] = cause
        _expire(directory, key, p, state, task, now)
        state["research"] = _conclusion(db, p, panel, state, record)
        store.append(db, key, state, record, now)


def abort(root, key, expected, reason, *, diagnosis=None):
    """Persist an observation gap without changing the Paper host or its position."""
    from src.experiments import double_play_economic_loop_v1 as loop

    with store.locked(root) as db:
        state, panel = _resume(db, key, loop)
        require(state and state["head"] == expected, "STALE")
        if state["step"] not in CLOSED:
            require(state["step"] in ("PAPER_EVENT", "REVIEW"), "ABORT_STAGE")
            record = dict(failed=state["step"], reason=reason)
            if diagnosis is not None:
                record["diagnosis"] = state["diagnosis"] = dict(diagnosis, parent=expected)
            _finish(state, "INVALID_" + reason)
            initial, _ = store.last_message(db, key, 1)
            p = read(initial["program"], key)
            state["research"] = _conclusion(db, p, panel, state, record)
            store.append(db, key, state, record, registration.time_ns())
