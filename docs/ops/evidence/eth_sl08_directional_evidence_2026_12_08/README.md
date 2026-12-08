# ETH MA 20/50 · Herkunft der Bull-Bestätigung und des Short-Upscope

Die isolierte Wiederholung des Minutenfensters vom 3. Dezember 2026 am Forschungsstand `6449ea9e2` reproduzierte die Messinhalte der Fensterquittung. Die beiden Anlagen enthalten dieselben sieben Entscheidungs-IDs, dieselbe Experiment-ID und denselben Quittungsdigest. Die Probe nutzte archivierte Rohantworten und eine simulierte Beobachteruhr. Sie weist keine damalige Ausführung der heutigen Forschungsverkabelung nach.

## Scope und Zustandswechsel

Bei allen sieben Entscheidungen lag der Markpreis unter der unteren Fortsetzungsschwelle des Short-Scope. Der Automat blieb bei `upscope_confirmed` im vorbereiteten Short-Zustand. Die isolierte Übergangsprüfung ergab diesen Befund sowohl für die Implementierung vom 25. April (`f78e1c9de`) als auch für den Forschungsstand. Die spätere Änderung der Ereignispolarität für einen bereits aktiven Short betrifft einen anderen Ausgangszustand. [Schwellen, Ereignisreferenzen und Vergleich der Zustandsautomaten](short_scope.json)

## Bull und Signalstärke

Der Markpreis stieg gegenüber der jeweils vorigen akzeptierten Beobachtung um 0,0012 bis 0,1428 Prozent. Die elementare Richtungswahl ergab Bull. Für den explizit auf Long aufgelösten Strategiezyklus lieferte der Replay-Adapter einen projizierten Endpunkt von Markpreis mal 1,02. Die Richtungsbewertung C3 verwendete diese Projektion als Signalstärke. Die Schwelle betrug 1 Prozent bei zwei unterschiedlichen akzeptierten Beobachtungen. Vier Bestätigungen entstanden neu, drei blieben bestehen. Die vollständigen Minutenantworten trafen jeweils nach dem Stichtag ein. [Eingaben, Bestätigungszähler und Assessment-Digests](bull_confirmation.json)

## Historische Absicht und Reichweite

