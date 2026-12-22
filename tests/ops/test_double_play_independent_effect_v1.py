"""Real I07/I12 gates, Paper accounting and externally held synthetic receipts."""

from contextlib import closing
from copy import deepcopy
import sqlite3
from decimal import Decimal as D, localcontext

import pytest

from scripts.ops import verify_double_play_independent_effect_i40_v1 as cli
from src.experiments import double_play_independent_effect_v1 as effect
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_independent_study_v1 as prior

NS = prior.NS


@pytest.fixture(scope="module")
def proof():
    return prior.proof.__wrapped__()


def setup(patch, proof, *, at=421, net="-1", single=True, minimum="0", block=0):
    run = prior.Run(patch, proof)
    run.block = block
    run.series.update({k: str(100 + k + 2 * block) for k in (4, 5)})
    offset = 200 * block
    at += offset
    run.shadow()
    run.account()
    if single:
        old = prior.reg.Trial.register

        def register(t, previous=None):
            criteria = t.r["criteria"]
            criteria["independent_sessions"]["value"] = 1
            criteria["effective_sample_size"]["value"] = "1"
            criteria["minimum_net_improvement"]["value"] = minimum
            return old(t, previous)

        patch.setattr(prior.reg.Trial, "register", register)
    run.freeze()
    run.shadow(4)
    raw, _ = prior.paper.build((run.clock, run.results[4]), 5, run.results[2], net=net, block=block)
    original = raw.pop("tape")["body"]
    order = raw["order"]
    selection = dict(raw["selection"]["body"], session=f"scheduled-{run.series[5]}-s5")
    run.clock[0] = 413 + offset
    # A study fixture may obtain the actual session at the binding boundary.
    link = run.link(selection)
    raw["selection"] = sealed(selection)
    original["session"] = selection["session"]
    run.clock[0] = 414 + offset
    _, raw["load"] = prior.lock.load(
        order, prior.lock.bind(order, selection), prior.lock.artifacts()
    )
    original["load"] = raw["load"]["sha256"]
    opening, exit, hold, end = original["events"]
    exit.update(at=at, known=at - 1, mark_time=at - 1, book_time=at - 1, expires=at)
    for guard in exit["guards"].values():
        guard.update(known=at - 1, expires=at)
    exit["forecast"].update(
        training_known_at=4,
        frozen_at=at - 1,
        packet=prior.study.lock.owner.digest(
            dict(
                session=selection["session"],
                instrument="TEST",
                currency="USD",
                decision="EXIT",
                observed=at - 1,
                funding_deadline=435 + offset,
            )
        ),
    )
    run.clock[0] = at - 1
    args = dict(
        state=run.state,
        trusted_state=run.state["sha256"],
        inputs=raw,
        registrations=run.orders,
        source=lambda: run.source,
        anchors=prior.pins(raw),
        **link,
    )
    return run, args, original


def freeze(args, prefix):
    kwargs = dict(args)
    parents = kwargs.pop("inputs")
    return effect.capture(parents=parents, prefix=prefix, trusted_prefix=digest(prefix), **kwargs)


def deliver(run, args, tape, receipts):
    run.clock[0] = 484 + 200 * run.block
    inputs = dict(args["inputs"], tape=sealed(tape))
    return dict(
        args,
        inputs=inputs,
        anchors=prior.pins(inputs),
        contract=prior.paper.CONTRACT,
        captures=receipts,
        trusted_captures=prior.pins(receipts),
    )


def sample(patch, proof, *, last=115, **kwargs):
    run, args, tape = setup(patch, proof, **kwargs)
    receipt = freeze(args, tape["events"][:2])
    tape["events"][-1].update(
        mark=str(last), book=dict(bids=[[str(last - 1), "5"]], asks=[[str(last + 1), "5"]])
    )
    return run, deliver(run, args, tape, {"EXIT": receipt})


