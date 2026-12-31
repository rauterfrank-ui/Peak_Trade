"""One isolated synthetic qualification, delivery and replay. No daemon or exchange client."""

import fcntl
import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_candidate_shadow_v1 as candidate_return
from scripts.ops import offline_learning_returns_v1 as returns
from scripts.ops import offline_meta_return_v1 as store
from scripts.ops.offline_trial_evidence_v1 import check_execution_volume, observations
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import source_tree_digest_v1
from src.evaluation.golden_vectors.integration.offline_native_learning_replay_v1 import (
    evaluate_offline_native_learning_replay_v1,
)
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments import canonical_optimization_universe_learning_input_v1 as opt
from src.experiments import canonical_robustness_suite_v1 as suite
from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import scheduled_research_evaluation_v1 as panel
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import (
    digest_v1 as digest,
)
from src.experiments.canonical_research_prepared_execution_v1 import (
    encode_request_value_v1,
    measured_champion_binding_v1,
    read_v1,
)
from src.experiments.canonical_search_candidate_research_execution_v1 import (
    run_search_candidate_research_execution_v1,
)
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc, _z
from src.experiments.scheduled_research_decision_v1 import AWAITING, trial_decision
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

SOURCE = "TEST_ONLY_SYNTHETIC"


def _root(root):
    work = _safe(Path(root).resolve(), "isolated-ma-trial-v1")
    require_nonlive_write_paths_v1(work)
    _require(not work.is_relative_to(Path.home() / ".local/state/peak_trade"), "OPERATIONAL_STORE")
    return work


def _implementation():
    here = Path(__file__).resolve().parent
    paths = [
        Path(__file__),
        here / "offline_trial_evidence_v1.py",
        here / "offline_candidate_shadow_v1.py",
        here / "offline_learning_returns_v1.py",
        here / "offline_meta_return_v1.py",
        here / "scheduled_research_market_data_v1.py",
        here / "run_scheduled_offline_research_v1.py",
        here.parent.parent / "config/research/github_scheduled_offline_research_v1.json",
    ]
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in paths}


def _archive_pin(work):
    folder = _safe(work, "gvef")
    contents = {
        str(p.relative_to(folder)): sha256(p.read_bytes()).hexdigest()
        for p in folder.rglob("*")
        if p.is_file()
    }
    _require(contents, "GVEF_ARCHIVE")
    return digest(contents)


def binding(search, provider, learning, policy, protected, at):
    ctx = provider.context
    return dict(
        schema="offline_ma_trial.v1",
        source=SOURCE,
        authority="NONE",
        search=native._plain(build_canonical_advanced_search_v1(search)),
        inputs=dict(native.native_research_input_hashes_v1(provider.bars, provider.base_cfg)),
        champion=measured_champion_binding_v1(ctx),
        receipt=ctx.champion_measurements.receipt["content_digest"],
        context=digest(
            encode_request_value_v1(
                [
                    ctx.existing_failure_records,
                    ctx.retest_reason,
                    ctx.compatibility_contract,
                    ctx.threshold_policy_digest,
                    ctx.observed_surface,
                    ctx.parent_experiment,
                    ctx.instrument_admission_mode,
                ]
            )
        ),
        learning=learning["content_hash"],
        policy=policy,
        protected=protected.model_dump(mode="json"),
        instrument=provider.instrument_id,
        measured=ctx.created_at,
        evaluation=at,
        source_tree_digest=source_tree_digest_v1(),
        implementation=_implementation(),
    )


def _provider(measured, request):
    def supply(candidate):
        _require(candidate["experiment_id"] == measured["experiment_id"], "PROVIDER")
        return request

    return supply


def _execute(archive, search, provider, policy):
    candidates = [c for c in search["candidates"] if c["status"] == "PROPOSED"]
    _require(len(candidates) == len(search["candidates"]) >= 2, "INCOMPLETE_FAMILY")
    check_execution_volume(provider.context.champion_measurements.receipt, provider.bars)
    captured = []
    bound = replace(provider, measurement_observer=captured.append)
    requests = [bound(c) for c in candidates]
    grid = [native._plain(m.receipt) for m in captured]
    # The complete family is fixed; only training scores may choose the single
    # primary. No replacement by a better holdout after a failed gate.
    ranked = sorted(
        range(len(grid)),
        key=lambda i: panel.measured_training_key(grid[i]),
    )
    ids = []
    for req, m in zip(requests, grid, strict=True):
        obs = observations(m, grid, provider.bars, provider.base_cfg, policy)
        enriched = replace(
            req,
            experiment_observations=replace(
                req.experiment_observations, robustness_observations=obs
            ),
        )
        execution = run_search_candidate_research_execution_v1(
            search_record=search,
            experiment_id=m["experiment_id"],
            created_at=req.created_at,
            experiment_provider=_provider(m, enriched),
            provider_ref="offline.ma.trial.v1",
            evidence_source_class=SOURCE,
        )
        ids.append(archive.append(execution, m))
    return ids, ranked


