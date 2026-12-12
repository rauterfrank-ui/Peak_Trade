"""One idempotent pass of the research-only ETH pair-1 consumer. No capture or trading."""

import argparse
import fcntl
from pathlib import Path

from scripts.ops import eth_mark_pilot_binding_v1 as binding
from scripts.ops import eth_mark_pilot_units_v1 as units

PLAN = "12a2fff60d3ee18765861a4783a0f00ecb0c451014e2a5603b183532d043e374"
read, save, digest = binding.read_v1, binding.publish_v1, binding.digest_v1


def process(base, directory, pilot, isolated, ordinal=1):
    pair, source, target = binding._plans(pilot, ordinal, isolated)
    final = directory / "result.json"
    if final.exists():
        result = read(final)
        binding.require(
            result["plan"] == digest(pilot)
            and result["pair"] == ordinal
            and result["isolated"] == isolated,
            "wrong final result",
        )
        if result["status"] == "SL11_SAVED":
            binding.require(
                digest(read(directory / "sl11.json")) == result["sl11"], "wrong SL11 result"
            )
        return result["status"]

    def finish(status, **details):
        save(
            final,
            dict(status=status, plan=digest(pilot), pair=ordinal, isolated=isolated, **details),
        )
        return read(final)["status"]

    ack = directory / "vorab.json"
    now = binding.stamp(binding.runner.feed.now())
    if not isolated and now < binding.stamp(pair["source"]["start"]):
        return "WAIT_SOURCE"
    target_root = base / digest(target["experiment_id"])
    if not ack.exists() and (
        (target_root / "attempts").exists()
        or (not isolated and now >= binding.stamp(pair["follow"]["start"]))
    ):
        return finish("INELIGIBLE", reason="no readback before follow window")
    ids = {}
    for path in (base / "sl08").glob("*/intake.json"):
        acquisition = read(path)["acquisition_id"]
        if acquisition in (source["experiment_id"], target["experiment_id"]):
            binding.require(acquisition not in ids, "ambiguous acquisition")
            ids[acquisition] = path.parent.name
    if source["experiment_id"] not in ids:
        return "WAIT_SOURCE"
    try:
        binding.freeze(
            base, directory, pilot, ordinal, ids[source["experiment_id"]], isolated=isolated
        )
        if target["experiment_id"] not in ids:
            return "WAIT_FOLLOW"
        bound = [units.bind(base, w["experiment_id"], pilot["revision"]) for w in (source, target)]
        (a, x), (b, y) = bound
        unit, proof = binding.resolve(
            base, directory, pilot, ordinal, a, y["experiment_id"], isolated=isolated
        )
    except ValueError as exc:
        if str(exc) in (
            "empty rate denominator",
            "target capture already started",
            "invalid knowledge time",
        ):
            return finish("INELIGIBLE", reason=str(exc))
        raise
    rules = units.allowed_rules(bound)
    if len(rules) != 2:
        return finish("INELIGIBLE", reason="incompatible acquisition evidence")
    req = units.meta.CanonicalMetaLearningRequestV1(
        (unit, b),
        b.evidence_created_at,
        units.meta.MetaLearningPolicyV1(2, 5, 2, 0.5),
        compatibility_contract=units.gate.ComparisonCompatibilityContractV1(
            "eth_disjoint_mark_windows_v1", rules
        ),
    )
    out = units.runner.sl02.canonical_record_payload(
        units.meta.build_canonical_meta_learning_v1(req)
    )
    if out["comparison_pair_results"][0]["overall_comparability"] != "COMPARABLE":
        return finish("INELIGIBLE", reason="SL05 rejected pair")
    binding.require(
        set(out["input_lineage"]["experiment_ids"]) == {proof["source_eid"], proof["target_eid"]},
        "SL11 lineage mismatch",
    )
    save(directory / "sl11.json", out)
    return finish(
        "SL11_SAVED", sl11=digest(read(directory / "sl11.json")), resolution=digest(proof)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "archive", "state"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--isolated", action="store_true")
    args = parser.parse_args()
    provenance = binding.runner.sl01.inspect_code_provenance_v1(binding.runner.feed.REPO)
    binding.require(
        provenance.git_sha == args.revision
        and provenance.working_tree_status == binding.runner.sl01.WORKING_TREE_CLEAN,
        "unexpected service checkout",
    )
    pilot = read(args.plan)
    binding.require(digest(pilot) == PLAN, "foreign pilot plan")
    directory = args.state / ("isolated" if args.isolated else "regular") / "pair-01"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        print(process(args.archive, directory, pilot, args.isolated), flush=True)


if __name__ == "__main__":
    main()
