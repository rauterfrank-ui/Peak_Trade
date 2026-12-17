"""Exercise the split through both accounting owners. Only synthetic order books here."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D
import json

import pytest

from src.experiments import double_play_split_v1 as split
from src.experiments.double_play_split_v1 import digest, sealed
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT


class Tape:
    def __init__(self, mode, contract=CONTRACT):
        self.contract = contract
        self.terms = dict(
            session="one",
            instrument=contract.symbol,
            canonical_instrument="i",
            contract=digest(contract.to_dict()),
            currency=contract.quote_currency,
            binding=digest(["i", mode]),
            mode=mode,
            slot=1 if mode == "SHADOW" else 2,
            role="DEVELOPMENT",
            start=1,
            end=1000,
            funding_due=1001,
            capital="1000",
            taker=".001",
        )
        self.events = []
        self.rows = []

    def event(self, kind, **fields):
        key = str(len(self.events) + 1)
        return dict(
            id=key,
            binding=self.terms["binding"],
            instrument=self.contract.symbol,
            parent=digest(self.rows[-1]) if self.rows else digest(self.terms),
            at=1 + int(key),
            kind=kind,
            **fields,
        )

    def market(self, kind, mark=100, qty=5, **kwargs):
        prev = self.rows[-1] if self.rows else None
        e = self.event(
            kind,
            book=dict(bids=[[str(mark - 1), str(qty)]], asks=[[str(mark + 1), str(qty)]]),
            mark=str(mark),
            position=prev["account"]["position"] if prev else "0",
            episode=prev["episode"] if prev else None,
            covered=True,
            **kwargs,
        )
        at = e["at"]
        e.update(known=at, expires=at, book_time=at, mark_time=at, decision="d" + e["id"])
        e.update(book_digest=digest(e["book"]), mark_digest=digest(e["mark"]))
        e["source"] = digest(
            {
                k: e[k]
                for k in (
                    "binding",
                    "instrument",
                    "book_digest",
                    "mark_digest",
                    "book",
                    "book_time",
                    "mark",
                    "mark_time",
                    "known",
                    "expires",
                )
            }
        )
        return e

    def review(self, side="LONG", contracts="2", reject=False):
        e = self.market("REVIEW")
        e["reviews"] = {}
        for name in ("LONG", "SHORT"):
            terms = dict(
                decision=e["decision"],
                market=e["source"],
                parent=e["parent"],
                known=e["known"],
                side=name,
                contracts=contracts,
            )
            sign = 1 if name == "LONG" else -1
            base = D(contracts) * self.contract.contract_size
            market_side = "BUY" if sign > 0 else "SELL"
            identity = dict(
                instrument="i",
                native=self.contract.symbol,
                currency="USD",
                lane="LANE_" + str(self.terms["slot"]),
                unit=str(self.contract.contract_size),
                mode=self.terms["mode"],
                side=market_side,
            )
            inputs = dict(
                mode=identity["mode"],
                unit=identity["unit"],
                fee=self.terms["taker"],
                mark=e["mark"],
                sources=dict(book=e["book_digest"], mark=e["mark_digest"]),
            )
            costs = base * D("2.2")
            report = sealed(
                dict(
                    side=market_side,
                    inputs=inputs,
                    horizon_minutes=1,
                    authority="NONE",
                    productive_entry_admitted=False,
                    margin_proxy_available=True,
                    event=e["mark_time"],
                    book_event=e["book_time"],
                    decision_unix=e["at"],
                    quantity_contracts=contracts,
                    entry_turnover_quote=str((100 + sign) * base),
                    exit_proxy_quote=str((100 - sign) * base),
                    gross_quote=str(costs + 7),
                    capital_quote=self.terms["capital"],
                    costs_quote=dict(
                        entry_fee=str((100 + sign) * base * D(".001")),
                        exit_fee=str((100 - sign) * base * D(".001")),
                        expected_entry_slippage=str(base),
                        expected_exit_slippage=str(base),
                        expected_funding_cost="0",
                    ),
                    total_cost_quote=str(costs),
                    net_quote="7",
                )
            )
            estimate = split.individual.result(
                "AWAIT_INDEPENDENT_TEST",
                decision=e["decision"],
                identity=identity,
                source=digest(terms),
                median_seconds="60",
                count=2,
                measurements=[dict(report=report, lowest_leave_one_out_net="5", blockers=[])],
            )
            e["reviews"][name] = dict(
                **terms,
                expires=e["at"],
                allowed=name == side and not reject,
                reserve=str(max(D(10), base * 2)),
                net="7",
                stop="95" if name == "LONG" else "105",
                reason="NO_EDGE",
                estimate=estimate,
                evidence=estimate["sha256"],
            )
        return e

    def exit(self, verdict="CLOSE", mark=100, depth=5):
        return self.market(
            "EXIT",
            mark,
            depth,
            exit=verdict,
            cause=dict(
                CLOSE="strategy_invalidation_exit",
                HOLD="none",
                MANDATORY="safety_exit",
                REDUCE="hard_risk_exit",
            )[verdict],
            evidence=digest("exit"),
            distance="5",
            counter="1",
        )

    def confirm(self, qty=None):
        planned = next(row for row in reversed(self.rows) if "quote" in row)
        quote = planned["quote"]
        full = abs(D(quote["change"]))
        size = full if qty is None else D(qty)
        remaining = size
        amount = D(0)
        for price, n in quote["levels"]:
            taken = min(D(n), remaining)
            amount += taken * D(price) * self.contract.contract_size
            remaining -= taken
        return self.event(
            "CONFIRM",
            intent=planned["intent"],
            evidence=digest("fill"),
            status="FULL" if size == full else "PARTIAL",
            contracts=str(size),
            side=quote["side"],
            amount=str(amount),
            fee=str(amount * D(self.terms["taker"])),
        )

    def reconcile(self):
        filled = next(r for r in reversed(self.rows) if "fill" in r)
        return self.event(
            "RECONCILE",
            status="MATCHED",
            evidence=digest("account"),
            fill_id=filled["fill"]["fill_id"],
            account=dict(filled["account"]),
        )

    def replay(self, events=None, checkpoint=None):
        packet = sealed(dict(terms=self.terms, events=self.events if events is None else events))
        return split.replay(
            packet,
            trusted=packet["sha256"],
            contract=self.contract,
            checkpoint=checkpoint,
            trusted_checkpoint=checkpoint and checkpoint["sha256"],
        )

    def add(self, event):
        result = self.replay(self.events + [event])
        self.rows = result["body"]["rows"]
        self.events.append(event)
        return self.rows[-1]

    def book(self, decision, qty=None):
        self.add(decision)
        self.add(self.confirm(qty))
        return self.add(self.reconcile())


@pytest.fixture(params=["PAPER", "SHADOW"])
def tape(request):
    return Tape(request.param)


def test_refusal_cannot_undo_close_and_only_new_size_can_turn(tape):
    first = tape.book(tape.review())
    intent = tape.add(tape.exit("MANDATORY", 105))
    assert intent["reduce_only"] and intent["reason"] == "MANDATORY"
    fill = tape.add(tape.confirm())
    assert fill["state"] == "UNRECONCILED" and not fill["review_allowed"]
    assert fill["fill"]["contracts"] == "2" and fill["fill"]["reduce_only"]
    with pytest.raises(ValueError, match="PENDING"):
        tape.add(tape.review("SHORT"))
    flat = tape.add(tape.reconcile())
    assert flat["local_release"] == first["episode"]
    assert flat["account"]["equity"] == flat["account"]["free"]
    assert D(flat["account"]["fees"]) == D(".410")
    assert D(flat["account"]["equity"]) == D("1005.590")
    wait = tape.add(tape.review("SHORT", reject=True))
    assert wait["account"] == flat["account"] and wait["action"] == "WAIT"
    assert tape.add(tape.review("LONG"))["action"] == "WAIT"
    opened = tape.book(tape.review("SHORT", contracts="1"))
    assert D(opened["account"]["position"]) == -1
    assert opened["account"]["fills"] == 3 and opened["episode"] != first["episode"]
    assert opened["stop"] == "105" and opened["reserve"] == "10"
    assert len([r for r in tape.rows if "local_release" in r]) == 1
    result = tape.replay()["body"]
    assert result["authority"] == "NONE"
    assert not any(
        result[k]
        for k in ("external_capital_release", "productive_apply_authorized", "training_allowed")
    )


def test_partial_remaining_lot_unknown_reconciliation_duplicates_and_restart(tape):
    first = tape.book(tape.review("SHORT", contracts="3"))
    tape.add(tape.exit())
    unknown = tape.event(
        "CONFIRM", status="UNKNOWN", intent=tape.rows[-1]["intent"], evidence=digest("timeout")
    )
    uncertain = tape.add(unknown)
    assert uncertain["state"] == "PENDING" and uncertain["account"]["fills"] == 1
    with pytest.raises(ValueError, match="PENDING"):
        tape.add(tape.exit())
    fill = tape.add(tape.confirm(1))
    assert fill["action"] == "PARTIAL" and D(fill["account"]["position"]) == -2
    tape.add(dict(tape.reconcile(), status="UNRECONCILED"))
    invalid = tape.reconcile()
    invalid["account"]["position"] = "0"
    with pytest.raises(ValueError, match="READBACK"):
        tape.add(invalid)
    rest = tape.add(tape.reconcile())
    assert rest["state"] == "RESIDUAL" and rest["episode"] == first["episode"]
    assert rest["stop"] == first["stop"] and rest["reserve"] == first["reserve"]
    assert not rest["review_allowed"] and "local_release" not in rest
    with pytest.raises(ValueError, match="EXIT"):
        tape.add(tape.review("LONG"))
    flat = tape.book(tape.exit("HOLD"))
    assert flat["local_release"] == first["episode"] and flat["account"]["fills"] == 3
    assert tape.rows[-3]["reason"] == "FINISH_REDUCTION"
    final = tape.replay()
    assert tape.replay(tape.events + tape.events) == final
    for i in range(1, len(tape.events) + 1):
        checkpoint = json.loads(json.dumps(tape.replay(tape.events[:i])))
        assert tape.replay(checkpoint=checkpoint) == final
    with pytest.raises(ValueError, match="CONFLICT"):
        tape.replay(tape.events + [dict(unknown, status="FULL")])
    bad = deepcopy(final["body"])
    bad["rows"][3]["account"]["fees"] = "0"
    with pytest.raises(ValueError, match="CHECKPOINT"):
        tape.replay(checkpoint=sealed(bad))


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_individual_profit_after_two_confirmed_losses_of_holding(tape, side):
    positive = 110 if side == "LONG" else 90
    other = "SHORT" if side == "LONG" else "LONG"
    for i in range(3):
        tape.book(tape.review(side))
        row = tape.add(tape.exit("HOLD", positive))
        estimate = row["forecast"]
        assert estimate["n"] == i
        if i < 2:
            assert row["action"] == "HOLD" and not estimate["protect"]
            tape.book(tape.exit("CLOSE", 100))
            tape.book(tape.review(other))
            tape.book(tape.exit())
    assert estimate["protect"] and D(estimate["worst_for_close"]) < 0
    assert row["reason"] == "INDIVIDUAL_PROTECTION" and row["reduce_only"]
    assert row["action"] == "REDUCE_INTENT" and not row["review_allowed"]
    tape.add(tape.confirm())
    assert tape.add(tape.reconcile())["state"] == "BOUND_FLAT"
    assert tape.add(tape.review(other, reject=True))["action"] == "WAIT"


def test_no_legacy_threshold_stop_priority_and_coverage(tape):
    tape.book(tape.review())
    # Even a favorable 201 price units do not replace missing history.
    row = tape.add(tape.exit("HOLD", 302))
    assert row["action"] == "HOLD" and row["forecast"]["status"] == "NO_HISTORY"
    assert tape.add(tape.exit("HOLD", 102))["forecast"]["status"] == "NOT_POSITIVE"
    missing = tape.exit("HOLD", 110)
    missing.pop("counter")
    assert tape.add(missing)["forecast"]["status"] == "UNMEASURED"
    assert tape.add(tape.exit("HOLD", 110, 1))["forecast"]["status"] == "DEPTH"
    failed = tape.add(tape.exit("HOLD", 95, 1))
    assert failed["action"] == "UNFILLED" and failed["reason"] == "MANDATORY"
    assert failed["account"]["fills"] == 1 and not failed["review_allowed"]
    assert tape.add(tape.exit("HOLD", 94))["reason"] == "MANDATORY"


def test_actual_two_grid_i05_estimate_and_weakest_supported_net():
    from tests.ops.test_individual_slot_sources_v1 import setup_history, compare

    card, req, history = setup_history((120, 180))
    market = card.market
    tape = Tape("PAPER", market.native_contract)
    now = market.observed_unix
    tape.terms.update(
        start=now - 5,
        end=now + 300,
        funding_due=market.trade_deadline,
        taker="0.0005",
        canonical_instrument=card.bound.instrument_id,
        capital="25",
    )
    e = tape.review()

    def levels(rows):
        return [[str(p), str(q)] for p, q in rows]

    e.update(
        decision=req["decision"],
        mark=str(market.mark),
        mark_time=market.market_event_unix,
        mark_digest=req["mark"],
        book_digest=req["book"],
        book_time=market.book_event_unix,
        at=now,
        known=now,
        expires=now + 1,
        book=dict(bids=levels(market.book.bids), asks=levels(market.book.asks)),
    )
    e["source"] = digest(
        {
            k: e[k]
            for k in (
                "binding",
                "instrument",
                "book_digest",
                "mark_digest",
                "book",
                "book_time",
                "mark",
                "mark_time",
                "known",
                "expires",
            )
        }
    )
    for side, check in e["reviews"].items():
        check.update(
            decision=e["decision"],
            market=e["source"],
            known=now,
            expires=now + 1,
            stop="0.03" if side == "LONG" else "0.04",
        )
    choice = e["reviews"]["LONG"]
    for rows in ([], history[:1], history):
        value = compare(card, req, rows)["estimate"]
        choice.update(estimate=value, evidence=value["sha256"])
        if len(rows) < 2:
            assert tape.replay([e])["body"]["rows"][-1]["action"] == "WAIT"
    nets = [D(m["report"]["body"]["net_quote"]) for m in value["body"]["measurements"]]
    choice["net"] = str(max(nets))
    with pytest.raises(ValueError, match="NET"):
        tape.replay([e])
    costs = value["body"]["measurements"][0]["report"]["body"]["costs_quote"]
    choice["reserve"] = str(
        sum(D(costs[k]) for k in ("exit_fee", "expected_exit_slippage", "expected_funding_cost"))
    )
    choice["net"] = str(min(nets))
    row = tape.add(e)
    assert row["action"] == "ENTRY_INTENT" and D(row["quote"]["turnover"]) == D("0.67020")


def test_no_fill_mandatory_survives_recovered_price_and_missing_depth(tape):
    tape.book(tape.review())
    a = tape.add(tape.exit("HOLD", 95, 1))
    assert a["action"] == "UNFILLED"
    b = tape.add(tape.exit("HOLD", 101))
    assert b["reason"] == "MANDATORY"
    tape.add(
        tape.event("CONFIRM", intent=b["intent"], status="NO_FILL", evidence=digest("rejected"))
    )
    assert tape.add(tape.exit("HOLD", 110))["reason"] == "MANDATORY"
    tape.add(tape.confirm())
    assert tape.add(tape.reconcile())["action"] == "CLOSED"


@pytest.mark.parametrize(
    "key", ["contracts", "amount", "fee", "intent", "side", "status", "evidence"]
)
def test_acknowledgement_is_not_a_second_pricing_decision(tape, key):
    tape.book(tape.review())
    tape.add(tape.exit())
    ack = tape.confirm()
    ack[key] = dict(
        contracts="3",
        amount="297",
        fee="0",
        intent=digest("other"),
        side="BUY",
        status="PARTIAL",
        evidence="",
    )[key]
    with pytest.raises(ValueError):
        tape.add(ack)
    assert tape.rows[-1]["state"] == "PENDING"
    tape.add(tape.confirm())
    with pytest.raises(ValueError, match="FILL_ID"):
        tape.add(dict(tape.reconcile(), fill_id="another"))


@pytest.mark.parametrize(
    "key",
    [
        "mark_time",
        "book_time",
        "episode",
        "position",
        "binding",
        "parent",
        "source",
        "decision",
        "instrument",
    ],
)
def test_market_or_episode_cannot_be_substituted(tape, key):
    tape.book(tape.review())
    e = tape.exit()
    e[key] = dict(mark_time=1, book_time=2, episode="wrong", position="-2", decision="d1").get(
        key, digest("wrong")
    )
    with pytest.raises(ValueError):
        tape.add(e)


def test_separate_native_units_for_partial_opening(tape):
    larger = Tape(tape.terms["mode"], replace(CONTRACT, contract_size=D(10)))
    larger.terms["capital"] = "3000"
    opened = larger.book(larger.review(), qty=1)
    assert opened["action"] == "OPEN_PARTIAL" and D(opened["account"]["position"]) == 1
    assert D(larger.rows[1]["fill"]["base"]) == 10
    assert D(opened["account"]["fees"]) == D("1.010")
    closed = larger.book(larger.exit(mark=105))
    assert D(closed["account"]["equity"]) == D("3027.95")
    assert D(closed["account"]["fees"]) == D("2.05")


@pytest.mark.parametrize(
    "key", ["reserve", "coverage", "estimate", "history", "tie", "independent"]
)
def test_new_entry_can_wait_without_reactivating_old_side(tape, key):
    tape.book(tape.review())
    flat = tape.book(tape.exit())
    review = tape.review("SHORT")
    choice = review["reviews"]["SHORT"]
    if key == "reserve":
        choice["reserve"] = "10000"
    elif key == "coverage":
        review["covered"] = False
    elif key == "estimate":
        choice.pop("estimate")
    elif key == "history":
        choice["estimate"] = split.individual.result("NO_CONFIRMED_DURATION")
        choice["evidence"] = choice["estimate"]["sha256"]
    elif key == "tie":
        review["reviews"]["LONG"]["allowed"] = True
    else:
        tape.terms["role"] = "INDEPENDENT"
        with pytest.raises(ValueError, match="TERMS"):
            tape.add(review)
        return
    row = tape.add(review)
    assert row["review_allowed"] and row["state"] == "BOUND_FLAT"
    assert flat["account"] == row["account"] and row["action"] in ("WAIT", "UNFILLED")
    assert "local_release" not in row


def test_forecast_will_not_use_one_favorable_outlier(tape):
    for finish in (101, 115):
        tape.book(tape.review())
        assert tape.add(tape.exit("HOLD", 110))["action"] == "HOLD"
        tape.book(tape.exit(mark=finish))
        tape.book(tape.review("SHORT"))
        tape.book(tape.exit())
    tape.book(tape.review())
    row = tape.add(tape.exit("HOLD", 110))
    f = row["forecast"]
    assert f["n"] == 2 and D(f["expected_hold_extra"]) < 0 < D(f["worst_for_close"])
    assert row["action"] == "HOLD" and not f["protect"]


def test_bad_request_seal_and_future_signal_do_not_change_checkpoint(tape):
    tape.book(tape.review())
    checkpoint = tape.replay()
    event = tape.exit()
    packet = sealed(dict(terms=tape.terms, events=tape.events + [event]))
    with pytest.raises(ValueError, match="SEAL"):
        split.replay(packet, trusted=digest("foreign"), contract=tape.contract)
    assert tape.replay(checkpoint=checkpoint) == checkpoint
    changed = deepcopy(tape.events)
    changed[0]["reviews"]["LONG"]["estimate"]["body"]["median_seconds"] = "300"
    with pytest.raises(ValueError, match="SEAL"):
        tape.replay(changed)


@pytest.mark.parametrize(
    "reason", ["reserve", "deadline", "capital", "same_book", "same_decision", "future_price"]
)
def test_missing_reentry_constraints_keep_reconciled_capital_closed(tape, reason):
    if reason == "capital":
        tape.terms["capital"] = "250"
    tape.book(tape.review())
    flat = tape.book(tape.exit())
    r = tape.review("SHORT", contracts="3")
    if reason == "reserve":
        r["reviews"]["SHORT"]["reserve"] = "0"
    elif reason == "deadline":
        tape.terms["end"] = r["at"] + 60
        # A different end time changes the initial binding. Rebuild the prefix.
        other = Tape(tape.terms["mode"])
        other.terms.update(tape.terms)
        other.book(other.review())
        other.book(other.exit())
        tape = other
        r = tape.review("SHORT", contracts="3")
    elif reason in ("same_book", "same_decision", "future_price"):
        if reason == "same_book":
            r["book_time"] = flat["at"]
        elif reason == "same_decision":
            r["decision"] = tape.events[3]["decision"]
        else:
            r["mark_time"] += 1
        with pytest.raises(ValueError):
            tape.add(r)
        return
    row = tape.add(r)
    assert row["action"] == "WAIT" and row["account"] == flat["account"]


def test_separate_price_and_fee_on_multi_level_order_book(tape):
    tape.book(tape.review())
    e = tape.exit(mark=103)
    e["book"]["bids"] = [["102", "1"], ["101", "4"]]
    e["book_digest"] = digest(e["book"])
    e["source"] = digest(
        {
            k: e[k]
            for k in (
                "binding",
                "instrument",
                "book_digest",
                "mark_digest",
                "book",
                "book_time",
                "mark",
                "mark_time",
                "known",
                "expires",
            )
        }
    )
    p = tape.add(e)
    assert D(p["quote"]["turnover"]) == 203 and D(p["quote"]["fee"]) == D(".203")
    partial = tape.add(tape.confirm(1))
    assert partial["fill"]["price"] == "102" and partial["fill"]["book"]["levels"] == [["102", "1"]]
    assert D(partial["account"]["fees"]) == D(".304")


def test_clean_process_restart_from_unconfirmed_ack(tape, tmp_path):
    import subprocess

    tape.book(tape.review())
    tape.add(tape.exit())
    tape.add(
        tape.event(
            "CONFIRM", intent=tape.rows[-1]["intent"], status="UNKNOWN", evidence=digest("timeout")
        )
    )
    checkpoint = tape.replay()
    tape.add(tape.confirm())
    tape.add(tape.reconcile())
    tape.book(tape.review("SHORT"))
    packet = sealed(dict(metadata=tape.contract.to_dict(), terms=tape.terms, events=tape.events))
    for name, value in (("tape", packet), ("prefix", checkpoint)):
        (tmp_path / name).write_text(json.dumps(value))
    raw = subprocess.check_output(
        [
            "./scripts/pt",
            "-B",
            "-m",
            "scripts.ops.prepare_double_play_split_v1",
            str(tmp_path / "tape"),
            "--trusted-tape",
            packet["sha256"],
            "--checkpoint",
            str(tmp_path / "prefix"),
            "--trusted-checkpoint",
            checkpoint["sha256"],
        ]
    )
    assert json.loads(raw) == tape.replay()


@pytest.mark.parametrize("cause", ["hard_risk_exit", "adverse_scope_exit"])
def test_risk_reduction_finishes_only_authorized_quantity_even_after_partial(tape, cause):
    first = tape.book(tape.review(contracts="4"))
    e = dict(tape.exit("REDUCE"), cause=cause, reduce_contracts="2")
    rest = tape.book(e, qty=1)
    assert rest["action"] == "REMAINDER" and D(rest["reduction_due"]) == -1
    reduced = tape.book(tape.exit("HOLD"))
    assert reduced["action"] == "REDUCED" and reduced["episode"] == first["episode"]
    assert not reduced["review_allowed"] and D(reduced["account"]["position"]) == 2
    assert D(tape.rows[-2]["fill"]["contracts"]) == 1
    hold = tape.add(tape.exit("HOLD", mark=110))
    assert hold["action"] == "HOLD" and D(hold["forecast"]["source"]["net"]) == D("15.580")
    tape.book(tape.exit())
    assert tape.rows[-1]["confirmed_history"] == 0
    assert len([r for r in tape.rows if "local_release" in r]) == 1


def test_profit_trigger_cannot_be_submitted_as_mandatory(tape):
    tape.book(tape.review())
    for cause in ("profit_protection_exit", "hard_risk_exit", "adverse_scope_exit"):
        with pytest.raises(ValueError, match="EXIT_CLASS"):
            tape.add(dict(tape.exit("MANDATORY"), cause=cause))
    with pytest.raises(ValueError, match="REDUCE_SIZE"):
        tape.add(dict(tape.exit("REDUCE"), reduce_contracts="3"))
    assert tape.add(tape.exit("MANDATORY"))["reason"] == "MANDATORY"
