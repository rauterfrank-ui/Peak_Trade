# Stunde null 02b · Rang, Auswahl und Bindung

Der Leser in `src/learning/stunde_null_ranking_v1.py` verarbeitet übergebene Belege offline.
Er hat weder Schreibzugriff auf die Owner über eine Aktionsschnittstelle noch einen Aufruf aus
Host, Scheduler oder N1. Alle Ergebnisbelege tragen `authority=NONE`.
Prüfsummen müssen aus der vorher festgelegten Belegliste stammen. Ein selbst erzeugter Hash
beweist keine Herkunft. Die historischen Rohantworten und die Liste verbleiben im lokalen S4-Bericht.

| Weg | Kausalkette | Semantik und Grenze |
|---|---|---|
| Cap21 → B05 | Aufrufer rekonstruiert das Universum und die Merkmalsdatei aus den Aufnahmebelegen. Der Leser gleicht die zugelassenen IDs mit den Markreihen ab. | Native und kanonische Identität gehören zur selben Revision. Der PT1M-Anfang plus 60 Sekunden muss vor oder bei Empfang liegen. Nur finale, durchgehende 61 Schlüsse im Fenster. |
| B05 → Cap22 | Der ursprüngliche Produzent rekonstruiert den Snapshot. Die Gegenprüfung berechnet pro Instrument die Streuung von 60 Logrenditen und die Spanne relativ zur Mitte der Extreme. Beide relativen Rangwerte gehen gleichgewichtet ein. | Dimensionslose Werte im zugelassenen Querschnitt. Weder absolute Mindestbewegung noch garantierte Liquidität. Tickerseiten sind ein eigener Befund. Ein zweiter Vergleich zur gemeinsamen Endminute bleibt separat und verändert keinen Rang. |
| Cap22 → Cap23 | Fünf verschiedene Ziele, geordnete Plätze, Auswahldigests und Auswahlzeit gegen das Ende der Erhebung prüfen. | Ereigniszeit und Kenntniszeit getrennt halten. Die Daten müssen bei Auswahl vorliegen. Daraus folgt keine neue Altersregel. |
| Cap23 → Cap24 | Auf 1/4 Shadow und 2/5 Paper die jeweilige Lane und bei Übergabe das Zeitfenster prüfen. Nur die beiden Paper-Wege können hier einen positiven Gate-Beleg vorlegen. Platz 3 dient in dieser Stichprobe allein der Topologie. | Auswahl, Dispatch, instrumentgebundene Annahme und Fill sind vier verschiedene Aussagen. Kein Schluss auf andere Betriebsarten. |
| Buch → Zählung | Bereits geprüfte 02a-Tiefenbelege nach Sitzung, Instrument und Buchereignis vergleichen. | Ein wiederholter Abruf desselben Belegs liefert eine Beobachtung. Widersprechende Inhalte derselben Epoche sperren die Zählung. |
| Nominierung → Close | Originalprüfung mit Episode, bisheriger Bindung und neuem Vergleich wiederholen. Die Hülle des simulierten Ausstiegs identifiziert den Anschluss. | Die vorhandene Wartefrist betrifft den Instrumentersatz. Weder Freigabe des Platzes noch neuer Einstieg durch das Close-Signal. |
| Abgleich → Nachfolger | Am selben Close die Originalquittung nach Reconciliation und den Abschluss aller fünf Consumer ohne Recovery zurücklesen. Vier Bindungen bleiben erhalten. | Nur der reservierte Kandidat darf den Platz übernehmen. Der Test verlangt für ihn zwei eigene Bestätigungen. Unklarer Zustand gibt keine Ersatzbefugnis. |
| Register → S4 | Fünf versiegelte Generationen an die Wegliste binden. | Nur Erstfall 02b erhält den Gruppenverweis. Jede Wegzeile behält ihre eigene Kausal- und Semantikkette. Ein Verweis ist kein Betriebsnachweis. |

Die simulierte Rotation und historische Auswahlgenerationen sind getrennte Nachweise.
Ein schneller Wechsel Long/Short am selben Instrument folgt weiter dem bestehenden N1-Pfad.
Dieser Leser führt dort keine zusätzliche Preisprüfung, Wartezeit oder Kill-Switch-Regel ein.
Alle acht Außenringe behalten ihre jeweiligen Grenzen. Keine neue Lernfreigabe und kein Live-Zugriff.
