# S4 · Dualer Lernweg A vor 12b

## Geltung

`stunde_null_dual_a_v1` prüft offline zwei Verwendungen eines Originals. Die reguläre Aufnahme bleibt bei den bisherigen Lesern. Der zusätzliche Vergleich darf keine Variable, Folgefrage, Auswahl, Gewichtung oder Handlungsfreigabe zurückgeben. Die Solo-Serie mit zwei aktiv entwickelnden Paper-Modellen bleibt getrennt.

Die fünf Rollen aus 07a teilen eine öffentliche Frage und ein Instrument in TEST oder LEARNING. 3 liefert die Datenfrage ohne Fill. 1 und 4 beurteilen je ihre eigene Shadow-Entscheidung anhand der bestätigten Richtung im O4-Fenster. 2 und 5 beurteilen je ihre eigene geschlossene Paper-Episode anhand des positiven Nettoergebnisses in der gebundenen Quotewährung. Eine offene Position ist kein negatives Ziel. Eine richtige Richtung belegt keinen Gewinn. Der Zusatzvergleich misst keine wirtschaftliche Wirkung der Umkehr.

## Ablauf in einer isolierten Generation

1. Der Aufrufer hält Originale, externe Prüfwerte, eine verlässliche Uhr und die Identität des vorgesehenen Laufs vor. Pro Generation dient ein eigenes leeres Verzeichnis namens `stunde-null-dual-a` als Belegspeicher. `freeze` liest vor dem Lauf die vollständige gültige Vorgeschichte von 1 oder 2. Der vorletzte und der letzte Folgestand schätzen denselben vorab gewählten Kontext ohne und mit dem jüngsten Beitrag. Der Plan bindet Lauf, Versuch, Revision, Slot, Ziel, Eingangsreihe und beide Modellstände.
2. Nach der beobachteten öffentlichen Frage und vor der eigenen Entscheidung bindet `bind` den 07a-Beleg, fünf getrennte Sitzungen, die zwei Planprüfwerte und je Slot den eigenen vorab fixierten 10a-Stand. Fehlende Pläne oder eigene Vorfestlegungen müssen ausdrücklich als `None` vermerkt sein. Die feste Zuordnung lautet 1 auf 4 und 2 auf 5. Nur der vorher gesicherte Prüfwert dieser Generation darf später als Anker dienen.
3. `regular` prüft pro Slot die 04c-Originale vom ersten Vorgänger bis zur späteren Messung. Es bestätigt nur den tatsächlich abgeleiteten eigenen Zustand. `forecast` öffnet den eigenen 10a-Stand erneut und misst die Vorhersage vor dem nächsten Update. Die Antwort ist ein separat prüfbarer Beleg. Fehlt der Stand, gibt es keine nachgeholte Vorhersage.
4. `review` verifiziert das reguläre Original von 4 oder 5 und rekonstruiert den versiegelten Referenzplan ausschließlich aus seinen früheren Originalen. Die Sitzung, das Experiment, die Entscheidung, der Archivbeleg und der Lernbeleg des Prüffalls sind ausgeschlossen. Die Messung beider Schätzungen verwendet dasselbe spätere binäre Ziel. Die Brier-Differenz ist der quadratische Fehler ohne Beitrag abzüglich des Fehlers mit Beitrag. Positiv bedeutet hier einen kleineren Fehler mit Beitrag.
5. `reopen` prüft gespeicherte Original- oder Zusatzquittungen lesend bis zu den Eingängen. Exakte Wiederholung erzeugt keine zweite Verwendung. Ein fehlender zugesagter Plan, ein anderes Instrument, ein fremder Vorgänger oder eine geänderte Datei sperrt den betroffenen Nachweis. Ohne vereinbarten Plan bleibt `NO_FROZEN_PLAN` sichtbar. Fehlendes Ziel, anderer Kontext oder fehlendes Prognosepaar bleiben unbewertet.

## Grenzen

Die regulären vier Reihen haben getrennte Zustände. Beide Zusatzprüfungen lesen ausschließlich den vereinbarten früheren Stand und die eigene spätere Kontrollmessung. Aus anderen Studien abgeleitete Modelle werden nicht importiert. Unabhängigkeit über andere Speicher, Auswahlprozesse oder spätere Wiederverwendung erfordert einen übergreifenden Verwendungsnachweis und neue unberührte Fälle. Ein einzelnes Ergebnis ist kein Qualitätsurteil.

Ein aktives oder unbekanntes übergebenes Veto sperrt die Datenzugriffe. Der Aufrufer muss den Zustand unabhängig erheben. Der Prüfer hängt weder im schnellen N1-Wechsel noch im Kill-Switch. Er erteilt keine Erlaubnis für Training, Registrierung, Apply, Start oder Live. Die Wegprojektion ergänzt nur die benannten Zwecke im gebundenen Gesamtregister. Alle bisherigen Bedeutungen, Erstfälle und Grenzen gelten weiter.
