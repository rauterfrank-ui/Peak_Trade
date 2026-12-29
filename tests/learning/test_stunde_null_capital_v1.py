"""05a. Controlled local port, real reservation writer and independent cold reads."""

from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import json

import pytest

from src.learning import stunde_null_capital_v1 as x
from tests.ops import test_portfolio_execution_recovery_v1 as recovery
from tests.ops import test_original_budget_send_permit_handoff_v1 as send
from tests.ops import test_full_core_current_productive_enter_live_29p_join_v1 as inputs
from tests.ops.test_original_budget_send_permit_handoff_v1 import (
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def _small_contract(**kwargs):
    # Twelve whole lots so a five-lot partial fill is executable in the test market.
    payload = inputs._instruments_payload()
    for instrument in payload["data"]:
        if instrument["instId"] == "ETH-USDT-SWAP":
            instrument["ctVal"] = "0.001"
    return inputs._injected(instruments_payload=payload, **kwargs)


class Case:
    def __init__(self, root):
        self.root = root.resolve()
        self.send_root = self.root / "send"
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(recovery, "_injected", _small_contract)
            self.host, self.rid, self.identity, self.envelope = recovery.seed(self.root)
        self.owner = self.host.owner
        self.db = Path(self.owner.durable_scope_identity_v1()["root"])
        self.held = self.owner.active_sum_v1()
        self.calls = 0

    def params(self):
        state = x.store.read_latest_budget_revision_read_only_v1(
            self.db, account_identity=recovery.ACCOUNT
        )
        path = x.consume.durable_consume_path_v1(self.send_root)
        return dict(
            root=self.db,
            account=recovery.ACCOUNT,
            reservation=self.rid,
            head=state["digest"],
            send_root=self.send_root,
            receipt_pin=sha256(path.read_bytes()).hexdigest() if path.exists() else None,
        )

    def body(self):
        return x.budget(**self.params())["body"]

    def timeout(self):
        owner = self

        class Local:
            def post_trade_order(self, **kwargs):
                owner.calls += 1
                body = owner.body()
                assert body["consume"] == "SENT_INITIATED"
                assert body["permit"] == kwargs["permit_id"]
                assert body["held"] == str(owner.held)
                raise TimeoutError("local synthetic port")

        args = dict(
            envelope=self.envelope,
            permit=send._permit(self.envelope),
            store_root=self.send_root,
            transport=Local(),
            handle=send._handle(),
            portfolio_budget_owner=self.owner,
            portfolio_reservation_id=self.rid,
            execution_identity=self.identity,
        )
        with pytest.raises(send.seam.FullCoreEnvelopeBoundSendSeamError, match="UNKNOWN_OUTCOME"):
            send.seam.attempt_envelope_bound_external_effect_send_v1(**args)
        with pytest.raises(send.seam.FullCoreEnvelopeBoundSendSeamError, match="CONSUMED_PERMIT"):
            send.seam.attempt_envelope_bound_external_effect_send_v1(**args)
        assert self.calls == 1

    def observe(self, state, quantity, fault=None, position=None):
        qty = quantity if position is None else position
        sign = "" if self.identity.selected_side.upper() in {"LONG", "ENTER_LONG"} else "-"
        pos = (
            ()
            if qty == "0"
            else (dict(instId=self.identity.native_id, posSide="net", pos=sign + qty),)
        )
        self.host.fetch = recovery._fetch(uid=recovery.ACCOUNT, positions=pos)
        self.host.reconciliation_transport = recovery.ReadPort(
            self.identity, state=state, filled=quantity, fault=fault
        )
        context = self.host.observe_v1({"LANE_1": recovery._bound()})
        self.context = context
        return context.execution_reconciliation[self.rid]


@pytest.fixture
def case(tmp_path):
    c = Case(tmp_path)
    try:
        yield c
    finally:
        c.host.close()


def test_plan_has_no_submit_or_fill(case):
    b = case.body()
    assert b["phases"] == ["RESERVED", "COMMITTED", "PLAN_BOUND"]
    assert b["permit"] is b["attempt"] is b["consume"] is b["outcome"] is None
    r = b["risk"]
    assert r["currency"] == "USDC" and Decimal(r["ceiling"]) == 25
    assert r["contracts"] == "12" and r["lot"] == "1" and r["rounding"] == "ROUNDED_DOWN"
    assert Decimal(b["held"]) == case.held == Decimal(r["amount"])
    assert Decimal(b["history"][-1]["unreserved_notional"]) + case.held == Decimal(r["equity"])


def test_separate_submit_and_permit_barriers(case):
    case.owner.mark_execution_submit_boundary_v1(
        case.rid, case.identity, external_effect_permit=send._permit(case.envelope)
    )
    b = case.body()
    assert b["permit"] and b["attempt"] and b["consume"] is None
    assert b["unconfirmed_contracts"] == "12" and b["remaining_order"] is None
    assert not b["order_reconciled"] and not b["resend_authorized"]
    assert case.owner.release_plan_failure_v1(case.rid).disposition.value == "FAIL_CLOSED"


@pytest.mark.parametrize(
    "kind,quantity,fault,position,matched,complete,release,floor",
    [
        ("live", "0", None, None, True, False, False, "0"),
        ("partially_filled", "5", None, None, True, False, False, "5"),
        ("filled", "12", None, None, True, True, False, "12"),
        ("canceled", "0", None, None, True, True, True, "0"),
        ("canceled", "5", None, None, True, True, False, "5"),
        ("canceled", "0", "foreign-order", None, False, False, False, "0"),
        ("filled", "12", None, "0", False, False, False, "0"),
    ],
)
def test_owner_outcome(case, kind, quantity, fault, position, matched, complete, release, floor):
    case.timeout()
    unknown = case.body()
    assert unknown["unconfirmed_contracts"] == "12" and not unknown["order_reconciled"]
    proof = case.observe(kind, quantity, fault, position)
    expected = case.params()
    case.host.close()
    b = x.budget(**expected)["body"]
    assert proof["matched"] is b["matched"] is matched
    assert b["order_reconciled"] is complete and b["owner_released"] is release
    assert b["confirmed_floor"] == floor and b["attempt"] == unknown["attempt"]
    assert Decimal(b["held"]) == (0 if release else case.held)
    assert b["release_authorized"] is b["slot_change_authorized"] is b["resend_authorized"] is False
    if not matched:
        assert b["outcome"] is None and b["observed_outcome"]
    if kind == "canceled" and matched:
        assert Decimal(b["canceled_unfilled"]) + Decimal(b["confirmed_floor"]) == 12
    if kind == "partially_filled":
        assert b["remaining_order"] == b["unconfirmed_contracts"] == "7"
    assert x.budget(**expected)["body"] == b


def test_confirmed_floor_cannot_be_reset_by_flat_or_learning(case):
    case.timeout()
    case.observe("partially_filled", "5")
    case.observe("canceled", "0")
    result = case.body()
    assert not result["matched"] and result["confirmed_floor"] == "5"
    assert "EXECUTION_CONFIRMED_FILL_QUANTITY_REGRESSED" in result["reasons"]
    assert result["unconfirmed_contracts"] == "7" and result["remaining_order"] is None
    assert Decimal(result["held"]) == case.held
    for extra in ("scope_changed", "local_flat", "learning_complete"):
        with pytest.raises(TypeError):
            x.budget(**case.params(), **{extra: True})
    assert case.owner.cancel_before_external_effect_v1(case.rid).disposition.value == "FAIL_CLOSED"
    assert case.body() == result


def test_fill_progress_and_stale_head(case):
    case.timeout()
    case.observe("partially_filled", "5")
    old = case.params()
    case.observe("filled", "12")
    with pytest.raises(ValueError):
        x.budget(**old)
    b = case.body()
    assert b["order_reconciled"] and b["confirmed_floor"] == "12"
    assert not b["owner_released"] and Decimal(b["held"]) == case.held


@pytest.mark.parametrize("key", ["head", "account", "reservation", "receipt_pin"])
def test_foreign_pin(case, key):
    case.timeout()
    args = case.params()
    args[key] = "a" * 64
    with pytest.raises(ValueError):
        x.budget(**args)


def test_wrong_permit_even_after_repin(case):
    case.timeout()
    path = x.consume.durable_consume_path_v1(case.send_root)
    data = json.loads(path.read_bytes())
    data["permit_id"] = "foreign"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="RECEIPT"):
        case.body()


