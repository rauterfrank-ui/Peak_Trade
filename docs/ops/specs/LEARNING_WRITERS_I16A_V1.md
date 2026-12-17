---
docs_token: DOCS_TOKEN_LEARNING_WRITERS_I16A_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I16a · Schreibziele der 35 Belegwege und des Top-N-Exports

Ausgangspunkt ist [I16](LEARNING_INVENTORY_I16_V1.md) auf 79d1b793d.
Das [Register](LEARNING_INVENTORY_I16_V1.tsv) beschreibt die Quellen von
73f133cf8. Die Nummern hier folgen dem sortierten Quellpfad der 35 offenen
Fälle. Sie dienen als Querverweise. Die Reihenfolge im Datenfluss steht in
der dritten Spalte. Die Leser sind statisch nachverfolgt. Die beobachtete
Ausführung reicht im isolierten Produzententest bis zu den erzeugten Dateien.

## Wo die Daten landen

Die Aufrufer bestimmen das Archiv. Bei 33 Wegen ist das gewählte
Ausgabeverzeichnis selbst das Ziel. Bei zwei Wegen kommt eine errechnete ID
hinzu. Absolute Testverzeichnisse sind pro Durchlauf verschieden.

* **S** enthält je Aufruf genau eine der genannten Dateien, SELF_VERIFICATION.json und MANIFEST.sha256.
* **M** enthält beide genannten Dateien und MANIFEST.sha256.
* **E** enthält Index und MANIFEST.sha256. Unter embedded liegen die Pakete aus 10, 18 und 19 in metric_input_bindings, definition_binding und result_binding. Die Zahl der Metrikeingänge ist variabel. Im Test ergaben sich mit zwei Metrikeingängen 14 Dateien.
* **ID** verwendet bei 11 die comparison_metric_input_id, bei 20 die comparison_definition_id unter der Ausgabewurzel. Ein vollständiger, inhaltlich identischer und erneut geprüfter Bestand darf wiederverwendet werden. Unvollständige, abweichende oder verlinkte Manifestdateien werden abgewiesen.

