---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_MARKET_FLOW_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 32 · Handelsumsatz, Abschlüsse und sichtbare Tiefe

## Herkunft und Umfang am 17.12.2026

Abschnitt 04 des lokalen Blueprints, Zeilen 124–147, SHA-256
`f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
Der [Archivleser](../../../scripts/ops/prepare_double_play_market_flow_v1.py)
bindet über [31b](DOUBLE_PLAY_PROFIT_PATTERNS_V1.md), 31a, 31, 30, 09,
07 und 06 die beiden bekannten Paper-Sitzungen. Grundlage ist 22267e06f.
Der Leser prüft Karten, Belegdigest, lokale Rohantworten, Instrument,
Ereignis-, Empfangs- und Kenntniszeit sowie den damaligen Marktkontext.
Er liest ausschließlich lokale Dateien und gibt JSON aus.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_market_flow_v1 "$ARCHIV" \
  --trusted-patterns aaab191360d6cfdacd0f43de9f14a706662e8ef1285d487c893d244f29cf0f1b
```

Der [Marktleser](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py)
prüft vol24h mal Kontraktgröße gegen volCcy24h. Die
[Fortsetzung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py)
übergibt die Kontraktzahl als volume. Der Codepfad ist auf 94e36ee81
nachvollziehbar. Alle 4272 archivierten Eingänge des
[Marktkontexts](../../../src/trading/master_v2/canonical_market_context_v1.py)
bestätigen diesen 24-Stunden-Wert trotz bar_interval 1m. Der Digest belegt
den Eingang. Eine eigenständige Handelswirkung des Felds bleibt offen.

## Einheiten und Zeitgrenzen

Am 16.12.2026 um 02:17 UTC enthielt die finale UP-Handelsminute
O/H/L/C 0,0753 / 0,0753 / 0,0750 / 0,0752. 2983 Kontrakte mal 10 UP
ergeben 29830 UP. Das separate Umsatzfeld von 2243,489 USDT ergibt
0,07520915186 USDT je UP im gewichteten Mittel. Die Markkerze derselben
Minute hatte O/H/L/C 0,0752 / 0,0753 / 0,0750 / 0,0751 und kein Volumenfeld.
68 übereinstimmende Kopien ergeben eine Beobachtung. Bei BTW entspricht
ein Kontrakt einer Basiseinheit. Dort lautet die Umsatzwährung USD.

Die [Berechnung](../../../src/experiments/double_play_market_flow_v1.py)
nimmt je Entscheidung das Ende der letzten gemeinsam bestätigten Minute
als exklusive Obergrenze. Für 1, 5, 15 und 60 Minuten gilt jeweils
[Ende minus Dauer, Ende). Jede Minute muss final und vollständig vorhanden
sein. Offene Zeilen bleiben draußen. Abweichende Kopien sperren die Analyse.
Beide Sitzungen liegen an verschiedenen Tagen. Es gibt keinen zeitgleichen
Querschnitt beider Instrumente.

- Der Körper ist Schluss minus Eröffnung. Die Spanne ist Hoch minus Tief.
  Die Dochte reichen vom oberen und unteren Körperrand bis zum Extrem.
- Der relative Umsatz teilt den Umsatz in der jeweiligen Kurswährung durch
  den Umsatz der unmittelbar vorangehenden gleich langen Periode. So haben
  beide Seiten gleiche Dauer und keine Überschneidung. Voraussetzung sind
  zweimal die Fensterlänge an finalen Minuten und ein positiver Nenner.
  Frühere Pakete derselben Sitzung ergänzen die Vorperiode nur, wenn sie
  damals schon vorlagen. Es gibt keine Ersetzung durch den Tageswert.
- Nur ein vollständig abgedeckter Abschlussstrom mit belegter Kenntniszeit
  erlaubt Kaufdruck. Doppelte Instrument- und Trade-ID zählen einmal,
  widersprüchliche Kopien sperren. Menge und Geldumsatz müssen in jeder
  Minute zur Handelskerze passen. Kaufanteil ist Kaufmenge geteilt durch
  Gesamtmenge. Druck ist Kaufmenge minus Verkaufsmenge geteilt durch die
  Gesamtmenge, jeweils in Kontrakten. Bei Lücken oder Nullmenge bleibt
  der Druck unbekannt. Das Archiv liefert keinen solchen Strom. Der
  Rechenpfad ist an [synthetischen Fällen](../../../tests/ops/test_double_play_market_flow_v1.py)
  geprüft. Es wurde keine zusätzliche Erfassung gestartet.
