"""Start the prepared test instruments with fresh, separately published Paper/Shadow admissions."""

from pathlib import Path
import subprocess
import time
from uuid import uuid4

from scripts.ops import prepared_five_slot_run_v1 as runner
from scripts.ops.prepare_ranked_paper_entry_v1 import prepare as prepare_paper
from scripts.ops.prepare_ranked_shadow_entry_v1 import prepare as prepare_shadow
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
    atomic_write_json,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1, read_ranked_run_slot_v1

AUTH = (
    "scripts.ops.run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1"
)
LANES = {
    "LANE_1": "SHADOW",
    "LANE_2": "PAPER_EXCHANGE",
    "LANE_4": "SHADOW",
    "LANE_5": "PAPER_EXCHANGE",
}


def invoke(module, *args):
    subprocess.run(
        [runner.REPO / "scripts/pt", "-m", module, *map(str, args)], cwd=runner.REPO, check=True
    )


class RankedStartCompanion:
    def __init__(self, folder, operator, approval, *, clock=time.time, pause=time.sleep):
        self.folder = folder.resolve(strict=True)
        self.operator = operator
        self.approval = approval
        self.clock = clock
        self.pause = pause

    def capture(self, plan, root):
        templates = root / "prepared-instruments"
        for slot in plan["slots"]:
            if slot["lane_id"] in LANES:
                immutable_json_v1(
                    templates / slot["lane_id"] / "slot.json", slot["global_slot_config"]
                )
        source = root / ("market-" + uuid4().hex)
        invoke(
            "scripts.ops.capture_five_slot_entry_market_v1",
            "--output-dir",
            source,
            "--expected-repository-sha",
            plan["repository_sha"],
        )
        invoke(
            "scripts.ops.prepare_five_slot_entry_selections_v1",
            "--preparation-folder",
            templates,
            "--quellordner",
            source,
            "--global-topology",
            source / "topology",
            "--bootstrap-waiting-slots",
        )
        return source

    def select(self, plan, slot, root, *, at, refresh):
        """Read a completed publication. An interrupted acquisition cannot replace the last source."""
        template = slot["global_slot_config"]
        seed = Path(template["n5_source"]["topology_root"]).parent
        pointer = root / "publication.json"
        current = runner.read(pointer) if pointer.exists() else None
        source = Path(current["source"]) if current else seed
        if current and (source.parent != root or current["plan_digest"] != plan["plan_digest"]):
            raise ValueError("RANKED_START_PUBLICATION_SCOPE")
        if current:
            cursor = source
            seen = set()
            while cursor != seed:
                if cursor in seen or cursor.parent != root:
                    raise ValueError("RANKED_START_PREDECESSOR_SCOPE")
                seen.add(cursor)
                link = runner.read(cursor / "predecessor.json")
                if (
                    link["source"] != str(cursor)
                    or link["plan_digest"] != plan["plan_digest"]
                    or cursor == source
                    and link != current
                ):
                    raise ValueError("RANKED_START_PREDECESSOR_SCOPE")
                cursor = Path(link["predecessor"])
                if cursor != seed and cursor.parent != root:
                    raise ValueError("RANKED_START_PREDECESSOR_SCOPE")
                previous = runner.read(cursor / "zulassungspruefung.json")
                refs = {
                    r["zuweisung"]["lane_id"]: r["zuweisung"]
                    for r in previous["paper_slots"] + previous["shadow_slots"]
                    if "zuweisung" in r
                }
                if refs != link["predecessor_selections"]:
                    raise ValueError("RANKED_START_PREDECESSOR_CHANGED")
            original = read_ranked_run_slot_v1(template)
            if refs.get(slot["lane_id"]) != original.reference():
                raise ValueError("RANKED_START_PLAN_PREDECESSOR_CHANGED")
        report = runner.read(source / "zulassungspruefung.json")
        rows = report["shadow_slots"] + report["paper_slots"]
        matching = [
            r
            for r in rows
            if r.get("lane", r.get("zuweisung", {}).get("lane_id")) == slot["lane_id"]
        ]
        if len(matching) != 1:
            raise ValueError("RANKED_START_SLOT_ROW_REQUIRED")
        row = matching[0]
        try:
            if row["status"] != "CAP23_ACTIVE":
                raise ValueError("RANKED_START_SELECTION_DENIED")
            roots = dict(
                topology_root=source / "topology",
                ranking_root=Path(report["cap22_root"]),
                universe_root=Path(report["cap21_root"]),
            )
            if (
                roots["ranking_root"].parent != source
                or roots["universe_root"].parent != source
                or report["repository_sha"] != plan["repository_sha"]
            ):
                raise ValueError("RANKED_START_REPORT_SCOPE")
            cfg = current_global_run_config_v1(template, **roots, revision=plan["repository_sha"])
            assignment = read_ranked_run_slot_v1(cfg)
            if assignment.reference() != row["zuweisung"] or cfg["session_id"] != row["session"]:
                raise ValueError("RANKED_START_GENERATION_CHANGED")
            if (cfg["native_instrument_id"], cfg["canonical_instrument_id"]) != (
                template["native_instrument_id"],
                template["canonical_instrument_id"],
            ):
                raise ValueError("PREPARED_INSTRUMENT_CHANGED")
            if current and (
                report.get("scope") != "PREPARED_NONLIVE_TEST_COHORT"
                or report["prepared_instruments"][slot["lane_id"]]["original"]
                != original.reference()
            ):
                raise ValueError("RANKED_START_PREDECESSOR_SCOPE")
            assignment.require_current_v1(at)
            if source == seed and cfg != template:
                raise ValueError("RANKED_START_SEED_CHANGED")
            return source, cfg
        except ValueError:
            if not refresh or current and self.clock() - current["published_at"] < 60:
                raise
        with exclusive_v1(root / "acquisition.lock"):
            latest = runner.read(pointer) if pointer.exists() else None
            if latest != current:
                return self.select(plan, slot, root, at=max(at, self.clock()), refresh=False)
            successor = self.capture(plan, root)
            record = dict(
                plan_digest=plan["plan_digest"],
                source=str(successor),
                predecessor=str(source),
                predecessor_selections={
                    r["zuweisung"]["lane_id"]: r["zuweisung"] for r in rows if "zuweisung" in r
                },
                published_at=self.clock(),
            )
            with exclusive_v1(root / "writer.lock"):
                immutable_json_v1(successor / "predecessor.json", record)
                atomic_write_json(path=pointer, payload=record)
        return self.select(plan, slot, root, at=max(at, self.clock()), refresh=False)

    def bind(self, plan, slot, source, cfg, attempt):
        lane = slot["lane_id"]
        folder = attempt / lane
        folder.mkdir(parents=True)
        prepared = runner.read(slot["prepared"])
        prepared["instrument"] = cfg["native_instrument_id"]
        if slot["surface"] == "SHADOW":
            prepared["producer"]["arguments"]["--ranked-slot-config"] = str(folder / "slot.json")
        immutable_json_v1(folder / "slot.json", cfg)
        immutable_json_v1(folder / "vorbereitung.json", prepared)
        if slot["surface"] == "SHADOW":
            prepare_shadow(folder, source)
            return (
                source
                / "Shadowbindung"
                / cfg["n5_source"]["selection_digest"]
                / cfg["session_id"]
                / "slot-gebunden.json"
            )
        base = attempt / "Paperbindung"
        base.mkdir()
        return prepare_paper(source, folder=folder, evidence_base=base)

    def authorize_shadow(self, plan, slot, cfg, profile, attempt):
        args = dict(slot["producer"]["arguments"])
        auth = attempt / "authorization"
        auth.mkdir()
        for key in (
            "--preregistration",
            "--operator-go",
            "--authorization-artifact",
            "--confirm-token-file",
        ):
            args[key] = str(auth / Path(args[key]).name)
        now = self.clock()
        invoke(
            AUTH,
            "preregister",
            "--ranked-slot-config",
            profile,
            "--output-dir",
            auth,
            "--expected-repository-sha",
            plan["repository_sha"],
            "--operator-identity",
            self.operator,
            "--approval-identity",
            self.approval,
            "--evidence-root",
            args["--evidence-root"],
            "--planned-duration-seconds",
            slot["duration_seconds"],
            "--earliest-start-unix",
            now - 1,
            "--expires-at-unix",
            now + slot["duration_seconds"] + 120,
            "--session-id",
            cfg["session_id"],
            "--mint-token-out",
            args["--confirm-token-file"],
            "--instrument",
            cfg["native_instrument_id"],
            *(
                ("--shadow-restart-authorization", args["--restart-authorization"])
                if cfg["lane"] == "LANE_4" and "--restart-authorization" in args
                else ()
            ),
        )
        invoke(
            AUTH,
            "authorize",
            "--ranked-slot-config",
            profile,
            "--preregistration",
            args["--preregistration"],
            "--confirm-token-file",
            args["--confirm-token-file"],
            "--output-dir",
            auth,
        )
        return dict(slot["producer"], arguments=args)

    def drive(self, plan, slot, scheduled, until, *, run_slot):
        lane = slot["lane_id"]
        if (
            LANES.get(lane) != slot["surface"]
            or Path(slot["prepared"]).parent != self.folder / lane
        ):
            raise ValueError("RANKED_START_SLOT_SCOPE")
        root = self.folder / "Ranking-Start" / plan["plan_digest"]
        runner.require_nonlive_write_paths_v1(root)
        state = Path(slot["entry_input"]).parent.parent
        runner.require_nonlive_write_paths_v1(state / "producer.log")
        args = slot["producer"]["arguments"]
        archive = Path(
            args["--run-root" if slot["surface"] == "PAPER_EXCHANGE" else "--evidence-root"]
        )
        if runner.session_state_v1(archive, slot["session_id"], slot["surface"]) != state:
            raise ValueError("RANKED_START_ARCHIVE_SCOPE")
        runner.require_nonlive_write_paths_v1(archive)
        archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        claim = root / (lane + ".json")
        dispatched = False
        reason = "ENTRY_WINDOW_ENDED"
        while self.clock() < scheduled - 180:
            self.pause(min(5, scheduled - 180 - self.clock()))
        while self.clock() < until:
            try:
                with exclusive_v1(root / "writer.lock"):
                    if claim.exists():
                        return dict(lane_id=lane, status="ALREADY_DISPATCHED")
                    if archive.exists() or (state / "producer.log").exists():
                        return dict(lane_id=lane, status="ALREADY_DISPATCHED")
                source, cfg = self.select(
                    plan, slot, root, at=max(scheduled, self.clock()), refresh=True
                )
                if self.clock() < scheduled:
                    self.pause(max(0, min(5, scheduled - self.clock())))
                    continue
                attempt = root / (lane + "-" + uuid4().hex)
                path = self.bind(plan, slot, source, cfg, attempt)
                effective = dict(
                    slot, global_slot_config=cfg, entry_input=str(attempt / "entry.json")
                )
                entry = dict(
                    plan_digest=plan["plan_digest"],
                    lane_id=lane,
                    session_id=slot["session_id"],
                    slot_config=str(path),
                )
                immutable_json_v1(Path(effective["entry_input"]), entry)
                if slot["surface"] == "SHADOW":
                    effective["producer"] = self.authorize_shadow(plan, slot, cfg, path, attempt)
                with exclusive_v1(root / "writer.lock"):
                    if claim.exists():
                        return dict(lane_id=lane, status="ALREADY_DISPATCHED")
                    if self.select(plan, slot, root, at=self.clock(), refresh=False) != (
                        source,
                        cfg,
                    ):
                        raise ValueError("RANKED_START_GENERATION_CHANGED")
                    native = cfg["native_instrument_id"]
                    for other in LANES:
                        previous = root / (other + ".json")
                        if previous.exists() and runner.read(previous)["instrument"] == native:
                            raise ValueError("RANKED_START_INSTRUMENT_ALREADY_DISPATCHED")
                    runner.admit_entry_v1(plan, effective, entry, now=self.clock())
                    if self.clock() >= until:
                        break
                    immutable_json_v1(
                        claim,
                        dict(
                            **entry,
                            instrument=native,
                            generation=cfg["n5_source"],
                            predecessor=slot["global_slot_config"]["n5_source"],
                        ),
                    )
                dispatched = True
                break
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
                reason = str(exc)
                self.pause(max(0, min(5, until - self.clock())))
        if not dispatched:
            return dict(lane_id=lane, status="ENTRY_NOT_ADMITTED", reason=reason)
        return run_slot(plan, effective, wait_until=until)
