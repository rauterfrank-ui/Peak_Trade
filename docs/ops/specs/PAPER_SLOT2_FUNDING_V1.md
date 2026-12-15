---
docs_token: DOCS_TOKEN_PAPER_SLOT2_FUNDING_V1
status: paper2_funding_websocket_offline
authority: NONE
runtime_authorization_effect: NONE
---

# Paper Slot 2 · Funding vor dem Start und während der Sitzung

## Funding im geplanten Lauf ab dem lokalen Stand vom 15.12.2026

Paper 2 verwendet einen gültigen WebSocket-Satz vor dem Start, bei der ersten Marktaufnahme und bei laufenden Entscheidungen. REST bleibt der Rückfall. Die Abrechnung nutzt die Historie.
Die [Regeln für die vier Slots](../runbooks/SCHEDULED_TEST_SLOTS_V1.md)
beschreiben Zeitgrenzen, Originalbelege und die Prüfung. Dieser Quellstand
erteilt keine Betriebsfreigabe. Frühere Angaben zum Vorrang der GETs oder
zur rein beobachtenden Rolle des Funding-Kanals gelten für den jeweiligen
damaligen Stand.

## Bisheriger Entwicklungsstand

**Phase 3C, Offline-Stand vom 15.12.2026.** Ausgangsstand für 3C ist Main
`f66d35b5445dbc75df947aa33b17b139e85dff25` mit den Phasen 3A und 3B.
Diese Spezifikation beschreibt
den umgesetzten Umfang und die offenen Arbeiten für `LANE_2` auf `PAPER_EXCHANGE`. Sie aktiviert keinen Dienst.
Verbindlich bleiben die vorhandenen Owner im [Master Runbook](../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md)
und die [Betriebsgrenzen](OPERATING_MODE_LEARNING_BOUNDARIES_V1.md).

**Zuordnung.** Der öffentliche Funding-WebSocket gehört ausschließlich
zu Paper 2. Er liefert Hinweise zur Aktualität. Die Zulassung benötigt
weiterhin den belegten GET. Für den Kontoeffekt zählt der realisierte
Satz zur Fälligkeit. Die genaue Zuordnung steht in Phase 3C.

## Umgesetzt in Phase 3A

Die [Vorbereitung](../../../scripts/ops/prepare_ranked_paper_entry_v1.py)
nutzt den [eigenen Leser für Paper 2](../../../scripts/ops/slot2_paper_preparation_v1.py)
nur beim unabhängigen Einzelstarter mit globaler N5-Auswahl und periodischem
Funding. Lieferkontrakte, ältere Einstiegsprofile und die anderen vier Slots
behalten ihre bisherigen Pfade. Das Instrument kommt aus der geprüften Auswahl.

1. Vor dem Anlegen des Einstiegsordners werden fremde Scheduler-Sitzungsnamen
   abgewiesen. Unter der Vorbereitungssperre erhält jeder Versuch einen eigenen Ordner
   und die Kennung `<Sitzung>:slot2-v1-opening-<Zeit>`. Der erste GET prüft
   Instrument, Methode, Rate, Grenzen, Periode, Originalbytes und beide Uhren.
   Nur ein zulässiger Satz führt zu den übrigen zwölf Abrufen desselben Pakets.
2. Ist ausschließlich das Alter des Börsenstands bei dieser ersten Prüfung
   ungültig, bleiben die Originalantwort, `receipts.json` und
   `funding-rejected.json` erhalten. Nur dann kommt ein zweiter Versuch
   infrage. Läuft ein anfangs gültiges Paket beim Sammeln ab, endet die
   Vorbereitung. Unvollständige Versuche dürfen bei erneutem Aufruf derselben
   Sitzung kein neues Abrufbudget eröffnen. Bereits gebundene Profile folgen
   dem bestehenden Rücklesepfad.
3. Der [Scheduler-Prüfer](../../../scripts/ops/scheduled_test_slots_v1/slot2_window.py)
   liest die ursprüngliche absolute Frist direkt aus dem lokalen Auftragsjournal
   im Lesemodus. Er verlangt den eigenen Auftrag in `PREPARING`, dessen Revision,
   Konfiguration und gültiges Startfenster. Er überprüft den Betreiberstopp
   und den Kill Switch. Vor und nach mindestens zwei Sekunden Wartezeit müssen
   N5-Zulassung, Startfenster und Abrufbudget weiter gelten.
4. Ein Zusatzabruf erfordert die betriebliche Bestätigung, dass alle relevanten
   Funding-Abrufe über dieselbe ausgehende IP diesem Empfänger unterliegen.
   Dafür muss `PT_SLOT2_FUNDING_EXCLUSIVE_RECEIVER` exakt dem absoluten,
   aufgelösten Empfängerverzeichnis entsprechen. Diese Angabe ist eine
   Betreiberbestätigung, kein technischer Nachweis über fremde Netzteilnehmer.
   Sie wurde ausschließlich im Offline-Test gesetzt. Ohne Bestätigung, bei
   manueller Vorbereitung oder bei konkurrierender Belegung entfällt die
   Wiederholung. Der Scheduler prüft nur auf einen Budgetkonflikt für die
   native Instrument-ID in aktiven, ungeklärten und gerade beendeten Aufträgen.
   Er übergibt keine fremden Marktdaten oder Kontobelege an Paper 2.
5. Die Marktbindung prüft das vollständige Paket. Vor Eröffnung, Speicherung
   von Cap24 und Veröffentlichung des Profils werden Originale und Abrufkennungen
   zurückgelesen sowie Auswahl, Frist und beide Funding-Alter erneut geprüft.
   Bei spätem Abbruch können bereits lokale Teilbelege vorliegen. Ohne
   veröffentlichtes Profil erfolgt keine Übergabe. Das Startpaket 0 bleibt
   eigenständig. Die einmalige Auswahl an der Prozessgrenze ist in Phase 3B beschrieben.

