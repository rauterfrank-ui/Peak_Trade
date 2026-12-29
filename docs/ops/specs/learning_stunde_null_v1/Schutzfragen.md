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
