"""Research-only draft selection and measurement. The test reference has its own permits."""

from decimal import Decimal, localcontext

from scripts.ops import offline_learning_returns_v1 as returns
from scripts.ops import offline_meta_return_v1 as meta
from src.experiments import double_play_test_recovery_v1 as recovery
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.double_play_feedback_v1 import digest, sealed
from src.experiments.scheduled_core_learning_v1 import _require, _safe


def _arm(agenda, arm):
    return [d["sha256"] for d in agenda["drafts"] if d["body"][arm]]


def select(root, pointer, key, plan, evidence, **pins):
    """The measured loss determines which next forecasts the research reader uses.

    Keep both counterfactuals for the next paired measurement. With a tie retain
    the current research choice, with a loss return to the no-Meta control.
    A gain belongs to independent review and cannot open this path.
    """
    state = returns.reopen(root, pointer)
    task = returns._pending(state, key)
    lane = task["route"]
    prior = task["source"]
    _require(
        lane in ("B", "C") and task["action"] in ("REVIEW_DETERIORATION", "REVIEW_NO_GAIN"), "LANE"
    )
    saved = read_v1(meta.path(root, prior, "settled"))
    outcome = meta.consume(
        root,
        {prior: saved["answer"]["sha256"]},
        lane=lane,
        cohort=state["cohort"],
        cutoff_ns=state["cutoff_ns"],
    )["body"]["received"][prior]
    _require(outcome["action"] == task["action"], "EFFECT")
    arm = "control" if Decimal(outcome["delta"]) < 0 else "with_meta"
    packet = returns.next_trial(root, pointer, key, plan, evidence, **pins)["agenda"]
    agenda = packet["body"]
    if agenda["status"] != "CHOICE_CHANGED":
        return sealed(
            dict(status=agenda["status"], parent=key, agenda=packet["sha256"], **returns.LIMITS)
        )
    selected = _arm(agenda, arm)
    choice = sealed(
        dict(
            status="PAIRED_RESEARCH",
            parent=key,
            agenda=packet["sha256"],
            lane=lane,
            effect=outcome,
            arm=arm,
            selected=selected,
            control=_arm(agenda, "control"),
            proposed=_arm(agenda, "with_meta"),
            **returns.LIMITS,
        )
    )
    meta.save(meta.path(root, packet["sha256"], "selection"), choice)
    return choice


def forecasts(root, agenda_id, frozen, *, trusted_selection, trusted):
    """Read the exact selected OPT regions or feature identities before outcome arrival."""
    selection = meta.study.unpack(
        read_v1(meta.path(root, agenda_id, "selection")), trusted_selection
    )
    agenda = meta.study.unpack(read_v1(meta.path(root, agenda_id, "agenda")), agenda_id)
    _require(
        selection["agenda"] == agenda_id
        and selection["lane"] == agenda["lane"]
        and selection["selected"] == _arm(agenda, selection["arm"]),
        "SELECTION",
    )
    meta.freeze(root, agenda_id, frozen, trusted=trusted)
    rows = []
    for draft in agenda["drafts"]:
        key = draft["sha256"]
        if key in selection["selected"]:
            d = meta.study.unpack(draft, key)
            target = (
                dict(experiment=d["experiment"], region=d["region"])
                if agenda["lane"] == "B"
                else dict(feature=d["candidate"]["feature"], candidate=d["candidate"]["id"])
            )
            rows.append(
                dict(target=target, draft=key, reader=d["reader"], **frozen["predictions"][key])
            )
    _require(len(rows) == len(selection["selected"]) > 0, "EMPTY_CHOICE")
    picked = sealed(
        dict(
            selection=trusted_selection,
            agenda=agenda_id,
            freeze=trusted,
            rows=rows,
            **returns.LIMITS,
        )
    )
    meta.save(meta.path(root, agenda_id, "selected-forecasts"), picked)
    return picked


def close(root, pointer, agenda_id, label, *, trusted_forecasts, trusted):
    chosen = meta.study.unpack(
        read_v1(meta.path(root, agenda_id, "selected-forecasts")), trusted_forecasts
    )
    frozen = read_v1(meta.path(root, agenda_id, "predictions"))
    _require(chosen["agenda"] == agenda_id and digest(frozen) == chosen["freeze"], "FROZEN")
    state = returns.reopen(root, pointer)
    origin = read_v1(meta.path(root, agenda_id, "origin"))["trial"]
    parent = returns._pending(state, origin["key"])
    _require(
        parent["route"] == frozen["lane"]
        and frozen["cohort"] == state["cohort"]
        and label["known_ns"] > state["cutoff_ns"],
        "PARENT",
    )
    answer = meta.settle(root, agenda_id, label, trusted=trusted, trusted_freeze=chosen["freeze"])
    with localcontext() as ctx:
        ctx.prec = 96
        loss = sum((Decimal(row["probability"]) - label["value"]) ** 2 for row in chosen["rows"])
    result = sealed(
        dict(
            forecasts=trusted_forecasts,
            paired=answer,
            selected_brier_sum=str(loss),
            **returns.LIMITS,
        )
    )
    meta.save(meta.path(root, agenda_id, "selected-result"), result)
    request = dict(
        scope=state["scope"],
        previous=pointer["result"],
        cutoff_ns=label["known_ns"] + 1,
        meta={frozen["lane"]: {agenda_id: answer}},
        observations=[],
    )
    return result, returns.advance(root, request, trusted=digest(request), previous=pointer)


