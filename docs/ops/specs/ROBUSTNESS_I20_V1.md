---
docs_token: DOCS_TOKEN_ROBUSTNESS_I20_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I20 · Welche Robustheitsurteile tragen die Messungen?

**Die vier historischen Paper-Pfade erlauben weiterhin keine Rangfolge.**
Bei identischen Beobachtungen verlieren 20 von 80 Einzelprüfungen ihr
früheres positives Urteil. Die Ursache liegt in der Auswertung. Es gab
keine neuen Handelsentscheidungen.

## Ausgangspunkt und Quellen

Basis ist der Merge [#7727](https://github.com/rauterfrank-ui/Peak_Trade/pull/7727)
auf `16c39f55c` vom 17.12.2026. Sein Dateibaum stimmt mit `704bbdc4b`
überein. Das [Fehlergedächtnis aus I19](FAILURE_MEMORY_I19_V1.md) bindet
seit `489b8d80b` eine Ablehnung an das gespeicherte Experiment. I20 prüft,
ob die davor liegende Messung eine Ablehnung oder ein Bestehen begründet.

Die fachliche Reihenfolge ergibt sich aus
[Phase 4 des Masterplans](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
ab Zeile 596 und dem [ursprünglichen SL04-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL04-CANONICAL_ROBUSTNESS_SUITE_V1.original.txt).
Der übernommene Stand `9397d04a3` enthält den Katalog und die numerischen
Prüfregeln. Ihre ursprüngliche empirische Kalibrierung ist unbekannt.
[Schritt 16](DOUBLE_PLAY_ROBUSTNESS_V1.md) auf `d67355a6e` liefert die
Paper-Konten, [I10](DOUBLE_PLAY_ROBUSTNESS_REVIEW_I10_V1.md) auf
`24a68c7b1` die historische Einordnung. Die I15-Frage 2669 bleibt für
die systemweite Bewährung offen.

## Wie die Urteile weiterwirken

1. Im [synthetischen M4-Forschungspfad](../../../src/experiments/canonical_optimization_universe_experiment_plane_v1.py)
   erzeugte eine fehlende Eingabe seit dem übernommenen Stand eine
   Beispielreihe mit 32 Renditen, positiven Testwerten und einem
   vorgegebenen p-Wert. Dadurch konnte SL04 ohne Messung bestehen.
   Jetzt erhält SL04 eine leere Beobachtungsmenge und meldet BLOCKED.
   Suche und Prüfung verwenden denselben kanonischen Regeldigest.
   Eine abweichende Vorgabe scheitert vor der Suche. Eine abgeschlossene
   M4-Verarbeitung kann weiterhin einen Forschungsvorschlag liefern.
2. Die [SL04-Auswertung](../../../src/experiments/canonical_robustness_suite_v1.py)
   bindet die Berechnungsfassung `sl04.i20.v1` in die Prüfkennung ein.
   Beobachtungen und Regelinhalt bleiben im neuen Beleg. Beim Lesen
   berechnet der Prüfer die Ergebnisse aus den Eingaben einschließlich
   Seed und Absicht erneut. Identische serialisierte Eingaben können
   pro Prozess dieselbe nachgerechnete Prüfsumme verwenden. Ein geänderter
   Einzelwert mit neu berechneter äußerer Prüfsumme scheitert am Vergleich.
   Die Quellwahrheit einer vollständig ausgetauschten Eingabe erfordert
   weiterhin einen unabhängigen Anker beim Produzenten.
3. Der [M4-Rückgabebeleg](../../../src/experiments/canonical_optimization_experiment_evidence_v1.py)
   bindet den SL04-Inhalt an die Versuchsreihe, den Kandidaten und den
   Suchvorgang. Alle fünf Zeitprüfungen und das Gesamturteil erreichen
   den Leser. Die getrennte föderierte Projektion behält ihren Vertrag.
4. Der [Offline-Forschungslauf](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
   prüft die Eingaben vor dem ersten Versuchseintrag. Eine offene Prüfung
   führt bei sonst erfolgreichen Schritten zu LOOP_INCOMPLETE. Ein
   gemessener Verstoß hat Vorrang. Beim Lesen müssen Prüfschritt, Regel,
   Hypothesenfingerabdruck und gespeicherter Versuch zusammenpassen.
   Nur FAIL erzeugt einen SL03-Fehler. Bei einer Testfamilie mit sechs
   Versuchen, p = 0,01 und Alpha = 0,05 ergibt die Gegenprobe 0,06 und
   einen gespeicherten Überanpassungsbefund. Bei fünf bleibt die Prüfung
   genau an der Grenze bestanden. Diese Werte stammen aus dem Test.
5. Die [ergänzende Untersuchung](../../../src/experiments/scheduled_research_evaluation_v1.py)
   liest die vier Eigenkapitalreihen je MA-Versuch, prüft die gemeinsame
   Zeitabdeckung, die erste doppelte Uhr für Startgeld und ersten Mark,
   Positionsintervalle und die unannualisierten Sharpe-Werte. Die
   Gesamtrenditen und Teilmessungen müssen zum ursprünglichen Beleg passen.
   Die [Folgeentscheidung](../../../src/experiments/scheduled_research_decision_v1.py)
   unterscheidet Fehlersuche, fehlende Nachweise und Vergleichbarkeit.
   Ein relatives Challenger-Urteil kann eine offene Studie nicht freigeben.

## Alle zwanzig Prüfungen

Die Eingangsgrößen bleiben Beobachtungen ihrer jeweiligen Produzenten.
Bei direkt zugelieferten Zusammenfassungen lässt sich die Entstehung der
Kennzahlen allein aus dem SL04-Beleg nicht nachweisen.

| Nr. | Prüfung | Bedeutung und Grenze |
|---:|---|---|
| 1 | Training, Validierung, Abschlusstest | Beide späteren Sharpe-Werte werden gegen die positive Trainingsreferenz geprüft. Zu kleine Teile bleiben offen. Eine explizit leere Aufteilung verhindert automatisches Aufteilen bereits betrachteter Daten. |
| 2 | Walk-forward | Die [zeitliche Auswahl](../../../src/experiments/scheduled_learning_cycle_v1.py) nutzt ein früher abgeschlossenes Raster. Bei gelieferten Uhren muss die Auswahl strikt vor dem Test liegen. Getrennte Teststarts steigen. Die historische Rekonstruktion kontrolliert zusätzlich Überschneidungen und die gewählten Parameter. |
| 3 | Rollierender Test | Früher setzte die Rechnung die Trainingslänge auf Gesamtlänge minus ein Fenster. Jetzt laufen vollständige Fenster ab dem Trainingsanteil oder ab Beginn der separat ausgeführten Testreihe. Für eine Folge braucht es mehrere Fenster. Der bisherige Vergleich mit der Monte-Carlo-Untergrenze bleibt eine Diagnose. |
| 4 | Bereinigte Aufteilung | Geprüfte Trennung eigenständiger Läufe kann null entfernte Beobachtungen bedeuten. Sonst braucht es Angaben zu den entfernten Balken. |
| 5 | Sperrabstand | Die ergänzende MA-Prüfung lässt die ganze Validierungszeit zwischen den beiden betrachteten Läufen frei. Das belegt keine vorab registrierte Sperrfrist einer anderen Studie. |
| 6 | Monte Carlo | Der [Zufallsgenerator](../../../src/experiments/monte_carlo.py) zieht mit Zurücklegen. Bei 15 gleichen positiven Werten und einer Null blieben mit Seed 7 nur 14 von 16 Ziehungen auswertbar. Der frühere PASS ist jetzt BLOCKED. |
| 7 | Block-Bootstrap | Zusammenhängende Blöcke brauchen mehrere mögliche Startpunkte. Zu große Blöcke fallen im Prüfer nicht auf Einzelziehungen zurück. |
| 8 | Parameterempfindlichkeit | Eindeutige numerische Koordinaten, tatsächlich gemessener Mittelpunkt, Vorzeichenwechsel und größte relative Abweichung. 10 und 10,0 sind dieselbe Koordinate. Bei Null ist die relative Abweichung offen. |
| 9 | Gebühren | Eine zusätzliche beobachtete Gebühr bei gleichem Umsatz. Die relative Einbruchregel erfordert eine positive Ausgangs-Sharpe. |
| 10 | Slippage | Ein zusätzlicher ungünstiger Tick je Ausführung bei unveränderter Menge. |
| 11 | Funding | Ohne fällige Abrechnung fehlt die Wirkung auf das Konto. |
| 12 | Latenz | Eine spätere Quote belegt keinen vollständig verzögerten Kontoverlauf. |
| 13 | Spread | Beide Buchseiten werden um einen Tick verschlechtert. Die Diagnose enthält die Gebührenwirkung. |
| 14 | Liquidität | Beste Buchstufe entfernen und volle Ausführbarkeit erneut prüfen. Fehlende Tiefe lässt den Fall offen. |
| 15 | Crash | Alle drei [Szenarien](../../../src/experiments/stress_tests.py) müssen vorliegen. Einzelsturz, Volatilitätsschub und additive Lücke liefern jeweils einen Rückgang. Eine fehlende Messung zählt nicht als Nullverlust. |
| 16 | Datenlücke | Anteil zwischen null und eins. Die historische Fehlerzufuhr prüft, ob die Verarbeitung sperrt. |
| 17 | Fehlerhafter Tick | Nichtnegative ganze Zahl. Die absichtlich beschädigten Bücher wurden vor der Ausführung abgewiesen. |
| 18 | Regime | Anteile beruhen auf den Zuständen vor der Entscheidung einschließlich Flat. Eine einzige Gruppe genügt nicht zum Vergleich. |
| 19 | Risiko | Beide maximalen Rückgänge sind positive Verlustbeträge oder null. Ein einzelner Sprung belegt kein gemeinsames Portfolio. |
| 20 | Mehrfachtests | Bonferroni mit gültiger Familiengröße, p-Wert und Alpha. Die korrigierte Wahrscheinlichkeit ist auf eins begrenzt. Die Vollständigkeit der Suchfamilie muss separat belegt werden. |

Zusätzlich sperrt der Katalog die Aufwertung durch eine Einzelkennzahl.
Die 14 Dimensionen umfassen Sharpe, Sortino, maximalen Rückgang,
Profitfaktor, Umsatz, Gebührenanteil, Slippage- und Fundingempfindlichkeit,
Extremrisiko, Exposition, Parameter- und Teststabilität, Regimekonzentration
und Stichprobengröße. Fehlende Dimensionen verhindern ein Gesamt-PASS.
Für Deflated und Probabilistic Sharpe fehlen belastbare Stichproben und
Verteilungsannahmen. PBO und CPCV benötigen trennbare Versuchsblöcke.
White Reality Check und SPA benötigen gemeinsame Verlustdifferenzen der
Suchfamilie. Alle sechs bleiben ausdrücklich zurückgestellt.

## Wiederholung am Paper-Archiv

Der [I20-Prüfer](../../../scripts/ops/verify_double_play_robustness_i20_v1.py)
rekonstruiert zunächst die alten Pfade, den Vergleich und die GVEF-Urteile
mit dem I10-Leser. Die [historische Auswertung](../../../src/experiments/double_play_robustness_v1.py)
erhält ausschließlich für das gebundene Protokoll die frühere
Berechnung. Sie kann nur fehlgeschlagene Diagnosen liefern. Anschließend
prüft I20 dieselben Beobachtungen mit unveränderten numerischen Regeln.
Ergebnis je Konto und Prüfung steht in der JSON-Ausgabe. Es erfolgt keine
Übernahme in Lern- oder Fehlerspeicher.

| Hauptprüfungen | Vorher | I20 |
|---|---:|---:|
| Diagnostisch bestanden | 38 | 18 |
| Fehlender Nachweis | 31 | 31 |
| Verhältnis oder Zeitreihe nicht auswertbar | 0 | 20 |
| Absichtlich beschädigte Eingaben abgewiesen | 8 | 8 |
| Regimestress gescheitert | 3 | 3 |
| Gesamt | 80 | 80 |

Alle vier Ausgangs-Sharpe-Werte waren negativ. Bei Gebühren, Slippage,
Spread und Liquidität entfällt daher je viermal ein positives Urteil.
Weitere vier entfallen wegen fehlender rollierender Testreihen. Beide
Sitzungen liefern null zulässige Walk-forward-Fenster. Die elf rohen
FAIL enthalten acht abgewehrte Fehleingaben. In beiden UP-Pfaden liegt
Bull unter der historischen Grenze. Bei BTW betrifft das im Kandidaten
Bear und Bull. Die BTW-Kontrolle erfüllt diesen Einzeltest. UP bleibt
wegen des Vetos unvergleichbar, BTW ohne unabhängige Bestätigung.

```sh
./scripts/pt -B -m scripts.ops.verify_double_play_robustness_i20_v1 "$ARCHIV"
./scripts/pt -B -m pytest -q tests/experiments/test_robustness_i20_v1.py
```

Der lokale Inhaltsdigest des Prüfberichts lautet
`1a045152c009c3ca7898f99d7497c8c8ae2c2b0abd842b7ed2f85bf7b7c5d7db`.
Er bindet auch die ermittelten Unterschiede der Quellfassungen.
Die [Gegenproben](../../../tests/experiments/test_robustness_i20_v1.py)
prüfen unter anderem jede Katalogzeile und jede Dimension mit erneut
berechneter äußerer Prüfsumme. Ältere Belege ohne Eingaben können keine
neue erfolgreiche Prüfung oder neue Fehlerprojektion begründen. Historische
M4-Rückgaben können deshalb an neuen Prüfungen scheitern. Ein historischer
BLOCKED-Beleg mit gültiger Zusammenfassung und leerer Fehlerliste bleibt
lesbar. Der Fehlerprojektor liefert dafür eine leere Folge. Die
Originaldaten bleiben unverändert. Der [I19-Prüfer](../../../scripts/ops/verify_double_play_failures_i19_v1.py)
reproduzierte für alle 57 Anfragen in vier Varianten den archivierten
Inhaltsdigest `03696634f2da10e232bd97a74ce847af73e39bcaf71ecd65546fd71ef72d6b73`.
Keine der 228 Berechnungen änderte die damalige Kandidatenauswahl.

## Grenzen der Verifikation

Die [nativen Messungen](../../../tests/experiments/test_canonical_native_research_measurements_v1.py)
und die [Kandidatenausführung](../../../tests/experiments/test_canonical_search_candidate_research_execution_v1.py)
enthalten zusammen 28 hier weiterhin gescheiterte Fälle. Bereits auf
`16c39f55c` greift dort `TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING`.
Der Ausschluss von Testdaten bleibt bestehen. Ein weiterer auf dieser
Basis reproduzierter Fall mit veränderten Experimentmetriken erreicht
jetzt die vorgesehene Validierung des Forschungslaufs.

Die [Master-V2-Vergleichsprüfung](../../../tests/ops/test_current_law_impact_map_v1.py)
scheitert ebenfalls schon auf der Basis. Gegenüber ihrer Referenz
`b2b590de6` enthält `durable_state_v1.py` zehn zusätzliche Zeilen
aus `a1c801252`. Der Dateiinhalt ist gegenüber dem Merge unverändert.
Der Atlas prüft hier die Entwicklungsbindung. Die separate Prüfung des
unveränderten Freeze-Baums setzt den Stand `160db0e90` voraus.

Gegenüber dem Merge markiert die Schutzprüfung die sechs geänderten
Forschungsmodule und das Manifest für die Betriebsgrenzen. Die lokalen
Prüfsummen beschreiben den Entwicklungsstand. Die Sperre der Basis
bleibt wirksam. Die archivierten Prüfungen liefern weder eine Freigabe
für den Betrieb noch eine Aussage über künftigen Ertrag.
