---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_REOPENING_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 10 · Wann lohnt die sofortige Gegenposition?

Die ursprüngliche Paper-Regel schloss nach einem bestätigten L10-Wechsel
die alte Position und eröffnete die Gegenposition. Die 57 historischen
Buchungen belegen die Ausführung. In keinem der zugeordneten Fälle ist ein
eigener wirtschaftlicher Vorteil des Neuöffnens vorab belegt.

**Hypothese des Selbstlernens.** Bei identischem zulässigem Ausstieg
verbessert eine vor der simulierten Ausführung festgehaltene Schätzung des
zusätzlichen Nettobeitrags die Wahl zwischen sofortigem Neuöffnen und
Geschlossenbleiben gegenüber dem bisherigen sofortigen Drehen.

## Vom Original zum Auftrag

1. Der [Archivleser](../../../scripts/ops/prepare_double_play_reopening_v1.py)
   prüft die vorab bekannte SHA-256 von 09 und die darin gebundenen
   Fassungen von 07 und 08. Er rekonstruiert die Lernweg-B-Projektion über
   den [bestehenden Leser](../../../scripts/ops/compare_slot_signal_horizon_v1.py).
   Sitzung, Laufrevision, Instrument, Kurswährung, alte Episode, DDO,
   Buchung, Folgeepisode und Gebühren müssen zusammenpassen. Die Einzelprüfung
   betrifft abgeschlossene Paper-Archive. Shadow, Erstpositionen, bloße
   Halteentscheidungen und abgewiesene Pakete sind keine gebuchten Wechsel.
2. Die ursprüngliche Gegenbewegung und Distanz erklären den Ausstiegsimpuls.
   Bei späterem Mark prüft die vorhandene
   [L8–L10-Regel](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_switch_review_v1.py)
   das Ausführungspaket erneut. Ein Widerspruch zum Archiv sperrt den Auftrag.
   Ein Veto erhält die Entscheidung als historischen Befund und beendet den
   gemeinsamen Verlauf dieser Sitzung. Nachfolger hängen von der damit
   fraglichen neuen Position ab. Sie bleiben bis zur eigenen Simulation
   ausgeschlossen. Ein gemeinsamer Ausstieg belegt allein die geprüfte
   Ausstiegsbedingung unter historischem Bestand. Die Freigabe der alten
   Ersteröffnung unter heutigen Regeln bleibt offen.
3. Der [OPT-Auftrag](../../../src/experiments/double_play_reopening_v1.py)
   bindet Frage, Ausgangsfälle und Kostenquellen. OPT validiert genau eine
   Achse `immediate_reopen`. Ausgangsregel ist sofortiges Drehen. Die einzige
   Variante öffnet bei positiver geschätzter Nettodifferenz erneut. Bei
   Gleichstand oder Nachteil schließt sie nur. Null ist der Gleichstand der
   Alternativen in der jeweiligen Kurswährung. Ohne Schätzung bleibt die
   Wahl offen. Kein Ersatzwert. Schutz, Scope, MA-Forschung, Menge, Budget,
   Kostenregeln und Instrument bleiben gleich.
4. Der Auftrag enthält einen typisierten GVEF-Vergleich für
   `optimization_universe_evaluator_v1`. Dessen Vertrag
   `OPT_PARAMETER_AND_NO_APPLY` prüft Parameter und Ausschluss einer
   Anwendung. Die wirtschaftliche Bewertung bleibt offen. Der vorgesehene
   Rückweg führt zum Selbstlernen. Der Auftrag startet keine Optimierung und schreibt weder in
   den Lern- oder Versuchsspeicher noch in das GVEF-Archiv.
   [Tests](../../../tests/ops/test_double_play_reopening_v1.py) übergeben
   die Vergleichsdaten im Testkontext an den vorhandenen Prüfer.

## Uhren, Mengen und Zahlungsströme

