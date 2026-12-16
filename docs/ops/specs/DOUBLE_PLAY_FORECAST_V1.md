---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FORECAST_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 14 · Welchen Unterschied macht die Prognose beim Neuöffnen?

**Ergebnis der historischen Paper-Diagnose vom 16.12.2026.** Auf 39
gemeinsam messbaren BTW-Fällen nach 60 Sekunden war der Brier-Fehler
der Grundschätzung kleiner als bei jeder der drei Merkmalsprüfungen.
Bei UP gibt es für diese Gegenüberstellung keinen gemeinsamen Fall.
Die Daten waren bereits eingesehen. Das Urteil bleibt
`INSUFFICIENT_EVIDENCE`. Es gibt keine Auswahl eines Gewinners.

## Herkunft und Bedeutung der Eingaben

Der [Leser](../../../scripts/ops/prepare_double_play_forecast_v1.py)
rekonstruiert die ursprünglichen Pakete aus 07, 08 und 09 über den
[Auftrag aus 10](DOUBLE_PLAY_REOPENING_V1.md). Er prüft die extern
festgehaltenen Kennungen des [Plans](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md)
und des [Vergleichs](DOUBLE_PLAY_COMPARISON_V1.md) einschließlich
Quellprüfsummen, Auftrag, Prüfbezug, Versuchsarmen und Zeitgrenzen.
Die bestätigten Zielwerte stammen aus dem bereits doppelt reproduzierten
Vergleich. Die vier ausgeschlossenen UP-Wechsel bleiben ausgeschlossen.
Die Registrierung aus Schritt 12 bleibt unverändert.

| Wert | Quelle und Rechnung | Verwendung |
|---|---|---|
| Alte und neue Menge | Vorzeichenbehaftete native Kontrakte im ursprünglichen Paket | Die Zielseite trennt Long und Short. |
| Zielnominal | Betrag der Zielmenge × Kontraktgröße × Markpreis | Einheiten für UP sind USDT mit Faktor 10, für BTW USD mit Faktor 1. Keine gemeinsame Geldsumme. |
| Spread | 10.000 × (beste Ask − beste Bid) / Markpreis des Ausführungspakets | Ganze Spanne in Basispunkten. Die 10.000 rechnen die Einheit um. Die Liquiditätsprüfung verwendet dagegen den Buchmittelpreis, die spätere MA-Forschung eine eigene Quote. |
| CM/D | L9-Gegenbewegung beim Impuls geteilt durch dessen positive Scope-Distanz | Dimensionslose Stärke des ursprünglichen Impulses. Vier der sechs UP-Pakete und keines der 47 BTW-Pakete benötigten eine erneute Prüfung mit späterem Mark. Beide Merkmale sind erst bei Kenntnis des Ausführungspakets gemeinsam verfügbar. |
| y | U − S am selben Endbuch | Zusatzbeitrag der neuen Seite nach Buchstufen und Gebühren. Der historische Satz 0,0005 je Umsatz ist bereits eingerechnet. Kein weiterer Kostenabzug. S − H prüft den Ausstieg, U − G den Verlauf. Beide bleiben außerhalb der Schätzung. |
| Ergebnisse | 60 Sekunden als Hauptfenster, 30 und 180 als Empfindlichkeitsprüfung gemäß Schritt 11 | Start ab simuliertem Fill. Das erste Buch ab Ziel bis einschließlich fünf Sekunden danach zählt. Bekannt wird y erst bei Empfang. |

## Schätzung, tatsächlicher Verbrauch und spätere Prüfung

1. Der [Prognoseleser](../../../src/experiments/double_play_forecast_v1.py)
   erweitert die Historie innerhalb derselben Sitzung, desselben Instruments,
   derselben Zielseite und desselben Horizonts. Nur gemessene frühere
   Ergebnisse mit Kenntniszeit **strikt vor** dem aktuellen Paket zählen.
   Ein früherer Fall ohne eigene Prognose darf nach seiner Messung später
   als Beobachtung dienen. Ein fehlendes Ergebnis bleibt fehlend.
