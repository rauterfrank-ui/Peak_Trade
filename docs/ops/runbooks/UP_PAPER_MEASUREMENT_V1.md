# Begrenzter UP-Paper-Messlauf

Der Messlauf verwendet den datierten UP-Future `UP-USD_UM_XPERP-310919`. Die archivierte Paper-Zuweisung lag auf Lane 2. Die neue Session benötigt ihre eigene zur Startzeit gültige Auswahl, die N5-Belegung, den sitzungsbezogenen virtuellen Kontoeröffnungsbeleg und die dazu passende Cap24-Bindung. Die bisherige Session `rang_lane_2_20261123_p01` ist geschlossen. Ihre erneuerte Auswahl endete am 23. November um 09:50:09 UTC.

## Vorbereitung und spätere Auswertung

Der Offline-Befehl erzeugt den Plan auf stdout. Der datierte UP-Messstarter akzeptiert technisch genau ein einstündiges Messfenster. Diese Vorgabe betrifft die Aufzeichnung für diesen Versuch.

```sh
./scripts/pt scripts/ops/up_paper_measurement_v1.py plan \
  --session up_paper_ws_20261123_p02 --seconds 3600 \
  --parent "$MESSVERZEICHNIS" --slot-config "$NEUES_PAPER_PROFIL"
```

Das Messverzeichnis ist ein bestehender, isolierter Ordner außerhalb des Repos. Der Sessionordner, sein Eingabeordner und der Messordner müssen dort neu sein. Ohne neue Originale bleibt der Plan im Status `AWAITING_SESSION_BOUND_PAPER_SLOT_AND_CAP24`. Eine alte Session-ID, eine abgelaufene Auswahl oder eine fremde Bindung werden abgewiesen. Der gebundene Plan enthält Dauer, Prozessargumente, Datenpfade und die beiden Auswahldigests.

Erst bei einem separat beauftragten Lauf verwendet der Operator denselben Aufruf mit dem Unterbefehl `start`. Dieser prüft die Originale erneut. Er startet zuerst den öffentlichen Recorder auf demselben Host. Innerhalb von 30 Sekunden müssen beide Abonnements bestätigt sein und ein frischer Markpreis sowie ein aus dem Snapshot aufgebautes Buch vorliegen. Erst dann läuft der begrenzte Paper-Treiber parallel. Der Recorder hat 60 Sekunden mehr Laufzeit. Paper verwendet seine vorhandenen Marktdatenquellen und Schutzgrenzen. Die WebSocket-Aufzeichnung dient dem Vergleich. Der detaillierte Python-Profiler bleibt aus.

Nach Abschluss liest dieser Offline-Aufruf die versiegelten Buchungen, die Bestätigungszeitpunkte und das WebSocket-Protokoll:

```sh
./scripts/pt scripts/ops/up_paper_measurement_v1.py report \
  --run-root "$MESSVERZEICHNIS/up_paper_ws_20261123_p02-paper/up_paper_ws_20261123_p02" \
  --evidence "$MESSVERZEICHNIS/up_paper_ws_20261123_p02-measurement"
```

## Datenherkunft und Zuständigkeit

### Einzelstart von Paper auf Ranking-Slot 2

Für einen instrumentoffenen Einzelstart liest die Vorbereitung die bereits veröffentlichte N5-Belegung von `LANE_2`. Topologie, Ranking und Universum müssen zusammengehören und zur Revision des Checkouts passen. Das neue Sitzungsziel liegt unter einem bestehenden isolierten Ordner. Der letzte Pfadbestandteil ist die Sitzungs-ID. Bei der Vorbereitung liest der Paper-Producer öffentliche Marktdaten und erstellt den virtuellen Kontoeröffnungsbeleg und die Cap24-Bindung dieser Sitzung.

```sh
./scripts/pt -m scripts.ops.slot2_paper_v1 prepare --run-root "$SITZUNGSZIEL" \
  --topology-root "$N5_TOPOLOGIE" --ranking-root "$CAP22" --universe-root "$CAP21"
```

Der gesonderte Start liest die Belege aus dem zum Sitzungsziel gehörenden Vorbereitungsordner und prüft die Auswahlfrist erneut. Er startet ausschließlich den Paper-Host auf Slot 2. Die Dauer begrenzt die Beobachtung dieser Sitzung. Fachlich bleibt das Instrument auch über beliebig viele Handelszyklen auf dem Slot, solange es sich bewährt und kein qualifizierter Austausch erfolgt. Positionsalter allein begründet keinen Paper-Exit. Der eigenständige Paper-Host deaktiviert diese Altersgrenze für die belegte Position bei jeder Auswertung auf Slot 2, auch nach einem Wiederanlauf.

