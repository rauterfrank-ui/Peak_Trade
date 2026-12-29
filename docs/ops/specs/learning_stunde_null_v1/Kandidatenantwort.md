# 09b · Minuten und Rückgabe des Kandidaten-Shadow

Die Schnittstelle ist ausschließlich für Offline-Forschung bestimmt. Die [09a-Registrierung](Kandidatenauftrag.md) und die fünf Rollen bleiben erhalten. Slot 3 bindet das gemeinsame Instrument. Je eine Sitzung auf Shadow 1 oder 4 beziehungsweise Paper 2 oder 5 liefert die eigene ursprüngliche Kette. Keine Slot-PnL ersetzt die unabhängige Messung. Es gibt keinen Marktabruf oder automatischen Start.

## Zustellung

Der Aufrufer übergibt unter der ursprünglichen Forschungssperre im optionalen Eingang `candidate` die bestehende `registration` samt gesichertem Planprüfwert, dazu `delivery` und einen getrennt bestätigten Prüfwert `trusted`. Der versiegelte Inhalt bindet den Digest der 09a-Quittung, die geordnete Liste `prefix` der bestätigten Zeilenprüfwerte und genau eine `minute` oder null für die Rücklesung. Keine Uhr des Aufrufers setzt die Aufzeichnungszeit.

1. Die erste fehlende Minute folgt aus dem geplanten Anfang und den lückenlos zurückgelesenen Zeilen. Nur diese Minute kann angefügt werden. Die gleiche Zustellung mit verloren gegangener letzter Quittung ist wiederholbar. Der Aufrufer muss die zurückgegebenen Prüfwerte unabhängig aufbewahren.
2. Schluss ≤ Anfrage ≤ Empfang ≤ Aufzeichnung < nächster Schluss. Die UTC-Schlusszeit und der Digest müssen zum Plan passen. OHLCV und Mark gehören zum Kontrakt, Index zum Basiswert und Funding zum Kontrakt. Die erste Funding-Zeit muss die erste Öffnung treffen. Geänderte Werte zum selben Anker sperren. Die Zeitpunkte gelten für das Antwortpaket. Individuelle Netzwerklatenzen sind daraus nicht ableitbar.
3. Eine fällige Lücke liefert EXPIRED. Der explizite Rückleseaufruf sichert den Ausfall unter dem Plan. Keine Ersatzzeile, keine nachträgliche Auffüllung und kein Handelsfehler aus einem Messausfall. Der allgemeine Leser kann einen Ablauf ohne neue Zustellung erkennen. Ältere Archive behalten ihr eigenes Format.
4. Eine getrennte Bestätigung der vollständigen Liste bindet die Folge. Die reguläre Auswertung ist frühestens einen Minutenschritt nach dem letzten Schluss fällig. Die Originalpakete, das native Panel, der Testhorizont, die Strategie, die Kosten und die Marktzeilen werden erneut geprüft. Der historische Feldname received der Messquittung bezeichnet die letzte Aufzeichnung. Empfang und Aufzeichnung bleiben in der Originalzeile getrennt.

## SL07, SL03 und nächste Frage

SL07 vergleicht Renditequotienten der Modell-Equity vor belegtem Funding. Ist minus Soll ist die gerichtete Abweichung. Nur der Betrag oberhalb der vereinbarten Toleranz löst die Ablehnung aus. Eine Ablehnung führt über den ursprünglichen SL02-Versuch zum zugehörigen SL03-Eintrag. Innerhalb der Toleranz lautet die Frage auf unabhängige Wiederholung. Eine Übereinstimmung gewährt keine wirtschaftliche Annahme.

Für die getrennte Suchprobe übergibt der Aufrufer die 09a-Registrierung, einen expliziten Suchauftrag `search` und `trusted` über Planprüfwert, Antwortprüfwert, Archivzuordnung und Suchauftrag. Der Suchzeitpunkt muss nach der Kenntnis der Antwort und spätestens am Lesestichtag liegen. Die Gegenprobe hält Suche und Archiv fest. Sie variiert ausschließlich den zugehörigen SL03-Eintrag bei Budget eins. Ohne Ablehnung entfällt dieser Eingriff. Kandidatenstatus und tatsächliche Auswahl werden getrennt zurückgegeben. Die Hypothese braucht ein neues Fenster. Der Vergleich startet keine Messung.

Überlappende Marktabschnitte liefern weiterhin nur ein Gewicht. Die getrennten Quellen von Kandidatenfragen und Panelablehnungen werden bei neuen Übergaben mitgeführt und bei gebundener Wiederholung erneut gelesen. Ein gemeinsamer Randzeitpunkt enthält dieselbe Schlussminute in beiden Stichproben. Jede getrennt erhaltene Kandidatenantwort braucht ihre eigene Empfangsquittung, auch neben einer Panelablehnung. Das Soll der Hypothese gehört zum ursprünglichen Versuch. Eine andere vorgeschlagene Variante braucht einen eigenen Plan und ein eigenes Soll. Ältere bereits eingefrorene Auswahlen erhalten keine nachträglichen Fragen. Keine zusätzliche Trainingszeile und keine Übernahme in die Handelskonfiguration.

Der schnelle N1-Wechsel wartet auf keine dieser Prüfungen. Die aktuelle Sperrentscheidung bleibt vor dem Senden wirksam. Kein Live-, Order-, Kapital-, Trainings- oder Apply-Recht.
