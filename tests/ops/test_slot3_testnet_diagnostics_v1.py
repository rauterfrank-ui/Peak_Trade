"""Slot 3 only. Real offline host producers and the retained journal, no exchange."""

import json
from pathlib import Path
import subprocess
from dataclasses import replace
from decimal import Decimal
from src.ops.slot3_testnet_diagnostics_v1 import archive
from hashlib import sha256
import pytest

from tests.ops import test_slot3_demo_mark_stream_v1 as host
from tests.ops.test_slot3_demo_mark_stream_v1 import (
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from src.ops.slot3_testnet_diagnostics_v1.report import collect, summarize
from src.ops.slot3_testnet_diagnostics_v1.sources import Invalid
from src.ops.slot3_testnet_diagnostics_v1.timeline import replay

REV = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], text=True
).strip()


@pytest.fixture(autouse=True)
def bind_session_revision(request):
    if "runtime_case" in request.fixturenames:
        config = request.getfixturevalue("ranked_config")
        pin = config["fixed_pin"]
        config["repository_sha"] = REV
        pin["receipt"]["revision"] = REV
        pin["receipt_digest"] = host.digest(pin["receipt"])


def hashes(root):
    return {
        f.relative_to(root): sha256(f.read_bytes()).digest() for f in root.rglob("*") if f.is_file()
    }


def simulate(points):
    reference = 100.0
    regime = "bull"
    events = []
    for stamp, mark in points:
        row = replay("synthetic", regime, reference, mark, 0.02, 100.0, basis_epoch=1)
        regime = row["regime"]
        reference = row["running_reference"]
        events.append((stamp, row["switched"], regime))
    return events


def test_episode_opening_requires_actual_crossing_and_strict_exchange_order():
    from src.ops.slot3_testnet_diagnostics_v1.execution import (
        episode_opening_ms,
        relate_marks_to_openings,
    )

    fills = [
        {"fillSz": "2", "fillTime": "105"},
        {"fillSz": "3", "fillTime": "119"},
        {"fillSz": "1", "fillTime": "125"},
        {"fillSz": "2", "fillTime": "132"},
    ]
    assert episode_opening_ms(fills, None) == 105
    record = {"current_contracts": "-5", "opening_fill_ms": "125"}
    assert episode_opening_ms(fills, record) == 125
    for wrong_time in ("105", "119", "132"):
        with pytest.raises(Invalid, match="REVERSAL_OPENING_TIME"):
            episode_opening_ms(fills, dict(record, opening_fill_ms=wrong_time))
    with pytest.raises(Invalid, match="NO_OPENING_FILL"):
        episode_opening_ms(fills[:2], record)
    marks = [dict(cycle=str(t), episode="next", event_ms=t) for t in (124, 125, 126)]
    for mark, expected in zip(
        marks, [{"MARK_BEFORE_EPISODE_OPENING"}, {"MARK_OPENING_TIME_TIED"}, set()]
    ):
        gaps = set()
        saved = mark.copy()
        (row,) = relate_marks_to_openings([mark], {"initial": 105, "next": 125}, gaps)
        assert gaps == expected and mark == saved
        assert row["episode_opening_ms"] == 125
        assert row["since_opening_ms"] == mark["event_ms"] - 125
    gaps = set()
    relate_marks_to_openings([dict(episode="foreign", event_ms=128)], {"next": 125}, gaps)
    assert gaps == {"MARK_EPISODE_OPENING_UNKNOWN"}


def test_same_second_different_order():
    times = (0, 40, 120, 622)
    a = simulate(zip(times, (100.0, 103.0, 97.0, 100.0), strict=True))
    b = simulate(zip(times, (100.0, 97.0, 103.0, 100.0), strict=True))
    assert [t for t, sw, _ in a if sw] == [120, 622] and a[-1][2] == "bull"
    assert [t for t, sw, _ in b if sw] == [40, 120, 622] and b[-1][2] == "bear"


def test_dense_synthetic_millisecond_replay():
    # Controlled event count, no assumption about the OKX publication rate.
    events = simulate((ms, (100.0, 103.0, 97.0, 100.0)[ms % 4]) for ms in range(1000))
    assert [x[0] for x in events] == list(range(1000))
    assert sum(x[1] for x in events) == 500
    assert events[-1][2] == "bull"
    assert simulate([(40, 103.0), (40, 97.0), (622, 100.0)]) == [
        (40, False, "bull"),
        (40, True, "bear"),
        (622, True, "bull"),
    ]


@pytest.mark.parametrize(
    "interrupt", ["single_signal", "continuous", "partial_after_timeout", "plan_bound", "queued"]
)
def test_terminal_session(runtime_case, interrupt, monkeypatch):
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, interrupt, monkeypatch
    )
    root = runtime_case[0].root
    before = hashes(root)
    data = collect(root, REV)
    stats = summarize(data)
    assert stats["status"] == "VERIFIED", data["gaps"]
    timing = data["execution"]["mark_timing"]
    assert [m["cycle"] for m in timing] == [m["cycle"] for m in data["market"]["marks"]]
    assert all(m["since_opening_ms"] > 0 for m in timing)
    assert stats["switches"] == stats["assessed_reversals"] == stats["confirmed_reversals"] == 2
    assert stats["exact_decision_time"] == "LOCAL_MONOTONIC"
    assert stats["timed_decisions"] == stats["received_reviews"]
    assert stats["timed_orders"] == stats["timed_reversals"] == 2
    reactions = data["execution"]["switch_reactions"]
    for mark in data["market"]["marks"]:
        timing = mark["timing"]
        assert timing["core_to_l10_ms"] <= mark["core_to_review_ms"]
        if not mark["recorded"]["switched"]:
            assert timing["n1_ready"] is timing["envelope"] is timing["l10_to_n1_ms"] is None
            continue
        (reaction,) = [r for r in reactions if r["sequence"] == mark["sequence"]]
        assert reaction["l10"] == mark["decision_time"]
        assert reaction["envelope"] == mark["assessed"]["envelope"] == mark["envelope"]
        assert reaction["l10_to_n1_ms"] >= 0
        assert reaction["confirmed"] and reaction["all_stages_observed"]
        assert (reaction["mark"] < reaction["boundary_price"]) == (
            reaction["from_regime"] == "bull"
        )
        if reaction["continuous_clock"]:
            assert reaction["receipt_to_booking_ms"] == pytest.approx(
                sum(
                    reaction[k]
                    for k in (
                        "receipt_to_l10_ms",
                        "l10_to_n1_ms",
                        "n1_to_http_ms",
                        "http_to_booking_ms",
                    )
                )
            )
        else:
            assert reaction["receipt_to_booking_ms"] is None
    if interrupt == "single_signal":
        from src.ops.slot3_testnet_diagnostics_v1.sources import utc

        assert data["entry_policy"] == "SINGLE_SIGNAL_TESTNET"
        assert data["first_booking_source"]
        assert utc(data["deadline_utc"]) - utc(data["measurement_started_at_utc"]) == 7200
        assert utc(data["started_at_utc"]) < utc(data["measurement_started_at_utc"])
        assert hashes(root) == before
    elif interrupt == "continuous":
        assert stats["continuous_clock_reversals"] == 2
    elif interrupt == "queued":
        assert reactions[0]["receipt_to_l10_ms"] is None
    elif interrupt == "plan_bound":
        assert reactions[0]["n1_to_http_ms"] is reactions[0]["l10_to_http_ms"] is None
    else:
        assert reactions[0]["http_to_booking_ms"] is None
    for regime, sample in stats["scope_observations"].items():
        assert sample["switches"] == 1 and sample["peak"]["ratio"] >= 1
        trigger = next(
            m for m in data["market"]["marks"] if m["sequence"] == sample["peak"]["sequence"]
        )
        assert trigger["recorded"]["regime_before"] == regime and trigger["recorded"]["switched"]
    assert data["market"]["opening"]["history_digest"]
    assert data["market"]["l5_observation_epoch"] == 2
    assert all(
        m["recorded"]["l5_basis"] == data["market"]["l5_basis"] for m in data["market"]["marks"]
    )
    assert all(m["policy_records"] and m["core_to_review_ms"] >= 0 for m in data["market"]["marks"])
    assert stats["close_confirmed"] and stats["holds"] >= 1
    assert data["authority"] == "NONE" and data["learning_export"] is False
    assert all(m["replay"] == "MATCH" and m["ddo_records"] for m in data["market"]["marks"])
    orders = data["execution"]["orders"]
    assert [o["kind"] for o in orders] == ["entry", "reversal", "reversal", "close"]
    assert all(o["exchange_fill_span_ms"] == 100 and len(o["fills"]) == 2 for o in orders[1:3])
    assert data["execution"]["net_usdc"] == "0.46"
    assert data["execution"]["fees_usdc"] == "-0.11"
    assert data["execution"]["funding_usdc"] == "-0.03"
    if interrupt == "partial_after_timeout":
        assert orders[1]["transport"] == "UNKNOWN" and orders[1]["confirmed"]
        assert not orders[1]["same_process"] and orders[1]["socket_to_booking_readback_ns"] is None
    if interrupt == "continuous":
        assert stats["exchange_intervals_ms"][0] == 40
        assert data == collect(root, REV)
        with pytest.raises(Invalid, match="REVISION_OR_SESSION"):
            collect(root, "b" * 40)
        check_opening_replay(root, monkeypatch)
        negatives(root, data)
    assert hashes(root) == before


def check_opening_replay(root, monkeypatch):
    from types import SimpleNamespace
    from src.ops import btc_demo_entry_c1_source_v1 as c1

    path = root / "original-entry-g17-c1.json"
    original = path.read_bytes()
    packet = json.loads(original)
    rid = packet["reservation_id"]
    links = {rid: {"plan_origin": {"core_cursor_source": packet["core_cursor_source"]}}}

    def view():
        return SimpleNamespace(
            root=root,
            owner=SimpleNamespace(execution_links_v1=lambda: links),
            _event_clock=True,
            _opening_g17_replay=None,
        )

    calls = []
    replay_history = c1._replay_opening_history_v1

    def track(history, count):
        calls.append(history.history_digest)
        return replay_history(history, count)

    with monkeypatch.context() as patch:
        patch.setattr(c1, "_replay_opening_history_v1", track)
        reader = view()
        p1 = c1.read_original_entry_g17_for_c1_v1(reader, rid)
        expected = p1.output_port_v1()
        p1._last_estimate = None
        p2 = c1.read_original_entry_g17_for_c1_v1(reader, rid)
        assert p2 is not p1 and p2.history is not p1.history and p2.output_port_v1() == expected
        assert len(calls) == 1
        assert c1.read_original_entry_g17_for_c1_v1(view(), rid).output_port_v1() == expected
        assert len(calls) == 2
        try:
            packet["g17_history"]["history_digest"] = "0" * 64
            path.write_text(json.dumps(packet))
            with pytest.raises(ValueError, match="ORIGINAL_SOURCE_UNPROVEN"):
                c1.read_original_entry_g17_for_c1_v1(reader, rid)
            path.write_bytes(original)
            links[rid]["plan_origin"]["core_cursor_source"] = {}
            with pytest.raises(ValueError, match="ORIGINAL_SOURCE_UNPROVEN"):
                c1.read_original_entry_g17_for_c1_v1(reader, rid)
        finally:
            path.write_bytes(original)


