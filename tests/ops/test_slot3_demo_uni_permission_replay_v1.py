import json
import os
import sqlite3
from contextlib import closing, nullcontext
from types import SimpleNamespace
from hashlib import sha256
from scripts.ops import reconcile_slot3_demo_permission_refusal_v1 as cli

import pytest
from pathlib import Path
from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch
from src.ops import btc_demo_runtime_v1 as demo
from src.ops.slot3_demo_permission_rejection_v1 import (
    released_permission_result_v1,
)
from src.ops.execution_reconciliation_proof_store_v1 import (
    read_authenticated_execution_reconciliation_source_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import DurableBudgetStoreV1


def test_uni_owner_release_on_sqlite_backup(tmp_path):
    """Optional offline regression using the unmodified original UNI session and GET receipts."""
    config_path = os.environ.get("PEAK_SLOT3_UNI_REPLAY_CONFIG")
    if not config_path:
        pytest.skip("Set PEAK_SLOT3_UNI_REPLAY_CONFIG to the historical UNI host.json")
    c = json.loads(Path(config_path).read_bytes())
    r = Path(c["testnet_root"])
    root = r / "testnet-state/budget-owner/owner"
    proof_root = r / "testnet-state/LANE_3/authenticated-execution-proofs"
    f = max(
        proof_root.glob("*.json"),
        key=lambda p: json.loads(p.read_bytes())["record"]["revision_ref"][0],
    )
    ref = json.loads(f.read_bytes())["record"]
    rid = ref["reservation_id"]
    s = read_authenticated_execution_reconciliation_source_v1(
        root=proof_root,
        budget_owner_root=root,
        account=c["account_identity"],
        session_id=c["session_id"],
        reservation_id=rid,
        revision_ref=tuple(ref["revision_ref"]),
    )
    kwargs = dict(
        durable_root=root,
        durable_account_identity=c["account_identity"],
        durable_mode="recover",
        durable_lane_bindings={"LANE_3": demo.configured_demo_bound_v1(c)},
        entry_budget_policy=replace(
            demo.load_slot_entry_budget_v1(Path(c["entry_budget_policy_path"])),
            allowed_slot_ids=("LANE_3",),
            aggregate_reserved_notional_limit=Decimal(25),
        ),
    )
    clone = tmp_path / "owner"
    clone.mkdir()
    with (
        closing(
            sqlite3.connect((root / "reservations.sqlite3").as_uri() + "?mode=ro", uri=True)
        ) as src,
        closing(sqlite3.connect(clone / "reservations.sqlite3")) as dest,
    ):
        src.backup(dest)
    original_init = DurableBudgetStoreV1.__init__

    def isolated_init(store, path, **options):
        assert Path(path) == root
        original_init(store, clone, **options)
        store.root = root  # retain logical identity; connection and exclusive lock are in tmp

    with patch.object(DurableBudgetStoreV1, "__init__", isolated_init):
        start = cli.BtcDemoHostStartV1(
            **json.loads(Path(config_path).with_name("Operator-Start.json").read_bytes())
        )

        def replay(contradiction=None):
            rows = iter(ref["gets"])

            def capture(_, *, endpoint, pretrade_decision_id):
                row = next(rows)
                assert (endpoint, pretrade_decision_id) == (row["endpoint"], row["decision_id"])
                raw = row["body"].encode()
                if contradiction and contradiction in endpoint:
                    body = json.loads(raw)
                    body["data"] = [{"pos": "1"}]
                    raw = json.dumps(body).encode()
                return SimpleNamespace(
                    get_performed=True,
                    auth_header_sent=True,
                    error_class="",
                    venue_live_contact=True,
                    historical_reuse=False,
                    http_status=200,
                    endpoint=endpoint,
                    acquired_at_utc=row["acquired_at"],
                    body_sha256=sha256(raw).hexdigest(),
                ), raw

            with (
                patch.object(cli, "exclusive_v1", side_effect=lambda path: nullcontext()),
                patch.object(cli, "macos_demo_signer_v1", return_value=nullcontext(None)),
                patch.object(
                    demo.FullCoreProductiveReadOnlyGetTransportV1,
                    "get_authenticated_response_v1",
                    capture,
                ),
            ):
                return cli.reconcile(c, start, rid)

        def revision():
            with closing(sqlite3.connect(clone / "reservations.sqlite3")) as db:
                return db.execute("SELECT MAX(seq) FROM states").fetchone()[0]

        # After reconciliation the archive already includes the terminal release.
        # Prove idempotence, then replay from its verified parent on the copy only.
        original = demo.BtcDemoBudgetOwnerV3(**kwargs)
        try:
            done = released_permission_result_v1(original)
            terminal = original._store.read_revision_v1(original._store.sequence)
        finally:
            original.close()
        if done is not None:
            assert done == dict(status="PERMISSION_REJECTED_HOLD_RELEASED", reservation_id=rid)
            assert replay() == done and revision() == terminal["sequence"]
            with closing(sqlite3.connect(clone / "reservations.sqlite3")) as db, db:
                assert db.execute(
                    "SELECT digest FROM states WHERE seq = ?", (terminal["sequence"] - 1,)
                ).fetchone() == (terminal["previous"],)
                assert (
                    db.execute(
                        "DELETE FROM states WHERE seq = ? AND digest = ?",
                        (terminal["sequence"], terminal["digest"]),
                    ).rowcount
                    == 1
                )
        before = revision()
        with pytest.raises(ValueError, match="50123_RELEASE_UNPROVEN"):
            replay()  # Recorded GETs are stale against today's clock.
        with patch(
            "src.ops.slot3_demo_permission_rejection_v1.time.time",
            return_value=s.proof.gets[-1].acquired_at.timestamp() + 0.1,
        ):
            for surface in (
                "orders-pending",
                "orders-history",
                "trade/fills",
                "account/positions",
                "trade/order?",
            ):
                with pytest.raises(ValueError, match="EXPOSURE_UNRESOLVED"):
                    replay(surface)
            assert revision() == before
            result = replay()
            assert result["status"] == "PERMISSION_REJECTED_HOLD_RELEASED"
            assert replay() == result
        assert revision() == before + 1
        owner = demo.BtcDemoBudgetOwnerV3(**kwargs)
        try:
            h = owner._by_key[owner._by_id[rid]]
            assert released_permission_result_v1(owner) == dict(
                status="PERMISSION_REJECTED_HOLD_RELEASED", reservation_id=rid
            )
            assert (
                h.amount == Decimal("23.064")
                and h.state.value == "RELEASED"
                and not owner.execution_links_v1(active_only=True)
            )
        finally:
            owner.close()
