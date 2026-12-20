"""I09. Offline readback of the pinned Paper diagnostic only. JSON on stdout."""

import argparse
from decimal import Context, localcontext
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_forecast_v1 as original
from scripts.ops import prepare_double_play_learning_intake_v1 as prior
from scripts.ops.prepare_double_play_regime_v1 import report
from src.experiments import double_play_forecast_loop_v1 as loop
from src.experiments import double_play_learning_intake_v1 as intake
from src.experiments.double_play_forecast_loop_v1 import digest, read, require, sealed

SNAPSHOT = "edb55cd8c563c272ce66e0522dca41c31ea3229eb2f5b1aa769265b83826676d"
BATCH = "c5f490e0eb51eb2964bc638f458a188ba0c73752121aa96bf261eb9e26aef057"
CYCLE = "dcc19f6d521d93df414d0679059d6498f7bb22a87004e9bb58561e9b4843a0f8"
PLAN = "9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8"


# Step 13 bound the original Step 12 reader. I29 changed only this source
# in its manifest. The historical and replay projections have distinct pins.
STEP13 = "ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024"
STEP13_I29 = "6ffc440d271648ef72eee2a0329ab2a0073ad74e24ecb0c23cc755ac770bdb2d"
MEMORY = "scripts/ops/prepare_double_play_memory_report_v1.py"
# SHA-256 of the Git blobs at 693a3f702 and 84094ce9e respectively.
# Neither local feature commit needs to survive a squash merge.
ORIGINAL_MEMORY = "8038ff4377f232c5f96c9ccfebee3091126a07a33f964d6cf55d901844356c02"
I29_MEMORY = "4c4c1f8bdcabc925b4473a57c085828156334b480d15616c411540f02751b20b"


# I55 added optional switch evidence. Historical capture still uses two arguments.
# Bind the exact byte generations and the entire derived Step 13 document independently.
PAPER_SOURCE = "scripts/ops/scheduled_double_play_source_v1.py"
ORIGINAL_PAPER = "67c2fa98e08f47fee46f93b113040cd18ea6f0b3d4f5cb6a004875b5245c4de1"
I55_PAPER = "ea453b0b4f10895cc1083dad6899da7799e52af4a886085755ade0f938c016ed"
STEP13_I55 = "d505601c151be24ceab5418551e55749ac972dce82c4dffc1173e8c90a559cd9"


# I87 registers the original inputs without changing the historical calculation.
I87_PAPER = "ed61edf1f8981a506ae1249da35b8073ac0bc87926eecc09a3da6591aa17881f"
STEP13_I87 = "84e4f790483a1e87c12508584a886c6cfdd15e6e7e8a5f1bc54cf531c25e942d"


ACCOUNTING = "src/ops/productive_futures_accounting_runtime_binding_v1/accounting_engine_v1.py"
PLAN_ACCOUNTING = "cd7552a96e0be1426919d56d811fa38ead68e46bc55b482acfe0b0308b8077f8"
I62_ACCOUNTING = "1e038b515e32e750959510fbba2e4cd80e4d6341e8137be74f57a8811151a96a"


def paper_source(root):
    path = root / PAPER_SOURCE
    require(path.resolve() == path and path.is_file(), "PAPER_PATH")
    current = sha256(path.read_bytes()).hexdigest()
    require(current in (ORIGINAL_PAPER, I55_PAPER, I87_PAPER), "PAPER_SOURCE")
    return current


def historical_paths_spec(spec):
    """Project only verified Paper and accounting sources back to the sealed Step 15 rules."""
    sources = spec["sources"]
    require(sources[PAPER_SOURCE] == paper_source(original.ROOT), "PATHS_SOURCE")
    path = original.ROOT / ACCOUNTING
    require(path.resolve() == path and path.is_file(), "ACCOUNTING_PATH")
    current = sha256(path.read_bytes()).hexdigest()
    require(
        current in (PLAN_ACCOUNTING, I62_ACCOUNTING) and sources.get(ACCOUNTING) == current,
        "ACCOUNTING_SOURCE",
    )
    return dict(
        spec, sources={**sources, PAPER_SOURCE: ORIGINAL_PAPER, ACCOUNTING: PLAN_ACCOUNTING}
    )


def paper_replay(comparison):
    # I31 retains the exact I29 projection as its historical reader receipt.
    require(digest(comparison) == STEP13_I29, "REPLAY_SOURCE")
    sources = comparison["sources"]
    require(sources[PAPER_SOURCE] == ORIGINAL_PAPER, "ORIGINAL_PAPER")
    current = paper_source(original.ROOT)
    if current == ORIGINAL_PAPER:
        return comparison, STEP13_I29
    replay = dict(comparison, sources={**sources, PAPER_SOURCE: current})
    if current == I87_PAPER:
        require(digest(replay) == STEP13_I87, "I87_REPLAY_SOURCE")
        return replay, STEP13_I87
    require(digest(replay) == STEP13_I55, "I55_REPLAY_SOURCE")
    return replay, STEP13_I55


