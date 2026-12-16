import json
import multiprocessing
import os
import shutil
import socket
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops import slot2_paper_v1 as solo
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
)
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.ranked_slot_run_source_v1 import read_recorded_paper_slot_v1
from tests.ops import test_single_selected_future_runtime_binding_v1 as originals
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops.test_checked_lane_selection_publication_v1 import (
    DurableLaneAssignmentSingleWriterV1,
    _membership,
    _rank,
    checkpoint_root_for,
    publication,
)


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "interruption",
    [
        None,
        "retained-universe-generation",
        "opening-receipt",
        "new-ranking-after-plan",
        "new-ranking-before-receipt",
        "new-ranking-pending",
        "long-held-position",
        "reversal-identity",
        "before-booking",
        "after-booking",
        "expired-before-booking",
        "expired-after-booking",
        "funding-long",
        "funding-short",
        "funding-gap-long",
        "funding-gap-short",
        "funding-handoff-long",
        "funding-handoff-short",
        "funding-stale-long",
        "funding-boundary-short",
        "funding-stop-short",
        "funding-pair-long",
        "funding-pair-short",
        "funding-negative-long",
        "funding-negative-short",
        "funding-zero-long",
        "funding-zero-short",
        "funding-missing-rate-long",
        "funding-missing-rate-short",
        "funding-unconfirmed-mark-long",
        "funding-unconfirmed-mark-short",
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_slot2_alone_from_published_n5_through_paper_host(
    tmp_path, monkeypatch, capsys, interruption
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
        for base in ("ETH", "AKE")
    ]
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
            membership=_membership(ranking.to_dict(), [ids["ETH-USDT-SWAP"], ids["AKE-USDT-SWAP"]]),
            ranking_snapshot=ranking.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=originals.OBSERVED_UNIX,
        )
    finally:
        writer.release()
    n5_before = files(source)
    selection = published.selections["LANE_2"]
    sessions = tmp_path / "paper"
    sessions.mkdir()
    root = sessions / "ake-session"
    other = sessions / "another-ake-session"
    assert selection.venue_native_id == "AKE-USDT-SWAP"
    monkeypatch.setattr(markets, "C1", int(originals.OBSERVED_UNIX // 60) * 60)
    captures = []
    now = markets.C1 + 62.2
    step = 0
    funding_case = (interruption or "").startswith("funding-")
    direction = -1 if (interruption or "").endswith("-short") else 1
    funding_variant = (interruption or "").removeprefix("funding-").rpartition("-")[0]
    realized_rate = {"negative": "-0.0012", "zero": "0"}.get(funding_variant, "0.0012")

    def capture(policy, *, label, output, slot, funding_reader=None, funding_fault=None):
        nonlocal step, now
        assert (slot.lane_id, slot.native_id) == ("LANE_2", "AKE-USDT-SWAP")
        captures.append(label)
        preparing = "-opening-" in label
        if not preparing:
            step += 1
        inputs = {"direction": direction, "funding_cut": markets.C1 + 1200}
        if funding_case:
            inputs.update(funding_cut=markets.C1 + 120, settled_rate=realized_rate)
            if (root / "opening-fill.json").exists():
                opening = json.loads((root / "opening-fill.json").read_bytes())
                inputs.update(price=Decimal(opening["fill"]["mark_price"]), depth=1000)
                # First incomplete settlement packet, then the complete packet repeated on resume.
                step = 29 if funding_fault else 30
                if funding_fault == "missing-rate":
                    inputs["settled_rate"] = ""
        receipts, _, now = markets._observations(step, slot=slot, **inputs)
        if funding_fault == "unconfirmed-mark":
            response = receipts["mark-candles"]
            preceding_minute = str((inputs["funding_cut"] - 60) * 1000)
            rows = [
                [*row[:-1], "0"] if row[0] == preceding_minute else row
                for row in response.payload["data"]
            ]
            assert rows != response.payload["data"]
            payload = dict(response.payload, data=rows)
            receipts["mark-candles"] = replace(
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

    def sleep(seconds):
        elapsed[0] += seconds
        if (root / "opening-fill.json").exists():
            (root / "STOP").touch()

    monkeypatch.setattr(paper, "sleep", sleep)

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
    if interruption == "retained-universe-generation":
        from scripts.ops import publish_n5_retained_generation_v1 as rollover

        second = tmp_path / "next-generation"
        second.mkdir()
        t2 = originals.OBSERVED_UNIX + 60
        synth = originals.synthesize_ready_feature_production_snapshot_v1

        def features(universe):
            ake = ids["AKE-USDT-SWAP"]
            return synth(universe, volatility_by_id={ake: 0.09}, amplitude_by_id={ake: 0.15})

        with monkeypatch.context() as tick:
            tick.setattr(originals, "SOURCE_EVENT", str(int(originals.SOURCE_EVENT) + 60_000))
            tick.setattr(originals, "OBSERVED_UNIX", t2)
            tick.setattr(originals, "synthesize_ready_feature_production_snapshot_v1", features)
            chain = originals._build_chain(second, rows)
        previous = topology
        topology = second / "topology"
        args = [
            "--previous-topology",
            str(previous),
            "--topology-root",
            str(topology),
            "--ranking-root",
            str(chain["ranking_root"]),
            "--universe-root",
            str(chain["universe_root"]),
        ]
        monkeypatch.setattr(rollover, "time", lambda: t2)
        mixed = list(args)
        mixed[mixed.index("--universe-root") + 1] = str(source / "universe")
        with pytest.raises(ValueError, match="N5_RETAINED_NEW_GENERATION_REQUIRED"):
            rollover.main(mixed)
        assert not topology.exists()

        def before_finish(**kwargs):
            raise OSError("offline interruption before N5 completion")

        with monkeypatch.context() as cut:
            cut.setattr(publication, "finish_selection_publication_v1", before_finish)
            with pytest.raises(OSError, match="offline interruption"):
                rollover.main(args)
        assert rollover.load_pending_selection_publication_v1(topology)
        with pytest.raises(SystemExit) as blocked:
            prepare(sessions / "new-ake", chain["ranking_root"])
        assert (
            blocked.value.code == 2
            and "RANKED_SLOT_GLOBAL_PUBLICATION_REQUIRED" in capsys.readouterr().err
        )
        rollover.main(args)
        complete = files(topology)
        rollover.main(args)
        assert files(topology) == complete
        next_profile = json.loads(prepare(sessions / "new-ake", chain["ranking_root"]).read_bytes())
        assigned, _ = solo.read_ranked_paper_slot_v1(next_profile)
        assert (assigned.selection.venue_native_id, assigned.selection.selected_rank) == (
            "AKE-USDT-SWAP",
            1,
        )
        assert assigned.lane_id == "LANE_2"
        assert assigned.universe_id != ranking.universe_snapshot_id
        assert assigned.selection.ranking_snapshot_id != ranking.ranking_snapshot_id
        assert assigned.selection.integrity_digest != selection.integrity_digest
        cap = Path(next_profile["paper_cap24"]["root"])
        evidence = json.loads(
            (cap / "single_selected_future_runtime_binding_result_v1.json").read_bytes()
        )
        assert (
            evidence["gate"]["bound"]["selection_integrity_digest"]
            == assigned.selection.integrity_digest
        )
        assert files(source) == n5_before
        return
    assert prepare(root) == path and len(captures) == 1
    foreign = json.loads(prepare(other).read_bytes())
    cfg = json.loads(path.read_bytes())
    start = [
        "start",
        "--run-root",
        str(root),
        "--duration-seconds",
        "600" if funding_case else "60",
    ]
    before_attempts = list(captures)

    def denied(reason):
        with pytest.raises(SystemExit) as exc:
            solo.main(start)
        assert exc.value.code == 2 and reason in capsys.readouterr().err
        assert not root.exists() and not root.with_name(root.name + "-inputs").exists()
        assert captures == before_attempts

    for key in ("paper_entry_admission", "paper_cap24", "paper_account_opening"):
        path.write_text(json.dumps({k: v for k, v in cfg.items() if k != key}))
        denied("SLOT2_PAPER_SESSION_EVIDENCE_REQUIRED")
    path.write_text(json.dumps(dict(cfg, paper_account_opening=foreign["paper_account_opening"])))
    denied("PAPER_ACCOUNT_OPENING_SESSION")
    path.write_text(json.dumps(dict(cfg, lane="LANE_5")))
    denied("SLOT2_PAPER_N5_ASSIGNMENT_REQUIRED")
    path.write_text(json.dumps(cfg))
    opening = Path(cfg["paper_account_opening"]["path"])
    opening_bytes = opening.read_bytes()
    opening.unlink()
    denied("paper-opening.json")
    foreign_account = foreign["paper_account_opening"]
    opening.write_bytes(Path(foreign_account["path"]).read_bytes())
    path.write_text(
        json.dumps(
            dict(
                cfg,
                paper_account_opening=dict(
                    cfg["paper_account_opening"], digest=foreign_account["digest"]
                ),
            )
        )
    )
    denied("PAPER_ACCOUNT_OPENING_SCOPE")
    opening.write_bytes(opening_bytes)
    path.write_text(json.dumps(cfg))
    # Replace even the manifest and the declared result digest with the other
    # session's genuine Cap24 for the same instrument and identical selection.
    cap = Path(cfg["paper_cap24"]["root"])
    saved = cap.with_name("saved-cap24")
    cap.rename(saved)
    denied("MANIFEST")
    shutil.copytree(foreign["paper_cap24"]["root"], cap)
    path.write_text(json.dumps(dict(cfg, paper_cap24=dict(foreign["paper_cap24"], root=str(cap)))))
    denied("PAPER_ENTRY_CAP24_SCOPE")
    shutil.rmtree(cap)
    saved.rename(cap)
    path.write_text(json.dumps(cfg))

    with monkeypatch.context() as expired:
        expired.setattr(
            paper,
            "time",
            lambda: (
                datetime.fromisoformat(selection.valid_until.replace("Z", "+00:00")).timestamp() + 1
            ),
        )
        denied("RANKED_SLOT_CAP23_OUTSIDE_SELECTION_WINDOW")

    if interruption == "long-held-position":
        verify_long_held_position(root, start, capture, monkeypatch)
    elif funding_variant == "gap":
        verify_scope_gap(root, start, capture, monkeypatch, direction)
    elif funding_variant in ("handoff", "stale", "stop", "boundary"):
        verify_settlement_handoff(root, start, capture, monkeypatch, direction, funding_variant)
    elif funding_variant == "pair":
        verify_two_funding_reversal(root, start, capture, monkeypatch, direction)
    elif funding_case:
        fault = funding_variant if funding_variant in ("missing-rate", "unconfirmed-mark") else None
        verify_funding_resume(root, start, capture, monkeypatch, direction, fault, realized_rate)
    elif interruption and interruption not in (
        "opening-receipt",
        "new-ranking-after-plan",
        "new-ranking-before-receipt",
        "new-ranking-pending",
    ):
        verify_partial_reversal_resume(root, start, capture, monkeypatch, interruption)
    elif interruption:
        from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as writer

        class Interrupted(Exception):
            pass

        write = writer.immutable_json_v1

        def interrupt(path, record):
            if interruption == "new-ranking-after-plan" and path.name == "opening-plan.json":
                write(path, record)
                raise Interrupted
            if path.name == "opening-fill.json":
                raise Interrupted
            return write(path, record)

        with monkeypatch.context() as crash:
            crash.setattr(writer, "immutable_json_v1", interrupt)
            with pytest.raises(Interrupted):
                solo.main(start)
        window = (root / "window.json").read_bytes()
        assert not (root / "opening-fill.json").exists()
        plan = json.loads((root / "opening-plan.json").read_bytes())
        if interruption == "new-ranking-pending":
            from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
                FAILURE_PUBLICATION_PENDING,
                load_pending_selection_publication_v1,
            )

            prior_ranking = tmp_path / "original-ranking"
            shutil.copytree(chain["ranking_root"], prior_ranking)

            def interrupt_n5(**kwargs):
                raise Interrupted

            with monkeypatch.context() as crash:
                crash.setattr(publication, "finish_selection_publication_v1", interrupt_n5)
                with pytest.raises(Interrupted):
                    publish_second_ranking(chain, ranking, published, topology, revision, cfg)
            assert load_pending_selection_publication_v1(topology)
            n5_before = files(source)
            for ranking_root in (prior_ranking, chain["ranking_root"]):
                with pytest.raises(SystemExit) as blocked:
                    prepare(sessions / "next-session", ranking_root)
                assert blocked.value.code == 2
                assert FAILURE_PUBLICATION_PENDING in capsys.readouterr().err
        elif interruption.startswith("new-ranking-"):
            publish_second_ranking(chain, ranking, published, topology, revision, cfg)
            n5_before = files(source)
        (root / "STOP").touch()
        assert solo.main(["resume", "--run-root", str(root)]) == 0
        booking = json.loads((root / "opening-fill.json").read_bytes())
        assert booking["fill"] == plan["fill"]
        assert booking["accounting"]["fill_count"] == 1
        assert (root / "window.json").read_bytes() == window
    else:
        assert solo.main(start) == 0
    profile = json.loads((root / "paper-profile.json").read_bytes())
    assert profile["ranked_config"] == cfg
    assert profile["instrument_binding"]["selection_integrity_digest"] == selection.integrity_digest
    decision = json.loads((root / "initial-result.json").read_bytes())
    assert decision["entry_review"]["lane_id"] == "LANE_2"
    assert decision["entry_review"]["venue_native_id"] == "AKE-USDT-SWAP"
    assert sorted(p.name for p in (root / "instrument-cards").iterdir()) == ["LANE_2"]
    assert {p.name for p in sessions.iterdir()} == {
        root.name,
        root.name + "-entry",
        root.name + "-inputs",
        other.name + "-entry",
    }
    assert files(source) == n5_before
    verify_paper_delivery(root, profile, selection, direction)
    resume = ["resume", "--run-root", str(root)]
    previous_captures = list(captures)
    closed = files(root)
    path.write_text(json.dumps(foreign))
    with pytest.raises(SystemExit) as exc:
        solo.main(resume)
    assert (
        exc.value.code == 2 and "SLOT2_PAPER_ORIGINAL_SESSION_REQUIRED" in capsys.readouterr().err
    )
    path.write_text(json.dumps(cfg))
    assert solo.main(resume) == 0
    assert files(root) == closed and captures == previous_captures
    if interruption == "new-ranking-pending":
        assert files(source) == n5_before
        publish_second_ranking(chain, ranking, published, topology, revision, cfg)
        next_config = json.loads(prepare(sessions / "next-session").read_bytes())
        assert next_config["n5_source"]["selection_digest"] != selection.integrity_digest


def publish_second_ranking(chain, ranking, published, topology, revision, cfg):
    from src.ops.productive_futures_ranking_producer_v1.models_v1 import (
        ProductiveFuturesRankingSnapshotV1,
    )

    now = originals.OBSERVED_UNIX + 1
    fresh = _rank(ranking.to_dict(), ranking.ranked_candidates[0].canonical_instrument_id, now)
    rank_writer = originals.ProductiveRankingSingleWriterV1(
        state_root=chain["ranking_root"], writer_identity="offline", session_id="second"
    )
    rank_writer.acquire(now_unix=now)
    try:
        originals.persist_ranking_bundle_atomic_v1(
            state_root=chain["ranking_root"],
            writer=rank_writer,
            snapshot=ProductiveFuturesRankingSnapshotV1.from_dict(fresh),
            evidence={"ok": True},
        )
    finally:
        rank_writer.release()
    members = [slot.canonical_instrument_id for slot in published.topology.occupied_slots()]
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))
    writer.acquire()
    try:
        publication.publish_checked_lane_selections_v1(
            membership=_membership(
                fresh, members, bootstrap=False, prior=published.topology.membership_instance_id
            ),
            ranking_snapshot=fresh,
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=now,
        )
    finally:
        writer.release()
    current = solo.current_global_run_config_v1(
        cfg,
        topology_root=topology,
        ranking_root=chain["ranking_root"],
        universe_root=chain["universe_root"],
        revision=revision,
    )
    assignment, _ = solo.read_ranked_paper_slot_v1(current)
    assert assignment.selection.ranking_snapshot_id == fresh["ranking_snapshot_id"]
    assert assignment.selection.integrity_digest != cfg["n5_source"]["selection_digest"]


