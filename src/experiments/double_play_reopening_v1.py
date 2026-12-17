"""Offline Double Play research intake. No authorized trade, experiment or store write."""

from collections import Counter
from decimal import Decimal as D
from math import isfinite

from src.evaluation.golden_vectors.contracts.models import ReplayTraceV1
from src.evaluation.golden_vectors.contracts.serialization import sha256_hex
from src.evaluation.golden_vectors.evaluators.optimization_universe_v1 import (
    OPTIMIZATION_UNIVERSE_EVALUATOR_ID,
)
from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import CONTRACTS
from src.experiments import canonical_advanced_search_v1 as opt
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


def _check(ok, reason):
    if not ok:
        raise ValueError("REOPEN_" + reason)


def screen(session, symbol, points, turns, checks):
    """Retain the complete history. Only the common exit prefix can seed this question."""
    cases = []
    divergence = None
    switched = [p for p in points if p.switched]
    _check(switched and len(checks) == len(switched), "COVERAGE")
    for p, turn, link in zip(switched, turns, session["links"], strict=True):
        proof = checks[p.decision]
        review = proof["review"]
        retry = proof["trigger_mark"] != proof["execution_mark"]
        _check(
            p.decision == turn["decision"] == link["decision"]
            and p.episode == turn["before"] == link["episode"]
            and turn["after"] == link["successor"]
            and turn["plan"] == link["plan"]
            and turn["fill"]["fill_id"] == link["fill"]
            and turn["scope"] == proof["scope"]
            and turn["seal"] == proof["seal"]
            and turn["exit"]
            == ["strategy_invalidation_exit", "l10_scope_switch_exit:" + proof["seal"]]
            and turn["additional_economic_approval"] == "UNPROVEN"
            and p.old == D(turn["current"]) == D(link["old"])
            and p.target == D(turn["target"]) == D(link["new"])
            and p.old * p.target < 0
            and p.counter >= p.distance > 0
            and D(turn["distance"]) == p.distance
            and D(str(turn["counter"])) == p.counter
            and turn["trigger_time"] == link["event"] <= p.observed < p.stamp == link["booking"]
            and turn["confirmation"]["confirmed_ns"] == link["confirmed_ns"]
            and proof["book"] == link["execution_book"]
            and proof["execution_mark"] == turn["attempts"][-1]["inputs"]["mark"],
            "SOURCE",
        )
        _check(
            retry == (review is not None)
            and review == turn["attempts"][-1]["review"]
            and (
                not retry
                or (
                    type(review["confirmed"]) is bool
                    and review["mark_sha256"] == proof["execution_mark"]
                    and link["event"] < review["event"] <= p.observed
                )
            )
            and (
                not retry
                or review["confirmed"] == (review["counter_move"] >= review["distance"] > 0)
            )
            and link["later_veto"] is (not review["confirmed"] if retry else None),
            "REVIEW",
        )
        _check(
            p.fee == D(turn["fee_rate"])
            and p.unit == D(turn["unit"])
            and D(turn["fill"]["fee"]) == D(turn["fill"]["notional"]) * p.fee
            and D(link["fee_close"]) + D(link["fee_open"]) == D(turn["fill"]["fee"])
            and p.booked is not None
            and p.booked == p.cash(p.target - p.old)
            and abs(p.booked + D(turn["fill"]["fee"])) == D(turn["fill"]["notional"]),
            "COST",
        )
        close = p.cash(-p.old)
        _check(close is not None, "CLOSE_DEPTH")
        # A veto invalidates the historical successor as the assumed next position.
        if divergence is not None:
            status = "PRIOR_VETO_REQUIRES_NEW_PATH"
        elif retry and not review["confirmed"]:
            status = "EXIT_VETO"
            divergence = p.decision
        else:
            status = "COMMON_EXIT"
        # Only original pre-fill primitives go to the candidate. Never include a
        # fill, later outcome, diagnosis, future veto, or post-session digest here.
        packet = dict(
            session=session["session"],
            instrument=symbol,
            currency=session["currency"],
            decision=p.decision,
            episode=p.episode,
            observed=p.observed,
            trigger=link["event"],
            old=str(p.old),
            target=str(p.target),
            trigger_cm=str(p.counter),
            trigger_distance=str(p.distance),
            mark=str(p.mark),
            execution_mark=proof["execution_mark"],
            trigger_mark=proof["trigger_mark"],
            book_time=p.book_time,
            spread_bps=p.inputs()["spread_bps"],
            unit=str(p.unit),
            fee_rate=str(p.fee),
            book=proof["book"],
            funding_deadline=p.deadline,
            close_cash=str(close),
            turn_cash=str(p.cash(p.target - p.old)),
            review=review,
        )
        cases.append(
            dict(
                decision=p.decision,
                status=status,
                divergence=divergence,
                retry=retry,
                fill_cutoff=p.stamp,
                original=digest(dict(link=link, source=p.source, proof=proof, turn=turn)),
                packet=packet if status == "COMMON_EXIT" else None,
            )
        )
    return dict(
        session=session["session"],
        revision=session["revision"],
        instrument=symbol,
        currency=session["currency"],
        projection=session["projection"],
        cases=cases,
    )


