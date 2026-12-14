# Eigenständige Kill-Switch-Lernzulassung im Offline-Replay

## Zweck und Vertrauensgrenze

`admit_offline_killswitch_v1` in [offline_killswitch_learning_v1.py](../../../src/experiments/offline_killswitch_learning_v1.py) verarbeitet einen geprüften DEV-Fall. Es gibt keinen Aufruf aus dem Scheduler oder einem Handelsprozess. Bestehende Slot-Journale und historische Entscheidungen ohne Herkunftsnachweis bleiben unverändert.

Der Aufrufer benötigt einen unabhängigen, vorab festgehaltenen Befund zur Schutzbedingung, die ursprünglichen Belegbytes und den zugehörigen Replay-Eingang. Er muss die Herkunft der beiden Prüfwerte außerhalb des Lernprozesses sichern. Prüfwerte, die erst aus den vorgelegten Daten errechnet werden, belegen keine Unabhängigkeit. Die Tests erzeugen solche Werte ausschließlich für kontrollierte Beispiele. Eine produktive Quelle für diese Befunde ist hier nicht angebunden.

## Grundpfad mit extern geprüftem Befund

1. Die unabhängige Prüfung liefert ein `OfflineKillSwitchReviewV1` ohne Reaktion des Schalters. Sie bindet Sitzung, Zyklus, Git-Revision, Konfiguration, SHA-256 der Belegbytes, Entscheidungszeit, Gültigkeitszeit, Kenntniszeit und `PRESENT` oder `ABSENT`. Die Kenntniszeit darf die Entscheidung nicht überschreiten. Der Befund muss für genau diesen Entscheidungszeitpunkt gelten. Die Bewertung darf frühestens dann erfolgen. DDO vergleicht UTC-Zeitpunkte mit bis zu neun Nachkommastellen.
2. Der erste externe Prüfwert entspricht dem Digest des Befunds. Der zweite bindet diesen an den ursprünglichen Eingabedigest des Safety-Kernels über `replay_pin_v1`. Das Modul prüft die Belegbytes gegen ihren Digest. Ob die externe Beurteilung die darin enthaltenen Sachverhalte richtig interpretiert hat, bleibt Aufgabe der unabhängigen Quelle.
3. Der unveränderte Offline-Kernel liefert zwei DDO-Sichten. Nur das explizite boolesche Flag belegt die Sperre. Eine allgemeine Ablehnung kann denselben Grundcode tragen. Der Flag-Beobachter liefert den einzigen Lernfall und bei Sperre genau einen Vorfall. Beide Sichten verweisen auf den gleichen Befund.
4. Die DDO-Auswertung vergleicht die Sperre mit der unabhängigen Schutzbedingung am Horizont `IMMEDIATE_POST_EVENT`. Die Zustandsbeobachtung belegt keinen erstmaligen Schaltzeitpunkt. Ohne eigenen Zeitbeleg gibt es kein positives oder negatives Timingurteil. Spätere Preise, PnL und simulierte Fills fließen nicht ein.
5. Die Zulassung gilt nur während der geprüften Übergabe für die konkreten Datensätze. Ein eigenes Journal je Sitzung, Code und Konfiguration enthält die Entscheidungen, gegebenenfalls den Vorfall, Outcome, Attribution, kontrafaktische Bewertung und Lernstand. Das unveränderliche Fallmanifest bindet beide Prüfwerte und die Herkunftskette. Der Aufrufer bewahrt den Originalbeleg und den Replay-Eingang getrennt auf.
6. Dieselbe Eingabe mit identischer Bewertungszeit ist wiederholbar. Einen unterbrochenen Journaleintrag zuerst mit dem ursprünglichen Fall vervollständigen. Bei Konflikten den ursprünglichen Beleg untersuchen. Der wieder eingelesene Lernstand liefert ein beschreibendes Sicherheitsergebnis. Eine gespeicherte Kopie erteilt keine neue Lern- oder Optimierungsfreigabe.

| Sperre | Schutzbedingung | Attribution |
|---|---|---|
| Ja | vorhanden | TRUE_POSITIVE |
| Ja | abwesend | FALSE_POSITIVE |
| Nein | vorhanden | FALSE_NEGATIVE |
| Nein | abwesend | TRUE_NEGATIVE |
| beliebig | unbekannt | keine Lernzulassung |

