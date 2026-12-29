"""10a. Freeze both estimates before the next decision. Read-only development evidence."""

from decimal import Decimal

from src.experiments import double_play_feedback_v1 as feedback
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as dg
from src.learning import stunde_null_attribution_v1 as original
from src.learning import stunde_null_slot3_public_v1 as public
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_meta_a.v1"
LIMITS = dict(
    authority="NONE",
    action="HOLD",
    training_allowed=False,
    productive_apply_authorized=False,
    independent_quality_proven=False,
)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_META_A_" + reason)


def _ns(value):
    return original._utc(value).value


def _roles(bundle, trusted, run, scope, at):
    data = read(bundle, trusted)
    shared = read(data["shared"], data["shared"]["sha256"])
    roles = []
    for slot in public._ROLES:
        role, _ = public.read_role(
            bundle, bundle_pin=trusted, run=run, slot=slot, mode=data["mode"]
        )
        roles.append(role)
    question = shared["question"]
    source = question["scope"]
    _check(
        len(data["views"]) == len({r["session"] for r in roles}) == 5
        and len({r["case"] for r in roles}) == 1
        and data["training_allowed"] is data["productive_apply_authorized"] is False
        and all(pin(shared[k]) for k in ("receipt", "plan", "comparison"))
        and stamp(shared["known_ns"])
        and stamp(shared["cutoff_ns"])
        and shared["known_ns"] < shared["cutoff_ns"] <= at
        and question["schema"] == "slot3_prior_question.v1"
        and question["receiver"] == "A"
        and question["authority"] == "NONE"
        and question["training_allowed"]
        is question["registration_allowed"]
        is question["productive_apply_authorized"]
        is False
        and question["observed_surface"] == "PUBLIC_BOOK"
        and question["fill_source"] == "NO_FILL"
        and pin(question["observation"])
        and pin(question["plan"])
        and source["authority"] == "NONE"
        and source["lane"] == "LANE_3"
        and source["session"] == f"slot3-public-scheduled-{run.id}"
        and source["native"] == scope["native"]
        and source["instrument"] == scope["instrument"]
        and scope["git_sha"] == run.sha
        and scope["slot"] in (1, 4, 2, 5)
        and public._ROLES[scope["slot"]][0] == scope["surface"],
        "ROLES",
    )
    return roles


def _lock(prefix, bundle, bundle_pin, run, at):
    _check(len(prefix) >= 2, "PREFIX")
    rows = original._development_rows(prefix)
    parent, last = rows[-2:]
    scope = last["scope"]
    roles = _roles(bundle, bundle_pin, run, scope, at if at is not None else start.time_ns())
    session = run.session(scope["slot"])
    _check(
        all(r["scope"] == scope and r["session"] != session for r in rows)
        and last["previous"] == parent["next_plan"]
        and last["model_before"] == parent["model_after"]
        and last["n_before"] == parent["n_after"],
        "PARENT",
    )
    plans = [
        original._read_plan(e[1], row["next_plan"]) for e, row in zip(prefix, rows, strict=True)
    ]
    samples = [p["sample"] for p in plans]
    context = samples[-1]["context"]
    without = original.follow._fit(samples[:-1])
    restored = original.follow._fit(samples)
    _check(
        dg(without) == last["model_before"]
        and dg(restored) == last["model_after"]
        and last["context"] == dg(context)
        and all(_ns(p["sample"]["decision_at"]) < _ns(p["sample"]["known_at"]) for p in plans),
        "FIT",
    )
    before = original._forecast(plans[-2], context)
    after = original._forecast(plans[-1], context)
    _check(before == last["probability"], "ORIGINAL")
    status = "FROZEN"
    if not last["included"]:
        status = "NO_CONTRIBUTION"
    elif before is None or after is None:
        status = "NO_PAIRED_FORECAST"
    if at is None:
        at = start.time_ns()
    _check(
        stamp(at)
        and _ns(last["frozen_at"]) <= at
        and read(bundle, bundle_pin)["shared"]["body"]["cutoff_ns"] <= at,
        "CLOCK",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            roles=roles,
            bundle=bundle_pin,
            session=session,
            issued_ns=at,
            scope=scope,
            context=last["context"],
            prefix=dg(rows),
            count=len(rows),
            contribution=last["learning_digest"],
            experiment=last["experiment"],
            previous_loss=last["measurement"] and last["measurement"]["brier"],
            without=dict(
                plan=parent["next_plan"], model=dg(without), n=without["n"], probability=before
            ),
            restored=dict(
                plan=last["next_plan"], model=dg(restored), n=restored["n"], probability=after
            ),
            status=status,
        )
    )