def test_first_exit_and_independent_net(monkeypatch, proof):
    run, args = sample(monkeypatch, proof)
    transition, report = effect.measure(**args)
    final, result, evidence = transition
    body = effect.verify(report, trusted=report["sha256"], **args)
    assert final["body"]["next"] == "REVIEW"
    assert body["result"] == result["sha256"] and body["evidence"] == evidence["sha256"]
    assert body["status"] == "REQUIRES_INDEPENDENT_ADJUDICATION"
    assert body["session"] == "scheduled-105-s5" and body["observations"] == 1
    assert body["authority"] == body["order_effect"] == "NONE"
    assert body["independent_improvement"] is None and not body["trainable"]
    assert not body["training_allowed"] and not body["productive_apply_authorized"]
    assert body["execution_coverage"] == dict(reached=1, filled=1, changed=True)
    assert D(body["account_delta"]) == D("7.115")
    assert D(body["primary"]["turn_minus_close"]) == D("-7.115")
    assert body["primary"]["book_ns"] == body["primary"]["target_ns"] == 481 * NS
    assert D(body["costs"]["execution_included"]) == 7
    assert D(body["costs"]["fee_saving"]) == D(".225")
    assert D(body["costs"]["funding_difference"]) == D("-.11")
    assert run.results[2]["body"]["candidate_minus_baseline"] == "-2.895"
    all_returns = dict(run.evidence, **{"5": evidence})
    checked = prior.study.review(
        final, all_returns, trusted_state=final["sha256"], anchors=prior.pins(all_returns)
    )
    assert checked["body"]["records"]["5"]["measurement"]["observed"] == body["account_delta"]


def funding_at_end(tape, event, rate):
    current = deepcopy(tape)
    _, _, hold, end = current["events"]
    hold["funding"]["next"] = event
    end.update(
        mark="108",
        book=dict(bids=[["107", "5"]], asks=[["109", "5"]]),
        known=481.9,
        funding=dict(event=event, known=481.8, next=525, preceding_mark="108", realized_rate=rate),
    )
    return current


@pytest.mark.parametrize("event", [480.5, 481, 481.5])
@pytest.mark.parametrize("rate,account", [("0", "0.108"), (".01", "-0.972"), ("-.01", "1.188")])
def test_funding_cutoff_is_the_book_not_its_receipt(monkeypatch, proof, event, rate, account):
    run, args, tape = setup(monkeypatch, proof)
    receipt = freeze(args, tape["events"][:2])
    current = funding_at_end(tape, event, rate)
    inputs = deliver(run, args, current, {"EXIT": receipt})
    transition, report = effect.measure(**inputs)
    body = effect.verify(report, trusted=report["sha256"], **inputs)
    assert body["captures"] == {"EXIT": receipt["sha256"]}
    assert body["account_delta"] == transition[1]["body"]["candidate_minus_baseline"] == account
    assert D(body["costs"]["funding_difference"]) == D("-.110") - D(108) * D(rate)
    assert ("POSITIVE_REGISTERED_NET" in body["unmet"]) == (D(account) <= 0)
    primary = body["primary"]
    assert primary["status"] == "MEASURED"
    assert primary["target_ns"] == primary["book_ns"] == 481 * NS
    assert primary["known_ns"] == 481_900_000_000
    # Short one contract. Covering at 109 costs two fees of .109 less the earlier .110 credit.
    expected = D(account) if event <= 481 else D(".108")
    assert D(primary["candidate_minus_control"]) == expected
    assert D(primary["turn_minus_close"]) == -expected
    if expected != D(account):
        wrong = dict(primary, candidate_minus_control=account, turn_minus_close=str(-D(account)))
        fake = sealed(dict(body, primary=wrong))
        with pytest.raises(ValueError, match="I40_READBACK"):
            effect.verify(fake, trusted=fake["sha256"], **inputs)


def test_funding_must_be_proven_by_packet_receipt(monkeypatch, proof):
    run, args, tape = setup(monkeypatch, proof)
    receipt = freeze(args, tape["events"][:2])
    current = funding_at_end(tape, 481.5, ".01")
    end = current["events"][-1]
    end["funding"]["known"] = 481.91
    with pytest.raises(ValueError, match="FUNDING"):
        effect.measure(**deliver(run, args, current, {"EXIT": receipt}))
    end["funding"] = None
    body = effect.measure(**deliver(run, args, current, {"EXIT": receipt}))[1]["body"]
    assert body["status"] == "INCOMPLETE"
    assert body["account_delta"] is body["primary"] is None


