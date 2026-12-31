"""Prospective 08c prefix. Only an external author's explicit poll can acquire pages."""

import json
import os
import re
import time
from contextlib import closing
from dataclasses import replace
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_requests_v1 as dispatch
from scripts.ops import offline_schedule_freshness_v1 as fresh
from scripts.ops import offline_schedule_market_v1 as market
from scripts.ops import offline_schedule_provenance_v1 as trace
from scripts.ops import offline_schedule_regimes_v1 as regimes
from scripts.ops import offline_schedule_stream_v1 as streams
from src.experiments import scheduled_core_learning_v1 as core
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    strict_json_v1,
)
from src.ops.decision_config_ownership_and_consumer_closure_v1 import canonical_values_v1 as config
from src.ops.first_entry_mark_clock_v2 import run_first_entry_mark_cycle_v2
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1 as typed_history,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1 as offline,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.master_v2.double_play_composition_matrix_v1 import (
    serialize_composition_result_canonical,
)
from trading.master_v2 import double_play_composition_matrix_v1 as matrix
from trading.master_v2 import survival_assessment_v1 as survival
from trading.master_v2 import suitability_binding_v1 as suitability
from trading.master_v2.directional_assessment_v1 import with_computed_directional_assessment_digest
from trading.master_v2.deterministic_scope_event_generator_v1 import (
    with_computed_scope_event_digest,
)

s, h, ctx = trace.s, trace.h, trace.ctx
check, read, clock = trace._check, trace._read, trace.roles._clock
MS = regimes.MS
ORIGINS = regimes.ORIGINS


def bind(result, policy, series, first):
    check(
        "journal" in result and policy["config"] == config.canonical_decision_config_digest_v1(),
        "PREFIX_CONFIG",
    )
    journal = result["journal"]
    regimes.validate(policy, result["channels"], journal["policy"]["lead_ns"])
    for day in journal["calendar"].values():
        choice = first[day["day"]]["choice"]
        native = day["window"]["native"]
        product = products.slot(native)
        if "gap_fit" in policy.get("freshness", {}):
            fresh.gap(policy, "book", native)
            check(
                policy["freshness"]["gap_fit"]["frozen_ns"]
                < ctx._at(policy["calibration"]["known"]),
                "FIT_FROZEN",
            )
        check(
            choice.get("xperp") == day["window"].get("xperp")
            and choice["lane"] == "LANE_3"
            and choice["authority"] == "NONE"
            and choice["revision"] == series["revision"]
            and day["instrument"] == product.instrument_id
            and ctx._at(policy["calibration"]["known"]) < day["preparation_ns"],
            "PREFIX_SELECTION",
        )
        day["selection"] = choice
        # Resolve the original IDs once. The topology digest and the rank
        # digest identify other objects and must not stand in for these IDs.
        original = market.owner.load_and_validate_selection_v1(
            Path(first[day["day"]]["source"]) / "topology" / "LANE_3",
            expected_repository_sha=choice["revision"],
        )
        pick = original.selection
        check(
            original.ok
            and pick.state == "SELECTED_ACTIVE"
            and pick.instrument_id == day["instrument"]
            and pick.venue_native_id == native
            and pick.integrity_digest == choice["selections"]["LANE_3"]
            and pick.ranking_integrity_digest == choice["ranking"]
            and pick.selection_id
            and pick.ranking_snapshot_id,
            "PREFIX_FIRST",
        )
        day["selection_id"] = pick.selection_id
        day["ranking_snapshot_id"] = pick.ranking_snapshot_id
    result["preparation"] = policy


