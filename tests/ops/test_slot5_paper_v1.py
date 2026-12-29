import json
import socket
from dataclasses import replace
from decimal import Decimal, Inexact, localcontext
from hashlib import sha256

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops import slot5_paper_v1 as solo
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import (
    read_xperp_paper_episode_outcome_v1,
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


@pytest.mark.parametrize(
    ("direction", "dns_gap", "gap", "regressed"),
    [
        (1, False, False, True),
        (1, False, False, False),
        (-1, False, False, False),
        (1, True, False, False),
        (1, False, True, False),
        (-1, False, True, False),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_independent_slot5_booking_funding_resume_reversal(
    tmp_path, monkeypatch, capsys, direction, dns_gap, gap, regressed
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
    occupied_steps = iter((28, 30, 31, 32) if gap else (30, 30, 31, 31))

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
                if step in (28, 30)
                else markets._against_position(root / "flat-entry-mark-v2/LANE_5", direction)
            )
            if gap and step >= 30:
                scope = markets.restore_layered_core_episode_v1(root / "flat-entry-mark-v2/LANE_5")
                multiple = 3 if step == 31 else 6
                price = Decimal(
                    str(
                        round(
                            scope.running_reference.reference_price_r_t
                            - direction * multiple * max(scope.scope.d_t, 0.00001),
                            5,
                        )
                    )
                )
            inputs.update(price=price, depth=1000)
        receipts, _, now = markets._observations(step, slot=slot, **inputs)
        if regressed and label == root.name + ":0":
            response = receipts["funding"]
            payload = dict(
                response.payload,
                data=[dict(response.payload["data"][0], ts=str(int((now - 350) * 1000)))],
            )
            receipts["funding"] = replace(
                response,
                payload=payload,
                body_sha256=sha256(json.dumps(payload).encode()).hexdigest(),
            )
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
        if gap and step == 30:
            raise ValueError("ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID")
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
    start = ["start", "--run-root", str(root), "--duration-seconds", "7200" if regressed else "600"]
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

    if gap:
        from threading import Event
        from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
            Slot2PaperDdoHandoff,
        )

        writing, release = Event(), Event()
        store = Slot2PaperDdoHandoff._store

        def delayed_store(handoff, packet):
            assert handoff.lane == "LANE_5"
            writing.set()
            if not release.wait(15):
                raise TimeoutError("DDO held up Slot 5")
            return store(handoff, packet)

        monkeypatch.setattr(Slot2PaperDdoHandoff, "_store", delayed_store)
        original = occupied.ZkpPaperContinuationV1.step_v1
        statuses = []

        def follow(host, market, **kwargs):
            if step == 31 and not host.last_funding:
                (observation,) = (root / "public").glob("*/scope-observation.json")
                evidence = json.loads(observation.read_bytes())
                assert evidence["status"] == "OBSERVED" and evidence["switched"]
                assert evidence["authority"] == "NONE"
                assert not files(root / "funding") and not files(root / "reversals")
                del host._slot2_observation
            result = original(host, market, **kwargs)
            statuses.append(result["status"])
            if result["status"] == "SCOPE_RECHECK":
                assert result["held"] == ("long" if direction == 1 else "short")
                assert result["observed"] != result["projected"]
                assert len(host.accounting.funding_events) == len(host.fills) == 1
                assert not files(root / "reversals")
            if step == 32:
                assert result["status"] == "NET_REVERSAL_BOOKED"
                assert writing.wait(5)
                assert not files(root / "slot5-ddo/receipts")
                release.set()
                (root / "STOP").touch()
            return result

        monkeypatch.setattr(occupied.ZkpPaperContinuationV1, "step_v1", follow)
        assert solo.main(start) == 0
        assert statuses == ["WAIT", "FUNDING_BOOKED", "SCOPE_RECHECK", "NET_REVERSAL_BOOKED"]
        reviews = [
            json.loads(path.read_bytes()) for path in (root / "slot5-scope/reviews").glob("*.json")
        ]
        assert sorted(row["veto"] for row in reviews) == [False, True]
        assert len(files(root / "reversals")) == len(files(root / "confirmations")) == 1
        assert not (root / "slot2-scope").exists()
        _verify_slot5_booking(root, direction)
        return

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
    from pathlib import Path
    from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
        PROOF,
        verify_initial,
    )

    verify_initial(root, profile)
    proof = profile[PROOF]
    assert (
        proof["current"]["body_sha256"]
        == sha256((inputs / "funding.json").read_bytes()).hexdigest()
    )
    assert proof["funding_sha256"] == decision["source_hashes"]["funding"]
    prepared = Path(cfg["paper_account_opening"]["market_dir"])
    if regressed:
        pair = decision["funding_selection"]
        assert pair == proof["funding_selection"] and pair["current"] == proof["current"]
        assert pair["selected"]["request_id"].startswith(root.name + ":slot5-opening-")
        assert (
            pair["selected"]["body_sha256"]
            == proof["funding_sha256"]
            == sha256((prepared / "funding.json").read_bytes()).hexdigest()
        )
        assert pair["current"]["exchange_ms"] < pair["selected"]["exchange_ms"]
        for file in (
            prepared / "receipts.json",
            prepared / "funding.json",
            inputs / "funding.json",
            inputs / "mark.json",
        ):
            raw = file.read_bytes()
            file.write_bytes(raw + b" ")
            with pytest.raises(ValueError, match="SLOT5_FUNDING"):
                verify_initial(root, profile)
            file.write_bytes(raw)
    else:
        assert (
            "funding_selection" not in decision
            and proof["funding_sha256"] == proof["current"]["body_sha256"]
        )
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
    if regressed:
        from scripts.ops.scheduled_test_slots_v1 import host

        digest = host.verify_profile(host.profile_path(root), cfg)
        started = json.loads(window)["started_at"]
        with monkeypatch.context() as replay:
            replay.setattr(host.time, "time", lambda: started + 7200)
            args = (5, root, cfg, revision, digest, started)
            assert host.read_completion(*args) == closeout["status"]
            result = root / "initial-result.json"
            original = result.read_bytes()
            result.write_text(json.dumps(dict(decision, funding_selection=None)))
            with pytest.raises(ValueError, match="SLOT5_FUNDING_RESULT_CHANGED"):
                host.read_completion(*args)
            result.write_bytes(original)
    last = closeout["last_booking"]
    assert closeout["last_funding"]["lane_id"] == last["lane_id"] == "LANE_5"
    from tests.ops.slot_economics_execution_checks import check_paper_execution, check_paper_capital

    row, returned = check_paper_execution(root, 5)
    check_paper_capital(root, row, returned, monkeypatch, tmp_path, 5)
    assert last["accounting"]["applied_fill_ids"] == [
        opening["fill"]["fill_id"],
        last["fill"]["fill_id"],
    ]
    assert last["accounting"]["positions"][0]["side"] == ("short" if direction == 1 else "long")
    assert sorted(p.name for p in (root / "instrument-cards").iterdir()) == ["LANE_5"]
    assert files(source) == n5_before
    _verify_slot5_booking(root, direction)


def _verify_slot5_booking(root, direction):
    last = json.loads((root / "closeout.json").read_bytes())["last_booking"]
    (path,) = (root / "reversals").glob("*.json")
    plan = json.loads(path.read_bytes())["plan"]
    assert "slot2_book" not in plan
    proof = plan["slot5_book"]
    fill = last["fill"]
    assert fill["side"] == ("SELL" if direction == 1 else "BUY")
    levels = json.loads(proof["sources"]["book"]["body"])["data"][0][
        "bids" if direction == 1 else "asks"
    ]
    qty = Decimal(fill["quantity"])
    assert qty == abs(Decimal(plan["target_contracts"]) - Decimal(plan["current_contracts"]))
    best = Decimal(levels[0][1])
    assert best < qty
    total = best * Decimal(levels[0][0]) + (qty - best) * Decimal(levels[1][0])
    assert Decimal(proof["total"]) == total
    assert Decimal(fill["fill_price"]) == total / qty
    assert Decimal(fill["notional"]) == total * 10
    assert Decimal(fill["fee"]) == total * 10 / 2000
    assert fill["event_time_unix"] == proof["event_time_unix"]
    assert last["orders_sent"] == last["permits_created"] == 0
    assert not (root / "slot2-ddo").exists()
    status = json.loads((root / "slot5-ddo/status.json").read_bytes())
    assert status["status"] == "DDO_VERIFIED"
    assert status["context"]["lane"] == "LANE_5" and status["context"]["session"] == root.name
    receipts = [
        json.loads(path.read_bytes()) for path in (root / "slot5-ddo/receipts").glob("*.json")
    ]
    assert sum(r["decision"] == plan["decision_id"] for r in receipts) == 1
    _verify_archive_decimal_context(root, last["previous_episode_id"])


def _verify_archive_decimal_context(root, episode_id):
    expected = read_xperp_paper_episode_outcome_v1(root, episode_id)
    for precision in (34, 64, 9):
        with localcontext() as caller:
            caller.prec = precision
            caller.traps[Inexact] = precision == 9
            caller.clear_flags()
            assert read_xperp_paper_episode_outcome_v1(root, episode_id) == expected
            assert caller.prec == precision
            assert not any(caller.flags.values())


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


def _matched_slots():
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        IndependentSlot5PaperV1,
        RankedPaperSlotV1,
    )

    instrument = (
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )
    return RankedPaperSlotV1("LANE_2", *instrument), IndependentSlot5PaperV1("LANE_5", *instrument)


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("expired", [None, "continuation", "fill"])
def test_slot5_matches_slot2_on_identical_mark_and_book(tmp_path, direction, expired):
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
        ZkpPaperContinuationV1,
        canonical_digest_v1,
    )

    def exercise(slot):
        root = tmp_path.resolve() / slot.lane_id / "same-session"
        root.parent.mkdir()
        args = dict(root=root, repo=markets.REPO, revision="f" * 40, slot=slot)

        def packet(i, **kw):
            return markets._market(
                i, slot=slot, direction=direction, funding_cut=markets.C1 + 120, **kw
            )

        def resume():
            return ZkpPaperContinuationV1(**args, resume_slot2=True)

        def apply(host, m, delay=0.01):
            return host.step_v1(m, clock=lambda: m.observed_unix + delay)

        entry_host = ZkpPaperEntryV1(**args, initial_market=packet(0), duration=7200)
        trace = []
        for i in range(7):
            first = apply(entry_host, packet(i))
            trace.append(first["status"])
            if first["status"] == "FIRST_FILL_BOOKED":
                break
        assert trace[-1] == "FIRST_FILL_BOOKED"
        host = resume()
        assert apply(host, packet(28, price=packet(i + 1).mark))["status"] == "WAIT"
        price = markets._against_position(host.cursor_root, direction)
        assert (
            apply(host, packet(29, price=price, depth=1000, settled_rate=""))["status"]
            == "FUNDING_WAIT"
        )
        market = packet(30, price=price, depth=1000, settled_rate="0.0012")
        funding = apply(host, market)
        assert funding["status"] == "FUNDING_BOOKED" and len(host.fills) == 1
        host = resume()
        if expired:
            if expired == "continuation":
                denied = apply(host, market, 6)
                assert denied["status"] == "BLOCKED"
                assert denied["reason"] == "PAPER_PRICE_EXPIRED_AT_CONTINUATION"
            else:
                # The funding (when present) and index clocks are still fresh.
                # Only the later fill check sees the six-second delay.
                checks = 1 + int(market.funding_deadline is not None)
                times = iter([market.observed_unix + 0.01] * checks + [market.observed_unix + 6])
                denied = host.step_v1(market, clock=lambda: next(times))
                assert denied["status"] == "REVERSAL_BLOCKED"
                assert "ZKP_PAPER_MARKET_EXPIRED_AT_FILL" in denied["reason_codes"]
            assert len(host.fills) == 1
            host = resume()
            market = packet(34, price=price, depth=1000, settled_rate="0.0012")
        result = apply(host, market, 0.09)
        assert result["status"] == "NET_REVERSAL_BOOKED"
        restored = resume()
        assert restored.last_receipt == result
        assert apply(restored, market)["status"] == "WAITING_FOR_NEW_MARK"
        assert len(restored.fills) == 2 and len(restored.accounting.funding_events) == 1
        (path,) = (root / "reversals").glob("*.json")
        original = path.read_bytes()
        record = json.loads(original)
        # Losing the entire booking must not silently restore the opening
        # side, even if the successor directory was lost with it.
        successor = root / "episodes" / result["episode_id"]
        parked = root / "parked-successor"
        path.unlink()
        with pytest.raises(ValueError, match="RANKED_PAPER_REVERSAL_CHAIN_INCOMPLETE"):
            resume()
        successor.rename(parked)
        with pytest.raises(ValueError, match="RANKED_PAPER_REVERSAL_CHAIN_INCOMPLETE"):
            resume()
        parked.rename(successor)
        path.write_bytes(original)
        assert resume().last_receipt == result
        if slot.lane_id == "LANE_5":
            for fault in ("foreign", "mixed", "fee", "book"):
                changed = json.loads(original)
                plan = changed["plan"]
                if fault == "foreign":
                    plan["slot2_book"] = plan.pop("slot5_book")
                elif fault == "mixed":
                    plan["slot2_book"] = plan["slot5_book"]
                elif fault == "fee":
                    changed["fill"]["fee"] = "0"
                else:
                    plan["slot5_book"]["sources"]["book"]["body"] += " "
                changed["fill"]["fill_id"] = "direct-reversal:" + canonical_digest_v1(plan)
                path.write_text(json.dumps(changed))
                with pytest.raises(ValueError, match="REVERSAL|FOREIGN_LANE_BOOK"):
                    resume()
            path.write_bytes(original)
            assert resume().last_receipt == result

        def economics(row):
            return {k: v for k, v in row["fill"].items() if k != "fill_id"}

        return (
            trace,
            economics(first),
            price,
            funding["amount_usdt"],
            record["plan"]["scope_distance"],
            economics(result),
            result["accounting"]["equity"],
        )

    two, five = _matched_slots()
    assert exercise(two) == exercise(five)


