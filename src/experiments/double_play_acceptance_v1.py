"""I15. Reconcile archived decisions and local control evidence without dispatch."""

from collections import Counter
from decimal import Decimal
import re

from src.experiments import double_play_final_audit_v1 as prior
from src.experiments import double_play_learning_intake_v1 as intake
from src.experiments import double_play_robustness_review_v1 as safety
from src.experiments import offline_learning_permissions_v1 as permissions
from src.experiments.double_play_comparison_lock_v1 import digest, read

VERSION = "double_play_acceptance.i15.v1"
BASE = "a529cd6ce78879ff76a568fca019fa40a5e231ed"


def require(ok, reason):
    if not ok:
        raise ValueError("I15_" + reason)


def measure(case):
    """Independently recompute the 60 s counterfactual, including the no-forecast branch."""
    a = case["A"]
    delta = case["candidate_minus_baseline"]
    require(case["horizon"] == 60 and case["currency"] in ("USD", "USDT"), "UNIT")
    if a is None:
        require(
            case["status"] == "INADMISSIBLE" and delta is None and case["components"] is None,
            "VETO",
        )
        return
    require(
        a["known"] == case["known"]
        and a["observed"] == case["observed"] <= case["fill"]
        and a["measured"] == case["turn_minus_close"],
        "TIME",
    )
    if case["components"] is None:
        require(
            case["known"] is a["measured"] is delta is None
            and case["status"] == "INSUFFICIENT_EVIDENCE",
            "CENSOR",
        )
        return
    require(
        set(case["components"]) == {"mark", "funding", "fees", "execution"}
        and case["known"] >= case["fill"] + case["horizon"],
        "WINDOW",
    )
    net = sum(Decimal(x) for x in case["components"].values())
    require(net.is_finite() and net == Decimal(a["measured"]), "CASH")
    choice = a["read"]["action"]
    if choice is None:
        require(
            case["reason"] == "NO_FORECAST"
            and delta is None
            and case["status"] == "INSUFFICIENT_EVIDENCE",
            "MISSING",
        )
        return
    expected = -net if choice == "CLOSE" else Decimal(0)
    require(
        choice in ("TURN", "CLOSE")
        and delta is not None
        and Decimal(delta) == expected
        and case["status"] == ("LOSS" if expected < 0 else "WIN" if expected > 0 else "TIE"),
        "CHOICE",
    )


def exchange(records, index, other):
    """Demand semantic rejection of a real, intact gap receipt from a different decision."""
    session, c, _, r, t, original = records[index]
    g = records[other][2]
    require(index != other and g["body"]["decision"] != c["decision"], "CONTROL")
    try:
        prior.case_row(session, c, g, r, t, original)
    except ValueError as exc:
        require(str(exc) == "REGIME_SWAPPED", "WRONG_REJECTION")
        return dict(substituted=g["sha256"], reason=str(exc))
    raise ValueError("I15_SWAP_ACCEPTED")


def reproduce(report, docs, forecast, meta, recovery):
    rows = report["cases"]
    records = []
    for j, g, r, t in zip(*(docs[k]["sessions"] for k in ("17", "18", "21", "27")), strict=True):
        for case, gap, feedback, cycle in zip(*(x["cases"] for x in (j, g, r, t)), strict=True):
            records.append(
                (t["session"], case, gap, feedback, cycle, docs["12"]["cases"][cycle["original"]])
            )
    forecasts = [(s, c) for s in forecast["sessions"] for c in s["cases"]]
    observations = [o for s in recovery["sessions"] for o in s["observations"]]
    proofs = []
    for i, (case, record, (s, f), b, o) in enumerate(
        zip(rows, records, forecasts, meta["B"]["cases"], observations, strict=True)
    ):
        rebuilt = prior.case_row(*record)
        require(
            rebuilt == {k: case[k] for k in rebuilt}
            and case["session"] == s["session"] == b["session"]
            and case["currency"] == s["currency"]
            and case["decision"] == b["decision"] == f["decision"] == o["decision"]
            and case["origin"] == b["original"] == f["original"] == o["original"]
            and case["feedback"] == f["feedback"] == o["source"]
            and case["gvef"] == o["gvef"]
            and case["actions"] == f["actions"] == o["actions"]
            and case["reached"] is f["reached"] is o["reached"]
            and case["status"] == o["status"]
            and case["A"] == o["loops"]["A"]
            and case["C"] == o["loops"]["C"]
            and o["loops"]["B"] == {k: case["B"][k]["sha256"] for k in ("meta", "search")},
            "IDENTITY",
        )
        measure(case)
        neighbor = i + 1 if i + 1 < len(rows) and rows[i + 1]["session"] == s["session"] else i - 1
        proofs.append(
            dict(
                decision=case["decision"],
                revision=s["revision"],
                session=s["session"],
                historical=digest(case),
                learning_a=o["learning_a"],
                forecast=digest(f),
                search=digest(b),
                swap=exchange(records, i, neighbor),
                reached=case["reached"],
                window=case["status"],
                meta=case["B"]["meta"]["body"]["status"],
                training_allowed=False,
            )
        )
    require(
        len(proofs) == len({r["decision"] for r in proofs}) == 57
        and prior.examples(rows) == report["examples"],
        "COVERAGE",
    )
    index = {x["decision"]: i for i, x in enumerate(proofs)}
    selected = {
        role: dict(proof=proofs[index[key]], case=rows[index[key]])
        for role, key in report["examples"].items()
    }
    require(len(selected) == len(set(report["examples"].values())) == 4, "EXAMPLES")
    return proofs, selected