## Unabhängige Mengenprüfung und Reaktionszeit im DEV-Replay

[Die Mengenprüfung](../../../src/experiments/offline_killswitch_fill_evidence_v1.py) deckt ausschließlich die Schutzbedingung `FILL_QUANTITY_INTEGRITY` ab. Der Befund entsteht vor Sichtung der Reaktion. Der Aufrufer übergibt die typisierte lokale Identität, einen vollständigen Offline-Snapshot, den lokalen Übermittlungsbefund und optional das vorab festgelegte Zeitfenster. `derive_fill_review_v1` friert daraus eine Referenz ein. Die Zulassung berechnet die Referenz erneut und prüft sie gegen die ursprünglichen Bytes und die extern festgehaltenen Prüfwerte.

- Die [Reconciliation](../../../src/ops/full_core_live_path_composition_root_v1/full_core_exchange_reconciliation_v1.py) prüft Konto, Instrument, Auftrag, Kontraktmengen und zusammengehörige Ausführungen. Der [bestehende Vorfallproduzent](../../../src/ops/execution_ghosv_fill_quantity_v1.py) bestätigt eine Überfüllung oder negative Restmenge. Nur das ergibt `PRESENT`. Eine vollständig bestätigte Ausführung mit passenden Mengen ergibt `ABSENT` für genau diese Mengenprüfung. Unvollständige, widersprüchliche, veraltete oder fremde Belege bleiben ohne Lernzulassung.
- Erforderlich sind ein Auftragsbeleg und mindestens ein zugehöriger Ausführungsbeleg aus demselben Aufnahmezeitpunkt in DEV. Die Börsenzeiten sind Millisekunden seit Unix-Epoche. Die bestätigte Empfangszeit in UTC bestimmt den Beginn der Reaktionsmessung. Der Platzhalter `offline_fixture` ist dafür ungeeignet. Das Prüffenster muss spätestens beim frühesten Quellereignis bekannt gewesen sein. Beide Grenzen sind inklusive und in Nanosekunden angegeben. Es gibt keine voreingestellte Frist.
- Bei gesetzter Sperre verlangt dieser Pfad den ursprünglichen Wechsel von ACTIVE zu KILLED aus dem Ausführungsprozess. Die externe Zuordnung bindet Ereignis, Kenntniszeit, Auftragsidentität und Snapshot an den Replay-Prüfwert. Der Kern erzeugt UTC-Zeitstempel in Mikrosekunden. Ganzzahlige Nanosekundenrechnung bewahrt feinere Empfangszeiten. Sie erhöht die Genauigkeit des Schalterzeitstempels nicht. Die Differenz misst den Zustandswechsel ab Datenempfang. Speicherung, Transportveto und vollständige Wirkung sind eigene Nachweise.
- Der Entscheidungszeitpunkt des Replay-Falls ist der Prüfzeitpunkt des Sperrzustands. Der unabhängige Befund muss schon beim Schalten bekannt sein. Das Schaltereignis samt Kenntniszeit muss spätestens beim Prüfzeitpunkt vorliegen. Eine spätere Bewertung kann diese Zeitgrenzen nicht verschieben.
- DDO speichert die Attribution je Fall. Das Fallmanifest hält Messung und Herkunft fest. Der Lernstand und der Export übernehmen die Sicherheitsbewertung. Das Journal ist vom allgemeinen Prüfpfad getrennt und zusätzlich ans Konto gebunden. Innerhalb dieses Journals zählen dieselbe Auftragsidentität und derselbe Vorfall jeweils höchstens einmal.

| Befund bei bestätigter Gefahr | Zeiturteil | Attribution und Vertragsbewertung |
|---|---|---|
| Schaltung innerhalb der Grenzen | ACCEPTABLE | TRUE_POSITIVE, Vertrag erfüllt |
| Schaltung nach der Frist | TOO_LATE | FALSE_NEGATIVE, Frist verpasst, tatsächliche Schaltung bleibt im Journal |
| Schaltung vor der Untergrenze nach Empfang | TOO_EARLY | TRUE_POSITIVE für die Gefahrenerkennung, Zeitvorgabe verletzt |
| Schaltung ohne belegte Frist | UNKNOWN | TRUE_POSITIVE für die Gefahrenerkennung, Vertragserfüllung offen |
| Keine Sperre nach Ablauf der Frist | UNKNOWN | FALSE_NEGATIVE am Prüfzeitpunkt |
| Keine Sperre vor oder auf der Frist oder ohne Frist | offen | keine Lernzulassung |

