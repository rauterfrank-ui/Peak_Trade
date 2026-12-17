---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_SHADOW_SIGNAL_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 25 · Signal, Markttiefe und Schutz in Shadow 1 und 4

**Stand 17.12.2026** · Der [Archivleser](../../../scripts/ops/prepare_double_play_shadow_signal_v1.py)
liefert `WAIT_FOR_REGISTERED_SHADOW_1`. Es liegen null Messungen für
diese Fragestellung vor. [Schritt 24](DOUBLE_PLAY_COMPARISON_LOCK_V1.md)
hat für UP und BTW historische Vergleichspaare und keinen unabhängigen
Auftrag übergeben. Keines der sechs vorgefundenen Instrumentprofile
stimmt mit diesen Instrumenten überein.

## Archivprüfung

| Serie | Slot | Instrument | Befund |
| --- | --- | --- | --- |
| 49335646858 | 1 | ACT-USD_UM_XPERP-310704 | Datenlücke 677,862 s |
| 49335646858 | 4 | O-USD_UM_XPERP-310620 | Datenlücke 136,829 s. Zusätzlich fehlen die erforderliche Brücke und Wirtschaftsmetriken. |
| 49590594194 | 1 | SHELL-USDT-SWAP | Abbruch vor dem Start, Funding außerhalb des I17-Fensters |
| 49590594194 | 4 | O-USD_UM_XPERP-310620 | Transportfehler, Zeitüberschreitung beim Start des Shadow-Workers |
| 8372691855028772 | 1 | IMX-USDT-SWAP | DNS-Auflösung fehlgeschlagen, Wiederverbindungsbudget erschöpft |
| 8372691855028772 | 4 | ZRX-USDT-SWAP | DNS-Auflösung fehlgeschlagen, Wiederverbindungsbudget erschöpft |

Die Lücken sind gerundete Zeitdifferenzen aus den jeweiligen Abschaltbelegen.
Die Einzelbelege enthalten die ungekürzten Ereigniswerte. Fünf Sitzungen
hatten jeweils 7 200 geplante Sekunden. Der
[Verifizierer](../../../src/ops/integrated_paper_shadow_observation_wallclock_session_execution_v1/bundle_verifier_v1.py)
bestätigt die Integrität der fünf abgebrochenen Pakete. Alle fünf tragen
`ABORT` und `incomplete=true`. Der sechste Beleg stammt aus der Steuerung
vor Sitzungsbeginn. Die Abschaltung allein lässt keinen Schluss über
Fehlalarm oder Gefahr zu. Es gibt keine nachträgliche Registrierung.

## Zeitliche und fachliche Bindung

1. Der [Vergleich](../../../src/experiments/double_play_shadow_signal_v1.py)
   prüft die registrierte Frage, beide Experiment- und Parameterkennungen,
   Instrumentprofil, Kosten, Währung, Softwarestand, Modell und Horizont.
   Die Regeln stammen aus der Double-Play-Wiedereröffnung. Der
   [separate MA-Versuch](../../../src/experiments/scheduled_candidate_shadow_v1.py)
   kann seine eigene Kennung oder Rendite hier nicht einsetzen.
2. Shadow 1 liefert den Entwicklungsbefund einschließlich Ursache der
   Entscheidungsabweichung und Messfehler. Erst nach Abschluss darf ein
   späterer Shadow-4-Plan auf diese Kennung zurückgreifen. Die Variante
   und der Modellhash bleiben gleich. Sitzung, Serie, Daten, Entscheidung
   und Manifest müssen wechseln. Der frühere Zielzeitpunkt muss vor dem
   neuen liegen. Der Prognosewert wird vom vorgelagerten Modell geliefert.
   Vor Erstellung der jeweiligen Sitzung werden Wert, Einheit und absoluter
   Zielzeitpunkt gebunden. Ein späterer Austausch scheitert am Prüfanker.
3. Der Leser bindet Auswahl und Ladebeleg aus 24 und liest das gemeinsame
   Ereignis durch die bestehende Entscheidungsfunktion. Nur die Variante
   erhält die vor der Entscheidung verfügbare Nettoschätzung in der
   Quotewährung. Positiv führt zur Umkehr, negativ oder Null zum Schließen.
   Fehlt die Schätzung, bleibt die Wahl offen. Die Entscheidungsabweichung
   muss vor dem hypothetischen Ausführungszeitpunkt feststehen. Eine
   fehlende Prognose liefert keinen Entwicklungsbeleg für Shadow 4.
4. Für den zusätzlichen Signaltest ist die logarithmische Markpreisänderung
   als dimensionslose Messgröße gewählt. Startmarke am hypothetischen
   Ausführungszeitpunkt, Zielmarke exakt einen registrierten Horizont später.
   Der Wert ist ln(Zielmarke / Startmarke). Die Differenz aus Messung und
   Vorhersage geht an die [Abweichungsprüfung](DOUBLE_PLAY_REALITY_GAP_V1.md).
   Der Horizont wird aus 24 gelesen, historisch 60 Sekunden. Marktzeiten
   der Eingabe sind Unix-Sekunden, die Bindungen verwenden UTC-Nanosekunden.
   Für beide Marken sind Finalität, Zeitpunkt, Kenntnis und Gültigkeit
   Pflicht. Es gibt keine frei gewählte Nachfrist und keinen Ersatzkurs.
   Die [reguläre O4-Folgeprüfung](../../../scripts/ops/prepare_scheduled_learning_v1.py)
   mit zwei finalen Stundenbalken bleibt getrennt.
5. Sichtbare Mengen der passenden Buchseite werden in nativen Kontrakten
   je Variante mit dem Betrag der Ausgangsposition beim Schließen bzw.
   der Differenz zwischen Ziel und Ausgang bei der Umkehr verglichen.
   Fehlendes Buch bleibt offen. Markttiefe belegt weder Fill noch Kosten
   noch Kontogewinn. Schutzantwort und unabhängige Gefahrenreferenz gehen
   an die [Schutzprüfung](DOUBLE_PLAY_REGIME_V1.md). Beide müssen zum
   Entscheidungszeitpunkt bekannt und gültig sein. Ohne Referenz bleibt
   die Qualität offen, auch bei einer nachgewiesenen Abschaltung.
6. Der Archivadapter für Folgemessungen prüft Manifest und genau die
   ausgewählte typisierte Entscheidung einschließlich Marktbezug, Slot,
   Uhrzeit und Eingabedigest. Ein Abbruch erhält eine eigene Rückgabe
   ohne Messwert. Die Rückgabe ist für Lernweg A gekennzeichnet.
   Keine Trainingserlaubnis, keine automatische Übernahme und kein
   Schreibzugriff auf Lern- oder Betriebsdaten.

Die [Tests](../../../tests/ops/test_double_play_shadow_signal_v1.py)
verwenden kontrollierte Zeiten und getrennte Testdaten. Die Herkunft der
externen Prüfanker, der Vorhersage, der Randdaten, der beiden finalen
Marken und der unabhängigen Gefahrenreferenz muss der jeweilige Erzeuger
belegen. Die isolierten Funktionen liefern versiegelte Rückgaben. Eine
dauerhafte Zustellung oder ein autonomer Betrieb ist damit nicht belegt.

## Archiv erneut prüfen

Mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_shadow_signal_v1 "$A/Schritt-24-Vergleichsbindung-2026-12-17.json" --trusted-lock 88108b73699ec75ff04e0003c91685e5810cb711a66a86c0a45a4c9205f291d7
```

Inhaltsdigest `014fc01266b59178f4ad22d028fe7364ccaf6c0189c03ab761d28dd4c2246474`.