def test_missing_consume_never_restores_retry(case):
    case.timeout()
    args = case.params()
    x.consume.durable_consume_path_v1(case.send_root).unlink()
    with pytest.raises(ValueError, match="CONSUME"):
        x.budget(**args)
    result = case.body()
    assert result["consume"] is None and not result["resend_authorized"]
    assert Decimal(result["held"]) == case.held


@pytest.mark.parametrize(
    "field", ["settlement_currency", "amount", "lot_size", "rounded_quantity", "account_equity"]
)
def test_wrong_sizing_or_currency(case, field):
    s = x.store.read_latest_budget_revision_read_only_v1(
        case.db, account_identity=recovery.ACCOUNT
    )["state"]
    row = s["reservations"][0]
    binding = deepcopy(s["sizing_bindings"][case.rid])
    if field == "settlement_currency":
        s["capital_scope"][field] = "USDT"
    elif field == "amount":
        row[field] = "24.00"
    elif field == "account_equity":
        binding["applied_input"][field] = "2000"
    else:
        binding["decision"]["canonical_position_sizing"][field] = "3"
    with pytest.raises(ValueError):
        x._sizing(s, row, binding)


def test_invalid_release_or_floor(case):
    case.timeout()
    proof = case.observe("partially_filled", "5")
    for change in (
        dict(reservation_released=True),
        dict(confirmed_filled_qty_floor="2"),
        dict(identity_digest="0" * 64),
    ):
        with pytest.raises(ValueError):
            x._evidence(proof | change, case.identity.identity_digest(), Decimal(0), Decimal(12))


