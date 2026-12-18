---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I32 · Voranmeldung und Testvorschlag zur Wiedereröffnung

**Für eine unabhängige Verbesserung fehlt weiterhin ein vorab registriertes
Paar.** Die Prüfung auf Grundlage von `8b13ff93e` schließt eine Lücke
zwischen dem gemeinsamen Versuchsplan und dem Vorschlag für einen isolierten
Testwechsel.

## Auslöser und Konsequenz

[I07](DOUBLE_PLAY_PREREGISTRATION_I07_V1.md) prüft zwölf Vorgaben samt
Herkunft. [I12](DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1.md) gleicht vor der
unabhängigen Prüfung beide Anmeldungen ab. Im fortgeschriebenen Zustand
bleiben die Prüfsummen der Aufträge erhalten. Beim späteren Testvorschlag
prüfte I14 die Nettomessung, übernahm aber die angemeldete Mindestverbesserung
nicht in den Vergleich.

Im synthetischen Gegenversuch auf I31 stand in beiden Anmeldungen vor der
Registrierung eine Mindestverbesserung von 1.000 USD. Der Vergleich ergab
+7,115 USD. Ein bestätigtes Urteil und fünf positive Bereichsprüfungen
führten zu `PROPOSE`. Der [Testleser](../../../src/experiments/double_play_test_recovery_v1.py)
liefert für diesen Mindestwert jetzt `WAIT` mit `BELOW_REGISTERED_NET`.
Bei einer vorab gesetzten Mindestverbesserung von genau 7,115 USD und
vollständigen übrigen Nachweisen ist ein Testvorschlag möglich.
Alle Beträge in diesem Beispiel sind Testdaten.

## Was bis zum Leser gebunden bleibt

1. Schritt 27 bindet die Entwicklung an Paper 2 und die unabhängige
   Messung an Paper 5. Schritt 28 prüft das Urteil sowie Kosten, Risiko,
   Regime, Portfolio und Mehrfachtests. Negative Urteile und Schutzvetos
   behalten Vorrang. Die folgende Prüfung greift im I14-Pfad vor Übernahme
   eines positiven Vorschlags ins Testjournal.
2. `registrations` enthält die ursprünglichen I07-Aufträge für Shadow 4 und
   Paper 5. Der Leser prüft sie anhand der in I12 gespeicherten Prüfsummen
   zum Zeitpunkt der gemeinsamen Festlegung. Er rekonstruiert die
   Experimentkennungen und prüft Daten, Entwicklungsbezug, Vertrag,
   Versuchsnummer, Budget, Zeitabstände und vorangegangene Ausschlüsse
   auch über beide Aufträge hinweg. Der Prüfplan enthält in
   `registration` die Prüfsumme über `orders`, `model` und `criteria`.
   Dieses Feld gehört auch zur zurückgelesenen Planfassung im Urteil.
3. Der vollständige Verlauf der Schritte 18 bis 21 muss für Paper 2 und
   5 mit dem jeweiligen Rückgabebeleg aus I12 übereinstimmen. I12 führt
   die zusätzliche Kostenzerlegung separat. Der erste abweichende Entschluss
   und die erste Ausführungsabweichung müssen denselben gemeinsamen Ausstieg
   betreffen. Die Kontrolle muss bestätigt drehen und der Kandidat nach
   Verbrauch seiner Schätzung bestätigt schließen. Ein Veto oder eine
   ungefüllte Order reichen dafür nicht aus.
4. Eine unzureichende Messung bleibt bei `WAIT`. Ein vertauschter Auftrag
   oder Beleg scheitert an seiner Bindung. Der erfolgreiche Vorschlag
   erhält nur die Prüfverweise und Ausschlüsse. Ein Wechsel benötigt
   weiterhin die gesonderte Testgenehmigung aus
   [I14](DOUBLE_PLAY_TEST_RECOVERY_I14_V1.md).

## Bedeutung der zwölf Vorgaben

