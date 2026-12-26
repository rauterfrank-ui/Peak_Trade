# Testbetriebsmodus

Die Testphase umfasst Testnet, Paper-Test und Shadow-Test. Eine Abnahme ist an den einzelnen Slot, seinen Betriebsmodus und den geprüften Quellstand gebunden.

## Einen Slot einzeln starten

Der Operator wählt den Slot und den Startzeitpunkt für jede Sitzung einzeln. Jeder Einstieg prüft seine eigenen Quellen und Freigaben. Mehrere Einzelaufträge dürfen sich zeitlich überschneiden. Der Start eines Slots löst keinen anderen aus.

Die aktualisierten Einzelstarter gleichen auf demselben Rechner und unter demselben macOS-Benutzer die vollständige OKX-Kontraktkennung auch über verschiedene Arbeitskopien hinweg ab. Zwei Laufzeiten desselben Basiswerts bleiben verschiedene Kontrakte. Bei einer neuen Vorbereitung überspringen Shadow und Paper einen belegten Kontrakt in der gültigen Rangliste. Die Ersatzwahl erhält eine eigene geprüfte N5-Zuordnung. Die ursprüngliche Frist wird dabei nicht verlängert. Slot 3 schließt belegte Kontrakte vor der Demo-Eignungsprüfung aus. Die Demo-Freigaben bleiben unverändert.

Beim Start und bei der Wiederaufnahme prüft der Starter die Belegung erneut. Ist der vorbereitete Kontrakt inzwischen vergeben, startet keine zweite Sitzung damit. Eine bereits gebundene Sitzung wechselt das Instrument nicht. Eine neue Auswahl erfordert eine neue Vorbereitung. Die Prozesssperre endet mit dem letzten zugehörigen Dateideskriptor. Sie sagt nichts über den Abschluss offener Demo-Positionen aus. Für diese gelten weiterhin die Testnet-Prüfungen.

Beim Versionswechsel die laufenden Sitzungen des alten Stands auslaufen lassen, bevor Einzelstarts mit der neuen Version beginnen. Alte Prozesse melden ihre Belegung nicht rückwirkend. Die Sperrdateien während des Betriebs unverändert lassen.

- **Slot 1 · Shadow.** Der [Einzelstarter](../../../scripts/ops/shadow_slot1_single_run_v1/controller.py) bietet Vorbereitung, Start, Status und Stopp für den eigenen Sitzungsordner. Die vorbereitete Beobachtung läuft 120 Minuten.
- **Slot 2 · Paper.** Der [Paper-Einstieg](../../../scripts/ops/slot2_paper_v1.py) bindet das veröffentlichte Instrument an das virtuelle Konto. Beim Start bestimmt `--duration-seconds` das Sitzungsfenster.
- **Slot 3 · BTC-Demo/Testnet.** Der [Demo-Host](../../../scripts/ops/run_btc_demo_bounded_host_v1.py) prüft seine Konfiguration separat. Zur Ausführung braucht er den ausdrücklichen, sitzungsgebundenen Operator-Startbeleg.
- **Slot 4 · Shadow.** Der [Einzelstarter](../../../scripts/ops/slot4_shadow_v1.py) prüft, ob die veröffentlichte Zuweisung für `LANE_4` bis zum Ende der angeforderten Laufzeit gilt. Der Host prüft die Einstiegszulassung beim tatsächlichen Sitzungsbeginn erneut. Bei der Vorbereitung einer neuen, isolierten Testgruppe mit `prepare_five_slot_entry_selections_v1 --bootstrap-waiting-slots` berücksichtigt `--slot4-shadow-duration-seconds 7200` die zwei Stunden und die Anlaufzeit bei der Veröffentlichung. Der Einzelstarter legt Profil, Freigabe und Belege im eigenen Sitzungsverzeichnis an.
- **Slot 5 · Paper.** Der [Paper-Einstieg](../runbooks/SLOT5_PAPER_V1.md) verwaltet die eigene Sitzung mit separat gewählter Laufzeit.

```sh
./scripts/pt -m scripts.ops.slot4_shadow_v1 \
  --run-root "$SITZUNGSZIEL" --duration-seconds 7200 \
  --topology-root "$N5_TOPOLOGIE" --ranking-root "$CAP22" --universe-root "$CAP21" \
  --operator "$OPERATOR" --freigabe-identitaet "$FREIGABE"
```

Die drei Quellordner gehören zur selben Veröffentlichung und zur ausgecheckten Revision. Das Sitzungsziel ist ein neuer absoluter Pfad unter einem vorhandenen isolierten Elternverzeichnis.

## Shadow-Test auf Slot 1

