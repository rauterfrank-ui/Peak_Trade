"""I08 read-only archive reconstruction. No polling, study dispatch or new admission."""

import argparse
from collections import Counter
from decimal import Context, Decimal as D, localcontext
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.ops import paper_episode_learning_handoff_v1 as handoff
from scripts.ops import prepare_double_play_delivery_audit_v1 as delivery
from scripts.ops import prepare_double_play_feedback_v1 as step21
from scripts.ops import prepare_double_play_memory_report_v1 as memory
from scripts.ops import prepare_double_play_offline_cycle_v1 as step22
from scripts.ops import prepare_double_play_reality_gap_v1 as step18
from scripts.ops import scheduled_learning_economics_v1 as economic
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import double_play_learning_intake_v1 as intake
from src.experiments.double_play_learning_intake_v1 import digest, read, require, sealed

AUDIT = "d39d51816d53e4cf9f48169ba6095491dc4094dd06521f3551e14d8505c9f0bb"
DIAGNOSTICS = "4d9a3be5a0723d5ce1eff8e69927a8b62169e39dc9d1c9f462ae86d390c8ef68"
FEEDBACK = "3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580"
PREFLIGHT = "fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7"


def _file(root, step):
    (path,) = root.glob(f"Schritt-{step}-*.json*")
    require(path.is_file() and path.resolve() == path, "PATH")
    return path


def sources(root):
    # Rebuild step 12 and every research chain via its owner. No historical
    # receipt is treated as permission to run the research a second time.
    saved = step21.report(_file(root, "21"), FEEDBACK)
    source = saved["source"]
    args = SimpleNamespace(
        **{
            key: _file(root, step)
            for key, step in zip(
                "step06 step07 step08 step09 plan memory comparison forecast review gaps regime portfolio".split(),
                "06 07 08 09 11 12 13 14 17 18 19 20".split(),
                strict=True,
            )
        },
        trusted_regime=source["regime"],
        trusted_gaps=source["gaps"],
        trusted_portfolio=source["portfolio"],
        verify=None,
    )
    require(read(step21.prepare(args), FEEDBACK) == saved, "RETURN")
    preflight = read(json.loads(_file(root, "22").read_bytes()), PREFLIGHT)
    require(read(step22.preflight(saved, FEEDBACK), PREFLIGHT) == preflight, "PREFLIGHT")
    parents = source["parents"]
    history = read(json.loads(args.memory.read_bytes()), parents["review_source"]["memory"])
    gaps = step21.report(args.gaps, source["gaps"])
    nine = step21.previous.previous.load(args.step09, parents["archive"])
    review = step21.report(args.review, parents["review"])
    measure = step21.report(args.comparison, parents["comparison"])
    forecast = step21.report(args.forecast, parents["forecast"])
    for n, g, r, m, f in zip(
        nine["sessions"],
        gaps["sessions"],
        review["sessions"],
        measure["sessions"],
        forecast["sessions"],
        strict=True,
    ):
        symbol, points = step18.previous.registration.step10.archive._capture(n)
        require(
            symbol == g["instrument"]
            and g
            == step18.gap.historical(
                r, m, f, n, points, history, step18.quote_reader(n["session"]), g["timing"]
            ),
            "GAP",
        )
    return history, gaps, saved, preflight, nine


