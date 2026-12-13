"""Prepare the fixed staggered five-slot procedure offline; start only with a later bundle.

Preparation neither assigns T0 nor writes any session root. Fresh entry files
are consumed at each offset through their original owners, never relabelled.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time

from scripts.ops.run_btc_demo_bounded_host_v1 import prepare_btc_demo_host_v1
from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.ops.nonlive_write_paths_v1 import (
    paper_write_paths_v1,
    require_nonlive_write_paths_v1,
    shadow_write_paths_v1,
)
from src.ops.btc_demo_bounded_host_v1 import BtcDemoHostStartV1
from src.ops.btc_demo_session_control_v1 import SLOT3_TESTNET_DURATION_SECONDS
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import (
    INITIAL_ASSIGNMENT_POLICY,
)
from src.ops.ranked_slot_run_source_v1 import (
    read_ranked_run_slot_v1,
    current_global_run_config_v1,
    read_paper_entry_admission_v1,
    read_shadow_entry_admission_v1,
)

REPO = Path(__file__).resolve().parents[2]
SLOTS = (
    (1, "UP-USDT-SWAP", "SHADOW", 0, 120),
    (2, "UP-USD_UM_XPERP-310919", "PAPER_EXCHANGE", 20, 120),
    (3, "BTC-USD_UM_XPERP-310328", "TESTNET", 40, SLOT3_TESTNET_DURATION_SECONDS // 60),
    (4, "PIEVERSE-USDT-SWAP", "SHADOW", 60, 120),
    (5, "OL-USD_UM_XPERP-310912", "PAPER_EXCHANGE", 80, 60),
)
MODULES = {
    "SHADOW": "scripts.ops.run_i17_shadow_learning_companion_v1",
    "PAPER_EXCHANGE": "scripts.ops.run_zkp_lane1_paper_v1",
    "TESTNET": "scripts.ops.run_btc_demo_bounded_host_v1",
}


MODES = {"SHADOW": "observe", "PAPER_EXCHANGE": "run", "TESTNET": None}


def read(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("FIVE_SLOT_CANONICAL_PATH_REQUIRED")
    return json.loads(path.read_bytes())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def command(module, arguments, mode=None):
    result = [str(REPO / "scripts/pt"), "-m", module]
    if mode:
        result.append(mode)
    for name, value in arguments.items():
        result.append(name)
        if value is not None:
            result.append(str(value))
    return result


def _testnet_input_paths(slot, config_path, config):
    return (
        slot["prepared"],
        str(config_path),
        config["fixed_pin"]["instrument_source"],
        config["entry_budget_policy_path"],
    )


def _prepare_testnet_slot(slot, producer, repository_sha, retain):
    args = producer["arguments"]
    # A fresh plan may reuse the host config from an older preparation.
    # Never dispatch its former learning wrapper or its campaign arguments.
    valid_template = (producer["module"] == MODULES["TESTNET"] and set(args) == {"--config"}) or (
        producer["module"] == "scripts.ops.run_btc_demo_learning_session_v1"
        and set(args) == {"--config", "--campaign-draft"}
    )
    require(valid_template and not producer.get("mode"), "FIVE_SLOT_DEMO_HOST_REQUIRED")
    config_path = Path(args["--config"])
    config = read(config_path)
    require(config["repository_sha"] == repository_sha, "FIVE_SLOT_DEMO_REVISION_CHANGED")
    host = prepare_btc_demo_host_v1(config)
    require(not host["source_blockers"], "FIVE_SLOT_DEMO_SOURCE_BLOCKED")
    require(
        (host["session_id"], host["lane_id"], host["native_id"], host["duration_seconds"])
        == (slot["session_id"], slot["lane_id"], slot["native_id"], slot["duration_seconds"]),
        "FIVE_SLOT_DEMO_HOST_SCOPE_MISMATCH",
    )
    for path in _testnet_input_paths(slot, config_path, config):
        retain(path)
    state = Path(config["testnet_root"]).parent
    return {
        **slot,
        "producer": {"module": MODULES["TESTNET"], "arguments": {"--config": str(config_path)}},
        "entry_input": str(state / "authorization/start-inputs.json"),
    }


def shadow_observation_producer_v1(producer):
    require(
        producer["module"] == MODULES["SHADOW"] and producer["mode"] in {"run", "observe"},
        "FIVE_SLOT_SHADOW_OBSERVATION_REQUIRED",
    )
    follow_up = {"--companion-root", "--o4-instrument-binding", "--gvef-campaign"}
    return {
        "module": producer["module"],
        "mode": "observe",
        "arguments": {k: v for k, v in producer["arguments"].items() if k not in follow_up},
    }


def session_state_v1(archive, session, surface):
    suffix = Path("sources") / ("paper" if surface == "PAPER_EXCHANGE" else "shadow") / session
    if surface == "SHADOW":
        suffix /= "evidence"
    require(
        session
        and Path(session).name == session
        and archive == archive.resolve()
        and archive.parts[-len(suffix.parts) :] == suffix.parts,
        "FIVE_SLOT_SESSION_ARCHIVE_MISMATCH",
    )
    state = archive.parents[len(suffix.parts) - 1]
    require(state.name == session, "FIVE_SLOT_SESSION_ARCHIVE_MISMATCH")
    return state


def _planned_native_id(number, fixed_native, prepared_path):
    if number == 3 or prepared_path is None:
        return fixed_native
    config = read(Path(prepared_path).parent / "slot.json")
    if config.get("assignment_policy") != INITIAL_ASSIGNMENT_POLICY:
        return fixed_native
    require(config["lane"] == f"LANE_{number}", "FIVE_SLOT_FOREIGN_RANKING_LANE")
    return read_ranked_run_slot_v1(config).instrument.venue_native_inst_id


def _planned_slots(ranking_slots_only):
    return tuple(s for s in SLOTS if not ranking_slots_only or s[0] != 3)


def prepare_v1(
    folder, *, now=None, global_sources=None, fixed_test_cohort=False, ranking_slots_only=False
):
    folder = folder.resolve(strict=True)
    code = inspect_code_provenance_v1(REPO)
    slots, hashes = [], {}

    def retain(path):
        path = Path(path)
        read(path) if path.suffix == ".json" else path.read_bytes()
        hashes[str(path)] = sha256(path.read_bytes()).hexdigest()

    require(not ranking_slots_only or fixed_test_cohort, "FOUR_SLOT_FIXED_COHORT_REQUIRED")
    schedule = _planned_slots(ranking_slots_only)
    for number, native, surface, offset, minutes in schedule:
        lane = folder / f"LANE_{number}"
        prepared = read(lane / "vorbereitung.json")
        global_config = None
        if number != 3:
            template = read(lane / "slot.json")
            if fixed_test_cohort:
                require(
                    global_sources is None
                    and template.get("assignment_policy") == INITIAL_ASSIGNMENT_POLICY,
                    "PREPARED_GLOBAL_SELECTION_REQUIRED",
                )
            sources = global_sources
            if (
                sources is None
                and template.get("assignment_policy") == INITIAL_ASSIGNMENT_POLICY
                and "n5_source" in template
            ):
                sources = {
                    key: template["n5_source"][key]
                    for key in ("topology_root", "ranking_root", "universe_root")
                }
            if sources is not None:
                global_config = current_global_run_config_v1(
                    template,
                    **sources,
                    revision=template["n5_source"]["repository_sha"]
                    if fixed_test_cohort
                    else code.git_sha,
                )
        native = (
            global_config["native_instrument_id"]
            if global_config is not None
            else _planned_native_id(number, native, lane / "vorbereitung.json")
        )
        producer = prepared["producer"]
        require(
            (
                prepared["slot"],
                prepared["instrument"],
                prepared["modus"],
                prepared["versatz_min"],
                prepared["laufzeit_min"],
                prepared["startzeit"],
            )
            == (
                number,
                template["native_instrument_id"] if global_config is not None else native,
                surface,
                offset,
                minutes,
                None,
            ),
            "FIVE_SLOT_FIXED_PLAN_CHANGED",
        )
        slot = dict(
            number=number,
            lane_id=f"LANE_{number}",
            session_id=prepared["sitzung"],
            native_id=native,
            surface=surface,
            offset_seconds=offset * 60,
            duration_seconds=minutes * 60,
            prepared=str(lane / "vorbereitung.json"),
            **({"global_slot_config": global_config} if global_config is not None else {}),
        )
        if surface == "TESTNET":
            slots.append(_prepare_testnet_slot(slot, producer, code.git_sha, retain))
            continue
        retain(slot["prepared"])
        require(producer and producer["module"] == MODULES[surface], "FIVE_SLOT_PRODUCER_UNBOUND")
        if surface == "SHADOW":
            producer = shadow_observation_producer_v1(producer)
        else:
            require(producer["mode"] == "run", "FIVE_SLOT_PAPER_RUN_REQUIRED")
        args = producer["arguments"]
        config_path = Path(
            args["--ranked-slot-config"] if surface == "SHADOW" else args["--slot-config"]
        )
        # The producer template points at the future admission, but its
        # original assignment stays in the existing unarmed slot template.
        config = global_config if global_config is not None else read(lane / "slot.json")
        original = read_ranked_run_slot_v1(config)
        require(
            (
                original.instrument.venue_native_inst_id,
                config["session_id"],
                config["lane"],
                config["surface"],
            )
            == (native, prepared["sitzung"], slot["lane_id"], surface),
            "FIVE_SLOT_ORIGINAL_ASSIGNMENT_CHANGED",
        )
        require(
            config_path == lane / "slot.json" or config_path.name == "slot-gebunden.json",
            "FIVE_SLOT_FRESH_ENTRY_PATH_REQUIRED",
        )
        archive = Path(args["--evidence-root" if surface == "SHADOW" else "--run-root"])
        state = session_state_v1(archive, config["session_id"], surface)
        args["--ranked-slot-config" if surface == "SHADOW" else "--slot-config"] = str(
            state / "slot-gebunden.json"
        )
        if surface == "PAPER_EXCHANGE":
            require(
                int(args["--duration-seconds"]) == minutes * 60,
                "FIVE_SLOT_PAPER_DURATION_CHANGED",
            )
        else:
            require(
                args["--expected-repository-sha"] == code.git_sha,
                "FIVE_SLOT_SHADOW_REVISION_CHANGED",
            )
            prereg = read(lane / "vorregistrierung-entwurf.json")
            require(
                not prereg["armed"]
                and not prereg["enabled"]
                and prereg["fixture_non_authoritative"]
                and prereg["planned_duration_seconds"] == minutes * 60
                and prereg["earliest_start"] == prereg["expires_at"] == 0,
                "FIVE_SLOT_DRAFT_MUST_REMAIN_UNARMED",
            )
            retain(lane / "vorregistrierung-entwurf.json")
        retain(lane / "slot.json")
        slots.append(
            {
                **slot,
                "producer": producer,
                "entry_input": str(state / "authorization/start-inputs.json"),
            }
        )
    roots = [Path(slot["entry_input"]).parent.parent for slot in slots]
    require(
        len(set(roots)) == len(set(s["session_id"] for s in slots)) == len(schedule),
        "FIVE_SLOT_SESSION_ISOLATION_REQUIRED",
    )
    result = dict(
        schema="prepared_five_slot_run.v1",
        **({"slot_scope": "RANKING_SLOTS_ONLY"} if ranking_slots_only else {}),
        **({"instrument_selection": "FIXED_PREPARED_TEST_COHORT"} if fixed_test_cohort else {}),
        authority="NONE",
        status="PREPARED_NO_START"
        if code.working_tree_status == "CLEAN"
        else "SOURCE_INTEGRATION_PENDING",
        code_status=code.working_tree_status,
        repository_sha=code.git_sha,
        checkout=str(REPO),
        t0=None,
        session_started=False,
        credentials_accessed=False,
        orders_sent=0,
        slots=slots,
        input_sha256=hashes,
        fresh_inputs=[
            "current Cap21/22/23 and fresh card for each published N5 generation"
            if any("global_slot_config" in slot for slot in slots)
            else "current Cap21/22/23 per entry, original fixed N5 occupancy retained",
            "Paper opening account, public USDC conversion and Cap24",
            "Shadow time-bound original preregistration, GO and confirmation; tick Cap24 and G17",
            *(
                ["BTC original explicit start, existing signer, account and public data at runtime"]
                if not ranking_slots_only
                else []
            ),
        ],
        follow_up="Test evidence is retained in its original slot archive.",
    )
    result["plan_digest"] = digest_v1(result)
    return result


def verify_input_files_v1(plan, *, paths=None):
    hashes = plan.get("input_sha256", {})
    if paths is None:
        paths = hashes
    for path in paths:
        require(
            sha256(Path(path).read_bytes()).hexdigest() == hashes[path],
            "FIVE_SLOT_INPUT_CHANGED:" + path,
        )


def verify_plan_v1(plan, *, code):
    require(
        plan["plan_digest"] == digest_v1({k: v for k, v in plan.items() if k != "plan_digest"}),
        "FIVE_SLOT_PLAN_DIGEST_CHANGED",
    )
    require(
        code.git_sha == plan["repository_sha"] and code.working_tree_status == "CLEAN",
        "FIVE_SLOT_CLEAN_PREPARED_REVISION_REQUIRED",
    )
    ranking_slots_only = plan.get("slot_scope") == "RANKING_SLOTS_ONLY"
    require(
        not ranking_slots_only or plan.get("instrument_selection") == "FIXED_PREPARED_TEST_COHORT",
        "FOUR_SLOT_FIXED_COHORT_REQUIRED",
    )
    schedule = _planned_slots(ranking_slots_only)
    require(
        len(plan["slots"]) == len(schedule)
        and all(
            (
                slot["number"],
                slot["native_id"],
                slot["surface"],
                slot["offset_seconds"],
                slot["duration_seconds"],
                slot["producer"]["module"],
                slot["producer"].get("mode"),
            )
            == (
                n,
                (
                    slot["global_slot_config"]["native_instrument_id"]
                    if n != 3 and "global_slot_config" in slot
                    else _planned_native_id(n, native, slot.get("prepared"))
                ),
                surface,
                offset * 60,
                minutes * 60,
                MODULES[surface],
                MODES[surface],
            )
            for slot, (n, native, surface, offset, minutes) in zip(plan["slots"], schedule)
        ),
        "FIVE_SLOT_FIXED_PLAN_CHANGED",
    )
    verify_input_files_v1(plan)


def _run_command(argv, output):
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with output.open("xb") as stream:
        return subprocess.run(
            argv,
            cwd=REPO,
            env=dict(os.environ, GIT_WORK_TREE=str(REPO)),
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


def admit_entry_v1(plan, slot, entry, *, now):
    require(
        (entry["plan_digest"], entry["lane_id"], entry["session_id"])
        == (plan["plan_digest"], slot["lane_id"], slot["session_id"]),
        "FIVE_SLOT_FOREIGN_ENTRY",
    )
    args = dict(slot["producer"]["arguments"])
    if slot["surface"] == "TESTNET":
        config = read(args["--config"])
        start = BtcDemoHostStartV1.from_record_v1(read(entry["operator_start"]))
        start.validate_v1(config=config, now_unix=now)
        require(
            start.duration_seconds == slot["duration_seconds"], "FIVE_SLOT_DEMO_DURATION_MISMATCH"
        )
        args.update({"--run": None, "--operator-start": entry["operator_start"]})
        return args, None
    config_path = Path(entry["slot_config"])
    config = read(config_path)
    original = read_ranked_run_slot_v1(config)
    global_template = slot.get("global_slot_config")
    if global_template is not None:
        source = config["n5_source"]
        require(
            original.global_assignment
            and source["topology_root"] == global_template["n5_source"]["topology_root"],
            "FIVE_SLOT_FOREIGN_RANKING_LANE",
        )
        template = current_global_run_config_v1(
            global_template,
            **{key: source[key] for key in ("topology_root", "ranking_root", "universe_root")},
            revision=plan["repository_sha"],
        )
    else:
        template = read(Path(slot["prepared"]).parent / "slot.json")
    require(
        (config["lane"], config["session_id"], config["native_instrument_id"], config["surface"])
        == (
            slot["lane_id"],
            slot["session_id"],
            template["native_instrument_id"] if global_template is not None else slot["native_id"],
            slot["surface"],
        ),
        "FIVE_SLOT_ENTRY_SCOPE_CHANGED",
    )
    require(
        all(config.get(k) == v for k, v in template.items()), "FIVE_SLOT_ORIGINAL_OCCUPANCY_CHANGED"
    )
    if slot["surface"] == "SHADOW":
        admission = read_shadow_entry_admission_v1(config, original)
        args["--ranked-slot-config"] = str(config_path)
    else:
        from scripts.ops.run_zkp_lane1_paper_v1 import (
            _read_cap24_binding,
            _verify_renewed_paper_cap24,
        )

        admission = read_paper_entry_admission_v1(config, original)
        cap = Path(config["paper_cap24"]["root"])
        bound = _read_cap24_binding(cap, entry_repository_sha=admission.selection.repository_sha)
        admission.require_binding_v1(bound)
        _verify_renewed_paper_cap24(config, cap, original, admission, bound)
        args.update({"--slot-config": str(config_path), "--card-cap24-evidence-root": str(cap)})
    admission.require_current_v1(now)
    require(
        admission.selection.repository_sha == plan["repository_sha"],
        "FIVE_SLOT_CURRENT_ENTRY_REVISION_REQUIRED",
    )
    return args, original


def run_slot_v1(plan, slot, *, wait_until, clock=time.time, pause=time.sleep, execute=_run_command):
    paths = None
    if slot.get("surface") == "TESTNET":
        config_path = slot["producer"]["arguments"]["--config"]
        config = read(config_path)
        paths = _testnet_input_paths(slot, config_path, config)
    verify_input_files_v1(plan, paths=paths)
    while True:
        try:
            entry = read(slot["entry_input"])
            args, original = admit_entry_v1(plan, slot, entry, now=clock())
            break
        except (FileNotFoundError, ValueError, KeyError) as exc:
            if clock() >= wait_until:
                return dict(lane_id=slot["lane_id"], status="ENTRY_NOT_ADMITTED", reason=str(exc))
            pause(min(5, wait_until - clock()))
    if slot["surface"] == "TESTNET":
        root = Path(config["testnet_root"])
        start = BtcDemoHostStartV1.from_record_v1(read(args["--operator-start"]))
        require_nonlive_write_paths_v1(root, root.parent / "producer.log")
        rc = execute(command(MODULES["TESTNET"], args), root.parent / "producer.log")
        verify_input_files_v1(plan, paths=paths)
        receipt_path = root / "bounded-host-progress.json"
        receipt = read(receipt_path) if receipt_path.is_file() else {}
        require(
            not receipt
            or (
                receipt.get("session_id") == slot["session_id"] == config["session_id"]
                and receipt.get("operator_start_digest") == start.digest_v1()
            ),
            "FIVE_SLOT_DEMO_FOREIGN_HOST_RECEIPT",
        )
        host_status = receipt.get("status")
        closed = host_status in {"CONFIRMED_CLOSED", "CONFIRMED_NO_ENTRY"}
        return dict(
            lane_id=slot["lane_id"],
            status="COMPLETED" if rc == 0 and closed else "PRODUCER_OPEN",
            producer_exit_code=rc,
            host_status=host_status,
        )
    shadow = slot["surface"] == "SHADOW"
    archive = Path(args["--evidence-root" if shadow else "--run-root"])
    state = session_state_v1(archive, slot["session_id"], slot["surface"])
    mode = MODES[slot["surface"]]
    require(slot["producer"]["mode"] == mode, "FIVE_SLOT_PRODUCER_MODE_CHANGED")
    targets = (
        shadow_write_paths_v1(
            archive,
            args.get("--fingerprint-ledger"),
            args.get("--authorization-artifact"),
            session=slot["session_id"],
        )
        if shadow
        else paper_write_paths_v1(archive, opening=True)
    )
    require_nonlive_write_paths_v1(state / "producer.log", *targets)
    rc = execute(command(MODULES[slot["surface"]], args, mode), state / "producer.log")
    verify_input_files_v1(plan)
    producer_status = None
    closed = False
    if shadow and (archive / "terminal_verdict.json").is_file():
        verification = verify_wallclock_evidence_bundle_v1(evidence_root=archive)
        producer_status = verification.verdict
        if verification.verified and producer_status == "PASS" and not verification.incomplete:
            prereg_path = archive / "prereg.json"
            pins = read(archive / "integrity_manifest.json")["digests"]
            require(prereg_path == prereg_path.resolve(), "FIVE_SLOT_CANONICAL_PATH_REQUIRED")
            raw = prereg_path.read_bytes()
            require(
                sha256(raw).hexdigest() == pins.get("prereg.json"),
                "FIVE_SLOT_SHADOW_PREREG_UNSEALED",
            )
            prereg = json.loads(raw)
            require(
                prereg["fixture_non_authoritative"] is False
                and prereg["session_id"] == slot["session_id"]
                and prereg["planned_duration_seconds"] == slot["duration_seconds"]
                and prereg["expected_repository_sha"] == plan["repository_sha"]
                and prereg["instrument_allowlist"]
                == [
                    original.selection.venue_native_id
                    if slot.get("global_slot_config")
                    else slot["native_id"]
                ]
                and Path(prereg["evidence_root"]) == archive,
                "FIVE_SLOT_SHADOW_RECEIPT_SCOPE_MISMATCH",
            )
            closed = True
    elif not shadow and (archive / "closeout.json").is_file():
        window = read(archive / "window.json")
        require(
            window["duration_seconds"] == slot["duration_seconds"],
            "FIVE_SLOT_ORIGINAL_WINDOW_CHANGED",
        )
        producer_status = read(archive / "closeout.json")["status"]
        closed = (
            producer_status in {"WINDOW_ENDED_BEFORE_FIRST_FILL", "WINDOW_ENDED_OCCUPIED"}
            and not (archive / "STOP").exists()
        )
    return dict(
        lane_id=slot["lane_id"],
        status="COMPLETED" if rc == 0 and closed else "PRODUCER_OPEN",
        producer_exit_code=rc,
        producer_status=producer_status,
        evidence_root=str(archive),
    )


def run_five_slots_v1(
    plan, bundle, *, clock=time.time, pause=time.sleep, run_slot=run_slot_v1, ranked_companion=None
):
    verify_plan_v1(plan, code=inspect_code_provenance_v1(REPO))
    require(
        plan.get("instrument_selection") != "FIXED_PREPARED_TEST_COHORT"
        or ranked_companion is not None,
        "PREPARED_COHORT_SUPPLIER_REQUIRED",
    )
    require(
        bundle["action"] == "START_PREPARED_FIVE_SLOT_RUN"
        and bundle["plan_digest"] == plan["plan_digest"],
        "FIVE_SLOT_EXPLICIT_BOUND_START_REQUIRED",
    )
    t0 = datetime.fromisoformat(bundle["t0"].replace("Z", "+00:00"))
    expires = datetime.fromisoformat(bundle["expires_at_utc"].replace("Z", "+00:00"))
    until = datetime.fromisoformat(bundle["admission_wait_until_utc"].replace("Z", "+00:00"))
    require(
        all(t.utcoffset() is not None for t in (t0, expires, until))
        and clock() <= t0.timestamp() < expires.timestamp()
        and t0.timestamp() + 4800 < until.timestamp(),
        "FIVE_SLOT_FRESH_START_WINDOW_REQUIRED",
    )

    def drive(slot):
        scheduled = t0.timestamp() + slot["offset_seconds"]
        try:
            if (
                ranked_companion is not None
                and slot.get("global_slot_config")
                and slot["surface"] in ("SHADOW", "PAPER_EXCHANGE")
            ):
                result = ranked_companion.drive(
                    plan, slot, scheduled, until.timestamp(), run_slot=run_slot
                )
            else:
                while clock() < scheduled:
                    pause(min(5, scheduled - clock()))
                result = run_slot(plan, slot, wait_until=until.timestamp())
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            result = dict(lane_id=slot["lane_id"], status="FAILED", reason=str(exc))
        return {**result, "scheduled_at_unix": scheduled}

    # Process preparation never enters this branch. These five workers are
    # bounded session sequencing only, with each original owner still gating.
    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="five-slot") as worker:
        futures = [worker.submit(drive, slot) for slot in plan["slots"]]
        results = [future.result() for future in futures]
    return dict(authority="NONE", slots=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preparation-folder", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument(
        "--ranked-start-identities",
        nargs=2,
        metavar=("OPERATOR", "APPROVAL"),
        help="Test the four instruments fixed in the plan using current Paper/Shadow admissions.",
    )
    parser.add_argument(
        "--fixed-test-cohort",
        action="store_true",
        help="Keep the four instruments in the source templates as the test subjects across ranking and code revisions.",
    )
    parser.add_argument(
        "--ranking-slots-only",
        action="store_true",
        help="Prepare exactly slots 1, 2, 4 and 5 of the fixed test cohort.",
    )
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--start-bundle", type=Path)
    for source in ("topology", "ranking", "universe"):
        parser.add_argument("--global-" + source, type=Path)
    args = parser.parse_args(argv)
    sources = {
        k + "_root": getattr(args, "global_" + k)
        for k in ("topology", "ranking", "universe")
        if getattr(args, "global_" + k) is not None
    }
    if sources and (len(sources) != 3 or args.run):
        parser.error("global preparation requires topology, ranking and universe roots together")
    if args.run:
        if (
            not args.plan
            or not args.start_bundle
            or args.preparation_folder
            or args.ranking_slots_only
            or args.fixed_test_cohort
        ):
            parser.error("--run requires --plan and --start-bundle")
        companion = None
        if args.ranked_start_identities:
            from scripts.ops.ranked_start_companion_v1 import RankedStartCompanion

            companion = RankedStartCompanion(args.plan.parent, *args.ranked_start_identities)
        if companion is None:
            result = run_five_slots_v1(read(args.plan), read(args.start_bundle))
        else:
            result = run_five_slots_v1(
                read(args.plan), read(args.start_bundle), ranked_companion=companion
            )
    else:
        if (
            not args.preparation_folder
            or args.plan
            or args.start_bundle
            or args.ranked_start_identities
        ):
            parser.error("offline preparation requires only --preparation-folder")
        result = prepare_v1(
            args.preparation_folder,
            global_sources=sources or None,
            fixed_test_cohort=args.fixed_test_cohort,
            ranking_slots_only=args.ranking_slots_only,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return 2 if args.run and any(slot["status"] != "COMPLETED" for slot in result["slots"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
