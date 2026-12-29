"""One sealed question, two Paper registrations and five inert local children."""

from contextlib import ExitStack
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
from threading import Event
from types import SimpleNamespace

import pytest

from src.learning import stunde_null_supervision_v1 as watch
from tests.learning import test_stunde_null_meta_a_v1 as meta
from tests.learning import test_stunde_null_recovery_v1 as recovery
from tests.ops import test_paper_supervisor_v1 as timer
from tests.ops import test_offline_paper_cycle_v1 as paper
from tests.ops import test_run_offline_learning_mark_measurement_v1 as measurement

h = watch.handover
sv = watch.supervisor
dg = watch.digest
seal = watch.sealed


def exercise(tmp_path, monkeypatch, *, same=True):
    slot = paper.XperpPaperSlotV1
    if same:
        monkeypatch.setattr(
            paper, "XperpPaperSlotV1", lambda lane, base, expiry: slot(lane, "UP", expiry)
        )
    return timer.prepared.__wrapped__(tmp_path, monkeypatch)


def inputs(p, monkeypatch, *, created=5, now=7, missing=None):
    batch = p.trust["batch"]
    generation = h.digest(p.trust)
    run = watch.start.journal.Run(batch["run"], p.trust["revision"], created, 1)
    term = dg(batch["key"])
    baseline = dg("baseline")
    plan = seal(
        dict(
            baseline=baseline,
            mandate=generation,
            issued=1,
            until=batch["expires"],
            slots=batch["slots"],
            terms=[
                dict(
                    id=term,
                    due=batch["opens"],
                    revision=run.sha,
                    mode="manual",
                    manual_id=run.id,
                    duty="REQUIRED",
                )
            ],
        )
    )
    sources = [dict(run=run.id, revision=run.sha, term=term, created=run.created, attempt=1)]
    receipts = [
        dict(
            run=run.id,
            identity=run.identity(),
            slot=i,
            attempt=1,
            session=run.session(i),
            role=watch.start.journal.ROLES[i],
            known_ns=(created + 1) * 10**9,
            last_ns=now * 10**9,
            state="RECEIVED",
            evidence=dg(run.session(i)),
        )
        for i in batch["slots"]
        if i != missing
    ]
    observations = seal(
        dict(calendar=plan["sha256"], as_of=now, sources=sources, receipts=receipts)
    )
    monkeypatch.setattr(meta, "RUN", run)
    monkeypatch.setattr(meta, "BEFORE", (created + 1) * 10**9)
    b = meta.bundle()["body"]
    shared = b["shared"]["body"]
    slot = paper.fixture.UP_PAPER_SLOT
    shared["question"]["scope"].update(
        native=slot.native_id,
        instrument=slot.instrument_id,
        session=f"slot3-public-scheduled-{run.id}",
    )
    b["shared"] = seal(shared)
    case = b["shared"]["sha256"]
    b["views"] = [seal(dict(v["body"], case=case)) for v in b["views"]]
    bundle = seal(b)
    effects = seal(
        dict(
            generation=generation,
            case=case,
            observations=observations["sha256"],
            sessions={run.session(i): "NO_SUBMIT" for i in range(1, 6)},
            authority="NONE",
        )
    )
    packets = dict(plan=plan, observations=observations, bundle=bundle, effects=effects)
    pins = dict(
        generation=generation,
        schedule=p.schedule,
        baseline=baseline,
        **{k: v["sha256"] for k, v in packets.items()},
    )
    return dict(pins=pins, now=now, veto=False, **packets)


def pulse(p, owner, key, now):
    sv._publish(sv._schedule(p.root, p.schedule), owner, key, now)


