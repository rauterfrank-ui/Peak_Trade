"""Report-only SL02/SL03 joins for the sealed Double Play question. No store writer."""

from datetime import datetime, timezone
from copy import deepcopy
import re

from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import canonical_experiment_memory_v1 as experiments
from src.experiments import canonical_failure_memory_v1 as failures
from src.experiments import double_play_measurement_plan_v1 as plans
from src.experiments.canonical_meta_learning_v1 import validate_research_evidence_known_at_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest


def require(ok, code):
    if not ok:
        raise ValueError("REOPEN_MEMORY_" + code)


def _utc(ns):
    seconds, nanos = divmod(ns, 10**9)
    return (
        datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        + f".{nanos:09d}Z"
    )


def register(index, key, record):
    """Same ID and identical JSON is a replay. Never mutate the earlier observation."""
    if key in index:
        require(digest(index[key]) == digest(record), "CONFLICT")
    else:
        index[key] = deepcopy(record)


def planned_records(sealed, artifact):
    """Only materialize registrations inside this report. No final result yet."""
    plan = sealed["prepared"]["plan"]
    require(
        plans.digest(plan) == sealed["prepared"]["plan_id"] and plan["rules"] == plans._rules(),
        "RULES",
    )
    records = {}
    for pair in plan["pairs"]:
        for role in ("baseline", "candidate"):
            arm = pair["arms"][role]
            identity = arm["identity"]
            params = arm["parameters"]
            eid = arm["experiment_id"]
            rebuilt = sl01.build_canonical_experiment_identity_v1(
                sl01.CanonicalExperimentIdentityRequestV1(
                    git_sha=plan["git_sha"],
                    working_tree_status=sl01.WORKING_TREE_CLEAN,
                    dirty_paths_digest=None,
                    strategy_identity="double_play_reopening_v1",
                    strategy_params=params,
                    environment=plan["environment"],
                    seed=plan["rules"]["seed"],
                    parent_lineage_ref=plan["parent_assignment"],
                    dataset_digest=plans.digest(pair["dataset"]),
                    split_policy_digest=plans.digest(pair["split"]),
                    **{name + "_digest": plans.digest(v) for name, v in pair["bindings"].items()},
                )
            )
            require(
                identity["parent_lineage"]["parent_lineage_ref"] == plan["parent_assignment"]
                and params["question"] == plans.digest(plan["hypothesis"])
                and params["rules"] == plans.digest(plan["rules"])
                and pair["review"][role] == eid
                and plans.digest(pair["review"]) == pair["review_ref"]
                and experiments.canonical_record_payload(rebuilt) == identity,
                "LINEAGE",
            )
            # The question is stable across datasets. SL03 additionally scopes it to one arm.
            fp = failures.derive_hypothesis_fingerprint_v1(
                identity_digest=identity["identity_digest"],
                hypothesis_id=params["question"],
                parameter_region=params["policy"],
                regime="unstratified",
                robustness_policy_digest=params["rules"],
                parent_lineage_ref=plan["parent_assignment"],
            )
            refs = {
                name + "_ref": dict(
                    kind=experiments.REF_KIND_IDENTITY_DIGEST_BOUND,
                    digest=identity[name + "_digest"],
                )
                for name in ("dataset", "cost_model", "risk_policy", "portfolio")
            }
            req = experiments.CanonicalExperimentMemoryRecordRequestV1(
                experiment_id=eid,
                experiment_identity=identity,
                hypothesis_id=params["question"],
                hypothesis_fingerprint=fp,
                parent_experiment=None,
                strategy_family=identity["strategy_identity"],
                candidate_role="RESEARCH",
                metrics={},
                robustness_results={},
                regime_results={},
                comparison_status="DEFERRED",
                disposition="RESEARCH_ONLY",
                rejection_reason=None,
                created_at=_utc(sealed["sealed_at_ns"]),
                artifacts=[artifact],
                **refs,
            )
            record = experiments.canonical_record_payload(
                experiments.build_canonical_experiment_memory_record_v1(req)
            )
            register(
                records,
                eid,
                dict(
                    record=record,
                    role=role,
                    region=params["policy"],
                    search_space=params["search_space"],
                    session=pair["split"]["session"],
                    review_ref=pair["review_ref"],
                    status="PLANNED_ONLY",
                ),
            )
    require(len(records) == 2 * len(plan["pairs"]) > 0, "COLLAPSED_REGISTRATION")
    return records


