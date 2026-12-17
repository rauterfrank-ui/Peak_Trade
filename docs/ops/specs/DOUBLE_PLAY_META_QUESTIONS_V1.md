---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_META_QUESTIONS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 23 · Forschungsfragen aus früheren Ergebnissen

**Stand 17.12.2026** · [Schritt 22](DOUBLE_PLAY_OFFLINE_CYCLE_V1.md)
bleibt für den Betrieb gesperrt. Der [Archivleser](../../../scripts/ops/prepare_double_play_meta_questions_v1.py)
bindet die 57 Originale aus 12 über [21](DOUBLE_PLAY_FEEDBACK_V1.md) erneut
an die Eingangsprüfung aus 22. Die Auswertung hat keine Startfunktion.
Schleife B betrifft die Versuchsauswahl in OPT, C die Lerngrundlage.
Beide sind von den Lernwegen unabhängig. Meta gehört zum Selbstlernen.

## Schleife B

Jede der 57 Folgen enthält 5/50, 20/50 und 30/50 als schnelle und langsame
Fenster der früheren Durchschnittsstrategie. Das erste Suchfeld enthält 5,
das erweiterte 5, 20 und 30. Die langsame Achse kommt aus den
Strategieparametern. Die [Quellkonfiguration](../../../config/research/github_scheduled_offline_research_v1.json)
enthält den Seed 42. Der [Suchaufbau](../../../scripts/ops/run_scheduled_offline_research_v1.py)
setzt ein Versuchsticket je Stufe. Die Werte werden aus jeder Suche geprüft,
keiner davon ist eine Empfehlung für neue Handelsparameter. Der Seed dient
der Reproduzierbarkeit. Eine fachliche Überlegenheit von 42 ist unbelegt.

Die 171 ursprünglichen SL10-Berichte wurden über die Experiment-ID und
die konkrete Suche einzeln mit dem nativen Archiv abgeglichen. In allen
fehlte beim Bericht zur Realitätsabweichung eine vergleichbare Beobachtung
(`COMPARABLE_OBSERVATION_NOT_AVAILABLE`). Spätere Quoten gehören zum
Folgebeleg. Neun abgelehnte Wiederholungen bleiben geschlossen. Es entsteht
kein zweites Ergebnis für 20/50.

Pro Folge gibt es zwei Meta-Auswertungen. Der [SL11-Owner](../../../src/experiments/canonical_meta_learning_v1.py)
prüft zehn Fragen. Sie betreffen Familien, Überanpassung, Fehlalarme,
Robustheit, Prognosekraft, Kosten, Regime, Stabilität, Hypothesen und
Informationsgewinn. Alle 114 gebundenen Richtlinien tragen dieselben
historischen Zahlen, bereits im Basisstand `9397d04a3` vorhanden.

| Wert | Historische Verwendung | Befund |
| --- | --- | --- |
| 3 | Mindestumfang der Beschreibung | Je Frage höchstens zwei Experimente |
| 8 | Mindestumfang für Zusammenhänge | In keiner Folge erreicht |
| 2 | Wiederholung für Überanpassung und Regimefehler | Allein keine hinreichende Evidenz |
| 0,5 | Untergrenze der Parameterstabilität | Kein einziger verfügbarer Stabilitätswert |

Für die konkreten Grenzwerte ist keine Kalibrierung auf das heutige System
belegt. Die Untersuchung übernimmt sie ausschließlich zur Rekonstruktion.
Neue Gegenproben verlangen eine vorab gebundene Richtlinie. 969 Antworten
melden fehlende Evidenz, 171 zu kleine Stichproben. Kein Vorschlag.
52 Folgen belegen je zwei Vergleiche ohne Wahländerung. Bei fünf älteren
Folgen fehlen zehn Kontrollen. Der Erstversuch hat keine Meta-Gegenprobe.
Eine leere Liste liefert keinen Nachweis über die Güte einer Empfehlung.

## Schleife C

| Einzeln gegen die Basis | Brier-Fehler kleiner | gleich | größer | kein Paar |
| --- | ---: | ---: | ---: | ---: |
| Spread | 18 | 7 | 15 | 13 |
| Gegenbewegung relativ zur Distanz | 15 | 5 | 20 | 13 |

