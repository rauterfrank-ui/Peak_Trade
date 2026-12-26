---
docs_token: DOCS_TOKEN_SOLO_PAPER_ROLES_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Einpersonenbetrieb · Rollen und Schlüsselprobe

**Etappe 1 ist eine Offline-Prüfung.** Eine Person trägt die Verantwortung und
bestimmt den zulässigen Rahmen. Drei Programme erfüllen getrennte Aufgaben.
Alle drei unterliegen derselben Verwaltung. Organisatorisch unabhängige
Verwahrung bleibt unbelegt. Der bestehende [Kalender](../../../scripts/ops/paper_evidence_v1/calendar.py)
und die bisherigen Anforderungen an externe Bestätigungen bleiben unverändert.
Es gibt keinen automatischen Wechsel zwischen beiden Verfahren.

## Verantwortlichkeiten im vorgesehenen Ablauf

| Stelle | Aufgabe | Grenzen |
|---|---|---|
| Betreiber | Bestätigt separat den Rahmen, die Programmstände und öffentlichen Schlüssel. Kann die Bestätigung jederzeit zurückziehen. | Keine stillschweigende Verlängerung durch Lernsoftware. |
| Mandatsdienst | Prüft Kalender und die konkrete Anfrage nach der Instrumentauswahl gegen den bestätigten Plan. | Keine Blankofreigabe, keine Bestätigung der eigenen Ergebnisse. |
| Produzent | Dokumentiert Herkunft, Zeitfolge, Originale, Abschluss und Sequenzende. | Keine Mandatserteilung und keine Änderung der Regeln. |
| Prüfdienst | Rekonstruiert die Anfrage und die Messung direkt aus den Originalen. Prüft den ersten zulässigen Messpunkt, Lücken, Anzahl und Ende. | Lesezugriff auf Originale. Bei Abweichung keine Gegenzeichnung. |
| Wächter | Kann den Ablauf auch ohne Signatur oder Auswertung stoppen. | Sein Heartbeat ersetzt keine Rollenbestätigung. |

Für einen später genehmigten Einzellauf wären Mandat und Prüfung gemeinsam
für Kalender und Paper-Anfrage zuständig. Produzent und Prüfung wären gemeinsam
für Abschluss und Sequenzende zuständig. Die zulässige erste Beobachtung
umfasst Shadow 1 und 4 sowie Paper 2 und 5 mit `wait` und `OBSERVE`.
Die Probe erteilt keine dieser Befugnisse. Sie lässt keine automatische
Folge, kein Training, keine Übernahme, kein Testnet, kein Live und keine
Orders zu. Ein erfolgreiches Ergebnis beendet die Probe.

## Ausführbarer Vertrag

Der [Prüfer](../../../scripts/ops/offline_solo_roles_v1.py) verarbeitet ein
öffentliches Register. Der Betreiberbezug und der Studienplan sind jeweils
durch einen vorab bestimmten SHA-256-Wert bezeichnet. Dazu kommen die
vollständige Git-Revision, drei verschiedene öffentliche Ed25519-Schlüssel,
drei verschiedene SHA-256-Werte der Programme und eine Gültigkeit in ganzen
Unix-Sekunden. Der Anfang zählt, das Ende ist ausgeschlossen. Die Prüfsumme
über das kanonische Register bindet auch die Rollenverteilung. Private
Schlüssel und Entsperrdaten gehören weder ins Register noch ins Protokoll.

1. Der Aufrufer stellt den aktuell bestätigten Registerwert, die Revision,
   den Plan, die gemessenen Programme und die Zeit separat bereit. Diese
   Angaben müssen bei einer späteren Integration aus vertrauenswürdigen
   Quellen außerhalb der eingereichten Daten stammen. Die Tests simulieren
   diese Quellen. Das Berechnen der Prüfsumme allein bestätigt keinen Betreiber.
2. Vor der ersten Anfrage und nach jeder Antwort prüft das Modul die Bindung,
   Gültigkeit und den Widerruf. Ein fehlender aktiver Wert bedeutet Entzug.
   Ein Zeitrücksprung, ein abweichendes Programm oder eine fehlende Antwort
   verhindert einen Erfolgsbeleg.
3. Pro Versuch wird eine neue Zufallsanforderung erzeugt. Jedes Programm
   signiert ausschließlich `solo.possession.v1` mit eigener Rolle,
   Registerwert, Zufallsanforderung und `authority=NONE`. Die vorhandene
   [Signaturprüfung](../../../scripts/ops/offline_paper_study_v1.py) prüft
   alle drei Antworten. Eine Wiederholung braucht frische Nachweise.
4. Der Rückgabewert dokumentiert Schlüsselbesitz zur Probe und weist die
   gemeinsame Verwaltung aus. Die Zeiten sind Beobachtungen des Aufrufers.
   Der Beleg ist kein Kalender, kein Auftrag und kein unabhängiger Zeitstempel.

Ein Änderungs- oder Verlustfall beendet die Gültigkeit des bisherigen
Registers. Erneuerung benötigt ein neu bestätigtes Register und neue
Nachweise. Alte Originale und öffentliche Schlüssel bleiben der damaligen
Generation zugeordnet. Bei Schlüsselwechsel bleibt die laufende Reihe
gesperrt. Die [Folgeprüfung](../../../scripts/ops/paper_evidence_v1/progression.py)
verlangt dieselben Schlüssel für zusammengehörige Vorschauen.

## Isolierte Abnahme

Die [Tests](../../../tests/ops/test_offline_solo_roles_v1.py) prüfen den
Vertrag mit künstlichen Daten. Der macOS-Test benötigt Swift und führt den
[Helfer](../../../tests/ops/fixtures/solo_store_v1.swift) in einem temporären
privaten Ordner aus. Er benutzt ausschließlich den dortigen Dateischlüsselbund.
Die Benutzerauswahl wird vor und nach der Probe verglichen. Zugriffsabfragen
sind abgeschaltet. Jede Funktion läuft in einem neuen Prozess. Ein verweigerter
Fremdzugriff zählt nur bei einer Ablehnung durch macOS. Fehlende Programme,
fehlende Einträge und Fehler des Helfers zählen nicht als solcher Nachweis.

Die Steuerung des Versuchs hält ein einmaliges Entsperrgeheimnis im Speicher
und übergibt es dem Verwaltungshilfsprogramm über die Standardeingabe.
Nach der Probe wird die Ablage entfernt. Es gibt keine automatische
Entsperrung nach Verlust dieses Geheimnisses. Die verwendeten älteren
Dateischlüsselbund-APIs dienen ausschließlich der isolierten Probe.
[Apple beschreibt die Grenzen der beiden Schlüsselbundvarianten](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains).

Ein gemeinsam verwalteter Mac bleibt eine gemeinsame Vertrauensgrenze.
Die Probe belegt weder Schutz vor dem Administrator noch Schreibschutz der
Originale, verlässliche externe Zeit, unbeaufsichtigte Entsperrung nach
Anmeldung oder Wiederaufnahme nach Rechner- und Stromausfall. Vor der
Dienstanbindung sind diese Grenzen und die sichere Schlüsselbereitstellung
gesondert zu prüfen. Bei fehlender Bestätigung bleibt die Anlage pausiert.

## Etappe 2 · Drei Rollendienste im Offline-Verfahren

Die [beiden Aufrufe](../../../scripts/ops/solo_paper_v1/__init__.py) arbeiten
auf einem isolierten Prüfbestand. Sie brauchen keine Börsenverbindung und
schreiben keine Aufträge, Zertifikate oder Startmarker. Die Dienste sind
aufrufbare Funktionen. Die getrennten Signierprogramme im macOS-Test werden
für jeden Vorgang neu gestartet. Es gibt keine laufenden Hintergrunddienste.

### Was von außen vorliegen muss

Der [Fall](../../../scripts/ops/solo_paper_v1/common.py) bindet das öffentliche
Register aus Etappe 1 an die Prüfsumme der Kalendervorschau, Messdauer und
maximale Lücke in Sekunden. Zeit und Programmstände kommen aus einer separat
übergebenen Zustandsabfrage. Der Aufrufer liefert den ursprünglichen Lauf,
den Empfängerordner im Prüfbestand und den vorab gesicherten Anfragewert.
Bei Abschluss kommen die Prüfsummen von Auftrag und Abschlussanfrage hinzu.
Die Testdaten sind künstlich. Die Angaben zum Betriebszustand und die
Bestätigung durch den Betreiber sind im Test nachgebildet.

