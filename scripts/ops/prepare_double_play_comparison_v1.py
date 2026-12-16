"""Read the matched Paper evidence and emit the Step 13 diagnostic report on stdout."""

import argparse
from decimal import Decimal as D
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from time import time_ns

from scripts.ops import compare_slot_signal_horizon_v1 as archive
from scripts.ops import prepare_double_play_memory_report_v1 as memory
from scripts.ops.prepare_double_play_reopening_v1 import _read
from src.experiments import double_play_comparison_v1 as comparison
from src.experiments.double_play_comparison_v1 import digest, require

ROOT = Path(__file__).resolve().parents[2]


def _raw_books(session, history, legacy, points):
    root = (
        Path.home()
        / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
        / session["session"]
    )
    require(
        root.resolve() == root
        and sha256((root / "MANIFEST.sha256").read_bytes()).hexdigest() == legacy["manifest"],
        "MANIFEST",
    )
    hashes = {}
    for p, r, h in zip(points, session["points"], history["rows"], strict=True):
        folder = h["result_folder"]
        require(
            re.fullmatch("[a-f0-9]{32}", folder)
            and p.decision == h["decision"]
            and p.episode == h["episode"]
            and p.cycle == h["cycle"]
            and r["packet"] == h["packet"]
            and p.switched is h["L10_reset"]
            and p.old == D(h["contracts"])
            and p.distance == D(str(h["distance"]))
            and p.counter == D(str(h["L9_counter"])),
            "DECISION",
        )
        path = root / "public" / folder / "book.json"
        require(path.resolve() == path, "BOOK_PATH")
        raw = path.read_bytes()
        (book,) = json.loads(raw)["data"]
        require(
            int(book["ts"]) / 1000 == p.book_time
            and all(
                tuple((D(x[0]), D(x[1])) for x in book[side]) == getattr(p.book, side)
                for side in ("asks", "bids")
            ),
            "BOOK_SOURCE",
        )
        hashes[p.decision] = sha256(raw).hexdigest()
    for link in session["links"]:
        require(hashes[link["decision"]] == link["execution_book"], "START_BOOK")
        for w in link["windows"].values():
            if w["status"] == "MEASURED":
                require(hashes[w["end"]] == w["book"], "END_BOOK")
    return hashes


def prepare(args, started):
    expected = memory.prepare(args.plan, args.step09, args.trusted_seal, started)
    memory.report.read_report(json.loads(args.report.read_bytes()), expected, args.trusted_report)
    history = expected["body"]
    plan = json.loads(args.plan.read_bytes())["prepared"]
    require(
        plan["plan_id"] == history["plan_id"] == memory.report.plans.digest(plan["plan"]), "PLAN"
    )
    pairs = plan["plan"]["pairs"]
    archive_hash = pairs[0]["dataset"]["archive"]
    nine = _read(args.step09, archive_hash, "schritt09.paper.1")
    seven = _read(args.step07, nine["sources"][0], "peaktrade.step07.v1")
    raw = args.observations.read_bytes()
    require(sha256(raw).hexdigest() == seven["legacy"] == nine["sources"][1], "REFERENCE")
    reference = json.loads(raw)
    require(digest(reference["body"]) == reference["sha256"], "REFERENCE_BODY")
    inputs = []
    for session, earlier, legacy, pair, selection in zip(
        nine["sessions"],
        seven["sessions"],
        reference["body"]["sessions"],
        pairs,
        history["diagnostic_input"],
        strict=True,
    ):
        require(
            all(
                session[k] == earlier[k] == legacy[k] == pair["split"][k]
                for k in ("session", "revision")
            )
            and session["projection"] == legacy["projection"] == pair["dataset"]["projection"]
            and session["currency"] == legacy["currency"] == pair["split"]["currency"]
            and legacy["native"] == pair["split"]["instrument"],
            "SOURCE",
        )
        points, path, proof = comparison.repeat(archive._capture, session, pair)
        hashes = _raw_books(session, earlier, legacy, points)
        inputs.append((points, path, proof, hashes, session, legacy, pair, selection))
    # Finish both original replays for every session before comparing alternatives.
    sessions = [comparison.compare(*group, history=history) for group in inputs]
    files = [
        Path(__file__).resolve(),
        Path(comparison.__file__).resolve(),
        Path(archive.__file__).resolve(),
        Path(archive.source.__file__).resolve(),
        Path(archive.dp.__file__).resolve(),
        Path(archive.study.__file__).resolve(),
        Path(memory.__file__).resolve(),
    ]
    body = dict(
        schema="double_play_comparison.v1",
        archive=archive_hash,
        reference=nine["sources"][1],
        original_reader=reference["body"]["reader"],
        report=args.trusted_report,
        plan=history["plan_id"],
        assignment=history["assignment"],
        sources={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files},
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
        independent_test_allowed=False,
        scope="HISTORICAL_DIAGNOSTIC_ONLY",
    )
    return dict(body=body, sha256=digest(body))


def main():
    started = time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step09", "observations", "plan", "report"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trusted-seal", required=True)
    parser.add_argument("--trusted-report", required=True)
    parser.add_argument("--verify", type=Path, help="Step 13 gzip JSON")
    parser.add_argument("--trusted-comparison")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_comparison is None):
        parser.error("--verify and --trusted-comparison must be supplied together")
    expected = prepare(args, started)
    if args.verify:
        with gzip.open(args.verify, "rb") as stream:
            expected = comparison.read_report(json.load(stream), expected, args.trusted_comparison)
    print(json.dumps(expected, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
