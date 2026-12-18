---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_EFFECT_COSTS_I36_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I36 · Laufende Auswertung der Paper-Messfenster und Kosten der geänderten Wahl

## Ziel und Reichweite

Der Lernkreis soll neue Fenster selbst auswerten, erkennbare Fehler
selbstständig beheben und ohne Owner-Eingriff weiterarbeiten. I36 setzt
das für aufeinanderfolgende, belegte Messfenster im isolierten
[Paper-Vergleich](DOUBLE_PLAY_OUTCOME_EFFECT_I35_V1.md) um. Ausgangspunkt
ist `1212852e8`. Der [Leser](../../../src/experiments/double_play_effect_costs_v1.py)
benötigt für den einzelnen Fensterwechsel keine manuelle Bestätigung.

`follow` konsumiert gelieferte Momentaufnahmen desselben Versuchs. Die
Funktion startet keinen Dienst. Handelszeiten, Slot-Zeitpläne, Suchfenster
gleitender Durchschnitte und der vorab gebundene Prognosehorizont bleiben
unverändert. Für eine andere Fensterlänge ist eine eigene Versuchsidentität
erforderlich. Die Lieferung neuer Daten, die dauerhafte Wiederaufnahme,
eine selbstständige Wahl besserer Parameter und deren sichere Übernahme
sind damit noch offen. Das Ziel bleibt ein automatischer Regelbetrieb
ohne wiederkehrende Entscheidungen des Owners.

## Eingang, Reparatur und erneuter Verbrauch

1. Jede Lieferung enthält die Eingaben von I35. `follow` berechnet die
   [erste Messung](DOUBLE_PLAY_FIRST_OUTCOME_I34_V1.md) aus dem Journal,
   dem tatsächlichen Modellabruf, den Schutzbelegen, dem Vertrag und den
   Marktdaten neu. Die separat gelieferte ursprüngliche Prüfsumme ist
   zwingend. Eine fehlende oder beschädigte abgeleitete Kopie wird im
   Speicher ersetzt. `recovery` meldet den Zustand der Eingangskopie
   als `MISSING`, `CORRUPT` oder `VERIFIED`. Der Aufrufer erhält die
   geprüfte Kopie und das neue Ergebnis. Originale bleiben unverändert.
2. `evaluate` prüft die Kopie streng. I35 rekonstruiert den fortgeführten
   Kontopfad, friert beide Prognosen ein und prüft beide Ausführungen
   vor der Endbewertung. Nur früher bekanntes Wissen geht in die Schätzung
   ein. Fehlende Paare, offene Enden, Schutzabbrüche, ausstehendes Funding
   und fehlende Tiefe bleiben unterscheidbar. `verify` reproduziert den
   Bericht einschließlich der Kosten aus den Eingaben.
3. Der Strom darf abgeschlossene Schritte nur erweitern. Bei `WAIT`
   dürfen neue Buchereignisse erst nach dem bisherigen Kenntnisstand
   hinzukommen. Entscheidung, frühere Bücher und Schutzantworten sind
   fest. Eine identische Lieferung wird erneut geprüft und ergibt bei
   gleicher Beweislage denselben Gesamtstand. Ergebnisse ersetzen den
   vorigen Stand. Sie dürfen weder summiert noch mehrfach gelernt werden.
4. Eine geänderte Vergangenheit, ein anderer Ursprung, eine zurücklaufende
   Prüfuhr oder ein unerlaubter Neustart stoppen die Folge. Der Leser
   erfindet keine Preise und hebt kein Veto auf. Nach einem Prozesswechsel
   ist das erneute Berechnen aus den Originalen möglich. Für die Prüfung
   der Übergänge muss der bisherige Verlauf erneut geliefert werden.
   Die Echtheit und Vollständigkeit der externen Quellen sowie die
   unabhängige Aufbewahrung der Prüfsummen verbleiben beim Lieferanten.

## Drei Buchungen pro Messung

Die Rechnung folgt der [vorzeichenrichtigen Zerlegung](../../../src/experiments/double_play_reality_gap_v1.py)
aus `427b98373`. Für jede Umkehr, Endbewertung und alternative Schließung
durchläuft sie die ausführbaren Preisstufen des gebundenen Buchs erneut.
Die Änderung der Kontraktzahl trägt das Vorzeichen der Kauf- oder
Verkaufsrichtung. Die Ausführungswirkung ist der signierte Geldfluss vor
Gebühren zuzüglich Mengenänderung mal Kontrakteinheit mal Markpreis.
Eine günstige Ausführung bleibt erhalten. Der separat gemeldete adverse
Slippagebetrag wird kein zweites Mal abgezogen.

