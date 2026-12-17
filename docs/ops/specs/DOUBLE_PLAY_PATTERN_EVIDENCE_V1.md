---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PATTERN_EVIDENCE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 35 · Kerzenmuster und Verlässlichkeit

## Messauftrag und Datenstand am 17.12.2026

Abschnitt 05 des Blueprints sowie Zeilen 820–821, SHA-256
`f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
Der [Leser](../../../scripts/ops/prepare_double_play_pattern_evidence_v1.py)
bindet das Archiv aus [34](DOUBLE_PLAY_EHLERS_V1.md) über SHA-256,
reproduziert es auf 31332e6b8 und prüft erneut die Rohpakete. Die
[Entscheidung zu Evidence Layer v0](../decisions/BAYESIAN_EVIDENCE_LAYER_V0_DECISION.md)
begrenzt die Wirkung auf einen lokalen Beobachtungsbericht für Schleife C.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_pattern_evidence_v1 "$ARCHIV"
```

Drei getrennte Sitzungen liefern 191, 224 und 219 Handelsminuten.
Die 88 Buchungen bleiben für die Kostenprüfung erhalten. Für die
Richtungsprüfung zählt je Sitzung und letzter finaler Minute nur die
erste Anfrage. Spätere Pakete dürfen keine Lücke der früheren Anfrage
auffüllen. Gleiche Minuten müssen in allen sieben Kerzenfeldern
übereinstimmen. Der früheste verfügbare Buchungsindex steht je Minute
im Bericht. Keine neuen Marktabfragen, keine nachträgliche Slotwahl.

## Zielgrößen und zeitlicher Ablauf

- Das Hauptfenster von fünf finalen Handelskerzen sowie die getrennten
  Kontrollen drei und acht stammen aus Schritt 35. Die Richtung reicht
  von der ersten Eröffnung bis zum letzten Schluss. Bei Gleichstand gibt
  es keine Richtung. Die nächste finale Minute liefert gegenüber dem
  letzten Schluss Fortsetzung bei gleichem Vorzeichen, Gegenbewegung bei
  entgegengesetztem und Seitwärtsverlauf bei exakt gleichem Preis.
  Das ist eine gewählte kurze Messdauer. Die nächste Minute hat bei der
  Buchung oft bereits begonnen. Dieser Schlussvergleich ist kein Fill.
- Ein früherer Nachbar muss einschließlich seiner Folgeminute vor Beginn
  der Anfrage enden. Jede Auswahl verwendet nur eine Sitzung, dieselbe
  Ausgangsrichtung und untereinander disjunkte Folgen samt Ergebnis.
  Nach Distanz und dann jüngstem Ende werden Kandidaten aufgenommen.
  Die Häufigkeitskontrolle verwendet alle so verfügbaren Folgen in
  zeitlich absteigender Reihenfolge. Für Ähnlichkeit zählt die abgerundete
  Quadratwurzel der disjunkten Fallzahl. Diese Versuchsregel lässt die
  Nachbarzahl mit der Historie wachsen. Sie ist keine Zulassungsschwelle.
  Gespeichert sind Kandidatenzahl, disjunkte Zahl, verwendete Indizes
  und Distanzen. Die Fallzahl bei gleichen Gewichten ersetzt keinen
  Unabhängigkeitsnachweis. Wiederverwendung über Anfragen wird ausgewiesen.
- Für die wirtschaftliche Frage wird die vorgeschlagene Seite einzeln
  vom Buchungspunkt bis zum nächsten gebuchten Wechsel gerechnet. Ein
  eigener Einstieg und Abbau über die archivierten Buchstufen verbrauchen
  die Originalmenge. Kontraktgröße, historische Tickrundung und Gebühr
  bleiben wie in 34. Funding zählt bei Fälligkeit. Die Differenz von
  Brutto-Markbewegung und Nettoertrag enthält Ausführung, Gebühren und
  Funding. Positive Kosten belasten den Ertrag. Bezugsgröße in Basispunkten
  ist die absolute Menge mal Einheit mal Einstiegsmark. Die Zeit bis
  zum nächsten Wechsel ist variabel. Die isolierten Intervalle lassen
  sich wegen gemeinsamer Buchseiten nicht zu einem Konto addieren.
