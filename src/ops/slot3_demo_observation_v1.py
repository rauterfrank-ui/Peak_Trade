"""Read-only projections and local timing of Slot 3 Demo decisions."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from hashlib import sha256
import json
from queue import Full, Queue
from threading import Lock, Thread
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.btc_demo_bounded_host_v1 import atomic_write_json
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
    restore_layered_core_episode_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
    SNAPSHOT_FILENAME,
)


_STEP = ContextVar("slot3_demo_observation_step", default=None)


class _ProjectionWriter:
    """One bounded FIFO per host. Only detached diagnostic copies reach this worker."""

    def __init__(self):
        self.pending = Queue(maxsize=64)
        self.lock = Lock()
        self.losses = Counter()
        self.worker = Thread(target=self._run, name="slot3-demo-observations")

    def lost(self, stage):
        with self.lock:
            self.losses[stage] += 1

    def take_losses(self):
        with self.lock:
            losses, self.losses = self.losses, Counter()
            return dict(losses)

    def submit(self, batch):
        try:
            self.pending.put_nowait(batch)
        except Full:
            for stage, *_ in batch:
                self.lost(stage)

    def _run(self):
        while True:
            batch = self.pending.get()
            try:
                if batch is None:
                    return
                _persist(batch, self.lost)
            finally:
                self.pending.task_done()


@contextmanager
def observation_writer_v1(runtime):
    if not runtime._event_clock:
        yield None
        return
    writer = _ProjectionWriter()
    writer.losses.update(runtime._projection_losses)
    writer.worker.start()
    runtime._projection_losses.clear()
    runtime._projection_writer = writer
    try:
        yield writer
    finally:
        runtime._projection_writer = None
        writer.pending.put(None)
        writer.worker.join()


def _persist(batch, lost):
    for stage, path, value, replace in batch:
        try:
            if replace:
                atomic_write_json(path=path, payload=value)
            else:
                immutable_json_v1(path, value)
        except Exception:
            # Only the optional copy is in this exception boundary. Never retry
            # the host step and never copy exception text into the projection.
            lost(stage)


def after_step_v1(step):
    """Take times inline, release writes only after the original step (also on unwind)."""

    @wraps(step)
    def run(runtime, *args, **kwargs):
        if not runtime._event_clock:
            return step(runtime, *args, **kwargs)
        batch = []
        token = _STEP.set((runtime, batch))
        try:
            return step(runtime, *args, **kwargs)
        finally:
            _STEP.reset(token)
            if batch:
                writer = runtime._projection_writer
                if writer is None:
                    # Individual offline steps have no bounded host lifecycle.
                    _persist(batch, runtime._projection_losses.append)
                else:
                    writer.submit(batch)

    return run


def _project(runtime, stage, path, value, *, replace=False):
    current = _STEP.get()
    item = (stage, path, deepcopy(value), replace)
    if current is not None and current[0] is runtime:
        current[1].append(item)
    elif runtime._projection_writer is not None:
        # A fills GET can finish on a different thread from the host.
        runtime._projection_writer.submit([item])
    else:
        _persist([item], runtime._projection_losses.append)


def _loss_key(runtime, stage, details):
    if stage == "reversal_plan_bound":
        # A recovered, unsent plan has the same envelope, cycle and signal.
        # Only the clock of the process that observed it distinguishes the attempts.
        binding = dict(
            registration_digest=runtime.registration.digest_v1(),
            process_clock=runtime._observation_clock_id,
            envelope=details["envelope"],
            cycle=details["cycle"],
            signal=canonical_digest_v1(details["signal"]),
        )
        return stage + ":" + canonical_digest_v1(binding)
    return stage


def note_plan_v1(runtime, stage, **details):
    try:
        record_stage_v1(runtime, stage, **details)
    except OSError:
        key = _loss_key(runtime, stage, details)
        writer = runtime._projection_writer
        if writer is None:
            runtime._projection_losses.append(key)
        else:
            writer.lost(key)


def record_stage_v1(runtime, stage, **details):
    row = dict(
        session=runtime.registration.session_id,
        registration_digest=runtime.registration.digest_v1(),
        lane="LANE_3",
        environment="TESTNET",
        instrument=runtime.bound.venue_native_id,
        selection_digest=runtime.bound.selection_integrity_digest,
        stage=stage,
        process_clock=runtime._observation_clock_id,
        observed_unix=runtime.clock(),
        monotonic_ns=time.monotonic_ns(),
        **details,
    )
    root = runtime.root / "slot3-observations"
    path = root / "events" / (uuid4().hex + ".json")
    if stage == "rejected_mark" and "cycle" not in details:
        # This receipt is required before advancing the original inbox.
        immutable_json_v1(path, row)
    else:
        _project(runtime, _loss_key(runtime, stage, details), path, row)
    if stage == "rejected_mark":
        _project(
            runtime,
            "mark_view",
            root / "last-rejection.json",
            {"body": row, "sha256": canonical_digest_v1(row)},
            replace=True,
        )
    return row


@contextmanager
def measure_occupied_v1(runtime):
    """Keep both passive observations local to one synchronous, occupied demo cycle."""
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
        SLOT3_TESTNET_L10_V1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
        SLOT3_TESTNET_NET_ORDER_V1,
    )

    reg = runtime.registration
    if not runtime._event_clock or (reg.execution_environment, reg.lane_id, reg.instrument_id) != (
        "TESTNET",
        "LANE_3",
        runtime.bound.instrument_id,
    ):
        yield None
        return
    samples = dict(l10=[], net_order=[])
    first = SLOT3_TESTNET_L10_V1.set((reg.instrument_id, samples["l10"]))
    try:
        second = SLOT3_TESTNET_NET_ORDER_V1.set((reg.instrument_id, samples["net_order"]))
        try:
            yield samples
        finally:
            SLOT3_TESTNET_NET_ORDER_V1.reset(second)
    finally:
        SLOT3_TESTNET_L10_V1.reset(first)


def publish_mark_v1(
    runtime,
    observation,
    *,
    source_hash,
    status,
    card_version=None,
    occupied=False,
    source_family="demo_rest_mark",
    book_hash=None,
    source_ref=None,
    reasons=(),
    accepted=True,
    timing=None,
):
    raw = observation.mark_price_payload["data"]
    if len(raw) != 1 or raw[0]["instId"] != runtime.bound.venue_native_id:
        raise ValueError("SLOT3_VIEW_MARK_IDENTITY")
    observations = runtime.root / "slot3-observations"
    if occupied:
        frame = json.loads((observations / "stream/sources" / (source_hash + ".json")).read_bytes())
        original = frame["raw"].encode()
        matches = (
            raw[0] in json.loads(original)["data"]
            and source_hash == observation.mark_price_payload["slot3_demo_ws"]["source_sha256"]
        )
    elif card_version:
        folder = runtime.root / "instrument-cards/LANE_3/versions" / card_version
        card = json.loads((folder / "market.json").read_bytes())
        body = card["body"]
        original = bytes.fromhex(body["sources"]["mark"]["original_hex"])
        matches = (
            card["sha256"] == canonical_digest_v1(body)
            and body["version"] == card_version
            and body["session_id"] == runtime.registration.session_id
            and body["registration_digest"] == runtime.registration.digest_v1()
            and body["cycle_id"] == observation.cycle_id
            and json.loads(original) == observation.mark_price_payload
        )
    else:
        return record_stage_v1(
            runtime,
            "rejected_mark",
            stage_owner="entry",
            reason=status,
            cycle=observation.cycle_id,
            source_sha256=source_hash,
        )
    if not matches or sha256(original).hexdigest() != source_hash:
        raise ValueError("SLOT3_VIEW_ORIGINAL_MARK_MISMATCH")
    mark = raw[0]
    event = int(mark["ts"]) / 1000
    received = datetime.fromisoformat(
        observation.mark_acquired_at_utc.replace("Z", "+00:00")
    ).timestamp()
    current = float(mark["markPx"])
    provenance = canonical_digest_v1(observation.mark_price_payload)
    scope = None
    if (runtime.cursor / SNAPSHOT_FILENAME).is_file():
        episode = restore_layered_core_episode_v1(
            runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
        )
        scope = dict(
            snapshot_id=episode.snapshot_id,
            regime=episode.regime.value,
            l5_basis=episode.nullline.nullline_price,
            running_reference=episode.running_reference.reference_price_r_t,
            distance=episode.scope.d_t if episode.scope else None,
        )
        if occupied:
            stored = read_occupied_scope_mark_snapshot_v1(runtime.cursor)
            if stored is not None:
                evidence = stored["mark"]
                if (evidence["event_unix"], evidence["mark_payload_sha256"]) == (event, provenance):
                    scope.update(
                        counter_move=evidence["counter_move"],
                        switched=evidence["switch_condition_met"],
                        regime_before=evidence["regime_pre"],
                        scope_cycle=evidence["cycle_id"],
                        position_episode=evidence["position_episode_id"],
                    )
                else:
                    # This event was rejected upstream. The stored scope has a different event parent.
                    scope = None
            else:
                scope = None
    if occupied:
        accepted = scope is not None
    if not accepted:
        scope = None
    row = record_stage_v1(
        runtime,
        "mark_review",
        cycle=observation.cycle_id,
        status=status,
        accepted=accepted,
        reasons=list(reasons),
        card_version=card_version,
        source_family=source_family,
        source_sha256=source_hash,
        source_ref=source_ref,
        book_sha256=book_hash,
        normalized_sha256=provenance,
        mark=current,
        event_unix=event,
        received_unix=received,
        scope=scope,
        **({"timing": timing} if timing is not None else {}),
    )
    view = {"body": row, "sha256": canonical_digest_v1(row)}
    _project(runtime, "mark_view", observations / "latest.json", view, replace=True)
    if accepted:
        _project(runtime, "mark_view", observations / "last-valid.json", view, replace=True)
    else:
        record_stage_v1(
            runtime,
            "rejected_mark",
            stage_owner="occupied_scope" if occupied else "entry",
            reason=list(reasons) or [status],
            cycle=observation.cycle_id,
            source_sha256=source_hash,
        )
    return row


def read_slot3_mark_view_v1(root: Path, *, now: float):
    profile = json.loads((root / "btc-lane3-testnet.json").read_bytes())
    if (
        not root.is_absolute()
        or root.resolve() != root
        or profile["roots"]["lane"] != str(root / "testnet-state/LANE_3")
        or profile["lane"] != "LANE_3"
        or profile["environment"] != "TESTNET"
    ):
        raise ValueError("SLOT3_VIEW_STATE_ROOT_MISMATCH")
    progress = json.loads((root / "bounded-host-progress.json").read_bytes())

    def read(name):
        path = root / "slot3-observations" / name
        if not path.is_file():
            return None
        record = json.loads(path.read_bytes())
        row = record["body"]
        if (
            record["sha256"] != canonical_digest_v1(row)
            or row["session"] != progress["session_id"]
            or row["registration_digest"] != progress["registration_digest"]
            or row["lane"] != profile["lane"]
            or row["lane"] != "LANE_3"
            or row["environment"] != profile["environment"]
            or row["environment"] != "TESTNET"
            or row["instrument"] != profile["instrument"]
            or (
                "selection_digest" in profile
                and row["selection_digest"] != profile["selection_digest"]
            )
        ):
            raise ValueError("SLOT3_VIEW_ORIGIN_MISMATCH")
        if "event_unix" in row:
            age = now - row["event_unix"]
            verdict = classify_live_mark_price_freshness_v1(age_seconds=age)
            row = dict(row, age_seconds=age, fresh=verdict.publishable, age_reason=verdict.reason)
        return row

    return dict(
        read("latest.json") or {},
        last_valid=read("last-valid.json"),
        last_rejection=read("last-rejection.json"),
        stream_notice=read("stream/latest-notice.json"),
        host_status=progress["status"],
        host_detail=progress["detail"],
    )


@contextmanager
def observe_post_v1(runtime, context):
    """Time the original opener without touching its request, response or safety checks."""
    if not runtime._event_clock:
        yield runtime.post_opener
        return
    from urllib.request import build_opener, ProxyHandler
    from src.ops.full_core_live_path_composition_root_v1.full_core_productive_http_post_transport_v1 import (
        _RejectOrderRedirectsV1,
    )

    envelope = context.envelope
    binding = dict(
        registration=runtime.registration.digest_v1(),
        instrument=runtime.bound.venue_native_id,
        envelope=envelope.envelope_digest,
        client_order_id=envelope.client_order_id,
    )
    _project(
        runtime,
        "order_binding",
        runtime.root / "slot3-observations/plans" / (envelope.envelope_digest + ".json"),
        {"body": binding, "sha256": canonical_digest_v1(binding)},
    )
    runtime._observed_order_ids.add(envelope.client_order_id)
    times = {}

    class TimedOpener:
        def __init__(self):
            self.original = (
                runtime.post_opener()
                if runtime.post_opener is not None
                else build_opener(ProxyHandler({}), _RejectOrderRedirectsV1())
            )

        @contextmanager
        def open(self, request, *, timeout):
            times["socket_call_monotonic_ns"] = time.monotonic_ns()
            try:
                with self.original.open(request, timeout=timeout) as response:
                    yield response
                times["response_read_end_monotonic_ns"] = time.monotonic_ns()
            finally:
                times["transport_end_monotonic_ns"] = time.monotonic_ns()

    try:
        yield TimedOpener
    except Exception as exc:
        record_stage_v1(
            runtime,
            "post_interrupted",
            envelope=context.envelope.envelope_digest,
            reason=type(exc).__name__,
            **times,
        )
        raise
    else:
        record_transport_v1(runtime, context, times=times)


def record_transport_v1(runtime, context, *, times):
    from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
        load_external_effect_durable_consume_v1,
    )

    root = context.store_root_v1()
    raw = load_external_effect_durable_consume_v1(store_root=root)["record"]
    envelope = context.envelope
    if not raw or raw["envelope_digest"] != envelope.envelope_digest:
        raise ValueError("SLOT3_TIMING_SEND_IDENTITY")
    outcome = raw["outcome"]
    entry = root / "post-result.json"
    if entry.is_file():
        source = json.loads(entry.read_bytes())
        if (source["envelope_digest"], source["permit_id"], source["client_order_id"]) != (
            envelope.envelope_digest,
            raw["permit_id"],
            envelope.client_order_id,
        ):
            raise ValueError("SLOT3_TIMING_ENTRY_ACK_IDENTITY")
        outcome = source["classification"]["classification"]
    return record_stage_v1(
        runtime,
        "transport_readback",
        envelope=envelope.envelope_digest,
        client_order_id=envelope.client_order_id,
        permit=raw["permit_id"],
        outcome=outcome,
        socket_boundary_utc=raw.get("transport_attempt", {}).get("socket_boundary_at_utc"),
        transport_completed_utc=raw.get("completed_at_utc"),
        send_sha256=canonical_digest_v1(raw),
        **times,
    )


def _fill_timing_v1(runtime, gets, client_id):
    (fills_get,) = [x for x in gets if x["endpoint"].split("?")[0] == "/api/v5/trade/fills"]
    raw = fills_get["body"].encode()
    if sha256(raw).hexdigest() != fills_get["body_sha256"]:
        raise ValueError("SLOT3_TIMING_FILL_SOURCE")
    fills = [
        r
        for r in json.loads(raw)["data"]
        if r.get("instId") == runtime.bound.venue_native_id and r.get("clOrdId") == client_id
    ]
    if (
        not fills
        or len({r["tradeId"] for r in fills}) != len(fills)
        or len({r["ordId"] for r in fills}) != 1
    ):
        raise ValueError("SLOT3_TIMING_FILL_IDENTITY")
    fills.sort(key=lambda r: (int(r["fillTime"]), r["tradeId"]))
    return dict(
        order_id=fills[0]["ordId"],
        client_order_id=client_id,
        fills_sha256=fills_get["body_sha256"],
        first_fill_ms=int(fills[0]["fillTime"]),
        full_fill_ms=int(fills[-1]["fillTime"]),
        reconciliation_utc=fills_get["acquired_at"],
        fills=[
            {
                k: r.get(k)
                for k in ("tradeId", "fillTime", "fillSz", "fillPx", "side", "fee", "feeCcy")
            }
            for r in fills
        ],
        booking_observed_unix=runtime.clock(),
        booking_observed_monotonic_ns=time.monotonic_ns(),
        booking_process_clock=runtime._observation_clock_id,
    )


def record_reversal_booking_v1(runtime, booking):
    from src.ops.execution_reconciliation_proof_store_v1 import (
        require_booked_net_reversal_readback_v1,
    )

    envelope = booking["envelope_digest"]
    target = runtime.root / "slot3-observations/bookings" / (envelope + ".json")
    if target.is_file():
        previous = json.loads(target.read_bytes())
        if (
            previous["booking"] != booking["booking_digest"]
            or previous["registration"] != runtime.registration.digest_v1()
        ):
            raise ValueError("SLOT3_TIMING_BOOKING_CHANGED")
        return
    # A later poll can reach the same confirmed booking before the worker.
    # This cache suppresses duplicate diagnostic copies only.
    if envelope in runtime._projected_bookings:
        if runtime._projected_bookings[envelope] != booking["booking_digest"]:
            raise ValueError("SLOT3_TIMING_BOOKING_CHANGED")
        return
    require_booked_net_reversal_readback_v1(root=runtime.proof_root, booking=booking)
    path = runtime.proof_root / ("net-reversal-" + booking["settlement_digest"] + ".json")
    proof = json.loads(path.read_bytes())["record"]
    timing = _fill_timing_v1(runtime, proof["gets"], booking["client_order_id"])
    if timing["order_id"] != booking["venue_order_id"]:
        raise ValueError("SLOT3_TIMING_BOOKED_ORDER_MISMATCH")
    row = dict(
        kind="reversal",
        envelope=envelope,
        booking=booking["booking_digest"],
        original=booking["settlement_digest"],
        registration=runtime.registration.digest_v1(),
        position_contracts=booking["position_contracts"],
        **timing,
    )
    runtime._projected_bookings[envelope] = booking["booking_digest"]
    _project(runtime, "booking_copy", target, row)
    record_stage_v1(runtime, "booking_readback", **row)


def restore_observed_orders_v1(runtime):
    orders = set()
    for path in (runtime.root / "slot3-observations/plans").glob("*.json"):
        wrapped = json.loads(path.read_bytes())
        row = wrapped["body"]
        if (
            row["registration"] != runtime.registration.digest_v1()
            or row["instrument"] != runtime.bound.venue_native_id
            or path.stem != row["envelope"]
            or wrapped["sha256"] != canonical_digest_v1(row)
        ):
            raise ValueError("SLOT3_TIMING_PLAN_READBACK_INVALID")
        orders.add(row["client_order_id"])
    return orders


def observe_fills_get_v1(runtime, *, result, body):
    if (
        result.endpoint.split("?")[0] != "/api/v5/trade/fills"
        or result.http_status != 200
        or not body
    ):
        return
    rows = [
        dict(
            order_id=r.get("ordId"),
            client_order_id=r.get("clOrdId"),
            trade_id=r.get("tradeId"),
            fill_time_ms=r.get("fillTime"),
            native_size=r.get("fillSz"),
        )
        for r in result.payload.get("data", [])
        if r.get("instId") == runtime.bound.venue_native_id
        and r.get("clOrdId") in runtime._observed_order_ids
    ]
    if rows:
        record_stage_v1(
            runtime,
            "fills_get_received",
            source_sha256=result.body_sha256,
            cycle=result.pretrade_decision_id,
            received_utc=result.acquired_at_utc,
            fills=rows,
        )


def record_entry_booking_v1(runtime, proof, rid):
    from src.ops.execution_reconciliation_proof_store_v1 import (
        read_authenticated_execution_reconciliation_source_v1,
    )

    envelope = runtime.owner.execution_links_v1()[rid]["envelope"]["envelope_digest"]
    target = runtime.root / "slot3-observations/bookings" / (envelope + ".json")
    if envelope in runtime._projected_bookings or target.is_file():
        return
    root = runtime.owner._store.root
    verified = read_authenticated_execution_reconciliation_source_v1(
        root=runtime.proof_root,
        budget_owner_root=root,
        account=runtime.registration.account_identity,
        session_id=runtime.registration.session_id,
        reservation_id=rid,
        revision_ref=proof.revision_ref,
    )
    if verified.proof != proof or verified.identity.envelope_digest != envelope:
        raise ValueError("SLOT3_ENTRY_BOOKING_ORIGIN")
    row = dict(
        **_fill_timing_v1(
            runtime,
            json.loads((runtime.proof_root / (proof.revision_ref[1] + ".json")).read_bytes())[
                "record"
            ]["gets"],
            verified.identity.clordid,
        ),
        kind="entry",
        envelope=envelope,
        registration=runtime.registration.digest_v1(),
        reservation=rid,
        revision=proof.revision_ref,
        snapshot_digest=proof.snapshot_digest,
        source_hashes=[s.body_sha256 for s in proof.gets],
    )
    runtime._projected_bookings[envelope] = proof.snapshot_digest
    _project(runtime, "booking_copy", target, row)
    record_stage_v1(runtime, "entry_booking_readback", **row)


def record_close_booking_v1(runtime, receipt):
    from src.ops.btc_demo_session_close_reconciliation_v1 import validate_close_receipt_v1

    envelope = receipt["close_envelope_digest"]
    target = runtime.root / "slot3-observations/bookings" / (envelope + ".json")
    if envelope in runtime._projected_bookings or target.is_file():
        return
    if receipt != validate_close_receipt_v1(
        runtime.owner, runtime.owner._bounded_demo_session_control
    ):
        raise ValueError("SLOT3_CLOSE_BOOKING_ORIGIN")
    from src.ops.btc_demo_session_close_v1 import close_root_v1

    control = runtime.owner._bounded_demo_session_control
    packet = json.loads(
        (
            close_root_v1(runtime.owner, runtime.registration) / "confirmed-close-originals.json"
        ).read_bytes()
    )
    row = dict(
        **_fill_timing_v1(
            runtime, packet["gets"], control["close_plan"]["envelope"]["client_order_id"]
        ),
        kind="close",
        envelope=envelope,
        registration=runtime.registration.digest_v1(),
        reservation=receipt["reservation_id"],
        settlement=receipt["settlement_digest"],
        source_sha256=receipt["proof_digest"],
        confirmed_utc=receipt["confirmed_at_utc"],
    )
    runtime._projected_bookings[envelope] = receipt["settlement_digest"]
    _project(runtime, "booking_copy", target, row)
    record_stage_v1(runtime, "close_booking_readback", **row)
