"""04c. Read-only SL-A evidence, sealed research questions and prospective comparisons."""

import json
import re
from decimal import Decimal
from hashlib import sha256

from scripts.ops import paper_episode_learning_handoff_v1 as paper
from scripts.ops import shadow_ddo_learning_handoff_v1 as shadow
from src.experiments import scheduled_core_learning_v1 as core
from src.experiments import scheduled_learning_continuation_v1 as follow
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.learning import stunde_null_v1 as start
from src.learning.deterministic_decision_outcome_v0 import capture_v0 as capture
from src.learning.deterministic_decision_outcome_v0 import (
    learning_outcome_evidence_ingest_v1 as ingest,
)
from src.learning.deterministic_decision_outcome_v0 import (
    self_learning_provenance_eligibility_v1 as gate,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    ProductiveCanonicalPriceProvenanceError,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1 import durable_state_v1 as layers

VERSION = "stunde_null_attribution.v1"
SHADOW = "O4_CONFIRMED_DIRECTION_CORRECT"
PAPER = "PAPER_CLOSED_EPISODE_NET_POSITIVE"
_utc = core._utc


def _require(ok, reason):
    if not ok:
        raise ValueError("SL_A_" + reason)


def _offline():
    _require(
        capture.current_capture_binding_v0() is None
        and layers.SLOT3_TESTNET_L10_V1.get() is None
        and gate._scheduled_case.get() is None
        and gate._archive_surface.get() is None,
        "OFFLINE",
    )


def _file(root, name):
    path = core._safe(root, name)
    _require(path.is_relative_to(root) and path.is_file(), "SOURCE")
    return path


def _folder(case, binding):
    if binding["surface"] == "SHADOW":
        return case / "ledger/shadow-ddo-learning" / binding["review_key"]
    key = binding["measurement"]["episode"]
    _require(re.fullmatch("simulated-accounting:[a-f0-9]{64}", key), "EPISODE")
    return case / "ledger/paper-episodes" / key


def archive_pin(case, work, *, admission_only=False):
    """Fingerprint a selected snapshot. Keep the trusted pin outside the case store."""
    packet = read_v1(_file(case, "admitted.json"))
    b = packet["binding"]
    slot = b["slot"]
    _require(
        type(slot) is int
        and slot in (1, 2, 4, 5)
        and b["surface"] == ("SHADOW" if slot in (1, 4) else "PAPER_EXCHANGE")
        and re.fullmatch(rf"scheduled-[0-9]+-s{slot}", b["session"])
        and pin(b["review_key"])
        and case.name == work.parent.name == b["review_key"]
        and case.parent.name == work.parent.parent.name == b["session"]
        and work.name == "research",
        "CASE",
    )
    folder = _folder(case, b)
    paths = [
        _file(case, "admitted.json"),
        _file(case, "first-observed.json"),
        _file(folder, paper.LEDGER_FILENAME_DEFAULT),
        _file(folder, "result.json"),
        _file(work.parent, "admitted.json"),
    ]
    if admission_only:
        _require(work == case / "research", "SOURCE")
    elif work.exists():
        eid = read_v1(_file(work, "core/intake.json"))["experiment_id"]
        _require(pin(eid), "EXPERIMENT")
        paths += [
            _file(work, "core/observation.json"),
            _file(work, "core/intake.json"),
            _file(work, "core/forward.json"),
            _file(work, "core/" + eid + "/" + follow.RECORD_FILENAME),
        ]
    else:
        _require(slot in (1, 4) and work == case / "research" and not work.is_symlink(), "SOURCE")
    if slot in (1, 4):
        paths.extend([_file(folder, "binding.json"), _file(case, "outcome.json")])
    else:
        paths.append(_file(folder, "measurement.json"))
    return digest_v1([sha256(p.read_bytes()).hexdigest() for p in paths])


def _paper(b, folder, records, bundle, data):
    m = read_v1(folder / "measurement.json")
    item = b["measurement"]
    opening, closing = m["fill_bindings"]
    gross, fees, funding, net = (
        Decimal(m[k]) for k in ("realized_pnl", "fees", "funding_pnl", "simulated_net_pnl")
    )
    _require(
        m["authority"] == "NONE"
        and m["execution_environment"] == "INTERNAL_SIMULATED_EXECUTION"
        and m["outcome_digest"]
        == item["digest"]
        == b["source_digest"]
        == digest_v1({k: v for k, v in m.items() if k != "outcome_digest"})
        and m["episode_id"] == item["episode"]
        and m["session_id"] == b["session"]
        and m["instrument_id"] == b["instrument"]
        and m["venue_native_id"] == b["native"]
        and m["currency"] == item["currency"]
        and m["currency"]
        and m.get("lane_id", f"LANE_{b['slot']}") == f"LANE_{b['slot']}"
        and opening["decision_id"] == item["opening_decision"] == b["decision"]
        and opening["decision_sha256"] == records[b["decision"]]["evidence_hash"]
        and closing["decision_id"] == item["closing_decision"]
        and opening["fill_id"] != closing["fill_id"]
        and [opening["episode_fill_role"], closing["episode_fill_role"]] == ["OPEN", "CLOSE"]
        and _utc(item["decision_at"])
        == _utc(opening["decision_observed_at_utc"])
        <= _utc(opening["fill_event_at_utc"])
        <= _utc(closing["fill_event_at_utc"])
        == _utc(item["close_at"])
        == _utc(m["observed_at_utc"])
        == _utc(b["observed_at"])
        and all(x.is_finite() for x in (gross, fees, funding, net))
        and fees >= 0
        and gross + funding - fees == net
        and all(
            m[k] == data["outcome"][k]
            for k in (
                "currency",
                "fees",
                "funding_pnl",
                "realized_pnl",
                "simulated_net_pnl",
                "slippage_already_reflected_in_fill_prices",
            )
        ),
        "PAPER",
    )
    scope = ingest.derive_learning_state_scope_id_v1(
        session_id=m["episode_id"],
        account_identity=m["session_id"],
        code_sha=m["source_tree_sha256"],
        config_hash=opening["decision_config_sha256"],
    )
    status = "VERIFIED"
    try:
        decision, expected, expected_scope = paper._evaluation(m)
        _require(
            expected_scope == scope
            and decision == records[b["decision"]]
            and bundle == expected
            and core.paper_observation(b, m, paper) == (data["original"], data["outcome"]),
            "PAPER_REPLAY",
        )
    except ProductiveCanonicalPriceProvenanceError as exc:
        # Keep the historical readback, never invent a missing index clock.
        frame = opening["decision_evidence"]["cursor"]["entry_assessment_frame"]
        _require(
            str(exc) == "CURRENT_SCOPE_INDEX_CLOCK_INVALID:original index observation required"
            and "index_clock_json" not in (frame.get("scope_price_source") or {})
            and frame["components"]["parent"]["semantic_digest"] == opening["decision_sha256"]
            and all(
                json.loads(frame["components"][k]["canonical"]) == data["original"][k]
                for k in ("parent", "composition", "entry")
            ),
            "ARCHIVE_ONLY",
        )
        status = "HISTORICAL_ONLY_INDEX_CLOCK_MISSING"
    return scope, status, int(net > 0)


def _shadow(b, case, folder, records, bundle, data):
    receipt = json.loads((case / "outcome.json").read_bytes())
    original = shadow.require_current_double_play_bundle_v1(
        records_by_id=records, decision_event_ref=b["decision"]
    )
    expected, _, measurement, info = shadow._evaluate(
        receipt, records, trading_epoch=original.trading_epoch
    )
    projection = core.shadow_observation(b, records, original, receipt)
    binding = read_v1(folder / "binding.json")
    _require(
        expected == bundle
        and measurement == binding["measurement"]
        and info == binding["evaluation_information_set"]
        and binding["original_record_hashes"] == {k: r["content_hash"] for k, r in records.items()}
        and binding["cycle_key"] == b["review_key"]
        and binding["authority"] == "NONE"
        and binding["outcome_receipt_digest"] == b["source_digest"]
        and (data is None or projection == (data["original"], data["outcome"])),
        "SHADOW",
    )
    direction = core._direction(projection[0].get("composition") or {})
    move = measurement["log_return"]
    target = None if not direction or move == 0 else int((move > 0) == (direction == "bull"))
    scope = ingest.derive_learning_state_scope_id_v1(
        session_id=b["session"],
        code_sha=bundle["outcome"]["code_sha"],
        config_hash=bundle["outcome"]["config_hash"],
    )
    return scope, "VERIFIED", target


def audit(case, work, *, trusted):
    return _audit(case, work, trusted=trusted, admission_only=False)


def admitted_sample(case, *, trusted):
    """Read one verified role outcome. No MA trial, model or synthetic SL02 entry required."""
    return _audit(case, case / "research", trusted=trusted, admission_only=True)


def _audit(case, work, *, trusted, admission_only):
    """Verify existing offline artifacts only. Never invoke admission, collection or execution."""
    _offline()
    _require(archive_pin(case, work, admission_only=admission_only) == trusted, "PIN")
    packet = read_v1(case / "admitted.json")
    b = packet["binding"]
    folder = _folder(case, b)
    result = read_v1(folder / "result.json")
    data = read_v1(work / "core/observation.json") if not admission_only and work.exists() else None
    _require(
        packet == read_v1(work.parent / "admitted.json")
        and read_v1(case / "first-observed.json") == b
        and result["authority"] == packet["authority"] == b["authority"] == "NONE",
        "ADMISSION",
    )
    with gate.offline_test_intake_v1(b["surface"]):
        rows = [
            dict(x)
            for x in paper.AppendOnlyDdoLedgerV0(folder / paper.LEDGER_FILENAME_DEFAULT).read_all()
        ]
        records = {r["record_id"]: r for r in rows[:-4]}
        outcome, attr, cf, state = rows[-4:]
        bundle = dict(outcome=outcome, attribution=attr, counterfactual=cf)
        decision = records[b["decision"]]
        prov = outcome["outcome_evidence_provenance"]
        _require(
            decision["schema_name"] == "decision_event"
            and prov["decision_event_ref"] == b["decision"]
            and prov["lineage_digest"] == b["source_digest"]
            and prov["provenance_digest"] == b["provenance"]
            and prov["instrument_id"] == b["instrument"]
            and prov["venue_native_id"] == b["native"]
            and state["code_sha"] == decision["code_sha"]
            and state["config_hash"] == decision["config_hash"]
            and (
                data is None
                or (
                    data["producer"] == state["code_sha"] and data["config"] == state["config_hash"]
                )
            )
            and _utc(decision["event_time_utc"])
            == _utc(b["measurement"]["decision_at"])
            == _utc(prov["decision_timestamp_utc"])
            < _utc(prov["evaluation_timestamp_utc"])
            == _utc(b["observed_at"])
            <= _utc(state["last_event_time_utc"])
            <= _utc(b["known_at"]),
            "LINEAGE",
        )
        if b["surface"] == "SHADOW":
            scope, status, target = _shadow(b, case, folder, records, bundle, data)
            binding = read_v1(folder / "binding.json")
            _require(
                result == shadow._result(binding, digest_v1(binding), state)
                and binding["learning_state_record_ref"] == state["record_id"]
                and binding["evaluation_bundle_fingerprint"]
                == state["evaluation_bundle_fingerprint"],
                "HANDOFF",
            )
        else:
            if admission_only:
                original, actual = core.paper_observation(
                    b, read_v1(folder / "measurement.json"), paper
                )
                data = dict(
                    original=original,
                    outcome=actual,
                    horizon=packet["learning_evidence"]["evaluation_horizon"],
                )
            scope, status, target = _paper(b, folder, records, bundle, data)
            _require(
                result["measurement"] == read_v1(folder / "measurement.json")
                and result["optimization_admission"] == packet["optimization_admission"],
                "HANDOFF",
            )
        fingerprint = ingest.validate_evaluation_bundle_for_ingest_v1(**bundle)[
            "evaluation_bundle_fingerprint"
        ]
        sid = ingest.derive_learning_state_record_id_v1(
            state_scope_id=scope, fingerprint=fingerprint
        )
        expected = ingest.reduce_learning_state_transition_v1(
            state_scope_id=scope,
            bundle=bundle,
            prior_state=None,
            record_id=sid,
            event_time_utc=outcome["event_time_utc"],
            correlation_id=outcome["correlation_id"],
            cycle_id=outcome["cycle_id"],
        )
        _require(
            state == expected
            and state["state_version"] == 1
            and state["decision_event_ref"] == b["decision"],
            "STATE",
        )
        evidence = paper.export_learning_evidence_from_state_v1(state)
        _require(
            evidence == result["learning_evidence"] == packet["learning_evidence"]
            and (
                data is None
                or (
                    evidence["outcome_semantic_class"] == data["outcome"]["kind"]
                    and evidence["evaluation_horizon"] == data["horizon"]
                )
            ),
            "EXPORT",
        )
        admitted = dict(
            paper.validate_canonical_optimization_universe_learning_input_v1(
                paper.CanonicalOptimizationUniverseLearningInputRequestV1(
                    learning_evidence=evidence
                )
            )
        )
        _require(
            admitted == packet["optimization_admission"]
            and admitted["status"] == paper.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT,
            "OPT",
        )
    if admission_only:
        _require(
            status == "VERIFIED" and archive_pin(case, work, admission_only=True) == trusted,
            "ADMITTED",
        )
        if b["surface"] == "SHADOW":
            own = shadow.require_current_double_play_bundle_v1(
                records_by_id=records, decision_event_ref=b["decision"]
            )
            original, actual = core.shadow_observation(
                b, records, own, json.loads((case / "outcome.json").read_bytes())
            )
        _require(evidence["outcome_semantic_class"] == actual["kind"], "TARGET")
        return dict(
            scope=dict(
                slot=b["slot"],
                native=b["native"],
                instrument=b["instrument"],
                surface=b["surface"],
                producer=state["code_sha"],
                config=state["config_hash"],
                horizon=evidence["evaluation_horizon"],
                currency=actual.get("currency"),
                target="O4_CONFIRMED_DIRECTION_CORRECT"
                if b["surface"] == "SHADOW"
                else "PAPER_CLOSED_EPISODE_NET_POSITIVE",
            ),
            case=b["session"] + "/" + b["review_key"],
            source=b["source_digest"],
            decision=b["decision"],
            decision_at=b["measurement"]["decision_at"],
            known_at=b["known_at"],
            learning_digest=evidence["content_hash"],
            context=follow._context(dict(original=original)),
            value=target,
        )
    if data is None:
        _require(archive_pin(case, work) == trusted, "READBACK")
        return sealed(
            dict(
                schema=VERSION,
                archive=trusted,
                records=[x["content_hash"] for x in rows],
                state=sid,
                export=evidence["content_hash"],
                optimization=admitted["result_digest"],
                status="MEMORY_ABSENT",
                decision=b["decision"],
                session=b["session"],
                target=target,
                sample=None,
                plan=None,
                measurement=None,
                n=None,
                action=None,
                pending_proven=False,
                authority="NONE",
            )
        )
    intake = read_v1(work / "core/intake.json")
    ref = dict(
        experiment_id=intake["experiment_id"],
        intake_digest=digest_v1(intake),
        status=intake["status"],
        action=intake["action"],
        direction=intake["direction_status"],
    )
    core.read_core_observation(work, ref, evidence, digest_v1(packet))
    sample = follow._sample(work)
    forward = follow.forward_test(work)
    plan = read_v1(work / "core/forward.json")
    _require(
        sample["value"] == target
        and sample["scope"]["target"] == (SHADOW if b["surface"] == "SHADOW" else PAPER)
        and digest_v1(plan) == forward["digest"]
        and plan["action"] == "HOLD"
        and plan["productive_apply_authorized"] is False
        and archive_pin(case, work) == trusted,
        "READBACK",
    )
    return sealed(
        dict(
            schema=VERSION,
            archive=trusted,
            records=[x["content_hash"] for x in rows],
            state=sid,
            export=evidence["content_hash"],
            optimization=admitted["result_digest"],
            sample=sample,
            plan=forward["digest"],
            status=status,
            action=plan["action"],
            direction=ref["direction"],
            n=plan["model"]["n"],
            measurement=plan["measurement"],
            pending_proven=False,
            authority="NONE",
        )
    )


def _forecast(plan, context):
    if not plan or not context:
        return None
    cell = plan["model"]["by_context"].get(digest_v1(context))
    return cell["probability"] if cell else None


def _read_plan(work, trusted):
    plan = read_v1(_file(work, "core/forward.json"))
    summary = follow.forward_test(work)
    _require(
        summary["digest"] == digest_v1(plan) == trusted
        and plan["action"] == "HOLD"
        and plan["authority"] == "NONE"
        and plan["productive_apply_authorized"] is False,
        "PLAN",
    )
    return plan


def pending(
    *, scope, session, decision, decision_at, original, issued_at, deadline, role, previous
):
    """Seal a question before the outcome. The caller retains its pin and immutable receipt."""
    _offline()
    slot = scope["slot"]
    target, surface, horizon = (
        (SHADOW, "SHADOW", "N_BARS")
        if slot in (1, 4)
        else (PAPER, "PAPER_EXCHANGE", "SIMULATED_POSITION_LIFECYCLE")
    )
    _require(
        role == "development"
        and type(slot) is int
        and slot in (1, 2, 4, 5)
        and re.fullmatch(rf"scheduled-[0-9]+-s{slot}", session)
        and (scope["target"], scope["surface"], scope["horizon"]) == (target, surface, horizon)
        and (scope["currency"] is None if target == SHADOW else bool(scope["currency"]))
        and all(
            scope[k] for k in ("native", "instrument", "producer", "config", "git_sha", "strategy")
        )
        and decision
        and _utc(decision_at) <= _utc(issued_at) < _utc(deadline),
        "QUESTION",
    )
    context = follow._context({"original": original})
    plan = None
    parent = None
    if previous is not None:
        work, parent = previous
        plan = _read_plan(work, parent)
        old = plan["sample"]
        earlier = read_v1(_file(work.parent, "pending.json"))
        _require(
            earlier["role"] == "development"
            and earlier["phase"] == "PENDING"
            and earlier["authority"] == "NONE"
            and earlier["decision"] == old["decision"]
            and earlier["scope"] == old["scope"] == scope
            and old["case"].split("/")[0] != session
            and old["decision"] != decision
            and _utc(plan["frozen_at"]) < _utc(decision_at),
            "PREDECESSOR",
        )
    return sealed(
        dict(
            schema=VERSION,
            phase="PENDING",
            role=role,
            authority="NONE",
            scope=scope,
            session=session,
            decision=decision,
            original_digest=digest_v1(
                dict(
                    decision=decision,
                    parent=original.get("parent"),
                    entry=original.get("entry"),
                    composition={
                        k: v
                        for k, v in (original.get("composition") or {}).items()
                        if k != "semantic_digest"
                    },
                )
            ),
            decision_at=decision_at,
            issued_at=issued_at,
            deadline=deadline,
            previous=parent,
            context=context,
            probability=_forecast(plan, context),
            action=plan["action"] if plan else None,
        )
    )


def unanswered(question, *, trusted, as_of):
    _offline()
    q = read(question, trusted)
    _require(
        q["schema"] == VERSION
        and q["phase"] == "PENDING"
        and q["authority"] == "NONE"
        and q["role"] == "development"
        and _utc(q["decision_at"]) <= _utc(q["issued_at"]) < _utc(q["deadline"])
        and _utc(q["issued_at"]) <= _utc(as_of),
        "PENDING",
    )
    return sealed(
        dict(
            question=trusted,
            as_of=as_of,
            authority="NONE",
            value=None,
            status="EXPIRED" if _utc(as_of) > _utc(q["deadline"]) else "PENDING",
        )
    )


def _development_rows(entries):
    """Verify a development prefix before the next observation is supplied."""
    _offline()
    history = []
    results = []
    sessions = set()
    for case, work, question_pin, source_pin in entries:
        q = read_v1(_file(case, "pending.json"))
        _require(digest_v1(q) == question_pin, "QUESTION_PIN")
        proof = audit(case, work, trusted=source_pin)["body"]
        _require(proof["status"] == "VERIFIED", "HISTORICAL_ONLY")
        plan = _read_plan(work, proof["plan"])
        sample = plan["sample"]
        data = read_v1(_file(work, "core/observation.json"))
        b = data["binding"]
        if b["surface"] == "SHADOW":
            start_time = data["outcome"]["horizon_start"]
        else:
            measurement = read_v1(_folder(case, b) / "measurement.json")
            start_time = measurement["fill_bindings"][0]["fill_event_at_utc"]
        previous = history[-1] if history else None
        _require(
            b["session"] not in sessions
            and sample == proof["sample"]
            and _utc(q["issued_at"]) <= _utc(start_time)
            and _utc(q["issued_at"])
            < _utc(b["observed_at"])
            <= _utc(sample["known_at"])
            <= _utc(q["deadline"])
            and _utc(sample["known_at"]) <= _utc(sample["created_at"]) <= _utc(plan["frozen_at"]),
            "TIMELINE",
        )
        sessions.add(b["session"])
        expected = pending(
            scope=sample["scope"],
            session=b["session"],
            decision=sample["decision"],
            decision_at=sample["decision_at"],
            original=data["original"],
            issued_at=q["issued_at"],
            deadline=q["deadline"],
            role=q["role"],
            previous=(last_work, digest_v1(previous)) if previous else None,
        )
        _require(expected["sha256"] == question_pin and expected["body"] == q, "QUESTION_BINDING")
        _require(
            digest_v1(follow._plan(sample, plan["frozen_at"], history)) == proof["plan"], "ANCESTRY"
        )
        # Score the identical new input against the actual parent and its immediate predecessor.
        without = history[-2] if len(history) > 1 else None
        control = follow._score(without, sample)
        score = follow._score(previous, sample)
        _require(
            plan["measurement"] == score
            and (
                score is None
                or (
                    score["source_plan"] == q["previous"]
                    and score["probability"] == q["probability"]
                )
            ),
            "READER",
        )
        included = sample["value"] is not None and sample["context"] is not None
        prior_model = follow._fit([x["sample"] for x in history])
        _require(
            (not previous or prior_model == previous["model"])
            and plan["model"]["n"] == prior_model["n"] + int(included),
            "CONTRIBUTION",
        )
        paired = score is not None and control is not None
        results.append(
            dict(
                question=question_pin,
                issued_at=q["issued_at"],
                decision_at=q["decision_at"],
                deadline=q["deadline"],
                observed_at=b["observed_at"],
                known_at=b["known_at"],
                created_at=sample["created_at"],
                original_digest=q["original_digest"],
                archive=source_pin,
                decision=sample["decision"],
                scope=sample["scope"],
                session=b["session"],
                experiment=sample["experiment"],
                learning_digest=sample["learning_digest"],
                value=sample["value"],
                previous=q["previous"],
                without_plan=digest_v1(without) if without else None,
                context=digest_v1(q["context"]),
                probability=q["probability"],
                without_probability=_forecast(without, q["context"]),
                measurement=score,
                without_measurement=control,
                brier_improvement=control["brier"] - score["brier"] if paired else None,
                action=q["action"],
                without_action=without["action"] if without else None,
                next_action=plan["action"],
                next_question=plan["next_hypothesis"],
                retests=plan["representation"]["evaluation"],
                included=included,
                n_before=prior_model["n"],
                n_after=plan["model"]["n"],
                model_before=digest_v1(prior_model),
                model_after=digest_v1(plan["model"]),
                next_plan=proof["plan"],
                frozen_at=plan["frozen_at"],
            )
        )
        _require(
            archive_pin(case, work) == source_pin
            and digest_v1(read_v1(_file(case, "pending.json"))) == question_pin,
            "CHANGED",
        )
        history.append(plan)
        last_work = work
    return results


def development(entries):
    """Replay the entire ordered series. Each entry supplies independent pre/post pins."""
    results = _development_rows(entries)
    _require(len(results) >= 3, "SERIES")
    return sealed(
        dict(
            schema=VERSION,
            rows=results,
            authority="NONE",
            productive_apply_authorized=False,
            trading_decision_effect=None,
            independent_quality_proven=False,
        )
    )


def project(raw, report, *, report_pin):
    b = read(report, report_pin)
    keys = ("archive", "development", "tests", "matrix", "n1")
    _require(
        set(b) == {"schema", "register", "authority", *keys}
        and b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and all(pin(b[k]) for k in keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "04c" else None)
        for k, v in start.routes(raw).items()
    }
