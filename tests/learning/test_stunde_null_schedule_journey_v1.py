"""Private, synthetic sources. One programme from an empty copy, no service or network."""

from dataclasses import replace
import socket
import pytest

from tests.learning import test_stunde_null_schedule_continuity_v1 as prior
from tests.learning import test_stunde_null_schedule_execution_v1 as actors
from tests.learning import test_stunde_null_schedule_closure_v1 as roles
from tests.learning import test_stunde_null_schedule_research_v1 as research
from tests.learning import test_stunde_null_schedule_windows_v1 as windows
from tests.learning.test_stunde_null_schedule_continuity_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    provision as provision,
    draft as draft,
    pair as pair,
    observer,
    subject,
    s,
    ctx,
    NS,
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.usefixtures("n1_path_reservation"),
    pytest.mark.parametrize("draft", [517], indirect=True),
]
source = actors.source
market = subject.supply.market
original = (
    market.owner.load_and_validate_selection_v1,
    market.owner.load_and_validate_universe_snapshot_v1,
    market.read_first,
    market._publish,
    market._rank,
    market.produce,
)


def poll(t, role="supervisor", day=None):
    kw = (
        dict(approval=t.approval)
        if role == "supervisor"
        else {}
        if role == "reader"
        else dict(sign=t.sign(role))
    )
    [row] = replace(t.host).poll(role, opening=int(day or t.key), **kw)["body"]["days"]
    print(t.clock.now, role, row["status"], row.get("reason"), flush=True)
    assert row["status"] != "FAULT", row
    return row


