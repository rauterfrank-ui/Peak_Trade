# Prüfbelege und Abnahme des Fragenkatalogs

[Arbeitsweise](README.md) · [157 Einträge](Katalog.md) · [Originalfragen](Originalfragen.md) · [Nachweise und Abnahme](Pruefung.md)

## Belegarten und Ausgangsstand

Die Referenz ist der [Quellstand nach PR 7844](https://github.com/rauterfrank-ui/Peak_Trade/commit/e236dc8151968c890986bf6cc6b086937dda0e54). Die Quellenverweise im Katalog bleiben an diese Revision gebunden. Die historischen Prüffälle aus S4 sind in diesem Anhang zusammengefasst. Die Originaldaten der lokalen Untersuchung sind nicht Teil des Repositories.

<a id="plan"></a>

## Fall, Ziel und frühester Zeitpunkt

Plan bezeichnet die [zehn Abnahmepunkte C1 bis C10](Originalfragen.md#abnahmeplan-vom-26-dezember-2026). BL bezeichnet die Anforderung aus dem Entwurf vom 25. Dezember, den Unterschied von Rohsignal, Auftrag, Buchung, gespeichertem Lernbeitrag und seiner späteren Verwendung nachzuweisen. Das erfordert eine Gegenprobe mit demselben damaligen Informationsstand. C2 und C4 trennen die Wirkung auf die Ausführung vom Lesen geänderter Parameter.

<a id="vor"></a>

## Öffentlicher Vorbefund

Die ursprüngliche Zuweisung bestimmt den Kontrakt. Der [Leser](../../../../src/ops/slot3_public_mark_v1.py) prüft den öffentlichen Markpreis. Mark und Index haben getrennte Uhren. Die [Vorprüfung](../../../../scripts/ops/slot3_prelearning_v1.py) bindet das erste zulässige Buch, die Empfangsbelege und die Kenntniszeit an denselben Lauf. Die frühere Demo-Auswertung hat einen eigenen Auftrag. Der öffentliche Befund kann vor A vorliegen, ohne dass eine Demo-Buchung existiert.

Die Varianten stammen aus sieben kontrollierten Offline-Gegenproben mit der Mindestkaufmenge. Die Auswahl der beiden Fragewerte ist ein konkreter erster Anwendungsfall aus S4. Weitere Fragen stehen im Katalog.

| Buch oder Befund | Volle Spanne in bp | Frage |
|---|---:|---|
| Unauffällig | 5,97 | Menge und Tiefe |
| Breit | 89,55 | Spread |
| Genau auf der Grenze | 25,00 | Menge und Tiefe |
| Hohe modellierte Slippage | 5,90 | Menge und Tiefe |
| 110 Kontrakte gefordert, je Seite 105 verfügbar | 5,97 | Menge und Tiefe |
| Hoher Anteil am Tagesvolumen | 5,97 | Menge und Tiefe |
| Breit und zu wenig Tiefe | 89,55 | Spread |

Die Markreferenz der Paper-Rechnung und der Mark aus dem WebSocket können abweichen. Vor der Auswertung einer Slippage-Frage ist die Referenz zu binden. Die [Lesertests](../../../../tests/ops/test_slot3_public_mark_v1.py) und [Übergabetests](../../../../tests/ops/test_slot3_prelearning_v1.py) prüfen getrennte Schritte.

<a id="wirkung"></a>

## Erwartung, Beobachtung und Ausführung

Der historische BTC-Demofall vom 26. Dezember betraf eine manuelle Auswahl auf Rang 87 und zwei Fills einer Order. Die Gebührenbuchung war negativ. Für den Vergleich mit einer Kostenquote ist der Nenner ebenso wichtig wie das Vorzeichen. Der Beleg liefert keine spätere Messung eines neu ausgewählten Instruments.

In 21 synthetischen Kontrollen der sieben Dimensionen von SL07 lagen Soll und Toleranz bei 0,5 und 0,125. Der Grenzfall 0,625 blieb zulässig. 0,25 und 0,75 überschritten den Betrag der Toleranz. Bei den getrennt aufgerufenen Empfängern konnte SL11 die Abweichung auswerten und SL12 eine passende Variante zurückstellen. Das sind Testwerte. Der [Vergleich](../../../../src/experiments/canonical_reality_gap_store_v1.py) und die [Meta-Auswertung](../../../../src/experiments/canonical_meta_learning_v1.py) ersetzen keine Prüfung der Herkunft am konkreten Aufrufer.

<a id="fenster"></a>

## Zeitfenster und Rückgabe

Die [Auswertung](../../../../src/experiments/scheduled_research_evaluation_v1.py) prüft bei festen Parametern Training gegen nachfolgende Validierung und danach Validierung gegen den zurückgehaltenen Abschlusstest. Die [Folgeentscheidung](../../../../src/experiments/scheduled_research_decision_v1.py) trennt fehlende Messungen, Ablehnungen und eine unabhängige Shadow-Antwort. Die frühere Überprüfung umfasste 164 Offline-Tests an den folgenden Modulen. Der Umfang dieser Tests belegt keine vollständige Abnahme des Katalogs.

| Testmodul | Bestanden | Themen im Katalog |
|---|---:|---|
| [test_offline_learning_returns_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_offline_learning_returns_v1.py) | 16 | [T06](Katalog.md#t06) · [R08](Katalog.md#r08) · [Z06](Katalog.md#z06) |
| [test_offline_trial_feedback_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_offline_trial_feedback_v1.py) | 11 | [Z07](Katalog.md#z07) · [Z08](Katalog.md#z08) · [Z09](Katalog.md#z09) |
| [test_review_slot3_scope_for_learning_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_review_slot3_scope_for_learning_v1.py) | 9 | [T01](Katalog.md#t01) · [T02](Katalog.md#t02) · [T03](Katalog.md#t03) · [T04](Katalog.md#t04) · [T05](Katalog.md#t05) |
| [test_scheduled_core_learning_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_scheduled_core_learning_v1.py) | 27 | [E04](Katalog.md#e04) · [K01](Katalog.md#k01) · [K03](Katalog.md#k03) |
| [test_scheduled_learning_continuation_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_scheduled_learning_continuation_v1.py) | 15 | [K12](Katalog.md#k12) · [K13](Katalog.md#k13) · [Z01](Katalog.md#z01) |
| [test_scheduled_research_decision_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_scheduled_research_decision_v1.py) | 24 | [R05](Katalog.md#r05) · [R08](Katalog.md#r08) |
| [test_scheduled_shadow_feedback_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_scheduled_shadow_feedback_v1.py) | 14 | [S02](Katalog.md#s02) · [S07](Katalog.md#s07) · [S08](Katalog.md#s08) · [S09](Katalog.md#s09) · [S10](Katalog.md#s10) |
| [test_scheduled_spread_gap_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/ops/test_scheduled_spread_gap_v1.py) | 9 | [G08](Katalog.md#g08) |
| [test_canonical_meta_learning_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/experiments/test_canonical_meta_learning_v1.py) | 27 | [H01](Katalog.md#h01) · [H02](Katalog.md#h02) · [H04](Katalog.md#h04) · [H05](Katalog.md#h05) · [H06](Katalog.md#h06) · [H10](Katalog.md#h10) |
| [test_canonical_reality_gap_store_v1](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/tests/experiments/test_canonical_reality_gap_store_v1.py) | 12 | [G01](Katalog.md#g01) · [G07](Katalog.md#g07) |

## Abnahme vor einer Erweiterung

- [ ] Ein vollständiger und ein unvollständiger Fall sind derselben Quelle und der jeweils damaligen Instrumentwahl zugeordnet.
- [ ] Die Daten standen rechtzeitig zur Verfügung. Ein später bekanntes Ziel verändert keine frühere Auswahl.
- [ ] Die Gegenprobe variiert genau die untersuchte Ursache. Kontrollwert, Einheit, Richtung und Messgrenze sind reproduzierbar.
- [ ] Der Empfänger liest die richtige Frage und Antwort wieder. Doppelte und widersprüchliche Zustellungen sind geprüft.
- [ ] Die nächste Entscheidung ist mit ihrer Referenz verglichen. Auch ein unverändertes oder schlechteres Ergebnis ist ausgewiesen.
- [ ] Die Untersuchung weist jede noch fehlende Wirkung aus und bewahrt die Trennung von Forschung, Prüfung, persönlicher Freigabe und Ausführung.
