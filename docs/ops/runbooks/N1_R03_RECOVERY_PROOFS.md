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