def verify_long_held_position(root, start, capture, monkeypatch):
    observations = markets._observations
    opening_step = 0
    packet_steps = iter(("hold", "funding", "aged", "reverse", "repeat"))
    phase = None
    reversal_mark = None

    def observed(step, **kwargs):
        nonlocal opening_step, phase, reversal_mark
        kwargs.update(funding_cut=markets.C1 + 120, settled_rate="0")
        opening = root / "opening-fill.json"
        if opening.exists():
            phase = next(packet_steps)
            step = {
                "hold": opening_step + 1,
                "funding": 30,
                "aged": opening_step + 1801,
                "reverse": opening_step + 1802,
                "repeat": opening_step + 1802,
            }[phase]
            if phase == "reverse":
                reversal_mark = markets._against_position(root / "flat-entry-mark-v2/LANE_2", 1)
            price = reversal_mark or Decimal(json.loads(opening.read_bytes())["fill"]["mark_price"])
            kwargs.update(price=price, depth=1000)
        else:
            opening_step = step
        return observations(step, **kwargs)

    def reader(stack, policy, slot, *, funding_reader):
        def read(*, label, output, previous_market):
            return capture(
                policy, label=label, output=output, slot=slot, funding_reader=funding_reader
            )

        return read

    actual_step = paper.ZkpPaperContinuationV1.step_v1
    results = []

    def step_and_check(session, market, **kwargs):
        before = session.accounting.portfolio_state().to_dict()
        result = actual_step(session, market, **kwargs)
        after = session.accounting.portfolio_state().to_dict()
        results.append(result["status"])
        if phase == "aged":
            assert market.market_event_unix - session.fills[0].event_time_unix > 3600
            assert before == after
            assert after["fill_count"] == 1 and after["positions"][0]["side"] == "long"
            assert (
                after["equity"]
                == json.loads((root / "opening-fill.json").read_bytes())["accounting"]["equity"]
            )
        elif phase == "repeat":
            assert before == after
            assert after["fill_count"] == 2 and after["positions"][0]["side"] == "short"
            assert len(list((root / "reversals").glob("*.json"))) == 1
            (root / "STOP").touch()
        return result

    monkeypatch.setattr(markets, "_observations", observed)
    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    monkeypatch.setattr(paper.ZkpPaperContinuationV1, "step_v1", step_and_check)
    monkeypatch.setattr(paper, "sleep", lambda _: None)
    assert solo.main([*start[:-1], "7200"]) == 0
    assert results == [
        "WAIT",
        "FUNDING_BOOKED",
        "WAIT",  # Post-settlement decision on the same fresh packet.
        "WAIT",
        "NET_REVERSAL_BOOKED",
        "WAITING_FOR_NEW_MARK",
    ]


