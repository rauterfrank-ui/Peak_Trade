---
docs_token: DOCS_TOKEN_OPERATING_MODE_LEARNING_BOUNDARIES_V1
status: protected_source_baseline
runtime_authorization_effect: NONE
---

# Betriebsmodi und Lernkreislauf

Der fachliche Ausgangspunkt bleibt das [Master Runbook](../../runbooks/canonical/PEAK_TRADE_MASTER_RUNBOOK.md). Diese Zuordnung bündelt dessen vorhandene Owner und Startwege. Die [Quellversiegelung](OPERATING_MODE_LEARNING_SEAL_V1.json) bindet den Stand von Commit `5cffd51e3da216bf8f67fcc702c86c3e70cffad1` sowie statisch aufgelöste lokale Python-Abhängigkeiten, referenzierte vorhandene Konfigurationsdateien und Paketinitialisierungen. Der Schutz gilt für Änderungen über den regulären GitHub-Mergepfad. Runtimekonfiguration, externe Stores und konkrete Ausführungsfreigaben besitzen eigene Originalverträge.

## Betriebsmodus Live

Live umfasst die vollständige Handelsverarbeitung einschließlich Datenzulassung, Instrumentbindung, Master V2, Double Play, N1-Fortsetzung, Risiko und Kapital, Orderfreigabe, Venueausführung, Reconciliation und Wiederaufnahme. Die [bestehende N1-Versiegelung](N1_DOUBLE_PLAY_RUNTIME_SEAL_V1.md) bleibt maßgeblich für ihre gebundenen Originalquellen. Die zusätzliche Bereichsversiegelung schützt deren statisch erkennbare Abhängigkeiten gegen Änderungen aus anderen Arbeiten.

Der [N1-Host](../../../src/ops/n1_mac_host_service_v2.py), sein [Supervisor](../../../src/ops/n1_standing_pre_external_runtime_supervisor_v1/supervisor_v1.py) und der [fortgesetzte Positionspfad](../../../src/ops/n1_occupied_net_reversal_host_v2.py) konsumieren die jeweils gebundenen Freigaben und Originalbeobachtungen. Die konkrete Betriebsfreigabe und bestätigte Ausführung werden am jeweiligen Run nachgewiesen. Eine vollständige Betriebsabnahme benötigt diese Laufzeitbelege zusätzlich zur Quellversiegelung.

## Betriebsmodus Test

Test bündelt die drei vorhandenen Ausführungsarten Paper, Shadow und Testnet. Ihre vorhandenen technischen Umgebungswerte und Startverträge bleiben an den jeweiligen Consumern gebunden.

- Paper führt ursprüngliche Handelsentscheidungen in einem isolierten simulierten Accounting aus. Der [Paper-Startweg](../../../scripts/ops/run_zkp_lane1_paper_v1.py) prüft ein eigenes Laufverzeichnis und die Originalinstrument- und Budgetbindung. Simulierte Fills, Gebühren, Funding und Positionsschluss tragen ihre eigene Herkunft.
- Shadow beobachtet Entscheidungen und Marktfolgen über den [ursprünglichen I17-Startweg](../../../scripts/ops/run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1.py). Preregistrierung, öffentliche GET-Grenze, eigene Evidenz und die No-Order-Verträge bestimmen die Sitzung. Das Shadow-Archiv hält Beobachtungsart und Messhorizont fest.
- Testnet verwendet den [eigenen Demo-Host](../../../scripts/ops/run_btc_demo_bounded_host_v1.py) mit ursprünglicher Demo-Konto-, Session-, Budget- und Orderbindung. Der [Transportowner](../../../src/ops/full_core_live_path_composition_root_v1/productive_read_only_get_transport_v1.py) prüft die Übereinstimmung zwischen Credential- und Ausführungsumgebung. Bestätigter Fill und bestätigter Abschluss bleiben an die Demo-Originale gebunden.

Die fachliche Vergleichsbasis sind die gemeinsam genutzten Core- und Policy-Owner. Tatsächliche Gleichheit eines Testlaufs mit dem vorgesehenen Live-Verhalten erfordert zusätzlich gleiche wirksame Fachparameter, gleiche Zeit- und Zustandsübergaben und einen passenden Beobachtungstakt. Der historische ETH-Pilot vom 24. November verwendete neue finale Minutenkerzen als Entscheidungstakt. Der neuere [Mark-Einstiegsadapter](../../../src/ops/first_entry_mark_clock_v2.py) und der fortgesetzte N1-Positionspfad konsumieren eigenständige Markbeobachtungen. Diese Varianten müssen bei einem Vergleich ausdrücklich benannt werden.