def review(root, pointer, key, plan, receipt, *, trusted_plan, trusted_receipt):
    """Return only the assessment for this registered version, never a training target."""
    state = returns.reopen(root, pointer)
    returns._pending(state, key)
    verdict = returns.independent(
        root,
        pointer,
        key,
        plan,
        receipt,
        trusted_plan=trusted_plan,
        trusted_receipt=trusted_receipt,
    )
    if receipt is None:
        return verdict
    item = dict(kind="validation", key=key, known_ns=receipt["known"], verdict=verdict["sha256"])
    request = dict(
        scope=state["scope"],
        previous=pointer["result"],
        meta={},
        observations=[item],
        cutoff_ns=max(state["cutoff_ns"], receipt["known"]) + 1,
    )
    child = returns.advance(root, request, trusted=digest(request), previous=pointer)
    (task,) = returns.reopen(root, child)["questions"].values()
    route = {
        "VALIDATION_CONFIRMED": "SEPARATE_TEST_REVIEW",
        "VALIDATION_REFUTED": "KEEP_BASELINE",
        "VALIDATION_INCONCLUSIVE": "WAIT",
    }[task["action"]]
    return dict(pointer=child, action=route, version=verdict["body"]["version"], **returns.LIMITS)


def _net(row):
    _require(
        set(row) == {"gross", "fees", "funding_cost", "source", "action", "arm"}
        and meta.study.pin(row["source"]),
        "ACCOUNTING",
    )
    gross, fees, funding = (meta.study.number(row[k]) for k in ("gross", "fees", "funding_cost"))
    _require(
        fees >= 0
        and all(abs(x) < 10**24 and x.as_tuple().exponent >= -24 for x in (gross, fees, funding)),
        "COSTS",
    )
    return gross - fees - funding


def monitor(root, measurement, *, trusted, current_head=None):
    """Evaluate one independently pinned post-decision pair in the isolated I14 sandbox.

    The journal owns permits, first read, rollback, safety lock and release.
    No switch, release, grant, or economic claim is issued by this observer.
    """
    m = measurement
    _require(
        digest(m) == trusted
        and set(m)
        == {
            "head",
            "generation",
            "decision",
            "data",
            "currency",
            "candidate",
            "baseline",
            "observed_ns",
            "known_ns",
            "authority",
            "role",
        }
        and m["authority"] == "NONE"
        and m["role"] == "ISOLATED_REHEARSAL",
        "MONITOR",
    )
    rows = recovery.history(root, expected=current_head or m["head"])
    (prior,) = (entry for entry in rows if entry["sha256"] == m["head"])
    s = prior["body"]
    _require(s["stage"] == "OBSERVED" and s["generation"] == m["generation"], "STAGE")
    d = s["result"]["decision"]
    first = d["first"]
    version = s["history"][-1]
    a, b = m["candidate"], m["baseline"]
    now = recovery.ref.lock.time_ns()
    _require(
        m["decision"] == digest(d)
        and first["role"] == "candidate"
        and first["data"] == m["data"]
        and a["arm"] == first["arm"]
        and a["action"] == first["action"]
        and b["arm"] == d["original_arm"]
        and b["action"] == d["original_action"]
        and a["source"] != b["source"]
        and m["currency"] == s["pair"]["body"]["compatibility"]["currency"]
        and type(m["observed_ns"]) is type(m["known_ns"]) is int
        and d["at_ns"] < m["observed_ns"] <= m["known_ns"] <= now,
        "MEASUREMENT",
    )
    with localcontext() as ctx:
        ctx.prec = 96
        delta = _net(a) - _net(b)
    _require(d["changed"] or delta == 0, "NO_EXECUTION_DIFFERENCE")
    target = _safe(root, "trial-monitor/" + m["head"] + ".json")
    if rows[-1] != prior:
        stop = rows[-1]["body"]
        _require(
            rows[-2] == prior
            and stop["stage"] == "STOP"
            and read_v1(target) == m
            and stop["history"][-1]["body"]["blocked"]
            and any(
                stop["incident"]
                == recovery.digest(
                    dict(
                        head=version["sha256"],
                        reason=code,
                        evidence=trusted,
                        known_ns=m["known_ns"],
                    )
                )
                for code in ("LOSS", "INVALID_VERSION")
            ),
            "STOP_RECEIPT",
        )
        return dict(
            source=trusted,
            net_difference=str(delta),
            currency=m["currency"],
            **returns.LIMITS,
            action="STOP",
            head=rows[-1]["sha256"],
        )
    meta.save(target, m)
    expired = now >= version["body"]["expires_ns"]
    result = dict(
        source=trusted, net_difference=str(delta), currency=m["currency"], **returns.LIMITS
    )
    if delta < 0 or expired:
        incident = dict(
            head=version["sha256"],
            reason="INVALID_VERSION" if expired else "LOSS",
            evidence=trusted,
            known_ns=m["known_ns"],
        )
        cmd = recovery.sealed(dict(head=m["head"], kind="ROLLBACK", incident=incident))
        response = recovery.submit(root, cmd, trusted=cmd["sha256"])
        state = recovery.history(root, expected=response["head"])[-1]["body"]
        _require(state["stage"] == "STOP" and state["history"][-1]["body"]["blocked"], "STOP")
        return dict(result, action="STOP", head=response["head"])
    return dict(result, action="WAIT" if not delta else "REVIEW", head=m["head"])
