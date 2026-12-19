"""I10. Re-evaluate the pinned diagnostic with current readers. No dispatch or application."""

import argparse
import gzip
import json
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from time import time_ns
from types import SimpleNamespace

from scripts.ops import prepare_double_play_challenger_v1 as challenger
from scripts.ops import prepare_double_play_forecast_loop_v1 as forecast_loop
from scripts.ops import prepare_double_play_regime_v1 as regime
from scripts.ops import prepare_double_play_robustness_v1 as robust
from scripts.ops import prepare_double_play_shadow_signal_v1 as shadow
from src.experiments import double_play_challenger_v1 as judge
from src.experiments import double_play_robustness_review_v1 as audit
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed
from src.research import (
    cross_sectional_path_efficiency_continuation_v1_strategy_implementation_binding_v1 as kaufman,
)
from src.research import (
    ehlers_cycle_filter_v1_terminal_inconclusive_insufficient_sample_and_distinct_futures_research_scope_definition_v0 as ehlers,
)

REVISION = "d67355a6ed21d0d16a7e4d25c55bdc5a9a5c1a36"
ROOT = Path(__file__).resolve().parents[2]
I10_PACKET = "3f696968d7a8dab4616c5042fcda053367b3c9fb8a73b3172cd0117ecc6c2a5e"


def require(ok, reason):
    if not ok:
        raise ValueError("I10_" + reason)


def paths(root):
    def one(pattern):
        (p,) = root.glob("Schritt-" + pattern)
        if p.resolve() != p or not p.is_file():
            raise ValueError("I10_PATH")
        return p

    return SimpleNamespace(
        step06=one("06-*.json"),
        step07=one("07-*.json.gz"),
        step08=one("08-*.json.gz"),
        step09=one("09-*.json.gz"),
        plan=one("11-*.json"),
        memory=one("12-*.json"),
        comparison=one("13-*.json.gz"),
        forecast=one("14-*.json.gz"),
        rules=one("15-*.json"),
        paths=one("15-*.json.gz"),
        protocol=one("16-*.json"),
        verify=one("16-*.json.gz"),
        shadow=one("25-*.json"),
        review=one("17-*.json.gz"),
        gaps=one("18-*.json.gz"),
        regimes=one("19-*.json.gz"),
        issue=False,
        trusted_seal="9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8",
        trusted_comparison="ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024",
        trusted_forecast="f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616",
        trusted_rules="f06dabb72c91787840cf1a7d20b2557e1bb29a523c72ec64b4c2a5cbb9365fad",
        trusted_paths="c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34",
        trusted_protocol="28f0cc32c71d116bb7d71b5e2ea6586ebb52a08339d249160feebdb5b28c2e8e",
        trusted_robustness="ad8123c5d72cf75dbb7e26172a1350bcb00eeaae8df08769f529646c12bcdc71",
        trusted_review="a7bfee13d75cc4d44f1bd0f59df92184704f190a0af7bec24ee44d712f59c34d",
        trusted_gaps="bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f",
        trusted_regime="a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca",
    )


def protocol(a, proof):
    stored = json.loads(a.protocol.read_bytes())
    spec = read(stored, a.trusted_protocol)["spec"]
    live = robust.specification(a)
    require(
        spec == proof["spec"]
        and proof["protocol"] == a.trusted_protocol
        and 0 < stored["body"]["issued_ns"] < proof["created_ns"] < time_ns()
        and dict(live, sources=spec["sources"]) == spec
        and set(live["sources"]) == set(spec["sources"]),
        "RULES",
    )
    changes = {}
    for path, anchor in spec["sources"].items():
        raw = subprocess.check_output(["git", "show", REVISION + ":" + path], cwd=ROOT)
        require(sha256(raw).hexdigest() == anchor, "SOURCE")
        current = live["sources"][path]
        if current != anchor:
            changes[path] = dict(historical=anchor, current=current)
    return changes


