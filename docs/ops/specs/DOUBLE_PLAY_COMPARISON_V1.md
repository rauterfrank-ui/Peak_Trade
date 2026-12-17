---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_COMPARISON_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 13 · Halten, Schließen und Umkehr einzeln vergleichen

Die beiden historischen Paper-Sitzungen vom 16.12.2026 beantworten eine
begrenzte Frage. Wie viel brachte das sofortige Schließen gegenüber dem
Halten, und welchen zusätzlichen Betrag brachte die neue Position? Die
Antwort wird erst mit dem späteren Buch bekannt. Sie ist keine Prognose.

## Von der Originalentscheidung zum Zahlungsstrom

1. Der [Leser](../../../scripts/ops/prepare_double_play_comparison_v1.py)
   prüft den [Messplan](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) und rekonstruiert
   den [Bericht aus Schritt 12](DOUBLE_PLAY_MEMORY_REPORT_V1.md) erneut.
   Die historischen Aufnahmen aus 07 und 09 müssen zur Originalbeobachtung,
   zur Sitzung, zur Projektion und zum registrierten Versuch passen.
   Die vier Arme bleiben geplant. Gespeicherte Versuche werden nicht geändert.
2. Pro Sitzung rekonstruiert der [Archivleser](../../../scripts/ops/compare_slot_signal_horizon_v1.py)
   die ursprüngliche Regel zweimal. Erst nach Übereinstimmung beider
   Punktfolgen und beider Buchungsprüfungen in beiden Sitzungen beginnen
   die Vergleiche. Paket, Zyklus, Episode, alte Menge, Gegenbewegung aus
   L9 und Reset aus L10 werden je Entscheidung zugeordnet. Die Bewegung
   erreicht oder überschreitet beim Wechsel die damalige Scope-Distanz D
   in Preiseinheiten. D bezeichnet weiterhin diese Distanz.
3. Der Leser vergleicht Buchzeit und sämtliche Preis- und Mengenstufen mit
   dem Rohbuch. Die Prüfsummen der Start- und messbaren Endbücher der Wechsel
   müssen mit 09 übereinstimmen. Die [Rechnung](../../../src/experiments/double_play_comparison_v1.py)
   prüft die beiden Eröffnungen als ursprüngliche Buchungsanker und die
   weiteren 57 Fills gegen die Wechsel. Geprüft werden jeweils Menge,
   Umsatz, volumengewichteter Preis, Gebühr, Funding, realisiertes Brutto,
   Gebührenstand, offenes Ergebnis und Kontowert. Es gibt keine Fehlertoleranz
   für die Dezimalbeträge.
4. Eine positive Mengenänderung verbraucht Verkaufsangebote, eine negative
   Kaufgebote. Umsatz ist die Summe aus Preis mal entnommener Stückzahl je
   Stufe mal Kontraktgröße. Ein Kauf kostet den Umsatz, ein Verkauf bringt
   ihn ein. Jeweils geht einmal die Gebühr ab. Die Preiswirkung steckt
   bereits in den Buchstufen. Der gemeinsame frühere Einstieg fällt aus
   den Differenzen heraus.

| Sitzung und Revision | Punkte | Eröffnung + Wechsel | Faktor | Anfangsbestand | damaliger Gebührensatz je Umsatz |
|---|---:|---:|---:|---:|---:|
| Slot 2 · UP-USDT-SWAP · `e34039a59` | 241 | 1 + 10 | 10 | 25,0304 USDT | 0,0005 |
| Slot 5 · BTW-USD_UM_XPERP-311024 · `6fe834f15` | 4.031 | 1 + 47 | 1 | 25 USD | 0,0005 |

Die Werte stammen aus den jeweiligen Vertrags-, Gebühren- und
Portfoliodaten des Messplans. Die Anfangsbestände beruhen auf 25 USDC
mit den damaligen Umrechnungsfaktoren 1,001216 und 1. Diese Werte dienen
nur der Reproduktion. In allen 59 Buchungen war Funding null. Bei
unklarer Fälligkeit gibt es keinen angenommenen Nullbetrag.

## Ein gemeinsames Ende für vier Wege

Die [ursprüngliche Auswertung](../../../src/experiments/scheduled_double_play_v1.py)
aus `06ed71ed9` liefert die Messzeiten. 60 Sekunden sind die Hauptprüfung,
30 und 180 Sekunden die vorab festgelegten Vergleichsfenster. Sie sind
keine optimierten Haltedauern. Start beim Wechsel ist die simulierte
Fillzeit, beim Halten die letzte benötigte Eingangszeit. Es zählt das
erste Buch ab Ziel einschließlich maximal fünf Sekunden Verzögerung.
Die Buchzeit entscheidet über die Frist. Erst der spätere Eingang
(`known_at`, wie alle Zeitwerte im JSON in Unix-Sekunden) erlaubt die
Verwendung des Ergebnisses. Eine Aktion am Endbuch kommt erst danach.

| Weg | Zahlungsstrom in der jeweiligen Kontowährung |
|---|---|
| H · halten | Alte Menge am Endbuch glattstellen. |
| S · schließen | Alte Menge am Startbuch glattstellen, anschließend ohne Position bleiben. |
| U · umkehren | Zielmenge minus alte Menge am Startbuch handeln und Zielposition am Endbuch glattstellen. Die zusätzliche Menge kann schlechtere Stufen benötigen. |
| G · gebuchter Verlauf | Alle gebuchten Wechsel ab Start einschließlich bis vor das Endbuch sowie die rechnerische Glattstellung der dann offenen Menge am Endbuch. |

