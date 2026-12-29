"""09b. Ordered receipts under the 09a research lease. No supplier, scheduler or apply."""

from dataclasses import replace
from fractions import Fraction

from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import scheduled_research_decision_v1 as decision
from src.experiments.campaign_reality_gap_return_v1 import derive_late_failure_v1
from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.double_play_offline_cycle_v1 import plain
from src.learning import stunde_null_candidate_v1 as registration
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_candidate_return.v1"
_safe, _utc = shadow._safe, shadow._utc


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_RETURN_" + reason)


def deliver(run, work, packet, chain, envelope):
    """One already received row or one readback. The clock comes from the original owner."""
    _check(set(envelope) == {"registration", "delivery", "trusted"}, "FIELDS")
    duty = registration.inspect(run, work, packet, chain, **envelope["registration"])
    body = read(envelope["delivery"], envelope["trusted"])
    _check(
        duty["status"] == "REGISTERED"
        and set(body) == {"registration", "prefix", "minute"}
        and body["registration"] == digest_v1(duty)
        and isinstance(body["prefix"], list),
        "PARENT",
    )
    base = _safe(work, "candidate-shadow")
    plan = read_v1(_safe(base, "plan.json"))
    key = digest_v1(plan)
    _check(key == duty["plan"], "PLAN")
    now = _utc(shadow._clock())
    pins, funding = shadow.minute_prefix(base, plan, now)
    minute = body["minute"]
    # A retry may replay exactly the last acknowledgement lost in transit.
    retry = minute is not None and pins and body["prefix"] == pins[:-1]
    _check(body["prefix"] == pins or retry, "PREFIX")
    if minute is not None:
        _check(
            set(minute) == {"plan", "close", "requested", "received", "responses"}
            and minute["plan"] == key,
            "MINUTE",
        )
        close = _utc(minute["close"])
        if retry:
            old = read_v1(_safe(base, f"observations/{close.value}.json"))
            _check(digest_v1(dict(minute, recorded=old["recorded"])) == pins[-1], "RETRY")
        else:
            _check(
                len(pins) < plan["count"]
                and close == _utc(plan["first_close"]) + len(pins) * shadow.MINUTE,
                "SEQUENCE",
            )
    marker = _safe(base, "delivery.json")
    metadata = dict(schema=VERSION, registration=body["registration"], plan=key, authority="NONE")
    if marker.exists():
        _check(read_v1(marker) == metadata, "BINDING")
    else:
        _check(
            not pins
            and not any(
                _safe(base, k).exists()
                for k in ("measurement.json", "tape.json", "ready.json", "expired.json")
            ),
            "LEGACY",
        )
    expired = shadow._expiry(base, plan, pins, now)
    if minute is not None and not retry and not expired:
        shadow._funding(
            funding, close, shadow._minute(plan, close, dict(minute, recorded=shadow.core._z(now)))
        )
    publish_v1(marker, metadata)
    if expired:
        path = _safe(base, "expired.json")
        publish_v1(path, expired)
        _check(read_v1(path) == expired, "EXPIRY")
        return dict(
            **expired,
            registration=duty,
            prefix=pins,
            result=None,
            authority="NONE",
            economic_acceptance=False,
        )
    if minute is not None and not retry:
        receipt = shadow.record_minute(
            work,
            close=minute["close"],
            requested=minute["requested"],
            received=minute["received"],
            responses=minute["responses"],
            expected_plan=key,
        )
        pins.append(receipt)
        _check(
            digest_v1(read_v1(_safe(base, f"observations/{close.value}.json"))) == receipt,
            "READBACK",
        )
    # Require an independently confirmed complete tape, not just the final input.
    ready = None
    complete = len(pins) == plan["count"]
    if complete and minute is None:
        publish_v1(_safe(base, "tape.json"), dict(plan=key, tape=digest_v1(pins)))
        ready = shadow.finish_if_due(work, chain)
    result = dict(
        plan=key,
        prefix=pins,
        registration=duty,
        authority="NONE",
        economic_acceptance=False,
        status="VERIFIED" if ready else "WAIT_FOR_ORIGINAL_MINUTES",
        result=ready,
        next_close=None
        if complete
        else shadow.core._z(_utc(plan["first_close"]) + len(pins) * shadow.MINUTE),
    )
    if ready:
        measurement = read_v1(_safe(base, "measurement.json"))
        _check(
            ready == read_v1(_safe(base, "ready.json"))
            and ready["candidate_shadow_evidence"] == digest_v1(measurement)
            and measurement["plan"] == ready["plan"] == key
            and measurement["tape"] == digest_v1(pins)
            and ready["experiment"] == duty["experiment"],
            "RESULT",
        )
        result["comparison"] = comparison(plan, measurement, ready)
    return result


