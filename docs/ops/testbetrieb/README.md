# Testbetriebsmodus

Die Testphase umfasst Testnet, Paper-Test und Shadow-Test. Eine Abnahme ist an den einzelnen Slot, seinen Betriebsmodus und den geprüften Quellstand gebunden.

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

## Shadow-Test auf Slot 4

[Eigenständige Kette und Offline-Prüfung](shadow/slot-4/v1/Slot-4-Referenz.md) für das in der Sitzung vorbereitete Ranking-Instrument.
