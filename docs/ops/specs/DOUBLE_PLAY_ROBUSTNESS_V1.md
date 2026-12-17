---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_ROBUSTNESS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 16 · Belastbarkeit der beiden Paper-Verläufe

**Beide Paarentscheidungen vom 16.12.2026 bleiben abgelehnt.** Für UP
endet der gemeinsame Nachweis beim Veto. Für BTW stimmen alle elf
formalen Vergleichsmerkmale, doch es fehlen unabhängige Prüfdaten.
Kein Rang, kein Austausch der Strategie und kein Eintrag in einen Lernspeicher.

## Was die Messung zeigt

| Sitzung und Konto | Pakete | Ausführungen mit Schlussbewertung | Umsatz | Gebühren | Netto | maximaler Rückgang |
|---|---:|---:|---:|---:|---:|---:|
| UP · immer drehen · USDT | 187 von 241 | 7 | 306,6010 | 0,15330050 | offen | 0,054761 bis Veto |
| UP · Prognose · USDT | 241 | 4 | 142,9830 | 0,07149150 | −0,41049150 | 0,030794 |
| BTW · immer drehen · USD | 4.031 | 49 | 2.002,3088 | 1,00115440 | −1,30695440 | 0,098489 |
| BTW · Prognose · USD | 4.031 | 5 | 175,1475 | 0,08757375 | −0,74687375 | 0,029875 |

Die letzte BTW-Bewertung des Vergleichskontos enthält einen simulierten
Verkauf oder Rückkauf auf einer Kontokopie. Es gibt 48 gebuchte
Ausführungen und eine zusätzliche Bewertung. Die Prognose ist bei BTW
in 3.896 von 4.031 Intervallen bereits ohne Position. Ihr geringerer
Verlust geht mit viel weniger Umsatz und Marktzeit einher. Der Unterschied
der Gebühren allein beträgt 0,91358065 USD, die Nettodifferenz nur
0,56008065 USD. Ohne die Gebührenkomponente ergibt sich somit eine
Differenz von −0,35350000 USD. Die Ausführungspreise enthalten weiterhin
die Wirkung des Buchs. Weder der Betrag noch der geringere Rückgang
belegen einen Prognosevorteil.

## Vom Ursprung zur Entscheidung

1. Der [Leser](../../../scripts/ops/prepare_double_play_robustness_v1.py)
   prüft die Anker aus 11, 13, 14 und 15, die gebundenen Quellen und die
   Archive 07 bis 09. Er baut [Schritt 15](DOUBLE_PLAY_PATHS_V1.md)
   einschließlich Kontrollpfaden neu auf. Abweichende Inhalte brechen
   die Rechnung vor dem Vergleich ab.
2. Die [Auswertung](../../../src/experiments/double_play_robustness_v1.py)
   ordnet die Marktdaten jedem Ereignis zu. Sie liest auch das
   Eröffnungsbuch über die Prüfsumme im Eröffnungsplan. Sie prüft
   Menge, Seite, Umsatz, Gebühr, Mark, zeitliche Folge, Bestand,
   gebundene und freie Mittel. Herkunft der [Vertragswerte](DOUBLE_PLAY_COMPARISON_V1.md)
   sind UP-USDT-SWAP bei `e34039a59` und BTW-USD_UM_XPERP-311024 bei
   `6fe834f15`. Beide haben Tick 0,0001 und historischen Paper-Gebührensatz
   0,0005 je Umsatzeinheit. Kontraktfaktor 10 bzw. 1 und Anfangskapital
   25,0304 USDT bzw. 25 USD stammen aus der jeweiligen Sitzung.
3. Je Konto entsteht ein eigener [SL04-Beleg](CANONICAL_ROBUSTNESS_SUITE_V1.md).
   Die Versuchskennung bleibt an Schritt 11 gebunden. Die Referenz aus
   15, der Pfadinhalt, die Messungen und die Prüffassung aus 16 werden
   erneut auf Zuordnung geprüft. Je Konto liegen 20 Pflichtprüfungen,
   ein Schutz gegen Aufwertung durch eine Einzelkennzahl und sechs
   zurückgestellte Verfahren vor. Im JSON stehen unter `sessions` je
   Konto `arms → baseline oder candidate → details, observations, sl04, checks`.
4. Erst danach liest [SL05](CANONICAL_COMPARISON_SSOT_V1.md) die beiden
   Belege. Bei `ab25a5a8b` prüft der Vertrag Daten, Aufteilung, Gebühren,
   Slippage, Funding, Risiko, Portfolio, Prüffassung, Kennzahlendefinition,
   Zeitraum und Instrumentuniversum. UP liefert `time_horizon:MISSING`.
   Bei BTW bedeutet `COMPARABLE` übereinstimmende Bedingungen. Die
   übergeordnete Entscheidung bleibt in beiden Fällen
   `COMPARISON_REJECTED`. Auch die Zufallskontrolle aus 15 hat eine
   andere Exposition. Der Leser ist auf diese bereits gesehenen Daten
   beschränkt und kann keine Freigabe erteilen.

