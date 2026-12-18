---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_EFFECT_PORTFOLIO_I38_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I38 · Gemeinsame Kapitalwirkung der ersten vergleichbaren Paper-Wahl

Ausgangspunkt ist [I37](DOUBLE_PLAY_EFFECT_RISK_I37_V1.md) auf
`6f7bc25e7`. Der [Leser](../../../src/experiments/double_play_effect_portfolio_v1.py)
prüft, wie sich die Wirkung der ersten Nettomessung verändert, wenn eine
zweite Komponente dasselbe Buch und Verlustbudget beansprucht. Die
Untersuchung betrifft ein einzelnes gemeinsames Fenster. Die zweite
Komponente startet darin mit ihrer ungenutzten Zuteilung. Es wird keine
zweite laufende Handelsposition eingerichtet.

## Quellen und Anschluss

- [Schritt 20](DOUBLE_PLAY_PORTFOLIO_V1.md) aus `31293b74f` unterscheidet
  zwischen zuletzt gebuchter und aktuell am Mark bewerteter Margin.
  [Schritt 38](DOUBLE_PLAY_PORTFOLIO_EFFECT_V1.md) aus `57c47f742`
  prüft Gruppen und Einzelkontrollen mit identischem Kapitalrahmen.
- [I13](DOUBLE_PLAY_SYNCHRONIZED_PORTFOLIO_I13_V1.md) aus `ad358ae0b`
  liefert die gemeinsame Abrechnung. [I25](PORTFOLIO_LEARNING_I25_V1.md)
  aus `afff27c88` ergänzt die vollständige Rücklesung. Das Journal
  des I34-Abrufs enthält den Verweis auf den damals geprüften
  Portfoliobericht in der zugehörigen Modellvorlage. I38 liest ihn über
  diese Bindung und reproduziert ihn aus Versuchsplan, Beobachtungen
  und Kontoauskünften. Der frühere Bericht belegt keine neue Buchung.
- Beim [I25-Archivleser](../../../scripts/ops/verify_portfolio_learning_i25_v1.py)
  scheiterte die Neuberechnung an einem Aufruf von `same_results`.
  Seit `84094ce9e` liegt die Prüfung beim
  [Schritt-19-Leser](../../../scripts/ops/prepare_double_play_regime_v1.py).
  Der Aufruf verwendet jetzt `verify_replay` mit der ursprünglichen
  Prüfsumme. Siegel und Archive blieben unverändert.
- Die ältere I37-Testkombination verwendet in beiden Bereichen 0,001
  Taker-Gebühr, aber unterschiedliche Identitäten für Gebühren,
  Slippage und Funding. I38 sperrt das Zusammenführen. Die positive
  Gegenprobe verwendet bereits vor der Registrierung übereinstimmende
  Modelle. Sie ist eine eigene synthetische Probe.

## Was die Entscheidung erreicht

1. Der externe Plan bindet die erste Messung, Sitzung, Instrument,
   Währung, Pool, Priorität, feste Zielmenge der zweiten Komponente,
   Stopabstände und Rückstellungen. Er muss ab Kenntnis der ersten
   Messung und vor Empfang des ersten Folgeausstiegs vorliegen.
   Die erste Komponente hat Buchpriorität. Beide verwenden dasselbe
   lineare Instrument, dieselbe Kontrakteinheit und dasselbe Kostenmodell.
   Ein Wechsel der Modell- oder Poolidentität sperrt die Prüfung.
2. Der Leser wählt das erste von I35 erreichte Paar. Eine fehlende
   zweite Schätzung, ein Schutzveto, ein ungeklärter Wechsel oder
   eine offene Endbewertung begründen keinen Nullgewinn. Ein späteres
   günstigeres Paar ersetzt das erste Paar nicht. Die mechanische
   Prüfung bleibt an die gelieferten Distanzen aus I37 gebunden.
3. Das Konto wird bis vor den Fill aus der ursprünglichen Eröffnung
   und allen tatsächlich fortgeführten Umkehrungen rekonstruiert.
   Frühere Bewertungen auf Kopien gehen nicht in das Startkapital ein.
   Vor d4 lauten die letzten gebuchten Sicherheiten 12,8 USD, die
   aktuelle Margin 12,2 USD und die Equity 57,957 USD. Mit 100 USD
   ungenutztem Kapital der zweiten Komponente beginnt jede Gegenprobe
   bei 157,957 USD. Frühere Verluste werden nicht zurückgesetzt.
4. Die beiden Entscheidungen laufen jeweils gemeinsam und unter
   Weglassen je einer Komponente. Frei bleibende Zuteilungen bleiben
   ungenutzt. Die [I13-Abrechnung](../../../src/experiments/double_play_synchronized_portfolio_v1.py)
   verbraucht pro Buchseite und Preisstufe nur die noch verfügbare
   Menge. Ein neuer Vergleich beginnt wieder mit dem vollen Buch.
   Jeder Mark und jedes Buch stammen aus demselben I35-Marktpaket.
   Der Empfang der Eröffnungsdaten liegt in der Probe bei Sekunde 870,
   die Ausführung bei 872, der Endempfang bei 932. Die Messung liegt
   bei 935 vor. Zwischenpunkte müssen zum ganzsekündigen Raster passen.
   Fehlende Tiefe, ein berührter Stop, eine unklare Funding-Grenze oder
   ein versetztes Raster verhindern eine vollständige Rechnung.
