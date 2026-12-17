---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_SPLIT_I06_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I06 · Ausstieg, Kapitalabgleich und Gegenposition

Ausgangspunkt 1616e1a00. Der [Archivleser](../../../scripts/ops/prepare_double_play_split_v1.py)
prüft jede historische Buchung gegen die Originalquellen. Die
[Simulation](../../../src/experiments/double_play_split_v1.py) verarbeitet
einen separaten Verlauf für Paper 2 oder Shadow 1. Sie kann weder
Handelsaufträge auslösen noch externe Reservierungen lösen. Alle Beträge
beziehen sich auf die jeweilige Kontowährung.

## Was die alten Wechsel belegen

Der [Paper-Host](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py)
bucht den Richtungswechsel in einer Nettoausführung. Bei Shadow kann die
[Bridge](../../../src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/hardening_cycle_bridge_v2.py)
eine [Umkehr](../../../src/ops/shadow_slot1_net_reversal_v1.py)
oder einen eigenständigen Abbau vorbereiten. Diese betrieblichen Pfade
bleiben unverändert. [Schritt 30](DOUBLE_PLAY_FULL_CYCLE_V1.md)
lieferte den Paper-Vergleich mit Vollbestätigung. Bei ungewissem Status
oder Teilfüllung blieb der Verlauf dort stehen.

Der neue Leser folgt den gebundenen Archivfassungen von 31a über 31,
30 und 09 bis zu 07, 08 und 06. Er prüft die ursprüngliche Eröffnung,
jede weitere Entscheidung, jede Ausführungsanfrage, das Originalbuch,
den Mark, die Empfangszeit, den Kontrakt, die Bestätigung und die
Kontofortschreibung. Die tatsächlich gebuchte Nettomenge und die
isolierte Reduktion werden unabhängig über dieselben Buchstufen gepreist.
Jeder Vergleich startet von der tatsächlichen Vorgeschichte. Nur die
Originalbuchung führt diese Vorgeschichte fort.

| Historischer Paper-Beleg | UP-USDT-SWAP | BTW-USD_UM_XPERP-311024 |
|---|---:|---:|
| Revision | e34039a59 | 6fe834f15 |
| Slot | 2 | 5 |
| Kontowährung | USDT | USD |
| Einheit pro Kontrakt | 10 | 1 |
| Entscheidungspunkte | 241 | 4 031 |
| Anfragen für die Wechsel | 219 | 47 |
| Abgewiesene Anfragen | 209 | 0 |
| Bestätigte Wechsel | 10 | 47 |
| Am gebuchten Zeitpunkt vollständig gedeckte Abbaumengen | 10 | 47 |
| Früheste bis späteste Bestätigungsverzögerung in ms | 17,125 bis 28,956 | 19,0748 bis 166,530 |
| Unterschied zwischen anteiliger und isolierter Schließgebühr | 1 | 10 |
| Belegte separate wirtschaftliche Freigaben der neuen Seite | 0 | 0 |

Das sind 59 bestätigte Buchungen einschließlich der beiden Eröffnungen.
Bei den 209 gesperrten UP-Anfragen verletzte schon die alte Menge 203-mal
allein die Spreadgrenze, fünfmal Spread- und Slippagegrenze und einmal
allein die Slippagegrenze. Drei der 203 Bücher scheiterten zusätzlich
an der Frischeprüfung. Der Leser verwendet die vorhandenen
Liquiditätsregeln. Keine neue Prozentgrenze ersetzt diese Prüfungen.

### Beispiel für die erste UP-Buchung nach Eröffnung

Die bestehende Position betrug −32 Kontrakte. Das historische Ziel von
+31 erforderte einen Kauf von 63 Kontrakten. Aus den ersten 30 zu 0,0762
und weiteren 33 zu 0,0763 ergeben sich bei zehn UP je Kontrakt 48,039 USDT
Umsatz und mit dem archivierten Gebührensatz 0,0005 genau 0,02401950 USDT
Gebühr. Das Original weist der alten Seite 32/63 davon zu, also rund
0,012200381 USDT.

Ein eigener Rückkauf von 32 Kontrakten verbraucht nur zwei der 33
Kontrakte der zweiten Stufe. Der Umsatz beträgt 24,386 USDT, der
Durchschnittspreis 0,07620625 und die Gebühr 0,012193 USDT. Der
Zahlungsstrom von −24,398193 USDT ist der Rückkauf. Der Positionsgewinn
ergibt sich aus 0,126 USDT realisiertem Brutto abzüglich 0,012256 USDT
Eröffnungsgebühr und 0,012193 USDT Schließgebühr. Das kopierte Konto
steigt damit von 25,030400 auf 25,131951 USDT. Die Anfangsmarge ist
anschließend null. Die restlichen 23,653 USDT Umsatz und 0,0118265 USDT
Gebühr beschreiben nur den zusätzlichen historischen Kauf. Ein neuer
Einstieg erfordert ein frisches Buch und einen eigenen Befund.

