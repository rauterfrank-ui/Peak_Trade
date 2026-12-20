"""Reconstruct Paper inputs read-only. B binds the closed episodes, DDO the intervening decisions."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

from scripts.ops import prepare_scheduled_learning_v1 as source
from scripts.ops.observe_paper_scope_returns_v1 import _switch
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments.scheduled_double_play_v1 import Point
from src.ops.bounded_peaktrade_system_composition_v1 import scheduled_turn_observer_v1 as turn
from src.ops.bounded_peaktrade_system_composition_v1 import (
    slot2_paper_scope_watch_v1 as watch,
    zkp_paper_continuation_v1 as pc,
)
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
    Slot2PaperDdoHandoff,
    canonical_digest_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import (
    _Archive,
    ProductiveFuturesAccountingSessionV1,
)
from src.ops.opening_funding_ws_v1 import restore_receipt
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    SNAPSHOT_FILENAME,
    read_occupied_scope_mark_snapshot_v1,
    _snapshot_digest,
)


def _index(root):
    decisions = {}
    opening = None
    for path in (root / "public").glob("*/result.json"):
        result = source._read(path)
        if result["status"] == "FIRST_FILL_BOOKED":
            require(opening is None, "TURN_TWO_OPENINGS")
            opening = path.parent
        if result["status"] in ("WAIT", "NET_REVERSAL_BOOKED"):
            key = result["decision_id"]
            require(key not in decisions, "TURN_DUPLICATE")
            decisions[key] = (path.parent, result)
    require(opening is not None, "TURN_OPENING")
    return opening, decisions


def _distance(slot, candles, received, price, lineage, cache):
    # G17 consumes only finalized mark samples. Reuse an identical final prefix.
    key = canonical_digest_v1(watch.mk._finalized_rows(candles))
    if key not in cache:
        g = watch.mk.extract_full_core_g17_pt1m_mark_ingest_fields_v1(
            candles,
            venue="okx_eea",
            canonical_instrument_id=slot.instrument_id,
            venue_instrument_id=slot.native_id,
            receive_or_capture_timestamp=received,
        )
        require(not g.failure_codes and g.samples, "TURN_G17")
        c1 = g.samples[-1].event_time_unix_seconds
        cache[key] = (c1, watch._distance(slot, g.samples, c1, 1.0, lineage))
    c1, sigma = cache[key]
    require(c1 + 60 <= datetime.fromisoformat(received).timestamp(), "TURN_LOOKAHEAD")
    return price * sigma


def _initial(archive, folder, last, count, cache):
    # Only the constant initialization fields survive in the last snapshot.
    # The first recorded DDO digest must authenticate the reconstructed parent.
    original = archive.read("opening-plan.json")
    receipt = source._read(folder / "receipts.json")["mark-candles"]
    raw = source._input(folder / "mark-candles.json").read_bytes()
    require(
        sha256(raw).hexdigest()
        == receipt["body_sha256"]
        == original["source_hashes"]["mark-candles"],
        "TURN_FIRST_CANDLES",
    )
    price = float(original["fill"]["mark_price"])
    snapshot = deepcopy(last["snapshot"])
    snapshot["mechanical_step_count"] -= count
    snapshot["regime"] = "bull" if original["fill"]["side"] == "BUY" else "bear"
    snapshot["running_reference"]["reference_price_r_t"] = price
    snapshot["scope"]["d_t"] = _distance(
        archive.slot,
        source._read(folder / "mark-candles.json"),
        receipt["acquired_at_utc"],
        price,
        original["source_hashes"]["mark"],
        cache,
    )
    snapshot["snapshot_id"] = _snapshot_digest(snapshot)
    return dict(snapshot=snapshot, mark=dict(event_unix=original["mark_event_unix"], prices=[]))


def _advance(prior, batch, market, cache):
    price = float(market.mark)
    distance = _distance(
        market.slot, market.g17_payload, market.g17_acquired_at, price, batch["mark_hash"], cache
    )
    before = prior["snapshot"]
    step = watch._step(before, market.slot.instrument_id, price, distance)
    old = prior["mark"]
    prices = old["prices"] if old["event_unix"] == batch["event"] else []
    require(old["event_unix"] <= batch["event"] and price not in prices, "TURN_MARK_ORDER")
    mark = dict(
        event_unix=batch["event"],
        prices=[*prices, price],
        position_episode_id=batch["episode"],
        pending_close_episode_id=None,
        pending_reversal_episode_id=batch["episode"] if step.switch_condition_met else None,
        previous_snapshot_id=before["snapshot_id"],
        mark_payload_sha256=canonical_digest_v1(market.mark_payload),
        regime_pre=before["regime"],
        switch_condition_met=step.switch_condition_met,
        counter_move=step.cm_t,
        seal_id=batch["seal"],
        cycle_id=batch["cycle"],
    )
    state = dict(snapshot=watch.episode_to_snapshot_v1(step.episode), mark=mark)
    state["digest"] = _snapshot_digest(state)
    require(
        state["digest"] == batch["scope"]
        and batch["switched"] == step.switch_condition_met
        and batch["regime"] == state["snapshot"]["regime"],
        "TURN_SCOPE",
    )
    return state


def _market(archive, policy, folder, result, batch, record):
    if record:
        plan = record["plan"]
        stamp = record["fill"]["event_time_unix"]
        market = pc.read_slot2_reversal_market_v1(
            plan, slot=archive.slot, session=archive.root.name, policy=policy, stamp=stamp
        )
        require(result["status"] == "NET_REVERSAL_BOOKED", "TURN_BOOKING")
    else:
        require(
            result["status"] == "WAIT"
            and result["decision_outcome"] == "hold"
            and result["episode_id"] == batch["episode"],
            "TURN_WAIT",
        )
        market, stamp = _archived_market(archive, policy, folder)
    require(
        all(
            market.source_observations[k].pretrade_decision_id
            == f"{archive.root.name}:{folder.name}:{k}"
            for k in ("book", "mark")
        ),
        "TURN_EXECUTION_ID",
    )
    return market, stamp


def _archived_market(archive, policy, folder):
    receipts = source._read(folder / "receipts.json")
    observations = {}
    bodies = {}
    queries = watch.mk.zkp_public_queries_v1(policy.adv_days, slot=archive.slot)
    for name, meta in receipts.items():
        require(
            name in queries,
            "TURN_QUERY",
        )
        raw = source._input(folder / (name + ".json")).read_bytes()
        require(sha256(raw).hexdigest() == meta["body_sha256"], "TURN_RECEIPT")
        observations[name] = restore_receipt(
            name, {k: v for k, v in meta.items() if k != "file"}, raw
        )
        bodies[name] = raw
    # A hold has no fill clock. Use availability of the last original input,
    # never a lag measured from later executions.
    stamp = max(
        datetime.fromisoformat(m.acquired_at_utc).timestamp() for m in observations.values()
    )
    selection = None
    proof = source._read(folder / "result.json").get("funding_selection")
    if proof:
        from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
            Slot5FundingSelection,
            FundingSelection,
            FundingGet,
        )
        import re

        session, key, kind = proof["selected"]["request_id"].split(":")
        require(
            session == archive.root.name
            and re.fullmatch("[a-f0-9]{32}", key)
            and kind == "funding",
            "TURN_FUNDING_SCOPE",
        )
        parent = archive.root / "public" / key
        meta = source._read(parent / "receipts.json")["funding"]
        raw = source._input(parent / "funding.json").read_bytes()
        require(sha256(raw).hexdigest() == meta["body_sha256"], "TURN_FUNDING_HASH")
        receipt = restore_receipt("funding", {k: v for k, v in meta.items() if k != "file"}, raw)
        owner = Slot5FundingSelection if archive.slot.lane_id == "LANE_5" else FundingSelection
        selection = owner(
            session,
            archive.slot.native_id,
            FundingGet(observations["funding"], bodies["funding"]),
            FundingGet(receipt, raw),
        )
        selection.validate(archive.slot, stamp, observations["mark"].pretrade_decision_id)
        require(selection.evidence() == proof, "TURN_FUNDING_SELECTION")
        observations["funding"], bodies["funding"] = receipt, raw
    market = watch.mk.bind_replay_candle_pair_v1(
        observations,
        slot=archive.slot,
        policy=policy,
        observed_unix=stamp,
        original_bodies=bodies,
    )
    market = replace(market, original_bodies=bodies, funding_selection=selection)
    return market, stamp


def _trigger(archive, policy, folder, batch, market, record, blocked):
    if record and market.source_hashes["mark"] != batch["mark_hash"]:
        # The pending switch can wait for liquidity. Rebuild scope only from
        # the original blocked decision, keeping execution on the later book.
        matches = blocked.get((batch["mark_hash"], batch["received"]), [])
        require(len(matches) == 1, "TURN_TRIGGER_SOURCE")
        folder = matches[0]
        trigger, observed = _archived_market(archive, policy, folder)
        require(
            trigger.market_event_unix < market.market_event_unix
            and observed < market.observed_unix,
            "TURN_TRIGGER_ORDER",
        )
        market = trigger
    require(
        market.mark_acquired_at == batch["received"]
        and market.market_event_unix == batch["event"]
        and market.source_hashes["mark"] == batch["mark_hash"]
        and all(
            market.source_observations[k].pretrade_decision_id
            == f"{archive.root.name}:{folder.name}:{k}"
            for k in ("book", "mark")
        ),
        "TURN_MARKET",
    )
    return market


def _blocked_sources(root):
    blocked = {}
    for path in (root / "public").glob("*/result.json"):
        if source._read(path)["status"] == "REVERSAL_BLOCKED":
            meta = source._read(path.parent / "receipts.json")["mark"]
            blocked.setdefault((meta["body_sha256"], meta["acquired_at_utc"]), []).append(
                path.parent
            )
    return blocked


def _position(archive, identity):
    _, history = archive.episode(identity)
    account = ProductiveFuturesAccountingSessionV1.from_durable_dict(
        history["accounting_checkpoint"]
    )
    sign = 1 if identity.position_side == "long" else -1
    return account, account.position.qty * sign


def _point(archive, b, packet, market, stamp, result, state, position, budget, bound, switch):
    account, old = position
    distance = D(str(state["snapshot"]["scope"]["d_t"]))
    blocked = ()
    booked = None
    if switch:
        require(
            old == switch["before"]
            and distance == switch["distance"]
            and market.mark == switch["mark"],
            "TURN_SIDE",
        )
        new = switch["after"]
        booked = switch["amount"] * (1 if new < 0 else -1) - switch["fee"]
    else:
        planner = pc.PaperReversalPlannerV1(account, budget, bound, market.trade_deadline)
        proposal = planner.prepare(
            market,
            lambda: stamp,
            "long" if old > 0 else "short",
            distance,
            decision_id=b["decision"],
            # A hold has no original reverse assessment. This names only
            # the offline counterfactual, never an original order input.
            assessment_digest=canonical_digest_v1(
                dict(
                    kind="OFFLINE_HOLD_PROBE",
                    decision=b["decision"],
                    cursor=result["cursor_digest"],
                    scope=b["scope"],
                )
            ),
        )
        if "fill_terms" in proposal:
            proposal = pc.price_slot2_reversal_v1(proposal, market, account, budget)
        new = D(proposal["target_contracts"]) if "fill_terms" in proposal else None
        if new is None:
            blocked = tuple(proposal["reason_codes"])
        else:
            terms = proposal["fill_terms"]
            amount = market.book.execution_v1(terms["side"], abs(new - old))
            require(
                amount
                and terms["notional"] == amount[1] * archive.contract_size
                and terms["fee"] == terms["notional"] * archive.fee_rate,
                "TURN_PROBE_COST",
            )
    require((old > 0) == (state["mark"]["regime_pre"] == "bull"), "TURN_REGIME")
    return Point(
        decision=b["decision"],
        episode=b["episode"],
        cycle=b["cycle"],
        source=canonical_digest_v1(
            dict(ddo=packet["digest"], inputs=market.source_hashes, result=result)
        ),
        observed=market.observed_unix,
        stamp=stamp,
        book_time=market.book_event_unix,
        deadline=market.trade_deadline,
        mark=market.mark,
        distance=distance,
        counter=D(str(state["mark"]["counter_move"])),
        old=old,
        target=new,
        switched=b["switched"],
        book=market.book,
        fee=archive.fee_rate,
        unit=archive.contract_size,
        booked=booked,
        blocked=blocked,
    )


def capture(root, packet, *, switches_out=None):
    slot = packet["identity"]["slot"]
    require(
        slot in (2, 5)
        and root.name == packet["identity"]["session"]
        and packet["source"]["open_successor_excluded"] is True
        and packet["source"]["kind"] == "SIMULATED_CLOSED_EPISODES",
        "TURN_SOURCE",
    )
    lane = f"LANE_{slot}"
    archive = _Archive(root, lane)
    profile = archive.profile
    policy = pc.load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])
    budget = pc.load_slot_entry_budget_v1(Path(pc._BUDGET_POLICY))
    bound = pc.BoundInstrumentV1(**profile["instrument_binding"])
    require(
        profile["contract"]["contract_type"] == "linear"
        and archive.fee_rate == watch.mk.PAPER_FEE_RATE
        and budget.to_dict_v1() == profile["entry_budget"]
        and packet["instrument"] == archive.slot.instrument_id,
        "TURN_PROFILE",
    )
    handoff = Slot2PaperDdoHandoff(root, canonical_digest_v1(profile), lane)
    context = handoff._context()
    status = source._read(handoff.directory / "status.json")
    require(
        context["revision"] == packet["revision"]
        and context["instrument"] == packet["native"]
        and status["context"] == context
        and status["status"] == "DDO_VERIFIED"
        and not status["pending"],
        "TURN_DDO",
    )
    bookings = handoff._bookings(context)
    chain = archive.closed()
    episodes = packet["source"]["episodes"]
    require(
        list(chain) == [ep["episode"] for ep in episodes] and len(episodes) == len(bookings[0]) > 0,
        "TURN_EPISODES",
    )
    positions = {}
    switches = {}
    for ep, (identity, successor, record) in zip(episodes, chain.values(), strict=True):
        s = _switch(ep, record, slot)
        require(bookings[0][s["decision"]] == record, "TURN_CHAIN")
        positions[identity.episode_id] = _position(archive, identity)
        switches[s["decision"]] = s
    positions[successor.episode_id] = _position(archive, successor)
    opening, decisions = _index(root)
    blocked = _blocked_sources(root)
    paths = sorted((handoff.directory / "cycles").glob("*.json"))
    require(len(paths) == len(decisions) == status["packets"], "TURN_COVERAGE")
    cache = {}
    source._input(handoff.ledger_path.parent / SNAPSHOT_FILENAME)
    last = read_occupied_scope_mark_snapshot_v1(handoff.ledger_path.parent)
    state = _initial(archive, opening, last, len(paths), cache)
    for path in paths:
        packet = handoff._read_packet(source._input(path), context)
        b = packet["batch"]
        handoff._check_booking(b, bookings)
        handoff._validate_rows(b)
        require(
            source._read(handoff.directory / "receipts" / path.name)
            == dict(
                batch=packet["digest"],
                decision=b["decision"],
                records=[r["record_id"] for r in b["records"]],
                status="DDO_APPENDED",
                authority="NONE",
            ),
            "TURN_DDO_ACK",
        )
        record = bookings[0].get(b["decision"])
        require(b["switched"] == (record is not None), "TURN_PENDING")
        if record:
            require(
                any(
                    r["authority_owner"] == "trading.master_v2.double_play_entry_exit_policy_v0"
                    and any(
                        k["code"] == "l10_scope_switch_exit:" + b["seal"] for k in r["reason_codes"]
                    )
                    for r in b["records"]
                ),
                "TURN_L10",
            )
        folder, result = decisions.pop(b["decision"])
        market, stamp = _market(archive, policy, folder, result, b, record)
        trigger = _trigger(archive, policy, folder, b, market, record, blocked)
        if record and switches_out is not None:
            switches_out[b["decision"]] = dict(
                packet=turn.packet(packet, market),
                retry=trigger is not market or "retry_review" in record["plan"],
                contract=turn.contract(profile),
                unit=str(archive.contract_size),
            )
        state = _advance(state, b, trigger, cache)
        yield _point(
            archive,
            b,
            packet,
            market,
            stamp,
            result,
            state,
            positions[b["episode"]],
            budget,
            bound,
            switches.pop(b["decision"], None),
        )
    require(
        state == last
        and not decisions
        and not switches
        and archive.manifest.read_bytes() == archive.manifest_raw,
        "TURN_FINAL",
    )
