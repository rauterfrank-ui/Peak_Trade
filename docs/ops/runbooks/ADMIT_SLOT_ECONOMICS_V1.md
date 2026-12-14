---
docs_token: DOCS_TOKEN_ADMIT_SLOT_ECONOMICS_V1
authority: DEVELOPMENT_DELTA_ONLY
runtime_authorization_effect: NONE
---

# Lernkreislauf B · Zulassung von Originalquellen

Phase 2 des [Bewertungsvertrags](../specs/SCHEDULED_SLOT_ECONOMICS_OBSERVATION_V1.md) endet beim wieder eingelesenen Quellenbeleg. Der [Verbraucher](../../../scripts/ops/admit_slot_economics_v1.py) verarbeitet eine explizite Run-ID. Er startet keine Slots. Die Ausführung ist bislang lokal getestet und an keinen Scheduler angeschlossen.

## Voraussetzungen und Aufruf

Im sauberen Checkout der vom Empfänger verwendeten aktuellen GitHub-main-Revision mit einem erfolgreichen Scheduler-Lauf prüfen.

```sh
./scripts/pt -m scripts.ops.admit_slot_economics_v1 --run-id "$RUN_ID" --revision "$REVISION"
```

Die Vorschau liest GitHub und lokale Originale. Nur der zusätzliche Schalter `--admit-b` fordert die Speicherung in B an. Ein lokaler Entwicklungsstand erfüllt die Revisionsprüfung nicht. Die vorhandenen Freigaben der Starter werden gegen die ursprüngliche Bindung geprüft. B erteilt keine neue Startfreigabe.

1. Aktuellen Empfängerstatus (höchstens 180 Sekunden alt), Pause, Pfade, Revision, Budget (25 USDC), Auftrag, Startfrist (3.600 Sekunden) und Sitzungsdauer (7.200 Sekunden) prüfen. Die Startfrist hat keine Ausstiegswirkung.
2. Journal lesend öffnen. Die vorhandene [Quellenprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py) prüft Rückgabe, Generation, Auswahl und ursprüngliche Zuordnung. B verwendet weder eine A-Zulassung als Freigabe noch einen A-Review als Stichprobe. Änderungen am gemeinsamen Prüfer erfordern erneute B-Tests.
3. Je Slot Quelle und Zeitfolge prüfen. Das Instrument folgt der belegten Auswahl. Slot 3 und Live sind ausgeschlossen.

| Slot | Forschungszweck | Zulässige Beobachtung |
|---|---|---|
| 1 Shadow | Bewegungspotenzial entwickeln | Bestätigte DDO-Entscheidungen und zugeordnete Marktdaten |
| 2 Paper | Simulierten Nettoertrag kalibrieren | Geschlossene Episoden mit belegten Ausführungen |
| 4 Shadow | Übertragbarkeit prüfen | Eigene Entscheidungskette und eigene Instrumentbindung |
| 5 Paper | Simulierten Nettoertrag validieren | Eigene Abschlüsse und Kosten |

Shadow trennt Ereignis, Empfang, Verfügbarkeit und Entscheidung. Die Reife der O4-Messung in A bestimmt keine B-Messung. Paper addiert vorzeichenbehaftetes Funding zum realisierten Ergebnis und zieht Gebühren ab. Im Ausführungspreis enthaltene Slippage wird einmal berücksichtigt. Offene Nachfolger bleiben außen vor. Gleichzeitige Beobachtungen desselben Instruments können abhängig sein. Die spätere Validierung muss Überschneidungen vor der Aufteilung prüfen.

## Ergebnis und Wiederholung

Unter `~/.local/state/peak_trade/` liest B aus `scheduled-test-slots-v1` und schreibt ausschließlich nach `scheduled-slot-economics-v1&#47;<Sitzung>&#47;<Schlüssel>.json`. Eine Datei `PAUSE` in einer der beiden Wurzeln sperrt die Prüfung. Der Speicher von A bleibt getrennt.

- `B_SOURCE_VERIFIED` bezeichnet die Vorschau. Erst `ADMITTED_B_OFFLINE_SOURCE` bestätigt das Wiederlesen unter Sperre. Der Schlüssel bindet Zweig, Vertragsversion, Lauf, Sitzung, Slot, Oberfläche und Zweck. Belegdigest und erste Kenntniszeit bleiben bei identischer Wiederholung erhalten.
- Fehlende Rückgabe, fehlender Fill, offene Position oder gesperrtes Paper liefern keinen Lernbeleg. Immer den Status je Slot und das Feld `admitted` prüfen. Ein erfolgreicher Prozess allein bestätigt keine vier Zulassungen.
- Bei `BLOCKED` den Grund des Slots prüfen. Ein Konflikt überschreibt keinen Beleg. Globale Fehler stoppen die Serie. Nach Behebung dieselbe Run-ID erneut prüfen. Keine Originale umschreiben.

