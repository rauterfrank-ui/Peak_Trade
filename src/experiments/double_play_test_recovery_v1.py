"""I14. Disposable Paper rehearsal. No operational reference or safety writer."""

from contextlib import closing, contextmanager
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from src.experiments import double_play_independent_study_v1 as study
from src.experiments import double_play_robustness_review_v1 as safety
from src.experiments import double_play_synchronized_portfolio_v1 as portfolio
from src.experiments import double_play_test_reference_v1 as ref
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp

VERSION = "double_play_test_recovery.i14.v1"
LIMITS = dict(
    training_allowed=False,
    order_effect="NONE",
    automatic_follow_up=False,
    independent_improvement=None,
)


def require(ok, reason):
    if not ok:
        raise ValueError("I14_" + reason)


def versions():
    return (
        study.implementation()
        | {
            m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (ref, ref.lock, ref.cycle, safety, portfolio, study)
        }
        | {"reader": sha256(Path(__file__).read_bytes()).hexdigest(), "engine": ref.lock.engine()}
    )


def _portfolio(packet, anchor, check, compatibility):
    body = read(packet, anchor)
    require(
        body["schema"] == portfolio.VERSION
        and body["status"] == "DIAGNOSTIC_ONLY"
        and all(body[k] is v for k, v in portfolio.LIMITS.items() if not isinstance(v, str))
        and body["authority"] == "NONE"
        and check["evidence"] == anchor
        and stamp(body["known"])
        and body["known"] * 10**9 <= check["known_ns"],
        "PORTFOLIO",
    )
    measured = read(body["measured"], body["measured"]["sha256"])
    require(
        measured["status"] == "DIAGNOSTIC_ONLY"
        and not measured["edge_parameters"]
        and len(body["portfolio"]) == measured["attempts"] >= 2
        and set(body["portfolio"]) == set(measured["results"]) == set(body["ledgers"]),
        "COVERAGE",
    )
    for name, value in body["portfolio"].items():
        result = measured["results"][name]
        ledger = body["ledgers"][name]
        paired = read(result["paired"], result["paired"]["sha256"])
        record = value["record"]
        portfolio.learning.validate_canonical_portfolio_learning_v1(record)
        require(
            not record["gate_failures"]
            and not record["applied_allocation"]
            and record["overall_disposition"] == portfolio.learning.DISPOSITION_ELIGIBLE
            and result["feasible"] is True
            and paired["ledger"] == digest(ledger)
            and all(
                f["currency"] == compatibility["currency"]
                and compatibility["instrument"] + "/BUY" in f["depth"]
                for f in ledger["frames"]
            )
            and all(
                digest(value["experiments"][v["ref"]]) == v["digest"]
                and value["experiments"][v["ref"]]["ledger"] == paired["ledger"]
                for v in record["evidence_refs"]
            ),
            "PORTFOLIO",
        )


def _registered_orders(b, orders, now):
    """Read both I07 originals via the I12 freeze pins, never via caller-selected replacements."""
    require(set(orders) == set(b["orders"]) == {"4", "5"}, "ORDERS")
    requests = {}
    for slot, development in (("4", "1"), ("5", "2")):
        packet = orders[slot]
        anchor = b["orders"][slot]
        source = read(packet, anchor)["source"]
        require(digest(source) == b["source"], "REGISTERED_SOURCE")
        row = study.registration._load(lambda: source, packet, anchor, b["frozen_ns"])
        r = row["request"]
        require(
            r["slot"] == int(slot)
            and r["question"] == study.registration.REOPEN
            and r["contract"] == b["spec"]["contract"]
            and r["development"] == b["completed"][development]["result"]
            and r["windows"]["development"] == b["spec"]["windows"][development]
            and r["windows"]["independent"] == b["independent"][slot]
            and {k: v["experiment"] for k, v in row["arms"].items()} == b["experiments"][slot]
            and b["completed"]["2"]["accepted_ns"]
            < row["issued_ns"]
            <= b["frozen_ns"]
            < r["windows"]["independent"]["start_ns"]
            and b["completed"][slot]["accepted_ns"] <= now,
            "REGISTERED_STUDY",
        )
        requests[slot] = r
    a, z = requests["4"], requests["5"]
    require(
        all(
            a[k] == z[k] for k in ("trial", "criteria", "embargo_ns", "embargo_basis", "expires_ns")
        )
        and all(a["windows"][k] == z["windows"][k] for k in ("train", "validation")),
        "JOINT_PROTOCOL",
    )
    # Each I07 order checks its own predecessors. Also exclude old data on the other side.
    for slot, other in (("4", "5"), ("5", "4")):
        study.registration._disjoint(requests[slot], orders[other]["body"]["excluded"])
    return z


