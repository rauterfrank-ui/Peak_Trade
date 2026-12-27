"""Exercise the actual N5 journal, public decoder, and first A selection offline."""

from datetime import datetime, timezone
import json
from types import SimpleNamespace

import pytest

from scripts.ops import admit_scheduled_learning_v1 as admission
from scripts.ops import slot3_prelearning_v1 as intake
from scripts.ops.scheduled_test_slots_v1 import journal, public_observation as source
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from tests.ops.test_scheduled_test_slots_v1 import NOW, REV, approved as approved, env as env
from tests.ops.test_zkp_lane1_paper_opening_v1 import _observations

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def case(env, approved, monkeypatch):
    base = env.folder / "test"
    store = env.folder / "scheduled-learning-v1"
    base.mkdir()
    queue = journal.Journal(base / "receiver")
    env.clock.now = NOW - 1
    queue.initialize(3600)
    env.clock.now = NOW + 1
    run = env.run
    queue.enqueue(run, requested=[1, 3])
    root = base / "inputs" / str(run.id)
    folder = "capture-" + "f" * 32
    root.mkdir(parents=True)
    capture = root / folder
    # The published topology refers to its absolute original roots.
    import shutil

    shutil.copytree(approved.topology_root, capture / "topology")
    shutil.copytree(approved.ranking_root, capture / "ranking")
    shutil.copytree(approved.universe_root, capture / "cap21-2")
    rank = load_and_validate_ranking_snapshot_v1(
        approved.ranking_root, expected_repository_sha=REV
    ).snapshot
    (root / "generation.json").write_text(
        json.dumps(
            dict(identity=run.identity(), folder=folder, round=2, ranking=rank.integrity_digest)
        )
    )
    (capture / "market-capture.json").write_text(
        json.dumps(
            dict(
                source="PUBLIC_OKX_EEA_FUTURES_AND_SWAP",
                revision=REV,
                final_cap21_round=2,
                missing_collections=[],
                private_gets=0,
                orders_sent=0,
                permits_created=0,
                started_at_utc=datetime.fromtimestamp(NOW, timezone.utc).isoformat(),
                final_observed_unix=NOW,
            )
        )
    )
    (capture / "features.json").write_text("{}")
    clock = SimpleNamespace(now=NOW + 1, spread=1, closed=0)
    clock.time = lambda: clock.now
    clock.time_ns = lambda: int(clock.now * 1e9)
    clock.monotonic_ns = iter([10, 11, 12, 13]).__next__
    monkeypatch.setattr(intake, "time", clock)
    monkeypatch.setattr(source, "time", clock)
    monkeypatch.setattr(source, "clean_revision", lambda sha: None)
    monkeypatch.setattr(
        intake,
        "_stamp",
        lambda path: (
            int(NOW * 1e9) + (1_100_000_000 if path.name == "plan.json" else 3_000_000_000)
        ),
    )
    monkeypatch.setattr(admission, "BASE", base)
    monkeypatch.setattr(admission, "STORE", store)
    monkeypatch.setattr(admission, "checked_run", lambda i, r: run)

    # Only the HTTP/socket boundary is synthetic. Use the actual public-only GET owner.
    from io import BytesIO
    from src.ops.full_core_live_path_composition_root_v1 import (
        productive_read_only_get_transport_v1 as transport,
    )

    capture_public = source._capture
    clock.calls = []

    def capture_market(slot, session):
        obs, policy, now = _observations(slot=slot, spread_ticks=clock.spread)
        clock.native = slot.native_id
        clock.now = now + 0.1
        if getattr(clock, "fixture", False):
            return intake.bind_zkp_paper_market_v1(
                obs,
                policy=policy,
                observed_unix=now,
                slot=slot,
                original_bodies={k: json.dumps(v.payload).encode() for k, v in obs.items()},
            )
        replies = {source.REST_BASE.rstrip("/") + v.endpoint: v for v in obs.values()}

        def get(req, timeout):
            assert req.get_method() == "GET" and req.data is None and timeout <= 4
            assert not any(
                k.lower().startswith(("ok-", "x-simulated", "authorization", "cookie"))
                for k in req.headers
            )
            assert req.full_url not in clock.calls
            clock.calls.append(req.full_url)
            response = BytesIO(json.dumps(replies[req.full_url].payload).encode())
            response.url = req.full_url
            return response

        monkeypatch.setattr(transport, "build_opener", lambda *a: SimpleNamespace(open=get))
        monkeypatch.setattr(transport, "utc_now_iso_v1", lambda: obs["mark"].acquired_at_utc)
        monkeypatch.setattr(source.ws, "require_ws_environment", lambda: None)
        return capture_public(slot, session)

    class Socket:
        def getstatus(self):
            return 101

        def send(self, s):
            req = json.loads(s)
            (arg,) = req["args"]
            assert arg == dict(channel="mark-price", instId=clock.native)
            self.rows = iter(
                [
                    dict(event="subscribe", arg=arg, id=req["id"], connId="one"),
                    dict(
                        arg=arg,
                        data=[
                            dict(
                                instType="SWAP",
                                instId=clock.native,
                                markPx="0.03361",
                                ts=str((NOW + 2) * 1000),
                            )
                        ],
                    ),
                ]
            )

        def recv(self):
            return json.dumps(next(self.rows))

        def close(self):
            clock.closed += 1

    monkeypatch.setattr(source, "_capture", capture_market)
    monkeypatch.setattr(source.ws, "_connect", Socket)
    return SimpleNamespace(
        base=base,
        store=store,
        run=run,
        clock=clock,
        capture=capture,
        observation=intake._path(base, run, "observation.json"),
        result=intake._path(store, run, "question.json"),
        prior=lambda: intake.before_learning(base, store, run),
        collect=lambda: source.collect(base, run),
    )


