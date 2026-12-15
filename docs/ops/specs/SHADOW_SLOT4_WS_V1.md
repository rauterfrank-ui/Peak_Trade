# Shadow 4 mit eigener öffentlicher WebSocket-Verbindung

## Funding im geplanten Lauf ab dem lokalen Stand vom 15.12.2026

Shadow 4 holt den ersten Funding-Push nach Bereitschaft des Workers vor dem ersten Marktzeitfenster. Der reguläre GET bleibt als Rückfall und für spätere Aufnahmen verfügbar.
Die [Regeln für die vier Slots](../runbooks/SCHEDULED_TEST_SLOTS_V1.md)
beschreiben Zeitgrenzen, Originalbelege und die Prüfung. Dieser Quellstand
erteilt keine Betriebsfreigabe. Frühere Angaben zum Vorrang der GETs oder
zur rein beobachtenden Rolle des Funding-Kanals gelten für den jeweiligen
damaligen Stand.

## Bisheriger Entwicklungsstand

Stand 15.12.2026 · Lokaler Prüfstand auf Basis 35e7486ef

## Sitzungsgrenze

Der [Einzelstarter](../../../scripts/ops/slot4_shadow_v1.py) übergibt die Option
`--websocket` als `--slot4-websocket` an den
[Beobachter](../../../scripts/ops/run_i17_shadow_learning_companion_v1.py).
Ohne diese Wahl bleiben die vier Marktdatenkanäle bei REST. Der Empfänger wählt diese Option
bislang für keinen der beiden Shadow-Slots. Die Freigabe, der vorbereitete
Positionsbezug und die Gültigkeit der Auswahl bleiben erforderlich.

Das [Neustartjournal](../../../scripts/ops/shadow_restart_process_v1.py) kann
HTTP-Antworten und Uhren wiedergeben. Die originalen Socket-Nachrichten mit
Empfangszeiten und Abonnementbestätigungen fehlen darin. Deshalb sperren
Einzelstarter und Beobachter die Kombination mit automatischem Neustart vor
dem Sitzungsstart. Nach einem Verbindungsverlust gibt es keinen stillen Wechsel
der Quelle. Der bisherige REST-Neustart bleibt verfügbar.

## Eigener Marktdatenprozess und Funding für Shadow 4

Für einen frischen Lauf ohne automatische Wiederaufnahme übergibt der Einzelstarter
`--slot4-market-worker`. Nur der geplante Auftrag von Slot 4 erhält vom
[Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py) zusätzlich
`--slot4-funding-websocket`. Der eigenständige Funding-Vergleich schaltet die vier
Preis- und Volumenkanäle nicht ein. Der bestehende REST-Neustart erhält keinen
dieser Schalter. Eine Kombination mit dem Neustart scheitert vor dem
Freigabeverbrauch. Das Ersetzen eines Marktdatenprozesses innerhalb einer
laufenden Sitzung ist von einem Neustart der gesamten Sitzung zu unterscheiden.

### Bindung, Fristen und Belege

1. Die [Profilprüfung](../../../src/ops/shadow_slot4_market_binding_v1.py)
   verlangt die veröffentlichte N5-Zuordnung, SHADOW, LANE_4, die vorbereitete
   Position derselben Sitzung und das ausgewählte Instrument. Für geplante
   Sitzungen gilt das Suffix `-s4`. Die vollständige Profilprüfsumme bindet auch
   den Positionsbezug, der in der N5-Referenz allein fehlt. Ein Instrument ist
   nicht fest vorgegeben. Andere Slots erhalten weder den Prozess noch die
   Verbindung oder den Vergleich.
2. Erst der geöffnete Transport startet den eigenen [Kindprozess](../../../src/ops/shadow_slot4_market_worker_v1.py).
   Er bestätigt Profil, Revision, Komponente, Sitzung, Instrument und Generation.
   Währenddessen bleiben Laufzeit, Stoppsignale, Sperre und Heartbeat wirksam.
   Der erste Start ist auf 60 Sekunden begrenzt. Ein Ersatzprozess nach
   verworfener Aufnahme erhält höchstens 90 Sekunden. Beide zählen zur
   Sitzungsdauer von 7.200 Sekunden. Das Fenster für die Wiederaufnahme
   bleibt bei 120 Sekunden ab dem letzten Marktereignis. Vorangegangene
   Wartezeiten zählen mit. Ein gescheiterter Start führt zum Transportabbruch.
   Nach Bereitschaft reserviert der Hauptprozess den Aufnahmeordner und
   die temporären Dateien für die gewählten Quellen und Belege. Ab fünf
   Sekunden Vorbereitung verwirft er die Generation vor dem ersten Abruf.
   Die Sitzung setzt die Bestätigungen zurück und prüft beim nächsten
   gültigen Marktwert die Lücke. Die nächste Runde reserviert neu. Erst nach erfolgreicher Vorbereitung
   und gegebenenfalls dem Funding-Vorlauf beginnt die Marktfrist. Schreiben,
   Synchronisieren und atomare Veröffentlichung bleiben Teil der Aufnahme.
