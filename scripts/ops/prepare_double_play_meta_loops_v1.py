"""Rebuild I11 from pinned, already seen local studies. No slot or research execution."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from decimal import Context, localcontext
from hashlib import sha256
from pathlib import Path

from scripts.ops import (
    prepare_double_play_ehlers_v1 as s34,
)
from scripts.ops import (
    prepare_double_play_market_flow_v1 as s32,
)
from scripts.ops import (
    prepare_double_play_meta_questions_v1 as s23,
)
from scripts.ops import (
    prepare_double_play_path_efficiency_v1 as s33,
)
from scripts.ops import (
    prepare_double_play_pattern_evidence_v1 as s35,
)
from scripts.ops import (
    prepare_double_play_profit_patterns_v1 as s31b,
)
from scripts.ops import (
    prepare_double_play_selection_evidence_v1 as s36,
)
from scripts.ops import (
    prepare_double_play_strategy_evidence_v1 as s37,
)
from src.experiments import double_play_meta_loops_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed
from src.research.longer_chronological_pit_acquisition_v1.archive_root import (
    located_runtime_evidence_20260520,
)

PINS = {
    "12": "f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded",
    "21": "3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580",
    "22": "fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7",
    "23": "8dd405f156d539b2fee8c4b1891e8e3e9b9d5c741251cb6743cdd2334528e88b",
    "31b": "aaab191360d6cfdacd0f43de9f14a706662e8ef1285d487c893d244f29cf0f1b",
    "32": "2292b757a9c5965abf5ffa7ca49cdf33493d38726415089681075e7daaed45a4",
    "33": "87d0245576c1e7648bb3a062087bd46e9d5dda479f12003531860a8c7391f3b6",
    "34": "57c00db0078d0da512acf9ee4259181255d73644c4437a7e5c7cefe093436496",
    "35": "437be03520722bcffae3e621d109f32f72f02c62352965559d40090e9aed9d63",
    "36": "10427bffecc06c28d0eb56df7b30c12982239a6f760ccf1d171dcfe2b12b01c7",
    "37": "f23964c77ef056fb8a5ea2bf352fe5dba513153ff467d96ac7e1059f2cab9042",
    "I10": "3f696968d7a8dab4616c5042fcda053367b3c9fb8a73b3172cd0117ecc6c2a5e",
}


def load(root, n):
    pattern = "Schritt-" + n + "-*.json*" if n != "I10" else "I10-Robustheit-*.json.gz"
    (path,) = root.glob(pattern)
    study.require(path.resolve() == path and path.is_file(), "PATH")
    raw = path.read_bytes()
    return read(json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw), PINS[n])


def originals(root):
    data = {n: load(root, n) for n in PINS}
    state = s35.prior.STATE
    for n, compute in {
        "23": lambda: s23.audit(data["12"], data["21"], data["22"], PINS["21"], PINS["22"]),
        "31b": lambda: s31b.prepare(root, data["31b"]["source"]),
        "32": lambda: s32.prepare(root, PINS["31b"]),
        "33": lambda: s33.prepare(state / "scheduled-test-slots-v1/inputs"),
        "34": lambda: s34.prepare(root),
        "35": lambda: s35.prepare(root),
        "36": lambda: s36.prepare(root, state),
        "37": lambda: s37.prepare(root),
    }.items():
        read(compute(), PINS[n])
        study.require(
            data[n]["authority"] == "NONE" and data[n]["productive_apply_authorized"] is False,
            "AUTHORITY",
        )
    study.require(
        data["23"]["registration_allowed"] is data["23"]["training_allowed"] is False
        and all(s["decision"]["ranking"] is None for s in data["I10"]["sessions"]),
        "GATE",
    )
    return data


def searches(data):
    cases = []
    counts = Counter()
    for r in data["23"]["cases"]:
        key = r["original"]
        case = data["12"]["cases"][key]
        session = r["session"]
        result = s23.read_result(session, key, case)
        state = s35.prior.STATE
        folder = (
            state
            / {
                "regular": "scheduled-learning-v1",
                "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
            }[case["origin"]]
        )
        path = folder / session / case["case"] / "research/offline-ddo-research" / key
        study.require(path.resolve() == path and path.is_relative_to(state), "PATH")
        steps = study.controls(path, case, result, r["B"]["stages"])
        for p in steps:
            counts[p["source"]] += 1
            if p["changed"] is not None:
                counts[p["status"]] += 1
                counts["CHANGED" if p["changed"] else "UNCHANGED"] += 1
        cases.append(
            dict(
                original=key,
                session=session,
                decision=r["decision"],
                request=case["request"],
                result=case["result"],
                steps=steps,
                assessment=r["B"]["assessment"],
                representation=r["C"],
            )
        )
    study.require(
        len({c["original"] for c in cases}) == len(cases) == len(data["12"]["cases"]), "COVERAGE"
    )
    return dict(
        cases=cases,
        counts=dict(counts),
        prior=data["23"]["counts"],
        reader="OPT",
        additional_benefit=None,
    )


def probes(data):
    groups = defaultdict(list)
    for old, flow in zip(data["31b"]["sessions"], data["32"]["sessions"], strict=True):
        session = flow["session"]
        groups["BAYES", session, "side"].extend(study.bayesian(old))
        for r in study.turnover(flow, old):
            groups["TURNOVER", session, str(r["minutes"])].append(r)
    for base, new, strategy in zip(
        data["34"]["sessions"],
        data["35"]["sessions"],
        data["37"]["evidence"]["body"]["sessions"],
        strict=True,
    ):
        session = base["session"]
        study.require(session == new["session"] == strategy["session"], "SESSION")
        for r in study.neighbors(new, s35.packets(base)[2]):
            groups["PATTERN", session, str(r["window"]) + "_" + r["feature"]].append(r)
        for r in study.strategy(strategy):
            groups["STRATEGY", session, r["feature"]].append(r)
    return [
        study.review(family, dict(session=session, factor=factor), rows)
        for (family, session, factor), rows in sorted(groups.items())
    ]


def contextual_returns(data):
    """Preserve non-Brier effects in their original units and keep both controls separate."""
    reports = []

    def add(family, key, unit, delta, source):
        d = None if delta is None else study.D(str(delta))
        study.require(d is None or d.is_finite(), "DELTA")
        reports.append(
            dict(
                family=family,
                key=key,
                unit=unit,
                change=str(d) if d is not None else None,
                source=digest(source),
                review="CHECK_MEASUREMENT"
                if d is None
                else "REVIEW_DETERIORATION"
                if d < 0
                else "REVIEW_NO_GAIN"
                if not d
                else "NEEDS_INDEPENDENT_TEST",
            )
        )

    for s in data["34"]["sessions"]:
        for clock, variants in s["comparison"]["variants"].items():
            if variants is None:
                add("EHLERS", [s["session"], clock], s["contract"]["quote_currency"], None, s)
                continue
            for period, v in variants.items():
                for baseline in ("pause", "all"):
                    add(
                        "EHLERS",
                        [s["session"], clock, period, baseline],
                        s["contract"]["quote_currency"],
                        v["vs_" + baseline],
                        v,
                    )
    for r in data["33"]["runs"]:
        groups = r["comparison"]["groups"]
        for field, unit in (("mean_bp", "MARK_BP"), ("continued", "COUNT")):
            delta = study.D(str(groups["straighter"][field])) - study.D(str(groups["other"][field]))
            add("KAUFMAN", [r["run"], field], unit, delta, r["comparison"])
    for frame in data["36"]["frames"]:
        screen = read(frame["screen"], frame["screen"]["sha256"])
        study.require(screen["missing"] and screen["comparison"] is None, "SELECTION")
        add("SELECTION", [screen["at"]], "ACCOUNT_NET", None, screen)
    add(
        "ROTATION",
        ["membership"],
        "ACCOUNT_NET",
        data["36"]["rotation_net"],
        data["36"]["rotation"],
    )
    for f in data["36"]["forecasts"]:
        study.require(
            f["absolute_error"] is None and not f["starter_consumption_proven"], "STARTER"
        )
        add("FORECAST", [f["state"]], "ABSOLUTE_ERROR", None, f)
    for key, h in data["37"]["evidence"]["body"]["history"].items():
        add(
            "COST_STRESS",
            [key],
            "PROFIT_FACTOR",
            study.D(str(h["stress"])) - study.D(str(h["regular"])),
            h,
        )
    return sealed(
        dict(
            reader="SELF_LEARNING_META",
            role="ARCHIVE_DIAGNOSTIC",
            reports=reports,
            authority="NONE",
            registration_allowed=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def macd():
    root = located_runtime_evidence_20260520()
    rows = {}
    for role, relative in (
        (
            "INVALIDATED_V1",
            "implementation/step29m_macd_v1_real_admissible_futures_economic_evaluation_v1_20260701T161757Z",
        ),
        (
            "INVALIDATED_V2",
            "implementation/step29m_macd_v1_real_admissible_futures_economic_reevaluation_v2_20260701T212345Z",
        ),
        (
            "V3",
            "economic/step29m_macd_v1_real_admissible_futures_economic_reevaluation_v3_after_risk_limits_rewire_single_rerun_v0_20260701T225645Z",
        ),
    ):
        path = root / relative / "EVALUATION_RUN_SUMMARY.json"
        study.require(not path.exists() or path.resolve() == path and path.is_file(), "PATH")
        rows[role] = dict(
            relative=relative,
            summary_sha256=sha256(path.read_bytes()).hexdigest() if path.exists() else None,
            integrity="UNCONFIRMED" if path.exists() else "MISSING",
        )
    return rows


def prepare(root):
    data = originals(root)
    b = searches(data)
    c = probes(data)
    selection = data["36"]
    strategies = data["37"]
    return sealed(
        dict(
            schema="double_play_meta_loops.i11.v1",
            sources=PINS,
            role="ARCHIVE_DIAGNOSTIC",
            B=b,
            C=c,
            kaufman=[
                dict(run=x["run"], comparison=x["comparison"], rank_changes=x["changed_first_five"])
                for x in data["33"]["runs"]
            ],
            ehlers=[
                dict(
                    session=x["session"],
                    currency=x["contract"]["quote_currency"],
                    shape=x["shape"],
                    comparison=x["comparison"],
                )
                for x in data["34"]["sessions"]
            ],
            rotation=dict(
                screens=[x["screen"] for x in selection["frames"]],
                membership=selection["rotation"],
                net=selection["rotation_net"],
                selection_net=selection["changed_selection_net"],
                forecasts=selection["forecasts"],
            ),
            strategy=dict(
                review=strategies["review"],
                history=strategies["evidence"]["body"]["history"],
                macd=macd(),
            ),
            feedback=study.research_return(b, c),
            contextual=contextual_returns(data),
            training_allowed=False,
            registration_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
            independent_improvement=None,
        )
    )


def verify(packet, anchor):
    body = read(packet, anchor)
    study.require(
        body["sources"] == PINS
        and body["role"] == "ARCHIVE_DIAGNOSTIC"
        and body["authority"] == "NONE"
        and body["training_allowed"]
        is body["registration_allowed"]
        is body["productive_apply_authorized"]
        is False
        and body["independent_improvement"] is None,
        "BLOCK",
    )
    study.require(study.research_return(body["B"], body["C"]) == body["feedback"], "FEEDBACK")
    return body


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    with localcontext(Context()):
        report = prepare(args.archive.resolve(strict=True))
        anchor = report["sha256"]
        verify(report, anchor)
        if args.verify:
            verify(json.loads(gzip.decompress(args.verify.read_bytes())), anchor)
            print(json.dumps(dict(verified=anchor)))
        else:
            print(json.dumps(report, sort_keys=True, allow_nan=False, separators=(",", ":")))
