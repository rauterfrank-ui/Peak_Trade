"""Step 27. Isolated readers, restricted validation and explicit Step 10 re-entry."""

from copy import deepcopy
from decimal import Decimal as D

from src.experiments import double_play_challenger_v1 as review
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments import double_play_shadow_signal_v1 as shadow
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, pin, stamp, ROLES

lock = shadow.lock
VERSION = "double_play_decision_cycle.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("DECISION_CYCLE_" + reason)


def mechanism(pair, judgment, trace):
    """The replay covers the source parameters. It cannot certify a later return."""
    lock.validate_pair(pair)
    claim = judgment["claim"]
    require(
        digest(judgment) == pair["source17"]
        and claim["question"] == pair["question"]
        and claim["currency"] == pair["compatibility"]["currency"]
        and len(trace.entries) == 2
        and trace.entries[0]["request_digest"] == trace.entries[1]["request_digest"]
        and all(
            lock.encode(entry["parameters"]) == lock.policy_bytes(role)
            for role, entry in zip(ROLES, trace.entries, strict=True)
        )
        and all(claim[k] == pair["arms"][k]["experiment"] for k in ROLES),
        "CLAIM",
    )
    return review.validate_receipt(judgment["gvef"], claim, trace)


def account_trace(body):
    arms = body["arms"]
    require(
        body["schema"] == paper.VERSION
        and set(arms) == set(ROLES)
        and body["status"] in ("PAIRED", "INCOMPLETE"),
        "PAPER",
    )
    rows = []
    first = None
    for base, new in zip(arms["baseline"]["events"], arms["candidate"]["events"], strict=True):
        require(base["event"] == new["event"] and pin(base["event"]), "COMMON_MARKET")
        if "decision" not in base:
            require(base["status"] == new["status"] == "GAP", "GAP")
            rows.append(dict(event=base["event"], status="GAP"))
            continue
        require(
            base["decision"] == new["decision"] and base["read_net_quote"] is None, "SEPARATION"
        )
        value = new["read_net_quote"]
        if value is not None:
            require(new["action"] == ("TURN" if shadow.number(value) > 0 else "CLOSE"), "CONSUMER")
        different = base["after"] != new["after"] or base.get("fill") != new.get("fill")
        if first is None and different:
            first = base["decision"]
        rows.append(
            dict(
                event=base["event"],
                decision=base["decision"],
                value=value,
                before=base["action"],
                after=new["action"],
                executed_difference=different,
                baseline=base["status"],
                candidate=new["status"],
            )
        )
    require(rows, "EMPTY")
    effect = body["candidate_minus_baseline"]
    if body["status"] == "PAIRED":
        for arm in arms.values():
            require(
                not arm["counts"]["GAP"]
                and shadow.number(arm["terminal"]["equity"]) - shadow.number(body["initial"])
                == shadow.number(arm["net"]),
                "TERMINAL",
            )
        require(
            shadow.number(effect) == D(arms["candidate"]["net"]) - D(arms["baseline"]["net"]), "NET"
        )
    else:
        require(effect is None, "INCOMPLETE")
    return dict(
        step18=dict(
            metric="PAIRED_NET_DIFFERENCE",
            unit=body["currency"],
            observed=effect,
            forecast_error=None,
        ),
        step19={
            k: dict(blocked=a["counts"]["BLOCKED"], quality="UNRESOLVED") for k, a in arms.items()
        },
        step20=dict(paths=arms, portfolio="WAIT_FOR_SHARED_LEDGER"),
        step21=dict(
            calls=rows,
            first_choice_difference=body["first_choice_difference"],
            first_execution_difference=first,
        ),
    )


