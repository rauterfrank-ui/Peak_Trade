"""One detached Paper entry comparison. No enrollment, order transport or training.

The availability time is attested by the external signers in replay time.
The decision and its subsequent opportunity measurement have separate
signed inputs. Neither is a realized account return.
"""

from copy import deepcopy
from decimal import Decimal
from math import isfinite
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.ops import offline_paper_cycle_v1 as cycle, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import (
    Sample,
    digest,
    followup,
    require,
    tape_key,
    workspace,
)
from src.experiments.flat_entry_study_v1 import settle
from src.ops.instrument_card_stream_v1 import paper_budget_source_v1
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.master_v2_card_precheck_v1 import EntryCardV1, review_entry_cards_v1
from src.ops.ranked_slot_run_source_v1 import (
    read_ranked_paper_slot_v1,
    read_paper_entry_admission_v1,
)
from . import archive


def availability(result, session, available, expires):
    return dict(
        schema="paper.pair_available.v1",
        result=result,
        session=session,
        available=available,
        expires=expires,
        authority="NONE",
    )


def evidence(note, profile, samples):
    return _inputs(note, digest(profile), samples)


def _inputs(note, profile_key, samples):
    return dict(
        schema="paper.pair_inputs.v1",
        availability=digest(note),
        profile=profile_key,
        tape=tape_key(note["session"], samples),
        current_funding=[
            study.plain(s.market.funding_selection.current.receipt)
            if s.market.funding_selection
            else None
            for s in samples
        ],
        authority="NONE",
    )


def _model_change(before, after):
    """Report the last contribution separately from any downstream decision."""
    old, new = before["versions"][-1], after["versions"][-1]
    require(new["parent"] == before["version"] and new["count"] == old["count"] + 1, "PARENT")
    return dict(
        session=after["rows"][-1]["session"],
        receipt=new["receipt"],
        known=new["known"],
        before_count=old["count"],
        after_count=new["count"],
        before_gross=old["gross"],
        after_gross=new["gross"],
        gross_delta=new["gross"] - old["gross"],
        gross_changed=new["gross"] != old["gross"],
    )


def _verify_prediction(prediction, model, name, sample):
    """Check the estimate and the consumer's quote-valued cost comparison."""
    require(model is not None, "CONSUMER")
    estimate = model["versions"][-1]
    card = prediction["card"]
    report = card["body"]
    require(
        prediction["model"] == model["version"]
        and prediction["plan"] == model["plan"]
        and type(prediction["gross"]) is float
        and prediction["gross"] == estimate["gross"]
        and type(prediction["standard_error"]) is float
        and prediction["standard_error"] == estimate["standard_error"]
        and prediction["session"] == name
        and prediction["authority"] == "NONE"
        and card["sha256"] == canonical_digest_v1(report)
        and report["inputs"]["mode"] == "PAPER"
        and report["inputs"]["sources"] == sample.market.source_hashes
        and report["side"] == model["plan"]["side"]
        and report["horizon_minutes"] == model["plan"]["minutes"]
        and report["decision_unix"] == sample.reviewed
        and report["book_event"] == sample.market.book_event_unix
        and report["event"] == sample.market.market_event_unix,
        "CONSUMER",
    )
    net = estimate["gross"] * float(report["notional_quote"]) - float(report["total_cost_quote"])
    require(
        isfinite(net)
        and type(prediction["expected_net_quote"]) is float
        and prediction["expected_net_quote"] == net
        and type(prediction["control_net_quote"]) is int
        and prediction["control_net_quote"] == 0
        and prediction["choice"] == ("ENTER" if net > 0 else "WAIT"),
        "CONSUMER_NET",
    )


def _step(arm, sample, model):
    row = cycle._enter(arm.session, arm.cards, sample, model, Decimal(arm.plan["limit"]), True)
    require(row.get("orders_sent", 0) == row.get("permits_created", 0) == 0, "SIDE_EFFECT")
    event = dict(
        result=study.plain(row),
        point=sample.evidence(),
        account=arm.session.accounting.to_durable_dict(),
    )
    prediction = study._prediction(event)
    if prediction is not None:
        _verify_prediction(prediction, model, arm.name, sample)
    if row.get("fill"):
        require(
            prediction
            and row["status"] == "FIRST_FILL_BOOKED"
            and arm.session.accounting.fill_order == [row["fill"]["fill_id"]],
            "FILL",
        )
    return event


