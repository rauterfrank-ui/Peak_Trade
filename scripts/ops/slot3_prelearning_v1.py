"""First public Slot 3 book for an offline A question. No socket, DDO or execution."""

from dataclasses import asdict
from hashlib import sha256
import time

from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.scheduled_test_slots_v1 import testnet
from scripts.ops.scheduled_test_slots_v1.journal import Journal, REPO, require
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    load_paper_liquidity_policy_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    bind_zkp_paper_market_v1,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    load_completed_selection_publication_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.single_selected_future_policy_v1.persistence_v1 import load_and_validate_selection_v1
from src.ops.slot3_public_mark_v1 import Slot3MarkFrameV1, Slot3MarkStreamV1, Slot3SubscriptionV1
from src.ops.slot3_testnet_diagnostics_v1.sources import check_file, decode, utc


def _active(base):
    for path in (base / "PAUSE", base.parent / "scheduled-learning-v1/PAUSE"):
        require(not path.exists() and not path.is_symlink(), "SLOT3_PAUSED")


def _scope(base, run, *, frozen_generation=None):
    _active(base)
    queue = Journal(base / "receiver")
    rows, deadline = review._snapshot(queue, run)
    require(3 in rows[3]["requested"], "SLOT3_NOT_REQUESTED")

    # Only offline study replays may supply a generation pinned by the original plan.
    def sources():
        if frozen_generation is None:
            return testnet._sources(queue, run)
        return testnet._generation_sources(queue, run, frozen_generation)

    pins, args = sources()
    paths = dict(zip(args[::2], args[1::2], strict=True))
    topology = paths["--topology"]
    pub = load_completed_selection_publication_v1(topology)
    revision = dict(expected_repository_sha=run.sha)
    selected = load_and_validate_selection_v1(topology / "LANE_3", **revision)
    ranked = load_and_validate_ranking_snapshot_v1(paths["--ranking"], **revision)
    governed = load_and_validate_universe_snapshot_v1(paths["--universe"], **revision)
    require(selected.ok and ranked.ok and governed.ok, "SLOT3_ORIGINALS")
    s, r, u = selected.selection, ranked.snapshot, governed.snapshot
    (lane,) = [v for v in pub["topology"]["slots"] if v["lane_id"] == "LANE_3"]
    pair = s.instrument_id, s.venue_native_id
    require(
        lane["occupancy"] == "OCCUPIED"
        and lane["canonical_instrument_id"] == s.instrument_id
        and s.state == "SELECTED_ACTIVE"
        and pub["selection_digests"]["LANE_3"] == s.integrity_digest
        and pub["topology_digest"] == pins["topology"]
        and r.integrity_digest == s.ranking_integrity_digest == pins["ranking"]
        and r.ranking_snapshot_id == s.ranking_snapshot_id
        and r.universe_snapshot_id == u.snapshot_id == pub["topology"]["universe_snapshot_id"]
        and (r.universe_source_digest, r.universe_payload_digest)
        == (u.source_digest, u.payload_digest)
        and [
            c.rank
            for c in r.ranked_candidates
            if (c.canonical_instrument_id, c.venue_native_id) == pair
            and c.eligibility_status == "ELIGIBLE"
        ]
        == [s.selected_rank]
        and sum(
            1
            for c in u.instruments
            if (c.canonical_instrument_id, c.venue_native_inst_id) == pair and c.eligibility
        )
        == 1
        and sources()[0] == pins,
        "SLOT3_ASSIGNMENT_CHANGED",
    )
    return dict(
        schema="slot3_public_book_plan.v1",
        authority="NONE",
        source="PUBLIC_OKX_EEA_FUTURES_AND_SWAP",
        run=run.identity(),
        revision=run.sha,
        lane="LANE_3",
        session=f"slot3-public-scheduled-{run.id}",
        instrument=s.instrument_id,
        native=s.venue_native_id,
        transition=pub["transition_id"],
        selection=s.integrity_digest,
        selection_id=s.selection_id,
        universe=u.snapshot_id,
        **pins,
        starts=max(
            run.created,
            utc(s.valid_from),
            utc(s.selected_at_wall_time),
            utc(s.selected_at_event_time),
        ),
        ends=min(deadline, utc(s.valid_until)),
        metric="full_book_spread_bps",
        policy_sha256=sha256(
            (REPO / "config/risk_liquidity_gate_paper.toml").read_bytes()
        ).hexdigest(),
        rule="first_valid_book_against_paper_spread_limit.v1",
        limit_bps=str(load_paper_liquidity_policy_v1(REPO).spread_limit_bps),
    )