def rebuild(a):
    proof = robust.pinned(a.verify, a.trusted_robustness)
    drift = protocol(a, proof)
    review = robust.pinned(a.review, a.trusted_review)
    require(
        robust.memory.source_digest("f9e26fde46c865ac880219eb991206894b830591")
        == review["source"]["tree"]
        and sha256(Path(challenger.__file__).read_bytes()).hexdigest()
        == review["source"]["reader"],
        "TREE",
    )
    prior = robust.prior
    with gzip.open(a.comparison) as f:
        comparison = json.load(f)
    # Authenticate the original before constructing a temporary source view.
    # The Step 16 protocol independently checks the old Git blob and today's file.
    m = read(comparison, a.trusted_comparison)
    path = forecast_loop.MEMORY
    if path in drift:
        require(drift[path]["historical"] == m["sources"][path], "MEMORY_SOURCE")
        view = dict(m, sources={**m["sources"], path: drift[path]["current"]})
        replay, _ = forecast_loop.paper_replay(view)
        comparison = sealed(replay)
    plan, _ = prior.prior.verify_inputs(
        json.loads(a.plan.read_bytes()), comparison, a.trusted_seal, comparison["sha256"], time_ns()
    )
    pred = robust.pinned(a.forecast, a.trusted_forecast)
    paths15 = robust.pinned(a.paths, a.trusted_paths)
    spec = forecast_loop.historical_paths_spec(prior.specification(a, plan, m))
    prior.check_rules(json.loads(a.rules.read_bytes()), spec, a.trusted_rules, time_ns())
    memory = read(json.loads(a.memory.read_bytes()), m["report"])
    require(
        paths15["rules"] == a.trusted_rules
        and paths15["spec"] == spec
        and pred["comparison"] == a.trusted_comparison
        and pred["rules"] == plan["rules"]
        and pred["plan"] == memory["plan_id"] == review["source"]["plan"] == m["plan"]
        and review["source"]["memory"] == m["report"]
        and review["source"]["robustness"] == a.trusted_robustness
        and proof["created_ns"] < review["created_ns"] < time_ns(),
        "LINEAGE",
    )
    nine = prior._read(a.step09, m["archive"], "schritt09.paper.1")
    seven = prior._read(a.step07, nine["sources"][0], "peaktrade.step07.v1")
    eight = prior._read(a.step08, nine["sources"][2], "schritt08.paper.1")
    assignment = challenger.registration.step10.prepare(a.step07, a.step08, a.step09, m["archive"])
    require(assignment["sha256"] == m["assignment"] == memory["assignment"], "ASSIGNMENT")
    trace = judge.plans.reopening.read_assignment(
        assignment, verified_sessions=assignment["body"]["sessions"], archive_sha256=m["archive"]
    )
    context = regime.report(a.regimes, a.trusted_regime)
    replay = regime.prepare(SimpleNamespace(**dict(vars(a), verify=None)))
    regime.verify_replay(context, replay["body"], a.trusted_regime)
    sessions = []
    for group in zip(
        *(s["sessions"] for s in (seven, eight, nine, m, pred)),
        plan["pairs"],
        spec["sessions"],
        paths15["sessions"],
        proof["sessions"],
        review["sessions"],
        review["learning"],
        context["sessions"],
        strict=True,
    ):
        _, _, archive, measure, forecast, pair, binding, account, saved, r, feedback, regimes = (
            group
        )
        ctx = prior.context(*group[:7], a.trusted_rules)
        require(digest(prior.paths.compare(ctx)) == digest(account), "PATH")
        points = {p.decision: p for p in ctx["points"]}
        grid = {}
        for h in robust.audit.study.signal.dp.HORIZONS:
            signals = prior.signals(forecast, h, points)
            require(list(signals) == list(ctx["signals"]), "SIGNAL")
            if h == spec["primary"]:
                require(signals == ctx["signals"], "CENTER")
                grid[h] = account["paths"]["candidate"]
            else:
                branch = dict(
                    ctx,
                    signals=signals,
                    identity=digest(
                        dict(protocol=a.trusted_protocol, source=ctx["identity"], seconds=h)
                    ),
                )
                grid[h] = prior.paths.run(branch, "candidate")
        fresh = robust.audit.assess(
            ctx,
            account,
            pair,
            binding,
            forecast,
            measure,
            robust.opening_book(ctx),
            robust.archive(archive),
            a.trusted_protocol,
            robust.audit._utc(proof["created_ns"]),
            grid,
            spec["primary"],
        )
        require(digest(fresh) == digest(saved), "ROBUSTNESS")
        claim = judge.claim_for(
            pair,
            measure["registration"],
            trace,
            measure,
            forecast,
            account,
            fresh,
            review["source"],
            spec["primary"],
        )
        result = judge.judge(
            pair,
            claim,
            trace,
            r["gvef"],
            binding,
            measure,
            forecast,
            account,
            fresh,
            memory["cases"],
        )
        require(
            digest(result) == digest(r)
            and digest(judge.learning_input(result, digest(r))) == digest(feedback),
            "GVEF",
        )
        session = audit.session(fresh, result, regimes, account)
        with tempfile.TemporaryDirectory() as temp:
            initial = Path(temp) / "prior.json"
            stopped = Path(temp) / "stop.json"
            initial.write_text(json.dumps(dict(state="ACTIVE")))
            stopped.write_text(json.dumps(dict(state="KILLED")))
            session["isolated"] = [
                audit.probe(ctx, mode, stopped, initial) for mode in ("PAPER", "SHADOW")
            ]
        sessions.append(session)
    require(
        robust.specification(a)["sources"]
        == {
            k: drift[k]["current"] if k in drift else v for k, v in proof["spec"]["sources"].items()
        },
        "DRIFT",
    )
    return drift, sessions