def _common_input(runs):
    rows = [events[-1] for events in runs.values()]
    if not any(study._prediction(row) for row in rows):
        return None
    fields = ("book_digest", "mark_digest", "budget_digest", "available_usdc", "sides")
    reviews = [row["result"]["entry_review"] for row in rows]
    original = {key: reviews[0][key] for key in fields}
    require(
        all(all(review[key] == value for key, value in original.items()) for review in reviews[1:]),
        "PAIR_INPUTS",
    )
    return original


def _check_capture(name, sample, previous_poll):
    sources = sample.market.source_observations
    capture, _, label = sources["mark"].pretrade_decision_id.rpartition(":")
    session, _, poll = capture.rpartition(":")
    require(
        session == name
        and label == "mark"
        and poll.isascii()
        and poll.isdecimal()
        and int(poll) > previous_poll
        and (previous_poll >= 0 or poll == "0")
        and all(
            key == "funding" or row.pretrade_decision_id == f"{capture}:{key}"
            for key, row in sources.items()
        ),
        "CAPTURE_SESSION",
    )
    return int(poll)


@study.accounting_decimal_context_v1()
def compare(output, note, profile, samples, *, anchors, signatures, evidence_signatures):
    """Stop the three isolated accounts at the first action difference, block or fill."""
    decision, _, _, _ = _replay(
        output, note, profile, samples, anchors, signatures, evidence_signatures
    )
    return decision


def validate_entry(plan, after, latest, note, profile, samples):
    """Check the prospective input before attestation and again at the actual reader."""
    require(samples and all(type(s) is Sample for s in samples), "SAMPLES")
    name, start, end = note["session"], note["available"], note["expires"]
    target = plan["target"]
    require(
        name in plan["comparison"] + plan["replication"]
        and latest <= start
        and after["versions"][-1]["known"] < start
        and max(start, target["holdout"])
        < min(samples[0].market.market_event_unix, samples[0].market.book_event_unix)
        and samples[-1].booked < min(end, samples[0].market.observed_unix + 7200),
        "WINDOW",
    )
    _validate_ranked(plan, name, profile, samples)


def _validate_ranked(plan, name, profile, samples):
    require(
        profile["session_id"] == name
        and profile["lane"] == samples[0].market.slot.lane_id
        and profile["authority"] == "NONE"
        and profile["surface"] == "PAPER_EXCHANGE",
        "PROFILE",
    )
    assignment, slot = read_ranked_paper_slot_v1(profile)
    admission = read_paper_entry_admission_v1(profile, assignment)
    require(
        admission.selection.repository_sha == plan["revision"] and slot == samples[0].market.slot,
        "SELECTION",
    )
    previous = None
    poll = -1
    for sample in samples:
        sample.verify(plan, previous)
        poll = _check_capture(name, sample, poll)
        previous = sample


def _replay(output, note, profile, samples, anchors, signatures, evidence_signatures):
    note, profile, anchors = deepcopy((note, profile, anchors))
    samples = tuple(samples)
    require(samples and all(type(s) is Sample for s in samples), "SAMPLES")
    name, start, end = note["session"], note["available"], note["expires"]
    require(
        study._time(start)
        and study._time(end)
        and start < end
        and note == availability(note["result"], name, start, end),
        "AVAILABILITY",
    )
    study._signed(anchors, signatures, ("mandate", "reviewer"), note)
    inputs = evidence(note, profile, samples)
    study._signed(anchors, evidence_signatures, ("producer", "reviewer"), inputs)
    plan, before, after, latest, revoked = archive.read_pair(
        output, note["result"], anchors=anchors
    )
    validate_entry(plan, after, latest, note, profile, samples)
    revoked.append(output / (digest(note) + ".revoked"))
    archive._check_stopped(revoked)
    decision, arms, _ = _simulate(plan, note, profile, samples, inputs, before, after, revoked)
    return decision, plan, revoked, arms["wait"].session