def negatives(root, data):
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
        SNAPSHOT_FILENAME,
    )

    snapshot = root / "testnet-state/LANE_3/cursor/LANE_3" / SNAPSHOT_FILENAME
    saved = snapshot.read_bytes()
    try:
        changed = json.loads(saved)
        changed["snapshot"]["nullline"]["provenance_mark_epoch"] += 1
        snapshot.write_text(json.dumps(changed))
        with pytest.raises(Invalid, match="L5_SNAPSHOT_INVALID"):
            collect(root, REV)
        snapshot.unlink()
        partial = collect(root, REV)
        assert "L5_SNAPSHOT_MISSING" in partial["gaps"]
        assert all(m["replay"] == "OPEN" for m in partial["market"]["marks"])
    finally:
        snapshot.write_bytes(saved)
    obs = root / "slot3-observations"
    profile = root / "btc-lane3-testnet.json"
    for field, value in (
        ("lane", "LANE_1"),
        ("lane", "LANE_4"),
        ("environment", "PAPER_EXCHANGE"),
        ("environment", "LIVE"),
    ):
        old = profile.read_bytes()
        try:
            profile.write_text(json.dumps(dict(json.loads(old), **{field: value})))
            with pytest.raises(Invalid, match="PROFILE_SCOPE"):
                collect(root, REV)
        finally:
            profile.write_bytes(old)
    path = next(
        p
        for p in (obs / "events").glob("*.json")
        if json.loads(p.read_bytes())["stage"] == "reversal_plan_bound"
    )
    old = path.read_bytes()
    try:
        row = json.loads(old)
        row["signal"]["generation"] += 1
        path.write_text(json.dumps(row))
        with pytest.raises(Invalid, match="REVERSAL_CAUSE"):
            collect(root, REV)
    finally:
        path.write_bytes(old)
    path = next(
        p
        for p in (root / "testnet-state/LANE_3/cursor").rglob(
            "governed_cycle_orchestrator_ledger_v1.json"
        )
        if json.loads(p.read_bytes()).get("direct_reversal")
    )
    old = path.read_bytes()
    try:
        row = json.loads(old)
        row["direct_reversal_order"]["venue_quantity_admission"]["allowed"] = False
        path.write_text(json.dumps(row))
        with pytest.raises(Invalid, match="N1_ENVELOPE"):
            collect(root, REV)
    finally:
        path.write_bytes(old)
    path = next(
        p
        for p in (obs / "events").glob("*.json")
        if json.loads(p.read_bytes())["stage"] == "l10_seal_read"
    )
    old = path.read_bytes()
    try:
        path.write_text(json.dumps(dict(json.loads(old), seal="0" * 32)))
        with pytest.raises(Invalid, match="POLICY_SEAL"):
            collect(root, REV)
    finally:
        path.write_bytes(old)
    path = next(
        p
        for p in (obs / "events").glob("*.json")
        if (row := json.loads(p.read_bytes()))["stage"] == "mark_review"
        and row["source_family"] == "demo_ws_mark"
        and row["scope"]["switched"]
    )
    old = path.read_bytes()
    try:
        for field, failure in (
            ("l5_basis", "SCOPE_INITIAL_PRICE_CHANGED"),
            ("running_reference", "SCOPE_REPLAY_MISMATCH"),
        ):
            row = json.loads(old)
            row["scope"][field] += 0.01
            path.write_text(json.dumps(row))
            with pytest.raises(Invalid, match=failure):
                collect(root, REV)
        for sample, index, value, reason in (
            ("l10", 0, 1, "REACTION_TIME_ORDER"),
            ("l10", 1, 0, "L10_SAMPLE_PARENT"),
            ("l10", 2, False, "L10_SAMPLE_PARENT"),
            ("net_order", 0, 1, "REACTION_TIME_ORDER"),
            ("net_order", 1, "a" * 64, "NET_ORDER_TIME_PARENT"),
        ):
            row = json.loads(old)
            row["timing"][sample][0][index] = value
            path.write_text(json.dumps(row))
            with pytest.raises(Invalid, match=reason):
                collect(root, REV)
        for key, code in (("l10", "MISSING_L10_TIME"), ("net_order", "MISSING_NET_ORDER_TIME")):
            row = json.loads(old)
            row["timing"][key].clear()
            path.write_text(json.dumps(row))
            missing = collect(root, REV)
            assert code in missing["gaps"] and summarize(missing)["timed_reversals"] == 1
        row = json.loads(old)
        row["timing"]["l10"] *= 2
        path.write_text(json.dumps(row))
        with pytest.raises(Invalid, match="AMBIGUOUS_TIMING"):
            collect(root, REV)
        row = json.loads(old)
        row["process_clock"] = "0" * 32
        path.write_text(json.dumps(row))
        with pytest.raises(Invalid, match="DECISION_PROCESS_MISMATCH"):
            collect(root, REV)
    finally:
        path.write_bytes(old)
    path = obs / "bookings" / (data["execution"]["orders"][1]["envelope"] + ".json")
    old = path.read_bytes()
    try:
        path.unlink()
        partial = collect(root, REV)
        assert summarize(partial)["status"] == "OPEN"
        assert partial["execution"]["net_usdc"] is None
        assert "MISSING_BOOKING_OR_FILL" in partial["gaps"]
        first_call = partial["execution"]["switch_reactions"][0]
        assert first_call["last_observed_stage"] == "HTTP_CALL"
        assert first_call["n1_to_http_ms"] is not None and not first_call["confirmed"]
        assert first_call["http_to_booking_ms"] is first_call["booking_readback"] is None
        assert partial["market"] == data["market"]
        inbox = root.parent / "inbox"
        reports = root.parent / "reports"
        archive.stage(root, inbox, REV)
        assert archive.reconcile(inbox, reports, REV) == dict(sessions=1, open=1, blocked=0)
        first = next(reports.glob("*/*.json"))
        before = first.read_bytes()
    finally:
        path.write_bytes(old)
    assert collect(root, REV) == data
    archive.stage(root, inbox, REV)
    archive.stage(root, inbox, REV)
    assert archive.reconcile(inbox, reports, REV) == dict(sessions=1, open=0, blocked=0)
    (follow,) = set(reports.glob("*/*.json")) - {first}
    assert archive.read(follow)["previous"] == archive.digest(archive.read(first))
    assert first.read_bytes() == before
    notice = next((obs / "stream/events").glob("*.json"))
    old = notice.read_bytes()
    try:
        notice.write_text(json.dumps(dict(json.loads(old), status="STREAM_SUSPENDED")))
        assert "STREAM_GAP" in collect(root, REV)["gaps"]
        with pytest.raises(Invalid, match="DECISION_OR_SESSION_CHANGED"):
            archive.stage(root, inbox, REV)
    finally:
        notice.write_bytes(old)


def test_missed_duplicate_and_interrupted_readback(tmp_path, monkeypatch):
    # Synthetic sessions exercise only the scheduler handoff. The full host is tested above.
    home = tmp_path.resolve()
    inbox = home / "inbox"
    reports = home / "reports"

    def substitute(root, revision):
        return dict(
            branch=archive.BRANCH,
            version=archive.VERSION,
            revision=revision,
            identity=dict(
                lane="LANE_3",
                environment="TESTNET",
                session=root.name,
                registration_digest="b" * 64,
            ),
            duration_seconds=7200,
            authority="NONE",
            learning_export=False,
            source_digest=archive.digest(root.name),
            market=dict(
                marks=[],
                holds=0,
                switches=0,
                tied_events=0,
                unreviewed=0,
                rejected_marks=0,
                notices={},
            ),
            execution=dict(orders=[]),
            gaps=[],
        )

    monkeypatch.setattr(archive, "collect", substitute)
    for name in ("past", "present", "past"):
        archive.stage(home / name, inbox, REV)
    assert len(list(inbox.glob("*/*.json"))) == 2
    original_read = archive.read

    def interrupt(path):
        if reports in path.parents:
            raise RuntimeError("INTERRUPTED")
        return original_read(path)

    with monkeypatch.context() as during:
        during.setattr(archive, "read", interrupt)
        with pytest.raises(RuntimeError, match="INTERRUPTED"):
            archive.reconcile(inbox, reports, REV)
    assert len(list(reports.glob("*/*.json"))) == 1
    assert archive.reconcile(inbox, reports, REV) == dict(sessions=2, open=0, blocked=0)
    original = hashes(reports)
    assert len(original) == 2
    assert archive.reconcile(inbox, reports, REV)["sessions"] == 2
    assert hashes(reports) == original
    assert archive.reconcile(inbox, reports, "f" * 40)["blocked"] == 2
    out = next(reports.glob("*/*.json"))
    out.chmod(0o600)
    out.write_bytes(b"{}")
    assert archive.reconcile(inbox, reports, REV) == dict(sessions=1, open=0, blocked=1)
    assert out.read_bytes() == b"{}"
    bad = substitute(home / "third", REV)
    for field, value in (("lane", "LANE_2"), ("lane", "LANE_5"), ("environment", "LIVE")):
        with pytest.raises(Invalid, match="FOREIGN_SNAPSHOT"):
            archive.validate(dict(bad, identity=dict(bad["identity"], **{field: value})), REV)
    with pytest.raises(Invalid, match="FOREIGN_SNAPSHOT"):
        archive.validate(dict(bad, duration_seconds=3600), REV)
    with pytest.raises(Invalid, match="OVERLAP"):
        archive.stage(home, home / "inbox", REV)


def _run_without_entry(runtime_case):
    fixture, start, venue = runtime_case
    config = dict(fixture.config, schema="btc_demo_bounded_host_preparation.v2")
    runtime = host.runtime_module.BtcDemoRuntimeV1(
        config=config,
        signing_handle=fixture.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=fixture.integrity,
        opener_factory=lambda: venue,
    )

    def advance(_):
        venue.clock = venue.start + 7200

    try:
        result = host.run_btc_demo_bounded_host_v1(
            runtime=runtime,
            operator_start=replace(start, prepared_config_digest=host.digest(config)),
            clock=lambda: venue.clock,
            sleep=advance,
        )
        assert result["status"] == "CONFIRMED_NO_ENTRY" and venue.post_count == 0
    finally:
        runtime.close()
    return Path(config["testnet_root"])


def test_no_entry_is_not_a_hold_or_zero_gain(runtime_case):
    data = collect(_run_without_entry(runtime_case), REV)
    assert summarize(data)["holds"] == 0 and data["execution"]["orders"] == []
    assert data["execution"]["net_usdc"] is None