Der vorhandene Kalender und der archivierte Paper-Auftrag behalten ihre
ursprünglichen Signaturen. Die Bindung an die Vorschau schützt die
Zuordnung dieser Archivschlüssel. Die neuen Schlüssel bestätigen nur das
Ergebnis der nachstehenden Prüfung. Eine Einzelbestätigung enthält Rolle,
Prüfphase, Registerwert, Zeitpunkt, Prüfsumme des Gegenstands und
`authority=NONE` im Format `solo.decision.v1`.

### Ablauf je Paper-Slot

1. **Anfrage** · `assess_request` lässt [Mandatsdienst](../../../scripts/ops/solo_paper_v1/mandate.py)
   und [Prüfdienst](../../../scripts/ops/solo_paper_v1/reviewer.py) die
   signierte Vorschau und die konkrete Anfrage jeweils erneut lesen. Beide
   rekonstruieren die Anfrage mit dem gemeinsamen Fachvertrag aus Lauf,
   Profil, veröffentlichter N5-Auswahl, Plan und Journalbezug. Die frühere
   Auswahl muss zum Anfragezeitpunkt und beim Entscheid gültig sein.
   Die Anfrage darf nur zum ersten Entwicklungstermin für Slot 2 oder 5
   gehören. Ein fremdes Instrument wird abgelehnt. Es gibt keine Ersatzwahl.
2. **Abschluss** · `assess_capture` setzt beide Anfragebestätigungen
   und einen getrennt bereitgestellten, signierten Archivauftrag voraus.
   Der [Produzent](../../../scripts/ops/solo_paper_v1/producer.py) liest die
   Paketkette vom Ende zum Anfang und prüft die gespeicherten Ergebnisse.
   Die Abschlussbestätigung bindet die komplette Abschlussanfrage, das
   Sequenzende, die Messpunkte und beide vorherigen Bestätigungen.
3. **Gegenprüfung** · Der Prüfdienst geht vorwärts vom Auftrag aus.
   Er rekonstruiert die Marktbeobachtungen mit dem bestehenden
   [Replay](../../../scripts/ops/paper_evidence_v1/replay.py) aus den
   ursprünglichen Antwortbytes. Er prüft die Eingaben, die zeitliche
   Reihenfolge, die größte Messlücke und beide Uhren. Zusätzlich gilt der
   [gemeinsame Abschlussvertrag](../../../scripts/ops/solo_paper_v1/capture.py).
   Er verlangt unter anderem den ersten gespeicherten Ergebnisbeleg, das
   ursprüngliche Zeitfenster und ein zum Instrument passendes, unbelastetes
   Paper-Konto. Die Prüfung benötigt kein bereits fertiges Host-Zertifikat.
4. **Rücklesen** · `reviewer.readback` prüft die Originale und beide
   Unterschriftenpaare erneut ohne Signierzugriff. Erst dann liefert
   `assess_capture` die Belege und den Bericht zurück. Der Bericht
   bestätigt einen einzelnen geprüften Paper-Fall. Er erteilt keine
   Freigabe und schließt die Gesamtserie nicht ab.

### Gültigkeit und Grenzen

Vor und nach der Signatur werden die Originale erneut ausgewertet. Zeit,
Widerruf, Programmwechsel und Gültigkeit werden auch bei der Rückgabe
geprüft. Scheitert ein Schritt, bleibt das Ergebnis unbestätigt. Eine
einzelne Signatur genügt nie. Bei Verlust einer Quelle gibt es keine
automatische Reparatur. Die [Tests](../../../tests/ops/test_solo_paper_services_v1.py)
umfassen unter anderem einen nachträglich veränderten Markpreis mit
konsistenter Belegkette und gültiger Produzentensignatur.

Dieser erste Prüfpfad akzeptiert vollständige Beobachtungen mit
`EVALUATED`, ohne abgewiesene Pakete, Positionen oder Fills. Der
Auftragsablauf entspricht dem Ende des reservierten Fensters. Die
Abschlussprüfung muss vor dem festgelegten Auswertungstermin fertig sein.
Die Signierer bestätigen lokale Zeiten ohne externen Zeitstempel.
Wiederholte Prüfungen derselben Originale sind möglich. Eine einmalige
operative Verwendung, die Anfrageausstellung nach N5 und die Veröffentlichung
des Host-Zertifikats bleiben gesonderte Integrationsschritte. Die in
Etappe 1 beschriebenen Grenzen der Schlüsselverwaltung bleiben bestehen.

## Etappe 3 · Einmalige Ausstellung nach N5 im isolierten Versuch

Der [Aussteller](../../../scripts/ops/solo_paper_v1/issuance.py) übernimmt die
konkrete Paper-Anfrage des [Empfängers](../../../scripts/ops/paper_evidence_v1/scope.py).
Er stellt je Slot 2 und 5 höchstens einen Beobachtungsauftrag für den ersten
Entwicklungstermin aus. Jeder Slot hat einen eigenen Verbrauchsbeleg. Kein
Auftrag erlaubt einen Kauf, Verkauf, Folgestart oder Zugriff auf Testnet.

### Übergabe und Isolation

Der Aufrufer übergibt an `issue_once` den Fall aus Etappe 2 mit der direkt
beim Schreiben von `request.json` erhaltenen Prüfsumme, eine unabhängige
Zustandsabfrage und die beiden Signierfunktionen. Der ursprüngliche Wert muss
außerhalb der nachträglich lesbaren Anfrage übernommen werden. Die
[Integrationstests](../../../tests/ops/test_solo_issuance_v1.py) greifen
diesen Wert am Schreiber ab und rufen den Aussteller im Wartefenster auf.
Im installierten Empfänger ist kein solcher Aufruf hinterlegt.

Für diese Probe müssen das bestätigte Rollenregister und der signierte
Kalender dieselben drei öffentlichen Schlüssel enthalten. Der Kalender
bindet als Empfänger die Prüfsumme einer inerten Beschreibung des privaten
Testpfads aus `rehearsal_receiver`. Dieser Beschreibung fehlt die vom
[Installationsprüfer](../../../scripts/ops/offline_paper_study_v1.py)
verlangte Programmrevision. Nur im simulierten Empfang wird diese Prüfung
ersetzt. Eine gesonderte Gegenprobe prüft die Ablehnung am Originalprüfer.
Das Feld `PUBLIC` bezeichnet hier das Eingabeformat der künstlichen Testdaten.

### Entscheidung und Wiederaufnahme

1. Der Aussteller prüft die Originale, die aktuelle N5-Bindung und das
   Zeitfenster. Im isolierten Journal müssen Lauf, Studienkennung, Sitzung
   und Frist passen. Der Slot muss vor der Anfrage in `PREPARING` stehen
   und noch ohne Startbindung sein. Beide Pausen des Testbestands,
   ein geschlossener Termin oder ein vorhandener Übergabebeleg sperren die
   Ausstellung.
2. Im Serienordner wird das Verzeichnis je Slot exklusiv angelegt und
   sein Eintrag synchronisiert. Schon das Verzeichnis sperrt weitere
   Versuche. Darin bindet `intent.json` die Anfrage an Sitzung und Register.
   Mandat und Prüfung bewerten die Anfrage wie in Etappe 2. Die beiden
   Antworten werden in `decisions.json` festgehalten.
3. Aus den Originalen entsteht der genaue Auftrag mit `wait` und
   `authority=NONE`. Mandat und Prüfung signieren ihn getrennt. Nach jeder
   Signatur werden Zustand, Auswahl, ursprüngliche Anfrage und Auftrag
   erneut geprüft. `publication.json` bindet die Prüfsummen beider
   Entscheidungen und der vorgesehenen Ausgabedatei. Erst danach erscheint
   `release.json` über den [Schreiber ohne Überschreiben](../../../scripts/ops/autonomy_control_v1/entwicklungsakte.py).
   Der vorhandene Empfänger prüft selbst und speichert den Auftragswert.
4. Bei unklarer Rückmeldung prüft `inspect_issue` die gespeicherten
   Originale, beide Signaturpaare und die tatsächlich erschienene Datei
   ohne Schreib- und Signierzugriff. Dabei gelten Registergültigkeit und
   Widerruf weiter. Das Ergebnis belegt die historische Ausstellung.
   Aktuelle Startberechtigung, Annahme durch den Empfänger und erfolgreicher
   Abschluss benötigen eigene Belege. Ein fehlender oder widersprüchlicher
   Beleg bleibt ein Klärfall. Kein Löschen der Sperre oder erneutes Signieren.