Im [Offline-Test](../../../tests/ops/test_slot2_paper_preparation_v1.py)
führte ein frischer Erstabruf zu 13 GETs. Ein alter Erstabruf mit zulässigem,
frischem Zweitversuch benötigte 1 + 13 GETs und genau ein Eröffnungskonto.
Zwei alte Sätze erzeugten zwei einzelne Belege und kein Konto. Beim Replay
der unten beschriebenen ACT-Antwort erkannte die Vorprüfung bereits am ersten
GET den Altersfehler. Für den temporären Versuch wurde nur die Abrufkennung
neu zugeordnet. Die archivierten Antwortbytes blieben unverändert. Ob damals
ein zweiter Abruf frisch gewesen wäre, ist unbekannt.

## Umgesetzt in Phase 3B

Die [Startauswahl für Paper 2](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_initial_funding_v1.py)
gilt für neu vorbereitete, eigenständige Sitzungen mit periodischem Funding.
Ältere Profile behalten ihr damaliges Verfahren. Es gibt keine nachträgliche
Ergänzung eines alten Kontos. Die Zuordnung von N5 bleibt maßgeblich.

**Vorbereitung.** Der Verweis auf die Kontoeröffnung und das Cap24-Ergebnis
enthalten unter `slot2_prepared_funding_v1` denselben Konto-Digest und denselben
SHA-256-Wert des Empfangsprotokolls. Dieses Protokoll bindet die Originalbytes
aller 13 Antworten des erfolgreichen Versuchs. Die Rückleseprüfung prüft
zusätzlich die Mark-Quelle gegen Cap24 und die FX-Quelle gegen das Konto.
Sie bindet Sitzung, Instrument und Auswahl an die ursprünglichen Belege.
Ein abgewiesener Versuch kann keine Startquelle sein.

**Aufnahme 0.** Der [Paper-Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py)
beschafft weiterhin das vollständige Startpaket. Für den Vergleich gelten
die Zeitgrenzen aus Abschnitt 5.

| Ausgangslage | Wirkung |
|---|---|
| Der Start-GET ist gültig, auch bei einem älteren Börsenzeitstempel. | Den Startwert verwenden. Der Vorbereitungswert darf inzwischen abgelaufen sein. |
| Beide Börsenzeitstempel stimmen überein, die Konditionen widersprechen sich. | Die Aufnahme sperren. |
| Der Startwert war schon beim Empfang älter als 180 s. | Nur den früher empfangenen, beim Handelsentscheid weiterhin gültigen Vorbereitungswert mit neuerem Börsenzeitstempel und vollständig gleichen Konditionen zulassen. |
| Der Startwert lief erst bei der Zusammenstellung ab, ein Abruf ist unbewiesen oder eine Zuordnung ist unklar. | Keine Übernahme. Der Betreiberpfad für ungeklärte Starts bleibt bestehen. |

Nur der aktuelle Funding-Satz kann ersetzt werden. Die anderen zwölf Quellen
stammen aus Aufnahme 0. Die Bewertung des Eröffnungskontos behält ihren
ursprünglichen FX-Bezug. Vor Karte, Entscheidung und simuliertem Fill prüft
der Treiber die verwendete Rate erneut gegen beide Altersgrenzen und die
Fälligkeit. Die Auswahl ist mit der ersten Prüfung verbraucht. Im Speicher
für Folgeabrufe steht ausschließlich die tatsächliche Antwort der Sitzung.
Der Vorbereitungswert wird weder als laufender Cache noch als realisierter
Abrechnungssatz verwendet.

**Rücklesen und Lernen.** `paper-profile.json` enthält unter
`slot2_initial_funding_v1` den Bezug zur Vorbereitung, den Digest des
Startprotokolls, den ursprünglichen GET und die tatsächlich verwendeten
Hashes. Bei Ersatz belegt `funding_selection` beide Abrufe. Karte und
`initial-result.json` erhalten denselben Entscheidungsbeleg einschließlich
`slot2_initial_funding_digest`. Die unveränderten Startantworten liegen
weiterhin in `<S>-inputs`. Die Wiederaufnahme und der
[Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py) spielen die
Auswahl am ursprünglichen Beobachtungszeitpunkt erneut durch. Das gilt auch
für die Abschlussprüfung vor der Lernübergabe. Eine Abweichung sperrt diesen
Nachweis. Die Zulassung von A und B und ihre Lernfenster bleiben unverändert.

Der [Offline-Test](../../../tests/ops/test_slot2_paper_initial_funding_v1.py)
verfolgt den Ersatz bis zur Instrumentenkarte und zur simulierten Buchung,
einschließlich einer Unterbrechung vor dem Fill-Beleg und anschließender
Wiederaufnahme. Er prüft die Trennung von Eingangs- und Verwendungshash,
die zwölf übrigen Quellen und die Abweisung manipulierter Belege. Ein
regulärer Betrieb auf dem Empfänger ist damit noch nicht nachgewiesen.

## Phase 3C · Öffentlicher Funding-WebSocket ausschließlich für Paper 2

**Geltung.** Der [WebSocket-Leser](../../../scripts/ops/slot2_funding_ws_v1.py)
gehört ausschließlich zur geplanten Einzelsitzung `scheduled-<Run-ID>-s2`
des lokalen Standardempfängers. Er verwendet wss://wseea.okx.com/ws/v5/public
mit genau einem Abo für `funding-rate` und die von N5 gewählte native ID.
Keine Anmeldung, kein privater Kanal, keine Orders. Keine Verbindung zu
Shadow 1 oder 4, Paper 5 oder Testnet 3. Keine feste Instrumentenliste.
Der Dienst liest das Auftragsjournal ausschließlich zur Zuordnung.
Die Prüfung des Zusatzbudgets verbleibt beim vorhandenen Scheduler-Prüfer.

### Kausale Kette

1. **Auftrag.** Der Empfänger prüft GitHub-Lauf, Revision, Zeitfenster und
   N5-Zuordnung. Der Leser bindet Sitzung, `PAPER_EXCHANGE`, `LANE_2`,
   Auswahl, Instrument und Profil an dieselbe Journalzeile. Ein Auswahlwechsel
   erzeugt keine automatische Umbuchung. Lieferkontrakte bleiben außerhalb.