def verify_scope_gap(root, start, capture, monkeypatch, direction):
    """First turn during the gap, bounce before funding, fresh turn after settlement."""
    observe = markets._observations
    packets = []
    statuses = []
    original = paper.ZkpPaperContinuationV1.step_v1

    def observed(step, **inputs):
        if packets:
            step = (28, 30, 31, 32)[len(packets) - 1]
            if step >= 30:
                scope = markets.restore_layered_core_episode_v1(root / "flat-entry-mark-v2/LANE_2")
                multiple = 3 if step == 31 else 6
                inputs["price"] = Decimal(
                    str(
                        round(
                            scope.running_reference.reference_price_r_t
                            - direction * multiple * max(scope.scope.d_t, 0.00001),
                            5,
                        )
                    )
                )
        return observe(step, **inputs)

    make_reader = paper._occupied_market_reader
    elapsed = [0.0]
    fast = []
    wall = paper.time

    def reader(stack, policy, slot, *, funding_reader):
        prices = {}

        class PriceTransport:
            def __init__(self, *, timeout_seconds, max_request_count):
                assert max_request_count == 2

            def get(self, *, endpoint, pretrade_decision_id, auth_required, **kwargs):
                assert not auth_required
                source = prices[endpoint]
                row = source.payload["data"][0]
                payload = dict(source.payload, data=[dict(row, ts=str(int(row["ts"]) + 200))])
                body = json.dumps(payload).encode()
                receipt = replace(
                    source,
                    payload=payload,
                    body_sha256=sha256(body).hexdigest(),
                    acquired_at_utc=datetime.fromtimestamp(wall() + 0.1, timezone.utc).isoformat(),
                    pretrade_decision_id=pretrade_decision_id,
                )
                self.raw_response_sink_v1(result=receipt, body=body)
                return receipt

        original_reader = make_reader(stack, policy, slot, transport_factory=PriceTransport)

        def fast_read(*, label, output):
            fast.append((elapsed[0], output))
            if len(fast) > 3:
                raise OSError("offline outage")
            monkeypatch.setattr(paper, "time", lambda: wall() + 0.2 * len(fast))
            original_reader.scope_capture(label=label, output=output)
            if len(fast) == 3:
                (output / "mark.json").write_bytes(b"{}")

        def read(*, label, output, previous_market):
            monkeypatch.setattr(paper, "time", wall)
            packets.append(output)
            market = capture(
                policy, label=label, output=output, slot=slot, funding_reader=funding_reader
            )
            if len(packets) == 2:
                for key in ("index", "mark"):
                    src = market.source_observations[key]
                    prices[src.endpoint] = src
                raise ValueError("ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID")
            return market

        read.scope_capture = fast_read
        return read

    def check(host, market, **kwargs):
        if len(packets) == 3 and not host.last_funding:
            receipt = json.loads((packets[1] / "scope-observation.json").read_bytes())
            assert receipt["status"] == "OBSERVED" and receipt["switched"]
            assert receipt["authority"] == "NONE"
            assert not files(root / "funding") and not files(root / "reversals")
            # Force durable readback instead of the in-process continuation.
            del host._slot2_observation
        if len(packets) == 3 and host.last_funding:
            # Corrupt readback must veto the same funded packet without consuming it.
            path = next((root / "slot2-scope").glob("*/*.json"))
            saved = path.read_bytes()
            row = json.loads(saved)
            row["body"]["context"]["side"] = "wrong"
            path.write_text(json.dumps(row))
            try:
                refused = original(host, market, **kwargs)
                assert refused["reason"] == "SLOT2_SCOPE_CHAIN_MISMATCH"
                assert not files(root / "reversals")
            finally:
                path.write_bytes(saved)
        result = original(host, market, **kwargs)
        statuses.append(result["status"])
        if result["status"] == "SCOPE_RECHECK":
            assert result["held"] == ("long" if direction == 1 else "short")
            assert result["observed"] == ("bull" if direction == 1 else "bear")
            assert result["projected"] != result["observed"]
            assert len(host.accounting.funding_events) == len(host.fills) == 1
            assert not files(root / "reversals")
        if len(packets) == 4:
            (root / "STOP").touch()
        return result

    monkeypatch.setattr(markets, "_observations", observed)
    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    monkeypatch.setattr(paper.ZkpPaperContinuationV1, "step_v1", check)
    monkeypatch.setattr(paper, "monotonic", lambda: elapsed[0])

    def advance(seconds):
        elapsed[0] += seconds

    monkeypatch.setattr(paper, "sleep", advance)
    assert solo.main(start) == 0
    assert len(fast) == 4
    assert [t - fast[0][0] for t, _ in fast] == pytest.approx([0, 0.2, 0.4, 0.6])
    observations = [json.loads((f / "scope-observation.json").read_bytes()) for _, f in fast[:3]]
    assert observations[0]["status"] == "OBSERVED" and not observations[0]["switched"]
    assert observations[1]["reason"] == "SLOT2_SCOPE_DUPLICATE_OR_REORDER"
    assert observations[2]["reason"] == "SLOT2_SCOPE_SOURCE_MISMATCH"
    assert statuses == ["WAIT", "FUNDING_BOOKED", "SCOPE_RECHECK", "NET_REVERSAL_BOOKED"]
    assert len(files(root / "reversals")) == len(files(root / "confirmations")) == 1
    result = json.loads((packets[-1] / "result.json").read_bytes())
    assert result["fill"]["side"] == ("SELL" if direction == 1 else "BUY")
    assert result["orders_sent"] == result["permits_created"] == 0
    reviews = [
        json.loads(p.read_bytes()) for p in (root / "slot2-scope" / "reviews").glob("*.json")
    ]
    assert len(reviews) == 2
    for packet, expected in zip(packets[-2:], (True, False)):
        sha = sha256((packet / "mark.json").read_bytes()).hexdigest()
        assert next(r["veto"] for r in reviews if r["mark_sha256"] == sha) is expected