Die Einmaligkeit setzt den Erhalt des Serienordners voraus. Dateisystem,
Journal und Widerruf bilden keine gemeinsame Transaktion. Eine Änderung
nach der letzten Prüfung ist am Empfänger erneut zu bewerten. Der Versuch
ersetzt weder einen dauerhaft geschützten Speicher noch eine unabhängige
Wächterprüfung. Die Tests simulieren Zeit, Programme, Vorabzustimmung und
Betriebszustand. Die automatische Veröffentlichung der Abschlusszertifikate
und die Anbindung an einen Betrieb bleiben gesonderte Schritte.

Für die Auftragsunterschriften verwendet die Probe flüchtige Schlüssel
der vorhandenen Python-Bibliothek PyNaCl. Der ältere macOS-Test prüft
Schlüsselbesitz und Rollenentscheidungen. Die dauerhafte Schlüsselablage
und die Signatur vollständiger Aufträge durch macOS-Dienste sind offen.

## Etappe 4 · Abschlussbescheinigung vor der Auswertung

Die [Bescheinigung](../../../scripts/ops/solo_paper_v1/certification.py)
verbindet die geprüfte Ausstellung aus Etappe 3 mit der Gegenprüfung aus
Etappe 2. Die Eingaben sind der ursprüngliche Fall, die Auftragsprüfsumme
und der Rückgabewert von [Capture.freeze](../../../scripts/ops/paper_evidence_v1/host.py).
Die Ablaufsteuerung muss diesen Wert bei der Übergabe festhalten. Die
Bescheinigung eines einzelnen Paper-Slots startet keine Auswertung.

### Voraussetzungen

- Der Empfänger ist die signierte Testbeschreibung aus Etappe 3. Die
  Ausstellung, die Annahme durch den Empfänger und der gespeicherte
  Startbeleg müssen zu derselben Anfrage und demselben Auftrag gehören.
- Das isolierte Journal belegt den Lauf, den ursprünglichen Start und
  die Rückkehr. Die Prüfung verwendet die [bestehende Zuordnung der
  Ereignisse](../../../scripts/ops/paper_evidence_v1/handover.py).
  Bei ungeklärtem Ausgang, verändertem Profil oder einem Abschluss vor
  dem Sequenzende bleibt der Slot unbestätigt.
- Zulässig ist die erste vollständige Beobachtung ohne Ausführung,
  Position oder Permit. Der gespeicherte Abschluss und das Journal müssen
  beide `WINDOW_ENDED_BEFORE_FIRST_FILL` belegen. Auftragswiderruf,
  Registerentzug oder das Erreichen von `review_at` sperren die Abnahme.

### Ausstellung und Rücklesen

1. `certify_once` beansprucht einen eigenen Versuch je Termin und Slot.
   Die Datei `intent.json` bindet das Register, die Ausstellung, den
   Abschluss und die Rückkehrbelege. Der Versuch bleibt auch nach einem
   Prozessabbruch verbraucht.
2. Produzent und Prüfdienst prüfen die gespeicherten Ergebnisse und die
   ursprünglichen Antwortbytes. Erst nach beiden Rollenentscheidungen
   und dem erneuten Lesen signiert jede Rolle die Abschlussanfrage und
   das Sequenzende getrennt. Nach jeder dieser Unterschriften werden
   Auftrag, Journal, Messung und Entscheidungen erneut geprüft.
3. Der [gemeinsame Bericht](../../../scripts/ops/paper_evidence_v1/audit.py)
   berechnet die Host-Bescheinigung. Der reguläre Einstieg `audit.certify`
   behält seine Prüfung der Installation. Der isolierte Einstieg verlangt
   stattdessen den vorab bestätigten Testempfänger. Er speichert die
   erwarteten Prüfsummen in `publication.json` und veröffentlicht
   `host.json` zuletzt im vorhandenen Archivformat.
4. `inspect_certificate` rekonstruiert den Bericht ohne Signierzugriff.
   Eine unterbrochene Veröffentlichung wird weder ergänzt noch ersetzt.
   `inspect_pair` verlangt beide Paper-Slots desselben Laufs. Nach dem
   zweiten Rücklesen prüft die Funktion beide Auftragsbindungen und
   Bescheinigungen nochmals. Erst dann liefert sie die beiden Prüfwerte.
5. Die [bestehende Auswertung](../../../scripts/ops/paper_evidence_v1/service.py)
   ermittelt die Prüfwerte aus den Archiven selbst. Am Auswertungstermin
   prüft der [Kalender](../../../scripts/ops/paper_evidence_v1/calendar.py)
   die Zertifikate, die Abschaltung, die Journalereignisse und die beiden
   Shadow-Fenster. Die unabhängige Abschaltung bleibt von der Ausstellung
   getrennt. Ein Teilergebnis darf sie nicht verzögern.

### Reichweite der Probe

Der [Integrationstest](../../../tests/ops/test_solo_certification_v1.py)
verwendet temporäre Schlüssel, künstliche Marktdaten und eine simulierte
Zeitachse. Er prüft die Übergabe bis zu zwei gemessenen Beobachtungen
im Vier-Slot-Bericht. Installation, Wächterübergabe, Stillstand und
Teile der Host-Abschlussprüfung sind simuliert. Die Probe belegt weder
einen zweistündigen Betrieb noch eine organisatorisch unabhängige Prüfung.
Die Unterschriften betreffen die Messung und das Sequenzende. Die
Journalzuordnung und der Veröffentlichungsbeleg sind lokale Nachweise.
Sie benötigen einen unveränderten Speicher. Die Dateischritte und der
Widerruf sind keine gemeinsame Transaktion. Eine spätere Änderung muss
der jeweilige Verbraucher erneut prüfen. Keine Trainingsfreigabe, kein
Folgetermin und keine Änderung an Testnet oder Live.

## Etappe 5 · Vom Termin bis zur abgeschalteten Vier-Slot-Auswertung

Der [isolierte Gesamttest](../../../tests/ops/test_solo_rehearsal_v1.py)
verbindet die vier vorherigen Etappen mit dem bestehenden
[Dienst](../../../scripts/ops/paper_evidence_v1/service.py), dem
[Wächter](../../../scripts/ops/paper_evidence_v1/supervisor.py) und der
[Abschaltung](../../../scripts/ops/paper_evidence_v1/handover.py).
Der Dienst kann eine fehlende Bescheinigung im isolierten Einpersonenversuch
abschließend behandeln. Die Installation bleibt unverändert. Die Änderung
erteilt keine Betriebsfreigabe.

### Versuchsaufbau

- Der [Dienstsimulator](../../../tests/ops/test_paper_service_v1.py)
  verarbeitet die Dienstbefehle in einem privaten temporären Ordner.
  Die Zustände der sechs Dienste, die Pausen und die beiden Startmarker
  liegen nur dort. Slot 3 bleibt deaktiviert. Die Testdaten enthalten
  keine persönlichen Schlüssel oder Börsenzugänge.
- Der Test übernimmt vorab registrierte Pläne und veröffentlicht künstliche
  N5-Daten. Er prüft Schlüsselbesitz, signierten Heartbeat, gehaltene
  Dateisperre, Bereitschaft und die Übergabe nach `POLL_OK`. Nur im
  Testjournal spielt der Test die einmalige Anforderung nach. Der
  installierte manuelle Start erhält keine Automatik.
- Die Uhr liefert reproduzierbare Zeitpunkte an den laufenden Wächter.
  Im vollständigen Versuch erzeugt und prüft der vorhandene Schreiber
  alle 734 Heartbeats des Testplans im Abstand von 15 simulierten
  Sekunden. Die Fehlerfälle überspringen ruhige Abschnitte. Der
  Zeitraffer trifft keine Aussage über reale Antwortzeiten.
- Shadow 1 und 4 liefern Messfenster. Paper 2 und 5 durchlaufen die
  Ausstellung, die aufgezeichnete Beobachtung, den Abschluss und die
  Gegenzeichnung. Für den zweiten Abschluss und den Wächter stehen
  getrennte Ausführungsstränge bereit. Der Wächter wartet beim Stopp
  auf keine Unterschrift.
- Vor der ersten Deaktivierung müssen beide Pausen bestehen. Der Test
  prüft alle sechs Deaktivierungen und alle sechs Entladungen, die
  tatsächliche Rückmeldung des Simulators, das Journal und die
  unveränderte Archivierung der Startmarker. Erst danach erreicht die
  Uhr den Auswertungstermin.

### Ergebnisse, die der Test verlangt

