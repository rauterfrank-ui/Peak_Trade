import json
from types import SimpleNamespace as NS
from dataclasses import replace
import pytest
from scripts.ops.paper_evidence_v1 import installation, series, host, scope, incident
from scripts.ops import run_zkp_lane1_paper_v1 as driver
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    measurement_v1 as shadow,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
)
from tests.ops.test_offline_paper_study_v1 import setup, s


@pytest.mark.parametrize("lane", [2, 5])
def test_first_fill_clock_and_no_credit_for_mismatch(tmp_path, lane):
    lane = f"LANE_{lane}"
    root = tmp_path.resolve()
    review = dict(lane_id=lane, venue_native_id="BTC")
    intent = {"decision_id": "d"}
    fill = dict(instrument_id="BTC", fill_id="paper:" + canonical_digest_v1(intent))
    decision = dict(
        mark_event_unix=1,
        status="SIMULATED_FILL_ADMITTED",
        entry_review=review,
        source_hashes={"mark": "a" * 64},
        decision_id="d",
        intent=intent,
        fill=fill,
    )
    plan = dict(decision, authority="NONE", decision_cursor={})
    receipt = dict(
        status="FIRST_FILL_BOOKED",
        lane_id=lane,
        decision_id="d",
        authority="NONE",
        orders_sent=0,
        permits_created=0,
        opening_plan_digest=canonical_digest_v1(plan),
        fill=fill,
    )
    result = dict(receipt, entry_review=review)
    path = root / "initial-result.json"
    (root / "decisions").mkdir()
    for name, value in (
        ("initial-result.json", result),
        ("opening-plan.json", plan),
        ("opening-fill.json", receipt),
        ("decisions/1000.json", decision),
    ):
        (root / name).write_bytes(driver.canonical_bytes_v1(value))
    slot = NS(lane_id=lane, native_id="BTC")
    session = NS(slot=slot, accounting=NS(to_durable_dict=lambda: {"position": "LONG"}))
    market = NS(slot=slot, source_hashes={"mark": "b" * 64})
    args = (root, "rev", session, market, path, result)
    driver._measurement_start(*args)
    assert not (root / "measurement-start.json").exists()
    market.source_hashes = decision["source_hashes"]
    driver._measurement_start(*args)
    original = driver.read_paper_measurement_v1(root, "rev")
    driver._measurement_start(*args)
    assert original == driver.read_paper_measurement_v1(root, "rev")
    (root / "opening-fill.json").write_text(json.dumps(dict(receipt, orders_sent=1)))
    with pytest.raises(ValueError, match="OPENING"):
        driver.read_paper_measurement_v1(root, "rev")


@pytest.mark.parametrize("lane", [1, 4])
def test_shadow_start_after_append(tmp_path, lane):
    root = tmp_path.resolve()
    clock = iter((104, 54, 112, 62))
    ctx = NS(
        evidence_root=root,
        writer=WallclockEvidenceWriterV1(root),
        started_wall=100,
        clock_wall=lambda: next(clock),
        clock_mono=lambda: next(clock),
        _expected_repository_sha="rev",
    )
    slot = NS(lane_id=f"LANE_{lane}", selection=NS(venue_native_id="N", instrument_id="I"))
    tick = NS(sequence=1, instrument_id="I", event_ts_unix=103, mid_price=3.0)
    args = (ctx, f"scheduled-55-s{lane}", slot, tick, NS(venue_instrument_id="N"))
    with pytest.raises(shadow.WallclockEvidenceError):
        shadow.begin(*args)
    ctx.writer.append_event(
        "market_data_sequence.jsonl",
        dict(
            sequence=1,
            canonical_instrument_id="I",
            event_ts_unix=103,
            mid_price=3.0,
            venue_instrument_id="N",
        ),
    )
    start = shadow.begin(*args)
    shadow.finish(ctx, start, 10)
    assert json.loads((root / "measurement-end.json").read_bytes())["elapsed"] == 6


def test_rehearsal(tmp_path):
    tmp_path.chmod(0o700)
    before = {str(i): bytes([i]) for i in range(9)}
    after = {str(i): bytes([i + 1]) for i in range(9)}
    assert installation.simulate(tmp_path.resolve(), before, after)["authority"] == "NONE"
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError):
        installation.simulate(tmp_path.resolve(), before, {"../bad": b"x"})


