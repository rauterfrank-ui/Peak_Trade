"""Step 16. Synthetic counterexamples, no receiver or store access."""

from copy import deepcopy
from decimal import Decimal as D
import gzip
import json
from types import SimpleNamespace

import pytest

from scripts.ops import prepare_double_play_robustness_v1 as cli
from src.experiments import double_play_robustness_v1 as r
from tests.experiments import test_canonical_robustness_suite_v1 as fixtures


def signed(row):
    row.pop("digest", None)
    row["digest"] = r.digest(row)
    return row


def window(day, scores=(1.0, 2.0)):
    date = f"2026-01-{day:02d}T"
    grid = {}
    for i, score in enumerate(scores):
        params = dict(window=i + 2)
        grid[r.digest(params)] = dict(
            parameters=params,
            sharpe=score,
            max_drawdown=-0.1,
            total_return=score / 10,
            observations=24,
            start=date + "01:00Z",
            end=date + "02:00Z",
            experiment_id=str(i),
        )
    return signed(
        dict(
            case=str(day),
            scope="test",
            start=date + "00:00Z",
            completed=date + "03:00Z",
            grid=grid,
            order=list(grid),
        )
    )


def test_later_scores_do_not_choose_the_winner_and_selection_is_repeated():
    rows = [window(1), window(2, (4.0, -1.0)), window(3)]
    result = r.walk_forward(rows)
    first, second = result["body"]["windows"]
    assert first["frozen"]["selected"] == rows[0]["order"][1]
    assert first["chosen"]["total_return"] < first["fixed"]["total_return"]
    assert second["frozen"]["selected"] == rows[1]["order"][0]
    assert second["frozen"]["training"] == rows[1]["digest"]
    assert r.walk_forward([rows[0], window(2)])["body"]["windows"][0]["frozen"] == first["frozen"]
    r.check_walk(result, rows)


def test_grid_tie_is_first_registered():
    row = window(1, (2.0, 2.0))
    assert r.select_grid(row)["selected"] == row["order"][0]


@pytest.mark.parametrize("hour", ["00", "01"])
def test_completion_at_or_after_start_cannot_train(hour):
    earlier = window(1)
    earlier["completed"] = f"2026-01-02T{hour}:00Z"
    result = r.walk_forward([signed(earlier), window(2)])["body"]
    assert result["windows"] == []
    assert result["trace"][-1]["reason"] == "NO_STRICTLY_PRIOR_COMPLETED_GRID"


@pytest.mark.parametrize("mutation", ["drop", "change", "duplicate"])
def test_rehashed_proof_cannot_change_selection_or_omit_a_test(mutation):
    rows = [window(1), window(2), window(3)]
    proof = r.walk_forward(rows)
    windows = proof["body"]["windows"]
    if mutation == "drop":
        windows.pop()
    elif mutation == "change":
        windows[0]["frozen"]["selected"] = windows[0]["frozen"]["fixed"]
    else:
        windows.append(windows[-1])
    proof["sha256"] = r.digest(proof["body"])
    with pytest.raises(ValueError, match="WALK_READBACK"):
        r.check_walk(proof, rows)


def test_overlapping_test_windows_are_not_independent():
    rows = [window(1), window(2), window(2, (3.0, 1.0))]
    with pytest.raises(ValueError, match="OVERLAP"):
        r.walk_forward(rows)


@pytest.mark.parametrize("change", ["order", "scope", "digest", "clock"])
def test_corrupt_source_or_mixed_scope(change):
    row = window(2)
    if change == "clock":
        row["completed"] = row["start"]
    elif change == "order":
        row["order"].reverse()
    else:
        row[change] = "different"
    with pytest.raises(ValueError, match="HISTORY|WINDOW_CLOCK"):
        r.walk_forward([window(1), row if change == "digest" else signed(row)])


BOOK = r.PaperBookV1(bids=((D(99), D(1)), (D(98), D(2))), asks=((D(101), D(1)), (D(102), D(1))))


def fill(side):
    amount = D(203 if side == "BUY" else 197)
    return dict(
        side=side,
        quantity="2",
        fee=str(amount / 1000),
        notional=str(amount),
        mark_price="100",
        fill_id="first",
        event_time_unix=8,
    )


def quote(side, later=None):
    return r.execution(fill(side), BOOK, later, D(1), D(1), D(".001"), D(100))


@pytest.mark.parametrize("side,spread", [("BUY", "-2.002"), ("SELL", "-1.998")])
def test_one_tick_book_depth_and_fee_are_separate(side, spread):
    x = quote(side)
    assert D(x["fee_delta"]) == -D(fill(side)["fee"])
    assert D(x["slippage_delta"]) == -2
    assert D(x["spread_delta"]) == D(spread)
    assert D(x["spread_bps"]) == 200 and D(x["widened_bps"]) == 400
    assert x["latency"] is None
    assert (x["liquidity_delta"] is None) == (side == "BUY")
    assert x["reverse_depth"] == (side == "BUY")


