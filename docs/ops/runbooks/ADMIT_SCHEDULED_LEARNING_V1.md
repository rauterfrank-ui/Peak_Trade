# Lernzulassung für geplante Paper- und Shadow-Sitzungen

Der [separate Lernprozess](../../../scripts/ops/admit_scheduled_learning_v1.py) verarbeitet ausschließlich belegte Rückmeldungen der vier [Einzelstarter](SCHEDULED_TEST_SLOTS_V1.md). Seine Ausgabe ist ein überprüfter Offline-Forschungseingang. Die [Vorprüfung](PREPARE_SCHEDULED_LEARNING_V1.md) selbst bleibt lesend und meldet die allgemeine Testsperre. Der Empfänger verwendet keinen Lernwriter.

## Ausführung und Herkunft

Nach der Freigabe und Installation auf dem Empfängerhost wird der Lernprozess aus einem sauberen Checkout der freigegebenen Revision gestartet. Der Dienst benötigt die lokale, lesende GitHub-Verbindung und für fällige Shadow-Fenster öffentliche Marktdaten. Ein separater Betreiber startet ihn unabhängig vom Handelsprozess. Ohne den Schalter für Dauerbetrieb erfolgt genau eine Abfrage.

```bash
./scripts/pt -m scripts.ops.admit_scheduled_learning_v1 --approved-sha "$SHA" --serve
```

Der Prozess prüft pro Durchlauf main, den eigenen Commit, die lokale Pausenmarkierung und eine höchstens 180 Sekunden alte erfolgreiche Empfängermeldung. Nach jedem Durchlauf wartet er 60 Sekunden. Er kann keinen Slot starten. Der feste Empfängerpfad und der getrennte Lernspeicher liegen im Benutzerverzeichnis unter `.local&#47;state&#47;peak_trade`. Beide unterstützen eine Datei namens PAUSE für den nächsten Durchlauf. Es gibt keinen Parameter für freie Archive oder Instrumente.

Die ursprüngliche Run-ID stammt aus dem lokalen Journal. GitHub muss den Zeitplanlauf des gebundenen Workflows auf derselben Revision bestätigen. Die [Vorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py) verifiziert die vier Identitäten, Aktivierungszeit und Startfrist, lokale Zustimmung, Marktaufnahme, N5, Profile und Ereignisfolgen. Ein erfolgreicher GitHub-Lauf löst die Sessions aus. Erst eine bestätigte Rückkehr oder ein belegter Abgleich macht ihre Ergebnisse prüfbar. Abweichende Revisionen, frühere manuelle Archive, Slot 3 und Live bleiben gesperrt.

## Entscheidung, Messung und Einheit

| Quelle | Prüfung | Zulässige Bedeutung |
| --- | --- | --- |
| Shadow 1 und 4 | Erste typisierte Entscheidung mit ursprünglichem Instrument, Sitzung, Lane und Manifest. Slot 1 darf die Auswahl desselben Instruments erneuern. Slot 4 behält seine gebundene Auswahl. Die O4-Abbildung verwendet die ursprüngliche öffentliche Instrumentenliste und prüft den Mapping-Digest. | Dimensionslose logarithmische Veränderung der zwei finalen Mark-Schlusskurse. Keine Aussage über Fill oder Kontogewinn. |
| Paper 2 und 5 | Jeweils eigener Archivleser mit Lane, Konto, Cursor und bestätigter Buchung. Eine Nettoumkehr schließt den Vorgänger und kann einen weiteren Zyklus eröffnen. | Simulierter Netto-PnL der abgeschlossenen Episode in Quote. Funding und Gebühren folgen den Buchungen. Slippage ist im Fillpreis enthalten. |

Die ursprüngliche Entscheidung behält ihre Ereigniszeit. Ihre Eingaben sind durch die jeweils vorhandenen Belege begrenzt. Eine spätere Marktbewegung ersetzt keine damalige Risikoprüfung. Das Paper-Archiv enthält die damalige Beurteilung und den Cursor nach der Entscheidung. Fehlende Informationen über den Zustand davor bleiben unbekannt. Die Einzelstarter verwenden unverändert Dynamic Scope, N1 und Double Play.

