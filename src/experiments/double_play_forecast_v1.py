"""Step 14. Chronological Paper forecasts and observed use by the Step 10 simulator."""

from collections import Counter
from decimal import Decimal as D
from itertools import groupby

from src.experiments import double_play_reopening_v1 as reopening
from src.experiments import slot_signal_horizon_v1 as signal
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest


def require(ok, reason):
    if not ok:
        raise ValueError("FORECAST_" + reason)


def inputs(packet):
    """Only original packet fields. No outcome, fill time or study label."""
    cm, distance = D(packet["trigger_cm"]), D(packet["trigger_distance"])
    spread = D(packet["spread_bps"])
    target, unit, mark = (D(packet[k]) for k in ("target", "unit", "mark"))
    require(
        all(x.is_finite() for x in (cm, distance, spread, target, unit, mark))
        and cm >= distance > 0
        and spread >= 0
        and unit > 0
        and mark > 0
        and D(packet["old"]) * target < 0
        and 0 < packet["trigger"] <= packet["observed"]
        and 0 < packet["book_time"] <= packet["observed"],
        "PACKET",
    )
    return dict(
        session=packet["session"],
        instrument=packet["instrument"],
        currency=packet["currency"],
        decision=packet["decision"],
        packet=reopening.digest(packet),
        observed=packet["observed"],
        side="LONG" if target > 0 else "SHORT",
        nominal=str(abs(target) * unit * mark),
        features=dict(spread_bps=str(spread), cm_over_d=str(cm / distance)),
    )


def freeze(entry, seconds, training):
    """Fit once per expanding prefix. Freeze all four estimates before simulation."""
    seen = set()
    for x in training:
        require(
            x["decision"] not in seen
            and x["decision"] != entry["decision"]
            and x["horizon_seconds"] == seconds
            and all(x[k] == entry[k] for k in ("session", "instrument", "side", "currency"))
            and 0 < x["observed"] < x["known"] < entry["observed"],
            "PREFIX",
        )
        seen.add(x["decision"])
    nominal = D(entry["nominal"])
    models = {}
    for name, keys in signal.ARMS.items():
        fit = signal._fit(training, entry["features"], keys, nominal)
        forecast = None
        if fit["status"] == "ESTIMATE":
            matched = [s for s in training if s["decision"] in fit["parents"]]
            values = [s["net_fraction"] for s in matched]
            n = len(values)
            require(
                n == fit["n"] == fit["positive"] + fit["negative"] + fit["zero"]
                and fit["probability"] == fit["positive"] / n
                and D(fit["expected_quote"]) == sum(values) / n * nominal,
                "ESTIMATE",
            )
            # Descriptive sensitivity, not a confidence interval. Hold membership fixed.
            loo = (
                [(sum(values[:i] + values[i + 1 :]) / (n - 1)) * nominal for i in range(n)]
                if n > 1
                else []
            )
            fit["leave_one_out_quote"] = [str(min(loo)), str(max(loo))] if loo else None
            forecast = dict(
                packet=entry["packet"],
                currency=entry["currency"],
                training_known_at=max(s["known"] for s in training),
                frozen_at=entry["observed"],
                expected_net_quote=fit["expected_quote"],
            )
        models[name] = dict(fit=fit, forecast=forecast)
    body = dict(
        entry=entry,
        horizon_seconds=seconds,
        training=[dict(s, net_fraction=str(s["net_fraction"])) for s in training],
        models=models,
    )
    return dict(body=body, sha256=digest(body))


def consume(case, frozen):
    """Pass the frozen prediction, including the no-model case, to the actual choice owner."""
    body = frozen["body"]
    require(frozen["sha256"] == digest(body) and body["entry"] == inputs(case["packet"]), "FREEZE")
    choices = {}
    for name, model in body["models"].items():
        value = model["forecast"]
        read = reopening.compare_choice(case, forecast=value)
        fit = model["fit"]
        require(
            (
                value is None
                and fit["status"] in ("NO_HISTORY", "NO_GROUP")
                and read["candidate"] is None
            )
            or (
                value is not None
                and value["expected_net_quote"] == fit["expected_quote"]
                and read["candidate"] == fit["choice"]
            ),
            "CONSUMER",
        )
        choices[name] = dict(
            **read,
            read_net_quote=value["expected_net_quote"] if value else None,
            comparison=fit["status"]
            if value is None
            else ("SAME" if read["baseline"] == read["candidate"] else "DIFFERENT"),
        )
    return choices


