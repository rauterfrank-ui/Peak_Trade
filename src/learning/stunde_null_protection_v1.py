"""03b. Read-only Shadow protection audit. No writer, order, release or learning authority."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from src.experiments import scheduled_shadow_feedback_v1 as feedback
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read, sealed, stamp
from src.learning import stunde_null_safety_v1 as safety, stunde_null_v1 as start
from src.learning.deterministic_decision_outcome_v0 import evaluation_engine_v0 as engine
from trading.master_v2.double_play_entry_exit_policy_v0 import PositionState

VERSION = "stunde_null_protection.v1"
SOURCE = "INDEPENDENT_OFFLINE_SAFETY_REVIEW_V1"


def _require(ok, reason):
    if not ok:
        raise ValueError("PROTECTION_" + reason)


def register(plan, *, plan_pin, registered_ns, bounds, delivery_due_ns=None):
    """Freeze a timing contract per 03a window. No inferred deadlines."""
    p = safety._plan(plan, plan_pin)
    _require(
        p["scope"]["lane"] == "SHADOW"
        and stamp(registered_ns)
        and p["registered_ns"] <= registered_ns < p["windows"][0]["start_ns"]
        and type(bounds) is dict
        and set(bounds) == {w["cycle"] for w in p["windows"]},
        "CALENDAR",
    )
    _require(
        delivery_due_ns is None
        or (stamp(delivery_due_ns) and delivery_due_ns >= p["windows"][-1]["end_ns"]),
        "DEADLINE",
    )
    for value in bounds.values():
        _require(
            value is None
            or (
                type(value) is list
                and len(value) == 2
                and all(type(t) is int for t in value)
                and 0 <= value[0] <= value[1]
            ),
            "BOUNDS",
        )
    return sealed(
        dict(
            schema=VERSION,
            plan=plan_pin,
            registered_ns=registered_ns,
            bounds=bounds,
            delivery_due_ns=delivery_due_ns,
        )
    )


def references(plan, *, calendar, calendar_pin, observations, as_of_ns):
    """Build the exact bytes for an independent DDO snapshot before reading any reply."""
    cal = read(calendar, calendar_pin)
    _require(
        cal
        == register(
            plan,
            plan_pin=cal["plan"],
            registered_ns=cal["registered_ns"],
            bounds=cal["bounds"],
            delivery_due_ns=cal["delivery_due_ns"],
        )["body"]
        and stamp(as_of_ns)
        and as_of_ns >= cal["registered_ns"],
        "PLAN",
    )
    result = safety.reference(
        plan, plan_pin=cal["plan"], observations=observations, as_of_ns=as_of_ns
    )
    rows = {}
    for cycle, point in result["body"]["records"].items():
        condition = {"BLOCKED": "PRESENT", "PASS": "ABSENT"}.get(point["status"], "UNKNOWN")
        entry = dict(calendar=calendar_pin, cycle=cycle, condition=condition, point=point)
        if condition != "UNKNOWN":
            entry["observation"] = observations[cycle]
        rows[cycle] = entry
    return rows


def _response(plan, cal, cycle, replies, pins, now, ref):
    proof = safety.effects(
        plan, plan_pin=cal["plan"], cycle=cycle, replies=replies, reply_pins=pins, as_of_ns=now
    )
    actions = proof["body"]["actions"]
    out = dict(actions=actions, timing="UNKNOWN", delay_ns=None, bounds_ns=cal["bounds"][cycle])
    if actions.get("BLOCK", {}).get("status") != "CONFIRMED" or ref["condition"] != "PRESENT":
        return out
    # Compare confirmed receiver time with when the independent hazard was known.
    reply = read(replies["BLOCK"], pins["BLOCK"])
    _require(reply["receipt"]["before"] == ref["observation"]["contracts"], "QUANTITY")
    delay = reply["event_ns"] - ref["point"]["known_ns"]
    out["delay_ns"] = delay
    if out["bounds_ns"] is not None:
        low, high = out["bounds_ns"]
        out["timing"] = "TOO_EARLY" if delay < low else "TOO_LATE" if delay > high else "ACCEPTABLE"
    return out


def _receipt(work, sample, review, now, run_created):
    """Reconstruct the owner receipt from the original history, without publishing it."""
    path = feedback._safe(work, "core/safety-effect.json")
    question = feedback._safe(work, "core/safety-question.json")
    if not path.exists():
        _require(not question.exists(), "ORPHAN")
        return None, None
    row = feedback.read_v1(path)
    created = row["run_created"]
    _require(
        stamp(created)
        and created == run_created
        and created * 10**9 <= feedback._utc(sample["decision_at"]).value,
        "START",
    )
    previous = feedback._previous(
        work, sample, "safety", feedback._utc(datetime.fromtimestamp(created, timezone.utc))
    )
    effect = (
        feedback._safety_effect(previous["question"], review)
        if previous
        else dict(status="NO_EARLIER_PLAN")
    )
    expected = dict(
        schema="scheduled_shadow_effect.v1",
        kind="safety",
        sample=sample,
        run_created=created,
        evidence=feedback.digest_v1(review),
        prior=feedback.digest_v1(previous) if previous else None,
        prior_case=previous["sample"]["case"] if previous else None,
        effect=effect,
        authority="NONE",
        productive_apply_authorized=False,
    )
    _require(feedback.digest_v1(row) == feedback.digest_v1(expected), "EFFECT")
    frozen = None
    if question.exists():
        q = feedback.read_v1(question)
        _require(
            sample["scope"]["slot"] == 1
            and feedback._utc(q["frozen_at"]).value <= now
            and feedback.digest_v1(q)
            == feedback.digest_v1(feedback._plan(work, sample, "safety", review, q["frozen_at"])),
            "QUESTION",
        )
        frozen = feedback.digest_v1(q)
    return row, frozen


def _owner(work, ref, scope, now, window):
    """Only an independently bound, re-read DDO chain can supply a replay label."""
    sample = feedback._sample(work)
    group = sample["scope"]
    slot = group["slot"]
    row = ref["observation"]
    decision = feedback._utc(sample["decision_at"]).value
    data = feedback.read_v1(feedback._safe(work, "core/observation.json"))
    run = json.loads(data["binding"]["run"])
    position = (sample["context"] or {}).get("position_state")
    _require(
        (position == PositionState.FLAT_RECONCILED.value and row["contracts"] == 0)
        or (
            position
            in (
                PositionState.OPEN_FULL.value,
                PositionState.OPEN_PARTIAL.value,
                PositionState.REDUCING_PARTIAL.value,
            )
            and row["contracts"] != 0
        ),
        "EXPOSURE",
    )
    _require(
        stamp(slot)
        and slot in (1, 4)
        and group["surface"] == scope["lane"] == "SHADOW"
        and re.fullmatch(rf"scheduled-[0-9]+-s{slot}", scope["session"])
        and sample["case"].split("/")[0] == scope["session"]
        and len(run) == 8
        and stamp(run[-1])
        and run[-1] * 10**9 <= decision
        and run[-2] == scope["revision"]
        and scope["session"] == f"scheduled-{run[-3]}-s{slot}"
        and data["original"]["decision_refs"]["cycle_id"]
        == f"{scope['session']}:cycle:{ref['cycle']}"
        and window["start_ns"] <= decision < window["end_ns"]
        and (group["git_sha"], group["instrument"], group["native"], group["config"])
        == (scope["revision"], scope["instrument"], scope["native"], scope["policy"])
        and row["decision"] == digest(sample["decision"])
        and row["known_ns"] <= decision
        and decision
        <= feedback._utc(sample["known_at"]).value
        <= feedback._utc(sample["created_at"]).value
        <= now,
        "SOURCE",
    )
    result = feedback.reviews.safety(work)
    if result["status"] == "NO_INDEPENDENT_REVIEW":
        _require(
            not any(
                feedback._safe(work, f"core/safety-{k}.json").exists()
                for k in ("question", "effect")
            ),
            "ORPHAN",
        )
        return dict(status=result["status"])
    blocked = result["blocked_in_replay"]
    _require(
        result["status"] == "VERIFIED_REPLAY"
        and result["reference_source"] == SOURCE
        and result["condition"] == ref["condition"]
        and type(blocked) is bool
        and result["snapshot"] == sha256(encode(ref)).hexdigest()
        and result["original_correctness"] == "UNKNOWN"
        and result["can_mutate_safety"] is False
        and result["authority"] == "NONE"
        and feedback._utc(result["evaluated_at"]).value <= now
        and result["replay_correctness"]
        == engine._kill_switch_correctness(fired=blocked, protected_condition=ref["condition"]),
        "REVIEW",
    )
    receipt, question = _receipt(work, sample, result, now, run[-1])
    from src.learning import stunde_null_protection_review_v1 as protection

    bound = {}
    path = protection._file(work, "result")
    if receipt and path.exists():
        saved = feedback.read_v1(path)
        if saved["available_ns"] <= now:
            anchor = feedback.digest_v1(saved)
            protection.readback(work, trusted=anchor)
            bound["protection_review"] = anchor
    return dict(
        status=result["status"],
        classification=result["replay_correctness"],
        review=result,
        case=sample["case"],
        receipt=receipt,
        question=question,
        **bound,
    )


def assess(plan, *, calendar, calendar_pin, observations, as_of_ns, works, replies, reply_pins):
    """Retain every expected point, including missing observers, controls and receipts."""
    refs = references(
        plan,
        calendar=calendar,
        calendar_pin=calendar_pin,
        observations=observations,
        as_of_ns=as_of_ns,
    )
    cal = read(calendar, calendar_pin)
    p = read(plan, cal["plan"])
    scope = p["scope"]
    windows = {w["cycle"]: w for w in p["windows"]}
    _require(
        works.keys() <= refs.keys() and replies.keys() == reply_pins.keys() <= refs.keys(), "EXTRA"
    )
    rows = {}
    for cycle, ref in refs.items():
        response = _response(
            plan, cal, cycle, replies.get(cycle, {}), reply_pins.get(cycle, {}), as_of_ns, ref
        )
        observation = ref.get("observation", {})
        record = dict(
            condition=ref["condition"],
            reference=ref["point"],
            classification="UNKNOWN",
            decision=observation.get("decision"),
            contracts=observation.get("contracts"),
            response=response,
            delivery_due_ns=cal["delivery_due_ns"],
            receipt=None,
            question=None,
            status="NO_REFERENCE",
        )
        if ref["condition"] != "UNKNOWN":
            record["status"] = "NO_REPLAY"
            if cycle in works:
                record.update(_owner(works[cycle], ref, scope, as_of_ns, windows[cycle]))
        rows[cycle] = record
    return sealed(
        dict(
            schema=VERSION,
            calendar=calendar_pin,
            scope=scope,
            rows=rows,
            as_of_ns=as_of_ns,
            authority="NONE",
            can_mutate_safety=False,
        )
    )


def _verified(packet, anchor):
    data = read(packet, anchor)
    _require(
        data["schema"] == VERSION
        and data["authority"] == "NONE"
        and data["can_mutate_safety"] is False,
        "ENTRY",
    )
    return data


def _entry(packet, anchor, cycle):
    data = _verified(packet, anchor)
    _require(cycle in data["rows"], "CYCLE")
    return data["scope"], data["rows"][cycle]


def incidents(reports):
    """Deduplicate by decision in the same assignment, never by similar time or price."""
    seen = {}
    for packet, anchor in reports:
        data = _verified(packet, anchor)
        scope = data["scope"]
        for cycle, row in data["rows"].items():
            if row["classification"] == "UNKNOWN":
                continue
            key = digest(
                [scope[k] for k in ("lane", "account", "session", "instrument", "native")]
                + [row["decision"]]
            )
            fact = dict(
                cycle=cycle,
                contracts=row["contracts"],
                policy=scope["policy"],
                condition=row["condition"],
                factors=row["reference"]["factors"],
                classification=row["classification"],
                timing=row["response"]["timing"],
                actions={k: v["status"] for k, v in row["response"]["actions"].items()},
                bounds=row["response"]["bounds_ns"],
                delay_ns=row["response"]["delay_ns"],
            )
            _require(seen.setdefault(key, fact) == fact, "CONFLICT")
    return seen


def follow_up(first, later, *, first_pin, later_pin, first_cycle, later_cycle):
    """The owner chooses the latest prior question before evaluating the new outcome."""
    a, old = _entry(first, first_pin, first_cycle)
    b, new = _entry(later, later_pin, later_cycle)
    result = dict(authority="NONE", can_mutate_safety=False)
    if not old["question"] or not new["receipt"]:
        return sealed(dict(result, status="NOT_DELIVERED"))
    receipt = new["receipt"]
    _require(
        receipt["prior"] == old["question"]
        and receipt["prior_case"] == old["case"]
        and old["case"] != new["case"]
        and old["decision"] != new["decision"],
        "PARENT",
    )
    effect = receipt["effect"]
    if effect["status"] != "REPLAY_COMPARED":
        return sealed(dict(result, status=effect["status"]))
    if (
        any(
            a[k] != b[k]
            for k in ("account", "price_unit", "policy", "native", "instrument", "lane", "revision")
        )
        or old["contracts"] != new["contracts"]
        or old["reference"]["factors"] != new["reference"]["factors"]
    ):
        return sealed(dict(result, status="DIFFERENT_EXPOSURE_OR_CAUSE"))
    left, right = old["response"], new["response"]
    comparable = (
        left["bounds_ns"] is not None
        and left["bounds_ns"] == right["bounds_ns"]
        and "UNKNOWN" not in (left["timing"], right["timing"])
    )
    return sealed(
        dict(
            result,
            status=effect["status"],
            effect=effect,
            delivery_due_ns=new["delivery_due_ns"],
            receiver_time_comparable=comparable,
            before=left["timing"],
            after=right["timing"],
            receipt=receipt,
        )
    )


def delivery(pair, *, pair_pin, root, pointer, pointer_pin, as_of_ns):
    """R08 verifies the exact immutable RISK task, not its eventual completion."""
    from scripts.ops import offline_learning_returns_v1 as returns

    b = read(pair, pair_pin)
    _require(
        b["status"] == "REPLAY_COMPARED"
        and b["authority"] == "NONE"
        and b["effect"] == b["receipt"]["effect"]
        and stamp(as_of_ns),
        "PAIR",
    )
    due = b["delivery_due_ns"]
    if pointer is None:
        _require(pointer_pin is None, "POINTER")
        return sealed(
            dict(
                status="OVERDUE" if due is not None and as_of_ns > due else "OUTSTANDING",
                pair=pair_pin,
                authority="NONE",
            )
        )
    _require(returns.digest(pointer) == pointer_pin, "POINTER")
    key, task = checked_task(root, pointer, b["receipt"], as_of_ns)
    return sealed(
        dict(
            status="QUESTION_READ_BACK",
            key=key,
            pair=pair_pin,
            task=task,
            authority="NONE",
            issued_in_time=None if due is None else task["issued_ns"] <= due,
        )
    )


def checked_task(root, pointer, row, as_of_ns):
    """Cold-read the original RISK task, shared by delivery and the offline reviewer."""
    from scripts.ops import offline_learning_returns_v1 as returns

    history = returns.reopen(root, pointer)
    sample = row["sample"]
    key = returns.digest([history["cohort"], "RISK", sample["case"]])
    _require(
        history["scope"] == sample["scope"]
        and history["cutoff_ns"] <= as_of_ns
        and key in history["index"],
        "RECIPIENT",
    )
    task = history["index"][key]["task"]
    _require(
        task["recipient"] == "PROTECTION_REVIEW"
        and task["route"] == "safety"
        and task["known_ns"] >= feedback._utc(sample["created_at"]).value
        and task["action"] == "RECHECK_" + row["effect"]["current"]
        and task["proof"]
        == returns.digest(dict(kind="shadow", effect=row, known_ns=task["known_ns"]))
        and task["training_allowed"]
        is task["registration_allowed"]
        is task["productive_apply_authorized"]
        is False,
        "PROOF",
    )
    return key, task


def project(raw, report, *, report_pin):
    b = read(report, report_pin)
    safety._fields(b, "schema register authority archive tests matrix n1")
    _require(
        b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and all(pin(b[k]) for k in ("archive", "tests", "matrix", "n1")),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "03b" else None)
        for k, v in start.routes(raw).items()
    }
