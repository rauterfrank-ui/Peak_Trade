"""Synthetic archives only. No sockets, account, submission, or learned-state capture."""

import json
import socket
from datetime import datetime, timezone

import pytest

from src.backtest import stunde_null_offline_v1 as bt
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest
from src.experiments.eth_okx_mark_service_v1 import URLS, INSTRUMENT, plan_for
from tests.ops.test_first_entry_mark_clock_v2 import CANDLE_OPEN


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*a, **kw):
        pytest.fail("offline only")

    for operation in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, operation, deny)


def _save(file, body):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(dict(body=body, sha256=digest(body))))


def _archive(
    root,
    sign=1,
    *,
    times=(0, 400, 800, 1200),
    lag=0,
    quote_age=0,
    index_age=0,
    final=None,
    future=False,
    wrong=False,
    schedule=False,
):
    """Same direction cases and distinct prices as the ETH Core fixture."""
    start = (CANDLE_OPEN + 62) * 1000

    def iso(t):
        return datetime.fromtimestamp(t / 1000, timezone.utc).isoformat()

    def history(n, marks):
        result = []
        for i in range(n):
            t = CANDLE_OPEN + (i + 1 - n) * 60
            price = 100 + i if marks else 0.11 * (1 + sign * (i - 99) * 0.002)
            result.append([str(t * 1000), *([str(price)] * 4), *([] if marks else ["5"] * 3), "1"])
        if future and marks:
            result[-1][0] = str(start)
        return list(reversed(result)) if marks else result

    ticker = dict(
        instId=INSTRUMENT, ts=str(start - quote_age), bidPx="0.1099", askPx="0.1101", vol24h="100"
    )
    index = dict(instId="ETH-USDT", ts=str(start - index_age), idxPx="0.11")
    data = dict(
        ticker=[ticker],
        index=[index],
        oi=[dict(instId=INSTRUMENT, oi="200")],
        funding=[dict(instId=INSTRUMENT, fundingRate="0.0001")],
        marks=history(61, True),
        candles=history(100, False),
    )
    context = {
        k: dict(url=URLS[k], received=iso(start), raw=json.dumps(dict(code="0", data=rows)))
        for k, rows in data.items()
    }
    plan = plan_for("eth-fixture", "f" * 40, len(times))
    if schedule:
        from src.experiments.eth_mark_second_forecast_v1 import RULE

        plan["forecast_rule"] = dict(RULE)
    attempt = "a" * 32
    rows = []
    for j, delta in enumerate(times):
        price = final if final is not None and j == len(times) - 1 else 0.11 + sign * j * 0.001
        m = dict(
            instId="OTHER" if wrong else INSTRUMENT,
            instType="SWAP",
            markPx=str(price),
            ts=str(start + delta),
        )
        msg = dict(arg=dict(channel="mark-price", instId=INSTRUMENT), data=[m])
        rows.append(
            dict(utc=iso(start + delta + lag), mono=str(1 + delta * 1000000), raw=json.dumps(msg))
        )
    info = dict(attempt=attempt, started=iso(start - 1), plan=digest(plan))
    capture = dict(**info, context=context, rows=rows)
    sub = root / "attempts" / attempt
    _save(root / "plan.json", plan)
    _save(root / "selected.json", dict(attempt=attempt))
    _save(sub / "start.json", info)
    _save(sub / "context.json", dict(attempt=attempt, digest=digest(context)))
    _save(sub / "capture.json", capture)
    pin = digest(capture)
    _save(
        root / "anchors" / (attempt + ".json"),
        dict(attempt=attempt, plan=digest(plan), capture=pin),
    )
    return pin


def _run(root, **kwargs):
    pin = _archive(root, **kwargs)
    report = bt.run_stunde_null_backtest_v1(root, capture_sha256=pin)
    b = report["body"]
    assert report["sha256"] == digest(b) and b["capture_sha256"] == pin
    assert b["runtime_authorization_effect"] == "NONE" and b["economic_evidence"] is False
    return b


@pytest.mark.parametrize("sign,side", [(1, "long"), (-1, "short")])
def test_original_entry_handoff_stops_before_fill(tmp_path, sign, side):
    b = _run(tmp_path, sign=sign)
    assert b["stop"] == "ENTRY_AWAITING_FILL_EVIDENCE" and b["not_replayed"] == 1
    a, m, z = b["decisions"]
    assert [a["outcome"], m["outcome"], z["outcome"]] == ["no_action", "observe", "enter_" + side]
    assert a["before"] == "neutral_observe" and a["previous_cursor"] is None
    assert a["cursor"] == m["previous_cursor"] and m["cursor"] == z["previous_cursor"]
    assert z["after"] == m["after"] == side + "_armed_neutral_start"
    assert z["composition"] == side + "_selected"
    assert z["intent_observed"] and z["sizing_observed"]
    assert z["submission_effect"] == "NONE" and z["quantity_unit"] == "CONTRACTS"
    assert float(z["simulated_quantity"]) > 0
    assert not list(tmp_path.rglob("*cursor*"))


