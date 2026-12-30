"""Prospective five-role delivery. Only the prepared offline copy may receive evidence."""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from src.learning import stunde_null_schedule_v1 as s

h = s.bridge
_check = s._check
_slots = (1, 4, 2, 5)
_NS = s.master.replies.NS
_ns = s.master.candidate._ns


@dataclass(frozen=True)
class FiveRoles:
    """A public 07a source and two external boundaries, keyed by immutable task digest.

    accept(task) returns the consumed digest or None. It must be idempotent.
    reply(task) returns (sealed response, independently retained pin) or None.
    Neither endpoint is a slot starter or an authorization issuer.
    """

    source: object
    accept: Callable
    reply: Callable


def bind_task(task, run, slot, binding, *, veto):
    """For the offline reader, before STARTING. No journal change or launch here."""
    intake = s._guard(veto)
    db = s._receiver(intake)
    _check(
        type(slot) is int and slot in _slots and db.job(run, slot)["state"] == "PREPARING",
        "ROLE_START",
    )
    body = s.read(task, task["sha256"])
    root = h._safe(db.root, f"s4-roles/{run.id}")
    dispatch = s.read_v1(h._safe(root, "dispatch.json"))
    ack = s.read_v1(h._safe(root, f"accepted-{slot}.json"))
    view = body["view"]
    scope = dispatch["question"]["scope"]
    cfg = binding["config"]
    _check(
        body == dict(dispatch, dispatch=s.dg(dispatch), view=view)
        and dispatch["run"] == run.identity()
        and dispatch["attempt"] == run.attempt
        and view["slot"] == slot
        and view["session"] == run.session(slot)
        and view["case"] == dispatch["public"]["case"]
        and ack["task"] == task["sha256"]
        and dispatch["issued_ns"] <= ack["accepted_ns"] <= _clock()
        and cfg["session_id"] == run.session(slot)
        and cfg["lane"] == f"LANE_{slot}"
        and cfg["surface"] == s.journal.SURFACES[slot]
        and cfg["authority"] == "NONE"
        and cfg["canonical_instrument_id"] == scope["instrument"]
        and cfg["native_instrument_id"] == scope["native"]
        and "schedule_task" not in binding,
        "ROLE_BINDING",
    )
    result = dict(binding, schedule_task=task["sha256"])
    name = f"bound-{slot}.json"
    path = h._safe(root, name)
    bound_ns = s.read_v1(path)["bound_ns"] if path.exists() else _clock()
    _check(ack["accepted_ns"] <= bound_ns <= _clock(), "ROLE_CLOCK")
    _save(root, name, dict(binding=s.dg(result), bound_ns=bound_ns), veto)
    return result


def _save(root, name, body, veto):
    path = h._safe(root, name)
    s._guard(veto)
    s.publish_v1(path, body)
    _check(s.read_v1(path) == body, "ROLE_CHANGED")
    s._guard(veto)
    return s.dg(body)


def _clock():
    return h._now().value


def _issue(root, group, task, veto):
    """Retry the same delivery after interruption, never reissue a confirmed one."""
    role = task["body"]["view"]
    name = f"accepted-{role['slot']}.json"
    path = h._safe(root, name)
    if path.exists():
        at = s.read_v1(path)["accepted_ns"]
    else:
        _check(not h._safe(root, f"bound-{role['slot']}.json").exists(), "ROLE_ACK_LOST")
        s._guard(veto)
        accepted = group.accept(deepcopy(task))
        s._guard(veto)
        if accepted is None:
            return None
        _check(accepted == task["sha256"], "WRONG_CONSUMER")
        at = _clock()
    _check(task["body"]["issued_ns"] <= at <= _clock(), "ROLE_CLOCK")
    _save(root, name, dict(task=task["sha256"], accepted_ns=at), veto)
    return at


