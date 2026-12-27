# Lernpfad A · Fragen, Messungen und Rückwege

[Arbeitsweise](README.md) · [157 Einträge](Katalog.md) · [Originalfragen](Originalfragen.md) · [Nachweise und Abnahme](Pruefung.md)

**Probe** Direkte Offline-Probe für einen benannten Teilschritt. Reichweite siehe Prüfbelege. · **Pfad** Regel oder Verbindung im Quellstand. Auslösung im Betrieb offen. · **Grenze** Teilweise abgedeckt, gesperrt, zurückgestellt oder nur unter zusätzlichen Bedingungen. · **Ziel** Historischer Auftrag oder fachliche Abnahmefrage. Vollzug offen. · **Lücke** Konkrete fehlende Unterscheidung oder fehlender Wirkungsbeleg.

Jede Kennung steht für eine Frage oder Teilprüfung. Ihre verlinkten Kürzel führen zum geprüften Quellstand oder zu einer beschriebenen Gegenprobe. Die fachliche Zuordnung von Ziel und Lücke benennt die noch zu prüfende Wirkung.

[E · Auftrag, Herkunft und Lernzulassung](#gruppe-e) · [V · Slot 3 vor der ersten Aufnahme in A](#gruppe-v) · [K · Originalentscheidung, Regime und Lernzustand](#gruppe-k) · [S · Shadow, Marktprognose und Schutzreaktion](#gruppe-s) · [D · Paper, Positionswechsel und wirtschaftlicher Nutzen](#gruppe-d) · [T · Technische Rückfragen aus Lernpfad C](#gruppe-t) · [P · Eigene Double-Play-Versuche](#gruppe-p) · [G · Abweichung zwischen Erwartung und Beobachtung](#gruppe-g) · [X · Weitere Messgrößen mit eigener Bedeutung](#gruppe-x) · [I · Zusätzlicher Informationswert](#gruppe-i) · [F · Gedächtnis vor dem nächsten Versuch](#gruppe-f) · [R · Von der neuen Hypothese bis zur nächsten Runde](#gruppe-r) · [W · Robustheitskatalog SL04](#gruppe-w) · [H · Die zehn ursprünglichen Meta-Fragen](#gruppe-h) · [Z · Rückgabe, unabhängige Prüfung und Grenze der Übernahme](#gruppe-z)

<a id="gruppe-e"></a>

## E · Auftrag, Herkunft und Lernzulassung

Abnahmeplan § 2 und 4, SL01 und SL02. Gemeinsame Voraussetzung für alle Zweige. Eine Freigabe zur Messung ist keine Handelsfreigabe.

<a id="e01"></a>

### E01 · Ist der Fall für A bestimmt?

**Pfad** · [AP:30](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L30) · [AB:18](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L18)

- **Daten und Bedeutung** — Run, Quellrevision, Sitzung, Slot, Betriebsart, Auftrag und Empfängerjournal
- **Zeit und Auslöser** — Vor jeder Aufnahme und beim Neustart
- **Empfänger und Rückwirkung** — A prüft Identität und Zulassung. Ein isolierter Fehler stoppt den Fall, eine gebrochene Laufidentität die Serie.
- **Gegenprobe oder Grenze** — Fremde Sitzung oder kopierter Export darf nicht genügen.

<a id="e02"></a>

### E02 · Ist es dasselbe Instrument wie bei der Entscheidung?

**Pfad** · [AP:21](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L21) · [PL:87](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L87)

- **Daten und Bedeutung** — N5-Universum, Rang, Generation, Übergang, kanonische und native Kennung
- **Zeit und Auslöser** — Beim Plan, nach Rotation und vor jedem Vergleich
- **Empfänger und Rückwirkung** — Auswahl und Leser binden den Fall an die damalige Wahl. Neue Wahl beginnt eigenen Bezug.
- **Gegenprobe oder Grenze** — Gleicher Basiswert oder Demo-Ersatz reicht nicht. Slot 1 darf dieselbe Wahl erneuern.

<a id="e03"></a>

### E03 · Was war zum Entscheidungszeitpunkt bekannt?

**Pfad** · [AP:24](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L24) · [PL:309](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L309)

- **Daten und Bedeutung** — Mark, Index, Buch, Beobachtungs-, Empfangs- und Kenntniszeit, UTC und jeweilige Einheit
- **Zeit und Auslöser** — Vor Merkmalsbildung und bei jeder Folgemessung
- **Empfänger und Rückwirkung** — Quellenprüfung trennt damalige Eingaben vom späteren Ziel. Zu späte Information bleibt außen vor.
- **Gegenprobe oder Grenze** — Gleicher Kurs bei anderer Uhr kann unzulässig sein. Nachtrag darf frühere Entscheidung nicht ändern.

<a id="e04"></a>

### E04 · Welche Entscheidung ist die ursprüngliche?

**Pfad** · [CO:44](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L44) · [CO:132](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L132) · [AB:28](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L28)

- **Daten und Bedeutung** — DDO-Paket, Strategie, Konfiguration, Richtsinn, Policy, Risiko, Zeit und Positionszustand
- **Zeit und Auslöser** — Erster passender Shadow-Aufruf oder Eintritt der Paper-Episode
- **Empfänger und Rückwirkung** — Core legt die beobachtbaren Stufen ab. Der spätere Ausgang bleibt separat.
- **Gegenprobe oder Grenze** — Bestand nach Buchung belegt nicht den vollständigen Zustand davor.

<a id="e05"></a>

### E05 · Was lernen wir aus HOLD, FLAT oder fehlendem Fill?

**Grenze** · [AP:21](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L21) · [AP:22](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L22) · [RE:57](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_rejection_feedback_v1.py#L57) · [Plan:282](Pruefung.md#plan)

- **Daten und Bedeutung** — Ursprüngliche Absicht, Blockgrund und unabhängiges Marktziel, ggf. abgelehnte Order
- **Zeit und Auslöser** — Wenn keine Ausführung vorliegt
- **Empfänger und Rückwirkung** — Unabhängige Shadow-Messung oder gesonderte Gegenrechnung prüfen. Ein fehlender Paper-Abschluss erzeugt keinen Nettofall.
- **Gegenprobe oder Grenze** — Nichtausführung, Ablehnung, unbekannter Ausgang und Gewinn null getrennt halten.

<a id="e06"></a>

### E06 · Ist das Messfenster reif?

**Pfad** · [AP:26](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L26) · [AB:19](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L19)

- **Daten und Bedeutung** — Event und Horizont, finale Kerzen oder bestätigter Abschluss, Zeitpunkt erster Kenntnis
- **Zeit und Auslöser** — Nach Fälligkeit, vor Aufnahme
- **Empfänger und Rückwirkung** — A bindet nur passende spätere Messung. Unreife Fälle warten oder bleiben offen.
- **Gegenprobe oder Grenze** — Vorläufige Kerze und rückwirkend gewählter Zeitpunkt verwerfen.

<a id="e07"></a>

### E07 · Ist der Lernbeleg einmalig und wiederlesbar?

**Pfad** · [AP:30](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L30) · [AP:32](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L32)

- **Daten und Bedeutung** — Messschlüssel, Originalhash, Ledger, Attribution, Gegenprüfung, LearningState
- **Zeit und Auslöser** — Beim Schreiben und nach Wiederholung
- **Empfänger und Rückwirkung** — DDO liest gespeicherte Stufen zurück und stellt den klassengebundenen Export bereit.
- **Gegenprobe oder Grenze** — Gleiche Daten erneut lesen, widersprechende Werte abweisen. Ein geänderter Zustand beweist keine Nutzung.

<a id="e08"></a>

### E08 · Darf die Forschung den Export nutzen?

**Pfad** · [AP:31](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L31) · [AB:20](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L20) · [RS:260](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/scheduled_learning_research_v1.py#L260)

- **Daten und Bedeutung** — Exportklasse, Herkunft, Code, Konfiguration, Experimentidentität, OPT-Zulassung
- **Zeit und Auslöser** — Vor dem Forschungsauftrag erneut prüfen
- **Empfänger und Rückwirkung** — Forschungsprozess erhält einen gebundenen Fall. Der historische Suchtag folgt eigener Zielfunktion.
- **Gegenprobe oder Grenze** — Ein exportierter Digest allein ersetzt keinen Originalnachweis. Ein Slotgewinn ist kein Suchziel.

<a id="e09"></a>

### E09 · Sind frühere Beobachtungen vergleichbar?

**Pfad** · [AB:41](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L41) · [AB:102](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L102) · [LC:170](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_continuation_v1.py#L170)

- **Daten und Bedeutung** — Slot, Modus, beide Instrumentkennungen, Revision, Produzent, Konfiguration, Ziel, Horizont und ggf. Währung
- **Zeit und Auslöser** — Vor Schätzung und Wiederverwendung
- **Empfänger und Rückwirkung** — Nur abgeschlossene, rechtzeitig bekannte Fälle derselben Gruppe in die Quote aufnehmen.
- **Gegenprobe oder Grenze** — Kaltstart ohne Vorgänger ergibt keine Erfolgsquote. Gleichzeitige Episoden nicht gegeneinander trainieren.

<a id="gruppe-v"></a>

## V · Slot 3 vor der ersten Aufnahme in A

August-Auftrag H und O für den Zweck, konkrete Zweiteilung erst in S4 und #7844. Testbetrieb → Testnet-Auftrag → öffentlicher Marktbefund. Genau V04 und V05 sind die beiden aktuellen Fragewerte.

<a id="v01"></a>

### V01 · Hat Slot 3 einen eindeutigen Messauftrag?

**Pfad** · [AD:669](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/admit_scheduled_learning_v1.py#L669) · [AD:696](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/admit_scheduled_learning_v1.py#L696)

- **Daten und Bedeutung** — Aktiver TESTNET-Eintrag, LANE_3, Lauf, Sitzung und Revision
- **Zeit und Auslöser** — Vor der Schleife 1, 4, 2, 5
- **Empfänger und Rückwirkung** — A öffnet den öffentlichen Zweig. Ohne Auftrag keine Frage. Widerspruch ergibt UNAVAILABLE.
- **Gegenprobe oder Grenze** — Technischer Status allein reicht nicht. Andere Slots behalten ihre Zulassung.

<a id="v02"></a>

### V02 · Ist die Beobachtung zeitgerecht und unverändert?

**Probe** · [PL:157](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L157) · [MK:181](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/slot3_public_mark_v1.py#L181) · [MK:283](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/slot3_public_mark_v1.py#L283) · [Vor](Pruefung.md#vor)

- **Daten und Bedeutung** — Persistierter Plan, N5-Auswahl, Buch, Tickdaten, WebSocket-Original, separater Index, Funding und weitere Originale
- **Zeit und Auslöser** — Plan vor Buch und Bestätigung, Kenntnis strikt vor Stichtag
- **Empfänger und Rückwirkung** — Der Leser prüft Instrument, Uhr und Verbindung. Shadow und Paper müssen denselben Mark und dieselbe Ereigniszeit lesen.
- **Gegenprobe oder Grenze** — Fremder Slot, Wiederholung, veralteter Index oder geänderte Quelle sperren die Beobachtung.

<a id="v03"></a>

### V03 · Warum liegt noch keine Frage vor?

**Pfad** · [PL:281](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L281) · [AD:610](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/admit_scheduled_learning_v1.py#L610)

- **Daten und Bedeutung** — Generation, Plan, Beobachtungsdatei, Frist, unveränderlicher Eingangsbeleg
- **Zeit und Auslöser** — Vor Kenntnis, nach Frist oder bei Lesefehler
- **Empfänger und Rückwirkung** — WAITING_FOR_ASSIGNMENT, WAITING_FOR_OBSERVATION, WAITING_FOR_KNOWLEDGE, NO_OBSERVATION oder UNAVAILABLE auseinanderhalten. Die ersten drei und Fehler verhindern Abschluss von Slot 3.
- **Gegenprobe oder Grenze** — Eine fehlende Beobachtung enthält kein Urteil über den Markt.

<a id="v04"></a>

### V04 · Überschreitet der volle Spread die Paper-Grenze?

**Probe** · [PL:249](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L249) · [LI:203](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L203) · [Faelle](Pruefung.md#vor) · [PL:277](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L277)

- **Daten und Bedeutung** — Bestes Geld und Brief. Differenz geteilt durch Mitte mal 10.000 in Basispunkten, geplante Grenze 25 bp
- **Zeit und Auslöser** — Erstes zulässiges Buch, strikt über 25 bp
- **Empfänger und Rückwirkung** — A speichert CHECK_SPREAD_LIMIT. Der Spread hat Vorrang auch bei fehlender Tiefe.
- **Gegenprobe oder Grenze** — Genau 25 bp führt zu V05. Kein Beweis ausgeführter Kosten.

<a id="v05"></a>

### V05 · Welche Menge wäre im Buch ausführbar?

**Probe** · [PL:249](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L249) · [LI:189](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L189) · [Faelle](Pruefung.md#vor)

- **Daten und Bedeutung** — Mindestmenge und Geld-/Briefmengen in Kontrakten, Buchhash, Mark und Index
- **Zeit und Auslöser** — Jedes gültige Buch mit höchstens 25 bp
- **Empfänger und Rückwirkung** — A speichert CHECK_QUANTITY_DEPTH. Das ist eine Prüfpriorität, kein gemessener Mangel.
- **Gegenprobe oder Grenze** — Unauffälliges Buch und zu geringe Tiefe liefern dieselbe Frage.

<a id="v06"></a>

### V06 · Wird die Wahl unverändert wiederverwendet?

**Probe** · [PL:324](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L324) · [AD:696](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/admit_scheduled_learning_v1.py#L696) · [QT](Pruefung.md#vor)

- **Daten und Bedeutung** — question.json, Lauf-ID, Kenntnis in ns, früherer Stichtag und Digest
- **Zeit und Auslöser** — Erneute Aufnahme desselben Laufs
- **Empfänger und Rückwirkung** — A liest die Frage erneut und meldet QUESTION_READY mit Instrument und Empfangsbeleg.
- **Gegenprobe oder Grenze** — Veränderte Bindung ist unzulässig. Kein automatischer Versuch oder Modellschritt aus dieser Frage belegt.

<a id="v07"></a>

### V07 · Reicht die Tiefe auf beiden Seiten wirklich?

**Lücke** · [LI:189](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L189) · [Faelle](Pruefung.md#vor)

- **Daten und Bedeutung** — Vollständige Preisstufen und Lots für Mindestkauf und hypothetischen Verkauf
- **Zeit und Auslöser** — Eine Seite reicht nicht für die Menge
- **Empfänger und Rückwirkung** — Paper meldet EXECUTABLE_DEPTH_INSUFFICIENT. Der A-Eingang unterscheidet den Engpass bisher nicht vom Normalfall.
- **Gegenprobe oder Grenze** — 110 angefordert bei 105 verfügbar. Bei hohem Spread verdeckt V04 den zweiten Grund.

<a id="v08"></a>

### V08 · Ist die modellierte Slippage zu hoch?

**Lücke** · [LI:203](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L203) · [PM:296](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_market_v1.py#L296) · [Faelle](Pruefung.md#vor)

- **Daten und Bedeutung** — Buchpreis der Menge gegen Mark im Paper-Snapshot, bp je Seite
- **Zeit und Auslöser** — Über der Slippage-Grenze bei prüfbarer Tiefe
- **Empfänger und Rückwirkung** — Paper liefert SLIPPAGE_LIMIT. A differenziert dies bei der Frage nicht.
- **Gegenprobe oder Grenze** — Modellmark und WS-Mark getrennt halten. Für reale Slippage eigenen Fill verlangen. In den sieben Fällen lag der Rechenmark bei 0,03350 und der separat belegte WebSocket-Mark bei 0,03361.

<a id="v09"></a>

### V09 · Ist die Menge im Verhältnis zum Tagesvolumen zu groß?

**Lücke** · [LI:210](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L210) · [Faelle](Pruefung.md#vor)

- **Daten und Bedeutung** — Kontrakte × Kontraktgröße × Referenzpreis relativ zum mittleren Tagesumsatz in Quote
- **Zeit und Auslöser** — Über der zulässigen Teilnahmequote
- **Empfänger und Rückwirkung** — Paper meldet ADV_PARTICIPATION_LIMIT. Keine eigene A-Frage.
- **Gegenprobe oder Grenze** — Bei engem Spread bleibt V05 gleich. Kein tatsächlicher Markteinfluss belegt.

<a id="v10"></a>

### V10 · Wie behandeln wir mehrere oder gar keine Auffälligkeiten?

**Lücke** · [PL:252](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/slot3_prelearning_v1.py#L252) · [LI:211](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py#L211) · [Faelle](Pruefung.md#vor)

- **Daten und Bedeutung** — Alle vier Gründe aus demselben Mengencheck, Plan und Ergebnis
- **Zeit und Auslöser** — Mehrfachtreffer oder leere Grundliste
- **Empfänger und Rückwirkung** — Als Erweiterung alle Gründe erhalten und gegen einen unauffälligen Vergleichsfall prüfen.
- **Gegenprobe oder Grenze** — Heute entscheidet nur das Spread-Merkmal. Keine freie Wahl zusätzlicher Fragen belegt.

<a id="gruppe-k"></a>

## K · Originalentscheidung, Regime und Lernzustand

Die zehn Fragen des kerngebundenen Masters § 4.1 werden hier auf Messungen zerlegt. Ein Quellenverweis ist schwächer als eine Beobachtung. Eine Beobachtung allein erklärt keine Ursache.

<a id="k01"></a>

### K01 · War die bestätigte Richtung richtig?

**Pfad** · [CO:292](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L292) · [AP:22](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L22) · [AB:35](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L35) · [M:296](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L296)

- **Daten und Bedeutung** — Shadow 1/4, eindeutige Bestätigung vor Entscheidung und Vorzeichen von ln(Mark-Schluss 2 / Schluss 1)
- **Zeit und Auslöser** — Nach zwei vollständigen zulässigen Mark-Stunden ab nächster passender UTC-Grenze
- **Empfänger und Rückwirkung** — Core → SL08. Treffer oder Fehler geht in die spätere Häufigkeit ein.
- **Gegenprobe oder Grenze** — Ohne eindeutige Richtung, bei unverändertem Mark oder bloßem Paper-PnL kein binäres Richtungsziel.

<a id="k02"></a>

### K02 · War die Bull-/Bear-Einordnung zeitlich richtig?

**Lücke** · [M:296](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L296) · [CO:395](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L395) · [AB:49](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L49)

- **Daten und Bedeutung** — Zeitpunkt von Klassifikation und unabhängiger Regimereferenz
- **Zeit und Auslöser** — Bei Erstsignal, Bestätigung und Richtungswechsel
- **Empfänger und Rückwirkung** — SL08 trennt Klasse und Timing. Eine rechtzeitig festgelegte externe Referenz fehlt für das umfassende Urteil.
- **Gegenprobe oder Grenze** — Ein späterer positiver Return beweist keine richtige Eintrittszeit.

<a id="k03"></a>

### K03 · War der Wechsel zu früh, zu spät oder falsch?

**Grenze** · [M:297](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L297) · [CO:334](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L334) · [AB:262](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L262)

- **Daten und Bedeutung** — Vor- und Nachzustand, L5, laufende Referenz L8, Gegenbewegung L9, Schwelle und L10-Zeit
- **Zeit und Auslöser** — Schwellenkontakt oder Richtungswechsel
- **Empfänger und Rückwirkung** — Core und unabhängige Rekonstruktion vergleichen Trigger mit wirksamem Wechsel. Technische Abweichungen separat verfolgen.
- **Gegenprobe oder Grenze** — Gleiche Markreihe bei nur einer geänderten Regel. Wechsel ist kein Fill.

<a id="k04"></a>

### K04 · Wie stabil ist der Übergang vom Kandidaten zur Bestätigung?

**Ziel** · [M:298](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L298) · [CO:334](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L334)

- **Daten und Bedeutung** — Alle Kandidaten, Zeitfenster, beide Richtungen, Bestätigungen und unabhängige spätere Zielklasse
- **Zeit und Auslöser** — Nach Ablauf eines vorab festgelegten Fensters
- **Empfänger und Rückwirkung** — SL08 sollte fehlende Bestätigungen und Fehlalarme je Gruppe zählen.
- **Gegenprobe oder Grenze** — Auch verworfene Kandidaten nötig. Bestätigte Fälle allein verzerren den Nenner.

<a id="k05"></a>

### K05 · Wo versagt Survival?

**Grenze** · [M:299](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L299) · [CO:338](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L338) · [LC:230](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_continuation_v1.py#L230)

- **Daten und Bedeutung** — Bull-/Bear-Überlebensprüfung, Ausschlussgrund und Marktkontext der Originalentscheidung
- **Zeit und Auslöser** — Bei Abbruch oder falschem Durchlassen
- **Empfänger und Rückwirkung** — SL08 hält Stufenbeleg oder Lücke fest. Folgeplan kann die Stufe erneut prüfen.
- **Gegenprobe oder Grenze** — Gleiches Marktfenster, nur diese Stufe variieren. Noch keine kausale Trefferquote.

<a id="k06"></a>

### K06 · Wo versagt Suitability?

**Grenze** · [M:299](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L299) · [CO:339](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L339) · [AB:106](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L106)

- **Daten und Bedeutung** — Eignung je Seite, ursprüngliche Merkmale, Marktregime und Vergleichsgruppe
- **Zeit und Auslöser** — Bei Eignungswechsel oder Fehlerhäufung
- **Empfänger und Rückwirkung** — SL08 → gesonderte Stufenprüfung. Fehlende Evidenz bleibt unbestimmt.
- **Gegenprobe oder Grenze** — Mit unverändertem Survival und identischer Risikoregel vergleichen.

<a id="k07"></a>

### K07 · War das Signal gut, aber der Einstieg schlecht?

**Ziel** · [M:301](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L301) · [CO:315](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L315) · [AB:29](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L29)

- **Daten und Bedeutung** — Richtung, Entscheidungszeit, ausführbares Buch, Rechnung für denselben Einstieg und späteres Ziel
- **Zeit und Auslöser** — Wenn Richtung und Nettowirkung auseinanderfallen
- **Empfänger und Rückwirkung** — Attribution trennt hypothetische Signalqualität, Einstiegszeit und Kosten.
- **Gegenprobe oder Grenze** — Ohne unabhängigen Zielkurs und passende Gegenrechnung ist die Ursache offen.

<a id="k08"></a>

### K08 · Waren Halten, Positionsführung oder Ausstieg die Ursache?

**Grenze** · [M:300](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L300) · [AB:254](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L254) · [AB:264](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L264)

- **Daten und Bedeutung** — Position, Mengen, Scope, vollständige Fillfolge, Kosten und gleiches Endbuch
- **Zeit und Auslöser** — Nach geschlossener Episode bzw. festem Vergleichshorizont
- **Empfänger und Rückwirkung** — Für die Attribution stehen gesonderte Paper-Vergleiche D01–D06 zur Verfügung. Automatische gemeinsame Bewertung offen.
- **Gegenprobe oder Grenze** — Eine nachträglich ideale Exitzeit ist kein zulässiger Vergleich.

<a id="k09"></a>

### K09 · Was erklärt PnL, Drawdown, Tail-Risiko oder Umsatz?

**Ziel** · [M:304](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L304) · [M:866](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L866) · [CO:334](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L334)

- **Daten und Bedeutung** — Alle acht Stufen von Markt bis Ergebnis, Nettoverlauf, Umsatz, Extremverluste und Stufenvarianten
- **Zeit und Auslöser** — Nach hinreichend vielen vergleichbaren Fällen
- **Empfänger und Rückwirkung** — SL08 soll Beitrag pro Stufe isolieren. Beobachtet, nur referenziert und fehlend bleiben getrennt.
- **Gegenprobe oder Grenze** — Eine Zuordnung per Kennung oder Korrelation begründet keine Ursache.

<a id="k10"></a>

### K10 · Unter welchen Marktbedingungen bleibt der Effekt stabil?

**Grenze** · [M:838](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L838) · [AB:184](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L184) · [EV:421](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_evaluation_v1.py#L421)

- **Daten und Bedeutung** — Trend/Seitwärts, Volatilität, Bull/Bear, Liquidität, Spread, Funding, Crash, Risikoappetit, Volatilitätscluster, Mikrostruktur
- **Zeit und Auslöser** — Bei vorab klassifizierter Phase und ausreichender Stichprobe
- **Empfänger und Rückwirkung** — SL08 wertet je Regime Rendite, Sharpe, Drawdown, Umsatz, Gebühren, Slippage, Fehlerquote und Anzahl aus.
- **Gegenprobe oder Grenze** — Zeitgerechte Klasse und getrennte Zeiträume. Ohne vollständige Reihen bleibt HOLD.

<a id="k11"></a>

### K11 · Verlor eine gute Entscheidung ihren Vorteil durch Kosten?

**Pfad** · [M:302](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L302) · [AB:37](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L37) · [CO:360](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_core_learning_v1.py#L360)

- **Daten und Bedeutung** — Bruttoergebnis, Fillpreise, Gebühren, Funding, Spread, Latenz und Liquidität
- **Zeit und Auslöser** — Wenn die Kosten einen positiven Vorteil aufzehren
- **Empfänger und Rückwirkung** — Paper prüft Gebühren und Funding bei festen Fills. Andere Ursachen benötigen getrennte Messungen.
- **Gegenprobe oder Grenze** — Slippage im Fill nicht erneut belasten. Gleiche Richtung ist kein Nachweis eines Vorteils.

<a id="k12"></a>

### K12 · Verbessert der Entscheidungskontext die nächste Prognose?

**Pfad** · [LC:230](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_continuation_v1.py#L230) · [LF:225](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_feedback_v1.py#L225) · [AB:104](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L104) · [LF:28](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_feedback_v1.py#L28)

- **Daten und Bedeutung** — Shadow-Richtungstreffer oder positives Paper-Netto, frühere Gruppenquote und Kontextquote
- **Zeit und Auslöser** — Erster später messbarer Fall nach eingefrorenem Plan
- **Empfänger und Rückwirkung** — Je Schätzung Brier-Fehler (Ziel minus Wahrscheinlichkeit)². Paarweiser Unterschied geht zur Merkmalsforschung.
- **Gegenprobe oder Grenze** — Gleiche Fälle und Zielklasse, keine parallelen Episoden derselben Sitzung im Training.

<a id="k13"></a>

### K13 · Welche Stufe verdient eine Wiederholungsprüfung?

**Pfad** · [LF:242](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_feedback_v1.py#L242) · [LC:230](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_continuation_v1.py#L230) · [AB:106](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L106)

- **Daten und Bedeutung** — Früherer Plan, Fehler je Stufe und Gesamtquote
- **Zeit und Auslöser** — Stufenfehler größer als Referenzfehler
- **Empfänger und Rückwirkung** — A → LEARNING_REPRESENTATION → Folgeplan recheck_stages. Später wird der Fehler der wiedergefundenen Stufe gelesen.
- **Gegenprobe oder Grenze** — Ohne Vergleichspaar UNKNOWN. Eine Stufe wird nicht automatisch entfernt.

<a id="k14"></a>

### K14 · Was folgt aus einem abgelehnten Einstieg?

**Pfad** · [RE:165](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_rejection_feedback_v1.py#L165) · [RE:233](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_rejection_feedback_v1.py#L233) · [RE:13](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_rejection_feedback_v1.py#L13)

- **Daten und Bedeutung** — Ablehnungsgrund, damaliges Buch und Regel, simulierte Nettovorzeichen im gleichen Stratum
- **Zeit und Auslöser** — Neuer vergleichbarer Fall nach eingefrorener Ablehnungsstudie
- **Empfänger und Rückwirkung** — Studie vergleicht hypothetischen Gewinn mit und ohne früheres Vorzeichen über Brier-Fehler.
- **Gegenprobe oder Grenze** — Nur hypothetische Entwicklung. Eine Ablehnung hat keinen bestätigten Fill.

<a id="k15"></a>

### K15 · Wurde der gespeicherte Lernbeitrag tatsächlich genutzt?

**Lücke** · [AP:32](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L32) · [Plan:285](Pruefung.md#plan) · [BL:97](Pruefung.md#plan)

- **Daten und Bedeutung** — Ursprungsentscheidung, Outcome, Attribution, Ledger, Zustandsversion und späterer Leser
- **Zeit und Auslöser** — Nach Aktualisierung und neuem Prozess
- **Empfänger und Rückwirkung** — A muss M0 → M1 → M2 mit je eigenem Ergebnis und drittem Leser nachweisen. Der Export allein reicht nicht.
- **Gegenprobe oder Grenze** — M0 und Variante ohne jüngsten Beitrag vergleichen. Änderungen an Wert, Aktion und Ergebnis getrennt prüfen.

<a id="k16"></a>

### K16 · Ändert ein anderes Rohsignal wirklich den Auftrag?

**Ziel** · [Plan:283](Pruefung.md#plan) · [BL:97](Pruefung.md#plan)

- **Daten und Bedeutung** — Gespeicherte Eingangswerte und Übersetzung über Strategie, Policy und Mengenrechnung bis Buchung
- **Zeit und Auslöser** — Bei geänderter Prognose oder Aktion im Replay
- **Empfänger und Rückwirkung** — Ersten Unterschied und erste Stelle des Zusammenfallens lokalisieren. AEON bleibt Prüfbeispiel.
- **Gegenprobe oder Grenze** — Gleiche Orders trotz verschiedener Signale sind keine Ausführungswirkung.

<a id="gruppe-s"></a>

## S · Shadow, Marktprognose und Schutzreaktion

Zwei Beobachtungen strikt trennen. Die echte Shadow-Entscheidung und die frühere Marktprognose können dasselbe O4-Ziel verwenden. Ein separat registrierter Kandidaten-Shadow ist ein dritter Vorgang.

<a id="s01"></a>

### S01 · Gibt es eine zulässige ursprüngliche Marktprognose?

**Pfad** · [AB:134](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L134) · [PA:50](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_parallel_reviews_v1.py#L50)

- **Daten und Bedeutung** — Genau ein vorher eingefrorener Forecast zu Instrument, Mark, Kontext und O4-Fenster
- **Zeit und Auslöser** — Nach O4-Abschluss und Prüfung der Prognosebindung
- **Empfänger und Rückwirkung** — Marktprüfung liest Prognose, Kalibrierung und Ziel. Ohne Treffer NO_MATCHING_FORECAST.
- **Gegenprobe oder Grenze** — Keine nachträgliche Auswahl aus mehreren Prognosen.

<a id="s02"></a>

### S02 · Ist der Prognosefehler kleiner als zuvor?

**Pfad** · [SF:17](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L17) · [SF:175](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L175) · [OR:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L119)

- **Daten und Bedeutung** — Shadow 1, alte und neue Koeffizienten, Providerbeleg und spätere logarithmische Rendite
- **Zeit und Auslöser** — NEXT_O4_ERROR vor späterem Fall fixiert, Kindmodell dort verbraucht
- **Empfänger und Rückwirkung** — Absolutfehler vorher minus nachher. Bei Verschlechterung REVIEW_FORECAST_DETERIORATION, bei Gewinn REPLICATE_FORECAST, sonst REVIEW_NO_GAIN im Offline-Rückweg.
- **Gegenprobe oder Grenze** — Gleiche Eingangswerte. Veraltete Referenz lässt die Verbesserung offen. Keine belegte Handelswirkung.

<a id="s03"></a>

### S03 · Ist eine neue Modellversion auch numerisch wirksam?

**Pfad** · [SF:175](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L175) · [AB:142](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L142) · [AB:152](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L152)

- **Daten und Bedeutung** — Elternbindung, Koeffizienten, Ausgabe für Mittelwert und Streuung, Kalibrierungsbeleg
- **Zeit und Auslöser** — Beim nächsten passenden Provideraufruf
- **Empfänger und Rückwirkung** — NUMERIC_EFFECT oder SAME_PREDICTION unterscheidet geänderte Prognose von bloßer Version.
- **Gegenprobe oder Grenze** — Ersatzprognose, fehlende Abstammung oder nicht genutztes Kindmodell getrennt ausweisen.

<a id="s04"></a>

### S04 · Hilft das Alter des Markpreises?

**Pfad** · [EC:192](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_economics_study_v1.py#L192) · [EC:269](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_economics_study_v1.py#L269) · [AB:206](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L206)

- **Daten und Bedeutung** — Shadow 1, Sekunden vom Markereignis bis Eingangsverfügbarkeit, späteres O4-Richtungsziel
- **Zeit und Auslöser** — Wenn beide Schätzungen und Altersstreuung vorliegen
- **Empfänger und Rückwirkung** — Vergleich Gesamtquote gegen altersabhängige Wahrscheinlichkeit. Messbares Paar kann zur Merkmalsforschung gehen.
- **Gegenprobe oder Grenze** — Keine identifizierbare Richtung oder konstantes Alter ergibt keinen Modellvergleich.

<a id="s05"></a>

### S05 · Hält der Alterseffekt unabhängig stand?

**Pfad** · [AB:199](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L199) · [EC:199](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_economics_study_v1.py#L199)

- **Daten und Bedeutung** — Shadow 4, dessen eigene Entscheidung und O4-Ziel, vorher festgeschriebene Schätzungen aus 1
- **Zeit und Auslöser** — Nur nach rechtzeitigem Modellabschluss
- **Empfänger und Rückwirkung** — A misst zwei Brier-Fehler zur unabhängigen Prüfung. Keine Anpassung aus Slot 4.
- **Gegenprobe oder Grenze** — Identische Zielform und erlaubter Transfer. Kein Rückgriff auf nachträglich trainierte Fassung.

<a id="s06"></a>

### S06 · War die Schutzentscheidung überhaupt bewertbar?

**Pfad** · [PA:102](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_parallel_reviews_v1.py#L102) · [AB:146](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L146)

- **Daten und Bedeutung** — Unabhängige Bedingung vor Antwort, Snapshot, Safety- und Kill-Switch-Antwort, Zeitgrenzen
- **Zeit und Auslöser** — Wenn die Originalentscheidung und Referenz vorliegen
- **Empfänger und Rückwirkung** — Schutzprüfung trennt richtig/falsch und Reaktionszeit. Fehlt die Referenz, NO_INDEPENDENT_REVIEW.
- **Gegenprobe oder Grenze** — Wiederholung einer Systemantwort ist keine unabhängige Wahrheit.

<a id="s07"></a>

### S07 · Wiederholt sich die richtige Erkennung?

**Pfad** · [SF:17](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L17) · [SF:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L119) · [OR:117](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L117)

- **Daten und Bedeutung** — Referenz verlangt Sperre und Replay sperrt, TRUE_POSITIVE
- **Zeit und Auslöser** — Nächster neuer Snapshot mit gleicher Bedingung
- **Empfänger und Rückwirkung** — DETECTION_REPEATED → Vergleich der Klasse und ggf. Zeit → technische Prüfung.
- **Gegenprobe oder Grenze** — Anderer Referenztyp oder geänderte Bedingung getrennt melden.

<a id="s08"></a>

### S08 · Wiederholt sich ein Fehlalarm?

**Pfad** · [SF:17](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L17) · [SF:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L119) · [OR:117](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L117)

- **Daten und Bedeutung** — Keine Sperre erforderlich, Replay sperrt, FALSE_POSITIVE
- **Zeit und Auslöser** — Vergleichbare spätere Referenz
- **Empfänger und Rückwirkung** — FALSE_ALARM_REPEATED → Fehlalarm erneut messen und an Risikoprüfung reichen.
- **Gegenprobe oder Grenze** — Keine automatische Lockerung.

<a id="s09"></a>

### S09 · Wiederholt sich die richtige Freigabe?

**Pfad** · [SF:17](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L17) · [SF:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L119) · [OR:117](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L117)

- **Daten und Bedeutung** — Keine Sperre erforderlich und keine Sperre im Replay, TRUE_NEGATIVE
- **Zeit und Auslöser** — Nächster vergleichbarer Schutzfall
- **Empfänger und Rückwirkung** — CORRECT_RELEASE_REPEATED → Klassifikation erneut messen.
- **Gegenprobe oder Grenze** — Keine allgemeine Betriebserlaubnis.

<a id="s10"></a>

### S10 · Wurde ein nötiger Schutz erneut verpasst?

**Pfad** · [SF:17](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L17) · [SF:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_shadow_feedback_v1.py#L119) · [OR:117](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L117)

- **Daten und Bedeutung** — Referenz verlangt Sperre, Replay lässt durch, FALSE_NEGATIVE
- **Zeit und Auslöser** — Nächster vergleichbarer Schutzfall
- **Empfänger und Rückwirkung** — MISSED_PROTECTION_REPEATED → erneute Risikoprüfung anhand aktueller Klasse.
- **Gegenprobe oder Grenze** — Neue Aufnahme nur mit eigenem Snapshot. Reaktionszeiten nur bei gleichen Grenzen vergleichen.

<a id="gruppe-d"></a>

## D · Paper, Positionswechsel und wirtschaftlicher Nutzen

Plan C3 und C4, Kernmaster und spätere Paper-Studien. Je Konto und Lane getrennt. Nur D01 beruht unmittelbar auf dem abgeschlossenen Buchungszyklus. Die Alternativen sind Rechnungen.

<a id="d01"></a>

### D01 · Was blieb von der geschlossenen Episode?

**Pfad** · [AP:22](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/ADMIT_SCHEDULED_LEARNING_V1.md#L22) · [AB:37](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L37)

- **Daten und Bedeutung** — Paper 2 oder 5, Fillpreis samt Slippage, realisiertes Ergebnis, signiertes Funding und Gebühren einmal in Quote
- **Zeit und Auslöser** — Schlussbuchung oder Schließteil der bestätigten Umkehr
- **Empfänger und Rückwirkung** — Archiv → Nettoergebnis der alten Episode → DDO. Restmenge eröffnet ggf. die nächste.
- **Gegenprobe oder Grenze** — Offener Rest ist kein realisierter Gewinn. Keine zweite Slippage abbuchen.

<a id="d02"></a>

### D02 · Ist die Gebührenannahme übertragbar?

**Pfad** · [AB:201](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L201)

- **Daten und Bedeutung** — Gebühren je Umsatz × 10.000 bp aus Paper 2, Quote, Abrechnung und Tarif
- **Zeit und Auslöser** — Späterer passender unabhängiger Fall in 5
- **Empfänger und Rückwirkung** — Kostenstudie prüft die frühere Schätzung gegen die spätere Messung.
- **Gegenprobe oder Grenze** — Tarifwechsel oder andere Abrechnungsbasis getrennt halten.

<a id="d03"></a>

### D03 · Schlug die Drehfolge bloßes Halten?

**Pfad** · [AB:248](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L248) · [AB:254](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L254)

- **Daten und Bedeutung** — Zwei gegenläufige Wechsel und unveränderte Ausgangsmenge, Gebühren und Funding
- **Zeit und Auslöser** — Bei Rückkehr zur Ausgangsposition
- **Empfänger und Rückwirkung** — Paarvergleich liefert beobachteten Mehrwert gegenüber Halten für denselben Abschnitt.
- **Gegenprobe oder Grenze** — Überlappende Paare aus beiden Startversätzen sind abhängig.

<a id="d04"></a>

### D04 · Wäre ein früherer Wechsel günstiger gewesen?

**Pfad** · [DP:12](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_double_play_v1.py#L12) · [DP:58](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_double_play_v1.py#L58) · [AB:262](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L262)

- **Daten und Bedeutung** — Gebundener Kernzustand, Gegenbewegung relativ zur Distanz, alte Seite, Buch und Sollposition. Hier nutzt der separate Spread den Mark als Nenner.
- **Zeit und Auslöser** — Je Startpunkt nach 30, 60 und 180 s, Zielbuch höchstens 5 s verspätet
- **Empfänger und Rückwirkung** — TURN gegen HOLD und beobachteten Pfad am gleichen Endbuch rechnen → mögliche Verspätung prüfen.
- **Gegenprobe oder Grenze** — Fehlende Tiefe, spätes Ende oder ungelöstes Funding sperren den Vergleich.

<a id="d05"></a>

### D05 · Lohnt allein der Ausstieg oder auch die Gegenseite?

**Grenze** · [DP:75](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_double_play_v1.py#L75) · [DP:101](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_double_play_v1.py#L101) · [Plan:284](Pruefung.md#plan)

- **Daten und Bedeutung** — Buchbarer Cashflow aus Schließen, Netto-Umkehr, Endglattstellung und späterem Einstieg
- **Zeit und Auslöser** — Selbes Startbuch und Ziel wie D04
- **Empfänger und Rückwirkung** — Schließen gegen Halten, Umkehr gegen Schließen, späterer Wiedereinstieg als Gegenprobe → Timing und Richtung trennen.
- **Gegenprobe oder Grenze** — Kein allgemeines Optimum über beliebige Wartezeiten oder Kapitalbindung.

<a id="d06"></a>

### D06 · Wie stabil ist der Mehrwert je Seite und Einsatz?

**Pfad** · [AB:293](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L293) · [DS:445](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/scheduled_double_play_study_v1.py#L445)

- **Daten und Bedeutung** — turn-net-60-v1.json, erste nicht überlappende Fälle aus 2, Nettoeffekt je Zielnominal, Richtung
- **Zeit und Auslöser** — Vor erstem unabhängigen Lesen durch 5
- **Empfänger und Rückwirkung** — Modell mit und ohne jüngstes Beispiel → Unterschied gegen immer drehen und späteres Ergebnis messen.
- **Gegenprobe oder Grenze** — Nachträglich eingereichte Fälle und Überlappungen verzerren die Aussage.

<a id="d07"></a>

### D07 · Kam die Schätzung rechtzeitig an?

**Pfad** · [AB:299](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L299) · [DS:611](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/scheduled_double_play_study_v1.py#L611) · [AB:303](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L303)

- **Daten und Bedeutung** — Slot 5, Leserzeit ≤ Änderungszeit ≤ Statusänderung vor Fill, Modellidentität
- **Zeit und Auslöser** — Erster verwendbarer Zugriff
- **Empfänger und Rückwirkung** — CONSUMED belegt das Lesen. Sonst REQUIRE_VERIFIED_READ.
- **Gegenprobe oder Grenze** — Späterer Wiederholungsversuch ersetzt keinen früheren Nachweis. Handel kann identisch bleiben.

<a id="d08"></a>

### D08 · Was soll nach dem Vergleich geprüft werden?

**Pfad** · [DS:611](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/scheduled_double_play_study_v1.py#L611) · [DS:650](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/scheduled_double_play_study_v1.py#L650)

- **Daten und Bedeutung** — Lesebeleg, Messbarkeit, Schutz, Nettodifferenz zur Referenz und marginaler Beitrag
- **Zeit und Auslöser** — Nach unabhängiger Beobachtung
- **Empfänger und Rückwirkung** — Fehlende Messung oder Schutz zuerst prüfen, Verschlechterung untersuchen, positiven Befund replizieren, sonst Referenz behalten.
- **Gegenprobe oder Grenze** — Eine positive Stichprobe verleiht keine Autorität.

<a id="gruppe-t"></a>

## T · Technische Rückfragen aus Lernpfad C

Sitzungsrückblick zu Slot 3. Je Thema wird später auf Wiederholung geprüft. Mehrere Themen gleichzeitig möglich. Keine Trainings- oder Validierungsfälle.

<a id="t01"></a>

### T01 · Stimmt die dezimale Grenzberührung?

**Pfad** · [TC:152](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L152) · [OR:585](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L585)

- **Daten und Bedeutung** — Mark, Seite, Referenz, Volatilität und berechnete Kontaktlage
- **Zeit und Auslöser** — Wechsel und dezimale Nachrechnung widersprechen sich
- **Empfänger und Rückwirkung** — L10_DECIMAL_CONTACT → Grenzberechnung untersuchen.
- **Gegenprobe oder Grenze** — Berührung und Überschreitung getrennt zählen.

<a id="t02"></a>

### T02 · Hat der Markt die Grenze übersprungen?

**Pfad** · [TC:187](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L187) · [OR:585](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L585)

- **Daten und Bedeutung** — Vorgänger noch innerhalb der heutigen Grenze, neuer Mark jenseits
- **Zeit und Auslöser** — Wechsel mit fortlaufender Sequenz und gleicher Generation
- **Empfänger und Rückwirkung** — L10_OVERSHOOT_AND_RESET → Sprung und Referenzneustart prüfen.
- **Gegenprobe oder Grenze** — Ohne Vorgänger bleibt der Übergang unbeobachtet.

<a id="t03"></a>

### T03 · Hat sich die Distanz verschoben?

**Pfad** · [TC:190](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L190) · [OR:585](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L585)

- **Daten und Bedeutung** — Vorgänger lag bereits auf oder jenseits der neu berechneten Grenze
- **Zeit und Auslöser** — Zusammenhängendes Paar beim Wechsel
- **Empfänger und Rückwirkung** — L10_DISTANCE_CHANGE → Distanz von Marktbewegung trennen.
- **Gegenprobe oder Grenze** — Allein keine Aussage über den wirtschaftlichen Erfolg.

<a id="t04"></a>

### T04 · Wurde der Wechsel passend gebucht?

**Pfad** · [TC:170](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L170) · [OR:585](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L585)

- **Daten und Bedeutung** — Zyklus, Auftrag und bestätigte Gegenseite
- **Zeit und Auslöser** — Wechsel ohne passende bestätigte Position
- **Empfänger und Rückwirkung** — L10_TO_BOOKING → Ausführung und Abgleich prüfen.
- **Gegenprobe oder Grenze** — Empfangsbestätigung allein genügt nicht.

<a id="t05"></a>

### T05 · Ist die Zeit bis zur Umkehr messbar?

**Pfad** · [TC:204](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L204) · [OR:585](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L585)

- **Daten und Bedeutung** — Fortlaufende Uhr, Wechselzahl, Intervalle in ms und Zwischenbeobachtungen
- **Zeit und Auslöser** — Weniger durchgängig gemessene Umkehrungen als Wechsel
- **Empfänger und Rückwirkung** — REVERSAL_TIMING_COVERAGE → Zeitabdeckung untersuchen.
- **Gegenprobe oder Grenze** — Zeitgleichheit oder Unterbrechung begrenzt die Aussage.

<a id="t06"></a>

### T06 · Ist derselbe technische Befund erneut aufgetreten?

**Probe** · [OR:578](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L578) · [TC:327](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/review_slot3_scope_for_learning_v1.py#L327)

- **Daten und Bedeutung** — Frühere Themenreferenz und spätere zulässige Sitzung
- **Zeit und Auslöser** — Nach neuem Abschluss
- **Empfänger und Rückwirkung** — Treffer → REVIEW_RECURRENCE, ausreichend abgedeckt ohne Treffer → NOT_REPRODUCED, sonst REQUIRE_MORE_COVERAGE.
- **Gegenprobe oder Grenze** — Nur TECHNICAL_REVIEW_ONLY. Ohne Deckung ist Ausbleiben keine Widerlegung.

<a id="t07"></a>

### T07 · Kann ein alter Demo-Fill eine heutige Erwartung prüfen?

**Grenze** · [BTC](Pruefung.md#wirkung) · [Plan:289](Pruefung.md#plan) · [AS:151](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/specs/OFFLINE_DDO_NATIVE_RESEARCH_CYCLE_V1.md#L151)

- **Daten und Bedeutung** — BTC-XPERP Rang 87, zwei Ausführungen eines Verkaufs und negative USDC-Gebühr am 26.12.
- **Zeit und Auslöser** — Nach Identitäts- und Zeitabgleich mit vorab registrierter Hypothese
- **Empfänger und Rückwirkung** — Erhaltener Einzelbeleg erklärt die Buchung. Ein passendes Soll und dieselbe heutige Zuweisung sind offen.
- **Gegenprobe oder Grenze** — Kein Ersatz für den aktuellen Slot-3-Auftrag, keine neue Demo-Sitzung.

<a id="gruppe-p"></a>

## P · Eigene Double-Play-Versuche

Vorab festgelegte Einzelvergleiche und getrennte Rückwege. Diese Empfänger erklären weitere mögliche Ursprünge. Ihre Existenz beweist keinen automatischen Start aus Slot 3.

<a id="p01"></a>

### P01 · Hilft eine Prognose beim sofortigen Wiedereinstieg?

**Pfad** · [PR:36](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_preregistration_v1.py#L36) · [RO:153](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_reopening_v1.py#L153)

- **Daten und Bedeutung** — REOPEN, vor dem Fill verfügbare Nettoschätzung, gleicher erlaubter Ausstieg
- **Zeit und Auslöser** — Vor den getrennten Trainings-, Entwicklungs-, Validierungs- und unabhängigen Abschnitten
- **Empfänger und Rückwirkung** — Netto-Umkehr minus Schließen am selben Endbuch nach Kosten → mit immer drehen vergleichen.
- **Gegenprobe oder Grenze** — Fehlende Prognose bleibt unbewertet.

<a id="p02"></a>

### P02 · Verbessert individueller Gewinnschutz den Schließerlös?

**Pfad** · [PR:50](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_preregistration_v1.py#L50)

- **Daten und Bedeutung** — PROFIT_PROTECTION, dieselbe Position und festgelegte Referenzdistanz in Preiseinheiten
- **Zeit und Auslöser** — Nur Schutzsignal variieren
- **Empfänger und Rückwirkung** — Nettoerlös nach Kosten gegen Kontrollregel → eigene Folgestudie möglich.
- **Gegenprobe oder Grenze** — Keine gleichzeitige Veränderung des Wiedereinstiegs.

<a id="p03"></a>

### P03 · Reicht das beobachtete Paar für eine wirtschaftliche Folgerung?

**Pfad** · [EL:496](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_economic_loop_v1.py#L496)

- **Daten und Bedeutung** — Replay mit und ohne Zweig ab identischem Verlauf, Erlaubnis, Risikodeckung und Nettowirkung
- **Zeit und Auslöser** — Nach Fortsetzung, in festgelegter Reihenfolge
- **Empfänger und Rückwirkung** — Warten → Unterbrechung klären → wirksames Paar verlangen → Verlust untersuchen → Risikolücken klären → unabhängig wiederholen. Erster zutreffender Grund entscheidet.
- **Gegenprobe oder Grenze** — Gleiche Ausführung liefert keinen geänderten Gegenfall.

<a id="p04"></a>

### P04 · Verbessert der Spread allein die Prognose?

**Pfad** · [SG:11](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_signal_horizon_v1.py#L11) · [DF:86](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_feedback_v1.py#L86) · [DF:139](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_feedback_v1.py#L139) · [AB:326](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L326)

- **Daten und Bedeutung** — DOUBLE_PLAY_SINGLE_FEATURE_SPREAD, spread_bps gegenüber base bei gleicher Vorgeschichte
- **Zeit und Auslöser** — Gepaarter Fehlervergleich nach Messung
- **Empfänger und Rückwirkung** — Merkmalsfrage → Lernforschung → erneute Prüfung oder unabhängige Bestätigung.
- **Gegenprobe oder Grenze** — Gemeinsamer Arm both isoliert den Spread nicht.

<a id="p05"></a>

### P05 · Verbessert die relative Gegenbewegung allein die Prognose?

**Pfad** · [SG:11](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/slot_signal_horizon_v1.py#L11) · [DF:86](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_feedback_v1.py#L86) · [AB:326](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L326)

- **Daten und Bedeutung** — DOUBLE_PLAY_SINGLE_FEATURE_SCOPE, dimensionsloses cm_over_d gegenüber base
- **Zeit und Auslöser** — Wie P04 mit ausschließlich diesem Merkmal
- **Empfänger und Rückwirkung** — Lernforschung vergleicht Fehler vor der nächsten Schätzung.
- **Gegenprobe oder Grenze** — Preisbewegung und normierte Gegenbewegung sind verschieden.

<a id="gruppe-g"></a>

## G · Abweichung zwischen Erwartung und Beobachtung

SL07 fordert vergleichbare Belege. Die Einheiten unten sind fachliche Prüfbedingungen. Der Zahlenvergleich stellt diese Gleichheit allein nicht sicher. Die früheren 21 Proben sind synthetisch und prüfen Empfänger getrennt.

<a id="g01"></a>

### G01 · Passt Gebühr / fee zum Modell?

**Probe** · [GA:96](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L96) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Gebühr pro vereinbarter Basis und Währung, Gebührenmodell
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus und prüft höhere Kostenwerte → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Negative Kontobelastung zuerst in die vereinbarte Kostenkonvention übersetzen. Genau an der Grenze zulässig.

<a id="g02"></a>

### G02 · Passt Slippage / slippage zum Modell?

**Probe** · [GA:97](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L97) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Ausführung relativ zum Referenzpreis je Seite, Slippagemodell
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus und prüft höhere Kostenwerte → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Keine doppelte Belastung im Fill. Genau an der Grenze zulässig.

<a id="g03"></a>

### G03 · Passt Funding / funding zum Modell?

**Probe** · [GA:98](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L98) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Zahlung oder Rate für dieselbe Haltezeit, Richtung und Fundingmodell
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus und prüft höhere Kostenwerte → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Ein höherer signierter Wert bedeutet nicht stets mehr Belastung. Genau an der Grenze zulässig.

<a id="g04"></a>

### G04 · Passt Füllquote / fill zum Modell?

**Probe** · [GA:99](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L99) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Gefüllte Menge relativ zum gleichen vereinbarten Nenner
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Eine Teilfüllung allein liefert keinen Quotienten. Genau an der Grenze zulässig.

<a id="g05"></a>

### G05 · Passt Latenz / latency zum Modell?

**Probe** · [GA:100](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L100) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Zeit zwischen denselben zwei Ereignissen in derselben Zeiteinheit
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Zeitgleiche Fills belegen keine Null-Latenz. Genau an der Grenze zulässig.

<a id="g06"></a>

### G06 · Passt Spread / spread zum Modell?

**Probe** · [GA:101](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L101) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Zeitgleiche Geld-Brief-Spanne, pro Seite oder vollständig einheitlich normiert
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Ein öffentliches Buch beweist keine Ausführung. Genau an der Grenze zulässig.

<a id="g07"></a>

### G07 · Passt Ergebnis / pnl zum Modell?

**Probe** · [GA:102](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L102) · [GA:451](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L451) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Ergebnis desselben Horizonts, Währung und Kostenumfang angeglichen
- **Zeit und Auslöser** — Nach passender Beobachtung, Betrag von Ist minus Soll größer als vorab gebundene Toleranz
- **Empfänger und Rückwirkung** — SL07 verwirft den Vergleich wegen Abweichung → SL11 wertet Zusammenhang aus → SL12 kann passende Variante zurückstellen.
- **Gegenprobe oder Grenze** — Marktrendite ersetzt keinen gebuchten Nettobetrag. Genau an der Grenze zulässig.

<a id="g08"></a>

### G08 · Trifft die vorab geschätzte halbe Spanne zu?

**Probe** · [AB:78](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L78) · [AB:80](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L80) · [AB:82](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L82)

- **Daten und Bedeutung** — Zweiter gemessener Kandidat nach GVEF, N5-Kontrakt. 10.000 × (Ask − Bid) / (Ask + Bid) in bp je Seite
- **Zeit und Auslöser** — Registrierung vor Ereignis, Empfang binnen 60 s. Absolute Abweichung über vorläufigen 5 bp
- **Empfänger und Rückwirkung** — Messwert → Abweichung → bei Überschreitung Fehlergedächtnis → Meta und Folgesuche. Ohne gültige Quote bleibt die Folgesuche gesperrt.
- **Gegenprobe oder Grenze** — Volle Spanne V04 und halbe Spanne G08 haben andere Bezugsgrößen und Zeitpunkte.

<a id="g09"></a>

### G09 · Darf eine Testnet-Abweichung die Suche beeinflussen?

**Grenze** · [Wirkung](Pruefung.md#wirkung) · [SU:1262](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_advanced_search_v1.py#L1262)

- **Daten und Bedeutung** — Identität, Eltern, Testarchiv, Stichtag und Parameterkennung
- **Zeit und Auslöser** — Vor direktem oder übergeordnetem Aufruf
- **Empfänger und Rückwirkung** — SL11 verlangt Herkunft. SL12 direkt zeigte schwächere Prüfung. Die Sitzung prüft zusätzlich Eltern und Bestand.
- **Gegenprobe oder Grenze** — Kein durchgängiger Import aus T07 belegt. Bei direktem Aufruf bleibt die Zuständigkeit offen.

<a id="g10"></a>

### G10 · Welches Kostenmodell muss nachgeprüft werden?

**Pfad** · [F2:230](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/f2_meta_cost_model_follow_up_v1.py#L230) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Kostenhinweis von SL11 und passender Modelldigest
- **Zeit und Auslöser** — Nach H06 und bei passendem Vorschlag
- **Empfänger und Rückwirkung** — F2 prüft Modellbindung und modellierte Kostenszenarien.
- **Gegenprobe oder Grenze** — Keine automatische Änderung des Tarifs oder der Handelsregel.

<a id="gruppe-x"></a>

## X · Weitere Messgrößen mit eigener Bedeutung

Elf negative Gegenproben. Die genannte Anschlussfrage ist eine fachliche Einordnung. Sie löst keine automatische Umleitung aus.

<a id="x01"></a>

### X01 · Ist Ablehnungsrate eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Abgelehnte je zulässigem Versuch
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei K14 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x02"></a>

### X02 · Ist Umschlag eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Gehandelter Gegenwert je Bezugsgröße und Zeit
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei K09 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x03"></a>

### X03 · Ist Drawdown eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Rückgang vom bisherigen Kapitalhoch
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei K09 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x04"></a>

### X04 · Ist Sharpe eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Rendite relativ zur Streuung bei gleicher Zeitbasis
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei R10 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x05"></a>

### X05 · Ist Markteinfluss eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Preisreaktion auf konkrete Auftragsgröße gegen Vergleichspfad
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei V08 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x06"></a>

### X06 · Ist Abgleich eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Übereinstimmung von Auftrag, Börsenstatus und Buchung
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei T04 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x07"></a>

### X07 · Ist Markalter eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Kenntniszeit minus Markereignis
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei S04 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x08"></a>

### X08 · Ist Teilfüllung eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Teilmengen und offener Rest einer Order
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei G04 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x09"></a>

### X09 · Ist Auftragsverlauf eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Geordnete Statuswechsel und Zeitpunkte je Auftrag
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei T04 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x10"></a>

### X10 · Ist Börsenfehler eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Fehlerklasse der tatsächlichen Antwort je Versuch
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei T04 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="x11"></a>

### X11 · Ist Fillpreis eine eigene SL07-Dimension?

**Grenze** · [GA:95](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_reality_gap_store_v1.py#L95) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Mengengewichteter Ausführungspreis in Quote
- **Zeit und Auslöser** — Beim Versuch, diese Größe direkt an SL07 zu liefern
- **Empfänger und Rückwirkung** — Als eigene Dimension zurückgewiesen. Sachlich bei G02 separat prüfen.
- **Gegenprobe oder Grenze** — Keine Umbenennung in eine der sieben erlaubten Größen.

<a id="gruppe-i"></a>

## I · Zusätzlicher Informationswert

Stufen der Marktinformation. B0 bis B5 sind aufeinander aufbauende Datenstände. Sie sind unabhängig von der Benennung der Lernpfade.

<a id="i01"></a>

### I01 · Preis und Fluss – was trägt B0 bei?

**Pfad** · [IS:72](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L72) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B0 als Basis, Preis und Fluss, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Bei gemeinsamer Deckung B0 und B1 numerisch vergleichen und Ergebnis zustellen.
- **Gegenprobe oder Grenze** — Erst mit demselben späteren Ziel ist der Unterschied bewertbar.

<a id="i02"></a>

### I02 · Liquidität und Mikrostruktur – was trägt B1 bei?

**Pfad** · [IS:73](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L73) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B1 gegen B0, Liquidität und Mikrostruktur, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Bei gemeinsamer Deckung B0 und B1 numerisch vergleichen und Ergebnis zustellen.
- **Gegenprobe oder Grenze** — Erst mit demselben späteren Ziel ist der Unterschied bewertbar.

<a id="i03"></a>

### I03 · Derivatedaten – was trägt B2 bei?

**Grenze** · [IS:76](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L76) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B2 gegen B1, Derivatedaten, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Fehlende Familien ausweisen. Weiterer Nutzen separat zu messen.
- **Gegenprobe oder Grenze** — Erst mit demselben späteren Ziel ist der Unterschied bewertbar.

<a id="i04"></a>

### I04 · Marktübergreifender Kontext – was trägt B3 bei?

**Grenze** · [IS:84](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L84) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B3 gegen B2, Marktübergreifender Kontext, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Fehlende Familien ausweisen. Weiterer Nutzen separat zu messen.
- **Gegenprobe oder Grenze** — Erst mit demselben späteren Ziel ist der Unterschied bewertbar.

<a id="i05"></a>

### I05 · Volatilität – was trägt B4 bei?

**Grenze** · [IS:93](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L93) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B4 gegen B3, Volatilität, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Fehlende Familien ausweisen. Weiterer Nutzen separat zu messen.
- **Gegenprobe oder Grenze** — Erst mit demselben späteren Ziel ist der Unterschied bewertbar.

<a id="i06"></a>

### I06 · Echte Orderbuchtiefe – was trägt B5 bei?

**Grenze** · [IS:94](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/learning/market_intelligence_forecast_calibration_offline_stack_v1/incremental_information_set_v1.py#L94) · [AB:183](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L183) · [CY:378](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L378)

- **Daten und Bedeutung** — B5 gegen B4, Echte Orderbuchtiefe, zeitgerechte Zustandsreferenzen
- **Zeit und Auslöser** — Vor Messung auf Vollständigkeit prüfen
- **Empfänger und Rückwirkung** — Zulassung echter Tiefe beim zuständigen Datenpfad prüfen.
- **Gegenprobe oder Grenze** — Gleiche Familienliste wie B4 belegt keine L2-Herkunft.

<a id="gruppe-f"></a>

## F · Gedächtnis vor dem nächsten Versuch

Wörtlicher Ursprung im Master § Fehlergedächtnis. SL01 und SL02 liefern Bindung und Verlauf. SL03 speichert Fehlschläge. Die fünf ursprünglichen Abfragen sind getrennt von der konkreten Wiederholungsregel.

<a id="f01"></a>

### F01 · Wurde dieselbe Hypothese bereits geprüft?

**Ziel** · [M:574](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L574) · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Experiment-ID, Hypothese, Daten, Variante und Kosten
- **Zeit und Auslöser** — Vor neuer Suche
- **Empfänger und Rückwirkung** — Vorbefund beiziehen und Wiederholung begründen.
- **Gegenprobe oder Grenze** — Neuer Name ergibt keine neue Messung. Vollautomatik dieser historischen Frage offen.

<a id="f02"></a>

### F02 · Wurde der Suchraum verworfen?

**Ziel** · [M:575](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L575) · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Definierter Raum mit Version und Ablehnungsgrund
- **Zeit und Auslöser** — Vor neuer Suche
- **Empfänger und Rückwirkung** — Geltungsbereich einer früheren Ablehnung prüfen.
- **Gegenprobe oder Grenze** — Ein Fehlversuch verwirft nicht jeden Nachbarn. Vollautomatik dieser historischen Frage offen.

<a id="f03"></a>

### F03 · Ist eine Parameterregion wiederholt instabil?

**Ziel** · [M:576](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L576) · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Vergleichbare Regionen über getrennte Zeitfenster
- **Zeit und Auslöser** — Vor neuer Suche
- **Empfänger und Rückwirkung** — Suchpriorität zur Prüfung stellen.
- **Gegenprobe oder Grenze** — Überlappende Fenster entdoppeln. Vollautomatik dieser historischen Frage offen.

<a id="f04"></a>

### F04 · Ist das Fehlermuster bereits bekannt?

**Ziel** · [M:577](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L577) · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Fehlerklasse, fehlgeschlagene Regel und Bezug zum Experiment
- **Zeit und Auslöser** — Vor neuer Suche
- **Empfänger und Rückwirkung** — Erneutes Auftreten gegen bekannte Ursache abgleichen.
- **Gegenprobe oder Grenze** — Gleiches Symptom ist kein Kausalbeweis. Vollautomatik dieser historischen Frage offen.

<a id="f05"></a>

### F05 · Scheitert die Familie immer am selben Test?

**Ziel** · [M:578](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L578) · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Familie, Prüfversion und Ergebnisse einschließlich erfolgreicher Fälle
- **Zeit und Auslöser** — Vor neuer Suche
- **Empfänger und Rückwirkung** — Wiederkehrende Hürde vor weiterer Suche markieren.
- **Gegenprobe oder Grenze** — Ohne Vergleichsmenge ist keine Rate belegt. Vollautomatik dieser historischen Frage offen.

<a id="f06"></a>

### F06 · Ist eine erneute Messung begründet?

**Pfad** · [RD:148](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_decision_v1.py#L148) · [AB:124](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L124)

- **Daten und Bedeutung** — Tatsächlicher Treffer im Fehlergedächtnis, frühere Artefakte und Ersatzwahl
- **Zeit und Auslöser** — Beim Überspringen der bereits abgewiesenen Variante
- **Empfänger und Rückwirkung** — REQUIRE_EXPLICIT_RETEST_REASON → Grund oder andere Variante dokumentieren, null neue Beobachtungen für die übersprungene.
- **Gegenprobe oder Grenze** — Rücklesen zählt nicht als Wiederholung.

<a id="gruppe-r"></a>

## R · Von der neuen Hypothese bis zur nächsten Runde

SL01–SL10 und SL12, konkrete planmäßige A-Forschung. Die Entscheidung R05 ist geordnet. Jede vorgeschlagene Variante behält eine eigene Identität.

<a id="r01"></a>

### R01 · Ist der historische Tag für diesen Versuch zulässig?

**Pfad** · [AB:53](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L53) · [AB:55](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L55)

- **Daten und Bedeutung** — UTC-Tag vor ursprünglicher GitHub-Erstellung, 1.440 finale Minuten je Kerzenserie, OHLCV, Mark, Index, Funding und Originalkontrakt
- **Zeit und Auslöser** — Nach Lernzulassung beim Beschaffen der Stichprobe
- **Empfänger und Rückwirkung** — Vollständigkeit und Verfall binden → Messung oder Sperre.
- **Gegenprobe oder Grenze** — Abruf erst später bekannt. Historischer Tag ist kein künftiger unabhängiger Test.

<a id="r02"></a>

### R02 · Welche ältere Erfahrung darf die Suche beeinflussen?

**Pfad** · [AB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L112)

- **Daten und Bedeutung** — Abgeschlossene A-Ketten gleicher Gruppe und Konfiguration vor Entscheidung und Stichprobenbeginn
- **Zeit und Auslöser** — Vor Vorschlag und beim Wiederlesen
- **Empfänger und Rückwirkung** — Frühere Ergebnisse, Abweichungen und echte Fehlschläge → Meta → Suchreihenfolge.
- **Gegenprobe oder Grenze** — Überlappung einmal zählen. Fehlender vorgemerkter Beleg stoppt die Kette.

<a id="r03"></a>

### R03 · Verändert Meta die Auswahl?

**Pfad** · [AB:61](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L61) · [AB:124](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L124) · [Plan:286](Pruefung.md#plan)

- **Daten und Bedeutung** — Vorgeschlagene und gemessene Varianten, Referenz, Ausschlüsse und Parameter
- **Zeit und Auslöser** — Nach erster Messung vor zweiter Suche
- **Empfänger und Rückwirkung** — Vorschlag gegen tatsächliche Wahl prüfen. Nach zwei Messungen kann GVEF die Mechanik bewerten.
- **Gegenprobe oder Grenze** — Bei gleicher Auswahl keinen Einfluss auf die Ausführung unterstellen.

<a id="r04"></a>

### R04 · Darf genau ein weiterer Suchschritt stattfinden?

**Pfad** · [AB:65](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L65) · [Plan:287](Pruefung.md#plan)

- **Daten und Bedeutung** — Mechanischer GVEF-Beleg und gültiger G08-Befund bei gebundenem Kandidaten
- **Zeit und Auslöser** — Nach beiden Messungen und späterer Quote
- **Empfänger und Rückwirkung** — SEARCH_ONCE → weitere Messung oder erschöpfter Suchraum.
- **Gegenprobe oder Grenze** — Mechanik allein belegt keinen wirtschaftlichen Vorteil.

<a id="r05"></a>

### R05 · Welche Hürde entscheidet als erste?

**Probe** · [RD:64](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_decision_v1.py#L64) · [RD:94](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_decision_v1.py#L94)

- **Daten und Bedeutung** — Je Variante native und zusätzliche Tests, Vollständigkeit, SL05, SL06 und GVEF
- **Zeit und Auslöser** — Nach Auswertung in Prioritätsfolge
- **Empfänger und Rückwirkung** — REVIEW_FAILED_TESTS → REVIEW_MISSING_EVIDENCE → REVIEW_COMPARABILITY → NO_PREFERRED_CHALLENGER → HOLD_RESEARCH → AWAITING_INDEPENDENT_CANDIDATE_SHADOW.
- **Gegenprobe oder Grenze** — Erster Treffer entscheidet. Letzte Stufe ist noch keine Registrierung.

<a id="r06"></a>

### R06 · Gab es vor der neuen Messung ein bindendes Soll?

**Pfad** · [CS:71](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_candidate_shadow_v1.py#L71) · [CS:154](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_candidate_shadow_v1.py#L154) · [Plan:288](Pruefung.md#plan)

- **Daten und Bedeutung** — Zugelassener bevorzugter Kandidat, MA-Parameter, Vergleichsregel, Zeitraum und Toleranz
- **Zeit und Auslöser** — Vor neuen unabhängigen Minuten
- **Empfänger und Rückwirkung** — Kandidaten-Shadow registriert den Versuchsplan → spätere Daten nur zum passenden Auftrag.
- **Gegenprobe oder Grenze** — AEON-Ablehnung bleibt erhalten. Kein nachträglicher Austausch des Instruments.

<a id="r07"></a>

### R07 · Weicht die neue unabhängige Messung ab?

**Pfad** · [CS:267](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_candidate_shadow_v1.py#L267) · [CS:457](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_candidate_shadow_v1.py#L457) · [CS:503](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_candidate_shadow_v1.py#L503)

- **Daten und Bedeutung** — Vollständige spätere Minuten, ursprünglicher Auftrag, Messung und Grenzwert
- **Zeit und Auslöser** — Nach erfolgreichem Abschluss
- **Empfänger und Rückwirkung** — Abweichung → INVESTIGATE_MODEL_DIVERGENCE plus SL03, sonst REPLICATE_INDEPENDENTLY.
- **Gegenprobe oder Grenze** — Fehlende Messung bleibt offen. Keine Freigabe durch Übereinstimmung.

<a id="r08"></a>

### R08 · Erreicht die Antwort die folgende Runde?

**Probe** · [RD:161](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_decision_v1.py#L161) · [Fenster](Pruefung.md#fenster)

- **Daten und Bedeutung** — Gepaartes Original und Antwort mit Experiment-ID, gesonderte Zusatzfehler
- **Zeit und Auslöser** — Beim Aufbau der nächsten früheren Fragen
- **Empfänger und Rückwirkung** — prior_questions führt Kandidatenantwort und Prüfablehnungen getrennt. Keine doppelte Beobachtung.
- **Gegenprobe oder Grenze** — Dokumentierte Frage beweist keine geänderte Auswahl.

<a id="r09"></a>

### R09 · Ist eine Region besser als die Referenz?

**Pfad** · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114) · [RD:64](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_decision_v1.py#L64) · [M:303](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L303)

- **Daten und Bedeutung** — Gleiche Datengrundlage, Kosten, Tests und vergleichbare Parameterpunkte
- **Zeit und Auslöser** — Vor Sensitivität und Championvergleich
- **Empfänger und Rückwirkung** — SL05 prüft Vergleichbarkeit → SL06 ordnet Kandidat ein → R05.
- **Gegenprobe oder Grenze** — Ein hoher Einzelwert ersetzt keine Robustheit.

<a id="r10"></a>

### R10 · Sagt der frühere Kernkontext die nächste Sharpe-Reihenfolge voraus?

**Pfad** · [CY:12](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_cycle_v1.py#L12) · [AB:178](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L178)

- **Daten und Bedeutung** — Identisches Variantenpaar, zurückgehaltenes Folgefenster und Gesamtquote
- **Zeit und Auslöser** — Erst nach späterem Paarbefund, nächste Prognose vor Neuschätzung bewerten
- **Empfänger und Rückwirkung** — DOES_PREVIOUS_CORE_CONTEXT_PREDICT_NEXT_HOLDOUT_SHARPE_ORDER → Brier-Vergleich → Lernforschung.
- **Gegenprobe oder Grenze** — Gleichstand ohne Richtung, Modellrendite vor belegtem Funding.

<a id="r11"></a>

### R11 · Trägt das Ergebnis in anderen Marktphasen?

**Grenze** · [AB:116](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L116) · [AB:184](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L184)

- **Daten und Bedeutung** — Vorab zugeordnete Phasen, unabhängige Richtungsreferenz und passende Messungen
- **Zeit und Auslöser** — Vor Verallgemeinerung des Einzelfalls
- **Empfänger und Rückwirkung** — SL08 wertet gebundene Regime aus. Fehlende Referenzen offenhalten.
- **Gegenprobe oder Grenze** — Zusätzliche Offline-Eingaben allein garantieren keine Herkunft.

<a id="r12"></a>

### R12 · Wie groß ist die gemeinsame Belastung?

**Grenze** · [AB:116](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L116) · [AB:184](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L184) · [Plan:290](Pruefung.md#plan)

- **Daten und Bedeutung** — Gleichzeitige Renditen, Korrelation, Kovarianz, Liquidität, Konzentration und getrennte Instrumente
- **Zeit und Auslöser** — Bei gemeinsamen Zeitfenstern und gesondertem Portfolioauftrag
- **Empfänger und Rückwirkung** — SL09 kann explizite Messungen bewerten. Variantenkorrelation nur für den beobachteten Abschnitt.
- **Gegenprobe oder Grenze** — Konstante Reihe ohne definierte Korrelation. Keine Zusammenlegung von Slotkonten.

<a id="gruppe-w"></a>

## W · Robustheitskatalog SL04

W01–W21 sind benannte Pflichtprüfungen. Ihr Status im Katalog belegt die Definition. Ob Messwerte vorhanden sind, entscheidet sich für jede Variante neu. W22–W27 sind ausdrücklich zurückgestellt.

<a id="w01"></a>

### W01 · Sind Training, Validierung und Abschlusstest getrennt?

**Pfad** · [WB:107](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L107) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Drei geordnete Abschnitte mit eigener Kennzahl
- **Zeit und Auslöser** — TRAIN_VALIDATION_HOLDOUT vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w02"></a>

### W02 · Bleiben die festen Parameter im nächsten Fenster stabil?

**Pfad** · [WB:108](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L108) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114) · [EV:56](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_research_evaluation_v1.py#L56) · [Fenster](Pruefung.md#fenster)

- **Daten und Bedeutung** — Training → Validierung → Abschlusstest, jeweils frühere Sharpe und folgende Stichprobe
- **Zeit und Auslöser** — WALK_FORWARD vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Zwei zeitlich geordnete Fenster, keine Neuanpassung. Frühere Belege bleiben unverändert.

<a id="w03"></a>

### W03 · Überlebt der Befund rollierende Fremdfenster?

**Pfad** · [WB:109](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L109) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Zeitlich geordnete Messungen außerhalb der Anpassung
- **Zeit und Auslöser** — ROLLING_OOS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w04"></a>

### W04 · Sind überlappende Zielintervalle entfernt?

**Pfad** · [WB:110](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L110) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Bereinigte Beobachtungen an Teilungsgrenzen
- **Zeit und Auslöser** — PURGED_SPLIT vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w05"></a>

### W05 · Ist der zeitliche Sicherheitsabstand eingehalten?

**Pfad** · [WB:111](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L111) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Gesperrter Abstand zwischen Abschnitten
- **Zeit und Auslöser** — EMBARGO vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w06"></a>

### W06 · Wie empfindlich ist die Aussage gegenüber Zufallsverläufen?

**Pfad** · [WB:112](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L112) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Simulationsverteilung und Startwert des Zufallsgenerators
- **Zeit und Auslöser** — MONTE_CARLO vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w07"></a>

### W07 · Trägt sie unter zusammenhängend neu gezogenen Blöcken?

**Pfad** · [WB:113](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L113) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Blocklänge und abhängigkeitsbewahrende Stichproben
- **Zeit und Auslöser** — BLOCK_BOOTSTRAP vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w08"></a>

### W08 · Kippt der Befund bei benachbarten Parametern?

**Pfad** · [WB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L114) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Vergleichbare tatsächlich gemessene Varianten
- **Zeit und Auslöser** — PARAMETER_SENSITIVITY vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w09"></a>

### W09 · Übersteht er höhere Gebühren?

**Pfad** · [WB:115](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L115) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Belastung je Umsatz
- **Zeit und Auslöser** — FEE_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w10"></a>

### W10 · Übersteht er größere Ausführungsabweichungen?

**Pfad** · [WB:116](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L116) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Preisabweichung je Ausführungsseite
- **Zeit und Auslöser** — SLIPPAGE_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w11"></a>

### W11 · Übersteht er ungünstiges Funding?

**Pfad** · [WB:117](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L117) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Szenario je Zahlungszeit und gehaltener Menge
- **Zeit und Auslöser** — FUNDING_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w12"></a>

### W12 · Übersteht er spätere Ausführung?

**Pfad** · [WB:118](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L118) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Verzögerte Verfügbarkeit oder Ausführung im Szenario
- **Zeit und Auslöser** — LATENCY_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w13"></a>

### W13 · Übersteht er breitere Spannen?

**Pfad** · [WB:119](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L119) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Szenario für Mehrkosten je Seite
- **Zeit und Auslöser** — SPREAD_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w14"></a>

### W14 · Übersteht er geringere Liquidität?

**Pfad** · [WB:120](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L120) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Menge relativ zu verfügbarer Liquidität
- **Zeit und Auslöser** — LIQUIDITY_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w15"></a>

### W15 · Trägt er im Crash?

**Pfad** · [WB:121](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L121) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Extrembewegungen und Verlustmaß
- **Zeit und Auslöser** — CRASH_SCENARIOS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w16"></a>

### W16 · Was bewirken fehlende Daten?

**Pfad** · [WB:122](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L122) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Definierte Ausfälle und Folgezustände
- **Zeit und Auslöser** — MISSING_DATA_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w17"></a>

### W17 · Was bewirken fehlerhafte Kurse?

**Pfad** · [WB:123](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L123) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Gestörte Ticks und Reaktion
- **Zeit und Auslöser** — BAD_TICK_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w18"></a>

### W18 · Übersteht er Marktphasenwechsel?

**Pfad** · [WB:124](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L124) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Vorab bestimmte Stressphasen
- **Zeit und Auslöser** — REGIME_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w19"></a>

### W19 · Wie reagieren Verluste auf erhöhtes Risiko?

**Pfad** · [WB:125](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L125) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Belastete Renditereihe und Risikogrenze
- **Zeit und Auslöser** — RISK_STRESS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w20"></a>

### W20 · Wurde die Zahl der Versuche berücksichtigt?

**Pfad** · [WB:126](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L126) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Testfamilie und Korrektur der Irrtumswahrscheinlichkeit
- **Zeit und Auslöser** — MULTIPLE_TESTING_CONTROLS vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w21"></a>

### W21 · Hängt die Empfehlung an nur einer Kennzahl?

**Pfad** · [WB:127](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L127) · [WB:389](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L389) · [AB:114](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L114)

- **Daten und Bedeutung** — Mehrere unabhängige Kriterien und Übernahmeabsicht
- **Zeit und Auslöser** — SINGLE_METRIC_PROMOTION_GUARD vor Empfehlung je Experiment
- **Empfänger und Rückwirkung** — Prüfergebnis → R05. Fehlschlag ins Fehlergedächtnis, fehlender Beleg zur Nachprüfung.
- **Gegenprobe oder Grenze** — Ohne passenden Messbeleg kein positiver Nachweis. Szenario und Kontobuchung trennen.

<a id="w22"></a>

### W22 · Bleibt Sharpe nach Auswahlkorrektur auffällig?

**Grenze** · [WB:130](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L130) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Anzahl der Versuche und Renditeverteilung
- **Zeit und Auslöser** — DEFLATED_SHARPE_RATIO bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="w23"></a>

### W23 · Wie wahrscheinlich überschreitet Sharpe eine Referenz?

**Grenze** · [WB:131](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L131) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Referenz und Schätzunsicherheit
- **Zeit und Auslöser** — PROBABILISTIC_SHARPE_RATIO bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="w24"></a>

### W24 · Wie wahrscheinlich ist Auswahlüberanpassung?

**Grenze** · [WB:132](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L132) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Rangwechsel zwischen Teilstichproben
- **Zeit und Auslöser** — PROBABILITY_OF_BACKTEST_OVERFITTING bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="w25"></a>

### W25 · Hält der Befund über kombinatorische Zeitteilungen?

**Grenze** · [WB:133](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L133) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Bereinigte Kombinationen von Prüfblöcken
- **Zeit und Auslöser** — CPCV bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="w26"></a>

### W26 · Ist die beste Variante nach gesamter Suche überlegen?

**Grenze** · [WB:134](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L134) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Gemeinsame Referenz und Verteilung der maximalen Differenz
- **Zeit und Auslöser** — WHITE_REALITY_CHECK bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="w27"></a>

### W27 · Gibt es überlegene Prognosefähigkeit?

**Grenze** · [WB:135](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_robustness_suite_v1.py#L135) · [AB:347](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L347)

- **Daten und Bedeutung** — Verlustdifferenzen gegen Referenz
- **Zeit und Auslöser** — SPA_TEST bei erweiterter statistischer Prüfung
- **Empfänger und Rückwirkung** — Zurückgestellt. Kein Pflichturteil aus diesem Verfahren.
- **Gegenprobe oder Grenze** — Keine durchgeführte Messung ableiten.

<a id="gruppe-h"></a>

## H · Die zehn ursprünglichen Meta-Fragen

SL11 verdichtet vergleichbare frühere Experimente. Hinweise dürfen eine spätere Forschung priorisieren. Die Formulierungen folgen der tatsächlichen Berechnung, die Originale stehen getrennt im Quellenvergleich.

<a id="h01"></a>

### H01 · Welche Familien bestehen außerhalb des Trainings?

**Pfad** · [M:1001](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1001) · [ME:1150](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1150)

- **Daten und Bedeutung** — OOS-Status pro Experiment nach Strategiefamilie
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Überlebende und gescheiterte Fälle zählen → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Unbekannte ausweisen.

<a id="h02"></a>

### H02 · Welche Regionen überpassen wiederholt?

**Pfad** · [M:1002](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1002) · [ME:1184](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1184) · [ME:1567](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1567)

- **Daten und Bedeutung** — REJECTED_OVERFIT mit Parameterregion
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Wiederholung als Suchhinweis markieren → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Andere Fehlschläge getrennt halten.

<a id="h03"></a>

### H03 · Welche Suchräume erzeugen falsche Treffer?

**Pfad** · [M:1003](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1003) · [ME:1222](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1222)

- **Daten und Bedeutung** — Bestehen im Training und späteres Scheitern nach Suchraum
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Falsche Treffer zählen → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Ohne vollständige Prüfurteile offen.

<a id="h04"></a>

### H04 · Sagt ein Robustheitstest spätere Abweichungen voraus?

**Probe** · [M:1004](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1004) · [ME:1252](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1252) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Teststatus, Oberfläche, Protokoll und Toleranzversion
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Je Experiment und Protokoll ein binärer Abweichungsbefund → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Zusammenhang beweist keine Verursachung.

<a id="h05"></a>

### H05 · Welche Backtest-Kennzahl trifft die spätere Richtung?

**Pfad** · [M:1005](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1005) · [ME:1317](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1317)

- **Daten und Bedeutung** — Gleichnamige Kennzahl vorher und später je Beobachtungsart
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Übereinstimmende Vorzeichen zählen → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Nullwerte tragen keine Richtung. Größenfehler bleiben offen.

<a id="h06"></a>

### H06 · Unterschätzt das Modell Kosten?

**Probe** · [M:1006](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1006) · [ME:1368](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1368) · [Wirkung](Pruefung.md#wirkung)

- **Daten und Bedeutung** — Höhere vergleichbare Istwerte bei Gebühr, Slippage oder Funding
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Kostenhinweis → ggf. G10 → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Vorzeichen und Nenner zuerst klären.

<a id="h07"></a>

### H07 · Welche Fehler kehren je Regime zurück?

**Pfad** · [M:1007](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1007) · [ME:1425](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1425)

- **Daten und Bedeutung** — Regime, Fehlerklasse und verschiedene Versuchskennungen
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Ab Wiederholungsgrenze Häufung anzeigen → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Ein Regimelabel belegt keine Ursache.

<a id="h08"></a>

### H08 · Welche Parameter sind instabil?

**Pfad** · [M:1008](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1008) · [ME:1460](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1460)

- **Daten und Bedeutung** — Stabilitätswert unter Richtliniengrenze
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Anzahl je Strategiefamilie melden → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Kein isolierter Wirkungsbeweis für einen Einzelparameter.

<a id="h09"></a>

### H09 · Welche Hypothesenarten scheitern wiederholt?

**Pfad** · [M:1009](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1009) · [ME:1487](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1487)

- **Daten und Bedeutung** — Art, Fehler oder OOS-Ausfall und Zahl der Beobachtungen
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Häufigkeit und Wiederholung melden → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Versuchsmengen berücksichtigen.

<a id="h10"></a>

### H10 · Welcher Forschungsweg liefert Erkenntnisgewinn?

**Pfad** · [M:1010](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt#L1010) · [ME:1522](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L1522)

- **Daten und Bedeutung** — Pfadkennung und verschiedene Fehlerklassen
- **Zeit und Auslöser** — Nach Verfügbarkeit der zugehörigen Vergleichsgruppe
- **Empfänger und Rückwirkung** — Nach Vielfalt der gefundenen Fehlerklassen ordnen → Meta-Befund für spätere Forschung.
- **Gegenprobe oder Grenze** — Die Zahl unterschiedlicher Fehlerklassen misst weder Rendite noch statistischen Informationsgewinn.

<a id="gruppe-z"></a>

## Z · Rückgabe, unabhängige Prüfung und Grenze der Übernahme

Die drei Funktionen der Rückmeldung sind Empfänger mit unterschiedlichen Aufgaben. Sie begrenzen weder die ursprünglichen Fragen noch die Zahl späterer Fälle. Die Buchstaben der Meta-Versuche bezeichnen hier Rollen.

<a id="z01"></a>

### Z01 · Wie gut war die alte Prognose vor dem nächsten Update?

**Pfad** · [AB:162](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L162) · [LC:230](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/scheduled_learning_continuation_v1.py#L230)

- **Daten und Bedeutung** — Gleiche Vergleichsgruppe, vorher fixierter Plan und neues Ziel
- **Zeit und Auslöser** — Beim nächsten messbaren Fall
- **Empfänger und Rückwirkung** — Experimentgedächtnis → vorherige Prognose bewerten → erst dann Häufigkeiten aktualisieren.
- **Gegenprobe oder Grenze** — Fehlende Reife lässt den Fall offen.

<a id="z02"></a>

### Z02 · Welche Variante soll zuerst untersucht werden?

**Pfad** · [AB:163](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L163) · [DM:359](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_meta_questions_v1.py#L359)

- **Daten und Bedeutung** — SL11-Vorschlag der Klasse RESEARCH_CHOICE mit echten Eltern
- **Zeit und Auslöser** — Vor freigegebenem Suchschritt
- **Empfänger und Rückwirkung** — OPT erhält Prioritäten für einen Versuch bei fester Methode. Gewählte Parameter wiederlesen.
- **Gegenprobe oder Grenze** — Kein Hinweis ohne Vorschlag. M7 bleibt für die Methodenwahl gesperrt.

<a id="z03"></a>

### Z03 · Welche Darstellung verbessert den Fehler?

**Pfad** · [AB:164](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L164) · [DM:499](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/double_play_meta_questions_v1.py#L499)

- **Daten und Bedeutung** — LEARNING_REPRESENTATION, quadratischer Fehler der Gesamtquote minus bedingter Fehler
- **Zeit und Auslöser** — Nach vergleichbarem Prognosepaar
- **Empfänger und Rückwirkung** — Positiv begünstigt bedingte Schätzung → Lernforschung und nächster Meta-Beleg.
- **Gegenprobe oder Grenze** — Ohne Paar UNKNOWN. Kein Entfernen eines Merkmals aus einem Fall.

<a id="z04"></a>

### Z04 · Welche Wiederholung fordert ein unentschiedenes Modellpaar?

**Pfad** · [ME:257](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L257) · [ME:373](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L373) · [ME:429](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L429) · [ME:259](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L259) · [ME:260](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L260)

- **Daten und Bedeutung** — Gebundener Paarbeleg, ggf. verschiedene Tage oder gemeinsames Referenzfenster
- **Zeit und Auslöser** — Bei passendem gesondertem Offline-Beleg
- **Empfänger und Rückwirkung** — Ungeklärtes Paar, tagesabhängiges Paar oder Gewinner gegen gemeinsame Referenz → jeweils eigene Replikationsfrage.
- **Gegenprobe oder Grenze** — Quellenklasse und Zeitpunkt binden. Keine automatische neue Stichprobe.

<a id="z05"></a>

### Z05 · Ist zuerst die Ausführbarkeit oder die Wiederholung zu untersuchen?

**Pfad** · [ME:263](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L263) · [ME:267](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/src/experiments/canonical_meta_learning_v1.py#L267)

- **Daten und Bedeutung** — Gesonderter ADA-Auftrag mit geordneter Agenda
- **Zeit und Auslöser** — Vor Studienbeginn bei passender Quellenklasse
- **Empfänger und Rückwirkung** — Signal bis zum zulässigen Buch messen oder Double Play gegen durchgehend Long wiederholen. Budget eins.
- **Gegenprobe oder Grenze** — Spezialstudie, keine allgemeine Slotbindung an ADA oder ETH.

<a id="z06"></a>

### Z06 · Ist die zurückgelieferte Antwort zulässig?

**Probe** · [OR:275](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L275) · [OR:346](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/scripts/ops/offline_learning_returns_v1.py#L346) · [AB:334](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L334)

- **Daten und Bedeutung** — Auftrag, Elternbeleg, Gruppe, Stichtag, erster Kenntniszeitpunkt und Antwortdigest
- **Zeit und Auslöser** — Frage vor neuer Messung, genau eine passende Rücklieferung
- **Empfänger und Rückwirkung** — Frühere Bindung öffnen → eindeutige Antwort zuordnen. Wiederholung liest denselben Befund, Widerspruch blockiert.
- **Gegenprobe oder Grenze** — Validierung bleibt von Training getrennt.

<a id="z07"></a>

### Z07 · Was ändert die nächste Prognosewahl?

**Probe** · [AB:324](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L324) · [AB:349](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L349)

- **Daten und Bedeutung** — Geänderte Auswahl, beide vorab gebundenen Prognosen und dasselbe spätere binäre Ziel
- **Zeit und Auslöser** — Nach gepaartem Brier-Vergleich
- **Empfänger und Rückwirkung** — Im synthetischen Versuch nach Verlust Kontrolle wählen, bei Gleichstand Vorschlag behalten. Verbesserung unabhängig prüfen.
- **Gegenprobe oder Grenze** — Bei unveränderter Auswahl kein neuer Auftrag allein durch den Hinweis.

<a id="z08"></a>

### Z08 · Bestätigt die unabhängige Antwort den Vorteil?

**Probe** · [AB:326](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L326) · [AB:349](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L349)

- **Daten und Bedeutung** — Neue getrennte Prüfgruppe, eingefrorene Fragestellung und Referenz
- **Zeit und Auslöser** — Nach Entwicklung und eigenständiger Messung
- **Empfänger und Rückwirkung** — Bestätigung zur Prüfung, Widerlegung zur Beibehaltung der Referenz, unentschieden abwarten.
- **Gegenprobe oder Grenze** — Das Urteil darf als Validierung zurückkommen. Kein Trainingsetikett.

<a id="z09"></a>

### Z09 · Wann muss eine Testversion zurückgenommen werden?

**Probe** · [AB:338](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L338) · [AB:350](https://github.com/rauterfrank-ui/Peak_Trade/blob/e236dc8151968c890986bf6cc6b086937dda0e54/docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md#L350) · [Plan:291](Pruefung.md#plan)

- **Daten und Bedeutung** — Gesondert erlaubter Test, gleiche Entscheidung und Währung, Gebühren, Funding und Ablauf
- **Zeit und Auslöser** — Verlust oder abgelaufene Erlaubnis im isolierten Versuch
- **Empfänger und Rückwirkung** — Rücknahme. Vor erneuter Referenzentscheidung eigene Freigabe, Wartezeit und Sicherheit prüfen.
- **Gegenprobe oder Grenze** — Nur synthetisch. Kein Betriebsauftrag.

<a id="z10"></a>

### Z10 · Ist eine Verbesserung über mehrere Entscheidungen belegt?

**Grenze** · [Plan:285](Pruefung.md#plan) · [Plan:291](Pruefung.md#plan) · [BL:97](Pruefung.md#plan)

- **Daten und Bedeutung** — M0 → reifes Ziel → gespeichertes M1 → neuer Leser → M2 → dritter Leser. Prognose, Kalibrierung, FLAT und Entscheidungszustand getrennt
- **Zeit und Auslöser** — Vor jeder Aussage über anhaltendes Lernen
- **Empfänger und Rückwirkung** — Mit altem Modell und ohne jüngsten Beitrag vergleichen, Auswahl, Ausführung und Nettoeffekt getrennt nachweisen.
- **Gegenprobe oder Grenze** — Durchgängige wirtschaftliche Wirkung und Rückwechsel im Betrieb bleiben offen.
