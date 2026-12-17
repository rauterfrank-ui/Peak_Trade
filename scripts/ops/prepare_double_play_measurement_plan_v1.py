"""Reconstruct Step 10 from originals and issue or independently reread a diagnostic plan."""

import argparse
import json
import platform
import subprocess
from dataclasses import asdict
from hashlib import sha256
from decimal import Decimal
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_reopening_v1 as step10
from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import double_play_measurement_plan_v1 as plan

ROOT = Path(__file__).resolve().parents[2]
MASTER = "src/trading/master_v2/"
CORE = MASTER + "naked_mv2_dp_explicit_layered_core_v1/"
PAPER = "src/ops/bounded_peaktrade_system_composition_v1/"
BUDGET = step10.source.pc._BUDGET_POLICY
# Bind the actual component bytes separately from the whole-checkout commit.
FILES = {
    "market_context_contract": [
        MASTER + "canonical_market_context_v1.py",
        PAPER + "zkp_paper_market_v1.py",
    ],
    "bull_bear_logic": [MASTER + "naked_mv2_dp_regime_v1.py", CORE + "l10_bull_bear_switch_v1.py"],
    "state_switch_logic": [
        CORE + name + ".py"
        for name in (
            "durable_state_v1",
            "l6_dynamic_scope_generator_v1",
            "l7_scope_state_v1",
            "l8_running_reference_v1",
            "l9_counter_move_v1",
            "l10_bull_bear_switch_v1",
        )
    ]
    + [
        PAPER + "paper_switch_review_v1.py",
        PAPER + "slot2_paper_scope_watch_v1.py",
        MASTER + "canonical_volatility_typed_runtime_producer_scaffold_v1.py",
    ],
    "survival_logic": [
        MASTER + "double_play_survival.py",
        MASTER + "survival_assessment_v1.py",
        MASTER + "survival_numeric_admission_v1.py",
    ],
    "suitability_logic": [
        MASTER + "double_play_suitability.py",
        MASTER + "suitability_binding_v1.py",
        MASTER + "post_confirmation_survival_suitability_composition_binding_v1.py",
    ],
    "double_play_logic": [
        MASTER + "double_play_futures_input.py",
        PAPER + "zkp_paper_continuation_v1.py",
        "src/experiments/double_play_reopening_v1.py",
    ],
    "entry_position_exit_logic": [
        MASTER + "double_play_entry_exit_policy_v0.py",
        PAPER + "zkp_paper_entry_v1.py",
        PAPER + "slot2_paper_reversal_v1.py",
    ],
    "feature_pipeline": [
        "scripts/ops/" + name + ".py"
        for name in (
            "scheduled_double_play_source_v1",
            "scheduled_learning_economics_v1",
            "observe_paper_scope_returns_v1",
            "compare_slot_signal_horizon_v1",
            "prepare_double_play_reopening_v1",
            "prepare_double_play_measurement_plan_v1",
        )
    ]
    + [
        "src/experiments/scheduled_double_play_v1.py",
        "src/experiments/double_play_measurement_plan_v1.py",
        "src/experiments/slot_signal_horizon_v1.py",
        "uv.lock",
        "pyproject.toml",
    ],
    "fee_model": [PAPER + "zkp_paper_market_v1.py", PAPER + "slot2_paper_reversal_v1.py"],
    "slippage_model": [
        PAPER + "paper_market_liquidity_v1.py",
        "config/risk_liquidity_gate_paper.toml",
        "config/risk/slippage.toml",
    ],
    "funding_model": [
        PAPER + "slot2_paper_funding_v1.py",
        PAPER + "slot5_paper_funding_v1.py",
        PAPER + "paper_funding_source_v1.py",
    ],
    "risk_policy": [
        BUDGET,
        "src/ops/full_core_live_path_composition_root_v1/current_productive_entry_budget_policy_v1.py",
        PAPER + "zkp_paper_continuation_v1.py",
    ],
    "portfolio": [
        PAPER + "slot2_paper_capital_v1.py",
        PAPER + "slot5_paper_capital_v1.py",
        "src/ops/productive_futures_accounting_runtime_binding_v1/accounting_engine_v1.py",
    ],
}


