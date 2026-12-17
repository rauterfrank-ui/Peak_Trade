---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_INDIVIDUAL_ECONOMICS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Individueller Einstieg und Gewinnschutz · isolierter Ersatzversuch

Basis 6d1267a89. Das [Vergleichsmodul](../../../src/experiments/double_play_individual_economics_v1.py)
hat keinen Dienstanschluss. Es schreibt weder Buchungen noch Modelle.
Der historische Replay und der betriebliche Gewinnschutz bleiben unverändert.

## Einstieg aus bestätigtem Leerstand

1. Der Aufrufer muss den erwarteten Digest unabhängig aus der freigegebenen
   Datenquelle beziehen. Die Herkunft und Vollständigkeit des Zeitverlaufs
   sowie die Zuordnung zum Entwicklungsslot sind vorgelagerte Prüfungen.
   Der Leser verknüpft Kartenprüfung, Auswahl, Budget, Buch, Mark, Menge,
   Handelsrichtung, Kontrakt, Währung und Zeitpunkt. Ausschließlich
   Entwicklung mit Shadow 1 oder Paper 2. Die Lane ist ein eigenes Feld.
   Keine Umkehr, keine Schätzung aus dem anderen Modus.
2. Haltedauer in Sekunden ist der Median der Zeitspannen zwischen Eröffnung
   und Schließung derselben Art, strikt vor der Entscheidung bestätigt.
   Der Median reduziert den Einfluss einzelner langer Episoden. Eine
   Episode allein erlaubt keine Prüfung der Streuung. Die Regel enthält
   keine angenommene Haltedauer. Unter einer Minute fehlt die Auflösung.
   Zwischen Minutenrastern müssen beide benachbarten Fenster die Prüfung
   tragen. Kein Weg über Funding oder Verfall hinweg.
3. Der [Kartenleser](../../../src/experiments/slot_entry_economics_v1.py)
   berechnet je Fenster die mittlere gerichtete Markrendite als Bruttoschätzung.
   Schlechtester Schritt, zusammenhängende Gegenbewegung und Rückgang vom
   Hoch werden einzeln mit der aktuellen relativen Distanz verglichen.
   Die drei Quoten sind die jeweiligen Anteile unter der Distanz.
   Es gibt keine pauschale Bruttorendite und keine festgesetzten Erfolgsquoten.
   Ein- und Ausstiegskosten folgen Buchstufen und dem jeweiligen Kostenmodell.
   Das Ausstiegsbuch ist eine Momentaufnahme. Der Liquidationspuffer ist
   ein Stresswert aus dem verfügbaren Kapital, Kosten, Distanzverlust und
   erforderlichem Erhaltungskapital geteilt durch den Nominalwert.
4. Vom Netto jedes vollständigen Fensters wird für die Robustheitsprobe
   das beste Fenster aus der Summe entfernt. Bleibt der Mittelwert des
   Rests nicht positiv oder fehlt eine weitere Beobachtung, ist der Befund
   unklar. Null ist der wirtschaftliche Gleichstand. Dieses Verfahren
   prüft die Abhängigkeit von einem Einzelgewinn. Es liefert keine
   statistische Sicherheit. Ein belastbarer Einzelvergleich bleibt mit
   AWAIT_INDEPENDENT_TEST auf eine unabhängige Prüfung angewiesen.
   Die historischen Größen sind keine kalibrierte Signalprognose.

## Gewinnschutz bei offener Position

Der Verbraucher prüft die Originalentscheidung und den erwarteten Beleg der
Beobachtung. Nur auf der Kopie wird das frühere Gewinnschutzsignal neutralisiert.
Unabhängige Ausstiege und Reduktionen haben Vorrang. Die Kopie darf keine
Gegenposition anlegen. Im verbleibenden Haltefall verarbeitet
[31a](../../../src/experiments/double_play_profit_guard_v1.py) den nachgewiesenen,
positiven ausführbaren Schließerlös nach Kosten, aktuelle Distanz in Geld
und Gegenbewegung in D. Die aufrufende Stelle muss zuvor Buch, Stop,
Liquidität, Gebühren, Funding und Episode wie in 31a prüfen.

Je früherer Episode derselben Bindung und Seite zählt der ähnlichste
Punkt nach Gegenbewegung und Nettogewinn in D. Der bestätigte Mehrerlös
des Haltens gegenüber sofortigem Schließen wird über die damalige und
heutige Geldgröße von D umgerechnet. Nur wenn der mittlere Haltemehrwert
auch ohne die für Schließen günstigste Episode negativ ist, löst die
Kopie Gewinnschutz aus. Unbekannte oder widersprüchliche Ergebnisse
begründen keinen neuen Ausstieg. Die historische Regel mit festem
Preisabstand liefert keinen Schwellenwert für diese Entscheidung.

## Reproduktion und Grenzen

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_individual_economics_v1 "$A"/Schritt-31a-Einzelbelege-*.json.gz
```

Der [Archivleser](../../../scripts/ops/prepare_double_play_individual_economics_v1.py)
prüft 31a und den Originalbezug aus 08. Der Bestätigungsdigest bindet eine
Sitzung. Episode, Fill-ID, Entscheidung, Zeit und Nettozahlung unterscheiden
die einzelnen Abschlüsse. Die Folgezahlung wird erst nach der Prognose
zugelassen. UP liefert fünf geeignete Punkte aus zwei bestätigten Episoden
und kein erstes Schutzsignal. BTW liefert 2 072 Punkte aus 32 bestätigten
Episoden. Bei 17 ersten Signalen war Schließen zehnmal günstiger und
siebenmal ungünstiger. Diese wiederholte Auswertung derselben Daten kann
die unabhängige Bestätigung nicht ersetzen. Der Archivleser wiederholt
die Prognosen. Die abweichende Politik prüft die [Testsuite](../../../tests/ops/test_double_play_individual_economics_v1.py)
mit isolierten Eingaben. Für eine erste reale Haltedauerschätzung fehlen
zugelassene Verlaufspakete. Für eine Umkehr fehlen getrennte Ausstiegs-
und Anschlussentscheidungen mit eigener Kapitalabstimmung.
