# Automatische Offline-Forschung für vier geplante Testsitzungen

Der [Forschungsprozess](../../../scripts/ops/scheduled_learning_research_v1.py) verarbeitet zugelassene Fälle aus der [Lernaufnahme](ADMIT_SCHEDULED_LEARNING_V1.md). Seine Ausgabe ist ein geprüfter Forschungsbeleg je Messfall. Die Ausführungsberechtigung bleibt NONE.

## Betriebsweg

Nach der Integration laufen Empfänger, Lernaufnahme und Forschungsprozess aus demselben sauberen, freigegebenen Checkout in getrennten Prozessen. Der folgende Aufruf ist für den zusätzlichen Dienst bestimmt. Die normale Lernaufnahme bleibt parallel aktiv, damit eine rechenintensive Auswertung die zeitkritische Shadow-Aufnahme nicht verzögert.

```bash
./scripts/pt -B -m scripts.ops.admit_scheduled_learning_v1 --approved-sha "$SHA" --research --serve
```

Ohne Dauerbetrieb erfolgt eine Abfrage. Zwischen den Abfragen liegen 60 Sekunden. Der Prozess verwendet das lokale Auftragsjournal und die lesende GitHub-Verbindung. Er prüft Revision, Pause und Empfängerstatus vor der Verarbeitung und erneut nach der öffentlichen Marktaufnahme. Eine Pause verhindert die nächste Verarbeitung am Prüfpunkt. Eine laufende native Berechnung hat keinen sofortigen Abbruch über diese Datei. Der Prozess startet keine Testsitzungen, erteilt keine Permits und schreibt keine Handelsparameter.

## Vom Zeitplan bis zur Forschungsfrage

1. Der erfolgreiche GitHub-Zeitplanlauf liefert die Identität für den [Empfänger](SCHEDULED_TEST_SLOTS_V1.md). Die ausgewählten Paper- und Shadow-Starter erhalten ihre Instrumente aus N5. Slot 3 verwendet die gerankte Demo-Auswahl und liefert ausschließlich technische Diagnosen. Die 3.600 Sekunden Startfrist, die 7.200 Sekunden Sitzung und die fachlichen Messhorizonte bleiben voneinander getrennt.
2. Die [Vorprüfung](PREPARE_SCHEDULED_LEARNING_V1.md) bindet Run, Sitzung, Lane, Instrument, ursprüngliche Entscheidung und bestätigte Rückkehr. Nur vorhandene Abschlüsse der Lernaufnahme kommen infrage. Die Originalübergabe wird nochmals aus ihren Quellen geprüft. Ihre vollständige Übereinstimmung mit dem gespeicherten Abschluss ist erforderlich. Ein kopierter Export, ein manuelles Archiv oder ein Testnet-Ergebnis reicht nicht aus.
3. Shadow 1 und 4 binden den logarithmischen Return aus zwei vollständigen Mark-Stundenkerzen an die erste Entscheidung. Paper 2 und 5 binden den simulierten Netto-PnL einschließlich seiner Quotewährung an die geschlossene Episode. Ein fehlender Fill, eine offene Folgeposition oder ein unvollständiges Fenster erzeugen keinen Forschungsauftrag. Ein Slotwechsel oder eine Wiederholung vermischt keine Fälle.
4. Der Inhaltsdigest des Lernexports bindet den Forschungsauftrag und die Abstammung der Experimentidentität. Das Instrument bestimmt die Marktdaten. Der gemessene Slotwert bleibt als Originalbeleg erhalten. Er ist weder die Zielfunktion des Backtests noch eine Abweichung eines später erzeugten Kandidaten. Der Prozess interpretiert das Vorzeichen eines Returns oder PnL nicht als Anweisung zur Parameteränderung.

## Lernweg A · Von der ursprünglichen Entscheidung bis zum Befund

Der [Core-Auswerter](../../../src/experiments/scheduled_core_learning_v1.py) setzt die Beobachtung aus §§ 4.1 und 13 des [Learning Master](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) vor die historische MA-Suche. Die Zulassung prüft erneut die Originalübergabe. Erst dann liest die Forschung die Entscheidungsdaten. Eine fehlende Marktserie für den MA-Versuch lässt den bereits geschriebenen Befund erhalten. Ein defekter Befund verhindert die Fortsetzung.

| Schritt | Verwendbare Aussage | Grenze |
| --- | --- | --- |
| Shadow 1 und 4 | Zum damaligen Double-Play-Aufruf gehörende Bewertung, Richtung, Survival, Suitability, Komposition und Policy-Ergebnis, soweit vorhanden | Aus einer ausgewählten Seite oder einem Auftrag lässt sich der damalige Bull-/Bear-Status nicht ableiten. |
| Paper 2 und 5 | Ursprünglicher Entscheidungsrahmen beim Einstieg und gebuchte Ergebnisse der geschlossenen Episode | Der Cursor nach der Entscheidung ist kein vollständiger Zustand vor dem Einstieg. Der Zeitpunkt der Umkehr ist von der Strategie abhängig. |
| SL01 und SL02 | Eigene Experimentkennung für den konkreten Fall, gespeicherter Originalbeleg, getrennte Entscheidungs-, Mess-, Kenntnis- und Speicherzeiten | Der frühere MA-Tag stellt keine spätere Bestätigung dieser Entscheidung dar. |
| SL08 | Einzelbefund zur Prognose und acht getrennte Stufen mit Originalbeleg, Verweis oder expliziter Lücke | Der Einzelbefund ist ein Eingang für die [Regimebewertung](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL08-CANONICAL_REGIME_AWARE_EVALUATION_V1.original.txt). Eine vollständige Regimebewertung erfordert weitere Messungen. |

### Richtung und Kosten

Genau eine bestätigte Richtungsbewertung erlaubt eine Prognose. Die Shadow-Referenz ist das Vorzeichen des späteren O4-Logreturns der zwei finalen Mark-Stundenkerzen. Bei unverändertem Markpreis oder fehlender eindeutiger Bestätigung gibt es keinen Treffer und keinen Fehler für die Statistik. Die Ergebnisprüfung bezieht sich ausschließlich auf diese Prognose und diesen Horizont. Eine Abweichung beweist weder einen Fehlentscheid des gesamten Systems noch einen zu frühen oder zu späten Wechsel.

Paper liest den realisierten simulierten PnL, addiert das gebuchte Funding mit Vorzeichen und zieht Gebühren einmal ab. Slippage steckt bereits in den Fillpreisen. Nur wenn das Ergebnis bei denselben Fills und demselben Funding vor Gebühren positiv war und nach Gebühren höchstens null beträgt, benennt die Auswertung den rechnerischen Kosteneffekt auf dieser Stufe. Die Prüfung gibt kein Urteil über den hypothetischen Handel ohne Gebühren ab. Paper-PnL liefert kein unabhängiges Richtungslabel.

### Kaltstart und Wiederholung

Bei der ersten auswertbaren Shadow-Entscheidung ist die Zahl vergleichbarer Vorgänger null und die Trefferquote offen. Für die spätere beschreibende Statistik gelten derselbe Slot, dieselbe Ausführungsart, beide Instrumentkennungen, Revision, Quell- und Konfigurationsbindung, Zielhorizont und bestätigte Richtung. Eine andere Sitzung, Originalentscheidung, Messquelle und Lernkennung sind erforderlich. Nur vor der neuen Entscheidung bereits bekannte und gespeicherte Fälle zählen. Beim erneuten Öffnen gilt die gespeicherte Gruppe. Nachträge verändern die früheren Vergleichsgruppen nicht. Ein Austausch eines gebundenen Vorgängers sperrt das Rücklesen.

Ein Wechsel der Git-Revision schließt damit auch nach reinen Dokumentänderungen frühere Fälle vom Vergleich aus. Der Konfigurationsbezug folgt dem vom Entscheidungsproduzenten gelieferten Digest. Das ist keine Zertifizierung sämtlicher externer Dienstparameter. Die Historie dient zur Beschreibung der bisherigen Prognosegüte. Sie setzt keine Schwellen, startet keinen Suchlauf und ändert weder die Handelslogik noch den MA-Suchraum. Die bestehenden Paper-, Shadow- und Funding-Einstellungen, B, der unabhängige ETH-Tageslauf und Testnet bleiben getrennt.

### Rücklesen und Freigabegrenze

Im Ordner `research&#47;core` enthält `observation.json` den Quellbeleg, ein Unterordner mit der Experimentkennung den kanonischen SL02-Eintrag und `intake.json` den zugehörigen Befund. Auftrag und Abschluss binden denselben Digest des Befunds. Der Kettenprüfer liest diesen erneut, prüft die Originalzuordnung und rechnet den Befund nach. Die Herkunftsfelder der bisherigen Prüfer bleiben gleich. Altketten ohne Core-Auswertung erhalten rückwirkend keine Bewertung.

