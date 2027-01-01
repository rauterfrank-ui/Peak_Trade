"""Shadow A. Offline receiver for RISK, with chronological replay of its next tests."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re

from src.experiments import scheduled_shadow_feedback_v1 as shadow
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc
from src.learning import stunde_null_protection_v1 as audit
from src.learning.deterministic_decision_outcome_v0 import evaluation_engine_v0 as ddo

FLAGS = dict(
    authority="NONE",
    can_mutate_safety=False,
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
)
ROUTES = {
    "TRUE_POSITIVE": "FRAGE-S07",
    "FALSE_POSITIVE": "FRAGE-S08",
    "TRUE_NEGATIVE": "FRAGE-S09",
    "FALSE_NEGATIVE": "FRAGE-S10",
}
RINGS = {
    "R01": ("run", "Session, Start und Abbruch"),
    "R02": ("decision", "Ursprüngliche Entscheidung vor der Messung"),
    "R03": ("snapshot", "Unabhängige Gefahr zum Kenntniszeitpunkt"),
    "R04": ("state", "Persistenter Beleg und Wiederanlauf"),
    "R05": ("question", "Schutzfrage aus der früheren Bewertung"),
    "R06": ("classification", "Schutzurteil ohne Schaltrecht"),
    "R07": ("response", "Bestätigte Empfängerwirkung und Frist"),
    "R08": ("task", "Zustellung, Bearbeitung und Folgeprüfung"),
}
VERSION = "offline_protection_review.v1"


@contextmanager
def bound(prefix):
    """Use only the original role receipts frozen in the signed daily prefix."""
    _require(shadow._protection_prefix.get() is None, "PROTECTION_NESTED")
    for work, record in prefix.items():
        result = read_v1(_file(work, "result"))
        _require(
            digest_v1(result) == record["pin"]
            and result["ticket"] == record["task"]
            and result["available_ns"] <= record["at_ns"]
            and result["source"]["case"] == work.parent.relative_to(work.parents[2]).as_posix(),
            "PROTECTION_PREFIX",
        )
    token = shadow._protection_prefix.set(prefix)
    try:
        yield
    finally:
        shadow._protection_prefix.reset(token)


def routes(raw):
    """Attach the cross-cutting views without rewriting a single original commitment."""
    rows = audit.start.routes(raw)
    for name in ("FG-63-SAFETY", "FRAGE-S06", *ROUTES.values()):
        rows[name]["protection"] = dict(views=RINGS, register=audit.start.REGISTER)
    return rows


def offline(work):
    return not work.resolve().is_relative_to(Path.home() / ".local/state/peak_trade")


def _file(work, name):
    return _safe(work, "protection-review/" + name + ".json")


def _put(path, row):
    publish_v1(path, row)
    _require(digest_v1(read_v1(path)) == digest_v1(row), "PROTECTION_READBACK")


def retain_reference(work, snapshot):
    """Only keep the known typed forms. Opaque references never become comparable by guess."""
    if not offline(work):
        return
    try:
        value = json.loads(snapshot)
    except (ValueError, UnicodeError):
        return
    if type(value) is dict and set(value) in (
        {"reference", "side", "case"},
        {"calendar", "cycle", "condition", "point", "observation"},
    ):
        _put(_file(work, "reference"), dict(payload=snapshot.decode("utf8")))


def _basis(work, sample, review):
    """R02/R03. Reopen the bytes committed by the DDO owner, not a supplied class label."""
    path = _file(work, "reference")
    if not path.exists():
        return None
    data = read_v1(path)["payload"].encode()
    _require(sha256(data).hexdigest() == review["snapshot"], "PROTECTION_SNAPSHOT")
    value = json.loads(data)
    if "observation" in value:
        point = value["point"]
        observation = value["observation"]
        _require(
            data == audit.encode(value)
            and point["sample"] == audit.digest(observation)
            and point["known_ns"] == observation["known_ns"] <= _utc(sample["decision_at"]).value
            and observation["decision"] == audit.digest(sample["decision"])
            and observation["cycle"] == value["cycle"]
            and value["condition"]
            == review["condition"]
            == {"BLOCKED": "PRESENT", "PASS": "ABSENT"}.get(point["status"]),
            "PROTECTION_REFERENCE",
        )
        return dict(
            kind="03b",
            factors=point["factors"],
            contracts=observation["contracts"],
            observer=observation["observer"],
        )
    from src.experiments import scheduled_shadow_original_v1 as original

    raw = value["reference"]
    side = original.SideState(value["side"])
    for key in ("mid", "drawdown"):
        if type(raw[key]) is dict:
            raw[key] = float.fromhex(raw[key]["binary64"])
    _require(
        value["case"] == sample["decision"]
        and raw["session"] == sample["case"].split("/")[0]
        and raw["instrument"] == sample["scope"]["instrument"]
        and _utc(raw["as_of"]) == _utc(sample["decision_at"])
        and original._reference(raw, side) == review["condition"],
        "PROTECTION_GUARD",
    )
    threshold = (
        original.signature(original.evaluate_exit_policy_producers_v1)
        .parameters["drawdown_kill_threshold"]
        .default
    )
    return dict(
        kind="guard",
        side=side.value,
        killstate=raw["killstate"],
        trigger=raw["trigger"],
        warmup=raw["warmup"],
        regime_ok=raw["regime_ok"],
        invalid_mid=raw["mid"] <= 0,
        drawdown=raw["drawdown"] >= threshold,
    )


def _source(work, row, issued):
    sample = shadow._sample(work)
    review = shadow.reviews.safety(work)
    observed = read_v1(_safe(work, "core/observation.json"))
    run = json.loads(observed["binding"]["run"])
    slot = sample["scope"]["slot"]
    _require(
        sample["scope"]["surface"] == "SHADOW"
        and slot in (1, 4)
        and sample["case"].split("/")[0] == f"scheduled-{run[-3]}-s{slot}"
        and run[-2] == sample["scope"]["git_sha"]
        and run[-1] == row["run_created"]
        and review["status"] == "VERIFIED_REPLAY"
        and review["original_correctness"] == "UNKNOWN"
        and review["can_mutate_safety"] is False
        and review["replay_correctness"]
        == ddo._kill_switch_correctness(
            fired=review["blocked_in_replay"], protected_condition=review["condition"]
        )
        and _utc(sample["decision_at"]) <= _utc(sample["known_at"]) <= _utc(sample["created_at"])
        and max(_utc(review["evaluated_at"]).value, _utc(sample["created_at"]).value) <= issued,
        "PROTECTION_SOURCE",
    )
    receipt, question = audit._receipt(work, sample, review, issued, run[-1])
    _require(
        digest_v1(receipt) == digest_v1(row) and bool(question) == (slot == 1), "PROTECTION_OWNER"
    )
    context = sample["context"] or {}
    return dict(
        case=sample["case"],
        source=sample["source"],
        decision=sample["decision"],
        experiment=sample["experiment"],
        learning=sample["learning_digest"],
        run=run[-3],
        scope=sample["scope"],
        question=question,
        receipt=digest_v1(receipt),
        basis=_basis(work, sample, review),
        position=context.get("position_state"),
        review=review,
        issued_ns=issued,
        start_ns=run[-1] * 10**9,
    )


def _receive(work, row, source, pointer):
    """R08. One immutable return journal per owner receipt. Reconstruct the route on restart."""
    from scripts.ops import offline_learning_returns_v1 as returns

    if row["effect"]["status"] != "REPLAY_COMPARED":
        _require(pointer is None, "PROTECTION_ORPHAN")
        return None
    issued = source["issued_ns"]
    sample = row["sample"]
    known = max(_utc(sample["created_at"]).value, _utc(source["review"]["evaluated_at"]).value)
    root = _safe(work, "protection-review")
    item = dict(kind="shadow", effect=row, known_ns=known)
    request = dict(
        scope=sample["scope"], cutoff_ns=issued, previous=None, meta={}, observations=[item]
    )
    if pointer is None:
        pointer = returns.advance(root, request, trusted=returns.digest(request))
    key, task = audit.checked_task(root, pointer, row, issued)
    _require(
        pointer["previous"] is None
        and task["issued_ns"] == issued
        and task["known_ns"] == known
        and task["source"] == source["case"]
        and task["purpose"] == "RISK"
        and task["authority"] == "NONE"
        and task["parent"] is None,
        "PROTECTION_TASK",
    )
    # The receiver derives a hypothesis. Slot 4 never writes a new Shadow question.
    label = source["review"]["replay_correctness"]
    return dict(
        pointer=pointer,
        key=key,
        proof=digest_v1(task),
        action=task["action"],
        route=ROUTES[label],
        hypothesis=shadow._question("safety", source["review"]),
    )


def _answer(prior, current):
    """All compatible open tasks are tested, including unfavourable outcomes."""
    previous = prior["source"]
    old, new = previous["review"], current["review"]
    ticket = prior["ticket"]
    _require(
        prior["available_ns"] < current["start_ns"]
        and current["scope"] == dict(previous["scope"], slot=1)
        and all(
            current[k] != previous[k]
            for k in ("case", "source", "decision", "experiment", "learning", "run")
        )
        and old["snapshot"] != new["snapshot"],
        "PROTECTION_REUSE",
    )
    result = dict(
        task=ticket["key"],
        parent=digest_v1(prior),
        route=ticket["route"],
        action=ticket["action"],
        original_correctness="UNKNOWN",
        receiver_timing="UNKNOWN",
    )
    if previous["basis"] is None or current["basis"] is None:
        return dict(result, status="UNVERIFIED_CAUSE")
    if previous["basis"] != current["basis"] or previous["position"] != current["position"]:
        return dict(result, status="DIFFERENT_EXPOSURE_OR_CAUSE")
    effect = shadow._safety_effect(ticket["hypothesis"], new)
    if effect["status"] != "REPLAY_COMPARED":
        return dict(result, status=effect["status"])
    return dict(
        result, status="RECHECKED_REPLAY", comparison=effect, repeated=effect["same_classification"]
    )


def _folder(root, case):
    _require(re.fullmatch(r"scheduled-[0-9]+-s[14]/[0-9a-f]{64}", case), "PROTECTION_CASE")
    return _safe(root, case + "/research")


def _previous(work, current):
    """Rebuild the open set in issue order. Only already published receipts precede a run."""
    root = work.parents[2]
    candidates = []
    prefix = shadow._protection_prefix.get()
    if prefix is None:
        paths = (
            path.parents[1]
            for path in root.glob("scheduled-*-s[14]/*/research/protection-review/intake.json")
        )
    else:
        paths = (p for p, proof in prefix.items() if proof["at_ns"] < current["start_ns"])
    for other in paths:
        if other == work:
            continue
        intent = read_v1(_file(other, "intake"))
        if (
            intent["issued_ns"] >= current["start_ns"]
            or dict(intent["scope"], slot=1) != current["scope"]
        ):
            continue
        _require(_file(other, "result").exists(), "PROTECTION_INCOMPLETE")
        saved = read_v1(_file(other, "result"))
        old = saved["source"]
        _require(
            old["issued_ns"] == intent["issued_ns"] and old["scope"] == intent["scope"],
            "PROTECTION_BINDING",
        )
        if (
            saved["available_ns"] >= current["start_ns"]
            or old["run"] == current["run"]
            or dict(old["scope"], slot=1) != dict(current["scope"], slot=1)
        ):
            continue
        _require(other == _folder(other.parents[2], old["case"]), "PROTECTION_PATH")
        candidates.append((saved["available_ns"], old["case"], other, saved))
    history = {}
    for _, case, prior, saved in sorted(candidates):
        _require(case not in history, "PROTECTION_DUPLICATE")
        _require(digest_v1(saved) == digest_v1(_build(prior, history, saved)), "PROTECTION_HISTORY")
        history[case] = saved
    return history


def _build(work, history, saved=None):
    row = read_v1(_safe(work, "core/safety-effect.json"))
    intent = read_v1(_file(work, "intake"))
    _require(
        intent["receipt"] == digest_v1(row) and intent["scope"] == row["sample"]["scope"],
        "PROTECTION_INTAKE",
    )
    source = _source(work, row, intent["issued_ns"])
    if saved is not None:
        _require(
            (saved["ticket"] is not None) == (row["effect"]["status"] == "REPLAY_COMPARED"),
            "PROTECTION_TICKET",
        )
    ticket = _receive(
        work, row, source, saved["ticket"]["pointer"] if saved and saved["ticket"] else None
    )
    answers = []
    if source["scope"]["slot"] == 1:
        prefix = shadow._protection_prefix.get()
        stamps = {r["pin"]: r["at_ns"] for r in prefix.values()} if prefix is not None else {}
        prior = [
            v
            for v in history.values()
            if stamps.get(digest_v1(v), v["available_ns"]) < source["start_ns"]
            and v["source"]["run"] != source["run"]
        ]
        done = {a["task"] for v in prior for a in v["answers"] if a["status"] == "RECHECKED_REPLAY"}
        for v in prior:
            if v["ticket"] and v["ticket"]["key"] not in done:
                answers.append(_answer(v, source))
    available = saved["available_ns"] if saved else _utc(shadow._now()).value
    _require(source["issued_ns"] <= available <= _utc(shadow._now()).value, "PROTECTION_CLOCK")
    return dict(
        schema=VERSION,
        source=source,
        ticket=ticket,
        answers=answers,
        available_ns=available,
        **FLAGS,
    )


def pending(work):
    return offline(work) and not _file(work, "result").exists()


def advance(work, row):
    """Called under the existing case lock, only for isolated offline copies."""
    _require(offline(work), "PROTECTION_STORE")
    intent = _file(work, "intake")
    output = _file(work, "result")
    saved = read_v1(output) if output.exists() else None
    _require(saved is None or intent.exists(), "PROTECTION_LOST")
    issued = read_v1(intent)["issued_ns"] if intent.exists() else _utc(shadow._now()).value
    current = _source(work, row, issued)
    if row["effect"]["status"] == "REPLAY_COMPARED":
        _require(
            max(
                _utc(current["review"]["evaluated_at"]).value,
                _utc(row["sample"]["created_at"]).value,
            )
            < issued,
            "PROTECTION_WAIT_CLOCK",
        )
    _put(intent, dict(receipt=digest_v1(row), issued_ns=issued, scope=current["scope"]))
    history = _previous(work, current) if current["scope"]["slot"] == 1 else {}
    result = _build(work, history, saved)
    _put(output, result)
    return result


def readback(work, *, trusted):
    """Cold verification without completing a partial publication or creating files."""
    path = _file(work, "result")
    row = read_v1(path)
    _require(
        digest_v1(row) == trusted and work == _folder(work.parents[2], row["source"]["case"]),
        "PROTECTION_ANCHOR",
    )
    history = _previous(work, row["source"]) if row["source"]["scope"]["slot"] == 1 else {}
    _require(digest_v1(_build(work, history, row)) == trusted, "PROTECTION_READBACK")
    return row


def _receiver(before, after):
    """R07 keeps actual confirmation separate from the counterfactual classification."""
    a, b = before["response"], after["response"]
    comparable = (
        a["bounds_ns"] is not None
        and a["bounds_ns"] == b["bounds_ns"]
        and "UNKNOWN" not in (a["timing"], b["timing"])
    )
    return dict(
        before=a,
        after=b,
        timing_comparable=comparable,
        missed_deadline=b["timing"] == "TOO_LATE" if b["timing"] != "UNKNOWN" else None,
    )


def reconcile(root, assignments, *, trusted, reports, pins, as_of_ns):
    """R01/R08 audit against independent expected windows, including absent and aborted runs.

    Each assignment is a separately pinned 03a plan plus the 03b calendar. Reports are
    separately retained 03b assessments. No decision or exit is required for coverage.
    """
    _require(
        audit.stamp(as_of_ns)
        and assignments
        and audit.digest(assignments) == trusted
        and reports.keys() == pins.keys() <= assignments.keys(),
        "PROTECTION_ROSTER",
    )
    gaps = []
    cases = {}
    for session, entry in assignments.items():
        calendar = entry["calendar"]
        cal = audit.read(calendar, calendar["sha256"])
        plan = audit.safety._plan(entry["plan"], cal["plan"])
        _require(
            plan["scope"]["session"] == session
            and calendar
            == audit.register(
                entry["plan"],
                plan_pin=cal["plan"],
                registered_ns=cal["registered_ns"],
                bounds=cal["bounds"],
                delivery_due_ns=cal["delivery_due_ns"],
            ),
            "PROTECTION_CALENDAR",
        )
        observed = {}
        if session in reports:
            report = audit._verified(reports[session], pins[session])
            observed = report["rows"]
            _require(
                report["scope"] == plan["scope"]
                and report["calendar"] == calendar["sha256"]
                and cal["registered_ns"] <= report["as_of_ns"] <= as_of_ns
                and set(observed) == {w["cycle"] for w in plan["windows"]},
                "PROTECTION_REPORT",
            )
        for window in plan["windows"]:
            cycle = window["cycle"]
            row = observed.get(cycle)
            if not row or not row.get("receipt"):
                gaps.append(
                    dict(
                        session=session,
                        cycle=cycle,
                        reason=row["status"] if row else "NO_REPORT",
                        overdue=as_of_ns > window["due_ns"],
                    )
                )
                continue
            case = row["case"]
            _require(case not in cases and case.split("/")[0] == session, "PROTECTION_DUPLICATE")
            work = _folder(root, case)
            pin = row.get("protection_review")
            if not pin:
                gaps.append(
                    dict(
                        session=session,
                        cycle=cycle,
                        reason="NO_REVIEW_RECEIPT",
                        overdue=cal["delivery_due_ns"] is not None
                        and as_of_ns > cal["delivery_due_ns"],
                    )
                )
                continue
            result = readback(work, trusted=pin)
            source = result["source"]
            _require(
                result["available_ns"] <= report["as_of_ns"]
                and source["review"] == row["review"]
                and source["decision"] == row["receipt"]["sample"]["decision"]
                and source["receipt"] == digest_v1(row["receipt"])
                and source["review"]["replay_correctness"] == row["classification"]
                and source["question"] == row["question"],
                "PROTECTION_CUSTODY",
            )
            cases[case] = (session, cycle, row, result)
    tasks = {}
    for case, (session, cycle, row, result) in cases.items():
        ticket = result["ticket"]
        if not ticket:
            continue
        first = row["receipt"]["prior_case"]
        key = ticket["key"]
        _require(key not in tasks, "PROTECTION_DUPLICATE")
        record = dict(case=case, route=ticket["route"], status="MISSING_ORIGIN")
        tasks[key] = record
        if first not in cases:
            continue
        origin, index, _, _ = cases[first]
        pair = audit.follow_up(
            reports[origin],
            reports[session],
            first_pin=pins[origin],
            later_pin=pins[session],
            first_cycle=index,
            later_cycle=cycle,
        )
        if pair["body"]["status"] != "REPLAY_COMPARED":
            record["status"] = pair["body"]["status"]
            continue
        receipt = audit.delivery(
            pair,
            pair_pin=pair["sha256"],
            root=_safe(_folder(root, case), "protection-review"),
            pointer=ticket["pointer"],
            pointer_pin=audit.digest(ticket["pointer"]),
            as_of_ns=as_of_ns,
        )["body"]
        _require(
            receipt["key"] == key and digest_v1(receipt["task"]) == ticket["proof"],
            "PROTECTION_DELIVERY",
        )
        record.update(
            status="AWAITING_RECHECK",
            issued_in_time=receipt["issued_in_time"],
            prior=first,
            action=ticket["action"],
        )
    for case, (session, cycle, row, result) in cases.items():
        for answer in result["answers"]:
            key = answer["task"]
            if key not in tasks:
                gaps.append(dict(session=session, cycle=cycle, reason="MISSING_TASK", task=key))
                continue
            task = tasks[key]
            if answer["status"] != "RECHECKED_REPLAY" or task["status"] != "AWAITING_RECHECK":
                continue
            old_session, _, old, prior = cases[task["case"]]
            a, b = reports[old_session]["body"], reports[session]["body"]
            _require(
                answer["parent"] == digest_v1(prior)
                and prior["available_ns"] < result["source"]["start_ns"],
                "PROTECTION_SEQUENCE",
            )
            if (
                any(
                    a["scope"][k] != b["scope"][k]
                    for k in (
                        "account",
                        "price_unit",
                        "policy",
                        "native",
                        "instrument",
                        "lane",
                        "revision",
                    )
                )
                or old["contracts"] != row["contracts"]
                or old["reference"]["factors"] != row["reference"]["factors"]
            ):
                task["status"] = "DIFFERENT_EXPOSURE_OR_CAUSE"
                continue
            task.update(
                status="VERIFIED_RECHECK",
                reader=case,
                comparison=answer["comparison"],
                receiver=_receiver(old, row),
                original_correctness="UNKNOWN",
            )
    return audit.sealed(
        dict(
            schema=VERSION,
            roster=trusted,
            report_pins=pins,
            as_of_ns=as_of_ns,
            gaps=gaps,
            tasks=tasks,
            **FLAGS,
        )
    )