def _execution_coverage(observations):
    """Common open exits only. Continued baseline trading after a close is not another pair."""
    paths = observations["step20"]["paths"]
    trace = observations["step21"]
    reached = filled = 0
    first = None
    for base, new, call in zip(
        paths["baseline"]["events"], paths["candidate"]["events"], trace["calls"], strict=True
    ):
        require(
            base["event"] == new["event"] == call["event"]
            and base["decision"] == new["decision"] == call["decision"],
            "EVENT",
        )
        if base["action"] != "TURN" or new["action"] == "PAUSED":
            continue
        if base["before"] != new["before"]:
            continue
        reached += 1
        if base["status"] != "FILLED" or new["status"] != "FILLED":
            continue
        require(
            base["read_net_quote"] is None
            and new["read_net_quote"] == call["value"]
            and new["action"] == ("TURN" if study.shadow.number(call["value"]) > 0 else "CLOSE")
            and all(
                pin(arm["accounting"]) and arm["after"]["fills"] == arm["before"]["fills"] + 1
                for arm in (base, new)
            ),
            "EXECUTION",
        )
        filled += 1
        if new["action"] == "CLOSE":
            require(
                new["fill"]["reduce_only"] is True
                and study.shadow.number(new["after"]["position"]) == 0
                and study.shadow.number(base["after"]["position"])
                * study.shadow.number(base["before"]["position"])
                < 0,
                "CLOSE",
            )
            first = new["decision"]
    return (
        reached,
        filled,
        first is not None
        and first == trace["first_choice_difference"] == trace["first_execution_difference"],
    )


def _registered_review(x, b, now):
    """The unit of inference here is one independent Paper account difference."""
    if not x.get("registrations"):
        return "MISSING_REGISTRATION"
    r = _registered_orders(b, x["registrations"], now)
    criteria = r["criteria"]
    values = {k: v["value"] for k, v in criteria.items()}
    plan, receipt = x["plan"], x["receipt"]
    require(
        plan.get("registration")
        == digest(dict(orders=b["orders"], model=b["spec"]["model"], criteria=criteria))
        and b["frozen_ns"] < plan["issued"] < plan["start"]
        and b["independent"]["5"]["start_ns"] <= plan["start"] < b["independent"]["5"]["end_ns"],
        "PLAN_BINDING",
    )
    if now >= values["independent_expiry"]:
        return "EXPIRED_REGISTRATION"
    for domain, key in (
        ("costs", "cost_stress"),
        ("risk", "risk_acceptance"),
        ("multiple_testing", "multiplicity_correction"),
    ):
        require(x["checks"][domain]["body"].get("criterion") == values[key], "REVIEW_METHOD")
    for field, key in (
        ("uncertainty", "uncertainty_method"),
        ("boundary", "decision_boundary"),
        ("stopping", "independent_stopping_rule"),
    ):
        review = receipt.get(field)
        require(
            isinstance(review, dict)
            and review.get("method") == values[key]
            and pin(review.get("evidence")),
            "VERDICT_METHOD",
        )
        if review.get("status") != "PASS":
            return "UNCONFIRMED_METHOD"
    number = study.shadow.number
    observed = x["independent"]["body"]["observations"]
    if number(observed["step18"]["observed"]) < number(values["minimum_net_improvement"]):
        return "BELOW_REGISTERED_NET"
    if values["independent_sessions"] > 1:
        return "INSUFFICIENT_SESSIONS"
    effective = number(receipt["uncertainty"]["effective_sample_size"])
    require(0 < effective <= 1, "SAMPLE")
    if effective < number(values["effective_sample_size"]):
        return "INSUFFICIENT_SAMPLE"
    reached, filled, changed = _execution_coverage(observed)
    if not changed:
        return "UNCONFIRMED_EXECUTION"
    if Fraction(filled, reached) < Fraction(number(values["minimum_coverage"])):
        return "INSUFFICIENT_COVERAGE"
    return None


