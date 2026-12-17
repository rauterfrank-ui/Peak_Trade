---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PROFIT_GUARD_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 31a · Individueller Gewinnschutz im Paper-Vergleich

## Frage und Datenstand vom 17.12.2026

Was bringt das sofortige Schließen der vorhandenen Menge gegenüber dem Halten
bis zum nächsten bestätigten regulären Ausstieg? Die Gegenposition bleibt
außerhalb beider Erlöse. Der feste Preisabstand 200 aus [Schritt 31](DOUBLE_PLAY_SCOPE_PROBE_V1.md)
hat keine belegte wirtschaftliche Herleitung und löste hier nie aus. Er bleibt
im Betrieb unverändert. Die neue Schätzung nutzt ihn an keiner Stelle.

Der [Leser](../../../scripts/ops/prepare_double_play_profit_guard_v1.py) prüft
den extern vorgegebenen Inhaltsdigest von 31, die Kette über 30 und 09 zu
07, 08 und 06 sowie die lokalen Originalpakete. Basis ist 8cb0d983c.
Die Ausgabe erfolgt als JSON auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_profit_guard_v1 "$ARCHIV" \
  --trusted-scope bfaa083c2f76b5aacc88c348be9605e9ce4f3fbffda802ab3d1fc20bb2f93634
```

## Entscheidungsweg

1. Einstieg und jede tatsächlich bestätigte Umkehr werden mit dem Paper-Konto
   nachgerechnet. Fill-ID, Buchungsdigest, Eigenkapital, Gebühren, Funding und
   Bestand müssen übereinstimmen. Sitzung, Auswahl, nativer Kontrakt, Währung,
   Kosten und Seite trennen die Vergleichsmengen. Jede Entscheidung ist an
   Episode, Zeit, Karte und ursprünglichen Policy-Eingang gebunden. Reguläre
   Ausstiege gehen vor. Das Timing-Veto aus 31 beendet den vergleichbaren
   Verlauf. Spätere Originalbuchungen bleiben ausschließlich Kontrollbelege.
2. Beim Halten prüfen wir Mark, Buch, Kenntniszeit, Frist, Stop, Deckung und
   Liquiditätszulassung. Long verkauft in die Gebote, Short kauft aus den
   Angeboten. Alle benötigten Preisstufen zählen. Die simulierte Slippage
   steckt im Preis. Der Nettoertrag ist die signierte Menge mal Kontraktgröße
   mal Preisänderung ab mittlerem Einstand, abzüglich anteiliger gebuchter
   Einstiegsgebühr und tatsächlicher Schließgebühr im Modell. Bei Sammelfills
   gilt der Mengenanteil am gesamten Fill. Beide Archive liefern 0,0005 je
   Umsatz. Funding ist durchgehend null. Andere Funding-Verläufe sperren den
   Versuch. Nur ein strikt positiver Nettoertrag kann geschützt werden.
3. Der [Schätzer](../../../src/experiments/double_play_profit_guard_v1.py)
   verwendet die Gegenbewegung seit dem Extrem geteilt durch den aktuellen
   Wechselabstand D aus 31 sowie den Nettoertrag geteilt durch den Geldwert
   W eines D. W ist D mal Kontraktgröße mal absolute Menge. Beim Halten liegt
   die Gegenbewegung zwischen null und D, mit D als ausgeschlossener Grenze.
   Die zwei dimensionslosen Größen beschreiben Rücklauf und gewinnbringenden
   Spielraum. Pro früherer, vor dem Entscheidungszeitpunkt bestätigter Episode
   mit zulässigem Gewinnpunkt zählt der Punkt mit der kleinsten Summe beider
   absoluten Abweichungen. Bei Gleichstand zählt der frühere. So erhält eine
   lange Episode kein zusätzliches Gewicht.
4. Der spätere signierte Schließumsatz nach Gebühr minus dem damals sofort
   verfügbaren Schließbetrag nach Gebühr ergibt den Mehrwert des Haltens.
   Die Einstiegskosten sind beiden gemeinsam. Division durch das damalige W
   und Multiplikation mit dem heutigen W überträgt diesen Wert auf die
   betrachtete Menge. Der Mittelwert schätzt den zusätzlichen Geldbetrag,
   der Median dient der Diagnose. Der Mittelwert muss negativ bleiben, auch
   wenn jede einzelne Episode einmal entfällt. Das größte verbleibende Mittel
   entsteht beim Entfernen des kleinsten Werts. Dafür braucht es mindestens
   zwei Episoden. Ohne diese Grundlage, bei Gleichstand oder instabilem
   Vorzeichen bleibt die ursprüngliche Entscheidung bestehen. Gleiche
   Gewichtung und Skalierung sind Forschungshypothesen. Es gibt keine
   garantierte Ähnlichkeit und kein statistisch gesichertes Konfidenzniveau.
5. Die versiegelte Prognose geht an die bestehende Policy. Bei Schutz darf
   nur das Gewinnschutzsignal wechseln. Die Kontokopie muss den vollständigen
   Abbau bestätigen, mit passender Menge, Gebühr, Umsatz und freier
   Initialmargin. Das Original bleibt unverändert. Erst nach der späteren
   Bestätigung werden Haltemehrwert und Schätzfehler angefügt. Die historische
   Episode steht dann folgenden Entscheidungen zur Verfügung. Offene Fälle
   bleiben ohne Ergebnis. Der [Paper-Host](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py)
   sperrt den eigenständigen Ausstieg ohne Umkehr. Dieser Versuch verändert
   weder den Host noch die Fortsetzung oder externe Kapitalreservierungen.

## Befund auf bereits bekannten Daten

| Status | UP in USDT | BTW in USD |
| --- | ---: | ---: |
| Nach Veto ausgeschlossen | 54 | 0 |
| Regulärer Ausstieg einschließlich Vetofall | 7 | 47 |
| Abgelaufen | 1 | 0 |
| Bestehende Risikoprüfung | 0 | 1 |
| Netto höchstens null | 132 | 1909 |
| Liquidität gesperrt | 42 | 2 |
| Keine frühere passende Episode | 3 | 81 |
| Eine frühere passende Episode | 2 | 192 |
| Halten im Mittel günstiger | 0 | 470 |
| Kein eindeutiger Vorteil | 0 | 229 |
| Schließsignal auf Kopie | 0 | 1100 |
| Gesamt | 241 | 4031 |

Jeder Punkt startet mit der damaligen Originalvorgeschichte. Ausschließlich
das erste Signal je Episode zählt für die Auswertung. Bei UP reicht die
jeweils vorher verfügbare Historie nicht aus. Bei BTW war der frühe Ausstieg
10-mal besser und 7-mal schlechter. Alle 17 Vergleiche sind aufgelöst.
Die Summe der Einzelnettoerträge beträgt 1,34225130 USD gegenüber
2,03149930 USD beim regulären Schließen. Früh schließen kostete im Vergleich
0,68924800 USD. Daraus lässt sich keine fortlaufende Kontokurve ableiten.

Keine Übernahme. Neue, vorher unberührte Episoden und ein gesonderter Beleg
für die Fortsetzung nach vollständigem Abbau fehlen. Die
[Tests](../../../tests/ops/test_double_play_profit_guard_v1.py) prüfen die
Rechenwege und Grenzen. Sie begründen keine wirtschaftliche Freigabe.
