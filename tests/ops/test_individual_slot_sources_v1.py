"""I05. Inputs are reconstructed before the comparison consumer sees them."""

from decimal import Decimal as D, localcontext
from hashlib import sha256
import json

import pytest

from scripts.ops import individual_slot_sources_v1 as source
from scripts.ops import prepare_individual_slot_trials_v1 as report
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops.test_double_play_individual_economics_v1 import sample
from tests.ops.test_slot_entry_economics_v1 import _card, _market
from tests.ops.test_zkp_lane1_paper_opening_v1 import XperpPaperSlotV1


def setup_history(seconds=(120, 240)):
    card = _card(_market(slot=XperpPaperSlotV1("LANE_2", "UP", "310919")))
    req = sample(card, seconds)
    req.pop("identity")
    req.pop("kind")
    req["side"] = "BUY"
    rows = req.pop("episodes")
    for i, r in enumerate(rows):
        r.update(
            session=f"scheduled-{i + 1}-s2",
            closed_by=f"close{i}",
            confirmation=digest(["ack", i]),
            manifest=digest(["manifest", i]),
            position_episode=f"position{i}",
            outcome=digest(["outcome", i]),
        )
        r["identity"] = dict(r["identity"])
    return card, req, rows


def compare(card, request, rows):
    return source._compare_records(card, request, rows)["body"]


def test_strict_prefix_even_at_one_nanosecond_and_no_future_digest():
    card, req, rows = setup_history()
    now = source.ns(req["decision_unix"])
    empty = compare(card, req, [])
    one = compare(card, req, rows[:1])
    assert empty["status"] == "NO_CONFIRMED_DURATION" and one["status"] == "ONE_DURATION_ONLY"
    second = rows[1]
    for known in (now + 1, now):
        second["confirmed_ns"] = known
        assert compare(card, req, rows) == one
    second["confirmed_ns"] = now - 1
    result = compare(card, req, rows[::-1])
    estimate = result["estimate"]["body"]
    assert estimate["count"] == 2 and estimate["median_seconds"] == "180"
    assert result["evidence"]["body"]["episodes"] == rows
    assert result["authority"] == "NONE"
    assert not any(
        result[k]
        for k in ("training_allowed", "productive_entry_admitted", "productive_apply_authorized")
    )


def test_inventory_must_come_from_original_sessions(tmp_path, monkeypatch):
    card, req, rows = setup_history((120, 180))
    inventory = sealed([{k: r[k] for k in ("session", "manifest", "confirmation")} for r in rows])
    request = sealed(req)

    def verify(path, *, manifest, confirmation):
        (row,) = [r for r in rows if r["session"] == path.name]
        assert path.parent == tmp_path and (manifest, confirmation) == (
            row["manifest"],
            row["confirmation"],
        )
        return row

    def run():
        return source.compare_entry(
            card,
            tmp_path,
            request=request,
            trusted_request=digest(req),
            inventory=inventory,
            trusted_inventory=inventory["sha256"],
        )["body"]

    monkeypatch.setattr(source, "paper_opening", verify)
    measurements = run()["estimate"]["body"]["measurements"]
    assert [m["report"]["body"]["horizon_minutes"] for m in measurements] == [2, 3]
    request["body"] = dict(req, quantity="1")
    with pytest.raises(ValueError, match="SEAL"):
        run()
    request = sealed(req)
    inventory["body"][0]["manifest"] = "a" * 64
    with pytest.raises(ValueError, match="SEAL"):
        run()
    for name in ("scheduled-1-s5", "../scheduled-1-s2", "paper-retry-3", "scheduled-2-s2"):
        inventory = sealed([dict(r, session=name) for r in inventory["body"]])
        with pytest.raises(ValueError, match="SESSION"):
            run()


@pytest.mark.parametrize(
    "key", ["mode", "lane", "instrument", "native", "currency", "unit", "side"]
)
def test_foreign_identity_cannot_supply_a_second_duration(key):
    card, req, rows = setup_history()
    rows[1]["identity"][key] = "another"
    assert compare(card, req, rows) == compare(card, req, rows[:1])


