"""Verify a Shadow 1 first-GET funding rejection before authorization or observation."""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time

from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.shadow_slot1_single_run_v1 import preflight, selection
from scripts.ops.shadow_slot1_single_run_v1.controller import Slot1Control
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    _one,
    _timestamp,
    validate_public_paper_sources_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1, read_ranked_run_slot_v1
from src.ops.shadow_slot1_funding_v1 import FundingOutsideWindow, terms

from . import host
from .__main__ import checked_run, github
from .journal import DURATION, Journal, encode, require

# This exact starter retained funding first and called terms() before any
# further query, Shadow binding or authorization. Do not infer this for WS.
REFERENCE = "6fe834f15da0463bb7d5fc876462f0a1ec0d6f57"
FINAL = "SHADOW1_PRESTART_REJECTION_VERIFIED"
PREFIX = "SHADOW1_STALE_FUNDING_PROOF_SHA256="
REJECTION = "I17_SWAP_FUNDING_OUTSIDE_WINDOW"


def _unique(items):
    result = dict(items)
    require(len(items) == len(result), "SHADOW1_DUPLICATE_KEY")
    return result


def _read(path):
    return json.loads(review._regular(path).read_bytes(), object_pairs_hook=_unique)


def _inventory(root):
    require(not any(p.name == "Zustand" for p in root.iterdir()), "SHADOW1_SESSION_PRESENT")
    files = {}

    def visit(path):
        require(path.resolve(strict=True) == path, "SHADOW1_REDIRECTED_SOURCE")
        if path.is_dir():
            files[str(path)] = None
            for child in path.iterdir():
                visit(child)
        else:
            files[str(path)] = sha256(review._regular(path).read_bytes()).hexdigest()

    visit(root.with_suffix(".json"))
    visit(root)
    return files


def _exact(folder, *names):
    require({p.name for p in folder.iterdir()} == set(names), "SHADOW1_UNEXPECTED_ARCHIVE")


def _only(folder, pattern):
    matches = [p for p in folder.iterdir() if re.fullmatch(pattern, p.name)]
    require(len(matches) == 1, "SHADOW1_AMBIGUOUS_ATTEMPT")
    return matches[0]


def _attempt(root):
    control = root / "Steuerung" / root.name
    abort = _only(control, r"abbruch-[0-9a-f]{32}\.json")
    attempt = _only(root, r"Vorstart-[0-9a-f]{32}")
    market = root / ("Markt-" + attempt.name.removeprefix("Vorstart-"))
    # In particular no Zustand, STOP, second attempt, Shadowbindung, producer,
    # minimum-lot assessment, second receipt or session artifacts.
    _exact(root, "Steuerung", "LANE_1", "vorbereitung.lock", market.name, attempt.name)
    _exact(root / "Steuerung", root.name)
    _exact(control, "start.lock", abort.name)
    _exact(root / "LANE_1", "slot.json", "ausgangsauswahl.json", "vorbereitung.json")
    _exact(attempt, "slot.json", "public-facts")
    _exact(attempt / "public-facts", "receipts.json", "funding.json")
    require(
        _read(abort) == dict(sitzung=root.name, grund=REJECTION, typ=FundingOutsideWindow.__name__),
        "SHADOW1_WRONG_REJECTION",
    )
    return market, attempt