def _components(revision):
    paths = sorted({path for group in FILES.values() for path in group})
    raw = subprocess.check_output(
        ["git", "ls-tree", "-r", revision, "--", *paths], cwd=ROOT, text=True
    )
    blobs = {line.split("\t")[1]: line.split()[2] for line in raw.splitlines()}
    return {
        key: dict(
            current_sha256={p: sha256((ROOT / p).read_bytes()).hexdigest() for p in paths},
            original_git_blobs={p: blobs.get(p) for p in paths},
        )
        for key, paths in FILES.items()
    }


def _bindings(session, history, original):
    path = (
        Path.home()
        / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
        / session["session"]
        / "paper-profile.json"
    )
    if path.resolve() != path:
        raise ValueError("REOPEN_PROFILE_PATH")
    profile = json.loads(path.read_bytes())
    spec = profile["contract"]
    currency = session["currency"]
    if not (
        step10.digest(profile) == history["profile"]
        and profile["repository_sha"] == session["revision"]
        and spec["symbol"] == session["instrument"]
        and spec["quote_currency"] == currency
        and profile["entry_budget"] == json.loads((ROOT / BUDGET).read_bytes())
    ):
        raise ValueError("REOPEN_PROFILE_BINDING")
    for row in session["cases"]:
        if row["packet"] is not None:
            p = row["packet"]
            if p["fee_rate"] != profile["fee_rate"] or p["unit"] != spec["contract_size"]:
                raise ValueError("REOPEN_TERMS")
    if Decimal(profile["opening_allocation_usdc"]) * Decimal(profile["allocation_fx"]) != Decimal(
        profile["initial_equity_" + currency.lower()]
    ):
        raise ValueError("REOPEN_OPENING_FX")
    parts = _components(session["revision"])
    parts["market_context_contract"].update(profile=history["profile"], contract=spec)

    parts["fee_model"].update(rate=profile["fee_rate"], model=profile["fee_model"])
    parts["slippage_model"]["limits"] = {
        k: str(v) for k, v in asdict(step10.source.pc.load_paper_liquidity_policy_v1(ROOT)).items()
    }
    parts["funding_model"].update(model=profile["funding_model"])
    parts["risk_policy"]["entry_budget"] = profile["entry_budget"]
    parts["portfolio"].update(
        currency=currency,
        initial=profile["initial_equity_" + currency.lower()],
        usdc=profile["opening_allocation_usdc"],
        fx=profile["allocation_fx"],
        closeout=original["closeout"],
    )
    # Step 07's "policy_digest" identifies each observation, not the policy version.
    observations = step10.digest(
        [(r["decision"], r["exit_input_digest"], r["policy_digest"]) for r in history["rows"]]
    )
    return dict(components=parts, observations=observations)


def _clean():
    code = sl01.inspect_code_provenance_v1(ROOT)
    if code.working_tree_status != sl01.WORKING_TREE_CLEAN:
        raise ValueError("REOPEN_CLEAN_REVISION_REQUIRED")
    return code


def reconstruct(step07, step08, step09, sha, assignment_sha):
    code = _clean()
    original = step10._read(step09, sha, "schritt09.paper.1")
    history = step10._read(step07, original["sources"][0], "peaktrade.step07.v1")
    assignment = step10.prepare(step07, step08, step09, sha)
    if assignment["sha256"] != assignment_sha:
        raise ValueError("REOPEN_WRONG_ASSIGNMENT")
    bindings = [
        _bindings(s, h, o)
        for s, h, o in zip(
            assignment["body"]["sessions"], history["sessions"], original["sessions"], strict=True
        )
    ]
    environment = dict(
        python_version=platform.python_version(),
        python_implementation=platform.python_implementation(),
    )
    prepared = plan.assemble(assignment, original["sessions"], bindings, code, environment)
    if _clean() != code:
        raise ValueError("REOPEN_SOURCE_CHANGED")
    return prepared


def main():
    created = time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--assignment-sha256", required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-seal")
    parser.add_argument("--reader", choices=["OPT", "GVEF"])
    args = parser.parse_args()
    if len({v is None for v in (args.verify, args.trusted_seal, args.reader)}) != 1:
        parser.error("--verify, --trusted-seal and --reader must be supplied together")
    prepared = reconstruct(
        args.step07, args.step08, args.step09, args.sha256, args.assignment_sha256
    )
    if args.verify is None:
        result = plan.seal(prepared)
    else:
        result = plan.read_plan(
            json.loads(args.verify.read_bytes()),
            expected=prepared,
            trusted_seal=args.trusted_seal,
            reader=args.reader,
            created_at_ns=created,
        )
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
