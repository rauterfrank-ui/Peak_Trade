"""SL01 for the Step 10 Paper comparison. Research metadata, no execution or store writes."""

from decimal import Decimal
from time import time_ns

from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import canonical_experiment_memory_v1 as memory
from src.experiments import double_play_reopening_v1 as reopening
from src.experiments import scheduled_double_play_v1 as measurement
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


def _require(ok, reason):
    if not ok:
        raise ValueError("REOPEN_PLAN_" + reason)


def _rules():
    # Historical sensitivities, never a timer for a position or a choice of best horizon.
    short, primary, long = measurement.HORIZONS
    _require(
        (short, primary, long) == (30, 60, 180) and measurement.MAX_LAG == 5, "WINDOW_CONTRACT"
    )
    return dict(
        schema="double_play_reopen_measurement.v1",
        seed=0,
        randomization="DETERMINISTIC_NO_DRAWS",
        timing=dict(
            start="SIMULATED_TURN_FILL_EVENT",
            primary_seconds=primary,
            sensitivity_seconds=[short, long],
            book_lag_max_seconds=measurement.MAX_LAG,
            end="FIRST_BOOK_AT_OR_AFTER_TARGET_BEFORE_ACTION_AT_THAT_BOOK",
            known="END_PACKET_RECEIPT",
            forecast="TRAINING_KNOWN_LT_OBSERVED_LE_FREEZE_LT_FILL",
        ),
        forecast=dict(
            selection="SAME_SESSION_INSTRUMENT_TARGET_SIDE_AND_HORIZON",
            history="COMMON_EXIT_ONLY_STRICTLY_PRIOR_COMPLETED_AND_KNOWN",
            inputs=[
                "target_side",
                "abs_target_times_unit_times_mark",
                "prior_turn_minus_close_per_nominal",
            ],
            estimate="MEAN_OF_PRIOR_NET_FRACTIONS_INCLUDING_ZEROS_TIMES_CURRENT_NOMINAL",
            distribution="POSITIVE_NEGATIVE_ZERO_COUNTS_AND_CONDITIONAL_MEANS",
            probability="STRICTLY_POSITIVE_COUNT_OVER_ALL_MATCHED_INCLUDING_ZERO",
            cutoff="EARLIER_END_RECEIPT_STRICTLY_BEFORE_CURRENT_PACKET",
            missing="NO_FORECAST_NO_CHOICE",
            positive="TURN",
            zero_or_negative="CLOSE",
            outcome="TURN_MINUS_CLOSE_DIVIDED_BY_ABSOLUTE_TARGET_MARK_NOMINAL",
            forbidden=[
                "later_fill",
                "future_window",
                "exit_outcome",
                "research_label",
                "future_veto",
            ],
        ),
        accounting=dict(
            currency="SESSION_QUOTE_NO_POOLING",
            spread="CONSUME_BOOK_LEVELS_ONCE",
            fee="PER_EXECUTED_NOTIONAL",
            funding="UNRESOLVED_IF_DEADLINE_REACHED_OR_CHANGED",
            entry="TURN_MINUS_CLOSE",
            exit="CLOSE_MINUS_HOLD",
            control="TURN_MINUS_RECORDED",
            terminal="COMMON_END_BOOK_EXECUTABLE_CLOSE_WITH_FEES",
            account_end="LAST_RECORDED_POINT_BOOK_BEFORE_ACTION_BOTH_ARMS",
            account_after_divergence="REQUIRE_OWN_PATH_NEVER_COPY_ORIGINAL",
            open_tail="CENSORED_NO_FORCED_FILL",
            account_path="UNAVAILABLE_UNTIL_STEP_15",
        ),
        evaluation=dict(
            pairs="SAME_CASE_CLOCK_AND_COSTS",
            coverage="PAIRED_OVER_ALL_COMMON_EXITS_PER_HORIZON",
            missing=[
                "NO_HISTORY",
                "NO_FORECAST",
                "BLOCKED",
                "LATE",
                "END",
                "DEPTH",
                "FUNDING_UNRESOLVED",
            ],
            missing_outcome="EXCLUDE_FROM_SCORE_RETAIN_IN_COVERAGE",
            metrics=[
                "BRIER_NET_GT_ZERO",
                "PREDICTED_VS_OBSERVED_FREQUENCY",
                "ABSOLUTE_NET_ERROR",
                "MISSED_GAINS",
                "AVOIDED_LOSSES",
                "COVERAGE",
            ],
            diagnostic_direction="CANDIDATE_MINUS_BASELINE_NET_SIGN_ZERO_TIE",
            paired_delta=dict(TURN="ZERO", CLOSE="NEGATE_TURN_MINUS_CLOSE", NO_FORECAST="UNSCORED"),
            inference="NO_ACCOUNT_TOTAL_FROM_OVERLAPPING_WINDOWS",
            decisions=["WIN", "LOSS", "TIE", "INSUFFICIENT_EVIDENCE", "INADMISSIBLE"],
            comparison_budget="ONE_PREDECLARED_PAIR_NO_SEARCH_OR_RETRY_SELECTION",
            inadmissible="REJECT_CONFLICT_OR_LOOKAHEAD",
            evidence="HOLD_UNTIL_UNSEEN_AND_CALIBRATED",
            stop="REJECT_CONFLICT_OR_CHANGED_INPUT",
            expiry="EXACT_SOURCE_AND_PLAN_ONLY",
            fallback="NO_CHANGE",
            multiple_tests="NO_INFERENCE_OR_WINNER_FROM_SENSITIVITIES",
        ),
        # No calibrated policy for these two already inspected sessions.
        unresolved={
            name: None
            for name in (
                "minimum_coverage",
                "independent_sessions",
                "effective_sample_size",
                "minimum_net_improvement",
                "uncertainty_method",
                "decision_boundary",
                "risk_acceptance",
                "cost_stress",
                "multiplicity_correction",
                "independent_trial_budget",
                "independent_stopping_rule",
                "independent_expiry",
            )
        },
        disposition="INSUFFICIENT_EVIDENCE",
        independent_test_allowed=False,
        development_only=True,
        productive_apply_authorized=False,
        authority="NONE",
    )


