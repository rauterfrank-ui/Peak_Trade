"""I31. Exercise the reader, carried account, terminal books and archive boundaries."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D

import pytest

from scripts.ops import verify_reached_choice_i31_v1 as cli
from src.experiments import double_play_reached_choice_v1 as study
from tests.ops.test_double_play_acceptance_v1 import row
from tests.ops.test_double_play_forecast_loop_v1 import run, sample
from tests.ops.test_double_play_paths_v1 import account, context, point


def test_newest_matching_receipt_and_first_read_do_not_follow_origin_order():
    items = [
        sample(10, -6, known=200),
        sample(100, 2),
        sample(110, 30, size=-1),
        sample(200, 1),
        sample(210, 5),
        sample(220, -2),
    ]
    trace = run(*items)
    assert study.withdrawal(trace, items[0][0], 11)["without_latest"] is None
    first = study.withdrawal(trace, items[3][0], 201)
    assert first["parent"] == "100" and first["count"] == 1
    assert first["with_latest"]["candidate"] == "TURN"
    assert first["without_latest"]["read_net_quote"] is None
    flip = study.withdrawal(trace, items[4][0], 211)
    assert flip["first_use"] and flip["parent"] == "10" and flip["known"] == 200
    assert D(flip["sample"]["net_fraction"]) == D("-.06")
    assert flip["before"] == first["after"] and flip["count"] == 2
    assert flip["with_latest"]["packet"] == flip["without_latest"]["packet"]
    assert flip["with_latest"]["candidate"] == "CLOSE"
    assert D(flip["with_latest"]["read_net_quote"]) == -2
    assert D(flip["without_latest"]["read_net_quote"]) == 2
    assert not study.withdrawal(trace, items[5][0], 221)["first_use"]


def test_result_unavailable_at_freeze_is_never_an_input():
    def read_at(net):
        items = [sample(10, 4), sample(100, -8), sample(200, net), sample(300, -net)]
        return study.withdrawal(run(*items), items[2][0], 201)

    assert read_at(-10) == read_at(10)


@pytest.mark.parametrize("attack", ["parent", "stamp", "scope", "version", "receipt"])
def test_swapped_or_incomplete_predecessor_cannot_be_consumed(attack):
    latest = sample(200, 3)
    trace = run(sample(10, 1), sample(100, 0), latest)
    packet, cutoff = latest[0], 201
    update = trace["rows"]["100"]["update"]
    if attack == "parent":
        update["before"] = update["after"]
    elif attack == "stamp":
        cutoff += 1
    elif attack == "scope":
        packet = dict(packet, instrument="OTHER")
    elif attack == "version":
        trace["versions"][update["after"]]["body"]["samples"][0]["net_fraction"] = "9"
    else:
        trace["rows"]["10"]["update"]["known"] = 200
    with pytest.raises(ValueError):
        study.withdrawal(trace, packet, cutoff)


def fork(monkeypatch, mid, new="CLOSE", old="TURN"):
    """Supply synthetic turn terms only. Keep real closing, booking, policy and valuation."""
    ctx = context()
    p = ctx["points"][0]
    ctx["points"] = [p, point(71, mid, episode="new", old=-1)]
    fill = study.paths.pc.SimulatedFillInputV1(
        fill_id="reverse",
        instrument_id="FUT",
        quantity=D(3),
        side="SELL",
        mark_price=p.mark,
        fill_price=D(109),
        fee=D(".327"),
        slippage_cost=D("3"),
        notional=D(327),
        reduce_only=False,
        event_time_unix=p.stamp,
    )

    def reverse(a, market, execution, inputs):
        assert market == p
        return a.apply_simulated_net_reversal_v1(
            fill, current_contracts=p.old, target_contracts=p.target
        ), fill

    monkeypatch.setattr(study.paths, "reverse", reverse)
    a = account()[0]
    a.mark_to_market(p.mark)
    booking = reverse(a, p, None, None)[0].accounting_output_digest
    pf = a.portfolio_state()
    held = a.risk_state().initial_margin_required
    ctx["books"].append(
        dict(
            accounting=booking,
            fill=fill.fill_id,
            target="-1",
            fees_total=str(pf.cumulative_fees),
            equity=str(pf.equity),
        )
    )
    ctx["turns"]["10"][0].update(
        capital=dict(
            accounting_digest=booking,
            selection="bound",
            before="20",
            after=str(held),
            free_at_fill=str(pf.equity - held),
            equity=str(pf.equity),
            fill=fill.fill_id,
        ),
        confirmation=dict(fill_id=fill.fill_id, confirmed_ns=11000000000),
        costs=dict(exit_fee_allowance=".2", exit_slippage_allowance=".1", funding_allowance=".3"),
        distance="10",
        stop="120",
        after="new",
    )
    change = dict(with_latest=dict(candidate=new), without_latest=dict(candidate=old))
    ctx["signals"] = {"10": change["with_latest"]}
    window = study.prices.window(ctx["points"], [10, 71], 0, 60)
    return (
        ctx,
        0,
        {"71": 1},
        window,
        change,
        study.paths.run(ctx, "candidate"),
        study.paths.run(ctx, "baseline"),
    )


@pytest.mark.parametrize("mid", [115, 100])
@pytest.mark.parametrize("new,old", [("CLOSE", "TURN"), ("TURN", "CLOSE"), ("TURN", "TURN")])
def test_counterfactual_confirmed_both_directions_including_equal(monkeypatch, mid, new, old):
    args = fork(monkeypatch, mid, new, old)
    result = study._effect(*args)
    assert result["paired"] and result["changed"] == (new != old)
    # Reverse only the extra contract at the bid, value on the final ask and pay both fees.
    net = 109 * D(".999") - (mid + 1) * D("1.001")
    expected = net * (int(new == "TURN") - int(old == "TURN"))
    assert D(result["knowledge_net"]) == expected
    assert result["improved"] is (expected > 0)
    assert D(result["versus_always_turn"]) == (0 if new == "TURN" else -net)
    assert result["fork"]["with_cursor"] == args[5]["events"][0]["cursor"]


def test_default_turn_without_estimate_is_not_a_paired_decision(monkeypatch):
    result = study._effect(*fork(monkeypatch, 115, old=None))
    assert result["reached"] and result["without_action"] == "PREFIX"
    assert D(result["versus_always_turn"]) > 0
    assert result["versus_default"] == result["versus_always_turn"]
    assert not result["paired"]
    assert result["changed"] is result["knowledge_net"] is result["improved"] is None


@pytest.mark.parametrize("censor", ["LATE", "warning", "extra"])
def test_changed_choice_alone_cannot_create_an_outcome(monkeypatch, censor):
    args = fork(monkeypatch, 115)
    if censor == "warning":
        args[3]["protection_warning"] = True
    elif censor == "extra":
        args[3]["recorded_fills"].append("another")
    else:
        args[3]["status"] = censor
    result = study._effect(*args)
    assert result["changed"] and result["knowledge_net"] is result["improved"] is None


def test_post_close_signal_cannot_restart_a_flat_account():
    ctx = context()
    q = replace(ctx["points"][1], switched=True, target=D(1), old=D(-1))
    ctx["points"][1] = q
    ctx["signals"][q.decision] = dict(candidate="CLOSE")
    candidate = study.paths.run(ctx, "candidate")
    change = dict(with_latest=ctx["signals"][q.decision], without_latest=dict(candidate="TURN"))
    result = study._effect(ctx, 1, {}, dict(status="LATE"), change, candidate, None)
    assert not result["reached"] and result["without_action"] == "PAUSED"
    assert result["improved"] is result["knowledge_net"] is None


@pytest.mark.parametrize(
    "field", ["position", "quantity", "parent", "book", "net", "opening", "missing"]
)
def test_forged_account_or_end_book_fails_closed(monkeypatch, field):
    args = fork(monkeypatch, 115)
    event = args[5]["events"][0]
    if field == "position":
        event["account"]["position"] = "1"
    elif field == "quantity":
        event["confirmation"]["fill"]["quantity"] = "1"
    elif field == "parent":
        event["parent"] = "foreign"
    elif field == "book":
        args[3]["known_at"] += 1
    elif field == "net":
        args[3]["turn_minus_exit"] = "0"
    else:
        other = deepcopy(args[6])
        if field == "missing":
            other["terminal"] = None
            assert study._net(args[5], other, 71.1, D(0)) is None
            return
        other["opening"]["equity"] = "0"
        with pytest.raises(ValueError, match="END_BOOK"):
            study._net(args[5], other, 71.1, D(0))
        return
    with pytest.raises(ValueError, match="I31_"):
        study._effect(*args)


def lineage():
    evidence = row()
    evidence["A"]["read"]["freeze"] = "f1"
    common = dict(decision="d1", reached=True, actions=dict(baseline="TURN", candidate="CLOSE"))
    evidence.update(**common, origin="start", feedback="receipt")
    observation = dict(**common, learning_a="l1", original="start", status="LOSS")
    forecast = dict(**common, original="start", feedback="receipt", cohort="COMMON_EXIT")
    case = dict(
        decision="d1",
        actions=common["actions"],
        cohort="COMMON_EXIT",
        known=62,
        turn_minus_close="0.00030170",
        withdrawal=dict(observed=1, with_latest=dict(frozen="f1")),
        effect=dict(reached=True, versus_always_turn="-0.00030170"),
    )
    proof = dict(
        decision="d1",
        reached=True,
        learning_a="l1",
        window="LOSS",
        training_allowed=False,
        historical=study.digest(evidence),
        forecast=study.digest(forecast),
    )
    return case, forecast, evidence, proof, observation


@pytest.mark.parametrize(
    "attack",
    ["receipt", "forecast", "historical", "training", "known", "freeze", "net", "decision"],
)
def test_forecast_position_outcome_and_proof_are_bound_per_decision(attack):
    links = lineage()
    case, forecast, evidence, proof, observation = links
    assert cli._link(*links)["receipt"] == "l1"
    if attack == "receipt":
        observation["learning_a"] = "other"
    elif attack == "forecast":
        forecast["reached"] = False
    elif attack == "historical":
        evidence["extra"] = 1
    elif attack == "training":
        proof["training_allowed"] = True
    elif attack == "known":
        case["known"] += 1
    elif attack == "freeze":
        case["withdrawal"]["with_latest"]["frozen"] = "f2"
    elif attack == "net":
        case["effect"]["versus_always_turn"] = "0"
    else:
        observation["decision"] = "d2"
    with pytest.raises(ValueError, match="I31_"):
        cli._link(*links)


def test_wrong_registration_or_session_cannot_claim_independent_coverage():
    c = context()
    c["binding"].update(session="s", currency="USD")
    m = dict(
        session="s",
        instrument="FUT",
        currency="USD",
        rows=[{}] * 3,
        registration=dict(session="s", disposition="INDEPENDENT"),
    )
    for prediction in (m, dict(m, session="other")):
        with pytest.raises(ValueError, match="SCOPE"):
            study.replay(c, m, prediction, 60, expected_trace=None, expected_paths=None)


@pytest.mark.parametrize("attack", ["rehashed", "original", "current", "projection"])
def test_archive_cannot_nominate_its_own_code_or_new_seal(tmp_path, monkeypatch, attack):
    a = cli.archive
    (tmp_path / "Schritt-11-test.json").write_text("{}")
    comparison = dict(sources={a.MEMORY: "old"})
    original = deepcopy(comparison)
    pin = study.digest(comparison)
    if attack != "rehashed":
        monkeypatch.setattr(a, "STEP13", pin)
    monkeypatch.setattr(a.original, "ROOT", tmp_path)
    source = tmp_path / a.MEMORY
    source.parent.mkdir(parents=True)
    source.write_bytes(b"new")
    new = cli.sha256(b"new").hexdigest()

    monkeypatch.setattr(a, "ORIGINAL_MEMORY", "bad" if attack == "original" else "old")
    monkeypatch.setattr(a, "I29_MEMORY", "bad" if attack == "current" else new)
    reason = dict(
        rehashed="COMPARISON",
        original="ORIGINAL_READER",
        current="I29_READER",
        projection="REPLAY_SOURCE",
    )
    with pytest.raises(ValueError, match=reason[attack]):
        a.verified_plan(tmp_path, comparison, pin)
    assert comparison == original


def test_archive_rejects_redirects_and_ambiguous_evidence(tmp_path):
    p = tmp_path / "source.json"
    p.write_text("{}")
    with pytest.raises(ValueError, match="ENVELOPE"):
        cli._packet(tmp_path, "source.json")
    (tmp_path / "alias.json").symlink_to(p)
    with pytest.raises(ValueError, match="SOURCE"):
        cli._packet(tmp_path, "alias.json")
    with pytest.raises(ValueError):
        cli._packet(tmp_path, "*.json")