Der eigenständige Einzeltest ist auf dem Merge-Commit `d0a7f95a125b1473e3746d6625d6288c30df69dc` abgenommen. Der zugehörige Release-Tag fixiert den vollständigen Quellbaum. Die beiden Dateien in diesem Verzeichnisbaum entsprechen den Anhängen des [unveränderlichen GitHub-Releases](https://github.com/rauterfrank-ui/Peak_Trade/releases/tag/testbetrieb/shadow/slot-1/v1).

- [Kausale und semantische Kette mit Offline-Prüfbefehl](shadow/slot-1/v1/Slot-1-Referenz.md)
- [Abnahme der sechs Netto-Umkehrungen mit Quell- und Belegprüfsummen](shadow/slot-1/v1/Slot-1-Abnahme.json)

Die relativen Belegnamen im Abnahme-JSON bezeichnen Dateien im ursprünglichen Offline-Archiv. Das Release enthält die zusammengefasste Abnahme und ihre Prüfsummen.

## Paper-Test auf Slot 2

Slot 2 startet als eigenständige Paper-Sitzung mit seiner veröffentlichten N5-Zuweisung, der zugehörigen Cap24-Bindung und dem virtuellen Startkonto. Beim Einstieg begrenzt die Kostenreserve die native Kontraktmenge. Vor der simulierten Buchung prüft Paper das Budget erneut. [Vorbereitung, Einzelstart und Sizing](../runbooks/UP_PAPER_MEASUREMENT_V1.md#einzelstart-von-paper-auf-ranking-slot-2)

**Offline-Nachweis vom 4. Dezember 2026.** Auf Quellstand `46c2a9214` wurde der Paper-Treiber für AKE-USDT-SWAP in drei Prozessen am selben Sitzungsverzeichnis ausgeführt. Grundlage waren archivierte Slot-2-Marktpakete. Im ersten Wechselpaket wurde ausschließlich die Ask-Tiefe auf insgesamt 50 Kontrakte reduziert. Für den Wechsel von 339 Short auf 330 Long waren 669 Kaufkontrakte erforderlich.

1. Paper stellte die Umkehr wegen unzureichender Tiefe zurück. Vor dem Prozessende lag das ausstehende Wechselsignal ohne Umkehrbuchung vor.
2. Nach dem Wiederanlauf führte das nächste archivierte Paket mit ausreichender Tiefe zur Buchung aller 669 Kontrakte. Zyklus-ID und Entscheidungssiegel stimmten mit dem ausstehenden Signal überein.
3. Nach einem zweiten Wiederanlauf ergab derselbe Markttick `WAITING_FOR_NEW_MARK`. Buchungsbeleg, zwei Fills einschließlich Ersteinstieg, 330 Long und Equity von 24,940016295 USDT stimmten mit dem vorherigen Stand überein.

Das lokale Prüfarchiv `ake-slot2-neustart-pVo1ma5d` unter `offline-replays` enthält den Prüfablauf und die Sitzungsbelege. Der SHA-256 des Umkehrbuchungsbelegs ist `20e4d077d48c1cb3c63ff665f8a922ab039b895e8077d4e1764a858ec3438bf0`. Geprüft wurde die Wiederaufnahme einer vor der Ausführung zurückgestellten Umkehr.

### Prozessabbruch an der Umkehrbuchung

Drei weitere Offline-Läufe am Quellstand `57723d228` verwendeten dieselbe AKE-Paketfolge und den beschriebenen Tiefenengpass. Die Paketnummern sind die nullbasierten Indizes der zeitlich sortierten Aufnahmen im Replay.

- **Abbruch unmittelbar nach dem Schreiben.** Im Archiv `ake-slot2-buchungsabbruch-QJ0fv6Rn` existierte beim Abbruch der Umkehrbeleg, aber erst die ursprüngliche Short-Episode. Beim Neustart stellte Paper die Long-Folgeepisode aus dem Beleg her. Die erneute Lieferung des gebuchten Ticks ergab zwei Fills einschließlich Ersteinstieg und 330 Long.
- **Abbruch unmittelbar vor dem Schreiben, gleicher Tick.** Im Archiv `ake-slot2-vor-buchung-u9u2c5Ny` existierte beim Abbruch noch kein Umkehrbeleg. Bei erneuter Lieferung von Paket 117 entsprach der gespeicherte Beleg vollständig der vor dem Abbruch berechneten Buchung. Eine weitere Lieferung desselben Ticks ließ Position, Buchungsbeleg und Fill-Anzahl unverändert.
- **Abbruch unmittelbar vor dem Schreiben, neuer Tick.** Im Archiv `ake-slot2-neuer-tick-oBnORDor` wurde Paket 117 nach dem Neustart übersprungen. Die Funding-Prüfung wies Paket 118 ab. Nach einem weiteren Prozessstart buchte Paket 119 unter derselben Entscheidungs-ID und demselben Siegel 669 Kontrakte zu 0,0007317 USDT. Alle 13 Quellenprüfsummen im Buchungsbeleg gehörten zu Paket 119. Der abschließende Wiederholungstick ergab `WAITING_FOR_NEW_MARK`, zwei Fills und 24,919842915 USDT Equity.

Jedes dieser lokalen Prüfarchive unter `offline-replays` enthält den Prüfablauf und die SHA-256-Prüfsumme der bestätigten Buchung in `first-booking.sha256`.

### Dynamic Scope im AKE-Replay

Auf Prüfstand `ca9a2eb10` wurden 58 besetzte Paper-Zyklen mit den gemeinsamen Double-Play-Kernfunktionen nachgerechnet. Pro Zyklus lieferten 61 finale PT1M-Markkerzen 60 Logreturns. Deren Populationsstandardabweichung mal aktuellem Instrument-Markpreis ergab den gespeicherten Scope-Abstand. Laufende Referenz, gebuchte Seite, Gegenbewegung und Wechselbedingung stimmten in allen 58 Zyklen überein. Ausgangspunkt war die gebuchte Short-Position mit der ersten gespeicherten Referenz.

Die acht Umkehrungen wurden in den besetzten Zyklen 6, 27, 39, 41, 45, 48, 54 und 57 jeweils einmal gebucht. Der Vergleich belegt die Mechanik für diese Offline-Eingaben. Eine unabhängige N1-Live-Sitzung war nicht Teil des Vergleichs. Das lokale Prüfarchiv `ake-slot2-dgonqaj5` enthält `scope-cycles.json` (SHA-256 `08dd23f05a2a6c6712c3ea59827e45172bd8c2195a19187fe61120b743440e19`) und die Originalzuordnung in `replay-steps.json`.

**Zeitliche Semantik der besetzten Position.** Die finalen Minutenkerzen liefern die Volatilität. Ein frischer, zugelassener Instrument-Mark kann den L10-Wechsel bereits innerhalb der laufenden Minute auslösen. Sobald der Kern den Wechsel für die gebuchte Episode bestätigt, prüft Paper die Ausführbarkeit im selben Aufruf mit demselben Marktpaket. Sind Menge, Budget, Datenfrische und Liquidität zulässig, bucht Paper ohne weitere Bestätigungskerze und ohne zusätzlichen Markttick. Im AKE-Replay war das bei allen acht Wechseln der Fall.

Bei unzureichender Tiefe bleibt die bisherige Position gebucht. Ein späteres zulässiges Paket kann dieselbe ausstehende Entscheidung zu seinen eigenen Ausführungsbedingungen erfüllen. Für die Latenzmessung beginnt die Zeit weiterhin am ursprünglich auslösenden Mark. Sie endet mit der bestätigten Buchung einschließlich Accounting-Readback und Nachfolgeepisode. Eine Wiederaufnahme darf diesen Endzeitpunkt nicht rückdatieren. Der Nachweis der Buchung im selben Zyklus liefert für sich keinen gemessenen Ende-zu-Ende-Wert in Millisekunden. [Messpunkte und 300-ms-Auswertung](../runbooks/UP_PAPER_MEASUREMENT_V1.md#was-die-300-ms-messen)

Für die acht AKE-Umkehrungen lagen zwischen auslösendem Börsen-Mark und simuliertem Fill-Zeitpunkt 33,1 bis 120,6 ms (Median 44,4 ms). Der Planner setzt diesen Fill-Zeitpunkt vor dem Schreiben und Wiederlesen der Buchung. Im Archiv fehlt für alle acht Wechsel die Bestätigungszeit nach der Folgeepisode. Die 300-ms-Kennzahl bleibt für diesen Lauf offen.

### GPRO: Zeitmessung und Funding-Belege vom 4. Dezember 2026

Auf `f479ec2a9` wies N5 dem eigenständigen Paper-Host auf Slot 2 GPRO-USDT-SWAP zu. Zwischen dem Börsen-Mark des L10-Wechsels und der bestätigten virtuellen Umkehr von 40 Long auf 39 Short lagen 204,614 ms. Der unabhängige WebSocket-Mitschnitt enthielt keinen Mark mit genau diesem Börsenzeitstempel. Der Abstand vom WebSocket-Empfang bis zur Bestätigung bleibt daher offen. Das lokale Sitzungsarchiv heißt `slot2-paper-messung-20261204-2kNKkJtj`.

26 Marktpakete scheiterten an der Funding-Prüfung. Bei zehn davon war bereits ein neuerer Funding-Stand derselben Periode bekannt, dessen Börsenzeitstempel beim erneuten Abruf höchstens 180 Sekunden zurücklag. Der chronologische Offline-Vergleich verwendete für diese zehn Pakete den früheren Originalbeleg mit seinen beiden ursprünglichen Zeiten. Sechs Pakete erreichten eine Entscheidung (ein Erstkauf und fünfmal Warten). Drei scheiterten an der maximalen Aufnahmezeit von 15 Sekunden, eines an unterschiedlichen Kerzenzeiten von G17 und C1. Im Kontrolllauf stimmten Status und Ablehnungsgrund aller 33 abgeschlossenen Folgeabfragen mit dem Original überein.

Im Vergleich erfolgte der Erstkauf von 40 Kontrakten zwei Abfragen früher zu 0,6030 statt 0,6110 USDT. Beide Läufe kehrten beim selben Marktpaket um. Der Vergleich endete mit 40 Short, die Originalsitzung mit 39 Short. Die zehn Einzelbefunde liegen im lokalen Prüfarchiv `gpro-slot2-funding-1AuztiNQ` unter `validiert&#47;ergebnis.json` (SHA-256 `3b6750ac3529026b925d6a429f87257c8c44c9af325a890d9ffeeb98f5f834a1`).

**Grenze des Vergleichs.** Die sechs Entscheidungen entstanden beim Einsetzen des früheren GET-Belegs mit dessen ursprünglicher Abrufkennung und `historical_reuse=false`. Bei ausdrücklicher Kennzeichnung der Wiederverwendung mit `historical_reuse=true` wies die bestehende Quellenprüfung alle zehn Pakete mit `ZKP_PAPER_PUBLIC_GET_UNPROVEN:funding` ab. Der Vergleich belegt die Wirkung einer möglichen Änderung. Für den regulären Einsatz wäre ein eigener Nachweis nötig, der den verwendeten Funding-Stand mit dem aktuellen Abruf und der Entscheidung verbindet.

### Slot 2 beim Funding-Wechsel im BTW-Archiv

**Isolierte Probe vom 12. Dezember 2026.** Das Paper-Fenster vom 4./5. Dezember auf `02b200844` betraf BTW-USDT-SWAP, Rang 2, Auswahl `ssf_139b85ceb6013879f289e86c`. Der Replay verwendete den Quellbaum von `89e75fd98` und eine simulierte Uhr. Bis Mitternacht stimmten der Short-Einstieg und die drei Umkehrungen in Seite, Menge, Buchungspreis und Gebühr mit dem Archiv überein. Vor dem Funding hielt das virtuelle Konto acht Long.

| Markereignis am 5. Dezember in UTC | Beobachtung und Wirkung |
| --- | --- |
| 00:00:07,414 | Ein separater Beobachter ermittelte mit G17, GGE und L6 bis L10 den Wechsel von Bull auf Bear. Der Rückgang von 2,9628 auf 2,9345 betrug 0,0283 bei einem Abstand von 0,02328907. Der veraltete Funding-Beleg sperrte die Ausführung. |
| 00:03:44,848 | Das erste vollständige Paket führte zu einer Belastung von 0,0011782 USDT für die bisherige Long-Position. Nach Wiederlesen gab der Prüfaufrufer dasselbe frische Paket erneut an den Paper-Host. Dessen eigene Entscheidung `6c2bb8fc` führte zu einem simulierten Verkauf von 16 Kontrakten zu 2,8563 und einer Folgeposition von acht Short. |
| 00:04:24,273 | Hier hatte der ursprüngliche Lauf umgekehrt. Der Replay meldete bereits `WAIT` auf der Folgeepisode. Der Abstand von 39,425 Sekunden zwischen den beiden Markereignissen ist keine gemessene Verarbeitungslatenz. |

Die vorgezogene Beobachtung war im Versuch an die ursprüngliche Episode gebunden. Der reguläre Host beendet den ersten Aufruf mit `FUNDING_BOOKED`. Die zweite Übergabe und die Prüfung des frühen Belegs erfolgten außerhalb des Dienstes. Der reguläre Umkehrplan enthält keine Referenz auf diesen frühen Beleg. Kein externer Auftrag und keine Bestätigung der Börse.

Der [Offline-Test für Slot 2](../../../tests/ops/test_slot2_paper_funding_switch.py) prüft die Buchungsgrenze mit synthetischen AKE-Daten für beide Richtungen. Er liest den Host nach der Funding-Buchung neu ein. Ist das Orderbuch abgelaufen, muss der Wechsel an der alten Episode ausstehen und erst mit frischen Ausführungsdaten unter demselben Scope-Digest buchen. Die erneute Vorlage nach der Umkehr darf weder eine weitere Abrechnung noch einen weiteren Fill erzeugen. Der Test beginnt bei einer festen Instrumentbindung. Er prüft weder N5 noch den separaten Beobachter des BTW-Replays.

Der lokale Nachweis `slot2-n1-funding-cGoKYGwp` enthält 32 im Manifest erfasste Dateien. SHA-256 von `manifest.sha256` ist `f0ad1a40a3bac4fbf6495ea1a611caf0bc1688f5ec85ba91c4d625ba5f75cddc`. Die Rohdaten bleiben außerhalb des Repositories.

### Slot 2 · Preis einer simulierten Netto-Umkehr

Der [Paper-Host](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) nutzt die [Buchstufenprüfung](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_reversal_v1.py) ausschließlich für den per Ranking gebundenen Slot 2. Der Ersteinstieg bleibt eigenständig. Bei offener Position liefert N1 den Wechsel und die Exit-Entscheidung. Die Freigabe für eine Nettomenge von Ziel minus Bestand bleibt beim bestehenden Planer. Bei einem ausstehenden Wechsel können Signal und späterer ausführbarer Mark zu verschiedenen Abrufen gehören.

1. Der auf das Tickraster gerundete Prüfpreis bleibt für die erste Risiko- und Tiefenprüfung erhalten. Für den Kauf zählen die benötigten Ask-Stufen, für den Verkauf die Bid-Stufen. Die Summe aus Preis mal entnommener Kontraktmenge ergibt geteilt durch die Nettomenge den Buchungspreis. Auch ein Durchschnitt zwischen zwei Ticks ist möglich.
2. Die Stufensumme mal Kontraktgröße ergibt den Nominalwert in der Kurswährung. Darauf fällt die Paper-Gebühr an. Nur die nachteilige Differenz zum Ausführungsmark zählt als Slippage. Die effektiven Kosten einschließlich der Reserve für Ausstieg und Funding müssen die Kapital-, Verlust- und Liquiditätsgrenzen erneut einhalten.
3. Der Plan bindet die öffentlichen Antworten mitsamt Herkunft und Uhrzeiten. Vor der ersten Buchung und beim Wiederlesen rekonstruiert der Leser den ausführbaren Markt und prüft Plan, Nettomenge und Fill am gebundenen Buchungszeitpunkt. Der bestehende Writer prüft Cursor, Entscheidung, Siegel, Kontodigest und Folgeepisode. Eine lokale Paper-Bestätigung erzeugt keine Order bei OKX.

Die [Offline-Tests für Buchpreis und Wiederaufnahme](../../../tests/ops/test_slot2_paper_reversal_v1.py) decken beide Richtungen, vorteilhafte und nachteilige Preise, veränderte Belege und doppelte Vorlage ab. Der Quellstand und das Sitzungsprofil bleiben gebunden. Alte Sitzungen werden nicht umgeschrieben. Die Versorgung von N1 bei fehlenden Funding-Daten bleibt ein eigener Prüfpunkt.

### Slot 2 · Übergabe nach bestätigtem Funding

Bei einer offenen Position im per Ranking gebundenen Slot 2 verarbeitet der [Paper-Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) zuerst alle fälligen Abrechnungen auf der bisherigen Episode. Nach bestätigter Buchung prüft er Episode, Auswahl und Funding-Periode. Er speichert die Abrechnungsquittung im Abrufordner unter `funding-result.json`. Das Kontojournal bleibt maßgeblich.

Ein Mark nach dem letzten Abrechnungszeitpunkt darf im selben Durchlauf genau einmal zur Positionsführung zurück. Die Instrumentkarte validiert dieselben Originaldaten erneut und liest das Budget aus dem Konto nach Funding. Erst dann bewertet N1 den Mark. Der Ersteinstieg bleibt außen vor. Ein Mark am Stichtag selbst, ein abgelaufenes Paket, ein Stoppsignal oder ein beendetes Fenster erlauben keine zweite Verarbeitung. Ein möglicher Fill benötigt weiterhin seine eigene Prüfung. Das abschließende Paketergebnis steht bei regulärem Abschluss in `result.json`.

Die [Offline-Tests](../../../tests/ops/test_slot2_paper_v1.py) prüfen beide Umkehrrichtungen, Halten, Grenzzeit, Ablauf, Stopp, Wiederholung und Wiederaufnahme. Nach einem Prozessabbruch liest der Host die gebuchte Abrechnung wieder ein und fordert im regulären Ablauf neue Daten an. Er holt keine veralteten Ausführungen nach. Der Umgang mit fehlenden Funding-Belegen vor der Abrechnung bleibt getrennt.

## Slot 2 während einer Funding-Lücke

Bei einer offenen, per Ranking gebundenen Slot-2-Paper-Position mit bestätigtem P5-Zustand wertet der [Beobachter](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_scope_watch_v1.py) Mark, Index und das passende Paar abgeschlossener Mark- und Handelskerzen getrennt von der Funding-Zulassung aus. Während der Wiederholpause nach einem Funding-Fehler fragt der Treiber Mark und Index mit einem Zielabstand von 200 ms ab. Die Prüfung umfasst die Originalbytes, die Instrument- und Sitzungsbindung, die Zeitstempel und die Gültigkeit des zuletzt gelieferten Kerzenpaars. Veraltete, doppelte oder nicht zuordenbare Eingaben liefern keinen neuen Zustand. Ein blockierter GET oder das Lesen des vollständigen Pakets kann den Takt verlängern.

Die Beobachtung führt die kanonische G17-, GGE- und L10-Rechnung in einer eigenen Belegkette unter `slot2-scope` weiter. Der Anfang ist an die tatsächliche Position, Episode, Auswahl und den letzten P5-Zustand gebunden. Der Beobachter schreibt weder einen P5-Cursor noch eine Buchung. Rückkehr zum gehaltenen Regime innerhalb der Lücke kann deshalb keine zweite Umkehrbuchung auslösen.

Bei einem wieder zulässigen Mark vergleicht der [Paper-Host](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) die Beobachtung mit der Projektion des bestätigten Zustands beziehungsweise der gebundenen ausstehenden Umkehr. Bei Widerspruch bleibt die Position mit `SCOPE_RECHECK` unverändert. Beim Halten muss auch die laufende Referenz passen. Jede neue reguläre Prüfung braucht einen frischen Mark. Die Belege unter `slot2-scope&#47;reviews` dokumentieren das Veto oder die Weitergabe an die ursprünglichen Prüfschritte. Eine übereinstimmende Richtung hat keine eigene Ausführungsbefugnis. Die [Offline-Tests](../../../tests/ops/test_slot2_paper_v1.py) prüfen beide Seiten einschließlich Rückwechsel, neuem Wechsel, geschädigter Belegkette und simulierter Buchung.

## Slot 2 und die DDO-Beobachtung

Die [isolierte Gegenprobe](../../../tests/ops/test_slot2_paper_ddo_v1.py) trennt den DDO-Schreibzeitpunkt von der bestätigten Paper-Umkehr. In beiden Richtungen bleiben die Funding-Prüfung, der zwischenzeitliche Rückwechsel, die erneute N1-Entscheidung und die Netto-Buchung wirksam. Die Probe schreibt die Beobachtungen des Umkehrzyklus erst nach der Bestätigung und prüft das idempotente Wiederlesen. Das vorübergehende Halten im Arbeitsspeicher allein schützt die Beobachtungen bei einem Prozessabbruch noch nicht.

Die Handelsentscheidung ist über das L10-Siegel und die ursprüngliche Entscheidung nachzuweisen. Das Scope-Label eines einzelnen DDO-Produzenten ersetzt weder das Siegel noch den Fill. Der vollständige Zyklusbezug, die verschiedenen Zeitstempel und die Unterscheidung zwischen alter und neuer Position müssen erhalten bleiben.

### Dauerhafte Übergabe in der isolierten Probe

Die [Slot-2-Übergabe](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_ddo_v1.py) speichert je ausgewertetem Positionszyklus ein unveränderliches Paket unter `slot2-ddo&#47;cycles`. Das Paket bindet den ursprünglichen Positionsbezug, die Markquelle, die Entscheidungs-ID und das L10-Siegel an die DDO-Einträge. Es hat keine Buchungswirkung. Ein separater Leser verarbeitet die Pakete in Zyklusfolge. Er prüft das Journal auch bei vorhandenen Quittungen und quittiert neue Pakete in `slot2-ddo&#47;receipts` erst nach dem Wiederlesen. Bei Abbruch zwischen Einträgen kann der Leser die Originale idempotent nachreichen.

Die Tests halten den Schreiber nach dem ersten Eintrag an und lassen die nächste Entscheidung bis zur simulierten Bestätigung laufen. Sie prüfen außerdem einen manipulierten Siegelbezug, einen Eintrag aus einem fremden Zyklus und ein verkürztes Journal.

### Rückstau in der isolierten Slot-2-Probe

Der direkte Aufruf von `publish` bleibt synchron. Alternativ friert `Slot2PaperDdoBuffer.offer` die Beobachtung nach dem Positionszyklus im Arbeitsspeicher ein. Der Aufrufer liest dafür den Scope und bindet das Paket an die Entscheidung. Er wartet auf keinen DDO-Schreibvorgang. Ein einzelner Produzent und ein getrennter Schreiber verwenden einen nach Paketanzahl begrenzten Puffer. `BUFFERED` bestätigt nur die Aufnahme in den Puffer. Bei Überlauf oder fehlender Bindung meldet der Aufrufer `OBSERVATION_GAP` mit Grund und Entscheidungs-ID. Kein älteres Paket wird verdrängt.

Der Schreiber entfernt das älteste Paket erst nach erfolgreichem Speichern und Wiederlesen mit `persist_one`. Bei Platzmangel bleibt es zur Wiederholung im Speicher. Erst `drain` prüft die Einträge im Journal und quittiert sie. Nach einem Prozessabbruch zählt `missing_decisions` anhand der Umkehrbuchungen, vorhandener Paper-Ergebnisse und Zeitquittungen die Entscheidungen ohne Paket auf. Das prüft die Abdeckung der Paketübergabe. Verlorene Originaldaten können daraus nicht wiederhergestellt werden. Die Probe simuliert Platzmangel am DDO-Speicher. Ein Ausfall des Paper-Kontospeichers ist nicht abgedeckt.

### DDO im Slot-2-Paper-Treiber

Der [Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) aktiviert den getrennten Schreiber ausschließlich für eine offene, per Ranking gebundene Slot-2-Paper-Position im Perpetual. Das gilt nach dem bestätigten Ersteinstieg und bei der Wiederaufnahme. Der Ersteinstieg, Lieferkontrakte, feste Instrumentprofile und andere Slots behalten ihre eigenen Pfade.

- Nur der exakte Journalpfad der Sitzung unter `LANE_2` darf den Beobachter verwenden. Eine abweichende Adresse im gebundenen Kontext erhält keine Schreibbindung. Der gemeinsame Capture-Aufruf bleibt außerhalb dieses Kontexts unverändert.
- Nach dem Core-Zyklus und vor einem möglichen Episodenwechsel friert der Treiber Mark, Scope, L10-Siegel, ursprüngliche Positions-ID, Entscheidung und DDO-Einträge ein. Der Beobachter erteilt keine Order- oder Lernfreigabe. Die DDO-Aufnahme ist im Core ausdrücklich ohne synchrone Journalquittung. Ein späterer DDO-Beleg ändert den damaligen Exportstatus nicht.
- Ein separater Schreiber sichert die Pakete in Reihenfolge. Die technische Puffergrenze beträgt 768 Pakete. Beim Wiederanlauf prüft er bestehende Pakete. Nach je 128 gespeicherten Paketen und am Ende prüft er das Journal. Die Schleife der Positionsführung wartet dabei auf keine DDO-Quittung. Erst nach Ende der Schleife wird der Schreiber unter der Sitzungssperre beendet. Langsame Speicherung kann diesen Abschluss verzögern.
- `slot2-ddo&#47;status.json` dokumentiert die DDO-Abdeckung getrennt vom Paper-Abschluss. `NO_DDO_PACKETS` bezeichnet einen leeren Bestand. `DDO_VERIFIED` gilt für geprüfte Pakete und die verfügbaren unabhängigen Paper-Ergebnisse. `DDO_INCOMPLETE` zeigt unter anderem fehlende Entscheidungsbelege, abgelehnte Beobachtungen oder offene Schreibfehler. Ist auch der Statuspfad ausgefallen, meldet der Treiber den Fehler im Log. Ein fehlender Bericht belegt keine Vollständigkeit.

### Slot 2 nach Abbruch zwischen Umkehrbuchung und Zeitquittung

Der unveränderliche Eintrag unter `reversals` belegt die simulierte Buchung. Die anschließende Zeitquittung und das öffentliche Ergebnis können bei einem Prozessabbruch fehlen. Der DDO-Leser prüft daher auch die im Buchungsjournal gebundenen Entscheidungen. Er gleicht Zyklus, Vorgängerepisode, Scope-Digest, L10-Siegel und Richtung mit dem DDO-Paket ab. Bei einer aufgeschobenen Umkehr kann der ausführbare Mark später eintreffen. Der Mark-Hash der Zeitquittung gehört zur Ausführung im Buchungsplan. Der Mark-Hash im DDO-Paket gehört zur ursprünglichen Entscheidung.

Nach der Wiederaufnahme darf der Leser ein erhaltenes Paket nach Prüfung des Journals einmalig quittieren. Fehlt es, erscheint die Entscheidungs-ID in `missing_packets` und der Bericht meldet `DDO_INCOMPLETE`. Bei einem widersprüchlichen Beleg bleibt die Abdeckung unbekannt (`missing_packets: null`). Die Buchung dient nur dem Abgleich. Der Leser erzeugt daraus weder DDO-Zeilen noch eine nachträgliche Zeitquittung. Ohne unabhängige Spur ist eine verlorene Beobachtung weiterhin nicht nachweisbar.

### Slot 2 bei Abbruch vor dem Speichern des DDO-Pakets

Unter der vorhandenen Paper-Treibersperre verwendet der Schreiber [benannten POSIX-Speicher](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_ddo_memory_v1.py) für die Zeit zwischen dem Einfrieren des Pakets und dessen dauerhafter Ablage. Benutzer, absoluter Sitzungspfad, Dateisystem- und Verzeichnisidentität sowie Profil-Digest bestimmen die Zuordnung. Zugriffsrechte, Größe und vollständige Kennung werden geprüft. Die 768 Plätze mit je 64 KiB belegen zusammen 48 MiB zuzüglich einer Seite für die Kennung. Jeder Platz erhält eine Folgenummer, Länge und Prüfsumme. Erst die vollständig geschriebene Kopie wird freigegeben. Der Core wartet weder auf einen Dateischreibvorgang noch auf die DDO-Quittung.

Nach einem Prozessabbruch auf demselben laufenden Rechner prüft der Schreiber die Kopien in Reihenfolge erneut gegen das Profil, den Zyklus, die Originaleinträge und vorhandene Buchungen. Nach erfolgreicher Paketablage samt Wiederlesen darf der Platz wiederverwendet werden. Auch wenn der Abbruch genau dazwischen fällt, darf nur eine Quittung je Paket entstehen. Erst das Wiederlesen des DDO-Journals bestätigt seine Einträge. Die Paper-Zeitquittung bleibt davon unabhängig.

`restart_memory` in `slot2-ddo&#47;status.json` nennt den Modus beim aktuellen Start, Fehler und die Zahl übernommener, verworfener und übergroßer Pakete. Ohne POSIX-Speicher bleibt der bisherige Prozesspuffer aktiv. Auch zu große Pakete bleiben nur dort. Unvollständige, beschädigte und fremde Kopien werden verworfen. Ein normaler Abschluss entfernt den benannten Speicher auch bei bleibendem Schreibfehler. Dann bleiben offene Pakete als Lücke ausgewiesen. Nach einem harten Abbruch ohne Wiederaufnahme kann der Speicher bis zum Rechnerneustart bestehen bleiben. Kein Schutz gegen Stromausfall, Rechnerneustart oder Abbruch vor der vollständigen Kopie.

## Shadow-Test auf Slot 4

[Eigenständige Kette und Offline-Prüfung](shadow/slot-4/v1/Slot-4-Referenz.md) für das in der Sitzung vorbereitete Ranking-Instrument.

## Paper · Einzelmodell für Slot 2 und 5

Für eine einzelne vorbereitete Paper-Sitzung kann der jeweilige Starter beim Start die Umgebungsvariable `PT_INDEPENDENT_PAPER_MODEL_SESSION` mit dem exakten Sitzungsnamen erhalten. Die Freigabe gilt nur für diesen Aufruf mit dem unveränderten Paper-Profil. Beide Slots verwenden getrennte Konten und Modellverzeichnisse. Eine gemeinsame Terminsteuerung ist dafür nicht erforderlich. Der Modus gilt weder für die geplanten Sitzungen noch für Testnet oder Live.

Das Modell misst die gerichtete Rendite gegenüber Warten in nicht überlappenden Fünfminutenfenstern. Mark und Buch müssen das Ziel erreicht haben. Nach acht Sekunden Verspätung oder am Funding- oder Fälligkeitstermin verfällt die Messung. Nach mindestens drei abgeschlossenen Fenstern werden die Mittelwerte beider Richtungen und ihre Standardfehler gespeichert. Erst ein späterer Mark mit späterem Buch darf die Prognose verwenden. Bei einer Wiederaufnahme aus flacher Position mit derselben Option beginnt eine neue Messreihe.

Die virtuelle Ausführung setzt weiterhin die normale Richtungsentscheidung, die Prüfung von Kosten, Kapital, Liquidität, Risiko und die Übereinstimmung von Vorschau und Buchung voraus. Es gibt keine garantierte Ausführung. Die Fenster stammen aus derselben Sitzung und sind keine unabhängigen Handelsversuche. Ein positiver Schätzwert belegt weder die Modellgüte noch einen Gewinn. Der Ablauf erzeugt keine Handelsfreigabe.

Die Prüfung unterscheidet zwischen der Mindestmenge und der vorläufigen Höchstmenge. Übersteigt der Orderbuchwert der Höchstmenge das Budget, prüft das Modell kleinere Mengen in gültigen Losgrößen. Die Einzelprüfung umfasst die Liquidität und die Kosten. Ohne zulässige Menge bleibt das virtuelle Konto unverändert. Die eigentliche Größenentscheidung und alle Freigaben gelten weiter.

Bricht eine Modellvorschau vor der Buchung ab, prüft der jeweilige Prozess unter den lokalen Sperren den genauen Versuch, den letzten bestätigten Zustand und die Buchungsbelege. Nur bei eindeutig leerem Konto ohne Einstiegsentscheidung, Plan oder Buchung kann er denselben bestätigten Zustand wiederherstellen und mit der nächsten Beobachtung fortfahren. Der Nachweis liegt im Sitzungsordner unter `independent-recovery`. Ein fremder oder unklarer Zustand bleibt gesperrt. Die Wiederaufnahme bezieht sich auf einen abgefangenen Bewertungsfehler im laufenden Prozess.

Im ersten Funding-Beleg bleibt `observed_unix` der Erfassungszeitpunkt. `review_observed_unix` hält die spätere erneute Prüfung fest. Die gespeicherte Entscheidung behält ihre eigene Uhrzeit.

### Paper · Einstieg und Messzeit

Der [Slot-2-Starter](../../../scripts/ops/slot2_paper_v1.py) prüft den Zeitpunkt der ersten Funding-Erfassung getrennt vom Zeitpunkt der erneuten Prüfung. Der [Slot-5-Starter](../../../scripts/ops/slot5_paper_v1.py) erhält eine eigene Rangliste. Bei der unabhängigen Vorauswahl prüft die [Paper-5-Auswahl](../../../scripts/ops/independent_test_selection_v1.py) die Richtung der jüngsten fünf abgeschlossenen Minuten gegen die vorherigen drei getrennten Fünfminutenfenster. Sie berücksichtigt die Geld-Brief-Spanne und den Paper-Gebührensatz auf beiden Seiten. Die aktuelle Karte prüft die ausführbare Menge und die Kosten erneut. Das Ergebnis der Vorauswahl steht in `paper-cost-check.json`.

Für die jeweilige Paper-Modellsitzung bindet der Einzelstarter `PT_INDEPENDENT_PAPER_CLOCK_SESSION` genau an diese Sitzung. Die Auswahl muss bis zum spätesten Ende gelten. [Die Uhr](../../../src/ops/independent_paper_clock_v1.py) begrenzt die Suche auf 3.600 Sekunden. Erst die bestätigte Erstbuchung eröffnet die 7.200 Sekunden ab dem Zeitstempel des simulierten Fills. Der [Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) prüft Entscheidung, Plan und Buchung beim Wiederlesen. Ein Wechsel setzt die Uhr nicht zurück. Ohne Erstbuchung entsteht keine Messzeit. Ohne die Sitzungsoption gilt weiterhin das bisherige Zeitfenster. Die Abschlussprüfung ersetzt keine Prüfung der Datenabdeckung.

## Testnet · Einzelstart von Slot 3

Slot 3 darf nur mit dem eigenen Startauftrag `START_SLOT3_DEMO_SINGLE_SIGNAL_FROM_FILL` im eigenständigen, gerankten OKX-Testnet die erste Richtung ohne zweite Bestätigung und ohne zeitliche Zurückstellung durch die Karteikarte verwenden. Marktquellen, Menge, Deckung, Buch, Frische, Bestandsabgleich, Ausstieg und spätere Wechsel bleiben verbindlich. Der Test misst die Ausführung unter einer anderen Einstiegsregel. Er belegt keine Güte der normalen Einstiegsregel.

Der [Demo-Host](../../../src/ops/btc_demo_runtime_v1.py) prüft den ursprünglichen Auftrag und den Demobestand. Eine offene oder unklare Demoorder bleibt dem bestehenden Abgleich und Abschluss unterstellt. Auf eine Übermittlung folgt der Abgleich mit der Demo-Börse. Erst der bestätigte Demo-Fill belegt die Ausführung. Am Ende unterscheidet der Host einen bestätigten Abschluss von einer Sitzung ohne Einstieg. Die [Testnet-Diagnose](../runbooks/SLOT3_TESTNET_DIAGNOSTICS_V1.md) liest die ursprünglichen Belege getrennt. Das Zeitfenster dieser Einzelvariante umfasst höchstens 3.600 Sekunden Suche und 7.200 Sekunden ab bestätigtem Einstieg.

## Shadow · Einzelstarts von Slot 1 und 4

Jeder Starter braucht eine eigene gültige Auswahl, Sitzung, Freigabe und Belegablage. Ein Start wartet auf keine andere Sitzung. Die Suche endet spätestens nach 3.600 Sekunden. Erst die erste bestätigte Buchung eröffnet das Messfenster von 7.200 Sekunden. Ein Signal oder ein Buchungsplan genügt nicht. Weitere Buchungen verschieben das Ende nicht. Ohne Einstieg entsteht keine zweistündige Handelsmessung.

* Slot 1 verwendet die eigenständige Shadow-Auswahl und das eigene virtuelle Konto. Für die Messung muss `PT_INDEPENDENT_SHADOW_MODEL_SESSION` beim Vorbereiten und Ausführen exakt der Sitzung entsprechen. Die Ausgabe und der Verbrauch der Freigabe prüfen die Obergrenze von 10.800 Sekunden.
* Slot 4 verwendet seinen eigenen vorbereiteten Shadow-Vertrag, sein eigenes Konto und die exakte Sitzungsbindung wie Slot 1. Für diesen Modus gilt die Laufzeitobergrenze von 10.800 Sekunden ohne Nachfolgestart.

Bei Slot 1 und 4 stammen die Schätzwerte aus getrennten Fünfminutenfenstern wie beim Paper-Modell. Die Simulation verlangt volle Deckung einschließlich Stressbewegung und Kosten. Das ist keine Aussage über eine Marginstufe der Börse. Zwei unterschiedliche Beobachtungen derselben Richtung, eine gültige Karteikarte und die reguläre Freigabe zum virtuellen Einstieg bleiben erforderlich. Die Shadow-Belege enthalten die erste Buchung und den Messstatus. Ein Lauf ohne Ausführung liefert keinen Gewinnnachweis. Die Optionen starten keinen Dienst und erteilen keine Live-Freigabe.

### Historischer Start und Kostenprüfung für die unabhängigen Shadow-Sitzungen

Vor der ersten Cap23-Veröffentlichung ruft die Einzelvorbereitung für Slot 1 oder 4 `publish_membership` aus [der Kostenprüfung](../../../scripts/ops/independent_shadow_selection_v1.py) mit dem geprüften Cap22-Snapshot und dessen öffentlicher Marktaufnahme auf. Sie überspringt belegte Kontrakte und berücksichtigt die Vorschläge für wartende Slots. Die Reihenfolge der zugelassenen Kandidaten bleibt erhalten. Der Betrag der mittleren gerichteten Rendite über drei abgeschlossene Fünfminutenfenster muss nach geschätzten Gebühren und dem größeren Wert aus Geld-Brief-Spanne und beidseitiger Mindestslippage die bestehende Nettoanforderung erfüllen. Der Beleg liegt in `shadow-cost-check.json`. Ohne geeigneten Kandidaten endet diese Vorbereitung. Die spätere Größenprüfung verwendet das aktuelle Orderbuch.

Im [Einzelmodell](../../../scripts/ops/independent_shadow_history_v1.py) bilden fünf abgeschlossene Minutenintervalle plus der aktuelle Markpreis den Preisverlauf für die Richtungsbestätigung. Die letzte Markbewegung bestimmt weiterhin die Seite. Für das Startmodell werden ausschließlich ältere, abgeschlossene Minutenkerzen derselben Karte verwendet. Die gemeinsame Kenntniszeit ist die erste Prüfung dieser Karte. Erst ein neuerer Markpreis und ein neueres Buch erlauben die Verwendung. Nach drei eigenen Messfenstern übernimmt das Sitzungsmodell mit seiner eigenen Zeitgrenze. Ein alter Prognosewert darf eine noch nicht erreichte Zeitgrenze nicht überbrücken.

Zurückgestellte Karten und übersprungene Marktereignisse erhalten pro Marktsequenz einen eigenen Beleg im Sitzungsordner. Die Datei enthält Stufe, Grund, Ereigniszeit und vorhandene Kartenreferenzen. Sie zählt weder als Entscheidung noch als Buchung.

Bei Slot 1 muss die Richtung der jüngsten fünf abgeschlossenen Minuten zur vorherigen Schätzung passen. Vor der ersten Buchung wird ein neuer Abruf unmittelbar am Minutenwechsel kurz zurückgestellt. Der Prozess prüft währenddessen Stoppsignal, Sperre, Frist und Herzschlag. Auf die nächste Aufnahme werden alle Frische- und Finalitätsprüfungen angewendet. Die Vorprüfung liefert keine Richtungsbestätigung für die Buchung.
