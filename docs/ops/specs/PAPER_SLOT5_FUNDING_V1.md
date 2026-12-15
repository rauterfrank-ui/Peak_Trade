---
docs_token: DOCS_TOKEN_PAPER_SLOT5_FUNDING_V1
status: paper5_funding_websocket_offline
authority: NONE
runtime_authorization_effect: NONE
---

# Paper 5 · Funding vom Auftrag bis zur Auswertung

## Funding im geplanten Lauf ab dem lokalen Stand vom 15.12.2026

Paper 5 verwendet den eigenen WebSocket-Satz vor dem Start, bei der ersten Marktaufnahme und bei laufenden Entscheidungen. REST bleibt der Rückfall. Die Abrechnung nutzt die Historie.
Die [Regeln für die vier Slots](../runbooks/SCHEDULED_TEST_SLOTS_V1.md)
beschreiben Zeitgrenzen, Originalbelege und die Prüfung. Dieser Quellstand
erteilt keine Betriebsfreigabe. Frühere Angaben zum Vorrang der GETs oder
zur rein beobachtenden Rolle des Funding-Kanals gelten für den jeweiligen
damaligen Stand.

## Bisheriger Entwicklungsstand

Stand 15.12.2026 auf Basis von `197e96a87de7038ba67d30110c8b87b9ad34aaad`.
Der Vertrag beschreibt die Offline-Implementierung für neu vorbereitete eigenständige
Paper-5-Sitzungen mit periodischem Funding. Er aktiviert keinen Dienst.
Es gelten [Master Runbook](../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md),
[Betriebsgrenzen](OPERATING_MODE_LEARNING_BOUNDARIES_V1.md) und
[Auftragsverfahren](../runbooks/SCHEDULED_TEST_SLOTS_V1.md).

## Welcher Vorgang gehört zu welchem Slot?

| Übergang | Bindung und tatsächliche Wirkung |
| --- | --- |
| Scheduler → [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py) | GitHub-Lauf, Revision, Zeitfenster und Auftrag für Slot 5. Der [Einzelstarter](../../../scripts/ops/slot5_paper_v1.py) erhält nur seine N5-Auswahl. |
| Auswahl → Vorbereitung | `scheduled-<Run-ID>-s5`, `independent_slot5_session`, `LANE_5`, `PAPER_EXCHANGE`, Übergang, Auswahl-ID und Digest. N5 bestimmt kanonisches Instrument und native OKX-ID bei jedem neuen Auftrag. Kein festes Symbol. |
| Vorbereitung → Eröffnung | Erst Funding prüfen, dann das vollständige Paket mit 13 Antworten belegen. Mark und USDC-Index binden Bewertung und Eröffnungsumrechnung an das eigene Konto. Cap24 bindet Auswahl, Konto und Quellen. |
| Eröffnung → Startaufnahme 0 | Der [Leser von Paper 5](../../../src/ops/bounded_peaktrade_system_composition_v1/slot5_paper_funding_v1.py) prüft den neuen GET und gegebenenfalls einmalig den vorbereiteten GET. Kurs, Buch und aktuelle Umrechnung stammen aus der neuen Aufnahme. |
| Sitzung → Abrechnung | Die Prognose ist ein dimensionsloser Satz für die aktuelle Periode. Beim Termin zählen bestätigter Abrechnungssatz und zugehöriger Markpreis. Der simulierte Kontoeffekt gehört zur dann gehaltenen Episode. |
| Abrechnung → DDO und Lernen | Nach Rücklesen entscheidet die Handelslogik über den nächsten Schritt. Prüfbare Ausführungen und abgeschlossene Episoden durchlaufen die vorhandenen Zulassungen. Ein WebSocket-Hinweis erzeugt weder eine Buchung noch einen Lernwert. |

Das Startbudget von 25 USDC und die Sitzungsdauer von 7.200 Sekunden bleiben bestehen.
Die Sitzungsgrenze setzt weder die Funding-Fälligkeit noch ein Lernfenster.
N1, Double Play, Dynamic Scope, Ranking, Rotation und Positionsregeln bleiben unverändert.
Lieferkontrakte ohne periodisches Funding bleiben außerhalb dieses Datenwegs.

## Vor dem Start

Die [Vorbereitung](../../../scripts/ops/slot5_paper_preparation_v1.py) kontrolliert
Transport, Instrument, Abrufkennung, Originalbytes, Methode, Grenzen und Periode.
Die Börse liefert Millisekunden. Lokal zählen Empfangs- und Verwendungszeit in
UTC-Sekunden. Ein verwendeter Satz darf lokal höchstens 15 Sekunden und seit dem
Börsenereignis höchstens 180 Sekunden alt sein. Der Abrechnungstermin selbst
ist ausgeschlossen. Die Prüfungen laufen auch bei Übergabe und Verwendung.

