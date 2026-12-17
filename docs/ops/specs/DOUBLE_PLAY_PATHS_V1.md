---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PATHS_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 15 · Eigene Paper-Konten nach der ersten abweichenden Wahl

**Entwicklungsdiagnose vom 16.12.2026.** Bei BTW verringerte die Variante
den Verlust gegenüber durchgehendem Drehen um 0,56008065 USD. Sie war
nur 219,821488 Sekunden am Markt gegenüber 7.173,656079 Sekunden beim
Vergleich. Beim ersten zulässigen Ausstieg zu schließen verlor nochmals
0,47822950 USD weniger als die Prognosevariante. Bei UP fehlt der
gemeinsame Folgepfad nach dem Veto. Ein eigenständiger Prognosevorteil
ist mit diesen Daten nicht nachgewiesen.

## Vor der Auswertung fixierte Anschlussregel

Die erste Frage aus [Schritt 10](DOUBLE_PLAY_REOPENING_V1.md) betrifft
nur die sofortige Gegenposition nach zulässigem Ausstieg. Der
[Messplan](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) legt die letzte Buchaufnahme
als Ende fest und lässt die Wahl bei fehlender Prognose offen. Deshalb
führt der [Leser](../../../scripts/ops/prepare_double_play_paths_v1.py)
eine eigene, vor der Kontorechnung ausgegebene Regel mit Vorgängerbezug.
Die Kennungen von 11 und die Registrierung aus 12 bleiben unverändert.

- Start ist der tatsächlich gebuchte erste Paper-Fill. Bis zur ersten
  verfügbaren Grundschätzung bleiben die früheren Fills gemeinsame
  Vorgeschichte (`PREFIX`). In beiden Sitzungen betrifft das die ersten
  zwei Wechsel. Sie gelten weder als Prognose noch als Freigabe. Fehlt
  nach Beginn der Variante eine nötige Prognose, endet der Nachweis offen.
- Bei unverändertem Bestand gilt der zulässige L10-Ausstieg. Der
  Vergleich dreht. Die Variante liest die vor dem Fill fixierte
  Grundschätzung aus [Schritt 14](DOUBLE_PLAY_FORECAST_V1.md) für
  60 Sekunden über den ursprünglichen Verbraucher erneut. Nur wenn
  der geschätzte zusätzliche Betrag nach Kosten positiv ist, dreht sie.
  Der Horizont bestimmt keine Wartezeit.
- Bei Schließen endet die Position mit einer eigenen vollständigen
  Gegenbuchung. Danach bleibt dieser Versuch bis zum Endbuch ohne
  Position. Spätere Bewegungen setzen nur den eigenen Beobachtungscursor
  fort. Der Pfad übernimmt weder die nächsten Originalpositionen noch
  deren Prognosen, Fills oder Handelscursor. Die Instrumentkennung
  bleibt der Bezug der Messung. Daraus entsteht keine betriebliche
  Slotbindung. Ein erneuter Einstieg aus dem leeren Zustand gehört zu 30.
- Die Regel wurde nach Sichtung der früheren Daten festgelegt.
  Planzeit, Quellprüfsummen, Eltern, Rollen, Saatwert und Endzeitpunkte
  sind gebunden. Die lokale Uhr belegt keine unabhängige Vorregistrierung.

## Vom Marktbeleg zum eigenen Konto

1. Der Leser prüft die Siegel von 11, 13 und 14 sowie die darin
   gebundenen Archive von 07 bis 09. Er liest alle 4.272 Originalbücher
   erneut und prüft Prüfsumme, Uhr, Preisraster, Mengen und Stufen.
   Die Originalentscheidungen sind über Episode, L9-Gegenbewegung,
   Distanz D, L10, Ausstiegsgrund und Cursor an die Marktfolge gebunden.
   Die Schlussbewertung erfolgt vor einer Aktion am letzten Buch.
2. Jeder [Pfad](../../../src/experiments/double_play_paths_v1.py)
   beginnt mit einer eigenen
   [Accounting-Sitzung](../../../src/ops/productive_futures_accounting_runtime_binding_v1/accounting_engine_v1.py).
   Ausgangscursor ist die Veröffentlichung nach der Eröffnung.
   Im gemeinsamen Verlauf müssen alte Menge, Episode und Cursor vor
   der nächsten Entscheidung passen. Bei gesperrten Versuchen bleibt
   die Position mit Kostenreserve, Schutzpreis und Marge bestehen.
   Am Original wurden 209 solcher Versuche bei UP und keiner bei BTW
   festgestellt. Ein offener oder abgelehnter Vorgang gibt nichts frei.