def freeze(entries, bundle, *, bundle_pin, run):
    """Supply only verified history. Retain the returned pin independently before decision."""
    original._offline()
    return _lock(tuple(entries), bundle, bundle_pin, run, None)


def evaluate(entries, bundle, lock, *, bundle_pin, run, lock_pin):
    """Reopen the original rows. Never assign an unrelated context to the frozen pair."""
    original._offline()
    now = start.time_ns()
    body = read(lock, lock_pin)
    entries = tuple(entries)
    _check(len(entries) == body["count"] + 1 and body["issued_ns"] <= now, "COUNT")
    expected = _lock(entries[:-1], bundle, bundle_pin, run, body["issued_ns"])
    _check(expected["sha256"] == lock_pin, "LOCK")
    case, work, qpin, _ = entries[-1]
    question = original.read_v1(original._file(case, "pending.json"))
    _check(
        dg(question) == qpin
        and question["scope"] == body["scope"]
        and question["session"] == body["session"]
        and question["previous"] == body["restored"]["plan"]
        and body["issued_ns"] < _ns(question["decision_at"]) <= now,
        "QUESTION",
    )
    # No label or refit from the later case enters the two frozen arms.
    plan = original.read_v1(original._file(work, "core/forward.json"))
    _check(_ns(plan["frozen_at"]) <= now, "IMMATURE")
    result = original.development(entries)
    rows = result["body"]["rows"]
    row = rows[-1]
    _check(
        dg(rows[:-1]) == body["prefix"]
        and row["next_plan"] == dg(plan)
        and row["previous"] == body["restored"]["plan"]
        and row["without_plan"] == body["without"]["plan"]
        and row["model_before"] == body["restored"]["model"]
        and _ns(row["decision_at"]) < _ns(row["known_at"]) <= now,
        "REPLAY",
    )
    status = body["status"]
    pair = None
    if status == "FROZEN":
        if row["context"] != body["context"]:
            status = "OTHER_CONTEXT"
        elif row["value"] is None:
            status = "NO_TARGET"
        else:
            _check(row["value"] in (0, 1), "LABEL")
            losses = {}
            for arm, key in (("without", "without_measurement"), ("restored", "measurement")):
                estimate = body[arm]
                observed = row[key]
                probability = estimate["probability"]
                _check(
                    observed is not None
                    and observed["source_plan"] == estimate["plan"]
                    and observed["population_n"] == estimate["n"]
                    and observed["observed"] == row["value"]
                    and observed["probability"] == probability
                    and 0 <= probability <= 1
                    and observed["brier"] == (probability - row["value"]) ** 2,
                    "SCORE",
                )
                losses[arm] = observed["brier"]
            change = losses["without"] - losses["restored"]
            _check(row["brier_improvement"] == change, "REDUCTION")
            pair = dict(
                observed=row["value"],
                brier=losses,
                reduction=change,
                probability_delta=body["restored"]["probability"] - body["without"]["probability"],
            )
            status = "MEASURED"
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            lock=lock_pin,
            status=status,
            scope=body["scope"],
            session=row["session"],
            question=qpin,
            learning=row["learning_digest"],
            decision=row["decision"],
            decision_at=row["decision_at"],
            known_at=row["known_at"],
            original_series=result["sha256"],
            pair=pair,
            context=row["context"],
            next_plan=row["next_plan"],
            next_model=row["model_after"],
            next_n=row["n_after"],
        )
    )


def _estimate(choice, samples, nominal):
    state = feedback.state(samples)
    _check(choice["n"] == state["n"] and pin(choice["freeze"]), "QUOTE_FIT")
    if not samples:
        _check(choice["estimate"] is None and choice["action"] is None, "QUOTE_EMPTY")
    else:
        _check(
            Decimal(choice["estimate"]) == Decimal(state["mean_fraction"]) * nominal
            and choice["action"] == ("TURN" if Decimal(choice["estimate"]) > 0 else "CLOSE"),
            "QUOTE_ESTIMATE",
        )


