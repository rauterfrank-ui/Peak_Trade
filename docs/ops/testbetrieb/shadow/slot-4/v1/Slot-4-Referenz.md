# Testbetriebsmodus · Shadow · Slot 4

Diese Referenz beschreibt den vorbereiteten Einzeltest auf LANE_4. Die drei Betriebsänderungen enden bei `8b6c2e3ef`. Shadow liefert öffentliche Marktinformationen. Die Ranking-Veröffentlichung und der N1-Algorithmus sind gemeinsame Eingaben beziehungsweise wiederverwendeter Code. Der Fortschritt einer anderen Sitzung ist keine Eingabe für die Handelsentscheidung von Slot 4.

## Von der Zuweisung bis zum Wiederlesen

1. **Zuweisung und Karte.** Die Vorbereitung bindet den Slot an seine Sitzung und die veröffentlichte N5-Zuordnung einschließlich Generation und Instrument. Der Start prüft diese Bindung und die Kartenfreigabe. Mit einer neuen Generation muss eine eigene Karte vorliegen.
2. **Beobachtung.** Die fünf Sekunden gelten für die Aufnahme. Eine Fristüberschreitung verwirft diese Aufnahme. Slot 4 bewertet mit frischen Daten in derselben Sitzung weiter. Die Anzeige liest den letzten akzeptierten Mark des gebundenen Instruments mit seinem Zeitbezug. Er bezeichnet den Bewertungsstand. Der simulierte Ausführungspreis und die Aktualität des Marks werden separat bestimmt.
3. **Einstieg.** Aus Flat binden zwei getrennte Richtungsbestätigungen den Einstieg an die Karte. Sizing, Losraster, Liquidität, Währungsbewertung und verfügbares Slotbudget begrenzen die native Zielmenge. 25 USDC sind die Budgetobergrenze. Der vorbereitete CSOP-Pfad prüft zusätzlich seine bestehende 10-USDC-Grenze und den ausführbaren Buchpreis.
4. **Positionsführung.** Die eigene gebuchte Position und der fortgeschriebene N1-Scope bestimmen den Wechsel. Beim ersten ausführbaren Gegenbruch wird die Differenz zwischen signierter Ist- und Zielmenge einmal gebucht. Der Wechsel von +126 auf −124 erfordert den Verkauf von 250 nativen Kontrakten. Aus einer bloßen Richtungsabsicht entsteht kein Fill.
5. **Ausstieg und Folgebuchung.** Ein gebuchter vollständiger Ausstieg führt auf null. Für den Wiedereinstieg prüft Slot 4 die Karte und frische Richtungsbestätigungen erneut. Eröffnungsfill, Vorgänger und Folgebuchung verbinden die Ereignisse. Der Rekonstruktionsprüfer gleicht Zyklusprotokoll, Fillprotokoll, Endportfolio und Gebühren ab.

## Eigenständigkeit offline prüfen

Im Vergleich erhält Slot 4 zweimal dieselbe Veröffentlichung und dieselben Marktereignisse. Im ersten Durchlauf fehlt die Zustandsadresse von Slot 1, im zweiten bucht Slot 1 parallel in einer eigenen Sitzung. Der Test vergleicht 34 Entscheidungen einschließlich der Zyklen ohne Fill, Karten- und Wechselbelege, alle Fillbuchungen und das Endportfolio. Die Sequenz umfasst Eröffnung, direkte Umkehr, vollständigen Ausstieg und erneuten Karteneinstieg.

Der separate RIVER-Replay vergleicht 85 akzeptierte Marks mit der eingefrorenen Slot-1-Abnahme. In den Zyklen 11, 20, 36, 52, 67 und 77 prüft er Markpreis, native Position vor und nach dem Wechsel sowie die einmalige Nettobuchung. Die Slot-1-Abnahme dient nur diesem Offline-Vergleich.

```sh
./scripts/pt -m pytest -q tests/ops/test_ranked_shadow_first_purchase_v1.py -k 'prepared_slot4 or (rotated_global_slot and 4)'
```

Der Nachweis gilt für die simulierten Ereignisse. Ein 120-Minuten-Betriebslauf und ein Neustart nach physischem Hostausfall sind eigene Nachweise.