| Fall | Geprüfte Wirkung |
|---|---|
| Vollständig | Ein Vier-Slot-Bericht mit der ursprünglichen Übergabe und den zwei unabhängig nachgelesenen Zertifikatswerten. Beide Beobachtungen sind gemessen. Keine Ausführung, kein Training, kein automatischer Folgestart. |
| Abschlussanfrage von Slot 5 fehlt | Der Aussteller fordert keine Signatur an. Die Abschaltung gelingt. Es entsteht kein vollständiger Bericht. |
| Prüfdienst fällt nach dem Stopp aus | Eine rechtzeitige Ersatzantwort zum selben Gegenstand ermöglicht die vollständige Auswertung ohne Neustart der Messung. |
| Prüfdienst fällt erneut aus | Der Aussteller gibt den Fehler zurück. Der unabhängige Dienst schließt die unvollständige Serie zum Auswertungstermin selbst aus. |
| Unterbrechung nach dem Ausschluss | Der wieder aufgerufene Dienst prüft den Ausschluss und ergänzt die fehlende Dienstmeldung. |
| Prüfdienst wartet und die Wanduhr steht | Die monotone Frist stoppt die Dienste. Eine nach dem Auswertungstermin eintreffende Antwort kann das Zertifikat nicht nachreichen. |
| Ungeklärter Slot 5 | Beide Pausen und alle Dienststopps greifen. Das offene Journal verhindert die Bestätigung des Stillstands und die Archivierung. Der Eintrag bleibt ungeklärt. |
| Heartbeat bleibt aus | Bei 89 Sekunden gibt es noch keinen Stopp. Bei 90 Sekunden stoppt der Wächter vorzeitig. Der frühere Heartbeat verliert seinen Eigentumsnachweis. |

### Automatischer Abschluss ohne Bedienereingriff

Die [Ausstellung](../../../scripts/ops/solo_paper_v1/certification.py)
erlaubt nach den zwei gespeicherten Rollenentscheidungen genau eine
weitere Anfrage je ausgefallener Gegenzeichnung. Das gilt bei gemeldetem
Prozessverlust, gebrochener Verbindung oder Zeitüberschreitung
(`ChildProcessError`, `BrokenPipeError`, `TimeoutError`). Der Aufrufer
muss den Fehler melden und beim nächsten Aufruf wieder einen Prüfer
bereitstellen können. Der Aussteller rekonstruiert vorher den Gegenstand
und prüft Originale, Entscheidungen, Widerruf und Frist. Eine fachliche
Ablehnung, ein Fehler des Produzenten oder eine ungültige Unterschrift
löst keine Wiederholung aus. Der einmalige Anspruch aus Etappe 4 bleibt
verbraucht. Es gibt keine zweite Messung und keine Fristverlängerung.

Die [Abschlussprüfung](../../../scripts/ops/solo_paper_v1/settlement.py)
greift ausschließlich beim vorab gebundenen Offline-Empfänger des ersten
Entwicklungstermins. Der Wächter wartet weder auf einen Prozessfehler
noch auf den Ersatzversuch. Nach bestätigter Abschaltung und ab dem
Auswertungstermin prüft der Dienst Vorschau, Inventar, archivierte
Startmarker, ursprüngliche Übergabe, Rückkehr aller vier Aufträge und
beide Paper-Auftragsbindungen. Das geschieht vor der Auswertungsabsicht.

Fehlt eine Bescheinigung im vorhandenen Archiv, sichert der Dienst
`excluded.json` mit Generation, Inventar, Übergabe, vorhandenen Prüfwerten
und fehlenden Slots. Er meldet `EXCLUDED_INCOMPLETE` und bindet die
Prüfsumme des Ausschlusses an das Dienstergebnis. Die Serie ist damit
abgeschlossen. Weder Bedienerbestätigung noch Nachsignatur sind erforderlich.
Sie liefert keinen Lernbeleg, keine Trainingsfreigabe und keinen Folgestart.
Die Abschlussprüfung bescheinigt dabei nur die Unvollständigkeit. Sie
prüft keine wirtschaftliche Qualität der übrigen Messungen.

Veröffentlichung und Ausschluss verwenden dieselbe kurze Dateisperre.
Bei belegter Sperre scheitert der Zugriff sofort. Die reguläre Auswertung
lehnt einen Ausschluss ab. Bei einem Wiederaufruf nach gesicherter
Dienstmeldung muss der Ausschluss unverändert lesbar sein. Ein nachträglich
eingesetztes Zertifikat oder ein verlorener Beleg führt zum Fehler.
Ein offener Journalzustand, eine fremde Generation oder eine bereits
begonnene Auswertung mit unbekannter Wirkung dürfen durch diese Regel
nicht abgeschlossen werden. Die bisherigen Sperren bleiben dafür bestehen.

Die Probe ersetzt Installation, Systemdienstverwaltung, externe
Freigabedaten, reale Marktzeit und Teile der Host-Abschlussprüfung.
Sie prüft die fachliche Verarbeitung der Testdaten und die Reihenfolge
der Übergänge. Dauerhafte Schlüsselbereitstellung, getrennte Schreibrechte,
echte Systemneustarts und ein unbeaufsichtigter Dauerbetrieb bleiben offen.

## Etappe 6 · Dienstmeldung nach einem Abbruch wiederherstellen

Ein Prozess kann nach der Veröffentlichung des vollständigen
Vier-Slot-Berichts und vor der dauerhaften Dienstmeldung ausfallen.
Beim nächsten Aufruf des [Zeitdienstes](../../../scripts/ops/paper_evidence_v1/service.py)
darf die [Abschlussprüfung](../../../scripts/ops/solo_paper_v1/settlement.py)
genau diese Meldung ergänzen. Das gilt auch beim Einstieg zur
Wiederaufnahme nach der Anmeldung. Die Regel bleibt auf den signierten
Offline-Empfänger und den ersten Entwicklungstermin begrenzt.

### Prüfung und einziger Schreibvorgang

1. Zunächst greifen die bisherigen Abschaltregeln. Der Wiederanlauf
   benötigt die bestätigte Pause, entladene Dienste und ein Journal
   ohne offene Aufträge. Ein gesperrter Wiederanlauf bleibt gesperrt.
2. Die Abschlussprüfung übernimmt die vorhandenen Sperren für Steuerung,
   Host, Termin und Belege. Ein belegter Termin lässt keinen zweiten
   Prüfer gleichzeitig zu. Die Zuordnung zum Termin, der ursprüngliche
   Dienstanspruch, die Übergabe, das Verzeichnis `review-started` und
   die zur Generation gehörende `review-intent.json` müssen bestehen.
3. Der [Kalender](../../../scripts/ops/paper_evidence_v1/calendar.py)
   prüft die ursprüngliche Vorschau, die Abschaltung, vier Rückgaben,
   zwei Shadow-Fenster und beide Paper-Messungen. Im
   [Nur-Lese-Modus](../../../scripts/ops/offline_flat_originals_v1.py)
   müssen alle vom Kalender und seinen Verbrauchern erwarteten Belege
   bereits vorliegen. Die Prüfung berechnet das Ergebnis erneut und
   vergleicht es mit `review.json`. Sie schreibt keinen Ersatzbericht.
4. Danach prüft der Dienst die Zuordnung zu den vier Aufträgen, den
   Widerruf beider Paper-Aufträge, die beiden Bescheinigungen, die
   Übergabe, die Sperren und den Stillstand erneut. Erst dann darf er
   die fehlende `service-result.json` mit `REVIEW_CALLED`, Termin,
   Generation, Prüfsumme des Berichts und `authority=NONE` veröffentlichen.
   Dieselbe Meldung entsteht beim regulären erfolgreichen Abschluss.
5. Die nächste Wiederaufnahme prüft die gespeicherte Erfolgsmeldung
   erneut gegen die Originale. Meldungen aus Etappe 5 ohne zusätzliche
   Berichtsprüfsumme bleiben nach vollständiger Prüfung unverändert lesbar.
   Ein vorhandenes Ergebnis wird weder ersetzt noch hochgestuft.

| Fall | Wirkung |
|---|---|
| Dienstmeldung fehlt, vollständiger Bericht stimmt | Die Meldung wird automatisch ergänzt. |
| Abbruch vor oder nach dem Schreiben der Meldung | Der nächste Aufruf ergänzt die Meldung oder prüft die vorhandene Meldung. |
| Auswertungsabsicht vorhanden, Bericht fehlt | Keine Neuerstellung. Die Sperre wegen unbekannter Wirkung bleibt bestehen. |
| Ausschluss, abweichender Bericht, Widerruf oder fehlende Originale | Kein erfolgreicher Abschluss durch die Wiederaufnahme. |
| Ungeklärter Auftrag, verlorene Zuordnung oder anderer Empfänger | Die bisherigen Regeln gelten weiter. |

