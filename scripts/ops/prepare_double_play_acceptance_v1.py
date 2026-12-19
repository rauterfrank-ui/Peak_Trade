"""I15 offline acceptance. Explicit reproduction runs only the named offline controls."""

import argparse
from collections import defaultdict
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from scripts.ops import prepare_double_play_final_audit_v1 as original
from scripts.ops import prepare_double_play_test_recovery_v1 as recovery
from src.experiments import double_play_acceptance_v1 as study
from src.experiments.double_play_acceptance_v1 import require
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = "b15ce827dd992551acdfedfa2f8d48a57f261132"
PLAN = "0a57c24969be803e148da92844f7c59d06a7c7e6c9bb41fe016e651d4fa745d5"
I15_PACKET = "ce2907a919318f7275c5dde218c3d94ee40cfb54ae8b324fb333495d9141a234"
I15_REVISION = "30a0354581fd14666e6c6c9b2aad8e9722525359"
I22_REVISION = "3800bbd6ad49f13ba2cb788637d7336e86eff184"
I43_MERGE = "b1175486cedc6f7e5a2289547411ee7657fa444c"
MOVEMENT = "src/ops/portfolio_capital_reservation_budget_v1/absolute_movement_cost_v1.py"
I33_REHEARSAL_TEST = "f1600fa6e2219d846dca98179347eaa0a4b7edbad77ea2eadf9e4b6d653d2163"
HISTORY = "3f4fdbafc337716d8228edd45aba113564de9d83a452307760d2f6c0070c1dca"
PINS = {
    "I01": "d7ec0d09df7a7bc946fdf6884bc18b9b2cd74bd29770ce806f3c21120f732074",
    "I07": "8d14f82ef73d9e4d7d901cfb73405462c75695299c557a7d0df823a2eb87d942",
    "I08": "edb55cd8c563c272ce66e0522dca41c31ea3229eb2f5b1aa769265b83826676d",
    "I09": "77b54a97fc4d1538a7de2e7ef2c15c550bd547c616252d2c184c9d0ddb308684",
    "I10": recovery.PINS["I10"],
    "I11": "d89d6a8a54f0bd62801fbe14e260910d8948b2a223138ca6628d30bb6eaa71c1",
    "I12": recovery.PINS["I12"],
    "I13": recovery.PINS["I13"],
    "I14": recovery.I14_PACKET,
}
FILES = {
    "I02": "tests/experiments/test_offline_learning_permissions_v1.py",
    "I03": "tests/ops/test_double_play_delivery_audit_v1.py",
    "I04": "tests/ops/test_slot_fixed_value_isolation_v1.py",
    "I05": "tests/ops/test_individual_slot_sources_v1.py",
    "I06": "tests/ops/test_double_play_split_v1.py",
    **{
        key: f"tests/ops/test_double_play_{name}_v1.py"
        for key, name in zip(
            (
                "I07",
                "I08",
                "I09",
                "I10",
                "I11",
                "I12",
                "I13",
                "I14",
                "plan",
                "judge",
                "regime",
                "offline",
                "audit",
            ),
            (
                "preregistration",
                "learning_intake",
                "forecast_loop",
                "robustness_review",
                "meta_loops",
                "independent_study",
                "synchronized_portfolio",
                "test_recovery",
                "measurement_plan",
                "challenger",
                "regime",
                "offline_cycle",
                "final_audit",
            ),
            strict=True,
        )
    },
    "meta": "tests/evaluation/golden_vectors/test_measured_learning_reference_v1.py",
    "kaufman": "tests/research/test_cross_sectional_path_efficiency_continuation_v1_score_and_selection_v1.py",
}


def blob(rev, path, root=ROOT):
    return subprocess.check_output(["git", "show", rev + ":" + path], cwd=root)


def checked(path):
    require(path.is_file() and path.resolve() == path, "PATH")
    return path.read_bytes()


def sha(raw):
    return sha256(raw).hexdigest()


