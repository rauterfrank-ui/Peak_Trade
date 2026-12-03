# Testbetriebsmodus · Shadow · Slot 1

Abgenommener Git-Baum von PR #7534 am 3. Dezember 2026, Commit `d0a7f95a125b1473e3746d6625d6288c30df69dc`. Die Referenz umfasst alle Abhängigkeiten dieses Baums. Ihr fachlicher Geltungsbereich ist der vorbereitete, eigenständige Shadow-Einzeltest auf LANE_1. Ein Start erfordert weiterhin die vorgesehenen Sitzungsfreigaben.

## Vom Ranking zur wieder auslesbaren Position

1. **Instrumentwahl.** Die veröffentlichte N5-Zuordnung verbindet Ranking, Generation, Slot, kanonisches Instrument und native OKX-ID. Die Vorbereitung übernimmt diese Identität in die eigenständige Sitzung. Spätere Rankingänderungen tauschen das vorbereitete Instrument innerhalb ihres zweistündigen Fensters nicht aus. Eine andere Generation braucht ihre eigene Freigabe. Quellpfad `scripts/ops/shadow_slot1_single_run_v1/selection.py`.
2. **Vorprüfung.** Instrumenttyp, handelbare Mindestmenge, Losraster, Kontraktwert, Kurs- und Abrechnungswährung bestimmen, ob eine ausführbare Größe ins Slotbudget passt. Ein nicht finanzierbares Mindestlos sperrt die Aufnahme. Die 25 USDC sind die Obergrenze für den Slot. Die Positionsgröße kommt aus dem Risk Sizing. Quellpfad `scripts/ops/shadow_slot1_single_run_v1/preflight.py`.
3. **Marktaufnahme.** Der Markpreis gehört zum gebundenen Instrument. Börsenzeit, Empfangszeit und Alter bleiben unterscheidbar. Der Status liest die letzte vollständig geschriebene Beobachtung. Eine überschrittene Fünf-Sekunden-Aufnahme wird verworfen. Die Sitzung bewertet mit frischen Daten und ihrer zuletzt gebuchten Position weiter. Quellpfade `src/ops/shadow_slot1_capture_deadline_v1.py` und `scripts/ops/shadow_slot1_single_run_v1/controller.py`.
4. **Karte und Einstieg.** Aus Flat binden Karte, Richtungsbestätigung, Instrument und Budget an dieselbe Auswahl. Der erste Richtungstreffer allein bucht keinen Fill. Erst eine bestätigte, finanzierbare und ausführbare Menge verändert das simulierte Portfolio. Quellpfade `src/ops/instrument_card_stream_v1.py` und `src/ops/ranked_shadow_first_purchase_v1.py`.
5. **Besetzte Position.** Die gebuchte Richtung, der fortgeschriebene N1-Referenzpreis, der frische Mark und der dynamische Scope-Abstand bestimmen den ersten Gegenbruch. Wenn Schutz-, Risiko-, Budget- und Liquiditätsprüfung es erlauben, wird die Differenz zwischen signierter Ist- und Zielposition einmal gebucht. Beispiel aus dem Replay: +126 auf −124 erfordert den Verkauf von 250 Kontrakten. Zu geringe Tiefe erlaubt keine solche Buchung. Quellpfad `src/ops/shadow_slot1_net_reversal_v1.py`.
6. **Ausstieg und Wiedereinstieg.** Ein bestätigter Schutz- oder Zeitausstieg kann die Position schließen. Ein neuer Einstieg aus Flat braucht erneut die Karte. Er bleibt an das Restbudget und das Sitzungsende gebunden. Die Instrumentwahl im vorbereiteten Zeitfenster ersetzt keine frischen Markt- und Bewertungsdaten.
7. **Buchung und Readback.** Die native Kontraktanzahl und ihre Basismenge, Markpreis und modellierter Fillpreis sowie Kurs-, Abrechnungs- und Budgetwährung haben unterschiedliche Bedeutungen. Die Fill-ID, der belegte Eröffnungsfill und der Vorgänger verbinden die Buchung mit dem Portfolio. Der Rekonstruktionsprüfer liest Zyklus- und Fill-Ledger erneut und gleicht Endzustand und Gebühren ab. Verfälschte Bindungen, Mengen, Scope-Abstände oder Währungen müssen die Prüfung scheitern lassen. Quellpfad `src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/full_economic_reconstruction_verifier_v2.py`.

## Offline-Abnahme reproduzieren

Im Checkout des Referenz-Tags mit dem projektspezifischen Python-Launcher:

```sh
./scripts/pt -m pytest -q tests/ops/test_ranked_shadow_first_purchase_v1.py -k 'slot1_discards_late_mark or slot1_independent_card_close'
```

Der RIVER-USDT-SWAP-Vergleich umfasst 85 akzeptierte Marktereignisse. Erwartet werden eine Eröffnung und sechs Umkehrfills in den Zyklen 11, 20, 36, 52, 67 und 77, jeweils ohne zusätzliches Marktereignis. Der Zweistundentest läuft mit virtueller Uhr. Die Belege gelten für simulierte Buchungen und treffen keine Aussage über Börsenlatenz, Live-Verfügbarkeit oder das Verhalten nach einem physischen Stromausfall.