## Eigenständiger Lernkreislauf

Der Lernpfad verarbeitet entscheidungs- und experimentgebundene Evidenz. DDO hält die Originalentscheidung und verbindet sie mit späterer Messung, Evaluation, Attribution und LearningState. Das Selbstlern-Universum umfasst Meta-Learning. Das Optimierungsuniversum prüft Forschungseingänge und führt deklarierte Versuche aus. GVEF bindet Baseline, Kandidat, numerische Originalmessungen, Softwarestand und erforderliche Domänenbelege.

Der [Kampagnenworker](../../../scripts/ops/run_recurrent_offline_research_v1.py) führt die gebundenen Übergaben aus. Der [lesende Kettenprüfer](../../../src/experiments/learning_research_chain_readback_v1.py) prüft ihren Zusammenhang vor der Annahme eines Abschlusses und beim Wiederlesen. Spätere vergleichbare Beobachtungen erreichen [Reality Gap und Failure Memory](../../../src/experiments/campaign_reality_gap_return_v1.py). Meta verarbeitet diese Belege mit ihrer ursprünglichen Verfügbarkeit und Policy. Der nächste Versuch hält die tatsächlich verbrauchte Hypothese beziehungsweise Vorschlagsidentität fest. Kostenuntersuchungen besitzen ihren eigenen gebundenen F2-Consumer. Der [Forschungsvertrag](OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md) und das dort referenzierte ursprüngliche Learning Master Runbook bestimmen die Einzelheiten.

### Schnittstellen zwischen Testbetrieb und Offline-Lernen

Shadow, Paper und Testnet führen ihre Sitzungen im Testbetrieb aus und behalten die Originalbelege. Der Lernprozess liest diese Belege getrennt. Kein Testhost startet dafür einen Lernversuch. Die Übergabe erteilt weder einen Auftrag an den Host noch eine Handelsfreigabe. Die vorübergehende pauschale Archivsperre vom 29. November 2026 entfällt an den folgenden Eingängen.

