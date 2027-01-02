"""Non-authorizing inspection tests. No machine policy or service credentials needed."""

from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from types import SimpleNamespace

import pytest

from scripts.ops import offline_schedule_calendar_inspector_v1 as inspector
from scripts.ops import offline_schedule_operations_v1 as ops

DAY, MIN = inspector.DAY, inspector.MINUTE
START = 21000 * DAY
KNOWN = START - DAY
NATIVE = "TEST-SWAP"


def packet(body):
    return dict(body=body, sha256=ops.s.dg(body))


def pair(age=387_000):
    now = KNOWN // 10**6

    def page(row):
        return dict(
            status=200,
            sent_ns=KNOWN,
            received_ns=KNOWN,
            raw=json.dumps(dict(code="0", data=[dict(instId=NATIVE, instType="SWAP", **row)])),
        )

    return dict(
        current=page(
            dict(
                method="current_period",
                ts=str(now - age),
                prevFundingTime=str(now - 400000),
                fundingTime=str(now + 100000),
                nextFundingTime=str(now + 600000),
            )
        ),
        previous=page(dict(fundingTime=str(now - 400000))),
    )


@pytest.fixture
def case():
    factors = {str(i): 1 for i in range(40)}
    caps = dict(bytes=factors, replay_ns=30, overhead_ns=20)
    reserve = dict(bytes=dict.fromkeys(factors, 0), replay_ns=2, overhead_ns=1)
    last = 15 * DAY + 841 * MIN
    plan = dict(
        days=5,
        alignment="UTC_MIDNIGHT",
        opening_after_ns=8 * DAY,
        observation_after_ns=10 * DAY,
        booking_advance_ns=DAY,
        development_lead_ns=DAY,
        plan_after_ns=6 * DAY,
        last_exclusive_after_ns=last,
        shutdown_after_ns=last + 60 * MIN,
        after_last_ns=60 * MIN,
        archive_reserve_ns=180 * MIN,
        stop_reserve_ns=2 * MIN,
        start_reserve_ns=MIN,
        calendar_end_after_ns=last + 242 * MIN,
        reference_universe=ops.s.dg([NATIVE]),
        options_per_day=1,
        coefficients=factors,
        register_bytes=2,
        unallocated_bytes=8,
    )
    limits = dict(
        start_reserve_ns=MIN,
        archive_reserve_ns=180 * MIN,
        stop_reserve_ns=2 * MIN,
        shutdown_ns=START + last + 60 * MIN,
        calendar_end_ns=START + last + 242 * MIN,
    )
    terms = dict(
        cycle="a" * 64,
        revision="b" * 40,
        generation=1,
        volumes={"1": 50},
        reserve=reserve,
        ceiling=caps,
        start_ns=START,
        known_ns=KNOWN,
        limits=limits,
        occupied=[],
    )
    plan.update(
        {k: terms[k] for k in ("cycle", "revision", "generation", "volumes", "reserve", "ceiling")}
    )
    days = inspector._days(plan, START, plan["reference_universe"])
    openings = []
    candidates = {}
    stamp = inspector._iso
    for d in days:
        key = str(d["open_ns"])
        calendar = dict(
            native=NATIVE,
            known=stamp(KNOWN),
            policy=dict(max_age_ns=inspector.MAX_AGE, known=stamp(KNOWN)),
            pair=pair(),
        )
        candidates[key] = dict(
            eligible=[NATIVE], contracts=[dict(native=NATIVE, option=dict(calendar=calendar))]
        )
        openings.append(
            dict(
                open_ns=int(key),
                slot=3,
                draft=dict(
                    journal=dict(lead_ns=2 * MIN),
                    windows={
                        key: dict(
                            start=stamp(d["observation_start_ns"]),
                            end=stamp(d["observation_end_ns"]),
                        )
                    },
                ),
                window=dict(
                    first_close=stamp(d["first_close_ns"]),
                    second_close=stamp(d["second_close_ns"]),
                    search_at=stamp(d["search_ns"]),
                ),
            )
        )
    request = dict(
        terms=terms,
        candidates=candidates,
        calendar=dict(lead_ns=DAY, advance_ns=DAY, openings=openings),
    )
    cal = packet(
        dict(schema="s4.schedule.calendar.v1", authority="NONE", days=days, **deepcopy(terms))
    )
    offer = packet(
        dict(
            schema=ops.VERSION,
            authority="NONE",
            status="AWAITING_INDEPENDENT_CALENDAR",
            source=ops.s.dg(request),
            calendar=cal,
        )
    )
    frozen = json.dumps(offer)
    plan["evidence"] = {"model.json": hashlib.sha256(frozen.encode()).hexdigest()}
    return dict(
        request=request,
        offer=offer,
        frozen=frozen,
        reference="a" * 64,
        source=ops.s.dg(request),
        known_ns=KNOWN,
        start_ns=START,
        occupied=[],
    ), plan


