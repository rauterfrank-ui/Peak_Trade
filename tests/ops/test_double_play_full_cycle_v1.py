"""Private Paper accounts and synthetic receipts only."""

import json
import subprocess
from pathlib import Path
import pytest

from src.experiments.double_play_full_cycle_v1 import digest, sealed, replay
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT


def source():
    terms = dict(
        session="test",
        binding=digest("slot"),
        contract=digest(CONTRACT.to_dict()),
        instrument="TEST",
        currency="USD",
        start=1,
        end=100,
        funding_due=110,
        taker=".001",
        capital="100",
    )
    return dict(terms=terms, events=[], metadata=CONTRACT.to_dict())


def run(data, checkpoint=None):
    tape = sealed(data)
    return replay(
        tape,
        trusted=tape["sha256"],
        contract=CONTRACT,
        checkpoint=checkpoint,
        trusted_checkpoint=checkpoint and checkpoint["sha256"],
    )


def add(data, kind, at, side="LONG"):
    prev = run(data)["body"] if data["events"] else None
    last = prev["rows"][-1] if prev else None
    parent = prev["head"] if prev else digest(data["terms"])
    key = str(len(data["events"]))
    event = dict(
        decision=key,
        kind=kind,
        at=at,
        known=at,
        expires=at,
        book_time=at,
        mark_time=at,
        book=dict(bids=[["99", "5"]], asks=[["101", "5"]]),
        mark="100",
        source=digest(key),
        instrument="TEST",
        binding=data["terms"]["binding"],
        episode=last and last["episode"],
        parent=parent,
        position=last["last_confirmed"]["position"] if last else "0",
    )
    if kind == "REVIEW":
        event["confirmation"] = "FULL"
        event["reviews"] = {
            s: dict(
                allowed=True,
                decision=key,
                market=event["source"],
                parent=parent,
                side=s,
                known=at,
                expires=at,
                evidence=digest([s, key]),
                contracts="1",
                stop="95" if s == "LONG" else "105",
                reserve="1",
                net="2" if side == s else "-1",
            )
            for s in ("LONG", "SHORT")
        }
    if kind in ("CLOSE", "HOLD"):
        event.update(
            exit=dict(decision=key, known=at, expires=at, evidence=digest(key), verdict=kind),
            confirmation="FULL",
            observe_until=90,
        )
    data["events"].append(event)
    return event


def flat():
    data = source()
    add(data, "REVIEW", 2)
    add(data, "HOLD", 3)
    add(data, "CLOSE", 4)
    return data


def last(data):
    return run(data)["body"]["rows"][-1]


def test_cycles_and_reader_from_disk(tmp_path):
    data = flat()
    checkpoint = run(data)
    assert last(data)["state"] == "BOUND_FLAT"
    assert last(data)["last_confirmed"]["equity"] == "97.800"
    add(data, "REVIEW", 4, "SHORT")
    add(data, "CLOSE", 9)
    add(data, "REVIEW", 11, None)
    add(data, "REVIEW", 12, "SHORT")
    add(data, "CLOSE", 17)
    add(data, "REVIEW", 18, "LONG")
    add(data, "END", 100)
    expected = run(data)
    rows = expected["body"]["rows"]
    assert [r["action"] for r in rows] == [
        "OPEN",
        "HOLD",
        "CLOSE",
        "TURN",
        "CLOSE",
        "WAIT",
        "RETURN",
        "CLOSE",
        "LATER_TURN",
        "END",
    ]
    assert len({r["episode"] for r in rows if r["episode"]}) == 4
    assert rows[-1]["state"] == "OPEN_AT_END" and rows[-1]["last_confirmed"]["fills"] == 7
    assert run(data, checkpoint) == expected
    tape = sealed(data)
    for name, value in (("tape", tape), ("checkpoint", checkpoint)):
        (tmp_path / name).write_text(json.dumps(value))
    raw = subprocess.check_output(
        [
            "./scripts/pt",
            "-B",
            "-m",
            "scripts.ops.prepare_double_play_full_cycle_v1",
            str(tmp_path / "tape"),
            "--trusted-tape",
            tape["sha256"],
            "--checkpoint",
            str(tmp_path / "checkpoint"),
            "--trusted-checkpoint",
            checkpoint["sha256"],
        ],
        cwd=Path(__file__).resolve().parents[2],
    )
    assert json.loads(raw) == expected


@pytest.mark.parametrize("status", ["PARTIAL", "UNKNOWN", "UNRECONCILED"])
def test_locked(status):
    data = flat()
    data["events"][-1]["confirmation"] = status
    r = last(data)
    assert r["state"] == "UNRESOLVED" and r["last_confirmed"]["position"] == "1"
    assert r["last_confirmed"]["fills"] == 1 and r["episode"]
    add(data, "REVIEW", 5)
    with pytest.raises(ValueError):
        run(data)


