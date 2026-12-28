"""Offline copies only. Never invoke a job, scheduler, research or trading consumer."""

import errno
from hashlib import sha256
import os

import pytest

from src.learning import stunde_null_recovery_v1 as c
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    OutcomeRetentionError,
)


@pytest.fixture
def copy(tmp_path):
    root = tmp_path.resolve() / "stunde-null-01c"
    root.mkdir()
    h = c.store.digest_v1
    binding = dict(
        authority="NONE",
        session="scheduled-123-s4",
        initial_selection=h("pick"),
        native="GALA-USDT-SWAP",
        instrument="GALA",
        decision="observe",
        source_digest=h("source"),
        provenance=h("origin"),
        observed_at="2026-12-25T01:00:00Z",
    )
    packet = dict(
        schema="scheduled_offline_learning.v1",
        binding=binding,
        authority="NONE",
        learning_evidence=dict(
            content_hash=h("learning"),
            decision_event_ref="observe",
            outcome_evidence_provenance=dict(
                instrument_id="GALA",
                venue_native_id=binding["native"],
                decision_event_ref="observe",
                lineage_digest=h("source"),
                provenance_digest=h("origin"),
                evaluation_timestamp_utc=binding["observed_at"],
            ),
        ),
        optimization_admission=dict(
            learning_evidence_digest=h("learning"),
            status="ACCEPTED_OFFLINE_RESEARCH_INPUT",
            external_effect_authorized=False,
            optimization_productive_authority="NONE",
            promotion_authority="NONE",
            runtime_authority_impact="NONE",
        ),
    )
    c.store.publish_v1(root / "first-observed.json", binding)
    c.store.publish_v1(root / "source.json", packet)
    trigger = dict(
        kind="RESEARCH",
        native=binding["native"],
        session=binding["session"],
        origin=h("learning"),
        selection=h("pick"),
    )
    key = c.replies.question_id(trigger)
    answer = dict(
        question=key,
        stage="ADMISSION",
        origin=h("learning"),
        readable=True,
        proof=sha256((root / "source.json").read_bytes()).hexdigest(),
    )
    case = dict(
        question=key,
        trigger=trigger,
        authority="NONE",
        first="REQUEST",
        disposition="OPEN",
        trace=[
            dict(answer=answer, status="READ", stage="ADMISSION"),
            dict(answer=None, status="MISSING", stage="REQUEST"),
        ],
    )
    report = c.sealed(
        dict(
            schema=c.replies.VERSION,
            case="01b",
            authority="NONE",
            register=c.start.REGISTER,
            cases={key: case},
        )
    )
    return root, dict(report=report, question=key, report_pin=report["sha256"])


def snapshot(root):
    return {p.name: (p.stat().st_ino, p.read_bytes()) for p in root.glob("*.json")}


def test_one_copy_never_answers_request(copy):
    root, args = copy
    first = c.recover(root, **args)
    files = snapshot(root)
    assert first["body"]["authority"] == "NONE"
    assert first["body"]["stage"] == "COPY_CONFIRMED"
    assert first["body"] == c.store.read_v1(root / "cursor.json")
    assert set(files) == set(c.INPUTS + c.OUTPUTS)
    assert files["source.json"][1] == files["admitted.json"][1]
    assert c.recover(root, **args) == first
    assert files == snapshot(root)
    assert args["report"]["body"]["cases"][args["question"]]["first"] == "REQUEST"
    assert not (root / "research").exists()


@pytest.mark.parametrize("name", c.LOCKS)
def test_busy(copy, name):
    root, args = copy
    before = snapshot(root)
    with (
        c.exclusive_v1(root / name),
        pytest.raises(OutcomeRetentionError, match="RETENTION_WRITER_BUSY"),
    ):
        c.recover(root, **args)
    assert before == snapshot(root)
    assert c.recover(root, **args)["body"]["stage"] == "COPY_CONFIRMED"


@pytest.mark.parametrize("name", c.INPUTS + c.OUTPUTS)
@pytest.mark.parametrize("delete", [False, True])
def test_changed_or_missing_predecessor(copy, name, delete):
    root, args = copy
    first = c.recover(root, **args)
    path = root / name
    if delete:
        path.unlink()
    else:
        path.write_bytes(b"")
    if name == "cursor.json" and delete:
        # A missing last receipt can only be retried from both originals and a matching prefix.
        assert c.recover(root, **args) == first
    else:
        before = snapshot(root)
        with pytest.raises(ValueError):
            c.recover(root, **args)
        assert before == snapshot(root)


