---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PATH_EFFICIENCY_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 33 · Kaufmans Wegeffizienz vor der Slotwahl

## Gegenstand am 17.12.2026

Abschnitt 09 des Blueprints, Zeilen 238–279, SHA-256
`f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
Der [Leser](../../../scripts/ops/prepare_double_play_path_efficiency_v1.py)
auf Basis 6d1b2baad verarbeitet die drei ursprünglichen Vorauswahlen.
Die 17 Gewinnschutzfälle aus [Schritt 32](DOUBLE_PLAY_MARKET_FLOW_V1.md)
sind eine andere Stichprobe. Eingänge sind die per SHA-256 gebundenen
generation.json und zugehörigen lokalen Aufnahmen unter
`~/.local/state/peak_trade/scheduled-test-slots-v1/inputs`.
Der folgende Aufruf liefert den versiegelten Bericht auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_path_efficiency_v1
```

| Tag | Serie | Quellrevision | Letzte Markminute je Instrument in MEZ | Austausch Top 20 | Andere Belegung Rang 1–5 | Gleichstände der Endpreise |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 14.12. | 49335646858 | 7bd503af7 | 17:31–17:34 | 1 | 4 | 10 |
| 15.12. | 49590594194 | 6fe834f15 | 17:34–17:37 | 0 | 2 | 18 |
| 16.12. | 8372691855028772 | e34039a59 | 01:45–01:47 | 1 | 0 | 18 |

Die Uhr bezeichnet den Kerzenbeginn. Eine Minute ist erst nach ihrem Ende
und Empfang verwertbar. Die gespeicherten Empfangszeiten bleiben pro
Instrument erhalten. Ein gemeinsames Marktzeitende begründet keine
gleichzeitige Kenntnis und keine damalige Ausführbarkeit.

## Reihenfolge und Bedeutung

1. Der Leser prüft die Manifeste der Universen, Ranglisten und anfänglichen
   Auswahlen für die Lanes 1, 2, 4 und 5 gegen die jeweiligen Revisionen.
   Je Serie werden 839 Markantworten und 839 Tickerantworten anhand ihrer
   Bytes, Identität, Abrufzeit und Verarbeitung geprüft. Der erneute Aufbau
   der Marktdaten und Merkmale muss den gespeicherten Inhalt ergeben.
   Die 60 Originalplätze und zwölf Verweise auf die erste Auswahl stimmen.
   Eine spätere Rotation oder tatsächliche Eröffnung folgt daraus nicht.
2. Die [Merkmalsberechnung](../../../src/ops/peak_trade_ranking_feature_production_v1/pure_compute_v1.py)
   verwendet 61 lückenlose finale Markschlüsse für 60 Logänderungen.
   Die Streuung teilt durch 60. Die relative Spanne teilt Maximum minus
   Minimum durch deren arithmetisches Mittel. Der
   [Rang](../../../src/ops/peak_trade_economic_ranking_runtime_v1/score_construction_v1.py)
   verwendet mittlere Plätze bei gleichen Rohwerten. Das Perzentil ist
   (Anzahl − Platz) / (Anzahl − 1). Die [Gewichtung](../../../src/ops/peak_trade_ranking_matrix_policy_v1.py)
   gibt beiden Perzentilen je die Hälfte. Dies rekonstruiert die bestehende
   normative Gleichgewichtung. Bei gleichem Gesamtwert entscheidet zuerst
   die native, dann die kanonische Kennung.
3. Der [Vergleich](../../../src/experiments/double_play_path_efficiency_v1.py)
   berechnet dieselbe Rangliste erneut bis zum frühesten letzten
   Minutenbeginn der Serie. Am 14. ersetzt SNXX den SHAZ-Swap, am 15.
   bleibt die Menge gleich, am 16. ersetzt RLS den NES-Kontrakt. Die
   ursprünglichen Endminuten am 16. verteilen sich auf 193, 328 und 318
   Instrumente. UP-USDT-SWAP bleibt auf Rang 2. Die Effizienz ändert
   sich von 0,230593 auf 0,339697. Die Rangänderungen entstehen allein
   durch die Uhr. Kaufman hat kein Gewicht im Bewegungsscore.