def signal_trace(body, record):
    require(
        record["identity"] == body["identity"]
        and record["session"] == body["session"]
        and record["decision"] == body["decision"]
        and record["slot"] == body["slot"]
        and record["data"] == body["data"]
        and body["paper_profit"] is None,
        "SIGNAL",
    )
    if body["status"] == "ABORTED":
        require(body["step18"] is body["step19"] is None, "ABORT")
        return dict(
            step18=None,
            step19=None,
            step20=None,
            step21=dict(reason=body["reason"], reader=feedback.OWNERS["MISSING"]),
        )
    x = body["step18"]
    require(
        body["status"] == "MEASURED"
        and x["metric"] == shadow.METRIC
        and x["unit"] == shadow.UNIT
        and x["delta"]
        == shadow.gaps.signed(shadow.number(x["expected"]), shadow.number(x["observed"]))
        and D(x["absolute_error"]) == D(x["delta"]).copy_abs()
        and x["automatic_cost_update"] is False
        and body["step19"]["key"] == record["key"]
        and x["changed"] is record["changed"]
        and x["feasibility"] == record["feasibility"]
        and record["choices"]["baseline"] == "TURN"
        and record["choices"]["candidate"]
        == (
            None
            if record["read_net_quote"] is None
            else "TURN"
            if shadow.number(record["read_net_quote"]) > 0
            else "CLOSE"
        ),
        "MEASUREMENT",
    )
    return dict(
        step18=x,
        step19=body["step19"],
        step20=None,
        step21=dict(
            value=record["read_net_quote"],
            before=record["choices"]["baseline"],
            after=record["choices"]["candidate"],
            changed=x["changed"],
            first_execution_difference=None,
        ),
    )