def verify_settlement_handoff(root, start, capture, monkeypatch, direction, variant):
    """Send one N1 switch in the settlement packet, then repeat its Mark."""
    observe = markets._observations
    opening_path = root / "opening-fill.json"
    packets = []
    statuses = []
    switch = None
    wall = paper.time
    original_step = paper.ZkpPaperContinuationV1.step_v1

    def observed(step, **inputs):
        nonlocal switch
        if opening_path.exists():
            if len(packets) == 1:
                step = 28
            else:
                if switch is None:
                    switch = markets._against_position(
                        root / "flat-entry-mark-v2/LANE_2", direction
                    )
                if len(packets) == 2:
                    step = 29 if variant == "boundary" else 30
                else:
                    step = 30 if variant == "handoff" else 34
                inputs["price"] = switch
        return observe(step, **inputs)

    def reader(stack, policy, slot, *, funding_reader):
        def read(*, label, output, previous_market):
            assert len(packets) < 4
            packets.append(output)
            monkeypatch.setattr(paper, "time", wall)
            return capture(
                policy, label=label, output=output, slot=slot, funding_reader=funding_reader
            )

        return read

    def step_and_check(session, market, **kwargs):
        result = original_step(session, market, **kwargs)
        statuses.append(result["status"])
        if result["status"] == "FUNDING_BOOKED":
            assert len(session.fills) == 1 and len(packets) == 2
            assert result["terms"]["position_side"] == ("long" if direction == 1 else "short")
            if variant == "stale":
                monkeypatch.setattr(paper, "time", lambda: wall() + 6)
            if variant == "stop":
                (root / "STOP").touch()
        if result["status"] == "WAITING_FOR_NEW_MARK":
            assert len(session.fills) == 2
            (root / "STOP").touch()
        return result

    monkeypatch.setattr(markets, "_observations", observed)
    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    monkeypatch.setattr(paper.ZkpPaperContinuationV1, "step_v1", step_and_check)
    monkeypatch.setattr(paper, "sleep", lambda _: None)
    assert solo.main(start) == 0
    receipt = json.loads((packets[1] / "funding-result.json").read_bytes())
    assert receipt["status"] == "FUNDING_BOOKED"
    opening = json.loads(opening_path.read_bytes())
    closeout = json.loads((root / "closeout.json").read_bytes())
    assert receipt["terms"]["episode_id"] == opening["episode_id"]
    assert receipt == closeout["last_funding"]
    assert len(files(root / "funding")) == 1
    if variant == "stop":
        assert statuses == ["WAIT", "FUNDING_BOOKED"]
        assert closeout["last_booking"] == opening
        assert not files(root / "reversals")
        return
    if variant == "boundary":
        mark = json.loads((packets[1] / "mark.json").read_bytes())["data"][0]
        assert int(mark["ts"]) == receipt["terms"]["event_time_unix"] * 1000
        assert json.loads((packets[1] / "result.json").read_bytes()) == receipt
        assert len(packets) == 4
    elif variant == "stale":
        rejected = json.loads((packets[1] / "result.json").read_bytes())
        assert rejected["status"] == "BLOCKED" and "STALE" in rejected["reason"]
        assert len(packets) == 4
    else:
        assert len(packets) == 3
    assert statuses == ["WAIT", "FUNDING_BOOKED", "NET_REVERSAL_BOOKED", "WAITING_FOR_NEW_MARK"]
    switched = packets[-2]
    result = json.loads((switched / "result.json").read_bytes())
    assert result == closeout["last_booking"]
    assert result["previous_episode_id"] == opening["episode_id"]
    assert result["fill"]["side"] == ("SELL" if direction == 1 else "BUY")
    assert result["accounting"]["funding_pnl"] == receipt["amount_usdt"]
    assert result["accounting"]["fill_count"] == 2
    assert result["orders_sent"] == result["permits_created"] == 0
    assert len(files(root / "reversals")) == len(files(root / "confirmations")) == 1
    cards = root / "instrument-cards/LANE_2/versions"
    decisions = [json.loads(path.read_bytes())["body"] for path in cards.glob("*/decision.json")]
    (card,) = [c for c in decisions if c.get("master_v2") and c["master_v2"]["decision"] == result]
    assert (
        card["budget"]["original_snapshot"]["accounting"]["funding_pnl"] == receipt["amount_usdt"]
    )
    assert card["source_capture_ids"]["mark"] == f"{root.name}:{switched.name}:mark"
    assert card["source_capture_ids"]["book"] == f"{root.name}:{switched.name}:book"


