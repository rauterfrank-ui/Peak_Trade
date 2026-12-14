"""Supervise the opted-in Slot 4 observer and cold-replay its inputs in a successor."""

import base64
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from time import time
from uuid import UUID, uuid4

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceWriterV1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.ranked_slot_run_source_v1 import read_ranked_shadow_profile_v1
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    require_i17_shadow_instrument_v1,
)
from src.ops.ranked_shadow_first_purchase_v1 import (
    is_slot4_reentry_generation_v1,
    prepare_interrupted_ranked_session_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
    parse_preregistration_contract_v1,
)
from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.operator_go_contract_v1 import (
    parse_operator_go_contract_v1,
)

from src.ops.ranked_shadow_slot4_scope_recovery_v1 import (
    prepared_position,
    restart_originals,
    successor_profile,
    cycle_boundary,
    idle_key,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_observation_scope_v1,
)

from scripts.ops.verify_shadow_restart_replay_v1 import (
    _restart_grant,
    verify_prepared_replay,
    verify_occupied_replay,
)


def _read(path):
    if path != path.resolve() or not path.is_file():
        raise ValueError(f"SHADOW_RESTART_INVALID_FILE:{path.name}")
    return json.loads(path.read_bytes())


def _restart_slot(slot):
    return (
        (slot.lane_id, slot.instrument.venue_native_inst_id)
        == (
            "LANE_4",
            "PIEVERSE-USDT-SWAP",
        )
        or is_slot4_reentry_generation_v1(slot)
        or prepared_position(slot)
    )


