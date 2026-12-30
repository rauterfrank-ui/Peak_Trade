#!/usr/bin/env python3
"""Probe or explicitly run one configured, isolated XPERP Paper slot."""

from __future__ import annotations

import argparse
from decimal import Decimal, DecimalException
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import partial
from hashlib import sha256
import json
import os
from math import isfinite
from pathlib import Path
import subprocess
import sys
from time import monotonic, perf_counter_ns, sleep, time
from src.ops import independent_paper_clock_v1 as booking
from uuid import uuid4

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.ops.nonlive_write_paths_v1 import paper_write_paths_v1, require_nonlive_write_paths_v1  # noqa: E402
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (  # noqa: E402
    collect_bound_paper_liquidity_v1,
    collect_public_paper_sources_v1,
    retain_public_paper_sources_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_reversal_v1 import (  # noqa: E402
    ranked_book_required_v1,
)
from src.ops.nonlive_mark_timing_v1 import observe_nonlive_mark_v1  # noqa: E402
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import (  # noqa: E402
    seal_xperp_paper_archive_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (  # noqa: E402
    ZkpPaperContinuationV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1  # noqa: E402
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    standalone_paper_rules_v1,  # noqa: E402
    IRYS_PAPER_SLOT,
    PAPER_ALLOCATION_USDC,
    PAPER_FEE_RATE,
    UP_PAPER_SLOT,
    UP_PAPER_ARCHIVED_SLOT2,
    ZKP_PAPER_SLOT,
    bind_zkp_paper_market_v1,
    collect_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (  # noqa: E402
    canonical_bytes_v1,
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (  # noqa: E402
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (  # noqa: E402
    CAPABILITY_ID,
    EVIDENCE_FILENAME,
    MANIFEST_FILENAME,
    SCHEMA_VERSION,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1  # noqa: E402
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1  # noqa: E402
from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1  # noqa: E402

from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import (
    INITIAL_ASSIGNMENT_POLICY,
)  # noqa: E402

_CARD_ENTRY_NATIVE_IDS = (UP_PAPER_SLOT.native_id, "OL-USD_UM_XPERP-310912")
_POLL_SECONDS = 5
_ACTIVE_POLL_PERIOD_SECONDS = 0.2


def _requires_entry_card(slot, assignment, root):
    if slot.native_id in _CARD_ENTRY_NATIVE_IDS:
        return True
    if assignment is None or slot.lane_id not in ("LANE_2", "LANE_5"):
        return False
    profile = json.loads((root / "paper-profile.json").read_bytes())
    return profile.get("ranked_config", {}).get("assignment_policy") == INITIAL_ASSIGNMENT_POLICY


def _next_poll_delay(slot, *, captured, elapsed, occupied=False):
    if ranked_book_required_v1(slot):
        # Two independent readers share IP quotas for tiers and index tickers.
        # Pace complete acquisitions start-to-start, without a post-error sleep.
        if elapsed is None:
            return 0.0
        return max(0.0, (0.7 if captured else 0.9) - elapsed)
    if elapsed is None and (occupied or slot.native_id in _CARD_ENTRY_NATIVE_IDS):
        return 0.0  # Read the first post-restart market immediately.
    if occupied or (standalone_paper_rules_v1(slot) and slot.native_id == UP_PAPER_SLOT.native_id):
        # Start-to-start pacing. Acquisition and the decision already consume part of the period.
        if captured:
            return max(0.0, _ACTIVE_POLL_PERIOD_SECONDS - elapsed)
    return _POLL_SECONDS


def _isolated_root(path):
    if (
        not path.is_absolute()
        or path != path.resolve()
        or not path.parent.is_dir()
        or path.is_relative_to(REPO)
        or path.is_relative_to(Path.home() / ".local/state/peak_trade/deployments")
    ):
        raise ValueError("ZKP_PAPER_ISOLATED_PATH_REQUIRED")
    return path


def _new_root(path):
    if _isolated_root(path).exists():
        raise ValueError("ZKP_PAPER_NEW_ISOLATED_PATH_REQUIRED")
    return path


def _read_paper_slot(path, *, resume=False):
    return _paper_slot_from_config(json.loads(path.read_bytes()), resume=resume)


def _paper_slot_from_config(config, *, resume=False):
    # Historical local preparations used environment=PAPER. Preserve their
    # original files; accept only this explicit equivalent declaration.
    surface = config.get("surface")
    if surface is None and config.get("environment") == "PAPER":
        surface = "PAPER_EXCHANGE"
    if "environment" in config and config["environment"] != "PAPER":
        raise ValueError("PAPER_SLOT_ENVIRONMENT_MISMATCH")
    if "n5_source" in config:
        from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1

        return read_ranked_paper_slot_v1(config)[1]
    slot = IRYS_PAPER_SLOT if config["lane"] == IRYS_PAPER_SLOT.lane_id else UP_PAPER_SLOT
    if resume and config["lane"] == UP_PAPER_ARCHIVED_SLOT2.lane_id:
        slot = UP_PAPER_ARCHIVED_SLOT2
    if (
        config["lane"],
        config["canonical_instrument_id"],
        config["native_instrument_id"],
        surface,
        config["authority"],
    ) != (slot.lane_id, slot.instrument_id, slot.native_id, "PAPER_EXCHANGE", "NONE"):
        raise ValueError(f"{slot.base_currency}_PAPER_SLOT_CONFIG_MISMATCH")
    return slot


def _capture(policy, *, label, output=None, bound=None, slot=ZKP_PAPER_SLOT, funding_reader=None):
    if (
        bound is None
        and output is not None
        and output.parent.name == "public"
        and ranked_book_required_v1(slot)
    ):
        # After the separate opening capture 0, including while awaiting first entry.
        with ExitStack() as stack:
            packet = _occupied_market_reader(stack, policy, slot, funding_reader=funding_reader)
            return packet(label=label, output=output)
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        timeout_seconds=6,
        max_request_count=(
            4 if bound is not None else len(zkp_public_queries_v1(policy.adv_days, slot=slot))
        ),
    )
    with retain_public_paper_sources_v1(output) as retain:
        if bound is None:
            market = collect_zkp_paper_market_v1(
                transport,
                policy=policy,
                capture_id=label,
                retain=retain,
                slot=slot,
                funding_reader=funding_reader,
            )
        else:
            market = collect_bound_paper_liquidity_v1(
                transport, bound=bound, policy=policy, capture_id=label, retain=retain
            ).to_preflight_v1()
    return market


def _occupied_market_reader(
    stack,
    policy,
    slot,
    *,
    funding_reader=None,
    transport_factory=FullCoreProductiveReadOnlyGetTransportV1,
    clock=time,
):
    queries = zkp_public_queries_v1(policy.adv_days, slot=slot)
    history = ("instrument", "tiers", "adv", "trade-candles", "mark-candles", "funding-history")
    history = tuple(name for name in history if name in queries)
    latest = ("book", "mark")
    context = tuple(name for name in queries if name not in (*history, *latest))
    ranked = ranked_book_required_v1(slot)
    worker = stack.enter_context(
        ThreadPoolExecutor(max_workers=6 if ranked else 1, thread_name_prefix="paper-market")
    )

    def capture(*, label, output, previous_market=None):
        observations, bodies = {}, {}
        with retain_public_paper_sources_v1(output) as retain:

            def read(names):
                recorded = {}

                def archive(name, receipt, body):
                    # Each branch owns distinct response names. Join both before
                    # closing the archive or reading the final book and mark.
                    if name == "funding" and ranked and hasattr(funding_reader, "late_push"):
                        late = funding_reader.late_push(label, clock, receipt, body)
                        if late is not None:
                            with retain_public_paper_sources_v1(output / "stale-get") as rejected:
                                rejected(name, receipt, body)
                            receipt, body = late
                    retain(name, receipt, body)
                    recorded[name] = receipt
                    bodies[name] = body

                transport = transport_factory(
                    timeout_seconds=0.8 if ranked else 6, max_request_count=len(names)
                )
                collected = collect_public_paper_sources_v1(
                    transport,
                    queries={k: queries[k] for k in names},
                    capture_id=label,
                    retain=archive,
                    funding_reader=funding_reader,
                    clock=clock,
                )
                if collected.keys() != recorded.keys():
                    raise ValueError("PAPER_ORIGINAL_PUBLIC_BODIES_REQUIRED")
                return recorded

            if ranked:
                # A worker owns one transport and its sink. Drain every writer even
                # on errors before closing receipts or reading the execution quote.
                def parallel(names):
                    futures = []
                    try:
                        for name in names:
                            futures.append(worker.submit(read, (name,)))
                    finally:
                        wait(futures)
                    for future in futures:
                        observations.update(future.result())

                parallel((*history, *context))
                parallel(latest)
            else:
                pending = worker.submit(read, history)
                try:
                    observations.update(read(context))
                finally:
                    observations.update(pending.result())
                observations.update(read(latest))
        if bodies.keys() != queries.keys():
            raise ValueError("PAPER_ORIGINAL_PUBLIC_BODIES_REQUIRED")
        return bind_zkp_paper_market_v1(
            observations,
            policy=policy,
            observed_unix=clock(),
            slot=slot,
            original_bodies=bodies,
            previous_market=previous_market,
            funding_reader=funding_reader,
        )

    if ranked_book_required_v1(slot) and not slot.delivery_future:
        from collections import deque

        recent = deque(maxlen=3)

        def scope_capture(*, label, output):
            # Two index queries per full packet plus at most three gap samples
            # in two seconds per Paper reader. Reserve the full-packet budget.
            now = monotonic()
            if len(recent) == recent.maxlen and now - recent[0] < 2.1:
                return False
            recent.append(now)
            # No account, book, funding, order or P5 writer in this reader.
            transport = transport_factory(timeout_seconds=0.25, max_request_count=2)
            with retain_public_paper_sources_v1(output) as retain:
                collect_public_paper_sources_v1(
                    transport,
                    queries={k: queries[k] for k in ("index", "mark")},
                    capture_id=label,
                    retain=retain,
                )

        capture.scope_capture = scope_capture

    return capture


def _read_cap24_binding(
    root: Path, *, entry_repository_sha: str | None = None
) -> BoundInstrumentV1:
    manifest = (root / MANIFEST_FILENAME).read_text()
    raw = (root / EVIDENCE_FILENAME).read_bytes()
    if (
        f"{sha256(raw).hexdigest()}  {EVIDENCE_FILENAME}" not in manifest.splitlines()
        or (root / MANIFEST_FILENAME).read_text() != manifest
    ):
        raise ValueError("PAPER_LIQUIDITY_CAP24_EVIDENCE_DIGEST_MISMATCH")
    record = json.loads(raw)
    if (
        record["capability_id"] != CAPABILITY_ID
        or record["schema_version"] != SCHEMA_VERSION
        or record["ok"] is not True
        or record["hard_stop"] is not False
    ):
        raise ValueError("PAPER_LIQUIDITY_CAP24_BOUND_EVIDENCE_REQUIRED")
    bound = BoundInstrumentV1(**record["bound"])
    if entry_repository_sha is not None and (
        record.get("repository_sha") != entry_repository_sha
        or not all(
            record.get(k) is True
            for k in (
                "alpha_enabled",
                "new_alpha_allowed",
                "reconciliation_before_alpha",
                "reconciliation_alpha_enabled",
            )
        )
        or bound.selection_state != "SELECTED_ACTIVE"
        or any(
            record.get(k) != getattr(bound, k)
            for k in (
                "ranking_snapshot_id",
                "ranking_integrity_digest",
                "universe_snapshot_id",
                "selection_state",
            )
        )
    ):
        raise ValueError("I17_CARD_CAP24_ENTRY_EVIDENCE_MISMATCH")
    for field in ("instrument_id", "venue_native_id", "selection_id", "selection_integrity_digest"):
        if not getattr(bound, field) or getattr(bound, field) != record[field]:
            raise ValueError("PAPER_LIQUIDITY_CAP24_IDENTITY_MISMATCH")
    return bound


def _verify_renewed_paper_cap24(config, root, original, admission, bound):
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
        BINDING_RESULT_FILENAME,
    )
    from src.ops.single_selected_future_runtime_binding_v1.persistence_v1 import verify_manifest

    source = config["paper_cap24"]
    if Path(source["root"]) != root or root != root.resolve():
        raise ValueError("PAPER_ENTRY_CAP24_ROOT")
    verify_manifest(root)
    evidence = (root / EVIDENCE_FILENAME).read_bytes()
    result = json.loads((root / BINDING_RESULT_FILENAME).read_bytes())
    account = config["paper_account_opening"]
    if (
        sha256(evidence).hexdigest() != source["evidence_sha256"]
        or canonical_digest_v1(result) != source["result_digest"]
        or result["gate"]["evidence"] != json.loads(evidence)
        or result["gate"]["bound"] != bound.to_dict()
        or result["gate"]["ok"] is not True
        or result["session_id"] != config["session_id"]
        or result["lane"] != original.lane_id
        or result["n5_assignment"] != original.reference()
        or result["entry_admission"] != admission.reference()
        or result["paper_opening_digest"] != account["digest"]
        or result["observed_portfolio"]["source_id"]
        != "PAPER_EXCHANGE:" + config["session_id"] + ":" + account["digest"]
    ):
        raise ValueError("PAPER_ENTRY_CAP24_SCOPE")
    if original.lane_id == "LANE_2":
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
            PIN,
        )

        if (PIN in result) != (PIN in account) or result.get(PIN) != account.get(PIN):
            raise ValueError("SLOT2_INITIAL_PIN_MISMATCH")
    elif original.lane_id == "LANE_5":
        from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
            PIN as FIVE_PIN,
        )

        if (FIVE_PIN in result) != (FIVE_PIN in account) or result.get(FIVE_PIN) != account.get(
            FIVE_PIN
        ):
            raise ValueError("SLOT5_FUNDING_PIN_MISMATCH")


def _preflight_cap24(policy, *, cap24_root, output):
    bound = _read_cap24_binding(cap24_root)
    market = _capture(
        policy, label=f"lane-1-paper-liquidity:{uuid4().hex}", output=output, bound=bound
    )
    if _read_cap24_binding(cap24_root) != bound:
        raise ValueError("PAPER_LIQUIDITY_CAP24_SELECTION_CHANGED")
    return {
        "status": "PREPARED",
        "session_started": False,
        "authority": "NONE",
        "lane_id": "LANE_1",
        **market,
        "current_book_admitted_on_both_sides": all(
            check["risk_admitted"] for check in market["liquidity_at_minimum_quantity"].values()
        ),
        "pending": "FRESH_MASTER_V2_DECISION_AND_EXACT_QUANTITY_CHECK",
    }


def preflight_zkp_paper_v1(*, market):
    checks = {side: market.assess_opening_liquidity_v1(side=side) for side in ("BUY", "SELL")}
    return {
        "status": "PREPARED",
        "session_started": False,
        "authority": "NONE",
        "lane_id": market.slot.lane_id,
        "native_instrument_id": market.slot.native_id,
        "instrument_id": market.slot.instrument_id,
        "observed_unix": market.observed_unix,
        "source_hashes": market.source_hashes,
        "allocation_usdc": str(PAPER_ALLOCATION_USDC),
        f"valuation_{market.slot.quote_currency.lower()}": str(
            PAPER_ALLOCATION_USDC * market.quote_per_usdc
        ),
        "fee_rate": str(PAPER_FEE_RATE),
        "liquidity_at_minimum_quantity": checks,
        "current_book_admitted_on_both_sides": all(row["risk_admitted"] for row in checks.values()),
        "pending": "FRESH_MASTER_V2_DECISION_AND_EXACT_QUANTITY_CHECK",
    }


def _run(
    root,
    market,
    *,
    policy,
    duration,
    started_at,
    deadline,
    revision,
    capture,
    card_assignment=None,
    ranked_config=None,
    occupied_capture=None,
):
    require_nonlive_write_paths_v1(root)
    session = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision=revision,
        initial_market=market,
        duration=duration,
        slot=market.slot,
        **(
            {"ranked_config": ranked_config, "entry_bound": card_assignment}
            if ranked_config
            else {}
        ),
    )
    from scripts.ops.paper_evidence_v1.scope import child

    with exclusive_v1(root / ".paper-driver.lock"), child(root, revision, market.slot.lane_id):
        if card_assignment is not None:
            immutable_json_v1(root / "card-assignment.json", card_assignment.to_dict())
        window = dict(started_at=started_at, duration_seconds=duration)
        requested = os.environ.get("PT_INDEPENDENT_PAPER_CLOCK_SESSION")
        if requested is not None:
            from scripts.ops.independent_paper_model_v1 import check_request

            lane = market.slot.lane_id
            booking.check(
                requested == os.environ.get("PT_INDEPENDENT_PAPER_MODEL_SESSION")
                and duration == booking.MEASURE
                and session.entry_admission is not None
            )
            check_request(root, ranked_config, lane, requested)
            session.entry_admission.require_current_v1(started_at + booking.MAXIMUM)
            window[booking.KEY] = booking.binding(root.name, revision, lane)
            deadline -= booking.MEASURE - booking.SEARCH
        immutable_json_v1(root / "window.json", window)
        return _drive(
            root,
            market,
            session,
            None,
            policy,
            deadline,
            revision,
            capture,
            card_assignment,
            occupied_capture,
            booking_window=window if booking.KEY in window else None,
        )


class _WindowEnded(ValueError):
    pass


def _slot2_after_funding(occupied, market, receipt, cards, folder, fill_clock):
    """Offer this capture once to the occupied owner after the original funding readback."""
    terms = receipt["terms"]
    if (
        occupied.last_funding is None
        or receipt != dict(occupied.last_funding, **market.funding_evidence())
        or terms["episode_id"] != occupied.episode.identity.episode_id
        or terms["binding_digest"] != occupied.bound.selection_integrity_digest
        or terms["event_time_unix"] != market.previous_funding_unix
        or occupied.funding_time != market.trade_deadline
    ):
        raise ValueError(
            "SLOT5_FUNDING_HANDOFF_MISMATCH"
            if getattr(getattr(occupied, "slot", None), "lane_id", None) == "LANE_5"
            else "SLOT2_FUNDING_HANDOFF_MISMATCH"
        )
    # Keep settlement separate even if the subsequent card or decision is blocked.
    immutable_json_v1(folder / "funding-result.json", receipt)
    if market.market_event_unix <= terms["event_time_unix"]:
        return receipt
    # Revalidate the original bytes at consumption and project the post-settlement
    # budget. Never complete the decision against the pre-settlement card.
    card = cards.update_v1(market, now=fill_clock())
    if card["budget"]["status"] != "BOUND" or fill_clock() >= card["valid_until_unix"]:
        raise ValueError(
            "SLOT5_POST_FUNDING_CARD_UNAVAILABLE"
            if getattr(getattr(occupied, "slot", None), "lane_id", None) == "LANE_5"
            else "SLOT2_POST_FUNDING_CARD_UNAVAILABLE"
        )
    return occupied.step_v1(market, clock=fill_clock)


def _observe_slot2_packet(occupied, folder, candles, now, previous=None):
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_scope_watch_v1 import (
        observe_slot2_gap,
    )

    try:
        with exclusive_v1(occupied.root / ".paper-opening.lock"):
            result = observe_slot2_gap(
                occupied, folder, candles=candles, now=now, previous=previous
            )
    except (OSError, ValueError, TypeError, KeyError, DecimalException) as exc:
        result = {"status": "NOT_OBSERVED", "reason": str(exc), "authority": "NONE"}
    immutable_json_v1(folder / "scope-observation.json", result)
    return result


def _watch_slot2_interval(host, capture, candles, until, active):
    # The complete packet stays on its retry schedule. No catch-up bursts.
    start = monotonic()
    while active():
        now = monotonic()
        delay = min(until, start + _ACTIVE_POLL_PERIOD_SECONDS) - now
        if delay > 0:
            sleep(delay)
        start = monotonic()
        if start >= until or not active():
            return
        poll = uuid4().hex
        folder = host.root / "scope-inputs" / poll
        try:
            if capture(label=f"{host.root.name}:{poll}", output=folder) is False:
                sleep(max(0, until - monotonic()))
                return
        except (OSError, ValueError, TypeError, KeyError, DecimalException) as exc:
            immutable_json_v1(folder / "blocked.json", {"reason": str(exc)})
            if active():
                sleep(max(0, until - monotonic()))
            return
        if not active():
            return
        _observe_slot2_packet(host, folder, candles, time())


# Optional Paper 5 evidence only. No configuration or authority enters the host.
_study = ContextVar("scheduled_paper5_study", default=None)


@contextmanager
def observe_paper5(observer):
    """Bind the receiver to this invocation, never to other sessions or threads."""
    if _study.get() is not None:
        raise ValueError("PAPER5_OBSERVER_ALREADY_BOUND")
    token = _study.set(observer)
    try:
        yield
    finally:
        _study.reset(token)


class _PaperReceiptChannel:
    """The child can receive just one confirmation byte, never instructions."""

    def __init__(self, stream):
        self.stream = stream

    def send(self, *data):
        if self.stream.fileno() < 0:
            return
        try:
            self.stream.sendall(json.dumps(data, allow_nan=False).encode() + b"\n")
            if self.stream.recv(1) != b"+":
                self.stream.close()
        except (ValueError, TypeError, OSError):
            self.stream.close()

    def begin(self, root, revision, instrument):
        self.send("begin", str(root), revision, instrument)

    def market(self, capture, market):
        # The opening choice is pinned by paper-profile.json. A later choice
        # must reach the observer before the result or fill is written.
        extra = []
        if capture != "0" and getattr(market, "funding_selection", None) is not None:
            extra.append(dict(observed_unix=market.observed_unix, **market.funding_evidence()))
        self.send(
            "market",
            capture,
            market.native_contract.to_dict(),
            market.source_hashes,
            str(market.mark),
            *extra,
        )

    def archive_error(self):
        self.send("archive_error")

    def before(self, kind, decision, target):
        self.send("before", kind, decision, target)

    def after(self, path):
        self.send("after", str(path))

    def finish(self):
        self.send("finish")


def _paper_receiver(observers):
    local = _study.get()
    handle = os.environ.pop("PEAK_TRADE_PAPER5_RECEIPT_FD", None)
    if local is not None or not handle:
        return local
    import socket
    import stat

    try:
        fd, timeout = handle.split(":")
        fd, timeout = int(fd), float(timeout)
        if fd < 3 or not 0 < timeout < float("inf") or not stat.S_ISSOCK(os.fstat(fd).st_mode):
            return None
        stream = observers.enter_context(socket.socket(fileno=fd))
        if stream.family != socket.AF_UNIX or stream.type != socket.SOCK_STREAM:
            return None
        stream.set_inheritable(False)
        stream.settimeout(timeout)
        return _PaperReceiptChannel(stream)
    except (OSError, ValueError, OverflowError):
        return None


def _drive(root, market, opening, occupied, policy, deadline, revision, *args, **kwargs):
    # Both admission paths still hold the original Paper driver lock here.
    with ExitStack() as observers:
        result = _drive_window(
            root,
            market,
            opening,
            occupied,
            policy,
            deadline,
            revision,
            *args,
            **kwargs,
            observers=observers,
        )
    immutable_json_v1(root / "closeout.json", result)
    seal_xperp_paper_archive_v1(root, result)
    if (root / "measurement-start.json").exists():
        _measurement_end(root, revision)
    return result


def _entry_arguments(occupied, session, cards, current_card, require_card, fill_clock):
    review = None
    opening_kwargs = {}
    if occupied is None:
        if require_card:
            opening_kwargs["paper_card"] = (cards, current_card["version"])
        else:
            review = review_entry_cards_v1(
                {session.slot.lane_id: cards.entry_card_v1()}, now=fill_clock()
            )[session.slot.lane_id]
            review["card_version"] = current_card["version"]
            opening_kwargs["prechecked_card"] = review
            opening_kwargs["prechecked_source"] = cards.entry_card_v1()
    return review, opening_kwargs


def _paper_step(session, market, clock, kwargs, *, measurement=None):
    """The same locked Paper step. Only the isolated study can supply a measured input."""
    if measurement is None:
        return session.step_v1(market, clock=clock, **kwargs)
    from scripts.ops.offline_paper_cycle_v1 import Opening, _Entry, reviews

    if (
        type(session) is not Opening
        or type(measurement) is not _Entry
        or measurement.session is not session
        or reviews._offline.get() is not None
    ):
        raise ValueError("PAPER_MEASUREMENT_SCOPE")
    token = reviews._offline.set(measurement)
    try:
        return session.step_v1(market, clock=clock, **kwargs)
    finally:
        reviews._offline.reset(token)


def drive_paper_study_v1(root, plan_key, development, name, packets, *, release, assignments, arm):
    """Offline input only. No CLI, scheduler, venue or operating account."""
    from scripts.ops.offline_paper_study_v1 import drive

    return drive(
        root,
        plan_key,
        development,
        name,
        packets,
        release=release,
        assignments=assignments,
        arm=arm,
    )


def _measurement_start(root, revision, session, market, path, result, *, from_fill=False):
    if from_fill and result.get("status") != "FIRST_FILL_BOOKED":
        return
    # The safety window belongs to the scheduler. Never move or extend it.
    if (
        session.slot.lane_id not in ("LANE_2", "LANE_5")
        or result.get("status") not in ("EVALUATED", "ENTRY_DECIDED", "FIRST_FILL_BOOKED")
        or not result.get("entry_review")
    ):
        return
    marker = root / "measurement-start.json"
    if marker.is_symlink():
        raise ValueError("PAPER_MEASUREMENT_PATH")
    if marker.exists():
        return
    if path.read_bytes() != canonical_bytes_v1(result):
        raise ValueError("PAPER_MEASUREMENT_READBACK")

    review = result["entry_review"]
    sources = result.get("source_hashes")
    files = {}
    if result["status"] == "FIRST_FILL_BOOKED":
        from scripts.ops.paper_evidence_v1.measurement import opening

        plan, files = opening(root, result, session.slot.lane_id, market.slot.native_id)
        sources = plan["source_hashes"]
    if (
        review.get("lane_id") != session.slot.lane_id
        or review.get("venue_native_id") != market.slot.native_id
        or not market.source_hashes
        or sources != market.source_hashes
    ):
        return
    snapshot = dict(
        revision=revision,
        session=root.name,
        lane=session.slot.lane_id,
        instrument=market.slot.native_id,
        sources=market.source_hashes,
        opening_files=files,
        decision=sha256(path.read_bytes()).hexdigest(),
        result=str(path.relative_to(root)),
        account=session.accounting.to_durable_dict(),
    )
    evidence = root / "measurement-origin.json"
    immutable_json_v1(evidence, snapshot)
    if evidence.read_bytes() != canonical_bytes_v1(snapshot):
        raise ValueError("PAPER_MEASUREMENT_ORIGIN")
    immutable_json_v1(
        marker,
        dict(
            origin=sha256(evidence.read_bytes()).hexdigest(),
            started_at=result["fill"]["event_time_unix"] if from_fill else time(),
            monotonic_ns=perf_counter_ns(),
            authority="NONE",
        ),
    )


def read_paper_measurement_v1(root, revision):
    marker = root / "measurement-start.json"
    evidence = root / "measurement-origin.json"
    if marker.is_symlink() or evidence.is_symlink():
        raise ValueError("PAPER_MEASUREMENT_PATH")
    start = json.loads(marker.read_bytes())
    raw = evidence.read_bytes()
    snapshot = json.loads(raw)
    decision = root / snapshot["result"]
    if (
        start["origin"] != sha256(raw).hexdigest()
        or snapshot["revision"] != revision
        or snapshot["session"] != root.name
        or decision.resolve() != decision
        or not decision.is_relative_to(root)
        or sha256(decision.read_bytes()).hexdigest() != snapshot["decision"]
        or not isfinite(start["started_at"])
        or start["monotonic_ns"] <= 0
    ):
        raise ValueError("PAPER_MEASUREMENT_BINDING")
    if snapshot.get("opening_files"):
        from scripts.ops.paper_evidence_v1.measurement import opening

        plan, files = opening(
            root, json.loads(decision.read_bytes()), snapshot["lane"], snapshot["instrument"]
        )
        if files != snapshot["opening_files"] or plan["source_hashes"] != snapshot["sources"]:
            raise ValueError("PAPER_MEASUREMENT_BINDING")
    return start


def _booking_end(root, revision, lane, window):
    # Revalidate the same immutable opening, never the latest reversal.
    if not os.path.lexists(root / "opening-fill.json"):
        booking.check(not os.path.lexists(root / "measurement-start.json"))
        return booking.limit(window, root.name, revision, lane)
    start = read_paper_measurement_v1(root, revision)
    origin = json.loads((root / "measurement-origin.json").read_bytes())
    receipt = json.loads((root / "opening-fill.json").read_bytes())
    booking.check(
        origin["lane"] == lane
        and origin["opening_files"]
        and start["started_at"] == receipt["fill"]["event_time_unix"]
    )
    return booking.limit(window, root.name, revision, lane, receipt)


def _measurement_end(root, revision):
    marker = root / "measurement-start.json"
    if not marker.exists():
        return
    start = read_paper_measurement_v1(root, revision)
    window = json.loads((root / "window.json").read_bytes())
    end = time()
    hard = window["started_at"] + window["duration_seconds"]
    if booking.KEY in window:
        hard = _booking_end(root, revision, window[booking.KEY]["lane"], window)
    # Never award pre-roll or overrun. A separate data audit determines coverage.
    elapsed = min(
        min(end, hard) - start["started_at"], (perf_counter_ns() - start["monotonic_ns"]) / 1e9
    )
    immutable_json_v1(
        root / "measurement-end.json",
        dict(
            start=sha256(marker.read_bytes()).hexdigest(),
            ended_at=end,
            hard_end=hard,
            elapsed=max(0, elapsed),
            status="CLOCK_INVALID" if elapsed < 0 else "DATA_AUDIT_REQUIRED",
            authority="NONE",
        ),
    )


def _drive_window(
    root,
    market,
    opening,
    occupied,
    policy,
    deadline,
    revision,
    capture,
    card_assignment=None,
    occupied_capture=None,
    *,
    observers,
    booking_window=None,
):
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
        Slot2PaperDdoWriter,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_scope_watch_v1 import (
        watches_slot2,
    )

    if watches_slot2(occupied):
        observers.enter_context(Slot2PaperDdoWriter(occupied))
    from scripts.ops.paper_evidence_v1.host import current, opening_step, decision_market

    study = current()
    independent = None
    requested = os.environ.get("PT_INDEPENDENT_PAPER_MODEL_SESSION")
    if requested is not None and occupied is None:
        from scripts.ops.independent_paper_model_v1 import IndependentModel

        if study is not None or opening is None:
            raise ValueError("PAPER_MODEL_SCOPE")
        independent = IndependentModel(opening, requested, time())
    if study is not None and (
        opening is None or root != study.host_root or revision != study.release.revision
    ):
        raise ValueError("PAPER_STUDY_SCOPE")
    watch = False
    folder = None
    session = occupied or opening
    research = _paper_receiver(observers) if session.slot.lane_id == "LANE_5" else None
    if research is not None:
        research.begin(root, revision, session.slot.native_id)
        observers.callback(research.finish)

    require_card = opening is not None and _requires_entry_card(session.slot, card_assignment, root)
    cards = InstrumentCardStreamV1(
        root=root,
        bound=session.bound,
        lane_id=session.slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper_budget_source_v1(lambda: occupied or opening),
        ranking_bound=card_assignment,
    )

    wall_end = None
    if booking_window is not None:
        booking.check(occupied is not None or independent is not None)
        wall_end = _booking_end(root, revision, session.slot.lane_id, booking_window)
        booking.check((occupied is not None) == (root / "opening-fill.json").is_file())

    def active():
        return (
            monotonic() < deadline
            and not (root / "STOP").exists()
            and (wall_end is None or booking_window["started_at"] <= time() < wall_end)
        )

    initial_funding = getattr(opening, "slot2_initial_funding", None)
    initial_five = getattr(opening, "slot5_initial_funding", None)

    def fill_clock():
        if not active():
            raise _WindowEnded
        now = time()
        if folder is None and initial_funding is not None:
            from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                require_fresh,
            )

            require_fresh(market, now)
        if folder is None and initial_five is not None:
            from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
                require_fresh as five_fresh,
            )

            five_fresh(market, now)
        return now

    if research is not None:

        def before_paper_fill(kind, decision, target):
            if prior_observation is not None:
                try:
                    from src.experiments.double_play_study_frame_v4 import intent

                    intent(root, prior_observation, kind, decision, str(target))
                except (OSError, ValueError, TypeError, KeyError, ArithmeticError):
                    research.archive_error()
                    return
            research.before(kind, decision, str(target))

        fill_clock.before_paper_fill = before_paper_fill

    from scripts.ops.paper_market_timing_v1 import record

    timed = ranked_book_required_v1(session.slot)
    start_ns = None
    acquired_ns = perf_counter_ns()
    poll_started = monotonic() if market is not None else None
    prior_observation = None
    while active():
        if (
            study is not None
            and not study.failed
            and study.start
            and time() >= study.start["wall"] + study.release.order["duration"]
        ):
            try:
                study.freeze()
            except Exception:
                study.failed = True
            if occupied is None:
                # A completed observation must never fall back to an unmeasured opening.
                break
            study = None
        if market is not None:
            if research is not None:
                cid = "0" if folder is None else folder.name
                try:
                    if root.name.startswith("scheduled-") and root.name.endswith("-s5"):
                        from src.experiments.double_play_study_market_v2 import observe

                        prior_observation = observe(root, cid, market, prior_observation)
                except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
                    # An archive failure terminates research only. Never retry a fill.
                    research.archive_error()
                else:
                    research.market(cid, market)
            episode = occupied.episode.identity.episode_id if occupied else None
            binding = {}
            if folder is None and initial_funding is not None:
                from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                    RESULT,
                )
                from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

                binding[RESULT] = canonical_digest_v1(initial_funding)
            if folder is None and initial_five is not None:
                from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
                    RESULT as FIVE_RESULT,
                )
                from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

                binding[FIVE_RESULT] = canonical_digest_v1(initial_five)
            try:
                sample = None
                card_market = market
                card_start = (
                    perf_counter_ns() if os.environ.get("PEAK_TRADE_NONLIVE_TIMING_DIR") else None
                )
                card_clock = fill_clock()
                if (
                    timed
                    and market.funding_deadline is not None
                    and card_clock > market.funding_deadline
                ):
                    raise ValueError("PAPER_FUNDING_EXPIRED_AT_CARD")
                if study is not None and not study.failed:
                    try:
                        from datetime import datetime, timezone

                        cut = datetime.fromtimestamp(fill_clock(), timezone.utc).timestamp()
                        sample = study.before(opening, market, cut)
                        if occupied is None:
                            card_market = decision_market(sample, cards.market)
                            card_clock = cut
                    except Exception:
                        study.failed = True
                        if occupied is None:
                            raise ValueError("PAPER_STUDY_INPUT")
                if independent is not None and occupied is None:
                    from datetime import datetime, timezone
                    from scripts.ops.offline_flat_originals_v1 import Sample

                    card_clock = datetime.fromtimestamp(fill_clock(), timezone.utc).timestamp()
                    card_market = decision_market(
                        Sample(market, card_clock, card_clock), cards.market
                    )
                current_card = cards.update_v1(card_market, now=card_clock)
                card_times = (card_start, perf_counter_ns()) if card_start is not None else None
                review, opening_kwargs = _entry_arguments(
                    occupied, session, cards, current_card, require_card, fill_clock
                )
                if review is not None and not any(
                    side["eligible"] for side in review["sides"].values()
                ):
                    cards.defer_entry_v1(review)
                    result = {
                        "status": "WAITING_FOR_LIQUID_MARKET",
                        "entry_review": review,
                        **binding,
                    }
                else:
                    with (
                        cards.observe_v1(),
                        observe_nonlive_mark_v1(
                            mode="PAPER",
                            session=root.name,
                            lane=session.slot.lane_id,
                            native=session.slot.native_id,
                            canonical=session.slot.instrument_id,
                            event_ms=round(market.market_event_unix * 1000),
                            price=market.mark,
                            receipt=market.mark_acquired_at,
                            paper_card_times=card_times,
                            paper_episode_id=occupied.episode.identity.episode_id
                            if occupied
                            else None,
                        ),
                    ):
                        if occupied is None and study is not None:
                            if sample is None or study.failed:
                                raise ValueError("PAPER_STUDY_STOPPED")
                            result = opening_step(
                                opening,
                                card_market,
                                fill_clock,
                                opening_kwargs,
                                current_card,
                                sample,
                            )
                        elif independent is not None and occupied is None:
                            result = independent.step(
                                market, card_market, fill_clock, opening_kwargs, current_card
                            )
                        else:
                            result = _paper_step(
                                occupied or opening, market, fill_clock, opening_kwargs
                            )
                        if (
                            occupied is not None
                            and result["status"] == "FUNDING_BOOKED"
                            and ranked_book_required_v1(occupied.slot)
                            and occupied.profile.get("ranked_config") is not None
                        ):
                            result = _slot2_after_funding(
                                occupied, market, result, cards, folder, fill_clock
                            )
                    if binding:
                        result = {**result, **binding}
                    if result["status"] == "FUNDING_WAIT" and watches_slot2(occupied) and folder:
                        _observe_slot2_packet(occupied, folder, folder, time())
                    if review is not None:
                        result = dict(result, entry_review=review)
                    if (
                        result["status"]
                        in ("CARD_MARKET_SIDE_NOT_RELEASED", "WAITING_FOR_LIQUID_MARKET")
                        and "entry_review" in result
                        and opening_kwargs
                    ):
                        cards.defer_entry_v1(result["entry_review"])
                    else:
                        cards.complete_v1(result)
            except _WindowEnded:
                break
            except (ValueError, TypeError, KeyError, DecimalException) as exc:
                cards.unavailable_v1(exc, now=time())
                result = {"status": "BLOCKED", "reason": str(exc), **binding}
            else:
                if binding and independent is not None and occupied is None:
                    from scripts.ops.independent_paper_model_v1 import initial_evidence

                    result = initial_evidence(result, market, card_market)
            if timed:
                record(
                    root,
                    session.slot,
                    folder,
                    occupied,
                    episode,
                    market,
                    result,
                    start_ns,
                    acquired_ns,
                    time(),
                )
            result_path = root / "initial-result.json" if folder is None else folder / "result.json"
            if research is not None and result["status"] == "WAIT":
                # A WAIT has no booking plan. Preserve its actual market inputs
                # in the observed Paper 5 result before acknowledging HOLD or END.
                result = dict(result, source_hashes=market.source_hashes)
            immutable_json_v1(result_path, result)
            if study is not None and not study.failed:
                try:
                    if sample is not None:
                        study.after(
                            market,
                            sample.reviewed,
                            result_path,
                            result,
                            (occupied or opening).accounting.to_durable_dict(),
                        )
                    else:
                        study.rejected(
                            result_path.parent,
                            result.get("reason", result["status"]),
                            market.observed_unix,
                        )
                except Exception:
                    study.failed = True
            if research is not None:
                research.after(result_path)
            if binding and result_path.read_bytes() != canonical_bytes_v1(result):
                raise ValueError(
                    "SLOT5_FUNDING_RESULT_READBACK"
                    if initial_five is not None
                    else "SLOT2_INITIAL_RESULT_READBACK"
                )
            if occupied is None and opening is not None:
                _measurement_start(
                    root,
                    revision,
                    opening,
                    market,
                    result_path,
                    result,
                    from_fill=booking_window is not None,
                )
                if booking_window is not None and result["status"] == "FIRST_FILL_BOOKED":
                    wall_end = _booking_end(root, revision, session.slot.lane_id, booking_window)
                    deadline = min(
                        deadline + booking.MEASURE,
                        monotonic() + min(booking.MEASURE, wall_end - time()),
                    )
            if result["status"] == "FIRST_FILL_BOOKED":
                occupied = ZkpPaperContinuationV1(
                    root=root, repo=REPO, revision=revision, slot=opening.slot
                )
                if watches_slot2(occupied):
                    observers.enter_context(Slot2PaperDdoWriter(occupied))
            elif result.get("reason") == "ZKP_PAPER_NON_REVERSAL_EXIT_REQUIRED":
                result = {
                    **result,
                    "last_booking": occupied.last_receipt,
                    "last_funding": occupied.last_funding,
                    "orders_sent": 0,
                    "permits_created": 0,
                    "authority": "NONE",
                }
                return result
        now = monotonic()
        delay = _next_poll_delay(
            session.slot,
            captured=market is not None,
            occupied=occupied is not None,
            elapsed=now - poll_started if poll_started is not None else None,
        )
        reader = getattr(occupied_capture, "scope_capture", None)
        if watch and reader is not None and delay > 0:
            _watch_slot2_interval(occupied, reader, folder, min(deadline, now + delay), active)
        elif delay > 0:
            sleep(min(delay, max(0, deadline - now)))
        watch = False
        if not active():
            break
        poll_started = monotonic()
        start_ns = perf_counter_ns()
        poll = uuid4().hex
        folder = root / "public" / poll
        try:
            if occupied is not None and occupied_capture is not None:
                market = occupied_capture(
                    label=f"{root.name}:{poll}", output=folder, previous_market=cards.market
                )
            else:
                market = capture(policy, label=f"{root.name}:{poll}", output=folder)
            acquired_ns = perf_counter_ns()
        except (OSError, ValueError, TypeError, KeyError, DecimalException) as exc:
            acquired_ns = perf_counter_ns()
            previous = cards.market
            cards.unavailable_v1(exc, now=time())
            from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
                FundingAdmissionError,
            )

            blocked = {"reason": str(exc), "observed_unix": time()}
            if isinstance(exc, FundingAdmissionError):
                blocked["funding_comparison"] = exc.comparison
            immutable_json_v1(folder / "blocked.json", blocked)
            if study is not None and not study.failed:
                try:
                    study.rejected(folder, blocked["reason"], blocked["observed_unix"])
                except Exception:
                    study.failed = True
            if timed:
                episode = occupied.episode.identity.episode_id if occupied else None
                record(
                    root,
                    session.slot,
                    folder,
                    occupied,
                    episode,
                    None,
                    blocked,
                    start_ns,
                    acquired_ns,
                    time(),
                )
            if (
                watches_slot2(occupied)
                and active()
                and (
                    blocked["observed_unix"] >= occupied.funding_time
                    or "FUNDING" in str(exc).upper()
                )
            ):
                _observe_slot2_packet(occupied, folder, folder, blocked["observed_unix"], previous)
                watch = True
            market = None
    result = {
        "status": "WINDOW_ENDED_OCCUPIED" if occupied else "WINDOW_ENDED_BEFORE_FIRST_FILL",
        "last_booking": occupied.last_receipt if occupied else None,
        "last_funding": occupied.last_funding if occupied else None,
        "orders_sent": 0,
        "permits_created": 0,
        "authority": "NONE",
    }
    if booking_window is not None:
        booking.check(time() >= wall_end and not (root / "STOP").exists())
        result[booking.KEY] = booking_window[booking.KEY]
    cards.unavailable_v1("ORIGINAL_PAPER_WINDOW_ENDED", now=time())
    return result


