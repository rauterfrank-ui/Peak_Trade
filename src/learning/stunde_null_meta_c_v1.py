"""10c. Verify one-feature feedback, the next reader and outstanding forward plans."""

from decimal import Decimal as D

from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_meta_loops_v1 as owner
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.learning import stunde_null_meta_a_v1 as prior
from src.learning import stunde_null_v1 as start

dg = feedback.digest
VERSION = "stunde_null_meta_c.v1"
ARMS = ("scope", "spread")
LIMITS = dict(
    authority="NONE",
    action="HOLD",
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
    independent_quality_proven=False,
)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_META_C_" + reason)


def _feature(arm):
    (name,) = feedback.model.signal.ARMS[arm]
    return name


def _without(row, arm, candidate):
    frozen = row["frozen"]
    return feedback.feature_return(
        candidate, frozen["body"]["entry"], _feature(arm), arm, frozen, row, None
    )


def _meaning(item):
    """Only transport and lineage may differ in the fixed Step 21 recheck."""
    r = item["request"]["body"]
    f = item["finding"]
    return dg(
        dict(
            request={k: r[k] for k in ("scope", "at", "decision", "freeze")},
            status=item["status"],
            finding=f
            and {k: v for k, v in f["body"].items() if k not in ("plan", "request", "consumer")},
        )
    )


def replay(session, prediction, measure, gap, *, trusted):
    """Rebuild the original Paper scores, then suppress just the prior read."""
    prior.original._offline()
    _check(
        dg([session, prediction, measure, gap]) == trusted
        and all(v["session"] == session["session"] for v in (prediction, measure, gap))
        and gap["timing"]["primary_seconds"] == 60,
        "SOURCE",
    )
    prior.quote_series(session, trusted=prior.dg(session))
    rebuilt = feedback.replay(prediction, measure, gap)
    forecasts = {
        r["frozen"]["body"]["entry"]["decision"]: r for r in prediction["horizons"]["60"]["rows"]
    }
    _check(forecasts.keys() == rebuilt.keys(), "FORECAST")
    findings = {}
    ledger = {}
    rows = []
    for packet in session["cases"]:
        case = read(packet, packet["sha256"])
        key = case["decision"]
        native = rebuilt.pop(key, None)
        if native is None:
            _check(case["A"] is None and not case["C"], "VETO")
            continue
        _check(
            dg(native) == dg(dict(A=case["A"], C=case["C"])) and set(case["C"]) == set(ARMS),
            "NATIVE",
        )
        row = forecasts[key]
        for arm in ARMS:
            item = case["C"][arm]
            request = item["request"]["body"]
            scope = request["scope"]
            control = _without(row, arm, gap["claim"]["candidate"])
            _check(
                scope["instrument"] == prediction["instrument"]
                and scope["currency"] == prediction["currency"]
                and scope["session"] == session["session"]
                and scope["feature"] == _feature(arm)
                and request["freeze"] == row["frozen"]["sha256"]
                and _meaning(item) == _meaning(control),
                "CONTRAST",
            )
            result = owner.study.feature(item, key, findings)
            source = result["read"]
            finding = item["finding"]
            if source:
                old = ledger[source]
                _check(
                    old["arm"] == arm
                    and old["decision"] != key
                    and old["plan"] == request["previous_plan"],
                    "PARENT",
                )
                old["readers"] += 1
                status = "ALREADY_MEASURED" if old["settled_by"] else "WAIT_FOR_PAIR"
                if finding and old["settled_by"] is None:
                    old["settled_by"] = finding["sha256"]
                    status = "MEASURED"
            else:
                status = "NO_PRIOR"
            if finding:
                f = finding["body"]
                ledger[finding["sha256"]] = dict(
                    arm=arm, decision=key, plan=f["plan"], readers=0, settled_by=None
                )
            rows.append(
                dict(
                    arm=arm,
                    decision=key,
                    learning=case["original"],
                    feature=scope["feature"],
                    freeze=request["freeze"],
                    at=request["at"],
                    prior_plan=request["previous_plan"],
                    without=control["request"]["sha256"],
                    without_plan=control["finding"] and control["finding"]["body"]["plan"],
                    meaning=_meaning(item),
                    meaning_without=_meaning(control),
                    settlement=status,
                    **result,
                )
            )
    _check(not rebuilt and dg([session, prediction, measure, gap]) == trusted, "UNCLAIMED")
    return sealed(dict(schema=VERSION, **LIMITS, source=trusted, rows=rows, ledger=ledger))


def retests(entries, bundle, lock, *, bundle_pin, run, lock_pin):
    """Z03 uses its own original forward scores, never the Paper proxy label."""
    entries = tuple(entries)
    check = prior.evaluate(entries, bundle, lock, bundle_pin=bundle_pin, run=run, lock_pin=lock_pin)
    body = check["body"]
    series = prior.original.development(entries)
    _check(series["sha256"] == body["original_series"], "CHANGED")
    plans = [
        prior.original._read_plan(work, row["next_plan"])
        for (_, work, _, _), row in zip(entries, series["body"]["rows"], strict=True)
    ]
    opened = {}
    settled = set()
    for i, plan in enumerate(plans):
        sample = plan["sample"]
        _check(sample["scope"] == body["scope"] and plan["action"] == "HOLD", "SCOPE")
        records = plan["representation"]["evaluation"]
        _check(records == prior.original.follow._evaluate_pending(plans[:i], sample), "EVALUATION")
        for r in records:
            key = r["plan_identity"]
            parent = opened.get(key)
            _check(
                parent
                and key not in settled
                and r["source_forward"] == prior.dg(parent)
                and r["observed_learning_digest"] == sample["learning_digest"]
                and prior._ns(parent["frozen_at"]) < prior._ns(sample["decision_at"]),
                "PARENT",
            )
            if r["status"] == "MEASURED":
                _check(r["pooled_minus_context"] == r["pooled_brier"] - r["context_brier"], "LOSS")
                settled.add(key)
        new = plan["representation"]["plan"]
        if new:
            key = new["plan_identity"]
            _check(
                key not in opened and key == plan["next_hypothesis"]["plan_identity"], "DUPLICATE"
            )
            opened[key] = plan
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            source=check["sha256"],
            session=body["session"],
            scope=body["scope"],
            reader=body["next_plan"],
            evaluations=records,
            outstanding=sorted(set(opened) - settled),
        )
    )