| Eingang im Lernprozess | Quelle im Testbetrieb | Was als Messung zählt |
| --- | --- | --- |
| [Planmäßige Übergabe](../runbooks/ADMIT_SCHEDULED_LEARNING_V1.md) und [fallbezogene Forschung](../runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md) | Bestätigte, revisionsgebundene Sitzung in Slot 1 oder 4 bzw. 2 oder 5 | Jeweils geprüfte Shadow-Messung oder abgeschlossene Paper-Episode. Slot 3 bleibt in diesem Verfahren diagnostisch. |
| [Archivimport](OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md#schnittstelle-vom-testarchiv-ins-offline-lernen) mit `--test-archive` | `shadow_runs` und `shadow_follow_ups` | I17-Originalentscheidung und O4-Beleg mit Messfenster und logarithmischer Markpreisrendite, ohne Fill |
| Derselbe Archivimport | `paper_runs` | Versiegelte, abgeschlossene simulierte Episode mit Entscheidung, Fills und Accounting-Abschluss. Der Nettobetrag behält seine Quotierungswährung. |
| Derselbe Archivimport | `testnet_root`, Slot 3 | Sitzungsgebundener Demo-Erstfill oder belegter BTC-Hosteinstieg mit Originalentscheidung. Der Einstieg allein liefert kein Nettoergebnis. |
| [Spätere I17-Rückgabe](OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md#rückgabe-einer-späteren-gepaarten-messung) über `reality-gap` | Getrenntes Shadow-Vergleichsfenster zur vorab festgelegten Referenz | Ausschließlich das gebundene Paar aus dem Shadow-Forschungsarchiv. Beide SL07-Belege erreichen gemeinsam die nächste zulässige Meta-Auswertung. |

Für reine Laufzeitbeobachtungen ist die [G2-Projektion](../../../src/governance/governed_runtime_primary_to_offline_observation_projection_v1.py) eine weitere, programmatische Leseschnittstelle. Der Offline-Leser ruft `run_governed_runtime_primary_to_offline_observation_projection_v1` innerhalb von `offline_test_intake_v1` für genau die passende Quelle auf. Das geprüfte Primärarchiv behält `SHADOW_BOUNDED_OBSERVATION`, `PAPER_BOUNDED_OBSERVATION` oder `TESTNET_BOUNDED_OBSERVATION`. Eine solche Beobachtung allein reicht für die Bindung an die Optimierung nicht aus. Dafür ist der originale Ergebnisbeleg erforderlich.

Die Archive bleiben Quelle. Der Import schreibt Lernzustand, Versuche und Abschlüsse in ein eigenes Verzeichnis. Herkunft, Zeitbezug und Instrument bleiben beim Wiederlesen erhalten. Ein Export oder ein bloßes Herkunftslabel eröffnet keinen weiteren Eingang. Die reguläre Kampagne mit `--campaign` arbeitet unabhängig mit eigenen Offline-Messungen. Eine fehlende spätere Vergleichsmessung bleibt ungemessen. Die mechanische GVEF-Prüfung steuert höchstens eine Folgesuche. Forschungsfreigabe, produktive Autorisierung und Parameterübernahme haben jeweils eigene Owner.

## Semantik an den Übergaben

1. Instrument, Venue, Sitzung, Lane, Strategieversion, Originalentscheidung und Experimentidentität bleiben bis zum Empfänger nachvollziehbar. Ein Quellenwechsel braucht seine eigene belegte Zulassung.
2. Ereigniszeit, Empfangszeit, Entscheidungszeit, Kenntniszeit und Messhorizont bleiben eigenständige Größen. Ein Empfänger darf spätere Evidenz erst ab ihrer tatsächlichen Verfügbarkeit verwenden.
3. Mark, Index und Last behalten ihre Preisfamilie. Native Kontraktmenge, Basismenge, Quote-Währung und Settlement-Währung werden über die zuständigen Originaladapter gebunden.
4. Bestätigter Fill, bestätigte Position, bestätigter Close und Budgetfreigabe stammen von ihren zuständigen Ausführungs- und Accountingownern.
5. Ein Paper-Netto-PnL trägt Quotewährung, simulierte Ausführung und gebuchte Kosten. Ein Shadow-Logreturn ist dimensionslos und an finale Bars gebunden. Die spätere native Kandidatenmessung trägt den erklärten Forschungsdatensatz und Bewertungsmaßstab. Die Qualitätsurteile behalten diese Herkunft.
6. DDO-LearningState, Experiment Memory, Failure Memory, Reality Gap und numerischer Forecast-Modellstore besitzen jeweils ihren ursprünglichen Inhalt und Writer. Readback, Idempotenz und Append-only-Regeln werden an diesen Stores geprüft.
7. Ein GVEF-Mechanikurteil, eine wirtschaftliche Bewertung und eine produktive Freigabe behalten ihren jeweiligen Claimumfang. Die tatsächlich veränderten gespeicherten Parameter und ihr Verbrauch liefern den Nachweis einer numerischen Lernwirkung.

## Änderungsschutz und Prüfumfang

Der [Bereichsprüfer](../../../scripts/ops/check_operating_boundaries_v1.py) prüft die eingefrorenen Bytes, Verzeichniszugehörigkeit und Paketinitialisierungen. Eine gemeinsam geänderte Quelle und Prüfsumme scheitert am Vergleich mit dem Manifest des vertrauenswürdigen Zielcommits. Das bestehende verpflichtende [Lint Gate](../../../.github/workflows/lint_gate.yml) lädt dafür den Prüfer aus diesem Zielcommit. Der zusätzliche Prüfschritt ist ebenfalls gegen diese Zielbasis gebunden. Vor einer bewusst beauftragten Änderung an einem geschützten Bereich sind deren fachliche Auswirkungen und ein eigener technisch autorisierter Nachfolgeweg festzulegen. Der Prüfer bietet keinen automatischen Baselinewechsel.

Die Quellversiegelung ist ein Änderungsschutz für den dokumentierten Stand. Laufende Prozesse, externe Eingänge, dynamisch bestimmte Imports und externe Konfigurationen erfordern ihre eigenen konkreten Belege. Die abgeschlossenen mechanischen Replays vom 24. November und der damals unterbrochene neue Paper-/Shadow-Lauf behalten ihren jeweiligen Nachweisumfang. Ein vollständiger autonomer Betrieb sämtlicher Bereiche bleibt an seine durchgängigen Laufzeitbelege gebunden.