def _restore_flat_paper_entry(root, *, slot, policy, revision, duration, assignment, pending=False):
    from src.ops.bounded_peaktrade_system_composition_v1 import paper_card_deferral_v1
    from src.ops.first_entry_mark_clock_v2 import ENTRY_OUTCOMES
    from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
        read_current_core_entry_assessment_frame_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
        load_current_productive_sidestate_confirmation_cursor_v1,
        parse_current_productive_sidestate_confirmation_cursor_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_typed_vol_mark_history_checkpoint_v1 import (
        CHECKPOINT_FILENAME,
        CHECKPOINT_PER_RUN_DIRNAME,
    )
    from src.ops.opening_funding_ws_v1 import restore_receipt

    if not pending and any(
        (root / artifact).exists()
        for artifact in (
            "opening-plan.json",
            "opening-fill.json",
            "episodes",
            "episode-sources",
            "reversals",
        )
    ):
        raise ValueError("UP_PAPER_OPENING_RECONCILIATION_REQUIRED")
    profile = json.loads((root / "paper-profile.json").read_bytes())
    original = json.loads((root / "initial-result.json").read_bytes())
    folder = root.with_name(root.name + "-inputs")
    records = json.loads((folder / "receipts.json").read_bytes())
    receipts, bodies = {}, {}
    for name in zkp_public_queries_v1(policy.adv_days, slot=slot):
        metadata = dict(records[name])
        path = folder / (name + ".json")
        if (
            path.resolve() != path
            or metadata.pop("file") != str(path)
            or metadata["pretrade_decision_id"] != f"{root.name}:0:{name}"
        ):
            raise ValueError("UP_PAPER_ORIGINAL_INPUT_PATH_MISMATCH")
        body = path.read_bytes()
        if sha256(body).hexdigest() != metadata["body_sha256"]:
            raise ValueError("UP_PAPER_ORIGINAL_INPUT_HASH_MISMATCH")
        bodies[name] = body
        receipts[name] = restore_receipt(name, metadata, body)
    initial_reader = None
    if slot.lane_id == "LANE_2" and "slot2_initial_funding_v1" in profile:
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
            Slot2StartReader,
        )

        initial_reader = Slot2StartReader(root, profile["ranked_config"], slot, policy)
    if (
        slot.lane_id == "LANE_5"
        and "slot5_initial_funding_v1" in profile
        and not slot.delivery_future
    ):
        from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
            Slot5FundingReader,
        )

        initial_reader = Slot5FundingReader(root.name, slot)
        initial_reader.prepare_initial(root, profile["ranked_config"])
    market = bind_zkp_paper_market_v1(
        receipts,
        funding_reader=initial_reader,
        slot=slot,
        policy=policy,
        observed_unix=original["observed_unix"],
        original_bodies=bodies,
    )
    if market.source_hashes != original["source_hashes"]:
        raise ValueError("UP_PAPER_ORIGINAL_INPUT_HASH_MISMATCH")
    ranked = profile.get("ranked_config")
    opening = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision=revision,
        duration=duration,
        slot=slot,
        initial_market=market,
        ranked_config=ranked,
        entry_bound=assignment if ranked else None,
        resume_flat=True,
        pending_slot2_profile=profile if pending else None,
    )
    raw = load_current_productive_sidestate_confirmation_cursor_v1(opening.cursor_root)
    if raw is None or not (root / CHECKPOINT_PER_RUN_DIRNAME / CHECKPOINT_FILENAME).is_file():
        raise ValueError("UP_PAPER_ORIGINAL_FLAT_STATE_REQUIRED")
    cursor = parse_current_productive_sidestate_confirmation_cursor_v1(raw)
    if (cursor.instrument_id, cursor.venue_native_id) != (slot.instrument_id, slot.native_id):
        raise ValueError("UP_PAPER_ORIGINAL_FLAT_CURSOR_MISMATCH")
    if json.loads((opening.cursor_root / "first_entry_budget_v2.json").read_bytes()) != [
        str(root),
        opening.scope.account_identity,
        root.name,
    ]:
        raise ValueError("UP_PAPER_ORIGINAL_FLAT_BUDGET_MISMATCH")
    if pending:
        opening.reconcile_slot2_opening_v1(raw)
        return opening
    if (cursor.entry_assessment_frame or {}).get("schema") == paper_card_deferral_v1.SCHEMA:
        paper_card_deferral_v1.verify_deferred_paper_cursor_v1(cursor, root=root, lane=slot.lane_id)
    elif (
        read_current_core_entry_assessment_frame_v1(cursor)["entry"]["decision_outcome"]
        in ENTRY_OUTCOMES
    ):
        raise ValueError("UP_PAPER_OPENING_RECONCILIATION_REQUIRED")
    return opening


