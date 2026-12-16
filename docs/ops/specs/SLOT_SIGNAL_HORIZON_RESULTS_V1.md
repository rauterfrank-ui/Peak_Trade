---
docs_token: DOCS_TOKEN_SLOT_SIGNAL_HORIZON_RESULTS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Was ließ sich vor dem Neuöffnen erkennen?

**Die beiden Sitzungen belegen keinen verlässlichen Prognosevorteil für
eine neue Gegenposition.** Bei BTW reichte die richtige Preisrichtung in
7 von 19 Fällen nicht für einen positiven Zusatzbeitrag. Bei UP fehlte bei
allen geschätzten Zeitfenstern ein rechtzeitiges Endbuch. Ein Urteil über
die neue Richtung ist dort auf diesem Messweg offen.

Der [Messplan](SLOT_SIGNAL_HORIZON_PLAN_V1.md) wurde vor der neuen Rechnung
festgehalten. Verwendet wurden zwei bereits untersuchte Paper-Sitzungen,
4.272 Originalpunkte, zwei Ersteröffnungen und 57 Seitenwechsel. 55 der
Gegenpositionen wurden wieder geschlossen, zwei blieben am Ende offen.
Die Auswertung berücksichtigt jeden Wechsel einzeln. Sie beansprucht weder
unabhängige Validierung noch Wirksamkeit im laufenden Handel.

## Was die Uhren messen

1. **Ursprüngliches Signal.** Die L10-Gegenbewegung CM erreicht oder
   überschreitet die damalige Distanz D. Das ist der Anlass zum Ausstieg.
   [Die Fortsetzung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py)
   prüft die alte Position, den Wechsel und das Siegel. Sie plant erst
   danach die Gegenmenge. Dieser Weg ist seit `56235edee` nachweisbar.
   Im heutigen Stand prüft `94e36ee81` vorgemerkte Wechsel erneut.
   Daraus folgt keine rückwirkende Freigabe der alten Buchungen.
2. **Paket vor Fill.** [Der Originaldatenleser](../../../scripts/ops/scheduled_double_play_source_v1.py)
   verbindet Lernweg B, Entscheidungsbelege und Buchquellen.
   [Die Mengenprüfung](../../../scripts/ops/observe_paper_scope_returns_v1.py)
   liest die alte und neue Menge aus dem Plan und prüft sie gegen die
   Ausführung. CM/D stammt vom Auslöser, der Spread vom Buchungspaket.
   Der [Archivvergleich](../../../scripts/ops/compare_slot_signal_horizon_v1.py)
   prüft die Impulszeit gegen die Zykluskennung und die früheren
   Vergleichszahlungen bis zum Folgebuch erneut. Spätere Filldaten dienen
   der Zuordnung und Messung. Die Rekonstruktion simuliert einen damaligen
   Informationsstand. Es existierte keine so gespeicherte Vorhersage im Lauf.
3. **Ab dem Fill.** Bis zum nächsten L10-Markereignis läuft die Signalzeit.
   Die tatsächliche Haltedauer endet beim nächsten Fill. Die Differenz
   stammt aus der Wartezeit beim nächsten Wechsel. Beispiel UP, Erstposition
   mit 484,239 Sekunden bis zum Impuls und weiteren 380,101 bis zum Fill,
   zusammen 864,340 Sekunden. Bei der BTW-Erstposition waren es 30,861 und
   0,079 Sekunden, insgesamt 30,941 Sekunden. Diese beiden Eröffnungen haben
   eine andere Ursache und gehen in keine der Schätzungen ein.
4. **Neue Prognose.** [Die Berechnung](../../../src/experiments/slot_signal_horizon_v1.py)
   verwendet frühere, bereits bestätigte Episoden und separat die bis dahin
   messbaren Fenster. Die ursprünglichen Lernbelege wurden erst nach dem
   jeweiligen Lauf bekannt. Der Vergleich rekonstruiert aus früheren Büchern
   verfügbare Zahlungen ohne Verwendung der späteren Lernurteile.
   Die Wahl ist an eine Prüfsumme gebunden. Ein neuer Zeitwert erzeugt
   keinen automatischen Ausstieg.