def assess(bundle, *, trusted, now):
    """Rebuild the proposal from Step 27, independent returns and the actual portfolio reader."""
    require(stamp(now) and now <= ref.lock.time_ns() and digest(bundle) == trusted, "SOURCE")
    x = json.loads(encode(bundle))
    args = {k: x[k] for k in ("development", "independent", "plan", "receipt", "pair", "checks")}
    anchors = x["anchors"]
    proposal = ref.propose(**args, anchors=anchors, now=now)
    p = proposal["body"]
    if p["action"] != "PROPOSE":
        return proposal
    pins = x["pins"]
    b = read(x["study"], pins["study"])
    report = study.review(
        x["study"], x["returns"], trusted_state=pins["study"], anchors=pins["returns"]
    )
    require(
        b["next"] == "REVIEW"
        and report["body"]["status"] == "REQUIRES_INDEPENDENT_ADJUDICATION"
        and b["spec"]["pair"] == args["pair"]["body"]
        and b["completed"]["5"]["accepted_ns"] <= args["receipt"]["known"]
        and set(b["completed"]) == {"1", "2", "4", "5"},
        "STUDY",
    )
    for slot, key in (("2", "development"), ("5", "independent")):
        r = args[key]["body"]
        c = b["completed"][slot]
        window = (b["spec"]["windows"] if slot == "2" else b["independent"])[slot]
        require(
            c["result"] == r["source"]
            and c["order"] == r["order"]
            and r["data"] == window["data"]
            and r["session"] == x["returns"][slot]["body"]["session"]
            and r["observations"]["step18"] == report["body"]["records"][slot]["measurement"]
            and digest(r["observations"])
            == digest(
                {k: v for k, v in x["returns"][slot]["body"]["trace"].items() if k != "costs"}
            ),
            "MEASUREMENT",
        )
    _portfolio(
        x["portfolio"],
        pins["portfolio"],
        args["checks"]["portfolio"]["body"],
        args["pair"]["body"]["compatibility"],
    )
    reason = _registered_review(x, b, now)
    if reason:
        return sealed(dict(p, action="WAIT", reason=reason))
    # Carry only model provenance and exclusions. No holdout labels or observations.
    spec = b["spec"]
    windows = x["registrations"]["5"]["body"]["request"]["windows"]
    return sealed(
        dict(
            p,
            verification=trusted,
            registration=args["plan"]["registration"],
            continuation=dict(
                model=spec["model"],
                trained_ns=spec["trained_ns"],
                train_start_ns=windows["train"]["start_ns"],
                selector=spec["contract"]["selector"],
                rotation=spec["contract"]["rotation"],
            ),
            reserved_inputs=[
                key
                for kind in ("train", "validation")
                for key in (windows[kind]["data"], *windows[kind]["groups"])
            ],
            study=report["sha256"],
            portfolio=pins["portfolio"],
            groups=[
                g for w in (b["spec"]["windows"] | b["independent"]).values() for g in w["groups"]
            ],
            data=[v["data"] for v in (b["spec"]["windows"] | b["independent"]).values()],
            runs=[v["run"] for v in b["completed"].values()],
        )
    )


def _restore_box(s):
    """Rehydrate the exact process-local step 28 journal, without rereading expired inputs."""
    box = ref.Rehearsal(
        s["pair"], trusted_pair=s["pair"]["sha256"], owner_id=s["owner"], now=s["at"]
    )
    box._records = tuple((p["sha256"], encode(p)) for p in s["history"])
    rows = box.history()
    first = rows[0]["body"]
    require(
        first["event"] == "INITIAL"
        and first["role"] == "baseline"
        and all(
            r["body"]["instance"] == first["instance"]
            and r["body"]["pair"] == s["pair"]["sha256"]
            and r["body"]["time_ns"] <= s["at"]
            and all(r["body"][k] == v for k, v in ref.boundary().items())
            for r in rows
        )
        and box.snapshot() == rows[-1],
        "CHAIN",
    )
    return box


