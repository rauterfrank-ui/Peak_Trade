# Automatische Offline-Forschung für vier geplante Testsitzungen

Der [Forschungsprozess](../../../scripts/ops/scheduled_learning_research_v1.py) verarbeitet zugelassene Fälle aus der [Lernaufnahme](ADMIT_SCHEDULED_LEARNING_V1.md). Seine Ausgabe ist ein geprüfter Forschungsbeleg je Messfall. Die Ausführungsberechtigung bleibt NONE.

## Betriebsweg

Nach der Integration laufen Empfänger, Lernaufnahme und Forschungsprozess aus demselben sauberen, freigegebenen Checkout in getrennten Prozessen. Der folgende Aufruf ist für den zusätzlichen Dienst bestimmt. Die normale Lernaufnahme bleibt parallel aktiv, damit eine rechenintensive Auswertung die zeitkritische Shadow-Aufnahme nicht verzögert.

```bash
./scripts/pt -B -m scripts.ops.admit_scheduled_learning_v1 --approved-sha "$SHA" --research --serve
```

Ohne Dauerbetrieb erfolgt eine Abfrage. Zwischen den Abfragen liegen 60 Sekunden. Der Prozess verwendet das lokale Auftragsjournal und die lesende GitHub-Verbindung. Er prüft Revision, Pause und Empfängerstatus vor der Verarbeitung und erneut nach der öffentlichen Marktaufnahme. Eine Pause verhindert die nächste Verarbeitung am Prüfpunkt. Eine laufende native Berechnung hat keinen sofortigen Abbruch über diese Datei. Der Prozess startet keine Testsitzungen, erteilt keine Permits und schreibt keine Handelsparameter.

## Vom Zeitplan bis zur Forschungsfrage

1. Der erfolgreiche GitHub-Zeitplanlauf liefert die Identität für den [Empfänger](SCHEDULED_TEST_SLOTS_V1.md). Die vier Starter erhalten ihre Instrumente aus der N5-Auswahl. Die 3.600 Sekunden Startfrist, die 7.200 Sekunden Sitzung und die fachlichen Messhorizonte bleiben voneinander getrennt.
2. Die [Vorprüfung](PREPARE_SCHEDULED_LEARNING_V1.md) bindet Run, Sitzung, Lane, Instrument, ursprüngliche Entscheidung und bestätigte Rückkehr. Nur vorhandene Abschlüsse der Lernaufnahme kommen infrage. Die Originalübergabe wird nochmals aus ihren Quellen geprüft. Ihre vollständige Übereinstimmung mit dem gespeicherten Abschluss ist erforderlich. Ein kopierter Export, ein manuelles Archiv oder ein Testnet-Ergebnis reicht nicht aus.
3. Shadow 1 und 4 binden den logarithmischen Return aus zwei vollständigen Mark-Stundenkerzen an die erste Entscheidung. Paper 2 und 5 binden den simulierten Netto-PnL einschließlich seiner Quotewährung an die geschlossene Episode. Ein fehlender Fill, eine offene Folgeposition oder ein unvollständiges Fenster erzeugen keinen Forschungsauftrag. Ein Slotwechsel oder eine Wiederholung vermischt keine Fälle.
4. Der Inhaltsdigest des Lernexports bindet den Forschungsauftrag und die Abstammung der Experimentidentität. Das Instrument bestimmt die Marktdaten. Der gemessene Slotwert bleibt als Originalbeleg erhalten. Er ist weder die Zielfunktion des Backtests noch eine Abweichung eines später erzeugten Kandidaten. Der Prozess interpretiert das Vorzeichen eines Returns oder PnL nicht als Anweisung zur Parameteränderung.

## Marktfenster und Vergleichsbasis

Die Stichprobe ist der volle UTC-Tag unmittelbar vor dem Datum der ursprünglichen GitHub-Erstellung. Der Prozess verwendet das gebundene lineare Instrument, dessen ursprünglichen Index und die vier öffentlichen Serien OHLCV, Mark, Index und Funding. Der Abruf speichert Seiten, Anfrageparameter und Inhaltsprüfsummen. Er verlangt 1.440 eindeutige finale Minuten je Kerzenserie, Funding zum Tagesbeginn und die bestehenden Prüfungen der wirtschaftlichen Datenaufbereitung. Fehlende oder nicht unterstützte Instrumente bleiben gesperrt. BTC folgt der gemeinsamen Vorauswahl. Der Scheduler darf einen linearen BTC-Kontrakt nur mit der erneut geprüften Originalzulassung verarbeiten. Die Kennung der Forschungszulassung bindet den vollständigen Kontrakt an den Lernexport. Jede Messung und ihr Wiederlesen erfordern denselben Fall. Ein anderer Verfall, ein anderer Lernexport oder eine kopierte Kennung genügen nicht. Der generische Forschungsweg, XBT, historische Ausschlüsse und die separate Testnet-Zulassung bleiben unverändert. Auch datierte Kontrakte benötigen die geforderte Funding-Historie. Es gibt keinen Ersatz durch den festen Markt des unabhängigen GitHub-Laufs.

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
