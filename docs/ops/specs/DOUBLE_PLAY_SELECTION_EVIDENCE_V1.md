---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_SELECTION_EVIDENCE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 36 · Auswahl, Rotation und Prognose

Stand 17.12.2026. Nur Beobachtung in Schleife C. Ausgewertet wurde
8372691855028772 auf e34039a59 mit dem [Archivleser](../../../scripts/ops/prepare_double_play_selection_evidence_v1.py)
und dem [Prüfkern](../../../src/experiments/double_play_selection_evidence_v1.py).

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_selection_evidence_v1 "$ARCHIV"
```

Der Leser erwartet die versiegelten Einzelbelege aus Schritt 03 neben
dem Prüfarchiv, die beiden Marktaufnahmen, die ursprünglichen Paper-Dateien,
das Empfängerjournal im Lesemodus und beide Shadow-Archive. Die Ausgabe
geht an stdout. Produktive Freigaben, Modellablage und Konten bleiben
unberührt. Die Einzelbelege enthalten historische lokale Pfade.

## Auswahl am 16. Dezember

Der [Rang aus Schritt 33](DOUBLE_PLAY_PATH_EFFICIENCY_V1.md) wird aus
61 bestätigten Mark-Schlüssen je Instrument zweimal pro Aufnahme berechnet.
Bewegungsscore und Rang stimmen je Instrument für die ursprüngliche Uhr
und das gemeinsame Minutenende mit Schritt 03 überein. Das früheste
letzte Minutenintervall beginnt um 00:45 bzw. 00:48 UTC. Ein gemeinsamer
Schluss synchronisiert weder den Eingang der Daten noch die Bücher.

| Größe | Erstaufnahme | Neuaufnahme vor Shadow 1 |
| --- | ---: | ---: |
| Instrumente | 839 | 839 |
| Abweichende Plätze durch gemeinsame Uhr | 684 | 682 |
| Verschiedene Tickerzeiten in Millisekunden | 803 | 804 |
| Fehlende Kursseiten bei Instrumenten | 5 | 5 |
| Beidseitige Mengenprobe USDT von 552 | 305 | 311 |
| Beidseitige Mengenprobe USD von 287 | 148 | 150 |

Die Mengenprobe überträgt die später belegten Eröffnungsbudgets auf
beide Aufnahmen. Das ist eine rückblickende Annahme. 25 USDC mal
1,001216 USDT je USDC ergeben 25,030400 USDT, mal 1 USD je USDC
ergeben sich 25 USD. Der Betrag stammt aus den beiden Paper-Eröffnungen.
Er ist keine neue Vorgabe und kein Shadow-Budget. Je Instrument wird
das Budget durch Markpreis und Basismenge pro Kontrakt geteilt und auf
Lose abgerundet. Die Probe prüft Minimum, sichtbare Menge und Gegenwert
zum jeweiligen besten Kurs auf beiden Seiten. Sie deckt Börsenmaximum,
Tiefe, Gebühren und absolute Zulassung nicht vollständig ab. Leere
Kursseiten bleiben unbekannt. Die erste gemeinsame Menge für IMX ist
327, die spätere Shadow-Buchung hat 343 Kontrakte.

Bei den echten Karten werden zusätzlich Markpreis, Börsenmaximum,
Kontraktwert, Multiplikator, Minimum, Los, beide Sperrlisten und die
Geld-Brief-Spanne in bp aus Einzelbelegen geprüft. Das verfügbare
USDC-Budget folgt der damaligen Kursumrechnung. Bei UP sind das
25,030400 / 1,001217 = 24,99997503038801778235886926.
Die beiden ersten Bücher liegen 49 ms auseinander. Ihre Karten wurden
erst danach berechnet. Die 891 verschiedenen Buchzeitpunkte liefern
keinen vollständigen gleichzeitigen Querschnitt. Alle 1.782 geprüften
Kapazitätsseiten tragen die historische Spread-Sperre. Bei DATA kommen
541 Slippage- und 124 Budgetgründe hinzu. Gründe können sich überlagern.
Der einzelne frühe UP-Befund beschreibt keine späteren Einstiege.

## Bindung, Rotation und wirtschaftlicher Vergleich

Die [Mitgliedschaft](../../../src/ops/mf_membership_selector_and_rotation_runtime_contract_v1.py)
nimmt die ersten 20 veröffentlichten Ränge als Eingang. Für die
Rekonstruktion beginnt die erste Liste leer. Bei der zweiten Aufnahme
ist eine vorherige Beobachtung belegt. Die bestehende Regel verlangt
für regulären Ersatz zwei Beobachtungen und einen Rang Vorsprung,
bei Wegfall entfällt die Wartebedingung. Die zweite Aufnahme betrifft
Shadow 1. Ihre Anwendung als zweite globale Beobachtung ist eine Probe.
In beiden Listen bleiben IMX Swap, UP Swap, UP Future, ZRX Swap und
DATA Future in dieser Reihenfolge. Die fünfte Belegung und die fehlende
Sitzung auf Platz drei sind getrennt zu betrachten.

Die Vollständigkeitsprüfung verlangt zeitgültige Karten desselben Budgets
für die ganze betrachtete Liste und mindestens zwei zugelassene Möglichkeiten.
An den beiden Auswahlzeitpunkten liegt keine solche Kartenserie vor.
Ohne belegte Gültigkeitsdauer wird keine frühere Karte verlängert.
Die Auswertung erfindet daher weder eine bessere Wahl noch einen Ersatz.
Auch ein Vergleich von Platz eins mit vier wäre bereits vorselektiert.

Vor einem angenommenen Wechsel prüft der Kern neue Mitgliedschaft,
Rückkehr, Wegfall, Zeit und die zum alten Instrument gehörende
[Positionsabstimmung](../../../src/ops/hard_facts_system_closure_v1/position_aware_rotation_v1.py).
Offene Position, ausstehende Verwahrung oder fehlender Abgleich sperren
den Vergleich. Eine erfolgreiche Prüfung erteilt keine Freigabe.
Die getrennte Folgerechnung benötigt zwei abgeschlossene, verschieden
belegte Pfade mit demselben Budget, Zeitraum und derselben Regel.
Vom Bruttoergebnis in USDC gehen Gebühren, Slippage, gezahltes Funding
und bei Rotation zusätzliche Wechselkosten ab. Ein negativer Fundingwert
ist eine Gutschrift. Die Funktion prüft zugelieferte Abrechnungen.
Für diese Serie fehlen die alternativen Pfade. Beide Effekte bleiben offen.

## Prognose und tatsächlicher Leser

[Host](../../../scripts/ops/scheduled_test_slots_v1/host.py) und
[Prognose](../../../scripts/ops/scheduled_shadow_forecast_v1.py)
enthalten seit 1b665ea83 eine Startreserve von **mehr als** 90 Sekunden
und 45 Sekunden Prozesslimit. Exakt 90 reichen nicht. Diese Werte sichern
den Startablauf. Eine wirtschaftliche Optimierung ist nicht belegt.
Der Abstand zwischen PREPARING und Versiegelung lag bei 2,43 bzw.
2,28 Sekunden. Das ist keine direkte Messung der Prozesslaufzeit.
Bei Dispatch blieben in beiden Fällen über 3.374 Sekunden.
Der Host legt die Prognosereferenz im Journal ab und prüft die
vorgegebene Auswahl erneut. Es gibt keinen Beleg für eine Verwendung
des Prognosewerts durch den Starter. Erst der nachgelagerte Vergleich
liest ihn für die Fehlermessung. Die spätere Ergänzung der Messplanung
in fa88ff370 gehört nicht zu den damaligen Prognosebelegen.

| UTC am 16.12. | Shadow 1 | Shadow 4 |
| --- | --- | --- |
| Instrument | IMX Swap | ZRX Swap |
| Erstauswahl | 00:49:03 | 00:49:03 |
| Prognose | 00:49:06,836929 | 00:49:06,703914 |
| Mark-Schlüsse in USDT | 0,06744 → 0,06685 | 0,06304 → 0,06232 |
| Fortschreibung ln(Schluss 2 / Schluss 1) | −0,0087870101 | −0,0114870440 |
| Gleicher Auswahlbeleg bei Buchung | nein | ja |

Die zwei abgeschlossenen Stunden beginnen am Vortag um 22 und 23 Uhr.
O4 beginnt um 01 Uhr und vergleicht die finalen Schlüsse um 02 und
03 Uhr. Die laufende Stunde um Mitternacht bleibt ausgespart. Der
Zielvertrag erlaubt 600 Sekunden Endalter. Beide Versionen und ihre
Eingaben sind über Plan, Job, Originalprognose und Journal gebunden.
Beide sind COLD_START. Bei Shadow 1 wurde um 00:51:54 IMX neu gebunden.
Der frühere Wert erklärt die Neuaufnahme ohne Lesebeleg ebenfalls nicht.
Beide Sitzungen endeten mit bestätigtem Abbruch. Es fehlt eine messbare
O4-Abrechnung. Kein Fehlerwert, Gewinn oder Trainingsbeispiel wird ergänzt.

## Getrennte Modellprobe

Der [OLS-Leser](../../../src/learning/market_intelligence_forecast_calibration_offline_stack_v1/market_ols_next_forecast_v1.py)
verwendet den finalen Mark-Schluss und einen Achsenabschnitt. Die
bestehende interne Prüfquote 0,25 führt bei sechs Fällen durch Rundung
von 4,5 auf vier Anpassungen und zwei spätere Prüfungen. Die Untergrenzen
sind Vertragswerte. Sie belegen keine statistische Belastbarkeit.
Kontextzeit und Prognosezeit müssen übereinstimmen. Bei mehr als
172.800 Sekunden seit dem jüngsten verfügbaren Label greift die
Fortschreibung. Die Rollenprüfung umfasst auch die Zielstunden der
Trainingshistorie. Überlappende oder verspätete Ergebnisse sind unzulässig.

Die [Tests](../../../tests/ops/test_double_play_selection_evidence_v1.py)
erzeugen isoliert sechs Shadow-1-Fälle, einen siebten zur Erweiterung
und einen achten in Shadow 4. Die Erweiterung wird im Test ausdrücklich
vorgenommen. Ein automatisches Nachtrainieren ist damit nicht bewiesen.
Der Leser prüft Ursprungsdaten, Koeffizienten, denselben Eingabewert,
Modellversion und den gespeicherten Wert des tatsächlichen Rechenwegs.
Absoluter Fehler ist der Betrag aus realisierter logarithmischer Rendite
minus Vorhersage, jeweils für Vorgänger, Nachfolger, Null und Fortschreibung.
Ein veralteter Vorgänger dient nur der rückblickenden Diagnose.
Die Testdaten sind kein unabhängiger Marktbeleg.
