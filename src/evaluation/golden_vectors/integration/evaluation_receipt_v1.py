"""Durable exact GVEF result receipts and original numerical-owner evidence bytes."""

from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass, asdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
from .domain_result_binding_v1 import EvaluationBindingError, exact_bytes_v1, binding_digest_v1


@dataclass(frozen=True)
class EvaluationReceiptV1:
    schema_version: str
    plan_id: str
    domain: str
    legacy_bundle_digest: str | None
    complete_result_binding_digest: str
    permitted_claim: str


def evaluation_receipt_binding_v1(body):
    original = {k: v for k, v in body.items() if k != "evaluation_receipt"}
    record = body.get("record") or {}
    bundle = record.get("evidence_bundle") or {}
    return asdict(
        EvaluationReceiptV1(
            "evaluation_receipt.v1",
            body["plan_id"],
            body["requirement"]["domain"],
            bundle.get("evidence_digest"),
            binding_digest_v1("complete_domain_result.v1", original),
            "EXPLICIT_REPLAY_CONTRACTS_ONLY",
        )
    )


_RECEIPT_KINDS = frozenset(
    {
        "domain",
        "system",
        "offline_pair",
        "offline_pair_panel",
        "offline_selection_window",
        "ada_double_play_window",
    }
)


class EvaluationReceiptArchiveV1:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def safe_path_v1(self, relative):
        relative = Path(relative)
        if relative.is_absolute() or ".." in relative.parts:
            raise EvaluationBindingError("RECEIPT_RELATIVE_PATH_REQUIRED")
        path = self.root / relative
        for part in (path, *path.parents):
            if part == self.root:
                break
            if part.is_symlink():
                raise EvaluationBindingError("RECEIPT_SYMLINK_FORBIDDEN")
        return path

    def publish_v1(self, path: Path, value):
        if path.is_absolute() or ".." in path.parts:
            raise EvaluationBindingError("RECEIPT_RELATIVE_PATH_REQUIRED")
        raw = exact_bytes_v1(value)
        path = self.safe_path_v1(path)
        if path.is_symlink():
            raise EvaluationBindingError("RECEIPT_SYMLINK_FORBIDDEN")
        if path.exists():
            if path.read_bytes() != raw:
                raise EvaluationBindingError("IMMUTABLE_EVALUATION_RECEIPT_CONFLICT")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                if path.read_bytes() != raw:
                    raise EvaluationBindingError("IMMUTABLE_EVALUATION_RECEIPT_CONFLICT")
            for parent in (path.parent, *path.parent.parents):
                handle = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(handle)
                finally:
                    os.close(handle)
        finally:
            os.unlink(tmp)

    def append_v1(self, kind, body):
        if kind not in _RECEIPT_KINDS:
            raise EvaluationBindingError("UNKNOWN_RECEIPT_KIND")
        ident = binding_digest_v1(kind, body)
        self.publish_v1(
            Path("records") / kind / (ident + ".json"),
            {"kind": kind, "digest": ident, "body": body},
        )
        return ident

    def get_v1(self, kind, ident):
        if kind not in _RECEIPT_KINDS:
            raise EvaluationBindingError("UNKNOWN_RECEIPT_KIND")
        if (
            not isinstance(ident, str)
            or len(ident) != 64
            or any(c not in "0123456789abcdef" for c in ident)
        ):
            raise EvaluationBindingError("RECEIPT_CONTENT_ADDRESS_REQUIRED")
        path = self.safe_path_v1(Path("records") / kind / (ident + ".json"))
        if path.is_symlink():
            raise EvaluationBindingError("RECEIPT_SYMLINK_FORBIDDEN")
        row = json.loads(path.read_bytes())
        if (
            set(row) != {"kind", "digest", "body"}
            or row["kind"] != kind
            or row["digest"] != ident
            or binding_digest_v1(kind, row["body"]) != ident
        ):
            raise EvaluationBindingError("FULL_RESULT_RECEIPT_DIGEST_MISMATCH")
        return row["body"]

    @contextmanager
    def lease_v1(self):
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.root / ".fanout.lock"
        if p.is_symlink():
            raise EvaluationBindingError("RECEIPT_SYMLINK_FORBIDDEN")
        with p.open("a+b") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise EvaluationBindingError("EVALUATION_ARCHIVE_WRITER_BUSY") from exc
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def retain_original_bytes_v1(self, raw):
        digest = hashlib.sha256(raw).hexdigest()
        # Encoding is lossless; the original JSON byte sequence has its own SHA,
        # separate from new receipt JSON and every historical GVEF digest.
        import base64

        self.publish_v1(
            Path("numeric") / (digest + ".json"),
            {"sha256": digest, "base64": base64.b64encode(raw).decode()},
        )
        return digest

    def numeric_bytes_v1(self, digest):
        import base64

        path = self.safe_path_v1(Path("numeric") / (digest + ".json"))
        if (
            len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
            or path.is_symlink()
        ):
            raise EvaluationBindingError("NUMERIC_CONTENT_ADDRESS_INVALID")
        row = json.loads(path.read_bytes())
        raw = base64.b64decode(row["base64"], validate=True)
        if row["sha256"] != digest or hashlib.sha256(raw).hexdigest() != digest:
            raise EvaluationBindingError("NUMERIC_ARCHIVE_BYTES_CHANGED")
        return raw


