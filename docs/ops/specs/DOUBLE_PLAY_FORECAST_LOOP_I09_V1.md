---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FORECAST_LOOP_I09_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I09 · Wie die letzte bekannte Beobachtung die nächste Prognose verändert

Ausgangsstand 473717211. Die historische Schleife A ist bis zur simulierten Wahl
und zur späteren Messung nachvollziehbar. **Keine der 43 paarweisen Änderungen
erreichte den fortgeschriebenen Kandidaten.** Es gibt keinen Kontogewinn aus
dieser Gegenprobe und keinen unabhängigen Wirksamkeitsnachweis.

## Welche Informationen der Leser erhält

1. Der [Archivleser](../../../scripts/ops/prepare_double_play_forecast_loop_v1.py)
   bindet Plan 11 und die Vergleiche aus 13, die Prognosen aus 14, die
   Pfadentscheidungen aus 17, die Rückmeldungen aus 21 und die Folgeentscheidungen
   aus 27 an die bestätigten [I08-Belege](DOUBLE_PLAY_LEARNING_INTAKE_I08_V1.md).
   Die Zuordnung läuft über Sitzung, Ursprung, Entscheidung, Beleg und Fenster.
   Der Kostenleser rekonstruiert jeden Paper-Vergleich samt Komponenten aus
   den archivierten Messungen. Die Spread-Ablehnungen, das Ergebnis der alten
   Position und die DDO-Zustandskennung werden nicht zum Prognoseziel.
2. Die [Schleife](../../../src/experiments/double_play_forecast_loop_v1.py)
   trennt Sitzung, Instrument, Währung, Richtung und Messdauer. Nur ein
   gemeinsamer Ausstieg erlaubt den Vergleich. Vor jedem Abruf werden
   ausschließlich Ergebnisse mit Empfangszeit **vor** der Paketzeit verarbeitet.
   Die Zeit des alten Signals allein reicht nicht. Gleichzeitige Eingänge
   derselben Richtung mit unklarer Reihenfolge sperren den Vergleich.
3. Je Richtung wird der letzte gespeicherte Zustand samt Vorgänger zurückgelesen.
   Beide erhalten dasselbe Paket. Die [Prognose aus 14](../../../src/experiments/double_play_forecast_v1.py)
   speichert Eingaben, bekannte Eltern, Schätzungen und Streuung vor der
   Ergebnisübergabe. Der [Wahlleser](../../../src/experiments/double_play_reopening_v1.py)
   prüft die Bindung und den simulierten Fill als Zeitgrenze. Das Archiv
   rekonstruiert diese Reihenfolge nachträglich. Es belegt keine damalige
   Speicherung in einem laufenden Dienst.
4. Erst danach wird die Messung mit dem passenden Buch verknüpft. Beide
   Vorhersagen werden gegen dasselbe Ergebnis bewertet. Erst dann wächst
   der Zustand aus den bis zum Empfang verfügbaren Fällen. Der Zustand beim
   Empfang kann wegen überlappender Zeitfenster vom Zustand beim Abruf abweichen.
   `uses` zeigt den ersten Folgeabruf und alle Abrufe, für die das Ergebnis
   der jüngste Vorläufer war. Ein erneuter Abruf zählt keine neue Beobachtung.
5. [Schritt 21](../../../src/experiments/double_play_feedback_v1.py) liefert den
   bisherigen Zustands- und Wahlvergleich. I09 gleicht alle Felder einschließlich
   der alten und neuen Elternlisten ab. Der Vergleich mit den tatsächlichen
   Pfadaktionen kommt erst nach der Bewertung hinzu. Lernweg A und B liefern
   Belege. Schleife A untersucht die Prognosewirkung. Schleifen B und C
   bleiben eigene Vergleiche.

## Wie die Werte entstehen

Die Messregeln stammen aus [Plan 11](../../../src/experiments/double_play_measurement_plan_v1.py).
60 Sekunden ab simuliertem Umkehrfill sind die frühere Hauptmessung.
30 und 180 Sekunden prüfen die Empfindlichkeit. Das erste zulässige Buch
darf höchstens fünf Sekunden nach dem Ziel liegen. Diese historischen
Vorgaben bestimmen weder die Haltedauer noch einen neuen Betriebswert.

- Der Nominalwert ist der Betrag der Zielmenge mal Kontrakteinheit mal Markpreis.
  Der Zusatzbeitrag ist der Nettofluss der Umkehr minus dem des Schließens
  am selben Ende. Buchpreise und Gebühren sind in den Flüssen enthalten.
  Schließen gegenüber Halten bleibt eine getrennte Frage.
- Jeder frühere Zusatzbeitrag wird durch seinen eigenen Nominalwert geteilt.
  Das arithmetische Mittel dieser Anteile mal aktuellem Nominalwert ergibt
  den erwarteten Zusatzbeitrag in der Sitzungswährung. Positive, negative
  und Nullfälle zählen. Nur ein positiver Wert führt zur simulierten Umkehr.
  Bei null oder darunter bleibt das Konto im Vergleich geschlossen.
  Ohne Daten bleibt die Wahl offen. Eine gültige erste Messung darf dennoch
  in den nächsten historischen Zustand eingehen.
- Die positive Häufigkeit ist die Zahl strikt positiver Fälle geteilt durch
  die Anzahl aller passenden Fälle. Der Brier-Fehler ist die quadrierte
  Differenz dieser Häufigkeit zum späteren Positivindikator. Der absolute
  Fehler misst den Abstand zum tatsächlichen Zusatzbeitrag in Quote-Währung.
  Die Fehlerreduktion ist jeweils der Fehler ohne den jüngsten Fall abzüglich
  des Fehlers mit ihm. Negative Werte zeigen Verschlechterungen.