def test_one_question_five_roles_and_lock_loss(tmp_path, monkeypatch):
    p = exercise(tmp_path, monkeypatch)
    args = inputs(p, monkeypatch)
    with sv._lease(p.root, p.schedule) as lease:
        pulse(p, *lease, 7)
        evidence = watch.inspect(p.root, **args)["body"]
        assert evidence["observations_complete"] and evidence["authority"] == "NONE"
        assert not any(
            evidence[k]
            for k in (
                "resend_authorized",
                "automatic_followup",
                "training_allowed",
                "productive_apply_authorized",
            )
        )
        assert {
            r["slot"]: (r["surface"], r["role"]) for r in evidence["paths"]
        } == meta.a.public._ROLES
        assert evidence["native"] == paper.fixture.UP_PAPER_SLOT.native_id
        for now, status in ((7, "PENDING"), (3605, "MISSING_RECEIPT")):
            pulse(p, *lease, now)
            out = watch.inspect(p.root, **inputs(p, monkeypatch, now=now, missing=5))["body"]
            assert not out["observations_complete"]
            assert {r["slot"]: r["status"] for r in out["paths"]} == {
                1: "OBSERVED",
                2: "OBSERVED",
                3: "TOPOLOGY_ONLY",
                4: "OBSERVED",
                5: status,
            }
        args = inputs(p, monkeypatch, now=3605, missing=5)
    with pytest.raises(ValueError, match="PHASE_OWNER_GONE"):
        watch.inspect(p.root, **args)


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("instrument", "INSTRUMENT"),
        ("roles", "ROLE_CHANGED"),
        ("generation", "GENERATION"),
        ("unknown", "UNRESOLVED_EFFECT"),
        ("late", "SERIES_WINDOW"),
        ("expired", "GUARD"),
        ("stale", "GUARD"),
        ("empty", "TERMINAL"),
        ("veto", "VETO"),
        ("scope", "MANDATE"),
    ],
)
def test_fail_closed(tmp_path, monkeypatch, fault, reason):
    p = exercise(tmp_path, monkeypatch, same=fault != "instrument")
    now = {"expired": 11000, "late": 200, "stale": 97}.get(fault, 7)
    args = inputs(p, monkeypatch, created=199 if fault == "late" else 5, now=now)

    def replace(name, body):
        args[name] = seal(body)
        args["pins"][name] = args[name]["sha256"]

    with sv._lease(p.root, p.schedule) as lease:
        pulse(p, *lease, 7 if fault != "expired" else 10999)
        if fault == "generation":
            args["pins"]["generation"] = dg("foreign")
        if fault == "roles":
            b = args["bundle"]["body"]
            b["views"][1] = b["views"][2]
            replace("bundle", b)
        if fault == "unknown":
            b = args["effects"]["body"]
            b["sessions"][next(iter(b["sessions"]))] = "SUBMIT_MAY_HAVE_OCCURRED"
            replace("effects", b)
        if fault == "empty":
            (p.folder / "shutdown.json").touch()
        if fault == "scope":
            args["now"] = 8
        if fault == "veto":
            args["veto"] = True
            p.folder.rename(tmp_path / "gone")
        with pytest.raises(ValueError, match=reason):
            watch.inspect(p.root, **args)