@pytest.mark.parametrize(
    "ticks,expected", [(1, "CHECK_QUANTITY_DEPTH"), (15, "CHECK_SPREAD_LIMIT")]
)
def test_precedes_admission_and_replays(case, ticks, expected, monkeypatch):
    c = case
    c.clock.spread = ticks
    assert c.prior()["status"] == "WAITING_FOR_OBSERVATION"
    c.collect()
    assert c.clock.closed == 1 and len(c.clock.calls) == 13
    c.clock.now = NOW + 3
    assert c.prior()["status"] == "WAITING_FOR_KNOWLEDGE" and not c.result.exists()
    c.clock.now += 1
    first = []

    def sibling(*args, **kw):
        first.append(intake.read_v1(c.result)["input"]["question"]["question"])
        return [dict(status="NO_FILL")]

    monkeypatch.setattr(admission, "_slot", sibling)
    rows = admission._series(REV, c.run.id)
    assert rows["3"][0]["prior_observation"]["question"] == expected
    assert first == [expected]
    packet = intake.read_v1(c.result)
    q = packet["input"]["question"]
    assert q["scope"]["native"] == c.clock.native and q["scope"]["lane"] == "LANE_3"
    assert q["fill_source"] == "NO_FILL" and not q["training_allowed"]
    assert q["scope"]["session"] != c.run.session(3)
    assert rows["3"][0]["learning_export"] is False
    old = c.result.read_bytes()
    c.clock.now += 1
    c.collect()
    assert c.prior()["question"] == expected
    assert c.result.read_bytes() == old and c.clock.closed == 1