@pytest.mark.parametrize(
    "key,value",
    [
        ("position", "1"),
        ("binding", digest("other")),
        ("parent", digest("other")),
        ("episode", "stale"),
        ("mark_time", 3),
        ("book_time", 3),
        ("known", 6),
        ("expires", 4),
        ("decision", "0"),
        ("instrument", "OTHER"),
        ("at", 91),
    ],
)
def test_wrong_state(key, value):
    data = flat()
    add(data, "REVIEW", 5)[key] = value
    with pytest.raises(ValueError):
        run(data)


@pytest.mark.parametrize(
    "key,value",
    [
        ("contracts", "0.5"),
        ("contracts", "-1"),
        ("stop", "101"),
        ("reserve", "-1"),
        ("net", "NaN"),
        ("known", 4),
        ("expires", 4),
        ("side", "SHORT"),
        ("allowed", 1),
        ("evidence", ""),
        ("parent", digest(0)),
    ],
)
def test_bad_review(key, value):
    data = flat()
    add(data, "REVIEW", 5)["reviews"]["LONG"][key] = value
    with pytest.raises(ValueError):
        run(data)


def test_refusal_tie_depth_capital():
    data = flat()
    e = add(data, "REVIEW", 5)
    checks = e["reviews"]
    checks["SHORT"]["net"] = "2"
    assert last(data)["action"] == "WAIT"
    checks["SHORT"].update(allowed=False, reason="VETO")
    checks["LONG"]["contracts"] = "6"
    assert last(data)["action"] == "NO_FILL"
    checks["LONG"].update(contracts="1", reserve="99")
    assert last(data)["action"] == "BLOCKED" and last(data)["last_confirmed"]["fills"] == 2
    checks.pop("SHORT")
    with pytest.raises(ValueError):
        run(data)


@pytest.mark.parametrize("kind,at,state", [("ROTATE", 5, "ROTATED"), ("END", 90, "EXPIRED")])
def test_terminal(kind, at, state):
    data = flat()
    add(data, kind, at)["rotation_receipt"] = digest("release")
    assert last(data)["state"] == state
    add(data, "REVIEW", at + 1)
    with pytest.raises(ValueError):
        run(data)


def test_checkpoint_and_mandatory():
    data = flat()
    checkpoint = run(data)
    data["events"][-1]["exit"]["verdict"] = "MANDATORY"
    with pytest.raises(ValueError):
        run(data, checkpoint)
    data["events"][-1]["kind"] = "HOLD"
    with pytest.raises(ValueError):
        run(data)


def test_no_local_release():
    data = source()
    add(data, "REVIEW", 2)
    add(data, "ROTATE", 3)["rotation_receipt"] = digest(2)
    with pytest.raises(ValueError):
        run(data)


def test_unconfirmed_new_episode_stops():
    data = flat()
    add(data, "REVIEW", 7)["confirmation"] = "UNKNOWN"
    assert last(data)["state"] == "UNRESOLVED"
    add(data, "REVIEW", 8)
    with pytest.raises(ValueError):
        run(data)


def test_same_instant_does_not_reopen_old_or_churn():
    data = flat()
    add(data, "REVIEW", 4)
    with pytest.raises(ValueError):
        run(data)
    data["events"].pop()
    add(data, "REVIEW", 4, "SHORT")
    add(data, "CLOSE", 4)
    with pytest.raises(ValueError):
        run(data)


def test_stop_blocks_hold_but_not_close():
    data = source()
    add(data, "REVIEW", 2)
    add(data, "HOLD", 3)["mark"] = "94"
    with pytest.raises(ValueError):
        run(data)
    data["events"].pop()
    add(data, "CLOSE", 3)["mark"] = "94"
    assert last(data)["state"] == "BOUND_FLAT"


def test_delay_round_trips_and_missing_clock():
    from scripts.ops.prepare_double_play_full_cycle_v1 import delay
    from tests.ops.test_double_play_comparison_v1 import point, window
    from decimal import Decimal as D

    points = [point(10, 100, switch=True), point(41, 95), point(71, 104)]
    index = {p.decision: p for p in points}
    row = dict(old="1", target="-1", windows={str(h): window(*points, seconds=h) for h in (30, 60)})
    r = delay(row, index, 60)
    assert D(r["former"]["versus_wait"]) == D("103") * D(".999") - D("96") * D("1.001")
    assert D(r["opposite"]["versus_wait"]) == D("94") * D(".999") - D("105") * D("1.001")
    assert D(r["former"]["total"]) == D(r["wait"]) + D(r["former"]["versus_wait"])
    row["windows"]["30"] = dict(status="LATE")
    assert delay(row, {}, 60) == dict(status="PAUSE_LATE")
