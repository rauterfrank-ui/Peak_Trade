---
docs_token: DOCS_TOKEN_SLOT_SIGNAL_HORIZON_PLAN_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Messplan für Haltedauer und Zusatznutzen einer Gegenposition

Entwicklungsdiagnose vom 16.12.2026 auf Ausgangsstand
`efa34e7ac912793277434d2b5089c13995ef8646`. Beide historischen Sitzungen
sind bereits bekannt. Es gibt keinen unangetasteten Prüfzeitraum. Diese
Festlegung geht der neuen Berechnung voraus. Sie ist keine unabhängige
Registrierung oder Freigabe. Der Auswerter bindet die Bytes dieses Plans,
der Auswertung und der Eingaben vor der ersten Messung. Ein anderer Plan
oder anderer Code erzeugt eine andere Kennung.

## Fragestellung

Ist eine neue Gegenposition am tatsächlich verfügbaren Buchungspaket nach
Kosten besser als ausschließliches Glattstellen? Die Hypothese ist, dass
die Dauer bis zum nächsten gegengerichteten Scope-Signal und die Information
über Spread und Gegenbewegung bei dieser Unterscheidung helfen. Nur das
Neuöffnen wird im Einzelvergleich variiert. Der bestehende Ausstieg bleibt
unverändert. Neue Erstpositionen, andere Instrumente, Shadow und nicht
gebuchte Impulse werden nicht als gleichartige Trainingsfälle verwendet.
Der Empfänger ist ausschließlich die lokale Auswertung.

## Zeit und Daten

* Originale aus den beiden Paper-Sitzungen in Schritt 09 und der dazugehörigen
  Lernweg-B-Projektion über den bestehenden Double-Play-Leser prüfen. Keine
  Verbindung von Sitzungen, Instrumenten oder Währungen. Fallidentität über
  Sitzung, Entscheidung, alte Episode und Quellen. Im Rückblick rekonstruierte
  Größen gesondert kennzeichnen. Ergebnisse aus späteren Lernbelegen sind
  niemals Prognoseeingaben.
* Bekannte Eingaben vor dem Fill sind aktuelles Buch, Mark, alte Menge,
  vorgeschlagene Zielmenge, Scope-Gegenbewegung und Distanz. Messbeginn für
  die spätere Haltedauer ist der simulierte Fill. Der Zeitpunkt der ersten
  L10-Auslösung dient separat zur Zerlegung der Wartezeit. Nur abgeschlossene
  frühere Gegenpositionen derselben Richtung mit Bestätigung strikt vor dem
  aktuellen Paket sind für die Dauerschätzung zulässig.
* H ist der Median der Zeit vom Fill bis zum nächsten L10-Markereignis.
  Er minimiert absolute Zeitfehler und ist weniger empfindlich für einzelne
  lange Phasen. Der Median der tatsächlichen Zeiten bis zum nächsten Fill
  wird separat gegen die echte Haltedauer geprüft. So verlängern verzögerte
  Ausführungen nicht die gemessene Lebensdauer des Signals. Vergleich jeweils
  mit dem Median beider Richtungen derselben Sitzung auf denselben Fällen.
  Keine Ersatzdauer beim Kaltstart. Offene Positionen nur mit beobachteter
  Untergrenze führen. Kein zeitgesteuerter Ausstieg.

## Bewertung vor der Ausführung und Messung danach

* An jedem Buchungspaket vor Kenntnis des eigenen Ergebnisses die Schätzung
  festhalten. Frühere dynamische Fenster nur bei bereits bekanntem Endbuch
  strikt vor dem Paket verwenden. Überlappungen können Abhängigkeiten erzeugen.
  Zusätzlich eine chronologische Teilmenge ohne Überschneidung der bewerteten
  Fenster ausweisen. Keine Annahme statistischer Unabhängigkeit.
* Grundmodell je Richtung und Sitzung. Anteil positiver, negativer und exakt
  neutraler Zusatzbeiträge sowie mittlerer Gewinn und Verlust relativ zum
  jeweiligen neuen Mark-Nominal. Nullfälle zählen im Nenner. Erwartungswert
  auf das aktuelle Nominal skalieren. Einzelwerte und beobachtete Spannweite
  offenlegen. Als Varianten ausschließlich Spread, ausschließlich CM/D und
  beide zusammen prüfen. Gruppe je Merkmal über dem bisherigen Mittel oder
  höchstens gleich, entsprechend der bisherigen Double-Play-Diagnose. Keine
  rückwirkende Anpassung. Keine Schätzung ohne passende Fälle.
* Positive Nettoerwartung bedeutet im Einzelvergleich Neuöffnen, sonst nur
  Schließen. Null ist der Gleichstand der beiden Alternativen. Fehlende
  Prognose bleibt ohne Wahl. Kein Eingriff in Schutz, D, Mengen oder Budget.
* Erstes Buch ab Fill + H gemäß bestehender Fenstermessung. Die historischen
  fünf Sekunden zulässige Verspätung sind eine Messkonvention aus
  `scheduled_double_play_v1.MAX_LAG`. Sie beeinflussen keine Haltedauer.
  Fehlende Tiefe, Verspätung, Ende, unklare Fälligkeit und fehlende Historie
  getrennt ausweisen. Ausführbare Buchstufen und Modellgebühren verwenden.
  Vier Alternativen am gleichen Endbuch abrechnen. H steht in den Formeln
  unten für die Dauer, das Halten wird ausgeschrieben.
* Ausstiegsbeitrag = Schließen − Halten. Zusatzbeitrag = Drehen − Schließen.
  Beide zusammen ergeben Drehen − Halten. Drehen − gebuchter Verlauf sowie
  Zwischenwechsel und Schutzwarnungen separat prüfen. Spätere Änderungen
  des Handelsverlaufs nicht als simulierten Kontopfad fortschreiben.
* Zeitfehler als mittleren absoluten Fehler in Sekunden ausgeben. Richtige
  Markrichtung, positiver Zusatzbeitrag, Brier-Fehler für strikt positiven
  Zusatzbeitrag, mittlere Prognose gegen Trefferanteil, Abdeckung, entgangene
  Gewinne und vermiedene Verluste getrennt ausweisen. Vergleich der vier
  Modelle auf der gemeinsamen messbaren Teilmenge. Keine Wahl eines Siegers
  anhand dieser Daten. Keine Mindestfallzahl, Freigabeschwelle, garantierte
  Unsicherheit, Promotion oder Lernspeicheränderung.
