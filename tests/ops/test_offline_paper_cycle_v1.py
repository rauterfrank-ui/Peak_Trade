from tests.ops.test_offline_flat_paper_v1 import D, fixture, originals, pytest
from scripts.ops import offline_paper_cycle_v1 as e
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import XperpPaperSlotV1


def case(root, lane, direction):
    slot = XperpPaperSlotV1("LANE_2", "SOL", "310919") if lane == 2 else fixture.UP_PAPER_SLOT
    start, step = map(D, (".0335", ".00030") if lane == 2 else (".2032", ".0018"))

    def record(i, price, depth=100):
        m = fixture._market(i, slot=slot, price=price, direction=direction, depth=depth)
        return originals.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06)

    base = D(".0335") if lane == 2 else D(".2")
    training = {
        str(i): [record(i * 35, base), record(i * 35 + 31, base + direction * D(price))]
        for i, price in enumerate(
            [".0009", ".0008", "-.0034"] if lane == 2 else [".006", ".004", "-.02"]
        )
    }
    plan = originals.register(
        training["0"][0].market,
        revision="f" * 40,
        side="BUY" if direction == 1 else "SELL",
        minutes=1,
        registered=fixture.C1,
        holdout=fixture.C1 + 280,
        max_lag=3,
        limit=D(100),
        development=list(training),
        comparison=["a", "b"],
        replication=["c", "d"],
        minimum_delta=D(0),
        max_drawdown=D(1),
        uncertainty=D(2),
    )
    k = originals.retain(root / "plan.json", plan)
    dev = originals.develop(
        root,
        k,
        training,
        anchors={name: originals.tape_key(name, v) for name, v in training.items()},
    )

    def series(n):
        return [record(i + n, start + direction * min(i, 2) * step) for i in range(4)]

    return k, dev, series, record


def cycle(root, k, dev, tape, index=0, **kwargs):
    selected = originals.models(root, k, dev)[index]["version"] if index is not None else None
    key = e.run(
        root, k, dev, "a", tape, trusted=originals.tape_key("a", tape), version=selected, **kwargs
    )
    folder = next(
        f.parent
        for f in root.glob("*/result.json")
        if originals.digest(originals.study.read_v1(f)) == key
    )
    report, events = e.read_cycle(folder, key)
    if len(events) == len(tape):
        from scripts.ops.admit_scheduled_learning_v1 import read_offline_paper_comparison_v1

        assert (
            read_offline_paper_comparison_v1(
                folder,
                key,
                tape=originals.tape_key("a", tape),
                plan=k,
                development=dev,
                version=selected,
            )
            == report["feedback"]
        )
    return report, events


@pytest.mark.parametrize(
    "lane,direction,price",
    [(2, 1, ".03407"), (2, -1, ".03293"), (5, 1, ".20675"), (5, -1, ".19964")],
)
@pytest.mark.parametrize("turn", [True, False])
def test_original_entry_wait_and_switch(tmp_path, lane, direction, price, turn):
    k, dev, series, record = case(tmp_path, lane, direction)
    tape = series(112) + [record(i, D(price), 200) for i in [116, 117]]
    if not turn:
        tape += series(125)
    tape += [record(145, tape[-1].market.mark, 200)]
    lots = None if turn else (40 if lane == 2 else 6)
    result, events = cycle(tmp_path, k, dev, tape, close_lots=lots, deferred=direction == 1)
    statuses = [ev["result"]["status"] for ev in events]
    assert statuses[:4] == ["EVALUATED", "EVALUATED", "FIRST_FILL_BOOKED", "WAIT"]
    assert result["started_at"] == tape[0].booked
    assert result["elapsed"] == tape[-1].booked - tape[0].booked and not result["covered"]
    assert events[2]["result"]["fill"]["side"] == ("BUY" if direction == 1 else "SELL")
    assert result["outcomes"]
    assert result["feedback"]["observations"]
    assert any(
        o["fill"] == events[2]["result"]["fill"]["fill_id"] and o["measurement"]
        for o in result["feedback"]["observations"]
    )
    if turn:
        assert statuses[4] == "NET_REVERSAL_BOOKED", events[4]["result"]
        assert len(events[-1]["account"]["fill_order"]) == 2
    else:
        assert statuses[4:9] == ["PARTIAL", "CLOSED", "EVALUATED", "EVALUATED", "FIRST_FILL_BOOKED"]
        assert events[5]["account"]["position"] is None
        assert events[2]["result"]["episode_id"] != events[8]["result"]["episode_id"]
        assert len(events[-1]["account"]["fill_order"]) == 4
        assert events[4]["result"]["decision_id"] == events[5]["result"]["decision_id"]
    assert (result, events) == cycle(
        tmp_path, k, dev, tape, close_lots=lots, deferred=direction == 1
    )