2. **Vorbereitung.** Zuerst gilt der reguläre GET. Nur nach einem isolierten
   Altersfehler und bestätigtem Zusatzbudget öffnet `Slot2Opening.collect`
   in `PREPARING` eine Verbindung der Phase `prepare`. Ohne Bestätigung
   endet dieser Versuch vor Abo und Wiederholung. Eine dynamische IP ist
   zulässig. Die Exklusivität des ausgehenden Zugangs bleibt vor Ort ungeklärt.
   Ein Passwort oder eine feste IP belegt diese Exklusivität nicht.
3. **Zeitpunkt der Wiederholung.** Mindestens zwei Sekunden abwarten.
   Ein gültiger neuer Hinweis kann die Wartezeit danach beenden. Ist nur
   ein überalterter Stand bekannt, wartet der Leser in Schritten bis zwei
   Sekunden auf eine Aktualisierung, mit einem lokalen Wartebudget von
   insgesamt 90 Sekunden. Dabei prüft er die ursprünglichen Grenzen erneut.
   Bei fehlendem Signal, Verbindungsfehler oder ausgeschöpfter Wartezeit
   bleibt der zeitgesteuerte Versuch möglich. Ein Stopp, abgelaufene
   Zulassung oder belegtes Budget sperrt ihn. Vor dem zweiten GET schließt
   das Abo. Die endgültige Prüfung bleibt beim GET. Kein dritter Versuch.
4. **Sitzung.** Nur mit dem gebundenen Profil aus 3B öffnet der
   [Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) in `STARTING`
   für `run` oder `resume` jeweils eine neue Verbindung. Das gilt auch
   ohne Freigabe des Zusatzabrufs. Die bisherigen Leser entscheiden über
   Aufnahme 0 und die folgenden Abrufe. `ObservedReader.choose` vergleicht
   den letzten rechtzeitig bekannten Hinweis mit dem tatsächlich empfangenen
   GET. Ein neuerer Hinweis bleibt für einen späteren Abruf vorgemerkt.
   Ein Ausfall beendet die Beobachtung dieser Generation. Der normale
   GET-Pfad läuft weiter. Keine Wiederverwendung einer alten Verbindung.
5. **Verbrauch.** Die Instrumentenkarte und der simulierte Fill behalten
   ihre eigenen Fristen. Bei Fälligkeit gilt ausschließlich Abschnitt 6.
   Erst nach Buchung und Rücklesen für die bisherige Position kommt die
   Umkehr infrage. Der Empfänger prüft den Abschluss und die Startauswahl
   vor der getrennten Lernzulassung gemäß Abschnitt 7.

### Semantische Kette und Rücklesen

| Beleg oder Feld | Bedeutung und Grenze |
|---|---|
| `scope`, `generation` | Schema `paper2.funding_hint.v1`, Run-ID, Revision, N5-Übergang, Auswahl-ID und Digest, Konfigurationsdigest, Sitzung, Phase, Lane, Oberfläche, 7.200 s, native und kanonische ID, Typ, Quote, Settlement, Endpunkt und Kanal. Jede Verbindung erhält eine eigene Generation mit `authority=NONE`. |
| `subscription.json` | Abo-Rohtext, OKX-Verbindung, Empfangszeit und Scope. Erst die passende Bestätigung für Kanal, Instrument und Generation öffnet den Eingang. |
| `event-<ts>.json` | Rohtext und Hashbezug zum Abo. `ts` und Periodengrenzen in Unix-ms, `received_ns` als lokale Unix-ns. `known_ns` im Verweis bezeichnet die Kenntnis nach dem Rücklesen. Höchstens 180 s ab Börsenzeit und 15 s ab Empfang, stets vor Fälligkeit. Ein Duplikat erneuert keine Frist. Widerspruch bei gleichem Zeitstempel beendet die Beobachtung. |
| `slot2-retry.json` | Im zweiten Vorbereitungsordner. Verknüpft Ablehnungsbeleg, Entscheidung, gegebenenfalls Hinweis und geplante GET-ID. `FRESH_WS_HINT` oder `TIMER_FALLBACK` erklärt den Anlass. Erst `receipts.json` mit derselben ID und den Originalbytes belegt den Abruf. |
| `comparison-<ts>.json` | `current` identifiziert den aktuellen GET, `selected_get` den vom Leser gewählten GET. `CAUGHT_UP` bedeutet ausschließlich GET-Zeitstempel ≥ Push-Zeitstempel. `GET_BEHIND` bedeutet älter. Beides sagt nichts über Ratengleichheit, Marktzulassung, Fill oder Gewinn aus. |
| `end.json` | Abschluss der Beobachtung mit höchstem Zeitstempel und gegebenenfalls Fehlerklasse. Ein fehlender Abschluss bleibt ungeklärt. Daraus folgt keine Freigabe. |

Die WebSocket-Belege liegen neben der Sitzung unter `<S>-funding-ws`
in einem eigenen Unterordner je Generation. Vor Zuordnung des Hinweises werden Abo, Ereignis, SHA-256,
Generation, Instrument und Zeitpunkt zurückgeprüft. Der Vergleich wird
außerhalb des Handelspfads geschrieben. Es wird nur der jüngste Hinweis
vorgemerkt. Fehlende Vergleiche bleiben offen. Die WebSocket-Dateien sind
Diagnosebelege und gehören weder in die Bilanz noch in das Lernarchiv.
Eine Meldung mit `settFundingRate` oder `settState` genügt nie als
Realisierungsnachweis. Ein Push löst keinen zusätzlichen Poll, Fill,
Positionswechsel oder Lernlauf aus.