def _select(intake, run, slot, row, cutoff, last):
    """Check all closed episodes. Order by original decision time, never by outcome."""
    review = intake.review
    if slot in (1, 4):
        _check(
            row["status"] in ("O4_PENDING", "O4_DUE_UNVERIFIED")
            and row["review_key"]
            == review._review_key(run, slot, row["decision_ref"], "MARK_LOG_RETURN", "O4:2:PT1H")
            and cutoff <= _ns(row["decision_at"]) <= last,
            "SHADOW_RETURN",
        )
        return row, row, [row["review_key"]]
    _check(row["status"] == "CLOSED_EPISODES_FOR_REVIEW", "PAPER_RETURN")
    # Read the complete native archive including both fills, costs and the open successor.
    base, _ = intake._research_paths()
    original = review._paper(
        base / "receiver" / run.session(slot),
        dict(
            lane=f"LANE_{slot}",
            canonical_instrument_id=row["instrument"],
            native_instrument_id=row["native"],
        ),
        run,
        slot,
        "WINDOW_ENDED_OCCUPIED",
    )
    _check(all(row[k] == v for k, v in original.items()), "PAPER_ARCHIVE")
    episodes = sorted(row["episodes"], key=lambda x: (_ns(x["decision_at"]), x["review_key"]))
    keys = [x["review_key"] for x in episodes]
    _check(
        episodes
        and len(set(keys)) == len(keys)
        and all(
            cutoff <= _ns(x["decision_at"]) <= _ns(x["close_at"]) <= last
            and x["review_key"]
            == review._review_key(run, slot, x["episode"], row["metric"], row["horizon"])
            for x in episodes
        ),
        "PAPER_SCOPE",
    )
    return dict(row, episodes=episodes[:1]), episodes[0], keys


def _outcome(intake, run, slot, item, root, bound):
    """Reconstruct the native scalar in its original unit, never pool cash and log returns."""
    from scripts.ops import scheduled_learning_research_v1 as owner

    if slot in (1, 4):
        from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence

        session = intake._research_paths()[0] / "receiver" / run.session(slot)
        evidence = shadow_evidence(session, slot, manifest_digest=item["manifest_digest"])
        receipt = owner._read_shadow_outcome_receipt(intake.review._regular(root / "outcome.json"))
        records, bundle, fixture = intake.shadow._original_records(
            evidence, receipt["shadow_decision"]
        )
        _check(not fixture, "FIXTURE")
        _, outcome = owner.core.shadow_observation(bound, records, bundle, receipt)
    else:
        session = intake._research_paths()[0] / "receiver" / run.session(slot)
        measurement = intake.review.read_paper_episode_outcome_v1(
            session,
            item["episode"],
            expected_lane_id=f"LANE_{slot}",
            include_decision_evidence=True,
        )
        _, outcome = owner.core.paper_observation(bound, measurement, intake.paper)
        _check(
            outcome["currency"] == item["currency"]
            and {"realized_pnl", "fees", "funding_pnl", "slippage_already_reflected_in_fill_prices"}
            <= outcome.keys(),
            "PAPER_COSTS",
        )
    return outcome


def _consume(intake, run, task, row, receipt, accepted, veto):
    view = task["body"]["view"]
    slot = view["slot"]
    scope = task["body"]["question"]["scope"]
    _check(
        row["session"] == view["session"]
        and row["surface"] == view["surface"]
        and row["instrument"] == scope["instrument"]
        and row["native"] == scope["native"]
        and row["job_state"] == "RETURNED"
        and s.pin(row["initial_selection"])
        and row["policy"] == intake.gate.TEST_SOURCE_EXCLUDED,
        "ROLE_ORIGIN",
    )
    selected, item, keys = _select(
        intake, run, slot, row, max(accepted, receipt["known_ns"]), receipt["last_ns"]
    )
    _check(s.pin(item["review_key"]), "ROLE_KEY")
    if slot in (1, 4) and _clock() < _ns(item["measurement_end"]):
        return None
    s._guard(veto)
    (admission,) = intake._slot(run, slot, selected)
    s._guard(veto)
    _check(admission["status"] == "ADMITTED_OFFLINE_ONLY", "ROLE_ADMISSION")
    path = intake._case_path(run, slot, item) / "admitted.json"
    packet = s.read_v1(intake.review._regular(path))
    bound = packet["binding"]
    learned = packet["learning_evidence"]
    _check(
        bound["run"] == run.identity()
        and bound["slot"] == slot
        and all(
            bound[k] == row[k]
            for k in ("native", "instrument", "initial_selection", "session", "surface")
        )
        and bound["review_key"] == item["review_key"] == admission["review_key"]
        and bound["measurement"]["decision_at"] == item["decision_at"]
        and _ns(item["decision_at"])
        <= _ns(bound["observed_at"])
        <= _ns(bound["known_at"])
        <= _clock()
        and packet["authority"] == bound["authority"] == "NONE"
        and learned["content_hash"] == admission["evidence_digest"]
        and learned["outcome_scalar_kind"] == ("LOG_RETURN" if slot in (1, 4) else row["metric"]),
        "ROLE_READBACK",
    )
    return selected, dict(
        keys=keys,
        selected=item["review_key"],
        admission=s.dg(packet),
        evidence=learned["content_hash"],
        decision=bound["decision"],
        source=bound["source_digest"],
        unit=learned["outcome_scalar_kind"],
        outcome=_outcome(intake, run, slot, item, path.parent, bound),
        selection=bound["initial_selection"],
        decision_at=item["decision_at"],
        known=bound["known_at"],
        observed=bound["observed_at"],
    )


