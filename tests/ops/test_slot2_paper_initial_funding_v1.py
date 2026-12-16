"""Offline proof of the one-shot handoff, cold replay and isolation of Paper 2."""

from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from scripts.ops.scheduled_test_slots_v1 import host
from src.ops.bounded_peaktrade_system_composition_v1 import slot2_paper_initial_funding_v1 as start
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import (
    Slot2FundingReader,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    bind_zkp_paper_market_v1,
)
from types import SimpleNamespace
from scripts.ops import run_zkp_lane1_paper_v1 as paper, slot2_paper_v1 as solo
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    retain_public_paper_sources_v1,
)
from tests.ops import test_single_selected_future_runtime_binding_v1 as originals
from tests.ops import test_zkp_lane1_paper_opening_v1 as markets
from tests.ops.test_slot2_paper_preparation_v1 import approved, env, job, queued_job  # noqa: F401

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def read(path):
    return json.loads(path.read_bytes())


def change(receipt, **terms):
    payload = dict(receipt.payload, data=[dict(receipt.payload["data"][0], **terms)])
    return replace(
        receipt, payload=payload, body_sha256=sha256(json.dumps(payload).encode()).hexdigest()
    )


@pytest.fixture
def prepared(job):
    assert job.prepare() == 0
    cfg = read(job.profile)
    packet = Path(cfg["paper_account_opening"]["market_dir"])
    prior = read(packet / "funding.json")["data"][0]
    job.config, job.packet, job.prior = cfg, packet, prior
    job.policy = markets.load_paper_liquidity_policy_v1(markets.REPO)
    return job


def snapshot(case, *, label="0", age=181, **terms):
    receipts, policy, now = markets._observations(2, slot=case.slot, funding_cut=markets.C1 + 1200)
    terms.setdefault("ts", str(round((now - age) * 1000)))
    receipts["funding"] = change(receipts["funding"], **terms)
    receipts = {
        name: replace(r, pretrade_decision_id=f"{case.root.name}:{label}:{name}")
        for name, r in receipts.items()
    }
    bodies = {key: json.dumps(r.payload).encode() for key, r in receipts.items()}
    return receipts, bodies, now


def reader(case):
    return start.Slot2StartReader(case.root, case.config, case.slot, case.policy)


def bind(case, source, packet):
    receipts, bodies, now = packet
    return bind_zkp_paper_market_v1(
        receipts,
        policy=case.policy,
        slot=case.slot,
        original_bodies=bodies,
        observed_unix=now,
        funding_reader=source,
    )


@pytest.mark.parametrize(
    "age, replaced", [(0.5, False), (10, False), (180, False), (180.101, True)]
)
def test_first_get_priority_then_only_original_poll_history(prepared, age, replaced):
    c = prepared
    source = reader(c)
    packet = snapshot(c, age=age)
    current = packet[0]["funding"]
    market = bind(c, source, packet)
    assert bool(market.funding_selection) is replaced
    expected = (
        read(c.packet / "receipts.json")["funding"]["body_sha256"]
        if replaced
        else current.body_sha256
    )
    assert market.source_hashes["funding"] == expected
    assert source.latest.receipt == current
    assert all(
        market.source_hashes[k] == r.body_sha256 for k, r in packet[0].items() if k != "funding"
    )
    with pytest.raises(ValueError, match="CONSUMED"):
        bind(c, source, packet)
    if replaced:
        # A second stale GET cannot fall back to the preparation. Compare with the frozen poll reader.
        poll = snapshot(c, label="poll-1", age=182)
        control = Slot2FundingReader(c.root.name, c.slot)
        control.choose(*packet)
        assert control.choose(*poll) is source.choose(*poll) is None
        with pytest.raises(ValueError, match="CLOCK_OR_BOUNDS"):
            bind(c, source, poll)


@pytest.mark.parametrize(
    "fault",
    [
        "rate",
        "cap",
        "period",
        "method",
        "equal-event-conflict",
        "expired-during-get",
        "wrong-session",
        "wrong-instrument",
        "http",
        "old-receipt",
        "other-poll",
        "digest",
        "future",
    ],
)
def test_invalid_start_is_never_repaired_by_preparation(prepared, fault):
    c = prepared
    source = reader(c)
    changes = {
        "rate": dict(fundingRate="0.0002"),
        "cap": dict(maxFundingRate="0.004"),
        "period": dict(nextFundingTime=str(int(c.prior["nextFundingTime"]) + 1)),
        "method": dict(method="next_period"),
        "equal-event-conflict": dict(ts=c.prior["ts"], fundingRate="0.0002"),
        "expired-during-get": dict(age=180.001),
        "wrong-instrument": dict(instId="OTHER-USDT-SWAP"),
        "other-poll": dict(label="1"),
        "future": dict(age=-1),
    }
    receipts, bodies, now = snapshot(c, **changes.get(fault, {}))
    if fault == "http":
        receipts["funding"] = replace(receipts["funding"], http_status=429)
    if fault == "old-receipt":
        receipts["funding"] = replace(
            receipts["funding"],
            acquired_at_utc=datetime.fromtimestamp(now - 16, timezone.utc).isoformat(),
        )
    if fault == "wrong-session":
        receipts["mark"] = replace(receipts["mark"], pretrade_decision_id="foreign:0:mark")
    if fault == "digest":
        bodies["funding"] += b" "
    with pytest.raises(ValueError):
        bind(c, source, (receipts, bodies, now))
    with pytest.raises(ValueError, match="CONSUMED"):
        bind(c, source, snapshot(c))


