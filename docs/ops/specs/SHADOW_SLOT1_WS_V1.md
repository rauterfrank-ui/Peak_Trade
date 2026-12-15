# Shadow 1 mit eigenem öffentlichem WebSocket

## Funding im geplanten Lauf ab dem lokalen Stand vom 15.12.2026

Shadow 1 verwendet den geprüften Funding-Push bereits bei der Vorprüfung. Der reguläre GET bleibt als Rückfall und die spätere Vergleichsprobe bleibt getrennt verfügbar.
Die [Regeln für die vier Slots](../runbooks/SCHEDULED_TEST_SLOTS_V1.md)
beschreiben Zeitgrenzen, Originalbelege und die Prüfung. Dieser Quellstand
erteilt keine Betriebsfreigabe. Frühere Angaben zum Vorrang der GETs oder
zur rein beobachtenden Rolle des Funding-Kanals gelten für den jeweiligen
damaligen Stand.

## Bisheriger Entwicklungsstand

Stand 15.12.2026 · Basis 1ffa74941 · Lokale Integration ohne Betriebsfreigabe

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

## Eigener Marktdatenprozess für Shadow 1

Der [Einzelstarter](../../../scripts/ops/shadow_slot1_single_run_v1/controller.py)
ordnet den [Prozess für öffentliche GETs](../../../src/ops/shadow_slot1_market_worker_v1.py)
ausschließlich einer unabhängigen Shadow-1-Sitzung zu. Die N5-Auswahl bestimmt
das Instrument. Jede Sitzung verwendet ein eigenes Prozessobjekt und eine eigene
Verbindung zwischen Haupt- und Kindprozess. Bei gesunder Verbindung genügt ein
Python-Start für die gesamte Sitzung. Preise, Funding-Belege, Fristen und
Bestätigungen werden dadurch nicht wiederverwendet.

1. **Start.** Erst bei geöffnetem Transport im autorisierten Sitzungslauf
   startet das Kind. Es lädt die Umgebung, liest das gebundene Profil und
   bestätigt Sitzung, Komponente mit N5-Bezug, Revision, native ID und
   Prozessgeneration. Allein diese Bestätigung löst keinen GET aus.
   Der [Sitzungsablauf](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/session_runtime_v1.py)
   prüft während des Starts weiterhin Stopp, Laufzeit, Sperre und Heartbeat.
   Die technische Startgrenze von 60 Sekunden gilt je Prozessgeneration.
   Bei Überschreitung beendet `TRANSPORT_FAILURE` die Sitzung. Die Startzeit
   zählt zu den 7.200 Sekunden. Ein Wiederanlauf verlängert kein Lernfenster.
2. **Aufnahme.** Nach der Bestätigung beginnt je Aufnahme eine neue Frist
   von höchstens fünf Sekunden. Börsenzeit, Empfang, Verfügbarkeit und
   Entscheidung behalten ihre vorhandenen Prüfungen. Der Hauptprozess
   bestimmt Reihenfolge, Wiederholungen und Abrufbudget. Die Zuordnung von
   Quelle, URL und Instrument wird im Kind nochmals geprüft. Jede Antwort
   muss genau zur laufenden Generation und Abrufnummer gehören.
   Der öffentliche Transport prüft die N5-Generation bei jedem Abruf.
   Der Zeitvergleich der separaten Funding-Probe gibt keine Marktwerte frei.
3. **Quellen.** Im REST-Pfad folgen auf den Index gegebenenfalls Funding,
   Open Interest, Ticker, Buch und Mark. Mit explizitem Vierkanalschalter
   verbleiben gegebenenfalls Funding und immer Open Interest im Prozess.
   Der Index bleibt der Referenzpreis des Basiswerts. Mark bleibt Bewertungs-
   und Ereignispreis. Buchmengen bestimmen die simulierte Ausführbarkeit.
   Der neue Prozess ändert keine WebSocket-Aktivierung und lädt keine Preise
   auf Vorrat. Vorprüfung, Inventar, G17, FX und O4 behalten ihre eigenen Pfade.