def verify_two_funding_reversal(root, start, capture, monkeypatch, direction):
    first_cut = markets.C1 + 120
    second_cut = first_cut + 3600
    event_ids = [f"paper-funding:AKE-USDT-SWAP:{cut * 1000}" for cut in (first_cut, second_cut)]
    # Independent reference amounts for the two finalized AKE minute closes and rates.
    if direction == 1:
        amounts = (Decimal("-0.028599084"), Decimal("-0.018680739"))
        final_position, tick_equity = ("short", "70"), Decimal("24.602584327")
    else:
        amounts = (Decimal("0.030089700"), Decimal("0.015441825"))
        final_position, tick_equity = ("long", "74"), Decimal("24.691689775")

    observations = markets._observations
    opening_path = root / "opening-fill.json"
    steps = iter((30, 1830))
    reversal_mark = None

    def observed(step, **inputs):
        nonlocal reversal_mark
        if opening_path.exists():
            step = next(steps)
            if step == 1831 and reversal_mark is None:
                reversal_mark = markets._against_position(
                    root / "flat-entry-mark-v2/LANE_2", direction
                )
            opening_mark = Decimal(json.loads(opening_path.read_bytes())["fill"]["mark_price"])
            inputs.update(price=reversal_mark or opening_mark, depth=1000)
        inputs.update(
            funding_cut=second_cut if step >= 1830 else first_cut,
            settled_rate="0.0007" if step >= 1830 else "0.0012",
        )
        return observations(step, **inputs)

    def reader(stack, policy, slot, *, funding_reader):
        def read(*, label, output, previous_market):
            return capture(
                policy, label=label, output=output, slot=slot, funding_reader=funding_reader
            )

        return read

    monkeypatch.setattr(markets, "_observations", observed)
    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    monkeypatch.setattr(paper, "sleep", lambda _: None)
    actual_step = paper.ZkpPaperContinuationV1.step_v1

    def interrupted_start():
        def settle(session, market, **kwargs):
            before = session.accounting.portfolio_state().to_dict()
            index = len(session.accounting.funding_events)
            result = actual_step(session, market, **kwargs)
            after = session.accounting.portfolio_state().to_dict()
            if result["status"] == "WAIT":
                assert index == 1 and before == after
                assert list(session.accounting.funding_events) == event_ids[:1]
                return result
            assert result["status"] == "FUNDING_BOOKED"
            assert list(session.accounting.funding_events) == event_ids[: index + 1]
            for field in ("equity", "funding_pnl"):
                assert Decimal(after[field]) - Decimal(before[field]) == amounts[index]
            assert after["applied_fill_ids"] == before["applied_fill_ids"]
            if index == 1:
                os._exit(74)
            return result

        monkeypatch.setattr(paper.ZkpPaperContinuationV1, "step_v1", settle)
        solo.main([*start[:-1], "7200"])

    process = multiprocessing.get_context("fork").Process(target=interrupted_start)
    process.start()
    process.join(25)
    if process.is_alive():
        process.terminate()
        process.join()
    assert process.exitcode == 74

    opening = json.loads(opening_path.read_bytes())
    account = opening["accounting"]
    journal = files(root / "funding")
    records = sorted(
        (json.loads(raw) for raw in journal.values()), key=lambda r: r["terms"]["event_time_unix"]
    )
    assert [r["event_id"] for r in records] == event_ids
    assert [Decimal(r["amount_usdt"]) for r in records] == list(amounts)
    assert all(
        r["terms"]["episode_id"] == opening["episode_id"] and r["terms"]["currency"] == "USDT"
        for r in records
    )

    # Repeat the held Mark with a fresh capture ID before delivering the L10 mark twice.
    steps = iter((1830, 1830, 1831, 1831))
    clock = paper.time
    monkeypatch.setattr(paper, "time", lambda: max(clock(), second_cut + 2.2))
    held_receipts = {}
    statuses = []

    def replay(session, market, **kwargs):
        before = session.accounting.portfolio_state().to_dict()
        if not statuses:
            for field in ("equity", "funding_pnl"):
                assert Decimal(before[field]) == Decimal(account[field]) + sum(amounts)
            (position,) = before["positions"]
            (initial_position,) = account["positions"]
            for field in ("symbol", "side", "quantity", "entry_price"):
                assert position[field] == initial_position[field]
            assert Decimal(position["funding_pnl"]) == Decimal(
                initial_position["funding_pnl"]
            ) + sum(amounts)
            assert before["applied_fill_ids"] == account["applied_fill_ids"]
        assert list(session.accounting.funding_events) == event_ids
        result = actual_step(session, market, **kwargs)
        statuses.append(result["status"])
        after = session.accounting.portfolio_state().to_dict()
        assert list(session.accounting.funding_events) == event_ids
        if len(statuses) <= 2:
            assert after == before
            card_root = root / "instrument-cards/LANE_2"
            version = json.loads((card_root / "latest.json").read_bytes())["body"]["version"]
            path = card_root / "versions" / version / "source-receipts.json"
            original = path.read_bytes()
            receipt = json.loads(original)["mark"]
            assert (
                receipt["pretrade_decision_id"]
                == market.source_observations["mark"].pretrade_decision_id
            )
            if held_receipts:
                ((first_path, first_bytes),) = held_receipts.items()
                first_mark = json.loads(first_bytes)["mark"]
                assert first_path != path and first_path.read_bytes() == first_bytes
                assert first_mark["body_sha256"] == receipt["body_sha256"]
                assert first_mark["pretrade_decision_id"] != receipt["pretrade_decision_id"]
            held_receipts[path] = original
        if len(statuses) == 4:
            assert after == before
            (position,) = after["positions"]
            assert (position["side"], position["quantity"]) == final_position
            (booking,) = (root / "reversals").glob("*.json")
            fill = json.loads(booking.read_bytes())["fill"]
            reversal_id = fill["fill_id"]
            # The first five contracts trade one tick better than the old
            # all-at-the-second-level reference. Selling increases the fee.
            tick = Decimal("0.00001")
            saved = 5 * 10 * tick
            rate = Decimal("0.0005")
            quantity = Decimal(opening["fill"]["quantity"]) + Decimal(position["quantity"])
            worst = reversal_mark - direction * 2 * tick
            turnover = quantity * 10 * worst + direction * saved
            assert Decimal(fill["notional"]) == turnover
            assert Decimal(fill["fee"]) == turnover * rate
            assert Decimal(position["entry_price"]) == turnover / (quantity * 10)
            # Both legs save one tick on five contracts. The fee changes
            # have opposite signs for the opening and the reversal.
            entry = opening["fill"]
            entry_worst = Decimal(entry["mark_price"]) + direction * 2 * tick
            entry_turnover = Decimal(entry["quantity"]) * 10 * entry_worst - direction * saved
            assert Decimal(entry["notional"]) == entry_turnover
            assert Decimal(entry["fee"]) == entry_turnover * rate
            expected = tick_equity + 2 * saved
            # A repeating average enters both realized and open PnL.
            assert abs(Decimal(after["equity"]) - expected) <= Decimal("1e-26")
            assert after["applied_fill_ids"] == [opening["fill"]["fill_id"], reversal_id]
            assert after["fill_count"] == 2
            (root / "STOP").touch()
        return result

    monkeypatch.setattr(paper.ZkpPaperContinuationV1, "step_v1", replay)
    assert solo.main(["resume", "--run-root", str(root)]) == 0
    assert statuses == [
        "WAIT",
        "WAITING_FOR_NEW_MARK",
        "NET_REVERSAL_BOOKED",
        "WAITING_FOR_NEW_MARK",
    ]
    assert files(root / "funding") == journal
    # The occupied driver starts its own writer on resume. Duplicate marks
    # and funding settlement must not generate extra Core observations.
    ddo = root / "slot2-ddo"
    batches = [json.loads(p.read_bytes())["batch"] for p in (ddo / "cycles").glob("*.json")]
    (confirmation,) = (root / "confirmations").glob("*.json")
    booked = json.loads(confirmation.read_bytes())
    (switch,) = [b for b in batches if b["decision"] == booked["decision_id"]]
    assert switch["cycle"] == booked["cycle_id"] and switch["switched"]
    assert switch["mark_hash"] == booked["execution_mark_sha256"]
    assert len({b["cycle"] for b in batches}) == len(batches)
    assert len(list((ddo / "receipts").glob("*.json"))) == len(batches)
    report = json.loads((ddo / "status.json").read_bytes())
    assert report["pending"] == 0 and not report["rejected"] and not report["error"]
    assert booked["decision_id"] not in report["missing_packets"]