@pytest.mark.parametrize("flips,width", [(4, 8), (8, 16)], ids=["bursts", "sustained"])
def test_dense_demo_feed_through_occupied_host(runtime_case, flips, width):
    """Drive the original host, with its own session writer, in both directions."""
    from src.learning.deterministic_decision_outcome_v0.ledger_v0 import (
        AppendOnlyDdoLedgerV0,
    )

    fixture, start, venue = runtime_case
    config = dict(fixture.config, schema="btc_demo_bounded_host_preparation.v2")
    batches = []

    class Bursts(host.Slot3DemoMarkStreamV1):
        def start_v1(self):
            host.acknowledge(self)

        def next_v1(self, timeout):
            if venue.net_count >= flips:
                venue.clock = venue.start + 7200
                return None
            if not self.pending:
                assert len(batches) == venue.net_count
                episode = host.restore_layered_core_episode_v1(
                    runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
                )
                ref = Decimal(str(episode.running_reference.reference_price_r_t))
                distance = Decimal(str(episode.scope.d_t))
                side = 1 if Decimal(venue.position["pos"]) > 0 else -1
                base = int(venue.clock * 1000) + 10
                count = width
                batches.append((base, count))
                for offset in range(count):
                    venue.clock = (base + offset) / 1000
                    venue.mark = (
                        ref if offset < count - 1 else ref - side * distance * Decimal("1.5")
                    )
                    host.frames(self, venue, venue.mark)
                    if offset == 0:
                        host.frames(self, venue, venue.mark)
            return super().next_v1(0)

    runtime = host.runtime_module.BtcDemoRuntimeV1(
        config=config,
        signing_handle=fixture.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=fixture.integrity,
        opener_factory=lambda: venue,
        occupied_stream_factory=Bursts,
    )

    def advance(seconds):
        venue.clock += seconds
        if venue.position is None and not venue.net_count:
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        if venue.net_count >= flips:
            venue.clock = max(venue.start + 7200, venue.clock)
        if 45 < venue.clock - venue.start < 7200:
            pytest.fail((runtime.root / "bounded-host-progress.json").read_text())

    path = fixture.root / "testnet-state/LANE_3/cursor/LANE_3/ddo_learning_capture_v1.jsonl"
    try:
        assert runtime._occupied_ddo_writer is None
        result = host.run_btc_demo_bounded_host_v1(
            runtime=runtime,
            operator_start=replace(start, prepared_config_digest=host.digest(config)),
            clock=lambda: venue.clock,
            sleep=advance,
        )
        assert result["status"] == "CONFIRMED_CLOSED" and venue.post_count == flips + 2
        writer = runtime._occupied_ddo_writer
        assert writer.ledger_path == path and writer.last_error is None and writer.persisted_ids
        assert len(AppendOnlyDdoLedgerV0(path).read_all()) >= flips * width
    finally:
        runtime.close()
    assert runtime._occupied_ddo_writer is None
    assert runtime._opening_g17_replay is None
    data = collect(fixture.root, REV)
    stats = summarize(data)
    assert stats["status"] == "VERIFIED", data["gaps"]
    assert data["host_interruptions"] == []
    holds = flips * (width - 1)
    assert stats["received_reviews"] == holds + flips and stats["holds"] == holds
    assert stats["switches"] == stats["confirmed_reversals"] == flips
    assert stats["duplicate_notices"] == flips
    assert stats["unreviewed"] == 0 and stats["rejected_marks"] == 0
    assert [m["event_ms"] for m in data["market"]["marks"]] == [
        b + i for b, n in batches for i in range(n)
    ]
    assert stats["exchange_intervals_ms"].count(1) == holds
    assert all(m["replay"] == "MATCH" and m["policy_records"] for m in data["market"]["marks"])


def test_refresh_closure_rejects_advanced_journal(runtime_case, monkeypatch):
    """Replay a second read from the same prepared worker after the journal advances."""
    from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import PortfolioBudgetHostV1

    original = PortfolioBudgetHostV1.prepare_occupied_mark_account_read_v1
    observations = []
    venue = runtime_case[2]

    def instrument(host_owner, *args, **kwargs):
        rid, read = original(host_owner, *args, **kwargs)
        before = host_owner.owner.read_current_net_reversal_obligation_v1(rid)
        if not before or observations:
            return rid, read

        def observed_read():
            admit = read()

            def accept():
                result = admit()
                after = host_owner.owner.read_current_net_reversal_obligation_v1(rid)
                if after != before and not observations:
                    assert after[0] == before[0] and after[1][0] > before[1][0]
                    count = venue.post_count
                    with pytest.raises(
                        ValueError, match="HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED"
                    ):
                        read()()
                    assert venue.post_count == count
                    observations.append((before[1][0], after[1][0]))
                return result

            return accept

        return rid, observed_read

    monkeypatch.setattr(PortfolioBudgetHostV1, "prepare_occupied_mark_account_read_v1", instrument)
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, "continuous", monkeypatch
    )
    assert len(observations) == 1


def test_status_only_and_failed_delivery(tmp_path, monkeypatch, capsys):
    from scripts.ops import diagnose_slot3_testnet_v1 as cli

    state = tmp_path.resolve()
    monkeypatch.setattr(cli, "STATE", state)
    monkeypatch.setattr(cli, "ROOT", state / "diagnostics")
    inputs = state / "slot3-einzelbetrieb"
    inputs.mkdir()
    for name in ("slot3-demo-a", "slot3-demo-b", "unrelated"):
        source = inputs / name
        source.mkdir()
        (source / "bounded-host-progress.json").write_text(
            json.dumps(
                dict(
                    schema="btc_demo_bounded_host_progress.v1",
                    status="ACTIVE",
                    session_id="private-session",
                )
            )
        )
    assert cli.main(["stage", "--approved-sha", REV]) == 0
    assert json.loads(capsys.readouterr().out) == dict(staged=0, waiting=2, excluded=0, blocked=0)
    assert cli.main(["readback", "--approved-sha", REV]) == 0
    assert json.loads(capsys.readouterr().out) == dict(sessions=0, open=0, blocked=0)
    assert cli.main(["stage", "--approved-sha", "../private-session"]) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "BLOCKED"}
    redirection = state / "link"
    redirection.symlink_to(inputs)
    with pytest.raises(Invalid, match="SOURCE_SCOPE"):
        archive.scan(redirection, cli.ROOT / "inbox" / REV, REV)


def test_exact_threshold_and_host_stops():
    from src.ops.slot3_testnet_diagnostics_v1.report import interruptions

    for regime, ref, expected in (("bull", 102.0, "bear"), ("bear", 98.0, "bull")):
        row = replay("synthetic", regime, ref, 100.0, 0.02, 100.0, basis_epoch=1)
        assert row["counter_move"] == row["distance"] == 2
        assert row["regime"] == expected and row["switched"] and row["running_reference"] == 100.0
    when = "2026-12-15T00:00:00+00:00"
    rows = [
        dict(observed_at_utc=when, detail=msg)
        for msg in (
            "ValueError:HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED",
            "ValueError:ACQUISITION_STALE",
            "error:private-body",
            None,
        )
    ]
    reasons = interruptions(rows)
    assert [r["reason"] for r in reasons] == [
        "HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED",
        "ACQUISITION_STALE",
        "OTHER",
    ]
    assert "private" not in str(reasons)


def test_refresh_drops_stale_proof_before_next_mark(runtime_case, monkeypatch):
    """Offer the first, now stale worker result again after the first net booking."""
    from concurrent.futures import Future
    from src.ops.btc_demo_net_reversal_pretrade_v1 import Slot3OccupiedReadsV1

    venue = runtime_case[2]
    base = Slot3OccupiedReadsV1.before_poll
    observed = []

    def advance(worker):
        result = base(worker)
        if venue.net_count == 1 and not observed:
            rid = worker.account[1].proof.reservation_id
            booked = worker.host.owner.read_current_net_reversal_obligation_v1(rid)
            assert booked
            # A second admissible read advances only the journal. Keep the older
            # answer in the handoff so the original version guard must reject it.
            pending = worker._read_account_v1()
            worker._accept_account(worker._read_account_v1())
            # A later worker tick must bind to the new revision even when
            # the previous execution and the booking row are unchanged.
            worker._accept_account(worker._read_account_v1())
            after = worker.host.owner.read_current_net_reversal_obligation_v1(rid)
            assert after[0] == booked[0] and after[1][0] > booked[1][0]
            old = worker.account

            def reject_stale():
                with pytest.raises(
                    ValueError, match="HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED"
                ) as err:
                    pending()
                observed.append((old, worker.pretrade, venue.post_count))
                raise err.value

            future = Future()
            future.set_result(reject_stale)
            worker.account_reads.put_nowait(future)
            return base(worker)
        return result

    monkeypatch.setattr(Slot3OccupiedReadsV1, "before_poll", advance)
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, "continuous", monkeypatch
    )
    assert len(observed) == 1 and observed[0][2] == 2
    root = runtime_case[0].root
    data = collect(root, REV)
    assert data["host_interruptions"] == []
    assert summarize(data)["account_reacquisitions"] == 1
    assert summarize(data)["confirmed_reversals"] == 2
    assert len({o["envelope"] for o in data["execution"]["orders"]}) == venue.post_count == 4
    assert data["execution"]["net_usdc"] == "0.46"


def test_refresh_requires_original_booking_and_execution():
    from types import SimpleNamespace
    from src.ops.btc_demo_net_reversal_pretrade_v1 import Slot3OccupiedReadsV1

    execution = {"r": {"link": 1}}
    obligation = [{"booking": 1}, (2, "new")]
    owner = SimpleNamespace(read_current_net_reversal_obligation_v1=lambda rid: tuple(obligation))
    h = SimpleNamespace(
        owner=owner,
        closed=False,
        bindings={"LANE_3": "a"},
        session_id="s",
        execution_environment="TESTNET",
        expected_account_identity="a",
        _submitted_executions_v1=lambda **kw: execution,
    )
    worker = object.__new__(Slot3OccupiedReadsV1)
    worker._owner, worker._session, worker.host, worker._account_identity = owner, "s", h, "a"
    worker.bound, worker._rid, worker._submitted = "a", "r", dict(execution)
    worker._booking = ({"booking": 1}, (1, "old"))
    worker.require_advanced_journal_v1(h)
    for field, value in [
        ("execution_environment", "LIVE"),
        ("session_id", "next"),
        ("closed", True),
        ("bindings", {"LANE_4": "a"}),
        ("expected_account_identity", "b"),
        ("owner", object()),
    ]:
        old = getattr(h, field)
        setattr(h, field, value)
        with pytest.raises(ValueError, match="EPISODE_CHANGED"):
            worker.require_advanced_journal_v1(h)
        setattr(h, field, old)
    for ref in [(0, "new"), (1, "old"), (1, "other"), (2, "old")]:
        obligation[1] = ref
        with pytest.raises(ValueError, match="REVISION_CHANGED"):
            worker.require_advanced_journal_v1(h)
    obligation[:] = [{"booking": 2}, (3, "next")]
    with pytest.raises(ValueError, match="BOOKING_CHANGED"):
        worker.require_advanced_journal_v1(h)
    execution.clear()
    with pytest.raises(ValueError, match="EPISODE_CHANGED"):
        worker.require_advanced_journal_v1(h)


def test_scoped_ddo_writer_invalidates_on_change(tmp_path):
    from types import SimpleNamespace
    from src.learning.deterministic_decision_outcome_v0.ledger_v0 import DdoLedgerCorruptionError
    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
        build_productive_ddo_capture_binding_v1 as capture,
    )

    scope = host.runtime_module.BtcDemoRuntimeV1._occupied_capture_scope_v1
    runtime = SimpleNamespace(
        root=tmp_path,
        cursor=tmp_path / "testnet-state/LANE_3/cursor/LANE_3",
        _event_clock=True,
        _occupied_ddo_writer=None,
    )
    runtime.cursor.mkdir(parents=True)
    path = runtime.cursor / "ddo_learning_capture_v1.jsonl"
    path.touch()
    with scope(runtime):
        writer = capture(ledger_path=path)
        assert writer is runtime._occupied_ddo_writer and writer.reuse_validated_append_index
        writer.persisted_ids.append("previous")
        assert capture(ledger_path=tmp_path / "other") is not writer
        assert capture(ledger_path=path) is writer and not writer.persisted_ids
        ledger = writer.ledger()
        from tests.learning.test_deterministic_decision_outcome_event_contract_v0 import _decision

        ledger.append(_decision())
        assert ledger._append_index is not None
        path.write_bytes(path.read_bytes()[:-1])
        with pytest.raises(DdoLedgerCorruptionError, match="LEDGER_MISSING_TRAILING_NEWLINE"):
            ledger.append(_decision())
        assert ledger._append_index is None
    assert capture(ledger_path=path) is not writer
    runtime.cursor = tmp_path / "LANE_4"
    with pytest.raises(ValueError, match="CAPTURE_CURSOR_MISMATCH"):
        scope(runtime)
    runtime._event_clock = False
    with scope(runtime):
        assert capture(ledger_path=path) is not writer