def test_prior_packet_can_already_contain_funding_after_the_next_book(monkeypatch, proof):
    run, args, tape = setup(monkeypatch, proof)
    receipt = freeze(args, tape["events"][:2])
    current = funding_at_end(tape, 481.5, ".01")
    _, _, hold, end = current["events"]
    middle = dict(
        deepcopy(hold),
        at=481.95,
        known=481.9,
        expires=481.95,
        mark_time=480,
        book_time=480,
        decision="receipt",
        source=digest("receipt"),
        funding=end["funding"],
    )
    for guard in middle["guards"].values():
        guard.update(known=481.9, expires=481.95, decision="receipt")
    current["events"].insert(3, middle)
    end.update(known=481.99, funding=None)
    body = effect.measure(**deliver(run, args, current, {"EXIT": receipt}))[1]["body"]
    assert body["primary"]["candidate_minus_control"] == "0.108"
    assert body["account_delta"] == "-0.972"


@pytest.mark.parametrize("event,expected", [(480.999999999, "-0.972"), (481.000000001, "0.108")])
def test_actual_book_boundary_to_one_nanosecond(monkeypatch, proof, event, expected):
    run, args, tape = setup(monkeypatch, proof, at=420)
    receipt = freeze(args, tape["events"][:2])
    current = funding_at_end(tape, event, ".01")
    body = effect.measure(**deliver(run, args, current, {"EXIT": receipt}))[1]["body"]
    assert body["primary"]["target_ns"] == 480 * NS
    assert body["primary"]["book_ns"] == 481 * NS
    assert body["primary"]["candidate_minus_control"] == expected
    assert body["account_delta"] == "-0.972"


@pytest.mark.parametrize("at,status", [(422, "NO_END_BOOK"), (421, "MEASURED"), (417, "MEASURED")])
def test_account_end_is_not_the_book_clock(monkeypatch, proof, at, status):
    _, args = sample(monkeypatch, proof, at=at)
    b = effect.measure(**args)[1]["body"]
    assert b["primary"]["status"] == status
    assert b["account_delta"] == "7.115"
    if at == 422:
        assert b["unmet"] == ["PRIMARY_BOOK"] and b["primary"]["turn_minus_close"] is None


@pytest.mark.parametrize("at,status", [(416, "MEASURED"), (415, "LATE")])
def test_lag_boundary_inclusive(monkeypatch, proof, at, status):
    run, args, tape = setup(monkeypatch, proof, at=at)
    # Move the synthetic opening inside the admitted interval before the exit.
    tape["events"][0].update(at=414.5, known=414, mark_time=414, book_time=414)
    for guard in tape["events"][0]["guards"].values():
        guard.update(known=414)
    tape["events"][1].update(known=at - 0.5, book_time=at - 0.5, mark_time=at - 0.5)
    f = tape["events"][1]["forecast"]
    f.update(
        frozen_at=at - 0.5,
        packet=prior.study.lock.owner.digest(
            dict(
                session=tape["session"],
                instrument="TEST",
                currency="USD",
                decision="EXIT",
                observed=at - 0.5,
                funding_deadline=435,
            )
        ),
    )
    run.clock[0] = at - 0.5
    with pytest.MonkeyPatch.context() as m:
        m.setattr(prior.study, "time_ns", lambda: int(run.clock[0] * NS))
        receipt = freeze(args, tape["events"][:2])
    _, result = effect.measure(**deliver(run, args, tape, {"EXIT": receipt}))
    assert result["body"]["primary"]["status"] == status