def join_failure(record, failed):
    """The canonical schema checks ID shape. Also bind actual SL02 content and chronology."""
    try:
        failures.validate_failure_parent_v1(record, failed)
    except ValueError as exc:
        raise ValueError("REOPEN_MEMORY_FAILURE_PARENT") from exc


def lookup(records, *, fingerprint, region, failure_class=None, retest=None, known_at=None):
    """Reproduce SL03. OPT owns selection. A reason never grants admission here."""
    unique = {}
    for row in records:
        register(unique, row["failure_record_id"], failures.canonical_record_payload(row))
    result = failures.canonical_record_payload(
        failures.assess_duplicate_hypothesis_v1(
            list(unique.values()),
            hypothesis_fingerprint=fingerprint,
            parameter_region=region,
            failure_class=failure_class,
            known_at=known_at,
        )
    )
    status = "NO_PRIOR_REJECTION"
    if result["detected"]:
        status = "RETEST_REASON_REQUIRED"
        if retest is not None:
            require(
                set(retest) == {"new_evidence", "question", "budget_ref", "reason"}
                and all(isinstance(s, str) and s.strip() for s in retest.values())
                and all(
                    re.fullmatch(r"[a-f0-9]{64}", retest[k]) for k in ("new_evidence", "budget_ref")
                )
                and all(
                    retest[k].strip().lower()
                    not in {
                        "unknown",
                        "none",
                        "n/a",
                        "default",
                        "unavailable",
                        "null",
                        "na",
                        "implicit",
                    }
                    for k in ("reason", "question")
                )
                and retest["new_evidence"] != retest["budget_ref"]
                and retest["new_evidence"]
                not in {r["digest"] for f in unique.values() for r in f["evidence_refs"]},
                "RETEST_BASIS",
            )
            status = "RETEST_FOR_OPT_REVIEW"
    else:
        require(retest is None, "NO_RETEST_PARENT")
    return dict(assessment=result, status=status, retest=retest, authority="NONE")


def event(
    index,
    *,
    parent,
    source,
    kind,
    gate,
    reason,
    at,
    regime,
    region,
    cost_sensitivity,
    instability,
    evidence,
):
    """Non-result observations remain searchable outside SL03's closed rejection vocabulary."""
    require(
        kind
        in {
            "REFUTED",
            "ABORTED",
            "DATA_GAP",
            "DISCARDED",
            "EXIT_VETO",
            "DEPENDENT",
            "DUPLICATE_REQUEST",
            "ARCHIVED_REQUEST",
            "INCOMPLETE",
            "DEFERRED",
        },
        "EVENT_KIND",
    )
    require(
        all(isinstance(x, str) and x.strip() for x in (parent, source, gate, reason, at, regime))
        and datetime.fromisoformat(at.replace("Z", "+00:00")).tzinfo is not None
        and isinstance(region, dict)
        and region
        and isinstance(evidence, dict)
        and evidence,
        "EVENT_FIELDS",
    )
    # A corrected claim under the same source occurrence is a conflict, not a second example.
    key = digest(dict(parent=parent, source=source, gate=gate))
    register(
        index,
        key,
        dict(
            parent=parent,
            source=source,
            kind=kind,
            gate=gate,
            reason=reason,
            at=at,
            regime=regime,
            region=region,
            cost_sensitivity=cost_sensitivity,
            instability=instability,
            evidence=evidence,
        ),
    )


def history_index(trials, failed, events):
    """Broad historical hints must never become exact-match bans."""
    index = {name: {} for name in ("event", "question", "region", "fingerprint")}

    def add(field, key, ref):
        index.setdefault(field, {}).setdefault(key, []).append(ref)

    for eid, row in trials.items():
        record = row["record"]
        experiments.validate_canonical_experiment_memory_record_v1(record)
        require(
            record["experiment_id"] == eid
            and all(
                record[k] == row[k]
                for k in ("hypothesis_id", "hypothesis_fingerprint", "strategy_family")
            ),
            "TRIAL_INDEX",
        )
        add("question", row["hypothesis_id"], eid)
        add("fingerprint", row["hypothesis_fingerprint"], eid)
        add("region", digest(row["region"]), eid)
        if row.get("search_space"):
            add("search_space", row["search_space"], eid)
    for fid, row in failed.items():
        require(fid == row["failure_record_id"] and row["experiment_id"] in trials, "FAILURE_INDEX")
        trial = trials[row["experiment_id"]]
        join_failure(trial["record"], row)
        add("failure_class", row["failure_class"], fid)
        add("failed_space", trial["search_space"], fid)
        add("family_gate", trial["strategy_family"] + "/" + row["failed_gate"], fid)
        add("failed_region", digest(row["parameter_region"]), fid)
    for key, row in events.items():
        add("event", row["kind"], key)
        add("reason", row["reason"], key)
        add("event_region", digest(row["region"]), key)
    return index