@pytest.mark.parametrize("kind", ["twice", "pretrade", "stale"])
def test_refresh_never_loops_or_retries_unrelated_failure(monkeypatch, kind):
    from types import SimpleNamespace
    from src.ops import btc_demo_net_reversal_pretrade_v1 as pre
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_double_play_reversal_v1 as reversal,
    )

    attempts = []
    closed = []

    class Reader:
        rejected_revision = None

        def __init__(self, *args):
            attempts.append(self)

        def before_poll(self):
            code = (
                "HOST_BUDGET_PRIVATE_SNAPSHOT_STALE"
                if kind == "stale"
                else "HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED"
            )
            exc = ValueError(code)
            if kind == "twice":
                self.rejected_revision = exc
            raise exc

        def require_advanced_journal_v1(self, h):
            pass

        def close(self):
            closed.append(self)

    monkeypatch.setattr(pre, "Slot3OccupiedReadsV1", Reader)
    monkeypatch.setattr(reversal, "recover_submitted_net_reversal_v1", lambda **kw: None)
    demo = host.runtime_module.BtcDemoRuntimeV1
    r = SimpleNamespace(
        _ensure_portfolio_v1=lambda: object(),
        _pair_v1=lambda: (),
        proof_root=None,
        _advance_reads=None,
        _retired_reads=None,
        owner=SimpleNamespace(require_bounded_demo_risk_window_v1=lambda: None),
    )
    r._stop_advance_reads_v1 = lambda: demo._stop_advance_reads_v1(r)
    with pytest.raises(ValueError, match="HOST_"):
        demo._recovery_v1(r, advance=True)
    assert r._advance_reads is None and attempts == closed
    assert len(attempts) == (2 if kind == "twice" else 1)


def _local_parent():
    commits = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-list", "--first-parent", "-2", REV],
        cwd=Path(__file__).resolve().parents[2],
        text=True,
    ).splitlines()
    return commits[1] if len(commits) == 2 else None


def test_local_history_requires_a_strict_predecessor():
    assert not archive._is_predecessor(REV, REV)
    assert not archive._is_predecessor("0" * 40, REV)
    with pytest.raises(Invalid, match="INVALID_DIGEST"):
        archive._is_predecessor(REV[:9], REV)
    parent = _local_parent()
    if parent:
        assert archive._is_predecessor(parent, REV)
        assert not archive._is_predecessor(REV, parent)


def test_mixed_revision_delivery(runtime_case, monkeypatch, tmp_path):
    from copy import deepcopy
    from types import SimpleNamespace
    from src.ops.slot3_testnet_diagnostics_v1 import schedule

    fixture, start, venue = runtime_case
    sources = tmp_path.resolve()
    delivery = sources / "delivery" / REV
    reports = sources / "reports" / REV
    parent = _local_parent()
    prior = parent or "a" * 40
    # Keep both real source trees under the same testnet root, even in shallow CI.
    # The current SHA prefix on the old directory is intentionally misleading.
    old = sources / ("slot3-demo-" + REV[:9] + "-old")
    current = sources / ("slot3-demo-" + prior[:9] + "-current")

    def config(path, revision):
        cfg = deepcopy(fixture.config)
        cfg.update(
            testnet_root=str(path),
            session_id=path.name,
            repository_sha=revision,
            processing_poll_seconds=0.5,
        )
        pin = cfg["fixed_pin"]
        pin["receipt"].update(session=path.name, revision=revision)
        pin["receipt_digest"] = host.digest(pin["receipt"])
        return cfg

    historical = SimpleNamespace(
        config=config(old, prior),
        handle=fixture.handle,
        integrity=type(fixture.integrity)(origin_main=prior, head=prior, drift=""),
    )
    initial_time = venue.clock
    _run_without_entry((historical, replace(start, session_id=old.name), venue))
    assert collect(old, prior)["terminal"] == "CONFIRMED_NO_ENTRY"
    venue.clock = initial_time
    fixture.config.update(config(current, REV))
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        (fixture, replace(start, session_id=current.name), venue), "continuous", monkeypatch
    )
    before = hashes(old), hashes(current)
    with pytest.raises(Invalid, match="REVISION_OR_SESSION"):
        archive.stage(old, delivery / "inbox", REV)
    assert not delivery.exists()
    if not parent:
        monkeypatch.setattr(archive, "_is_predecessor", lambda a, b: (a, b) == (prior, REV))

    def read_batch():
        dirs = (delivery, delivery / "inbox", *(delivery / "inbox").iterdir())
        for folder in dirs:
            folder.chmod(0o500)
        try:
            return schedule.read_batch(delivery, reports, REV)
        finally:
            for folder in dirs:
                folder.chmod(0o700)

    ok = dict(staged=1, excluded=1, waiting=0, blocked=0)
    for _ in range(2):
        assert schedule.publish_batch(sources, delivery, REV) == ok
        assert read_batch() == dict(sessions=1, open=0, excluded=1, waiting=0, blocked=0)
    (packet,) = (delivery / "inbox").glob("*/*.json")
    (report,) = reports.glob("*/*.json")
    snap = archive.read(packet)
    assert snap == archive.read(report)["snapshot"] == collect(current, REV)
    assert snap["identity"]["session"] == current.name and not snap["learning_export"]
    assert old.name.encode() not in packet.read_bytes()
    preserved = hashes(reports)

    # Tampering must propagate all the way to the isolated reader.
    blocked = dict(staged=1, excluded=0, waiting=0, blocked=1)
    for file, field in (
        ("bounded-host-progress.json", "session_id"),
        ("bounded-host-progress.json", "registration_digest"),
        ("bounded-host-progress.json", "operator_start_digest"),
        ("bounded-host-progress.json", "status"),
        ("btc-lane3-testnet.json", "instrument"),
        ("btc-lane3-testnet.json", "selection_digest"),
        ("btc-lane3-testnet.json", "lane"),
        ("btc-lane3-testnet.json", "environment"),
        ("no-entry-confirmation.json", "registration_digest"),
    ):
        path = old / file
        raw = path.read_bytes()
        try:
            value = "CLOSE_UNCONFIRMED_HOLD_RETAINED" if field == "status" else "foreign"
            path.write_text(json.dumps({**json.loads(raw), field: value}))
            assert schedule.publish_batch(sources, delivery, REV) == blocked
            assert read_batch() == dict(sessions=1, open=0, excluded=0, waiting=0, blocked=1)
        finally:
            path.write_bytes(raw)
    with monkeypatch.context() as redirected:
        # A conflicting session remains a block even with the legacy combined code.
        def conflict(*_):
            raise Invalid("REVISION_OR_SESSION")

        redirected.setattr(archive, "collect", conflict)
        assert archive.scan(sources, delivery / "inbox", REV)["blocked"] == 2
    monkeypatch.setattr(archive, "_is_predecessor", lambda *_: False)
    assert schedule.publish_batch(sources, delivery, REV) == blocked
    assert hashes(reports) == preserved
    assert before == (hashes(old), hashes(current)) and venue.post_count == 4


def _check_recovery_receipt(root, initial, recovered):
    (event,) = (
        p
        for p in (root / "host-events").glob("*.json")
        if "observation_losses" in json.loads(p.read_bytes())
    )
    original = event.read_bytes()
    row = json.loads(original)
    legacy = dict(
        envelope=recovered["envelope"],
        cycle=recovered["cycle"],
        signal=host.digest(recovered["signal"]),
    )
    bound = dict(
        **legacy,
        registration_digest=recovered["registration_digest"],
        process_clock=recovered["process_clock"],
    )

    def receipt(binding):
        return {"reversal_plan_bound:" + host.digest(binding): 1}

    assert row["observation_losses"] == receipt(bound)
    try:
        for losses in (
            {},
            receipt(legacy),
            receipt(dict(bound, process_clock=initial["process_clock"])),
            receipt(dict(bound, registration_digest="0" * 64)),
            receipt(dict(bound, envelope="0" * 64)),
            receipt(dict(bound, cycle="foreign")),
            receipt(dict(bound, signal="0" * 64)),
        ):
            row["observation_losses"] = losses
            event.write_text(json.dumps(row))
            with pytest.raises(Invalid, match="HTTP_PROCESS_MISMATCH"):
                collect(root, REV)
    finally:
        event.write_bytes(original)

    # One loss cannot cover a second missing observation of the same order.
    (plan,) = (
        p
        for p in (root / "slot3-observations/events").glob("*.json")
        if json.loads(p.read_bytes()) == initial
    )
    saved = plan.read_bytes()
    try:
        plan.unlink()
        with pytest.raises(Invalid, match="REVERSAL_PLAN"):
            collect(root, REV)
        # A foreign clock and a plan relabelled with the exact lost clock both fail.
        for clock in ("0" * 32, recovered["process_clock"]):
            plan.write_text(json.dumps(dict(initial, process_clock=clock)))
            with pytest.raises(Invalid, match="HTTP_PROCESS_MISMATCH"):
                collect(root, REV)
    finally:
        plan.write_bytes(saved)

    # A loss receipt is never a substitute for the reversal or its starting position.
    bookings = root / "slot3-observations/bookings"
    (entry,) = (p for p in bookings.glob("*.json") if json.loads(p.read_bytes())["kind"] == "entry")
    for path in (bookings / (recovered["envelope"] + ".json"), entry):
        saved = path.read_bytes()
        try:
            path.unlink()
            with pytest.raises(Invalid, match="HTTP_PROCESS_MISMATCH"):
                collect(root, REV)
        finally:
            path.write_bytes(saved)


