"""Bounded offline handoff from a qualified MA trial to a measured successor.

The caller supplies a precommitted research mandate and a public input reader.
No daemon, transport, slot start, training, promotion or trading authority.
"""

from dataclasses import dataclass, replace
import json
import math
from pathlib import Path

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_trial_cycle_v1 as trial
from scripts.ops import offline_trial_meta_b_v1 as meta_b
from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as dg, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, sealed, read
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_candidate_return_v1 as answers
from src.learning import stunde_null_master_v1 as master
from src.learning import stunde_null_recovery_v1 as recovery
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

VERSION = "stunde_null_handoff.v1"
_safe, _utc, _z = shadow._safe, shadow._utc, shadow.core._z
MINUTE = shadow.MINUTE
LIMITS = dict(authority="NONE", economic_acceptance=False, productive_apply_authorized=False)


def _require(ok, reason):
    if not ok:
        raise ValueError("S4_HANDOFF_" + reason)


def _now():
    return _utc(shadow._clock())


@dataclass(frozen=True)
class Handoff:
    mandate: dict
    trusted: str
    search: object
    observe: object
    veto: object


def mandate(
    *, source, parent, first_close, second_close, tolerance, search, slot, roles_pin, meta_at=None
):
    """The search, extra budget and both time grids are approved together, before A."""
    return sealed(
        dict(
            schema=VERSION,
            source=source,
            parent=parent,
            first_close=first_close,
            second_close=second_close,
            tolerance=tolerance,
            slot=slot,
            roles=roles_pin,
            search=dg(answers.plain(search)),
            meta_at=meta_at,
            budget=1,
            **LIMITS,
        )
    )


def _guard(h):
    _require(h.veto() is False, "VETO")
    attribution._offline()
    _require(read(h.mandate, h.trusted)["search"] == dg(answers.plain(h.search)), "SEARCH_CHANGED")


def _workspace(work, h):
    _guard(h)
    _require(
        work.resolve() == work
        and work.is_dir()
        and not work.is_relative_to(Path.home() / ".local/state/peak_trade"),
        "OFFLINE_COPY",
    )
    require_nonlive_write_paths_v1(work)
    reject_reserved_learning_target(work, directory=True)
    return _safe(work, "stunde-null-handoff")


def _contract(h, source, parent, count):
    _guard(h)
    c = read(h.mandate, h.trusted)
    _require(
        h.mandate
        == mandate(
            source=source,
            parent=parent,
            first_close=c["first_close"],
            second_close=c["second_close"],
            tolerance=c["tolerance"],
            search=h.search,
            slot=c["slot"],
            roles_pin=c["roles"],
            meta_at=c["meta_at"],
        )
        and pin(parent)
        and pin(c["roles"])
        and type(c["slot"]) is int
        and c["slot"] in (1, 2, 4, 5)
        and type(c["tolerance"]) in (int, float)
        and math.isfinite(c["tolerance"])
        and c["tolerance"] >= 0
        and type(h.search.budget) is int
        and h.search.budget == 1
        and h.search.strategy_family == "ma_crossover"
        and not h.search.failure_records
        and not h.search.meta_learning_signals
        and not h.search.meta_learning_identity,
        "MANDATE",
    )
    first, second = map(_utc, (c["first_close"], c["second_close"]))
    _require(
        type(count) is int
        and count > 0
        and first.floor("min") == first
        and second.floor("min") == second
        and first + count * MINUTE < _utc(h.search.created_at) < second - MINUTE,
        "WINDOWS",
    )
    if source == trial.SOURCE:
        _require(
            first + count * MINUTE < _utc(c["meta_at"]) < _utc(h.search.created_at), "META_TIME"
        )
    else:
        _require(c["meta_at"] is None, "SCHEDULED_SCOPE")
    return c


def _save(h, root, name, obj):
    _guard(h)
    trial.store.save(_safe(root, name), obj)


def _state(h, status, *, wake=None, **details):
    return dict(
        schema=VERSION,
        mandate=h.trusted,
        status=status,
        wake=None if wake is None else _z(wake),
        **details,
        **LIMITS,
    )


