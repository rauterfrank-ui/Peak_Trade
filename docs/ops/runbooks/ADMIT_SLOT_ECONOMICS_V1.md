---
docs_token: DOCS_TOKEN_ADMIT_SLOT_ECONOMICS_V1
authority: DEVELOPMENT_DELTA_ONLY
runtime_authorization_effect: NONE
---

# Lernkreislauf B · Zulassung von Originalquellen

Phase 2 des [Bewertungsvertrags](../specs/SCHEDULED_SLOT_ECONOMICS_OBSERVATION_V1.md) endet beim wieder eingelesenen Quellenbeleg. Der [Verbraucher](../../../scripts/ops/admit_slot_economics_v1.py) verarbeitet eine explizite Run-ID. Er startet keine Slots. Die Ausführung ist bislang lokal getestet und an keinen Scheduler angeschlossen.

## Phase 2A · separate Kapitalmessung für Shadow 1

Das [Profil für Slot 1](../specs/B_CAPITAL_LANE_1_V1.json) konkretisiert die zusätzliche Simulation der Kapitalbindung. Der [Sitzungswriter](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/session_runtime_v1.py) ergänzt nur bei global zugewiesener LANE_1 mit passender independent_shadow_session eine Kopie des Zyklus um den Kapitalbeleg. Der Originalzyklus im Entscheidungskern bleibt unverändert. Ereignis und Buchung werden in derselben Journalzeile geschrieben und vom bestehenden Manifest erfasst.

Das [separate Modellkonto](../../../src/ops/shadow_slot1_capital_v1.py) startet leer. Es prüft nach bestätigter Ausführung das ursprüngliche Budget, die FX-Richtung und den [Sizing-Vertrag](../../../src/ops/portfolio_capital_reservation_budget_v1/sizing_binding_v1.py). Für den neuen Bestand reserviert es innerhalb des geprüften total_capital_limit den dort als Reservierungsbetrag validierten Wert resulting_notional in der Quotewährung. Dies ist eine Modellannahme. Der Betrag ist weder gemessene Börsenmargin noch ein reservierter Betrag im ursprünglichen Shadow-Portfolio. Das Restbudget free gilt ausschließlich für diesen Modellrahmen. Es ist kein verfügbares Handelsguthaben. Die Größenentscheidung ist bereits gefallen. Vorlaufzeiten zwischen Planung und Ausführung werden nicht geschätzt.

- Bei direkter Umkehr ersetzt REPLACE die frühere ID und den Betrag in einem Vorgang. Kein doppelter Ansatz des gesamten Wechselumsatzes. Bei Teilabbau bleibt die Bindung konservativ bestehen.
- Nur ein bestätigter Ausstiegsfill mit passender Eröffnung, vollständig abgestimmter Fill-Liste und Nullbestand löst im Modell RELEASE_CONFIRMED_EXIT aus. Ein Wiedereinstieg erhält eine neue ID. Ein offener Endbestand bleibt rechts abgeschnitten.
- Die Messung reicht vom ersten bis zum letzten belegten Bridge-Rückgabezeitpunkt. Geordnete Checkpoints bestätigen auch unveränderte Bestände. Das Ergebnis in Quotewährung × Stunden verwendet die Bestände zwischen diesen Zeitpunkten. Die Buchungsuhr der Börse wird dabei nicht beobachtet. Die Zeit der späteren dauerhaften Zulassung steht separat im Beleg.

Der [B-Leser](../../../scripts/ops/slot1_capital_history_v1.py) spielt die Folge gegen die Originale nach und prüft sie gegen die Positionsaktionen. Die Vorschau zeigt slot1_capital mit Status SIMULATED oder UNAVAILABLE. Erst die explizite B-Zulassung schreibt bei erfolgreichem Rücklesen des ursprünglichen Shadow-v5-Belegs ein separates Kind im Unterordner capital-v1 derselben Sitzung. Der Schlüssel bindet den Elterninhalt, die Messgrenzen, das Manifest und die Profildefinition ohne synthetisches Beispiel. Ein neuer Versuch mit denselben Quellen liest dasselbe Kind. Ein fehlender oder fehlerhafter Kapitalbeleg liefert keine Zahl. Frühere Archive werden nie aufgefüllt.

simulated_bound_capital_hours ist vom Feld bound_capital_hours getrennt. Das ursprüngliche Portfolio führt weiterhin keine Reservierung. Seine Rendite verwendet eine andere Uhr. Kein Quotient aus diesen beiden Messungen, keine Freigabe für Slotvergleiche, A, Optimierung, Rotation oder Handel.

## Phase 2B · separate Kapitalmessung für Paper 2