def _unique_fields(pairs):
    values = dict(pairs)
    require(len(values) == len(pairs), "DUPLICATE_FIELD")
    return values


def _gate(path, report, now, after):
    # The copied file is an input. An absent, disabled or malformed switch cannot authorize a read.
    result = dict(
        read_ns=now, proof=digest(report), evidence=report, state=None, response=None, allowed=False
    )
    try:
        require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "FILE")
        raw = path.read_bytes()
        result["file"] = sha256(raw).hexdigest()
        state = json.loads(raw, object_pairs_hook=_unique_fields)["state"]
        require(isinstance(state, str), "STATE")
        result["state"] = state
        boundary = safety.boundary(path, "enter_long", positioned=False)
        result["response"] = boundary
        result["known_ns"] = report.get("known_ns")
        result["expires_ns"] = report.get("expires_ns")
        require(
            set(report)
            == {
                "file",
                "danger",
                "pending",
                "position",
                "reserved",
                "reconciled",
                "source",
                "known_ns",
                "expires_ns",
                "cause_cleared",
            }
            and report["file"] == result["file"]
            and pin(report["source"])
            and stamp(report["known_ns"])
            and stamp(report["expires_ns"])
            and after < report["known_ns"] <= now < report["expires_ns"]
            and report["danger"] is False
            and report["cause_cleared"] is True
            and report["pending"] == []
            and report["reconciled"] is True
            and ref.cycle.shadow.number(report["position"])
            == ref.cycle.shadow.number(report["reserved"])
            == 0
            and state == "ACTIVE"
            and boundary["block"] is False
            and path.read_bytes() == raw
            and os.environ.get("PEAK_KILL_SWITCH") != "1",
            "GATE",
        )
        result["allowed"] = True
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, AttributeError):
        pass
    return result


def _candidate_source(s, head, x):
    """Match the first Paper input to the accepted study and this exact switch."""
    switched = head["body"]
    proposal = read(s["proposal"], switched["proposal"])
    continuation = proposal["continuation"]
    r = x["order"]["body"]["registration"]
    selection = x["selection"]["body"]
    forecast = x["forecast"]
    require(
        switched["event"] == "SWITCH"
        and proposal["pair"] == switched["pair"] == s["pair"]["sha256"]
        and r["approval"] == head["sha256"]
        and stamp(r["cutoff_ns"])
        and switched["time_ns"] <= r["cutoff_ns"]
        and selection["selector"] == continuation["selector"]
        and selection["rotation"] == continuation["rotation"],
        "TRIAL_BINDING",
    )
    require(
        forecast is not None
        and x["model"] == continuation["model"]
        and continuation["train_start_ns"]
        <= study.shadow.ns(forecast["training_known_at"])
        <= continuation["trained_ns"],
        "TRIAL_TRAINING",
    )
    return dict(
        generation=s["generation"],
        switch=head["sha256"],
        permit=switched["permit"],
        proposal=switched["proposal"],
        registration=proposal["registration"],
        model=x["model"],
        trained_ns=continuation["trained_ns"],
        training_known_ns=study.shadow.ns(forecast["training_known_at"]),
        forecast=digest(forecast),
        frozen_ns=study.shadow.ns(forecast["frozen_at"]),
        selection=x["selection"]["sha256"],
        loaded_ns=x["load"]["body"]["loaded_ns"],
        observed_ns=study.shadow.ns(x["case"]["packet"]["observed"]),
        cutoff_ns=study.shadow.ns(x["case"]["fill_cutoff"]),
    )