@pytest.mark.parametrize(
    "net,last,delta,changed",
    [("0", 105, "-2.895", True), ("-1", 115, "7.115", True), (".01", 115, "0", False)],
)
def test_net_sign_and_unchanged_choice(monkeypatch, proof, net, last, delta, changed):
    _, args = sample(monkeypatch, proof, last=last, net=net)
    report = effect.measure(**args)[1]["body"]
    assert D(report["account_delta"]) == D(delta)
    assert report["execution_coverage"]["changed"] is changed
    if not changed:
        assert report["primary"] is None and "EXECUTED_CHANGE" in report["unmet"]
    elif last == 105:
        assert report["unmet"] == ["POSITIVE_REGISTERED_NET"]
        assert report["primary"]["turn_minus_close"] == "2.895"


@pytest.mark.parametrize(
    "limits,unmet",
    [
        ({"single": False}, ["SESSIONS", "SAMPLE_CAPACITY"]),
        ({"minimum": "7.115"}, []),
        ({"minimum": "7.11500000000000000000000000001"}, ["POSITIVE_REGISTERED_NET"]),
    ],
)
def test_no_borrowing_sessions_or_rounding_the_minimum(monkeypatch, proof, limits, unmet):
    _, args = sample(monkeypatch, proof, **limits)
    with localcontext() as ctx:
        ctx.prec = 5
        b = effect.measure(**args)[1]["body"]
    assert b["unmet"] == unmet and b["observations"] == 1


def reseal(args, key):
    args["inputs"][key] = sealed(args["inputs"][key]["body"])
    args["anchors"][key] = args["inputs"][key]["sha256"]


@pytest.mark.parametrize("kind", ["book", "forecast", "guard", "position", "opening", "source"])
def test_new_tape_pin_cannot_rewrite_pre_fill_input(monkeypatch, proof, kind):
    _, args = sample(monkeypatch, proof)
    opening, exit, *_ = args["inputs"]["tape"]["body"]["events"]
    if kind == "book":
        exit["book"]["bids"][0][1] = "4"
    elif kind == "forecast":
        exit["forecast"]["expected_net_quote"] = "-2"
    elif kind == "guard":
        exit["guards"]["candidate"]["source"] = digest("other")
    elif kind == "position":
        exit["target"] = "-2"
    elif kind == "opening":
        opening["book"]["asks"][0][1] = "4"
    else:
        exit["source"] = digest("other")
    reseal(args, "tape")
    with pytest.raises(ValueError, match="REPLAY|PROTECTION"):
        effect.measure(**args)


@pytest.mark.parametrize(
    "kind",
    [
        "after",
        "before",
        "prefix",
        "train",
        "extra",
        "slot",
        "load",
        "shadow",
        "role",
        "registered",
        "link",
        "model",
        "source",
        "prior",
    ],
)
def test_no_post_outcome_capture_or_wrong_identity(monkeypatch, proof, kind):
    run, args, tape = setup(monkeypatch, proof)
    prefix = tape["events"][:2]
    if kind == "after":
        run.clock[0] = 421
    elif kind == "before":
        run.clock[0] = 419
    elif kind == "prefix":
        prefix.append(tape["events"][2])
    elif kind == "train":
        prefix[-1]["forecast"]["training_known_at"] = 5
    elif kind == "extra":
        args["inputs"]["tape"] = sealed(tape)
    elif kind in ("slot", "role"):
        args["inputs"]["selection"]["body"][kind] = 2 if kind == "slot" else "DEVELOPMENT"
        reseal(args, "selection")
    elif kind == "load":
        args["inputs"]["load"]["body"]["loaded"]["candidate"] = digest("other")
        reseal(args, "load")
    elif kind == "shadow":
        args["inputs"]["shadow"] = run.results[1]
        reseal(args, "shadow")
    elif kind == "registered":
        args["registrations"]["5"] = args["registrations"]["4"]
    elif kind == "link":
        receipt = args["link"]["body"]["receipt"]["body"]
        receipt["evidence"]["group"] = digest("other")
        args["link"]["body"]["receipt"] = sealed(receipt)
        args["link"] = sealed(args["link"]["body"])
        args["link_pin"] = args["link"]["sha256"]
    elif kind == "model":
        args["state"]["body"]["spec"]["model"] = digest("other")
    elif kind == "source":
        run.source["revision"] = "c" * 40
    elif kind == "prior":
        args["inputs"]["prior"] = run.results[1]
        reseal(args, "prior")
    with pytest.raises(ValueError):
        freeze(args, prefix)