def retain_native_research_packet_v1(
    archive: EvaluationReceiptArchiveV1, *, owner_root: Path, artifact_id: str
):
    from src.experiments.canonical_native_research_session_v1 import (
        NativeResearchExecutionArchiveV1,
    )

    owner = NativeResearchExecutionArchiveV1(owner_root)
    executed = owner.get(artifact_id)
    raw = (owner.root / (artifact_id + ".json")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != artifact_id:
        raise EvaluationBindingError("ORIGINAL_NUMERIC_PACKET_CHANGED")
    retained = archive.retain_original_bytes_v1(raw)
    return {
        "owner": "NativeResearchExecutionArchiveV1",
        "original_locator": str(owner.root / (artifact_id + ".json")),
        "original_artifact_id": artifact_id,
        "original_bytes_sha256": retained,
        "experiment_id": executed.next_meta_input.research_loop_record["selected_experiment_id"],
        "measurement_receipt_digest": json.loads(raw)["measurement_receipt"]["content_digest"],
    }


def validate_numeric_packet_v1(archive: EvaluationReceiptArchiveV1, ref):
    from src.experiments.canonical_search_candidate_research_execution_v1 import (
        read_research_execution_gvef_reference_v1,
    )
    from src.experiments.canonical_native_research_session_v1 import _validate_measurement

    raw = archive.numeric_bytes_v1(ref["original_bytes_sha256"])
    if ref["owner"] == "MiOfflineDurableEvidenceStoreV1":
        from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.mi_offline_durable_evidence_record_v1 import (
            validate_mi_offline_durable_evidence_record_v1,
        )

        packet = validate_mi_offline_durable_evidence_record_v1(json.loads(raw))
        if (
            packet["durable_evidence_id"] != ref["original_artifact_id"]
            or packet["content_digest"] != ref["record_content_digest"]
        ):
            raise EvaluationBindingError("NUMERIC_OWNER_IDENTITY_MISMATCH")
        return dict(packet["calibration_evidence"]["calibration_result"])
    if (
        ref["owner"] != "NativeResearchExecutionArchiveV1"
        or hashlib.sha256(raw).hexdigest() != ref["original_artifact_id"]
    ):
        raise EvaluationBindingError("UNSUPPORTED_OR_CHANGED_NUMERIC_OWNER")
    packet = json.loads(raw)
    if packet["schema_version"] != "native_research_execution_archive_packet_v1":
        raise EvaluationBindingError("NUMERIC_OWNER_SCHEMA_MISMATCH")
    executed = read_research_execution_gvef_reference_v1(
        packet["gvef_reference"], artifact_bytes=packet["execution_utf8"].encode()
    )
    _validate_measurement(packet["measurement_receipt"], executed)
    if (
        ref["measurement_receipt_digest"] != packet["measurement_receipt"]["content_digest"]
        or ref["experiment_id"]
        != executed.next_meta_input.research_loop_record["selected_experiment_id"]
    ):
        raise EvaluationBindingError("NUMERIC_OWNER_IDENTITY_MISMATCH")
    return packet["measurement_receipt"]


def retain_mi_packet_v1(archive, *, owner_root, durable_evidence_id):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.mi_offline_durable_evidence_store_v1 import (
        MiOfflineDurableEvidenceStoreV1,
    )

    owner = MiOfflineDurableEvidenceStoreV1(owner_root)
    record = owner.get(durable_evidence_id)
    path = owner._record_path(durable_evidence_id)
    ref = {
        "owner": "MiOfflineDurableEvidenceStoreV1",
        "original_locator": str(path.resolve()),
        "original_artifact_id": durable_evidence_id,
        "original_bytes_sha256": archive.retain_original_bytes_v1(path.read_bytes()),
        "record_content_digest": record["content_digest"],
    }
    validate_numeric_packet_v1(archive, ref)
    return ref


def assess_economic_quality_v1(request):
    # No current owner establishes an independent natural economic comparison
    # with complete costs/funding/uncertainty. Caller labels cannot certify it.
    required = (
        "independent_comparison",
        "independent_market_data",
        "costs",
        "funding",
        "horizon",
        "uncertainty",
        "target_metric",
    )
    reasons = ["MISSING_" + k.upper() for k in required if not request.get(k)]
    reasons.append("ECONOMIC_QUALITY_CONTRACT_NOT_RATIFIED")
    return {
        "status": "BLOCKED",
        "reasons": reasons,
        "requested_claim": request.get("claim"),
        "profitability_established": False,
        "natural_learning_usefulness_established": False,
    }


def _require_cost_value(fields, key, *, signed=False):
    from math import isfinite

    value = fields.get(key) if isinstance(fields, dict) else None
    if type(value) not in (int, float) or not isfinite(value) or (not signed and value < 0):
        raise EvaluationBindingError(f"MODELED_PAIR_COST_BASIS_INVALID:{key}")
    return value


def _validate_arm_pnl_units(arm, equity_usdt):
    from math import isfinite

    amount = arm.get("net_pnl_usdt")
    fraction = arm.get("net_return_fraction")
    if (
        not all(type(v) in (int, float) and isfinite(v) for v in (amount, fraction, equity_usdt))
        or equity_usdt <= 0
        # The producer stores this same binary float quotient, including its sign.
        or amount / equity_usdt != fraction
    ):
        raise EvaluationBindingError("MODELED_PAIR_PNL_UNIT_MISMATCH")


def offline_pair_assessment_v1(archive, result, known_at):
    """Qualify one reproduced modeled comparison, independently of the system verdict."""
    from datetime import datetime
    from math import isclose, isfinite

    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1

    # Paired economics stores its immutable plan beside the comparison, before measurement.
    # Resolve it from the caller's run archive, never from a locator in the report.
    if archive.root.parts[-2:] != ("gvef", "evidence"):
        raise EvaluationBindingError("MODELED_PAIR_RUN_ARCHIVE_REQUIRED")
    run = EvaluationReceiptArchiveV1(archive.root.parent.parent)
    plan = read_v1(run.safe_path_v1("economic-plan.json"))
    if (
        digest_v1(plan) != result["plan_digest"]
        or plan["receipt_id"] != result["receipt_id"]
        or any(
            result["arms"][role]["original_artifact_id"] != plan[role]
            for role in ("reference", "candidate")
        )
    ):
        raise EvaluationBindingError("MODELED_PAIR_GENERATION_MISMATCH")
    system = archive.get_v1("system", result["receipt_id"])
    domain = archive.get_v1("domain", system["domains"]["self_learning"]["receipt_id"])
    claim = "RETROSPECTIVE_MODELED_NET_PNL_ON_ONE_HELD_OUT_WINDOW"
    if (
        result["contract"] != "independent_learning_paired_economics.v1"
        or result["status"] != "COMPARED"
        or result["claim"] != claim
        or result["authority"] != "NONE"
        or system["plan"]["change_id"]
        != "offline-ddo-research:" + result["research_request_digest"]
        or system["mechanism_status"] != "PASS"
        or domain["status"] != "PASS"
        or result["profitability_established"] is not False
        or result["natural_learning_usefulness_established"] is not False
        or datetime.fromisoformat(known_at.replace("Z", "+00:00"))
        < datetime.fromisoformat(result["liquidation_utc"])
    ):
        raise EvaluationBindingError("INCOMPATIBLE_MODELED_PAIR")
    arms = result["arms"]
    terms = result.get("terms")
    fee = _require_cost_value(terms, "fee_bps")
    slippage = _require_cost_value(terms, "slippage_bps")
    spread = _require_cost_value(terms, "half_spread_bps")
    if fee >= 10000 or slippage + spread >= 10000:
        raise EvaluationBindingError("MODELED_PAIR_COST_RATES_OUT_OF_RANGE")
    equity_usdt = terms.get("initial_equity_usdt")
    for role, ref in zip(("reference", "candidate"), domain["numeric_evidence"], strict=True):
        arm = arms[role]
        measured = validate_numeric_packet_v1(archive, ref)
        if (
            arm["original_artifact_id"] != ref["original_artifact_id"]
            or arm["experiment_id"] != ref["experiment_id"]
            or arm["parameters"] != measured["parameters"]
            or result["instrument"] != measured["instrument_id"]
        ):
            raise EvaluationBindingError("MODELED_PAIR_ORIGINAL_MISMATCH")
        for key in ("fees_usdt", "slippage_usdt", "half_spread_cost_usdt"):
            _require_cost_value(arm, key)
        _require_cost_value(arm, "funding_usdt", signed=True)
        _validate_arm_pnl_units(arm, equity_usdt)
    paired = result["paired_difference"]
    delta = paired["candidate_minus_reference_usdt"]
    low, high = paired["paired_hour_bootstrap_95pct_usdt"]
    if not (
        all(map(isfinite, (low, delta, high)))
        and low <= high
        and isclose(
            delta,
            arms["candidate"]["net_pnl_usdt"] - arms["reference"]["net_pnl_usdt"],
            rel_tol=1e-10,
            abs_tol=1e-8,
        )
    ):
        raise EvaluationBindingError("MODELED_PAIR_NUMERIC_MISMATCH")
    return {
        "schema_version": "gvef_offline_pair_assessment.v1",
        "claim": claim,
        "authority": "NONE",
        "known_at": known_at,
        "system_receipt_id": result["receipt_id"],
        "comparison_digest": binding_digest_v1("offline_pair_comparison.v1", result),
        "instrument": result["instrument"],
        "strategy": result["strategy"],
        "first_close_utc": result["first_close_utc"],
        "liquidation_utc": result["liquidation_utc"],
        "reference": arms["reference"]["experiment_id"],
        "candidate": arms["candidate"]["experiment_id"],
        "delta_usdt": delta,
        "within_day_interval_usdt": [low, high],
    }


def offline_pair_panel_totals_v1(rows):
    from math import fsum, isclose, isfinite

    if (
        len(rows) != 3
        or len({r["day_utc"] for r in rows}) != 3
        or len({r["receipt_id"] for r in rows}) != 3
    ):
        raise EvaluationBindingError("THREE_DISTINCT_OFFLINE_PAIR_DAYS_REQUIRED")
    for row in rows:
        if not all(
            isfinite(row[k]) for k in ("candidate_net_usdt", "reference_net_usdt", "delta_usdt")
        ) or not isclose(
            row["delta_usdt"], row["candidate_net_usdt"] - row["reference_net_usdt"], abs_tol=1e-8
        ):
            raise EvaluationBindingError("OFFLINE_PAIR_PANEL_NUMERIC_MISMATCH")
    return {
        "candidate_net_usdt": fsum(r["candidate_net_usdt"] for r in rows),
        "reference_net_usdt": fsum(r["reference_net_usdt"] for r in rows),
        "delta_usdt": fsum(r["delta_usdt"] for r in rows),
        "net_delta_omitting_day_usdt": {
            omit["day_utc"]: fsum(r["delta_usdt"] for r in rows if r["day_utc"] != omit["day_utc"])
            for omit in rows
        },
    }


def offline_pair_panel_assessment_v1(days, assessed_at):
    """Combine three separately replayed UTC windows of one original GVEF pair."""
    from datetime import datetime, timezone, timedelta

    def utc(value):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.utcoffset() != timedelta(0):
            raise EvaluationBindingError("UTC_OFFLINE_PAIR_PANEL_REQUIRED")
        return stamp.astimezone(timezone.utc)

    if len(days) != 3:
        raise EvaluationBindingError("THREE_EXPLICIT_OFFLINE_PAIR_DAYS_REQUIRED")
    common = None
    rows = []
    for receipt, comparison in days:
        day = receipt["body"]
        if (
            receipt["id"] != binding_digest_v1("offline_pair", day)
            or day["comparison_digest"]
            != binding_digest_v1("offline_pair_comparison.v1", comparison)
            or day["claim"] != "RETROSPECTIVE_MODELED_NET_PNL_ON_ONE_HELD_OUT_WINDOW"
            or day["schema_version"] != "gvef_offline_pair_assessment.v1"
            or day["authority"] != "NONE"
            or utc(day["known_at"]) > utc(assessed_at)
        ):
            raise EvaluationBindingError("OFFLINE_PAIR_PANEL_MEMBER_MISMATCH")
        identity = {
            k: day[k]
            for k in ("system_receipt_id", "reference", "candidate", "instrument", "strategy")
        }
        identity["terms"] = comparison["terms"]
        if common is not None and identity != common:
            raise EvaluationBindingError("INCOMPARABLE_OFFLINE_PAIR_PANEL")
        common = identity
        start, end = utc(day["first_close_utc"]), utc(day["liquidation_utc"])
        midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
        if start != midnight + timedelta(minutes=1) or end != midnight + timedelta(minutes=1439):
            raise EvaluationBindingError("FULL_UTC_OFFLINE_PAIR_DAY_REQUIRED")
        rows.append(
            {
                "day_utc": start.date().isoformat(),
                "receipt_id": receipt["id"],
                "known_at": day["known_at"],
                "comparison_digest": day["comparison_digest"],
                "reference_net_usdt": comparison["arms"]["reference"]["net_pnl_usdt"],
                "candidate_net_usdt": comparison["arms"]["candidate"]["net_pnl_usdt"],
                "delta_usdt": day["delta_usdt"],
            }
        )
    rows.sort(key=lambda r: r["day_utc"])
    body = {
        **common,
        "schema_version": "gvef_offline_pair_panel.v1",
        "claim": "RETROSPECTIVE_MODELED_NET_PNL_ON_THREE_DISTINCT_UTC_DAYS",
        "authority": "NONE",
        "known_at": assessed_at,
        "days": rows,
        **offline_pair_panel_totals_v1(rows),
    }
    return {"id": binding_digest_v1("offline_pair_panel", body), "body": body}