@pytest.mark.parametrize(
    "key",
    [
        "slot",
        "role",
        "kind",
        "session",
        "episode",
        "closed_by",
        "decision",
        "confirmation",
        "outcome",
        "manifest",
        "open_ns",
        "closed_ns",
        "confirmed_ns",
    ],
)
def test_mixed_roles_replay_overlap_and_missing_proof_fail_closed(key):
    card, req, rows = setup_history()
    a, b = rows
    b[key] = dict(
        slot=5,
        role="INDEPENDENT",
        kind="REVERSAL",
        session="scheduled-1-s5",
        episode=a["episode"],
        closed_by=a["closed_by"],
        decision=req["decision"],
        confirmation=a["confirmation"],
        outcome="",
        manifest="",
        open_ns=a["confirmed_ns"],
        closed_ns=b["open_ns"],
        confirmed_ns=b["closed_ns"] - 1,
    )[key]
    with pytest.raises(ValueError):
        compare(card, req, rows)


@pytest.mark.parametrize(
    "field",
    ["book", "mark", "selection", "budget", "training_allowed", "quantity", "decision_unix"],
)
def test_request_cannot_rebind_card_or_grant_authority(field):
    card, req, rows = setup_history()
    req[field] = {
        "training_allowed": True,
        "quantity": "0",
        "decision_unix": req["decision_unix"] - 1,
    }.get(field, "stale")
    with pytest.raises(ValueError):
        compare(card, req, rows)


def shadow_cycle(i):
    ids = dict(
        session_id="scheduled-11-s1",
        instrument_id="i",
        cycle_id=f"c{i}",
        decision_id=f"d{i}",
        cycle_index=i,
        intent_id=f"t{i}",
    )
    side, qty = ("BUY", "2") if i == 1 else ("SELL", "4")
    fill = dict(
        **ids,
        fill_id=f"f{i}",
        side=side,
        quantity=qty,
        quantity_contracts=qty,
        quote_currency="USDT",
        reversal_decision_id="rev",
    )
    intent = dict(
        **ids,
        intended_side=side,
        intended_quantity=qty,
        intent_action="NET_REVERSAL",
        position_management_decision_id="rev",
    )
    t = i * 100
    c = dict(
        **ids,
        decision_outcome="enter_long" if i == 1 else "no_action",
        execution_eligible=False,
        fill_id=fill["fill_id"],
        fill=fill,
        intended_action=intent,
        portfolio_snapshot=dict(
            orders_submitted=False,
            broker_writes=False,
            applied_fill_ids=[fill["fill_id"]],
            state={"positions": {"i": {"quantity": "2" if i == 1 else "-2"}}},
        ),
        shadow_decision_timing=dict(
            mark_event_ts_unix=t,
            mark_receive_ts_unix=t + 1,
            decision_input_available_ts_unix=t + 2,
            decision_cycle_ts_unix=t + 3,
            bridge_return_ts_unix=t + 4,
        ),
    )
    receipt = dict(
        status="FILLED",
        fill_id=fill["fill_id"],
        cycle_id=ids["cycle_id"],
        session_id=ids["session_id"],
    )
    if i == 1:
        c["ranked_shadow_first_purchase"] = dict(
            **receipt,
            lane_id="LANE_1",
            host_decision_id="d1",
            entry=dict(
                session_id=ids["session_id"],
                lane_id="LANE_1",
                n5_assignment={"lane_id": "LANE_1"},
                instrument_id="i",
                status="CONFIRMED",
                quantity_contracts="2",
                base_per_contract="1",
                entry_action="FIRST_PURCHASE",
            ),
        )
    else:
        c["ranked_shadow_reversal"] = dict(
            **receipt,
            opening_fill_id="f1",
            previous_fill_id="f1",
            side=side,
            quantity_contracts=qty,
            position_before_contracts="2",
            position_after_contracts="-2",
            decision_id="rev",
            instrument_id="i",
        )
    return c


def test_shadow_uses_only_completed_flat_entry_and_bound_bridge_receipt():
    first, last = shadow_cycle(1), shadow_cycle(2)
    args = ("scheduled-11-s1", "i", "native")
    assert source._shadow_rows([first], *args) == []
    (row,) = source._shadow_rows([first, last], *args)
    assert row["closed_ns"] - row["open_ns"] == 100 * 10**9
    assert row["confirmed_ns"] == 204 * 10**9 and row["confirmation"] == digest(last)
    assert (row["episode"], row["closed_by"], row["identity"]["side"]) == ("f1", "f2", "BUY")
    last["shadow_decision_timing"]["decision_input_available_ts_unix"] = 204
    with pytest.raises(ValueError, match="CLOCK"):
        source._shadow_rows([first, last], *args)
    last = shadow_cycle(2)
    last["portfolio_snapshot"]["broker_writes"] = True
    with pytest.raises(ValueError, match="SCOPE"):
        source._shadow_rows([first, last], *args)