4. **Fehler.** Nur vollständig abgeschlossene Aufnahmen dürfen denselben
   Prozess weiterverwenden. Bei Fristablauf werden Prozess und Verbindung
   verworfen. Ein verspätetes Ergebnis kann die nächste Aufnahme nicht erreichen.
   Die bestehende Sperre für Mark-Ereignisse bis zum Verwerfungszeitpunkt,
   der Bestätigungsreset und die Prüfung von Zeitlücken gelten weiter.
   Ein Verbindungsabbruch durchläuft die vorhandene Transportfehlerbehandlung.
   Ein Austausch führt nur innerhalb einer weiterhin zugelassenen Sitzung
   zu einem neuen Start. Bei Sitzungsende wird der Prozess geschlossen.
5. **Nachweis.** In `request-timing.json` und bei Fristablauf in
   `capture-deadline.json` enthält jeder gestartete physische Versuch
   `worker_generation`, `worker_request` und `worker_ready_seconds`.
   Die Bereitschaftszeit enthält die Wartezeit bis zur beobachteten Bestätigung
   und liegt vor dem Aufnahmefenster. Sie darf nur einmal je Generation gezählt
   werden. Die Zeiten eines Versuchs enthalten auch die lokale Verarbeitung.
   Diese Diagnosedaten sind kein Entscheidungs- oder Lernbeleg. DDO,
   Kapitalbindung, Lernzulassung A und B und die Kriterien für die
   Weiterverarbeitung bleiben unverändert.

Die [Offline-Tests](../../../tests/ops/test_shadow_slot1_market_worker_v1.py)
starten echte Python-Unterprozesse mit lokalen Ersatzantworten. Sie prüfen den
REST-Pfad eines XPERP und den Vierkanalpfad eines SWAP über 800 simulierte
Zyklen. Die beschleunigte Uhr synchronisiert sich mit dem Start des Kindes.
Gesonderte Fälle prüfen langsamen Start, Stopp, fremde Sitzungen, abweichende
Antwortnummer, IPC-Abbruch und Fristüberschreitung. Aussagen zur realen
Netzwerklatenz und zur Verfügbarkeit einer planmäßigen Sitzung erfordern einen
eigenen Laufzeitnachweis.

## Funding nur für Shadow 1

Der [Einzelstarter](../../../scripts/ops/shadow_slot1_single_run_v1/controller.py) trennt
`--funding-websocket` vom Vierkanalschalter `--websocket`. Der geplante Auftrag
für Slot 1 fordert ausschließlich die Funding-Stichprobe an. Die Prüfung bleibt
auf die unabhängige LANE_1-Sitzung beschränkt. Shadow 4, Paper 2, Paper 5 und
Testnet 3 verwenden weder diese Verbindung noch ihre Belege.

1. **Auswahl und Vorbereitung.** Die erneuerte N5-Zuweisung muss zum vorbereiteten
   Instrument passen. Die bestehende I17-Routenwahl verlangt Funding bei SWAP und
   beim periodischen XPERP. Ein gewöhnlicher Lieferfuture hat keinen Funding-Abruf.
   Die [Vorprüfung](../../../scripts/ops/shadow_slot1_single_run_v1/preflight.py)
   prüft den öffentlichen GET vor Inventar, FX, Buch und Mark. Bei Ablehnung bleiben
   empfangene Originale und Abrufbelege erhalten. Es gibt keinen zweiten Versuch.
   Vor der Mindestlosprüfung werden die gesamte Aufnahme und die Gültigkeit des
   ersten Abrufs erneut geprüft. Die Sitzung holt eigene Daten.
2. **Zeit und Einheiten.** Die [Prüfung](../../../src/ops/shadow_slot1_funding_v1.py)
   bindet native ID, Typ und Dezimalraten je Funding-Periode. Börsenzeiten sind
   Millisekunden, lokale Empfangszeiten Unix-Sekunden. Die Ereigniszeit darf beim
   Empfang nicht in der Zukunft liegen. Höchstens 180 Sekunden Ereignisalter,
   höchstens 15 Sekunden seit Empfang bei der Aufnahme und streng vor Fälligkeit.
   Die gemeinsame Fünfsekundenfrist der Marktaufnahme bleibt bestehen. Enthält
   der GET Nachbartermine, müssen beide das Intervall konsistent begrenzen.
   Eine angegebene Methode muss `current_period` sein. Der Push verlangt Methode
   und beide Nachbartermine. Unter- und Obergrenze müssen Null und Satz umfassen.
