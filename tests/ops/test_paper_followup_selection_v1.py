"""Offline publication, two independent Paper sessions, no operating sources."""

import socket
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from tests.ops import test_paper_evidence_ranked_v1 as ranked
from tests.ops import test_paper_followup_handover_v1 as handover

a, p = handover.a, handover.p
revision = "b" * 40
clock = ranked.originals.OBSERVED_UNIX + 12000
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def publish(folder, mp, *, names=("ETH", "SOL", "ADA", "BTC", "AKE"), tick="0.00001"):
    folder.mkdir()
    with mp.context() as patch:
        patch.setattr(ranked.originals, "REPO_SHA", revision)
        patch.setattr(ranked.originals, "OBSERVED_UNIX", clock)
        patch.setattr(ranked.originals, "SOURCE_EVENT", str(int(clock - 100) * 1000))
        chain = ranked.originals._build_chain(
            folder,
            [
                dict(
                    ranked.originals._perp(base + "-USDT-SWAP", base=base, ct_val="10"), tickSz=tick
                )
                for base in names
            ],
        )
    ranking = ranked.load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=revision
    ).snapshot
    ids = {c.venue_native_id: c.canonical_instrument_id for c in ranking.ranked_candidates}
    topology = folder / "topology"
    writer = ranked.DurableLaneAssignmentSingleWriterV1(ranked.checkpoint_root_for(topology))
    writer.acquire()
    try:
        ranked.publication.publish_checked_lane_selections_v1(
            membership=ranked._membership(
                ranking.to_dict(), [ids[k + "-USDT-SWAP"] for k in names]
            ),
            ranking_snapshot=ranking.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=clock,
        )
    finally:
        writer.release()
    return dict(
        topology_root=topology,
        ranking_root=chain["ranking_root"],
        universe_root=chain["universe_root"],
    )


def scenario(folder, mp, count=1):
    def offline(*args, **kwargs):
        pytest.fail("unexpected network operation")

    mp.setattr(socket.socket, "connect", offline)
    mp.setattr(socket.socket, "connect_ex", offline)
    sources = publish(folder / "published", mp)
    mp.setattr(a, "START", int(clock) + 60 - 12000 * count)
    mp.setattr(a.time, "time", lambda: clock)
    samples = a.samples
    market = a.registration.market
    slots = {
        2: market.RankedPaperSlotV1(
            "LANE_2",
            "SOL-USDT-SWAP",
            "okx_eea:linear_perpetual:SOL:USDT:USDT:sol-usdt-swap",
            "SOL",
            "USDT",
            "SWAP",
        ),
        5: market.IndependentSlot5PaperV1(
            "LANE_5",
            "AKE-USDT-SWAP",
            "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
            "AKE",
            "USDT",
            "SWAP",
        ),
    }

    def inputs(lane, index, *args):
        return [
            replace(x, market=a.fixture._market(0, slot=slots[lane], price=x.market.mark))
            for x in samples(lane, index, *args)
        ]

    mp.setattr(a, "samples", inputs)
    read = a.ranked.read_ranked_paper_slot_v1
    case = handover.setup_case(folder, mp, count)
    historical = a.ranked.read_ranked_paper_slot_v1
    mp.setattr(
        a.ranked,
        "read_ranked_paper_slot_v1",
        lambda c: read(c) if "selection_id" in c["n5_source"] else historical(c),
    )
    args = case.preview, case.pin
    body = p.handover_request(*args, **case.options)
    options = dict(case.options, endorsement=a.sign(case.keys, body), sources=sources)
    mp.setattr(a.time, "time", lambda: clock)
    mp.setattr(handover.h, "time", a.time.time)
    return NS(case=case, body=body, args=args, options=options)


@pytest.mark.parametrize("count", [1, 2])
def test_published_pair(tmp_path, monkeypatch, count):
    x = scenario(tmp_path, monkeypatch, count)
    before = handover.chain.snapshot(tmp_path)
    proof = p.verify_selection(*x.args, **x.options)
    assert proof["handover"] == a.digest(x.body)
    assert proof["authority"] == "NONE" and proof["automatic_followup"] is False
    assert set(proof["slots"]) == {"2", "5"}
    for key, selection in proof["slots"].items():
        previous = x.case.note["observations"][key]
        assert selection["plan"] == previous["plan"]
        assert selection["session"] == previous["next_session"]
        assert selection["assignment"]["lane_id"] == f"LANE_{key}"
    assert before == handover.chain.snapshot(tmp_path) and not x.case.job.launch.actions


