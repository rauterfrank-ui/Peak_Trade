# Gemeinsame Belegablage beim ersten R03-Stopp

Beim ersten verwalteten R03-Stopp verwenden ACCOUNT, CAUSE, HOST und ISSUER denselben absoluten `proof_root`. Im lokalen Deployment liegt das Verzeichnis `recovery-proofs` neben `host`, `private` und `filegate-managed-authority`. Es gehört dem Betriebskonto, hat Modus `0700` und einen kanonischen Pfad ohne Symlinks. Der ACCOUNT-Publisher prüft zusätzlich, dass sich dieser Pfad mit keiner der für Host, Slot, Sperren, privaten Speicher und Filegate reservierten Wurzeln überschneidet.

Die lokale Datei `fault-recovery-config.json` hat Modus `0600`. Das Beispiel verwendet Platzhalter für die absoluten Pfade. `interval_seconds` ist das Prüfintervall des Recovery-Dienstes in Sekunden.

```json
{
  "proof_root": "/pfad/zum/deployment/recovery-proofs",
  "issuer_seed_path": "/pfad/zum/signierverzeichnis/issuer.seed",
  "interval_seconds": 1
}
```

ACCOUNT übernimmt den Wert von `proof_root` als CLI-Argument `--proof-root` zu `publish-first-account`. Im Deploymentverzeichnis liest `jq -er .proof_root fault-recovery-config.json` diesen Wert aus. Das Mac-V2-Manifest und der ACCOUNT-Schlüsselpfad sind eigene Eingaben. CAUSE und HOST erhalten das eingelesene JSON-Objekt als `runtime_config` ihres Publishers. Der ISSUER erhält dasselbe Objekt beim Aufbau seines Recovery-Lesers. Die Datei wird bei diesen Aufrufen ausdrücklich übergeben.

Für Generation 1 lauten die Dateinamen `1-<stopp-id>-ACCOUNT.json`, `1-<stopp-id>-CAUSE-R03.json` und `1-<stopp-id>-HOST.json`. Ein Pfadtest kann mit unsignierten Prüfdateien in einem isolierten Verzeichnis erfolgen. Für den operativen ACCOUNT-Beleg vergleicht der Publisher eine neue K1-Beobachtung mit der gespeicherten Portfolio-Erstaufnahme und prüft offene Ausführungsverpflichtungen. Die Gültigkeit endet fünf Sekunden nach Beginn der Beobachtung. Beim Wiederlesen sind Signatur, Rolle, vollständiger Stopp und Gültigkeit zum Prüfzeitpunkt zu prüfen. Eine spätere Freigabe hat einen eigenen ISSUER-Aufruf. Für CAUSE und HOST setzt der Publisher die Frist auf höchstens zwei Prüfintervalle. Bei einem Intervall von einer Sekunde kann eine frühere Veröffentlichung also bereits während der Kontoabfrage ablaufen. Beim ISSUER-Aufruf müssen sich die Gültigkeitsfenster aller drei Belege für denselben Stopp überschneiden.

[Mac-V2-Publisher](../../../src/ops/n1_mac_host_service_v2.py) · [ACCOUNT-Abgleich](../../../src/ops/managed_account_recovery_v1.py) · [Belegpfade und ISSUER-Leser](../../../src/ops/managed_fault_recovery_v1.py) · [Offline-Test mit getrennten Beobachtungen](../../../tests/ops/test_first_r03_portfolio_v1.py)

## Cap24-Auswahl am geparkten Erststopp erneuern

Für denselben nativen und kanonischen Kontrakt liest das [Wartungswerkzeug](../../../scripts/ops/n1_first_r03_cap24_transition.py) eine frische Auswahl aus der im Erstmanifest gebundenen Cap24-Wurzel. Dazu gehören das Ranking, das Universum und das Publikationsmanifest für die registrierte Code-Revision. Die Budgetrevision 1 muss weiterhin der aktuelle Stand sein. Die Portfolio-Erstaufnahme muss genau zu diesem R03-Stopp gehören.

Der Aufruf erfolgt mit `scripts/pt` aus dem registrierten Checkout. Das geprüfte Wartungsskript darf außerhalb dieses Checkouts liegen. Mit `--manifest` und `--stop-id` liefert es den Plan samt `transition_digest`. Für die gesonderte Übernahme prüft es diesen Wert über `--expected-transition` und die HOST-Identität über `--host-seed-path`. Der Beleg bindet die vorherige Registrierung und das Folgemanifest an denselben Stopp. Das Werkzeug archiviert die vorherige Registrierung bei der Filegate-Authority und liefert den Pfad zum Folgemanifest zurück. Das ursprüngliche Manifest und der Budgetstore bleiben erhalten. Nach einer Unterbrechung beim Schreiben des Host-Markers stellt derselbe Aufruf den bereits festgeschriebenen Stand wieder her.