- Frühere Geldergebnisse müssen vor dem neuen Zeitpunkt bekannt sein,
  einschließlich einer gegebenenfalls später beobachteten Funding-Abrechnung.
  Ihr Ende muss vor dem Anfragefenster liegen. Die Kontrollen verwenden
  dieselbe Positionsseite, zusätzlich dasselbe Aktivitätsregime, darin
  ähnliche Kerzenform oder alternativ den nächsten Spread. Berichtet
  werden positive und negative Größen getrennt, durchschnittlicher
  Nettoeffekt, mittlere und höchste Kosten und die Unsicherheit der
  Trefferquote. Fehlende Gruppen bleiben leer.

## Einzelverfahren und Annahmen

Der [Rechenkern](../../../src/experiments/double_play_pattern_evidence_v1.py)
vergleicht jedes Merkmal einzeln. Alle Schätzungen sind Forschungsannahmen.

1. Form ist die z-normalisierte Folge aus Eröffnung, Hoch, Tief und Schluss
   mit Populationsstreuung. Bewegung ist separat der Betrag des Logarithmus
   von Endpreis durch Anfangspreis mal 10000. Konstante Folgen erhalten
   keine erfundene normierte Distanz.
2. Ein einseitiger Kalman-Filter schätzt ein lokales Preisniveau. Eine
   gleichverteilte Rundungsabweichung über einen Tick liefert die
   Messvarianz Tick²/12. Start sind erster Schluss und Messvarianz.
   Prozessvarianz ist zunächst Tick², danach das Mittel der bereits
   vergangenen quadrierten Preisänderungen. Die standardisierte Innovation
   dient als Merkmal. Rekorde im Betrag markieren mögliche Ausreißer.
   Weitere Marktstörungen sind in dieser Messvarianz nicht modelliert.
