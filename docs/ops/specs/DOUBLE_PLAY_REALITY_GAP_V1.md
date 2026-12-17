---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_REALITY_GAP_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 18 · Prognose, spätere Messung und Abweichung

**Stand 16.12.2026 · Beide unabhängigen Double-Play-Prüfungen warten.**
Der lokale Nachweis umfasst die 57 Entscheidungen aus
[Schritt 17](DOUBLE_PLAY_CHALLENGER_V1.md). Nur zwei der 41 berechenbaren
Fenster erreichte die jeweilige Variante mit Prognose und rechtzeitigem
Endbuch. Die übrigen 39 bleiben isolierte Alternativrechnungen. Sämtliche
Sitzungen waren bei der Entwicklung bekannt, einschließlich der alten
Sitzung aus Slot 5. Aus diesem Material ergibt sich keine neue Freigabe.

## Was wird verglichen?

Der historische Master § 12 verlangt die Rückführung von Abweichungen
an einem identischen Prüfgegenstand. Der
[Leser](../../../scripts/ops/prepare_double_play_reality_gap_v1.py)
rekonstruiert den Auftrag, die Gedächtnisbezüge, die ursprünglichen Bücher,
die Konten und die Robustheitsprüfung. Er prüft die archivierten
GVEF-Belege und berechnet die Urteile und die Übergabe aus 17 erneut.
Der Quellbaum für den damaligen Prüflauf stammt aus Git-Revision
`f9e26fde46c865ac880219eb991206894b830591`. Der aktuelle Baum enthält
zusätzlich den [Abgleich](../../../src/experiments/double_play_reality_gap_v1.py).
Beide Prüfsummen bleiben getrennt. Es wird kein GVEF-Lauf rückdatiert.

1. Pro Sitzung gelten genau das Paar und die Frage aus 17. Ein Fall
   verbindet Entscheidungskennung, Versuch, Instrument, Zielseite,
   eingefrorene Modellantwort und Buchfenster. Der Kontovergleich in 17
   liefert **keine** erwartete Kontorendite. Die verfügbare Prognose gilt
   für die neue Seite nach einem gemeinsamen zulässigen Ausstieg.
2. Die [Grundschätzung](DOUBLE_PLAY_FORECAST_V1.md) verwendet nur frühere,
   vollständig bekannte Ergebnisse derselben Seite in derselben Sitzung.
   Der Mittelwert der einzelnen Nettobeiträge je Nominal wird mit dem
   heutigen Fallnominal multipliziert. Maßgeblich ist der damals gelesene
   Wert. Trainingsende liegt strikt vor Beobachtung, diese vor dem Fill.
   Positive Schätzung führt zur Umkehr, sonst zum Schließen. Ohne Schätzung
   gibt es keine solche Wahl. Auch ein später gemessenes Fenster ohne
   Prognose kann erst ab seinem Empfang als historische Grundlage dienen.
3. Gemäß [Messplan](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) gilt ab dem
   simulierten Fill das mittlere der Fenster 30, 60 und 180 Sekunden.
   Verwendet wird das erste Buch ab Sekunde 60 bis einschließlich Sekunde
   65 vor dessen eigener Aktion. Die fünf Sekunden begrenzen den zeitlichen
   Versatz. Erst der Empfang macht das Ergebnis bekannt. Die Werte stammen
   aus `06ed71ed95` und beschreiben den Messvertrag. Eine optimale Haltedauer
   ist damit nicht belegt.
4. [Buchbewertung](DOUBLE_PLAY_COMPARISON_V1.md) je Fall in der
   Quotewährung mit Kontraktfaktor 10 bei UP und 1 bei BTW aus dem
   jeweiligen Profil. U ist die Zahlung der Umkehr plus Glattstellung
   am Endbuch, S der sofortige Schluss. Die Beobachtung ist U − S.
   Die Abweichung ist **Beobachtung minus Schätzung**. Positiv bedeutet
   eine Unterschätzung des Zusatzbeitrags. S − H prüft den Ausstieg.
   Die Wirkung der Wahl gegen die sofortige Umkehr ist bei Schließen
   S − U und bei Umkehr null. Diese Größen bleiben getrennt.
