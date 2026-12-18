"""I28. Paired diagnostics on archived MA trials. No new search method or execution."""

import argparse
from collections import Counter
from datetime import datetime
import json
from math import isfinite
from pathlib import Path

import pandas as pd
from scripts.ops import verify_meta_learning_i27_v1 as prior
from src.backtest import mv2_research_wiring_v1 as wiring
from src.experiments import canonical_advanced_search_v1 as owner
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments.scheduled_research_evaluation_v1 import _splits
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.experiments.double_play_meta_loops_v1 import archived_search_view_v1

I27 = "d2c2dc2cb4e11c2f82c1d121b862c4925a84d423dd6a6135fb7c79009b6dd941"
METRICS = ("total_return", "max_drawdown", "sharpe")


def require(ok, reason):
    if not ok:
        raise ValueError("I28_" + reason)


def choices(search):
    """Only stage-two inputs. Compare equal priorities at a one-trial budget."""
    owner.validate_canonical_advanced_search_v1(search, require_replay=True)
    by_status = {r["status"]: r for r in search["candidates"]}
    require(
        search["budget"] == 1
        and len(search["candidates"]) == 3
        and set(by_status) == {"ALREADY_MEASURED", "PROPOSED", "BUDGET_EXCLUDED"}
        and search["search_space"]["search_space_id"] == "scheduled.ma_crossover.v1"
        and all(
            set(r["parameter_region"]) == {"fast_window", "slow_window"}
            and type(r["parameter_region"]["fast_window"]) is int
            and r["parameter_region"]["slow_window"] == 50
            and r["search_priority_score"] == 0
            for r in by_status.values()
        ),
        "DESIGN",
    )
    anchor = by_status["ALREADY_MEASURED"]
    eligible = [r for r in search["candidates"] if r["status"] != "ALREADY_MEASURED"]

    def distance(row):
        return abs(
            row["parameter_region"]["fast_window"] - anchor["parameter_region"]["fast_window"]
        )

    # The diagnostic only changes the tie break. It never issues a proposal.
    far = min(eligible, key=lambda row: (-distance(row), row["hypothesis_id"]))
    return {
        name: row["experiment_id"]
        for name, row in [
            ("anchor", anchor),
            ("sl12", by_status["PROPOSED"]),
            ("grid", eligible[0]),
            ("wide", far),
        ]
    }


def signal_path(run, receipt):
    # Signal digests include the parameter digest. Rebind the actual MV2 series
    # to its own domain and compare strategy counts separately.
    values = run["mapped_signal_values"]
    index = pd.to_datetime([p["timestamp"] for p in run["equity"][1:]], utc=True)
    require(
        len(values) == len(index) and all(type(v) is int and v in (-1, 0, 1) for v in values),
        "SIGNALS",
    )
    actual = wiring.compute_strategy_signal_digest_v1(
        pd.Series(values, index=index, dtype=int),
        strategy_id=receipt["strategy_id"],
        strategy_params_digest=wiring._stable_digest(
            {"source": wiring.MV2_REPLAY_SIGNAL_SOURCE, "owner": wiring.MV2_RESEARCH_WIRING_OWNER}
        ),
    )
    require(
        run["engine_signal_digest"] == run["mv2_signal_digest"] == actual
        and run["strategy_provenance"]["effective_strategy_params"] == receipt["parameters"],
        "ENGINE",
    )
    return dict(
        signals=actual,
        equity=digest(run["equity"]),
        costs=digest(run["cost_binding"]),
        window=digest([point["timestamp"] for point in run["equity"]]),
        mapped_nonzero=sum(v != 0 for v in values),
    )