def comparison(plan, measurement, ready):
    """Preserve pre-funding ratio units and the original SL07 verdict, including equality."""
    delta = Fraction(str(measurement["observed"])) - Fraction(str(plan["expected"]))
    failed = abs(delta) > Fraction(str(plan["tolerance"]))
    _check(
        ready["candidate_shadow_evidence"] == digest_v1(measurement)
        and ready["plan"] == measurement["plan"] == digest_v1(plan)
        and ready["experiment"] == plan["question"]["experiment_id"]
        and ready["known"] == measurement["known"]
        and ready["disposition"] == ("REJECTED_REALITY_GAP" if failed else "WITHIN_THRESHOLD")
        and bool(ready["failure"]) == failed
        and ready["next_question"]
        == ("INVESTIGATE_MODEL_DIVERGENCE" if failed else "REPLICATE_INDEPENDENTLY")
        and ready["authority"] == measurement["authority"] == "NONE"
        and ready["funding_cashflow_proven"] is ready["economic_acceptance"] is False,
        "SL07",
    )
    return dict(
        expected=plan["expected"],
        observed=measurement["observed"],
        delta=float(delta),
        tolerance=plan["tolerance"],
        unit="ENGINE_PRE_FUNDING_RETURN_ON_BEGINNING_EQUITY_V1",
        gap=ready["gap"],
        failure=ready["failure"],
        action=ready["next_question"],
    )


def _search(request, archive, eid):
    record = plain(
        build_canonical_advanced_search_v1(request, archived_experiment_artifacts=archive)
    )
    rows = record["candidates"]
    selected = [r for r in rows if r["status"] == "PROPOSED"]
    matches = [r for r in rows if r["experiment_id"] == eid]
    _check(
        len(selected) <= 1
        and len(matches) == 1
        and set(archive) <= {r["experiment_id"] for r in rows},
        "FAMILY",
    )
    return dict(
        proof=digest_v1(record),
        status=matches[0]["status"],
        reasons=matches[0]["duplicate_assessment"]["matching_failure_record_ids"],
        selected=selected[0]["experiment_id"] if selected else None,
        parameters=selected[0]["parameter_region"] if selected else None,
    )