### Nachträgliche Messung nach 60 Sekunden

Der Horizont stammt aus 08 und 09. Er ist keine vorgegebene Haltedauer.
Zuerst wird sofortiges Schließen mit Halten verglichen. Dann wird der
Wechsel mit dem Verbleib ohne Position verglichen. Die Zahlen beziehen
sich auf Unterschiede nach Kosten. Sie gehen erst nach der Bestätigung
als spätere Beobachtung in den Bericht ein.

| Schließen gegenüber Halten | Wechsel gegenüber Schließen | UP | BTW |
|---|---|---:|---:|
| günstiger | ungünstiger | 0 | 7 |
| günstiger | günstiger | 0 | 12 |
| ungünstiger | ungünstiger | 4 | 23 |
| ungünstiger | günstiger | 0 | 0 |
| Endbuch zu spät | offen | 6 | 4 |
| Sitzungsende | offen | 0 | 1 |

In 34 von 46 messbaren Fällen war die Gegenposition gegenüber
geschlossenem Bestand schlechter. Besonders relevant sind die sieben
Fälle mit vorteilhaftem Ausstieg und nachteiliger Gegenposition.
Es fehlt bei allen 57 Wechseln ein eigenständiges Einstiegsurteil nach
dem Abbau. Der Vergleich bleibt deshalb nach dem isolierten Schließen
im Wartezustand. Weder die 47 historischen Fälle aus Slot 5 noch die
nachträglichen Ergebnisse dienen als neue Freigabe.

## Wie die neue Simulation entscheidet

1. **Ausgangslage.** Eine versiegelte Ereignisfolge bindet Sitzung, Slot,
   Rolle, Instrument, Börsenkennung, Kontrakt, Währung, Kapital,
   Gebührensatz und Zeitfenster. Das Ende liegt spätestens beim nächsten
   Funding. Innerhalb dieses Fensters wird kein Funding gebucht.
   Buchstufen liefern Menge und Preis. Der Preiseffekt wird einmal erfasst.
   Das [Paper-Konto](../../../src/ops/productive_futures_accounting_runtime_binding_v1/accounting_engine_v1.py)
   bucht native Kontrakte. Das [Shadow-Portfolio](../../../src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/idempotent_portfolio_v2.py)
   bucht Basiseinheiten mit linearem Futures-Kapital und Buchpreis.
   Die Shadow-Margenrechnung verwendet die mitgelieferten Kontraktraten
   ausschließlich zur analytischen Deckungsprüfung.
2. **Abbau.** Die [Policy](../../../src/trading/master_v2/double_play_entry_exit_policy_v0.py)
   unterscheidet Ausstieg und Reduktion. Sicherheitsausstieg, ausgelöster
   Stop und unzureichende Erhaltungsmarge gehen vor. Ein unerfüllter
   Pflichtausstieg bleibt vorgemerkt. Eine Reduktion wegen Risiko oder
   ungünstiger Scope-Bewegung hat eine eigene Menge. Ihre Teilfüllung
   lässt nur die ausstehende Differenz übrig. Kein Abbau darf die Seite
   wechseln. Ein fehlender Einstiegsbeleg blockiert diesen Pfad nicht.
3. **Bestätigung.** Die Ausführungsabsicht bindet Vorgänger, Entscheidung
   und Buch. Ein ungewisser Status sperrt weitere Entscheidungen bis zur
   Aufklärung. Die Bestätigung muss zu Absicht, Menge, Richtung, Umsatz
   und Gebühr passen. Für eine Teilfüllung werden nur die tatsächlich
   benötigten Buchstufen angesetzt. Eine bestätigte Nichtausführung
   erzeugt keinen Fill. Ein Restbestand behält Episode, Stop und Reserve.
4. **Kapital.** Nach der Buchung bleiben neue Entscheidungen gesperrt,
   bis der Beleg zur Fill-ID und zum vollständigen Kontostand passt.
   Kontrolliert werden Bestand, realisiertes und offenes Ergebnis,
   Gebühren, Funding, Eigenkapital, Margin und verfügbare Mittel.
   Erst bei Nullbestand, fehlender offener Bewertung und Nullmarge
   mit freiem Kapital gleich Eigenkapital wird die alte Episode lokal
   genau einmal freigegeben. Eine abweichende oder ausstehende Bestätigung
   bewirkt keine Freigabe. Gemeinsame Reservierungen gehören zu I13.