def _simulate(plan, note, profile, samples, inputs, before, after, revoked):
    """Run the same ranked entry and expose its isolated accounts for bounded follow-through."""
    name = note["session"]
    models = dict(before=before, after=after, wait=None)
    runs = {key: [] for key in models}
    trace = []
    with TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        workspace(base)
        arms = {
            key: cycle.Portfolio(
                base / key, name, plan, samples[0].market, model, selections=[profile]
            )
            for key, model in models.items()
        }
        for i, sample in enumerate(samples):
            require(
                len({digest(arm.session.accounting.to_durable_dict()) for arm in arms.values()})
                == 1,
                "ACCOUNT",
            )
            for key, arm in arms.items():
                require(not any(os.path.lexists(p) for p in revoked), "REVOKED")
                runs[key].append(_step(arm, sample, models[key]))
            shared = _common_input(runs)
            trace.append(
                dict(
                    point=digest(sample.evidence()),
                    reviewed=sample.reviewed,
                    common_input=digest(shared) if shared else None,
                    actions={key: study._action(rows[-1]) for key, rows in runs.items()},
                    predictions={
                        key: dict(
                            model=p["model"],
                            gross=p["gross"],
                            standard_error=p["standard_error"],
                            expected_net_quote=p["expected_net_quote"],
                            choice=p["choice"],
                            cost_quote=p["card"]["body"]["total_cost_quote"],
                            notional_quote=p["card"]["body"]["notional_quote"],
                            quote=plan["quote"],
                            control_net_quote=p["control_net_quote"],
                            prediction=digest(p),
                        )
                        for key, rows in runs.items()
                        if (p := study._prediction(rows[-1]))
                    },
                )
            )
            if study._action(runs["before"][-1]) != study._action(runs["after"][-1]) or any(
                rows[-1]["result"]["status"] in ("FIRST_FILL_BOOKED", "BLOCKED")
                or rows[-1]["result"]
                .get("entry_review", {})
                .get("paper_comparison", {})
                .get("blocked")
                for rows in runs.values()
            ):
                break
    contrast = study._contrast(runs["before"], runs["after"])
    archive._check_stopped(revoked)
    require(inputs == evidence(note, profile, samples), "CHANGED")
    decision = dict(
        availability=note,
        inputs=inputs,
        index=i,
        trace=trace,
        common_input=shared,
        point=digest(sample.evidence()),
        reviewed=sample.reviewed,
        versions=[before["version"], after["version"]],
        model_change=_model_change(before, after),
        contrast=contrast,
        arms={
            key: dict(
                action=study._action(rows[-1]),
                comparison=rows[-1]["result"].get("entry_review", {}).get("paper_comparison"),
                account=digest(rows[-1]["account"]),
            )
            for key, rows in runs.items()
        },
        authority="NONE",
        automatic_followup=False,
    )
    return decision, arms, runs


def followup_evidence(decision, later):
    """The producer and reviewer attest the exact decision and ordered continuation."""
    return dict(
        schema="paper.pair_followup.v1",
        decision=digest(decision),
        continuation=_inputs(decision["availability"], decision["inputs"]["profile"], later),
        authority="NONE",
    )


def _decision_key(original):
    # The per-attempt replay receipt belongs to one isolated execution.
    # Its original value stays signed. Compare all other fields across runs.
    decision = deepcopy(original)
    effect = decision["contrast"]["first_action_change"]
    if effect:
        require(
            digest(effect.pop("attempts"))
            == digest(
                [decision["arms"][key]["comparison"]["attempts"] for key in ("before", "after")]
            ),
            "ATTEMPTS",
        )
    for arm in decision["arms"].values():
        for attempt in (arm["comparison"] or {}).get("attempts", []):
            require(study.is_digest_v1(attempt.pop("replay")), "REPLAY")
    return digest(decision)


def _opportunity(prediction, card, review):
    try:
        return settle(prediction, digest(prediction), card, review)
    except ValueError as exc:
        if str(exc) != "FLAT_STUDY_UNMEASURED":
            raise
        return None


