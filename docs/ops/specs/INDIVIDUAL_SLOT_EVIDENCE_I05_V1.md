---
docs_token: DOCS_TOKEN_INDIVIDUAL_SLOT_EVIDENCE_I05_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I05 · Bestätigte Haltedauer und ausführbarer Schließerlös

Ausgangspunkt ist bbdb698d2. Die [Quellenprüfung](../../../scripts/ops/individual_slot_sources_v1.py)
und der [Archivvergleich](../../../scripts/ops/prepare_individual_slot_trials_v1.py)
liefern dem [isolierten Vergleich](DOUBLE_PLAY_INDIVIDUAL_ECONOMICS_V1.md)
die belegten Eingaben. Sie schreiben keine Karten, Konten oder Modelle.
Die Entscheidung über einen Einstieg aus Leerstand und der Schutz einer
bereits offenen Position haben verschiedene Voraussetzungen. Eine fehlende
Einstiegsschätzung darf keinen erforderlichen Ausstieg verhindern.

## Von der Eröffnung zur Schätzung

Der [Kartenleser](../../../scripts/ops/compare_slot_entry_economics_v1.py)
stellt den ursprünglichen Markt aus den Rohantworten und der Bindung wieder her.
Karte, Auswahl, Budget, Mark, Buch, native Menge und Richtung müssen zum
Entscheidungszeitpunkt passen. Der neue Aufruf `compare_entry` erwartet
die Karte, das Verzeichnis der Sitzungen, einen versiegelten Auftrag und
ein versiegeltes Verzeichnis der Quellen mit ihren extern erwarteten Hashes.
Die Vollständigkeit des Verzeichnisses muss der aufrufende Prüfpfad belegen.
Ein Hash allein bestätigt weder Herkunft noch Vollständigkeit.

* Paper 2 verwendet je Sitzung die erste tatsächlich gebuchte Eröffnung aus
  leerem Bestand. Die Quelle besteht aus Sitzung, Manifest und Bestätigung.
  Der Kontoleser prüft die Buchungskette. Beim ersten Richtungswechsel
  muss der Schließanteil die alte Menge vollständig abbauen. Die größere
  Gesamtmenge enthält bereits die neue Seite. Diese ist keine zweite
  Eröffnung aus Leerstand. Die Bestätigung muss zum Fill, zur Entscheidung,
  zum Zyklus, zur Auswahl und zum Mark passen.
* Shadow 1 verlangt ein vollständig verifiziertes Paket mit typisierter
  Entscheidung, passendem Profil, Manifest und unverändertem Zyklusjournal.
  Beginn und Ende liegen auf der Uhr der bestätigten Rückgabe der Simulation.
  Diese Zeit ist keine Börsenzeit. Eine Teilreduktion beendet die Episode
  nicht. Erst ein vollständiger Abbau oder ein Vorzeichenwechsel tut das.
  Ein Wiedereinstieg setzt erneut den belegten Leerstand voraus.
* Der Verbraucher verarbeitet nur frühere, überschneidungsfreie und
  eindeutig zugeordnete Abschlüsse. Es gilt Eröffnung < Ende ≤ Bestätigung
  < Entscheidung. Schon Gleichheit am rechten Rand schließt den Fall aus.
  Künftige Ergebnisse fehlen auch im Hash der Schätzung. Gleicher Modus,
  Lane, Instrument, Börsenkennung, Kontrakteinheit, Währung und Seite sind
  erforderlich. Slot 4 und 5 bleiben getrennt.

Die Dauer in Sekunden ergibt sich aus der Differenz der Fills beziehungsweise
der Shadow-Rückgaben. Der Bestätigungsverzug betrifft die Verfügbarkeit.
Er verlängert die Dauer nicht. Ohne passende Dauer fehlt der Horizont.
Eine Beobachtung liefert eine Dauer, aber keinen belastbaren Vergleich.
Bei mehreren Episoden verwendet der bestehende Schätzer den Median.
Zwischen zwei Minutenrastern müssen beide Auswertungen tragen. Die Minuten
folgen der Kerzenauflösung. Funding und Verfall begrenzen die nutzbare Zeit.
Die Prüfung entfernt das beste Nettofenster und verlangt weiterhin einen
positiven Mittelwert. Das ist eine Empfindlichkeitsprüfung. Auch ein
positives Ergebnis bleibt unabhängig zu prüfen.

### Drei dokumentierte Paper-Eröffnungen

Alle drei ersten Fills waren Verkäufe. Die Verzögerungen stehen in Millisekunden.
Kartenverzug misst Veröffentlichung ab Entscheidung, Bestätigungsverzug ab Schlussfill.

