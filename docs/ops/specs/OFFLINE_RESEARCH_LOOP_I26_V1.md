---
docs_token: DOCS_TOKEN_OFFLINE_RESEARCH_LOOP_I26_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I26 · Automatisierter Offline-Forschungsablauf

Stand 18.12.2026 auf [I25](PORTFOLIO_LEARNING_I25_V1.md), Basis `afff27c88`.

**In 57 von 57 archivierten Ketten ist die Wirkung auf die nächste
Hypothese nachweisbar.** Beide Folgesuchen jeder Kette wählten einen
anderen Kandidaten, wenn die Information über bereits gemessene Varianten
fehlte. Bei allen 114 Gegenproben fiel die Wahl dann auf ein schon
gemessenes Experiment. Meta erzeugte in diesen Ketten keinen eigenen
Vorschlag. Die Wirkung stammt hier aus der Vermeidung von Wiederholungen.
Die 171 ursprünglichen Versuche tragen alle `LOOP_INCOMPLETE`.

## Herkunft und Abgrenzung

[Master § 15](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
beschreibt die Voraussetzungen 0 bis 9, neun zulässige Tätigkeiten und die
Grenze zur Betriebsfreigabe. Der konkrete
[Vertrag SL10](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL10-CANONICAL_AUTOMATED_OFFLINE_RESEARCH_LOOP_V1.original.txt)
verwendet SL01 bis SL07. Regime und Portfolio bleiben getrennte Studien.
Der ursprüngliche Python-Text aus `7c36858bb6b9ed036bba901170d370b61a805110`
vom 18.08.2026, PR #5938, stimmt mit der
[historischen Prüfsumme](../evidence/architecture_reconstruction_alignment_v1_2026_11_04/historical_code/SL10.history.json.txt)
`3290171ea806a48ad68d90e600c04d013efca872c698fb849e6ea75d38b1d31f`
überein. Für die spätere Implementierung sind insbesondere der
eingefrorene Stand `9397d04a3`, die begrenzte Untersuchung aus
`65614b2fb` (PR #7276), die isolierte Wiederholung aus `6b042cfb0`
und die Rechteprüfung aus `6f6ff7bf6` relevant.

Der frühe Vertrag kannte nur erfolgreich oder fehlgeschlagen. Spätere
Versionen trennen fehlende Messungen und abgelehnte Versuche. Ein
vollständiger Datensatz kann eine unvollständige Untersuchung belegen.
Weder der Abschluss eines Versuchs noch die Empfehlung eines Challengers
erteilt Rechte für Promotion, Kapital, Risikoparameter, Konfiguration,
Orders oder einen Champion-Wechsel.

## Neun Schritte und ihre tatsächliche Wirkung

Der [Forschungsablauf](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
rekonstruiert aus den Einzelbelegen den vollständigen Bericht. Dabei
werden auch Reihenfolge, Kennungen, Details, Datentypen, Rechte und
Quittungen verglichen. Eine neue Prüfsumme allein genügt dafür nicht.

| Schritt | Eingang und Wirkung |
|---|---|
| 1 · Auswahl | Genau ein Treffer für die explizite Hypothesen-ID. Bei der [Übergabe aus der Suche](../../../src/experiments/canonical_search_candidate_research_execution_v1.py) muss der Kandidat tatsächlich vorgeschlagen sein. Dessen Parameterregion, Strategie, Regime und Referenz binden den Auftrag. |
| 2 · Vorbereitung | SL01 bindet Daten, Modellquellen, Parameter und Herkunft. SL02 leitet die Experiment-ID ab. Der Fingerabdruck für SL03 bindet zusätzlich Hypothese, Region, Regime, Robustheitsregel und Abstammung. Frühere passende Fehler werden mitgeführt und zum damaligen Kenntnisstand geprüft. Eine Wiederholung braucht eine explizite Begründung. |
| 3 · Experiment | SL10 verknüpft gelieferte Beobachtungen mit dem SL02-Speicher. Im nativen Pfad liefert der [Messbaustein](../../../src/experiments/canonical_native_research_measurements_v1.py) die Ergebnisse aus vier getrennt gestarteten Backtests. Die allgemeinen SL10-Aufrufer können auch Beobachtungen ohne Engine liefern. |
| 4 · Robustheit | [SL04](ROBUSTNESS_I20_V1.md) verbraucht die gesamte Renditereihe, Teilkennzahlen und bei neuen nativen Messungen zusätzlich die Renditen des separat gestarteten Abschlusstests. Offene Prüfungen bleiben offen. Gemessene Verstöße erreichen SL03. |
| 5 · Vergleichbarkeit | [SL05](COMPARISON_I21_V1.md) bindet beide Kandidaten, Marktuniversum, Horizont und Messdefinitionen. Ein Ende nach der Versuchszeit ist bei gespeicherten Vergleichseingaben unzulässig. Ablehnung verhindert Rangbildung. |
| 6 · Challenger | [SL06](CHAMPION_CHALLENGER_I22_V1.md) klassifiziert vergleichbare Versuche gegen die gebundene Referenz. Im nativen Pfad gilt der Mittelwert der Gesamtrenditen geteilt durch ihre Stichprobenstandardabweichung, ohne Annualisierung, vor Funding. Der OOS-Wert bleibt getrennt. |
| 7 · Fehlergedächtnis | Fehlgeschlagene Robustheitsprüfungen, abgelehnte Vergleiche und abgelehnte Abweichungen erzeugen jeweils die zugehörigen Fehler mit Experimentbezug. Fehlende Beobachtungen erzeugen keinen erfundenen Verlust. |
| 8 · Abweichung | [SL07](REALITY_GAP_I23_V1.md) bindet Dimension, Einheit, Schwelle und Quelle. Die spätere Spread-Beobachtung in Basispunkten gelangt separat zur nächsten Auswertung. Der ursprüngliche Messzeitpunkt bleibt unverändert. |
| 9 · Metadaten | Der Bericht fasst die neun Ergebnisse pro Versuch zusammen. Ein fehlgeschlagener Schritt hat Vorrang. Sonst führen fehlende Abweichungsmessung oder aktuell blockierte Robustheit zu `LOOP_INCOMPLETE`. Erst die anschließende Meta-Auswertung kann Vorschläge für eine weitere begrenzte Suche liefern. |

Die Reihenfolge im Bericht ist fachlich. Für Schritt 7 muss das Ergebnis
von Schritt 8 bereits vorliegen. Vor dem ersten Schreiben berechnet der
Ablauf daher zunächst alle Ergebnisse. Bei aktivierten Speichern werden
Experiment, Abweichung und Fehler in dieser Reihenfolge geschrieben und
jeweils über ihre ursprünglichen Kennungen wieder gelesen. Das sind
einzelne dauerhafte Schreibvorgänge. Eine gemeinsame Transaktion über
alle Speicher gibt es nicht.

## Zeit, Wiederanlauf und Sichtbarkeit

- Die [native Sitzung](../../../src/experiments/canonical_native_research_session_v1.py)
  prüft Hashes von Daten und Konfiguration, das Instrument, die vier
  Messreihen und ihre Zeitabdeckung. Der erste doppelte Zeitpunkt steht
  für Anfangskapital und erste Bewertung. Der gesamte Verlauf bleibt
  vom Training, der Validierung und dem Abschlusstest getrennt.
  Einheiten, Stichprobenumfänge und Sharpe-Werte werden aus den
  Equity-Reihen geprüft. Das Funding-Signal belegt keine Kontraktmenge.
- Die [Vorprüfung](../../../src/experiments/canonical_research_preflight_v1.py)
  und das [Versuchsjournal](../../../src/experiments/canonical_research_prepared_execution_v1.py)
  binden Start, vorbereiteten Auftrag, Archiv und Quittung. Ein Start ohne
  gesicherten Auftrag lässt die Messung ungewiss. Ein anderer Suchauftrag
  darf daraus keine Teilhistorie übernehmen. Ein vorbereiteter Versuch
  kann mit der ursprünglichen Zeit fortgesetzt werden. Auch nach Quittung
  werden Auftrag, Speicherorte, Champion, Abweichung, Suchergebnis und
  Messbeleg erneut abgeglichen. Der Abgleich benötigt keine neue Messung.
- Beim [isolierten Schritt 22](../../../src/experiments/double_play_offline_cycle_v1.py)
  werden alle fälligen Prognosen vor der Entwicklung bewertet. Fälligkeit
  und Zeitgrenzen gelten auf Nanosekunden genau. Ein Ergebnis wird erst
  bei einem strikt späteren Slotbeginn sichtbar. Ein fremder gültiger
  Bericht mit neu berechneter Quittung passt weiterhin nicht zum Auftrag.
  Die Prüfung des Journalformats ist auf diesen Leser begrenzt.
- Ein isolierter Bericht kann die vollständige externe Kandidatenmenge,
  die Echtheit des Datenlieferanten und die Existenz externer Dateien
  nicht selbst beweisen. Dafür werden Auftrag, native Originale und
  Speicher gemeinsam benötigt. Die Prozessabbrüche im Test belegen
  Wiederaufnahme nach Prozessende. Hostausfall und Stromverlust bleiben
  ungeprüft.

## Nachrechnung der Originale

Der [lesende Prüfer](../../../scripts/ops/verify_offline_research_loop_i26_v1.py)
wird im Checkout mit
`./scripts/pt -B -m scripts.ops.verify_offline_research_loop_i26_v1 "$ARCHIV"`
ausgeführt. `ARCHIV` bezeichnet das lokale PeakTrade-Prüfarchiv. Zusätzlich
werden die ursprünglichen Sitzungsordner unter dem lokalen PeakTrade-Zustand
und die Git-Objekte der drei damaligen Revisionen benötigt.

15 reguläre und 42 historisch wiedergewonnene Ketten ergeben 171
archivierte Versuche und 1 539 Einzelschritte. Die Herkunftsrevisionen
sind `4613879321274e225bcba18a06444edc737151d6`,
`6fe834f15da0463bb7d5fc876462f0a1ec0d6f57` und
`e34039a59dd103eebd94be3963ad400326d7dfef`. Die 57 Ketten sind
keine 57 unabhängigen Marktstichproben. [I25](PORTFOLIO_LEARNING_I25_V1.md)
weist nur drei verschiedene Renditereihen aus.

1. Der Prüfer verbindet die ursprüngliche Entscheidung über den
   Lernbeleg mit Anfrage, Ergebnis, Abschluss und Archiv. Er liest
   die drei Versuche je Kette samt Start, vorbereitetem Auftrag,
   Messquittung und Speicherbelegen. Ältere Journale werden dabei
   ausschließlich gelesen. Die später ergänzten separaten Bindungen
   für Champion und Abweichung werden ihnen nicht nachträglich zugeteilt.
2. Er rekonstruiert die Suche und den Vergleich zur gemessenen Referenz.
   Die ersten beiden Messungen sind im archivierten GVEF-Urteil
   gebunden. Die Mechanik trägt `PASS`, die wirtschaftliche Bewertung
   `BLOCKED`. Die einmalige Folgeentscheidung `SEARCH_ONCE` führt zur
   dritten Messung. Die heutige Auswertung meldet bei der historischen
   Quellversion `EVALUATION_SOURCE_GENERATION_MISMATCH`. Der Prüfer
   verwendet deshalb für den damaligen Befund den belegten historischen
   Quellbaum und die archivierten Quittungen. Eine heutige Freigabe
   folgt daraus nicht.
3. Beide Meta-Eingaben je Kette werden aus den früheren Ergebnissen
   nachgerechnet, für die dritte Suche einschließlich späterer
   Spread-Beobachtung und zugehöriger Fehler. Zeit, Suchraum, Budget,
   Seed und spätere Beobachtungen bleiben in der Gegenprobe konstant.
   Nur die belegte Abdeckung durch Messungen entfällt. Alle Originale
   verwenden die Fensterpaare 5/50, 20/50, 30/50 in dieser Reihenfolge.
4. Die gesonderte Vorprüfung für Schritt 22 bestätigt 57 Originale und
   null gestartete Aufträge. Sie ist kein zusätzlicher Messlauf.

### Vergleich der Robustheitsurteile

Für jeden der 171 Fälle wurde ausschließlich im Speicher die separate
Holdout-Rendite aus der vierten archivierten Equity-Reihe abgeleitet.
Die historischen Aufträge wurden unverändert aufbewahrt. Der Prüfer
vergleicht alle unveränderten Berichtsfelder, berechnet die heutigen
versionsabhängigen Identitäten und Belege neu und prüft das
Challenger-Urteil zusätzlich über die Referenzmessung.

| Prüfung in allen 171 Fällen | Historischer Beleg | Heutige Regeln mit ursprünglichen Eingaben | Zusätzlich separate Holdout-Reihe |
|---|---|---|---|
| Rollierender Test | PASS | BLOCKED | PASS |
| Training, Validierung und Holdout | PASS | BLOCKED | BLOCKED |
| Gesamtstatus des Versuchs | LOOP_INCOMPLETE | LOOP_INCOMPLETE | LOOP_INCOMPLETE |

Mit den ursprünglichen Eingaben fehlte der rollierenden Prüfung nach
[I20](ROBUSTNESS_I20_V1.md) die separat gestartete Testreihe. Deren
Ergänzung verändert ausschließlich dieses Einzelurteil. Für den
relativen Einbruch gegenüber dem Training fehlt bei allen 171 Versuchen
ein positiver Trainings-Sharpe. Zudem fehlte beim ursprünglichen
Versuch die vergleichbare Ausführungsbeobachtung. Historisch konnte
der Schritt zur Robustheit trotz `BLOCKED` den Bearbeitungsstatus
`COMPLETE` tragen. Heute lautet er bei diesen Daten `INCOMPLETE`.

| Prüfgegenstand | SHA-256 |
|---|---|
| Schritt 12 | `f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded` |
| Schritt 22 | `fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7` |
| 57 Ketten einschließlich Gegenproben | `76a1f8b48044cb1614dfe37e31ec6ac5ba953d1d855013b733b33318a54a249a` |
| I26 | `1d6d91333c8c6eafc889f94a9764b338b21ab01adf155be76d1520f7cbde004f` |

## Tests und Grenzen

Die [73 I26-Tests](../../../tests/experiments/test_offline_research_loop_i26_v1.py)
prüfen unter anderem alle neun Schritte nach erneuter Versiegelung,
abweichende Messreihen, fremde Aufträge, verspätete Daten, Wiederholung,
Speicherquittungen, Teilhistorien, Meta-Rückgaben und Rechte. Zusammen
mit den beiden Mess- und Ausführungssuiten und I23 bestehen 212 Tests.

Die bisher blockierten 28 Fälle lagen in den Tests für
[native Messungen](../../../tests/experiments/test_canonical_native_research_measurements_v1.py)
und [Kandidatenausführung](../../../tests/experiments/test_canonical_search_candidate_research_execution_v1.py).
Deren positive Testdaten verwenden jetzt die tatsächlich verwendete
Robustheitsregel. Für reine Offline-Beispiele ohne Beobachtung wird
keine simulierte Shadow-Abweichung mehr erzeugt. Eine Gegenprobe mit
der Shadow-Abweichung bestätigt den Ausschluss aus regulärem Lernen.
Die ursprüngliche Forderung nach einer auswertbaren rollierenden
Prüfung bleibt erhalten. Der native Lieferant stellt dafür nun die
fehlenden Renditen bereit.

Der Vergleich der [Master-V2-Quelle](../../../tests/ops/test_current_law_impact_map_v1.py)
bleibt offen. Gegenüber `b2b590de6` enthält `durable_state_v1.py` bereits
seit `a1c801252` eine Änderung. I26 berührt diese Datei nicht. Der
Schutzvergleich gegen I25 erfasst sieben Forschungsmodule und das
Lernmanifest. Es gibt keine Änderung der Betriebsrechte und keine
Installation. Der Test mit zwei aufeinanderfolgenden Lieferungen setzt
einen sauberen Commit voraus.

Der erste begrenzte Offline-Kreis ist damit vom Suchauftrag bis zur
nächsten Hypothese nachvollziehbar. Eine bessere wirtschaftliche
Leistung und ein kontinuierlicher autonomer Betrieb sind weiter offen.
[I27 und I28](CHAMPION_CHALLENGER_I22_V1.md) untersuchen optional den
eigenständigen Einfluss von Meta-Lernen und den Zusatznutzen erweiterter
Suche.
