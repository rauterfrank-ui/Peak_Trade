"""I09. Offline causal order, forecast consumption, measurement and lineage."""

from copy import deepcopy
from decimal import Decimal as D, localcontext
import json

import pytest

from scripts.ops import prepare_double_play_forecast_loop_v1 as archive
from src.experiments import double_play_forecast_loop_v1 as x
from tests.ops.test_double_play_forecast_v1 import point


def sample(t, net, **kwargs):
    case, source, targets = point(t, net, **kwargs)
    p = case["packet"]
    p.update(review=None, execution_mark="a", trigger_mark="a", turn_cash="-200", close_cash="-100")
    return p, source, targets[1]


def run(*items):
    return x.replay(*zip(*items, strict=True), 60)


@pytest.mark.parametrize("net", [10, -10, 0])
def test_one_more_observation_is_read_before_later_outcome(net):
    trace = run(sample(10, 4), sample(100, -8), sample(200, net, size=2))
    rows = trace["rows"]
    item = rows["200"]
    snap = item["freeze"]["body"]
    assert item["without_last"]["action"] == "TURN" and D(item["without_last"]["estimate"]) == 8
    assert item["read"]["action"] == "CLOSE" and D(item["read"]["estimate"]) == -4
    assert list(map(D, item["read"]["sensitivity"])) == [-16, 8]
    assert snap["omitted"]["version"] == rows["100"]["update"]["before"]
    assert snap["included"]["version"] == rows["100"]["update"]["after"]
    assert item["change"]["choice_changed"] and D(item["change"]["net_effect"]) == -net
    assert D(item["change"]["error_reduction"]) == abs(8 - net) - abs(-4 - net)
    assert D(item["brier_reduction"]) == (1 - int(net > 0)) ** 2 - D("0.25")
    assert trace["uses"]["100"] == dict(first_read="200", latest_for=["200"])
    assert trace["uses"]["200"] == dict(first_read=None, latest_for=[])
    a = x.reconcile(json.loads(json.dumps(trace)), item)
    assert a["after"]["parents"] == ["10", "100", "200"] and a["before"]["parents"] == ["10", "100"]
    assert a["score"]["chosen_net"] == "0"
    assert trace["versions"][item["update"]["after"]]["body"]["scored_before_update"] == a["score"]
    assert trace["summary"]["choice_changed"] == ["200"]


def test_freeze_is_invariant_to_current_and_future_results_and_cutoff():
    left = run(sample(10, 1), sample(100, 0), sample(200, 3))
    right = run(sample(10, 1), sample(100, -9), sample(200, 2))
    item = left["rows"]["100"]
    assert item["freeze"] == right["rows"]["100"]["freeze"]
    assert left["rows"]["200"]["freeze"] != right["rows"]["200"]["freeze"]
    assert item["without_last"]["status"] == "NO_HISTORY"
    assert item["change"]["choice_changed"] is None
    assert left["rows"]["10"]["read"]["action"] is None
    assert left["rows"]["10"]["reads"]["included"]["scores"] == {}
    assert "fill" not in item["freeze"]["body"] and "target" not in item["freeze"]["body"]
    case = dict(packet=sample(100, 0)[0], status="COMMON_EXIT", divergence=None, fill_cutoff=102)
    assert (
        x._consume(case, item["freeze"], item["anchor"])["included"]["choices"]
        == item["reads"]["included"]["choices"]
    )
    forged = deepcopy(item["freeze"]["body"])
    forged["latest"] = "other"
    with pytest.raises(ValueError, match="SEAL"):
        x._consume(case, x.sealed(forged), item["anchor"])
    with pytest.raises(ValueError, match="IDENTITY"):
        x._consume(dict(case, packet=sample(105, 0)[0]), item["freeze"], item["anchor"])


def test_receipt_not_origin_orders_updates_and_equal_is_not_prior():
    trace = run(sample(10, -6, known=200), sample(100, 2), sample(200, 1), sample(210, 5))
    at = trace["rows"]["200"]
    assert at["read"]["action"] == "TURN" and at["read"]["n"] == 1
    assert at["freeze"]["body"]["latest"] == "100"
    later = trace["rows"]["210"]
    assert later["read"]["action"] == "CLOSE" and later["change"]["parent"] == "10"
    assert later["without_last"]["estimate"] == at["read"]["estimate"]
    assert x.reconcile(trace, trace["rows"]["10"])["at_settlement"]["parents"] == ["100"]
    assert x.reconcile(trace, at)["at_settlement"]["parents"] == ["100", "10"]
    assert trace["summary"]["nonoverlapping"]["decisions"] == ["210"]


def test_side_and_delayed_windows_are_separate():
    result = run(sample(10, 1), sample(100, -3, size=-1), sample(200, -1), sample(300, 0, size=-1))
    assert result["rows"]["200"]["read"]["action"] == "TURN"
    assert result["rows"]["300"]["read"]["action"] == "CLOSE"
    assert result["summary"]["paired"] == 0


def test_zero_is_an_observation_and_same_choice_is_not_success():
    trace = run(sample(10, 2), sample(100, -2), sample(200, 0), sample(300, 9))
    item = trace["rows"]["300"]
    assert item["read"]["n"] == 3 and item["read"]["action"] == "CLOSE"
    assert not item["change"]["estimate_changed"] and not item["change"]["choice_changed"]
    assert D(item["brier_reduction"]) < 0 and D(item["change"]["net_effect"]) == 0
    assert item["reads"]["included"]["scores"]["base"]["missed_gain"] == "9"
    assert trace["summary"]["absolute_error"]["equal"] == 1


