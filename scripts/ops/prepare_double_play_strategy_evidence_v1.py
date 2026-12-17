"""Read the pinned strategy evidence without invoking a historical evaluator."""

from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
import sys
from scripts.ops.prepare_double_play_pattern_evidence_v1 import packets, settlement, prior
from scripts.ops.prepare_double_play_selection_evidence_v1 import BUNDLES, SOURCE, pinned, stamp
from src.experiments.double_play_comparison_lock_v1 import read, require, sealed
from src.experiments import double_play_strategy_evidence_v1 as study
from src.ops.master_v2_replay_configuration_v1 import _strategy_registry

REPO = Path(__file__).resolve().parents[2]
RUN = "8372691855028772"
SESSION = f"scheduled-{RUN}-s"
HOURS = {
    "cross_sectional_path_efficiency_continuation": "bd59828261499f4890a920eae3e3edcffb83f55bbc87940357954536cb494917",
    "cross_sectional_intrabar_close_location_pressure_continuation": "697572178f7470e88c24824f886e879e031400acc28b707e38f42a7a24a4f837",
    "cross_sectional_short_horizon_return_reversal": "4992bfb493dc1af3a2d10d276c267583cbce7d4270b073e91654b0b22158586f",
    "momentum_v2_volatility_scaled_own_instrument_continuation": "b0b5d1ff5df464d32e4fdc9f3a146fc176786269445ba63b56738ba6433cd1f0",
}
PINS = {
    32: "5060213c9570c2aa8ab750782b1f1f2b07106f9582677ce179fdf8de737f1807",
    34: "a468834a25d9424b04975b9179d789fc5b37f55feae02259915419aa95b581cd",
    35: "d12187515e44777cc7b2aa4ac8605cbcb4f4cc3a1be9fa146a3c155aac264107",
    36: "555e164b059a5bd65b54beb907693bac05e816965ae130b94b51206ed4ddbcf0",
}
LEDGERS = {
    1: "d6a85a477ad3696b991832945de1bd34c655cb0c66d2f50b7264ce1f3dba3aeb",
    4: "39a00869363f6b80b6b9175bf9ea083996433e0c35712d9f790fedddc59478b7",
}


def historical(root):
    reports = {}
    for name, pin in HOURS.items():
        path = root / "docs/evidence" / f"evaluate_{name}_development_v1/summary.json"
        s = pinned(path, pin)
        g = s["gates"]
        require(
            s["evaluation_executed"]
            and not s["holdout_accessed"]
            and not g["all_pass"]
            and g["canonical_cost"]["observed"]["net_profit_factor"] == s["net_profit_factor"]
            and not g["cost_stress"]["passed"],
            "HISTORICAL",
        )
        status = None
        if name.startswith(("cross_sectional_short", "momentum_v2")):
            status = json.loads(
                (root / f"config/research/{name}_hypothesis_backlog_v1.json").read_bytes()
            )["status"]
            require(status == "LANE_CLOSED_NO_FURTHER_RESEARCH", "CLOSURE")
        reports[name] = dict(
            source=pin,
            base=s["base_sha"],
            dataset=s["dataset_digest"],
            trades=s["trade_count"],
            gates=g,
            gross=s["gross_profit_factor"],
            regular=s["net_profit_factor"],
            stress=g["cost_stress"]["observed"],
            baseline=s.get("baseline_net_profit_factor"),
            status=status,
        )
    return reports