```sh
./scripts/pt -m scripts.ops.slot2_paper_v1 start --run-root "$SITZUNGSZIEL" --duration-seconds 600
```

Nach einer Unterbrechung kann der Bediener die offene Paper-Position auf derselben Revision und unter demselben Sitzungsziel wieder aufnehmen. Der Treiber gleicht die gespeicherte Vorbereitung mit dem Sitzungsprofil ab und liest die gebuchte Position und das virtuelle Konto aus der Sitzung. Die Frist ergibt sich aus der ursprünglichen Startzeit und Dauer. Bei abgelaufener Frist endet die Messung mit dem vorhandenen Positionsstand.

```sh
./scripts/pt -m scripts.ops.slot2_paper_v1 resume --run-root "$SITZUNGSZIEL"
```

Liegt beim eigenständigen Wiederanlauf von Slot 2 ein gespeicherter Einstiegsplan ohne Abschlussbeleg vor, gleicht Paper die ursprüngliche Entscheidung, den zugelassenen Fill und das virtuelle Startkonto mit den vorhandenen Episoden- und Cursorbelegen ab. Der Fill trägt weiterhin die ursprüngliche Kennung, Menge, Gebühr und Ausführungszeit. Nach geprüftem Kontostand vervollständigt Paper die C1-Veröffentlichung und den Buchungsbeleg. Bei widersprüchlichen Belegen stoppt der Wiederanlauf. Die ursprüngliche Fensterfrist gilt weiter.

**Buchungsgrenze bei einer Netto-Umkehr auf Slot 2.** Der L10-Wechsel bleibt im Cursor an die offene Positionsepisode und den ursprünglichen Wechselzyklus gebunden. Verbindlich wird der virtuelle Fill mit dem unveränderlichen Buchungsbeleg im Sitzungsordner `reversals`. Er enthält den Umkehrplan, den Fill und den Prüfdigest der Kontobuchung.

- **Abbruch vor dem Speichern des Buchungsbelegs:** Beim Wiederanlauf gilt die bisher gebuchte Position. Ein erneut geliefertes, bereits verarbeitetes Markpaket führt zu `WAITING_FOR_NEW_MARK`. Mit dem nächsten frischen Paket prüft Paper denselben ausstehenden Wechsel auf Ausführbarkeit. Gebucht wird erst bei erfolgreicher Prüfung zu den dann belegten Konditionen. Der ursprüngliche Wechselzyklus bleibt auch für die Zeitmessung maßgeblich.
- **Abbruch nach dem Speichern des Buchungsbelegs:** `resume` liest den ursprünglichen Fill samt Kennung, Preis, Menge, Gebühr und Ausführungszeit zurück, prüft das Accounting und vervollständigt bei Bedarf die Folgeepisode. Der Fill zählt genau einmal. Auch die erneute Lieferung des Auslösepakets erzeugt keine weitere Buchung.

**Wiederanlauf nach Fensterende.** Maßgeblich sind Startzeit und Dauer aus der ursprünglichen `window.json`. Ist diese Frist abgelaufen, schließt `resume` die Sitzung mit `WINDOW_ENDED_OCCUPIED` ab. Fehlt der Buchungsbeleg der ausstehenden Umkehr, gehen die bisherige Position und ihr gebuchter Kontostand in den Abschluss ein. Liegt der Beleg vor, übernimmt der Abschluss den darin gespeicherten Fill genau einmal und weist die daraus entstandene Position und Equity aus. Dabei entfällt der Abruf weiterer Marktpakete. Bereits vorhandene Bestätigungszeitpunkte bleiben erhalten. Ein erneuter Wiederanlauf liefert denselben Abschlussbeleg.

Beim Einstieg aus einer flachen Position begrenzt Slot 2 die vorgeschlagene native Kontraktmenge auf die größte gedeckte Menge im Losraster. Die Rechnung verwendet beide Seiten desselben Orderbuchs, die nachteilig tickgerundeten Preise, Gebühren und Slippage für Einstieg und Ausstieg sowie die Reserve für das nächste Funding. Sowohl das verfügbare Budget als auch die Verlustgrenze einschließlich Kosten müssen ausreichen. Passt das Mindestlos nicht, bleibt der Slot flach. Die finale Menge kommt aus der kanonischen Mengenrechnung. Vor der virtuellen Buchung prüft Paper die Liquidität, die Frische der Marktdaten und das Budget für genau diese Menge erneut.

**Funding im virtuellen USDT-Konto von Slot 2.** Hält die Sitzung zum Abrechnungszeitpunkt eine offene Position in einem linearen USDT-Kontrakt mit Funding, verwendet Paper den realisierten Satz aus der Funding-Historie des gebundenen Instruments. Als Preisbasis dient der Schluss-Mark der unmittelbar vor der Fälligkeit abgeschlossenen, bestätigten Minutenkerze. Fehlen die Abrechnungsbelege, wartet Paper auf die Daten. Der laufende Funding-Satz und die beim Sizing eingeplante Kostenreserve lösen keine Kontobuchung aus.

