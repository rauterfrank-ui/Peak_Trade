"""07b. Replay two public liquidity questions for one five-role study, offline only."""

from dataclasses import asdict

from scripts.ops import scheduled_learning_economics_v1 as evidence
from scripts.ops import slot3_prelearning_v1 as prior
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.learning import stunde_null_slot3_public_v1 as public
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline
from src.ops.slot3_testnet_diagnostics_v1.sources import check_file

VERSION = "stunde_null_slot3_followup.v1"

# Order is explicit. Preserve every simultaneous reason, including a clean control.
REASONS = {
    "ZKP_PAPER_SPREAD_LIMIT": "V04",
    "ZKP_PAPER_EXECUTABLE_DEPTH_INSUFFICIENT": "V07",
    "ZKP_PAPER_SLIPPAGE_LIMIT": "V08",
    "ZKP_PAPER_ADV_PARTICIPATION_LIMIT": "V09",
}
METRICS = {
    "V04": ("spread_bps", "full_spread_bps"),
    "V05": ("depth", "contracts_each_side"),
    "V07": ("depth", "contracts_each_side"),
    "V08": ("slippage_bps", "buy_vs_paper_mark_bps"),
    "V09": ("adv_participation", "fraction_of_adv"),
}
BOUNDARY = dict(
    receiver="A",
    authority="NONE",
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
    fill_source="NO_FILL",
)


def _sample(plan, packet):
    point, market = prior._verify(plan, packet)
    quantity = market.minimum_order_quantity
    check = market.assess_quantity_v1(side="BUY", quantity=quantity)
    reasons = check["reason_codes"]
    require(set(reasons) <= REASONS.keys(), "SLOT3_UNKNOWN_REASON")
    # Price used by the paper assessor is independent of the public WS mark.
    return dict(
        packet=digest_v1(packet),
        generation=packet["subscription"]["generation"],
        checked_ns=packet["checked_ns"],
        event_ns=prior._book_ns(packet),
        ws_mark_ms=point.shadow_mark.provider_ts_ms,
        ws_mark=point.paper_input["mark_row"]["markPx"],
        paper_mark=str(market.mark),
        terms=dict(
            quantity=str(quantity),
            lot=str(market.lot_size),
            tick=str(market.native_contract.tick_size),
            contract_size=str(market.native_contract.contract_size),
            policy={k: str(v) for k, v in asdict(market.policy).items()},
        ),
        metrics=dict(check, depth=dict(bid=check["bid_contracts"], ask=check["ask_contracts"])),
        findings=[name for reason, name in REASONS.items() if reason in reasons],
    )


def _choice(sample):
    return next(iter(sample["findings"]), "V05")


def _first_target(question, sample):
    if question["question"] == "CHECK_SPREAD_LIMIT":
        require("V04" in sample["findings"], "SLOT3_SPREAD_REQUIRED")
        return "V04"
    require(
        question["question"] == "CHECK_QUANTITY_DEPTH" and "V04" not in sample["findings"],
        "SLOT3_DEPTH_REQUIRED",
    )
    # Refine the original catch-all using every reason from its exact book.
    return _choice(sample)


def _job(question, sample, round_no, parent, target):
    metric, unit = METRICS[target]
    return dict(
        schema="slot3_public_research_job.v1",
        **BOUNDARY,
        scope=question["scope"],
        prior_question=question["question"],
        round=round_no,
        parent=parent,
        target=target,
        metric=metric,
        unit=unit,
        expectation="REPEAT_SAME_LIMIT_STATE",
        side="BUY",
        reference=sample,
        comparison="PAPER_POLICY_STRICT_LIMIT_OR_TWO_SIDED_EXECUTABILITY",
        horizon="FIRST_VALID_LATER_BOOK_BEFORE_SCOPE_END",
        cost_scope="PUBLIC_LIQUIDITY_ONLY",
        rule="ORDERED_FINDINGS_OR_DEPTH_CONTROL_V1",
    )


def _comparison(target, metric, first, sample):
    require(
        first["terms"] == sample["terms"]
        and first["generation"] != sample["generation"]
        and first["checked_ns"] < sample["event_ns"]
        and first["ws_mark_ms"] < sample["ws_mark_ms"],
        "SLOT3_INCOMPARABLE_BOOK",
    )
    # A clean V05 control tests the absence of the very same depth defect as V07.
    defect = "V07" if target == "V05" else target
    available = sample["metrics"][metric] is not None
    repeats = (defect in first["findings"]) == (defect in sample["findings"])
    return ("REPEATED" if repeats else "CONTRADICTED") if available else "INCONCLUSIVE"