2. Pro Vorgänger gilt q = y / damaliges Zielnominal. Die Grundschätzung
   aus `2efeab0af` ist Mittelwert aller q × aktuelles Zielnominal.
   Gleichwertig sind die mit ihren Häufigkeiten gewichteten bedingten
   Mittel der positiven und negativen Quoten plus der Nullbeitrag.
   Nullfälle zählen im Nenner mit. Die Wahrscheinlichkeit für y > 0
   ist die positive Anzahl geteilt durch die gesamte Gruppengröße.
3. Der [bestehende Schätzer](../../../src/experiments/slot_signal_horizon_v1.py)
   aus `5be84114b` verwendet je Merkmal den Mittelwert der verfügbaren
   Vorgänger. Die zwei Gruppen sind größer als dieser Wert und kleiner
   oder gleich. Spread allein, CM/D allein und die Schnittmenge prüfen
   dieselbe Grundschätzung. Die Merkmale stammen aus der
   [Double-Play-Auswertung](../../../src/experiments/scheduled_double_play_v1.py)
   aus `06ed71ed9`. Nur `base` ist der registrierte Schätzer. Die drei
   Zusatzprüfungen erhalten weder neue Versuchszulassungen noch Einfluss
   auf die Grundwahl.
4. Jede Prognose nennt alle Trainingsfälle, Gruppenzuordnung, Grenzen,
   Anzahl und beobachtete Spannweite. Zusätzlich wird bei fester Gruppe
   jeder Wert einmal ausgelassen und die Spanne der neuen Schätzungen
   ausgewiesen. Bei nur einem Fall bleibt diese Angabe offen. Beides
   beschreibt Empfindlichkeit, kein kalibriertes Konfidenzintervall.
5. Die simulierte Fixierung liegt auf der Eingangszeit des Pakets vor
   dem Fill. Der vollständige Prognoseinhalt erhält eine Prüfsumme.
   [compare_choice](../../../src/experiments/double_play_reopening_v1.py)
   aus `6c1c675bb` prüft Paket, Währung und Uhr und liest den geschätzten
   Nettobetrag. Der Vergleich dreht immer. Die Variante eröffnet nur bei
   positivem Betrag neu. Null ist wirtschaftlicher Gleichstand und führt
   wie ein negativer Betrag zum Schließen. `NO_HISTORY` bedeutet keinen
   passenden abgeschlossenen Vorgänger, `NO_GROUP` eine leere Untergruppe.
   Beide lassen die Wahl offen. `SAME` und `DIFFERENT` setzen eine
   tatsächliche simulierte Wahl voraus.
6. Erst danach wird das Ziel aus 13 zugeordnet. Jede Zeile enthält
   Prognose, gelesenen Betrag, Wahl und gegebenenfalls Ergebnis. Der
   gewählte Zusatzbeitrag ist y bei Umkehr und null beim Schließen.
   Die Differenz zur sofortigen Umkehr ist entsprechend null oder −y.
   Ein ausgelassener positiver Beitrag ist entgangener Gewinn, ein
   ausgelassener negativer Beitrag ist vermiedener Verlust. Die
   [Tests](../../../tests/ops/test_double_play_forecast_v1.py) verändern
   auch spätere Ergebnisse und prüfen die frühere Wahl auf Gleichheit.

## Erste Abweichungen im Hauptfenster

- **UP Nr. 3** hatte einen früheren passenden Fall. Der Leser übernahm
  −0,30211650 USDT und wählte Schließen. Das Endbuch war zu spät.
  Erst Nr. 5 erlaubt einen bewerteten Vergleich mit der Grundschätzung.
- **BTW Nr. 4** hatte genau einen bekannten Short-Vorgänger, Nr. 2.
  (−0,01854840 / 20,9442) × 21,1314 ergab −0,01871419 USD.
  Das frühere Ziel war bei Unix-Sekunde 1797352853,928803 bekannt.
  Das Paket lag bei 1797352958,131814 vor, der simulierte Fill bei
  1797352958,194150. Der gelesene Wert führte zu Schließen. Erst bei
  1797353019,871487 zeigte sich ein entgangener Gewinn von 0,00030170 USD.
  Die geschätzte positive Häufigkeit war null, der Brier-Fehler eins.
