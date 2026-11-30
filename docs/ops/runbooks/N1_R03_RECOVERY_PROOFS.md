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
