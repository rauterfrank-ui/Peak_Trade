from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
import sqlite3
from contextlib import closing
from shutil import copytree

import pytest

from src.ops.n1_filegate_original_stores_v1 import (
    read_n1_filegate_origin_v1,
    verify_n1_filegate_origin_copy_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.slot_loss_budget_v1 import (
    SlotCapitalAllocationV1,
)
from tests.ops.test_durable_portfolio_budget_recovery_v1 import (
    ACCOUNT,
    BINDINGS,
    BOUND,
    D,
    Owner,
    _auto,
    _reserve,
)


def create_origin(tmp_path, *, bound=BOUND):
    root = tmp_path.resolve() / "deployment"
    root.mkdir()
    source = root / "initial-slot-allocation-owner-source.json"
    source.write_bytes(
        json.dumps(
            {
                "account_identity_sha256": sha256(ACCOUNT.encode()).hexdigest(),
                "approved_usdc_by_slot": {"LANE_1": "25"},
                "instrument": bound.venue_native_id,
                "selection_id": bound.selection_id,
                "orders_allowed": False,
                "permits_allowed": False,
            }
        ).encode()
    )
    allocation = SlotCapitalAllocationV1(
        ACCOUNT, "sha256:" + sha256(source.read_bytes()).hexdigest(), (("LANE_1", Decimal("25")),)
    )
    owner_path = "portfolio_budget_host_v1/owner"
    owner = Owner(
        durable_root=root / owner_path,
        durable_account_identity=ACCOUNT,
        durable_lane_bindings={"LANE_1": bound},
        durable_mode="create",
        live_slot_capital_allocation=allocation,
    )
    owner.close()

    def head(directory):
        database = directory / owner_path / "reservations.sqlite3"
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute("SELECT digest FROM states ORDER BY seq DESC LIMIT 1").fetchone()[0]

    revision_digest = head(root)
    scope = read_n1_filegate_origin_v1(
        root,
        account_identity=ACCOUNT,
        native_instrument_id=bound.venue_native_id,
        expected_revision_one_digest=revision_digest,
    )
    return root, owner_path, source, revision_digest, scope, head


def test_origin_after_budget_commit_on_relocated_copy(tmp_path):
    root, owner_path, source, revision_digest, scope, head = create_origin(tmp_path)
    replica = tmp_path.resolve() / "replica"
    copytree(root, replica)

    def verify(expected=scope, revision=revision_digest):
        return verify_n1_filegate_origin_copy_v1(
            replica, expected_scope=expected, expected_revision_one_digest=revision
        )

    assert verify() == scope.original_stores_sha256
    owner = Owner(
        durable_root=replica / owner_path,
        durable_account_identity=ACCOUNT,
        durable_lane_bindings=BINDINGS,
        durable_mode="recover",
    )
    try:
        assert _auto(owner, tmp_path).disposition is D.ADMITTED
        held = _reserve(owner, amount="1")
        assert held.disposition is D.ADMITTED
        result = owner.commit_internal_pre_external_effect_v1(str(held.reservation.reservation_id))
        assert result.reservation.state.value == "COMMITTED"
        assert head(replica) != revision_digest
    finally:
        owner.close()
    assert verify() == scope.original_stores_sha256
    with pytest.raises(ValueError, match="REVISION_UNPROVEN"):
        verify(revision="f" * 64)
    with pytest.raises(ValueError, match="COPY_MISMATCH"):
        verify(expected=replace(scope, host=str(replica / "portfolio_budget_host_v1")))
    (replica / source.name).write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="BINDING_MISMATCH"):
        verify()
