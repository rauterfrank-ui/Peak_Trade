"""One transition per closed research head. A request can never authorize itself."""

from pathlib import Path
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
    return dict(
        report=report["sha256"],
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
    reserve = draft["originals"]["finish_ns"] if provenance.active(draft) else 0
    for item, w in zip(draft["calendar"], draft["request"]["windows"], strict=True):
        require(
            all(
                v["end_ns"] - v["start_ns"] >= duration + max(1, reserve)
                for v in (item["shadow"], w)
            ),
            "STUDY_WINDOW_SHORT",
        )
        lower, upper = paper_bounds(draft, item, w, duration, timeout=timeout)
        require(lower <= upper, "STUDY_FUNDING")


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
    if decision == "REPLICATED" and report["body"]["outcomes"]["missing_exposures"]:
        # Never prolong a closed replication until the outcome looks favorable.
        Bridge(campaign).request(
            "followup",
            report["sha256"],
            dict(demand(report), study=current, head=ack["head"], hold="UNPAIRED_DIRECTIONS"),
        )
        return "UNPAIRED_DIRECTIONS", None
    if decision in ("REPLICATED", "WITHDRAW_PROPOSAL"):
        return decision, None
    request = demand(report)
    if "diagnosis" in ack:
        request["diagnosis"] = ack["diagnosis"]
    request["study"] = current
    request["head"] = ack["head"]
    bridge = Bridge(campaign)
    needed = request["requirements"]["total"]
    if needed is None or needed > campaign.cfg["max_blocks"]:
        bridge.request("capacity", request["report"], request)
        return "CAPACITY_HOLD", None
    key = bridge.request("followup", request["report"], request)
    packet = campaign.directory.get("drafts", key, optional=True)
    offer = campaign.directory.get("offers", key, optional=True)
    require(packet is None or offer is None, "STUDY_AMBIGUOUS_DRAFT")
    if packet is None and offer is None:
        return "WAIT_ORIGINAL_WINDOWS", None
    if offer is not None:
        from scripts.ops.autonomy_control_v1.termine import select

        require(offer["demand"] == digest(request), "STUDY_DEMAND")
        draft = select(
            offer, needed, campaign.cfg.get("operations"), timeout=campaign.cfg.get("timeout")
        )
        if draft is None:
            return "WAIT_ORIGINAL_WINDOWS", None
    else:
        require(packet["demand"] == digest(request), "STUDY_DEMAND")
        draft = packet["draft"]
    n = len(draft["request"]["windows"])
    require(
        needed <= n <= draft["request"]["design"]["capacity"] <= campaign.cfg["max_blocks"],
        "STUDY_CAPACITY",
    )
    # New windows must actually accommodate the regular 2h slots. Never resize a signed window.
    feasible(draft, timeout=campaign.cfg.get("timeout"))
    if "operations" in campaign.cfg:
        from scripts.ops.autonomy_control_v1.termine import calendar

        calendar(draft, campaign.cfg["operations"], timeout=campaign.cfg.get("timeout"))
    data = loop.study_prepare_followup(
        draft,
        previous=previous,
        base=campaign.directory.receiver,
        store=Path(campaign.cfg["learning_store"]),
        scope=campaign.cfg["scope"],
    )
    child = digest(data)
    from src.experiments import double_play_study_peer_v1 as peer

    # Only one proposal may own this parent, even if the signer is offline.
    peer.publish(
        bridge.folder,
        digest(["candidate", current, ack["head"]]),
        dict(child=child, demand=digest(request)),
    )
    bridge.request("approval", child, data)
    program = campaign.directory.get("programs", child, optional=True)
    if not program or campaign.directory.get("orders", child, optional=True) is None:
        return "WAIT_MANDATE", None
    require(
        read(program, child) == data
        and data["research_parent"] == research.parent(campaign.p, ack["head"], report),
        "STUDY_FOLLOWUP",
    )
    require(campaign.directory.get("orders", child)["study"] == child, "STUDY_ORDER")
    from src.experiments import double_play_study_control_v1 as study

    now = study.registration.time_ns()
    require(now < data["calendar"][0]["shadow"]["start_ns"], "STUDY_CHILD_LATE")
    if "operations" in campaign.cfg:
        from copy import copy
        from scripts.ops.autonomy_control_v1 import deckung, ressourcen

        pending = copy(campaign)
        pending.key = child
        pending.load()
        try:
            deckung.refresh(pending, now)
        except (ValueError, TypeError, KeyError, OSError):
            return "WAIT_COVERAGE", None
        if ressourcen.inspect(pending) != "OK":
            return "WAIT_RESOURCES", None
    # The anchor is authorized independently, bound to the exact previous result.
    bridge.request("next", current, dict(child=child, head=ack["head"], report=request["report"]))
    return "AUTHORIZED_CHILD", child


def restore(campaign):
    """Replay the durable lineage after a crash between authorization and REGISTER."""
    from src.experiments.double_play_study_sources_v1 import raw
    import json

    seen = set()
    while True:
        key = campaign.key
        require(pin(key) and key not in seen, "STUDY_CYCLE")
        seen.add(key)
        path = Path(campaign.cfg["requests"]) / "next" / (digest([key, "next", key]) + ".json")
        if not path.exists():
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
                key=key,
                trust=campaign.directory.identity,
                value=dict(child=packet["child"], head=prior["head"], report=report["sha256"]),
            ),
            "STUDY_PARENT",
        )
        parent = research.parent(campaign.p, prior["head"], report)
        child = packet["child"]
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
                in ("WAIT_MANDATE", "WAIT_ORIGINAL_WINDOWS", "WAIT_COVERAGE", "WAIT_RESOURCES"),
                "STUDY_WAIT_REASON",
            )
            return body["status"]
    return "AWAITING_SUCCESSOR"