Das [Profil für Slot 2](../specs/B_CAPITAL_LANE_2_V1.json) verwendet die erforderliche Anfangsmargin der simulierten Position am Mark der bestätigten Buchung. Die [Modellbuchung](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_capital_v1.py) belegt diesen Betrag im eigenen Modell bis zur nächsten bestätigten Umkehr. Das ist eine explizite Annahme für B. Die ursprüngliche Kontoführung und die verfügbare Einstiegsgröße bleiben unverändert. Das Modell misst weder die laufende Margin einer Börse noch eine Reservierung vor dem Fill. free_at_fill bezeichnet nur die Differenz zur simulierten Equity im Buchungszeitpunkt.

1. Bei einer ranggebundenen LANE_2 schreibt der [Erstkauf](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py) den zusätzlichen Beleg im selben unveränderlichen Datensatz wie den simulierten Fill. Er bindet Sitzung, Auswahl, Instrument, ursprünglichen Plan, Entscheidung, Zyklus, Währung und Accounting-Ergebnis. Paper 5 erhält dieses Feld nicht.
2. Bei einer [Umkehr](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) muss der gemeinsame Schließungs- und Eröffnungsfill zum ursprünglichen slot2_book und zur Nachfolgeposition passen. Die Reservierung wechselt atomar. Der Umsatz beider Seiten ist keine Margin. Eine Fundingbuchung fließt mit ihrem Vorzeichen in die bestehende Kontorechnung ein. Sie erzeugt keinen weiteren Reservierungswechsel. Beim Wiederanlauf wird die letzte gespeicherte Bindung mit der Buchungsfolge geladen. Ein fehlender Vorgänger wird nicht nachgebaut.
3. Der [B-Leser](../../../scripts/ops/slot2_capital_history_v1.py) prüft die versiegelte Folge gegen die Kontostände aller Episoden einschließlich des offenen Nachfolgers. Er verknüpft jeden Übergang mit den Rollen OPEN und CLOSE des [Ausführungslesers](../../../scripts/ops/slot_economics_execution_v1.py). Nur vollständig belegte Zeiträume zwischen dem ersten und dem letzten Fill gehen in die Summe ein. Die offene Gegenseite ist am letzten Fill bereits gebunden. Ihre weitere Dauer ist unbekannt. Das Sitzungsende ergänzt keine Zeit und löst keine Bindung auf.
4. Die Vorschau gibt slot2_capital separat aus. Ein erfolgreicher Import speichert ein eigenes Kind unter capital-v1 der Slot-2-Sitzung, nach Rücklesen des unveränderten Paper-v4-Elternbelegs. Schlüssel und Inhalt binden Profil, Messgrenzen, Archiv und Reihenfolge der Episoden. Fehler in der Zusatzmessung ergeben UNAVAILABLE. Die bisherigen Sperren bei fehlendem Fill, rein offener Position oder blockierter Sitzung bleiben bestehen.

simulated_bound_capital_hours steht in der Originalquotewährung mal Stunden. Shadow 1 bindet dagegen den vom Sizing geprüften Reservierungsbetrag und hat eine andere Uhr. Aus diesen Messungen darf kein gemeinsames Ertragsranking abgeleitet werden. Der Vergleich bleibt auf die bisher zugelassenen Kostenmerkmale beschränkt.

## Phase 2C · separate Kapitalmessung für Shadow 4

Das [Profil für Slot 4](../specs/B_CAPITAL_LANE_4_V1.json) gilt ausschließlich bei globaler Zuweisung und passender prepared_slot4_session. Das [Modellkonto](../../../src/ops/shadow_slot4_capital_v1.py) prüft beim Erstkauf zusätzlich die Slot-4-Positionssitzung. Beide Shadow-Modelle verwenden dieselbe [Rechenregel](../../../src/ops/shadow_sizing_hold_v1.py). Jede Sitzung führt ihren eigenen Bestand, ihre eigenen Bindungs-IDs und ihre eigene Ereigniskette. Die Preisbildung von Shadow 4 bleibt an die belegte Orderbuchausführung gebunden. Die simulierte Bindung folgt dem geprüften Sizing-Betrag in der Quotewährung. Sie ist keine gemessene Börsenmargin.

Der Sitzungswriter schreibt shadow_slot4_capital_v1 in die Kopie des Zyklus und übergibt genau diese Kopie an die Neustartprüfung. Der Entscheidungskern erhält keine Kapitalwerte. Bei einem Wiederanlauf rekonstruiert der Prozess die bisherigen Bindungen aus den ursprünglichen Eingaben. Für ortsabhängige Cap24-Verweise gilt die bereits vorhandene Prüfung des Inhalts. Ein Neustart allein löst keine Bindung auf.