Die [Fehlerproben](../../../tests/ops/test_solo_rehearsal_v1.py)
unterbrechen die Übergabe vor und nach dem Schreiben und vergleichen
die Dateien einschließlich ihrer Identität und Änderungszeit. Die
Dateisperren koordinieren die beteiligten Programme. Sie garantieren
keine gemeinsame Transaktion über alle Dateien und das Journal.
Ein erfolgreicher Wiederaufruf bestätigt die frühere Auswertung.
Er startet weder einen neuen Termin noch Training, Testnet oder Live.
Die Probe installiert keinen Dienst und belegt keinen Rechnerneustart.

## Etappe 7 · Eine unterbrochene Auswertung automatisch abschließen

Für neue isolierte Einpersonenversuche am ersten Entwicklungstermin
gilt eine eng begrenzte Ergänzung zur Regel aus Etappe 6. Fehlt der
Bericht, darf der Dienst die begonnene Auswertung fortsetzen, wenn ihr
Prüfplan und die Originale noch nachweisbar sind. Für Altbestände ohne
Prüfplan gilt bei bereits gesetzter Prüfabsicht die bisherige Sperre.

### Vor dem ersten Auswertungsschritt

Nach der bestätigten Abschaltung prüft der Dienst weiterhin zuerst,
ob ein Ausschluss wegen fehlender Bescheinigungen erforderlich ist.
Sind beide vorhanden, bindet er in `review-plan.json` den Termin, die
Generation, das abgeschlossene Inventar, die Übergabe und die Prüfsummen
beider Bescheinigungen. Der Plan liegt vor der Startmarke und der
Prüfabsicht vor. Der Dienst darf einen Abbruch zwischen diesen Schritten
nur fortsetzen, solange weder Entwurf noch Auswertungsergebnisse vorliegen.

### Berechnung und Wiederaufnahme

Der [Zeitdienst](../../../scripts/ops/paper_evidence_v1/service.py) nutzt
bei einem Neustart und beim Wiederaufruf nach der Anmeldung dieselbe
[Abschlussprüfung](../../../scripts/ops/solo_paper_v1/settlement.py).
Vor einer Fortsetzung müssen der Stillstand, das freie Journal, die
Zuordnung zur ursprünglichen Übergabe und die Sperren bestätigt sein.
Der Neustart erwirbt die Terminsperre selbst. Im regulären Aufruf hält
sie bereits der Wächter.

1. Der [Kalender](../../../scripts/ops/paper_evidence_v1/calendar.py)
   berechnet beide Shadow-Fenster und die beiden Paper-Beobachtungen.
   Die [Vorschau](../../../scripts/ops/offline_flat_originals_v1.py)
   sammelt ausschließlich die neun vorgesehenen Ergebnisse im Speicher.
   Alle übrigen Schreibaufrufe müssen bereits vorhandene Belege bestätigen.
   Eine verschachtelte Nur-Lese-Prüfung liest weiterhin von der Platte.
2. Der Dienst bindet die Prüfsumme des erwarteten Berichts an den Plan
   in `review-draft.json`. Je Paper-Slot folgen der signierte Abschluss
   aus der vorhandenen Bescheinigung, der Beobachtungsbeginn, die
   abgeleitete Beobachtung und ihr Export. Slot 2 kommt vor Slot 5.
   Bereits gespeicherte Teile müssen lückenlos ab dem ersten Ergebnis
   vorliegen und mit der erneuten Berechnung übereinstimmen.
3. Der Kalender liest alle acht Ergebnisse samt Originalen erneut von
   der Platte und berechnet den Bericht zum Vergleich. Nur dessen Inhalt
   bleibt dabei im Speicher. Nach der erneuten Prüfung von Stillstand,
   Sperren, Widerrufen, Startmarke und Auftragsbindung veröffentlicht
   der Dienst `review.json` und bestätigt die Veröffentlichung in
   `review-published.json`. Die Dienstmeldung folgt gemäß Etappe 6.

Ein gespeicherter Bericht führt direkt zur Prüfung aus Etappe 6.
Bei belegter Veröffentlichung und verlorenem Bericht bleibt die Sperre
bestehen. Ein fehlendes Original, eine fremde Generation, ein Ausschluss
oder ein Widerspruch verhindert die Erfolgsmeldung. Der Dienst erweitert
weder das Messfenster noch fordert er Signaturen oder Marktdaten an.
Es entstehen keine neuen Aufträge, Trainingsläufe oder Betriebsrechte.

Die [Ausfallproben](../../../tests/ops/test_solo_rehearsal_v1.py) decken
wiederholte Abbrüche, die Wiederaufnahme bei der Anmeldung, verlorene
Originale, widersprüchliche Ergebnisse und Altbestände ab. Sie setzen
einen erneuten Dienstaufruf voraus. Die getrennten Dateischreibvorgänge
bilden keine gemeinsame Transaktion. Ein Prozessabbruch ersetzt weder
eine Abmeldung noch einen Systemneustart oder einen Stromausfall.

## Etappe 8 · Automatisch zum nächsten pausierten Entwicklungstermin

Die [Fortsetzung](../../../scripts/ops/solo_paper_v1/followup.py) verbindet
die Auswertung von Etappe 7 mit der bestehenden Registrierung des zweiten
Entwicklungstermins. Die Einpersonenprobe endet hier mit einem geprüften
Zeitplan. Sie startet keine Dienste, setzt keine Aufträge ab und hebt
keine Pause auf. Die Einzelprobe aus Etappe 1 und der reguläre
Kommandozeilenaufruf erhalten dadurch keine neuen Rechte.

### Vorbereitung und Zuständigkeit

Vor dem Versuch bindet ein eigenes Rollenregister den ersten Zeitplan,
die Prüfsumme der signierten nächsten Vorschau und die drei Quellpfade
für Instrumentuniversum, Rangfolge und Slotzuweisung. Ein Aufrufer muss
den aktuellen Registerwert, die Revision, die Programmprüfsummen und
die Uhr unabhängig bereitstellen. Mandatsdienst und Prüfdienst erhalten
je einen getrennten Signaturaufruf. Das bisherige Register für eine
einzelne Beobachtung passt nicht für diesen Übergang.

Der [Zeitdienst](../../../scripts/ops/paper_evidence_v1/service.py) kann
diese Eingaben für die isolierte Probe erhalten. Erst nach der dauerhaften
Erfolgsmeldung prüft die Fortsetzung den Bericht und die Originale erneut.
Das gilt auch bei Wiederaufnahme. Eine unvollständige Serie, eine alte
Meldung ohne Berichtsprüfsumme oder ein ungeklärter Fall genügt nicht.

### Übergabe und Wiederaufnahme

1. Die [Folgeprüfung](../../../scripts/ops/paper_evidence_v1/progression.py)
   rekonstruiert beide gemessenen Paper-Beobachtungen und die bisherige
   Vier-Slot-Serie. Beide Studienpläne, Archive, Schlüssel, Revision und
   Kalender müssen zum vorgesehenen Nachfolger passen. Der nächste
   Termin muss noch in der Zukunft liegen.
2. Die beiden Rollen bestätigen die Bewertung. Solange der alte Wächter
   geladen oder sein Anmeldeagent vorhanden ist, meldet der Zeitdienst
   `FOLLOWUP_PENDING`. Der unabhängig aufrufbare Koordinator
   `coordinate` wartet auf die Abschlussmeldung und den freien
   Dienstplatz. Er prüft höchstens alle 30 Sekunden und endet bei
   Abbruch oder Erreichen der nächsten Öffnungszeit. Er entfernt weder
   einen Dienst noch einen Anmeldeagenten.
3. Die Rollen bestätigen die geprüfte, pausierte Installation und
   anschließend die konkrete Registrierung jeweils separat.
   Die [Registrierung](../../../scripts/ops/paper_evidence_v1/continuation.py)
   verlangt die gültige gemeinsame N5-Veröffentlichung für Slot 2 und 5.
   Unmittelbar vor dem Speichern prüft sie zusätzlich die fortbestehende
   Bindung an Betreiber, Vorgänger und Unterschriften unter den
   Wartungssperren.