def test_same_tape_control_and_integrity(tmp_path):
    k, dev, series, _ = case(tmp_path, 5, 1)
    tape = series(112)
    for index in (None, 1):
        _, events = cycle(tmp_path, k, dev, tape, index)
        assert not events[-1]["account"]["fill_order"]
    result, events = cycle(tmp_path, k, dev, tape, duration=2)
    assert result["covered"] and len(events) == 2
    path = next(tmp_path.glob("*/" + result["generation"] + "/0.event"))
    path.write_text("{}")
    with pytest.raises(ValueError, match="ARCHIVE"):
        cycle(tmp_path, k, dev, tape, duration=2)
    with pytest.raises(ValueError, match="SESSION"):
        e.run(tmp_path, k, dev, "a", tape, trusted="0" * 64, version=None)


def test_repeating_average_exact_turnover():
    from types import SimpleNamespace
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        xperp_paper_episode_outcome_v1 as archive,
        slot2_paper_reversal_v1 as book,
    )

    m = fixture._market(0, slot=XperpPaperSlotV1("LANE_2", "SOL", "310919"), price=D(".0341"))
    qty = D(22)
    price, total = m.book.execution_v1("BUY", qty)
    unit = m.native_contract.contract_size
    assert qty * price * unit != total * unit
    reader = SimpleNamespace(profile=dict(contract=m.native_contract.to_dict()), contract_size=unit)
    plan = dict(opening_book_v1=book.opening_book_proof_v1(m), source_hashes=dict(m.source_hashes))
    fill = SimpleNamespace(side="BUY", quantity=qty, fill_price=price)
    assert archive._Archive._turnover(reader, plan, fill) == total * unit
    plan["source_hashes"]["book"] = "f" * 64
    with pytest.raises(ValueError, match="PAPER_BOOK_SOURCE"):
        archive._Archive._turnover(reader, plan, fill)


def test_settlement_once(tmp_path):
    k, dev, series, _ = case(tmp_path, 5, 1)
    tape = series(112)
    for i in [569, 570]:
        market = fixture._market(
            i, slot=fixture.UP_PAPER_SLOT, price=tape[-1].market.mark, settled_rate="0.0012"
        )
        tape.append(
            originals.Sample(market, market.observed_unix + 0.05, market.observed_unix + 0.06)
        )
    result, events = cycle(tmp_path, k, dev, tape)
    assert len(events[-1]["account"]["funding_events"]) == 1
    assert D(events[-1]["account"]["funding_pnl"]) < 0
    assert sum(r["status"] == "FUNDING_BOOKED" for r in result["feedback"]["transitions"]) == 1


def test_blocked_turn_shallow_and_invalid_sources(tmp_path):
    from dataclasses import replace

    k, dev, series, record = case(tmp_path, 2, 1)
    tape = series(112) + [record(116, D(".03407"))]
    _, events = cycle(tmp_path, k, dev, tape)
    assert events[-1]["result"]["status"] == "REVERSAL_BLOCKED"
    assert len(events[-1]["account"]["fill_order"]) == 1
    with pytest.raises(ValueError, match="TIME"):
        cycle(tmp_path, k, dev, [replace(tape[0], booked=tape[0].market.trade_deadline)])
    with pytest.raises(ValueError, match="ASSIGNMENT_PIN"):
        cycle(tmp_path, k, dev, tape, assignments=[{}])
    wrong = fixture._market(116, slot=fixture.UP_PAPER_SLOT, price=D(".2"))
    with pytest.raises(ValueError, match="MARKET"):
        cycle(tmp_path, k, dev, [replace(tape[-1], market=wrong)])