**Abnahme.** Die [Offline-Prüfung](../../../tests/ops/test_slot2_funding_ws_v1.py)
deckt getrennte Aufträge, verspätete und widersprüchliche Nachrichten,
Manipulation, Abbruch, Zeitablauf, GET-Auswahl und Wiederaufnahme ab.
Für Long und Short wurde ein fehlender Abrechnungssatz trotz Push mit
`FUNDING_WAIT` beantwortet. Erst der historische Satz führte zu
`FUNDING_BOOKED` und nach Rücklesen zur Umkehr. Eine offene Position
blieb bei der Lernvorprüfung ohne abgeschlossene Episode. Ein öffentlicher
EU-Formatabruf am 15.12.2026 bestätigte Abo und ein verarbeitbares Beispiel.
Das belegt weder die ständige Verfügbarkeit aller Felder noch einen
erfolgreichen Scheduler-Lauf oder einen Vorteil gegenüber dem bisherigen Pfad.

## 1. Was im untersuchten Lauf tatsächlich passiert ist

Am 14.12.2026 wies N5 dem Auftrag `scheduled-49335646858-s2` auf Revision
`7bd503af7151fc44303e1b415f9826b0d9dc31f6` den damaligen Rang 2,
`ACT-USDT-SWAP`, zu. Das Beispiel legt weder Instrument noch Rang fest.
Das Empfängerjournal enthält `PREPARING → BLOCKED` und `SLOT_2_EXIT_2`.
Der Starter hat seinen genauen Fehlertext dort nicht gespeichert.

Für das Offline-Replay wurden die 13 Originalantworten der einzigen
Vorbereitungsaufnahme gegen Pfade, Abrufkennungen und SHA-256 geprüft.
Der OKX-Zeitstempel betrug `1797265869507` ms, die Empfangszeit
`1797266169.085038` s seit Unix-Epoche. Die Antwort war beim Empfang
299,578038 s alt. Die Marktbindung verwarf sie am letzten Empfang des Pakets,
in der Mitte des möglichen Prüfintervalls und am journalisierten Fehlerzeitpunkt
mit `ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID`. Das belegt einen hinreichenden
Ablehnungsgrund. Der exakte historische Aufrufzeitpunkt ist unbekannt.

Es gab keinen früheren gültigen Beleg, kein Eröffnungskonto, kein gebundenes
Startprofil und keine Sitzung. Eine Übergabe aus der Vorbereitung allein
könnte diesen Fehler nicht lösen. Dieser Auftrag belegt den Scheduler-Slot
nicht mehr. A und B melden `NO_CONFIRMED_RETURN`.

**Grenzprobe mit synthetischem Zeitstempel im Speicher.** Bei sonst identischen
Nutzdaten und dazu passender Prüfsumme ließ die direkte Marktbindung ein
Empfangsalter von knapp 180 s zu. Am Ende des Prüfintervalls war derselbe
Börsenstand bereits 183,0061 s alt. Ein Empfangsalter knapp über 180 s
wurde abgewiesen. Die Probe betraf die Marktbindung, nicht einen Fill.
Die Originale blieben unverändert.

## 2. Historischer Ausgangspunkt und Ziel der Erweiterung

| Schritt | Vor 3A auf `0bafc5cb5` | Ziel für Paper 2, Umsetzungsstand siehe 3A bis 3C |
|---|---|---|
| Auftrag und Auswahl | [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py) und [Einzelstarter](../../../scripts/ops/slot2_paper_v1.py) prüfen Revision, Sitzung, N5-Auswahl, Budget und Instrument. | Nach gültiger Auswahl den Kontrakttyp und den lokalen Funding-Kontext festlegen. Der Funding-Leser kann kein Instrument auswählen oder ersetzen. |
| Vorbereitung | [Bindungsproducer](../../../scripts/ops/prepare_ranked_paper_entry_v1.py) prüft die Aufnahme vor Eröffnungskonto, Reconciliation, Cap24 und `slot-gebunden.json`. | Funding vorprüfen. Erst bei zulässigem Stand das vollständige Marktbild fertigstellen. Konto und Cap24 weiterhin ausschließlich im bisherigen Pfad erzeugen. |
| Start | [Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) beginnt die Sitzungsuhr vor Aufnahme 0. Der Slot-2-Leser startet leer. | Den geprüften Vorbereitungsbeleg einmalig an Aufnahme 0 binden. Der Start benötigt immer eine eigene vollständige Aufnahme. |
| Flat und belegt | [Marktbindung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py) und [Instrumentenkarte](../../../src/ops/instrument_card_stream_v1.py) prüfen Quellen. [Ersteinstieg](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py) und [Umkehr](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_reversal_v1.py) berechnen Kosten. | Dieselben Altersgrenzen für direktes und ersatzweise ausgewähltes Funding bis zur Verwendung erneut prüfen. Keine Änderung an Dynamic Scope, Double Play, N1 oder ihrer Reihenfolge. |
| Fälligkeit | [Fortsetzung und Accounting](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) prüfen und buchen fällige Ereignisse. | Abrechnungsbelege strikt getrennt von der laufenden Ratenbeobachtung halten. Der neue Leser erhält keine Buchungsrechte. |
| Abschluss | Der Empfänger prüft Profil, ursprüngliches Fenster und Abschluss. Die [Lernvorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py) liest die Archive erneut. | Vor Wiederaufnahme und Abschluss die neue Belegkette zur damaligen Kenntniszeit rekonstruieren. Bestehende Lernzulassungen bleiben maßgeblich. |

Der [geschützte Slot-2-Stand](../runbooks/UP_PAPER_MEASUREMENT_V1.md)
und der [Owner-Prüfer](../../../scripts/ci/check_learning_owner_coverage.py)
binden Einzelstarter, bestehenden Funding-Leser und Referenztest. Der Entwurf
sieht eine eigenständige Erweiterung an den dafür zu prüfenden Schnittstellen
von Vorbereitung und Treiber vor. Keine Änderung der eingefrorenen Quellen,
des Referenztags oder der Schutzregeln. Ein späterer Anschluss an gemeinsam
genutzte Owner erfordert deren reguläre Prüfung und Freigabe.

## 3. Identität und Grenzen der Versorgung

