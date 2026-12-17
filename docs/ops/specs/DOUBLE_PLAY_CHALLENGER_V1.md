---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_CHALLENGER_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 17 · Getrennte Urteile über die erste Double-Play-Variante

**Ergebnis vom 16.12.2026.** Beide Parameterprüfungen bestehen. Die
wirtschaftliche Bestätigung bleibt für beide Sitzungen gesperrt. Es gibt
weder eine Rangfolge noch einen Wechsel. Die 57 historischen Entscheidungen
bleiben einzeln mit ursprünglicher Kette, Ausschluss und späterer Messung
auffindbar. Die Rückgabe ist ein lokaler Forschungsbeleg ohne Trainingsrecht.

## Rollen und Abnahme

Der historische Master § 11 verlangt identische Bedingungen und verbietet
den autonomen Austausch. Die [SL06-Implementierung](../../../src/experiments/canonical_champion_challenger_v1.py)
aus `9397d04a3` prüft die Paare über SL05. Ihre vollständige Wertung
fordert vor der Vergleichsprüfung für jede Kennung eine endliche Zahl und
rangiert formal vergleichbare Kandidaten. Der [Leser](../../../scripts/ops/prepare_double_play_challenger_v1.py)
ruft für diese bereits in [Schritt 16](DOUBLE_PLAY_ROBUSTNESS_V1.md)
abgelehnten Paare ausdrücklich nur die Paarprüfung von SL06 auf. Er gleicht
die Vergleichskennung, Rollen, Zulässigkeit und Gründe mit SL05 ab.
`scores` und `ranking` bleiben leer. Ein Ersatz durch Null würde einen
fehlenden Kontostand zum gemessenen Ergebnis machen.

- Der Champion ist die vorab registrierte Forschungsreferenz
  `baseline` mit sofortiger Umkehr nach zulässigem Ausstieg.
  Eine produktive Champion-Kennung wird damit nicht festgelegt.
- Der einzige Challenger je Sitzung ist `candidate`. Nur bei positivem
  geschätztem Zusatznutzen eröffnet er die Gegenposition. Bei Gleichstand
  oder Nachteil schließt er. Vor der ersten Schätzung bleibt die
  gemeinsame Vorgeschichte bestehen. Andere Schätzer, Randhorizonte und
  Kontrollen aus 14 bis 16 dürfen keinen zweiten Challenger einschleusen.
- Der feste Langzeitvergleich `original` folgt den damaligen Buchungen,
  auch hinter dem später erkannten Veto. Er behält eine eigene Pfadkennung.
  Bei UP wäre der Vergleich mit diesem Konto anstelle der registrierten
  Referenz ein Austausch der Vergleichsgrundlage.

## Herkunft und Reihenfolge

1. Die [Vorprüfung](../../../scripts/ops/prepare_double_play_robustness_v1.py)
   rekonstruiert den vollständigen Bericht aus 16 aus den gebundenen
   Eingaben. Das Versuchsgedächtnis aus 12 wird aus den Originalketten
   neu aufgebaut. Seine Kennung muss zur Referenz aus 13 passen.
   Die 57 historischen Belege für `self_learning` bestätigen jeweils
   die damalige Mechanik. Ihr Wirtschaftsurteil bleibt BLOCKED.
2. Schritt 10 wird erneut aus 07, 08 und 09 einschließlich der Prüfung
   der Austrittsbedingungen erstellt. Der GVEF-Leser rekonstruiert
   den [Messplan aus 11](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) einschließlich
   der ursprünglichen, versiegelten Code- und Umgebungsangaben. Er prüft
   den externen Anker und die Zuordnung beider Versuchskennungen.
   Die registrierte Revision `2efeab0af` bleibt die Herkunft beider
   Varianten. Der aktuelle Quellbaum und der Leser werden separat gehasht.
3. Je Sitzung binden zwei getrennte Pfadkennungen, der feste Ausgangspfad,
   Beobachtungen, Kostenmodelle, Messplan, Horizont, Prognosen und
   Robustheitsbelege den Auftrag. Der
   [GVEF-Prüfer](../../../src/evaluation/golden_vectors/evaluators/optimization_universe_v1.py)
   liest die ursprünglichen Parameter in der Reihenfolge Referenz,
   Variante, Referenz, Variante. Der [gebundene Lauf](../../../src/evaluation/golden_vectors/integration/bounded_required_domain_fanout_v1.py)
   aus `4c815b71d` prüft Matrix, Korpus, Ergebnisabdeckung, Wiederholung,
   Registrierung und erneute Lesbarkeit. Der Seed 0 stammt aus 11.
   Der Prüfer trifft keine Zufallsauswahl.