def _clock(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(stamp.utcoffset() is not None, "SHADOW1_CLOCK")
    return stamp.timestamp()


def _selection(root, market, attempt, run, binding, started):
    cfg = binding["config"]
    control = Slot1Control(root)
    lane = control.lane
    state = root / "Zustand" / root.name
    require(
        _read(lane / "slot.json") == control.config
        and _read(lane / "vorbereitung.json") == control.prep
        and _read(lane / "ausgangsauswahl.json")["session"] == root.name,
        "SHADOW1_PREPARATION_CHANGED",
    )
    args = control.prep["producer"]["arguments"]
    require(
        _read(root.with_suffix(".json")) == cfg
        and control.config
        == dict(cfg, independent_shadow_cycle=True, shadow_entry_cost_limit_usdc="25")
        and control.state == state
        and control.evidence == state / "sources/shadow" / root.name / "evidence"
        and control.prep["slot"] == 1
        and control.prep["versatz_min"] == 0
        and args["--expected-repository-sha"] == run.sha
        and args["--ranked-slot-config"] == str(lane / "slot.json")
        and binding["profile_digest"] is None,
        "SHADOW1_PREPARATION_CHANGED",
    )
    require(len(args) == 8, "SHADOW1_PRODUCER_CHANGED")
    auth = state / "authorization"
    for flag, name in (
        ("preregistration", "preregistration.json"),
        ("operator-go", "operator_go.json"),
        ("authorization-artifact", "authorization_artifact.json"),
        ("confirm-token-file", "confirm-token"),
        ("fingerprint-ledger", "fingerprints.jsonl"),
    ):
        require(args["--" + flag] == str(auth / name), "SHADOW1_AUTH_PATH")
    original = read_ranked_run_slot_v1(control.config)
    seed = selection.seed_reference(lane, control.config)
    require(seed == original.reference(), "SHADOW1_SEED_CHANGED")
    capture = _read(market / "market-capture.json")
    completed = _clock(capture["completed_at_utc"])
    require(
        started <= _clock(capture["started_at_utc"]) <= capture["final_observed_unix"] <= completed
        and capture["revision"] == run.sha
        and capture["source"] == "PUBLIC_OKX_EEA_FUTURES_AND_SWAP"
        and capture["private_gets"] == capture["orders_sent"] == capture["permits_created"] == 0
        and not capture["missing_collections"]
        and capture["final_cap21_round"] == 2,
        "SHADOW1_CAPTURE_CHANGED",
    )
    _exact(
        market,
        "market-capture.json",
        "zulassungspruefung.json",
        "slot1-publication.lock",
        "topology",
        "slot1-ranking",
        "slot1-cap21",
        "slot1-global-ranking",
        "cap21-1",
        "cap21-2",
        "universe-acquisition-1.json",
        "universe-acquisition-2.json",
        "economic-md-bundles.json.gz",
        "public-get-receipts.jsonl.gz",
    )
    _exact(market / "topology", "LANE_1", "durable_lane_assignment_v1")
    ranking, universe = market / "slot1-ranking", market / "slot1-cap21"
    assignment = current_global_run_config_v1(
        control.config,
        topology_root=market / "topology",
        ranking_root=ranking,
        universe_root=universe,
        revision=run.sha,
    )
    current = read_ranked_run_slot_v1(assignment)
    report = _read(market / "zulassungspruefung.json")
    require(
        _read(attempt / "slot.json") == assignment
        and current.global_assignment
        and current.lane_id == "LANE_1"
        and current.independent_shadow_session == root.name
        and current.prepared_slot4_session is None
        and current.selection.venue_native_id == cfg["native_instrument_id"]
        and current.instrument.canonical_instrument_id == cfg["canonical_instrument_id"]
        and report["repository_sha"] == run.sha
        and report["scope"] == "PREPARED_NONLIVE_TEST_COHORT"
        and report["observation_seconds"] == DURATION
        and report["instrument_valid_until"] == current.selection.valid_until
        and report["prepared_instruments"] == {"LANE_1": {"original": seed}}
        and report["cap21_root"] == str(universe)
        and report["cap22_root"] == str(ranking)
        and report["global_ranking_root"] == str(market / "slot1-global-ranking")
        and report["paper_slots"] == []
        and report["shadow_slots"]
        == [
            dict(
                status="CAP23_ACTIVE",
                session=root.name,
                slot_config=assignment,
                zuweisung=current.reference(),
                selection_root=str(current.selection_root),
                selection_digest=current.selection.integrity_digest,
            )
        ],
        "SHADOW1_REFRESH_CHANGED",
    )
    selected = _clock(current.selection.selected_at_wall_time)
    require(int(completed) <= selected, "SHADOW1_SELECTION_CLOCK")
    return current, max(completed, selected)


def _funding(folder, session, instrument, earliest, end):
    native = instrument.venue_native_inst_id
    require(instrument.instrument_type == "SWAP", "SHADOW1_SWAP_REQUIRED")
    records = _read(folder / "receipts.json")
    require(records.keys() == {"funding"}, "SHADOW1_FUNDING_ONLY")
    meta = records["funding"]
    path = review._regular(folder / "funding.json")
    body = path.read_bytes()
    received = _clock(meta["acquired_at_utc"])
    require(
        earliest <= received <= end
        and meta.pop("file") == str(path)
        and meta["pretrade_decision_id"] == f"{session}:funding"
        and meta["transport_class"] == "FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1"
        and meta["data_safety_source_kind"] == "real"
        and meta["error_class"] == ""
        and type(meta["http_status"]) is int
        and meta["body_sha256"] == sha256(body).hexdigest(),
        "SHADOW1_RECEIPT_CHANGED",
    )
    receipt = FreshPretradeGetTransportResultV1(
        **meta, payload=json.loads(body, object_pairs_hook=_unique)
    )
    queries = {"funding": preflight.routes(instrument)["funding"]}
    # The exact admission time is unknown. Prove the same rejection throughout
    # the interval, isolating exchange age from receipt age and settlement.
    for now in (received, end):
        payloads, acquired, _ = validate_public_paper_sources_v1(
            {"funding": receipt}, queries=queries, observed_unix=now
        )
        item = _one(payloads["funding"], native)
        stamp = _timestamp(item)
        require(
            received - stamp / 1000 > 180 and end < _timestamp(item, "fundingTime") / 1000,
            "SHADOW1_STALE_FUNDING_UNPROVEN",
        )
        try:
            terms(item, native, instrument.instrument_type, acquired["funding"], now)
        except FundingOutsideWindow as exc:
            require(str(exc) == REJECTION, "SHADOW1_WRONG_REJECTION")
        else:
            raise ValueError("SHADOW1_REJECTION_NOT_REPRODUCED")
    return dict(
        body_sha256=receipt.body_sha256, acquired_at_utc=receipt.acquired_at_utc, event_ms=stamp
    )


def _original(row):
    require(row["state"] in ("UNCERTAIN", FINAL), "SHADOW1_NOT_PENDING")
    if row["state"] == FINAL:
        require(len(row["events"]) >= 4, "SHADOW1_HISTORY_CHANGED")
        prev, last = row["events"][-2:]
        require(
            last == dict(state=FINAL, reason=row["reason"], at=row["updated"])
            and prev["at"] <= last["at"] <= time.time(),
            "SHADOW1_HISTORY_CHANGED",
        )
        row = dict(
            row,
            state=prev["state"],
            reason=prev["reason"],
            updated=prev["at"],
            events=row["events"][:-1],
        )
    states = [e["state"] for e in row["events"]]
    require(
        row["state"] == "UNCERTAIN"
        and row["reason"] == "SLOT_1_EXIT_1"
        and states[-3:] == ["PREPARING", "STARTING", "UNCERTAIN"]
        and all(s == "QUEUED" for s in states[:-3]),
        "SHADOW1_NOT_FIRST_START",
    )
    return row


def _record(queue, run, row, root, files, digest):
    with queue.transaction() as db:
        current = queue._verify(db, run)[1]
        history = [
            dict(e)
            for e in db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=1 ORDER BY rowid",
                (run.id,),
            )
        ]
        require(
            dict(current, events=history) == row and current["state"] == "UNCERTAIN",
            "SHADOW1_JOB_CONFLICT",
        )
        require(_inventory(root) == files, "SHADOW1_SOURCES_CHANGED")
        now = time.time()
        require(now >= current["updated"], "SHADOW1_CLOCK_REGRESSION")
        reason = PREFIX + digest
        cursor = db.execute(
            "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=1 AND state='UNCERTAIN'",
            (FINAL, reason, now, run.id),
        )
        require(cursor.rowcount == 1, "SHADOW1_JOB_CONFLICT")
        db.execute("INSERT INTO events VALUES(?,1,?,?,?)", (run.id, FINAL, reason, now))
        require(_inventory(root) == files, "SHADOW1_SOURCES_CHANGED")


