---
docs_token: DOCS_TOKEN_SLOT_ENTRY_ECONOMICS_COMPARISON_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Individuelle Einstiegsbewertung für Paper und Shadow

Stand der untersuchten Quellen ist `599c152dedf215d71cc57122a67684640eeab0e3`.
Die erste Fassung beantwortet eine Vergleichsfrage. Wie groß war die zurückliegende
gerichtete Preisbewegung relativ zu den damals sichtbaren Kosten für diese Menge?
Die Rechnung belegt weder einen Strategievorteil noch die Wirtschaftlichkeit einer
früheren Buchung. Jede Ausgabe bleibt `COMPARISON_ONLY`, auch bei positivem Netto.

## Herkunft der bisherigen Werte

Im [integrierten Replay](../../../src/trading/master_v2/integrated_offline_trading_logic_replay_v1.py)
setzt `_survival_input_for_assessment` seit mindestens dem eingefrorenen Stand
`9397d04a3` vom 06.11.2026 das gesamte Szenario. Eine individuelle Herleitung
dieser Zahlen ist dort nicht belegt.

| Bisheriges Feld | Wert im Szenario | Behandlung im Vergleich |
|---|---:|---|
| Bruttovorteil | 2 % | Mittlere gerichtete Markpreisänderung der vollständigen Fenster |
| Gebühr Einstieg | 5 Basispunkte | Gebühr des Simulationsmodells auf den Einstiegsumsatz |
| Slippage Einstieg | 2 Basispunkte | Nachteil des ausführbaren Einstiegs gegenüber Mark |
| Gebühr Ausstieg | 5 Basispunkte | Modellgebühr auf den geschätzten Gegenumsatz |
| Slippage Ausstieg | 2 Basispunkte | Nachteil der Gegenseite im selben Buch |
| Funding | 1 Basispunkt, immer Pflicht | Nur bis strikt vor Funding oder Verfall auswertbar |
| Volatilität | 0,8 | Anteil ohne einzelnen kritischen Minutenschritt |
| Sequenz | 0,8 | Anteil ohne kritische zusammenhängende Gegenbewegung |
| Drawdown | 0,8 | Anteil ohne kritischen Rückgang vom bisherigen Höchststand |
| Liquidationspuffer | 0,2 | Modellierter Marginüberschuss oder unbekannt |
| Daten vollständig | wahr | Für die Zulassung immer falsch |

Der alte Kostenblock summiert sich auf 15 Basispunkte. Die separaten
[Regelgrenzen](../../../src/ops/master_v2_replay_configuration_v1.py) von 0,001
netto, dreimal 0,5 und 0,1 Puffer sowie die Gültigkeit von drei Epochen bleiben
im Replay. Keine dieser Vorgaben bestimmt Vergleichszeitraum oder Urteil.
Die [bestehende Sperre](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_numeric_entry_admission_v1.py)
belässt neue Slot-Einstiege bei fehlenden Belegen auf `EXIT_ONLY` oder strenger.
Pflichtausstiege, bestehende Positionen und die Zuständigkeit für eine neue
Gegenposition bleiben unverändert.

## Rechenweg und Grenzen

1. **Zuordnung und Zeitpunkt.** Die [Kartenprüfung](../../../src/ops/master_v2_card_precheck_v1.py)
   bindet Slot, Instrument, Quellen, Zeitpunkt, Budget und Seite. Die
   [Auswertung](../../../src/experiments/slot_entry_economics_v1.py) verlangt
   eine freie Position und eine explizite native Kontraktmenge im zulässigen
   Raster und Volumen. Kein automatisches Sizing. Die Paper-Rechnung rekonstruiert
   den Kontostand im Speicher. Shadow verwendet das analytische Portfolio.
   Verfügbares USDC wird in die Kurswährung umgerechnet. Bei Ranked Shadow
   ist der FX-Kurs umgekehrt angegeben.