def _answer(job, sample, known):
    first = job["reference"]
    metric = job["metric"]
    target = job["target"]
    return dict(
        schema="slot3_public_research_return.v1",
        **BOUNDARY,
        job=digest_v1(job),
        known_ns=known,
        original=first["metrics"][metric],
        observed=sample["metrics"][metric],
        measurement=sample,
        verdict=_comparison(target, metric, first, sample),
        without_return=target,
        with_return=_choice(sample),
        choice_changed=target != _choice(sample),
    )


def _measurement_plan(job, registered):
    scope = job["scope"]
    return dict(
        scope=dict(scope, session=f"{scope['session']}-research-{job['round']}"),
        registered_ns=registered,
        job=digest_v1(job),
    )


def _input(base, run, study, plan_pin, mode, receipt_pin, cutoff_ns):
    roles = public.study_roles(
        base, run, study, plan_pin=plan_pin, mode=mode, receipt_pin=receipt_pin, cutoff_ns=cutoff_ns
    )
    shared = roles["body"]["shared"]
    for number in (3, 1, 4, 2, 5):
        _, case = public.read_role(
            roles, bundle_pin=roles["sha256"], run=run, slot=number, mode=mode
        )
        require(case == shared["body"], "SLOT3_FOREIGN_CASE")
    plan, original, path = public._paths(base, run)
    question = shared["body"]["question"]
    source = read_v1(check_file(plan))
    packet = read_v1(check_file(original))
    published = prior._stamp(path)
    require(
        shared["body"]["cutoff_ns"] <= published <= cutoff_ns
        and digest_v1(packet) == question["observation"]
        and digest_v1(source) == question["plan"],
        "SLOT3_PRIOR",
    )
    return roles, question, _sample(source, packet), published


def _steps(files, question, sample, receipt, published, cutoff):
    """Emit one proposal at most. Only persisted, verified answers can advance."""
    end = int(question["scope"]["ends"] * 1_000_000_000)
    rounds = []
    target = _first_target(question, sample)
    parent = receipt
    generations = {sample["generation"]}

    def state(status, **extra):
        return dict(status=status, rounds=rounds, **extra)

    for number, (job_path, book_path, answer_path) in enumerate(files, 1):
        expected = _job(question, sample, number, parent, target)
        if not job_path.exists():
            if cutoff >= end:
                return state("WINDOW_CLOSED")
            return state("JOB_PROPOSED", proposal=expected)
        job = read_v1(check_file(job_path))
        require(digest_v1(job) == digest_v1(expected), "SLOT3_CHANGED_JOB")
        registered = prior._stamp(job_path)
        require(published <= registered <= cutoff and registered < end, "SLOT3_JOB_TIME")
        plan = _measurement_plan(job, registered)
        row = dict(job=plan["job"], parent=parent, target=target, registered_ns=registered)
        rounds.append(row)
        if not book_path.exists():
            if cutoff >= end:
                return state("WINDOW_CLOSED")
            return state("WAITING_FOR_BOOK", measurement_plan=plan)
        known = prior._stamp(book_path)
        require(registered < known < end, "SLOT3_LATE_BOOK")
        if known >= cutoff:
            require(not answer_path.exists(), "SLOT3_EARLY_RETURN")
            return state("WAITING_FOR_KNOWLEDGE")
        packet = read_v1(check_file(book_path))
        require(packet["checked_ns"] <= known, "SLOT3_CLOCK")
        measurement = _sample(plan, packet)
        require(measurement["generation"] not in generations, "SLOT3_REUSED_GENERATION")
        generations.add(measurement["generation"])
        expected_answer = _answer(job, measurement, known)
        if not answer_path.exists():
            return state("ANSWER_PROPOSED", proposal=expected_answer)
        answer = read_v1(check_file(answer_path))
        published = prior._stamp(answer_path)
        require(
            known < published <= cutoff and digest_v1(answer) == digest_v1(expected_answer),
            "SLOT3_CHANGED_RETURN",
        )
        parent = digest_v1(answer)
        row.update(
            answer=parent,
            published_ns=published,
            verdict=answer["verdict"],
            next_target=answer["with_return"],
            choice_changed=answer["choice_changed"],
        )
        sample = answer["measurement"]
        target = answer["with_return"]
    return state("RESEARCH_VERIFIED", last=sample)


