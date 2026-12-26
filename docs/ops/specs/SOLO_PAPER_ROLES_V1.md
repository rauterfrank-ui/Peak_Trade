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
