"""I25. Read-only replay of archived ledgers and native holdout pairs."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from scripts.ops import prepare_double_play_synchronized_portfolio_v1 as history
from scripts.ops import verify_regime_evaluation_i24_v1 as regime
from src.experiments import scheduled_research_evaluation_v1 as scheduled
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_portfolio_v1 import digest, sealed

ORIGINAL = "6a64fdf8454e420600d1d95bc3c06a7815e98ea1b5550d6cf0cf78131e11b4b4"


def require(condition, reason):
    if not condition:
        raise ValueError("I25_" + reason)


def source(module):
    return sha256(Path(module.__file__).read_bytes()).hexdigest()


def capital_replay(root):
    args = regime.review.paths(root)
    args.verify = None
    pins = history.PINS
    require(args.trusted_regime == pins["19"] and args.trusted_gaps == pins["18"], "PARENT")
    old = regime.paper.report(args.regimes, pins["19"])
    current = regime.paper.prepare(args)
    regime.paper.verify_replay(old, current["body"], pins["19"])
    links = old["source"]
    six = regime.paper.load(args.step06, links["opening"], plain=True)
    seven = regime.paper.load(args.step07, links["steps"][0])
    eight = regime.paper.load(args.step08, links["steps"][2])
    comparison = regime.paper.report(args.comparison, links["comparison"])
    accounts = []
    profiles = {}
    capital = history.capital
    for session, original, turns, measure in zip(
        current["body"]["sessions"],
        seven["sessions"],
        eight["sessions"],
        comparison["sessions"],
        strict=True,
    ):
        (opening,) = [v for v in six["cases"] if v["root"] == original["root"]]
        inputs = capital.sources(original)
        profiles[original["session"]] = inputs[0]
        accounts.append(
            capital.study.account(session, opening, *inputs, turns, measure, eight["policy"])
        )
    body = dict(
        schema="double_play_portfolio.v1",
        source=dict(regime=pins["19"], analysis=source(capital.study), reader=source(capital)),
        liquidity_policy=eight["policy"],
        accounts=accounts,
        portfolio=capital.study.boundaries(accounts),
        authority="NONE",
        productive_apply_authorized=False,
        training_allowed=False,
    )
    (path,) = root.glob("Schritt-20-*.json*")
    require(
        path.resolve() == path and digest(regime.paper.report(path, pins["20"])) == digest(body),
        "CAPITAL",
    )
    return current, body, profiles


def ledgers(root):
    effects = history.effects
    pins = history.PINS
    (prior,) = root.glob("I12-Vorpruefung-*.json")
    inventory = effects.unpack(history._read(prior))
    require(
        digest(inventory) == pins["I12"]
        and inventory["scope"] == "HISTORICAL_INVENTORY_ONLY"
        and inventory["registered_pairs"] == inventory["started"] == 0,
        "SCOPE",
    )
    (path,) = root.glob("I13-*.json.gz")
    old = effects.unpack(history._read(path))
    require(
        digest(old) == ORIGINAL and old["reader"] == source(history) and old["inputs"] == pins,
        "ORIGINAL",
    )
    current, capital, profiles = capital_replay(root)
    (path,) = root.glob("Schritt-38-*.json*")
    archive = effects.unpack(history._read(path))
    known = archive["feedback"]["readbacks"][0]["event"]["known"]
    require(digest(archive) == pins["38"] == effects.prepare(root, known)["sha256"], "FEEDBACK")
    evidence = effects.unpack(archive["evidence"])
    sessions = {s["session"]: s for s in evidence["sessions"]}
    details = {}
    for account, session in zip(capital["accounts"], current["body"]["sessions"], strict=True):
        name = account["session"]
        details[name] = history._paper(account, session["rows"], sessions[name], profiles[name])
    for name in effects.SHADOW:
        details[name] = history._shadow(sessions[name])
    pairs = history.study.effect.overlaps(list(sessions.values()))
    require(
        digest(pairs) == digest(evidence["overlaps"])
        and evidence["registered_pairs"] == 0
        and capital["portfolio"] == evidence["portfolio"]
        and evidence["portfolio"]["combined"] is None
        and all(p["equal_read_times"] == 0 for p in pairs),
        "PAIR",
    )
    replay = dict(
        schema=history.study.VERSION,
        inputs=pins,
        reader=source(history),
        analysis=source(history.study),
        scope="HISTORICAL_ONLY",
        sessions={
            name: {k: v for k, v in s.items() if k != "samples"} for name, s in sessions.items()
        },
        details=details,
        liquidity_policy=capital["liquidity_policy"],
        pairs=pairs,
        portfolio=evidence["portfolio"],
        feedback=archive["feedback"],
        inventory_only=sorted(
            {s["run"] for s in inventory["inventory"]} - {s["run"] for s in sessions.values()}
        ),
        status="WAITING_FOR_SHARED_LEDGER",
        canonical_record=None,
        **history.study.LIMITS,
    )
    # Only the I13 analysis file has moved. The archive digest pins its historical hash.
    require(digest(dict(replay, analysis=old["analysis"])) == ORIGINAL, "LEDGERS")
    counts = Counter()
    for name, book in details.items():
        surface = sessions[name]["surface"]
        counts[surface + "_points"] += len(book["points"])
        counts[surface + "_fills"] += len(book["bookings"])
    return dict(
        archive=ORIGINAL,
        replay=digest(replay),
        regime=current["sha256"],
        parents=pins,
        sessions=len(sessions),
        counts=counts,
        portfolio=replay["portfolio"],
        pairs=len(pairs),
        windows=sum(Decimal(p["window_seconds"] or 0) > 0 for p in pairs),
        samples=sum(Decimal(p["observed_span_seconds"] or 0) > 0 for p in pairs),
        equal_marks=sum(p["equal_marks"] for p in pairs),
        equal_read_times=sum(p["equal_read_times"] for p in pairs),
    )


def overlap(left, right):
    """Positive-duration intersections of recorded closed trades. Touching is excluded."""
    utc = scheduled.core._utc
    return any(
        max(utc(a["entry_time"]), utc(b["entry_time"]))
        < min(utc(a["exit_time"]), utc(b["exit_time"]))
        for a in left
        for b in right
    )


def holdout(key, case):
    base = Path.home() / ".local/state/peak_trade"
    session = case["session"]
    folder = {
        "regular": "scheduled-learning-v1",
        "historical-recovery": "scheduled-paper5-recovery-v1/" + session.split("-")[1],
    }[case["origin"]]
    work = base / folder / session / case["case"] / "research"
    require(work.resolve() == work and work.is_relative_to(base), "PATH")
    chain = read_v1(work / "chain.json")
    done = read_v1(work / "completed" / (key + ".json"))
    rows = chain["measurements"]
    require(
        digest_v1(chain) == case["chain"]
        and chain["learning_digest"] == key == done["learning_digest"]
        and digest_v1(rows) == digest_v1(case["measurements"])
        and done["artifacts"] == [r["artifact_id"] for r in rows],
        "CHAIN",
    )
    archive = NativeResearchExecutionArchiveV1(
        work / "offline-ddo-research" / key / "native-archive"
    )
    packets = []
    for row in rows:
        executed, measured = archive._read_packet(row["artifact_id"])
        loop = executed.next_meta_input.research_loop_record
        require(
            row["experiment_id"] == measured["experiment_id"]
            and row["parameters"] == measured["parameters"]
            and loop["overall_status"] == row["research_loop_status"]
            and loop["experiment_record"]["experiment_identity"]["parent_lineage"][
                "parent_lineage_ref"
            ]
            == "ddo-learning-evidence:sha256:" + key,
            "PACKET",
        )
        packets.append((executed, measured))
    # Repeated windows and identical returns cannot supply independent evidence.
    curves = {}
    intervals = {}
    changes = {}
    variants = []
    for _, measured in packets:
        (run,) = [r for r in measured["runs"] if r["split"] == "holdout"]
        curve = scheduled._returns(run)
        eid = measured["experiment_id"]
        intervals[eid] = run["closed_trade_intervals"]
        changes[eid] = set(curve.index[curve != 0])
        curves[eid] = digest_v1(
            [measured["instrument_id"], curve.index.asi8.tolist(), curve.tolist()]
        )
        variants.append(
            dict(
                instrument=measured["instrument_id"],
                start=run["period_start"],
                end=run["period_end"],
                parameters=measured["parameters"],
                funding=measured["funding_effect_in_equity"],
                observations=len(curve),
                changes=len(changes[eid]),
                curve=curves[eid],
            )
        )
    stamp = done["completed_utc"]
    _, pairs, comparable = scheduled._panel_pairs(packets, stamp)
    require(
        comparable
        and len({r["experiment_id"] for r in rows}) == len(rows) == 3
        and chain["economic_acceptance_inferred"] is False
        and chain["productive_apply_authorized"] is False,
        "MEMBERS",
    )
    if "research_panel" in chain:
        panel = chain["research_panel"]
        review = scheduled.portfolio_review(packets, panel, stamp)
        require(
            digest_v1(pairs) == digest_v1(panel["holdout_pairs"])
            and review == chain["portfolio_review"]
            and review["status"] == panel["portfolio_status"]
            and panel["economic_acceptance"] is False
            and panel["action"] == "HOLD",
            "PANEL",
        )
    else:
        require(
            "portfolio_review" not in chain
            and "core_observation" not in chain
            and case["origin"] == "regular",
            "LEGACY",
        )
        review = dict(status="SUPPLEMENTAL_PAIRS_ONLY", authority="NONE")
    return dict(
        chain=case["chain"],
        origin=case["origin"],
        trials=len(rows),
        review=review,
        pairs=pairs,
        curves=curves,
        window=dict(
            variants=variants,
            contrasts=[
                dict(
                    correlation=p["correlation"],
                    common_changes=len(changes[p["left"]] & changes[p["right"]]),
                    overlapping_trades=overlap(intervals[p["left"]], intervals[p["right"]]),
                )
                for p in pairs
            ],
        ),
    )


def audit(root):
    books = ledgers(root)
    cases = regime.meta.load(root, "12")["cases"]
    panels = {key: holdout(key, c) for key, c in cases.items()}
    require(len(panels) == 57, "COVERAGE")
    pairs = [p for panel in panels.values() for p in panel["pairs"]]
    groups = {}
    for panel in panels.values():
        window = panel["window"]
        group = groups.setdefault(digest(window), dict(**window, uses=0))
        group["uses"] += 1
    return sealed(
        dict(
            ledgers=books,
            memory=regime.meta.PINS["12"],
            panels=digest(panels),
            windows=groups,
            origins=Counter(p["origin"] for p in panels.values()),
            trials=sum(p["trials"] for p in panels.values()),
            reviews=Counter(p["review"]["status"] for p in panels.values()),
            comparable=len(pairs),
            undefined=sum(p["correlation"] is None for p in pairs),
            perfect=sum(p["correlation"] in (-1, 1) for p in pairs),
            distinct_curves=len(
                {curve for panel in panels.values() for curve in panel["curves"].values()}
            ),
            identical=sum(
                panel["curves"][p["left"]] == panel["curves"][p["right"]]
                for panel in panels.values()
                for p in panel["pairs"]
            ),
            identical_perfect=sum(
                panel["curves"][p["left"]] == panel["curves"][p["right"]]
                and p["correlation"] in (-1, 1)
                for panel in panels.values()
                for p in panel["pairs"]
            ),
            readers=dict(
                sl09=source(history.study.learning),
                scheduled=source(scheduled),
                synchronized=source(history.study),
            ),
            **history.study.LIMITS,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(audit(parser.parse_args().archive), sort_keys=True, allow_nan=False))