def shadow(receiver, slot):
    session = SESSION + str(slot)
    root = receiver / session
    if slot == 1:
        root = root / "Zustand" / session
    path = root / "sources/shadow" / session / "evidence/bridge_cycle_ledger.jsonl"
    rows = []
    for i, line in enumerate(prior.pinned(path, LEDGERS[slot]).splitlines(), 1):
        t = json.loads(line)
        f = t["feature_regime"]
        require(
            t["session_id"] == session
            and t["cycle_index"] == i
            and "master_v2_double_play_integrated_offline_replay" in t["call_graph"],
            "CYCLE",
        )
        label = "insufficient_history"
        if f["warmup_complete"]:
            roc = abs(f["momentum_features"]["roc"])
            if roc >= 0.004 and f["trend_features"]["strength"] >= 0.08:
                label = "trending"
            elif f["market_structure_features"]["range_ratio"] >= 0.01 and roc < 0.002:
                label = "ranging"
            elif f["volatility_estimate"] >= 0.01:
                label = "volatile"
            else:
                label = "unclassified"
        require(t["regime_id"] == f["regime_id"] == label, "REGIME")
        fill = t["fill"]
        require(
            bool(fill) == bool(t["fill_id"])
            and (
                not fill
                or all(
                    fill[k] == t[k]
                    for k in (
                        "fill_id",
                        "session_id",
                        "decision_id",
                        "intent_id",
                        "cycle_id",
                        "instrument_id",
                        "portfolio_state_after_hash",
                    )
                )
            ),
            "FILL",
        )
        rows.append(
            dict(
                cycle=i,
                features=f,
                decision=t["decision_id"],
                outcome=t["decision_outcome"],
                fill=fill,
            )
        )
    return dict(
        session=session,
        source=LEDGERS[slot],
        rows=rows,
        counts=dict(Counter(r["features"]["regime_id"] for r in rows)),
    )


def opening(receiver, first):
    p = pinned(
        receiver / (SESSION + "2") / "opening-plan.json",
        "9e46a0c672a2bc2257956c2991d8c2dbeef46d29889b25a7ae1e1908beea279a",
    )
    components = p["decision_cursor"]["entry_assessment_frame"]["components"]
    for k in ("bear_assessment", "bear_survival", "bear_suitability"):
        c = components[k]
        require(sha256(c["canonical"].encode()).hexdigest() == c["semantic_digest"], "COMPONENT")
    choice = json.loads(components["bear_suitability"]["canonical"])
    (entry,) = _strategy_registry().entries
    require(
        choice["directional_assessment_digest"] == components["bear_assessment"]["semantic_digest"]
        and choice["survival_result_digest"] == components["bear_survival"]["semantic_digest"]
        and choice["eligible_strategy_ids"]
        == [choice["selected_strategy_id"]]
        == [entry.strategy_id]
        and entry.priority_rank == 10
        and entry.confidence_score == 0.75
        and not entry.disabled
        and choice["regime_id"] in entry.supported_regime_ids
        and choice["side"] == "short"
        and choice["status"] == "pass"
        and p["decision_outcome"] == "enter_short"
        and p["decision_id"] == p["intent"]["decision_id"] == first["decision"]
        and p["intent"]["side"] == "SHORT"
        and p["fill"]["fill_id"] == first["fill_id"]
        and p["fill"]["side"] == "SELL"
        and D(p["intent"]["quantity"]) == D(p["fill"]["quantity"]) == -first["target"],
        "CONSUMER",
    )
    return dict(
        choice=choice,
        priority=entry.priority_rank,
        score=entry.confidence_score,
        sides=[s.value for s in entry.supported_sides],
        decision=p["decision_id"],
        fill=p["fill"],
    )


def up(selection, archive):
    root = prior.ROOT / "inputs" / RUN
    gen = pinned(root / "generation.json", prior.ranking.PINS[RUN])
    rows = pinned(root / gen["folder"] / "economic-md-bundles.json.gz", BUNDLES[0])["UP-USDT-SWAP"][
        "marks"
    ]
    pts = sorted((int(r["ts_ms"]), float(r["mark_px"])) for r in rows if r["confirm"] == "1")
    known = max(stamp(r["receive_or_capture_timestamp"]) for r in rows)
    source = pinned(archive.parent / "Schritt-03-Einzelbelege-2026-12-16.json", SOURCE)
    clock = source["capture"]["clocks"]["LANE_2"]
    at = stamp(clock[0])
    choice = selection["chain"]["2"]["n5"]
    require(
        len(pts) == 99
        and stamp(clock[1]) <= at <= stamp(clock[2])
        and clock[4] == choice["selection_digest"] == gen["selections"]["LANE_2"]
        and clock[5] == choice["venue_native_id"] == "UP-USDT-SWAP",
        "UP",
    )
    return {str(n): study.observe(pts[-n:], known, at) for n in (61, 99)}