PREFLIGHT = {
    "scheduled-8372691855028772-s1": "27f0116e55e0a28c177b3ddd4d85a9235809a1607fd8008501db1675ee0ed2e0",
    "scheduled-8372691855028772-s4": "fa723507b529937b4da0af9ef713b7ac7e62ee26a6b5b4c7b9ea92e7d8c6078e",
}
SHADOW = "014fc01266b59178f4ad22d028fe7364ccaf6c0189c03ab761d28dd4c2246474"


def shadow_history(a):
    # Stay inside the original six sessions. Do not inspect later trial outcomes.
    stored = read(json.loads(a.shadow.read_bytes()), SHADOW)
    receiver = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    rows = []
    for case in stored["sessions"]:
        key = case["session"]
        row = shadow.inspect(receiver / key, stored["historical_instruments"])
        require(row == case and row["trainable"] is False and row["measurement"] is None, "SHADOW")
        start = None
        if key in PREFLIGHT:
            raw = shadow.raw(receiver / (key + "-preflight.json"))
            start = json.loads(raw)
            require(
                sha256(raw).hexdigest() == PREFLIGHT[key]
                and start["session"] == key
                and start["authority"] == "NONE"
                and start["stable"] is True
                and start["span_ns"] >= 0,
                "PREFLIGHT",
            )
        rows.append(dict(**row, preflight=start))
    return rows


def sibling():
    # Earlier definitions are preserved. The closed sibling validates under its own lifecycle.
    old = "f903e46b606130efb661afeea4a5dbb87bb96df4"
    report = kaufman.load_and_validate_repo_binding(ROOT)
    checks = {}
    for kind, expected in (
        ("research_program", "9520e0cf1d4d4b4aee92905f18534baee4f3fd82cf11980d64f4718f6122dcac"),
        ("hypothesis_backlog", "04059ed4714849129935a5aba6c8ba943f52d8aadfea89474b0d9799937892a7"),
    ):
        path = "config/research/cross_sectional_short_horizon_return_reversal_" + kind + "_v1.json"
        raw = subprocess.check_output(["git", "show", old + ":" + path], cwd=ROOT)
        prior = json.loads(raw)
        current = (ROOT / path).read_bytes()
        closed = json.loads(current)
        require(
            sha256(raw).hexdigest() == expected
            and prior["program_id"] == closed["program_id"]
            and prior["development_run_count"] == 0
            and closed["development_run_count"] == 1,
            "CSRHR",
        )
        checks[kind] = dict(
            before=prior["status"],
            after=closed["status"],
            prior=expected,
            current=sha256(current).hexdigest(),
        )
    return dict(binding=report, source=old, sibling=checks)


