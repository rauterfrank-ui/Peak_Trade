---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FEEDBACK_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 21 · Drei Rückwege bis zum nächsten Leser

**Stand 17.12.2026 · Lokale Prüfung an abgeschlossenem Material.**
Der [Leser](../../../scripts/ops/prepare_double_play_feedback_v1.py) prüft
den Rückweg von 17 bis 20. Das Archiv zeigt eine einzige veränderte
isolierte Double-Play-Wahl, keine geänderte historische OPT-Auswahl und
keinen unabhängig bestätigten Vorteil. Es gibt keine automatische
Meta-Steuerung, Wiederholung, Parameterübernahme oder Freigabe.

## Belege und Zuständigkeit

Der Leser bindet das [GVEF-Urteil](DOUBLE_PLAY_CHALLENGER_V1.md) samt
Vergleichsausschluss und Trainingsverbot erneut an die ursprüngliche
Übergabe. Er reproduziert die [Zuordnung zum Regime](DOUBLE_PLAY_REGIME_V1.md)
und die [Kapitalbeobachtungen](DOUBLE_PLAY_PORTFOLIO_V1.md), prüft die
[Abweichungen](DOUBLE_PLAY_REALITY_GAP_V1.md) gegen die gebundenen
Prognosen und rekonstruiert das [Versuchsgedächtnis](DOUBLE_PLAY_MEMORY_REPORT_V1.md)
einschließlich der nativen Suchkontrollen. Die beiden historischen
Sitzungen waren bereits bei der Entwicklung bekannt. Die Slotnummer
allein macht keine davon zu einer unabhängigen Folgeprüfung.

| Quelle und Zweck | Lokaler Leser | Anzahl | Folge |
| --- | --- | ---: | --- |
| 19 · Schutz | Schutzprüfung | 4 272 | Auf unabhängige Gefahrenreferenz warten |
| 20 · Kapital | Portfolioforschung | 4 272 | Auf gemeinsame Kontoreihe warten |
| 17 und 18 · Original | Selbstlernen | 44 | Nur archivierte Messung nachrechnen |
| Fehlendes oder verspätetes Ergebnis | Datenprüfung | 9 | Messbarkeit klären |
| Veto und Folgeausschlüsse | Selbstlernen | 4 | Ausschluss erhalten |
| Quote | Kostenforschung | 57 | Auf unabhängige Bücher warten |
| OPT-Entscheidung | Meta im Selbstlernen | 57 | 48 frühere Messungen erhalten, neun Wiederholungen geschlossen |
| Einzelmerkmal | Lernforschung | 106 | Zwei getrennte Fragen je zulässigem Fall |

8 821 eindeutige Eingänge nach Quelle und Zweck. Das sind keine
8 821 unabhängigen Stichproben. Die 57 Quotenbelege betreffen 47
unterschiedliche Kombinationen aus Instrument, Tickzeit, Bid und Ask.
Der Bericht trennt die ursprüngliche Kennung, den Eingang und den
lokalen Lesevermerk. Ein identischer erneuter Empfang verweist auf
den ersten Beleg. Widerspruch, unpassende Rolle, falscher Empfänger
oder verspäteter Eingang stoppen die Auswertung. Der Archivstichtag
ist die Erstellung von 18. Bei fehlendem Messzeitpunkt bezeichnet er
die Sichtbarkeit des Archivbefunds. Er ersetzt keine Marktzeit.

Die Vermerke zu Schutz und Kapital dokumentieren die Zuständigkeit
im Offline-Abgleich. Sie belegen keine frühere Zustellung an laufende
Dienste. Fehlende Grundlagen bleiben unter Verantwortung der
Offline-Forschungsprüfung offen. Technische Quittungen erzeugen
keinen Auftrag. Lernweg B als wirtschaftliche Quelle bleibt von der
Funktion der Schleife B getrennt.

## Schleife A · Originalentscheidung