def _first_point(decision, plan, samples, later):
    # Check the whole continuation, including rows after the selected point.
    first = None
    previous = samples[-1]
    for i, sample in enumerate(samples + later):
        require(_check_capture(decision["availability"]["session"], sample, i - 1) == i, "POLL_GAP")
        if i < len(samples):
            continue
        sample.verify(plan, previous)
        previous = sample
        if first is None and followup(sample, decision["reviewed"], plan["target"]):
            first = (i, sample)
    return first


def _scores(control, point, predictions):
    market = point.market
    # Both hypothetical exits use the untouched flat control, never the filled account.
    require(not control.accounting.fill_order and control.accounting.position is None, "CONTROL")
    budget = paper_budget_source_v1(lambda: control)(market=market, now=point.reviewed)
    card = EntryCardV1(control.bound, market, budget)
    lane = market.slot.lane_id
    review = review_entry_cards_v1({lane: card}, now=point.reviewed)[lane]
    return {key: _opportunity(p, card, review) for key, p in predictions.items()}


@study.accounting_decimal_context_v1()
def measure(
    output,
    note,
    profile,
    samples,
    later,
    *,
    original,
    anchors,
    signatures,
    evidence_signatures,
    followup_signatures,
):
    """Rebuild the signed comparison first. Only the first mature book can settle it."""
    samples, later = tuple(samples), tuple(later)
    anchors, original = deepcopy((anchors, original))
    require(all(type(s) is Sample for s in later), "SAMPLES")
    proof = followup_evidence(original, later)
    study._signed(anchors, followup_signatures, ("producer", "reviewer"), proof)
    decision, plan, revoked, control = _replay(
        output, note, profile, samples, anchors, signatures, evidence_signatures
    )
    return _settle(original, decision, plan, profile, samples, later, proof, revoked, control)


def _settle(original, decision, plan, profile, samples, later, proof, revoked, control):
    case = _decision_key(decision)
    require(_decision_key(original) == case, "DECISION")
    note = decision["availability"]
    target = plan["target"]
    start = decision["reviewed"]
    due = start + 60 * target["minutes"]
    require(samples[-1].booked < due, "DECISION_PREFIX")
    require(
        not later
        or later[-1].booked < min(note["expires"], samples[0].market.observed_unix + 7200),
        "WINDOW",
    )
    predictions = {}
    for key in ("before", "after"):
        prediction = (decision["arms"][key]["comparison"] or {}).get("prediction")
        require(
            prediction
            and prediction["plan"] == target
            and prediction["card"]["body"]["decision_unix"] == start,
            "PAIR_FORECAST",
        )
        predictions[key] = prediction
    deadline = samples[decision["index"]].market.trade_deadline
    first = _first_point(decision, plan, samples, later)
    result = dict(
        schema="paper.pair_outcome.v1",
        case=case,
        inputs=proof,
        session=note["session"],
        partition="comparison" if note["session"] in plan["comparison"] else "replication",
        point=decision["point"],
        start=start,
        due=due,
        target=target,
        sources={
            key: dict(model=p["model"], prediction=digest(p), choice=p["choice"])
            for key, p in predictions.items()
        },
        status="UNMEASURED",
        reason="LATE"
        if (later or samples)[-1].reviewed > due + target["max_lag"]
        else "NO_MATURE_POINT",
        observation=None,
        scores=None,
        authority="NONE",
        automatic_followup=False,
        training_target=False,
    )
    if first:
        index, point = first
        result["observation"] = dict(
            index=index, point=digest(point.evidence()), known=point.reviewed
        )
        if any(
            s.market.trade_deadline != deadline or s.booked >= deadline
            for s in (samples + later)[decision["index"] : index + 1]
        ):
            result["reason"] = "FUNDING_OR_EXPIRY_UNRESOLVED"
        else:
            scores = _scores(control, point, predictions)
            if all(scores.values()):
                result.update(status="MEASURED", reason=None, scores=scores)
            else:
                result["reason"] = "UNMEASURED_OPPORTUNITY"
    require(
        proof == followup_evidence(original, later)
        and decision["inputs"] == evidence(note, profile, samples),
        "CHANGED",
    )
    archive._check_stopped(revoked)
    return result
