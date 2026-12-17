"""Step 39. Historical claims only. No authorization or adaptive state."""

from collections import Counter
from decimal import Decimal as D
import re
from src.experiments.double_play_regime_v1 import digest, require


def case_row(session, c, g, r, t, original):
    require(
        digest(g["body"]) == g["sha256"] and digest(r["body"]) == r["sha256"] == t["source"], "SEAL"
    )
    gap = g["body"]
    item = r["body"]
    require(
        digest(c) == gap["case"] == item["gvef_source"] == t["gvef_case"]
        and original["closing_decision"]
        == c["decision"]
        == gap["decision"]
        == item["decision"]
        == t["decision"]
        and original["session"] == session
        and item["original"] == t["original"]
        and c["status"] == t["status"]
        and c["actions"] == t["actions"]
        and c["reached"] == t["reached"],
        "SWAPPED",
    )
    p = gap["paper"]
    delta = c.get("delta")
    require(p["candidate_minus_baseline"] == delta, "DELTA")
    if delta is not None:
        v = D(delta)
        require(
            c["status"] == ("WIN" if v > 0 else "LOSS" if v < 0 else "TIE")
            and c["observed"] <= c["fill"] < c["known"]
            and D(c["turn_minus_close"]) == sum(map(D, p["actual"].values()))
            and v == (-D(c["turn_minus_close"]) if c["choice"] == "CLOSE" else D(0)),
            "BRIDGE",
        )
    else:
        require(c["status"] in ("INSUFFICIENT_EVIDENCE", "INADMISSIBLE"), "UNKNOWN")
    search = t["B"]["search"]
    meta = t["B"]["meta"]
    m = meta["body"]
    require(
        search == item["B"]["event"]
        and meta == item["B"]["assessment"]
        and digest(search["body"]) == search["sha256"] == m["parent"]
        and digest(m) == meta["sha256"]
        and not t["B"]["selection_changed"]
        and t["B"]["opportunity_effect"] is None,
        "META",
    )
    if m["status"] == "RETEST_CLOSED":
        require(
            search["body"]["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
            and not m["automatic_retest"]
            and m["market_count_change"] == 0
            and m["forecast_update"] is None,
            "REFUSAL",
        )
    return dict(
        session=session,
        decision=c["decision"],
        origin=t["original"],
        gvef=digest(c),
        gap=g["sha256"],
        feedback=r["sha256"],
        status=c["status"],
        reason=c["reason"],
        actions=c["actions"],
        reached=c["reached"],
        observed=c.get("observed"),
        fill=c.get("fill"),
        known=c.get("known"),
        exit_minus_hold=c.get("exit_minus_hold"),
        turn_minus_close=c.get("turn_minus_close"),
        components=p.get("actual"),
        candidate_minus_baseline=delta,
        A=t["A"],
        B=t["B"],
        C=t["C"],
        readers=t["readers"],
    )


def cases(d):
    rows = []
    for judge, gap, feedback, cycle in zip(
        *(d[n]["sessions"] for n in ("17", "18", "21", "27")), strict=True
    ):
        session = cycle["session"]
        require(
            judge["claim"]["session"] == gap["session"] == feedback["session"] == session, "SESSION"
        )
        for c, g, r, t in zip(*(x["cases"] for x in (judge, gap, feedback, cycle)), strict=True):
            row = case_row(session, c, g, r, t, d["12"]["cases"][t["original"]])
            rows.append(
                dict(row, currency=cycle["currency"], horizon=cycle["horizon"]["forecast_seconds"])
            )
    require(len(rows) == len({r["decision"] for r in rows}) == len(d["12"]["cases"]) == 57, "COUNT")
    return rows


def examples(rows):
    rules = {
        "positiv": lambda x: x["status"] == "WIN" and not x["reached"],
        "negativ": lambda x: x["status"] == "LOSS" and x["reached"],
        "abgelehnt": lambda x: x["B"]["meta"]["body"]["status"] == "RETEST_CLOSED",
        "offen": lambda x: (
            x["status"] == "INSUFFICIENT_EVIDENCE" and x["reason"] == "LATE" and x["known"] is None
        ),
    }
    result = {}
    for role, rule in rules.items():
        match = next((x for x in rows if rule(x) and x["decision"] not in result.values()), None)
        require(match, "EXAMPLE")
        result[role] = match["decision"]
    return result


# Each value refers to this pinned study only. No global capability inference.
def observations(d, rows):
    reg = d["11"]["prepared"]
    hold = d["28"]
    comparisons = [s["comparison"] for s in d["16"]["sessions"]]
    require(
        reg["plan_id"] == d["12"]["plan_id"] and d["12"]["seal_sha256"] == d["11"]["seal_sha256"],
        "PLAN",
    )
    require(
        all(
            c["decision"] == "COMPARISON_REJECTED" and c["ranking"] is None and c["reasons"]
            for c in comparisons
        ),
        "RANK",
    )
    require(
        d["22"]["jobs_started"] == 0
        and not d["23"]["registration_allowed"]
        and not d["24"]["independent_test_allowed"]
        and d["25"]["measurements"] == 0
        and d["26"]["registered_pairs"] == 0
        and d["27"]["independent_confirmation"] is None
        and not hold["champion_swapped"]
        and hold["permission"] is None
        and d["38"]["evidence"]["body"]["portfolio"]["combined"] is None,
        "LIMIT",
    )
    require(
        all(
            v["canonical_trading_decision_core_bound"] is True
            and v["rejection_reason"]
            and not v["failure_memory_has_runtime_authority"]
            for v in d["12"]["failures"].values()
        ),
        "MEMORY",
    )
    require(
        d["19"]["mapping"] == "DOCUMENTED_SEPARATION"
        and all(s["groups"] for s in d["19"]["sessions"])
        and d["20"]["portfolio"]["status"] == "WAITING_FOR_SHARED_LEDGER",
        "REGIME",
    )
    require(
        d["22"]["authority"] == d["23"]["authority"] == "NONE"
        and all(
            s["claim"]["paths"].keys() == {"baseline", "candidate", "original"}
            for s in d["17"]["sessions"]
        ),
        "ARMS",
    )
    return {
        "01": (
            "Schreibgrenzen",
            "Lokale Berichte ohne Betriebsrecht. Keine systemweite Prüfung aller Schreiber und Altpfade.",
            "Betriebsrecht im Archivbericht",
        ),
        "11": (
            "GVEF",
            f"Messplan {reg['plan_id']} aus Originalen rekonstruiert. Keine vollständige Host-Reproduktion.",
            "Fremde Messplanbindung",
        ),
        "12": (
            "OPT",
            f"{len(d['12']['cases'])} Fälle und {len(d['12']['failures'])} Fehlerbelege rückgelesen. Dauerhafte Unveränderlichkeit außerhalb des Archivs offen.",
            "Vertauschte Fallherkunft",
        ),
        "16": (
            "SL05",
            "Beide Vergleiche abgewiesen. Rang fehlt korrekt. Einzelgründe stehen in checks.",
            "Rang trotz Sperre",
        ),
        "17": (
            "GVEF",
            f"{len(rows)} Einzelurteile. Kein unabhängiges Siegerurteil.",
            "Vertauschter GVEF-Beleg",
        ),
        "18": (
            "Lernforschung",
            "Komponenten je messbarem Fenster abgeglichen. Dauerbetrieb und weitere Zielgrößen offen.",
            "Kostenabweichung",
        ),
        "19": (
            "Attribution",
            "Zeitgebundene Regime aus dem Portfolio-Replay. Keine unabhängige Schutzreferenz.",
            "Verschobener Kontext",
        ),
        "20": (
            "Portfolio",
            "Getrennte Konten. Keine gemeinsame Belegung und Bewertung.",
            "Künstliche Kontosumme",
        ),
        "22": (
            "Offline-Forschung",
            d["22"]["status"] + " · kein Auftrag gestartet",
            "Start trotz Sperre",
        ),
        "23": ("Meta", d["23"]["status"] + " · keine Registrierung", "Registrierung trotz Sperre"),
        "28": ("Testreferenz", hold["status"] + " · kein Wechsel", "Wechsel ohne Recht"),
        "39": (
            "Gesamtabnahme",
            "Unabhängige Folgemessung fehlt.",
            "Bestätigung trotz fehlender Paare",
        ),
    }


def master(register, blueprint, obs):
    result = []
    for line in register:
        hit = re.fullmatch(
            r"\| (\d+) \| (.*?) \| `([^`]+)` \| \[(\d+)\]\(Stufenplan.md#n\4\) \|", line
        )
        if not hit:
            continue
        n, section, rule, step = hit.groups()
        key, target = rule.split("=")
        require(blueprint[int(n) - 1].strip() == rule, "MASTER")
        reader, finding, control = obs[step]
        # Only direct observations can answer a historical predicate.
        actual = {
            "AUTONOMOUS_CHAMPION_SWAP": "false",
            "NON_COMPARABLE_CANDIDATES_NOT_RANKED": "true",
            "CHAMPION_CHALLENGER_PRESENT": "true",
            "FAILURE_MEMORY_PRESENT": "true",
            "DUPLICATE_HYPOTHESIS_DETECTION": "true",
            "REJECTION_REASON_CANONICALIZED": "true",
            "EXPERIMENT_REPRODUCIBILITY": None,
            "CANONICAL_TRADING_DECISION_CORE_BOUND": "true",
            "LEARNING_LOOP_CLOSED": None,
            "AUTOMATED_RUNTIME_AUTHORITY": "false",
            "REGIME_AWARE_EVALUATION_PRESENT": "true",
            "REGIME_MAPPING_EXPLICIT": "true",
            "STRATEGY_AND_PORTFOLIO_OPTIMIZATION_SEPARATED": "true",
        }.get(key)
        result.append(
            dict(
                line=int(n),
                section=section,
                key=key,
                target=target,
                step=step,
                reader=reader,
                observed=actual,
                scope="ARCHIVE_ONLY",
                result="LOCAL_MATCH" if target == actual else "OPEN",
                finding=finding,
                countercheck=control,
                method="Quellenabgleich und begrenzte Wiederholung",
                reviewer="Codex · Zweitprüfung ausstehend",
            )
        )
    require(
        len(result) == len({r["line"] for r in result}) == 76
        and len({r["key"] for r in result}) == 48,
        "REGISTER",
    )
    return result


def audit(d, register, blueprint):
    rows = cases(d)
    selected = examples(rows)
    # Swap two genuine, individually sealed cases without mutating either.
    first = d["27"]["sessions"][0]["cases"][0]
    try:
        case_row(
            d["27"]["sessions"][0]["session"],
            d["17"]["sessions"][0]["cases"][0],
            d["18"]["sessions"][0]["cases"][1],
            d["21"]["sessions"][0]["cases"][0],
            first,
            d["12"]["cases"][first["original"]],
        )
    except ValueError as exc:
        require(str(exc) == "REGIME_SWAPPED", "CONTROL_REASON")
    else:
        raise ValueError("SWAP_ACCEPTED")
    counts = Counter(r["status"] for r in rows)
    checks = [
        dict(session=s["session"], arm=k, **c)
        for s in d["16"]["sessions"]
        for k, arm in s["arms"].items()
        for c in arm["checks"]
    ]
    require(
        not any(r["reached"] and r["status"] == "WIN" for r in rows)
        and sum(r["B"]["meta"]["body"]["status"] == "RETEST_CLOSED" for r in rows)
        == len(d["12"]["failures"])
        == 9,
        "SCOPE",
    )
    return dict(
        swapped_gap="REJECTED",
        cases=rows,
        examples=selected,
        counts=dict(counts),
        checks=checks,
        comparisons=[s["comparison"]["reasons"] for s in d["16"]["sessions"]],
        master=master(register, blueprint, observations(d, rows)),
        followup=d["27"]["counts"],
        meta=d["23"]["counts"],
        claims=dict(
            single="PARTIAL_HOST_REPLAY_MISSING",
            research="OPEN_NO_INDEPENDENT_SESSION",
            learning="OPEN_NO_INDEPENDENT_FORECAST",
            optimization="OPEN_NO_SELECTION_EFFECT",
            autonomous_test="OPEN_NO_GENERATIONS",
            overall="OPEN_NO_INDEPENDENT_NET_OR_OPERATIONAL_PROOF",
        ),
    )