@pytest.mark.parametrize(
    "kind",
    [
        "expired",
        "missing",
        "extra",
        "swapped",
        "backdated",
        "seal",
        "model",
        "data",
        "order4",
        "source",
        "duplicate",
        "clock",
    ],
)
def test_readback_rejects_rebinding(monkeypatch, proof, kind):
    run, args = sample(monkeypatch, proof)
    tape = args["inputs"]["tape"]["body"]
    if kind == "expired":
        run.clock[0] = 494
    elif kind == "missing":
        args["captures"].clear()
        args["trusted_captures"].clear()
    elif kind == "extra":
        args["captures"]["X"] = args["captures"]["EXIT"]
        args["trusted_captures"] = prior.pins(args["captures"])
    elif kind in ("swapped", "backdated", "seal"):
        receipt = args["captures"]["EXIT"]["body"]
        if kind == "backdated":
            receipt["captured_ns"] -= 1
        else:
            receipt["model"] = digest("other")
        if kind != "seal":
            args["captures"]["EXIT"] = sealed(receipt)
            args["trusted_captures"] = prior.pins(args["captures"])
    elif kind in ("model", "data"):
        tape[kind] = digest("other")
    elif kind == "order4":
        args["registrations"]["4"]["body"]["request"]["trial"] = 2
    elif kind == "source":
        run.source["revision"] = "c" * 40
    elif kind == "duplicate":
        tape["events"][-1]["source"] = tape["events"][0]["source"]
    elif kind == "clock":
        tape["events"][-1]["book_time"] = 432
    reseal(args, "tape")
    with pytest.raises(ValueError):
        effect.measure(**args)


@pytest.mark.parametrize("kind", ["forecast", "depth", "gap", "veto"])
def test_incomplete_is_never_an_invented_gain(monkeypatch, proof, kind):
    run, args, tape = setup(monkeypatch, proof)
    _, exit, hold, end = tape["events"]
    if kind == "forecast":
        exit["forecast"] = None
    elif kind == "depth":
        hold["guards"]["baseline"].update(position="1", target="1")
        # The baseline needs two at the reversal but only one is offered.
        exit["book"]["bids"][0][1] = "1"
    elif kind == "gap":
        hold["book"] = None
    else:
        exit["guards"]["candidate"]["allowed"] = False
        hold["guards"]["candidate"].update(position="1", target="1")
    receipt = freeze(args, tape["events"][:2])
    b = effect.measure(**deliver(run, args, tape, {"EXIT": receipt}))[1]["body"]
    assert b["primary"] is None and b["independent_improvement"] is None
    if b["status"] == "INCOMPLETE":
        assert b["observations"] == 0 and b["account_delta"] is None
    else:
        assert b["status"] == "WAIT" and not b["execution_coverage"]["changed"]
        assert b["observations"] == 0 and b["execution_coverage"]["filled"] == 0


def test_resealed_report_and_hidden_fee_rejected(monkeypatch, proof):
    _, args = sample(monkeypatch, proof)
    transition, report = effect.measure(**args)
    fake = sealed(dict(report["body"], account_delta="123"))
    with pytest.raises(ValueError, match="READBACK"):
        effect.verify(fake, trusted=fake["sha256"], **args)
    arm = deepcopy(transition[1]["body"]["arms"]["baseline"])
    arm["terminal"]["fill"]["fee"] = "0"
    with pytest.raises(ValueError, match="FILL"):
        effect._ledger(args["inputs"]["tape"]["body"]["events"], arm, args["contract"], D(".001"))