def test_reconstruction_is_not_approval(case):
    message, plan = case
    result = inspector.inspect_model(message, plan, KNOWN)
    assert result["status"] == "BLOCKED" and result["authority"] == "NONE"
    assert result["days"] == 5 and result["snapshots"] == 1 and result["stale"] == 0
    assert "REUSED_SNAPSHOT" in result["missing"]
    assert not {"calendar_pin", "grant", "signature", "sha256"} & result.keys()
    assert inspector.inspect_model(message, plan, KNOWN + 1)["stale"] == 1
    assert result["forecast_bytes"] == 40


@pytest.mark.parametrize(
    "fault",
    [
        "authority",
        "source",
        "occupied",
        "frozen",
        "volume",
        "expiry",
        "clock",
        "approval",
        "day",
        "digest",
        "contract",
        "funding",
        "slot",
    ],
)
def test_fail_closed(case, fault):
    message, plan = case
    now = KNOWN
    offer = message["offer"]["body"]
    cal = offer["calendar"]["body"]
    if fault == "authority":
        offer["authority"] = "LIVE"
    if fault == "source":
        message["source"] = "f" * 64
    if fault == "occupied":
        message["occupied"] = [[KNOWN, START]]
    if fault == "frozen":
        message["frozen"] += " "
    if fault == "volume":
        plan["register_bytes"] += 1
    if fault == "expiry":
        now = START - MIN
    if fault == "clock":
        now = KNOWN - 1
    if fault == "approval":
        message["calendar_pin"] = offer["calendar"]["sha256"]
    if fault == "day":
        cal["days"][1]["open_ns"] += DAY
    if fault == "slot":
        cal["days"][1]["slot"] = 1
    if fault == "contract":
        message["request"]["candidates"].popitem()
    if fault == "funding":
        next(iter(message["request"]["candidates"].values()))["eligible"].append(NATIVE)
    offer["calendar"] = packet(cal)
    message["offer"] = packet(offer)
    if fault == "digest":
        message["offer"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        inspector.inspect_model(message, plan, now)


def test_wire_units_and_no_duplicate_keys():
    with pytest.raises(ValueError, match="FUNDING_AGE"):
        inspector._event(NATIVE, pair(387001), KNOWN)
    with pytest.raises(ValueError, match="DUPLICATE"):
        inspector._parse(b'{"x":1,"x":2}')
    with pytest.raises(ValueError, match="FUNDING_SOURCE"):
        inspector._event("another", pair(), KNOWN)


def test_inspection_is_outside_custody_and_rejects_spoofed_approval(case, monkeypatch):
    message, plan = case
    owner = ops.Operations(lambda: False)
    params = {k: message[k] for k in ("request", "reference", "start_ns", "known_ns", "occupied")}
    params["frozen"] = message["frozen"].encode()
    with pytest.raises(ValueError, match="INSPECTION_SCOPE"):
        replace(owner, custody=ops.Custody({}, "unused")).inspect_dormant_calendar(**params)
    monkeypatch.setattr(ops.Operations, "poll", lambda *a, **kw: message["offer"])
    monkeypatch.setattr(ops.Operations, "read_calendar_review", lambda *a, **kw: None)

    def substitute(command, **kwargs):
        assert command[1:4] == ["-I", "-S", "-B"] and not kwargs.get("shell")
        result = inspector.inspect_model(json.loads(kwargs["input"]), plan, KNOWN)
        result["calendar_pin"] = "0" * 64
        return SimpleNamespace(returncode=0, stdout=json.dumps(result))

    monkeypatch.setattr("subprocess.run", substitute)
    with pytest.raises(ValueError, match="INSPECTION_RESULT"):
        owner.inspect_dormant_calendar(**params)