def original_ehlers():
    e = ehlers
    record = json.loads((ROOT / e.CONFIG_REL_PATH).read_bytes())
    require(
        e.compute_registration_digest(record) == record["registration_digest"]
        and record["canonical_manifest_digest"] == e.CANONICAL_MANIFEST_DIGEST
        and record["source_classification_manifest_digest"] == e.CLASSIFICATION_MANIFEST_DIGEST
        and record["trade_count"]
        == e.TRADE_COUNT
        < e.POLICY_MINIMUM_TRADE_COUNT
        == record["policy_minimum_trade_count"]
        and record["baseline_verdict"] == e.BASELINE_VERDICT
        and record["net_return"] == e.NET_RETURN
        and record["binding_digest"] == e.BINDING_DIGEST
        and record["implementation_digest"] == e.IMPLEMENTATION_DIGEST
        and e.is_exact_binding_retry_blocked(
            research_scope=e.RESEARCH_SCOPE,
            binding_digest=e.BINDING_DIGEST,
            implementation_digest=e.IMPLEMENTATION_DIGEST,
        ),
        "REGISTRATION",
    )
    canonical = e.CANONICAL_EVALUATION_DIR
    folders = [
        canonical,
        e.SOURCE_CLASSIFICATION_EVIDENCE_DIR,
        e.PRE_REPAIR_CLASSIFICATION_EVIDENCE_DIR,
        e.PR5086_CLOSEOUT_DIR,
        e.DISCOVERY_EVIDENCE_DIR,
    ]
    required = [canonical / name for name in e.REQUIRED_CANONICAL_EVIDENCE_FILES] + [
        p / "MANIFEST.sha256" for p in folders
    ]
    missing = [str(p.relative_to(e.DURABLE_ARCHIVE_ROOT)) for p in required if not p.is_file()]
    result = dict(
        registration=record["registration_digest"],
        reported_count=e.TRADE_COUNT,
        minimum=e.POLICY_MINIMUM_TRADE_COUNT,
        reported_return=e.NET_RETURN,
        missing=missing,
        retry=False,
        accounting_verified=False,
    )
    if missing:
        return dict(result, status="MISSING_ORIGINAL")
    require(
        all(p.resolve() == p for p in required)
        and e.manifest_file_digest(canonical) == e.CANONICAL_MANIFEST_DIGEST
        and e.manifest_file_digest(e.SOURCE_CLASSIFICATION_EVIDENCE_DIR)
        == e.CLASSIFICATION_MANIFEST_DIGEST,
        "MANIFEST",
    )
    checked = e.validate_registration_preconditions()
    require(
        checked.accounting_reconciliation_pass
        and checked.manifest_digest == e.CANONICAL_MANIFEST_DIGEST,
        "ACCOUNTING",
    )
    return dict(result, status="INCONCLUSIVE", accounting_verified=True)


def prepare(root):
    a = paths(root.resolve())
    history = shadow_history(a)
    k = sibling()
    e = original_ehlers()
    drift, sessions = rebuild(a)
    receipts = audit.learning_receipts(sessions, history)
    return sealed(
        dict(
            schema="double_play_robustness_review.v1",
            scope="ARCHIVE_DIAGNOSTIC",
            authority="NONE",
            productive_apply_authorized=False,
            training_allowed=False,
            independent_improvement=None,
            historical_revision=REVISION,
            source_changes=drift,
            protocol=a.trusted_protocol,
            robustness=a.trusted_robustness,
            review=a.trusted_review,
            regime=a.trusted_regime,
            shadow=SHADOW,
            policy=robust.audit.sl04.canonical_robustness_policy_v1(),
            sessions=sessions,
            shadow_history=history,
            kaufman=k,
            ehlers=e,
            learning_a=receipts,
        )
    )


def verify_saved(saved, replay, args):
    """The original I10 records drift against Step 16 as of I10, not today."""
    anchor = saved["sha256"]
    require(set(saved) == {"body", "sha256"}, "PACKET")
    audit.read_learning(saved, anchor)
    expected = saved
    if anchor == I10_PACKET:
        # Derive the entire drift map independently from the sealed source list.
        updates = protocol(args, robust.pinned(args.verify, args.trusted_robustness))
        expected = sealed(dict(saved["body"], source_changes=updates))
    require(digest(expected) == digest(replay), "ARCHIVE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    packet = prepare(args.archive)
    if args.verify:
        with gzip.open(args.verify) as f:
            saved = json.load(f)
            verify_saved(saved, packet, paths(args.archive.resolve()))
        print(
            json.dumps(
                dict(
                    status="REPRODUCED",
                    sha256=saved["sha256"],
                    replay_sha256=packet["sha256"],
                    ehlers=packet["body"]["ehlers"]["status"],
                )
            )
        )
    else:
        print(json.dumps(packet, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
