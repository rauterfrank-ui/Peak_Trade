"""I03. Negative controls on isolated sources. No dispatch, clock writes or admission."""

from hashlib import sha256
import json

import pytest

from scripts.ops import prepare_double_play_delivery_audit_v1 as audit
from scripts.ops import prepare_scheduled_learning_v1 as preflight
from scripts.ops import admit_scheduled_learning_v1 as admission
from scripts.ops.scheduled_test_slots_v1.journal import Run
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence


@pytest.mark.parametrize(
    "event,received,known,used,reason",
    [
        (1, 2, 3, 3, "ORDERED"),
        (1, 2, 3, None, "USE_UNPROVEN"),
        (3, 2, 3, 4, "FUTURE_EVENT"),
        (1, 3, 2, 4, "BEFORE_RECEIPT"),
        (1, 2, 4, 3, "BEFORE_KNOWLEDGE"),
        (1, None, 2, 3, "MISSING_CLOCK"),
        (True, 2, 2, 3, "MISSING_CLOCK"),
        (1, 2, float("nan"), 3, "MISSING_CLOCK"),
    ],
)
def test_clock(event, received, known, used, reason):
    assert audit.clock(event, received, known, used) == reason


@pytest.mark.parametrize(
    "items,expected",
    [
        ([(180000, "0"), (120000, "1"), (60000, "1")], "FINAL_SERIES"),
        ([(180000, "1")], "PREMATURE_CLOSE"),
        ([(120000, "1"), (0, "1")], "CANDLE_GAP_OR_DUPLICATE"),
        ([(120000, "1"), (120000, "1")], "CANDLE_GAP_OR_DUPLICATE"),
        ([(180000, "0")], "NO_FINAL_CANDLE"),
        ([(120000, "?")], "UNKNOWN_FINALITY"),
    ],
)
def test_closed_only(items, expected):
    assert audit.candles(items, 180, 60000) == expected


def test_manual_does_not_replace_schedule_or_retry():
    r = Run(5, "a" * 40, 100, 1)
    manual = Run(2**52 + 4, r.sha, 100, 1)

    def row(x):
        return dict(
            id=x.id,
            origin="manual" if x.manual else "schedule",
            revision=x.sha,
            created=x.created,
            deadline=200,
            remote_end=None if x.manual else 110,
        )

    runs = [row(r), row(manual)]
    jobs = {
        manual.session(2): dict(
            source=manual.identity(),
            events=[dict(at=150, state="BLOCKED", reason="ABORT")],
            result=None,
        )
    }
    data = dict(runs=runs, jobs=jobs, log=[dict(at=210, state="POLL_OK")], max_age=100, receipts=[])
    first = audit.reconcile(data, 211)
    runs.append(row(r))
    assert audit.reconcile(data, 211) == first
    sessions, checkpoint = first
    assert len(sessions) == 8 and not checkpoint["body"]["index"]
    assert sessions[r.session(2)]["reason"] == "NO_JOURNAL_BEFORE_DEADLINE"
    assert sessions[r.session(2)]["next_visible_success"] == 210
    assert sessions[manual.session(2)]["reason"] == "ABORT"
    assert all(v["measurement"] is None and not v["training_allowed"] for v in sessions.values())
    assert audit.reconcile(data, 199)[0][r.session(2)]["reason"] == "PENDING"
    runs[-1]["revision"] = "b" * 40
    with pytest.raises(ValueError, match="CONFLICTING_RUN"):
        audit.reconcile(data, 211)
    runs.pop()
    jobs[manual.session(2)]["source"] = r.identity()
    with pytest.raises(ValueError, match="JOB_SOURCE"):
        audit.reconcile(data, 211)


