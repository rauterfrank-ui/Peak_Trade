"""Bounded Slot-3 process sequencing; economic and execution owners stay original."""

from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import time
from uuid import uuid4

from src.ops.btc_demo_session_control_v1 import (
    CLOSE_CONFIRMATION_TIMEOUT_SECONDS,
    SLOT3_TESTNET_DURATION_SECONDS,
    ENTRY_PROBE_ACTION,
    SEARCH_SECONDS,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
)
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
    atomic_write_json,
)


SLOT3_EVENT_CONFIG = "btc_demo_bounded_host_preparation.v2"


class Slot3StaleMarkWithBacklogV1(ValueError):
    """A stale public input was durably rejected and another row is pending."""


@dataclass(frozen=True)
class BtcDemoHostStartV1:
    session_id: str
    prepared_config_digest: str
    authorized_at_utc: str
    expires_at_utc: str
    native_id: str
    action: str = "START_BOUNDED_SLOT3_TESTNET"
    lane_id: str = "LANE_3"
    duration_seconds: int = SLOT3_TESTNET_DURATION_SECONDS
    close_open_position_at_end: bool = True
    execution_environment: str = "TESTNET"

    @classmethod
    def from_record_v1(cls, record):
        # A previously issued start without an explicit duration cannot authorize two hours.
        if type(record) is not dict or "duration_seconds" not in record:
            raise ValueError("BTC_DEMO_BOUNDED_START_SCOPE_MISMATCH")
        return cls(**record)

    def digest_v1(self):
        return digest(asdict(self))

    def validate_v1(self, *, config, now_unix, existing_registration=None):
        from src.ops.btc_demo_session_control_v1 import utc_v1
        from src.ops.btc_demo_lane3_v2 import _NATIVE
        from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
        from src.ops.slot3_demo_ranked_binding_v1 import KIND

        from src.ops.slot3_btc_trial_v1 import ACTION, validate_start

        if (
            self.action not in ("START_BOUNDED_SLOT3_TESTNET", ENTRY_PROBE_ACTION, ACTION)
            or self.session_id != config["session_id"]
            or self.prepared_config_digest != digest(config)
            or (self.lane_id, self.execution_environment) != ("LANE_3", "TESTNET")
            or type(self.duration_seconds) is not int
            or (
                existing_registration is None
                and self.duration_seconds != SLOT3_TESTNET_DURATION_SECONDS
            )
            or self.close_open_position_at_end is not True
            or not math.isfinite(now_unix)
        ):
            raise ValueError("BTC_DEMO_BOUNDED_START_SCOPE_MISMATCH")
        pin = config.get("fixed_pin", {})
        validate_start(self, config)
        probe = self.action in (ENTRY_PROBE_ACTION, ACTION)
        if existing_registration is not None and existing_registration.single_signal_probe != probe:
            raise ValueError("BTC_DEMO_BOUNDED_ORIGINAL_START_REQUIRED")
        if probe:
            start = (
                now_unix
                if existing_registration is None
                else utc_v1(existing_registration.started_at_utc).timestamp()
            )
            if (
                config["schema"] != SLOT3_EVENT_CONFIG
                or pin.get("kind") != KIND
                or self.session_id.lower().startswith("slot3-demo-scheduled-")
                or start
                + SEARCH_SECONDS
                + self.duration_seconds
                + CLOSE_CONFIRMATION_TIMEOUT_SECONDS
                >= int(pin["receipt"]["contract"]["expiry"]) / 1000
            ):
                raise ValueError("SLOT3_PROBE_SCOPE")
        expected_native = (
            configured_demo_bound_v1(config).venue_native_id if pin.get("kind") == KIND else _NATIVE
        )
        if self.native_id != expected_native:
            raise ValueError("BTC_DEMO_BOUNDED_START_SCOPE_MISMATCH")
        issued, expires = (
            utc_v1(self.authorized_at_utc).timestamp(),
            utc_v1(self.expires_at_utc).timestamp(),
        )
        if not 0 < expires - issued <= 300:
            raise ValueError("BTC_DEMO_BOUNDED_START_VALIDITY_INVALID")
        if existing_registration is None:
            if not issued <= now_unix < expires:
                raise ValueError("BTC_DEMO_BOUNDED_START_NOT_CURRENT")
        elif (
            existing_registration.duration_seconds != self.duration_seconds
            or existing_registration.operator_start_digest != self.digest_v1()
            or existing_registration.session_id != self.session_id
            or (
                existing_registration.interruptions
                and (
                    config["schema"] != SLOT3_EVENT_CONFIG
                    or "manual_selection" in pin.get("receipt", {})
                    or utc_v1(existing_registration.deadline_utc).timestamp()
                    + CLOSE_CONFIRMATION_TIMEOUT_SECONDS
                    >= int(pin["receipt"]["contract"]["expiry"]) / 1000
                )
            )
        ):
            raise ValueError("BTC_DEMO_BOUNDED_ORIGINAL_START_REQUIRED")


