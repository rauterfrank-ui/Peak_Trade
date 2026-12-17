from hashlib import sha256
import json
import pytest
from scripts.ops import paper_start_clock_v1 as clk


def packet(folder, label, trade=60000, mark=120000, now=182000):
    folder.mkdir(exist_ok=True)
    records = {}
    for key, stamp in [("trade-candles", trade), ("mark-candles", mark), ("mark", now)]:
        path = folder / (key + ".json")
        rows = (
            [{"ts": str(stamp)}]
            if key == "mark"
            else [[str(stamp + 60000), "0"], [str(stamp), "1"]]
        )
        path.write_text(json.dumps({"data": rows}))
        records[key] = dict(
            file=str(path),
            pretrade_decision_id=label + ":" + key,
            body_sha256=sha256(path.read_bytes()).hexdigest(),
            acquired_at_utc="1970-01-01T00:03:02.100Z",
        )
    (folder / "receipts.json").write_text(json.dumps(records))


def config(i):
    return dict(
        lane=f"LANE_{i}",
        canonical_instrument_id="test",
        n5_source=dict(repository_sha="a" * 40, selection_digest="b" * 64),
    )


@pytest.mark.parametrize("i", [2, 5])
def test_failure_survives_without_private_output(tmp_path, i):
    root = tmp_path.resolve() / "session"

    def fail(policy, label, output):
        packet(output, label)
        raise ValueError(clk.MISMATCH)

    with pytest.raises(ValueError, match=clk.MISMATCH):
        clk.initial_packet(fail, None, root, config(i))
    diag = json.loads((root.parent / "session-prestart/rejection.json").read_bytes())
    assert diag["reason"] == clk.MISMATCH and diag["authority"] == "NONE"
    assert (
        diag["lane"],
        diag["trade-candles_open_ms"],
        diag["mark-candles_open_ms"],
        diag["mark_event_ms"],
        diag["mark_received"],
    ) == (f"LANE_{i}", 60000, 120000, 182000, 182.1)
    assert not root.exists()


def test_never_log_arbitrary_exception(tmp_path):
    root = tmp_path.resolve() / "session"

    def fail(*args, **kwargs):
        raise RuntimeError("PRIVATE_ACCOUNT_DATA")

    with pytest.raises(RuntimeError):
        clk.initial_packet(fail, None, root, config(2))
    assert (
        "PRIVATE_ACCOUNT_DATA" not in (root.parent / "session-prestart/rejection.json").read_text()
    )


