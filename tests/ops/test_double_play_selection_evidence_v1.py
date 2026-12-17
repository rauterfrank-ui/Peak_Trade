"""Offline selection and Shadow evidence checks."""

import pytest
from src.experiments import double_play_selection_evidence_v1 as audit
from scripts.ops import scheduled_shadow_forecast_v1 as fw
from tests.ops.test_scheduled_shadow_original_v1 import _case


def test_capacity():
    spec = ["SWAP", "linear", "live", "10", "XYZ", "0.01", "0.5", "1", "USD", "", "", "1"]

    def size(quotes, sizes):
        return audit.capacity(spec, ["", "", "XYZ", "USD", "USD"], "1.2", "25", quotes, sizes)

    assert size(["1", "1.21"], ["2", "2"])["quantity"] == "2.0"
    assert size(["1", "1.21"], ["2", "2"])["indicative"]
    assert not size(["1", "1.26"], ["2", "2"])["indicative"]
    assert not size(["1", "1.21"], ["1", "2"])["indicative"]
    assert size(["", "1.2"], ["", "2"])["sides"]["sell"] is None
    spec[8] = "EUR"
    with pytest.raises(ValueError, match="CONTRACT"):
        size(["1", "2"], ["2", "2"])


@pytest.mark.parametrize(
    "fault",
    [
        dict(known=11),
        dict(expires=9),
        dict(observed=11),
        dict(admitted=None),
        dict(instrument="D"),
        dict(budget_usdc="26"),
        None,
    ],
)
def test_full_cohort(fault):
    cards = {
        n: dict(
            instrument=n,
            known=9,
            observed=8,
            expires=10,
            budget_usdc="25",
            admitted=n != "A",
            quantity="1",
        )
        for n in "ABCD"
    }

    def run():
        return audit.selection(list("ABCD"), cards, at=10, budget="25", original="A")["body"]

    assert run()["comparison"] == "B" and run()["changed"]
    if fault:
        cards["C"].update(fault)
    else:
        del cards["C"]
    assert run()["comparison"] is None and run()["missing"] == ["C"]


@pytest.mark.parametrize(
    "members,at,change,reason",
    [
        ("AB", 9, {}, "INCUMBENT_RETURNED"),
        ("C", 9, {}, "REPLACEMENT_GONE"),
        ("B", 11, {}, "STALE_OR_FUTURE"),
        ("B", 9, dict(instrument="B"), "MISSING_CURRENT_RECONCILIATION"),
        ("B", 9, dict(observed=7), "MISSING_CURRENT_RECONCILIATION"),
        ("B", 9, dict(venue_flat=False), "OPEN_POSITION_CUSTODY_RETAINED"),
        ("B", 9, dict(reconciled=False), "NOT_RECONCILED"),
        ("B", 9, dict(pending_external_custody=True), "PENDING_CUSTODY_CONFLICT"),
        ("B", 9, dict(pending_pre_external_custody=True), "PENDING_CUSTODY_CONFLICT"),
        ("B", 9, dict(lane_health_allows_replacement=False), "COMMIT_VETO"),
        ("B", 9, {}, "REVIEW_ONLY"),
    ],
)
def test_rotation(members, at, change, reason):
    p = dict(
        instrument="A",
        observed=9,
        expires=10,
        venue_flat=True,
        reconciled=True,
        pending_external_custody=False,
        pending_pre_external_custody=False,
        lane_health_allows_replacement=True,
    )
    assert (
        audit.rotation("A", "B", list(members), at=at, observed=8, expires=10, position=p | change)
        == reason
    )


