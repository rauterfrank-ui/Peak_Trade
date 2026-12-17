---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_LEARNING_INTAKE_I08_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I08 · Lernbelege und bestätigter Eingang in die Offline-Forschung

Ausgangsstand b790f1a9d. Die [Rekonstruktion](../../../scripts/ops/prepare_double_play_learning_intake_v1.py)
liest den bekannten Zeitraum 14. bis 16. Dezember 2026. Der
[Empfänger für die Prüfung](../../../src/experiments/double_play_learning_intake_v1.py)
hält die Herkunft jeder Beobachtung und die anschließende Verarbeitung
auseinander. Die ursprünglichen Lernzustände, Optimierungsaufträge und
Buchungen bleiben unverändert.

Lernweg A und B bezeichnen die Herkunft. Die Buchstaben A, B und C
in den Rückmeldungen von Schritt 21 bezeichnen Verwendungen. Insbesondere
enthält dessen Feld B eine Suchentscheidung. Ausführungskosten kommen aus
dem eigenen Leser von Lernweg B.

## Welche Slot-Belege vorliegen

Die [Lieferprüfung I03](DOUBLE_PLAY_DELIVERY_AUDIT_I03_V1.md) wird aus
Originaldaten und dem nur lesend geöffneten Journal wiederholt. Pro
Laufgruppe und Slot bleibt genau eine Diagnose erhalten. Ein Grund ohne
zulässiges Ergebnis hat keinen Messwert.

| Laufgruppe | Shadow 1 | Paper 2 | Shadow 4 | Paper 5 |
|---|---|---|---|---|
| 49335646858 | Datenlücke | Abbruchcode 2 | Datenlücke | Funding-Beleg veraltet |
| 49590594194 | Funding außerhalb des Fensters | Abbruchcode 2 | Transportfehler | 47 abgeschlossene Episoden, Schlussbestand offen |
| 49845966406 | Kein Journal vor Frist | Kein Journal vor Frist | Kein Journal vor Frist | Kein Journal vor Frist |
| 8372691855028772, manuell | Wiederverbindungen erschöpft | 10 abgeschlossene Episoden, Schlussbestand offen | Wiederverbindungen erschöpft | Fenster vor erstem Fill beendet |

**Shadow 1 und 4.** Die reguläre Einzelfallprüfung erwartet die erste
Entscheidung, das gebundene Instrument und die spätere logarithmische
Änderung zweier finaler Mark-Stundenschlüsse. O4 umfasst zwei Stunden.
Ein Ausfall, der Zustand eines Auftrags und eine offene Position sind
keine Nullrendite. Beide Shadow-Rollen sind mit künstlichen Fällen geprüft.
Im abgegrenzten Zeitraum gibt es keinen bestätigten O4-Fall. Es wurde
kein neues Marktfenster abgefragt.

**Paper 2 und 5.** Von 57 geschlossenen Episoden führen 15 über reguläre
Forschungsabschlüsse und 42 über die historische Wiederaufnahme von
Paper 5. Die 47 regulären Aufnahmen von Slot 5 bleiben erhalten. Bei
fünf davon liegt bereits ein regulärer Forschungsabschluss vor. Der
spätere ergänzende Core-Beleg ist bei allen 47 an 461387932 gebunden,
das ursprüngliche Konto an 6fe834f15. Darum sperrt der zusätzliche
Kostenvergleich den Modelltransfer. Die zehn Fälle von Paper 2 haben
auf beiden Seiten e34039a59. Auch eine passende Revision allein gibt
keine unabhängige Prüfung frei.

## Vom Fall zur quittierten Verwendung

1. **Lernweg A.** Eröffnungsentscheidung, Abschluss, Session, Slot,
   Instrument, Währung und Belegkennung müssen zusammenpassen. Der
   [DDO-Leser](../../../scripts/ops/paper_episode_learning_handoff_v1.py)
   wird zur Rekonstruktion der Inhalte genutzt. Je Fall werden die
   ursprünglichen fünf Datensätze geprüft. Auf die Entscheidung folgen
   Ergebnis, Attribution, kontrafaktischer Beleg und Lernzustand.
   Die 285 Datensätze einschließlich ihrer Verkettung werden an den
   damaligen Ledger-Digest gebunden. Die Zustandskennung entsteht aus
   Geltungsbereich und Fingerabdruck des Bewertungsbündels. Version 1
   ohne Vorgänger gilt hier fallbezogen. Unbekannte Bewertungslabels
   behalten ihre Bedeutung.