`INSUFFICIENT_EVIDENCE` und `HOLD` gelten für die weitergehende Bewertung des ursprünglichen Kerns. Die zehn Regimefamilien mit vollständigen Messreihen, eine unabhängige Zeitreferenz, ursächliche Vergleichsversuche und die robuste Überlegenheit einer Änderung sind aus diesem Einzelbeleg nicht ableitbar. Eine verifizierte mechanische MA-Kette hebt diese Grenze nicht auf. Die [Offline-Prüfungen](../../../tests/ops/test_scheduled_core_learning_v1.py) umfassen echte Producer-Aufrufe mit kontrollierten Eingaben, beide simulierten Paper-Archive, spätere Kenntnis, Austausch, Kaltstart und Ausfall der MA-Daten.

## Marktfenster und Vergleichsbasis

Die Stichprobe ist der volle UTC-Tag unmittelbar vor dem Datum der ursprünglichen GitHub-Erstellung. Der Prozess verwendet das gebundene lineare Instrument, dessen ursprünglichen Index und die vier öffentlichen Serien OHLCV, Mark, Index und Funding. Der Abruf speichert Seiten, Anfrageparameter und Inhaltsprüfsummen. Er verlangt 1.440 eindeutige finale Minuten je Kerzenserie, Funding zum Tagesbeginn und die bestehenden Prüfungen der wirtschaftlichen Datenaufbereitung. Fehlende oder nicht unterstützte Instrumente bleiben gesperrt. BTC folgt der gemeinsamen Vorauswahl. Der Scheduler darf einen linearen BTC-Kontrakt nur mit der erneut geprüften Originalzulassung verarbeiten. Die Kennung der Forschungszulassung bindet den vollständigen Kontrakt an den Lernexport. Jede Messung und ihr Wiederlesen erfordern denselben Fall. Ein anderer Verfall, ein anderer Lernexport oder eine kopierte Kennung genügen nicht. Der generische Forschungsweg, XBT, historische Ausschlüsse und die separate Testnet-Zulassung bleiben unverändert. Auch datierte Kontrakte benötigen die geforderte Funding-Historie. Es gibt keinen festen Ersatzmarkt.

Die Zeitstempel der Marktdaten beziehen sich auf das Kerzenende. Die archivierten Rohseiten behalten den Eröffnungszeitpunkt. Die Kenntniszeit der neu geholten Stichprobe folgt der Lernaufnahme. Der [Forschungsvertrag](../specs/OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md) verwendet geordnete Planzeiten für das deterministische Replay. Die tatsächliche Start- und Abschlusszeit des Rechenversuchs stehen getrennt im Abschluss. Dieser historische Tag dient der Hypothesensuche. Er ist keine spätere Out-of-Sample-Bestätigung.

Der Versuch übernimmt die [bestehende Forschungsstrategie und Kostenannahmen](../../../config/research/github_scheduled_offline_research_v1.json). Die Baseline verwendet die Fenster 10 und 50, die erste Suche 5 und 50, die nächste Suche die kurzen Fenster 5, 20 und 30 bei unverändertem langem Fenster 50. Das sind Forschungsparameter der MA-Crossover-Strategie. Die 10.000 Einheiten Backtest-Startkapital sind eine Modellannahme. Die Testgrenze je Slot bleibt 25 USDC. N1, Double Play und Dynamic Scope bleiben unverändert.

## Rückkopplung und Abbruch

Die Abschnitte 6 bis 11 des [Learning Master Runbooks](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt) bestimmen Identität, Experiment- und Fehlergedächtnis, Robustheit, Vergleich und Kandidatenbildung. Der [native Forschungszyklus](../../../src/experiments/offline_ddo_research_cycle_v1.py) misst die Baseline und den ersten Kandidaten. Meta verarbeitet dessen gespeicherten Befund für die zweite Suche. Erst zwei vorhandene Messungen erlauben die GVEF-Prüfung der mechanischen Belegkette in der Selbstlern-Domäne.

| Befund | Wirkung |
| --- | --- |
| Mechanik PASS | Nach gültiger Spread-Messung genau ein weiterer Suchschritt mit beiden Originalmessungen und dem späteren Spread-Befund für den zweiten Kandidaten. Das Ergebnis kann eine Messung oder ein erschöpfter Suchraum sein. |
| Mechanik BLOCKED | HOLD ohne weitere Suche. Ein dokumentierter Stopp kann ein gültiger Forschungsabschluss sein. |
| Unvollständige Prüfung | Kein Abschluss. Die nächste Prüfung öffnet denselben Fall erneut. |
| Suchraum vorher erschöpft | Keine erfundene zweite Messung und kein daraus abgeleiteter GVEF-Pass. |

Der [Kettenprüfer](../../../src/experiments/learning_research_chain_readback_v1.py) prüft vor der Veröffentlichung und beim Wiederlesen die Lernidentität, die tatsächlichen Messungen, Meta-Eingaben, Suchentscheidungen und GVEF-Belege. Unterhalb des Messfalls enthält das Verzeichnis `research` die Marktseiten, den Auftrag, den nativen Versuch, den Abschluss und die Datei `chain.json`. RESEARCH_VERIFIED bedeutet, dass die Kette geprüft wurde. Wirtschaftlicher Status und Mechanik bleiben getrennt. Auch ein mechanischer Pass erlaubt keine produktive Übernahme.

Die Abschnitte 12 bis 18, 22 und 25 verlangen weitere Nachweise für das Gesamtsystem. Der schnelle Ausführungsbefund, die mittelfristige Regimebewertung und die langfristige Portfoliohypothese bleiben getrennt. Die [Tests](../../../tests/ops/test_scheduled_learning_research_v1.py) prüfen die fallbezogene Folgesuche und ihren Stopp.

## Öffentlicher Spread als Teilvergleich nach Abschnitt 12

Der [Spread-Vergleich](../../../src/experiments/scheduled_spread_gap_v1.py) verwendet die ursprüngliche N5-Auswahl aus der Lernzulassung. Ein neuer Fall darf ein anderes Instrument erhalten. Ein laufender Vergleich behält seine kanonische Kennung, die native OKX-Kennung und den Kontrakttyp einschließlich eines etwaigen Fälligkeitstermins. Er folgt keiner späteren Rotation.

Nach dem mechanischen GVEF-Pass bindet der Prozess den zweiten gemessenen Kandidaten, dessen Kostenkonfiguration, den GVEF-Entscheid und die Toleranz vor dem Abruf. Er nimmt die erste frische öffentliche OKX-Quote desselben Kontrakts. Für die Zeitstempel gilt Registrierung < Börsenereignis ≤ Empfang ≤ Registrierung + 60 Sekunden. Ältere Quotes werden übersprungen. Ohne gültigen Beleg bleibt die Folgesuche gesperrt. Ein abgelaufenes Fenster wird nicht neu eröffnet.

Die beobachtete halbe Spanne in Basispunkten ist 10 000 × (Ask − Bid) / (Ask + Bid). Der Modellwert pro Ausführungsseite stammt aus der geprüften Konfiguration. Die vorläufige absolute Forschungstoleranz von 5 Basispunkten entspricht der Größenordnung des derzeitigen Modellwerts. Sie ist nicht empirisch kalibriert. Bei einem Modellwert von 5 liegen Werte von 0 bis einschließlich 10 innerhalb der Toleranz. Größere Abweichungen erzeugen zusätzlich einen Eintrag im Fehlergedächtnis. Der Rohwert bleibt in beiden Fällen erhalten.

Der Kettenprüfer liest Messplan, Quote, Abweichung und gegebenenfalls Fehler zurück und prüft ihre Verwendung in Meta und der Folgesuche. Die beiden ursprünglichen Messungen bleiben unverändert. Die Zeitpunkte der Folgesuche werden erst nach dem Empfang festgelegt. Eine Wiederaufnahme verwendet den gespeicherten Befund. Ein einzelner öffentlicher Spread belegt weder einen Fill noch Gebühren, Slippage oder die spätere Rendite des Kandidaten. Der Befund gilt für diesen Fall. Eine andere Parameterwahl, eine kampagnenübergreifende Kalibrierung und eine produktive Übernahme folgen daraus nicht automatisch.

## Historische unabhängige ETH-Forschung

Der [frühere ETH-Tageslauf](../../../scripts/ops/run_scheduled_offline_research_v1.py) ist aus dem [Zeitplan der fünf Slots](SCHEDULED_TEST_SLOTS_V1.md) entfernt. Die getrennte Forschungsreihe trägt die Kennung `independent_eth_2026_12_15`, den Digest der vollständigen Forschungskonfiguration und den Beginn ihres ersten Marktfensters. Das Datum der Kennung bestimmt keinen Starttermin. Die Kennung bezieht sich ausschließlich auf die unabhängige ETH-Forschung.

Der erste Lauf mit dieser Regel prüft den Abschluss des Vorläufers. Bei einem alten Ergebnis ohne Reihenkennung oder geänderter Forschungskonfiguration hält er die alte Laufnummer in `archived_predecessor_run_id` fest. Die Archivierung der Originale erfolgt gesondert. Experimenthistorie und Mark-Referenz des Vorläufers bleiben dabei außen vor. Mit dem ersten neuen Ergebnis beginnt der Aufbau der Historie. Aus derselben Reihe dürfen anschließend höchstens zwölf gespeicherte Messungen im zugehörigen Zeitraum und die quellengebundene Mark-Referenz zurückkehren. Bei falscher Laufbindung, beschädigtem Beleg oder ungültiger Kennung stoppt die Verarbeitung. Eine Änderung der lokalen Slotparameter ist kein Wechsel der Forschungskonfiguration.