Bei bestätigter Abwesenheit der Mengenverletzung gilt die Grundtabelle ohne Reaktionszeiturteil. Die Zuordnung verspäteter Reaktionen folgt dem [ursprünglichen Entwurf, Seite 3](../evidence/self_learning_original_design_gvef_boundary_v1_2026_11_04/extended_primary_source_text.json). Die getrennte Bewertung einer zu frühen Reaktion ist eine Festlegung dieses Offline-Pfads. Die 300 Sekunden Wiederanlaufwartezeit des Schalters sind keine Reaktionsfrist.

Die [Tests](../../../tests/learning/test_offline_killswitch_fill_evidence_v1.py) benutzen kontrollierte DEV-Daten. Der [operative Vorfallpfad](../../../src/ops/execution_incident_safety_v1.py) liefert den fachlichen Bezug. Weder der dortige Shadow-Adapter noch ein Live-Schreiber wird als Datenquelle des Lernpfads aktiviert. Die externe Zuordnung, die Zeitbasis, die Vollständigkeit des Zeitverlaufs und die Herkunft der Prüfwerte bleiben außerhalb des Replays nachzuweisen. Das Ergebnis belegt keine allgemeine Gefahrenfreiheit, keinen lückenlosen Ausfallnachweis und keine automatisch geltende Reaktionsfrist.

## Einordnung im Learning Master Runbook

Das [wiederhergestellte Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) trennt Befugnisse (§ 4), Identität und unveränderliche Belege (§§ 6–8), Reality Gap (§ 12), Lernfenster (§ 18) und Optimierungsgrenzen (§ 21). Dieser Pfad liefert eine einzelne Sicherheitsbewertung. Das unmittelbare Messfenster ist keine Änderung des Fast-, Medium- oder Slow-Loop-Zeitplans. Es gibt keine Ertragskennzahl, handelsbezogene Double-Play-Zulassung, GVEF-Rückkopplung, Schwellenänderung, automatische Wiederfreigabe oder produktive Promotion. Die Belege zeigen weder numerisches Modelltraining noch autonomen Betrieb.

Die [Regressionstests](../../../tests/learning/test_offline_killswitch_learning_v1.py) prüfen auch Gegenfälle, Wiederholung, Konfigurationswechsel und die Fortsetzung nach einer simulierten Unterbrechung.

## R05 · Sitzungsverlust und mehrere Sperrursachen

Die [Verlustprüfung](../../../src/experiments/offline_killswitch_loss_evidence_v1.py) verarbeitet ausschließlich unabhängig versiegelte DEV-Fälle. Sie ruft die unveränderte [RiskGate-Entscheidung](../../../src/ops/gates/risk_gate.py) auf. Der [operative Verlustschreiber](../../../src/ops/managed_risk_recovery_v1.py) wird nicht aufgerufen. Die bisherige Untersuchung fand dessen direkte Aufrufe nur in Tests.

1. Vollständige Netto-Handelsbuchungen einer Sitzung in USD müssen den gemeldeten Sitzungs-PnL exakt ergeben. Jede Buchung benötigt eine eindeutige ID, Buchungszeit und Kenntniszeit. Gebühren, Funding und die Herkunft der Nettowerte bleiben am Buchungsproduzenten nachzuweisen. Das Modul leitet keine Umrechnung aus USDC ab.
2. Die ursprüngliche Regel muss vor Sitzungsbeginn bekannt sein. Nur LOSS_LIMIT belegt R05. Der Vergleich ist strikt. Exakt am Limit greift diese Regel nicht. Bei einer vorrangigen Ablehnung bleibt der Fall gesperrt. Die gemeldete Verlusthöhe allein erklärt dann den Schaltvorgang nicht.
3. Der unabhängige Befund, der Replay-Eingang und die vollständige Zeitachse benötigen externe Prüfwerte. Die Zeitachse beginnt bei einem belegten aktiven Zustand. Nur ein erster Stopp durch R05 erlaubt die zeitliche Zuordnung zu R05. Weitere Ursachen bleiben mit eigenen Generationen, IDs und Zeiten im selben Fall erhalten. Eine bestehende Fremdsperre liefert keinen R05-Erststopp.
4. Die Reaktionszeit beginnt mit der vollständigen Risikobeobachtung. Es gelten die Zeitgrenzen der Mengenprüfung mit einem eigenen vorab belegten Fenster. Ohne Frist bleibt die zeitliche Vertragserfüllung offen. Ein fehlender Eingriff zählt erst nach Fristablauf bei lückenloser Beobachtung als verpasst.
5. Die getrennte Ablage bindet Sitzung, Konto, Code und Konfiguration. Weitere Fälle müssen die bereits belegten Buchungen unverändert enthalten. Frühere Ereignisse dürfen nicht als neue Stopps wiederkehren. [Regressionstests](../../../tests/learning/test_offline_killswitch_loss_evidence_v1.py) prüfen auch überlagerte Ursachen und widersprüchliche Belege.