def resolve(queue, run, approval, *, confirm=None):
    require(run.sha == REFERENCE, "SHADOW1_UNREVIEWED_START_PATH")
    root = queue.root / run.session(1)
    with ExitStack() as stack:
        locks = {}
        for path in (
            queue.root / "slot-1.lock",
            root / "vorbereitung.lock",
            root / "Steuerung" / root.name / "start.lock",
        ):
            lock = stack.enter_context(review._regular(path).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locks[path] = lock
        rows, deadline = review._snapshot(queue, run)
        row = rows[1]
        original = _original(row)
        binding = review._binding(queue.root.parent, run, 1, original, deadline, approval)
        files = _inventory(root)
        market, attempt = _attempt(root)
        current, earliest = _selection(
            root, market, attempt, run, binding, original["events"][-2]["at"]
        )
        funding = _funding(
            attempt / "public-facts", root.name, current.instrument, earliest, original["updated"]
        )
        current.require_current_v1(_clock(funding["acquired_at_utc"]))
        current.require_current_v1(original["updated"])
        require(files == _inventory(root), "SHADOW1_SOURCES_CHANGED")
        require(
            all(
                os.path.samestat(os.fstat(f.fileno()), review._regular(p).stat())
                for p, f in locks.items()
            ),
            "SHADOW1_LOCK_CHANGED",
        )
        digest = sha256(
            encode(
                dict(source=run.identity(), job=original, files=files, rejection=REJECTION)
            ).encode()
        ).hexdigest()
        require(confirm is None or confirm == digest, "SHADOW1_PROOF_CHANGED")
        if row["state"] == FINAL:
            require(row["reason"] == PREFIX + digest, "SHADOW1_HISTORY_CHANGED")
        elif confirm is not None:
            _record(queue, run, row, root, files, digest)
            after = review._snapshot(queue, run)[0][1]
            require(
                after["state"] == FINAL
                and after["reason"] == PREFIX + digest
                and _original(after) == original,
                "SHADOW1_READBACK",
            )
        return dict(
            session=root.name,
            source_sha=run.sha,
            proof_sha256=digest,
            funding=funding,
            reproduced=REJECTION,
            state=FINAL if confirm is not None else row["state"],
            authority="NONE",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument("--confirm-proof")
    args = parser.parse_args()
    host.clean_revision(args.approved_sha)
    require(github("branches/main")["commit"]["sha"] == args.approved_sha, "MAIN_REVISION_MISMATCH")
    run = checked_run(args.run_id, args.source_sha)
    approval = host.LocalApproval(args.operator, args.freigabe_identitaet)
    print(json.dumps(resolve(Journal(args.root), run, approval, confirm=args.confirm_proof)))


if __name__ == "__main__":
    main()
