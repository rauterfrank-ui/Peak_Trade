"""Offline diagnostic of rejected comparisons. Never a DDO label or entry permit."""

from collections import Counter
from decimal import Decimal as D
from math import fsum

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.scheduled_core_learning_v1 import _require
from src.experiments.scheduled_learning_continuation_v1 import _fit, _score
from src.experiments.scheduled_learning_feedback_v1 import representation
from src.ops.slot_entry_followup_v1 import FIELD, _Tracker, _review

QUESTION = "DOES_PRIOR_NET_SIGN_IMPROVE_HYPOTHETICAL_GAIN_FORECAST"
FEATURE = "prior_net_sign"


def _sample(r):
    prior, net = D(r["prior_mean_quote"]), D(r["net_quote"])
    _require(prior.is_finite() and net.is_finite(), "REJECTION_AMOUNT")
    sign = "POSITIVE" if prior > 0 else "NEGATIVE" if prior < 0 else "ZERO"
    return dict(
        source=r["source"],
        start=r["start"],
        known_at=r["known_at"],
        timing=r["status"],
        book_lag_s=r["book_lag_s"],
        mark_lag_s=r["mark_lag_s"],
        prior_mean_quote=r["prior_mean_quote"],
        net_quote=r["net_quote"],
        comparison=r["versus_flat"],
        context={FEATURE: sign},
        value=int(net > 0),
    )


def _verify_costs(c, qty, unit, fee, slip):
    sign = 1 if c["side"] == "BUY" else -1
    notional = qty * unit * D(c["inputs"]["mark"])
    entry = D(c["entry_turnover_quote"])
    exit_proxy = D(c["exit_proxy_quote"])
    costs = dict(
        entry_fee=entry * fee,
        expected_entry_slippage=max(notional * slip, sign * (entry - notional)),
        exit_fee=exit_proxy * fee,
        expected_exit_slippage=max(notional * slip, sign * (notional - exit_proxy)),
        expected_funding_cost=D(0),
    )
    _require(
        0 < notional == D(c["notional_quote"])
        and min(entry, exit_proxy) > 0
        and costs == {k: D(v) for k, v in c["costs_quote"].items()}
        and sum(costs.values()) == D(c["total_cost_quote"]),
        "REJECTION_COSTS",
    )


def _collect(rows, mode, session, lane, instrument, native, started, end):
    """Fold only after the tracker has reproduced each complete packet."""
    tracker = _Tracker(mode, session)
    groups, registered, statuses, skipped = {}, {}, Counter(), Counter()
    total = 0
    for row in rows:
        tracker.restore((row,))
        if FIELD not in row:
            continue
        body = row[FIELD]["body"]
        scope = body["scope"]
        point = body["point"]
        _require(
            scope["lane"] == lane
            and scope["instrument"] == instrument
            and scope["native"] == native
            and started <= point["observed"] <= end,
            "REJECTION_SCOPE",
        )
        source = body["registered"]
        if source:
            c = _review(row, mode)["entry_economics"]["body"]["comparison"]
            inputs = c["inputs"]
            qty, unit, fee, slip = map(
                D, (c["quantity_contracts"], inputs["unit"], inputs["fee"], inputs["slip"])
            )
            _require(
                source not in registered
                and all(x.is_finite() for x in (qty, unit, fee, slip))
                and qty > 0
                and unit > 0
                and fee >= 0
                and 0 <= slip < 1,
                "REJECTION_TERMS",
            )
            _verify_costs(c, qty, unit, fee, slip)
            for window in c["windows"]:
                _require(
                    D(window["net_quote"])
                    == D(window["gross_fraction"]) * D(c["notional_quote"])
                    - D(c["total_cost_quote"]),
                    "REJECTION_MEAN",
                )
            total += len(c["windows"])
            registered[source] = dict(
                contract=point["contract"],
                quote=point["quote"],
                side=c["side"],
                quantity_contracts=c["quantity_contracts"],
                unit=inputs["unit"],
                fee=inputs["fee"],
                slip=inputs["slip"],
            )
        seen = set()
        for r in body["results"]:
            statuses[r["status"]] += 1
            # The replay heap emits the shortest due horizon first per source.
            repeated = r["source"] in seen
            seen.add(r["source"])
            if r["net_quote"] is None:
                skipped["UNMEASURABLE"] += 1
                continue
            if repeated:
                skipped["SAME_EXIT_BOOK"] += 1
                continue
            terms = dict(registered[r["source"]], minutes=r["minutes"])
            g = groups.setdefault(digest_v1(terms), dict(terms=terms, samples=[]))
            samples = g["samples"]
            if samples and samples[-1]["known_at"] >= r["start"]:
                skipped["OVERLAP"] += 1
                continue
            samples.append(_sample(r))
    if not tracker.previous:
        return None
    used = sum(len(g["samples"]) for g in groups.values())
    _require(
        total
        == sum(statuses.values()) + tracker.remaining
        == used + sum(skipped.values()) + tracker.remaining,
        "REJECTION_COUNTS",
    )
    return dict(
        scope=tracker.scope,
        head=tracker.previous,
        groups=groups,
        counts=dict(
            registered=len(registered),
            windows=total,
            open_cases=len(tracker.queue),
            open_windows=tracker.remaining,
            statuses=dict(statuses),
            excluded=dict(skipped),
            used_windows=used,
        ),
    )