@pytest.mark.parametrize(
    "fault", ["deadline", "abort", "lost", "missing", "empty", "review", "archive", "running"]
)
def test_stop_precedes_any_report(tmp_path, monkeypatch, fault):
    p = exercise(tmp_path, monkeypatch)
    args = inputs(p, monkeypatch)
    published = Event()
    release = Event()
    abort = Event()
    wall = [3]
    tick = [101]
    workers = {}
    receipts = []
    order = []
    original = sv._publish
    archive = h.archive
    monkeypatch.setattr(sv, "time", lambda: wall[0])
    monkeypatch.setattr(sv, "monotonic", lambda: tick[0])

    def publish(*a):
        original(*a)
        published.set()
        if fault == "lost":
            assert release.wait(15)

    def pause(generation):
        assert generation == args["pins"]["generation"]
        order.append("pause")
        return True

    def halt(generation):
        assert generation == args["pins"]["generation"] and order == ["pause"]
        order.append("halt")
        if fault != "running":
            for child in workers.values():
                child.stdin.close()
            for child in workers.values():
                child.wait(timeout=3)
        return True

    def verify(generation):
        assert generation == args["pins"]["generation"]
        # Fault injection: a false positive from an external service manager.
        if not workers:
            return True
        reported = fault == "running" or all(child.poll() is not None for child in workers.values())
        return reported and p.witness.quiescent(generation)

    p.stop = h.GenerationStop(
        args["pins"]["generation"], block_starts=pause, halt=halt, verify=verify
    )
    monkeypatch.setattr(sv, "_publish", publish)

    def after_stop(*a, **kw):
        assert order[:2] == ["pause", "halt"]
        receipts.append(p.witness.receipt())
        order.append("archive")
        if fault == "archive":
            raise TimeoutError("ARCHIVE_LATE")
        return archive(*a, **kw)

    def review():
        assert order[-1] == "archive"
        order.append("review")
        if fault == "review":
            raise RuntimeError("REVIEW_FAILURE")

    monkeypatch.setattr(h, "archive", after_stop)
    p.review = review

    def advance(timeout):
        assert published.wait(5)
        wall[0] = args["now"]
        snapshot = watch.inspect(p.root, **args)
        for row in snapshot["body"]["paths"]:
            session = row["session"]
            child = stack.enter_context(
                subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            )
            workers[session] = child
            challenge = (snapshot["sha256"] + ":" + session + "\n").encode()
            child.stdin.write(challenge)
            child.stdin.flush()
            assert child.stdout.readline() == challenge
        key = dict(snapshot=snapshot, trusted=snapshot["sha256"], stop=p.stop)
        with pytest.raises(ValueError, match="CHILDREN"):
            watch.ExitWitness(**key, children=dict.fromkeys(workers, child))
        p.witness = watch.ExitWitness(**key, children=workers)
        with pytest.raises(ValueError, match="UNCONFIRMED"):
            p.witness.receipt()
        assert not p.witness.quiescent(args["pins"]["generation"])
        if fault == "missing":
            p.folder.rename(tmp_path / "gone")
        if fault == "empty":
            (p.folder / "shutdown.json").touch()
        if fault == "lost":
            tick[0] += 90
        elif fault == "abort":
            abort.set()
        else:
            wall[0] = p.trust["review_at"]

    def wait_for_review(seconds):
        assert p.stop.confirmed and receipts
        wall[0] += seconds

    monkeypatch.setattr(sv, "sleep", wait_for_review)
    faults = {
        "lost": (ValueError, "HEARTBEAT_LOST"),
        "missing": (FileNotFoundError, None),
        "empty": (ValueError, "RESEARCH_IMMUTABLE_CONFLICT"),
        "review": (RuntimeError, "REVIEW_FAILURE"),
        "archive": (TimeoutError, "ARCHIVE_LATE"),
        "running": (ValueError, "STOP_UNCONFIRMED"),
    }
    with ExitStack() as stack:
        stack.callback(release.set)
        signal = SimpleNamespace(is_set=abort.is_set, wait=advance)
        if fault in faults:
            exc, reason = faults[fault]
            with pytest.raises(exc, match=reason):
                timer.run(p, signal)
        else:
            assert timer.run(p, signal) == "REVIEW_CALLED"
        assert order[:2] == ["pause", "halt"]
        assert not p.witness.quiescent(dg("foreign"))
        if fault == "running":
            assert not p.stop.confirmed and not receipts and order == ["pause", "halt"]
            with pytest.raises(ValueError, match="UNCONFIRMED"):
                p.witness.receipt()
            return
        assert p.stop.confirmed
        receipt = p.witness.receipt()
        assert len(receipt["body"]["exits"]) == 5
        assert {e["returncode"] for e in receipt["body"]["exits"]} == {0}
        assert all(r == receipt for r in receipts)
        if fault in ("review", "deadline", "abort"):
            assert timer.run(p, Event()) == "MANUAL_REVIEW"
            assert order.count("review") == 1
        else:
            assert "review" not in order


def cold(data):
    result = subprocess.run(
        [
            "./scripts/pt",
            "-B",
            "-c",
            "from tests.learning.test_stunde_null_supervision_v1 import interrupt; interrupt()",
        ],
        input=json.dumps(data, default=str),
        text=True,
        timeout=60,
    )
    assert result.returncode == 73