@pytest.mark.parametrize(
    "cut", ["start.json", "2.event", "4.event", "5.event", "8.event", "result.json"]
)
def test_crash_and_retry(tmp_path, cut):
    import os
    import multiprocessing

    k, dev, series, record = case(tmp_path, 5, 1)
    tape = series(112) + [record(i, D(".20675")) for i in (116, 117)] + series(125)

    def interrupted():
        save = e.retain

        def terminate(path, body):
            pin = save(path, body)
            if path.name == cut:
                os._exit(79)
            return pin

        e.retain = terminate
        cycle(tmp_path, k, dev, tape, close_lots=6)

    writer = multiprocessing.get_context("fork").Process(target=interrupted)
    writer.start()
    writer.join(45)
    if writer.is_alive():
        writer.kill()
        writer.join()
    assert writer.exitcode == 79
    start = next(tmp_path.glob("*/start.json"))
    original = start.read_bytes()
    result, events = cycle(tmp_path, k, dev, tape, close_lots=6)
    assert start.read_bytes() == original
    assert len(events[-1]["account"]["fill_order"]) == 4
    assert len(result["feedback"]["transitions"]) == 4
    assert len(list(tmp_path.glob("*/result.json"))) == 1


def test_time_limited_model_and_opposite_signal(tmp_path):
    k, dev, series, _ = case(tmp_path, 5, 1)
    tape = series(112)
    for window in (
        dict(valid_from=tape[-1].booked),
        dict(valid_until=tape[2].booked),
        dict(revoked_at=tape[2].reviewed),
    ):
        report, events = cycle(tmp_path, k, dev, tape, **window)
        assert not events[-1]["account"]["fill_order"]
        assert report["started_at"] == tape[0].booked
    from tests.ops.test_offline_flat_paper_v1 import holdout

    _, events = cycle(tmp_path, k, dev, holdout(direction=-1))
    assert not events[-1]["account"]["fill_order"]


@pytest.mark.parametrize("fault", ["account", "cursor", "quantity", "parent", "g17"])
def test_precommit_conflict_never_books(tmp_path, monkeypatch, fault):
    from dataclasses import replace

    k, dev, series, _ = case(tmp_path, 5, 1)
    verify = e._Entry.verify

    def conflict(self, session, cycle, fill, evidence, clock):
        if fault == "cursor":
            monkeypatch.setattr(
                e.occupied,
                "load_current_productive_sidestate_confirmation_cursor_v1",
                lambda path: {},
            )
        elif fault == "account":
            self.proof[1].budget["original_snapshot"]["accounting"]["initial_equity"] = "0"
        elif fault == "quantity":
            fill = replace(fill, quantity=fill.quantity + 1)
        elif fault == "parent":
            evidence["decision_id"] = "other"
        else:
            evidence["source_hashes"] = {}
        return verify(self, session, cycle, fill, evidence, clock)

    monkeypatch.setattr(e._Entry, "verify", conflict)
    with pytest.raises(ValueError, match="OFFLINE_FLAT_(PREFLIGHT|CURSOR|G17)"):
        cycle(tmp_path, k, dev, series(112))
    assert not any(tmp_path.rglob("opening-plan.json"))
    assert not any(tmp_path.rglob("opening-fill.json"))
    assert not any(tmp_path.rglob("episodes"))
    assert e.reviews._offline.get() is None


def test_maintenance_contract_drift_is_not_booked(tmp_path):
    from dataclasses import replace

    k, dev, series, _ = case(tmp_path, 2, 1)
    tape = series(112)
    m = tape[2].market
    with pytest.raises(ValueError):
        invalid = replace(m.native_contract, maintenance_margin_rate=D("-0.01"))
        tape[2] = replace(tape[2], market=replace(m, native_contract=invalid))
        cycle(tmp_path, k, dev, tape)
    assert not list(tmp_path.rglob("opening-plan.json"))