HOST verwendet anschließend die Bounds des Folgemanifests. Die vorhandenen Prüfungen für Owner-Go, die Filegate-Freigabe, die freigegebene Projektionsrevision und den einmaligen Erststart gelten weiter.

## Drei Meldungen im Start-Vorabcheck einordnen

Der Mac-V2-Aufruf `validate` prüft die Voraussetzungen für den Start. Für die Prüfung am geparkten Stopp müssen der registrierte Checkout, das konkrete Folgemanifest und dessen Filegate-Pfade verwendet werden. Ein erfolgreicher Cap24-Readback ist auch bei gesperrtem Start möglich.

1. **Owner-GO.** Bei `BASELINE_LINEAGE_IMMUTABLE_SURFACE_DRIFT` die Baseline aus dem Owner-GO-Entscheid im registrierten Checkout mit der Repository-Revision aus den Manifest-Bounds vergleichen. Für die Baseline `98976dc93` und die ZKP-Revision `28344b41f` ergibt der Git-Diff unter den geschützten Master-V2-Pfaden genau zwei Dateien aus Commit `3e985469`. Der SOPH-Shadow-Replay kann seitdem native Kontraktgrenzen an die Mengenrechnung übergeben. Bisherige Eingaben ohne diese Angaben verwenden weiter den bisherigen Standard. Der bestehende Owner-GO-Entscheid deckt diese Änderung nach seiner Pfadregel nicht ab. Eine Neubewertung gehört zum Owner dieser Entscheidung. [Owner-GO-Prüfung](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_bounded_continuous_run_owner_go_wiring_v1.py)
2. **Filegate.** Bei `N1_MAC_V2_FILEGATE_REVISION_UNPROVEN` zuerst die gespeicherte Projektion mit dem Authority-Journal und ihren SHA-256-Wert mit der Manifestrevision vergleichen. Auch bei Bytegleichheit liefert der Startprüfer für `KILLED` keine zulässige Revision. Erst eine separat autorisierte Freigabe erzeugt die tatsächliche `ACTIVE`-Projektion mit dem Digest des Releasebelegs. Ein späteres Startmanifest braucht den Hash genau dieser veröffentlichten Projektion. Das signierte Cap24-Folgemanifest bleibt als Beleg des geparkten Übergangs erhalten. [Revisionsprüfung](../../../src/ops/n1_standing_pre_external_runtime_supervisor_v1/unattended_v1.py) · [Release-Writer](../../../src/ops/managed_filegate_v1.py)
3. **Erstversuch.** Bei `REGISTERED_FLAT` prüft der Vorabcheck unter `checkpoint` die Zulässigkeit des registrierten Erstversuchs. Dazu den Stopp, seine Generation, den Host-Marker, die registrierten Bounds und die Ereignisse im Journal wiederlesen. Bei Generation 1 mit offenem R03 ist `N1_FIRST_HOST_CLAIM_MISMATCH` zu erwarten. Die Prüfung setzt Generation 2 nach gültiger Freigabe, einen aufgehobenen Stopp und die passende Projektionsrevision voraus. Der Prüflauf verbraucht den Erstversuch nicht. [Erstversuchsprüfung](../../../src/ops/managed_filegate_v1.py) · [Offline-Test des Übergangs](../../../tests/ops/test_n1_first_host_v1.py)

### Owner-Entscheidung vom 30. November 2026

Frank hat die geprüfte Änderung für den ersten ZKP-R03-Stopp `369a6323215d4e2ab67419bc03665435` und die Revision `28344b41f5ea92fb3478f27175593975f057e86a` fachlich freigegeben. Das Go betrifft die bestehenden begrenzten Owner-GO-Rechte für PRE_EXTERNAL und den öffentlichen Fresh-C1-Lesezugriff. Der Betriebsauftrag hält Filegate auf `KILLED` und N1-Live aus.

Beim Wiederlesen des registrierten Checkouts galt dort weiterhin die Baseline `98976dc93`. Der Host liest den [versionierten Entscheid](../../../config/governance/current_productive_bounded_continuous_run_and_fresh_c1_get_owner_go_v1_decision.json) aus seinem eigenen Checkout. Die [Live-Quellversiegelung](../specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md) bindet dessen Dateiinhalt. Für die technische Übernahme ist ein geschützter Quellübergang erforderlich. Beim Übergang muss die Bindung von Checkout, Cap24 und Hostregistrierung an den ersten Stopp nachgewiesen werden.

### Historische Erstaufnahme aus einem Nachfolge-Checkout prüfen