3. **Entscheidung.** Der reguläre GET liefert den Kostenkontext. Bei Zeitablauf
   kann der Markpreis dokumentiert werden, die Entscheidung bleibt gesperrt. Vor
   Verwendung prüft der Kostenpfad Alter und Fälligkeit erneut. Die
   [Losberechnung](../../../src/ops/ranked_shadow_first_purchase_v1.py) reserviert
   für BUY die nichtnegative Obergrenze und für SELL den nichtnegativen Betrag
   der negierten Untergrenze auf das kalkulierte Nominal. Diese Reserve ist keine
   Zahlung. G17, Dynamic Scope, N1 und Double Play behalten ihre bisherigen Regeln.
4. **Unabhängige Stichprobe.** Erst nach vollständiger Aufnahme bei geöffnetem
   Sitzungstransport startet die [Diagnose](../../../src/ops/shadow_slot1_funding_ws_v1.py)
   einmalig einen eigenen öffentlichen EEA-Socket. Nur `funding-rate` mit der
   ausgewählten nativen ID. Bestätigung, Generation, Verbindung, Nachricht und
   Empfangszeiten bleiben zusammen. Kein Wiederanschluss, kein Ersatzpreis,
   kein Retry und keine Änderung der GET-Frequenz. Der erste passende reguläre
   Empfang ab Kenntnis des Pushs bestimmt den Vergleich. Originale lesen und
   Ergebnis schreiben erfolgt nach der Sitzung. Die Diagnose liegt außerhalb
   des Sitzungsbundles. Fehlende oder unprüfbare Belege ergeben keinen Nachweis.
5. **Lernen.** A erwartet weiterhin eine zulässige Rückmeldung, ursprüngliche
   DDO-Entscheidung und die spätere O4-Messung mit 120 finalen Mark-Minuten.
   B prüft die simulierte Kapitalbindung sowie die tatsächlichen Modellbuchungen
   aus dem Portfolio. Das Modell hat standardmäßig einen Funding-Satz von null.
   Weder ein neuer Satz noch die Reserve, die Probe oder ein O4-Preisreturn
   belegen angefallene Funding-Kosten. Der Vergleich von erwarteter und beobachteter
   Funding-Belastung im Learning Master Runbook bleibt damit offen. Es entsteht
   kein zusätzlicher Lernfall und keine Freigabe für Optimierung oder GVEF.

Die [Offline-Tests](../../../tests/ops/test_shadow_slot1_funding_v1.py) verwenden
simulierte Antworten und prüfen die Trennung von Entscheidung und Diagnose.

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

## Historische Gegenprobe vom 15.12.2026

Der frühere Auftrag 49335646858, Sitzung `scheduled-49335646858-s1` auf
`7bd503af7151fc44303e1b415f9826b0d9dc31f6`, enthielt einen XPERP. Der
Vorbereitungsbeleg und drei vollständige Aufnahmen mit Empfangsbeleg
bestanden die Prüfung von Hash, Identität, Raten und Zeitfenster zum
jeweiligen Empfang. Für die Offline-Gegenprobe wurde aus einer älteren
Antwort eine synthetische Push-Nachricht gebildet. Der Vergleich mit dem
nachfolgenden archivierten GET ergab `MATCH`. Das prüft den Leser und
belegt keinen damaligen WebSocket-Empfang.

Die 1.379 abgelaufenen Aufnahmen endeten laut jeweils letztem protokolliertem
Abruf 1.283-mal beim Index, 54-mal beim Funding, 29-mal beim Open Interest,
achtmal beim Ticker und fünfmal beim Buch. Die letzten drei Gruppen enthielten
42 Funding-Dateien ohne vollständigen Empfangsbeleg. Sie bleiben ausgeschlossen.
Alle Abrufe teilen sich die Frist. Die letzte Quelle allein belegt keine Ursache.
Die Funding-Probe behebt keinen Engpass im Indexabruf.