def observe(t, mp, point):
    now = t.clock.now
    observer.prior.install_pages(t, mp, point)
    assert t.clock.now >= now
    assert poll(t, "author")["status"] == "WAIT_CONFIRMATION"
    mp.setattr(observer.prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired"))
    assert poll(t, "witness")["status"] == "OBSERVED"


def prepare(t, mp):
    def forbidden(*args, **kw):
        pytest.fail("network")

    mp.setattr(socket.socket, "connect", forbidden)
    t.home = t.folder
    assert not t.home.exists()
    market_inputs(t, mp)
    prior.begin(t)
    t.clock.now = t.q["start_ns"] / NS + 1
    t.step()
    t.clock.now += 2
    assert [r["status"] for r in t.step()] == ["WAIT_SIGNAL"] * 2
    t.opening = t.p["lock_before_ns"] // NS
    points = list(observer.prior.single.schedule(t.rule))
    assert len(points) == 12 and points[-4][-1] < source.NOW < points[-3][-1]
    for point in points[:-3]:
        observe(t, mp, point)
    t.base, t.store, t.public, _ = subject.signals._layout(t.home / "copy")
    t.db = s.journal.Journal(t.base / "receiver")
    t.jobs = t.db.root / f"s4-roles/{t.run.id}"
    t.raw = t.a.day.c
    t.handler = None
    actors.sessions(t, mp)
    for offset in (1, 1.05, 4):
        t.clock.now = source.NOW + offset
        row = poll(t)
    assert row["status"] == "WAIT_ROLES"
    assert [k for k, *_ in t.starts] == [1, 4, 2, 5]
    assert len(t.count) == 3
    for root, rank in ((t.count[0], 3), (t.count[-1], 1)):
        sel = market.owner.load_and_validate_selection_v1(
            root / "topology/LANE_3", expected_repository_sha=t.revision
        )
        assert sel.ok and sel.selection.selected_rank == rank
        assert sel.selection.venue_native_id == t.chosen["native"]
    assert len({path for _, _, path in t.starts}) == 4
    assert not list(t.store.rglob("admitted.json"))
    for point in points[-3:]:
        observe(t, mp, point)
    t.clock.now += 60
    for role in ("author", "witness") * 2:
        status = poll(t, role)["status"]
    assert status == "QUALIFIED"
    [request] = t.base.glob("s4-calendar/*/request.json")
    t.private = t.home / "witness" / s.dg(s.read_v1(request))
    t.start = (source.NOW // 3600 + 1) * 3600
    roles.archives(t, mp)
    # archives() supplies literal "synthetic original" files and simulated paper digests.
    # Mirror that same fixture boundary here. The full admission reader is exercised by
    # test_four_roles_three_separate_days with native records, without this substitution.
    memory = subject.history

    def sample(case, *, trusted):
        assert (
            memory.attribution.archive_pin(case, case / "research", admission_only=True) == trusted
        )
        packet = s.read_v1(case / "admitted.json")
        b = packet["binding"]
        slot = b["slot"]
        assert b["session"] == t.run.session(slot)
        if slot in (1, 4):
            assert (case / "outcome.json").read_text() == "synthetic original"
            assert b["source_digest"] == t.receipts[slot]["exact_content_digest"]
            value = None
        else:
            assert b["source_digest"] == t.cash[slot]["outcome_digest"]
            value = int(t.cash[slot]["simulated_net_pnl"] > 0)
        return dict(
            scope=dict(t.contract, slot=slot),
            case=b["session"] + "/" + b["review_key"],
            source=b["source_digest"],
            decision=b["decision"],
            decision_at=b["measurement"]["decision_at"],
            known_at=b["known_at"],
            learning_digest=packet["learning_evidence"]["content_hash"],
            context=None,
            value=value,
        )

    mp.setattr(memory.attribution, "admitted_sample", sample)

    t.clock.now = t.start + 7200 + 15
    venue = research.research._venue
    research.pages(t, mp)
    mp.setattr(research.research, "_venue", venue)
    import json
    from datetime import datetime, timezone

    t.stamp = t.clock.now

    def now():
        t.stamp = max(t.clock.now, t.stamp) + 0.01
        return datetime.fromtimestamp(t.stamp, timezone.utc).isoformat().replace("+00:00", "Z")

    ticker = research.public._fetch_quote

    def quote(*args):
        data = json.loads(ticker(*args))
        now()
        data["data"][0]["ts"] = str(int(t.stamp * 1000))
        return json.dumps(data)

    mp.setattr(research.public, "_now", now)
    mp.setattr(research.public, "_fetch_quote", quote)
    mp.setattr(research.research.scheduled, "now", now)


def market_inputs(t, mp):
    """Supply instrument payloads and relative features. Restore all N5 readers and writers."""
    from tests.ops import test_single_selected_future_runtime_binding_v1 as fixture
    import gzip
    import json
    from datetime import datetime, timezone

    def capture(root, revision, guard):
        guard()
        root.mkdir(parents=True)
        t.count.append(root)
        at = int(t.clock.now)
        source_rows = [
            dict(
                fixture._perp(base + "-USDT-SWAP", base=base, ct_val="0.1"),
                tickSz="0.0001",
                ctMult="1",
            )
            for base in ("ETH", "SOL", "ADA", "BTC", "AKE")
        ]
        uni = fixture.produce_governed_futures_universe_v1(
            source_payload=fixture._payload(source_rows),
            mark_price_payload=fixture._marks(*(r["instId"] for r in source_rows)),
            repository_sha=revision,
            producer_observed_at_unix=at,
            source_event_time=str((at - 1) * 1000),
        )
        path = root / "cap21-2"
        path.mkdir()
        writer = fixture.GovernedUniverseSingleWriterV1(
            state_root=path, writer_identity="test_uni", session_id="s"
        )
        writer.acquire(now_unix=at)
        try:
            fixture.persist_universe_bundle_atomic_v1(
                state_root=path,
                writer=writer,
                snapshot=uni.snapshot,
                evidence=dict(ok=True, capability_id="CAPABILITY_2_1"),
            )
        finally:
            writer.release()
        ids = [r["instId"] for r in source_rows]
        meta = dict(
            source="PUBLIC_OKX_EEA_FUTURES_AND_SWAP",
            revision=revision,
            final_cap21_round=2,
            missing_collections=[],
            private_gets=0,
            orders_sent=0,
            permits_created=0,
            started_at_utc=datetime.fromtimestamp(at, timezone.utc).isoformat(),
            final_observed_unix=at,
            final_cap21_native_ids=ids,
        )
        (root / "market-capture.json").write_text(json.dumps(meta))
        (root / "universe-acquisition-2.json").write_text(
            json.dumps(dict(instruments_payload=dict(data=source_rows)))
        )
        with gzip.open(root / "economic-md-bundles.json.gz", "wt") as stream:
            json.dump({n: dict(marks=[], ticker=None, failure_codes=[]) for n in ids}, stream)

    def inputs(*, universe_snapshot, collection_completed_at_unix, **kwargs):
        order = (
            ("ETH", "SOL", "ADA", "BTC", "AKE")
            if collection_completed_at_unix < source.NOW
            else ("ADA", "SOL", "BTC", "ETH", "AKE")
        )
        values = {
            r["canonical_instrument_id"]: (5 - order.index(r["venue_native_inst_id"].split("-")[0]))
            * 0.01
            for r in universe_snapshot["instruments"]
        }
        return fixture.synthesize_ready_feature_production_snapshot_v1(
            universe_snapshot,
            volatility_by_id=values,
            amplitude_by_id=values,
            observed_at_event_time=roles.utc(collection_completed_at_unix),
        )

    mp.setattr(market, "_capture", capture)
    mp.setattr(
        market.market, "build_cap22_feature_production_snapshot_for_cap21_universe_only_v1", inputs
    )
    for (owner, key), real in zip(
        (
            (market.owner, "load_and_validate_selection_v1"),
            (market.owner, "load_and_validate_universe_snapshot_v1"),
            (market, "read_first"),
            (market, "_publish"),
            (market, "_rank"),
            (market, "produce"),
        ),
        original,
        strict=True,
    ):
        mp.setattr(owner, key, real)
    mp.setattr(subject.watch.intake, "github", t.original)


def test_journey(pair, monkeypatch):
    t = pair
    prepare(t, monkeypatch)
    import numpy as np

    # A deliberately constructed fixture with losses and recoveries in the
    # historical day. These prices feed only the raw page adapter.
    x = np.arange(len(t.bars))
    for k in ("open", "high", "low", "close"):
        t.bars[k] += np.where(
            x < 310,
            -10 * np.sin(x / 24) + 2 * np.sin(x / 12),
            -10 * np.sin(310 / 24) + np.where((x >= 720) & (x < 1080), 0.6 * np.sin(x / 5), 0),
        )
    row = poll(t)
    assert row["status"] == "WAIT_READBACK"
    t.clock.now = row["wake_ns"] / NS
    row = poll(t)
    assert len(list(t.store.rglob("admitted.json"))) == 4
    assert row["status"] == "WAIT_REVIEW"
    study(t, monkeypatch)


def study(t, mp):
    origin = s.read_v1(t.private / "research.json")
    assert origin["decision"]["status"] == s.master.candidate.decisions.AWAITING
    assert origin["replay"]["mechanism"]["body"]["economics"]["status"] == "BLOCKED"
    assert len(t.pages) == 50
    assert t.clock.now < t.opening - 30
    prior.prefix(t, mp)
    assert poll(t)["status"] == "WAIT_REVIEW"
    for role, expected in zip(
        ("author", "witness") * 2,
        ("WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        row = poll(t, role)
        assert row["prefix"] == row["protocol"] == expected
    mp.setattr(subject.h.shadow, "_clock", lambda: subject.h._z(subject.h._now()))
    mp.setattr(ctx.start, "time_ns", t.clock.time_ns)
    mp.setattr(observer.sync, "time", lambda: t.clock.now)
    assert poll(t)["status"] == "WAIT_REVIEW"
    lock = s.read_v1(t.private / "context.json")
    parent = lock["body"]["parent"]
    assert parent["variant"]["strategy_params"] == origin["decision"]["parameters"]
    assert parent["primary"] == origin["decision"]["experiment_id"]
    t.clock.now = t.opening
    for phase in t.rule["phases"]:
        assert poll(t, "author")["status"] == "WAIT_PHASE"
        t.clock.now = phase["phase_known"]
        assert (
            poll(t, "author")["status"] == poll(t, "witness")["status"] == "WAIT_PHASE_CONFIRMATION"
        )
        assert poll(t)["status"] == "WAIT_REVIEW"
        for i in range(t.rule["count"]):
            at = phase["start"] + t.rule["stride"] * i
            observer.snapshot(t, mp, at, i)
            assert poll(t, "author")["status"] == "WAIT_TICK"
            mp.setattr(observer.prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired"))
            t.clock.now = at
            assert poll(t, "author")["status"] == "WAIT_TICK_CONFIRMATION"
            assert poll(t, "witness")["status"] in ("WAIT_CAPTURE", "WAIT_PHASE", "WAIT_CLOSE")
    observer.closed_market(t, mp)
    t.clock.now = t.q["due_ns"] / NS + 1
    assert poll(t, day=t.q["open_ns"])["status"] == "WAIT_SIGNAL"
    t.clock.now = t.opening + 57700
    for role, expected in zip(
        ("author", "witness") * 3,
        ("WAIT_PUBLIC", "WAIT_REPORT", "WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        t.clock.now += 1
        assert poll(t, role)["status"] == expected
    t.clock.now += 10
    row = poll(t)
    assert s.read_v1(t.private / "study.json")["body"]["regime"]["status"] == "OFFLINE_REVIEW"
    assert row["status"] == "REGISTERED"
    measure(t, mp, row)


def measure(t, mp, row):
    # Retain the real guarded observer at the first public close. Between
    # boundary polls exercise the minute owner directly, one close per call.
    h = windows.h
    t.work = next(t.store.rglob("chain.json")).parent
    t.first = h._utc(ctx._iso(t.p["windows"]["A"]["first_close_ns"]))
    t.second = h._utc(ctx._iso(t.p["windows"]["B"]["first_close_ns"]))
    windows.minutes(t, mp)
    folder = t.work / "stunde-null-handoff"
    for phase, base, start in (("A", t.work, t.first), ("B", folder / "successor", t.second)):
        assert t.clock.now * NS < row["wake_ns"] <= start.value
        t.clock.now = start.timestamp()
        plan = s.read_v1(base / "candidate-shadow/plan.json")
        assert plan["native"] == t.chosen["native"] and plan["count"] == 360
        owners = []
        original = h._collect

        def track(owner, root, work, terms, stage, **kw):
            if stage == phase:
                owners.append(owner)
            return original(owner, root, work, terms, stage, **kw)

        with mp.context() as observe:
            observe.setattr(h, "_collect", track)
            assert poll(t)["status"] == "RECEIVED"
        [owner] = owners
        with s.offline_copy(t.base, t.store):
            for i in range(1, 359):
                t.clock.now = (start + i * h.MINUTE).timestamp()
                with h.recovery.exclusive_v1(folder / ".lock"):
                    result, pins = h._collect(owner, folder, base, plan, phase)
                assert result["status"] == "RECEIVED" and len(pins) == i + 1
                if i == 178:
                    with h.recovery.exclusive_v1(folder / ".lock"):
                        last = folder / phase / f"{i}.json"
                        before = last.read_bytes()
                        last.unlink()
                        waiting, kept = h._collect(replace(owner), folder, base, plan, phase)
                        assert (
                            waiting["status"] == "WAIT_CLOSE"
                            and kept == pins
                            and last.read_bytes() == before
                        )
                        with (
                            windows._substitute(folder / phase / "0.json"),
                            pytest.raises(ValueError, match="ACK_GAP"),
                        ):
                            h._collect(owner, folder, base, plan, phase)
                if i % 60 == 0:
                    print("minute", phase, i, flush=True)
        t.clock.now += 60
        row = poll(t)
        assert row["status"] == "WAIT_SETTLEMENT" and row["minutes"] == 360
        t.clock.now = row["wake_ns"] / NS
        row = poll(t)
        if phase == "A":
            assert row["status"] == "WAIT_SEARCH"
            t.clock.now = ctx._at(t.plan["windows"][t.key]["search_at"]) / NS
            row = poll(t)
            assert row["status"] == "FOLLOWUP_REGISTERED"
    assert row["status"] == "MEASURED"
    assert len(set(t.calls)) == len(t.calls) == 2880 and len(t.starts) == 4
    cycle = s.read_v1(t.work / "s4-schedule/cycle.json")
    assert not cycle["economic_acceptance"] and not cycle["productive_apply_authorized"]
    assert cycle["roles"] == s.dg(s.read_v1(t.jobs / "complete.json"))
    assert cycle["native"] == t.chosen["native"]
    proof = poll(t, "reader")
    assert proof["status"] == "READBACK_ONLY" and proof["report"] == row["report"]
    assert poll(t, day=t.q["open_ns"])["status"] == "MISSED_SIGNAL"


@pytest.mark.parametrize("reason", ["late_four", "lost", "foreign", "veto"])
def test_stopped(pair, monkeypatch, reason):
    t = pair
    prepare(t, monkeypatch)
    t.done.remove(4)
    assert poll(t)["status"] == "INCOMPLETE_EXECUTION"
    assert not list(t.store.rglob("admitted.json"))
    assert not (t.jobs / "response-4.json").exists()
    path = t.jobs / "response-2.json"
    assert path.is_file()
    if reason == "late_four":
        t.clock.now += 30
        assert poll(t)["status"] == "INCOMPLETE_EXECUTION"
    elif reason == "veto":
        t.a.day.stop = True
        with pytest.raises(ValueError, match="DUTY_VETO"):
            poll(t)
    else:
        before = path.read_bytes()
        path.unlink()
        if reason == "foreign":
            s.publish_v1(path, s.read_v1(t.jobs / "response-5.json"))
        t.done.add(4)
        [row] = replace(t.host).poll("supervisor", approval=t.approval, opening=int(t.key))["body"][
            "days"
        ]
        if reason == "lost":
            # Before custody, a RETURNED journal and the original archive still
            # permit byte-identical redelivery. Losing the witness is terminal.
            assert row["status"] == "WAIT_READBACK", row
            assert path.read_bytes() == before
            witness = t.private / "answers.json"
            assert (t.jobs / "checked.json").is_file()
            witness.unlink()
            t.clock.now = row["wake_ns"] / NS
            [row] = replace(t.host).poll("supervisor", approval=t.approval, opening=int(t.key))[
                "body"
            ]["days"]
            assert row["status"] == "FAULT" and "WITNESS_LOST" in row["reason"], row
            assert not witness.exists() and not (t.private / "verdict.json").exists()
            assert len(t.starts) == 4
            return
        assert row["status"] == "FAULT", row
    assert len(t.starts) == 4
    assert not list(t.store.rglob("chain.json")) and not (t.private / "verdict.json").exists()


def test_admission_scope_and_rejection(pair, monkeypatch):
    """Probe the real stop callback during the lease. Leave the input series unchanged."""
    t = pair
    prepare(t, monkeypatch)
    original_binding = s.family.binding
    checks = []

    def inspect(*args, **kwargs):
        case = subject.h.attribution.gate._scheduled_case
        _, _, _, stop = s.family._active.get()
        assert stop() is False
        with pytest.raises(ValueError, match="OFFLINE"):
            subject._guard(t.packet["body"], t.host.veto, t.p)
        token = case.set(replace(case.get(), decision_ref="foreign"))
        try:
            with pytest.raises(ValueError, match="VETO"):
                stop()
        finally:
            case.reset(token)
        t.a.day.stop = True
        try:
            with pytest.raises(ValueError, match="VETO"):
                stop()
        finally:
            t.a.day.stop = False
        pause = t.office / "PAUSE"
        pause.touch(exist_ok=False)
        try:
            with pytest.raises(ValueError, match="VETO"):
                stop()
        finally:
            pause.unlink()
        checks.append(True)
        return original_binding(*args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(s.family, "binding", inspect)
        row = poll(t)
    assert checks and row["status"] == "WAIT_READBACK"
    t.clock.now = row["wake_ns"] / NS
    held = poll(t)
    assert held["status"] == "HOLD_RESEARCH"
    assert s.read_v1(t.private / "research.json")["decision"]["missing_metrics"] == ["sortino"]
    assert s.read_v1(t.private / "verdict.json")["approval"] is None
    assert not list(t.store.rglob("candidate-shadow/plan.json"))
    assert not (t.private / "context.json").exists()
    assert poll(t) == held
    with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
        t.host.readback(int(t.key))
    t.clock.now = t.q["due_ns"] / NS + 1
    assert poll(t, day=t.q["open_ns"])["status"] == "WAIT_SIGNAL"


@pytest.mark.parametrize("defect", ["timeout", "expiry", "unknown", "zero", "units"])
def test_obstruction(pair, monkeypatch, defect):
    import json

    t = pair
    prepare(t, monkeypatch)
    reader = research.research.public
    original = reader.read_page
    attempts = []

    def fetch(endpoint, params, limiter):
        attempts.append(endpoint)
        if defect == "unknown":
            raise ValueError("SCHEDULED_FAMILY_VOLUME_UNITS")
        if defect in ("timeout", "expiry") and len(attempts) == 1:
            raise TimeoutError("private")
        payload, meta = original(endpoint, params, limiter)
        if endpoint.endswith("/history-candles"):
            doc = json.loads(payload)
            for tick in doc["data"]:
                tick[5:8] = ["0", "1" if defect == "units" else "0", "0"]
            return json.dumps(doc).encode(), meta
        return payload, meta

    monkeypatch.setattr(reader, "read_page", fetch)
    row = poll(t)
    if defect in ("timeout", "expiry"):
        assert row["status"] == "WAIT_RESEARCH_SOURCE", row
        assert row["source"] == "ohlcv" and row["wake_ns"] <= row["deadline_ns"]
        assert poll(t)["request_pin"] == row["request_pin"] and len(attempts) == 1
        assert s.pin(row["retry_pin"]) and row["attempt_no"] == 1
        t.clock.now = row["deadline_ns"] / NS if defect == "expiry" else row["wake_ns"] / NS + 1
        row = poll(t)
        if defect == "expiry":
            assert len(attempts) == 1
    if row["status"] == "WAIT_READBACK":
        t.clock.now = row["wake_ns"] / NS + 1
        row = poll(t)
    expected = {
        "expiry": ("EXPIRED", "RESEARCH_PAGE_DEADLINE"),
        "units": ("RESEARCH_INVALID", "SCHEDULED_FAMILY_VOLUME_UNITS"),
        "unknown": ("RESEARCH_UNRESOLVED", "RESEARCH_EFFECT_UNVERIFIED"),
    }.get(defect, ("RESEARCH_UNMEASURABLE", "SCHEDULED_CORE_ZERO_VOLUME_EXECUTION_FULL"))
    assert (row["status"], row.get("reason")) == expected, row
    count = len(attempts)
    assert poll(t) == row and poll(t, "reader")["obstruction"] == row["obstruction"]
    assert len(attempts) == count and len(t.starts) == 4
    (path,) = t.store.rglob("s4-schedule/obstruction.json")
    item = s.read_v1(path)
    assert s.dg(item) == row["obstruction"] == t.host._get(t.key + "/obstruction")["pin"]
    assert item["authority"] == "NONE" and item["detail"]["reason"] == row["reason"]
    assert (item["detail"]["variant"] is not None) == (defect in ("zero", "timeout"))
    assert not list(t.store.rglob("s4-schedule/realization.json"))
    assert not list(t.store.rglob("candidate-shadow/plan.json"))
    assert t.host._get(t.key + "/research") is None
    # Resolve the original programme receipt under a controlled next-day cutoff.
    tomorrow = subject.history.Day(t.host, t.host._plan(), t.q, lambda: None)
    ref = tomorrow._load(t.key, "obstruction")
    cut = dict(
        origin=t.host._get(t.key + "/forecast")["origin"],
        previous={t.key: {"obstruction": ref}},
        at_ns=ref["at_ns"],
        authority="NONE",
    )
    monkeypatch.setattr(tomorrow, "_cut", lambda: cut)
    plan = dict(s.read_v1(path.with_name("design.json"))["body"], open_ns=t.q["open_ns"])
    with pytest.raises(ValueError, match="HISTORY_PREVIOUS"):
        tomorrow.research_inputs(plan)
    t.clock.now += 1
    cut["at_ns"] += 1
    assert tomorrow.research_inputs(dict(plan, slot=3)) == []
    with pytest.raises(ValueError, match="OBSTRUCTION_PARENT"):
        tomorrow.research_inputs(dict(plan, native="OTHER"))
    if defect == "unknown":
        with pytest.raises(ValueError, match="OBSTRUCTION_PARENT"):
            tomorrow.research_inputs(plan)
    else:
        [parent] = tomorrow.research_inputs(plan)
        assert parent["pin"] == row["obstruction"]
        assert tomorrow.research_inputs(plan) == [parent]
        assert t.host._get(tomorrow.key + "/research-inputs")["parents"] == [parent]
    if defect == "zero":
        page = next((path.parents[1] / "market").glob("ohlcv_*"))
        page.write_bytes(page.read_bytes() + b" ")
    else:
        path.unlink()
    [bad] = replace(t.host).poll("reader", opening=int(t.key))["body"]["days"]
    assert bad["status"] == "FAULT" and len(attempts) == count


def test_calendar_hold_checks_archives_without_fetch(pair, monkeypatch):
    import json

    t = pair
    prepare(t, monkeypatch)
    t.funding_minutes = [1440, 1200, 960, 720, 480, 240, 0]
    reader = research.research.public
    original = reader.read_page

    def missing(endpoint, params, limiter):
        raw, meta = original(endpoint, params, limiter)
        if "funding-rate-history" in endpoint and params["limit"] == "100":
            body = json.loads(raw)
            body["data"].pop(-3)
            raw = json.dumps(body).encode()
        return raw, meta

    monkeypatch.setattr(reader, "read_page", missing)
    row = poll(t)
    assert row["status"] == "WAIT_READBACK", row
    t.clock.now = row["wake_ns"] / NS + 1
    row = poll(t)
    assert row["status"] == "HOLD_RESEARCH" and row["reason"] == "FUNDING_CALENDAR_MISMATCH", row
    assert poll(t, "reader")["status"] == "HOLD_RESEARCH"
    count = len(t.pages)
    for name in ("settlement_0001.json", "funding_p0000.json"):
        path = next(t.store.rglob("market/" + name))
        raw = path.read_bytes()
        path.write_bytes(raw + b" ")
        [bad] = replace(t.host).poll("reader", opening=int(t.key))["body"]["days"]
        assert bad["status"] == "FAULT" and bad["reason"] == "S4_SCHEDULE_WATCH_FUNDING_ARCHIVE", (
            bad
        )
        path.write_bytes(raw)
        assert poll(t, "reader")["status"] == "HOLD_RESEARCH"
    assert len(t.pages) == count
