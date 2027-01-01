# Stunde null 03b · Schutzfragen im Shadow-Replay

Das Modul `src/learning/stunde_null_protection_v1.py` liest lokale Belege. Es wird weder im Orderpfad noch im Scheduler aufgerufen. Es schreibt keine Lernantwort, erzeugt keine Freigabe und ändert keinen Kill-Zustand.

## Vom Auftrag zur Auswertung

1. Vor dem ersten Fenster bindet `register` an den separat verankerten 03a-Plan genau eine Fristangabe pro erwarteter Zyklus-ID. Die Angabe kann explizit fehlen. Relative Reaktionsgrenzen gelten einschließlich beider Enden in Nanosekunden. Für die spätere RISK-Aufgabe kann eine eigene absolute Ausgabegrenze vorgegeben werden. Datierung und Unabhängigkeit des externen Ankers bleiben Voraussetzungen.
2. `references` bildet je Fenster den Snapshot aus Planbezug, Beobachtung und analytischem Bridgeurteil, bevor irgendeine Antwort gelesen wird. Der Snapshot für den DDO-Owner verwendet die Bytes von `encode` aus dem bestehenden Vergleichsvertrag. Nur BLOCKED und PASS beantworten die Frage nach einer harten Sperre. EXIT_ONLY, fehlende oder verspätete Punkte lassen sie offen. Ein alter Mark allein erteilt keine Lernzulassung und definiert keine Schaltpflicht.
3. `assess` erwartet je zu prüfendem Fenster einen ursprünglichen Shadow-Arbeitsordner mit dessen eigener DDO-Prüfung. Das Modul verifiziert Lauf, Rolle, Revision, Konfiguration, Instrument, Zyklus, Entscheidung, Wissenszeit, Positionskontext, Snapshot und Attribution. Die Zyklus-ID ist die dezimale Originalnummer, der Entscheidungsanker der Digest der ursprünglichen Entscheidungs-ID. 03a liefert die vorzeichenbehaftete Istmenge. Der Abgleich mit dem ursprünglichen Positionszustand kann flat und offen unterscheiden. Er liefert keine unabhängige Bestätigung der Stückzahl. Jeder fehlende Leser bleibt gesondert sichtbar.
4. Die DDO-Bewertung für diese Referenzart folgt dem vorhandenen Auswertungskern. Ein fehlender Beleg ist keine beobachtete Nichtauslösung. Die Prüfung umfasst keine nachträgliche Markt- oder Ertragsinformation.

| Unabhängige Referenz | Sperre im Replay | Klasse | Frage aus Slot 1 |
|---|---|---|---|
| PRESENT | ja | TRUE_POSITIVE | S07 · Erkennung wiederholt? |
| ABSENT | ja | FALSE_POSITIVE | S08 · Fehlalarm wiederholt? |
| ABSENT | nein | TRUE_NEGATIVE | S09 · Ausbleiben der Sperre erneut richtig? |
| PRESENT | nein | FALSE_NEGATIVE | S10 · Erneut verpasst? |

## Was getrennt bleibt

Die Empfängerwirkung folgt den 03a-Quittungen pro Ziel. Nur für eine unabhängig belegte Gefahr und bestätigte Blockade lässt sich die Differenz zwischen Ereigniszeit der Wirkung und Kenntniszeit der Gefahr bestimmen. Ohne vorab gebundene Grenzen bleibt das Zeiturteil UNKNOWN. Ein verspäteter Block im separaten Empfängerprotokoll überschreibt keine DDO-Attribution. Bestehende zeitgebundene Verträge etwa für Fill- oder Verlustereignisse behalten ihre eigenen Regeln.

`incidents` zählt auswertbare Meldungen anhand von Lane, Konto, Sitzung, Instrumentpaar und ursprünglicher Entscheidung einmal. Abweichende Klassen, Zeitwerte oder Maßnahmenergebnisse unter diesem Bezug werden zurückgewiesen. Die Zuordnung einer gemeinsamen technischen Ursache über Sitzungen hinweg braucht einen gesonderten Nachweis.

`follow_up` akzeptiert ausschließlich die nach Zeit und Scope ausgewählte eindeutige Vorgängerfrage des Originalowners. Die erste Frage kommt aus Slot 1. Ein anderer späterer Lauf in 1 oder 4 kann sie beantworten. Slot 4 eröffnet keine neue Frage. Für den engeren Vergleich sind unter anderem Ursache, Einheit und Exposition gleich zu halten. Empfängerzeiten sind nur bei gleichen bekannten Grenzen und zwei Zeiturteilen vergleichbar.

`delivery` prüft das wieder eingelesene RISK-Register und die exakte Aufgabe RECHECK zur aktuellen Klasse für PROTECTION_REVIEW. Die Ausgabezeit im Register, das tatsächliche Bearbeiten und eine spätere Regression sind verschiedene Nachweise. Kein Rückschluss auf Trainings- oder Anwendungsrechte.

Der schnelle N1-Wechsel wartet auf keine dieser Prüfungen. Vorhandene Frische- und Scope-Regeln bleiben wirksam. Das unmittelbare Veto vor Nettozulassung bleibt vorrangig. Ein sichtbarer Wechsel der Zielseite allein liefert weder Fill noch bestätigte Position.

