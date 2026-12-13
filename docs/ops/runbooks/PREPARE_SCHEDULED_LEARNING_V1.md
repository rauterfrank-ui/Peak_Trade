# Lernzulassung für Shadow 1 und 4 sowie Paper 2 und 5 vorbereiten

Die [Vorprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py) liest die Herkunft einer neuen Vierergruppe. Sie liefert pro Slot einen Befund und gegebenenfalls eine Referenz für eine spätere Messung. Alle Einträge behalten `admitted=false`. Sie schreibt weder ins Auftragsjournal noch in einen Lernspeicher und startet keine Sitzung. Die lokale Ausgabe enthält Betriebsdaten und bleibt beim Betreiber.

## Ausgangslage und Zuständigkeit

Das [Master Runbook](../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md) verweist auf die verbindlichen Owner. Das [Learning Master Runbook](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) beschreibt das fachliche Ziel. Für die heute erlaubten Übergaben gelten die [Betriebsgrenzen](../specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md).

Der frühere Archivpfad aus `65614b2fb` wurde mit `468600b6b` vom Testbetrieb getrennt. Mit `e7fd8fcc9` kam der [Empfänger](SCHEDULED_TEST_SLOTS_V1.md) hinzu. Ein erfolgreicher GitHub-Zeitplanlauf liefert den Auslöser. Die unabhängige Forschung dieses Laufs kann die erst anschließend lokal entstehenden Belege noch gar nicht kennen. Weder historische Paper-Archive noch manuelle Proben, Testnet 3 oder Echtgeld gehören zur Vierergruppe.

## Vorprüfung auf dem Empfängerhost

Die Variablen bezeichnen das absolute lokale Installationsverzeichnis oberhalb von receiver und inputs, die freigegebene Originalrevision sowie die beiden Identitäten der damaligen lokalen Startfreigabe. Die Identitäten dienen dem Abgleich. Sie erteilen keine neue Freigabe.

```bash
./scripts/pt -m scripts.ops.prepare_scheduled_learning_v1 \
  --deployment-root "$DEPLOYMENT_ROOT" --approved-sha "$SHA" \
  --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL"
```

Ohne Run-ID liest der Befehl nur das lokale Journal mit einer SQLite-Lesetransaktion. Die Liste enthält zunächst ungeprüfte IDs. Bei leerem Bestand gilt `NO_NEW_RUN`, sonst `SELECT_EXPLICIT_RUN`. Für den Einzelabruf ist zusätzlich der lesende GitHub-Zugriff des Empfängers erforderlich.

```bash
./scripts/pt -m scripts.ops.prepare_scheduled_learning_v1 \
  --deployment-root "$DEPLOYMENT_ROOT" --approved-sha "$SHA" \
  --operator "$OPERATOR" --freigabe-identitaet "$APPROVAL" --run-id "$RUN_ID"
```

Ein Fehler der gemeinsamen Identität bricht die Prüfung ab. Bei `SOURCE_REVIEW_BLOCKED` nennt der Bericht den betroffenen Slot und der Befehl endet mit Code 2. Code 0 bedeutet, dass der Bericht erzeugt wurde. Auch wartende und nicht verwertbare Fälle können darin stehen. Eine geänderte Lernregel erfordert eine neue Prüfung der Schnittstelle.

## Vom Auftrag zum Beleg