Der Git-Commit `0473c8bad1b0b82840ec038fc0f84ec92a396cff` vom 17. Juli 2026 (PR #5315) ersetzte im Forschungsreplay den absoluten Aufschlag von fünf Preiseinheiten durch einen zur feststehenden Strategierichtung passenden relativen Impuls. Der Diff nennt für die Größe von zwei Prozent ausdrücklich eine bestehende Testkonvention. Die Reparatur sollte die Preisabhängigkeit des absoluten Aufschlags und die symmetrische Bull-/Bear-Kandidatur aus einem einzigen Einstiegssignal beseitigen. Der Commit `b11aa6aad` vom 18. September band die Bestätigung an die durch die elementare Richtung ausgewählte Seite. Die Git-Objekte wurden lesend im Oktober-Backup auf M2DATA geprüft.

Der ursprüngliche Mastertext verlangt eine Beurteilung der Bull-/Bear-Klassifikation und ihres Timings. Der SL08-Vertrag fordert zeitgerecht verfügbare Labels und explizite Qualitätsbeobachtungen. In diesen Quellen ist der feste Impuls weder als unabhängige Marktbeobachtung noch als Sollwert für die Güteprüfung festgelegt. Die gespeicherten Werte belegen den Entscheidungsweg. Ein fachliches Qualitätsurteil bleibt offen. [Mastertext](../self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) · [SL08-Vertrag](../self_learning_original_layers_restoration_v1_2026_11_04/originals/SL08-CANONICAL_REGIME_AWARE_EVALUATION_V1.original.txt)

## Messhorizont der sieben Einzelentscheidungen

Der registrierte ETH-Plan und die SL08-Eingangsquittung am Forschungsstand `18da9f511` enthalten keine Bindung zwischen einer unabhängigen Regimebeobachtung, einem Messhorizont und einem Timingurteil. Der historische Mastertext ordnet die Auswertung der Klassifikationsqualität dem Medium Loop zu. Seine Zeitskala von Tagen bis Wochen legt keine Haltedauer für den Einzelfall fest. Der SL08-Auswerter übernimmt die realisierte Klasse und das Urteil als explizite Eingaben.

Die erneute Prüfung aller 150 finalen Mark-Schlusskurse gegen ihre Originalbelege ergab nach jeder bestätigten Entscheidung noch 20 bis 38 zusammenhängende Minutenwerte bis 23:05 UTC im selben Fenster. Die isolierte Zulassungsprobe verwendete zwei Bars als kleinstmögliche Anfrage an den bestehenden unabhängigen Markthorizont-Baustein. Für alle sieben Startzeiten wies dieser das Minutenintervall als unzulässig und den Stundenstart als außerhalb des Stundenrasters zurück. Dieser Owner berechnet einen logarithmischen Markpreisreturn. Eine Zuordnung zur realisierten Bull-/Bear-Klasse oder eine Regel zum Zeitpunkt des Regimewechsels müsste gesondert belegt werden. [Ergebnisse je Entscheidung](market_horizon_admission.json)

## Wer die realisierte Klasse liefert

Im ursprünglichen SL08-Commit `4fa4086ba6a96b0cec18d8171da70b1d1d8099d9` vom 18. August 2026 (PR #5935, geprüft im Git-Backup auf M2DATA) führt der Aufrufer die Felder `predicted_class`, `realized_class` und `quality` zu. SL08 prüft Klassen, Urteil, Stichprobenumfang und Zeitbezug. Die ursprüngliche Qualitätszeile trägt keine Entscheidungs-ID. Der Auswertungsdatensatz bindet die Experimentidentität und Belegverweise. Der Test in diesem Commit gibt für acht Fälle bull/bull/CORRECT und für vier Fälle bear/bull/TOO_LATE vor. Die Werte sind Beispieldaten für den Vertrag. Der Commit enthält keinen Erzeuger dieser Referenzklasse aus Folgepreisen.

Im geprüften heutigen Offline-Marktpfad liefert `_materialize_forward_behavior_v1` je nach Messauftrag einen Return oder ein Zieltreffergebnis mit Preis- und Barbezug. Im separaten Kalibrierungspfad erwartet die Richtungsbewertung `realized_direction` (UP, DOWN oder FLAT) vom Aufrufer. Weder der Messwert noch das Kalibrierungsergebnis enthält damit von sich aus die SL08-Aussage, wann ein Bull-/Bear-Regime begann. Der ETH-Eingang enthält für dieselben sieben Entscheidungs-IDs sieben Bull-Prognosen; `bull_bear_decision_quality` steht weiterhin unter den fehlenden Eingaben. Für eine Zuordnung fehlen eine eigenständig hergeleitete Referenzklasse sowie ein Beleg, der Regelversion, Messfenster, spätere Verfügbarkeit und Originalentscheidung zusammenhält.

### Flat ETH entry from venue Mark updates

For a research question about the first ETH entry, run the Mark-clock replay:

```sh
./scripts/pt -m src.experiments.eth_swap_shadow_research_v1 mark-entry \
  --run "$capture_directory" --root "$research_result_directory" --experiment-id "$experiment_id"
```

The capture directory supplies an immutable `entry-mark-events.json` envelope
written with `publish_v1`. Its body binds the experiment ID, repository SHA,
selected instrument (`BoundInstrumentV1.to_dict()`) and an ordered `events` list.
Each event includes its cycle ID, observed Unix time, UTC Mark acquisition time,
original OKX current Mark payload, index tickers payload, finalized candle and
Mark-candle history payloads, bid, ask, volume, open interest and funding rate.
Use the keys in `eth_research_mark_entry_v1.py`. Preserve the real receipt
order and venue timestamps. A minute OHLC archive alone cannot supply this input.

The runner uses an isolated flat cursor and bounded offline reconciliation.
It saves the owner's decision ID and outcome with the source-event digest,
Mark timestamp and acquisition time. The replay ends at the first entry intent
or blocked cycle. Historical minute-based regime evidence remains a separate
research measurement. Market-data arrival cadence and execution latency require
timestamped observations from the actual source and consumer.

### Bounded public ETH Mark research service

Run from the research checkout with the locked websocket-client dependency from the web extra and curl on PATH:

```sh
./scripts/pt -m src.experiments.eth_okx_mark_service_v1 \
  --root ~/Peak_Trade_Run_Evidence/eth-okx-mark-research-service \
  --experiment-id <research-window-id> --count 32
```

One experiment binds the current Git revision, source and sample size before capture.
Each connection starts with six fresh public REST reads. EOF before completion,
a 2-second post-subscription silence, or a gap above 2000 ms between adjacent
exchange or arrival timestamps invalidates the attempt. Up to three retries obtain
new context. The silence threshold is an acquisition policy, independent of entry
confirmation or SL08 timing tolerance. Smaller undetectable losses remain possible
on this channel. Successful capture is sealed as one ordered sample. The offline
entry runner consumes the verified sample in arrival order and retains its own
first-entry stopping rule. Running the same plan again verifies and replays its
selected capture. A different experiment needs a new ID. Local SHA-256 commitments
assume the archive owner protects the reference digests.
