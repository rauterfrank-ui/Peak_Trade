"""Contract identity carried from the Slot 3 Demo nomination into the host and journal."""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
import re

from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import canonical, digest
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1

KIND = "SLOT3_TESTNET_RANKED_CONTRACT"


@dataclass(frozen=True)
class RankedDemoBoundV1(BoundInstrumentV1):
    """The journal persists the canonical selection witness as part of BoundInstrumentV1."""

    def check_private_row(self, row):
        terms = json.loads(self.upstream_rank_order_witness)["contract"]
        for source, target in (
            ("instId", "native_id"),
            ("ctVal", "contract_value"),
            ("ctValCcy", "contract_value_currency"),
            ("settleCcy", "settlement_currency"),
            ("lotSz", "lot_size"),
            ("minSz", "minimum_contracts"),
            ("tickSz", "tick_size"),
            ("expTime", "expiry"),
            ("ruleType", "rule_type"),
        ):
            if row.get(source) != terms[target]:
                raise ValueError("SLOT3_DEMO_SELECTED_CONTRACT_CHANGED")


def nomination_pin_v1(nomination, *, ranking, topology_digest, config):
    if (
        nomination.account_identity != config["account_identity"]
        or nomination.ranking_digest != ranking.integrity_digest
    ):
        raise ValueError("SLOT3_DEMO_NOMINATION_SOURCE_MISMATCH")
    if ranking.repository_sha != config["repository_sha"]:
        raise ValueError("SLOT3_DEMO_NOMINATION_REVISION_MISMATCH")
    receipt = dict(
        lane="LANE_3",
        environment="TESTNET",
        account=config["account_identity"],
        session=config["session_id"],
        revision=ranking.repository_sha,
        ranking_id=ranking.ranking_snapshot_id,
        ranking_digest=ranking.integrity_digest,
        universe_id=ranking.universe_snapshot_id,
        topology_digest=topology_digest,
        ranking_policy=ranking.ranking_policy_id,
        ranking_version=ranking.ranking_policy_version,
        candidate=nomination.candidate.to_dict(),
        contract=nomination.contract,
        minimum_lot=nomination.minimum_lot,
    )
    if nomination.manual_native_id is not None:
        if nomination.manual_native_id != receipt["candidate"]["venue_native_id"]:
            raise ValueError("SLOT3_DEMO_MANUAL_SELECTION_MISMATCH")
        receipt["manual_selection"] = dict(
            native_id=nomination.manual_native_id, testnet_root=config["testnet_root"]
        )
    return dict(kind=KIND, receipt=receipt, receipt_digest=digest(receipt))


def ranked_demo_bound_v1(pin, *, config):
    receipt = pin["receipt"]
    checksum = digest(receipt)
    terms, candidate = receipt["contract"], receipt["candidate"]
    native, canonical_id = terms["native_id"], terms["canonical_id"]
    if "manual_selection" in receipt and receipt["manual_selection"] != dict(
        native_id=native, testnet_root=config["testnet_root"]
    ):
        raise ValueError("SLOT3_DEMO_MANUAL_SELECTION_MISMATCH")
    base = terms["contract_value_currency"]
    expiry = datetime.fromtimestamp(int(terms["expiry"]) / 1000, timezone.utc)
    family = f"{base}-USD_UM" + ("_XPERP" if terms["rule_type"] == "xperp" else "")
    if (
        pin["kind"] != KIND
        or pin["receipt_digest"] != checksum
        or (receipt["lane"], receipt["environment"]) != ("LANE_3", "TESTNET")
        or (receipt["account"], receipt["session"], receipt["revision"])
        != (config["account_identity"], config["session_id"], config["repository_sha"])
        or terms["rule_type"] not in {"normal", "xperp"}
        or terms["settlement_currency"] != "USDC"
        or not re.fullmatch(r"[A-Z0-9]+", base)
        or native != f"{family}-{expiry:%y%m%d}"
        or canonical_id != f"okx_eea:linear_dated_future:{base}:USD:USD:{native.lower()}"
        or (candidate["canonical_instrument_id"], candidate["venue_native_id"])
        != (canonical_id, native)
        or type(candidate["rank"]) is not int
        or candidate["rank"] < 1
        or not all(
            re.fullmatch(r"[0-9a-f]{64}", receipt[k]) for k in ("topology_digest", "ranking_digest")
        )
        or not all(
            Decimal(terms[k]).is_finite() and Decimal(terms[k]) > 0
            for k in ("contract_value", "lot_size", "minimum_contracts", "tick_size")
        )
    ):
        raise ValueError("SLOT3_DEMO_RANKED_BINDING_MISMATCH")
    return RankedDemoBoundV1(
        instrument_id=canonical_id,
        venue_native_id=native,
        ranking_snapshot_id=receipt["ranking_id"],
        ranking_integrity_digest=receipt["ranking_digest"],
        universe_snapshot_id=receipt["universe_id"],
        selection_id=f"{KIND}:{checksum}",
        selection_integrity_digest=checksum,
        selection_state="SELECTED",
        ranking_policy_id=receipt["ranking_policy"],
        ranking_policy_version=receipt["ranking_version"],
        upstream_rank_order_witness=canonical(receipt),
    )


def validate_ranked_budget_binding_v1(bound, *, account=None):
    if type(bound) is not RankedDemoBoundV1:
        return False
    r = json.loads(bound.upstream_rank_order_witness)
    pin = dict(kind=KIND, receipt=r, receipt_digest=bound.selection_integrity_digest)
    config = dict(
        account_identity=r["account"] if account is None else account,
        session_id=r["session"],
        repository_sha=r["revision"],
    )
    if "manual_selection" in r:
        config["testnet_root"] = r["manual_selection"]["testnet_root"]
    return bound == ranked_demo_bound_v1(pin, config=config)
