"""One transition per closed research head. A request can never authorize itself."""

from pathlib import Path
from src.experiments import double_play_study_control_v1 as study
from src.experiments import double_play_study_successor_v1 as succession
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments import double_play_research_v1 as research
from src.experiments.double_play_comparison_lock_v1 import digest, read, pin
from scripts.ops.autonomy_control_v1.pruefung import Bridge
from scripts.ops.scheduled_test_slots_v1.journal import require, DURATION


def demand(report):
    result = read(report, report["sha256"])
    agenda = read(result["agenda"], result["agenda"]["sha256"])
    assessment = read(result["assessment"], result["assessment"]["sha256"])
    first = read(agenda["experiments"][0], agenda["selected"])
    require(assessment["allocation"] == agenda["allocation"], "STUDY_ALLOCATION")
    allocation = agenda["allocation"]
    table = read(result["coverage"], result["coverage"]["sha256"])
    require(
        table["study"] == result["study"] and table["plan"] == result["plan"],
        "STUDY_COVERAGE_SCOPE",
    )
    return dict(
        report=report["sha256"],
        coverage=table,
        coverage_digest=result["coverage"]["sha256"],
        holds=research.evidence.holds(result),
        selected=agenda["selected"],
        experiment=first,
        frozen_policy=agenda["frozen_policy"],
        requirements=allocation,
        needs=assessment["needs"],
        missing_exposures=result["outcomes"]["missing_exposures"],
        adverse=result["outcomes"]["adverse"],
        unobserved=result["outcomes"]["unobserved"],
        causes=result["causes"],
        authority="NONE",
    )


def feasible(draft, *, timeout=None):
    from scripts.ops.autonomy_control_v1.termine import paper_bounds
    from src.experiments import double_play_study_provenance_v3 as provenance

    duration = DURATION * 10**9
    from src.experiments import double_play_study_timing_v1 as timing
    from src.experiments.double_play_study_frame_v4 import finish_reserve

    budget = timing.contract(draft)
    reserve = finish_reserve(draft, 4, timeout) if provenance.active(draft) else 0
    for item, w in zip(draft["calendar"], draft["request"]["windows"], strict=True):
        require(
            all(
                v["end_ns"] - v["start_ns"] >= duration + max(1, reserve)
                for v in (item["shadow"], w)
            ),
            "STUDY_WINDOW_SHORT",
        )
        if budget:
            shadow = item["shadow"]
            require(
                shadow["end_ns"] - shadow["start_ns"] >= duration + reserve + budget["dispatch"],
                "STUDY_WINDOW_SHORT",
            )
        lower, upper = paper_bounds(draft, item, w, duration, timeout=timeout)
        require(lower <= upper, "STUDY_FUNDING")


def _key(base, attempt):
    return digest([base, attempt]) if attempt else base


def _current(c):
    if not (c.root / "study-v1.sqlite").exists():
        return None, None
    with study.store.reader(c.root) as db:
        return succession.pending(db, c.key)


def _expired(c, attempt, active, reason):
    """Retire an expired offer. A signed child needs independent, exact revocation."""
    child = active.get("child")
    withdrawal = None
    if child:
        order = c.directory.get("orders", child, optional=True)
        if active["event"] == "LINKED" or order is not None:
            withdrawal = c.directory.get("withdrawals", child, optional=True)
            if withdrawal is None:
                return "WAIT_WITHDRAWAL", None
            require(
                order is not None
                and withdrawal
                == dict(
                    study=c.key,
                    head=active["head"],
                    report=active["report"],
                    child=child,
                    order=digest(order),
                    round=attempt,
                    decision="REVOKE_UNREGISTERED",
                    authority="NONE",
                ),
                "STUDY_WITHDRAWAL",
            )
    with study.store.locked(c.root) as db:
        succession.require_unused(db, active, child)
        current = succession.pending(db, c.key)
        require(current == (attempt, active if child else None), "STUDY_SUCCESSION")
        event = dict(
            active,
            event="EXPIRED",
            reason=reason,
            closed_ns=study.registration.time_ns(),
            withdrawal=digest(withdrawal) if withdrawal else None,
        )
        succession.record(db, c.key, current, event)
    return "WAIT_ORIGINAL_WINDOWS", None