Der [Prognoseleser](../../../src/experiments/double_play_forecast_v1.py)
aus `184148df1` erhält das ursprüngliche Paket. Das 60-Sekunden-Ziel
bleibt der Nettobeitrag der Umkehr gegenüber Schließen nach Buchkosten.
Vor jedem Fall werden nur bereits empfangene gleichgerichtete Ergebnisse
derselben Sitzung verwendet. Die Rechnung prüft zuerst die eingefrorene
Prognose am späteren Ergebnis, dann den um den messbaren Fall erweiterten
Stand. Der Quotient aus Nettobeitrag und Nominal macht frühere Größen
vergleichbar. Der Mittelwert wird für den nächsten Fall mit dessen
Nominal multipliziert. Anzahl, Spannweite, Vorgänger und die Empfindlichkeit
beim Weglassen einzelner Fälle bleiben sichtbar. Die Spannweite ist
kein Konfidenzintervall.

Die Gegenprobe nimmt für denselben nächsten Fall nur das jüngste bekannte
Ergebnis heraus. Der ursprüngliche Wahlmechanismus liest beide Werte.
Von 53 zulässigen Fenstern waren 44 messbar, darunter drei ohne frühere
Schätzung. In 43 Fällen lagen zwei numerische Schätzungen vor.
Alle 43 änderten sich. Für 38 gab es ein späteres Ergebnis. Der absolute
Fehler sank 22-mal und stieg 16-mal. Aus den fünf fehlenden Ergebnissen
wird keine Null.

Nur bei BTW Nr. 9 änderte sich die Wahl. Drei Vorgänger ergaben
+0,00356843 USD, vier ergaben −0,01273499 USD. Damit wechselte das
isolierte Modell von Umkehr zu Schließen. Die spätere Beobachtung
betrug −0,13356570 USD. Die rechnerisch vermiedene Belastung liegt
außerhalb des tatsächlich erreichten Kandidatenpfads. Die echte
historische Core-Fortsetzung aus `041a13858` hatte in den 52 erweiterten
Berichten jeweils null gepaarte Folgemessungen. Das erneute Rechnen
verändert keinen gespeicherten Lernstand.

## Schleife B · OPT und das Nein zur Wiederholung

Die [native Fortsetzung](../../../src/experiments/scheduled_learning_continuation_v1.py)
prüft das unveränderte Archiv, die ursprünglichen Fehler, Kosten und
Messungen und stellt der tatsächlichen Suche die Kontrolle ohne Meta
gegenüber. Die deterministische Suche verwendete Startwert 42 und
Budget eins je Suchschritt. Beide stammen aus den jeweiligen Belegen.

52 Startschritte hatten keinen Meta-Vergleich. In 104 weiteren Schritten
gab es keine Vorschläge. Der Router hielt die Klasse UNKNOWN zurück.
Die Wahl blieb in allen Paaren gleich. Damit ist eine Auswahlwirkung
eines aktiven RESEARCH_CHOICE-Hinweises an diesen Fällen unbelegt.
Fünf ältere Ketten haben keine entsprechende native Routenprüfung.
Die positive Weitergabe eines zulässigen Hinweises wird separat in
den [Fortsetzungstests](../../../tests/ops/test_scheduled_learning_continuation_v1.py)
geprüft.

Bei neun UP-Fällen lehnte die Kandidatenprüfung die Wiederholung der
Fenster 20 und 50 ohne neuen Prüfgrund ab. Der lokale Meta-Leser
bindet diese Entscheidung an Hypothese, konkrete Fehler-IDs,
frühere Messung und den gemessenen Folgeversuch. Die Ablehnung erhöht
nur den Prozesszähler. Der Preis, die frühere Messung und der
Marktbeobachtungszähler bleiben unverändert.