def _read_first(s, box, packet, now):
    x = read(packet, packet["sha256"])
    fields = {"order", "selection", "load", "case", "forecast", "guard"}
    candidate = s["stage"] == "TRIAL"
    if candidate:
        fields.add("model")
    require(set(x) == fields, "INPUT")
    data = x["order"]["body"]["registration"]["data"]
    run = ref.cycle.paper.series(x["selection"]["body"]["session"])
    require(
        data not in s["data"] + s["groups"] + s["reserved_inputs"]
        and run not in s["runs"]
        and run not in study.EXCLUDED,
        "REUSE",
    )
    require(
        x["order"]["body"]["sealed_ns"] > s["at"]
        and x["selection"]["body"]["start_ns"] <= x["load"]["body"]["loaded_ns"] <= now,
        "LATE",
    )
    head = box.snapshot()
    require(
        head["body"]["blocked"] is False
        and head["body"]["role"] == ("candidate" if candidate else "baseline"),
        "BLOCKED",
    )
    source = _candidate_source(s, head, x) if candidate else None
    original = s["original"]
    receipt = x["load"]
    view = encode(
        dict(
            policy=json.loads(ref.lock.policy_bytes("baseline")), experiment=original["experiment"]
        )
    )
    require(sha256(ref.lock.policy_bytes("baseline")).hexdigest() == original["sha256"], "ORIGINAL")
    require(
        read(receipt, receipt["sha256"])["loaded"]["baseline"] == sha256(view).hexdigest(),
        "BASE_LOAD",
    )
    selected = box.first_decision(
        packet, trusted=packet["sha256"], expected=head["sha256"], now=now
    )
    first = selected["body"]["first"]
    if first is None:
        return None
    base = ref.lock.decide(
        view,
        receipt,
        "baseline",
        x["case"],
        None,
        trusted_receipt=receipt["sha256"],
        trusted_input=digest(dict(case=x["case"], forecast=None, receipt=receipt["sha256"])),
    )
    require(
        first["role"] == "candidate"
        or (first["action"] == base and first["arm"] == digest(original)),
        "BASE",
    )
    s["runs"].append(run)
    s["data"].append(data)
    return dict(
        first=first,
        candidate_source=source,
        original_arm=digest(original),
        original_action=base,
        changed=first["action"] != base,
        at_ns=now,
    )


def _rollback(box, reason, proof, now):
    head = box.snapshot()
    if head["body"]["role"] == "candidate":
        issue = sealed(dict(head=head["sha256"], reason=reason, evidence=proof, known_ns=now))
        box.rollback(issue, trusted=issue["sha256"], expected=head["sha256"], now=now)


def _stop(s, box, now, why, proof):
    _rollback(
        box, "INVALID_VERSION" if why in ("EXPIRED", "READ_FAILED") else "PROTECTION", proof, now
    )
    s.update(stage="STOP", incident=proof, release=None, proposal=None)
    return why


_FIELDS = {
    "READ": {"input", "guard"},
    "REVIEW": {"bundle"},
    "SWITCH": {"permit", "guard"},
    "ROLLBACK": {"incident"},
    "AUTHORIZE": {"release"},
    "RESUME": {"guard"},
    "NEXT": {"pair"},
}