def ledger(folder, ref, admitted, episode):
    """No synthetic scheduled capability. Compare the sealed historical DDO handoff."""
    base = folder / "ledger" / "paper-episodes" / episode["episode"]
    raw = base / handoff.LEDGER_FILENAME_DEFAULT
    require(
        raw.resolve() == raw
        and raw.is_relative_to(folder)
        and sha256(raw.read_bytes()).hexdigest() == ref["ledger"],
        "LEDGER",
    )
    records = handoff.AppendOnlyDdoLedgerV0(raw)
    records.verify_integrity()
    rows = records.read_all()
    measurement = memory.read_v1(base / "measurement.json")
    result = memory.read_v1(base / "result.json")
    require(
        len(rows) == 5
        and result["authority"] == "NONE"
        and result["measurement"] == measurement
        and measurement["fill_bindings"] == episode["fills"]
        and measurement["outcome_digest"] == episode["source_digest"] == ref["source"]
        and measurement["episode_id"] == episode["episode"]
        and measurement["session_id"] == admitted["binding"]["session"]
        and measurement["simulated_net_pnl"] == episode["net"]
        and all(result[k] == admitted[k] for k in ("learning_evidence", "optimization_admission")),
        "HANDOFF",
    )
    decision, bundle, scope = handoff._evaluation(measurement)
    require(list(rows[:4]) == [decision, *bundle.values()], "DDO")
    fp = handoff.compute_evaluation_bundle_fingerprint_v1(
        outcome_content_hash=bundle["outcome"]["content_hash"],
        attribution_content_hash=bundle["attribution"]["content_hash"],
        counterfactual_content_hash=bundle["counterfactual"]["content_hash"],
    )
    e = admitted["learning_evidence"]
    st = rows[-1]
    require(
        st["record_id"]
        == handoff.derive_learning_state_record_id_v1(state_scope_id=scope, fingerprint=fp)
        == e["source_learning_state_record_ref"]
        == ref["state"]
        and scope == st["state_scope_id"] == e["state_scope_id"]
        and fp == st["evaluation_bundle_fingerprint"] == e["evaluation_bundle_fingerprint"]
        and st["state_version"] == 1
        and st["prior_state_record_ref"] is None
        and st["decision_event_ref"] == decision["record_id"] == ref["entry"]
        and all(st[key + "_record_ref"] == rec["record_id"] for key, rec in bundle.items())
        and st["last_actual_outcome_ref"]
        == bundle["outcome"]["actual_outcome_ref"]
        == e["actual_outcome_ref"]
        and e["outcome_evidence_provenance"] == bundle["outcome"]["outcome_evidence_provenance"]
        and e["economic_score_label"] == st["next_cycle_economic_score_label"]
        and e["decision_score_label"] == st["last_decision_score"],
        "STATE",
    )
    return dict(
        ledger=ref["ledger"],
        decision=ref["entry"],
        decision_score=e["decision_score_label"],
        economic_score=e["economic_score_label"],
        fingerprint=fp,
        records=[dict(id=row["record_id"], content=row["content_hash"]) for row in rows],
    )


def projection(n):
    slot = int(n["session"][-1])
    link = n["links"][0]
    _, _, admitted = memory._sources(n["session"], link)
    rid, revision, created = json.loads(admitted["binding"]["run"])[-3:]
    run = Run(rid, revision, created, 1)
    require(
        run.identity() == admitted["binding"]["run"]
        and n["revision"] == revision
        and run.session(slot) == n["session"],
        "RUN",
    )
    # The B owner also checks an existing publication if present.
    result = economic._projection(run, slot)
    require(
        result["content_digest"] == n["projection"]
        and result["packet"]["returned_at"] == n["returned"],
        "PROJECTION",
    )
    return result


def pairs(history, gaps, returns, preflight, nine):
    result = {}
    for n, g, s, check in zip(
        nine["sessions"], gaps["sessions"], returns["sessions"], preflight["sessions"], strict=True
    ):
        name = n["session"]
        require(
            name == g["session"] == s["session"] == check["session"]
            and n["currency"] == check["currency"]
            and len(n["books"]) == len(n["links"]) + 1,
            "SESSION",
        )
        source = projection(n)
        for link, episode, prior, after, gap, feedback, row in zip(
            n["links"],
            source["packet"]["source"]["episodes"],
            n["books"][:-1],
            n["books"][1:],
            g["cases"],
            s["cases"],
            check["rows"],
            strict=True,
        ):
            ref = link["research"]
            key = ref["parent"]
            require(key not in result and episode["currency"] == n["currency"], "REUSE")
            work, core, packet = memory._sources(name, link)
            regular = economic.b.STATE / "scheduled-learning-v1" / name / ref["case"]
            require(packet["binding"] == memory.read_v1(regular / "first-observed.json"), "FIRST")
            sample = economic._sample(core.parent)
            data = memory.read_v1(core / "observation.json")
            a = intake.regular(
                packet,
                data,
                sample,
                memory.read_v1(work / "chain.json"),
                memory.read_v1(work / "completed" / (key + ".json")),
            )
            a["ddo"] = ledger(regular, ref, packet, episode)
            b = intake.supplement(a, data, sample, source)
            payment = intake.cash(link, episode, prior, after, D(g["unit"]))
            back = intake.decision_return(key, link, history["cases"][key], gap, feedback, row)
            result[key] = {"regular": a, "economic": b, "cash": payment, "return": back}
    return result