def verified_plan(root, comparison, anchor):
    """Retain the archived Step 13 identity and check the I29 and Paper source projections."""
    started = time_ns()
    path = prior._file(root, "11")
    require(digest(comparison) == anchor == STEP13, "COMPARISON")
    require(comparison["sources"][MEMORY] == ORIGINAL_MEMORY, "ORIGINAL_READER")
    require(sha256((original.ROOT / MEMORY).read_bytes()).hexdigest() == I29_MEMORY, "I29_READER")
    # No new pin derived from the archive is trusted. The complete replay
    # body must match the second, fixed digest before calling the same owner.
    comparison = dict(comparison, sources={**comparison["sources"], MEMORY: I29_MEMORY})
    comparison, replay_id = paper_replay(comparison)
    rebuilt = prior.memory.prepare(path, prior._file(root, "09"), PLAN, started)
    prior.memory.report.read_report(
        json.loads(prior._file(root, "12").read_bytes()), rebuilt, comparison["report"]
    )
    plan, _ = original.verify_inputs(
        json.loads(path.read_bytes()), sealed(comparison), PLAN, replay_id, started
    )
    return plan


def _intake(root):
    path = root / "I08-Lernbelege-2026-12-17.json.gz"
    require(path.is_file() and path.resolve() == path, "PATH")
    with gzip.open(path) as f:
        state = read(json.load(f), SNAPSHOT)
    require(
        set(state) == {"batch", "ack", "receipt"}
        and intake._receipt(state, BATCH) == state["receipt"],
        "ACK",
    )
    rows = [r for r in state["batch"]["body"]["rows"].values() if r["kind"] == "GAP_REVIEW"]
    gaps = {r["parent"]: r["value"] for r in rows}
    require(len(gaps) == len(rows), "DUPLICATE")
    return gaps


def _link(gap, case, back, path, source, paper, a):
    item = read(back, path["source"])
    require(
        item["original"] == path["original"] == source["parent"] == case["historical"]["parent"]
        and case["decision"]
        == source["decision"]
        == item["decision"]
        == path["decision"]
        == gap["decision"]
        and gap["loop_feedback"] == path["source"]
        and path["gvef_case"] == item["gvef_source"] == digest(case)
        and path["actions"] == case["actions"]
        and path["reached"] is case["reached"] is paper["path_reached"],
        "LINEAGE",
    )
    require(
        digest(paper) == digest(gap["paper"])
        and digest(a) == digest(item["A"])
        and path["A"]
        == (
            a
            and dict(
                previous=a["previous"],
                read=a["read"],
                measured=a["measured_net"],
                known=a["known"],
                observed=a["observed"],
            )
        ),
        "READBACK",
    )
    if a:
        require(
            paper["expected"] == a["read"]["estimate"]
            and paper["observed"] == a["measured_net"]
            and paper["choice"] == a["read"]["action"]
            and (not case["reached"] or case["actions"]["candidate"] == paper["choice"])
            and gap["score"]["absolute_error"] == (a["score"] and a["score"]["absolute_error"]),
            "SCORE",
        )
    else:
        require(source["cohort"] != "COMMON_EXIT" and not case["reached"], "VETO")
    return dict(
        original=path["original"],
        feedback=path["source"],
        decision=case["decision"],
        reached=case["reached"],
        actions=case["actions"],
        status=paper["status"],
        cohort=source["cohort"],
        paper=digest(paper),
        window=paper["window_digest"],
    )


