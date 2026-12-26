from types import SimpleNamespace as NS
import json
import pytest
from src.ops import independent_paper_clock_v1 as clk
from src.ops.independent_shadow_clock_v1 import capture_delay, ShadowClock
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops import independent_test_selection_v1 as select
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from datetime import datetime, timezone

REV = "a" * 40
T = 1798286400


@pytest.mark.parametrize("num", [2, 5])
def test_persisted_first_booking_only(tmp_path, num, monkeypatch):
    name = f"pt-s{num}-aaaaaaaaa-0123456789ab"
    lane = f"LANE_{num}"
    root = tmp_path.resolve() / name
    root.mkdir()
    window = dict(started_at=T, duration_seconds=7200)
    window[clk.KEY] = clk.binding(name, REV, lane)
    (root / "window.json").write_text(json.dumps(window))
    assert paper._booking_end(root, REV, lane, window) == T + 3600
    slot = NS(lane_id=lane, native_id="BTC")
    session = NS(slot=slot, accounting=NS(to_durable_dict=lambda: dict(position="LONG")))
    m = NS(slot=slot, source_hashes={"mark": "a" * 64})
    path = root / "initial-result.json"
    review = dict(lane_id=lane, venue_native_id="BTC")
    paper._measurement_start(
        root, REV, session, m, path, dict(status="EVALUATED", entry_review=review), from_fill=True
    )
    assert not (root / "measurement-start.json").exists()
    empty = dict(status="WINDOW_ENDED_BEFORE_FIRST_FILL", last_booking=None)
    assert clk.check_end(window, name, REV, lane, empty, None, None, None) == T + 3600
    at = T + 3100
    intent = dict(decision_id="d")
    fill = dict(
        instrument_id="BTC", fill_id="paper:" + canonical_digest_v1(intent), event_time_unix=at
    )
    decision = dict(
        mark_event_unix=at - 1,
        status="SIMULATED_FILL_ADMITTED",
        entry_review=review,
        source_hashes=m.source_hashes,
        decision_id="d",
        intent=intent,
        fill=fill,
    )
    plan = dict(decision, authority="NONE", decision_cursor={})
    receipt = dict(
        status="FIRST_FILL_BOOKED",
        lane_id=lane,
        decision_id="d",
        authority="NONE",
        orders_sent=0,
        permits_created=0,
        opening_plan_digest=canonical_digest_v1(plan),
        fill=fill,
    )
    result = dict(receipt, entry_review=review)
    (root / "decisions").mkdir()
    for k, v in [
        ("initial-result.json", result),
        ("opening-plan.json", plan),
        ("opening-fill.json", receipt),
        (f"decisions/{(at - 1) * 1000}.json", decision),
    ]:
        (root / k).write_bytes(paper.canonical_bytes_v1(v))
    monkeypatch.setattr(paper, "perf_counter_ns", lambda: 10**9)
    paper._measurement_start(root, REV, session, m, path, result, from_fill=True)
    start = paper.read_paper_measurement_v1(root, REV)
    assert start["started_at"] == at
    assert paper._booking_end(root, REV, lane, window) == at + 7200
    monkeypatch.setattr(paper, "perf_counter_ns", lambda: 7202 * 10**9)
    monkeypatch.setattr(paper, "time", lambda: at + 7201)
    paper._measurement_end(root, REV)
    end = json.loads((root / "measurement-end.json").read_bytes())
    close = dict(status="WINDOW_ENDED_OCCUPIED")
    assert (
        end["elapsed"] == 7200
        and clk.check_end(window, name, REV, lane, close, start, end, receipt) == at + 7200
    )
    for bad in (
        dict(receipt, orders_sent=1),
        dict(receipt, fill=dict(fill, event_time_unix=T + 3600)),
        dict(receipt, fill=dict(fill, event_time_unix=T - 1)),
    ):
        with pytest.raises(ValueError):
            clk.limit(window, name, REV, lane, bad)
    with pytest.raises(ValueError):
        clk.limit(window, name, "b" * 40, lane, receipt)
    with pytest.raises(ValueError):
        clk.limit(window, name, REV, "LANE_3", receipt)
    with pytest.raises(ValueError):
        clk.check_end(window, name, REV, lane, close, start, dict(end, ended_at=at + 10), receipt)
    (root / "opening-fill.json").write_text(json.dumps(dict(receipt, orders_sent=1)))
    with pytest.raises(ValueError):
        paper._booking_end(root, REV, lane, window)


def test_rollover_only_before_flat_one_capture():
    c = ShadowClock("s", "LANE_1", T, 0)
    assert capture_delay(c, T + 59) == 0.25
    assert capture_delay(c, T + 2.9) == pytest.approx(0.1)
    assert capture_delay(c, T + 3) == capture_delay(c, T + 58) == 0
    assert capture_delay(c, T + 3600) == 0
    assert capture_delay(ShadowClock("s", "LANE_4", T, 0), T + 1) == 0
    c.booking = {"at": T + 1}
    assert capture_delay(c, T + 1) == 0


