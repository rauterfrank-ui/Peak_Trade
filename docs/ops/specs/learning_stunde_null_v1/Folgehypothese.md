# Vom qualifizierten Kandidaten zur gemessenen Folgehypothese

Vor 12b gelten der [Masterkreislauf](Masterkreislauf.md) und die Grenzen aus dem Learning Master Runbook §§ 15 und 18–22 weiter. Diese Ergänzung deckt eine begrenzte Offline-Forschungsfrage ab. Der Auftrag endet nach einer neuen Vergleichsmessung. Ein Zeitplan, eine technische GVEF-Quittung, eine beantwortete Frage und ein Suchvorschlag haben jeweils keine Anwendungsbefugnis.

## Wer darf welchen Fall übergeben?

* `isolated` beginnt beim isolierten, nativ qualifizierten MA-Versuch. Der unabhängige Auftrag bindet vorab den Prüfsummenwert der Qualifikation, die fünf Ansichten, den messenden Slot, die Toleranz, beide ersten Minutenschlüsse, die Meta-Zeit, den Suchauftrag samt Stichtag und genau eine neue Variante. Die ursprüngliche Suche wird gegen den ursprünglichen Auftrag wiedererkannt. Der bisherige Leser friert den SL11-Vergleich vor der ersten Beobachtung ein. `HOLD_RESEARCH` eröffnet kein Fenster.
* `drive_offline_candidate` arbeitet nur auf einem ausdrücklich vorbereiteten Fall einer getrennten Kopie. Prüfgegenstand sind Lauf und Versuch, 01a-Lieferung, 01b-Antwort, Kalender, Sollvorgabe, gemeinsame Rollenbindung, Aufnahme, eigene Prüfung und Entwurf aus 09a. Der vorhandene Empfänger bekommt je Schritt höchstens einen Kandidatenauftrag. Ein fehlender Auftrag ändert den bisherigen Aufruf nicht. Ein solcher Zusatzfall schließt keinen regulären Tageslauf. Er erhält keinen isolierten SL11-Beleg.
* 3 liefert die öffentliche Frage und Datenqualität ohne Fill. 1 und 4 bilden Shadow-Referenz und -Kontrolle, 2 und 5 Paper-Referenz und -Kontrolle. Genau ein messender Eigentümer verwendet seinen gebundenen Fall am selben Instrument. Die fünf Ansichten sind keine fünf unabhängigen Ergebnisse. Die Rollenbindung allein belegt weder eine frühere gemeinsame Auswahl noch fünf reale Sitzungen.
* Der Aufrufer liefert den vorab geprüften Auftragswert unabhängig von den Messdaten, den Leser für die fällige Marktminute, das aktuelle Veto und bei automatischer Fortsetzung eine Wartefunktion. Vor und nach einem Warten oder einem Abruf muss das Veto ausdrücklich falsch sein. Die Betriebspfade sind ausgeschlossen. Beide Pausen der Kopie gelten. Keine Anbindung an Dienststart, CLI, Börse oder Live. Die N1-Umschaltung erhält weder zusätzlichen Preisabruf noch Wartezeit. Alle acht Außenringe behalten ihre bisherige Zuständigkeit und der Kill-Switch seinen Vorrang.

## Eindeutige Zuordnung im Abschlussbeleg

`stunde-null-handoff&#47;lineage.json` bindet die nachstehenden Wege über eigene Eltern und Quittungen an das Register `538600fd511cd6d60e3f068de440ae897e069c186e16e8f00bd69542cbdd790c`. Der gemeinsame Rahmen enthält Auftrag, Quelle, Slot, Rollen, Instrument und native Kennung. Alle anderen Registerzeilen behalten ihre eigene Kausal- und Semantikkette ohne zusätzliche Anrechnung.

