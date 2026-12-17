---
docs_token: DOCS_TOKEN_EXPERIMENT_IDENTITY_I17_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I17 · Wann gehören zwei Befunde zum selben Versuch?

Nach dem [Inventar](LEARNING_INVENTORY_I16_V1.md) und den
[Schreibgrenzen](LEARNING_WRITERS_I16A_V1.md) folgt hier Phase 1 des
[Masters](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt).
I17 behandelt die offenen Zeilen 1766 bis 1768 aus [I15](DOUBLE_PLAY_ACCEPTANCE_I15_V1.md).
Der ältere DDO-Begleiter mit demselben Kürzel hat eine andere Aufgabe.

## Befund am Ausgangsstand 49705939b

Der [Erzeuger](../../../src/experiments/canonical_experiment_identity_v1.py)
forderte die Eingaben des [SL01-Vertrags](CANONICAL_EXPERIMENT_IDENTITY_V1.md).
Der Leser akzeptierte nach Neuberechnung beider äußeren Prüfsummen 16
verschiedene Auslassungen einzeln. Dies ließ sich bis zur Identitätsprüfung
im [Versuchsgedächtnis](../../../src/experiments/canonical_experiment_memory_v1.py)
reproduzieren. Weitere Prüfungen eines vollständigen Speichereintrags,
etwa seiner Datenreferenz, können solche Fehler später noch erkennen.
Ein betroffener Originalversuch wurde dadurch nicht nachgewiesen.

| Auslassung | Zahl | Wirkung der Korrektur beim Lesen |
|---|---:|---|
| Strategie, Strategieprüfsumme, Parameterprüfsumme | 3 | Name und abgeleitete Prüfsumme müssen zusammenpassen. Die Parameter selbst liegen im Antrag. |
| Daten, Merkmale, Risiko, Portfolio, Aufteilung | 5 | Je eine vollständige SHA-256-Angabe erforderlich. Originale werden beim erneuten Aufbau verglichen. |
| Gebühr, Slippage, Funding, Kostenverbund | 4 | Der Leser berechnet den Verbund aus genau diesen drei Kostenbestandteilen erneut. |
| Python-Umgebung und ihre Prüfsumme | 2 | Implementierung, Version und Vertragsversion müssen vorliegen und zur Prüfsumme passen. |
| Hashverfahren und Recht zur Erforschung von Kernänderungen | 2 | SHA-256 und das festgelegte Forschungsrecht sind verbindlich. Automatischer Ersatz bleibt gesperrt. |

Der Leser verlangt genau die 38 Felder der Version 1 und prüft auch
Elternverweis, Startwert, Git-Revision, die sieben Kernbindungen, Rechte
und beide äußeren Prüfsummen. Eine neu berechnete Prüfsumme bestätigt allein
die Konsistenz der vorgelegten Daten. Sie beweist weder einen sauberen
Checkout noch die Herkunft einer isoliert angelieferten Datenprüfsumme.

Die [Gegenproben](../../../tests/experiments/test_experiment_identity_i17_v1.py)
entfernen jedes Feld einzeln, prüfen neu versiegelte Widersprüche und
öffnen einen temporären [Speicher](../../../src/experiments/canonical_experiment_memory_store_v1.py)
erneut. Die vier alten Kennungen bleiben erhalten. Die historische
Package-N-Projektion erhält keine neue Bedeutung.

## Herkunft und Verwendung der 65 Dateien

Die [Quellliste von Plan 11](../../../scripts/ops/prepare_double_play_measurement_plan_v1.py)
und die [Ergänzungen für I07](../../../scripts/ops/prepare_double_play_preregistration_v1.py)
liefern 69 Zuordnungen. Vier Dateien zählen jeweils zweimal. Der
L10-Wechsel gehört zu Richtung und Zustandswechsel, der Paper-Markt zu
Kontext und Gebühren, die Fortsetzung zu Double Play und Risiko und die
Umkehr zu Ausführung und Gebühren. Die Voranmeldung prüft vor und nach
der Aufnahme die Revision. Für jede Quelle vergleicht sie die gelesenen
Bytes mit dem regulären Git-Objekt dieser Revision. Daraus bildet sie
die fachliche SHA-256-Prüfsumme. Ein fehlender oder umgeleiteter Pfad sperrt.