@pytest.mark.parametrize("sign", [-1, 1])
def test_signed_holdout_and_paper_costs(sign):
    stamp = datetime.fromtimestamp(T, timezone.utc).isoformat()

    def quote(i):
        name = f"S{i}"
        marks = [
            dict(
                venue_native_id=name,
                ts_ms=(T - (61 - j) * 60) * 1000,
                confirm="1",
                mark_px=str(100 + sign * j),
                receive_or_capture_timestamp=stamp,
            )
            for j in range(61)
        ]
        return dict(
            failure_codes=[],
            marks=marks,
            ticker=dict(
                venue_native_id=name,
                bid_px="99.9",
                ask_px="100.1",
                ticker_event_timestamp=T * 1000,
                capture_or_receive_timestamp=stamp,
            ),
        )

    raw = {f"S{i}": quote(i) for i in range(1, 9)}
    assert select._screen("S5", raw["S5"], T, lane=5)["cost"] == pytest.approx(0.003)
    raw["S5"]["marks"][-1]["mark_px"] = str(100 + sign * 50)
    assert not select._screen("S5", raw["S5"], T, lane=1)["eligible"]
    rank = dict(
        snapshot_state="VALID",
        integrity_digest="pin",
        ranked_candidates=[
            dict(
                rank=i,
                canonical_instrument_id=str(i),
                venue_native_id=f"S{i}",
                eligibility_status="ELIGIBLE",
            )
            for i in range(1, 9)
        ],
    )
    # Slot 4 now holds S6. Its original rank S4 is free but too expensive.
    raw["S4"]["ticker"]["ask_px"] = "190"
    ordered, receipt = select._nominate(rank, 5, {4: "S6"}, raw, T, "pt-s5-aaaaaaaaa-0123456789ab")
    assert (
        ordered[4] == "7" and receipt["selected"] == "S7" and not receipt["checked"][4]["aligned"]
    )
    with pytest.raises(ValueError):
        select._nominate(rank, 5, {}, raw, T, "pt-s3-aaaaaaaaa-0123456789ab")


def test_no_foreign_nomination_surface():
    from scripts.ops import independent_shadow_selection_v1 as shadow

    for lane in (2, 3, 5):
        with pytest.raises(ValueError, match="SHADOW_SELECTION_SCOPE"):
            shadow.nominate({}, lane, {}, {}, T, f"pt-s{lane}-aaaaaaaaa-0123456789ab")
    with pytest.raises(ValueError, match="SCOPE"):
        select._nominate({}, 5, {}, {}, T, "pt-s1-aaaaaaaaa-0123456789ab")
    with pytest.raises(ValueError, match="SCOPE"):
        select._screen("BTC", {}, T, lane=3)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("with_history", [True, False])
def test_independent_start_and_return(tmp_path, monkeypatch, lane, with_history):
    from tests.ops import test_paper_evidence_ranked_v1 as fixture
    from scripts.ops import slot2_paper_v1, slot5_paper_v1, independent_paper_model_v1 as model
    from scripts.ops.scheduled_test_slots_v1 import host
    from scripts.ops.shadow_slot1_single_run_v1.selection import selection_horizon

    cli = slot2_paper_v1 if lane == 2 else slot5_paper_v1
    rev = cli.inspect_code_provenance_v1(paper.REPO).git_sha
    original = fixture.publication.publish_checked_lane_selections_v1

    def publish(**kwargs):
        kwargs["selection_validity_seconds"] = selection_horizon(
            kwargs["ranking_snapshot"]["event_time"],
            kwargs["producer_observed_at_unix"],
            clk.MAXIMUM,
        )
        return original(**kwargs)

    monkeypatch.setattr(fixture.publication, "publish_checked_lane_selections_v1", publish)
    name = f"pt-s{lane}-{rev[:9]}-0123456789ab"
    root, revision, cfg, _ = fixture.ranked_inputs(
        tmp_path, monkeypatch, lane, 1, False, name=name, count=0
    )
    monkeypatch.setenv("PT_INDEPENDENT_PAPER_MODEL_SESSION", name)
    monkeypatch.setenv("PT_INDEPENDENT_PAPER_CLOCK_SESSION", name)
    now = paper.time
    if with_history:
        from tests.ops.test_independent_paper_model_v1 import train

        original_model = model.IndependentModel.__init__

        def trained(owner, session, requested, at):
            original_model(owner, session, requested, at - 960)
            train(owner.windows, 1)

        monkeypatch.setattr(model.IndependentModel, "__init__", trained)
    elapsed = 0
    polls = 0
    monkeypatch.setattr(paper, "time", lambda: now() + elapsed + 0.65)
    monkeypatch.setattr(paper, "monotonic", lambda: float(elapsed))

    def advance(seconds):
        nonlocal elapsed, polls
        assert seconds > 0
        polls += 1
        assert polls <= 12
        if not with_history:
            elapsed += clk.SEARCH
        elif (root / "opening-fill.json").exists():
            elapsed += clk.MEASURE

    monkeypatch.setattr(paper, "sleep", advance)
    assert cli.main(["start", "--run-root", str(root), "--duration-seconds", "7200"]) == 0
    if with_history:
        assert elapsed == clk.MEASURE
        receipt = json.loads((root / "opening-fill.json").read_bytes())
        end = json.loads((root / "measurement-end.json").read_bytes())
        assert end["hard_end"] == receipt["fill"]["event_time_unix"] + clk.MEASURE
        assert (
            host.read_completion(lane, root, cfg, revision, model.digest(cfg), 0)
            == "WINDOW_ENDED_OCCUPIED"
        )
        return
    assert elapsed == clk.SEARCH
    assert not (root / "measurement-start.json").exists()
    assert not (root / "opening-fill.json").exists()
    assert (
        host.read_completion(lane, root, cfg, revision, model.digest(cfg), 0)
        == "WINDOW_ENDED_BEFORE_FIRST_FILL"
    )
    record = json.loads((root / "initial-result.json").read_bytes())
    assert record["review_observed_unix"] - record["observed_unix"] == pytest.approx(0.65, abs=1e-6)
