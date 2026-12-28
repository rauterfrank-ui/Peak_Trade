# Stunde null 02a · Rücklesung von Marktbelegen

Der Offline-Leser prüft die Belege einer historischen Erstprüfung in Paper 2 oder 5 und getrennt davon die spätere Messung eines eingefrorenen Marktziels in Shadow 1 oder 4. Die unabhängige Bestandsaufnahme liefert Sitzung, gebundenes Instrument, Prüfsummen der Quittungen und des Ergebnisses sowie die bereits geprüfte Frage und Antwort aus 01b. Die Prüfsummen dürfen bei der Auswertung nicht aus den zu prüfenden Daten neu festgelegt werden.

| Eingang | Kausalkette | Bedeutung beim Leser |
|---|---|---|
| Mark | Rohbytes → GET-Quittung und Entscheidungskennung → gebundener Kontrakt → Mark-Uhr | markPx in Kurswährung. Die Zeit des Mark-Ereignisses muss mit dem Paper-Ergebnis übereinstimmen. |
| Index | index-tickers → eigene Indexkennung und Frische → Preisprovenienz | idxPx ist die Referenz des Basiswerts. Dieser Prüfpfad fordert den separat dokumentierten Index. Ein anderer Indexbezug fällt außerhalb dieser Stichprobe. |
| Ticker | ticker → Instrument und Kontraktfaktor → Volumenabgleich | vol24h zählt Kontrakte. last bleibt ein gesonderter Diagnosewert ohne belegte Richtungswirkung. |
| Buch | books → Preisraster und Mengeneinheit → beste Kurse und Summe je Seite → beide Seitenprüfungen | Ein Buch mit zwei Seiten. Keine Aussage über Fill, Slippage oder eine zweite Beobachtung. |
| O4 | Eingefrorene Frage → gebundene Auswahl → Originalminuten → zwei finale Stunden → Messungsdigest und erste belegte Kenntnis | Logreturn auf Mark-Schlüssen. Zielschluss, letzte Seite und Kenntnis sind getrennt. Eine frühere Auswertung erhält keine vorgezogene Antwort. |

Der Papierpfad prüft die historischen Quittungen mit dem bestehenden Paper-Leser. Die Abfrageparameter werden lokal rekonstruiert. Es wird keine neue Abfrage versandt. Die gemeinsame Preisprüfung braucht beide Preisquellen. Ticker und Buch bleiben unabhängig davon prüfbar. Die Prüfung deckt weder sämtliche Paper-Gates noch ein vollständiges Ranking ab.

Die Projektion bindet ausschließlich den Erstbezug 02a an den extern vorgegebenen Prüfhash. Der Nachweis ist eine Offline-Prüfung mit authority NONE. Keine neue Uhr, Schreibbefugnis, Freigabe, Schaltbedingung oder Wartezeit für N1. Keine Aktivierung.
