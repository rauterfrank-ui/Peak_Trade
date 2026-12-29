# Vor 12b · Ein Instrument, fünf Rollen im Schedule

Ergänzung zur [Schedule-Automatik](Schedule-Automatik.md) und zur [öffentlichen Frage auf Slot 3](OeffentlicheSlot3Frage.md). Dieser Weg gilt für LEARNING in einer vorbereiteten Offline-Kopie. Keine Änderung der Handelsbelegung, kein Testnet-Auftrag, kein Dienststart und keine Live-Befugnis. Das unabhängige Veto, die Pausen und die bisherigen Prüfungen für den schnellen N1-Wechsel bleiben bestehen.

## Einstieg und Verantwortung

`scripts/ops/offline_schedule_cycle_v1.py` nimmt wie bisher Leser für Tagesimpuls, Beobachtung, Wartezeiten, Veto und unabhängige Prüfung entgegen. Für den gemeinsamen Fall ist `Readers.episode` ein `FiveRoles(source, accept, reply)` aus `src/learning/stunde_null_schedule_roles_v1.py`. Der bestehende Aufrufer für eine Einzelmessung bleibt separat verfügbar. Eine bereits verteilte Frage kann nicht als Einzelfall fortgesetzt werden.

1. `source` ist ein `JournalEpisode` mit vorbereitetem, unabhängig mandatiertem 07a-Beleg. Die öffentliche Quelle muss zum Aufruf verfügbar sein. Der Tagesentwurf bindet vorab den Kontrakt, die messende Rolle und unter `criteria.comparison` denselben Vergleichsprüfwert wie der Plan von 07a. Die ursprüngliche Nominierung, das Ranking, die Veröffentlichung und die öffentliche Beobachtung bleiben bei 07a. Es gibt keine automatische Ersatzwahl.
2. Nach bestätigtem Signal liest `public_bundle` die gemeinsame Frage. Ihr Kenntniszeitpunkt liegt ab Erzeugung des Laufs und vor dem ursprünglichen Stichtag. Erst nach Stichtag und Signalempfang steht die Verteilung fest. Alle vier Aufgaben tragen Lauf, Versuch, Revision über die Laufidentität, Entwurf, gemeinsame Frage, Rollenpaket, öffentliche Quittung, Vergleich und Auswahlregel. Jede Aufgabe enthält nur die eigene Auswertungssicht und die öffentliche Herkunft.
3. `accept(task)` stellt die versiegelte Aufgabe an genau diese Rolle zu und gibt den konsumierten Prüfwert zurück. Bei fehlender Bestätigung bleibt die Rolle offen. Die Zustellung muss nach Aufgabenprüfwert idempotent sein, auch bei Abbruch zwischen Verbrauch und Ablage der Bestätigung. Nach bestätigter Zustellung wird dieselbe Aufgabe nicht erneut versendet.
4. Der getrennte Offline-Empfänger ruft im Kontext derselben Kopie während PREPARING `bind_task(task, run, slot, binding, veto=...)` auf. Die Konfiguration in `binding["config"]` muss zur eigenen Sitzung, Lane, Oberfläche und zum kanonischen sowie nativen Kontrakt passen. Sie enthält unter `n5_source.selection_digest` die eigene ursprüngliche Auswahl. Die Funktion speichert den Prüfwert der Bindung. Der Empfänger verwendet die zurückgegebene Bindung für seinen Übergang nach STARTING. Diese Bibliothek startet keinen Slot. Die Rollen dürfen keine fremden Belege umbenennen oder die Handelszuordnung verdoppeln.
5. `reply(task)` liefert bei RETURNED die zum Auftrag gehörige, separat belegte Antwort oder `None`. Erwartet werden das versiegelte Objekt und sein unabhängig verwahrter Prüfwert. Der Inhalt ist `dict(task=task["sha256"], row=row, authority="NONE")`. Die Zeile stammt vom zuständigen Auswerter. Der Verbraucher prüft sie gegen Journal, gespeicherte Bindung, Quellarchiv und reguläre Zulassung. Das bloße Erzeugen eines neuen lokalen Prüfwerts bestätigt keine externe Herkunft.
6. Bei `WAIT_ROLES` enthält `pending` die offenen Aufgaben und `received` die bereits geprüften Rollen. Eine neue externe Meldung kann den Weg über `follow_day` oder `resume_day` fortsetzen. Bereits bestätigte Rückgaben werden erneut gelesen. Ein geänderter oder verlorener Ursprung, eine Sperre oder ein unklarer Zustand dürfen keine Freigabe auslösen.

## Was als Rückgabe zählt

| Rolle | Eigener Eingang | Eigene Rückmeldung |
|---|---|---|
| 3 | Explizit gewählter und veröffentlichter Kontrakt | Öffentliche Frage und Kenntnisbeleg. Im Viererjournal bleibt der technische Platz NOT_REQUESTED. |
| 1 und 4 | Jeweils eigene Shadow-Entscheidung nach Auftragsbindung | Eigene zwei abgeschlossene O4-Stunden, logarithmische Rendite und Zeitraum. 1 ist Referenz, 4 Kontrolle. |
| 2 und 5 | Jeweils eigenes simuliertes Buch mit vollständigem Episodenverzeichnis | Realisiertes Ergebnis, Gebühren, Funding, bereits im Fill enthaltene Slippage, Nettoergebnis und Währung. 2 ist Referenz, 5 Kontrolle. |

Die vier Verbraucher verwenden eigene Sitzungen, Entscheidungs- und Quellbelege sowie Lernquittungen. Für jedes Paper-Buch wird die vollständige Liste geschlossener Episoden gegen den ursprünglichen Archivleser geprüft. Die erste geschlossene Episode nach ursprünglichem Entscheidungszeitpunkt wird verwendet. Bei Gleichstand entscheidet der stabile `review_key`. Alle Schlüssel bleiben im Beleg. Das offene Nachfolgegeschäft ist ausgeschlossen. Eine abgelehnte Wahl wird nicht durch einen späteren Gewinner ersetzt. Logarithmische Renditen und Geldbeträge werden nicht miteinander verrechnet.

## Rückweg

Die Kopie speichert unter `s4-roles` je Lauf Verteilung, Annahmen, Bindungen und Rückgaben. Erst nach vier getrennten Zulassungen und der öffentlichen Quittung entsteht `complete.json`. Die Prüfung 01a verlangt vier passende OBSERVED-Einträge. Der technische Platz 3 bleibt TOPOLOGY_ONLY. Seine öffentliche Frage wird separat belegt. Der Prüfer erhält zusätzlich zu den zehn Forschungsantworten die gemeinsamen Rückmeldungen unter `role_returns`. Der Forschungsweg verwendet genau die vorab gewählte Rolle. Die anderen Messungen bleiben unabhängig rücklesbar.

Bei Fortsetzung werden die Bindungen, Journalzustände und Quittungen kontrolliert. Vor dem endgültigen Abschluss werden öffentliche Quelle, Rollen und Messungen erneut zusammengeführt. `cycle.json` bindet den Prüfwert des gemeinsamen Ergebnisses unter `roles`. Ein Rollenabschluss ist kein wirtschaftliches Urteil. Ein HOLD des Kandidaten bleibt ein HOLD. Eine Folgemessung verbraucht eine Frage und zählt nicht als vier unabhängige Wiederholungen. Die gesonderten Folgewege 07b bis 07d behalten ihre jeweiligen Nachweise.
