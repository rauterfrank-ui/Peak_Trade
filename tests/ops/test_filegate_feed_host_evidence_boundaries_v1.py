"""Offline R01/R02 probes. Deliberate fixture stops have no incident provenance."""

import time
import pytest
from src.ops.filegate_recovery_authority_v1 import FilegateRecoveryScopeV1, FilegateAuthorityError
from src.ops.managed_fault_recovery_v1 import run_standing_managed_owner_publisher_v1
from src.ops.managed_public_feed_recovery_v1 import ManagedPublicFeedRecoveryV1
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.unattended_v1 import (
    UnattendedHostBoundsV1,
)
from src.ops.offline_public_feed_recovery_v1 import OfflinePublicFeedRecoveryError
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)
from tests.ops.test_current_scope_public_mark_source_v1 import push
from tests.ops.test_managed_fault_recovery_v1 import _provision
from tests.ops.test_offline_public_feed_recovery_v1 import FeedFixture


@pytest.mark.parametrize("age", [4.999, 5.0, 5.001])
def test_mark_publication_and_recovery_expiry_are_distinct(tmp_path, monkeypatch, age):
    root = tmp_path / "feed"
    root.mkdir(mode=0o700)
    feed = FeedFixture(root, monkeypatch)
    native = feed.incident.instrument.venue_native_id
    scope = FilegateRecoveryScopeV1("fixture", "SHADOW", "host", (native,), "c" * 64)
    writer, _, keys, journal = _provision(
        tmp_path, monkeypatch, scope, lambda: feed.now.timestamp(), {"R01"}
    )

    def owner():
        return ManagedPublicFeedRecoveryV1(
            writer=writer,
            runtime=feed.runtime,
            session_id=feed.incident.session_id,
            journal_root=journal,
            clock=lambda: feed.now,
        )

    assert classify_live_mark_price_freshness_v1(age_seconds=age).publishable is (age <= 5)
    with pytest.raises(FilegateAuthorityError, match="FILEGATE_STOP_UNPROVEN"):
        owner()
    assert writer.read_v1()["state"] == "ACTIVE"
    stop = writer.kill_v1(cause="R01", reason="synthetic feed stop")
    reader = owner()
    feed.frames = [push(native=native, timestamp=feed.event_ms(1), markPx="101")]
    receipt = reader.repair_and_observe_v1(feed.runtime)
    feed.advance((receipt["mark"]["event_ms"] + round(age * 1000) - feed.event_ms()) / 1000)
    if age < 5:
        assert reader.attest_v1(stop, key=keys["CAUSE"])
    elif age == 5:
        assert reader.read_verified_repair_v1() == receipt
        with pytest.raises(OfflinePublicFeedRecoveryError, match="FEED_RECOVERY_SCOPE_MARK_STALE"):
            reader.attest_v1(stop, key=keys["CAUSE"])
    else:
        with pytest.raises(OfflinePublicFeedRecoveryError):
            reader.read_verified_repair_v1()
    assert writer.inspect_stop_v1() == stop


@pytest.mark.parametrize("cause", [None, "R01", "R02"])
def test_r02_observer_needs_matching_stop_and_checkpoint(tmp_path, monkeypatch, cause):
    scope = FilegateRecoveryScopeV1("fixture", "SHADOW", "host", ("instrument",), "c" * 64)
    writer, _, keys, proof = _provision(tmp_path, monkeypatch, scope, time.time, {"R01", "R02"})
    seed = tmp_path / "fixture.seed"
    seed.touch(mode=0o600)
    seed.write_bytes(bytes(keys["CAUSE"]))
    if cause:
        writer.kill_v1(cause=cause, reason="synthetic stop")
    before = writer.read_v1()
    outcome = run_standing_managed_owner_publisher_v1(
        state_root=tmp_path,
        bounds=UnattendedHostBoundsV1("fixture", "a" * 40, "b" * 64, time.time() + 60, 1, 10, 1),
        runtime_config={"proof_root": str(proof), "interval_seconds": 1},
        owner="R02",
        seed_path=seed,
        once=True,
    )
    assert (
        outcome
        == {
            None: {"status": "NO_CURRENT_STOP"},
            "R01": {"status": "OWNER_CAUSE_INACTIVE"},
            "R02": {
                "status": "OWNER_OBSERVATION_BLOCKED",
                "reason": "HOST_RECOVERY_SCOPE_UNPROVEN",
            },
        }[cause]
    )
    assert writer.read_v1() == before
    assert not list(proof.iterdir())