def _loss(scores):
    if not scores:
        return None
    n = len(scores)
    return dict(
        n=n,
        baseline_brier=fsum(x["baseline_brier"] for x in scores) / n,
        stage_scores={FEATURE: dict(brier=fsum(x["brier"] for x in scores) / n)},
    )


def _question(scope, experiment, loss, kind):
    if not loss:
        return None
    return representation(
        dict(scope=scope, experiment=experiment, context={FEATURE: "SIGN_OF_HISTORICAL_NET_MEAN"}),
        loss,
        dict(kind=kind, paired=loss["n"]),
        question=QUESTION,
        pattern="REJECTED_ENTRY_SIGN_BRIER",
        schema="rejected_entry_feedback.v1",
    )


def _local(group, scope, head, frozen):
    """Chronological replay. A prior prefix is a reconstruction, never a live prediction."""
    samples = group["samples"]
    replay = []
    for i, current in enumerate(samples):
        if not i:
            continue
        prefix = samples[:i]
        before = dict(
            model=_fit(prefix),
            representation=dict(recheck_stages=[]),
            frozen_at=prefix[-1]["known_at"],
            next_hypothesis=QUESTION,
        )
        score = _score(before, current)
        if score:
            replay.append(dict(source=current["source"], **score))
    loss = _loss(replay)
    experiment = digest_v1(dict(head=head, group=group, replay=replay))
    feedback = _question(scope, experiment, loss, "HYPOTHETICAL_CHRONOLOGICAL_REPLAY")
    amounts = [D(s["net_quote"]) for s in samples]
    return dict(
        **group,
        outcomes=dict(Counter(s["comparison"] for s in samples)),
        mean_net_quote=str(sum(amounts) / len(amounts)),
        min_net_quote=str(min(amounts)),
        max_net_quote=str(max(amounts)),
        model=_fit(samples),
        frozen_at=frozen,
        replay=replay,
        loss=loss,
        next_hypothesis=QUESTION,
        representation=feedback,
    )


def study(rows, *, revision, mode, session, lane, instrument, native, started, end, frozen):
    batch = _collect(rows, mode, session, lane, instrument, native, started, end)
    if not batch:
        return None
    scope = dict(revision=revision, mode=mode, lane=lane, instrument=instrument, native=native)
    batch["groups"] = {
        key: _local(group, dict(scope, **group["terms"]), batch["head"], frozen)
        for key, group in batch["groups"].items()
    }
    return dict(
        **batch,
        comparison_scope=scope,
        frozen_at=frozen,
        authority="NONE",
        training_target=False,
        independent_quality_proven=False,
    )


def evaluate(previous, current, created):
    """Use a prior session's fixed model and recheck request without fitting on the test data."""
    _require(
        previous["comparison_scope"] == current["comparison_scope"]
        and previous["frozen_at"] < created
        and previous["scope"]["session"] != current["scope"]["session"],
        "REJECTION_PRIOR",
    )
    checks = {}
    for key, group in current["groups"].items():
        old = previous["groups"].get(key)
        if not old:
            continue
        _require(old["terms"] == group["terms"], "REJECTION_STRATUM")
        feedback = old["representation"]
        plan = dict(
            model=old["model"],
            frozen_at=previous["frozen_at"],
            representation=dict(
                recheck_stages=feedback["recheck_stages"] if feedback else [],
                plan_identity=feedback["plan"]["plan_identity"] if feedback else None,
            ),
            next_hypothesis=old["next_hypothesis"],
        )
        scores = []
        for sample in group["samples"]:
            _require(created <= sample["start"], "REJECTION_LOOKAHEAD")
            score = _score(plan, sample)
            if score:
                scores.append(dict(source=sample["source"], **score))
        loss = _loss(scores)
        experiment = digest_v1(dict(plan=plan, scores=scores, samples=group["samples"]))
        checks[key] = dict(
            **plan["representation"],
            scores=scores,
            loss=loss,
            representation=_question(
                dict(current["comparison_scope"], **group["terms"]),
                experiment,
                loss,
                "HYPOTHETICAL_LATER_SESSION",
            ),
            unseen_contexts=len(group["samples"]) - len(scores),
        )
    return dict(
        session=previous["scope"]["session"], prior_digest=digest_v1(previous), checks=checks
    )