Nur ein ansonsten korrekter, bereits bei der Vorprüfung zu alter Satz kann
genau einen zweiten Versuch auslösen. Der abgelehnte Versuch enthält allein
Funding und `funding-rejected.json`. Die übrigen zwölf Antworten werden erst
nach erfolgreicher Vorprüfung geholt. Ein erst später veraltetes Gesamtpaket,
geänderte Auswahl, fremde Antwort, abgelaufene Frist oder Teilversuch sperren
die Übergabe. Es gibt keinen dritten Versuch und keine Übernahme aus einem
fehlgeschlagenen Paket. Zwei alte Antworten lassen die übrigen Jobs unberührt.

Das [Auftragsfenster](../../../scripts/ops/scheduled_test_slots_v1/slot5_window.py)
liest das Journal ohne Schreibzugriff. Vor jedem Zusatzversuch müssen der aktive
Auftrag in `PREPARING`, N5, Frist, unbenutztes Ziel, mindestens zwei Sekunden
Abstand und das eigene Abrufbudget passen. Die Betreiberbestätigung
`PT_SLOT5_FUNDING_EXCLUSIVE_RECEIVER` müsste dem aufgelösten Empfängerpfad
entsprechen. Sie bleibt im Betrieb ungesetzt. Die exklusive Kontrolle relevanter
Funding-Abrufe über denselben Internetzugang ist ungeklärt. Eine feste IP allein
würde das nicht belegen. Fremde Jobs zählen lediglich als mögliche Konkurrenz
für dieselbe native ID. Die Freigabe von Paper 2 gilt nie für Paper 5.

## Eigener öffentlicher WebSocket

Der [Client für Paper 5](../../../scripts/ops/slot5_funding_ws_v1.py) verbindet
sich je Phase separat mit wss://wseea.okx.com/ws/v5/public und abonniert
`funding-rate` für genau die gebundene native ID. Keine privaten Kanäle.
Er prüft den Empfängerpfad, Journalzustand, Lauf, Quellrevision, Profil,
Instrumenttyp, Währungen und Auswahl vor der Verbindung. Jede Generation
besitzt eigene Socket-Instanz, Abo-ID, Empfangszustand, Warteschlange und
Ablage neben der Sitzung unter `<Sitzung>-funding-ws`. Auch bei gleichem
Instrument bleiben Paper 2, Shadow 1 und 4 sowie Testnet 3 getrennt.
Die bestehende Paper-Prüfrechnung für GETs bleibt gemeinsam. Der Slot-5-Leser
besitzt seinen eigenen Sitzungsspeicher und eigene Zuordnungsprüfungen.

- **prepare** darf erst nach Altersablehnung und bewilligtem Zusatzbudget
  beobachten. Ein bestätigter alter Snapshot kann die Wiederholung bis zur
  Wartegrenze von 90 Sekunden verzögern. Ein frischer Hinweis kann die Wartezeit
  verkürzen. Bei fehlendem Signal bleibt allein der zulässige Zeitablauf.
  Ohne Budget endet dieser Pfad vor dem Öffnen des Sockets.
- **run** und **resume** prüfen den gebundenen Auftrag in `STARTING`.
  Sie beobachten reguläre GETs auch ohne Zusatzbudget. Ein Wiederanlauf
  erhält ein neues Abo. Er übernimmt nur gültige GETs der eigenen Sitzung.
  Ein Ausfall des Feeds erteilt keine weitere Abrufberechtigung.
- **Beleg** verbindet `subscription.json`, bestätigte Abo-ID, Verbindung,
  rohes Ereignis, SHA-256, Börsenzeit, Empfangszeit und lokale Kenntniszeit
  in Nanosekunden. Zukunft, Widerspruch, falsche Periode oder Identität dürfen
  keine Zuordnung begründen. `end.json` protokolliert das Ende des Beobachters,
  soweit die Ablage verfügbar ist. Bei Abbruch können Diagnosebelege fehlen.

