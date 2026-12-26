"""Replay the retained event order with the canonical G17, GGE and L8–L10 owners."""

from collections import Counter, defaultdict
from hashlib import sha256
from math import isclose, isfinite

from src.ops.aws_shadow_paper_testnet_okx_europe_compatibility_contract_v0 import (
    REQUIRED_DEMO_PUBLIC_WS_HOST,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
    extract_full_core_g17_pt1m_mark_ingest_fields_v1,
)
from src.ops.slot3_demo_mark_stream_v1 import DemoPushV1, DemoQuoteV1
from trading.master_v2.canonical_volatility_estimate_materializer_v1 import (
    compute_canonical_volatility_estimate_from_mark_prices_v1,
)
from trading.master_v2.canonical_volatility_runtime_mark_history_v1 import (
    CanonicalVolatilityRuntimeMarkHistoryHostV1,
)
from trading.master_v2.golden_geometry_engine_v1 import (
    compute_current_control_base_geometry_magnitude_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.contracts_v1 import (
    RunningReferenceStateV1,
    ScopeStateV1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.running_mechanics_pipeline_v1 import (
    run_running_mechanics_l8_through_l10_v1,
)
from trading.master_v2.naked_mv2_dp_regime_v1 import NakedRegimeV1

from .reaction import decision_measurements
from .sources import Invalid, decode, digest, one, require, token, utc


def retained_episode(s, entry, reviews):
    """Use the persisted episode for L5 provenance, never a made-up clock."""
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        read_occupied_scope_mark_snapshot_v1,
    )
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
        SNAPSHOT_FILENAME,
        NakedLayeredCoreDurableStateError,
        episode_from_snapshot_v1,
    )

    cursor = s.lane / "cursor/LANE_3"
    path = cursor / SNAPSHOT_FILENAME
    if not path.exists():
        s.gaps.add("L5_SNAPSHOT_MISSING")
        return None
    packet = s.read(path)
    try:
        require(packet == read_occupied_scope_mark_snapshot_v1(cursor), "L5_SNAPSHOT_SCOPE")
        episode = episode_from_snapshot_v1(
            packet["snapshot"], expected_instrument_id=s.reg.instrument_id
        )
    except NakedLayeredCoreDurableStateError as exc:
        raise Invalid("L5_SNAPSHOT_INVALID") from exc
    basis = episode.nullline
    require(
        episode.instrument_key.venue_instrument_id == s.reg.native_id
        and episode.scope is not None
        and basis.provenance_mark_epoch > 0
        and basis.nullline_price == entry["scope"]["l5_basis"],
        "L5_EPISODE_SCOPE",
    )
    terminal = packet["mark"]
    if not any(
        r["accepted"]
        and r["scope"]["snapshot_id"] == episode.snapshot_id
        and r["normalized_sha256"] == terminal["mark_payload_sha256"]
        and r["scope"]["scope_cycle"] == terminal["cycle_id"]
        and r["scope"]["position_episode"] == terminal["position_episode_id"]
        and r["event_unix"] == terminal["event_unix"]
        for r in reviews
    ):
        s.gaps.add("L5_SNAPSHOT_UNBOUND")
        return None
    return episode


def replay(instrument, regime, reference, mark, volatility, basis, *, basis_epoch):
    distance = compute_current_control_base_geometry_magnitude_v1(
        mark_price=mark, volatility_estimate=volatility
    )
    scope = ScopeStateV1(
        instrument_id=instrument,
        d_t=distance,
        nullline_price=basis,
        nullline_provenance_epoch=basis_epoch,
        generator_id="slot3-offline-replay",
        valid=True,
    )
    s = run_running_mechanics_l8_through_l10_v1(
        scope=scope,
        regime=NakedRegimeV1(regime),
        mark_price_m_t=mark,
        running_reference=RunningReferenceStateV1(
            instrument_id=instrument, reference_price_r_t=reference
        ),
    )
    return dict(
        regime_before=regime,
        regime=s.state_post.value,
        distance=s.d_t,
        counter_move=s.cm_t,
        switched=s.switch_condition_met,
        reference_before_reset=s.r_t_post,
        running_reference=mark if s.r_t_reset_performed else s.r_t_post,
    )


