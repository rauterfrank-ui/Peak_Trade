"""Step 10 covers the comparison contract, never a permission or an economic verdict."""

import gzip
import json
from copy import deepcopy
from decimal import Decimal as D
from hashlib import sha256

import pytest

from scripts.ops import prepare_double_play_reopening_v1 as cli
from src.evaluation.golden_vectors.evaluators.optimization_universe_v1 import (
    OptimizationUniverseEvaluatorV1,
)
from src.experiments import double_play_reopening_v1 as dp
from tests.evaluation.golden_vectors.evaluator_fixtures_v1 import opt_context
from tests.ops.test_slot_signal_horizon_v1 import _session


def inputs(reviews=(None, True, False, None)):
    points, session = _session(len(reviews))
    turns, checks = [], {}
    for p, l, retry in zip(points[::2], session["links"], reviews, strict=True):
        mark = "a" if retry is None else "b"
        review = (
            None
            if retry is None
            else dict(
                mark_sha256=mark,
                event=p.observed - 1,
                confirmed=retry,
                counter_move=10 if retry else 9,
                distance=10,
            )
        )
        checks[p.decision] = dict(
            scope="scope",
            seal="id",
            trigger_mark="a",
            execution_mark=mark,
            book="book",
            review=review,
        )
        total = p.book.execution_v1("BUY" if p.target > 0 else "SELL", D(2))[1]
        l.update(
            plan="plan",
            execution_book="book",
            later_veto=None if retry is None else not retry,
            fee_close=str(total * p.fee / 2),
            fee_open=str(total * p.fee / 2),
        )
        turns.append(
            dict(
                decision=p.decision,
                before=l["episode"],
                after=l["successor"],
                plan="plan",
                fill=dict(fill_id=l["fill"], notional=str(total), fee=str(total * p.fee)),
                scope="scope",
                seal="id",
                exit=["strategy_invalidation_exit", "l10_scope_switch_exit:id"],
                additional_economic_approval="UNPROVEN",
                current=l["old"],
                target=l["new"],
                distance=str(p.distance),
                counter=str(p.counter),
                trigger_time=l["event"],
                confirmation=dict(confirmed_ns=l["confirmed_ns"]),
                fee_rate=str(p.fee),
                unit=str(p.unit),
                attempts=[dict(inputs=dict(mark=mark), review=deepcopy(review))],
            )
        )
    return session, "UP", points, turns, checks


def test_common_prefix_and_native_gvef_reader():
    args = inputs()
    original = deepcopy(args)
    s = dp.screen(*args)
    assert args == original
    rows = s["cases"]
    assert [r["status"] for r in rows] == [
        "COMMON_EXIT",
        "COMMON_EXIT",
        "EXIT_VETO",
        "PRIOR_VETO_REQUIRES_NEW_PATH",
    ]
    assert rows[-1]["divergence"] == rows[2]["decision"]
    assert rows[2]["packet"] is rows[-1]["packet"] is None
    prepared = dp.prepare_assignment([s], "archive")
    body = prepared["body"]
    req = body["request"]
    assert req["packets"] == [dp.digest(r["packet"]) for r in rows[:2]]
    assert req["parent_hypothesis"] == dp.digest(body["hypothesis"])
    assert body["authority"] == "NONE" and req["productive_apply_authorized"] is False
    assert body["gvef"]["economic_verdict"] == "UNASSESSED"
    actual = dp.read_assignment(
        json.loads(json.dumps(prepared)),
        verified_sessions=[dp.screen(*args)],
        archive_sha256="archive",
    )
    evaluator = OptimizationUniverseEvaluatorV1()
    ctx = opt_context().model_copy(update={"replay_trace": actual})
    assert evaluator.evaluator_id == body["gvef"]["evaluator"]
    assert evaluator.evaluate_baseline(context=ctx, replay=actual).verdict.value == "PASS"
    candidate = evaluator.evaluate_candidate(context=ctx, replay=actual)
    assert candidate.verdict.value == "PASS"
    assert candidate.semantic_digest_deltas["optimization_delta"]["parameter_changes"] == [
        dict(key="immediate_reopen", before="ALWAYS", after="ONLY_POSITIVE_EXPECTED_NET")
    ]


