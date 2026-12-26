import json
from types import SimpleNamespace
from unittest.mock import Mock
from datetime import datetime

import pytest

from scripts.ops import slot4_shadow_v1 as solo
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from tests.ops import test_single_selected_future_runtime_binding_v1 as originals
from tests.ops.test_checked_lane_selection_publication_v1 import (
    DurableLaneAssignmentSingleWriterV1,
    _membership,
    checkpoint_root_for,
    publication,
)


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize(
    "with_restart,websocket,funding",
    [
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (False, False, True),
        (False, True, True),
    ],
)
def test_start_slot4_from_published_lane_alone(
    tmp_path, monkeypatch, with_restart, websocket, funding
):
    folder = tmp_path.resolve()
    source = folder / "n5"
    source.mkdir()
    rows = [
        originals._perp(base + "-USDT-SWAP", base=base) for base in ("ETH", "SOL", "ADA", "LINK")
    ]
    chain = originals._build_chain(source, rows)
    revision = originals.REPO_SHA
    observed = originals.OBSERVED_UNIX
    rank = load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=revision
    ).snapshot
    instruments = {c.venue_native_id: c.canonical_instrument_id for c in rank.ranked_candidates}
    topology = source / "topology"
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))
    writer.acquire()
    try:
        publication.publish_checked_lane_selections_v1(
            membership=_membership(rank.to_dict(), [instruments[row["instId"]] for row in rows]),
            ranking_snapshot=rank.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=observed,
            selection_validity_seconds=observed
            + 7300
            - datetime.fromisoformat(rank.event_time).timestamp(),
        )
    finally:
        writer.release()
    monkeypatch.setattr(
        solo.runner,
        "inspect_code_provenance_v1",
        lambda _: SimpleNamespace(git_sha=revision, working_tree_status="CLEAN"),
    )
    monkeypatch.setattr(solo, "time", lambda: observed + 1)
    from scripts.ops import ranked_start_companion_v1 as companion
    from scripts.ops import (
        run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1 as cli,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
        RESTART_COMPONENT_PREFIX,
    )

    original = companion.RankedStartCompanion.authorize_shadow

    def issue(plan, slot, cfg, profile, attempt):
        issuer = companion.RankedStartCompanion(folder, "operator", "owner", clock=solo.time)
        return original(issuer, plan, slot, cfg, profile, attempt)

    def offline(module, *args):
        assert module == companion.AUTH
        assert cli.main(list(map(str, args))) == 0

    monkeypatch.setattr(cli, "time", SimpleNamespace(time=lambda: solo.time()))
    monkeypatch.setattr(companion, "invoke", offline)
    authorize = Mock(side_effect=issue)

    def dispatch(*args, pass_fds, **kwargs):
        import os
        from src.ops import independent_slot_occupancy_v1 as leases

        (claim,) = pass_fds
        assert os.path.samestat(os.fstat(claim), (leases._root() / "4").stat())
        assert leases.active_contracts() == {4: "LINK-USDT-SWAP"}
        return SimpleNamespace(returncode=0)

    launch = Mock(side_effect=dispatch)
    monkeypatch.setattr(solo.RankedStartCompanion, "authorize_shadow", authorize)
    monkeypatch.setattr(solo.subprocess, "run", launch)
    root = folder / "einzel-4"
    sources = dict(
        topology_root=topology,
        ranking_root=chain["ranking_root"],
        universe_root=chain["universe_root"],
    )
    options = dict(
        duration=7200,
        operator="operator",
        approval="owner",
        with_restart=with_restart,
        websocket=websocket,
        funding_websocket=funding,
    )
    monkeypatch.setattr(solo, "time", lambda: observed + 101)
    with pytest.raises(ValueError, match="RANKED_SLOT_CAP23_OUTSIDE_SELECTION_WINDOW"):
        solo.start(root, sources, **options)
    assert not root.exists()
    authorize.assert_not_called()
    monkeypatch.setattr(solo, "time", lambda: observed + 1)
    assert solo.start(root, sources, **options) == 0
    profile = json.loads((root / "slot-gebunden.json").read_bytes())
    assert (profile["lane"], profile["native_instrument_id"], profile["session_id"]) == (
        "LANE_4",
        "LINK-USDT-SWAP",
        root.name,
    )
    assert authorize.call_args.args[1]["duration_seconds"] == 7200
    assert launch.call_args.args[0][3] == "observe"
    assert launch.call_args.kwargs["env"][solo.REAL_NETWORK_ENV] == "1"
    with pytest.raises(ValueError, match="NEW_ISOLATED_PATH"):
        solo.start(root, sources, **options)
    monkeypatch.setattr(solo, "time", lambda: observed + 90000)
    with pytest.raises(ValueError):
        solo.start(folder / "expired", sources, **options)
    assert not (folder / "expired").exists()
    assert launch.call_count == 1
    args = launch.call_args.args[0]
    assert ("--slot4-websocket" in args) == websocket
    assert ("--slot4-market-worker" in args) == (not with_restart)
    assert ("--slot4-funding-websocket" in args) == funding
    assert "--funding-websocket" not in args
    assert ("--restart-authorization" in args) == with_restart
    assert authorize.call_count == 1 + int(with_restart)
    if not with_restart:
        from scripts.ops import run_i17_shadow_learning_companion_v1 as observer
        from src.ops import shadow_slot1_ws_v1 as one, shadow_slot4_ws_v1 as four

        from src.ops import shadow_slot1_market_worker_v1 as w1, shadow_slot1_funding_ws_v1 as f1
        from src.ops import shadow_slot4_market_worker_v1 as w4, shadow_slot4_funding_ws_v1 as f4

        from src.ops import independent_funding_ws_v1 as continuous

        opened = []

        def inspect_host(**kw):
            client = four.current_stream()
            assert one.current_stream() is None
            assert w1._ACTIVE.get() is f1._ACTIVE.get() is None
            worker = w4._ACTIVE.get()
            assert f4._ACTIVE.get() is None
            active = continuous._shadow.get()
            assert worker.process is None and not worker.closed
            assert worker.bound.session == kw["prereg"].session_id == root.name
            assert worker.bound.assignment.prepared_slot4_session == root.name
            assert worker.identity[-1] == profile["native_instrument_id"]
            assert (client is not None) == websocket
            assert (active is not None) == funding
            if client:
                assert client.bound is worker.bound and client.thread is None
                assert client.native == profile["native_instrument_id"]
            feed = None
            if active:
                bound, feed = active
                assert bound is worker.bound
                assert feed.thread is None and not feed.stop.is_set()
                assert feed.identity["session"] == root.name
                assert feed.identity["lane"] == "LANE_4"
                assert feed.identity["native"] == profile["native_instrument_id"]
                assert feed.identity["revision"] == revision
            opened.append((client, worker, feed))
            return SimpleNamespace(ok=True, to_dict=lambda: {})

        monkeypatch.setattr(observer, "run_productive_wallclock_session_v1", inspect_host)
        monkeypatch.setenv(observer.REAL_NETWORK_ENV, "1")
        assert observer.main([*args[3:], "--restart-worker", "original"]) == 2
        assert not opened
        assert observer.main(args[3:]) == 0
        ((client, worker, feed),) = opened
        assert worker.closed and worker.process is None
        assert w4._ACTIVE.get() is f4._ACTIVE.get() is four.current_stream() is None
        if client:
            assert client.closed
        assert continuous._shadow.get() is None
        if feed:
            assert feed.stop.is_set() and feed.current is None and feed.thread is None
            assert observer.main([a for a in args[3:] if a != "--slot4-market-worker"]) == 2
            assert len(opened) == 1
    if with_restart:
        grant = root / "successor/authorization/authorization_artifact.json"
        assert args[args.index("--restart-authorization") + 1] == str(grant)
        assert args[args.index("--restart-confirm-token-file") + 1] == str(
            grant.parent / "confirm-token"
        )
        pre = json.loads((root / "authorization/preregistration.json").read_bytes())
        post = json.loads((grant.parent / "preregistration.json").read_bytes())
        assert pre["session_id"] != post["session_id"]
        assert pre["instrument_allowlist"] == post["instrument_allowlist"] == ["LINK-USDT-SWAP"]
        assert (
            RESTART_COMPONENT_PREFIX + json.loads(grant.read_bytes())["integrity_digest"]
            in pre["strategy_component_identities"]
        )
