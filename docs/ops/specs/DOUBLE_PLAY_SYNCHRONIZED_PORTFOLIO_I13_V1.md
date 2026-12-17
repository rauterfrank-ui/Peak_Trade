---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_SYNCHRONIZED_PORTFOLIO_I13_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I13 · Gemeinsame Kapitallast und Beitrag der Einzelkomponenten

Ausgangsstand 3ff327ffd vom 17.12.2026. Der [Archivleser](../../../scripts/ops/prepare_double_play_synchronized_portfolio_v1.py)
reproduziert die Einzelkonten und ihre Grenzen. Die [Offline-Prüfung](../../../src/experiments/double_play_synchronized_portfolio_v1.py)
verarbeitet einen separat vorgebundenen Versuch. Kein Start, Kapitaltransfer,
Training, Suchlauf oder Eingriff in die laufende Auswahl.

## Herkunft und Abgleich

[Schritt 20](DOUBLE_PLAY_PORTFOLIO_V1.md) aus 31293b74f prüft die
Erstbindung, jeden Ersatz der Reservierung und die jeweilige Buchseite.
[Schritt 38](DOUBLE_PLAY_PORTFOLIO_EFFECT_V1.md) aus 57c47f742 trennt
Zeitüberschneidung, Einzelbeitrag und gemeinsame Wirkung. Die Schritte
06–09, 13, 18–20 und die acht Eingabedateien aus 38 werden über die
bisherigen Leser geprüft. Die 12 Jobs der drei alten Gruppen ergeben
18 Paare. Acht Fenster überlappen, vier Messspannen überlappen. Sechs
gleiche Mark-Zeitpunkte bei zwei Paaren ergeben keinen einzigen identischen
Kenntniszeitpunkt. Keine Interpolation. Die vierte Gruppe 50100783401
bleibt wie in [I12](DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1.md) auf das
Inventar beschränkt. Keine Abfrage ihres Ausgangs.

### Paper

Die Beträge stehen in der jeweiligen Kurswährung. Startbasis je 25 USDC
aus dem Profil mit dem damaligen Umrechnungskurs. Die Grenze 125 USDC
stammt aus der historischen Budgetregel in Revision 5. Sie belegt keine
gemeinsame Reservierung. Gebühren von 0,0005 je Umsatzeinheit stammen aus
dem jeweiligen Profil. Die alte Liquiditätsprüfung liest 30 Tage ADV,
Anteil 0,1, Spread 25 und Slippage 50 Basispunkte aus Schritt 08. Diese
Werte bleiben auf den historischen Abgleich beschränkt.

| Größe | UP in USDT | BTW in USD |
| --- | ---: | ---: |
| Kurs bei Eröffnung | 1,001216 | 1 |
| Startwert | 25,0304 | 25 |
| Basismenge je Kontrakt | 10 | 1 |
| Initialer Marginsatz | 0,1 | 0,05 |
| Buchungen einschließlich erster Eröffnung | 11 | 48 |
| Messpunkte | 241 | 4 031 |
| Umsatz | 485,5530 | 1 981,3652 |
| Gebühren | 0,24277650 | 0,99068260 |
| Ausführung gegenüber Mark, vorzeichenbehaftet | 0,5800 | 1,0897 |
| Davon nur nachteilige Beträge, separat summiert | 0,5800 | 1,3312 |
| Kleinste Restmenge der geprüften Buchseite in Kontrakten | 28 985 | 2 853 |
| Höchste beobachtete Bindung | 2,4512 | 1,21072 |
| Aktuelle Margin verschieden von gebuchter Margin | 171 | 3 985 |
| Davon aktuelle Margin höher | 55 | 1 851 |
| Differenz aktuell minus gebucht, Minimum bis Maximum | −0,03840 bis 0,01500 | −0,037050 bis 0,033120 |
| Letzte Änderung einschließlich offener Position | −1,8897765 | −1,3000826 |

Die signierte Mengenänderung führt von der alten Position zum gebuchten Ziel.
Jeder Fill wird gegen Stückzahl, Einheit, Preis, Umsatz, Gebühr, zugehörige
Buchseite, Fälligkeit, Kontobeleg und Reservierung geprüft. Der signierte
Ausführungsaufwand ist beim Kauf der Umsatz abzüglich der Basismenge zum
Markpreis, beim Verkauf umgekehrt. Bei neun Paper-Fills weicht die Kontrollrechnung
mit gerundetem Durchschnittspreis im letzten Dezimalbereich ab. Die Summe
der alten Rechnung minus Umsatzrechnung beträgt bei UP −1,5 × 10⁻²⁷ USDT,
bei BTW null. Beide Werte stehen pro Fill im Archiv. Keine Toleranzschwelle.
Der Aufwand ist im Fillpreis enthalten und wird beim Rücklesen der Konten
kein zweites Mal belastet.

