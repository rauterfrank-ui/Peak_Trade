# Stunde null 04b · Getrennte Prüfung ohne Ausführung

Der Offline-Leser in `src/learning/stunde_null_flat_v1.py` prüft bereits vorliegende, separat verankerte Vergleiche. Keine Anbindung an einen Scheduler, an N1 oder an die Orderstrecke. Keine Änderung der Strategien oder Parameter. Die vorhandenen Paper-Owner arbeiten beim Replay mit temporären Simulationen. Aktiver Capture und ein gesetzter N1-Kontext sperren das Lesen.

## Eingänge und Reihenfolge

1. Der Aufrufer bindet die Registrierung vor dem ersten Fall unabhängig an den Plan. Sie umfasst Schema, Paper-Lane, Revision und das vom Originalbesitzer berechnete Profil aus Slot, Kontrakt und Policy. Ein zweiter festgehaltener Beleg bindet Registrierung, Zeitplanquellen, vollständige Beobachtungsreihen und Vergleich. Die Hashwerte sind keine Authentifizierung der liefernden Stelle.
2. Der Leser vergleicht den rekonstruierten Plan mit der Registrierung, die vollständigen Sitzungen mit der jeweiligen Phase und die Laufkennung einschließlich Revision mit der Zeitplanidentität. Eine manuelle Sitzung, ein anderes Profil oder fremde Tapes dürfen keine Vergleichswerte beitragen. Mindestens drei Entwicklungssitzungen, zwei Vergleiche und zwei Wiederholungen pro Plan. Die beiden Paper-Pläne bleiben getrennt.
3. Der Originalleser prüft jeden Marktpunkt. Der vorhandene Modellleser reproduziert Entwicklungsbeobachtungen, Startbelege und beide benachbarten Schätzungen. Der Paper-Replay im Modus `verify_existing` verlangt vorhandene Originale. Fehlende Dateien werden im Fallverzeichnis nicht repariert. Der Leser gibt keine Modelle zum Training frei.
4. Eine Entscheidung referenziert den vorherigen Kontostand. Die nächste Kontobuchung referenziert genau diese Entscheidung. Ein armübergreifender Vergleich erfordert denselben ursprünglichen Ablehnungsbeleg, Kartenversion, Zeitpunkt, Richtung, Menge, Eingänge und Kosten. Abweichungen bleiben ungepaart.

## Semantik und Messbuch

| Nachweis | Bedeutung |
|---|---|
| OBSERVE / NO_ACTION | Beobachten und keine Aktion sind getrennte Originalausgänge. |
| WAIT | Eigene Vergleichsentscheidung oder Wartekontrolle. |
| REJECTED_ENTRY | Der Paper-Owner hat einen gerichteten, im Original blockierten Kandidaten mit Entscheidungsquelle identifiziert. Ein fehlender Forecast ohne konkrete Richtung oder eine bloße Vorprüfung genügt nicht. |
| HOLD | Eine simulierte Position war vor und nach dem Schritt vorhanden. Der Orchestratorabschluss HOLD_CLOSED allein belegt keine Position. |
| NO_FILL | Wiedergespielte Einstiegsentscheidung mit Versuch und dokumentierter Blockade ohne Buchung. Schweigen und unklare Rückmeldung bleiben offen. |
| SIMULATED_OPEN / SIMULATED_CLOSE | Tatsächliche Buchung im isolierten Vergleichsarm. Keine Aussage über eine Ausführung der ursprünglichen Ablehnung. |

Die Messzeit beginnt am Entscheidungsschnitt, nicht an einer späteren Buchung. Mark und Buch müssen das Ziel erreichen und innerhalb der gebundenen Nachlaufzeit bekannt sein. Der erste passende Rücklauf zählt. Fehlende, verspätete oder offene Messungen erzeugen keinen Nullwert. Das Messbuch schließt gruppenübergreifend innerhalb eines Plans Überschneidungen bis zur letzten Buchungszeit und wiederverwendete Ausstiegsbücher aus. Die zwei Vergleichsarme teilen eine Beobachtung. Sie zählen nur einmal.

Die Bruttoveränderung und die Kosten des späteren Gegenbuchs stammen vom bestehenden Owner. Das hypothetische Netto in der gebundenen Quotewährung bleibt getrennt vom simulierten Konto. Eine ausgebliebene Ausführung ist kein realisierter Gewinn oder Verlust. Spätere Beobachtungen überschreiben keine ursprüngliche Entscheidung. Die Bewertung ist kein Trainingsziel.

`project` bindet das vollständige Wegeregister und markiert ausschließlich die Erstbezüge von 04b. Die Tests in `tests/learning/test_stunde_null_flat_v1.py` verwenden isolierte synthetische Quellen. Die lokale Prüfung ersetzt keinen regulären LEARNING-Übergang.