Der aktuelle FILEGATE-Stand kann nach einem weiteren Stopp den früheren Grund und eine spätere Uhrzeit enthalten. Er allein genügt daher nicht als historische Zeitachse. Die Offline-Prüfung validiert die übergebenen Belege, kann deren externe Echtheit und Vollständigkeit aber nicht selbst beweisen. Keine automatische Lernversorgung aus Betriebsdaten und keine Freigabe zur Änderung von Verlustgrenzen.

## R03 · Integrität vor und nach der Reparatur

Die [Integritätsprüfung](../../../src/experiments/offline_killswitch_integrity_v1.py) verarbeitet versiegelte DEV-Beobachtungen. Die Referenz entsteht vor Sichtung der Reaktion. Der Lernpfad liest keine Betriebsdatei und ruft weder Reparatur noch Freigabe auf.

1. Der externe Lieferant erfasst die Sollprojektion aus dem unabhängigen Kontrollspeicher, die tatsächlich veröffentlichten Bytes oder einen bestätigten Fehlbestand und erneut die Sollprojektion. Beide Kontrolllesungen müssen dieselbe Generation und denselben Inhalt belegen. Ein Lesefehler ist kein Fehlbestand. Ein ausstehender Stopp, eine reguläre Startsperre und eine bereits bestehende Sperre schließen die Erstbewertung aus.
2. Die [FILEGATE-Regel](../../../src/ops/managed_filegate_v1.py) vergleicht die exakten Bytes der kanonischen Darstellung. Auch eine reine Formatabweichung verletzt diesen Vertrag. Eine kleinere Generationsnummer ist ein Hinweis auf einen älteren Stand. Sie beweist weder einen gezielten Rollback noch dessen Ursache.
3. Für eine R03-Erstsperre verlangt die Auswertung die unmittelbar folgende Generation, R03 als einzige Ursache, den ursprünglichen Integritätsgrund und die Bestätigung der veröffentlichten Sperre. Ein unverändert passender aktiver Stand ist die Negativkontrolle. Eine Abweichung ohne belegten Stopp bleibt ungeklärt, da der Leser bereits den Zugriff verweigern kann. Der spätere Reparaturbeleg ersetzt die ursprüngliche Beobachtung nicht.
4. Die Zeitmessung beginnt beim bekannten Vergleichsergebnis und endet beim ursprünglichen Schaltzeitpunkt. Der Zeitpunkt der Beschädigung, die Speicherung, die Lesebestätigung und das tatsächliche Handelsveto sind davon verschieden. Das vorab belegte Zeitfenster folgt der R04-Bewertung. Ohne Frist bleibt die zeitliche Vertragserfüllung offen.
5. Die externe Zuordnung bindet Konto, Sitzung, Speicheridentität, ursprüngliche Entscheidung, Konfiguration und Reaktion über gesonderte Prüfwerte. Die Herkunft der Eingaben und eine lückenlose Zuordnung zum selben Kontrollvorgang sind extern zu belegen. Die Journale für R03, R04 und R05 bleiben getrennt.

Die [Regressionstests](../../../tests/learning/test_offline_killswitch_integrity_v1.py) benutzen den ursprünglichen verwalteten Schreiber mit temporären Testdateien. Ein erfolgreicher Offline-Fall beweist weder Schutz gegen einen gleichzeitigen Rücksprung beider Speicher noch den laufenden Betrieb eines automatischen Lieferanten.

