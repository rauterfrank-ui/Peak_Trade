"""Slot 2 only. The DDO observer never grants or confirms a position change."""

from contextlib import nullcontext
import json

import pytest

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.full_core_live_path_composition_root_v1 import (
    current_productive_master_v2_runtime_cycle_v1 as core,
)
from src.ops.bounded_peaktrade_system_composition_v1 import slot2_paper_ddo_v1 as ddo
from tests.ops import test_slot2_paper_v1 as scenario


@pytest.fixture
def isolated_adapter(monkeypatch):
    # These probes install their own producer and consumer, including a forked
    # crash injection. Do not start a second writer in the same directory.
    monkeypatch.setattr(ddo, "Slot2PaperDdoWriter", lambda host: nullcontext())


@pytest.mark.usefixtures("n1_path_reservation", "isolated_adapter")
@pytest.mark.parametrize("side", ["long", "short"])
def test_confirmation_independent_of_ddo_append(tmp_path, monkeypatch, capsys, side):
    exercise = scenario.verify_scope_gap
    bind = core.build_productive_ddo_capture_binding_v1

    def probe(root, start, capture, patch, direction):
        observer = DdoCaptureBindingV0(ledger_path=None)
        original = scenario.paper.ZkpPaperContinuationV1._cycle
        paths = []

        def observe(host, *args, **kwargs):
            def detached(*, ledger_path):
                assert ledger_path == host._ddo_capture.ledger_path
                paths.append(ledger_path)
                observer.clear_cycle_observations()
                return observer

            with patch.context() as local:
                local.setattr(core, "build_productive_ddo_capture_binding_v1", detached)
                return original(host, *args, **kwargs)

        patch.setattr(scenario.paper.ZkpPaperContinuationV1, "_cycle", observe)
        exercise(root, start, capture, patch, direction)
        assert core.build_productive_ddo_capture_binding_v1 is bind
        assert len(paths) == 2 and paths[0] == paths[1]
        (confirmation,) = (root / "confirmations").glob("*.json")
        receipt = json.loads(confirmation.read_bytes())
        assert receipt["lane"] == "LANE_2" and receipt["session"] == root.name
        assert not observer.persisted_ids and observer.last_result["ledger_bound"] is False
        rows = observer.captured_records
        assert rows and observer.capture_cycle_id.startswith(receipt["cycle_id"] + ":cycle:")
        assert all(r["cycle_id"] == observer.capture_cycle_id for r in rows if r.get("cycle_id"))
        ledger = AppendOnlyDdoLedgerV0(paths[0], reuse_validated_append_index=True)
        for row in rows:
            assert ledger.append(row).status == "APPENDED"
        saved = paths[0].read_bytes()
        for row in rows:
            assert ledger.append(row).status == "IDEMPOTENT_REPLAY"
        assert paths[0].read_bytes() == saved
        restored = AppendOnlyDdoLedgerV0(paths[0]).read_all()
        assert [dict(r) for r in restored[-len(rows) :]] == rows

    monkeypatch.setattr(scenario, "verify_scope_gap", probe)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-" + side
    )


def _interrupt_consumer(queue, ready, release):
    import os
    from unittest.mock import patch

    append = AppendOnlyDdoLedgerV0.append

    def stop_after_first_record(ledger, record):
        append(ledger, record)
        ready.set()
        if release.wait(25):
            os._exit(73)
        os._exit(74)

    with patch.object(AppendOnlyDdoLedgerV0, "append", stop_after_first_record):
        queue.drain()


