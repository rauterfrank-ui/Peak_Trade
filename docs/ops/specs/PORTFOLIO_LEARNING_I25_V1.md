---
docs_token: DOCS_TOKEN_PORTFOLIO_LEARNING_I25_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I25 · Portfolio und gemeinsames Kapital

Stand 18.12.2026 auf [I24](REGIME_EVALUATION_I24_V1.md), Basis `41fbd1ebc`.

Die 171 Variantenmessungen aus 57 Forschungsketten ergeben nur drei
verschiedene Renditereihen in zwei Zeitfenstern. Bei 151 von 171
Paarvergleichen sind Instrument, Zeitraster und Renditen identisch.
Auch die übrigen 20 Paare enthalten zeitlich überlappende Positionen.
Die archivierten Paper- und Shadow-Konten liefern keine gemeinsame
Kapitalrechnung. Der Befund bleibt `WAITING_FOR_SHARED_LEDGER`.

## Herkunft und Vertrag

[Master § 14](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
und [SL09](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL09-CANONICAL_PORTFOLIO_LEARNING_V1.original.txt)
trennen Signalqualität, Ausführungsrobustheit, Parameterstabilität und
Regimeeignung von der Wirkung im Portfolio. Der ursprüngliche Python-Text
aus `562345af2153fa0c659ca261a71a9191b4b7210e` vom 18.08.2026, PR #5937,
stimmt mit der [historischen Prüfsumme](../evidence/architecture_reconstruction_alignment_v1_2026_11_04/historical_code/SL09.history.json.txt)
`a70e3854f5f7d9497c55b68a773cf126f73426fd4bbd158932f4b684464b973b`
überein. Die heutige Git-Linie führt über den eingefrorenen Stand
`9397d04a3` und folgende getrennte Beiträge.

| Revision | Zuständigkeit |
|---|---|
| `31293b74f` · [Schritt 20](DOUBLE_PLAY_PORTFOLIO_V1.md) | Einzelbuchungen, Reservierungen und gepaarte Reihen |
| `57c47f742` · [Schritt 38](DOUBLE_PLAY_PORTFOLIO_EFFECT_V1.md) | Überschneidungen, Gegenproben und Rückmeldung |
| `ad358ae0b` · [I13](DOUBLE_PLAY_SYNCHRONIZED_PORTFOLIO_I13_V1.md) | Gemeinsames Kapital, Buchseite, Kosten und Kontoabgleich |

## Entscheidung und erneutes Lesen

Bei I24 reichten neue Prüfsummen aus, um etwa eine fehlende Paarzeile,
eine falsche Gewichtssumme, fehlende Slippage, eine verschärfte Regel
mit altem Urteil, einen falschen Komponentenstatus oder ein zusätzliches
Orderfeld durch die Prüfung zu bringen. Das Zusatzfeld hatte keine
nachgewiesene operative Wirkung. Der Erzeuger akzeptierte negativen
Umsatz, eine Bewertung vor Messende und entgegengesetzte Vorzeichen
von Korrelation und Kovarianz. Der Rückkanal akzeptierte ein verändertes
Nettoergebnis bei neu vorgegebener äußerer Prüfsumme.

Der [SL09-Leser](../../../src/experiments/canonical_portfolio_learning_v1.py)
bindet die sortierten Kandidaten und den expliziten SL05-Vertrag ein.
Aus der SL01-Identität folgt die SL02-Kennung. Jedes Mitglied benötigt
genau einen zugehörigen Experimentverweis, positive Gewichte ergeben
zusammen eins mit der bisherigen absoluten Toleranz von 1e-12.
Explizite Messenden dürfen die UTC-Bewertungszeit auch um eine
Nanosekunde nicht überschreiten. SL05 prüft jedes ungeordnete Paar,
einschließlich der zulässigen Versionsbeziehungen. Eine Ablehnung hat
Vorrang vor den acht Grenzprüfungen. Beim Lesen müssen der vollständige
Neuaufbau, Identitäten, Reihenfolge, Rechtsfelder und Prüfsummen stimmen.

### Bedeutung im [synchronisierten Versuch](../../../src/experiments/double_play_synchronized_portfolio_v1.py)

| Messung | Berechnung und Wirkung |
|---|---|
| Korrelation und Kovarianz | Änderung des kumulierten Nettos je Startzuteilung auf gemeinsamem Raster. Stichprobenkovarianz mit Nenner n − 1. Obergrenze für den Korrelationsbetrag. Bei fehlender Varianz bleibt das Urteil gesperrt. |
| Diversifikation | Kehrwert der Summe quadrierter Startgewichte, Mindestwert. Diese Zahl misst die Verteilung des Kapitals. Gleichlauf wird separat geprüft. |
| Konzentration | Obergrenze für gemessene Konzentration und jedes Startgewicht |
| Marginales Risiko | Maximaler Rückgang gemeinsam abzüglich Rückgang ohne dieses Mitglied. Vorzeichen bleibt erhalten. |
| Risikobeitrag | Höchste eigene offene Verlustlast geteilt durch gemeinsames Verlustbudget, Obergrenze je Mitglied. Spitzen können zeitversetzt auftreten. |
| Portfoliorückgang | Negativer maximaler Rückgang einschließlich Startwert, Obergrenze für den Betrag |
| Umsatz | Summe der gehandelten Nominalwerte durch Startkapital, Obergrenze |
| Kapazität | Kleinster unverbrauchter Anteil der Buchseite, Mindestwert |
| Zuteilungsstabilität | Unveränderte Zuteilung über alle Messpunkte als 1 oder 0, Mindestwert |

Gleichheit an jeder Grenze ist zulässig. Explizite Gebühren und
vorzeichenbehafteter Ausführungsaufwand je Mitglied beziehen sich auf das
gesamte Startkapital. Im generischen SL09-Vertrag liefert der Aufrufer
die Beobachtungen und die dazu passende Skala der Grenzen. Ein konsistenter
Datensatz allein bestätigt weder die Herkunft noch die Richtigkeit dieser
Messwerte. Alte SL09-Datensätze ohne Vergleichseingaben und alte
Versuchsberichte ohne Eingabebelege reichen für die neue Prüfung nicht aus.
Es gab keine Migration.

Der Versuch prüft vorab bekannte Einzelbelege, Versuchsplan, Phasen,
Marktdaten, Instrument, Währung, Preisstufen, Funding, Sicherheiten,
Stopprisiko und getrennte Kontoauskünfte. Die Kontrollpfade lassen
jeweils eine Komponente weg und verwenden denselben Kapitalrahmen.
Im synthetischen Anstieg ergeben 16 brutto abzüglich 6 Ausführung,
0,416 Gebühren und 0,2 Funding genau 9,384 netto. Ohne jeweils ein
Mitglied verbleiben 5,692. Der zusätzliche Beitrag beträgt jeweils
3,692. Die Beiträge sind wegen der gemeinsam beanspruchten Liquidität
nicht additiv. Im Rückgang ergeben sich −16,590.

Vor der lokalen Rückgabe werden Plan, Beobachtungen und Kontoauskünfte
erneut durchgerechnet. Beide Empfangsbelege für Portfolio und
Suchentscheidung werden vor Änderung des Index geprüft. Wiederholung
legt keinen zweiten Eintrag an. Die getrennten externen Prüfsummen bleiben
erforderlich. Getestet ist die lokale Verarbeitung im Speicher. Eine
dauerhafte Zustellung über einen Prozessabsturz hinweg ist damit offen.

## Messreihen und tatsächlicher Verbrauch

Die [geplante Auswertung](../../../src/experiments/scheduled_research_evaluation_v1.py)
trennt die ursprüngliche Messzeit vom späteren Eingang einer Studie.
Die Anfangsbuchung und die erste Bewertung teilen den Startzeitpunkt.
Danach müssen Zeitstempel eindeutig, Reihen deckungsgleich und die
Trainings-, Validierungs- und Testabschnitte getrennt sein. Prozentuale
Equity-Änderungen werden ohne Auffüllen berechnet. Das spätere Urteil
bindet genau die ausgewählten Mitglieder, den ursprünglichen Messbericht,
die Beobachtungen und die Regelversion. Speichern und erneutes Lesen
wurden mit einer um eine Sekunde verspäteten Studie geprüft. Erst ein
Stichtag nach dem Eingang lässt sie zu. Die Originalkette bleibt erhalten.

Der [Folgezyklus](../../../src/experiments/scheduled_learning_cycle_v1.py)
vergleicht bei gleicher Basis die Sharpe-Werte vergleichbarer Varianten.
Ein positives Portfolio-Urteil löst keine Zuteilung aus. In 52 Ketten
fehlten explizite Zuteilungsregeln und Mitgliedsbeobachtungen. Die
übrigen fünf enthielten noch keinen Portfoliobericht. Für diese fünf
sind die 15 Paare ausschließlich nachträgliche Rechnungen. Alle 156
historisch gespeicherten Paare stimmen mit der Nachrechnung überein.

| Instrument und UTC-Testfenster | Ketten | Vergleich der gleitenden Durchschnitte mit langen 50 und kurzen 5, 20 oder 30 Perioden |
|---|---:|---|
| BTW · 14.12. 18:01 bis 15.12.2026 00:00 | 47 | Alle drei Reihen identisch. Nur eine von 360 Minuten enthält eine Rendite ungleich null. |
| UP · 15.12. 18:01 bis 16.12.2026 00:00 | 10 | 20 und 30 identisch. Je drei von 360 Minuten mit Änderungen. Bei 5 gegenüber 20 oder 30 fällt keine dieser Änderungen zusammen. |

Bei UP beträgt die Korrelation der unterschiedlichen Reihen rund −0,006.
Die gespeicherten Handelsintervalle überschneiden sich trotzdem für
positive Zeit. Ein zeitgleicher Ausstieg ist für gleichzeitig gebundenes
Kapital keine Voraussetzung. Die zwei Fenster und wiederverwendeten
Reihen belegen weder unabhängige Wiederholungen noch Diversifikation.
Der Funding-Effekt in der gemessenen Equity ist nicht nachgewiesen.

## Archivabgleich und Grenzen

Der [I25-Prüfer](../../../scripts/ops/verify_portfolio_learning_i25_v1.py)
liest das lokale Archiv und die zugehörigen Originalbelege.

```sh
./scripts/pt -B -m scripts.ops.verify_portfolio_learning_i25_v1 "$ARCHIV"
```

Der frühere I13-Gesamtaufruf scheitert seit I24 bei `REGIME_READBACK`,
weil Schritt 19 die früheren Quelltexte einschließt. Der ursprüngliche
Prüfer und das Archiv bleiben unverändert. I25 prüft per I24 beide
historischen Quellhashes und die Gleichheit aller übrigen Ergebnisse,
anschließend Schritt 20 und 38 vollständig gegen ihre gebundenen
Prüfsummen. Vom I13-Bericht weicht nur der Quellhash des geänderten
Analysemoduls ab. Den historischen SL04-Paketen fehlt das spätere Feld
`observations`. Die vollständige heutige Zusatzprüfung lässt sich damit
nicht ausführen. I25 liest die nativen Pakete und berechnet gezielt die
SL05-Paare und deren Testreihen neu.

12 Jobs ergeben 18 Paare innerhalb der ursprünglichen Gruppen. Acht
Zeitfenster und vier Messspannen überlappen. Sechs gleiche Markzeitpunkte
liefern keinen gleichen Kenntniszeitpunkt. Geprüft wurden 4 272 Paper-Punkte
mit 59 Buchungen und 4 363 Shadow-Punkte mit 36 Buchungen. UP in USDT
und BTW in USD haben keine zeitgleiche gemeinsame Paper-Bewertung.
Gemeinsame Zuteilung, Reservierung, synchronisierte Bewertung und
unabhängige Referenz fehlen. Die vierte Gruppe bleibt auf das I12-Inventar
beschränkt.

| Gegenstand | SHA-256 |
|---|---|
| Schritt 12 | `f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded` |
| Schritt 20 | `c68d21ebd68dfc1db45082f95b1e46f1794bfe436bb60a3e6ca02537192bb475` |
| Schritt 38 | `7fa94915de7ec3649bdf9353f91e14996ffd0b0a9a12769a892d758a7734a79d` |
| I13 ursprünglich | `6a64fdf8454e420600d1d95bc3c06a7815e98ea1b5550d6cf0cf78131e11b4b4` |
| I13 neu berechnet | `de69733bfeed30041d8b604371fa7b88ac126c855f3f99013c9c56f06f964514` |
| 57 Ketten einschließlich der ergänzten Paarrechnungen | `1005dcd22512e26d3961c0c7abd29e87ac2361eeaaffedefa720afa632e050e8` |
| I25 | `9bf0cf3c9a6612016c8235279b2ff180f95c9129869e4c84dd13aae1fcdf3cbd` |

## Tests und verbleibende Schritte

Die [70 I25-Tests](../../../tests/experiments/test_portfolio_learning_i25_v1.py)
decken Grenzwerte, Manipulationen nach erneuter Versiegelung,
Versionsbeziehungen, Kontrollpfade und verspätete Studien ab.
Hinzu kommen 406 benachbarte Prüfungen, 37 Tests der geplanten
Lernabläufe und 48 Tests zu Wiederaufnahme und angrenzenden Pfaden.
Von 1 166 weiteren Prüfungen bestanden 1 137. Die 29 offenen Fälle
entsprechen einzeln dem früheren Lauf. 28 betreffen den Ausschluss
von Testbelegen aus dem Lernen, einer die akzeptierte Master-V2-Quelle
für `durable_state_v1.py`. Der Test mit zwei aufeinanderfolgenden
Lieferungen benötigt den sauberen Commit und wird separat ausgeführt.
Der Schutzvergleich gegen I24 erfasst die drei Studienmodule und das
Lernmanifest. I26 betrifft den automatisierten Offline-Ablauf.
Ein unabhängiger Nachweis besserer Portfolioergebnisse bleibt offen.
