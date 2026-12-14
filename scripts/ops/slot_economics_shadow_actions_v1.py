"""Branch B projection of already verified Shadow bookings. No policy or signal replay."""

from decimal import Decimal
import json

from scripts.ops.scheduled_test_slots_v1.journal import require


def _exit_cause(cycle, receipt):
    # The canonical policy trace selects the winner. Other signals may also be true.
    core = json.loads(receipt["core_decision"])
    trace = core["decision_precedence_trace"]
    intent = cycle["intended_action"]
    require(
        len(trace) == 2
        and core["decision_id"] == receipt["core_decision_id"]
        and core["decision_outcome"] == cycle["decision_outcome"] in ("exit", "reduce")
        and core["reason_codes"] == sorted(cycle["reason_codes"]),
        "B_EXIT_DECISION_MISMATCH",
    )
    stage, selected = trace
    signal = next(
        (
            v
            for v in cycle["cap65_exit_producers"].values()
            if isinstance(v, dict) and v.get("exit_class") == selected
        ),
        None,
    )
    require(
        signal is not None or selected == "reversal_preparation_exit", "B_EXIT_PRODUCER_MISSING"
    )
    reason = None
    if signal is not None:
        reason = signal["reason_code"] or None
        require(
            signal["triggered"] is True
            and (
                not reason
                or all(reason in codes for codes in (cycle["reason_codes"], intent["reason_codes"]))
            ),
            "B_EXIT_SIGNAL_MISMATCH",
        )
    if selected == "time_exit":
        require(
            signal
            and reason
            and stage == "mandatory_exit"
            and signal == cycle["cap65_exit_producers"]["time_exit"]
            and "time_exit" in cycle["reason_codes"]
            and "time_exit" in intent["reason_codes"],
            "B_TIME_EXIT_UNPROVEN",
        )
    return dict(
        stage=stage, exit_class=selected, reason_code=reason, core_decision_id=core["decision_id"]
    )


