"""Audit historical eligibility only. This reader cannot switch a pointer."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_test_reference_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed, ROLES
from src.experiments.double_play_test_reference_v1 import require

ORIGINALS = (
    Path(__file__).resolve().parents[2]
    / "docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals"
)
FILES = {
    "self_learning_master_core_bound.original.txt": "77eb523b165d3f534c10da86e55f105c10c3f91629d0a19795f2a5eeb02b6219",
    "SL06-CANONICAL_CHAMPION_CHALLENGER_V1.original.txt": "c7626f1ac82a0ae0ae6b3ec4fa3b34f29ac6180f3c7e3671f6e0ccbd8d8da11d",
}


def historical(record, locked, paper, judgment):
    packet = locked["pair"]
    pair = read(packet, packet["sha256"])
    trace = study.lock.owner.ReplayTraceV1.model_validate(
        judgment["gvef"]["domain"]["context"]["replay_trace"]
    )
    proof = study.cycle.mechanism(pair, judgment, trace)
    require(
        record["session"] == locked["session"] == paper["session"] == judgment["claim"]["session"]
        and record["question"] == pair["question"]
        and record["system"] == proof["receipt"]
        and record["mechanism"] == proof
        and proof["economic_status"] == locked["economic"] == "BLOCKED"
        and paper["role"] == "HISTORICAL_ONLY"
        and paper["registered"] is False
        and paper["currency"] == record["currency"] == pair["compatibility"]["currency"]
        and paper["instrument"] == pair["compatibility"]["instrument"]
        and record["economic"] == paper["effect"] == judgment["judgements"]["net_effect"],
        "HISTORY",
    )
    for role in ROLES:
        require(
            record["follow"][role]["path"]
            == paper["accounts"][role]["path"]
            == judgment["claim"]["paths"][role],
            "PATH",
        )
    for case, original in zip(record["cases"], judgment["cases"], strict=True):
        require(
            case["gvef_case"] == digest(original)
            and case["actions"] == original["actions"]
            and case["decision"] == original["decision"],
            "CASE",
        )
    return dict(
        session=record["session"],
        instrument=paper["instrument"],
        currency=paper["currency"],
        pair=packet["sha256"],
        question=pair["question"],
        arms=pair["arms"],
        gvef=proof["receipt"],
        scope=proof["scope"],
        judgment=locked["judgment"],
        cases=len(record["cases"]),
        historical_only=record["economic"],
        decision="WAIT",
        reason="NO_REGISTERED_INDEPENDENT_CONFIRMATION",
        proposal=None,
    )


def prepare(args):
    for name, expected in FILES.items():
        raw = (ORIGINALS / name).read_bytes()
        require(
            sha256(raw).hexdigest() == expected
            and b"AUTONOMOUS_CHAMPION_SWAP=false" in raw.splitlines(),
            "MASTER",
        )
    c = read(json.loads(args.cycle.read_bytes()), args.trusted_cycle)
    p = read(json.loads(args.paper.read_bytes()), c["source"])
    s = read(json.loads(args.shadow.read_bytes()), p["source"])
    gate = read(json.loads(args.lock.read_bytes()), p["lock"])
    judgment = report(args.judgment, p["review"])
    require(
        c["schema"] == "double_play_history_cycle.v1"
        and c["independent_confirmation"] is None
        and c["status"] == p["status"] == s["status"] == "WAIT_FOR_REGISTERED_SHADOW_1"
        and p["registered_pairs"] == s["measurements"] == s["orders"] == 0
        and gate["order"] is None
        and p["lock"] == s["source"]
        and gate["review"] == p["review"]
        and all(
            x["authority"] == "NONE" and x["productive_apply_authorized"] is False
            for x in (gate, s, p, c)
        )
        and [m["session"] for m in c["missing"]] == [x["session"] for x in s["sessions"]],
        "ELIGIBILITY",
    )
    rows = [
        historical(*values)
        for values in zip(
            c["sessions"], gate["sessions"], p["sessions"], judgment["sessions"], strict=True
        )
    ]
    require(sum(row["cases"] for row in rows) == c["counts"]["cases"] and rows, "COVERAGE")
    return sealed(
        dict(
            schema="double_play_test_reference_history.v1",
            **study.boundary(),
            source=args.trusted_cycle,
            master=FILES,
            registered_pairs=p["registered_pairs"],
            shadow_measurements=s["measurements"],
            missing=len(c["missing"]),
            sessions=rows,
            required_reviews=list(study.DOMAINS),
            validation=None,
            permission=None,
            reference_change=None,
            rollback=None,
            first_decision=None,
            status="WAIT_FOR_REGISTERED_SHADOW_1",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("judgment", "lock", "shadow", "paper", "cycle"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--trusted-cycle", required=True)
    print(
        json.dumps(
            prepare(parser.parse_args()), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    )