4. Pflichtbereich ist `optimization_universe` mit
   `OPT_PARAMETER_AND_NO_APPLY`. Die Veränderung betrifft ausschließlich
   `immediate_reopen` von `ALWAYS` zu `ONLY_POSITIVE_EXPECTED_NET`.
   Ranking und Auswahl bleiben fixiert, der produktive Handelspfad ist
   unberührt, Selbstlernen empfängt den Befund und die MI-Modellablage
   bleibt unverändert. Alle vier Ausnahmen tragen einen eigenen Grund.
   Die getrennten Konfigurationsprüfsummen für Ranking und Auswahl folgen
   dem [vorhandenen Forschungsleser](../../../scripts/ops/scheduled_learning_research_v1.py)
   bei `3f9e5ee6c`. Der GVEF-Vertrag prüft Mechanik. Die
   [Wirtschaftsprüfung](../../../src/evaluation/golden_vectors/integration/evaluation_receipt_v1.py)
   lässt unabhängige Vergleichs- und Marktdaten, Funding, Unsicherheit und
   den noch unbestätigten Wirtschaftsvertrag ausdrücklich offen.
5. Die [fachliche Gegenrechnung](../../../src/experiments/double_play_challenger_v1.py)
   bewertet Regelbefolgung, Schutz, Ausführung und Nettoeffekt separat.
   Der Leser nutzt dieselben historischen Märkte und dieselben Quellen.
   Diese Unabhängigkeit der Rechnung erzeugt keine neue Marktstichprobe.
   Die Rückgabe wird nach einer JSON-Rundreise auf Vollständigkeit geprüft
   und je Entscheidung und Ergebnisart indiziert. Keine Schreibverbindung
   zum laufenden Lernzustand, zu Orderpfaden oder zu einer Freigabe.

## Fünf Urteile je Sitzung

| Bereich | UP-USDT-SWAP | BTW-USD_UM_XPERP-311024 |
|---|---|---|
| Mechanik | OPT PASS, Wirtschaft BLOCKED | OPT PASS, Wirtschaft BLOCKED |
| Entscheidungstreue | Zwei gemeinsame Anfangswechsel, danach Schließen bei 3. Referenz stoppt vor Wechsel 7. | Zwei gemeinsame Anfangswechsel, Drehen bei 3, Schließen bei 4. |
| Schutz | Offen. Referenz 4 und Variante 2 Stopbeobachtungen an regulären Paketen. | Offen. Referenz 12 und Variante 2 Stopbeobachtungen an regulären Paketen. |
| Ausführung | Alle belegten Buchungen im jeweiligen Zeitraum nachgerechnet. 31 Short-Kontrakte der Referenz am Veto weiter offen. | Buchungen geprüft. Sechs Kontrakte der Referenz nur auf der Schlusskopie bewertet. |
| Nettoeffekt | Kein gemeinsames Ende, kein Differenzwert. | +0,56008065 USD gegenüber der Referenz. Rein beschreibend. |
| Entscheidung | REJECTED_COMPARABILITY | INSUFFICIENT_EVIDENCE |

Eine Stopbeobachtung bezeichnet eine Kurslage relativ zur gebundenen
Stopmarke. Sie zählt keinen bestätigten Stoppauftrag, keine eigenständige
Gefahr und keinen Schaden. Bei UP kommen während blockierter Versuche
60, 19 und 5 Beobachtungen für Original, Referenz und Variante hinzu.
Die Prüfung liest Position, Vorzeichen und Stop vor der Aktion und nach
der Buchung getrennt. Für eine Bewertung der Schutzwirkung fehlt der
unabhängige Sollzustand.

## Ausführung und Kosten