2. **Zeitfenster.** G17 liefert abgeschlossene, lückenlose Minuten-Markpreise.
   Kenntniszeit und Ende der letzten abgeschlossenen Minute müssen belegt sein.
   Vom jüngsten Ende aus werden ganze Fenster von H Minuten gebildet. Ein Rest
   am Anfang entfällt. Benachbarte Fenster teilen nur den Grenzpreis. Für
   BUY gilt s = +1, für SELL s = −1. Pro Fenster gilt
   `g = s × (Endpreis − Startpreis) ÷ Startpreis`. Das arithmetische Mittel
   gewichtet jedes gleich lange Fenster gleich. Diese lokale Messung enthält
   keine Auswahl nach historischen Strategiesignalen. Die Fenster stammen aus
   derselben Marktphase und sind keine unabhängigen Versuche. H hat keinen
   Standardwert. Größere H liefern weniger Beobachtungen.
3. **Umsatz und Kosten.** Basisvolumen B = Kontrakte × Kontraktgröße.
   Bezugswert N = B × Mark. Das Buch liefert beide Umsätze E und A aus den
   tatsächlich benötigten Preisstufen. A modelliert eine sofortige Glattstellung
   mit gleicher Menge. Die spätere Liquidität bleibt offen. Je Seite gilt
   Gebühr = Umsatz × Modellsatz. Der [Paper-Satz](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py)
   von 0,0005 ist seit `78b6080fd` als Simulationsparameter nachweisbar.
   Das Archivprofil muss dazu passen. Ein persönlicher Börsensatz ist nicht
   belegt. Shadow liefert Gebühren und Slippage in Basispunkten, geteilt durch
   10 000. Mit Slippage-Untergrenze L aus dem Modell (Paper null) gelten
   `max(N × L, s × (E − N))` und `max(N × L, s × (N − A))`.
   Dadurch zählen günstige Abweichungen nicht als Gewinn und der Spread wird
   nicht nochmals addiert. Null Funding setzt voraus, dass vor dem nächsten
   Zahlungstermin geschlossen würde. Bei Erreichen der Frist bricht die Rechnung
   ab. Entsprechendes gilt für Verfall. Die Testbudgetregeln bleiben unberührt.
4. **Netto.** K ist die Summe der fünf Kosten in Kurswährung.
   `Netto = Mittel(g) × N − K`. Die vorhandenen [numerischen Funktionen](../../../src/trading/master_v2/survival_numeric_admission_v1.py)
   berechnen daneben Kosten und Netto als Anteile von N. Der Bericht enthält
   Anzahl und Einzelwerte der Fenster sowie die Anzahl mit `g × N > K`.
   Häufigkeit und Höhe eines Überschusses sind getrennte Größen.
5. **Drei Risikomaße als prüfbarer Vorschlag.** Die Grenze D stammt bei
   Standardkarten aus der [G17-Geometrie](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_scope_watch_v1.py)
   aus Mark und Volatilität der 60 Minutenrenditen. Ranked Shadow bindet die
   veröffentlichte adverse Distanz der Karte. Pro Fenster werden der größte
   einzelne Verlustschritt, die betragsmäßig größte Gegenbewegung ohne
   Unterbrechung und der größte Verlust vom bis dahin besten gerichteten
   Zwischenstand einschließlich Start berechnet. Ein unveränderter Kurs beendet
   die Serie. Eine Teilerholung setzt den Höchststand nicht zurück. Alle Verluste
   beziehen sich auf den Fensterstart. Je Maß zählt der Anteil strikt unter
   D / Mark. Gleichheit zählt als Berührung. Die gemeinsame Distanz dient
   der Vergleichbarkeit. Bei H = 1 fallen die Maße zusammen. Minutenpreise
   erfassen keine zwischenzeitlichen Ausschläge. Keine der Quoten ist kalibriert.
