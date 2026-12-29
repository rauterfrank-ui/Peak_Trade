"""Two disjoint local archives. No real credentials, operator, network or orders."""

from contextlib import contextmanager
from datetime import timedelta
from copy import deepcopy
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.learning import stunde_null_slot3_technical_v1 as tech
from src.experiments.double_play_comparison_lock_v1 import sealed
from scripts.ops import offline_learning_returns_v1 as ret
import time

import pytest

from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_slot3_testnet_diagnostics_v1 import (
    REV,
    host,
    hashes,
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from src.ops.slot3_testnet_diagnostics_v1 import archive, schedule
from scripts.ops import review_slot3_scope_for_learning_v1 as owner


@pytest.fixture
def pair(tmp_path, monkeypatch, ranked_config, demo_entry, n1_path_reservation, request):
    home = (tmp_path / "reader").resolve()
    delivery = home / "delivery" / REV
    inbox = delivery / "inbox"
    reports = home / "reports" / REV
    paths = []
    records = []
    first, later = [Run(124 + i, REV, 1795337940 + i * 10800, 1) for i in range(2)]
    candidate = ranked_config["fixed_pin"]["receipt"]["candidate"]
    study = tech.plan(
        first,
        later,
        mode="LEARNING",
        instrument=candidate["canonical_instrument_id"],
        native=candidate["venue_native_id"],
        frozen_ns=1795337940000000000,
    )
    for i, interruption in enumerate(("partial_after_timeout", "continuous")):
        folder = tmp_path / str(i)
        folder.mkdir()
        config = ranked_config
        config["session_id"] = f"slot3-demo-scheduled-{124 + i}"
        config["repository_sha"] = REV
        pin = config["fixed_pin"]
        pin["receipt"].update(session=config["session_id"], revision=REV)
        pin["receipt"]["candidate"]["rank"] = 3
        pin["receipt_digest"] = host.digest(pin["receipt"])
        case = list(demo_entry)
        case[4] += timedelta(hours=i * 3)
        with monkeypatch.context() as mp:
            with contextmanager(host.runtime_case.__wrapped__)(
                case, folder, mp, n1_path_reservation, request
            ) as fixture:
                host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
                    fixture, interruption, mp
                )
                root = fixture[0].root
                before = hashes(root)
                paths.append(archive.stage(root, inbox, REV))
                assert before == hashes(root)
                s = archive.read(paths[-1])
                records.append(
                    dict(snapshot=owner.digest(s), known_ns=tech._ns(s["deadline_utc"]) + 10**9)
                )
    assert archive.reconcile(inbox, reports, REV) == dict(sessions=2, open=0, blocked=0)
    archive.publish(
        delivery / "ready.json",
        dict(
            branch=archive.BRANCH,
            version=archive.VERSION,
            revision=REV,
            observed=int(time.time()),
            counts=dict(staged=2, waiting=0, excluded=0, blocked=0),
            inventory=schedule.inventory(inbox),
        ),
    )
    assert owner.review_questions(*owner._read_delivery(home, REV))["status"] == "REVIEW"
    folders = [p for p in home.rglob("*") if p.is_dir()]
    for p in folders:
        p.chmod(0o500)
    try:
        yield (
            home,
            paths,
            study,
            first,
            later,
            sealed(dict(study=study["sha256"], first=records[0], later=records[1])),
        )
    finally:
        for p in folders:
            p.chmod(0o700)