def test_late_quote_never_falls_back_to_the_earlier_fill():
    point = SimpleNamespace(book_time=8, observed=9, deadline=10, book=BOOK, source="next")
    with pytest.raises(ValueError, match="LATENCY"):
        quote("SELL", point)
    point.book_time = 9
    assert D(quote("SELL", point)["latency"]["delta"]) == 0
    point.observed = 10
    assert quote("SELL", point)["latency"]["delta"] is None


def test_bad_fill_and_malformed_books():
    assert set(r.invalid_books(BOOK, D(1), D(1))) == {"gap", "locked", "off_grid"}
    with pytest.raises(ValueError, match="EXECUTION"):
        r.execution(fill("BUY"), BOOK, None, D(1), D(1), D(".002"), D(100))


def test_drawdown_includes_open_and_compounds():
    values = r.returns(D(100), [D(90), D(99), D(81)])
    assert r.metrics(values)["max_dd"] == pytest.approx(0.19)
    with pytest.raises(ValueError, match="EQUITY"):
        r.returns(D(0), [D(1)])


def paired(incomplete=False, other=None):
    ctx = dict(start=1, end=1000, arms={})
    session = dict(
        paths={},
        binding=dict(native="TEST-USD-SWAP"),
        comparison=dict(status="UNPAIRED" if incomplete else "DIAGNOSTIC_ONLY"),
        controls=dict(random_vs_candidate=dict(status="UNMATCHED")),
    )
    arms = {}
    for role in ("baseline", "candidate"):
        ctx["arms"][role] = r.digest(role)
        path = session["paths"][role] = dict(role=role)
        details = dict(status="VETO_PENDING" if incomplete and role == "baseline" else "COMPLETE")
        obs = dict(
            path=r.digest(path),
            measurement=r.digest(details),
            role=role,
            protocol="same",
            returns=list(fixtures._RETURNS),
            split_metrics={},
        )
        changes = {other: fixtures._digest("changed")} if role == "candidate" and other else {}
        identity = fixtures._identity(strategy_params=path, **changes)
        request = fixtures._request(identity, observations=obs, candidate_ref=ctx["arms"][role])
        evidence = r.sl04.canonical_record_payload(
            r.sl04.build_canonical_robustness_evidence_v1(request)
        )
        arms[role] = dict(
            details=details,
            observations=obs,
            sl04=evidence,
            checks=r.checks(evidence["test_results"]),
        )
    return arms, ctx, session, request.created_at


@pytest.mark.parametrize("incomplete", [False, True])
def test_both_arms_before_comparison_no_ranking_even_if_formally_compatible(incomplete):
    args = paired(incomplete)
    for arm in args[0].values():
        assert len(arm["checks"]) == 20 and arm["checks"][0]["assessment"] == "OPEN"
        assert len(arm["sl04"]["test_results"]) == 27
    result = r.compare(*args)
    assert (result["sl05"]["overall_comparability"] == "COMPARABLE") == (not incomplete)
    assert ("INCOMPLETE_PATH" in result["reasons"]) == incomplete
    assert result["ranking"] is None and not result["productive_apply_authorized"]
    assert result["decision"] == "COMPARISON_REJECTED"


@pytest.mark.parametrize("field", list(r.sl05.IDENTITY_DIMENSION_FIELDS.values()))
def test_single_contract_difference_blocks_comparison(field):
    result = r.compare(*paired(other=field))
    assert "INCOMPATIBLE" in result["reasons"] and result["ranking"] is None


@pytest.mark.parametrize("change", ["swap", "metrics", "check", "path", "measurement"])
def test_unbound_results_do_not_reach_comparison(change):
    arms, ctx, session, when = paired()
    target = arms["candidate"]
    if change == "swap":
        arms["candidate"] = deepcopy(arms["baseline"])
    elif change == "check":
        target["checks"].pop()
    elif change == "path":
        session["paths"]["candidate"]["role"] = "other"
    elif change == "measurement":
        target["details"]["status"] = "other"
    else:
        target["observations"]["returns"][0] = 100.0
    with pytest.raises(ValueError, match="BOUND_ARM"):
        r.compare(arms, ctx, session, when)


def test_parent_cannot_authorize_or_reseal_itself(tmp_path):
    p = tmp_path / "proof.gz"
    body = dict(authority="NONE", productive_apply_authorized=False)
    anchor = r.digest(body)

    def write():
        p.write_bytes(gzip.compress(json.dumps(dict(body=body, sha256=r.digest(body))).encode()))

    write()
    assert cli.pinned(p, anchor) == body
    body["edited"] = True
    write()
    with pytest.raises(ValueError, match="INPUT"):
        cli.pinned(p, anchor)
    body["productive_apply_authorized"] = True
    write()
    with pytest.raises(ValueError, match="INPUT"):
        cli.pinned(p, r.digest(body))


def test_unmatched_clocks_do_not_create_zero_returns():
    result = r.horizon_contrast(
        {str(h): dict(rows=[dict(score=None, decision=str(h))]) for h in (30, 60, 180)}
    )
    assert result["decisions"] == []
    assert all(v["delta"] is None for v in result["means"].values())