Die Quellenzulassung erlaubt ausschließlich Offline-Forschung. Eigene Messfenster, Kalibrierung, unabhängige Validierung, GVEF, Reality Gap und jede Regeländerung liegen außerhalb dieser Stufe. Vor Aktivierung den Parallelbetrieb mit identischen A-Ergebnissen und unabhängigen Ausfällen nachweisen.

## Lokale Prüfung

```sh
./scripts/pt -m pytest -q tests/ops/test_admit_slot_economics_v1.py
```

## Phase 2B · Isolierter Vergleich mit Lernkreislauf A

Der [Paralleltest](../../../tests/ops/test_slot_economics_parallel_v1.py) verwendet temporäre Verzeichnisse. Er legt eine gemeinsame Testserie an und verbietet jeden weiteren Starteraufruf nach dem Aufbau. Für A wird der Referenzspeicher zur Seite gelegt. Der Vergleich beginnt wieder mit einem leeren A-Speicher am gleichen Pfad. Die beiden Durchgänge erhalten dieselben Ausgangsbelege, simulierten Zeiten und Forschungsdaten.

| Prüfschritt | Erwarteter Befund |
|---|---|
| Vor Ende der O4-Fenster | A hat vier abgeschlossene Paper-Episoden und zwei wartende Shadow-Fenster. B kann die vier Quellen prüfen. |
| Nach Fensterende | A verarbeitet zwei Shadow-Logrenditen und vier simulierte Paper-Ergebnisse. Der Vergleich umfasst Review-IDs, Kenntniszeit, Herkunft, Lernexport und Optimierungszulassung. |
| Rückstau bei B | Während B die eigene Schreibsperre hält, beendet A den Durchlauf. Die Freigabe der B-Sperre erfolgt erst danach. |
| Erneuter Import bei B | Vier B-Quellenbelege bleiben unverändert. Die zwei Paper-Belege enthalten je zwei Episoden. Shadow enthält keine aus A übernommene Zielgröße. |
| Optimierung und Rückmeldung | Beide Durchgänge vergleichen sämtliche sechs zurückgelesenen Forschungsketten einschließlich Meta, GVEF, Messungen und Reality Gap. Während der Kursabfrage beginnt ein weiterer B-Import. |
| Störung während einer aktiven A-Zulassung | Eigene Pause, abweichende Auftragsfreigabe, fremde Run-ID und Speicherumleitung sperren B. Ein simulierter Abbruch nach dem ersten dauerhaften Schreiben lässt sich ohne doppelten Beleg wiederholen. A behält alle sechs Zulassungen. |

Die synthetischen Testspannen erzeugen gezielt zwei verschiedene Urteile. Die Prüfung erwartet für die Slots 1 und 2 eine abgelehnte Abweichung und für 4 und 5 eine Abweichung innerhalb der Toleranz. Die wirtschaftliche Freigabe bleibt bei allen Fällen gesperrt. Daraus folgt keine Bewertung der Instrumente oder der Slotqualität.

Der Test führt N5-Zuordnung, SQLite-Journal, Vorprüfung, DDO-Auswertung, LearningState, Export, Optimierungsannahme und Forschungsrückgabe lokal aus. GitHub, Starter, Marktbeobachtung, Archivleser, Cursor-Decodierung und Zeitquellen sind kontrollierte Testeingaben. Die Beobachtung beginnt bei den gelieferten Entscheidungen. Eine erneute Berechnung der Handelsentscheidungen durch N1, Double Play oder Dynamic Scope ist nicht Teil dieses Tests.

Der Vergleich deckt zwei Threads in einem Prozess ab. Der simulierte Abbruch ist eine Ausnahme nach der Speicherung. Ausstehend sind ein separater Prozessneustart und ein Vergleich mit unveränderten echten Empfängerarchiven. Der Test belegt weder die Reife längerfristiger Lernfenster noch unabhängige Trainings- und Validierungsdaten oder einen Modellgewinn.

```sh
./scripts/pt -m pytest -q tests/ops/test_slot_economics_parallel_v1.py
```
