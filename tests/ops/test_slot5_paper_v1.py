import json
import socket
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256

import pytest

from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops import slot5_paper_v1 as solo
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
)
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from tests.ops._paper_dns_outage import OccupiedPaperDnsOutage
from tests.ops import test_single_selected_future_runtime_binding_v1 as originals
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops.test_checked_lane_selection_publication_v1 import (
    DurableLaneAssignmentSingleWriterV1,
    _membership,
    checkpoint_root_for,
    publication,
)


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("direction", "dns_gap"), [(1, False), (-1, False), (1, True)])
@pytest.mark.usefixtures("n1_path_reservation")
def test_independent_slot5_booking_funding_resume_reversal(
    tmp_path, monkeypatch, capsys, direction, dns_gap
):
    def forbid_network(*args):
        pytest.fail("unexpected network connection")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    tmp_path = tmp_path.resolve()
    revision = solo.inspect_code_provenance_v1(paper.REPO).git_sha
    monkeypatch.setattr(originals, "REPO_SHA", revision)
    source = tmp_path / "n5"
    source.mkdir()
    rows = [
        dict(
            originals._perp(base + "-USDT-SWAP", base=base, ct_val="10"),
            tickSz="0.00001",
            maxMktSz="400000",
        )
        for base in ("ETH", "SOL", "ADA", "BTC", "AKE")
    ]
    features = originals.synthesize_ready_feature_production_snapshot_v1
    ake = "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap"
    monkeypatch.setattr(
        originals,
        "synthesize_ready_feature_production_snapshot_v1",
        lambda universe: features(
            universe, volatility_by_id={ake: 0.09}, amplitude_by_id={ake: 0.15}
        ),
    )
    chain = originals._build_chain(source, rows)
    ranking = load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=revision
    ).snapshot
    ids = {c.venue_native_id: c.canonical_instrument_id for c in ranking.ranked_candidates}
    topology = source / "topology"
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))
    writer.acquire()
    try:
        published = publication.publish_checked_lane_selections_v1(
            membership=_membership(ranking.to_dict(), [ids[row["instId"]] for row in rows]),
            ranking_snapshot=ranking.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=originals.OBSERVED_UNIX,
        )
    finally:
        writer.release()
    n5_before = files(source)
    selection = published.selections["LANE_5"]
    sessions = tmp_path / "paper"
    sessions.mkdir()
    root = sessions / "ake-session"
    other = sessions / "another-ake-session"
    assert (selection.venue_native_id, selection.selected_rank) == ("AKE-USDT-SWAP", 1)
    slot2 = published.selections["LANE_2"]
    assert slot2.venue_native_id == "SOL-USDT-SWAP"
    monkeypatch.setattr(markets, "C1", int(originals.OBSERVED_UNIX // 60) * 60)
    captures = []
    now = markets.C1 + 62.2
    step = 0
    funding_cut = markets.C1 + 120
    occupied_steps = iter((30, 30, 31, 31))

    outage = OccupiedPaperDnsOutage(root)

    def advance_outage(seconds):
        nonlocal now
        now += seconds
        elapsed[0] += seconds

    def capture(policy, *, label, output, slot, funding_reader=None):
        nonlocal step, now
        assert (slot.lane_id, slot.native_id) == ("LANE_5", "AKE-USDT-SWAP")
        if dns_gap:
            outage.poll(output, advance_outage)
        captures.append(label)
        preparing = "-opening-" in label
        if not preparing:
            step += 1
        inputs = dict(direction=direction, funding_cut=funding_cut, settled_rate="0.0012")
        if (root / "opening-fill.json").exists():
            step = next(occupied_steps)
            fill = json.loads((root / "opening-fill.json").read_bytes())["fill"]
            price = (
                Decimal(fill["mark_price"])
                if step == 30
                else markets._against_position(root / "flat-entry-mark-v2/LANE_5", direction)
            )
            inputs.update(price=price, depth=1000)
        receipts, _, now = markets._observations(step, slot=slot, **inputs)
        # Deliberately separate account-opening FX, current FX, contract mark and spot index.
        for key, price in (("usdc-index", "0.99" if preparing else "1.01"), ("index", "0.03331")):
            response = receipts[key]
            payload = dict(response.payload, data=[dict(response.payload["data"][0], idxPx=price)])
            receipts[key] = replace(
                response,
                payload=payload,
                body_sha256=sha256(json.dumps(payload).encode()).hexdigest(),
            )
        receipts = {
            name: replace(receipt, pretrade_decision_id=f"{label}:{name}")
            for name, receipt in receipts.items()
        }
        bodies = {name: json.dumps(receipt.payload).encode() for name, receipt in receipts.items()}
        with retain_public_paper_sources_v1(output) as retain:
            for name, response in receipts.items():
                retain(name, response, json.dumps(response.payload).encode())
        return bind_zkp_paper_market_v1(
            receipts,
            policy=policy,
            observed_unix=now,
            slot=slot,
            original_bodies=bodies,
            funding_reader=funding_reader,
        )

    monkeypatch.setattr(entry, "_capture", capture)
    monkeypatch.setattr(paper, "_capture", capture)
    monkeypatch.setattr(entry, "time", lambda: now)
    monkeypatch.setattr(paper, "time", lambda: now)
    elapsed = [0]
    monkeypatch.setattr(paper, "monotonic", lambda: elapsed[0])

    def prepare(session, ranking_root=chain["ranking_root"]):
        assert (
            solo.main(
                [
                    "prepare",
                    "--run-root",
                    str(session),
                    "--topology-root",
                    str(topology),
                    "--ranking-root",
                    str(ranking_root),
                    "--universe-root",
                    str(chain["universe_root"]),
                ]
            )
            == 0
        )
        return sessions / (session.name + "-entry") / session.name / "slot-gebunden.json"

    path = prepare(root)
    cfg = json.loads(path.read_bytes())
    assert prepare(root) == path and len(captures) == 1
    other_cfg = json.loads(prepare(other).read_bytes())
    start = ["start", "--run-root", str(root), "--duration-seconds", "600"]
    wrong_source = dict(
        cfg["n5_source"], selection_id=slot2.selection_id, selection_digest=slot2.integrity_digest
    )
    path.write_text(json.dumps(dict(cfg, n5_source=wrong_source)))
    with pytest.raises(SystemExit) as exc:
        solo.main(start)
    assert exc.value.code == 2 and not root.exists()
    for field in ("paper_cap24", "paper_account_opening"):
        path.write_text(json.dumps(dict(cfg, **{field: other_cfg[field]})))
        with pytest.raises(SystemExit) as exc:
            solo.main(start)
        assert exc.value.code == 2 and not root.exists()
    path.write_text(json.dumps(dict(cfg, lane="LANE_2")))
    with pytest.raises(SystemExit):
        solo.main(start)
    assert "SLOT5_PAPER_N5_ASSIGNMENT_REQUIRED" in capsys.readouterr().err
    path.write_text(json.dumps(cfg))
    monkeypatch.setattr(paper, "sleep", lambda delay: elapsed.__setitem__(0, elapsed[0] + delay))

    def reader(stack, policy, slot, *, funding_reader):
        return lambda *, label, output, previous_market: capture(
            policy, label=label, output=output, slot=slot, funding_reader=funding_reader
        )

    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        zkp_paper_continuation_v1 as occupied,
    )

    class Interrupted(Exception):
        pass

    original_write = occupied.immutable_json_v1

    def cut_after_funding(target, record):
        original_write(target, record)
        if target.parent == root / "funding":
            raise Interrupted

    with monkeypatch.context() as cut:
        cut.setattr(occupied, "immutable_json_v1", cut_after_funding)
        with pytest.raises(Interrupted):
            solo.main(start)
    if dns_gap:
        assert len(list((root / "public").glob("*/blocked.json"))) == 2
    journal = files(root / "funding")
    (record,) = [json.loads(data) for data in journal.values()]
    opening = json.loads((root / "opening-fill.json").read_bytes())
    (position,) = opening["accounting"]["positions"]
    close_mark = Decimal("0.033567" if direction == 1 else "0.033433")
    amount = -direction * Decimal(position["quantity"]) * 10 * close_mark * Decimal("0.0012")
    assert Decimal(record["amount_usdt"]) == amount
    assert record["event_id"] == f"paper-funding:AKE-USDT-SWAP:{funding_cut * 1000}"
    assert record["terms"]["episode_id"] == opening["episode_id"]
    assert opening["lane_id"] == "LANE_5"
    assert Decimal(opening["fill"]["notional"]) == (
        Decimal(opening["fill"]["quantity"]) * 10 * Decimal(opening["fill"]["fill_price"])
    )
    profile = json.loads((root / "paper-profile.json").read_bytes())
    assert profile["instrument_binding"]["selection_integrity_digest"] == selection.integrity_digest
    assert Decimal(profile["initial_equity_usdt"]) == Decimal("24.75")
    assert profile["opening_allocation_usdc"] == "25"
    decision = json.loads((root / "initial-result.json").read_bytes())
    review = decision["entry_review"]
    version = root / "instrument-cards" / "LANE_5" / "versions" / review["card_version"]
    card = json.loads((version / "decision.json").read_bytes())["body"]
    assert card["session_id"] == root.name and card["binding"] == profile["instrument_binding"]
    assert card["master_v2"]["decision"] == decision
    inputs = root.with_name(root.name + "-inputs")
    raw_mark = json.loads((inputs / "mark.json").read_bytes())["data"][0]
    assert card["market"]["mark_price"] == float(raw_mark["markPx"])
    assert decision["mark_event_unix"] == int(raw_mark["ts"]) / 1000
    assert decision["c1_open_unix"] + 60 <= decision["mark_event_unix"] <= review["observed_unix"]
    assert (
        decision["source_hashes"]["mark"] == sha256((inputs / "mark.json").read_bytes()).hexdigest()
    )
    assert Decimal(review["available_usdc"]) == Decimal("24.75") / Decimal("1.01")
    assert card["market"]["index_price"] != card["market"]["mark_price"]
    window = (root / "window.json").read_bytes()
    actual_step = occupied.ZkpPaperContinuationV1.step_v1
    statuses = []

    def step_and_check(session, market, **kwargs):
        if not statuses:
            before = session.accounting.portfolio_state().to_dict()
            assert Decimal(before["equity"]) == Decimal(opening["accounting"]["equity"]) + amount
        result = actual_step(session, market, **kwargs)
        statuses.append(result["status"])
        if len(statuses) == 3:
            (root / "STOP").touch()
        return result

    monkeypatch.setattr(occupied.ZkpPaperContinuationV1, "step_v1", step_and_check)
    assert solo.main(["resume", "--run-root", str(root)]) == 0
    assert statuses == ["WAIT", "NET_REVERSAL_BOOKED", "WAITING_FOR_NEW_MARK"]
    assert files(root / "funding") == journal and (root / "window.json").read_bytes() == window
    closeout = json.loads((root / "closeout.json").read_bytes())
    last = closeout["last_booking"]
    assert closeout["last_funding"]["lane_id"] == last["lane_id"] == "LANE_5"
    assert last["accounting"]["applied_fill_ids"] == [
        opening["fill"]["fill_id"],
        last["fill"]["fill_id"],
    ]
    assert last["accounting"]["positions"][0]["side"] == ("short" if direction == 1 else "long")
    assert sorted(p.name for p in (root / "instrument-cards").iterdir()) == ["LANE_5"]
    assert files(source) == n5_before


def test_slot5_funding_receipts_bound_to_original_lane_session_and_clock():
    from datetime import datetime, timezone
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
        Slot5FundingReader,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        IndependentSlot5PaperV1,
    )

    slot = IndependentSlot5PaperV1(
        "LANE_5",
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )
    reader = Slot5FundingReader("session", slot)
    receipts, _, _ = markets._observations(slot=slot)
    now = float(markets.C1 + 100)
    for poll, exchange_age, receipt_age in (("first", 180, 15), ("second", 190, 0)):
        row = dict(receipts["funding"].payload["data"][0], ts=str(int((now - exchange_age) * 1000)))
        payload = {"code": "0", "data": [row]}
        body = json.dumps(payload).encode()
        capture = f"session:{poll}"
        funding = replace(
            receipts["funding"],
            payload=payload,
            body_sha256=sha256(body).hexdigest(),
            pretrade_decision_id=capture + ":funding",
            acquired_at_utc=datetime.fromtimestamp(now - receipt_age, timezone.utc).isoformat(),
        )
        observations = {
            "mark": replace(receipts["mark"], pretrade_decision_id=capture + ":mark"),
            "funding": funding,
        }
        selected = reader.choose(observations, {"funding": body}, now - receipt_age)
        if poll == "first":
            assert selected is None
    selected.validate(slot, now, "session:second:mark")
    assert selected.evidence()["lane"] == "LANE_5"
    assert selected.evidence()["selected"]["request_id"] == "session:first:funding"
    for wrong_slot, clock, request in (
        (replace(slot, lane_id="LANE_2"), now, "session:second:mark"),
        (slot, now + 0.001, "session:second:mark"),
        (slot, now, "foreign:second:mark"),
    ):
        with pytest.raises(ValueError):
            selected.validate(wrong_slot, clock, request)