def verify_funding_resume(root, start, capture, monkeypatch, direction, fault, realized_rate):
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_continuation_v1 as writer

    def reader(stack, policy, slot, *, funding_reader):
        pending_fault = fault if not files(root / "funding") else None
        incomplete_packet = None

        def packet(*, label, output, previous_market):
            nonlocal pending_fault, incomplete_packet
            if incomplete_packet is not None:
                verify_unbooked_funding(root, incomplete_packet, fault)
                incomplete_packet = None
            current_fault = pending_fault
            if current_fault:
                incomplete_packet = output
                pending_fault = None
            return capture(
                policy,
                label=label,
                output=output,
                slot=slot,
                funding_reader=funding_reader,
                funding_fault=current_fault,
            )

        return packet

    def interrupted_start():
        write = writer.immutable_json_v1

        def exit_after_booking(path, record):
            write(path, record)
            if path.parent == root / "funding":
                os._exit(74)

        monkeypatch.setattr(writer, "immutable_json_v1", exit_after_booking)
        solo.main(start)

    monkeypatch.setattr(paper, "_occupied_market_reader", reader)
    monkeypatch.setattr(paper, "sleep", lambda _: None)
    process = multiprocessing.get_context("fork").Process(target=interrupted_start)
    process.start()
    process.join(20)
    if process.is_alive():
        process.terminate()
        process.join()
    assert process.exitcode == 74
    if fault:
        filename = "blocked.json" if fault == "unconfirmed-mark" else "result.json"
        reason = (
            "ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH"
            if fault == "unconfirmed-mark"
            else "ZKP_PAPER_SETTLEMENT_EVIDENCE_PENDING"
        )
        rejected = [
            p
            for p in (root / "public").glob("*/" + filename)
            if json.loads(p.read_bytes()).get("reason") == reason
        ]
        assert len(rejected) == 1

    opening = json.loads((root / "opening-fill.json").read_bytes())
    before = opening["accounting"]
    (position,) = before["positions"]
    journal = files(root / "funding")
    (raw,) = journal.values()
    record = json.loads(raw)
    terms = record["terms"]
    cut = markets.C1 + 120
    assert terms["event_time_unix"] == cut
    assert terms["currency"] == "USDT" and terms["instrument_id"] == "AKE-USDT-SWAP"
    assert terms["episode_id"] == opening["episode_id"]
    assert terms["position_side"] == position["side"] == ("long" if direction == 1 else "short")
    event_id = f"paper-funding:AKE-USDT-SWAP:{cut * 1000}"
    assert record["event_id"] == event_id

    # Use the known finalized candle close and realized rate from the fixture.
    mark = Decimal("0.033567" if direction == 1 else "0.033433")
    rate = Decimal(realized_rate)
    expected = -direction * Decimal(position["quantity"]) * 10 * mark * rate
    assert Decimal(terms["preceding_mark_close_usdt"]) == mark
    assert Decimal(terms["realized_rate"]) == rate
    assert Decimal(record["amount_usdt"]) == expected

    drive = paper._drive

    def verify_account(session):
        account = session.accounting.portfolio_state().to_dict()
        assert list(session.accounting.funding_events) == [event_id]
        assert session.funding_time == terms["next_funding_unix"] > cut
        if rate.is_zero():
            assert Decimal(record["amount_usdt"]).is_zero()
            assert Decimal(account["equity"]) == Decimal(before["equity"])
        assert Decimal(account["equity"]) == Decimal(before["equity"]) + expected
        assert Decimal(account["funding_pnl"]) == Decimal(before["funding_pnl"]) + expected
        assert account["fill_count"] == before["fill_count"] == 1
        assert account["applied_fill_ids"] == before["applied_fill_ids"]
        (current,) = account["positions"]
        for key in ("symbol", "side", "quantity", "entry_price"):
            assert current[key] == position[key]

    def observe(root, market, opening, occupied, *args, **kwargs):
        verify_account(occupied)
        result = drive(root, market, opening, occupied, *args, **kwargs)
        verify_account(occupied)
        return result

    write = paper.immutable_json_v1
    statuses = []

    def stop_after_repeat(path, record):
        write(path, record)
        if path.name == "result.json":
            statuses.append(record["status"])
            (root / "STOP").touch()

    with monkeypatch.context() as resumed:
        resumed.setattr(paper, "_drive", observe)
        resumed.setattr(paper, "time", lambda: cut + 2.2)
        resumed.setattr(paper, "immutable_json_v1", stop_after_repeat)
        assert solo.main(["resume", "--run-root", str(root)]) == 0
    assert statuses == ["WAIT"]
    assert files(root / "funding") == journal
    last = json.loads((root / "closeout.json").read_bytes())["last_funding"]
    assert last["lane_id"] == "LANE_2" and last["event_id"] == event_id
    assert Decimal(last["accounting"]["equity"]) == Decimal(before["equity"]) + expected


def verify_unbooked_funding(root, packet, fault):
    if fault == "missing-rate":
        result = json.loads((packet / "result.json").read_bytes())
        assert result == {
            "status": "FUNDING_WAIT",
            "reason": "ZKP_PAPER_SETTLEMENT_EVIDENCE_PENDING",
        }
    else:
        blocked = json.loads((packet / "blocked.json").read_bytes())
        assert blocked["reason"] == "ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH"
    assert not files(root / "funding")
    profile = json.loads((root / "paper-profile.json").read_bytes())
    session = paper.ZkpPaperContinuationV1(
        root=root,
        repo=paper.REPO,
        revision=profile["repository_sha"],
        slot=read_recorded_paper_slot_v1(profile),
    )
    opening = json.loads((root / "opening-fill.json").read_bytes())
    assert session.accounting.portfolio_state().to_dict() == opening["accounting"]
    assert not session.accounting.funding_events


def verify_partial_reversal_resume(root, start, capture, monkeypatch, interruption):
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_continuation_v1 as writer
    from src.ops.exit_policy_producer_binding_v1 import position_episode_binding_v1 as episode

    class Interrupted(Exception):
        pass

    expired = interruption.startswith("expired-")
    interruption = interruption.removeprefix("expired-")
    ensure = episode.ensure_host_exit_policy_binding_v1

    def interrupt(*args, **kwargs):
        if any((root / "reversals").glob("*.json")):
            raise Interrupted
        return ensure(*args, **kwargs)

    last_market = None
    attempted = {}
    write = writer.immutable_json_v1

    def interrupt_booking(path, record):
        if path.parent == root / "reversals" and record["fill"]["side"] == "BUY":
            attempted.update(record)
            if interruption == "after-booking":
                write(path, record)
            raise Interrupted
        return write(path, record)

    def reader(stack, policy, slot, *, funding_reader):
        def occupied(*, label, output, previous_market):
            nonlocal last_market
            last_market = capture(
                policy, label=label, output=output, slot=slot, funding_reader=funding_reader
            )

            return last_market

        return occupied

    observations = markets._observations
    count = 0

    def adverse_mark(*args, **kwargs):
        nonlocal count
        if (root / "opening-fill.json").exists():
            count += 1
            if count > 8:
                pytest.fail("expected reversal")
            kwargs["depth"] = 1000
            if count > 1:
                direction = -1 if any((root / "reversals").glob("*.json")) else 1
                kwargs["price"] = markets._against_position(
                    root / "flat-entry-mark-v2/LANE_2", direction
                )
        return observations(*args, **kwargs)

    with monkeypatch.context() as crash:
        if interruption == "reversal-identity":
            crash.setattr(episode, "ensure_host_exit_policy_binding_v1", interrupt)
        else:
            crash.setattr(writer, "immutable_json_v1", interrupt_booking)
        crash.setattr(paper, "_occupied_market_reader", reader)
        crash.setattr(markets, "_observations", adverse_mark)
        crash.setattr(paper, "sleep", lambda seconds: None)
        with pytest.raises(Interrupted):
            solo.main(start)
    if expired:
        verify_expired_reversal(root, attempted, interruption == "after-booking", monkeypatch)
        return
    if interruption != "reversal-identity":
        verify_booking_boundary(root, attempted, last_market, reader, monkeypatch, interruption)
        return
    (partial,) = [
        d
        for d in (root / "episodes").iterdir()
        if {p.name for p in d.iterdir()} == {episode.IDENTITY_FILENAME}
    ]
    identity = (partial / episode.IDENTITY_FILENAME).read_bytes()
    journal = files(root / "reversals")
    (record,) = (json.loads(raw) for raw in journal.values())
    (root / "STOP").touch()
    assert solo.main(["resume", "--run-root", str(root)]) == 0
    close = json.loads((root / "closeout.json").read_bytes())["last_booking"]
    assert close["episode_id"] == partial.name
    assert close["accounting_output_digest"] == record["accounting_output_digest"]
    assert (
        close["accounting"]["fill_count"] == 2
        and close["target_contracts"] == record["plan"]["target_contracts"]
    )
    assert close["accounting"]["positions"][0]["side"] == "short"
    assert (partial / episode.IDENTITY_FILENAME).read_bytes() == identity
    assert files(root / "reversals") == journal