Der [B-Leser für Shadow 4](../../../scripts/ops/slot4_capital_history_v1.py) liest nach der [Prüfung beider Verzeichnisse](../../../scripts/ops/scheduled_test_slots_v1/shadow_evidence.py) ausschließlich die fortgesetzte vollständige Zyklusfolge. Das Kind des v5-Belegs bindet bei Fortsetzung auch die Anzahl der ursprünglichen Zyklen, die Prüfsummen von Zykluspräfix und DDO, den letzten Fill, den Kapitalstand und die aktive ID an der Grenze. Jede Zeitspanne zwischen zwei Bridge-Rückgaben zählt einmal. Ein über die Unterbrechung fortbestehender Betrag ist eine Modellannahme. Die Zeit nach dem letzten Beleg bleibt offen.

Die [Auswertung](../../../scripts/ops/shadow_capital_history_v1.py) prüft vor der Speicherung die Positionsaktionen und den Elternbeleg. Ein fehlender Kapitalnachweis ergibt keine Zahl. Historische Sitzungen werden nicht ergänzt. Die Messung bleibt auf Lernkreislauf B beschränkt. Es gibt keine automatische Übernahme von Regeln aus Shadow 1 und keine Freigabe für Ertragsranking, Rotation oder Handel.

## Phase 2D · separate Kapitalmessung für Paper 5

Paper 5 dient der Validierung. Die [Messregel](../specs/B_CAPITAL_LANE_5_V1.json) gilt für die eigenständig zugewiesene LANE_5 mit passender independent_slot5_session. Der [Sitzungsstarter](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py) bindet vor der ersten Ausführung den Hash des Profils ohne synthetisches Beispiel in paper-profile.json. Eine ältere Sitzung erhält beim Wiederanlauf keine rückdatierte Regel. Die Bindung belegt die Definition der Messung. Sie bestätigt keine statistische Unabhängigkeit von Paper 2.

1. Bei bestätigter Eröffnung schreibt das [Modell für Slot 5](../../../src/ops/bounded_peaktrade_system_composition_v1/slot5_paper_capital_v1.py) seinen Beleg mit der Originalbuchung. Die [Berechnung](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_margin_event_v1.py) verwendet die erforderliche Anfangsmargin der neuen Position zum Markpreis des Fills in der Quotewährung. Sie führt keinen gemeinsamen Kontostand. Die 25 USDC sind die Budgetgrenze. Währungsumrechnung und tatsächlicher Einsatz bleiben getrennte Größen.
2. Die [Fortsetzung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py) stellt die letzte Bindung aus den eigenen Buchungen wieder her. Eine bestätigte Netto-Umkehr mit slot5_book beendet das alte Intervall und eröffnet das nächste mit neuer ID. Funding geht vorzeichenrichtig ins Konto ein. Es wechselt keine Bindung. Der letzte offene Nachfolger bleibt am letzten Fill gebunden. Seine weitere Dauer ist unbekannt.
3. Der [B-Leser für Paper 5](../../../scripts/ops/slot5_capital_history_v1.py) prüft Sitzung und unveränderte Messregel gegen das versiegelte Original. Die [Rekonstruktion](../../../scripts/ops/paper_capital_history_v1.py) prüft die eigene Folge aus Plan, Fill, Kontostand, Positionswechsel und Episodenrollen. Der Betrag unmittelbar nach einem Fill gilt bis zum nächsten bestätigten Fill. Die Summe wird in Quotewährung mal Stunden ausgewiesen. Es gibt keine Schätzung für die Zeit vor der Eröffnung oder nach dem letzten Fill.
4. Die Vorschau liefert slot5_capital. Erst die explizite B-Zulassung veröffentlicht nach Rücklesen des Paper-5-Elternbelegs der Version 4 ein separates Kind unter capital-v1 derselben Sitzung. Fehlende, vermischte oder widersprüchliche Kapitalbelege liefern keine Zahl. Die bestehenden Zulassungsbedingungen für geschlossene Episoden bleiben bestehen. Die Auswertung schreibt keine Parameter nach A, ins Ranking oder in die Handelslogik zurück.

Die Messung verwendet simulierte Anfangsmargin. Sie liefert keine beobachtete Börsenmargin. Die Kostenprüfung kennzeichnet gemeinsame Marktintervalle und den gemeinsamen Scheduler. Eine Freigabe zur Kalibrierung auf Validierungsfällen oder zu einem gemeinsamen Ertragsranking entsteht daraus nicht.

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

## Ertrag und Beobachtungszeit der vier Slots

