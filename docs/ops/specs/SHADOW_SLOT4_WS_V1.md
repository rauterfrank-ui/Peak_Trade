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
