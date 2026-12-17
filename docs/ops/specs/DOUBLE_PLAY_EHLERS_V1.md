---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_EHLERS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 34 · Ehlers am Zeitpunkt des Seitenwechsels

## Herkunft und Abgrenzung am 17.12.2026

Abschnitt 10 und Gegenrechnung des Blueprints, Zeilen 280–351, SHA-256
`f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
Der [Leser](../../../scripts/ops/prepare_double_play_ehlers_v1.py)
auf Basis 698543628 bindet die Eingänge der [Vorauswahl](DOUBLE_PLAY_PATH_EFFICIENCY_V1.md),
den extern festgehaltenen SHA-256 von Schritt 08 und drei Paper-Manifeste.
Alle 70, 292 und 179 Einträge werden geprüft. Die Ausgabe ist lokales JSON.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_ehlers_v1 "$ARCHIV"
```

Der [Strategiekern](../../../src/strategies/ehlers/ehlers_cycle_filter_strategy.py)
ist seit 9397d04a3 belegt. Die Standardwerte 100 Schlüsse und Periode 6
stammen aus der Konfiguration. Eine wirtschaftliche Optimierung dieser
Zahlen ist nicht belegt. 4 und 8 prüfen nach Stufenplan die Empfindlichkeit.
Im benutzten Pfad bestimmt die minimale Zykluslänge die Periode mit einer
technischen Untergrenze von 2. Die übrigen Vorgaben wie maximale Länge 50,
Schwelle 0,5 und Bandbreite 0,3 steuern diese Entscheidung nicht.
Es wird kein Hilbert-Zyklus geschätzt.

1. Alle 2517 Markfenster enthalten nur 99 finale Werte. Für die damalige
   Auswahl bleibt Ehlers offen. Die drei späteren Sitzungen liefern an
   88 Buchungspunkten jeweils 104 finale Handelsminuten. Mark, Buch und
   Handelskerzen werden über ihre Rohprüfsummen und Empfangszeiten dem
   Paket zugeordnet. Überlappende Handelsschlüsse müssen übereinstimmen.
   Abgebrochene Shadow-Sitzungen und DATA ohne Buchung sind ausgeschlossen.
2. Für Periode P gelten θ = √2 π / P, a = exp(−θ), c2 = 2 a cos(θ),
   c3 = −a² und c1 = 1 − c2 − c3. Start ist der erste Schluss.
   Danach folgt c1 mal Mittel der letzten beiden Schlüsse plus c2 mal
   vorheriger Filterwert plus c3 mal vorletzter Filterwert. Beim zweiten
   Punkt entfällt der letzte Term. Kein künftiger Preis geht ein.
3. Der [Vergleich](../../../src/experiments/double_play_ehlers_v1.py)
   verwendet die zusammengefügte Reihe nur für die Form. Die Messung
   beginnt am letzten vor Eröffnung bekannten Schluss. Nulländerungen
   werden übersprungen. Je roher Wende zählt die erste geglättete Wende
   gleicher Richtung vor der nächsten rohen Wende. Gemessen wird in
   Minuten. Ungepaarte Wenden ergeben keine Aussage über Orderausführung.
4. Für Entscheidungen wird jedes einzelne bekannte Paket separat gerechnet.
   Der Abstand in Basispunkten ist (Schluss / Linie − 1) mal 10000.
   Oberhalb liefert der Originalcode Long, sonst Flat. Nur als zusätzliche
   Forschungsannahme bestätigt ein Schluss unter der Linie einen schon
   vorgeschlagenen Short. Gleichheit bestätigt keine Richtung. Die Steigung
   dient der Formanalyse. Impuls und Ausführung haben getrennte Belege.
   Die Impulsvariante führt zum späteren Originalbuch aus. Der ältere
   BTW-Swap hat keinen entsprechend gebundenen Impulsvergleich.
