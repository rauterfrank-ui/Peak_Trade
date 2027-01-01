"""One bounded research chain per reverified scheduled observation, never live apply."""

from base64 import b64encode
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import time

import pandas as pd

from scripts.ops.autonomy_control_v1.steuerung import consumer_revision, replay_point
from scripts.ops import run_scheduled_offline_research_v1 as scheduled
from scripts.ops import scheduled_research_market_data_v1 as public
from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.scheduled_test_slots_v1.journal import require
from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    _read_shadow_outcome_receipt,
)
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments import scheduled_core_learning_v1 as core
from src.experiments import scheduled_learning_continuation_v1 as continuation
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.learning_research_chain_readback_v1 import read_learning_research_chain_v1


def _venue(base, run, native):
    parent = base / "inputs" / str(run.id)
    gen = review._read(parent / "generation.json")
    folder = parent / gen["folder"]
    require(
        gen["identity"] == run.identity()
        and folder.parent == parent
        and folder.resolve() == folder
        and type(gen["round"]) is int,
        "RESEARCH_GENERATION_CHANGED",
    )
    raw = review._read(folder / f"universe-acquisition-{gen['round']}.json")
    (venue,) = [v for v in raw["instruments_payload"]["data"] if v["instId"] == native]
    require(
        venue["instType"] in ("SWAP", "FUTURES")
        and venue["ctType"] == "linear"
        and venue["uly"]
        and (native.startswith(venue["uly"] + "-") or native.startswith(venue["uly"] + "_")),
        "RESEARCH_CONTRACT_UNSUPPORTED",
    )
    return venue


def _fresh_page(role, endpoint, params, limiter):
    from src.experiments import scheduled_research_family_v1 as family

    deadline = family._deadline.get()
    if deadline is None:
        return public.read_page(endpoint, params, limiter)
    request = digest_v1(dict(endpoint=endpoint, params=params))

    def expired():
        if pd.Timestamp(scheduled.now()).value >= deadline:
            raise family.StudyIssue("RESEARCH_PAGE_DEADLINE", role, request=request)

    class BoundPage:
        sent = False

        def wait(self):
            from scripts.ops import offline_schedule_requests_v1 as dispatch

            def clock():
                return pd.Timestamp(scheduled.now()).value

            def guard():
                current = family._active.get()
                require(current is not None and current[3]() is False, "RESEARCH_SOURCE_STOP")
                expired()

            guard()
            limiter.wait()
            guard()
            budget = dispatch.wait(deadline, guard, clock, channel=role, retry=self.sent)
            self.sent = True
            return budget or dispatch._budget(deadline, guard, clock)

    expired()
    try:
        page = public.read_page(endpoint, params, BoundPage())
    except public.okx.IngestionError as exc:
        from urllib.error import URLError

        cause = exc.__cause__
        if isinstance(cause, URLError):
            cause = cause.reason
        if not isinstance(cause, (TimeoutError, ConnectionError)) and str(exc) not in {
            "retry_exhausted:http_429",
            "retry_exhausted:http_500",
            "retry_exhausted:http_502",
            "retry_exhausted:http_503",
            "retry_exhausted:http_504",
        }:
            raise
        raise family.StudyIssue("RESEARCH_PAGE_UNAVAILABLE", role, request=request) from exc
    except (TimeoutError, ConnectionError, ValueError) as exc:
        if isinstance(exc, family.StudyIssue):
            raise
        if isinstance(exc, ValueError) and str(exc) not in {
            "REQUEST_BACKOFF",
            "REQUEST_LATE",
            "OKX_DATA_REQUIRED",
        }:
            raise
        raise family.StudyIssue("RESEARCH_PAGE_UNAVAILABLE", role, request=request) from exc
    expired()
    return page


