---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_STRATEGY_EVIDENCE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 37 · Strategieforschung getrennt bewerten

17.12.2026 · Entwicklungsstand vor dieser Ergänzung 3319ed215.
Der [Leser](../../../scripts/ops/prepare_double_play_strategy_evidence_v1.py)
bindet die Einzelbelege 32, 34, 35 und 36 per SHA-256, öffnet lokale
Originalpakete und schreibt ausschließlich die Auswertung auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_strategy_evidence_v1 "$ARCHIV"
```

## Herkunft und Versionsgrenze

Blueprint 07, Zeilen 199–223, SHA-256
`f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
790810692 vom 08.12.2025 fügte sechs Forschungsmodule hinzu, darunter
El Karoui, Ehlers, Bouchaud, López de Prado und Gatheral/Cont.
Armstrong ist ausgeklammert. Bollinger existierte bereits. Die sieben
hier geprüften Ideen stammen aus mehreren Entwicklungsständen.
Eine einzige ursprüngliche Liste bleibt offen. Die heutigen Strategiequellen
waren bereits in der eingefrorenen Basis 9397d04a3 vorhanden. Für die
untersuchten Strategiequellen und das Eignungsregister ergab der Vergleich
zwischen e34039a59 und 3319ed215 keine Änderung. Die Parameter sind
historische Vorgaben. Eine Optimierung für aktuelle Minuten ist unbelegt.

## Der belegte Weg zur Buchung

Serie 8372691855028772 auf e34039a59. Der Bewegungsscore 0,9982100238663485
für UP entstand aus Volatilität und Spanne und führte zu Rang zwei.
Die [Auswahl](DOUBLE_PLAY_SELECTION_EVIDENCE_V1.md) enthielt keinen
zusätzlichen Strategiebonus. Ein späterer Filterwert kann sie nicht erklären.

- Die Paper-Eröffnung verbindet die Prüfsummen von Richtungsentscheidung,
  Überlebensprüfung und Eignung. Für Short im Trend blieb allein
  strat-momentum-v1 übrig. Das [Register](../../../src/ops/master_v2_replay_configuration_v1.py)
  führt beide Seiten mit Priorität 10 und Wert 0,75. Die
  [Reihenfolge](../../../src/trading/master_v2/suitability_binding_v1.py)
  nutzt Priorität und Kennung. Der feste Wert belegt keine Trefferquote.
  Der Entscheidungsbeleg führt über den Short-Auftrag zur simulierten
  Verkaufsbuchung über 32 Kontrakte × 10 UP × 0,0766 = 24,512 USDT.
  Gebühr 0,012256 USDT. Das ist keine Ausführung von Momentum V2.
  Die zehn folgenden Wechsel bleiben eigene Entscheidungen.
  DATA in Paper 5 endete vor dem ersten Fill.
- In Shadow 1 und 4 wurden alle 2.130 und 1.546 Ledgerzeilen und die
  Verknüpfungen der 12 und 22 simulierten Fills geprüft. Der
  [Klassifikator](../../../src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/feature_regime_pipeline_v2.py)
  prüft der Reihe nach den Betrag der Änderungsrate ab 0,004 mit Stärke
  ab 0,08, dann Spanne ab 0,01 bei Betrag unter 0,002, dann Schwankung
  ab 0,01. Die Eingangsmerkmale sind gespeicherte Werte. Alle 3.673
  warmgelaufenen Zuordnungen stimmen, 1.564 davon bleiben unklassifiziert.
  Drei Fälle haben zu wenig Historie. RSI ist hier kein eigenes Kriterium.
  Belegt ist Master V2 mit Double Play. Eine gemeinsame Entscheidung der
  sieben Ansätze ist in diesen Belegen nicht nachgewiesen.

## Eingaben und wirksame Werte

Der [Prüfkern](../../../src/experiments/double_play_strategy_evidence_v1.py)
liest ausschließlich die letzte Ausgabe des jeweils vorliegenden Fensters
für die Attributionsprobe. Ausgabezeit und Quellenzeit sind getrennt.
Für UP vor Auswahl enden beide Markreihen bei 0,0791 USDT in der
00:47-UTC-Minute. Empfang 00:48:43,180131, Auswahl 00:49:03.

