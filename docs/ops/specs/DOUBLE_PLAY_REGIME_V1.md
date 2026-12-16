---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_REGIME_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 19 · Regime, Schutz und Entscheidungsursache

**Archivprüfung vom 16.12.2026.** Der [Leser](../../../scripts/ops/prepare_double_play_regime_v1.py)
bindet die [57 Abweichungsbelege](DOUBLE_PLAY_REALITY_GAP_V1.md) über
deren externe Prüfsumme an die Originalfälle aus 06 bis 09 und die
[Buchfenster](DOUBLE_PLAY_COMPARISON_V1.md) aus 13. Er prüft lokal die
beiden zugehörigen Paper-Sitzungen. Der dritte frühere Eröffnungsversuch hat
keinen solchen Folgepfad. Die Wiederholung prüft alle Einzelzeilen gegen
den extern festgehaltenen Berichtsinhalt. Sie startet keine Sitzung.

## Historische und fachliche Grenzen

Der historische Master § 13 fordert die Zuordnung vor Kenntnis des
Ergebnisses. Die [SL08-Spezifikation](CANONICAL_REGIME_AWARE_EVALUATION_V1.md)
und ihr [Vertrag](../../../src/experiments/canonical_regime_aware_evaluation_v1.py)
geben die dokumentierte Trennung vor, wenn kein begründetes Mapping besteht.
Der Marktstatus aus dem Core und die mechanische Richtung **vor** der
Entscheidung bilden zwei getrennte Merkmale. Die zehn Forschungsfamilien
bleiben unbelegt. Ein späterer Gewinn liefert kein unabhängiges Bull- oder
Bear-Label. Es entsteht kein vollständiger kanonischer Forschungsdatensatz.

| Paper | Markt | Vorher | Entscheidungen | Wechsel | Vergleich Schluss gegen Halten |
| --- | --- | --- | ---: | ---: | ---: |
| UP | trending | bear | 196 | 5 | 60 |
| UP | trending | bull | 45 | 5 | 16 |
| BTW | ranging | bear | 88 | 1 | 87 |
| BTW | ranging | bull | 29 | 3 | 26 |
| BTW | trending | bear | 2 004 | 23 | 1 812 |
| BTW | trending | bull | 1 814 | 20 | 1 688 |
| BTW | volatile | bear | 96 | 0 | 86 |

Keine Zusammenlegung von USD und USDT. Je Gruppe sind Anzahl, Versuche,
Umsatz, Gebühren und Slippage der Wechsel ausgewiesen. Dies sind
Ereignisbeiträge. Für Rendite, Sharpe, Drawdown, Umsatz, Gebührenlast,
Slippage und Fehlerquote einer ganzen Strategie je Forschungsregime fehlen
die entsprechende Abgrenzung und ein vollständiger unabhängiger Verlauf.
Die Felder bleiben leer. Überlappende Fenster sind keine unabhängigen Trades.

## Kette und Einzelkontrollen

1. Beide Originaleröffnungen kamen aus einer bestätigten Short-Richtung.
   Die Eingaben aus 06 enthalten drei Überlebensquoten von je 0,8 und
   einen Liquidationspuffer von 0,2. Der angenommene Bruttovorteil von
   0,02 abzüglich zweimal 0,0005 Gebühren, zweimal 0,0002 Slippage und
   0,0001 Funding ergibt 0,0185 als historischen Nettoanteil. Die 21
   archivierten Varianten pro Eröffnung zeigen unter anderem, dass
   fehlender Bruttovorteil die Überlebensprüfung und damit die Eignung
   blockierte. Die Werte sind historische Annahmen ohne neue Gültigkeit.
2. Die [Auswertung](../../../src/experiments/double_play_regime_v1.py)
   verbindet jede Episode mit der vorigen Buchung, prüft Eingangszeit,
   Gültigkeit und die abgeschlossene Minutenkerze. Die 60 Sekunden hier
   sind die Kerzenlänge. Die [Mechanik](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_scope_watch_v1.py)
   aus `2395a557da` verwendet Markpreis mal damaliger relativer Volatilität
   als Distanz. Die Referenz folgt bei Short dem Minimum und bei Long dem
   Maximum. Bei Gegenbewegung mindestens in Höhe der Distanz wechselt
   die Richtung. Der auslösende Markpreis wird neue Referenz, auch bei
   späterem Fill. Snapshot, Seite und Referenz werden zur Folgezeile geprüft.
