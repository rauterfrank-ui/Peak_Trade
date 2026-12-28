# Stunde null 01c · Wiederaufnahme einer Zulassungskopie

Der Offline-Schreiber in `src/learning/stunde_null_recovery_v1.py` prüft die Übergabe an einer isolierten Kopie. Er ist in keinen Scheduler eingebunden. Er löst weder Forschung noch Buchungen, Training, Apply oder Handel aus. Er verändert den gemeinsamen Schreiber und seine übrigen Aufrufer nicht.

## Eingang und Reihenfolge

Ein privates Arbeitsverzeichnis mit dem Namen `stunde-null-01c` enthält genau die kopierten Originale `source.json` (Bytes der Zulassung) und `first-observed.json`. Keine Links und keine laufenden Sitzungsverzeichnisse verwenden. Pro Verzeichnis ist nur eine Herkunft zulässig. Der Aufrufer stellt das unabhängig gebundene Ergebnis aus 01b, dessen erwartete Prüfsumme und den Schlüssel einer offenen Forschungsfrage bereit. Das Register behält die in 00a gebundene Prüfsumme.

1. `recover` prüft die Pfadtrennung einschließlich N1 und Kill-Switch. Es nimmt die vorhandenen Sperrtypen in der Reihenfolge `.lock`, `.research.lock` und liest unter beiden Sperren die Eltern neu ein. Die ADMISSION-Antwort muss die exakten Zulassungsbytes belegen. Die erste fehlende Antwort muss REQUEST sein. Die Erstbeobachtung muss zur Zulassung passen.
2. Die bestehende unveränderliche Publikation schreibt zuerst `admitted.json`, dann `readback.json`, zuletzt `cursor.json`. Vor dem Fortschritt werden vorhandene Stufen auf Lücken und Konflikte geprüft. Der Schreiber bindet die Quittung an die Eltern und den Cursor an die Quittung. Er vergleicht die Bytes, synchronisiert Datei und Verzeichnisse bis zur Wurzel auch bei identischer Wiederholung und liest erneut. Ein Wiederholungsversuch ersetzt keine identische Datei.
3. Nur eine erfolgreiche Rückgabe nach erneuter Prüfung aller fünf Dateien bestätigt die Kopie. Fehler und Prozessverlust lassen die Bestätigung offen. Eine sichtbare Datei allein ist kein Fortschrittsbeleg. Ein fehlender Vorgänger bei vorhandenem Nachfolger, fehlende Eingaben, abweichende Bytes, fremde Dateien und unklare temporäre Reste führen zum Stopp. Es gibt keine automatische Bereinigung. Bei konkurrierendem Zugriff bleibt die Sperre des bisherigen Schreibers maßgeblich.

## Bedeutung

`COPY_READBACK` bescheinigt die lokale Rücklesung. `COPY_CONFIRMED` ist der Endstand dieses einen Kopiervorgangs. Die Identität hängt von der Frage, dem Bericht und den Ursprüngen ab. Die gesonderte Forschungsanfrage bleibt ausstehend. Die Prüfsumme eines Ergebnisses muss der Empfänger unabhängig binden. `project` übernimmt alle ursprünglichen Kausal- und Semantikketten und markiert ausschließlich Wege mit erstem Prüffall 01c. Der Bezug beschreibt den Prüfumfang. Er behauptet keine Wirkung an anderen Speichern.

Der Vertrag setzt kooperierende Schreiber, ein privates Verzeichnis und ein lokales Dateisystem mit den verwendeten Sperr-, Verknüpfungs- und Synchronisierungsoperationen voraus. Die Fehlerproben decken Prozessabbrüche und simulierte Speicherfehler ab. Sie liefern keine Garantie für Stromausfälle, externe Zustellung oder eine genau einmal ausgeführte Order. Kein neuer Laufzeitverbrauch und keine zusätzliche Betriebsbefugnis.