def _step(s, req, now, path):
    kind = req["kind"]
    require(kind in _FIELDS and set(req) == _FIELDS[kind] | {"kind", "head"}, "COMMAND")
    stage = s["stage"]
    box = _restore_box(s)
    head = box.snapshot()
    result = dict(kind=kind, decision=None, gate=None, status=None)

    def advance():
        if kind == "ROLLBACK":
            require(stage in ("TRIAL", "OBSERVED"), "STAGE")
            issue = req["incident"]
            require(
                set(issue) == {"head", "reason", "evidence", "known_ns"}
                and stamp(issue["known_ns"])
                and s["at"] <= issue["known_ns"] <= now,
                "ISSUE",
            )
            box.rollback(sealed(issue), trusted=digest(issue), expected=head["sha256"], now=now)
            return _stop(s, box, now, issue["reason"], digest(issue))
        if stage in ("TRIAL", "OBSERVED") and now >= head["body"]["expires_ns"]:
            return _stop(s, box, now, "EXPIRED", digest(req))
        if kind == "NEXT":
            require(stage == "RESTORED", "STAGE")
            p = read(req["pair"], req["pair"]["sha256"])
            old = s["pair"]["body"]
            require(
                p["arms"]["baseline"] == s["original"]
                and all(p[k] == old[k] for k in ("compatibility", "engine", "question")),
                "ORIGINAL",
            )
            new = ref.Rehearsal(
                req["pair"], trusted_pair=req["pair"]["sha256"], owner_id=s["owner"], now=now
            )
            s.update(
                pair=req["pair"],
                history=new.history(),
                stage="BASELINE",
                proposal=None,
                generation=s["generation"] + 1,
                release=None,
                incident=None,
            )
            return "NEXT"
        if kind == "AUTHORIZE":
            require(stage == "STOP", "STAGE")
            a = req["release"]
            require(
                set(a)
                == {
                    "scope",
                    "owner",
                    "head",
                    "incident",
                    "approved_ns",
                    "cooldown_ns",
                    "basis",
                    "expires_ns",
                }
                and a["scope"] == ref.SCOPE
                and a["owner"] == s["owner"]
                and a["head"] == req["head"]
                and a["incident"] == s["incident"]
                and pin(a["basis"])
                and stamp(a["approved_ns"])
                and type(a["cooldown_ns"]) is int
                and a["cooldown_ns"] >= 0
                and stamp(a["expires_ns"])
                and s["at"] < a["approved_ns"] <= now < a["expires_ns"]
                and a["approved_ns"] + a["cooldown_ns"] < a["expires_ns"],
                "RELEASE",
            )
            s.update(stage="RECOVERING", release=a)
            return "AUTHORIZED_WAIT"
        if kind == "REVIEW":
            require(stage == "READY", "STAGE")
            p = assess(req["bundle"], trusted=digest(req["bundle"]), now=now)
            row = p["body"]
            require(row["pair"] == s["pair"]["sha256"], "PAIR")
            result["review"] = p
            if row["action"] in ("KEEP", "BLOCK"):
                # A final negative review cannot be converted into a fresh trial by relabelling it.
                s["runs"].extend(row["excluded_series"])
                s["data"].extend(row["excluded_data"])
            if row["action"] == "BLOCK":
                return _stop(s, box, now, "PROTECTION", p["sha256"])
            if row["action"] == "PROPOSE":
                require(
                    not set(row["runs"]).intersection(s["runs"] + list(study.EXCLUDED))
                    and not set(row["data"] + row["groups"]).intersection(s["data"] + s["groups"])
                    and set(row["reserved_inputs"]).isdisjoint(s["data"] + s["groups"])
                    and set(row["data"] + row["groups"]).isdisjoint(s["reserved_inputs"])
                    and len(set(row["data"])) == len(set(row["runs"])) == 4,
                    "REUSE",
                )
                s["runs"].extend(row["runs"])
                s["data"].extend(row["data"])
                s["groups"].extend(row["groups"])
                s["reserved_inputs"] = sorted(set(s["reserved_inputs"] + row["reserved_inputs"]))
                s.update(stage="PROPOSED", proposal=p)
            return row["action"]
        require(
            stage
            in {
                "READ": ("BASELINE", "TRIAL", "CLEARED"),
                "SWITCH": ("PROPOSED",),
                "RESUME": ("RECOVERING",),
            }[kind],
            "STAGE",
        )
        if stage in ("RECOVERING", "CLEARED"):
            a = s["release"]
            if now >= a["expires_ns"]:
                return _stop(s, box, now, "RELEASE_EXPIRED", digest(req))
        gate = _gate(path, req["guard"], now, s["at"])
        result["gate"] = gate
        if not gate["allowed"]:
            return _stop(s, box, now, "SAFETY_STOP", digest(req))
        if stage in ("TRIAL", "CLEARED") and gate["file"] != s["safety_file"]:
            return _stop(s, box, now, "SAFETY_CHANGED", digest(req))
        if kind == "RESUME":
            if now < a["approved_ns"] + a["cooldown_ns"]:
                return "WAIT_FOR_COOLDOWN"
            require(req["guard"]["known_ns"] >= a["approved_ns"] + a["cooldown_ns"], "EARLY")
            # Leave the blocked reference immutable. A new copy can read only the original arm.
            require(
                head["body"]["role"] == "baseline"
                and s["pair"]["body"]["arms"]["baseline"] == s["original"],
                "FALLBACK",
            )
            clean = ref.Rehearsal(
                s["pair"], trusted_pair=s["pair"]["sha256"], owner_id=s["owner"], now=now
            )
            result["predecessor"] = head["sha256"]
            result["release"] = digest(a)
            s["history"] = clean.history()
            s.update(stage="CLEARED", safety_file=gate["file"])
            return "CLEARANCE_READ"
        if kind == "SWITCH":
            auth = req["permit"]
            require(stamp(auth["issued_ns"]) and auth["issued_ns"] > s["at"], "PERMIT")
            box.switch(
                s["proposal"],
                sealed(auth),
                trusted_proposal=s["proposal"]["sha256"],
                trusted_permit=digest(auth),
                expected=head["sha256"],
                now=now,
            )
            s.update(stage="TRIAL", safety_file=gate["file"])
            return "SWITCH"
        try:
            # A late comparator failure must roll back from SWITCH, never from
            # an unpublished FIRST_READ at the very same timestamp.
            pending = _restore_box(s)
            decision = _read_first(s, pending, req["input"], now)
            require(decision is not None, "DECISION")
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError):
            return _stop(s, box, now, "READ_FAILED", digest(req))
        s["history"] = pending.history()
        result["decision"] = decision
        s["stage"] = {"BASELINE": "READY", "TRIAL": "OBSERVED", "CLEARED": "RESTORED"}[stage]
        return "FIRST_READ"

    prior = s["history"]
    result["status"] = advance()
    if s["history"] is prior:
        s["history"] = box.history()
    s.update(at=now, result=result)
    return s