def bookings(s, labels, depth):
    events, terms, bars, times, _ = packets(s)
    records = []
    require(s["session"] == labels["session"] and times == labels["minutes"], "SESSION")
    for j, (e, r) in enumerate(zip(events, labels["windows"]["5"]["rows"], strict=True)):
        info = e["execution"]["body"]
        end = e["i"] + 1
        start = end - info["count"]
        require(start >= 0 and e["decision"] == r["decision"] and e["n"] == j, "JOIN")
        points = [(times[i], float(bars[i][3])) for i in range(start, end)]
        observation = study.observe(points, info["source"]["received"]["trade-candles"], e["time"])
        require(observation["ehlers"] == info["modes"]["6"]["native_long"], "EHLERS")
        if j and depth:
            book = depth[e["decision"]]
            require(
                e["trigger"]["body"]["source"]["hashes"]["trade-candles"] == book["trade_hash"]
                and stamp(book["known"]) <= e["time"],
                "TRIGGER",
            )
            observation.update(
                book_signal=book["signal"],
                book_start=book["start_ms"],
                book_delay_seconds=e["time"] - stamp(book["known"]),
            )
        cash = settlement(e, events[j + 1], terms, s["funding"]) if j + 1 < len(events) else None
        require(cash == r["cash"], "SETTLEMENT")
        records.append(
            dict(
                decision=e["decision"],
                fill=e["fill_id"],
                source=info["source"],
                side=1 if e["target"] > 0 else -1,
                observation=observation,
                cash=cash,
            )
        )
    return dict(
        session=s["session"],
        contract=s["contract"],
        records=records,
        comparison=study.compare(records),
        delays=s["shape"]["periods"]["6"],
        ehlers=s["comparison"]["variants"]["execution"]["6"],
    )


def prepare(archive):
    sources = {}
    for step, pin in PINS.items():
        (path,) = archive.glob(f"Schritt-{step}-Einzelbelege-*.json.gz")
        packet = pinned(path, pin)
        sources[step] = read(packet, packet["sha256"])
    receiver = prior.ROOT / "receiver"
    history = historical(REPO)
    opening_proof = opening(receiver, sources[34]["sessions"][0]["events"][0])
    data = pinned(
        receiver / (SESSION + "5") / "closeout.json",
        "4091421eef9d63b04e63dd9c02fcf9ab10be494843eec3a9d5c52aa52060a435",
    )
    require(
        data["last_booking"] is None and data["status"] == "WINDOW_ENDED_BEFORE_FIRST_FILL",
        "PAPER5",
    )
    liquidity = {s["session"]: study.liquidity(s["rows"]) for s in sources[32]["sessions"]}
    sessions = [
        bookings(s, l, {v["decision"]: v for v in liquidity.get(s["session"], [])})
        for s, l in zip(sources[34]["sessions"], sources[35]["sessions"], strict=True)
    ]
    evidence = sealed(
        dict(
            history=history,
            marks=up(sources[36], archive),
            opening=opening_proof,
            paper5=data,
            shadow=[shadow(receiver, k) for k in LEDGERS],
            sessions=sessions,
            liquidity=liquidity,
        )
    )
    return sealed(
        dict(
            schema="double_play_strategy_evidence.v1",
            authority="NONE",
            productive_apply_authorized=False,
            sources={str(k): v for k, v in PINS.items()},
            evidence=evidence,
            review=study.review(evidence, evidence["sha256"]),
        )
    )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(Path(sys.argv[1])), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )
