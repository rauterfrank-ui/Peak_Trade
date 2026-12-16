---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_MEMORY_REPORT_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 12 · Versuche und Fehlschläge wiederfinden

**Umfang.** Der [Leser](../../../scripts/ops/prepare_double_play_memory_report_v1.py)
zeichnet nur die in Schritt 09 zugeordneten Paper-Episoden und die vier
Armkennungen des [Messplans](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) nach.
Er gibt einen eigenen Bericht aus. Die bestehenden Versuchsspeicher,
Fehlerspeicher, Buchungen und Regeln bleiben unverändert.

## Was als Versuch zählt

| Quelle | Prüfung und Bedeutung |
|---|---|
| 09 | Jede geschlossene Episode führt über die damalige Einstiegsentscheidung, die Schließentscheidung und die Aufnahme in Lernweg A zum Forschungsauftrag. Die damalige Einstiegsentscheidung ist nicht der Wechsel am Ende derselben Episode. |
| 57 Kernbelege | Die Aufnahme wird gegen die ursprüngliche Entscheidung, deren späteres Ergebnis und den Kernbeleg geprüft. 55 Fälle hatten keine eindeutig bestätigte Richtung, zwei benötigten ein unabhängiges Markfenster. Das damalige Urteil blieb offen. |
| 171 Messungen | Je Episode liegen drei archivierte Versuche zu gleitenden Durchschnitten vor. Fensterpaare 5/50, 20/50 und 30/50 in Beobachtungen. Die drei Messungen teilen sich dieselbe Episode. Ihre ursprüngliche Schleife war jeweils unvollständig. Eine spätere Spread-Messung ändert den früheren Beleg nicht. |
| 11 | Zwei Instrumente mit je Vergleich und Variante. Die vier Kennungen werden vor der Zuordnung aus den gebundenen Originaleingaben nachgerechnet. Sie erhalten im Bericht den Status `PLANNED_ONLY`. Sie zählen nicht zu den 228 historischen Einträgen. |

Die ursprünglichen Quellen der zehn UP-Fälle und fünf BTW-Fälle liegen im
regulären Archiv. Bei den fünf BTW-Fällen kam der Kernbeleg später aus dem
Nachholarchiv hinzu. Für die übrigen 42 BTW-Fälle liegen dort auch die
Forschungsmessungen. Die [SL02-Verträge](CANONICAL_EXPERIMENT_MEMORY_V1.md)
binden Parameter, Datensatz, Kosten, Risiko, Portfolio und Abstammung an
die vollständige Identität. Der Beleg verweist auf die tatsächlichen Bytes
des Messplans. Der Auftrag aus Schritt 10 ist ein Vorläufer der Identität.
Er hat keine eigene Versuchskennung, deshalb bleibt `parent_experiment`
leer. Vergleich und Variante sind Geschwister. Die Registrierungszeit ist die
Siegelzeit, weder Ausführungszeit noch eine neue wirtschaftliche Messung.
Ergebnisse bleiben leer, der Vergleich bleibt aufgeschoben.

## Wie sich die Entscheidung erklären lässt

1. Der archivierte GVEF-Beleg prüfte die Mechanik. Die wirtschaftliche
   Beurteilung war gesperrt. Der Bericht prüft die Inhaltsadressen von
   System und Domäne, das ursprüngliche Paar und die damaligen Python-Quellen
   aus Git (`6fe834f15`, `461387932`, `e34039a59`). Der aktuelle GVEF-Leser
   verlangt die heutige Quellgeneration. Eine historische Prüfung erneuert
   keine Freigabe.
2. Der zweite Versuch wurde mit der registrierten Quote verglichen.
   Der [Kostenvertrag](../../../config/research/github_scheduled_offline_research_v1.json)
   aus `62253c50e` liefert 5 Basispunkte Modellwert je Seite.
   Der [Beobachtungsvertrag](../../../src/experiments/scheduled_spread_gap_v1.py)
   aus `ab25a5a8b` verwendet gesondert 5 Basispunkte absolute Toleranz.
   Die [Quotenprüfung](../../../src/experiments/research_quote_evidence_v1.py)
   berechnet 10.000 × (Ask − Bid) / (Ask + Bid). Sie verlangt ein Ereignis
   nach Registrierung und den Empfang innerhalb der registrierten Minute.
   Der Wert ist ein halber Spread in Basispunkten, kein realisierter Gewinn.
   Eine empirische Kalibrierung der beiden Modellannahmen ist damit nicht belegt.