def _resume(
    root,
    *,
    policy,
    revision,
    capture,
    slot=ZKP_PAPER_SLOT,
    card_assignment=None,
    occupied_capture=None,
    funding_reader=None,
    slot2_only=False,
):
    require_nonlive_write_paths_v1(root)
    if not _isolated_root(root).is_dir():
        raise ValueError("ZKP_PAPER_ORIGINAL_RUN_ROOT_REQUIRED")
    with exclusive_v1(root / ".paper-driver.lock"):
        assignment_path = root / "card-assignment.json"
        original_assignment = (
            BoundInstrumentV1(**json.loads(assignment_path.read_bytes()))
            if assignment_path.exists()
            else None
        )
        if card_assignment is not None and card_assignment != original_assignment:
            raise ValueError("PAPER_ORIGINAL_CARD_ASSIGNMENT_CHANGED")
        window = json.loads((root / "window.json").read_bytes())
        duration, started = window["duration_seconds"], window["started_at"]
        now = time()
        if (
            type(duration) is not int
            or not 1 <= duration <= 7200
            or not isinstance(started, (int, float))
            or not isfinite(started)
            or not 0 < started <= now
        ):
            raise ValueError("ZKP_PAPER_ORIGINAL_WINDOW_INVALID")
        if funding_reader is not None and slot.lane_id == "LANE_2":
            from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                verify_initial as verify_slot2_initial,
            )

            verify_slot2_initial(root, json.loads((root / "paper-profile.json").read_bytes()))
        if funding_reader is not None and slot.lane_id == "LANE_5":
            from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
                verify_initial,
            )

            verify_initial(root, json.loads((root / "paper-profile.json").read_bytes()))
        closeout = root / "closeout.json"
        if closeout.is_file():
            profile = json.loads((root / "paper-profile.json").read_bytes())
            binding = profile["binding"]
            if (binding["lane_id"], binding["venue_native_id"], binding["instrument_id"]) != (
                slot.lane_id,
                slot.native_id,
                slot.instrument_id,
            ):
                raise ValueError("PAPER_CLOSEOUT_SLOT_MISMATCH")
            result = json.loads(closeout.read_bytes())
            seal_xperp_paper_archive_v1(root, result)
            return result
        from scripts.ops.scheduled_test_slots_v1.journal import paper_end

        end = paper_end(root, started, duration, revision)
        if booking.KEY in window:
            booking.check(
                os.environ.get("PT_INDEPENDENT_PAPER_CLOCK_SESSION") == root.name
                and os.environ.get("PT_INDEPENDENT_PAPER_MODEL_SESSION") == root.name
            )
            end = _booking_end(root, revision, slot.lane_id, window)
            booking.check(now < end)
        deadline = monotonic() + max(0, end - now)
        opening = occupied = None
        if not (root / "opening-fill.json").exists() and _requires_entry_card(
            slot, original_assignment, root
        ):
            pending = (
                slot2_only
                and standalone_paper_rules_v1(slot)
                and (root / "opening-plan.json").is_file()
            )
            opening = _restore_flat_paper_entry(
                root,
                slot=slot,
                policy=policy,
                revision=revision,
                duration=duration,
                assignment=original_assignment,
                pending=pending,
            )
            if pending:
                opening = None
        if opening is None:
            occupied = ZkpPaperContinuationV1(
                root=root, repo=REPO, revision=revision, slot=slot, resume_slot2=slot2_only
            )
            if duration != occupied.profile["duration_seconds"]:
                raise ValueError("ZKP_PAPER_ORIGINAL_WINDOW_INVALID")
        if funding_reader is not None:
            funding_reader.restore(root, time())
        return _drive(
            root,
            None,
            opening,
            occupied,
            policy,
            deadline,
            revision,
            capture,
            original_assignment,
            occupied_capture,
            booking_window=window if booking.KEY in window else None,
        )