def test_pair(pair, tmp_path):
    home, paths, study, first, later, receipts = pair
    before = hashes(home)
    a, b = map(archive.read, paths)
    cutoff = time.time_ns()

    def compare(study=study, receipts=receipts, later=later, cutoff=cutoff):
        return tech.compare(
            home,
            first,
            later,
            study,
            study_pin=study["sha256"],
            receipts=receipts,
            receipts_pin=receipts["sha256"],
            cutoff_ns=cutoff,
        )

    report = compare()
    data = report["body"]
    root = tmp_path / "offline"
    root.mkdir()
    request = data["request"]
    pointer = ret.advance(root, request, trusted=ret.digest(request))

    def read_role(slot, report_pin=report["sha256"], pointer_pin=ret.digest(pointer)):
        return tech.read_role(
            report,
            report_pin=report_pin,
            slot=slot,
            root=root,
            pointer=pointer,
            pointer_pin=pointer_pin,
        )

    roles = [read_role(slot)["body"] for slot in (3, 1, 4, 2, 5)]
    assert roles[0]["actions"] == [
        "L10_OVERSHOOT_AND_RESET_REVIEW_RECURRENCE",
        "REVERSAL_TIMING_COVERAGE_NOT_REPRODUCED",
    ]
    assert before == hashes(home)

    assert report == compare()
    assert len({r["consumer"]["sessions"][i] for r in roles for i in (0, 1)}) == 10
    assert {r["case"] for r in roles} == {report["sha256"]}
    assert {r["diagnostic"] for r in roles} == {ret.digest(pointer)}
    for view in roles:
        assert all(view[k] == v for k, v in tech.LIMITS.items())
        assert not {"request", "events", "fills", "answer"} & view.keys()
    for window in ("first", "later"):
        row = data[window]
        assert row["rank"]["rank"] == 3 and row["rank"]["top_five"]
        hold, one, two = row["events"]
        assert not hold["switched"] and hold["booking"] is None
        for step in (one, two):
            booking = step["booking"]
            assert step["switched"] and step["reset"] == step["mark"]
            assert booking["status"] == "CONFIRMED" and booking["fills"] == 2
            assert (
                booking["target"] == booking["after"] and booking["first_ms"] < booking["full_ms"]
            )
        assert one["booking"]["after"] == two["booking"]["before"]
        assert one["booking"]["transport"] == ("UNKNOWN" if window == "first" else "ACKNOWLEDGED")
        assert (one["booking"]["receipt_to_booking_ms"] is None) == (window == "first")
        assert (tech.TOPICS[4] in one["topics"]) == (window == "first")
        assert tech.TOPICS[1] in one["topics"]
        assert two["transition"] == ("UNOBSERVED" if window == "first" else "CONTIGUOUS")
        assert two["topics"] == ([] if window == "first" else [tech.TOPICS[1]])
    assert read_role(3)["body"] == roles[0]
    with pytest.raises(ValueError, match="C_VIEW"):
        read_role(True)
    with pytest.raises(ValueError):
        read_role(3, report_pin="f" * 64)
    with pytest.raises(ValueError):
        read_role(5, pointer_pin="f" * 64)
    with pytest.raises(ValueError, match="C_RECIPIENT"):
        other = dict(request, cutoff_ns=cutoff + 1)
        other_root = tmp_path / "other"
        other_root.mkdir()
        alt = ret.advance(other_root, other, trusted=ret.digest(other))
        tech.read_role(
            report,
            report_pin=report["sha256"],
            slot=1,
            root=other_root,
            pointer=alt,
            pointer_pin=ret.digest(alt),
        )
    with pytest.raises(ValueError, match="C_STUDY"):
        compare(later=Run(126, REV, later.created, 1))
    with pytest.raises(ValueError, match="C_CHRONOLOGY"):
        compare(cutoff=receipts["body"]["later"]["known_ns"])
    for field, t in (
        ("first", tech._ns(b["started_at_utc"])),
        ("later", tech._ns(b["deadline_utc"])),
    ):
        fake = deepcopy(receipts["body"])
        fake[field]["known_ns"] = t
        with pytest.raises(ValueError):
            compare(receipts=sealed(fake))
    fake = deepcopy(receipts["body"])
    fake["later"] = fake["first"]
    with pytest.raises(ValueError, match="C_SNAPSHOT"):
        compare(receipts=sealed(fake))
    fake = deepcopy(study["body"])
    fake["views"][1]["role"] = "CONTROL"
    with pytest.raises(ValueError, match="C_STUDY"):
        compare(study=sealed(fake))
    for k, v in (
        ("native", "OTHER"),
        ("instrument", "OTHER"),
        ("frozen_ns", tech._ns(a["started_at_utc"])),
    ):
        other = sealed(dict(study["body"], **{k: v}))
        with pytest.raises(ValueError, match="C_RANKED_CONTRACT|C_SESSION_CLOCK"):
            compare(study=other, receipts=sealed(dict(receipts["body"], study=other["sha256"])))
    for field, value in (
        ("confirmed", False),
        ("contracts_delta", "1"),
        ("first_fill_ms", 1),
        ("transport_completed_utc", None),
    ):
        orders = deepcopy(a["execution"]["orders"])
        orders[1][field] = value
        with pytest.raises(ValueError):
            tech._ledger(orders, cutoff)
    orders = deepcopy(a["execution"]["orders"])
    fills = orders[1]["fills"]
    fills[1]["trade_id_digest"] = fills[0]["trade_id_digest"]
    with pytest.raises(ValueError, match="C_FILL"):
        tech._ledger(orders, cutoff)
    fake = deepcopy(b)
    fake["execution"]["switch_reactions"][0]["http_call"]["process_clock"] = "f" * 32
    with pytest.raises(ValueError, match="C_CONTINUITY"):
        tech._events(fake, ret.technical_observation(b, REV, trusted=owner.digest(b)))
    for field in ("gaps", "terminal"):
        bad = dict(b, **{field: ["MISSING"] if field == "gaps" else "OPEN"})
        with pytest.raises(ValueError, match="C_SOURCE"):
            ret.technical_observation(bad, REV, trusted=owner.digest(bad))
    fake = deepcopy(b)
    fake["execution"]["orders"][1]["contracts_after"] = "0"
    with pytest.raises(ValueError, match="C_WRONG_OPPOSITE_POSITION"):
        ret.technical_observation(fake, REV, trusted=owner.digest(fake))
    fake = deepcopy(b)
    fake["market"]["marks"][1]["boundary_price"] += 1
    with pytest.raises(ValueError, match="C_BOUNDARY_CHANGED"):
        ret.technical_observation(fake, REV, trusted=owner.digest(fake))
    # A writable inbox may not become its own independent witness.
    folder = paths[0].parent
    folder.chmod(0o700)
    try:
        with pytest.raises(ValueError, match="C_READER_NOT_ISOLATED"):
            compare()
    finally:
        folder.chmod(0o500)
    assert before == hashes(home)


