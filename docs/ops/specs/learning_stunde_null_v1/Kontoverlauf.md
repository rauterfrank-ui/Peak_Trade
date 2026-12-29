# 05c · Paper-Kontoverlauf und Eltern des Lernwegs B

`src/learning/stunde_null_accounting_v1.py` liest offline. Es veröffentlicht keine Aufnahme, erteilt keine Freigabe und liegt außerhalb des N1-Wechselpfads. Die Rollen von 05a und 05b bleiben bestehen. Die Eingangsprüfsummen sind vor dem Lesen unabhängig vom jeweiligen Paket festzuhalten.

## Eine Kontofolge pro Sitzung

Die Auswahl bestimmt Sitzung, Lane, Instrument, native Kennung, Revision und Währung. Diese Kontextbindung bleibt von der ersten Reservierung über alle Ersatzbuchungen erhalten. Nur die beiden simulierten Paper-Pfade 2 und 5 sind zugelassen. Slot 3, private Fillmeldungen und Kontorechnungen einer Börse liefern keinen Paper-Abschluss. Bei einer Lücke oder fremden Zuordnung wird die Folge abgewiesen.

Der Kostenleser ordnet jedem geschlossenen Elternfall zwei Fillanteile zu. Der Schluss der alten Episode und der Einstieg in die nächste teilen sich bei der Drehung dieselbe Ausführung. Die Ausführungskennung, der Kontobeleg, der Zeitpunkt, das Ziel und die anteiligen Kosten müssen zur Folge passen. Das Vorzeichen beschreibt die Position. Die Ordermenge ist der Betrag der Differenz. Der letzte Nachfolger bleibt offen.

Die vorhandenen Owner `paper_costs`, `paper_returns` und der lineare Futures-Kern prüfen die Preis- und Gebührenrechnung. Der Betrag aus den beiden Fillpreisen erhöht zuerst das kumulierte realisierte Ergebnis. Maßgeblich für die Episode ist die Differenz der gespeicherten Zustände. Die Abweichung zur einzelnen Preisrechnung wird ausgewiesen. Geschlossenes Netto ist realisiertes Ergebnis plus vorzeichenbehaftetes Funding abzüglich der Gebührenanteile. Die Slippage aus den Fillpreisen darf nicht nochmals abgezogen werden.

Die markierte Veränderung ergibt sich aus dem Eigenkapital nach dem Fill abzüglich Anfangskapital. Gegenüber der Summe geschlossener Episoden kommen die offene Bewertung hinzu und die Nachfolgegebühr in Abzug. Der verbleibende Dezimalrest steht separat im Ergebnis. Die markierte Position ist weder zum letzten Mark glattgestellt noch zur Kapitalfreigabe berechtigt.

## Zwei Nachweisarten

`archive` prüft eine extern gebundene Extraktion mit Originalprojektion, Lern- und Messzuordnungen sowie den zugehörigen 05a- und 05b-Paketen. Der Extraktor verantwortet die Prüfung der alten Originale. Das Ergebnis bleibt `ARCHIVE_ONLY`, selbst wenn die damaligen Prüfsummen übereinstimmen.

`replay` verlangt zusätzlich den eigenständigen Beleg von B und die gebundene Kostenstudie von A. Beide Belege werden gegen vorab festgehaltene Digests gelesen. Der reguläre Owner prüft die ursprüngliche Quellenprojektion, Lernketten, historische Vorgänger, Zeitgrenzen und Kostenstudie erneut. Die Zuordnung erfolgt nach Messidentität und prüft je Fall Episode, Eingang, Lernbeleg und das vollständige Kostenlabel. Das Gebührenziel verwendet den Umsatz als Nenner. Entwicklung in 2 und Auswertung in 5 bleiben getrennt. Auch `REGULAR_PAIR` bescheinigt nur den gemeinsamen Eingang der betreffenden Sitzung. Ein unabhängiger Vorteil, eine Modelländerung oder ein produktiver Lernabschluss erfordern eigene Belege.

## Wege und Sicherheit

Regelbezug des ursprünglichen Auslösers, Schutzbeobachtung, simulierte Ausführung und Nettoergebnis sind getrennt zu beurteilen. Ein späterer Gewinn bestätigt keine damalige Berechtigung. Der erste entscheidende Mark bleibt bei gültigem Nachweis nutzbar. Es gibt keine zusätzliche Preisrunde und keinen synchronen Lernauftrag. Ein Veto oder ungültiger Nachweis sperrt den Wechsel. Nach unklarem Versand müssen Position, Rest und Kapitalbindung beim zuständigen Owner geklärt werden.

`project` erhält die originalen Kausal- und Semantikketten aller registrierten Wege und ergänzt den Prüfbezug ausschließlich bei den Erstfällen 05c. Modul, Tests und Vertrag unterliegen dem LEARNING-Siegel und dem regulären Übergangsverfahren.