@pytest.mark.parametrize("kind", ["first", "depth", "interrupted", "before_next_action"])
def test_first_book_before_any_action_and_no_later_substitute(monkeypatch, proof, kind):
    run, args, tape = setup(monkeypatch, proof, at=419)
    _, exit, hold, end = tape["events"]
    if kind == "depth":
        exit["target"] = exit["guards"]["baseline"]["target"] = "-2"
        hold["guards"]["baseline"].update(position="-2", target="-2")
    receipt = freeze(args, tape["events"][:2])
    middle = deepcopy(hold)
    middle.update(
        funding=None,
        source=digest("middle"),
        decision="second",
        at=480,
        known=479,
        book_time=479,
        mark_time=479,
        expires=480,
        mark="115",
        book=dict(bids=[["114", "5"]], asks=[["116", "1"]]),
    )
    guard = middle["guards"]["baseline"]
    guard.update(decision="second", known=479, expires=480)
    if kind in ("interrupted", "before_next_action"):
        middle.update(kind="EXIT", target="1", forecast=None)
        guard.update(target="1")
        if kind == "interrupted":
            middle["book_time"] = 478
    tape["events"].insert(3, middle)
    b = effect.measure(**deliver(run, args, tape, {"EXIT": receipt}))[1]["body"]
    p = b["primary"]
    if kind in ("depth", "interrupted"):
        assert p["status"] == kind.upper() and p["turn_minus_close"] is None
        assert b["account_delta"] is not None and "PRIMARY_BOOK" in b["unmet"]
    else:
        assert p["source"] == middle["source"] and p["book_ns"] == 479 * NS
        assert p["candidate_minus_control"] == "7.115" and b["account_delta"] != "7.115"
        assert b["execution_coverage"] == dict(reached=1, filled=1, changed=True)


def test_second_level_is_not_double_charged_as_slippage(monkeypatch, proof):
    run, args, tape = setup(monkeypatch, proof)
    tape["events"][1]["book"]["bids"] = [["109", "1"], ["108", "2"]]
    receipt = freeze(args, tape["events"][:2])
    b = effect.measure(**deliver(run, args, tape, {"EXIT": receipt}))[1]["body"]
    assert D(b["account_delta"]) == D("-1.896")
    assert D(b["costs"]["fee_saving"]) == D(".214")


@pytest.mark.parametrize("kind", ["prefix", "future", "paper2", "shadow", "training", "no_exit"])
def test_capture_admission(monkeypatch, proof, kind):
    run, args, tape = setup(monkeypatch, proof)
    prefix = tape["events"][:2]
    if kind == "prefix":
        kwargs = dict(args)
        parents = kwargs.pop("inputs")
        with pytest.raises(ValueError, match="PREFIX"):
            effect.capture(parents=parents, prefix=prefix, trusted_prefix=digest([]), **kwargs)
        return
    if kind == "future":
        prefix[-1]["book_time"] = 421
    elif kind == "training":
        prefix[-1]["forecast"]["training_known_at"] = 0.5
    elif kind == "no_exit":
        prefix.pop()
    elif kind == "paper2":
        args["inputs"]["order"] = run.routes[2]["order"]
        reseal(args, "order")
    else:
        args["inputs"]["shadow"] = run.results[1]
        reseal(args, "shadow")
    with pytest.raises(ValueError):
        freeze(args, prefix)