def score(fit, choice, net):
    opened = choice["candidate"] == "TURN"
    probability = D(fit["positive"]) / fit["n"]
    actual = net > 0
    candidate = net if opened else D(0)
    return dict(
        positive=actual,
        brier=str((probability - int(actual)) ** 2),
        absolute_error=str(abs(D(choice["read_net_quote"]) - net)),
        always_turn_net=str(net),
        chosen_net=str(candidate),
        delta=str(candidate - net),
        missed_gain=str(max(net - candidate, D(0))),
        avoided_loss=str(max(candidate - net, D(0))),
    )


def settle(row, target, source):
    """Join the result only after the decision. Retain all unscorable windows."""
    frozen = row["frozen"]["body"]
    entry = frozen["entry"]
    h = frozen["horizon_seconds"]
    w = source["windows"][str(h)]
    require(
        target["horizon_seconds"] == h
        and target["fill"] == row["fill"] == source["stamp"]
        and all(target[k] == entry[k] for k in ("decision", "observed", "side", "nominal"))
        and target["window_status"] == w["status"]
        and w["target_time"] == row["fill"] + h,
        "TARGET",
    )
    row["target"] = target
    row["scores"] = {}
    if w["status"] != "MEASURED":
        require(
            w["status"] in ("LATE", "END", "DEPTH", "FUNDING_UNRESOLVED", "BLOCKED")
            and not {"known_at", "turn_minus_exit", "exit_minus_hold"}.intersection(target),
            "CENSORED",
        )
        return None
    hold, close, turn, recorded = (D(w["flows"][k]) for k in "HSUG")
    net = turn - close
    require(
        all(target[k] == w[k] for k in ("known_at", "end", "exit_minus_hold", "turn_minus_exit"))
        and w["target_time"] <= w["book_time"] <= w["target_time"] + signal.dp.MAX_LAG
        and w["book_time"] <= w["receipt"] == target["known_at"]
        and close - hold == D(target["exit_minus_hold"])
        and net == D(target["turn_minus_exit"])
        and turn - recorded == D(w["turn_minus_recorded"])
        and turn - hold == D(w["turn_minus_hold"]),
        "MEASUREMENT",
    )
    row["turn_minus_recorded"] = w["turn_minus_recorded"]
    for name, choice in row["choices"].items():
        if choice["candidate"] is not None:
            row["scores"][name] = score(frozen["models"][name]["fit"], choice, net)
    return dict(
        **{
            k: entry[k]
            for k in (
                "session",
                "instrument",
                "currency",
                "decision",
                "observed",
                "side",
                "features",
                "nominal",
            )
        },
        horizon_seconds=h,
        known=target["known_at"],
        net_fraction=net / D(entry["nominal"]),
    )


def timeline(cases, sources, targets, seconds):
    rows = []
    history = []
    last = 0
    for case, source, target in zip(cases, sources, targets, strict=True):
        entry = inputs(case["packet"])
        require(last < entry["observed"] < case["fill_cutoff"], "ORDER")
        last = case["fill_cutoff"]
        training = [
            x for x in history if x["known"] < entry["observed"] and x["side"] == entry["side"]
        ]
        frozen = freeze(entry, seconds, training)
        choices = consume(case, frozen)
        row = dict(frozen=frozen, choices=choices, fill=last)
        sample = settle(row, target, source)
        if sample is not None:
            history.append(sample)
        rows.append(row)
    return rows


def _probability(row, name):
    fit = row["frozen"]["body"]["models"][name]["fit"]
    return D(fit["positive"]) / fit["n"]


def _metrics(rows, name):
    n = len(rows)
    if not n:
        return dict(n=0)
    scores = [r["scores"][name] for r in rows]
    metrics = {
        k: str(sum(D(x[k]) for x in scores) / n)
        for k in (
            "brier",
            "absolute_error",
            "always_turn_net",
            "chosen_net",
            "delta",
            "missed_gain",
            "avoided_loss",
        )
    }
    calibration = []
    for p, cases in groupby(
        sorted(rows, key=lambda r: _probability(r, name)), key=lambda r: _probability(r, name)
    ):
        observed = [r["scores"][name]["positive"] for r in cases]
        calibration.append(
            dict(
                predicted=str(p),
                n=len(observed),
                positive=sum(observed),
                observed=str(D(sum(observed)) / len(observed)),
            )
        )
    return dict(
        n=n,
        means=metrics,
        calibration=calibration,
        mean_probability=str(sum(_probability(r, name) for r in rows) / n),
        positive_rate=str(D(sum(s["positive"] for s in scores)) / n),
        choices=dict(Counter(r["choices"][name]["candidate"] for r in rows)),
        missed=sum(D(s["missed_gain"]) > 0 for s in scores),
        avoided=sum(D(s["avoided_loss"]) > 0 for s in scores),
    )


