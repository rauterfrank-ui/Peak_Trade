"""Step 20. Reproduce pinned Paper observations. No runtime access or allocations."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import prepare_double_play_regime_v1 as previous
from src.experiments import double_play_portfolio_v1 as study
from src.experiments.double_play_portfolio_v1 import digest, require, sealed


def sources(seven):
    root = Path(seven["root"])
    base = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    require(
        root == root.resolve() and root.parent == base and root.name == seven["session"], "ROOT"
    )

    def read(name):
        p = root / name
        require(p.resolve() == p and p.is_file(), "SOURCE")
        return json.loads(p.read_bytes())

    profile = read("paper-profile.json")
    require(digest(profile) == seven["profile"], "PROFILE")
    return profile, read("opening-fill.json"), read("opening-plan.json")


def prepare(args):
    prev = previous.report(args.regime, args.trusted_regime)
    require(
        prev["schema"] == "double_play_regime.v1"
        and prev["source"]["gaps"] == args.trusted_gaps
        and previous.prepare(SimpleNamespace(**{**vars(args), "verify": args.regime}))["status"]
        == "REGIME_VERIFIED",
        "PARENT",
    )
    links = prev["source"]
    six = previous.load(args.step06, links["opening"], plain=True)
    seven = previous.load(args.step07, links["steps"][0])
    eight = previous.load(args.step08, links["steps"][2])
    comparison = previous.report(args.comparison, links["comparison"])
    accounts = []
    for session, original, turns, measure in zip(
        prev["sessions"], seven["sessions"], eight["sessions"], comparison["sessions"], strict=True
    ):
        (opening,) = [v for v in six["cases"] if v["root"] == original["root"]]
        accounts.append(
            study.account(session, opening, *sources(original), turns, measure, eight["policy"])
        )
    body = dict(
        schema="double_play_portfolio.v1",
        source=dict(
            regime=args.trusted_regime,
            analysis=sha256(Path(study.__file__).read_bytes()).hexdigest(),
            reader=sha256(Path(__file__).read_bytes()).hexdigest(),
        ),
        liquidity_policy=eight["policy"],
        accounts=accounts,
        portfolio=study.boundaries(accounts),
        authority="NONE",
        productive_apply_authorized=False,
        training_allowed=False,
    )
    if args.verify:
        require(
            digest(previous.report(args.verify, args.trusted_portfolio)) == digest(body), "READBACK"
        )
        return dict(status="PORTFOLIO_VERIFIED", sha256=digest(body), authority="NONE")
    return sealed(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step06", "step07", "step08", "step09", "comparison", "gaps"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--regime", type=Path, required=True)
    parser.add_argument("--trusted-gaps", required=True)
    parser.add_argument("--trusted-regime", required=True)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-portfolio")
    args = parser.parse_args()
    if (args.verify is None) != (args.trusted_portfolio is None):
        parser.error("verification needs a separate digest")
    print(json.dumps(prepare(args), sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