Die gesonderte Gegenprobe nutzt die Archivregel der
[Suche](../../../src/experiments/canonical_advanced_search_v1.py)
aus `9f79479bd`. Auch ohne Duplikathinweis wäre der Versuch bereits
gemessen. Nur 30 und 50 bleiben als neue Kombination übrig. Ihre Messung
ist in allen 57 Ketten belegt. Ein entgangener Vorteil des verhinderten
Versuchs ist unbekannt. Für die Kostenfrage braucht es eine neue
unabhängige Periode vergleichbarer Bücher oder einen belegten Messfehler
und anschließend eine erneute Zulässigkeitsprüfung. Weder der alte
Modellwert von fünf Basispunkten noch eine einzelne Quote wird übernommen.

## Schleife C · Lerngrundlage

Die [Offline-Prüfung](../../../src/experiments/double_play_feedback_v1.py)
vergleicht die Grundschätzung jeweils mit genau einem Merkmal aus 14.
Die Varianten verwenden dieselben zeitlich zulässigen Ausgangsfälle.
Die Grenze für die Gruppierung ist jeweils der Mittelwert des Merkmals
im bisherigen Verlauf. Die kombinierte Variante bleibt ausgeschlossen.
Die [Weitergabe](../../../src/experiments/scheduled_learning_feedback_v1.py)
validiert LEARNING_REPRESENTATION und erzeugt einen lokalen Prüfplan.
Eine Folgefrage liest die letzte bereits bekannte passende Plan-ID und
die frühere Änderung des Brier-Fehlers. Vorzeichen jeweils Grundfehler
minus Variantenfehler. Ein positiver Wert bedeutet kleinere Fehler.

| Merkmal | Paare BTW | Mittlere Brier-Reduktion | Mittlere Reduktion des absoluten Fehlers in USD |
| --- | ---: | ---: | ---: |
| Gegenbewegung relativ zur Distanz | 40 | −0,080785 | −0,005493 |
| Spread in Basispunkten | 40 | −0,049171 | −0,006431 |

Bei UP fehlten gepaarte Varianten. Je Merkmal gab es 43 Folgezugriffe
auf 38 unterschiedliche frühere Befunde. 38 Zugriffe trafen auf eine
weitere gepaarte Messung. Je Merkmal unterschieden sich zwei isolierte
Zahlungsbeiträge. Die Varianten nutzen überlappende Beobachtungen.
Die Befunde begründen weder eine dauerhafte Entfernung noch die
produktive Aufnahme eines Merkmals.

## Offene Abnahme und Wiederholung

Die [Vertragstests](../../../tests/ops/test_double_play_feedback_v1.py)
prüfen auch die getrennte Rückgabe einer unabhängigen Prüfung. Sie
verlangt eine vorher gebundene Version, eine andere Sitzung, zeitlich
passende Messung, GVEF-Bezug und Unsicherheit. Die Herkunft der
Vertrauensanker muss vorgelagert bestätigt sein. Nur das gebundene
Urteil bleibt in der Validierungsrolle. Es fehlen eine echte neue
Voranmeldung und unabhängige Folgebelege aus 24 bis 27. Keine
Weitergabe von Prüfdaten an Training oder Merkmalsauswahl.

Im Entwicklungsstand mit der Shellvariablen `A` für das lokale
Prüfarchiv und den ursprünglichen lokalen Quellen ausführen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_feedback_v1 "$A"/Schritt-06-Pruefbelege*.json "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-13-Einzel*.gz "$A/Schritt-18-Abweichungsbelege-2026-12-16.json.gz" --trusted-gaps bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f --regime "$A/Schritt-19-Regime-und-Entscheidungen-2026-12-16.json.gz" --trusted-regime a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca --portfolio "$A/Schritt-20-Kapital-und-Portfolio-2026-12-16.json.gz" --trusted-portfolio c68d21ebd68dfc1db45082f95b1e46f1794bfe436bb60a3e6ca02537192bb475 --plan "$A"/Schritt-11*.json --forecast "$A"/Schritt-14-Prog*.gz --review "$A/Schritt-17-Unabhaengige-Urteile-2026-12-16.json.gz" --memory "$A"/Schritt-12-Versuch*.json \
  --verify "$A/Schritt-21-Rueckwege-2026-12-17.json.gz" \
  --trusted-feedback 3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580
```
