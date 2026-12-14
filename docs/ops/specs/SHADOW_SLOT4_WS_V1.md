# Shadow 4 mit eigener öffentlicher WebSocket-Verbindung

Stand 14.12.2026 · Lokale Integration auf Basis ecfc79830

## Sitzungsgrenze

Der [Einzelstarter](../../../scripts/ops/slot4_shadow_v1.py) übergibt die Option
`--websocket` als `--slot4-websocket` an den
[Beobachter](../../../scripts/ops/run_i17_shadow_learning_companion_v1.py).
Ohne diese Wahl bleibt der Abruf bei REST. Der GitHub-Empfänger wählt diese Option
bislang für keinen der beiden Shadow-Slots. Die Freigabe, der vorbereitete
Positionsbezug und die Gültigkeit der Auswahl bleiben erforderlich.

Das [Neustartjournal](../../../scripts/ops/shadow_restart_process_v1.py) kann
HTTP-Antworten und Uhren wiedergeben. Die originalen Socket-Nachrichten mit
Empfangszeiten und Abonnementbestätigungen fehlen darin. Deshalb sperren
Einzelstarter und Beobachter die Kombination mit automatischem Neustart vor
dem Sitzungsstart. Nach einem Verbindungsverlust gibt es keinen stillen Wechsel
der Quelle. Der bisherige REST-Neustart bleibt verfügbar.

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
