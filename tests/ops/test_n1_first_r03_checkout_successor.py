"""Cross-revision registration against a disposable first R03 and its original portfolio."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts.ops import n1_first_r03_cap24_transition as cap
from scripts.ops import n1_first_r03_checkout_successor as successor
from src.ops import n1_mac_host_service_v2 as mac
from src.ops.n1_first_host_v1 import first_host_digest
from tests.ops.test_first_r03_portfolio_v1 import registered_portfolio
from tests.ops.test_n1_first_host_v1 import MAC_BOUND
from tests.ops.test_governed_futures_universe_producer_v1 import _dated
from tests.ops.test_full_core_current_productive_29p_cap24_bound_instrument_provenance_handoff_v1 import (
    _build_fresh_chain,
    _materialize_productivity_root,
)


def test_register_one_scoped_checkout(tmp_path, monkeypatch):
    writer, keys, stop, origin, _ = registered_portfolio(tmp_path, monkeypatch)
    old = json.loads(origin.read_bytes())
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    source = old["bounds"]["repository_sha"]
    if revision == source:
        pytest.skip("requires a distinct checkout revision")
    cap_root = Path(old["runtime_request_config"]["roots"]["cap24_productivity_root"])

    def publish(label, sha, directory):
        root = tmp_path / label
        chain = _build_fresh_chain(
            root,
            repository_sha=sha,
            instrument_rows=[
                _dated(
                    MAC_BOUND.venue_native_id,
                    base="ZKP",
                    quote="USD",
                    settle="USD",
                    ct_val_ccy="ZKP",
                    exp="1933027200000",
                )
            ],
        )
        shutil.copytree(_materialize_productivity_root(root, chain), directory, dirs_exist_ok=True)

    publish("before", source, cap_root)
    seed = tmp_path / "host.seed"
    seed.write_bytes(bytes(keys["HOST"]))
    seed.chmod(0o600)
    sid = stop["stop_id"]
    initial = cap.transition(origin, stop_id=sid)
    old_path = Path(
        cap.transition(
            origin, stop_id=sid, expected=initial["transition_digest"], host_seed_path=seed
        )["manifest"]
    )
    with writer._database(readonly=True) as conn:
        binding, _ = writer._head(conn)
    original = writer.first_host_registration_v1()
    budget = Path(stop["scope"]["host"]) / "owner/reservations.sqlite3"
    budget_bytes = budget.read_bytes()
    decision = successor.owner.load_bounded_continuous_run_owner_go_decision_v1()
    decision = {
        **decision,
        "first_r03_successor": {
            "signed_predecessor": first_host_digest(
                binding["first_cap24_transitions"][-1]["approval"]
            ),
            "reviewed_baseline": revision,
        },
    }
    monkeypatch.setattr(
        successor.owner, "load_bounded_continuous_run_owner_go_decision_v1", lambda **_: decision
    )
    monkeypatch.setattr(
        mac, "load_bounded_continuous_run_owner_go_decision_v1", lambda **_: decision
    )
    publish("after", revision, cap_root.parent / ("cap24-" + revision))

    def register(**kw):
        return successor.register(stop_id=sid, revision=revision, **kw)

    digest = register()["transition_digest"]
    with pytest.raises(ValueError, match="PLAN_CHANGED"):
        register(expected="0" * 64, seed=seed)
    assert writer.first_host_registration_v1() == original
    marker = Path(original["state_root"]) / cap.HOST_MARKER
    publish_json = writer._publish_json

    def interrupted(path, value, **kw):
        if path == marker:
            raise OSError("interrupted")
        return publish_json(path, value, **kw)

    with monkeypatch.context() as fault:
        fault.setattr(type(writer), "_publish_json", staticmethod(interrupted))
        with pytest.raises(OSError, match="interrupted"):
            register(expected=digest, seed=seed)
    assert json.loads(marker.read_bytes()) == original
    committed = register(expected=digest, seed=seed)
    assert register(expected=digest, seed=seed) == committed
    path = Path(committed["manifest"])
    with pytest.raises(ValueError, match="ALREADY_REGISTERED"):
        register(expected="0" * 64, seed=seed)
    assert writer.inspect_stop_v1() == stop and budget.read_bytes() == budget_bytes
    assert (
        "owner_go" not in mac.mac_host_service_v2(action="validate", manifest_path=path)["blockers"]
    )
    valid, reasons = successor.owner.validate_bounded_continuous_run_owner_go_decision_v1(
        repo_root=mac.REPO, baseline_origin_main_sha=revision
    )
    assert not valid and "BASELINE_LINEAGE_IMMUTABLE_SURFACE_DRIFT" in reasons
    historical = cap.inspect_predecessor(old_path, stop_id=sid, source_revision=source)
    saved = mac.mac_host_service_v2(action="capture-first-portfolio", manifest_path=path)
    assert saved["portfolio_digest"] == historical["portfolio_digest"]
    altered = json.loads(path.read_bytes())
    altered["runtime_request_config"]["roots"]["cap24_productivity_root"] = str(cap_root)
    foreign = tmp_path / "foreign.json"
    foreign.write_text(json.dumps(altered))
    with pytest.raises(ValueError, match="OWNER_SCOPE_MISMATCH"):
        mac.mac_host_service_v2(action="validate", manifest_path=foreign)
