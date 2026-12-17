---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PROFIT_PATTERNS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 31b · Bayesianische Bewertung der ersten Gewinnschutzsignale

## Fragestellung und Herkunft am 17.12.2026

Wann war der erste frühe Ausstieg aus [31a](DOUBLE_PLAY_PROFIT_GUARD_V1.md)
wirtschaftlich schlechter als die reguläre Schließung? Der
[Leser](../../../scripts/ops/prepare_double_play_profit_patterns_v1.py)
reproduziert auf Basis 941f5f2ea den versiegelten 31a-Vergleich samt
Originalkarten, Orderbüchern, Gebühren, Funding und Kontokopien. Er prüft
241 UP- und 4031 BTW-Entscheidungen. UP lieferte kein erstes Schutzsignal.
Bei BTW bleiben 17 erste Signale aus 1100 Einzelproben. Jede Episode beginnt
mit ihrer Originalvorgeschichte. Ein Veto bedeutet Halten bis zur regulären
Schließung. Weitere Versuche in derselben Episode und Erträge einer
Gegenposition sind ausgeschlossen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_profit_patterns_v1 "$ARCHIV" \
  --trusted-guard 8e34a2c3bf828fadbcfdc03a0a9e9e9857f590ffc8f7f05f4d0fd97da04488c7
