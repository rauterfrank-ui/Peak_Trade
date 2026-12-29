# 05b · Double Play am gebundenen Paper-Instrument

`src/learning/stunde_null_double_play_v1.py` liest offline. Es gibt keinen Aufruf aus N1, dem Scheduler oder einem Broker. Die Messung erfolgt nach der Buchung. Ein Wechsel des Dynamic Scope kann bei gültigem Nachweis bereits am ersten entscheidenden Mark vorliegen. Daraus folgen weder ein Fill noch die Freigabe einer neuen Auswahl. Bei laufender Erneuerung bleibt die vorhandene Gültigkeitsprüfung maßgeblich. Veraltete Belege und ein Sicherheitsveto sperren die Ausführung. Ein Abbruch hebt weder Belegung noch offene Kapitalbindung auf.

## Vom Original zum gemeinsamen Ende

`archive` verlangt zwei unabhängig vorgegebene Prüfsummen für den extrahierten Verlauf und den zugehörigen 05a-Kapitalbeleg. Der Aufrufer prüft Herkunft, Mess- und Lerneltern vor der Übergabe. Das Modul stellt die Point-Folge wieder her und vergleicht den ursprünglichen Messdigest. Jedes geschlossene Elternobjekt führt zu genau einer Ersatzbuchung auf demselben Instrument. Die alte Position und das Ziel sind vorzeichenbehaftete Kontraktmengen. Die Nettomenge ist der Betrag ihrer Differenz. Der Wechsel führt in die nächste Episode. Die offene Nachfolge liefert nur Endbücher.

Für den einen bestätigten Fill verteilen sich Volumen und Gebühr auf Schluss und Nachfolge. Gebucht wird einmal. Der Rundungsrest bleibt explizit. Ein isolierter Ausstieg verbraucht gegebenenfalls andere Preisstufen als die Nettoorder. Der zusätzliche Wert des Wiedereinstiegs ergibt sich aus der Differenz der vollständigen Vergleichswege. Die gebuchte Gebührenaufteilung ersetzt diesen Vergleich nicht.

`measure` verwendet den regulären Studienleser und den separaten Leser der Buchstufen. Für jeden Start ist die alte Position identisch. H stellt sie am Ende glatt. S schließt sofort. U dreht sofort und stellt das Ziel am Ende glatt. G berücksichtigt alle tatsächlich gebuchten Wechsel bis unmittelbar vor dem Endbuch und schließt den Rest dort. Es gilt U − H = (S − H) + (U − S). Die Geldflüsse sind in der jeweiligen Kurswährung angegeben. Sie belegen weder Kontogewinn noch Ausführbarkeit im Live-Betrieb.

Nach 30, 60 und 180 Sekunden zählt das erste Buch ab Zielzeit. Mehr als fünf Sekunden Verspätung, fehlendes Ende, ungeklärtes Funding und fehlende Tiefe bleiben eigene Befunde. Bei blockiertem Drehziel kann ein reiner Ausstiegsvergleich vorliegen. Bekannt ist die Messung frühestens beim Empfang des Endbuches. Eine beobachtete Überschreitung der Schutzdistanz bleibt eine Warnung. Überlappende Fenster dürfen nicht als unabhängige Gewinne addiert werden.

## Vorab festgelegte Studie und unabhängige Lesekontrolle

Die bestehenden Owner erzeugen Studien, Modell, Bindungen und den passiven Lesebeleg. `replay` verifiziert zwei bereits vorliegende Veröffentlichungen über ihre extern festgehaltenen Bindungsdigests, die zugelassenen Eingänge und die originale Projektion. Es schreibt keine Studie. Für diese Paarprüfung müssen der ausgewählte Plan und das vor Anlage von Paper 5 verfügbare Modell beide aus der angegebenen Paper-2-Sitzung stammen. Ein abweichender Vertrag, überlappende Eltern oder eine spätere Veröffentlichung schließen die Zuordnung aus.

Paper 2 liefert die Entwicklung. Für das Nettomodell zählen je Zielseite die ersten nicht überlappenden direkten Messungen bei 60 Sekunden. Paper 5 prüft den ersten gemeinsamen Ausstieg mit und ohne jüngstes Lernbeispiel. Lesezeit und Dateizeuge müssen vor dem Fill liegen. Ein verspäteter Wiederholungsversuch ersetzt keinen direkten Fall. Fehlende Messung, fehlende Historie und fehlender Lesebeleg ergeben keine Verbesserung. Die weiteren Horizonte prüfen die Empfindlichkeit. Paper 5 trainiert nicht. Weder ein Score noch eine einzelne günstigere Beobachtung ändert eine Regel.

`project` prüft das vollständige Wegeregister und ordnet ausschließlich den Erstfällen 05b den extern fixierten Prüfbezug zu. Alle drei neuen Dateien gehören zum bestehenden LEARNING-Schutz. Änderungen erfordern das reguläre Übergangsverfahren. Die Kontorechnung und der vollständige Abgleich des Lernwegs B folgen in 05c.
