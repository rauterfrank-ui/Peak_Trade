# Eigenständiger Paper-Betrieb auf Slot 5

Slot 5 übernimmt das Instrument, das N5 in der abgeschlossenen Veröffentlichung für `LANE_5` ausweist. Eine unabhängige Paper-Sitzung besitzt ihr eigenes virtuelles Konto, ihren Cursor, ihre Episoden, ihre Belege und ihre ursprüngliche Fensterfrist. Sie kann bei bereits publizierter N5-Auswahl allein vorbereitet und gestartet werden. Ein fester Börsenticker gehört nicht zur Konfiguration. Die [Slot-2-Referenz](UP_PAPER_MEASUREMENT_V1.md#slot-2-paper-am-github-referenzstand-vom-4-dezember-2026) beschreibt die gemeinsamen fachlichen Regeln.

## Architektur und kausale Kette

1. **Universum und Auswahl.** Cap21 bestimmt die zulässigen Kontrakte. Cap22 liefert die ökonomische Rangfolge. N5 veröffentlicht die Belegung und die zugehörigen Cap23-Auswahlen. Der [Slot-5-Einstieg](../../../scripts/ops/slot5_paper_v1.py) liest die Auswahl über den [Ranking-Leser](../../../src/ops/ranked_slot_run_source_v1.py). Dieser prüft die Veröffentlichung, die Auswahl für die Lane und ihre Bindung an Universum, Ranking und Revision. Ein auf Rang 1 gestiegenes Instrument kann weiterhin Slot 5 zugewiesen sein.
2. **Konto und Cap24.** Die [Einstiegsvorbereitung](../../../scripts/ops/prepare_ranked_paper_entry_v1.py) übernimmt die gültige Auswahl und bindet Instrument, Sitzung und Eröffnungsbeleg über Cap24. Der Slot-5-Einstieg kennzeichnet die unabhängige Sitzung mit ihrer Sitzungs-ID. Der [Paper-Treiber](../../../scripts/ops/run_zkp_lane1_paper_v1.py) prüft beim Start dieselbe Lane, Sitzung, Revision und Auswahlfrist. Fremde Konten, fehlende Einstiegsbelege oder widersprüchliche Cap24-Bindungen stoppen die Aufnahme.
3. **Markt und Entscheidung.** Der [Marktadapter](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py) erfasst öffentliche Daten des gebundenen Instruments. Die Instrumentkarte verknüpft Originalbelege, Budget und Entscheidungs-ID. Der gemeinsame Master-V2-Kern verarbeitet Mark, finalisierte Minute und Scope. Der [Paper-Einstieg](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py) prüft den Plan, die gedeckte native Menge und die ausführbare Liquidität. Erst sein gebuchter virtueller Fill eröffnet die Position.
4. **Double Play und Konto.** Bei offener Position verarbeitet die [Fortsetzung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) den nächsten Mark auf dem Cursor von Slot 5. Ein gebuchter L10-Wechsel dreht die Nettoposition im selben Instrument. Der Beleg im Sitzungsordner `reversals` bindet Fill, Episode und Konto. Der neue Zustand speist die weitere Entscheidung. Ein reines Positionsalter von 3.600 Sekunden löst in dieser Sitzung keinen Ausstieg aus.
5. **Funding und Wiederanlauf.** Der [Slot-5-Funding-Leser](../../../src/ops/bounded_peaktrade_system_composition_v1/slot5_paper_funding_v1.py) vergleicht bei abweichenden GET-Zeitständen die Originalbelege derselben Sitzung. Am Abrechnungstermin prüft die Fortsetzung den realisierten Satz und den bestätigten vorangegangenen Minuten-Schluss-Mark. Die Buchung gilt der bis zur Fälligkeit gehaltenen Position. Bei zeitgleicher Umkehr wird zuerst das Funding verbucht. Beim Wiederanlauf stellen Profil, Funding-Journal, Fill-Belege und Cursor das Konto und die ursprüngliche Frist wieder her.

## Semantische Kette am jeweiligen Consumer

- **Instrumentidentität.** Cap22-Rang und Lane-Nummer bezeichnen unterschiedliche Größen. Die Brücke vom N5-Schreiber bis zur Paper-Buchung besteht aus Lane, kanonischer Instrument-ID, nativem OKX-Instrument, Auswahl-ID und Digest. Die Sitzungs-ID unterscheidet zwei Konten auch bei gleicher Lane und gleichem Instrument.
- **Zeit und Preise.** Die Auswahlfrist gilt zur Aufnahme. Der Mark mit Börsenzeit steuert die Scope-Auswertung. Finalisierte Kerzen liefern den Minutenkontext. Die Empfangszeit begrenzt die Verwendbarkeit des Belegs. Der Indexpreis und der ausführbare Buchpreis haben eigene Quellen. Den simulierten Fillpreis verwendet das Konto.
- **Menge und Währung.** Sizing und Buchung verwenden die native Kontraktmenge und den Kontraktmultiplikator. Beim linearen USDT-Kontrakt ergibt Menge × Kontraktgröße × Fillpreis den USDT-Gegenwert. Die zugewiesene Anfangsausstattung in USDC wird mit dem dokumentierten Eröffnungskurs in die Kontowährung übersetzt. Der aktuelle FX-Kurs liefert den verfügbaren USDC-Wert für die nächste Budgetprüfung.
- **Funding.** Für einen linearen USDT-Swap ist die Buchung in USDT gleich Kontraktmenge × Kontraktgröße × Schluss-Mark × realisiertem Satz, mit negativem Vorzeichen für Long und positivem für Short. Der indikative Satz gehört zur Kostenprüfung. Die Ereignis-ID verbindet Instrument und Fälligkeitszeit. Dieselbe Abrechnung zählt nach Wiederanlauf einmal.
- **Fensterende.** Der Schlussbeleg enthält die letzte virtuelle Buchung und den Positionsstatus. Eine offene Position bleibt im Archiv erkennbar. Ein neuer unabhängiger Test erhält eine eigene, zur Startrevision passende N5-Auswahl und ein neues Konto.

## Normaler Einstieg

Vorbereitung, Start und Wiederanlauf sind getrennte explizite Aufrufe. Die drei Quellordner müssen zur selben abgeschlossenen N5-Veröffentlichung gehören. Der Sitzungsordner liegt unter einem vorhandenen isolierten Elternordner. Die dort tatsächlich gespeicherte Sitzung bestimmt das Ziel für den Wiederanlauf.

```sh
./scripts/pt -m scripts.ops.slot5_paper_v1 prepare --run-root "$SITZUNG" \
  --topology-root "$N5_TOPOLOGIE" --ranking-root "$CAP22" --universe-root "$CAP21"
./scripts/pt -m scripts.ops.slot5_paper_v1 start --run-root "$SITZUNG" --duration-seconds 600
./scripts/pt -m scripts.ops.slot5_paper_v1 resume --run-root "$SITZUNG"
```

Der [Offline-Integrationstest](../../../tests/ops/test_slot5_paper_v1.py) gibt N5 fünf verschiedene Instrumente. Slot 5 erhält AKE auf Rang 1. Der Test verfolgt diese Identität bis zum virtuellen Fill, vergleicht Kursquellen und Währungseinheiten und prüft Funding, Wiederanlauf und die anschließende Netto-Umkehr für beide Handelsrichtungen. Ein zeitgleicher Slot-5-Lauf über eine reale OKX-Abrechnung und ein automatischer Vollausstieg bei Instrumentwechsel bleiben offen.