def _split(session, original):
    usable = [r for r in session["cases"] if r["status"] == "COMMON_EXIT"]
    _require(
        usable
        and session["session"] == original["session"]
        and session["revision"] == original["revision"],
        "SESSION",
    )
    _require(
        original["currency"] == session["currency"]
        and original["projection"] == session["projection"],
        "DATASET",
    )
    start = original["books"][0]["time"]
    end = original["points"][-1]["stamp"]
    returned = original["returned"]
    _require(0 < start <= end <= returned, "RANGE")
    last = start
    for row in usable:
        p = row["packet"]
        _require(last < p["observed"] < row["fill_cutoff"] <= end <= returned, "CHRONOLOGY")
        last = row["fill_cutoff"]
    return dict(
        session=session["session"],
        revision=session["revision"],
        instrument=session["instrument"],
        currency=session["currency"],
        seen=True,
        first_fill=start,
        last_recorded_point=end,
        terminal_point_digest=digest(original["points"][-1]),
        returned=returned,
        development=[r["decision"] for r in usable],
        excluded=[
            dict(decision=r["decision"], reason=r["status"])
            for r in session["cases"]
            if not r["packet"]
        ],
        training="EXPANDING_PREFIX_BEFORE_EACH_PACKET_NO_CROSS_SESSION_POOLING",
        decision_cutoffs=[
            dict(decision=r["decision"], observed=r["packet"]["observed"], fill=r["fill_cutoff"])
            for r in usable
        ],
        independent_period_status="NO_UNSEEN_DATA",
        validation=[],
        untouched_test=[],
        independent_embargo_seconds=None,
        overlap="SECONDARY_GREEDY_NEXT_PACKET_STRICTLY_AFTER_PREVIOUS_RESULT_KNOWN",
        dependence=[
            "session",
            "utc_day",
            "related_contracts",
            "concurrent_slots",
            "shared_training",
        ],
    )