@pytest.mark.parametrize(
    "key,reason", [("quote_age", "QUOTE:"), ("index_age", "CURRENT_SCOPE_INDEX_CLOCK_INVALID")]
)
def test_age_boundary_and_no_splice(tmp_path, key, reason):
    b = _run(tmp_path, lag=100, **{key: 4900})
    assert b["stop"] == "INPUT_REJECTED" and b["not_replayed"] == 3
    assert b["rejected"]["ordinal"] == 2 and b["rejected"]["reason"].startswith(reason)
    (a,) = b["decisions"]
    assert bt.stamp(a["decision_time"]) - bt.stamp(a["event_time"]) == pytest.approx(0.1)
    assert bt.stamp(a["received"]) == bt.stamp(a["decision_time"])


def test_late_quote_blocks_before_first_decision(tmp_path):
    b = _run(tmp_path, quote_age=5001)
    assert not b["decisions"] and b["rejected"]["ordinal"] == 1


@pytest.mark.parametrize(
    "kwargs,why",
    [
        (dict(times=(0, 400, 400)), "mark clock gap"),
        (dict(times=(0, 3000)), "mark clock gap"),
        (dict(future=True), "context close"),
        (dict(wrong=True), "frame instrument"),
    ],
)
def test_reject_invalid_archive(tmp_path, kwargs, why):
    with pytest.raises(ValueError, match=why):
        _run(tmp_path, **kwargs)


def test_archive_pin_and_attempt_identity(tmp_path):
    pin = _archive(tmp_path)
    with pytest.raises(ValueError, match="untrusted capture"):
        bt.run_stunde_null_backtest_v1(tmp_path, capture_sha256="b" * 64)
    _save(tmp_path / "selected.json", dict(attempt="../other"))
    with pytest.raises(ValueError, match="archive identity"):
        bt.run_stunde_null_backtest_v1(tmp_path, capture_sha256=pin)


def test_causal_prefix_and_fresh_state(tmp_path):
    a = _run(tmp_path / "a", times=(0, 400))
    b = _run(tmp_path / "b", times=(0, 400), final=0.109)
    assert a["stop"] == b["stop"] == "END_OF_WINDOW"
    # Archive-bound identities change with the full capture. Semantic inputs do not.
    keys = {"decision_id", "observation_digest", "cursor"}

    def initial(r):
        return {k: v for k, v in r["decisions"][0].items() if k not in keys}

    assert initial(a) == initial(b)
    assert a["decisions"][1]["signals"] != b["decisions"][1]["signals"]
    again = _run(tmp_path / "c", times=(0, 400))
    assert again["decision_sequence_sha256"] == a["decision_sequence_sha256"]
    assert a["decision_sequence_sha256"] != b["decision_sequence_sha256"]
    for first, second in zip(a["decisions"], again["decisions"], strict=True):
        assert {k for k in first if first[k] != second[k]} <= {"cursor", "previous_cursor"}


def test_reject_failed_readback(tmp_path, monkeypatch):
    monkeypatch.setattr(
        bt, "load_current_productive_sidestate_confirmation_cursor_v1", lambda _: None
    )
    with pytest.raises(ValueError, match="cursor readback"):
        _run(tmp_path)


def test_reject_capture_before_opening_files(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="ambient capture"):
        bt.run_stunde_null_backtest_v1(tmp_path, capture_sha256="a" * 64)


def test_missing_configuration_must_not_bootstrap(tmp_path, monkeypatch):
    from src.governance import f1_m9_productive_apply_ledger_v1 as ledger

    monkeypatch.setattr(ledger, "find_apply_ledger_entry_v1", lambda **kw: None)
    with pytest.raises(ValueError, match="existing configuration"):
        _run(tmp_path)


def test_scheduled_plan_never_reads_decisions_or_forecasts(tmp_path):
    (tmp_path / "receipt.json").write_text("not a valid receipt")
    (tmp_path / "forecasts").write_text("not a directory")
    result = _run(tmp_path, schedule=True, sign=-1)
    assert result["decisions"][-1]["outcome"] == "enter_short"


def test_reject_foreign_plan(tmp_path):
    pin = _archive(tmp_path)
    file = tmp_path / "plan.json"
    _save(file, dict(bt.read_v1(file), max_gap_ms=60000))
    with pytest.raises(ValueError, match="archive identity"):
        bt.run_stunde_null_backtest_v1(tmp_path, capture_sha256=pin)


def test_refuse_ambient_testnet_context(tmp_path):
    token = bt.SLOT3_TESTNET_L10_V1.set(object())
    try:
        with pytest.raises(ValueError, match="testnet binding"):
            bt.run_stunde_null_backtest_v1(tmp_path, capture_sha256="b" * 64)
    finally:
        bt.SLOT3_TESTNET_L10_V1.reset(token)