class ShadowRestartProcess:
    def __init__(self, *, root, profile, grant, recovering, now=time):
        self.root = root
        self.profile = profile
        self.grant = grant
        self.recovering = recovering
        self.now = now
        self.input_path = root / "shadow_restart_inputs.jsonl"
        self.replaying = recovering
        self.verified = False
        self.fresh_mark = False
        self.continued_cycle = False
        self.preparation = None
        self.proof = None
        self.stream = None
        self.post_scope = ExitStack()
        self.logical_slot = None
        self.position_mode = False
        self.input_digest = sha256()

    def prepare(self):
        scope = _read(self.profile)
        session = scope["session_id"]
        slot = read_ranked_shadow_profile_v1(
            self.profile,
            require_i17_shadow_instrument_v1((scope["native_instrument_id"],)),
            session,
        )
        self.preparation = prepare_interrupted_ranked_session_v1(self.root, slot, session)
        self.proof = _restart_grant(
            self.root,
            self.grant,
            session,
            _read(self.root / "authorization_consumption_record.json"),
            now=self.now(),
        )
        if self.input_path != self.input_path.resolve() or not self.input_path.is_file():
            raise ValueError("SHADOW_RESTART_INPUTS_MISSING")

    def exchange(self, key, get):
        if self.replaying:
            line = self.stream.readline()
            if not line.endswith(b"\n"):
                raise ValueError("SHADOW_RESTART_INPUTS_INCOMPLETE")
            self.input_digest.update(line)
            recorded_key, value = json.loads(line)
            if recorded_key != key:
                raise ValueError("SHADOW_RESTART_INPUT_SEQUENCE_CHANGED")
            return value
        value = get()
        if not self.recovering and self.stream is not None:
            self.stream.write(
                json.dumps([key, value], separators=(",", ":"), allow_nan=False).encode() + b"\n"
            )
            if not self.position_mode or key == "slot4-cycle":
                self.stream.flush()
                os.fsync(self.stream.fileno())
        return value

    def directory(self):
        name = self.exchange("poll-directory", lambda: uuid4().hex)
        if UUID(name).hex != name:
            raise ValueError("SHADOW_RESTART_INVALID_POLL_DIRECTORY")
        return name

    def profile_session(self, process_session):
        if (
            not self.logical_slot
            and self.recovering
            and self.proof
            and process_session == self.proof["successor_session_id"]
        ):
            return self.preparation["session_id"]
        return process_session

    def bind(self, runtime, slot, prereg, go):
        # Called by the ranked observer only after the canonical gate has consumed
        # this process's artifact. The logical session and both grants stay distinct.
        from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
            RESTART_COMPONENT_PREFIX,
        )

        if not _restart_slot(slot):
            raise ValueError("SHADOW_RESTART_SCOPE_INVALID")
        root = self.root
        self.position_mode = prepared_position(slot)
        if self.recovering:
            post_root = runtime.evidence_root
            successor_duration = go.planned_duration_seconds
            used = _read(post_root / "authorization_consumption_record.json")
            audit = _read(
                post_root / "authorization_consumptions_v1" / (used["consumption_id"] + ".json")
            )
            prereg = parse_preregistration_contract_v1(_read(root / "prereg.json"))
            go = parse_operator_go_contract_v1(_read(root / "operator_go.json"))
            if (
                used["authorization_id"] != self.proof["authorization_id"]
                or self.proof["successor_session_id"] != used["session_id"]
                or RESTART_COMPONENT_PREFIX + audit["authorization_digest_before"]
                not in prereg.strategy_component_identities
                or self.now() >= self.proof["original_deadline"]
            ):
                raise ValueError("SHADOW_RESTART_CONSUMPTION_CHANGED")
            self.proof["original_deadline"] = min(
                self.proof["original_deadline"], used["consumed_at"] + successor_duration
            )
            if self.position_mode:
                # The successor's independent grant is now consumed. Restore the original
                # logical session for all subsequent data, account and N1 decisions.
                self.post_scope.close()
                if (
                    self.logical_slot.reference() != slot.reference()
                    or prereg.session_id != self.logical_slot.prepared_slot4_session
                ):
                    raise ValueError("SLOT4_RESTART_LOGICAL_SESSION_CHANGED")
                self.successor_consumption = used["consumption_id"]
            self.segment = post_root / "observation" / "evidence"
            self.segment.mkdir(parents=True, exist_ok=False)
            runtime.evidence_root = self.segment
            runtime.writer = WallclockEvidenceWriterV1(self.segment)
            runtime.writer.ensure_append_files()
            if self.position_mode:
                # The original decision keeps its grant history. The consumed successor
                # grant and its audit remain exclusively at the process root.
                for name, text in restart_originals(root, self.preparation).items():
                    runtime.writer.write_immutable_text(name, text)
            else:
                for name in (
                    "authorization_consumption.json",
                    "authorization_consumption_record.json",
                    "repo_sha.txt",
                ):
                    (self.segment / name).write_bytes((root / name).read_bytes())
            runtime.instrument_card_selection_root = self.profile
            self.stream = self.input_path.open("rb")
            append = runtime.writer.append_event

            def append_replay(name, record):
                append(name, record)
                if self.verified:
                    if name == "market_data_sequence.jsonl":
                        self.fresh_mark = True
                    elif self.fresh_mark and name == "bridge_cycle_ledger.jsonl":
                        self.continued_cycle = True
                    return
                if self.position_mode:
                    return
                if self.replaying and (
                    (
                        self.preparation["pending_market_sequence"] is not None
                        and name == "market_data_sequence.jsonl"
                        and record["sequence"] == self.preparation["pending_market_sequence"]
                    )
                    or (
                        self.preparation["pending_market_sequence"] is None
                        and name == "bridge_cycle_ledger.jsonl"
                        and record.get("ranked_first_hit") == self.preparation["first_hit"]
                    )
                ):
                    verify_prepared_replay(self.profile, root, self.segment, complete_journals=True)
                    now = self.now()
                    if self.stream.read(1):
                        raise ValueError("SHADOW_RESTART_INPUTS_BEYOND_BOUNDARY")
                    if (
                        self.preparation["pending_market_sequence"] is not None
                        and not 0
                        <= now - record["event_ts_unix"]
                        <= runtime.config.max_stale_seconds
                    ):
                        raise ValueError("SHADOW_RESTART_STALE_PENDING_MARK")
                    if now >= self.proof["original_deadline"]:
                        raise ValueError("SHADOW_RESTART_WINDOW_EXPIRED")
                    immutable_json_v1(
                        root / "shadow_restart_successor.json",
                        dict(
                            self.proof,
                            consumption_id=used["consumption_id"],
                            observation_root=str(self.segment),
                            original_session=prereg.session_id,
                        ),
                    )
                    self.replaying = False
                    self.verified = True

            runtime.writer.append_event = append_replay
        else:
            pinned = RESTART_COMPONENT_PREFIX + _read(self.grant)["integrity_digest"]
            if runtime.evidence_root != root or pinned not in prereg.strategy_component_identities:
                raise ValueError("SHADOW_RESTART_NOT_PREREGISTERED")
            self.stream = self.input_path.open("xb")
            append = runtime.writer.append_event

            fills_remaining = 3 if is_slot4_reentry_generation_v1(slot) else 1

            def append_original(name, record):
                nonlocal fills_remaining
                append(name, record)
                if (
                    not self.position_mode
                    and name == "bridge_fill_ledger.jsonl"
                    and self.stream is not None
                ):
                    fills_remaining -= 1
                    if fills_remaining == 0:
                        self.stream.close()
                        self.stream = None

            runtime.writer.append_event = append_original

        wall, mono, sleep = runtime.clock_wall, runtime.clock_mono, runtime.sleep
        runtime.clock_wall = lambda: self.exchange("wall", wall)
        runtime.clock_mono = lambda: self.exchange("mono", mono)
        runtime.sleep = lambda seconds: self.exchange(["sleep", seconds], lambda: sleep(seconds))
        transport = runtime.transport
        transport_wall, transport_mono, transport_sleep = (
            transport.wall_clock,
            transport.monotonic_clock,
            transport.sleep,
        )
        transport.wall_clock = lambda: self.exchange("transport-wall", transport_wall)
        transport.monotonic_clock = lambda: self.exchange("transport-mono", transport_mono)
        transport.sleep = lambda seconds: self.exchange(
            ["transport-sleep", seconds], lambda: transport_sleep(seconds)
        )
        fetch = transport.fetcher

        def fetch_recorded(url, method, headers, timeout):
            def get():
                if self.recovering and (
                    not self.verified or self.now() >= self.proof["original_deadline"]
                ):
                    raise ValueError("SHADOW_RESTART_WINDOW_OR_REPLAY_INVALID")
                status, body, response_headers = fetch(url, method, headers, timeout)
                return [
                    status,
                    base64.b64encode(body).decode(),
                    {
                        k: v
                        for k, v in response_headers.items()
                        if k.lower() in {"content-type", "retry-after"}
                    },
                ]

            status, body, response_headers = self.exchange(["fetch", method, url], get)
            return status, base64.b64decode(body, validate=True), response_headers

        runtime.transport.fetcher = fetch_recorded
        if self.recovering:
            stop = runtime.stop_flag
            runtime.stop_flag = lambda: stop() or self.now() >= self.proof["original_deadline"]
        return prereg, go

    def completed_cycle(self, runtime, cycle):
        if not self.position_mode or self.verified:
            return
        from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_lock_v1 import (
            SessionLockV1,
        )
        from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
            CAPABILITY_ID,
        )

        fills = runtime.bridge_state.fill_ledger
        boundary = cycle_boundary(cycle, fills[-1]["fill_id"] if fills else None)
        if self.exchange("slot4-cycle", lambda: boundary) != boundary:
            raise ValueError("SLOT4_RESTART_CYCLE_CHANGED")
        if not self.recovering or boundary["cycle"] != self.preparation["count"]:
            return
        # The completed step may be followed only by idle pacing. Never discard an
        # unfinished poll, a response, a market observation or another booking.
        for line in self.stream:
            self.input_digest.update(line)
            key, _ = json.loads(line)
            if not idle_key(key):
                raise ValueError("SLOT4_RESTART_INPUTS_BEYOND_BOUNDARY")
        prep = self.preparation
        session = prep["session_id"]
        with SessionLockV1(self.root / "session.lock", session, CAPABILITY_ID).hold_interrupted():
            if (
                self.input_digest.hexdigest() != prep["inputs_sha256"]
                or _read(self.root / "ranked_shadow_restart_preparation_v1.json") != prep
                or any(
                    (self.root / name).exists()
                    for name in (
                        "shutdown_reason.json",
                        "terminal_verdict.json",
                        "integrity_manifest.json",
                        "evidence_manifest.sha256",
                    )
                )
                or (self.root / "killstate_events.jsonl").stat().st_size
            ):
                raise ValueError("SLOT4_RESTART_ORIGINAL_CHANGED")
            prefix = verify_occupied_replay(
                self.root, self.segment, self.logical_slot, session, prep
            )
            self.logical_slot.require_current_v1(self.now())
            if self.now() >= self.proof["original_deadline"]:
                raise ValueError("SHADOW_RESTART_WINDOW_EXPIRED")
            link = dict(
                self.proof,
                consumption_id=self.successor_consumption,
                observation_root=str(self.segment),
                original_session=session,
                **prefix,
            )
            for name, text in restart_originals(self.root, prep).items():
                if (self.segment / name).read_bytes() != text.encode("utf-8"):
                    raise ValueError("SLOT4_RESTART_ORIGIN_CHANGED")
            runtime.writer.write_immutable_json("slot4_restart_origin.json", link)
            immutable_json_v1(self.root / "shadow_restart_successor.json", link)
        runtime._post_reconnect_reconciliation_required = True
        self.replaying = False
        self.verified = True

    def verify_position_result(self):
        """Read the sealed continuation independently of the session PASS flag."""
        from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
            verify_wallclock_evidence_bundle_v1,
        )

        segment = self.segment
        prep = self.preparation
        checked = verify_wallclock_evidence_bundle_v1(
            evidence_root=segment, select_first_typed_shadow_decision=True
        )
        decision = checked.selected_shadow_decision
        if not checked.typed_ddo_requirement_met or not decision:
            raise ValueError("SLOT4_RESTART_DDO_READBACK_FAILED")
        link = _read(segment / "slot4_restart_origin.json")
        used = _read(segment.parent.parent / "authorization_consumption_record.json")
        if not (
            link == _read(self.root / "shadow_restart_successor.json")
            and link["original_deadline"] == self.proof["original_deadline"]
            and link["observation_root"] == str(segment)
            and link["original_session"] == prep["session_id"] == decision["session_id"]
            and link["successor_session_id"] == used["session_id"] != decision["session_id"]
            and link["authorization_id"]
            == used["authorization_id"]
            == self.proof["authorization_id"]
            and link["consumption_id"] == used["consumption_id"] == self.successor_consumption
            and all(
                link[key] == prep[key]
                for key in ("count", "last_fill", "prefix_sha256", "ddo_prefix_sha256")
            )
            and decision["lane_id"] == "LANE_4"
            and decision["n5_assignment"] == prep["assignment"]
            and decision["repository_sha"] == prep["origin"]["repository_sha"]
        ):
            raise ValueError("SLOT4_RESTART_DDO_LINK_CHANGED")

    def close(self):
        self.post_scope.close()
        if self.stream is not None:
            self.stream.close()