## Zahlen, Einheiten und Unsicherheit

Pro Paket gilt die Veränderung des marktbewerteten Eigenkapitals geteilt
durch das vorherige Eigenkapital. Der erste Wert enthält die Eröffnung,
der letzte bei vollständigem Pfad die Schlussbewertung. Keine künstliche
Fortschreibung hinter dem Veto. Die Ereignisabstände sind ungleich.
Sharpe ist Mittelwert durch Stichprobenstandardabweichung, Sortino
Mittelwert durch quadratisches Mittel der negativen Anteile einschließlich
Nullen. Beide bleiben ohne Annualisierung. Rückgang ist der größte
relative Verlust vom bisherigen Hoch einschließlich Start. Profitfaktor
ist das Verhältnis der positiven zur absoluten negativen Renditesumme.
Extremverlust ist die größte negative Einzelrendite als Betrag.
Umsatz, Gebühren und zusätzliche Slippage sind durch Startkapital
normiert. Exposition misst Marktsekunden je verstrichener Sekunde,
Regimekonzentration den größten Paketanteil einschließlich Flat.
Paketanzahl ist keine Anzahl unabhängiger Versuche. Funding- und
Außerstichprobenstabilität bleiben überall offen. Nur die BTW-Prognose
hat ein vollständiges Raster für Parameterstabilität. Damit sind
11, 11, 11 und 12 der 14 SL04-Felder berechnet.

Die folgenden Konstanten entstammen der [zentralen Prüfroutine](../../../src/experiments/canonical_robustness_suite_v1.py)
bei `9397d04a3`. Der Commit belegt die übernommenen Definitionen.
Eine empirische Kalibrierung auf diese beiden Instrumente ist nicht
belegt. Die Werte dienen ausschließlich dazu, die bestehende
Forschungsdiagnose nachvollziehbar zu reproduzieren. Die zusätzlich
gewählten Störungen prüfen jeweils eine beobachtete Gebühr, einen
handelbaren Preisschritt, eine Buchstufe, ein Lot oder das nächste Buch.
Sie messen lokale Empfindlichkeiten ohne Wahrscheinlichkeitsaussage.