def verify_expired_reversal(root, attempted, saved, monkeypatch):
    window_bytes = (root / "window.json").read_bytes()
    window = json.loads(window_bytes)
    journal = files(root / "reversals")
    confirmations = files(root / "confirmations")
    records = sorted(
        (json.loads(raw) for raw in journal.values()), key=lambda r: r["fill"]["event_time_unix"]
    )
    assert len(records) == (2 if saved else 1)
    assert (records[-1] == attempted) == saved
    opening = json.loads((root / "opening-fill.json").read_bytes())
    expected_ids = [opening["fill"]["fill_id"], *(r["fill"]["fill_id"] for r in records)]

    def unexpected_capture(*args, **kwargs):
        pytest.fail("expired Paper session requested market data")

    resume = ["resume", "--run-root", str(root)]
    with monkeypatch.context() as expired:
        expired.setattr(
            paper, "time", lambda: window["started_at"] + window["duration_seconds"] + 1
        )
        expired.setattr(
            paper, "_occupied_market_reader", lambda *args, **kwargs: unexpected_capture
        )
        expired.setattr(paper, "_capture", unexpected_capture)
        assert not (root / "STOP").exists() and not (root / "closeout.json").exists()
        assert solo.main(resume) == 0
        closed = (root / "closeout.json").read_bytes()
        assert solo.main(resume) == 0
    assert (root / "closeout.json").read_bytes() == closed
    assert (root / "window.json").read_bytes() == window_bytes
    assert files(root / "reversals") == journal and files(root / "confirmations") == confirmations
    result = json.loads(closed)
    assert result["status"] == "WINDOW_ENDED_OCCUPIED"
    last = result["last_booking"]
    assert last["fill"] == records[-1]["fill"]
    assert last["accounting_output_digest"] == records[-1]["accounting_output_digest"]
    account = last["accounting"]
    assert account["fill_count"] == len(expected_ids) == len(set(expected_ids))
    assert account["applied_fill_ids"] == expected_ids
    assert account["positions"][0]["side"] == ("long" if saved else "short")


def verify_booking_boundary(
    root, attempted, previous_market_from_cut, reader, monkeypatch, interruption
):
    replayed = []
    before = files(root / "reversals")
    saved = interruption == "after-booking"
    assert len(before) == (2 if saved else 1)
    window = (root / "window.json").read_bytes()

    def resume_reader(stack, policy, slot, *, funding_reader):
        fresh = reader(stack, policy, slot, funding_reader=funding_reader)

        def capture(*, label, output, previous_market):
            replayed.append(output)
            if len(replayed) == 1:
                return previous_market_from_cut
            assert len(replayed) == 2 and not saved
            return fresh(label=label, output=output, previous_market=previous_market)

        return capture

    write = paper.immutable_json_v1

    def stop_after_result(path, record):
        write(path, record)
        if replayed and path == replayed[-1] / "result.json":
            if saved or len(replayed) == 2:
                (root / "STOP").touch()

    observations = markets._observations

    def liquid_next_packet(*args, **kwargs):
        return observations(*args, **kwargs, depth=1000, price=previous_market_from_cut.mark)

    with monkeypatch.context() as resumed:
        resumed.setattr(markets, "_observations", liquid_next_packet)
        resumed.setattr(paper, "_occupied_market_reader", resume_reader)
        resumed.setattr(paper, "immutable_json_v1", stop_after_result)
        resumed.setattr(paper, "sleep", lambda seconds: None)
        assert solo.main(["resume", "--run-root", str(root)]) == 0
    assert (root / "window.json").read_bytes() == window
    assert (
        json.loads((replayed[0] / "result.json").read_bytes())["status"] == "WAITING_FOR_NEW_MARK"
    )
    booking = json.loads((root / "closeout.json").read_bytes())["last_booking"]
    after = files(root / "reversals")
    assert len(after) == 2 and before.items() <= after.items()
    record = json.loads(after[Path(attempted["plan"]["episode_id"] + ".json")])
    for key in ("episode_id", "cycle_id", "decision_id", "cursor_digest", "trading_epoch"):
        assert record["plan"][key] == attempted["plan"][key]
    assert record["fill"] == booking["fill"]
    ids = booking["accounting"]["applied_fill_ids"]
    assert len(ids) == len(set(ids)) == booking["accounting"]["fill_count"] == 3
    assert ids[-1] == booking["fill"]["fill_id"]
    assert booking["accounting"]["positions"][0]["side"] == "long"
    if saved:
        assert record == attempted and after == before
    else:
        assert json.loads((replayed[1] / "result.json").read_bytes()) == booking
        assert (
            record["plan"]["source_hashes"]["book"]
            == sha256((replayed[1] / "book.json").read_bytes()).hexdigest()
        )
        assert record["plan"]["source_hashes"]["book"] != attempted["plan"]["source_hashes"]["book"]
        assert record["fill"]["event_time_unix"] > attempted["fill"]["event_time_unix"]
        assert record["fill"]["fill_id"] != attempted["fill"]["fill_id"]