Für A bleibt jeder Messfall an seine eigene Sitzung gebunden. Ein Altauftrag ohne gültige Messung bleibt im Journal. Eine leere Trefferstatistik bleibt unbestimmt. Das Löschen von Journal, Markthistorie, Originalbelegen oder laufenden Kontozuständen ist kein Schritt dieses Verfahrens.

## Folgesitzungen in Lernweg A

Der [Folgeversuch](../../../src/experiments/scheduled_learning_continuation_v1.py) trennt zwei Fragen. Die Beobachtung der ursprünglichen Core-Entscheidung prüft die nächste passende Entscheidung. Die historische MA-Suche erhält frühere geprüfte Forschungsbelege. Beide Berechnungen bleiben offline. Das Ergebnis der MA-Suche ist keine Zurechnung zum Double-Play-Kern.

### Rückmeldung zur Originalentscheidung

Nach der erneuten Zulassung und vor dem historischen Marktabruf fixiert der Prozess für jeden Fall den nächsten Prüfplan in `research&#47;core&#47;forward.json`. Er enthält die Fallkennung, die ursprünglichen Bezüge, den Kenntnisstand, frühere Belegdigestwerte, die gezählten Ereignisse und die daraus berechneten Wahrscheinlichkeiten. Zur Wiederholung öffnet der Prozess die festgehaltenen Vorgänger. Er prüft ihre Originalzuordnung, ihr Experimentgedächtnis und die Berechnung des Modells. Die aktuelle Beobachtung geht erst nach der Bewertung in das nächste Modell ein. Eine spätere Auswertung erweitert keine alte Stichprobe rückwirkend.

| Prüfung | Aussage |
|---|---|
| Gleiche Vergleichsgruppe | Gleicher Slot, gleiche Umgebung, beide Instrumentkennungen, Revision, Produzent, Konfiguration, Ziel, Horizont und gegebenenfalls Währung. Andere Sitzungen müssen ihren Plan vor der aktuellen Entscheidung gespeichert haben. |
| Shadow | Die bestätigte Richtung stimmt mit dem späteren Vorzeichen der O4-Markbewegung überein. Uneindeutige oder unveränderte Fälle liefern kein binäres Ziel. |
| Paper | Das Nettoergebnis der abgeschlossenen simulierten Episode in der ursprünglichen Quotewährung ist positiv. Gebühren und Funding lassen sich bei festen Fills getrennt herausrechnen. Die Zeit vom Entscheidungsbeleg bis zum simulierten Fill ist keine Börsenlatenz. |
| Vergleich | Die empirische Ereignishäufigkeit im gleichen Entscheidungskontext wird gegen die Häufigkeit aller auswertbaren Beispiele der Gruppe geprüft. Nur bei beiden vorhandenen Schätzungen wird der quadratische Wahrscheinlichkeitsfehler je Fall und als paarweiser Durchschnitt ausgewiesen. Fehlende Daten bleiben offen. |
| Folgehypothese | Bei höherem Fehler der Schätzung einer Einzelstufe gegenüber der Gesamtquote wird deren erneute Prüfung im Folgeplan festgehalten. Der nächste auswertbare Fall weist den früheren Plan und die tatsächlich erneut geprüften Stufen aus. Das ist eine diagnostische Gegenprobe ohne Signifikanz-, Kausalitäts- oder Optimierungsurteil. |

Mehrere Episoden derselben Sitzung können abhängig sein. Der Fallvergleich trainiert während der Sitzung nicht an parallelen Episoden derselben Sitzung. Die bedingten Häufigkeiten gehören nur zu diesem Offline-Versuch. Der unabhängige Marktforecast, die Handelskonfiguration und die Freigabewege bleiben unberührt.

### Rückmeldung zur historischen Suche

Die native Suche öffnet nur abgeschlossene A-Ketten der passenden Gruppe und derselben Forschungskonfiguration, die bereits vor der Originalentscheidung und vor Beginn der neuen historischen Stichprobe abgeschlossen waren. Überlappende Marktfenster zählen einmal. Der ursprüngliche Messwert, die frühere öffentliche Spread-Probe, ihre Fehler und zusätzliche nachgewiesene Robustheitsfehler erreichen die kanonische Meta-Auswertung. Der [Kettenprüfer](../../../src/experiments/learning_research_chain_readback_v1.py) prüft beim Wiederlesen die verwendeten Experiment-IDs, Fehler, Abweichungen, Messzeitpunkte und Meta-Bindung der tatsächlichen Suche. Ein fehlender vorgemerkter Beleg stoppt die betroffene Kette. Kein Wechsel auf die unabhängige ETH-Forschung.

Die [ergänzende Auswertung](../../../src/experiments/scheduled_research_evaluation_v1.py) prüft die Vergleichbarkeit der gemessenen Varianten vor der gemeinsamen Parametersensitivität. SL04 bewertet die gemessenen Punkte unter der vorhandenen Richtlinie. Neue erfolglose Prüfungen gehen über SL03 in das Fehlergedächtnis. Die ursprüngliche Einzelmessung und das GVEF-Urteil ändern sich dabei nicht. Fehlende Stressversuche werden nicht aus einer lückenfreien Zeitreihe abgeleitet.

Korrelation und Kovarianz beziehen sich ausschließlich auf zeitgleich gemessene Renditen der historischen Varianten im zurückgehaltenen Teil. Bei konstanter Reihe bleibt die Korrelation unbestimmt. Das ist keine gemeinsame Zeitreihe der Slotkonten. SL08 und SL09 können mit expliziten zusätzlichen Messungen im Offline-Test aufgerufen werden. Diese ergänzenden Testeingaben besitzen keine Quellenauthentifizierung. Der Dienst liefert ohne eigene zulässige Regimereihen, unabhängige Richtungsreferenz, Portfoliomessungen und explizite Portfoliopolicy einen offenen Befund. Er erzeugt keine Gewichtung, keine Handelsfreigabe und keinen Ersatz für fehlende Referenzen.

[Wiederholung, Ausschlussfälle und Übergabe an die nächste Suche](../../../tests/ops/test_scheduled_learning_continuation_v1.py)

### Belege für Optimierung und GVEF bei der Wiederverwendung

Vor der Übernahme früherer Versuchsergebnisse liest die [Folgeprüfung](../../../src/experiments/scheduled_learning_continuation_v1.py) den ursprünglichen Auftrag, die Offline-Zulassung zum Optimierungsuniversum, die Messungen und die [GVEF-Belege](../../../src/experiments/learning_research_chain_readback_v1.py) erneut. Der Prüfplan muss zur nativen Suche, zur Quellrevision, zum festgelegten Prüfvektor und zu den beiden Originalmessungen in ihrer ursprünglichen Reihenfolge passen. Die gespeicherte Folgeentscheidung ist verbindlich. Ein fehlender Originalbeleg sperrt die Wiederverwendung. Ein gültiges HOLD bleibt archiviert und liefert keine Folgeexperimente. Ein negatives wirtschaftliches Urteil kann bei bestandener Mechanik als Forschungsbefund erhalten bleiben.

In `chain.json` dokumentiert `optimization_review` für jede Suche die vorgeschlagenen und die tatsächlich gemessenen Parameter sowie die zugehörigen Kennungen. Die Gegenprobe entfernt nur die Meta-Hinweise aus der Auswahl dieses Schritts. Sie hält die bis dahin gemessenen Varianten, die verfügbaren Fehler und Spread-Abweichungen sowie Suchbudget und Daten konstant. Sie führt keine zusätzlichen Experimente aus. Geänderte Priorität, andere Auswahl und gemessene Verbesserung sind drei verschiedene Aussagen. Ohne Meta-Eingabe bleibt der Vergleich unbestimmt. Das lokale GVEF-Urteil gilt ausschließlich für `self_learning`. Es erlaubt keine produktive Übernahme.

### Marktintelligenz und Schutzentscheidungen

Die [Marktintelligenz](../specs/UNIFIED_BLUEPRINT_PHASE_8_MI_TO_LEARNING_INTEGRATION_NORMATIVE_V1.md) hat eine eigene Prognose, eine unabhängige spätere Messung und eine gesonderte Kalibrierung. Für einen Beitrag zu A braucht es den Modellstand und die vor der Entscheidung verfügbaren Eingaben sowie den Nachweis, welche ursprüngliche Entscheidung die Prognose tatsächlich verwendet hat. Der nachträgliche Modellvergleich allein belegt diesen Zusammenhang nicht.

Die [Kill-Switch-Auswertung](../../../src/experiments/offline_killswitch_learning_v1.py) benötigt eine zeitgerechte unabhängige Referenz zur Schutzbedingung. Bei fehlender Referenz bleibt das Urteil offen. Berechtigter Stopp, Fehlalarm, übersehene Gefahr und korrekte Freigabe betreffen die Schutzentscheidung. Weder Gewinn noch Verlust belegen deren Richtigkeit. Dieser Befund verleiht keine Berechtigung zur Änderung des Schutzes oder zur gewöhnlichen Parametersuche.