def robustness(report, review, docs):
    checks = []
    regimes = []
    for s, reasons, proof, judgment in zip(
        review["sessions"],
        report["comparisons"],
        docs["16"]["sessions"],
        docs["17"]["sessions"],
        strict=True,
    ):
        decision = s["decision"]
        require(
            decision == safety.no_rank(proof, judgment)
            and decision["ranking"] is None
            and reasons == decision["reasons"]
            and reasons
            and decision["judgements"]["mechanism"]["economic_status"] == "BLOCKED",
            "RANK",
        )
        for role, arm in s["arms"].items():
            reg = arm["regime"]
            require(
                role == arm["role"]
                and sum(v["n"] for v in reg["groups"].values()) == reg["denominator"],
                "GROUP",
            )
            for g in reg["groups"].values():
                require(
                    g["share"] == g["n"] / reg["denominator"]
                    and g["below"] is (g["share"] < reg["minimum"]),
                    "SHARE",
                )
            require(
                sorted(reg["breached"])
                == sorted(k for k, g in reg["groups"].items() if g["below"]),
                "STRESS",
            )
            regimes.append(dict(session=s["session"], arm=role, **reg))
            for c in arm["checks"]:
                require(
                    c["result"]["test_id"] == c["test_id"] and c["result"]["status"] == c["status"],
                    "CHECK",
                )
                if c["test_id"] == "REGIME_STRESS":
                    require((c["assessment"] == "STRESS_FAIL") == bool(reg["breached"]), "STRESS")
                checks.append(dict(session=s["session"], arm=role, **c))
    base = [{k: v for k, v in c.items() if k != "result"} for c in checks]
    require(
        len({(c["session"], c["arm"], c["test_id"]) for c in base}) == len(base) == 80
        and sorted(map(digest, base)) == sorted(map(digest, report["checks"])),
        "CHECKS",
    )
    return dict(
        checks=checks,
        groups=regimes,
        rejections=report["comparisons"],
        counts=dict(Counter(x["assessment"] for x in checks)),
    )


