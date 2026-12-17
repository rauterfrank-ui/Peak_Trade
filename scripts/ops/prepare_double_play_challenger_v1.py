"""Step 17. Replay pinned Paper evidence and the bounded GVEF contract, print JSON only."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from time import time_ns
from types import SimpleNamespace
from uuid import UUID

from scripts.ops import prepare_double_play_measurement_plan_v1 as registration
from scripts.ops import prepare_double_play_robustness_v1 as prior
from src.evaluation.golden_vectors.integration import offline_native_learning_replay_v1 as g
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import source_tree_digest_v1
from src.experiments import double_play_challenger_v1 as review
from src.experiments.double_play_challenger_v1 import DOMAIN, ROLES, digest, require

ROOT = registration.ROOT
VECTOR = "double-play-parameter-replay-v1"


@contextmanager
def isolated():
    # The corpus registry resolves relative manifest references from the CLI working directory.
    # A stable relative reference makes the full receipt reproducible in a fresh directory.
    old = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="double-play-gvef-") as tmp:
        try:
            os.chdir(tmp)
            yield g.EvaluationReceiptArchiveV1(Path(tmp))
        finally:
            os.chdir(old)


def context_input(work, trace, claim, pair, seed, created):
    ref = digest(claim)
    folder = Path("corpus") / DOMAIN
    vector = g.VectorManifestV1(
        vector_id=VECTOR,
        vector_class="GoldenHappy",
        schema_version="1.0.0",
        population_selector=dict(
            selector_id="E5_EXPLICIT_REPLAY_SNAPSHOT_V1",
            binding_digest=g.contract_digest_hex(trace),
        ),
        invariant_ids=list(g.CONTRACTS[DOMAIN][1]),
        expected_dispositions=["DECLARED_REPLAY_CONTRACTS_ONLY"],
        provenance=dict(source="DOUBLE_PLAY_PAPER_REPLAY", ref=ref),
    )
    corpus = g.CorpusManifestV1(
        corpus_version="1.0.0",
        corpus_digest="0" * 64,
        vector_ids=[VECTOR],
        metric_schema_version="1.0.0",
        seed_set=[seed],
        provenance=dict(source="DOUBLE_PLAY_PAPER_REPLAY", ref=str(folder)),
    )
    corpus = corpus.model_copy(
        update={
            "corpus_digest": g.corpus_identity_digest_hex(
                corpus, vector_digests_by_id={VECTOR: g.vector_identity_digest_hex(vector)}
            )
        }
    )
    work.publish_v1(
        folder / "vectors" / (VECTOR + ".json"), vector.model_dump(mode="json", by_alias=True)
    )
    work.publish_v1(folder / "corpus_manifest.json", corpus.model_dump(mode="json", by_alias=True))
    matrix = g.load_canonical_constraint_matrix_v1(repo_root=ROOT)
    evaluator = g.EVALUATORS[DOMAIN]()
    ids = pair["review"]
    seed_hash = g.sha256_hex({"seeds": [seed]})
    run = g.RunManifestV1(
        run_id=str(UUID(hex=ref[:32], version=4)),
        experiment_id=ids["candidate"],
        baseline_sha=pair["arms"]["baseline"]["identity"]["git_sha"],
        candidate_sha=pair["arms"]["candidate"]["identity"]["git_sha"],
        domain_evaluator_id=evaluator.evaluator_id,
        corpus_manifest_ref=str(folder),
        constraint_matrix_version=matrix.matrix_version,
        constraint_matrix_digest=matrix.matrix_digest,
        seed_set_digest=seed_hash,
        fan_out_evaluation_class="LOCAL_EVALUATION",
        created_at_utc=created,
    )
    protected = {
        name: dict(
            schema_version="1.0.0",
            digest_hex=sha256((ROOT / "config/ops" / file).read_bytes()).hexdigest(),
        )
        for name, file in (
            ("ranking_universe", "productive_futures_ranking_producer_v1.toml"),
            ("selection", "single_selected_future_policy_v1.toml"),
        )
    }
    context = g.DomainEvaluationContextV1(
        run_manifest=run,
        **{
            role + "_identity": dict(artifact_ref=ids[role], digest=claim["paths"][role])
            for role in ROLES
        },
        corpus_identity=corpus,
        config_identity=dict(config_path="double-play:" + ref, config_digest=ref),
        data_identity=dict(data_manifest_id=pair["split"]["session"], data_digest=ids["dataset"]),
        seed_identity=dict(seeds=[seed], seed_set_digest=seed_hash),
        constraint_identity=matrix,
        protected_digest_baseline=protected,
        replay_trace=trace,
    )
    deps = g.GvefRunnerDependenciesV1(
        pre_gate=g.ConstraintMatrixPreGateV1(repo_root=ROOT),
        post_gate=g.ConstraintMatrixPostGateV1(repo_root=ROOT),
        replay_adapter=g.BoundContextReplayV1(),
        evaluator=evaluator,
        comparator=g.ProtectedSemanticComparatorV1(),
        delta_builder=g.BoundDeltaBuilderV1(),
        evidence_builder=g.BoundContextEvidenceBuilderV1(context),
        registry=g.GvefEvidenceRegistryV1(),
        corpus_gate=g.VectorCorpusIntegrityGateV1(
            registry=g.VectorCorpusRegistryV1(corpus_root=work.root / "corpus")
        ),
        promotion_adapter=g.PassThroughPromotionEvidenceAdapterV1(),
    )
    return g.DomainExecutionInputV1(context, deps)


def independent(trace, claim, pair, seed, created, tree):
    with isolated() as work:
        entry = context_input(work, trace, claim, pair, seed, created)
        edge = ("OPT.DOUBLE_PLAY->GVEF->SELF_LEARNING",)
        plan = g.EvaluationPlanV1(
            "double-play:" + digest(claim),
            tree,
            edge,
            (g.requirement_for_input_v1(DOMAIN, VECTOR, entry),),
            tuple(g.DomainExclusionV1(k, v, edge) for k, v in review.EXCLUDED.items()),
        )
        archive = g.EvaluationReceiptArchiveV1(work.safe_path_v1("evidence"))
        key, system = g.run_required_domain_fanout_v1(
            plan=plan,
            inputs={DOMAIN: entry},
            archive=archive,
            economic_request=dict(
                claim="PAPER_NET_DIAGNOSTIC",
                costs=claim["costs"],
                horizon=claim["horizon"],
                target_metric=claim["target"],
            ),
        )
        system = g.read_system_evaluation_v1(archive, key, expected_plan=plan)
        domain_key = system["domains"][DOMAIN]["receipt_id"]
        domain = archive.get_v1("domain", domain_key)
        require(system["mechanism_status"] == "PASS", "GVEF_" + str(domain.get("reason")))
        return dict(system_id=key, system=system, domain_id=domain_key, domain=domain)


def parents(args, started):
    sealed = json.loads(args.plan.read_bytes())
    proof = prior.pinned(args.robustness, args.trusted_robustness)
    require(
        proof["protocol"] == args.trusted_protocol and proof["created_ns"] < started, "ROBUSTNESS"
    )
    check = prior.prepare(
        SimpleNamespace(**{**vars(args), "verify": args.robustness, "issue": False}), started
    )
    require(check["status"] == "ROBUSTNESS_VERIFIED", "REPLAY")
    comparison = prior.pinned(args.comparison, args.trusted_comparison)
    forecast = prior.pinned(args.forecast, args.trusted_forecast)
    paths = prior.pinned(args.paths, args.trusted_paths)
    expected = prior.memory.prepare(args.plan, args.step09, args.trusted_seal, started)
    prior.memory.report.read_report(
        json.loads(args.memory.read_bytes()), expected, comparison["report"]
    )
    history = expected["body"]
    nine = prior.prior._read(args.step09, comparison["archive"], "schritt09.paper.1")
    seven = prior.prior._read(args.step07, nine["sources"][0], "peaktrade.step07.v1")
    assignment = registration.step10.prepare(
        args.step07, args.step08, args.step09, comparison["archive"]
    )
    plan = sealed["prepared"]["plan"]
    require(
        assignment["sha256"]
        == history["assignment"]
        == comparison["assignment"]
        == plan["parent_assignment"]
        and history["plan_id"] == comparison["plan"]
        and paths["spec"]["primary"] == plan["rules"]["timing"]["primary_seconds"],
        "ANCESTRY",
    )
    bindings = [
        registration._bindings(s, h, n)
        for s, h, n in zip(
            assignment["body"]["sessions"], seven["sessions"], nine["sessions"], strict=True
        )
    ]
    original = SimpleNamespace(
        git_sha=plan["git_sha"], working_tree_status="CLEAN", dirty_paths_digest=None
    )
    rebuilt = review.plans.assemble(
        assignment, nine["sessions"], bindings, original, plan["environment"]
    )
    view = review.plans.read_plan(
        sealed,
        expected=rebuilt,
        trusted_seal=args.trusted_seal,
        reader="GVEF",
        created_at_ns=started,
    )
    trace = review.plans.reopening.read_assignment(
        assignment,
        verified_sessions=assignment["body"]["sessions"],
        archive_sha256=comparison["archive"],
    )
    require(
        view["input_view"] == [p["review"] for p in plan["pairs"]]
        and not view["independent_test_allowed"],
        "REVIEW",
    )
    return plan, history, comparison, forecast, paths, proof, trace


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "comparison", "forecast"):
        parser.add_argument(name, type=Path)
    for name in ("seal", "comparison", "forecast", "rules", "paths", "protocol", "robustness"):
        parser.add_argument("--trusted-" + name, required=True)
    for name in ("rules", "paths", "protocol", "robustness", "memory"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-review")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_review is None):
        parser.error("verification requires a separately pinned report digest")
    return args


def prepare(args, started):
    tree = source_tree_digest_v1()
    plan, history, comparison, forecast, paths, proof, trace = parents(args, started)
    created = started
    if args.verify:
        saved = prior.pinned(args.verify, args.trusted_review)
        created = saved["created_ns"]
        require(type(created) is int and proof["created_ns"] < created < started, "TIME")
    source = dict(
        plan=history["plan_id"],
        memory=comparison["report"],
        robustness=args.trusted_robustness,
        tree=tree,
        reader=sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    results = []
    feedback = []
    for pair, registered, measure, prediction, spec, account, evidence in zip(
        plan["pairs"],
        history["diagnostic_input"],
        comparison["sessions"],
        forecast["sessions"],
        paths["spec"]["sessions"],
        paths["sessions"],
        proof["sessions"],
        strict=True,
    ):
        claim = review.claim_for(
            pair,
            registered,
            trace,
            measure,
            prediction,
            account,
            evidence,
            source,
            paths["spec"]["primary"],
        )
        receipt = independent(
            trace, claim, pair, plan["rules"]["seed"], prior.audit._utc(created), tree
        )
        result = review.judge(
            pair,
            claim,
            trace,
            receipt,
            spec,
            measure,
            prediction,
            account,
            evidence,
            history["cases"],
        )
        results.append(result)
        feedback.append(
            review.learning_input(json.loads(json.dumps(result, allow_nan=False)), digest(result))
        )
    require(
        len(results) == len({r["claim"]["session"] for r in results}) > 0
        and len(history["cases"]) == sum(len(v["cases"]) for v in results)
        and {v["historical"]["parent"] for r in results for v in r["cases"]}
        == set(history["cases"])
        and source_tree_digest_v1() == tree,
        "RETURN",
    )
    body = dict(
        schema="double_play_challenger.v1",
        source=source,
        created_ns=created,
        sessions=results,
        learning=feedback,
        authority="NONE",
        productive_apply_authorized=False,
    )
    if args.verify:
        require(digest(body) == args.trusted_review, "READBACK")
        return dict(status="CHALLENGER_VERIFIED", sha256=args.trusted_review, authority="NONE")
    return dict(body=body, sha256=digest(body))


def main():
    started = time_ns()
    print(
        json.dumps(
            prepare(arguments(), started), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )


if __name__ == "__main__":
    main()