5. Die erste Position bleibt erhalten. Für jedes abgeschlossene Folgeintervall
   gilt die ursprüngliche Zielmenge bei Bestätigung, sonst null. Am letzten
   Wechsel wird glattgestellt. Alle Varianten handeln die Differenz zur
   eigenen vorherigen Position am [Rohbuch](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py).
   Keine Glättung von Schutzpreis, Mark oder Fill. Die Kontraktgrößen sind
   10, 1 und 1. Jedes Profil belegt 0,0005 Gebühr auf den Umsatz. Slippage
   steckt im Preis. Bei 02b2008445 gilt die ungünstige Tickrundung auf
   0,0001, in sieben Originalfills wirksam. Die neueren Pfade verwenden
   den Umsatz der durchlaufenen Preisstufen.
6. Bei Fälligkeit zählt nur der eigene Bestand. Am 05.12. um 00:00 UTC
   ergeben 8 Long mal 2,9455 mal −0,00005 genau −0,0011782 USDT.
   Finaler vorheriger Markschluss und abgerechneter Satz werden aus den
   gebundenen Antworten nachgerechnet. Das spätere Funding-Ergebnis ist
   kein Eingang der früheren Entscheidung. Der Originalpfad prüft sämtliche
   Fill-IDs, Gebühren und Endstände mit offenem Nachfolger separat.

## Form und Verzögerung

| Sitzung und Revision | Änderungen | Roh | P4 | P6 | P8 | P6 sofort / 1 min / 2 min / ohne Zuordnung |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| UP 16.12. · e34039a59 | 87 | 40 | 26 | 22 | 20 | 4 / 13 / 2 / 21 |
| BTW 15.12. · 6fe834f15 | 120 | 59 | 30 | 22 | 18 | 7 / 11 / 2 / 39 |
| BTW-Swap 05.12. · 02b2008445 | 115 | 56 | 39 | 29 | 27 | 1 / 21 / 3 / 31 |

## Nettovergleich bei gemeinsamem Schluss

| Sitzung | Alle | Pause nach erster Schließung | P4 | P6 | P8 | P6 am Impuls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| UP · USDT | −1,87872 | +0,10155 | −0,82144 | −0,82144 | −0,82144 | −0,73607 |
| BTW · USD | −1,28481 | −0,26864 | −0,90936 | −0,60859 | −0,39781 | −0,60859 |
| BTW-Swap · USDT | −1,91110 | −0,09876 | −0,64890 | −0,44890 | −0,89205 | offen |

Für jeden der 82 abgeschlossenen Wiedereinstiege wird nur dieses Intervall
umgeschaltet und der Kostenpfad neu berechnet. Ein bestätigter Einstieg
mit negativem Zusatzbeitrag zählt als Fehlalarm, ein ausgelassener mit
positivem Beitrag als verpasst. Bei P6 sind es 5 / 0, 11 / 10 und 8 / 5.
Die Beiträge sind wegen gemeinsamer Buchseiten nicht additiv. Bei UP
Nummer 4 kippte der Abstand in 453,815 Sekunden von +30,17 auf −19,08 bp.
Der bestätigte Short kostete 0,085374 USDT. BTW Nummer 20 lag +85,83 bp
über der Linie. Durch die Ablehnung entgingen im Modell 0,3955716 USD.

Die Originalendstände betragen 23,1406235 USDT, 23,6933174 USD und
23,08412755 USDT. Die Gegenrechnungen halten Zeiten und Vorschlagsmengen
fest. Eine geänderte Auswahl könnte spätere Vorschläge, Kapital und
Schutzentscheidungen verändern. Die [Tests](../../../tests/ops/test_double_play_ehlers_v1.py)
belegen die isolierte Rechnung. Es fehlt ein unabhängiger Nachweis für
autonome Folgeentscheidungen. Keine Aktivierung oder Periodenauswahl.

## Offener Belegtest

Im erweiterten Lauf bestanden 581 Prüfungen einschließlich aller 13 neuen.
Der [historische Registrierungstest](../../../tests/ops/test_ehlers_cycle_filter_v1_terminal_inconclusive_insufficient_sample_and_distinct_futures_research_scope_definition_v0_contract.py)
scheiterte bei test_preconditions_and_deterministic_registration_digest.
PEAK_TRADE_DATA_ARCHIVE_ROOT war nicht gesetzt. Die erforderliche
accounting_reconciliation.json aus dem historischen Evaluationspaket
20260710T115835Z war an den geprüften Archivorten nicht verfügbar.
Die Dezember-Abrechnungen ersetzen diese historische Prüfung nicht.