```

## Informationsweg und Werte

1. Long und Short, Sitzungen, Instrument, Vertrag, Kosten und Währung bleiben
   getrennt. Nur bereits bestätigte frühere Erstauslösungen zählen. In 31a
   bezeichnet confirmation den Digest der Auswahl. Der Leser bindet ihn an
   Schritt 08 und prüft zusätzlich Ausgangsepisode, Ausstiegsentscheidung,
   Fill-ID, Instrument, Sitzung, Bestätigungszeit und Schließbetrag. In 31b
   führt selection die Auswahl und confirmation die eindeutige Fill-ID.
2. Der [Versuch](../../../src/experiments/double_play_profit_patterns_v1.py)
   verwendet den Rücklauf seit dem Extrem geteilt durch den aktuellen
   Wechselabstand D und den sofortigen Nettoertrag geteilt durch W.
   W entspricht D mal Kontraktgröße mal absolute Menge. Beide Verhältnisse
   sind einheitenfrei. Der [Gruppenvergleich](../../../src/experiments/slot_signal_horizon_v1.py)
   aus 5be84114b liefert die Trennung am jeweiligen Mittelwert der früheren
   Fälle. Gleichheit bleibt in der unteren Gruppe. Die vier Vergleiche nutzen
   die Seite allein, je ein Merkmal und beide gemeinsam. Die frühere
   Einstiegsentscheidung aus dem Gruppenvergleich hat keine Wirkung.
3. Ein Erfolg bedeutet strikt höheren Nettoertrag beim frühen Schließen.
   Der Vorsprung ist der signierte Schließbetrag nach Gebühren abzüglich
   des späteren entsprechenden Betrags. Der gemeinsame Einstieg kürzt sich
   heraus. Gleichstand zählt als Nichterfolg mit Kosten null.
   Das Stufenplanbeispiel aus 35 liefert die gleichverteilte Modellannahme
   Beta(1,1). Mit g Erfolgen aus n Fällen gilt a = 1 + g und b = 1 + n − g.
   Die Prognose ist a/(a+b), bei drei aus fünf also 4/7. Die Varianz der
   unbekannten Erfolgswahrscheinlichkeit ist ab/((a+b)²(a+b+1)).
   Die beiden Einsen sind Modellparameter und keine beobachteten Buchungen.
   Ohne Nachbarn wird keine Wahrscheinlichkeit ausgegeben.
4. Jeder frühere Vorsprung wird durch sein damaliges W geteilt und mit
   dem aktuellen W bewertet. Der Erwartungswert ist der mittlere Vorteil
   bei Erfolg mal a/(a+b) abzüglich des mittleren Nachteils bei Nichterfolg
   mal b/(a+b). Die Beträge sind empirische Schätzungen. Bei fehlender
   Gewinn- oder Verlustseite bleibt der Betrag offen. Nur ein negativer
   Erwartungswert löst ein Veto aus. Bei fehlender Evidenz oder Gleichstand
   bleibt zum Vergleich das Signal aus 31a erhalten.
5. Die Schätzung wird vor der Auswertung versiegelt. Die Original-Policy
   muss beim Veto den früheren Halteeingang und sonst den bestätigten
   Abbau aus 31a reproduzieren. Der Vergleich benutzt dessen Buchungsbeleg.
   Erst danach werden spätere Bestätigung, Prognosefehler und quadrierter
   Wahrscheinlichkeitsfehler (Brier) verknüpft. Auch nach einem Veto lernt
   die nächste passende Schätzung aus dem Paar der beiden Paper-Alternativen.
   Der neue historische Fall kann die Gruppengrenze verschieben. Darum wird
   jede Gruppe aus dem dann verfügbaren Bestand neu gebildet.

## Ergebnis für BTW in USD

| Muster | Prognosen | Geldwerte | hilfreiche / schädliche Vetos | gegen 31a | gegen regulären Ausstieg | Brier gemeinsam |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Nur Seite | 15 | 11 | 4 / 6 | +0,48047140 | −0,20877660 | 0,28130 |
| Rücklauf | 14 | 8 | 4 / 4 | +0,64539730 | −0,04385070 | 0,27430 |
| Nettogewinn | 13 | 4 | 2 / 2 | +0,23825320 | −0,45099480 | 0,29241 |
| Beide | 11 | 2 | 2 / 0 | +0,32203890 | −0,36720910 | 0,29601 |

Geldsummen umfassen alle 17 Entscheidungen einschließlich unveränderter
Fälle. Brier verwendet die elf Fälle mit Prognosen aller Varianten. Kleinere
Werte sind besser. Die konstante Vorhersage 1/2 ergäbe dort 0,25. Keine der
vier Varianten verbessert diesen einfachen Vergleich.

### Alle sieben zu frühen Schließungen im Rücklaufvergleich

Nummerierung nach Kenntniszeit. Negative Beträge zeigen verpassten
Mehrertrag beim Halten. Die Spalte zuvor zählt bessere / schlechtere
frühe Schließungen innerhalb des damaligen Musters.

| Fall | Seite | Zuvor | Geschätzter Vorteil USD | Gemessener Vorteil USD | Wirkung |
| --- | --- | ---: | ---: | ---: | --- |
| 4 | Long | 2 / 0 | offen | −0,49355310 | kein früherer Nachteil |
| 5 | Short | 0 / 0 | offen | −0,03181590 | erster Short |
| 8 | Long | 2 / 1 | −0,117004 | −0,28845570 | Veto |
| 9 | Short | 1 / 0 | offen | −0,18729360 | kein früherer Nachteil |
| 13 | Long | 3 / 2 | −0,075787 | −0,23688150 | Veto |
| 16 | Long | 3 / 2 | −0,065536 | −0,25907040 | Veto |
| 17 | Long | 3 / 3 | −0,093740 | −0,08515740 | Veto |

Dieselbe Regel verwarf die günstigen Schließungen 10, 12, 14 und 15.
Der Befund erklärt das Modellverhalten. Eine Ursache der Marktbewegung
lässt sich daraus nicht ableiten. Alle vier Varianten nutzen bereits
bekannte Daten. Es fehlt eine unabhängige Bestätigung. Kein Modellwechsel,
kein externer Lernspeicher, keine Änderung am Host oder am Preisabstand 200.
Die [Tests](../../../tests/ops/test_double_play_profit_patterns_v1.py)
decken die Entscheidungsgrenzen und die Zuordnung der Belege ab.
Die Kerzen- und Regimeverfahren von Schritt 35 bleiben separat.
