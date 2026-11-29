---
docs_token: DOCS_TOKEN_CURRENT_BWP1_COST_PROVISION_AND_PAPER_SHADOW_V1
authority: DEVELOPMENT_DELTA_ONLY
runtime_authorization_effect: NONE
---

# Kostenplanung und kapitalfreie Prüfung innerhalb von Paket 1

Ausgangsrevision ist `6b132fa1bd4788a937243c179cf294658c5389f7` (PR 7207).
Dieser Anschluss ist Teil des [ersten Arbeitspakets](CURRENT_SYSTEM_FIVE_BOUNDED_WORK_PACKAGES_V1.md)
und kein neuer Handels-, Kapital- oder Aktivierungsowner.

## Präzisierungen von Frank am 9. November 2026

Das System soll fortgesetzt 24/7 handeln. Ein Fundingzeitpunkt ist kein
Handelsschluss und keine maximale Positionsdauer. Die jeweiligen Instrumente
und Positionen behalten ihre ursprünglichen Zuständigkeiten.

Die Testphase erhält weiterhin 25 USDC Notionalobergrenze und 25 USDC
Verlustzulage je Slot unter zusätzlicher tatsächlicher Kapitalzulassung.
Schließkosten sollen vorab eingeplant werden. Frank verlangt, nicht erst beim
vollständigen Verbrauch zu reagieren, und hat für den wirklichen Verbrauch
der Verlustzulage ausdrücklich den kontrollierten Close der betroffenen
offenen Position festgelegt. Eine zusätzliche pauschale prozentuale
Verlustschwelle ist damit nicht festgelegt. Dieser Positionsanschluss bleibt
bis zu seinem tatsächlichen Quellen-/Consumerbeleg offen.

**OKX-Demohandel ist für die Abnahme ausgeschlossen.** Laut Frank deckt dessen
Instrumentangebot die benötigten Prüfungen nicht ab. Paper und Shadow müssen
auf dem tatsächlich benötigten Originaluniversum und seinen zugelassenen
Marktdaten aufbauen. Verfügbarkeit und Zweckzulassung werden pro Instrument
nachgewiesen. Ein vereinfachtes Ersatzuniversum ist kein Vollständigkeitsbeleg.
Bestehende Demo-/Testnetmodule werden daraus weder aktiviert noch gelöscht.

## Schließkostenvorsorge am Originalbudgetowner

Die ausdrückliche [neue Testpolicy](BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V4.json)
ergänzt die vorherige Öffnungskostenpolicy, ohne diese oder die operative
Entrypolicy zu ersetzen. Der bestehende
[Kostenowner](../../../src/ops/portfolio_capital_reservation_budget_v1/entry_execution_cost_v1.py)
liest dieselben aktuellen gebundenen Quellen: Accountidentität, Instrument-
und Feegruppe, Kontotakergebühr sowie beide Orderbuchseiten. Keine zusätzliche
Abfrage, Credentialquelle oder Versandberechtigung wird hergestellt.

Die ursprüngliche native Kontraktmenge wird unverändert übernommen. Eine
LONG-Position benötigt für den Close die Bidseite, eine SHORT-Position die
Askseite; die ursprüngliche Tiefen- und Einheitenrechnung wird wiederverwendet.
Fehlt dort ausführbare Tiefe, wird der neue Entry ohne Teilreservation abgewiesen.
Eine interne umgekehrte Preisabfrage ist keine Gegenentryentscheidung.

Die Gebühr wird für die Vorsorge auf dem Maximum von aktuellem Referenzpreis,
aktuellem Close-VWAP und ursprünglichem modelliertem Stoppreis gerechnet.
Die negative aktuelle Closepreisabweichung wird zusätzlich berücksichtigt.
Diese ausdrückliche Planungsbasis garantiert weder einen späteren Stopfill noch
einen unveränderten Gebührenplan oder ein zukünftiges Orderbuch. Funding ist
in dieser Schließkostenvorsorge noch nicht enthalten.