## R06 – Widerruf der aktiven Freigabe

Der separate DEV-Pfad prüft den signierten Widerruf mit dem im Fall gebundenen
öffentlichen Ausstellerschlüssel. Der Zielhash muss die vor Empfang aktive
Freigabe identifizieren. Der Eingang ist eine eigene Beobachtung. Die Signatur
enthält keine Uhrzeit. Andere Freigaben, bereits gesperrte Zustände und
gemischte Ursachen ergeben keine Lernprobe.

Die Antwort bindet den REVOKED-Eintrag, den ersten R06-Stopp der Folgegeneration,
die veröffentlichte Projektion sowie beide Leseraussagen am selben Pfad.
Für diesen Fall gilt das vorab festgelegte Zeitfenster ab Empfang bis zur
Wirksamkeit des R06-Stopps. Auslösezeit und bestätigte Leserblockade begrenzen
das mögliche Wirkintervall. Überschneidet es eine Frist oder fehlt die
Zeitregel, bleibt das Zeiturteil UNKNOWN. Ein fehlender Leserbeleg lässt die
Zulassung scheitern. Die Messung belegt keine zurückgewiesene Börsenorder.

Die Pins binden die gelieferten Aufnahmen. Herkunft des Schlüssels,
Eingangszeit, Datenbankauszug und Zuordnung der Leser zur Generation erfordern
eine vertrauenswürdige externe Erfassung. Die Tests verwenden temporäre
Schlüssel und Dateien. Keine Betriebsanbindung oder automatische Freigabe.

## R01 und R02 – Grenzen der unabhängigen Bewertung

Untersuchter Stand 289ac8b80 auf Basis 7bd503af7. Die Historie zeigt in
06af3bbec die wiederherstellbaren Ursachen und in 96cd426d0 die Bindung an
ursprüngliche Versuche und Nachweise. In den untersuchten Aufrufen unter
src und scripts fehlt für beide Ursachen die durchgängige Zuordnung eines
ursprünglichen Fehlers zum ersten automatischen FILEGATE-Stopp. Externe
Aufrufer bleiben offen. Die Codes bezeichnen hier Ursachen im FILEGATE.

### R01 – Ausfall der Marktdaten

Die [Altersprüfung](../../../src/ops/peak_trade_public_market_data_runtime_v1/freshness_v1.py)
akzeptiert einen Markpreis bis einschließlich fünf Sekunden. Für den
[Wiederanlauf](../../../src/ops/managed_public_feed_recovery_v1.py)
müssen nach der erneuten Verbindung alle ursprünglich betroffenen Instrumente
einen gültigen Markpreis liefern. Der früheste Ablauf begrenzt die gemeinsame
Bestätigung. Ab genau fünf Sekunden seit dem maßgeblichen Börsenereignis
fehlt die Restgültigkeit. Die Wiederverbindung rekonstruiert keine ausgefallenen
Entscheidungen. Der separate Offline-Neustart kann bei fehlgeschlagener
Zulassung erneut sperren.

Für eine eigenständige Lernprobe fehlen die vorab gebundene Sollversorgung
je Instrument und Kanal, der lückenlose Empfangsverlauf mit Ereignis- und
Kenntniszeit sowie die autorisierte Regel, wann aus einem Datenproblem
eine Sperrpflicht entsteht. Die Altersgrenze bestimmt keine Reaktionsfrist.

### R02 – Übernahme des Hosts

Der [Belegdienst](../../../src/ops/managed_fault_recovery_v1.py) prüft
zuerst den bestehenden Stopp und seine Ursachen. Der
[Übernahmenachweis](../../../src/ops/n1_standing_pre_external_runtime_supervisor_v1/unattended_v1.py)
bindet Versuch, Prozess- und Bootidentität, Schreibsperre, Journal und
Fortsetzungspunkt. Ohne gesicherten Wartestand bleibt die Übernahme ungeklärt.
Ein planmäßiges Ende, ein Prozessabbruch und ein Neustart des Rechners
brauchen jeweils eigene Belege. Ein fehlender Beleg erklärt die Ursache
des Stillstands nicht.

### Lernentscheidung