1. **Auslöser und Historie.** Gegen die ursprüngliche Run-ID werden Repository, Workflow, Zeitplan, main, Erfolg, SHA und Erzeugungszeit geprüft. Der [Journalvertrag](../../../scripts/ops/scheduled_test_slots_v1/journal.py) bindet Standort, Aktivierung, alle vier Sitzungen und 7.200 Sekunden je Auftrag. Ein erneuter Versuch behält die ursprüngliche Frist. Nur RETURNED oder RECONCILED mit passender Ereignisfolge gehen weiter. Andernfalls gilt `NO_CONFIRMED_RETURN`.
2. **Auswahl und Start.** Der [Starter](../../../scripts/ops/scheduled_test_slots_v1/host.py) kontrolliert 25 USDC je Slot. Die Vorprüfung bindet lokale Zustimmung, Marktaufnahme, Generation, Cap21, Ranking und N5-Publikation an den tatsächlichen Auftrag. Die [Quellenprüfung](../../../src/ops/ranked_slot_run_source_v1.py) liest die damalige Auswahl mit kanonischer und nativer Instrument-ID. Die Rotationsfrist von 1.800 Sekunden, das hier eingerichtete Startfenster von 3.600 Sekunden und die Sitzungsdauer haben verschiedene Aufgaben. Keine davon definiert den Lernerfolg oder löst durch diese Prüfung einen Positionsausstieg aus.
3. **Handelsentscheidung gemäß § 4.1.** Markt und Dynamic Scope → Bull/Bear → State Switch → Survival → Suitability → Double Play → Einstieg, Halten, Umkehr oder Ausstieg → Risiko und Menge → Ausführungsabsicht → gegebenenfalls Buchung. Mark, Index, Last und Buch behalten ihre Bedeutung. Die N1-Referenz und der dynamische Abstand bleiben beim bestehenden Owner. Ein Wechsel allein belegt keinen Fill. Die Vorprüfung liest die erhaltene Evidenz und berechnet die Strategie nicht neu.
4. **Identität und Zeit.** Der Schlüssel `review_key` bindet ursprünglichen Lauf, Sitzung, Modus, Entscheidung oder Episode, Messgröße und Horizont. Eine Wiederholung behält ihn. Inhaltsprüfsummen werden separat ausgegeben. Ein späterer Writer muss abweichende Inhalte unter demselben Schlüssel sperren. Originalereignis, Empfang, Verfügbarkeit der Eingabe, Entscheidung, Messende, tatsächliche Kenntnis und Prüfzeit sind getrennt. `known_at` bleibt hier offen. Ein Wiederanlauf darf keine rückdatierte Kenntnis erzeugen.

| Slot | Tatsächlich geprüfte Bindung | Möglicher Lernbezug |
| --- | --- | --- |
| 1 Shadow | Erstprofil, eigenes Instrument und eigene Sitzung. Eine erneuerte Auswahl desselben Instruments wird getrennt ausgewiesen. | Erste typisierte Originalentscheidung und späteres Mark-Fenster |
| 2 Paper | Eigenes Eingangsprofil, Konto- und Sitzungsbezug, Laufzeitprofil, Abschluss ohne externe Orders oder Permits | Simulierte Nettoökonomie je belegter geschlossener Episode |
| 4 Shadow | Eigenes vorbereitetes Profil, Übergang und unveränderte Auswahl mit Gültigkeit über das geplante Fenster | Eigenständige Entscheidung und eigener Messzeitpunkt |
| 5 Paper | Eigene Slot-5-Kennung, eigenes Profil und unabhängige Episode, dieselben Accounting-Regeln wie bei Slot 2 | Getrennte wirtschaftliche Beobachtung in der tatsächlichen Quotewährung |

Die vier Beobachtungen teilen den Auslöser. Daraus folgen weder ein gemeinsames Instrument noch vier unabhängige statistische Stichproben. Ein Paper-Fill kann keine Shadow-Entscheidung bestätigen.

## Wann ein Ergebnis messbar ist

**Shadow.** Der [Bundle-Verifier](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/bundle_verifier_v1.py) prüft die Sitzung. Die Vorprüfung verlangt die erste typisierte Entscheidung mit Manifest-, Eingabe- und Entscheidungsbindung. Der [O4-Fensterbeginn](../../../scripts/ops/run_integrated_paper_shadow_observation_wallclock_session_v1.py) erhält die Reihenfolge bis zur Nanosekunde. Für zwei vollständige PT1H-Bars ergibt 10:00:00 UTC ein Ende um 12:00 UTC, eine Nanosekunde später erst um 13:00 UTC. Das kann nach Sitzungsende liegen.