@pytest.mark.usefixtures("n1_path_reservation", "isolated_adapter")
@pytest.mark.parametrize("side", ["long", "short"])
def test_restart_after_partial_write_while_slot2_keeps_trading(tmp_path, monkeypatch, capsys, side):
    import multiprocessing
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
        Slot2PaperDdoHandoff,
    )

    exercise = scenario.verify_scope_gap
    ctx = multiprocessing.get_context("fork")
    ready, release = ctx.Event(), ctx.Event()

    def probe(root, start, capture, patch, direction):
        original = scenario.paper.ZkpPaperContinuationV1._cycle
        consumer = None
        queue = None
        records = []
        batches = []

        def observe(host, market, *args, **kwargs):
            nonlocal queue, consumer
            observer = DdoCaptureBindingV0(ledger_path=None)
            queue = Slot2PaperDdoHandoff.for_session(host)
            with patch.context() as local:
                local.setattr(
                    core, "build_productive_ddo_capture_binding_v1", lambda **kw: observer
                )
                cycle = original(host, market, *args, **kwargs)
            batch = queue.publish(host, market, cycle, observer)
            assert queue.publish(host, market, cycle, observer) == batch
            batches.append(batch)
            records.extend(observer.captured_records)
            if consumer is None:
                consumer = ctx.Process(target=_interrupt_consumer, args=(queue, ready, release))
                consumer.start()
                assert ready.wait(12)
            return cycle

        patch.setattr(scenario.paper.ZkpPaperContinuationV1, "_cycle", observe)
        try:
            exercise(root, start, capture, patch, direction)
            assert len(batches) == 2 and consumer.is_alive() and not release.is_set()
            assert not (queue.directory / "receipts").exists()
            (confirmation,) = (root / "confirmations").glob("*.json")
            receipt = json.loads(confirmation.read_bytes())
            assert receipt["session"] == root.name
        finally:
            release.set()
            if consumer:
                consumer.join(15)
                if consumer.is_alive():
                    consumer.terminate()
                    consumer.join()
        assert consumer.exitcode == 73
        assert (
            AppendOnlyDdoLedgerV0(queue.ledger_path).read_all()[-1]["record_id"]
            == records[0]["record_id"]
        )
        recovered = Slot2PaperDdoHandoff(queue.root, queue.profile_digest)
        from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

        first, second = sorted((queue.directory / "cycles").glob("*.json"))
        before = queue.ledger_path.read_bytes()
        original_packet = first.read_bytes()
        try:
            broken = json.loads(original_packet)
            broken["batch"]["seal"] = "altered"
            first.write_text(json.dumps(broken))
            with pytest.raises(ValueError, match="SLOT2_DDO_BATCH_MISMATCH"):
                recovered.drain()
            mixed = json.loads(original_packet)
            mixed["batch"]["records"][-1] = json.loads(second.read_bytes())["batch"]["records"][-1]
            mixed["digest"] = canonical_digest_v1(mixed["batch"])
            first.write_text(json.dumps(mixed))
            with pytest.raises(ValueError, match="SLOT2_DDO_FOREIGN_RECORD"):
                recovered.drain()
            assert queue.ledger_path.read_bytes() == before
            assert not (queue.directory / "receipts").exists()
        finally:
            first.write_bytes(original_packet)
        done = recovered.drain()
        assert [x["batch"] for x in done] == batches
        assert done[-1]["decision"] == receipt["decision_id"]
        ledger = AppendOnlyDdoLedgerV0(queue.ledger_path)
        assert [dict(x) for x in ledger.read_all()[-len(records) :]] == records
        assert recovered.drain() == []
        complete = queue.ledger_path.read_bytes()
        try:
            queue.ledger_path.write_bytes(before)
            with pytest.raises(ValueError, match="SLOT2_DDO_READBACK_MISMATCH"):
                recovered.drain()
        finally:
            queue.ledger_path.write_bytes(complete)
        assert json.loads(confirmation.read_bytes()) == receipt

    monkeypatch.setattr(scenario, "verify_scope_gap", probe)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-" + side
    )


