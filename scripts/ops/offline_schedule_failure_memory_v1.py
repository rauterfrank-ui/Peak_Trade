"""08c questions from pinned prior observations. Read only, no authority or new samples."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from scripts.ops import offline_schedule_qualification_v1 as q
from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_comparison_ssot_v1 as comparison
from src.experiments import canonical_experiment_memory_store_v1 as experiments
from src.experiments import canonical_failure_memory_store_v1 as failures
from src.experiments import canonical_failure_memory_v1 as sl03
from src.experiments import canonical_native_research_session_v1 as session

s, p, check = q.s, q.prep, q.check
METHOD = "s4.schedule.gap.retest.v1"


def verify_gap(series, row):
    """Recover a source only by replaying the rejected page against its entire prefix."""
    x = row["partial"]
    seed, raw, page = x["seed"], x["raw"], x["failed_page"]
    native, policy = row["native"], series.policy
    case, prior = q.seed_case(native, policy, seed)
    start, stop = seed["start_ns"], seed["stop_ns"]
    check(
        start == row["start_ns"]
        and stop == row["stop_ns"]
        and start // q.ctx.NS * q.ctx.NS + series.plan["budget_ns"] == stop
        and stop <= min(series.plan["before_ns"], (start // s.MIN + 1) * s.MIN)
        and series.ready[native] <= start
        and seed["current"]["received_ns"] <= raw["start"] <= page["received"] <= row["finished_ns"]
        and case == x["case"]
        and raw["case"] == s.dg(case)
        and raw["host"] == p.regimes.HOST
        and prior == raw["previous"]
        and 7 <= len(raw["pages"]) < 7 + 3 * policy["samples"]
        and type(raw["rejected"]) is list
        and all(
            type(r) is dict and set(r) == {"position", "page"} and type(r["position"]) is int
            for r in raw["rejected"]
        )
        and case["day"]["window"] == series.options.get(native, case["day"]["window"]),
        "MEMORY_PREFIX",
    )
    history = series.samples[native]["control"] or series.samples[native]["train"]
    q.seed_continuity(history[-1] if history else None, x)
    streaming = p.streams.enabled(native, policy)
    check(streaming == ("stream" in raw), "MEMORY_STREAM")
    stream = p.streams.Replay(native, raw["stream"]) if streaming else None
    requests = list(p._requests(native, case["requested_ns"], policy["samples"]))
    if streaming:
        requests = [p.streams.route(req) for req in requests]
    # Require the failure exactly at the tail, never inside an earlier accepted page.
    state = p.fresh.Capture(case, policy, raw["start"], prior)
    rejected = iter(raw["rejected"])
    pending = next(rejected, None)
    for i, accepted in enumerate([*raw["pages"], page]):
        req = requests[i]
        while pending is not None and pending["position"] == i:
            if stream:
                stream.verify(pending["page"], req, state.deadline(req[0]), state)
            check(not state.inspect(pending["page"], req), "MEMORY_RETRY")
            pending = next(rejected, None)
        if stream:
            stream.verify(accepted, req, state.deadline(req[0]), state)
        if i < len(raw["pages"]):
            check(state.inspect(accepted, req), "MEMORY_PENDING")
    check(pending is None and (not stream or not stream.tape), "MEMORY_TAIL")
    try:
        state.inspect(page, req)
    except p.fresh.Gap as exc:
        check(str(exc) == row["failure"], "MEMORY_REASON")
        return dict(role=page["role"], distance_ns=exc.distance, limit_ns=exc.limit)
    raise ValueError("S4_SCHEDULE_MEMORY_GAP")


def _file(name):
    path = Path(name)
    q.ready.signals._layout(path)
    check(path.is_file() and path.stat().st_nlink == 1, "MEMORY_FILE")
    return path


def _research(ref, names, cutoff):
    """SL05 binds the full market identity. SL03 alone does not identify a feed."""
    root = Path(ref["root"])
    for sub in ("memory", "failures"):
        q.ready.signals._layout(root / sub)
    if "trial" in ref:
        trial = s.read_v1(_file(ref["trial"]))
        check(s.dg(trial) == ref["head"], "MEMORY_TRIAL")
    else:
        _file(root / "archive" / (ref["head"] + ".json"))
        execution = session.NativeResearchExecutionArchiveV1(root / "archive").get(ref["head"])
        trial = loop.canonical_record_payload_v1(execution.next_meta_input.research_loop_record)
    loop.validate_canonical_automated_offline_research_loop_v1(trial)
    check(q.ctx._at(trial["created_at"]) <= cutoff, "MEMORY_FUTURE")
    eid = trial["selected_experiment_id"]
    parent = experiments.CanonicalExperimentMemoryStoreV1(root / "memory").get(eid)
    check(parent["integrity"] == trial["experiment_record"]["integrity"], "MEMORY_PARENT")
    dimensions = trial["comparison_result"]["dimension_results"]
    [market] = [x["right_value"] for x in dimensions if x["dimension"] == "market_universe"]
    matches = [
        n
        for n in names
        if market
        in {
            comparison._optional_market_universe([key])
            for key in (n, p.products.slot(n).instrument_id)
        }
    ]
    check(len(matches) <= 1, "MEMORY_AMBIGUOUS")
    store = failures.CanonicalFailureMemoryStoreV1(root / "failures")
    for item in trial["failure_records"]:
        fid = item["failure_record_id"]
        failure = store.get(fid)
        sl03.validate_failure_parent_v1(parent, failure)
        known = q.ctx._at(failure["created_at"])
        check(failure["integrity"] == item["integrity"] and known <= cutoff, "MEMORY_PARENT")
        if matches and failure["failure_class"] == "REJECTED_DATA_QUALITY":
            yield (
                fid,
                dict(
                    native=matches[0],
                    stage="research",
                    role="packet",
                    reason=failure["failure_class"],
                    known_ns=known,
                    experiment=eid,
                ),
            )


def resolve(sources, names, cutoff, read):
    """Use only the declared historical heads, never rescan a growing store on restart."""
    if sources is None:
        return None
    check(
        type(sources) is list and sources and s.stamp(cutoff) and cutoff <= p.clock(),
        "MEMORY_INPUT",
    )
    found = {}
    closed = set()
    for ref in sources:
        kind = ref["kind"]
        fields = {
            "archive": set(),
            "research": {"trial"} if "trial" in ref else set(),
            "diagnostic": {"receipt", "sha256"},
        }
        check(
            kind in fields and set(ref) == {"root", "head", "kind"} | fields[kind], "MEMORY_FIELDS"
        )
        check(s.pin(ref["head"]), "MEMORY_KIND")
        if kind == "research":
            for fid, fact in _research(ref, names, cutoff):
                check(found.setdefault(fid, fact) == fact, "MEMORY_CONFLICT")
            continue
        series, _ = read(Path(ref["root"]), ref["head"])
        check(
            series.last <= cutoff and (not series.fit or series.fit["frozen_ns"] <= cutoff),
            "MEMORY_FUTURE",
        )
        if kind == "diagnostic":
            # A separately pinned first control is a diagnostic, never a new study receipt.
            data = _file(ref["receipt"]).read_bytes()
            check(
                sha256(data).hexdigest() == ref["sha256"] and series.stage == "control",
                "MEMORY_SOURCE",
            )
            detail = p.fresh.strict_json_v1(data)
            check(
                "sample" not in detail and detail["failure"][0] == "ValueError", "MEMORY_DIAGNOSTIC"
            )
            rows = [dict(detail, stage="control", failure=detail["failure"][1])]
        else:
            check(series.stage in ("BLOCKED", "PROPOSAL_ONLY"), "MEMORY_INCOMPLETE")
            rows = series.failures
            # A blocked retest carries its open questions into the next proposal.
            for fid, fact in series.plan.get("followup", {}).get("questions", {}).items():
                if fact["native"] in names:
                    check(found.setdefault(fid, fact) == fact, "MEMORY_CONFLICT")
            if series.result:
                check(
                    q.ctx._at(series.result["preparation"]["calibration"]["known"]) <= cutoff,
                    "MEMORY_FUTURE",
                )
                closed.update(series.result.get("followup", {}).get("answered", []))
        for row in rows:
            native = row["native"]
            check(s.stamp(row["finished_ns"]) and row["finished_ns"] <= cutoff, "MEMORY_FUTURE")
            # No cause attribution from a bare exception label.
            if "partial" not in row:
                check(kind != "diagnostic", "MEMORY_INCOMPLETE")
                continue
            check(native in series.samples, "MEMORY_NATIVE")
            gap = verify_gap(series, row) if kind == "diagnostic" else series.gaps[s.dg(row)]
            if native not in names:
                continue
            fact = dict(
                native=native,
                stage=row["stage"],
                reason=row["failure"],
                known_ns=row["finished_ns"],
                **gap,
            )
            fid = s.dg(
                [
                    native,
                    row["stage"],
                    row["partial"]["seed"],
                    row["partial"]["raw"],
                    row["partial"]["failed_page"],
                ]
            )
            check(found.setdefault(fid, fact) == fact, "MEMORY_CONFLICT")
    open_ids = sorted(set(found) - closed)
    return dict(
        method=METHOD,
        authority="NONE",
        sources=deepcopy(sources),
        questions={key: found[key] for key in open_ids},
    )


def first_window(plan, trains, done):
    """Freeze the reference before opening any control window."""
    names = sorted({x["native"] for x in plan["followup"]["questions"].values()})
    return p.fit_gaps(
        plan["design"],
        {n: [trains[n][0]] for n in names},
        frozen_ns=done,
        minimum=1,
        floor_ns=plan["floor_ns"],
        step_ns=plan["step_ns"],
    )


def compare(plan, samples, fit, baseline):
    """Fixed-trace comparison only. Never request replacements or widen the active fit."""
    questions = plan["followup"]["questions"]
    out = {}
    for native in sorted({x["native"] for x in questions.values()}):
        group = samples[native]
        design = plan["design"]
        policy = dict(design, freshness=dict(design["freshness"], gap_fit=baseline))
        views = []
        for sample in group["control"]:
            try:
                q._sample(sample, native, policy, fit["frozen_ns"] + 1, sample["known_ns"])
                verdict = "PASS"
            except ValueError as exc:
                verdict = str(exc)
                check(verdict.startswith("S4_SCHEDULE_FRESH_"), "MEMORY_REPLAY")
            observed = p.window_metrics(sample["raw"])
            peaks = observed["peaks"]
            exceeded = sorted(
                role
                for role in p.fresh.SERIES
                if max(
                    peaks[role]["event_gap_ns"], peaks["mark_received_ns"] if role == "mark" else 0
                )
                > baseline["by_native"][native][role]
            )
            views.append(
                dict(
                    original=s.dg(sample),
                    first=verdict,
                    multiple="PASS",
                    observed=observed,
                    first_exceeded=exceeded,
                )
            )
        out[native] = dict(
            first=baseline["by_native"][native], multiple=fit["by_native"][native], controls=views
        )
    return dict(
        method=METHOD,
        authority="NONE",
        answered=sorted(questions),
        by_native=out,
        baseline_pin=s.dg(baseline) if baseline else None,
    )