def test_slot5_poll_schedule_and_lane_separation(tmp_path):
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_reversal_v1 import (
        ranked_book_required_v1,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        RankedPaperSlotV1,
        UP_PAPER_SLOT,
    )
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_master_v2_ddo_learning_capture_join_v1 as core,
    )

    two, five = _matched_slots()
    assert not ranked_book_required_v1(RankedPaperSlotV1(**vars(five)))
    assert not ranked_book_required_v1(UP_PAPER_SLOT)
    assert not ranked_book_required_v1(replace(five, lane_id="LANE_2"))
    for native in (two.native_id, UP_PAPER_SLOT.native_id):
        for occupied in (False, True):
            for elapsed in (None, 0.02, 0.3):
                for captured in (True, False):
                    args = dict(captured=captured, elapsed=elapsed, occupied=occupied)
                    assert paper._next_poll_delay(
                        replace(two, native_id=native), **args
                    ) == paper._next_poll_delay(replace(five, native_id=native), **args)
    own = tmp_path / "a" / "LANE_5" / "ddo.jsonl"
    observer = core.Slot2PaperObserverV1(own, lane="LANE_5")
    bind = core.build_productive_ddo_capture_binding_v1
    with core.paper_ddo_writer_scope_v1(observer):
        assert bind(ledger_path=own) is observer.capture
        for other in (tmp_path / "a" / "LANE_2" / own.name, tmp_path / "b" / "LANE_5" / own.name):
            foreign = bind(ledger_path=other)
            assert foreign is not observer.capture and foreign.ledger_path is None


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("direction", [1, -1])
def test_ranked_paper_missing_booking_stops_before_next_poll(
    tmp_path, monkeypatch, capsys, lane, direction
):
    """Stop after the public result and observer flush, before session closeout."""
    from tests.ops import test_slot2_paper_v1 as slot2

    class Interrupted(Exception):
        pass

    roots = []
    write = paper.immutable_json_v1

    def interrupt(path, record):
        if path.name == "closeout.json":
            roots.append(path.parent)
            raise Interrupted
        write(path, record)

    monkeypatch.setattr(paper, "immutable_json_v1", interrupt)
    with pytest.raises(Interrupted):
        if lane == 2:
            slot2.test_slot2_alone_from_published_n5_through_paper_host(
                tmp_path,
                monkeypatch,
                capsys,
                "funding-gap-long" if direction == 1 else "funding-gap-short",
            )
        else:
            test_independent_slot5_booking_funding_resume_reversal(
                tmp_path, monkeypatch, capsys, direction, False, True, False
            )
    (root,) = roots
    assert root.is_relative_to(tmp_path.resolve())
    (root / "STOP").unlink()
    (booking,) = (root / "reversals").glob("*.json")
    (confirmation,) = (root / "confirmations").glob("*.json")
    assert (
        json.loads(booking.read_bytes())["fill"]["fill_id"]
        == json.loads(confirmation.read_bytes())["fill_id"]
    )
    booking.unlink()
    monkeypatch.setattr(paper, "immutable_json_v1", write)

    def reader(*args, **kwargs):
        def forbidden(**kw):
            pytest.fail("polled with an incomplete reversal chain")

        return forbidden

    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    before = files(root / "episodes")
    driver = slot2.solo if lane == 2 else solo
    for keep_confirmation in (True, False):
        if not keep_confirmation:
            confirmation.unlink()
        capsys.readouterr()
        with pytest.raises(SystemExit) as exc:
            driver.main(["resume", "--run-root", str(root)])
        assert exc.value.code == 2
        assert "RANKED_PAPER_REVERSAL_CHAIN_INCOMPLETE" in capsys.readouterr().err
        assert files(root / "episodes") == before
        assert not booking.exists() and not (root / "closeout.json").exists()