def _panel(packets, provider, policy, stamp):
    # Rebuild from cold packets and the original bars. Keep the historical
    # panel builder untouched for old packets without the new observations.
    result = panel.measured_panel(packets, stamp)
    grid = [m for _, m in packets]
    for t, (x, m) in zip(result["trials"], packets, strict=True):
        loop = x.next_meta_input.research_loop_record
        original = suite.canonical_record_payload(loop["robustness_evidence"])
        suite.validate_canonical_robustness_evidence_v1(original)
        obs = observations(m, grid, provider.bars, provider.base_cfg, policy)
        _require(
            digest(original["observations"]) == digest(obs)
            and t["experiment_id"] == m["experiment_id"],
            "COLD_OBSERVATIONS",
        )
        keys = (
            "experiment_identity",
            "experiment_id",
            "candidate_ref",
            "dataset_ref",
            "split_policy_ref",
            "cost_model_ref",
            "risk_policy_ref",
            "seed",
            "hypothesis_id",
            "regime",
            "parameter_region",
            "promotion_intent",
        )
        request = suite.CanonicalRobustnessSuiteRequestV1(
            **{k: original[k] for k in keys},
            robustness_policy=suite.canonical_robustness_policy_v1(),
            observations=obs,
            created_at=stamp,
        )
        extra = suite.canonical_record_payload(
            suite.build_canonical_robustness_evidence_v1(request)
        )
        suite.validate_canonical_robustness_evidence_v1(extra)
        t.update(
            supplemental=extra,
            shadow_question=panel._shadow_question(loop, m, extra),
            missing_metrics=sorted(
                n
                for n, v in extra["evidence_dimensions"].items()
                if v["status"] == suite.DIMENSION_MISSING
            ),
            unresolved=[
                r["test_id"]
                for r in extra["test_results"]
                if r["test_id"] in suite.REQUIRED_ROBUSTNESS_TESTS
                and r["status"] != suite.STATUS_PASS
            ],
        )
    return result


def qualify(root, search, provider, learning, policy, protected, at, *, trusted):
    work = _root(root)
    job = binding(search, provider, learning, policy, protected, at)
    ctx = provider.context
    identity = ctx.identity_template
    admission = dict(
        opt.validate_canonical_optimization_universe_learning_input_v1(
            opt.CanonicalOptimizationUniverseLearningInputRequestV1(learning)
        )
    )
    cfg = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "config/research/github_scheduled_offline_research_v1.json"
        ).read_bytes()
    )["engine"]
    _require(
        digest(job) == trusted
        and admission["status"] == opt.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
        and identity.parent_lineage_ref == "ddo-learning-evidence:sha256:" + job["learning"]
        and provider.strategy_id == "ma_crossover"
        and provider.strategy_version == "v1"
        and job["inputs"]["config_sha256"] == digest(cfg)
        and ctx.robustness_policy == suite.canonical_robustness_policy_v1()
        and not ctx.gap_dimensions
        and ctx.allow_unmeasured_reality_gap
        and all(
            x is None
            for x in (ctx.experiment_memory_store, ctx.failure_memory_store, ctx.reality_gap_store)
        )
        and provider.bars.bar_interval.eq("1m").all()
        and max(_utc(learning["observed_at_utc"]), provider.bars.index[-1] + shadow.MINUTE)
        < _utc(search.created_at)
        < _utc(ctx.created_at)
        < _utc(at),
        "TRIAL_BINDING",
    )
    store.save(_safe(work, "job.json"), job)
    store.save(_safe(work, "learning.json"), native._plain(learning))
    archive = NativeResearchExecutionArchiveV1(_safe(work, "native"))
    ids, ranked = _execute(archive, job["search"], provider, policy)
    packets = [archive._read_packet(i) for i in ids]
    report = _panel(packets, provider, policy, at)
    _require(
        all(p["status"] == "COMPARABLE" for p in report["holdout_pairs"]), "GRID_COMPARABILITY"
    )
    primary, reference = ranked[:2]
    measurement = packets[primary][1]
    bound = dict(
        request=dict(measurement["source_hashes"], evidence_source_class=SOURCE),
        identity=dict(fields=dict(git_sha=identity.git_sha)),
        trial=trusted,
        source_tree_digest=job["source_tree_digest"],
    )
    evaluation = evaluate_offline_native_learning_replay_v1(
        _safe(work, "gvef"),
        archive=archive,
        first_id=ids[reference],
        next_id=ids[primary],
        bound=bound,
        seed=identity.seed,
        created_at=at,
        protected=protected,
    )
    passed = evaluation["mechanism_status"] == "PASS"
    verdict = dict(
        action="SEARCH_ONCE" if passed else "HOLD",
        mechanism=evaluation["mechanism_status"],
        required_domains=["self_learning"],
        system_receipt=evaluation["receipt_id"],
        productive_apply_authorized=False,
    )
    chain = dict(
        source=SOURCE,
        job=trusted,
        replay_archive=_archive_pin(work),
        admission=admission,
        learning_digest=job["learning"],
        research_panel=report,
        evaluation=evaluation,
        authority="NONE",
        economic_acceptance_inferred=False,
        productive_apply_authorized=False,
        status="MECHANISM_PASS" if passed else "HOLD",
        optimization_review=dict(
            gvef=verdict,
            learning_digest=job["learning"],
            authority="NONE",
            productive_apply_authorized=False,
        ),
        measurements=[
            dict(experiment_id=m["experiment_id"], parameters=m["parameters"], artifact=i)
            for i, (_, m) in zip(ids, packets, strict=True)
        ],
        primary=primary,
        reference=reference,
    )
    decision = trial_decision(chain, report["trials"][primary], job["instrument"])
    package = dict(chain=chain, decision=decision)
    store.save(_safe(work, "qualification.json"), package)
    return dict(pin=digest(package), decision=decision, artifact=ids[primary], authority="NONE")