## Fehler der Dauerschätzung

Mittlere absolute Abweichung in Sekunden auf denselben abgeschlossenen
Fällen. Die gemeinsame Schätzung verwendet beide Richtungen im selben
Instrument. Zwei Kaltstarts und der letzte offene Fall je Sitzung haben
keinen vergleichbaren Fehler.

| Instrument | Fälle | Signal je Richtung | Signal gemeinsam | Halt je Richtung | Halt gemeinsam |
|---|---:|---:|---:|---:|---:|
| UP-USDT-SWAP | 7 | 297,621 | 200,151 | 554,106 | 530,341 |
| BTW-USD_UM_XPERP-311024 | 44 | 109,032 | 110,424 | 109,055 | 110,442 |

Bei UP war die gemeinsame Schätzung genauer. Die leichte Verbesserung bei
BTW genügt bei nur einer bekannten Sitzung für dieses Instrument nicht als
Nachweis. Der längste Abstand zwischen erstem Impuls und eigenem Fill betrug
bei UP 1.208,081 Sekunden, bei BTW 0,533 Sekunden.

## Wirtschaftlicher Prognosewert

Das Endbuch ist das erste rekonstruierte Buch ab Fill + H. Das bestehende
[Fensterverfahren](../../../src/experiments/scheduled_double_play_v1.py)
aus `06ed71ed9` akzeptiert höchstens fünf Sekunden zusätzliche Verspätung.
Diese alte Konvention begrenzt nur die Vergleichbarkeit der Messung. Für
ihren Einsatz als optimaler Grenzwert fehlt ein Nachweis. Die früheren
30, 60 und 180 Sekunden bestimmen H nicht. Ein verspätetes Buch belegt
eine Lücke in dieser Folge von Entscheidungspunkten. Es sagt nichts darüber
aus, ob dazwischen anderweitig öffentliche Börsenkurse verfügbar waren.

| Instrument | Wechsel | Ohne H | Verspätet | Ende | Messbar | Mark in Zielrichtung | U − S positiv |
|---|---:|---:|---:|---:|---:|---:|---:|
| UP | 10 | 2 | 7 | 1 | 0 | offen | offen |
| BTW | 47 | 2 | 6 | 2 | 37 | 19 | 12 |

Bei 17 der 37 BTW-Fenster war vor dem Endbuch bereits eine weitere Umkehr
gebucht. In zehn Fenstern trat eine Schutzwarnung auf. Eine Warnung belegt
keine Ausführung. Die Alternativen bleiben hypothetische Einzelmessungen.

Der Brier-Fehler ist das Mittel der quadrierten Differenz zwischen
geschätzter Wahrscheinlichkeit und dem Indikator für U − S > 0. Kleinere
Werte bedeuten hier geringere Fehler. Prognose und Trefferanteil sind
Mittelwerte auf derselben Fallmenge. Der Betragsfehler ist der mittlere
absolute Fehler in USD. Die letzten drei Spalten summieren in USD die
vermiedenen Verluste, die entgangenen Gewinne und deren Differenz gegenüber
dem sofortigen Drehen bei jedem Wechsel. Sie stellen keinen Kontogewinn dar.

**BTW mit allen vier Prognosen und messbarem Ergebnis**

| Modell | Fälle | Brier | Prognose | Trefferanteil | Betragsfehler | Nur schließen | Vermieden | Verpasst | Differenz |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Grundschätzung | 32 | 0,2035 | 0,2407 | 0,3125 | 0,08410 | 32 | 1,87784 | 0,89418 | 0,98366 |
| Spread | 32 | 0,2364 | 0,2642 | 0,3125 | 0,08813 | 25 | 1,58381 | 0,61263 | 0,97117 |
| CM/D | 32 | 0,2348 | 0,2462 | 0,3125 | 0,09584 | 28 | 1,41323 | 0,75974 | 0,65350 |
| Beide | 32 | 0,3036 | 0,1948 | 0,3125 | 0,11250 | 27 | 1,58401 | 0,72096 | 0,86305 |

**Dieselben Kriterien mit zeitlich überschneidungsfreien Bewertungsfenstern**