def _start(h, root, plan):
    receipt = dict(mandate=h.trusted, plan=dg(plan), **LIMITS)
    _save(h, root, "first.json", receipt)
    return _state(h, "REGISTERED", wake=_utc(plan["first_close"]), plan=dg(plan))


def _observe(h, plan, close):
    _guard(h)
    requested = _now()
    _require(close <= requested < close + MINUTE, "OBSERVATION_TIME")
    responses = h.observe(native=plan["native"], underlying=plan["underlying"], close=_z(close))
    received = _now()
    _guard(h)
    _require(requested <= received < close + MINUTE, "LATE")
    return dict(
        plan=dg(plan),
        close=_z(close),
        requested=_z(requested),
        received=_z(received),
        responses=responses,
    )


def _record(work, event):
    return shadow.record_minute(
        work,
        close=event["close"],
        requested=event["requested"],
        received=event["received"],
        responses=event["responses"],
        expected_plan=event["plan"],
    )


def _collect(h, root, work, plan, phase, *, deliver=None):
    """One due minute only. Never catch up by fetching a historical candle."""
    base = _safe(work, "candidate-shadow")
    _require(read_v1(_safe(base, "plan.json")) == plan, "CHANGED_PLAN")
    now = _now()
    first = _utc(plan["first_close"])
    pins, funding = shadow.minute_prefix(base, plan, now)
    close = first + len(pins) * MINUTE
    checkpoints = _safe(root, phase)
    # Each committed receipt names its predecessor. Recover at most one row whose
    # native write succeeded before its acknowledgement was published.
    stored = set(checkpoints.iterdir()) if checkpoints.exists() else set()
    parent = dg(plan)
    for i, proof in enumerate(pins):
        name = f"{phase}/{i}.json"
        path = _safe(root, name)
        receipt = dict(parent=parent, minute=proof, number=i, mandate=h.trusted)
        if path not in stored:
            _require(i + 1 == len(pins) and not stored, "ACK_GAP")
            row = read_v1(_safe(base, f"observations/{(first + i * MINUTE).value}.json"))
            _require(
                read_v1(_safe(root, f"{phase}-intent/{i}.json"))
                == dict(
                    parent=parent,
                    event={k: v for k, v in row.items() if k != "recorded"},
                    mandate=h.trusted,
                ),
                "INTENT",
            )
            _save(h, root, name, receipt)
        else:
            stored.remove(path)
            _require(read_v1(path) == receipt, "ACK")
        parent = dg(receipt)
    _require(not stored, "ORPHAN_ACK")
    _require(
        len(pins) == plan["count"] or not _safe(root, phase + "-tape.json").exists(), "EARLY_TAPE"
    )
    expired = shadow._expiry(base, plan, pins, now)
    if expired:
        _save(h, base, "expired.json", expired)
        return _state(h, "EXPIRED", phase=phase, missing=expired["missing"], plan=dg(plan)), pins
    if len(pins) < plan["count"]:
        if now < close:
            return _state(h, "WAIT_CLOSE", phase=phase, wake=close, minutes=len(pins)), pins
        name = f"{phase}-intent/{len(pins)}.json"
        staged = _safe(root, name)
        event = read_v1(staged)["event"] if staged.exists() else _observe(h, plan, close)
        _require(set(event) == {"close", "plan", "requested", "received", "responses"}, "EVENT")
        shadow._funding(
            funding, close, shadow._minute(plan, close, dict(event, recorded=shadow._clock()))
        )
        _save(h, root, name, dict(parent=parent, event=event, mandate=h.trusted))
        if deliver is None:
            proof = _record(work, event)
        else:
            ack = deliver(pins, event)
            _require(
                ack["plan"] == dg(plan)
                and len(ack["prefix"]) == len(pins) + 1
                and ack["prefix"][:-1] == pins,
                "REPLY",
            )
            proof = ack["prefix"][-1]
        row = read_v1(_safe(base, f"observations/{close.value}.json"))
        _require(dg(row) == proof and row == dict(event, recorded=row["recorded"]), "READBACK")
        _save(
            h,
            root,
            f"{phase}/{len(pins)}.json",
            dict(parent=parent, minute=proof, number=len(pins), mandate=h.trusted),
        )
        pins.append(proof)
        if len(pins) < plan["count"]:
            return _state(h, "RECEIVED", phase=phase, wake=close + MINUTE, minutes=len(pins)), pins
        close += MINUTE
    _save(h, root, phase + "-tape.json", dict(plan=dg(plan), tape=dg(pins), mandate=h.trusted))
    if _now() < close:
        return _state(h, "WAIT_SETTLEMENT", phase=phase, wake=close, minutes=len(pins)), pins
    return None, pins