3. 4 215 Halteentscheidungen und 57 Ausstiege. In allen 4 272 Schritten
   blieb die Bestätigung unverändert. Die Beobachtung war im
   Bestätigungspfad als Duplikat markiert. Es gab keine neue Bewertung
   von Survival oder Suitability. Die Kontrolle aus 07 änderte allein
   das Invalidierungssignal. In allen 57 Fällen wurde aus Ausstieg
   Halten. Das belegt die Ursache der Ausstiegsentscheidung. Die
   Gegenposition benötigt eine eigene Begründung.
4. Das wirtschaftliche Kontrollfenster vergleicht dieselbe alte Menge
   bei sofortigem Schluss und späterer Glattstellung am Endbuch.
   3 775 zeitgerechte Paare tragen den Wert Schluss minus Halten.
   Bei Wahl Halten kehrt sich das Vorzeichen für den Beitrag der Wahl um.
   497 Fälle bleiben offen. Bei verzögerter Buchung gilt die Zeitbasis
   aus 13. Das Fenster misst keinen optimalen Auslösezeitpunkt.
   Der Beitrag der neuen Seite, die 41 Prognoseabweichungen, Markt,
   Buchausführung und Kosten aus 18 bleiben davon getrennt.
5. Bei UP gab es vor acht der zehn Buchungen 209 abgewiesene Versuche.
   201 betrafen den Spread, sieben Spread und Slippage zusammen und einer
   allein Slippage. Die nachträgliche Prüfung am letzten Paket bestätigte
   sieben Wechsel. Bei Nr. 7 ergab sie nach 77,766 Sekunden eine
   Gegenbewegung von rund 0,0002 unter der neuen Distanz von 0,0002244.
   Die Nachprüfung hätte abgelehnt. Die tatsächliche Paper-Buchung und
   deren Bestätigung bleiben erhalten. Bei BTW gelangen 47 Wechsel beim
   ersten Versuch. Der Zeitversatz vom Markereignis bis zum Fill umfasst
   auch Wartezeiten und ist keine reine Ausführungslatenz.

## Schutz und spätere Verwendung

Die letzte bekannte Buchung liefert das Eigenkapital abzüglich ihres
alten offenen Ergebnisses. Hinzu kommt die signierte Kontraktzahl mal
Kontraktfaktor mal Differenz zwischen aktuellem Mark und Einstiegspreis.
Das Hoch beginnt beim rekonstruierten Kapital vor dem Eröffnungsfill
und wächst nur mit bereits beobachteten Werten. Die Differenz zum Hoch
geteilt durch das Hoch ergibt punktuell maximal 9,1391 % für UP und
9,8201 % für BTW. Zwischen den Punkten bleiben Lücken. Weder der alte
Standardwert null noch eine Grenze von 25 % werden als Regel eingesetzt.

Der [Host](../../../scripts/ops/scheduled_test_slots_v1/host.py) bindet
den gesonderten Preflight-Beleg an Shadow 1 und 4. Für Paper 2 und 5
liegen hier kein entscheidungsgebundener Schalterbeleg und keine
unabhängige Gefahrenreferenz vor. Normaler Sicherheitsmodus und
Einstiegserlaubnis im Entscheidungseingang ersetzen beides nicht.
Eine Spread-Sperre ist kein Kill-Switch-Beleg.

Die [Vertragstests](../../../tests/ops/test_double_play_regime_v1.py)
prüfen getrennt belegten Zustand und Antwort, unabhängige Referenz
zur selben Entscheidung mit gültiger Zeit in Unix-Mikrosekunden,
tatsächlich blockierte Aktion und bezifferbare Wirkung. Stopp bei Gefahr
ist berechtigt, Stopp ohne Gefahr ein Fehlalarm. Freigabe trotz Gefahr
ist ein Versäumnis, Freigabe ohne Gefahr korrekt. Für den signierten
Schaden gilt Netto bei Erlaubnis minus Netto bei Sperre bei allein
geänderter Durchsetzung. Die Quellen müssen vor Übergabe unabhängig
authentifiziert sein. Für die Archivfälle bleibt jedes Urteil offen.
Keine Schutzänderung, kein Training, keine Übernahme ins Handelssystem.

## Wiederholung

Im Entwicklungsstand mit der Shellvariablen `A` für das lokale Prüfarchiv ausführen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_regime_v1 "$A"/Schritt-06-Pruefbelege*.json "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-13-Einzel*.gz "$A/Schritt-18-Abweichungsbelege-2026-12-16.json.gz" --trusted-gaps bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f \
  --verify "$A/Schritt-19-Regime-und-Entscheidungen-2026-12-16.json.gz" \
  --trusted-regime a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca
```