| Komponente | Dateien | Bedeutung in der [Voranmeldung](../../../src/experiments/double_play_preregistration_v1.py) |
|---|---:|---|
| market_context_contract | 2 | Instrument, Spezifikation, Währung, Profil, Auswahl und Rotation ordnen das Signal ein. |
| bull_bear_logic | 2 | Regime und Richtungswechsel bestimmen die Richtungsbindung. |
| state_switch_logic | 9 | Zustandsfortsetzung, Referenz, Gegenbewegung und Umschaltregel binden den Übergang. |
| survival_logic | 3 | Überlebensprüfung und numerische Zulassung bleiben nachvollziehbar. |
| suitability_logic | 3 | Eignung und Zusammenführung nach der Bestätigung sind gesondert gebunden. |
| double_play_logic | 14 | Fortsetzung, Wiedereröffnung, Vergleich und Schutz bleiben der untersuchten Methode zugeordnet. |
| entry_position_exit_logic | 7 | Einstieg, Halten, Ausstieg und Übergabe an die Simulation bestimmen den untersuchten Entscheidungspfad. |
| feature_pipeline | 14 | Messung und Aufbereitung einschließlich Identitätscode, Projektdefinition und Abhängigkeitsdatei. |
| fee_model | 2 | Taker-Satz als Anteil des Nominals und Vertragsverweis gehen gemeinsam ein. |
| slippage_model | 3 | Liquiditätslogik, Konfigurationen und der angemeldete Slippage-Bezug gehen ein. |
| funding_model | 3 | Quelle und Abrechnung der beiden Paper-Slots sind an das Funding-Modell gebunden. |
| risk_policy | 3 | Risiko und Budget bleiben innerhalb eines Paars gemeinsam festgelegt. |
| portfolio | 4 | Kapital-, Buchungs- und Portfoliologik bleiben an den Portfolioverweis gebunden. |

Die ersten sieben Komponenten bilden den Kern. Datenfenster und Aufteilung
sind eigene Eingaben. Die Aufteilung bindet zusätzlich Sperrabstand in
Nanosekunden und Begründung. Der Startwert 0 stammt aus Plan 11 ohne
Zufallsziehung. Der Elternbezug ist der Vorgänger oder beim ersten Versuch
der Vergleich 24. Die vollständige Registrierung bindet die Vertragswerte
auch in den Parametern. Die Fenster der Voranmeldung beschreiben den
geplanten Erhebungsumfang. Sie enthalten keine zukünftigen Ergebnisse.

Die [130 Gegenproben](../../../tests/ops/test_double_play_identity_i17_v1.py)
verändern für beide Fragen jeweils eine der 65 Quellen in einem synthetischen
Antrag. Nur die betroffenen Komponentengruppen dürfen abweichen. Die
Versuchskennungen beider Varianten müssen wechseln. OPT und GVEF verwerfen
die alte Registrierung und lesen die neu aufgebaute. Das prüft die Bindung
der Quelle. Ob die betreffende Funktion im konkreten Marktfall ausgeführt
wurde, braucht einen eigenen Laufzeitbeleg.

## Originale und Wiederholung

Der [Prüfer](../../../scripts/ops/verify_double_play_identity_i17_v1.py)
liest ausschließlich ein vorhandenes Archiv. Er prüft die I07-Originalbytes,
beide Entwürfe auf b790f1a9d, deren 65 Quellen und die damaligen Git-Objekte.
Der I07-Leser baut Plan 11 aus den Originalbelegen und den 46 damaligen
Dateien auf 2efeab0af erneut auf. OPT und GVEF müssen dieselben Eingabesichten
liefern. Der [SL02-Leser](../../../src/experiments/double_play_memory_report_v1.py)
rekonstruiert aus den geprüften Eingaben beide Varianten je Sitzung.

| Paper-Sitzung | Basis | Kandidat | Status |
|---|---|---|---|
| 8372691855028772, Slot 2 | d97a9165 | 2bae7785 | PLANNED_ONLY |
| 49590594194, Slot 5 | 1f1f265d | 98d3ccbf | PLANNED_ONLY |

Die Kennungen sind hier gekürzt. In der JSON-Ausgabe stehen die vollständigen
Kennungen unter identities und die einzelnen Zuordnungen mit altem und
aktuellem Hash unter preregistration.files. Die Abweichung von Plan 11
bei zkp_paper_entry_v1.py stammt aus bbdb698d2. Seit I07 trennt
3ff327ffd in double_play_paper_pair_v1.py die Entwicklungsverbindung
Shadow 1 zu Paper 2 von der unabhängigen Prüfung. I17 ändert zusätzlich
die Identitätsprüfung und die Quellaufnahme. Aktuelle Änderungen werden
gesondert ausgewiesen und gehen nie rückwirkend in den alten Versuch ein.

Im sauberen Entwicklungscheckout mit den ursprünglichen lokalen
Sitzungsbelegen lässt sich die Prüfung wiederholen.

```sh
./scripts/pt -B -m scripts.ops.verify_double_play_identity_i17_v1 "$ARCHIV"
```

Die lokale Reproduktion betrifft Versuchseingaben und Kennungen.
Ein zweiter unabhängiger Host, die vollständige damalige Umgebung und eine
systemweite Prüfung aller impliziten Eingaben fehlen. Auch die ausschließliche
Verwendung des kanonischen Entscheidungspfads in allen Lernern bleibt offen.
Es entsteht keine neue Registrierung, Messung, Lernfreigabe oder Aktivierung.
