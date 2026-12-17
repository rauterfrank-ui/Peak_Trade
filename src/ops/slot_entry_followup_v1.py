"""Passive follow-up of rejected, directional flat-slot comparisons.

Only completed decision rows are inputs. No orders, account entries, training
targets, or new writers. Pending horizons can be recovered from the same rows.
"""

from decimal import Decimal as D
from heapq import heappop, heappush
import json
from math import isfinite

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest


FIELD = "rejected_entry_followup"
SCENARIO = "flat_comparison_after_scenario_failure"
_ERRORS = (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, IndexError, OSError)


def _require(ok):
    if not ok:
        raise ValueError("SLOT_FOLLOWUP_BINDING_INVALID")


def _paper_rows(root):
    folder = root / "decisions"
    _require(not folder.is_symlink())
    for path in sorted(folder.glob("*.json"), key=lambda p: int(p.stem)):
        _require(path.is_file() and not path.is_symlink())
        row = json.loads(path.read_bytes())
        _require(int(row["mark_event_unix"] * 1000) == int(path.stem))
        yield row


def _review(row, mode):
    return row.get("entry_review" if mode == "PAPER" else "instrument_card_entry_review") or {}


def _observation(market, review, mode, ranked):
    from src.ops.instrument_card_stream_v1 import plain

    if mode == "RANKED_SHADOW":
        from src.ops.ranked_shadow_first_purchase_v1 import _native_constraints

        assignment = ranked.assignment
        native = _native_constraints(
            ranked.inventory, assignment.instrument, global_assignment=assignment.global_assignment
        )
        contract = native.instrument_metadata_version
        deadline = market.expiry_unix
        if deadline is None:
            deadline = (
                int(market.source_observations["funding"].payload["data"][0]["fundingTime"]) / 1000
            )
        symbol, venue, quote = market.canonical_id, market.native_id, market.quote_currency
    else:
        contract = plain(market.native_contract.to_dict())
        deadline = market.trade_deadline
        symbol, venue, quote = (
            market.slot.instrument_id,
            market.slot.native_id,
            market.slot.quote_currency,
        )
    _require(
        symbol == review["instrument_id"]
        and venue == review["venue_native_id"]
        and market.source_hashes["book"] == review["book_digest"]
        and market.source_hashes["mark"] == review["mark_digest"]
    )
    return dict(
        mark=str(market.mark),
        event=market.market_event_unix,
        book_time=market.book_event_unix,
        observed=review["observed_unix"],
        deadline=deadline,
        quote=quote,
        contract=digest(dict(contract=contract)),
        book_digest=review["book_digest"],
        mark_digest=review["mark_digest"],
    )


def _scenario_failure(status, reasons):
    # Other failures (stale epoch, explicit veto, policy error, etc.) do not
    # establish a comparison. Only the frozen cost/metric block is in scope.
    if status == "fail":
        return bool(reasons) and set(reasons) <= {
            "net_edge_insufficient",
            "data_completeness_fail",
            "volatility_survival_fail",
            "sequence_survival_fail",
            "drawdown_survival_fail",
            "liquidation_buffer_fail",
        }
    return (
        status == "blocked"
        and bool(reasons)
        and set(reasons)
        <= {
            "input_gate_failed",
            "cost_inputs_incomplete",
            "data_completeness_unknown",
            "volatility_survival_check_unknown",
            "sequence_survival_check_unknown",
            "drawdown_survival_check_unknown",
            "liquidation_buffer_check_unknown",
        }
    )


