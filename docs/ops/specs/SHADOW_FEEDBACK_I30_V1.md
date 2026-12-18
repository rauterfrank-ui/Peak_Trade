# I30 · Schutzprüfung und Prognoserückmeldung für Shadow

Ausgangspunkt ist [I29](HISTORICAL_LEARNING_I29_V1.md) auf `84094ce9e`.
Für den Lauf `50100783401` vom 17. Dezember 2026 stammt die ursprüngliche
Entscheidungslogik aus `e876eb0ac77b9371223e46152a2f76734e7daa9f`.
Die Auswertung hier ist ein lokaler Nachvollzug. Die beiden ursprünglichen
Teilabschlüsse und ihre Fehler bleiben als historische Belege erhalten.

## Welche Zyklen eine Schutzprüfung tragen

Die [Bridge](../../../src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/hardening_cycle_bridge_v2.py)
erfasst die Vorbedingungen vor der Antwort des Schutzpfades. Die spätere
Zeile ergänzt Entscheidung, Kernel, Schalter und Projektion zum Mapper.
Der [Leser](../../../src/experiments/scheduled_shadow_original_v1.py)
bindet Manifest, Sitzung, Instrument, Zyklus, Zeitpunkt und DDO-Referenzen.
Er wiederholt die Originalentscheidung mit dem heutigen Producer, prüft die
Übereinstimmung mit der Bridge und rekonstruiert beide Schutzgrenzen und
die Weitergabe an den Mapper. Der Abgleich aller Bridge-Zeilen ergibt

| Sitzung | HOLD gesamt | Aufwärmen | Typisierte Volatilität fehlt | Mit Schutzbeleg | Davon observe / no_action / blocked |
|---|---:|---:|---:|---:|---:|
| `scheduled-50100783401-s1` · AEON-USDT-SWAP | 1.908 | 2 | 967 | 939 | 93 / 844 / 2 |
| `scheduled-50100783401-s4` · NES-USDT-SWAP | 1.534 | 2 | 770 | 762 | 50 / 706 / 6 |

In allen 1.701 typisierten Fällen fehlen die Bedingungen für eine harte
Sperre und der Replay-Kernel meldet keine solche Sperre (`TRUE_NEGATIVE`).
Die übrigen 1.741 Zeilen erhalten kein Schutzurteil. Der Schaltermodus
`reduce_to_flat` lässt einen Abbau zu. Bei den acht blockierten
Richtungskandidaten nennen die Originalzeilen unter anderem die
Einstiegssperre des Trading Gate und ungeklärten Kapital- und Risikokontext.
Entfernt die Kontrollrechnung den Richtungskandidaten, wechselt das Ergebnis
von `blocked` zu `no_action`. Die beobachtete Aktion bleibt HOLD. Keine
Zeile enthält einen Fill.

Die erste zugelassene Entscheidung ist jeweils Zyklus 3 mit `observe`.
Der alte Leser publizierte die Zyklusdatei vor der Schutzprüfung. Der strikte
DDO-Serializer lehnte die Fließkommazahlen in `mid` und `drawdown` mit
`FLOAT_FORBIDDEN_IN_CANONICAL_JSON` ab. Auch der vom Leser erzeugte
Zeitstempel mit UTC-Offset entsprach dem geforderten Z-Format nicht.

I30 erhält die numerischen Eingaben für die Entscheidung. Nur im kanonischen
Referenzbeleg stehen endliche Fließkommazahlen mit dem Typfeld `binary64`
und dem verlustfreien Hexadezimalwert. Ganze Zahlen behalten ihre bisherigen
Bytes. Der Leser prüft vorhandene Zyklusdaten vorab und publiziert neue
erst nach erfolgreicher Bindung und Rücklesung der verfügbaren unabhängigen
Prüfung. Bei widersprüchlichen Belegen bricht die Verarbeitung ab.

Für den ersten Zyklus jeder Sitzung liest die
[Schutzstudie](../../../src/experiments/scheduled_shadow_feedback_v1.py)
die Referenz samt Snapshot und Replay erneut. Nur Slot 1 legt in der Kopie
die Folgefrage `CORRECT_RELEASE_REPEATED` an. Keine der beiden Kopien
enthält einen früheren Vergleichsplan. Der tatsächliche dauerhafte
Schalterzustand, die damalige Korrektheit und die Reaktionszeit bleiben offen.

## Welche Information wann vorlag