Jeder Messpunkt verweist auf den zu diesem Zeitpunkt gebuchten Vorgänger.
Start plus realisiertes Brutto minus Gebühren plus Funding plus offener
Bewertung ergibt Equity. Die aktuelle Margin verwendet die aktuelle
Markbewertung der absoluten Kontraktmenge. Die gebuchte Margin bleibt
bis zum bestätigten Ersatz an den vorherigen Fill gebunden. Die beiden
Endpositionen sind offen. Die fehlenden Fills von DATA nach 890 wartenden
Karten und die fehlenden Messungen anderer Jobs bleiben getrennte Befunde.

### Shadow

Fünf Ledger mit 4 363 Messpunkten und 36 Fills, dazu ein Vorstartabbruch.
Bei jedem vorhandenen Fill werden Basis- und Kontraktmenge, Preis, Umsatz,
Gebühr, Seite, Währung und Slippage geprüft. Für jeden Punkt werden die
kumulierten Werte mit dem Snapshot abgeglichen. Der Gebührenwert von zwei
Basispunkten stammt aus den Simulationsparametern. Die dortige
Slippage-Vorgabe von einem Basispunkt wird nicht als gemessener Preisabstand
eingesetzt. Bei acht Fills ist der signierte Aufwand negativ und der
gebuchte Nachteil null. Die drei belegten Reihen bleiben getrennt.

| Gruppe und Slot | Währung | Fills | Umsatz | Gebühren | Signierter Aufwand | Nur Nachteile |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 49590594194 · 4 | USD | 2 | 62,2960 | 0,0124592 | 0,0320 | 0,0680 |
| 8372691855028772 · 1 | USDT | 12 | 565,475201247 | 0,1130950402494 | 0,056547275 | 0,056547275 |
| 8372691855028772 · 4 | USDT | 22 | 1 011,6943 | 0,20233886 | 0,8149 | 1,0706 |

## Vom freigegebenen Vergleich zum Portfolioleser

1. Der externe Lieferant bindet vorab Profil, Strategieeinzelnachweise,
   Priorität, gemeinsame Kontoidentität, Währung, Kapitalanteile, native
   Kontrakte, erlaubtes Verlustbudget, Kostenmodelle, Prüfkriterien und
   vollständige Pläne. Pro Phase werden Datensatz und Experimentidentität
   geprüft. Zwischen den Phasen darf nur die Datenbindung wechseln.
   Die kanonischen Identitäten verbinden Strategie, Parameter, Entscheidungskern,
   Gebühren, Slippage, Funding, Risiko und Portfolio. Nachträgliche
   Neubewertungen der Strategie durch das Portfolio sind ausgeschlossen.
2. Zwei Komponenten werden in mindestens zwei getrennten Phasen jeweils
   gemeinsam und einzeln abgerechnet. In der Einzelkontrolle bleibt die
   Zuteilung des entfernten Mitglieds ungenutzt. Das Raster verwendet ganze
   Unixsekunden. Buch und Mark müssen seit dem vorigen Punkt erneuert und
   zum gemeinsamen Zeitpunkt bekannt und gültig sein. Die identischen
   Anweisungen werden in allen Vergleichsarmen erneut ausgeführt.
3. Je Instrument und Seite wird die verfügbare native Menge pro Preisstufe
   in der vorab festgelegten Reihenfolge verbraucht. Die zweite Komponente
   sieht nur die Resttiefe. Die Gegenprobe erhält wieder das ursprüngliche Buch.
   Die [Paper-Abrechnung](../../../src/experiments/double_play_paper_pair_v1.py)
   bewertet den alten Bestand, rechnet fälliges Funding vor dem Fill ab
   und verbucht die neue Zielposition im bestehenden Accountingkern.
   Fehlende Tiefe, unbekannte Buchungen, nicht aufgelöste Teilmengen,
   verspätetes Funding oder offene Endpositionen sperren den vollständigen
   Vergleich. Das Format unterstützt Halten, Öffnen, vollständiges Schließen
   und Netto-Seitenwechsel in linearen Kontrakten.