Vor dem Ende gilt `O4_PENDING`, danach `O4_DUE_UNVERIFIED`. Erst ein später geprüfter, lückenloser Mark-Datensatz mit passender Instrumentabbildung, Preiseinheit, Finalisierung und Kenntniszeit könnte ln(C2/C1) aus den zwei Schlusskursen liefern. Das ist eine dimensionslose Marktbewegung. Der Bericht misst weder einen Fill noch einen Kontogewinn. Feinere Zeitangaben bleiben für die Analyse erhalten, die Stundenmessung bleibt unverändert.

**Paper.** `NO_FILL`, `PAPER_BLOCKED` und `OPEN_POSITION_ONLY` bleiben ohne Ergebnis. Auch eine blockierte Sitzung mit früheren Abschlüssen wird hier zurückgestellt. Bei einer gebuchten Nettoumkehr prüft der [Episodenleser](../../../src/ops/bounded_peaktrade_system_composition_v1/xperp_paper_episode_outcome_v1.py) Originalbuchung, Entscheidungsbezug, Fill und Nachfolger. Nur der geschlossene Vorgänger erhält eine Referenz unter `CLOSED_EPISODES_FOR_REVIEW`. Eine Umkehr von +5 auf −4 schließt fünf Kontrakte und eröffnet vier. Die Kosten folgen der gebuchten Aufteilung. Realisiertes Ergebnis plus Funding minus Gebühren ergibt das simulierte Nettoergebnis in Quote. Slippage steckt bereits in den Fillpreisen. Die 25 USDC bestimmen keine pauschale Ergebniswährung.

Die Paper-Cursor belegen die ursprüngliche Beurteilung und den Zustand nach der Entscheidung. Fehlende Informationen über den Zustand davor bleiben unbekannt. Für beide Modi sind Regeltreue, Schutzwirkung, Ausführungsqualität und wirtschaftliches Ergebnis getrennt zu beurteilen. Ein späterer Gewinn beweist keine damalige Entscheidungsqualität. Fehlende Messungen erhalten keinen Nullwert.

## Weiterer Lernweg und allgemeine Sperren

Der [separate Nachlauf](ADMIT_SCHEDULED_LEARNING_V1.md) verarbeitet nur neu geprüfte Einzelbelege bis zum Offline-Eingang. Diese Vorprüfung selbst bleibt ohne Schreibrecht.

Der [Herkunftsfilter](../../../src/learning/deterministic_decision_outcome_v0/self_learning_provenance_eligibility_v1.py) sperrt Testmodus, Ausführungsumgebung, Entscheidungsquelle und Ergebnisart. Die Übergaben für [Paper](../../../scripts/ops/paper_episode_learning_handoff_v1.py) und [Shadow](../../../scripts/ops/shadow_ddo_learning_handoff_v1.py) sowie der [Shadow-Begleiter](../../../scripts/ops/run_i17_shadow_learning_companion_v1.py) behalten diese Regeln. Ein umbenannter Modus würde die Herkunft verfälschen.

