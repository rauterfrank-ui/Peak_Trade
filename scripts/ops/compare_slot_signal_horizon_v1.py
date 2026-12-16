"""Read the Step 09 evidence and original scheduled Paper books. JSON to stdout only."""

import argparse
import gzip
import json
import re
import sys
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path

from scripts.ops import scheduled_double_play_source_v1 as source
from scripts.ops import scheduled_learning_economics_v1 as economics
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import scheduled_double_play_v1 as dp
from src.experiments import slot_signal_horizon_v1 as study
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1


def _check_original_turns(points, session, lane):
    turns = [p for p in points if p.switched]
    for i, (p, link) in enumerate(zip(turns, session["links"], strict=True)):
        event_ms = D(str(link["event"])) * 1000
        if (
            event_ms != int(event_ms)
            or p.cycle != f"{session['session']}:occupied:{int(event_ms)}:LANE_{lane}"
        ):
            raise ValueError("HORIZON_TRIGGER")
        # This control is never passed to the forecast. Reprice the separate
        # Step 09 comparison up to the next booked turn on the original books.
        check = link["next_compare"]
        if i + 1 == len(turns):
            if check is not None:
                raise ValueError("HORIZON_TAIL")
            continue
        end = turns[i + 1]
        close, hold, finish = p.cash(-p.old), end.cash(-p.old), end.cash(-p.target)
        if (
            None in (check, close, hold, finish)
            or end.decision != check["end"]
            or end.book_time != check["time"]
            or end.deadline != p.deadline
            or close - hold != D(check["exit_minus_hold"])
            or p.booked + finish - close != D(check["turn_minus_exit"])
        ):
            raise ValueError("HORIZON_NEXT_BOOK")


def _capture(session):
    name = session["session"]
    match = re.fullmatch(r"scheduled-([0-9]+)-s([25])", name)
    if not match:
        raise ValueError("HORIZON_SESSION")
    run_id, lane = match.groups()
    base = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1"
    identity = json.loads((base / "inputs" / run_id / "generation.json").read_bytes())["identity"]
    run = Run(*json.loads(identity)[-3:], 1)
    if (
        run.identity() != identity
        or run.session(int(lane)) != name
        or run.sha != session["revision"]
    ):
        raise ValueError("HORIZON_RUN")
    projection = economics._projection(run, int(lane))
    if projection["content_digest"] != session["projection"]:
        raise ValueError("HORIZON_PROJECTION")
    root = base / "receiver" / name
    if root.resolve() != root:
        raise ValueError("HORIZON_REDIRECT")
    packet = projection["packet"]
    profile = json.loads((root / "paper-profile.json").read_bytes())
    if (
        profile["contract"]["quote_currency"] != session["currency"]
        or profile["contract"]["symbol"] != packet["native"]
    ):
        raise ValueError("HORIZON_CONTRACT")
    points = list(source.capture(root, packet))
    _check_original_turns(points, session, lane)
    return packet["native"], points


def compare_archive_v1(archive, expected_sha256):
    raw = archive.read_bytes()
    if sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("HORIZON_EVIDENCE_DIGEST")
    evidence = json.loads(gzip.decompress(raw))
    sessions = evidence["sessions"]
    if (
        evidence["schema"] != "schritt09.paper.1"
        or not sessions
        or len({s["session"] for s in sessions}) != len(sessions)
    ):
        raise ValueError("HORIZON_ARCHIVE")
    repo = Path(__file__).resolve().parents[2]
    paths = [
        repo / "docs/ops/specs/SLOT_SIGNAL_HORIZON_PLAN_V1.md",
        *(Path(module.__file__).resolve() for module in (study, dp, source, economics)),
        Path(__file__).resolve(),
    ]
    manifest = dict(
        schema="signal_horizon_diagnostic.v1",
        archive=expected_sha256,
        sources={
            str(path.relative_to(repo)): sha256(path.read_bytes()).hexdigest() for path in paths
        },
        python=sys.version,
        lock=sha256((repo / "uv.lock").read_bytes()).hexdigest(),
        max_book_lag_s=dp.MAX_LAG,
    )
    identity = canonical_digest_v1(manifest)
    results = []
    for session in sessions:
        symbol, points = _capture(session)
        report = study.compare_signal_horizons_v1(points, session)
        if report != study.compare_signal_horizons_v1(points, session):
            raise ValueError("HORIZON_UNSTABLE_REPLAY")
        results.append(dict(report, instrument=symbol, projection=session["projection"]))
    body = dict(
        identity=identity,
        manifest=manifest,
        sessions=results,
        authority="NONE",
        productive_apply_authorized=False,
        independent_quality_proven=False,
    )
    return dict(body=body, sha256=canonical_digest_v1(body))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    print(
        json.dumps(compare_archive_v1(args.archive, args.sha256), sort_keys=True, allow_nan=False)
    )


if __name__ == "__main__":
    main()