Die Einheit der Menge ist der native Kontrakt mit Vorzeichen. Der Faktor
stammt aus dem linearen Kontraktprofil (UP 10, BTW 1). Die Buchseite und
die je Stufe benötigte Menge ergeben den Umsatz. Die Paper-Gebühr von
0,0005 pro Ausführung stammt aus dem archivierten Modell. Die Ausführung
enthält bereits die Preiswirkung der Buchstufen. Die Prüfung verwendet
keine zusätzliche Slippage-Pauschale. Die Funding-Fälligkeit bleibt gebunden.
Die beiden Beträge am Start sind Zahlungsströme und kein Ergebnis.

| Größe | Bedeutung und Herkunft |
|---|---|
| CM und D | Gegenbewegung und Distanz am Originalimpuls in Preiseinheiten. Bei einem späteren Paket bleibt dessen neuer Prüfwert getrennt. |
| Spread | Beste Verkaufsforderung minus bestes Kaufgebot, geteilt durch den Markpreis des Pakets, mal 10.000 für Basispunkte. |
| S | Nur Schließen mit der negierten alten Menge. |
| U | Umkehr mit Zielmenge minus Altmenge, danach Abrechnung der neuen Menge am gemeinsamen Endbuch. |
| H und G | Halten bis zum Endbuch und separat der gebuchte Verlauf bis dorthin. |
| Forschungsziel | U − S nach Kosten. S − H prüft den Ausstieg separat. U − G kontrolliert die Abweichung vom gebuchten Verlauf. Beträge in USDT und USD getrennt halten. |

Für den späteren Vergleich gilt die Reihenfolge letzte bekannte
Trainingsmessung < Paketkenntnis ≤ Prognosefixierung < simulierte
Ausführung. Die Fallprüfung bindet die Obergrenze an den ursprünglichen
Fill. Weder dessen Zeitpunkt noch die spätere Messung oder die gesamte
Archivkennung gehen als Merkmale in das Paket ein. Eine Prognose am
Erstimpuls benötigt eine eigene Frage. Der vorliegende Auftrag erzeugt
keine nachträglich als zeitgenössisch ausgegebene Prognose.

## Reproduktion auf dem historischen Entwicklungsbestand

Ausgangsstand `81c249f14`. Mit den drei externen, komprimierten
Einzelbelegen in der Reihenfolge 07, 08, 09 ausführen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_reopening_v1 \
  "$STEP07" "$STEP08" "$STEP09" \
  --sha256 7437e043ebae1eb333f7bf07de55e7ddc1d3673a10c611d55cef0bd05611047f
```

Die Ausgabe geht ausschließlich an den Standardausgang. Mit
`--verify` und dem Pfad zu einem solchen JSON rekonstruiert der Leser
die Eingaben erneut und prüft den gesamten Auftrag einschließlich der
GVEF-Spur. Auch eine neu berechnete Prüfsumme über einem manipulierten
Auftrag reicht nicht.

| Sitzung | Punkte | Wechsel | Gemeinsamer Ausstieg | Veto | Abhängige Folgefälle |
|---|---:|---:|---:|---:|---:|
| UP · Paper 2 | 241 | 10 | 6 | 1 | 3 |
| BTW · Paper 5 | 4.031 | 47 | 47 | 0 | 0 |

49 Buchungen nutzten das ursprüngliche Paket. Von acht späteren Paketen
bestätigten sich sieben. Bei UP Nr. 7 lag die Gegenbewegung mit rund
0,0002000 unter der neuen Distanz von rund 0,0002244. Nr. 8 bis 10 bleiben
im Original erhalten. Keine der Fallzahlen und kein Preiswert ist eine
Zulassungsschwelle. Die frühere
[Haltedauerdiagnose](SLOT_SIGNAL_HORIZON_RESULTS_V1.md) behält ihren
damaligen historischen Nenner. Die 53 Fälle sind weder unabhängige
Erfolgstests noch 53 neue Handelsfreigaben.

Die Kennungen hier dienen der Herkunft und Rücklesung. Schritt 11 muss
die vollständige Versuchsidentität, Messzeiten, unabhängigen Zeiträume,
Unsicherheit und Urteilskriterien festlegen. Registrierung und
Fehlergedächtnis gehören zu Schritt 12. Erst danach folgen Messung,
Prognoseprüfung und eigene Kontoverläufe.