@pytest.mark.parametrize(
    "rank,mode,valid",
    [
        (1, "RANKED", True),
        (3, "RANKED", True),
        (5, "RANKED", True),
        (6, "RANKED", True),
        (20, "RANKED", True),
        (21, "RANKED", False),
        (87, "MANUAL_RANKED", False),
        (3, "MANUAL_RANKED", False),
        (0, "RANKED", False),
        (True, "RANKED", False),
    ],
)
def test_rank(rank, mode, valid):
    s = dict(
        canonical="x",
        rank=rank,
        selection_mode=mode,
        identity=dict(instrument="x", selection_digest="a" * 64),
        ranking_digest="b" * 64,
        topology_digest="c" * 64,
    )
    body = dict(instrument="x", native="x")
    if valid:
        assert tech._rank(s, body)["top_five"] == (rank <= 5)
    else:
        with pytest.raises(ValueError, match="C_RANKED_CONTRACT"):
            tech._rank(s, body)


@pytest.mark.parametrize(
    "mode,other,allowed", [("TEST", 125, True), ("LIVE", 125, False), ("LEARNING", 124, False)]
)
def test_sessions(mode, other, allowed):
    def make():
        return tech.plan(
            Run(124, REV, 1, 1),
            Run(other, REV, 2, 1),
            mode=mode,
            instrument="x",
            native="y",
            frozen_ns=1,
        )

    if allowed:
        assert make()["body"]["start_allowed"] is False
    else:
        with pytest.raises(ValueError, match="C_PLAN"):
            make()


@pytest.mark.parametrize("side,sign", [("bull", 1), ("bear", -1)])
@pytest.mark.parametrize("decimal", [False, True])
def test_local_trigger_not_a_new_switch(side, sign, decimal):
    # Controlled event attribution only. These marks cannot enter the archive reader.
    prior = 100.0 + sign * (0.1 if decimal else 1.9999)
    marks = []
    for i, vol in enumerate((0.02, 0.001 if decimal else 0.01)):
        recorded = owner.timeline.replay("synthetic", side, prior, 100.0, vol, 100.0, basis_epoch=1)
        marks.append(
            dict(
                mark=100.0,
                volatility=vol,
                recorded=recorded,
                sequence=i + 1,
                generation=1,
                cycle=str(i),
                event_ms=i + 1,
                reference_before_reset=prior,
            )
        )
    s = dict(market=dict(marks=marks), execution=dict(orders=[]))
    topics = [tech.TOPICS[0]] if decimal else list(tech.TOPICS[2:])
    refs = {topic: [owner.digest([owner.digest(s), topic, "1"])] for topic in topics}
    row = dict(
        technical_references=refs,
        technical_questions=topics,
        counts=dict(continuous_clock=0, switches=int(not decimal)),
    )
    hold, diagnosis = tech._events(s, row)
    assert not hold["topics"] and diagnosis["topics"] == topics
    if decimal:
        assert diagnosis["geometry"]["contact"] == "TOUCH"
        assert not diagnosis["switched"] and diagnosis["booking"] is None
    else:
        assert diagnosis["switched"] and diagnosis["reset"] == 100
        assert diagnosis["booking"] == dict(status="UNCONFIRMED", receipt_to_booking_ms=None)
    refs[topics[0]] = ["0" * 64]
    with pytest.raises(ValueError, match="C_TRIGGER"):
        tech._events(s, row)


def test_register():
    values = dict(
        schema=tech.VERSION,
        register=tech.start.REGISTER,
        authority="NONE",
        originals="1" * 64,
        events="2" * 64,
        roles="3" * 64,
        tests="4" * 64,
        n1="5" * 64,
    )
    for changes in (dict(authority="LIVE"), dict(roles=values["events"]), dict(n1=None)):
        packet = sealed(dict(values, **changes))
        with pytest.raises(ValueError, match="REPORT"):
            tech.project(b"", packet, report_pin=packet["sha256"])
