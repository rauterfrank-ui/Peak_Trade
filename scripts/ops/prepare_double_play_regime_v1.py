"""Step 19. Offline attribution from externally pinned archive inputs. JSON stdout only."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from src.experiments import double_play_regime_v1 as study
from src.experiments.double_play_regime_v1 import digest, require, sealed, regimes


def load(path, anchor, plain=False):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == anchor, "ARCHIVE")
    return json.loads(data if plain else gzip.decompress(data))


def report(path, anchor):
    with gzip.open(path) as f:
        record = json.load(f)
    body = record["body"]
    require(
        record["sha256"] == anchor == digest(body)
        and body["authority"] == "NONE"
        and body["productive_apply_authorized"] is False,
        "REPORT",
    )
    return body


def prepare(args):
    gaps = report(args.gaps, args.trusted_gaps)
    require(gaps["schema"] == "double_play_reality_gap.v1", "SCHEMA")
    source = gaps["source"]
    measures = report(args.comparison, source["comparison"])
    nine = load(args.step09, source["archive"])
    seven = load(args.step07, nine["sources"][0])
    eight = load(args.step08, nine["sources"][2])
    six = load(args.step06, seven["evidence06"], plain=True)
    require(
        measures["archive"] == source["archive"]
        and seven["schema"] == "peaktrade.step07.v1"
        and eight["schema"] == "schritt08.paper.1"
        and nine["schema"] == "schritt09.paper.1",
        "ANCESTRY",
    )
    sessions = []
    for a, b, n, m, g in zip(
        seven["sessions"],
        eight["sessions"],
        nine["sessions"],
        measures["sessions"],
        gaps["sessions"],
        strict=True,
    ):
        (opening,) = [v for v in six["cases"] if v["root"] == a["root"]]
        require(
            n["session"] == a["session"]
            and g["scope"] == "SEEN_PAPER_DIAGNOSTIC"
            and g["future"]["status"] == "WAITING_FOR_STEPS_25_27",
            "SCOPE",
        )
        sessions.append(study.session_report(opening, a, b, m, g))
    require(len(sessions) == len({s["session"] for s in sessions}) > 0, "SESSION")
    body = dict(
        schema="double_play_regime.v1",
        source=dict(
            gaps=args.trusted_gaps,
            comparison=source["comparison"],
            archive=source["archive"],
            opening=seven["evidence06"],
            steps=nine["sources"],
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
            analysis=sha256(Path(study.__file__).read_bytes()).hexdigest(),
            contract=sha256(Path(regimes.__file__).read_bytes()).hexdigest(),
        ),
        mapping=regimes.MAPPING_MODE_SEPARATION,
        research_labels=dict.fromkeys(regimes.REQUIRED_REGIME_FAMILIES),
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
        training_allowed=False,
        scope="ARCHIVED_PAPER_DIAGNOSTIC",
        independent_reference="MISSING",
    )
    if args.verify:
        require(digest(report(args.verify, args.trusted_regime)) == digest(body), "READBACK")
        return dict(status="REGIME_VERIFIED", sha256=digest(body), authority="NONE")
    return sealed(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step06", "step07", "step08", "step09", "comparison", "gaps"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trusted-gaps", required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-regime")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_regime is None):
        parser.error("verification needs a separate digest")
    print(json.dumps(prepare(args), sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