def _measure(bars, plan, measurement, parameters):
    """Same engine, costs, equity origin and observation grid for both arms."""
    owner = trial.native
    cfg = json.loads(
        (
            master.history.ROOT / "config/research/github_scheduled_offline_research_v1.json"
        ).read_bytes()
    )["engine"]
    cfg["economic_evaluation_v1"]["strategy_params"] = parameters
    profile = (
        owner.load_profile_binding_from_cfg(cfg)
        if owner.dataset_admissibility_binding_requested(cfg)
        else None
    )
    run = owner.run_mv2_research_backtest_wiring_v1(
        bars,
        strategy_id="ma_crossover",
        cfg=cfg,
        instrument_id=plan["instrument"],
        profile_binding=profile,
        step29l_instrument_admission_mode=measurement["instrument_admission_mode"],
    )
    (original,) = (row for row in measurement["runs"] if row["split"] == "holdout")
    eq = run.backtest_result.equity_curve
    charged = run.effective_cost_config.config_digest
    _require(
        run.strategy_signal_provenance.to_dict()["effective_strategy_params"] == parameters
        and charged == original["cost_binding"]["config_digest"]
        and len(bars) == plan["count"]
        and eq.index.equals(bars.index.insert(0, bars.index[0]))
        and eq.iloc[0] == original["equity"][0]["value"] == cfg["backtest"]["initial_cash"]
        and all(math.isfinite(x) and x > 0 for x in eq),
        "ENGINE",
    )
    return dict(
        parameters=parameters,
        costs=charged,
        equity=dg(list(map(float, eq))),
        signals=run.backtest_engine_signal_digest,
        observed=float((eq.iloc[-1] - eq.iloc[0]) / eq.iloc[0]),
    )


def _lineage(h, plan, ready, proposal, follow, actual, pair):
    """Use the original search identity only as lineage, never as the new observation."""
    c = read(h.mandate, h.trusted)
    body = read(proposal, proposal["sha256"])
    first = dg(plan)
    answer = dg(ready)
    search = proposal["sha256"]
    meta_routes = {}
    if pair is not None:
        current = pair["with_reply"]["feedback"]
        meta_routes = {
            "REPO-7241-META-OPT": dict(
                source=answer,
                owner="SL11",
                meaning="UPDATED_META_INPUT",
                plan=pair["plan"],
                meta_at=c["meta_at"],
                binding=dg(current["meta_input_binding"]),
                search=dg(current["next_search_record"]),
            ),
            "FRAGE-Z02": dict(
                source=follow["search"],
                owner="OPT",
                meaning="CHOICE_CONTRAST",
                control=dg(pair["control"]),
                prior=dg(pair["without_reply"]["feedback"]["next_search_record"]),
                priorities_changed=pair["priorities_changed_by_reply"],
                changed_by_meta=pair["changed_by_meta"],
                changed_by_reply=pair["changed_by_reply"],
                selected=pair["selected"],
                result=dg(pair),
            ),
        }
    return sealed(
        dict(
            schema=VERSION,
            register=master.start.REGISTER,
            mandate=h.trusted,
            slot=c["slot"],
            roles=c["roles"],
            source=c["source"],
            instrument=follow["instrument"],
            native=follow["native"],
            **LIMITS,
            routes={
                "FRAGE-R06": dict(
                    source=c["parent"],
                    owner="09a",
                    meaning="QUALIFIED_SHADOW_ONLY",
                    plan=first,
                    experiment=ready["experiment"],
                    registered=plan["registered"],
                    first_close=plan["first_close"],
                ),
                "FRAGE-R07": dict(
                    source=first,
                    owner="09b",
                    meaning="SL07_EXPECTED_VS_OBSERVED",
                    measurement=ready["candidate_shadow_evidence"],
                    answer=answer,
                    known=ready["known"],
                    verdict=ready["disposition"],
                    comparison=body["comparison"],
                ),
                "FRAGE-R08": dict(
                    source=answer,
                    owner="09b",
                    meaning="QUESTION_READ_OFFLINE",
                    question=ready["next_question"],
                    failure=ready["failure"],
                    gap=ready["gap"],
                    cutoff=h.search.created_at,
                    request=c["search"],
                    proposal=search,
                    selection_changed=body["selection_changed"],
                ),
                **meta_routes,
                "FG-26-OPT": dict(
                    source=follow["meta"] or search,
                    owner="MA_RESEARCH",
                    meaning="NEW_PAIRED_OBSERVATION",
                    plan=dg(follow),
                    registered=follow["registered"],
                    first_close=follow["first_close"],
                    reference=follow["original"],
                    variant=follow["variant"],
                    tape=actual["tape"],
                    observation=actual["observation"],
                    measurement=dg(actual),
                    known=actual["known"],
                    unit=actual["unit"],
                    difference=actual["difference"],
                ),
            },
        )
    )