def test_ols_used_and_parent_same_feature(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    base = root / "market-research-v1"
    jobs = []
    for day in range(1, 8):
        args = _case(root, monkeypatch, day)
        report = fw._settle(*args)
        session = args[1].session(1)
        link = fw.read_v1(base / "sessions" / session / "link.json")
        jobs.append(dict(store_root=base / "evidence", job_key=link["job"]))
        if day < 6:
            assert report["initial_model"] is None
        if day == 6:
            parent = fw.ols.read_market_ols_model_v1(
                model_store_root=base / "models", model_ref=report["initial_model"]
            )
            assert (
                parent["validation"]["training_rows"] == 4
                and parent["validation"]["validation_rows"] == 2
            )
    assert report["model"] == parent["model_ref"]
    plan = parent["request"]
    child = fw.ols.train_market_ols_model_v1(
        model_store_root=base / "models",
        evidence_jobs=jobs,
        features=[fw.ols.MarketOlsFeatureV1(**v) for v in plan["features"]],
        policy=fw.ols.MarketOlsPolicyV1(**plan["policy"]),
        trained_as_of=report["evaluated"],
        available_at=report["evaluated"],
        parent_model_ref=parent["model_ref"],
    )
    fw._register(base, child)
    args = _case(root, monkeypatch, 8, 4)
    result = fw._settle(*args)
    session = args[1].session(4)
    link = fw.read_v1(base / "sessions" / session / "link.json")
    locator = dict(store_root=base / "evidence", job_key=link["job"])
    replay = audit.model_pair(base, locator, session)
    versions = replay["versions"]
    assert versions["parent"]["features"] == versions["child"]["features"] == {"mark": 108}
    assert versions["parent"]["coefficients"] != versions["child"]["coefficients"]
    assert replay["used"] == result["forecast"] == versions["child"]["prediction"]
    assert replay["absolute_errors"]["used"] == result["absolute_error"]
    for k in ("zero", "persistence"):
        assert (
            replay["absolute_errors"][k] - result["absolute_error"]
            == result["improvement_over_" + k]
        )
    with pytest.raises(ValueError):
        audit.model_pair(base, jobs[-1], args[1].session(4))
    with pytest.raises(ValueError):
        fw.cycle._market_roles(base, [locator], 1, register=False)


@pytest.mark.parametrize("kind", ["selection", "rotation"])
def test_separate_pricing(kind):
    cards = {
        n: dict(
            instrument=n,
            known=9,
            observed=8,
            expires=10,
            budget_usdc="25",
            admitted=True,
            quantity="1",
        )
        for n in "ABC"
    }
    screen = audit.selection(list("ABC"), cards, at=10, budget="25", original="C")
    anchor = screen["sha256"]
    p = dict(
        instrument="C",
        observed=10,
        expires=10,
        venue_flat=True,
        reconciled=True,
        pending_external_custody=False,
        pending_pre_external_custody=False,
        lane_health_allows_replacement=True,
    )
    custody = dict(members=["A", "B"], observed=10, expires=10, position=p)
    original = dict(
        screen=anchor,
        at=10,
        end=11,
        instrument="C",
        kind=kind,
        quantity="1",
        budget_usdc="25",
        closed=True,
        policy="same",
        ledger="C1",
        gross_usdc="3",
        fees_usdc="1",
        funding_paid_usdc="-1",
        slippage_usdc="1",
        transition_usdc="0",
        net_usdc="2",
    )
    other = original | dict(
        instrument="A",
        ledger="A1",
        gross_usdc="4",
        transition_usdc="1" if kind == "rotation" else "0",
        net_usdc="2" if kind == "rotation" else "3",
    )

    def run(**change):
        return audit.followup(
            screen,
            anchor,
            kind=kind,
            original=original,
            alternative=other | change,
            custody=custody,
        )

    assert run()["body"]["delta_usdc"] == ("0" if kind == "rotation" else "1")
    for change in (
        dict(end=12),
        dict(closed=False),
        dict(net_usdc="5"),
        dict(ledger="C1"),
        dict(quantity="2"),
        dict(budget_usdc="24"),
    ):
        with pytest.raises(ValueError):
            run(**change)
    if kind == "rotation":
        p["reconciled"] = False
        with pytest.raises(ValueError, match="UNRECONCILED"):
            run()
    screen["body"]["comparison"] = "B"
    with pytest.raises(ValueError, match="SEAL"):
        run()


@pytest.mark.parametrize("remaining,expected", [(89, []), (90, []), (91, [45])])
def test_preparation_reserve(monkeypatch, remaining, expected):
    from types import SimpleNamespace
    from pathlib import Path
    from scripts.ops.scheduled_test_slots_v1 import host

    calls = []

    def stub(*args, **kwargs):
        calls.append(kwargs["timeout"])
        raise TimeoutError()

    journal = SimpleNamespace(
        root=Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    )
    monkeypatch.setattr(
        host,
        "read_ranked_run_slot_v1",
        lambda cfg: SimpleNamespace(require_current_v1=lambda t: None),
    )
    monkeypatch.setattr(host, "time", SimpleNamespace(time=lambda: 100))
    monkeypatch.setattr(host.subprocess, "run", stub)
    assert (
        host._forecast(journal, SimpleNamespace(id=1), 1, 100 + remaining, {})["status"]
        == "UNAVAILABLE"
    )
    assert calls == expected