def _scenario_evidence(row, review, replay):
    """Preserve a confirmed comparison when legacy survival hid the flat gate.

    Never infer confirmation from the card or recast NO_ACTION as an order veto.
    Only the actual decision's single active assessment can open this path.
    """
    if (
        row["decision_outcome"] != "no_action"
        or replay is None
        or replay.replay_pass is not True
        or replay.fail_reasons
    ):
        return None
    m, e = replay.intermediate, replay.evidence
    receipt = review.get("entry_economics") or {}
    body = receipt.get("body") or {}
    if (
        m is None
        or m.canonical_order_intent is not None
        or e.decision_outcome != "no_action"
        or not body.get("comparison")
        or "NO_FLAT_FORECAST" not in body["reasons"]
        or (e.replay_id, e.instrument_id, e.trading_epoch)
        != (body["replay_id"], body["instrument"], body["epoch"])
    ):
        return None
    side = body["observed_side"]
    if side == "BUY" and m.bear_assessment is None:
        assessment, survival = m.bull_assessment, m.bull_survival
        refs = e.bull_assessment_ref, e.bull_survival_ref
    elif side == "SELL" and m.bull_assessment is None:
        assessment, survival = m.bear_assessment, m.bear_survival
        refs = e.bear_assessment_ref, e.bear_survival_ref
    else:
        return None
    if (
        not assessment
        or assessment.status.value != "confirmed"
        or not survival
        or not _scenario_failure(survival.status.value, survival.reason_codes)
        or survival.side != assessment.side
        or assessment.side.value != ("long" if side == "BUY" else "short")
        or refs != (assessment.assessment_id, survival.survival_id)
        or survival.directional_assessment_ref.assessment_id != assessment.assessment_id
        or survival.directional_assessment_ref.semantic_digest != assessment.semantic_digest
        or assessment.trading_epoch != e.trading_epoch
        or survival.instrument_id != e.instrument_id
        or survival.trading_epoch != e.trading_epoch
    ):
        return None
    return dict(
        source=receipt["sha256"],
        cycle=row["cycle_id"],
        side=side,
        confirmed_assessment=refs[0],
        survival=refs[1],
        status=survival.status.value,
        reasons=list(survival.reason_codes),
        authority="NONE",
    )


def _start(row, review, mode, point):
    """A C1 direction, tentative review or earlier veto alone is not a rejection."""
    reasons = (row.get("reason") or "").split(",") if mode == "PAPER" else row["reason_codes"]
    if SCENARIO in row:
        proof = row[SCENARIO]
        _require(
            row["decision_outcome"] == "no_action"
            and proof["cycle"] == row["cycle_id"]
            and proof["source"] == review["entry_economics"]["sha256"]
            and proof["side"] == review["entry_economics"]["body"]["observed_side"]
            and proof["confirmed_assessment"]
            and proof["survival"]
            and _scenario_failure(proof["status"], proof["reasons"])
            and proof["authority"] == "NONE"
        )
    elif row["decision_outcome"] != "blocked" or "SLOT_ENTRY_NO_FLAT_FORECAST" not in reasons:
        return None
    receipt = review["entry_economics"]
    body = receipt["body"]
    c = body["comparison"]
    terms = c["inputs"]
    windows = c["windows"]
    replay_id = (
        row["cycle_id"] + "-master-v2"
        if mode == "PAPER"
        else row["session_id"] + "-" + row["cycle_id"]
    )
    _require(
        not row.get("fill")
        and body["replay_id"] == replay_id
        and "NO_FLAT_FORECAST" in body["reasons"]
        and digest(body) == receipt["sha256"]
        and body["schema"] == "flat_slot_candidate.v1"
        and body["authority"] == "NONE"
        and body["productive_entry_admitted"] is False
        and body["action"] == "KEEP_FLAT"
        and body["mode"] == mode == terms["mode"]
        and body["observed_side"] == c["side"]
        and c["side"] in ("BUY", "SELL")
        and body["instrument"] == review["instrument_id"]
        and body["lane"] == review["lane_id"]
        and all(
            body[k] == review.get(k)
            for k in (
                "card_version",
                "budget_digest",
                "observed_unix",
                "book_digest",
                "mark_digest",
            )
        )
        and point["event"] == c["event"]
        and point["book_time"] == c["book_event"]
        and terms["deadline"] == point["deadline"]
        and terms["quote"] == point["quote"]
        and digest(dict(contract=terms["contract"])) == point["contract"]
        and D(terms["mark"]) == D(point["mark"])
        and c["quantity_source"] == "NATIVE_MINIMUM_COMPARISON_ONLY"
        and windows
        and all(w["minutes"] == i for i, w in enumerate(windows, 1))
        and point["observed"] + 60 * len(windows) < point["deadline"]
    )
    return dict(
        source=receipt["sha256"],
        cycle=row["cycle_id"],
        side=c["side"],
        start=point["observed"],
        deadline=point["deadline"],
        contract=point["contract"],
        quote=point["quote"],
        qty=c["quantity_contracts"],
        unit=terms["unit"],
        fee=terms["fee"],
        slip=terms["slip"],
        mark=point["mark"],
        opening=c["entry_turnover_quote"],
        entry_fee=c["costs_quote"]["entry_fee"],
        entry_slip=c["costs_quote"]["expected_entry_slippage"],
        means=tuple(w["net_quote"] for w in windows),
    )