def validate_btc_demo_host_config_v1(config):
    if type(config) is not dict or set(config) != {
        "schema",
        "session_id",
        "testnet_root",
        "repository_sha",
        "account_identity",
        "fixed_pin",
        "entry_budget_policy_path",
        "entry_budget_policy_sha256",
        "signer_service",
        "signer_fields",
        "processing_poll_seconds",
        "close_confirmation_timeout_seconds",
    }:
        raise ValueError("BTC_DEMO_BOUNDED_CONFIG_SHAPE_INVALID")
    if (
        config["schema"] not in {"btc_demo_bounded_host_preparation.v1", SLOT3_EVENT_CONFIG}
        or config["signer_service"] != "PeakTrade-Slot3-Demo-BTC"
        or config["signer_fields"]
        != {"api_key": "api-key", "api_secret": "secret", "passphrase": "passphrase"}
    ):
        raise ValueError("BTC_DEMO_BOUNDED_CONFIG_IDENTITY_INVALID")
    for field in ("session_id", "repository_sha", "account_identity"):
        if (
            type(config[field]) is not str
            or not config[field]
            or config[field] != config[field].strip()
        ):
            raise ValueError("BTC_DEMO_BOUNDED_CONFIG_IDENTITY_INVALID")
    root = Path(config["testnet_root"])
    if (
        not root.is_absolute()
        or root.resolve() != root
        or re.fullmatch(r"[0-9a-f]{40}", config["repository_sha"]) is None
        or type(config["processing_poll_seconds"]) not in (float, int)
        or not math.isfinite(config["processing_poll_seconds"])
        or not 0.2 <= config["processing_poll_seconds"] <= 2
        or config["close_confirmation_timeout_seconds"] != CLOSE_CONFIRMATION_TIMEOUT_SECONDS
    ):
        raise ValueError("BTC_DEMO_BOUNDED_CONFIG_BOUNDS_INVALID")
    return config


def scheduled_interruption_v1(root, registration, head, *, observed_exit=None):
    """One immutable exit per original budget clock. Only the receiver records exits."""
    from src.ops.slot3_testnet_diagnostics_v1 import archive
    from src.ops.btc_demo_session_control_v1 import utc_v1

    if not re.fullmatch(r"slot3-demo-scheduled-[1-9][0-9]*", registration.session_id):
        return None
    folder = root / "scheduled-recovery"
    path = folder / f"exit-{len(registration.interruptions)}.json"
    expected = dict(
        registration=registration.digest_v1(), clock=registration.clock_digest, head=head
    )
    if not path.exists() and not path.is_symlink():
        if observed_exit is None or observed_exit >= utc_v1(registration.deadline_utc).timestamp():
            return None
        require_nonlive_write_paths_v1(path)
        archive.directory(folder)
        archive.publish(
            path, dict(expected, at=datetime.fromtimestamp(observed_exit, timezone.utc).isoformat())
        )
    archive.directory(folder)
    proof = archive.read(path)
    last = (
        registration.interruptions[-1][1]
        if registration.interruptions
        else registration.started_at_utc
    )
    if (
        proof != dict(expected, at=proof["at"])
        or root.name != registration.session_id
        or not utc_v1(last) <= utc_v1(proof["at"]) < utc_v1(registration.deadline_utc)
    ):
        raise ValueError("SLOT3_INTERRUPTION_UNPROVEN")
    return proof


