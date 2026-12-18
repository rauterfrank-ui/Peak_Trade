---
docs_token: DOCS_TOKEN_META_LEARNING_I27_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I27 · Welchen Einfluss hat Meta-Lernen auf die nächste Forschungswahl?

Stand 18.12.2026 auf [I26](OFFLINE_RESEARCH_LOOP_I26_V1.md), Basis `4b92a6fda`.

**In 114 archivierten Folgesuchen hat Meta keine Auswahl geändert.**
Die 57 Ketten enthalten je drei Messungen. Vor der zweiten und dritten
Messung lagen nur ein beziehungsweise zwei Vorversuche vor. In allen
114 Fällen reichte die Evidenz für keinen Vorschlag. Das Weglassen
bereits gemessener Varianten aus dem Kandidatenangebot veränderte
dagegen alle 114 Entscheidungen. Die beiden Effekte sind getrennt
nachprüfbar.

In einer kontrollierten Gegenprobe mit drei fehlgeschlagenen Versuchen
änderte der Hinweis auf Überanpassung die Wahl von 10/50 auf 10/100.
Damit ist der Mechanismus am Suchverfahren belegt. Ein wirtschaftlicher
Vorteil dieser Variante bleibt offen.

## Herkunft und Grenzen

[Master § 16](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
fragt nach der Qualität des eigenen Forschungsprozesses. Der
[Vertrag SL11](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL11-CANONICAL_META_LEARNING_V1.original.txt)
verlangt zehn Fragen, Vergleichbarkeit, explizite Stichprobenregeln,
höchstens schwache Assoziationen und reine Forschungsbefugnisse. Die
erste Implementierung aus `fc059d1285be55e433a9ca59e89ce187e7a4b363`,
PR #5939 vom 18.08.2026, stimmt mit dem
[historischen SHA-256](../evidence/architecture_reconstruction_alignment_v1_2026_11_04/historical_code/SL11.history.json.txt)
`b7231bb8c39fd9e7c0906cf592e928df7cda58b8d420343e51a603fb7e2ee331`
überein.

Nach dem eingefrorenen Stand `9397d04a3` folgten unter anderem die
Kenntniszeit der Speicherbelege (`9f79479bd`), der F2-Kostenempfänger
(`ad0a0d1c8`) und die Trennung von Testbetrieb und Lernen
(`468600b6b`). Die Paar-, Tages- und Fenstervergleiche
(`e74cdbf8a`, `66e0028e2`, `da709160e`, `c83ba762d`) sowie die
ADA-Agenda (`e381cb7eb`) betreffen begrenzte Wiederholungen.
Historische ETH-Funktionstests sind seit `b640c5b7b` aus den
Forschungsbefunden ausgeschlossen. Die prospektive ETH-Beobachtung
verlangt den registrierten Vergleich und das verifizierte Archiv
(`7fe052d59`, `7a6a88eb2`). Die Eröffnungsbeobachtung
(`ef2ef2868`) hat einen eigenen Zeitpunkt. [I23](REALITY_GAP_I23_V1.md)
und [I24](REGIME_EVALUATION_I24_V1.md) präzisieren Beobachtung und Regime.

## Datenweg und Prüfung

1. Die [Übergabe aus der Forschung](../../../src/experiments/canonical_research_result_to_meta_input_v1.py)
   bindet den eindeutig ausgewählten Suchkandidaten an das SL10-Ergebnis.
   Zu Experiment, Hypothese, Strategie, Region und Regime prüft sie
   jetzt auch Kandidatenreferenz und Hypothesenfingerabdruck. Der
   Vergleichsvertrag bestätigt Marktuniversum und Zeitraum. SL02
   liefert Metriken, SL04 liefert die einzelnen Testzustände. Für
   Stabilität, spätere Ergebnisse und Forschungspfad werden keine
   Ersatzwerte gebildet.
2. [SL11](../../../src/experiments/canonical_meta_learning_v1.py)
   prüft SL01-Identität und SL02-Experiment-ID. Ein SL03-Fehler muss
   zu Hypothese, Region, Regime und Zeitpunkt des Versuchs passen.
   SL07-Abweichungen und daraus abgeleitete Fehler brauchen ihre
   gebundene Beobachtung. Die Messung muss vor oder bei der Analyse
   bekannt sein. Das Fenster darf auch beim Einzelversuch nicht nach
   dem Evidenzzeitpunkt enden. Der F2-Zeitraum wird als UTC-Intervall
   geprüft. Für die SL08-Eröffnung bleibt der originale UTC-Zeittext
   des einzelnen Punkts erhalten.
3. SL05 prüft jedes ungeordnete Paar der zugelassenen Versuche.
   In sortierter ID-Folge wird ein Versuch einer Gruppe nur zugeordnet,
   wenn er zu jedem Mitglied passt. Die Gruppen sind deterministisch.
   Vergleichbarkeit beweist keine statistische Unabhängigkeit.
4. Die Standardregel verlangt drei auswertbare Versuche für
   Beschreibungen, acht für Assoziationen, zwei für Wiederholung und
   verwendet 0,5 als Stabilitätsgrenze. Die Mindestgrößen gelten je
   Befund im jeweiligen Ziel und in derselben Vergleichsgruppe.
   `comparable_sample_size` erfasst die Kandidaten, `sample_size` die
   zur Frage auswertbaren Versuche und `experiment_ids` die konkrete
   Basis des Befunds. Wiederholte Beobachtungen eines Versuchs
   erhöhen dessen Gewicht bei der Mindestgröße nicht.
5. Neue Berichte binden mit `analysis_inputs` und `sl11.i27.v1` die
   normalisierten Eingaben, den Vergleichsvertrag und gegebenenfalls
   den Zusatzbeleg. Beim Lesen werden Vergleichsgruppen, Fragen,
   Befunde und Vorschläge erneut berechnet. Das erkennt Änderungen
   auch nach neuer Prüfsumme. Die Herkunft der Eingaben ist separat
   über die Quellbelege zu prüfen. Beim ETH-Shadow-Fall ist das Archiv
   erneut erforderlich.
6. Die [Rückleseprüfung](../../../src/experiments/canonical_search_candidate_research_execution_v1.py)
   verbindet die Rückgabe mit der Folgesuche. Sie prüft passende
   Vorschlags-IDs, Prioritäten, Budgetauswahl, Parameterregionen,
   Hypothesen und Offline-Aufträge anhand derselben Suchregeln.
   [Die Weiterleitung](../../../src/experiments/scheduled_learning_feedback_v1.py)
   übergibt eine belegte Forschungswahl ausschließlich an die
   Optimierung. Ohne Vorschlag bleiben beide Empfänger inaktiv.
   Die Methodenwahl durch Meta bleibt gesperrt.

## Alle zehn Fragen

| Frage | Beobachtung und Grenze |
|---|---|
| OOS-Überleben | Pro Familie müssen Walk-forward und rollierende OOS-Prüfung jeweils PASS oder FAIL liefern. Beide müssen zum Überleben bestehen. |
| Überanpassung | Wiederholte Überanpassung zählt verschiedene Experiment-IDs mit derselben vollständigen Parameterregion. |
| Falsch positive Ergebnisse | Ein bestandener kombinierter Trainings-, Validierungs- und Holdout-Test und mindestens ein gescheiterter OOS-Test bilden einen Indikator je Suchraum. Der kombinierte Test isoliert das Training nicht. |
| Robustheit und Abweichung | Je Test, Oberfläche, Metrikvertrag und Schwellenregel zählt pro Versuch, ob mindestens eine Abweichung die Schwelle verletzt. Diese Kreuztabelle ist kein Nachweis einer Erfolgsprognose. |
| Spätere Metrik | Gleicher Metrikname und gleiche Beobachtungsoberfläche, dann Vergleich der Vorzeichen. Null liefert keine Richtung. Eine Übereinstimmung misst weder Prognosefehler noch Nettogewinn. |
| Kostenmodell | Gebühr, Slippage und Funding getrennt je Modell, Einheit, Oberfläche und Metrikvertrag. Beobachtet über erwartet bedeutet Unterschätzung. Ein Spread ersetzt keine Gebühr. [F2](../../../src/experiments/f2_meta_cost_model_follow_up_v1.py) erlaubt explizit eine deskriptive Einzeldiagnose. |
| Regime | Wiederkehrende Fehler derselben Klasse im selben Regime zählen pro Experiment. Eine Verursachung durch das Regime bleibt offen. |
| Parameterstabilität | Nur gelieferte Werte unter der Grenze zählen als instabil. Der Familienbefund bestimmt keinen einzelnen langfristig instabilen Parameter. |
| Hypothesenart | Ein Fehlerbeleg oder ein gescheiterter vollständiger OOS-Vergleich liefert ein negatives Ergebnis. Fehlende Evidenz wird separat gezählt. Erst wiederholte negative Ergebnisse können die Priorität senken. |
| Forschungspfad | Die Zahl verschiedener Fehlerklassen dient als Näherung. Nur ein eindeutiger positiver Höchstwert führt zu einem Vorschlag. Formeller Informationsgewinn bleibt ungemessen. |

Ein modelliertes Paar mit geordnetem, endlichem Intervall einschließlich
Null kann eine Wiederholung auslösen. Der Beleg muss nach beiden
Messungen verfügbar sein. Im Dreitagesvergleich werden die Ergebnisse
beim Auslassen jeweils eines Tages geprüft. Im 400-Minuten-Fenster muss
der eindeutige Gewinner auch die gemeinsame Referenz schlagen. Die
ADA-Agenda ist ein getrennter Auswahlweg. Keiner dieser Belege erteilt
eine Freigabe. SL06 bleibt für Champion-Entscheidungen getrennt.
SL08, SL09 und SL10 übertragen keine Ausführungsrechte an SL11.

## Gegenproben am Empfänger

Die [Suche](../../../src/experiments/canonical_advanced_search_v1.py)
berücksichtigt Familie, Hypothesenart, Suchraum und Parameterregion.
Gleichlautende Regime-, Metrik-, Pfad- oder Kostenbezeichnungen
erhalten dadurch keine allgemeine Suchwirkung. Eindeutige Vorschläge
ändern die Priorität gemäß der vorhandenen Regel um +20, −20 oder +10.
Nach den Ausschlüssen entscheidet bei gleichem Wert die Hypothesen-ID.

| Versuch mit unverändertem Seed und Budget eins | Priorität 10/50 | Je andere Region | Wahl |
|---|---:|---:|---|
| Ohne Meta | 0 | 0 | 10/50 |
| Alle drei Vorschläge | −40 | −20 | 10/100 |
| Ohne Parameterregion | −20 | −20 | 10/50 |
| Ohne Hypothesenart | −20 | 0 | 10/100 |
| Ohne Regime | −40 | −20 | 10/100 |

Nur der Regionshinweis war für die geänderte Auswahl erforderlich.
Die [50 I27-Tests](../../../tests/experiments/test_meta_learning_i27_v1.py)
enthalten die Gegenproben sowie manipulierte, neu versiegelte Berichte.
Die [native Messung](../../../tests/experiments/test_canonical_native_research_measurements_v1.py)
verfolgt die andere Region über den Lieferanten zurück zu Meta.

Im [Fortsetzungstest](../../../tests/ops/test_scheduled_learning_continuation_v1.py)
gibt es genau einen beobachteten Spread-Fehler bei drei Vorversuchen.
Zwei weitere Ergebnisse bleiben mangels vollständiger OOS-Prüfung
offen. Vor I27 genügte dieser einzelne Fehler für den Vorschlag
`REPEATED_POOR_RESULTS`. Jetzt bleibt der Weg bei `UNKNOWN` und
gleicher Priorität. Die positive Weiterleitung einschließlich gesperrter
Methodenauswahl wird mit drei belegten Fehlschlägen separat geprüft.

## Archiv und Reproduktion

Der [lesende Prüfer](../../../scripts/ops/verify_meta_learning_i27_v1.py)
verknüpft die I26-Rekonstruktion mit den fixierten Schritten 12 und 23.
104 Kontrollen waren schon gespeichert, zehn wurden rekonstruiert.
Bei den 1.140 ursprünglichen Antworten fehlte 969-mal die Evidenz und
171-mal die erforderliche Stichprobe. Kein Befund war berechnet.
Die Prüfung verwendet die historischen GVEF-Urteile. Gegen den heutigen
Quellstand bleibt deren Neuauswertung durch
`EVALUATION_SOURCE_GENERATION_MISMATCH` gesperrt.

Die ältere Darstellung ohne Eingaben ist nur für neutrale Berichte
mit einem oder zwei Experimenten und Standardregel zugelassen.
[Der I23-Prüfer](../../../scripts/ops/verify_reality_gap_i23_v1.py)
bildet nach erneuter Berechnung die damaligen Zählfelder ausschließlich
im Speicher nach. [I26](../../../scripts/ops/verify_offline_research_loop_i26_v1.py)
vergleicht damit die vollständige historische Bindung. Alte Berichte
mit Vorschlägen müssen aus den Quellen neu aufgebaut werden. Die
Originale bleiben unverändert.

```sh
./scripts/pt -B -m scripts.ops.verify_meta_learning_i27_v1 "$ARCHIV"
./scripts/pt -B -m pytest -q tests/experiments/test_meta_learning_i27_v1.py
```

| Prüfgegenstand | SHA-256 |
|---|---|
| Schritt 23 | `8dd405f156d539b2fee8c4b1891e8e3e9b9d5c741251cb6743cdd2334528e88b` |
| I23 | `1e78c103f6b4e1b335b3013148e2b2030d7f1ca436dbecf7eb34dad65f1c1495` |
| I26 | `1d6d91333c8c6eafc889f94a9764b338b21ab01adf155be76d1520f7cbde004f` |
| Suchkontrollen | `3d22d919f88d50a989e928b1ae1225f45d2ccb5b4a60b0d57fb299d32dea1ecf` |
| I27 | `d2c2dc2cb4e11c2f82c1d121b862c4925a84d423dd6a6135fb7c79009b6dd941` |

Der bestehende Master-V2-Vergleich gegen `b2b590de6` bleibt wegen
`durable_state_v1.py` aus `a1c801252` offen. Der Schutzvergleich
gegen I26 erfasst vier Forschungsmodule und das Lernmanifest. Die
Betriebsrechte bleiben unverändert. [I28](CHAMPION_CHALLENGER_I22_V1.md)
prüft optional den Zusatznutzen der erweiterten Suche.