_RULE = "immediate_reopen"
_BASE = "ALWAYS"
_CANDIDATE = "ONLY_POSITIVE_EXPECTED_NET"
_DOMAIN = "optimization_universe"


def _hypothesis():
    # Fingerprint the question independently of which historical sessions support it.
    return dict(
        schema="double_play_reopen_hypothesis.v1",
        owner="SELF_LEARNING",
        finding="L10_EXIT_WITHOUT_PROVEN_INCREMENTAL_ENTRY_EDGE",
        question="Can a pre-fill net estimate improve on always reversing after the same eligible exit?",
        decision_clock="EXECUTION_PACKET_OBSERVED_BEFORE_FILL",
        target="TURN_MINUS_CLOSE_SAME_END_BOOK_AFTER_COSTS",
        control="CLOSE_MINUS_HOLD",
        recorded_check="TURN_MINUS_RECORDED",
        unit="SESSION_QUOTE_CURRENCY",
        estimator="STRICTLY_EARLIER_MATCHED_NET_AMOUNTS_INCLUDING_ZERO",
        frozen=[
            "exit",
            "protection",
            "scope_distance",
            "instrument",
            "sizing",
            "budget",
            "fees",
            "book_depth",
            "funding",
            "risk",
            "moving_averages",
        ],
        missing_estimate="NO_FORECAST_NO_CHOICE",
        tie="CLOSE",
    )


def _opt_request(hypothesis, packets, corpus):
    _check(digest(hypothesis) == digest(_hypothesis()) and packets, "HYPOTHESIS")
    # Use OPT's own axis validation. There is exactly one counterfactual.
    space, key, arms = opt._canonicalize_search_space(
        opt.SearchSpaceV1("DOUBLE_PLAY_REOPEN", (opt.SearchAxisV1(_RULE, (_BASE, _CANDIDATE)),)),
        cardinality_limit=2,
    )
    _check(arms == [{_RULE: _BASE}, {_RULE: _CANDIDATE}], "AXIS")
    return dict(
        schema="double_play_reopen_request.v1",
        consumer="OPT.DOUBLE_PLAY",
        parent_hypothesis=digest(hypothesis),
        corpus=corpus,
        search_space=space,
        search_space_digest=key,
        baseline=arms[0],
        candidate=arms[1],
        packets=[digest(p) for p in packets],
        status="AWAITING_STEP_11",
        productive_apply_authorized=False,
    )