def _arms(code, env, sources, parent, request, rules, split, dataset):
    _require(sources and all(sources.values()), "EMPTY_COMPONENT")
    common = dict(
        git_sha=code.git_sha,
        working_tree_status=code.working_tree_status,
        dirty_paths_digest=code.dirty_paths_digest,
        strategy_identity="double_play_reopening_v1",
        dataset_digest=digest(dataset),
        split_policy_digest=digest(split),
        seed=rules["seed"],
        environment=env,
        parent_lineage_ref=parent,
        **{name + "_digest": digest(values) for name, values in sources.items()},
    )
    arms = {}
    for role in ("baseline", "candidate"):
        params = dict(
            policy=request[role],
            rules=digest(rules),
            question=request["parent_hypothesis"],
            search_space=request["search_space_digest"],
            request=digest(request),
        )
        identity = memory.canonical_record_payload(
            sl01.build_canonical_experiment_identity_v1(
                sl01.CanonicalExperimentIdentityRequestV1(**common, strategy_params=params)
            )
        )
        sl01.validate_canonical_experiment_identity_v1(identity)
        arms[role] = dict(
            parameters=params,
            identity=identity,
            experiment_id=memory.derive_experiment_id_v1(identity["identity_digest"]),
        )
    _require(
        arms["baseline"]["experiment_id"] != arms["candidate"]["experiment_id"], "COLLAPSED_ARMS"
    )
    return arms


def assemble(assignment, originals, bindings, code, environment):
    """Pure builder. The CLI supplies independently reconstructed inputs and clean provenance."""
    body = assignment["body"]
    trace = reopening.read_assignment(
        assignment, verified_sessions=body["sessions"], archive_sha256=body["archive_sha256"]
    )
    rules = _rules()
    parent = assignment["sha256"]
    pairs = []
    for session, original, binding in zip(body["sessions"], originals, bindings, strict=True):
        sources = binding["components"]
        split = _split(session, original)
        dataset = dict(
            archive=body["archive_sha256"],
            projection=session["projection"],
            session=session["session"],
            original=digest(original),
            cohort=digest(session),
            observations=binding["observations"],
        )
        arms = _arms(code, environment, sources, parent, body["request"], rules, split, dataset)
        review = dict(
            evaluator=body["gvef"]["evaluator"],
            trace=trace.trace_digest,
            requirement=body["gvef"]["requirement"],
            independent_check="NOT_RUN",
            dataset=digest(dataset),
            split=digest(split),
            **{k: a["experiment_id"] for k, a in arms.items()},
        )
        pairs.append(
            dict(
                split=split,
                dataset=dataset,
                bindings=sources,
                arms=arms,
                review=review,
                review_ref=digest(review),
            )
        )
    plan = dict(
        parent_assignment=parent,
        hypothesis=body["hypothesis"],
        rules=rules,
        pairs=pairs,
        git_sha=code.git_sha,
        environment=environment,
    )
    return dict(plan=plan, plan_id=digest(plan))


def seal(prepared):
    """Separate the issuance event from the deterministic research identity."""
    at = time_ns()
    _require(
        all(
            Decimal(str(pair["split"]["returned"])) * 10**9 < at
            for pair in prepared["plan"]["pairs"]
        ),
        "SOURCE_TIME",
    )
    payload = dict(prepared=prepared, sealed_at_ns=at)
    return dict(**payload, seal_sha256=digest(payload))


def read_plan(record, *, expected, trusted_seal, reader, created_at_ns):
    """Compare the complete reconstruction, not just self-reported hashes."""
    _require(reader in ("OPT", "GVEF"), "READER")
    at = record["sealed_at_ns"]
    _require(
        type(at) is int and type(created_at_ns) is int and 0 < at < created_at_ns <= time_ns(),
        "PLAN_TIME",
    )
    _require(
        all(
            Decimal(str(pair["split"]["returned"])) * 10**9 < at
            for pair in expected["plan"]["pairs"]
        ),
        "SOURCE_TIME",
    )
    seal_id = digest(dict(prepared=expected, sealed_at_ns=at))
    _require(
        trusted_seal == seal_id
        and digest(record) == digest(dict(prepared=expected, sealed_at_ns=at, seal_sha256=seal_id)),
        "READBACK",
    )
    pairs = expected["plan"]["pairs"]
    ids = [{k: a["experiment_id"] for k, a in p["arms"].items()} for p in pairs]
    view = (
        [
            dict(
                session=p["split"]["session"],
                development=p["split"]["development"],
                parameters={role: a["parameters"] for role, a in p["arms"].items()},
            )
            for p in pairs
        ]
        if reader == "OPT"
        else [p["review"] for p in pairs]
    )
    return dict(
        reader=reader,
        plan_id=expected["plan_id"],
        arms=ids,
        input_view=view,
        review_refs=[p["review_ref"] for p in pairs],
        status="DIAGNOSTIC_PLAN_VERIFIED",
        independent_test_allowed=False,
        authority="NONE",
    )