@pytest.mark.parametrize("status", ["LATE", "END", "DEPTH", "FUNDING_UNRESOLVED", "BLOCKED"])
def test_censored_window_keeps_prediction_but_never_updates(status):
    result = run(sample(10, 4), sample(100, -6), sample(200, 0, status=status), sample(300, 2))
    item = result["rows"]["200"]
    assert item["change"]["choice_changed"] and item["update"] is None
    assert (
        item["brier_reduction"]
        is item["change"]["net_effect"]
        is item["change"]["error_reduction"]
        is None
    )
    assert result["rows"]["300"]["read"]["n"] == 2
    assert result["uses"]["100"]["latest_for"] == ["200", "300"]
    assert result["summary"]["paired_scored"] == 1


@pytest.mark.parametrize(
    "field",
    [
        "session",
        "currency",
        "instrument",
        "unit",
        "fee_rate",
        "trigger_cm",
        "book",
        "target",
        "observed",
        "future_label",
        "role",
        "trainable",
        "known_at",
        "spread_bps_extra",
    ],
)
def test_cross_scope_and_future_fields_rejected(field):
    b = sample(100, 2)
    b[0][field] = "other"
    with pytest.raises(ValueError):
        run(sample(10, 1), b)


@pytest.mark.parametrize(
    "field,value",
    [
        ("decision", "100"),
        ("observed", False),
        ("fill", 9),
        ("horizon_seconds", 30),
        ("known_at", True),
        ("known_at", 70),
        ("known_at", 999),
        ("known_at", float("inf")),
        ("turn_minus_exit", "0"),
        ("side", "SHORT"),
        ("nominal", "10"),
        ("end", "other"),
    ],
)
def test_wrong_observation_cannot_change_state(field, value):
    a = sample(10, 1)
    a[2][field] = value
    with pytest.raises(ValueError):
        run(a, sample(100, 2))


def test_duplicate_decision_cutoff_ties_and_tampered_sources():
    a = sample(10, 1)
    b = sample(100, 2)
    with pytest.raises(ValueError, match="ORDER"):
        run(b, a)
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        run(sample(10, 1, known=162), b)
    with pytest.raises(ValueError, match="DUPLICATE"):
        for part in b:
            part["decision"] = "10"
        run(a, b)
    a[1]["windows"]["60"]["flows"]["S"] = "5"
    with pytest.raises(ValueError, match="MEASUREMENT"):
        run(a)


def test_precision_is_isolated_and_altered_checkpoint_rejected():
    events = [sample(10, 1), sample(100, 2), sample(200, 1), sample(300, 4)]
    trace = run(*events)
    with localcontext() as context:
        context.prec = 4
        assert run(*events) == trace
    key = trace["rows"]["200"]["update"]["after"]
    trace["versions"][key]["body"]["samples"][0]["net_fraction"] = "1"
    with pytest.raises(ValueError, match="SEAL"):
        x.reconcile(trace, trace["rows"]["300"])


@pytest.mark.parametrize(
    "mutate", ["parent", "decision", "source", "reached", "score", "paper", "action", "forecast"]
)
def test_account_path_and_i08_evidence_are_mandatory(mutate):
    result = run(sample(10, 4), sample(100, -6), sample(200, -1))
    row = result["rows"]["200"]
    a = x.reconcile(result, row)
    source = dict(parent="p", decision="200", cohort="COMMON_EXIT")
    case = dict(
        decision="200", historical=dict(parent="p"), reached=False, actions=dict(candidate="PAUSED")
    )
    paper = dict(
        path_reached=False,
        observed="-1",
        expected=a["read"]["estimate"],
        choice="CLOSE",
        status="ISOLATED_WINDOW_ONLY",
        window_digest="w",
    )
    back = x.sealed(dict(original="p", decision="200", gvef_source=x.digest(case), A=a))
    gap = dict(
        decision="200",
        loop_feedback=back["sha256"],
        paper=deepcopy(paper),
        score=deepcopy(a["score"]),
    )
    path = dict(
        source=back["sha256"],
        original="p",
        decision="200",
        gvef_case=x.digest(case),
        reached=False,
        actions=deepcopy(case["actions"]),
        A=dict(
            previous=a["previous"],
            read=a["read"],
            measured="-1",
            observed=a["observed"],
            known=a["known"],
        ),
    )
    args = gap, case, back, path, source, paper, a
    assert a["previous"]["choice_changed"] and not archive._link(*args)["reached"]
    if mutate == "parent":
        source["parent"] = "q"
    elif mutate == "decision":
        gap["decision"] = "10"
    elif mutate == "source":
        path["source"] = "other"
    elif mutate == "reached":
        path["reached"] = True
    elif mutate == "score":
        gap["score"]["absolute_error"] = "0"
    elif mutate == "paper":
        gap["paper"]["observed"] = "0"
    elif mutate == "action":
        path["actions"]["candidate"] = "TURN"
    else:
        path["A"]["measured"] = "0"
    with pytest.raises(ValueError):
        archive._link(*args)


def test_wrong_archive_never_opens_a_new_session(tmp_path):
    import gzip

    with pytest.raises(ValueError):
        archive.prepare(tmp_path)
    assert not list(tmp_path.iterdir())
    wrong = x.sealed(dict(scope="HOLDOUT", training_allowed=True))
    (tmp_path / "Schritt-27-test.json").write_text(json.dumps(wrong))
    with pytest.raises(ValueError, match="SEAL"):
        archive.prepare(tmp_path)
    (tmp_path / "I08-Lernbelege-2026-12-17.json.gz").write_bytes(
        gzip.compress(json.dumps(wrong).encode())
    )
    with pytest.raises(ValueError, match="SEAL"):
        archive._intake(tmp_path)