def test_one_batch(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    batch = dict(
        run=78, revision="rev", slots=[1, 2, 4, 5], opens=5, expires=7500, authority="NONE"
    )
    for slot in batch["slots"]:
        facts = dict(
            run=78,
            revision="rev",
            session=f"scheduled-78-s{slot}",
            slot=slot,
            dispatch=6,
            seconds=7200,
            surface="SHADOW" if slot in (1, 4) else "PAPER_EXCHANGE",
        )
        assert series.claim(root, batch, facts, 7) == s.digest(facts)
        with pytest.raises(FileExistsError):
            series.claim(root, batch, facts, 7)
    for change in (dict(slot=3), dict(run=99), dict(seconds=42)):
        with pytest.raises(ValueError):
            series.claim(root, batch, dict(facts, **change), 7)
    series.stop(root, batch)
    with pytest.raises(ValueError, match="CLOSED"):
        series.claim(root, batch, facts, 7)


@pytest.mark.parametrize("length,gap,ok", [(7200, 1, False), (7199, 1, True), (7199, 0.5, False)])
def test_two_clocks(length, gap, ok):
    audit = series.coverage(
        101, 1, 7300, 7200, list(range(102, 7301)), hard=7300, duration=length, gap=gap
    )
    assert audit["covered"] is ok
    assert not series.coverage(101, 1, 7300, 7199, [102], hard=7300, duration=length, gap=1)[
        "covered"
    ]


def test_incident_original_rejected(tmp_path):
    import sqlite3

    with sqlite3.connect(tmp_path / "disk.db") as db:
        db.execute("BEGIN")
        with pytest.raises(ValueError, match="COPY_ONLY"):
            incident._transition(db, tmp_path, None)


def test_no_automatic_activation(tmp_path, monkeypatch):
    monkeypatch.setattr(scope.ctl, "directory", tmp_path)
    assert scope.enrolled("wrong") is None
    with scope.child(tmp_path, "wrong", "LANE_2"):
        assert host.current() is None
    (tmp_path / "paper-evidence.json").write_text("{}")
    with pytest.raises((ValueError, OSError)):
        scope.enrolled("wrong")


@pytest.mark.parametrize("lane", [2, 5])
def test_signed_push_stream(tmp_path, lane):
    k, _, _, _, _, _, batches = setup(tmp_path, lane)
    plan = s.checked(tmp_path / "plan.json", k)
    grant, packets = batches["0"]
    with pytest.raises(ValueError, match="TRUST"):
        host.Capture(tmp_path, grant, {}, lambda key: False)
    stream = s.Stream(tmp_path, plan, "0", (), grant)
    first, second, end = packets
    assert stream.accept(first) is first.sample
    with pytest.raises(ValueError, match="SEQUENCE"):
        stream.accept(first)
    assert stream.accept(second) is second.sample
    with pytest.raises(ValueError):
        stream.accept(replace(end, at=end.at - 1))
    stream.accept(end)
    with pytest.raises(ValueError, match="SEALED"):
        stream.accept(end)
    assert len(stream.samples) == 2


def test_revoked_scope():
    capture = host.Capture.__new__(host.Capture)
    capture.release = NS(order={}, current=lambda t: True)
    capture.key = s.digest({})
    capture.revoked = lambda key: True
    with pytest.raises(ValueError, match="REVOKED"):
        capture.check()


@pytest.mark.parametrize(
    "lane,tail,shift",
    [
        (2, False, None),
        (2, True, None),
        (5, True, None),
        (2, True, "pin"),
        (5, True, "pin"),
        (5, True, "wall"),
    ],
)
def test_cold_host_certificate(tmp_path, monkeypatch, lane, tail, shift):
    from nacl.signing import SigningKey
    from src.ops.filegate_recovery_authority_v1 import _signed
    from scripts.ops.paper_evidence_v1 import audit
    from scripts.ops.offline_flat_paper_v1 import Arm
    from scripts.ops.offline_flat_originals_v1 import retain
    import time

    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    k, _, _, record, _, feed, batches = setup(source, lane)
    retain(tmp_path / "plan.json", s.checked(source / "plan.json", k))
    plan = s.checked(tmp_path / "plan.json", k)
    grant, packets = batches["0"]
    keys = {r: SigningKey.generate() for r in s.ROLES}
    public = {r: bytes(key.verify_key).hex() for r, key in keys.items()}

    def sign(body, roles=("producer", "reviewer")):
        return {r: _signed(dict(body, role=r), keys[r]) for r in roles}

    order = dict(
        grant.order, keys=s.digest(public), arm="wait", duration=63, batch={"fixture": True}
    )
    grant = replace(
        grant, order=order, keys=public, signatures=sign(order, ("mandate", "reviewer"))
    )
    first, second, end = packets
    samples = [first.sample, second.sample]
    if tail:
        samples.append(record(32, second.sample.market.mark))
    *tape, end = feed(grant, samples)
    stream = s.Stream(tmp_path, plan, "0", (), grant)
    capture = host.Capture.__new__(host.Capture)
    root = tmp_path / "0"
    root.mkdir()
    capture.__dict__.update(
        root=tmp_path,
        host_root=root,
        key=s.digest(order),
        name="0",
        model=None,
        stream=stream,
        readbacks=[],
        sequences=[],
        start=None,
        release=grant,
        failed=False,
        frozen=False,
    )
    monkeypatch.setattr(capture, "check", lambda: None, raising=False)
    arm = Arm(tmp_path / "cold", "0", plan, first.sample.market, None)
    (root / "window.json").write_text(
        json.dumps(dict(started_at=first.received, duration_seconds=7200))
    )
    m = 100.0
    with monkeypatch.context() as patch:
        patch.setattr(time, "monotonic", lambda: m)
        for packet in tape:
            sample = packet.sample
            patch.setattr(host, "time", lambda sample=sample: sample.booked)
            path = root / f"{packet.sequence}.json"
            result = dict(status="EVALUATED")
            path.write_text(json.dumps(result))
            capture.pending = retain(
                stream.directory / f"{packet.sequence}.input",
                dict(
                    order=capture.key,
                    market={k: v for k, v in sample.evidence().items() if k != "booked"},
                    bodies=s._raw(sample, "FIXTURE"),
                    model=s.digest(None),
                ),
            )
            capture.after(
                sample.market, sample.reviewed, path, result, arm.account.to_durable_dict()
            )
            m += 32
        patch.setattr(host, "time", lambda: end.at)
        if tail:
            # Exercise the actual loop exit after an in-flight packet crosses
            # the cut. No transport is installed and no extra poll is allowed.
            from contextlib import ExitStack

            patch.setattr(host, "current", lambda: capture)
            patch.setattr(driver, "time", lambda: end.at)
            patch.setattr(driver, "monotonic", lambda: m)
            patch.setattr(driver, "_paper_receiver", lambda observers: None)
            with ExitStack() as observers:
                result = driver._drive_window(
                    root,
                    None,
                    arm.session,
                    None,
                    None,
                    m + 10,
                    grant.revision,
                    lambda *a, **kw: pytest.fail("poll after deadline"),
                    observers=observers,
                )
            assert result["status"] == "WINDOW_ENDED_BEFORE_FIRST_FILL"
            assert capture.frozen and not capture.failed
            request = s.digest(s.originals.study.read_v1(stream.directory / "closure-request.json"))
        else:
            request = capture.freeze()
    body = s.checked(stream.directory / "closure-request.json", request)
    assert body["audit"]["covered"]
    kwargs = dict(signatures=sign(body), end_signatures=sign(body["completion"]), account_root=root)
    if shift:
        from scripts.ops.paper_evidence_v1 import replay

        # A later anchor with fresh signatures and enough apparent coverage.
        start = dict(
            wall=second.sample.booked, mono=132.0, result=body["results"][int(shift == "pin")]
        )
        completion = dict(body["completion"], at=start["wall"] + 64)
        coverage = series.paper_coverage(
            order,
            body["window"],
            first.received,
            start,
            completion["at"],
            196.0,
            [r.booked for r in samples],
        )
        assert coverage["covered"]
        body = dict(body, start=start, completion=completion, end_mono=196.0, audit=coverage)
        for name in ("write-start.json", "closure-request.json"):
            (stream.directory / name).unlink()
        retain(stream.directory / "write-start.json", start)
        request = retain(stream.directory / "closure-request.json", body)
        signatures = dict(signatures=sign(body), end_signatures=sign(completion))
        with pytest.raises(ValueError, match="START_RESULT"):
            audit.certify(tmp_path, grant, request, account_root=root, **signatures)
        assert not (stream.directory / "host.json").exists()
        retain(
            stream.directory / "host.json",
            dict(
                order=s.digest(order),
                request=request,
                points=s.digest([r.evidence() for r in samples]),
                **signatures,
            ),
        )
        with pytest.raises(ValueError, match="START_RESULT"):
            replay.window(stream.directory, grant)
        return
    pin = audit.certify(tmp_path, grant, request, **kwargs)
    report = s.checked(stream.directory / "host.json", pin)
    from scripts.ops.paper_evidence_v1 import replay

    window = replay.window(stream.directory, grant)
    assert window["request"] == request and window["points"] == report["points"]
    restored = s.End(end.at, kwargs["end_signatures"])
    replayed, points, export = s.collect_one(tmp_path, k, "0", grant, [*tape, restored])
    start = body["start"]["wall"]
    assert body["completion"]["count"] == len(tape)
    assert series.window_points(start, 63, [p.booked for p in points]) == [
        first.sample.booked,
        second.sample.booked,
    ]
    assert export["row"]["known"] == second.sample.reviewed
    if tail:
        assert points[-1].booked > start + 63
        assert (stream.directory / "2.packet").exists()
    assert export["session"] == "0" and replayed.window == window and points == samples
    assert report["host_fills"] == 0 and report["authority"] == "NONE"
    with pytest.raises(ValueError):
        audit.certify(
            tmp_path, grant, request, **dict(kwargs, signatures=sign(body, ("producer",)))
        )
    (stream.directory / "0.result").write_text("{}")
    with pytest.raises(ValueError):
        audit.certify(tmp_path, grant, request, **kwargs)