Die [Kontobewertung](../../../scripts/ops/slot_economics_returns_v1.py) liegt für Shadow 1 und 4 ab Vertragsversion 5 und Paper 2 und 5 ab Vertragsversion 4 unter source.account_returns und im Slotergebnis. Für beide Paper-Slots endet der abgeschlossene Ertrag am Schließungsanteil des Umkehrfills. Die getrennte Kontobewertung enthält auch die Gebühr und die offene Bewertung der Nachfolgeposition. Die Zeitwerte beruhen auf den UTC-Zeitpunkten der Fills.

Ab dem ersten Fill misst marked die Veränderung des simulierten Vermögens bis zur letzten belegten Bewertung. closed_prefix endet beim letzten vollständigen Ausstieg. session_to_last_mark enthält auch die Wartezeit ab Sitzungsstart. Die zeitbereinigten Werte beziehen sich auf das belegte Anfangsvermögen und die tatsächlich beobachteten Sekunden. Bei fehlender Dauer gibt es keine Rate. Offene Positionen haben ohne vollständigen Schließungspreis einschließlich Gebühren keinen belegten ausführbaren Wert.

Die separate Kapitalzeit summiert je Intervall den im Modell gebundenen Betrag der linken Grenze multipliziert mit den verstrichenen Sekunden und teilt die Summe durch 3.600. Die Einheit ist Quotewährung mal Stunden. Weder ein Modellwert noch ein Zeitablauf erteilt Handels- oder Lernrechte.

## Ergebnis und Wiederholung

Unter `~/.local/state/peak_trade/` liest B aus `scheduled-test-slots-v1` und schreibt ausschließlich nach `scheduled-slot-economics-v1&#47;<Sitzung>&#47;<Schlüssel>.json`. Eine Datei `PAUSE` in einer der beiden Wurzeln sperrt die Prüfung. Der Speicher von A bleibt getrennt.

- `B_SOURCE_VERIFIED` bezeichnet die Vorschau. Erst `ADMITTED_B_OFFLINE_SOURCE` bestätigt das Wiederlesen unter Sperre. Der Schlüssel bindet Zweig, Vertragsversion, Lauf, Sitzung, Slot, Oberfläche und Zweck. Belegdigest und erste Kenntniszeit bleiben bei identischer Wiederholung erhalten.
- Fehlende Rückgabe, fehlender Fill, offene Position oder gesperrtes Paper liefern keinen Lernbeleg. Immer den Status je Slot und das Feld `admitted` prüfen. Ein erfolgreicher Prozess allein bestätigt keine vier Zulassungen.
- Bei `BLOCKED` den Grund des Slots prüfen. Ein Konflikt überschreibt keinen Beleg. Globale Fehler stoppen die Serie. Nach Behebung dieselbe Run-ID erneut prüfen. Keine Originale umschreiben.

Die Quellenzulassung erlaubt ausschließlich Offline-Forschung. Eigene Messfenster, Kalibrierung, unabhängige Validierung, GVEF, Reality Gap und jede Regeländerung liegen außerhalb dieser Stufe. Vor Aktivierung den Parallelbetrieb mit identischen A-Ergebnissen und unabhängigen Ausfällen nachweisen.

### Zeitfolge und erste Zustellung

Für die Slots 1, 2, 4 und 5 prüft B unter der Schreibsperre die Kenntniszeit `known_at_unix` vor der ersten Ablage und beim Wiederlesen. Die Quelle muss spätestens zu dieser Zeit zurückgekehrt sein. Ein zusätzlicher Kapitalbeleg unter `capital-v1` muss dieselbe Rückkehrzeit tragen und darf frühestens mit seinem Hauptbeleg bekannt sein. Gleichzeitige Kenntnis ist zulässig.

Die Nummer `first_attempt_seen` bezeichnet den Zustellversuch, in dem B den jeweiligen Beleg erstmals abgelegt hat. Sie ist eine positive ganze Zahl. Bei derselben Laufidentität gilt `Erstversuch Hauptbeleg ≤ Erstversuch Kapitalbeleg ≤ aktueller Versuch`. Eine spätere Nachlieferung darf den Hauptbeleg verwenden. Die Uhrzeit allein belegt diese Reihenfolge nicht.

- Bei `B_CLOCK_MISMATCH` vor der ersten Ablage bleibt der betroffene Dateipfad frei. Nach Prüfung der Uhr dieselbe Laufidentität erneut verarbeiten.
- Ein vorhandener widersprüchlicher Beleg bleibt unverändert und gesperrt. Die ursprüngliche Quelle, die Zustellversuche und die Zeiten getrennt prüfen.
- Betrifft der Fehler nur den Kapitalbeleg, bleibt der gültige Hauptbeleg nutzbar. Die Kapitalmessung meldet `UNAVAILABLE` und `persisted=false`. Dieser Status bestätigt keine gültige Speicherung und lässt offen, ob eine ältere Datei vorliegt.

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