4. Der [Forschungskern](../../../src/research/cross_sectional_path_efficiency_continuation_v1_score_v1.py)
   und die [Vorabfestlegung](../../../src/research/cross_sectional_path_efficiency_continuation_v1_hypothesis_preregistration_v1.py)
   belegen 48 Änderungen und eine Kerze Versatz. Die ursprüngliche Wahl
   ist ab 9397d04a3 belegt. Ein wirtschaftliches Optimum für Minuten
   ist daraus nicht ableitbar. Für den Rangzeitpunkt t gehen die 49
   Schlüsse t−49 bis t−1 ein. Effizienz ist der Betrag der Summe der
   logarithmischen Änderungen geteilt durch die Summe ihrer Beträge.
   Richtung ist das Vorzeichen des exakten Endpreisvergleichs.
   Alle 46 Gleichstände am gemeinsamen Ende hatten numerische Restwerte.
   Nullweg und Gleichstand bleiben ohne verwertbaren Score. Der Rohwert
   bleibt prüfbar. Die historische Begrenzung auf lineare USDT-Perpetuals
   ohne Bitcoin erfüllt jeweils der Instrumentfilter für 550 Kennungen.
   Die Auswertung aller 839 ist ein eigener Transfer auf Minutenmarken.
5. Für den Fortsetzungstest wird die Uhr um 15 Minuten zurückgesetzt.
   Nur der frühere Verlauf darf den dritten Rang bestimmen. Die 20
   früheren Spitzenplätze werden nach Effizienz absteigend halbiert,
   bei Gleichheit nach kanonischer Kennung. Fehlt eine Richtung, sperrt
   der Leser die Gruppierung. Es gibt keinen Ersatz durch Platz 21.
   Nach Versiegelung der Gruppen erhält der Auswerter die nächsten 15
   vollständigen Minuten. Der Bruttoeffekt in Basispunkten ist die
   frühere Richtung mal 10000 mal Logarithmus des Verhältnisses von
   Schluss t+15 zu Schluss t. Gleichstand zählt als keine Fortsetzung.
   Die [Tests](../../../tests/ops/test_double_play_path_efficiency_v1.py)
   ändern unter anderem nur spätere Preise und prüfen die Gruppensiegel.

## Beobachtung

| Tag | Geradliniger · Fortsetzungen | Übrige · Fortsetzungen | Geradliniger · Mittel in bp | Übrige · Mittel in bp |
| --- | ---: | ---: | ---: | ---: |
| 14.12. | 6/10 | 6/10 | +32,79 | −9,19 |
| 15.12. | 2/10 | 3/10 | −89,55 | −38,70 |
| 16.12. | 1/10 | 6/10 | −75,71 | +26,11 |

Drei gemeinsame Marktzeitpunkte mit teilweise gleichem Basiswert tragen
keine unabhängige Bestätigung. Die später festgehaltene Instrumentmenge
bleibt rückblickend fixiert. Von den früheren Top 20 erfüllen jeweils
14, 13 und 12 den historischen Filter. Die spätere Bewegung ist ein
Markpreisvergleich vor der echten Auswahl. Gebühren, Markttiefe, Funding
und Slippage sind darin nicht bewertet. Weder eine feste Schwelle noch
eine Umkehrregel ist begründet. Keine Betriebsänderung oder Freigabe.

## Offener Testbefund

Die 16 neuen Tests bestehen. Im erweiterten Lauf bestehen 581 Prüfungen,
eine schlägt mit CSRHR_MUTATED fehl. Der
[Bestandstest](../../../tests/research/test_cross_sectional_path_efficiency_continuation_v1_score_and_selection_v1.py)
und der [Validator](../../../src/research/cross_sectional_path_efficiency_continuation_v1_strategy_implementation_binding_v1.py)
erwarten OPEN_BACKLOG. Der [Status der anderen Forschungshypothese](../../../config/research/cross_sectional_short_horizon_return_reversal_hypothesis_backlog_v1.json)
lautet LANE_CLOSED_NO_FURTHER_RESEARCH. Alle drei Dateien stimmen mit
9397d04a3 überein. Dieser Widerspruch bleibt offen. Eine erfolgreiche
Validierung der historischen Gesamtstrategie ist damit nicht belegt.