3. Pro Aufnahme bleiben höchstens fünf Sekunden einschließlich Wiederholungen.
   Marktalter kann diese Zeit weiter verkürzen. Der Hauptprozess bestimmt Abfolge
   und Budget. Vor jedem GET prüft das Kind Profil, Route und laufende Nummer.
   Der öffentliche Transport kontrolliert Ziel, Methode, Instrument und N5.
   Der Prozess speichert keine Preise für die nächste Aufnahme. Nach Fristablauf
   oder unvollständiger Aufnahme wird er mitsamt seiner Verbindung verworfen.
   Die Folgeaufnahme bekommt eine neue Generation. Verspätete Antworten können
   keine Bestätigung liefern. Der bisherige Reset und die Zeitsperre für Marks
   bleiben erhalten.
4. Bei regulärem REST-Abruf folgen auf den Index des Basiswerts gegebenenfalls
   Funding, Open Interest, Ticker, Buch und Mark. Mit den vier ausdrücklich
   gewählten Marktkanälen verbleiben gegebenenfalls Funding und immer Open
   Interest im Prozess. Inventar, G17, FX und O4 behalten ihre eigenen Pfade.
   Der Start von Slot 4 enthält keinen separaten Mindestlosabruf wie Slot 1.
   Der Funding-Vergleich löst keinen zusätzlichen REST-Abruf aus.

### Bedeutung der Funding-Daten

Der [Funding-Vertrag](../../../src/ops/shadow_slot4_funding_v1.py) gilt für
SWAP und XPERP mit periodischem Funding. Bei regulären Lieferfutures entfällt
Funding, die Verfallsprüfung bleibt bestehen. Für den maßgeblichen GET gelten
native ID, Instrumenttyp, endliche Dezimalraten und gültige Unter- und Obergrenze.
Die Rate ist ein Anteil pro Periode. Die Börse liefert Millisekunden, Empfang
und Prüfung verwenden Unix-Sekunden. Das Ereignis darf bei Prüfung höchstens
180 Sekunden, der Empfang höchstens 15 Sekunden zurückliegen. Der nächste
Fälligkeitstermin muss noch bevorstehen. Veraltetes Funding sperrt die
Entscheidung. Die vorhandene Kostenreserve nutzt die ungünstige Seite der
Ratengrenzen. Sie ist keine abgerechnete Zahlung.

Nach der ersten vollständigen Aufnahme öffnet die [Funding-Probe](../../../src/ops/shadow_slot4_funding_ws_v1.py)
einmal ihren eigenen öffentlichen Kanal `funding-rate`. Bestätigung, Verbindung,
Instrument und Zeitbezug müssen passen. Der erste anschließend empfangene
gültige Funding-GET einer vollständigen Aufnahme wird mit der Probe verglichen.
Erst nach der Sitzung liest der Prüfer die Originalbytes, die Empfangszeit und
das gebundene Profil erneut. Der Beleg liegt neben dem Evidence-Verzeichnis.
Ein fehlender Push oder ein unterschiedlicher Zeitstand liefert keinen
Ersatzwert. Auch ein Konflikt ändert weder Mark noch Buch, Portfolio oder
Lernzulassung. Die Ergebnisse sind rein diagnostisch.

[Offline-Tests der Probe](../../../tests/ops/test_shadow_slot4_funding_v1.py)
und [Prozesstests](../../../tests/ops/test_shadow_slot4_market_worker_v1.py)
verwenden kontrollierte Marktdaten. Auch bei abweichender Funding-Periode
müssen die ursprünglichen DDO- und Ausführungsbelege der Sitzung erhalten bleiben.
Ein erfolgreicher Test belegt noch keine neue reguläre Sitzung.

## Vom Ranking zur Lernvorprüfung

1. Die veröffentlichte N5-Auswahl legt den Kontrakt fest. Der
   [Client von Slot 4](../../../src/ops/shadow_slot4_ws_v1.py) verlangt LANE_4
   und die vorbereitete Positionssitzung. Eine unabhängige Slot-1-Bindung ist
   ausgeschlossen. Erst nach Freigabeverbrauch, Sitzungssperre und Prüfung
   des öffentlichen Inventars öffnet der Client den eigenen Socket.
