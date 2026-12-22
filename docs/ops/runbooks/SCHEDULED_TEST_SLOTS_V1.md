# Fünf einzelne Slots per Zeitplan und lokaler Zwischenstart für Paper und Shadow

Der lokale Empfänger verwendet den erfolgreichen Abschluss von
[Scheduled PeakTrade test slots](../../../.github/workflows/scheduled-offline-research.yml)
um 16:23 UTC als tägliches Zeitsignal. Der GitHub-Lauf führt keine Marktforschung
aus und wartet auf keine Sitzung. Der Empfänger
holt ausschließlich Metadaten über die GitHub-API. Kein Artefakt, Instrument,
Kommando oder Freigabewert aus GitHub wird an einen Starter übergeben.

Für eine ausdrücklich gebundene Paper-Studie gibt es zusätzlich einen [lokalen Forschungstermin](../../../scripts/ops/autonomy_control_v1/README.md#optionaler-lokaler-forschungstermin). Er ist auf je eine der Rollen 4 und 5 begrenzt. Die [Fortsetzung auf dem ursprünglichen Stand](../../../scripts/ops/autonomy_control_v1/README.md#fortsetzung-auf-dem-ursprünglichen-forschungsstand) braucht eine gesonderte Freigabe je neuem Hauptcommit. Alle folgenden GitHub-Regeln für die Tageslieferung bleiben bestehen.

## GitHub-Quelle und gemeinsame Slotgrenzen

Nur [rauterfrank-ui/Peak_Trade](https://github.com/rauterfrank-ui/Peak_Trade), Workflow-ID `434233593`, der gebundene Workflowpfad,
`schedule`, `main`, abgeschlossen und erfolgreich. Der lokale saubere Checkout, die
lokal vorgegebene Revision, der GitHub-Head des Laufs und der beim Abruf gelesene
Stand von main müssen übereinstimmen. Bei einem neuen main muss der lokale Stand
bewusst nachgeführt werden. Es gibt keinen automatischen Checkout.

Eine Transaktion bindet die vier bisherigen Aufträge und die separate Testnet-Übergabe
an den Plan der ursprünglichen Run-ID. Die Sitzung heißt `scheduled-<run-id>-s<slot>`,
für Slot 3 `slot3-demo-scheduled-<run-id>`. Ein weiterer GitHub-Versuch mit derselben
Run-ID verlängert keine Frist und erzeugt keine zweite Sitzung.

| Slot | Bestehender Einzelstarter | Bindung und Rückmeldung |
| --- | --- | --- |
| 1 Shadow | `shadow_slot1_single_run_v1.controller` | Vorbereitetes Instrument, eigene Sitzung. Eine zulässige Aktualisierung der Auswahl bleibt beim Controller. Manifest, Instrument, Revision, Sitzungsbezug und Shadow-Bundle prüfen. |
| 2 Paper | `slot2_paper_v1` | Eigenes Eingangsprofil und Konto. Gebundenes Laufzeitprofil, ursprüngliches Fenster und Abschluss mit null Orders und Permits prüfen. |
| 3 Testnet | `run_btc_demo_bounded_host_v1` | Eigene gerankte Demo-Auswahl, Startbeleg und bestätigter Abschluss. Nur technische Diagnose, kein Lernexport. |
| 4 Shadow | `slot4_shadow_v1` | Publikation muss bis zum Sitzungsende reichen. Der Starter prüft den erwarteten Konfigurationsdigest vor der Autorisierung. Auswahl, Übergang, Manifest und Bundle zurücklesen. |
| 5 Paper | `slot5_paper_v1` | Eigene Slot-5-Sitzung, eigenständiges Profil und Konto. Dieselben Abschlussprüfungen wie für Slot 2, mit eigener Instrument- und Sitzungsidentität. |

Topologie, Ranking und Universum kommen vom bestehenden N5-Produzenten. Der
Empfänger erzeugt keine Publikation. Eine Stunde Gültigkeit genügt für Slot 4
nicht. Bei fehlender gültiger Auswahl wartet der Auftrag vor der Vorbereitung.
Ändert sie sich während der Vorbereitung, endet dieser Versuch gesperrt.
Die Einzelstarter behalten ihre Prüfungen. Die Budgetgrenze bleibt 25 USDC
je Einstieg und Slot. Der Starter plant 7.200 Sekunden je Sitzung. Bei einem
Fünf-Slot-Termin verschiebt sich das Ende um belegte Unterbrechungen. Die Frist zur Auftragsannahme, Rotationsregeln, Positionsalter,
Erstkauf, N1, Double Play und Dynamic Scope haben jeweils eigene Bedeutungen.

## Auswahl pro GitHub-Termin

Ohne `active-slots.json` im Verzeichnis `$HOST_ROOT` sind alle fünf Slots vorgesehen. Die Datei
begrenzt die Auswahl für neue Termine auf einzelne Slots. Sie enthält entweder
`{"revision":"<40-stellige SHA>","slots":[2]}` oder die vollständige Ausgabe
dieser lesenden Vorschau. Für mehrere Slots `--slot` wiederholen.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" plan --approved-sha "$SHA" --slot 2
```

Die Zuordnung von Lane, Betriebsart, Rolle, Dauer, Auswahl und Freigabe ist
je Slot fest. Der Empfänger prüft sie vor der Übernahme. Ein bereits gebundener
Termin lässt sich nicht umwidmen. Die gemeinsame N5-Publikation bleibt erforderlich,
auch wenn nur ein Slot läuft. Kein Slot wartet auf das Ergebnis eines anderen.

Für Slot 3 benötigt der eingerichtete Empfänger einen separaten lokalen Prozess
`./scripts/pt -m scripts.ops.scheduled_test_slots_v1.testnet --approved-sha "$SHA" --template "$TEMPLATE" --serve`.
Die private Vorlage (absoluter Pfad, Modus 0600) folgt dem
[Demo-Vertrag](../../../src/ops/btc_demo_bounded_host_v1.py) mit Schema
`btc_demo_bounded_host_preparation.v2` ohne `session_id`, `testnet_root` und `fixed_pin`.
Diese drei Felder stammen aus dem Termin und der gerankten Auswahl.
Neben dem Empfängerverzeichnis liegt `slot3-requests`. Darin enthält der
Unterordner der jeweiligen Sitzung die Datei `prepared.json`.
Der Erststart benötigt einen sitzungsgebundenen Beleg mit höchstens fünf Minuten
Gültigkeit. Ein lokaler Einzelbeleg `operator-start.json` hat Vorrang. Ein ungültiger
Einzelbeleg sperrt den Versuch. Ohne Beleg und ohne lokale Vorabfreigabe bleibt
der Prozess bis zum Ablauf der Annahmefrist in `WAIT_START`.

### Optionale Vorabfreigabe für planmäßige Demo-Sitzungen

Nur eine gesondert erteilte, private `slot3-delegation.json` neben dem
Empfängerverzeichnis ermöglicht den automatischen Erststart. Der Zugang zur
Datei liegt beim lokalen Benutzer. Ein GitHub-Lauf kann keine Freigabe erteilen.
Die Datei ist standardmäßig abwesend. Ihre Felder sind abschließend festgelegt.

| Feld | Bindung |
|---|---|
| `scope` | `DELEGATE_SCHEDULED_SLOT3_TESTNET_V1` |
| `revision`, `template_digest` | Exakter Commit und kanonischer Digest der vollständigen privaten Vorlage einschließlich Konto und Budgetbindung |
| `days`, `native_ids` | Listen zulässiger UTC-Erstellungstage im Format YYYY-MM-DD und nativer Instrumentkennungen der gerankten Auswahl |
| `valid_from`, `expires` | Zeitstempel mit Zeitzone. Beginn spätestens bei Erstellung des Laufs, Ende exklusiv für den Erststart |
| `duration_seconds`, `close_at_end` | 7200 und true |

Der Dienst reserviert unter der Slot-Sperre höchstens einen delegierten Lauf je
UTC-Erstellungstag in `slot3-delegated-days`. Der dauerhafte Beleg bindet Lauf,
Freigabe und vorbereitete Konfiguration. Ein Abbruch gibt diese Reservierung
nicht für einen anderen Lauf frei. Der frische Startbeleg endet spätestens
mit der Vorabfreigabe oder der Annahmefrist. Vor der Übergabe prüft der
Prozess die lokalen Bindungen erneut. Entfernen der Freigabe sperrt weitere
delegierte Erststarts ab der nächsten Prüfung. Bereits gestartete Sitzungen
behalten ihre Abschluss- und Wiederanlaufregeln. Ein Versionswechsel verlangt
eine neue Freigabe. Kein Live-Recht, keine Änderung der Budgetgrenze.

## Lokale Betriebsgrenze

`SCHEDULED_TEST_ONLY_SHADOW_1_4_PAPER_2_5_V1` trennt diese begrenzten Aufträge
vom [allgemeinen 24/7-Scheduler](../specs/SCHEDULER_BOUNDARY_HARD_BLOCK_CONTRACT_V0.md).
Dessen fest hinterlegtes `HOLD_NO_PAPER_RUN` allein sperrt diese vier Einzelstarter
nicht mehr. Der allgemeine Bericht und seine Launcher bleiben gesperrt.
Der Empfänger akzeptiert nur den bekannten Bericht ohne zusätzliche Blocker.
Ein abweichender Vertrag, ein Incident-Stop-Artefakt, widersprüchliche Signale,
aktive PT-Stopp- oder Scharfschaltungsflags und der kanonische Kill-Switch-Entscheid
blockieren neue Starts einschließlich Wiederaufnahme. Die Prüfung erfolgt auch
direkt vor dem Kindprozess. Laufende Sitzungen behalten ihre eigenen Stopppfade.
Operator und Freigabeidentität sind lokale Angaben. Ihr Digest bindet Run, Slot
und Umfang für die Wiederaufnahme. Er ist kein kryptografischer Identitätsnachweis.

Ein einzelner Testhost verwendet dauerhaft dasselbe private Verzeichnis außerhalb
des Repos und der drei Quellverzeichnisse auf einem lokalen Dateisystem mit SQLite
und POSIX-Dateisperren. Keine zweite Initialisierung auf einem anderen Host
oder mit einem anderen Verzeichnis für dieselbe Serie. Es gibt keine verteilte
Sperre. Der Empfänger installiert keinen Dienst. Für GitHub genügt lesender Zugriff.

## I49 · Betriebsübergang und Lieferlücken prüfen

Der [lesende Prüfer](../../../scripts/ops/verify_scheduled_transition_i49_v1.py)
vergleicht unter macOS den vorgesehenen Commit mit GitHub-main, dem
Dienst-Checkout und den von launchd geladenen Argumenten. `SHA` ist der
Vergleichsstand. Der Aufruf erteilt keine Freigabe und schreibt weder
Dienstdateien noch Aufträge.

```sh
./scripts/pt -B -m scripts.ops.verify_scheduled_transition_i49_v1 \
  --approved-sha "$SHA" --checkout "$DIENST_CHECKOUT" --since "$ERSTER_UTC_TAG" \
  --testnet-label "$TESTNET_LABEL"
```

Der absolute Checkout-Pfad bezeichnet den installierten Dienst. Der erste
Tag hat das Format `JJJJ-MM-TT`. Das Fenster umfasst bis zu 31 UTC-Tage
einschließlich heute. Die Git-Objekte der geprüften Workflowstände müssen
lokal vorliegen. Eine unvollständige GitHub-Liste bricht die Prüfung ab.

1. Vor dem Übergang offene Jobs einschließlich unklarer Übernahmen am
   ursprünglichen Stand abgleichen. Auch bei abgelaufener Startfrist
   bleibt der gespeicherte Zustand sichtbar. Der Prüfer bereinigt nichts.
2. Empfänger, Aufnahme und Forschung brauchen getrennte laufende Prozesse
   aus demselben sauberen Checkout. Der Empfängeradapter und sein Startschutz
   sind an die geprüfte Fassung gebunden. Die Statusdatei muss zur PID passen
   und einen höchstens 180 Sekunden alten `POLL_OK` derselben Revision enthalten.
   Eine laufende Forschung belegt noch keine verarbeitete Studie.
3. Für Slot 3 bezeichnet `TESTNET_LABEL` den separaten lokalen LaunchAgent.
   Ohne ihn bleibt die Prüfung bei ausgewähltem Slot 3 gesperrt. Ist Slot 3
   abgewählt, kann die Option entfallen. Die Dienstprüfung umfasst die private
   Vorlagenstruktur und die Revision. Bei einem gemeldeten Abschluss prüft
   I49 zusätzlich den archivierten Start, die Registrierung und das Ergebnis
   über den lesenden Slot-3-Prüfer.
4. Nach einem separat freigegebenen Wechsel den Abgleich wiederholen.
   Exitcode 2 zeigt Blockaden in `blockers`. Exitcode 0 betrifft nur diese
   Bindungen. Die Lieferhistorie steht unabhängig davon in `days`.

Der Solltermin liegt bei 16:23 UTC. Maßgeblich für die Annahmefrist ist
die tatsächliche GitHub-Erstellung zuzüglich der im Journal gebundenen
3.600 Sekunden. `NO_GITHUB_RUN_OBSERVED` bedeutet, dass bis zum Abruf
kein Lauf für diesen UTC-Tag sichtbar war. Mehrere Läufe oder eine Erstellung
vor dem Solltermin bleiben mehrdeutig. `MISSED_DEADLINE` bezeichnet einen
erfolgreichen GitHub-Lauf ohne lokale Annahme nach Fristende. `JOURNALLED`
belegt die Annahme, nicht den Sitzungserfolg. Bei Wiederholungen derselben
Run-ID bleibt die erste Frist bestehen.

Seit I52 prüft I49 für die Slots 1, 2, 4 und 5 den Ereignisverlauf gegen
Zustand, Grund und Zeitpunkt im Journal. Die reguläre Fristbereinigung
wartender Jobs darf ohne eigenes Ereignis erfolgen. Rückgaben, nachträglich
bestätigte Abschlüsse, Abbrüche und Startablehnungen benötigen die zugehörigen
Originalbelege. Bei Widersprüchen oder fehlenden Belegen bricht die Diagnose
ab. Ein leeres `pending` belegt weder Lernerfolg noch Betriebsfreigabe.

Ein späteres Fenster benötigt eine eigene Run-ID und eigene Sitzungen.
Lokale Zwischenstarts erscheinen unter `local_only` mit `manual=true`.
Sie schließen keine historische Lücke. Ohne eingefrorenen Plan lässt sich
die damalige lokale Slot-Auswahl nicht aus der heutigen Konfiguration
ableiten. Der Prüfer startet weder Ersatzläufe noch rückdatierte Sitzungen.

## Manueller Zwischenstart am eingerichteten Empfänger

Die [lokale Anforderung](../../../scripts/ops/scheduled_test_slots_v1/manual.py)
nutzt den eingerichteten Empfänger mit einer Stunde Startfrist. Zuerst aus dem
freigegebenen, sauberen Main-Checkout eine **lesende Vorschau** aufrufen.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1.manual --approved-sha "$SHA" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL" --request-key "$KEY"
```

`PREVIEW_ONLY` reserviert keinen Platz und schreibt keinen Auftrag. Für eine
ausdrücklich freigegebene Serie denselben Aufruf um `--start` ergänzen.
Der Schlüssel besteht aus 8 bis 64 ASCII-Zeichen, beginnt mit einem Buchstaben
oder einer Ziffer und darf zusätzlich Punkt, Unterstrich und Bindestrich enthalten.
Für Wiederholungen denselben Schlüssel und dieselbe Revision verwenden.
`EXISTING` zeigt den vorhandenen Auftrag mit ursprünglicher Frist an.
`QUEUED` bestätigt die gemeinsame Speicherung von Beleg und vier Aufträgen.
Erst der Empfänger beschafft die Eingaben über seinen üblichen N5-Pfad und
prüft die Quelle vor der Übergabe erneut. Das Ergebnis jedes Slots einzeln prüfen.

Der lokale Beleg bindet Schlüssel, Erstellungszeit, Checkout-Revision, Empfänger,
Freigabeangaben und Umfang. Die Quelle heißt `local_test_request.v1`, ihre
numerische ID liegt ab 2^52 und unter 2^53. Die Sitzungsnamen bleiben kompatibel
mit Funding und Lernaufnahme. GitHub akzeptiert als Zeitsignal weiterhin nur
den Zeitplan. Testnet-Slot 3 bleibt separat. Rotation und Funding gelten unverändert.

Ein neuer Auftrag erfordert einen aktuellen Empfängerstatus (`POLL_OK`, maximal
180 Sekunden alt), einen freien Empfänger ohne ungeklärten Start, die lokale
Freigabekombination und bestandene Stoppprüfungen. Eine Pause des Empfangs oder
der Lernaufnahme sperrt den Zwischenstart. Von 13:23 UTC bis vor 17:23 UTC
ist die Anforderung gesperrt. Das hält eine Stunde Startfrist und zwei Stunden
Laufzeit vor dem täglichen Termin um 16:23 UTC sowie die anschließende Startfrist
frei. GitHub kann einen Zeitplan verspätet ausführen. Die Slotsperren und die
Prüfung der tatsächlichen Belegung bleiben maßgeblich.

## Bedienung

Aus dem freigegebenen Checkout mit absoluten, aufgelösten Pfaden arbeiten.
Einmalig ein neues Verzeichnis initialisieren. Die lokal festgelegte Startfrist
von 1 bis 86.400 Sekunden zählt ab der ursprünglichen GitHub-Erstellung und
muss die Laufzeit des Workflows berücksichtigen. Frühere Läufe bleiben draußen.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" init --max-start-age-seconds "$MAX_AGE"
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" collect --approved-sha "$SHA"
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" status
```

`collect` schreibt nur Aufträge. `serve` fragt im Vordergrund alle 60 Sekunden ab
und kann Tests starten. `once` mit denselben Argumenten verarbeitet einen Abruf
und wartet auf die Starter. Beide erfordern eine lokale Betriebsfreigabe.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" serve \
  --approved-sha "$SHA" --topology-root "$TOPOLOGY" --ranking-root "$RANKING" \
  --universe-root "$UNIVERSE" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

## Unterbrechung und Belege

SQLite speichert Quelle, Frist, Slot, Modus, Sitzung, Bindung und Übergänge.
`QUEUED` kann vor Fristablauf erneut geprüft werden. `EXPIRED` und `BLOCKED`
starten nicht erneut. Pro Slot schützt eine an den Starter vererbte Dateisperre
die Ausführung. Ein unklarer Start belegt den Slot auch im Journal.
Bei Altaufträgen und manuellen Zwischenstarts wird ein verwaistes `PREPARING`
zu `BLOCKED`. Bei Paper und Shadow wird ein verwaistes `STARTING` zu
`UNCERTAIN`. Die anderen Slots behalten ihre eigenen Sperren und Fristen.

### Automatische Nachprüfung für den Fünf-Slot-Zeitplan

Der laufende Empfänger prüft offene Fälle bei jedem Abruf. Bei Bedarf fragt er
die ursprüngliche GitHub-ID auch außerhalb der ersten Ergebnisseite ab.
`status` zeigt unter `recovery` den Grund, den Prüfzeitpunkt und die nächste
Prüfung. Bei einer globalen Sperre vor dem Journalzugriff gilt die Meldung
des Empfängers. Der nächste Abruf prüft den Stopp erneut. Der Empfänger
löscht keine Pause und ändert keinen Kill-Switch.

| Sperre | Voraussetzung für den nächsten Schritt |
| --- | --- |
| Vorbereitung unterbrochen | Gleiche Revision, Auswahl und lokale Freigabe, freie Sperre und Ereignisverlauf ohne Start. Der ursprüngliche Starter prüft vorhandene Eingaben. Die Startfrist bleibt unverändert. |
| Shadow 1 oder 4 unklar | Vollständigen Originalabschluss zurücklesen oder versiegelten Abbruch zweimal unter Sperre prüfen. Nur der bestätigte Abbruch gibt die Belegung für einen anderen Termin frei. Fehlende Beobachtungen bleiben Lücken. |
| Paper 2 oder 5 unterbrochen | Vorhandenen Abschluss prüfen. Andernfalls nach Prozessabbruch das gebundene Profil und die ursprüngliche Uhr prüfen und die fehlende aktive Zeit nachholen. Auch nach Empfängerneustart muss der lokale Freigabedigest übereinstimmen. |
| Testnet 3 unterbrochen | Der separate Prozess prüft die ursprüngliche Registrierung, Kontozuordnung, Kontraktbindung und den privat gesicherten Startbeleg. Zur Fortsetzung wartet er dessen Erststartgültigkeit ab. Der Originalhost akzeptiert den abgelaufenen Beleg nur für diese Registrierung. Die letzten 120 Sekunden nach dem Sitzungsfenster sind ausschließlich für den Abschluss bestimmt. |
| Unbestätigter Start oder Widerspruch | Originalbelege erneut prüfen. Kein neuer Start aufgrund fehlender Dateien. Eine ungeklärte Belegung bleibt bis zum Nachweis erhalten. |
| Startfrist verstrichen | Keine nachträgliche Sitzung. Der nächste reguläre Termin hat eine eigene ID. Die N5-Auswahl muss bei Slot 4 bis zum Sitzungsende reichen. |

Die Diagnose kann keine Freigabe erteilen. Sie entfällt mit dem zugehörigen
Zustand. Weder ein neuer Testnet-Erststart noch ein zweiter Handelsauftrag
folgt aus der Wiederaufnahme. Die bestehenden Prüfungen im Originalhost gelten weiter.

### Sitzungszeit nach einer Unterbrechung

Die Startfrist gilt bis zum ersten Start. Ein späterer Start erhält keine
zusätzlichen Minuten. Bei einer laufenden Sitzung zählt jede nachgewiesene
Unterbrechung genau einmal. Eine Stunde Ausfall verschiebt das Sitzungsende
um eine Stunde, soweit die ursprünglichen Belege und Grenzen das zulassen.
Marktzeit, Positionsalter, Funding und der Messhorizont einer Prognose laufen
weiter. Es entstehen keine nachträglichen Marktbeobachtungen.

- Shadow 1 und 4 messen die Pause ab der fehlgeschlagenen Abfrage mit der
  monotonen Uhr. Ein frischer Marktkurs und der erforderliche Bestandsabgleich
  erlauben die Fortsetzung. Der Starter schreibt das neue Ende in die
  Verbindungsereignisse. N5-Auswahl, Startfreigabe und Wiederverbindungsfrist
  müssen weiterhin reichen. Ein versiegelter Abbruch bleibt abgeschlossen.
- Paper 2 und 5 verbinden den protokollierten Abbruch mit der Wiederaufnahme
  derselben Sitzung. Fehlt das Übergabeprofil, rekonstruiert der Empfänger es
  aus der gespeicherten Sitzungskopie mit demselben Prüfsummenwert. Abweichende
  Daten werden nicht überschrieben. Treiber und Auswertung lesen dieselben
  Zeitpaare aus dem Journal.
- Testnet 3 sichert den beobachteten Prozessausfall unter der Slotsperre im
  privaten Sitzungsverzeichnis. Der Host prüft Start, Registrierung und letzten
  Budgetstand. Er speichert die Pause beim Wiederanlauf in derselben
  Budgethistorie. Die 7.200 Sekunden des Startbelegs sind aktive Sitzungszeit.
  Die verschobene Frist gilt für Risiko, Kostenprüfung, Schließung und
  Abschlussnachweis. Das Ende einschließlich der 120 Sekunden für den Abschluss
  muss vor Kontraktablauf liegen. Der Erststart benötigt weiterhin den
  lokalen Startbeleg. Bei der Wiederaufnahme wird keiner neu ausgestellt.

Ohne protokolliertes Prozessende zählt frühestens die Feststellung unter der
wieder freien Sperre während des gültigen Fensters. Eine fehlende Meldung,
eine normale Wartephase oder ein bereits geschlossener Lauf begründet keine
Gutschrift. Für einen vollständig ausgefallenen Rechner lässt sich aus dem
letzten Marktwert allein keine verlässliche Pausendauer ableiten.

`reconcile` prüft vorhandene Ergebnisse ohne neuen Start. Falls bei Paper
noch kein Abschluss vorliegt, kann `resume-paper` mit identischer lokaler
Zuordnung innerhalb des belegten Fensters fortsetzen. Beide benötigen die
ursprüngliche Revision und den nachprüfbaren GitHub-Lauf. Bei fehlenden Belegen
bleibt der Fall offen. Das Journal nicht löschen oder zurücksetzen.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" reconcile \
  --approved-sha "$SHA" --run-id "$RUN_ID" --slot "$SLOT"
./scripts/pt -m scripts.ops.scheduled_test_slots_v1 --root "$HOST_ROOT" resume-paper \
  --approved-sha "$SHA" --run-id "$RUN_ID" --slot "$PAPER_SLOT" \
  --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

`RETURNED` und `RECONCILED` bestätigen eine zugeordnete Rückmeldung. Den
Grund separat lesen. Auch ein blockierter Paper-Abschluss oder ein Ende ohne
Erstfill ist möglich. Weder ein Fill noch Gewinn oder Lernfortschritt folgt daraus.

## Verifizierten Abbruch von Shadow 1 abschließen

Der [separate Prüfer](../../../scripts/ops/scheduled_test_slots_v1/shadow1_abort.py)
bearbeitet ausschließlich Slot 1. Für den Fünf-Slot-Zeitplan verwendet der
Empfänger das gemeinsame Abbruchprotokoll automatisch. Für die manuelle
Prüfung und für Altaufträge gilt folgender Ablauf.
Die Vorschau benötigt den sauberen aktuellen Main als SHA und den ursprünglichen
GitHub-Commit des Laufs als SOURCE_SHA. Beide dürfen verschieden sein.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1.shadow1_abort \
  --root "$HOST_ROOT" --run-id "$RUN_ID" --source-sha "$SOURCE_SHA" \
  --approved-sha "$SHA" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

Sitzung, Quellrevision und manifest_sha256 mit dem Abbruchbeleg vergleichen.
Nur zur gezielten Freigabe denselben Aufruf um `--confirm-manifest "$MANIFEST_SHA256"`
ergänzen. Beide Aufrufe prüfen die ursprüngliche Auswahl und die eigenständige
Shadow-Sitzung am selben Instrument. Die aktualisierte Auswahl darf einen eigenen
Digest haben. Bei belegter Slot- oder Startersperre, unvollständiger Prüfkette
oder widersprüchlichem Abbruch bleibt die bisherige Belegung unverändert.

Der bestätigte Übergang von `UNCERTAIN` nach `SHADOW1_ABORT_VERIFIED` schreibt
Status und Ereignis einschließlich Manifestdigest gemeinsam in SQLite. Die frühere
Fehlermeldung bleibt im Ereignisverlauf erhalten. Eine Wiederholung prüft
denselben Beleg ohne erneute Buchung. Nur ein anderer Auftrag kann den Slot
anschließend neu belegen. Alle üblichen Startprüfungen einschließlich Kill Switch
gelten weiter. Der Abbruch erzeugt weder einen Positionsausstieg noch eine
Kapitalfreigabe, Rückmeldung für A oder B oder Fortsetzung der alten Sitzung.

## Shadow 1 nach einer Funding-Ablehnung vor Sitzungsbeginn abschließen

Der [Vorstartprüfer für Shadow 1](../../../scripts/ops/scheduled_test_slots_v1/shadow1_prestart.py)
gilt für den historischen Erststart auf `6fe834f15da0463bb7d5fc876462f0a1ec0d6f57`.
Dieser Starter prüfte zuerst den öffentlichen Funding-GET. Bei der Ablehnung
entstanden weder Shadow-Bindung noch Sitzungsmanifest. Für gestartete Sitzungen
bleibt der Manifestprüfer zuständig. Für spätere Starter mit WebSocket und
REST-Rückfall lässt sich dieser Ablauf aus einem einzelnen GET nicht ableiten.

Die Vorschau aus dem freigegebenen sauberen Main liest den ursprünglichen
GitHub-Auftrag und die lokalen Originale. Sie startet keinen Test.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1.shadow1_prestart \
  --root "$HOST_ROOT" --run-id "$RUN_ID" --source-sha "$SOURCE_SHA" \
  --approved-sha "$SHA" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

Der Prüfer vergleicht Erststart, lokale Freigabe, Ausgangsauswahl und erneuerte
N5-Zuordnung derselben Sitzung am selben Instrument. Genau ein Abbruch muss
`FundingOutsideWindow` und `I17_SWAP_FUNDING_OUTSIDE_WINDOW` ausweisen.
Die Originalantwort muss schon beim Empfang älter als 180 Sekunden sein.
Vom Empfang bis zum protokollierten Fehler dürfen höchstens 15 Sekunden
vergangen sein. Der Funding-Termin muss danach liegen. An beiden Zeitpunkten
muss dieselbe Prüfung den dokumentierten Fehler ergeben.

Sitzung, Quellrevision, Empfangszeit, Ereigniszeit und SHA-256 der Antwort
mit den Originalen vergleichen. Zur Bestätigung denselben Aufruf um
`--confirm-proof "$PROOF_SHA256"` aus der Vorschau ergänzen. Belegte Sperren,
weitere Startspuren, eine vorhandene Sitzung oder veränderte Belege verhindern
die Buchung. Niemals einen fehlenden Beleg ersetzen.

Nur für Slot 1 wechseln Auftrag und Ereignis in einer Transaktion von
`UNCERTAIN` nach `SHADOW1_PRESTART_REJECTION_VERIFIED`. Der Exit-Code bleibt
im Verlauf erhalten. Eine Wiederholung prüft den Abschluss ohne weiteren
Eintrag. Nur ein anderer Auftrag kann den Slot wieder belegen. Es entsteht
keine Rückmeldung für A oder B und keine Handels- oder Kapitalfreigabe.

## Verifizierten Abbruch von Shadow 4 abschließen

Der [Prüfer für Shadow 4](../../../scripts/ops/scheduled_test_slots_v1/shadow4_abort.py)
verwendet dieselbe Vorschau und Bestätigung wie Shadow 1. Er ist fest an Slot 4
gebunden. [Gemeinsame Prüfungen](../../../scripts/ops/scheduled_test_slots_v1/shadow_abort.py)
betreffen den Abbruchbeleg und die atomare Journalbuchung. Jeder Aufruf sperrt
und aktualisiert ausschließlich die angegebene Sitzung seines Slots.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1.shadow4_abort \
  --root "$HOST_ROOT" --run-id "$RUN_ID" --source-sha "$SOURCE_SHA" \
  --approved-sha "$SHA" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

Der ursprüngliche Starter, das gebundene Profil und die vollständige N5-Zuordnung
müssen zur Originalbeobachtung passen. Der Kontrollpunkt vor dem ersten Markpreis
muss lesbar und ohne offenen Übergang sein. Bei einer vorbereiteten oder begonnenen
REST-Fortsetzung, einer Nachfolgesitzung oder einer offenen Sitzungssperre bleibt
der Fall gesperrt. Eine vollständige erfolgreiche Fortsetzung hat ihren eigenen
Rücklesepfad über `reconcile`.

Erst nach Prüfung der Vorschau mit dem eigenen Digest von Slot 4 den Aufruf um
`--confirm-manifest "$MANIFEST_SHA256"` ergänzen. Der Endzustand
`SHADOW4_ABORT_VERIFIED` löst ausschließlich die Belegung im Auftragsjournal.
Eine historische Beobachtung belegt keinen aktuellen Nullbestand. Der separate
Rotationsprüfer, die Kapitalzustände, der Kill Switch und die Zulassungen zu A
und B bleiben unverändert. Kein automatischer Start.

## Funding vor dem Start der vier Testslots

Für periodische Kontrakte fragt der [öffentliche Leser](../../../src/ops/opening_funding_ws_v1.py)
vor der ersten Marktaufnahme den Kanal `funding-rate` ab. Die aktuelle
N5-Zuweisung bestimmt das Instrument bei jeder Rotation. Eine einmalige
Verbindung pro Vorbereitung wartet auf die Bestätigung und einen Snapshot.
Shadow 1 verwendet dafür die Vorprüfung. Shadow 4 wartet auf die Bereitschaft
seines Marktdatenprozesses und fragt vor Beginn des ersten Marktzeitfensters ab.
Die beiden Paper-Slots prüfen den Satz bereits vor der Kontoeröffnung.

Ein gültiger Push liefert den aktuellen Satz einschließlich seiner Grenzen
und der Fälligkeit. Die Aufnahme bewahrt die unveränderte Nachricht in
`funding.json` und die Herkunft in `receipts.json` auf. Abo, Generation,
Sitzung, Slot, Auswahl, Instrument, Zeitstempel und SHA-256 müssen zum
Original passen. Die Börsenzeit darf höchstens 180 Sekunden zurückliegen,
der Empfang höchstens 15 Sekunden. Die Fälligkeit muss noch bevorstehen.
Ein Lesevorgang setzt keine dieser Uhren zurück.

Fehlt ein geeigneter Snapshot, dokumentiert `funding-fallback.json` den Grund
und der normale öffentliche Funding-GET bleibt verfügbar. Ein widerrufener
Auftrag, eine ungültige Zuordnung oder ein veränderter gespeicherter Beleg
sperrt die Aufnahme. Lieferkontrakte ohne Funding, Rotation, Zeitplan,
Testnet und die getrennten Abrufbudgets bleiben unverändert.

## Marktdaten und Funding für Shadow 4 prüfen

Die erste Aufnahme darf den geprüften Push direkt verwenden. Die spätere
Vergleichsprobe benötigt einen eigenen, nachfolgenden GET. Eine verworfene
Aufnahme führt zu keiner Wiederverwendung des Pushs durch einen Ersatzprozess.
Die erste Bereitschaftsfrist beträgt 60 Sekunden, die des Ersatzprozesses
höchstens 90 Sekunden. Die Wiederaufnahme muss weiterhin innerhalb von
120 Sekunden ab dem letzten Marktereignis gelingen. Kontrolliere in den
Abrufversuchen `worker_ready_seconds`, `worker_start_limit_seconds` und
`evidence_preparation_seconds`. Der Ordner und die temporären Dateien
werden vor der Marktfrist vorbereitet. Dauert das mindestens fünf Sekunden,
steht in `capture-deadline.json` die Phase `EVIDENCE_PREPARATION` mit
leerer Abrufliste. Der nächste Versuch braucht eine neue Generation.
Bei einer Lücke über zehn Sekunden sind der neue Anker und der erfolgreiche
Positionsabgleich vor der Fortsetzung zu prüfen. Nach einem Startabbruch
vor dem ersten Abruf dieser Generation fehlen die Abrufzeitwerte.

Der [Einzelstarter von Shadow 4](../specs/SHADOW_SLOT4_WS_V1.md) verwaltet den
Marktdatenprozess innerhalb der vorbereiteten Sitzung. Der Empfänger verwendet
ausschließlich für diesen Starter `--slot4-funding-websocket`. Automatischer
Sitzungsneustart und die vier Marktkanäle bleiben im Zeitplan ausgeschaltet.

1. Nur für die betreffende Run-ID den Ordner `scheduled-<run-id>-s4` verwenden.
   Profil, Revision, N5-Bezug und vorbereitete Positionssitzung kontrollieren.
   Unter `sources&#47;shadow&#47;<session>&#47;swap-public-facts&#47;<session>` die Aufnahmen
   chronologisch auswerten. In `request-timing.json` und `capture-deadline.json`
   Lane, Sitzung, Komponente und Profilprüfsumme vergleichen. Pro Generation
   müssen die Abrufnummern ab eins fortlaufen. Nach einem Fristablauf darf die
   alte Generation nicht weiterliefern. Die letzte angefragte Quelle allein
   erklärt die Ursache einer Zeitüberschreitung nicht.
2. Für periodische Kontrakte `sources&#47;shadow&#47;<session>&#47;shadow4-funding-ws.json`
   mit `verify_comparison` des [Prüfers](../../../src/ops/shadow_slot4_funding_ws_v1.py)
   gegen die gebundene Sitzung, den Evidence-Pfad und die Originalaufnahme lesen.
   Nur gleiche Fälligkeit und gleiche Ereigniszeit erlauben `MATCH` oder
   `CONFLICT`. `DIFFERENT_PERIOD`, `GET_NEWER` und `WS_NEWER` trennen Zeitstände.
   Fehlende oder ungeprüfte Belege, `NO_CAPTURE`, `NO_VALID_PUSH`,
   `NO_SUBSEQUENT_GET` und `UNVERIFIED` lassen den Vergleich offen.
3. Rückkehr, DDO, Kapitalbindung und spätere [Lernzulassung](ADMIT_SCHEDULED_LEARNING_V1.md)
   getrennt prüfen. Es gibt keine automatische Veröffentlichung des Funding-Vergleichs
   in A, B oder der Optimierung und keinen Übergang zu Testnet.

## Marktdatenprozess von Shadow 1 prüfen

Beim regulären [Shadow-1-Start](../specs/SHADOW_SLOT1_WS_V1.md) verwaltet der
Einzelstarter den öffentlichen REST-Prozess. Der Prozess benötigt keinen
zusätzlichen Dienst. Für die spätere Prüfung pro Sitzung die Aufnahmeordner
nach Anforderungszeit ordnen und die Generation sowie die Abrufnummern in
`request-timing.json` vergleichen. Bei stabiler Verbindung steigt die Nummer
auch über die Aufnahmegrenzen hinweg. Nach einem verworfenen Zeitfenster muss
eine neue Generation vorliegen. Die Startdauer je Generation separat auswerten.
Ein Ablauf vor der Bereitschaft erscheint als Transportfehler ohne Marktaufnahme.
Die bisherige Gültigkeit von Mark, Index, Buch und Funding sowie die
Lernzulassung ergeben sich weiterhin aus den Originalbelegen.

## Funding für Shadow 1

Der Empfänger setzt nur beim Start von Slot 1 `--funding-websocket`. Die
[Zuordnung](../specs/SHADOW_SLOT1_WS_V1.md) folgt der aktuellen N5-Auswahl.
Die vier Marktkanäle bleiben ausgeschaltet. Auf die Vorprüfung mit Vorrang
für den WebSocket folgt der bisherige Sitzungsablauf mit eigenen GETs.
Eine gesperrte Vorprüfung erlaubt keinen Wiederholungsabruf.

Nach Ende der Sitzung im zugehörigen Vorstartverzeichnis
`shadow1-funding-ws.json` prüfen. Bei einem Lieferfuture entfällt die Probe.
Für einen Vergleich `verify_comparison` aus dem
[Prüfer](../../../src/ops/shadow_slot1_funding_ws_v1.py) mit der ursprünglichen
Sitzungsbindung, dem Evidence-Verzeichnis und der Datei verwenden. Die Prüfung
liest Original-GET und Empfangsbeleg erneut. Nur gleiche Fälligkeit und
Ereigniszeit erlauben die Aussage `MATCH` oder `CONFLICT` über die drei Raten.
`GET_NEWER`, `WS_NEWER` und `DIFFERENT_PERIOD` bezeichnen unterschiedliche
Zeitstände. Eine fehlende Probe, `NO_CAPTURE`, `NO_VALID_PUSH`,
`NO_SUBSEQUENT_GET` oder `UNVERIFIED` lassen den Vergleich offen. Keiner
dieser Befunde verändert den Auftragsstatus, das Portfolio oder die Lernzulassung.

## Funding für Paper 2 und Paper 5

Die [Vorbereitung von Paper 2](../specs/PAPER_SLOT2_FUNDING_V1.md)
und die [Vorbereitung von Paper 5](../specs/PAPER_SLOT5_FUNDING_V1.md)
verwenden getrennte Abos. Start und Wiederaufnahme öffnen jeweils eine
eigene Verbindung. Bei Aufnahme 0 wartet der Leser bis zu zwei Sekunden auf
das erste Ereignis. Auch bei jeder laufenden Marktaufnahme verwendet er
vorrangig den jüngsten geprüften Push der aktiven Generation. Für Markpreis
und Orderbuch müssen bei Auswahl noch fünf Sekunden Gültigkeit verbleiben.
Die zeitlichen Grenzen werden bei Verwendung und simuliertem Fill erneut geprüft.

Bei fehlendem, zu altem oder abgelaufenem Push greift der reguläre GET.
Die bisherige begrenzte Ersatzwahl zwischen zwei GETs gilt ausschließlich
für echte GET-Belege. Ein zusätzlicher Versuch bei isoliertem Altersfehler
erfordert weiterhin die gesonderte Bestätigung des Abrufbudgets je Slot.
Der Wechsel der Quelle erteilt keine solche Bestätigung.

Für die Prüfung die Originalnachricht und den Abo-Beleg je Generation im
Sitzungsarchiv `<S>-funding-ws` mit der jeweiligen Marktaufnahme vergleichen.
Ein direkter Push hat das Schema `scheduled.funding.ws.v1`. Ein vorhandener
GET-Vergleich ist eine zusätzliche Diagnose. Die Abrechnung einer gehaltenen
Position verwendet weiterhin die Funding-Historie und die zugehörigen
abgeschlossenen Markpreis-Kerzen. Die Lernzulassung bleibt separat.

## Paper 5 nach belegter Funding-Ablehnung vor der Sitzung freigeben

Der [Prüfer für Paper 5](../../../scripts/ops/scheduled_test_slots_v1/paper5_prestart.py)
ist nur für einen fehlgeschlagenen Erststart von LANE_5 mit einem Perpetual
vorgesehen. Die Vorschau liest GitHub und die vorhandenen lokalen Originale.
Der aktuelle saubere Main liefert die Prüflogik. SOURCE_SHA gehört zum
ursprünglichen Auftrag. Die Git-Objekte des geprüften Startpfads von #7671
und des ursprünglichen Laufs müssen lokal verfügbar sein.

```sh
./scripts/pt -m scripts.ops.scheduled_test_slots_v1.paper5_prestart \
  --root "$HOST_ROOT" --run-id "$RUN_ID" --source-sha "$SOURCE_SHA" \
  --approved-sha "$SHA" --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

Der Empfänger speichert beim alten Start nur den Exit-Code. Die Vorschau
rekonstruiert die Ablehnung anhand der gespeicherten öffentlichen Daten.
Sie prüft die ursprüngliche Zuordnung über N5, das leere Eröffnungskonto,
FX, Reconciliation und Cap24. Beide Marktaufnahmen müssen zur Sitzung und
zu den Zeitgrenzen im Journal passen. Die Funding-Antwort muss bereits
beim Empfang älter als 180 Sekunden gewesen sein. Die Marktprüfung mit einem
leeren Reader muss dieselbe Ablehnung beim letzten Empfang und beim
journalisierten Fehler ergeben. Die frühere Funding-Antwort wird nicht eingesetzt.

Eine laufende Vorbereitung, ein belegter Starter, ein vorhandener Sitzungspfad,
ein Wiederaufnahmeversuch oder fehlende Belege sperren die Freigabe.
Bei abweichender Startlogik ist eine neue Prüfung erforderlich.

Erst nach Prüfung von Sitzung, Quellrevision und proof_sha256 denselben Aufruf
mit `--confirm-proof "$PROOF_SHA256"` wiederholen. Die Prüfung läuft erneut.
Der Übergang von `UNCERTAIN` nach `PAPER5_PRESTART_REJECTION_VERIFIED`
speichert den Prüfwert und das Ereignis in einer Transaktion. Eine Wiederholung
mit demselben Beleg erzeugt keinen weiteren Eintrag. Der frühere Exit-Code bleibt
im Verlauf erhalten. Nur ein anderer Auftrag kann den Slot wieder belegen.

Der Vorgang erzeugt weder Sitzung noch Fill, Kapitalbuchung oder Lernbeleg.
A und B erhalten keine bestätigte Rückmeldung. Für gestartete Sitzungen
bleiben die bisherigen Regeln für Abschlussprüfung und Wiederaufnahme maßgeblich.

## Funding beim Erststart von Paper 5

Der [Funding-Vertrag für Paper 5](../specs/PAPER_SLOT5_FUNDING_V1.md) beschreibt
die Bindung von N5, Auftrag, eigenem öffentlichen WebSocket, GETs, Konto,
DDO und Lernprüfung. Der eigene WebSocket liefert bei periodischen Kontrakten
den aktuellen Satz vor und während der Sitzung. Die gesonderte Bestätigung
für einen weiteren GET bleibt erforderlich. Die Freigabe eines anderen Slots
hat keine Wirkung auf diesen Vertrag.

Bei neu vorbereiteten Perpetuals von Paper 5 bindet die Kontoeröffnung den
SHA-256-Wert des Empfangsprotokolls an die Sitzung und ihre N5-Auswahl.
Die erste Marktaufnahme fordert weiterhin alle Quellen an. Ein gültiger
aktueller WebSocket-Beleg hat Vorrang. Bei REST-Rückfall darf der Starter
einmalig einen zeitlich neueren GET aus der Vorbereitung prüfen, wenn der
Start-GET beim Empfang bereits älter als 180 Sekunden ist.

Dafür müssen Sitzung, Slot, Instrument, Methode, Abrechnungszeiten, Rate und
Grenzen übereinstimmen. Der frühere Empfang darf höchstens 15 Sekunden und
das zugehörige Börsenereignis höchstens 180 Sekunden zurückliegen. Die
frühere der beiden Fristen gilt auch beim simulierten Fill. Mark, Index,
Orderbuch und aktuelle FX-Bewertung stammen weiter aus der Startaufnahme.
Das Eröffnungskonto behält seinen ursprünglichen Umrechnungskurs.

Das Sitzungsprofil hält den Startabruf und bei Ersatz beide Referenzen fest.
Wiederaufnahme und Abschlussprüfung rekonstruieren die Auswahl zur damaligen
Beobachtungszeit. Die Vorbereitung steht späteren Abrufen und der
Funding-Abrechnung nicht als Ersatz zur Verfügung. Die Auswahl allein
belegt weder eine Buchung noch einen Abschluss oder eine Lernzulassung.
Alte Bindungen ohne diesen Prüfwert bleiben im bisherigen Verfahren.
Die historische Freigabeprüfung oben gilt nur für ihren geprüften Quellstand.

## Lernkreislauf

Das [Master Runbook](../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md),
die [Betriebsgrenzen](../specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md)
und das [Learning Master Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
(Abschnitte 3, 4, 18, 22 und 25) trennen Entscheidung, spätere Messung,
Attribution, LearningState, Forschung, Optimierung und Anwendung. Die Run-ID
ist Transportidentität. Sie ersetzt weder Entscheidungszeit noch Messfenster.
Eine spätere Messung kann dem auslösenden GitHub-Lauf hier nicht vorliegen.
Die vier Testbelegreihen bleiben getrennt. Es gibt keinen Import historischer
Paper-Läufe, keine automatische Lernzulassung, keine Änderung an den Lernfenstern,
keinen Slot 3 und keine Live-, Broker- oder Orderfreigabe.

## Diagnostik für den nächsten Durchlauf

Bei natürlichen DNS-Fehlern wartet die Shadow-Sitzung zwischen den Versuchen
1, 2, 4 und danach höchstens 8 Sekunden. Die Obergrenzen für Versuche und
Zeit gelten weiter. Ein `dns_retry_wait` ist kein Marktempfang. Für die
Fortsetzung bleiben frische Daten und Bestandsabgleich erforderlich. Abbrüche
nur mit den oben beschriebenen getrennten Prüfern abschließen.

Die Offline-Forschung bindet vor dem Start die Vorstundenrendite als festen
Vergleich für die drei möglichen Zielstunden. Die erste volle UTC-Stunde ist
der gemeinsame Buchungszeitraum von Rang 1 und Rang 4. In der jeweiligen
Forschung unter `core` enthalten `shadow-net.json` und auf Rang 1
`rank-comparison.json` die Veränderung des simulierten Eigenkapitals und
deren Differenz. Unterschiedliche Währungen, Modellparameter, Zeitfenster
oder fehlende frische Randwerte verhindern den Vergleich. Die gleiche
Währung prüft keine identische Instrumentengröße. Abweichende Rankings sind
ausgewiesen. Rang 4 ist selbst ausgewählt. Ein Paar belegt keinen kausalen
Vorteil gegenüber einer zufälligen Auswahl. Enthaltene Gebühren, Slippage und
gebuchtes Funding nicht erneut abziehen. Offene Positionen bleiben bewertet.

Für gebuchte Ersteinstiege verknüpft `entry-schedule.json` die Fälligkeit
mit den Originalzyklen. Der Forschungsdienst prüft auch nach Abschluss der
ersten Aufnahme die spätere Fälligkeit. Pro Zielstunde zählt nur der erste
Einstieg. Das Ergebnis in `entry-<Endzeit>&#47;result.json` ist ein
Markpreisvergleich ohne Handelsfreigabe. Die Zeitgrenze bleibt unverändert.
Bei Paper können Signal und spätere Ausführung unterschiedliche Belege haben.
Die Rekonstruktion benutzt für den Scope den ursprünglichen blockierten
Markt und für die Buchung das tatsächlich genutzte Orderbuch. Eine belegte
Funding-Auswahl wird erneut mit dem zuständigen Prüfer validiert.

## Marktversorgung und vorgemerkte Wechsel in Paper 2 und 5

Nach der eigenständigen Aufnahme 0 sammelt der [Paper-Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py)
bei den beiden gerankten Paper-Slots bis zu sechs unabhängige Quellen parallel.
Er wartet auf alle Schreiber, bevor er Buch und Mark parallel liest. Vollständige
Pakete starten frühestens nach 700 ms, nach einer abgelehnten Erfassung nach
900 ms, jeweils ab Abrufstart. Die zusätzliche Scope-Beobachtung bei
Funding-Lücken bleibt ohne Ausführungsrecht und ist auf drei Paare je 2,1 s
begrenzt. Ein langsames Netzwerk kann die Abstände verlängern.

Die [Sitzungsverwaltung](../../../scripts/ops/paper_funding_session_v1.py) prüft
nach einem Abbruch das Journal und dieselbe Zuordnung erneut. Auch 120 s
ohne fortschreitenden Funding-Zeitstempel beenden die laufende Verbindung.
Der Neuaufbau erhält ein eigenes Abo. Wiederholte Fehlversuche werden bis
auf 30 s Abstand begrenzt. Ein erneuter Zeitstempel einer alten Generation
frischt den Empfang nicht auf. Bei einer während des normalen GET eintreffenden
gültigen Meldung darf diese eine nachweislich überalterte Antwort vor dem
neuen Buch ersetzen. Dann liegen die abgewiesenen Originale im Unterordner
`stale-get`. Es gibt keinen zusätzlichen Startversuch. Die Zeitgrenzen
gelten auch für die Entscheidung und den simulierten Fill.

Die [Wechselprüfung](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_switch_review_v1.py)
rekonstruiert aus der ursprünglichen Gegenbewegung und dem Referenzreset den
vorherigen Extremwert. Sie prüft mit aktueller finalisierter G17-Historie und
neuem Mark erneut L8 bis L10. Eine nicht mehr bestätigte Richtung oder ein
fehlender Beleg führt zu `SCOPE_RECHECK`. Der bestehende Scope-Abgleich hat
weiterhin Vorrang. Nur der ursprüngliche Owner kann nach bestandenen Prüfungen
den Wechsel buchen. Die erneute Prüfung bleibt im Plan gebunden und wird beim
Rücklesen nachgerechnet. Kein zusätzlicher Richtungsentscheid oder DDO-Eintrag.

Für jeden vollständigen Versuch im öffentlichen Marktarchiv den
[Zeitbeleg](../../../scripts/ops/paper_market_timing_v1.py) `market-timing.json`
mit Abruf und Ergebnis abgleichen. Aufnahme 0 hat `initial-market-timing.json`
ohne Dauer der vorangehenden Vorbereitung. Bei einem Fehler den Sperrgrund
prüfen. Die Zeit bis zur Bestätigung des ersten Fills ist eine obere Grenze.
Bei Wechseln gilt die Zeit nach dem Buchungs-Readback. Originalsignal, letzte
Markaufnahme und Orderbuch haben getrennte Uhren. Lokale Dauern stammen aus
der monotonen Uhr. Ereignisabstände über Geräte hinweg erfordern synchronisierte
Uhren. Fehlende Zeitbelege separat zählen. Für jede Sitzung die Abdeckung,
p50, p95, p99 und Maximum einschließlich der Sperren berichten. Der Diagnosewert
für das Minutenvolumen stammt allein aus der finalen Handelskerze. Er verändert
die Auswahl und die Entscheidungseingaben nicht.
