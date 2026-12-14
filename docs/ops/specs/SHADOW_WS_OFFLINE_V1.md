# Shadow 1 und Shadow 4 im getrennten WebSocket-Vergleich

Stand 14.12.2026 auf 7bd503af7151. Der [Offline-Prüfer](../../../scripts/ops/shadow_ws_offline_v1.py)
vergleicht vollständige Eingaben im Speicher. Er hat keinen Netzwerkzugang im
Verarbeitungsweg, keinen Starter, keine Persistenz und keine Handels- oder Lernfreigabe.
Die [Tests](../../../tests/ops/test_shadow_ws_offline_v1.py) verwenden synthetische Nachrichten.

## Vertrag Shadow 1

Der Einzelstarter übernimmt nur seine eigene durch N5 und die Eintrittsprüfung belegte
Auswahl. Der Profilprüfer in `ranked_slot_run_source_v1.py` liefert die Instrumentdaten.
`Shadow1` verlangt LANE_1 und die eigene independent_shadow_session. Eine vorbereitete
Slot-4-Bindung ist ausgeschlossen. Eine erlaubte Neuauswahl desselben Instruments kann
die Auswahlreferenz ändern. Für den Vergleich beginnt dann ein neues Segment mit eigener
Bestätigung. Der Preisverlauf wird nicht eigenmächtig in einen Positionswechsel übersetzt.

## Vertrag Shadow 4

`Shadow4` verlangt LANE_4 und die vorbereitete prepared_slot4_session aus der
ursprünglich belegten Auswahl. Eine unabhängige Slot-1-Bindung ist ausgeschlossen.
Das vorbereitete Instrument bleibt maßgeblich. Eine andere Belegung braucht die
eigene bestätigte Übergabe. Ein Abbruch oder eine neue Verbindung erlaubt keinen Ersatz.

## Isolationsgrenze

Jede Instanz besitzt ihren eigenen Sitzungskontext, Verbindungskennung, Auswahlhash,
Abonnementbestätigungen, letzten Vergleich und Abbruchzustand. Die Identität des
Kontextobjekts muss bei jeder Quelle übereinstimmen, selbst bei gleichen Textkennungen.
Der unveränderliche Beleg trägt Empfangszeit, Endpunkt, Rohbytes und SHA-256.
Die Zuordnung beim Empfang ist Vertrauensgrenze. Ein nachträglich gesetztes Etikett
kann die Herkunft fremder Bytes nicht beweisen. Bei einer späteren Anbindung benötigt
jeder Starter einen eigenen Client, eigene Puffer, Fristen, Wiederanlauf- und Belegpfade.
Kein gemeinsamer Verteiler, Marktspeicher oder Rückgriff auf eine Nachbarsitzung.
Slot 3 behält ausschließlich seinen Demo-Client. Paper und private Kanäle sind ausgeschlossen.

## Vom Markt zur zulässigen Beobachtung

1. Für die native ID die beiden öffentlichen Abonnements einzeln bestätigen. Ein Ping
   reicht nicht. Nur die gebundene EEA-Adresse und die eigenen Snapshots akzeptieren.
2. mark-price liefert markPx. books5 liefert die vorhandenen ein bis fünf Stufen pro
   Seite samt nativen Mengen. Tick, Lot, Sortierung und Spread prüft PaperBookV1.
   Keine Ergänzung fehlender Tiefe. Last und Buchmitte ersetzen den Mark nicht.
3. Je Slot separat die ursprünglichen REST-Kontextdaten mitführen. idxPx gehört zum
   Basiswert. vol24h und oi sind Kontraktgrößen. Für SWAP und XPERP die Fundingrate
   samt Termin prüfen, höchstens 180 Sekunden alt und vor dem Termin. Für andere
   datierte Futures gilt die Verfallsprüfung. Fehlende Pflichtdaten sperren den Vergleich.
4. Zeitpunkt an der Börse in Unix-Millisekunden, ursprünglicher Empfang und früheste
   vollständige Verfügbarkeit in Unix-Mikrosekunden bleiben getrennt. Es gilt Ereignis
   vor oder bei Empfang und Empfang vor oder bei Auswertung. Mark, Buch und übriger
   Kurzzeitkontext folgen den bestehenden Frischeprüfungen. Keine spätere Rückdatierung.
