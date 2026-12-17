---
docs_token: DOCS_TOKEN_FAILURE_MEMORY_I19_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I19 · Wie eine Ablehnung die nächste Suche beeinflusst

Auf [I18](EXPERIMENT_LINEAGE_I18_V1.md) mit 372ffb13e folgt Phase 3 des
[ursprünglichen Masterplans](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
(Zeilen 545–592). Der [ursprüngliche SL03-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL03-CANONICAL_FAILURE_MEMORY_V1.original.txt)
ordnet dem Fehlergedächtnis die Speicherung und Warnung zu. Über die
erneute Anfrage entscheidet die [OPT-Suche](../../../src/experiments/canonical_advanced_search_v1.py).
Die Prüfung betrifft die Offline-Forschung. Sie verändert weder
Handelsgrenzen noch die Zulassung von Instrumenten.

## Vom Versuch zur folgenden Entscheidung

1. **Vorherige Versuche.** Der [Versuchsbericht](../../../src/experiments/double_play_memory_report_v1.py)
   aus e90201c4a ordnet die Hypothese und frühere Ergebnisse zu.
   `prior_review` liest den zum Prüfzeitpunkt übergebenen Bestand.
   Jeder Versuch und jede Ablehnung muss zu diesem Zeitpunkt bekannt sein.
   Die Zeitprüfung aus 9f79479bd in Meta und Suche gilt jetzt sinngemäß
   auch für den direkten Forschungsablauf. Die gespeicherte Erstellungszeit
   belegt keine frühere, unabhängige Empfangszeit.
2. **Beurteilung.** Die [Robustheitsprüfung](../../../src/experiments/canonical_robustness_suite_v1.py)
   bildet fehlgeschlagene Einzelprüfungen ab. Fehlende Messungen und
   vertagte Entscheidungen bleiben getrennt. Der
   [Forschungslauf](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
   ergänzt fehlende Vergleichbarkeit und festgestellte Abweichung zur
   beobachteten Realität. Bei erneutem Lesen berechnet er die erwarteten
   Fehler aus den drei ursprünglichen Prüfergebnissen und vergleicht Inhalt,
   Anzahl und angegebene Speicherkennungen.
3. **Speicherung.** Der [Fehlerdatensatz](../../../src/experiments/canonical_failure_memory_v1.py)
   bindet den Versuch. Der [Speicher](../../../src/experiments/canonical_failure_memory_store_v1.py)
   behält jede unterschiedliche Beobachtung. Eine identische Wiederholung
   ist idempotent. Verlinkte Einträge und widersprüchliche Inhalte
   werden abgewiesen. Die [ergänzende Prüfung](../../../src/experiments/scheduled_research_evaluation_v1.py)
   liest ebenfalls das Original und nimmt nur zusätzlich fehlgeschlagene
   Prüfungen in ihren eigenen Speicher auf.
4. **Neue Suche.** Die [native Sitzung](../../../src/experiments/canonical_native_research_session_v1.py)
   liest die Fehler und die zugehörigen Versuche vor der Auswahl erneut.
   SL03 erkennt ein Duplikat und verlangt eine Begründung. Die Suche weist
   einen exakten Treffer ohne Wiederholungsgrund ausdrücklich ab. Ein
   breiterer Treffer kann den Kandidaten zurückstufen. Schon gemessene
   Kandidaten bleiben über das Messarchiv erkennbar. Eine begründete
   Wiederholung unterliegt weiter der Suchentscheidung und dem Budget.
5. **Rückmeldung.** Der Double-Play-Bericht trennt exakte Treffer von
   Hinweisen aus demselben Suchraum, derselben Region, Fehlerklasse
   und Strategiefamilie. Pro Familie und Prüfung zählt er unterschiedliche
   Versuche. Die Liste zeigt betroffene Versuche und erlaubt ohne
   unabhängige Vergleichsgruppe keine Aussage zur Ausfallwahrscheinlichkeit.
   Für die Prüfung eines Wiederholungsvorschlags sind Frage, Grund,
   neuer Beleg und gesonderter Budgetverweis erforderlich. Der Bericht
   prüft die Referenzen. Ihr Inhalt und eine Freigabe müssen weiterhin
   beim zuständigen Empfänger geprüft werden.

## Feldprüfung und behobene Ursachen

| Feld oder Verbindung | Bedeutung und Befund |
|---|---|
| Versuch und Daten | Die vollständige SL01-Identität bestimmt die Versuchskennung und bindet Datensatz, Code, Kosten und Kernlogik. |
| Belegverweis | Die Fassung aus 9397d04a3 verwendete in Teilen des Forschungslaufs die Identitätsprüfsumme anstelle der SL02-Inhaltsprüfsumme. Der neue Abgleich prüft genau einen passenden Versuchsverweis, den Inhalt, die Hypothese, den Fingerabdruck und die zeitliche Reihenfolge. |
| Hypothesenfingerabdruck | Identität, Frage, Parameterregion, Regime, Prüfregel und Vorgänger bestimmen die Wiedererkennung. Eine abweichende Region beim selben Fingerabdruck sperrt die Prüfung. Ein ähnlicher Suchraum allein erzeugt kein exaktes Duplikat. |
| Fehlerkennung | Die Kennung entsteht aus dem kanonischen Beobachtungsinhalt einschließlich UTC-Zeit. Die äußere Prüfsumme schließt die Kennung ein. Wiederholte Übergabe derselben Kennung konnte fälschlich wiederholte Instabilität erzeugen. Jede gültige Kennung zählt nun einmal. |
| Instabilität | Die vorhandene Regel verlangt mindestens zwei unterschiedliche, ausdrücklich als instabil gekennzeichnete Vorkommnisse zur exakt passenden Hypothese und Region. Das ist die Logik für eine wiederholte Beobachtung. Sie liefert keine Schätzung statistischer Unabhängigkeit. |
| Kostensensitivität | Prüfkennungen und Indikatoren im historischen Feld bezeichnen den Prüfgrund. Sie enthalten keine gemessenen Gebühren. Leere Felder lassen die Empfindlichkeit offen. |
| Zeit | Der 31. Februar wurde akzeptiert. Eine zukünftige Ablehnung konnte den direkten Forschungslauf beeinflussen. Gültige UTC-Kalenderzeit und Reihenfolge bis zur Nanosekunde sind jetzt erforderlich. |
| Begründung | Der Platzhalter `unknown` genügte bei erfolgreichem Folgelauf. Der Ablauf prüft die Begründung vor dem Schreiben und erhält einen gelieferten Grund auch bei erfolgreicher Wiederholung in den Metadaten. |

### Alle neun zulässigen Fehlerklassen

Der Ablehnungsgrund entspricht jeweils der Fehlerklasse. Die Zuordnung
stammt aus SL03. Die Tests tauschen für jede Klasse die Prüfung und den
Grund getrennt aus.

| Fehlerklasse | Zuständige Prüfung |
|---|---|
| REJECTED_DATA_QUALITY | DATA_QUALITY_GATE |
| REJECTED_REPRODUCIBILITY | REPRODUCIBILITY_GATE |
| REJECTED_OVERFIT | OVERFIT_GATE |
| REJECTED_COST_SENSITIVITY | COST_SENSITIVITY_GATE |
| REJECTED_TAIL_RISK | TAIL_RISK_GATE |
| REJECTED_REGIME_CONCENTRATION | REGIME_CONCENTRATION_GATE |
| REJECTED_COMPARABILITY | COMPARABILITY_GATE |
| REJECTED_REALITY_GAP | REALITY_GAP_GATE |
| REJECTED_POLICY | POLICY_GATE |

## Neun Einzelbefunde aus Paper 2 am 16.12.2026

Alle neun betreffen UP-USDT-SWAP und die damaligen gleitenden Durchschnitte
über 20 und 50 Perioden. Der halbe Spread in Basispunkten ist
10.000 × (Ask − Bid) ÷ (Ask + Bid). Der Modellwert von 5 Basispunkten
stammt aus 62253c50ef, die gesonderte absolute Toleranz von ebenfalls
5 Basispunkten aus ab25a5a8b9. Die [ursprüngliche Abweichungsprüfung](DOUBLE_PLAY_REALITY_GAP_V1.md)
verwarf die strikte Überschreitung der Toleranz. Beide historischen
Werte dienen ausschließlich der Rekonstruktion. Die Kennungen sind
gekürzt, die Zeiten in UTC und die Anzeigewerte auf sechs Stellen gerundet.

| SL03 | SL02 | Empfang | Folgesuche | Halber Spread in bp | Abweichung in bp |
|---|---|---|---|---:|---:|
| `86d5f4ebc6` | `b5549ad541` | 02:51:50.260594 | 02:51:50.319991 | 13,531800 | 8,531800 |
| `071cdea878` | `7990a9817e` | 02:52:31.894514 | 02:52:31.954387 | 13,513514 | 8,513514 |
| `1d2526157b` | `5e16a9bb34` | 02:53:16.419268 | 02:53:16.474251 | 13,531800 | 8,531800 |
| `843189cd12` | `26d5e02603` | 02:54:00.246494 | 02:54:00.306351 | 13,531800 | 8,531800 |
| `f674752bb2` | `776800ec9a` | 02:54:43.220019 | 02:54:43.282256 | 13,477089 | 8,477089 |
| `915434baf1` | `ab2352a6d8` | 02:56:09.094160 | 02:56:09.147790 | 13,458950 | 8,458950 |
| `8003061ddb` | `58fb01de8a` | 02:56:53.130532 | 02:56:53.187912 | 13,458950 | 8,458950 |
| `4a1a97a9f3` | `38e3de448e` | 02:57:37.302370 | 02:57:37.363160 | 13,458950 | 8,458950 |
| `e52cae77da` | `bb804f0366` | 02:58:20.852126 | 02:58:20.917876 | 13,458950 | 8,458950 |

Die neun Fingerabdrücke sind verschieden. Zu allen neun Fällen bleiben
Kostenempfindlichkeit und Instabilitätsindikatoren leer. Aus der Anzahl
der Ablehnungen folgt daher keine wiederholte Instabilität derselben
Hypothese. Die übrigen 48 Fälle betreffen einen weiteren UP-Fall und
47 BTW-Fälle aus Paper 5.

## Vier Berechnungen derselben Folgesuche

Der [Prüfer](../../../scripts/ops/verify_double_play_failures_i19_v1.py)
rekonstruiert zuerst I18 aus den Originalen. Je Fall vergleicht er
die gespeicherte Folgesuche vollständig mit der erneut berechneten
OPT-Ausgabe. Anschließend variiert er ausschließlich die beiden
Eingaben Fehlerbeleg und Abweichungsbericht. Die erste und zweite
Messung, der Suchraum, die Uhrzeit, der Startwert und das Budget
bleiben gleich. In diesem Bestand lagen keine Meta-Vorschläge vor.
Eine abweichende Ausgangslage sperrt die Auswertung.

| In der Suche enthalten | 20/50 ausdrücklich abgewiesen | 20/50 zurückgestuft | 20/50 bereits gemessen | Wahl von 30/50 |
|---|---:|---:|---:|---:|
| Original mit beiden Belegen | 9 | 0 | 48 | 57 |
| Nur Abweichungsbericht und Messarchiv | 0 | 9 | 48 | 57 |
| Nur Fehlerbeleg und Messarchiv | 9 | 0 | 48 | 57 |
| Messarchiv allein | 0 | 0 | 57 | 57 |

Damit erklärt der Fehlerbeleg in neun Fällen die ausdrückliche
Ablehnung einer unbegründeten Wiederholung. Das Messarchiv allein
reichte hier bereits aus, um dieselbe Folgemessung auszuwählen.
Die 228 Berechnungen sind vier Ansichten derselben 57 Anfragen.
Sie erzeugen keine neuen Versuche. Der wirtschaftliche Zusatznutzen
bleibt unbekannt. Die neun Ablehnungen liefern dem Forschungsprozess
Informationen über die Modellabweichung. Sie ändern weder den
Prognosewert eines Handelssignals noch den Gewinnschutz.

Für die vier geplanten Double-Play-Vergleiche standen 228 historische
Versuchseinträge zur Verfügung. Kein exakter Fingerabdruck traf zu.
Der frühere MA-Suchraum, die betroffenen Parameterregionen und
Strategiefamilien stimmen mit keinem dieser vier Pläne überein.
Die Pläne bleiben ungemessen.

## Wiederholung und Grenzen

```sh
./scripts/pt -B -m scripts.ops.verify_double_play_failures_i19_v1 "$ARCHIV"
```

Der lokale Prüfer benötigt die Originale und die Git-Historie von I18.
Die JSON-Ausgabe enthält in `body.cases` für jeden Lernexport die
betroffenen Versuche, Fehlerkennungen, historischen Treffer und
Vergleichsrechnungen. Die Inhaltsprüfsumme dieses Bestands lautet
`03696634f2da10e232bd97a74ce847af73e39bcaf71ecd65546fd71ef72d6b73`.

Bei 2.205 zusätzlichen Einzelprüfungen im Speicher scheiterten alle
2.043 Verknüpfungen mit einem jeweils anderen historischen Versuch,
72 falsche Prüfungen, 72 falsche Gründe, neun vorzeitige Verwendungen
und neun ausgetauschte Inhaltsprüfsummen. Eine doppelte Übergabe
jedes der neun Originale ergab jeweils genau einen Treffer.

Die [Speicher- und Ablauftests](../../../tests/experiments/test_failure_memory_i19_v1.py)
und [Suchvergleiche](../../../tests/ops/test_double_play_failures_i19_v1.py)
arbeiten mit isolierten Daten. Der ergänzende Speicher liegt auf
Ebene des Forschungsordners. Das zugehörige Experiment liegt darunter
im eigenen Verzeichnis des Lernexports. Vor dem ersten ergänzenden
Schreibzugriff müssen alle Versuche desselben Panels zu diesem
Export und zum gespeicherten SL02-Inhalt passen.

Ein isolierter SL04-Bericht ohne SL02-Original kann weiterhin nur die
Identitätsprüfsumme angeben. Ein solcher Verweis genügt dem Abgleich
mit einem gespeicherten Versuch nicht. Auch ältere falsch gebundene
Datensätze können dadurch beim erneuten Lesen scheitern. Die Prüfung
schreibt keine Historie um. Der Befund gilt für die untersuchten
Schnittstellen und den genannten Archivbestand. Eine Übernahme in
den laufenden Betrieb oder ein neues Training ist damit nicht verbunden.