Bei fälligem Funding unterscheidet Slot 2 zwei Fälle:

- Fehlt der realisierte Satz im Eintrag der Funding-Historie, bleibt die Abrechnung mit `FUNDING_WAIT` und dem Grund `ZKP_PAPER_SETTLEMENT_EVIDENCE_PENDING` offen.
- Ist die für den Schluss-Mark benötigte Minutenkerze noch unbestätigt und liegt G17 dadurch hinter der bestätigten C1-Minute, weist die Marktdatenprüfung das Paket mit `ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH` ab. Es erreicht die Funding-Abrechnung nicht.

In beiden Fällen bleiben das virtuelle Konto, die Position und die Fill-Anzahl beim bisherigen Stand. Sobald ein zulässiges Paket beide Belege für dieselbe Fälligkeit liefert, bucht Paper das Funding einmal. Auch nach einem Wiederanlauf und erneuter Lieferung der Daten bleibt es bei diesem Betrag.

Der Betrag in USDT ergibt sich aus Kontraktmenge × Kontraktgröße × Schluss-Mark × realisiertem Satz, für Long mit umgekehrtem Vorzeichen. Bei positivem Satz zahlt Long und Short erhält eine Gutschrift. Bei negativem Satz erhält Long eine Gutschrift und Short zahlt. Meldet die Funding-Historie ausdrücklich 0 % und liegt der bestätigte Schluss-Mark vor, schließt Paper die Fälligkeit für beide Positionsseiten mit einem Funding-Ereignis über 0 USDT ab. Funding-PnL und Equity bleiben dabei gleich. Fehlt der realisierte Satz, bleibt die Fälligkeit offen.

Der Beleg im Sitzungsordner `funding` bindet das Ereignis an Instrument, Fälligkeit und Positionsepisode. Nach einem Abbruch unmittelbar nach dem Speichern übernimmt `resume` den Betrag genau einmal in Funding-PnL und Equity. Erneut gelieferte Daten zur selben Fälligkeit erzeugen keine zweite Buchung. Die Funding-Buchung selbst erhält Positionsseite, Menge, Einstiegspreis und Fill-IDs.

**Zwei aufeinanderfolgende Fälligkeiten und nächste L10-Umkehr.** Bleibt die Position über zwei Fälligkeiten offen, erhält jede ihre eigene Funding-ID und ihren eigenen Betrag in USDT. Nach einem Prozessabbruch unmittelbar nach der zweiten Buchung übernimmt `resume` in derselben Sitzung beide Beträge in Funding-PnL und Equity. Beim erneuten Empfang des zweiten Pakets bleiben Konto, Position und Einstiegs-Fill erhalten. Der nächste ausführbare L10-Wechsel erzeugt genau eine Netto-Umkehr. Wird auch dieser Mark erneut geliefert, bleiben der gebuchte Kontostand und die beiden Fill-IDs erhalten.

Der AKE-Regressionstest simuliert zwei Fälligkeiten im Abstand einer Stunde mit realisierten Sätzen von 0,12 % und 0,07 %. Bei 71 Long werden 0,028599084 und 0,018680739 USDT abgebucht. Nach dem Wiederanlauf stehen 24,676301077 USDT im Konto, nach der Umkehr 70 Short und 24,602584327 USDT. Bei 75 Short werden 0,030089700 und 0,015441825 USDT gutgeschrieben. Nach dem Wiederanlauf stehen 24,768314025 USDT im Konto, nach der Umkehr 74 Long und 24,691689775 USDT.

### Quellen des UP-Messlaufs

Bei einer vorbereiteten N5-Paper-Sitzung auf Slot 2 schreibt der Treiber für jede neu bestätigte Netto-Umkehr einen Zeitbeleg im Unterordner `confirmations` der Sitzung. Der UP-Messstarter verwendet für UP weiterhin sein zugewiesenes Messverzeichnis. Der Beleg bindet beide Host-Uhren an Sitzung, Lane, natives Instrument, Cap24-Auswahl, ursprünglichen Wechselzyklus, Fill und Ausführungsmark. Der Zeitstempel entsteht nach dem Accounting-Readback und der Veröffentlichung der Folgeepisode. Eine spätere Wiederaufnahme ergänzt keinen fehlenden historischen Zeitpunkt. Im Replay historischer Marktdaten liegt der Host-Zeitpunkt am Tag der Wiederholung. Eine Laufzeit ab dem ursprünglichen Börsenzeitpunkt lässt sich nur bei zeitgleicher Aufnahme messen.

