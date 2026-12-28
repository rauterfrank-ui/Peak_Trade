"""Offline ranking and original bounded five-lane consumer readback."""

import pytest
from src.learning import stunde_null_ranking_v1 as x
from src.ops.current_mf_n5_full_autonomy_productive_runtime_orchestrator_v1 import (
    bounded_slot_post_close_v1 as bounded,
)
from tests.ops import (
    test_bounded_slot_connected_roundtrip_v1 as connected,
    test_current_productive_rotation_close_v1 as rotating,
)
from tests.ops.test_n1_original_reservation_host_handoff_v1 import (
    synthetic_ports_and_isolation as synthetic_ports_and_isolation,
)


def test_window_has_sixty_returns_and_an_exclusive_boundary():
    rows = [(i * x.MINUTE, "2" if i % 2 else "1") for i in range(1, 63)]
    from math import log

    assert x._window(rows, 62 * x.MINUTE) == pytest.approx((log(2), 2 / 3))
    with pytest.raises(ValueError, match="COVERAGE"):
        x._window(rows[:22] + rows[23:], 62 * x.MINUTE)
    with pytest.raises(ValueError, match="COVERAGE"):
        x._window(rows, 61 * x.MINUTE)


@pytest.mark.parametrize("bad", ["native", "future", "duplicate"])
def test_marks_require_instrument_and_known_final_minutes(bad):
    marks = [
        dict(
            confirm="1",
            ts_ms=i * x.MINUTE,
            mark_px="1",
            venue_native_id="A",
            receive_or_capture_timestamp="1970-01-01T01:02:00Z",
        )
        for i in range(1, 62)
    ]
    now = 62 * x.MINUTE * 1000000
    assert x._series("A", marks, now)[1] == now
    if bad == "native":
        marks[0]["venue_native_id"] = "B"
    if bad == "future":
        now -= 1
    if bad == "duplicate":
        marks.append(marks[0])
    with pytest.raises(ValueError, match="RANK_MARK"):
        x._series("A", marks, now)


def test_same_epoch_never_counts_twice():
    def book(raw):
        return x.sealed(
            dict(
                schema=x.data.VERSION,
                register=x.start.REGISTER,
                authority="NONE",
                kind="PAPER",
                channel="book",
                purpose="DEPTH",
                session="P2",
                native="A",
                sources={"book": dict(instrument="A", event_ms=1, raw=raw * 64)},
            )
        )

    a, b = book("a"), book("b")
    assert x.distinct_books([a, a], pins=[a["sha256"]] * 2) == 1
    with pytest.raises(ValueError, match="BOOK_CONFLICT"):
        x.distinct_books([a, b], pins=[a["sha256"], b["sha256"]])
    with pytest.raises(ValueError, match="SEAL"):
        x.distinct_books([a], pins=[b["sha256"]])


@pytest.mark.parametrize("direction", [1, -1])
def test_original_close_and_successor(
    tmp_path, monkeypatch, direction, synthetic_ports_and_isolation
):
    trace = []
    original = connected.connected_close
    ack = bounded.acknowledge_v1
    lane = "LANE_1"

    def capture(*args, **kwargs):
        world = original(*args, **kwargs)
        episode = world["episodes"][lane]
        record = episode.binding.pending_rotation_close
        with pytest.raises(ValueError, match="IDENTITY"):
            x.rotation(
                record,
                bound=world["bounds"]["LANE_2"],
                episode=episode.identity,
                execution=world["execution"],
            )
        close = x.rotation(
            record,
            bound=world["bounds"][lane],
            episode=episode.identity,
            execution=world["execution"],
        )
        assert close["body"]["stage"] == "CLOSE_ONLY"
        trace.append(close)
        return world

    def observe(handle, result):
        receipt = ack(handle, result)
        assert not result.post_allowed and not result.external_effect_authorized
        prior = trace[0]

        def check(close):
            return x.successor(
                handle[0],
                receipt_pin=receipt["content_digest"],
                close=close,
                close_pin=close["sha256"],
            )

        new = check(prior)
        assert check(prior) == new
        with pytest.raises(ValueError, match="SUCCESSOR"):
            check(x.sealed(dict(prior["body"], candidate="unrelated")))
        with pytest.raises(ValueError, match="SUCCESSOR"):
            check(x.sealed(dict(prior["body"], close_ref="a" * 64)))
        trace.append(new)
        return receipt

    monkeypatch.setattr(connected, "connected_close", capture)
    monkeypatch.setattr(bounded, "acknowledge_v1", observe)
    rotating.test_rotation_replacement_requires_own_two_confirmations_before_next_entry(
        tmp_path, monkeypatch, direction, synthetic_ports_and_isolation
    )
    close, successor = [t["body"] for t in trace]
    assert (
        successor["stage"] == "BOUND_READBACK"
        and successor["consumer"]["native_id"] == "NEAR-USDT-SWAP"
    )
    print(
        "S4_ROTATION",
        direction,
        close["incumbent"],
        close["candidate"],
        close["deadline"],
        close["review"],
        successor["receipt"],
        successor["stage"],
    )


def test_invalid_generation_pins_and_instrument_aliases():
    with pytest.raises(ValueError, match="IDENTITIES"):
        x._scores({"a": "A", "b": "A"}, {"a": (1, 2), "b": (2, 1)})
    with pytest.raises(ValueError, match="PIN"):
        x.ranking(
            universe={},
            features={},
            snapshot={},
            bundles={},
            observed_unix=0,
            expected_digest="wrong",
        )
    with pytest.raises(ValueError, match="COUNT"):
        x.project(b"", [], pins=[])
    with pytest.raises(ValueError, match="GENERATION"):
        wrong = x.sealed(dict(schema=x.VERSION, authority="LIVE"))
        x.allocate(wrong, {}, rank_pin=wrong["sha256"], selection_pins={}, run=1)