@pytest.mark.parametrize("slot", [1, 4])
def test_verified_abort_reaches_a_without_measurement(tmp_path, slot):
    run = Run(5, "a" * 40, 100, 1)
    root = tmp_path.resolve() / "receiver" / run.session(slot)
    evidence = shadow_evidence(root, slot)
    evidence.mkdir(parents=True)
    manifest = []
    for name, value in [
        ("session_manifest.json", dict(session_id=root.name, lane_id=f"LANE_{slot}")),
        ("shutdown_reason.json", dict(state="ABORTED", killstate=dict(last_trigger="DATA_GAP"))),
    ]:
        raw = json.dumps(value).encode()
        (evidence / name).write_bytes(raw)
        manifest.append(sha256(raw).hexdigest() + "  " + name)
    content = "\n".join(manifest).encode()
    (evidence / "evidence_manifest.sha256").write_bytes(content)
    row = dict(
        state=f"SHADOW{slot}_ABORT_VERIFIED",
        reason="ABORT_MANIFEST_SHA256=" + sha256(content).hexdigest(),
    )
    review = preflight._inspect(root.parent.parent, run, slot, row, 200, None, 300)
    (result,) = admission._slot(run, slot, review)
    assert result == dict(
        status="NO_CONFIRMED_RETURN", reason=row["state"] + ":DATA_GAP:" + row["reason"]
    )
    (evidence / "shutdown_reason.json").write_text("{}")
    with pytest.raises(ValueError, match="ABORT_SOURCE_CHANGED"):
        preflight._inspect(root.parent.parent, run, slot, row, 200, None, 300)


def test_packet_binds_market_and_missing_book(tmp_path):
    native = "BTC-USDT-SWAP"
    raw = json.dumps(
        dict(code="0", data=[dict(instId=native, ts="1000", bids=[], asks=[])])
    ).encode()
    (tmp_path / "book.json").write_bytes(raw)
    receipt = dict(query=dict(instId=native), received_at_unix=2, sha256=sha256(raw).hexdigest())
    (tmp_path / "receipts.json").write_text(json.dumps(dict(book=receipt)))
    row = audit.packet(tmp_path, "paper", native, "s", None)
    assert row["reasons"] == ["INCOMPLETE_SERIES", "book:MISSING_BOOK_SIDE"]
    with pytest.raises(ValueError, match="FOREIGN_QUERY"):
        audit.inspect_source(tmp_path, "book", receipt, "ETH-USDT-SWAP", "s", 3)
    (tmp_path / "book.json").write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="BODY_OR_RECEIPT"):
        audit.inspect_source(tmp_path, "book", receipt, native, "s", 3)


def test_worker_generations_are_not_interchangeable(tmp_path):
    attempt = dict(
        worker_session="s1",
        worker_lane="LANE_1",
        worker_generation="old",
        started_after_seconds=1,
        ended_after_seconds=2,
    )
    item = dict(
        source="book", path="a", requested_at_unix=1, received_at_unix=2, attempts=[attempt]
    )
    receipt = dict(path="a", received_at_unix=3)
    path = tmp_path / "request-timing.json"
    path.write_text(json.dumps([item]))
    assert audit.workers(tmp_path, "s1", dict(book=receipt)) == "old"
    item["attempts"].append(dict(attempt, worker_generation="new"))
    path.write_text(json.dumps([item]))
    with pytest.raises(ValueError, match="MIXED_GENERATIONS"):
        audit.workers(tmp_path, "s1", dict(book=receipt))


def test_path_a_retry_and_changed_evidence():
    run = Run(5, "a" * 40, 100, 1)
    source = dict(
        id=run.id, origin="schedule", revision=run.sha, created=100, deadline=200, remote_end=120
    )
    item = audit.delivery(source, 1, None, [], 300)
    body = dict(
        schema="double_play_delivery_audit.v1",
        source=audit.DAILY,
        clocks=audit.CLOCKS,
        learning_path="A",
        sessions={run.session(1): item},
        authority="NONE",
        training_allowed=False,
    )
    packet = audit.sealed(body)
    trusted = packet["sha256"]
    assert audit.path_a([packet], trusted) == audit.path_a([packet, packet], trusted)
    item["measurement"] = 0
    with pytest.raises(ValueError, match="SEAL"):
        audit.path_a([packet], trusted)
    resealed = audit.sealed(body)
    with pytest.raises(ValueError, match="DIAGNOSTIC_ROW"):
        audit.path_a([resealed], resealed["sha256"])
    item["measurement"] = None
    item["packets"] = {"one": dict(reasons=["MISSING_RECEIPTS"])}
    bad = audit.sealed(body)
    with pytest.raises(ValueError, match="ISSUE_READBACK"):
        audit.path_a([bad], bad["sha256"])


