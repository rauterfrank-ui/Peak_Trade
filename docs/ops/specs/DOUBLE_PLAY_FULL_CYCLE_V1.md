---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_FULL_CYCLE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 30 · Vom bestätigten Ausstieg zur nächsten Episode

## 00 · Abgrenzung und Entscheidung

Untersucht wird nur die Fortsetzung am selben Instrument nach einer zulässigen
Schließung. Der [Leser](../../../scripts/ops/prepare_double_play_full_cycle_v1.py)
trennt die nachträgliche Bepreisung von der [Kontosimulation](../../../src/experiments/double_play_full_cycle_v1.py).
Er liest lokal und gibt JSON aus. Scheduler, wirtschaftliche Einstiegsfreigabe,
Lernspeicher, Rotation und Kapitalverwaltung erhalten keine Schreibaufträge.
Neue Parameter, ein unabhängiger Test und eine Betriebsübernahme bleiben offen.

## Rekonstruktion vom 17.12.2026

Der externe SHA-256-Anker für den Inhalt aus [15](DOUBLE_PLAY_PATHS_V1.md)
bindet [14](DOUBLE_PLAY_FORECAST_V1.md), [13](DOUBLE_PLAY_COMPARISON_V1.md)
und darüber das komprimierte Archiv 09. Der Aufruf erfolgt im Projekt mit
`./scripts/pt -B -m scripts.ops.prepare_double_play_full_cycle_v1 "$ARCHIV" --trusted-paths c6ca7d90698acd9942411799770c5ba034f8110b6a94406f86b2157e4a66ac34`.
Die Originalaufnahmen müssen lokal vorliegen. Die 60-s-Grundschätzung
und die tatsächliche Kandidatenaktion aus 15 stehen separat am Fall.
Ein fehlender Wert bleibt offen. Der spätere Verlauf speist keine Schätzung.

Die [ursprüngliche Messung](../../../src/experiments/scheduled_double_play_v1.py)
aus 06ed71ed9 verwendet 30, 60 und 180 Sekunden ab simuliertem Fill und
höchstens 5 Sekunden zusätzliche Buchverspätung. Der Stufenplan verweist für
den eigenen Pausenversuch auf Blueprint 908–919. Eine optimale Wartezeit
ist daraus nicht ableitbar. Alle 4.272 Punkte werden zum ursprünglichen
Entscheidungs-, Episoden-, Bestands- und Buchbezug erneut geprüft. Alle
12.816 Fenster müssen mit 13 übereinstimmen. Fehlende Tiefe, spätes Buch,
Fundinggrenze und fehlendes Ende ergeben keine Nullrendite.

| Sitzung | Punkte | Wechsel | Ende ab Fill | messbar | alte Seite vorn | Gegenseite vorn | Warten vorn |
|---|---:|---:|---:|---:|---:|---:|---:|
| UP · USDT | 241 | 10 | 60 s | 2 | 1 | 0 | 1 |
| UP · USDT | 241 | 10 | 180 s | 0 | – | – | – |
| BTW · USD | 4.031 | 47 | 60 s | 36 | 11 | 12 | 13 |
| BTW · USD | 4.031 | 47 | 180 s | 34 | 13 | 17 | 4 |

Für jeden der 57 Wechsel gilt derselbe vollständige Ausstieg. Warten behält
dessen Zahlungsstrom S. Ab dem ersten gültigen Buch ab Sekunde 30 wird
die frühere Menge oder die damalige Zielmenge separat eröffnet und am
Endbuch glattgestellt. Der Empfang des Einstiegsbuchs muss vor der Zeit des
Endbuchs liegen. Kauf verbraucht Asks, Verkauf Bids. Je Stufe gilt Preis
mal native Kontrakte mal Kontraktgröße (UP 10, BTW 1). Der historische
Gebührensatz 0,0005 je Umsatz stammt aus dem Paper-Profil. Der Zusatz zu S
ist die Summe beider vorzeichenbehafteter Zahlungsströme nach Gebühren.
Die Differenz zum sofortigen Drehen ist S plus Zusatz abzüglich U.
Die alte Position zu halten bleibt als H erhalten. Absolute Zahlungsströme
enthalten den Ausgleich des Altbestands und sind keine Kontogewinne.