2. [Shadow 1](SHADOW_SLOT1_WS_V1.md) und Shadow 4 verwenden dieselben
   [Nachrichten- und Zeitregeln](../../../src/ops/ranked_shadow_ws_v1.py).
   Jede Sitzung besitzt ihren eigenen Empfangsthread, Socket, Verbindungsgeneration,
   Kanalbestätigungen, Speicher, Zeitgrenzen und Fehlerzustand. Die Bestätigung
   eines anderen Clients ist auch bei identischer Instrument-ID unzulässig.
3. Markpreis, fünf Buchstufen und Ticker gehören zur nativen Kontrakt-ID.
   Der Index verwendet die überprüfte Basis- und Quotewährung aus dem Inventar.
   Beim Mark-Empfang zählen nur bereits empfangene Werte bis zur Börsenzeit des
   Marks. Jeder Kanal behält seine Altersgrenze. Der Ticker liefert das gleitende
   24-Stunden-Volumen in Kontrakten. Sein letzter Handelspreis ersetzt keinen Mark.
   Open Interest und gegebenenfalls Funding bleiben REST-Quellen.
4. Der Marktkontext behält Mark, Index, Volumen und Open Interest getrennt.
   Das Buch liefert die ausführbaren Preise für die Simulation. Die
   [Markpreisanzeige](../../../scripts/ops/shadow_slot4_mark_price_v1.py)
   prüft die Originalbelege der Sitzung. Die Belegprüfung kontrolliert unter
   anderem Slot, Instrument, Generation, Verbindung, Datenhash und Zeitpunkt.
5. Die Entscheidung bleibt an den ursprünglichen Informationsstand gebunden.
   Die [Lernvorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py)
   verlangt ein verifiziertes Bündel und eine typisierte DDO-Entscheidung.
   Die [Lernzulassung](../runbooks/ADMIT_SCHEDULED_LEARNING_V1.md) verlangt
   weiterhin die spätere O4-Messung mit 120 finalen Mark-Minuten. Eine öffentliche
   Stichprobe oder eine simulierte Sitzung erzeugt keine Lernfreigabe.

## Nachweise und Grenzen

Die [Trennungsprüfung](../../../tests/ops/test_shadow_slot4_ws_v1.py) verwendet
zwei getrennte Clients bei identischem Instrument, Sitzungsnamen und gleicher
simulierter Verbindungs-ID. Sie prüft fremde Nachrichten in beide Richtungen
und den Weiterbetrieb von Slot 1 nach Ausfall von Slot 4. Die
[Sitzungstests](../../../tests/ops/test_shadow_slot1_ws_v1.py) prüfen beide
Slots mit simulierten SWAP- und XPERP-Nachrichten bis zum DDO-Leser.
Im SWAP-Fall umfassen 800 Zyklen zwei simulierte Stunden mit Einstieg,
zeitbasiertem Ausstieg und Wiedereinstieg. Im XPERP-Fall wird der Wechsel
zur Gegenseite geprüft. Die [Buchprüfung beim Wechsel](../../../src/ops/shadow_slot1_net_reversal_v1.py)
erhält bei Vorbereitung und erneutem Lesen die zugehörige Positionssitzung.
Die Richtungsentscheidung und die Berechnung der Menge bleiben unverändert.

Die öffentliche Stichprobe mit dem damals ausgewählten Kontrakt
O-USD_UM_XPERP-310620 und dem Index O-USD ergab in 38 Sekunden 189 vollständige
Kombinationen bei 190 Mark-Nachrichten. Alle vier zeitgleichen REST-Vergleiche
des Volumens stimmten überein. In einer zweiten Stichprobe wurden 79 Pakete
entnommen. Der Slot-1-Prüfer wies alle 316 fremden Einzelbelege zurück.
Die Messungen nutzten ausschließlich öffentliche Daten im Speicher. Ein
automatisierter Zweistundenbetrieb bleibt gesondert nachzuweisen.

## Phase 1 der Wiederaufnahme mit REST

Diese Änderung betrifft die [Wiederaufnahme](../../../scripts/ops/shadow_restart_process_v1.py)
einer vorbereiteten und belegten Slot-4-Sitzung nach Prozessverlust.
Die Kombination aus WebSocket und automatischem Neustart bleibt gesperrt.

1. Vor dem Verbrauch der einmaligen Nachfolgefreigabe prüft die
   [Vorbereitung](../../../src/ops/ranked_shadow_slot4_scope_recovery_v1.py)
   die ursprüngliche Sitzung, Buchungen, Referenzpunkte und die Integrität des
   DDO-Journals. Sie bindet die Vorregistrierung und den bisherigen Journalinhalt
   mit SHA-256. Der Vergleich mit der Wiedergabe umfasst alle bisherigen DDO-Einträge.