@pytest.mark.parametrize("slot", [1, 3, 4, 0, True])
def test_only_paper(tmp_path, slot):
    with pytest.raises(ValueError, match="SLOT"):
        x.paper(tmp_path.resolve(), slot, manifest_pin="0" * 64, metadata=b"")


def test_archive_pin_before_owner(tmp_path):
    manifest = tmp_path.resolve() / x.archive.MANIFEST_FILENAME
    manifest.write_bytes(b"edited")
    with pytest.raises(ValueError, match="ARCHIVE"):
        x.paper(tmp_path.resolve(), 5, manifest_pin="0" * 64, metadata=b"")
    with (
        x.attribution.gate.offline_test_intake_v1("SHADOW"),
        pytest.raises(ValueError, match="OFFLINE"),
    ):
        x.paper(tmp_path.resolve(), 2, manifest_pin="0" * 64, metadata=b"")


def test_report_cannot_pool_paper():
    packet = x.sealed(
        dict(
            schema=x.VERSION,
            register=x.start.REGISTER,
            authority="NONE",
            paper2="1" * 64,
            paper5="1" * 64,
            execution="2" * 64,
            tests="3" * 64,
            n1="4" * 64,
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        x.project(b"", packet, report_pin=packet["sha256"])


def test_mixed_session_without_consumption_anchor(case):
    case.timeout()
    args = case.params()
    with pytest.raises(ValueError, match="UNPINNED"):
        x.budget(**(args | dict(receipt_pin=None)))


def test_wrong_decision_and_confirmation_class(case):
    case.timeout()
    proof = case.observe("partially_filled", "5")
    proof["decision"]["outcome"] = "CONFIRMED_FILLED"
    with pytest.raises(ValueError, match="OUTCOME"):
        x._evidence(proof, case.identity.identity_digest(), Decimal(0), Decimal(12))


def test_frozen_budget_under_different_decimal_precision(case):
    from decimal import localcontext

    case.timeout()
    reference = case.body()
    with localcontext() as ctx:
        ctx.prec = 7
        assert case.body() == reference
        assert ctx.prec == 7


def test_foreign_lane_recovery_cannot_rotate_active_slot(case):
    from dataclasses import replace

    case.timeout()
    case.observe("partially_filled", "5")
    with pytest.raises(ValueError, match="EXECUTION_RECONCILIATION_UNRESOLVED"):
        case.context.recover_v1(case.owner, None)
    args = case.params()
    case.host.close()
    original = recovery._bound()
    proposed = replace(original, selection_id="different")
    restored = send.Owner(
        durable_root=case.db,
        durable_account_identity=recovery.ACCOUNT,
        durable_mode="recover",
        durable_lane_bindings={"LANE_1": proposed},
    )
    try:
        # Opening the journal is allowed. It restores the original lane under a fence.
        assert restored.budget_state_v1().recovery_required
        state = restored.risk_snapshot_v1()["state"]
        assert state["lane_bindings"]["LANE_1"]["bound"]["selection_id"] == original.selection_id
        assert restored.active_sum_v1() == case.held
        with pytest.raises(ValueError, match="FENCED"):
            restored.inspect_execution_submit_context_v1(case.rid, case.envelope, case.identity)
    finally:
        restored.close()
    b = x.budget(**args)["body"]
    assert Decimal(b["held"]) == case.held and b["confirmed_floor"] == "5"