- Die Spannweite beim einzelnen Weglassen jedes Vorläufers beschreibt die
  Empfindlichkeit. Bei nur einem Vorläufer fehlt sie. Sie ist kein
  Konfidenzintervall. Die Gegenprobe entfernt gezielt den jüngsten bekannten
  passenden Fall. Für die Wahl gilt allein die registrierte Grundschätzung.
  Spread, Gegenbewegung relativ zu D und beide zusammen werden gegen 14
  nachgerechnet und bleiben diagnostisch.

## Einzelfälle und Gegenprobe am 17.12.2026

| Hauptmessung | Paper 2 · UP in USDT | Paper 5 · BTW in USD |
|---|---:|---:|
| Ursprüngliche Wechsel | 10 | 47 |
| Gemeinsame Ausstiege | 6 | 47 |
| Messbar / zu spät / Sitzungsende | 2 / 4 / 0 | 42 / 4 / 1 |
| Ergebnisse mit späterem Abruf | 1 | 41 |
| Schätzung mit allen bekannten Fällen / davon messbar | 2 / 1 | 45 / 40 |
| Zwei Schätzungen / davon messbar | 0 / 0 | 43 / 38 |
| Geänderte Schätzung / geänderte Wahl | 0 / 0 | 43 / 1 |
| Vom Kandidaten erreichte Wahländerungen | 0 | 0 |

Bei UP sind ein Ausstiegsveto und drei davon abhängige Nachfolger ausgeschlossen.
Von den 44 Messungen erreichten 42 einen späteren Leser. Bei zwei weiteren
lag vor dem Ende kein passender Abruf mehr vor. Die 43 Schätzungspaare
betreffen ausschließlich BTW. Fünf davon bleiben ohne messbares Ergebnis.

**BTW Nr. 9.** Beim Abruf um 1797353310,3639061 Unix-Sekunden lag Nr. 7
seit 1797353296,597969 mit −0,06161250 USD vor. Nr. 8 wurde erst um
1797353317,242702 bekannt und betraf die andere Seite. Nr. 9 nutzte für
Long drei beziehungsweise vier frühere Fälle und 21,4392 USD aktuellen
Nominalwert. Die Schätzung wechselte von +0,00356843 auf −0,01273499 USD,
die Wahl von Umkehr zu Schließen. Die Empfindlichkeit mit vier Fällen
reichte von −0,04294231 bis +0,01465448 USD und schloss beide Vorzeichen ein.
Erst um 1797353371,199742 wurde −0,13356570 USD bekannt. Der absolute Fehler
sank von 0,13713413 auf 0,12083071 USD. Der Brier-Fehler sank von 0,444444
auf 0,25. Die isoliert vermiedenen 0,13356570 USD sind kein verbuchter
Ertrag. Der Kandidat hatte bei Nr. 4 geschlossen und bei Nr. 9 pausiert.

| BTW, nur messbare Paare | Anzahl | Mittlerer absoluter Fehler ohne → mit (USD) | Mittlerer Brier-Fehler ohne → mit |
|---|---:|---:|---:|
| 60 Sekunden | 38 | 0,085009 → 0,076543 | 0,259351 → 0,244299 |
| 60 Sekunden ohne zeitliche Überschneidung | 30 | 0,079452 → 0,073650 | 0,281457 → 0,258536 |
| 30 Sekunden | 35 | 0,061419 → 0,060914 | 0,234987 → 0,257938 |
| 180 Sekunden | 36 | 0,147503 → 0,150294 | 0,310275 → 0,299634 |

Bei 60 Sekunden sank der absolute Fehler 22-mal und stieg 16-mal. Beim
Brier-Fehler waren es 21 Verbesserungen, ein Gleichstand und 16 Verschlechterungen.
Die überschneidungsfreie Folge beginnt mit dem ersten messbaren Paar und
verlangt jeweils einen neuen Abruf nach dem letzten aufgenommenen Empfang.
Die Sitzungsabhängigkeit bleibt bestehen. Bei 30 Sekunden verschlechterte
sich der mittlere Brier-Fehler, bei 180 Sekunden der mittlere absolute Fehler.
Es gibt keine nachträgliche Auswahl des günstigsten Horizonts.

## Rücklesen

Der [Test](../../../tests/ops/test_double_play_forecast_loop_v1.py) prüft
auch spätere und vertauschte Ergebnisse, geänderte Pfade, unpassende
Zustände, ausstehende Fenster, Gleichstand und fehlende Prognosen.

Im lokalen Prüfarchiv liegen die 57 Hauptfälle in
`I09-Einzelfaelle-2026-12-17.json`. Die vollständige Fassung enthält alle
159 Fenster samt Zuständen, Eltern, Schätzungen, Kalibrierung, gewählten
Beiträgen, entgangenen Gewinnen und vermiedenen Verlusten. Inhaltsdigest
`77b54a97fc4d1538a7de2e7ef2c15c550bd547c616252d2c184c9d0ddb308684`.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_forecast_loop_v1 "$ARCHIV" \
  --verify "$ARCHIV/I09-Prognoseleser-2026-12-17.json.gz"
```

Der Aufruf liest die Quellen neu und vergleicht den vollständigen Inhalt.
`--full` gibt den Bericht auf der Standardausgabe aus. Kein Schreibzugriff
auf Lernspeicher, Konten oder Aufträge. Die unabhängige Folgeprüfung bleibt
[I07](DOUBLE_PLAY_PREREGISTRATION_I07_V1.md) und I12 vorbehalten.