def _measure(case, minutes, target, point, book):
    result = dict(
        source=case["source"],
        cycle=case["cycle"],
        minutes=minutes,
        side=case["side"],
        quantity_contracts=case["qty"],
        quote=case["quote"],
        start=case["start"],
        elapsed_to_book_s=point["book_time"] - case["start"],
        target=target,
        book_lag_s=point["book_time"] - target,
        mark_lag_s=point["event"] - target,
        known_at=point["observed"],
        prior_mean_quote=case["means"][minutes - 1],
        net_quote=None,
    )
    if point["deadline"] != case["deadline"] or point["observed"] >= case["deadline"]:
        return dict(result, status="FUNDING_OR_EXPIRY_UNRESOLVED")
    if point["contract"] != case["contract"] or point["quote"] != case["quote"]:
        return dict(result, status="CONTRACT_CHANGED")
    if point["event"] < target:
        return dict(result, status="MARK_BEFORE_TARGET")
    buy = case["side"] == "BUY"
    sign = 1 if buy else -1
    qty, unit = D(case["qty"]), D(case["unit"])
    exit_side = "SELL" if buy else "BUY"
    execution = book.execution_v1(exit_side, qty)
    if execution is None:
        return dict(result, status="EXIT_DEPTH_MISSING")
    # Same cost convention as the frozen comparison, now using the later
    # opposite book. Never charge the original exit proxy a second time.
    turnover = execution[1] * unit
    end = D(point["mark"]) * qty * unit
    gross = sign * (D(point["mark"]) - D(case["mark"])) * qty * unit
    exit_fee = turnover * D(case["fee"])
    exit_slip = max(end * D(case["slip"]), sign * (end - turnover))
    total = D(case["entry_fee"]) + D(case["entry_slip"]) + exit_fee + exit_slip
    net = gross - total
    result.update(
        status="AT_TARGET" if point["book_time"] == point["event"] == target else "AFTER_TARGET",
        exit_side=exit_side,
        exit_quote=str(turnover),
        exit_fee=str(exit_fee),
        entry_quote=case["opening"],
        entry_fee=case["entry_fee"],
        entry_slippage=case["entry_slip"],
        book_net_after_fees=str(
            sign * (turnover - D(case["opening"])) - D(case["entry_fee"]) - exit_fee
        ),
        exit_slippage=str(exit_slip),
        gross_quote=str(gross),
        cost_quote=str(total),
        net_quote=str(net),
        versus_flat="MISSED_GAIN" if net > 0 else "AVOIDED_LOSS" if net < 0 else "EVEN",
    )
    return result


