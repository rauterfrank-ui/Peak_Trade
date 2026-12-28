# 01b · Erste fehlende Antwort

Dieses Modul erweitert [Stunde null](README.md) um einen rein lesenden Vergleich. Es hat keine Betriebsbefugnis. Keine Registrierung, Beschaffung, Modelländerung, Quittierung, Aktivierung oder Wiederholung. Eine offene Forschungsfrage hat keinen Einfluss auf einen Side-Wechsel oder den Kill-Switch.

## Eingänge und Vertrauensgrenze

`review` erhält die versiegelte 01a-Auswertung, ein unabhängig vorgegebenes Fragenregister und das getrennte Antwortpaket. Die drei erwarteten Digests kommen vom Aufrufer. Jedes Register nennt seine direkte Vorgängerversion. Ein Fragenregister, das erst aus vorhandenen Antworten aufgebaut wird, kann eine vollständig fehlende Frage nicht erkennen. Die Herkunft und Vollständigkeit des Auftrags sowie das Prüfen der einzelnen Originale bleiben Aufgaben des jeweiligen Lieferanten. Aus einem archivierten Befund entsteht keine rückwirkende Betriebspflicht.

* Pro Frage binden Version, 01a-Pflicht, Sitzung, Instrument, Auswahl, ursprünglicher Lern- oder Zielhash, Art und UTC-Fenster den Schlüssel. Die 01a-Pflicht enthält Kalender, Termin, Slot und Rolle. Ein anderer Zustellversuch erzeugt keinen weiteren Beitrag. Bei neuer Gelegenheit ist eine neue Frage erforderlich.
* Die Antwort bindet Frage, Ursprung, Stufe, Belegdigest, Lesbarkeit und bekannte Zeit. Die Zeitwerte der Fragen und Antworten sind Unix-Nanosekunden. Die 01a-Grenze und das maximale Zielalter sind in Sekunden angegeben. Historische Zwischenstufen ohne bekannte Uhr bleiben ausdrücklich undatiert. Ihr Vorhandensein belegt keine damalige Verfügbarkeit. Bei neuen Antworten ist der Zeitpunkt erforderlich.
* Unbekannte Zuordnungen, abweichende Wiederholungen und mehrfach verwendete Belege sperren die Auswertung. Identische Wiederholungen zählen fachlich einmal. Unterschiedliche Eingangspakete behalten ihre eigenen Digests. Unzugeordnete Eingänge und Plätze ohne Fragenauslöser bleiben sichtbar.

## Getrennte Leser

Die Forschungsspur deckt den geplanten Weg über SEARCH_ONCE ab. Die Zulassung führt zum Forschungsauftrag, zu den ersten beiden Messpaketen, zum Entscheid, zur registrierten Quote, zum Spread-Rücklauf, zum Folgepaket und zum mechanischen Kettenbeleg. Der erste fehlende oder unlesbare Nachweis unterbricht die Auswertung. Spätere Dateien bleiben sichtbar. Ein erledigter Job oder eine vorhandene Kettendatei ersetzt keine Einzelantwort. Die Beobachtung muss nach der Registrierung und vor Ablauf der Minute vorliegen. Diese exklusive Obergrenze entspricht dem geplanten Beschaffer. Eine spätere Quittung ist von der Beobachtung getrennt. Ohne Registrierung gibt es keine erfundene Minutenfrist.

Der unabhängige Leser `read_o4` prüft das vorgegebene historische Marktziel an der gebundenen Auswahlgeneration über den vorhandenen Archivleser. Zwei abgeschlossene Markpreisstunden ergeben eine logarithmische Rendite. Der Schluss und die vom Vertrag vorgegebene obere Altersgrenze sind eingeschlossen. Der archivierte Messdigest muss übereinstimmen. Ein abgebrochener Auftrag begründet allein keine fällige Marktantwort.

Die Zustände CHAIN_READ und TARGET_READ bezeichnen nur die Lesbarkeit der gelieferten Belege. Die vollständige Freigabebedingung RESEARCH_VERIFIED der regulären Aufnahme bleibt unverändert. Kein Übergang zu Kalibrierung, Training, wirtschaftlichem Urteil oder Apply. Die reine Sicht `project` erhält jede ursprüngliche Kausal- und Semantikkette und verknüpft ausschließlich Wege mit erstem Prüffall 01b mit dem Prüfnachweis. Das ist keine Aussage zur tatsächlichen Ausführung eines solchen Wegs.