def _successor(h, root, plan, ready, proposal, measurement, pair=None):
    """The independent mandate owns this measurement. The diagnostic has no grant."""
    result = read(proposal, proposal["sha256"])
    hypothesis = result["hypothesis"]
    choice = result["with_failure"] or result["control"]
    c = read(h.mandate, h.trusted)
    _require(
        result["schema"] == answers.VERSION
        and result["authority"] == "NONE"
        and result["registration_allowed"]
        is result["training_allowed"]
        is result["productive_apply_authorized"]
        is False
        and result["control"]["status"] == "ALREADY_MEASURED"
        and hypothesis["requires_new_window"] is True
        and hypothesis["target"] == result["comparison"]["unit"]
        and measurement["instrument_id"] == plan["question"]["instrument"]
        and hypothesis["original"] == ready["experiment"] == measurement["experiment_id"]
        and hypothesis["native"] == plan["native"]
        and hypothesis["minutes"] == plan["count"]
        and result["comparison"]["gap"] == ready["gap"]
        and result["comparison"]["failure"] == ready["failure"]
        and result["question"]["receipt"]["status"] == "READ_OFFLINE"
        and ready["plan"] == dg(plan)
        and hypothesis["proposed"] == choice["selected"]
        and _utc(plan["first_close"]) + plan["count"] * MINUTE
        <= _utc(ready["known"])
        < _utc(h.search.created_at)
        <= _now(),
        "FEEDBACK",
    )
    _save(h, root, "feedback.json", proposal)
    _require((pair is not None) == (c["source"] == trial.SOURCE), "SOURCE")
    if pair is not None:
        # SL03 exclusion and SL11 prioritization are separate comparisons.
        # Only the precommitted updated Meta arm owns the isolated choice.
        guided = pair["with_reply"]["feedback"]["next_search_record"]
        (winner,) = (r for r in guided["candidates"] if r["status"] == "PROPOSED")
        _require(
            pair["ready"] == ready
            and pair["task"]["action"] == ready["next_question"]
            and pair["authority"] == "NONE"
            and pair["registration_allowed"] is False
            and pair["selected"] == winner["experiment_id"]
            and pair["plan"] == read_v1(_safe(root, "meta.json"))["meta"]
            and dg(pair["control"]) == result["control"]["proof"]
            and pair == read_v1(_safe(root.parent, "meta-b/result.json")),
            "META",
        )
        choice = dict(
            selected=pair["selected"], parameters=winner["parameter_region"], proof=dg(guided)
        )
    if choice["selected"] is None:
        return _state(h, "NO_NEW_PROPOSAL", feedback=proposal["sha256"])
    _require(
        pin(choice["selected"])
        and choice["selected"] != ready["experiment"]
        and choice["parameters"] != measurement["parameters"],
        "DUPLICATE",
    )
    work = _safe(root, "successor")
    base = _safe(work, "candidate-shadow")
    path = _safe(base, "plan.json")
    now = _now()
    if not path.exists() and now >= _utc(c["second_close"]) - MINUTE:
        return _state(h, "EXPIRED", phase="B", missing="REGISTRATION")
    if path.exists():
        _require(_safe(root, "second.json").is_file(), "UNOWNED")
    intent = _safe(root, "second.json")
    registered = read_v1(intent)["registered"] if intent.exists() else _z(now)
    _require(
        _utc(h.search.created_at) <= _utc(registered) <= now
        and _utc(registered) < _utc(c["second_close"]) - MINUTE,
        "SECOND_CLOCK",
    )
    follow = dict(
        schema=VERSION,
        mandate=h.trusted,
        first=dg(plan),
        answer=dg(ready),
        proposal=proposal["sha256"],
        search=choice["proof"],
        meta=dg(pair) if pair is not None else None,
        original=ready["experiment"],
        variant=choice["selected"],
        reference=measurement["parameters"],
        parameters=choice["parameters"],
        native=plan["native"],
        instrument=plan["question"]["instrument"],
        underlying=plan["underlying"],
        count=plan["count"],
        first_close=c["second_close"],
        registered=registered,
        unit=hypothesis["target"],
        **LIMITS,
    )
    _save(h, root, "second.json", follow)
    if not path.exists():
        _require(not base.exists() or not any(base.iterdir()), "PREEXISTING")
        _save(h, base, "plan.json", follow)
        return _state(h, "FOLLOWUP_REGISTERED", wake=_utc(follow["first_close"]), plan=dg(follow))
    wait, pins = _collect(h, root, work, follow, "B")
    if wait:
        return wait
    bars, tape, received = shadow._frame(base, follow)
    _require(tape == dg(pins), "TAPE")
    _guard(h)
    _require(
        read_v1(_safe(root.parent, "candidate-shadow/ready.json")) == ready
        and read_v1(_safe(root.parent, "candidate-shadow/plan.json")) == plan
        and read_v1(_safe(root, "feedback.json")) == proposal
        and read_v1(_safe(root, "mandate.json")) == h.mandate,
        "PARENT",
    )
    control = _measure(bars, follow, measurement, follow["reference"])
    changed = _measure(bars, follow, measurement, follow["parameters"])
    receipt = _safe(root, "measurement.json")
    known = read_v1(receipt)["known"] if receipt.exists() else _z(_now())
    _require(
        _utc(received)
        < _utc(follow["first_close"]) + follow["count"] * MINUTE
        <= _utc(known)
        <= _now(),
        "KNOWLEDGE",
    )
    observed = dict(
        plan=dg(follow),
        tape=tape,
        received=received,
        known=known,
        observation=dg([dg(follow), tape]),
        unit=follow["unit"],
        reference=control,
        proposed=changed,
        difference=changed["observed"] - control["observed"],
        **LIMITS,
    )
    _save(h, root, "measurement.json", observed)
    actual = read_v1(receipt)
    _require(actual == observed, "MEASUREMENT")
    trace = _lineage(h, plan, ready, proposal, follow, actual, pair)
    _save(h, root, "lineage.json", trace)
    _require(read_v1(_safe(root, "lineage.json")) == trace, "LINEAGE")
    return _state(
        h,
        "MEASURED",
        lineage=trace["sha256"],
        first=dg(plan),
        gap=ready["gap"],
        failure=ready["failure"],
        question=hypothesis["action"],
        proposal=proposal["sha256"],
        variant=follow["variant"],
        measurement=actual,
    )