3. [Bayesian Blocks](https://arxiv.org/abs/1207.5578) segmentiert die
   Kontraktzahl je Minute als Aktivitätsmaß. Anzahl einzelner Trades und
   Kaufdruck fehlen. Die Poisson-Näherung maximiert je Präfix die Summe
   von K log(K/Dauer), mit null bei K gleich null. Pro Block wird log(2)
   abgezogen. Diese gewählte geometrische Vorannahme halbiert das relative
   Gewicht pro zusätzlichem Block. Bündelung von Kontrakten kann die Zahl
   der Wechsel überzeichnen. Die letzte Rate wird mit der vorangehenden
   Gesamtrate verglichen. Ohne Vorblock bleibt das Regime separat.
4. [Online-Wechselpunkterkennung](https://arxiv.org/abs/0710.3742)
   aktualisiert die Verteilung der Lauflänge anhand fallender, gleicher
   und steigender Schlüsse. Jede Klasse startet mit Gewicht eins.
   Vor dem nächsten Wert beträgt die angenommene Neustartchance 1/(r+2)
   bei bisheriger Dauer r. Das ist eine abnehmende Modellannahme ohne
   fest vorgegebene Regimedauer. Erwartete Dauer in Minuten und
   Neustartwahrscheinlichkeit bilden gemeinsam ein Distanzmerkmal.
5. Das [Matrix Profile](https://www.cs.ucr.edu/~eamonn/MatrixProfile.html)
   enthält für jedes Fenster den nächsten zulässigen früheren Nachbarn
   über euklidische Distanz der z-normalisierten Schlüsse. Rekorddistanzen
   kennzeichnen ungewöhnliche Formen. Für die Richtungsprognose erfolgt
   zusätzlich der Richtungsabgleich. Eine eigene Variante ergänzt die
   z-normalisierte Kontraktzahl. Ein vollständiger Minutenverlauf von
   Spread und Handelsdruck fehlt. Der Buchspread ist nur an den
   Buchungszeitpunkten belegt.
6. Drei Klassen mit je einem Startgewicht ergeben (Treffer + 1)/(n + 3).
   Die davon getrennte binäre Beta(1,1)-Rechnung ergibt bei drei Erfolgen
   unter fünf Fällen 4/7. Die Varianz ist ab/((a+b)²(a+b+1)) mit a und b
   als aktualisierten Gewichten. Ohne Fälle bleibt die Schätzung offen.
   Alle acht Richtungsmodelle starten gleichgewichtet. Nur bei vollständigen
   Prognosen aktualisiert die später beobachtete Klasse die Gewichte über
   ihre jeweilige logarithmische Vorhersagewahrscheinlichkeit. Das
   gewichtete Mittel wird vor dem nächsten Ausgang versiegelt. Die
   Modelle teilen Eingaben und sind keine unabhängigen Bestätigungen.
   Die Gewichte bleiben im jeweiligen Archivlauf.

## Vergleich und Befund für Schleife C

Mittlerer quadratischer Fehler für Fortsetzung. Kleinere Werte sind besser.
Jede Spalte vergleicht Häufigkeit und Mischung auf denselben Fällen.

| Instrument | 5 Kerzen · Fälle | Häufigkeit / Mischung | 3 Kerzen | 8 Kerzen |
| --- | ---: | ---: | ---: | ---: |
| UP | 9 | 0,46029 / 0,35420 | 0,36427 / 0,29367 | 0,28925 / 0,28585 |
| BTW Future | 42 | 0,26820 / 0,25473 | 0,28482 / 0,24834 | 0,31023 / 0,26295 |
| BTW Swap | 26 | 0,26887 / 0,27132 | 0,20786 / 0,21619 | 0,21759 / 0,21780 |

Für fünf Kerzen ergeben sich 77 messbare Fälle. Nach Ausschluss
überlappender Anfragen samt Folgeminute bleiben chronologisch 6, 15 und
13. Bei UP wurden im Mittel 35,0 Prozent Fortsetzung geschätzt und
66,7 Prozent beobachtet. Der Brier-Fehler der späteren Hälfte steigt dort
um 0,19858. Bei BTW Future sinkt er um 0,02653, beim Swap steigt er um
0,01996. Bei ungerader Fallzahl bleibt die mittlere Beobachtung für diesen
Driftvergleich außen vor. Die Serie ist zu klein für einen Stabilitätsbeleg.

85 isolierte Intervalle sind abgeschlossen. Drei letzte Positionen bleiben
offen. Auf gemeinsam verfügbaren Fällen ergeben sich folgende Brier-Fehler
für positiven Nettoertrag bei fünf Kerzen.

| Instrument | Fälle | Häufigkeit | Beta nur Seite | Form im Regime | Spread im Regime |
| --- | ---: | ---: | ---: | ---: | ---: |
| UP | 4 | 0,00000 | 0,09896 | 0,27778 | 0,11111 |
| BTW Future | 39 | 0,25259 | 0,23607 | 0,27082 | 0,21224 |
| BTW Swap | 23 | 0,24174 | 0,22403 | 0,23943 | 0,23671 |

Die Musterprognose übertrifft die einfache Beta-Kontrolle in keiner der
drei Sitzungen. Der historische vereinfachte Versuch mit offenem
Nachfolger aus dem Blueprint hat einen anderen Endpunkt. Die
[Tests](../../../tests/ops/test_double_play_pattern_evidence_v1.py)
prüfen unter anderem die Unabhängigkeit früherer Prognosen von späteren
Preisen. Ein unabhängiger Test an neuen Daten fehlt. Keine Übernahme
in Handelsentscheidungen, Risikosteuerung oder automatisches Training.

## Lokale Prüfung

Alle 21 neuen Tests bestanden. In der erweiterten Auswahl bestanden
602 Tests. Der bestehende Ehlers-Test
`test_preconditions_and_deterministic_registration_digest` blieb offen.
Bei fehlendem `PEAK_TRADE_DATA_ARCHIVE_ROOT` konnte er den historischen
Beleg `accounting_reconciliation.json` nicht laden.
