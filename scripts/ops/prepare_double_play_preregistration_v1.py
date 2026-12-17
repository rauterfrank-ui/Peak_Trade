"""Read the pinned historical evidence and emit two diagnostics. Cannot issue a trial."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha1, sha256
import json
from pathlib import Path
import platform
import subprocess
from types import SimpleNamespace

from scripts.ops import prepare_double_play_comparison_lock_v1 as prior
from scripts.ops import prepare_double_play_measurement_plan_v1 as registration
from src.experiments import double_play_preregistration_v1 as plan

ROOT = registration.ROOT
REVIEW17 = "a7bfee13d75cc4d44f1bd0f59df92184704f190a0af7bec24ee44d712f59c34d"
ORIGINAL = "11ed929a062189ae5180a61634bf79951e28a93e957fe33753dbfe64aaa7261c"
EXTRA = {
    "entry_position_exit_logic": [
        "src/ops/exit_policy_producer_binding_v1/constants_v1.py",
        "src/ops/exit_policy_producer_binding_v1/host_binding_v1.py",
        "src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/hardening_cycle_bridge_v2.py",
        "src/ops/exit_policy_producer_binding_v1/producers_v1.py",
    ],
    "portfolio": [
        "src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/idempotent_portfolio_v2.py"
    ],
    "feature_pipeline": [
        "src/experiments/canonical_experiment_identity_v1.py",
        "scripts/ops/prepare_double_play_preregistration_v1.py",
        "scripts/ops/prepare_double_play_comparison_lock_v1.py",
    ],
    "double_play_logic": [
        "src/experiments/double_play_" + s + "_v1.py"
        for s in (
            "preregistration",
            "comparison_lock",
            "split",
            "individual_economics",
            "profit_guard",
            "full_cycle",
            "paths",
            "shadow_signal",
            "paper_pair",
            "scope_probe",
            "challenger",
        )
    ],
}


def _components(revision):
    """Match the exact bytes used for each digest to a tracked regular Git blob."""
    groups = {k: paths + EXTRA.get(k, []) for k, paths in registration.FILES.items()}
    paths = sorted(set().union(*groups.values()))
    tree = subprocess.check_output(["git", "ls-tree", "-rz", revision, "--", *paths], cwd=ROOT)
    objects = {}
    for entry in tree.split(b"\0"):
        if entry:
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.split()
            plan.require(kind == b"blob" and mode in (b"100644", b"100755"), "GIT_FILE")
            objects[name.decode()] = oid.decode()
    plan.require(set(objects) == set(paths), "GIT_PATHS")
    hashes = {}
    for name in paths:
        path = ROOT / name
        plan.require(path.resolve() == path and path.is_file(), "SOURCE_PATH")
        data = path.read_bytes()
        # Git uses SHA-1 for object IDs here. Research records retain SHA-256.
        oid = sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        plan.require(oid == objects[name], "GIT_CONTENT")
        hashes[name] = sha256(data).hexdigest()
    return {k: {p: hashes[p] for p in members} for k, members in groups.items()}


def source():
    code = registration._clean()
    components = _components(code.git_sha)
    plan.require(registration._clean() == code, "CHANGED")
    return dict(
        revision=code.git_sha,
        components=components,
        environment=dict(
            python_version=platform.python_version(),
            python_implementation=platform.python_implementation(),
        ),
    )


def _find(root, step):
    (path,) = root.glob("Schritt-" + step + "-*.json*")
    plan.require(path.is_file() and not path.is_symlink(), "ARCHIVE")
    return path


def control(session):
    """Check each actual profit signal and its direction. No inference from duplicates."""
    rows = []
    for row in session["rows"]:
        side = row["exit_inputs"]["existing_position_side"]
        entry, mark = Decimal(row["entry_price"]), Decimal(str(row["mark"]))
        plan.require(
            side == row["side"]
            and Decimal(row["contracts"]) != 0
            and (Decimal(row["contracts"]) > 0) == (side == "long"),
            "SIDE",
        )
        triggered = plan.original_signal(side, entry, mark)
        plan.require(row["exit_inputs"]["profit_protection_signal"] is triggered, "PROFIT_INPUT")
        move = mark - entry if side == "long" else entry - mark
        rows.append(
            dict(
                decision=row["decision"],
                side=side,
                entry=str(entry),
                mark=str(mark),
                move=str(move),
                triggered=triggered,
            )
        )
    return dict(
        session=session["session"],
        instrument=session["contract"]["symbol"],
        counts=dict(Counter(r["side"] for r in rows)),
        observations=len(rows),
        maximum_move=str(max(Decimal(r["move"]) for r in rows)),
        triggers=sum(r["triggered"] for r in rows),
        trace=plan.digest(rows),
    )


def historical(root):
    """Check original bytes and historical Git objects separately from current files."""
    raw = _find(root, "11").read_bytes()
    plan.require(sha256(raw).hexdigest() == ORIGINAL, "PLAN11_BYTES")
    record = json.loads(raw)
    prepared = record["prepared"]
    v = prepared["plan"]
    report = plan.read(json.loads(_find(root, "24").read_bytes()), plan.REPORT24)
    judgment = prior.report(_find(root, "17"), REVIEW17)
    plan.require(
        report["plan"] == prepared["plan_id"] == judgment["source"]["plan"]
        and report["seal"] == plan.PLAN11
        and report["independent_test_allowed"] is False,
        "LINK",
    )
    seven, eight, nine = (_find(root, i) for i in ("07", "08", "09"))
    archive = v["pairs"][0]["dataset"]["archive"]
    original = registration.step10._read(nine, archive, "schritt09.paper.1")
    history = registration.step10._read(seven, original["sources"][0], "peaktrade.step07.v1")
    assignment = registration.step10.prepare(seven, eight, nine, archive)
    expected = {}
    drift = set()
    bindings = []
    for s, h, n, pair in zip(
        assignment["body"]["sessions"],
        history["sessions"],
        original["sessions"],
        v["pairs"],
        strict=True,
    ):
        binding = registration._bindings(s, h, n)
        for group, values in binding["components"].items():
            # Only the source hashes come from the historical tree. Everything
            # else, including profile and original session blobs, is re-read.
            for path, current in values["current_sha256"].items():
                if path not in expected:
                    blob = subprocess.check_output(
                        ["git", "show", v["git_sha"] + ":" + path], cwd=ROOT
                    )
                    expected[path] = sha256(blob).hexdigest()
                plan.require(
                    pair["bindings"][group]["current_sha256"][path] == expected[path], "GIT"
                )
                if current != expected[path]:
                    drift.add(path)
                values["current_sha256"][path] = expected[path]
        bindings.append(binding)
    code = SimpleNamespace(
        git_sha=v["git_sha"], working_tree_status="CLEAN", dirty_paths_digest=None
    )
    rebuilt = plan.historical.assemble(
        assignment, original["sessions"], bindings, code, v["environment"]
    )
    views = {}
    for role in ("OPT", "GVEF"):
        view = plan.historical.read_plan(
            record,
            expected=rebuilt,
            trusted_seal=plan.PLAN11,
            reader=role,
            created_at_ns=report["reviewed_ns"],
        )
        plan.require(view["independent_test_allowed"] is False, "HISTORICAL_ONLY")
        views[role] = plan.digest(view["input_view"])
    return dict(
        plan_id=rebuilt["plan_id"],
        archive_sha256=ORIGINAL,
        revision=v["git_sha"],
        environment=v["environment"],
        files=len(expected),
        current_source_drift=sorted(drift),
        readers=views,
        control=[control(h) for h in history["sessions"]],
        authority="NONE",
        independent_test_allowed=False,
    )


def prepare(root):
    snapshot = source()
    proof = historical(root)
    plan.require(source() == snapshot, "CHANGED")
    return plan.sealed(
        dict(
            history=proof,
            drafts={q: plan.draft(q, snapshot) for q in plan.QUESTIONS},
            authority="NONE",
            independent_test_allowed=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(prepare(parser.parse_args().archive), sort_keys=True, allow_nan=False))