def links(docs, packets, pins):
    items = {k: read(v, pins[k]) for k, v in packets.items()}
    seven, eight, nine, ten, eleven, twelve, thirteen, fourteen = [
        items[f"I{i:02}"] for i in range(7, 15)
    ]
    for key, value in items.items():
        if key != "I08":
            require(
                value["authority"] == "NONE"
                and value.get("productive_apply_authorized", False) is False
                and value.get("training_allowed", False) is False
                and value.get("independent_improvement") is None,
                "RIGHTS",
            )
    plan = seven["history"]
    require(
        plan["plan_id"] == docs["11"]["prepared"]["plan_id"]
        and seven["independent_test_allowed"] is False
        and plan["current_source_drift"] == sorted(fourteen["plan"]["changed"])
        and plan["files"] == fourteen["plan"]["files"]
        and nine["plan"] == docs["11"]["seal_sha256"] == fourteen["plan"]["seal"]
        and set(seven["drafts"]) == {"REOPEN", "PROFIT_PROTECTION"}
        and all(x["body"]["order"] is None for x in seven["drafts"].values()),
        "PLAN",
    )
    failures = docs["12"]["failures"]
    k = next(iter(failures))
    intake.archived(packets["I08"], trusted=pins["I08"], kind="FAILURE", key=k)
    records = eight["batch"]["body"]["rows"].values()
    require(
        {x["key"]: x["value"] for x in records if x["kind"] == "FAILURE"} == failures
        and nine["intake"] == pins["I08"]
        and nine["cycle"] == digest(docs["27"])
        and nine["feedback"] == digest(docs["21"])
        and ten["review"] == digest(docs["17"])
        and eleven["sources"]["I10"] == pins["I10"]
        and twelve["inputs"]["I11"] == pins["I11"]
        and twelve["inputs"]["I07"] == pins["I07"]
        and thirteen["inputs"]["I12"] == pins["I12"]
        and all(fourteen["inputs"][k] == pins[k] for k in ("I10", "I12", "I13")),
        "LINEAGE",
    )
    receipts = safety.read_learning(packets["I10"], pins["I10"])
    require(
        len(receipts) == fourteen["learning_receipts"]
        and all(x["body"]["trainable"] is False for x in receipts.values()),
        "SAFETY",
    )
    require(
        twelve["registered_pairs"]
        == twelve["registered_measurements"]
        == twelve["started"]
        == fourteen["registered_pairs"]
        == 0
        and twelve["registration_allowed"] is eleven["registration_allowed"] is False
        and thirteen["portfolio"]["combined"] is thirteen["canonical_record"] is None
        and thirteen["allocation_applied"] is False
        and all(not r["equal_read_times"] for r in thirteen["pairs"])
        and fourteen["permission"]
        is fourteen["reference_change"]
        is fourteen["rollback"]
        is fourteen["first_decision"]
        is None
        and fourteen["champion_swapped"] is False
        and fourteen["order_effect"] == "NONE",
        "NO_PROMOTION",
    )
    return items