def controls():
    """Only invoked on explicit reproduction. No persisted cache or mutable report path."""
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "controls.xml"
        env = dict(
            os.environ,
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTEST_ADDOPTS="",
            PYTHONDONTWRITEBYTECODE="1",
        )
        subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "-p",
                "no:cacheprovider",
                "--junitxml",
                str(xml),
                *FILES.values(),
            ],
            cwd=ROOT,
            env=env,
            stdout=None,
            check=True,
        )
        identifiers = {p[:-3].replace("/", "."): k for k, p in FILES.items()}
        rows = defaultdict(list)
        for t in ET.parse(xml).iter("testcase"):
            require(len(t) == 0, "TEST_FAILED_OR_SKIPPED")
            rows[identifiers[t.attrib["classname"]]].append(t.attrib["name"])
        return {key: sorted(items) for key, items in rows.items()}


def revisions():
    names = subprocess.check_output(
        [
            "git",
            "rev-list",
            "--reverse",
            "--first-parent",
            "e876eb0ac77b9371223e46152a2f76734e7daa9f.." + study.BASE,
        ],
        cwd=ROOT,
        text=True,
    ).splitlines()
    result = {f"I{i:02}": r for i, r in enumerate(names, 2)}
    require(len(names) == 13 and names[-1] == study.BASE, "REVISION")
    result["I01"] = "6d1267a899651ef8290f17cb53620e919b87e6b2"
    return result


def code():
    result = {}
    for path in [
        *FILES.values(),
        "scripts/ops/prepare_double_play_final_audit_v1.py",
        "src/experiments/double_play_final_audit_v1.py",
        "src/experiments/offline_learning_permissions_v1.py",
        "docs/ops/specs/SLOT_FIXED_VALUE_AUDIT_I04_V1.md",
    ]:
        raw = checked(ROOT / path)
        # I21/I22 changed how the negative control reseals a challenger.
        # I33 binds the rehearsal fixture to both registrations and the approved switch.
        require(
            blob(study.BASE, path) == raw
            or (path == FILES["I02"] and blob(I22_REVISION, path) == raw)
            or (path == FILES["I14"] and sha(raw) == I33_REHEARSAL_TEST),
            "CODE_DRIFT",
        )
        result[path] = sha(raw)
    for path in (Path(__file__), Path(study.__file__)):
        result[str(path.relative_to(ROOT))] = sha(checked(path))
    return result


def unpack(raw):
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


def previous(archive, desktop, blueprint):
    """Use the archived plan bytes, never replace today's plan with them."""
    (file,) = archive.glob("Schritt-39-*.json.gz")
    report = read(unpack(checked(file)), HISTORY)
    require(digest(report["sources"]) == original.ROOT, "SOURCES")
    docs = {}
    texts = {}
    for name, pin in report["sources"].items():
        if name.startswith("Schritt-"):
            raw = checked(archive / name)
        else:
            raw = (
                checked(blueprint)
                if name == blueprint.name
                else blob(DESKTOP, "PeakTrade-Stufenplan-2026-12-16/" + name, desktop)
            )
        require(sha(raw) == pin, "SOURCE_" + name)
        if not name.startswith("Schritt-"):
            texts[name] = raw.decode().splitlines()
            continue
        n = name.split("-")[1]
        if n not in (
            "11",
            "12",
            "16",
            "17",
            "18",
            "19",
            "20",
            "21",
            "22",
            "23",
            "24",
            "25",
            "26",
            "27",
            "28",
            "38",
        ):
            continue
        if n == "16" and not name.endswith(".gz"):
            continue
        packet = unpack(raw)
        require(n not in docs, "DUPLICATE")
        docs[n] = read(packet, packet["sha256"]) if "body" in packet else packet
    register = texts["Register.md"]
    blue = texts[blueprint.name]
    require(original.values(register, blue) == report["values"], "VALUES")
    rebuilt = original.audit(docs, register, blue)
    require(digest(rebuilt) == digest({k: report[k] for k in rebuilt}), "AUDIT")
    return report, docs