def observe(inputs, *, anchors, judgment, trace, cutoff_ns):
    """Externally pinned Step 24 and 25/26 outputs. Audit view stays with the reviewer."""
    o = read(inputs["order"], anchors["order"])
    b = read(inputs["result"], anchors["result"])
    p = o["pair"]
    r = o["registration"]
    proof = mechanism(p, judgment, trace)
    require(
        o["version"] == lock.VERSION
        and o["authority"] == "NONE"
        and o["productive_apply_authorized"] is False
        and r["scope"] == "ISOLATED_COMPARISON"
        and r["pair"] == digest(p)
        and p["engine"] == lock.engine()
        and o["registration_id"] == digest(r)
        and type(b["slot"]) is int
        and b["slot"] == r["slot"]
        and lock.SLOTS.get(b["slot"]) == (r["mode"], b["role"])
        and b["role"] == r["role"]
        and b["data"] == r["data"]
        and b["authority"] == "NONE"
        and b["productive_apply_authorized"] is False
        and b["training_allowed"] is False
        and stamp(cutoff_ns)
        and stamp(b["completed_ns"])
        and r["cutoff_ns"] <= r["registered_ns"] < o["sealed_ns"] < b["completed_ns"] <= cutoff_ns,
        "IDENTITY",
    )
    if r["mode"] == "SHADOW":
        rec = read(inputs["record"], anchors["record"])
        pred = read(inputs["prediction"], anchors["prediction"])
        require(
            b["identity"]["pair"] == r["pair"]
            and b["record"] == anchors["record"]
            and b["prediction"] == anchors["prediction"] == rec["prediction"]
            and pred["order"] == rec["order"] == anchors["order"]
            and pred["model"] == b["model"]
            and pred["identity"] == b["identity"]
            and pred["identity"]["compatibility"] == p["compatibility"]
            and pred["identity"]["arms"] == p["arms"]
            and pred["identity"]["question"] == p["question"]
            and (b["status"] == "ABORTED" or b["step18"]["expected"] == pred["expected"]),
            "BINDING",
        )
        first_observed = rec["observed_ns"]
        parent = pred["development"]
        data = signal_trace(b, rec)
        measurable = b["status"] == "MEASURED" and rec["read_net_quote"] is not None
    else:
        require(
            b["anchors"]["order"] == anchors["order"]
            and b["pair"] == r["pair"]
            and b["plan"] == r["plan"]
            and b["currency"] == p["compatibility"]["currency"]
            and b["instrument"] == p["compatibility"]["instrument"],
            "BINDING",
        )
        parent = b["anchors"].get("prior")
        data = account_trace(b)
        observed = b["arms"]["baseline"]["events"][0].get("observed")
        first_observed = shadow.ns(observed) if observed is not None else None
        measurable = b["status"] == "PAIRED"
    require(first_observed is None or o["sealed_ns"] < first_observed < b["completed_ns"], "CLOCK")
    independent = b["role"] == "INDEPENDENT"
    require(pin(parent) if independent else parent is None, "PARENT")
    return sealed(
        dict(
            schema=VERSION,
            session=b["session"],
            slot=b["slot"],
            role=b["role"],
            data=b["data"],
            source=anchors["result"],
            parent=parent,
            question=p["question"],
            pair=r["pair"],
            order=anchors["order"],
            instrument=p["compatibility"]["instrument"],
            currency=p["compatibility"]["currency"],
            request=trace.entries[0]["request_digest"],
            baseline=p["arms"]["baseline"]["sha256"],
            candidate=digest(p["arms"]["candidate"]),
            first_observed=first_observed,
            cutoff=r["cutoff_ns"],
            issued=o["sealed_ns"],
            completed=b["completed_ns"],
            mechanism=proof,
            measurable=measurable,
            observations=data,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def deliver(index, packet, *, trusted):
    """A local receipt per source and purpose. No independent detail in research views."""
    x = verified(packet, trusted)
    require(
        x["schema"] == VERSION
        and x["authority"] == "NONE"
        and x["training_allowed"] is False
        and x["role"] == lock.SLOTS[x["slot"]][1],
        "DELIVERY",
    )
    recipients = {}
    if x["role"] == "INDEPENDENT":
        recipients["VALIDATION_REVIEW_ONLY"] = dict(source=x["source"], review=trusted)
    elif not x["measurable"]:
        recipients[feedback.OWNERS["MISSING"]] = dict(source=x["source"], reason="UNMEASURABLE")
    else:
        for step, purpose in (
            ("step18", "ORIGINAL"),
            ("step19", "RISK"),
            ("step20", "PORTFOLIO"),
            ("step21", "SEARCH_DECISION"),
        ):
            value = x["observations"][step]
            if value is not None:
                recipients[feedback.OWNERS[purpose]] = dict(step=step, value=value)
    key = digest([x["source"], "FOLLOW_UP"])
    if key in index:
        require(
            index[key]["review"] == trusted and index[key]["recipients"] == recipients, "CONFLICT"
        )
        return sealed(deepcopy(index[key])), False
    entry = dict(
        key=key,
        review=trusted,
        recipients=recipients,
        status="READ_OFFLINE",
        training_allowed=False,
    )
    index[key] = deepcopy(entry)
    return sealed(entry), True


def verified(packet, anchor):
    v = read(packet, anchor)
    require(
        v["schema"] == VERSION
        and v["authority"] == "NONE"
        and v["productive_apply_authorized"] is False
        and v["training_allowed"] is False
        and type(v["slot"]) is int
        and v["slot"] in lock.SLOTS
        and v["role"] == lock.SLOTS[v["slot"]][1]
        and v["mechanism"]["economic_status"] == "BLOCKED"
        and v["cutoff"] < v["issued"] < v["completed"]
        and (v["first_observed"] is None or v["issued"] < v["first_observed"] < v["completed"]),
        "REVIEW",
    )
    return v


def validate(development, independent, plan, receipt, *, anchors, cutoff_ns):
    """Session I to II. Only a separate, authenticated verdict may leave validation."""
    a = verified(development, anchors["development"])
    b = verified(independent, anchors["independent"])
    require(
        (a["slot"], b["slot"]) in ((1, 4), (2, 5))
        and a["measurable"]
        and a["source"] == b["parent"]
        and a["pair"] == b["pair"]
        and a["question"] == b["question"]
        and a["data"] != b["data"]
        and paper.series(a["session"]) != paper.series(b["session"])
        and a["completed"] <= b["cutoff"]
        and b["completed"] <= cutoff_ns
        and stamp(cutoff_ns)
        and plan["issued"] == b["issued"]
        and plan["start"] < b["completed"]
        and plan["development_session"] == a["session"]
        and plan["session"] == b["session"]
        and plan["parent"] == a["source"]
        and plan["version"] == b["pair"]
        and plan["order"] == b["order"]
        and plan["question"] == a["question"]
        and plan["loop"] == "A",
        "PAIR",
    )
    if receipt is not None:
        require(
            receipt["measurement"] == b["source"]
            and receipt["gvef"] == b["mechanism"]["receipt"]
            and receipt["observed"] == b["completed"]
            and (b["first_observed"] is None or receipt["frozen"] <= b["first_observed"])
            and receipt["known"] <= cutoff_ns
            and (b["measurable"] or receipt["status"] == "INCONCLUSIVE"),
            "VERDICT",
        )
    verdict = feedback.independent_return(
        plan, receipt, trusted_plan=anchors["plan"], trusted_receipt=anchors.get("receipt")
    )
    return sealed(
        dict(
            question=a["question"],
            version=a["pair"],
            verdict=verdict,
            economic_authorization=False,
            training_allowed=False,
            automatic_follow_up=False,
            authority="NONE",
        )
    )


def register_revision(
    development, validation, assignment, *, anchors, sessions, archive, registered_ns
):
    """Route a new research corpus through Step 10. Only development inputs may be used."""
    a = verified(development, anchors["development"])
    b = verified(validation, anchors["validation"])
    corpus = read(archive, anchors["archive"])
    require(
        a["role"] == "DEVELOPMENT"
        and a["measurable"]
        and b["role"] == "INDEPENDENT"
        and b["parent"] == a["source"]
        and b["pair"] == a["pair"]
        and (a["slot"], b["slot"]) in ((1, 4), (2, 5))
        and a["data"] != b["data"]
        and paper.series(a["session"]) != paper.series(b["session"])
        and a["completed"] <= b["cutoff"]
        and b["completed"] < registered_ns
        and stamp(registered_ns)
        and corpus == dict(parent=a["source"], role="DEVELOPMENT", sessions=sessions)
        and all(
            s["session"] == a["session"]
            and s["instrument"] == a["instrument"]
            and s["currency"] == a["currency"]
            for s in sessions
        ),
        "REVISION",
    )
    require(assignment["sha256"] == anchors["assignment"], "ASSIGNMENT")
    lock.owner.read_assignment(
        assignment, verified_sessions=sessions, archive_sha256=anchors["archive"]
    )
    request = assignment["body"]["request"]
    require(request["parent_hypothesis"] == a["question"], "QUESTION")
    return sealed(
        dict(
            source=a["source"],
            question=a["question"],
            previous=a["pair"],
            previous_order=a["order"],
            previous_review=a["mechanism"]["receipt"],
            instrument=a["instrument"],
            currency=a["currency"],
            baseline=a["baseline"],
            previous_candidate=a["candidate"],
            request=lock.owner.digest(request),
            assignment=anchors["assignment"],
            registered_ns=registered_ns,
            excluded_series=[paper.series(x["session"]) for x in (a, b)],
            excluded_data=[a["data"], b["data"]],
            status=request["status"],
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def check_later(registration, third, *, anchors):
    r = read(registration, anchors["registration"])
    c = verified(third, anchors["third"])
    require(
        r["status"] == "AWAITING_STEP_11"
        and c["role"] == "DEVELOPMENT"
        and c["order"] != r["previous_order"]
        and c["mechanism"]["receipt"] != r["previous_review"]
        and c["instrument"] == r["instrument"]
        and c["currency"] == r["currency"]
        and c["measurable"]
        and c["baseline"] == r["baseline"]
        and c["question"] == r["question"]
        and c["candidate"] != r["previous_candidate"]
        and c["pair"] != r["previous"]
        and r["registered_ns"] <= c["cutoff"]
        and paper.series(c["session"]) not in r["excluded_series"]
        and c["data"] not in r["excluded_data"]
        and c["request"] == r["request"]
        and anchors["step10"] == r["assignment"],
        "THIRD",
    )
    return sealed(
        dict(
            registration=anchors["registration"],
            session=c["session"],
            review=anchors["third"],
            request=c["request"],
            status="DEVELOPMENT_READ_ONLY",
            independent_confirmation=None,
            authority="NONE",
        )
    )
