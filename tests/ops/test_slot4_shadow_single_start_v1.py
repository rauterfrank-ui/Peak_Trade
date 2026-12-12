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
@pytest.mark.parametrize("with_restart", [False, True])
def test_start_slot4_from_published_lane_alone(tmp_path, monkeypatch, with_restart):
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
    launch = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(solo.RankedStartCompanion, "authorize_shadow", authorize)
    monkeypatch.setattr(solo.subprocess, "run", launch)
    root = folder / "einzel-4"
    sources = dict(
        topology_root=topology,
        ranking_root=chain["ranking_root"],
        universe_root=chain["universe_root"],
    )
    options = dict(duration=7200, operator="operator", approval="owner", with_restart=with_restart)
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
    assert ("--restart-authorization" in args) == with_restart
    assert authorize.call_count == 1 + int(with_restart)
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