def _requests(native, close, count):
    product = products.slot(native)
    typed = dict(instType=product.instrument_type, instId=native)
    one = dict(instId=native)
    yield "venue", "/api/v5/public/instruments", typed
    for role, limit in (("marks", "61"), ("candles", "100")):
        path = (
            "/api/v5/market/history-mark-price-candles"
            if role == "marks"
            else "/api/v5/market/history-candles"
        )
        yield role, path, dict(**one, bar="1m", after=str(close // MS), limit=limit)
    yield "settled", "/api/v5/public/funding-rate-history", dict(**one, limit="1")
    yield "funding", "/api/v5/public/funding-rate", one
    yield "ticker", "/api/v5/market/ticker", one
    yield "oi", "/api/v5/public/open-interest", typed
    for _ in range(count):
        yield "book", "/api/v5/market/books", dict(**one, sz="50")
        yield "index", "/api/v5/market/index-tickers", dict(instId=product.index_id)
        yield "mark", "/api/v5/public/mark-price", typed


def requests_for(native, close, policy):
    """The first book opens the stream before short-lived HTTP inputs, never after Mark."""
    requests = list(_requests(native, close, policy["samples"]))
    if not streams.enabled(native, policy):
        return requests
    if policy.get("freshness", {}).get("xperp_source") == fresh.BOOK_FIRST:
        # Keep the first five pages (including both funding receipts) in their original order.
        check([r[0] for r in requests[5:8]] == ["ticker", "oi", "book"], "PREFIX_ORDER")
        requests.insert(5, requests.pop(7))
    return [streams.route(req) for req in requests]


def _page(request, sent, until):
    role, path, query = request
    check(sent < until, "PREFIX_CLOCK")
    with closing(
        HTTPSConnection(regimes.HOST, timeout=min(15, (until - sent) / ctx.NS))
    ) as connection:
        connection.request("GET", path + "?" + urlencode(query))
        response = connection.getresponse()
        check(response.status == 200, "PREFIX_HTTP")
        raw = response.read(2_000_001)
        check(0 < len(raw) <= 2_000_000, "PREFIX_SIZE")
    return dict(
        role=role, path=path, query=query, sent=sent, received=clock(), body=raw.decode("utf8")
    )


def _capture(case, policy, guard, *, previous=None, limiter=None):
    start = clock()
    fit = policy.get("freshness", {}).get("gap_fit")
    if fit is not None:
        check(start > fit["frozen_ns"], "FIT_FROZEN")
    pages = []
    raw = dict(case=s.dg(case), host=regimes.HOST, start=start, pages=pages)
    if limiter is None:
        limiter = trace.public._Limiter(guard)
    state = None
    if "freshness" in policy:
        state = fresh.Capture(case, policy, start, previous)
        raw.update(rejected=[], previous=previous)
    native = case["day"]["window"]["native"]
    reader = None
    if streams.enabled(native, policy):
        raw["stream"] = []
        reader = streams.Reader(native, raw["stream"], clock, guard, state)
    try:
        previous_book = None
        for request in requests_for(native, start // s.MIN * s.MIN, policy):
            role = request[0]
            while True:
                guard()
                if state is not None:
                    fresh.pause(state.earliest(role), state.deadline(role), guard, clock)
                elif role == "book" and previous_book is not None:
                    delay = previous_book + policy["spacing_ns"] - clock()
                    if delay > 0:
                        time.sleep(delay / ctx.NS)
                stream = reader is not None and role in streams.CHANNEL
                if not (stream and state is not None and state.independent_stream):
                    limiter.wait()
                guard()
                until = state.deadline(role) if state else case["day"]["opening_ns"]
                if state is None and "at" in case:
                    until = min(until, case["at"] * ctx.NS, (start // s.MIN + 1) * s.MIN)
                if not stream:
                    dispatch.wait(until, guard, clock, channel=role)
                sent = clock()
                if role == "book":
                    previous_book = sent
                acquire = reader.page if stream else _page
                page = acquire(request, sent, until)
                guard()
                if state is None or state.inspect(page, request):
                    pages.append(page)
                    break
                raw["rejected"].append(dict(position=len(pages), page=page))
    except fresh.Gap as exc:
        exc.partial = dict(raw=raw, failed_page=exc.page)
        raise
    finally:
        if reader is not None:
            reader.close()
    return raw


def _inputs(case, policy, raw, cutoff, *, training=False):
    fit = policy.get("freshness", {}).get("gap_fit")
    if fit is not None:
        check(
            cutoff <= fit["frozen_ns"] if training else raw["start"] > fit["frozen_ns"],
            "FIT_FROZEN",
        )
    day = case["day"]
    native = day["window"]["native"]
    product = products.slot(native)
    streaming = streams.enabled(native, policy)

    start = raw["start"]
    close = start // s.MIN * s.MIN
    requests = requests_for(native, close, policy)
    check(
        set(raw)
        == {"case", "host", "start", "pages"}
        | ({"rejected", "previous"} if "freshness" in policy else set())
        | ({"stream"} if streaming else set())
        and raw["host"] == regimes.HOST
        and s.stamp(start)
        and raw["case"] == s.dg(case)
        and case["requested_ns"] <= start <= cutoff < min(day["opening_ns"], close + s.MIN),
        "PREFIX_CLOCK",
    )
    last = start
    data = {}
    frames = []
    events = {}
    if "freshness" in policy:
        if "point" not in case and "at" not in case and "request" not in case:
            check(raw["previous"] is None, "PREFIX_PREVIOUS")
        fresh.replay(
            case,
            policy,
            raw,
            requests,
            raw["previous"],
            stream=streams.Replay(native, raw["stream"]) if streaming else None,
        )
    for page, (role, path, query) in zip(raw["pages"], requests, strict=True):
        check(
            set(page) == fresh.page_fields(policy, role, query)
            and (role, path, query) == (page["role"], page["path"], page["query"])
            and s.stamp(page["sent"])
            and s.stamp(page["received"])
            and last <= page["sent"] <= page["received"] <= cutoff,
            "PREFIX_PAGE",
        )
        last = page["received"]
        payload = strict_json_v1(page["body"].encode("utf8"))
        check(payload["code"] == "0" and isinstance(payload["data"], list), "PREFIX_BODY")
        rows = payload["data"]
        if role in ("marks", "candles"):
            data[role] = regimes.candles(
                rows, close, int(query["limit"]), 6 if role == "marks" else 9
            )
            if role == "marks":
                data["history_received"] = last
            else:
                for candle in rows:
                    products.base_volume(data["venue"], candle, "PREFIX_VOLUME")
            continue
        [row] = rows
        if role != "book":
            check(
                row["instId"] == query["instId"]
                and (role == "index" or row["instType"] == product.instrument_type),
                "PREFIX_NATIVE",
            )
        if role == "venue":
            products.verify(
                product,
                day["window"].get("xperp"),
                close - 100 * s.MIN,
                day["opening_ns"],
                observed=row,
            )
            check(
                row["state"] == "live"
                and row["ctType"] == "linear"
                and row["uly"] == product.index_id
                and row["ctValCcy"] == product.base_currency
                and row["settleCcy"] == product.settlement_currency
                and int(row["listTime"]) * MS <= close - 100 * s.MIN,
                "PREFIX_VENUE",
            )
        elif role != "settled":
            at = int(row["ts"]) * MS
            check(
                cutoff - fresh.age(policy, role) <= at <= last
                and (
                    role not in events or 0 < at - events[role] <= fresh.gap(policy, role, native)
                ),
                "PREFIX_STALE",
            )
            events[role] = at
        if role == "book":
            check(row.get("instId", native) == native, "PREFIX_NATIVE")
            depth = regimes.book(row, data["venue"], policy["limits"]["depth_bps"])
            if frames:
                check(
                    type(row["seqId"]) is int
                    and row["seqId"] > frames[-1]["book"]["seq"]
                    and page["sent"] - frames[-1]["book"]["sent"] >= policy["spacing_ns"],
                    "PREFIX_SEQUENCE",
                )
            check(s.stamp(row["seqId"]), "PREFIX_SEQUENCE")
            frames.append(dict(book=dict(**depth, seq=row["seqId"], event=at, sent=page["sent"])))
        elif role == "index":
            regimes.number(row["idxPx"])
            frames[-1].update(index=payload, index_known=page.get("wire_ns", last))
        elif role == "mark":
            regimes.number(row["markPx"])
            check(
                close <= at
                and (
                    len(frames) == 1
                    or 0 < last - frames[-2]["known"] <= fresh.gap(policy, role, native)
                ),
                "PREFIX_MARK",
            )
            frames[-1].update(mark=payload, known=last, event=at)
        else:
            data[role] = row
    funding = data["funding"]
    due = int(funding["fundingTime"]) * MS
    settled = int(data["settled"]["fundingTime"]) * MS
    check(
        funding["method"] == "current_period"
        and int(funding["prevFundingTime"]) * MS == settled
        and due < int(funding["nextFundingTime"]) * MS
        and regimes.number(funding["minFundingRate"], signed=True)
        <= regimes.number(funding["fundingRate"], signed=True)
        <= regimes.number(funding["maxFundingRate"], signed=True)
        and settled <= events["funding"] <= last <= cutoff < due == day["opening_ns"]
        and settled <= raw["pages"][3]["received"],
        "PREFIX_FUNDING",
    )
    return data, frames, close, due - settled


def window_metrics(raw):
    """Explain one validated prefix. Never bridge the idle time between windows."""
    previous = {}
    peaks = {}
    rejected = {}
    for entry in raw["rejected"]:
        rejected.setdefault(entry["position"], []).append(entry["page"])
    for i, page in enumerate(raw["pages"]):
        role = page["role"]
        if role not in fresh.SERIES:
            continue
        for item in [*rejected.get(i, []), page]:
            event = int(fresh.rows(item["body"])[0]["ts"]) * MS
            received = item["received"]
            if role in previous:
                prior, known = previous[role]
                # Event distance = reader distance + prior age - current age.
                delta = event - prior
                if role not in peaks or delta > peaks[role]["event_gap_ns"]:
                    peaks[role] = dict(
                        event_gap_ns=delta,
                        reader_gap_ns=received - known,
                        previous_age_ns=known - prior,
                        age_ns=received - event,
                    )
        # Rejections do not advance the last accepted observation.
        if role == "mark" and role in previous:
            peaks["mark_received_ns"] = max(
                peaks.get("mark_received_ns", 0), received - previous[role][1]
            )
        previous[role] = event, received
    return dict(start_ns=raw["start"], peaks=peaks)


def fit_gaps(policy, training, *, frozen_ns, minimum, floor_ns, step_ns, windowed=None):
    """Propose an offline table from complete earlier prefixes. Never tune a running reader."""
    check(
        type(training) is dict
        and training
        and s.stamp(minimum)
        and s.stamp(frozen_ns)
        and frozen_ns <= clock()
        and s.stamp(floor_ns)
        and s.stamp(step_ns)
        and "freshness" in policy
        and "gap_fit" not in policy["freshness"],
        "FIT_ARGUMENTS",
    )
    fresh.validate(policy)
    if windowed is None:
        windowed = minimum >= 2
    check(type(windowed) is bool and (not windowed or minimum >= 2), "FIT_WINDOWS")
    evidence = {}
    ceilings = policy["freshness"]["gap_ns"]
    table = {}
    for native, samples in training.items():
        check(type(samples) is list and len(samples) >= minimum, "FIT_COVERAGE")
        evidence[native] = []
        needed = dict.fromkeys(fresh.SERIES, floor_ns)
        needed["book"] = max(needed["book"], policy["spacing_ns"] + 1)
        last = 0
        for sample in samples:
            case, raw, known = sample["case"], sample["raw"], sample["known_ns"]
            check(
                case["day"]["window"]["native"] == native
                and s.stamp(known)
                and last < raw["start"] <= known <= frozen_ns,
                "FIT_ORDER",
            )
            if last:
                check(raw["start"] // s.MIN * s.MIN - 100 * s.MIN > last, "FIT_OVERLAP")
            _inputs(case, policy, raw, known)
            last = known
            metric = window_metrics(raw)
            evidence[native].append(metric)
            peaks = metric["peaks"]
            for role in fresh.SERIES:
                if role in peaks:
                    needed[role] = max(needed[role], peaks[role]["event_gap_ns"])
            needed["mark"] = max(needed["mark"], peaks.get("mark_received_ns", 0))
        check(all(value <= ceilings[k] for k, value in needed.items()), "FIT_CEILING")
        table[native] = {
            k: min(ceilings[k], ((value + step_ns - 1) // step_ns) * step_ns)
            for k, value in needed.items()
        }
    fit = dict(
        floor_ns=floor_ns,
        step_ns=step_ns,
        by_native=table,
        frozen_ns=frozen_ns,
        training=s.dg(
            [
                training,
                minimum,
                {
                    key: policy[key]
                    for key in ("samples", "spacing_ns", "max_age_ns", "max_gap_ns", "freshness")
                },
            ]
        ),
    )
    if windowed:
        fit["windows"] = dict(method=fresh.WINDOWS, count=minimum, evidence=s.dg(evidence))
    fitted = dict(policy, freshness=dict(policy["freshness"], gap_fit=fit))
    fresh.validate(fitted)
    # Verify the combined event and receipt deadlines against the original traces.
    for samples in training.values():
        for sample in samples:
            _inputs(sample["case"], fitted, sample["raw"], sample["known_ns"], training=True)
    return fit


def _original(inter, scope_id, previous):
    """Rebuild only the UUID-dependent references after a fresh delegated P5 run.

    All values, statuses, epochs and reasons come from replay. Check the original
    digest chain as well, without changing the Core or its random seal generator.
    """
    result = inter.composition_result
    if inter.scope_event.scope_event_id == scope_id:
        return result
    check(
        previous
        and re.fullmatch("state-switch-[a-f0-9]{24}", scope_id)
        and inter.scope_event.scope_event_id.startswith("state-switch-"),
        "PREFIX_SCOPE",
    )
    event = with_computed_scope_event_digest(replace(inter.scope_event, scope_event_id=scope_id))
    parts = {}
    refs = {}
    for side, lane in (("bull", "long"), ("bear", "short")):
        a = getattr(inter, side + "_assessment")
        if a is None:
            continue
        ref = replace(
            a.scope_event_ref, scope_event_id=scope_id, semantic_digest=event.semantic_digest
        )
        a = with_computed_directional_assessment_digest(replace(a, scope_event_ref=ref))
        b = survival.with_computed_survival_result_digest(
            replace(
                getattr(inter, side + "_survival"),
                directional_assessment_ref=survival.directional_assessment_ref_from_assessment(a),
            )
        )
        c = suitability.with_computed_suitability_result_digest(
            replace(
                getattr(inter, side + "_suitability"),
                directional_assessment_ref=suitability.directional_assessment_ref_from_assessment_v1(
                    a
                ),
                survival_result_ref=suitability.survival_result_ref_from_result(b),
            )
        )
        for key, obj in (("assessment", a), ("survival", b), ("suitability", c)):
            parts[lane + "_" + key] = obj
            name = side + "_" + key + "_ref"
            refs[name] = replace(getattr(result, name), semantic_digest=obj.semantic_digest)
    inp = matrix.DoublePlaySingleLaneCompositionInputV1(
        instrument_id=result.instrument_id,
        trading_epoch=result.trading_epoch,
        context_reference=result.context_reference,
        candidate=matrix.build_single_lane_composition_candidate_v1(**parts),
        previous_direction_state=result.previous_direction_state,
        position_management_context=result.position_management_context,
        last_evaluated_trading_epoch=previous,
        input_complete=True,
        input_digest="",
        scope_chop_policy_active=inter.runtime_scope_state_before.chop_latched,
        policy_version=result.policy_version,
    )
    return matrix.with_computed_composition_result_digest(
        replace(result, **refs, input_digest=matrix.compute_composition_input_digest(inp))
    )


def _forecast(case, policy, data, frames, guard, saved):
    day = case["day"]
    choice = day["selection"]
    session = s.dg([regimes.SCHEMA, "flat-entry", s.dg(case)])
    check(policy["config"] == config.canonical_decision_config_digest_v1(), "PREFIX_CONFIG")
    bound = BoundInstrumentV1(
        instrument_id=day["instrument"],
        venue_native_id=choice["native"],
        selection_id=day["selection_id"],
        selection_state="SELECTED_ACTIVE",
        selection_integrity_digest=choice["selections"]["LANE_3"],
        ranking_snapshot_id=day["ranking_snapshot_id"],
        ranking_integrity_digest=choice["ranking"],
        universe_snapshot_id=choice["universe"],
    )
    admission = offline(
        bound_instrument_id=bound.instrument_id,
        session_id=session,
        repository_sha=choice["revision"],
    )
    decisions = []
    with TemporaryDirectory(prefix="s4-prefix-") as directory:
        root = Path(directory)
        join = typed_history(
            evidence_store_root=root / "g17",
            bound_instrument=bound,
            mark_candles_payload=data["marks"],
            receive_or_capture_timestamp=str(data["history_received"] // MS),
        )
        check(
            not join.fail_closed and join.estimate_present and join.producer is not None,
            "PREFIX_HISTORY",
        )
        for frame in frames:
            guard()
            result = run_first_entry_mark_cycle_v2(
                offline_state_root=root,
                bound=bound,
                venue_flat=True,
                reconciliation=admission,
                g17_producer=join.producer,
                cycle_id=s.dg([session, frame]),
                observed_unix=frame["known"] / ctx.NS,
                mark_acquired_at_utc=ctx._iso(frame["known"]),
                index_acquired_at_utc=ctx._iso(frame["index_known"]),
                mark_price_payload=frame["mark"],
                candles_payload=data["candles"],
                index_tickers_payload=frame["index"],
                bid_px=frame["book"]["bid"],
                ask_px=frame["book"]["ask"],
                volume=float(regimes.number(data["ticker"]["vol24h"])),
                open_interest=float(regimes.number(data["oi"]["oi"])),
                funding_rate=float(regimes.number(data["funding"]["fundingRate"], signed=True)),
            )
            cycle = result.cycle
            check(
                result.status in ("EVALUATED", "ENTRY_DECIDED")
                and cycle
                and cycle.replay.replay_pass,
                "PREFIX_REPLAY",
            )
            ev, inter = cycle.replay.evidence, cycle.replay.intermediate
            check(
                ev
                and not ev.execution_eligible
                and not ev.adapter_compatible
                and inter
                and inter.composition_result
                and inter.market_context.mark_price == float(frame["mark"]["data"][0]["markPx"]),
                "PREFIX_CORE",
            )
            scope_id = (
                inter.scope_event.scope_event_id
                if saved is None
                else saved["forecast"]["decisions"][len(decisions)]["scope"]
            )
            original = _original(
                inter,
                scope_id,
                decisions[-1]["composition"]["trading_epoch"] if decisions else None,
            )
            comp = json.loads(serialize_composition_result_canonical(original))
            check(
                comp["instrument_id"] == day["instrument"]
                and comp["trading_epoch"] == inter.market_context.trading_epoch,
                "PREFIX_EPOCH",
            )
            side = core._direction(comp)
            decisions.append(
                dict(
                    input=s.dg(frame),
                    event=frame["event"],
                    received=frame["known"],
                    decision=ev.decision_id,
                    outcome=cycle.decision_outcome,
                    scope=scope_id,
                    composition=comp,
                )
            )
            if side:
                check(
                    all(
                        comp[side + "_" + step + "_ref"] is not None
                        for step in ("survival", "suitability")
                    ),
                    "PREFIX_CHAIN",
                )
                return dict(
                    session=session,
                    config=policy["config"],
                    confirmation_epochs=config.canonical_confirmation_epochs_v1(),
                    target=dict(
                        products.grid(day["window"]), source=trace.public.ORIGINS["reference"]
                    ),
                    decisions=decisions,
                    direction=side,
                )
            check(
                not any(
                    (comp[k + "_assessment_ref"] or {}).get("status") == "confirmed"
                    for k in ("bull", "bear")
                )
                and result.status != "ENTRY_DECIDED",
                "PREFIX_AMBIGUOUS",
            )
    raise ValueError("S4_SCHEDULE_PREFIX_UNCONFIRMED")


def derive(case, policy, raw, guard, *, saved=None, cutoff=None):
    """Repeat the same archived prefix, including the first unique Core confirmation."""
    guard()
    data, frames, close, period = _inputs(case, policy, raw, clock() if saved is None else cutoff)
    forecast = _forecast(case, policy, data, frames, guard, saved)
    as_of = frames[-1]["known"]
    decision = clock() if saved is None else saved["decision_ns"]
    books = [v["book"] for v in frames]
    labels = regimes.classify(policy, data["marks"], close, books, data["funding"], period)
    known = clock() if saved is None else saved["known_ns"]
    if saved is None:
        cutoff = known
        _inputs(case, policy, raw, known)
    check(
        s.stamp(decision) and s.stamp(known) and as_of <= decision <= known <= cutoff <= clock(),
        "PREFIX_TIME",
    )
    for row in labels.values():
        row["known"] = ctx._iso(known)
    evidence = dict(
        schema=regimes.SCHEMA,
        case=s.dg(case),
        policy=policy,
        raw=s.dg(raw),
        books=books,
        labels=labels,
        forecast=forecast,
        decision_ns=decision,
        known_ns=known,
        authority="NONE",
    )
    check(saved is None or s.dg(evidence) == s.dg(saved), "PREFIX_CHANGED")
    values = dict(
        labels={k: {i: r[i] for i in ("value", "known", "event")} for k, r in labels.items()},
        forecast=dict(
            session=forecast["session"],
            label_as_of=ctx._iso(as_of),
            decision_at=ctx._iso(decision),
            composition=forecast["decisions"][-1]["composition"],
        ),
    )
    guard()
    return evidence, {
        k: dict(
            window=case["day"]["window"],
            channel=k,
            origin=ORIGINS[k],
            known=ctx._iso(known),
            value=v,
        )
        for k, v in values.items()
    }


def _paths(case):
    base = "preparation/" + s.dg(case)
    files = {k: f"{k}/{s.dg(case['day']['window'])}.json" for k in ORIGINS}
    return base + "/raw.json", base + "/result.json", files


def _prior(binding, case, source):
    if "freshness" in binding["preparation"] and "qualification" in binding:
        from scripts.ops import offline_schedule_protocol_v1 as protocol

        return protocol.last_funding(binding, case["day"], source)
    return None


def verify(feeds, channel, record, cutoff):
    """The learner replays locally without transport, keys or shared runtime state."""
    case = feeds.journal.case
    source = Path(feeds.binding["paths"][0][0])
    raw_path, result_path, _ = _paths(case)
    raw, original = read(source, raw_path), read(source, result_path)
    if "freshness" in feeds.binding["preparation"]:
        check(raw["previous"] == _prior(feeds.binding, case, source), "PREFIX_PREVIOUS")
    pin = s.dg([raw, original])
    if feeds.prefix is None:
        _, records = derive(
            case, feeds.binding["preparation"], raw, feeds.check, saved=original, cutoff=cutoff
        )
        feeds.prefix = (pin, records)
    expected, records = feeds.prefix
    check(pin == expected and s.dg(record) == s.dg(records[channel]), "PREFIX_RECORD")
    return pin


def _deliver(binding, case, role, sign, guard):
    raw_path, result_path, files = _paths(case)
    author = role == "author"
    policy = binding["preparation"]
    source, counter, exists, save = _storage(binding, role, guard)
    guard()
    if not exists(source, raw_path):
        check(
            not exists(source, result_path)
            and not any(exists(p, n) for p in (source, counter) for n in files.values()),
            "PREFIX_LOST",
        )
        if not author:
            return "WAIT_SOURCE"
        # Claim before acquiring. An interrupted or inconclusive sample cannot be rerolled.
        claim = "preparation/" + s.dg(case) + "/started.json"
        check(not exists(source, claim), "PREFIX_INTERRUPTED")
        save(claim, dict(case=s.dg(case), started=clock()))
        if "freshness" in policy:
            save(raw_path, _capture(case, policy, guard, previous=_prior(binding, case, source)))
        else:
            save(raw_path, _capture(case, policy, guard))
    raw = read(source, raw_path)
    if "freshness" in policy:
        check(raw["previous"] == _prior(binding, case, source), "PREFIX_PREVIOUS")
    if not exists(source, result_path):
        check(
            not any(exists(p, n) for p in (source, counter) for n in files.values()), "PREFIX_LOST"
        )
        if not author:
            return "WAIT_SOURCE"
        evidence, records = derive(case, policy, raw, guard)
        save(result_path, evidence)
    else:
        evidence = read(source, result_path)
        _, records = derive(case, policy, raw, guard, saved=evidence, cutoff=clock())
    return _publish(
        binding,
        case,
        role,
        sign,
        guard,
        files,
        records,
        evidence["known_ns"],
        "prefix",
        s.dg([raw, evidence]),
    )


def _storage(binding, role, guard):
    paths = [Path(a[0]) for a in binding["paths"]]
    source, counter = paths
    author = role == "author"
    dest = source if author else counter

    def exists(root, name):
        return os.path.lexists(h._safe(root, name))

    def save(name, value):
        guard()
        s.publish_v1(h._safe(dest, name), value)
        check(s.dg(read(dest, name)) == s.dg(value), "PREFIX_WRITE")
        guard()

    return source, counter, exists, save


def _publish(binding, case, role, sign, guard, files, records, known, field, pin):
    source, counter, exists, save = _storage(binding, role, guard)
    author = role == "author"
    dest = source if author else counter
    if author:
        for k, path in files.items():
            if exists(counter, path):
                check(exists(source, path), "PREFIX_LOST")
            save(path, records[k])
    if not all(exists(source, name) for name in files.values()):
        check(not any(exists(counter, name) for name in files.values()), "PREFIX_LOST")
        return "WAIT_SOURCE"
    for k, path in files.items():
        check(s.dg(read(source, path)) == s.dg(records[k]), "PREFIX_RECORD")
    if not author:
        for k, path in files.items():
            if not exists(counter, path):
                save(path, dict(record=s.dg(records[k]), known=ctx._iso(clock())))
    if not all(exists(counter, name) for name in files.values()):
        return "WAIT_REGISTER"
    for k, path in files.items():
        guard()
        proof = read(counter, path)
        lower = ctx._at(proof["known"])
        check(
            proof == dict(record=s.dg(records[k]), known=proof["known"])
            and known <= lower <= clock(),
            "PREFIX_PROOF",
        )
        item = dict(record=proof["record"], witness=s.dg(proof), **{field: pin})
        topic = ["channel", k, None]
        name = trace.path_for(case, topic)
        content = s.dg(item)
        keys = binding["journal"]["policy"]["keys"][k]
        if not author:
            if not exists(source, name):
                check(not exists(counter, name), "PREFIX_LOST")
                return "WAIT_AUTHOR"
            first = read(source, name)
            lower = trace._verify(
                keys["author"], case, topic, "author", content, first, lower, clock()
            )
            content = s.dg([content, first])
        if exists(dest, name):
            row = read(dest, name)
        else:
            guard()
            at = clock()
            row = dict(at_ns=at, signature=sign(k, trace.message(case, topic, role, content, at)))
        trace._verify(keys[role], case, topic, role, content, row, lower, clock())
        save(name, row)
    return "SIGNED" if author else "CONFIRMED"


def requested(root, *, trusted, veto, role, sign):
    """External polling entry for one key holder. sign(channel, bytes) returns hex."""
    return _requested(root, trusted, veto, role, sign, _deliver)


def _requested(root, trusted, veto, role, sign, deliver, prior=None):
    from scripts.ops import offline_schedule_study_v1 as study

    h.attribution._offline()
    study.custody.signals._layout(root)
    manifest = read(root, "source/manifest.json")
    check(
        role in ("author", "witness")
        and callable(sign)
        and s.pin(trusted)
        and s.dg(manifest) == trusted
        and manifest["authority"] == "NONE"
        and manifest["schema"] == "s4_slot3_supply.v1"
        and manifest["origin"] == study.custody._identity(root / "source"),
        "PREFIX_MANDATE",
    )
    binding = manifest["study"]
    answers = {} if prior is None else prior(root, manifest, trusted, veto, role, sign)
    folder = h._safe(root, "source/context")
    if not folder.exists():
        return answers
    for path in sorted(folder.iterdir()):
        key = path.name
        check(s.pin(key) and path.resolve() == path, "PREFIX_PATH")
        mirror = f"witness/context/{key}/journal/case.json"
        if not h._safe(root, mirror).exists():
            continue
        request = read(path, "design/request.json")
        parent = request["parent"]
        case = read(path, "journal/case.json")
        day = case["day"]
        check(
            request == dict(request=key, stage="design", parent=parent, authority="NONE")
            and case == dict(trace.case_of(binding, key, parent), requested_ns=case["requested_ns"])
            and read(root, mirror) == dict(pin=s.dg(case))
            and day["choice"] == s.dg(manifest["first"][day["day"]])
            and day["selection"] == manifest["first"][day["day"]]["choice"]
            and day["series"] == manifest["series"]["sha256"]
            and day["preparation_ns"] <= case["requested_ns"] <= clock()
            and day["selection"]["revision"] == manifest["series"]["body"]["revision"],
            "PREFIX_CASE",
        )
        if clock() >= day["opening_ns"]:
            answers[key] = "CLOSED"
            continue

        def guard():
            h.attribution._offline()
            check(
                veto() is False
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1"
                and not any(os.path.lexists(root / p / "PAUSE") for p in ("", "source", "witness"))
                and study._roots(root, *(p[0] for p in binding["paths"])) == binding["paths"]
                and case["requested_ns"] <= clock() < day["opening_ns"]
                and read(path, "journal/case.json") == case
                and read(root, mirror) == dict(pin=s.dg(case))
                and s.dg(read(root, "source/manifest.json")) == trusted,
                "PREFIX_STOP",
            )

        guard()
        study.custody.handoff.intake.host.clean_revision(day["selection"]["revision"])
        answers[key] = deliver(binding, case, role, sign, guard)
    return answers