6. **Margin.** Stresspreis P = Mark − s × D. Für den verfügbaren Betrag C in
   Kurswährung und die Maintenance-Rate m der gebundenen ersten Kontraktstufe
   lautet die Näherung `(C − K − B × D − B × P × m) ÷ N`. Der Quotient kann
   über eins liegen. Er bildet weder das gesamte Cross-Margin-Konto noch einen
   Liquidationspreis ab. Ohne belegte Stufe bleibt er offen, insbesondere bei
   Ranked Shadow. Auch mit Stufe bleibt die Zulassung unvollständig.
7. **Verwendung.** Der Bericht enthält Quellenprüfsummen, Zeiten, Einheiten,
   Einzelkosten, Fenster, Gründe und eine eigene Prüfsumme. Ungültige Belege
   stoppen die Berechnung. Ein negativer Wert bleibt als Befund erhalten.
   Kein Schreiben in Entscheidungen, Buchungen, Lernspeicher oder Optimierung.

## Drei Originalkarten als Gegenprobe

Die drei archivierten Paper-Karten wurden zum Veröffentlichungszeitpunkt geprüft.
Die damaligen Mengen dienen ausschließlich der nachträglichen Empfindlichkeitsprüfung.
Das Werkzeug liest weder spätere Fills noch Ergebnisdateien. Zeitangaben in UTC.
Die Kurzkennungen sind Präfixe der Kartenprüfsummen.

| Karte und Zeitpunkt | Instrument | Kontrakte × Größe | Mark | D gerundet | Kurswährung je USDC | C |
|---|---|---:|---:|---:|---:|---:|
| c93fc21798f2 · 16.12.2026 01:18:05 | UP-USDT-SWAP | 32 × 10 | 0,0766 | 0,00063727 | 1,001247 | 25,0304 USDT |
| 53c9f10bba47 · 15.12.2026 16:38:58 | BTW-USD_UM_XPERP-311024 | 7 × 1 | 3,4592 | 0,02710179 | 1 | 25 USD |
| 2f2d478ebc58 · 04.12.2026 23:26:21 | BTW-USDT-SWAP | 8 × 1 | 2,9441 | 0,05812902 | 1,001287 | 25,032175 USDT |

Jede Karte belegt für ihre Familie `tier=1` und `mmr=0.02` über das jeweilige
Tier-Dokument (158b2eb941da, dcc17f8d5baf, 556dd903f1fd). Das erklärt die
2 % in der Marginrechnung unabhängig von der alten Bruttoannahme.

| SELL, H = 3 | Gebühr ein | Slippage ein | Gebühr aus | Slippage aus | Schritt / Serie / Drawdown unter D | Puffer |
|---|---:|---:|---:|---:|---|---:|
| UP Swap | 0,012256 | 0 | 0,012272 | 0,0320 | 18 / 17 / 17 von 20 | 0,99036 |
| BTW XPERP | 0,01211105 | 0 | 0,01212225 | 0,0301 | 15 / 15 / 15 von 20 | 1,00221 |
| BTW Swap | 0,011762 | 0,0288 | 0,0117676 | 0 | 17 / 15 / 15 von 20 | 1,02045 |

Alle Kosten oben in jeweiliger Kurswährung. Funding im betrachteten Zeitraum
jeweils null. Folgende Ergebnisse sind Basispunkte vom Mark-Nominalwert.

| Karte | SELL brutto 3 min | Kosten | SELL netto 1 min | 3 min | 5 min | BUY netto 3 min | SELL über Kosten 3 min |
|---|---:|---:|---:|---:|---:|---:|---:|
| UP Swap | 55,0249 | 23,0614 | −4,7377 | +31,9636 | +67,8220 | −78,0863 | 10/20 |
| BTW XPERP | 21,5592 | 22,4384 | −15,1876 | −0,8793 | +14,1187 | −43,9976 | 12/20 |
| BTW Swap | −11,9814 | 22,2180 | −27,2741 | −34,1993 | −42,7863 | −10,2366 | 9/20 |