| Modell | Fälle | Brier | Prognose | Trefferanteil | Betragsfehler | Nur schließen | Vermieden | Verpasst | Differenz |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Grundschätzung | 22 | 0,1897 | 0,1965 | 0,2273 | 0,08058 | 22 | 1,13571 | 0,68062 | 0,45509 |
| Spread | 22 | 0,2249 | 0,2634 | 0,2273 | 0,08859 | 17 | 0,84168 | 0,54021 | 0,30147 |
| CM/D | 22 | 0,2124 | 0,2142 | 0,2273 | 0,09613 | 19 | 0,93360 | 0,54618 | 0,38742 |
| Beide | 22 | 0,2645 | 0,2121 | 0,2273 | 0,10553 | 18 | 0,84188 | 0,54618 | 0,29570 |

Die Grundschätzung hätte in allen 32 gemeinsamen Fällen nur geschlossen.
Sie unterschied somit keine lohnenden Wiedereinstiege. Die Zusatzmerkmale
verbesserten den Brier-Fehler auf keiner der beiden Vergleichsmengen.
Die Teilmenge ohne Überschneidungen verwendet weiterhin dieselbe Sitzung
und zum Teil dieselbe Trainingshistorie.

Insgesamt gab es für BTW 43 Grundschätzungen. Bei 35 davon war das Ergebnis
messbar. Viermal fehlte eine frühere Messung derselben Richtung. Zusätzlich
fehlte die passende Gruppe einmal beim Spread, zweimal bei CM/D und viermal
bei der Kombination. Bei UP blieb jede wirtschaftliche Prognose offen.

**Erste konkrete Wahl bei BTW.** Beim fünften Wechsel ergab ein einziger
früherer BUY-Fall eine Erwartung von −0,05311 USD. Die simulierte Wahl lautete
nur schließen. Das spätere U − S betrug −0,12554 USD. Beim sechsten Wechsel
ergab ein früherer SELL-Fall +0,05967 USD. Die Wahl lautete drehen, gemessen
wurden −0,36987 USD. Das zeigt, wie unsicher die ersten Einzelwerte sind.
Es wurde keine Mindestfallzahl oder neue Ausführungsregel festgelegt.

## Einzelbelege

Zeitwerte in Sekunden. Wartezeit gehört zum eigenen Einstieg ab dem ersten
Wechselimpuls. H und Halt vorab sind die beiden Prognosen. Signal nach und
Halt gemessen beziehen sich auf die nächste Auslösung bzw. Buchung.
Die Buchspalte zeigt die Abweichung vom Ziel in Sekunden. W kennzeichnet
einen weiteren Wechsel vor dem Endbuch, R eine Schutzwarnung. n zählt die
vorher verfügbaren wirtschaftlichen Messungen der Grundschätzung. Erwartung,
Ausstieg und Zusatzbeitrag stehen in der jeweiligen Kurswährung. Positive
Erwartung wählt U, sonst S. Ein Strich bezeichnet fehlende Messung oder Wahl.
Die Kennungen sind die ersten zehn Zeichen nach dem Präfix der Entscheidung.
S bedeutet nur Schließen, U die sofortige Umkehr. Zeitwerte und Beträge
sind für die Darstellung gerundet. Der JSON-Bericht enthält die ungerundeten
Einzelwerte sowie die Prognosen der drei Merkmalsvarianten.

### UP-USDT-SWAP · USDT

