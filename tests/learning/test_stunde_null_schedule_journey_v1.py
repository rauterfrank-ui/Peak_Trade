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


def _offer_third(t):
    proposal = s.sealed(prior.later(t, 2))

    def offer(day, previous):
        packet = s.sealed(
            dict(
                previous=previous,
                root=str(t.folder.parent / "third"),
                operator="fixture",
                proposal=proposal,
            )
        )
        return packet, packet["sha256"]

    assert t.host.follow(offer, approval=t.approval)


def prepare(t, mp, *, third=False):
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
    if third:
        _offer_third(t)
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
    # The archive fixture has no guard stream. Never manufacture a safety label.
    from src.experiments import scheduled_shadow_original_v1 as original

    def missing_guard(work, evidence, item, run):
        assert (work.parent / "outcome.json").read_text() == "synthetic original"
        assert run == t.run and item["manifest_digest"]
        audit = dict(session=work.parent.parent.name, events=[], authority="NONE")
        s.publish_v1(work / "core/original-cycles.json", audit)
        return dict(status="ORIGINAL_CYCLES_VERIFIED", digest=s.dg(audit))

    mp.setattr(original, "audit", missing_guard)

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


def _comparison_documents(t, mp):
    """The coordination fixture has no operator. Retain its own prospective terms for assess."""
    import json

    q = subject.qualification
    engine = json.loads(q.s.CONFIG.read_bytes())["engine"]
    criteria = q.comparison_criteria(0.25)
    baseline = dict(example="synthetic calendar")
    documents = {}
    for proposal in (t.plan, t.second):
        series = proposal["series"]
        terms = series["days"][0]
        series["baseline"] = s.dg(baseline)
        terms["criteria"] = {key: s.dg(value) for key, value in criteria.items()}
        comparison = dict(
            baseline=baseline,
            strategy=engine["economic_evaluation_v1"]["strategy_params"],
            costs=engine["backtest"],
            risk=engine["risk"],
            split=[720, 360, 360],
            stress=terms["stress"],
            criteria=criteria,
        )
        q._comparison(series, comparison)
        packet = s.sealed(dict(proposal=s.dg(proposal), comparison=comparison, authority="NONE"))
        documents[packet["sha256"]] = packet

    t.packet = t.propose()
    t.p, t.q = (row["preview"]["body"] for row in t.packet["body"]["days"])
    t.host = replace(t.host, trusted=t.packet["sha256"])
    t.keeper.original = documents.__getitem__

    def verify(plan, entry, keeper, *, full):
        assert keeper is t.keeper and full in (True, False)
        [pin] = [
            key
            for key, value in documents.items()
            if value["body"]["proposal"] == entry["preview"]["body"]["proposal"]
        ]
        assert s.read(keeper.original(pin), pin)["authority"] == "NONE"
        return pin

    mp.setattr(q, "verify", verify)


def test_journey(pair, monkeypatch):
    t = pair
    _comparison_documents(t, monkeypatch)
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
    assert poll(t, "reader") == held
    proof = replace(t.host).day_close(int(t.key))
    assert proof["body"]["learning"]["evidence"]["decision"]["missing_metrics"] == ["sortino"]
    assert t.host._get(t.key + "/deferred") == proof["sha256"]
    assert t.host._get(t.key + "/comparison") is None
    with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
        t.host.readback(int(t.key))
    t.clock.now = t.q["due_ns"] / NS + 1
    assert poll(t, day=t.q["open_ns"])["status"] == "WAIT_SIGNAL"

    _handover(t, proof)
    (t.private / "answers.json").unlink()
    [lost] = replace(t.host).poll("reader", opening=int(t.key))["body"]["days"]
    assert lost["status"] == "FAULT"
    assert not (t.private / "answers.json").exists()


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
    if defect == "unknown":
        assert t.host._get(t.key + "/deferred") is None
        with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
            t.host.day_close(int(t.key))
    else:
        proof = replace(t.host).day_close(int(t.key))
        assert proof["body"]["learning"]["evidence"]["obstruction"] == row["obstruction"]
        assert t.host._get(t.key + "/deferred") == proof["sha256"]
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
    prepare(t, monkeypatch, third=True)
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

    held = replace(t.host).day_close(int(t.key))
    assert held["body"]["status"] == "HOLD_RESEARCH"
    assert (
        held["body"]["learning"]["evidence"]["decision"]
        == s.read_v1(t.private / "research.json")["decision"]
    )
    assert t.host._get(t.key + "/deferred") == held["sha256"]
    assert t.host._get(t.key + "/readback") is None
    _handover(t, held)
    _two_later_days(t, monkeypatch, held)
    assert len(t.pages) == count


