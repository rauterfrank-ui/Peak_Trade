"""10b. Isolate SL11 guidance from duplicate exclusion. Offline, no registration."""

from dataclasses import replace
from math import isfinite

from src.experiments import double_play_meta_loops_v1 as owner
from src.experiments.canonical_meta_learning_v1 import CANONICAL_QUESTIONS
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.double_play_offline_cycle_v1 import plain
from src.learning import stunde_null_meta_a_v1 as prior
from src.learning import stunde_null_v1 as start

dg = owner.digest
VERSION = "stunde_null_meta_b.v1"
LIMITS = dict(
    authority="NONE",
    action="HOLD",
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
    independent_quality_proven=False,
    additional_benefit=None,
)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_META_B_" + reason)


def _contrast(base, analysis, archived, original=None):
    """Cross two interventions. SL03, reality gaps, feasibility and budget stay fixed."""
    questions = analysis["questions"]
    _check(
        tuple(q["question_id"] for q in questions) == CANONICAL_QUESTIONS
        and all(q["causal_claim"] is False for q in questions)
        and prior._ns(analysis["created_at"]) < prior._ns(base.created_at)
        and base.budget == 1
        and not base.meta_learning_signals
        and not base.meta_learning_identity,
        "QUESTIONS",
    )
    proposals = tuple(analysis["proposals"])
    guided = (
        replace(base, meta_learning_signals=proposals, meta_learning_identity=analysis["identity"])
        if proposals
        else base
    )
    arms = {}
    for name, spec, memory in (
        ("actual", guided, archived),
        ("no_hint", base, archived),
        ("no_archive", guided, {}),
        ("neither", base, {}),
    ):
        result = owner.cycle.build_canonical_advanced_search_v1(
            spec, archived_experiment_artifacts=memory or None
        )
        search = (
            owner.archived_search_view_v1(result, original)
            if original is not None
            else plain(result)
        )
        rows = search["candidates"]
        candidates = {
            r["experiment_id"]: dict(
                priority=r["search_priority_score"],
                matched=r["matched_meta_learning_proposal_ids"],
                status=r["status"],
                parameters=r["parameter_region"],
            )
            for r in rows
        }
        ids = [k for k, v in candidates.items() if v["status"] == "PROPOSED"]
        _check(
            len(candidates) == len(rows)
            and len(ids) <= 1
            and not set(ids).intersection(memory)
            and search["input_lineage"].get("archived_experiment_artifacts", {}) == memory,
            "CHOICE",
        )
        design = dg(
            [search[k] for k in ("seed", "budget", "search_space", "search_method", "constraint")]
            + [sorted(candidates)]
        )
        if arms:
            _check(design == arms["actual"]["design"], "DESIGN")
        arms[name] = dict(
            search=dg(search),
            design=design,
            selected=ids[0] if ids else None,
            candidates=candidates,
        )
    actual = arms["actual"]
    for arm in arms.values():
        arm["priority_delta"] = {
            k: v["priority"] - arm["candidates"][k]["priority"]
            for k, v in actual["candidates"].items()
        }
        arm["choice_changed"] = arm["selected"] != actual["selected"]
    return dict(
        analysis=analysis,
        archive=archived,
        arms=arms,
        seed=base.seed,
        budget=base.budget,
        method=search["search_method"],
    )


def compare(
    bundle,
    run,
    scope,
    plan,
    view,
    *,
    bundle_pin,
    trusted_plan,
    trusted_view,
    request,
    inputs,
    archived,
    policy,
    created_at,
):
    """An externally frozen cohort binds one role to its own development records."""
    prior.original._offline()
    p = read(plan, trusted_plan)
    frozen = p["frozen_ns"]
    roles = prior._roles(bundle, bundle_pin, run, scope, frozen)
    (role,) = [r for r in roles if r["slot"] == scope["slot"]]
    template = request.identity_template
    identities = [
        i.research_loop_record["experiment_record"]["experiment_identity"] for i in inputs
    ]
    cohort = dg(dict(bundle=bundle_pin, scope=scope, role=role, dataset=template.dataset_digest))
    _check(
        p["lane"] == "B"
        and p["cohort"] == view["cohort"] == cohort
        and template.git_sha == run.sha
        and request.budget in (0, 1)
        and len({tuple(i.market_universe) for i in inputs}) <= 1
        and frozen < prior._ns(created_at) < prior._ns(request.created_at) <= start.time_ns()
        and len(inputs) == len(view["development"])
        and all(
            i["dataset_digest"] == template.dataset_digest
            and i["git_sha"] == template.git_sha
            and i["strategy_identity"] == template.strategy_identity
            and i["split_policy_digest"] == template.split_policy_digest
            for i in identities
        )
        and all(
            prior._ns(v["loop"]["created_at"]) <= v["published_ns"] <= frozen
            for v in view["development"]
        )
        and all(pin(k) and pin(v) for k, v in archived.items()),
        "COHORT",
    )
    agenda = owner.question(
        plan,
        view,
        trusted_plan=trusted_plan,
        trusted_evidence=trusted_view,
        inputs=inputs,
        request=request,
        archived=archived,
        policy=policy,
        created_at=created_at,
    )
    body = agenda["body"]
    pair = None
    if "analysis" in body:
        pair = _contrast(request, body["analysis"], archived)
        arms = pair["arms"]
        _check(
            arms["actual"]["search"] == body["actual"]
            and arms["no_hint"]["search"] == body["control"],
            "AGENDA",
        )
    else:
        _check(body["status"] in ("WAIT_BUDGET", "CHECK_MEASUREMENT"), "WAIT")
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            role=role,
            cohort=cohort,
            plan=trusted_plan,
            agenda=agenda,
            comparison=pair,
            execution=None,
            quality=None,
        )
    )