Im Wiederholungsversuch hält `slot5-retry.json` Grund, ersten Abruf und nächste
Abruf-ID fest. Erst `slot5-retry-result.json` bindet eine erfolgreich geprüfte
Aufnahme an diese Entscheidung. Ein Hinweis beweist keinen zweiten Abruf.
Im laufenden Betrieb vergleicht `comparison-<Zeit>.json` das Börsenereignis
mit dem tatsächlich empfangenen GET. `GET_BEHIND` bedeutet nur, dass dieser
GET älter ist als der Hinweis. `CAUGHT_UP` bedeutet zeitlich gleich oder neuer.
Die separate Auswahl `CURRENT_GET`, `OPENING_GET` oder
`EARLIER_GET_SAME_SESSION` nennt den verwendeten Beleg. Für die Offline-Prüfung
liest `verify_comparison(root, config, slot, path)` mit vertrauenswürdigem
Profil und gebundenem Slot die Originale erneut. Die Diagnose ist kein
vollständiges Ereignisprotokoll. Die Sitzung läuft mit den regulären GETs weiter.

## Einmalige Übergabe und Abrechnung

Der [Startvertrag](../../../src/ops/bounded_peaktrade_system_composition_v1/slot5_paper_opening_v1.py)
bindet Konto-Digest und Empfangsprotokoll in `slot5_prepared_funding_v1`
an Eröffnung und Cap24. Die bisherige Bindung bleibt lesbar. Eine neue
Startaufnahme fordert alle Quellen an. Nur bei schon beim Empfang veraltetem
Funding darf ein noch gültiger, zeitlich neuerer Börsenstand aus der
Vorbereitung einspringen. Methode, Instrument, Rate, Grenzen und Periode
müssen übereinstimmen. Diese Ausnahme endet mit Aufnahme 0. Das Profil
enthält `slot5_initial_funding_v1`, das erste Ergebnis dessen
`slot5_initial_funding_digest`. Neustart und Abschluss rekonstruieren die
Auswahl aus den Paketoriginalen zur damaligen Kenntniszeit. Fehlende oder
widersprüchliche Belege sperren die Weitergabe. Alte Profile behalten ihren Vertrag.

Fehlt die realisierte Rate, bleibt `FUNDING_WAIT` ohne vorzeitigen Wechsel.
`FUNDING_BOOKED` ordnet den Betrag in USDT genau einmal der bisherigen Episode
zu. Im getesteten Fall belastet ein positiver Satz Long und schreibt Short gut.
Erst nach Rücklesen und erneuter Prüfung kann ein Wechsel folgen. Abrechnung
und Wechsel sind getrennte Ereignisse. Eigene DDO-Belege, Fills, Konto,
Kapitalreservierung und Freigabe bleiben an Slot und Episode gebunden.

## Lernkreisläufe und Grenzen der Nachweise

Nach dem [Learning Master Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
(Abschnitte 3, 4, 18, 22 und 25) trennt A Entscheidung, spätere Messung,
Attribution, LearningState, Forschung und Optimierung. Schnelle, mittlere und
langsame Fenster, GVEF-Prüfung und Reality-Gap-Rückkopplung bleiben bestehen.
Die [Lernvorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py)
liefert bei ausschließlich offener Position `OPEN_POSITION_ONLY` ohne Episoden.
B prüft Ausführungsmodell, tatsächliche Kapitalbindung, Zeit und Ertrag
für Paper 5 separat. Die Diagnose ersetzt weder Kosten noch Kapitalhistorie.
Keine direkte Übergabe vom WebSocket an A, B oder eine produktive Anwendung.

**Historische Gegenprobe.** Lauf 49335646858, Revision
`7bd503af7151fc44303e1b415f9826b0d9dc31f6`, damals O-USDT-SWAP.
Der Vorbereitungsabruf war beim Empfang 157,517038 Sekunden alt, der Startabruf
351,699742 Sekunden. Die Konditionen stimmten überein. Für die Offline-Gegenprobe
wurden die alte Abrufkennung im Speicher dem neuen Format zugeordnet und die
beiden Originalpakete zum letzten Empfang der Startaufnahme verglichen.
Die Auswahl ergab den vorbereiteten GET mit 3,840487 Sekunden Restzeit.
Das belegt die mögliche Auswahl. Ein rechtzeitiger Fill, ein damaliges WebSocket-
Ereignis oder eine Lernzulassung lassen sich daraus nicht ableiten. Die
Originale wurden weder geändert noch als neuer Lauf eingespielt.

[Vorbereitungstests](../../../tests/ops/test_slot5_paper_preparation_v1.py),
[WebSocket- und Übergabetests](../../../tests/ops/test_slot5_funding_ws_v1.py)
sowie [Sitzungs- und DDO-Tests](../../../tests/ops/test_slot5_paper_v1.py)
verwenden lokale Belege und simulierte Transporte. Der durchgängige
Betriebsnachweis benötigt nach Integration eine neue reguläre Sitzung mit
passender N5-Auswahl und erfolgreich belegten Ereignissen.