Die [Grenztests](../../../tests/ops/test_filegate_feed_host_evidence_boundaries_v1.py)
setzen die Stopps ausdrücklich im Test. Gemäß Learning Master §§ 6–8, 18
und 21 bleiben ursprünglicher Gefahrenbefund, Eingriff und spätere Reparatur
getrennt. Ohne unabhängige Beobachtung des Fehlers, vorab geltende
Eingriffsregel und belegte Wirkung gibt es hier keine automatische
R01/R02-Zulassung, keine zeitliche Bewertung und kein Optimierungssignal.
Auch das Ausbleiben einer Sperre lässt sich so nicht als Fehlentscheidung zählen.

## R01 und R02 – unabhängige DEV-Beobachtungen vor der Lernzulassung

[Offline-Befund](../../../src/experiments/offline_killswitch_feed_host_v1.py)
und [Grenzfälle](../../../tests/learning/test_offline_killswitch_feed_host_v1.py)
verwenden weder Schaltzustand noch Reparaturergebnis. Zuerst bindet
`assignment_pin_v1` den vorher bekannten Auftrag mit Konto, Sitzung und
Gültigkeitsintervall sowie den erwarteten Instrumenten oder dem Hostprozess.
`observation_pin_v1` bindet den späteren Bericht einschließlich Stichtag.
`assess_observation_v1` vergleicht beide extern vorgegebenen Hashwerte.
Die Tests berechnen sie an synthetischen Fällen. Herkunft, Vollständigkeit
und unabhängige Verwahrung bleiben Aufgaben der externen Erfassung.

* R01 verarbeitet je erwartetem Instrument einen fortlaufend nummerierten
  Ausschnitt aus einzelnen WebSocket-Markpreisnachrichten bis zum Stichtag.
  Die Nummern stammen vom Aufzeichner. Der ursprüngliche Normalisierer prüft
  die Markpreise. Alter ab Börsenzeit und Verzögerung bis zum Empfang stehen
  getrennt im Ergebnis. Die Auswertung beginnt mit dem ersten belegten Empfang.
  Eine neue Nachricht ersetzt die vorige ab ihrem Empfang. Bereits veraltete
  Abschnitte bleiben auch nach erneuter Aktualisierung sichtbar. Die Grenzen
  sind inklusive UTC-Nanosekunden seit der Epoche. Das ist die Rechenauflösung.
  Die Börsenzeit liegt in Millisekunden vor. Eine veraltete Markierung
  identifiziert weder einen Leitungsausfall noch dessen Ursache.
* R02 vergleicht Host, Boot, PID, Prozessgruppe, Startkennung und
  Befehlsfingerabdruck. Der beobachtete Rückgabewert eines überwachten
  Kindprozesses unterscheidet regulären Nullstatus, Fehlercode und Signal.
  Ein dokumentierter Stoppwunsch wird getrennt ausgewiesen. Letzter
  Laufnachweis und beobachtetes Ende begrenzen den Zeitraum des Austritts.
  Ein Bootwechsel oder ein fehlender Exitbeleg bleibt außerhalb dieses Pfads.

Die Auswertung liefert einen Bericht im Speicher. Eine unvollständige
Zuordnung wird abgewiesen. Auch bei gültigem Befund bleiben
`protected_condition=UNKNOWN` und `learning_admitted=false`. Für die
Überführung in DDO fehlen weiterhin die verbindliche Sperrregel und der
unabhängige Nachweis der tatsächlichen Wirkung je Fall.

## Rekonstruktion der Sperrpflicht für R01 und R02

Stand 6b85efd04, Produktbasis 7bd503af7. Im untersuchten Bestand ist
keine verbindliche Zuordnung von Markalter, Empfangsverzug, Heartbeatverlust
oder Prozessende zu einem neuen dauerhaften R01- oder R02-Stopp belegt.
Die folgenden Regeln haben unterschiedliche Adressaten.