def contrast(plan, measurement, ready, paired, archive, request, *, trusted):
    """Diagnostic SL03 intervention on an independently pinned search. No experiment launch."""
    _check(
        digest_v1(
            dict(
                plan=digest_v1(plan),
                answer=digest_v1(ready),
                archive=archive,
                request=plain(request),
            )
        )
        == trusted
        and request.budget == 1
        and not request.meta_learning_signals
        and not request.meta_learning_identity
        and not request.failure_records,
        "SEARCH",
    )
    result = comparison(plan, measurement, ready)
    cutoff = _utc(request.created_at)
    _check(_utc(ready["known"]) < cutoff <= _utc(shadow._clock()), "CUTOFF")
    eid = ready["experiment"]
    units = {u.research_loop_record["selected_experiment_id"]: u for u in paired}
    _check(
        len(units) == len(paired) == len(archive) and set(units) == set(archive) and eid in units,
        "ARCHIVE",
    )
    unit = units[eid]
    loop = unit.research_loop_record
    _check(
        loop["experiment_record"]["integrity"]["content_sha256"] == plan["question"]["memory"]
        and unit.late_gaps
        and unit.late_gaps[-1]["reality_gap_record_id"] == ready["gap"],
        "SL02",
    )
    gap = unit.late_gaps[-1]
    (dimension,) = gap["dimension_results"]
    refs = {v["ref"]: v["digest"] for v in gap["evidence_refs"]}
    _check(
        gap["metric_definitions"] == result["unit"]
        and dimension["name"] == "pnl"
        and dimension["unit"] == "ratio"
        and dimension["threshold"] == plan["tolerance"]
        and dimension["expected"] == plan["expected"]
        and dimension["observed"] == measurement["observed"]
        and refs
        == {
            eid: plan["question"]["memory"],
            "plan.json": ready["plan"],
            "measurement.json": ready["candidate_shadow_evidence"],
        },
        "EVIDENCE",
    )
    failure = derive_late_failure_v1(loop, gap)
    _check(
        (failure["failure_record_id"] if failure else None) == ready["failure"]
        and (not failure or (unit.late_failures and unit.late_failures[-1] == failure)),
        "SL03",
    )
    delivery = shadow.candidate_feedback(ready, paired, cutoff)
    (question,) = decision._prior_questions(
        [dict(candidate_return=ready, candidate_feedback=delivery)]
    )
    control = _search(request, archive, eid)
    _check(control["status"] == "ALREADY_MEASURED", "CONTROL")
    changed = None
    if failure:
        changed = _search(replace(request, failure_records=(failure,)), archive, eid)
        _check(
            changed["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
            and ready["failure"] in changed["reasons"],
            "EXCLUSION",
        )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            registration_allowed=False,
            training_allowed=False,
            productive_apply_authorized=False,
            request=trusted,
            question=question,
            comparison=result,
            control=control,
            with_failure=changed,
            selection_changed=changed["selected"] != control["selected"] if changed else None,
            hypothesis=dict(
                action=question["action"],
                original=eid,
                native=plan["native"],
                minutes=plan["count"],
                target=result["unit"],
                reference=plan["expected"],
                tolerance=plan["tolerance"],
                proposed=(changed or control)["selected"],
                requires_new_window=True,
            ),
        )
    )


def reopen(work, chain, request, *, trusted):
    """Rebuild the scheduled answer and the paired units from originals at a strict later cutoff."""
    from src.experiments.canonical_native_research_session_v1 import (
        NativeResearchExecutionArchiveV1,
    )

    base = _safe(work, "candidate-shadow")
    plan = read_v1(_safe(base, "plan.json"))
    _check(_utc(request.created_at) <= _utc(shadow._clock()), "CUTOFF")
    _check(
        digest_v1(chain) == plan["chain"] == digest_v1(read_v1(_safe(work, "chain.json"))), "CHAIN"
    )
    ids = {m["experiment_id"]: m["artifact_id"] for m in chain["measurements"]}
    _check(
        len(ids) == len(chain["measurements"]) == len(set(ids.values()))
        and all(pin(k) and pin(v) for k, v in ids.items()),
        "ARCHIVE",
    )
    source = NativeResearchExecutionArchiveV1(
        _safe(work, "offline-ddo-research/" + chain["learning_digest"] + "/native-archive")
    )
    packets = [source._read_packet(i) for i in ids.values()]
    _check(
        all(
            eid
            == m["experiment_id"]
            == x.next_meta_input.research_loop_record["selected_experiment_id"]
            and m["instrument_id"] == plan["question"]["instrument"]
            for eid, (x, m) in zip(ids, packets, strict=True)
        ),
        "PACKETS",
    )
    units = [x.next_meta_input for x, _ in packets]
    row, paired = shadow.prior_return(
        work, chain, packets, units, _utc(request.created_at), read_v1(_safe(base, "ready.json"))
    )
    return contrast(
        plan, read_v1(_safe(base, "measurement.json")), row, paired, ids, request, trusted=trusted
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("minutes", "return", "roles", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "09b" else None)
        for k, v in start.routes(raw).items()
    }