def observation(row, trial, candidate, packet, instrument):
    execution, receipt = packet
    unit = execution.next_meta_input
    runs, metrics = _splits(receipt)
    run = runs["holdout"]
    equity = pd.Series([p["value"] for p in run["equity"]], dtype=float)
    panel = dict(
        parameters=receipt["parameters"],
        start=run["period_start"],
        end=run["period_end"],
        observations=metrics["holdout"]["sample_size"],
        sharpe=metrics["holdout"]["sharpe"],
        max_drawdown=run["statistics"]["max_drawdown"]["value"],
        total_return=run["statistics"]["total_return"]["value"],
    )
    require(
        abs(panel["total_return"] - (equity.iloc[-1] / equity.iloc[0] - 1)) < 1e-12
        and abs(panel["max_drawdown"] - (equity / equity.cummax() - 1).min()) < 1e-12,
        "EQUITY",
    )
    if trial is not None:
        require(
            digest(panel) == digest(trial["holdout"])
            and trial["experiment_id"] == receipt["experiment_id"],
            "PANEL",
        )
    provenance = run["strategy_provenance"]
    paths = {name: signal_path(part, receipt) for name, part in runs.items()}
    path = paths["holdout"]
    require(
        row["experiment_id"]
        == candidate["experiment_id"]
        == receipt["experiment_id"]
        == unit.research_loop_record["selected_experiment_id"]
        and candidate["experiment_identity"]["identity_digest"] == receipt["identity_digest"]
        and instrument == receipt["instrument_id"]
        and receipt["strategy_id"] == provenance["configured_strategy_id"] == "ma_crossover"
        and row["parameters"]
        == candidate["parameter_region"]
        == receipt["parameters"]
        == panel["parameters"]
        == provenance["configured_strategy_params"]
        == provenance["effective_strategy_params"]
        and provenance["strategy_execution_status"] == "EXECUTED"
        and provenance["strategy_signal_count"] == panel["observations"]
        and provenance["strategy_signal_digest"] == provenance["engine_signal_digest"]
        and receipt["productive_apply_authorized"] is False
        and run["cost_binding"]["economic_interpretation_allowed"] is False,
        "TRIAL",
    )
    require(
        panel["start"] == run["period_start"]
        and panel["end"] == run["period_end"]
        and panel["observations"] == run["return_observations"] == len(run["equity"]) - 1
        and datetime.fromisoformat(panel["start"]) < datetime.fromisoformat(panel["end"])
        and all(
            run["statistics"][m]["status"] == "COMPUTED"
            and type(panel[m]) in (int, float)
            and isfinite(panel[m])
            and panel[m] == run["statistics"][m]["value"]
            for m in METRICS
        ),
        "HOLDOUT",
    )
    return dict(
        panel=panel,
        time=unit.research_loop_record["created_at"],
        paths=paths,
        **path,
        strategy_counts=[
            provenance["strategy_nonzero_signal_count"],
            provenance["strategy_signal_transition_count"],
        ],
        authenticated=receipt["source_authenticated"],
    )


def compare(control, alternative):
    require(
        control["window"] == alternative["window"]
        and control["costs"] == alternative["costs"]
        and all(
            control["panel"][k] == alternative["panel"][k] for k in ("start", "end", "observations")
        ),
        "PAIR",
    )
    return dict(
        strategy_counts_changed=control["strategy_counts"] != alternative["strategy_counts"],
        signals_changed=control["signals"] != alternative["signals"],
        equity_changed=control["equity"] != alternative["equity"],
        delta={m: alternative["panel"][m] - control["panel"][m] for m in METRICS},
    )