Der ursprüngliche
[Reservierungsowner](../../../src/ops/portfolio_capital_reservation_budget_v1/contract_v1.py)
reserviert Notional, Öffnungsgebühr und Schließkostenvorsorge gemeinsam. Die
verbleibende testbezogene Verlustzulage muss modellierten Stopverlust und die
gesamte Öffnungs-/Schließkostenvorsorge tragen. Ein Gebührenrabatt liefert kein
zusätzliches Kapital. Die Vorsorge erhält dieselbe Instrument-, Account-,
Slot-, Mengen-, Entscheidungs- und Originalquellbindung wie die Reservation.

Persistenz, historische Wiederholung und spätere aktuelle Prüfung behalten
ihre verschiedenen Rollen. Ein alter Readback erneuert keine Entryzulassung.
Nur der ursprüngliche bestätigte Close-/Flat-/Kapitalpfad gibt die Reserven
des Zielslots frei; andere Slots behalten ihre eigenen Geldverpflichtungen.

## Messung ohne echtes Handelskapital

Paper prüft am ursprünglichen Accounting und tatsächlichen Entscheidungsconsumer
die virtuellen Slotbudgets, Gebühren, Fundingereignisse, Verlustfolgen und
negativen Ausfallfälle. Synthetische Fixtures belegen die Rechnung und Verbindung,
aber noch keine Kostenverteilung am realen Markt.

Shadow benötigt die zugelassenen Originalmarkt-/Orderbuch-/Fundingquellen und
ein ausgewiesenes Ausführungsmodell ohne Orderversand. Es hält erwartete Kosten,
Zeitbezug, tatsächliche Datenabdeckung und Modellabweichungen getrennt fest.
Eine heutige Quote ist keine tatsächlich ausgeführte Order. Ein späterer
Kontogebührensatz kann ausdrücklich lesend gebunden werden; dieser Auftrag
startet keine private Kontosession und liest keine Credentials.

Die [Quellen-/Consumerprüfung](CURRENT_PAPER_SHADOW_DATA_ROUTING_SEMANTICS_V1.md)
bezieht die datierten Obsidian-Notizen ein. Paper und Shadow dürfen verschiedene
Quellen und Speicher benutzen. Zweckzulassung, Preisart, Einheit, Instrument,
Ereignis-/Kenntniszeit und tatsächlicher Consumer werden je Pfad gebunden;
ein gemeinsamer Feed wird nicht vorausgesetzt. Öffentliche Fundingraten sind
keine privaten Bills und keine bereits gebuchte Zahlung.

## ZKP-Prüfstand vom 18. November 2026

Der Stand bezieht sich auf `a92500f15` und
`ZKP-USD_UM_XPERP-310905` auf `LANE_1`.

- **Lokale Startzuteilung.** Ein signierter Kontoabgleich bestätigte einen
  flachen Ausgangszustand. Der neue Originalstore speichert die bestätigten
  25 USDC als Startzuteilung. Ein zweiter Prozess bestätigte Revision 1 und
  die Cap24-Bindung. Der entscheidungsgebundene 29P-Kapitalnachweis steht aus.
  Der Store enthält null Reservierungen und null Ausführungslinks.
- **Ersteinstieg im Teststore.** Ein separater Lauf mit frischen Markt- und
  Konto-GETs erreichte `PRE_EXTERNAL_EFFECT`. Der unabhängige Readback bestätigte
  Entscheidung, Cursor und Orderhülle im Zustand `PLAN_BOUND`. Der Lauf erzeugte
  null Orders und null Permits.
- **Sperrzustand.** N1 ist aus. Der vorbereitete Filegate-Zustand steht auf
  `KILLED`. Die verwaltete Provisionierung wartet auf die bestätigten
  öffentlichen Schlüssel für `ISSUER`, `ACCOUNT`, `CAUSE` und `HOST`.
  Beide V1-Siegel bestanden.
- **Offene Abnahme.** Für diese ZKP-V2-Kette ist ein dreitägiger
  Shadow- oder Paper-Lauf offen. Dieser Prüfstand enthält auch keinen
  Testnet-Nachweis. Er dokumentiert die Befunde zum 18. November und erteilt
  keine Betriebsfreigabe.