5. **Neue Seite.** Die nächste Entscheidung benötigt einen neuen
   Marktstand nach dem Abgleich, eine eigene Kennung und einen Vergleich
   beider Seiten. Der Kandidat muss zur gesuchten Gegenseite passen.
   Die versiegelte Schätzung aus [I05](INDIVIDUAL_SLOT_EVIDENCE_I05_V1.md)
   muss nach Entfernen des besten Fensters positiv bleiben. Zwischen zwei
   Minutengrenzen zählt der niedrigere Nettoertrag der beiden zugelassenen
   Horizonte. Das vermeidet die nachträgliche Auswahl des günstigeren
   Rasters. Unbekannte Dauer, Gleichstand, unzureichende Deckung oder
   fehlende Schätzung führen zum Warten. Menge, eigener Stop, Kostenreserve,
   Tick- und Losraster, Kapital unter Stress und Buchdeckung werden erneut
   geprüft. Die erforderliche Reserve deckt mindestens die belegten
   Ausstiegskosten. Der alte Zielbestand wird nicht übernommen.
6. **Wiederanlauf.** Ein neuer Prozess rekonstruiert den vollständigen
   Verlauf bis zum geprüften Zwischenstand und vergleicht den Inhalt.
   Eine identische Wiederholung hat keine zweite Wirkung. Abweichende
   Inhalte unter derselben Kennung oder ein fremder Vorgänger brechen
   den Vergleich ab. Die Prüfung umfasst den Neustart aus einer offenen
   Bestätigung. Sie belegt keine Wiederherstellung nach physischem
   Stromausfall.

## Individueller Gewinnschutz

Die [bisherige 200](../../../src/ops/exit_policy_producer_binding_v1/constants_v1.py)
ist ein absoluter Preisabstand. In I05 lagen selbst die größten günstigen
Bewegungen der beiden historischen Sitzungen bei 0,0012 und 0,1121.
Ein einheitlicher Preisabstand berücksichtigt weder die Kontraktmenge noch
das ausführbare Ergebnis. Der neue Vergleich liest diesen Wert nicht.
Er akzeptiert auch kein altes Gewinnschutzsignal als Pflichtausstieg.

Bei einem regulären Halteurteil wird der vollständig ausführbare Abbau
nach Gebühren gegen den anteiligen Zahlungsstrom des Einstiegs gerechnet.
Nur ein positiver Nettogewinn bei gedeckter Menge kommt infrage. Die
[Regel aus I05](../../../src/experiments/double_play_individual_economics_v1.py)
vergleicht Gegenbewegung relativ zur aktuellen Distanz und Gewinn relativ
zu deren Geldwert. Je zuvor bestätigter Episode mit gleicher Bindung und
Seite zählt ein passender Punkt. Eine Episode mit gestückeltem Abbau
bleibt als Vergleichsfall ausgeschlossen, weil der letzte Fill allein
ihren gesamten Schließerlös nicht beschreibt.

Nur wenn der mittlere Haltemehrwert negativ bleibt, auch nach Entfernen
des für Schließen günstigsten Falls, entsteht eine reine Abbauabsicht.
Dafür sind rechnerisch mindestens zwei frühere Episoden nötig. Die Regel
liefert keine statistische Sicherheit. Das Ergebnis löst keine automatische
Gegenposition aus. Bei fehlender Vorgeschichte greifen weiterhin die
eigenen Risiko- und Pflichtausstiege. Ein unabhängiger Wirkungsnachweis
vor Austausch der Betriebsregel steht aus.

## Reproduktion und Grenzen

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_split_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.prepare_double_play_split_v1 "$TAPE" --trusted-tape "$TAPE_HASH" --checkpoint "$PREFIX" --trusted-checkpoint "$PREFIX_HASH"
```

Der erste Aufruf prüft die historischen Paper-Quellen. Der SHA-256-Wert
des Berichtsinhalts nach getrenntem JSON-Rücklesen am 17.12.2026 war
`7af3298ab938ba7af891b6ad833ca7fa6246773e7b9ce1eb60d862cbfbe63c66`.
Der zweite Aufruf verarbeitet eine eigene versiegelte Simulation.
Die beiden Angaben zum Zwischenstand können gemeinsam entfallen.
Die [Tests](../../../tests/ops/test_double_play_split_v1.py) zeigen
die vollständigen Eingaben sowie positive und negative Gegenproben.

Die Hashes prüfen die Bindung an die erwarteten Eingaben. Die externe
Herkunft der Belege, das neutralisierte Urteil und die vorgegebene
Schutzdistanz müssen die jeweiligen Lieferanten nachweisen. Die positiven
Shadow-Fälle sind isolierte Tests. Für einen unabhängigen Nachweis mit
realen Shadow-Sitzungen fehlen vollständige Belege. Es wurden weder Slots
gestartet noch Betriebsparameter oder Schutzregeln umgestellt.
