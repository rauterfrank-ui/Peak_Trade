---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I12 · Unabhängige Prüfung der unmittelbaren Gegenposition

Stand 17.12.2026 auf c19010f10. Die [Zusatzstudie](../../../src/experiments/double_play_independent_study_v1.py)
prüft genau die Wiedereröffnung nach dem Ausstieg (REOPEN). Der Kontrollfall
bleibt der vorab gebundene Stand aus 17. Die eigene Frage zum Gewinnschutz
aus [I07](DOUBLE_PLAY_PREREGISTRATION_I07_V1.md) bleibt getrennt. Der Abstand
200 und die übrigen Ausstiege bleiben im Betrieb unverändert.

## Reihenfolge und Ursache

1. **Vor der Entwicklung** prüft `begin` den extern bestätigten Auftrag,
   die GVEF-Frage und den nachgerechneten Mechanismus aus 27. Die wirtschaftliche
   Wirkung ist noch offen. Modell, letzter bekannter Trainingsstand, beide
   Varianten, Instrument, lineare Kontraktspezifikation, Währung, Kapital,
   Kostenmodelle, Taker-Anteil, Risikobudget, Portfolio, Auswahl und Rotation
   müssen zum Plan passen. Ein alter Kostendigest allein liefert keinen
   ausführbaren Gebührensatz. Für beide Entwicklungsfenster sind Daten und
   vollständige Abhängigkeitsgruppen vorab festzulegen.
2. **Shadow 1** erhält vor Lauferstellung die Prognose aus 25. Die Messung
   verwendet die dimensionslose logarithmische Marktrendite. Die 60 Sekunden
   stammen aus Plan 11. Die 30 und 180 Sekunden sind historische
   Sensitivitätsfenster. Daraus entsteht keine Haltedauer. Zeitpunkte in
   Nanosekunden und Ereigniszeiten in Sekunden werden exakt umgerechnet.
   Die Prognose ist vor dem Ausgang festzuhalten. Am lokalen Leser prüft
   `settle_verified` die originale Sitzung, das Manifest und die Entscheidung.
   Bei Abbruch, fehlender Prognose, unzureichender Tiefe oder ungeklärtem
   Schutz bleibt der Befund erhalten und die Folge gesperrt.
3. **Paper 2** verwendet nur den zugehörigen Entwicklungsbeleg aus 1.
   Der [bisherige Leser](../../../src/experiments/double_play_paper_pair_v1.py)
   aus c34763e48 fordert für Einzelvergleiche weiterhin Shadow 4. Diese
   Abhängigkeit würde hier einen unabhängigen Fall vor der Entwicklung
   verbrauchen. Nur der I12-Aufruf bindet deshalb den Entwicklungsbeleg
   ausdrücklich ein. Zwei eigene Konten erhalten dieselbe Ereignisfolge.
4. **Gemeinsame Festlegung** nach beiden Entwicklungsbefunden und dem
   Validierungsfenster. `freeze` liest beide I07-Aufträge vor dem ersten
   Prüffenster erneut. Frage, Versuch, Kriterien, Revision und Umgebung,
   Zeitabstand mit Begründung, Training, Validierung, Ablauf und Konditionen
   müssen zusammenpassen. 4 verweist auf 1, 5 auf 2. Die sechs Fenster
   Training, 1, 2, Validierung, 4 und 5 dürfen keine Daten oder Gruppen teilen.
   Für jede Stufe gelten ein eigener Lauf, ein vorgängig versiegelter
   Auftrag aus 24, reguläre Auswahl und bestätigte Ladung. Für 4 und 5
   verknüpft `bind_independent` zusätzlich Auswahl und I07-Versuchsidentität.
5. **Shadow 4** prüft die gleiche Prognosefrage mit demselben Modell,
   neuer Zielzeit und Bezug auf das Manifest aus 1. **Paper 5** verlangt
   den neuen Schutz- und Signalbefund aus 4 sowie den zuvor abgeschlossenen
   Vergleich aus 2. Der erste Kosten- und Kontostand wird neu aufgebaut.
   Ein geänderter Stand braucht einen neuen Versuch mit frischen Daten.
6. **Rückgabe** an Lernweg A mit Rolle, Ergebnis, Grund und vollständiger
   Belegprüfsumme. Der Leser aus 27 gibt 4 und 5 ausschließlich an
   `VALIDATION_REVIEW_ONLY`. Eine erneute Zustellung im gleichen Index
   erzeugt keinen zweiten Eintrag. Der Abschlussbericht lässt Trainingseingaben
   leer und verlangt ein unabhängiges Urteil. Es gibt keine Rangfolge,
   Modelländerung oder Betriebsfreigabe. Die Schleifen A, B und C erhalten
   dadurch keine zusätzlichen Trainingsdaten.