Paper kann die Slotbelegung mit simulierten Fills im eigenen Teststore
prüfen. Die Prüfung umfasst die gespeicherte Bindung, Reservierung und den
Readback nach Wiederanlauf. Shadow belegt Entscheidungen anhand zugelassener
Marktdaten. Für einen Beleg der persistenten Slotbelegung braucht auch der
Shadow-Pfad simulierte Fills und den Anschluss an diese State-Consumer.
Testnet kann die Slotbelegung und den Wiederanlauf anhand bestätigter
Testnet-Fills im eigenen Teststore prüfen, sofern der gewählte Kontrakt und
der Ausführungspfad in der Testumgebung verfügbar sind.
Der vorbereitete Originalstore bleibt während solcher Tests gesperrt.

## Geparkte Live-Vorbereitung vom 28. November 2026

Auf dem Merge `fb7243bb2` wurde der Live-Softwarestand in einem eigenen, sauberen Checkout mit eigener Python-Umgebung vorbereitet. Das Siegel für die Betriebsmodi und das N1-/Double-Play-Siegel bestanden. Der originale F1/M9-Consumer las seine Ledger mit `CONTINUATION_COMPLETE`. Der Budget-Reader bestätigte den gespeicherten Head der vorbereiteten ZKP-Zuteilung. Sein Geltungsbereich ist der lokale Buchungsstand vom 18. November. Aktuelle Kontodeckung und Instrumentzulassung brauchen jeweils einen eigenen Beleg. [Betriebsgrenzen](OPERATING_MODE_LEARNING_BOUNDARIES_V1.md) · [Budget-Reader](../../../src/ops/portfolio_capital_reservation_budget_v1/durable_store_v1.py)

Die Prüfung umfasste 27 Offline-Fälle zu Host, Netto-Richtungswechsel und Umgebungstrennung, zehn weitere zur N1-Fortsetzung und 19 zur verwalteten Handelssperre. Alle bestanden. Auf dem geprüften Mac waren die beiden N1-Dienste V1 und V2 ungeladen. Die geparkte Sperre stand auf `KILLED`. Für den vorgesehenen Betriebspunkt fehlten die verwaltete Statusdatei und das gebundene V2-Manifest. [Hostprüfungen](../../../tests/ops/test_n1_mac_host_service_v2.py) · [Fortsetzung und Reconciliation](../../../tests/ops/test_execution_reconciliation_get_provenance_v1.py) · [Filegate-Prüfungen](../../../tests/ops/test_managed_filegate_v1.py)

Zur Bereitstellung des verwalteten Filegates gehören die bestätigten öffentlichen Prüfschlüssel für ISSUER, ACCOUNT, CAUSE und HOST sowie die Bindung an den Einsatzbereich und die Originalstores. Die Erstprovisionierung beginnt in `KILLED`. Für die N1-Fortsetzung prüft der V2-Host unter anderem Auswahl, Zeitfenster und den Checkpoint der gebuchten Position. Mit dem zugehörigen Originalmanifest prüft die Aktion `validate` die Startvoraussetzungen bei geschlossenen Runtime-Ports. Die ausdrückliche Betreiberfreigabe für einen Live-Start steht aus. [Filegate-Owner](../../../src/ops/managed_filegate_v1.py) · [V2-Host](../../../src/ops/n1_mac_host_service_v2.py)

### Erstfill und Abnahme je Betriebsmodus

Im geparkten Live-Checkout wurde der Übergang vom ersten vollständigen Fill zur N1-Fortsetzung offline geprüft. Der Versuch auf LANE_1 verwendete einen simulierten Live-Kontobeleg über einen ETH-Kontrakt. Der Originalconsumer las bei vorher gebuchter Position `MATCH` und `CONTINUE`. Mit einem unmittelbar vor dem Fill gespeicherten flachen Portfolio erkannte er dieselbe beobachtete Position als `UNKNOWN_EXTERNAL_POSITION` und hielt an. Ein separater Prozess bestätigte die gespeicherten Mengen und Entscheidungen. Die Positionsepisode bewahrt Preis und Zeitpunkt des ursprünglichen Einstiegs. Die Buchung der aktuellen Live-Position vor N1 bleibt im geprüften Einstiegsfall offen. [Episodenbindung](../../../src/ops/exit_policy_producer_binding_v1/authenticated_execution_entry_source_v1.py) · [Reconciliation](../../../src/ops/productive_reconciliation_runtime_binding_v1/startup_gate_v1.py)