def _value_source(path):
    original = blob(study.BASE, path)
    current = checked(ROOT / path)
    reader = recovery.forecast_loop
    if path == reader.ACCOUNTING and current != original:
        # I15 reports the sealed coordinates. I62 moves value 99 from line 205
        # to 228 without changing any line of the risk_state implementation.
        require(
            sha(original) == reader.PLAN_ACCOUNTING
            and sha(current) == reader.I62_ACCOUNTING
            and original.splitlines()[195:235] == current.splitlines()[218:258],
            "VALUE_DRIFT",
        )
        return original.decode().splitlines()
    if path == MOVEMENT:
        # I43 changed only the demo registration receipt, not fixed value 98.
        old = b"demo_registration=asdict(registration),"
        new = b"demo_registration=registration.record_v1(),"
        require(
            original.count(old) == 1
            and original.replace(old, new) == blob(I43_MERGE, path) == current,
            "VALUE_DRIFT",
        )
    else:
        require(original == current, "VALUE_DRIFT")
    return current.decode().splitlines()


def inventory(rows):
    source = checked(ROOT / "docs/ops/specs/SLOT_FIXED_VALUE_AUDIT_I04_V1.md").decode()
    files = {}
    result = []
    for line in source.splitlines():
        if line.startswith("### `"):
            path = line.split("`")[1]
        if not re.match(r"^\| \d+ \| \d+ \| `", line):
            continue
        n, pos, value, unit, origin, slots, reason = map(str.strip, line[1:-1].split("|"))
        r = rows[len(result)]
        require(
            path == r["path"]
            and int(n) == len(result) + 1
            and value.strip("`").replace(" ", "") == r["value"],
            "VALUE_ID",
        )
        if path not in files:
            files[path] = _value_source(path)
        text = files[path]
        require(text[int(pos) - 1].strip() == r["source"], "VALUE_LOCATION")
        result.append(
            dict(
                r,
                number=int(n),
                current_line=int(pos),
                classification=unit,
                first_reference=origin.strip("`"),
                tested_slots=slots,
                interpretation=reason,
                current_occurrences=[i for i, t in enumerate(text, 1) if t.strip() == r["source"]],
            )
        )
    require(len(result) == len(rows) == 204 and len(files) == 66, "INVENTORY")
    return result


def prepare(archive, desktop, blueprint, handover, *, tests):
    before = code()
    rev = revisions()
    require(
        set(tests) == set(FILES) and all(v and v == sorted(set(v)) for v in tests.values()),
        "CONTROLS",
    )
    intro = checked(handover)
    require(sha(intro) == PINS["I01"], "HANDOVER")
    start = json.loads(intro)
    require(
        start["authority"] == "NONE"
        and start["revision"] == start["receiver"]["revision"] == rev["I01"]
        and start["receiver"]["state"] == "POLL_OK"
        and not start["receiver"]["runs"],
        "OPERATIONS",
    )
    plan = checked(desktop / "PeakTrade-Stufenplan-2-Integration-2026-12-17.md")
    require(sha(plan) == PLAN, "INTEGRATION_PLAN")
    report, docs = previous(archive, desktop, blueprint)
    values = inventory(report["values"])
    packets = {}
    for key in PINS:
        if key == "I01":
            continue
        (p,) = [p for p in archive.glob(key + "-*.json*") if "Einzel" not in p.name]
        packets[key] = unpack(checked(p))
    items = study.links(docs, packets, PINS)
    recovery.verify_reference(packets["I14"], recovery.prepare(archive))
    proofs, examples = study.reproduce(report, docs, items["I09"], items["I11"], items["I14"])
    robustness = study.robustness(report, items["I10"], docs)
    master = study.master(report["master"], plan.decode().splitlines(), tests, rev)
    defects = study.challenges(docs, report, items["I10"])
    require({row["control_step"] for row in master} == set(defects), "CONTROLS")
    claims = study.outcomes(items, proofs, report, tests)
    early = [
        study.covered(tests, "I03", "manual_does_not_replace_schedule_or_retry"),
        study.covered(tests, "I04", "isolated_legacy_changes"),
        study.covered(tests, "I04", "current_costs_and_margin_are_individually_effective"),
        study.covered(tests, "I05", "strict_prefix_even_at_one_nanosecond_and_no_future_digest"),
        study.covered(tests, "I06", "refusal_cannot_undo_close_and_only_new_size_can_turn"),
    ]
    require(code() == before, "DRIFT")
    return sealed(
        dict(
            schema=study.VERSION,
            base=study.BASE,
            code=before,
            revisions=rev,
            original=HISTORY,
            sources=report["sources"],
            plan=PLAN,
            plan_revision=DESKTOP,
            inputs=PINS,
            handover=dict(
                paths=len(start["verified_paths"]),
                bindings=start["bindings"],
                services=len(start["services"]),
                state=start["receiver"]["state"],
                utc=start["utc"],
                journal=start["journal_unchanged"],
            ),
            values=values,
            tests=tests,
            test_files=FILES,
            initial_controls=early,
            rejected_defects=defects,
            master=master,
            claims=claims,
            robustness=robustness,
            examples=examples,
            cases=proofs,
            previous_claims=report["claims"],
            legacy=dict(
                ehlers=items["I10"]["ehlers"],
                kaufman=items["I10"]["kaufman"],
                meta=study.covered(tests, "meta", "wrong_population_or_provenance_is_rejected"),
            ),
            reviewer="Codex",
            second_review=None,
            authority="NONE",
            registration_allowed=False,
            training_allowed=False,
            productive_apply_authorized=False,
            order_effect="NONE",
        )
    )