2. Die fachliche Sitzung behält die ursprüngliche Vorregistrierung, Revision
   und die beiden Belege über den bereits erfolgten Freigabeverbrauch. Der
   Belegschreiber bindet die Originalbytes in das Integritätsmanifest des
   fortgesetzten Beobachtungsbereichs ein. Die aktive Nachfolgefreigabe und
   deren eigener Verbrauch verbleiben beim neuen Prozess.
3. Nach bestätigter Wiedergabe erhält das ursprüngliche Verzeichnis den Verweis
   `shadow_restart_successor.json`. Das fortgesetzte Belegpaket enthält die
   Gegenbestätigung `slot4_restart_origin.json`. Beide nennen dieselbe
   Wiederaufnahmegrenze, dieselbe letzte Buchung und dieselbe zeitliche Grenze.
   Die Wiedergabe schreibt die Vorgeschichte erneut in ein getrenntes Journal.
   Die beiden Journale dürfen deshalb nie aneinandergehängt werden.
4. Zum Abschluss liest der Prozess das versiegelte Paket mit dem
   [DDO-Prüfer](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/bundle_verifier_v1.py).
   Ein erfolgreicher Abschluss verlangt eine typisierte Originalentscheidung
   sowie übereinstimmende Sitzungs-, Freigabe- und Instrumentbezüge.

Die [Prozessabbruchtests](../../../tests/ops/test_ranked_shadow_first_purchase_v1.py)
vergleichen Unterbrechungen nach Zyklus 11, 26, 27 und 42 mit jeweils 64
ununterbrochenen Zyklen. Sie prüfen den gesamten DDO-Inhalt sowie die Auswahl
einer Entscheidung vor und einer nach der Unterbrechung.

## Lernübergabe nach einer REST-Fortsetzung

Der [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py), die
[Lernvorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py) und die
Leser von [A](../../../scripts/ops/admit_scheduled_learning_v1.py) und
[B](../../../scripts/ops/admit_slot_economics_v1.py) verwenden dieselbe
[Quellenprüfung](../../../scripts/ops/scheduled_test_slots_v1/shadow_evidence.py).

- Slot 1 bleibt unter seiner eigenen Zustandswurzel. Paper 2 und 5 verwenden
  ihre bisherigen Abschlussbelege. Testnet 3 ist keine zulässige Shadow-Quelle.
- Ohne Wiederanlauf liest Slot 4 das Original. Die vorab ausgestellte zweite
  Freigabe allein ist noch kein Wiederanlauf. Sobald eine Vorbereitung, ein
  Nachfolgeverweis oder ein Prozessbelegverzeichnis vorliegt, muss die gesamte
  Fortsetzung nachgewiesen sein. Auch ein zweiter Abschluss am Ursprung sperrt.
- Der Leser leitet den einzigen zulässigen Fortsetzungspfad aus der Sitzung ab.
  Beide Verweise müssen übereinstimmen. Er prüft beide Freigabeverbräuche,
  die vorab gebundene Nachfolgefreigabe, N5, Instrument, ursprüngliche Frist,
  REST-Quelle, Buchungen und die bisherige Zyklusfolge. Das fortgesetzte
  DDO-Journal muss mit den Originalbytes beginnen und zusätzliche Einträge
  enthalten. Nur das vollständig geprüfte Paket wird gelesen.
- Die Sitzung behält die ursprüngliche Identität und den ursprünglichen
  Entscheidungszeitpunkt. Für A gilt weiter das Fenster aus zwei vollständigen
  UTC-Stunden ab der ersten vollen Stundengrenze auf oder nach der Entscheidung.
  Die Frist für die erstmalige Erfassung bleibt bei 600 Sekunden nach Fensterende.
  B liest die typisierten Beobachtungen einmal aus demselben Paket und setzt
  für Shadow kein wirtschaftliches Ergebnis ein.
- Die Quellenprüfung startet keine Sitzung, verbraucht keine Freigabe und
  ändert keinen Auftragsstatus. Der Scheduler aktiviert den automatischen
  Wiederanlauf weiterhin nicht. Unbestätigte Aufträge bleiben ausgeschlossen.
  Eine WebSocket-Fortsetzung ist durch diese Prüfung nicht zugelassen.

Die Offline-Tests prüfen die Verzeichnisstruktur des Einzelstarters, die
Instrumentbindung bis vor den öffentlichen O4-Abruf und die getrennte
Serienübernahme. Ein aufgezeichnetes Testpaket ohne echte Netzwerkquelle
bleibt von der regulären Lernzulassung ausgeschlossen.
