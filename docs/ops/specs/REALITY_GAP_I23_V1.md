---
docs_token: DOCS_TOKEN_REALITY_GAP_I23_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I23 · Erwartung, Messung und nächste Forschungsentscheidung

Stand 18.12.2026 auf [I22](CHAMPION_CHALLENGER_I22_V1.md), Basis `3800bbd6a`.
In 57 archivierten Versuchen lässt sich die spätere Messung bis zur
dritten Versuchsauswahl verfolgen. Neun Ablehnungen verschärften die
Wiederholungsregel für den bereits gemessenen Kandidaten. In keinem Fall
wechselte dadurch der nächste Kandidat. Eine Verbesserung bleibt offen.

## Herkunft und Bedeutung

[Master § 12](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
fordert den Vergleich mit späteren Beobachtungen und verbietet die unmittelbare
Anpassung produktiver Kostenmodelle. Der
[Vertrag SL07](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL07-CANONICAL_REALITY_GAP_STORE_V1.original.txt)
konkretisiert sieben Größen. Turnover, Drawdown, Sharpe und Ablehnungsquote
sind weitere Beispiele des Masters ohne eigenes Feld in SL07 V1.
Der eingefrorene Stand `9397d04a3` belegt vorhandenen Code.
Die ursprüngliche Entstehungsrevision ist damit nicht bestimmt.

| Spur | Fachlicher Beitrag |
|---|---|
| `f64b48413`, `adf345932` | Paarweise Rückmeldungen, unveränderter Kenntnisstand beim Wiederholen, Kostenfrage an F2 |
| `468600b6b`, `6f6ff7bf6` | Trennung der Testbelege vom allgemeinen Lernen und Beschränkung der Rechte |
| `117352ac0`, `ab25a5a8b` | Öffentliches ETH-Buch, danach geplante Messung am ausgewählten Kontrakt |
| `427b98373`, `9f79479bd` | Double-Play-Abgleich und obere Zeitgrenze für Meta und Suche |

Der [Vergleich](../../../src/experiments/canonical_reality_gap_store_v1.py)
bindet die vollständige Versuchsidentität, Messdefinition, Schwellenregel,
Quellen, UTC-Zeit und mindestens eine eindeutige Größe. Erwartung und
Messung müssen dieselbe angegebene Einheit verwenden. Die fachliche
Gleichheit von zwei beliebigen zugelieferten Werten lässt sich aus einem
Einheitennamen oder einer Prüfsumme allein nicht ableiten.

| Größe | Bindung und Aussage |
|---|---|
| `fee` | Gebührenmodell des Versuchs, ein Rabatt kann negativ sein |
| `slippage` | Slippage-Modell, mit Vorzeichen entsprechend der Messdefinition |
| `funding` | Funding-Modell, Zahlungen und Gutschriften bleiben unterscheidbar |
| `fill` | Explizite Messung, bei Einheit `ratio` im Intervall von 0 bis 1 |
| `latency` | Nichtnegative Dauer in der gelieferten Einheit |
| `spread` | Nichtnegative Breite, im belegten öffentlichen Pfad halber Spread in Basispunkten je Ausführungsseite |
| `pnl` | Vorzeichenbehaftetes Ergebnis mit expliziter Einheit, ohne automatische Netto- oder Kontozuordnung |

`RESEARCH` kennzeichnet die Erwartung. Die Herkunftsangaben `SHADOW`,
`PAPER_EXCHANGE`, `TESTNET`, `LIVE` und die spätere Erweiterung
`RESEARCH_PUBLIC_QUOTE` erteilen keine Rechte. Für den speziellen
ETH-Shadow-Pfad gilt dessen eigene Belegprüfung. Der allgemeine
Kampagnenpfad weist die als I17 gekennzeichnete Shadow-Quelle auch bei
geändertem Oberflächenlabel ab.

## Vom Eingang bis zum erneuten Lesen

1. **Grenze.** Auf I22 ergaben 0,1 und 0,4 bei Toleranz 0,3 durch
   binäre Subtraktion eine Ablehnung. Jetzt entscheidet der exakte Abstand
   der serialisierten Dezimalwerte. Gleichheit ist zulässig. Eine
   Überschreitung in beliebiger Richtung genügt für
   `REJECTED_REALITY_GAP` und `REALITY_GAP_GATE`. Die Differenz bleibt
   eine vorzeichenbehaftete V1-Diagnose. Unmögliche Kalenderdaten,
   nicht endliche Differenzen, Wahrheitswerte und verlustbehaftete
   Ganzzahlkonvertierungen werden abgewiesen.
2. **Versuch und Speicherung.** Eine negative Toleranz hinterließ auf I22
   bereits einen SL02-Versuch. Der [Offline-Ablauf](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
   prüft die Messung zuerst gegen den vorab berechneten Originalversuch.
   Es folgen Versuch, SL07 und gegebenenfalls SL03. Fehlende Messung bleibt
   bei expliziter Zulassung unvollständig. Der [Speicher](../../../src/experiments/canonical_reality_gap_store_persist_v1.py)
   prüft kanonische Bytes und Kennung, verweigert symbolische Verweise am
   Speicher, Datensatzordner und Ziel und akzeptiert identische konkurrierende
   Schreibversuche. Die Prüfung umfasst keine gemeinsame Transaktion der
   drei Speicher und keinen physischen Stromausfall.
3. **Wiederaufnahme.** Auf I22 bestanden ein widersprüchliches Schritturteil
   und eine falsche Speicherkennung die Prüfung nach erneuter Versiegelung.
   Jetzt werden Messung, Referenz, Urteil und gemeldete Speicherkennung
   nachgerechnet. Die Schleifenidentität enthält bei vorhandener Messung
   deren Kennung. [Start und Vorbereitung](../../../src/experiments/canonical_research_prepared_execution_v1.py)
   binden die Eingaben. Auch bei neuer Suchzeit wird ein geänderter
   Messwert vor Wiederverwendung des Archivs abgewiesen. Die
   [Folgesuche](../../../src/experiments/canonical_native_research_session_v1.py)
   gleicht die gespeicherten Ablehnungen mit SL03 nach Versuch,
   Erstellungszeit und Belegen ab.
4. **Späte Messung.** Die [Kampagne](../../../src/experiments/campaign_reality_gap_return_v1.py)
   prüft vor dem ersten Schreiben beide Rollen, Originalpakete und
   Parameter. Aus gespeichertem Plan, Messung und Empfangszeit rekonstruiert
   sie Quittung und Fehler. Die zeitliche Auswahl wahrt Nanosekunden.
   Der [Meta-Eingang](../../../src/experiments/canonical_research_result_to_meta_input_v1.py)
   verlangt genau die aus den späten Messungen abgeleiteten Fehler.
   [Meta](../../../src/experiments/canonical_meta_learning_v1.py) prüft
   Versuchsidentität und Kenntniszeit zwischen Versuch und Auswertung.
   Die Kostenfrage zählt pro Kostenmodell nur beobachtete Werte oberhalb
   der Erwartung als Unterschätzung. Sie kann eine Untersuchung an F2
   auslösen. Eine solche Untersuchung ändert kein Modell.

**Kompatibilität.** Vorbereitete Versuche ohne Startbindung, neuere
Schleifen mit Bewertungsversion und eingebetteter Messung ohne zugehörige
Metadaten sowie späte Kampagnenpakete ohne Plan können bei der strikteren
Prüfung scheitern. Historische Daten wurden weder migriert noch umgeschrieben.

## Beleg aus dem Prüfarchiv

Der [I23-Prüfer](../../../scripts/ops/verify_reality_gap_i23_v1.py)
liest das örtliche Prüfarchiv und die ursprünglichen regulären und
wiederhergestellten Sitzungspakete. Aufruf im isolierten Checkout mit
`./scripts/pt -B -m scripts.ops.verify_reality_gap_i23_v1 "$ARCHIV"`.
Die Variable bezeichnet den Ordner des Prüfarchivs.

Seit I48 prüft I23 den Bezug der Prognose auf Schritt 11 und 13 und den
Bezug des Vergleichs auf Schritt 12. Der [Archivleser](../../../scripts/ops/prepare_double_play_forecast_loop_v1.py)
prüft den Originalvergleich und die gesondert gebundene Fassung mit dem
[I29-Leser](HISTORICAL_LEARNING_I29_V1.md). Er berechnet das Versuchsgedächtnis
aus den ursprünglichen Eingaben erneut und vergleicht den vollständigen
Bericht. Für die Zuordnung der Paper-Fälle bleibt der Originalvergleich
maßgeblich. Die sieben Quellbindungen werden weiterhin geprüft.

I23 vergleicht Anforderung, Kostenkonfiguration, Messbelege, Entscheidung,
[Originalantwort](../../../src/experiments/research_quote_evidence_v1.py),
Speicher, Meta-Eingang, Suchergebnis und tatsächlich gemessenen dritten
Versuch. Die öffentliche Antwort muss genau ein Buch des vorgesehenen
Instruments enthalten. Registrierung liegt vor dem Ereignis, Empfang
frühestens beim Ereignis und spätestens eine Minute nach Registrierung.

Gemessen wird `10000 × (Ask − Bid) ÷ (Ask + Bid)`. Von 57 Werten lagen
36 über und 21 unter der Erwartung von 5 Basispunkten. Bei der vorgegebenen
Toleranz von 5 Basispunkten blieben 48 innerhalb, neun führten zu je
einem Fehler. Es gab keinen Meta-Vorschlag. Die Quote belegt weder
tatsächliche Ausführung noch Slippage oder Gewinn.

Bei unveränderten übrigen Sucheingaben ergeben sich folgende Folgen für
den schon gemessenen Kandidaten. Die vier Varianten betreffen dieselben
57 Fälle.

| Eingaben neben dem Versuchsarchiv | Bereits gemessen | Zurückgestuft | Wiederholung ohne Grund gesperrt | Andere nächste Wahl |
|---|---:|---:|---:|---:|
| SL07 und SL03 wie archiviert | 48 | 0 | 9 | 0 |
| Nur SL07 | 48 | 9 | 0 | 0 |
| Nur SL03 | 48 | 0 | 9 | 0 |
| Keine der beiden Angaben | 57 | 0 | 0 | 0 |

Die Varianten sind kontrollierte Eingriffe in die Suchauswertung.
Ein isolierter SL03-Eintrag wäre als regulärer Meta-Eingang unzulässig.

Die separate [Paper-Diagnose aus Schritt 18](DOUBLE_PLAY_REALITY_GAP_V1.md)
wurde je Sitzung aus den gebundenen Eingaben und Büchern nachgerechnet
und mit dem damaligen Bericht verglichen. Alle 57 Verknüpfungen stimmen.
Das erste zulässige Buch 60 bis 65 Sekunden nach dem simulierten Fill
liefert den Nettounterschied zwischen Umkehr und Schließen in der
Quotierungswährung. Von 41 isoliert berechenbaren Fenstern erreichte die
Variante zwei mit Prognose. 39 bleiben Alternativrechnungen.
Sechs Fälle hatten keine Prognose, fünf waren verspätet, drei erforderten
nach früherem Veto einen neuen Pfad, einer hatte ein Ausstiegsveto und
einer erreichte das Sitzungsende. Der Abgleich verwendet bekannte Fälle,
keine unabhängige Stichprobe. Er reproduziert die damaligen Sitzungswerte
und ersetzt keine erneute Abnahme des historischen Quellbaums.

| Nachweis | SHA-256 des Inhalts |
|---|---|
| Schritt 12 | `f05e68da2f041a83905e108b6f8f3dc19ecca6a0f575559a7bf577f018f0aded` |
| Schritt 18 | `bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f` |
| I23 | `1e78c103f6b4e1b335b3013148e2b2030d7f1ca436dbecf7eb34dad65f1c1495` |

## Prüfstand und Grenzen

Die [81 I23-Tests](../../../tests/experiments/test_reality_gap_i23_v1.py)
bestehen. Hinzu kommen 179 bestandene fachliche Nachbartests, 37 Tests
der geplanten Lernabläufe, 48 Tests zu Wiederaufnahme und angrenzenden
Pfaden sowie 1 017 von 1 046 im breiteren Vergleich. Über alle Gruppen
bestehen 1 362 von 1 391 verschiedenen Prüfungen. Gezielte Wiederholungen
nach der letzten Korrektur sind einmal gezählt.

Dieselben 29 Testnamen blieben bereits auf I22 offen. 28 betreffen
`TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING` und einer den Vergleich
von `durable_state_v1.py` mit der akzeptierten Master-V2-Quelle.
Der Schutzvergleich gegen I22 bleibt für zehn Module und das Lernmanifest
gesperrt. Die lokale Inhaltsprüfung ist davon getrennt.

Bis zur Prüfung des ersten geschlossenen Kreises folgen I24 Marktphasen,
I25 Portfolio und I26 automatisierter Offline-Ablauf. Meta-Lernen I27
und erweiterte Suche I28 bleiben für diesen ersten Nachweis optional.
Offen bleiben insbesondere die unabhängige Abnahme, der Rückweg aus
Shadow und Paper, die Zuordnung zur ursprünglichen Handelsentscheidung
und der Nachweis eines wirtschaftlichen Vorteils.
