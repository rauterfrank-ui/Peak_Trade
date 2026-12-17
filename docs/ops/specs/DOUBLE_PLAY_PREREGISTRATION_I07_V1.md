---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PREREGISTRATION_I07_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I07 · Zwei vorab getrennte Vergleiche

Ausgangsstand 48996fc86. Der [Archivleser](../../../scripts/ops/prepare_double_play_preregistration_v1.py)
rekonstruiert den bekannten Stand und erzeugt zwei getrennt versiegelte Entwürfe.
Beide stehen auf `WAIT_NEW_INDEPENDENT_REGISTRATION`. Es gibt keinen
freigegebenen Versuch, kein Ergebnisurteil und keine Betriebsumstellung.

## Was bisher beobachtet wurde

Am 16. Dezember 2026 war die Auswertung der alten Sitzungen bereits bekannt.
Das Siegel von Plan 11 trägt 1797454792857362000 ns seit der Unix-Epoche.
Es bindet zwei Paper-Sitzungen, keine neue Prüfung. Die drei bereits
eingesehenen Laufgruppen 49335646858, 49590594194 und 8372691855028772
bleiben einschließlich ihrer parallelen Slots ausgeschlossen.

| Beleg | Bindung |
|---|---|
| Originaldatei im lokalen Prüfarchiv, Commit 7db68b43b2aaeeadbc1e630ae7a30b8501fa7a79 | `11ed929a062189ae5180a61634bf79951e28a93e957fe33753dbfe64aaa7261c` |
| Plan 11, Git-Stand 2efeab0af0e8bdac35c89a061e1e44423d1845f3 | `f1fefa77079e4b2639b16ab1aade69a40f3a049b86b4287030e4d9fc604304a4` |
| Siegel aus Plan und Zeitpunkt | `9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8` |
| Eingabesicht OPT | `f953de20c693bc2e2660256dc67ecd3cfe1376a7ed9ed2863d69301283b0549f` |
| Eingabesicht GVEF | `2a0c173fb5829ccdd21db1c4abdf8708463666452d9fec7f2e94abf835fb9b34` |
| [Vergleich 24](../../../scripts/ops/prepare_double_play_comparison_lock_v1.py) über Urteil 17 | `88108b73699ec75ff04e0003c91685e5810cb711a66a86c0a45a4c9205f291d7` |

Der Leser prüft 07, 08 und 09 über die gebundenen Archivbytes. Aus den
Originalsitzungen, Profilen, Beobachtungen und der Zuordnung aus 10 entstehen
die Eingaben für [Plan 11](../../../src/experiments/double_play_measurement_plan_v1.py).
Alle 46 damaligen Quelldateien werden aus Git nachgerechnet. Die
Git-Objekte der jeweiligen Sitzungsrevision bleiben separat gebunden.
Der Abgleich mit den heutigen Dateien meldet genau eine Abweichung.
I04 änderte [zkp_paper_entry_v1.py](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py)
in bbdb698d2. Mit den heutigen Dateien scheitert die unveränderte
Rücklesung von 24 an `REOPEN_PLAN_READBACK`. Der Archivleser weist die
Abweichung aus und verwendet für die historische Identität die damaligen
Git-Bytes. Neue Entwürfe verwenden den aktuellen, sauberen Git-Stand.

Die getrennte Arbeitskopie e876eb0ac77b9371223e46152a2f76734e7daa9f mit
eigener Python-Umgebung hatte 46 von 46 identische Quelldateien. Dort
rekonstruierte der unveränderte Leser von 24 den gesamten archivierten
Bericht samt Plan-ID. Beide Umgebungen liefen unter CPython 3.11.14 auf
demselben Mac. Eine Wiederholung auf einem zweiten Rechner bleibt offen.

## Prüfung 1 · Lohnt sich die Gegenposition?

Der gemeinsame Ausstieg, die Menge, die Auswahl und der Schutz bleiben
gleich. [Schritt 10](../../../src/experiments/double_play_reopening_v1.py)
vergleicht sofortiges Drehen mit einer Entscheidung anhand des erwarteten
Nettobeitrags der Gegenposition. Positiv bedeutet drehen, bei null oder
negativ bleibt die Position geschlossen. Fehlende Prognose bleibt als
fehlende Wahl sichtbar. Der Kontrollarm sieht die Prognose nie.

Messgröße ist Drehen minus Schließen am selben Endbuch nach Kosten in
der jeweiligen Kontowährung. Schließen minus Halten ist eine andere Frage.
Aus Plan 11 stammen 60 Sekunden ab simuliertem Fill für die Hauptdiagnose,
30 und 180 Sekunden für die Empfindlichkeitsprüfung und höchstens 5 Sekunden
Buchversatz. Das sind diagnostische Horizonte. Sie bestimmen keine Haltedauer.
Das Modell und die Herkunft seines Trainingsstands sind vorab zu binden.
Der Wissenszeitpunkt muss im Training oder in der Entwicklung liegen,
der Prognosezeitpunkt ab Beobachtung und vor der Ausführung. I07 prüft die
Zuordnung und die Wahl, keine Prognosegüte oder realisierten Folgebuchungen.

