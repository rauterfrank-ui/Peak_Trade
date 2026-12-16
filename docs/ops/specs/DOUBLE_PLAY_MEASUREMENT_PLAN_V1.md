---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_MEASUREMENT_PLAN_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 11 · Messplan für die sofortige Gegenposition

**Nur Entwicklungsdiagnose.** Die beiden Paper-Sitzungen sind bereits
eingesehen. Sie liefern weder eine unabhängige Prüfung noch eine Freigabe.
Die Frage aus dem [Auftrag](DOUBLE_PLAY_REOPENING_V1.md) bleibt gleich.
Verbessert eine vor dem Fill verfügbare Schätzung die Entscheidung, nach
demselben zulässigen Ausstieg sofort die Gegenposition zu eröffnen?

## Vom Auftrag zur Kennung

Der [Leser](../../../scripts/ops/prepare_double_play_measurement_plan_v1.py)
prüft den sauberen Git-Stand vor und nach der Rekonstruktion, das Archiv
09 mit seinen Quellen 07 und 08, beide Paper-Profile und die vorab
bekannte Kennung von 10. Der [Plan](../../../src/experiments/double_play_measurement_plan_v1.py)
bindet diesen Vorgänger, den Fingerabdruck der Frage und je Sitzung beide
[SL01-Identitäten](../../../src/experiments/canonical_experiment_identity_v1.py).
Einziger Unterschied zwischen den Armen ist die Regel zum Neuöffnen.
OPT erhält die Parameter und die zugehörigen Fälle. Der Prüfbezug für GVEF
bindet beide Kennungen, Datensatz, Aufteilung und Prüfspur. Die unabhängige
Bewertung steht aus.

| Eingang | Herkunft und Bedeutung |
|---|---|
| 4.272 Punkte | 241 aus UP und 4.031 aus BTW. Der `policy_digest` aus 07 ist je Beobachtung verschieden. Er bindet mit Entscheidung und Eingang die Datenherkunft. |
| 57 Wechsel | 6 gemeinsame Ausstiege in UP und 47 in BTW. UP Nr. 7 scheitert an der Bestätigung, die drei Folgefälle hängen davon ab. Alle vier bleiben mit Grund im Plan. |
| Komponenten | Je Datei heutige SHA-256 und Git-Blob der damaligen Laufrevision. Fehlende historische Dateien bleiben als `null` erkennbar. Bindungen umfassen Markt, Scope und Zustandswechsel, Bull/Bear, Survival, Suitability, Double Play, Position, Merkmale, Kosten, Risiko und Portfolio. Eine Dateibindung allein belegt keine historische Ausführung. |
| Umgebung | Python-Implementierung und Version, Projektdatei und Lockdatei. Seed 0 kennzeichnet wie beim deterministischen Kernlernen einen Ablauf ohne Zufallsziehung. |

### Unveränderte Zahlungs- und Risikoverträge

Beide Profile beschreiben lineare Kontrakte mit Mindestmenge 1 und
Preisschritt 0,0001. Die Angaben sind historische Bedingungen der
Simulation. Sie dürfen in diesem Versuch nicht optimiert werden.

| Profil | Faktor | Anfangs- und Erhaltungsmarge | Hebelgrenze | Anfangsbestand aus 25 USDC | Gebühr je ausgeführtem Umsatz |
|---|---:|---|---:|---|---|
| UP · Slot 2 | 10 | 0,1 und 0,02 | 10 | × 1,001216 = 25,0304 USDT | 0,0005 · SIMULATED_BASE_TAKER |
| BTW · Slot 5 | 1 | 0,05 und 0,02 | 20 | × 1 = 25 USD | 0,0005 · PUBLIC_EEA_BASE_TAKER |

Das [Testbudget](BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V5.json) aus
`ba3ac869a` (Revision 5, Schema v6) begrenzt Einstieg und Reservierung
je Slot auf 25 USDC, insgesamt auf 125 USDC. Die Verlustgrenze von 25 USDC
je Slot gilt nur im Test. Keine automatische Erhöhung oder Auffüllung.

Der [Liquiditätsleser](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py)
liest 25 Basispunkte Spread zum Mittelpreis, 50 Basispunkte Slippage
aus `slippage.cap_bps` und 0,1 als Anteil am durchschnittlichen
Tagesumsatz über 30 Tage. Der Forschungswert Spread aus 10 verwendet
den Markpreis im Nenner. Die Ausführung verbraucht die Buchstufen einmal.
Kein pauschaler Zusatzabzug. Das Fundingmodell beider Profile lautet
`OKX_REALIZED_RATE_PRECEDING_FINAL_MARK_CLOSE`. Bei erreichter oder
geänderter Fälligkeit bleibt das Fenster ungeklärt.

## Zeitfolge und wirtschaftliche Bedeutung

1. Pro Sitzung gelten der erste Fill und der letzte archivierte Punkt als
   Grenzen. Vor jedem Paket zählen nur abgeschlossene, strikt früher
   bekannte Fälle derselben Sitzung, desselben Instruments, derselben
   Zielseite und desselben Horizonts. Paketkenntnis ≤ Prognosefixierung
   < Fill. Keine spätere Bestätigung, kein Zukunftsergebnis als Merkmal.