@pytest.mark.parametrize(
    "target",
    [
        "fee",
        "exit",
        "identity",
        "later",
        "review",
        "time",
        "seal",
        "target",
        "amount",
        "book",
        "duplicate",
    ],
)
def test_broken_chain(target):
    args = inputs()
    s, _, points, turns, checks = args
    t = turns[1]
    l = s["links"][1]
    p = points[2]
    if target == "fee":
        l["fee_open"] = "0"
    if target == "exit":
        t["exit"] = ["hold"]
    if target == "identity":
        t["decision"] = points[0].decision
    if target == "later":
        l["later_veto"] = True
    if target == "review":
        checks[p.decision]["review"]["event"] = p.stamp
    if target == "time":
        l["booking"] = p.observed
    if target == "seal":
        t["seal"] = "foreign"
    if target == "target":
        t["target"] = "5"
    if target == "amount":
        t["fill"].update(notional="0", fee="0")
        l.update(fee_open="0", fee_close="0")
    if target == "book":
        l["execution_book"] = "other"
    if target == "duplicate":
        turns.append(t)
    with pytest.raises(ValueError):
        dp.screen(*args)


def test_no_eligible_case_and_no_restart():
    s = dp.screen(*inputs((False, True)))
    rec = dp.prepare_assignment([s], "a")
    assert rec["body"]["request"] is None and rec["body"]["gvef"] is None
    with pytest.raises(ValueError, match="NO_ELIGIBLE"):
        dp.read_assignment(rec, verified_sessions=[s], archive_sha256="a")
    s["cases"][1]["status"] = "COMMON_EXIT"
    with pytest.raises(ValueError, match="CONTINUATION"):
        dp.prepare_assignment([s], "a")


@pytest.mark.parametrize("change", ["clock", "extra_axis", "veto", "apply", "receipt"])
def test_rehashed_assignment_cannot_change_comparison(change):
    s = dp.screen(*inputs())
    rec = deepcopy(dp.prepare_assignment([s], "original"))
    b = rec["body"]
    if change == "clock":
        b["hypothesis"]["decision_clock"] = "L10_TRIGGER"
    if change == "extra_axis":
        b["request"]["candidate"]["ma_window"] = 5
    if change == "veto":
        b["sessions"][0]["cases"][2]["status"] = "COMMON_EXIT"
    if change == "apply":
        b["productive_apply_authorized"] = True
    if change == "receipt":
        b["gvef"]["economic_verdict"] = "PASS"
    rec["sha256"] = dp.digest(b)
    with pytest.raises(ValueError, match="ASSIGNMENT_CHANGED"):
        dp.read_assignment(rec, verified_sessions=[s], archive_sha256="original")


def test_later_information_does_not_change_pretrade_packet():
    args = inputs()
    packet = dp.screen(*args)["cases"][0]["packet"]
    args[0]["links"][0]["old_net"] = "99999"
    assert dp.screen(*args)["cases"][0]["packet"] == packet
    assert (
        not {"fill", "old_net", "confirmed_ns", "research", "booking", "later_veto", "source"}
        & packet.keys()
    )
    assert packet["turn_cash"] != packet["close_cash"]


def test_archive_tamper_and_missing_parent(tmp_path):
    p = tmp_path / "archive.gz"
    raw = gzip.compress(
        json.dumps({"schema": "schritt09.paper.1", "sources": ["wrong", "x", "y"]}).encode()
    )
    p.write_bytes(raw)
    with pytest.raises(ValueError, match="ARCHIVE_DIGEST"):
        cli.prepare(p, p, p, sha256(raw).hexdigest())


def test_pre_fill_clock_and_no_fixed_threshold():
    cases = dp.screen(*inputs())["cases"]
    packet = cases[0]["packet"]
    for row in cases[2:]:
        with pytest.raises(ValueError, match="EXCLUDED_CASE"):
            dp.compare_choice(row, forecast=None)

    def read(forecast):
        return dp.compare_choice(cases[0], forecast=forecast)

    assert read(None)["candidate"] is None
    f = dict(
        packet=dp.digest(packet),
        currency="USDT",
        training_known_at=9,
        frozen_at=10.2,
        expected_net_quote="0",
    )
    assert read(f)["candidate"] == "CLOSE"
    assert read(dict(f, expected_net_quote="-0.1"))["candidate"] == "CLOSE"
    assert read(dict(f, expected_net_quote="0.00000001"))["candidate"] == "TURN"
    for patch in (
        dict(frozen_at=10.5),
        dict(frozen_at=10),
        dict(training_known_at=10.1),
        dict(currency="USD"),
        dict(packet="foreign"),
        dict(expected_net_quote="NaN"),
        dict(expected_net_quote=True),
        dict(training_known_at=float("-inf")),
    ):
        with pytest.raises(ValueError):
            read(dict(f, **patch))