## Prüfung 2 · Kann der individuelle Schutz die 200 ablösen?

Im verfügbaren Ausgangsstand 9397d04a3 ist die
[200](../../../src/ops/exit_policy_producer_binding_v1/constants_v1.py)
ein absoluter Preisabstand. Eine empirische Herleitung ist dort nicht
belegt. Der [ursprüngliche Auslöser](../../../src/ops/exit_policy_producer_binding_v1/producers_v1.py)
prüft inklusive Grenze bei Long Markpreis ≥ Einstand + 200, bei Short
Markpreis ≤ Einstand − 200. Die Stückzahl, Gebühren und die Markttiefe
gehen in diese Bedingung nicht ein. Der Leser hat für jede Zeile
Richtung, Vorzeichen der Kontrakte, Einstand und Markpreis mit dem
tatsächlichen Eingang der Ausstiegsentscheidung abgeglichen.

| Paper-Beleg | Long | Short | Größter günstiger Preisabstand | Auslösungen | Abweichungen |
|---|---:|---:|---:|---:|---:|
| UP-USDT-SWAP, Slot 2 | 45 | 196 | 0,0012 | 0 | 0 |
| BTW-USD_UM_XPERP-311024, Slot 5 | 1 843 | 2 188 | 0,1121 | 0 | 0 |

Die 4 272 Beobachtungen umfassen Wiederholungen. Sie tragen keine
Aussage zur unabhängigen Überlegenheit des Ersatzes und keinen historischen
Shadow-Nachweis.

Beide Varianten erhalten dieselbe offene Position, denselben Zeitpunkt
und dieselbe Entscheidung ohne das bisherige Schutzsignal. Pflichtausstieg,
Stop, Unterschreitung oder Erreichen der Erhaltungsmarge, reguläres
Schließen und Risikoreduktion haben Vorrang. Ein altes Gewinnsignal
kann sich nicht als Pflichtausstieg ausgeben. Verglichen wird nur bei
regulärem Halten. Eine Gegenposition ist ausgeschlossen.

1. Mark- und Buchzeit liegen zwischen Eröffnung und Kenntnis. Die
   Entscheidung liegt nach Kenntnis oder fällt damit zusammen. Der
   Vergleich verlangt gültige Deckung und vollständige ausführbare Tiefe.
   Das betrachtete Intervall endet vor fälligem Funding. Fehlende
   Finanzierungskosten werden niemals stillschweigend mit null ersetzt.
2. Die Menge in Basiseinheiten entspricht Kontrakten mal Kontraktgröße.
   [I06](DOUBLE_PLAY_SPLIT_I06_V1.md) verrechnet den vorzeichenrichtigen
   Einstieg einschließlich Gebühr mit dem ausführbaren Schließerlös
   über die Buchstufen nach Gebühr. Die Buchwirkung wird einmal gerechnet.
   Nur positives Netto kommt für den individuellen Schutz infrage.
3. [I05](INDIVIDUAL_SLOT_EVIDENCE_I05_V1.md) verwendet Gegenbewegung
   relativ zur Distanz und Gewinn relativ zum Geldwert dieser Distanz.
   Pro zeitlich getrennter, bestätigter Entwicklungsepisode derselben
   Seite, Betriebsart und Vertragsbindung zählt ein passender Punkt.
   Aus dem späteren regulären Schließerlös abzüglich des damals
   ausführbaren Erlöses ergibt sich der Haltemehrwert, umgerechnet
   auf die aktuelle Distanz in Geld. Das Mittel muss negativ bleiben,
   auch nach Entfernen des für Schließen günstigsten Falls. Mindestens
   zwei Episoden sind dafür rechnerisch nötig. Bei fehlender Vorgeschichte
   entsteht kein individuelles Schutzsignal.
4. Die erste Abweichung je Episode eröffnet die spätere Messung.
   Ziel ist der Unterschied der Schließzahlungen nach Kosten bis zum
   gemeinsamen regulären Ende ohne Nachfolger. Offene oder nicht
   belegbare Enden bleiben als unvollständig sichtbar. I07 liefert
   Entscheidungen und keine fiktiven Fills. Die spätere Messung muss
   beide Pfade bis zum Ende belegen.

## Vom Entwurf zum Vergleichsleser

Der [Prüfvertrag](../../../src/experiments/double_play_preregistration_v1.py)
bindet für jede Frage zwei eigene SL01-Kennungen. Die Aufrufer übergeben
den frischen Quellleser `source` aus dem Archivleser. Die 13 Gruppen
umfassen mit I07 insgesamt 65 verschiedene Dateien. Zusätzlich gehen der
vollständige Git-Stand, Python-Implementierung und Version, die
Frage, die Regeln und der gesamte Antrag in die Identität ein. Der
Zufallsstartwert 0 stammt aus Plan 11. Es gibt keine Zufallsziehung.