@pytest.mark.parametrize("plan_loss", ["none", "initial", "recovered"])
def test_scheduled_delivery_from_closed_host(
    runtime_case, monkeypatch, tmp_path, capsys, plan_loss
):
    import os
    from types import SimpleNamespace
    from src.ops import slot3_demo_observation_v1 as observation
    from src.ops.slot3_testnet_diagnostics_v1 import schedule
    from scripts.ops import diagnose_slot3_testnet_v1 as cli

    fixture, start, venue = runtime_case
    sources = tmp_path.resolve()
    name = "slot3-demo-" + REV[:9] + "-offline"
    root = sources / name
    fixture.config.update(session_id=name, testnet_root=str(root), processing_poll_seconds=0.5)
    pin = fixture.config["fixed_pin"]
    assert pin["receipt"]["session"] == "offline"
    pin["receipt"]["session"] = name
    pin["receipt_digest"] = host.digest(pin["receipt"])
    seen = []
    write = observation.immutable_json_v1

    def save(path, row):
        if row.get("stage") == "reversal_plan_bound":
            seen.append(row)
            if len(seen) == {"initial": 1, "recovered": 2}[plan_loss]:
                raise OSError("one lost observation")
        return write(path, row)

    restart = plan_loss != "none"
    if restart:
        monkeypatch.setattr(observation, "immutable_json_v1", save)
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        (fixture, replace(start, session_id=name), venue),
        "plan_bound" if restart else "continuous",
        monkeypatch,
    )
    before = hashes(root)
    if restart:
        initial, recovered, following = seen
        assert initial["envelope"] == recovered["envelope"] != following["envelope"]
        assert initial["process_clock"] != recovered["process_clock"] == following["process_clock"]
        if plan_loss == "recovered":
            _check_recovery_receipt(root, initial, recovered)
    # Only the sweep may exclude a validated predecessor. A phase 1A gap
    # does not undo a confirmed close. A missing booking still blocks it.
    with monkeypatch.context() as history:
        history.setattr(archive, "_is_predecessor", lambda old, new: (old, new) == (REV, "b" * 40))
        future = sources / "future"
        assert archive.scan(sources, future, "b" * 40) == dict(
            staged=0, excluded=1, waiting=0, blocked=0
        )
        assert not list(future.iterdir())
        booking = next((root / "slot3-observations/bookings").glob("*.json"))
        raw = booking.read_bytes()
        try:
            booking.unlink()
            assert archive.scan(sources, future, "b" * 40)["blocked"] == 1
        finally:
            booking.write_bytes(raw)
    spool = sources / "diagnostics"
    delivery = spool / "delivery" / REV
    reports = spool / "reports" / REV
    # A local publication missed by the reader is found at the next tick.
    clock = SimpleNamespace(time=lambda: 10000.0)
    monkeypatch.setattr(schedule, "time", clock)
    assert schedule.publish_batch(sources, delivery, REV) == dict(
        staged=1, waiting=0, blocked=0, excluded=0
    )
    assert schedule.publish_batch(sources, delivery, REV)["staged"] == 1
    assert len(list((delivery / "inbox").glob("*/*.json"))) == 1
    assert not list(delivery.rglob("*.sqlite3"))
    assert not any(b"fixture-key" in p.read_bytes() for p in delivery.rglob("*.json"))
    monkeypatch.setattr(cli, "STATE", sources / "isolated")
    monkeypatch.setattr(cli, "ROOT", spool)
    monkeypatch.setattr(schedule, "require_checkout", lambda revision: None)
    cmd = ["scheduled-readback", "--approved-sha", REV]
    assert cli.main(cmd) == 2  # Reject writable delivery.
    assert "BLOCKED" in capsys.readouterr().out
    for folder in (delivery, delivery / "inbox", *(delivery / "inbox").iterdir()):
        folder.chmod(0o500)
    try:
        assert not os.access(delivery, os.W_OK)
        for _ in range(2):
            assert cli.main(cmd) == 0
            assert json.loads(capsys.readouterr().out) == dict(
                sessions=1, open=int(restart), waiting=0, blocked=0, excluded=0
            )
        (report,) = reports.glob("*/*.json")
        result = archive.read(report)
        stats, snapshot = result["summary"], result["snapshot"]
        assert stats["confirmed_reversals"] == stats["switches"] == venue.net_count == 2
        assert stats["close_confirmed"] and not stats["productive_apply"]
        assert not snapshot["learning_export"] and snapshot["authority"] == "NONE"
        if restart:
            missing = plan_loss == "recovered"
            assert stats["status"] == "OPEN"
            assert stats["observation_losses"] == {"reversal_plan_bound": 1}
            assert stats["timed_reversals"] == (1 if missing else 2)
            assert stats["continuous_clock_reversals"] == 1
            assert snapshot["execution"]["net_usdc"] is None
            first, second = snapshot["execution"]["switch_reactions"]
            assert (
                first["confirmed"] and first["booking_readback"] and not first["continuous_clock"]
            )
            assert (
                first["receipt_to_booking_ms"]
                is first["n1_to_http_ms"]
                is first["l10_to_http_ms"]
                is None
            )
            assert (first["http_call"] is None) == missing
            assert (first["http_to_booking_ms"] is None) == missing
            assert ("MISSING_REVERSAL_PLAN_OBSERVATION" in snapshot["gaps"]) == missing
            assert second["confirmed"] and second["receipt_to_booking_ms"] is not None
        else:
            assert stats["status"] == "VERIFIED"
        original = hashes(reports)
        clock.time = lambda: 10000.0 + 3 * schedule.INTERVAL_SECONDS + 1
        assert cli.main(cmd) == 2
        assert "BLOCKED" in capsys.readouterr().out
        assert hashes(reports) == original
    finally:
        for folder in (delivery, delivery / "inbox", *(delivery / "inbox").iterdir()):
            folder.chmod(0o700)
    clock.time = lambda: 10001.0
    projection = next((delivery / "inbox").glob("*/*.json"))
    projection.unlink()
    with pytest.raises(Invalid, match="DELIVERY_INCOMPLETE"):
        schedule.read_batch(delivery, reports, REV)
    projection.parent.rmdir()
    assert archive.reconcile(delivery / "inbox", reports, REV)["blocked"] == 1
    assert hashes(root) == before and venue.post_count == 4


def test_slot3_testnet_chain_is_bound_to_the_test_scope():
    from scripts.ops import check_operating_boundaries_v1 as boundaries

    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / boundaries.MANIFEST).read_bytes())
    scope = manifest["scopes"]["TEST"]
    package = "src/ops/slot3_testnet_diagnostics_v1"
    assert package in scope["directories"]
    expected = {
        "src/ops/slot3_testnet_candidate_v1.py",
        "src/ops/slot3_demo_ranked_binding_v1.py",
        "src/ops/btc_demo_session_control_v1.py",
        "src/ops/btc_demo_bounded_host_v1.py",
        "src/ops/btc_demo_runtime_v1.py",
        "src/ops/btc_demo_entry_c1_source_v1.py",
        "src/ops/slot3_demo_mark_stream_v1.py",
        "src/ops/slot3_demo_observation_v1.py",
        "src/trading/master_v2/naked_mv2_dp_explicit_layered_core_v1/durable_state_v1.py",
        "src/ops/full_core_live_path_composition_root_v1/current_productive_double_play_reversal_v1.py",
        "src/ops/btc_demo_net_reversal_pretrade_v1.py",
        "src/ops/btc_demo_session_close_reconciliation_v1.py",
        "scripts/ops/diagnose_slot3_testnet_v1.py",
        ".github/workflows/scheduled-slot3-testnet-diagnostics.yml",
        "docs/ops/runbooks/SLOT3_TESTNET_MARK_CLOCK_V2.md",
        "docs/ops/runbooks/SLOT3_TESTNET_DIAGNOSTICS_V1.md",
        "tests/ops/test_slot3_demo_mark_stream_v1.py",
        "tests/ops/test_slot3_testnet_source_identity_v1.py",
        "tests/ops/test_slot3_testnet_diagnostics_v1.py",
    }
    expected.update(p.relative_to(root).as_posix() for p in (root / package).rglob("*.py"))
    for path in sorted(expected):
        assert scope["files"][path] == sha256((root / path).read_bytes()).hexdigest(), path


def test_isolated_schedule_and_revision(monkeypatch):
    import plistlib
    import yaml
    from src.ops.slot3_testnet_diagnostics_v1 import schedule

    plan = plistlib.loads(schedule.launch_agent(REV))
    assert plan["StartInterval"] == 900
    assert plan["ProgramArguments"][-3:] == ["publish", "--approved-sha", REV]
    path = schedule.REPO / ".github/workflows/scheduled-slot3-testnet-diagnostics.yml"
    wf = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert wf["permissions"] == {} and set(wf["on"]) == {"schedule"}
    assert set(wf["jobs"]) == {"readback"}
    job = wf["jobs"]["readback"]
    assert "SLOT3_DIAGNOSTICS_APPROVED_SHA == github.sha" in job["if"]
    assert job["runs-on"] == dict(
        group="slot3-testnet-diagnostics-v1", labels="slot3-readback-only"
    )
    (step,) = job["steps"]
    assert "scheduled-readback" in step["run"] and "uses" not in step
    assert "secrets." not in path.read_text()
    subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)
    with pytest.raises(Invalid, match="CHECKOUT_DRIFT"):
        schedule.require_checkout("0" * 40)

    def drift(cmd, **kwargs):
        return REV if "rev-parse" in cmd else " M file"

    monkeypatch.setattr(schedule.subprocess, "check_output", drift)
    with pytest.raises(Invalid, match="CHECKOUT_DRIFT"):
        schedule.require_checkout(REV)


def test_slow_observation_overflow_is_local_and_never_replayed(tmp_path, monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from src.ops import slot3_demo_observation_v1 as observation

    started, release = Event(), Event()
    seen = []
    runtime = SimpleNamespace(_event_clock=True, _projection_writer=None, _projection_losses=[])

    def blocked(path, row):
        started.set()
        if not release.wait(5):
            raise OSError("writer stalled")
        seen.append(row["sequence"])

    monkeypatch.setattr(observation, "immutable_json_v1", blocked)
    with observation.observation_writer_v1(runtime) as writer:
        try:
            size = writer.pending.maxsize
            assert size > 0
            source = {"sequence": 0}
            observation._project(runtime, "core_input", tmp_path, source)
            assert started.wait(5)
            for i in range(1, size + 2):
                source["sequence"] = i
                observation._project(runtime, "core_input", tmp_path, source)
            assert writer.take_losses() == {"core_input": 1}
        finally:
            release.set()
    assert runtime._projection_writer is None and not writer.worker.is_alive()
    assert seen == list(range(size + 1)) and not writer.take_losses()


@pytest.mark.parametrize(
    "fault,interrupt",
    [
        ("once", "continuous"),
        ("always", "continuous"),
        ("always", "plan_bound"),
        ("always", "partial_after_timeout"),
        ("slow", "continuous"),
    ],
)
def test_reversal_does_not_wait_for_diagnostic_disk(runtime_case, monkeypatch, fault, interrupt):
    from threading import Event, get_ident
    from src.ops import slot3_demo_observation_v1 as observation

    fixture, _, venue = runtime_case
    owner = get_ident()
    release = Event()
    seen, attempts, timed_out = [], [], []
    write = observation.immutable_json_v1
    original_open = venue.open

    def save(path, value):
        if value.get("stage") == "reversal_plan_bound":
            seen.append((get_ident(), venue.net_count, value["envelope"]))
            if fault == "slow":
                # The next reversal must be able to reach the venue even if
                # the previous write has not completed yet.
                if not release.wait(8):
                    timed_out.append(path)
            elif fault == "always" or len(seen) == 1:
                raise OSError("private diagnostic error text")
        return write(path, value)

    def opened(request, timeout):
        if request.get_method() == "POST":
            attempts.append(json.loads(request.data)["clOrdId"])
            if len(attempts) == 3:
                release.set()
        return original_open(request, timeout=timeout)

    monkeypatch.setattr(observation, "immutable_json_v1", save)
    monkeypatch.setattr(venue, "open", opened)
    try:
        host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
            runtime_case, interrupt, monkeypatch
        )
    finally:
        release.set()
    assert len(set(attempts)) == len(attempts) == 4
    assert not timed_out and all(thread != owner for thread, _, _ in seen)
    assert len(seen) == (3 if interrupt == "plan_bound" else 2)
    assert len({envelope for _, _, envelope in seen}) == 2
    if interrupt == "continuous":
        assert seen[0][1] >= 1 and seen[1][1] == 2
    snapshot = collect(fixture.root, REV)
    stats = summarize(snapshot)
    assert [o["kind"] for o in snapshot["execution"]["orders"]] == [
        "entry",
        "reversal",
        "reversal",
        "close",
    ]
    assert stats["switches"] == stats["confirmed_reversals"] == 2 and stats["close_confirmed"]
    assert not snapshot["learning_export"] and not stats["productive_apply"]
    if fault == "slow":
        assert stats["status"] == "VERIFIED" and not stats["host_stops"]
        return
    assert stats["status"] == "OPEN"
    missing = 1 if fault == "once" else len(seen)
    assert stats["observation_losses"] == {"reversal_plan_bound": missing}
    assert "private diagnostic error text" not in json.dumps(snapshot)
    assert "MISSING_REVERSAL_PLAN_OBSERVATION" in snapshot["gaps"]
    assert snapshot["execution"]["net_usdc"] is None
    reactions = snapshot["execution"]["switch_reactions"]
    assert all(r["confirmed"] for r in reactions)
    assert reactions[0]["l10_to_http_ms"] is None and not reactions[0]["all_stages_observed"]
    if interrupt == "continuous":
        assert not stats["host_stops"]
        assert stats["timed_reversals"] == 2 - missing
    if fault == "once":
        # A syntactically valid but unrelated loss receipt is insufficient.
        event = next(
            p
            for p in (fixture.root / "host-events").glob("*.json")
            if "observation_losses" in json.loads(p.read_bytes())
        )
        original = event.read_bytes()
        try:
            row = json.loads(original)
            row["observation_losses"] = {"reversal_plan_bound:" + "0" * 64: 1}
            event.write_text(json.dumps(row))
            with pytest.raises(Invalid, match="REVERSAL_PLAN"):
                collect(fixture.root, REV)
        finally:
            event.write_bytes(original)
        # A loss on one order never licenses a missing plan on another one.
        other = next(
            p
            for p in (fixture.root / "slot3-observations/events").glob("*.json")
            if json.loads(p.read_bytes())["stage"] == "reversal_plan_bound"
        )
        data = other.read_bytes()
        other.unlink()
        try:
            with pytest.raises(Invalid, match="REVERSAL_PLAN"):
                collect(fixture.root, REV)
        finally:
            other.write_bytes(data)