Bei 16, 3 und 4 Kontrakten blieben die relativen Kosten in diesen Büchern gleich.
Die absoluten Kosten sanken und die Puffer stiegen auf 2,01151, 2,37880 und
2,08326. Ein positiver Mittelwert bei UP hängt bereits an der Wahl von H.
Beim BTW XPERP deckten 12 von 20 Fenstern die Kosten, der Mittelwert blieb
trotzdem negativ. Weder ein nachträglich günstiger Zeitraum noch die Trefferzahl
allein rechtfertigt einen Einstieg.

## Reproduktion und nächster Nachweis

```sh
./scripts/pt -m scripts.ops.compare_slot_entry_economics_v1 "$KARTENVERSION" \
  --side SELL --quantity-contracts 32 --horizon-minutes 3
```

Der [Archivleser](../../../scripts/ops/compare_slot_entry_economics_v1.py)
erwartet das einzelne Versionsverzeichnis mit Originalbelegen und zugehörigem
Paper-Profil. Separate Funding-Auswahlbelege werden in diesem Leser abgewiesen.
Shadow-Karten werden direkt über `compare_entry_card_v1` geprüft. Die
[Tests](../../../tests/ops/test_slot_entry_economics_v1.py) verwenden isolierte
Testdaten. Die privaten Archivdateien sind kein Bestandteil des Commits.

Vor einer Verwendung für Entscheidungen müssen Haltedauer und Ausstiegsregel
vorab aus dem jeweiligen Signal begründet werden. Auch abgewiesene Kandidaten
mit ihrem damaligen Informationsstand getrennt erfassen. Erst nach Ablauf des
Messfensters die spätere Bewegung und belegbare Kosten zuordnen. Hypothetische
Ausstiege und tatsächlich beobachtete Fills getrennt halten. Auf zeitlich
getrennten Daten je Instrument, Richtung und Signal prüfen, ob der geschätzte
Nettonutzen und jede Risikoquote belastbar sind. Bis dahin fließt kein
Vergleichswert als bestätigtes Lernziel oder Freigabe zurück.

## Automatische Anwendung auf freie Paper- und Shadow-Slots

Ausgangsstand `421e6b524ad474001b3abe460cb3b2fb1ccbf330`. Der obige
Archivvergleich bleibt reproduzierbar. Die neue Anwendung ergänzt die
Entscheidungsbelege der kartengebundenen Testwege. Sie erteilt keine
Buchungsfreigabe. Die bereits aktive Sperre wegen fehlender Quellen bleibt
bestehen. Das Ergebnis erklärt genauer, was vor einem Einstieg messbar war.

1. **Zuordnung.** [Paper](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py)
   bindet die unter dem Cursor geprüfte Karte oder die vom
   [Paper-Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) vorgeprüfte
   Karte. [Shadow](../../../src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/hardening_cycle_bridge_v2.py)
   bindet die Standardkarte oder die veröffentlichte Ranked-Karte. Nur ein
   freier, abgeglichener Slot am bisherigen Einstiegstor verbraucht diese
   Bindung einmalig. Frühere Ablehnungen etwa wegen Liquidität, fehlendem
   Budget oder einer strengeren Sperre behalten ihre eigenen Gründe.
2. **Zeit und Seite.** Die [Einstiegsprüfung](../../../src/ops/slot_entry_review_v1.py)
   vergleicht Mark, Ereigniszeit und Instrument mit der akzeptierten
   C1-Beobachtung. Der Paper-Host führt in beiden C1-Feldern die kanonische
   Kennung. Die native Kennung muss separat zwischen Markt, Bindung und
   Prüfung übereinstimmen. Shadow führt die native Kennung zusätzlich in C1.
   Der letzte verschiedene Mark und der aktuelle Mark ergeben die elementare
   Richtung. Anstieg liefert BUY, Rückgang SELL. Ohne Richtung bleibt der
   Vergleich offen. Diese Beobachtung ist noch keine bestätigte Orderseite.
   Die Kartenprüfung verwendet ihre eigene Kenntniszeit `observed_unix`.
   `decision_time` bezeichnet die Uhr des ursprünglichen Marktkontexts.