def _handover(t, held):
    host = replace(t.host)
    origin = host._get("learning-origin")
    run = s.journal.Run(t.run.id + 1, t.run.sha, t.run.created + 86400, 1)
    t.clock.now = run.created + 1
    case = dict(run=run.identity(), attempt=run.attempt, authority="NONE", **origin["scope"])
    from pathlib import Path

    receiver, store = subject.signals._layout(Path(t.q["root"]) / "copy")[:2]
    with (
        subject.history.bind(host, host._plan(), t.q, lambda: None),
        s.offline_copy(receiver, store),
    ):
        tomorrow = s.evaluation.core._day_history.get()
        assert tomorrow is not None and tomorrow.store == store
        with pytest.raises(ValueError, match="HISTORY_INSTRUMENT"):
            tomorrow.before(tomorrow.store, run, dict(case, native="OTHER"), starting=True)
        cut = tomorrow.before(tomorrow.store, run, case, starting=True)
        assert tomorrow.before(tomorrow.store, run, case, starting=False) == cut
    [parent] = cut["deferred"]
    # Even a held strategy produces a direct return. It cannot change the trade label.
    research_record = host._get(t.key + "/research")
    insight = research_record["insight"]
    assert (
        insight["receipt"]
        == s.read_v1(next(t.store.rglob("chain.json")))["evaluation"]["receipt_id"]
    )
    assert len(insight["trials"]) == 3 and not insight["economic_acceptance"]
    role = str(parent["slot"])
    assert set(cut["optimization"]) == {role}
    reader = cut["optimization"][role]
    assert reader["source"] == s.dg(research_record)
    assert reader["feature"] == insight["feature"]
    assert reader["control"]["n"] == reader["conditioned"]["n"] == 0
    assert tomorrow._optimization(cut) == cut["optimization"]
    assert parent["day"] == t.key and parent["reason"] == held["body"]["reason"]
    assert parent["decision"] == held["body"]["learning"]["evidence"]["decision"]
    assert cut["comparisons"] == [] and set(cut["readers"]) == {"1", "2", "4", "5"}
    assert tomorrow._holds(cut) == [parent]
    bad = dict(cut, at_ns=cut["previous"][t.key]["held"]["at_ns"])
    with pytest.raises(ValueError, match="HOLD_TIME"):
        tomorrow._holds(bad)
    plan = dict(origin["scope"], slot=parent["slot"], open_ns=t.q["open_ns"])
    assert tomorrow.research_inputs(dict(plan, slot=3)) == []
    with pytest.raises(ValueError, match="HOLD_PARENT"):
        tomorrow.research_inputs(dict(plan, native="OTHER"))
    assert tomorrow.research_inputs(plan) == [parent]
    assert host._get(tomorrow.key + "/research-inputs")["parents"] == [parent]

    key = "synthetic"
    path = tomorrow.store / key / "research/s4-schedule/design.json"
    path.parent.mkdir(parents=True)
    s.publish_v1(path, s.sealed(plan))
    tomorrow._verify_inputs(cut, key)
    witness = t.vault / tomorrow.key / "research-inputs.json"
    raw = witness.read_bytes()
    witness.unlink()
    with pytest.raises(ValueError, match="DUTY_LOST"):
        tomorrow._verify_inputs(cut, key)
    assert not witness.exists()
    witness.write_bytes(raw)
    tomorrow._verify_inputs(cut, key)