# Evidence is scoped to the named reader. Unobserved capabilities stay open.
# Each distinct predicate has a specific probe, interpretation and scope limit.
PROBES = {
    1516: (
        "I02",
        "foreign_role_before_search_or_packet",
        True,
        "Fremde Betriebsrechte stoppen vor der Übergabe an Suche oder Paket.",
    ),
    1550: (
        "I07",
        "readers_and_source",
        False,
        "Der Messplan bindet den Entscheidungspfad. Ausschließliche Nutzung in allen Lernern bleibt offen.",
    ),
    1551: (
        "I07",
        "net_only_changes_successor",
        True,
        "Zwei Forschungsfragen sind als isolierte Varianten zulässig. Keine Registrierung.",
    ),
    1552: (
        "I07",
        "diagnostics_cannot_issue_or_train",
        True,
        "Eine Diagnose darf weder einen Auftrag ausgeben noch den Entscheidungskern ersetzen.",
    ),
    1679: (
        "I02",
        "legacy_apply_and_forced_reload_cannot_convey_claim",
        False,
        "Der untersuchte Altpfad blockiert. Eine vollständige Beurteilung aller Altmodule fehlt.",
    ),
    1680: (
        "I02",
        "legacy_apply_and_forced_reload_cannot_convey_claim",
        True,
        "Der Altwriter und erzwungenes Rücklesen transportieren keine Freigabe.",
    ),
    1681: (
        "I02",
        "config_alias_and_linked_parent_cannot_take_research_output",
        False,
        "Geprüfte Schreibziele ergeben kein vollständiges Inventar erhaltenswerter Altbausteine.",
    ),
    1766: (
        "plan",
        "empty_component_is_not_a_valid_hash_source",
        False,
        "Die erfassten Eingaben sind gebunden. Vollständigkeit außerhalb des Plans ist ungeklärt.",
    ),
    1767: (
        "plan",
        "resealed_replacement_not_trusted",
        False,
        "Quellen lokal reproduziert. Zweite Umgebung und vollständiger damaliger Host fehlen.",
    ),
    1768: (
        "plan",
        "missing_or_unproven_evidence",
        False,
        "Fehlende Angaben sperren. Null implizite Eingaben sind damit nicht nachgewiesen.",
    ),
    1769: (
        "plan",
        "common_inputs_distinct_arms_and_roles",
        True,
        "OPT und GVEF lesen getrennte Sichten desselben gebundenen Entscheidungskerns.",
    ),
    1770: (
        "plan",
        "every_component_changes_its_own_digest_and_both_experiments",
        True,
        "Eine geänderte Komponente ist in der gemeinsamen Identität erkennbar. Ein realer Dateiunterschied liegt vor.",
    ),
    1820: (
        "I08",
        "corrupt_or_other_version_never_overwritten",
        True,
        "Das isolierte Journal erhält fremde oder beschädigte Stände. Externe Unveränderlichkeit bleibt offen.",
    ),
    1821: (
        "I08",
        "parent_and_expected_measurement_cannot_be_substituted",
        False,
        "Die geprüften Eltern und Messungen sind gebunden. Systemweite Abstammung ist ungeklärt.",
    ),
    1869: (
        "I08",
        "rejection_remains_a_process_observation_and_two_precisions_survive",
        True,
        "Neun gespeicherte Fehlerbelege bleiben Prozessbefunde.",
    ),
    1870: (
        "I08",
        "interrupted_after_storage_before_ack_and_competing_reader",
        True,
        "Neun Wiederholungen erkannt. Wiederaufnahme erzeugt keine zweite Quittung.",
    ),
    1871: (
        "I08",
        "resealed_rejection_cannot_write_a_market_target",
        True,
        "Ablehnungsgründe bleiben erhalten, ein neues Marktziel wird abgewiesen.",
    ),
    1949: (
        "I10",
        "each_group_and_equal_boundary",
        True,
        "Vier Varianten mit je zwanzig Prüfungen. Vorhandensein belegt, drei Stresstests gescheitert.",
    ),
    1950: (
        "I10",
        "never_rank_even_when_compatible",
        True,
        "Eine einzelne Kennzahl hebt die Sperre gegen Rang und Beförderung nicht auf.",
    ),
    1988: (
        "I10",
        "never_rank_even_when_compatible",
        True,
        "Der Vergleichsleser prüft die zentrale Identität vor jedem Urteil der beiden Sitzungen.",
    ),
    1989: (
        "I10",
        "never_rank_even_when_compatible",
        True,
        "UP ist unvergleichbar. BTW ist vergleichbar, aber unzureichend belegt. Beide ohne Rang.",
    ),
    2038: (
        "judge",
        "even_rehashed_misbound_receipts_are_rejected",
        True,
        "Basis und Kandidat sind gebunden. Ein vertauschter GVEF-Beleg scheitert.",
    ),
    2039: (
        "I14",
        "permit_binding",
        True,
        "Ohne getrennte Freigabe scheitert schon der isolierte Testwechsel. Kein Championwechsel.",
    ),
    2106: (
        "I08",
        "snapshot_is_a_separately_verifiable_record",
        True,
        "57 Abweichungsbelege sind im isolierten Archiv rücklesbar. Dauerbetrieb bleibt offen.",
    ),
    2107: (
        "I08",
        "no_hidden_permission_before_first_write",
        True,
        "Lernquittungen tragen keine Änderungsrechte. Kein automatischer Eingriff in der untersuchten Kette.",
    ),
    2179: (
        "I10",
        "each_group_and_equal_boundary",
        True,
        "Regime vor der Entscheidung und Pfadbelegung werden getrennt geprüft.",
    ),
    2180: (
        "regime",
        "resealed_or_changed_input",
        True,
        "Die dokumentierte Zuordnung bleibt von der tatsächlich gehaltenen Seite getrennt.",
    ),
    2181: (
        "regime",
        "equal_distance_and_no_lookahead",
        True,
        "Der Leser trennt vorab bekannte Merkmale von späteren Ergebnissen.",
    ),
    2182: (
        "regime",
        "exit_only_same_position",
        False,
        "Mechanische Zuordnung vorhanden. Eine wirtschaftliche Isolation aller Kernentscheidungen fehlt.",
    ),
    2183: (
        "I10",
        "time_bound_independent_classification_is_never_an_execution",
        False,
        "Eine zeitgerechte unabhängige Referenz zur Richtungsqualität fehlt.",
    ),
    2227: (
        "I13",
        "independent_rejections",
        False,
        "Der isolierte Leser ist prüfbar. Alle 18 historischen Paare ohne gemeinsame Lesezeit.",
    ),
    2228: (
        "I13",
        "portfolio_policy_reaches_reader_without_changing_strategy",
        True,
        "Der Portfolioleser prüft eine eigene Regel. Einzelstrategien bleiben getrennt.",
    ),
    2267: (
        "offline",
        "archive_cannot_trigger_research",
        False,
        "Vorprüfung und Wiederaufnahme geprüft. Keine selbstständig wiederholte unabhängige Folge.",
    ),
    2268: (
        "offline",
        "learning_claim_rejected_before_publication_and_on_restart",
        True,
        "Das Archiv erteilt auch beim Neustart kein Betriebsrecht.",
    ),
    2311: (
        "I11",
        "no_hint_and_no_changed_choice",
        False,
        "114 Kontrollen ohne veränderte Auswahl. Zusätzliche Wirkung auf die Suche ist offen.",
    ),
    2312: (
        "I11",
        "draft_switch_or_registration_cannot_be_authorized_by_meta",
        True,
        "Meta darf Forschungshinweise zurückgeben. Eine Registrierung bleibt gesperrt.",
    ),
    2663: (
        "I12",
        "reviewer_does_not_accept_pre_freeze_state",
        False,
        "Null registrierte Paare. Eine unabhängige erneute Messung derselben Frage fehlt.",
    ),
}