4. Eine exklusive Sperre auf der Dienstmeldung koordiniert konkurrierende
   Versuche. Im bisherigen Terminordner bleiben die Absicht und die drei
   vollständig bestätigten Entscheidungen erhalten. Beim nächsten Aufruf
   werden vorhandene Unterschriften erneut geprüft. Bei Abbruch innerhalb
   eines noch ungespeicherten Paars können beide Rollen für denselben
   Gegenstand erneut angefragt werden.
5. Der [Wächter](../../../scripts/ops/paper_evidence_v1/supervisor.py)
   liest den neuen Zeitplan und prüft die Vorgeschichte, die aktuelle
   Auswahl, das Journal und die unbenutzten Sitzungen erneut. Erst dann
   bindet `next-result.json` die Absicht an die Prüfsumme des Zeitplans.
   Ein vorhandener Zeitplan wird nur gelesen. Eine Lücke in der Kette
   oder der Verlust eines bereits bestätigten Zeitplans sperrt die Folge.

Die [Integrationsproben](../../../tests/ops/test_solo_followup_v1.py)
verwenden ein privates Journal, synthetische Marktdaten und lokal
veröffentlichte N5-Testdaten. Systemdienste, Installation, historische
Vorfallprüfung, Zeit und Teile des Hostabschlusses sind simuliert.
Die Bereitstellung des Koordinators als dauerhaft laufender Dienst und
die automatische Ablösung des bisherigen Wächters bleiben offen.
`FOLLOWUP_REGISTERED` bestätigt nur den pausierten Folgetermin. Die
nächste Messung, Training, Testnet und Live sind damit nicht freigegeben.

## Etappe 9 · Automatische Trainingsaufnahme und Modellaktualisierung

Der [Kalender](../../../scripts/ops/paper_evidence_v1/calendar.py) kann
bei der Vier-Slot-Auswertung einen separat gebundenen
[Trainingsauftrag](../../../scripts/ops/solo_paper_v1/training.py) erhalten.
Er speichert zuerst den unveränderten Bericht. Nur mit diesem Zusatzauftrag
ruft er anschließend die Trainingsaufnahme auf. Der Bericht behält
`trained=false` und bleibt bei einem Abbruch des Trainings verfügbar.
Ein reiner Prüflauf und eine Vorschau dürfen kein Training auslösen.

### Vorbereitung und Grenzen

Der aufrufende Offline-Koordinator übergibt die bisherige Folge aus signierten
Vorschauen und geprüften Berichten, die Prüfsumme der aktuellen Vorschau und
gegebenenfalls die nächste signierte Vorschau samt früheren
Übergangsentscheidungen. Die Bindung des Betreibers umfasst diese Angaben.
Die aktuelle Messung kommt aus dem gerade geprüften Bericht. Der Koordinator
stellt den aktuellen Rollenstatus und die getrennten Programme für Mandat und
Prüfung bereit. Diese Programme bleiben unter derselben Verwaltung.

Erlaubt sind ausschließlich isolierte Entwicklungsreihen mit dem
Probenempfänger. Die Sperren für Steuerung, Hostbudget und aktuellen Bericht
verhindern konkurrierende Versuche. Jede Aufnahme prüft den pausierten
Zustand, Kalender, Reihenfolge, Studienpläne, Schlüssel, Revision, Zeitfenster,
Ausschlüsse und die zugehörigen Originale erneut. Die Shadow-Slots 1 und 4
gehören zur Prüfung. Nur die beiden gemessenen Paper-Reihen 2 und 5 mit
`PUBLIC`, `wait` und ohne Einstieg liefern Trainingszeilen. Verspätete oder
fehlende Messungen sperren die Aufnahme. Vergleich und Replikation bleiben
außerhalb der Trainingsmenge.

| Abgeschlossene Entwicklungstermine | Ergebnis des Zusatzauftrags |
|---|---|
| Einer oder zwei | Noch keine Aufnahme. Die bisherige Terminplanung bleibt zuständig. |
| Drei oder vier von fünf | Die Rollen bestätigen die Übergangsentscheidung und das Training separat. Die [Vorschau](../../../scripts/ops/paper_evidence_v1/walkforward.py) schreibt für jeden Slot das bisherige und das aktualisierte Modell vor Öffnung des nächsten Termins. |
| Drei von drei oder fünf von fünf | Das [Archiv](../../../scripts/ops/paper_evidence_v1/archive.py) prüft beide Reihen vor der ersten Unterschrift. Die Rollen bestätigen die abschließende Entwicklung für jeden Slot getrennt. Es entsteht kein weiterer Termin. |

Das Modell berechnet den laufenden Mittelwert der richtungsbezogenen
Brutopreisänderungen. Je Aktualisierung kommt genau die letzte Messung
hinzu. Auch bei unverändertem Mittelwert zählt die neue Beobachtung.
Die Prüfsumme bindet die Vorgängerversion. In der Fünferserie muss die
jeweils verwendete Prognose an die konkrete Vorgeschichte gebunden sein.
Die abschließende Entwicklung muss das zuletzt verwendete Modell aus den
ersten vier Beobachtungen wiederherstellen.

### Abschluss und Wiederaufnahme

Im privaten Ordner mit dem Präfix `training-` und der Prüfsumme der
aktuellen Vorschau stehen Absicht und vollständige Unterschriftenpaare.
`advance` kann nach einem Prozessabbruch mit demselben Auftrag und Bericht
erneut aufgerufen werden. Ein unvollständig bestätigtes Paar kann erneut
angefragt werden. Ein einzelnes fertiges Modellergebnis genügt nicht.
Erst nach erneutem Lesen beider Paare bindet `result.json` beide Prüfsummen
an die Absicht. `FORECAST_READY` enthält die Übergangsbewertung für die
bestehende Folgeterminprüfung. `DEVELOPMENT_READY` bestätigt die beiden
abschließenden Vergleiche. Bei vorhandenem Abschluss wird ein verlorenes
Modell nicht nachtrainiert. Zeitfenster und Widerrufe gelten auch beim
erneuten Aufruf.

Die [Proben](../../../tests/ops/test_solo_training_v1.py) verwenden
synthetische Marktdaten, ein privates Journal, Testschlüssel und simulierte
Systemdienste. Die automatische Bereitstellung der nächsten Aufträge und
der Rollenprogramme im Dauerbetrieb bleibt offen. Der Trainingsauftrag
startet weder Dienst noch Messung. Die Modelle dienen ausschließlich der
Beobachtung. Es gibt keine Übernahme in die Einstiegsentscheidung, keine
Testnet-Freigabe und keinen Live-Betrieb.

## Etappe 10 · Aktualisierte Modelle im Paper-Entscheidungsprozess

Die [Entscheidungssteuerung](../../../scripts/ops/solo_paper_v1/decision.py)
übernimmt einen abgeschlossenen Trainingslauf für genau eine vorgesehene
Vergleichs- oder Replikationssitzung. Sie betreibt drei getrennte lokale
Testkonten für das bisherige Modell, das aktualisierte Modell und Warten.
Die daraus entstehende Entscheidung gilt nur für diese isolierte Studie.

### Übergabe aus Etappe 9

1. `after_review` übernimmt den gebundenen Trainingsauftrag und die
   Referenz des letzten Vier-Slot-Berichts. Die Trainingsaufnahme muss
   beide Reihen abschließen. Ein Zwischenergebnis für eine weitere
   Entwicklungsbeobachtung ist ausgeschlossen.
2. Das externe Rollenprogramm erhält die Prüfsumme des Abschlusses.
   Es stellt den vorab vorgesehenen Folgeauftrag mit eigener
   Betreiberbindung bereit. Betreiber, Revision, Programme und öffentliche
   Schlüssel müssen übereinstimmen. Der neue Auftrag bindet Trainingsprofil,
   letzte Vorschau, Abschluss und reservierte Sitzung. Die Rollenprogramme
   können diesen Schritt ohne Bedienhandlung ausführen.
3. `run` kann auch mit einem bereits erteilten Folgeauftrag beginnen.
   `prepare` prüft die Unterschriften, die beiden Archive und die
   gespeicherten Modelle anhand der Originale. Nur ein Plan darf die Sitzung
   enthalten. Über die Sitzung bestimmt das Programm den Paper-Slot.
   Der Aufrufer wählt keine Modelldatei.
4. Mandat und Prüfung bestätigen die Verfügbarkeit des Paars und binden
   die bestätigte Zeit an den aktuellen Auftrag. Erst dann fragt das
   Programm die Eingabequelle nach dem konkreten Auswahlprofil und
   den geordneten Messpunkten. Die Zeitwerte gehören zur bestätigten
   Testzeit. Sie sind kein unabhängiger Zeitstempel.

