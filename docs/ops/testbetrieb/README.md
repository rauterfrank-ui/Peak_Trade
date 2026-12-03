# Testbetriebsmodus

Die Testphase umfasst Testnet, Paper-Test und Shadow-Test. Eine Abnahme ist an den einzelnen Slot, seinen Betriebsmodus und den geprüften Quellstand gebunden.

## Shadow-Test auf Slot 1

Der eigenständige Einzeltest ist auf dem Merge-Commit `d0a7f95a125b1473e3746d6625d6288c30df69dc` abgenommen. Der zugehörige Release-Tag fixiert den vollständigen Quellbaum. Die beiden Dateien in diesem Verzeichnisbaum entsprechen den Anhängen des [unveränderlichen GitHub-Releases](https://github.com/rauterfrank-ui/Peak_Trade/releases/tag/testbetrieb/shadow/slot-1/v1).

- [Kausale und semantische Kette mit Offline-Prüfbefehl](shadow/slot-1/v1/Slot-1-Referenz.md)
- [Abnahme der sechs Netto-Umkehrungen mit Quell- und Belegprüfsummen](shadow/slot-1/v1/Slot-1-Abnahme.json)

Die relativen Belegnamen im Abnahme-JSON bezeichnen Dateien im ursprünglichen Offline-Archiv. Das Release enthält die zusammengefasste Abnahme und ihre Prüfsummen.

## Paper-Test auf Slot 2

Slot 2 startet als eigenständige Paper-Sitzung mit seiner veröffentlichten N5-Zuweisung, der zugehörigen Cap24-Bindung und dem virtuellen Startkonto. Beim Einstieg begrenzt die Kostenreserve die native Kontraktmenge. Vor der simulierten Buchung prüft Paper das Budget erneut. [Vorbereitung, Einzelstart und Sizing](../runbooks/UP_PAPER_MEASUREMENT_V1.md#einzelstart-von-paper-auf-ranking-slot-2)

## Shadow-Test auf Slot 4

[Eigenständige Kette und Offline-Prüfung](shadow/slot-4/v1/Slot-4-Referenz.md) für das in der Sitzung vorbereitete Ranking-Instrument.