5. Einzelbeleg und Gesamtbericht sind mit SHA-256 gebunden. Der erneute
   Leselauf prüft den vollständigen Inhalt gegen einen extern festgehaltenen
   Digest. Der Speicherort allein beweist weder Echtheit noch Unveränderlichkeit.

## Einzelne Ursachen und Grenzen

| Bereich | Geprüfte Beziehung | Aussagegrenze |
| --- | --- | --- |
| Daten | Identität, Register, Entscheidung, Buchprüfsummen, Ziel, Eingangszeit und Funding-Grenze | Fehlender Preis, verspätetes Buch und fehlende Prognose bleiben einzeln erkennbar. Keine Nullauffüllung. |
| Modell | Ursprungsfälle mit Seitenbezug, Nominal, Kenntniszeit, Schätzung und Wahl | Die Aufteilung der Prognose auf Beiträge ist eine nachträgliche Rechnung mit denselben Gewichten. Sie begründet keine eigenständige Teilprognose. |
| Markt | Signierte Zielmenge mal Kontraktfaktor mal Änderung des Markpreises | Kein Kontogewinn. |
| Ausführung | Für jede Kauf- und Verkaufsstufe Menge und Preis, danach signierte Zahlung vor Gebühr relativ zum Markwert. Umkehr und Endschluss abzüglich Sofortschluss. | Enthält Buchseite und Tiefe einmal. Keine Aussage über die Latenz oder Füllung einer echten Order. |
| Kosten | Historischer Paper-Satz 0,0005 je Umsatz aus `78b6080fd1`. Negativer Beitrag beider Umkehrgebühren zuzüglich ersparter Schlussgebühr. Funding null nur innerhalb derselben noch offenen Abrechnungsperiode. | Kein Zuschlag aus der öffentlichen Quote. Ein ungeklärter Periodenwechsel sperrt die Messung. |

Die vier Zahlungsbeiträge Markt, Ausführung, Gebühren und Funding ergeben
die Beobachtung. Die Abweichungen der Beiträge zu ihren gewichteten
Erwartungen ergeben einschließlich ausgewiesener Dezimalrundung genau
die Gesamtabweichung. Eine eindeutige Fehlerursache bleibt offen.
Es gibt keine vorab belegte Double-Play-Toleranz. Der
[kanonische SL07-Speicher](CANONICAL_REALITY_GAP_STORE_V1.md) verlangt
eine explizite Schwelle. Deshalb erzeugt ein Vorzeichen weder einen
Ablehnungsbeleg noch einen neuen Eintrag ins Fehlergedächtnis.

## Ergebnis je Sitzung

| Sitzung | Fälle | Veto oder Folge | Ohne Schätzung | Mit Schätzung zu spät | Ende fehlt | Messbar | Davon im Kandidatenpfad |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| UP in USDT | 10 | 4 | 4 | 1 | 0 | 1 | 0 |
| BTW in USD | 47 | 0 | 2 | 4 | 1 | 40 | 2 |

Die Statusspalten bis „Messbar“ sind disjunkt. Drei der sechs Fälle ohne
Schätzung besitzen trotzdem ein rechtzeitiges Endbuch. Bei UP war der
erreichte Fall mit Prognose verspätet. Die Konten werden nicht addiert.

| BTW im Kandidatenpfad | Prognose USD | Beobachtung USD | Abweichung USD | Wahl gegen Referenz USD |
| --- | ---: | ---: | ---: | ---: |
| 3 · Umkehr | +0,07681233 | +0,02733930 | −0,04947303 | 0 |
| 4 · Schließen | −0,01871419 | +0,00030170 | +0,01901589 | −0,00030170 |

Nur die Ansicht ist gerundet. Bei Nr. 3 überwiegt die ungünstigere
Buchausführung mit rund −0,05793 USD die günstigere Marktentwicklung
von +0,00852 USD. Bei Nr. 4 verbleibt trotz günstigerem Marktbeitrag
von +0,15060 USD nach rund −0,13162 USD Ausführungsabweichung und
Gebührenabweichung ein kleiner positiver Prognosefehler. Hier wurde
der geringe Vorteil der Umkehr durch die Wahl Schließen verpasst.
Beide Fälle bleiben simulierte Fenster.

## Getrennter Rückweg der öffentlichen Quote