- **BTW Nr. 6** hatte zwei passende Vorgänger, Nr. 2 und 4. Die
  Grundschätzung −0,00919631 USD führte zum Schließen. Spread 6,821864 bp
  lag unter 9,277462 bp, CM/D 1,053552 unter 1,058104. Alle drei
  Zusatzprüfungen behielten nur Nr. 4. Der gelesene Wert +0,00030137 USD
  führte zum Neuöffnen. Später ergab sich y = −0,32064330 USD. Das
  Auslassen eines einzigen Vorgängers konnte schon das Vorzeichen ändern.

## Abdeckung und vergleichbare Fehler

| Sitzung | Sekunden | Ausstiege | Messbar | Grundschätzung bewertbar | Alle vier | Davon überlappungsfrei |
|---|---:|---:|---:|---:|---:|---:|
| UP | 30 | 6 | 2 | 0 | 0 | 0 |
| UP | 60 | 6 | 2 | 1 | 0 | 0 |
| UP | 180 | 6 | 1 | 0 | 0 | 0 |
| BTW | 30 | 47 | 39 | 37 | 36 | 34 |
| BTW | 60 | 47 | 42 | 40 | 39 | 32 |
| BTW | 180 | 47 | 40 | 36 | 33 | 20 |

Abdeckung teilt die jeweils bewertbaren Fälle durch alle gemeinsamen
Ausstiege der Sitzung. Die gesonderten Paarvergleiche beschränken auch
die Grundschätzung auf exakt dieselben Fälle wie das geprüfte Merkmal.
Bei BTW Nr. 8 fehlt bei 60 Sekunden nur die gemeinsame Merkmalsgruppe.
Die Zusatzsicht beginnt jeweils mit dem ersten vergleichbaren Fall und
nimmt den nächsten erst nach Bekanntwerden des letzten gewählten Ziels.

### BTW · 39 gemeinsame Fälle nach 60 Sekunden

| Schätzung | Mittlere Prognose für y > 0 | Brier | Absoluter Fehler USD | Gewählter Beitrag USD | Differenz zur Umkehr USD | Vermieden USD | Entgangen USD |
|---|---:|---:|---:|---:|---:|---:|---:|
| Grundschätzung | 0,34143 | 0,26083 | 0,07269 | −0,00328 | +0,04237 | 0,05415 | 0,01178 |
| Spread | 0,35501 | 0,31411 | 0,07685 | −0,01493 | +0,03072 | 0,04250 | 0,01178 |
| CM/D | 0,34916 | 0,34012 | 0,07954 | −0,01493 | +0,03072 | 0,04250 | 0,01178 |
| Beide | 0,36282 | 0,42229 | 0,09340 | −0,02020 | +0,02546 | 0,03723 | 0,01178 |

Alle Geldwerte sind Mittel pro Fall. Tatsächlich waren 11 von 39
Zusatzbeiträgen positiv (0,28205). Die Kalibrierung zeigt zudem pro
vorhergesagter Häufigkeit Fallzahl und beobachtete Häufigkeit. Brier
ist das Mittel der quadrierten Abweichungen vom binären Ergebnis.
Bei den 32 überlappungsfreien Fällen betragen die Brier-Fehler in
derselben Reihenfolge 0,27363, 0,31323, 0,33058 und 0,42459.
Ein kleinerer Fehler auf diesen bereits bekannten Daten belegt keine
unabhängige Prognosequalität. Auch eine Verbesserung gegenüber sofortiger
Umkehr kann mit einem negativen mittleren Zusatzbeitrag einhergehen.

Es gibt keine Summierung über überlappende Fenster oder Währungen,
keine Kontofortschreibung nach Abweichung und keine Betriebsfreigabe.
Die simulierten Uhren belegen eine historische Wiedergabe. Die
eigenständigen Folgepfade gehören zu Schritt 15.

## Nachprüfung

Ohne die letzten beiden Optionen gibt der Leser den Bericht auf der
Standardausgabe aus. Mit ihnen prüft er ihn gegen die Neuberechnung.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_forecast_v1 \
  "$STEP07" "$STEP08" "$STEP09" "$PLAN11" "$GZ13" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024 \
  --verify "$GZ14" \
  --trusted-forecast f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616
```