Der BTC-Demo-Host bindet den Erstfill an `BTC-USD_UM_XPERP-310328`, LANE_3 und das Testnet-Konto. Die Offline-Gegenproben prüfen, dass der Live-Episodenpfad einen Demo-Fill und der Testnet-Buchungspfad einen Beleg mit Live-Kontobindung ablehnen. Eine Abnahme mit tatsächlichem Demo-Fill braucht den ursprünglichen Venue-Beleg aus der bezeichneten Demo-Sitzung. Für den ETH-Lernlauf vom 28. November gilt der eigene Abnahmeauftrag. [Testnet-Episodengrenze](../../../tests/ops/test_prepared_five_slot_run_v1.py) · [Testnet-Buchungsgrenze](../../../tests/ops/test_execution_reconciliation_get_provenance_v1.py) · [Abnahme des Lernkreislaufs](OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md)

### Ausführungsarten im Testbetrieb

Ein Testauftrag bindet Ausführungsart, Instrument, Sitzung, Lane und Messfenster. Im vorbereiteten Fünferslotplan ist außerdem der ausführende Producer je Slot festgelegt. Die Startprüfung vergleicht diese Zuordnung auch dann mit dem Originalplan, wenn die Prüfsumme eines veränderten Plans in sich stimmt. Beim Übergang einer Slotmessung zur Forschung wird die erwartete Beobachtungsart erneut geprüft. [Startprüfung](../../../scripts/ops/prepared_five_slot_run_v1.py) · [Slotgebundene Belegannahme](../../../scripts/ops/run_recurrent_offline_research_v1.py)

- **Paper** simuliert Fills und führt eine eigene Positionsrechnung. Erst die abgeschlossene simulierte Episode liefert ihren Netto-PnL in der gebundenen Quotewährung. [Paper-Episodenübergabe](../../../scripts/ops/paper_episode_learning_handoff_v1.py)
- **Shadow** zeichnet die Entscheidung am öffentlichen Markt auf. I17 bindet die spätere Änderung des Markpreises über zwei finale Stundenkerzen als dimensionslosen Logreturn. Diese Marktbeobachtung enthält keinen Venue-Fill. [Shadow-Messung und Übergabe](../../../scripts/ops/shadow_ddo_learning_handoff_v1.py)
- **Testnet** verwendet im vorliegenden BTC-Slot das OKX-Demokonto, den bestätigten Demo-Erstfill und die zugehörige Position. Der Erstfill-Beleg gilt unmittelbar nach dem Ereignis. Ein späterer Positionsschluss und sein wirtschaftliches Ergebnis brauchen eigene Belege. [BTC-Erstfill und DDO](../../../scripts/ops/btc_demo_entry_learning_handoff_v1.py)

Die getrennten Prüfungen von Start und Belegannahme decken alle sechs Verwechslungen dieser drei Arten ab. Ein eigens für den Lernkreis angesetzter ETH-Lauf behält seinen eigenen Abnahmezweck, auch wenn er dieselben Messverfahren nutzt.

### Sitzungsende im BTC-Erstfill-Test und Fristen der Instrumentauswahl

Der BTC-Erstfill-Test verwendet ein fest gebundenes Instrument. Die Demo-Registrierung setzt das Sitzungsende auf Start plus 3.600 Sekunden. Der Host versucht anschließend bis zu 120 Sekunden lang, den Abschluss zu bestätigen. Im Offline-Test springt die simulierte Uhr zum registrierten Sitzungsende und läuft bei jeder weiteren Abfrage um die angeforderte Zeit weiter. Der Test prüft Erstfill, Abschluss und Übergabe an DDO und GVEF. [Demo-Registrierung](../../../src/ops/btc_demo_session_control_v1.py) · [Abschlussbestätigung](../../../src/ops/btc_demo_bounded_host_v1.py)