Der Marktbeitrag ist Zielmenge mal Einheit mal Änderung des Markpreises.
Dazu kommen die Ausführungswirkungen und Gebühren aus Umkehr und
Endbewertung abzüglich der entsprechenden Werte der alternativen
Schließung. Die gemeinsame Eröffnung fällt heraus. Funding ist nur
innerhalb der nachgewiesenen Frist null. Das Ergebnis ist Drehen minus
Schließen in der Quotierungswährung. Für die Wirkung des I34-Belegs
zählt die Wahl mit gegenüber der Wahl ohne diesen Beleg. Die Gewichte
sind +1 für Drehen gegenüber Schließen, −1 im umgekehrten Fall und 0
bei gleicher Wahl. Ohne auswertbares Paar bleibt die Wirkung leer.

### Reproduzierter Abbruch bei mehreren Preisstufen

I35 stoppte bei einem Verkauf von drei Kontrakten zu 121, 120 und 120
mit `I35_RECONCILIATION`. Der Kontoleser verwendet den gerundeten
Mittelkurs 361 geteilt durch 3. Die Stufensumme ist exakt 361. Beim
gemeinsamen Ende ergab das Konto 5,5259999999999999999999999 USD
Differenz, die Stufen ergaben 5,526 USD.

Der [Offline-Vergleich](../../../src/experiments/double_play_outcome_effect_v1.py)
prüft für diesen Fall die Mengen, Seiten, Stufen, Umsätze, Gebühren und
gerundeten Füllpreise der drei Buchungen. Die vorzeichenrichtige
Differenz aus gebuchtem Durchschnitt mal Menge mal Einheit und Umsatz
muss als exakter Bruch die gesamte Abweichung erklären. Eigenkapital
und realisiertes Ergebnis nach Gebühren müssen sie unabhängig bestätigen.
Der Bericht führt den Rest von −10⁻²⁵ USD als `account_minus_cash`.
Die Messung verwendet die Stufensumme. Die beiden Kontostände bleiben
unverändert. Es gibt keine pauschale Rundungstoleranz.

## Synthetische Gegenproben in USD

Vier erreichte Fenster liefern vier Messungen, ein bewertbares Paar und
eine andere Wahl. Bei d4 ergeben +7 Marktbewegung, −1 zusätzliche
Ausführung am Einstieg, −1 Endausführung und −0,237 Gebühren insgesamt
+4,763. Jeder Stress aus [Schritt 16](../../../src/experiments/double_play_robustness_v1.py)
(`d67355a6e`, geprüft auf `a95776bef`) wirkt einzeln auf die drei
Buchungen bei festen Mengen und Entscheidungen.

| Endmark | Original | Zusätzliche Gebühr | Ein Tick schlechter | Spread je Seite um einen Tick weiter |
|---:|---:|---:|---:|---:|
| 115 | +4,763 | +4,526 | +2,763 | +2,763 |
| 119 | +0,759 | +0,518 | −1,241 | −1,241 |
| 125 | −5,247 | −5,494 | −7,247 | −7,247 |

Beim Spread werden die Gebühren neu berechnet. Das Entfernen der besten
Stufe lässt in diesen drei Fällen keine ausführbare Tiefe übrig. Das
Feld `available_pairs` zählt nur bewertbare Paare je Szenario.
Im Mehrstufenfall sinkt der Effekt nach Entfernen der besten Stufen
von +5,526 auf +3,524. Ein einzelner positiver Befund begründet keine
wirtschaftliche Verbesserung, neue Größe oder Freigabe.

## Prüfung und verbleibende Grenzen

[58 Tests](../../../tests/ops/test_double_play_effect_costs_v1.py) decken
unter anderem Nachlieferung, Wiederholung, beschädigte Kopien, Eingriffe
in die Herkunft, umgekehrte Wahl und Rundungsfehler ab. Der Mehrstufenfall
wurde in einem zweiten Prozess ohne I34-Kopie mit identischer
Berichtsprüfsumme reproduziert. Das Journal blieb unverändert.
1.015 bestehende Tests der angrenzenden Module bestanden ebenfalls.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_effect_costs_v1.py
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
```

Der [Archivvergleich](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) bleibt
an `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
gebunden. Die historischen Läufe enthalten kein vorab registriertes
unabhängiges Paar. Die vier Diagnosen ersetzen keine vorab festgelegte
Kostenannahme für diesen Nachweis. Keine Modellschreibung, produktive
Anwendung, Order oder Betriebsfreigabe.