4. Zum gebuchten Marginbetrag kommen getrennt belegte Rückstellungen für
   Schlussgebühr, Ausführung und Funding. Auch die laufende Margin muss
   gedeckt sein. Das offene Risiko bis zum Stop folgt aus vorzeichenbehafteter
   Basismenge mal Abstand zwischen Mark und Stop plus Rückstellungen.
   Gemeinsame Equity, Reservierung, freie Mittel und Risiko sowie jede einzelne
   Position, Restmenge, Kosten- und Fillbindung werden mit der separat
   bestätigten Kontoauskunft verglichen. Eine richtige Summe kann eine falsche
   Zuordnung nicht ausgleichen. Ein lokaler Flat-Zustand gibt kein Kapital frei.
5. Die bisherigen Leser aus 20 und 38 prüfen jede Nettodifferenz, den
   maximalen Rückgang einschließlich Start, die schlechteste Veränderung,
   Gleichlauf und Zusatzbeitrag. Für Mitglied a gilt gemeinsames Netto minus
   Netto ohne a. Die gleiche Differenz wird getrennt für den Rückgang bestimmt.
   Ohne Varianz bleibt die Korrelation offen. Unzureichende Kapazität,
   konkurrierende Verlustlast und Randparameter bleiben sichtbar.
6. Der [kanonische Portfolioleser](../../../src/experiments/canonical_portfolio_learning_v1.py)
   aus dem Basisstand 9397d04a3 erhält die Einzelbeobachtungen und die
   gemessenen Portfoliowerte getrennt. Seine acht Grenzen stammen aus dem
   externen Profil. Die I13-Abbildung verwendet maximales Startgewicht,
   effektive Mitgliederzahl als Kehrwert der Summe quadrierter Gewichte,
   negativen maximalen Rückgang, Umsatz geteilt durch Startkapital,
   kleinsten Restanteil an der Buchseite und nachgewiesene Konstanz der
   Zuteilung. Risikoanteil ist die höchste eigene offene Verlustlast geteilt
   durch das gemeinsame Verlustbudget. Gebühren und signierter Aufwand
   beziehen sich auf das Startkapital. Ein ablehnendes Urteil sperrt
   die Gesamtbewertung. Auch ein zulässiger Befund bleibt diagnostisch.
   Die lokale Rückgabe an Portfolio und Meta aus Schritt 21 prüft Quelle,
   Zeitpunkt und Wiederholung. Keine selbstständige Übernahme.

## Nachweis und Grenze

Die [Testfälle](../../../tests/ops/test_double_play_synchronized_portfolio_v1.py)
enthalten die vollständigen Eingabeformen. Im künstlichen Anstieg ergeben
16 Mark-Brutto minus 6 Ausführung, 0,416 Gebühren und 0,2 Funding genau
9,384. Jede Einzelkontrolle liefert 5,692. Der Beitrag beträgt je 3,692.
Im Rückgang ergeben sich −16,590. Ein zweiter Test zeigt, dass zwei einzeln
zulässige Risiken gemeinsam das Budget überschreiten. Die künstlichen
Kontoauskünfte dienen ausschließlich diesen Tests.

Die drei vertrauenswürdigen Prüfsummen für einen neuen Offline-Vergleich
müssen getrennt von den Dokumenten geliefert werden. Der Leser prüft Inhalt
und Zuordnung. Zeitgerechte Vorregistrierung, wirtschaftlich begründete
Grenzen, Herkunft und Unabhängigkeit der Bestätigung bleiben Aufgabe der
zuständigen Lieferanten. Im historischen Bestand fehlen gemeinsame
Zuteilung, synchronisierte Bewertung, gemeinsame Reservierungen und
unabhängige Referenz. Die Masterpunkte 2227 und 2674 bleiben für einen
echten Lauf offen. Die Trennung aus 2228 ist lokal geprüft. Kein GVEF-Sieg,
kein neues Training und keine optionale Suche aus diesem Befund.

Inhaltsprüfsumme des Archivs
`6a64fdf8454e420600d1d95bc3c06a7815e98ea1b5550d6cf0cf78131e11b4b4`.
Wiederholung mit dem lokalen Prüfarchiv in `ARCHIV`

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_synchronized_portfolio_v1 \
  --archive "$ARCHIV" --verify "$ARCHIV/I13-Portfolioabgleich-2026-12-17.json.gz"
```

Separater Lesemodus für vorgebundene Daten mit Prüfzeitpunkt in Unixsekunden

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_synchronized_portfolio_v1 \
  --study "$PLAN" "$MESSUNGEN" "$KONTOBELEGE" \
  --pins "$PLAN_HASH" "$MESS_HASH" "$KONTO_HASH" --known "$KENNTNISZEIT"
```