| Nr. | Prüfung und tatsächliche Verwendung |
|---:|---|
| 1 | Die automatische Aufteilung 0,50 Training und 0,25 Validierung mit Resttest bleibt gesperrt. Schritt 11 registrierte nur bekannte Daten. Mindestgrößen 16 Beobachtungen und 4 je Teil ersetzen keinen Abschlusstest. |
| 2 | Erneute Auswahl gemäß Abschnitt unten. Kein unabhängiges Trainingsfenster. Zusammenbruch bei positiver Trainings-Sharpe und Testwert unter dem 0,5-Fachen wäre ein SL04-Verstoß. |
| 3 | SL04 verwendet Fenster und Schrittweite 8. Durch die Länge des Trainings bleibt nur der letzte Achterblock. Die fortlaufenden Einzelfehler stehen getrennt unter `clocks`. |
| 4 | Alle 159 Fenster aus 53 gemeinsamen Ausstiegen neu berechnet. Nur bereits vor Beobachtung bekannte Ziele gelangen ins Training. Getrennt ausgewiesene überschneidungsfreie Testfälle je 30/60/180 Sekunden ergeben UP 0/1/0 und BTW 34/32/21. Ein unabhängiger Schnitt fehlt. |
| 5 | Kein vorab begründeter Sperrabstand. Der strikte Zeitvergleich begründet keinen zusätzlichen Abstand. |
| 6 | Je Konto 16 Stichproben der Paketlänge mit Zurücklegen. Seed 0 stammt aus der Versuchsidentität. Hier initialisiert er den Zufallszahlengenerator. Das 5. Perzentil der Sharpe wird gegen −1 geprüft, der Median mitgespeichert. 16 Ziehungen erlauben keine belastbare Schätzung seltener Ereignisse. |
| 7 | Wie 6 mit zusammenhängenden Blöcken der Länge 5 innerhalb der Sitzung. Keine unabhängigen Sitzungsblöcke verfügbar. |
| 8 | Die bereits in 14 vorhandenen Randwerte 30 und 180 Sekunden erhalten eigene Konten um den registrierten Wert 60. Bei vollständiger Reihe prüft SL04 maximal 0 Vorzeichenwechsel und maximal 0,5 relative Abweichung vom Zentrum. Immer drehen benötigt keinen Prognoseparameter. |
| 9 | Eine zusätzliche tatsächlich berechnete Gebühr pro Ausführung bei unveränderter Menge. |
| 10 | Ein zusätzlicher ungünstiger Tick mal Kontraktzahl mal Faktor. Bereits im Buch enthaltene Preiswirkung bleibt einmal erfasst. |
| 11 | Pro offenem Bestand Richtung, Nominalwert, nächste Fälligkeit, verbuchtes Funding und kombinierte Ausstiegsreserve nachvollzogen. Keine Fälligkeit erreicht. Kein belegter Zinsschock, Periodensatz oder späterer Zahlungsfluss. |
| 12 | Erstes späteres Buch nach Fill, Kenntniszeit ab Buchzeit und gleiche Fundingperiode. 64 von 65 Neubepreisungen möglich. Für die Schlussbewertung fehlt das Folgebuch. Kein neuer verzögerter Kontoverlauf. |
| 13 | Abstand mal 10.000 durch Mark für das Signal, durch Buchmitte für Liquidität. Bid um einen Tick abwärts, Ask um einen aufwärts. Umsatz und Gebühr neu berechnet. |
| 14 | Beste Stufe beider Seiten entfernt, Hin- und Rücktiefe geprüft. Mit einem Lot zu wenig verweigert das Buch die vollständige Ausführung. Keine erfundene Teilbuchung. |
| 15 | In der Mitte einmal Rendite auf −0,2 setzen, im Fünferfenster mit 1,2 multiplizieren oder einmal 0,2 abziehen. SL04-Grenze 0,9 für maximalen Rückgang. Separat Stopdurchschlag je offener Position. Kein garantierter Ausstiegskurs. |
| 16 | Pro Ausführung eine fehlende Ask-Seite in einem separaten Testlauf, ein Ausfall je Paketreihe einschließlich Eröffnung. Der Buchleser sperrt vor der Merkmalsbildung. |
| 17 | Je Ausführung einmal gesperrter Spread und einmal Preis um einen halben Tick außerhalb des Rasters. Beide Fehler verhindern die Buchbildung. Keine Aussage über plausibel aussehende falsche Kurse auf dem Raster. |
| 18 | Regime vor Wechsel oder vorher bereits Flat. Schwächste Gruppen und Mittelwerte stehen in `details.regimes`. SL04 fordert je beobachteter Gruppe mindestens 0,15 Anteil. |
| 19 | Je Paket adverse Markbewegung um 0,2 des Nominalwerts, gebuchte Marge unverändert. SL04 prüft den Rückgang der gestressten Reihe gegen 0,9. Kein simultanes Portfolio und keine Liquidationssimulation. |
| 20 | Je Sitzung ein registriertes Paar, vier Schätzer, drei Horizonte und sechs Pfade einschließlich Kontrollen. Bonferroni ist vorgesehen. Vollständige Suchfamilie, vorab festgelegtes Fehlerniveau und belastbare p-Werte fehlen. |

Bei den Kostenprüfungen greift der Schwellenvergleich mit dem 0,5-Fachen
nur bei positiver Ausgangs-Sharpe. Hier sind alle vier Werte negativ.
Ein technisches PASS liefert deshalb keinen Nachweis verkraftbarer Kosten.

| Zusätzlicher Effekt bei festgehaltenen Mengen | Gebühr | Slippage | Spread | Tiefe |
|---|---:|---:|---:|---:|
| UP Vergleich bis Veto · USDT | −0,15330050 | −0,4050 | −0,40498450 | −0,37196800 |
| UP Prognose · USDT | −0,07149150 | −0,1880 | −0,18800000 | −0,15498350 |
| BTW Vergleich · USD | −1,00115440 | −0,0578 | −0,05780000 | −0,91952370 |
| BTW Prognose · USD | −0,08757375 | −0,0050 | −0,00500000 | −0,07240960 |

Jede Spalte ist ein eigener Versuch. Keine Addition der vier Spalten.
In den 80 Zeilen der Prüftabelle sind 38 rein diagnostisch, 31 offen,
8 betreffen die erwartete Abweisung künstlicher Fehler und 3 verletzen
die Regimevorgabe. SL04 zählt jede positive injizierte Fehlerzahl als
FAIL. Diese acht Meldungen beziehen sich auf die absichtlich beschädigten
Eingaben. Die drei Regimeverstöße betreffen UP mit 24 bullischen
Intervallen von 187 bzw. 13 von 241 und BTW Prognose mit 63 bärischen
und 72 bullischen von 4.031. Alle vier SL04-Gesamturteile lauten FAIL.

## Zeitliche Auswahl und offene Nachweise