| Nr. | Entscheidung | Neu | Wartezeit | H vorab | Signal nach | Halt vorab | Halt gemessen | Buch | n | Erwartung | S − Halten | U − S |
|---:|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 1 | 3b3468315f | BUY | 380,101 | – | 47,001 | – | 55,326 | Kaltstart | 0 | – | – | – |
| 2 | 36a803b325 | SELL | 8,326 | – | 708,969 | – | 1085,885 | Kaltstart | 0 | – | – | – |
| 3 | d24df2e1cf | BUY | 376,915 | 47,001 | 21,877 | 55,326 | 475,692 | spät +428,471 | 0 | – | – | – |
| 4 | f92a7c190c | SELL | 453,815 | 708,969 | 981,164 | 1085,885 | 981,317 | spät +35,318 | 0 | – | – | – |
| 5 | 17a69960e3 | BUY | 0,153 | 34,439 | 140,934 | 265,509 | 141,097 | spät +5,932 | 0 | – | – | – |
| 6 | 7053f15bdf | SELL | 0,163 | 845,067 | 23,006 | 1033,601 | 100,772 | spät +768,906 | 0 | – | – | – |
| 7 | f3a0777cec | BUY | 77,766 | 47,001 | 18,384 | 141,097 | 62,587 | spät +15,251 | 0 | – | – | – |
| 8 | 74e2955c9d | SELL | 44,202 | 708,969 | 32,400 | 981,317 | 56,220 | spät +741,645 | 0 | – | – | – |
| 9 | 4557223161 | BUY | 23,820 | 34,439 | 186,723 | 101,842 | 1394,803 | spät +1359,956 | 0 | – | – | – |
| 10 | 54b588dad1 | SELL | 1208,081 | 370,684 | – | 541,044 | ≥ 229,326 | Ende | 0 | – | – | – |

### BTW-USD_UM_XPERP-311024 · USD