def test_slot5_opening_is_single_use_and_bounded(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from src.ops.bounded_peaktrade_system_composition_v1 import slot5_paper_funding_v1 as funding

    two, slot = _matched_slots()
    with pytest.raises(ValueError):
        funding.Slot5FundingReader("s", two)
    receipts, _, _ = markets._observations(0, slot=slot)
    now = float(markets.C1 + 100)

    def get(label, age, delay, **changes):
        row = dict(
            receipts["funding"].payload["data"][0], ts=str(int((now - age) * 1000)), **changes
        )
        payload = {"code": "0", "data": [row]}
        body = json.dumps(payload).encode()
        receipt = replace(
            receipts["funding"],
            pretrade_decision_id=label + ":funding",
            acquired_at_utc=datetime.fromtimestamp(now - delay, timezone.utc).isoformat(),
            payload=payload,
            body_sha256=sha256(body).hexdigest(),
        )
        return funding.FundingGet(receipt, body)

    def choose(reader, source):
        mark = replace(
            receipts["mark"],
            pretrade_decision_id=source.receipt.pretrade_decision_id.removesuffix("funding")
            + "mark",
        )
        return reader.choose(
            {"mark": mark, "funding": source.receipt}, {"funding": source.body}, now
        )

    def seed(age=180, delay=15):
        prior = get("s:slot5-opening-stamp", age, delay)
        monkeypatch.setattr(funding, "_prepared", lambda *args: (prior, prior.received))
        reader = funding.Slot5FundingReader("s", slot)
        reader.prepare_initial(tmp_path / "s", {"paper_account_opening": {funding.PIN: "fixture"}})
        return reader

    stale = get("s:0", 351, 0)
    reader = seed()
    assert choose(reader, stale).deadline == now
    assert choose(reader, get("s:1", 351, 0)) is None
    assert choose(seed(4, 2), get("s:0", 10, 0)) is None
    assert choose(funding.Slot5FundingReader("s", slot), stale) is None
    for candidate in (
        get("s:1", 351, 0),
        get("other:0", 351, 0),
        get("s:0", 351, 0, fundingRate="0.987"),
        get("s:0", 351, 0, nextFundingTime="123"),
    ):
        with pytest.raises(ValueError):
            choose(seed(), candidate)
    for reader in (seed(181, 10), seed(170, 16)):
        with pytest.raises(ValueError):
            choose(reader, stale)
