# Stunde null 06b · Nachweis der Modellwirkung in Shadow

`src/learning/stunde_null_ols_v1.py` liest offline. Es trainiert, veröffentlicht und registriert nichts. Der vorhandene Owner behält die Auswahl und die Rechenregeln. Der Prüfer hat keine Bindung an einen laufenden Dienst und liefert `authority=NONE`.

## Registrierte Modellwahl

`inspect(base, prior, forecast_pin=…)` erwartet ein unabhängig gebundenes 06a-Prognosepaket. Es prüft Sitzung, Versandbezug, Plan, Auftrag und eingefrorenen Forecast. Für den Zielvertrag zählen beide Instrumentkennungen, Markt, Datensatzgeneration, Intervall, Preisfamilie, Horizont, Einheit und Frist. Die individuelle Startzeit gehört zum Fall. Verschiedene Verträge werden nie zu einer Population ergänzt.

- Die registrierte Version muss vor Laufanlage verfügbar sein. Bei Gleichstand an der Spitze scheitert die Auswahl. Eine erst zwischen Anlage und Prognose verfügbare Version kommt für diesen Lauf zu spät. Die gespeicherten Zeiten belegen die deklarierte Verfügbarkeit, keine externe Uhr oder tatsächliche Schreibsekunde.
- Die Wurzel verlangt mindestens sechs passende Shadow-1-Aufnahmen mit zwei registrierten Entwicklungsstunden je Fall. Die Prüfung bindet Modellbeleg, kumulative Elternkette, Originalprognose, Messung, Kalibrierung, Forschungsbeleg und Labelzeit je Stichprobe. Die letzte Messung eines Falls muss spätestens beim Kontext des nächsten bekannt sein. Sechs Fälle teilen sich in vier Trainingsfälle und zwei interne Prüffälle. Beide Gruppen gehören zur Entwicklung.
- Bei fehlender Version gilt `COLD_START`. Bei einem jüngsten Label älter als 48 Stunden am Prognosezeitpunkt gilt `STALE_MODEL`. Beide liefern nur die bestehende Fortschreibung. Bei `OLS_CONSUMED` müssen Kontextzeit und Prognosezeit gleich sein. Der finale Mark-Schluss in der gebundenen Preiseinheit, Achsenabschnitt, Faktor, gespeicherte Reststreuung und beide Providerwerte werden abgeglichen. Der Prüfer verwendet nur frühere Labels. Der Zielwert des laufenden Auftrags wird für diese Prüfung nicht gelesen.

## Getrennte Folgeprüfung

`compare(work, question_pin=…, effect_pin=…, ack_pin=…, as_of=…)` prüft eine bereits vor dem neuen Lauf fixierte Shadow-1-Frage `NEXT_O4_ERROR` und die dazu gespeicherte Shadow-4-Antwort eines anderen Laufs. Alle drei Prüfsummen müssen unabhängig gesichert sein. Dieser Pfad folgt der gebundenen Studie und deren Kindmodell. Er unterstellt keine Eintragung im Versionsregister der Versandprognose.

Der Prüfer verbindet die Rollen der früheren Stichproben mit ihrem Original und prüft das getrennte Kontrollziel. Das Elternmodell und sein unmittelbares Kind erhalten dieselben Merkmale. Der vorhandene Leser unterscheidet `NUMERIC_EFFECT` und `SAME_PREDICTION`. Mittelwert- und Streuungsänderung sind getrennt ausgewiesen. Nur bei frischer Referenz ist der Vorteil als Betrag des Elternfehlers minus Betrag des Kindfehlers auswertbar. Eine neue Modellkennung allein genügt nicht. Das Ergebnis belegt weder eine bessere Verteilung noch eine Handelswirkung oder ein Kontoergebnis.

## Grenzen

Die regulären Schreiber und Leser mit Schreibsperrdateien bleiben außerhalb der Prüfung. Der Prüfer verifiziert gespeicherte numerische Zustände und Kalibrierungen ohne Neufit. Der eigene Online-Pfad, der typisierte MI-Export, DDO, Paper, N1 und der Kill-Switch behalten ihre Zuständigkeiten. Keine zusätzliche Preisabfrage oder Wartebedingung im Wechselpfad. `project` verknüpft nur die Erstbezüge 06b des unveränderten Registers mit den fünf Nachweisgruppen. Die isolierten Fälle stehen in `tests/learning/test_stunde_null_ols_v1.py`.
