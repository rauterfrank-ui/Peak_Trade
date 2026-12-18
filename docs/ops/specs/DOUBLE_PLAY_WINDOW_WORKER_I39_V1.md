---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_WINDOW_WORKER_I39_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I39 · Automatische Auswertung und Wiederaufnahme von Paper-Fenstern

Ausgangspunkt ist [I38](DOUBLE_PLAY_EFFECT_PORTFOLIO_I38_V1.md) auf
`09721e2e5`. Der [Verarbeiter](../../../src/experiments/double_play_window_worker_v1.py)
und sein [Elternprozess](../../../scripts/ops/run_double_play_window_worker_v1.py)
werten neue Lieferungen einer isolierten Sitzung ohne Rückfrage beim Owner
aus. Die Eingabe ist eine geordnete Folge aus einem bereits gebundenen
Versuch. Die Automatik endet an der Diagnose.

## Welche Daten die Rechnung erreichen

1. [I14](DOUBLE_PLAY_TEST_RECOVERY_I14_V1.md) aus `a529cd6ce` hält das
   private Journal und die Regeln für Genehmigung und Rückkehr. Seit
   `929c6aab3` belegt der erste Abruf die tatsächliche Modellauswahl.
   Der I39-Prozess ändert weder dieses Journal noch die Sicherheitsdatei.
2. `start(**snapshot)` übernimmt das Eingabeformat von I38. Fest bleiben
   erster Beleg, erwarteter Journalkopf, Quelle, Kontrakt, Kosten,
   Portfolio und vorab festgelegter Plan. Der Pfad kommt ausschließlich
   vom Elternprozess. Vertragsgrößen und Marginsätze laufen als
   Dezimalzeichenfolgen über die Prozessgrenze. Der abgeleitete Wert
   `saved` wird verworfen. I34 aus `9b8bc638b` berechnet ihn aus dem Journal
   und dem ersten Messfenster neu und prüft die unabhängige Prüfsumme.
3. `update(as_of_ns, ...)` nimmt eine vollständige Fortsetzung mit
   `trusted_continuation`, eine Kontoauskunft mit `trusted_statement`
   oder beides an. Die Kenntniszeit in Nanosekunden darf nicht sinken.
   Nicht mitgelieferte Belege bleiben erhalten. Die erste bestätigte
   Auskunft lässt sich weder zurückziehen noch austauschen.
4. I35 aus `1212852e8` prüft die tatsächlich erreichten Entscheidungen.
   [I36](DOUBLE_PLAY_EFFECT_COSTS_I36_V1.md) aus `4d93b0f2f` friert
   abgeschlossene Schritte ein. Ein offener Schritt darf nur spätere
   Ereignisse erhalten. [I37](DOUBLE_PLAY_EFFECT_RISK_I37_V1.md) aus
   `6f7bc25e7` prüft Wechsel und Vetos. I38 rechnet das erste Paar mit
   dem gemeinsamen Buch nach. I39 benutzt für jede Wiederaufnahme
   dieselbe Funktion `follow`. Damit bleiben auch frühere Stopps wirksam.
   Die Größe des Versuchs bestimmt die Kosten der vollständigen Rücklesung.

## Was automatisch geschieht

Der Lieferant kann `supervise(root, events)` fortlaufend mit Ereignissen
versorgen. Alternativ nimmt der Elternprozess pro Zeile ein JSON-Objekt
an. Die erste Zeile enthält die Ausgabe von `start`, weitere Zeilen die
von `update`. Er gibt nach jedem erfolgreichen Commit genau eine
Quittung aus. Er liest erst dann das nächste Objekt. Bei Neustart liefert
die Quelle den zuletzt bestätigten Wert `body.head` über `--trusted`
und wiederholt eine unbestätigte Nachricht unverändert. Eine Zeile mit
`null` löst die Rücklesung des bestätigten Stands aus.

```bash
./scripts/pt -B -m scripts.ops.run_double_play_window_worker_v1 "$I14_ROOT"
./scripts/pt -B -m scripts.ops.run_double_play_window_worker_v1 "$I14_ROOT" --trusted "$HEAD_SHA256"
```