3. **Menge.** Das endgültige Sizing liegt hinter der Sperre. Deshalb dient
   ausschließlich die native Mindestmenge als prüfbare Vergleichsgröße.
   Bei Standardkarten stammt sie aus der Marktbindung, bei Ranked Shadow
   aus den originalen Kontraktbedingungen. Kapazität, Mindestmenge und
   tatsächliche Fill-Menge bleiben getrennt. Auch ein positives Ergebnis
   lässt sich wegen der Buchstaffelung nicht auf größere Mengen übertragen.
4. **Zeiträume.** Das kleinste Intervall entspricht der G17-Minutenauflösung.
   Alle vollständigen ganzzahligen H bis zur Länge der vorhandenen Historie
   werden geprüft, sofern ihr Ende strikt vor Funding oder Verfall liegt.
   Je H werden Fensterzahl, erster verwendeter Index, mittlere Bruttorendite,
   mittlerer Nettobetrag in Kurswährung, Zahl kostendeckender Überschüsse
   und die drei oben definierten Risikoanteile festgehalten. Die verschiedenen
   H verwenden dieselben Quellen und sind keine unabhängigen Versuche.
5. **Konsequenz.** Ist kein Nettomittel positiv, lautet der Befund
   `NO_POSITIVE_WINDOW_MEAN`. Bei positiven und nicht positiven Mitteln
   lautet er `NET_DEPENDS_ON_HORIZON`, sonst `POSITIVE_HISTORY_ONLY`.
   Null ist die Kostendeckung. Es gibt keine zusätzliche Renditeschwelle.
   Ein früherer [L10-Seitenwechsel](SLOT_SIGNAL_HORIZON_PLAN_V1.md)
   setzt eine alte Position voraus. Seine Haltedauer und sein Ergebnis sind
   für diese Eröffnung keine passenden Prognosewerte. Beide Felder bleiben
   unbekannt. Die Einzelgründe und die Prüfsumme gehen vor dem Replay in
   die bestehende Einschränkung ein. Der Slot bleibt frei.
6. **Nachweis.** Paper führt `entry_review.entry_economics` im Entscheidungsbeleg,
   Shadow `instrument_card_entry_review.entry_economics` im Zyklus.
   Die Prüfsumme umfasst den Eingang vor der Einschränkung, Kartenquellen,
   Messung und Gründe. Der [Verbraucher](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_numeric_entry_admission_v1.py)
   berücksichtigt sie im neuen Eingabedigest. Die [Tests](../../../tests/ops/test_slot_entry_review_v1.py)
   prüfen auch vertauschte Belege und das Rücklesen. Es gibt keinen
   zusätzlichen Writer für Lernziele, Konten oder Aufträge.

Offen bleiben die zeitlich nachgelagerte Messung ungefüllter Chancen,
eine eigene Validierung je Signal und die getrennten Folgeverläufe.
Bestehende Positionen, einschließlich Ausstieg und sofortigem Neuöffnen,
werden durch diese Änderung nicht umgestellt.

## Spätere Beobachtung einer abgelehnten Eröffnung

Ausgangsstand `4d7631cfe31999cf59b3e4f1e6b4fb91abada726`. Die
[Nachverfolgung](../../../src/ops/slot_entry_followup_v1.py) prüft für
jedes ursprünglich ausgewiesene H, wie das Mindestlos bei einer
hypothetischen Glattstellung am später beobachteten Buch gegenüber
dem Verbleib ohne Position abgeschnitten hätte.

### Auslöser, Uhren und Identität

- Erst die abgeschlossene Entscheidung `blocked` mit
  `SLOT_ENTRY_NO_FLAT_FORECAST`, gültigem Vergleich und ohne Fill startet
  einen Fall. Ein bloßer Impuls oder eine frühe Ablehnung ohne belegte
  Menge und Zeitfenster reicht dafür nicht. Die Ablehnung und ihre Gründe
  bleiben unverändert. Session, Modus, Lane, Marktbindung, Instrument,
  native Kennung, Zyklus und Prüfsumme verbinden die Belege.