def _contrast_pin(plan, ready, archive, search):
    return dg(dict(plan=dg(plan), archive=archive, answer=dg(ready), request=answers.plain(search)))


def _isolated_answer(h, root, work, chain, plan, pins, frozen):
    base = _safe(work, "candidate-shadow")
    order = read_v1(_safe(work, "order.json"))
    _guard(h)
    _require(
        order["qualification"]
        == read(h.mandate, h.trusted)["parent"]
        == dg(read_v1(_safe(work, "qualification.json")))
        and trial.dispatch(root, order, trusted=dg(order)) == plan,
        "ORIGIN",
    )
    answer = trial.supply(root, [], trusted_order=dg(order), trusted_rows=pins, as_of=_z(_now()))
    ready = answer["ready"]
    _require(
        answer["status"] == "VERIFIED"
        and ready == read_v1(_safe(base, "ready.json"))
        and answer["task"]["action"] == ready["next_question"],
        "FIRST_RESULT",
    )
    if _now() < _utc(h.search.created_at):
        return _state(h, "WAIT_SEARCH", wake=_utc(h.search.created_at)), None
    ids = {m["experiment_id"]: m["artifact"] for m in chain["measurements"]}
    archive = trial.NativeResearchExecutionArchiveV1(_safe(work, "native"))
    units = []
    measurement = None
    for eid, key in ids.items():
        executed, m = archive._read_packet(key)
        unit = executed.next_meta_input
        _require(
            m["experiment_id"] == eid == unit.research_loop_record["selected_experiment_id"],
            "ARCHIVE",
        )
        if eid == ready["experiment"]:
            measurement = m
            gap = CanonicalRealityGapStoreV1(_safe(base, "gaps")).get(ready["gap"])
            errors = ()
            if ready["failure"]:
                errors = (
                    CanonicalFailureMemoryStoreV1(_safe(base, "failures")).get(ready["failure"]),
                )
            unit = replace(unit, late_gaps=(gap,), late_failures=errors)
        units.append(unit)
    _require(measurement is not None and len(ids) == len(chain["measurements"]), "PRIMARY")
    contrast = answers.contrast(
        plan,
        read_v1(_safe(base, "measurement.json")),
        ready,
        units,
        ids,
        h.search,
        trusted=_contrast_pin(plan, ready, ids, h.search),
    )
    _guard(h)
    pair = meta_b.compare(
        root, h.search, answer, trusted_plan=frozen, trusted_answer=dg(answer), trusted_rows=pins
    )
    return None, (ready, contrast, measurement, pair)


