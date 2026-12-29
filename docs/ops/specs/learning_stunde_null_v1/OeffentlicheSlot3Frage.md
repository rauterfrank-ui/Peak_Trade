# 07a · Eine öffentliche Frage vor A

Der Offline-Leser in `src/learning/stunde_null_slot3_public_v1.py` ergänzt den vorhandenen Empfänger. Er startet keine Sammlung, schreibt keine Auswahlen oder Fragen und erteilt keine Berechtigung. Der bisherige Betrieb und die unabhängigen Handelszuordnungen bleiben unberührt.

## Auftrag, Quelle und Zeit

- FRAGE-V01. Der Empfänger benötigt eine ausdrückliche Auswahl und einen passenden Journalauftrag. Lauf, Revision, TESTNET-Sitzung und LANE_3 müssen zusammenpassen. Ein Rangplatz allein stellt keine Frage. Die öffentliche Sitzung ist von der technischen Diagnose getrennt.
- FRAGE-V02. `audit` liest den vorhandenen Plan und prüft die Belege mit den ursprünglichen Auswahl-, Markt- und Fragefunktionen. Der persistierte Plan muss vor Buchereignis und Abobestätigung liegen. Der Mark stammt aus dem gebundenen WebSocket. Das Buch liefert beide Seiten, der Index hat seine eigene Quelle. Kenntnis des geprüften Pakets muss strikt vor dem ersten Fragestichtag liegen. Der Aufrufer liefert den unabhängigen Prüfwert des damaligen Eingangsbelegs. Ein neuer Prüfwert über eine geänderte Datei ersetzt ihn nicht.
- FRAGE-V03. Ohne Auftrag gilt NOT_REQUESTED. Fehlende Generation, fehlendes Bild und zu späte Kenntnis bleiben unterscheidbar. Fristablauf ohne Beobachtung liefert NO_OBSERVATION ohne Markturteil. Fehler oder widersprüchliche Belege liefern UNAVAILABLE. Warten und Fehler verhindern den Abschluss von Slot 3 und damit die gemeinsame Quittung. Andere Slots erhalten daraus weder Startsperre noch Freigabe. QUESTION_READY belegt die Frage an A. Eine Antwort, ein Fill oder ein Training sind damit nicht belegt.

## Ein Kontrakt für fünf Auswertungen

Nur TEST und LEARNING mit fünf ausdrücklichen Aufträgen. Der bestehende öffentliche Einzelweg bleibt unabhängig lesbar.

1. `nominate` verlangt die explizite kanonische und native Wahl im zulässigen CAP22-Präfix und im zugehörigen Universum. Es entsteht ein Vorschlag für eine eindeutige Belegung mit dem gewählten Kontrakt auf LANE_3. Ein Rollentausch im Vorschlag verändert keine veröffentlichte Topologie. Keine automatische Ersatzwahl.
2. `study_plan` fordert vor dem Bild die tatsächlich geprüfte N5-Veröffentlichung dieser Wahl, dieselbe Rangaufnahme und unveränderte Konditionen. Bei einer anderen Wahl muss der zuständige Owner erst eine passende, eigenständige Auswahl liefern. Ohne diese bleibt der Vergleich gesperrt. Die Vergleichsdefinition mit Horizont, Referenz, einer Änderung und gemeinsamen Kosten- und Risikoregeln ist separat vorab festzulegen. Hier wird ihr Prüfwert gebunden. Inhaltliche Eignung und Unveränderlichkeit der externen Ablage sind eigene Nachweise.
3. `study_roles` bindet genau eine öffentliche Frage. `read_role` prüft die jeweilige Sitzung und liefert dieselbe Fallreferenz für die Datenprüfung auf 3, die ursprüngliche Entscheidung auf 1, die Gegenprobe auf 4 sowie die simulierte Referenz auf 2 und deren Gegenprobe auf 5. Die vier Auswertungen sind keine unabhängigen Marktstichproben. Sie übernehmen keine fremden Entscheidungen, Positionen, Fills, Konten oder Lernrechte.
4. Die Aufrufer müssen die ursprünglichen Prüfwerte für Wahl, Vergleichsplan, Frage und Rollenpaket unabhängig aufbewahren. Ein selbst neu versiegeltes Paket beweist keine Herkunft. Diese Offline-Schnittstellen veranlassen keine Zustellung an laufende Consumer.

N1 erhält keinen zusätzlichen synchronen Leser. Ein gültiger rollierender Nachweis bleibt während der Aktualisierung nutzbar. Ablauf, aktuelles Veto und ungeklärter Zustand behalten ihre Wirkung. Keine Freigabe von Kapital oder Positionen durch die Fallbindung. Live bleibt gesperrt.

`project` ordnet ausschließlich die drei Erstbezüge von 07a dem geprüften Register zu. Getrennte Folgebeobachtungen und die technische Diagnose gehören zu späteren Schritten.