def _path(root, run, name):
    require(type(run.id) is int and run.id > 0, "SLOT3_RUN")
    path = root / "slot3-public-v1" / str(run.id) / name
    require(path.is_absolute() and path.resolve() == path, "SLOT3_REDIRECT")
    return path


def _save(path, value):
    require_nonlive_write_paths_v1(path)
    publish_v1(path, value)
    require(read_v1(check_file(path)) == value, "SLOT3_READBACK")


def _stamp(path):
    stat = check_file(path).stat()
    return max(stat.st_mtime_ns, stat.st_ctime_ns)


def _plan(base, run):
    plan = _path(base, run, "plan.json")
    scope = _scope(base, run)
    if not plan.exists():
        require(not _path(base, run, "observation.json").exists(), "SLOT3_MISSING_PLAN")
        now = time.time_ns()
        require(scope["starts"] <= now / 1e9 < scope["ends"], "SLOT3_OUTSIDE_WINDOW")
        _save(plan, dict(scope=scope, registered_ns=now))
    original = read_v1(check_file(plan))
    require(
        type(original["registered_ns"]) is int
        and digest_v1(original["scope"]) == digest_v1(scope)
        and scope["starts"] <= original["registered_ns"] / 1e9 < scope["ends"],
        "SLOT3_PLAN_CHANGED",
    )
    return original


def _book_ns(packet):
    return int(decode(packet["sources"]["book"]["body"])["data"][0]["ts"]) * 1_000_000


def _verify(plan, packet):
    scope = plan["scope"]
    data = packet["subscription"]
    sub = Slot3SubscriptionV1(**dict(data, slot=RankedPaperSlotV1(**data["slot"])))
    frame = Slot3MarkFrameV1(**packet["frame"])
    require(
        packet["plan"] == digest_v1(plan)
        and sub.session == scope["session"]
        and (sub.slot.instrument_id, sub.slot.native_id) == (scope["instrument"], scope["native"])
        and (sub.selection_digest, sub.transition_id) == (scope["selection"], scope["transition"]),
        "SLOT3_WRONG_SOURCE",
    )
    obs = {}
    bodies = {}
    for name, row in packet["sources"].items():
        body = row["body"].encode()
        receipt = FreshPretradeGetTransportResultV1(payload=decode(body), **row["receipt"])
        require(
            receipt.transport_class == "FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1"
            and receipt.data_safety_source_kind == "real"
            and receipt.pretrade_decision_id == f"{sub.session}:{name}"
            and plan["registered_ns"] / 1e9 < utc(receipt.acquired_at_utc)
            and sha256(body).hexdigest() == receipt.body_sha256,
            "SLOT3_PUBLIC_ORIGINAL_REQUIRED",
        )
        bodies[name] = body
        obs[name] = receipt
    market = bind_zkp_paper_market_v1(
        obs,
        policy=load_paper_liquidity_policy_v1(REPO),
        observed_unix=packet["observed"],
        slot=sub.slot,
        original_bodies=bodies,
    )
    stamp = packet["checked_ns"]
    require(
        type(stamp) is int
        and plan["registered_ns"] < sub.ack_received_ns <= frame.received_ns <= stamp
        and stamp / 1e9 < scope["ends"],
        "SLOT3_TIME",
    )
    point = Slot3MarkStreamV1(sub).handoff(frame, context=market, now=stamp / 1e9)
    mark_ms = point.shadow_mark.provider_ts_ms
    book_ms = int(obs["book"].payload["data"][0]["ts"])
    require(
        plan["registered_ns"] < book_ms * 1_000_000 <= mark_ms * 1_000_000 <= frame.received_ns,
        "SLOT3_EVENT_TIME",
    )
    return point, market


def _record(context):
    rows = {}
    for key, value in context.source_observations.items():
        fields = asdict(value)
        fields.pop("payload")
        rows[key] = dict(receipt=fields, body=context.original_bodies[key].decode())
    return rows


class ScheduledSlot3ObservationV1:
    """Bind before observing. Retain the first complete sample once per run."""

    def __init__(self, base, run):
        self.base, self.run = base, run
        self.plan = _plan(base, run)

    def handoff(self, subscription, frame, *, context):
        stamp = time.time_ns()
        packet = dict(
            plan=digest_v1(self.plan),
            subscription=asdict(subscription),
            frame=asdict(frame),
            sources=_record(context),
            observed=context.observed_unix,
            checked_ns=stamp,
        )
        point, market = _verify(self.plan, packet)
        require(
            market == context and _plan(self.base, self.run) == self.plan, "SLOT3_CONTEXT_CHANGED"
        )
        path = _path(self.base, self.run, "observation.json")
        require(
            self.plan["registered_ns"]
            <= _stamp(_path(self.base, self.run, "plan.json"))
            < min(subscription.ack_received_ns, _book_ns(packet)),
            "SLOT3_LATE_PLAN",
        )
        _save(path, packet)
        return point