Die [Zulassung](../../../scripts/ops/admit_scheduled_learning_v1.py)
speichert das Ende der Messung als `observed_at` und den ersten
Kenntniszeitpunkt als `known_at`. Der alte Auswerter verwendete den
Fensterschluss als Wissensgrenze. Beide Archive mussten die damals noch
fehlenden Antworten mit `ARCHIVE_RESPONSE_NOT_YET_AVAILABLE` abweisen.

| Slot | Prognose versiegelt | Entscheidung | Letzte Mark-Antwort | Kenntnis bei Zulassung |
|---|---|---|---|---|
| 1 | 16:31:57.201291 | 16:35:21.750767 | 19:00:56.281186 | 19:01:03.989393 |
| 4 | 16:31:57.203019 | 16:32:21.590408 | 19:01:19.385555 | 19:01:25.318189 |

Alle Zeiten gelten in UTC am 17. Dezember. Die beiden finalisierten
Mark-Stunden decken 17 bis 19 Uhr ab. Der Zielwert ist der natürliche
Logarithmus des Verhältnisses der Schlusskurse um 19 und 18 Uhr.
Er misst somit eine Stunde. Die vorab eingefrorene Vergleichsprognose
übernimmt den zuletzt bekannten Stundenwert.

| Slot | Mark um 18 und 19 Uhr, USDT je Basiseinheit | Prognose | Gemessene Logrendite | Absoluter Fehler |
|---|---|---:|---:|---:|
| 1 | 0,01608 → 0,01630 | −0,0494538343 | +0,0135888441 | 0,0630426784 |
| 4 | 0,06400 → 0,06440 | +0,0047356047 | +0,0062305498 | 0,0014949450 |

Der [Prognosepfad](../../../scripts/ops/scheduled_shadow_forecast_v1.py)
prüft die erste gespeicherte Kenntnis gegen Aufnahme und Versuchsgedächtnis.
Die archivierten Antworten müssen bis dahin vorliegen. Die ursprüngliche
Frischegrenze von 600 Sekunden gilt auch bei späterer Wiederholung. Der
Auswerter vergleicht den Zielvertrag, sämtliche Quellenbelege und die
Messung mit dem zugelassenen Ergebnis. Die unterschiedlichen Bezeichnungen
der Archiv- und Prognosegeneration sind an ihre jeweiligen Producer gebunden.
Erst danach folgen Rollenzuordnung, Kalibrierung, persistierte Quittung
und Rücklesung. Der Vergleich prüft den Wert gegen die eingefrorene
Prognose und die gespeicherte Messung, bevor er ein mögliches Veto berechnet.

Slot 1 liefert in der Kopie einen Entwicklungsfall. Slot 4 bleibt der
Validierung zugeordnet. Beide Fälle verwenden `COLD_START`. Kein Modell
wurde trainiert. Für die Vergleichsregel fehlt ein Einstieg. Nettogewinn,
Entscheidungswirkung der Prognose und ein Lernvorteil sind damit unbelegt.

## Reproduktion

Der [I30-Leser](../../../scripts/ops/verify_shadow_feedback_i30_v1.py)
benötigt die beiden lokalen Originalarchive einschließlich der zugehörigen
Receiver-Profile. Er prüft die festgelegten Sitzungen, Eingaben,
Manifestbindungen, frühen Zyklusdateien und Rollenzuordnungen. Er berechnet
den ursprünglichen Messbeleg erneut. Alle Ausgaben der untersuchten
Schreibpfade entstehen in jeweils einem temporären Verzeichnis.
Eine zweite Verarbeitung muss identische Ergebnisse und bytegleiche
JSON-Dateien ergeben. Die kopierten Quellen werden erneut auf ihren
ursprünglichen Hash geprüft.

```bash
./scripts/pt -B -m scripts.ops.verify_shadow_feedback_i30_v1
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_scheduled_shadow_original_v1.py
```

Der Bericht lässt die bei der lokalen Prüfung neu entstehenden Uhrzeiten
aus. SHA-256 des Berichtsinhalts einschließlich der Zykluszählung ist
`56d21d345e26d4a6ad0a247f595e73dac9b074f2f9c842dc33d4cd1099da2d28`.

| Slot | SHA-256 der Kalibrierungsquittung |
|---|---|
| 1 | `ebd4d3f1e8fa90016453868fb44018b8095ba5648bc808a4640313204c3c46f8` |
| 4 | `1df6af2138b0167e656ccdf6213c2784bcf63ae664f83e957a093165499ac1a8` |

Der Nachweis gilt für diese isolierten Wiederholungen. Er startet keine
Dienste, erteilt keine Freigabe und schreibt keine alten Sitzungsergebnisse um.