- Das Buch zum Entscheidungszeitpunkt liefert die Summe sichtbarer
  Kontrakte je Seite und die Spanne geteilt durch die Mitte mal 10000.
  Preisstufen werden bis zur tatsächlich benötigten Menge verbraucht.
  Abbau, kombinierter Wechsel und hypothetischer Rückweg der Zielmenge
  sind separate Preise desselben Buchs. Für alle 57 Wechsel reichte
  die sichtbare Tiefe in dieser Rechnung. Spätere Fills bleiben offen.
- Open Interest ist ein Bestand. Seine Änderung verwendet den letzten
  bekannten Stand spätestens eine Fensterdauer vor dem aktuellen OI-Ereignis.
  Der genaue Referenzzeitpunkt bleibt erhalten. Der tatsächliche Abstand
  kann länger sein. Ein fehlender Bezug bleibt offen. Daraus allein folgt
  keine Positionsabsicht. Mark minus Index geteilt durch Index mal 10000
  ergibt Basispunkte. Mark minus letztem Handel bleibt in Preiseinheiten.
- Diese Momentaufnahmen können nach dem Kerzenende eintreffen. Sie gelten
  erst bei der Entscheidung. Das aktuelle Funding läuft über die Differenz
  aus Fälligkeit und vorheriger Fälligkeit, hier jeweils vier Stunden.
  Bei UP kamen 153 Werte über GET und 88 über WebSocket, bei BTW 4031
  über GET. Die Kostenprojektion ab Entscheidung verwendet die signierte
  Menge mal Kontraktgröße mal Mark mal aktuellen Satz, falls die Fälligkeit
  erreicht wird. Positive Kosten belasten die Position. Ab der nächsten
  unbekannten Rate bleibt die Projektion offen. Keine erste Fälligkeit
  lag innerhalb der vier betrachteten Horizonte. Es gab keine Buchung.

## Ergebnis und Grenzen

| Sitzung | Entscheidungen | Verschiedene Enden | Eindeutige Minuten mit Vorgeschichte | Vollständige Fenster | Fehlende Vorstunden |
| --- | ---: | ---: | ---: | ---: | ---: |
| UP | 241 | 35 | 194 | 964 | 50 |
| BTW | 4031 | 121 | 224 | 16124 | 566 |

17088 Fenster enthalten 16472 relative Umsatzwerte. Wiederholte Buchstände
und überlappende Fenster sind keine unabhängigen Fälle.

Bei den 17 ersten BTW-Signalen aus 31b geht es um den Vorteil einer frühen
Schließung. Die Basis gruppiert nach Spread und Rücklauf relativ zu D.
Jeweils ein Zusatzmerkmal wird auf demselben früheren Bestand verglichen.
Gruppengrenzen sind frühere Mittelwerte wie in 31b. Vor jeder Auswertung
werden Eltern, Grenzen und Beta(1,1)-Prognosen versiegelt. Nur bereits
bestätigte Fälle derselben Seite sind zulässig. Die spätere Beobachtung
liefert den quadratischen Wahrscheinlichkeitsfehler. Kleiner ist besser.

| Relativer Umsatz | Vergleichbare Fälle | Basis | Mit Umsatz |
| --- | ---: | ---: | ---: |
| 1 Minute | 8 | 0,28878 | 0,28878 |
| 5 Minuten | 8 | 0,28878 | 0,26128 |
| 15 Minuten | 9 | 0,25966 | 0,24460 |
| 60 Minuten | 8 | 0,32625 | 0,33681 |

Die Gruppen unterscheiden sich je Merkmal. Die Einzelbelege enthalten
zusätzlich Kerzenform, Buchseiten, Basis, OI-Änderung und Funding.
Für Kaufdruck gibt es null messbare Paare. Ein unabhängiger Test an
unberührten Fällen steht aus. Keine Auswahl eines Gewinnerfensters,
keine Änderung von Strategie, Laufzeit, Modellstore oder Freigaben.