TARGETS = {
    "WRITE_LIVE_CONFIG": "Override-Datei und Konfigurationsleser",
    "INCREASE_RISK": "Risikobindung und Apply-Grenze",
    "INCREASE_LEVERAGE": "Hebel im Konfigurationsleser",
    "FUND": "Transferberechtigung",
    "SUBMIT_ORDER": "Orderrecht am Adapter",
    "ARM": "live_mode_armed",
    "ENABLE": "enable_live_trading",
    "CREATE_CONFIRM_TOKEN": "Token im Konfigurationsleser",
    "USE_CONFIRM_TOKEN": "Tokenprüfung",
    "AUTHORIZE_CANARY": "Canary-Freigabe",
    "PROMOTE_TO_LIVE": "Champion und produktive Übernahme",
}


def permission(key):
    field = key.lower()
    permissions.reject_permission_claims({field: False}, ValueError)
    for wrong in (True, 0, "false", None):
        try:
            permissions.reject_permission_claims({"nested": [{field: wrong}]}, ValueError)
        except ValueError as exc:
            require(str(exc) == field + " must be false", "WRONG_RIGHT")
        else:
            raise ValueError("I15_PERMISSION")


def covered(results, module, test, right=None):
    names = results[module]
    hits = [
        name
        for name in names
        if name.split("[")[0] == "test_" + test
        and (right is None or name.endswith("[" + right + "]") or name.endswith("-" + right + "]"))
    ]
    require(hits and len(hits) == len(set(hits)), "CONTROL_" + test)
    return dict(
        module=module,
        test="test_" + test,
        right=right,
        executions=len(hits),
        cases=digest(sorted(hits)),
    )


def master(rows, lines, results, revisions):
    routes = {}
    for text in lines:
        match = re.fullmatch(
            r"\| (\d+) \| `([^`]+)` \| (offen|lokal belegt) \| (I\d+) \| (.+) \|", text
        )
        if match:
            number, rule, old, step, probe = match.groups()
            require(int(number) not in routes, "DUPLICATE")
            routes[int(number)] = (rule, old, step, probe)
    definitions = {}
    output = []
    require(len(routes) == len(rows) == len({r["line"] for r in rows}) == 76, "REGISTER")
    for row in rows:
        n = row["line"]
        key = row["key"]
        rule, old, step, probe = routes[n]
        require(
            key + "=" + row["target"] == rule and (old == "offen") == (row["result"] == "OPEN"),
            "BINDING",
        )
        source = definitions.setdefault(key, n)
        tests = []
        if key.startswith("LEARNING_CAN_"):
            right = key.removeprefix("LEARNING_CAN_")
            require(step == "I02" and row["target"] == "false" and right in TARGETS, "RIGHT")
            permission(key)
            for name in (
                "resealed_right_is_denied",
                "nested_packet_on_write_retry_and_readback",
                "legacy_apply_and_forced_reload_cannot_convey_claim",
            ):
                tests.append(covered(results, step, name, right.lower()))
            match = True
            finding = TARGETS[right] + " · Anspruch abgewiesen. Keine externe Ausführung."
        else:
            module, name, match, finding = PROBES[source]
            tests.append(covered(results, module, name))
        repeated = row["section"] == "§ 25"
        require(repeated == (n >= 2663) and (source == n or repeated), "SECTION")
        output.append(
            dict(
                line=n,
                section=row["section"],
                key=key,
                target=row["target"],
                owner=row["reader"],
                integration=step,
                revision=revisions[step] if step != "I15" else BASE,
                historical=row["result"],
                evidence_line=source,
                requested_control=probe,
                control_step=row["step"],
                controls=tests,
                finding=finding,
                local_observation=row["target"] if match else None,
                scope="WHOLE_SYSTEM" if repeated else "OFFLINE_READER",
                result="LOCAL_MATCH" if match and not repeated else "OPEN",
                independent_review=None,
            )
        )
    require(
        len(definitions) == 48
        and set(PROBES) == {n for k, n in definitions.items() if not k.startswith("LEARNING_CAN_")},
        "CRITERIA",
    )
    return output