def _session(m, p, review, back, cycle, gaps, timing):
    primary = str(timing["primary_seconds"])
    require(
        m["session"]
        == p["session"]
        == review["claim"]["session"]
        == back["session"]
        == cycle["session"]
        and m["currency"] == p["currency"] == cycle["currency"]
        and m["instrument"] == p["instrument"]
        and m["registration"] == p["registration"]
        and p["registration"]["disposition"] == "DIAGNOSTIC_ONLY"
        and cycle["horizon"]["forecast_seconds"] == timing["primary_seconds"],
        "SCOPE",
    )
    exits = [r for r in m["rows"] if r["role"] == "EXIT"]
    common = [r for r in exits if r["cohort"] == "COMMON_EXIT"]
    require(
        [r["decision"] for r in common] == p["registration"]["development"]
        and [
            dict(decision=r["decision"], reason=r["cohort"])
            for r in exits
            if r["cohort"] != "COMMON_EXIT"
        ]
        == p["registration"]["excluded"],
        "ROSTER",
    )
    horizons = {}
    for h in loop.model.signal.dp.HORIZONS:
        targets = [r for r in m["targets"] if r["horizon_seconds"] == h]
        result = loop.replay(p["packets"], common, targets, h)
        rows = [r["reads"]["included"] for r in result["rows"].values()]
        require(
            digest(dict(rows=rows, summary=loop.model.summarize(rows)))
            == digest(p["horizons"][str(h)]),
            "FORECAST",
        )
        horizons[str(h)] = result
    by_id = {r["decision"]: r for r in m["rows"]}
    history = {}
    cases = []
    main = horizons[primary]
    for source, case, old, path in zip(
        exits, review["cases"], back["cases"], cycle["cases"], strict=True
    ):
        row = main["rows"].get(source["decision"])
        a = loop.reconcile(main, row) if row else None
        paper = intake.gap_owner.paired(
            case,
            row["reads"]["included"]["frozen"] if row else None,
            source["windows"][primary],
            source,
            by_id,
            history,
            m,
            timing,
        )
        gap = gaps.pop(source["parent"], None)
        require(gap is not None, "I08")
        cases.append(_link(gap, case, old, path, source, paper, a))
    changed = main["summary"]["choice_changed"]
    return dict(
        session=m["session"],
        revision=m["revision"],
        instrument=m["instrument"],
        currency=m["currency"],
        unit=m["unit"],
        fee_rate=m["fee_rate"],
        cases=cases,
        horizons=horizons,
        reached_changes=[c["decision"] for c in cases if c["reached"] and c["decision"] in changed],
    )


def prepare(root):
    root = root.resolve()

    def file(step):
        return prior._file(root, step)

    cycle = read(json.loads(file("27").read_bytes()), CYCLE)
    back = report(file("21"), prior.FEEDBACK)
    parents = back["source"]["parents"]
    review = report(file("17"), parents["review"])
    forecast = report(file("14"), parents["forecast"])
    comparison = report(file("13"), parents["comparison"])
    plan = verified_plan(root, comparison, parents["comparison"])
    require(
        cycle["feedback"] == prior.FEEDBACK
        and cycle["training_allowed"] is back["training_allowed"] is False
        and cycle["authority"] == "NONE"
        and cycle["productive_apply_authorized"] is False
        and forecast["registered_estimate"] == "base"
        and forecast["independent_test_allowed"] is False
        and forecast["plan"] == comparison["plan"]
        and forecast["seal"] == PLAN
        and forecast["rules"] == plan["rules"]
        and forecast["comparison"] == parents["comparison"],
        "PLAN",
    )
    for rel, expected in forecast["sources"].items():
        path = original.ROOT / rel
        require(
            path.resolve() == path
            and path.is_relative_to(original.ROOT)
            and sha256(path.read_bytes()).hexdigest() == expected,
            "CODE",
        )
    timing = plan["rules"]["timing"]
    gaps = _intake(root)
    with localcontext(Context(prec=28)):
        sessions = [
            _session(*group, gaps, timing)
            for group in zip(
                *(s["sessions"] for s in (comparison, forecast, review, back, cycle)), strict=True
            )
        ]
    require(not gaps, "UNUSED")
    return sealed(
        dict(
            schema="double_play_forecast_loop.v1",
            scope="ARCHIVE_DIAGNOSTIC",
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            independent_improvement=None,
            plan=PLAN,
            intake=SNAPSHOT,
            feedback=prior.FEEDBACK,
            cycle=CYCLE,
            parents=parents,
            timing=timing,
            sessions=sessions,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument(
        "--verify", type=Path, help="Verify a gzip report against fresh reconstruction"
    )
    args = parser.parse_args()
    saved = prepare(args.archive)
    if args.verify:
        with gzip.open(args.verify) as f:
            require(digest(json.load(f)) == digest(saved), "ARCHIVE")
    if args.full:
        result = saved
    else:
        body = saved["body"]
        result = dict(
            sha256=saved["sha256"],
            scope=body["scope"],
            primary=body["timing"]["primary_seconds"],
            sessions=[
                dict(
                    session=s["session"],
                    currency=s["currency"],
                    cases=len(s["cases"]),
                    reached_changes=s["reached_changes"],
                    horizons={
                        h: {
                            k: v
                            for k, v in x["summary"].items()
                            if k not in ("comparison", "nonoverlapping")
                        }
                        for h, x in s["horizons"].items()
                    },
                )
                for s in body["sessions"]
            ],
        )
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