| Konto | reguläre Pakete | Wartezustände | Buchungen + Schlusskopie | Umsatz | Gebühr | Netto |
|---|---:|---:|---:|---:|---:|---:|
| UP Original · USDT | 241 | 209 | 11 + 1 | 507,6930 | 0,25384650 | −1,93084650 |
| UP Referenz · USDT | 187 | 139 | 7 + 0 | 306,6010 | 0,15330050 | offen |
| UP Variante · USDT | 241 | 76 | 4 + 0 | 142,9830 | 0,07149150 | −0,41049150 |
| BTW Original · USD | 4.031 | 0 | 48 + 1 | 2.002,3088 | 1,00115440 | −1,30695440 |
| BTW Referenz · USD | 4.031 | 0 | 48 + 1 | 2.002,3088 | 1,00115440 | −1,30695440 |
| BTW Variante · USD | 4.031 | 0 | 5 + 0 | 175,1475 | 0,08757375 | −0,74687375 |

Die [Vertragswerte](DOUBLE_PLAY_COMPARISON_V1.md) ergeben 25,0304 USDT
und Faktor 10 bei UP, 25 USD und Faktor 1 bei BTW. Der historische
Paper-Satz 0,0005 wird mit dem ausgeführten Umsatz multipliziert.
Buchpreise enthalten Spread und die Auswirkung der erreichten Tiefe.
Die ungünstige Abweichung vom Mark wird geprüft und kein zweites Mal
abgezogen. Vor der jeweiligen Fälligkeit wurden null Fundingzahlungen
gebucht. Daraus folgt kein angenommener künftiger Satz von null.

Die Kontrollrechnung führt Menge, gewichteten Preis, realisierten und
offenen Bruttobeitrag, Gebühren und freie Mittel fort. Der Kontokern
addiert erst Anfangskapital, realisierten und offenen Beitrag und Funding,
dann zieht er Gebühren ab. Der direkte Zahlungsstrom summiert Verkäufe
positiv und Käufe negativ, jeweils abzüglich Gebühr. Bei gerundeten
periodischen Durchschnittspreisen weicht die direkte Zwischenbewertung
in jedem der drei UP-Pfade an 14 und in den beiden langen BTW-Pfaden an
je 1.204 Zuständen um −10⁻²⁶ von der Kontorechnung ab. Der Bericht
enthält die Häufigkeiten. Alle abgeschlossenen Endsalden müssen exakt
mit den Zahlungsströmen übereinstimmen. Es gibt keine Toleranzschwelle.
Bei BTW übersteigt die Gebührendifferenz von 0,91358065 USD die
Nettoverbesserung. Vor Gebühren beträgt die Differenz −0,35350000 USD.
Die unterschiedliche Exposition bleibt ein Ausschlussgrund.

## Was jede Entscheidung zum Lernen beiträgt

Die 60 Sekunden stammen aus dem versiegelten Hauptvergleich.
30 und 180 Sekunden bleiben Sensitivitäten. Zeitpunkt der Kenntnis
muss strikt vor dem nächsten Beobachtungszeitpunkt liegen. Je Richtung,
Sitzung und Instrument wird der Mittelwert der früheren Nettoeffekte
je Nominalwert mit dem aktuellen Nominalwert multipliziert. Null trennt
Vorteil und Nachteil der Alternativen. Es wurde keine neue Prozentgrenze
eingeführt. H steht für Halten, S für Schließen und U für Drehen.
Der Ausstiegsbeitrag ist S minus H, der zusätzliche Einstiegsbeitrag
U minus S. Drehen ergibt gegenüber der drehenden Referenz null Differenz,
Schließen ergibt S minus U. Fehlende Messungen bleiben leer.

| 60-Sekunden-Einzelurteil | UP | BTW |
|---|---:|---:|
| Vorteil | 1 | 27 |
| Nachteil | 0 | 10 |
| Gleichstand | 0 | 3 |
| Offen | 5 | 7 |
| Ausgeschlossen | 4 | 0 |

Unter den 12 offenen Fällen fehlen sechsmal die Prognose und fünfmal
ein rechtzeitiges Buch. Ein Fenster liegt am Ende der Aufzeichnung.
Ein Veto und drei davon abhängige Wechsel sind ausgeschlossen.
Die 41 messbaren Einzelfälle beantworten die lokale Frage bei jeweils
wiederhergestelltem Originalzustand. Die Ergebnisse dürfen wegen
Überschneidungen und abweichenden Folgezuständen nicht summiert werden.

Nur drei Folgeentscheidungen mit eigener Schätzung erreichte die
Variante auf ihrem [Kontoverlauf](DOUBLE_PLAY_PATHS_V1.md). Jede
stützte sich auf genau eine verfügbare, richtungsgleiche Vorgängermessung.