def main(argv=None, *, slot2_only=False, standalone_lane=None):
    if slot2_only:
        if standalone_lane is not None:
            raise ValueError("CONFLICTING_STANDALONE_PAPER_LANE")
        standalone_lane = "LANE_2"
    if standalone_lane not in (None, "LANE_2", "LANE_5"):
        raise ValueError("INVALID_STANDALONE_PAPER_LANE")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    preflight = modes.add_parser(
        "preflight", help="Read public inputs and check executable liquidity"
    )
    preflight.add_argument("--evidence-root", type=Path)
    preflight.add_argument(
        "--cap24-evidence-root",
        type=Path,
        help="Measure the instrument from the selected future's Cap24 evidence",
    )
    run = modes.add_parser("run", help="Explicitly start the bounded Paper slot")
    run.add_argument("--run-root", required=True, type=Path)
    run.add_argument("--duration-seconds", type=int, default=7200)
    resume = modes.add_parser(
        "resume", help="Resume the original Paper slot (UP and OL also before the first fill)"
    )
    resume.add_argument("--run-root", required=True, type=Path)
    for mode in (run, resume):
        mode.add_argument(
            "--card-cap24-evidence-root",
            type=Path,
            help="Carry an existing verified Cap24 selection into the card; no new selection",
        )
    for mode in (preflight, run, resume):
        mode.add_argument(
            "--slot-config",
            type=Path,
            help="Use a prepared N5-ranked Paper slot or its supported legacy binding",
        )
    args = parser.parse_args(argv)
    resources = ExitStack()
    try:
        if args.mode == "preflight":
            require_nonlive_write_paths_v1(args.evidence_root)
        else:
            require_nonlive_write_paths_v1(
                *paper_write_paths_v1(args.run_root, opening=args.mode == "run")
            )
        policy = load_paper_liquidity_policy_v1(REPO)
        ranked_config = json.loads(args.slot_config.read_bytes()) if args.slot_config else None
        if (
            standalone_lane is None
            and ranked_config
            and "independent_slot5_session" in ranked_config
        ):
            standalone_lane = "LANE_5"
        scope = "SLOT5" if standalone_lane == "LANE_5" else "SLOT2"
        if standalone_lane and not (
            args.mode in ("run", "resume")
            and ranked_config
            and ranked_config.get("lane") == standalone_lane
            and (
                standalone_lane != "LANE_5"
                or ranked_config.get("independent_slot5_session") == ranked_config.get("session_id")
            )
            and ranked_config.get("surface") == "PAPER_EXCHANGE"
            and ranked_config.get("assignment_policy") == INITIAL_ASSIGNMENT_POLICY
            and ranked_config.get("n5_source")
        ):
            raise ValueError(f"{scope}_PAPER_N5_ASSIGNMENT_REQUIRED")
        recorded_assignment = None
        if standalone_lane and args.mode == "resume":
            from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1

            profile = json.loads((args.run_root / "paper-profile.json").read_bytes())
            if (
                profile["ranked_config"] != ranked_config
                or ranked_config["session_id"] != args.run_root.name
                or profile["binding"]["session_id"] != args.run_root.name
                or not all(
                    ranked_config.get(key)
                    for key in ("paper_entry_admission", "paper_account_opening", "paper_cap24")
                )
            ):
                raise ValueError(f"{scope}_PAPER_ORIGINAL_SESSION_REQUIRED")
            slot = read_recorded_paper_slot_v1(profile)
            recorded_assignment = BoundInstrumentV1(**profile["instrument_binding"])
        elif ranked_config is None:
            slot = ZKP_PAPER_SLOT
        else:
            slot = _paper_slot_from_config(ranked_config, resume=args.mode == "resume")
        if ranked_config is not None and "n5_source" not in ranked_config:
            ranked_config = None
        capture = _capture if args.slot_config is None else partial(_capture, slot=slot)
        if args.mode == "preflight":
            if args.cap24_evidence_root is not None and args.slot_config is not None:
                raise ValueError("PAPER_PREFLIGHT_REQUIRES_ONE_BINDING_SOURCE")
            output = None if args.evidence_root is None else _new_root(args.evidence_root)
            if output is not None:
                output.mkdir(mode=0o700)
            if args.cap24_evidence_root is None:
                market = capture(
                    policy, label=f"{slot.lane_id}-paper-input-preflight", output=output
                )
                result = preflight_zkp_paper_v1(market=market)
            else:
                result = _preflight_cap24(
                    policy, cap24_root=args.cap24_evidence_root, output=output
                )
            if output is not None:
                immutable_json_v1(output / "preflight.json", result)
        else:
            card_assignment = (
                recorded_assignment
                if args.card_cap24_evidence_root is None
                else _read_cap24_binding(args.card_cap24_evidence_root)
            )
            if ranked_config is not None and args.mode == "run":
                from src.ops.ranked_slot_run_source_v1 import (
                    read_paper_entry_admission_v1,
                    read_ranked_paper_slot_v1,
                )

                assignment, _ = read_ranked_paper_slot_v1(ranked_config)
                if (
                    args.run_root.name != ranked_config["session_id"]
                    or args.card_cap24_evidence_root is None
                ):
                    raise ValueError("RANKED_PAPER_SESSION_AND_CAP24_REQUIRED")
                if standalone_paper_rules_v1(slot):
                    from src.ops.bounded_peaktrade_system_composition_v1.paper_account_opening_v1 import (
                        read_paper_opening_receipt_v1,
                    )

                    if not all(
                        ranked_config.get(key)
                        for key in (
                            "paper_entry_admission",
                            "paper_account_opening",
                            "paper_cap24",
                        )
                    ):
                        raise ValueError(f"{scope}_PAPER_SESSION_EVIDENCE_REQUIRED")
                    read_paper_opening_receipt_v1(ranked_config)
                admission = read_paper_entry_admission_v1(ranked_config, assignment)
                card_assignment = _read_cap24_binding(
                    args.card_cap24_evidence_root,
                    entry_repository_sha=admission.selection.repository_sha,
                )
                admission.require_binding_v1(card_assignment)
                admission.require_current_v1(time())
                if "paper_entry_admission" in ranked_config:
                    _verify_renewed_paper_cap24(
                        ranked_config,
                        args.card_cap24_evidence_root,
                        assignment,
                        admission,
                        card_assignment,
                    )
            if card_assignment is not None and (
                card_assignment.instrument_id,
                card_assignment.venue_native_id,
            ) != (slot.instrument_id, slot.native_id):
                raise ValueError("PAPER_CARD_CAP24_SLOT_MISMATCH")
            revision = subprocess.check_output(
                ["git", f"--work-tree={REPO}", "rev-parse", "HEAD"],
                cwd=REPO,
                text=True,
            ).strip()
            if standalone_lane and ranked_config["n5_source"]["repository_sha"] != revision:
                raise ValueError(f"{scope}_PAPER_PREPARATION_REVISION_CHANGED")
            requested = os.environ.get("PT_INDEPENDENT_PAPER_MODEL_SESSION")
            if requested is not None:
                from scripts.ops.independent_paper_model_v1 import check_request

                check_request(args.run_root, ranked_config, standalone_lane, requested)
            if standalone_lane:
                from scripts.ops.offline_schedule_case_v1 import session_lease

                resources.enter_context(
                    session_lease(int(standalone_lane[-1]), slot.native_id, args.run_root)
                )
            funding_reader = None
            if (
                ranked_config
                and ranked_config.get("paper_entry_admission")
                and standalone_paper_rules_v1(slot)
                and not slot.delivery_future
            ):
                from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
                    Slot2FundingReader,
                )

                if slot.lane_id == "LANE_5":
                    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
                        Slot5FundingReader,
                    )

                    funding_reader = Slot5FundingReader(args.run_root.name, slot)
                    if args.mode == "run":
                        funding_reader.prepare_initial(args.run_root, ranked_config)
                    if (
                        standalone_lane == "LANE_5"
                        and "slot5_prepared_funding_v1"
                        in ranked_config.get("paper_account_opening", {})
                    ):
                        from scripts.ops.slot5_funding_ws_v1 import (
                            observe as observe_five,
                            ObservedReader as ObservedFive,
                        )

                        observer = resources.enter_context(
                            observe_five(args.run_root, ranked_config, slot, args.mode)
                        )
                        if observer is not None:
                            funding_reader = ObservedFive(funding_reader, observer)
                elif args.mode == "run" and "slot2_prepared_funding_v1" in ranked_config.get(
                    "paper_account_opening", {}
                ):
                    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_initial_funding_v1 import (
                        Slot2StartReader,
                    )

                    funding_reader = Slot2StartReader(args.run_root, ranked_config, slot, policy)
                elif "slot2_prepared_funding_v1" in ranked_config.get("paper_account_opening", {}):
                    from src.ops.bounded_peaktrade_system_composition_v1.paper_funding_source_v1 import (
                        PaperSessionFundingReader,
                    )

                    funding_reader = PaperSessionFundingReader(args.run_root.name, slot)
                else:
                    funding_reader = Slot2FundingReader(args.run_root.name, slot)
                if (
                    standalone_lane == slot.lane_id == "LANE_2"
                    and "slot2_prepared_funding_v1"
                    in ranked_config.get("paper_account_opening", {})
                ):
                    from scripts.ops.slot2_funding_ws_v1 import ObservedReader, observe

                    hints = resources.enter_context(
                        observe(args.run_root, ranked_config, slot, args.mode)
                    )
                    if hints is not None:
                        funding_reader = ObservedReader(funding_reader, hints)
                if hasattr(funding_reader, "current_push"):
                    from scripts.ops.paper_funding_session_v1 import PaperFundingSession

                    funding_reader = PaperFundingSession(funding_reader, ranked_config)
                    resources.callback(funding_reader.close)
                capture = partial(capture, funding_reader=funding_reader)
            occupied_capture = _occupied_market_reader(
                resources, policy, slot, funding_reader=funding_reader
            )
            if args.mode == "resume":
                result = _resume(
                    args.run_root,
                    slot2_only=bool(standalone_lane),
                    policy=policy,
                    revision=revision,
                    capture=capture,
                    occupied_capture=occupied_capture,
                    funding_reader=funding_reader,
                    slot=slot,
                    card_assignment=card_assignment,
                )
            else:
                root = _new_root(args.run_root)
                if not 1 <= args.duration_seconds <= 7200:
                    raise ValueError("ZKP_PAPER_WINDOW_INVALID")
                started_at = time()
                deadline = monotonic() + args.duration_seconds
                # Retain the original public FX and market data before creating the slot.
                initial_root = root.with_name(root.name + "-inputs")
                _new_root(initial_root).mkdir(mode=0o700)
                if standalone_lane in ("LANE_2", "LANE_5") and ranked_config:
                    from scripts.ops.paper_start_clock_v1 import initial_packet, refresh

                    retry = partial(
                        refresh,
                        root=root,
                        config=ranked_config,
                        policy=policy,
                        slot=slot,
                        deadline=deadline,
                        admission=admission,
                        funding=funding_reader,
                    )
                    market = initial_packet(capture, policy, root, ranked_config, retry=retry)
                else:
                    market = capture(policy, label=f"{root.name}:0", output=initial_root)
                if monotonic() >= deadline:
                    raise ValueError("ZKP_PAPER_WINDOW_ENDED_DURING_PREFLIGHT")
                if ranked_config is not None and standalone_paper_rules_v1(slot):
                    admission.require_current_v1(time())
                result = _run(
                    root,
                    market,
                    policy=policy,
                    duration=args.duration_seconds,
                    started_at=started_at,
                    deadline=deadline,
                    revision=revision,
                    capture=capture,
                    occupied_capture=occupied_capture,
                    card_assignment=card_assignment,
                    **({"ranked_config": ranked_config} if ranked_config else {}),
                )
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, DecimalException) as exc:
        parser.exit(2, f"Paper stopped: {exc}\n")
    finally:
        resources.close()
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