def quote_series(session, *, trusted):
    """Review archived turn-minus-exit feedback in its native quote currency only."""
    original._offline()
    _check(dg(session) == trusted and session["cases"], "SESSION")
    prior = {}
    seen = set()
    sources = set()
    results = []
    group = None
    for case in session["cases"]:
        body = read(case, case["sha256"])
        key = body["decision"]
        _check(
            key and key not in seen and pin(body["original"]) and body["original"] not in sources,
            "DECISION",
        )
        seen.add(key)
        sources.add(body["original"])
        a = body["A"]
        row = dict(
            source=case["sha256"],
            learning=body["original"],
            decision=key,
            status=body["status"],
            pair=None,
        )
        results.append(row)
        if a is None:
            _check(body["status"] in ("EXIT_VETO", "PRIOR_VETO_REQUIRES_NEW_PATH"), "NO_PATH")
            continue
        request = body["C"]["scope"]["request"]
        req = read(request, request["sha256"])
        scope = req["scope"]
        current = {k: scope[k] for k in ("session", "instrument", "currency", "seconds")}
        if group is None:
            group = current
        _check(
            current == group
            and group["session"] == session["session"]
            and group["instrument"]
            and group["currency"]
            and type(group["seconds"]) is int
            and group["seconds"] > 0
            and req["decision"] == key
            and req["at"] == a["observed"]
            and req["freeze"] == a["read"]["freeze"]
            and scope["side"] == a["side"]
            and a["side"] in ("LONG", "SHORT"),
            "QUOTE_SCOPE",
        )
        history = prior.setdefault(a["side"], [])
        training = [x for x in history if x["known"] < a["observed"]]
        previous = a["previous"]
        nominal = Decimal(a["nominal"])
        _check(
            nominal.is_finite()
            and nominal > 0
            and feedback.state(training) == a["before"]
            and (previous is not None) == bool(training),
            "QUOTE_PREFIX",
        )
        _estimate(a["read"], training, nominal)
        net = Decimal(a["measured_net"]) if a["measured_net"] is not None else None
        _check(
            (net is None) == (a["known"] is None)
            and body["status"]
            in (
                "NO_FORECAST",
                "ISOLATED_WINDOW_ONLY",
                "LATE",
                "END",
                "DEPTH",
                "FUNDING_UNRESOLVED",
                "BLOCKED",
            )
            and (net is None or body["status"] in ("NO_FORECAST", "ISOLATED_WINDOW_ONLY"))
            and (body["status"] == "NO_FORECAST") == (a["read"]["estimate"] is None),
            "QUOTE_TIME",
        )
        if previous is not None:
            old = previous["without_last"]
            _estimate(old, training[:-1], nominal)
            compare = feedback.compare(old, a["read"], net)
            _check(
                previous == dict(parent=training[-1]["decision"], without_last=old, **compare)
                and training[-1]["after"] == a["before"],
                "QUOTE_PARENT",
            )
            if compare["paired"] and net is not None:
                row["pair"] = dict(
                    parent=previous["parent"],
                    observed=a["observed"],
                    known=a["known"],
                    side=a["side"],
                    without=old["estimate"],
                    restored=a["read"]["estimate"],
                    target=str(net),
                    absolute_error_reduction=compare["error_reduction"],
                    choice_changed=compare["choice_changed"],
                )
        if net is not None:
            _check(
                net.is_finite()
                and 0
                < a["observed"]
                < a["observed"] + group["seconds"]
                <= a["known"]
                <= start.time_ns() / 1e9
                and all(x["known"] < a["known"] for x in history)
                and a["at_settlement"] == feedback.state(history),
                "QUOTE_SETTLEMENT",
            )
            history.append(
                dict(decision=key, known=a["known"], after=a["after"], net_fraction=net / nominal)
            )
            _check(a["after"] == feedback.state(history), "QUOTE_STATE")
        else:
            _check(a["after"] is None, "QUOTE_UNOBSERVED")
    _check(dg(session) == trusted, "SESSION_CHANGED")
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            source=trusted,
            scope=group,
            target="TURN_MINUS_EXIT",
            rows=results,
        )
    )


def replication(record, *, trusted):
    """Z04 is a separate verified Meta question, never generated by a probability change."""
    from src.experiments import canonical_meta_learning_v1 as meta
    from src.experiments.double_play_offline_cycle_v1 import plain

    original._offline()
    data = plain(record)
    _check(dg(data) == trusted and _ns(data["created_at"]) <= start.time_ns(), "META")
    meta.validate_canonical_meta_learning_v1(data)
    questions = [q for q in data["questions"] if "offline_pair_receipt" in q]
    _check(len(questions) == 1, "REPLICATION")
    question = questions[0]
    proposals = question["research_proposals"]
    _check(
        question["causal_claim"] is False
        and len(proposals) <= 1
        and all(p["authority"] == "RESEARCH_ONLY" for p in proposals),
        "PROPOSAL",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            source=trusted,
            receipt=question["offline_pair_receipt"]["id"],
            question=question["question_id"],
            proposals=proposals,
            new_sample=False,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("forward", "roles", "quote", "replication", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "10a" else None)
        for k, v in start.routes(raw).items()
    }