S − H misst den Ausstieg, U − S die neue Seite. Für jedes vollständige
Fenster gilt (S − H) + (U − S) = U − H. U − G prüft separat die Wirkung
weiterer Wechsel. G ist kein vierter Kandidat für die Wahl zu Beginn.
Die Beträge sind Zahlungsströme und Differenzen, keine Kontogewinne.
Überlappende Fenster sowie USD und USDT werden nicht aufsummiert.

Ein gesperrter Wechsel (`BLOCKED`) bleibt gesperrt. Uhr und möglicher
reiner Preisvergleich S − H bleiben separat sichtbar. Ohne hinreichende
Tiefe (`DEPTH`), bei erreichter oder verschobener Funding-Fälligkeit
(`FUNDING_UNRESOLVED`), verspätetem Buch (`LATE`) oder Datenende
(`END`) entsteht kein vollständiges Ziel. Die Distanzwarnung zeigt
eine gegen die neue Seite gerichtete Markbewegung mindestens um D
zwischen Start und Ende. Sie belegt keine Ausführung einer Schutzorder.

## Ergebnis am Originalbestand

| Zeit | H allein | Gleichstand | S allein | U allein | Zu spät | Ende | Messbar von 57 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30 s | 25 | 1 | 4 | 12 | 14 | 1 | 42 |
| 60 s | 27 | 0 | 7 | 12 | 10 | 1 | 46 |
| 180 s | 19 | 0 | 5 | 17 | 14 | 2 | 41 |

Bei 60 Sekunden entfielen vier Messungen auf UP, alle mit H vorn.
U − G war bei 11 Wechseln positiv, bei 32 null und bei drei negativ.
Nur 31 Wechsel waren in allen drei Fenstern messbar, alle bei BTW.
U − S war dort dreimal durchgehend positiv, elfmal nie und bei 17
Wechseln nur in einem Teil der Fenster positiv.

### Alle sieben Fälle mit S an der Spitze nach 60 Sekunden

| BTW Nr. | S − H in USD | U − S in USD | U − H in USD | U − G in USD |
|---|---:|---:|---:|---:|
| 2 | +0,02638680 | −0,01854840 | +0,00783840 | 0 |
| 13 | +0,04382190 | −0,01896750 | +0,02485440 | 0 |
| 21 | +0,03721860 | −0,00322890 | +0,03398970 | 0 |
| 24 | +0,03018490 | −0,00320130 | +0,02698360 | 0 |
| 36 | +0,03928035 | −0,00144900 | +0,03783135 | 0 |
| 43 | +0,01920960 | −0,02012310 | −0,00091350 | +0,20593375 |
| 44 | +0,00719640 | −0,04018345 | −0,03298705 | +0,17294670 |

Bei Nr. 2 führte der Wechsel von +6 auf −6 zu einem Verkauf von 12.
Wie bei vier weiteren Fällen überdeckte der Vorteil des Ausstiegs
den Nachteil der neuen Seite. Bei Nr. 43 und 44 war U besser als der
gebuchte Verlauf, aber schlechter als Halten und als reines Schließen.

### Strenger Haltevergleich nach 60 Sekunden

| Abgeschlossene Episoden | Haltepunkte | Sperre | Zu spät | Ende | Messbar | H / S / U / gleich | Streng besser, später gedreht / ohne Wechsel |
|---|---:|---:|---:|---:|---:|---|---|
| UP | 213 | 163 | 41 | 0 | 9 | 0 / 4 / 3 / 2 | 1 / 1 |
| BTW | 3.970 | 6 | 287 | 26 | 3.651 | 2.024 / 562 / 1.053 / 12 | 602 / 181 |

Für einen strengen Vorteil muss U zugleich H, S, G und den alten
Markwert (vorzeichenbehaftete Menge × Faktor × Markpreis) übertreffen.
57 gesperrte UP- und sechs gesperrte BTW-Haltepunkte erlaubten noch
einen reinen Preisvergleich. 18 offene UP- und 14 offene BTW-Punkte
bleiben separat. Insgesamt ergeben alle 4.272 Punkte bei drei Zeiten
10.914 vollständige, 561 gesperrte, 1.179 verspätete und 162 am
Datenende offene Fenster. Als primärer Ausfallgrund traten fehlende
Tiefe und unklare Fälligkeit jeweils nullmal auf. Die
[Gegenproben](../../../tests/ops/test_double_play_comparison_v1.py)
prüfen auch diese Grenzen.

## Übergabe und Nachprüfung

UP Nr. 7 hatte ein Veto. Nr. 8 bis 10 hängen vom weiteren Pfad ab.
Diese vier bleiben historische Kontrollen. Für Schritt 14 stehen
53 gemeinsame Entscheidungen mit 159 Fenstereinträgen bereit.
Bei 60 Sekunden sind 44 davon messbar (2 UP und 42 BTW), acht zu spät
und eines am Datenende offen. Nur gemessene Einträge tragen beide
Zielwerte. Zum Abgleich dienen Entscheidung, Sitzung, Instrument,
Seite, Horizont, Eingangszeit, Fill und Zielnominalbetrag
(absolute Zielmenge × Faktor × Mark). Frühere Ergebnisse dürfen erst
nach ihrer Kenntnis genutzt werden. Die Auswahl ist diagnostisch.
Es wurde kein Modell trainiert und keine Regel freigeschaltet.

Der Leser erwartet die Originalarchive und die registrierten Quellen
auf dem Prüfhost. Ohne die beiden letzten Optionen gibt er den neu
gerechneten Bericht auf der Standardausgabe aus. Mit ihnen vergleicht
er den gespeicherten Bericht vollständig gegen die Neuberechnung.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_comparison_v1 \
  "$STEP07" "$STEP09" "$OBSERVATIONS" "$PLAN11" "$REPORT12" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-report f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded \
  --verify "$GZ13" \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024
```