def entry_mark(s, row):
    version = token(row["card_version"])
    card = s.sealed(s.root / "instrument-cards/LANE_3/versions" / version / "market.json")
    raw = bytes.fromhex(card["sources"]["mark"]["original_hex"])
    payload = decode(raw)
    mark = one(payload["data"], "ENTRY_MARK_COUNT")
    require(
        card["version"] == version
        and card["cycle_id"] == row["cycle"]
        and card["session_id"] == s.reg.session_id
        and card["registration_digest"] == s.registration
        and card["binding"] == s.state["lane_bindings"]["LANE_3"]["bound"]
        and row["source_sha256"] == sha256(raw).hexdigest()
        and digest(payload) == row["normalized_sha256"]
        and mark["instId"] == s.reg.native_id
        and int(mark["ts"]) / 1000 == row["event_unix"]
        and float(mark["markPx"]) == row["mark"],
        "ENTRY_MARK_CHANGED",
    )
    return dict(
        event_ms=int(mark["ts"]),
        mark=row["mark"],
        cycle=row["cycle"],
        source=row["source_sha256"],
        status=row["status"],
        accepted=row["accepted"],
        card_version=version,
        received_unix=row["received_unix"],
    )


def volatility(s, context, ref):
    require(
        context["registration"] == s.registration
        and context["observation"]["cycle_id"] == ref["context_cycle"]
        and context["observation"]["observed_unix"] <= ref["received"],
        "CONTEXT_NOT_AVAILABLE",
    )
    for name in ("g17", "index"):
        raw = bytes.fromhex(context["originals"][name])
        row = context["rows"][name]
        require(
            sha256(raw).hexdigest() == row["body_sha256"] == ref[name + "_sha256"]
            and decode(raw) == row["payload"]
            and row["pretrade_decision_id"] == ref["context_cycle"]
            and utc(row["acquired_at_utc"]) <= ref["received"],
            "CONTEXT_SOURCE",
        )
    history = CanonicalVolatilityRuntimeMarkHistoryHostV1.from_persistence_dict_v1(
        context["history"]
    )
    window = history.trailing_window_records_v1()
    receipt = context["rows"]["g17"]
    extracted = extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        receipt["payload"],
        receive_or_capture_timestamp=receipt["acquired_at_utc"],
        venue=history.venue,
        canonical_instrument_id=history.canonical_instrument_id,
        venue_instrument_id=history.venue_instrument_id,
    )
    require(not extracted.failure_codes, "G17_SOURCE")
    bars = [(int(x.event_time_unix_seconds * 1000), x.mark_price) for x in extracted.samples]
    require(
        history.venue_instrument_id == s.reg.native_id
        and history.canonical_instrument_id == s.reg.instrument_id
        and len(window) == len(bars) == 61
        and bars[-1][0] == int(ref["event"] // 60 - 1) * 60000
        and all(
            r.is_final and (int(r.event_time.unix_seconds * 1000), r.mark_price) == b
            for r, b in zip(window, bars, strict=True)
        ),
        "G17_WINDOW",
    )
    return float(
        compute_canonical_volatility_estimate_from_mark_prices_v1(
            history.mark_price_series_v1().iloc[-61:]
        ).iloc[-1]
    )


def frames(s, quote, generation, *, rejected=False):
    mark = DemoPushV1(**quote["mark"])
    book = DemoPushV1(**quote["book"])
    if not rejected:
        DemoQuoteV1(mark, book).validate_v1(mark.received)
    for channel, push in (("mark-price", mark), ("books5", book)):
        frame = s.read(s.obs / "stream/sources" / (token(push.digest) + ".json"))
        packet = decode(push.body)
        require(
            frame == dict(raw=push.body, endpoint=REQUIRED_DEMO_PUBLIC_WS_HOST)
            and sha256(push.body.encode()).hexdigest() == push.digest
            and push.generation == generation
            and packet["arg"]["channel"] == channel
            and packet["arg"]["instId"] == s.reg.native_id
            and push.row in packet["data"],
            "FOREIGN_FRAME",
        )
    require(mark.row["instId"] == s.reg.native_id, "FOREIGN_MARK")
    return mark, book


def source_key(ref):
    return ref["generation"], ref["mark_sha256"], ref["book_sha256"], ref["received_mono_ns"]


def rejected_input(s, event, status, seq, generation, quote):
    # A rejected push can already have been stale at reception. Verify its
    # originals and disposition without admitting the quote for replay.
    mark, book = frames(s, quote, generation, rejected=True)
    ref = event["source"]
    require(
        source_key(ref) == (generation, mark.digest, book.digest, mark.monotonic_ns)
        and ref["event"] == mark.event
        and ref["received"] == mark.received
        and isinstance(event["reason"], str)
        and event["reason"]
        and status == "REJECTED:" + event["reason"],
        "REJECTION_SOURCE",
    )
    return dict(
        sequence=seq,
        generation=generation,
        mark_sha256=mark.digest,
        book_sha256=book.digest,
        event_ms=int(mark.row["ts"]),
        received_monotonic_ns=mark.monotonic_ns,
        reason=event["reason"],
    )


def trace_mark(s, row, mark, book, contexts, cache):
    ref = row["source_ref"]
    cycle = row["cycle"]
    norm = digest(
        dict(
            code="0",
            data=[mark.row],
            slot3_demo_ws=dict(endpoint=REQUIRED_DEMO_PUBLIC_WS_HOST, source_sha256=mark.digest),
        )
    )
    require(
        ref["mark_sha256"] == row["source_sha256"] == mark.digest
        and ref["book_sha256"] == row["book_sha256"] == book.digest
        and ref["generation"] == mark.generation
        and ref["received_mono_ns"] == mark.monotonic_ns
        and ref.get("received_process_clock") == mark.process_clock
        and ref["event"] == row["event_unix"] == mark.event
        and ref["received"] == mark.received
        and abs(mark.received - row["received_unix"]) <= 0.000001
        and row["normalized_sha256"] == norm
        and row["mark"] == float(mark.row["markPx"])
        and cycle == ref["context_cycle"] + ":ws:" + mark.digest + ":" + digest(mark.row),
        "SOURCE_LINK",
    )
    core = one(s.by_cycle[("core_input", cycle)], "CORE_PARENT")
    require(core["source"] == ref, "CORE_INPUT_CHANGED")
    candidates = contexts[ref["context_cycle"]]
    context = one(candidates, "CONTEXT_AMBIGUOUS")
    require(context["observation"]["observed_unix"] <= mark.received, "FUTURE_CONTEXT")
    key = (ref["context_cycle"], ref["g17_sha256"], ref["index_sha256"], int(mark.event // 60))
    if key not in cache:
        cache[key] = volatility(s, context, ref)
    sigma = cache[key]
    scope = row["scope"]
    require(scope["scope_cycle"] == cycle + ":LANE_3:LANE_3", "SCOPE_CYCLE")
    seals = s.by_cycle[("l10_seal_read", cycle)]
    require(len(seals) <= 1 and (scope["switched"] or not seals), "EXTRA_L10")
    seal = None
    if seals:
        event = seals[0]
        require(
            event["scope_cycle"] == scope["scope_cycle"]
            and event["normalized_sha256"] == norm
            and event["mark_event_unix"] == mark.event,
            "L10_IDENTITY",
        )
        seal = token(event["seal"], 32)
    elif scope["switched"]:
        s.gaps.add("MISSING_L10_READBACK")

    def local_ms(end):
        if end["process_clock"] != core["process_clock"]:
            return None
        delta = end["monotonic_ns"] - core["monotonic_ns"]
        require(delta >= 0, "NEGATIVE_CORE_ELAPSED")
        return delta / 1_000_000

    return dict(
        core_to_review_ms=local_ms(row),
        core_input_unix=core["observed_unix"],
        pending_at_dispatch=ref["pending_count"],
        core_to_seal_read_ms=local_ms(seals[0]) if seals else None,
        seal_read_unix=seals[0]["observed_unix"] if seals else None,
        event_ms=int(mark.row["ts"]),
        received_unix=mark.received,
        received_monotonic_ns=mark.monotonic_ns,
        book_event_ms=int(book.row["ts"]),
        book_received_unix=book.received,
        g17_sample_count=61,
        index_sha256=ref["index_sha256"],
        context_known_unix=candidates[0]["observation"]["observed_unix"],
        cycle=cycle,
        scope_cycle=scope["scope_cycle"],
        mark=row["mark"],
        mark_sha256=mark.digest,
        book_sha256=book.digest,
        generation=mark.generation,
        g17_sha256=ref["g17_sha256"],
        volatility=sigma,
        normalized_sha256=norm,
        episode=scope["position_episode"],
        seal=seal,
        observed=row["status"],
        **decision_measurements(s, mark, core, row, seals),
        source_digest=digest(ref),
    )


def opening_exclusion(s, status, seq, generation, quote):
    mark, book = frames(s, quote, generation)
    fields = status.split(":")
    require(len(fields) == 4 and fields[3].isdecimal(), "OPENING_EXCLUSION_FORMAT")
    _, reason, episode, stamp = fields
    opening = int(stamp)
    event = int(mark.row["ts"])
    require(
        opening > 0
        and ((reason == "BEFORE" and event < opening) or (reason == "TIED" and event == opening)),
        "OPENING_EXCLUSION_TIME",
    )
    return dict(
        sequence=seq,
        generation=generation,
        episode=token(episode),
        opening_ms=opening,
        event_ms=event,
        reason=reason,
        mark_sha256=mark.digest,
        book_sha256=book.digest,
        mark=mark.row["markPx"],
        received_unix=mark.received,
    )


def market(s):
    reviews = [e for e in s.events if e["stage"] == "mark_review"]
    require(
        all(e["source_family"] in ("demo_rest_mark", "demo_ws_mark") for e in reviews),
        "PRICE_FAMILY",
    )
    cards = [e for e in reviews if e["source_family"] == "demo_rest_mark"]
    rest = [entry_mark(s, e) for e in sorted(cards, key=lambda e: e["observed_unix"])]
    entries = [r for r in cards if r["status"] == "ENTRY_DECIDED" and r["accepted"]]
    ws = [r for r in reviews if r["source_family"] == "demo_ws_mark"]
    notices = Counter(e["status"] for e in s.notices)
    report = dict(
        entry_marks=rest,
        marks=[],
        notices=dict(notices),
        rejected_marks=sum(e["stage"] == "rejected_mark" and "cycle" in e for e in s.events),
        switches=0,
        holds=0,
        tied_events=0,
        unreviewed=0,
    )
    # Only pre-Core rejections lack a cycle. Entry and policy rejections
    # already have their own cycle and must never consume a FIFO receipt.
    rejected = defaultdict(list)
    for event in s.by_cycle[("rejected_mark", None)]:
        rejected[source_key(event["source"])].append(event)
    core_inputs = {source_key(e["source"]) for e in s.events if e["stage"] == "core_input"}
    index = defaultdict(list)
    for row in ws:
        index[
            (
                row["source_sha256"],
                row["book_sha256"],
                row["source_ref"]["generation"],
                row["event_unix"],
                row["mark"],
            )
        ].append(row)
    if set(notices) & {
        "SLOT3_PUSH_BACKLOG_GAP",
        "STREAM_SUSPENDED",
        "MARK_WITHOUT_BOOK",
        "SLOT3_PUSH_RECONNECT_GAP",
        "CONNECTION_LOST",
    }:
        s.gaps.add("STREAM_GAP")
    if not ws and not (s.obs / "stream/inbox.sqlite3").exists():
        if rejected:
            s.gaps.add("UNBOUND_REJECTION")
        if s.control["phase"] == "CLOSED":
            s.gaps.add("NO_WS_EVIDENCE")
        return report
    if len(entries) > 1 and s.control["phase"] == "CLOSED":
        # A decision can fail capital admission before any reservation exists.
        # Only the bound cycle can seed replay. sequence() checks its original
        # reservation, envelope, decision and execution against the journal.
        released = {
            h["reservation_id"]
            for h in s.state["reservations"]
            if h["terminal_reason"] == "VERIFIED_UNSENT_DEMO_ENTRY"
        }
        plan = one(
            [
                e
                for e in s.events
                if e["stage"] == "entry_plan_bound" and e["reservation"] not in released
            ],
            "ENTRY_PLAN_MISSING",
        )
        entries = [r for r in entries if r["cycle"] == plan["cycle"]]
    entry = one(entries, "ENTRY_REFERENCE_REQUIRED")
    prior = entry["scope"]
    retained = retained_episode(s, entry, ws) if any(r["accepted"] for r in ws) else None
    basis = retained.nullline if retained is not None else None
    if basis is not None:
        report["l5_basis"] = basis.nullline_price
        report["l5_observation_epoch"] = basis.provenance_mark_epoch
    with s.database(s.obs / "stream/inbox.sqlite3") as db:
        require(
            db.execute("SELECT id,digest FROM binding").fetchall() == [(1, s.registration)],
            "INBOX_SCOPE",
        )
        contexts = defaultdict(list)
        cache = {}
        for key, raw in db.execute("SELECT digest,packet FROM contexts"):
            obj = decode(raw)
            require(digest(obj) == key and obj["registration"] == s.registration, "CONTEXT_DIGEST")
            contexts[obj["observation"]["cycle_id"]].append(obj)
        previous = -1
        used = set()
        for seq, generation, raw, status in db.execute(
            "SELECT id,generation,quote,status FROM marks ORDER BY id"
        ):
            quote = decode(raw)
            candidates = index[
                (
                    quote["mark"]["digest"],
                    quote["book"]["digest"],
                    generation,
                    int(quote["mark"]["row"]["ts"]) / 1000,
                    float(quote["mark"]["row"]["markPx"]),
                )
            ]
            if status and status.startswith("OPENING_EXCLUDED:"):
                require(not candidates, "REVIEWED_EXCLUDED_MARK")
                omitted = opening_exclusion(s, status, seq, generation, quote)
                require(omitted["event_ms"] >= previous, "EXCHANGE_TIME_REGRESSION")
                report.setdefault("opening_exclusions", []).append(omitted)
                # The core did not run. Its previous scope must survive this row.
                continue
            if status and status.startswith("REJECTED:"):
                key = (
                    generation,
                    quote["mark"]["digest"],
                    quote["book"]["digest"],
                    quote["mark"]["monotonic_ns"],
                )
                require(not candidates and key not in core_inputs, "REVIEWED_REJECTION")
                if key in rejected:
                    event = one(rejected.pop(key), "DUPLICATE_REJECTION")
                    item = rejected_input(s, event, status, seq, generation, quote)
                    report.setdefault("rejected_inputs", []).append(item)
                    report["rejected_marks"] += 1
                    # No Core step occurred. Keep the last confirmed scope.
                    continue
            if not candidates or not status:
                report["unreviewed"] += 1
                s.gaps.add("INBOX_WITHOUT_RESULT")
                prior = None
                continue
            row = one(candidates, "DUPLICATE_REVIEW")
            require(row["cycle"] not in used, "DUPLICATE_MARK")
            used.add(row["cycle"])
            if not row["accepted"]:
                if not s.by_cycle[("rejected_mark", row["cycle"])]:
                    report["rejected_marks"] += 1
                continue
            mark, book = frames(s, quote, generation)
            item = trace_mark(s, row, mark, book, contexts, cache)
            current = item["event_ms"]
            require(current >= previous, "EXCHANGE_TIME_REGRESSION")
            report["tied_events"] += int(current == previous)
            previous = current
            scope = row["scope"]
            require(
                type(scope["l5_basis"]) in (int, float)
                and isfinite(scope["l5_basis"])
                and scope["l5_basis"] == entry["scope"]["l5_basis"]
                and scope["l5_basis"] > 0,
                "SCOPE_INITIAL_PRICE_CHANGED",
            )
            item.update(sequence=seq, receipt_status=status, recorded=scope, replay="OPEN")
            if prior and basis is not None:
                check = replay(
                    s.reg.instrument_id,
                    prior["regime"],
                    prior["running_reference"],
                    row["mark"],
                    item["volatility"],
                    basis.nullline_price,
                    basis_epoch=basis.provenance_mark_epoch,
                )
                require(
                    all(check[k] == scope[k] for k in ("regime", "regime_before", "switched"))
                    and (not check["switched"] or scope["running_reference"] == row["mark"])
                    and all(
                        isclose(check[k], scope[k], rel_tol=1e-12, abs_tol=1e-14)
                        for k in ("distance", "counter_move", "running_reference")
                    ),
                    "SCOPE_REPLAY_MISMATCH",
                )
                item["replay"] = "MATCH"
                if "timing" in item:
                    # The stored reference has already reset on a switch. Use L8 before reset.
                    item["reference_before_reset"] = check["reference_before_reset"]
                    sign = -1 if check["regime_before"] == "bull" else 1
                    item["boundary_price"] = (
                        check["reference_before_reset"] + sign * check["distance"]
                    )
                report["switches" if check["switched"] else "holds"] += 1
            prior = scope
            report["marks"].append(item)
        if len(used) != len(ws):
            s.gaps.add("UNBOUND_WS_REVIEW")
        if rejected:
            s.gaps.add("UNBOUND_REJECTION")
        if retained is not None and report["marks"]:
            require(
                report["marks"][-1]["recorded"]["snapshot_id"] == retained.snapshot_id,
                "L5_SNAPSHOT_ORDER",
            )
    return report
