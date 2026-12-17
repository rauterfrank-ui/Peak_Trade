---
docs_token: DOCS_TOKEN_EXPERIMENT_LINEAGE_I18_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I18 · Vom Paper-Einstieg bis zur tatsächlich gewählten Untersuchung

[I15](DOUBLE_PLAY_ACCEPTANCE_I15_V1.md) ließ unter anderem Punkt 1821
`EXPERIMENT_LINEAGE_COMPLETE` offen. Nach [I17](EXPERIMENT_IDENTITY_I17_V1.md)
auf d45dcb165 folgt hier Phase 2 des
[ursprünglichen Masterplans](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
(Zeilen 493–540). I18 untersucht den dauerhaft gespeicherten Versuch und
seine Verwendung in den beiden belegten Paper-Sitzungen. Der Befund gilt
für diesen Bestand und die unten genannten Schnittstellen.

## Was bindet die Herkunft eines Versuchs?

Der [SL02-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL02-CANONICAL_EXPERIMENT_MEMORY_V1.original.txt)
und die Implementierung im Ausgangsstand 9397d04a3 unterscheiden eine
eigenständige Untersuchung von einem abgeleiteten Versuch. Vor I18
akzeptierte der Speicher einen fehlenden Vorgänger, erfundene weitere
Vorfahren und den 31. Februar. Selbst eine korrekte Prüfsumme über diese
Angaben ließ die Lücke bestehen.

| Baustein | Herkunft und tatsächliche Prüfung |
|---|---|
| Kennung und Identität | Die Versuchskennung folgt deterministisch aus der vollständigen SL01-Identität. Die Inhaltsprüfsumme umfasst den gespeicherten Datensatz. Beide Prüfungen bleiben getrennt. |
| Hypothese und Rolle | Hypothesenkennung, Fingerabdruck, Strategiefamilie und Kandidatenrolle beschreiben die Frage. Der Leser vergleicht den Suchindex mit dem Original. |
| Daten und Modellannahmen | Datensatz, Kostenmodell, Risikoregel und Portfolio müssen auf die jeweiligen Prüfsummen der Identität verweisen. Die Herkunftsprüfung kalibriert diese Modelle nicht. |
| Messung und Bewertung | Metriken, Robustheit und Regime bleiben getrennte Zahlenstrukturen. Vergleichsstatus, Disposition und gegebenenfalls Ablehnungsgrund erhalten den damaligen Stand. Leere Befunde geben keinen numerischen Vorteil an. |
| Zeit und Nachweise | Ein gültiges UTC-Kalenderdatum ist erforderlich. Der Zeitvergleich erhält bis zu neun Nachkommastellen. Artefaktverweise müssen kanonisch und relativ sein. Die fachliche Prüfung der referenzierten Inhalte erfolgt jeweils beim Leser der Originalquelle. |
| Vorgänger | Nur ein ausdrückliches `parent_experiment` verlangt ein gespeichertes Elternexperiment. Dann muss SL01 dieselbe Kennung binden. Die Vorfahrenliste ergibt sich aus dem Elternteil und dessen vollständiger Liste. Kein Elternteil darf später erzeugt sein. |
| Korrekturen | `supersedes_experiment_id` bleibt ein gesonderter typisierter Verweis. Eine Korrektur überschreibt keinen älteren Datensatz. Die drei optional belegbaren Referenz- und Begründungsfelder müssen auch bei leerem Inhalt ausdrücklich vorhanden sein. |

Der [Datensatzprüfer](../../../src/experiments/canonical_experiment_memory_v1.py)
prüft die innere Konsistenz. Der [Speicher](../../../src/experiments/canonical_experiment_memory_store_v1.py)
liest jeden ausdrücklich beanspruchten Vorgänger bis zur Wurzel vor der
Neuanlage sowie bei erneutem Lesen, Existenzprüfung und Auflistung.
Umgeleitete Datensatzordner, symbolische Links und mehrfach verlinkte
Datensatzdateien scheiden aus. Identische Wiederholung bleibt idempotent.
Abweichender Inhalt bei gleicher Kennung bleibt ein Konflikt.
Alte unvollständige Ketten werden abgewiesen. Es gibt keine Rückschreibung.
Die [Speichertests](../../../tests/experiments/test_experiment_lineage_i18_v1.py)
entfernen unter anderem nach dem Speichern die Wurzel einer dreistufigen Kette.

## Was geschah in den 57 Fällen?

1. **Einstieg und Kenntniszeit.** Paper 2 lieferte zehn Fälle für
   `UP-USDT-SWAP` in USDT, Paper 5 lieferte 47 für
   `BTW-USD_UM_XPERP-311024` in USD. 15 Fälle stammen aus dem regulären
   Verlauf, 42 aus historischer Rekonstruktion. Die 16 Slotdiagnosen
   bleiben eigene Lieferbelege. Der Einstieg benennt die bewertete
   Entscheidung. Die spätere Schließentscheidung verbindet die Episode
   mit der Rückfrage. Erfassungszeit, Kenntniszeit und Abschluss bleiben
   getrennt. Spätere Messungen stehen dem früheren Einstieg nicht zur Verfügung.
2. **Lernweg A.** Der [Originalabgleich](../../../scripts/ops/prepare_double_play_learning_intake_v1.py)
   aus [I08](DOUBLE_PLAY_LEARNING_INTAKE_I08_V1.md), 473717211, rekonstruiert
   je fünf Ledger-Einträge aus Entscheidung, Ergebnis, Attribution,
   Gegenprobe und Lernzustand. Die 285 Kennungen sind eindeutig. Beim
   erneuten [Einlesen](../../../src/experiments/double_play_learning_intake_v1.py)
   werden die drei mittleren Inhaltsprüfsummen zum Fingerabdruck verbunden.
   Dieser ergibt zusammen mit dem Geltungsbereich die erwartete Zustandskennung.
   Alle 57 Paare aus Entscheidungs- und Wirtschaftlichkeitsurteil blieben
   `UNKNOWN`. Die Zulassung gilt nur für die Offline-Forschung.
3. **Lernweg B.** 57 eigene Kostenbelege binden Quelle, Episode,
   Kurswährung und simulierten Nettobetrag zurück an A. Der Betrag enthält
   realisiertes Ergebnis plus vorzeichenbehaftetes Funding abzüglich
   Gebühren. In den Ausführungspreisen enthaltene Slippage wird kein
   zweites Mal abgezogen. USD und USDT bleiben getrennt. Eine direkte
   reguläre Aufnahme in A bleibt ohne B möglich.
4. **Versuche.** Alle 228 gemessenen SL02-Einträge sind eigenständige
   Wurzeln mit `RESEARCH_ONLY`. 57 Kernbeobachtungen binden
   `observation.json`. 171 MA-Versuche verweisen direkt auf den
   Lernexport. Ihre SL02-Artefaktlisten sind leer. Deshalb prüft der
   Archivlauf die externen Messbelege über den ursprünglichen
   [Versuchsbericht](DOUBLE_PLAY_MEMORY_REPORT_V1.md) und die Suchhistorie.
   Die drei Stufen verwenden frühere Ergebnisse, ohne dadurch zu
   SL02-Kindern zu werden. Vier weitere Einträge für Basis und Kandidat
   verweisen auf die Planung und bleiben `PLANNED_ONLY`.
5. **Auswahl durch OPT.** Die [Kontrolle](../../../src/experiments/double_play_meta_loops_v1.py)
   aus [I11](DOUBLE_PLAY_META_LOOPS_I11_V1.md), c19010f10, bindet Lernexport,
   Zulassungsprüfsumme, Datensatz, Anfrage und Ergebnis. Pro Fall müssen
   Erstwahl und beide Folgestufen zum jeweils vorher verfügbaren Archiv,
   den Parametern, der Messung und der gewählten Kennung passen.
   Die historischen Fenster 5/50, 20/50 und 30/50 stammen aus der Suche.
   57 Erstwahlen haben keine frühere Meta-Kontrolle. Zu 52 Fällen liegen
   je zwei Kontrollen vor. Für fünf weitere wurden zehn aus den damaligen
   Eingaben nachgerechnet. Diese Herkunft ist unabhängig von der Einteilung
   der Fälle in regulär und rekonstruiert.
6. **Ablehnung und Rückweg.** Von 57 [Abweichungsprüfungen](DOUBLE_PLAY_REALITY_GAP_V1.md)
   überschritten neun die damalige Toleranz beim halben Spread.
   `REALITY_GAP_GATE` lieferte den Ablehnungsgrund. SL03 speicherte
   ihn zum konkreten 20/50-Versuch. OPT wies dessen erneute Anfrage
   ohne neuen Grund ab. In 48 Fällen blieb die archivierte Messung erhalten.
   30/50 ist in allen Fällen eine eigene Folgemessung. Weder der Meta-Vergleich
   noch der Hinweis belegte eine geänderte Auswahl. Der Zusatznutzen
   bleibt unbekannt. Die neun Ablehnungen liefern Prozesswissen, keine
   weiteren Kurse, Trainingsbeispiele oder automatischen Prognoseänderungen.

Schleife B bezeichnet hier die Untersuchung der Suchentscheidung.
Sie ist vom wirtschaftlichen Lernweg B zu unterscheiden.

Die 388 Prozessereignisse umfassen 171 unvollständige Schleifen, 105 schon
archivierte Anfragen, 57 Vertagungen, neun Duplikate, 42 Datenlücken,
drei Abhängigkeiten und ein Ausstiegsveto. Die Zuordnung führt entweder
zum Versuch oder über die ursprüngliche Prüfung zur Abschlussepisode.
Von 8.821 Empfangsbelegen betreffen 277 die Fälle direkt und 8.544
den Risiko- und Portfoliokontext. Jeder Empfang bindet Quelle, Zweck,
Empfänger und Inhalt. Die Zahlen beschreiben den Bestand und legen
keine neuen Handelsgrenzen fest.

## Nachprüfung

Der [Archivprüfer](../../../scripts/ops/verify_double_play_lineage_i18_v1.py)
erwartet das vorhandene Prüfarchiv, die zugehörigen lokalen Originale
und die Git-Historie. Er prüft die festgehaltenen Stände 12, 21, 22,
23, I08 und I11, rekonstruiert I08 sowie die Auswahlen aus I11 und
gibt ausschließlich JSON auf der Standardausgabe zurück.

```sh
./scripts/pt -B -m scripts.ops.verify_double_play_lineage_i18_v1 "$ARCHIV"
```

Der lokale Bericht hat die Inhaltsprüfsumme
`d92a61be4dc084f6ae1fa33c7571ea9a9da11a5a977ac900b7f887aa6dfe3b5a`.
Unter `body.cases` dient der Lernexport als Schlüssel. Die 408 separaten
Gegenproben im Arbeitsspeicher vertauschten 171 Suchschritte, 171
Lernexporte, 57 Kostenverweise und neun Fehlerzuordnungen. Alle vier
Gruppen wurden am jeweils betroffenen Übergang abgewiesen. Weitere
9.380 Einzelprüfungen ersetzten jeweils eine der 171 mittleren
Ledger-Prüfsummen, die Quelle eines der 388 Prozessereignisse oder
den Elternverweis eines der 8.821 Empfangsbelege. Der Leser wies
jede veränderte Kopie ab. Die Originaldaten blieben erhalten. Die
[isolierten Tests](../../../tests/ops/test_double_play_lineage_i18_v1.py)
verwenden künstliche Eingaben und benötigen kein privates Archiv.

Die lokale Wiederholung benötigt keinen zweiten Rechner. Die Übertragbarkeit
auf andere Hosts, unabhängige Prognoseverbesserung und lückenlose Herkunft
außerhalb dieses Bestands bleiben offen. Der Lauf startet keine neue
Messung, ändert keine Modellparameter und erteilt keine Betriebsfreigabe.