def instruction(root, window, *, trusted_qualification):
    """Build the only admissible order before a separate caller pins its digest."""
    package = read_v1(_safe(_root(root), "qualification.json"))
    _require(
        digest(package) == trusted_qualification
        and package["decision"]["status"] == AWAITING
        and set(window) == {"underlying", "registered", "first_close", "tolerance"},
        "ORDER_SOURCE",
    )
    chain = package["chain"]
    instrument = chain["research_panel"]["trials"][chain["primary"]]["shadow_question"][
        "instrument"
    ]
    return dict(
        qualification=trusted_qualification,
        native=instrument.split(":")[-1].upper(),
        authority="NONE",
        scope=SOURCE,
        **window,
    )


def dispatch(root, order, *, trusted):
    """No clock substitution. A separate pinned instruction precedes any tape."""
    work = _root(root)
    job = read_v1(_safe(work, "job.json"))
    package = read_v1(_safe(work, "qualification.json"))
    evidence = read_v1(_safe(work, "learning.json"))
    _require(
        dict(
            opt.validate_canonical_optimization_universe_learning_input_v1(
                opt.CanonicalOptimizationUniverseLearningInputRequestV1(evidence)
            )
        )
        == package["chain"]["admission"]
        and evidence["content_hash"] == job["learning"],
        "READBACK",
    )
    chain = package["chain"]
    trial = chain["research_panel"]["trials"][chain["primary"]]
    result = trial_decision(chain, trial, job["instrument"])
    _require(
        digest(order) == trusted
        and set(order)
        == {
            "qualification",
            "native",
            "underlying",
            "registered",
            "first_close",
            "tolerance",
            "authority",
            "scope",
        }
        and order["qualification"] == digest(package)
        and chain["job"] == digest(job)
        and chain["replay_archive"] == _archive_pin(work)
        and job["source_tree_digest"] == source_tree_digest_v1()
        and job["implementation"] == _implementation()
        and result == package["decision"]
        and result["status"] == AWAITING
        and order["scope"] == chain["source"] == SOURCE
        and order["authority"] == "NONE"
        and job["instrument"].split(":")[-1].upper() == order["native"],
        "OFFLINE_ORDER",
    )
    plan = shadow._plan(
        chain,
        trial,
        dict(instrument=job["instrument"], native=order["native"]),
        job["evaluation"],
        **{k: order[k] for k in ("registered", "first_close", "tolerance", "underlying")},
    )
    _require(
        order["underlying"] == products.slot(order["native"]).index_id
        and job["instrument"] == products.slot(order["native"]).instrument_id,
        "UNDERLYING",
    )
    store.save(_safe(work, "order.json"), order)
    store.save(_safe(work, "candidate-shadow/plan.json"), plan)
    return plan