3. Der [Paper-Planer](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py)
   bestimmt die zulässige Zielmenge aus dem jeweiligen Konto und den
   gebundenen Kosten- und Risikogrenzen. Die
   [Buchpreisrechnung](../../../src/ops/bounded_peaktrade_system_composition_v1/slot2_paper_reversal_v1.py)
   verbraucht für die Umkehr den Betrag der Differenz zwischen Ziel und
   Altbestand. Beim reinen Schließen wird allein die alte Menge auf
   der richtigen Buchseite bepreist. Je Stufe gilt Preis × Menge ×
   Kontraktgröße. Die Gebühr beträgt im archivierten Modell 0,0005
   des tatsächlichen Umsatzes. Der Preis enthält bereits die Buchwirkung.
4. Eine Originalumkehr erfordert übereinstimmende Fill-, Konten-,
   Kapital- und Bestätigungsbelege. Der Kenntniszeitpunkt liegt vor
   dem folgenden Paket. Eine alternative Reduktion erhält eine eigene
   Kennung und synchrone Bestätigung im simulierten Kontokern.
   Nur eine vollständige Reduktion auf null ohne Restmarge schließt
   die Episode. Kein historischer Bestätigungszeitpunkt wird für
   eine andere Ausführung erfunden.
5. Die gebuchte Marge stammt aus dem
   [Paper-Kapitalbeleg](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_margin_event_v1.py).
   Sie bleibt zwischen Fills konstant. Frei nach Marge ist Kontowert
   abzüglich dieser Bindung. Aktuelle Anfangs- und Erhaltungsmarge
   beziehen sich auf den jeweiligen Markwert. Die separat ausgewiesene
   Reserve für Schließkosten und Funding ist keine weitere gezahlte
   Gebühr. Die Distanz der Eröffnung ergibt sich aus dem bezeugten
   Verlust bei Schutz inklusive Kosten abzüglich sämtlicher Kosten,
   geteilt durch die Basismenge. Beim Wechsel gilt dessen Risikodistanz.
   Das Berühren des Schutzpreises ist ein Warnbefund. Die tatsächlichen
   Sicherheits- und Ausstiegssignale bleiben maßgeblich.
6. Kontowert ist Anfangsbestand plus realisiertes Brutto und offenes
   Ergebnis plus Funding abzüglich kumulierter Gebühren. Keine der
   Sitzungen erreichte eine Fälligkeit. Veränderte oder fällige
   Verpflichtungen bei offener Position sperren den Abschluss.
   Die Endbewertung einer offenen Position erfolgt auf einer Kopie
   mit voller Buchtiefe und Schließgebühr. Sie bestätigt keinen
   tatsächlichen Fill und bewirkt keine Freigabe im Betrieb.

## Konten und Grenzen der Gegenproben

| Pfad | UP · USDT ab 25,0304 | BTW · USD ab 25 | Bedeutung |
|---|---:|---:|---|
| Historisches Original | −1,93084650 | −1,30695440 | 11 und 48 rekonstruierte Fills einschließlich Eröffnung, offenes Ende am letzten Buch bewertet |
| Vergleich | offen | −1,30695440 | Nur bei weiterhin zulässigem Ausstieg drehen |
| Prognosevariante | −0,41049150 | −0,74687375 | Tatsächlich gelesene Grundschätzung, nach Schließen pausieren |
| Halten | offen | offen | Nur bis zum ersten zwingenden Ausstieg zulässig |
| Sofort pausieren | +0,10155100 | −0,26864425 | Bereits beim ersten zulässigen Ausstieg schließen, vor dem ersten verfügbaren Prognosewert |
| Zufall | offen | −0,85402575 | Getrennte Kontrolle mit abweichender Marktzeit und Kapitalbindung |