Je Merkmal 53 Anfragen, davon 43 mit früherem Befund. 38 solcher Zugriffe
haben ein messbares Folgepaar. Zwei weitere Paare entstanden ohne Hinweis.
Die vier ausgeschlossenen Originale liefern keine Anfrage. Häufigkeit und
Fehlerhöhe sind verschieden. Auch beim Spread stieg der mittlere Fehler
in 21. Die Varianten liefen bereits im Vergleich. Ihr Unterschied belegt
keine Wirkung von Meta auf die Wahl. Dafür wäre eine eigene Folgeprüfung nötig.

## Isolierter Vertrag für neue Vergleiche

Der [Planer](../../../src/experiments/double_play_meta_questions_v1.py)
verlangt extern bestätigte Eingänge. Prüfsummen binden die Version. Die
Freigabe der Herkunft, die Vollständigkeit des Inventars, die Belege für
die Registrierung und der Zeitpunkt der Voranmeldung bleiben vorgelagert.
Der historische Sperrbericht ist keine zugelassene Entwicklungshistorie.

1. Pro Schleife und vergleichbarer Gruppe Regel, Metrik, Einheit, Kandidaten,
   Seed und Budget vorab binden. Fehlende Messungen gehen zur Klärung,
   leeres Budget führt zum Warten. Nur Entwicklung darf Fragen liefern.
2. Für die Priorisierung von Fragen gilt in dieser Testfassung zuerst die
   Anzahl verschiedener Fehlschläge, dann die Summe vergleichbarer Belastungen,
   dann die Zahl unsicherer Befunde. Die Reihenfolge ist eine Designentscheidung
   ohne kalibrierten Nutzen. Sie vermeidet Gewichte zwischen ungleichen Größen.
   Die Kontrolle sortiert ausschließlich nach dem Hash von Seed und Kandidat.
   Derselbe Schlüssel löst Gleichstände. Das Budget gilt pro Vergleichsarm.
3. B nutzt für die konkrete Suche die kanonische Meta-Auswertung und den
   vorhandenen OPT-Empfänger. Nur vor der Analyse sichtbare SL10-Berichte
   aus der gebundenen Ansicht werden gelesen. Archiv, Methode, Zufallsstart
   und Budget bleiben gleich. Die native Route unterstützt bei aktiven
   Vorschlägen ein Ticket. Es gibt keine automatische Ausweitung.
4. C vergleicht pro Einzelmerkmal den Brier-Fehler mit der Basis.
   Eine Verschlechterung erhöht Fehlzahl und Belastung um einen Fall und
   dessen Fehlerzuwachs. Gleichstand bleibt unsicher. Keine Summierung
   über Währungen. Jede Variante erhält einen eigenen Entwurf für 10.
5. Die Gegenprobe trennt ungenutzte Hinweise, geänderte Auswahl und
   spätere Wirkung. Nur getrennt registrierte Entwürfe mit identischen
   Folgebeobachtungen und gleicher Verlustmetrik werden verrechnet.
   Summe der Kontrollverluste abzüglich Summe mit Meta ergibt den Unterschied.
   Nur gemessene Gleichheit ergibt keinen Zusatznutzen. Fehlende Messung bleibt offen.
   Die Zeitfolge lautet Auswahl, Registrierung, Beobachtung, Kenntnis.
   Neue Zeitfelder sind UTC-Nanosekunden, die Merkmalquellen aus 21 Unix-Sekunden.

Die [Tests](../../../tests/ops/test_double_play_meta_questions_v1.py)
verwenden insbesondere kontrollierte stündliche Renditen des bestehenden
SL11-Tests. Eine dort geänderte Wahl belegt den technischen Pfad.
Ein unabhängiger Nutzen, eine Registrierung oder eine Freigabe folgt daraus nicht.

## Wiederholung

Mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_meta_questions_v1 "$A"/Schritt-12*.json "$A/Schritt-21-Rueckwege-2026-12-17.json.gz" "$A/Schritt-22-Eingangspruefung-2026-12-17.json" --trusted-feedback 3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580 --trusted-preflight fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7
```

Inhaltsdigest `8dd405f156d539b2fee8c4b1891e8e3e9b9d5c741251cb6743cdd2334528e88b`.