### Verwendung und Rücklesen

`consume` liest die Zuordnung erneut ein. Die Mark- und Buchereignisse
müssen nach der bestätigten Verfügbarkeit und nach der Grenze zwischen
Training und Vergleich liegen. Der letzte übergebene Messpunkt muss bereits
vorliegen. Die Rangfolge, die tatsächliche Zuweisung zum Slot, das Instrument,
die Sitzung und die Reihenfolge der Messpunkte werden vor der Bestätigung
durch Produzent und Prüfung und beim [Entscheidungsleser](../../../scripts/ops/paper_evidence_v1/comparison.py)
geprüft.

Der Leser verarbeitet dieselben Eingaben in den drei lokalen Konten. Er
prüft die verwendeten Schätzwerte, die Kosten und das gemeinsame Budget.
Eine geänderte Prognose und eine abweichende simulierte Handlung werden
getrennt erfasst. Eine Sperre kann auch mit einem neuen Modell bestehen
bleiben. Produzent und Prüfung bestätigen das ursprüngliche Ergebnis.
Die spätere Messung kann die gespeicherte Entscheidung und ihre
Eingangsbestätigungen mit einer gesondert bestätigten Folge verbinden.

Im privaten Sitzungsordner mit dem Präfix `decision-` bleiben die drei
Nachweise in dieser Reihenfolge erhalten.

| Datei | Inhalt |
|---|---|
| `availability.json` | Bindung an Auftrag, Trainingsabschluss, Modellpaar und Zeitfenster |
| `inputs.json` | Bestätigung des konkreten Auswahlprofils und der Messfolge |
| `decision.json` | Bestätigtes Original mit Modellversionen, Entscheidungsschritten und Kontovergleich |

Ein Wiederaufruf benötigt dieselben Eingaben aus der Quelle. Er verwendet
vollständige Bestätigungen erneut und kann ein noch unbestätigtes Paar
erneut anfragen. Die isolierte Neuberechnung darf individuelle
Versuchsbelege erzeugen. Der bestehende Leser prüft die Gleichheit der
fachlichen Entscheidung und die Unterschriften binden das unveränderte
Original. Fehlende Vorgänger, Widerruf, Fristablauf oder abweichende
Daten stoppen die Übergabe. Es gibt keinen Rückgriff auf ein beliebiges
anderes Modell.

Die [Integrationsproben](../../../tests/ops/test_solo_decision_v1.py)
verwenden synthetische Eingaben, lokale Testschlüssel und ein privates
Journal. Sie prüfen beide Paper-Slots und die anschließende Messung.
Ein einzelner Vergleich belegt weder einen Vorteil noch die dauerhafte
Übernahme. Die vollständige Vergleichs- und Replikationsreihe, die
Bewertung einer Beibehaltung oder Rückkehr und eine etwaige spätere
Anwendung bleiben eigene Schritte. Kein Dienststart, keine Änderung der
Einstiegsregeln im Betrieb, keine Testnet- oder Live-Freigabe.

## Etappe 11 · Lernwirkung und Modellwahl im isolierten Paper-Test

Die [Auswertung](../../../scripts/ops/solo_paper_v1/effect.py) verarbeitet
mit `after_decisions` jeweils einen genehmigten Studienplan. Sie liest
dessen vollständigen Vergleichs- und Replikationskalender aus dem
Trainingsarchiv. Für jede Sitzung holt sie den zugehörigen Auftrag ein,
bestätigt die Verfügbarkeit und übergibt die Ranglistenauswahl und den
ersten Datenabschnitt an Etappe 10. Erst nach der bestätigten Entscheidung
fragt sie die späteren Beobachtungen ab. Das Rollenprogramm bindet alle
Entscheidungsbelege in Kalenderreihenfolge an den Auswertungsauftrag.
Die Eingabequelle gibt weder eine Modelldatei noch ein Urteil vor.

### Welche Entscheidung zählt

Die Auswertung prüft die ursprünglichen Belege beider Paper-Slots und
berechnet jede Entscheidung mit denselben Eingaben erneut. Die spätere
Kursmessung bleibt eine eigene Beobachtung. Für den Kontovergleich
verfolgt sie je Variante ausschließlich den ersten tatsächlich im
Testkonto gebuchten Einstieg bis zum Ausstieg oder einer Störung.
Maßgeblich sind realisiertes Ergebnis plus gebuchtes Funding abzüglich
Gebühren sowie der maximale Rückgang des Kontowerts. Ein ungeklärter
Funding-Wechsel, eine offene Position oder eine fehlende Messung kann
keinen Vorteil begründen. Warten bleibt ein eigenes Konto ohne Einstieg.

Vergleich und Replikation müssen jeweils die vorab festgelegte
Verlustgrenze einhalten. In beiden Reihen muss die untere Marge nach
Unsicherheitsabzug sowohl gegenüber der Vorgängerversion als auch
gegenüber Warten strikt über der Mindestdifferenz liegen. Dafür
verwendet die Auswertung die [bestehende Phasenprüfung](../../../scripts/ops/offline_paper_study_v1.py).
Nur eine geänderte Bruttoschätzung mit zwei bestandenen Reihen ergibt
einen Vorschlag. Das Rollenprogramm für das Mandat und das Prüfprogramm
müssen den begrenzten Test gesondert bestätigen.

| Befund | Folge im Test |
|---|---|
| Kein tragfähiger Vorschlag | Vorgänger wählen und beide Testsitzungen auslassen |
| Bestätigtes Mandat | Zwei neue paarweise Tests auf zeitlich getrennten Daten vorsehen |
| Unvollständige Messung, Blockade oder Überschreitung der Verlustgrenze | Test vorzeitig beenden und zum Vorgänger zurückkehren |
| Beide Tests abgeschlossen | Nach der [bestehenden Regel](../../../scripts/ops/offline_paper_adoption_v1.py) nur bei bestandenem Paarvergleich die neue Version beibehalten |
| Fehlender oder widersprüchlicher Beleg, Widerruf oder Fristablauf | Verarbeitung sperren, keine Ersatzfreigabe erzeugen |

### Übergabe und Wiederaufnahme

Die bestätigte Wahl bleibt zusammen mit den Messergebnissen erhalten.
Eine weitere reservierte Sitzung lädt ausschließlich die ausgewählte
Version aus dem Archiv und prüft die erste neue Prognose. Das Ergebnis
bindet Modell, Schätzung und Entscheidung an die Wahl. Es hat keine
Betriebsrechte und liefert kein Trainingsziel.

`run` kann die Auswertung mit demselben Auftrag, den ursprünglichen
Sitzungen und derselben Datenquelle innerhalb der Gültigkeitsfrist
wiederaufnehmen. Jeder bestätigte Schritt bindet seinen Vorgänger.
Vorhandene Schritte werden nachgerechnet. Eine Lücke vor einem späteren
Schritt darf nicht ergänzt werden. Die Quelle muss bereits bestätigte
Daten erneut liefern können. Eine noch unbestätigte Anfrage kann sich
wiederholen. Der Aufrufer stellt den Neustart und die Rollenprogramme.

Die [Integrationsproben](../../../tests/ops/test_solo_effect_v1.py)
verwenden synthetische Marktfolgen und lokale Testschlüssel. Zeitlich
getrennte Sitzungen mit gleichem Kursmuster belegen den Ablauf. Eine
statistisch unabhängige Marktstichprobe, ein wirtschaftlicher Vorteil
und der laufende Dienstbetrieb bleiben offen. Die Auswahl gilt für
diese isolierte Probe. Es gibt keinen Wechsel des Betriebsmodells,
keine Planung weiterer Dienste und keine Testnet- oder Live-Freigabe.

## Etappe 12 · Automatische Fortsetzung über mehrere Lernrunden

Die [Rundensteuerung](../../../scripts/ops/solo_paper_v1/rounds.py) schließt
die Auswertung von Etappe 11 unter derselben Sperre ab oder prüft sie
erneut. `run` übergibt die Prüfsumme dieses Abschlusses an das
Rollenprogramm. Ein eigener Serienauftrag bindet die vollständige,
streng aufsteigende Folge der Trainingsstichtage. Die Bestätigung
erfolgt vor dem ersten neuen Eingang. Der Auftrag bleibt innerhalb der
Gültigkeitsdauer des Ausgangsauftrags. Beide Rollenstände müssen aktiv
bleiben. Es gibt keine automatische Verlängerung.