def _append(db, s, previous, request):
    row = sealed(dict(s, previous=previous, request=request))
    db.execute("INSERT INTO journal VALUES (?, ?, ?)", (s["version"], request, encode(row)))
    return row


def _audit_candidate(previous, current):
    """Cold read of the accepted transition. No new forecast or fresh authorization."""
    switch = previous["history"][-1]
    proposal = read(previous["proposal"], switch["body"]["proposal"])
    policy = proposal["continuation"]
    result = current["result"]
    first = current["history"][-1]
    decision = result["decision"]
    src = decision["candidate_source"]
    learning = read(result["learning_a"], result["learning_a"]["sha256"])
    require(
        previous["stage"] == "TRIAL"
        and result["status"] == first["body"]["event"] == "FIRST_READ"
        and first["body"]["role"] == "candidate"
        and first["body"]["prior"] == src["switch"] == decision["first"]["head"] == switch["sha256"]
        and first["body"]["first"] == decision["first"]
        and src["generation"] == current["generation"] == previous["generation"]
        and src["permit"] == switch["body"]["permit"]
        and src["proposal"] == switch["body"]["proposal"]
        and src["registration"] == proposal["registration"]
        and src["model"] == policy["model"]
        and policy["train_start_ns"]
        <= src["training_known_ns"]
        <= src["trained_ns"]
        == policy["trained_ns"]
        and previous["at"]
        < src["loaded_ns"]
        <= src["observed_ns"]
        <= src["frozen_ns"]
        <= current["at"]
        < min(src["cutoff_ns"], switch["body"]["expires_ns"])
        and learning["reference"] == first["sha256"]
        and digest(learning["decision"]) == digest(decision)
        and learning["trainable"] is False,
        "TRIAL_READBACK",
    )


def _audit(db):
    parent = None
    rows = []
    for i, (v, request, raw) in enumerate(db.execute("SELECT * FROM journal ORDER BY version")):
        row = json.loads(raw)
        b = read(row, row["sha256"])
        require(
            i == v == b["version"]
            and b["previous"] == parent
            and b["request"] == request
            and b["schema"] == VERSION
            and all(b[k] == x for k, x in ref.boundary().items())
            and all(b[k] == x for k, x in LIMITS.items())
            and (
                not rows
                or (
                    (
                        b["at"] > rows[-1]["body"]["at"]
                        or (b["stage"] == "LOCKED" and b["at"] == rows[-1]["body"]["at"])
                    )
                    and all(
                        b[k] == rows[0]["body"][k]
                        for k in ("owner", "original", "versions", "instance")
                    )
                )
            ),
            "JOURNAL",
        )
        if b["stage"] == "OBSERVED":
            _audit_candidate(rows[-1]["body"], b)
        rows.append(row)
        parent = row["sha256"]
    require(rows and rows[-1]["body"]["versions"] == versions(), "DRIFT")
    return rows


