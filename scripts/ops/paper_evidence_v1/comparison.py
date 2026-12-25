"""One detached Paper entry comparison. No enrollment, order transport or training.

The availability time is attested by the external signers in replay time.
Tape evidence is bound separately, after observation. This is a decision
comparison only, without any conclusion about realized returns.
"""

from copy import deepcopy
from decimal import Decimal
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.ops import offline_paper_cycle_v1 as cycle, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import Sample, digest, require, tape_key, workspace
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
    return dict(
        schema="paper.pair_inputs.v1",
        availability=digest(note),
        profile=digest(profile),
        tape=tape_key(note["session"], samples),
        current_funding=[
            study.plain(s.market.funding_selection.current.receipt)
            if s.market.funding_selection
            else None
            for s in samples
        ],
        authority="NONE",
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
    if prediction:
        require(
            model is not None
            and prediction["model"] == model["version"]
            and prediction["gross"] == model["versions"][-1]["gross"]
            and prediction["session"] == arm.name
            and prediction["card"]["body"]["inputs"]["mode"] == "PAPER",
            "CONSUMER",
        )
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

    revoked.append(output / (digest(note) + ".revoked"))
    archive._check_stopped(revoked)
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
                        key: {k: p[k] for k in ("model", "gross", "expected_net_quote", "choice")}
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
    return dict(
        availability=note,
        inputs=inputs,
        index=i,
        trace=trace,
        common_input=shared,
        point=digest(sample.evidence()),
        reviewed=sample.reviewed,
        versions=[before["version"], after["version"]],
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