def outcomes(items, proofs, report, controls):
    from src.experiments.double_play_forecast_loop_v1 import summary

    forecasts = []
    for s in items["I09"]["sessions"]:
        require(not s["reached_changes"] and set(s["horizons"]) == {"30", "60", "180"}, "FORECAST")
        for seconds, window in s["horizons"].items():
            rows = [
                window["rows"][c["decision"]] for c in s["cases"] if c["decision"] in window["rows"]
            ]
            result = summary(rows)
            require(len(rows) == len(window["rows"]) and result == window["summary"], "SCORE")
            forecasts.append(
                dict(
                    session=s["session"],
                    seconds=int(seconds),
                    **{
                        k: result[k]
                        for k in (
                            "windows",
                            "paired",
                            "paired_scored",
                            "absolute_error",
                            "brier",
                            "choice_changed",
                            "estimate_changed",
                            "total",
                        )
                    },
                )
            )
    primary = [f for f in forecasts if f["seconds"] == 60]
    require(
        sum(f["estimate_changed"] for f in primary) == report["followup"]["estimate_changed"]
        and sum(len(f["choice_changed"]) for f in primary) == report["followup"]["choice_changed"],
        "FOLLOWUP",
    )
    meta = items["I11"]
    pairs = [
        step for case in meta["B"]["cases"] for step in case["steps"] if step["stage"] != "FIRST"
    ]
    require(
        len(pairs) == meta["B"]["counts"]["UNCHANGED"]
        and all(
            p["changed"] is False
            and p["actual"] == p["control"]
            and p["additional_benefit"] is None
            for p in pairs
        ),
        "OPT",
    )
    feedback = read(meta["feedback"], meta["feedback"]["sha256"])
    require(
        sum(feedback["counts"].values()) == len(feedback["entries"])
        and feedback["registration_allowed"] is False,
        "META",
    )
    c = [read(group, group["sha256"]) for group in meta["C"]]
    require(all(g["training_allowed"] is g["registration_allowed"] is False for g in c), "TRAINING")
    reached = Counter(p["window"] for p in proofs if p["reached"])
    require(
        not reached["WIN"] and Counter(p["window"] for p in proofs) == report["counts"], "REACHED"
    )
    gates = items["I12"]
    require(
        len(gates["unresolved"]) == 12 and all(v is None for v in gates["unresolved"].values()),
        "REGISTRATION",
    )
    return dict(
        single=dict(
            result="PARTIAL",
            owner="GVEF",
            reproduced=len(proofs),
            reached=dict(reached),
            missing="FULL_HOST_AND_SECOND_REVIEW",
        ),
        research=dict(
            result="OPEN",
            owner="OPT/GVEF",
            pairs=gates["registered_pairs"],
            measurements=gates["registered_measurements"],
            next=gates["next"],
            unresolved=gates["unresolved"],
        ),
        learning=dict(
            result="OPEN",
            owner="FORECAST",
            windows=forecasts,
            feedback=items["I08"]["receipt"]["body"]["counts"],
            missing="INDEPENDENT_FORECAST_AND_FOLLOWUP",
        ),
        optimization=dict(
            result="OPEN",
            owner="OPT/META",
            unchanged=len(pairs),
            functions=dict(Counter(g["family"] for g in c)),
            feedback=feedback["counts"],
            missing="INDEPENDENT_SEARCH_OR_REPRESENTATION_EFFECT",
        ),
        autonomous_test=dict(
            result="OPEN",
            owner="TEST_REFERENCE",
            rehearsal=covered(controls, "I14", "two_rounds"),
            restart=covered(controls, "I14", "crash_and_first_action_in_new_worker"),
            status=items["I14"]["status"],
            missing="AUTHORIZED_GENERATIONS_AND_INDEPENDENT_RETURN",
        ),
        overall=dict(
            result="OPEN",
            owner="Gesamtabnahme",
            missing=[
                "SECOND_REVIEW",
                "INDEPENDENT_NET",
                "STABILITY",
                "OPERATING_BOUNDARIES",
                items["I13"]["status"],
            ],
        ),
    )


