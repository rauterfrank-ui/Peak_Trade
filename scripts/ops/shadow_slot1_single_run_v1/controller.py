"""Steuerung der vorbereiteten Slot-1-Shadow-Sitzung. Ohne Unterbefehl nur Status."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isfinite
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from .preflight import prepare_test
from .selection import seed_record, seed_reference
from src.ops.independent_shadow_clock_v1 import planned
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from time import sleep, time
from types import SimpleNamespace
from uuid import uuid4

from scripts.ops.independent_slot_selection_v1 import available_config
from scripts.ops.offline_schedule_case_v1 import session_lease
from scripts.ops import prepared_five_slot_run_v1 as runner
from scripts.ops import run_i17_shadow_learning_companion_v1 as observer
from scripts.ops.ranked_start_companion_v1 import RankedStartCompanion, invoke
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1
from src.ops.ranked_slot_run_source_v1 import read_shadow_entry_admission_v1


def prepare_folder(folder, source, session):
    """Prepare a fresh session from the Slot 1 publication, without network or activation."""
    folder = folder.resolve()
    lane = folder / "LANE_1"
    template = runner.read(source)
    config = {
        k: template[k]
        for k in (
            "lane",
            "surface",
            "authority",
            "assignment_policy",
            "native_instrument_id",
            "canonical_instrument_id",
            "n5_source",
        )
    }
    config.update(
        session_id=session, shadow_entry_cost_limit_usdc="25", independent_shadow_cycle=True
    )
    config = available_config(config)
    assignment = read_ranked_run_slot_v1(config)
    runner.require(assignment.independent_shadow_session == session, "SLOT1_PREPARATION_CHANGED")
    seed = seed_record(config, assignment)
    code = runner.inspect_code_provenance_v1(runner.REPO)
    runner.require(code.working_tree_status == "CLEAN", "SLOT1_CLEAN_REVISION_REQUIRED")
    state = folder / "Zustand" / session
    auth = state / "authorization"
    evidence = state / "sources" / "shadow" / session / "evidence"
    require_nonlive_write_paths_v1(folder, state)
    runner.require(not state.exists(), "SLOT1_NEW_SESSION_REQUIRED")
    args = {
        "--ranked-slot-config": str(lane / "slot.json"),
        "--expected-repository-sha": code.git_sha,
        "--evidence-root": str(evidence),
        **{
            key: str(auth / name)
            for key, name in (
                ("--preregistration", "preregistration.json"),
                ("--operator-go", "operator_go.json"),
                ("--authorization-artifact", "authorization_artifact.json"),
                ("--confirm-token-file", "confirm-token"),
                ("--fingerprint-ledger", "fingerprints.jsonl"),
            )
        },
    }
    prep = dict(
        slot=1,
        instrument=assignment.selection.venue_native_id,
        modus="SHADOW",
        auswahl_digest=canonical_digest_v1(seed),
        versatz_min=0,
        laufzeit_min=120,
        startzeit=None,
        sitzung=session,
        producer=dict(module=runner.MODULES["SHADOW"], mode="observe", arguments=args),
    )
    folder.mkdir(parents=True, exist_ok=True)
    with exclusive_v1(folder / "vorbereitung.lock"):
        runner.require(not lane.exists(), "SLOT1_NEW_PREPARATION_REQUIRED")
        with TemporaryDirectory(dir=folder) as temp:
            files = Path(temp) / "LANE_1"
            files.mkdir()
            immutable_json_v1(files / "ausgangsauswahl.json", seed)
            immutable_json_v1(files / "slot.json", config)
            immutable_json_v1(files / "vorbereitung.json", prep)
            files.rename(lane)


class Slot1Control:
    def __init__(self, folder):
        self.base = folder.resolve()
        self.lane = self.base / "LANE_1"
        self.config = runner.read(self.lane / "slot.json")
        self.prep = runner.read(self.lane / "vorbereitung.json")
        self.session = self.config["session_id"]
        self.control = self.base / "Steuerung" / self.session
        self.stop_path = self.control / "STOP"
        self.evidence = Path(self.prep["producer"]["arguments"]["--evidence-root"])
        self.state = runner.session_state_v1(self.evidence, self.session, "SHADOW")
        runner.require(
            self.config["lane"] == "LANE_1"
            and self.config.get("independent_shadow_cycle") is True
            and isinstance(self.session, str)
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}", self.session)
            and self.config["surface"] == "SHADOW"
            and self.config["authority"] == "NONE"
            and self.prep["sitzung"] == self.session
            and self.prep["instrument"] == self.config["native_instrument_id"]
            and self.prep["modus"] == "SHADOW"
            and self.prep["laufzeit_min"] == 120
            and self.prep["startzeit"] is None
            and self.prep["producer"]["module"] == runner.MODULES["SHADOW"]
            and self.config["shadow_entry_cost_limit_usdc"] == "25"
            and self.prep["producer"]["mode"] == "observe",
            "SLOT1_PREPARATION_CHANGED",
        )

    def market_price(self):
        from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
            classify_live_mark_price_freshness_v1,
        )
        from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.constants_v1 import (
            MARK_PRICE_ENDPOINT,
            MARK_PRICE_FIELD,
        )

        instrument = self.config["native_instrument_id"]
        result = dict(instrument=instrument, status="KEINE_AUFNAHME")
        file = self.evidence / "market_data_sequence.jsonl"
        try:
            with file.open("rb") as stream:
                offset = stream.seek(0, 2)
                tail = b""
                while offset and tail.count(b"\n") < 2:
                    size = min(offset, 8192)
                    offset -= size
                    stream.seek(offset)
                    tail = stream.read(size) + tail
            # The writer appends a newline after each completed market observation.
            rows = tail.split(b"\n")[:-1]
            if not rows:
                return result
            row = json.loads(rows[-1])
            mark = row["mark_px"]
            event, received = row["event_ts_unix"], row["mark_receive_ts_unix"]
            now = time()
            expected = MARK_PRICE_ENDPOINT
            if row["mark_price_endpoint"] == "mark-price":
                from src.ops.shadow_slot1_ws_v1 import verify_tick

                manifest = runner.read(self.evidence / "session_manifest.json")
                verify_tick(self.evidence, row, manifest)
                if manifest["session_id"] != self.session:
                    raise ValueError("SLOT1_FOREIGN_WS_SESSION")
                expected = "mark-price"
            if (
                row["canonical_instrument_id"] != self.config["canonical_instrument_id"]
                or row["venue_instrument_id"] != instrument
                or row["mark_price_endpoint"] != expected
                or row["mark_price_field"] != MARK_PRICE_FIELD
                or not all(
                    type(v) in (float, int) and isfinite(v) and v > 0
                    for v in (mark, event, received)
                )
                or not event <= received <= now
            ):
                raise ValueError("MARK_BELEG_UNGUELTIG")
            age = now - event
            fresh = classify_live_mark_price_freshness_v1(age_seconds=age)
            return dict(
                instrument=instrument,
                status="AKTUELL" if fresh.publishable else "VERALTET",
                markPx=mark,
                boersenzeit_unix=event,
                empfangszeit_unix=received,
                alter_sekunden=round(age, 3),
            )
        except FileNotFoundError:
            return result
        except (KeyError, ValueError, TypeError, OSError):
            return dict(instrument=instrument, status="BELEG_UNLESBAR")

    def status(self):
        if (self.evidence / "terminal_verdict.json").is_file():
            terminal = runner.read(self.evidence / "terminal_verdict.json")
            return dict(
                sitzung=self.session,
                marktpreis=self.market_price(),
                ende=terminal["verdict"]
                if "verdict" in terminal
                else terminal.get("terminal_verdict"),
                unvollstaendig=terminal["incomplete"],
                stopp_angefordert=self.stop_path.exists(),
            )
        if not (self.control / "start.lock").is_file():
            return dict(sitzung=self.session, status="VORBEREITET", marktpreis=self.market_price())
        import fcntl

        with (self.control / "start.lock").open("rb") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                phase = "BEOBACHTUNG" if self.evidence.exists() else "VORSTART"
            else:
                phase = "OHNE_AKTIVEN_PROZESS"
        result = dict(
            sitzung=self.session,
            status=phase,
            marktpreis=self.market_price(),
            stopp_angefordert=self.stop_path.exists(),
        )
        if phase == "OHNE_AKTIVEN_PROZESS":
            failure = max(
                self.control.glob("abbruch-*.json"),
                key=lambda p: p.stat().st_mtime_ns,
                default=None,
            )
            if failure is not None:
                result["letzter_abbruch"] = runner.read(failure)
        for ledger in ("bridge_cycle_ledger.jsonl", "stale_events.jsonl"):
            file = self.evidence / ledger
            if not file.is_file() or file.stat().st_size == 0:
                continue
            with file.open("rb") as stream:
                offset = stream.seek(0, 2)
                tail = b""
                while offset > 0 and tail.count(b"\n") < 3:
                    size = min(offset, 32768)
                    offset -= size
                    stream.seek(offset)
                    tail = stream.read(size) + tail
            for line in reversed(tail.splitlines()):
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                keys = (
                    "cycle_index",
                    "decision_outcome",
                    "reason_codes",
                    "blockers",
                    "fill_id",
                    "event",
                    "reason",
                    "wall_ts",
                )
                result[ledger] = {k: row[k] for k in keys if k in row}
                for owner in (
                    "instrument_card_entry_review",
                    "ranked_shadow_first_purchase",
                    "ranked_shadow_exit",
                ):
                    observation = row.get(owner) or {}
                    details = {
                        k: observation[k]
                        for k in ("status", "reason", "reason_codes", "blockers", "card_version")
                        if observation.get(k)
                    }
                    if details:
                        result[ledger][owner] = details
                break
        return result

    def stop(self):
        if self.status().get("status") in ("VORSTART", "BEOBACHTUNG"):
            require_nonlive_write_paths_v1(self.stop_path)
            self.stop_path.touch(exist_ok=True)
        return self.status()

    @contextmanager
    def _record_failure(self):
        try:
            yield
        except Exception as exc:
            immutable_json_v1(
                self.control / ("abbruch-" + uuid4().hex + ".json"),
                dict(sitzung=self.session, grund=str(exc), typ=type(exc).__name__),
            )
            raise

    def start(self, operator, approval, *, websocket=False, funding_websocket=False):
        require_nonlive_write_paths_v1(self.control, self.state)
        if websocket:
            from src.ops.shadow_slot1_ws_v1 import require_ws_environment

            require_ws_environment()
        with (
            exclusive_v1(self.control / "start.lock"),
            self._record_failure(),
            session_lease(1, self.config["native_instrument_id"], self.base),
        ):
            runner.require(
                not self.state.exists() and not self.stop_path.exists(),
                "SLOT1_NEW_SESSION_REQUIRED",
            )
            code = runner.inspect_code_provenance_v1(runner.REPO)
            runner.require(
                code.working_tree_status == "CLEAN"
                and code.git_sha == self.prep["producer"]["arguments"]["--expected-repository-sha"],
                "SLOT1_REVISION_CHANGED",
            )
            runner.require(
                self.prep == runner.read(self.lane / "vorbereitung.json")
                and self.config == runner.read(self.lane / "slot.json")
                and Path(self.prep["producer"]["arguments"]["--fingerprint-ledger"])
                == self.state / "authorization" / "fingerprints.jsonl",
                "SLOT1_PREPARATION_CHANGED",
            )
            seed_reference(self.lane, self.config)
            suffix = uuid4().hex
            source, attempt = self.base / ("Markt-" + suffix), self.base / ("Vorstart-" + suffix)
            require_nonlive_write_paths_v1(source, attempt)
            invoke(
                "scripts.ops.capture_five_slot_entry_market_v1",
                "--output-dir",
                source,
                "--expected-repository-sha",
                code.git_sha,
            )
            if self.stop_path.exists():
                return dict(status="VOR_START_GESTOPPT")
            prepare_test(
                self.lane, source, attempt, clock=time, funding_websocket=funding_websocket
            )
            cfg = runner.read(attempt / "slot.json")
            profile = (
                source
                / "Shadowbindung"
                / cfg["n5_source"]["selection_digest"]
                / self.session
                / "slot-gebunden.json"
            )
            producer = runner.read(profile.with_name("producer-gebunden.json"))
            runner.require(
                producer
                == dict(
                    self.prep["producer"],
                    arguments=dict(
                        self.prep["producer"]["arguments"], **{"--ranked-slot-config": str(profile)}
                    ),
                ),
                "SLOT1_PRODUCER_CHANGED",
            )
            if self.stop_path.exists():
                return dict(status="VOR_START_GESTOPPT")
            with observer.ranked_shadow_observation_scope_v1(profile) as bound:
                bound.check_generation()
                admission = read_shadow_entry_admission_v1(runner.read(profile), bound.assignment)
                admission.require_current_v1(time())
                admission.require_current_v1(time() + planned(self.session))
                slot = dict(producer=producer, duration_seconds=planned(self.session))
                authorized = RankedStartCompanion(self.base, operator, approval).authorize_shadow(
                    dict(repository_sha=code.git_sha), slot, cfg, profile, attempt
                )
                args = authorized["arguments"]
                prereg = observer._load_prereg(Path(args["--preregistration"]))
                go = observer.parse_operator_go_contract_v1(
                    observer.load_operator_go_contract_dict_v1(Path(args["--operator-go"]))
                )
                runner.require(
                    prereg.session_id == self.session
                    and prereg.planned_duration_seconds == planned(self.session)
                    and Path(prereg.evidence_root) == self.evidence
                    and not prereg.fixture_non_authoritative
                    and not self.evidence.exists(),
                    "SLOT1_AUTHORIZATION_SCOPE_CHANGED",
                )
                admission.require_current_v1(time() + planned(self.session))
                if self.stop_path.exists():
                    return dict(status="VOR_START_GESTOPPT")
                environment = dict(
                    os.environ, GIT_WORK_TREE=str(runner.REPO), **{observer.REAL_NETWORK_ENV: "1"}
                )
                from src.ops.shadow_slot1_ws_v1 import slot1_ws_scope
                from src.ops.shadow_slot1_funding_ws_v1 import funding_scope
                from src.ops.shadow_slot1_market_worker_v1 import market_scope

                with (
                    market_scope(bound, self.evidence),
                    slot1_ws_scope(bound, websocket),
                    funding_scope(
                        bound, self.evidence, attempt, funding_websocket, continuous=True
                    ),
                ):
                    result = observer.run_productive_wallclock_session_v1(
                        prereg=prereg,
                        go=go,
                        confirm_token=observer._load_token(
                            SimpleNamespace(confirm_token_file=args["--confirm-token-file"])
                        ),
                        artifact_path=Path(args["--authorization-artifact"]),
                        evidence_root=self.evidence,
                        expected_repository_sha=code.git_sha,
                        fingerprint_ledger_path=Path(args["--fingerprint-ledger"]),
                        use_real_network=True,
                        repo_root=runner.REPO,
                        environ=environment,
                        instrument_card_selection_root=profile,
                        stop_flag=self.stop_path.exists,
                    )
            verification = (
                observer.verify_wallclock_evidence_bundle_v1(evidence_root=self.evidence)
                if (self.evidence / "terminal_verdict.json").is_file()
                else None
            )
            outcome = dict(
                sitzung=self.session,
                beendet_utc=datetime.now(timezone.utc).isoformat(),
                betrieb_ok=result.ok,
                blocker=result.blockers,
                stopp_angefordert=self.stop_path.exists(),
                beleg_geprueft=bool(verification and verification.verified),
                urteil=verification.verdict if verification else None,
            )
            immutable_json_v1(attempt / "Abschluss.json", outcome)
            return outcome


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    commands = parser.add_subparsers(dest="action")
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--slot-config", required=True, type=Path)
    prepare.add_argument("--session", required=True)
    commands.add_parser("status").add_argument(
        "--folgen", action="store_true", help="Status und Preisalter fortlaufend anzeigen"
    )
    commands.add_parser("stop")
    launch = commands.add_parser("start")
    launch.add_argument(
        "--websocket",
        action="store_true",
        help="Nur Slot 1 über öffentliche Mark-, Buch-, Index- und Tickerkanäle",
    )
    launch.add_argument(
        "--funding-websocket",
        action="store_true",
        help="Öffentliches WebSocket-Funding für den Einzelstart und die laufende Shadow-Sitzung",
    )
    launch.add_argument("--operator", required=True)
    launch.add_argument("--freigabe-identitaet", required=True)
    args = parser.parse_args(argv)
    if args.action == "prepare":
        prepare_folder(args.folder, args.slot_config, args.session)
    control = Slot1Control(args.folder)
    if args.action == "start":
        result = control.start(
            args.operator,
            args.freigabe_identitaet,
            websocket=args.websocket,
            funding_websocket=args.funding_websocket,
        )
    elif args.action == "stop":
        result = control.stop()
    else:
        result = control.status()
    if args.action == "status" and args.folgen:
        try:
            while True:
                print(json.dumps(result, ensure_ascii=False), flush=True)
                if "ende" in result:
                    return
                sleep(1)
                result = control.status()
        except KeyboardInterrupt:
            return
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.action == "start" and not (
        result.get("betrieb_ok") and result.get("beleg_geprueft") and result.get("urteil") == "PASS"
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