Die ursprünglichen Versuche mit gleitenden Durchschnitten von 20 und 50
Perioden sind über Artefakt und Experiment gebunden. Die archivierte
Messung prüft den halben Spread relativ zur Mitte in Basispunkten,
also 10 000 mal Differenz von Ask und Bid geteilt durch deren Summe.
Registrierung vor Tick, Empfang ab Tick und spätestens eine Minute nach
Registrierung. Die beiden historischen Werte von je 5 Basispunkten
haben unterschiedliche Funktionen. Der Modellwert stammt aus
`62253c50ef`, die absolute Toleranz aus `ab25a5a8b9`. Für eine heutige
Kalibrierung ist keiner durch diese Messung begründet.

Die 57 SL07-Belege beziehen sich auf 47 unterschiedliche Kombinationen aus
Instrument, Tickzeit, Bid und Ask. Bei UP überschritten neun von zehn
Belegen die Toleranz, bei BTW keiner von 47 Belegen zu 37 Ticks.
Der ursprüngliche REALITY_GAP_GATE wies bei strikter Überschreitung
die Messung zurück. Neun unterschiedliche Fehlerkennungen führen über
[Gedächtnis und Suche](DOUBLE_PLAY_MEMORY_REPORT_V1.md) zur Abweisung
der jeweiligen Wiederholung ohne neuen Prüfgrund. 48 Versuche waren
bereits gemessen. Keine doppelte Eintragung, keine automatische
Korrektur, kein Beleg für Signalqualität oder ausführbaren Gewinn.

## Späterer Anschluss und Wiederholung

Der [Vertragstest](../../../tests/ops/test_double_play_reality_gap_v1.py)
prüft auch künstliche Folgebelege. Der reine Vergleich erwartet getrennte
Vertrauensanker für Voranmeldung, Prognose und Messung. Voranmeldung vor
Sitzungsbeginn, Prognose vor Fill, identischer geladener Stand, Parameter,
Hypothese, Kostenmodelle, Instrument, Seite, Nominal, Einheit, Messziel,
zeitgerechtes Buch und kein Training am Prüffall sind nötig. Eine
Vertragsübereinstimmung allein bestätigt keine unabhängige Herkunft.
Shadow kann kein wirtschaftliches Paper-Ergebnis liefern. Die
Voranmeldung und Herkunftsprüfung sowie die tatsächlichen Rückgaben aus
24 bis 27 stehen aus. Die Archivprüfung meldet für beide Paare
`WAITING_FOR_STEPS_25_27`. Keine Änderung an Laufzeit, Training oder Handel.

Für die erneute Prüfung im selben Entwicklungsstand im Repository
`A` auf das lokale Prüfarchiv setzen. Die Vertrauensanker gehören zu
diesem datierten Bestand. Der Messplan aus 11 wird separat benötigt.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_reality_gap_v1 "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-11*.json "$A/Schritt-13-Einzelvergleiche-2026-12-16.json.gz" "$A/Schritt-14-Prognosepruefung-2026-12-16.json.gz" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024 \
  --trusted-forecast f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616 \
  --rules "$A/Schritt-15-Anschlussregel-2026-12-16.json" \
  --trusted-rules f06dabb72c91787840cf1a7d20b2557e1bb29a523c72ec64b4c2a5cbb9365fad \
  --paths "$A/Schritt-15-Kontoverlaeufe-2026-12-16.json.gz" \
  --trusted-paths c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34 \
  --protocol "$A/Schritt-16-Pruefregeln-2026-12-16.json" \
  --trusted-protocol 28f0cc32c71d116bb7d71b5e2ea6586ebb52a08339d249160feebdb5b28c2e8e \
  --memory "$A"/Schritt-12-Versuch*.json \
  --robustness "$A/Schritt-16-Robustheitspruefung-2026-12-16.json.gz" \
  --trusted-robustness ad8123c5d72cf75dbb7e26172a1350bcb00eeaae8df08769f529646c12bcdc71 \
  --review "$A/Schritt-17-Unabhaengige-Urteile-2026-12-16.json.gz" \
  --trusted-review a7bfee13d75cc4d44f1bd0f59df92184704f190a0af7bec24ee44d712f59c34d \
  --verify "$A/Schritt-18-Abweichungsbelege-2026-12-16.json.gz" \
  --trusted-gaps bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f
```
