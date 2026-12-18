---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FIRST_READ_I33_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I33 · Erste Paper-Entscheidung nach dem Testwechsel

[I32](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) prüft den Vorschlag. I33
verfolgt ihn bis zum ersten Verbrauch der Prognose im isolierten
[Testjournal](../../../src/experiments/double_play_test_recovery_v1.py).
Die Prüfung umfasst den [Testwechsel](DOUBLE_PLAY_TEST_REFERENCE_V1.md)
aus `0fd4d66ed` und die [Wiederaufnahme](DOUBLE_PLAY_TEST_RECOVERY_I14_V1.md)
aus `a529cd6ce`.

## Zwei Gegenproben auf 925b6774e

* Das geprüfte Modell hatte den Trainingsstand 4 s. Ein neuer Paper-Auftrag
  ließ einen Kenntnisstand von 535 s zu. Sein Freigabeverweis gehörte
  zu keinem konkreten Wechsel. Der Leser akzeptierte −0,4 USD erwartetes
  Nettoergebnis und gab `CLOSE` aus. Die spätere Frist im neuen Auftrag
  konnte damit die frühere Trainingsgrenze umgehen.
* Eine falsche Prüfsumme der geladenen Basis fiel erst nach dem vorläufigen
  Kandidatenentscheid auf. Die Rücknahme zur selben Zeit verletzte die
  streng steigende Referenzuhr. Nach `REFERENCE_CLOCK` blieb im Journal
  der Kandidat im Zustand `TRIAL`.

Alle Zeiten und Beträge dieser Versuche sind synthetisch.

## Vertrag und beobachtete Wirkung

1. Der Vorschlag übernimmt Modellkennung, Trainingsbeginn, Trainingsstand,
   Auswahlregel und Rotation aus der geprüften Studie und ihrer Anmeldung.
   Daten- und Gruppenkennungen für Training und Validierung ergänzen die
   bisherigen Ausschlüsse für Entwicklung und unabhängige Messung. Diese
   Ausschlüsse bleiben nach der Rückkehr zur Basis erhalten.
2. Die eigene Testgenehmigung bindet den Wechsel. Der neue Auftrag muss
   in `approval` die Prüfsumme dieses `SWITCH` enthalten. Sein Stichtag
   darf frühestens auf den Wechsel fallen. Versiegelung, Sitzungsbeginn
   und Laden folgen danach. Die Probe mit einem Stichtag 1 ns vor dem
   Wechsel scheitert, der exakte Zeitpunkt und 1 ns danach sind zulässig.
3. Nur der Kandidat verlangt das zusätzliche Feld `model` im versiegelten
   Eingabepaket. Der Leser gleicht die Kennung und beide Auswahlregeln ab.
   `training_known_at` liegt einschließlich beider Grenzen zwischen
   Trainingsbeginn und `trained_ns`. Der Leser rechnet Sekunden in
   Nanosekunden um. Die bestehenden Prüfungen für Sitzung, Instrument,
   Währung, Horizont, Schutzantwort, Prognose und Ausführungsfrist gelten
   weiter. Die Frist der Voranmeldung gilt beim Vorschlag, die eigene
   Genehmigungsfrist beim Testwechsel und beim Abruf.
4. Der Leser prüft zuerst den Ladebeleg der Originalbasis. Auf einer
   vorläufigen Kopie vergleicht er beide Regeln am selben Marktfall.
   Die Basis dreht ohne Prognose. Der Kandidat schließt bei −0,4 und
   0 USD und dreht bei +0,4 USD. Erst nach beiden Entscheidungen wird der
   Vergleich übernommen. Bei ungültiger Eingabe oder Vergleichsfehler
   führt die Rücknahme vom Wechsel zur gesperrten Basis im Zustand `STOP`.
   Auch ein absichtlich später Fehler hinterlässt keine Teilentscheidung.
5. Das Journal verbindet die Entscheidung über `candidate_source` mit
   Generation, Vorschlag, Anmeldung, Genehmigung, Wechsel, Modell,
   Auswahl, Prognose und Zeitpunkten. Beim erneuten Öffnen prüft der
   Leser den Übergang und den zugehörigen Lernbeleg A. Dieser bleibt
   ohne Trainingsfreigabe. Ein Prozessabbruch nach dem Einfügen vor dem
   SQLite-Commit ließ den Wechsel unverändert. Ein neuer Prozess lieferte
   genau eine Entscheidung. Ein weiterer identischer Abruf lieferte
   dieselbe Quittung ohne erneute Entscheidung.

## Nachweise und Grenzen

Die [45 I33-Fälle](../../../tests/ops/test_reopen_first_read_i33_v1.py)
sind in 396 ergänzenden Tests enthalten. Die I15-Reproduktion führte
1.084 Kontrollen aus. Der [Archivleser](../../../scripts/ops/verify_registered_reopen_i32_v1.py)
prüft die vollständigen früheren Ergebnisse von I31 und I32 nach Rückführung
des jeweils abgeleiteten Verweises auf seinen damaligen Wert.

| Bericht | SHA-256 der Neuberechnung |
|---|---|
| I14 | `bfb6499fb0544d61569e120e1c044a2667ad3912be6bb47eba5111a6f08f7f8b` |
| I15 | `87ae58b6ae1603b6c43253de278f4de7d45644036454205395a40c303a8cf3a9` |
| I31 | `c21d8115a5d84beb31db81c586708afc9987985d1b3f4c2eab0628349303ef7e` |
| I32 | `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2` |

```bash
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_reopen_first_read_i33_v1.py
```

Die vier archivierten Läufe liefern 16 Auswahlen, drei erreichte
Modellentscheidungen und kein vorab angemeldetes unabhängiges Paar.
Zwölf Vorgaben bleiben offen. Der nächste Schritt bleibt
`WAIT_FOR_SEPARATE_DEVELOPMENT_ORDER`.

Geprüft sind die übermittelte Modellkennung, die Zeitangaben und die Wirkung
des Prognosewerts. Welche Gewichte ein externer Erzeuger tatsächlich
verwendete, bleibt offen. Der Abbruchversuch erfasst einen Prozessausfall.
Hostausfall und Stromverlust sind ungeprüft. Aus dem Test folgen weder
ein wirtschaftlicher Vorteil noch eine Betriebs- oder Trainingsfreigabe.