## Was die Werte belegen

Je Paper-Fall gilt Kandidat minus Kontrolle am gleichen Ende in der
Kontraktwährung. Zur Differenz vor Gebühren und Funding einschließlich
Ausführung kommen eingesparte Gebühren und die Differenz der vorzeichenbehafteten
Fundingzahlungen. Eine Gebühr für die Endbewertung einer offenen Position
zählt genau einmal. Fehlendes Buch oder ungeklärte Fälligkeit lassen das
Ergebnis offen. Die Konten aus 2 und 5 werden nie gegeneinander saldiert.

Die [Vorprüfung](../../../scripts/ops/prepare_double_play_independent_study_v1.py)
prüft die Archive 24 bis 26, I07 und I11 gegen ihre Inhaltsprüfsummen.
Sie liest die sechs alten Shadow-Belege neu und berechnet die beiden
Paper-Fälle aus 11, 13, 14, 15, 17, 24 und 25 erneut.

| Laufgruppe | Shadow 1 | Shadow 4 | Historischer Paper-Befund |
| --- | --- | --- | --- |
| 49335646858 | Datenlücke | Datenlücke | Kein Paar aus 26 |
| 49590594194 | Funding vor Start außerhalb des Fensters | Transportfehler | 5 · BTW in USD |
| 8372691855028772 | Wiederverbindungen erschöpft | Wiederverbindungen erschöpft | 2 · UP in USDT |
| 50100783401 | Nur Erstellungs- und Auswahlbeleg | Nur Erstellungs- und Auswahlbeleg | Keine Ergebnisabfrage |

Alle vier Gruppen bestanden vor dem Auftrag. Das Archiv enthält je vier
Slot-Zuordnungen und keine vorregistrierte I12-Messung. UP hat wegen
`VETO_PENDING` kein gemeinsames Ende. Bei BTW ergeben −0,6593 minus
(−0,3058) genau −0,3535 USD vor Gebühren. Die Gebühren sinken von
1,00115440 auf 0,08757375 USD. Bei Funding null ergeben sich +0,56008065 USD
Differenz. Beide Konten verlieren Geld. Der Vorteil stammt aus den Gebühren.
Der historische Satz 0,0005 und die Kontrakteinheiten 10 bei UP und 1 bei
BTW stammen aus den jeweiligen Originalfällen. Sie sind keine neuen Vorgaben.

## Noch ausstehender Nachweis

Beide Entwürfe aus I07 enthalten keinen Auftrag. Alle zwölf Werte bleiben
bis zur extern belegten Festlegung offen.

| Zweck | Erforderliche Angaben aus I07 |
| --- | --- |
| Datenmenge | Mindestabdeckung, effektive Stichprobengröße, unabhängige Sitzungen |
| Wirtschaftlichkeit | Mindestnettoverbesserung, Kostenstress, Risikoakzeptanz |
| Schlussfolgerung | Unsicherheitsverfahren, Entscheidungsgrenze, Korrektur für Mehrfachtests |
| Ende | Versuchsbudget, Abbruchregel, Ablaufzeit |

Die [Tests](../../../tests/ops/test_double_play_independent_study_v1.py)
verwenden eine kontrollierte Uhr und Testdaten. Die vollständige Kette prüft
unter anderem −3 + 0,215 − 0,11 = −2,895 für Paper 2 sowie Gleichstand in 5.
Die Gegenproben umfassen vertauschte Eltern, manipulierte Abbruchgründe,
zu späte Modelle, wiederverwendete Gruppen, unpassende Kosten und Doppellieferung.

Der Aufrufer muss den jeweils gültigen Zustand und seine Prüfsumme getrennt
sichern, die Herkunft der Gruppen belegen und Mehrfachversuche ausschließen.
Der Leser allein belegt keine externe Freigabe und führt kein dauerhaftes
Versuchsregister. Für neue Beobachtungen ist ein eigener Startauftrag nötig.
Slot 3, Live, Startdienste und Parameterspeicher bleiben außen vor.

Archivdatei `I12-Vorpruefung-2026-12-17.json` mit Inhaltsprüfsumme
`40bdc75293680e726d41d49b533f81db51b0c83039b13028665e8077c177e31a`.
Wiederholung mit dem lokalen Prüfarchiv in `ARCHIV` und demselben Quellstand

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_independent_study_v1 "$ARCHIV" \
  --verify "$ARCHIV/I12-Vorpruefung-2026-12-17.json"
```