**UP.** Bei Wechsel 3 führte −0,30211650 USDT zum Kauf von 31
Kontrakten zu 0,0762. Faktor 10 ergibt 23,6220 USDT Umsatz und
0,01181100 USDT Gebühr. Der Bestand ging von −31 auf null.
Die Folge war in 13 nach 60 Sekunden verspätet. Der spätere
Kontostand bleibt nach bestätigter Schließung ohne weitere Position
dennoch bestimmbar. Bei Wechsel 7 sperrt das
[erneute Prüfen des Impulses](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_switch_review_v1.py)
die historische Umkehr. Dem Vergleich fehlen eine eigene bestätigte
Fortsetzung und damit ein Endwert. Der letzte Stand von −31 mit
gebundener Marge bleibt offen. Der historische Nachfolger ist kein Ersatz.
Es wird keine Differenz zur Prognosevariante ausgewiesen.

**BTW.** Der Wert +0,07681233 USD bei Wechsel 3 führte erneut zur
Umkehr. Bei Wechsel 4 führte −0,01871419 USD zum Verkauf von sechs
Kontrakten statt einer Umkehr. Je zwei Stück zu 3,5208, 3,5206 und
3,5200 ergeben bei Faktor 1 genau 21,1228 USD Umsatz. Gebühr
0,01056140 USD. Danach blieben 24,25312625 USD und keine offene
Position. Das Vergleichskonto erreichte vor der Schlussbewertung
23,69991740 USD und nach Bewertung der sechs restlichen Kontrakte
einschließlich 0,01047180 USD Schließgebühr 23,69304560 USD.

**Einzelbeitrag.** Die Differenz der marktbewerteten Konten wird bei
jedem Fill und am gemeinsamen Ende fortgeschrieben. Nur die Änderung
seit dem vorherigen Vergleichspunkt zählt. Beim größten absoluten
Beitrag von −0,52823340 USD an Punkt 708 bleiben nach Herausnahme
+1,08831405 USD. Ohne den größten positiven Beitrag von +0,34723110 USD
an Punkt 308 verbleiben +0,21284955 USD. Das ist eine rechnerische
Empfindlichkeitsprüfung. Es werden keine Fills nachträglich entfernt
und keine überlappenden Fenster aus 13 addiert.

**Zufall.** Der gesonderte Kontrollpfad verwendet das letzte Bit
der SHA-256 über den festgelegten Seed 0, die Sitzung und das jeweils
verfügbare Paket. Null schließt, eins dreht. Die Prognosehöhe und
künftige Messungen gehen nicht ein. Verglichen werden Fillanzahl,
Sekunden mit offenem Bestand und das Zeitintegral der gebuchten Marge.
Bei BTW stehen sechs Fills, 388,4052869 Marktsekunden und 414,20968
USD-Sekunden der Kontrolle fünf Fills, 219,821488 Marktsekunden und
236,08909 USD-Sekunden der Variante gegenüber. Die Ziehung passt
nicht. Bei diesem einmaligen endgültigen Schließen hat nur derselbe
Schließzeitpunkt exakt gleiche Exposition. Die entsprechenden Pfade
haben unter gleichgewichteten binären Entscheidungen bei UP das Gewicht
1/2 und bei BTW 1/4. Sie liefern keinen unabhängigen Unterschied.
Es gibt keine Nachziehung und kein belastbares Zufallsurteil.

## Rücklesung

Der [Testbestand](../../../tests/ops/test_double_play_paths_v1.py)
prüft unter anderem die Trennung nach der Schließung, beide Seiten,
fehlende Tiefe, Veto, offene Pflichten, unveränderte Schlusskopie,
Quellwidersprüche und die nachträgliche Änderung einer Regel.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_paths_v1 \
  "$STEP07" "$STEP08" "$STEP09" "$PLAN11" "$GZ13" "$GZ14" \
  --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 \
  --trusted-comparison ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024 \
  --trusted-forecast f54c7e2e57f7f1d261888b0593d14ad8c66cef1ff655237b528b7b22df704616 \
  --rules "$RULES15" --trusted-rules f06dabb72c91787840cf1a7d20b2557e1bb29a523c72ec64b4c2a5cbb9365fad \
  --verify "$GZ15" --trusted-paths c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34
```

Für eine neue Regel die beiden letzten Zeilen durch `--issue` ersetzen.
Das erzeugt eine eigene Kennung. Der historische Beleg bleibt separat.
Ohne die letzte Zeile gibt der Leser die Berechnung auf der
Standardausgabe aus. Weder der Leser noch die Konten schreiben in
Lernspeicher, Slotzustände, Orders oder produktive Konfigurationen.