@pytest.mark.parametrize(
    "damage", ["pin", "folder", "sibling", "receipt", "mark", "fx", "funding", "link", "cap24"]
)
def test_failed_or_foreign_opening_cannot_cross_the_process_boundary(prepared, damage):
    c = prepared
    source = c.config["paper_account_opening"]
    if damage == "pin":
        source[start.PIN]["receipts_sha256"] = "0" * 64
    elif damage == "folder":
        (rejected,) = [d for d in c.packet.parent.glob("opening-market-*") if d != c.packet]
        source["market_dir"] = str(rejected)
    elif damage == "sibling":
        c.config["lane"] = "LANE_5"
    elif damage == "receipt":
        path = c.packet / "receipts.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif damage == "link":
        (c.packet / "copy").hardlink_to(c.packet / "funding.json")
    elif damage == "cap24":
        path = Path(c.config["paper_cap24"]["root"]) / start.BINDING_RESULT_FILENAME
        path.write_text(json.dumps(dict(read(path), mark_body_sha256="0" * 64)))
    else:
        (c.packet / (("usdc-index" if damage == "fx" else damage) + ".json")).write_bytes(b"{}")
    with pytest.raises(ValueError):
        reader(c)


@pytest.fixture(autouse=True)
def matching_contract_grid(monkeypatch):
    instrument = originals._perp

    def grid(*args, **kwargs):
        return dict(instrument(*args, **kwargs), tickSz="0.00001", maxMktSz="400000")

    monkeypatch.setattr(originals, "_perp", grid)