def _measurement(archive, row, request, search_time):
    measured = row["measurement"]
    packet, meta = archive._read_packet(measured["artifact_id"])
    loop = packet.next_meta_input.research_loop_record
    known = packet.evidence["created_at"]
    _check(
        meta["experiment_id"] == row["actual"] == loop["selected_experiment_id"]
        and meta["parameters"] == measured["parameters"]
        and meta["instrument_id"] == request["instrument_id"]
        and meta["source_hashes"]["dataset_sha256"] == request["dataset_sha256"]
        and meta["productive_apply_authorized"] is False
        and prior._ns(search_time) < prior._ns(known)
        and measured["research_loop_status"] == loop["overall_status"]
        and meta["sharpe_convention"] == "MEAN_OVER_SAMPLE_STD_NO_ANNUALIZATION",
        "EXECUTION",
    )
    (h,) = [v for v in meta["runs"] if v["split"] == "holdout"]
    sharpe = h["statistics"]["sharpe"]
    value = sharpe["value"] if sharpe["status"] == "COMPUTED" else None
    _check(value is None or isfinite(value), "SHARPE")
    return dict(
        **measured,
        known=known,
        period=[h[k] for k in ("period_start", "period_end", "return_observations")],
        sharpe=value,
    )


def replay(path, case, steps, *, trusted):
    """Historical Paper only. Never assign an execution to a hypothetical search."""
    prior.original._offline()
    _check(dg(dict(case=case, steps=steps)) == trusted and path.resolve() == path, "SOURCE")
    result = read_v1(path / "result.json")
    rows, bases = owner._controls_with_requests(path, case, result, steps)
    request = read_v1(path / "request.json")["request"]
    _check(request["observed_surface"] == "PAPER_EXCHANGE", "SURFACE")
    native = NativeResearchExecutionArchiveV1(path / "native-archive")
    history = {}
    comparisons = []
    originals = (result["first_search"], result["next_search"], result["follow_up"]["search"])
    for row, base, step, old in zip(rows, bases, steps, originals, strict=True):
        _check(
            step["time"] == base.created_at == old["created_at"]
            and row["method"] == old["search_method"],
            "SEARCH",
        )
        execution = _measurement(native, row, request, base.created_at)
        if history:
            analysis = step["meta"]
            _check(
                all(
                    prior._ns(m["known"]) < prior._ns(analysis["created_at"])
                    for m in history.values()
                ),
                "VISIBILITY",
            )
            pair = _contrast(base, analysis, row["archive"], old)
            arms = pair["arms"]
            _check(
                arms["actual"]["search"] == row["search"]
                and arms["no_hint"]["search"] == row["control_digest"]
                and arms["actual"]["candidates"][row["actual"]]["parameters"]
                == execution["parameters"],
                "REPLAY",
            )
            previous = history.get(arms["no_archive"]["selected"])
            comparable = (
                previous
                and previous["period"] == execution["period"]
                and None not in (previous["sharpe"], execution["sharpe"])
            )
            comparisons.append(
                dict(
                    stage=row["stage"],
                    source=row["source"],
                    time=step["time"],
                    comparison=pair,
                    execution=execution,
                    previous=previous,
                    retrospective_delta=execution["sharpe"] - previous["sharpe"]
                    if comparable
                    else None,
                )
            )
        history[row["actual"]] = execution
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            source=trusted,
            original=path.name,
            session=case["session"],
            entry=case["entry"],
            closing=case["closing_decision"],
            instrument=request["instrument_id"],
            dataset=request["dataset_sha256"],
            comparisons=comparisons,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("search", "roles", "paper", "quality", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "10b" else None)
        for k, v in start.routes(raw).items()
    }
