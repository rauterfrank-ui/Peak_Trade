"""Offline UP decision-input comparison. N1 covers the mark gate and mechanical core only."""

import gzip
import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ops.instrument_card_stream_v1 import validate_card_market_v1
from scripts.ops import paper_replay_double_play_v1 as dp
from scripts.ops import replay_paper_public_marks_v1 as replay
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    UP_PAPER_ARCHIVED_SLOT2,
)
from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_governed_continuous_cycle_orchestrator_v1 as s6,
)
from src.ops.p5_productive_layered_core_authority_seam_v1 import seam_v1 as p5


FIXTURES = Path(__file__).parents[1] / "fixtures"


def _receipts(capture, bodies):
    receipts = {}
    for name, metadata in capture["receipts"].items():
        body = bodies[metadata["body_sha256"]].encode()
        assert sha256(body).hexdigest() == metadata["body_sha256"]
        receipts[name] = replay.FreshPretradeGetTransportResultV1(
            payload=json.loads(body), **metadata
        )
    return receipts


def _fact(event_ms, price, digest):
    return SimpleNamespace(
        mark_px=price,
        timestamps=SimpleNamespace(venue_event_time_ms=event_ms),
        provenance=SimpleNamespace(raw_payload_digest=digest),
    )


def test_rest_24_admission_and_predecessors_at_25_and_26(tmp_path):
    series = json.loads((FIXTURES / "up_paper_rest_marks_20261123.json").read_bytes())
    with gzip.open(FIXTURES / "up_public_rest_receipts_20261123.json.gz", "rt") as stream:
        archive = json.load(stream)
    slot = UP_PAPER_ARCHIVED_SLOT2
    policy = replay.load_paper_liquidity_policy_v1(replay.REPO)
    paper = dp.PaperReplayDoublePlay(
        SimpleNamespace(
            universe_id=series["universe_id"], selection=SimpleNamespace(**series["selection"])
        )
    )
    init = []
    for event, price, digest, window in series["paper"][59:61]:
        assert (
            paper.advance(_fact(event, price, digest), SimpleNamespace(**series["windows"][window]))
            is None
        )
        init.append(
            p5.ObservationCandidateV1(
                "OKX", slot.instrument_id, slot.native_id, event / 1000, float(price)
            )
        )
    assert (paper.regime, paper.reference) == ("bear", 0.24153)
    core = tmp_path / "n1-core"
    seed, failures = p5.initialize_naked_layered_core_episode_v1(
        selected=paper.selected,
        initialization_observations=init,
        first_mechanical_step=None,
        scope_generator=p5.ExplicitPassthroughDynamicScopeGeneratorV1(),
    )
    assert not failures and (seed.regime, seed.running_reference.reference_price_r_t) == (
        "bear",
        paper.reference,
    )
    p5.persist_layered_core_episode_v1(core, seed)
    snapshot_events = {seed.snapshot_id: paper.last_event}
    paper_previous, n1_previous = {}, {}
    previous_market = None
    previous_c1 = 0
    for number, (capture, expected) in enumerate(
        zip(archive["captures"], series["rest"], strict=True), 1
    ):
        assert capture["number"] == number
        inputs = _receipts(capture, archive["bodies"])
        mark = inputs["mark"]
        (row,) = mark.payload["data"]
        event_ms = int(row["ts"])
        assert [event_ms, row["markPx"], mark.body_sha256] == expected[:3]
        if number == 1:
            assert event_ms < paper.last_event
            continue
        now = capture["end_wall_ns"] / 1e9
        if number == 24:
            with pytest.raises(ValueError, match="^ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH$"):
                replay.bind_zkp_paper_market_v1(inputs, policy=policy, slot=slot, observed_unix=now)
        bodies = {
            name: archive["bodies"][receipt.body_sha256].encode()
            for name, receipt in inputs.items()
        }
        market = replay.bind_zkp_paper_market_v1(
            inputs,
            policy=policy,
            slot=slot,
            observed_unix=now,
            original_bodies=bodies,
            previous_market=previous_market,
        )
        if number == 24:
            assert market.g17_window_digest == previous_market.g17_window_digest
            validate_card_market_v1(
                market,
                bound=paper.bound,
                lane_id=slot.lane_id,
                now=now,
                previous_market=previous_market,
            )
        previous_market = market
        assert market.market_event_unix == event_ms / 1000
        decision = paper.advance(_fact(event_ms, str(market.mark), mark.body_sha256), market)
        paper_previous[number] = decision["previous_event_ms"]

        obs = s6.InjectedContinuousObservationV1(
            inputs["trade-candles"].payload,
            {},
            mark.payload,
            inputs["index"].payload,
            mark.acquired_at_utc,
        )
        mapped = s6.map_injected_candles_payload_to_current_productive_c1_observation_v1(
            owner_go=s6.EH_SEAM_OWNER_GO,
            candles_payload=obs.candles_payload,
            native_id=slot.native_id,
        )
        assert mapped.disposition == s6.DISPOSITION_EMITTED
        c1 = mapped.observation.venue_event_time
        assert c1 >= previous_c1
        previous_c1 = c1
        assert (
            s6._new_occupied_mark_time_v1(
                observation=obs, native_id=slot.native_id, cursor_store_root=core, observed_unix=now
            )
            == event_ms / 1000
        )
        candles = inputs["mark-candles"]
        g17 = dp.prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
            evidence_store_root=tmp_path / f"g17-{number}",
            bound_instrument=paper.bound,
            mark_candles_payload=candles.payload,
            receive_or_capture_timestamp=candles.acquired_at_utc,
        )
        assert not g17.fail_closed and g17.estimate_present
        estimate = g17.producer.output_port_v1().estimate
        assert not estimate.fallback_used and estimate.as_of_event_time.timestamp() == c1
        if number == 24:
            assert event_ms - int(c1 + 60) * 1000 == 62079
        price = float(row["markPx"])
        distance = dp.compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1(
            instrument_id=slot.instrument_id,
            mark_price=price,
            volatility_estimate=estimate.value,
            observation_lineage_id=mark.body_sha256,
        )
        assert distance.ok
        prior = p5.restore_layered_core_episode_v1(core)
        step = p5.run_p5_layered_core_authority_seam_v1(
            store_root=core,
            selected=paper.selected,
            mark_price_m_t=price,
            mechanical_step=p5.MechanicalStepSpecV1(price, distance.output.magnitude),
        )
        assert step.ok and step.episode.mechanical_step_count == prior.mechanical_step_count + 1
        n1_previous[number] = snapshot_events[prior.snapshot_id]
        snapshot_events[step.episode.snapshot_id] = event_ms
        assert (step.seal.regime_pre, step.seal.regime_post, step.seal.d_t) == (
            decision["state_pre"],
            decision["state_post"],
            decision["d_t"],
        )
        if number == 24:
            assert step.seal.regime_pre == step.seal.regime_post == "bull"

    assert paper_previous == n1_previous
    assert list(n1_previous) == list(range(2, 27))
    mark23, mark24, mark25 = [row[0] for row in series["rest"][22:25]]
    assert paper_previous[24] == n1_previous[24] == mark23
    assert paper_previous[25] == n1_previous[25] == mark24
    assert paper_previous[26] == n1_previous[26] == mark25
