# Paper 2 und 5 beim Minutenwechsel

## Beleg vom 17. Dezember 2026

Der planmäßige GitHub-Lauf [50100783401](https://github.com/rauterfrank-ui/Peak_Trade/actions/runs/50100783401)
gehörte zur Revision `e876eb0ac77b9371223e46152a2f76734e7daa9f`. Die öffentlichen Daten waren
bei der Vorbereitung synchron. Im ersten Startpaket war die letzte abgeschlossene
Handelskerze von 16:30 UTC, die letzte abgeschlossene Markpreis-Kerze von 16:31 UTC.
Die Zeitangaben bezeichnen jeweils die Öffnung der Minute.

| Merkmal | Paper 2 | Paper 5 |
|---|---|---|
| Instrument | AEON-USD_UM_XPERP-310801 | AKE-USDT-SWAP |
| Erstes Markpreisereignis im Startpaket, UTC | 16:32:02,955 | 16:32:03,242 |
| Alter seit Schluss der Handelskerze | 62,955 s | 63,242 s |
| Empfangsabstand der beiden Kerzenantworten | 0,378296 s | 0,515689 s |
| Spanne der ersten bis letzten Lieferung | 2,437144 s | 2,573737 s |
| Wiederholte Zeitpunkte einschließlich beider Grenzen | 130 | 129 |

Der genaue Abbruchzeitpunkt wurde damals nicht gespeichert. Der Prüfer deckt die
letzte Lieferung, jede dazwischenliegende volle Millisekunde und den Journaleintrag
über den Austritt ab. Beide Prüfungen reproduzieren den gleichen Zeitfehler.
Die Ursache beim Datenanbieter bleibt offen. Kapitalabgleich und leeres
Eröffnungskonto sind Vorbereitungsbelege. Es gibt keinen Beleg einer ausgeführten
Sitzung oder einer Handelsentscheidung.

## 1. Ablehnung dauerhaft zuordnen

Der erste öffentliche Abruf nach der Vorbereitung hat die Kennung der Sitzung
mit dem Zusatz `:0`. Bei einer Ablehnung erfasst der [Startprüfer](../../../scripts/ops/paper_start_clock_v1.py)
in einem getrennten Verzeichnis mit dem Namenszusatz `-prestart` einen zugelassenen
Fehlercode. Für den Zeitfehler bindet er Instrument, Auswahl, Revision, Zeitstempel
und den SHA-256-Wert des Quellenverzeichnisses über die Datei `receipts.json`.
Die Öffnungszeit einer bestätigten Kerze und die Markpreiszeit sind Unix-Millisekunden.
Empfang und Kenntnis sind Unix-Sekunden. Unbekannte Fehler bleiben als allgemeine
Ablehnung erkennbar. Rohe Prozessausgaben werden verworfen.

## 2. Zwei historische Sperren

Der [Einzelfallprüfer](../../../scripts/ops/scheduled_test_slots_v1/paper_clock_prestart.py)
verlangt für die lokale Ausführung eine saubere, genau bezeichnete Prüfversion
und den auf GitHub bestätigten, sauberen laufenden Main-Checkout als Vorfahren.
Er vergleicht den entsperrungsrelevanten Replay-Code mit der historischen Quelle.
Er sperrt Slot und Vorbereitung exklusiv und prüft das abgelaufene Fenster,
die ursprüngliche Zuweisung und die beiden getrennten Belegprüfsummen.
Die Vorschau ändert keinen Auftrag. Nur der dazu passende Nachweis darf in einer
Transaktion genau eine Auftragszeile abschließen und ein Ereignis anhängen.
Der neue Zustand `PAPER_CLOCK_PRESTART_REJECTION_VERIFIED` lässt einen späteren
neuen Auftrag zu. Die ursprüngliche Sitzung bleibt geschlossen. Wiederholungen lesen
den Abschluss zurück. Der Prüfer ist auf diese zwei Fälle beschränkt.

## 3. Gemeinsames Kerzenpaar

Nur beim Erststart mit gebundener Paper-Vorbereitung kommt eine erneute Abfrage
in Betracht. Beide bestätigten Minuten müssen benachbart und die jüngere muss
die zuletzt abgeschlossene Minute sein. Bei gleichem Zeitstempel, größeren Lücken
oder anderen Fehlern bleibt der Start gesperrt. Das erste Paket bleibt bei
erneuter Abfrage unverändert unter `rejected` erhalten. Seine ursprünglichen
Dateiadressen bezeichnen weiterhin den logischen Eingang mit dem Zusatz `-inputs`.
Die neue Aufnahme hat eigene Belege. Sie aktualisiert die öffentlichen Abfragen
außer dem aktuellen Funding. Dessen ursprünglicher Empfangszeitpunkt, Gültigkeit
und gegebenenfalls aktive WebSocket-Generation sind erneut zu prüfen.
Die vollständige Originalprüfung von Markt und Vorbereitung muss erfolgreich sein.
Es gibt höchstens eine zusätzliche Aufnahme pro Erststart, um das Auftragsfenster
und das Abrufvolumen zu begrenzen. Eine weitere Ablehnung erzeugt keinen Neustart.

## 4. Herkunft der Zeitgrenzen

Eine Minute stammt aus dem Datenvertrag PT1M. Der Schluss liegt eine Periode nach
der Öffnung, die nächste Fälligkeit zwei Perioden danach. Die unveränderte
[Marktprüfung](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py)
fordert beim Erststart ein identisches, frisches Paar. Die Ausnahme für einen bereits
bestätigten Vorgängermarkt gilt hier nicht. Der Empfangsabstand ist ein lokaler
Messwert. Er schätzt die Wartezeit für eine erneute Abfrage, ohne eine Aussage über
die Börsenlatenz zu treffen. Die größere Dauer aus diesem Abstand und der noch
offenen Abrufpause des Treibers gilt. Die bereits verstrichene Aufnahmezeit wird
auf die Pause angerechnet. Die Spanne zwischen erster und letzter Lieferung dient
als Schätzung des erneuten Aufwands. Die Summe muss vor dem nächsten Schluss
und vor Ende des ursprünglichen Fensters liegen. Der bisherige Transportrahmen
von sechs Sekunden pro GET wird durch das Restfenster begrenzt. Auswahl, Funding
und tatsächliche Fristen werden erneut kontrolliert. Ein früherer Ablauf sperrt
die Nutzung. Für beide Altfälle war die zusätzliche Aufnahme rechnerisch möglich.
Ihr Ergebnis ist unbekannt.

## 5. Technische Rückführung

Die [Lernaufnahme](../../../scripts/ops/admit_scheduled_learning_v1.py) führt
für neue Fälle den [technischen Pfad](../../../scripts/ops/paper_clock_feedback_v1.py)
getrennt aus. Pro Sitzung liegen Messung und Forschungsfrage im eigenen Bereich
`paper-clock-v1`. Der Forschungsdienst liest die Messung erneut und überprüft
ihren Quellbezug. Fehlende Messungen bleiben ausstehend. Die beiden historischen
Fälle werden ausschließlich über ihren abgeschlossenen Originalnachweis gelesen.
Eine alte Revision wird dadurch für den regulären Lernweg nicht zugelassen.

Ein bestätigtes Paar führt zur Frage nach Wiederholbarkeit und Zeitkosten.
Ein fortbestehender Versatz führt zur Prüfung der Finalisierung. Ohne bestätigte
Nachlieferung sind Zeitbudget und Quellen zu prüfen. Für die beiden Altfälle
bleibt der Vergleich mit erneuter Aufnahme offen. Die Belege liefern keine Rendite,
keinen Fill, keinen Modellparameter und keine Handels- oder Konfigurationsfreigabe.