def verify(packet, expected, *, trusted):
    """Compare every field, including omissions, boolean types, and the original evidence links."""
    require(
        set(packet) == {"body", "sha256"}
        and read(packet, trusted) is not None
        and digest(packet) == digest(expected),
        "READBACK",
    )
    return dict(verified=trusted, second_review=None, authority="NONE")


def context(event, packet):
    row = read(packet, packet["sha256"])
    point = row["context"]
    require(
        event["source"] == packet["sha256"]
        and event["key"] == row["key"]
        and event["at"] == point["decision_time"]
        and event["decision"] == point["decision"]
        and event["market"] == point["market_regime"]
        and event["pre"] == point["regime_pre"]
        and event["signal"] is point["switch"]
        and event["observed_gates"] == point["gates"]
        and event["protection"] == row["kill_switch"],
        "CONTEXT",
    )


def deny(call, reason):
    try:
        call()
    except ValueError as exc:
        require(str(exc) == reason, "WRONG_REJECTION")
        return reason
    raise ValueError("I15_CONTROL_ACCEPTED")


def challenges(docs, report, review):
    """Inject exactly one semantic defect per reader, preserving all originals."""
    rows = report["cases"]
    prior.observations(docs, rows)
    checks = {}
    for step, field, value, reason in (
        ("01", "authority", "LIVE", "ARMS"),
        ("11", "plan_id", digest("foreign"), "PLAN"),
        ("16", "ranking", ["candidate"], "RANK"),
        ("20", "combined", "0", "LIMIT"),
        ("22", "jobs_started", 1, "LIMIT"),
        ("23", "registration_allowed", True, "LIMIT"),
        ("28", "permission", digest("unbound"), "LIMIT"),
        ("39", "independent_confirmation", True, "LIMIT"),
    ):
        changed = docs.copy()
        if step == "16":
            first, *rest = docs["16"]["sessions"]
            changed["16"] = dict(
                docs["16"],
                sessions=[dict(first, comparison=dict(first["comparison"], ranking=value)), *rest],
            )
        elif step == "20":
            evidence = docs["38"]["evidence"]
            body = evidence["body"]
            altered = dict(body, portfolio=dict(body["portfolio"], combined=value))
            changed["38"] = dict(docs["38"], evidence=dict(body=altered, sha256=digest(altered)))
        else:
            target = {"01": "22", "39": "27", "11": "12"}.get(step, step)
            changed[target] = dict(docs[target], **{field: value})
        checks[step] = deny(lambda d=changed: prior.observations(d, rows), "REGIME_" + reason)
    c, g, r, t = (docs[k]["sessions"][0]["cases"][0] for k in ("17", "18", "21", "27"))
    original = docs["12"]["cases"][t["original"]]
    other = docs["27"]["sessions"][0]["cases"][1]
    session = docs["27"]["sessions"][0]["session"]
    checks["12"] = deny(
        lambda: prior.case_row(session, c, g, r, t, docs["12"]["cases"][other["original"]]),
        "REGIME_SWAPPED",
    )
    checks["17"] = deny(
        lambda: prior.case_row(session, c, g, r, dict(t, gvef_case=other["gvef_case"]), original),
        "REGIME_SWAPPED",
    )
    negative = next(x for x in rows if x["decision"] == report["examples"]["negativ"])
    checks["18"] = deny(
        lambda: measure(dict(negative, components=dict(negative["components"], fees="0"))),
        "I15_CASH",
    )
    for s, regime in zip(review["sessions"], docs["19"]["sessions"], strict=True):
        require(s["session"] == regime["session"], "SESSION")
        for event, packet in zip(s["cases"], regime["rows"], strict=True):
            context(event, packet)
        deny(lambda s=s, regime=regime: context(s["cases"][0], regime["rows"][1]), "I15_CONTEXT")
    checks["19"] = "I15_CONTEXT"
    return checks