def _omit(plan, evidence, agenda):
    """Remove only one signal at a time. Preserve gaps, cohort, clocks and tie order."""
    study = owner.study
    history = study._representation_history(
        plan, evidence, trusted_plan=plan["sha256"], trusted_evidence=evidence["sha256"]
    )
    _check(history["sha256"] == agenda["body"]["history"], "HISTORY")
    h = history["body"]
    controls = {}
    for name in (*ARMS, "all"):
        excluded = {
            d["id"]
            for d in plan["body"]["candidates"]
            if name == "all" or d["feature"] == _feature(name)
        }
        kept = [r for r in h["signals"] if r["candidate"] not in excluded]
        control = sealed(dict(h, signals=kept))
        result = study.agenda(
            plan, control, trusted_plan=plan["sha256"], trusted_history=control["sha256"]
        )
        controls[name] = [d["candidate"] for d in result["body"]["decisions"] if d["selected"]]
    _check(
        controls["all"] == [d["candidate"] for d in agenda["body"]["decisions"] if d["control"]],
        "CONTROL",
    )
    return controls


def question(bundle, run, scope, plan, study, *, bundle_pin, plan_pin, study_pin):
    """Isolate a single development pair per feature at the existing C budget reader."""
    prior.original._offline()
    p = read(plan, plan_pin)
    data = read(study, study_pin)
    roles = prior._roles(bundle, bundle_pin, run, scope, p["frozen_ns"])
    (role,) = [r for r in roles if r["slot"] == scope["slot"]]
    _check(
        role["surface"] == "PAPER_EXCHANGE"
        and p["bundle"] == bundle_pin
        and p["role"] == role
        and p["lane"] == "C"
        and all(
            p.get(k, False) is False
            for k in ("registration_allowed", "training_allowed", "productive_apply_authorized")
        )
        and p.get("authority", "NONE") == "NONE"
        and p["budget"] in (0, 1)
        and data["registration_allowed"] is False
        and data["plan"] == plan_pin
        and data["authority"] == "NONE"
        and data["role"] == "DEVELOPMENT"
        and data["cutoff_ns"] <= start.time_ns()
        and pin(p["candidate"])
        and data["training_allowed"] is data["productive_apply_authorized"] is False,
        "STUDY",
    )
    cases, sources, targets = data["cases"], data["sources"], data["targets"]
    _check(cases and len({c["decision"] for c in cases}) == len(cases), "CASES")
    for case, source, target in zip(cases, sources, targets, strict=True):
        packet = case["packet"]
        _check(
            case["status"] == source["cohort"] == "COMMON_EXIT"
            and source["role"] == "EXIT"
            and packet["currency"] == cases[-1]["packet"]["currency"]
            and packet["instrument"] == scope["native"]
            and packet["session"] == role["session"]
            and case["decision"] == source["decision"] == packet["decision"]
            and all(
                packet[k] == source[k] for k in ("observed", "episode", "old", "target", "mark")
            )
            and case["fill_cutoff"] == source["stamp"]
            and packet["book_time"] == source["book"]
            and packet["funding_deadline"] == source["deadline"]
            and packet["book"] == source["book_sha256"]
            and packet["trigger_cm"] == source["counter"]
            and packet["trigger_distance"] == source["distance"]
            and D(str(target.get("known_at", case["fill_cutoff"]))) * 10**9 <= data["cutoff_ns"],
            "CASE",
        )
    row = feedback.model.timeline(cases, sources, targets, 60)[-1]
    entry = row["frozen"]["body"]["entry"]
    _check(
        p["frozen_ns"] < D(str(entry["observed"])) * 10**9 and entry["decision"] == p["decision"],
        "CLOCK",
    )
    pairs = [_without(row, arm, p["candidate"]) for arm in ARMS]
    _check(
        p["candidates"]
        == [
            dict(
                id=dg([p["candidate"], _feature(a)]),
                feature=_feature(a),
                question="DOUBLE_PLAY_SINGLE_FEATURE_" + a.upper(),
            )
            for a in ARMS
        ],
        "FEATURE",
    )
    evidence = sealed(
        dict(
            lane="C",
            role="DEVELOPMENT",
            plan=plan_pin,
            pairs=pairs,
            ack22=data["ack22"],
            feedback21=data["feedback21"],
            cutoff_ns=data["cutoff_ns"],
            gaps=[],
        )
    )
    agenda = owner.question(
        plan, evidence, trusted_plan=plan_pin, trusted_evidence=evidence["sha256"]
    )
    answer = agenda["body"]
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            source=study_pin,
            role=role,
            agenda=agenda,
            freeze=row["frozen"]["sha256"],
            pairs=pairs,
            selected={
                kind: [d["candidate"] for d in answer["decisions"] if d[kind]]
                for kind in ("control", "selected")
            },
            without=_omit(plan, evidence, agenda),
            benefit=None,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("readers", "roles", "questions", "quality", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "10c" else None)
        for k, v in start.routes(raw).items()
    }
