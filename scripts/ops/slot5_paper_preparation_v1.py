"""Funding-first preparation of one independent N5 Paper 5 session. Never a poll reader."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep, time

from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.scheduled_test_slots_v1.slot5_window import slot5_prepare_deadline
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    collect_public_paper_sources_v1,
    retain_public_paper_sources_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_funding_source_v1 import funding_reading
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
    FundingGet as FundingGet,
)
from src.ops import opening_funding_ws_v1 as stream
from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_opening_v1 import (
    check_terms,
    stale_at,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    IndependentSlot5PaperV1,
    bind_zkp_paper_market_v1,
    zkp_public_queries_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1


class StaleFunding(ValueError):
    """Funding age alone is invalid. Only the initial precheck may request a retry."""


def _session(slot, label):
    session, sep, suffix = label.partition(":slot5-opening-")
    require(
        slot.lane_id == "LANE_5" and not slot.delivery_future and session and sep and suffix,
        "SLOT5_OPENING_SCOPE",
    )
    return session


def check_funding(funding, slot, label, now):
    session = _session(slot, label)
    require(funding.receipt.pretrade_decision_id == label + ":funding", "SLOT5_OPENING_SCOPE")
    funding.validate(session, slot, now)
    check_terms(funding, now)
    if stale_at(funding, now):
        raise StaleFunding("SLOT5_OPENING_FUNDING_STALE")


def _readback(folder, label, observations, bodies):
    manifest = folder / "receipts.json"
    require(
        manifest.resolve() == manifest and manifest.stat().st_nlink == 1,
        "SLOT5_OPENING_RECEIPT_PATH",
    )
    records = json.loads(manifest.read_bytes())
    require(records.keys() == observations.keys() == bodies.keys(), "SLOT5_OPENING_INCOMPLETE")
    for name, result in observations.items():
        path = folder / (name + ".json")
        meta = asdict(result)
        del meta["payload"]
        require(
            path.resolve() == path
            and path.stat().st_nlink == 1
            and path.read_bytes() == bodies[name]
            and result.pretrade_decision_id == label + ":" + name
            and records[name] == dict(meta, file=str(path))
            and sha256(bodies[name]).hexdigest() == result.body_sha256
            and json.loads(bodies[name]) == result.payload,
            "SLOT5_OPENING_RECEIPT_MISMATCH",
        )


def capture_slot5(policy, *, label, output, slot, push=None):
    _session(slot, label)
    queries = zkp_public_queries_v1(policy.adv_days, slot=slot)
    transport = FullCoreProductiveReadOnlyGetTransportV1(
        timeout_seconds=6, max_request_count=len(queries)
    )
    bodies = {}
    stale = None
    with retain_public_paper_sources_v1(output) as retain:

        def archive(name, result, raw):
            retain(name, result, raw)
            bodies[name] = raw

        def collect(part):
            return collect_public_paper_sources_v1(
                transport, queries=part, capture_id=label, retain=archive
            )

        route = queries.pop("funding")
        if push is None:
            observations = collect({"funding": route})
        else:
            receipt, body = push
            archive("funding", receipt, body)
            observations = {"funding": receipt}
        funding = funding_reading(observations["funding"], bodies["funding"])
        now = time()
        try:
            check_funding(funding, slot, label, now)
        except StaleFunding as exc:
            stale = exc
        else:
            observations.update(collect(queries))
    if stale is not None:
        _readback(output, label, observations, bodies)
        immutable_json_v1(
            output / "funding-rejected.json",
            dict(reason=str(stale), checked_unix=now, **funding.reference()),
        )
        raise stale
    now = time()
    try:
        check_funding(funding, slot, label, now)
    except StaleFunding as exc:
        # A late package is never an isolated first-response failure.
        raise ValueError("SLOT5_OPENING_PACKAGE_EXPIRED") from exc
    return bind_zkp_paper_market_v1(
        observations, policy=policy, observed_unix=now, slot=slot, original_bodies=bodies
    )


@dataclass(frozen=True)
class Slot5Opening:
    target: Path
    config: dict
    slot: IndependentSlot5PaperV1
    clock: Callable[[], float]

    def guard(self, *, extra=False, wait=0):
        cfg = self.config
        assignment, selected = read_ranked_paper_slot_v1(cfg)
        require(
            self.target.name == cfg["session_id"]
            and isinstance(selected, IndependentSlot5PaperV1)
            and selected == self.slot
            and selected.lane_id == "LANE_5"
            and not selected.delivery_future
            and cfg["surface"] == "PAPER_EXCHANGE"
            and assignment.global_assignment,
            "SLOT5_OPENING_SCOPE",
        )
        deadline = slot5_prepare_deadline(self.target, cfg, self.clock(), extra=extra)
        now = self.clock()
        assignment.require_current_v1(now)
        if wait:
            assignment.require_current_v1(now + wait)
        require(deadline is None or now + wait < deadline, "SLOT5_OPENING_WINDOW_ENDED")
        require(
            not self.target.exists()
            and not self.target.is_symlink()
            and not self.target.with_name(self.target.name + "-inputs").exists()
            and not self.target.with_name(self.target.name + "-inputs").is_symlink(),
            "SLOT5_OPENING_STOP_OR_OBSERVED",
        )
        return now

    def collect(self, policy, folder, capture):
        require(
            folder == self.target.with_name(self.target.name + "-entry") / self.target.name
            and folder.resolve() == folder
            and not any(folder.glob("opening-market-*"))
            and not (folder / "paper-opening.json").exists()
            and not (folder / "paper-opening-source.json").exists()
            and not (folder / "paper-opening.json").is_symlink()
            and not (folder / "paper-opening-source.json").is_symlink(),
            "SLOT5_OPENING_ALREADY_ATTEMPTED",
        )
        retry = None
        for attempt in (1, 2):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            label = self.target.name + ":slot5-opening-" + stamp
            output = folder / ("opening-market-" + stamp)
            self.guard(extra=attempt == 2)
            output.mkdir(mode=0o700)
            if retry is not None:
                from scripts.ops.slot5_funding_ws_v1 import save_retry

                decision_digest = save_retry(output, retry, label)
                self.guard(extra=True)
            extra = {}
            if attempt == 1 and (
                stream.independent_paper(self.target, self.config)
                or (
                    self.target.parent == stream.RECEIVER
                    and self.target.name.startswith("scheduled-")
                )
            ):
                push = stream.before_open(
                    self.config, self.slot.instrument_type, label, output, self.clock, self.guard
                )
                if push:
                    extra["push"] = push
            try:
                market = capture(policy, label=label, output=output, slot=self.slot, **extra)
            except StaleFunding:
                if attempt == 2:
                    raise
                self.guard(extra=True, wait=2)
                from scripts.ops.slot5_funding_ws_v1 import observe, wait_for_retry

                with observe(self.target, self.config, self.slot, "prepare") as hints:
                    retry = wait_for_retry(hints, output, self.guard, self.clock, sleep, monotonic)
                continue
            self.verify(output, market)
            if retry is not None:
                from scripts.ops.slot5_funding_ws_v1 import confirm_retry

                confirm_retry(output, decision_digest, market)
            return output, market
        raise AssertionError("unreachable")

    def verify(self, output, market):
        label = self.target.name + ":slot5-opening-" + output.name.removeprefix("opening-market-")
        observations = market.source_observations
        bodies = market.original_bodies
        require(market.slot == self.slot, "SLOT5_OPENING_SCOPE")
        _readback(output, label, observations, bodies)
        now = self.guard()
        require(market.observed_unix <= now, "SLOT5_OPENING_CLOCK_ROLLBACK")
        check_funding(
            funding_reading(observations["funding"], bodies["funding"]), self.slot, label, now
        )
