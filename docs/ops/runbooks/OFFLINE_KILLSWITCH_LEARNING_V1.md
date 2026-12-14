# Eigenständige Kill-Switch-Lernzulassung im Offline-Replay

## Zweck und Vertrauensgrenze

`admit_offline_killswitch_v1` in [offline_killswitch_learning_v1.py](../../../src/experiments/offline_killswitch_learning_v1.py) verarbeitet einen geprüften DEV-Fall. Es gibt keinen Aufruf aus dem Scheduler oder einem Handelsprozess. Bestehende Slot-Journale und historische Entscheidungen ohne Herkunftsnachweis bleiben unverändert.

Der Aufrufer benötigt einen unabhängigen, vorab festgehaltenen Befund zur Schutzbedingung, die ursprünglichen Belegbytes und den zugehörigen Replay-Eingang. Er muss die Herkunft der beiden Prüfwerte außerhalb des Lernprozesses sichern. Prüfwerte, die erst aus den vorgelegten Daten errechnet werden, belegen keine Unabhängigkeit. Die Tests erzeugen solche Werte ausschließlich für kontrollierte Beispiele. Eine produktive Quelle für diese Befunde ist hier nicht angebunden.

## Reihenfolge und Bedeutung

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

## Einordnung im Learning Master Runbook

Das [wiederhergestellte Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) trennt Befugnisse (§ 4), Identität und unveränderliche Belege (§§ 6–8), Reality Gap (§ 12), Lernfenster (§ 18) und Optimierungsgrenzen (§ 21). Dieser Pfad liefert eine einzelne Sicherheitsbewertung. Das unmittelbare Messfenster ist keine Änderung des Fast-, Medium- oder Slow-Loop-Zeitplans. Es gibt keine Ertragskennzahl, handelsbezogene Double-Play-Zulassung, GVEF-Rückkopplung, Schwellenänderung, automatische Wiederfreigabe oder produktive Promotion. Die Belege zeigen weder numerisches Modelltraining noch autonomen Betrieb.

Die [Regressionstests](../../../tests/learning/test_offline_killswitch_learning_v1.py) prüfen auch Gegenfälle, Wiederholung, Konfigurationswechsel und die Fortsetzung nach einer simulierten Unterbrechung.
