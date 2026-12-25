"""Rebuild signed prospective studies. Never choose or substitute an instrument."""

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops.offline_flat_paper_v1 import REPO
from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require
from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_market_v1 as market
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1


def candidate(root, plan, observation):
    return dict(
        archive=str(root),
        plan=plan,
        kind=type(observation.slot).__name__,
        slot=originals.plain(observation.slot),
        contract=observation.native_contract.to_dict(),
    )


def reconstruct(entry):
    types = {
        c.__name__: c
        for c in (market.XperpPaperSlotV1, market.RankedPaperSlotV1, market.IndependentSlot5PaperV1)
    }
    slot = types[entry["kind"]](**entry["slot"])
    contract = ContractMetadataV1(
        **{
            k: v if k in ("symbol", "quote_currency", "contract_type") else Decimal(v)
            for k, v in entry["contract"].items()
        }
    )
    require(
        contract.to_dict() == entry["contract"]
        and contract.symbol == slot.native_id
        and contract.quote_currency == slot.quote_currency
        and contract.contract_type == "linear"
        and all(v.is_finite() and v > 0 for v in vars(contract).values() if isinstance(v, Decimal)),
        "CONTRACT",
    )
    return SimpleNamespace(
        slot=slot, native_contract=contract, policy=market.load_paper_liquidity_policy_v1(REPO)
    )


def verify(trust, expected):
    require(isinstance(trust.get("supervisor"), str), "SUPERVISOR")
    roots = [Path(trust[k]) for k in ("preview", "series", "supervisor")]
    batch = trust["batch"]
    require(set(trust["candidates"]) == set(expected), "LANES")
    for lane, names in expected.items():
        seen = set()
        entries = trust["candidates"][lane]
        require(type(entries) is list and entries, "CANDIDATES")
        for entry in entries:
            root = Path(entry["archive"])
            roots.append(root)
            originals.workspace(root)
            plan = originals.checked(root / "plan.json", entry["plan"])
            binding = reconstruct(entry)
            slot = binding.slot
            require(slot.lane_id == f"LANE_{lane}" and slot.native_id not in seen, "LANE")
            seen.add(slot.native_id)
            require({"market", "target", "limit"}.issubset(plan), "PLAN")
            target = plan["target"]
            new = originals.register(
                binding,
                revision=trust["revision"],
                **names,
                **{k: target[k] for k in ("side", "registered", "holdout", "minutes", "max_lag")},
                **{
                    k: Decimal(plan[k])
                    for k in ("limit", "minimum_delta", "max_drawdown", "uncertainty")
                },
            )
            require(
                originals.digest(new) == entry["plan"]
                and target["registered"] < batch["opens"]
                and (
                    (
                        batch["expires"] <= target["holdout"]
                        and trust["timing"]["startup"]
                        + target["minutes"] * 60
                        + target["max_lag"]
                        + trust["timing"]["closeout"]
                        < DURATION
                    )
                    if batch["key"] in trust["calendar"]["development"]
                    else batch["opens"] >= target["holdout"]
                ),
                "PLAN",
            )
    for i, root in enumerate(roots):
        originals.workspace(root)
        require(
            all(not root.is_relative_to(r) and not r.is_relative_to(root) for r in roots[:i]),
            "OVERLAP",
        )


def selected(trust, lane, config):
    from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1

    _, slot = read_ranked_paper_slot_v1(config)
    matches = [e for e in trust["candidates"][str(lane)] if reconstruct(e).slot == slot]
    require(len(matches) == 1 and slot.lane_id == f"LANE_{lane}", "UNREGISTERED_SELECTION")
    return matches[0]
