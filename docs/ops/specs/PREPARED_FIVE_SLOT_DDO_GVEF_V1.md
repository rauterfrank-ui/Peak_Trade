---
docs_token: DOCS_TOKEN_PREPARED_FIVE_SLOT_DDO_GVEF_V1
status: active
runtime_authorization_effect: NONE
---

# Fünferlauf im Testbetrieb und spätere Belegauswertung

Der Offlineaufruf `./scripts/pt -m scripts.ops.prepared_five_slot_run_v1 --preparation-folder <Ordner>` prüft die ursprünglichen Zuweisungen, die fünf Producer und ihre getrennten Sitzungen. Für Paper und Shadow prüft er die zugewiesenen Sitzungen und Archivpfade, für BTC die Konfiguration des Testnet-Handelshosts. Er erzeugt JSON auf stdout. T0 bleibt ungebunden; kein Schlüsselbund-, Konto-, Netzwerk- oder Orderzugriff und kein angelegtes BTC-Laufziel gehören zur Vorbereitung. Ein schmutziger Checkout wird als `SOURCE_INTEGRATION_PENDING` ausgewiesen.

Die feste Folge ist UP-USDT-SWAP Shadow ab Minute 0 für 120 Minuten, UP-USD_UM_XPERP-310919 Paper ab Minute 20 für 120 Minuten, BTC-USD_UM_XPERP-310328 TESTNET ab Minute 40 für 60 Minuten, PIEVERSE-USDT-SWAP Shadow ab Minute 60 für 120 Minuten und OL-USD_UM_XPERP-310912 Paper ab Minute 80 für 60 Minuten. Die Versätze sind früheste Aufrufzeiten. Fehlende gültige Einstiegszulassung führt zum Warten bis zur ausdrücklich angegebenen Aufnahmefrist; weder Ersatzinstrument noch PENDING-Zuweisung entstehen. Verzögerungen verschieben den tatsächlichen Sitzungsbeginn und werden nicht als nachgewiesene gemeinsame Belegung ausgegeben.

## Später frisch zu erzeugende Eingänge

Nach einer gesonderten ausdrücklichen Startfreigabe liefern diese Aufrufe die Originale für jeden Einstieg:

1. `scripts.ops.capture_five_slot_entry_market_v1 --output-dir <neuer Quellenordner> --expected-repository-sha <freigegebener Merge>` erfasst ausschließlich öffentliche OKX-EEA-Daten. Die vollständige zulässige Kandidatenmenge erreicht den ursprünglichen Cap22-Produzenten; keine verkürzte Rangliste wird erfunden.
2. `scripts.ops.prepare_five_slot_entry_selections_v1 --preparation-folder <Ordner> --quellordner <Quellenordner>` erzeugt am Original-Cap23-Pfad eine Folgeauswahl für die feste ursprüngliche Slotbelegung. Historische N5-Revision und neue Produktionsrevision bleiben getrennt. Die Consumer prüfen beide Originalquellen und den vollständigen Policy-Replay. Der Konfigurationsdigest enthält die Revision und darf beim expliziten Revisionswechsel deshalb wechseln. Alte Gültigkeitsfristen werden nicht verlängert.
3. Shadow verwendet `scripts.ops.prepare_ranked_shadow_entry_v1 --slot-folder <LANE> --selection-root <Quellenordner>`. Cap24 entsteht erst am ursprünglichen Entscheidungstick aus Originalportfolio und Markpreis. Die ursprünglichen I17-Preregistration-, Operator-GO-, Token- und Autorisierungsproduzenten müssen zeitgebundene Nicht-Fixture-Eingänge ausstellen. Die deaktivierte Vorlage ist keine Freigabe. G17, Funding und aktuelle Preise bleiben Original-Runtimeinputs.
4. Paper verwendet `scripts.ops.prepare_ranked_paper_entry_v1 --slot-folder <LANE> --zulassungsordner <Quellenordner> --belegordner <eigener Generationsordner>`. Es entstehen ursprüngliche Kontoeröffnung, öffentliche USDC-Umrechnung und Cap24. USD-Markpreis und USDC-Anfangskapital werden nicht gleichgesetzt.
5. `scripts.ops.publish_five_slot_entry_v1 --plan <Plan> --lane <LANE> --slot-config <gebundenes Profil>` prüft die tatsächliche Zulassung und veröffentlicht einen Pointer. Bei BTC wird stattdessen `--operator-start <Originalstart>` geprüft. Ein neuer Pointer ersetzt nur den Pointer; die archivierten Generationen und Originale bleiben erhalten. Ein abgelaufener Pointer wird beim tatsächlichen Consumer erneut verworfen.

Der spätere gemeinsame Aufruf lautet `./scripts/pt -m scripts.ops.prepared_five_slot_run_v1 --plan <Plan> --run --start-bundle <neues Bündel>`. Das Bündel benötigt `action=START_PREPARED_FIVE_SLOT_RUN`, den exakten `plan_digest`, ein ausdrücklich gewähltes zoniertes `t0`, `expires_at_utc` und `admission_wait_until_utc`. Es wird jetzt nicht ausgestellt. Die ursprünglichen Slot-Gates bleiben zusätzlich erforderlich. Der gemeinsame Auftrag ersetzt weder BTC-Startautorisierung noch I17-Autorisierung.

