"""01c. Recover one offline admission copy. Never dispatch or acknowledge research."""

from hashlib import sha256
import os
from pathlib import Path

from src.experiments import canonical_research_prepared_execution_v1 as store
from src.experiments.double_play_comparison_lock_v1 import encode, pin, read, sealed
from src.learning import stunde_null_replies_v1 as replies
from src.learning import stunde_null_v1 as start
from src.meta.learning_loop.learning_output_v1 import reject_reserved_learning_target
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

VERSION = "stunde_null_recovery.v1"
INPUTS = ("first-observed.json", "source.json")
OUTPUTS = ("admitted.json", "readback.json", "cursor.json")
LOCKS = (".lock", ".research.lock")


def _require(ok, reason):
    if not ok:
        raise ValueError("RECOVERY_" + reason)


def _workspace(root):
    # A dedicated, caller-provisioned copy, never an actual scheduled session directory.
    _require(root.name == "stunde-null-01c" and root.is_dir(), "WORKSPACE")
    require_nonlive_write_paths_v1(root)
    reject_reserved_learning_target(root, directory=True)
    for path in root.iterdir():
        _require(path.name in INPUTS + OUTPUTS + LOCKS and path.is_file(), "UNEXPECTED_FILE")
    for name in INPUTS:
        _require((root / name).is_file(), "MISSING_ORIGINAL")


def _raw(body):
    return encode(dict(body=body, sha256=store.digest_v1(body)))


def _match(path, body):
    _require(path.is_file() and not path.is_symlink(), "MISSING_FILE")
    _require(path.read_bytes() == _raw(body), "BYTE_CONFLICT")
    _require(encode(store.read_v1(path)) == encode(body), "READBACK")


def _parents(root, report, report_pin, question):
    body = read(report, report_pin)
    _require(
        body["schema"] == replies.VERSION
        and body["case"] == "01b"
        and body["authority"] == "NONE"
        and body["register"] == start.REGISTER
        and question in body["cases"],
        "REPORT",
    )
    case = body["cases"][question]
    q = case["trigger"]
    _require(len(case["trace"]) >= 2, "REQUEST")
    stage, request = case["trace"][:2]
    admission = stage["answer"]
    _require(
        case["authority"] == "NONE"
        and case["disposition"] == "OPEN"
        and case["first"] == "REQUEST"
        and request["stage"] == "REQUEST"
        and request["status"] == "MISSING"
        and request["answer"] is None
        and q["kind"] == "RESEARCH"
        and case["question"] == question == replies.question_id(q)
        and stage["stage"] == "ADMISSION"
        and stage["status"] == "READ"
        and admission["stage"] == "ADMISSION"
        and admission["question"] == question
        and admission["readable"] is True
        and admission["origin"] == q["origin"]
        and pin(q["origin"])
        and pin(q["selection"]),
        "NOT_OPEN_ADMISSION",
    )
    source = root / INPUTS[1]
    packet = store.read_v1(source)
    _match(source, packet)
    _require(sha256(_raw(packet)).hexdigest() == admission["proof"], "SOURCE")
    binding = packet["binding"]
    _match(root / INPUTS[0], binding)
    evidence = packet["learning_evidence"]
    provenance = evidence["outcome_evidence_provenance"]
    accepted = packet["optimization_admission"]
    _require(
        packet["schema"] == "scheduled_offline_learning.v1"
        and packet["authority"] == binding["authority"] == "NONE"
        and binding["session"] == q["session"]
        and binding["initial_selection"] == q["selection"]
        and binding["native"] == q["native"] == provenance["venue_native_id"]
        and binding["instrument"] == provenance["instrument_id"]
        and binding["decision"]
        == evidence["decision_event_ref"]
        == provenance["decision_event_ref"]
        and binding["source_digest"] == provenance["lineage_digest"]
        and binding["provenance"] == provenance["provenance_digest"]
        and binding["observed_at"] == provenance["evaluation_timestamp_utc"]
        and accepted["learning_evidence_digest"] == evidence["content_hash"] == q["origin"]
        and accepted["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT"
        and accepted["external_effect_authorized"] is False
        and accepted["optimization_productive_authority"] == "NONE"
        and accepted["promotion_authority"] == "NONE"
        and accepted["runtime_authority_impact"] == "NONE",
        "BINDING",
    )
    identity = dict(
        schema=VERSION,
        authority="NONE",
        register=start.REGISTER,
        report=report_pin,
        question=question,
        origin=q["origin"],
        selection=q["selection"],
        session=q["session"],
        observation=sha256(_raw(binding)).hexdigest(),
        source=admission["proof"],
    )
    receipt = dict(identity, stage="COPY_READBACK")
    cursor = dict(identity, stage="COPY_CONFIRMED", receipt=sha256(_raw(receipt)).hexdigest())
    return packet, receipt, cursor


def _confirm(path, body):
    # An equal retry in publish_v1 may have returned before any directory sync.
    _match(path, body)
    with path.open("rb") as stream:
        os.fsync(stream.fileno())
    for directory in (path.parent, *path.parent.parents):
        store._sync_dir(directory)
    _match(path, body)


def recover(root: Path, report, *, report_pin, question):
    """Retry under both leases. Only the verified return value confirms the copy.

    Supply a private workspace with two immutable input copies and an independently
    pinned 01b result. An exception leaves confirmation unknown. Recheck all stages
    on the next attempt, including an already visible cursor.
    """
    _workspace(root)
    with exclusive_v1(root / LOCKS[0]), exclusive_v1(root / LOCKS[1]):
        _workspace(root)
        packet, receipt, cursor = _parents(root, report, report_pin, question)
        records = list(zip(OUTPUTS, (packet, receipt, cursor), strict=True))
        # Never repair holes or overwrite conflicting successors.
        missing = False
        for name, value in records:
            path = root / name
            if path.exists():
                _require(not missing, "BROKEN_PREFIX")
                _match(path, value)
            else:
                missing = True
        for index, (name, value) in enumerate(records):
            _match(root / INPUTS[0], packet["binding"])
            _match(root / INPUTS[1], packet)
            for previous, expected in records[:index]:
                _match(root / previous, expected)
            path = root / name
            store.publish_v1(path, value)
            _confirm(path, value)
        # A visible cursor alone is never a commit certificate.
        _match(root / INPUTS[0], packet["binding"])
        _match(root / INPUTS[1], packet)
        for name, value in records:
            _match(root / name, value)
        return sealed(cursor)


def project(raw, result, *, result_pin):
    """Attach the offline check only to its first-case paths, never a business effect."""
    cursor = read(result, result_pin)
    _require(
        cursor["schema"] == VERSION
        and cursor["authority"] == "NONE"
        and cursor["register"] == start.REGISTER
        and cursor["stage"] == "COPY_CONFIRMED"
        and all(
            pin(cursor[k])
            for k in (
                "report",
                "question",
                "origin",
                "selection",
                "observation",
                "source",
                "receipt",
            )
        ),
        "CURSOR",
    )
    receipt = dict(cursor, stage="COPY_READBACK")
    del receipt["receipt"]
    _require(sha256(_raw(receipt)).hexdigest() == cursor["receipt"], "RECEIPT")
    return {
        key: dict(route, check=result_pin if route["first_case"] == "01c" else None)
        for key, route in start.routes(raw).items()
    }
