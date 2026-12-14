# Shadow 1 mit eigenem öffentlichem WebSocket

Stand 14.12.2026 · Basis 7bd503af7151 · Lokale Integration ohne Betriebsfreigabe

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
   ist der öffentliche EEA-Endpunkt `wss://wseea.okx.com:8443/ws/v5/public`.
   Weiterleitungen, private Abonnements und Demoverbindungen sind nicht vorgesehen.
   Beide Kanäle brauchen die Bestätigung derselben Verbindung für das gewählte Instrument.
2. Der Empfänger führt den letzten gültigen Buchstand und den letzten Mark.
   Beim Mark-Empfang ordnet er nur ein bereits empfangenes, zeitlich passendes
   Buch zu. Ein später eintreffendes Buch verändert das Paar nicht. Der Abnehmer
   liest pro Beobachtung höchstens das jüngste vollständige Paar. Zwischenstände
   werden nicht als zusätzliche Entscheidungen oder als lückenloser Tickstrom archiviert.
3. Der [Marktdatenabruf](../../../src/ops/ranked_swap_shadow_observation_v1.py)
   erhält den Bewertungspreis aus markPx und bis zu fünf Preisstufen samt nativen Mengen
   je Buchseite aus books5. Index, gegebenenfalls Funding, Open Interest und
   24-Stunden-Volumen bleiben beim bestehenden REST-Abruf. Die gemeinsame Frist
   von fünf Sekunden und die separaten Funding-Regeln bleiben bestehen.
   Bei Fristablauf verwirft die Sitzung die Aufnahme und setzt Bestätigungen zurück.
   Ein früher Timeout beim Index bleibt deshalb möglich.
4. Eine neue Mark-Ereigniszeit ist erforderlich. Gleiche identische Nachrichten
   erneuern den Empfangszeitpunkt nicht. Konflikte, Rückläufe und Verbindungsabbruch
   sperren die Quelle. Ein Verbindungsverlust beendet diesen Pfad ohne automatischen
   Wiederanschluss oder REST-Ersatz für Mark und Buch. Ein erneuter Start braucht
   eine neue gültige Sitzung. Die bestehende Entscheidung über Zeitlücken bleibt
   bei der Sitzung. Die Socket-Zeitlimits von drei Sekunden für den Aufbau und acht
   Sekunden beim Lesen sind technische Grenzwerte, keine Marktfrische oder Haltedauer.
5. Die Originaldaten bleiben unter dem jeweiligen Sitzungs- und Aufnahmeverzeichnis.
   Empfangszeit, Ereigniszeit, Verfügbarkeit und Entscheidung bleiben unterscheidbar.
   Das Sitzungsmanifest bindet die Verbindungsgeneration. Die Netzwerkbestätigung
   enthält zusätzlich Ziel, Kanäle und Verbindungs-ID. Der Marktdatensatz bindet die
   SHA-256-Prüfsumme der Empfangsbelege. Der Leser prüft die Originalbytes, die
   Auswahl, beide Abonnementbestätigungen, Mark und Buchpreise.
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
einen gültigen typisierten DDO-Beleg. Eine nachträgliche Änderung des Buchs muss
die erneute Prüfung sperren. Der Handshake-Test verwendet die echte Clientbibliothek
mit einem lokalen Socketpaar anstelle von TCP und TLS.

`./scripts/pt -m pytest -q tests/ops/test_shadow_slot1_ws_v1.py`

Die [Offline-Vergleichsprüfung](SHADOW_WS_OFFLINE_V1.md) bleibt ein eigener Test.
Vor einem automatischen Einsatz sind echte Kanalbestätigungen, TLS, Empfangsalter,
Fristabläufe je REST-Quelle und die Rückgabe einer autorisierten Sitzung zu prüfen.
Bis dahin ist kein Geschwindigkeitsgewinn im Betrieb nachgewiesen.