def test_shadow_bundle_status_and_ledger_are_both_required(tmp_path, monkeypatch):
    folder = tmp_path / "scheduled-11-s1"
    lane = folder / "LANE_1"
    lane.mkdir(parents=True)
    profile = b'{"canonical_instrument_id":"i"}'
    (lane / "slot.json").write_bytes(profile)
    ledger = folder / "bridge_cycle_ledger.jsonl"
    ledger.write_text("".join(json.dumps(shadow_cycle(i)) + "\n" for i in [1, 2]))
    pins = (sha256(ledger.read_bytes()).hexdigest() + "  bridge_cycle_ledger.jsonl\n").encode()
    (folder / "evidence_manifest.sha256").write_bytes(pins)
    anchor = sha256(pins).hexdigest()
    summary = dict(
        status="INCOMPLETE",
        manifest=anchor,
        profile_sha256=sha256(profile).hexdigest(),
        instrument="native",
    )
    monkeypatch.setattr(source, "inspect", lambda *_: summary)
    monkeypatch.setattr(source, "shadow_evidence", lambda *_: folder)
    with pytest.raises(ValueError, match="INCOMPLETE"):
        source.shadow_openings(folder, manifest=anchor, expected_profile=summary["profile_sha256"])
    summary["status"] = "HISTORICAL_ONLY"
    (row,) = source.shadow_openings(
        folder, manifest=anchor, expected_profile=summary["profile_sha256"]
    )
    assert row["manifest"] == anchor
    ledger.write_bytes(ledger.read_bytes() + b" ")
    with pytest.raises(ValueError, match="LEDGER"):
        source.shadow_openings(folder, manifest=anchor, expected_profile=summary["profile_sha256"])


def close_input():
    price = dict(
        quote=dict(side="BUY", turnover="24.3840", gross="0.1280"),
        cash="-24.39619200",
        closing_fee="0.01219200",
        net="0.10355200",
        opening_fee="0.01225600",
        status="POSITIVE",
    )
    binding = dict(contract=dict(contract_size="10"), fee="0.0005")
    row = dict(
        position="-32",
        stop="0.077",
        mark="0.0766",
        side="short",
        price=price,
        liquidity=dict(
            risk_admitted=True, quantity_contracts="32", reason_codes=[], book_sha256="a"
        ),
        book="a",
        distance="0.0006372710628702778",
        counter="0.0001",
        original="input",
        known_ns=100,
        decision="a",
        episode="ep",
    )
    return row, binding


def test_short_close_buyback_cash_is_negative_even_at_positive_net():
    obs = report._observed(*close_input())
    assert obs.close_cash == D("-24.39619200") and obs.net == D("0.10355200")
    assert obs.cash_d == D("0.203926740118488896") and obs.consumer == "input"


@pytest.mark.parametrize(
    "part,field,value",
    [
        ("liquidity", "risk_admitted", False),
        ("liquidity", "reason_codes", ["uncovered"]),
        ("liquidity", "quantity_contracts", "31"),
        ("liquidity", "book_sha256", "other"),
        ("price", "net", "0.128"),
        ("price", "opening_fee", "0"),
        ("price", "closing_fee", "0"),
        ("price", "cash", "24.39619200"),
        ("price", "status", "BLOCKED"),
        ("quote", "side", "SELL"),
        ("quote", "turnover", "24.38"),
        ("row", "position", "32"),
        ("row", "stop", "0.0766"),
        ("row", "distance", "0"),
        ("row", "counter", "0.002"),
    ],
)
def test_uncovered_or_inconsistent_close_never_reaches_the_policy(part, field, value):
    row, binding = close_input()
    target = dict(
        liquidity=row["liquidity"], price=row["price"], quote=row["price"]["quote"], row=row
    )[part]
    target[field] = value
    with pytest.raises(ValueError):
        report._observed(row, binding)