Die [Parallelauswertung](../../../src/experiments/scheduled_parallel_reviews_v1.py) prüft in der Forschungsphase nach einem erfolgreichen Shadow-Fall die beiden Pfade getrennt. Bei fehlender unabhängiger Referenz bleibt die Schutzbewertung UNKNOWN. Nach einer expliziten Zulassung durch `bind_safety_review` liest sie den getrennten DEV-Beleg erneut. Fall, Zeitpunkt, Konfiguration, Auslöser, Prüfsummen von Zustands- und Attributionsbeleg und Herkunft im DDO-Journal müssen übereinstimmen. Das Urteil betrifft den Replay. Die ursprüngliche Kill-Switch-Lage bleibt ungeklärt, solange die damalige Schalterstellung nicht unabhängig belegt ist. Weder der Schutz noch die Handelsregeln erhalten einen Schreibzugriff aus dem Lernweg.

Die Marktprüfung sucht eine einzige vorab festgehaltene Prognose für Instrument, native Kennung, Mark-Preis und das nächste zweistündige O4-Fenster. Sie liest Vorhersage, Kontext, Kalibrierung und unabhängige Messung erneut. Bei Mehrdeutigkeit bleibt die Zuordnung gesperrt. Shadow 1 darf daraus den vorhandenen Offline-Modellpfad fortsetzen. Shadow 4 vergleicht nur bei einem schon vor Erstellung des Laufs verfügbaren Modell. Der Report enthält `market_study` und `safety_study`. Ohne ursprüngliche Prognose gibt es keinen nachträglichen Ersatz. Die Zulieferung echter Prognosen, die tatsächliche Nutzung in der Handelsentscheidung und die Gesamtabnahme nach Abschnitt 25 sind gesondert nachzuweisen.

### Originalentscheidung und vorab gespeicherte Vergleichsprognose

Für Shadow 1 und 4 versucht der [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/host.py) nach der Auswahl vor dem Start, die letzten beiden abgeschlossenen Mark-Stunden des gewählten Instruments zu sichern. Bei weniger als 90 Sekunden Reserve für Start oder Auswahl entfällt der Versuch. Nach spätestens 45 Sekunden endet das Warten auf die [Prognose](../../../scripts/ops/scheduled_shadow_forecast_v1.py). Der Empfänger prüft die Startbedingungen und die Auswahl erneut. Die Prognose ist keine Eingabe für den Starter. Rotation, Verteilung auf vier Slots, Funding, Testnet und Handelsregeln bleiben unverändert.

Der Empfänger bindet den Prüfwert der Prognose im Startjournal. Der geplante Messbeginn ist die nächste volle UTC-Stunde. Die Messung vergleicht die Schlusskurse der beiden dann folgenden abgeschlossenen Mark-Stunden. Nur wenn das O4-Fenster der ersten typisierten Entscheidung, der Lauf, die Auswahl und beide Instrumentkennungen passen, entsteht nach Zulassung die Datei `prospective-market.json` in `core`. Ein Stundenwechsel vor der Entscheidung kann die Zuordnung ausschließen. Der Bericht weist den absoluten Fehler und die Verringerung gegenüber Nullrendite und Fortschreibung des letzten stündlichen Logreturns aus. Negative Werte bedeuten einen größeren Fehler.

Zu Beginn und bei mehr als zwei Tage alten Trainingsbelegen dient die Fortschreibung als Vergleich. Für ein erstes lineares Offline-Modell braucht Shadow 1 mindestens sechs zeitlich getrennte Fälle mit gleichem Marktvertrag und gleicher Revision. Mindestens vier frühere Fälle dienen der Anpassung und zwei spätere der internen Prüfung. Ein Modell muss bereits vor Erstellung des neuen Laufs verfügbar gewesen sein. Shadow 4 bleibt zur unabhängigen Prüfung reserviert. Die Altersgrenze und die Mindestzahlen sind Forschungsparameter. Sie belegen keine wirtschaftliche Eignung.

Die [Originalprüfung](../../../src/experiments/scheduled_shadow_original_v1.py) liest die beiden Journale unter dem bestätigten Manifest erneut. `original-cycles.json` enthält je typisiertem Zyklus den ursprünglichen Policy-Ausgang, die weitergereichte Seite und bei eindeutiger Richtung den Vergleich mit derselben Policy ohne Richtungskandidaten. Das misst den bedingten Einfluss an dieser Schnittstelle. Andere Eingangswerte und frühere Zustände bleiben fest. Die Prüfung simuliert keinen abweichenden weiteren Positionsverlauf. `forecast-comparison.json` prüft vorab festgelegt, welche Einstiege bei gegensätzlichem Vorzeichen der Prognose entfallen wären. Je O4-Fenster zählt nur der erste passende Einstieg. Der vorzeichenbereinigte Mark-Logreturn enthält weder tatsächliche Fills noch Gebühren, Slippage oder Funding. Ein Nettogewinn und der Verbrauch der Prognose durch den Handel bleiben offen.

Die Schutzprüfung vergleicht die vor der Antwort festgehaltenen Bedingungen für eine harte Sperre mit der ursprünglichen Antwort von Sicherheitskern und Kill-Switch sowie der Projektion auf die beabsichtigte Aktion. Nur die erste zugeordnete Entscheidung liefert bei bekannter Referenz einen getrennten Lernbeleg. Der Vergleich der lokalen Zustandsdatei vor und nach der Startprüfung ist eine eigene Beobachtung. Ohne belastbare Daten über den dauerhaften Schalter und die Reaktionszeit bleiben diese Urteile offen. Ein unvollständiger Lauf liefert keine nachträgliche Zulassung. [Kontrollierte Prüfungen](../../../tests/ops/test_scheduled_shadow_original_v1.py)

### Wirkungsprüfung an einem späteren Shadow-Fall

Die [Folgeprüfung](../../../src/experiments/scheduled_shadow_feedback_v1.py) prüft für den Forschungsbericht nach MECHANISM_PASS beide Zweige getrennt. Sie bindet den ursprünglichen Auftrag, den Lernbeleg, das Experiment, die Modellversion beziehungsweise Schutzattribution und den späteren Fall. Shadow 1 speichert pro Zweig die neue Frage in `core` als `market-question.json` oder `safety-question.json`. Erst eine Speicherung vor Erstellung eines anderen Laufs zählt. Aus derselben Vergleichsgruppe gilt der jüngste solche Plan. Gleichzeitige Pläne sind mehrdeutig. Revision, Konfiguration, Strategie, Horizont und beide Instrumentkennungen müssen passen. Ein Instrumentwechsel öffnet eine andere Vergleichsgruppe. Shadow 4 darf ausschließlich prüfen. Die Belege heißen `market-effect.json` und `safety-effect.json`. Das Feld `follow_up` enthält das Ergebnis. Auf Wiederholung müssen frühere Frage, Originale, Rechnung und Beleg übereinstimmen.

Für die Marktfrage muss der Prognoseanbieter das Folgemodell im späteren Kontext tatsächlich verwendet haben. Die Prüfung liest die gespeicherten Koeffizienten beider Versionen und die damaligen Merkmalswerte. Sie vergleicht beide Rechnungen bei identischen Eingaben und prüft das Ergebnis des Folgemodells gegen die eingefrorene Verteilung. Ein Wechsel der Modellkennung allein genügt nicht. Bei gültigem Alter des Elternmodells misst die Prüfung zusätzlich die Differenz der absoluten Fehler am späteren realisierten Logreturn. Ein positiver Wert bedeutet einen kleineren Fehler des Folgemodells in diesem Fenster. Der A-Speicher reserviert die beiden einzelnen O4-Zielstunden je Instrument unter `roles` für Entwicklung oder Validierung. Die Prüfung schließt auch die Trainingshistorie ein. Eine Überschneidung sperrt den betroffenen Zweig. Das gilt für den hier gebundenen Marktspeicher. Ein externer Modellbestand erfordert eine eigene Herkunftsprüfung.

Für die Schutzfrage prüft A das unveränderliche Exportergebnis gegen den getrennten Lernstand und die Attribution. Das frühere Urteil bestimmt, ob im späteren Replay eine Erkennung, ein Fehlalarm, eine übersehene Gefahr oder eine korrekte Freigabe auf Wiederholung geprüft wird. Quelle und Schutzbedingung müssen übereinstimmen. Ein erneut verwendeter Referenzsnapshot ist unzulässig. Nur bekannte Zeiturteile mit gleichen Reaktionsgrenzen sind zeitlich vergleichbar. Die Herkunft der unabhängigen Belege bleibt beim [externen Prüfer](OFFLINE_KILLSWITCH_LEARNING_V1.md). Ein Sitzungsabbruch allein liefert kein solches Urteil.

Im Forschungsdienst kann ein nachgereichter Schutzbeleg oder ein inzwischen abgeschlossener Prognosefall die erneute Prüfung eines bereits abgeschlossenen Shadow-Falls auslösen. Dazu muss der Lauf weiterhin über den ursprünglichen Empfänger zugelassen sein. Der Dienst liest die betroffene A-Kette erneut. Der Prüfplan erhält die tatsächliche Speicherzeit. Frühere Läufe werden dadurch nicht rückwirkend zu Validierungen. Ohne zugelieferten Forecast und spätere Kalibrierung beziehungsweise ohne unabhängig zugelassenes Replay bleibt die jeweilige Wirkung offen. Die [kontrollierten Versuche](../../../tests/ops/test_scheduled_shadow_feedback_v1.py) zeigen den Offline-Lernpfad. Die Handelsentscheidung und der operative Schalter benötigen eigene Nachweise.