def replay(key, case):
    session = case["session"]
    folder = {
        "regular": "scheduled-learning-v1",
        "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
    }[case["origin"]]
    state = Path.home() / ".local/state/peak_trade"
    work = state / folder / session / case["case"] / "research"
    run = work / "offline-ddo-research" / key
    require(run.resolve() == run and run.is_relative_to(state), "PATH")
    bound = cycle.read_v1(run / "request.json")
    result = cycle.read_v1(run / "result.json")
    trace = cycle.read_v1(work / "chain.json")
    rows = case["measurements"]
    require(
        digest(bound) == case["request"]
        and digest(result) == case["result"]
        and digest(trace) == case["chain"]
        and trace["measurements"] == rows
        and len(rows) == 3
        and case["verdict"]["evaluation"]["economic_status"] == "BLOCKED",
        "SOURCE",
    )
    request = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = cycle.decode_request_value_v1(bound["identity"], ())
    _, _, spec = cycle._searches(
        request, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    search = cycle.build_canonical_advanced_search_v1(
        spec, archived_experiment_artifacts={rows[0]["experiment_id"]: rows[0]["artifact_id"]}
    )
    selected = choices(search)
    original = result["next_search"]
    require(
        digest(archived_search_view_v1(search, original)) == digest(original)
        and [selected["anchor"], selected["sl12"]] == [r["experiment_id"] for r in rows[:2]],
        "SELECTION",
    )
    candidates = {c["experiment_id"]: c for c in search["candidates"]}
    require(set(candidates) == {r["experiment_id"] for r in rows}, "COVERAGE")
    archive = cycle.NativeResearchExecutionArchiveV1(run / "native-archive")
    # Five early records predate panel persistence. Read the native receipt
    # for every case and cross-check the stored projection wherever available.
    legacy = case["verdict"]["revision"] == "6fe834f15da0463bb7d5fc876462f0a1ec0d6f57"
    require(legacy == ("research_panel" not in trace), "PANEL_REVISION")
    trials = [None] * 3 if legacy else trace["research_panel"]["trials"]
    evidence = {
        r["experiment_id"]: observation(
            r,
            trial,
            candidates[r["experiment_id"]],
            archive._read_packet(r["artifact_id"]),
            request.instrument_id,
        )
        for r, trial in zip(rows, trials, strict=True)
    }
    times = [datetime.fromisoformat(evidence[r["experiment_id"]]["time"]) for r in rows]
    require(
        times[0]
        <= datetime.fromisoformat(search["created_at"])
        <= times[1]
        <= datetime.fromisoformat(result["follow_up"]["search"]["created_at"])
        <= times[2],
        "ORDER",
    )
    control = evidence[selected["sl12"]]
    require(
        all(
            item["paths"][split][field] == control["paths"][split][field]
            for item in evidence.values()
            for split in control["paths"]
            for field in ("costs", "window")
        ),
        "SPLIT_CONTEXT",
    )
    return dict(
        panel_persisted=not legacy,
        selected=selected,
        evidence=evidence,
        windows={k: candidates[v]["parameter_region"]["fast_window"] for k, v in selected.items()},
        group=digest([request.instrument_id, identity.dataset_digest, control["window"]]),
        pair=compare(control, evidence[selected["wide"]]),
    )


def split_changes(cases, against):
    """Count differences separately for continuous runs and each reset split."""
    return {
        split: {
            field: sum(
                r["evidence"][r["selected"]["sl12"]]["paths"][split][field]
                != r["evidence"][r["selected"][against]]["paths"][split][field]
                for r in cases
            )
            for field in ("signals", "equity")
        }
        for split in ("full", "train", "validation", "holdout")
    }


def audit(root):
    require(prior.audit(root)["sha256"] == I27, "I27")
    history = prior.prior.load(root, "12")
    results = {k: replay(k, v) for k, v in history["cases"].items()}
    cases = list(results.values())
    require(len(cases) == 57, "COUNT")
    return sealed(
        dict(
            authority="NONE",
            i27=I27,
            cases_sha256=digest(results),
            chains=len(cases),
            budget_per_choice=1,
            wide_vs_sl12=split_changes(cases, "wide"),
            anchor_vs_sl12=split_changes(cases, "anchor"),
            panels_cross_checked=sum(r["panel_persisted"] for r in cases),
            distinct_instrument_dataset_windows=len({r["group"] for r in cases}),
            fast_windows={
                k: Counter(r["windows"][k] for r in cases)
                for k in ("anchor", "sl12", "grid", "wide")
            },
            grid_changed=sum(r["selected"]["sl12"] != r["selected"]["grid"] for r in cases),
            wide_changed=sum(r["selected"]["sl12"] != r["selected"]["wide"] for r in cases),
            strategy_counts_changed=sum(r["pair"]["strategy_counts_changed"] for r in cases),
            nonzero_count_mismatch=sum(
                o["mapped_nonzero"] != o["strategy_counts"][0]
                for r in cases
                for o in r["evidence"].values()
            ),
            signals_changed=sum(r["pair"]["signals_changed"] for r in cases),
            equity_changed=sum(r["pair"]["equity_changed"] for r in cases),
            authenticated=sum(
                o["authenticated"] is True for r in cases for o in r["evidence"].values()
            ),
            wide_minus_sl12={
                m: Counter(
                    "higher" if d > 0 else "lower" if d < 0 else "equal"
                    for d in (r["pair"]["delta"][m] for r in cases)
                )
                for m in METRICS
            },
            economic_benefit=None,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive.resolve()), sort_keys=True))
