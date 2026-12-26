"""Offline-only tests. Synthetic cards exercise the reader, never public provenance."""

from dataclasses import replace
from decimal import Decimal
import json

import pytest

from scripts.ops.solo_paper_v1 import market_rounds as m
from tests.ops.test_slot_entry_economics_v1 import _card, SOPH
from tests.ops.test_zkp_lane1_paper_opening_v1 import C1, _market

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
FIRST = (C1 + 62) * 1000


def point(step):
    market = _market(step, slot=SOPH, price=Decimal(".0335") + Decimal(".00001") * step)
    card = _card(market)
    now = market.observed_unix
    review = m.review_entry_cards_v1({"LANE_2": card}, now=now)["LANE_2"]
    review["card_version"] = m.digest(step)
    sample = m.originals.Sample(market, now, now)
    return m._Point(f"cycle-{step}", card, review, sample, now + 1)


def case(tmp_path, monkeypatch):
    source = tmp_path.resolve() / "scheduled-123-s2"
    folder = source / "decisions"
    folder.mkdir(parents=True)
    profile = dict(
        venue_order_transport=False,
        authority="NONE",
        repository_sha="a" * 40,
        execution_environment="INTERNAL_SIMULATED_EXECUTION",
        ranked_config=dict(
            authority="NONE",
            session_id=source.name,
            lane="LANE_2",
            surface="PAPER_EXCHANGE",
            n5_source=dict(repository_sha="a" * 40),
        ),
    )
    (source / "paper-profile.json").write_text(json.dumps(profile))
    for step in range(0, 270, 5):
        (folder / f"{FIRST + step * 2000}.json").write_text(json.dumps(step))
    request = m.plan(source, first_ms=FIRST, count=2, side="BUY")
    out = source.parent / "out"
    out.mkdir(mode=0o700)

    def synthetic(root, profile, stem, pin):
        step = (int(stem) - FIRST) // 2000
        assert m.digest(step) == pin
        return stem, point(step)

    monkeypatch.setattr(m, "_point", synthetic)
    return source, out, request


def replay(args):
    return m.run(*args, anchor=m.digest(args[-1]))


def test_two_rounds_and_replay(tmp_path, monkeypatch):
    args = case(tmp_path, monkeypatch)
    out = args[1]
    result = replay(args)
    snapshot = {p: p.read_bytes() for p in out.iterdir()}
    assert replay(args) == result and snapshot == {p: p.read_bytes() for p in out.iterdir()}
    assert (
        result["authority"] == "NONE" and result["promotion"] is result["training_target"] is False
    )
    records = [m.files.read_v1(p) for p in sorted(out.glob("*.json"))]
    updates = [r["value"] for r in records if r["stage"] == "models"]
    tests = [r["value"] for r in records if r["stage"] == "evaluation"]
    readers = [r["value"]["predictions"][0] for r in records if r["stage"] == "development"]
    first, last = updates
    assert readers[1]["model"] == first["candidate"] == last["selected"]
    assert last["candidate"] == result["research_model"]
    for update, test in zip(updates, tests, strict=True):
        before, after = test["predictions"]
        assert before["model"] == update["reference"] and after["model"] == update["candidate"]
        assert before["card"] == after["card"] and before["gross"] != after["gross"]
        assert before["expected_net_quote"] != after["expected_net_quote"]
    model = m.files.load(out / (last["candidate"] + ".model"), last["candidate"])
    assert [r["session"] for r in model["rows"]] == ["cycle-5", "cycle-50", "cycle-95", "cycle-185"]
    assert set(model["sessions"]).isdisjoint(t["cycle"] for t in tests)
    (out / (first["candidate"] + ".model")).unlink()
    with pytest.raises(ValueError, match="GAP_ON_DISK"):
        replay(args)