| Vorgaben | Prüfung im Einzelvergleich |
|---|---|
| Mindestverbesserung | Kandidat minus Kontrolle am gemeinsamen Kontoende nach Ausführung, Gebühren und Funding in der Kontraktwährung. Positiv und mindestens so hoch wie angemeldet. |
| Mindestabdeckung | Beidseitig bestätigte Ausführungen geteilt durch erreichte gemeinsame Ausstiege bei gleichem Ausgangskonto. Fehlversuche bleiben im Nenner. Spätere Aktionen der Kontrolle bei pausiertem Kandidaten sind keine neuen Paare. Vergleich als exakter Bruch. |
| Unabhängige Sitzungen und effektive Fallzahl | Die Schnittstelle enthält genau eine unabhängige Paper-Kontodifferenz. Die externe effektive Fallzahl muss positiv, höchstens eins und mindestens so groß wie angemeldet sein. Bei höherem Bedarf wartet der Einzelvergleich. |
| Unsicherheit, Entscheidungsgrenze und Abbruchregel | Die Felder `uncertainty`, `boundary` und `stopping` im Urteil benötigen jeweils passende Methodenreferenz, Belegprüfsumme und positives Urteil. `uncertainty` enthält zusätzlich `effective_sample_size`. |
| Kostenstress, Risikoakzeptanz und Mehrfachtests | Das Feld `criterion` der drei Bereichsprüfungen muss zur jeweiligen angemeldeten Vorgabe passen. |
| Versuchsbudget und Ablauf | I07 prüft die Versuchsnummer gegen das Budget. Ab dem angemeldeten Ablauf entsteht kein neuer Vorschlag. |

Die Zähleinheit ist hier die unabhängige wirtschaftliche Messung. Shadow 4
misst eine dimensionslose Marktrendite. Paper 2 dient der Entwicklung.
Einzelne Fills haben kein eigenes unabhängiges Kontoende. Für die positive
Testprobe wurden eine Sitzung, eine effektive Beobachtung und ein zur
Prüfuhr passender Ablauf ausdrücklich als synthetische Eingaben festgelegt.
Die [Gegenproben](../../../tests/ops/test_registered_reopen_i32_v1.py)
prüfen auch zwei geforderte Sitzungen, eine geforderte effektive Fallzahl
von 1,5, den exakten Ablauf und eine nachträglich geänderte Ausführung
bei gleichem Nettoergebnis. Für echte Versuche bleiben alle Werte offen.

## Historische Prüfung

Der [Archivleser](../../../scripts/ops/verify_registered_reopen_i32_v1.py)
rekonstruiert den I12-Bestand und verknüpft ihn mit
[I31](DOUBLE_PLAY_REACHED_CHOICE_I31_V1.md). Er prüft Revision, Auswahl,
Sitzung, Instrument, Währung und beide Kontoverläufe. Die vier bekannten
Läufe 49335646858, 49590594194, 8372691855028772 und 50100783401
enthalten 16 Auswahlbelege. Keine dieser Auswahlen hatte eine vorherige
I12-Anmeldung. Die sechs in I12 erfassten Shadow-Abbrüche ergeben keine
Messung. Bei UP fehlt ein gemeinsames Ende. Bei BTW liegt der Kandidat
über den ganzen historischen Kontopfad um 0,56008065 USD vorn.
−0,3535 USD vor Gebühren und 0,91358065 USD eingesparte Gebühren erklären
diese Differenz. Die Rollenbezeichnung von Slot 5 allein belegt keine
unabhängige Prüfung. Die drei erreichten Modellentscheidungen aus I31
liefern weiterhin kein auswertbares Paar mit und ohne jüngsten Lernbeleg.

Die I14- und I15-Leser halten die ursprünglichen und neuen Quellprüfsummen
getrennt. Für I31 muss nach Rückprojektion allein des abgeleiteten
I14-Verweises die gesamte frühere Inhaltsprüfsumme stimmen.

| Bericht | SHA-256 der Neuberechnung |
|---|---|
| I14 | `88685306b89fc8bc2d7a4a09e01e58f329daed40284b7fee5b835cf48c1f4c94` |
| I15 mit erneut ausgeführten Kontrollen | `018d46f3317645624908a7fae4b6cd654130a1ac74efdb56e8103a5a8821d604` |
| I31 | `131ee2128e0042caef01ad08f242ce021c47e10ecb79adf6daf5c578600d456f` |
| I32 | `799c09df34630a060b7cf09eef9c3d5153fca9a5c544960be0f2b14b265772f3` |

```bash
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_registered_reopen_i32_v1.py
```

Der Archivleser ist auf diese gebundenen Originale beschränkt. Die
Echtheit externer Belege, die fachliche Güte der referenzierten Verfahren
und die Vollständigkeit des Versuchsregisters bleiben beim unabhängigen
Prüfer. Kein Dienststart, keine neue Registrierung, kein Training und
keine Änderung einer produktiven Referenz.