def test_reversal_does_not_wait_for_retired_gets_or_a_second_price(runtime_case, monkeypatch):
    from threading import Event, get_ident
    from src.ops import slot3_demo_observation_v1 as observation
    from src.ops.btc_demo_net_reversal_pretrade_v1 import Slot3OccupiedReadsV1 as Reader
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_double_play_reversal_v1 as reversal,
        current_productive_persistent_natural_enter_convergence_v1 as natural,
    )

    fixture, _, venue = runtime_case
    owner_thread = get_ident()
    pending = {}
    expired = []
    late_admissions = []
    completed = []
    main_gets = []
    sends = []
    in_core = None
    original_open = venue.open
    original_stage = observation.record_stage_v1
    original_start = Reader._start
    original_poll = Reader.before_poll
    original_recover = reversal.recover_submitted_net_reversal_v1

    def start(reader):
        # The second refresh of each source stays inside its resource lock.
        account, pretrade, release = Event(), Event(), Event()
        pending[reader] = (account, pretrade, release)

        def pause(read, ready):
            first = True

            def wrapped(*args):
                nonlocal first
                if first:
                    first = False
                    return read(*args)
                ready.set()
                if not release.wait(8):
                    expired.append(reader)
                if ready is account:
                    return lambda: late_admissions.append(reader)
                return object()

            return wrapped

        if venue.net_count < 2:
            reader._read_account_v1 = pause(reader._read_account_v1, account)
            reader._read_pretrade = pause(reader._read_pretrade, pretrade)
        else:
            monkeypatch.setattr(natural, "OCCUPIED_MARK_READ_REFRESH_SECONDS", 2.5)
        return original_start(reader)

    def poll(reader):
        original_poll(reader)
        if venue.net_count < 2:
            a, p, r = pending[reader]
            assert a.wait(2) and p.wait(2) and not r.is_set()

    def stage(runtime, name, **details):
        nonlocal in_core
        row = original_stage(runtime, name, **details)
        if name == "core_input":
            in_core = row["cycle"]
        if name == "mark_review" and row["source_family"] == "demo_ws_mark":
            assert in_core == row["cycle"]
            if not row["scope"]["switched"]:
                in_core = None
        return row

    def opened(request, timeout):
        nonlocal in_core
        if get_ident() == owner_thread and in_core is not None:
            if request.get_method() == "GET":
                main_gets.append(request.full_url.split("?")[0])
            elif request.get_method() == "POST":
                sends.append(in_core)
                in_core = None
        return original_open(request, timeout=timeout)

    def recover(**kwargs):
        result = original_recover(**kwargs)
        if result is not None and result.booking_digest and result.booking_digest not in completed:
            (reader,) = [w for w, (_, _, r) in pending.items() if not r.is_set()]
            a, p, r = pending[reader]
            assert reader.stopped.is_set() and a.is_set() and p.is_set()
            assert reader._account_lock.locked() and reader._pretrade_lock.locked()
            assert not expired
            completed.append(result.booking_digest)
            r.set()
        return result

    monkeypatch.setattr(natural, "OCCUPIED_MARK_READ_REFRESH_SECONDS", 0)
    monkeypatch.setattr(Reader, "_start", start)
    monkeypatch.setattr(Reader, "before_poll", poll)
    monkeypatch.setattr(reversal, "recover_submitted_net_reversal_v1", recover)
    monkeypatch.setattr(observation, "record_stage_v1", stage)
    monkeypatch.setattr(venue, "open", opened)
    try:
        host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
            runtime_case, "continuous", monkeypatch
        )
    finally:
        for _, _, release in pending.values():
            release.set()
    assert len(completed) == len(sends) == 2 and not main_gets
    assert not expired and not late_admissions and len(pending) == 3
    for reader in pending:
        assert reader.stopped.is_set()
        assert not reader._account_lock.locked() and not reader._pretrade_lock.locked()
        with pytest.raises(ValueError, match="READER_RETIRED"):
            reader._accept_account(lambda: pytest.fail("late callback"))
    data = collect(fixture.root, REV)
    assert not data["host_interruptions"]
    switches = [m for m in data["market"]["marks"] if m["recorded"]["switched"]]
    assert [m["cycle"] for m in switches] == sends
    assert len({m["recorded"]["l5_basis"] for m in switches}) == 1
    for mark in switches:
        assert mark["recorded"]["running_reference"] == mark["mark"]
        assert Decimal(mark["assessed"]["reference_mark"]) == Decimal(str(mark["mark"]))


def test_opening_boundary_requires_an_authenticated_slot3_clock():
    from types import SimpleNamespace as Record

    fake = Record(
        bound=Record(instrument_id="a", venue_native_id="b"),
        config={"account_identity": "demo"},
    )
    identity = Record(
        lane_id="LANE_3",
        account_scope=Record(execution_environment="TESTNET", account_identity="demo"),
        instrument_id="a",
        venue_native_id="b",
        episode_id="a" * 64,
    )
    episode = Record(identity=identity, binding=Record(entry_event_time=None))
    proof = Record(identity_digest=identity.episode_id)
    quote = Record(mark=Record(row={"ts": "1795337948602"}))
    check = host.runtime_module.BtcDemoRuntimeV1._exclude_early_mark_v1
    # This millisecond cannot be recovered via int(float_seconds * 1000) in general.
    for bad in (None, True, 0, float("nan"), float("inf"), 1795337948.6021):
        episode.binding.entry_event_time = bad
        with pytest.raises(ValueError, match="SLOT3_OPENING_"):
            check(fake, quote, episode, proof)
    episode.binding.entry_event_time = 1795337948.601
    assert check(fake, quote, episode, proof) is None
    for field in ("lane_id", "instrument_id", "venue_native_id", "episode_id"):
        old = getattr(identity, field)
        setattr(identity, field, "other")
        with pytest.raises(ValueError, match="SLOT3_OPENING_ANCHOR_UNPROVEN"):
            check(fake, quote, episode, proof)
        setattr(identity, field, old)
    identity.account_scope.execution_environment = "LIVE"
    with pytest.raises(ValueError, match="SLOT3_OPENING_ANCHOR_UNPROVEN"):
        check(fake, quote, episode, proof)