def follow(campaign, ack):
    """Issue a deterministic demand, then consume a separately mandated, freshly sourced draft."""
    current = campaign.key
    previous = dict(
        root=campaign.root,
        expected=ack["head"],
        trusted_program=current,
        directory=campaign.directory,
    )
    report = loop.study_research(**previous)
    decision = report["body"]["disposition"]
    request = dict(demand(report), study=current, head=ack["head"])
    if "operations" in campaign.cfg:
        from scripts.ops.autonomy_control_v1 import lieferungen

        request["deliveries"] = lieferungen.close(campaign, dict(ack, research=report))
        if "timing" in campaign.p.get("originals", {}):
            checked = lieferungen.reconcile(
                campaign, dict(ack, research=report), request["deliveries"]
            )
            if "suitability" in checked["body"]:
                request["suitability"] = checked["body"]["suitability"]
                request["balance"] = checked["body"]["balance"]
    holds = research.evidence.holds(report["body"])
    if holds:
        Bridge(campaign).request(
            "followup",
            report["sha256"],
            dict(request, hold=holds[0]),
        )
        return holds[0], None
    if decision in ("REPLICATED", "WITHDRAW_PROPOSAL"):
        return decision, None
    if "suitability" in request and request["suitability"]["result"] != "PASS":
        Bridge(campaign).request(
            "followup", request["report"], dict(request, hold="SUITABILITY_HOLD")
        )
        return "SUITABILITY_HOLD", None
    if "diagnosis" in ack:
        request["diagnosis"] = ack["diagnosis"]
    bridge = Bridge(campaign)
    needed = request["requirements"]["total"]
    if needed is None or needed > campaign.cfg["max_blocks"]:
        bridge.request("capacity", request["report"], request)
        return "CAPACITY_HOLD", None
    attempt, active = _current(campaign)
    if attempt:
        request["round"] = attempt
    key = bridge.request("followup", _key(request["report"], attempt), request)
    now = study.registration.time_ns()
    if active:
        require(active["demand"] == digest(request) and now >= active["as_of_ns"], "STUDY_DEMAND")
        if active["event"] == "REGISTERED":
            return "AUTHORIZED_CHILD", active["child"]
        if now >= active["deadline_ns"]:
            return _expired(campaign, attempt, active, "REGISTRATION_EXPIRED")
    packet = campaign.directory.get("drafts", key, optional=True)
    offer = campaign.directory.get("offers", key, optional=True)
    require(packet is None or offer is None, "STUDY_AMBIGUOUS_DRAFT")
    if packet is None and offer is None:
        require(not active, "STUDY_OFFER_MISSING")
        return "WAIT_ORIGINAL_WINDOWS", None
    source = offer if offer is not None else packet
    require(source["demand"] == digest(request), "STUDY_DEMAND")
    as_of = active["as_of_ns"] if active else now
    common = dict(
        study=current,
        head=ack["head"],
        report=request["report"],
        round=attempt,
        as_of_ns=as_of,
        source=digest(source),
        demand=digest(request),
    )
    old = campaign.p["request"]
    parent_end = old["windows"][-1]["end_ns"]
    template = source["template" if offer is not None else "draft"]
    req = template["request"]
    require(
        research.policy_id(req) == request["frozen_policy"]
        and template["source"] == campaign.p["source"],
        "STUDY_OFFER_SCOPE",
    )
    if req["issued_ns"] > as_of:
        return "WAIT_ISSUANCE", None
    if offer is not None:
        from scripts.ops.autonomy_control_v1.termine import select

        parent_ids = {
            v
            for w in [*old["windows"], *(b["shadow"] for b in campaign.p["calendar"])]
            for v in [w["data"], *w["groups"]]
        }
        draft = select(
            offer,
            needed,
            campaign.cfg.get("operations"),
            timeout=campaign.cfg.get("timeout"),
            now_ns=as_of,
            parent_end_ns=parent_end,
            parent_ids=parent_ids,
        )
        if draft is None:
            return _expired(campaign, attempt, common, "INSUFFICIENT_FRESH_PAIRS")
    else:
        draft = template
    n = len(draft["request"]["windows"])
    require(
        needed <= n <= draft["request"]["design"]["capacity"] <= campaign.cfg["max_blocks"],
        "STUDY_CAPACITY",
    )
    start = draft["calendar"][0]["shadow"]["start_ns"]
    if not research.evidence.before_start(max(as_of, parent_end), req["embargo_ns"], start):
        return _expired(campaign, attempt, common, "STALE_DRAFT")
    feasible(draft, timeout=campaign.cfg.get("timeout"))
    if "operations" in campaign.cfg:
        from scripts.ops.autonomy_control_v1.termine import calendar

        calendar(draft, campaign.cfg["operations"], timeout=campaign.cfg.get("timeout"))
        from . import eignung, quelle

        if "measurement" in campaign.p.get("originals", {}):
            study.originals.successor(campaign.p, draft)
        if quelle.enabled(campaign):
            eignung.assess_load(campaign.directory, campaign.cfg, draft)
        elif "timing" in campaign.p.get("originals", {}):
            study.originals.timing.assessment(
                campaign.directory,
                draft,
                campaign.cfg["revision"],
                study.originals.frames.transport_ns(campaign.cfg["timeout"]),
            )
    data = loop.study_prepare_followup(
        draft,
        previous=previous,
        base=campaign.directory.receiver,
        store=Path(campaign.cfg["learning_store"]),
        scope=campaign.cfg["scope"],
    )
    child = digest(data)
    deadline = start - req["embargo_ns"]
    proposal = dict(common, child=child, deadline_ns=deadline, event="SELECTED")
    if not active:
        with study.store.locked(campaign.root) as db:
            succession.require_unused(db, common, child)
            if study.registration.time_ns() >= deadline:
                succession.record(
                    db,
                    current,
                    (attempt, None),
                    dict(
                        common,
                        event="EXPIRED",
                        reason="PREPARATION_EXPIRED",
                        closed_ns=study.registration.time_ns(),
                    ),
                )
                return "WAIT_ORIGINAL_WINDOWS", None
            succession.record(db, current, (attempt, None), proposal)
        active = proposal
    require(all(active[k] == v for k, v in proposal.items() if k != "event"), "STUDY_CANDIDATE")
    if study.registration.time_ns() >= deadline:
        return _expired(campaign, attempt, active, "PROPOSAL_EXPIRED")
    bridge.request("approval", child, data)
    program = campaign.directory.get("programs", child, optional=True)
    order = campaign.directory.get("orders", child, optional=True)
    if not program or order is None:
        return "WAIT_MANDATE", None
    require(
        read(program, child) == data
        and data["research_parent"] == research.parent(campaign.p, ack["head"], report),
        "STUDY_FOLLOWUP",
    )
    require(order["study"] == child, "STUDY_ORDER")
    require(campaign.directory.get("withdrawals", child, optional=True) is None, "STUDY_WITHDRAWAL")
    if "operations" in campaign.cfg:
        from copy import copy
        from scripts.ops.autonomy_control_v1 import deckung, ressourcen

        pending = copy(campaign)
        pending.key = child
        pending.load()
        try:
            deckung.refresh(pending, study.registration.time_ns())
        except (ValueError, TypeError, KeyError, OSError):
            return "WAIT_COVERAGE", None
        if ressourcen.inspect(pending) != "OK":
            return "WAIT_RESOURCES", None
        # A mandate and resource checks may have taken time since the opening read.
        from . import quelle

        if quelle.enabled(campaign):
            lieferungen.reconcile(campaign, dict(ack, research=report), request["deliveries"])
    with study.store.locked(campaign.root) as db:
        succession.require_unused(db, common, child)
        now = study.registration.time_ns()
        require(now >= as_of, "STUDY_CLOCK_REVERSED")
        if now < deadline:
            if active["event"] == "SELECTED":
                succession.record(
                    db,
                    current,
                    (attempt, active),
                    dict(active, event="LINKED", linked_ns=now, order=digest(order)),
                )
            else:
                require(active["order"] == digest(order), "STUDY_ORDER")
            bridge.request(
                "next",
                _key(current, attempt),
                dict(child=child, head=ack["head"], report=request["report"]),
            )
            return "AUTHORIZED_CHILD", child
    return _expired(campaign, attempt, active, "MANDATE_EXPIRED")