def _comparison(rows, names):
    def report(group):
        return dict(
            decisions=[r["target"]["decision"] for r in group],
            coverage=str(D(len(group)) / len(rows)),
            metrics={name: _metrics(group, name) for name in names},
        )

    matched = [r for r in rows if all(name in r["scores"] for name in names)]
    disjoint = []
    for row in matched:
        if not disjoint or row["target"]["observed"] > disjoint[-1]["target"]["known_at"]:
            disjoint.append(row)
    return dict(paired=report(matched), nonoverlapping=report(disjoint))


def summarize(rows):
    results = {}
    for name in signal.ARMS:
        decisions = [r["choices"][name] for r in rows]
        first = next((r for r in rows if r["choices"][name]["comparison"] == "DIFFERENT"), None)
        first_change = next(
            (
                r
                for r in rows
                if r["choices"][name]["candidate"] is not None
                and r["choices"]["base"]["candidate"] != r["choices"][name]["candidate"]
            ),
            None,
        )
        results[name] = dict(
            decisions=dict(Counter(d["comparison"] for d in decisions)),
            first_vs_always=first["target"]["decision"] if first else None,
            first_vs_base=first_change["target"]["decision"] if first_change else None,
            **_comparison(rows, ["base"] if name == "base" else ["base", name]),
        )
    return dict(
        total=len(rows),
        windows=dict(Counter(r["target"]["window_status"] for r in rows)),
        comparisons=results,
        common=_comparison(rows, list(signal.ARMS)),
    )


def evaluate(original, session, pair):
    split = pair["split"]
    reg = session["registration"]
    require(
        all(
            original[k] == session[k] == split[k]
            for k in ("session", "revision", "currency", "instrument")
        )
        and reg["session"] == session["session"]
        and reg["review"] == pair["review_ref"]
        and all(reg[k] == pair["arms"][k]["experiment_id"] for k in ("baseline", "candidate"))
        and reg["disposition"] == "DIAGNOSTIC_ONLY"
        and reg["excluded"] == split["excluded"]
        and reg["development"] == split["development"],
        "SESSION",
    )
    cases = []
    sources = []
    excluded = []
    exits = [r for r in session["rows"] if r["role"] == "EXIT"]
    for case, source in zip(original["cases"], exits, strict=True):
        require(
            case["decision"] == source["decision"] and case["status"] == source["cohort"], "EXIT"
        )
        if case["status"] != "COMMON_EXIT":
            require(case["packet"] is None, "VETO")
            excluded.append(dict(decision=case["decision"], reason=case["status"]))
            continue
        p = case["packet"]
        require(
            all(
                p[k] == session[k]
                for k in ("session", "instrument", "currency", "unit", "fee_rate")
            )
            and all(
                p[k] == source[k]
                for k in ("episode", "decision", "observed", "old", "target", "mark")
            )
            and p["trigger_cm"] == source["counter"]
            and p["trigger_distance"] == source["distance"]
            and p["book"] == source["book_sha256"]
            and p["book_time"] == source["book"]
            and p["funding_deadline"] == source["deadline"],
            "ORIGINAL",
        )
        cases.append(case)
        sources.append(source)
    cutoffs = [
        dict(decision=c["decision"], observed=c["packet"]["observed"], fill=c["fill_cutoff"])
        for c in cases
    ]
    require(
        cases
        and excluded == split["excluded"]
        and cutoffs == split["decision_cutoffs"]
        and [c["decision"] for c in cases] == split["development"]
        and len(session["targets"]) == len(cases) * len(signal.dp.HORIZONS),
        "ROSTER",
    )
    horizons = {}
    for h in signal.dp.HORIZONS:
        targets = [t for t in session["targets"] if t["horizon_seconds"] == h]
        rows = timeline(cases, sources, targets, h)
        horizons[str(h)] = dict(rows=rows, summary=summarize(rows))
    return dict(
        session=session["session"],
        instrument=session["instrument"],
        currency=session["currency"],
        registration=reg,
        packets=[c["packet"] for c in cases],
        horizons=horizons,
    )


def read_report(saved, expected, anchor):
    require(
        anchor == expected["sha256"] == digest(expected["body"])
        and digest(saved) == digest(expected),
        "READBACK",
    )
    return dict(
        status="FORECAST_VERIFIED",
        sha256=anchor,
        authority="NONE",
        sessions=[
            dict(session=s["session"], counts={h: len(r["rows"]) for h, r in s["horizons"].items()})
            for s in expected["body"]["sessions"]
        ],
    )
