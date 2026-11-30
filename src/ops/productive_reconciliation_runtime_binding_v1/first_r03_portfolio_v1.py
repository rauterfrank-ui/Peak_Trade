"""One initial portfolio observation for the registered N1 deployment while stopped."""

from dataclasses import dataclass, replace
import json
from pathlib import Path

from src.ops.filegate_recovery_authority_v1 import is_digest_v1
from src.ops.managed_filegate_v1 import ManagedFilegateV1
from src.ops.n1_first_host_v1 import require_initial_sources
from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
    FUTURES_INVENTORY_REQUEST_COUNT,
    K1AccountObservationSourceV1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import fact_digest
from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import (
    collect_host_account_observation_v1,
)
from .classifier_v1 import classify_productive_reconciliation_v1
from .constants_v1 import CAPABILITY_ID, EVIDENCE_FILENAME, OWNER, SCHEMA_VERSION
from .models_v1 import ProductiveReconciliationEvidenceV1
from .persistence_v1 import (
    config_digest_for_binding,
    load_persisted_portfolio_state,
    persist_reconciliation_bundle_atomic,
    read_verified_portfolio_v1,
)
from .single_writer_v1 import ProductivePortfolioSingleWriterV1
from .taxonomy_v1 import ProductiveReconciliationClass


@dataclass
class FirstPortfolioEvidence(ProductiveReconciliationEvidenceV1):
    stop_digest: str = ""
    observation_session: str = ""
    inventory_digest: str = ""


def require_first_portfolio(root, stop, portfolio, repository_sha):
    evidence = json.loads((root / EVIDENCE_FILENAME).read_bytes())
    if (
        evidence.get("owner") != OWNER
        or evidence.get("reconciliation_decision") != "FIRST_R03_PORTFOLIO_RECORDED"
        or evidence.get("classification") != ProductiveReconciliationClass.MATCH.value
        or evidence.get("alpha_enabled") is not False
        or evidence.get("stop_digest") != fact_digest(stop)
        or not evidence.get("observation_session")
        or not is_digest_v1(evidence.get("inventory_digest"))
        or evidence.get("post_state_digest") != portfolio.digest()
        or evidence.get("config_digest") != config_digest_for_binding(repository_sha=repository_sha)
        or portfolio.wall_time_unix is None
        or any(position.signed_quantity != 0 for position in portfolio.positions)
    ):
        raise ValueError("FIRST_R03_PORTFOLIO_UNPROVEN")
    return evidence


def capture_first_r03_portfolio_v1(*, writer, source, instrument_id, repository_sha):
    """Observe through a bounded K1 GET port, without opening a budget writer."""
    if type(writer) is not ManagedFilegateV1:
        raise ValueError("FIRST_R03_AUTHORITY_REQUIRED")
    stop = writer.inspect_stop_v1()
    scope = stop["scope"]
    registration = writer.first_host_registration_v1()
    if (
        not registration
        or registration["registration_id"] != stop["stop_id"]
        or registration["authority_root"] != str(writer.root)
        or registration["state_path"] != str(writer.state_path)
        or stop["generation"] != 1
        or stop["causes"] != ["R03"]
    ):
        raise ValueError("FIRST_R03_STOP_REQUIRED")
    require_initial_sources(registration, scope)
    if (
        type(source) is not K1AccountObservationSourceV1
        or source.closed
        or not source.account_inventory_guard
        or source.inventory_inst_type != "FUTURES"
        or source.credential.execution_environment != "LIVE"
        or source.expected_account_identity != scope["account"]
    ):
        raise ValueError("FIRST_R03_ACCOUNT_SOURCE_UNPROVEN")
    root = Path(scope["host"]) / "reconciliation"
    if root.resolve() != root:
        raise ValueError("FIRST_R03_PORTFOLIO_PATH_INVALID")
    owner = ProductivePortfolioSingleWriterV1(root, session_id=source.session_id)
    owner.acquire()
    try:
        if any(path != owner.lock_path for path in root.iterdir()):
            with writer.first_r03_portfolio_commit_v1(stop):
                portfolio, _ = read_verified_portfolio_v1(repository_sha, root)
                return require_first_portfolio(root, stop, portfolio, repository_sha)
        initial = source.transport.read_count
        observation = collect_host_account_observation_v1(
            private_rest_fetch=source,
            instrument_ids_by_native_id={scope["instruments"][0]: instrument_id},
            session_id=source.session_id,
            expected_account=scope["account"],
            clock=source.clock,
        )
        observed = observation.observed
        count = source.transport.read_count
        inventory = source.inspect_futures_financial_gets_v1(observation, read_count=count)
        if (
            count - initial != FUTURES_INVENTORY_REQUEST_COUNT
            or observed.event_time_unix < stop["killed_at"]
            or any(position.signed_quantity != 0 for position in observed.positions)
        ):
            raise ValueError("FIRST_R03_FLAT_ACCOUNT_UNPROVEN")
        clean = load_persisted_portfolio_state(root)
        classification, plan, reasons = classify_productive_reconciliation_v1(
            persisted=clean, observed=observed, now_unix=source.clock()
        )
        if classification != ProductiveReconciliationClass.MATCH:
            raise ValueError("FIRST_R03_PORTFOLIO_MISMATCH")
        # Persist local portfolio truth. Freshness applies to the independent GETs.
        portfolio = replace(observed, source_id="reconciled_match", max_age_seconds=None)
        evidence = FirstPortfolioEvidence(
            capability_id=CAPABILITY_ID,
            schema_version=SCHEMA_VERSION,
            owner=OWNER,
            classification=classification.value,
            alpha_enabled=False,
            pre_state_digest=clean.digest(),
            observed_state_digest=observed.digest(),
            post_state_digest=portfolio.digest(),
            reconciliation_decision="FIRST_R03_PORTFOLIO_RECORDED",
            reason_codes=list(reasons),
            mutation_plan=plan.to_dict(),
            repository_sha=repository_sha,
            config_digest=config_digest_for_binding(repository_sha=repository_sha),
            event_time_unix=observed.event_time_unix,
            wall_time_unix=observed.wall_time_unix,
            single_writer_identity=owner.writer_identity,
            stop_digest=fact_digest(stop),
            observation_session=source.session_id,
            inventory_digest=fact_digest(inventory.gets),
        )
        with writer.first_r03_portfolio_commit_v1(stop):
            persist_reconciliation_bundle_atomic(
                state_root=root, writer=owner, portfolio=portfolio, evidence=evidence
            )
            stored, _ = read_verified_portfolio_v1(repository_sha, root)
            return require_first_portfolio(root, stop, stored, repository_sha)
    finally:
        owner.release()