1. **Geltung.** Nur die unabhängige, ranggebundene Paper-2-Sitzung aus dem
   [N5-Quellenvertrag](../../../src/ops/ranked_slot_run_source_v1.py) ist zulässig.
   Die Identität umfasst Oberfläche, Lane, Sitzung, Quellrevision, N5-Generation,
   Auswahl-ID und -Digest, kanonische und native Instrument-ID, Instrumenttyp,
   Quote- und Abrechnungswährung. Bei Scheduler-Aufträgen kommt die Run-ID hinzu.
   Vor Cap24 gilt die überprüfte Auswahl. Erst nach erfolgreicher Bindung darf
   ihr Cap24-Digest im Startprofil ergänzt und zurückgelesen werden.
2. **Kontrakt.** Für lineare Swaps und X-Perps mit periodischem Funding werden
   aktuelle Rate und Historie geprüft. Ein bestätigter Lieferkontrakt ohne
   periodisches Funding nutzt seinen Verfall und benötigt keinen Funding-Kanal.
   `FUTURES` allein genügt zur Unterscheidung nicht. Bei fehlender oder
   widersprüchlicher Identität sperren. Fehlende Daten sind kein Nullsatz.
3. **Trennung.** Eigene Verbindung, Verbindungskennung, Generation,
   Arbeitsspeicher, Abrufbudget, Sperre und unveränderliche Belege je Sitzung.
   Auch bei identischem Instrument kein Zugriff auf fremde Quellen, Konten,
   Warteschlangen, Wiederanlaufdaten oder Testnet-Verbindungen. Ein Abbruch
   beendet nur die eigene Verbindung. Beim Bindungswechsel alte Generation
   schließen, verspätete Nachrichten verwerfen und neue Zulassung verlangen.
4. **Prozessgrenze.** Vorbereitung und Start laufen in getrennten Prozessen.
   Die Vorbereitung beendet ihren Leser vor Rückgabe. Der Start öffnet eine
   eigene Generation. Nur der versiegelte Beleg darf die Prozessgrenze passieren.
   Keine Übernahme einer offenen Verbindung, fremder Zustände oder einer
   stillschweigend verlängerten Gültigkeit.

## 4. Datenvertrag für einen einzelnen Beleg

Die folgenden Feldgruppen beschreiben den Entwurf. Die JSON-Formate der
bestehenden Owner bleiben unverändert. Eine spätere Erweiterung braucht
eine eigene Versionskennung im gebundenen Profil.

| Gruppe | Pflichtinhalt und Semantik |
|---|---|
| Bezug | Identität aus Abschnitt 3, Phase, Versuchsnummer, Aufnahme-ID und eindeutige Quellkennung. Ab Start Verweis auf Profil und Konto, bei Buchung zusätzlich auf Episode und Position. |
| Herkunft | REST-Pfad und konkrete Query oder WebSocket-Kanal, Abo-Bestätigung, Verbindungs- und Nachrichtengeneration. Öffentliche Daten ohne Authentifizierung. Originalbytes, SHA-256, Transportergebnis und quellengebundener Dateipfad. |
| Zeit | OKX-`ts` als ganzzahlige Unix-Millisekunden der Datenrückgabe, UTC-Empfang mit Originalpräzision, Zeitpunkt der vollständigen Verfügbarkeit, Beobachtung und Verwendung getrennt. Monotone Zeit nur für lokale Laufzeitbudgets. |
| Konditionen | `instId`, `instType`, `method`, `prevFundingTime`, `fundingTime`, `nextFundingTime`, `fundingRate`, `minFundingRate`, `maxFundingRate`. Zeiten in Unix-ms, Raten als endliche dezimale Bruchteile pro Periode. Originalwerte erhalten. |
| Auswahl | Aktueller GET und gegebenenfalls Kandidat mit beiden Originalreferenzen, Grund, tatsächlich verwendeter Hash, Fristen, Prüfzeit und Ergebnis. Die Mark-Referenz des aktuellen Abrufs muss zur selben Aufnahme gehören. |
| Abrechnung | Eigene Referenzen für Historie, `realizedRate`, Fälligkeit, bestätigte Mark-Kerze, vor Fälligkeit gebundene Position, Kontraktgröße, Währung, Buchungs-ID und rückgelesenen Kontodigest. |