@historical_slot_scenario()
def run_session(case, monkeypatch, *, interruption=False, primary=False):
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as writer

    root = case.root
    elapsed = [0]
    calls = []

    def capture(policy, *, label, output, slot, funding_reader):
        assert slot == case.slot and len(calls) < 10
        calls.append(label)
        receipts, _, now = markets._observations(
            1 + len(calls), slot=slot, funding_cut=markets.C1 + 1200
        )
        if len(calls) == 1:
            receipts["funding"] = change(receipts["funding"], ts=str(round((now - 301) * 1000)))
        receipts["usdc-index"] = change(receipts["usdc-index"], idxPx="1.01")
        case.clock.now = now
        if primary:
            from tests.ops.test_scheduled_funding_source_v1 import collect_primary

            return collect_primary(case, label, output, funding_reader, receipts, policy)
        bodies = {}
        with retain_public_paper_sources_v1(output) as retain:
            for name, response in receipts.items():
                receipts[name] = replace(response, pretrade_decision_id=label + ":" + name)
                bodies[name] = json.dumps(response.payload).encode()
                retain(name, receipts[name], bodies[name])
        return bind_zkp_paper_market_v1(
            receipts,
            policy=policy,
            slot=slot,
            observed_unix=now,
            original_bodies=bodies,
            funding_reader=funding_reader,
        )

    def wait(seconds):
        elapsed[0] += seconds
        if (root / "opening-fill.json").exists():
            (root / "STOP").touch()

    def revision(args, **kw):
        assert args[-2:] == ["rev-parse", "HEAD"]
        return case.run.sha

    monkeypatch.setattr(paper, "subprocess", SimpleNamespace(check_output=revision))
    monkeypatch.setattr(paper, "_capture", capture)
    monkeypatch.setattr(paper, "time", case.clock.time)
    monkeypatch.setattr(paper, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(paper, "sleep", wait)
    args = ["start", "--run-root", str(root), "--duration-seconds", "7200"]
    if interruption:

        class Interrupted(Exception):
            pass

        write = writer.immutable_json_v1

        def fail(path, data):
            if path.name == "opening-fill.json":
                raise Interrupted
            return write(path, data)

        with monkeypatch.context() as crash:
            crash.setattr(writer, "immutable_json_v1", fail)
            with pytest.raises(Interrupted):
                solo.main(args)
        window = (root / "window.json").read_bytes()
        (root / "STOP").touch()
        assert solo.main(["resume", "--run-root", str(root)]) == 0
        assert (root / "window.json").read_bytes() == window
    else:
        assert solo.main(args) == 0
    assert (root / "opening-fill.json").is_file()
    assert calls.count(root.name + ":0") == 1


@pytest.mark.parametrize("interruption", [False, True])
def test_prepared_choice_to_real_card_fill_and_cold_readback(prepared, monkeypatch, interruption):
    c = prepared
    root = c.root
    run_session(c, monkeypatch, interruption=interruption)
    profile = read(root / "paper-profile.json")
    proof = profile[start.PROOF]
    result = read(root / "initial-result.json")
    raw = root.with_name(root.name + "-inputs")
    assert result["funding_selection"] == proof["funding_selection"]
    assert (
        proof["current"]["body_sha256"] == sha256((raw / "funding.json").read_bytes()).hexdigest()
    )
    assert proof["funding_sha256"] != proof["current"]["body_sha256"]
    assert proof["funding_sha256"] == sha256((c.packet / "funding.json").read_bytes()).hexdigest()
    assert result[start.RESULT] == start.canonical_digest_v1(proof)
    version = root / "instrument-cards/LANE_2/versions" / result["entry_review"]["card_version"]
    card = read(version / "decision.json")["body"]
    actual = {
        k: sha256((raw / (k + ".json")).read_bytes()).hexdigest()
        for k in read(raw / "receipts.json")
    }
    assert len(actual) == 13
    actual["funding"] = proof["funding_sha256"]
    assert (
        result["source_hashes"]
        == actual
        == {k: v["body_sha256"] for k, v in card["sources"].items()}
    )
    assert card["master_v2"]["decision"] == result
    assert (
        profile["allocation_fx_source"]
        == read(c.packet / "receipts.json")["usdc-index"]["body_sha256"]
    )
    assert profile["allocation_fx_source"] != actual["usdc-index"]
    assert read(root / "opening-fill.json")["accounting"]["fill_count"] == 1
    assert all(
        "slot2_initial_funding_digest" not in read(p)
        for p in (root / "public").glob("*/result.json")
    )
    start.verify_initial(root, profile)
    assert (
        host.read_completion(
            2, root, c.cfg, c.run.sha, start.canonical_digest_v1(c.config), c.run.created
        )
        == "WINDOW_ENDED_OCCUPIED"
    )


@pytest.mark.parametrize("age", [0.5, 181])
def test_use_deadline_is_checked_again_after_binding(prepared, age):
    c = prepared
    market = bind(c, reader(c), snapshot(c, age=age))
    funding = start.FundingGet(
        market.source_observations["funding"], market.original_bodies["funding"]
    )
    deadline = min(funding.received + 15, funding.event_ms / 1000 + 180)
    start.require_fresh(market, deadline)
    with pytest.raises(ValueError):
        start.require_fresh(market, deadline + 0.001)


def test_late_preparation_allows_only_a_fresh_current_get(prepared):
    c = prepared

    def delayed(age):
        receipts, bodies, now = snapshot(c, age=age)
        receipts["funding"] = replace(
            receipts["funding"],
            acquired_at_utc=datetime.fromtimestamp(now + 20, timezone.utc).isoformat(),
        )
        return receipts, bodies, now + 20

    assert reader(c).choose(*delayed(1)) is None
    with pytest.raises(ValueError, match="OUTSIDE_OBSERVATION"):
        reader(c).choose(*delayed(181))


def test_corrupt_start_blocked_before_resume_and_scheduler_acceptance(prepared, monkeypatch):
    c = prepared
    run_session(c, monkeypatch)
    root = c.root
    inputs = root.with_name(root.name + "-inputs")
    profile = root / "paper-profile.json"
    initial = root / "initial-result.json"

    def accept():
        return host.read_completion(
            2, root, c.cfg, c.run.sha, start.canonical_digest_v1(c.config), c.run.created
        )

    assert accept() == "WINDOW_ENDED_OCCUPIED"
    for path, replacement in (
        (inputs / "funding.json", (c.packet / "funding.json").read_bytes()),
        (inputs / "mark.json", (c.packet / "mark.json").read_bytes()),
        (inputs / "receipts.json", (inputs / "receipts.json").read_bytes() + b" "),
        (c.packet / "funding.json", b"{}"),
        (initial, json.dumps(dict(read(initial), funding_selection=None)).encode()),
        (initial, json.dumps(dict(read(initial), **{start.RESULT: "1" * 64})).encode()),
        (
            profile,
            json.dumps({k: v for k, v in read(profile).items() if k != start.PROOF}).encode(),
        ),
    ):
        before = path.read_bytes()
        path.write_bytes(replacement)
        with pytest.raises(ValueError):
            accept()
        with pytest.raises(SystemExit) as exc:
            solo.main(["resume", "--run-root", str(root)])
        assert exc.value.code == 2
        path.write_bytes(before)
    assert accept() == "WINDOW_ENDED_OCCUPIED"
    stripped = read(profile)
    del stripped[start.PROOF], stripped["ranked_config"]["paper_account_opening"][start.PIN]
    with pytest.raises(ValueError, match="PIN_MISSING"):
        start.verify_initial(root, stripped)


def test_legacy_profile_has_no_new_authority(tmp_path):
    profile = {"ranked_config": {"paper_account_opening": {"digest": "legacy"}}}
    assert start.verify_initial(tmp_path / "historical", profile) is None
    with pytest.raises(ValueError, match="PIN_MISSING"):
        start.verify_initial(tmp_path / "historical", dict(profile, **{start.PROOF: {}}))