def verify_paper_delivery(root, profile, selection, direction):
    cfg = profile["ranked_config"]
    opening = json.loads(Path(cfg["paper_account_opening"]["path"]).read_bytes())
    cap = Path(cfg["paper_cap24"]["root"])
    result = json.loads(
        (cap / "single_selected_future_runtime_binding_result_v1.json").read_bytes()
    )
    assert result["gate"]["reconciliation_result"]["classification"] == "MATCH"
    assert result["gate"]["bound"] == profile["instrument_binding"]
    assert result["n5_assignment"] == result["entry_admission"] == profile["n5_assignment"]
    bound = result["gate"]["bound"]
    assert (
        bound["venue_native_id"],
        bound["instrument_id"],
        bound["ranking_snapshot_id"],
        bound["selection_id"],
        bound["selection_integrity_digest"],
    ) == (
        selection.venue_native_id,
        selection.instrument_id,
        selection.ranking_snapshot_id,
        selection.selection_id,
        selection.integrity_digest,
    )
    assert (
        result["observed_portfolio"]["cash"]
        == opening["portfolio"]["equity"]
        == profile["initial_equity_usdt"]
    )
    assert not result["observed_portfolio"]["positions"] and opening["portfolio"]["fill_count"] == 0
    assert Decimal(profile["initial_equity_usdt"]) == Decimal("24.75")
    assert profile["opening_allocation_usdc"] == "25" and profile["allocation_fx"] == "0.99"
    assert profile["allocation_fx_source"] == opening["fx_source_sha256"]
    assert (
        sha256(Path(result["mark_source"]).read_bytes()).hexdigest() == result["mark_body_sha256"]
    )
    decision = json.loads((root / "initial-result.json").read_bytes())
    review = decision["entry_review"]
    version = root / "instrument-cards/LANE_2/versions" / review["card_version"]
    card = json.loads((version / "decision.json").read_bytes())["body"]
    assert card["session_id"] == root.name and card["binding"] == review["binding"] == bound
    assert card["source_mode"] == "PAPER" and card["master_v2"]["decision"] == decision
    inputs = root.with_name(root.name + "-inputs")
    receipts = json.loads((inputs / "receipts.json").read_bytes())
    assert set(receipts) == {
        "instrument",
        "tiers",
        "mark",
        "index",
        "book",
        "usdc-index",
        "trade-candles",
        "mark-candles",
        "open-interest",
        "ticker",
        "adv",
        "funding",
        "funding-history",
    }
    assert (
        decision["source_hashes"]
        == {key: sha256((inputs / (key + ".json")).read_bytes()).hexdigest() for key in receipts}
        == {key: value["body_sha256"] for key, value in card["sources"].items()}
    )
    market = card["market"]
    mark = json.loads((inputs / "mark.json").read_bytes())["data"][0]
    book = json.loads((inputs / "book.json").read_bytes())["data"][0]
    assert mark["instId"] == bound["venue_native_id"] and market["mark_price"] == float(
        mark["markPx"]
    )
    assert market["mark_event_unix"] == int(mark["ts"]) / 1000 == decision["mark_event_unix"]
    assert market["index_price"] == 0.03331 and market["index_price"] != market["mark_price"]
    assert (market["best_bid"], market["best_ask"]) == (
        float(book["bids"][0][0]),
        float(book["asks"][0][0]),
    )
    assert review["budget_digest"] == card["budget"]["source_digest"]
    assert market["usdt_per_usdc"] == "1.01" and card["budget"]["currency"] == "USDC"
    assert Decimal(review["available_usdc"]) == Decimal("24.75") / Decimal("1.01")
    finalized = [int(row[0]) / 1000 for row in market["finalized_c1"]["data"] if row[-1] == "1"]
    assert decision["c1_open_unix"] == max(finalized)
    assert decision["c1_open_unix"] + 60 <= decision["mark_event_unix"] <= review["observed_unix"]
    booking = json.loads((root / "opening-fill.json").read_bytes())
    assert booking["status"] == "FIRST_FILL_BOOKED" and booking["lane_id"] == "LANE_2"
    fill = booking["fill"]
    assert fill["instrument_id"] == selection.venue_native_id and fill["side"] == (
        "BUY" if direction == 1 else "SELL"
    )
    assert Decimal(fill["notional"]) == Decimal(fill["quantity"]) * Decimal(
        profile["contract"]["contract_size"]
    ) * Decimal(fill["fill_price"])
    assert booking["accounting"]["fill_count"] == 1
    (position,) = booking["accounting"]["positions"]
    assert (position["symbol"], position["side"], position["quantity"]) == (
        selection.venue_native_id,
        "long" if direction == 1 else "short",
        fill["quantity"],
    )
    closeout = json.loads((root / "closeout.json").read_bytes())
    assert closeout["orders_sent"] == closeout["permits_created"] == 0
    resumed = paper.ZkpPaperContinuationV1(
        root=root,
        repo=paper.REPO,
        revision=profile["repository_sha"],
        slot=read_recorded_paper_slot_v1(profile),
    )
    writer = resumed._ddo_capture
    assert writer.reuse_validated_append_index
    assert writer.ledger_path.parent == resumed.cursor_root
    assert writer.ledger() is writer.ledger()


@pytest.mark.parametrize(
    "change, expected",
    [
        ("resume", "prior"),
        ("boundary", "prior"),
        ("receipt-expired", "ZKP_PAPER_CAPTURE_OUTSIDE_OBSERVATION:funding"),
        ("exchange-expired", "current"),
        ("other-rate", "current"),
        ("other-period", "current"),
        ("other-floor", "current"),
        ("other-cap", "current"),
        ("wrong-instrument", "ZKP_PAPER_INSTRUMENT_MISMATCH"),
        ("other-session", "SLOT2_FUNDING_CAPTURE_MISMATCH"),
        ("altered-body", "SLOT2_FUNDING_CAPTURE_MISMATCH"),
        ("future-receipt", "ZKP_PAPER_CAPTURE_OUTSIDE_OBSERVATION:funding"),
        ("historical-reuse", "ZKP_PAPER_PUBLIC_GET_UNPROVEN:funding"),
    ],
)
def test_slot2_funding_uses_both_original_clocks(change, expected, tmp_path):
    from datetime import timezone
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
        Slot2FundingReader,
    )
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
        RankedPaperSlotV1,
    )

    slot = RankedPaperSlotV1(
        "LANE_2",
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )
    with pytest.raises(ValueError, match="SLOT2_PAPER_FUNDING_INSTRUMENT_REQUIRED"):
        Slot2FundingReader("session", replace(slot, lane_id="LANE_5"))
    reader = Slot2FundingReader("session", slot)
    receipts, _, _ = markets._observations(slot=slot)
    now = float(markets.C1 + 100)
    for prior in (True, False):
        name = "first" if prior else "next"
        session = "foreign" if not prior and change == "other-session" else "session"
        capture = f"{session}:{name}"
        row = dict(receipts["funding"].payload["data"][0])
        event_age = 180.0 if prior else 190.0
        received_age = 15.0 if prior else 0.1
        if prior and change == "receipt-expired":
            received_age += 0.001
        if prior and change == "exchange-expired":
            event_age += 0.001
        if not prior:
            row.update(
                {
                    "other-rate": {"fundingRate": "0.001"},
                    "other-period": {"nextFundingTime": str(int(row["nextFundingTime"]) + 1000)},
                    "other-floor": {"minFundingRate": "-0.08"},
                    "other-cap": {"maxFundingRate": "0.08"},
                    "wrong-instrument": {"instId": "ETH-USDT-SWAP"},
                }.get(change, {})
            )
            if change == "future-receipt":
                received_age = -0.001
        row["ts"] = str(round((now - event_age) * 1000))
        payload = {"code": "0", "data": [row]}
        body = json.dumps(payload).encode()
        receipt = replace(
            receipts["funding"],
            payload=payload,
            body_sha256=sha256(body).hexdigest(),
            pretrade_decision_id=capture + ":funding",
            acquired_at_utc=datetime.fromtimestamp(now - received_age, timezone.utc).isoformat(),
            historical_reuse=not prior and change == "historical-reuse",
        )
        observations = {
            "funding": receipt,
            "mark": replace(receipts["mark"], pretrade_decision_id=capture + ":mark"),
        }
        bodies = {"funding": b"{}" if not prior and change == "altered-body" else body}
        if prior:
            assert reader.choose(observations, bodies, now - received_age) is None
            if change == "resume":
                from dataclasses import asdict

                root = tmp_path / "session"
                folder = root / "public" / name
                folder.mkdir(parents=True)
                path = folder / "funding.json"
                path.write_bytes(body)
                record = asdict(receipt)
                record.pop("payload")
                (folder / "receipts.json").write_text(
                    json.dumps(
                        {
                            "funding": dict(record, file=str(path)),
                            "mark": {"pretrade_decision_id": capture + ":mark"},
                        }
                    )
                )
                reader = Slot2FundingReader("session", slot)
                reader.restore(root, now)
        elif expected in ("prior", "current"):
            selection = reader.choose(observations, bodies, now)
            if expected == "prior":
                selection.validate(slot, now, capture + ":mark")
                assert selection.deadline == now
                assert selection.current.receipt == receipt
                assert selection.selected.receipt.pretrade_decision_id == "session:first:funding"
                with pytest.raises(ValueError):
                    selection.validate(slot, now + 0.001, capture + ":mark")
            else:
                assert selection is None
        else:
            with pytest.raises(ValueError, match=expected):
                reader.choose(observations, bodies, now)