def prepare(root):
    """The original delivery diagnostics and the matched Paper cases have different keys."""
    with localcontext(Context()):
        audit = delivery.audit(root)
        diagnostics = read(delivery.path_a([audit], AUDIT), DIAGNOSTICS)
        h, g, f, pr, n = sources(root)
        batch = intake.inventory(diagnostics, h, g, f, pr, pairs(h, g, f, pr, n))
        intake._verified(batch, batch["sha256"])
        return batch


def summary(batch):
    rows = batch["body"]["rows"]
    counts = Counter(r["kind"] for r in rows.values())
    grouped = {}
    reports = {}
    diagnoses = {}
    for row in rows.values():
        key = row["key"]
        v = row["value"]
        if row["kind"] == "DELIVERY_A":
            diagnoses[v["session"]] = v["reason"]
        if row["kind"] == "REGULAR_A":
            b = v["binding"]
            reports[key] = dict(
                session=b["session"],
                opening=b["decision"],
                closing=b["measurement"]["closing_decision"],
                observed_at=b["observed_at"],
                known_at=b["known_at"],
                completed=v["completed"],
                ledger=v["ddo"]["ledger"],
                state=v["state"],
                admission=v["optimization"]["status"],
                chain=v["chain"],
            )
        if row["kind"] == "ORIGINAL_B":
            cash = v["cash"]
            totals = grouped.setdefault(cash["currency"], [])
            totals.append(cash)
    for row in rows.values():
        v = row["value"]
        if row["kind"] == "ORIGINAL_B":
            reports[row["parent"]].update(
                study=v["projection"]["status"],
                fees=v["cash"]["fees"],
                net=v["cash"]["net"],
                currency=v["cash"]["currency"],
                difference=v["cash"]["difference"],
            )
        if row["kind"] == "GAP_REVIEW":
            reports[row["parent"]].update(
                origin=v["origin"],
                paper=v["paper"]["status"],
                delta=v["paper"]["delta"],
                spread=v["quote"]["dimension"],
                search=v["search"]["body"]["status"],
                reason=v["search"]["body"]["reason"],
                failures=v["search"]["body"]["failures"],
                next_check=v["assessment"]["body"]["next_check"],
            )

    # Integer alignment plus carry digits for the full number of addends.
    def total(values):
        numbers = list(map(D, values))
        with localcontext() as ctx:
            ctx.prec = (
                max(n.adjusted() for n in numbers)
                - min(n.as_tuple().exponent for n in numbers)
                + len(str(len(numbers)))
                + 1
            )
            return str(sum(numbers, D(0)))

    money = {
        currency: {
            field: total(r[field] for r in records)
            for field in (
                "price_gross",
                "accounting_realized",
                "difference",
                "fees",
                "embedded_slippage",
                "funding_signed",
                "net",
            )
        }
        for currency, records in grouped.items()
    }
    return sealed(
        dict(
            batch=batch["sha256"],
            version=intake.VERSION,
            counts=dict(counts),
            diagnostics=diagnoses,
            cases=reports,
            closed_episodes=money,
            sources=dict(delivery=AUDIT, feedback=FEEDBACK, preflight=PREFLIGHT),
            authority="NONE",
            jobs_started=0,
            training_allowed=False,
            status=intake.BLOCKED,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-batch")
    parser.add_argument("--resume", type=Path)
    parser.add_argument(
        "--snapshot", action="store_true", help="Include all confirmed records on stdout"
    )
    args = parser.parse_args()
    require((args.resume is None and not args.snapshot) or args.trusted_batch is not None, "TRUST")
    batch = prepare(args.archive)
    result = summary(batch)
    if args.trusted_batch is not None:
        require(args.trusted_batch == batch["sha256"], "TRUST")
        root = args.resume or intake.create()
        receipt = intake.consume(root, batch, trusted=args.trusted_batch)
        result = dict(report=result, receipt=receipt, journal=str(root))
        if args.snapshot:
            result["snapshot"] = intake.snapshot(root, receipt, trusted=receipt["sha256"])
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