def _two_later_days(t, mp, held):
    """Real held day, custody and pair orchestration. Simulate later single-day measurements."""
    entries = t.host._plan()["days"]
    day = int(t.key)
    second = day + s.DAY
    third = second + s.DAY
    origin = t.host._get("learning-origin")
    single = subject.Programme._single_readback
    calls = []
    original_final = subject.Programme._final

    def final(host, entry, end):
        if entry["preview"]["body"]["open_ns"] == day:
            return original_final(host, entry, end)
        assert end["status"] == "MEASURED"

    mp.setattr(subject.Programme, "_final", final)

    def measured(host, opening, plan):
        if opening == day:
            return single(host, opening, plan)
        entry = entries[1 if opening == second else 2]
        end = host._get(f"{opening}/end")
        return s.sealed(
            dict(
                authority="NONE",
                status="READBACK_ONLY",
                preview=entry["preview"]["sha256"],
                manifest=end["manifest"],
                report=end["report"],
                funding=s.dg([opening, "funding"]),
                learning=dict(origin=s.dg(origin)),
                edge=dict(
                    scope=s.dg("same"),
                    measurement=s.dg(opening),
                    difference=0.25,
                    known=subject.qualification.ctx._iso(opening + s.DAY),
                    criteria=subject.qualification.comparison_criteria(0.25),
                ),
                day=dict(status="MEASURED", open_ns=opening, **origin["scope"]),
            )
        )

    run, guards, grid, _, _ = prior.overlap_inputs(
        entries[2]["preview"]["body"]["lock_before_ns"] + s.MIN
    )

    def joint(left, right, first, last, work, guard):
        calls.append((left["open_ns"], right["open_ns"]))
        guard()
        return run()

    mp.setattr(subject, "_original_contract", lambda e: True)
    mp.setattr(subject.Programme, "_single_readback", measured)
    mp.setattr(subject.ready, "originals", joint)
    from types import SimpleNamespace

    def publish(opening):
        t.clock.now += 86400
        host = replace(t.host)
        key = str(opening)
        if opening == third:
            host._put(key + "/claim", entries[2]["preview"]["sha256"], lambda: None)
            host._put(key + "/manifest", s.dg(key), lambda: None)
        host._put(
            key + "/end",
            dict(
                status="MEASURED",
                manifest=host._get(key + "/manifest"),
                report=s.dg([key, "report"]),
            ),
            lambda: None,
        )
        host._put(key + "/research", dict(case="synthetic", origin=s.dg(origin)), lambda: None)
        packet = host.readback(opening)
        body = packet["body"]
        if opening == second:
            assert (
                not calls
                and "originals" not in body
                and body["pair_gap"]["parent"] == held["sha256"]
            )
            with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
                host.originals(day)
        else:
            assert body["originals"]["body"]["minutes"] == len(guards) == 720
        with pytest.raises(ValueError, match="DUTY_READBACK"):
            host.series_close()
        return packet["sha256"]

    expected = [publish(second)]
    notices = []

    def resume(seconds):
        assert 0 < seconds <= 60 and len(expected) == 1
        assert t.host._get(f"{second}/readback")["readback"] == expected[0]
        expected.append(publish(third))
        return True

    report = replace(t.host).drive(
        "reader",
        event=SimpleNamespace(clear=lambda: None, wait=resume),
        notify=lambda key, item: notices.append(item) or key,
        retry_ns=NS // 2,
    )
    first, following, last = report["body"]["days"]
    assert notices and first["status"] == "HOLD_RESEARCH"
    assert [following["readback"], last["readback"]] == expected
    assert len(expected) == 2
    host = replace(t.host)
    ledger = host.series_close()
    assert ledger == replace(host).series_close()
    proof = ledger["body"]
    assert proof["status"] == "INCOMPLETE" and not proof["learning_effect_confirmed"]
    assert [r["status"] for r in proof["days"]] == ["HOLD_RESEARCH", "MEASURED", "MEASURED"]
    assert all("replication" not in d for d in proof["days"][:2])
    assert proof["days"][2]["replication"]["status"] == "REPLICATED_MINIMUM"
    gap, valid = proof["pairs"]
    assert gap["status"] == "NOT_COMPARABLE" and gap["missing"] == [day] and "minutes" not in gap
    assert valid["minutes"] == 720 and set(calls) == {(second, third)}
    grid["index"][min(grid["index"])][4] = "1.01"
    with pytest.raises(ValueError, match="ORIGINAL_CANDLE"):
        host.series_close()
    grid["index"][min(grid["index"])][4] = "1"
    (t.vault / t.key / "deferred.json").unlink()
    with pytest.raises(ValueError, match="DUTY_LOST"):
        host.readback(second)
    assert host.readback(third)["body"]["originals"]["body"]["minutes"] == 720
    with pytest.raises(ValueError, match="DUTY_LOST"):
        host.series_close()


