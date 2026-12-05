"""Admission of new Slot 3 Demo exposure under the shared slot root."""

from contextlib import ExitStack, contextmanager
import fcntl

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.contract_v1 import ReservationStateV1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import (
    read_latest_budget_revision_read_only_v1,
)


@contextmanager
def prior_session_entry_guard_v1(root, account):
    # Share the scope of the Demo kill switch. Keep check and reservation in
    # one critical section even when two distinct session roots are admitted.
    with exclusive_v1(root.parent / "slot3-demo-entry.lock"), ExitStack() as locks:
        for prior in sorted(root.parent.iterdir()):
            if prior == root or not prior.is_dir():
                continue
            host_lock = prior / "bounded-host.lock"
            budget = prior / "testnet-state/budget-owner/owner"
            if not any(
                p.exists() or p.is_symlink()
                for p in (
                    host_lock,
                    prior / "bounded-host-progress.json",
                    prior / "btc-lane3-testnet.json",
                    budget,
                )
            ):
                continue
            if prior.resolve() != prior:
                raise ValueError(f"BTC_DEMO_PRIOR_SESSION_PATH_INVALID:{prior.name}")
            # Older bounded hosts only know their own session lock. A shared
            # read lock excludes their writer throughout this admission.
            if host_lock.exists() or host_lock.is_symlink():
                if host_lock.is_symlink() or not host_lock.is_file():
                    raise ValueError(f"BTC_DEMO_PRIOR_SESSION_LOCK_INVALID:{prior.name}")
                stream = locks.enter_context(host_lock.open("rb"))
                try:
                    fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise ValueError(f"BTC_DEMO_PRIOR_SESSION_RUNNING:{prior.name}") from exc
            state = read_latest_budget_revision_read_only_v1(budget, account_identity=account)[
                "state"
            ]
            if any(
                ReservationStateV1(row["state"])
                in (
                    ReservationStateV1.REQUESTED,
                    ReservationStateV1.RESERVED,
                    ReservationStateV1.COMMITTED,
                )
                for row in state["reservations"]
            ) or state.get("open_slot_cost_reserves"):
                raise ValueError(f"BTC_DEMO_PRIOR_SESSION_HOLD:{prior.name}")
        yield
