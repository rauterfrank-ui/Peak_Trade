from pathlib import Path
import json
import socket
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256

import pytest


from scripts.ops import prepare_ranked_paper_entry_v1 as entry
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops import slot5_paper_v1, slot2_paper_v1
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


@pytest.mark.parametrize(
    "lane,direction,near_cut",
    [(2, 1, False), (2, -1, False), (5, 1, False), (5, -1, False), (5, 1, True)],
)
@pytest.mark.usefixtures("n1_path_reservation")
def test_ranked_cycle(tmp_path, monkeypatch, lane, direction, near_cut):
    root, revision, cfg, tape = ranked_inputs(tmp_path, monkeypatch, lane, direction, near_cut)
    exercise_host(tmp_path, root, revision, cfg, tape, direction, near_cut)


def ranked_inputs(
    tmp_path, monkeypatch, lane, direction, near_cut, name="ake-session", *, count=6, thin_at=None
):
    solo = slot5_paper_v1 if lane == 5 else slot2_paper_v1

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
        for base in (("ETH", "SOL", "ADA", "BTC", "AKE") if lane == 5 else ("ETH", "AKE"))
    ]
    if lane == 5:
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
        publication.publish_checked_lane_selections_v1(
            membership=_membership(ranking.to_dict(), [ids[row["instId"]] for row in rows]),
            ranking_snapshot=ranking.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=originals.OBSERVED_UNIX,
        )
    finally:
        writer.release()
    sessions = tmp_path / ("receiver" if name.startswith("scheduled-") else "paper")
    sessions.mkdir(exist_ok=True)
    root = sessions / name
    monkeypatch.setattr(markets, "C1", int(originals.OBSERVED_UNIX // 60) * 60)
    now = markets.C1 + 62.2
    step = 0

    funding_cut = markets.C1 + (120 if near_cut else 1200)

    def capture(policy, *, label, output, slot, funding_reader=None):
        nonlocal step, now
        preparing = "-opening-" in label
        if not preparing:
            step += 1
        move = Decimal(".00144") if step < 34 or lane == 2 else Decimal("-.00144")
        receipts, _, now = markets._observations(
            34.25 if thin_at == 34 and step == 35 else step,
            slot=slot,
            direction=direction,
            funding_cut=funding_cut,
            depth=1 if step == thin_at else 1000 if step >= 6 else 100,
            price=Decimal(".0335") + move * direction if step >= 6 else None,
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
                retain(name, response, bodies[name])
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
    from scripts.ops import offline_flat_originals_v1 as o
    from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        slot2_paper_initial_funding_v1 as two,
        slot5_paper_opening_v1 as five,
    )

    cfg = json.loads(path.read_bytes())
    _, slot = read_ranked_paper_slot_v1(cfg)
    policy = markets.load_paper_liquidity_policy_v1(paper.REPO)
    tape = []
    for i in range(count):
        m = capture(
            policy,
            label=root.name + ":" + str(i),
            output=root.with_name(root.name + "-inputs" if i == 0 else f"later-{i}"),
            slot=slot,
        )
        if i == 0:
            mod = two if slot.lane_id == "LANE_2" else five
            if mod.PIN in cfg["paper_account_opening"]:
                m = mod._replay(root, cfg, slot, policy, m.observed_unix)[0]
        tape.append(o.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06))
    return root, revision, cfg, tape


def exercise_host(tmp_path, root, revision, cfg, tape, direction, near_cut):
    from scripts.ops import offline_flat_originals_v1 as o
    from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1

    slot = tape[0].market.slot
    r = tmp_path / "research"
    r.mkdir(mode=0o700)

    def train(i, price):
        m = markets._market(i, slot=slot, price=Decimal(price), funding_cut=markets.C1 + 1200)
        return o.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06)

    t = {
        str(i): [train(i * 36 - 120, ".0335"), train(i * 36 - 89, price)]
        for i, price in enumerate(
            [".0344", ".0343", ".0301"] if direction == 1 else [".0326", ".0327", ".0369"]
        )
    }
    plan = o.register(
        tape[0].market,
        revision=revision,
        side="BUY" if direction == 1 else "SELL",
        minutes=1,
        registered=markets.C1 - 360,
        holdout=markets.C1 + 60,
        max_lag=3,
        limit=Decimal(100),
        development=list(t),
        comparison=[root.name, "b"],
        replication=["c", "d"],
        minimum_delta=Decimal(0),
        max_drawdown=Decimal(1),
        uncertainty=Decimal(2),
    )
    k = o.retain(r / "plan.json", plan)
    dev = o.develop(r, k, t, anchors={name: o.tape_key(name, v) for name, v in t.items()})
    # The fixture has no release. Exercise the account boundary separately from the PUBLIC gate.
    from scripts.ops.paper_evidence_v1 import host, measurement
    from types import SimpleNamespace

    owner = host.Capture.__new__(host.Capture)
    owner.key = "b" * 64
    owner.pending = "c" * 64
    owner.release = SimpleNamespace(current=lambda at: True)
    owner.model = o.models(r, k, dev)[0]
    owner.limit = Decimal(100)
    owner.validate = lambda session, market: session._require_current_global_assignment()
    assignment = read_ranked_paper_slot_v1(cfg)[0]
    from src.ops.ranked_slot_run_source_v1 import read_paper_entry_admission_v1

    admission = read_paper_entry_admission_v1(cfg, assignment)
    bound = paper._read_cap24_binding(
        Path(cfg["paper_cap24"]["root"]), entry_repository_sha=admission.selection.repository_sha
    )
    session = paper.ZkpPaperEntryV1(
        root=root,
        repo=paper.REPO,
        revision=revision,
        initial_market=tape[0].market,
        duration=7200,
        slot=slot,
        ranked_config=cfg,
        entry_bound=bound,
    )
    cards = paper.InstrumentCardStreamV1(
        root=root,
        bound=bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper.paper_budget_source_v1(lambda: session),
        ranking_bound=bound,
    )
    token = host._active.set(owner)
    opened = False
    try:
        for record in tape:
            market = host.decision_market(record, cards.market)

            def clock(record=record):
                return record.booked

            version = cards.update_v1(market, now=record.reviewed)
            review, kwargs = paper._entry_arguments(None, session, cards, version, True, clock)
            with cards.observe_v1():
                row = host.opening_step(
                    session,
                    market,
                    clock,
                    kwargs,
                    version,
                    o.Sample(record.market, record.reviewed, record.reviewed),
                )
            cards.complete_v1(row)
            if row["status"] == "FIRST_FILL_BOOKED":
                plan, proof = measurement.opening(root, row, slot.lane_id, slot.native_id)
                assert plan["measured_paper"]["model"] == owner.model["version"]
                assert plan["measured_paper"]["order"] == owner.key and len(proof) == 3
                assert session.accounting.fill_order == [row["fill"]["fill_id"]]
                opened = True
                break
    finally:
        host._active.reset(token)
    assert opened is (not near_cut)
