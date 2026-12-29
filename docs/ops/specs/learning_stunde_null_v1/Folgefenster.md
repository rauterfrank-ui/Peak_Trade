# Stunde null 02c · Folgefenster vor einer Auswahl

`src/learning/stunde_null_readers_v1.py` beantwortet eine Planungsfrage für FA offline.
Ein Ergebnis trägt `authority=NONE`. Es gibt keinen Aufruf aus dem Host und keinen Writer.
Die Parameter kommen aus bereits geprüften Eltern und unabhängig festgelegten Hashes.
Ein Hash allein bestätigt weder Herkunft noch Verfügbarkeit.

## Welche Antwort darf wohin?

| Weg | Kausalkette | Semantik |
|---|---|---|
| FG-07-RANK | Auswahldigest → Instrument und Lane → Gültigkeitsfenster | Cap24 bindet eine Auswahl. Die zeitliche Möglichkeit belegt weder Gate-Quittung noch Fill. |
| FG-38-FA | Auftrag → Rolle und Sitzung → mögliche Folgesitzung | Unterschiedliche Läufe können denselben Markt enthalten. Eine neue Sitzung braucht ihre eigene Adresse. Slot 3 bleibt beim eigenen technischen Vertrag. |
| FG-40-FA | Geltungsbereich → Frist und Reserve → erster möglicher CORE-Leser | Eine Prognose, eine unabhängige Kontrolle und ein erneuter Handelsversuch haben unterschiedliche Empfänger. |
| FRAGE-E09 | abgeschlossene Beobachtung → Kenntnis und Speicherung → Vergleich vor der nächsten Entscheidung | Nur die passende Vorgeschichte kann Kandidat werden. Ein Kaltstart hat keine beobachtete Erfolgsquote. |

## CORE vor einer möglichen Beauftragung

1. Der Aufrufer rekonstruiert den Originalplan mit dem zuständigen Leser. `source` übernimmt nur
   die Vergleichsmerkmale. Maßgeblich ist der späteste Zeitpunkt von Kenntnis, Speicherung
   und Einfrieren. `prior` vergleicht historische Fälle gerichtet. Ablage, Platz, Oberfläche,
   beide Instrumentkennungen, Forschungsrevision, Produzent, Konfiguration, Strategie, Horizont,
   Ziel und Währung müssen passen. Gleiche Sitzung, wiederverwendete Fallbelege oder Kenntnis
   erst zur Folgeentscheidung schließen eine unabhängige Paarung aus.
2. `next_core` liest einen vorher gebundenen Kalender pro Elternplan und Ablage. Dessen
   Kenntnis darf weder vor der Verfügbarkeit des Elternplans noch nach dem Prüfstichtag liegen.
   Jede mögliche Sitzung hat eine eindeutige Pflicht, Laufnummer, Rolle und Leserrevision.
   Die Einträge sind vorgegebene Planungsdaten. Aus späteren Auswahlresultaten werden keine
   früheren Angebote abgeleitet.
3. Der mögliche Start muss nach dem Stichtag liegen. Alle Zeiten sind ganzzahlige UTC-Nanosekunden.
   `host_window` schneidet die vorgeschlagene Auswahlgültigkeit mit der offenen Annahmegrenze.
   Für die Shadow-Vorbereitung in 1 und 4 muss mehr als 90 Sekunden Annahmezeit bleiben.
   Die Auswahl muss die 90 Sekunden und in 4 zusätzlich die gesamte Dauer aus dem Journal
   abdecken. Für Paper 2 und 5 gilt hier nur der gemeinsame Zeitrahmen. Die eigenen
   Paper-Prüfungen bleiben erforderlich.
4. Der Schnitt mit dem angefragten Intervall und der ausdrücklich vorgegebenen inklusiven
   Frischegrenze ergibt das früheste mögliche Fenster. Fehlende Frische blockiert.
   Zeitgleiche Möglichkeiten bleiben nebeneinander erhalten. `WINDOW_ONLY` trifft keine
   Auswahl. Der Host muss die tatsächlichen Bedingungen bei der Übergabe erneut prüfen.

## Eigenständige Marktfrage

`observation` führt eine bestehende 01b-Frage mit dem ursprünglichen Zielvertrag und
einer bereits geprüften 02a-Rücklesung zusammen. Zwei finale Markstunden, Einheit,
Instrument, Datensatzgeneration, Auswahl und Wissenszeit bleiben gebunden.
Die Antwort kann ab Zielende bis einschließlich der vertraglichen Frist vorliegen.
Ein späterer Abruf darf die damalige rechtzeitige Kenntnis belegen.
Das Ergebnis enthält weder Sitzung noch Slot, Position oder Fill. Eine fehlende
Antwort bleibt bis zur Grenze offen und danach unbelegt. Kalibrierung, OLS,
Schutzwirkung und produktive Anwendung benötigen eigene Nachweise.

`project` verknüpft den lokal versiegelten Bericht mit den vier Erstbezügen.
Der übrige Wegbestand behält seine eigenen Kausal- und Semantikketten.
Keine Änderung an N1, Dynamic Scope, Kill-Switch, Scheduler oder Betriebsfreigaben.
