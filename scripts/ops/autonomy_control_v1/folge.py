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
        causes=result["causes"],
        authority="NONE",
    )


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
    if decision in ("REPLICATED", "WITHDRAW_PROPOSAL"):
        return decision, None
    request = demand(report)
    request["study"] = current
    request["head"] = ack["head"]
    bridge = Bridge(campaign)
    needed = request["requirements"]["total"]
    if needed is None or needed > campaign.cfg["max_blocks"]:
        bridge.request("capacity", request["report"], request)
        return "CAPACITY_HOLD", None
    key = bridge.request("followup", request["report"], request)
    packet = campaign.directory.get("drafts", key, optional=True)
    if packet is None:
        return "WAIT_ORIGINAL_WINDOWS", None
    require(packet["demand"] == digest(request), "STUDY_DEMAND")
    draft = packet["draft"]
    n = len(draft["request"]["windows"])
    require(
        needed <= n <= draft["request"]["design"]["capacity"] <= campaign.cfg["max_blocks"],
        "STUDY_CAPACITY",
    )
    # New windows must actually accommodate the regular 2h slots. Never resize a signed window.
    for item, w in zip(draft["calendar"], draft["request"]["windows"], strict=True):
        require(
            all(v["end_ns"] - v["start_ns"] > DURATION * 10**9 for v in (item["shadow"], w)),
            "STUDY_WINDOW_SHORT",
        )
    data = loop.study_prepare_followup(
        draft,
        previous=previous,
        base=campaign.directory.receiver,
        store=Path(campaign.cfg["learning_store"]),
        scope=campaign.cfg["scope"],
    )
    child = digest(data)
    bridge.request("approval", child, data)
    program = campaign.directory.get("programs", child, optional=True)
    if not program or campaign.directory.get("orders", child, optional=True) is None:
        return "WAIT_MANDATE", None
    require(
        read(program, child) == data
        and data["research_parent"] == research.parent(campaign.p, ack["head"], report),
        "STUDY_FOLLOWUP",
    )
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
        campaign.key = packet["child"]
        campaign.load()
        require(
            campaign.p["research_parent"] == parent
            and len(campaign.p["request"]["windows"]) <= campaign.cfg["max_blocks"],
            "STUDY_PARENT",
        )