def _check_funding_page(path, pages, params, raw):
    """Only the bound offline copy retains rejected responses, outside its admitted market."""
    from src.experiments import scheduled_research_family_v1 as family

    active = family._active.get()
    if active is None or active[0] is None:
        return
    work, design, pin, stop = active
    doc = family.strict_json_v1(raw)
    if doc["code"] != "0" or not family.funding_fault(doc["data"], params["instId"]):
        return
    require(work == path.parent and stop() is False, "RESEARCH_SOURCE_STOP")
    prefix = "settlement_" if params["limit"] == "1" else "funding_"
    records = []
    for name in sorted(n for n in pages if n.startswith(prefix)):
        ref = pages[name]
        records.append(
            dict(
                request=dict(endpoint=ref["endpoint"], params=ref["params"]),
                requested=ref["requested"],
                received=ref["received"],
                sha256=ref["sha256"],
                payload=b64encode(review._regular(path / name).read_bytes()).decode("ascii"),
            )
        )
    origin = read_v1(review._regular(work / "s4-schedule/origin.json"))
    record = dict(
        design=pin, origin=digest_v1(origin), limit=params["limit"], pages=records, authority="NONE"
    )
    issue = family.rejection(record, design, origin)
    require(stop() is False, "RESEARCH_SOURCE_STOP")
    publish_v1(work / family.REJECTED_FUNDING, record)
    raise family.StudyIssue(issue["reason"], "funding", request=issue["request"])


