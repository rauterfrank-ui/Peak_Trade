# Shadow 1 mit eigenem öffentlichem WebSocket

Stand 14.12.2026 · Basis 43c2598d6 · Lokale Integration ohne Betriebsfreigabe

## Geltungsbereich

Der [Slot-1-Einzelstarter](../../../scripts/ops/shadow_slot1_single_run_v1/controller.py)
hat für eine neue Sitzung die ausdrückliche Startoption `--websocket`. Ohne diese
Option bleibt der bisherige REST-Pfad aktiv. Der GitHub-Empfänger übergibt die Option
bislang nicht. Der Schalter ersetzt weder die Freigabe noch die Prüfung des sauberen
Quellstands, der Sitzung oder des Budgets. Die optionale Abhängigkeit
`websocket-client` ist im vorhandenen Extra `web` enthalten. Die Umgebung wird vor
dem Start und beim Verbindungsaufbau geprüft.

Der [Client](../../../src/ops/shadow_slot1_ws_v1.py) gehört genau einer unabhängigen
LANE_1-Sitzung. Er übernimmt die native ID, den Instrumenttyp sowie Preis- und
Mengenschritte aus der geprüften Auswahl. Ein Instrument ist nicht fest vorgegeben.
Bei geänderter Bindung dürfen frühere Nachrichten nicht in die neue Auswahl übergehen.
Es gibt keinen gemeinsamen Preisverteiler mit Shadow 4, Paper 2 oder 5 oder Testnet 3.

## Vom Empfang zur Entscheidung

1. Erst nach Freigabeverbrauch, Sitzungssperre und Öffnung des erlaubten Transports
   beginnt bei der ersten Marktaufnahme der eigene Empfänger. Sein einziges Ziel
   ist der öffentliche EEA-Endpunkt wss:&#47;&#47;wseea.okx.com&#47;ws&#47;v5&#47;public auf Port 443.
   Die Portwahl gilt nur für diesen Client. Mark, Buch und Ticker beziehen sich auf die
   native Kontrakt-ID. Der Kanal `index-tickers` verwendet die Index-ID aus dem
   Feld `uly` des Instrumenteninventars. Diese muss mit Basis- und Quotewährung
   der Auswahl übereinstimmen. Alle vier Bestätigungen müssen zur gleichen Verbindung
   gehören. Bei abweichender Identität wird die Aufnahme gesperrt.
2. Buch, Index und Ticker verfügen über getrennte, auf jeweils 256 Nachrichten begrenzte
   Speicher. Beim Mark-Empfang wählt der Client je Quelle das jüngste bereits bekannte
   Ereignis, dessen Börsenzeit höchstens der Mark-Zeit entspricht. Weder eine spätere
   Nachricht noch ein identisches Duplikat kann eine frühere Aufnahme aktualisieren.
   Fehlende oder zu alte Daten sperren die Zuordnung. Der Abnehmer prüft die Frische
   bei der Entnahme erneut. Zwischenstände sind keine zusätzlichen Handelsentscheidungen.
3. Der [Marktdatenabruf](../../../src/ops/ranked_swap_shadow_observation_v1.py)
   erhält den Bewertungspreis aus markPx und bis zu fünf Preisstufen samt nativen Mengen
   je Buchseite aus books5. Der Indexpreis idxPx bleibt im Marktkontext separat.
   Die USDC-Umrechnung bei der Bewertung hat einen eigenen Zweck und Zeitbezug.
   Der Kanal `tickers` liefert mit `vol24h` das rollierende Handelsvolumen der
   letzten 24 Stunden in Kontrakten. Der Wert muss positiv und endlich sein.
   Er kann fallen und wird weder aufsummiert noch aus `volCcy24h` abgeleitet.
   Der letzte Handelspreis bleibt vom Markpreis getrennt. Open Interest und
   gegebenenfalls Funding kommen weiterhin über REST. Die gemeinsame Frist
   von fünf Sekunden und die separaten Funding-Regeln bleiben bestehen.
   Bei Fristablauf verwirft die Sitzung die Aufnahme und setzt Bestätigungen zurück.
   Auch beim ersten verbliebenen REST-Abruf kann die Frist ablaufen. Die Vorbereitung,
   G17-Historie, Währungsumrechnung und spätere O4-Messung behalten ihre REST-Quellen.
4. Eine neue Mark-Ereigniszeit ist erforderlich. Gleiche identische Nachrichten
   erneuern den Empfangszeitpunkt nicht. Konflikte, Rückläufe und Verbindungsabbruch
   sperren die Quelle. Ein Verbindungsverlust beendet diesen Pfad ohne automatischen
   Wiederanschluss oder REST-Ersatz für die vier Kanäle. Ein erneuter Start braucht
   eine neue gültige Sitzung. Die bestehende Entscheidung über Zeitlücken bleibt
   bei der Sitzung. Die Socket-Zeitlimits von drei Sekunden für den Aufbau und acht
   Sekunden beim Lesen sind technische Grenzwerte, keine Marktfrische oder Haltedauer.