Der Startzeitraum von 3.600 Sekunden und die Sitzung von 7.200 Sekunden sind getrennt von Rotation und Messfenster. Der O4-Beginn berücksichtigt auch Nanosekunden. Eine Entscheidung um exakt 10 Uhr UTC erlaubt ein Ende um 12 Uhr. Eine Nanosekunde später wird das Ende um 13 Uhr erreicht. Der Nachlauf speichert die Fälligkeit. Er verlangt 120 lückenlose finale Mark-Minuten, instrumentengleiche Belege und den bestehenden maximalen Zeitabstand von 600 Sekunden. Er kann bereits gesicherte Originale nach dem Neustart erneut prüfen. Fehlt bei Fristablauf eine gültige Aufnahme, bleibt der Fall blockiert. Ein fehlender Fill, eine offene Position oder eine gesperrte Sitzung liefern keinen Messwert.

## Begrenzung auf einen Lernfall

1. Pro Sitzung und Messschlüssel gilt eine eigene Schreibsperre. Der Schlüssel bleibt über Wiederholungen stabil. Die Inhaltsbindung enthält zusätzlich die Herkunft, Originalentscheidung und Prüfsumme der Episode oder Messung. Die erstmalige Kenntnis des Lernprozesses wird nach der Quellenprüfung festgehalten. Ein Wiedereinlesen ersetzt diese Zeit nicht.
2. Nur während des geprüften Aufrufs akzeptiert der [Herkunftsfilter](../../../src/learning/deterministic_decision_outcome_v0/self_learning_provenance_eligibility_v1.py) genau die abgeleitete Provenienz, Entscheidung, Code- und Konfigurationsbindung. Die [Paper-Übergabe](../../../scripts/ops/paper_episode_learning_handoff_v1.py) und [Shadow-Übergabe](../../../scripts/ops/shadow_ddo_learning_handoff_v1.py) prüfen zusätzlich die Originalpfade und die Fallidentität. Freie Aufrufe bleiben gesperrt. Der Prozess setzt den lokalen Kontext auch im Fehlerfall zurück. Die Vertrauensgrenze umfasst den geprüften Python-Code und die lokalen Originalspeicher.
3. DDO persistiert Entscheidung, Outcome, Attribution und Gegenprüfung, bildet den LearningState und liest die Einträge erneut. Der Export behält die Ergebnisklasse. Der [Optimierungseingang](../../../src/experiments/canonical_optimization_universe_learning_input_v1.py) prüft den Export und dessen Inhaltsbindung. Erst danach wird der Abschluss im separaten Lernspeicher veröffentlicht und erneut gelesen. Ein Teilbestand ohne gültigen Abschluss gilt als offen. Abweichende Inhalte werden nicht überschrieben.
4. Eine isolierte Störung sperrt den einzelnen Fall. Eine beschädigte gemeinsame Laufidentität sperrt die Serie. Bei einem Neustart durchläuft der Fall erneut die Originalprüfungen. Ein aus seinem Kontext kopierter Export erteilt keine freistehende Zulassung.

## Rückweg gemäß Learning Master Runbook

Die Abschnitte 3 und 4 des [Learning Master Runbooks](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) trennen Evidenz, Bewertung und Autorität. § 18 trennt kurzfristige Ausführungs- und Kostenbelege, mittelfristige Signal- und Regimebewertungen und langfristige Portfolio- und Forschungshypothesen. Die Aufnahme erzeugt je Fall einen Zustand. Sie aggregiert keine inkompatiblen Einheiten und ändert keinen Modellparameter.

Die Zulassung endet am validierten Offline-Eingang. Ein Folgeversuch muss die Verfügbarkeit des Abschlusses einschließlich Kenntniszeit beachten. Die [automatische Folgesuche](SCHEDULED_LEARNING_RESEARCH_V1.md) läuft in einem separaten Prozess mit erneuter Prüfung der Originalübergabe. Die Lernaufnahme selbst führt keine Suche aus. Die Identität vor Versuchsbeginn, Experiment- und Fehlergedächtnis, Robustheit, Vergleich und Champion-Auswahl bleiben nach §§ 6–11 Pflicht. Der GVEF-Befund zur Mechanik ist von der wirtschaftlichen Qualität getrennt. Abweichungen zwischen Erwartung und Realität erfordern gemäß §§ 12–16 eine spätere vergleichbare Beobachtung des festgelegten Kandidaten, Regime- und Portfoliobezug und den Verbrauch des Folgehinweises durch die nächste Suche. Die bestehende unabhängige GitHub-Forschung bleibt unverändert. Die Kriterien aus §§ 22 und 25 sind durch die Zulassung allein noch offen.

Die [Tests](../../../tests/ops/test_admit_scheduled_learning_v1.py) verwenden kontrollierte Quellantworten und echte DDO-Schreiber, Export- und Eingangsprüfungen. Ein neuer geplanter Betrieb mit realen Rückmeldungen und ein dadurch veränderter Folgeversuch erfordern gesonderte Laufzeitbelege.