1. [El Karoui](../../../src/strategies/el_karoui/vol_model.py) nimmt
   einfache Renditen, exponentiell gewichtete Standardabweichung mit
   Spanne und Mindestzahl 20, Mittel über bis zu fünf Werte und Faktor
   √252. Diese Skalierung ist keine validierte Jahresvolatilität für
   Minuten. Das Perzentil zählt strikt kleinere Werte über höchstens
   252 Zeilen. Mindestens 20 gültige Schätzungen sind erforderlich.
   Fehlende Schätzungen zählen im Nenner mit. Unter 0,30 liegt das
   niedrige Regime, über 0,70 das hohe. Nur das hohe schaltet auf Flat.
   Das Volatilitätsziel 0,10 bestimmt diese binäre Ausgabe nicht.

   | Markpreise | gültig | kleiner | Original | nur gültige als Diagnose | Ausgabe |
   | ---: | ---: | ---: | ---: | ---: | --- |
   | 61 | 41 | 40 | 40/61 = 0,65574 | 40/41 = 0,97561 | Long |
   | 99 | 79 | 78 | 78/99 = 0,78788 | 78/79 = 0,98734 | Flat |

   Damit reicht die Behandlung des Anlaufs aus, um den Gegensatz in
   dieser Probe zu erklären. Die Diagnose ändert die Formel im System
   nicht. Auch die Schätzwerte selbst variieren mit der Vorgeschichte.
2. [Ehlers](DOUBLE_PLAY_EHLERS_V1.md) hat vor Auswahl weniger als 100
   Werte. Die Nullserie bleibt ohne Aussage. Bei allen 88 Buchungen
   reproduziert der Vergleich von Schluss und Super Smoother mit Periode
   sechs die Originalfunktion auf jeweils 104 finalen Handelsminuten.
   Long oder Flat bleibt getrennt von der zusätzlichen Short-Annahme in
   Schritt 34. 19 von 40, 20 von 59 und 25 von 56
   Wenden wurden vor der nächsten Gegenwende zugeordnet. Die gemessene
   Filterverzögerung lag bei null bis zwei Minuten. Das ist keine
   Ausführungszeit.
3. [Bouchaud](../../../src/strategies/bouchaud/bouchaud_microstructure_strategy.py)
   erhält die summierten sichtbaren Kontrakte aus [32](DOUBLE_PLAY_MARKET_FLOW_V1.md).
   Mittel aus (Geldmenge − Briefmenge) / Gesamtmenge über 100 beobachtete
   Bücher, Long bei mehr als 0,3. Dies ist eine Übertragung auf
   Entscheidungspunkte mit variablen Abständen. Die ersten 99 pro Serie
   bleiben offen. 81 von 4.074 verwertbaren Fenstern liefern eins.
   Bei 57 Wechseln stimmen Entscheidungskennung und Kerzenprüfsumme
   mit dem Auslöser überein. 52 auswertbare Buchsignale waren null,
   fünf hatten zu wenig Vorgeschichte. Bei UP vergingen bis zu
   1.208,044 Sekunden bis zur Buchung. Es fehlen richtungsmarkierte
   Einzelabschlüsse. Kerzenersatz und Preismittel werden nicht eingesetzt.
4. [López de Prado](../../../src/strategies/lopez_de_prado/meta_labeling_strategy.py)
   liefert nur Nullen. Das Ziel der nachfolgenden Diagnose ist ein
   positiver isolierter Nettoertrag bis zur Folgeentscheidung. Für
   dieses Ziel fehlt ein validiertes Meta-Modell. Keine Trainingsfreigabe.
5. [Gatheral und Cont](../../../src/strategies/gatheral_cont/vol_regime_overlay_strategy.py)
   benutzen maximal 100 Renditen, ab zehn Werten deren Stichprobenstreuung
   und rollende Quantile 0,25 und 0,75. Das obere Quantil und ein
   Rückgang von mehr als 0,01 seit dem höchsten Schluss im mitgegebenen
   Fenster sperren jeweils für sich. Das Tagesbudget 0,02 ist kein
   Kriterium dieser Funktion. Bei UP lagen beide Sperren vor. Der
   Rückgang von 0,0891 auf 0,0791 beträgt 11,2233 Prozent. Jede
   Komponente wird innerhalb derselben El-Karoui-Ausgabe separat geprüft.
6. CSRHR verwendet die negative logarithmische Bewegung über 24 Stunden
   mit einer Stunde Versatz, mindestens fünf Kandidaten, eine Auswahl
   und Neugewichtung alle vier Stunden. Der Zweig bleibt geschlossen.