| Übergang | Was geprüft wird |
|---|---|
| Entwurf → Antrag | Eine veränderliche Regel je Frage. Instrument, Spezifikation, Profil, Währung, Gebührenmodell und Taker-Satz, Slippage, Funding, Risikoregel und Budget, Portfolio, Auswahl und Rotation bleiben je Paar gleich. |
| Antrag → Registrierung | Unabhängig vorgegebener Prüfdigest, Vorgänger, Versuchszahl und festes Gesamtbudget. Jeder Folgeversuch beginnt nach Ablauf des vorherigen. Frühere Daten und Abhängigkeitsgruppen bleiben gesperrt. |
| Zeittrennung | Training → Entwicklung → Validierung → unangetastete Prüfung. Die Fenster umfassen auch den letzten Kenntniszeitpunkt aller Ergebnisse. Zwischen den Fenstern liegt der vorab begründete Sperrabstand. Die Gruppierung muss überlappende Horizonte, Tage, verwandte Instrumente und gleichzeitige Slots zusammenhalten. |
| Registrierung → Lauf | Abschluss der Validierung spätestens bei Registrierung. Siegel vor Erzeugung des gesamten Laufs und vor dem Prüfzeitraum. Entwicklung in Shadow 1 bzw. Paper 2, unabhängige Prüfung getrennt in Shadow 4 bzw. Paper 5. |
| Auswahl → Leser | Slot, Modus, Rolle, Sitzung, Daten, Gruppe, Vertragswerte und zeitliche Reihenfolge des Auswahlbelegs müssen passen. OPT und GVEF rekonstruieren beide Kennungen. Vor der einzelnen Beobachtung liest der Vergleich die Bindung einschließlich der Auswahl erneut. |
| Leser → Ergebnis | Nur die beiden Entscheidungen und ihre Belegbindung. Kein Training auf Prüfwerten, keine Änderung an Konten, Diensten, Handel oder aktiven Schutzregeln. |

Zeitgrenzen und Siegel verwenden ganzzahlige Nanosekunden. Die
Marktbelege liefern Sekunden, die verlustfrei auf dieses Raster passen
müssen. Geldbeträge stehen in der Vertragswährung. Gebührensätze
sind Anteile des Nominals. Die Entwicklungsbelege für den Schutz
werden nur bis zum vorab festgelegten Ende der Entwicklung akzeptiert.

## Zwölf offene Vorgaben für jede Frage

Grundlage sind die offenen Felder von Plan 11. Der vorab geprüfte Antrag
muss für jedes Feld einen eigenen Herkunftsbeleg enthalten.

| Feld | Bedeutung und Form |
|---|---|
| minimum_coverage | Mindestanteil auswertbarer Fälle, größer null und höchstens eins |
| independent_sessions | Positive ganze Zahl unabhängiger Sitzungen |
| effective_sample_size | Positive effektive Fallzahl unter Berücksichtigung der Abhängigkeiten |
| minimum_net_improvement | Nichtnegative wirtschaftliche Mindestverbesserung in Kontowährung |
| uncertainty_method | Referenz auf das Verfahren zur Unsicherheitsschätzung |
| decision_boundary | Referenz auf die Regel für Gewinn, Niederlage, Gleichstand oder unzureichende Evidenz |
| risk_acceptance | Referenz auf die einzuhaltenden Risikobedingungen |
| cost_stress | Referenz auf begründete Belastungsfälle für Kosten |
| multiplicity_correction | Referenz auf die gemeinsame Behandlung der Tests, Varianten und Wiederholungen |
| independent_trial_budget | Positive ganze Höchstzahl vorab zugelassener Versuche |
| independent_stopping_rule | Referenz auf die vorab festgelegte Abbruchregel |
| independent_expiry | Ablaufzeitpunkt in ns passend zum Auftrag und seinem letzten Prüffenster |

Die Formate ersetzen keine fachliche Kalibrierung. Referenzen und
Herkunftsbelege sind SHA-256-Bindungen. Der unabhängige Prüfer muss den
Inhalt, die Zuordnung der Daten zu Gruppen und die Unberührtheit der
Prüfdaten bestätigen. Der künftige Datenbezug identifiziert den geplanten
Erhebungsumfang, keine nachträglich ausgesuchten Ergebnisbytes. Der
Leser kann aus Prüfsummen allein weder die Echtheit der Lieferanten noch
die Vollständigkeit einer extern geführten Versuchshistorie ableiten.
Eine ungültige Zuordnung sperrt den Vergleich. Fehlende Evidenz und
Gleichstand lassen die bisherige Regel unverändert. Eine echte, getrennte
Messung erfordert neue Zeiträume und einen eigenen Laufauftrag für I12.

## Wiederholung

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_preregistration_v1 "$ARCHIV"
```

Der absolute Pfad zeigt auf das lokale Prüfarchiv mit jeweils genau einer
JSON- oder komprimierten JSON-Fassung der Schritte 07, 08, 09, 11, 17 und 24.
Die Originalprofile und Eingangsbelege werden lokal benötigt. Ausgabe nur
auf der Standardausgabe. Die [Tests](../../../tests/ops/test_double_play_preregistration_v1.py)
verwenden für vollständige Anträge ausschließlich künstliche Daten.
Ihre Zahlen sind keine Vorschläge für die künftigen Betriebswerte.