@pytest.mark.parametrize("change", ["body", "label"])
def test_changed_input_not_trusted(tmp_path, change):
    path = tmp_path.resolve()
    packet(path, "x:0")
    if change == "body":
        (path / "mark.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="PAPER_CLOCK"):
        clk.clocks(path, "y:0" if change == "label" else "x:0")


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize(
    "issue", ["aligned", "still_split", "expired", "foreign", "window", "other"]
)
def test_real_market_recheck(tmp_path, monkeypatch, lane, issue):
    from dataclasses import replace
    from types import SimpleNamespace
    from functools import partial
    from time import monotonic
    import time
    from scripts.ops import run_zkp_lane1_paper_v1 as driver
    from scripts.ops.scheduled_test_slots_v1 import host
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        slot2_paper_initial_funding_v1 as two,
        slot5_paper_opening_v1 as five,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import FundingGet
    from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
    from tests.ops.test_slot5_paper_v1 import _matched_slots

    from scripts.ops import paper_clock_feedback_v1 as feedback
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    source = Run(91, "a" * 40, 100, 1)
    base = tmp_path.resolve()
    root = base / "receiver" / source.session(lane)
    root.parent.mkdir()
    folder = root.with_name(root.name + "-inputs")
    folder.mkdir()
    slot = _matched_slots()[lane == 5]
    owner = two if lane == 2 else five
    cfg = dict(
        config(lane),
        session_id=root.name,
        authority="NONE",
        native_instrument_id=slot.native_id,
        paper_account_opening={owner.PIN: {}, five.RECEIPTS: "pin"},
    )
    obs, policy, now = markets._observations(slot=slot)
    monkeypatch.setattr(clk, "time", lambda: now)
    monkeypatch.setattr(host, "preflight", lambda: None)
    monkeypatch.setattr(time, "sleep", lambda delay: None)

    def receipt(r, key, split):
        data = json.loads(json.dumps(r.payload))
        if key == "trade-candles" and split:
            for row in data["data"]:
                row[0] = str(int(row[0]) - 60000)
        raw = json.dumps(data).encode()
        return replace(
            r,
            payload=data,
            body_sha256=sha256(raw).hexdigest(),
            transport_class="FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
            data_safety_source_kind="real",
            pretrade_decision_id=root.name + ":0:" + key,
        ), raw

    old, body = receipt(obs["funding"], "funding", False)
    monkeypatch.setattr(owner, "read_prepared", lambda *a: (FundingGet(old, body), now - 1))
    requests = []

    class Transport:
        def __init__(self, **kw):
            assert kw["max_request_count"] == len(obs) - 1
            self.timeout_seconds = kw["timeout_seconds"]

        def get(self, *, endpoint, auth_required, pretrade_decision_id, get_cache_policy):
            key = pretrade_decision_id.split(":")[-1]
            assert not auth_required and key != "funding"
            requests.append(key)
            rec, raw = receipt(obs[key], key, issue == "still_split")
            from datetime import datetime, timezone

            rec = replace(
                rec, acquired_at_utc=datetime.fromtimestamp(now, timezone.utc).isoformat()
            )
            if issue == "foreign" and key == "mark":
                rec = replace(rec, pretrade_decision_id="foreign:0:mark")
            self.raw_response_sink_v1(result=rec, body=raw)
            return rec

    monkeypatch.setattr(driver, "FullCoreProductiveReadOnlyGetTransportV1", Transport)

    def capture(policy, label, output):
        with driver.retain_public_paper_sources_v1(output) as retain:
            for k, v in obs.items():
                retain(k, *receipt(v, k, True))
        if issue == "other":
            raise ValueError("NOT_A_CLOCK_FAILURE")
        return owner._replay(root, cfg, slot, policy, now)[0]

    def check(stamp):
        if issue == "expired":
            raise ValueError("EXPIRED")

    retry = partial(
        clk.refresh,
        root=root,
        config=cfg,
        policy=policy,
        slot=slot,
        deadline=0 if issue == "window" else monotonic() + 60,
        admission=SimpleNamespace(require_current_v1=check),
        funding=None,
    )

    def run():
        return clk.initial_packet(capture, policy, root, cfg, retry=retry)

    if issue == "aligned":
        market = run()
        assert market.g17_c1_open_unix == markets.C1
        assert owner._replay(root, cfg, slot, policy, now)[0] == market
        assert len(requests) == len(obs) - 1
        evidence = root.with_name(root.name + "-prestart")
        assert (
            sha256((evidence / "rejected/receipts.json").read_bytes()).hexdigest()
            == json.loads((evidence / "rejection.json").read_bytes())["receipts_sha256"]
        )
        profile = host.profile_path(root)
        profile.parent.mkdir(parents=True)
        profile.write_text(json.dumps(cfg))
        binding = dict(
            config=cfg, profile_digest=host.canonical_digest_v1(cfg), dispatch_at=now - 1
        )
        row = dict(state="RETURNED", updated=now + 1)
        monkeypatch.setattr(feedback.history.review, "_snapshot", lambda *a: ({lane: row}, now + 5))
        monkeypatch.setattr(feedback.history.review, "_binding", lambda *a: binding)
        monkeypatch.setattr(host, "read_ranked_paper_slot_v1", lambda c: (None, slot))

        def consume(research):
            return feedback.supplement(base, base / "store", None, source, lane, research=research)

        assert consume(False)["status"] == "TECHNICAL_ONLY"
        assert consume(True)["outcome"] == "PAIR_VALIDATED"
        (folder / "book.json").write_bytes(b"{}")
        with pytest.raises(ValueError):
            consume(True)
    else:
        with pytest.raises(ValueError):
            run()
        if issue in {"other", "window", "expired"}:
            assert not requests
    assert not root.exists()


def timing_case():
    from types import SimpleNamespace
    from tests.ops.test_slot5_paper_v1 import _matched_slots

    receipts = {
        key: SimpleNamespace(acquired_at_utc=f"1970-01-01T00:03:0{v}Z")
        for key, v in (("first", 0), ("last", 3))
    }
    event = {
        "trade-candles_open_ms": 60000,
        "mark-candles_open_ms": 120000,
        "trade-candles_received": 181,
        "mark-candles_received": 181.25,
        "known_at": 183,
        "mark_event_ms": 182900,
    }
    return event, receipts, _matched_slots()[0]


def test_wait_uses_receipt_gap_and_existing_start_to_start_pace():
    e, r, s = timing_case()
    plan = clk.timing(e, r, s, 10, 183)
    assert plan["period_ms"] == 60000 and plan["wait_seconds"] == 0.25
    assert plan["projected_end"] == 186.25 and plan["budget_seconds"] == 10
    e["mark-candles_received"] = 182.5
    assert clk.timing(e, r, s, 120, 183)["wait_seconds"] == 1.5
    assert clk.timing(e, r, s, 120, 183)["budget_seconds"] == 57


@pytest.mark.parametrize(
    "remaining,now", [(3.25, 183), (0, 183), (100, 239), (100, 182), (float("nan"), 183)]
)
def test_no_budget_or_clock_regression(remaining, now):
    e, r, s = timing_case()
    with pytest.raises(ValueError):
        clk.timing(e, r, s, remaining, now)


@pytest.mark.parametrize("stamp", [None, 0, 120000, 119999, 180000])
def test_incomplete_or_nonadjacent_packet_never_retried(stamp):
    e, _, _ = timing_case()
    e["trade-candles_open_ms"] = stamp
    assert not clk.rollover(e)