### Drei Rückmeldungen innerhalb von Lernweg A

Der [gemeinsame Verteiler](../../../src/experiments/scheduled_learning_feedback_v1.py) verwendet die Trennung der historischen Phasen 23 und 24. Die drei Funktionen gehören zu A. Die heutige zusätzliche Wirtschaftsauswertung und Testnet bleiben getrennt.

1. Der Fall aus der ursprünglichen Core-Entscheidung erhält nach der Messung seine Beobachtung im Experimentgedächtnis. Die frühere Prognose wird vor der Aktualisierung der Häufigkeiten geprüft. Ein neuer Fall muss zur selben Vergleichsgruppe gehören und der frühere Plan muss schon vor seiner Entscheidung vorgelegen haben.
2. Vor einer nativen Suche mit früheren Ergebnissen öffnet die [Offline-Forschung](../../../src/experiments/offline_ddo_research_cycle_v1.py) die tatsächlichen Quellen. Ein Vorschlag von SL11 erhält die Klasse RESEARCH_CHOICE. Quelle ist der vollständige Beleg des nativen Experiments mit seinen Meta-Eingaben. Ein künstlicher Experimentbeleg aus dem Demonstrationspfad wird nicht erzeugt. Die Zulassung prüft die Versuche und die Vorschläge beim Empfänger. Die Wahl der Suchmethode durch M7 muss gesperrt bleiben. Ausschließlich der schon vorgesehene Suchschritt mit festem Verfahren und einem Versuch darf die Prioritäten berücksichtigen. Fehlt ein Vorschlag, erreicht kein automatischer Hinweis die Suche. Beim Rücklesen werden die Zustellung und die tatsächlich verwendeten Parameter rekonstruiert.
3. Ein paarweiser Fehlervergleich aus der Originalentscheidung erhält die Klasse LEARNING_REPRESENTATION. Nur die Lernforschung erhält die Frage nach dem Nutzen der Merkmale. Ein Plan bezeichnet die Zielgröße, den Informationsstand und die erneut zu prüfenden Stufen über seine gebundene Herkunft. Ein späterer passender Fall bewertet die festgehaltenen Prognosen. Die Differenz ist der quadratische Fehler der Gesamtquote abzüglich des Fehlers der bedingten Schätzung. Positive Werte begünstigen im jeweiligen Fall die bedingte Schätzung. Das Ergebnis erreicht den nächsten Meta-Beleg. Ein fehlender Messwert lässt den früheren Plan offen. Der nächste auswertbare Fall kann ihn noch beantworten. Mehrere gleichzeitig verfügbare Fälle können abhängig sein.

Ohne Paar bleibt die Frage UNKNOWN, ohne automatischen Empfänger. Eine widersprüchliche Zustellung blockiert den Schritt. Keine automatische Entfernung von Merkmalen, Methodenwahl, Erhöhung des Budgets oder Änderung der Handelsparameter. Der reale Folgefall ersetzt in dieser Auswertung eine vorgegebene Testantwort. Daraus folgt keine allgemeine Aussage über die Prognosegüte.

In der Kettenauswertung dokumentiert jede Variante unter `research_panel.trials[].shadow_question` ihre Identität, Parameter, Vergleich und offenen Voraussetzungen nach § 22. Ein einzelner Spread oder eine andere Shadow-Entscheidung belegt keine spätere Messung dieser Variante. Die Auswertung startet keinen Beobachtungslauf. Bis zum unabhängigen Nachweis bleibt die Zuordnung offen.

### Wiederaufnahme und spätere Auswertung

Der Fall gehört zur damaligen Auswahl. Der Pfad bleibt unabhängig vom Namen des Kontrakts. Für eine frühere BTC-Messung gilt deren eigener Salzwert aus dem Lernbeleg. Das Wiederlesen verlangt die gegenwärtige Zulassung, dieselbe Vergleichsgruppe, die originalen Aufträge und einen abgeschlossenen Vorgänger. Nur die zeitweilige Kennung für die Archivprüfung wechselt. Der aktive Aufnahmefall bleibt bestehen. Der alte Beleg kann keine neue Zulassung erzeugen.

Die ursprünglichen Shadow-Eingaben enthalten die damaligen Sperrgründe, die Reihenfolge der Regeln und die Referenzen auf Zustand, Position und Risiko. Ein Zustandsverweis belegt keine richtige Umkehr. Ein blockierter Einstieg allein belegt weder eine Gefahr noch einen Fehlalarm. Die gesonderte Auswertung über `bind_safety_review` prüft Sitzung, Zyklus, Konfiguration, Revision, Entscheidungszeit, Gate und unabhängige Referenz. Ihr DDO-Ledger bleibt von der Optimierung getrennt.

Die [Rückmeldung der Optimierung](../../../src/experiments/scheduled_learning_cycle_v1.py) steht in `chain.json` unter `optimization_return`. Die frühere Entscheidung kann erst zu einem späteren Marktfenster beitragen. Vergleichbar sind dieselben Parameterpaare, Zeiträume und Messgrößen. Für den Walk-forward-Vergleich wird die Rangfolge im früheren Fenster mit dem bestehenden Auswahlverfahren berechnet. Das folgende Fenster prüft die damalige Wahl. Dieser Befund bewertet das Auswahlverfahren. Er ersetzt keine Pflichtprüfung eines einzelnen Kandidaten.

Für jedes Paar lernt die Forschung, ob der frühere Entscheidungskontext die Reihenfolge der beiden Sharpe-Werte im folgenden Testfenster besser vorhersagt als die Gesamtquote. Gleichstände liefern keine Richtungsantwort. Erst nach einer späteren Messung stellt Meta der Lernforschung eine Frage. Der Folgefall bewertet den eingefrorenen Plan vor dem erneuten Schätzen. Die Messgröße verwendet die Modellrendite vor einer belegten Funding-Abrechnung. Die Auswertung weist daraus keinen Kontogewinn aus.

### Gesonderte Forschungsbelege

- Der Marktspeicher unter `market-research-v1&#47;{evidence,models}` im A-Speicher gehört dem bestehenden Offline-Modell. `bind_market_study` liest die Originalprognose, den Kalibrierungsbeleg und die zugehörige unabhängige Marktmessung. Zulässig ist der an der nächsten vollen Stunde beginnende Zweikerzenhorizont mit finalen Markpreisen. Ein identischer Shadow-Horizont verlangt denselben Return. Bei Paper bleibt die Richtungsprüfung vom Nettoergebnis getrennt. Das neue Modell erweitert sein Elternmodell. `forecast_next_market` prüft beide Versionen und verwendet das Folgemodell an einem späteren archivierten Kontext. Diese Beobachtung belegt keinen Einsatz in der Handelsentscheidung.
- Phase 22 prüft die Informationsmengen B0 bis B5 mit den tatsächlichen Zeitgrenzen. B0 und B1 erhalten bei vollständiger Deckung den numerischen Vergleich und die typisierte Weiterleitung. Fehlende Familien bleiben sichtbar. Ein Verfügbarkeitsbefund zu B2 bis B4 ist kein gemessener Zusatznutzen. Die Freigabe für echte Orderbuchtiefe bleibt beim bestehenden Eigentümer.
- `bind_study` in der [Auswertung](../../../src/experiments/scheduled_research_evaluation_v1.py) prüft explizit gebundene Regime- und Portfolio-Beobachtungen über SL08 und SL09. Die nachgelieferten Studien sind gesonderte, extern zu belegende Aussagen. Die Folgeforschung prüft die ursprüngliche Zuordnung und den Kenntniszeitpunkt erneut. Die Studien ändern weder die Verteilung der Mittel noch die Entscheidungsschwellen.
- Die [prospektive Shadow-Prüfung](../../../src/experiments/scheduled_candidate_shadow_v1.py) übernimmt ausschließlich eine robuste, vergleichbare und bevorzugte Variante. `register` verlangt vor dem Fenster einen ersten Kerzenschluss und eine Toleranz als absoluten Renditeanteil. Zum Beginn muss der Funding-Anker vorliegen. `record_minute` übernimmt bereits empfangene Rohantworten für jeden Schluss innerhalb der jeweiligen Minute. Beim erneuten Prüfen des ursprünglichen Falls vergleicht `finish_if_due` dieselben Parameter, Anfangsmittel, Kosten und Fensterlängen. SL07 hält die Abweichung fest. Bei Überschreitung erhält SL03 den Fehler. Die Folgeforschung prüft den vollständigen Beleg, bevor der Fehler an SL11 gelangt. Ein isolierter Shadow-Beleg bleibt ausgeschlossen. Die Rechnung misst eine Modellrendite vor Funding. Sie belegt keine Ausführung am Markt.

