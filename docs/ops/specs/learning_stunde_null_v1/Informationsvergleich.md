# Stunde null 06c · Getrennte Prüfung von Informationsfamilien und Markalter

`src/learning/stunde_null_information_v1.py` liest offline gespeicherte Originale und rechnet kontrollierte Vergleiche im Speicher. Es schreibt weder Modelle noch Lernzustände, verschickt keine Fragen und hat keine Betriebsbefugnis. Die bestehenden Owner für Kontextzulassung, Zielbindung, Rollen, lineare Regression, Altersstudie und B5 bleiben maßgeblich.

## Zeitpunkt und Vergleichsgruppe

`coverage(base, prior, forecast_pin=…)` benötigt die unabhängig gesicherte Prüfsumme des Forecastpakets aus 06a. Der Leser bindet gespeicherten Auftrag, Kontext und Ziel und rekonstruiert die zum Forecastzeitpunkt zugelassenen Fakten. Er prüft B0 bis B5 ohne späteres Ergebnis. Ein vorhandener Kontext kann für eine einzelne Stufe zu wenige Familien enthalten.

`compare(base, comparison, comparison_pin=…, anchor=…)` erwartet den vorliegenden B0/B1-Beleg aus Phase 22 und den vorab bestimmten Anker. Fehlende Paare bleiben im Befund. Ein numerischer Vergleich setzt dieselben deklarierten, zeitlich getrennten Originalziele voraus. Die ursprünglichen Zeit- und Einheitenbindungen, die einzelnen Kalibrierungsquittungen, die Rollen beider Markstunden und der Merkmalsinhalt müssen passen. Frühere Fälle müssen Entwicklung und die späteren Fälle getrennte Validierung sein. Ein künftiges Label darf keinen früheren Fit beeinflussen.

Der Prüfer reproduziert die B0- und B1-Koeffizienten und die Fehler beider Arme aus dem ursprünglichen Beleg. Anschließend nutzt er dieselbe Rechenfunktion auf demselben Split für je ein zusätzliches materialisiertes Merkmal. Die Auswahl für B2 bis B4 ist eine lokale Forschungsfrage. Sie legt keine neuen produktiven Standardmerkmale fest.

| Stufe | Geprüfte Eingabe |
|---|---|
| B0 | Markpreis in der Einheit des Zielvertrags und vorzeichenbehafteter Handelsfluss in der Quotierungswährung |
| B1 | Zusätzlich `signed_return_volume_pressure` als OHLCV-Näherung |
| B2 | Zusätzlich `basis_log_mark_over_index` aus zeitgleichen Mark- und Indexfakten |
| B3 | Zusätzlich `relative_return_1bar` als Differenz der einminütigen Logreturns zum gebundenen anderen Instrument |
| B4 | Zusätzlich `volatility_estimate` aus den letzten 60 finalen einminütigen Mark-Logreturns |
| B5 | Echte Tiefe anstelle der Näherung. Die bestehende Freigabeprüfung stellt B5 zurück. Bei geändertem Zulassungsstand ist eine neue Prüfung erforderlich. |

Der Beitrag ist RMSE der unmittelbaren Vorstufe minus RMSE der aktuellen Stufe auf denselben späteren Logreturns. Ein positiver Wert bedeutet geringeren Fehler in dieser Stichprobe. Fehlt ein benötigter Wert, bleibt der Beitrag offen. Numerisch gesperrte Fits bleiben gesperrt. Weder Nullersatz noch stilles Auslassen einzelner Paare ist erlaubt.

## Unabhängige Altersfrage

`age(record, history, study_pin=…, history_pin=…)` prüft gebundene, zeitlich geordnete Studienbelege. Der Zeitabstand reicht vom Markereignis bis zur Verfügbarkeit des Entscheidungseingangs. Die Entwicklung aus Shadow 1 vergleicht eine Gesamtquote und eine altersabhängige Wahrscheinlichkeit. Shadow 4 nutzt seine eigene spätere binäre Richtungsbewertung. Seine Daten verändern die Schätzregel nicht. Beide Brier-Fehler verwenden dasselbe Ziel. Fehlende Richtung, fehlende Altersstreuung und eine bei Laufanlage noch nicht verfügbare Schätzung tragen keinen numerischen Vorteil.

`project` verknüpft ausschließlich Erstbezüge 06c mit den Nachweisgruppen. Prognosefehler, Verteilungskalibrierung, tatsächliche Verwendung in CORE und Handelswirkung bleiben getrennt. Es gibt keinen Aufruf aus N1 und keine zusätzliche Preisprüfung, Wartebedingung oder Ausnahme beim Kill-Switch. Die isolierten Fälle stehen in `tests/learning/test_stunde_null_information_v1.py`.