@contextmanager
def process_profile(original, session, recovering):
    if not recovering:
        yield original
        return
    with tempfile.TemporaryDirectory(prefix="shadow-restart-profile-") as directory:
        path = Path(directory) / "slot.json"
        profile = _read(original)
        if "slot4_position_binding" in profile:
            profile = successor_profile(profile, session)
        else:
            profile = dict(profile, session_id=session)
        path.write_text(json.dumps(profile))
        yield path


def run_worker(*, root, **options):
    if root != root.resolve():
        raise ValueError("SHADOW_RESTART_SCOPE_INVALID")
    lock = root.with_name(root.name + ".shadow-restart.lock")
    require_nonlive_write_paths_v1(lock)
    with exclusive_v1(lock):
        return _run_worker(root=root, **options)


def _run_worker(
    *,
    root,
    profile,
    grant,
    recovering,
    token_loader,
    original_prereg,
    original_go,
    original_artifact,
    ledger,
    revision,
    transport,
    real_network,
    runtime_options=None,
    now=time,
):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_run_entrypoint_v1 import (
        run_productive_wallclock_session_v1,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
        read_shadow_restart_grant,
        RESTART_COMPONENT_PREFIX,
    )

    ctx = ShadowRestartProcess(
        root=root, profile=profile, grant=grant, recovering=recovering, now=now
    )
    post_grant, post = read_shadow_restart_grant(
        grant, session=original_prereg.session_id, repository_sha=revision, now=now()
    )
    post_root = Path(post.evidence_root)
    if (
        root != Path(original_prereg.evidence_root)
        or root != root.resolve()
        or post_root != post_root.resolve()
        or original_prereg.fixture_non_authoritative
        or post.fixture_non_authoritative
        or root.is_relative_to(post_root)
        or post_root.is_relative_to(root)
        or original_prereg.instrument_allowlist != post.instrument_allowlist
        or original_prereg.expected_repository_sha != revision
        or RESTART_COMPONENT_PREFIX + post_grant.integrity_digest
        not in original_prereg.strategy_component_identities
        or (original_prereg.operator_identity, original_prereg.approval_identity)
        != (post.operator_identity, post.approval_identity)
    ):
        raise ValueError("SHADOW_RESTART_SCOPE_INVALID")
    from scripts.ops.run_i17_shadow_learning_companion_v1 import _isolated

    _isolated(post_root)
    require_nonlive_write_paths_v1(root, post_root, grant, ledger)
    slot = read_ranked_shadow_profile_v1(
        profile,
        require_i17_shadow_instrument_v1(original_prereg.instrument_allowlist),
        original_prereg.session_id,
    )
    if not _restart_slot(slot) or os.environ.get("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED") == "1":
        raise ValueError("SHADOW_RESTART_OBSERVER_ONLY")
    if recovering:
        if post_root.exists() or (root / "shadow_restart_successor.json").exists():
            raise ValueError("SHADOW_RESTART_SUCCESSOR_ALREADY_STARTED")
        ctx.prepare()
        if prepared_position(slot):
            if ctx.preparation["schema"] != "slot4_occupied_restart_v1":
                raise ValueError("SLOT4_RESTART_OPEN_POSITION_REQUIRED")
            ctx.logical_slot = slot
        prereg = post
        go = parse_operator_go_contract_v1(_read(grant.parent / "operator_go.json"))
        artifact = grant
        scope_root = post_root
    else:
        if root.exists() or post_root.exists():
            raise ValueError("SHADOW_RESTART_FRESH_SESSION_REQUIRED")
        prereg, go, artifact, scope_root = original_prereg, original_go, original_artifact, root
    transport.ranked_shadow_restart = ctx
    try:
        with process_profile(
            profile,
            prereg.session_id,
            recovering and (slot.predecessor is None or prepared_position(slot)),
        ) as effective_profile:
            if ctx.logical_slot is not None:
                ctx.post_scope.enter_context(ranked_shadow_observation_scope_v1(effective_profile))
            result = run_productive_wallclock_session_v1(
                prereg=prereg,
                go=go,
                confirm_token=token_loader(),
                artifact_path=artifact,
                evidence_root=scope_root,
                expected_repository_sha=revision,
                fingerprint_ledger_path=ledger,
                instrument_card_selection_root=effective_profile,
                transport=transport,
                use_real_network=real_network,
                **(runtime_options or {}),
            )
        if recovering and not ctx.continued_cycle:
            raise ValueError("SHADOW_RESTART_CONTINUATION_UNVERIFIED:" + ",".join(result.blockers))
        if (
            not result.ok
            or result.blockers
            or (result.session_result or {}).get("terminal_verdict") != "PASS"
        ):
            raise ValueError("SHADOW_OBSERVATION_FAILED:" + ",".join(result.blockers))
        if recovering and ctx.position_mode:
            ctx.verify_position_result()
        return result
    finally:
        ctx.close()


