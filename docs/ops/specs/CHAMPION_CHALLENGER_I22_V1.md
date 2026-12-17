---
docs_token: DOCS_TOKEN_CHAMPION_CHALLENGER_I22_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I22 · Wann ist ein Challenger vorzuziehen?

**171 historische Urteile ließen sich aus beiden Messseiten reproduzieren.
20 Kandidaten lagen nach der Forschungsmetrik vorn. Keiner bestand die
Robustheitsprüfung. Der Champion blieb in allen Berichten unverändert.**

## Auftrag und Herkunft

Nach [I21](COMPARISON_I21_V1.md) auf `a95776bef` folgt hier Phase 6
des [Masterplans](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
ab Zeile 714. Der [SL06-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL06-CANONICAL_CHAMPION_CHALLENGER_V1.original.txt)
überlässt SL05 die Vergleichbarkeit. Er verlangt eine Empfehlung für die
Forschung und den Erhalt des Champions. Die Versuchsrolle bezeichnet im
Messpfad die ausdrücklich benannte Referenz des Suchauftrags. Daraus folgt
keine Aussage über die aktuell installierte Handelsstrategie.

Die übernommene Revision `9397d04a3` enthält bereits den Zugriff auf das
falsche Empfehlungsfeld. `6f6ff7bf6` ergänzte die Rechteprüfung,
`613eb764a` die Prüfung der ursprünglichen Rückgabe und `b78a78e26`
die Bindung der Robustheit. I21 wiederholt Paarprüfung und Rangbildung
und prüft den nativen Score gegen die Equity. Ein früherer Ursprung der
Lücken ist damit nicht datiert.

## Vom Auftrag zum Urteil

1. Der [DDO-Forschungslauf](../../../src/experiments/offline_ddo_research_cycle_v1.py)
   benennt genau einen Ausgangskandidaten aus den ursprünglichen Parametern.
   Bisher wurden beim Wiederöffnen von `baseline.json` Kandidat und
   Messung übernommen und der Robustheitsbericht verworfen. Jetzt zählen
   die ursprüngliche Suchidentität, Hypothese, Parameterregion, Referenz,
   Strategie, Instrument, Daten- und Konfigurationshash. Die Belegzeit liegt
   zwischen Ausgangssuche und erster Folgesuche. Der Robustheitsbericht
   muss zur Referenz, zur Richtlinie und zum Digest der Beobachtungen
   passen. Die spätere Leseprüfung rekonstruiert den einzelnen Suchpunkt
   aus dem gebundenen Auftrag und vergleicht den Messdigest mit dem Ergebnis.
2. Die [native Messung](../../../src/experiments/canonical_native_research_measurements_v1.py)
   liefert je Rolle den Score aus der vollständigen datierten Equity vor
   Funding. Es gilt Mittelwert der einfachen Renditen geteilt durch ihre
   Stichprobenstandardabweichung ohne Annualisierung, bei konstanter Reihe
   null. Das ist weder ein Kontogewinn noch eine unabhängige Bestätigung.
   Die Messung bindet Gebühren, Slippage, Fundingmodell, Split, Risiko und
   Portfolio. Die Echtheit der Marktquelle bleibt ungeprüft.
3. [SL05](../../../src/experiments/canonical_comparison_ssot_v1.py)
   prüft jedes Paar und die gemeinsame Rangfähigkeit der zugelassenen
   Gruppe. Abgewiesene Kandidaten bleiben mit Grund außerhalb der Rangliste.
   Im [Archivpfad](../../../src/experiments/learning_research_chain_readback_v1.py)
   müssen auch Marktuniversum, Horizont, Regimebezeichnung und Richtlinie
   übereinstimmen. Eine gleiche Bezeichnung wie `unstratified` beweist keine
   getrennte Bewertung unterschiedlicher Marktphasen. Der allgemeine
   SL06-Aufruf hat keine eigenen Regimemessungen. Das bleibt für Phase 8 relevant.
4. [SL06](../../../src/experiments/canonical_champion_challenger_v1.py)
   prüft getrennte Versuchskennungen und genau einen endlichen Score pro
   Rolle. Wahrheitswerte, Texte und nicht verlustfrei übertragbare ganze
   Zahlen scheiden aus. Jede Versuchsreferenz führt zur Identitätsprüfsumme.
   Die Auswertungskennung bindet nun auch Eingaben, beide Scoreseiten,
   Metrik, Zeitpunkt und Rangbeleg. Bei der Leseprüfung wird das Urteil
   einschließlich der eindeutigen Kandidatenkennung erneut berechnet.

| Vergleichbare Kandidaten | Gesamtempfehlung | Bevorzugte Kennung |
|---|---|---|
| Einer allein an der Spitze über der Referenz | CHALLENGER_RESEARCH_PREFERRED | genau diese |
| Mehrere gemeinsam an der Spitze über der Referenz | NO_CLEAR_WINNER | keine |
| Alle darunter | CHALLENGER_INFERIOR | keine |
| Alle gleichauf mit der Referenz | TIE_OR_INCONCLUSIVE | keine |
| Gleichauf und darunter gemischt | NO_CLEAR_WINNER | keine |
| Keine zugelassene Gruppe | REJECTED_COMPARABILITY | keine |

Für die Einzelurteile gilt der exakte Vergleich der expliziten Scores.
Die Kennung sortiert Gleichstände deterministisch. Sie entscheidet keine
fachliche Überlegenheit. Eine neue ökonomische Toleranz wurde nicht eingeführt.

## Was beim Verbraucher ankommt

Bei festem Kandidatenscore 1,05 hatten auf I21 die Referenzwerte 1,00
und 1,01 dieselbe Auswertungskennung. Bei 2,00 wechselte das Urteil von
bevorzugt zu unterlegen. Alle drei Varianten lieferten dieselbe Rückgabekennung
`opt.exp_ev.668f24b06828acc3966e4247e5e0e7d7b75285fe`. Im Vorschlag und
in der Rückgabe stand für die Empfehlung jeweils `None`. Der Erzeuger
lieferte `research_recommendation`, die beiden Leser fragten nach
`overall_disposition`. Die Kennung der Ebene berücksichtigte die Bewertung
nicht.

Die [synthetische Optimierung](../../../src/experiments/canonical_optimization_universe_experiment_plane_v1.py)
bindet die Bewertung und gibt das tatsächliche Urteil weiter.
Die [Rückgabe](../../../src/experiments/canonical_optimization_experiment_evidence_v1.py)
prüft Vorschlag, Kandidatenreferenz, SL04, SL06 und Rechte bei Aufbau und
die gespeicherten Belege beim Lesen. Auch das Umhängen einer gültigen
Bewertung an eine andere Ebene mit neu berechneten Prüfsummen scheitert.
Die getrennte föderierte Projektion bleibt unverändert.
Im [Meta-Eingang](../../../src/experiments/canonical_meta_learning_ingest_v1.py)
steht das jeweilige Urteil jetzt im Muster. Im Test über M4 bis M8 wechseln
die Beleg- und Rückmeldungskennungen. Die Priorität bleibt bei beiden
Urteilen `PRIORITIZE_RESEARCH_EXPERIMENT`. Der Test weist weder einen
geänderten Suchlauf noch numerisches Lernen nach.

Die [Vorbereitung](../../../src/experiments/canonical_research_prepared_execution_v1.py)
bindet Kandidat und gemessenen Referenzscore beim Start. Der Wiederanlauf
prüft diese Bindung vor dem Schreiben, auch bei einem Prozess ohne Messanbieter.
Die [Sitzung](../../../src/experiments/canonical_native_research_session_v1.py)
vergleicht bei Wiederverwendung den verfügbaren Champion mit dem archivierten
Urteil. Ältere vorbereitete Aufträge ohne die neue Bindung werden abgewiesen.
Auch eigenständige ältere Bewertungs- und Rückgabepakete ohne die neuen
Pflichtfelder sind keine aktuellen Belege. Es erfolgte keine Umschreibung.
Für die historischen Ein-Paar-Berichte ohne Vergleichseingaben gilt der
gesonderte Lesepfad unten.

Die [Shadow-Frage](../../../src/experiments/scheduled_research_evaluation_v1.py)
verlangt für neue Bewertungen genau die bevorzugte Kennung. Vergleichbarkeit,
ursprüngliche und ergänzende Robustheit bleiben eigene Bedingungen. Auch
bei Erfüllung lautet die Aktion HOLD. Die [Folgeentscheidung](../../../src/experiments/scheduled_research_decision_v1.py)
prüft zusätzlich die Systembelege. Der [Double-Play-Paarpfad](../../../src/experiments/double_play_challenger_v1.py)
nutzt nur die Paarstufe. Für die zwei in I21 untersuchten Paper-Sitzungen
bleibt die Rangfolge offen.

## Archiv und Gegenproben

Der [Archivprüfer](../../../scripts/ops/verify_champion_challenger_i22_v1.py)
prüft den gebundenen Bestand `f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded`,
Anfrage, Ergebnis und die drei ursprünglichen Messpakete je Fall.
Die Archivprüfung kontrolliert Bytehash, Ausführungsreferenz, Messung und
den ursprünglichen Bericht. Die Neuberechnung vergleicht Rollen, Scores,
Paarurteil, Reihenfolge, Dispositionen, Championzustand und Rechte.
Alte Kennungen, Referenzlisten und Integritätsfelder sind vom semantischen
Vergleich ausgenommen, weil sie nach der früheren Formel gebildet wurden.
Historische Robustheitszusammenfassungen erhalten dadurch keine neue Freigabe.

| Ergebnis aus 57 Fällen | Anzahl |
|---|---:|
| Bevorzugt | 20 |
| Gleichstand | 104 |
| Unterlegen | 47 |
| Referenzen mit BLOCKED | 57 |
| Kandidaten mit BLOCKED | 171 |

In allen 47 Fällen mit niedrigerem Score lagen die Werte direkt nebeneinander
im Gleitkommaformat. Beispielwerte sind −0,04567526391584752 und
−0,045675263915847523. Der Befund beweist keinen wirtschaftlichen Nachteil.
Die 171 Vergleiche teilen sich Referenzen und sind keine 171 unabhängigen
Marktversuche. Die 20 Präferenzen sind keine Promotionen.

```sh
./scripts/pt -B -m scripts.ops.verify_champion_challenger_i22_v1 "$ARCHIV"
./scripts/pt -B -m pytest -q tests/experiments/test_champion_challenger_i22_v1.py
```

Der Inhaltsdigest der Auswertung lautet
`e54e36c808d9cb720f0ebcfdaa3a0e2cbda74cc0887cfad309e00d274f7eff89`.

Die [44 I22-Tests](../../../tests/experiments/test_champion_challenger_i22_v1.py)
decken auch sechs Reihenfolgen je gemischter Gruppe, abweichende Zeiten,
Belege und manipulierte Rückgaben ab. Der [Wiederanlauftest](../../../tests/experiments/test_research_preflight_recovery_v1.py)
aus `9397d04a3` erwartete eine Replikationssperre, bevor der gespeicherte
Gap zeitlich verfügbar war. Seit `9f79479bd` greift zuerst die Zeitprüfung.
Der Test belegt nun beide Sperren zu den jeweils passenden Zeitpunkten.
Die [Rechtetests](../../../tests/experiments/test_offline_learning_permissions_v1.py)
verwenden die erweiterte Kennungsformel.

Über die gezielt ausgeführten Gruppen bestehen 1 230 von 1 259 verschiedenen
Tests einschließlich aller 37 Tests der geplanten Lernabläufe. Wiederholungen
sind einmal gezählt. Wie auf I21 bleiben 28 Fälle wegen
`TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING` und der ältere Vergleich von
`durable_state_v1.py` mit der akzeptierten Master-V2-Quelle offen.
Die lokalen Siegel binden die neuen Inhalte. Der Vergleich mit der
geschützten Basis bleibt für acht Module und das Lernmanifest gesperrt.

## Was noch folgt

Die Zuordnung folgt den Abschnitten 22, 23 und 25 des Masterplans.
Die I-Nummern sind die fortgeführte Arbeitsreihenfolge.

| Schritt | Zu belegende Wirkung |
|---|---|
| I23 · Reality Gap | Erwartung mit späterer Messung verbinden und die nächste Verwendung nachweisen |
| I24 · Marktphasen | Ergebnisse je tatsächlich bekannter Marktphase trennen |
| I25 · Portfolio | Gemeinsame Zeitbasis, Wechselwirkungen und Kapitalbezug prüfen |
| I26 · Automatisierter Offline-Ablauf | Suche, Messung, Speicherung und nächste Hypothese durchgängig belegen |
| I27 · Meta-Lernen | Einfluss früherer Versuche auf die nächste Forschungswahl messen |
| I28 · Optionale erweiterte Suche | Zusatznutzen gegenüber der bisherigen Suche prüfen |

Vier Kernphasen bleiben bis zur Prüfung des ersten geschlossenen Kreises.
Die letzten beiden sind für diesen ersten Nachweis optional. Zusätzlich
bleiben die unabhängige Gesamtabnahme, der Rückweg aus Shadow und Paper,
die Zuordnung zur ursprünglichen Handelsentscheidung und der Nachweis
einer Verbesserung offen. [I15](DOUBLE_PLAY_ACCEPTANCE_I15_V1.md) erfasste
76 Zeilen mit Überschneidungen. Diese historische Zählung wurde hier nicht
neu abgenommen. Weder ein Prozentwert noch eine feste Zahl weiterer Commits
lässt sich aus der Phasenfolge ableiten.