@pytest.mark.usefixtures("n1_path_reservation", "isolated_adapter")
@pytest.mark.parametrize("failure", ["before_write", "after_rename", "full", "unbound", "restart"])
def test_slow_ddo_storage_does_not_gate_slot2_confirmation(tmp_path, monkeypatch, capsys, failure):
    import errno
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
        Slot2PaperDdoBuffer,
        Slot2PaperDdoHandoff,
    )
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1 import (
        retention_v1 as retention,
    )

    exercise = scenario.verify_scope_gap

    def probe(root, start, capture, patch, direction):
        original = scenario.paper.ZkpPaperContinuationV1._cycle
        writing, release = Event(), Event()
        sync, write = retention.fsync_dir_v1, retention.durable_bytes_v1
        queue = buffer = worker = None
        reports, records = [], []

        def stall():
            writing.set()
            assert release.wait(20)
            raise OSError(errno.ENOSPC, "simulated full DDO storage")

        def write_packet(path, raw):
            if queue and path.parent == queue.directory / "cycles" and failure != "after_rename":
                stall()
            write(path, raw)

        def sync_directory(path):
            if queue and path == queue.directory / "cycles" and failure == "after_rename":
                stall()
            sync(path)

        def observe(host, market, *args, **kwargs):
            nonlocal queue, buffer, worker
            observer = DdoCaptureBindingV0(ledger_path=None)
            with patch.context() as local:
                local.setattr(
                    core, "build_productive_ddo_capture_binding_v1", lambda **kw: observer
                )
                cycle = original(host, market, *args, **kwargs)
            if queue is None:
                queue = Slot2PaperDdoHandoff.for_session(host)
                buffer = Slot2PaperDdoBuffer(queue, capacity=1 if failure == "full" else 2)
            elif failure == "unbound":
                observer.clear_cycle_observations()
            report = buffer.offer(host, market, cycle, observer)
            reports.append(report)
            assert report["authority"] == "NONE"
            if report["status"] == "BUFFERED":
                records.extend(observer.captured_records)
                observer.clear_cycle_observations()
            if worker is None:
                worker = pool.submit(buffer.persist_one)
                assert writing.wait(10)
            return cycle

        patch.setattr(scenario.paper.ZkpPaperContinuationV1, "_cycle", observe)
        with ThreadPoolExecutor(max_workers=1) as pool, patch.context() as io:
            io.setattr(retention, "durable_bytes_v1", write_packet)
            io.setattr(retention, "fsync_dir_v1", sync_directory)
            try:
                exercise(root, start, capture, patch, direction)
                (confirmation,) = (root / "confirmations").glob("*.json")
                receipt = confirmation.read_bytes()
                assert (
                    len(reports) == 2
                    and reports[-1]["decision"] == json.loads(receipt)["decision_id"]
                )
                assert not worker.done() and not (queue.directory / "receipts").exists()
            finally:
                release.set()
            with pytest.raises(OSError) as exc:
                worker.result(timeout=5)
            assert exc.value.errno == errno.ENOSPC
        assert len(list((queue.directory / "cycles").glob("*.json"))) == int(
            failure == "after_rename"
        )
        rejected = failure in {"full", "unbound"}
        assert buffer.gaps == int(rejected) and buffer.pending == 2 - int(rejected)
        if rejected:
            assert reports[-1]["status"] == "OBSERVATION_GAP"
            assert reports[-1]["reason"] == (
                "BUFFER_FULL" if failure == "full" else "CAPTURE_REJECTED:ValueError"
            )
        assert buffer.persist_one()
        if failure == "restart":
            # Only the first packet made it to disk before we lost the in-memory producer.
            buffer = Slot2PaperDdoBuffer(queue, capacity=2)
        while buffer.pending:
            assert buffer.persist_one()
        assert buffer.persist_one() is None
        recovered = Slot2PaperDdoHandoff(queue.root, queue.profile_digest)
        lost = rejected or failure == "restart"
        assert recovered.missing_decisions() == ([reports[-1]["decision"]] if lost else [])
        done = recovered.drain()
        assert [x["decision"] for x in done] == [r["decision"] for r in reports[: 1 if lost else 2]]
        assert recovered.drain() == [] and confirmation.read_bytes() == receipt
        if failure != "restart":
            restored = AppendOnlyDdoLedgerV0(queue.ledger_path).read_all()
            assert [dict(r) for r in restored[-len(records) :]] == records

    monkeypatch.setattr(scenario, "verify_scope_gap", probe)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-short"
    )