- Messbeginn ist die Kenntniszeit der ursprünglichen Kartenprüfung in
  Unix-Sekunden. Es gibt keinen Fill-Zeitpunkt. Zu jedem bereits festgelegten
  H gehört das Ziel `observed_unix + 60 × H`. Der Faktor 60 rechnet Minuten
  in Sekunden um. Die Nachverfolgung fügt keinen Prognosehorizont hinzu.
- Jedes spätere geprüfte Kartenpaket desselben freien Slots verarbeitet
  zuerst die offenen Fälle, danach seine eigene mögliche Ablehnung.
  Das erste so verfügbare Buch ab Zielzeit wird für dieses H genau einmal
  ausgewertet. Mark, Buch und Kenntniszeit sind getrennt. Nur wenn beide
  Ereignisse genau am Ziel liegen, gilt `AT_TARGET`. Bei `AFTER_TARGET`
  gilt die Rechnung ausschließlich für das tatsächlich erfasste Paket.
  Beide Zeitabweichungen bleiben sichtbar. Die Fünf-Sekunden-Konvention
  des älteren L10-Versuchs wird hier nicht als Qualitätsurteil übernommen.
- Treffen mehrere Ziele auf dasselbe Buch, bleiben H und ursprünglicher
  Mittelwert getrennt. Der gleiche Fall am gleichen Endbuch ist nur eine
  wirtschaftliche Beobachtung. Überlappende Ergebnisse dürfen weder als
  unabhängige Treffer gezählt noch als paralleler Kontogewinn summiert werden.

### Beträge in der ursprünglichen Kurswährung

| Größe | Quelle und Rechnung |
|---|---|
| B, s | Ursprüngliche Mindestmenge × Kontraktgröße und BUY = +1 oder SELL = −1 |
| E | Ursprünglicher Einstiegsumsatz aus den belegten Buchstufen |
| A | Späterer Umsatz der Gegenrichtung aus den benötigten Preisstufen über [execution_v1](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py) |
| Gebühren | Ursprüngliche Einstiegsgebühr und A × ursprünglicher Modellgebührensatz |
| Buchergebnis | s × (A − E) abzüglich beider Gebühren. Der Buchpreis enthält die Preiswirkung bereits |
| Brutto | s × (späterer Mark − ursprünglicher Mark) × B |
| Ausstiegsslippage | Maximum aus späterem Mark-Nominal × ursprünglicher Slippage-Untergrenze und s × (späteres Mark-Nominal − A) |
| Vergleichsnetto | Brutto abzüglich beider Gebühren, ursprünglicher Einstiegsslippage und späterer Ausstiegsslippage. Der alte Ausstiegsplatzhalter entfällt |

Positives Vergleichsnetto heißt entgangener Modellgewinn, negatives
vermiedener Modellverlust. Exakt null ist Gleichstand mit der freien
Position. Das Buchergebnis und das konservative Vergleichsnetto sind zwei
Sichten auf dieselbe Menge. Die frühere historische Schätzung steht
daneben und wird bei der späteren Messung nicht als Ergebnis verwendet.

### Rücklesen und Grenzen

Paper erweitert den jeweiligen Entscheidungsbeleg, Shadow den jeweiligen
Brückenzyklus um `rejected_entry_followup`. Die vorherige Prüfsumme, der
aktuelle Quellenbezug und die verwendete Tiefe erlauben ein erneutes
Durchrechnen. Bei Wiederaufnahme lädt Paper die vorhandenen Entscheidungen.
Shadow nutzt die vom Sitzungsinhaber bereitgestellten bisherigen Zyklen.
Eine beschädigte Kette sperrt die Auswertung mit `UNPROVEN_CHAIN`.
Die Prüfsummen ersetzen keine extern beglaubigte Vollständigkeitsprüfung.