def _continue(h, state, wait):
    if wait is None or state["wake"] is None:
        return False
    _guard(h)
    due = _utc(state["wake"])
    if _now() < due:
        wait(due)
    _guard(h)
    return _now() >= due


def isolated(root, h, *, run, bundle, original, wait=None):
    """Automatic replay from the native isolated qualification. Wait outside all locks."""
    work = trial._root(root)
    folder = _workspace(work, h)
    package = read_v1(_safe(work, "qualification.json"))
    chain = package["chain"]
    primary = chain["research_panel"]["trials"][chain["primary"]]
    n = primary["holdout"]["observations"]
    c = _contract(h, trial.SOURCE, dg(package), n)
    job = read_v1(_safe(work, "job.json"))
    instrument = job["instrument"]
    native = instrument.split(":")[-1].upper()
    _require(
        chain["source"] == trial.SOURCE
        and chain["job"] == dg(job)
        and job["source"] == trial.SOURCE
        and job["authority"] == "NONE"
        and package["decision"] == trial.trial_decision(chain, primary, instrument),
        "SOURCE",
    )
    if package["decision"]["status"] != trial.AWAITING:
        return _state(h, "HOLD_RESEARCH", decision=package["decision"])
    scope = dict(
        native=native,
        instrument=instrument,
        git_sha=run.sha,
        slot=c["slot"],
        surface=master.journal.SURFACES[c["slot"]],
    )
    master.roles._roles(bundle, c["roles"], run, scope, _utc(c["first_close"]).value - MINUTE.value)
    _require(
        bundle["body"]["mode"] == "LEARNING"
        and primary["supplemental"]["experiment_identity"]["git_sha"] == run.sha
        and bundle["body"]["shared"]["body"]["cutoff_ns"]
        <= _utc(job["evaluation"]).value
        <= _now().value,
        "ROLE_TIME",
    )
    ids = {m["experiment_id"]: m["artifact"] for m in chain["measurements"]}
    _require(
        answers._search(h.search, ids, primary["experiment_id"])["status"] == "ALREADY_MEASURED",
        "FAMILY",
    )
    base = _safe(work, "candidate-shadow")
    with recovery.exclusive_v1(_safe(folder, ".lock")):
        _guard(h)
        order_path = _safe(work, "order.json")
        if order_path.exists():
            _require(read_v1(_safe(folder, "mandate.json")) == h.mandate, "REBIND")
        else:
            if _now() >= _utc(c["first_close"]) - MINUTE:
                return _state(h, "EXPIRED", phase="A", missing="REGISTRATION")
            _require(not base.exists() or not any(base.iterdir()), "PREEXISTING")
        registered = read_v1(order_path)["registered"] if order_path.exists() else _z(_now())
        _require(_utc(registered) <= _now(), "CLOCK")
        order = trial.instruction(
            root,
            dict(
                registered=registered,
                underlying=products.slot(native).index_id,
                first_close=c["first_close"],
                tolerance=c["tolerance"],
            ),
            trusted_qualification=c["parent"],
        )
        _save(h, folder, "mandate.json", h.mandate)
        plan = trial.dispatch(root, order, trusted=dg(order))
        _guard(h)
        frozen = meta_b.freeze(
            root, original, h.search, trusted_order=dg(order), meta_at=c["meta_at"]
        )
        _save(h, folder, "meta.json", dict(mandate=h.trusted, plan=dg(plan), meta=frozen))
        _start(h, folder, plan)
    second = None
    while True:
        _guard(h)
        with recovery.exclusive_v1(_safe(folder, ".lock")):
            state = None
            if second is not None:
                state, _ = _collect(h, folder, _safe(folder, "successor"), second, "B")
            if state is None:
                # Replay A from the originals before registering B and again at settlement.
                state, pins = _collect(h, folder, work, plan, "A")
                if state is None:
                    state, follow = _isolated_answer(h, root, work, chain, plan, pins, frozen)
                    if follow is not None:
                        state = _successor(h, folder, plan, *follow)
                        if state["wake"] is not None:
                            second = read_v1(_safe(folder, "second.json"))
        if not _continue(h, state, wait):
            return state