class ShadowActions:
    """One reader per lane and original session, including its verified restart prefix."""

    def __init__(self, slot, session, instrument):
        require(slot in (1, 4), "B_SHADOW_SLOT_REQUIRED")
        self.lane = f"LANE_{slot}"
        self.session = session
        self.instrument = instrument
        self.contracts = Decimal(0)
        self.multiplier = None
        self.opening = None
        self.previous = None
        self.seen = set()

    def observe(self, cycle):
        require(
            cycle["session_id"] == self.session and cycle["instrument_id"] == self.instrument,
            "B_POSITION_SCOPE_MISMATCH",
        )
        records = [
            (kind, cycle[key])
            for kind, key in (
                ("ENTRY", "ranked_shadow_first_purchase"),
                ("REVERSAL", "ranked_shadow_reversal"),
                ("EXIT", "ranked_shadow_exit"),
            )
            if key in cycle
        ]
        require(len(records) <= 1, "B_AMBIGUOUS_POSITION_ACTION")
        kind, receipt = records[0] if records else (None, {})
        fill = cycle.get("fill")
        before = self.contracts
        intent = cycle.get("intended_action") or {}
        signal = (cycle.get("cap65_exit_producers") or {}).get("time_exit")
        action = dict(
            lane=self.lane,
            bridge_cycle_id=cycle.get("cycle_id"),
            decision_id=cycle.get("decision_id"),
            decision_reasons=cycle.get("reason_codes"),
            intent=intent.get("intent_action"),
            intent_reasons=intent.get("reason_codes"),
            requested="REENTRY" if kind == "ENTRY" and self.previous else kind,
            fill_id=cycle.get("fill_id"),
            previous_fill_id=self.previous,
            opening_fill_id=self.opening,
            before_contracts=str(before),
            time_exit_signal=signal,
            time_exit_clock=cycle.get("ranked_shadow_time_exit_clock"),
            exit_cause=None,
            reversal_decision_id=None,
        )
        if kind == "ENTRY":
            require(
                receipt["lane_id"] == self.lane
                and receipt["session_id"] == self.session
                and receipt["cycle_id"] == cycle["cycle_id"]
                and receipt["host_decision_id"] == cycle["decision_id"]
                and not before,
                "B_ENTRY_SCOPE_MISMATCH",
            )
        elif kind:
            require(before != 0, "B_POSITION_REQUIRED")

        if fill is None:
            require(
                cycle.get("fill_id") is None
                and not receipt.get("fill_id")
                and intent.get("intended_side") not in ("BUY", "SELL"),
                "B_POSITION_FILL_MISSING",
            )
            if kind:
                reasons = receipt["reason_codes"] if kind == "ENTRY" else [receipt["reason"]]
                require(
                    receipt["status"] == "BLOCKED" and reasons and all(reasons),
                    "B_POSITION_BLOCK_UNPROVEN",
                )
                action.update(kind="BLOCKED", block_reasons=reasons)
            else:
                action.update(
                    kind="HOLD" if before and cycle["decision_outcome"] == "hold" else "NO_FILL"
                )
        else:
            self._booked(cycle, kind, receipt, action)

        positions = cycle["portfolio_snapshot"]["state"]["positions"]
        balance = Decimal(positions.get(self.instrument, {}).get("quantity", "0"))
        require(balance == self.contracts * (self.multiplier or 1), "B_POSITION_BALANCE_MISMATCH")
        # A reversal has one fill but closes one side and opens the other.
        closed = abs(before) if before * self.contracts <= 0 else abs(before) - abs(self.contracts)
        opened = abs(self.contracts) if before * self.contracts <= 0 else Decimal(0)
        action.update(
            after_contracts=str(self.contracts),
            closed_contracts=str(closed),
            opened_contracts=str(opened),
        )
        return action

    def _booked(self, cycle, kind, receipt, action):
        fill, intent = cycle["fill"], cycle["intended_action"]
        before = self.contracts
        require(
            kind
            and receipt["status"] == "FILLED"
            and all(
                intent[k] == cycle[k]
                for k in ("session_id", "cycle_id", "decision_id", "intent_id")
            )
            and fill["fill_id"]
            and fill["fill_id"] not in self.seen
            and receipt["fill_id"] == cycle["fill_id"] == fill["fill_id"]
            and all(
                fill[k] == cycle[k]
                for k in (
                    "session_id",
                    "instrument_id",
                    "cycle_id",
                    "cycle_index",
                    "decision_id",
                    "intent_id",
                )
            )
            and fill["side"] == intent["intended_side"] in ("BUY", "SELL")
            and Decimal(fill["quantity"]) == Decimal(intent["intended_quantity"])
            and fill["fill_id"] in cycle["portfolio_snapshot"]["applied_fill_ids"],
            "B_POSITION_FILL_MISMATCH",
        )
        qty = Decimal(fill["quantity_contracts"])
        require(qty.is_finite() and qty > 0, "B_POSITION_QUANTITY")
        after = before + (qty if fill["side"] == "BUY" else -qty)
        if kind == "ENTRY":
            entry = receipt["entry"]
            require(
                entry["session_id"] == self.session
                and entry["lane_id"] == self.lane
                and entry["n5_assignment"]["lane_id"] == self.lane
                and entry["instrument_id"] == self.instrument
                and entry["status"] == "CONFIRMED"
                and Decimal(entry["quantity_contracts"]) == qty
                and entry.get("previous_exit_fill_id") == self.previous
                and entry["entry_action"] == ("REENTRY" if self.previous else "FIRST_PURCHASE")
                and cycle["decision_outcome"] == ("enter_long" if after > 0 else "enter_short"),
                "B_POSITION_ENTRY_MISMATCH",
            )
            self.multiplier = Decimal(entry["base_per_contract"])
            self.opening = fill["fill_id"]
            action.update(
                kind="REENTRY" if self.previous else "ENTRY", opening_fill_id=self.opening
            )
        else:
            require(
                receipt["opening_fill_id"] == self.opening
                and receipt["side"] == fill["side"]
                and Decimal(receipt["quantity_contracts"]) == qty
                and Decimal(receipt["position_before_contracts"]) == before
                and Decimal(receipt["position_after_contracts"]) == after,
                "B_POSITION_TRANSITION_MISMATCH",
            )
            if kind == "REVERSAL":
                require(
                    before * after < 0
                    and receipt["previous_fill_id"] == self.previous
                    and receipt["decision_id"]
                    == fill["reversal_decision_id"]
                    == intent["position_management_decision_id"]
                    and intent["intent_action"] == "NET_REVERSAL"
                    and all(
                        receipt[k] == cycle[k] for k in ("cycle_id", "session_id", "instrument_id")
                    ),
                    "B_POSITION_REVERSAL_MISMATCH",
                )
                action.update(kind="NET_REVERSAL", reversal_decision_id=receipt["decision_id"])
            else:
                require(
                    before * after >= 0
                    and abs(after) < abs(before)
                    and fill["closing_opening_fill_id"] == self.opening,
                    "B_POSITION_EXIT_MISMATCH",
                )
                action.update(
                    kind="REDUCE" if after else "CLOSE", exit_cause=_exit_cause(cycle, receipt)
                )
                if not after:
                    self.opening = None
        require(
            self.multiplier.is_finite()
            and self.multiplier > 0
            and qty * self.multiplier == Decimal(fill["quantity"]),
            "B_POSITION_UNIT_MISMATCH",
        )
        self.previous = fill["fill_id"]
        self.seen.add(self.previous)
        self.contracts = after