| Nr. | Entscheidung | Neu | Wartezeit | H vorab | Signal nach | Halt vorab | Halt gemessen | Buch | n | Erwartung | S − Halten | U − S |
|---:|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 1 | 9e1250d039 | BUY | 0,079 | – | 23,241 | – | 23,336 | Kaltstart | 0 | – | – | – |
| 2 | 0bd8dbb15c | SELL | 0,095 | – | 84,948 | – | 85,091 | Kaltstart | 0 | – | – | – |
| 3 | 9310d33c58 | BUY | 0,143 | 23,241 | 80,369 | 23,336 | 80,454 | +0,869 | 0 | – | -0,00080 | -0,05302 |
| 4 | f73bed6239 | SELL | 0,085 | 84,948 | 168,407 | 85,091 | 168,584 | +1,058 | 0 | – | 0,11914 | 0,05973 |
| 5 | 606f2853de | BUY | 0,177 | 51,805 | 51,922 | 51,895 | 52,039 | +1,417 W | 1 | -0,05311 | -0,09065 | -0,12554 |
| 6 | 11b322bd39 | SELL | 0,117 | 126,677 | 57,134 | 126,838 | 57,218 | +0,406 W R | 1 | 0,05967 | -0,31904 | -0,36987 |
| 7 | a2445796e0 | BUY | 0,084 | 51,922 | 19,793 | 52,039 | 19,871 | +1,743 W R | 2 | -0,09037 | -0,03782 | -0,09400 |
| 8 | 14afaf50d2 | SELL | 0,077 | 84,948 | 54,437 | 85,091 | 54,540 | spät +6,897 | 1 | 0,06010 | – | – |
| 9 | b207b83974 | BUY | 0,104 | 37,581 | 88,710 | 37,687 | 88,886 | +1,023 | 3 | -0,09163 | -0,04982 | -0,09518 |
| 10 | 3ab8584b56 | SELL | 0,176 | 71,041 | 39,932 | 71,155 | 40,016 | +4,577 W R | 2 | -0,15655 | -0,06057 | -0,10773 |
| 11 | 3bc3d487ff | BUY | 0,084 | 51,922 | 68,576 | 52,039 | 68,656 | +0,030 | 4 | -0,09279 | -0,08884 | -0,13122 |
| 12 | 5bb4e6cb9a | SELL | 0,080 | 57,134 | 441,661 | 57,218 | 441,869 | +0,662 | 3 | -0,14044 | 0,04858 | 0,00275 |
| 13 | 31575ef31b | BUY | 0,208 | 60,249 | 289,346 | 60,347 | 289,457 | +2,028 | 5 | -0,09696 | 0,04382 | -0,01897 |
| 14 | bbd43e8c1c | SELL | 0,110 | 71,041 | 315,634 | 71,155 | 315,743 | +1,330 | 4 | -0,10164 | 0,00660 | -0,03032 |
| 15 | fddb073634 | BUY | 0,110 | 68,576 | 420,854 | 68,656 | 420,982 | +1,108 | 6 | -0,08412 | -0,09125 | -0,12694 |
| 16 | caf6640541 | SELL | 0,128 | 84,948 | 182,297 | 85,091 | 182,435 | +0,304 | 5 | -0,08988 | 0,22729 | 0,19840 |
| 17 | 0036aed17f | BUY | 0,137 | 74,472 | 155,916 | 74,555 | 156,113 | +1,546 | 7 | -0,09101 | 0,03512 | -0,00179 |
| 18 | 9ea66a8252 | SELL | 0,197 | 126,677 | 237,218 | 126,838 | 237,354 | +0,129 | 6 | -0,04104 | -0,04558 | -0,09172 |
| 19 | 77581e3a92 | BUY | 0,136 | 80,369 | 403,572 | 80,454 | 403,705 | +3,333 | 8 | -0,07882 | 0,01501 | -0,01352 |
| 20 | 5ae8ab798f | SELL | 0,133 | 168,407 | 577,825 | 168,584 | 577,965 | +0,240 R | 7 | -0,04862 | 0,17391 | 0,13444 |
| 21 | 66f9d9f0b6 | BUY | 0,140 | 84,540 | 122,113 | 84,670 | 122,276 | +0,592 | 9 | -0,07133 | 0,03482 | 0,00277 |
| 22 | bf1f7abd30 | SELL | 0,164 | 175,352 | 108,412 | 175,509 | 108,557 | +4,953 W | 8 | -0,02513 | -0,05877 | -0,09439 |
| 23 | 2b46d2819f | BUY | 0,145 | 88,710 | 250,536 | 88,886 | 251,069 | +0,988 | 10 | -0,06385 | 0,01021 | -0,02421 |
| 24 | a2a563b3b6 | SELL | 0,533 | 168,407 | 242,613 | 168,584 | 242,759 | spät +6,022 | 9 | -0,03291 | – | – |
| 25 | f4b26fd538 | BUY | 0,146 | 105,411 | 36,008 | 105,581 | 36,156 | spät +11,008 | 11 | -0,06046 | – | – |
| 26 | d14950e5b3 | SELL | 0,148 | 175,352 | 145,866 | 175,509 | 145,997 | spät +7,012 | 9 | -0,03286 | – | – |
| 27 | f5fb2e07a0 | BUY | 0,130 | 88,710 | 173,867 | 88,886 | 173,991 | +1,157 | 11 | -0,06016 | -0,04992 | -0,09435 |
| 28 | a1f92cbdea | SELL | 0,124 | 168,407 | 320,851 | 168,584 | 321,030 | +1,220 | 9 | -0,03270 | 0,18111 | 0,14041 |
| 29 | 2de91ad0db | BUY | 0,179 | 105,411 | 61,590 | 105,581 | 61,721 | +0,037 W | 12 | -0,06221 | -0,00300 | -0,03831 |
| 30 | 83b6ac556e | SELL | 0,131 | 175,352 | 124,159 | 175,509 | 124,285 | +1,825 W | 10 | -0,01526 | 0,05577 | 0,02052 |
| 31 | d589b1193f | BUY | 0,126 | 88,710 | 44,718 | 88,886 | 44,941 | +4,782 W R | 13 | -0,06054 | -0,05943 | -0,10311 |
| 32 | c737a4ebe6 | SELL | 0,223 | 168,407 | 65,829 | 168,584 | 65,953 | +1,444 W R | 10 | -0,01523 | -0,15452 | -0,19254 |
| 33 | d496e41323 | BUY | 0,124 | 84,540 | 374,427 | 84,670 | 374,552 | spät +13,059 | 14 | -0,06344 | – | – |
| 34 | 8296ac7039 | SELL | 0,125 | 157,137 | 35,397 | 157,290 | 35,521 | +0,900 W R | 12 | -0,02749 | 0,04138 | -0,00020 |
| 35 | 7856ff9ea2 | BUY | 0,124 | 88,710 | 47,868 | 88,886 | 48,126 | +0,005 W R | 14 | -0,06470 | -0,08844 | -0,13167 |
| 36 | 447cf17833 | SELL | 0,258 | 145,866 | 124,105 | 145,997 | 124,246 | +0,574 W | 12 | -0,02760 | 0,07586 | 0,03877 |
| 37 | 2710b23c41 | BUY | 0,141 | 84,540 | 62,532 | 84,670 | 62,680 | +0,004 W R | 15 | -0,06876 | -0,05283 | -0,08955 |
| 38 | 0634ad1aa8 | SELL | 0,149 | 135,013 | 319,096 | 135,141 | 319,260 | +0,001 | 14 | -0,02072 | 0,14513 | 0,10236 |
| 39 | bb6d2c4e57 | BUY | 0,164 | 80,369 | 62,903 | 80,454 | 63,011 | +0,585 W | 16 | -0,06927 | -0,00480 | -0,03959 |
| 40 | f9df36a3ff | SELL | 0,108 | 145,866 | 133,817 | 145,997 | 133,968 | +2,876 W | 15 | -0,01242 | 0,07796 | 0,04088 |
| 41 | 6f1f44a347 | BUY | 0,150 | 74,472 | 176,120 | 74,555 | 176,271 | +1,152 | 17 | -0,06722 | 0,24472 | 0,20460 |
| 42 | c0bc8525bd | SELL | 0,151 | 139,842 | 25,475 | 139,982 | 25,614 | spät +5,312 | 16 | -0,00920 | – | – |
| 43 | 03c33b7181 | BUY | 0,139 | 80,369 | 25,238 | 80,454 | 25,375 | +0,221 W | 18 | -0,05317 | -0,02161 | -0,06570 |
| 44 | 3908b87d04 | SELL | 0,137 | 133,817 | 28,212 | 133,968 | 28,351 | +1,248 W R | 16 | -0,00923 | -0,21529 | -0,26249 |
| 45 | e9c6b899ba | BUY | 0,138 | 74,472 | 188,838 | 74,555 | 188,992 | +1,192 | 18 | -0,05331 | 0,03282 | 0,01103 |
| 46 | c6c7473e6e | SELL | 0,154 | 128,988 | 55,368 | 129,127 | 55,510 | Ende | 17 | -0,02442 | – | – |
| 47 | 7746db79b2 | BUY | 0,142 | 80,369 | – | 80,454 | ≥ 18,192 | Ende | 20 | -0,05117 | – | – |