| Nr. | Einstieg und veröffentlichende Funktion | Herkunft, Bedeutung und nächste Verwendung | Dateien am Ziel |
|---|---|---|---|
| 01 | [run_ai_promotion_assessment_v1](../../../scripts/run_ai_promotion_assessment_v1.py) → [produce_ai_promotion_assessment_v1](../../../src/meta/learning_loop/ai_promotion_assessment_v1.py#L1160) | Policy-Urteil → KI-Bewertung → 35 | S · `ai_promotion_assessment_v1.json` |
| 02 | [run_canonical_order_lifecycle_v1](../../../scripts/run_canonical_order_lifecycle_v1.py) → [produce_canonical_order_lifecycle_v1](../../../src/meta/learning_loop/canonical_order_lifecycle_v1.py#L1970) | Sitzungsbeleg → Auftragszustände → 24 und 30 | S · `canonical_order_lifecycle_v1.json` |
| 03 | [run_clock_trust_and_expiry_v1](../../../scripts/run_clock_trust_and_expiry_v1.py) → [produce_clock_trust_and_expiry_v1](../../../src/meta/learning_loop/clock_trust_and_expiry_v1.py#L1787) | Lease, Übergabe und Verbrauch → zeitliche Gültigkeit → 32 | S · `clock_trust_and_expiry_v1.json` |
| 04 | [run_comparison_common_durable_evidence_binding_v1](../../../scripts/run_comparison_common_durable_evidence_binding_v1.py) → [produce_comparison_common_durable_evidence_bundle_v1](../../../src/meta/learning_loop/comparison_common_durable_evidence_binding_v1.py#L762) | 10, 18 und 19 → eingebettete Belege samt Index → Vergleichscheckpoint | E · `comparison_common_durable_evidence_binding_index_v1.json` |
| 05 | [run_comparison_completion_evidence_v1](../../../scripts/run_comparison_completion_evidence_v1.py) → [produce_comparison_completion_evidence_v1](../../../src/meta/learning_loop/comparison_completion_evidence_v1.py#L559) | Vergleichscheckpoint → Vollständigkeitsnachweis → 07 | S · `comparison_completion_evidence_v1.json` |
| 06 | [run_comparison_completion_promotion_input_binding_v1](../../../scripts/run_comparison_completion_promotion_input_binding_v1.py) → [produce_comparison_completion_promotion_input_binding_v1](../../../src/meta/learning_loop/comparison_completion_promotion_input_binding_v1.py#L805) | 07 → belegte Eingabe für den Kandidaten → 13 | S · `comparison_completion_promotion_input_binding_v1.json` |
| 07 | [run_comparison_completion_research_validity_binding_v1](../../../scripts/run_comparison_completion_research_validity_binding_v1.py) → [produce_comparison_completion_research_validity_binding_v1](../../../src/meta/learning_loop/comparison_completion_research_validity_binding_v1.py#L961) | 05 und 25 → Abschluss mit Forschungsgültigkeit → 06 | S · `comparison_completion_research_validity_binding_v1.json` |
| 08 | [run_comparison_config_patch_manifest_cross_domain_lineage_binding_v1](../../../scripts/run_comparison_config_patch_manifest_cross_domain_lineage_binding_v1.py) → [produce_comparison_config_patch_manifest_cross_domain_lineage_binding_v1](../../../src/meta/learning_loop/comparison_config_patch_manifest_cross_domain_lineage_binding_v1.py#L1206) | Kandidat, Parameter und Patch-Herkunft → gemeinsame Bindung → 14 | S · `comparison_config_patch_manifest_cross_domain_lineage_binding_v1.json` |
| 09 | [run_comparison_eligibility_promotion_policy_input_binding_v1](../../../scripts/run_comparison_eligibility_promotion_policy_input_binding_v1.py) → [produce_comparison_eligibility_promotion_policy_input_binding_v1](../../../src/meta/learning_loop/comparison_eligibility_promotion_policy_input_binding_v1.py#L1086) | 14 → Zuordnung zur Prüfregel → 17 | S · `comparison_eligibility_promotion_policy_input_binding_v1.json` |
| 10 | [run_comparison_metric_input_durable_evidence_binding_v1](../../../scripts/run_comparison_metric_input_durable_evidence_binding_v1.py) → [produce_comparison_metric_input_durable_evidence_bundle_v1](../../../src/meta/learning_loop/comparison_metric_input_durable_evidence_binding_v1.py#L385) | 11 → dauerhaft gebundener Metrikeingang → 04 und 13 | M · `comparison_metric_input_manifest_v1.json` + `comparison_metric_input_durable_evidence_binding_index_v1.json` |
| 11 | [run_comparison_metric_input_v1](../../../scripts/run_comparison_metric_input_v1.py) → [producer](../../../src/meta/learning_loop/comparison_metric_input_v1/producer.py) → [publish_manifest_atomic](../../../src/meta/learning_loop/comparison_metric_input_v1/io.py#L66) | Messdaten und Versuchsbezug → identifiziertes Manifest → 10 | ID · `comparison_metric_input_manifest_v1.json` |
| 12 | [run_comparison_promotion_candidate_eligibility_evidence_v1](../../../scripts/run_comparison_promotion_candidate_eligibility_evidence_v1.py) → [produce_comparison_promotion_candidate_eligibility_evidence_v1](../../../src/meta/learning_loop/comparison_promotion_candidate_eligibility_evidence_v1.py#L994) | 13 → dokumentierte Eignung → 15 | S · `comparison_promotion_candidate_eligibility_evidence_v1.json` |
| 13 | [run_comparison_promotion_candidate_identity_binding_v1](../../../scripts/run_comparison_promotion_candidate_identity_binding_v1.py) → [produce_comparison_promotion_candidate_identity_binding_v1](../../../src/meta/learning_loop/comparison_promotion_candidate_identity_binding_v1.py#L1135) | 06 und Kandidatenherkunft → Identitätsbindung → 12 | S · `comparison_promotion_candidate_identity_binding_v1.json` |
| 14 | [run_comparison_promotion_candidate_input_v1](../../../scripts/run_comparison_promotion_candidate_input_v1.py) → [produce_comparison_promotion_candidate_input_v1](../../../src/meta/learning_loop/comparison_promotion_candidate_input_v1.py#L1086) | 08 → Kandidateneingang → 09 | S · `comparison_promotion_candidate_input_v1.json` |
| 15 | [run_comparison_promotion_candidate_model_parameter_identity_binding_v1](../../../scripts/run_comparison_promotion_candidate_model_parameter_identity_binding_v1.py) → [produce_comparison_promotion_candidate_model_parameter_identity_binding_v1](../../../src/meta/learning_loop/comparison_promotion_candidate_model_parameter_identity_binding_v1.py#L1115) | 12 und Versuchsidentität → Modell- und Parameterbindung → 08 | S · `comparison_promotion_candidate_model_parameter_identity_binding_v1.json` |
| 16 | [run_comparison_promotion_policy_decision_v1](../../../scripts/run_comparison_promotion_policy_decision_v1.py) → [produce_comparison_promotion_policy_decision_v1](../../../src/meta/learning_loop/comparison_promotion_policy_decision_v1.py#L942) | 17 → Urteil der Prüfregel → 01 | S · `comparison_promotion_policy_decision_v1.json` |
| 17 | [run_comparison_promotion_policy_input_evidence_v1](../../../scripts/run_comparison_promotion_policy_input_evidence_v1.py) → [produce_comparison_promotion_policy_input_evidence_v1](../../../src/meta/learning_loop/comparison_promotion_policy_input_evidence_v1.py#L1141) | 09 → Beleg für den Regeleingang → 16 | S · `comparison_promotion_policy_input_evidence_v1.json` |
| 18 | [run_comparison_ssot_definition_durable_evidence_binding_v1](../../../scripts/run_comparison_ssot_definition_durable_evidence_binding_v1.py) → [produce_comparison_ssot_definition_durable_evidence_bundle_v1](../../../src/meta/learning_loop/comparison_ssot_definition_durable_evidence_binding_v1.py#L388) | Definition aus 20 → gesicherte Kopie mit Index → 04 | M · `comparison_definition_manifest_v1.json` + `comparison_ssot_definition_durable_evidence_binding_index_v1.json` |
| 19 | [run_comparison_ssot_result_durable_evidence_binding_v1](../../../scripts/run_comparison_ssot_result_durable_evidence_binding_v1.py) → [produce_comparison_ssot_result_durable_evidence_bundle_v1](../../../src/meta/learning_loop/comparison_ssot_result_durable_evidence_binding_v1.py#L406) | Ergebnis aus 20 → gesicherte Kopie mit Index → 04 | M · `comparison_result_manifest_v1.json` + `comparison_ssot_result_durable_evidence_binding_index_v1.json` |
| 20 | [run_comparison_offline_v1](../../../scripts/run_comparison_offline_v1.py) → [comparison_offline_producer_v1](../../../src/meta/learning_loop/comparison_ssot_v1/comparison_offline_producer_v1.py) → [publish_comparison_manifests_atomic](../../../src/meta/learning_loop/comparison_ssot_v1/io.py#L75) | Vergleichsdaten → gemeinsame Definition und Ergebnis → 18 und 19 | ID · `comparison_definition_manifest_v1.json` + `comparison_result_manifest_v1.json` |
| 21 | [run_deployed_inactive_verification_v1](../../../scripts/run_deployed_inactive_verification_v1.py) oder [run_deployment_candidate_v1](../../../scripts/run_deployment_candidate_v1.py) → [_produce_contract_bundle](../../../src/meta/learning_loop/deploy_inactive_v1.py#L1672) | 26 → inaktiver Kandidat oder dessen Überprüfung. Ende am Beleg | S · `deployment_candidate_v1.json` oder `deployed_inactive_verification_v1.json` |
| 22 | [run_handoff_atomic_claim_consume_v1](../../../scripts/run_handoff_atomic_claim_consume_v1.py) → [produce_handoff_atomic_claim_consume_v1](../../../src/meta/learning_loop/handoff_atomic_claim_consume_v1.py#L1560) | 29 → Anspruch und Verbrauch der Übergabe → 03 | S · `handoff_atomic_claim_consume_v1.json` |
| 23 | [run_handoff_trust_policy_v1](../../../scripts/run_handoff_trust_policy_v1.py) → [produce_handoff_trust_policy_v1](../../../src/meta/learning_loop/handoff_trust_policy_v1.py#L1260) | 35 → Vertrauensregel → Lease-Prüfung | S · `handoff_trust_policy_v1.json` |
| 24 | [run_order_intent_idempotency_v1](../../../scripts/run_order_intent_idempotency_v1.py) → [produce_order_intent_idempotency_v1](../../../src/meta/learning_loop/order_intent_idempotency_v1.py#L2247) | 02 → Wiederholungsschutz für die Auftragsabsicht → 30 und 33 | S · `order_intent_idempotency_v1.json` |
| 25 | [run_research_validity_evidence_v1](../../../scripts/run_research_validity_evidence_v1.py) → [produce_research_validity_evidence_v1](../../../src/meta/learning_loop/research_validity_evidence_v1.py#L883) | Versuch und Vergleichscheckpoint → Forschungsgültigkeit → 07 | S · `research_validity_evidence_v1.json` |
| 26 | [run_runtime_eligibility_v1](../../../scripts/run_runtime_eligibility_v1.py) → [produce_runtime_eligibility_v1](../../../src/meta/learning_loop/runtime_eligibility_v1.py#L1491) | Kandidat und Bereitschaftsangaben → Eignungsbeleg → 21 | S · `runtime_eligibility_evidence_v1.json` |
| 27 | [run_runtime_observation_bundle_v1](../../../scripts/run_runtime_observation_bundle_v1.py) oder [run_runtime_performance_comparison_input_v1](../../../scripts/run_runtime_performance_comparison_input_v1.py) oder [run_runtime_to_learning_input_v1](../../../scripts/run_runtime_to_learning_input_v1.py) → [_produce_contract_bundle](../../../src/meta/learning_loop/runtime_observation_feedback_v1.py#L1012) | Beobachtung → eigener Lern- oder Vergleichseingang. Kein Modellupdate | S · `runtime_observation_bundle_v1.json` oder `runtime_to_learning_input_v1.json` oder `runtime_performance_comparison_input_v1.json` |
| 28 | [run_runtime_state_reconciliation_v1](../../../scripts/run_runtime_state_reconciliation_v1.py) → [produce_runtime_state_reconciliation_v1](../../../src/meta/learning_loop/runtime_state_reconciliation_v1.py#L1221) | 31 und Zustandsdaten → Abgleich → 33 | S · `runtime_state_reconciliation_v1.json` |
| 29 | [run_secure_handoff_envelope_v1](../../../scripts/run_secure_handoff_envelope_v1.py) → [produce_secure_handoff_envelope_v1](../../../src/meta/learning_loop/secure_handoff_envelope_v1.py#L1157) | Lease, Vertrauensregel und Artefakt → Übergabeumschlag → 22 | S · `secure_handoff_envelope_v1.json` |
| 30 | [run_trading_core_decision_attestation_v1](../../../scripts/run_trading_core_decision_attestation_v1.py) → [produce_trading_core_decision_attestation_v1](../../../src/meta/learning_loop/trading_core_decision_attestation_v1.py#L1743) | Auftragsabsicht und Lebenszyklus → Entscheidungsbeleg → 31 | S · `trading_core_decision_attestation_v1.json` |
| 31 | [run_trading_logic_semantic_diff_evidence_v1](../../../scripts/run_trading_logic_semantic_diff_evidence_v1.py) → [produce_trading_logic_semantic_diff_evidence_v1](../../../src/meta/learning_loop/trading_logic_semantic_diff_evidence_v1.py#L1378) | 30 → fachliche Differenz der Handelslogik → 28 | S · `trading_logic_semantic_diff_evidence_v1.json` |
| 32 | Bibliotheksaufruf → [produce_trading_session_single_writer_v1](../../../src/meta/learning_loop/trading_session_single_writer_v1.py#L1543) | 03 → Beleg für einen Sitzungsschreiber → 02 | S · `trading_session_single_writer_v1.json` |
| 33 | [run_unknown_execution_outcome_recovery_v1](../../../scripts/run_unknown_execution_outcome_recovery_v1.py) → [produce_unknown_execution_outcome_recovery_v1](../../../src/meta/learning_loop/unknown_execution_outcome_recovery_v1.py#L1435) | 24 und 28 → Bewertung eines unklaren Ausgangs. Kein erneuter Auftrag | S · `unknown_execution_outcome_recovery_v1.json` |
| 34 | [run_venue_capability_snapshot_v1](../../../scripts/run_venue_capability_snapshot_v1.py) → [produce_venue_capability_snapshot_v1](../../../src/meta/learning_loop/venue_capability_snapshot_v1.py#L1187) | Venue-Eingang → Momentaufnahme → Vorhandelsprüfung oder Abweichungsbericht | S · `venue_capability_snapshot_v1.json` |
| 35 | [run_versioned_strategy_model_parameter_artifact_v1](../../../scripts/run_versioned_strategy_model_parameter_artifact_v1.py) → [produce_versioned_strategy_model_parameter_artifact_v1](../../../src/meta/learning_loop/versioned_strategy_model_parameter_artifact_v1.py#L1143) | 01 und Identitätsbindungen → versioniertes Artefakt → 23 | S · `versioned_strategy_model_parameter_artifact_v1.json` |

## Was sich am Schreibvorgang ändert

Vorher konnten alle 35 Vorprüfungen ein Verzeichnis unter der Konfiguration
oder über einer Schalterdatei zulassen. Ein späteres Ersetzen konnte ein
inzwischen angelegtes leeres Ziel verdrängen. Fehlerbehandlung mit Löschung
des Endpfads konnte auch einen fremden Bestand treffen.

1. Die [gemeinsame Prüfung](../../../src/meta/learning_loop/evidence_output_v1.py) prüft vor der Anlage das Ziel samt möglicher Kinder gegen die aufgelöste Basiskonfiguration, ihre Nachbardatei bounded_live.toml sowie Standard- und Umgebungsziele des Kill-Switch. Auch reservierte Vorfahren, umgeleitete Pfade und geschützte Verzeichnisnamen im Checkout werden zurückgewiesen. Die fachlichen Prüfungen jedes Produzenten bleiben bestehen.
2. Der Produzent baut den Inhalt im eigenen temporären Verzeichnis auf. Vor der exklusiven Veröffentlichung werden Ziel und temporärer Pfad erneut geprüft. Bei Kollision bleibt der vorgefundene Bestand erhalten. Bei einem Fehler darf nur das eigene unveröffentlichte Verzeichnis entfernt werden. Scheitert die Nachprüfung nach Veröffentlichung, bleibt das Ergebnis zur Untersuchung liegen. Das Scheitern ist keine Freigabe.
3. Weg 20 legt die Ausgabewurzel erst nach der Zielprüfung an. Bei 34 prüft die CLI vorab auch das optionale separate Berichtsziel und verlangt dafür eine Referenzaufnahme. Die beiden Veröffentlichungen sind voneinander unabhängig. Scheitert der spätere Bericht, kann die Momentaufnahme bereits vorliegen.

## Top-N

Die [CLI](../../../scripts/promote_sweep_topn.py) übergibt die Auswahl aus dem Sweep an den
[Export](../../../src/experiments/topn_promotion.py). Rang, Metriken und Parameter
gehen in die Datei mit dem Sweep-Namen und der Endung _top_candidates.toml
im gewählten Verzeichnis. Ein Sweep-Name darf keinen Pfad bilden.
Ein bestehendes Ziel blockiert den Export. Für eine neue Ausgabe ist ein
freier Name oder ein anderes Ausgabeverzeichnis nötig.

Bei angeforderter Policy-Prüfung erhält der Prüfer vor der ersten Anlage den
tatsächlichen relativen Zielnamen und den gerenderten TOML-Inhalt. Ablehnung,
unprüfbarer Pfad, Fehler oder widersprüchliches Urteil liefern keinen Pfad
und keinen neuen Inhalt. Ein positives Urteil erlaubt hier nur die Ausgabe
der geprüften Bytes. Die CLI nutzt weiterhin den direkten Forschungsexport.
Walk-forward, Monte Carlo, Portfolio und Stress können eine ältere vorhandene
Auswahl weiterhin lesen. Ein abgelehnter Versuch widerruft keinen Altbestand.

## Reichweite des Nachweises

Die Produzententests erreichten alle 35 Veröffentlichungen mit 38 verschiedenen
Dateizusammenstellungen durch die Varianten von 21 und 27. Zu jedem Modul
gehört der gleichnamige Test mit Präfix test_. Für 11 und 20 gelten die Tests
für [Metrikeingang](../../../tests/meta/test_comparison_metric_input_producer_v1.py)
und [Offlinevergleich](../../../tests/meta/test_comparison_offline_producer_v1.py).
Die [Gegenproben](../../../tests/meta/test_learning_writers_i16a_v1.py) prüfen
unter anderem Zielwechsel, Konkurrenz, Fehler nach Veröffentlichung und
Top-N-Entscheidungen. Die [Inventarprüfung](../../../tests/ops/test_learning_inventory_i16_v1.py)
fordert die beiden ursprünglichen Sperren bei allen 41 Validatoren. Die sechs
anderen Veröffentlichungswege waren außerhalb dieses Änderungsumfangs.

Vorausgesetzt sind stabile Archivwurzeln und ein vertrauenswürdiger Prozess
während des Aufbaus. Die Tests belegen keine Isolation gegen beliebige
gleichzeitige Eingriffe desselben Betriebssystemnutzers und keine
Stromausfallsicherheit. Es wurde kein Handelslauf gestartet. Aus der
Dateiausgabe folgt weder ein Training noch eine Anwendung auf laufende Slots.