def test_paper_observer_cannot_write_into_another_slot_or_session(tmp_path):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_ddo_learning_capture_join_v1 import (
        paper_ddo_writer_scope_v1,
    )

    own = tmp_path / "session-A" / "LANE_2" / "ddo.jsonl"
    observer = ddo.Slot2PaperObserverV1(own)
    bind = core.build_productive_ddo_capture_binding_v1
    with paper_ddo_writer_scope_v1(observer):
        capture = bind(ledger_path=own)
        assert capture is observer.capture and capture.ledger_path is None
        for other in (
            tmp_path / "session-B" / "LANE_2" / own.name,
            tmp_path / "session-A" / "LANE_5" / own.name,
            own.with_name("other.jsonl"),
        ):
            foreign = bind(ledger_path=other)
            assert foreign is not capture and foreign.ledger_path is None
    assert bind(ledger_path=own).ledger_path == own
    assert not list(tmp_path.iterdir())


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("side, fault", [("long", "stall"), ("short", "stall"), ("short", "full")])
def test_regular_driver_books_while_ddo_is_stalled(tmp_path, monkeypatch, capsys, side, fault):
    import errno
    from threading import Event, current_thread

    exercise = scenario.verify_scope_gap
    writing, release = Event(), Event()
    store = ddo.Slot2PaperDdoHandoff._store
    step = scenario.paper.ZkpPaperContinuationV1.step_v1
    decisions = []
    workers = []
    exports = []
    export = core.run_productive_ddo_capture_to_offline_export_handoff_v1

    def check_export(request):
        result = export(request)
        if request.ddo_capture_binding.ledger_path is None:
            exports.append(result)
            assert not result.ok and result.fail_closed
            assert result.reason_codes == ("CAPTURE_LEDGER_UNBOUND",)
            assert result.learning_state_record_ref is result.learning_evidence_record_id is None
            assert result.handoff_artifact_path is None
        return result

    def store_slowly(queue, packet):
        workers.append(current_thread())
        writing.set()
        if not release.wait(10):
            raise TimeoutError("writer held up Paper")
        if fault == "full":
            raise OSError(errno.ENOSPC, "simulated DDO failure")
        return store(queue, packet)

    def verify(host, market, **kwargs):
        result = step(host, market, **kwargs)
        if result["status"] in {"WAIT", "NET_REVERSAL_BOOKED"}:
            decisions.append(result["decision_id"])
            assert writing.wait(5)
            assert all(worker is not current_thread() for worker in workers)
            assert not (host.root / "slot2-ddo" / "receipts").exists()
            if result["status"] == "NET_REVERSAL_BOOKED":
                (confirmation,) = (host.root / "confirmations").glob("*.json")
                assert json.loads(confirmation.read_bytes())["decision_id"] == decisions[-1]
                release.set()
        return result

    def probe(root, start, capture, patch, direction):
        patch.setattr(core, "run_productive_ddo_capture_to_offline_export_handoff_v1", check_export)
        patch.setattr(ddo.Slot2PaperDdoHandoff, "_store", store_slowly)
        patch.setattr(scenario.paper.ZkpPaperContinuationV1, "step_v1", verify)
        exercise(root, start, capture, patch, direction)
        assert release.is_set() and len(decisions) == len(exports) == 2
        assert workers and not any(w.is_alive() for w in workers)
        folder = root / "slot2-ddo"
        status = json.loads((folder / "status.json").read_bytes())
        assert status["authority"] == "NONE"
        ctx = status["context"]
        assert (ctx["session"], ctx["instrument"], ctx["lane"]) == (
            root.name,
            "AKE-USDT-SWAP",
            "LANE_2",
        )
        if fault == "full":
            assert status["status"] == "DDO_INCOMPLETE" and status["pending"] == 2
            assert status["missing_packets"] == sorted(decisions)
            assert not list((folder / "receipts").glob("*.json"))
            return
        assert status["status"] == "DDO_VERIFIED" and not status["missing_packets"]
        batches = [
            json.loads(p.read_bytes())["batch"] for p in sorted((folder / "cycles").glob("*.json"))
        ]
        assert [b["decision"] for b in batches] == decisions
        assert all(b["context"] == ctx and b["records"] for b in batches)
        assert [b["switched"] for b in batches] == [False, True]
        assert batches[0]["episode"] == batches[1]["episode"]
        queue = ddo.Slot2PaperDdoHandoff(root, ctx["profile"])
        ledger = AppendOnlyDdoLedgerV0(queue.ledger_path)
        expected = [r for b in batches for r in b["records"]]
        assert [dict(r) for r in ledger.read_all()[-len(expected) :]] == expected
        assert len(list((folder / "receipts").glob("*.json"))) == 2 and queue.drain() == []
        file = next((folder / "cycles").glob("*.json"))
        saved = file.read_bytes()
        original_ledger = queue.ledger_path.read_bytes()
        try:
            for field, foreign in (
                ("session", "other"),
                ("instrument", "ETH-USDT-SWAP"),
                ("lane", "LANE_5"),
            ):
                data = json.loads(saved)
                data["batch"]["context"][field] = foreign
                data["digest"] = ddo.canonical_digest_v1(data["batch"])
                file.write_text(json.dumps(data))
                with pytest.raises(ValueError, match="SLOT2_DDO_BATCH_MISMATCH"):
                    queue.drain()
                assert queue.ledger_path.read_bytes() == original_ledger
        finally:
            file.write_bytes(saved)

    monkeypatch.setattr(scenario, "verify_scope_gap", probe)
    scenario.test_slot2_alone_from_published_n5_through_paper_host(
        tmp_path, monkeypatch, capsys, "funding-gap-" + side
    )