@pytest.mark.parametrize(
    "bad", ["question", "report_pin", "proof", "closed", "origin", "authority"]
)
def test_foreign_or_closed(copy, bad):
    root, args = copy
    case = args["report"]["body"]["cases"][args["question"]]
    if bad in ("question", "report_pin"):
        args[bad] = "b" * 64
    else:
        if bad == "closed":
            case["first"] = None
        elif bad == "authority":
            case["authority"] = "OTHER"
        else:
            case["trace"][0]["answer"][bad] = "b" * 64
        args["report"] = c.sealed(args["report"]["body"])
        args["report_pin"] = args["report"]["sha256"]
    with pytest.raises(ValueError):
        c.recover(root, **args)
    assert set(snapshot(root)) == set(c.INPUTS)


@pytest.mark.parametrize("name", c.OUTPUTS)
def test_after_link_retries_sync_before_successor(copy, name, monkeypatch):
    root, args = copy
    real = c.store._sync_dir
    index = c.OUTPUTS.index(name)
    calls = []

    def fail(directory):
        if (root / name).exists() and directory == root:
            calls.append(directory)
            raise OSError(errno.ENOSPC, "after link")
        real(directory)

    with monkeypatch.context() as patch:
        patch.setattr(c.store, "_sync_dir", fail)
        for _ in range(2):
            with pytest.raises(OSError) as exc:
                c.recover(root, **args)
            assert exc.value.errno == errno.ENOSPC
            assert set(snapshot(root)) == set(c.INPUTS + c.OUTPUTS[: index + 1])
    assert calls == [root, root]
    prefix = snapshot(root)
    result = c.recover(root, **args)
    assert result["body"]["stage"] == "COPY_CONFIRMED"
    assert prefix.items() <= snapshot(root).items()


def test_no_space_before_link(copy, monkeypatch):
    root, args = copy

    def fail(fd):
        raise OSError(errno.ENOSPC, "before link")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail)
        with pytest.raises(OSError) as exc:
            c.recover(root, **args)
        assert exc.value.errno == errno.ENOSPC
    assert set(snapshot(root)) == set(c.INPUTS)
    c.recover(root, **args)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "reserved", "foreign", "root"])
def test_separation(copy, kind, monkeypatch):
    root, args = copy
    target = root / "cursor.json"
    if kind == "symlink":
        target.symlink_to(root / "source.json")
    elif kind == "hardlink":
        os.link(root / "source.json", target)
    elif kind == "reserved":
        from src.ops.gates.risk_gate import KILL_SWITCH_STATE_PATH_ENV_VARS

        monkeypatch.setenv(next(iter(KILL_SWITCH_STATE_PATH_ENV_VARS)), str(target))
    elif kind == "foreign":
        (root / "research").mkdir()
    else:
        root = root.rename(root.with_name("scheduled-123-s4"))
    before = snapshot(root)
    with pytest.raises(ValueError):
        c.recover(root, **args)
    assert before == snapshot(root)
    assert not (root / ".lock").exists()


def test_projection_rejects_unsealed_input_and_wrong_receipt(copy):
    root, args = copy
    result = c.recover(root, **args)
    with pytest.raises(ValueError, match="STUNDE_NULL_REGISTER"):
        c.project(b"changed", result, result_pin=result["sha256"])
    changed = c.sealed(dict(result["body"], receipt="0" * 64))
    with pytest.raises(ValueError, match="RECOVERY_RECEIPT"):
        c.project(b"", changed, result_pin=changed["sha256"])


def test_changed_bytes_even_with_same_body(copy):
    root, args = copy
    c.recover(root, **args)
    path = root / "readback.json"
    path.write_bytes(path.read_bytes() + b"\n")
    before = snapshot(root)
    with pytest.raises(ValueError, match="RECOVERY_BYTE_CONFLICT"):
        c.recover(root, **args)
    assert snapshot(root) == before


def test_lost_original_after_cursor_link(copy, monkeypatch):
    root, args = copy
    confirm = c._confirm

    def interrupt(path, body):
        confirm(path, body)
        if path.name == "cursor.json":
            (root / "source.json").unlink()

    monkeypatch.setattr(c, "_confirm", interrupt)
    with pytest.raises(ValueError, match="RECOVERY_MISSING_FILE"):
        c.recover(root, **args)
    assert (root / "cursor.json").exists()
    with pytest.raises(ValueError, match="RECOVERY_MISSING_ORIGINAL"):
        c.recover(root, **args)


def test_wrong_binding_and_inconsistent_request(copy):
    root, args = copy
    answer = args["report"]["body"]["cases"][args["question"]]["trace"][1]
    answer["status"] = "READ"
    altered = c.sealed(args["report"]["body"])
    with pytest.raises(ValueError, match="NOT_OPEN_ADMISSION"):
        c.recover(root, altered, report_pin=altered["sha256"], question=args["question"])
    answer["status"] = "MISSING"
    path = root / "first-observed.json"
    path.unlink()
    c.store.publish_v1(path, dict(native="OTHER"))
    with pytest.raises(ValueError, match="BYTE_CONFLICT"):
        c.recover(root, **args)
    assert not (root / "admitted.json").exists()