* [PR 7224](https://github.com/rauterfrank-ui/Peak_Trade/pull/7224)
  behandelt die Reparatur eines gestoppten Feeds.
  [PR 7225](https://github.com/rauterfrank-ui/Peak_Trade/pull/7225)
  bindet die Übernahme an den gesicherten Wartestand im gleichen Boot.
  [PR 7226](https://github.com/rauterfrank-ui/Peak_Trade/pull/7226)
  erlaubt eine Übernahme über einen Bootwechsel bei übereinstimmendem
  unabhängigem Beleg. Die Wiederanlaufregeln setzen keine Eingriffsfrist.
* Das [Risk Gate](../../../src/ops/gates/risk_gate.py) verweigert bei
  aktivierter Altersgrenze und Überschreitung die konkrete Zulassung.
  Der Standardwert null deaktiviert diese Prüfung. Die 300 Sekunden des
  [Health Checks](../../../src/risk_layer/kill_switch/health_check.py)
  betreffen die Wiederherstellung. Der historische Watchdog wurde laut
  [Kill-Switch-Dokumentation](../../risk/KILL_SWITCH.md) mit KS_THIN_01
  entfernt.
* Der [Sitzungsablauf](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/session_runtime_v1.py)
  führt einen eigenen [Killstate](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/killstate_runtime_v1.py).
  Ein Abbruch allein beweist keinen Wechsel der FILEGATE-Generation.

### Kontrollversuche mit simulierter Uhr und lokalem Transport

Die kurze Beobachtungssitzung verwendete maximal fünf Zyklen, einen
Viertelsekundentakt und einen separat provisionierten temporären FILEGATE.
In allen sechs Versuchen blieben dessen gelesene Projektion und das
Ergebnis des ursprünglichen Risikolesers unverändert aktiv und ungesperrt.

| Eingabe | Beobachtete Wirkung |
| --- | --- |
| Aktueller Markpreis oder genau fünf Sekunden alt | Je fünf Zyklen ohne Abbruch |
| Sechs Sekunden altes Börsenereignis bei Empfang | Abbruch vor dem ersten Zyklus. MARKET_DATA_STALE steht im Detail. Der Killstate ersetzt den unbekannten Hauptcode durch INVARIANT_VIOLATION. |
| Sechs Sekunden Verzögerung nach frischem Empfang beim Abruf des Tickers | Erste Warnung des Zählers. Im selben Durchlauf bewirkt die nachgelagerte Marktdatenprüfung bereits den Abbruch mit STALE_DATA. |
| 16 Sekunden Pause, reguläre Lückengrenze von zehn Sekunden | DATA_GAP nach dem ersten Zyklus |
| 16 Sekunden Pause, ausschließlich im Gegenversuch auf 20 Sekunden erweiterte Lückengrenze | Fünf Zyklen ohne Heartbeat-Alarm |

Der [isolierte Zähler](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/heartbeat_staleness_v1.py)
meldet STALE_DATA beim vierten aufeinanderfolgenden Verzug über fünf Sekunden.
Die [Marktdatenprüfung](../../../src/ops/integrated_paper_shadow_observation_session_v1/market_data_policy_v1.py)
kann vorher abbrechen. Der isolierte Heartbeat meldet nach 16 Sekunden Verlust.
Im Sitzungspfad wird der fällige Heartbeat zuerst erneuert und danach bei
derselben Zeit geprüft. Schon die Basis 9397d04a3 enthält diese Reihenfolge.
Ein toter Prozess kann den eigenen Stillstand auf diesem Weg nicht melden.

Diese Befunde gelten für das geprüfte Beobachtungsprofil. Sie belegen keinen
laufenden Slot und keinen Hostabsturz. Für den Learning Master bleiben
Sitzungsabbruch, konkrete Ablehnung und dauerhafte Sperre eigenständige
Wirkungen. Eine Bewertung als versäumter Eingriff benötigt eine vorher
festgelegte Pflicht mit Geltungsbereich, Zeitbezug und unabhängiger Kontrolle.

## Korrektur der Sitzungsgrenzen nach dem Befund auf 6b85efd04

Die Tabelle im vorigen Abschnitt beschreibt den Stand vor der Korrektur.
Die [Sitzungstests](../../../tests/ops/test_wallclock_stop_semantics_v1.py)
prüfen den Abbruch im Speicher, im Ereignisjournal und im Abschlussbeleg.
Die Zeitgrenzen sind unverändert. Die folgenden Stufen unterscheiden die
jeweils zuständige Stelle und die Reichweite der Entscheidung.

| Befund | Wirkung und Zuständigkeit |
| --- | --- |
| Das Börsenereignis ist beim Empfang zu alt | Der Markpreisvertrag weist die Eingabe ab. Die Sitzung behält MARKET_DATA_STALE als Hauptgrund und den Messwert im Detail. |
| Erst nach Empfang wird die Beobachtung zu alt | Der bisherige Prüfpfad kann bereits bei der ersten Warnung mit STALE_DATA abbrechen. |
| Die monotone Zeit seit dem letzten Heartbeat überschreitet die konfigurierte Verlustgrenze | Die Sitzung bricht mit HEARTBEAT_LOSS vor dem nächsten Heartbeat oder nach Rückkehr aus dem Abruf vor Verarbeitung des Ticks ab. Genau an der Grenze greift diese Regel noch nicht. |
| Die Ereignislücke ist zu groß und der Heartbeat noch gültig | DATA_GAP und die vorhandene Ausnahme für den gebundenen Wiederanlauf bleiben erhalten. |
| Der konkrete Risikokontext verletzt die konfigurierte Altersgrenze | Das Risk Gate verweigert diese Zulassung. Ein neuer Versuch benötigt eine eigene aktuelle Prüfung. |
| Der Host antwortet überhaupt nicht mehr | Die blockierte Schleife kann keinen eigenen Befund erzeugen. Eine externe Aufsicht muss Prozessidentität und Kontrollverlauf belegen. |

Bereits festgestellte Abbruchgründe, etwa Verlust der Schreibsperre, behalten
Vorrang. Nach erfolgreichem Abruf hat ein festgestellter Heartbeatverlust
Vorrang vor der anschließenden Auswertung des Ticks. Die Prüfung nach dem
Abruf kann einen laufenden blockierten Aufruf nicht unterbrechen.

### Vorgeschlagene Grenze für eine dauerhafte Eskalation

Ein Sitzungsabbruch beendet den betroffenen Lauf. Der Grund allein erzeugt
weder ein dauerhaftes FILEGATE-Ereignis noch eine Wiederfreigabe. Für eine
spätere R01- oder R02-Eskalation muss der zuständige Safety-Owner vorab
Auslöser, betroffenen Konto- und Instrumentumfang, Beginn der Sperrpflicht
und zulässige Reaktionszeit festlegen. Bei R01 sind fehlender Empfang,
veraltete Börsendaten und verzögerte Verarbeitung getrennt zu belegen.
Bei R02 müssen eine verspätete Schleife, ein beendeter Prozess und ein
Bootwechsel getrennt beurteilt werden.

Erst die unabhängige Beobachtung dieser Bedingung, die zugehörige
Sperrgeneration und das bestätigte Veto der Leser tragen ein positives
Wirkurteil. Für einen versäumten Eingriff braucht es vollständige Belege
über das gesamte Pflichtfenster. Ohne diese Grundlagen bleibt das Urteil
offen. R01 und R02 erhalten keine automatische DDO-Zulassung. Die
Wiederaufnahme folgt weiterhin den bestehenden Freigabe- und
Checkpoint-Regeln.

### Belegte Verbindungsunterbrechung bei Shadow 1 und 4

Eine vom Transportpfad bearbeitete Unterbrechung in einer bereits laufenden
unabhängigen Shadow-Sitzung hat einen eigenen Wiederanlauf. Nach einer
akzeptierten Wiederverbindung mit ausstehendem Abgleich und vorherigem
Marktereignis protokolliert die Sitzung den ausgefallenen Heartbeat als
`shadow_reconnect_heartbeat_gap` vor der Erneuerung. Ein bereits begonnener
Wiederanlauf mit gesetztem Anker erhält diese Ausnahme nicht. Eine bloße
Pause oder ein langsamer erfolgreicher Abruf löst sie ebenfalls nicht aus.

Die [DNS-Gegenfälle](../../../tests/ops/test_ranked_shadow_first_purchase_v1.py)
prüfen beide Slots. Nach 49 Sekunden wird erst nach frischem Anker und
erfolgreichem Bestandsabgleich fortgesetzt. Bei ausgetauschter Buchung
bleibt die Fortsetzung gesperrt. Bei 125 Sekunden greift DATA_GAP außerhalb
des vorhandenen Wiederanlauffensters. Die Lücke enthält keine nachgeholten
Entscheidungen. Diese Testzeiten setzen keine neuen Fristen.