def _gvef_input(request):
    entries = [
        dict(
            kind=_DOMAIN,
            label=label,
            parameters=request[label],
            productive_apply=False,
            request_digest=digest(request),
        )
        for label in ("baseline", "candidate")
    ]
    trace = ReplayTraceV1(
        trace_schema_version="1.0.0", trace_digest=sha256_hex({"entries": entries}), entries=entries
    )
    return dict(
        evaluator=OPTIMIZATION_UNIVERSE_EVALUATOR_ID,
        requirement=CONTRACTS[_DOMAIN][0],
        trace=trace.model_dump(mode="json"),
        scope="PARAMETERS_AND_NO_APPLY_ONLY",
        independent_evaluation="NOT_RUN",
        economic_verdict="UNASSESSED",
        return_to="SELF_LEARNING",
        authority="NONE",
    )


def prepare_assignment(sessions, archive_sha256):
    _check(sessions and len({s["session"] for s in sessions}) == len(sessions), "DUPLICATE_SESSION")
    for s in sessions:
        blocked = False
        _check(s["cases"], "EMPTY_SESSION")
        for r in s["cases"]:
            if blocked:
                _check(r["status"] == "PRIOR_VETO_REQUIRES_NEW_PATH", "CONTINUATION")
            else:
                _check(r["status"] in ("COMMON_EXIT", "EXIT_VETO"), "STATUS")
            blocked = blocked or r["status"] == "EXIT_VETO"
            packet = r["packet"]
            if blocked:
                _check(packet is None, "EXCLUDED_PACKET")
            else:
                _check(
                    packet["decision"] == r["decision"]
                    and all(packet[k] == s[k] for k in ("session", "instrument", "currency")),
                    "ORIGIN",
                )
    rows = [row for s in sessions for row in s["cases"]]
    _check(len({r["decision"] for r in rows}) == len(rows), "DUPLICATE_DECISION")
    packets = [row["packet"] for row in rows if row["status"] == "COMMON_EXIT"]
    hypothesis = _hypothesis()
    corpus = digest(dict(step09=archive_sha256, sessions=sessions))
    request = _opt_request(hypothesis, packets, corpus) if packets else None
    body = dict(
        schema="double_play_reopen_intake.v1",
        archive_sha256=archive_sha256,
        sessions=sessions,
        summary=dict(Counter(r["status"] for r in rows)),
        hypothesis=hypothesis,
        request=request,
        gvef=_gvef_input(request) if request else None,
        development_only=True,
        authority="NONE",
        productive_apply_authorized=False,
    )
    return dict(body=body, sha256=digest(body))


def read_assignment(record, *, verified_sessions, archive_sha256):
    """Require independent original inputs even for an internally consistent rehash."""
    expected = prepare_assignment(verified_sessions, archive_sha256)
    _check(digest(record) == digest(expected), "ASSIGNMENT_CHANGED")
    body = expected["body"]
    _check(body["request"] is not None, "NO_ELIGIBLE_EXIT")
    return ReplayTraceV1.model_validate(body["gvef"]["trace"])


def compare_choice(case, *, forecast):
    """Contract for the later offline simulator. No fallback forecast or fill."""
    _check(case["status"] == "COMMON_EXIT" and case["divergence"] is None, "EXCLUDED_CASE")
    packet = case["packet"]
    simulated_fill_at = case["fill_cutoff"]
    _check(packet["observed"] < simulated_fill_at < packet["funding_deadline"], "FILL_CLOCK")
    if forecast is None:
        return {"baseline": "TURN", "candidate": None, "status": "NO_FORECAST"}
    _check(
        forecast["packet"] == digest(packet)
        and all(
            type(t) in (float, int) and isfinite(t) and t > 0
            for t in (forecast["training_known_at"], forecast["frozen_at"])
        )
        and forecast["training_known_at"]
        < packet["observed"]
        <= forecast["frozen_at"]
        < simulated_fill_at
        and forecast["currency"] == packet["currency"],
        "FORECAST_BINDING",
    )
    _check(isinstance(forecast["expected_net_quote"], str), "NET_FORMAT")
    net = D(forecast["expected_net_quote"])
    _check(net.is_finite(), "NET")
    return dict(
        baseline="TURN", candidate="TURN" if net > 0 else "CLOSE", status="SIMULATED_CHOICE"
    )
