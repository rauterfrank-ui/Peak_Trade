"""Use the prepared ranked fixture with the actual admission and booking code."""

import json
from decimal import Decimal as D
import pytest
from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked
from tests.ops.test_independent_paper_model_v1 import train
from scripts.ops import independent_shadow_model_v1 as model

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.mark.parametrize("lane", [1, 4])
@pytest.mark.parametrize("short", [False, True])
@pytest.mark.parametrize("trained", [True, False, "history", "thin"])
def test_shadow_fill(tmp_path, monkeypatch, lane, short, trained):
    items = []

    def capture(root, path, assigned, row, now):
        items.append((root, path, assigned, row, now))

    monkeypatch.setattr(ranked, "check_deferred_minute", capture)
    monkeypatch.setattr(ranked, "check_slot1_card_transport", lambda *a: None)
    ranked._check_rotated_global_slot.__wrapped__(
        tmp_path,
        monkeypatch,
        lane,
        "SWAP",
        "USDT",
        "USDT",
        standalone_id=f"pt-s{lane}-abcdef012-123456789abc",
        solo=lane == 1,
        deferred_minute=True,
        prepared_ws_scenario=lane == 4,
    )
    ((root, path, assigned, row, now),) = items
    session = json.loads(path.read_text())["session_id"]
    monkeypatch.setenv("PT_INDEPENDENT_SHADOW_MODEL_SESSION", session)
    original = model.Windows

    def seeded(directory, b, at):
        w = original(directory, b, at - 1100)
        train(w, -1 if short else 1)
        return w

    if trained is True:
        monkeypatch.setattr(model, "Windows", seeded)

    class Trending(ranked.RecordedQuotes):
        def get_json(self, path, query):
            result = super().get_json(path, query)
            if "candles" in path:
                for j, bar in enumerate(result.payload["data"]):
                    level = str(D("2") + (1 if short else -1) * (j // 3) * self.tick)
                    if trained in ("history", "thin"):
                        # Monotone finalized candles with a wide vs. narrow gross edge.
                        stride = 1 if trained == "history" else 3
                        level = str(D("2") + (1 if short else -1) * self.tick * (j // stride))
                    bar[1:5] = [level] * 4
                result.body = json.dumps(result.payload).encode()
            return result

    cycles, state, _ = ranked.exercise_ranked_entry(
        root,
        path,
        assigned,
        row,
        short=short,
        transport=Trending(assigned.instrument, now + 1),
        start=now + 1,
        price=D("2"),
        move=D("0.01"),
    )
    if trained == "thin":
        assert cycles and not state.fill_ledger
        assert any(
            c["instrument_card_entry_review"]["shadow_measurement"]
            .get("prediction", {})
            .get("choice")
            == "WAIT"
            for c in cycles
        )
        return
    if not trained:
        assert not state.fill_ledger and cycles
        return
    assert state.fill_ledger, [c["reason_codes"] for c in cycles][-3:]
    c = next(c for c in cycles if c.get("fill"))
    purchase = c["ranked_shadow_first_purchase"]
    if trained == "history":
        trace = purchase["measured_shadow"]
        assert trace["basis"] == "HISTORICAL" and trace["windows"] == 0 and trace["consumed"]
        assert len(trace["direction"]["path"]) == 7
        assert trace["history_cutoff"] < c["ranked_card_inputs"]["mark_event_unix"]
    assert c["fill"]["side"] == ("SELL" if short else "BUY")
    assert purchase["confirmation"]["progress"]["distinct_confirmation_observation_count"] >= 2
    from src.ops.independent_shadow_clock_v1 import ShadowClock

    clock = ShadowClock(session, assigned.lane_id, now, 0)
    clock.confirm(c, now + 30, 30)
    clock.confirm(c, now + 50, 50)
    assert clock.deadline == now + 7230
    assert clock.finish(now + 7229, 7229)["status"] == "INCOMPLETE"
    assert clock.finish(now + 7230, 7230)["status"] == "TWO_HOURS_FROM_FILL"


@pytest.mark.parametrize("lane", [1, 4])
def test_single_session_duration(tmp_path, monkeypatch, lane):
    from tests.ops.test_integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1 import (
        _issue_bundle,
    )
    from src.ops.independent_shadow_clock_v1 import planned, ShadowClock

    sid = f"pt-s{lane}-abcdef012-123456789abc"
    assert planned(sid) == 7200
    monkeypatch.setenv("PT_INDEPENDENT_SHADOW_MODEL_SESSION", sid)
    assert planned(sid) == 10800
    assert planned(sid[:-1] + "d") == 7200
    prereg, go, artifact, _, _ = _issue_bundle(tmp_path, duration=10800, session_id=sid)
    assert (
        prereg.planned_duration_seconds
        == go.planned_duration_seconds
        == artifact.session_duration_seconds
        == 10800
    )
    clock = ShadowClock(sid, f"LANE_{lane}", 5000, 50)
    assert clock.open(8599, 3649)
    assert not clock.open(8600, 3650)
    assert not clock.open(8599, 3650)
    assert clock.finish(8600, 3650)["status"] == "SEARCH_ENDED_NO_FILL"
    assert clock.booking is None


@pytest.mark.parametrize("filled", [False, True])
def test_sealed_measurement_readback(tmp_path, filled):
    from hashlib import sha256
    from scripts.ops.scheduled_test_slots_v1.shadow_evidence import (
        independent_measurement,
        shadow_end,
    )
    from src.ops.independent_shadow_clock_v1 import ShadowClock

    sid = "pt-s4-abcdef012-123456789abc"
    clock = ShadowClock(sid, "LANE_4", 1000, 0)
    pins = {}

    def write(name, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        (tmp_path / name).write_bytes(raw)
        pins[name] = sha256(raw).hexdigest()

    write(
        "planned_actual_timestamps.json",
        dict(started_wall=1000, planned_duration_seconds=10800, expires_at=12000),
    )
    if filled:
        clock.booking = dict(
            session=sid,
            lane="LANE_4",
            at=1800,
            mono=800,
            authority="NONE",
            fill="first",
            decision="measured",
        )
        write("first-shadow-booking.json", clock.booking)
    for name in ("bridge_fill_ledger.jsonl", "simulated_fills.jsonl"):
        write(name, b'{"fill_id":"first"}\n{"fill_id":"second"}\n' if filled else b"")
    row = clock.finish(9000, 8000)
    write("shadow-measurement.json", row)
    write("integrity_manifest.json", dict(digests=pins))
    assert independent_measurement(tmp_path, sid, 4) == row
    if filled:
        assert shadow_end(tmp_path, sid, 4) == 9000
    else:
        with pytest.raises(ValueError, match="NO_MEASURED_TRADE"):
            shadow_end(tmp_path, sid, 4)
    write("shadow-measurement.json", dict(row, deadline=9999))
    with pytest.raises(ValueError, match="UNSEALED"):
        independent_measurement(tmp_path, sid, 4)
