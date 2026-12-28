---
docs_token: DOCS_TOKEN_LEARNING_STUNDE_NULL_V1
runtime_authorization_effect: NONE
---

# Stunde null · Bestandsprüfung, Prüfplan und Sollabgleich

Der [Offline-Leser](../../../../src/learning/stunde_null_v1.py) verarbeitet explizit übergebene, separat gebundene Belege. Er wird von keinem Betriebsprozess aufgerufen. [Tests](../../../../tests/learning/test_stunde_null_v1.py) verwenden synthetische Eingaben. Der [Lernschutz](../OPERATING_MODE_LEARNING_BOUNDARIES_V1.md) und die getrennten Owner des [Master Runbooks](../../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md) gelten weiter.

| Weg | Kausalkette | Semantikkette und Grenze |
|---|---|---|
| Register | Originalbytes → SHA256 → Kennung → Originalzeile → erster Prüffall | 2.093 Einträge einschließlich Quellen und Gegenproben. Jede Kennung behält Ursache, Bedeutung, Beleggrenze und Zeilendigest. Eine Zuordnung ist kein Laufzeitbeleg. |
| 00a | Vorgegebenes Inventar → Revisionen, Rollen, Dateien, Pausen, fehlende Aktivierungsmarker → Bestandsquittung | Prüfzeit in UTC-Sekunden. Unterschiede und Umleitungen stoppen die Prüfung. Abgelaufene Mandate und Altpflichten bleiben sichtbar. Keine automatische Aktualisierung von Sollwerten. |
| 11a ohne Auftrag | Bestandsquittung → vorhandenes Frageprotokoll → zwölf offene Felder | Das Fehlen einer unabhängigen Festlegung bleibt explizit. Keine Schätzung aus bereits gemessenen Fällen. |
| 11a mit Auftrag | Bestandsquittung und vorab gebundener REOPEN-Entwurf → Kriterien-Owner → Vorschlag → unabhängige Rücklesung | UTC-Nanosekunden. Vor Entwicklung und erstem Vergleichsfenster. Mindestnettoeffekt in Vertragswährung. Verfahren mit eigener Grundlage. Vorschlag ohne Studienfreigabe. |
| 01a Soll | Externer Kalender → Mandat und Termin → Slot und Rolle → Pflicht-ID | UTC-Sekunden. Fälligkeit vor Empfang erkennbar. Unbekannte Pflicht, Pause und fehlende Quelle bleiben unterscheidbar. Platz 3 bleibt reine Topologie. |
| 01a Quelle | Gebundene Zuordnung → ursprünglicher Run → Frist und Sitzung | Termin-ID stammt aus der vorgelagerten Zuordnung. Kein Join allein über denselben Kalendertag. Manuelle IDs und reguläre Signale bleiben getrennt. |
| 01a Empfang | Run und Slot → erste sichere Beobachtung → spätester Journalstand → Rückvergleich | UTC-Nanosekunden. Die erste Beobachtung ist kein exakter Zeitpunkt des Datenbankeintrags. Die Annahmefrist ist exklusiv. Beobachtung bescheinigt keinen fachlichen Erfolg. |
| 01a Gegenrichtung | Nicht zugeordnete Quelle oder Quittung → gesonderte Restliste | Fremde Einträge erfüllen keine Pflicht. Identische Wiederholung trägt einmal bei. Widerspruch unter gleichem Schlüssel stoppt den Abgleich. |
| Zusammenschau | Originalregister und verifizierte Teilquittungen → Fallbezug je Kennung | Nur 00a, 11a und 01a bekommen einen Verweis auf die jeweilige Projektion. Das übrige Register bleibt vollständig ohne abgeleitete Abnahme. |

## Benutzung und Vertrauensgrenzen

1. Für `inventory` jeweils die erwarteten Pfade unter einer ausdrücklich gewählten lokalen Wurzel und ihre gespeicherten Digests vorgeben. Die elf Beleggruppen decken Quelle, Installation, beide Pausen, zwei abwesende Marker, Rollen, Kalender, Modelle, Exposition, Fragen, Wertfundstellen und Schreibwege ab. Die Prüfung kontrolliert die gebundenen Dateien. Vollständigkeit des Inventars, Berechtigungen und tatsächlicher Prozessstand brauchen eigene Quellen.
2. `precommit` verwendet das [Frageprotokoll](../../../../src/experiments/double_play_preregistration_v1.py) und für die positive Vorfestlegung den [Kriterien-Owner](../../../../src/experiments/double_play_criteria_v1.py). Der Beginn der Entwicklung wird im Ergebnis mitgebunden. `verify_precommit` rekonstruiert den Vorschlag. Der Aufrufer muss den Ergebnisdigest unabhängig und rechtzeitig aufbewahren. Originaldaten und die gültige Entscheidung des Fachverantwortlichen bleiben erforderlich.
3. `reconcile` liest eine vorab festgelegte Terminliste und separat gebundene Beobachtungen. Die Liste muss alle fälligen Termine vor dem ersten möglichen Ausfall enthalten. Die Eintrittsquelle muss zuvor durch den zuständigen [I49-Prüfer](../../../../scripts/ops/verify_scheduled_transition_i49_v1.py) oder den manuellen Auftrag geprüft sein. Rollen, Run-Identität, Frist und Sitzung stammen aus dem [Journalvertrag](../../../../scripts/ops/scheduled_test_slots_v1/journal.py). Fehlende Beobachtungen und verwaiste Einträge sind Prüfergebnisse. Bei unvollständiger externer Terminliste kann der Leser keine ausgelassenen Termine erraten.
4. `audit` verbindet die drei Aussagen. Für den historischen Bericht ist nur die ausdrücklich rückblickende Sicht mit unbekannter, pausierter oder noch nicht aktiver Pflicht zulässig. Der Zeitbereich ist dort ein Untersuchungsfenster. Es entsteht keine nachträgliche Preregistrierung.

Die Ein- und Ausgaben benutzen die bestehenden Inhaltsdigests. Ein vom selben Aufrufer frei gewählter Digest belegt keine unabhängige Herkunft. Die lokale S4-Tabelle bleibt außerhalb des Repositorys. Ihr vollständiger Digest ist im versiegelten Leser gebunden. Der Leser verändert weder Dateien noch Betriebszustand. Neue Regeln für N1, Kill, Ausführung, Lernen oder Freigabe entstehen hier nicht.