def prior_review(trials, failed, *, known_at, fingerprint, region, family, search_space):
    """Keep broad historical associations separate from the exact OPT retest check."""
    for trial in trials.values():
        validate_research_evidence_known_at_v1(
            evidence_created_at=trial["record"]["created_at"], consumer_created_at=known_at
        )
    exact = lookup(failed.values(), fingerprint=fingerprint, region=region, known_at=known_at)
    index = history_index(trials, failed, {})
    gates = {}
    for fid, row in failed.items():
        trial = trials[row["experiment_id"]]
        if trial["strategy_family"] == family:
            gates.setdefault(row["failed_gate"], set()).add(row["experiment_id"])
    return dict(
        known_at=known_at,
        exact_trials=sorted(index["fingerprint"].get(fingerprint, [])),
        exact_failure=exact,
        same_space_failures=sorted(index.get("failed_space", {}).get(search_space, [])),
        same_region_failures=sorted(index.get("failed_region", {}).get(digest(region), [])),
        failure_modes={k: sorted(v) for k, v in index.get("failure_class", {}).items()},
        family_gate_trials={k: sorted(v) for k, v in gates.items()},
        authority="NONE",
    )


def finish(sealed, planned, trials, failed, events, cases):
    index = history_index(trials, failed, events)
    planned = deepcopy(planned)
    for eid, arm in planned.items():
        record = arm["record"]
        if eid in trials:
            require(digest(record) == digest(trials[eid]["record"]), "EXISTING_EXPERIMENT")
            arm["record_ref"] = eid
            del arm["record"]
            arm["status"] = "EXISTING_REGISTRATION"
        fp = record["hypothesis_fingerprint"]
        arm["prior"] = dict(
            history_status="CHECKED" if trials else "NO_HISTORY",
            search_space=index.get("search_space", {}).get(arm["search_space"], []),
            question=index["question"].get(record["hypothesis_id"], []),
            fingerprint=index["fingerprint"].get(fp, []),
            region=index["region"].get(digest(arm["region"]), []),
            failure=lookup(failed.values(), fingerprint=fp, region=arm["region"]),
        )
    body = dict(
        schema="double_play_memory_report.v1",
        plan_id=sealed["prepared"]["plan_id"],
        seal_sha256=sealed["seal_sha256"],
        assignment=sealed["prepared"]["plan"]["parent_assignment"],
        historical_trials=trials,
        failures=failed,
        events=events,
        cases=cases,
        index=index,
        registrations=planned,
        authority="NONE",
        productive_apply_authorized=False,
        independent_test_allowed=False,
        scope="STEP_09_MATCHED_HISTORY_ONLY",
        diagnostic_input=[
            dict(
                session=pair["split"]["session"],
                review=pair["review_ref"],
                baseline=pair["arms"]["baseline"]["experiment_id"],
                candidate=pair["arms"]["candidate"]["experiment_id"],
                development=pair["split"]["development"],
                excluded=pair["split"]["excluded"],
                disposition="DIAGNOSTIC_ONLY",
            )
            for pair in sealed["prepared"]["plan"]["pairs"]
        ],
    )
    return dict(body=body, sha256=digest(body))


def read_report(report, expected, trusted):
    require(
        digest(expected["body"]) == expected["sha256"] == trusted
        and digest(report) == digest(expected),
        "READBACK",
    )
    b = expected["body"]
    return dict(
        plan_id=b["plan_id"],
        sha256=trusted,
        counts={
            k: len(b[k])
            for k in ("historical_trials", "registrations", "failures", "cases", "events")
        },
        events={k: len(v) for k, v in b["index"]["event"].items()},
        authority="NONE",
        status="REPORT_VERIFIED",
    )