Die Ergänzungen starten keine zusätzlichen Datensammler oder Slotprozesse. Separate Belege erfordern passende Erzeuger und rechtzeitige Eingaben. Ohne ursprüngliche und ergänzende Robustheit bleibt die Kandidatenprüfung gesperrt. Die getrennten Trainings- und Testläufe prüfen zeitliche Überschneidungen und lassen für den Embargo-Vergleich das gesamte Validierungsfenster aus. Kosten-, Marktstress- und Korrekturbelege müssen von den jeweiligen Messverfahren stammen. Fehlende Werte werden nicht durch Testvorgaben ersetzt. Die Gesamtbedingungen des Masters § 25 bleiben eigenständig nachzuweisen.

## Zusatzfragen aus den Quellen von Lernweg B

Der [Forschungsprozess von A](../../../scripts/ops/admit_scheduled_learning_v1.py) führt die [ergänzende Prüfung](../../../scripts/ops/scheduled_learning_economics_v1.py) nach Abschluss der regulären Forschung aus. Voraussetzung sind alle bestätigten A-Fälle des betreffenden Slots mit MECHANISM_PASS. Die normale Aufnahme und die bisherige Kette bis einschließlich GVEF bleiben eigenständig. Die Ergänzung erzeugt weder einen weiteren Entscheidungsfall noch eine Freigabe. Die [Quellenprüfung von B](ADMIT_SLOT_ECONOMICS_V1.md) bleibt separat ausführbar.

Der Leser von B prüft die Originale erneut im Arbeitsspeicher. Ein vorhandener B-Beleg muss damit übereinstimmen. Eine Veröffentlichung in B ist keine Voraussetzung. Die Zuordnung verlangt denselben Lauf, Slot, Sitzungsnamen, Quellstand, Ausführungstyp, dieselbe Auswahl und beide Instrumentkennungen. Shadow vergleicht zusätzlich die erste Entscheidung, Eingabe, Zuordnung, Manifest und Zeitkette. Paper verlangt die geschlossene Episode, beide Fillrollen und Entscheidungen, Zeiten, Währung und dieselbe Abrechnung. Weitere Zyklen, offene Nachfolger, Kapitalmodelle und Kontorenditen gehen nicht in die Modellbildung ein.

### Was die vier Rollen prüfen

| Slot | Beitrag zur Zusatzfrage | Ergebnis |
|---|---|---|
| 1 · Shadow | Alter des Markpreises in Sekunden bei Verfügbarkeit des Eingangs, gemessen ab dem Markereignis. Die bekannte Richtung wird am späteren O4-Fenster geprüft. | Zwei Schätzungen derselben Trefferwahrscheinlichkeit und bei einem späteren messbaren Paar eine Frage an die Lernforschung. |
| 4 · Shadow | Auf eigener Entscheidung und eigenem O4-Ziel die vorher fixierten Schätzungen anwenden. | Je ein Brier-Fehler für die frühere Trefferquote und für die Schätzung mit Alter. |
| 2 · Paper | Bei vollständiger Gebührenaufteilung die Summe der Gebühren durch die Summe der beidseitigen Handelsumsätze teilen und mit 10.000 multiplizieren. | Simulierte Gebühr in Basispunkten auf den Umsatz je passender Gebührenregel. |
| 5 · Paper | Den vorher fixierten Gebührenwert mit den einzelnen eigenen Abschlüssen unter derselben Regel, Rate, Abrechnungs- und Quotewährung vergleichen. | Beobachtete Gebühr und Abweichung in Basispunkten. |

Die [Schätzungen](../../../src/experiments/scheduled_economics_study_v1.py) verwenden nur ältere, bereits gespeicherte Entwicklungsfälle derselben Revision, des passenden Produzenten, derselben Entscheidungskonfiguration, Strategie und Messdefinition. Das Instrument folgt der Rotation. Die zusätzliche Transferfrage darf so verschiedene Kontrakte umfassen. Die engere Vergleichsgruppe der normalen A-Fortsetzung bleibt unangetastet.

Bei Shadow dient die bisherige Trefferquote als Referenz. Die zweite Schätzung ergänzt die lineare Abhängigkeit vom Alter, zentriert um das mittlere Alter und begrenzt auf 0 bis 1. Beide verwenden dieselben bestätigten Fälle. Fehlt die Altersstreuung, entsteht kein Modellpaar. Fehlt eine eindeutige Richtung oder bleibt der Markpreis im Fenster unverändert, fehlt das Ziel. Nur ein späterer messbarer Vergleich aus Slot 1 kann über LEARNING_REPRESENTATION eine weitere Frage an die Lernforschung liefern. Ein weiterer passender Entwicklungsfall dokumentiert den Fehlervergleich zum vorherigen Plan. Die Parameterfrage bleibt von der Optimierung getrennt.

Bei Paper stehen realisiertes Ergebnis, gebuchtes Funding mit Vorzeichen, Gebühren, bereits im Fill enthaltene Slippage und simuliertes Nettoergebnis erst nach dem Abschluss fest. Sie beschreiben den Ausgang. Bei fehlender Kostenzuordnung bleibt der Gebührenvergleich offen. Aus dem Gebührenvergleich folgt keine Aussage über die Übertragbarkeit von Slippage, Funding oder Profitabilität.

### Zeitgrenze, Wiederholung und Ausfall

Die Zusatzprüfung schreibt pro Sitzung einen unveränderlichen Beleg `economics-study-v1.json` im Lernspeicher von A. Vor einer Bewertung muss die verwendete Regel bereits vor Erstellung des gesamten Prüflaufs gespeichert gewesen sein. Das gilt auch für spätere Vergleiche innerhalb von Slot 1. Eine nachgeholte Auswertung erhält die tatsächliche Speicherzeit. Frühere Belege werden gegen die Originale geprüft. Ein erneuter Versuch hält den ursprünglichen Stand fest. Die Slots 4 und 5 schreiben nur Prüfbelege. Ihre Ergebnisse können weder eine Methode wählen noch ein Modell oder eine Folgefrage erzeugen. Gemeinsame Marktbedingungen können trotz Zeittrennung Abhängigkeiten verursachen.

Für jede verwendete Entwicklungsregel gelten zusätzlich die Datei- und Ordnerprüfungen der Wechselstudie. Bei einer Bewertung zählt die Erstellung des Laufs, auch innerhalb von Shadow 1. Später eingegangene Fälle dürfen nur in die neue Schätzung eingehen und müssen vor deren Stichtag veröffentlicht sein. Bei unklarem Zeitnachweis sperrt `STUDY_PUBLICATION_CLOCK` die Zusatzprüfung auch bei Wiederholung.

Der Eintrag `economics_study` im Forschungsbericht fasst die Sitzung zusammen. Er kann bei mehreren Episoden derselben Sitzung mehrfach erscheinen. OFFLINE_VERIFIED bestätigt die Zuordnung und das Wiederlesen. Die Auswertung ist eine nachträgliche Anwendung vorher festgelegter Regeln. Eine tatsächlich vor dem Messfenster abgegebene Einzelprognose, eine unabhängige Messung einer Optimierungsvariante oder ein wirtschaftlicher Vorteil ist damit nicht belegt.

Bei Pause, Konflikt oder Lesefehler steht die Ergänzung auf UNAVAILABLE. Die reguläre A-Forschung behält ihren Status und ihren Prozesscache. Ein neuer Durchlauf ohne diesen Cache prüft die Quellen wieder. Die [Prüfung mit gemeinsamen Originalen](../../../tests/ops/test_slot_economics_parallel_v1.py) und die [zeitlich getrennten Rollenprüfungen](../../../tests/ops/test_scheduled_learning_economics_v1.py) verwenden kontrollierte Testdaten. Die Änderung erteilt keine Betriebsrechte und ändert keinen Slot, Zeitplan, Rotationsmechanismus, Funding-Vertrag oder Testnet-Pfad.

## Versionsgebundene Nachholung einer unterbrochenen Paper-5-Sitzung

Die [Nachholung](../../../scripts/ops/recover_scheduled_paper5_research_v1.py) ist ein eigener manueller Offline-Aufruf. Sie verarbeitet bereits zugelassene, geschlossene Episoden eines früheren geplanten Laufs. Sie hat keinen Zugang zu freien Archiven und ruft weder Starter noch den Handelsprozess auf. Die laufende Aufnahme behält ihre Prüfung auf die aktuelle Revision.

```bash
./scripts/pt -B -m scripts.ops.recover_scheduled_paper5_research_v1 --run-id "$RUN_ID" --source-revision "$ORIGINAL_SHA"
```

Die Vorschau prüft GitHub, Abstammung, Empfänger, Journal, aktuelle Pausendateien, N5-Auswahl, Rückkehr, Abrechnung, DDO, ersten Kenntniszeitpunkt und alle gespeicherten Zulassungen. Sie bildet eine Prüfsumme über den Sitzungsbestand einschließlich der ursprünglichen Forschungsdateien. Vor dem Schreiben die Liste der offenen Fälle und die Versionsbindung mit dem gesicherten Bestand vergleichen. Bei Abweichung die Ursache klären. Keine fehlenden Belege ersetzen.

```bash
./scripts/pt -B -m scripts.ops.recover_scheduled_paper5_research_v1 --run-id "$RUN_ID" --source-revision "$ORIGINAL_SHA" --recover "$INVENTORY_SHA256"
```