Die Sitzungsschlüssel ergeben sich aus dem Serienplan, der Rundennummer
und der Aufgabe. Die Anzahl der Vergleichs- und Replikationssitzungen,
die Kostengrundlage, Richtung, Instrument, Slot, Messhorizont und
wirtschaftlichen Grenzen kommen aus der ursprünglichen Studie.
Für jede neue Sitzung müssen Quelle und Ranglistenauswahl passen.
Die Quelle liefert den ersten Abschnitt über `entry` und erhält erst
nach der bestätigten Entscheidung über `followup` die Anfrage für spätere
Beobachtungen.

### Ablauf pro Runde

1. Der Prognoseleser verarbeitet die bisher ausgewählte Version in einer
   neuen Entwicklungssitzung. Der Prognosepunkt bildet den Beginn der
   Messung. Die erste zulässige spätere Beobachtung liefert genau einen
   Beitrag. Lücken in der Abfolge, ein Wechsel der Handelsfrist vor
   der Messung oder ein fehlender Zielpunkt verhindern ein Update.
2. Der Stichtag gehört zur Modellkennung. Für den Vergleich bindet die
   Steuerung ausschließlich die ausgewählten früheren Entwicklungszeilen
   an den neuen Stichtag. Sie prüft für jeden Schätzschritt die Anzahl,
   Kenntniszeit, Bruttoschätzung und den Standardfehler auf Gleichheit.
   Diese Referenz hat eine neue Kennung. Der Kandidat muss von ihr
   abstammen und genau eine weitere Beobachtung enthalten. Die
   ursprüngliche Version bleibt für den Rückwechsel erhalten.
3. Der vorhandene Entscheidungsleser vergleicht Referenz, Kandidat und
   Warten auf frischen Daten nach dem Stichtag. Die Auswertung nutzt
   dieselbe Vorschlagsregel und dieselben gesondert bestätigten,
   begrenzten Tests wie Etappe 11. Die spätere Kursmessung und die
   gebuchten Kontowerte bleiben getrennt.
4. Eine neue Prognose bestätigt die ausgewählte Version. Diese Version
   bestimmt den Ausgangspunkt der nächsten Runde. Bei einem negativen
   Urteil bleiben der verworfene Kandidat und seine Begründung erhalten.
   Seine zusätzliche Zeile gelangt ebenso wenig ins nächste Training
   wie Vergleichs-, Replikations- oder Testdaten.
5. Nach der letzten vorgesehenen Runde endet die Folge mit einem
   bestätigten Gesamtbeleg. Kein Schritt verändert die Betriebsmodelle,
   einen Dienst, eine Handelssitzung oder die Testnet-Freigabe.

### Bestätigte Schritte und Wiederaufnahme

Im privaten Unterordner `rounds` des Ausgangsergebnisses bindet jeder
bestätigte Schritt die laufende Nummer, den Vorgänger, den Rollenstand,
die Zeit und die Nutzdaten. Der Aufrufer kann nach einem Prozessabbruch
denselben Auftrag erneut zuführen. Die Eingabequelle muss die
ursprünglichen Daten unter denselben Sitzungsschlüsseln erneut liefern.
Bereits bestätigte Schritte und gespeicherte Modelle werden geprüft.
Ein noch unbestätigter Schritt kann erneut angefordert werden. Eine
Lücke vor einem späteren Beleg, eine abweichende Eingabe, ein Widerruf
oder eine abgelaufene Bestätigung verhindern die Fortsetzung.

Die [Proben](../../../tests/ops/test_solo_rounds_v1.py) verwenden
synthetische Kursfolgen und lokale Testschlüssel. Die Steuerung
verarbeitet eine begrenzte Serie innerhalb eines Prozesses. Das
erneute Starten nach einem Prozessabbruch bleibt Aufgabe des Aufrufers.
Der dauerhafte Betrieb und eine wirtschaftliche Verbesserung unter
realen Marktbedingungen bleiben gesondert nachzuweisen.

## Etappe 13 · Fortsetzung mit archivierten öffentlichen Marktdaten

Die [Archivprobe](../../../scripts/ops/solo_paper_v1/market_rounds.py)
verarbeitet einen zusammenhängenden Ausschnitt einer aufgezeichneten
Paper-Sitzung aus Slot 2 oder 5. Sie braucht weder einen Börsenzugang
noch einen Dienst. Ihre Ergebnisse bleiben in einem eigenen privaten
Forschungsordner außerhalb des Repositorys und des Betriebszustands.

### Eingaben und Zeitfolge

1. Der Aufrufer legt mit `plan` den ersten Ereigniszeitpunkt in
   Millisekunden, die Richtung und mindestens zwei Runden fest. Vor
   `run` hält er den Prüfwert des Plans getrennt fest. Der Plan bindet
   Profil, Sitzung und die geordneten Entscheidungseinträge im gewählten
   Zeitraum. Die Archivprobe ist rückblickend. Ihr Zeitraster belegt
   keine Registrierung vor der ursprünglichen Aufzeichnung.
2. Der [Archivleser](../../../scripts/ops/compare_slot_entry_economics_v1.py)
   rekonstruiert jede Marktkarte aus den Originalbytes. Die Probe prüft
   zusätzlich die damalige Entscheidung, die erneute Kartenbewertung,
   die Zuordnung aller Quellen zum selben Abruf und die Kennzeichnung
   als öffentliche Echtdaten. Die Startprüfung des jeweiligen Slots
   rekonstruiert den Funding-Beleg. Die erste Karte darf den zusätzlich
   gespeicherten Prüfwert nur tragen, wenn das Startresultat und der
   nachgerechnete Wert exakt dazu passen. Der frühere eigenständige
   Slot-5-Pilot behält seine ursprüngliche Kennung.
   Bei Funding über WebSocket muss die
   Zuordnung zur ursprünglichen Auswahl stimmen. Die lokalen Belege
   sind keine unabhängige Bestätigung der Börse.
3. Die Probe nutzt feste Fenster von 90 Sekunden. Markpreis und Buch
   müssen beide nach Fensterbeginn liegen. Die erste solche Bewertung
   muss in den ersten 15 Sekunden vorliegen. Die erste gemeinsame
   Beobachtung ab einer Minute nach der Bewertung zählt, höchstens
   15 Sekunden später. Lücken über 15 Sekunden, ein Wechsel der
   Handelsfrist oder fehlende Zielwerte stoppen die Probe. Diese
   Zahlen und die Begrenzung auf einen Kontrakt gelten allein für
   diesen technischen Versuch. Seine Uhr bleibt bei der Bewertung
   stehen. Es gibt keine Ausführung oder Buchung.
4. Zwei Entwicklungsfenster liefern das Ausgangsmodell. Danach folgen
   pro Runde ein Entwicklungsfenster und ein eigenes Vergleichsfenster.
   Die Prognose wird jeweils vor Verarbeitung der späteren Beobachtungen
   gespeichert. Die [Modellfortschreibung aus Etappe 12](../../../scripts/ops/solo_paper_v1/rounds.py)
   ergänzt genau eine Entwicklungszeile. Der
   [Prognoseleser](../../../src/experiments/flat_entry_study_v1.py)
   bewertet die neu gebundene Referenz und den Kandidaten auf derselben
   Karte einschließlich Kosten und der Alternative Warten. Die spätere
   Messung beschreibt eine hypothetische Gelegenheit. Sie wird im
   Vergleichsfenster nie zur Trainingszeile.
5. Die nächste Runde liest den gespeicherten Forschungskandidaten.
   Bei erneuter Übergabe desselben Plans prüft der Aufrufer durch
   Wiederholung alle vorhandenen Schritte und Modelle. Ein fehlender
   Vorgänger vor weiteren Belegen blockiert die Fortsetzung.
   Die [Tests](../../../tests/ops/test_solo_market_rounds_v1.py)
   verwenden künstliche Daten für die Rechenfolge und prüfen gesondert,
   dass diese als öffentliche Originalquellen abgewiesen werden.

### Aussagegrenze

Im Feld `session` der internen Forschungszeile steht die vollständige
ursprüngliche Zykluskennung einschließlich Sitzung. Alle Fenster
gehören zu **einer** Sitzung. Sie liefern keine zusätzlichen unabhängigen
Sitzungen für den signierten Studienplan. Die Forschungsfolge prüft die
numerische Lernwirkung auch bei gleichbleibender Entscheidung. Sie
verleiht keine Modellfreigabe. Die verbindliche Auswahl mit getrennten
Vergleichen, Replikationen und bestätigtem Test verbleibt bei Etappen
11 und 12. Die Probe ändert weder Betrieb noch Testnet oder Live.