2. **OPT.** Erstkenntnis, Lernexport, Annahme als
   `ACCEPTED_OFFLINE_RESEARCH_INPUT`, Auftrag, Ergebnis, Abschluss und
   Core-Nachweis werden erneut gelesen. Entscheidungszeit liegt vor
   Messzeit, anschließend folgen Kenntniszeit, Forschungsbeginn und
   Abschluss. Der [reguläre Zugang](../../../scripts/ops/admit_scheduled_learning_v1.py)
   bleibt der alleinige Zulassungsweg. I08 erzeugt keine neue
   Zulassung aus einem Archivbeleg. Der Originalauftrag ist an die
   damalige Entscheidung und den damals exportierten Zustand gebunden.
3. **Lernweg B.** Der [B-Leser](../../../scripts/ops/admit_slot_economics_v1.py)
   stellt die Abrechnung aus den Originalen wieder her. Die
   [Zusatzprüfung](../../../scripts/ops/scheduled_learning_economics_v1.py)
   gleicht einen vorhandenen B-Beleg ab. Eine separate B-Veröffentlichung
   ist keine Voraussetzung. Die reguläre Einzelaufnahme ist auch ohne B
   möglich. Ein widersprüchlicher Beleg sperrt die Zusammenführung.
   Konten, Kapitalstunden und eigene Kapitalmodelle bleiben beim B-Leser.
4. **Rückmeldung.** [Schritt 12](DOUBLE_PLAY_MEMORY_REPORT_V1.md)
   rekonstruiert 57 Core-Einträge und 171 historische Messungen. Die
   vier nur geplanten Varianten bleiben getrennt. Der
   [Abweichungsleser](DOUBLE_PLAY_REALITY_GAP_V1.md) rekonstruiert die
   57 öffentlichen Spread-Belege und die gleichzeitigen Paper-Vergleiche
   aus den ursprünglichen Büchern. Die Ergebnisprüfung unterscheidet
   Markbewegung, Ausführung, Gebühren und Funding. Für 41 Fälle lassen
   sich Prognose und spätere Messung vergleichen. Die vorzeichenrichtige
   Differenz bewahrt alle Nachkommastellen der Prognose. Der absolute
   Fehler wird separat nach dem Rechenvertrag von Schritt 22 geprüft.
5. **Bestätigung.** Der Empfänger prüft die vollständige Herkunft vor
   dem Speichern. Der Schlüssel kombiniert Belegart und Originalkennung.
   Zu jeder Kennung gehört eine Bestätigung über den vollständigen
   Inhalt einschließlich Elternbezug. Wiederholte Zustellungen desselben
   Bestands liefern dieselben Bestätigungen. Eine andere Herkunft,
   ein Rollenwechsel oder eine nachträgliche Änderung sperrt die
   Wiederaufnahme. Die bestätigte Fassung bleibt erhalten.

## Buchungswerte und Herkunft der Festwerte

Die Kontorechnung verwendet die ursprünglichen Dezimalwerte. Die Tabelle
zeigt gerundete Beträge je Währung, nur für geschlossene Episoden.

| Instrument | Währung | Realisiert | Funding mit Vorzeichen | Gebühren | In Fillpreisen enthaltene Slippage | Netto |
|---|---|---:|---:|---:|---:|---:|
| UP-USDT-SWAP | USDT | −1,6470000 | 0 | 0,2317215 | 0,5800 | −1,8787215 |
| BTW-USD_UM_XPERP-311024 | USD | −0,3046000 | 0 | 0,9802102 | 1,3198 | −1,2848102 |