- **UP 3** schloss bei erwarteten −0,30211650 USDT Zusatznutzen.
  Das spätere Buch kam zu spät. Die Wahl ist nachvollziehbar, die
  lokale wirtschaftliche Wirkung bleibt offen.
- **BTW 3** drehte bei erwarteten +0,07681233 USD. Der spätere
  Zusatznutzen gegenüber Schließen betrug +0,02733930 USD.
  Die Referenz drehte ebenfalls. Deshalb ist die Paardifferenz null.
- **BTW 4** schloss bei erwarteten −0,01871419 USD. Schließen war
  gegenüber Halten um 0,06156920 USD günstiger. Drehen hätte zusätzlich
  0,00030170 USD erbracht. Die Entscheidung entsprach der Regel
  und verlor lokal diesen Betrag gegenüber der Referenz. Die neun
  weiteren negativen Fälle liegen nach der Schließung. Sie bleiben
  als Gegenproben mit `reached=false` erhalten.

Der Bericht enthält die ungekürzten Beträge und die GVEF-Belege.
Im Abschnitt `learning` finden sich je Frage und Sitzung die fünf
Urteile, die Ausschlüsse und die nach Ergebnisart geordneten
Entscheidungen. Die Referenz verbindet jede Rückgabe mit der vollständigen
Fallzeile. Verluste führen zur Frage nach entgangenem Nutzen, offene
Fälle behalten ihren Messgrund, ausgeschlossene Fälle ihre Vetokette.
`trainable=false` verhindert eine Interpretation als Trainingsfreigabe.
Die Auswertung verändert weder Gewichte noch Einstellungen.

## Wiederholung und Gegenproben

Der [Testbestand](../../../tests/ops/test_double_play_challenger_v1.py)
prüft Reihenfolge, Wiederholung, neu gehashte Falschzuordnungen, Kosten,
Zeitgrenzen, Ergebnisvorzeichen, unvollständige Konten und Rückgabe.
GVEF schreibt seinen Prüfkorpus und seine Belege ausschließlich in
ein temporäres Verzeichnis des einzelnen CLI-Laufs. Die Korpusreferenz
ist relativ, die Prüfsumme bindet die vollständige Momentaufnahme.
Der Abgleich erfordert denselben Quellbaum und dieselben Quellen.
Die ursprünglichen Rollen und Zeitangaben werden aus den gebundenen
Eingaben gelesen. Alle Pfadvariablen bezeichnen lokale Archivdateien.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_challenger_v1 \
  "$STEP07" "$STEP08" "$STEP09" "$PLAN11" "$GZ13" "$GZ14" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024 \
  --trusted-forecast f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616 \
  --rules "$RULES15" --trusted-rules f06dabb72c91787840cf1a7d20b2557e1bb29a523c72ec64b4c2a5cbb9365fad \
  --paths "$GZ15" --trusted-paths c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34 \
  --protocol "$RULES16" --trusted-protocol 28f0cc32c71d116bb7d71b5e2ea6586ebb52a08339d249160feebdb5b28c2e8e \
  --memory "$MEMORY12" --robustness "$GZ16" --trusted-robustness ad8123c5d72cf75dbb7e26172a1350bcb00eeaae8df08769f529646c12bcdc71 \
  --verify "$GZ17" --trusted-review a7bfee13d75cc4d44f1bd0f59df92184704f190a0af7bec24ee44d712f59c34d
```

## Grenze der Rückgabe

Die erweiterte Prüfung am 16.12.2026 ergab 663 bestandene Tests
einschließlich der 36 neuen Gegenproben und einen bestehenden Konflikt.
Im [älteren Referenztest](../../../tests/evaluation/golden_vectors/test_measured_learning_reference_v1.py)
gelingt die GVEF-Registrierung. Der anschließende Aufruf erwartet eine
Meta-Auswertung archivierter Shadow-Daten. Der [Meta-Eingang](../../../src/experiments/canonical_meta_learning_v1.py)
verlangt für diesen Pfad einen verifizierten Archivbezug und weist den
Aufruf ohne diesen Bezug mit `TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING`
ab. Derselbe Test scheitert bei `18d5b48a4` ohne Schritt 17. Der Fehler
bleibt offen. Die neue Rückgabe ist für die Auswertung lesbar.
Eine Zulassung zum Modelltraining oder ein automatischer Übertrag an
Meta ist damit nicht belegt.
