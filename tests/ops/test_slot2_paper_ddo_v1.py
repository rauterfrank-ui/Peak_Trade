"""Slot 2 only. The DDO observer never grants or confirms a position change."""

import json

import pytest

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_master_v2_runtime_cycle_v1 as core,
)
from tests.ops import test_slot2_paper_v1 as scenario


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("side", ["long", "short"])
def test_confirmation_independent_of_ddo_append(tmp_path, monkeypatch, capsys, side):
    exercise = scenario.verify_scope_gap
    bind = core.build_productive_ddo_capture_binding_v1

    def probe(root, start, capture, patch, direction):
        observer = DdoCaptureBindingV0(ledger_path=None)
        original = scenario.paper.ZkpPaperContinuationV1._cycle
        paths = []

        def observe(host, *args, **kwargs):
            def detached(*, ledger_path):
                assert ledger_path == host._ddo_capture.ledger_path
                paths.append(ledger_path)
                observer.clear_cycle_observations()
                return observer

            with patch.context() as local:
                local.setattr(core, "build_productive_ddo_capture_binding_v1", detached)
                return original(host, *args, **kwargs)

        patch.setattr(scenario.paper.ZkpPaperContinuationV1, "_cycle", observe)
        exercise(root, start, capture, patch, direction)
        assert core.build_productive_ddo_capture_binding_v1 is bind
        assert len(paths) == 2 and paths[0] == paths[1]
        (confirmation,) = (root / "confirmations").glob("*.json")
        receipt = json.loads(confirmation.read_bytes())
        assert receipt["lane"] == "LANE_2" and receipt["session"] == root.name
        assert not observer.persisted_ids and observer.last_result["ledger_bound"] is False
        rows = observer.captured_records
        assert rows and observer.capture_cycle_id.startswith(receipt["cycle_id"] + ":cycle:")
        assert all(r["cycle_id"] == observer.capture_cycle_id for r in rows if r.get("cycle_id"))
        ledger = AppendOnlyDdoLedgerV0(paths[0], reuse_validated_append_index=True)
        for row in rows:
            assert ledger.append(row).status == "APPENDED"
        saved = paths[0].read_bytes()
        for row in rows:
            assert ledger.append(row).status == "IDEMPOTENT_REPLAY"
        assert paths[0].read_bytes() == saved
        restored = AppendOnlyDdoLedgerV0(paths[0]).read_all()
        assert [dict(r) for r in restored[-len(rows) :]] == rows

    monkeypatch.setattr(scenario, "verify_scope_gap", probe)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-" + side
    )