def schedule_parent(registration, proof):
    """Pin 09a's original design, qualification, 01a/01b and five role views."""
    return dg(
        dict(
            preflight=registration["preflight_pin"],
            design=registration["design_pin"],
            evidence=proof["trusted"],
            calendar=proof["calendar_pin"],
            baseline=proof["baseline"],
            bundle=proof["bundle_pin"],
        )
    )


def scheduled(run, root, submit, *, handoff, registration, proof):
    """One event in the original intake. submit re-enters the original admission owner."""
    h = handoff
    work = _safe(root, "research")
    folder = _workspace(work, h)
    packet = read_v1(_safe(root, "admitted.json"))
    chain = read_v1(_safe(work, "chain.json"))
    b = packet["binding"]
    _require(b["run"] == run.identity() and "prior_plan" not in registration, "RUN")
    instruction = registration["instruction"]
    (item,) = (
        t
        for t in chain["research_panel"]["trials"]
        if t["experiment_id"] == instruction["experiment_id"]
    )
    c = _contract(
        h, "SCHEDULED_COPY", schedule_parent(registration, proof), item["holdout"]["observations"]
    )
    _require(
        c["slot"] == b["slot"]
        and c["roles"] == proof["bundle_pin"]
        and c["first_close"] == instruction["first_close"]
        and c["tolerance"] == instruction["tolerance"],
        "SCOPE",
    )
    base = _safe(work, "candidate-shadow")
    with recovery.exclusive_v1(_safe(folder, ".lock")):
        _guard(h)
        initial = _safe(folder, "first.json")
        req = dict(registration)
        pins = []
        recovering = not initial.exists() and _safe(base, "plan.json").exists()
        if recovering:
            _require(
                read_v1(_safe(folder, "mandate.json")) == h.mandate
                and {p.name for p in base.iterdir()} == {"plan.json"},
                "UNOWNED",
            )
            plan = read_v1(_safe(base, "plan.json"))
            req["prior_plan"] = dg(plan)
        if initial.exists():
            prior = read_v1(initial)
            _require(prior["mandate"] == h.trusted, "REBIND")
            req["prior_plan"] = prior["plan"]
            plan = read_v1(_safe(base, "plan.json"))
            pins, _ = shadow.minute_prefix(base, plan, _now())
        window = master.next_window(work, packet, chain, req, **proof, prefix=pins)
        duty = window["body"]["duty"]
        _require(
            window["body"]["run"] == run.identity() and window["body"]["attempt"] == run.attempt,
            "SOURCE",
        )
        if duty["status"] == "EXPIRED":
            return _state(h, "EXPIRED", phase="A", missing="REGISTRATION")
        _save(h, folder, "mandate.json", h.mandate)
        if not initial.exists():
            _guard(h)
            answer = submit(req)
            plan = read_v1(_safe(base, "plan.json"))
            _require(
                answer["registration"]["status"] == "REGISTERED"
                and answer["plan"] == answer["registration"]["plan"] == dg(plan),
                "FIRST",
            )
            return _start(h, folder, plan)

        def deliver(prefix, minute):
            _guard(h)
            body = sealed(dict(registration=dg(duty), prefix=prefix, minute=minute))
            return submit(dict(registration=req, delivery=body, trusted=body["sha256"]))

        state, pins = _collect(h, folder, work, plan, "A", deliver=deliver)
        if state is not None:
            return state
        if not _safe(base, "ready.json").is_file():
            ack = deliver(pins, None)
            _require(ack["status"] == "VERIFIED", "SETTLEMENT")
            return _state(h, "WAIT_SEARCH", wake=_utc(h.search.created_at))
        if _now() < _utc(h.search.created_at):
            return _state(h, "WAIT_SEARCH", wake=_utc(h.search.created_at))
        _require(window["body"]["window"]["status"] == "VERIFY_09B", "CONFIRM")
        ready = read_v1(_safe(base, "ready.json"))
        # While B is open, collect its due page before any costly archive replay.
        second = _safe(folder, "successor")
        path = _safe(second, "candidate-shadow/plan.json")
        if path.exists():
            follow = read_v1(path)
            _require(
                follow == read_v1(_safe(folder, "second.json"))
                and follow["mandate"] == h.trusted
                and follow["first"] == dg(plan)
                and follow["answer"] == dg(ready)
                and follow["first_close"] == c["second_close"]
                and follow["native"] == plan["native"]
                and follow["underlying"] == plan["underlying"]
                and follow["count"] == plan["count"]
                and follow["proposal"] == read_v1(_safe(folder, "feedback.json"))["sha256"],
                "SECOND",
            )
            pending, _ = _collect(h, folder, second, follow, "B")
            if pending:
                return pending
        ids = {m["experiment_id"]: m["artifact_id"] for m in chain["measurements"]}
        trusted = _contrast_pin(plan, ready, ids, h.search)
        _guard(h)
        receipt = submit(dict(registration=req, search=h.search, trusted=trusted))
        _require(receipt["result"] == ready and receipt["status"] == "VERIFIED", "SEARCH")
        archive = trial.NativeResearchExecutionArchiveV1(
            _safe(work, "offline-ddo-research/" + chain["learning_digest"] + "/native-archive")
        )
        _, measurement = archive._read_packet(ids[duty["experiment"]])
        return _successor(h, folder, plan, ready, receipt["contrast"], measurement)


def project(raw, report, *, report_pin):
    """Keep the isolated Meta comparison distinct from the scheduled SL03 decision."""
    body = read(report, report_pin)
    uses = {
        "FRAGE-R06": "order",
        "FRAGE-R07": "measurement",
        "FRAGE-R08": "feedback",
        "REPO-7241-META-OPT": "meta",
        "FRAGE-Z02": "choice",
        "FG-26-OPT": "successor",
    }
    proofs = body["evidence"]
    _require(
        body["schema"] == VERSION
        and body["register"] == master.start.REGISTER
        and all(body[k] == v for k, v in LIMITS.items())
        and set(proofs) == set(uses.values())
        and all(pin(v) for v in proofs.values())
        and len(set(proofs.values())) == len(uses),
        "REPORT",
    )
    return {
        k: dict(row, purpose=uses.get(k), check=proofs.get(uses.get(k)))
        for k, row in master.start.routes(raw).items()
    }