def verify_saved(saved, report, *, trusted):
    """Check I15 at its own revision, then compare the entire rebuilt result."""
    if trusted != I15_PACKET:
        return study.verify(saved, report, trusted=trusted)
    archived = read(saved, I15_PACKET)
    body = report["body"]
    require(digest(report) == digest(sealed(body)), "REPLAY_SEAL")
    paths = (FILES["I02"], str(Path(__file__).relative_to(ROOT)))
    if FILES["I14"] in archived["code"]:
        paths += (FILES["I14"],)
    original = {path: sha(blob(I15_REVISION, path)) for path in paths}
    require(all(archived["code"][p] == original[p] for p in paths), "SOURCE")
    # Keep both generations attributable. No changes to the historical tests,
    # rights, results, other source hashes or reviewer fields are admissible.
    current = code()
    require(body["code"] == current, "DRIFT")
    expected = sealed(dict(body, code={**current, **original}))
    result = study.verify(saved, expected, trusted=trusted)
    return dict(
        result,
        replay_sha256=report["sha256"],
        original_revision=I15_REVISION,
        source_changes={
            p: dict(historical=original[p], current=current[p])
            for p in paths
            if original[p] != current[p]
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--desktop", type=Path, default=Path.home() / "Desktop")
    parser.add_argument(
        "--blueprint",
        type=Path,
        default=Path.home()
        / "Downloads/PeakTrade-Blueprint-Marktversorgung-und-Instrumentauswahl.md",
    )
    parser.add_argument(
        "--handover",
        type=Path,
        default=Path.home()
        / ".local/state/peak_trade/scheduled-test-slots-v1/verification/A-6d1267a89-20261217/final.json",
    )
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted")
    parser.add_argument(
        "--reproduce",
        action="store_true",
        help="Run the fixed offline test set before comparing the findings.",
    )
    parser.add_argument("--case", choices=("positiv", "negativ", "abgelehnt", "offen"))
    args = parser.parse_args()
    require(bool(args.verify) == bool(args.trusted) and (args.verify or args.reproduce), "MODE")
    saved = unpack(checked(args.verify.resolve(strict=True))) if args.verify else None
    if args.verify:
        read(saved, args.trusted)
    code()
    cases = controls() if args.reproduce else saved["body"]["tests"]
    report = prepare(
        args.archive.resolve(strict=True),
        args.desktop.resolve(strict=True),
        args.blueprint.resolve(strict=True),
        args.handover.resolve(strict=True),
        tests=cases,
    )
    result = verify_saved(saved, report, trusted=args.trusted) if saved is not None else report
    if saved is not None:
        result["controls_executed"] = args.reproduce
    if args.case:
        result = report["body"]["examples"][args.case]
    print(json.dumps(result, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