| Übergabe laut Learning Master Runbook | Für die Vierergruppe noch zu belegen |
| --- | --- |
| Originalentscheidung → Messung → Bewertung → Attribution | Eng begrenzte, versionierte Zulassung je Quelle. Persistente Fälligkeit, Nachholung, unveränderlicher Originalbezug, erstmalige Kenntnis und erneutes Lesen. Nachlauf unabhängig vom Sender. |
| [Aufnahme](../../../src/learning/deterministic_decision_outcome_v0/learning_outcome_evidence_ingest_v1.py) → LearningState → [Export](../../../src/learning/deterministic_decision_outcome_v0/learning_evidence_export_v1.py) → [Optimierungsuniversum](../../../src/experiments/canonical_optimization_universe_learning_input_v1.py) | Dieselbe Zulassung, Provenienz, Einheit, Messfrage und zeitliche Verfügbarkeit an jedem Verbraucher prüfen. Keine Vermischung mit alten Daten oder dem unabhängigen ETH-Versuch. |
| SL01–03 und SL10, §§ 6–8 und 15 | Hypothese und Identität vorab festlegen. Code, Core, Parameter, Daten, Merkmale, Modelle, Kosten, Risiko, Portfolio, Splits, Umgebung und Seed binden. Bereits belegte Fehler berücksichtigen. [Offline-Forschung](../../../src/experiments/offline_ddo_research_cycle_v1.py) mit unveränderlicher Ergebnisspeicherung und Wiederholungsprüfung. |
| SL04–06, §§ 9–11 und 21 | Training, Validierung und zurückgehaltene Daten zeitlich trennen. Robustheit, Stress und Vergleichbarkeit vor dem Vergleich von Champion und Challenger prüfen. GVEF bindet Mechanik, Reihenfolge und Originalwerte. PASS erlaubt im betreffenden Profil höchstens SEARCH_ONCE. BLOCKED sperrt, INCOMPLETE wartet. Wirtschaftliches Urteil und Autorisierung bleiben getrennt. |
| SL07–09, §§ 12–14 | Erst nach Festlegung des Kandidaten erneut beobachten. [Reality Gap](../../../src/experiments/campaign_reality_gap_return_v1.py) verlangt dieselbe Prognosefrage, Metrik, Einheit, Kostenbasis und denselben Horizont. Eine ältere Beobachtung kann eine Hypothese begründen. Regime, Einzelattribution und Portfolioeffekte getrennt auswerten. |
| SL11 → SL10, §§ 16–17 und 22 | Fehler- und Kostenwissen an [Meta-Learning](../../../src/experiments/canonical_meta_learning_v1.py) übergeben. Neue Hypothese, tatsächlich verbrauchte Vorschlags-ID und nächste Messung im [Rücklesen der Forschungskette](../../../src/experiments/learning_research_chain_readback_v1.py) nachweisen. Beim [wiederkehrenden Lauf](../../../scripts/ops/run_recurrent_offline_research_v1.py) mit einer sonst identischen Gegenprobe ohne den Lernbeleg vergleichen. SL12 bleibt optional. |

Die drei Rückkopplungen gemäß § 18 bleiben getrennt. Minuten bis Tage betreffen Ausführungsqualität, Gebühren, Slippage, Latenz und Abgleich, soweit messbar. Tage bis Wochen betreffen Signalgüte, Regime, Wechselstabilität, Double Play und Robustheit. Wochen bis Monate betreffen Portfolio, systematische Fehler und neue Forschungshypothesen. Die zweistündige Sitzung liefert einzelne Beobachtungen für diese Auswertungen.

## Abnahmegrenze

Die [Tests der Vorprüfung](../../../tests/ops/test_prepare_scheduled_learning_v1.py) verwenden ein isoliertes Journal und eine N5-Publikation. Sie ersetzen die Starter, Teile der Archivleser und den Shadow-Verifier durch kontrollierte Testdaten. Die Fachtests der Originalkomponenten ergänzen diesen Nachweis. Es fehlt bis zur Beobachtung neuer Sitzungen ein durchgängiger Lauf vom GitHub-Auslöser bis zu echten Belegen dieser Revision.

Für § 22 ist mindestens ein frischer, durchgängig belegter Fall je Modus einschließlich späterer Kandidatenmessung und Folgehypothese nötig. Für § 25 bleiben zusätzlich die vollständige Core-Attribution, Regime- und Portfolioanalyse sowie weitere Systemnachweise offen. Numerisches Modelllernen braucht geänderte gespeicherte Parameter und deren nachgewiesenen Verbrauch. Forschungsvorschlag, Freigabe und tatsächliche Anwendung sind eigene Schritte. Aus dem Bericht entstehen keinerlei Änderungen an N1, Double Play, Dynamic Scope, Kill Switch, Risiko, Kapital oder Handel.