def restore(campaign):
    """Replay the durable lineage after a crash between authorization and REGISTER."""
    from src.experiments.double_play_study_sources_v1 import raw
    import json

    seen = set()
    while True:
        key = campaign.key
        require(pin(key) and key not in seen, "STUDY_CYCLE")
        seen.add(key)
        attempt, active = _current(campaign)
        address = _key(key, attempt)
        path = Path(campaign.cfg["requests"]) / "next" / (digest([key, "next", address]) + ".json")
        if not path.exists():
            require(not active or active["event"] == "SELECTED", "STUDY_LINK_MISSING")
            return
        saved = json.loads(raw(path))
        prior = campaign.snapshot()
        require(prior and prior["step"] in ("DONE", "STOP"), "STUDY_PARENT_NOT_CLOSED")
        packet = saved["value"]
        report = loop.study_research(
            campaign.root, expected=prior["head"], trusted_program=key, directory=campaign.directory
        )
        require(
            saved
            == dict(
                study=key,
                kind="next",
                key=address,
                trust=campaign.directory.identity,
                value=dict(child=packet["child"], head=prior["head"], report=report["sha256"]),
            ),
            "STUDY_PARENT",
        )
        if "timing" in campaign.p.get("originals", {}):
            from scripts.ops.autonomy_control_v1 import lieferungen

            lieferungen.reconcile(campaign, prior)
        parent = research.parent(campaign.p, prior["head"], report)
        child = packet["child"]
        require(
            active
            and active["event"] in ("SELECTED", "LINKED", "REGISTERED")
            and active["head"] == prior["head"]
            and active["child"] == child
            and active["report"] == report["sha256"],
            "STUDY_SUCCESSION",
        )
        require(pin(child) and child not in seen, "STUDY_CYCLE")
        approval = (
            Path(campaign.cfg["requests"])
            / "approval"
            / (digest([key, "approval", child]) + ".json")
        )
        issued = json.loads(raw(approval))
        require(
            issued
            == dict(
                study=key,
                kind="approval",
                key=child,
                trust=campaign.directory.identity,
                value=read(campaign.directory.get("programs", child), child),
            )
            and campaign.directory.get("orders", child)["study"] == child,
            "STUDY_APPROVAL",
        )
        if active["event"] == "SELECTED":
            # Crash after no-replace publication but before SQL commit.
            # Only follow() can revalidate and commit this exact proposal.
            return
        require(digest(campaign.directory.get("orders", child)) == active["order"], "STUDY_ORDER")
        if active["event"] == "LINKED" and study.registration.time_ns() >= active["deadline_ns"]:
            return
        if active["event"] == "REGISTERED":
            with study.store.reader(campaign.root) as db:
                require(
                    db.execute("SELECT 1 FROM study_v1 WHERE study=? LIMIT 1", (child,)).fetchone(),
                    "STUDY_REGISTERED_MISSING",
                )
        feasible(issued["value"], timeout=campaign.cfg.get("timeout"))
        campaign.key = child
        campaign.load()
        require(
            campaign.p["research_parent"] == parent
            and len(campaign.p["request"]["windows"]) <= campaign.cfg["max_blocks"],
            "STUDY_PARENT",
        )


def note_wait(c, ack, status):
    from scripts.ops.autonomy_control_v1 import steuerung as ctl
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

    target = Path(c.cfg["requests"]) / "followup-wait.json"
    require_nonlive_write_paths_v1(target)
    body = dict(study=c.key, head=ack["head"], status=status, authority="NONE")
    if waiting(c, ack) != status:
        ctl.dump(target, body)
        require(waiting(c, ack) == status, "STUDY_WAIT_READBACK")


def waiting(c, ack):
    import json
    from scripts.ops.autonomy_control_v1 import steuerung as ctl

    target = Path(c.cfg["requests"]) / "followup-wait.json"
    if target.exists():
        body = json.loads(ctl.private(target))
        if body["study"] == c.key and body["head"] == ack["head"]:
            require(
                body["status"]
                in (
                    "SUITABILITY_HOLD",
                    "WAIT_MANDATE",
                    "WAIT_ORIGINAL_WINDOWS",
                    "WAIT_COVERAGE",
                    "WAIT_RESOURCES",
                    "WAIT_WITHDRAWAL",
                    "WAIT_ISSUANCE",
                ),
                "STUDY_WAIT_REASON",
            )
            return body["status"]
    return "AWAITING_SUCCESSOR"
