---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_OUTCOME_EFFECT_I35_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I35 · Wirkung der ersten Nettomessung auf eine spätere Wahl

Ausgangspunkt ist [I34](DOUBLE_PLAY_FIRST_OUTCOME_I34_V1.md) auf
`9b8bc638b`. Die [Offline-Gegenprobe](../../../src/experiments/double_play_outcome_effect_v1.py)
untersucht, ob die erste Nettomessung an einem tatsächlich erreichten
späteren Ausstieg die Schätzung, die Wahl und das simulierte Kontoergebnis
verändert. Für jede Gegenprobe bleibt der bis dahin durchlaufene Pfad
gleich. Entfernt wird ausschließlich die I34-Messung am untersuchten
Abruf. Eine durchgehend andere Vorgeschichte wäre ein anderer Versuch.

## Was weitergeführt wird

1. `replay` lässt I34 die erste Messung aus dem Testjournal, dem
   ursprünglichen READ-Auftrag, den Markt- und Schutzbelegen sowie dem
   Kontrakt erneut berechnen. Die separat verankerte Fortsetzung muss
   die Prüfsummen von Messung, Eingabe und Journaleintrag sowie Sitzung,
   Instrument, Währung und Horizont treffen.
2. Die erste synthetische Umkehr hinterlässt −1 Kontrakt. Die Bewertung
   auf einer Kopie endet bei 0. Der Leser rekonstruiert Eröffnung und
   Umkehr mit der [Paper-Abrechnung](DOUBLE_PLAY_PAPER_PAIR_V1.md) und
   vergleicht Fill, Position, Kapitalzustand und Gebühren mit I34.
   Nur das fortgeführte Konto erreicht den nächsten Ausstieg. Ein
   bestätigtes Schließen bleibt bei `PAUSED`.
3. Jeder weitere Schritt benötigt ein neues Buch, eine neue Entscheidung,
   dieselbe bisherige Position, einen zulässigen Größen- und Seitenwechsel,
   die Ausstiegsbedingung sowie Schutzantworten für beide Mengen. Die
   Buchfolge ist lückenlos nummeriert. Die hier zulässigen Fenster
   überlappen sich nicht und enden jeweils mit dem ersten passenden Buch.
   Die Freigabe und der Paper-Auftrag müssen bis über den jeweiligen
   simulierten Fill hinaus gelten. Rücknahmen berücksichtigen auch den
   ursprünglich bekannten Zeitpunkt eines später gemeldeten Vorfalls.
4. Der [Prognoseleser aus Schritt 14](../../../src/experiments/double_play_forecast_v1.py)
   aus `184148df1` erhält die Zielrichtung und nur strikt früher bekannte
   Messungen. Jede Messung wird durch ihren eigenen Zielnominalwert
   geteilt. Dieser ist der Betrag der Kontraktmenge mal Kontrakteinheit
   mal damaligem Markpreis. Der Zähler ist Drehen minus Schließen. Die
   Differenz zwischen Kandidat und Basis würde eine andere Frage beantworten.
5. [I09](DOUBLE_PLAY_FORECAST_LOOP_I09_V1.md) aus `e26c9ba58` stellt
   die Zustände und das Einfrieren der Prognosen bereit. Beide Varianten
   verbrauchen denselben Marktfall über die ursprüngliche Wahlfunktion.
   Der Leser rechnet den Mittelwert der normierten Beiträge mal aktuellem
   Nominalwert nach und prüft Eltern, Kenntniszeit, Prognose und Wahl.
   Der Ausschluss erfolgt über die Entscheidungskennung. Anders als beim
   Vergleich mit dem jüngsten Beleg in [I31](DOUBLE_PLAY_REACHED_CHOICE_I31_V1.md)
   kann der entfernte Beleg hier auch der älteste sein.
6. Die separate Diagnose beginnt gemäß der [Pfadregel](DOUBLE_PLAY_PATHS_V1.md)
   aus `5e0fe13f4` mit der gemeinsamen Startregel `PREFIX`, solange
   keine erste eigene Schätzung verfügbar ist. Danach beendet ein
   fehlender Wert die Fortsetzung mit `NO_FORECAST`. Die externe
   I33-Schätzung wird weder als Vorläufer noch als Ersatzwert verwendet.