5. Die Originaldaten bleiben unter dem jeweiligen Sitzungs- und Aufnahmeverzeichnis.
   Empfangszeit, Ereigniszeit, Verfügbarkeit und Entscheidung bleiben unterscheidbar.
   Das Sitzungsmanifest bindet die Verbindungsgeneration. Die Netzwerkbestätigung
   enthält zusätzlich Ziel, Kanäle und Verbindungs-ID. Der Marktdatensatz bindet die
   SHA-256-Prüfsumme der Empfangsbelege. Der Leser prüft die Originalbytes, die
   Auswahl, alle Abonnementbestätigungen, Mark, Buch, Index und Ticker.
   Indexpreis und 24-Stunden-Volumen sind jeweils mit Börsenzeit und Empfang
   im Marktdatensatz gebunden. Der Vierkanalprüfer weist frühere lokale
   Dreikanalbelege zurück. Der reine REST-Pfad bleibt eigenständig. Der DDO-Leser prüft das Alter bei Verfügbarkeit der Eingaben.
6. G17, Dynamic Scope, N1 und Double Play verwenden weiterhin die bestehenden Regeln.
   Die Eintrittsprüfung bindet den ursprünglichen Mark an die Auswahl und Cap24.
   Erstkauf und simulierte Ausführung verwenden die ursprünglichen Buchmengen.
   Der DDO-Leser prüft die Entscheidung mit dem damaligen Informationsstand.
   Die [Lernzulassung](../runbooks/ADMIT_SCHEDULED_LEARNING_V1.md) verlangt weiterhin
   die bestätigte Rückkehr und die spätere O4-Messung mit 120 finalen Mark-Minuten.
   Ein Preisreturn ist kein gebuchter Gewinn. Ein Offline-Test erzeugt keinen zulässigen
   Lernfall und keine Rückwirkung auf Optimierung oder GVEF.

## Prüfumfang

Die [Integrationstests](../../../tests/ops/test_shadow_slot1_ws_v1.py) speisen
deterministische Kanalnachrichten in den tatsächlichen Sitzungsablauf ein. Der
XPERP-Fall prüft die Richtungsumkehr. Der SWAP-Fall prüft über zwei Stunden simulierte
Zeit 800 Zyklen mit Einstieg, Zeitausstieg und erneutem Einstieg. Beide verlangen
einen gültigen typisierten DDO-Beleg. Eine nachträgliche Änderung an Buch, Index oder Ticker muss
die erneute Prüfung sperren. Der Handshake-Test verwendet die echte Clientbibliothek
mit einem lokalen Socketpaar anstelle von TCP und TLS.

`./scripts/pt -m pytest -q tests/ops/test_shadow_slot1_ws_v1.py`

Die [Offline-Vergleichsprüfung](SHADOW_WS_OFFLINE_V1.md) bleibt ein eigener Test.

## Öffentliche Stichproben am 14.12.2026

Die getrennten Prüfungen im Speicher verwendeten den von Slot 1 ausgewählten
Kontrakt ACT-USD_UM_XPERP-310704 und dessen Index ACT-USD. Beide Namen sind
Beispieldaten. Der erste Empfangstest ergab in 25 Sekunden 122 vollständige
Kombinationen bei 125 Mark-Nachrichten. 22 nutzten einen früheren Buchstand,
eine einen früheren Indexstand. Diese Fälle dürfen sich überschneiden.

Im zusätzlichen 15-Sekunden-Test mit der endgültigen Entnahmeprüfung lagen für
70 von 75 Mark-Nachrichten vollständige Kombinationen vor. 47 davon wurden
im Abfragetakt entnommen und ihre Kanalbelege geprüft. Die Stichproben umfassten
keine Orders, keine laufende Sitzung und keinen Lernwriter. Die getrennten
Integrationstests verwenden simulierte Daten. Ein zweistündiger automatisierter
Betrieb einschließlich der verbleibenden REST-Abrufe ist damit noch nicht belegt.

Bei einer weiteren öffentlichen Stichprobe mit vier Kanälen über 38 Sekunden
trafen 214 Ticker- und 190 Mark-Nachrichten ein. Für 188 Mark-Nachrichten
lagen alle vier Quellen vor. Dreimal lieferte der Puffer eine frühere
Ticker-Nachricht. Vier getrennte REST-Vergleiche bei gleicher Börsenzeit
bestätigten das Volumen. Es blieb während der Probe konstant. Der Offline-Test
prüft zusätzlich fallendes Volumen, verspätete Nachrichten und Fristablauf.
