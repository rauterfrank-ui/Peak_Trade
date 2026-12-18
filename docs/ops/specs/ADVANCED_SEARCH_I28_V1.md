---
docs_token: DOCS_TOKEN_ADVANCED_SEARCH_I28_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I28 · Bringt die erweiterte Suche einen messbaren Vorteil?

Stand 18.12.2026 nach [I27](META_LEARNING_I27_V1.md), Basis `e7ff90af5` aus PR #7728.

**Kein belegter Zusatznutzen im Holdout.** In 57 archivierten Ketten
wählte die bestehende Suche nach 5/50 jeweils 20/50. Eine einfache
Rasterwahl kam zum selben Ergebnis. Eine größere Entfernung zum ersten
Versuch hätte 30/50 gewählt. Für 20/50 und 30/50 waren die tatsächlich
verwendeten Signale und die Kapitalkurven im Holdout paarweise identisch.
Die 57 Ketten decken nur zwei verschiedene Kombinationen aus Instrument,
Datensatz und Zeitfenster ab. Daraus lässt sich keine allgemeine Gleichwertigkeit
der Parameter oder Suchverfahren ableiten.

## Auftrag und Herkunft

[Master § 17](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
nennt mögliche Verfahren. Der
[Vertrag SL12](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL12-CANONICAL_ADVANCED_SEARCH_V1.original.txt)
lässt ausschließlich `BOUNDED_DETERMINISTIC_CONSTRAINED_REGION_SEARCH` zu.
Die Implementierung aus `899e154d1bb095227c13690943e13284fb936972`
vom 18.08.2026, PR #5940, stimmt mit der
[historischen Prüfsumme](../evidence/architecture_reconstruction_alignment_v1_2026_11_04/historical_code/SL12.history.json.txt)
`861bc011faae0f2e508613be70f9e5de602ac57207d0c419485b3cbc2c3799ad`
überein. Nach dem eingefrorenen Stand `9397d04a3` kamen der Ausschluss
archivierter Messungen in `ba5cc35bf`, die Zeitprüfung in `9f79479bd`
und die Rechteprüfung in `6f6ff7bf6` hinzu.

Bayes-Optimierung, Optuna, evolutionäre Suche, genetische Algorithmen,
ML-Suche, agentische Hypothesenerzeugung und Reinforcement Learning
bleiben gesperrt. Die [separate Optuna-Studie](../../../scripts/run_optuna_study.py)
liefert keinen Nachweis für eine Anbindung an SL12. Der in I11 untersuchte
Bayes-Befund beschreibt ein Merkmal. Er erteilt keine Methodenfreigabe.
Die [Rückmeldung](../../../src/experiments/scheduled_learning_feedback_v1.py)
kann die Suchmethode weiterhin nicht selbst wechseln.

## Von der Eingabe zum gemessenen Versuch

1. Die [Suche](../../../src/experiments/canonical_advanced_search_v1.py)
   prüft Methode, Version, Ziel, unveränderliche Grenzen, Seed,
   ganzzahliges Budget, UTC-Kalenderzeit und Herkunft. Die Suchraumgrenze
   greift jetzt vor dem kartesischen Produkt. Beim Lesen muss die Größe
   zusätzlich mit der Zahl der gespeicherten Zeilen übereinstimmen.
2. Achsen müssen in der Vorlage vorhanden sein. CamelCase und Akronyme
   werden bei der Prüfung geschützter Namen berücksichtigt. Varianten wie
   `riskLimit`, `orderSize` und `doublePlay` werden abgewiesen.
   Das ist eine Namensprüfung. Die materielle Wirkung einer neu benannten
   Strategievariablen muss zusätzlich beim jeweiligen Consumer geprüft werden.
3. SL01 erzeugt pro Kombination die Identität. Daten, Split, Kosten,
   Risikopolitik, Kernlogik, Umgebung und Experiment-Seed bleiben gebunden.
   Der Such-Seed wird separat dokumentiert. Die Aufzählung ist deterministisch.
   SL02 leitet die Experiment-ID ab. Der Fingerabdruck bindet auch
   Hypothese, Region, Regime, Elternbezug und Robustheitspolitik.
4. SL03 und SL07 dürfen nur vergleichbare und bereits bekannte Evidenz
   verwenden. Ein gesperrtes Duplikat bleibt als Zeile erhalten. Bekannte
   Fehlschläge mit `DEPRIORITIZED_KNOWN_FAILURE` bleiben ohne Wiederholungsgrund
   außerhalb der Budgetvergabe. Ein Messartefakt darf nur ein Experiment
   abdecken. Ein ausdrücklicher Wiederholungsgrund bindet jetzt die Such-ID
   und muss beim Versuch sowie beim späteren Lesen übereinstimmen.
5. SL11 beeinflusst nur die Priorität passender Vorschläge. Priorisieren
   zählt +20, Untersuchen und Wiederholen je +10, Zurückstellen −20 und
   eine Duplikatwarnung −5. Ein Meta-Hinweis ersetzt keinen Wiederholungsgrund.
   [Die Rückbindung](../../../src/experiments/canonical_research_result_to_meta_input_v1.py)
   vergleicht auch die konkreten normalisierten Hinweise mit dem Meta-Bericht.
6. Ohne Wiederholungsgrund werden bereits gemessene, sonst zulässige
   Experimente vor der Budgetvergabe ausgeschlossen. Die Suche ordnet nach
   fallender Priorität und dann nach Hypothesen-ID. Jede Kombination bleibt
   sichtbar. Nur ausgewählte Zeilen erhalten einen inaktiven Offline-Auftrag.
7. Neue Berichte binden mit `search_inputs` die bisher fehlenden Eingaben
   einschließlich Größenlimit, Wiederholungsgrund, Vorlage, Fehlern,
   Abweichungen und Meta-Signalen. Der Leser berechnet alle Zeilen,
   Projektionen, Anfragen und Zähler neu. Neun auf der Basis akzeptierte
   nachträgliche Änderungen trotz erneuter Prüfsummen scheitern jetzt.
   Diese Konsistenzprüfung authentifiziert keine externen Quellen.
8. Erst der [Ausführungsadapter](../../../src/experiments/canonical_search_candidate_research_execution_v1.py)
   verlangt die vollständige Reproduktion vor dem Provider-Aufruf und
   prüft dessen konkreten Auftrag vor SL10. SL05 und SL06 behalten Vergleich
   und Champion-Entscheidung. Die Suche darf keine Konfiguration, Orders,
   Kapitalbewegungen, produktive Übernahme oder eigenständige Ausführung auslösen.

## Vergleich mit gleichem Budget

Der [Prüfer](../../../scripts/ops/verify_advanced_search_i28_v1.py)
verlangt zuerst den vollständigen I27-Nachweis einschließlich
[I26](OFFLINE_RESEARCH_LOOP_I26_V1.md). Für den zweiten Schritt jeder
Kette stehen genau eine archivierte Messung und zwei noch zulässige
Fensterpaare mit gleicher Priorität zur Verfügung. Alle Varianten haben
Budget eins, Seed 42 und dasselbe langsame Fenster von 50 Bars.

| Auswahlregel | Schnelles Fenster in Bars | Abweichungen von SL12 |
|---|---:|---:|
| SL12 mit Hypothesen-ID bei Gleichstand | 20 | 0 |
| Erste zulässige Zeile in kanonischer Rasterfolge | 20 | 0 |
| Größter Abstand zum bereits gemessenen Fenster 5 | 30 | 57 |

Die Abstandsregel ist eine hier gewählte diagnostische Gegenprobe.
Sie erhält keine späteren Messwerte und erzeugt keinen ausführbaren Auftrag.
Erst nach der Wahl wird die spätere dritte Messung über die identische
Experiment-ID, den Instrumentbezug, die wirksamen Parameter, Kosten und
dieselben Zeitstempel zugeordnet. Sie erfolgte historisch nach der
Spread-Rückmeldung. Der Vergleich bleibt rückblickend. Er simuliert
keinen alternativen Verlauf der ganzen Lernkette.

Für alle 171 Versuche prüft der Leser die Originalquittungen. Zu 52 Ketten
liegt zusätzlich eine gespeicherte Ergebnistabelle vor. Bei fünf älteren
Ketten aus `6fe834f15` fehlen diese Tabellen. Die getrennten Abschnitte
und deren vollständige zeitliche Abdeckung werden aus der Messung geprüft. Rendite und maximaler
Drawdown folgen aus der Holdout-Kurve, Sharpe aus dem Mittelwert der
Bar-Renditen geteilt durch ihre Stichprobenstandardabweichung ohne
Annualisierung. Die erste Kapitalmarke und der erste Bar haben denselben
Zeitstempel.

## Was die Engine tatsächlich verarbeitet hat

Die [native Messung](../../../src/experiments/canonical_native_research_measurements_v1.py)
speichert sowohl Angaben zur konfigurierten Strategie als auch die tatsächlich
verwendete Signalreihe. Die [Signalbindung](../../../src/backtest/strategy_signal_binding_v1.py)
und der [MV2-Backtest](../../../src/backtest/mv2_research_wiring_v1.py)
sind in den drei Archivständen `6fe834f15`, `461387932` und `e34039a59`
bytegleich mit der Basis. Die Messroutine selbst hat sich seitdem geändert.
Der Prüfer rekonstruiert den MV2-Signaldigest aus den gespeicherten Werten,
dem Zeitindex und der MV2-Quellbindung. Ein Vergleich bloßer Strategiedigests
wäre irreführend, weil diese bereits den Parameterdigest enthalten.

In allen 171 Holdouts weicht die Zahl aktiver MA-Signale von der Zahl aktiver
Engine-Signale ab. Die MA-Statistik änderte sich bei allen 57 Vergleichen
zwischen 20 und 30. Das Ergebnis in den beiden Fenstern mit je 360 Bars
zeigt, warum diese Änderung allein keine bessere Handelswirkung belegt.

| Holdout in UTC | Ketten | Aktive MA-Signale 20 / 30 | Aktive Engine-Signale 20 / 30 | Holdout-Return für beide |
|---|---:|---:|---:|---:|
| 14.12.2026 18:01 bis 15.12. 00:00 | 47 | 92 / 93 | 1 / 1 | −0,57425 % |
| 15.12.2026 18:01 bis 16.12. 00:00 | 10 | 120 / 107 | 3 / 3 | rund −1,01895 % |

Die Zahl der Fälle mit einer Änderung hängt vom Messabschnitt ab.
Die Spalten zeigen jeweils Signalreihe und Kapitalkurve.
`full` verwendet einen durchgehenden Lauf. Die anderen drei Abschnitte
starten einzeln mit eigener Anfangsausstattung.

| Abschnitt | 30/50 gegenüber 20/50 | 5/50 gegenüber 20/50 |
|---|---:|---:|
| Durchgehend | 57 / 10 | 57 / 57 |
| Training | 57 / 10 | 57 / 57 |
| Validierung | 0 / 0 | 0 / 0 |
| Holdout | 0 / 0 | 10 / 10 |

Für 20/50 und 30/50 sind Holdout-Return, maximaler Drawdown und Sharpe
in allen 57 Paaren gleich. Die 5/50-Messung dient als bereits bekannte
Referenz. Die zehn Unterschiede zu 5/50 sind kein Beleg für einen Vorteil
einer erweiterten Suchmethode. In diesem Fenster hätte schon die Rasterfolge
20/50 ausgewählt. Die Quittungen zeigen, dass sich eine Änderung des
Signals nicht zwingend auf die Kapitalkurve überträgt. Welcher einzelne
Handelsentscheid dazu geführt hat, ist damit nicht bewiesen.

## Grenzen und Wiederholung

Die Archivhashes belegen die Bindung an die geprüften Dateien.
Keine der 171 Quittungen meldet `source_authenticated=true`.
Das ursprüngliche GVEF-Urteil lautet mechanisch `PASS`, wirtschaftlich
`BLOCKED`. Die heutige Auswertung alter Quellgenerationen bleibt wegen
`EVALUATION_SOURCE_GENERATION_MISMATCH` getrennt. Die historische
Messung ist ein Backtest mit nicht nachgewiesener Funding-Wirkung.
Sie belegt weder Kontogewinn noch unabhängige Verbesserung.

Die ursprünglichen Leser können die neutralen historischen Einzelauswahlen
weiterhin auf Struktur, Zeitformat, Identitäten und Raum prüfen. Sie können
aus diesen Berichten allein die damals fehlenden Eingaben nicht rekonstruieren.
Für den vollständigen Vergleich erzeugt die
[Archivansicht](../../../src/experiments/double_play_meta_loops_v1.py)
aus der aktuellen Neuberechnung im Speicher die frühere Darstellung.
[I19](../../../scripts/ops/verify_double_play_failures_i19_v1.py)
und [I26](../../../scripts/ops/verify_offline_research_loop_i26_v1.py)
vergleichen sie mit den gebundenen Originalen. Die archivierten Dateien
bleiben unverändert. Der Ausführungsadapter akzeptiert diese Ansicht nicht.

```sh
./scripts/pt -B -m scripts.ops.verify_advanced_search_i28_v1 "$ARCHIV"
./scripts/pt -B -m pytest -q tests/experiments/test_advanced_search_i28_v1.py
```

| Nachweis | SHA-256 |
|---|---|
| I23 mit 57 Ketten | `1e78c103f6b4e1b335b3013148e2b2030d7f1ca436dbecf7eb34dad65f1c1495` |
| I27 einschließlich I26 | `d2c2dc2cb4e11c2f82c1d121b862c4925a84d423dd6a6135fb7c79009b6dd941` |
| I28 Einzelvergleiche | `18136d54369b70466849410e82ad37845151977ca3f0f151ba9eb6df0f3638bb` |
| I28 Gesamtbericht | `6010b7e7725d10857fd7d9e2a1e0405246bdcb944488b3d3067f5dfafcb146f6` |

Die [54 I28-Tests](../../../tests/experiments/test_advanced_search_i28_v1.py)
prüfen unter anderem die Zurückweisung vor dem Provider-Aufruf und die
Unterscheidung zwischen Signal und Kurve. Der bestehende Master-V2-Vergleich
mit `b2b590de6` bleibt wegen `durable_state_v1.py` aus `a1c801252` offen.
Der Schutzvergleich mit `e7ff90af5` betrifft vier Forschungsmodule und
das Lernmanifest. Die Betriebsrechte bleiben unverändert.

I28 beendet die optionale Suchprüfung im
[Arbeitsplan](CHAMPION_CHALLENGER_I22_V1.md). Die unabhängige Gesamtabnahme,
der Rückweg aus Shadow und Paper, die Zuordnung zur ursprünglichen
Handelsentscheidung und der Nachweis eines wirtschaftlichen Vorteils bleiben offen.