def run_btc_demo_bounded_host_v1(*, runtime, operator_start, clock=time.time, sleep=time.sleep):
    """Run only an explicit start; timeout or unknown evidence retains custody.

    The registered active time fixes the deadline. A separate bounded tail only
    closes/reconciles; it never extends the window for entries or reversals.
    """
    from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1

    if type(runtime) is not BtcDemoRuntimeV1 or type(operator_start) is not BtcDemoHostStartV1:
        raise ValueError("BTC_DEMO_ORIGINAL_BOUNDED_RUNTIME_REQUIRED")
    from src.ops.btc_demo_kill_switch_v1 import require_active_demo_gate_v1, slot3_demo_gate_v1

    config = validate_btc_demo_host_config_v1(runtime.config)

    with slot3_demo_gate_v1(config) as path:
        require_active_demo_gate_v1(path)
        with exclusive_v1(path.parent / "bounded-slot-host.lock"):
            return _run_bound_v1(runtime, operator_start, config, clock, sleep)


def _run_bound_v1(runtime, operator_start, config, clock, sleep):
    from src.ops.btc_demo_prior_session_v1 import prior_session_entry_guard_v1
    from src.ops.slot3_demo_observation_v1 import observation_writer_v1

    root = Path(config["testnet_root"])
    require_nonlive_write_paths_v1(root)
    if not (root / "testnet-state/budget-owner/owner/reservations.sqlite3").is_file():
        operator_start.validate_v1(config=config, now_unix=clock())
        with prior_session_entry_guard_v1(root, config["account_identity"]):
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_v1(root / "bounded-host.lock"), ExitStack() as lifecycle:
        registration = runtime.start_or_recover_v1(operator_start=operator_start)
        operator_start.validate_v1(
            config=config, now_unix=clock(), existing_registration=registration
        )
        receipt = root / "bounded-host-progress.json"
        previous = None

        def save(status, *, detail=None, result=None, losses_only=False):
            nonlocal previous
            if writer is not None and status in {
                "CONFIRMED_CLOSED",
                "CONFIRMED_NO_ENTRY",
                "CLOSE_UNCONFIRMED_HOLD_RETAINED",
            }:
                # Close and reconciliation are over. Publish the final receipt
                # only after the diagnostic batch has completed.
                writer.pending.join()
            losses = writer.take_losses() if writer is not None else {}
            if losses_only and not losses:
                return
            row = dict(
                schema="btc_demo_bounded_host_progress.v1",
                session_id=config["session_id"],
                registration_digest=registration.digest_v1(),
                operator_start_digest=operator_start.digest_v1(),
                status=status,
                observed_at_utc=datetime.fromtimestamp(clock(), timezone.utc).isoformat(),
                detail=detail,
                result=result,
            )
            if losses:
                row["observation_losses"] = losses
            if losses_only:
                # Preserve the last diagnostic gap across an orderly interruption.
                # Do not replace trading progress or mask the original exception.
                try:
                    atomic_write_json(
                        path=root / "host-events" / (uuid4().hex + ".json"), payload=row
                    )
                except OSError:
                    for key, count in losses.items():
                        runtime._projection_losses.extend([key] * count)
                return
            atomic_write_json(path=receipt, payload=row)
            atomic_write_json(path=root / "host-events" / (uuid4().hex + ".json"), payload=row)
            previous = row
            return row

        if receipt.exists():
            retained = json.loads(receipt.read_bytes())
            if (retained.get("registration_digest"), retained.get("operator_start_digest")) != (
                registration.digest_v1(),
                operator_start.digest_v1(),
            ):
                raise ValueError("BTC_DEMO_BOUNDED_HOST_START_CHANGED")
        from src.ops.btc_demo_session_pending_v1 import ENDED_PENDING, pending_session_result_v1

        control = runtime.owner._bounded_demo_session_control
        if control["phase"] == ENDED_PENDING:
            if not receipt.is_file() or retained != control["pending_end_receipt"]["host_progress"]:
                raise ValueError("BTC_DEMO_PENDING_END_RECEIPT_CHANGED")
            return pending_session_result_v1(runtime.owner)
        if (
            config["schema"] == SLOT3_EVENT_CONFIG
            and re.fullmatch(r"slot3-demo-scheduled-[1-9][0-9]*", registration.session_id)
            and "manual_selection" not in config["fixed_pin"].get("receipt", {})
            and runtime.owner._bounded_demo_session_control["phase"] == "RUNNING"
        ):
            from src.ops.btc_demo_session_control_v1 import _resume_scheduled_clock_v1

            proof = scheduled_interruption_v1(root, registration, runtime.owner._store.head)
            if proof is not None:
                if receipt.exists() and (
                    retained["status"]
                    in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY", "CLOSE_UNCONFIRMED_HOLD_RETAINED"}
                    or datetime.fromisoformat(retained["observed_at_utc"])
                    > datetime.fromisoformat(proof["at"])
                ):
                    raise ValueError("SLOT3_RECOVERY_PROGRESS_CHANGED")
                registration = _resume_scheduled_clock_v1(
                    runtime.owner,
                    registration,
                    proof,
                    datetime.fromtimestamp(clock(), timezone.utc).isoformat(),
                    int(config["fixed_pin"]["receipt"]["contract"]["expiry"]),
                )
                runtime.registration = runtime.post_owner.registration = registration
        deadline = datetime.fromisoformat(registration.deadline_utc).timestamp()
        writer = None
        if runtime._event_clock:
            # ExitStack drains the writer before publishing any residual losses,
            # while the original host lock is still held.
            lifecycle.callback(save, "OBSERVATION_INCOMPLETE", losses_only=True)
            writer = lifecycle.enter_context(observation_writer_v1(runtime))
        while clock() < deadline:
            started = clock()
            next_mark_ready = False
            try:
                result = runtime.step_v1()
                save(result["status"], result=result)
            except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
                next_mark_ready = type(exc) is Slot3StaleMarkWithBacklogV1
                # The original state decides what can be retried. No grant,
                # hold, cursor, quantity or budget is reset on this path.
                save(
                    "WAITING_FOR_ORIGINAL_INPUT_OR_RECONCILIATION",
                    detail=type(exc).__name__ + ":" + str(exc),
                )
            if registration.single_signal_probe and registration != runtime.registration:
                updated = runtime.registration
                if (
                    registration.first_booking_utc is not None
                    or not updated.first_booking_utc
                    or updated.digest_v1() != registration.digest_v1()
                ):
                    raise ValueError("SLOT3_PROBE_CLOCK")
                registration = updated
                deadline = datetime.fromisoformat(registration.deadline_utc).timestamp()
            now = clock()
            if not math.isfinite(now) or now < started:
                raise ValueError("BTC_DEMO_BOUNDED_HOST_CLOCK_REVERSED")
            if now < deadline and not (
                config["schema"] == SLOT3_EVENT_CONFIG
                and runtime.occupied_stream_ready_v1()
                and (
                    next_mark_ready
                    or previous["status"]
                    in {"OCCUPIED", "WAITING_FOR_DEMO_MARK", "AWAITING_CONFIRMED_NET_REVERSAL"}
                )
            ):
                sleep(min(config["processing_poll_seconds"], deadline - now))
        save("CLOSING_SESSION")
        while clock() < deadline + config["close_confirmation_timeout_seconds"]:
            started = clock()
            try:
                result = runtime.finish_v1()
                if result["status"] in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY"}:
                    return save(result["status"], result=result)
                save("AWAITING_CONFIRMED_CLOSE", result=result)
            except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
                save("AWAITING_CONFIRMED_CLOSE", detail=type(exc).__name__ + ":" + str(exc))
            now = clock()
            if not math.isfinite(now) or now < started:
                raise ValueError("BTC_DEMO_BOUNDED_HOST_CLOCK_REVERSED")
            remaining = deadline + config["close_confirmation_timeout_seconds"] - now
            if remaining > 0:
                sleep(min(config["processing_poll_seconds"], remaining))
        return save(
            "CLOSE_UNCONFIRMED_HOLD_RETAINED",
            detail=None if previous is None else previous.get("detail"),
        )