Unter 4.215 Haltepunkten lag bei 60 Sekunden ein hypothetischer Wechsel
bei UP einmal ohne und einmal mit späterer Umkehr im Fenster vorn, bei
BTW 181 bzw. 602 Mal. Die strenge Regel aus 13 verlangt einen Vorteil
gegen Halten, Schließen, Markwert und gebuchten Verlauf. Überlappende
Fenster sind keine unabhängigen Trades. Gesperrte Punkte bleiben getrennt.
Die beiden Sitzungen liefern keine neue Bindung, Dimensionierung oder
Schutzprüfung für die alternative Eröffnung. Ergebnis für die Folgeprüfung
ist daher `MISSING_NEW_SIZE_PROTECTION_AND_BINDING`. Erst neue, zeitgerecht
erfasste Belege erlauben eine weitere Prüfung nach 10–21 und 24–29.

## Fortsetzung im isolierten Paper-Konto

Der Modus `--trusted-tape` liest eine extern per Digest gebundene Folge
mit Vertragsdaten, Sitzungsgrenzen und Ereignissen. Die [Tests](../../../tests/ops/test_double_play_full_cycle_v1.py)
zeigen das vollständige Format. Der Digest prüft Identität, keine Unterschrift
oder Wahrheit der gelieferten Freigaben.

1. Sitzung, Instrument, Währung, lineare Kontraktspezifikation, Bindung,
   Startkapital, Gebühren und Ende spätestens bei Funding sind vorgegeben.
   Jede Entscheidung bindet den Vorgänger, die Episode und den tatsächlichen
   Bestand im [Paper-Konto](../../../src/experiments/double_play_paper_pair_v1.py).
   Zeiten sind Unixsekunden, intern auf Nanosekunden geprüft.
2. Halten benötigt ein gültiges Halteurteil, intakten Stop und Deckung der
   Erhaltungsmarge. Pflichtausstieg hat Vorrang. Unklare Ausführung,
   Teilfüllung oder fehlender Abgleich stoppen mit dem letzten bestätigten
   Konto. Ein Restbestand wird dabei nicht geschätzt.
3. Nur eine vollständige Reduktion mit neuer Fill-ID, Nullbestand,
   Nullmarge und abgeglichenem Eigenkapital eröffnet die zeitlich begrenzte
   Beobachtung innerhalb der ursprünglichen Bindung. Das Ende kommt aus
   dem Ereignis. Eine belegte Rotation beendet den Pfad. Ein offener
   Bestand am Sitzungsende bleibt offen.
4. Eine neue Entscheidung prüft beide Seiten, Herkunft, Kenntniszeit,
   Gültigkeit, Menge im Losraster, Stop im Preisraster und Reserve.
   Als Forschungsregel gewinnt der eindeutig größere zugelassene Nettozusatz
   in Kontowährung gegenüber Warten (kein zusätzlicher Zahlungsstrom).
   Gleichstand oder fehlender positiver Zusatz führt zum Warten. Die
   Schätzung nach Kosten kommt vom jeweiligen Prüfer. Der Leser berechnet
   daraus weder ein Prognosemodell noch eine pauschale Renditeschwelle.
   Erst nach Buch-, Gebühren-, Margen- und Reserveprüfung entsteht eine
   neue Episode. Gleichzeitige Umkehr nutzt zwei getrennte Buchungen.
   Sie ist vom historischen Nettofill U zu unterscheiden.
5. Mit `--checkpoint` und `--trusted-checkpoint` rekonstruiert ein neuer
   Prozess alle bisherigen Buchungen und vergleicht den vollständigen
   Zwischenstand vor dem nächsten Ereignis. Das gilt auch im leeren
   Zustand. Die Probe belegt Wiederaufnahme aus synthetischen Eingaben.
   Die operative Wiederaufnahme und externe Kapitalfreigabe bleiben unbelegt.