@pytest.mark.parametrize("kind", ["known", "new", "slot", "missing", "session", "link"])
def test_inventory_is_read_only_and_cannot_self_register(tmp_path, monkeypatch, kind):
    root = tmp_path / "receiver"
    root.mkdir()
    path = root / "jobs.sqlite"
    runs = [100, 200] if kind == "new" else [100]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE runs(id INTEGER)")
        db.execute("CREATE TABLE jobs(run INTEGER,slot INTEGER,session TEXT,state TEXT)")
        for run in runs:
            db.execute("INSERT INTO runs VALUES (?)", (run,))
            for slot in (1, 2, 4, 5):
                db.execute(
                    "INSERT INTO jobs VALUES (?,?,?,?)",
                    (run, slot, f"scheduled-{run}-s{slot}", "RETURNED"),
                )
        if kind == "missing":
            db.execute("DELETE FROM jobs WHERE slot=2")
        if kind == "slot":
            db.execute("UPDATE jobs SET slot=3 WHERE slot=1")
        if kind == "session":
            db.execute("UPDATE jobs SET session='other' WHERE slot=1")
    if kind == "link":
        path.rename(root / "other")
        path.symlink_to(root / "other")
    before = path.read_bytes()
    if kind in ("known", "new"):
        trial = prior.reg.Trial([0], prior.study.registration.REOPEN)
        monkeypatch.setattr(cli.registration, "source", lambda: trial.source)
        old = sealed(
            dict(
                runs=["100"], registered_pairs=0, selections=4, unresolved=list(trial.r["criteria"])
            )
        )
        monkeypatch.setattr(cli.historical, "verify", lambda _: old)
        monkeypatch.setattr(cli, "I32", old["sha256"])
        report = cli.verify(tmp_path, tmp_path)["body"]
        assert report["measurement"] is report["independent_improvement"] is None
        assert report["unreviewed"] == (["200"] if kind == "new" else [])
        assert report["status"] == (
            "REQUIRES_ORIGINAL_REGISTRATIONS"
            if kind == "new"
            else "WAIT_NEW_INDEPENDENT_REGISTRATION"
        )
    else:
        with pytest.raises(ValueError):
            cli.inventory(tmp_path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("index", [0, 1, 2, 3])
def test_development_quotes_stay_excluded_even_with_a_new_group(monkeypatch, proof, index):
    run, args, tape = setup(monkeypatch, proof)
    old = args["inputs"]["prior"]["body"]["arms"]["baseline"]["events"][index]["source"]
    tape["events"][index]["source"] = old
    with pytest.raises(ValueError, match="SOURCE_REUSE"):
        receipt = freeze(args, tape["events"][:2])
        effect.measure(**deliver(run, args, tape, {"EXIT": receipt}))


def test_unpinned_same_action_estimate_would_survive_the_old_account_check(monkeypatch, proof):
    _, args = sample(monkeypatch, proof)
    baseline = effect.measure(**args)[0][1]["body"]
    tape = args["inputs"]["tape"]["body"]
    tape["events"][1]["forecast"]["expected_net_quote"] = "-99"
    reseal(args, "tape")
    native = prior.study.accounts(
        **{
            key: args[key]
            for key in (
                "state",
                "inputs",
                "trusted_state",
                "anchors",
                "contract",
                "link",
                "link_pin",
            )
        }
    )[1]["body"]
    assert native["candidate_minus_baseline"] == baseline["candidate_minus_baseline"]
    assert native["arms"]["candidate"]["events"][1]["read_net_quote"] == "-99"
    with pytest.raises(ValueError, match="REPLAY"):
        effect.measure(**args)


def test_failed_capture_cannot_be_substituted_by_a_second_choice(monkeypatch, proof):
    run, args, tape = setup(monkeypatch, proof, net=".5")
    first = freeze(args, tape["events"][:2])
    second = deepcopy(tape["events"][1])
    second.update(
        decision="second",
        at=447,
        known=446,
        book_time=446,
        mark_time=446,
        expires=447,
        target="1",
        source=digest("second"),
    )
    second["forecast"].update(
        frozen_at=446,
        expected_net_quote="-0.1",
        packet=prior.study.lock.owner.digest(
            dict(
                session=tape["session"],
                instrument="TEST",
                currency="USD",
                decision="second",
                observed=446,
                funding_deadline=525,
            )
        ),
    )
    for key, guard in second["guards"].items():
        guard.update(
            position="-1",
            target="1" if key == "baseline" else "0",
            decision="second",
            known=446,
            expires=447,
        )
    tape["events"].insert(3, second)
    run.clock[0] = 446
    last = freeze(args, tape["events"][:4])
    with pytest.raises(ValueError, match="UNFROZEN"):
        effect.measure(**deliver(run, args, tape, {"second": last}))
    b = effect.measure(**deliver(run, args, tape, {"EXIT": first, "second": last}))[1]["body"]
    assert b["observations"] == 1 and b["execution_coverage"] == dict(
        reached=2, filled=2, changed=True
    )
    assert b["primary"]["decision"] == "second" and b["primary"]["status"] == "NO_END_BOOK"