@pytest.mark.parametrize(
    "change", ["status_only", "missing", "disabled", "foreign", "session", "duplicate", "revision"]
)
def test_status_cannot_request_a_public_question(case, monkeypatch, change):
    c = case
    c.collect()
    c.clock.now += 2
    report = admission.review.prepare(c.base, REV, admission.APPROVAL, c.run)
    lane = next(a for a in report["assignments"] if a["slot"] == 3)
    if change == "status_only":
        report["slots"]["3"] = dict(status="TESTNET_DIAGNOSTIC", learning_export=False)
    elif change == "missing":
        del report["assignments"]
    elif change == "disabled":
        lane["enabled"] = False
    elif change == "foreign":
        lane["lane"] = "LANE_2"
    elif change == "session":
        lane["session"] = c.run.session(1)
    elif change == "duplicate":
        report["assignments"].append(dict(lane))
    else:
        report["revision"] = "0" * 40
    monkeypatch.setattr(admission.review, "prepare", lambda *args: report)
    monkeypatch.setattr(admission, "_slot", lambda *a, **k: [dict(status="NO_FILL")])
    result = admission._series(REV, c.run.id)
    third = result["3"][0]
    assert c.observation.is_file() and not c.result.exists()
    assert result["1"][0]["status"] == "NO_FILL"
    if change == "status_only":
        assert "prior_observation" not in third
    else:
        assert third["prior_observation"]["status"] == "UNAVAILABLE"
        assert not admission._finished("3", [third], research=True)


def test_status_is_not_a_measurement(case, monkeypatch):
    c = case
    called = []
    monkeypatch.setattr(
        admission, "_slot", lambda *a, **k: called.append(a[1]) or [dict(status="NO_FILL")]
    )
    result = admission._series(REV, c.run.id)
    assert result["3"][0]["prior_observation"]["status"] == "WAITING_FOR_OBSERVATION"
    assert called == [1] and not c.result.exists() and not c.observation.exists()
    assert not admission._finished(
        "3",
        [
            dict(
                status="TESTNET_DIAGNOSTIC",
                prior_observation=dict(status="WAITING_FOR_OBSERVATION"),
            )
        ],
        research=True,
    )
    c.clock.now += 3601
    assert c.prior()["status"] == "NO_OBSERVATION"
    with pytest.raises(ValueError, match="OUTSIDE_WINDOW"):
        c.collect()
    assert c.clock.closed == 0


@pytest.mark.parametrize(
    "key",
    [
        "selection_digest",
        "session",
        "transition_id",
        "instrument",
        "connection",
        "source",
        "index",
        "clock",
        "missing",
        "plan",
        "book",
        "authority",
    ],
)
def test_changed_input_cannot_be_a_question(case, key):
    c = case
    c.collect()
    c.clock.now += 2
    body = intake.read_v1(c.observation)
    sub = body["subscription"]
    if key in ("selection_digest", "session", "transition_id"):
        sub[key] = "other"
    elif key == "instrument":
        sub["slot"]["native_id"] = "FOREIGN-USDT-SWAP"
    elif key == "connection":
        body["frame"]["connection"] = "other"
    elif key == "clock":
        body["checked_ns"] += 10**13
    elif key == "plan":
        body[key] = "0" * 64
    elif key == "source":
        body["sources"]["book"]["receipt"]["pretrade_decision_id"] = "another:book"
    elif key == "index":
        body["sources"]["index"]["receipt"]["acquired_at_utc"] = "2020-01-01T00:00:00Z"
    elif key == "missing":
        del body["sources"]["funding"]
    elif key == "authority":
        body["sources"]["book"]["receipt"]["auth_header_sent"] = True
    else:
        body["sources"]["book"]["body"] += " "
    # Deliberately reseal a corrupted fixture. Check semantic readback, not just the envelope.
    c.observation.write_text(json.dumps(dict(body=body, sha256=intake.digest_v1(body))))
    with pytest.raises(ValueError):
        c.prior()
    assert not c.result.exists()


def test_pause_and_fixture(case):
    c = case
    c.clock.fixture = True
    with pytest.raises(ValueError, match="PUBLIC_ORIGINAL"):
        c.collect()
    assert not c.observation.exists() and c.clock.closed == 1
    (c.base / "PAUSE").touch()
    with pytest.raises(ValueError, match="PAUSED"):
        c.collect()
    assert c.clock.closed == 1