Fehlende Tiefe, ein zu früher Mark, ein anderer Kontrakt oder eine
geänderte beziehungsweise erreichte Fälligkeit lassen den Betrag unbekannt.
Bis zum Sitzungsende unbeobachtete Ziele bleiben im letzten Beleg offen.
Die [Tests](../../../tests/ops/test_slot_entry_followup_v1.py) prüfen auch
Gleichstand, Verlust, verspätete Bücher, vertauschte Belege und Neustart.
Es entstehen weder Fills noch Kontobuchungen oder freigegebene Lernziele.
Alternative Positionsverläufe, Schutzereignisse und unabhängige Güteprüfung
bleiben gesonderte Aufgaben.

## Kontrollierte Rückführung abgelehnter Einstiege

### Quelle und Zuständigkeit

Am Stand `73c6db50e` liefert die Nachverfolgung die spätere Gegenrechnung.
Der [Vorprüfer](../../../scripts/ops/prepare_scheduled_learning_v1.py)
meldet Paper ohne Fill weiterhin als `NO_FILL`. Die reguläre Shadow-Messung
bezieht sich auf den logarithmischen Markpreisreturn. Keine der beiden
Größen ersetzt die hypothetische Gegenrechnung nach Kosten.

Der [Forschungsdurchlauf](../../../scripts/ops/admit_scheduled_learning_v1.py)
ruft ausschließlich im Forschungsmodus die [getrennte Auswertung](../../../scripts/ops/scheduled_rejection_feedback_v1.py)
auf. Sie erfordert eine bestätigte planmäßige Rückgabe für die gebundene
Revision. Manuelle Läufe, Testnet und ungeprüfte Rückgaben bleiben draußen.
Sie ändert weder die Zulassung noch das ursprüngliche Sloturteil.
Die Lernwege A und B und die Bezeichnungen der Schleifen bleiben getrennt.

1. Paper gleicht jede Nachverfolgung mit der zweiten Entscheidungskopie
   der versionierten Instrumentenkarte ab. Shadow prüft Sitzung, Instrument,
   Ausführungssperre, Manifest und die Bytes des gesamten Zyklusprotokolls.
2. Der ursprüngliche Nachverfolger reproduziert Registrierung, Zeitfolge,
   Kosten der späteren Gegenrichtung, offene Fenster und Prüfsummenkette.
   Ein fehlender Beleg zum erkannten Veto, ein Bruch oder ein Widerspruch
   sperrt die Auswertung. Der Forschungsprozess kann sie erneut versuchen.
3. Die [Vergleichsrechnung](../../../src/experiments/slot_rejection_feedback_v1.py)
   prüft die ursprüngliche Mindestmenge, den Kontraktfaktor, Mark, beide
   Modellumsätze, Gebühr und Slippage sowie die Summen erneut. Der
   historische Bruttomittelwert stammt aus dem damals gebundenen
   Vergleich. Die Auswertung lädt die historischen Kerzen nicht erneut.

### Welche Erkenntnis wird geprüft?

Die einzige untersuchte Zusatzinformation ist das Vorzeichen des damaligen
historischen Nettomittels. Es ist vor der späteren Beobachtung verfügbar.
Die Forschungsfrage lautet, ob dieses Vorzeichen die Wahrscheinlichkeit
eines positiven hypothetischen Vergleichsnettos besser schätzen lässt.

