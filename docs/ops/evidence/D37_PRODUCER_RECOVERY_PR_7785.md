# D3.7 · Prüfbeleg zur Produzentenaufsicht

23. Dezember 2026 · [Quell-PR #7785](https://github.com/rauterfrank-ui/Peak_Trade/pull/7785) · Lokale Prüfung vor der Integration

| Geprüfter Bezug | Git-Objekt |
|---|---|
| Basis | `ef86099f5e40a00a037c5576a8625a62d5465371` |
| Quellcommit | `bad3b43e1035c867600d11ee9e8cb7f7ebbe6de9` |
| Dateibaum des Quellcommits | `f33f4d2af2d8a25d9646eee9dcef9732187f8c26` |

## Fehler und Gegenprobe

Beim erneuten Lesen einer bereits gespeicherten Antwort konnten vier instabile
Zähldurchgänge eine unbehandelte Ausnahme `CapacityUnstable` auslösen. Im
beobachteten Abbruch fehlte danach die Modellantwort auf HOLD. Mit dem alten
Produzentencode reproduzierten vier neue Tests die Ausnahme bei Modellrahmen
und Signatur. Auf dem angegebenen Quellcommit bestanden diese vier Fälle.

Die Aufsicht hält bei instabilem Bestand inne. Sie prüft die Originale nach
wachsendem Abstand erneut. Pro Studien- und Journalstand in derselben Instanz
gilt eine Grenze von acht instabilen Prüfungen. Frühere Fristen greifen zuerst.
Der Zähler überdauert keinen externen Prozessneustart. Bei Erschöpfung bleibt
der Stand gesperrt, bis das Journal oder die Studie fortschreitet.

## Lokale Ergebnisse

- 3.529 Tests aus 81 Dateien bestanden ohne Auslassungen. 21 davon kamen mit
  der Korrektur hinzu. Die fünf bekannten Warnungen der Testsuche blieben gleich.
- Im isolierten Verbund mit Shadow 4 und Paper 5 änderten acht temporäre
  Schreibvorgänge den Dateibestand während der Prüfung. Nach zwei Wartephasen
  veröffentlichte dieselbe Instanz wieder. Beide DDO-Prüfer bestätigten je fünf
  Pakete. Das Paar diente der Diagnose.
- Mit lokaler SQLite-Datei und echter Uhr endeten die Versuche bei einem Budget
  von zehn Sekunden nach acht Prüfungen und bei 1,5 Sekunden nach sieben.
  Je 50 weitere Signale lösten keine erneute Zählung aus. Ein neuer
  Journalstand führte in beiden Fällen zur Fortsetzung.

## Nachprüfung am Quellcommit

Die beiden folgenden Testdateien decken die neuen Regressionsfälle ab.
Der Verbundtest `test_prospective_pair_through_host_with_busy_producer`
erzwingt eine instabile Prüfung im separaten Produzentenprozess. Der Test
`test_exhausted_supervisor_waits_for_progress_without_rescanning` prüft
1.000 Wartezyklen mit simulierter Zeit. Die zusätzlichen lokalen
Datei- und Zeitmessungen sind Einzelbeobachtungen.

```sh
./scripts/pt -B -m pytest -p no:cacheprovider --tb=short tests/ops/test_prospective_study_v1.py tests/ops/test_study_capacity_concurrency_v1.py
```

| Datei im Quellcommit | SHA-256 |
|---|---|
| `scripts/ops/autonomy_control_v1/README.md` | `07c5ac3aec1a36007a75e746422993dad65f70977b4b1cd6f43e4b6b16777602` |
| `scripts/ops/autonomy_control_v1/pruefung.py` | `f3f4ffe3ed5f52dbf8181fe83d95e56fd519499348f4fd64c36b9fba44a05599` |
| `tests/ops/test_prospective_study_v1.py` | `6d0ddc182bd7c0d306efed0d9ee97c4c785445d7decfdd6dbc8b4972061aa01a` |
| `tests/ops/test_study_capacity_concurrency_v1.py` | `842f254bdb7d62fa3882dd09d25f01c855ddef2c6ee8f822a447aa90fc1a77af` |

Die geschützten Differenzen für Betriebsgrenzen und N1 sind leer.
Der bestehende Übergangsbeleg bleibt unverändert. Dieser Prüfbeleg
bestätigt weder eine Übernahme der Quelle noch eine Versorgung im Dauerbetrieb.
Er erteilt keine Laufzeitberechtigung.

```text
RUNTIME_AUTHORIZATION_EFFECT=NONE
```
