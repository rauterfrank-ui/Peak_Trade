---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_EFFECT_RISK_I37_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I37 · Regimewechsel, Risikovetos und Robustheit einer späteren Paper-Wahl

Ausgangspunkt ist [I36](DOUBLE_PLAY_EFFECT_COSTS_I36_V1.md) auf
`4d93b0f2f`. Der [I37-Leser](../../../src/experiments/double_play_effect_risk_v1.py)
prüft, ob die gelieferten Markpreise die gemeldeten Wechsel tragen,
ob ein Veto den Vergleich wirklich anhält und welche zusätzliche
Risikobelastung aus der Entscheidung mit dem I34-Beleg entsteht.

## Ergebnis für die zwei synthetischen Pfade

Der bisherige Testfall prüft die Buchungen unter vorgegebenen
Ausstiegssignalen. Die vier gemeldeten Gegenbewegungen von jeweils 16
Preispunkten lassen sich aus den verfügbaren Markpreisen bei Distanz 15
in keinem Schritt reproduzieren. Seine lokale Differenz von +4,763 USD
bleibt als Kostenprobe erhalten. Für die Abdeckung mechanisch
nachvollziehbarer Entscheidungen liefert dieser Pfad null Paare.

Ein separater Test ändert die Mark- und Buchfolge der ersten drei
Folgefenster. Er lässt die erste Messung und die letzte Wahlfrage
unverändert. Die Referenz ergibt sich jeweils aus dem Reset am vorigen
Ausstieg und den bis zum neuen Ausstieg beobachteten Extremen.

| Schritt | Richtung vorher | Gegenbewegung im alten Fall | Referenz im zweiten Fall | Mark beim Ausstieg | Endmark | Gegenbewegung im zweiten Fall |
|---|---|---:|---:|---:|---:|---:|
| d1 | bear | 0 | 105 | 121 | 128 | 16 |
| d2 | bull | 0 | 128 | 112 | 112 | 16 |
| d3 | bear | 3 | 112 | 128 | 138 | 16 |
| d4 | bull | 0 | 138 | 122 | 115 | 16 |

Alle vier Wechsel im zweiten Fall sind unter den gelieferten Distanzen
konsistent. Genau bei d4 gibt es zwei Schätzungen und zwei bewertete
Wahlen. Die lokale Wirkung ist wieder +4,763 USD. Das Eigenkapital vor
d4 beträgt jetzt 57,957 statt 116,015 USD. Gleiche lokale Wirkung
bedeutet hier ein deutlich anderes Kontorisiko.

## Vom Markt bis zur Wirkung

1. `evaluate` berechnet die [I35-Gegenprobe](DOUBLE_PLAY_OUTCOME_EFFECT_I35_V1.md)
   und die I36-Kosten aus den Originaleingaben erneut. Die Bindung beider
   Berichte muss übereinstimmen. `follow` übernimmt die I36-Prüfung der
   Folgefenster und die automatische Wiederherstellung der abgeleiteten
   I34-Kopie ohne Owner-Eingriff. `verify` verlangt zusätzlich die
   ursprüngliche Prüfsumme des I37-Berichts und reproduziert alle Kontrollen.
2. Die [Marktklassifikation](../../../src/ops/feature_regime_pipeline_v1.py)
   erhält die zeitlich geordneten Mittelpunkte der besten Geld- und
   Briefkurse ab Eröffnung bis einschließlich des aktuellen Empfangs.
   Das ist eine Diagnose auf den gelieferten Büchern. Die Einstufung
   einer produktiven Kerzenfolge bleibt offen. Unklassifizierte Werte
   fehlen in der Gruppenrechnung und werden gesondert gezählt.
3. Für die mechanische Richtung gilt die Zuordnung der
   [Paper-Prüfung](DOUBLE_PLAY_REGIME_V1.md) aus `866f21c5f` und
   [I24](REGIME_EVALUATION_I24_V1.md) aus `41fbd1ebc`. Der Prüfpfad
   beginnt bei der in I34 ausgeführten Umkehr. Short liefert die
   bedingte Ausgangsrichtung bear, Long entsprechend bull. Der
   [Mechanikleser](../../../src/experiments/double_play_scope_probe_v1.py)
   aus `8cb0d983c` verwendet die tatsächlichen L8–L10-Funktionen.
   Der Markpreis aktualisiert das Extrem. Eine Gegenbewegung ab der
   Distanz schaltet die Richtung um und setzt die Referenz zurück.
   Die spätere Ausführung wird separat ausgewiesen.
4. Eine abweichende Gegenbewegung, ein fehlender Wechsel, eine nicht
   eindeutig gebundene frühere Auslösezeit oder ein Präzisionsverlust
   unterbricht die konsistente Folge. Ein späterer Gewinn heilt diese
   Lücke nicht. Die Herkunft der Distanz aus G17 und GGE, ein eigenständig
   belegter Startzustand und mögliche Auslöser zwischen den beobachteten
   Punkten bleiben offen. Zwischenmarken aktualisieren die Referenz.
   Für sie liegt keine eigene vollständige Folge von Distanzen vor.
