---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FIRST_OUTCOME_I34_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I34 · Nettomessung nach der ersten Paper-Entscheidung

Ausgangspunkt ist der Merge `e1d2d4714` aus PR #7729. Die
[REOPEN-Frage](DOUBLE_PLAY_REOPENING_V1.md) aus `6c1c675bb` misst den
Nettoeffekt der sofortigen Umkehr gegenüber dem Schließen am selben
Endbuch. Der [erste Abruf](DOUBLE_PLAY_FIRST_READ_I33_V1.md) aus
`929c6aab3` belegt den Verbrauch der Schätzung. Das Journal enthält
danach die Wahl, den Vergleich mit der Basis und die Lernquittung A.
Es enthält keine anschließende Kontobewertung.

Im unveränderten I33-Beispiel lief die Entscheidung bei Sekunde 551 auf
Schließen hinaus. Der simulierte Fill liegt bei 552, der Auftrag läuft
bei 570 ab, Funding ist bei 580 fällig und das 60-Sekunden-Ziel liegt bei
612. Für diesen Altfall fehlt der vorab gebundene Messplan. Er bleibt
unbewertet. Eine neu angemeldete synthetische Probe mit denselben Zeiten
ergibt `FUNDING_UNRESOLVED`.

## Nachweiskette

Der neue [Leser](../../../src/experiments/double_play_first_outcome_v1.py)
arbeitet ausschließlich mit einem isolierten Testjournal und extern
gebundenen Eingaben.

1. Vor dem Ausstellen des frischen Paper-2-Auftrags liefert `plan` den
   Wert für `registration.plan`. Er bindet Paar, Wechsel, Datenkennung,
   Messziel, Verzögerungsgrenze und Quellstände. Das Paar bindet auch
   Horizont, Kontrakt, Kosten und Kapitalprofil.
2. Vor dem Abruf liefert `guard_source` die Quelle für den fallbezogenen
   Schutzbeleg. Ihre Prüfsumme steht im Feld `guard.source` des Eingabepakets.
   Sie umfasst den Fall, den Ladebeleg, das Eröffnungs- und Ausstiegsbuch,
   die Kontraktmengen, die Ausstiegsschwelle, die beobachtete Gegenbewegung
   und die Schutzantworten für Eröffnung, Drehung und Schließen.
   Die äußere Sicherheitsprüfung des Testjournals bleibt getrennt.
3. `measure` öffnet das Journal am erwarteten Kopf. Der bezeichnete
   Eintrag muss eine Kandidatenentscheidung enthalten. Der Leser bindet
   die unveränderte Eingabe an den ursprünglichen READ-Auftrag, den
   Generationseintrag, das Modell, die konsumierte Schätzung und den
   Lernbeleg. Die spätere Marktfolge hat einen eigenen Vertrauensanker.
   Ihr Sitzungs-, Fall-, Instrument- und Währungsbezug muss passen.
4. Die Zeitachse folgt dem [Messfenster](../../../src/experiments/scheduled_double_play_v1.py)
   aus `06ed71ed9` und der [Zurechnung in I31](DOUBLE_PLAY_REACHED_CHOICE_I31_V1.md).
   Maßgeblich ist das erste Buch ab simuliertem Fill plus Horizont mit
   höchstens fünf Sekunden Verzögerung. Buchzeit, Eingang und Abschluss
   der Marktfolge bleiben getrennt. Das Ergebnis ist frühestens beim
   Abschluss verfügbar. Eine spätere Bewertung verlängert keine Erlaubnis
   für Entscheidungen oder Fills.
5. Die [Paper-Abrechnung](DOUBLE_PLAY_PAPER_PAIR_V1.md) erzeugt auf
   temporären Konten die gemeinsame Eröffnung und beide Alternativen.
   Der Leser prüft die Freigabe je Menge, tatsächliche Buchfüllung in
   der Simulation, Margin und vollständige Reduktion bei der Endbewertung.
   Er gleicht die Eigenkapitaldifferenz mit den Zahlungsströmen aller
   genutzten Buchstufen sowie der Differenz aus realisiertem Ergebnis
   abzüglich Gebühren ab. Die Preise enthalten die Ausführung über die
   jeweiligen Stufen. Ein zweiter Slippage-Abzug entfällt.
6. `verify` berechnet die gesamte Quittung aus den Quellen erneut.
   Eine nachträgliche Rücknahme wird mit ihrem ursprünglichen Auftrag
   abgeglichen. Lag der Vorfall spätestens beim Eingang des Endbuchs vor,
   bleibt das Ergebnis offen. Ohne den Auftrag ist ein späteres Eintreten
   nicht belegt. Eine nachweislich spätere Rücknahme lässt das frühere
   Ergebnis reproduzierbar.

Bei Datenlücken, einer weiteren Drehung, Schutzwarnung, ungeklärtem
Funding, Unterdeckung oder unzureichender Tiefe bleibt die Messung leer.
Vertauschte oder widersprüchliche Belege scheitern an der Prüfung.
Eine hypothetische Endbewertung gibt kein Kapital frei.

## Synthetische Gegenproben in USD

Bei 100 USD Startkapital eröffnet die gemeinsame Kopie einen Kontrakt
zu 101. Am Ausstieg verkauft die Drehung zwei Kontrakte zu 109, das
Schließen einen zu 109. Die Gebühr beträgt hier 0,001 des Umsatzes.
Das erste passende Endbuch bewertet die offene Short-Seite mit einem
Rückkauf zu 106 oder 116.

| Prognose für Drehen minus Schließen | Wahl | Rückkauf | Drehen minus Schließen | Kandidat minus Basis |
|---:|---|---:|---:|---:|
| −0,4 | Schließen | 106 | +2,785 | −2,785 |
| 0 | Schließen | 106 | +2,785 | −2,785 |
| +0,4 | Drehen | 106 | +2,785 | 0 |
| −0,4 | Schließen | 116 | −7,225 | +7,225 |

Im ersten Fall ergeben 3 USD Bruttodifferenz abzüglich 0,215 USD
zusätzlicher Gebühren genau 2,785 USD. Die Endwerte betragen 110,575
und 107,790 USD. Die spätere Messung ändert weder die ursprüngliche
Entscheidung noch ihr ungeklärtes Qualitätsurteil.

## Prüfung und Grenzen

Die [77 Fälle](../../../tests/ops/test_double_play_first_outcome_v1.py)
umfassen beide Seiten, mehrere Buchstufen, verspätete Meldungen, den
Prozesswechsel und manipulierte Belege. 677 bestehende Tests prüfen die
angrenzenden Verträge.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_first_outcome_v1.py
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
```

Der [Archivvergleich](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) bleibt
an `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
gebunden. Auf vier Läufe entfallen 16 Auswahlen, drei erreichte
Modellentscheidungen und kein unabhängiges registriertes Paar.
Die zwölf Vorgaben bleiben offen.

Der Aufrufer muss die Herkunft und Vollständigkeit der Marktfolge sowie
die unabhängigen Prüfsummen sicherstellen. Es gibt keinen nachgewiesenen
Betriebsaufruf. Die Auswertung schreibt weder das Journal noch einen
Modellstore. Sie belegt keine extern verwendeten Modellgewichte, reale
Fills, unabhängige Verbesserung oder spätere Verwendung zum Training.