5. FIRST_MARK ist ein Bezugspunkt. Nur steigende Mark-Zeiten erlauben eine Folgeprüfung.
   Rückläufe und abweichende Inhalte bei gleichem Zeitstempel werden zurückgewiesen.
   Mehr als zehn Sekunden schließen das Vergleichssegment. Bis einschließlich 120 Sekunden
   bleibt der Wiederaufnahmenachweis offen, darüber gilt DATA_GAP. Es gibt keine
   automatische Fortsetzung. Der bestehende Sitzungsdienst bleibt für Wiederanlauf,
   Bestätigungsreset und Abgleich vor einer weiteren Entscheidung verantwortlich.

## Grenze zur Handels- und Lernkette

Der Vergleich endet vor der Übergabe an die Sitzung. Eine spätere Integration muss
Originalquellen inklusive Kanal, Auswahl, Erfassungszeit und Rohdaten dauerhaft getrennt
belegen. Sie darf WS-Daten nicht als REST-Antworten archivieren. Erst darauf folgen
die bestehende Minutenfinalisierung, G17, Dynamic Scope, N1 und Double Play. Eine
Aufnahme ist keine Entscheidung. Die Simulation benötigt getrennte Risiko-, Buch- und
Ausführungsbelege. Keine nachgeladene Minute darf eine frühere Entscheidung ändern.

Die [Lernzulassung](../runbooks/ADMIT_SCHEDULED_LEARNING_V1.md) verlangt die bestätigte
Sitzungsrückgabe oder den belegten Abgleich. Shadow bewertet die ursprüngliche
typisierte Entscheidung per O4 über zwei volle UTC-Stunden mit 120 finalen Mark-Minuten
und der 600-Sekunden-Grenze. Das Ergebnis ist ein logarithmischer Preisreturn.
Paper bewertet abgeschlossene gebuchte Episoden in Quote nach Kosten. Fehlende
Messwerte bleiben offen. Aus dem Vergleich entsteht kein DDO-Lernfall, kein
Optimierungsauftrag und keine Rückkopplung an GVEF oder Reality Gap.

## Paper gesondert geprüft

| Starter | Vorbereitung im Lauf 49335646858 | Eigene Grenze |
| --- | --- | --- |
| Paper 2 | ACT-USDT-SWAP, REST, 50 Gebote und 50 Angebote | Slot2FundingReader und eigener Buchungscursor |
| Paper 5 | O-USDT-SWAP, REST, 50 Gebote und 50 Angebote | Slot5FundingReader und eigener Buchungscursor |

Beide Einzelstarter verwenden prepare_ranked_paper_entry_v1 und run_zkp_lane1_paper_v1.
Auch die laufende Aufnahme liest per GET. Historie und Kontext werden im belegten
Positionspfad vor Buch und Mark zusammengeführt. Der separate Tiefenrekorder ist hier
nicht angeschlossen. Die vorbereitenden Archive belegen keinen vollständigen Sitzungsverlauf.
Je Paper-Slot zunächst Empfangsalter, Ausfälle und verfügbare Tiefe messen. Bei Bedarf
Mark separat streamen und REST-Tiefe beibehalten, bis ein eigener Tiefenvergleich
für 50 Stufen einschließlich Mengen, Ausführungspreis und Teilverfügbarkeit vorliegt.
Der Funding-Übergabevertrag bleibt unabhängig davon zu prüfen.

## Nachweis und offene Grenzen

Im Lauf 49335646858 waren beide Originalprofile lesbar. Für Slot 4 wurden die zwölf
Originalantworten beider Aufnahmen gegen die Empfangsbelege geprüft. Nur für den
Offline-Vergleich erhielten Mark und Buch synthetische Kanalhüllen und Bestätigungen.
Ergebnis FIRST_MARK bei 0,8466 und DATA_GAP nach 136,829 Sekunden. Für Slot 1 stand
im geprüften Zwischenstand keine vollständige Aufnahme zur Verfügung. Die Tests
vergleichen beide Varianten mit der bestehenden REST-Auswertung auf gleichen
Testwerten. Echte Kanalformate, Verlust und Reihenfolge im Netz, echte Abonnement-
und Wiederanlaufereignisse, dauerhafte Zuordnung nach Neustart und Zeitgewinn sind offen.

`./scripts/pt -m pytest -q tests/ops/test_shadow_ws_offline_v1.py`