def interrupt():
    """Private child. Exit at the selected durable boundary without unwinding."""
    import sys

    cut, root, args, at = json.load(sys.stdin)
    if cut == "confirmation":
        confirm = recovery.c._confirm

        def lose_reply(path, body):
            confirm(path, body)
            if path.name == recovery.c.OUTPUTS[-1]:
                os._exit(73)

        recovery.c._confirm = lose_reply
        recovery.c.recover(Path(root), **args)
        raise AssertionError("cursor not confirmed")

    horizon = datetime.fromisoformat(at)
    clock = [horizon + timedelta(hours=2, seconds=10)]
    measurement.scheduler._utc_now = measurement.capture._utc_now = lambda: measurement.utc(
        clock[0]
    )

    def page(query):
        clock[0] += timedelta(seconds=1)
        rows = []
        for i in range(int(query["limit"])):
            start = int(query["after"]) - 60_000 * (i + 1)
            price = "100" if start < (horizon + timedelta(hours=1)).timestamp() * 1000 else "101"
            rows.append([str(start), price, price, price, price, "1"])
        return 200, json.dumps({"code": "0", "data": rows}).encode()

    def capture(**kw):
        measurement.capture.capture_public_mark_window_v1(**kw, fetch_page=page)
        if cut == "measurement":
            os._exit(73)

    result = measurement.scheduler.advance_recorded_market_measurement_v1(
        store_root=Path(root), job_key=args, capture_window=capture
    )
    assert cut == "ack" and result["status"] == "COMPLETED"
    os._exit(73)


@pytest.mark.parametrize("cut", ["measurement", "ack"])
def test_restart_after_measurement_or_ack(tmp_path, monkeypatch, cut):
    options, horizon, clock = measurement.scheduled_job.__wrapped__(tmp_path, monkeypatch)
    scheduler = measurement.scheduler
    scheduler.schedule_recorded_market_measurement_v1(**options)
    key = {k: options[k] for k in ("store_root", "job_key")}
    cold([cut, key["store_root"], key["job_key"], horizon.isoformat()])
    clock[0] = horizon + timedelta(hours=2, minutes=6)

    def inventory():
        return {
            p: (p.stat().st_ino, p.read_bytes())
            for p in key["store_root"].rglob("*")
            if p.is_file()
        }

    prefix = inventory()
    result = scheduler.advance_recorded_market_measurement_v1(
        **key, capture_window=measurement.unexpected
    )
    complete = inventory()
    assert prefix.items() <= complete.items()
    assert (prefix == complete) == (cut == "ack")
    assert result["status"] == "COMPLETED"
    assert (
        result["calibration_ack"]
        == measurement.read_independent_market_calibration_v1(**key)["calibration_ack"]
    )
    assert (
        scheduler.advance_recorded_market_measurement_v1(
            **key, capture_window=measurement.unexpected
        )
        == result
    )
    assert complete == inventory()


def test_restart_after_copy_confirmation(tmp_path):
    root, options = recovery.copy.__wrapped__(tmp_path)
    cold(["confirmation", root, options, None])
    prefix = recovery.snapshot(root)
    assert set(prefix) == set(recovery.c.INPUTS + recovery.c.OUTPUTS)
    result = recovery.c.recover(root, **options)
    assert result["body"]["stage"] == "COPY_CONFIRMED"
    assert result == recovery.c.recover(root, **options)
    assert prefix == recovery.snapshot(root)
    assert not (root / "research").exists()


def test_distinct_group_pins_required():
    report = seal(
        dict(
            schema=watch.VERSION,
            register=watch.start.REGISTER,
            authority="NONE",
            **dict.fromkeys(
                ("timing", "roles", "stop", "recovery", "tests", "n1"), dg("duplicate")
            ),
        )
    )
    with pytest.raises(ValueError, match="SUPERVISION_REPORT"):
        watch.project(b"", report, report_pin=report["sha256"])