3. Neun Abweichungen überschritten die historische Toleranz. Die
   [Fehlerzuordnung](CANONICAL_FAILURE_MEMORY_V1.md) verlangt die konkrete
   SL02-Kennung und deren Inhaltsprüfsumme, identische Hypothese und Daten,
   Zeitpunkt, Klasse `REJECTED_REALITY_GAP` und Prüfung `REALITY_GAP_GATE`.
   Die übrigen 48 Beobachtungen lagen innerhalb der Toleranz. Die neun
   Fehlerbelege sind weder neun Handelsverluste noch neun weitere Kurse.
4. Die erste Rückmeldung an Meta enthält die Abweichung. Erst danach
   beurteilt [OPT](../../../src/experiments/canonical_advanced_search_v1.py)
   die erneute Anfrage. Das Fehlergedächtnis warnt und verlangt einen Grund.
   Neun unbegründete Wiederholungen von 20/50 wurden abgewiesen. 48 weitere
   Anfragen zu 20/50 und 57 zu 5/50 waren bereits gemessen. In allen 57
   Fällen folgte 30/50. Daraus folgt kein Beweis, dass die Warnung allein
   die Auswahl verändert oder verbessert hat.
5. Für 52 Fälle lässt sich die ursprüngliche Suche mit dem archivierten
   Rückweg erneut berechnen. Bei den fünf älteren BTW-Fällen fehlt dieser
   Rückweg. Der Bericht prüft dort den gespeicherten Suchbeleg, die
   Duplikatbewertung und den tatsächlich gemessenen Kandidaten. Er weist
   diese schwächere Beleglage als `ARCHIVED_WITHOUT_ROUTE` aus.

## Suche, Wiederholung und Übergabe

Der [Bericht](../../../src/experiments/double_play_memory_report_v1.py)
trennt die Frage vom engeren SL03-Fingerabdruck. Darin stecken zusätzlich
Identität, Parameterregion, Regime, Prüfregel und Vorgänger. Für den
Messplan ist die Prüfregel der gebundene Regelsatz aus 11. Die
Sitzungen wurden nicht nach Regime aufgeteilt. Die Zuordnung
`unstratified` enthält keine Marktprognose. Leere Angaben zur
Kostenempfindlichkeit und Instabilität sind unbekannt. Die native Abwertung
bei wiederholter Instabilität benötigt mindestens zwei passende, ausdrücklich
instabile Belege. Ein doppelt gelesener Eintrag zählt einmal.

Der Index ermöglicht die Suche nach Frage, Fingerabdruck, Suchraum,
Parameterregion, Fehlerklasse, Strategiefamilie und Prüfung sowie nach
Ereignis und Grund. Ein Treffer im gleichen Suchraum ist ein Hinweis.
Eine begründete Wiederholung erhält mit neuer Belegreferenz, Frage, Grund
und Budgetreferenz höchstens den Status zur Prüfung durch OPT. Gültigkeit
und Zulassung bleiben beim zuständigen Prüfer. Eine neue Zeit allein
rechtfertigt keine Wiederholung.

Das Ereignisregister trennt Ablehnungen, vertagte Bewertungen, unvollständige
Schleifen, Datenlücken und Ausschlüsse. Abbrüche, Widerlegungen und verworfene
Ideen haben eigene Ereignisarten. Solche Einträge dürfen nur mit konkretem
Quellbezug erscheinen. Keine erfundenen SL03-Klassen. Bei gleicher
Quelle, Prüfung und Elternkennung sperrt abweichender Inhalt die Aufnahme.

Von 171 historischen Zeitfenstern aus 09 (57 × 30, 60 und 180 Sekunden)
waren 38 verspätet und vier am Archivende offen. Diese Fenster sind eine
andere Menge als die 171 MA-Messungen. Das Register datiert die Übernahme
dieser Befunde und des Vetos mit der Planzeit und führt die damalige
Fillzeit separat. Für Schritt 13 bleiben 53 gemeinsame Ausstiege und die
vier begründeten Ausschlüsse aus 11 erhalten. Kein unabhängiger Test,
kein neuer Forschungsversuch, keine Änderung der Handelsentscheidung.

## Reproduktion

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_memory_report_v1 \
  "$PLAN11" "$ARCHIV09" --trusted-seal "$SIEGEL11"
```

Beide Eingaben liegen im selben Prüfarchiv. Das externe Siegel ist der
bei Ausgabe von 11 gesicherte Wert. JSON-Ausgabe einmalig aufbewahren.
Zum erneuten Abgleich den Aufruf um `--verify "$BERICHT12"` und
`--trusted-report "$PRUEFSUMME12"` ergänzen. Der erwartete Wert ist
`sha256` der ersten Ausgabe. Die [Gegenproben](../../../tests/ops/test_double_play_memory_report_v1.py)
prüfen auch Änderungen mit neu berechneten Prüfsummen. Die Tests verwenden
für Schreibversuche ausschließlich temporäre Speicher.