5. [Schutzprüfung](../../../src/experiments/double_play_paper_pair_v1.py)
   und I37 prüfen Entscheidungskennung, alte und neue Kontraktmenge,
   Quelle, Kenntniszeit, Gültigkeit bis zum Fill und boolesche Antwort.
   I37 prüft beide Antworten auch bei einem frühen Stopp. Für jede
   erreichte Entscheidung wird in einer Kopie jeweils genau eine
   Zustimmung in eine Ablehnung geändert. In allen acht Gegenproben
   stoppte der I35-Verbraucher vor der betroffenen Prognose. Der frühere
   Verlauf blieb identisch. Eine vorliegende Ablehnung wird nie aufgehoben.
   Ein Veto für eine Alternative blockiert diesen gemeinsamen Versuch.
   Fehlende Tiefe, Kapitalblockade und spätere Schutzunterbrechung
   werden getrennt erfasst. Ob das Veto fachlich richtig war oder
   einen Schaden vermied, ist ohne unabhängige Referenz offen.
6. Beide Ausführungen beginnen beim selben Eigenkapital. Der
   [Abrechnungskern](../../../src/execution/paper/futures_accounting.py)
   liefert den offenen Gewinn oder Verlust und die Erhaltungsmargin.
   I37 prüft die Position nach dem simulierten Fill an jedem Mark bis
   zum gemeinsamen Ende. Der Bewertungsschluss auf der Kopie geht
   einmal in die Rechnung ein. Ein offener oder abgebrochener Vergleich
   erhält keine numerische Risikodifferenz.

## Stress und Reichweite

Der [Robustheitsvertrag](../../../src/experiments/canonical_robustness_suite_v1.py)
auf `b78a78e26` liefert die Werte für die beiden Einzelprüfungen.
Wie in [Schritt 16](DOUBLE_PLAY_ROBUSTNESS_V1.md) trifft ein isolierter
Gegenschock von 20 % jeweils die offene Position. Bei Long sinkt der
Markpreis, bei Short steigt er. Die Erhaltungsmargin wird am Schockpreis
neu berechnet. Die Schocks werden nicht kumuliert. Der lokale Drawdown
beginnt vor dem Fill und endet spätestens bei nichtpositivem Kapital.
Der Schwellenwert von 90 % gehört allein zur historischen Diagnose.

| d4 bei Endmark 115 | Effekt in USD | Kapital nach Schock beim Fill | Erhaltungsmargin | Fehlbetrag | Lokaler Risikotest für Drehen |
|---|---:|---:|---:|---:|---|
| Ziel −1 | +4,763 | 31,315 | 2,928 | 0 | PASS |
| Ziel −2 | +9,526 | 5,794 | 5,856 | 0,062 | FAIL |

Bei Ziel −2 verbleiben nach dem Fill 54,594 USD. Ein Mark von 146,4
belastet die zwei Short-Kontrakte um 48,8 USD. Die Alternative Schließen
ist flat. Die gemessene Risikodifferenz ist damit trotz positiver
Nettowirkung nachteilig. Diese Belastungsprobe erteilt kein reales Veto.

Die beiden mechanischen Richtungen erreichen im zweiten Fall je 50 %
und erfüllen damit die historische Mindestquote von 15 %. Die vier
Marktbeobachtungen sind alle `trending`. Im einzigen bewerteten Paar
kommt nur `bull` vor. Die Prüfungen der Marktstreuung und der Streuung
unter den Paaren bleiben daher `BLOCKED`. Weder die Gesamtsuite noch
ein unabhängiger Verbesserungsnachweis sind damit bestanden.

## Reproduktion

Die [65 Tests](../../../tests/ops/test_double_play_effect_risk_v1.py)
und 1.154 bestehende Tests bestanden. Ein zweiter Prozess reproduzierte
den Fall mit zwei Kontrakten ohne I34-Kopie und ohne Journaländerung.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_effect_risk_v1.py
./scripts/pt -B -m scripts.ops.verify_regime_evaluation_i24_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
```

Der I24-Archivleser reproduzierte für alle 57 Fälle die Suchvorgabe
`unstratified`. Berichtsprüfsumme
`17e62c85e0612383531c2aea1c9459ee8a2dfc76fc05d62014874fd841641099`.
Der [I32-Abgleich](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) bleibt
gebunden an `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`.
Die vier archivierten Läufe enthalten kein vorab registriertes
unabhängiges Vergleichspaar. Kein Dienststart, keine Änderung von
Risikolimits, Modellen, Handelsentscheidungen oder Berechtigungen.