def collect(group, run, design, signal, db, veto, receipt_for, *, verify_returns=None):
    """Dispatch before decisions. Preserve partial progress and rebuild every receipt on resume."""
    intake = s._guard(veto)
    d = design["body"]
    root = h._safe(db.root, f"s4-roles/{run.id}")
    bundle = group.source.public_bundle(run)
    s._guard(veto)
    shared = bundle["body"]["shared"]["body"]
    question = shared["question"]
    scope = question["scope"]
    path = h._safe(root, "dispatch.json")
    issued = s.read_v1(path)["issued_ns"] if path.exists() else _clock()
    _check(
        signal["receipt"]["body"]["received_ns"] <= issued
        and run.created * _NS <= shared["known_ns"] < shared["cutoff_ns"] <= issued <= _clock()
        and shared["receipt"]
        == s.dg(
            dict(
                input=dict(question=question, known_ns=shared["known_ns"]),
                cutoff_ns=shared["cutoff_ns"],
            )
        )
        and shared["comparison"] == d["criteria"]["comparison"]
        and s.pin(scope["selection"])
        and bundle["body"]["mode"] == "LEARNING",
        "PUBLIC_ROLE",
    )
    roles = s.master.roles._roles(
        bundle,
        bundle["sha256"],
        run,
        dict(
            native=d["native"],
            instrument=d["instrument"],
            slot=d["slot"],
            surface=s.journal.SURFACES[d["slot"]],
            git_sha=run.sha,
        ),
        issued,
    )
    views = {v["slot"]: v for v in roles}
    dispatch = dict(
        schema="schedule_roles.v1",
        run=run.identity(),
        attempt=run.attempt,
        design=design["sha256"],
        signal=signal["receipt"]["sha256"],
        issued_ns=issued,
        bundle=bundle["sha256"],
        question=question,
        public=views[3],
        public_receipt=shared["receipt"],
        cutoff_ns=shared["cutoff_ns"],
        comparison=shared["comparison"],
        policy="FIRST_DECISION_THEN_REVIEW_KEY",
        authority="NONE",
    )
    if "public_link" in signal:
        # Bind every role and its eventual return to the same calendar handoff.
        pin = signal["public_link"]["sha256"]
        link = s.read(signal["public_link"], pin)
        _check(
            link["bundle"] == dispatch["bundle"]
            and link["plan"] == shared["plan"]
            and link["receipt"] == dispatch["public_receipt"]
            and link["cutoff_ns"] <= link["linked_ns"] <= issued,
            "PUBLIC_HANDOFF",
        )
        dispatch["public_link"] = pin
    if not path.exists():
        _check(
            not root.exists() and not h._safe(db.root, f"s4-cycles/{run.id}.json").exists(),
            "ROLE_ORPHAN",
        )
        _check(all(db.job(run, i)["state"] in ("QUEUED", "PREPARING") for i in _slots), "ROLE_LATE")
    parent = _save(root, "dispatch.json", dispatch, veto)
    tasks = {slot: s.sealed(dict(dispatch, dispatch=parent, view=views[slot])) for slot in _slots}
    acks = {slot: _issue(root, group, task, veto) for slot, task in tasks.items()}
    returns = {}
    pending = {}
    receipts = []
    rows = {}
    for slot, task in tasks.items():
        s._guard(veto)
        receipt = receipt_for(db, run, slot)
        file = f"return-{slot}.json"
        saved = h._safe(root, file).exists()
        if receipt is None or acks[slot] is None:
            state = db.job(run, slot)["state"]
            _check(not saved and state in ("QUEUED", "PREPARING", "STARTING"), "ROLE_JOB")
            pending[slot] = state if acks[slot] is not None else "WAIT_CONSUMER"
            continue
        _check(
            signal["receipt"]["body"]["received_ns"]
            <= receipt["known_ns"]
            < (run.created + s.journal.RECEIVER_MAX_AGE_S) * _NS,
            "ROLE_DEADLINE",
        )
        if receipt["last_ns"] > (_clock() // _NS) * _NS:
            pending[slot] = "WAIT_JOURNAL"
            continue
        job = db.job(run, slot)
        binding = json.loads(job["binding"] or "{}")
        bound = s.read_v1(h._safe(root, f"bound-{slot}.json"))
        _check(
            bound["binding"] == s.dg(binding)
            and acks[slot] <= bound["bound_ns"] <= receipt["last_ns"],
            "ROLE_BINDING_CHANGED",
        )
        _check(
            binding.get("schedule_task") == task["sha256"]
            and job["reason"]
            == ("SHADOW_BUNDLE_VERIFIED" if slot in (1, 4) else "WINDOW_ENDED_OCCUPIED"),
            "ROLE_JOB_BINDING",
        )
        response = group.reply(deepcopy(task))
        s._guard(veto)
        if response is None:
            _check(not saved, "MISSING_ROLE_RETURN")
            pending[slot] = "WAIT_EPISODE"
            continue
        packet, pin = deepcopy(response)
        data = s.read(packet, pin)
        _check(data == dict(task=task["sha256"], row=data["row"], authority="NONE"), "ROLE_PARENT")
        _check(
            binding["config"]["n5_source"]["selection_digest"] == data["row"]["initial_selection"],
            "SELECTION",
        )
        result = _consume(intake, run, task, data["row"], receipt, bound["bound_ns"], veto)
        if result is None:
            _check(not saved, "ROLE_CLOCK")
            pending[slot] = "O4_PENDING"
            continue
        selected, answer = result
        rows[slot] = selected
        receipts.append(receipt)
        returns[str(slot)] = dict(
            task=task["sha256"],
            accepted_ns=acks[slot],
            bound=bound,
            reply=pin,
            journal=receipt["evidence"],
            **answer,
        )
        _save(root, file, returns[str(slot)], veto)
    if pending:
        _check(not h._safe(root, "complete.json").exists(), "ROLE_REGRESSION")
        return dict(status="WAIT_ROLES", pending=pending, received=list(rows), **h.LIMITS)
    _check(
        all(
            len({r[key] for r in returns.values()}) == 4
            for key in ("selected", "admission", "evidence", "source")
        ),
        "ROLE_DUPLICATE",
    )
    _check(receipts == [receipt_for(db, run, i) for i in _slots], "ROLE_JOURNAL")
    complete = dict(dispatch=parent, public=shared["receipt"], returns=returns, authority="NONE")
    if verify_returns is not None:
        _check(verify_returns(deepcopy(complete)) == s.dg(complete), "ROLE_CONFIRMATION")
    _save(root, "complete.json", complete, veto)
    return dict(
        status="ROLES_RECEIVED",
        row=rows[d["slot"]],
        bundle=bundle,
        receipts=receipts,
        complete=complete,
        root=root,
    )


def confirm(cohort, db, run, receipt_for):
    root = cohort["root"]
    complete = cohort["complete"]
    _check(
        s.read_v1(h._safe(root, "complete.json")) == complete
        and s.dg(s.read_v1(h._safe(root, "dispatch.json"))) == complete["dispatch"]
        and all(
            s.read_v1(h._safe(root, f"bound-{slot}.json")) == value["bound"]
            and s.read_v1(h._safe(root, f"return-{slot}.json")) == value
            and s.read_v1(h._safe(root, f"accepted-{slot}.json"))
            == dict(task=value["task"], accepted_ns=value["accepted_ns"])
            for slot, value in complete["returns"].items()
        )
        and cohort["receipts"] == [receipt_for(db, run, i) for i in _slots],
        "ROLE_CHANGED",
    )