def test_funding_retry_archive_bound_through_expiry(pair, monkeypatch):
    """Two interrupted pages. A valid local envelope cannot replace a bound retry."""
    t = pair
    prepare(t, monkeypatch)
    reader = research.research.public
    original = reader.read_page
    requested = []

    def fetch(endpoint, params, limiter):
        if "funding-rate-history" in endpoint and params["limit"] == ("100" if requested else "1"):
            requested.append(s.dg(dict(endpoint=endpoint, params=params)))
            raise TimeoutError("offline")
        return original(endpoint, params, limiter)

    monkeypatch.setattr(reader, "read_page", fetch)
    for i in (1, 2):
        wait = poll(t)
        assert wait["status"] == "WAIT_RESEARCH_SOURCE" and wait["attempt_no"] == i
        assert wait["source"] == "funding" and wait["request_pin"] == requested[i - 1]
        assert poll(t) == wait
        t.clock.now = wait["wake_ns"] / NS + 1 if i == 1 else wait["deadline_ns"] / NS
    assert len(set(requested)) == 2
    end = poll(t)
    if end["status"] == "WAIT_READBACK":
        t.clock.now = end["wake_ns"] / NS + 1
        end = poll(t)
    assert end["status"] == "EXPIRED" and end["reason"] == "RESEARCH_PAGE_DEADLINE"
    assert poll(t, "reader") == end
    [file] = t.store.rglob("s4-schedule/obstruction.json")
    record = s.read_v1(file)
    refs = record["inputs"]["retries"]
    assert refs == dict(count=2, tail=wait["retry_pin"], source="funding", request=requested[-1])
    assert record["detail"]["request"] == requested[-1]
    proof = t.host.day_close(int(t.key))
    assert t.host._get(t.key + "/deferred") == proof["sha256"]
    assert t.host._get(t.key + "/comparison") is None
    tomorrow = subject.history.Day(t.host, t.host._plan(), t.q, lambda: None)
    ref = tomorrow._load(t.key, "obstruction")
    cut = dict(
        origin=t.host._get(t.key + "/forecast")["origin"],
        previous={t.key: {"obstruction": ref}},
        at_ns=ref["at_ns"] + 1,
        authority="NONE",
    )
    monkeypatch.setattr(tomorrow, "_cut", lambda: cut)
    plan = dict(s.read_v1(file.with_name("design.json"))["body"], open_ns=t.q["open_ns"])
    t.clock.now += 1
    [parent] = tomorrow.research_inputs(plan)
    assert parent["retries"] == refs
    for i in (1, 2):
        path = file.parent / f"retries/{i}.json"
        before = path.read_bytes()
        row = s.read_v1(path)
        path.unlink()
        for change in (
            None,
            dict(request_pin=s.dg("other")),
            dict(known_ns=row["wake_ns"]),
            dict(parent=s.dg("wrong")),
        ):
            if change:
                s.publish_v1(path, dict(row, **change))
            with pytest.raises(ValueError, match="RETRY|ISSUE_CHANGED"):
                replace(t.host).day_close(int(t.key))
            with pytest.raises(ValueError, match="RETRY|ISSUE_CHANGED"):
                tomorrow.research_inputs(plan)
            if change:
                path.unlink()
        path.write_bytes(before)
    assert replace(t.host).day_close(int(t.key)) == proof
    assert tomorrow.research_inputs(plan) == [parent] and len(requested) == 2
