---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_DAILY_REPORT_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 29 · Tagesbericht und Wiederanlauf

## Messplan

Die erste Auswertung umfasst die drei vollständigen UTC-Tage nach der
Aktivierung des Empfängers am 13. Dezember 2026. Beginn ist der 14. Dezember
um 00:00 UTC, Ende exklusiv der 17. Dezember um 00:00 UTC. Dies ist eine
rückblickende Prüfung. Die Fragestellung wurde vor der Berechnung des
Berichts festgelegt, nach der Sichtung des Archivs.

Ziel ist die Zuordnung aller täglichen Impulse, der jeweils vier vorgesehenen
Aufträge und sämtlicher eingegangener Messfälle bis zur letzten zeitlich
belegten Quittung. Die Tagesgrenze schließt spätere Belege aus. Eine
nachträgliche Auswertung wird gesondert bezeichnet. Ein manueller Lauf
ersetzt keinen Tagesimpuls. Ein geplanter Auftrag ist keine gestartete
Sitzung. Abbruch, fehlende Ausführung, offener Bestand, unvollständiger
Beleg und erfolgreiche Rückmeldung haben verschiedene Bedeutungen.

Die Verfügbarkeit der Auftragsannahme misst den Anteil der im Journal
belegten planmäßigen Aufträge am Tagesziel. Die Prozessverfügbarkeit
verlangt eine vollständige Zeitachse. Protokollierte Zustandsänderungen
belegen lediglich den Abstand bis zur nächsten Erfolgsmeldung.
Prozessneustart, Hostausfall und Stromverlust benötigen jeweils eigene,
zeitlich und sachlich zugeordnete Belege. Ein fehlender Beleg bleibt offen.

## Herkunft und Bedeutung

Die [Workflow-Datei](../../../.github/workflows/scheduled-offline-research.yml)
aus dem Verlauf zu `144d8a8f7` enthält den täglichen Cron-Ausdruck
`23 16 * * *`. Der Workflow verarbeitet öffentliche ETH-Forschungsdaten.
Den lokalen Start prüft der [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/__main__.py)
gegen main, Revision und Frist. Die tatsächliche GitHub-Erstellung ist
der Fristbeginn. Im [Journal](../../../scripts/ops/scheduled_test_slots_v1/journal.py)
sind 3.600 Sekunden als Startfenster des eingerichteten Hosts hinterlegt.
Die 7.200 Sekunden gelten für das jeweilige Sitzungsfenster. Seit
`fcfa5835b` besitzt die manuelle Quelle eine eigene Identität. Der lokale
Empfänger wartet nach jeder Abfrage 60 Sekunden. Eine Abfrage löst weder
eine neue Regelwahl noch zwingend einen Start aus.

Der [Archivleser](../../../scripts/ops/prepare_double_play_daily_report_v1.py)
prüft den gekürzten GitHub-Auszug, öffnet das Journal in einer SQLite-
Lesetransaktion und ordnet jedem Auftrag Ereignisse und Ergebnis zu.
STARTING belegt nur den Versuch. Für Paper trennt er Fenster und
Schlussbeleg. Bei Shadow stammen Beginn und Abbruchgrund aus 25.
Der Lernweg führt vom ersten bekannten Fall über die Zulassung, die
Identität aus 12 und den technischen Abschluss zum Rückweg in 27 und
der Wechselprüfung in 28. Die späten Erkenntnisse erscheinen ausdrücklich
als Rückschau. Die Schritte 00 bis 05 besitzen keine
eigenen täglichen Quittungen im Prüfarchiv. Der Auftrag 10 wird über
den Messplan 11 referenziert. Das Siegel von 11 wird geprüft. Seine
lokale Datei bleibt unverändert außerhalb des Git-Index.

Die [Tagesrechnung](../../../src/experiments/double_play_daily_report_v1.py)
verwendet halboffene UTC-Zeiträume und prüft beim Wiederanlauf den
vollständigen vorherigen Eingangsstand gegen dessen externen Digest.
Gleiche Quittungen zählen einmal. Fehlende Vorgänger, geänderte
Quittungen und rückdatierte Zugänge sperren die Fortsetzung. Bei
korrigierter Herkunft ist der betroffene Zeitraum neu auszuwerten.

## Befund am 16. Dezember

Vom 14. bis 16. Dezember sind drei planmäßige Workflow-Läufe belegt.
Acht von zwölf erwarteten Aufträgen stehen im Journal. Am 16. Dezember
gingen vier manuelle Aufträge ein. Der erfolgreiche planmäßige Lauf
49845966406 fehlt lokal. Zwischen der Fehlermeldung um 15:24:54 UTC
und dem nächsten sichtbaren POLL_OK um 17:36:38 UTC liegen rund
7.904 Sekunden. Darin liegt das vollständige Startfenster von 16:26:22
bis 17:26:22 UTC. Das erklärt den zeitlichen Zusammenhang. Eine
eindeutige technische Ursache ist nicht belegt.

Alle 57 bekannten Lernfälle haben technische Abschlüsse, davon 42
über den separaten historischen Wiederherstellungsweg. Die drei
ungeklärten Fälle vom 14. wurden am Folgetag zugeordnet. Ein wirtschaftlich
bestätigter Vorteil oder durchgängiger Betrieb lässt sich daraus nicht
ableiten. Der laufende Host wurde nicht verändert.

## Ausführung

Mit dem lokalen Prüfarchiv in der Shellvariablen A, für Markdown
die Option `--markdown` ergänzen. Ausgabe ausschließlich auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_daily_report_v1 "$A" "$A/Schritt-29-GitHub-Laeufe-2026-12-14-bis-16.json" --trusted-runs e7e36cfef0ce89a34cab9dcb91f4af3601de6d3a95623c5bf61efd27df077fdb --trusted-reference f1d98e12a491759ea2abb05b5859145565c6f0ce443dd99efd15032bc51ed824
```

Der archivierte Inhaltsdigest lautet
`bc1ea446472f32a428c5d0c136e375ff80988578c9643568958160f893ba77db`.
Daten und Kommentare dieses historischen Laufs sind an den benannten
Zeitraum gebunden. Die Archivzeiten sind Git-Zeitpunkte, keine
Laufzeitquittungen.

Für weitere Tage liest derselbe Aufruf mit einem Eingabepaket als
einzigem Pfad und `--trusted-snapshot` mit dessen externem Inhaltsdigest
mindestens zwei aufeinanderfolgende Tage. Das versiegelte Paket enthält
`days`, `sources` mit den normalisierten Aufträgen, Ereignissen und
Quittungen, `notes`, `authority=NONE` und `training_allowed=false`.
Die Schlüssel learning, change, usage, effect und next in notes tragen
jeweils Zeitpunkt, Quellenverweis, Verantwortlichen und Befund.
Diese Angaben müssen die zuständigen Erzeuger vor dem Stichtag liefern.
Fehlende Aussagen bleiben offen. Die [Tests](../../../tests/ops/test_double_play_daily_report_v1.py)
enthalten die Eingabeform und prüfen das erneute Einlesen durch einen
frischen Prozess. Rechnerausfall und Stromverlust sind ausschließlich
synthetische Zeitreihen. Ein laufender Zeitplan für den Bericht wurde
nicht eingerichtet.