def _question(plan, packet):
    point, market = _verify(plan, packet)
    # The paper owner computes the full spread from both sides of this exact book.
    check = market.assess_quantity_v1(side="BUY", quantity=market.minimum_order_quantity)
    limited = "ZKP_PAPER_SPREAD_LIMIT" in check["reason_codes"]
    return dict(
        schema="slot3_prior_question.v1",
        receiver="A",
        authority="NONE",
        training_allowed=False,
        registration_allowed=False,
        productive_apply_authorized=False,
        observation=digest_v1(packet),
        plan=digest_v1(plan),
        scope=plan["scope"],
        observed_surface="PUBLIC_BOOK",
        fill_source="NO_FILL",
        mark_ms=point.shadow_mark.provider_ts_ms,
        mark_px=point.paper_input["mark_row"]["markPx"],
        book_sha256=point.book_sha256,
        book_time=market.book_event_unix,
        index_px=market.index_payload["data"][0]["idxPx"],
        minimum_contracts=str(market.minimum_order_quantity),
        best_bid_contracts=str(point.paper_book.bids[0][1]),
        best_ask_contracts=str(point.paper_book.asks[0][1]),
        quote_currency=market.slot.quote_currency,
        observed_bps=check["spread_bps"],
        exceeds_paper_limit=limited,
        question="CHECK_SPREAD_LIMIT" if limited else "CHECK_QUANTITY_DEPTH",
    )


def before_learning(base, store, run):
    """No sibling measurements. No fallback to a different contract or Demo."""
    cutoff = time.time_ns()
    result = _path(store, run, "question.json")
    observation = _path(base, run, "observation.json")
    plan_path = _path(base, run, "plan.json")
    _active(base)
    require(store == base.parent / "scheduled-learning-v1", "SLOT3_LEARNING_ROOT")
    require(not observation.exists() or plan_path.is_file(), "SLOT3_MISSING_PLAN")
    if result.exists():
        require(plan_path.is_file() and observation.is_file(), "SLOT3_MISSING_PARENT")
    if not (base / "inputs" / str(run.id) / "generation.json").is_file() and not plan_path.exists():
        _, deadline = review._snapshot(Journal(base / "receiver"), run)
        return dict(
            status="WAITING_FOR_ASSIGNMENT" if cutoff / 1e9 < deadline else "NO_OBSERVATION"
        )
    if not plan_path.exists():
        scope = _scope(base, run)
        return dict(
            status="WAITING_FOR_OBSERVATION" if cutoff / 1e9 < scope["ends"] else "NO_OBSERVATION"
        )
    plan = _plan(base, run)
    if not observation.exists():
        return dict(
            status="WAITING_FOR_OBSERVATION"
            if cutoff / 1e9 < plan["scope"]["ends"]
            else "NO_OBSERVATION"
        )
    known = _stamp(observation)
    if known >= cutoff and not result.exists():
        return dict(status="WAITING_FOR_KNOWLEDGE")
    packet = read_v1(check_file(observation))
    require(
        plan["registered_ns"]
        <= _stamp(plan_path)
        < min(
            packet["subscription"]["ack_received_ns"],
            _book_ns(packet),
        )
        <= packet["checked_ns"]
        <= known,
        "SLOT3_KNOWLEDGE",
    )
    question = _question(plan, packet)
    require(_stamp(observation) == known and _plan(base, run) == plan, "SLOT3_CHANGED")
    _active(base)
    record = dict(question=question, known_ns=known)
    if result.exists():
        old = read_v1(check_file(result))
        require(
            digest_v1(old["input"]) == digest_v1(record)
            and type(old["cutoff_ns"]) is int
            and known < old["cutoff_ns"] <= cutoff,
            "SLOT3_PIN_CHANGED",
        )
    else:
        old = dict(input=record, cutoff_ns=cutoff)
        _save(result, old)
    require(read_v1(check_file(result)) == old and _stamp(observation) == known, "SLOT3_CHANGED")
    return dict(
        status="QUESTION_READY",
        question=question["question"],
        instrument=plan["scope"]["instrument"],
        receipt=digest_v1(old),
        authority="NONE",
    )