def test_replacement_generation(case):
    c = case
    c.collect()
    c.clock.now += 2
    p = c.capture.parent / "generation.json"
    gen = json.loads(p.read_bytes())
    p.write_text(json.dumps(dict(gen, ranking="0" * 64)))
    with pytest.raises(ValueError):
        c.prior()
    assert not c.result.exists()


def test_no_reuse_of_changed_question(case):
    c = case
    c.collect()
    c.clock.now += 2
    c.prior()
    data = intake.read_v1(c.result)
    data["input"]["question"]["question"] = "INVENTED"
    c.result.write_text(json.dumps(dict(body=data, sha256=intake.digest_v1(data))))
    with pytest.raises(ValueError, match="PIN_CHANGED"):
        c.prior()


def test_no_write_to_redirected_store(case, tmp_path):
    c = case
    c.collect()
    c.clock.now += 2
    c.store.mkdir()
    (c.store / "slot3-public-v1").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="REDIRECT"):
        c.prior()


def test_plan_must_already_be_durable_before_the_book(case, monkeypatch):
    c = case
    c.collect()
    c.clock.now += 2
    monkeypatch.setattr(
        intake, "_stamp", lambda p: (NOW + (2 if p.name == "plan.json" else 3)) * 10**9
    )
    with pytest.raises(ValueError, match="KNOWLEDGE"):
        c.prior()


def test_late_publication_cannot_freeze_an_unusable_book(case, monkeypatch):
    monkeypatch.setattr(intake, "_stamp", lambda path: (NOW + 2) * 10**9)
    with pytest.raises(ValueError, match="LATE_PLAN"):
        case.collect()
    assert not case.observation.exists() and not case.result.exists()


def test_no_alternate_target_or_learning_pause(case):
    with pytest.raises(ValueError, match="LEARNING_ROOT"):
        intake.before_learning(case.base, case.base, case.run)
    case.store.mkdir()
    (case.store / "PAUSE").touch()
    with pytest.raises(ValueError, match="PAUSED"):
        case.collect()
    assert case.clock.closed == 0


def test_receiver_to_a_without_demo(case, env, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver

    c = case
    queue = journal.Journal(c.base / "receiver")
    path = queue.root / "active-slots.json"
    monkeypatch.setattr(receiver.manual, "BASE", c.base)
    monkeypatch.setattr(receiver, "checked_run", lambda *a, **kw: c.run)
    monkeypatch.setattr(receiver, "time", c.clock)
    workers = SimpleNamespace(schedule=lambda *a: {})

    def poll():
        return receiver._apply_poll(
            queue,
            REV,
            None,
            workers,
            dict(workflow_runs=[dict(env.data, display_title=journal.FIVE_SLOT_TITLE)]),
        )

    # No scheduled acquisition on the default plan or when explicitly disabled.
    with pytest.raises(ValueError, match="SLOT_PLAN_CHANGED"):
        poll()
    assert not c.observation.exists()
    path.write_text(json.dumps(dict(revision=REV, slots=[1])))
    with pytest.raises(ValueError, match="SLOT_PLAN_CHANGED"):
        poll()
    assert not c.observation.exists()
    path.write_text(json.dumps(dict(revision=REV, slots=[1, 3])))
    monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    poll()
    assert not c.observation.exists()
    monkeypatch.delenv("PEAK_TRADE_PAPER_ONLY")
    assert poll()[c.run.id][3] == "QUEUED"
    assert c.observation.is_file() and not c.result.exists()
    c.clock.now += 1
    monkeypatch.setattr(admission, "_slot", lambda *args, **kw: [dict(status="NO_FILL")])
    result = admission._consume_runs(REV, [c.run.id], set(), False, {})
    row = result["runs"][c.run.id]["3"][0]
    assert row["prior_observation"]["status"] == "QUESTION_READY" and row["status"] == "QUEUED"
    assert not row["admitted"] and row["learning_export"] is False
    poll()
    assert c.clock.closed == 1