def supervise(root, launch):
    """Cold dispatch: a clean or sealed observation is never run a second time."""
    if not root.exists():
        code = launch(False)
        if code == 0:
            return 0
    if not (root / "session.lock").is_file() or any(
        (root / name).exists()
        for name in (
            "terminal_verdict.json",
            "shutdown_reason.json",
            "shadow_restart_successor.json",
        )
    ):
        raise ValueError("SHADOW_RESTART_NO_INTERRUPTED_SESSION")
    return launch(True)


def run_command(args, argv):
    import subprocess
    from scripts.ops.run_i17_shadow_learning_companion_v1 import REPO, _isolated, _load_token
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.real_http_fetcher_v1 import (
        build_real_eea_public_md_transport_v1,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.constants_v1 import (
        REAL_NETWORK_ENV,
    )
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_confirm_token_producer_v1 import (
        load_confirm_token_from_file_v1,
    )

    if (
        args.ranked_slot_config is None
        or args.restart_authorization is None
        or args.restart_confirm_token_file is None
        or os.environ.get(REAL_NETWORK_ENV) != "1"
        or args.card_selection_root
        or args.card_lane_sources
        or args.card_cap24_evidence_root
    ):
        raise ValueError("SHADOW_RESTART_OBSERVER_INPUTS_REQUIRED")
    root = _isolated(args.evidence_root)
    if args.restart_worker is None:
        command = [
            str(REPO / "scripts/pt"),
            "-m",
            "scripts.ops.run_i17_shadow_learning_companion_v1",
            *argv,
        ]
        return supervise(
            root,
            lambda post: (
                subprocess.run(
                    [*command, "--restart-worker", "successor" if post else "original"], cwd=REPO
                ).returncode
            ),
        )
    recovering = args.restart_worker == "successor"
    prereg = parse_preregistration_contract_v1(_read(args.preregistration.resolve()))
    transport, _ = build_real_eea_public_md_transport_v1(
        environ=os.environ,
        venue_instrument_id=require_i17_shadow_instrument_v1(prereg.instrument_allowlist).native_id,
    )
    result = run_worker(
        root=root,
        profile=args.ranked_slot_config.resolve(),
        grant=args.restart_authorization.resolve(),
        recovering=recovering,
        token_loader=lambda: (
            load_confirm_token_from_file_v1(args.restart_confirm_token_file)
            if recovering
            else _load_token(args)
        ),
        original_prereg=prereg,
        original_go=parse_operator_go_contract_v1(_read(args.operator_go.resolve())),
        runtime_options=dict(environ=os.environ, repo_root=REPO),
        original_artifact=args.authorization_artifact,
        ledger=args.fingerprint_ledger,
        revision=args.expected_repository_sha,
        transport=transport,
        real_network=True,
    )
    print(json.dumps(result.to_dict(), sort_keys=True))
    return 0