| Sitzung und Revision | Instrument | Dauer in s | Kartenverzug | Bestätigungsverzug | Verwendung |
|---|---|---:|---:|---:|---|
| 8372691855028772, Slot 2, e34039a59 | UP-USDT-SWAP | 864,339958 | 3,3828 | 17,125 | Entwicklung erst nach Bestätigung |
| 49590594194, Slot 5, 6fe834f15 | BTW-USD_UM_XPERP-311024 | 30,940667 | 2,779 | 21,263 | reservierte Vergleichsrolle |
| paper-retry-3, 02b200844 | BTW-USDT-SWAP | 829,570987 | 2,945 | 5,217 | ausschließlich Diagnose |

UP begann bei 1797383885179449000 ns seit Epoch. Der erste Schlussfill
folgte bei 1797384749519407000 ns und die Bestätigung bei
1797384749536532000 ns. Alle Werte beziehen sich auf UTC. Die zehn
Wechsel aus Slot 2 erzeugen damit genau eine solche Dauer. Auch die 47
Wechsel aus Slot 5 und die 28 manuellen Wechsel liefern keine weiteren
Dauern für UP. Beim manuellen Lauf lässt sich die lokale Bestätigung
lesen. Ihr fehlt die unabhängige Bindung aus Schritt 08.

Keine der drei veröffentlichten Karten war zum ursprünglichen Entscheidungszeitpunkt
verfügbar. Für UP wurden beide Seiten erst zur Kartenzeit mit der jeweiligen
nativen Mindestmenge von einem Kontrakt verglichen. Das ist eine Prüfung
der Karte, keine Größenempfehlung. Beide Seiten ergaben
`NO_CONFIRMED_DURATION`. Das spätere Ergebnis der eigenen Eröffnung ist
ausgeschlossen. Die Shadow-Inventur ergab fünf unvollständige Pakete
und einen Abbruch vor dem Start. Auch lesbare einzelne Fills eines
abgebrochenen Laufs ändern daran nichts. Für Shadow fehlen damit sowohl
eine verwendbare Dauer als auch ein vollständig belegter Schließvergleich.

## Von der offenen Position zur Schutzentscheidung

Der [Leser von 31a](../../../scripts/ops/prepare_double_play_profit_guard_v1.py)
rekonstruiert das Konto vor jeder Entscheidung. Er prüft alte Menge,
Einheiten, Einstand, Gebühren, Funding, Stop, Erhaltungsmarge, Frist,
Datenalter, Buch und Liquiditätsfreigabe. Ungeklärte Kosten sind kein
Nullwert. Dieser Paper-Pfad akzeptiert nur nachgewiesenes Funding von null.
Die Gegenseite des Buchs muss die gesamte offene Menge abdecken.
Die Ausführung über die Buchstufen enthält bereits den Preiseffekt.
Der Vergleich setzt keine zusätzliche pauschale Slippage an.

Für den neuen Schutzvergleich muss außerdem der frühere Policy-Eingang
zum ursprünglichen Digest passen. Aus den Empfangsbelegen für Mark,
Buch und Kerzen werden das damalige Buch und der vollständige Abbau
erneut berechnet. Die spätere Karte liefert nur die prüfbare Darstellung
des Eingangs. Messung und Empfang müssen rechtzeitig gewesen sein.
Auf einer Kopie wird ausschließlich das alte Gewinnschutzsignal
neutralisiert. Andere Ausstiege und Reduktionen haben Vorrang.

| Schritt bei der ersten geeigneten UP-Entscheidung | Nachrechnung in USDT |
|---|---:|
| 32 Short-Kontrakte zu je 10 UP, Einstand 0,0766 | 24,512000 |
| Rückkauf über die Angebotsseite, 320 UP zu 0,0762 | 24,384000 |
| Differenz vor Gebühren | 0,128000 |
| Zugeordnete Einstiegsgebühr laut Paper-Profil, 24,512 × 0,0005 | 0,012256 |
| Schließgebühr laut Paper-Profil, 24,384 × 0,0005 | 0,012192 |
| Nettoergebnis bei sofortigem Abbau | 0,103552 |
| Zahlungsstrom des Rückkaufs einschließlich Schließgebühr | −24,396192 |

Der Gebührensatz ist der archivierte Satz der Simulation. Er hat keine
Gültigkeitszusage für heutige Ausführungen. Die Distanz D von
0,0006372710628702778 Preiseinheiten je UP entspricht bei 320 UP
0,203926740118488896 USDT. Gegenbewegung geteilt durch D und Netto
geteilt durch diesen Geldwert bestimmen die Ähnlichkeit. Aus jeder
früher bestätigten Episode derselben Bindung und Seite zählt der nächste
Punkt. Der spätere tatsächliche Zahlungsstrom abzüglich des damals
möglichen sofortigen Zahlungsstroms misst den Haltemehrwert. Er wird
auf die aktuelle Geldgröße von D umgerechnet. Ein Schutzsignal setzt
einen negativen Mittelwert voraus, der auch nach Entfernen des kleinsten
Haltemehrwerts negativ bleibt. Die Regel kann nur eine Reduktion auslösen.

