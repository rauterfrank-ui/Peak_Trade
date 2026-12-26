"""Productive session-preregistration producer (non-fixture, immutable artifact)."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.candidate_observation_v1 import (
    CANDIDATE_COMPONENT_PREFIX,
)

from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (  # noqa: E501
    CANONICAL_HOST,
    CANONICAL_INSTRUMENT_ID,
    DEFAULT_MAX_SESSION_DURATION_SECONDS,
    DEFAULT_PLANNED_DURATION_SECONDS,
    DURATION_CLASS_NONCANONICAL,
    HOST_ALLOWLIST,
    I17_CANONICAL_DURATION_SECONDS,
    I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE,
    I17_EXTENDED_SOAK_DURATION_SECONDS,
    ISSUANCE_MANIFEST_SCHEMA,
    MARKET_TYPE_FUTURES,
    NETWORK_SCOPE,
    PRODUCER_FAMILY,
    PRODUCTIVE_CODE_IDENTITY,
    PRODUCTIVE_DURATION_BLOCKER,
    REQUIRED_MODE,
    SCHEMA_VERSION,
    SESSION_EXECUTION_SCOPE,
    STRATEGY_COMPONENT_IDENTITIES,
    STRATEGY_PORTFOLIO_ID,
    VENUE_OKX,
    WALLCLOCK_CODE_IDENTITY,
    WALLCLOCK_CONFIG_IDENTITY,
    classify_productive_planned_duration_v1,
    productive_duration_requires_test_only_flag_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.confirm_token_v1 import (
    assert_no_plaintext_token_fields,
    compute_confirm_token_binding_sha256,
    fingerprint_confirm_token,
    sha256_text,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ETH_I17,
    require_i17_shadow_instrument_v1,
    ranked_shadow_scope_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.constants_v1 import (
    CAPABILITY_ID as GO_CAPABILITY_ID,
    PREREGISTRATION_SCHEMA_VERSION,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    SessionPreregistrationContractV1,
    parse_preregistration_contract_v1,
    validate_preregistration_contract_v1,
)


RESTART_COMPONENT_PREFIX = "shadow-slot4-restart-v1:"


def _prepared_slot4():
    from src.ops.ranked_shadow_slot4_scope_recovery_v1 import prepared_position

    bound = ranked_shadow_scope_v1()
    if bound and prepared_position(bound.assignment):
        bound.check_generation()
        if bound.session == bound.assignment.prepared_slot4_session:
            return bound
    return None


def _restart_instrument(native):
    if ranked_shadow_scope_v1() is not None:
        bound = _prepared_slot4()
        return bound is not None and bound.instrument.native_id == native
    return native in ("PIEVERSE-USDT-SWAP", "CSOPSKHYNIX2L-USDT-SWAP")


def _restart_assignment(post, session, revision):
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_component_v1,
    )

    bound = _prepared_slot4()
    if bound is None:
        return ranked_shadow_scope_v1() is None and post.instrument_allowlist in (
            ("PIEVERSE-USDT-SWAP",),
            ("CSOPSKHYNIX2L-USDT-SWAP",),
        )
    return (
        bound.session == session
        and bound.revision == revision
        and post.instrument_allowlist == (bound.instrument.native_id,)
        and ranked_shadow_component_v1(post.session_id, revision, bound.assignment.reference())
        in post.strategy_component_identities
    )


def read_shadow_restart_grant(path, *, session, repository_sha, now):
    """Read the separate, unconsumed successor grant and its issuer-bound scope."""
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_artifact_v2 import (
        parse_authorization_artifact_v2,
        validate_authorization_artifact_v2,
    )
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
        parse_operator_go_contract_v1,
        validate_operator_go_contract_v1,
    )

    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.revocation_registry_v1 import (
        assert_authorization_consumable_v1,
    )

    grant = parse_authorization_artifact_v2(json.loads(path.read_bytes()))
    post = parse_preregistration_contract_v1(
        json.loads((path.parent / "preregistration.json").read_bytes())
    )
    go = parse_operator_go_contract_v1(json.loads((path.parent / "operator_go.json").read_bytes()))
    checks = (
        assert_authorization_consumable_v1(
            evidence_root=Path(post.evidence_root),
            authorization_id=grant.authorization_id,
            authorization_digest=grant.integrity_digest,
            declared_state=grant.state.value,
            preregistration_id=grant.preregistration_id,
            preregistration_digest=grant.preregistration_digest,
            capability=grant.capability,
            repository_sha=grant.repository_sha,
            expected_repository_sha=repository_sha,
            expected_preregistration_id=post.session_id,
            expected_preregistration_digest=post.scope_digest(),
        ),
        validate_preregistration_contract_v1(
            post, now_unix=now, expected_repository_sha=repository_sha
        ),
        validate_operator_go_contract_v1(
            go, prereg=post, now_unix=now, expected_repository_sha=repository_sha
        ),
        validate_authorization_artifact_v2(
            grant,
            expected_repository_sha=repository_sha,
            expected_preregistration_id=post.session_id,
            expected_preregistration_digest=post.scope_digest(),
            now_unix=now,
        ),
    )
    if (
        not all(item.ok for item in checks)
        or not go.session_execution_authorized
        or not go.network_authorized
        or post.fixture_non_authoritative
        or go.fixture_non_authoritative
        or not _restart_assignment(post, session, repository_sha)
        or post.session_id == session
        or grant.confirm_token_binding_sha256 != post.confirm_token_binding_sha256
        or not grant.single_use
        or not grant.no_implicit_resume
        or grant.confirm_token_digest != post.confirm_token_hash_reference
        or any(c.startswith(RESTART_COMPONENT_PREFIX) for c in post.strategy_component_identities)
    ):
        raise ValueError("SHADOW_RESTART_AUTHORIZATION_INVALID")
    return grant, post


class ProductivePreregistrationError(ValueError):
    """Fail-closed productive preregistration error."""


@dataclass
class ProductivePreregistrationIssueResultV1:
    ok: bool
    blockers: list[str] = field(default_factory=list)
    session_id: str = ""
    preregistration_fingerprint: str = ""
    scope_digest: str = ""
    artifact_path: str = ""
    issuance_manifest_path: str = ""
    contract: Optional[SessionPreregistrationContractV1] = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "blockers": list(self.blockers),
            "session_id": self.session_id,
            "preregistration_fingerprint": self.preregistration_fingerprint,
            "scope_digest": self.scope_digest,
            "artifact_path": self.artifact_path,
            "issuance_manifest_path": self.issuance_manifest_path,
            "notes": list(self.notes),
            "fixture_non_authoritative": False,
            "schema_version": SCHEMA_VERSION,
            "producer_family": PRODUCER_FAMILY,
            "contract": None if self.contract is None else self.contract.to_dict(),
        }


def new_session_id_v1() -> str:
    return f"pso_wallclock_prod_{secrets.token_hex(16)}"


def compute_preregistration_fingerprint_v1(payload: Mapping[str, Any]) -> str:
    material = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _canonical_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    assert_no_plaintext_token_fields(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def build_productive_preregistration_dict_v1(
    *,
    session_id: str,
    expected_repository_sha: str,
    planned_duration_seconds: int,
    earliest_start: float,
    expires_at: float,
    evidence_root: str,
    operator_identity: str,
    approval_identity: str,
    confirm_token: str,
    purpose: str = "PRODUCTIVE_PAPER_SHADOW_WALLCLOCK_MD_OBSERVE",
    config_identity: str = WALLCLOCK_CONFIG_IDENTITY,
    code_identity: str = WALLCLOCK_CODE_IDENTITY,
    candidate_plan_digest: str | None = None,
    restart_authorization_digest: str | None = None,
    venue_instrument_id: str = CANONICAL_INSTRUMENT_ID,
) -> dict[str, Any]:
    instrument = require_i17_shadow_instrument_v1((venue_instrument_id,))
    components = list(STRATEGY_COMPONENT_IDENTITIES)
    bound = ranked_shadow_scope_v1()
    if bound is not None:
        bound.check_generation()
        if (
            (session_id, expected_repository_sha) != (bound.session, bound.revision)
            or candidate_plan_digest
            or (restart_authorization_digest is not None and not _prepared_slot4())
        ):
            raise ValueError("I17_RANKED_SHADOW_PREREGISTRATION_MISMATCH")
        components.append(bound.component)
    if candidate_plan_digest is not None:
        if instrument != ETH_I17:
            raise ValueError("I17_CANDIDATE_INSTRUMENT_SCOPE_MISMATCH")
        if re.fullmatch(r"[0-9a-f]{64}", candidate_plan_digest) is None:
            raise ValueError("I17_CANDIDATE_PLAN_DIGEST_INVALID")
        components.append(CANDIDATE_COMPONENT_PREFIX + candidate_plan_digest)
    if restart_authorization_digest is not None:
        if not _restart_instrument(instrument.native_id) or not re.fullmatch(
            r"[0-9a-f]{64}", restart_authorization_digest
        ):
            raise ValueError("SHADOW_RESTART_SCOPE_INVALID")
        components.append(RESTART_COMPONENT_PREFIX + restart_authorization_digest)
    provisional = {
        "contract_version": "v1",
        "schema_version": PREREGISTRATION_SCHEMA_VERSION,
        "capability_id": GO_CAPABILITY_ID,
        "session_id": session_id,
        "purpose": purpose,
        "venue": VENUE_OKX,
        "market_type": MARKET_TYPE_FUTURES,
        "instrument_allowlist": [instrument.native_id],
        "instrument_denylist": ["BTC-USD_UM_XPERP-1"],
        "strategy_portfolio_id": STRATEGY_PORTFOLIO_ID,
        "strategy_component_identities": components,
        "config_identity": config_identity,
        "code_identity": code_identity,
        "expected_repository_sha": expected_repository_sha,
        "observation_mode": REQUIRED_MODE,
        "no_order_invariant": True,
        "network_policy": NETWORK_SCOPE,
        "network_scope": NETWORK_SCOPE,
        "session_execution_scope": SESSION_EXECUTION_SCOPE,
        "credential_policy": "deny",
        "planned_duration_seconds": int(planned_duration_seconds),
        "earliest_start": float(earliest_start),
        "expires_at": float(expires_at),
        "evidence_root": evidence_root,
        "evidence_target_paths": [
            "session_manifest.json",
            "no_order_attestation.json",
            "evidence_manifest.sha256",
            "issuance_manifest.json",
        ],
        "required_evidence_schema_versions": [
            "ops.integrated_paper_shadow_observation_wallclock_evidence_v1"
        ],
        "killstate_policy": "ipso_killstate_v1",
        "timeout_policy": "hard_timeout_v1",
        "lock_policy": "single_session_lock_v1",
        "retry_policy": "transient_http_retry_v1",
        "no_auto_promotion": True,
        "no_testnet": True,
        "no_live": True,
        "no_orders": True,
        "operator_identity": operator_identity,
        "approval_identity": approval_identity,
        "confirm_token_hash_reference": "pending",
        "confirm_token_binding_sha256": "0" * 64,
        "enabled": True,
        "armed": True,
        "arming_state": "armed",
        "single_use": True,
        "consumed": False,
        "revoked": False,
        "revocation_state": "none",
        "fixture_non_authoritative": False,
        "notes": [
            "PRODUCTIVE_PREREGISTRATION",
            "NOT_A_FIXTURE",
            f"HOST_ALLOWLIST={','.join(HOST_ALLOWLIST)}",
            "ORDERS=false",
            "PAPER_EXECUTION=false",
            "TESTNET=false",
            "LIVE=false",
            "CREDENTIALS=false",
            "PRIVATE_ENDPOINTS=false",
            "AUTO_PROMOTION=false",
            "ECONOMIC_VALIDITY_MUTATION=false",
        ],
    }
    # Scope digest uses contract method — parse with placeholders then rebind.
    tmp_contract = parse_preregistration_contract_v1(provisional)
    scope_digest = tmp_contract.scope_digest()
    binding = compute_confirm_token_binding_sha256(
        session_id=session_id,
        scope_digest=scope_digest,
        expires_at=float(expires_at),
        repository_sha=expected_repository_sha,
        confirm_token=confirm_token,
    )
    provisional["confirm_token_binding_sha256"] = binding
    provisional["confirm_token_hash_reference"] = f"sha256:{sha256_text(confirm_token)}"
    return provisional


def issue_productive_preregistration_v1(
    *,
    output_dir: Path,
    expected_repository_sha: str,
    confirm_token: str,
    operator_identity: str,
    approval_identity: str,
    evidence_root: str,
    planned_duration_seconds: int = DEFAULT_PLANNED_DURATION_SECONDS,
    earliest_start: Optional[float] = None,
    expires_at: Optional[float] = None,
    session_id: Optional[str] = None,
    now_unix: Optional[float] = None,
    allow_noncanonical_duration: bool = False,
    purpose: str = "PRODUCTIVE_PAPER_SHADOW_WALLCLOCK_MD_OBSERVE",
    candidate_plan_digest: str | None = None,
    restart_authorization_digest: str | None = None,
    venue_instrument_id: str = CANONICAL_INSTRUMENT_ID,
) -> ProductivePreregistrationIssueResultV1:
    notes = [
        "PRODUCTIVE_PREREGISTRATION_ISSUANCE",
        "FIXTURE_NON_AUTHORITATIVE=false",
        f"HOST_ALLOWLIST={CANONICAL_HOST}",
        "REUSES_PREREG_CONTRACT_SCHEMA",
    ]
    blockers: list[str] = []
    try:
        instrument = require_i17_shadow_instrument_v1((venue_instrument_id,))
    except ValueError as exc:
        return ProductivePreregistrationIssueResultV1(ok=False, blockers=[str(exc)], notes=notes)
    if candidate_plan_digest is not None and instrument != ETH_I17:
        return ProductivePreregistrationIssueResultV1(
            ok=False, blockers=["I17_CANDIDATE_INSTRUMENT_SCOPE_MISMATCH"], notes=notes
        )
    if restart_authorization_digest is not None and (
        not _restart_instrument(instrument.native_id)
        or not re.fullmatch(r"[0-9a-f]{64}", restart_authorization_digest)
    ):
        return ProductivePreregistrationIssueResultV1(
            ok=False, blockers=["SHADOW_RESTART_SCOPE_INVALID"], notes=notes
        )
    now = float(time.time() if now_unix is None else now_unix)
    sid = session_id or new_session_id_v1()
    start = float(earliest_start) if earliest_start is not None else now
    # End = start + duration; expires_at must cover session window + small auth skew.
    duration = int(planned_duration_seconds)
    duration_class = classify_productive_planned_duration_v1(duration)
    from src.ops.independent_shadow_clock_v1 import MAXIMUM, requested

    if duration == MAXIMUM and requested(sid):
        duration_class = "INDEPENDENT_SHADOW_FIRST_FILL"
    elif not allow_noncanonical_duration and productive_duration_requires_test_only_flag_v1(
        duration
    ):
        blockers.append(PRODUCTIVE_DURATION_BLOCKER)
    if duration <= 0 or duration > DEFAULT_MAX_SESSION_DURATION_SECONDS:
        blockers.append("PLANNED_DURATION_OUT_OF_BOUNDS")
    if allow_noncanonical_duration and duration_class == DURATION_CLASS_NONCANONICAL:
        notes.append("TEST_ONLY_NONCANONICAL_DURATION=true")
        notes.append("TEST_ONLY_FLAG_GRANTS_NO_ORDER_LIVE_CANARY_AUTHORITY")
    notes.append(f"DURATION_CLASS={duration_class}")
    notes.append(f"I17_CANONICAL_DURATION_SECONDS={I17_CANONICAL_DURATION_SECONDS}")
    notes.append(f"I17_EXTENDED_SOAK_DURATION_SECONDS={I17_EXTENDED_SOAK_DURATION_SECONDS}")
    notes.append(
        f"I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE={str(I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE).lower()}"
    )
    end = float(expires_at) if expires_at is not None else start + float(duration)
    if abs((end - start) - float(duration)) > 1e-6 and expires_at is None:
        end = start + float(duration)
    if not operator_identity.strip() or not approval_identity.strip():
        blockers.append("OPERATOR_AND_APPROVAL_IDENTITY_REQUIRED")
    if not evidence_root.strip():
        blockers.append("EVIDENCE_ROOT_REQUIRED")
    if not expected_repository_sha.strip():
        blockers.append("REPOSITORY_SHA_REQUIRED")
    if blockers:
        return ProductivePreregistrationIssueResultV1(ok=False, blockers=blockers, notes=notes)

    raw = build_productive_preregistration_dict_v1(
        session_id=sid,
        expected_repository_sha=expected_repository_sha,
        planned_duration_seconds=duration,
        earliest_start=start,
        expires_at=end,
        evidence_root=evidence_root,
        operator_identity=operator_identity,
        approval_identity=approval_identity,
        confirm_token=confirm_token,
        purpose=purpose,
        candidate_plan_digest=candidate_plan_digest,
        restart_authorization_digest=restart_authorization_digest,
        venue_instrument_id=instrument.native_id,
    )
    contract = parse_preregistration_contract_v1(raw)
    validated = validate_preregistration_contract_v1(
        contract, now_unix=now, expected_repository_sha=expected_repository_sha
    )
    if not validated.ok:
        return ProductivePreregistrationIssueResultV1(
            ok=False,
            blockers=list(validated.blockers),
            notes=notes,
            session_id=sid,
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = output_dir / "preregistration.json"
    payload = contract.to_dict()
    fp = compute_preregistration_fingerprint_v1(payload)
    _canonical_write_json(artifact_path, payload)

    issuance = {
        "schema": ISSUANCE_MANIFEST_SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "producer_family": PRODUCER_FAMILY,
        "issuance_kind": "productive_preregistration",
        "session_id": sid,
        "preregistration_fingerprint": fp,
        "scope_digest": contract.scope_digest(),
        "confirm_token_fingerprint": fingerprint_confirm_token(confirm_token),
        "confirm_token_binding_sha256": contract.confirm_token_binding_sha256,
        "host_allowlist": list(HOST_ALLOWLIST),
        "instrument": instrument.native_id,
        "venue": VENUE_OKX,
        "network_scope": NETWORK_SCOPE,
        "session_execution_scope": SESSION_EXECUTION_SCOPE,
        "planned_duration_seconds": duration,
        "duration_class": duration_class,
        "i17_canonical_duration_seconds": I17_CANONICAL_DURATION_SECONDS,
        "i17_extended_soak_duration_seconds": I17_EXTENDED_SOAK_DURATION_SECONDS,
        "extended_soak_blocks_next_phase": I17_EXTENDED_SOAK_BLOCKS_NEXT_PHASE,
        "earliest_start": start,
        "expires_at": end,
        "monotonic_duration_seconds": duration,
        "orders_authorized": False,
        "paper_execution_authorized": False,
        "testnet_authorized": False,
        "live_authorized": False,
        "credentials_authorized": False,
        "private_endpoints_authorized": False,
        "auto_promotion_authorized": False,
        "economic_validity_mutation": False,
        "fixture_non_authoritative": False,
        "issued_at": now,
        "operator_identity": operator_identity,
        "approval_identity": approval_identity,
        "expected_repository_sha": expected_repository_sha,
        "config_identity": WALLCLOCK_CONFIG_IDENTITY,
        "code_identity": PRODUCTIVE_CODE_IDENTITY,
        "artifact_path": str(artifact_path),
    }
    issuance_path = output_dir / "issuance_manifest_preregistration.json"
    _canonical_write_json(issuance_path, issuance)

    return ProductivePreregistrationIssueResultV1(
        ok=True,
        session_id=sid,
        preregistration_fingerprint=fp,
        scope_digest=contract.scope_digest(),
        artifact_path=str(artifact_path),
        issuance_manifest_path=str(issuance_path),
        contract=contract,
        notes=notes + ["PREREGISTRATION_ISSUED"],
    )
