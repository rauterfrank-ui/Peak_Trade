"""Read one consistent receiver snapshot and the original sealed learning receipts."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess

from scripts.ops.scheduled_test_slots_v1 import journal
from src.experiments import double_play_daily_report_v1 as daily
from src.experiments.double_play_daily_report_v1 import read, digest, sealed, require, seconds, utc
from src.experiments.canonical_research_prepared_execution_v1 import read_v1

STATE = Path.home() / ".local/state/peak_trade"
HOST = STATE / "scheduled-test-slots-v1"
ROOT = HOST / "receiver"
LEARN = STATE / "scheduled-learning-v1"
DAYS = ["2026-12-14", "2026-12-15", "2026-12-16"]
END = daily.span(DAYS[-1])[1]


def github(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, "GITHUB")
    gh = json.loads(raw)
    items = {}
    for row in gh["runs"]:
        run = journal.Run.from_github(row, row["head_sha"])
        require(run.id not in items and seconds(row["updated_at"]) >= run.created, "REMOTE")
        items[run.id] = row
    require(
        len(items) == gh["total_count"]
        and all(
            row["created_at"][:10] in DAYS and seconds(row["updated_at"]) < END
            for row in items.values()
        ),
        "PAGINATION",
    )
    return items


def result(job, shadow):
    name = job["session"]
    if job["state"] == "RETURNED":
        folder = ROOT / name
        close = json.loads((folder / "closeout.json").read_bytes())
        window = json.loads((folder / "window.json").read_bytes())
        require(
            close["status"] == job["reason"]
            and close["authority"] == "NONE"
            and close["orders_sent"] == close["permits_created"] == 0
            and window["duration_seconds"] == journal.DURATION
            and window["started_at"] <= job["updated"],
            "CLOSE",
        )
        book = close["last_booking"]
        positions = book["accounting"]["positions"] if book else []
        require(bool(positions) == (close["status"] == "WINDOW_ENDED_OCCUPIED"), "POSITION")
        return dict(
            kind=close["status"],
            start=window["started_at"],
            positions=positions,
            proof=digest(close),
        )
    if name in shadow:
        s = shadow[name]
        require(
            s["measurement"] is None
            and (
                s["status"] == "PRESTART_ABORT"
                or job["reason"] == "ABORT_MANIFEST_SHA256=" + s["manifest"]
            ),
            "SHADOW",
        )
        return dict(
            kind=s["reason"],
            start=s.get("started_wall"),
            positions=None,
            proof=s.get("manifest", s.get("source")),
        )
    return None


def receiver(remote, shadow):
    jobs = {}
    runs = []
    with closing(sqlite3.connect((ROOT / "jobs.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        (host,) = db.execute("SELECT * FROM host")
        require(host["root"] == str(ROOT) and host["activated"] <= daily.span(DAYS[0])[0], "HOST")
        local = {}
        for row in db.execute("SELECT * FROM runs ORDER BY id"):
            source = json.loads(row["source"])
            run = journal.Run(row["id"], source[6], source[7], row["first_attempt"])
            if run.created >= END:
                continue
            require(
                run.identity() == row["source"]
                and row["deadline"] == run.created + host["max_age"],
                "IDENTITY",
            )
            if run.manual:
                require(
                    db.execute(
                        "SELECT revision,created FROM manual_requests_v1 WHERE run=?", (run.id,)
                    ).fetchone()[:]
                    == (run.sha, run.created),
                    "MANUAL",
                )
            else:
                require(
                    run.id in remote and run == journal.Run.from_github(remote[run.id], run.sha),
                    "SCHEDULE",
                )
            local[run.id] = run
        for key, row in remote.items():
            local.setdefault(key, journal.Run.from_github(row, row["head_sha"]))
        for key, r in sorted(local.items(), key=lambda item: item[1].created):
            runs.append(
                dict(
                    id=key,
                    origin="manual" if r.manual else "schedule",
                    revision=r.sha,
                    created=r.created,
                    deadline=r.created + host["max_age"],
                    remote_end=None if r.manual else seconds(remote[key]["updated_at"]),
                )
            )
            for j in db.execute("SELECT * FROM jobs WHERE run=? ORDER BY slot", (key,)):
                name = j["session"]
                require(
                    name == r.session(j["slot"])
                    and j["surface"] == journal.SURFACES[j["slot"]]
                    and j["seconds"] == journal.DURATION,
                    "SLOT",
                )
                events = [
                    dict(x)
                    for x in db.execute(
                        "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
                        (key, j["slot"]),
                    )
                ]
                if not events and j["state"] == "QUEUED":
                    events = [dict(state="QUEUED", at=j["updated"], reason=j["reason"])]
                require(
                    events
                    and events[-1] == dict(state=j["state"], reason=j["reason"], at=j["updated"]),
                    "JOURNAL",
                )
                jobs[name] = dict(source=r.identity(), events=events, result=result(j, shadow))
    log = []
    for line in (HOST / "log/host.log").read_text().splitlines():
        time, text = line.split(" ", 1)
        if seconds(time) < END and text.startswith("{"):
            info = json.loads(text)
            log.append(dict(at=seconds(time), state=info["state"], reason=info.get("reason")))
    return dict(runs=runs, jobs=jobs, log=log, max_age=host["max_age"], duration=journal.DURATION)


def learning(memory, cycle, jobs):
    events = []
    links = {}
    matched = set()
    for session in cycle["sessions"]:
        for row in session["cases"]:
            key = row["original"]
            ref = memory["cases"][key]
            name = session["session"]
            case = ref["case"]
            require(
                ref["session"] == name
                and ref["closing_decision"] == row["decision"]
                and key not in links,
                "PARENT",
            )
            regular = LEARN / name / case
            recovered = ref["origin"] == "historical-recovery"
            work = (
                STATE / "scheduled-paper5-recovery-v1" / name.split("-")[1] / name / case
                if recovered
                else regular
            )
            require(
                ref["origin"] in ("historical-recovery", "regular")
                and work.resolve() == work
                and work.is_relative_to(STATE),
                "PATH",
            )
            admission = read_v1(regular / "admitted.json")
            binding = admission["binding"]
            require(
                admission == read_v1(work / "admitted.json")
                and admission["authority"] == "NONE"
                and binding == read_v1(regular / "first-observed.json")
                and binding["run"] == jobs[name]["source"]
                and binding["session"] == name
                and binding["decision"] == ref["entry"]
                and binding["review_key"] == case
                and binding["measurement"]["closing_decision"] == row["decision"]
                and binding["measurement"]["episode"] == ref["episode"],
                "ADMISSION",
            )
            chain = read_v1(work / "research/chain.json")
            done = read_v1(work / "research/completed" / (key + ".json"))
            require(
                digest(chain) == ref["chain"]
                and chain["learning_digest"] == key == done["learning_digest"]
                and done["source"] == chain["source"]
                and chain["source"]["admission"] == digest(admission)
                and chain["source"]["session"] == name
                and chain["source"]["review_key"] == case
                and chain["status"] == done["status"] == "MECHANISM_PASS"
                and chain["authority"] == done["authority"] == "NONE"
                and chain["productive_apply_authorized"] is False,
                "CHAIN",
            )
            known = seconds(binding["known_at"])
            complete = seconds(done["completed_utc"])
            require(
                seconds(binding["observed_at"])
                <= known
                <= seconds(done["started_utc"])
                <= complete,
                "TIME",
            )
            events.extend(
                [
                    dict(
                        case=key, session=name, stage="KNOWN", at=known, receipt=digest(admission)
                    ),
                    dict(
                        case=key,
                        session=name,
                        stage="COMPLETED",
                        at=complete,
                        receipt=digest(done),
                        parent=digest(admission),
                        recovered=recovered,
                    ),
                ]
            )
            links[key] = dict(
                session=name,
                case=case,
                decision=row["decision"],
                origin=ref["origin"],
                chain=ref["chain"],
                read=row["A"],
                actions=row["actions"],
                reached=row["reached"],
                refusal=row["B"]["meta"]["body"]["rejection_count"],
            )
            matched.add((name, case))
    existing = {
        (p.parent.parent.name, p.parent.name)
        for p in LEARN.glob("scheduled-*/*/admitted.json")
        if seconds(read_v1(p)["binding"]["known_at"]) < END
    }
    require(matched == existing and len(matched) == len(links) == len(memory["cases"]), "INVENTORY")
    return events, links


def build(args):
    def load(n, pin):
        (path,) = args.archive.glob(f"Schritt-{n}-*.json")
        return read(json.loads(path.read_bytes()), pin)

    ref = load(28, args.trusted_reference)
    cycle = load(27, ref["source"])
    paper = load(26, cycle["source"])
    shadow = load(25, paper["source"])
    lock = load(24, paper["lock"])
    memory = load(12, "f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded")
    intake = load(22, "fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7")
    require(
        memory["plan_id"] == lock["plan"]
        and shadow["source"] == paper["lock"]
        and cycle["feedback"] == intake["feedback"]
        and intake["receipts"] == cycle["counts"]["readbacks"]
        and ref["reference_change"] is None,
        "HISTORY",
    )
    sources = receiver(
        github(args.runs, args.trusted_runs), {s["session"]: s for s in shadow["sessions"]}
    )
    sources["receipts"], links = learning(memory, cycle, sources["jobs"])
    report = daily.prepare(DAYS, sealed(sources), trusted=digest(sources))
    require(
        sources["max_age"] == 3600
        and sources["duration"] == 7200
        and len(shadow["sessions"]) == ref["missing"]
        and len(links) == cycle["counts"]["cases"]
        and ref["registered_pairs"] == 0
        and cycle["independent_confirmation"] is None,
        "SCOPE",
    )
    for session, account in zip(cycle["sessions"], paper["sessions"], strict=True):
        require(
            session["session"] == account["session"]
            and session["economic"] == account["effect"]
            and (
                session["economic"]["delta"] is None
                or account["accounts"]["baseline"]["net"] == account["accounts"]["original"]["net"]
            ),
            "EFFECT",
        )
    return sealed(
        dict(
            schema="double_play_daily_history.v1",
            artifacts=artifacts(args.archive),
            sources=sources,
            report=report,
            github=args.trusted_runs,
            reference=args.trusted_reference,
            retrospective=dict(
                plan=lock["plan"],
                counts=cycle["counts"],
                sessions=[
                    dict(
                        session=x["session"],
                        currency=x["currency"],
                        first=x["first_path_difference"],
                        economic=x["economic"],
                        recipient=x["recipient"],
                    )
                    for x in cycle["sessions"]
                ],
                pending=ref["status"],
                links=links,
                independent=cycle["independent_confirmation"],
                scored=intake["scored"],
            ),
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def artifacts(archive):
    result = {}
    for step in range(6, 29):
        if step == 10:
            continue
        pattern = f"Schritt-{step:02d}-*" + (
            ".json.gz" if step in (7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23) else ".json"
        )
        (path,) = archive.glob(pattern)
        item = dict(file=path.name, sha256=sha256(path.read_bytes()).hexdigest())
        if step == 11:
            record = json.loads(path.read_bytes())
            from src.experiments.double_play_challenger_v1 import plans

            require(
                plans.digest(dict(prepared=record["prepared"], sealed_at_ns=record["sealed_at_ns"]))
                == record["seal_sha256"]
                == "9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8",
                "PLAN",
            )
            item.update(time=record["sealed_at_ns"] / 10**9, kind="Siegel")
        else:

            def git(*args):
                return subprocess.check_output(["git", "-C", str(archive), *args])

            commit, ts = git("log", "-1", "--format=%H %ct", "--", path.name).decode().split()
            require(
                git("rev-parse", commit + ":" + path.name) == git("hash-object", "--", path.name),
                "ARCHIVE",
            )
            item.update(time=int(ts), kind="Archivcommit", commit=commit)
        result[str(step)] = item
    return result


def clock(t):
    return utc(t)[:19].replace("T", " ") if t else "–"


def markdown(packet):
    b = packet["body"]
    report = b["report"]
    days = [p["body"] for p in report["body"]["days"]]
    day = days[-1]
    src = b["sources"]
    later = b["retrospective"]
    counts = later["counts"]
    cases = list(later["links"].values())
    (changed,) = [
        x
        for x in cases
        if x["read"] and x["read"]["previous"] and x["read"]["previous"]["choice_changed"]
    ]
    readout = changed["read"]
    old = readout["previous"]["without_last"]
    new = readout["read"]
    old_error = [
        x["read"]["previous"]["error_reduction"]
        for x in cases
        if x["read"]
        and x["read"]["previous"]
        and x["read"]["previous"]["error_reduction"] is not None
    ]
    require(
        b["reference"] == "f1d98e12a491759ea2abb05b5859145565c6f0ce443dd99efd15032bc51ed824"
        and b["github"] == "e7e36cfef0ce89a34cab9dcb91f4af3601de6d3a95623c5bf61efd27df077fdb",
        "HISTORICAL_COMMENTARY",
    )
    out = [
        daily.summary(report, trusted=report["sha256"]),
        "",
        "# PeakTrade · 16. Dezember 2026 · UTC",
        "",
        "Betrieb bis 24 Uhr, Auswertung am 17. Dezember. Die Abschnitte über die Modellwahl und die Kontovergleiche sind rückblickende Prüfungen.",
        "",
        "## 1 · Was kam an?",
        "",
        "| Tag | Planaufträge im Journal | Manuell | Lernfälle | Abschlüsse | davon nachgeholt | Ungeklärte Vorgänge am Tagesende |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for d in days:
        out.append(
            f"| {d['day']} | {d['scheduled']}/{d['expected']} | {d['manual']} | {d['received']} | {d['processed']} | {d['recovered']} | {len(d['unsettled'])} |"
        )
    out += [
        "",
        "Der ETH-Workflow hat täglich um 16:23 UTC seinen Solltermin. Er liefert den Impuls. Die lokale Abfrage wartet jeweils 60 Sekunden. Das Startfenster läuft ab GitHub-Erstellung für 3.600 Sekunden. Die Sitzung hat ab eigenem Beginn 7.200 Sekunden. Keine ETH-Strategiewahl wird übernommen.",
        "",
        "| Herkunft | Erstellung UTC | GitHub-Ende | Startfrist | Revision |",
        "|---|---|---|---|---|",
    ]
    for r in src["runs"]:
        link = (
            f"[GitHub {r['id']}](https://github.com/{journal.PROJECT}/actions/runs/{r['id']})"
            if r["origin"] == "schedule"
            else f"Manuell {r['id']}"
        )
        out.append(
            f"| {link} | {clock(r['created'])} | {clock(r['remote_end'])} | {clock(r['deadline'])} | `{r['revision'][:9]}` |"
        )
    out += [
        "",
        "[GitHub-Auszug](Schritt-29-GitHub-Laeufe-2026-12-14-bis-16.json) · [Empfängerjournal]("
        + str(ROOT / "jobs.sqlite")
        + ") · [Zustandswechsel]("
        + str(HOST / "log/host.log")
        + ")",
        "",
        "Die Uhrzeiten zeigen den letzten belegten Stand im Prüfzeitraum. Ein Startversuch ist noch kein Sitzungsbeginn. Ein Strich bedeutet fehlenden Beleg oder nicht anwendbar. Die Position bezeichnet den simulierten Bestand am Fensterende.",
        "",
        "| Lauf / Slot | Versuch UTC | Beginn UTC | letzte Quittung UTC | Ergebnis | Position | Fälle / offen | letzter technischer Abschluss UTC |",
        "|---|---|---|---|---|---|---:|---|",
    ]
    for row in day["slots"]:
        x = row["result"] or {}
        pos = x.get("positions")
        position = (
            "–"
            if pos is None
            else ", ".join(f"{v['side']} {v['quantity']} {v['symbol']}" for v in pos) or "flat"
        )
        label = row["session"].split("-")[1] + " / " + str(row["slot"])
        state = x.get("kind") or row["state"]
        if row["state"] == "RETURNED":
            state = f"[{state}]({ROOT / row['session'] / 'closeout.json'})"
        elif row["state"] == "BLOCKED":
            state += " " + row["reason"]
        out.append(
            f"| {label} | {clock(row['launch'])} | {clock(x.get('start'))} | {clock(row['last_ack'])} | {state} | {position} | {row['cases']} / {row['backlog']} | {clock(row['last_success'])} |"
        )
    interval = max(day["poll_intervals"], key=lambda w: w["elapsed"] or 0)
    missed = [
        r
        for r in src["runs"]
        if r["origin"] == "schedule"
        and not any(k.startswith(f"scheduled-{r['id']}-") for k in src["jobs"])
    ]
    require(
        len(missed) == 1
        and interval["block"]["at"]
        <= missed[0]["created"]
        < missed[0]["deadline"]
        <= interval["next_ok"]
        and len(day["missing"]) == 4
        and day["pending"] == 0
        and day["stages"]["feedback"]["blocked"] == 2
        and sum(d["recovered"] for d in days) == 42,
        "RECHECK",
    )
    out += [
        "",
        f"Der längste protokollierte Abstand am 16. Dezember reicht von {clock(interval['block']['at'])} ({interval['block']['reason']}) bis {clock(interval['next_ok'])} (POLL_OK). Das sind {interval['elapsed']:.3f} Sekunden. Das Startfenster des Tages liegt darin. Die Ursache des ausgebliebenen Empfangs bleibt offen. Der Host protokolliert Zustandswechsel. Eine durchgängige Ausfallzeit lässt sich daraus nicht berechnen.",
        "",
        "## 2 · Was wurde gelernt?",
        "",
        f"Die [Gegenprobe](Schritt-27-Folgeentscheidungen-2026-12-17.json) prüft den jüngsten bekannten Vorgänger. Bei {counts['paired']} vergleichbaren Schätzungen änderte sich der Wert {counts['estimate_changed']}-mal und die Wahl {counts['choice_changed']}-mal. Von {len(old_error)} später prüfbaren Fehlern wurden {sum(float(v) > 0 for v in old_error)} kleiner und {sum(float(v) < 0 for v in old_error)} größer.",
        "",
        f"Bei BTW wechselte die Schätzung von {old['estimate']} USD ({old['n']} Vorgänger, {old['action']}) auf {new['estimate']} USD ({new['n']} Vorgänger, {new['action']}). Gemessen wurden {readout['measured']} USD für Umkehr minus Schließen. Beim Weglassen jeweils eines Vorgängers reicht die neue Schätzung von {min(map(float, new['sensitivity'])):.8f} bis {max(map(float, new['sensitivity'])):.8f} USD. Die Richtung ist instabil. Das Kandidatenkonto pausierte bereits. Unabhängige Bestätigung fehlt.",
        "",
        "## 3 · Was hat sich geändert?",
        "",
        "Die Laufrevisionen stehen in der Tabelle. Der manuelle Lauf des 16. Dezember ersetzt keine planmäßige Lieferung. Für diese Frage ist kein Testwechsel belegt. Die [Wechselprüfung](Schritt-28-Testverweis-und-Rueckfall-2026-12-17.json) wartet auf einen registrierten Shadow-Beleg. Die technische Verarbeitung sagt nichts über eine dauerhafte Parameteränderung aus.",
        "",
        "## 4 · Wurde es genutzt?",
        "",
        f"[Messplan](Schritt-11-Messplan-2026-12-16.json) `{later['plan']}`. Die Offlineprüfung verbindet {counts['cases']} Entscheidungen mit {counts['readbacks']} Lesebelegen. {counts['refusals']} Wiederholungen von 20/50 wurden abgelehnt. Selbstlern-Meta hielt die Wiederholung geschlossen. Auch ohne den Hinweis blieb die nächste Wahl 30/50. Eine frühere Zustellung an laufende Dienste ist offen. Die Anzahl unquittierter Dienstübergaben ist unbekannt.",
        "",
        "| Sitzung | Empfänger | erste Kontoabweichung ab Index 0 | gelesener Nettowert | Basis → Kandidat |",
        "|---|---|---:|---:|---|",
    ]
    for session in later["sessions"]:
        row = next(
            x
            for x in cases
            if x["session"] == session["session"]
            and x["reached"]
            and x["actions"]["baseline"] != x["actions"]["candidate"]
        )
        out.append(
            f"| {session['session']} | {session['recipient']} | {session['first']} | {row['read']['read']['estimate']} {session['currency']} | {row['actions']['baseline']} → {row['actions']['candidate']} |"
        )
    out += [
        "",
        "## 5 · Hat es geholfen?",
        "",
        "In USDT fehlt der gemeinsame Endwert. In USD beträgt der historische Unterschied +0,56008065 gegenüber der Basis und dem wertgleichen Original. Die Gebührenersparnis von 0,91358065 USD übersteigt den Nachteil von 0,3535 USD vor Gebühren. [Kontobelege](Schritt-26-Paper-Kontovergleich-2026-12-17.json). Unabhängiger Nettoeffekt gegenüber beiden Ständen, Schutzqualität und gemeinsames Portfoliorisiko bleiben in beiden Währungen offen. Sechs Shadow-Abbrüche lieferten keine gültige Messung.",
        "",
        "## 6 · Was folgt?",
        "",
        "Aufgabe für den Empfängerbetrieb ist die Prüfung der vier fehlenden Aufträge anhand der lokalen Fehlerbelege. Das ursprüngliche Startfenster ist abgelaufen. Frühester neuer regulärer Impuls ist am 17. Dezember um 16:23 UTC. Er erfordert einen erfolgreichen Lauf und eine passende lokale Revision. Keine rückwirkenden Starts. Die Forschungsprüfung wartet auf eine neue Vorbindung vor Shadow 1. Unabhängige Prüfungen und ein möglicher Testwechsel bleiben nachgelagert.",
        "",
        "### Rückstand und Wiederaufnahme",
        "",
        "| Stufe | letzter Beleg UTC | Anzahl im Zeitraum | offene Arbeit |",
        "|---|---|---:|---|",
    ]
    for key, label, description in (
        ("trigger", "GitHub", "alle drei Impulse belegt"),
        ("dispatch", "Startversuche", "vier fehlende Planaufträge"),
        ("feedback", "Rückmeldungen einschließlich Abbruch", "zwei vor dem Start blockiert"),
        ("observation", "Bekannt gewordene Fälle", "fehlende Quellen separat prüfen"),
        ("research", "Technisch abgeschlossen", "0 bekannte Fälle ohne Abschluss"),
    ):
        item = day["stages"][key]
        out.append(f"| {label} | {clock(item['last'])} | {item['count']} | {description} |")
    out += [
        "",
        "Für Prozess, Rechner und Stromversorgung fehlen getrennte, lückenlose Betriebsbelege. Verfügbarkeit der Prozesse, tatsächliche Ausfallzeit und Wiederanlaufdauer bleiben unbekannt. Die 42 nachträglichen Forschungsabschlüsse sind keine Bestätigung der automatischen Wiederaufnahme.",
        "",
        "### Prüfpfad",
        "",
        "Die folgenden Zeitpunkte bezeichnen Archivierung oder Versiegelung. Sie ersetzen keine Betriebsquittungen. Die Schritte 00–05 sind Vorprüfungen ohne eigene tägliche Quittung. Schritt 10 ist über den Messplan und dessen Ursprungsauftrag gebunden. 27 und 28 wurden erst nach dem Stichtag archiviert.",
        "",
        "| Schritt | Beleg | Zeitpunkt UTC | Stand und offene Arbeit |",
        "|---|---|---|---|",
    ]
    notes = {
        6: "Drei Eröffnungen im Archiv. Keine aktuelle Einstiegsregel ableiten.",
        7: "4.272 Prüfpunkte, auf die beiden aufgezeichneten Sitzungen begrenzt.",
        8: "57 Seitenwechsel zugeordnet.",
        9: "59 Buchungen und 57 Episoden verbunden. Zwei Positionen am Fensterende offen.",
        11: "Plan versiegelt. Frische Registrierung für weitere Fälle erforderlich.",
        12: "57 Originale zugeordnet. 42 nachträgliche Verarbeitungsvorgänge.",
        13: "Ausstieg und Umkehr getrennt bewertet.",
        14: f"{later['scored']} Fälle mit bewertbarer Schätzung.",
        15: "Gemeinsamer Endwert bei UP fehlt.",
        16: "Robustheit und Kontrolle bleiben offen.",
        17: "Mechanismus geprüft, Wirtschaftlichkeit offen.",
        18: "Unabhängige Folgebeobachtung fehlt.",
        19: "Unabhängige Gefahrenreferenz fehlt.",
        20: "Gemeinsames synchrones Kapitalbuch fehlt.",
        21: "Lokale Zuordnung abgeschlossen. Dienstquittungen unbekannt.",
        22: "Keine automatische Weiterverarbeitung zugelassen.",
        23: "Keine freigegebene Änderung aus Meta abgeleitet.",
        24: "Neue Vorbindung erforderlich.",
        25: "Sechs Abbrüche. Neuer Shadow-1-Beleg fehlt.",
        26: "Keine registrierten Paare.",
        27: "Unabhängige Rückmeldung offen.",
        28: "Kein autorisierter Testwechsel.",
    }
    for step, v in b["artifacts"].items():
        out.append(
            f"| {step} | [{v['kind']}]({v['file']}) | {clock(v['time'])} | {notes[int(step)]} |"
        )
    out += [
        "",
        "### Ursprungsbelege der Lernfälle",
        "",
        "Die Aufnahme und der technische Abschluss sind getrennt verlinkt. Eine nachgeholte Berechnung zählt nur einmal.",
        "",
        "| Sitzung | Schließentscheidung | Aufnahme | Abschluss UTC | Herkunft |",
        "|---|---|---|---|---|",
    ]
    index = report["body"]["checkpoint"]["body"]["index"]
    for key in sorted(index, key=lambda k: index[k]["KNOWN"]["at"]):
        link = later["links"][key]
        name = link["session"]
        regular = LEARN / name / link["case"]
        work = (
            STATE / "scheduled-paper5-recovery-v1" / name.split("-")[1] / name / link["case"]
            if link["origin"] == "historical-recovery"
            else regular
        )
        done = work / "research/completed" / (key + ".json")
        out.append(
            f"| {name} | {link['decision']} | [Fall]({regular / 'admitted.json'}) | [{clock(index[key]['COMPLETED']['at'])}]({done}) | {link['origin']} |"
        )
    out += [
        "",
        f"[Einzelbelege und Prüfstände](Schritt-29-Tagesbericht-2026-12-16.json) · Inhaltsdigest `{packet['sha256']}`",
    ]
    return "\n".join(out)


def snapshot_report(packet, *, trusted):
    """Repeatable six-question view for later, externally sealed UTC inventories."""
    snap = read(packet, trusted)
    data = snap["sources"]
    result = daily.prepare(snap["days"], sealed(data), trusted=digest(data))
    today = result["body"]["days"][-1]["body"]
    end = today["cutoff"]
    require(snap["authority"] == "NONE" and snap["training_allowed"] is False, "AUTHORITY")
    sections = {}
    for name in ("learning", "change", "usage", "effect", "next"):
        note = snap["notes"].get(name)
        if note is None:
            sections[name] = None
            continue
        require(
            set(note) == {"known", "source", "owner", "finding"}
            and daily.pin(note["source"])
            and daily.instant(note["known"])
            and note["known"] < end
            and all(isinstance(note[k], str) and note[k].strip() for k in ("owner", "finding")),
            "NOTE",
        )
        sections[name] = note
    require(set(snap["notes"]) <= set(sections), "PURPOSE")
    return sealed(
        dict(
            source=trusted, report=result, notes=sections, authority="NONE", training_allowed=False
        )
    )


def snapshot_markdown(packet):
    b = packet["body"]
    report = b["report"]
    d = report["body"]["days"][-1]["body"]
    out = [
        daily.summary(report, trusted=report["sha256"]),
        "",
        f"# PeakTrade · {d['day']} · UTC",
        "",
        "## 1 · Was kam an?",
        "",
        f"{d['received']} Eingänge, {d['processed']} Abschlüsse, davon {d['recovered']} nachgeholt. Letzter Abschluss {clock(d['last_success'])} UTC.",
        "",
        "| Sitzung | Herkunft | Startversuch | Quittung | Status | Fälle | Rückstand | Positionen |",
        "|---|---|---|---|---|---:|---:|---|",
    ]
    for row in d["slots"]:
        value = row["result"] or {}
        positions = value.get("positions")
        pos = (
            "offen zu prüfen"
            if positions is None
            else ", ".join(f"{v['side']} {v['quantity']} {v['symbol']}" for v in positions)
            or "flat"
        )
        out.append(
            f"| {row['session']} | {row['origin']} | {clock(row['launch'])} | {clock(row['last_ack'])} | {value.get('kind') or row['state']} | {row['cases']} | {row['backlog']} | {pos} |"
        )
    for i, (name, question) in enumerate(
        (
            ("learning", "Was wurde gelernt?"),
            ("change", "Was hat sich geändert?"),
            ("usage", "Wurde es genutzt?"),
            ("effect", "Hat es geholfen?"),
            ("next", "Was folgt?"),
        ),
        2,
    ):
        note = b["notes"][name]
        out.extend(["", f"## {i} · {question}", ""])
        out.append(
            f"{note['finding']} · {note['owner']} · Beleg `{note['source']}`"
            if note
            else "Offen. Kein zugeordneter Beleg vor dem Stichtag."
        )
    out.extend(
        ["", "[Tagesdaten](#tagesdaten)", "", "### Tagesdaten", "", f"Quellstand `{b['source']}`"]
    )
    return "\n".join(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("runs", type=Path, nargs="?")
    parser.add_argument("--trusted-runs")
    parser.add_argument("--trusted-reference")
    parser.add_argument("--trusted-snapshot")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    if args.trusted_snapshot:
        require(not (args.runs or args.trusted_reference or args.trusted_runs), "MODE")
        packet = snapshot_report(
            json.loads(args.archive.read_bytes()), trusted=args.trusted_snapshot
        )
        render = snapshot_markdown
    else:
        require(args.runs and args.trusted_reference and args.trusted_runs, "MODE")
        packet = build(args)
        render = markdown
    print(
        render(packet)
        if args.markdown
        else json.dumps(packet, sort_keys=True, allow_nan=False, separators=(",", ":"))
    )