Der UP-Paper-Messlauf gehört zum Testbetrieb. Der Paper-Treiber liest die öffentlichen OKX-Daten selbst. Der parallele WebSocket-Recorder liefert die unabhängige Zeitreferenz. Buchungen, Accounting und Messbericht bleiben im Sitzungsverzeichnis beziehungsweise im zugehörigen Messverzeichnis.

Der [geplante GitHub-Forschungslauf](../../../.github/workflows/scheduled-offline-research.yml) liefert öffentliche ETH-Marktdaten als `market-input` an die eigenständige Offline-Forschung. Das Ergebnisartefakt `offline-research` gehört zum Lernkreislauf. Modellierte Paper-Messungen eines Forschungsversuchs behalten dort ihre Forschungsherkunft. Die [Bereichsgrenze](../specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md) schließt gewöhnliche Slotarchive als Eingang aus.

Historisch koppelte der UP-Spezialstarter einen GVEF-Begleiter an dieselbe Paper-Sitzung. Seit der Entkopplung vom 29. November 2026 weist der Forschungsworker diesen Kampagnentyp ab.

## Was die 300 ms messen

- Die Hauptkennzahl beginnt beim Börsenzeitstempel des Markpreises, der den ursprünglichen L10-Wechsel ausgelöst hat. Sie endet unmittelbar nach der Rückgabe der bestätigten virtuellen Buchung, einschließlich Accounting-Readback und Nachfolgeepisode. Die Wartezeit eines zurückgestellten Wechsels zählt mit.
- Eine zweite Kennzahl beginnt beim tatsächlich zur Ausführung verwendeten Markpreis. Beide Kennzahlen enthalten einen möglichen Uhrversatz zwischen Börse und Host. Ein späterer Wiederanlauf erzeugt keinen nachträglichen Bestätigungszeitpunkt.
- Für einen passenden WebSocket-Markpreis wird zusätzlich der monotone Abstand vom Empfang bis zur Bestätigung auf demselben Host ausgewiesen. Fehlende zeitlich passende Originale, fremde Hosts und mehrdeutige Markpreiskorrekturen lassen diese Kennzahl offen. Die Auswertung nennt die Anzahl versiegelter Buchungen, messbarer Bestätigungen und Zeitpunkte innerhalb von 300 ms.
- Bei verzögerten Wechseln prüft der Vergleich den ersten beobachteten Zeitpunkt, an dem die ursprüngliche native Wechselmenge Spread, Slippage, ausführbare Tiefe und ADV-Beteiligung erfüllt. Lücken und Sequenzbrüche bleiben im Bericht sichtbar. Ob zu diesem Zeitpunkt auch alle anderen Einstiegsvoraussetzungen erfüllt waren, erfordert deren eigene Originale.

## Vorarbeiten vom 23. November

Bei neun archivierten Wechseln lagen die drei sofort ausführbaren im zweimaligen Offline-Replay nach Wiederverwendung des validierten DDO-Append-Index zwischen 102,09 und 167,77 ms ab Signal. Die sechs verzögerten Fälle hatten 119 Abrufe. Davon waren 102 liquiditätsbedingt gesperrt, elf technisch blockiert und sechs gebucht. Zwischen den historischen Abrufen lagen bis zu 13 Sekunden. Für 38 der 119 Abrufe genügten fünf Stufen auf mindestens einer Buchseite nicht. Der Recorder verwendet deshalb den öffentlichen Kanal `books`; die Auswertung verwendet wie der Paper-Treiber höchstens 50 Stufen je Seite.

Der Shadow-Erstkauf führt die native Sizingmenge und modellierte Kosten zum Slot-Budget-Owner. Für Slot 1 ist der getrennte Swap `UP-USDT-SWAP` vorgesehen. Das archivierte PIEVERSE-Mindestlos auf Slot 4 lag bei 34,80 USDT vor Kosten. OL auf Originalrang 6 hatte einen Mindestgegenwert von 0,320300 USDT. Für den vorbereiteten Ersatz mit maximal 10 USDC einschließlich Kosten fehlen die wirksame N5-Nachfolge und ihre Cap23-/Cap24-Bindung. Der historische Gegencheck mit geöffnetem Vorgänger ergab einen ausstehenden Ersatz. Der Kontrollfall ohne Vorgänger ist getrennt ausgewiesen.

[Historische Prüfergebnisse und Originaldigests](../evidence/UP_PAPER_SHADOW_PREPARATION_20261123.json) · [Offline-Prüfer für die OL-Übergabe](../../../scripts/ops/replay_ol_slot4_handoff_v1.py) · [Messprogramm](../../../scripts/ops/up_paper_measurement_v1.py)