2. Für den Zusatzbeitrag y = U − S nach Kosten wird jeder frühere Wert
   durch seinen Zielnominalbetrag (absolute Zielmenge × Faktor × Mark)
   geteilt. Das macht unterschiedliche Mengen vergleichbar. Die mittlere
   Quote einschließlich der Nullen mal heutigem Fallnominal ergibt die
   Schätzung. Positive, negative und Nullfälle separat zählen, bedingte
   Mittel ausweisen. Die positive Häufigkeit bezieht sich auf alle Fälle.
3. Der Vergleichsarm dreht immer. Die Variante dreht bei positiver
   Schätzung, sonst schließt sie nur. Null ist der wirtschaftliche
   Gleichstand. Ohne Schätzung bleibt die Wahl offen. Der Unterschied
   Variante minus Vergleich beträgt beim Drehen null, beim Schließen −y.
   S − H isoliert den Ausstieg, U − G kontrolliert den gebuchten Verlauf.
4. Ab Fill gilt die Hauptdiagnose nach 60 Sekunden. 30 und 180 Sekunden
   prüfen die Empfindlichkeit. Diese Fenster und höchstens 5 Sekunden
   Buchverzug stammen aus der [Messung](../../../src/experiments/scheduled_double_play_v1.py).
   Erstes Buch ab Ziel vor der dortigen Aktion, Kenntnis erst bei Empfang.
   Beide Arme schließen rechnerisch am selben Buch inklusive Gebühren.
   Beim späteren Kontovergleich gilt das Buch des letzten archivierten
   Punktes je Sitzung für beide Arme. Fehlen eigener Folgepfad, Tiefe oder
   sichere Abrechnung, bleibt das Ergebnis offen. Keine Summe über
   überlappende Fenster oder Währungen.
5. Abdeckung je Horizont ist die Anzahl auswertbarer Paare geteilt durch
   alle gemeinsamen Ausstiege der Sitzung. Fehlende Historie, fehlende
   Prognose, Sperre, Verspätung, Ende, Tiefe und Funding bleiben getrennt
   im Nenner. Brier-Fehler für y > 0, Kalibrierung, absoluter Betragsfehler,
   vermiedene Verluste und entgangene Gewinne getrennt berichten. Zusätzlich
   überlappungsfrei ab dem ersten Fall fortfahren, jeweils erst nach
   Kenntnis des vorherigen Ergebnisses. Gemeinsame Sitzung, UTC-Tag,
   verwandte Kontrakte, parallele Slots und Trainingsdaten können abhängig sein.

## Entscheidungsgrenze und Rücklesung

Ein Paar, keine Auswahl nach Wiederholung oder bestem Zeitfenster.
Vorzeichen und Gleichstand beschreiben Einzelunterschiede. Widerspruch
oder Zukunftswissen sperrt den Vergleich. Für ein belastbares Urteil fehlen
unberührte Daten, Validierungszeitraum, Sperrabstand und die begründeten
Vorgaben für Mindestabdeckung, unabhängige Sitzungen, effektive Fallzahl,
Mindestverbesserung, Unsicherheitsverfahren, Entscheidungsgrenze,
Risikoakzeptanz, Kostenstress, Mehrfachkorrektur, Versuchszahl, Abbruch
und Ablauf. Diese zwölf Vorgaben bleiben im Plan ausdrücklich offen.
Bis zur Kalibrierung bleibt das Urteil „unzureichende Evidenz“.
Bei Änderungen verfällt die Bindung. Der bisherige Betrieb bleibt gleich.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_measurement_plan_v1 \
  "$STEP07" "$STEP08" "$STEP09" \
  --sha256 7437e043ebae1eb333f7bf07de55e7ddc1d3673a10c611d55cef0bd05611047f \
  --assignment-sha256 18e0689a8a0068e50efb08b2ad5701d6d721c3e18237dc72458c116a091a13e0
```

Die JSON-Ausgabe separat aufbewahren und die Siegelkennung bei Ausgabe
festhalten. Für die Rücklesung denselben Aufruf jeweils um
`--verify "$PLAN" --trusted-seal "$SIEGEL" --reader OPT` bzw. `--reader GVEF`
ergänzen. Das Siegel muss aus der ursprünglichen Ausgabe bekannt sein.
Die [Tests](../../../tests/ops/test_double_play_measurement_plan_v1.py)
prüfen auch manipulierte und neu versiegelte Kopien. Die Ausgabezeit in
Unix-Nanosekunden liegt nach Rückgabe der Archive und strikt vor Start
des neuen Lesers. Sie ändert das Siegel, während die Versuchskennungen
reproduzierbar bleiben. Die lokale Uhr belegt keine unabhängige Zeitstempelung
und keine Vorregistrierung vor Sichtung der alten Daten. Schritt 11
schreibt weder in den Versuchsspeicher noch in den laufenden Handel.