Für einen lesenden Vorabtest im Nachfolge-Checkout übernimmt man die beiden Filegate-Pfade aus der bekannten Deployment-Konfiguration in `PEAK_KILL_SWITCH_STATE_PATH` und `PEAK_FILEGATE_AUTHORITY_ROOT`. Der Aufruf benötigt das zuletzt HOST-signierte Cap24-Folgemanifest, die erwartete Stopp-ID und die vollständige ursprüngliche Git-Revision.

```sh
./scripts/pt scripts/ops/n1_first_r03_cap24_transition.py \
  --manifest "$signiertes_folgemanifest" --stop-id "$erster_stopp" \
  --inspect-origin-revision "$ursprungsrevision"
```

Der Leser hält den ersten R03-Stopp während der Prüfung gesperrt. Er vergleicht die HOST-Signatur mit dem registrierten Schlüssel, die Bounds mit dem Host-Marker und die Erstaufnahme mit dem signierten Portfolio-Digest. Der zurückgegebene Manifest-Digest kennzeichnet das beim Lesen geprüfte Portfoliobündel. Die Aktualität der Marktauswahl und die Startzulassung des Nachfolgers werden beim jeweiligen Lauf gesondert geprüft.

### Registrierten Checkout am ersten R03-Stopp wechseln

Der begrenzte Owner-Entscheid bindet die Signatur der geprüften Cap24-Übergabe und die geprüfte Master-V2-Baseline. Der bestehende Owner-GO-Prüfer verwendet diese Baseline ausschließlich während der Mac-V2-Verarbeitung des registrierten flachen Hosts mit passendem Checkout, Revision, Bounds, Konfiguration und Host-Marker. Die übrigen Prüfungen des Owners sowie die getrennten Filegate-, Laufzeit- und Erstversuchsprüfungen bleiben wirksam.

Der neue Checkout benötigt eine eigene aktuelle ZKP-Publikation. Ihre Wurzel liegt neben der bisherigen Cap24-Wurzel und heißt `cap24-<vollständige Zielrevision>`. Der [Registrierungsaufruf](../../../scripts/ops/n1_first_r03_checkout_successor.py) übernimmt die bisherige Hostfrist und die bisherigen Zyklusgrenzen. Mit den Filegate-Pfaden des Deployments, `--stop-id` und `--revision` liefert er den Plan. Zum Festschreiben benötigt er denselben Digest in `--expected-transition` und den registrierten HOST-Schlüssel über `--host-seed-path`. Nach einer Unterbrechung zwischen Journal und Marker vervollständigt derselbe Auftrag den festgeschriebenen Übergang. Die Erstaufnahme bleibt an die Ursprungsrevision und ihr gespeichertes Manifest gebunden.

### Wiederlesen nach dem ersten Release

Am 30. November 2026 um 13:48 Uhr MEZ wechselte Filegate für den ersten ZKP-Stopp in Generation 2 auf `ACTIVE`. Beim Wiederlesen enthielt das Journal zuerst `KILL`, danach `RELEASE`. Der ISSUER-Beleg war an die drei beim Release gültigen Owner-Belege gebunden. Der Ereignis-Digest identifiziert diesen signierten Release. Für das Feld `filegate.revision` des Startmanifests zählt der SHA-256 der veröffentlichten Projektionsdatei.

Im Deployment liegt das Startmanifest als `n1-mac-host-v2-active-g2.json` neben dem ursprünglichen Manifest. Gegenüber dem HOST-signierten Nachfolgemanifest änderte sich ausschließlich `filegate.revision`. Der registrierte Checkout `7f232c336` las das dauerhaft gespeicherte Manifest um 13:58 Uhr MEZ im Modus `REGISTERED_FLAT`. Der Vorabcheck meldete keine Blocker. Die gebundene ZKP-Auswahl war bis 14:36:59 Uhr MEZ gültig. Ein späterer Vorabcheck bewertet die Auswahl zum neuen Prüfzeitpunkt.

Um 14:01 Uhr MEZ war die Dienstbeschreibung unter `~/.config/peak_trade/de.peaktrade.n1-host.v2.plist` vorbereitet. Ihr Programmaufruf verwies auf den registrierten Checkout und das Startmanifest der Generation 2. Beim Wiederlesen waren `RunAtLoad` und `KeepAlive` ausgeschaltet. Der Pfadschutz der Teststarter wies Schreibziele auf der Dienstbeschreibung, dem Startmanifest und der F1/M9-Ledgerwurzel ab. Der N1-Dienst war entladen, der Erstversuch unverbraucht und die Prüfsumme der Originalbudgetdatei identisch mit dem Wert vor dem Release. [Mac-V2-Vorabcheck und Dienstvorbereitung](../../../src/ops/n1_mac_host_service_v2.py) · [Pfadprüfung der Teststarter](../../../src/ops/nonlive_write_paths_v1.py)