## Tatsächliche Übergaben

Die Shadow-Slots 1 und 4 starten die autorisierte I17-Beobachtung mit `observe`. Der Fünferlauf bestätigt den Abschluss nach erfolgreichem Prozessende, wenn das geprüfte Belegarchiv ein vollständiges `PASS` für dieselbe Sitzung, Revision, Beobachtungsdauer und dasselbe Instrument enthält. Ein versiegelter Abbruch zählt als offener Slot.

Die Paper-Slots 2 und 5 verwenden den ursprünglichen Paperdriver. Für den Abschluss zählen dessen erfolgreiches Prozessende, die vorgesehene Dauer in `window.json` und der Beleg `closeout.json`. `WINDOW_ENDED_BEFORE_FIRST_FILL` bezeichnet ein beendetes Fenster ohne simulierten Fill. Bei `WINDOW_ENDED_OCCUPIED` endet das Fenster mit offener simulierter Position. Ein gesetztes STOP-Signal oder ein blockierter Producer hält den Slot offen. Das Ergebnis pro Slot enthält den Archivpfad und den Abschlussstatus des Producers.

### Aufbewahrung der Testbelege

Die Belege verbleiben bei den jeweiligen Test-Slots. Der Fünferlauf führt kein Training durch. Erst der getrennte Lernprozess darf die Originale über die [ausgewiesenen Eingänge](OPERATING_MODE_LEARNING_BOUNDARIES_V1.md#schnittstellen-zwischen-testbetrieb-und-offline-lernen) prüfen und übernehmen. Für Slot 3 steht der [Offline-Archivimport](OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md#schnittstelle-vom-testarchiv-ins-offline-lernen) zur Verfügung. Ein bestätigter Slotabschluss ist für sich allein keine Lernmessung.

Slot 3 gehört zum Testbetriebssystem. Die Steuerung startet den BTC-Handel über `scripts.ops.run_btc_demo_bounded_host_v1`. Dafür braucht sie die Hostkonfiguration und einen gültigen Operatorstart für diese Sitzung. Bei der Erstellung eines neuen Plans kann sie die Hostkonfiguration aus einer älteren Vorbereitung lesen. Ein früherer Plan mit kombiniertem Lern- und Handelsstart ist für diesen Aufruf ungültig.

Der Host führt die Position und bestätigt den Abschluss. Die einmalige Anfangszuteilung beträgt 25 USDC. Die Registrierung setzt die 60-Minuten-Frist. Bis zu 120 weitere Sekunden stehen für die Abschlussbestätigung zur Verfügung. Der Fünferlauf wertet den Slot bei erfolgreichem Prozessende und einem zur Sitzung und zum Operatorstart passenden `bounded-host-progress.json` aus. Als abgeschlossen gelten `CONFIRMED_CLOSED` und `CONFIRMED_NO_ENTRY`. Letzteres bezeichnet einen Lauf ohne Einstieg. Ein unbestätigter Abschluss bleibt offen.

Der Testnet-Slot benötigt keinen Forschungsentwurf und startet keine DDO-/GVEF-Auswertung. Der frühere kombinierte Start ist stillgelegt. Bereits archivierte Handelsbelege bleiben separat lesbar.

## Quellen und begrenzte Verifikation

Der [Handelshost](../../../scripts/ops/run_btc_demo_bounded_host_v1.py) und sein [Hostvertrag](BTC_DEMO_BOUNDED_HOST_V1.md) beschreiben den BTC-Start und den bestätigten Abschluss. Die [gemeinsame Steuerung](../../../scripts/ops/prepared_five_slot_run_v1.py) und ihre [Offline-Tests](../../../tests/ops/test_prepared_five_slot_run_v1.py) zeigen die Zuordnung aller fünf Slots.

### N1 live storage at test startup and recovery

The bounded BTC Demo, XPERP Paper and I17 Shadow observation starters compare their write destinations with the N1 V2 deployment manifest before opening their writers. The five-slot dispatcher also checks the producer log before creating it. The test-side reader uses the service descriptor `de.peaktrade.n1-host.v2.plist` in the account's `Library&#47;LaunchAgents` or the same descriptor parked under `.config&#47;peak_trade`. Both descriptors reserve their manifest paths when both are present. A parked descriptor references the intended deployment manifest and has no launch effect. For an empty live slot, the operating account can park a separate owner-controlled file named `n1-live-path-reservation-v1.json` under `.config&#47;peak_trade`. Its schema is `n1.nonlive_path_reservation.v1`. The fields `checkout` and `deployment_root` reserve both directories in full, together with all paths from any service descriptors present. The file grants no runtime authority. Startup is blocked if every binding is missing or any present binding is invalid. The operating account's home is resolved from its UID.

Use disjoint directories for each test session and all of its side outputs. An equal path, a descendant or an ancestor of reserved N1 storage blocks startup. These checks apply at start and resume. A change of deployment paths during an already running test session requires separate operational coordination.
