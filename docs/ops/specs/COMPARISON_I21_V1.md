---
docs_token: DOCS_TOKEN_COMPARISON_I21_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I21 · Wann dürfen zwei Experimente verglichen werden?

**UP scheitert an der fehlenden Laufzeit des Kontrollpfads. Bei BTW stimmen
alle elf Vergleichsmerkmale überein. Für eine Rangfolge fehlt bei beiden
Sitzungen die unabhängige Bestätigung.** Keine Entscheidung wurde ersetzt.

## Auftrag und Herkunft

Die Zuordnung folgt nach [I20](ROBUSTNESS_I20_V1.md) auf `b78a78e26`
der Phase 5 des [Originalplans](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
ab Zeile 675 und dem [SL05-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL05-CANONICAL_COMPARISON_SSOT_V1.original.txt).
Die Nummer I21 steht im ursprünglichen Plan nicht fest. Die systemweite
[I15-Frage 2670](../../../src/experiments/double_play_acceptance_v1.py)
bleibt offen. Die Belege hier betreffen den zentralen Offline-Vergleich,
seine untersuchten Aufrufer und zwei historische Paper-Sitzungen.

Der übernommene Quellstand `9397d04a3` verglich UTC-Zeitangaben als Text
und prüfte beim Lesen die äußere Integrität und abgeleitete Kennung.
Das Einzelurteil blieb dabei ungeprüft. Der dortige Folgeschritt konnte
trotz abgelehnter Rangfolge einen Kandidaten bevorzugen. `ab25a5a8b`
erweiterte den Instrumentpfad für lange Kontraktkennungen. `6f6ff7bf6`
ergänzte die Prüfung der Betriebsrechte. Das sind nachweisbare Revisionen.
Ein früherer Entstehungszeitpunkt der Fehler wurde nicht ermittelt.

## Eingänge und Prüfung jedes Merkmals

Die ersten sieben Werte entstammen der [Versuchsidentität](../../../src/experiments/canonical_experiment_identity_v1.py).
Die [Messung](../../../src/experiments/canonical_native_research_measurements_v1.py)
liefert für die native Untersuchung die folgenden Bindungen. Andere
Erzeuger müssen die Herkunft ihrer Digests eigenständig nachweisen.

| Merkmal | Was im nativen Pfad verglichen wird | Grenze |
|---|---|---|
| Datensatz | Hash der serialisierten Balken einschließlich Index | Gleiche Bytes belegen keine externe Datenqualität. |
| Aufteilung | Verfahren, Grenzen und Umfang der Teilreihen | Eine bereits betrachtete Reihe bleibt betrachtet. |
| Gebühr | Modellversion, Maker und Taker in Basispunkten | Keine Bestätigung einer realen Abbuchung. |
| Slippage | Ein- und Ausstieg in Basispunkten, Spread und Ausführungsmodell | Kein Nachweis einer Börsenausführung. |
| Funding | Quelle der Rate, Anwendungsvorschrift und Konfiguration | Keine bestätigte Kontowirkung. |
| Risiko | Risikokonfiguration und Offline-Positionsgrößenregel | Kein neues Risikolimit. |
| Portfoliogrenzen | Instrument, Startkapital und gegebenenfalls Zulassungsmodus | Einzelinstrumente ersetzen kein gemeinsames Konto. |
| Robustheitsfassung | Vom Erzeuger angegebene SL04-Version | Die Versionsangabe allein beweist weder identische interne Berechnung noch PASS. |
| Metrikdefinition | Explizite Kennung und im nativen Pfad zusätzlich die Sharpe-Konvention | Ein frei gelieferter Score hat keine unabhängige Messgarantie. |
| Zeitraum | Gültige UTC-Kalenderwerte, Start strikt vor Ende, Auflösung bis Nanosekunden | Ein fehlender Endpunkt sperrt den Vergleich. |
| Marktuniversum | Sortierte eindeutige Instrumentkennungen mit vollständiger Laufzeitkennung | Ein anderes Fälligkeitsdatum bleibt ein anderes Instrument. |

Die sechs nativen Modell- und Aufteilungsdigests enthalten auch den
Dateihash des Messmoduls. Seine Änderung kann deshalb neue Versuchskennungen
erzeugen, obwohl die Zahlenwerte der Konfiguration gleich bleiben.
Alte Kennungen und gespeicherte Messungen wurden nicht umgeschrieben.

## Vom Vergleich zur tatsächlichen Verwendung

1. Der [Vergleich](../../../src/experiments/canonical_comparison_ssot_v1.py)
   bindet beide Versuchskennungen an die Identitätsdigests. Für jeden
   Unterschied ist eine explizite, versionierte Regel genau dieses
   Wertepaares nötig. Die Regel gilt in beiden Richtungen. Der Inhalt
   des Vertrags geht in die Vergleichskennung ein. Fehlende Werte lassen
   sich durch keine Regel heilen.
2. Neue Belege enthalten die Eingaben. Beim Lesen werden Identitäten,
   elf Einzelurteile, Referenzen, Gründe und Gesamturteil nachgerechnet.
   Die Gegenprobe auf I20 konnte bei unterschiedlichen Gebühren das
   Gesamturteil nach Neuberechnung beider Prüfsummen auf vergleichbar
   setzen. I21 weist auch einen angeglichenen Ergebniswert zurück, wenn
   die gespeicherten Eingaben widersprechen. Eine vollständig ersetzte,
   intern konsistente Quelle erfordert weiterhin einen externen Anker.
3. Die Rangfolge setzt die Vergleichbarkeit aller Paare der angefragten
   Gruppe voraus. Höhere explizite Scores stehen vorn. Die Versuchskennung
   ordnet Gleichstände deterministisch. Aus der Reihenfolge gleich hoher
   Scores folgt keine fachliche Überlegenheit. Die Leseprüfung wiederholt
   alle Paarprüfungen und die Sortierung.
4. Der [erste Verbraucher](../../../src/experiments/canonical_champion_challenger_v1.py)
   sondert direkt unvereinbare Kandidaten aus. Sind A und B jeweils mit
   dem Champion kompatibel, untereinander jedoch unvereinbar, wird die
   gemeinsame Rangfolge verworfen. Früher folgte trotzdem eine positive
   Empfehlung für den höheren Score. Jetzt bleibt die Rangliste leer und
   das Gesamturteil lautet REJECTED_COMPARABILITY. Im Test bleiben alle
   sechs Eingabereihenfolgen ohne Rang. Ein anderer, direkt abgewiesener
   Kandidat sperrt keine in sich vergleichbare Restgruppe.
5. Der [Forschungslauf](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
   prüft Vergleich und Bewertung vor dem ersten Versuchseintrag.
   Ungültige Eingaben hinterlassen so keinen Versuch. Ein gültiger,
   fachlich abgelehnter Vergleich erzeugt einen gebundenen SL03-Fehler.
   Ein neu geöffneter Fehlerspeicher lieferte dafür genau die erwartete
   Versuchskennung. Beim Lesen müssen beide Berichte, Rollen, Schritte,
   Empfehlungswert, Fehlerliste und gespeicherter Versuch zusammenpassen.
6. Für den nativen Score zählt die vollständige Eigenkapitalreihe vor
   Funding. Startkapital und erster Mark haben dieselbe Uhr. Die folgenden
   Werte müssen positiv, endlich und zeitlich geordnet sein. Der Score ist
   der Mittelwert der einfachen Renditen geteilt durch ihre
   Stichprobenstandardabweichung ohne Annualisierung. Bei konstanter Reihe
   gilt die bestehende Nullkonvention. Der Anbieter prüft den Champion vor
   der Messung. Das [Archiv](../../../src/experiments/canonical_native_research_session_v1.py)
   prüft den Kandidaten erneut gegen Versuchsmetriken und Bewertungsbericht.
   Die Gegenprobe veränderte Champion-Score und Metrik gemeinsam auf 999
   und berechnete die Prüfsumme neu. Die unveränderte Kurve widerlegte
   den Wert vor dem nächsten Versuch.
7. Die [Meta-Übergabe](../../../src/experiments/canonical_research_result_to_meta_input_v1.py)
   gleicht den ausgewählten Kandidaten mit dem Suchergebnis ab.
   [Meta-Lernen](../../../src/experiments/canonical_meta_learning_v1.py)
   prüft jedes neue Gruppenmitglied gegen alle bisherigen Mitglieder.
   Der [Portfoliopfad](../../../src/experiments/canonical_portfolio_learning_v1.py)
   fordert alle Mitgliedspaare und ihre gemessenen Zusammenhänge.
   Das [Messpanel](../../../src/experiments/scheduled_research_evaluation_v1.py)
   benötigt zusätzlich deckungsgleiche Testuhren. Eine rechnerische
   Präferenz kann offene Robustheitsprüfungen nicht aufheben.

## Historische Gegenprobe und Grenzen

Der [Archivprüfer](../../../scripts/ops/verify_double_play_comparison_i21_v1.py)
rekonstruiert den I10-Pfad samt Bewertung und vergleicht die neuen
Paarbelege mit den gebundenen Originalen aus Schritt 15 bis 17. Für das
historische Protokoll bleibt die alte Darstellung reproduzierbar.
Alte Zusammenfassungen ohne Eingaben erlauben intern die Kontrolle der
ausgewiesenen Werte. Erst die unabhängige Rekonstruktion aus den vier
ursprünglichen Pfaden prüft hier auch deren Herkunft.

| Sitzung | Identisch | Fehlend | Urteil |
|---|---:|---:|---|
| UP-USDT-SWAP | 10 | 1 | REJECTED_COMPARABILITY |
| BTW-USD_UM_XPERP-311024 | 11 | 0 | INSUFFICIENT_EVIDENCE |

In beiden Sitzungen fehlen vollständige Robustheit, passende Zufallskontrolle,
ungesehener Prüfzeitraum, unabhängiger Sperrabstand und kalibrierte Abnahme.
Die I19-Kontrolle reproduzierte alle 57 Fälle mit vier Varianten und der
[bisherigen Prüfsumme](FAILURE_MEMORY_I19_V1.md). Es gab keine neue
unabhängige Messung, Rangfolge der Paper-Konten oder produktive Übernahme.

```sh
./scripts/pt -B -m scripts.ops.verify_double_play_comparison_i21_v1 "$ARCHIV"
./scripts/pt -B -m pytest -q tests/experiments/test_comparison_i21_v1.py
```

Der lokale Inhaltsdigest des I21-Berichts einschließlich Quellabweichungen
lautet `008d1c3764a080025cbe37b7c85d7783cc775c6a510f134636fca071cdc1d371`.

Die [86 Gegenproben](../../../tests/experiments/test_comparison_i21_v1.py)
ergänzen die bestehenden Verträge. Die [Berechtigungsprüfung](../../../tests/experiments/test_offline_learning_permissions_v1.py)
verwendet für den Champion-Bericht jetzt dessen eigene Kennungsformel.
Die frühere Hilfsfunktion ersetzte dessen Kennung durch eine aus der
Marktphasenbewertung. Alle elf negativen Rechteprüfungen bleiben aktiv.

Wie auf [I20](ROBUSTNESS_I20_V1.md) scheitern 28 Fälle am Ausschluss
von Testdaten aus dem Lernen und ein weiterer am älteren Master-V2-Vergleich.
Die drei lokalen Siegel prüfen Dateiintegrität. Gegen die geschützte Basis
bleiben die sechs geänderten Module und das Lernmanifest gesperrt.