def _settlement_pages(path, pages, original, native, first, stop, limiter, fresh):
    """Walk single settlements before seeing the bulk page. Replay never refetches."""
    endpoint = public.SERIES["funding"][0]
    cursor = stop + 1
    # At most one distinct event per minute, including both boundaries.
    for i in range((stop - first) // 60000 + 1):
        name = f"settlement_{i:04d}.json"
        params = dict(instId=native, limit="1", after=str(cursor))
        if fresh:
            requested = scheduled.now()
            raw, _ = _fresh_page("funding", endpoint, params, limiter)
            received = scheduled.now()
            (path / name).write_bytes(raw)
        else:
            raw = review._regular(path / name).read_bytes()
            requested, received = original[name]["requested"], original[name]["received"]
        pages[name] = dict(
            endpoint=endpoint,
            params=params,
            requested=requested,
            received=received,
            sha256=sha256(raw).hexdigest(),
        )
        if fresh:
            _check_funding_page(path, pages, params, raw)
        page = json.loads(raw)
        require(page["code"] == "0" and len(page["data"]) == 1, "SETTLEMENT_PAGE")
        stamp = int(page["data"][0]["fundingTime"])
        require(stamp < cursor and stamp % 60000 == 0, "SETTLEMENT_CURSOR")
        if stamp <= first:
            return
        cursor = stamp
    raise ValueError("SETTLEMENT_WINDOW_INCOMPLETE")


def _dataset(root, venue, run, *, archived_only=False):
    # The previous UTC day is a historical research sample, never a later observation
    # of the frozen challenger. Auction/expiry gaps must not be filled synthetically.
    end = pd.Timestamp(run.created, unit="s", tz="UTC").normalize()
    start = end - pd.Timedelta(days=1)
    first, stop = [v.value // 1_000_000 for v in (start, end)]
    native = venue["instId"]
    from src.experiments import scheduled_research_family_v1 as family

    directory = root / "market"
    require(directory.resolve() == directory, "REDIRECTED_MARKET")
    fresh = not directory.exists()
    require(not archived_only or not fresh, "RESEARCH_ARCHIVE_REQUIRED")
    limiter = public.okx.RateLimiter()
    with tempfile.TemporaryDirectory(dir=root) if fresh else nullcontext(directory) as temp:
        path = Path(temp) if fresh else directory
        pages = {}
        original = {} if fresh else read_v1(review._regular(path / "source.json"))["pages"]
        active = family._active.get()
        missing_anchor = False
        for role, (endpoint, _) in public.SERIES.items():
            inst = venue["uly"] if role == "index" else native
            # OKX after is exclusive. New scheduled corpora also request the final midnight.
            include_close = role == "funding" and (
                (fresh and active is not None and "funding_model" in active[1]["body"])
                or (
                    not fresh and original["funding_p0000.json"]["params"]["after"] == str(stop + 1)
                )
            )
            if include_close and (fresh or "settlement_0000.json" in original):
                _settlement_pages(path, pages, original, native, first, stop, limiter, fresh)
            cursor = stop + int(include_close)
            seen = set()
            for n in range(40):
                params = dict(instId=inst, limit="100", after=str(cursor))
                if role != "funding":
                    params["bar"] = "1m"
                filename = f"{role}_p{n:04d}.json"
                file = path / filename
                if fresh:
                    if include_close:
                        requested = scheduled.now()
                    body, _ = _fresh_page(role, endpoint, params, limiter)
                    if include_close:
                        received = scheduled.now()
                    file.write_bytes(body)
                raw = review._regular(file).read_bytes()
                obj = json.loads(raw)
                require(obj["code"] == "0" and obj["data"], "MARKET_PAGE_EMPTY")
                pages[filename] = dict(
                    endpoint=endpoint, params=params, sha256=sha256(raw).hexdigest()
                )
                if include_close:
                    if fresh or "requested" in original[filename]:
                        pages[filename]["requested"] = (
                            requested if fresh else original[filename]["requested"]
                        )
                    pages[filename]["received"] = (
                        received if fresh else original[filename]["received"]
                    )
                if fresh and include_close:
                    _check_funding_page(path, pages, params, raw)
                stamps = []
                for row in obj["data"]:
                    if role == "funding":
                        require(
                            row["instId"] == native
                            and ("_UM_XPERP-" not in native or row.get("instType") == "FUTURES"),
                            "WRONG_FUNDING_SERIES",
                        )
                        stamp = int(row["fundingTime"])
                    else:
                        require(public.okx._candle_is_final(row), "UNFINALIZED_MARKET")
                        stamp = int(row[0])
                    require(stamp < cursor and stamp not in seen, "AMBIGUOUS_MARKET_PAGE")
                    seen.add(stamp)
                    stamps.append(stamp)
                cursor = min(stamps)
                if cursor <= first:
                    break
            else:
                raise ValueError("RESEARCH_WINDOW_INCOMPLETE")
            if role != "funding":
                require(
                    {v for v in seen if first <= v < stop} == set(range(first, stop, 60000)),
                    "INCOMPLETE_MINUTES",
                )
            else:
                missing_anchor = first not in seen
        manifest = dict(venue=venue, run=run.identity(), pages=pages)
        if fresh:
            publish_v1(path / "source.json", dict(**manifest, known=scheduled.now()))
        saved = read_v1(review._regular(path / "source.json"))
        require(
            saved == dict(**manifest, known=saved["known"])
            and {p.name for p in path.iterdir()} == set(pages) | {"source.json"},
            "MARKET_BINDING_CHANGED",
        )
        try:
            require(not missing_anchor, "MISSING_INITIAL_FUNDING")
            bars, checks = scheduled.normalize_economic_research_bars(
                raw_dir=path,
                start_utc=public.utc_text(start),
                end_utc=public.utc_text(end - pd.Timedelta(minutes=1)),
            )
            require(
                checks.passed and bars.index.equals(pd.date_range(start, periods=1440, freq="min")),
                "INCOMPLETE_RESEARCH_GRID",
            )
        except ValueError:
            # An omitted settlement can invalidate the minute join itself. Keep
            # that immutable evidence, without inventing a job or filling a gap.
            if active is not None and "settlement_0000.json" in pages:
                reason, calendar = family.early_funding_issue(path, native, start.value, end.value)
                if reason:
                    if fresh:
                        path.rename(directory)
                    raise family.StudyIssue(reason, "funding", request=calendar["manifest"])
            raise
        bars.index = bars.index + pd.Timedelta(minutes=1)
        bars["decision_time"] = bars.index
        bars["bar_interval"] = "1min"
        bars = scheduled.materialize_volatility_estimate_on_bars_v1(bars).bars
        if fresh:
            path.rename(directory)
        return bars, saved


def _profile(root, packet, bars, market, config, *, with_history=False):
    b = packet["binding"]
    time_path = root / "plan-clock.json"
    if not time_path.exists():
        # Ordered planning instants required by the replay contract. They do
        # not measure runtime. Persist actual completion separately.
        stamps = []
        for _ in range(12):
            stamp = scheduled.now()
            if stamps and stamp == stamps[-1]:
                time.sleep(0.001)
                stamp = scheduled.now()
            stamps.append(stamp)
        publish_v1(time_path, stamps)
    stamps = read_v1(time_path)
    require(
        len(stamps) == 12
        and pd.Timestamp(b["known_at"]) <= pd.Timestamp(market["known"]) < pd.Timestamp(stamps[0])
        and pd.Timestamp(stamps[-1]) <= pd.Timestamp.now(tz="UTC"),
        "RESEARCH_CLOCK_INVALID",
    )

    meta_clock, *stamps = stamps

    def file_hash(path):
        return sha256((scheduled.ROOT / path).read_bytes()).hexdigest()

    protected = {
        name: dict(schema_version="1.0.0", digest_hex=file_hash(path))
        for name, path in {
            "ranking_universe": "config/ops/productive_futures_ranking_producer_v1.toml",
            "selection": "config/ops/single_selected_future_policy_v1.toml",
        }.items()
    }
    cfg = config["engine"]

    def axes(key):
        return dict(
            fast_window=config[key],
            slow_window=[cfg["economic_evaluation_v1"]["strategy_params"]["slow_window"]],
        )

    return cycle.OfflineDdoResearchProfileV1(
        schema_version="offline_ddo_research_profile.v1",
        instrument_id=b["instrument"],
        strategy_id="ma_crossover",
        strategy_version="v1",
        **scheduled.native_research_input_hashes_v1(bars, cfg),
        bars_known_at=market["known"],
        evidence_source_class="DECLARED_OFFLINE_DATA",
        identity_sources={k: file_hash(v) for k, v in scheduled.OWNER_FILES.items()},
        search_space_id="scheduled.ma_crossover.v1",
        parent_hypothesis_id="scheduled.ma_crossover.fast_window",
        hypothesis_kind="trend_following",
        regime="unstratified",
        seed=config["search_seed"],
        first_axes=axes("first_fast_windows"),
        next_axes=axes("next_fast_windows"),
        search_space_cardinality_limit=16,
        market_universe=[b["instrument"]],
        gap_dimensions=[],
        observed_surface=b["surface"],
        threshold_policy_digest=digest_v1({"gap_measurement": "deferred"}),
        protected_digest_baseline=protected,
        campaign_meta=meta_clock if with_history else None,
        times=dict(zip(cycle.ResearchCycleTimesV1.model_fields, stamps[:8], strict=True)),
        follow_up_times=dict(
            zip(cycle.ResearchFollowUpTimesV1.model_fields, stamps[8:], strict=True)
        ),
    )


def _experiment_identity_code(work, run, packet, executor):
    """Pin before the first core write. Reconstruct older, unpinned origins from memory."""
    from scripts.ops.admit_scheduled_learning_v1 import _research_paths
    from scripts.ops.autonomy_control_v1.steuerung import verified_origin

    base, _ = _research_paths()
    evidence = packet["learning_evidence"]
    admission = digest_v1(packet)
    path = work / "jobs" / (evidence["content_hash"] + ".json")
    pin = work / "experiment-origin.json"
    require(pin.resolve() == pin and path.resolve() == path, "RESEARCH_RESUME_PATH")
    stored = read_v1(review._regular(pin)) if pin.exists() else None
    prior = read_v1(review._regular(path)) if path.exists() else None
    memory = work / "core"
    entries = list(memory.glob("*/canonical_experiment_memory_record_v1.json"))
    require(len(entries) <= 1, "RESEARCH_ORIGIN_CHANGED")
    origin = executor.git_sha
    if entries:
        entry = review._regular(entries[0])
        eid = entry.parent.name
        saved = core.CanonicalExperimentMemoryStoreV1(memory).get(eid)
        origin = saved["experiment_identity"]["git_sha"]
        dataset = read_v1(review._regular(memory / "observation.json"))
        identity = core._identity(dataset, replace(executor, git_sha=origin))
        require(
            dataset["admission"] == admission
            and core.sl02.derive_experiment_id_v1(identity["identity_digest"]) == eid,
            "RESEARCH_ORIGIN_CHANGED",
        )
    elif stored is not None:
        origin = stored["experiment"]
    require(verified_origin(base, run, origin) == executor.git_sha, "RESEARCH_ORIGIN_CHANGED")
    expected = dict(experiment=origin, admission=admission, run=run.identity(), authority="NONE")
    require(stored is None or stored == expected, "RESEARCH_ORIGIN_CHANGED")
    if prior is not None:
        require(
            entries
            and prior["code_sha"] == origin
            and prior["source"]["run"] == run.identity()
            and prior["source"]["admission"] == admission
            and prior["authority"] == "NONE",
            "RESEARCH_ORIGIN_CHANGED",
        )
        core.read_core_observation(work, prior["core_observation"], evidence, admission)
    if (memory / "intake.json").exists():
        require(
            entries and read_v1(review._regular(memory / "intake.json"))["experiment_id"] == eid,
            "RESEARCH_ORIGIN_CHANGED",
        )
    if stored is None and prior is None:
        publish_v1(pin, expected)
    return replace(executor, git_sha=origin)


def continue_admission(run, root, packet, handoff, *, lease=None, shadow_event=None):
    from scripts.ops.admit_scheduled_learning_v1 import (
        _research_paths,
        SURFACES,
        gate,
        _require_current_receiver,
    )

    case = gate._scheduled_case.get()
    require(case is not None and lease is not None, "RESEARCH_ORIGINAL_HANDOFF_REQUIRED")

    b = packet["binding"]
    base, store = _research_paths()
    evidence = packet["learning_evidence"]
    key = evidence["content_hash"]
    work = root / "research"
    require(
        work.resolve() == work
        and root == store / b["session"] / b["review_key"]
        and case.surface == b["surface"] == SURFACES[b["slot"]]
        and case.provenance_digest == b["provenance"]
        and case.decision_ref == b["decision"]
        and key == packet["optimization_admission"]["learning_evidence_digest"]
        and b["run"] == run.identity()
        and b["session"] == run.session(b["slot"])
        and evidence == handoff["learning_evidence"]
        and packet["authority"] == "NONE",
        "UNBOUND_SCHEDULED_RESEARCH",
    )
    work.mkdir(mode=0o700, exist_ok=True)
    _require_current_receiver(consumer_revision(base, run))
    from scripts.ops.admit_scheduled_learning_v1 import paper, shadow

    initial_code = scheduled.inspect_code_provenance_v1(scheduled.ROOT)
    require(
        initial_code.git_sha == consumer_revision(base, run)
        and initial_code.working_tree_status == "CLEAN",
        "RESEARCH_REVISION_CHANGED",
    )
    if b["slot"] in (1, 4):
        receipt = _read_shadow_outcome_receipt(review._regular(root / "outcome.json"))
        records, bundle, fixture = shadow._original_records(
            case.source[0], receipt["shadow_decision"]
        )
        require(not fixture, "FIXTURE_EXCLUDED")
        observation = core.shadow_observation(b, records, bundle, receipt)
    else:
        observation = core.paper_observation(b, handoff["measurement"], paper)
    experiment = _experiment_identity_code(work, run, packet, initial_code)
    core_ref = core.record_core_observation(
        work, packet, case, experiment, *observation, now=scheduled.now
    )
    # All original handoff writes and source reads are now complete.
    # Retain the research lease across worker execution and checkpoint readback.
    pins = _source_pins(root, b["slot"])
    lease.close()
    forward = continuation.forward_test(work, now=scheduled.now)
    metadata = _venue(base, run, b["native"])
    from src.experiments.scheduled_spread_gap_v1 import contract_v1

    spread = contract_v1(b["instrument"], metadata["instId"], metadata["instType"])
    require(metadata["instId"] == b["native"], "RESEARCH_NATIVE_MISMATCH")
    bars, market = _dataset(work, metadata, run)
    config = review._read(
        scheduled.ROOT / "config/research/github_scheduled_offline_research_v1.json"
    )
    return _research(
        run,
        work,
        packet,
        handoff,
        core_ref,
        forward,
        bars,
        market,
        config,
        spread,
        initial_code,
        lambda: _require_current_receiver(consumer_revision(base, run)),
        scheduled_session=True,
        pins=pins,
        original_shadow=receipt if b["slot"] in (1, 4) else None,
        shadow_event=shadow_event,
        experiment=experiment,
    )


def _source_pins(root, slot):
    names = ["first-observed.json", "admitted.json"]
    if slot in (1, 4):
        names.extend(["binding.json", "window.json", "outcome.json"])
    return {name: sha256(review._regular(root / name).read_bytes()).hexdigest() for name in names}


def _publish_checked(work, packet, path, value, scheduled_session, pins):
    from scripts.ops.admit_scheduled_learning_v1 import exclusive_v1

    def write():
        from src.experiments import scheduled_research_family_v1 as family

        current = family._active.get()
        if current is not None:
            require(current[0] == work and current[3]() is False, "FAMILY_STOP")
        publish_v1(path, value)
        require(read_v1(path) == value, "RESEARCH_PUBLICATION_CHANGED")

    if not scheduled_session:
        write()
        return
    root = work.parent
    with exclusive_v1(root / ".lock"):
        require(
            _source_pins(root, packet["binding"]["slot"]) == pins
            and read_v1(review._regular(root / "admitted.json")) == packet,
            "RESEARCH_ADMISSION_CHANGED",
        )
        write()


def _research(
    run,
    work,
    packet,
    handoff,
    core_ref,
    forward,
    bars,
    market,
    config,
    spread,
    initial_code,
    checkpoint,
    *,
    scheduled_session,
    pins=None,
    original_shadow=None,
    experiment=None,
    shadow_event=None,
):
    """Same native worker and causal readback for current and isolated historical cases."""
    b = packet["binding"]
    evidence = packet["learning_evidence"]
    key = evidence["content_hash"]
    root = work.parent
    job_path = work / "jobs" / (key + ".json")
    prior = read_v1(job_path) if job_path.exists() else None
    market_start = bars.index[0].isoformat()
    history, units = continuation.campaign(
        work, market_start, digest_v1(config), prior["history"] if prior else None
    )
    profile = _profile(work, packet, bars, market, config, with_history=bool(units))
    checkpoint()
    code = scheduled.inspect_code_provenance_v1(scheduled.ROOT)
    require(
        code == initial_code and code.working_tree_status == "CLEAN", "RESEARCH_REVISION_CHANGED"
    )
    if experiment is None:
        experiment = code
    source = dict(
        admission=digest_v1(packet),
        run=b["run"],
        slot=b["slot"],
        review_key=b["review_key"],
        surface=b["surface"],
        session=b["session"],
    )
    from src.experiments.scheduled_research_evaluation_v1 import SPLIT_WINDOWS

    # Pin new jobs before measuring. Never add windows on a legacy retry.
    policy = {"panel_windows": SPLIT_WINDOWS} if prior is None or "panel_windows" in prior else {}
    from src.experiments import scheduled_research_family_v1 as family

    design = family.binding(work, packet, run, config, market, bars)
    if prior is not None:
        require(prior.get("family_design") == design, "RESEARCH_FAMILY_CHANGED")
    if design is not None:
        require(
            scheduled_session and experiment == code and run.sha == code.git_sha,
            "FAMILY_ORIGINAL_RECEIVER",
        )
        policy["family_design"] = design
    inputs = digest_v1(
        dict(
            **policy,
            market=market,
            scheduled_spread=spread,
            profile=profile.model_dump(mode="json"),
            config=config,
        )
    )
    job = dict(
        **policy,
        started_utc=read_v1(job_path)["started_utc"] if job_path.exists() else scheduled.now(),
        source=source,
        core_observation=core_ref,
        scheduled_spread=spread,
        input_digest=inputs,
        code_sha=experiment.git_sha,
        forward_test=forward,
        research_config=digest_v1(config),
        market_start=market_start,
        campaign_meta=profile.campaign_meta,
        meta_digests=[r["learning_digest"] for r in history],
        history=history,
        gap_returns=[r["gap"] for r in history if r["gap"]],
        authority="NONE",
    )
    if experiment != code:
        require(
            scheduled_session
            and (
                digest_v1(prior) == digest_v1(job)
                if prior is not None
                else read_v1(review._regular(work / "experiment-origin.json"))
                == dict(
                    experiment=experiment.git_sha,
                    admission=digest_v1(packet),
                    run=run.identity(),
                    authority="NONE",
                )
            ),
            "RESEARCH_RESUME_CHANGED",
        )
    _publish_checked(work, packet, job_path, job, scheduled_session, pins)
    if experiment != code:
        # Keep the actual reader revision outside the original identity.
        resume = work / "resumptions" / (code.git_sha + ".json")
        require(resume.resolve() == resume, "RESEARCH_RESUME_PATH")
        publish_v1(
            resume,
            dict(
                job=digest_v1(job),
                experiment=experiment.git_sha,
                executor=code.git_sha,
                authority="NONE",
            ),
        )
    completed = work / "completed" / (key + ".json")
    if not completed.exists():
        options = {}
        started = job["started_utc"]
        fn = cycle.run_offline_paper_ddo_research_cycle_v1
        if b["slot"] in (1, 4):
            fn = cycle.run_offline_shadow_ddo_research_cycle_v1
            options["shadow_measurement"] = (
                original_shadow
                if scheduled_session
                else _read_shadow_outcome_receipt(review._regular(root / "outcome.json"))
            )
        token = cycle._scheduled_research.set((handoff, profile, spread))
        try:
            result = fn(
                work,
                key,
                handoff=handoff,
                request=profile,
                bars=bars,
                cfg=config["engine"],
                code=experiment,
                campaign_history=units,
                **options,
            )
        finally:
            cycle._scheduled_research.reset(token)
        if result["status"] == "MECHANISM_INCOMPLETE":
            return dict(status="WAITING_FOR_EVALUATION", evaluation=result["evaluation"])
        follow = result.get("follow_up") or {}
        artifacts = [
            v
            for v in (
                result["first_artifact_id"],
                result["next_artifact_id"],
                follow.get("artifact_id"),
            )
            if v
        ]
        end_path = work / "completion-clock.json"
        if not end_path.exists():
            publish_v1(end_path, dict(end=scheduled.now(), result=digest_v1(result)))
        end = read_v1(end_path)
        require(end["result"] == digest_v1(result), "COMPLETION_CHANGED")
        record = dict(
            **policy,
            started_utc=started,
            completed_utc=end["end"],
            source=source,
            core_observation=core_ref,
            forward_test=forward,
            input_digest=inputs,
            learning_digest=key,
            result_digest=digest_v1(result),
            instrument_id=b["instrument"],
            strategy_id=profile.strategy_id,
            strategy_version=profile.strategy_version,
            status=result["status"],
            artifacts=artifacts,
            authority="NONE",
        )
        from src.experiments.scheduled_research_evaluation_v1 import panel_failures

        with replay_point("chain_readback"):
            checked = read_learning_research_chain_v1(work, key, completed=record)
            panel_failures(work, checked["research_panel"], verify=False)
        _publish_checked(work, packet, completed, record, scheduled_session, pins)
    timing = read_v1(completed)
    require(
        pd.Timestamp(profile.follow_up_times.measurement)
        <= pd.Timestamp(timing["started_utc"])
        <= pd.Timestamp(timing["completed_utc"])
        <= pd.Timestamp.now(tz="UTC"),
        "RESEARCH_EXECUTION_CLOCK_INVALID",
    )
    with replay_point("chain_readback"):
        chain = read_learning_research_chain_v1(work, key)
    bound = read_v1(work / "offline-ddo-research" / key / "request.json")
    require(
        bound["learning_evidence"] == evidence
        and bound["optimization_admission"] == packet["optimization_admission"]
        and bound["profile_digest"] == digest_v1(profile.model_dump(mode="json"))
        and chain["source"] == source
        and chain["core_observation"] == core_ref
        and bound["scheduled_spread"] == spread,
        "RESEARCH_RETURN_CHANGED",
    )
    if b["slot"] in (1, 4):
        measurement = (
            original_shadow
            if scheduled_session
            else _read_shadow_outcome_receipt(review._regular(root / "outcome.json"))
        )["market_observation"]["measurement"]
        require(
            bound["shadow_outcome_receipt_digest"] == b["source_digest"]
            and bound["shadow_log_return"]
            == dict(
                value=measurement["log_return"],
                horizon_start_time_utc=measurement["horizon_start_time_utc"],
                evaluation_time_utc=measurement["evaluation_time_utc"],
                n_bars=measurement["n_bars"],
            ),
            "SHADOW_RESEARCH_MEASUREMENT_CHANGED",
        )
    else:
        m = handoff["measurement"]
        require(
            bound["paper_outcome_digest"] == b["source_digest"]
            and bound["paper_net_pnl"]
            == dict(value=m["simulated_net_pnl"], currency=m["currency"]),
            "PAPER_RESEARCH_MEASUREMENT_CHANGED",
        )
    from src.experiments.scheduled_research_decision_v1 import research_decision

    if design is not None:
        from src.experiments.canonical_native_research_session_v1 import (
            NativeResearchExecutionArchiveV1,
        )

        archive = NativeResearchExecutionArchiveV1(
            work / "offline-ddo-research" / key / "native-archive"
        )
        packets = [archive._read_packet(i) for i in timing["artifacts"]]
        family.replay(work, packets, bars, config, design)
    decision = research_decision(work, chain, timing)
    _publish_checked(work, packet, work / "chain.json", chain, scheduled_session, pins)
    _candidate_return(run, work, packet, chain, decision, scheduled_session, shadow_event)
    return dict(
        status="RESEARCH_VERIFIED",
        research_decision=decision,
        learning_digest=key,
        core_observation=core_ref,
        mechanism=chain["status"],
        evaluation=chain["evaluation"],
        follow_up=chain["follow_up_status"],
        authority="NONE",
    )


def _candidate_return(run, work, packet, chain, decision, scheduled_session, shadow_event):
    """Only an explicitly supplied first mandate may enter the 09a path."""
    from src.experiments.scheduled_candidate_shadow_v1 import advance

    if not scheduled_session:
        require(shadow_event is None, "SHADOW_HISTORICAL")
        return
    if shadow_event is not None and "candidate" in shadow_event:
        from src.learning.stunde_null_candidate_v1 import dispatch

        require(set(shadow_event) == {"candidate"}, "SHADOW_FIRST_ONLY")
        request = shadow_event["candidate"]
        if isinstance(request, dict) and "search" in request:
            from src.learning.stunde_null_candidate_return_v1 import reopen
            from src.learning.stunde_null_candidate_v1 import inspect

            require(set(request) == {"registration", "search", "trusted"}, "SHADOW_SEARCH_FIELDS")
            duty = inspect(run, work, packet, chain, **request["registration"])
            require(
                duty["status"] == "REGISTERED"
                and core._safe(work, "candidate-shadow/ready.json").is_file(),
                "SHADOW_SEARCH_PARENT",
            )
            require(
                read_v1(core._safe(work, "candidate-shadow/delivery.json"))["registration"]
                == digest_v1(duty),
                "SHADOW_SEARCH_BINDING",
            )
            followup = advance(work, chain)
            require(
                followup and followup["status"] == "VERIFIED" and followup["plan"] == duty["plan"],
                "SHADOW_SEARCH_READY",
            )
            followup["contrast"] = reopen(
                work, chain, request["search"], trusted=request["trusted"]
            )
        elif isinstance(request, dict) and "delivery" in request:
            from src.learning.stunde_null_candidate_return_v1 import deliver

            followup = deliver(run, work, packet, chain, request)
        else:
            followup = dispatch(run, work, packet, chain, request)
    else:
        if shadow_event is not None and shadow_event.get("instruction") is not None:
            require(
                core._safe(work, "candidate-shadow/plan.json").is_file(), "SHADOW_FIRST_MANDATE"
            )
        followup = advance(work, chain, **(shadow_event or {}))
    if followup is not None:
        decision["candidate_shadow"] = followup