Netto ist die Differenz der kumulierten realisierten Beträge zuzüglich
Funding und abzüglich der beiden anteiligen Gebühren. Slippage steckt
bereits im Fillpreis. Der Geldwert eines Preiswechsels ergibt sich
getrennt aus vorzeichenrichtiger Menge mal Kontraktgröße mal Preisänderung.
In Episode 8 von UP ergibt das −0,4200 USDT. Die Differenz der
[kumulierten Kontowerte](../../../src/ops/bounded_peaktrade_system_composition_v1/xperp_paper_episode_outcome_v1.py)
ist −0,4199999999999999999999999995 USDT. Der Leser bewahrt die Abweichung
von 5 × 10⁻²⁸ USDT und prüft beide Rechnungen exakt. Kein Toleranzwert
wird ergänzt. Die offenen Nachfolger und die zwei Kontowährungen bleiben
getrennt.

**Drei unterschiedliche Größen von jeweils fünf Basispunkten.** In den 57
Episoden war der Gebührensatz am jeweiligen Umsatz 0,0005. Der kalkulierte
halbe Spread von fünf Basispunkten für die damalige MA-Forschung stammt
aus [62253c50e](../../../config/research/github_scheduled_offline_research_v1.json).
Die Toleranz von ebenfalls fünf Basispunkten stammt aus
[ab25a5a8b](../../../src/experiments/scheduled_spread_gap_v1.py).
Das damalige Forschungsmodell enthält außerdem zehn Basispunkte Gebühr
und fünf Basispunkte Slippage. Die Originalabrechnung verwendet die
jeweils belegten Fills. Aus den Modellwerten entsteht kein neuer
Standard für andere Instrumente.

## Warum neun Wiederholungen abgelehnt wurden

Die spätere öffentliche Messung bezieht sich auf den halben Spread
relativ zur Mitte. Sie ergibt sich aus 10 000 × (Ask − Bid) / (Ask + Bid)
in Basispunkten. Die 57 Quittungen betreffen 47 unterschiedliche Ticks,
zehn bei UP und 37 bei BTW. Bei UP überschritt die absolute Abweichung
neunmal die Toleranz, bei BTW nie. Eine öffentliche Quote belegt
keine ausführbare Menge.

Das damalige `REALITY_GAP_GATE` ordnete den neun Fällen jeweils einen
Fehler der gemessenen Variante 20/50 zu. Anschließend wies die
[Suchregel](../../../src/experiments/canonical_advanced_search_v1.py)
eine Wiederholung ohne neuen Prüfgrund ab. Die Rückmeldung an
`SELF_LEARNING_META` bewahrt den bisherigen Versuch, seine Fehlerkennung,
die Regel, den Zeitpunkt, die Begründung und die Folgevariante 30/50.
Die 48 anderen Messungen blieben erhalten. Ein neuer unabhängiger Zeitraum
oder ein bestätigter Messfehler ist als Anlass für eine erneute Prüfung
hinterlegt. Die Rückmeldung setzt keine Prognose, fügt keine Stichprobe
hinzu und löst keine Wiederholung aus.

Die bisherigen Fensterpaare 5/50, 20/50 und 30/50 bezeichnen
Beobachtungszahlen der historischen Suche mit Startwert 42. Sie dienen
zur Identifikation der Ursprungsversuche. Die Gebühren-, Spread- und
Fensterwerte sind dadurch für die heutige Entscheidung nicht kalibriert.

## Was vollständig zurückgelesen wurde

| Belegart | Zahl | Verwendung |
|---|---:|---|
| Lieferdiagnosen | 16 | Vier Laufgruppen mit je vier Rollen |
| Reguläre Lernfälle | 57 | DDO und tatsächliche frühere OPT-Verwendung |
| Ausführung und Kosten | 57 | Lernweg B über die Originale |
| Abweichungsbelege | 57 | Paper-Vergleich, öffentliche Quote und Suchentscheidung getrennt |
| Nur geplante Varianten | 4 | Zwei Paare aus Plan 11, keine Messung |
| Versuchsbelege | 228 | 57 Core-Fälle und 171 MA-Messungen |
| Fehlerbelege | 9 | Bindung an den jeweils betroffenen Versuch |
| Prozessereignisse | 388 | 171 unvollständige Versuche, 105 bekannte Anfragen, 57 Vertagungen, 42 Datenlücken, 9 Duplikate, 3 Abhängigkeiten und 1 Ausstiegsveto |
| Rückmeldungen | 8 821 | Je 4 272 zu Risiko und Portfolio, 106 Merkmalprüfungen, 57 Suchentscheidungen, 57 Quotes, 48 Originale und 9 Fehlstellen |
| **Bestätigungen** | **9 637** | Je eine pro Belegart und Kennung |