Der zweite Aufruf verlangt einen sauberen, versionierten Auswerter. Er bindet dessen Commit und den ursprünglichen Commit separat. Sein Ziel liegt unter `scheduled-paper5-recovery-v1` neben dem regulären Lernspeicher, getrennt je Lauf. Die Zulassungskopie dient ausschließlich dem Rücklesen des Experimentgedächtnisses. Alle Fälle erhalten eine rückblickende Core-Beobachtung. Der Einstieg einer Folgeepisode kann auf dem L10-Ausstieg des Vorgängers beruhen. Der gemeinsame Fill ist keine zusätzliche unabhängige Prognose. Offene Nachfolger bleiben ausgeschlossen.

Die Kategorien ARCHIVED, PLANNED und PENDING trennen frühere Abschlüsse, vollständige Marktaufnahme mit alter Planuhr und leere Forschung. Eine angefangene native Suche ohne Abschluss sperrt die Aufnahme. ARCHIVED behält das frühere Urteil mit dessen Quellstand. Nur PLANNED und PENDING erhalten neue native Aufträge. Erforderlich sind die gleiche Forschungskonfiguration, ein einziges übereinstimmendes vollständiges Marktfenster und eine belegte Aufnahme nach Kenntnis aller Episoden. Dieselbe Tagesstichprobe zählt einmal. Alte Planzeiten bleiben erhalten. Die neue Suche verwendet ihre echten Planzeiten, GVEF und pro berechtigter Variante eine eigene neue öffentliche Spread-Messung mit dem regulären Zeitlimit. Ein abgelaufenes Fenster bleibt gesperrt. Kein Kandidatenstart.

Bei Unterbrechung denselben Befehl am gleichen Auswerterstand wiederholen. Unveränderliche Zwischenschritte werden zurückgelesen. Widersprüche stoppen die Nachholung. Erst nach erneutem vollständigem Quellenvergleich entsteht der Sitzungsabschluss in `result.json`. Die optionale Einstellung `--workers` begrenzt die gleichzeitigen lokalen Fallprüfungen auf höchstens vier. Der Standard ist eins.

Diese Fassung behandelt den Kaltstart ohne vorab gespeicherte Paper-2-Regel. B liefert die gebundenen Kostenbelege. Der Gebührenvergleich bleibt offen. Der historische Bestand hat keinen Zugang zur laufenden Modellbildung, zur unabhängigen Validierungsstichprobe oder zur produktiven Freigabe. Die [Tests](../../../tests/ops/test_recover_scheduled_paper5_research_v1.py) prüfen unter anderem Austausch, Wiederholung, Quell- und Zeitbindung.

## Dynamic Scope beobachten

Diese beiden Leser laufen manuell nach der Sitzung. Sie ändern weder den Zeitplan noch G17, L10, N1, die Position oder die Funding-Prüfung. Bei einer fehlerhaften Lesung entsteht keine Ersatzentscheidung. Die Rollen von Entwicklung und unabhängiger Prüfung bleiben erhalten.

### Paper und die Frage nach dem Halten

Der [Paper-Leser](../../../scripts/ops/observe_paper_scope_returns_v1.py) prüft den geplanten Lauf, die B-Projektion, die archivierte Buchungskette, die ursprüngliche L10-Entscheidung und die Ausführung. Das Instrument folgt der Auswahl für die jeweilige Sitzung. Zulässig sind die Slots 2 und 5.

```bash
./scripts/pt -B -m scripts.ops.observe_paper_scope_returns_v1 --slot 5 --run-id "$RUN_ID" --source-revision "$ORIGINAL_SHA"
```

Der Vergleich beginnt unmittelbar vor einer gebuchten Umkehr und endet direkt nach der nächsten Gegenbuchung. Der hypothetische Bestand bleibt währenddessen unverändert. Nur bei gleicher absoluter Kontraktmenge und identischem Endbestand lässt sich die Differenz der Zahlungsströme in der Quotewährung direkt vergleichen. Die Rechnung verwendet die beiden gebuchten Umsätze mit Vorzeichen und zieht beide Gebühren je einmal ab. Die Ausführungspreise enthalten die Slippage. Bei einem Funding-Termin im Intervall, abweichendem Termin, gebuchtem Funding oder Mengenwechsel bleibt die Bewertung offen. Das Ergebnis ist eine lokale Differenz bei identischer Endposition. Die Zulässigkeit des hypothetischen Haltens entlang des ganzen Pfads ist ungeprüft.

Benachbarte Paare teilen sich jeweils einen Fill. Die Zählung aller Paare zeigt die Häufigkeit. Für Summen gibt es zwei getrennte Gruppierungen mit jeweils jedem zweiten Paar. Beide Gruppierungen beschreiben dieselbe Sitzung und dürfen nicht addiert werden. Die Rückkehrzeit steht erst im Nachhinein fest. Sie darf weder als vorab bekanntes Signal noch als Beweis eines optimalen Abstands verwendet werden. Die [Tests](../../../tests/ops/test_observe_paper_scope_returns_v1.py) decken beide Richtungen, Buchungswechsel, fehlende Vergleichbarkeit und die Oberflächentrennung ab.

Slot 2 kann Entwicklungsfragen liefern. Die Ergebnisse von Slot 5 bleiben rein beschreibend. Nach Einsicht in einen Lauf muss eine spätere Prüfung neu gewählter Varianten an unberührten, zeitlich späteren Sitzungen erfolgen. Shadow hat eigene Zeitfenster und keine passenden simulierten Umkehrbuchungen. Eine gemeinsame Instrumentbezeichnung reicht für eine Verknüpfung nicht aus.

### Zeitlich gebundene Double-Play-Frage in Lernweg A

Nach verifizierter Paper-Forschung und der B-Zusatzstudie ruft die Aufnahme die [separate Auswertung](../../../scripts/ops/scheduled_double_play_study_v1.py) auf. Der [Leser](../../../scripts/ops/scheduled_double_play_source_v1.py) bindet an die B-Episoden, DDO-Pakete und Empfangsbestätigungen, Kontostände und die ursprünglichen Bücher. Er rekonstruiert den Scope mit den G17- und L10-Ownern. Die einzelnen Zustandsprüfsummen und der Endzustand müssen passen. Eine andere Anfangsreferenz, unklare Umkehrung, fehlende Belege oder eine abweichende Buchung lassen die Zusatzprüfung offen. Der offene Nachfolger liefert gegebenenfalls spätere Preise. Seine Entscheidungen bilden keine abgeschlossene Episode.

Die [Messung](../../../src/experiments/scheduled_double_play_v1.py) vergleicht Halten, Schließen und sofortige Umkehr am selben Endbuch. Jede hypothetische Position wird dort glattgestellt. Alte Menge, neuer Bedarf, Kontrakteinheit, Tiefe und Gebühren gehen in die Zahlungsströme ein. Die kleinere Schließung erhält ihren eigenen Buchpreis. Ausstieg ist Schließen minus Halten, Gegeneinstieg ist Umkehr minus Schließen. Beides gehört zu einer Entscheidung. Das gemeinsame Ende liegt beim ersten Buch ab 30, 60 beziehungsweise 180 Sekunden mit höchstens fünf Sekunden Abweichung. Für einen Halt gilt der letzte Empfang der ursprünglichen Eingaben, für eine Umkehr die Buchungszeit. Ungeklärtes Funding, fehlende Tiefe, Ablehnung, Verspätung und Sitzungsende sind eigene Ausfälle.

Eine günstigere Umkehr muss ab dem damaligen Mark nach Kosten positiv sein und Halten, Schließen sowie den im Fenster gebuchten Verlauf übertreffen. Bei einer tatsächlich späteren Umkehr vor dem Endbuch erscheint `LATER_TURN`, andernfalls `MISSED_IN_WINDOW`. Die nächste Buchbeobachtung und eine beobachtete Überschreitung der Schutzdistanz sind zusätzliche Hinweise. Eine vollständige alternative Handelsfolge ist damit nicht simuliert. Überlappende Fenster dürfen weder als einzelne Trades noch als summierbarer Gewinn ausgewiesen werden.

Der unveränderliche Sitzungsbeleg `double-play-study-v1.json` enthält die Messungen und ihren A- und B-Bezug. Der Report zeigt `double_play_study`. Für die Schätzung zählt chronologisch je Horizont das erste messbare Fenster ohne Überlappung. Paper 2 bildet getrennte Häufigkeiten nach Seite, Aktion und Ziel sowie bedingte Häufigkeiten nach Spanne und Anteil der Scope-Distanz. Paper 5 vergleicht die quadratischen Prognosefehler mit dem letzten passenden, vor Erstellung des Laufs gespeicherten Paper-2-Plan. Gleiche Revision, Entscheidungskonfiguration, Kostenregel und Einheiten bleiben erforderlich. Die Rotation ist zulässig. Keine passende Gruppe bedeutet fehlende Prognose. Wiederholung liest Originale und Belege erneut. Ein Konflikt sperrt das Zusatzresultat. Die bestehende Zulassung, GVEF und die vier Slots bleiben unverändert.

[Prüffälle](../../../tests/ops/test_scheduled_double_play_v1.py) decken die Ausführungsanteile, Zeitgrenzen, Kosteneffekte, fehlende Quellen, Trennung der Rollen und Wiederholung ab. Für die bereits eingesehene historische Paper-5-Sitzung bleibt nur der beschreibende Vergleich zulässig.