5. Die gebuchte Margin ändert sich erst beim Fill. Zu ihr kommen
   Rückstellungen für Schlussgebühr, Ausführung und Funding.
   Die aktuelle Margin muss ebenfalls gedeckt sein. Das offene
   Verlustbudget ergibt sich aus dem signierten Abstand zum Stop mal
   Basisposition zuzüglich Rückstellungen. Am Ende schließt die
   Bewertungskopie. Die produktive Reservierung bleibt unberührt.
6. Ohne gesondert verankerte, abgeglichene Kontoauskunft liefert
   `evaluate` den erwarteten Verlauf mit `WAIT_SHARED_STATEMENT`.
   Die Rücklesung vergleicht jeden Zeitpunkt, beide Mitglieder,
   Konten, Buchungen und Kontrollpfade. Eine passende Summe genügt
   nicht. Erst dann ermittelt der bestehende Vergleich die gemeinsame
   Wirkung. Eine Budgetüberschreitung lässt die Zahlen sichtbar,
   sperrt aber den verwendbaren Forschungswert.
7. `follow` übernimmt den festen Plan und die automatische Wiederholung
   von I36 und I37. Neue Fenster und nachgereichte Kontoauskünfte
   ersetzen den jeweiligen Stand. `verify` berechnet die Kette aus den
   Eingaben neu. Die unabhängige Aufbewahrung der Prüfsummen, die
   Ausgabezeit und die Echtheit der Auskunft bleiben beim Lieferanten.
   Die Tests erzeugen ihre Auskünfte ausdrücklich synthetisch.

## Wirkung im gemeinsamen Buch

Bei d4 verkauft die erste Komponente zwei Kontrakte für die Umkehr
oder einen zum Schließen. Zum Preis 121 sind zwei verfügbar. Die zweite
Komponente verkauft einen weiteren Kontrakt und erhält je nach Wahl
120 oder 121. Am Ende ist zum Kaufpreis 116 nur ein Kontrakt verfügbar.
Nach der Umkehr bezahlt die zweite Komponente daher 117.

| Gemeinsame Rechnung in USD | Mit I34, Umkehr | Ohne I34, Schließen |
|---|---:|---:|
| Reserviert nach Fill | 26,400 | 13,200 |
| Frei nach Fill | 127,195 | 142,515 |
| Verbleibendes Verlustbudget | 18,000 | 34,000 |
| Brutto aus Markbewegung | 14,000 | 7,000 |
| Ausführungsaufwand | 7,000 | 3,000 |
| Gebühren | 0,595 | 0,358 |
| Netto im gemeinsamen Fenster | 6,405 | 3,642 |

Der gemeinsame Effekt beträgt +2,763 USD. Allein bleibt der Effekt
der ersten Komponente +4,763 USD und der isolierte Unterschied der
zweiten null. Die gemeinsame Buchnutzung erklärt −2,000 USD.
Die zusätzliche Kapitalbindung beträgt 13,200 USD. Mit der sofortigen
Equity-Differenz von −2,120 USD sinken die freien Mittel um 15,320 USD.
Bei ausreichender Tiefe verschwindet der Unterschied zur Einzelrechnung.

Die [Cap23-Regel](../../../src/ops/single_selected_future_policy_v1/policy_v1.py)
erlaubt eine gleichzeitige Position. Der gemeinsame Umkehrarm enthält
zwei getrennte Modellpositionen und überschreitet diese Grenze.
Die Rechnung bleibt ein isolierter Forschungsversuch. Sie ergibt
weder eine produktive Zuteilung noch eine Freigabe für eine Folgeorder.

## Prüfung und Grenzen

Die [64 Tests](../../../tests/ops/test_double_play_effect_portfolio_v1.py)
und 1.426 bestehende Tests bestanden. Ein zweiter Prozess reproduzierte
die Kapitalwirkung ohne gespeicherte I34-Kopie bei unverändertem Journal.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_effect_portfolio_v1.py
./scripts/pt -B -m scripts.ops.verify_portfolio_learning_i25_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
```

Der I25-Bericht hat die Prüfsumme
`d9181ca63ff42f57c1bae116bc5d32ff32d1562f938210111ce29bc1a51876cf`.
Von 18 historischen Paaren überlappen acht Fenster und vier Messspannen.
Sechs gleiche Markzeitpunkte ergeben null gemeinsame Lesezeitpunkte.
151 von 171 Kurvenpaaren sind identisch. Es gibt nur drei verschiedene
Kurven. Der [I32-Abgleich](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md)
bleibt an `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
gebunden. Ein unabhängiger Nachweis der gemeinsamen Wirkung fehlt weiterhin.