def advance(root, window, *, trusted_qualification, trusted_order, recording, as_of):
    """One offline delivery tick. Recording is a reader of externally pinned archives."""
    order = instruction(root, window, trusted_qualification=trusted_qualification)
    plan = dispatch(root, order, trusted=trusted_order)
    rows, pins = recording(digest(plan), plan["first_close"], plan["count"], as_of)
    return supply(root, rows, trusted_order=trusted_order, trusted_rows=pins, as_of=as_of)


def supply(root, rows, *, trusted_order, trusted_rows, as_of):
    """Deliver an archived prefix. Re-pin *all* minutes through the cutoff on every retry."""
    work = _root(root)
    plan = dispatch(root, read_v1(_safe(work, "order.json")), trusted=trusted_order)
    base = _safe(work, "candidate-shadow")
    with _safe(base, "delivery.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _deliver(work, base, plan, rows, trusted_rows, _utc(as_of))


def _deliver(work, base, plan, rows, pins, cutoff):
    _require(cutoff >= _utc(plan["registered"]) and len(pins) <= plan["count"], "DELIVERY")
    grid = pd.date_range(_utc(plan["first_close"]), periods=plan["count"], freq="min")
    expired = _safe(base, "expired.json")
    if expired.exists():
        return read_v1(expired)
    supplied = {}
    for row in rows:
        stamp = _utc(row["close"])
        _require(
            stamp in grid
            and stamp not in supplied
            and _utc(row["recorded"]) <= cutoff
            and set(row) == {"plan", "close", "requested", "received", "recorded", "responses"},
            "ROW",
        )
        shadow._minute(plan, stamp, row)
        supplied[stamp] = row
    prefix = []
    for i, stamp in enumerate(grid):
        path = _safe(base, f"observations/{stamp.value}.json")
        if stamp not in supplied and not path.exists():
            _require(len(pins) == i and not supplied, "PREFIX")
            if cutoff >= stamp + shadow.MINUTE:
                store.save(expired, dict(status="EXPIRED", missing=_z(stamp), plan=digest(plan)))
                return read_v1(expired)
            return dict(status="WAIT", missing=_z(stamp))
        saved = supplied.pop(stamp) if stamp in supplied else read_v1(path)
        _require(
            i < len(pins) and digest(saved) == pins[i] and _utc(saved["recorded"]) <= cutoff,
            "PREFIX",
        )
        shadow._minute(plan, stamp, saved)
        if path.exists():
            _require(read_v1(path) == saved, "CONFLICT")
        else:
            store.save(path, saved)
        prefix.append(digest(saved))
    _require(prefix == list(pins), "TAPE")
    chain = read_v1(_safe(work, "qualification.json"))["chain"]
    item = chain["measurements"][chain["primary"]]
    x, m = NativeResearchExecutionArchiveV1(_safe(work, "native"))._read_packet(item["artifact"])
    bars, tape, received = shadow._frame(base, plan)
    _require(tape == digest(prefix), "TAPE")
    result = shadow._replay(plan, bars, m)
    path = _safe(base, "measurement.json")
    known = read_v1(path)["known"] if path.exists() else _z(cutoff)
    _require(_utc(received) <= _utc(known) <= cutoff, "CLOCK")
    observed = dict(
        **result, known=known, received=received, tape=tape, plan=digest(plan), authority="NONE"
    )
    store.save(_safe(base, "measurement.json"), observed)
    ready, _ = shadow._memory(
        base,
        plan,
        x.next_meta_input.research_loop_record,
        observed,
        verify=_safe(base, "ready.json").exists(),
    )
    store.save(_safe(base, "ready.json"), ready)
    observation = candidate_return.observation(
        work, dict(status="VERIFIED", result=ready, plan=digest(plan))
    )
    request = dict(
        scope=dict(
            instrument=plan["question"]["instrument"], native=plan["native"], session=digest(plan)
        ),
        previous=None,
        cutoff_ns=observation["known_ns"] + 1,
        meta={},
        observations=[observation],
    )
    pointer = returns.advance(work, request, trusted=returns.digest(request))
    (task,) = returns.reopen(work, pointer)["questions"].values()
    _require(task["source"] == digest(plan) and task["action"] == ready["next_question"], "READER")
    return dict(status="VERIFIED", ready=ready, pointer=pointer, task=task, authority="NONE")