@pytest.mark.parametrize("restart", ["continuous", "before_commit", "after_commit", "partial"])
def test_marks_belong_to_first_fill_and_each_booked_reversal(runtime_case, restart, monkeypatch):
    """Late reports of old prices must neither turn the new side nor starve the next mark."""
    from types import SimpleNamespace
    import sqlite3

    fixture, start, venue = runtime_case
    config = dict(
        fixture.config, schema="btc_demo_bounded_host_preparation.v2", processing_poll_seconds=0.5
    )
    offsets = []
    anchors = []
    interrupted = False

    class Restart(Exception):
        pass

    class Stream(host.Slot3DemoMarkStreamV1):
        def start_v1(self):
            host.acknowledge(self)
            if self.overlap:
                stamp, price = self.overlap
                self.push_at(stamp, Decimal(str(price)))

        def push_at(self, stamp, price):
            source = SimpleNamespace(clock=(stamp + 0.1) / 1000, tick=venue.tick)
            host.frames(self, source, price)

        def push_batch(self):
            assert len(anchors) == venue.net_count
            state = host.restore_layered_core_episode_v1(
                runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
            )
            ref = Decimal(str(state.running_reference.reference_price_r_t))
            distance = Decimal(str(state.scope.d_t))
            sign = 1 if Decimal(venue.position["pos"]) > 0 else -1
            anchor = int(venue.fills[-1]["fillTime"])
            anchors.append(anchor)
            # All prices would cross the threshold. Only the final mark is admissible.
            for delta, factor in [(-1, "1.5"), (0, "1.6"), (0, "1.7"), (1, "1.8")]:
                self.push_at(anchor + delta, ref - sign * distance * Decimal(factor))

        def next_v1(self, timeout):
            if venue.net_count == 2:
                assert self.pending == 0
                venue.clock = venue.start + 7200
                return None
            if not self.pending:
                self.push_batch()
            assert len(offsets) < 10, offsets
            quote = super().next_v1(0)
            venue.mark = Decimal(quote.mark.row["markPx"])
            offsets.append(int(quote.mark.row["ts"]) - anchors[-1])
            return quote

        def complete_v1(self, status):
            nonlocal interrupted
            cut = not interrupted and venue.net_count == 1 and offsets[-1] == 0
            if cut and restart == "before_commit":
                interrupted = True
                raise Restart
            super().complete_v1(status)
            if cut and restart == "after_commit":
                interrupted = True
                raise Restart

    def create():
        return host.runtime_module.BtcDemoRuntimeV1(
            config=config,
            signing_handle=fixture.handle,
            clock=lambda: venue.clock,
            execution_integrity_backend=fixture.integrity,
            opener_factory=lambda: venue,
            occupied_stream_factory=Stream,
        )

    def advance(seconds):
        venue.clock += seconds
        if venue.position is None and not venue.net_count:
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        if 28 < venue.clock - venue.start < 7200:
            pytest.fail(str(offsets) + (fixture.root / "bounded-host-progress.json").read_text())

    def run():
        return host.run_btc_demo_bounded_host_v1(
            runtime=runtime,
            operator_start=replace(start, prepared_config_digest=host.digest(config)),
            clock=lambda: venue.clock,
            sleep=advance,
        )

    runtime = create()
    try:
        if restart == "partial":
            from tests.ops.test_btc_demo_second_submit_restart_v1 import _only_closing_fill_visible

            venue.timeout_posts = {2}
            initial_step = runtime.step_v1

            def interrupt_on_submit():
                result = initial_step()
                if result["status"] == "AWAITING_CONFIRMED_NET_REVERSAL":
                    runtime._stream.push_batch()
                    with _only_closing_fill_visible(venue, monkeypatch):
                        with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
                            initial_step()
                    assert runtime._stream.pending == 4 and len(offsets) == 4
                    raise Restart
                return result

            runtime.step_v1 = interrupt_on_submit
        if restart != "continuous":
            with pytest.raises(Restart):
                run()
            assert venue.post_count == 2
            runtime.close()
            runtime = create()
            if restart == "partial":
                resume = runtime.step_v1

                def resume_after_registration():
                    runtime.step_v1 = resume
                    with _only_closing_fill_visible(venue, monkeypatch):
                        with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
                            resume()
                    assert len(offsets) == 4 and venue.post_count == 2
                    return resume()

                runtime.step_v1 = resume_after_registration
        result = run()
    finally:
        runtime.close()
    assert result["status"] == "CONFIRMED_CLOSED"
    assert venue.post_count == 4 and venue.net_count == 2
    expected = [-1, 0, 0, 1] * 2
    if restart == "before_commit":
        expected.insert(5, 0)
    assert offsets == expected
    data = collect(fixture.root, REV)
    stats = summarize(data)
    assert stats["status"] == "VERIFIED", data["gaps"]
    assert stats["received_reviews"] == stats["switches"] == stats["confirmed_reversals"] == 2
    assert stats["unreviewed"] == stats["holds"] == 0
    assert stats["before_opening"] == 2 and stats["tied_with_opening"] == 4
    assert [t["since_opening_ms"] for t in data["execution"]["mark_timing"]] == [1, 1]
    excluded = data["market"]["opening_exclusions"]
    assert [x["sequence"] for x in excluded] == [1, 2, 3, 5, 6, 7]
    assert [x["opening_ms"] for x in excluded] == [anchors[0]] * 3 + [anchors[1]] * 3
    assert [x["event_ms"] - x["opening_ms"] for x in excluded] == [-1, 0, 0] * 2
    assert all(m["replay"] == "MATCH" for m in data["market"]["marks"])
    events = [
        json.loads(p.read_bytes())
        for p in (fixture.root / "slot3-observations/events").glob("*.json")
    ]
    assert sum(e["stage"] == "core_input" for e in events) == 2
    if restart == "continuous":
        from contextlib import closing

        path = fixture.root / "slot3-observations/stream/inbox.sqlite3"
        saved = path.read_bytes()
        try:
            with closing(sqlite3.connect(path)) as db:
                other = db.execute("SELECT status FROM marks WHERE id=5").fetchone()[0]
                db.execute("UPDATE marks SET status=? WHERE id=1", (other,))
                db.commit()
            with pytest.raises(Invalid, match="OPENING_EXCLUSION_EPISODE"):
                collect(fixture.root, REV)
        finally:
            path.write_bytes(saved)


def test_declined_entry_is_not_the_booked_scope_parent(runtime_case, monkeypatch):
    from src.ops.btc_demo_offline_trading_host_v1 import BtcDemoOfflineTradingHostV1

    owner = BtcDemoOfflineTradingHostV1
    reserve = owner.reserve_testnet_entry_v1

    def decline_once(*args, **kwargs):
        monkeypatch.setattr(owner, "reserve_testnet_entry_v1", reserve)
        raise ValueError("BTC_DEMO_V3_CAPITAL_NOT_ADMITTED")

    monkeypatch.setattr(owner, "reserve_testnet_entry_v1", decline_once)
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, "continuous", monkeypatch
    )
    root = runtime_case[0].root
    data = collect(root, REV)
    entries = [m for m in data["market"]["entry_marks"] if m["status"] == "ENTRY_DECIDED"]
    assert len(entries) == 2
    orders = data["execution"]["orders"]
    assert orders[0]["confirmed"] and orders[0]["cycle"] == entries[1]["cycle"]
    assert all(o["cycle"] != entries[0]["cycle"] for o in orders)
    assert summarize(data)["host_stops"] == {"BTC_DEMO_V3_CAPITAL_NOT_ADMITTED": 1}
    assert summarize(data)["confirmed_reversals"] == 2
    plans = [
        p
        for p in (root / "slot3-observations/events").glob("*.json")
        if json.loads(p.read_bytes())["stage"] == "entry_plan_bound"
    ]
    (path,) = plans
    saved = path.read_bytes()
    try:
        # Keep every proposal but remove the unique link to the executed one.
        path.unlink()
        with pytest.raises(Invalid, match="ENTRY_PLAN_MISSING"):
            collect(root, REV)
    finally:
        path.write_bytes(saved)


@pytest.mark.parametrize("case", ["quiet", "backlog", "last_stale"])
def test_scoped_rejections_and_sessions_without_reversals(runtime_case, case, monkeypatch):
    from types import SimpleNamespace
    from src.ops.slot3_testnet_diagnostics_v1 import report

    fixture, start, venue = runtime_case
    config = dict(
        fixture.config, schema="btc_demo_bounded_host_preparation.v2", processing_poll_seconds=0.5
    )
    completions, pauses = [], []

    class Inputs(host.Slot3DemoMarkStreamV1):
        def start_v1(self):
            host.acknowledge(self)
            episode = host.restore_layered_core_episode_v1(
                runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
            )
            ref = Decimal(str(episode.running_reference.reference_price_r_t))
            distance = Decimal(str(episode.scope.d_t))
            side = 1 if Decimal(venue.position["pos"]) > 0 else -1
            crossing = ref - side * distance * Decimal("1.5")
            if case != "quiet":
                # Both prices would cross, but their public timestamps have expired.
                for seconds in (7, 6):
                    host.frames(
                        self,
                        SimpleNamespace(clock=venue.clock - seconds, tick=venue.tick),
                        crossing,
                    )
            if case != "last_stale":
                for price in (ref, crossing if case == "backlog" else ref):
                    venue.clock += 0.01
                    host.frames(self, venue, price)

        def next_v1(self, timeout):
            if not self.pending:
                venue.clock = venue.start + 7200
                return None
            quote = super().next_v1(0)
            venue.mark = Decimal(quote.mark.row["markPx"])
            return quote

        def complete_v1(self, status):
            ready = super().complete_v1(status)
            completions.append((status, ready))
            return ready

    def advance(sec):
        if completions:
            pauses.append((len(completions), sec))
        venue.clock += sec
        if venue.position is None and not venue.net_count:
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        if 35 < venue.clock - venue.start < 7200:
            pytest.fail((fixture.root / "bounded-host-progress.json").read_text())

    runtime = host.runtime_module.BtcDemoRuntimeV1(
        config=config,
        signing_handle=fixture.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=fixture.integrity,
        opener_factory=lambda: venue,
        occupied_stream_factory=Inputs,
    )
    try:
        result = host.run_btc_demo_bounded_host_v1(
            runtime=runtime,
            operator_start=replace(start, prepared_config_digest=host.digest(config)),
            clock=lambda: venue.clock,
            sleep=advance,
        )
    finally:
        runtime.close()
    assert result["status"] == "CONFIRMED_CLOSED"
    count = int(case == "backlog")
    rejects = 0 if case == "quiet" else 2
    assert venue.net_count == count and venue.post_count == 2 + count
    assert pauses == ([(2, 0.5)] if case == "last_stale" else [])
    root = fixture.root
    before = hashes(root)
    data = collect(root, REV)
    stats = summarize(data)
    assert stats["status"] == "VERIFIED" and not stats["unreviewed"], data["gaps"]
    assert stats["close_confirmed"] and data["execution"]["net_usdc"] is not None
    assert stats["received_reviews"] == (0 if case == "last_stale" else 2)
    assert stats["holds"] == stats["received_reviews"] - count
    assert stats["switches"] == stats["confirmed_reversals"] == count
    assert stats["rejected_marks"] == len(data["host_interruptions"]) == rejects
    observations = stats["scope_observations"]
    assert sum(o["reviewed"] for o in observations.values()) == stats["received_reviews"]
    peaks = [o["peak"] for o in observations.values() if o["peak"] is not None]
    if case == "last_stale":
        assert not peaks
    elif case == "quiet":
        assert len(peaks) == 1 and peaks[0]["ratio"] == 0
        assert stats["timed_decisions"] == 2 and stats["timed_orders"] == 0
        assert data["execution"]["switch_reactions"] == []
    else:
        assert len(peaks) == 1 and peaks[0]["ratio"] >= 1 and peaks[0]["sequence"] == 4
    assert [r["sequence"] for r in data["market"].get("rejected_inputs", [])] == list(
        range(1, rejects + 1)
    )
    assert [m["sequence"] for m in data["market"]["marks"]] == list(
        range(rejects + 1, len(completions) + 1)
    )
    assert all(m["replay"] == "MATCH" and m["ddo_records"] for m in data["market"]["marks"])
    assert data["learning_export"] is False
    if case == "backlog":
        assert completions[-1] == ("REVERSAL_SUBMIT_READBACK", False)
        assert [x[1] for x in completions] == [True, True, True, False]
        assert stats["host_stops"] == {"SLOT3_PUSH_STALE_OVER_MAX_AGE_SECONDS": 2}
        read = report.Session

        def tamper(kind):
            def load(*args):
                s = read(*args)
                rows = s.by_cycle[("rejected_mark", None)]
                if kind == "missing":
                    rows.pop()
                elif kind == "duplicate":
                    rows.append(rows[0])
                elif kind == "reason":
                    rows[0]["reason"] = "ACQUISITION_STALE"
                elif kind == "source":
                    rows[0]["source"]["received"] += 1
                elif kind == "history":
                    del s.state["live_net_reversal_bookings"]
                elif kind == "foreign":
                    s.state["live_net_reversal_bookings"] = {"foreign": [{}]}
                return s

            monkeypatch.setattr(report, "Session", load)

        tamper("missing")
        incomplete = collect(root, REV)
        assert "INBOX_WITHOUT_RESULT" in incomplete["gaps"]
        assert summarize(incomplete)["unreviewed"] == 1
        for kind, code in (
            ("duplicate", "DUPLICATE_REJECTION"),
            ("reason", "REJECTION_SOURCE"),
            ("source", "REJECTION_SOURCE"),
            ("history", "CLOSE_PLAN"),
            ("foreign", "REVERSAL_HISTORY"),
        ):
            tamper(kind)
            with pytest.raises(Invalid, match=code):
                collect(root, REV)
    assert hashes(root) == before