| Wert | Herleitung und Verwendung |
|---|---|
| Vergleichsgruppe | Gleiche Revision, Betriebsart, Lane, kanonisches und natives Instrument, Kontraktbeleg, Kurswährung, Richtung, Menge, Faktor, Gebühr, Slippage und Minutenhorizont |
| Merkmal | Vorzeichen von historischem Bruttomittel als Anteil × Marknominal abzüglich der damaligen Gesamtkosten. Positiv, negativ und exakt null bleiben getrennt |
| Zielzeit | Erste erfasste Buchbeobachtung ab der Zielminute. Eine spätere Beobachtung behält beide Verzögerungen in Sekunden. Das Ziel ist kein garantierter Preis exakt zur Zielminute |
| Zielereignis | Vergleichsnetto größer null. Null bezeichnet Gleichstand und zählt wie ein Verlust nicht als positiver Ausgang. Unbekannte Beträge erhalten keinen Ereigniswert |
| Beträge | Anzahl entgangener Modellgewinne, vermiedener Modellverluste und Gleichstände sowie Mittel, Minimum und Maximum in Kurswährung. Das alternative Buchergebnis wird nicht hinzugerechnet |
| Vergleich ohne Merkmal | Anzahl positiver früherer Beobachtungen geteilt durch alle nutzbaren früheren Beobachtungen der Gruppe |
| Vergleich mit Merkmal | Dieselbe Quote nur beim gleichen historischen Vorzeichen. Fehlt dieses Vorzeichen bisher, entfällt das Prognosepaar |
| Brier-Fehler | Quadrat der Differenz aus Wahrscheinlichkeit und beobachtetem Ereigniswert 0 oder 1. Beide Mittel verwenden dieselben Paare mit ausgewiesener Anzahl. Kleiner ist besser |

Der Nullpunkt folgt aus dem Vergleich mit dem Verbleib ohne Position.
Es gibt keine zusätzliche Renditeschwelle, Glättung oder Ersatzquote.
Fallen mehrere Ziele derselben Ablehnung auf ein Buch, hat die kürzeste
fällige Dauer Vorrang. Pro Gruppe muss der nächste Start strikt nach der
Kenntniszeit der letzten verwendeten Messung liegen. Verschiedene Gruppen
können gemeinsam vom selben Marktverlauf abhängen. Die Fensterzahl ist
keine Anzahl unabhängiger Trades. Alle Fenster verteilen sich vollständig
auf offene, unmessbare, mehrfach am selben Buch fällige, überlappende
und verwendete Fenster. Die ursprünglichen Einzelbelege bleiben erhalten.

### Wann wird das Ergebnis wieder verwendet?

Die [bestehende Schätzung und Bewertung](../../../src/experiments/scheduled_learning_continuation_v1.py)
berechnet im zeitlich geordneten Rückblick zuerst die Schätzung aus den
früheren Fällen. Erst nach der Bewertung fließt der aktuelle Fall in die
nächste Schätzung ein. Der Rückblick rekonstruiert den damaligen
Informationsstand. Eine seinerzeit veröffentlichte Prognose ist damit
nicht belegt.

Bei messbaren Paaren erzeugt der [Meta-Empfänger](../../../src/experiments/scheduled_learning_feedback_v1.py)
eine Forschungsfrage zur Merkmalsnützlichkeit. Ist das Merkmal im Mittel
schlechter als der Vergleich, wird es zur Nachprüfung markiert. Eine
spätere Sitzung verwendet das jüngste vergleichbare Sitzungsmodell mit
mindestens einer gemeinsamen Gruppe, das vor ihrem Start bereits
gespeichert war. Sie prüft dessen Originale und lokale Rechnung erneut,
liest die Modellzahlen und gegebenenfalls den Prüfauftrag und bewertet sie
unverändert an den passenden neuen Fällen. Auch dieser Vergleich hat eine
eigene Forschungsfrage. Die nächste lokale Schätzung beruht ausschließlich
auf der neuen Sitzung. Frühere Prüfresultate werden nicht als zusätzliche
Marktbeobachtungen gezählt.

Pro Sitzung entsteht im separaten Offline-Speicher höchstens ein
unveränderlicher Beleg `rejected-entry-feedback-v1.json`. Ohne
Nachverfolgung entsteht keiner. Die [Tests](../../../tests/ops/test_scheduled_rejection_feedback_v1.py)
prüfen unter anderem die zweite Sitzung, negative Ergebnisse, Gleichstand,
fehlende Daten, überlappende Zeiträume und manipulierte Belege. Ein
Forschungsplan bestätigt weder unabhängige Prognosegüte noch einen
Kontogewinn. Es gibt keinen DDO-Eintrag, keinen Optimierungsauftrag,
keine Änderung produktiver Parameter und keine Einstiegsfreigabe.