### Vollständiger Abgleich mit 31a

| Entscheidungspunkt | UP, Slot 2 | BTW, Slot 5 |
|---|---:|---:|
| Nach Veto ausgeschlossen | 54 | 0 |
| Regulärer Ausstieg einschließlich Vetofall | 7 | 47 |
| Abgelaufen | 1 | 0 |
| Bestehende Risikoprüfung | 0 | 1 |
| Netto höchstens null | 132 | 1 909 |
| Liquidität gesperrt | 42 | 2 |
| Keine passende Vorgeschichte | 3 | 81 |
| Eine frühere Episode | 2 | 192 |
| Halten im Mittel günstiger | 0 | 470 |
| Unentschieden | 0 | 229 |
| Schließen im alten Vergleich | 0 | 1 100 |
| Summe | 241 | 4 031 |

Die fünf zulässigen Punkte für UP stammen aus zwei Episoden. Alle Mark-
und Buchempfänge lagen vor der jeweiligen Entscheidung. Die Nettoangaben
sind alternative Momentaufnahmen derselben Positionen und dürfen nicht
addiert werden.

| Entscheidung in UTC am 16.12.2026 | Karte später in ms | Netto in USDT | Frühere passende Episoden | Ergebnis der Kopie |
|---|---:|---:|---:|---|
| 01:18:25,643496 | 2,7461 | 0,103552 | 0 | Halten |
| 01:18:31,204687 | 2,5000 | 0,199600 | 0 | Halten |
| 01:18:32,535978 | 2,9750 | 0,199600 | 0 | Halten |
| 01:44:43,764729 | 2,3390 | 0,038626 | 1 | Halten |
| 01:44:51,088596 | 4,0560 | 0,038626 | 1 | Halten |

Die beiden letzten Haltemehrwerte waren mit rund −0,00125149 und
−0,00124983 USDT negativ. Beide stützen sich auf dieselbe einzige frühere
Episode. Damit fehlt die Gegenprobe ohne diese Episode. Die Ergebnisse von
Slot 5 reproduzieren lediglich [31a](DOUBLE_PLAY_PROFIT_GUARD_V1.md).
Sie fließen weder in die Schätzung noch in die neue Schutzentscheidung ein.

## Warum der bisherige Abstand bestehen bleibt

Der [Wert 200](../../../src/ops/exit_policy_producer_binding_v1/constants_v1.py)
ist im verfügbaren Ausgangsstand 9397d04a3 als fester Preisabstand
dokumentiert. Eine empirische Kalibrierung ist dort nicht belegt.
Der [Verbraucher](../../../src/ops/exit_policy_producer_binding_v1/producers_v1.py)
prüft Long ab Einstand plus 200 und Short bis Einstand minus 200.
Die größte günstige Markbewegung betrug bei UP 0,0012 und bei BTW 0,1121
in der jeweiligen Preiseinheit. Kein Punkt erreichte die Schwelle.
Das zeigt ihre fehlende Wirkung in diesen Fällen. Es belegt keine
unabhängige Überlegenheit des Ersatzes. Der Betrieb bleibt unverändert.

## Reproduktion

```sh
./scripts/pt -B -m scripts.ops.prepare_individual_slot_trials_v1 "$ARCHIV"
```

Der absolute Archivpfad enthält genau je eine Fassung der Schritte 06,
07, 08, 09, 30, 31 und 31a. Der Leser folgt den gebundenen Hashes ab
31a und prüft die zugehörigen lokalen Originale. Die Shadow-Inventur
bezieht sich auf den lokalen Bestand zum Lesezeitpunkt. Zwei getrennte
Auswertungen am 17.12.2026 ergaben nach JSON-Rücklesen denselben
SHA-256-Wert des Berichtsinhalts
`cea9fb8bba85f2f8344ff2a4b56bafe4575918b3dce57c661e5731c719879ce3`.
Ändert sich der Bestand, kann sich auch der Bericht ändern.

Die [Tests](../../../tests/ops/test_individual_slot_sources_v1.py)
prüfen zusätzlich vertauschte Belege, Zeitgrenzen, Wiederholungen und
fehlende Deckung. Die Ausgabe erteilt keine Handels-, Trainings- oder
Übernahmefreigabe. Eine unabhängige Bestätigung und die getrennte
Simulation von Abbau und Anschlussposition bleiben offen.
