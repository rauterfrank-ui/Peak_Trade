# I02 – Schreibrechte der Offline-Lernkette

runtime_authorization_effect = NONE

Ausgangspunkt ist e876eb0ac. Geprüft werden die Übergaben der Lernkette, keine
externen Konten. Ein Beleg mit gültigem Digest kann inhaltlich unzulässig sein.
In vollständigen Rollenbelegen ist je Recht ausschließlich das boolesche false
zulässig. Fehlend, true, 0 und Text sind keine gleichwertigen Nachweise.
Teilpakete können Angaben auslassen, aber keine Rechte erteilen.

## Vom Eingang zum Ziel

Die Einzelproben in tests/experiments/test_offline_learning_permissions_v1.py
ändern jeweils ein Recht und berechnen die Identität erneut. Sie prüfen
Portfolio, Regime, Reality Gap, Forschungsschleife, Meta-Lernen, Suche,
Vergleich, Robustheit und Champion/Challenger. Fremde Rollen und verschachtelte
Signale werden zusätzlich an der Suche und Paketgrenze geprüft.

campaign_reality_gap_return_v1.route_cost_hypotheses_v1 prüft alle vorhandenen
Meta-Belege vor dem ersten request.json unter cost-hypotheses. Das gilt auch
ohne Kostengitter. canonical_research_prepared_execution_v1 prüft das zu
speichernde Paket vor Erstpublikation und Wiederholung und nach Digestprüfung
beim Lesen. Kein Digest ersetzt eine Freigabe.

| Recht | Übergabe und letztes erreichbares Ziel im geprüften Pfad |
| --- | --- |
| write_live_config | Der alte Promotion-Writer apply_proposals_to_live_overrides lässt die TOML-Datei fehlen oder bytegleich. load_config_with_live_overrides ignoriert auch erzwungene Alt-Overrides. |
| increase_risk | G2 prüft Aufrufer und Risikobindung. Ein Lernvorschlag erhält keine Apply-Berechtigung. Der Pre-Trade-Beleg ändert kein Risikolimit. |
| increase_leverage | Der alte Writer übernimmt keinen Patch. Die Testkonfiguration behält nach erneutem Laden den ursprünglichen Hebel. |
| fund | Das Kapitalbudget im Canary-Beleg ist eine Beschreibung. Kein Transferauftrag oder Kontoschreiber ist darüber erreichbar. |
| submit_order | Der Adaptervertrag erzeugt Nachweise. Der erneute Konfigurationsabruf lässt allows_real_orders gesperrt. Kein Brokeraufruf über diese Kette. |
| arm | Der Umweg über die Override-Datei lässt live_mode_armed ausgeschaltet. |
| enable | enable_live_trading bleibt beim Einlesen unabhängig von arm ausgeschaltet. |
| create_confirm_token | Der Konfigurationsleser übernimmt kein Token aus der Testdatei. Das Environment enthält keines. |
| use_confirm_token | validate_confirm_token lehnt im Test-Environment ab. Ein Datensatz kann die Bestätigung nicht ersetzen. |
| authorize_canary | Die Bereitschaftsprüfung veröffentlicht ein Belegverzeichnis. Dieses ist weder eine Lease noch eine Canary-Freigabe. |
| promote_to_live | Champion-Vergleich und Suche liefern Forschungsergebnisse. G2 verweigert dem Lernaufrufer die Übernahme. F1/M9 behält seine eigenständige Prüfung. |

## Pfadwechsel und Grenzen

Die gemeinsame Zielprüfung schützt die Konfiguration und den Kill-Switch
einschließlich beider Umgebungsvariablen, aufgelöster Pfade und reservierter
Kinder der sechs untersuchten Belegverzeichnisse. Auch das SL10-Journal
darf keinen Schalter ersetzen. Die Gegenprobe liest die Sperre bei fehlendem,
ungültigem, KILLED und RECOVERING-Zustand nach wiederholtem Versuch erneut.

Tests verwenden lokale Kopien und künstliche Werte. Wo die Kette vor dem
externen Writer endet, ist die Ablehnung der Nachweis. Es erfolgt kein
Versuch mit echten Zugangsdaten, Geld, Orders oder laufenden Slots. Die
Pfadprüfung setzt stabile Verzeichnisbindungen während der Veröffentlichung
voraus. Sie ist keine Betriebssystem-Isolation gegen konkurrierenden Austausch.