def test_registered_alternative_is_not_a_continuation(tmp_path, monkeypatch):
    # Register a second eligible instrument for slot 2 on the successor calendar.
    sign = a.sign

    def with_candidate(keys, body, *args):
        if "candidates" in body and body["batch"]["key"] == body["calendar"]["development"][1]:
            old = body["candidates"]["2"][0]
            plan = a.checked(tmp_path / "study" / "archive-2" / "plan.json", old["plan"])
            slot = a.registration.market.RankedPaperSlotV1(
                "LANE_2",
                "ADA-USDT-SWAP",
                "okx_eea:linear_perpetual:ADA:USDT:USDT:ada-usdt-swap",
                "ADA",
                "USDT",
                "SWAP",
            )
            market = a.fixture._market(0, slot=slot)
            new = a.s.originals.register(
                market,
                revision=revision,
                **{
                    k: plan["target"][k]
                    for k in ("side", "registered", "holdout", "minutes", "max_lag")
                },
                **{
                    k: a.D(plan[k])
                    for k in ("limit", "minimum_delta", "max_drawdown", "uncertainty")
                },
                **{k: plan[k] for k in ("development", "comparison", "replication")},
            )
            archive = tmp_path / "alternate"
            archive.mkdir(mode=0o700)
            body["candidates"]["2"].append(
                a.registration.candidate(archive, a.retain(archive / "plan.json", new), market)
            )
        return sign(keys, body, *args)

    monkeypatch.setattr(a, "sign", with_candidate)
    x = scenario(tmp_path, monkeypatch)
    other = publish(tmp_path / "other", monkeypatch, names=("ETH", "ADA", "SOL", "BTC", "AKE"))
    initial = handover.chain.snapshot(tmp_path)
    with pytest.raises(ValueError, match="SELECTION_PLAN"):
        p.verify_selection(*x.args, **dict(x.options, sources=other))
    assert (
        p.verify_selection(*x.args, **x.options)["slots"]["2"]["assignment"]["venue_native_id"]
        == "SOL-USDT-SWAP"
    )
    assert initial == handover.chain.snapshot(tmp_path) and not x.case.job.launch.actions


def test_reject_incomplete_or_changed_sources(tmp_path, monkeypatch):
    x = scenario(tmp_path, monkeypatch)
    other = publish(tmp_path / "other", monkeypatch, names=("ETH", "SOL", "ADA", "BTC", "XRP"))
    grid = publish(tmp_path / "grid", monkeypatch, tick="0.0001")
    sources = x.options["sources"]
    initial = handover.chain.snapshot(tmp_path)
    for change, reason in (
        (dict(sources=None), "SELECTION_SOURCES"),
        (dict(sources=dict(sources, topology_root=a.manual.BASE)), "SELECTION_SOURCES"),
        (dict(endorsement=x.options["review"]["signatures"]), "SIGNATURE_SCOPE"),
        (dict(sources=other), "UNREGISTERED_SELECTION"),
        (dict(sources=grid), "SELECTION_GRID"),
    ):
        with pytest.raises(ValueError, match=reason):
            p.verify_selection(*x.args, **dict(x.options, **change))

    real = a.manual.host.selection
    calls = []

    def changed(run, lane, roots):
        calls.append(lane)
        return real(run, lane, other if len(calls) > 2 else roots)

    monkeypatch.setattr(a.manual.host, "selection", changed)
    with pytest.raises(ValueError, match="UNREGISTERED_SELECTION"):
        p.verify_selection(*x.args, **x.options)
    assert calls == [2, 5, 2, 5]
    assert initial == handover.chain.snapshot(tmp_path) and not x.case.job.launch.actions


def test_event_time_cannot_advance_publication(tmp_path, monkeypatch):
    x = scenario(tmp_path, monkeypatch)
    with monkeypatch.context() as mp:
        mp.setattr(a.time, "time", lambda: clock - 1)
        mp.setattr(handover.h, "time", a.time.time)
        # Inside event validity, one second before the assignment existed.
        with pytest.raises(ValueError, match="SELECTION_CLOCK"):
            p.verify_selection(*x.args, **x.options)
    proof = p.verify_selection(*x.args, **x.options)
    from datetime import datetime

    for result in proof["slots"].values():
        assert (
            datetime.fromisoformat(result["selected_at"].replace("Z", "+00:00")).timestamp()
            == clock
        )