Die 9 637 Datensätze bilden zusammenhängende Nachweise zu denselben
Fällen. Sie erhöhen die Fallzahl nicht. In allen 57 Lernzuständen bleiben
Entscheidungs- und Wirtschaftslabel `UNKNOWN`. Der reguläre
Forschungseingang belegt die damalige technische Verwendung. Die
heutige Rücklesung beweist weder einen selbstständig gestarteten
Forschungslauf noch einen Vorteil der Gegenposition.

## Speicherung und Wiederaufnahme

Der Leser verwendet das [isolierte Journal aus Schritt 22](../../../src/experiments/double_play_offline_cycle_v1.py)
mit eigenem Inhaltstyp. Ein eigens erzeugtes privates Verzeichnis nimmt
genau einen vollständigen Bestand auf. Vor dem Bestätigen werden
Dateiinhalt, Rechte, Version, Zielpfad und externe Bindung geprüft.
Die erste atomare Speicherung enthält die Belege. Erst nach Rücklesen
wird die Bestätigung atomar gespeichert und erneut gelesen. Unterbrechung
dazwischen lässt den vollständigen Bestand unbestätigt liegen. Der nächste
Aufruf mit demselben Bestand schließt die Bestätigung ab. Ein anderer
Bestand erfordert ein eigenes Journal. Es gibt keine automatische
Reparatur beschädigter Dateien und keine Ausführung aus der Vorprüfung.

Die [Tests](../../../tests/ops/test_double_play_learning_intake_v1.py)
decken unter anderem Prozessende, konkurrierende Sperre, erneute
Zustellung, vertauschte Eltern, manipulierte Bestätigungen, unzulässige
Rechte, beschädigte Dateien und Umleitung ab. Getestet ist die
Wiederaufnahme nach Prozessabbruch. Ein physischer Stromausfall wurde
nicht erprobt. Das temporäre Journal ist kein dauerhaftes Archiv.
Die portable Fassung enthält Belege, Einzelbestätigungen und Sammelbeleg.
Sie lässt sich ohne das ursprüngliche temporäre Verzeichnis prüfen.

## Wiederholung und Grenzen

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_learning_intake_v1 "$ARCHIV"
```

Der Aufruf ohne Zusatzoptionen liest die Originale und gibt die
Einzelfallübersicht aus. Der vollständige Abgleich benötigt das
Prüfarchiv, die benachbarten Zeitbelege, die Originale in den lokalen
Slot- und Forschungsablagen sowie die historischen Git-Objekte.
Mit `--trusted-batch` und dem extern bestätigten Bestandsdigest entsteht
ein privates Prüfjournal. `--resume` benennt dessen vorhandenes Verzeichnis.
`--snapshot` ergänzt die Ausgabe um den bestätigten Bestand. Die
Funktion `archived` liest aus der dekomprimierten portablen Fassung
eine Belegart und ihre Kennung gegen den externen Archivdigest.

| Nachweis | SHA-256 des Inhalts |
|---|---|
| Bestand | `c5f490e0eb51eb2964bc638f458a188ba0c73752121aa96bf261eb9e26aef057` |
| Einzelfallbericht | `a85e99f93d96173fe3c52d80871bfe43861a1d7ce941bc7f8da55d935f9e3967` |
| Bestätigung | `33156c9a787b980eb876e2043ebaead8d0c30d165c64715bdd3d99d53acd8e93` |
| Portable Fassung | `edb55cd8c563c272ce66e0522dca41c31ea3229eb2f5b1aa769265b83826676d` |

Der Status bleibt `BLOCKED_PENDING_INDEPENDENT_18_21`. Eine vorab
registrierte, unabhängige Folgemessung fehlt. Historische Nachweise
starten daher null Aufträge. I08 ändert weder aktive Empfänger und
Dienste noch Modellablage, Konten, Handelsregeln oder Schutzschalter.