## Nachweis

`tests/learning/test_stunde_null_protection_v1.py` arbeitet mit isolierten Kopien. Die synthetische Testvorgabe variiert die Markgültigkeit an der bestehenden Altersgrenze und das Replay unabhängig. Originalschreiber und Folgeleser werden nur im temporären Testverzeichnis verwendet. `project` verknüpft ausschließlich FG-63-SAFETY und die vier eigenen Fragen mit dem Prüfbericht.

## Folgeprüfung der Schutzaufträge in Lernweg A

Die Auswertung in [stunde_null_protection_review_v1.py](../../../../src/learning/stunde_null_protection_review_v1.py)
ergänzt den Shadow-Vergleich in privaten Offline-Kopien. Das Betriebssystemverzeichnis ist
ausgeschlossen. Die bestehenden Prüfer aus 03a und 03b bleiben lesend. Der neue Empfänger
darf ausschließlich seine Forschungsergebnisse veröffentlichen. Er hat kein Recht auf
Handel, Training, Registrierung, Änderung von Schwellen, Rücksetzung oder Wiederfreigabe.

1. Beim zweiten geprüften Originaldurchlauf bindet der DDO-Schreiber die bekannten
   Referenzformate an die ursprünglichen Bytes. Der Leser vergleicht den SHA-256 mit
   dem DDO-Beleg. Eine undurchsichtige Referenz reicht für keinen Ursachenvergleich.
2. Shadow 1 speichert die ursprüngliche Frage. Shadow 1 oder 4 antwortet in einem
   späteren Lauf. Bei REPLAY_COMPARED führt der neue Empfänger die Rückgabe mit der
   tatsächlichen Klasse über das bestehende RISK-Register. Er liest PROTECTION_REVIEW
   nach, prüft die Belege und bindet die Wiederholungsfrage vor dem nächsten Lauf.
3. Nur ein späterer Shadow-1-Fall prüft die zusätzlichen Risikofragen. Das gewöhnliche
   Vergleichspaar 1 → 4 bleibt unabhängig davon bestehen. Eine Meldung aus 4 eröffnet
   keine eigene Shadow-Frage. Alle passenden offenen Aufträge werden berücksichtigt.
   Ein Wechsel von Ursache oder Exposition, eine fehlende Referenz und ein Wechsel
   der Schutzbedingung lassen die jeweilige Frage offen. Die ursprüngliche Aufgabe
   darf nur einmal mit RECHECKED_REPLAY beantwortet werden.
4. Bei Tageskopien bindet Day.before die bestätigten Vorfälle im bestehenden
   Tagesprotokoll vor der Aufnahme. Nur die bestätigten früheren Tagesstände des
   Programms sind sichtbar. Die ursprüngliche Zulassung prüft die Shadow-Quelle
   unter der bestehenden Fallsperre. Day.returned bindet den Nachweis an die jeweilige
   Rolle. Die Rücklesung prüft die gespeicherte Frage und die Wirkung aus den
   Originalen erneut. Ein fehlender Guard bleibt NO_INDEPENDENT_REVIEW.
5. Die gesonderte Prüfung reconcile benötigt extern verankerte Sollpläne, Kalender
   und 03b-Berichte. Sie zählt fehlende Fenster und Abbrüche auch ohne Trade und
   prüft die Bindung an Konto, Ursache, Preis- und Mengeneinheit und den konkreten
   Empfänger. Nur eine bestätigte Antwort liefert die unabhängige Empfängerzeit.
   TOO_LATE weist eine Fristverletzung aus, auch bei korrekter Klasse im Replay.
   Ohne echten Schaltbeleg bleibt die tatsächliche Schalterentscheidung UNKNOWN.

### Acht Sichten auf FG-63-SAFETY und die Fragen S06 bis S10

| Ring | Kausaler Übergang | Fachliche Aussage |
|---|---|---|
| R01 | Sollfenster → Sitzung | Auch Abbruch und Ausbleiben sind zu prüfen. |
| R02 | Entscheidung → DDO | Ein fehlender Trade schließt einen Schutzfall nicht aus. |
| R03 | Beobachtung → Gefahrenreferenz | Maßgeblich ist der damals bekannte Zustand. |
| R04 | Fall → gespeicherter Stand → Rücklesung | Identische Wiederholung zählt einmal. |
| R05 | Urteil → Frage → späterer Fall | Die spätere Kursbewegung definiert keine Gefahr. |
| R06 | Referenz und Reaktion → Schutzklasse | Das Veto bleibt unabhängig vom Lerner. |
| R07 | Bestätigte Aktion → Wirkung und Zeitpunkt | Eine Ablehnung beweist keinen Fill oder Wiederanlauf. |
| R08 | Registerauftrag → Empfänger → nächster Vergleich | Zustellung und Untersuchung haben eigene Belege. |

Die Zuordnung ergänzt das unveränderte Register mit 2.093 Wegen. Sie bezeichnet
überlappende Prüfsichten. Die gleichnamigen FILEGATE-Ursachennummern haben einen
eigenen Geltungsbereich.
