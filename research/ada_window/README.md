# Freigabeumfang des eigenständigen ADA-Lernversuchs

Die Architektur folgt dem kanonischen Master-Runbook, dem ursprünglichen Learning Master in den [archivierten Originalen](../../docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/) und dem Vertrag `docs/ops/specs/OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md`. Verbindliche Zustandsübergänge liegen in den jeweiligen Implementierungen.

Der Lernkreislauf erfasst eine Originalentscheidung mit dem damaligen Kenntnisstand. Spätere Beobachtung, Zuordnung und Bewertung liefern die Grundlage für den LearningState. Der Forschungszweig verwendet belegte Ergebnisse über GVEF und Meta zur Wahl eines weiteren Offline-Versuchs. Auswahl, Übergabe und tatsächlicher Start sind eigene Ereignisse. Live-Freigaben, Test-Ranking, Paper, Shadow und Testnet liefern diesem ADA-Versuch keine Autorität und keine simulierten Fills.

Beim ADA-Vergleich beginnen Double Play und durchgehend Long mit demselben gebuchten Bestand. Der GGE berechnet den Dynamic Scope. Der Replay verarbeitet akzeptierte Markpreise, prüft Regimewechsel und trennt Signal, zulässiges Orderbuch und Buchung. Die Netto-Differenz berücksichtigt Gebühren und Funding und bewertet offene Positionen zu demselben frischen Schlussmark. Eine Datenlücke lässt das wirtschaftliche Urteil offen. Ein gültiger offener Beleg ändert die wirtschaftliche Priorität nicht. Eine ungültige Belegzuordnung lässt die Auswahl mit Beleg offen.

## Herkunft und Nachweis

Im [Quellarchiv](source/) stehen die Quellen der lokalen Aufzeichnung, des Replays und der Folgeübergabe sowie der vorab festgelegte Folgeplan. Der Lauf bindet den Kern an `be44b8d193c45a0e18e8720e96a9276208d17954`. Zwei lokale Pfade sind als Platzhalter dargestellt. Nach Ersetzen von `@OPERATOR_HOME@` und `@PINNED_CHECKOUT@` durch die ursprünglichen absoluten Pfade und Entfernen der Endung `.in` prüft `shasum -a 256 -c original.sha256` die ursprünglichen Bytes. Das Archiv richtet keine Dienste ein. Der Quellenstand enthält weder ein gemessenes Marktergebnis noch einen Startnachweis.

## Änderung und Freigabe

Die letzten Regeln in `.github/CODEOWNERS` binden den Lernumfang, seine versiegelten Abhängigkeiten und die Kontrollpfade an den Repository-Owner. Der verpflichtende Lint Gate prüft die Abdeckung gegen den Lernumfang des bestehenden Siegels. Die bestehenden Quellschutzprüfungen gelten zusätzlich. Ein Owner-Review hebt eine vom Siegel abgewiesene Änderung nicht auf.

Der bisherige Codeowner-Schutz verlangt bei geschützten Änderungen einen anderen PR-Autor. Der vorbereitete Ein-Konto-Freigabeweg bestimmt den Umfang aus der CODEOWNERS-Datei des Zielstands. Bei geschützten Änderungen gibt der Owner den PR-Commit in der GitHub-Umgebung `learning-owner-go` frei. Ein eigener Statusaussteller meldet das Ergebnis für diese Revision. Verbindlich wird dieses Verfahren durch die aktive Hauptbranch-Regel mit der zugehörigen App-ID. Die zwölf bisherigen Pflichtchecks gelten zusätzlich.

Lokale Laufdaten und der Obsidian-Vault bleiben außerhalb der GitHub-Branchregeln.