class _Tracker:
    def __init__(self, mode, session):
        self.mode = mode
        self.session = session
        self.scope = self.previous = self.last = None
        self.last_event = None
        self.queue = []
        self.remaining = 0

    def advance(self, row, point, book):
        review = _review(row, self.mode)
        scope = dict(
            mode=self.mode,
            session=self.session,
            lane=review["lane_id"],
            instrument=review["instrument_id"],
            native=review["venue_native_id"],
            binding=digest(review["binding"]),
        )
        _require(self.scope is None or scope == self.scope)
        _require(
            all(
                type(point[k]) in (float, int) and isfinite(point[k])
                for k in ("event", "book_time", "observed", "deadline")
            )
            and 0 < point["event"] <= point["observed"]
            and 0 < point["book_time"] <= point["observed"]
            and point["observed"] == review["observed_unix"]
            and point["mark_digest"] == review["mark_digest"]
            and point["book_digest"] == review["book_digest"]
            and (self.last is None or point["observed"] >= self.last)
            and (self.last_event is None or point["event"] > self.last_event)
            and D(point["mark"]).is_finite()
            and D(point["mark"]) > 0
        )
        if self.mode == "PAPER":
            event_ms = int(point["event"] * 1000)
            _require(
                row["mark_event_unix"] == point["event"]
                and row["cycle_id"] == f"{self.session}:paper:{event_ms}:{scope['lane']}"
                and row["source_hashes"]["book"] == point["book_digest"]
                and row["source_hashes"]["mark"] == point["mark_digest"]
            )
        else:
            _require(
                row["session_id"] == self.session and row["instrument_id"] == scope["instrument"]
            )
        start = _start(row, review, self.mode, point)
        if not start and not self.queue:
            return None
        results = []
        while self.queue and self.queue[0][0] <= point["book_time"]:
            target, source, minutes, case = heappop(self.queue)
            results.append(_measure(case, minutes, target, point, book))
            self.remaining -= 1
            if minutes < len(case["means"]):
                heappush(
                    self.queue, (case["start"] + 60 * (minutes + 1), source, minutes + 1, case)
                )
        if start:
            heappush(self.queue, (start["start"] + 60, start["source"], 1, start))
            self.remaining += len(start["means"])
        body = dict(
            schema="rejected_entry_followup.v1",
            scope=scope,
            cycle=row["cycle_id"],
            previous=self.previous,
            point=point,
            registered=start["source"] if start else None,
            results=results,
            open_cases=len(self.queue),
            open_windows=self.remaining,
            status="HYPOTHETICAL_ONLY",
            authority="NONE",
            simulated_fill=False,
            training_target=False,
        )
        if SCENARIO in row:
            body["scenario_digest"] = digest(row[SCENARIO])
        if results:
            body["depth"] = {
                k: [[str(p), str(q)] for p, q in getattr(book, k)] for k in ("bids", "asks")
            }
        self.last_event = point["event"]
        self.scope, self.previous, self.last = scope, digest(body), point["observed"]
        return dict(body=body, sha256=self.previous)

    def restore(self, rows):
        from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
            PaperBookV1,
        )

        for row in rows:
            if FIELD not in row:
                _require(SCENARIO not in row)
                # A session may contain older rows before tracking was introduced.
                # A missing decision inside a started chain is not a clean restart.
                if self.previous and _review(row, self.mode) and row.get("fill") is None:
                    reasons = (
                        (row.get("reason") or "").split(",")
                        if self.mode == "PAPER"
                        else row["reason_codes"]
                    )
                    _require(not self.queue and "SLOT_ENTRY_NO_FLAT_FORECAST" not in reasons)
                continue
            saved = row[FIELD]
            body = saved["body"]
            _require(digest(body) == saved["sha256"])
            book = None
            if "depth" in body:
                book = PaperBookV1(
                    **{
                        k: tuple((D(p), D(q)) for p, q in levels)
                        for k, levels in body["depth"].items()
                    }
                )
            _require(self.advance(row, body["point"], book) == saved)


def follow_rejections_v1(owner, row, market, *, mode, session, ranked=None, replay=None):
    """Append evidence to this decision only. Never change its choice or a prior row."""
    review = _review(row, mode)
    if not review or row.get("fill") is not None:
        return
    try:
        tracker = getattr(owner, "_slot_followup", None)
        if tracker is False:
            row[FIELD] = {"status": "UNPROVEN_CHAIN", "authority": "NONE"}
            return
        if tracker is None:
            tracker = _Tracker(mode, session)
            tracker.restore(_paper_rows(owner.root) if mode == "PAPER" else owner.cycle_ledger)
            owner._slot_followup = tracker
        _require(tracker.session == session and tracker.mode == mode)
        point = _observation(market, review, mode, ranked)
        _require(SCENARIO not in row)
        proof = _scenario_evidence(row, review, replay)
        if proof is not None:
            row[SCENARIO] = proof
        record = tracker.advance(row, point, market.book)
        if record:
            row[FIELD] = record
    except _ERRORS:
        # Keep the original veto and account intact. Discard any partial fold.
        # A broken chain cannot be resumed by skipping a row. Do not rescan
        # the same damaged archive on every subsequent market observation.
        owner._slot_followup = False
        row[FIELD] = {"status": "UNPROVEN_CHAIN", "authority": "NONE"}