@contextmanager
def sandbox(pair, *, trusted_pair, owner):
    """No caller-supplied write path. The parent owns cleanup across worker restarts."""
    now = ref.lock.time_ns()
    box = ref.Rehearsal(pair, trusted_pair=trusted_pair, owner_id=owner, now=now)
    initial = dict(
        schema=VERSION,
        versions=versions(),
        at=now,
        version=0,
        generation=1,
        owner=owner,
        pair=pair,
        original=pair["body"]["arms"]["baseline"],
        stage="BASELINE",
        history=box.history(),
        instance=box.snapshot()["body"]["instance"],
        data=[],
        reserved_inputs=[],
        groups=[],
        runs=[],
        incident=None,
        release=None,
        proposal=None,
        result=None,
        **ref.boundary(),
        **LIMITS,
    )
    with tempfile.TemporaryDirectory(prefix="peaktrade-i14-") as root:
        path = Path(root).resolve()
        target = path / "isolated.sqlite"
        target.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(target)) as db, db:
            db.execute(
                "CREATE TABLE journal(version INTEGER PRIMARY KEY, request TEXT UNIQUE, packet BLOB)"
            )
            first = _append(db, initial, None, digest(initial))
        yield path, first["sha256"]


def _connect(root):
    root = Path(root)
    target = root / "isolated.sqlite"
    require(
        root == root.resolve()
        and root.parent == Path(tempfile.gettempdir()).resolve()
        and re.fullmatch("peaktrade-i14-[a-z0-9_]+", root.name)
        and root.stat().st_uid == os.getuid()
        and not root.stat().st_mode & 0o077
        and target.resolve() == target
        and target.is_file()
        and target.stat().st_uid == os.getuid()
        and target.stat().st_nlink == 1
        and not target.stat().st_mode & 0o077,
        "SANDBOX",
    )
    for suffix in ("-journal", "-wal", "-shm"):
        require(not Path(str(target) + suffix).is_symlink(), "SIDECAR")
    return sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)


def history(root, *, expected):
    with closing(_connect(root)) as db:
        rows = _audit(db)
        require(rows[-1]["sha256"] == expected, "HEAD")
        _restore_box(rows[-1]["body"])
        return rows


def submit(root, request, *, trusted):
    """An identical retry returns the old receipt only. Conflicting parents latch a durable stop."""
    cmd = read(request, trusted)
    require(pin(cmd["head"]), "PARENT")
    with closing(_connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rows = _audit(db)
        top = rows[-1]
        s = read(top, top["sha256"])
        require(s["stage"] != "LOCKED", "LOCKED")
        for r in rows:
            if r["body"]["request"] == trusted:
                return dict(head=top["sha256"], receipt=r["sha256"], fresh=False, decision=None)
        now = ref.lock.time_ns()
        require(stamp(now), "CLOCK")
        if cmd["head"] != top["sha256"]:
            s.update(
                stage="LOCKED",
                at=max(now, s["at"]),
                result=dict(status="VERSION_CONFLICT", observed_ns=now, decision=None),
            )
        else:
            require(now > s["at"], "CLOCK")
            s = _step(s, cmd, now, Path(root) / "safety.json")
        s["version"] += 1
        event = s["result"]
        # A guard observation is not an independent danger label or a trading permission.
        event["learning_a"] = sealed(
            dict(
                key=digest([s["instance"], s["version"], trusted]),
                role="ISOLATED_REHEARSAL",
                recipient="LEARNING_A",
                status=event["status"],
                source=trusted,
                guard=event.get("gate"),
                generation=s["generation"],
                reference=s["history"][-1]["sha256"],
                decision=event["decision"],
                quality="UNRESOLVED",
                damage=None,
                trainable=False,
                authority="NONE",
            )
        )
        row = _append(db, s, top["sha256"], trusted)
        require(_audit(db)[-1] == row, "READBACK")
        return dict(
            head=row["sha256"], receipt=row["sha256"], fresh=True, decision=s["result"]["decision"]
        )
