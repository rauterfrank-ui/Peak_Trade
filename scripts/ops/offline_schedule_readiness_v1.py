"""One future Schedule day. No bootstrap, dispatch, polling, signature or acceptance."""

import json
import os
from pathlib import Path

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_supply_v1 as supply
from scripts.ops import offline_schedule_funding_v2 as funding
from scripts.ops import scheduled_learning_research_v1 as learning
from scripts.ops import offline_schedule_closure_v1 as closure

watch, study, signals = supply.watch, supply.study, supply.signals
s, h, ctx, NS = supply.s, supply.h, study.ctx, supply.NS
check, read = s._check, watch._read


def _option(native, rule, spec, before):
    points = [
        dict(
            member=m,
            block=b,
            trial_ns=start * NS,
            point=label,
            at_ns=t * NS,
            before_ns=t * NS + s.MIN,
        )
        for m, b, start, label, t in study.protocol.single.schedule(rule)
    ]
    lead = spec["observation"]["lead_ns"]
    span = study.observer.ticks.capture_span(spec["preparation"])
    phases = []
    for phase in reversed(rule["phases"]):
        known = phase["phase_known"] * NS
        ticks = []
        for i in reversed(range(rule["count"])):
            at = (phase["start"] + i * rule["stride"]) * NS
            study.protocol.single.due(rule, at // NS)
            start, stop = study.observer.ticks.capture_window(at - lead, at, span)
            ticks.append(
                dict(
                    capture_ns=start,
                    start_before_ns=stop - span,
                    finish_before_ns=stop,
                    at_ns=at,
                    author_before_ns=at + NS,
                    witness_before_ns=before,
                )
            )
            before = at - lead
        phases.append(
            dict(
                name=phase["name"],
                known_ns=known,
                author_before_ns=known + NS,
                acknowledged_before_ns=before,
                ticks=ticks[::-1],
            )
        )
        before = known
    return dict(native=native, rule=s.dg(rule), points=points, phases=phases[::-1])


def preview(root: Path, proposal, *, trusted, revision):
    """Check all declared alternatives without choosing one. Times in UTC nanoseconds."""
    h.attribution._offline()
    signals._layout(root)
    plan = s.read(proposal, trusted)
    check(
        not os.path.lexists(root)
        and root.parent.is_dir()
        and set(plan) == {"series", "windows", "origins", "study"}
        and plan["origins"] == "NEW_PUBLIC_N5",
        "PREVIEW_FRESH",
    )
    series, spec = plan["series"], plan["study"]
    check(
        isinstance(series["days"], list)
        and len(series["days"]) == 1
        and set(series["days"][0]) == {"slot", "criteria", "stress"}
        and series["revision"] == revision
        and all(s.stamp(series[k]) for k in ("first_open_ns", "advance_ns", "lead_ns")),
        "PREVIEW_SERIES",
    )
    date = series["first_open_ns"]
    key = str(date)
    check(
        set(plan["windows"]) == {key}
        and {"journal", "preparation", "qualification", "observation"} <= set(spec),
        "PREVIEW_STAGES",
    )
    terms = plan["windows"][key]
    watch.research._terms(terms, dict(open_ns=date))
    sources = study.bind(root, spec, plan["windows"])
    check(all(not any(Path(p[0]).iterdir()) for p in sources["paths"]), "PREVIEW_REUSE")
    period = spec["windows"][key]
    policy = spec["journal"]
    options = spec["qualification"]["days"][key]
    check(set(options) == set(policy["funding"][key]), "PREVIEW_OPTIONS")
    due, shadow, floor = funding.role_floor(date)
    opening = ctx._at(period["start"]) - s.MIN
    prefix = opening - policy["lead_ns"]
    ready = ctx._at(period["end"]) + s.MIN
    first, search, second = (
        ctx._at(terms[k]) for k in ("first_close", "search_at", "second_close")
    )
    deadline = first - s.MIN
    spare = prefix - floor
    schedules = {}
    for native, rule in options.items():
        product = products.slot(native)
        choice = dict(series["days"][0], native=native, instrument=product.instrument_id)
        if product.instrument_type == "FUTURES":
            products.verify(product, rule.get("xperp"), date, second + 360 * s.MIN)
            choice["xperp"] = rule["xperp"]
        [(start, d)] = signals.planning._windows(dict(series, days=[choice]))
        schedules[native] = _option(native, rule, spec, deadline)
    funding.preview(spec, key, terms, schedules, prefix, shadow)
    now = watch._now()
    development = d["development_ns"]
    check((max(start, now) // NS + 1) * NS < development, "PREVIEW_BOOKING")
    return s.sealed(
        dict(
            schema="s4.schedule.preview.v1",
            authority="NONE",
            status="PLAN_ONLY" if spare > 0 else "TIMING_CONFLICT",
            root=str(root),
            paths=sources["paths"],
            proposal=trusted,
            revision=revision,
            checked_ns=now,
            start_ns=start,
            development_ns=development,
            open_ns=date,
            due_ns=due,
            receiver_age_ns=s.journal.RECEIVER_MAX_AGE_S * NS,
            role_duration_ns=s.journal.DURATION * NS,
            earliest_o4_end_ns=shadow,
            o4_archive_age_ns=watch.intake._MAX_END_AGE_SECONDS * NS,
            role_margin_ns=spare,
            options=schedules,
            channels=sorted(sources["channels"]),
            preparation_ns=prefix,
            lock_before_ns=opening,
            ready_after_ns=ready,
            reserve_ns=policy["reserve_ns"],
            observation_before_ns=deadline,
            minutes=(ready - opening) // s.MIN - 1,
            search_ns=search,
            windows={
                phase: dict(
                    register_before_ns=t - s.MIN,
                    first_close_ns=t,
                    last_close_ns=t + 359 * s.MIN,
                    count=360,
                )
                for phase, t in (("A", first), ("B", second))
            },
        )
    )


def _history(history, report_pin, case):
    final = history.load(full=True, repair=False)
    check(
        final
        and s.dg(final) == report_pin
        and final["status"] == "SERIES_ENDED"
        and len(final["days"]) == 1,
        "COLD_REPORT",
    )
    [row] = final["days"]
    check(
        row["status"] == "MEASURED"
        and all(row[k] == v for k, v in case.items())
        and all(s.pin(row[k]) for k in ("request", "cycle", "windows")),
        "COLD_MEASUREMENT",
    )
    for number in range(1, final["number"] + 1):
        previous = read(history.archive, f"{number}.json")
        [day] = previous["days"]
        check(
            all(day[k] == v for k, v in case.items())
            and all(
                k not in day or day[k] == row[k]
                for k in (
                    "pins",
                    "booking",
                    "delivery",
                    "run",
                    "attempt",
                    "request",
                    "cycle",
                    "windows",
                    "mandate",
                )
            )
            and day["status"] not in set(watch._DONE) - {"MEASURED"},
            "COLD_REBIND",
        )
    return row


def _public(worker, owner, run, row, dispatch):
    key = row["request"]
    public = signals._layout(owner.inbox.root)[2]
    source = h._safe(public, f"s4-public/{key}")
    vault = h._safe(owner.root, key)
    link = read(worker.receiver, f"s4-calendar/{row['pins']['term']}/public.json")
    check(s.dg(link) == dispatch["public_link"] and link["request"] == key, "COLD_PUBLIC")
    previous = run.created * NS
    for stage in supply.custody._STAGES:
        item = read(source, f"{stage}.json")
        proof = read(source, f"{stage}-confirmed.json")
        check(
            read(vault, f"{stage}.json")
            == dict(anchor=owner.anchor, request=key, stage=stage, body=item)
            and proof
            == dict(request=key, stage=stage, pin=s.dg(item), confirmed_ns=proof["confirmed_ns"])
            and previous <= proof["confirmed_ns"] <= link["linked_ns"] <= dispatch["issued_ns"],
            "COLD_PUBLIC",
        )
        previous = proof["confirmed_ns"]
    check(
        all(item[k] == link[k] for k in ("receipt", "selection", "generation", "request", "bundle"))
        and item["plan"] == s.dg(read(source, "plan.json")),
        "COLD_RECEIPT",
    )


def _role_history(worker, folder, run, slot, job, answer, proof, launch):
    # _snapshot reads all jobs and ordered events in one read-only transaction.
    # Restore the two columns fixed by its WHERE clause for cycle._receipt's digest.
    raw = job.copy()
    events = [dict(run=run.id, slot=slot, **e) for e in raw.pop("events")]
    check(events and s.dg([raw, events]) == proof["journal"], "COLD_JOURNAL")
    binding = json.loads(job["binding"])
    owner = read(folder, f"owner-{slot}.json")
    identity = worker._identity(run, slot, owner)
    prepared = read(folder, f"confirmed-prepare-{slot}.json")
    observed = read(folder, f"confirmed-observe-{slot}.json")
    check(
        identity["task"] == answer["task"]
        and identity["origin"] == binding["origin"]
        and owner["config"] == binding["config"]
        and s.dg(prepared) == proof.get("prepared")
        and s.dg(observed) == proof["observed"]
        and observed["request"] == launch["observe"],
        "COLD_CONFIRMATION",
    )
    ready = worker._confirmed(folder, slot, "prepare", dict(identity, config=binding["config"]))
    seen = worker._confirmed(folder, slot, "observe", dict(identity, binding=s.dg(binding)))
    check(
        round(events[0]["at"] * NS)
        <= answer["accepted_ns"]
        <= ready
        <= answer["bound"]["bound_ns"]
        <= launch["at_ns"]
        <= seen
        <= round(job["updated"] * NS),
        "COLD_ROLE_CLOCK",
    )
    return binding


def _roles(worker, owner, run, row, complete, body):
    folder = h._safe(worker.receiver, f"receiver/s4-roles/{run.id}")
    dispatch = read(folder, "dispatch.json")
    _public(worker, owner, run, row, dispatch)
    original = read(owner.root, row["request"] + "/answers.json")
    check(
        original["anchor"] == owner.anchor
        and original["request"] == row["request"]
        and original["run"] == run.identity()
        and original["attempt"] == run.attempt
        and original["report"] == s.dg(read(folder, "responses.json"))
        and read(folder, "checked.json")
        == dict(request=row["request"], witness=s.dg(original), authority="NONE"),
        "COLD_ANSWERS",
    )
    scope = dispatch["question"]["scope"]
    check(
        s.dg(dispatch) == complete["dispatch"]
        and dispatch["run"] == run.identity()
        and dispatch["attempt"] == run.attempt
        and dispatch["public"]["slot"] == 3
        and dispatch["public_receipt"] == complete["public"]
        and all(dispatch[k] == body[k] for k in ("design", "signal", "bundle"))
        and all(scope[k] == row[k] for k in ("native", "instrument"))
        and set(complete["returns"]) == set(map(str, s.journal.SURFACES)),
        "COLD_DISPATCH",
    )
    queue = s.journal.Journal(worker.receiver / "receiver")
    jobs, _ = watch.intake.review._snapshot(queue, run, exact_attempt=True)
    for slot, surface in s.journal.SURFACES.items():
        answer = complete["returns"][str(slot)]
        proof = original["tasks"][answer["task"]]
        launch = read(folder, f"launched-{slot}.json")
        response = s.read(read(folder, f"response-{slot}.json"), answer["reply"])
        check(
            response["task"] == answer["task"]
            and proof["response"] == answer["reply"]
            and proof["slot"] == slot
            and proof["session"] == run.session(slot)
            and all(
                proof[k] == answer[k]
                for k in ("bound", "journal", "selected", "keys", "accepted_ns")
            )
            and proof["launch"] == s.dg(launch) == s.dg(read(folder, f"entry-{slot}.json")),
            "COLD_RESPONSE",
        )
        job = jobs[slot]
        binding = _role_history(worker, folder, run, slot, job, answer, proof, launch)
        admitted = read(worker.learning, f"{run.session(slot)}/{answer['selected']}/admitted.json")
        a = admitted["binding"]
        s._guard(worker._veto)
        _, item, keys = closure.roles._select(
            watch.intake, run, slot, response["row"], launch["at_ns"], round(job["updated"] * NS)
        )
        root = h._safe(worker.learning, run.session(slot) + "/" + answer["selected"])
        source = closure._source(queue, run, slot, item)
        if slot in (1, 4):
            receipt = learning._read_shadow_outcome_receipt(h._safe(root, "outcome.json"))
            _shadow_time(item, receipt["market_observation"]["evaluated_at_utc"])
        check(
            proof["source"] == source
            and keys == answer["keys"]
            and item["review_key"] == answer["selected"]
            and closure.roles._outcome(watch.intake, run, slot, item, root, a) == answer["outcome"],
            "COLD_OUTCOME",
        )
        s._guard(worker._veto)
        check(
            job["state"] == "RETURNED"
            and binding["schedule_task"] == answer["task"]
            and read(folder, f"accepted-{slot}.json")
            == dict(task=answer["task"], accepted_ns=answer["accepted_ns"])
            and read(folder, f"bound-{slot}.json") == answer["bound"]
            and answer["bound"]["binding"] == s.dg(binding)
            and read(folder, f"return-{slot}.json") == answer
            and s.dg(admitted) == answer["admission"]
            and a["review_key"] == answer["selected"]
            and a["run"] == run.identity()
            and a["session"] == run.session(slot)
            and a["surface"] == surface
            and a["slot"] == slot
            and a["initial_selection"] == answer["selection"]
            and all(a[k] == row[k] for k in ("native", "instrument")),
            "COLD_ROLE",
        )


def _measured(supervisor, series, copy_pin, report_pin, limits=None):
    _, worker, history, [case] = supervisor._bind(series, series["sha256"], copy_pin)
    owner = supervisor.windows.handoff.read_pin
    check(not supervisor._veto(worker), "COLD_VETO")
    row = _history(history, report_pin, case)
    key = row["request"]
    # MEASURED pins the verdict indirectly through windows.json.
    vault = h._safe(owner.root, key)
    row = dict(row, verdict=read(vault, "windows.json")["verdict"])
    watch._verify_files(worker, owner, row)
    q, run = supply.custody._request(owner.inbox, worker, series["body"], key)
    check(q["attempt"] == row["attempt"] and run.id == row["run"], "COLD_SIGNAL")
    complete = read(worker.receiver, f"receiver/s4-roles/{run.id}/complete.json")
    slot = row["slot"]
    selected = complete["returns"][str(slot)]["selected"]
    work = h._safe(worker.learning, f"{run.session(slot)}/{selected}/research")
    body = read(work, "s4-schedule/cycle.json")
    with s.offline_copy(worker.receiver, worker.learning):
        _roles(worker, owner, run, row, complete, body)
    hand = h._safe(work, "stunde-null-handoff")
    lineage = s.read(read(hand, "lineage.json"), body["lineage"])
    request = read(vault, "research.json")
    verdict = read(vault, "verdict.json")
    check(
        body["run"] == run.identity() == request["run"]
        and body["design"] == row["pins"]["design_pin"]
        and body["slot"] == lineage["slot"] == slot
        and lineage["native"] == row["native"]
        and body["bundle"] == lineage["roles"]
        and body["mandate"] == lineage["mandate"] == row["mandate"]
        and body["measurement"]
        == s.dg(read(hand, "measurement.json"))
        == lineage["routes"]["FG-26-OPT"]["measurement"]
        and request["archive"] == watch.research._archive(work)
        and request["term"] == row["pins"]["term"]
        and request["request"] == key
        and request["attempt"] == run.attempt
        and request["complete"] == s.dg(complete)
        and request["witness"] == s.dg(read(vault, "answers.json"))
        and verdict["status"] == "REVIEWED_CANDIDATE"
        and verdict["request"] == s.dg(request)
        and read(work, "s4-schedule/reviewed.json")
        == dict(verdict=row["verdict"], request=s.dg(request), authority="NONE"),
        "COLD_LINEAGE",
    )
    ticket = verdict["approval"]
    original = read(hand, "mandate.json")
    mandate = s.read(original, body["mandate"])
    check(
        ticket["mandate_pin"] == body["mandate"]
        and ticket["mandate"] == original
        and mandate["slot"] == slot
        and mandate["roles"] == body["bundle"],
        "COLD_MANDATE",
    )
    proof = watch.windows._window_proof(work, vault, s.sealed(body), limits)
    check(proof == read(vault, "windows.json") and s.dg(proof) == row["windows"], "COLD_TAPES")
    first = proof["tapes"]["A"]["plan"]
    check(
        s.dg(read(hand, "first.json"))
        == s.dg(dict(plan=first, mandate=body["mandate"], **h.LIMITS)),
        "COLD_FIRST_RECEIPT",
    )
    for phase, base in (("A", work), ("B", hand / "successor")):
        plan = read(base, "candidate-shadow/plan.json")
        check(
            plan["native"] == row["native"]
            and plan["underlying"] == products.slot(row["native"]).index_id
            and plan["first_close"] == mandate["first_close" if phase == "A" else "second_close"]
            and h._utc(plan["registered"]) < h._utc(plan["first_close"]) - h.MINUTE
            and plan["count"] == 360
            and read(vault, f"window-{phase}.json")
            == dict(
                phase=phase,
                prior=None if phase == "A" else first,
                plan=s.dg(plan),
                verdict=row["verdict"],
                complete=s.dg(complete),
                authority="NONE",
            ),
            "COLD_PLAN",
        )
    second = read(hand, "second.json")
    watch.windows._second(work, hand, second, first, ticket)
    measured = read(hand, "measurement.json")
    control, variant = measured["reference"], measured["proposed"]
    check(
        s.dg(measured) == body["measurement"]
        and measured["plan"] == s.dg(second) == proof["tapes"]["B"]["plan"]
        and measured["tape"] == proof["tapes"]["B"]["tape"]
        and measured["observation"] == s.dg([measured["plan"], measured["tape"]])
        and measured["unit"] == second["unit"]
        and control["parameters"] == second["reference"] == request["decision"]["parameters"]
        and variant["parameters"] == second["parameters"] != second["reference"]
        and control["costs"] == variant["costs"]
        and all(
            type(arm["observed"]) in (int, float) and -1 < arm["observed"] < float("inf")
            for arm in (control, variant)
        )
        and type(measured["difference"]) in (int, float)
        and measured["difference"] == variant["observed"] - control["observed"],
        "COLD_COMPARISON",
    )
    check(not supervisor._veto(worker), "COLD_VETO")
    return dict(row, measurement=body["measurement"]), work, vault, history, worker


def _shadow_time(row, available):
    start = watch.intake.review.shadow_o4_window_start_v1(row["decision_at"])
    opening = ctx._at(start.isoformat() + "Z")
    end = opening + 2 * 60 * s.MIN
    check(
        ctx._at(row["measurement_start"]) == opening
        and ctx._at(row["measurement_end"]) == end
        and end
        <= closure.roles._ns(available)
        <= min(watch._now(), end + watch.intake._MAX_END_AGE_SECONDS * NS),
        "COLD_O4_TIME",
    )


def _study(root, binding, work, vault, veto):
    lock = read(vault, "context.json")
    request = read(vault, "research.json")
    key = s.dg(request)
    check(
        read(work, "s4-schedule/context-pin.json")
        == dict(lock=lock["sha256"], request=key, authority="NONE"),
        "COLD_CONTEXT",
    )
    question = dict(request=key, stage="observation", parent=lock, authority="NONE")
    check(
        study.supply(root, binding, question, s.dg(question), veto, read_only=True), "COLD_PENDING"
    )
    folder = h._safe(root, f"source/context/{key}/observation")
    origins = read(folder, "origins.json")
    reply = read(folder, "response.json")
    packet = reply["packet"]
    original = read(vault, "study.json")
    check(
        set(origins["pins"]) == set(study.CHANNELS)
        and original == read(vault, "verdict.json")["approval"]["study"]
        and original
        == ctx.evaluate(
            lock,
            packet,
            lock_pin=lock["sha256"],
            observation_pin=packet["sha256"],
            cutoff=original["body"]["cutoff"],
            bars=study.frame_of(reply["bars"]),
            cfg=json.loads(s.CONFIG.read_bytes())["engine"],
        ),
        "COLD_STUDY",
    )
    return dict(context=key, study=original["sha256"], sources=s.dg(origins))


def _open(root, preview_packet, preview_pin, trusted, veto):
    h.attribution._offline()
    signals._layout(root)
    check(veto() is False, "COLD_VETO")
    expected = s.read(preview_packet, preview_pin)
    source = h._safe(root, "source")
    m = read(source, "manifest.json")
    check(
        s.dg(m) == trusted
        and m["origin"] == supply.custody._identity(source)
        and m["schema"] == "s4_slot3_supply.v1"
        and m["authority"] == "NONE"
        and expected["schema"] == "s4.schedule.preview.v1"
        and expected["authority"] == "NONE"
        and expected["status"] == "PLAN_ONLY"
        and expected["root"] == str(root),
        "COLD_MANIFEST",
    )
    proposal = s.read(m["proposal"], expected["proposal"])
    series = s.read(m["series"], m["series"]["sha256"])
    key = str(expected["open_ns"])
    [day] = series["days"]
    seed = m["first"][key]
    choice = seed["choice"]
    binding = m["study"]
    check(binding["preparation"] == proposal["study"]["preparation"], "COLD_PREPARATION")
    [calendar] = binding["journal"]["calendar"].values()
    native = day["native"]
    check(
        proposal["origins"] == "NEW_PUBLIC_N5"
        and set(m["first"]) == {key}
        and expected["revision"] == series["revision"]
        and key == str(series["first_open_ns"])
        and expected["checked_ns"] <= seed["known_ns"] < expected["development_ns"]
        and seed["source"] == str(source / key)
        and choice
        == supply.market.read_first(source / key, series["revision"], seed["known_ns"] / NS)
        and series
        == dict(
            proposal["series"],
            days=[
                dict(
                    proposal["series"]["days"][0],
                    native=choice["native"],
                    instrument=choice["instrument"],
                    **({"xperp": choice["xperp"]} if "xperp" in choice else {}),
                )
            ],
        )
        and binding["paths"] == expected["paths"]
        and sorted(binding["channels"]) == expected["channels"]
        and s.dg(binding["qualification"]["days"][key]) == expected["options"][native]["rule"]
        and calendar["choice"] == s.dg(seed)
        and calendar["selection"] == choice
        and calendar["series"] == m["series"]["sha256"]
        and calendar["day"] == key
        and calendar["preparation_ns"] == expected["preparation_ns"]
        and calendar["opening_ns"] == expected["lock_before_ns"]
        and calendar["deadline_ns"] == expected["observation_before_ns"]
        and calendar["window"]["native"] == native
        and calendar["window"].get("xperp") == choice.get("xperp")
        and calendar["instrument"] == day["instrument"],
        "COLD_FIRST",
    )
    study.protocol.single.check_selection(seed, binding["qualification"]["days"][key])
    original = supply._Calendar(source, m["series"], m["first"], veto)
    off = signals._unavailable
    inbox = signals.SignalIntake(root / "copy", off, original.lookup, veto, get=off)
    owner = supply.custody.PublicCustody(inbox, root / "witness", m["witness"])
    hand = supply.handoff.PublicHandoff(inbox, owner, off, off)
    supervisor = watch.ScheduleSupervisor(watch.windows.RoleWindows(hand, None, m["policy"], off))
    check(
        read(owner.root, "research-policy.json")["windows"] == proposal["windows"]
        and study._roots(root, *(p[0] for p in binding["paths"])) == binding["paths"],
        "COLD_ROOT",
    )
    return m, supervisor


def readback(root: Path, preview_packet, *, preview_pin, trusted, report_pin, veto, programme=None):
    """Cold inspection only. Supply three independently retained pins, never a local approval."""
    stop = supply._stop(root, veto)
    manifest, supervisor = _open(root, preview_packet, preview_pin, trusted, stop)
    row, work, vault, history, worker = _measured(
        supervisor,
        manifest["series"],
        manifest["copy"],
        report_pin,
        manifest.get("study", {}).get("preparation", {}).get("freshness"),
    )
    calendar = None
    if funding.conditional(manifest):
        calendar = funding.audit(programme, manifest, stop, final=True)
        funding.reconcile(manifest["study"], work, calendar["settlements"])
    with s.offline_copy(worker.receiver, worker.learning):
        result = _study(root, manifest["study"], work, vault, worker._veto)
    check(
        s.dg(read(root, "source/manifest.json")) == trusted
        and s.dg(history.load(full=True, repair=False)) == report_pin
        and not supervisor._veto(worker),
        "COLD_CHANGED",
    )
    return s.sealed(
        dict(
            status="READBACK_ONLY",
            authority="NONE",
            preview=preview_pin,
            manifest=trusted,
            report=report_pin,
            day=row,
            **({"funding": calendar["proof"]} if calendar is not None else {}),
            **result,
        )
    )


def _grid_originals(binding, origins, guard):
    """Use only the two raw archives already authenticated by the cold study reader."""
    external = study.external
    [window] = binding["days"].values()
    raw, _ = external._paths(window)
    seals, series = [], []
    check(
        binding["channels"]["execution"] == external.ORIGINS["execution"]
        and origins["binding"] == s.dg(binding),
        "ORIGINAL_SOURCE",
    )
    for folder in binding["paths"]:
        guard()
        root = Path(folder[0])
        capture = read(root, raw)
        seal = read(root, external.marker(window))
        check(seal["capture"] == s.dg(capture) and capture["window"] == window, "ORIGINAL_CAPTURE")
        seals.append(s.dg(seal))
        pages = iter(capture["pages"])

        def get(role, endpoint, params):
            page = next(pages, None)
            check(
                page
                and (page["role"], page["endpoint"], page["params"]) == (role, endpoint, params),
                "ORIGINAL_PAGE",
            )
            return funding.prep.fresh.rows(page["body"])

        points, _ = external._market(window, get, bool(series))
        check(next(pages, None) is None, "ORIGINAL_TAIL")
        series.append(points)
    check(
        len(series) == 2 and s.dg(seals) == origins["pins"]["execution"]["captures"],
        "ORIGINAL_SEALS",
    )
    return series


def _match_grid(grids, selected, close):
    # The exchange labels the open in milliseconds. Tapes label the close in nanoseconds.
    at = (close - s.MIN) // funding.MS
    for series in grids:
        for role in ("ohlcv", "mark", "index"):
            candle = series[role].get(at)
            point = selected[role]
            check(
                candle
                and candle[0] == point[0] == str(at)
                and candle[-1] == point[-1] == "1"
                and len(candle) == len(point) == (9 if role == "ohlcv" else 6)
                and all(
                    funding._rate(x) == funding._rate(y)
                    for x, y in zip(candle[1:-1], point[1:-1], strict=True)
                ),
                "ORIGINAL_CANDLE",
            )
        settled = max((k for k in series["funding"] if k <= at), default=None)
        item = selected["funding"]
        check(
            settled is not None
            and settled == int(item["fundingTime"])
            and all(
                funding._rate(series["funding"][settled][k]) == funding._rate(item[k])
                for k in ("fundingRate", "realizedRate")
            ),
            "ORIGINAL_SETTLEMENT",
        )


def _overlap(first, second, proof, grids, load, guard):
    start = second["lock_before_ns"] + s.MIN
    check(
        second["minutes"] == 960
        and second["ready_after_ns"] == start + 960 * s.MIN
        and first["windows"]["A"]["first_close_ns"] == start,
        "ORIGINAL_GRID",
    )
    seen = set()
    phases = {}
    for phase in ("A", "B"):
        schedule = first["windows"][phase]
        begin = schedule["first_close_ns"]
        check(
            schedule["count"] == 360
            and schedule["last_close_ns"] == begin + 359 * s.MIN
            and begin % s.MIN == 0
            and start <= begin
            and schedule["last_close_ns"] < second["ready_after_ns"],
            "ORIGINAL_GRID",
        )
        pins = []
        retries = 0
        margin = s.MIN
        for i in range(360):
            guard()
            close = begin + i * s.MIN
            check(close not in seen, "ORIGINAL_DUPLICATE")
            seen.add(close)
            row, selected = load(phase, close)
            _match_grid(grids, selected, close)
            check(
                i or int(selected["funding"]["fundingTime"]) * funding.MS == close - s.MIN,
                "ORIGINAL_ANCHOR",
            )
            pins.append(s.dg(row))
            retries += sum(len(x["attempts"]) - 1 for x in row["responses"].values())
            margin = min(margin, close + s.MIN - ctx._at(row["recorded"]))
        check(s.dg(pins) == proof["tapes"][phase]["tape"] and margin > 0, "ORIGINAL_TAPE")
        phases[phase] = dict(
            tape=s.dg(pins), count=len(pins), retries=retries, minimum_reserve_ns=margin
        )
    return dict(minutes=len(seen), phases=phases)


def originals(first, second, left, right, work, guard):
    """Join two full readbacks. No HTTP, signer, cloned bars or manual success flag."""
    native = left["day"]["native"]
    proof = read(Path(first["root"]), "witness/" + left["day"]["request"] + "/windows.json")
    root = Path(second["root"])
    manifest = read(root, "source/manifest.json")
    origins = read(root, "source/context/" + right["context"] + "/observation/origins.json")
    check(
        s.dg(proof) == left["day"]["windows"]
        and s.dg(manifest) == right["manifest"]
        and s.dg(origins) == right["sources"],
        "ORIGINAL_PINS",
    )
    binding = manifest["study"]
    [window] = binding["days"].values()
    check(
        window["native"] == native == right["day"]["native"]
        and ctx._at(window["start"]) == second["lock_before_ns"] + s.MIN
        and ctx._at(window["end"]) + s.MIN == second["ready_after_ns"],
        "ORIGINAL_WINDOW",
    )
    grids = _grid_originals(binding, origins, guard)
    plans = {}
    for phase, base in (("A", work), ("B", h._safe(work, "stunde-null-handoff/successor"))):
        folder = h._safe(base, "candidate-shadow")
        plan = read(folder, "plan.json")
        check(
            s.dg(plan) == proof["tapes"][phase]["plan"]
            and plan["native"] == native
            and ctx._at(plan["first_close"]) == first["windows"][phase]["first_close_ns"],
            "ORIGINAL_PLAN",
        )
        plans[phase] = folder, plan

    def load(phase, close):
        folder, plan = plans[phase]
        row = read(folder, f"observations/{close}.json")
        return row, watch.windows.h.shadow._minute(plan, h._utc(ctx._iso(close)), row)

    return dict(
        native=native,
        sources=right["sources"],
        **_overlap(first, second, proof, grids, load, guard),
    )