@pytest.mark.parametrize("kind", ["removed", "changed", "redirect", "transport", "gap", "profile"])
def test_input_rejection(tmp_path, monkeypatch, kind):
    args = case(tmp_path, monkeypatch)
    source, out, request = args
    path = source / "decisions" / (str(FIRST + 10000) + ".json")
    if kind in {"removed", "gap"}:
        path.unlink()
        if kind == "gap":
            request["rows"].pop(1)
    if kind == "changed":
        path.write_text("6")
    if kind == "redirect":
        path.unlink()
        path.symlink_to(source / "paper-profile.json")
    if kind == "transport":
        profile = source / "paper-profile.json"
        value = dict(json.loads(profile.read_bytes()), venue_order_transport=True)
        profile.write_text(json.dumps(value))
        request["profile"] = m.digest(value)
    if kind == "profile":
        request["side"] = "SELL"
        with pytest.raises(ValueError, match="ANCHOR"):
            m.run(*args, anchor="0" * 64)
        return
    with pytest.raises(ValueError, match="ARCHIVE_(GAP|PATH|ANCHOR|PROFILE)"):
        replay(args)
    assert not list(out.glob("*.model"))


def test_synthetic_receipts_never_admitted():
    market = point(0).sample.market
    config = dict(session_id="scheduled-123-s2")
    receipts = {
        k: replace(s, pretrade_decision_id=f"scheduled-123-s2:0:{k}")
        for k, s in market.source_observations.items()
    }
    with pytest.raises(ValueError, match="ARCHIVE_PUBLIC"):
        m._public(replace(market, source_observations=receipts), config)


@pytest.mark.parametrize(
    ("steps", "reason"),
    [([], "INCOMPLETE"), ([0, 5], "UNMEASURED"), ([10], "LATE_START"), ([5, 45], "ARCHIVE_LATE")],
)
def test_maturity_and_start_limits(tmp_path, steps, reason):
    root = tmp_path.resolve() / "out"
    root.mkdir(mode=0o700)
    log = m._Log(root)
    request = dict(first_ms=FIRST, side="BUY", limit="1")
    with pytest.raises(ValueError, match=reason):
        m._window(log, map(point, steps), FIRST / 1000, request, [], "warmup")
    assert not list(root.glob("*.model"))


def test_reject_new_inventory_during_replay(tmp_path, monkeypatch):
    args = case(tmp_path, monkeypatch)
    original = m._points

    def changed(source, request):
        yield from original(source, request)
        (source / "decisions" / f"{FIRST}.json").write_text("1")

    monkeypatch.setattr(m, "_points", changed)
    with pytest.raises(ValueError, match="ARCHIVE_CHANGED"):
        replay(args)
    assert all(m.files.read_v1(p)["stage"] != "complete" for p in args[1].glob("*.json"))


def test_wrong_lane_and_overlapping_output(tmp_path, monkeypatch):
    source, _, request = case(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="ARCHIVE_PLAN"):
        m.plan(source.parent / "scheduled-123-s3", first_ms=FIRST, count=2, side="BUY")
    with pytest.raises(ValueError, match="ARCHIVE_OUTPUT"):
        replay((source, source, request))


def test_standalone_pilot_keeps_its_identity(tmp_path, monkeypatch):
    source, _, _ = case(tmp_path, monkeypatch)
    pilot = source.rename(source.parent / "paper5-123-b")
    request = m.plan(pilot, first_ms=FIRST, count=2, side="SELL")
    assert request["session"] == pilot.name and m._lane(pilot.name) == "LANE_5"
    with pytest.raises(ValueError, match="ARCHIVE_PROFILE"):
        next(m._points(pilot, request))


def test_only_the_proven_opening_digest_may_differ(tmp_path):
    source = tmp_path.resolve() / "paper5-123-b"
    source.mkdir()
    row = dict(cycle_id="paper5-123-b:paper:1700000102000:LANE_5", observed_unix=1700000102.2)
    proof = dict(observed_unix=row["observed_unix"])
    profile = {m.five.PROOF: proof}
    recorded = dict(row, **{m.five.RESULT: m.digest(proof)})
    path = source / "initial-result.json"
    path.write_text(json.dumps(recorded))
    m._decision(source, profile, row, recorded)
    with pytest.raises(ValueError, match="ARCHIVE_OPENING"):
        m._decision(source, profile, dict(row, observed_unix=1), recorded)
    with pytest.raises(ValueError, match="ARCHIVE_OPENING"):
        m._decision(source, {m.five.PROOF: dict(proof, extra=1)}, row, recorded)
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="ARCHIVE_OPENING"):
        m._decision(source, profile, row, recorded)
