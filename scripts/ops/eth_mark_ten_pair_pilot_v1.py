"""Consume the ten planned research pairs. All writes are scoped to one plan and mode."""

import argparse
import fcntl
from fractions import Fraction
from pathlib import Path

from scripts.ops import eth_mark_pilot_service_v1 as service

read, save, digest = service.read, service.save, service.digest
require = service.binding.require


def tick(base, state, pilot, isolated):
    results = []
    terms = []
    for ordinal in range(1, 11):
        directory = state / f"pair-{ordinal:02d}"
        status = service.process(base, directory, pilot, isolated, ordinal)
        results.append(status)
        if status != "SL11_SAVED":
            continue
        result = read(directory / "result.json")
        resolution = read(directory / "aufloesung.json")
        forecast = read(directory / "prognose.json")
        ack = read(directory / "vorab.json")
        require(
            result["resolution"] == digest(resolution)
            and resolution["prediction"] == ack["digest"] == digest(forecast)
            and digest(ack) == resolution["readback"]
            and forecast["pair"] == pilot["pairs"][ordinal - 1],
            "wrong score evidence",
        )
        measured = Fraction(resolution["target_rate"])
        gain = abs(Fraction(forecast["baseline"]) - measured) - abs(
            Fraction(forecast["forecast"]) - measured
        )
        terms.append(dict(pair=ordinal, result=digest(result), error_difference=str(gain)))
    if all(s in ("SL11_SAVED", "INELIGIBLE") for s in results):
        complete = len(terms) == 10
        summary = dict(
            plan=digest(pilot),
            isolated=isolated,
            status="SCORED" if complete else "UNDECIDABLE",
            pairs=results,
            terms=terms,
            mean_error_difference=str(sum(Fraction(t["error_difference"]) for t in terms) / 10)
            if complete
            else None,
        )
        save(state / "pilot-result.json", summary)
        require(read(state / "pilot-result.json") == summary, "pilot result mismatch")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "archive", "state"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--plan-digest", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--isolated", action="store_true")
    args = parser.parse_args()
    runner = service.binding.runner
    provenance = runner.sl01.inspect_code_provenance_v1(runner.feed.REPO)
    require(
        provenance.git_sha == args.revision
        and provenance.working_tree_status == runner.sl01.WORKING_TREE_CLEAN,
        "unexpected service checkout",
    )
    pilot = read(args.plan)
    require(digest(pilot) == args.plan_digest, "foreign pilot plan")
    state = args.state / ("isolated" if args.isolated else "regular") / args.plan_digest
    state.mkdir(parents=True, exist_ok=True)
    with (state / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(" ".join(tick(args.archive, state, pilot, args.isolated)), flush=True)


if __name__ == "__main__":
    main()