## Nachprüfung

```sh
./scripts/pt -m scripts.ops.compare_slot_signal_horizon_v1 "$SCHRITT_09_ARCHIV" \
  --sha256 7437e043ebae1eb333f7bf07de55e7ddc1d3673a10c611d55cef0bd05611047f
```

Der Aufruf benötigt das lokale komprimierte JSON-Archiv aus Schritt 09 und
die zugehörigen Originale der beiden Sitzungen. Er liest beide Sitzungen,
prüft je zwei Rechnungen auf Gleichheit und gibt Einzelwerte und Prüfsummen
auf der Standardausgabe aus. Die [Tests](../../../tests/ops/test_slot_signal_horizon_v1.py)
prüfen zusätzlich vorgezogene Daten, geänderte Folgepreise, Gleichstände,
fehlende Daten und widersprüchliche Belege.

| Bezug | Kennung |
|---|---|
| UP · historischer Stand | `e34039a59dd103eebd94be3963ad400326d7dfef` |
| BTW · historischer Stand | `6fe834f15da0463bb7d5fc876462f0a1ec0d6f57` |
| Diagnose | `43305462c523aea17c1cea5956770999f38b160f0920751c781ea874532b56c4` |
| Berichtskörper | `d20825b676feaa0f22cfbc67c07b34da244e68995a7a6836b52348bfd6ee7810` |

Die Kennung bezeichnet die lokale Diagnose mit den direkt gebundenen
Quellen. Eine vollständige unabhängige Experimentfreigabe steht aus.
Vor einer Übernahme müssen die Methode vor neuen Sitzungen festgelegt,
auch nicht gebuchte Chancen erfasst und die getrennten Folgeverläufe
nach abweichenden Entscheidungen geprüft werden. Keine der hier berechneten
Wahlen hat einen Handels- oder Lernzustand verändert.