def test_rank_uses_original_subsecond_cutoff(tmp_path):
    revision = "a" * 40
    native = "BTC-USDT-SWAP"
    day = "2026-12-14T16:35:"
    recorded = audit.seconds(day + "51Z")
    ranking = tmp_path / "ranking"
    ranking.mkdir()
    (ranking / "productive_futures_ranking_snapshot_v1.json").write_text(
        json.dumps(
            dict(
                repository_sha=revision,
                produced_at_wall_time=day + "51Z",
                event_time=day + "49Z",
                candidate_count_total=1,
                ranked_candidates=[dict(rank=1, venue_native_id=native)],
                integrity_digest="b" * 64,
            )
        )
    )
    info = dict(
        final_observed_unix=recorded + 0.08,
        started_at_utc=day + "40Z",
        completed_at_utc=day + "53Z",
        revision=revision,
        final_cap21_native_ids=[native],
        public_gets=dict(all=3),
    )
    (tmp_path / "market-capture.json").write_text(json.dumps(info))
    inventory = dict(
        kind="universe",
        request_started_at=day + "50Z",
        received_at=day + "51.06Z",
        response=dict(http_status=200),
    )

    def economic(route, data):
        body = json.dumps(dict(data=data))
        return dict(
            native_id=native,
            kind="economic",
            method="GET",
            route=route,
            body=body,
            sha256=sha256(body.encode()).hexdigest(),
            started=day + "47Z",
            received=day + "50Z",
            status=200,
        )

    items = [
        inventory,
        economic(
            "ticker", [dict(instId=native, askPx="2", bidPx="1", ts=int((recorded - 2) * 1000))]
        ),
        economic("history-mark-price-candles", [[60000, "1"]]),
    ]

    def save():
        (tmp_path / "public-get-receipts.jsonl.gz").write_bytes(
            audit.gzip.compress("\n".join(map(json.dumps, items)).encode())
        )

    save()
    assert audit.capture(tmp_path, revision)["produced"] == info["final_observed_unix"]
    inventory["received_at"] = day + "51.09Z"
    save()
    with pytest.raises(ValueError, match="UNIVERSE"):
        audit.capture(tmp_path, revision)


def test_scope_uses_each_clock_and_its_own_candle_source(tmp_path):
    root = tmp_path / "scheduled-10-s2"
    chain = root / "slot2-scope" / "initial"
    chain.mkdir(parents=True)
    names = {"mark": "now", "index": "now", "trade-candles": "prior", "mark-candles": "prior"}
    index = {
        k: dict(
            role="paper",
            folder=k,
            sources={n: [70, 80, n, "USE_UNPROVEN"] for n, v in names.items() if v == k},
        )
        for k in ("now", "prior")
    }
    body = dict(
        previous="initial",
        context=dict(session=root.name, instrument="BTC"),
        event=70,
        known=120,
        c1=60,
        hashes={n: n for n in names},
        captures={n: f"{root.name}:{v}:{n}" for n, v in names.items()},
    )
    (chain / "initial.json").write_text(json.dumps(audit.sealed(body)))
    index["prior"]["sources"]["mark-candles"][1] = 121
    with pytest.raises(ValueError, match="SCOPE_CLOCK"):
        audit.bind_scope(root, "BTC", json.loads(json.dumps(index)))
    index["prior"]["sources"]["mark-candles"][1] = 120
    audit.bind_scope(root, "BTC", index)
    assert index["now"]["scope"]["known"] == 120