Cap23 verwendet 3.600 Sekunden für die Gültigkeit des Auswahlbelegs ab dem stützenden Ereignis. Die nominierte Slotrotation besitzt eine eigene Beobachtungsfrist von 1.800 Sekunden ab Nominierung. Für den Wechsel bei belegtem Slot muss der Herausforderer weiterhin qualifiziert sein. Erst nach bestätigtem Close, Flat-Abgleich und verbuchter Abrechnung kann der Slot das neue Instrument binden. Diese Entscheidungen liegen außerhalb des Erstfill-Tests. [Auswahlbeleg](../../../src/ops/single_selected_future_policy_v1/selection_v1.py) · [Rotation](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_rotation_close_v1.py) · [Historische Änderung #7313](https://github.com/rauterfrank-ui/Peak_Trade/pull/7313)

**Ziel für den BTC-Testnetpfad.** Im belegten Live-N1-Pfad führen eine Stop-Anforderung, eine geänderte Sicherheitsfreigabe oder erschöpfte Laufgrenzen zu einem gespeicherten Hoststatus. Für Positionsänderungen zählen die ursprüngliche Handelsentscheidung, ihre Ausführungsfreigabe und die bestätigte Ausführung. Diese Trennung soll auch für den BTC-Testnetpfad gelten. Bei weiterhin gültiger Freigabe und unveränderter Handelsentscheidung soll eine offene Demoposition die Marke von 3.600 Sekunden ohne zeitgesteuerten Close passieren. Bei abgelaufener Freigabe muss der Host anhalten und eine offene Position mit ihrer tatsächlichen Demo-Konto-, Fill- und Budgetbindung erhalten. Für die Abnahme sind beide Fälle am Demo-Host über einen Wiederanlauf zu prüfen. Der bestehende Stundenlauf bildet diese Abnahme noch nicht ab. [Live-N1-Host](../../../src/ops/n1_occupied_net_reversal_host_v2.py) · [Derzeitiger Demo-Close](../../../src/ops/btc_demo_session_close_v1.py)

## Vorsorge bis zur nächsten Fundingabrechnung

Die ausdrückliche [nachfolgende Testpolicy](BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json)
verlangt zusätzlich eine eigene aktuelle Public-Fundingquelle für genau das
ausgewählte Instrument. Sie ersetzt keine vorherige Policy oder operative
Konfiguration. Der Original-29P-Join reicht diesen expliziten Input an denselben
Kosten- und Reservierungsowner weiter. Dieser Anschluss führt keine Abfrage aus.

Quelle, Instrumenttyp, Entscheidungs-/Zyklusbindung, erfolgreiche öffentliche
GET-Herkunft, Aufnahmezeit und ursprünglicher Mark-/FX-Bezug werden geprüft.
Der Consumer verlangt die aktuelle Periodenmethode, einen abgeschlossenen
vorherigen Settlementzustand, endliche Rate mit zulässiger Ober-/Untergrenze
und die instrumentbezogenen kommenden Abrechnungszeiten. Fehlende oder ungültige
Größen sperren den neuen Entry ohne Teilreservation. Es gibt keine erfundene
Achtstundenperiode und keine Umdeutung der 1.800 Sekunden Rotationswartezeit.

Dabei bezeichnet `ts` die Rückgabezeit der Quelldaten, `acquired_at_utc` ihre
lokale Aufnahme und `evaluated_at_utc` die finanzielle Prüfung. Keiner dieser
Zeitpunkte ist die Fundingzahlung. `fundingTime` bindet die kommende Abrechnung;
`nextFundingTime` ist die Prognose für die darauf folgende. Die vorhandene
kurze finanzielle Aufnahmezulassung wird wiederverwendet; es wird daraus keine
allgemeine Frischeregel für andere Datenconsumer. Der dokumentierte Endpoint
deckt SWAP und X-Perps-FUTURES ab, nicht automatisch jedes andere Futuresprodukt.
Ein fehlender Datensatz beweist keine Fundingfreiheit eines Instruments.

Die übergebene Rate ist eine Vorhersage für die nächste Abrechnung, keine
beobachtete Kontobewegung. Die Vorsorge benutzt deshalb für LONG die gegenwärtige
obere und für SHORT die negative untere Ratengrenze, multipliziert mit der
gebundenen modellierten Preiseinheit, dem ursprünglichen Kontraktmultiplikator,
der unveränderten nativen Menge und dem ursprünglichen zugelassenen FX-Bezug.
Eine günstige Vorhersage liefert weder einen Geldzufluss noch zusätzliches
Reservierungskapital. Veränderliche spätere Preis-/Ratengrenzen und tatsächliche
Ausführung werden dadurch nicht garantiert.

Notional, Öffnungsgebühr, Closevorsorge und Fundingvorsorge zählen atomar gegen
dasselbe verfügbare Kapital. Die Kosten einschließlich Funding müssen zusammen
mit dem ursprünglichen modellierten Stopverlust in die verbleibende
testbezogene Verlustzulage passen. Persistenz und Cold-Read rekonstruieren die
ursprüngliche Quellenrechnung; eine historische positive Vorsorge ist keine
neue Entryzulassung. Die späte ursprüngliche Budgetprüfung verwirft einen
inzwischen veralteten Input oder überschrittenen Fundingzeitpunkt und erhält
den bestehenden Hold. Beim bestätigten Close wird nur die Vorsorge des
betroffenen Slots freigegeben, während andere Slots ihre Verpflichtungen behalten.

Dieser Anschluss umfasst die **Entryvorsorge bis zur nächsten Abrechnung**.
Er implementiert noch keine laufende Erneuerung für eine darüber hinaus offene
Position. Die bestehenden vier Funding-Episode-Adapter, Startup und Recovery
bleiben unverändert. Ein einfaches öffentliches Fundingfact mit Rate und Zeit
belegt außerdem noch nicht alle hier verlangten Grenzen und Herkunftsfelder.

## Noch offene Anschlüsse und Quellen

Der [aktuelle Kostenvergleich offener Slots](CURRENT_OPEN_SLOT_CURRENT_COST_PROTECTION_V1.md)
ergänzt den Schutz innerhalb der ursprünglich gebundenen nächsten Fundingperiode.
Frische Gebühren, Schließtiefe, Restmenge und Fundinggrenzen können den bestehenden
Zielslot-Safety-Exit auslösen. Er verändert keine Reservation und schließt den
noch offenen Abrechnungs-/Reservenübergang nicht.

Der [Schutz einer offenen Testslotposition](CURRENT_OPEN_TEST_SLOT_LOSS_PROTECTION_V1.md)
ergänzt die Entryvorsorge: Originalaccounting und frischer Mark-/FX-Bezug
erreichen den ursprünglichen kontrollierten Safety-Exit. Ein begonnener Close
und eine belegte markbewertete Erschöpfung werden dauerhaft gebunden. Die
laufende Erneuerung zukünftiger Kosten-/Fundingverpflichtungen bleibt offen;
ein abgelaufener Erstbeleg wird nicht zu einer neuen Deckungszulassung.
Vollständige
Margin-/Liquidationszulassung sowie die fachlich gewählte
Wirtschaftsrahmenrolle gegenüber den festen nativen Replay-Survivalwerten bleiben
eigene Anforderungen dieses Pakets. Diese Kostenergänzung schließt Paket 1 nicht.

Primärquellen für die Kostenbedeutung:
[OKX-Gebührenregeln](https://www.okx.com/help/trading-fee-rules-faq),
[OKX-EEA-Fundingmechanismus](https://www.okx.com/en-gb/help/funding-fee-mechanism-eea),
[OKX-Fundingquelle](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate),
[ursprüngliche Geldnormalisierung](../../../src/ops/governed_productive_monetary_normalization_v1/sizing_source_v1.py).