- In der privaten I14-Umgebung hält eine eigene SQLite-Datei die
  Originalnachrichten und genau eine abgeleitete Ansicht. Die Quittung
  bindet die Eingabekette, die letzte Lieferung, die Folgenummer und die
  Prüfsumme des Ergebnisses. Die Folgenummer zählt angenommene
  Nachrichten. Für die Anzahl bewerteter Paare gilt allein die aktuelle
  I36-Auswertung. Geldbeträge aus aufeinanderfolgenden Ansichten dürfen
  nicht addiert werden.
- `advance(root, trusted=head)` prüft die Originalfolge und liefert das
  vollständige Ergebnis. Eine fehlende oder manipulierte Ansicht wird
  selbst nach neuer Versiegelung rekonstruiert. Die Ableitung wird nie
  als vertrauenswürdige Quelle verwendet. Fehlende Originale, ein anderer
  Programmstand der gebundenen Leser und widersprüchliche Eingaben
  stoppen die Verarbeitung. Der Lieferant muss die unabhängigen
  Prüfsummen selbst aufbewahren. Ein Hash belegt keine Urheberschaft.
- Jeder Auftrag läuft in einem eigenen Prozess. Bei Prozessabbruch durch
  Signal, Zeitüberschreitung nach 120 Sekunden oder vorübergehender
  SQLite-Sperre macht der Elternprozess höchstens drei weitere Versuche
  nach 0,1, 0,3 und 0,9 Sekunden. Die Grenzen gelten nur für diesen
  Offline-Verarbeiter. Bei einem dauerhaften Fehler endet die Verarbeitung
  ohne Bestätigung. Sie überspringt keine Nachricht.
- Unmittelbar vor Abschluss prüft der Verarbeiter das I14-Journal unter
  Lesesperre erneut. Trifft während der Rechnung ein Rollback ein, werden
  beide I39-Schreibvorgänge verworfen. Ein Abbruch vor dem Commit lässt
  den alten Stand bestehen. Nach einem Commit mit verlorener Quittung
  akzeptiert der Verarbeiter am alten Vorgänger nur die exakte letzte
  Nachricht. Er liefert dieselbe Quittung erneut.

## Nachweis und Grenzen

Die [Proben](../../../tests/ops/test_double_play_window_worker_v1.py)
verwenden synthetische Paper-Belege. Im offenen Fenster d4 endet der
erste Stand bei Sekunde 931. Die Enddaten sind bei 932 bekannt, die
Messung bei 935 und die getrennte Testauskunft bei 950. Die Auskunft
wird bei 1000 geliefert.

| Lieferung | I35/I36 | I38 | Gemeinsamer Effekt |
|---|---|---|---|
| Offenes Ende | WAIT | UNVALUED | offen |
| Endbuch | REPLAYED | WAIT_SHARED_STATEMENT | offen |
| Kontoauskunft | REPLAYED | DIAGNOSTIC_ONLY | +2,763 USD |
| Wiederholung und erneute Fortsetzung | REPLAYED | DIAGNOSTIC_ONLY | +2,763 USD |

Die Tests töten den Kindprozess vor und nach dem Commit, lassen die
Datenbank zeitweise gesperrt und schicken während des Schreibens einen
Schutzstopp. Der Elternprozess behält die noch unbestätigte Lieferung.
Nach Ende der privaten I14-Umgebung löscht deren Eigentümer die Daten.
Die Proben belegen weder einen physischen Stromausfall noch die
Wiederherstellung einer gelöschten Umgebung.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_window_worker_v1.py
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_portfolio_learning_i25_v1 "$ARCHIV"
```

Der [bestehende Empfänger](../../../scripts/ops/admit_scheduled_learning_v1.py)
führt eine andere Slotstudie aus. Er liefert keine I14-Sitzung mit den
erforderlichen Originalen. Es wurde kein Dienst installiert oder
umgestellt. Ein vorgelagerter Produzent muss die gebundenen Daten
liefern. I39 erstellt keine eigenen Kontoauskünfte, ersetzt keine
Freigabe und ändert weder Training noch laufende Fensterparameter,
Kapital oder Orders.

Die historischen Prüfanker bleiben für I32
`4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
und für I25
`d9181ca63ff42f57c1bae116bc5d32ff32d1562f938210111ce29bc1a51876cf`.
Die automatische Wiederholung begründet keine neue unabhängige Messung.