7. Momentum V2 verwendet die eigene Rendite über 20 Stunden geteilt
   durch die historische Streuung mit einer Stunde Versatz. Eintritt
   bei Aufwärtskreuzung von 1, Ausstieg bei Abwärtskreuzung von 0.
   Die alte Rohvergleichsregel verwendete 0,02 und −0,01. Nur Long.
   Beide Regeln bleiben historische Vergleiche. Keine Wiedereröffnung.

[Bollinger](../../../src/strategies/bollinger.py) verwendet 20 Schlüsse,
zwei Standardabweichungen und 0,95 mal Unterband. −1 ist die Kreuzung
der Mittellinie nach oben und bezeichnet einen Ausstieg. Der Parameter
0,50 wird dafür nicht verrechnet. Bei UP gab es ein bzw. vier solche
Ereignisse ohne Einstieg im jeweiligen Fenster.
[Donchian](../../../src/strategies/breakout_donchian.py) vergleicht strikt
mit den 20 früheren Schlüssen. Bei UP bleibt der Zustand −1 trotz
fehlenden neuen Ausbruchs. RSI/Keltner liefert als Vorlage Nullen.
Kupiec prüft die Häufigkeit von VaR-Verletzungen und Christoffersen
ihre zeitliche Abhängigkeit sowie gemeinsame Deckung. Diese Tests
gehören zur Risikonachprüfung. Die Unveränderlichkeit des historischen
MACD-Berichts bleibt ohne dessen Original offen.

## Historische Stundenberichte

Die vier gespeicherten Zusammenfassungen stimmen bytegenau mit dem
Novemberarchiv auf M2DATA überein. Die jeweiligen Ursprungsrevisionen,
Datensatzprüfsummen und Abnahmewerte stehen im Einzelbeleg.
Die Prüfung liest die Berichte und startet keine alte Evaluation.

| Hypothese | Trades | Profitfaktor netto | Kostenstress |
| --- | ---: | ---: | ---: |
| Kaufman | 705 | 1,03928 | 0,98559 |
| Relative Schlusslage | 981 | 1,00541 | 0,99464 |
| CSRHR | 1.432 | 0,74586 | 0,66387 |
| Momentum V2 | 17.062 | 0,72024 | 0,61706 |

Alle vier verfehlten die historischen Mindestwerte 1,3 und 1,0.
Bei Momentum V2 lag der einfache Vergleich bei 0,82330. Eine neue
Rechnung aus den historischen Einzeltrades ist damit nicht belegt.

## Zusatzbeitrag und Rückmeldung

Für 11, 48 und 29 Buchungen wurden die [Intervalle aus Schritt 35](DOUBLE_PLAY_PATTERN_EVIDENCE_V1.md)
erneut mit Originalmengen, Büchern, Gebühren und Funding gerechnet.
85 enden mit einer Folgeentscheidung, drei bleiben offen. Das Ergebnis
ist kein addierbarer Kontogewinn. Die einfache Beta-Schätzung mit je
einem Startgewicht je Ausgang nutzt nur früher aufgelöste Fälle derselben
Seite und Sitzung. Die Alternative schränkt sie auf dieselbe Ausgabe ein.
Fehlen Beispiele, entfällt der jeweilige Vergleich. Keine Addition der
Einzelbeiträge. Die Auswertung misst den mittleren quadratischen
Wahrscheinlichkeitsfehler auf jeweils denselben Fällen.

Die strengere Variante verlangt bereits vor Fensterbeginn bekannte
Ergebnisse. Für die Buchprobe gilt zusätzlich die früheste Buchzeit.
Nur beim BTW Future sind dann Vergleiche möglich. Ehlers erreicht
0,21027 gegenüber 0,21427 in sieben Fällen. Diese Fälle können
untereinander überlappen. Die übrigen verfügbaren Vergleiche zeigen
Gleichstand. Kein unabhängiger Zusatznutzen ist belegt.

Die [Tests](../../../tests/ops/test_double_play_strategy_evidence_v1.py)
prüfen insbesondere Zeitgrenzen, Doppelerfassung und spätere Zielwerte.
Die versiegelte Auswertung ordnet die wirtschaftliche Frage OPT und
die Nennerfrage der Lernforschung zu. Meta erhält im Bericht den
Befund ohne Freigabe. Ein späterer Eingang in SL11 oder eine tatsächliche
Übernahme in ein Modell ist nicht belegt.