| Weg | Ursache und zuständiger Empfänger | Bedeutung und messbare Grenze |
|---|---|---|
| FRAGE-R06 | Qualifikation und vorheriger Auftrag → 09a beziehungsweise isolierter Erstauftrag → Versuch und Plan A | Nur die vorab festgelegte Holdout-Erwartung dieses Experiments darf geprüft werden. Der Plan muss vor Öffnung der ersten Minute vorliegen. |
| FRAGE-R07 | Plan A → vollständige Originalfolge → Replay mit ursprünglichem Kostensatz → SL07 | Ist minus Soll als Rendite bezogen auf Anfangskapital vor Funding. Nur ein Betrag über der festgelegten Toleranz erzeugt den späten SL03-Fehler. |
| FRAGE-R08 | Bestätigte Antwort → späteres Lesen der Folgefrage → gesonderter Suchvergleich | Abweichung untersuchen oder unabhängig replizieren. Archivierte Varianten bleiben gemessen. Der Fehler kann eine Wiederholung ausschließen. Nur der vorbereitete Schedule-Zweig nutzt das Ergebnis dieser Suche unmittelbar zur Variantenwahl. |
| REPO-7241-META-OPT | Nur isoliert, bestätigte Antwort und ursprüngliche Familie → SL11 → OPT | Identität und Archivabdeckung bleiben getrennt. Nur die aktualisierte Eingabe enthält die neue Abweichung und gegebenenfalls den neuen Fehler. |
| FRAGE-Z02 | Nur isoliert, feste Familie und Methode → Vergleich ohne Meta, vor und nach Rückgabe | Priorität, tatsächlich gewählte Variante und Gleichstand getrennt prüfen. Der aktualisierte Suchlauf liefert den ausgewählten Vorschlag. Die Diagnose von FRAGE-R08 überschreibt ihn nicht. |
| FG-26-OPT | Genau die im betreffenden Zweig gewählte neue Variante → festgeschriebener Plan B → gepaarter Backtest | Referenz und Variante verwenden dieselben neuen Minuten, dasselbe Instrument, dieselbe Engine, dasselbe Startkapital und dieselben Kosten. Differenz ist Variante minus Referenz. Neue Beobachtungs-ID aus Plan und Folge. Kein zweiter Archivversuch unter alter Identität. |

## Welche Minute darf gelten?

Bei erstem Schluss `t` und `n` Holdout-Minuten ist die erste Öffnung `t − 1 min`. Für jeden Schluss `s = t + i min` mit `0 ≤ i < n` müssen Anfrage, Empfang und Ablage in dieser Reihenfolge innerhalb `[s, s + 1 min)` liegen. Index gehört zum Basiswert, Mark, OHLCV und Funding zum nativen Kontrakt. Der erste Funding-Anker gehört zur ersten Öffnung. Ein Anker ist kein Zahlungsbeleg. Der Besitzer prüft den vollständigen Verlauf samt unveränderten Daten. Eine fehlende Minute verfällt. Ein erneuter Aufruf darf nur den zugehörigen Eingang oder die fehlende Quittung wiederverwenden.

Die Auswertung beginnt frühestens bei `t + n min`. Der Zeitpunkt der Kenntnis zählt. Er liegt vor der Suche, isoliert zusätzlich vor dem Meta-Stichtag. Dieser liegt strikt vor der Suche. Plan B muss nach oder bei dieser Suche und strikt vor seiner ersten Öffnung feststehen. Seine Dauer entspricht A. Das zweite Fenster kann keine Minute aus A verwenden. Keine Auswahl, ein verspäteter Auftrag, eine abweichende Quittung oder eine Sperre ergeben keinen gemessenen Abschluss. `MEASURED` setzt den wieder eingelesenen Vergleich und die zugehörige Zuordnung voraus.

## Lernschutz

Modul, Eingang, Tests, dieser Vertrag und die verwendeten historischen Besitzer sind über das LEARNING-Siegel gebunden. Der Vergleich mit dem geschützten Basisstand muss eine nachträgliche Änderung, Löschung oder bloße lokale Neuberechnung des Siegels zurückweisen. Ein künftiger autorisierter Übergang erfordert wieder den regulären separaten Beleg und die persönliche Freigabe. Die lokale Prüfung ersetzt keinen Merge-Nachweis. Betriebsdaten und der externe S4-Bericht liegen außerhalb dieses Git-Schutzes. Ihre Prüfwerte sind gesondert aufzubewahren.