Für den öffentlichen OKX-EU-Kanal [funding-rate](https://my.okx.com/docs-v5/en/#public-data-websocket-funding-rate-channel)
gibt OKX 30 bis 90 Sekunden zwischen Meldungen an. Der Kanal ist
ein Hinweis auf einen neuen Stand. Eine Push-Nachricht lässt sich im
[heutigen GET-Vertrag](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py)
nicht als HTTP-Antwort ausgeben. Die [aktuelle Rate](https://my.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate)
und die [Historie](https://my.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate-history)
haben unterschiedliche Aufgaben. Der archivierte GET enthielt `prevFundingTime`.
Die geprüfte EU-Dokumentation garantiert dieses Feld nicht. Fehlt es im
verbindlichen GET, bleibt die Periodenzuordnung offen. Keine Rekonstruktion
durch Subtraktion eines vermuteten Intervalls.

## 5. Zeitvertrag und Entscheidung

Im heutigen direkten Pfad prüft die Marktbindung das Alter von OKX-`ts`
**beim Empfang** gegen 180 s. Die Transportprüfung vergleicht den Empfang
mit der Beobachtung gegen 15 s. Bei einer Ersatzauswahl begrenzt
[FundingSelection](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_funding_v1.py)
die Verwendung zusätzlich durch das frühere Ende beider Fristen.
Der [Kartenleser](../../../src/ops/instrument_card_stream_v1.py) prüft
die ursprünglichen Quellen erneut. Die 180 s laufen im direkten Pfad dabei
weiterhin nur bis zum Empfang. Die beiden Höchstalter dürfen im Zielpfad
nicht addiert werden.

**Ziel für einen zur Entscheidung verwendeten Satz.** Alle Zeitwerte für
den Vergleich verlustfrei auf dieselbe UTC-Einheit bringen. `E` ist OKX-`ts`,
`R` der tatsächliche Empfang, `K` die Verfügbarkeit des vollständigen Belegs,
`U` die konkrete Verwendung. Bei der Auswahl zweier Belege zählt die spätere
Verfügbarkeit beider Belege. Für den gewählten Satz gilt zusätzlich zu allen
bestehenden Prüfungen

```text
E ≤ R ≤ K ≤ U
U − R ≤ 15 s
U − E ≤ 180 s
prevFundingTime ≤ U < fundingTime < nextFundingTime
```

Die Altersgrenzen sind inklusiv. Die Fälligkeit ist exklusiv. Eine strengere
Grenze der Karte, des Orderbuchs, der Markdaten oder des Sitzungsfensters
bleibt wirksam. Zeitgrenzen vor Verwendung in Vorbereitung, Start, Karte,
Entscheidung und simuliertem Fill erneut prüfen. Keine Rückdatierung bei
Neustart. Das erneute Lesen desselben Belegs ändert weder E noch R.
Ein wirklich neuer GET hat einen eigenen Empfang, auch wenn OKX denselben
Zeitstempel meldet. E bleibt dann unverändert.

**Beispiel.** Ist E beim Empfang 175 s alt, bleiben höchstens 5 s bis
zum Ablauf. Ist E erst 30 s alt, bleiben höchstens 15 s ab Empfang.
Liegt die nächste Fälligkeit in 3 s, endet die Verwendung bereits davor.

### Vorbereitung und erster Abruf

1. **Vorprüfung.** Unter der bestehenden Vorbereitungssperre erst den
   öffentlichen Funding-GET für genau die gewählte Aufnahme holen. Er kann
   als erster Teil derselben vollständigen Aufnahme dienen. Im Erfolgsfall
   den GET genau einmal unter der ursprünglichen Capture-ID verwenden.
   Jeder Eingang behält seine eigene Empfangszeit. Die übrigen Quellen einschließlich Historie, FX, G17, C1,
   Buch und Mark vollständig prüfen.
2. **Begrenzte Wiederholung.** Bei einem isolierten Altersfehler ist höchstens
   ein zusätzlicher Versuch zulässig, nur während der Vorbereitung
   und vor den ersten Konto- oder Bindungsschreibvorgängen. Voraussetzung
   ist ein eindeutig isolierter Altersfehler bei sonst gültigen Funding-Daten.
   Dafür zunächst den GET, die Identität und die Konditionen prüfen.
   Erforderlich sind die Methode `current_period`, die gültige Periode
   und `minFundingRate ≤ min(0, fundingRate) ≤ max(0, fundingRate) ≤ maxFundingRate`.
   Zukunftszeiten, fehlende Zeitstempel, Rate außerhalb der Grenzen und
   Transportfehler sind keine isolierte Überalterung.
   Der Sammelfehler `ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID` alleine
   genügt nicht. Bei einem neuen passenden Push oder zum nächsten erlaubten
   Abrufzeitpunkt den GET wiederholen, stets innerhalb beider Budgets. Keine parallelen Versuche. Kein
   aktives Warten in einer Schleife. Jede Aufnahme erhält ein eigenes
   Verzeichnis. Den abgelehnten Versuch erhalten. Bereits geholte Teilpakete
   nicht kombinieren. Ist das Zeit- oder Abrufbudget unbekannt oder erschöpft,
   entfällt der Zusatzversuch.
3. **Fristen.** Vor Wiederholung und Übergabe die ursprüngliche N5-Zulassung,
   den STOP-Zustand und das [Startfenster des Auftrags](../../../scripts/ops/scheduled_test_slots_v1/journal.py)
   prüfen. In Phase 3A liest der vorbereitende Prozess die gespeicherte Frist. Die
   äußere Scheduler-Prüfung bleibt bestehen. Keinen
   neuen Auftrag erzeugen. Das lokale Abrufbudget muss auch konkurrierende
   Anfragen unter derselben IP für dasselbe Instrument berücksichtigen.
   Bei fehlender Koordination keine zusätzlichen Anfragen zulassen. Keine
   Weitergabe von Marktdaten zwischen Slots. Das ist bei belegter Position
   besonders wichtig. Der Treiber strebt dann nach erfolgreicher Aufnahme
   einen Abstand von 0,2 s zwischen Abrufstarts an. Bereits fünf vollständige
   Pakete je Sekunde erreichen rechnerisch die dokumentierte Obergrenze
   von zehn Abrufen je zwei Sekunden pro IP und Instrument für den
   [aktuellen Satz](https://my.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate).
   Ein Push darf dort keinen zusätzlichen parallelen GET auslösen.
4. **Übergabe.** Nach vollständiger Prüfung die Vorbereitungsquellen
   einschließlich GET, Mark, Empfangsprotokoll und Kontoeröffnung über ihre
   Hashes an den neuen Profilstand binden. Die historische Kennung
   `<Sitzung>-opening-<Zeit>` ist keine reguläre Poll-ID des Slot-2-Lesers.
   Die neue Kennung aus 3A trägt die ursprüngliche Sitzung.
   Keine Umbenennung alter Originale. Als Bindung nur den erfolgreichen,
   unveränderlichen Versuch zulassen.
5. **Start.** Eigene vollständige Aufnahme 0 einschließlich aktuellem GET.
   Ein gültiger Startbeleg hat beim Vergleich mit der Vorbereitung Vorrang.
   Ein Ersatz ist nur bei zeitlich zurückgesprungenem, bereits beim Empfang
   zu altem Startwert möglich. Der Start-GET muss sonst gültig, vollständig
   und eindeutig zugeordnet sein. Der Vorbereitungsbeleg muss früher empfangen,
   bei Eröffnung bereits bekannt und am Verwendungszeitpunkt weiterhin gültig
   sein. Sein OKX-Zeitstempel muss neuer sein. Instrument, Methode, alle drei
   Periodenzeiten, Rate und Grenzen müssen übereinstimmen. Fehlt ein Nachweis,
   entfällt der Ersatz. Mark, FX, Buch und alle anderen Startquellen bleiben
   aktuell. Die Eröffnungsbewertung behält ihren ursprünglichen FX-Bezug.
6. **Einmaligkeit.** Nur Aufnahme 0 darf die Vorbereitung als Kandidat
   prüfen. Keine Übernahme als laufender Cache. Ein Fehler vor dem Start
   führt bei gescheiterter Vorbereitung zu `BLOCKED`. Nach Übergang auf
   `STARTING` verbleibt ein ungeklärter Starterfehler in `UNCERTAIN`.
   Kein automatisches Freigeben oder Wiederholen eines ungeklärten Starts.

### Aufbewahrung und Rückleseregeln

| Ort relativ zum Sitzungsumfeld | Inhalt und zulässiger Leser |
|---|---|
| `opening-market-<Zeit>` im Vorbereitungsordner | Originale genau eines Vorbereitungsversuchs mit Empfangsprotokoll. Künftig pro Versuch ein Grund und eine unveränderliche Entscheidung über die Verwendbarkeit. |
| `slot-gebunden.json` im Vorbereitungsordner | Bindung an das geprüfte Eröffnungskonto und Cap24. Neue Profile binden den erfolgreichen Versuch über das versionierte Feld im Kontoverweis. |
| `<S>-inputs` neben der Sitzung und `initial-result.json` in der Sitzung | Unveränderte Startquellen und Ergebnis. Die Auswahlreferenz bindet bei Ersatz beide GETs und den tatsächlich verwendeten Hash. |
| Poll-Verzeichnis unter `public` in der Sitzung | Originale und Ergebnis oder Sperrgrund dieses Polls. Kein späteres Ausfüllen eines fehlenden historischen Werts. |
| `funding` in der Sitzung | Ausschließlich das heutige Buchungsjournal. Keine Vorprüfungen, WebSocket-Hinweise oder Wiederholungsversuche dort ablegen. |

`S` ist die geprüfte Sitzungs-ID. Der Vorbereitungsordner trägt diesen
Namen im separaten Verzeichnis `<S>-entry`. Neue Belege unter der zuständigen
Sperre unveränderlich veröffentlichen und unmittelbar zurücklesen. Ein
identischer erneuter Schreibversuch liefert denselben Beleg. Abweichender
Inhalt unter derselben Identität, fremde Pfade, Links, unerwartete
Generationen oder nicht abgeschlossene Schreibvorgänge sperren die
Übernahme. WebSocket-Beobachtungen bleiben gemäß Phase 3C außerhalb
des Konto- und Lernarchivs. Keine Erweiterung
der zulässigen Konto- oder Lernquellen allein durch Dateiexistenz.

### Laufende Sitzung

- Ein bestätigtes Abo erlaubt die Beobachtung. Ein Push mit passender Identität
  kann einen ausstehenden Prüfbedarf markieren. Mehrere Meldungen bündeln.
  Keine Erzeugung eines zusätzlichen Handelszyklus. Kein Warten auf einen
  Push vor jedem Mark. Bei Verbindungsverlust bleiben die ordentlichen
  GETs mit ihrer bisherigen Zulassung nutzbar. Neue Verbindung nur mit
  neuer Generation und erneuter Bestätigung.
- Der existierende Leser darf bei einem Rücksprung des OKX-Zeitstempels
  zwei tatsächliche Abrufe derselben Sitzung vergleichen. Er kann auch
  dann den früher empfangenen, zeitlich neueren Stand wählen, wenn der
  aktuelle GET für sich noch frisch wäre. Diese bestehende Poll-Regel
  bleibt getrennt vom einmaligen Startvergleich. Geänderte Konditionen
  verbieten den Ersatz. Bei gleichem OKX-Zeitstempel und widersprüchlichen
  verbindlichen Konditionen im Zielpfad sperren und den Konflikt belegen.
- Ein abgelaufener Stand erlaubt keinen neuen, davon abhängigen Fill.
  Der bisherige [Beobachtungspfad](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_scope_watch_v1.py)
  darf bei passender Lücke Mark und Index mit den erforderlichen Kerzen
  weiter auswerten. Er kann eine überholte Umkehr verwerfen. Er darf keine
  Umkehr freigeben, keinen simulierten Fill erzeugen und kein Kapital
  freigeben. Solange die Ausführung gesperrt ist, besteht keine Garantie,
  dass eine gewünschte Schutzaktion ausführbar ist.
- Das Budget bleibt 25 USDC. Das zweistündige Fenster beginnt im Treiber
  vor Aufnahme 0. Auch ein Wiederanlauf endet am ursprünglichen Fensterende.
  Die 1.800 Sekunden einer N5-Ersatzvormerkung begründen weder eine
  Funding-Frist noch einen Positionsausstieg.

## 6. Kosten, Buchung und Rücklesen

Die indikative Rate ist ein Eingabewert für die Entscheidung. Der
Kostenpuffer für den Einstieg verwendet die ungünstige Ratengrenze der
Seite und die jeweilige Preisbasis. Diese Reserve ist keine Belastung
des Kontos. Die Kontraktmenge bleibt in nativen Kontrakten.

Für jede Fälligkeit verarbeitet der vorhandene Accounting-Pfad die
davor gehaltene Position. Er benötigt den realisierten Satz der passenden
Historienzeile und den eindeutigen Schluss-Mark der bestätigten Minute
unmittelbar davor. Für einen linearen Kontrakt gilt in Quote-Währung

```text
Betrag = −Richtung × Kontrakte × Kontraktgröße × Schluss-Mark × realizedRate
Richtung(Long) = +1      Richtung(Short) = −1
```

Der Schluss-Mark ist die Paper-Modellreferenz. Die Kontobuchung einer
Börse ist damit nicht beobachtet. Ein expliziter Nullsatz ergibt ein
Ereignis mit Betrag null. Eine fehlende Rate bleibt offen. Ein unzulässiges
G17/C1-Paket kann bereits vor der Abrechnung abgewiesen werden.

Bei einem Periodenwechsel zuerst die offene Fälligkeit mit der ursprünglichen
Episode abgleichen. Nur belegte Fälligkeiten in zeitlicher Folge buchen.
Bei fehlenden Belegen oder unbestätigtem Zeitplan bleibt `FUNDING_WAIT`
maßgeblich. Eine unklare Lücke zwischen Fälligkeiten darf der neue Leser
nicht mit einem geschätzten Intervall schließen. Die bestehenden Prüfungen
von erstem und letztem Termin allein beweisen keine lückenlose Börsenhistorie.

Der Writer persistiert den Buchungsbeleg unter `funding` und prüft das
erneut gelesene Konto. Die Ereignis-ID aus Instrument und Fälligkeit in ms
gilt im jeweiligen Sitzungskonto. Eine übergreifende Deduplizierung allein
über diese ID ist unzulässig. Vor einer Umkehr im selben Paket verlangt
der Treiber eine bestätigte Abrechnung, einen strikt späteren Mark und
eine frische Karte mit aktualisiertem Budget. Funding erzeugt keinen Fill.

**Wiederaufnahme.** Unter der Treibersperre zuerst Profil, Auswahl,
Originalpfade, Hashes, Zeitbezug und bisherige Buchungen prüfen. Den
Startvergleich am ursprünglichen Beobachtungszeitpunkt reproduzieren.
Davon getrennt nur zulässige aktuelle Sitzungsabrufe aus `-inputs` und
`public` für den nächsten Poll rekonstruieren. Keine doppelte Buchung
bei Prozessabbruch zwischen Schreiben und Rücklesen. Bei fehlender Bindung
eines neuen Profils sperren. Alte Profile behalten ihr ursprüngliches
Verfahren. Die Wiederaufnahme nach einem Prozessabbruch belegt keine
Wiederherstellung nach Stromausfall.

## 7. Lernübergabe und Abnahme

Das [Learning Master Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
trennt die ursprüngliche Entscheidung, Ausführung und wirtschaftliche Wirkung.
Ein Funding-Ausfall ist ein Datenbefund. Er erzeugt keine Verlustepisode.
Erst eine bestätigte Rückmeldung mit prüfbarem Archiv und abgeschlossener
Episode kommt zur weiteren Prüfung. Der Nettoertrag in Quote ist der
realisierte Kurs-PnL plus vorzeichenbehaftetes Funding abzüglich Gebühren.
Slippage steckt bereits im Fillpreis.

- [A](../runbooks/ADMIT_SCHEDULED_LEARNING_V1.md) behält Entscheidung,
  Cursor, spätere Messung und den ursprünglichen Episodenhorizont. Kein
  späterer Satz darf in die ursprünglichen Eingaben gelangen. Unbekannte
  Kenntniszeit bleibt offen.
- [B](../runbooks/ADMIT_SLOT_ECONOMICS_V1.md) nutzt Paper 2 für die
  Kalibrierung. Buchungen, Kosten, simulierte Margin und Kapitalstunden
  bleiben getrennt. Weder eine Reserve noch eine WebSocket-Meldung erhöht
  den gemessenen Kontogewinn.
- Die Trennung folgt dem Learning Master Runbook §§ 3, 4, 18, 22 und 25.
  Die ursprüngliche Entscheidung bleibt an den damaligen DDO-Beleg
  gebunden. Messung, Attribution, LearningState, Optimierungsuniversum
  und GVEF-Rückkopplung behalten ihre bisherigen Zulassungen und Fenster.
  Der Funding-Kanal liefert weder einen Reality-Gap-Vergleich noch eine
  Modelländerung oder Apply-Freigabe.

| Offline-Abnahme für den künftigen Pfad | Erwartung |
|---|---|
| Fremde Lane, fremde Sitzung, anderes Instrument, neue N5-Generation oder manipulierte Originalbytes | Vor Nutzung ablehnen, auch bei identischem Preis oder gleicher Rate. |
| Verfallskontrakt ohne Funding und X-Perp mit Funding | Nur der erste verwendet die Verfallslogik. |
| Erster GET zu alt, nächster gültig, Gegenprobe mit zwei alten GETs | Ein vollständiges neues Paket und genau ein Eröffnungskonto oder gesperrte Vorbereitung ohne Konto. |
| 15 s und 180 s jeweils exakt sowie 1 ms darüber, auch beim Fill | Grenzwerte bestehen die jeweilige Altersprüfung. Überschreitung sperrt. Die Fälligkeit selbst sperrt den alten Satz. |
| Spätes Abo, Duplikat, Ausfall, alte Verbindung oder fehlende Periodenangabe | Kein künstlich neuer Empfang, kein Ersatz fehlender Pflichtfelder, kein Zugriff auf eine andere Sitzung. |
| Rücksprung bei Start und erneut bei Poll 1, geänderte Rate oder Periode | Vorbereitungsbeleg höchstens bei Aufnahme 0 und nur bei vollständiger Übereinstimmung. |
| Ausfall während einer Position, fehlender Satz, Nullsatz, zwei Fälligkeiten, Umkehr | Keine erfundene Buchung, je belegter Fälligkeit einmalige Zuordnung zur vorherigen Position, erst danach neue Entscheidung. |
| Abbruch vor und nach Belegschreiben, fehlende oder manipulierte Referenz beim Abschluss | Idempotenter Wiederanlauf oder gesperrte Weitergabe an A und B. Keine rückdatierte Kenntnis. |

Die [bestehenden Slot-2-Tests](../../../tests/ops/test_slot2_paper_v1.py)
und der [Test zur Umkehr nach Abrechnung](../../../tests/ops/test_slot2_paper_funding_switch.py)
sichern den Ausgangsstand. Offen bleiben die Bestätigung der Netzbelegung
und der Nachweis im regulären Betrieb über eine Fälligkeit bis zu einer
abgeschlossenen, tatsächlich zugelassenen Episode. Diese Spezifikation
erteilt keine Startfreigabe.