Der [vorhandene Auswahlpfad](../../../src/experiments/scheduled_learning_cycle_v1.py)
bei `06ed71ed9` kann frühere abgeschlossene Raster auswerten. Die alte
pauschale Meldung über einen fehlenden Runner reicht als Ursachenangabe
nicht aus. Der Abgleich über Fall, Quelle und Ketteninhalt ergibt bei UP
10 und bei BTW 42 Rückgaben mit `BLOCKED_MISSING_CAPABILITY` und leerer
Fensterliste. Bei fünf weiteren BTW-Fällen fehlt die Rückgabe ganz.
Die identischen Startzeiten innerhalb jeder Gruppe liegen am 15. bzw.
14. Dezember um 00:01 UTC. Die jeweiligen Rechnungen wurden erst am
16. bzw. 15. Dezember fertig. Kein Raster war vor dem nächsten
Testbeginn in derselben Gruppe abgeschlossen.

Die Forschungsraster für gleitende Durchschnitte 5/50, 20/50 und 30/50
bleiben von den Paper-Signalen getrennt. Nur das jüngste zuvor abgeschlossene
Raster derselben Gruppe kommt infrage. Die [Auswahl](../../../src/backtest/walkforward.py)
priorisiert höhere Sharpe, geringeren Rückgang, höhere Rendite und zuletzt
die registrierte Reihenfolge. Die erste registrierte Kombination bleibt
festes Vergleichsmodell. Die Auswahl wird vor Zugriff auf die späteren
Ergebniswerte gehasht. Das ist eine nachgerechnete Auswahlregel.
Historische Vorab-Fixierung lässt sich nachträglich nicht erzeugen.
Die [Gegenproben](../../../tests/ops/test_double_play_robustness_v1.py)
prüfen Neuauswahl, Zeitgleichheit, überlappende Tests, fehlende Fenster
und nachträglich neu gehashte Ergebnisse.

Für die Paper-Variante werden separat die bereits vorliegenden
[Prognosen](DOUBLE_PLAY_FORECAST_V1.md) erneut am Verbraucher gelesen.
Bei UP ergeben 30 und 60 Sekunden jeweils −0,41049150 USDT, bei 180
Sekunden endet der Pfad am Veto. Bei BTW ergeben sich −0,61209415,
−0,74687375 und −0,85402575 USD. Die größte relative Abweichung der
Paket-Sharpe vom 60-Sekunden-Zentrum beträgt 0,0950581. Die paarweise
Auswertung einzelner Zielwerte über alle drei Horizonte hat bei UP
keine gemeinsame auswertbare Entscheidung, bei BTW 27. Diese Fenster
werden nicht zum Kontoverlauf summiert. Der Haupthorizont bleibt 60.

Für Deflated und Probabilistic Sharpe fehlen eine tragfähige unabhängige
Stichprobe und für die Auswahlkorrektur die Versuchshistorie. Für PBO
und CPCV fehlen trennbare Blöcke mit vorab geregelter Bereinigung und
Sperrabstand. White Reality Check und SPA benötigen vollständige
gemeinsame Verlustdifferenzen der Suchfamilie. Die sechs Verfahren
bleiben im Beleg als blockiert sichtbar. Für eine erneute fachliche
Prüfung braucht es vorab getrennte spätere Sitzungen derselben Gruppe,
registrierte Auswahl und Sperrregel, hinreichende Kosten-, Funding- und
Latenzdaten und eine kontrollierte Vergleichsfamilie.

## Wiederholung

Die Auswertung ist explorativ. Beim Entwickeln wurden bereits bekannte
Pfade mit temporären Regelbelegen geprüft. Die Archivfassung bindet
den anschließenden vollständigen Lauf an Quellen, Regeln und den
unabhängig übergebenen Inhaltsanker. Die Zeitangabe wird beim Nachrechnen
aus dem gebundenen Bericht übernommen. Die Eingaben bleiben unverändert.
`--issue` erzeugt separat eine neue Prüffassung vor einer neuen Messung.
Der folgende Aufruf liest die vorhandene Fassung und prüft das vollständige
Ergebnis anhand der lokalen Archivdateien und Originalquellen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_robustness_v1 \
  "$STEP07" "$STEP08" "$STEP09" "$PLAN11" "$GZ13" "$GZ14" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024 \
  --trusted-forecast f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616 \
  --rules "$RULES15" --trusted-rules f06dabb72c91787840cf1a7d20b2557e1bb29a523c72ec64b4c2a5cbb9365fad \
  --paths "$GZ15" --trusted-paths c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34 \
  --protocol "$RULES16" --trusted-protocol 28f0cc32c71d116bb7d71b5e2ea6586ebb52a08339d249160feebdb5b28c2e8e \
  --verify "$GZ16" --trusted-robustness ad8123c5d72cf75dbb7e26172a1350bcb00eeaae8df08769f529646c12bcdc71
```