7. `first_use` bezeichnet den ersten Verbrauch der I34-Messung.
   `first_pair` verlangt zwei verfügbare Schätzungen und bestätigte
   simulierte Ausführungen für beide Alternativen. Der
   [Vergleich](DOUBLE_PLAY_FEEDBACK_V1.md) aus `151b4b073` bewertet
   den wirtschaftlichen Effekt erst am gemeinsamen Endbuch. Die
   Eigenkapitaldifferenz muss mit den Buchflüssen, dem realisierten
   Ergebnis nach Gebühren und dem Effekt der beiden Wahlen übereinstimmen.
   Bei fehlender Tiefe, spätem Buch, Unterdeckung, ungeklärtem Funding
   oder einem unterbrochenen Fenster bleibt der Effekt offen.

## Synthetische Gegenprobe in USD

Im ursprünglichen I34-Beispiel endet der Auftrag bei Sekunde 570 und die
Testfreigabe bei 580. Die Messung liegt erst bei 620 vor. Der unveränderte
Fall erlaubt keine Folgeentscheidung. Für die positive Probe wurden beide
Fristen vorab auf 1100 und die Funding-Grenze auf 1150 gesetzt.

Die erste Schätzung von +0,4 führt zur Drehung. I34 misst +2,785 für
Drehen minus Schließen, während der Kandidat gegenüber der ebenfalls
drehenden Basis genau 0 erzielt. Der erste Beitrag für die Zielrichtung
Short beträgt damit 2,785 geteilt durch 110.

| Folgeentscheidung | Ziel | Schätzung mit I34 | Schätzung ohne I34 | Beobachtung |
|---|---|---:|---:|---|
| d1 | Long | offen | offen | Gemeinsame Startregel |
| d2 | Short | +2,835636 | offen | Erster Verbrauch, kein Paar |
| d3 | Long | +5,238524 | +5,238524 | Andere Zielrichtung |
| d4 | Short | +0,333123 | −2,422571 | Drehen gegenüber Schließen |

Bei d4 wird zusätzlich der Beitrag −2,224 geteilt durch 112 aus d2
verwendet. Beide Varianten rechnen mit dem aktuellen Nominalwert 122.
Alle früheren Buchungen bleiben gleich.

| Endmark | Eigenkapital mit I34 | Eigenkapital ohne I34 | Differenz |
|---:|---:|---:|---:|
| 115 | 119,657 | 114,894 | +4,763 |
| 125 | 109,647 | 114,894 | −5,247 |

Der Tausch des späteren Buchs ließ beide Schätzungen, die Wahlen und
die zugehörigen Fills unverändert. Eine weitere Gegenprobe änderte
die Schätzung bei gleicher Wahl und ergab einen Effekt von 0.

## Reproduktion und Grenzen

Die [77 Tests](../../../tests/ops/test_double_play_outcome_effect_v1.py)
prüfen unter anderem die Grenze von einer Nanosekunde, fehlende
Vergleichswerte, manipulierte Belege, die Fortsetzung nach einem
Prozesswechsel und die vollständige Neuberechnung durch `verify`.
791 bestehende Tests decken die angrenzenden Verträge ab.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_outcome_effect_v1.py
./scripts/pt -B -m scripts.ops.verify_registered_reopen_i32_v1 "$ARCHIV"
```

Der [Archivvergleich](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) bleibt
an `4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
gebunden. Die vier archivierten Läufe ergeben 16 Auswahlen, drei erreichte
Modellentscheidungen und kein unabhängiges registriertes Paar. Zwölf
Vorgaben bleiben offen.

Die Herkunft und Vollständigkeit der externen Marktfolge, der
Ausstiegssignale und der Schutzantworten bleiben beim Beleglieferanten.
Der Vergleich ist eine nachträgliche Diagnose im Speicher. Die
I34-Quittung bleibt ohne Trainingsrecht. Keine Schreibvorgänge im
Testjournal oder Modellstore, kein automatisches Apply und kein Beleg
eines unabhängigen wirtschaftlichen Vorteils im Betrieb.