def test_paper_first_cross_ends_one_flat_episode_and_requires_exact_ack(tmp_path, monkeypatch):
    from types import SimpleNamespace

    root = tmp_path / "scheduled-22-s2"
    (root / "confirmations").mkdir(parents=True)
    identity = SimpleNamespace(
        lane_id="LANE_2", venue_native_id="UP-USDT-SWAP", instrument_id="native"
    )
    manifest = root / "MANIFEST.sha256"
    manifest.write_bytes(b"frozen")
    expected = sha256(manifest.read_bytes()).hexdigest()
    first = dict(fill_id="first", side="SELL", quantity="32", event_time_unix=100)
    reverse = dict(fill_id="reverse", side="BUY", quantity="63", event_time_unix=160)
    plan = dict(
        decision_id="close",
        cycle_id="c",
        current_contracts="-32",
        target_contracts="31",
        binding_digest="binding",
        source_hashes={"mark": "mark"},
    )
    archive = SimpleNamespace(
        manifest=manifest,
        manifest_raw=manifest.read_bytes(),
        contract_size=10,
        profile={"instrument_binding": {"selection_integrity_digest": "binding"}},
        opening=dict(fill=first, status="FIRST_FILL_BOOKED", decision_id="open"),
        closed=lambda: dict(ep=(identity, None, dict(fill=reverse, plan=plan)), successor=None),
    )
    outcome = dict(
        authority="NONE",
        archive_manifest_sha256=expected,
        currency="USDT",
        outcome_digest=digest("outcome"),
        session_id=root.name,
        fill_bindings=[
            dict(
                decision_id="open",
                decision_outcome="enter_short",
                episode_fill_role="OPEN",
                episode_contracts="32",
                fill_id="first",
            ),
            dict(
                decision_id="close",
                cycle_id="c",
                episode_fill_role="CLOSE",
                episode_contracts="32",
                fill_id="reverse",
            ),
        ],
    )
    ack = dict(
        schema="up_paper_confirmed.v1",
        session=root.name,
        lane=identity.lane_id,
        native_id=identity.venue_native_id,
        binding_digest="binding",
        fill_id="reverse",
        decision_id="close",
        cycle_id="c",
        execution_mark_sha256="mark",
        confirmed_ns=160000000001,
    )
    path = root / "confirmations" / (source.canonical_digest_v1(dict(fill_id="reverse")) + ".json")
    monkeypatch.setattr(source, "_Archive", lambda folder: archive)
    monkeypatch.setattr(source, "read_xperp_paper_episode_outcome_v1", lambda *a, **kw: outcome)

    def verify(data, anchor=None):
        path.write_text(json.dumps(data))
        return source.paper_opening(root, manifest=expected, confirmation=anchor or digest(data))

    row = verify(ack)
    assert row["identity"]["side"] == "SELL" and row["position_episode"] == "ep"
    assert row["closed_ns"] == 160000000000 and row["confirmed_ns"] == row["closed_ns"] + 1
    with monkeypatch.context() as patch, localcontext() as caller:
        caller.prec = 9
        patch.setitem(first, "event_time_unix", 100.000000001)
        assert verify(ack)["open_ns"] == 100000000001
        patch.setitem(first, "event_time_unix", 100.0000000001)
        with pytest.raises(ValueError, match="PRECISION"):
            verify(ack)
    with pytest.raises(ValueError, match="MANIFEST"):
        source.paper_opening(root, manifest="f" * 64, confirmation=digest(ack))
    with pytest.raises(ValueError, match="CONFIRMATION"):
        verify(dict(ack, confirmed_ns=160000000002), digest(ack))
    for k in (
        "fill_id",
        "cycle_id",
        "execution_mark_sha256",
        "binding_digest",
        "session",
        "lane",
        "decision_id",
        "native_id",
    ):
        with pytest.raises(ValueError, match="CONFIRMATION"):
            verify(dict(ack, **{k: "unrelated"}))
    with pytest.raises(ValueError, match="CLOSURE"):
        verify(dict(ack, confirmed_ns=159999999999))
    reverse["quantity"] = "32"
    with pytest.raises(ValueError, match="PAPER_CHAIN"):
        verify(ack)


def test_reference_session_never_enters_new_policy():
    with pytest.raises(ValueError, match="PROTECTION_SCOPE"):
        report._protection({}, {"lane": "LANE_5"}, {}, {"binding": {}})