def advance(base, run, study, *, plan_pin, mode, receipt_pin, cutoff_ns):
    """Validate existing v1 records. Never publish a job, collect a book or start a slot."""
    _offline()
    require(stamp(cutoff_ns) and cutoff_ns <= prior.time.time_ns(), "SLOT3_CUTOFF")
    store = base.parent / "scheduled-learning-v1"
    files = [
        (
            prior._path(store, run, f"job-{i}.json"),
            prior._path(base, run, f"book-{i}.json"),
            prior._path(store, run, f"answer-{i}.json"),
        )
        for i in (1, 2)
    ]
    ordered = [p for group in files for p in group]
    forbidden = [
        prior._path(root, run, name)
        for root, name in ((store, "job-3.json"), (base, "book-3.json"), (store, "answer-3.json"))
    ]
    paths = [*public._paths(base, run), *ordered, *forbidden]
    snapshot = evidence.file_snapshot(p for p in paths if p.exists())
    snapshot.update({p: None for p in paths if p not in snapshot})
    present = [snapshot[p] is not None for p in ordered]
    require(
        present == sorted(present, reverse=True)
        and not any(snapshot[p] is not None for p in forbidden),
        "SLOT3_CHAIN",
    )
    roles, question, initial, published = _input(
        base, run, study, plan_pin, mode, receipt_pin, cutoff_ns
    )
    result = _steps(files, question, initial, receipt_pin, published, cutoff_ns)
    # Recheck the independent receiver opt-in and assignment after both file reads.
    third, _ = public._mandate(base, run)
    require(
        third
        and third["requested"] == list(public.journal.ALL_SLOTS)
        and prior._scope(base, run) == question["scope"],
        "SLOT3_ASSIGNMENT_CHANGED",
    )
    evidence.check_snapshot(snapshot, "SLOT3_CHANGED")
    prior._active(base)
    return sealed(
        dict(
            schema=VERSION,
            **BOUNDARY,
            mode=mode,
            roles=roles,
            initial=initial,
            frozen_ns=read(study, plan_pin)["frozen_ns"],
            **result,
        )
    )


def _verified(report, anchor):
    body = read(report, anchor)
    require(
        body["schema"] == VERSION
        and body["mode"] in ("TEST", "LEARNING")
        and all(body[k] == v for k, v in BOUNDARY.items()),
        "SLOT3_REPORT",
    )
    return body


def read_result(base, run, study, *, slot, result_pin, plan_pin, mode, receipt_pin, cutoff_ns):
    """Reconstruct the shared return before letting a single role read it."""
    result = advance(
        base, run, study, plan_pin=plan_pin, mode=mode, receipt_pin=receipt_pin, cutoff_ns=cutoff_ns
    )
    body = _verified(result, result_pin)
    require(body["status"] == "RESEARCH_VERIFIED", "SLOT3_INCOMPLETE")
    roles = body["roles"]
    role, _ = public.read_role(roles, bundle_pin=roles["sha256"], slot=slot, mode=mode, run=run)
    return sealed(
        dict(
            schema=VERSION,
            **BOUNDARY,
            consumer=role,
            study=result_pin,
            rounds=body["rounds"],
            measurement=body["last"],
        )
    )


def continuation_pin(previous, *, previous_pin, comparison_pin):
    """Predeclare a later, separately mandated comparison using the second return."""
    _offline()
    old = _verified(previous, previous_pin)
    require(
        pin(comparison_pin) and old["status"] == "RESEARCH_VERIFIED" and len(old["rounds"]) == 2,
        "SLOT3_INCOMPLETE",
    )
    return digest_v1(
        dict(
            rule="SLOT3_LATER_COMPARISON_V1",
            previous=previous_pin,
            answer=old["rounds"][1]["answer"],
            comparison=comparison_pin,
        )
    )


def compare_later(previous, current, *, previous_pin, current_pin, comparison_pin):
    """Read the frozen prior finding against a new study. Not a third job or a fill."""
    _offline()
    expected = continuation_pin(previous, previous_pin=previous_pin, comparison_pin=comparison_pin)
    old = _verified(previous, previous_pin)
    new = _verified(current, current_pin)
    a, b = [x["roles"]["body"]["shared"]["body"] for x in (old, new)]
    before, after = a["question"]["scope"], b["question"]["scope"]
    require(
        b["comparison"] == expected
        and old["mode"] == new["mode"]
        and before["run"] != after["run"]
        and before["session"] != after["session"]
        and all(
            before[k] == after[k]
            for k in ("native", "instrument", "revision", "policy_sha256", "rule")
        )
        and new["initial"]["generation"]
        not in {old["initial"]["generation"], old["last"]["generation"]}
        and old["rounds"][1]["published_ns"] < new["frozen_ns"]
        and new["frozen_ns"] < new["initial"]["event_ns"],
        "SLOT3_NEW_MANDATE",
    )
    first = old["last"]
    target = _choice(first)
    require(target == old["rounds"][1]["next_target"], "SLOT3_RETURN_ROUTE")
    metric, unit = METRICS[target]
    verdict = _comparison(target, metric, first, new["initial"])
    return sealed(
        dict(
            schema=VERSION,
            **BOUNDARY,
            previous=previous_pin,
            current=current_pin,
            source_answer=old["rounds"][1]["answer"],
            target=target,
            metric=metric,
            unit=unit,
            verdict=verdict,
            original=first["metrics"][metric],
            observed=new["initial"]["metrics"][metric],
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("questions", "answers", "continuation", "tests", "n1")
    require(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "07b" else None)
        for k, v in start.routes(raw).items()
    }