Für den Paper-2-Studienplan und das Wechselmodell gilt derselbe Stichtag. Die interne Einfrierzeit und beide Dateizeiten müssen vor der Erstellung des Paper-5-Laufs liegen. Die letzte Inhaltsänderung darf höchstens so spät wie die letzte Metadatenänderung sein. Der Leser bindet die ausgewählten Daten an eine unveränderte, einfach verlinkte Datei am endgültigen Pfad. Eine erst später verlinkte oder wiederhergestellte Datei mit erhaltener Inhaltszeit scheitert mit `TURN_PLAN_CLOCK` oder `TURN_MODEL_CLOCK`. Das gilt auch beim erneuten Prüfen. Eine spätere reine Metadatenänderung kann den Nachweis ebenfalls ungültig machen. Die Prüfung setzt eine gemeinsame verlässliche Uhr und vertrauenswürdige lokale Dateisystemmetadaten voraus.

Innerhalb des vertrauenswürdigen Lernspeichers prüft der Leser auch den Sitzungsordner. Er öffnet die Datei relativ zum festgehaltenen Ordner und vergleicht dessen Identität und Metadatenzeit am endgültigen Pfad erneut. Die Metadatenzeit des Ordners muss ebenfalls strikt vor dem Stichtag liegen. Damit sperren auch ein später verschobener oder zurückgebrachter Ordner und ein Wechsel während der Prüfung. Selbst ein nachträglich angelegter anderer Eintrag in derselben Sitzung kann den Nachweis ungültig machen. Einträge anderer Sitzungen ändern ihn nicht.

### Reproduzierbare Dezimalrechnung

Paper-Buchung und Kontorücklesung, die Prüfung und Lernaufnahme der
Paper- und Shadow-Originale sowie die
planmäßige Wirtschafts- und Wechselstudie rechnen lokal mit 28 signifikanten
Stellen und Rundung zur nächsten geraden Endziffer bei Gleichstand
(`ROUND_HALF_EVEN`). Damit bleiben auch periodische Quotienten wie der Spread
in Basispunkten bei späterer Wiederholung identisch. Der aufrufende
Dezimalkontext bleibt erhalten. Abweichende Kontostände und Studienbelege
werden weiterhin strikt abgewiesen. Historische Originale werden nicht umgerechnet.

### Späterer Entscheidungsverbrauch in Paper 5

Nach bestätigter regulärer Aufnahme und Wirtschaftsprüfung liest die [Studie](../../../scripts/ops/scheduled_double_play_study_v1.py) den Kernplan jeder Episode erneut. Sie verbindet die Eintrittsentscheidung über Episode und Quellbeleg mit dem gebuchten L10-Ausstieg. Das Vorzeichen des Episodenergebnisses beantwortet die Frage nach der zusätzlichen Wiedereröffnung nicht. Dafür zählt die Differenz zwischen Drehen und Schließen nach Gebühren am gemeinsamen 60-Sekunden-Buch. Die bestehenden Grenzen für Buchzeit, Tiefe und Funding gelten weiterhin.

Paper 2 speichert je Sitzung `turn-net-60-v1.json`. Je Zielseite zählen die chronologisch ersten überlappungsfreien, unmittelbar gebuchten und messbaren Wechsel. Der Mittelwert der Differenzen je damaligem Zielnominal wird einmal vollständig und einmal ohne den jüngsten Beitrag festgehalten. Ein leeres Teilmodell liefert keine Wahl. Die getrennte Häufigkeitsstudie bleibt erhalten.

Der [Beobachter](../../../src/ops/bounded_peaktrade_system_composition_v1/scheduled_turn_observer_v1.py) lädt beim Öffnen des Paper-5-Schreibers die jüngste zur Revision und zum konkreten Instrument samt Vertrags- und Kostenbindung passende Fassung aus Paper 2. Sie muss bereits vor Erstellung des neuen Laufs gespeichert sein. Beim ersten Scopewechsel bestimmt der Beobachter vor der Größenberechnung die Forschungswahl für beide Varianten. Ein positiver Anteil ergibt Drehen, sonst Schließen. Die spätere Multiplikation mit dem positiven Zielnominal dient der Umrechnung in Kontowährung. Die Wahl geht an keinen Order-, Kapital- oder Positionspfad.

Beim ersten Abruf übernimmt der DDO-Puffer die Prüfsumme des vollständigen Abrufbelegs zusammen mit dem zugehörigen Paket. Der Hintergrundschreiber versucht genau einmal, sie im Verzeichnis `slot5-ddo` als `turn-read-60-v1.sha256` exklusiv abzulegen. Die Ausführung wartet darauf nicht. Beim Beenden speichert der Schreiber den Abrufbeleg unter `turn-read-60-v1.json`. Bei Abbruch kann dieser Beleg fehlen. Es gibt keine nachträgliche Ersatzwahl.

Für die Bestätigung müssen die Prüfsumme und beide Dateisystemzeiten zum Abruf passen. Es gilt `read_ns ≤ mtime_ns ≤ ctime_ns < Fillzeit in ns`. Die Fillzeit stammt aus der geprüften Paper-Buchung. Beim Vergleich beider Varianten werden Einfrierzeit des Modells, Marktbeobachtung, Abruf, Fill und Handelsfrist in ganzen Nanosekunden verglichen. Ein Abruf genau bei Beobachtung oder eine Nanosekunde vor dem Fill ist zeitlich zulässig. Gleichzeitigkeit mit dem Fill ist ausgeschlossen. Die Umrechnung verwendet die aufgezeichneten Sekunden ohne zusätzliche Rundung. Die Originalbelege behalten ihre Zeiteinheiten. Die Prüfung setzt eine gemeinsame verlässliche Systemuhr und vertrauenswürdige lokale Dateisystemmetadaten voraus. Sie ist keine externe Zeitbeglaubigung. Ohne rechtzeitigen Nachweis bleibt der Abruf `UNVERIFIED_READ` mit `MISSING_WITNESS` oder `WITNESS_CLOCK`. Das betrifft auch verspätete Hintergrundschreiber und ältere Einzelbelege. Bei abweichendem Inhalt oder umgeleiteten Dateien scheitert die Prüfung. Wiederanlauf und Kaltstart erzeugen keinen Ersatznachweis für das alte Paket.

Die Lernaufnahme prüft die Ausgangsversion und den ersten Wechsel gegen die Originale, einschließlich Marktdaten, Abrufzeit und Fill. Eine Ausführung nach erneutem Anlauf bleibt ausgeschlossen. Das Ergebnis steht in `turn-comparison-60-v1.json` und unter `double_play_study.turn_decision`. Nur `CONSUMED` bestätigt die gelesene Schätzung. Bei fehlendem Vergleichswert bleibt die Änderung offen. Ein unmessbares Folgefenster bleibt auch bei bestätigtem Abruf ungemessen. Der Vergleich endet am ersten Wechsel und begründet weder eine unabhängige Qualitätsabnahme noch eine produktive Freigabe.

### Technische Fragen aus Testnet

Der [technische Leser](../../../scripts/ops/review_slot3_scope_for_learning_v1.py) verwendet auf der isolierten Leserseite ausschließlich die [bestehende C-Übergabe](SLOT3_TESTNET_DIAGNOSTICS_V1.md) und die bereits abgeglichenen Berichte. Vor dem Lesen müssen ein sauberer, zur Übergabe passender Commit, eine aktuelle Bereitschaftsmeldung, ein schreibgeschützter Eingang und eine vollständige Belegkette vorliegen. Nur die letzte Fassung je Sitzung wird betrachtet. Ein fehlender Abschluss bleibt offen. Eine Sitzung ohne Einstieg liefert keine Halteentscheidung.

```bash
./scripts/pt -B -m scripts.ops.review_slot3_scope_for_learning_v1 --approved-sha "$APPROVED_SHA"
./scripts/pt -B -m scripts.ops.review_slot3_scope_for_learning_v1 --probe
```

Der erste Aufruf kontrolliert die Reihenfolge, die laufende Referenz, den Abstand, den Reset und die Zuordnung zur bestätigten Gegenposition. Die Zeit zwischen Wechseln stammt aus den Börsenzeiten. Bei einer Lücke oder einem Verbindungswechsel ist ein Sprung über die Grenze nicht durch aufeinanderfolgende Eingänge belegt. Eine nachgerechnete Dezimalberührung hat keine Schaltbefugnis. Das Feld `learning_a_review` enthält nur technische Fragestellungen. Es gibt keinen automatischen Import, keine Wirtschaftsprüfung für Testnet und keine Trainings-, Validierungs- oder Freigabewirkung.

Der zweite Aufruf prüft ausschließlich kontrollierte Eingaben beider Richtungen mit dem kanonischen Core. Unter `disagreements` stehen Unterschiede zwischen Dezimalvergleich und Core-Rechnung. Der Rückgabecode bei diesem Aufruf bestätigt die Durchführung. Die [Tests](../../../tests/ops/test_review_slot3_scope_for_learning_v1.py) verwenden abgeschlossene Offline-Simulationen einschließlich Unterbrechung und prüfen unter anderem veränderte Grenzen, Belege und Positionen.
