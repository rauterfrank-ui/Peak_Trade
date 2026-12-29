# Stunde null 06a · Prognose und Messung im Shadow-Archiv

`src/learning/stunde_null_forecast_v1.py` prüft bestehende Belege der Shadow-Slots 1 und 4 offline. Alle Ergebnisse tragen `authority=NONE`. Die Schnittstelle hat keinen Auftrag zum Starten, Registrieren, Trainieren oder Handeln. Der vorhandene Forecast-Owner bleibt für das Fixieren vor dem Versand zuständig. Die Prüfung verlangt dessen bereits vorhandenen Beleg.

## Vom Versand zur Messung

1. `forecast(base, run, slot, dispatch)` prüft den eingefrorenen Marktauftrag, Link und Plan gegen die Versandquittung. Auswahl, Sitzung, Instrumentpaar, Revision, Preisfamilie, Einheit und Generation bleiben gebunden. Der frühere Marktkontext wird mit dem damaligen Informationsstand rekonstruiert. Die Schätzung muss vor dem Zielbeginn versiegelt und versandt sein. Beim Kaltstart dient der vorherige einstündige Logreturn als Fortschreibung. Ein vorhandener Modellverweis erfordert den zugehörigen Provider-Beleg.
2. `measure(base, case, prior, forecast_pin=…, admission_pin=…, as_of=…)` benötigt die extern festgehaltenen Prüfsummen von Prognosepaket und Zulassung. Das Original aus first-observed, admitted und outcome bindet DDO-Entscheidung, Auswahl, Manifest, Abbildung, Rohseiten und Abrufprotokoll. T ist die auf volle UTC-Stunde aufgerundete Entscheidungszeit. Zwei aufeinanderfolgende finale Markstunden schließen bei T+1h und T+2h. Gemessen wird **ln(Schluss 2 / Schluss 1)** über eine Stunde. Der vorzeichenbehaftete Fehler ist Ist minus Prognose. Dieser dimensionslose Preisvergleich belegt weder Fill noch Kontogewinn oder Verbrauch durch die Entscheidung.
3. Vor der letzten erforderlichen Archivantwort und vor der ursprünglichen Kenntniszeit bleibt die Messung gesperrt. Eine spätere Wiederholung verwendet den ursprünglichen Kenntniszeitpunkt zur Altersprüfung. Die Generation des alten Replays wird ausschließlich für den Vergleich auf die revisionsgebundene Generation abgebildet. Der restliche Auftrag, sämtliche Quellquittungen und die Messwerte müssen übereinstimmen.
4. Slot 1 erwartet Entwicklung, Slot 4 Validierung. Zwei fehlende Rollen bleiben sichtbar unregistriert. Eine unvollständige oder widersprechende Registrierung sperrt. Die Prüfung nimmt keine Nachmeldung vor.
5. `readback(store, report, report_pin=…, ack_pin=…)` liest separat die gespeicherten Eingaben, Originalevidenz und Kalibrierungsquittung. Auftrag, eingefrorene Prognose, Beobachtung, Ergebnisreferenz, Kalibrierung und Fehler müssen zum Messpaket passen. Fehlende Dateien bleiben fehlend. Die Kontrollrechnung von Schritt 2 allein belegt keine Speicherung.

## Geltungsbereich

`project(raw, report, report_pin=…)` prüft das vollständige Wegeregister und bindet nur Erstbezüge 06a an die fünf Nachweisgruppen. Die Prüfsummen verlangen unabhängig gesicherte Bezugswerte. Sie authentifizieren keine Börsenquelle. Die Prüfung läuft außerhalb von N1, ohne weitere Preisabfrage oder Wartebedingung für den Richtungswechsel. Kill-Switch, Kapitalbindung, Paper-Pfade und Live-Sperre bleiben unverändert.

`tests/learning/test_stunde_null_forecast_v1.py` trennt beide Rollen, frühe und verspätete Zugriffe, widersprüchliche Eltern, abweichende Einheiten, Generationen und Prüfsummen sowie die Speicherung im isolierten Testverzeichnis. Eine kontrollierte Quittung ersetzt keine historische Quittung.