def test_only_committed_public_age_rejection_can_advance(monkeypatch):
    from contextlib import closing
    import sqlite3
    from threading import Condition, Event
    from types import SimpleNamespace
    from src.ops import slot3_demo_observation_v1 as observation
    from src.ops.btc_demo_bounded_host_v1 import Slot3StaleMarkWithBacklogV1

    monkeypatch.setattr(observation, "record_stage_v1", lambda *a, **k: None)
    reject = host.runtime_module.BtcDemoRuntimeV1._reject_stream_mark_v1
    stream = object.__new__(host.Slot3DemoMarkStreamV1)
    stream.ready, stream.closed, stream.fault = Condition(), Event(), None
    runtime = SimpleNamespace(_stream=stream)
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        stream.db = db
        db.execute("CREATE TABLE marks (id INTEGER PRIMARY KEY, status TEXT)")
        db.executemany("INSERT INTO marks(id) VALUES (?)", [(i,) for i in range(1, 7)])
        stream.pending = 6
        stream.inflight = 1
        with pytest.raises(Slot3StaleMarkWithBacklogV1, match="ACQUISITION_STALE"):
            reject(runtime, {}, ValueError("ACQUISITION_STALE"))
        assert stream.pending == 5 and stream.inflight is None
        assert db.execute("SELECT status FROM marks WHERE id=1").fetchone() == (
            "REJECTED:ACQUISITION_STALE",
        )
        assert not stream.complete_v1("NO_INFLIGHT")
        stream.inflight = 1
        with pytest.raises(ValueError, match="COMPLETION_UNPROVEN"):
            reject(runtime, {}, ValueError("ACQUISITION_STALE"))
        assert stream.pending == 5
        for seq, error in enumerate(
            ["HOST_BUDGET_PRIVATE_SNAPSHOT_STALE", "SLOT3_PUSH_FRAME_SHAPE"], 2
        ):
            stream.inflight = seq
            reject(runtime, {}, ValueError(error))
        stream.fault = "SLOT3_PUSH_BACKLOG_GAP"
        stream.inflight = 4
        reject(runtime, {}, ValueError("ACQUISITION_STALE"))
        stream.fault = None
        stream.closed.set()
        stream.inflight = 5
        reject(runtime, {}, ValueError("ACQUISITION_STALE"))
        assert stream.pending == 1
        stream.inflight = 6

        def fail_receipt(*args, **kwargs):
            raise OSError("RECEIPT_UNAVAILABLE")

        monkeypatch.setattr(observation, "record_stage_v1", fail_receipt)
        with pytest.raises(OSError, match="RECEIPT_UNAVAILABLE"):
            reject(runtime, {}, ValueError("ACQUISITION_STALE"))
        assert stream.pending == 1 and stream.inflight == 6
        assert db.execute("SELECT status FROM marks WHERE id=6").fetchone() == (None,)


def test_scope_observations_keep_regime_units_and_episode_order():
    from src.ops.slot3_testnet_diagnostics_v1.report import scope_observations

    def mark(sequence, regime, cm, distance, replay_status="MATCH"):
        return dict(
            sequence=sequence,
            event_ms=1000 + sequence,
            replay=replay_status,
            recorded=dict(
                regime_before=regime, counter_move=cm, distance=distance, switched=cm >= distance
            ),
        )

    rows = [
        mark(1, "bull", 4, 10),
        mark(2, "bull", 1, 2),
        mark(3, "bull", 5, 6, "OPEN"),
        mark(4, "bear", 3, 3),
    ]
    result = scope_observations(rows)
    assert result["bull"]["reviewed"] == 2 and result["bull"]["switches"] == 0
    assert result["bull"]["peak"] == dict(
        sequence=2, event_ms=1002, counter_move=1, distance=2, ratio=0.5
    )
    assert result["bear"]["switches"] == 1 and result["bear"]["peak"]["ratio"] == 1


@pytest.mark.parametrize("regime,initial,limit", [("bull", 99.0, 98.0), ("bear", 101.0, 102.0)])
def test_exact_l10_boundary_with_and_without_slot3_timing(regime, initial, limit):
    from math import nextafter
    from types import SimpleNamespace
    from src.ops.slot3_demo_observation_v1 import measure_occupied_v1
    from tests.trading.master_v2 import (
        test_naked_mv2_dp_explicit_layered_core_durable_state_v1 as core,
    )

    selected = core._selected()
    generator = core.ExplicitPassthroughDynamicScopeGeneratorV1()
    episode, failures = core.initialize_naked_layered_core_episode_v1(
        selected=selected,
        initialization_observations=[
            core._cand(t=1.0, mark=initial),
            core._cand(t=2.0, mark=100.0),
        ],
        first_mechanical_step=None,
        scope_generator=generator,
    )
    assert not failures and episode.regime.value == regime
    reg = SimpleNamespace(
        execution_environment="TESTNET", lane_id="LANE_3", instrument_id=selected.instrument_id
    )
    runtime = SimpleNamespace(registration=reg, bound=selected, _event_clock=True)

    def evaluate(price):
        return core.execute_naked_layered_core_mechanical_step_v1(
            episode=episode,
            step=core.MechanicalStepSpecV1(mark_price_m_t=price, proposed_d_t=2.0),
            scope_generator=generator,
        )

    for price, expected in (
        (nextafter(limit, 100.0), False),
        (limit, True),
        (nextafter(limit, limit * 2 - 100), True),
    ):
        plain = evaluate(price)
        with measure_occupied_v1(runtime) as timing:
            observed = evaluate(price)
        assert observed == plain and not observed.fail_closed
        assert observed.switch_condition_met is expected
        assert (observed.regime_post.value != regime) is expected
        assert observed.cm_t == abs(100.0 - price) and observed.d_t == 2.0
        ((when, actual, switched),) = timing["l10"]
        assert when > 0 and actual == price and switched is expected
        assert not timing["net_order"]  # L10 alone cannot produce a plan.


def test_measurement_scope_closes_on_exception_and_excludes_all_other_profiles():
    from types import SimpleNamespace
    from contextvars import Context
    from src.ops.slot3_demo_observation_v1 import measure_occupied_v1
    from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
        SLOT3_TESTNET_L10_V1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
        SLOT3_TESTNET_NET_ORDER_V1,
    )

    def inactive():
        assert SLOT3_TESTNET_L10_V1.get() is SLOT3_TESTNET_NET_ORDER_V1.get() is None

    reg = SimpleNamespace(
        execution_environment="TESTNET", lane_id="LANE_3", instrument_id="dynamic"
    )
    runtime = SimpleNamespace(
        registration=reg, bound=SimpleNamespace(instrument_id="dynamic"), _event_clock=True
    )
    inactive()
    with pytest.raises(RuntimeError, match="interrupted"):
        with measure_occupied_v1(runtime) as timing:
            assert SLOT3_TESTNET_L10_V1.get()[1] is timing["l10"]
            assert SLOT3_TESTNET_NET_ORDER_V1.get()[1] is timing["net_order"]
            Context().run(inactive)
            raise RuntimeError("interrupted")
    inactive()
    for lane, env, enabled, instrument in [
        *((f"LANE_{n}", "TESTNET", True, "dynamic") for n in (1, 2, 4, 5)),
        ("LANE_3", "LIVE", True, "dynamic"),
        ("LANE_3", "TESTNET", False, "dynamic"),
        ("LANE_3", "TESTNET", True, "foreign"),
    ]:
        reg.lane_id, reg.execution_environment, reg.instrument_id = lane, env, instrument
        runtime._event_clock = enabled
        with measure_occupied_v1(runtime) as timing:
            assert timing is None
            inactive()


def test_scheduled_resume_replays_clock_and_confirmed_closure(runtime_case, monkeypatch):
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, "scheduled", monkeypatch
    )
    root = runtime_case[0].root.parent / "slot3-demo-scheduled-124"
    snapshot = archive.collect(root, REV)
    assert snapshot["terminal"] == "CONFIRMED_CLOSED"
    from src.ops.slot3_testnet_diagnostics_v1.sources import utc

    assert utc(snapshot["deadline_utc"]) - utc(snapshot["started_at_utc"]) == 7265
    assert snapshot["duration_seconds"] == 7200
    assert summarize(snapshot)["confirmed_reversals"] == 2
    archive.validate(snapshot, REV)
    review = _scheduled_review(runtime_case, root, monkeypatch)
    before = hashes(root)
    diagnostic = review()
    assert diagnostic["status"] == "TESTNET_DIAGNOSTIC", diagnostic
    assert diagnostic["terminal"] == "CONFIRMED_CLOSED"
    assert diagnostic["source"] == snapshot["source_digest"]
    assert diagnostic["diagnostic"] == summarize(snapshot)["status"]
    assert diagnostic["admitted"] is diagnostic["learning_export"] is False
    assert diagnostic["authority"] == "NONE" and hashes(root) == before
    # Same decoded progress, different original bytes. A new source digest is not a repair.
    path = root / "bounded-host-progress.json"
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    assert review()["status"] == "SOURCE_REVIEW_BLOCKED"
    path.write_bytes(original)
    assert review() == diagnostic
    (root / "scheduled-recovery/exit-0.json").unlink()
    with pytest.raises((Invalid, FileNotFoundError)):
        archive.collect(root, REV)
    assert review()["status"] == "SOURCE_REVIEW_BLOCKED"


def _scheduled_review(runtime_case, root, monkeypatch):
    """Attach the offline host's originals to the scheduler at its historical clock."""
    from copy import deepcopy
    from dataclasses import asdict
    from types import SimpleNamespace

    from scripts.ops import prepare_scheduled_learning_v1 as review
    from scripts.ops.scheduled_test_slots_v1 import journal, testnet

    fixture, start, venue = runtime_case
    run = journal.Run(124, REV, int(venue.start) - 5, 1)
    base = root.parent / "scheduled-test-slots-v1"
    base.mkdir()
    queue = journal.Journal(base / "receiver")
    clock = SimpleNamespace(now=run.created - 1)
    clock.time = lambda: clock.now
    for module in (journal, testnet, review):
        monkeypatch.setattr(module, "time", clock)
    queue.initialize(3600)
    clock.now = venue.start
    queue.enqueue(run, requested=[3])
    cfg = deepcopy(fixture.config)
    cfg.update(session_id=root.name, testnet_root=str(root), schema=testnet.SLOT3_EVENT_CONFIG)
    pin = cfg["fixed_pin"]
    witness = pin["receipt"]
    witness["session"] = root.name
    pin["receipt_digest"] = host.digest(witness)
    start = replace(start, session_id=root.name, prepared_config_digest=host.digest(cfg))
    sources = dict(
        generation="d" * 64, ranking=witness["ranking_digest"], topology=witness["topology_digest"]
    )
    folder = archive.directory(base / "slot3-requests" / root.name)
    monkeypatch.setattr(testnet, "_paths", lambda *_: (folder, root))
    monkeypatch.setattr(testnet, "_sources", lambda *_: (sources, []))
    archive.publish(
        folder / f"start-{start.digest_v1()}.json", dict(start=asdict(start), prepared=cfg)
    )
    binding = testnet._binding(cfg, sources)
    waiting = testnet._transition(queue, run, queue.plan(run), "WAIT_START", binding=binding)
    starting = testnet._transition(
        queue, run, waiting, "STARTING", binding=dict(binding, start=start.digest_v1())
    )
    clock.now = venue.clock + 1
    assert testnet._finish(queue, run, starting, root) == "RETURNED"
    clock.now += 86400
    original = hashes(base)

    def read():
        result = review.prepare(base, REV, testnet.host.LocalApproval("Codex", "Frank"), run)
        assert hashes(base) == original
        return result["slots"]["3"]

    return read
