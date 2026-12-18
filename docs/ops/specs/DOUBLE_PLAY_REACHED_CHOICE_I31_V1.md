---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_REACHED_CHOICE_I31_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I31 · Was ändert der jüngste Lernbeleg am erreichten Ausstieg?

Ausgangsstand `352831974` aus I30. **Eine wirtschaftliche Verbesserung durch
neues Wissen bleibt offen.** In den beiden historischen Paper-Sitzungen hat
der fortgeschriebene Kandidat drei Prognosen an einem offenen Konto umgesetzt.
Bei allen drei fehlte nach Weglassen der jüngsten Messung eine zweite
Schätzung. Der einzige Richtungswechsel zwischen zwei berechenbaren
Prognosen lag nach der Schließung.

## Prüfgegenstand

[I07](DOUBLE_PLAY_PREREGISTRATION_I07_V1.md) trennt REOPEN vom Gewinnschutz.
Der Ausstieg ist vorgegeben. Die Kontrolle eröffnet sofort die Gegenposition.
Der Kandidat dreht bei positiv geschätztem Nettovorteil und schließt sonst.
Der [Leser](../../../scripts/ops/verify_reached_choice_i31_v1.py) prüft
den REOPEN-Entwurf, die gebundenen Regeln, die Experimente und Parameter
beider Varianten, die Auswahl, die Kontraktwährung und die Referenz aus
[I14](DOUBLE_PLAY_TEST_RECOVERY_I14_V1.md). Es geht um zwei zuvor gesehene
Sitzungen mit dem Vermerk `DIAGNOSTIC_ONLY`.

[I12](DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1.md) und I14 belegen im
gebundenen Archiv null unabhängige Paare, zwölf offene Kriterien und
`WAIT_FOR_REGISTERED_SHADOW_1`. Es fehlen der vorgängige Auftrag und die
neue Folge aus Shadow 1, Paper 2, gemeinsamer Festlegung, Shadow 4 und
Paper 5. Der [Shadow-Befund aus I30](SHADOW_FEEDBACK_I30_V1.md) enthält
Marktbeobachtungen ohne Einstieg. Er liefert keine nachträgliche
Registrierung. Der Leser belässt Generationswechsel, erste Entscheidung
unter einer neuen Referenz und unabhängige Verbesserung leer.

## Nachweiskette

1. Der [I09-Leser](../../../scripts/ops/prepare_double_play_forecast_loop_v1.py)
   prüft den Originalvergleich aus Schritt 13 mit seinem ursprünglichen
   Digest `ca3f663a539230b621de55c32ebd2517c50e822adef13346dd869e7932c84024`.
   Seit I29 hat der verwendete Gedächtnisleser andere Quellbytes. Die
   getrennten SHA-256-Werte stammen aus `693a3f702` und `84094ce9e`.
   Nur für die Prüfung der heutigen Quellen wird im Speicher genau dieser
   Eintrag ersetzt. Der gesamte abgeleitete Vergleich muss
   `6ffc440d271648ef72eee2a0329ab2a0073ad74e24ecb0c23cc755ac770bdb2d`
   ergeben. Schritt 12 wird neu berechnet und gegen das Original geprüft.
   Schritt 11 und alle weiteren Quellbindungen prüft der bisherige Leser.
   Der erneut berechnete [I09-Bericht](DOUBLE_PLAY_FORECAST_LOOP_I09_V1.md)
   muss dem Original einschließlich aller 159 Prognosefenster entsprechen.
2. Aus den Büchern der Schritte 7 bis 9 werden die Buchungen und 12.816
   Fenster für 4.272 Beobachtungen zu 30, 60 und 180 Sekunden neu gerechnet.
   Nur 60 Sekunden ab simuliertem Fill dienen als primärer Horizont.
   Die Original-, Kontroll- und Kandidatenpfade müssen die drei jeweiligen
   Prüfsummen aus Schritt 15 ergeben. Auf den einzelnen Fall bezogen werden
   Prognose, Feedback, Lernbeleg, Messung und
   [I15-Abnahme](DOUBLE_PLAY_ACCEPTANCE_I15_V1.md) abgeglichen.
3. Die [Gegenprobe](../../../src/experiments/double_play_reached_choice_v1.py)
   ermittelt je Sitzung, Instrument, Währung, Richtung und Horizont den
   bei der Beobachtung bereits verfügbaren Zustand. Entscheidend ist die
   **streng frühere Kenntniszeit**. Das normierte Ergebnis des Vorläufers
   ist der Nettovorteil der Drehung gegenüber dem Schließen geteilt durch
   den damaligen Zielnominalwert. Der Leser bewertet denselben Auftrag mit
   dem vollständigen Zustand und mit dessen direktem Vorgänger. Er prüft
   beide Versionen und die numerische Schätzung in der aktuellen
   Kontraktwährung vor dem Fill. Erster Gebrauch und Wiederholung bleiben
   getrennt.
4. Alle früheren Ereignisse des eigenen Kontos bleiben gleich. Nur an
   der geprüften Stelle wird das Signal ersetzt. Vorheriger Cursor, Buch,
   Wartezustand, Eigenkapital und Margin müssen übereinstimmen. Für eine
   erreichte Modellwahl werden Fill, Seite, Menge, Bestätigung und
   resultierende Position geprüft. Vor der ersten eigenen Schätzung dreht
   die Startregel (`PREFIX`). Danach stoppt eine fehlende Prognose die
   Fortsetzung (`NO_FORECAST`). Ein geschlossenes Konto bleibt pausiert.
5. Die Bewertung verwendet das erste passende Endbuch vor dessen eigener
   Aktion, höchstens fünf Sekunden verspätet. Fehlende Tiefe, ungeklärtes
   Funding, eine weitere Drehung im Fenster oder eine Schutzwarnung
   verhindern die Zurechnung. Bei vergleichbaren Endwerten muss die Differenz
   des Eigenkapitals sowohl den beiden Nettoergebnissen als auch der
   nachgerechneten Differenz der Aktionen entsprechen. `knowledge_net`
   verlangt zwei tatsächlich umgesetzte Modellwahlen. `versus_default`
   misst den Vergleich mit der Startregel, `versus_always_turn` den
   Vergleich mit der Kontrolle. Fehlende Beträge bleiben leer.

## Einzelfälle

| Sitzung und Revision | Bücher | Wechsel | Gemeinsame Ausstiege | Messungen | Später gelesen | Modellwahl am offenen Konto |
|---|---:|---:|---:|---:|---:|---:|
| UP-USDT-SWAP · 8372691855028772 s2 · `e34039a59` | 241 | 10 | 6 | 2 | 1 | 1 |
| BTW-USD_UM_XPERP-311024 · 49590594194 s5 · `6fe834f15` | 4.031 | 47 | 47 | 42 | 41 | 2 |

Ein UP-Veto und drei davon abhängige Fälle bleiben ausgeschlossen. Acht
der 53 gemeinsamen Ausstiege haben ein verspätetes Endbuch, einer kein
Endbuch. Von den 44 gemessenen Belegen gehen 42 später in eine Schätzung
ein. 41 sind beim ersten Lesen zugleich der jüngste Beleg. 43 isolierte
Schätzungen ändern sich bei der Gegenprobe. Für 38 davon liegt ein
Messwert vor. Keines dieser Paare erreicht das offene Kandidatenkonto.

| Vorläufer → Entscheidung | Neue Schätzung, gerundet | Mit Beleg | Ohne Beleg | Netto gegen ständiges Drehen |
|---|---:|---|---|---:|
| UP `3b346831` → `d24df2e1` | −0,30211650 USDT | Schließen | Startregel dreht | Endbuch verspätet |
| BTW `9e1250d0` → `9310d33c` | +0,07681233 USD | Drehen | Startregel dreht | 0 USD |
| BTW `0bd8dbb1` → `f73bed62` | −0,01871419 USD | Schließen | Keine Prognose | −0,00030170 USD |

Beim ersten BTW-Fall enden die drei vergleichbaren Pfade bei 24,41524515
USD. Beim zweiten stehen 24,25312625 USD des Kandidaten den 24,25342795
USD der Kontrolle gegenüber. Der Vorteil der Drehung setzt sich aus
+0,1506 USD Markbewegung, −0,1292 USD Ausführung, −0,02109830 USD Gebühren
und 0 USD Funding zusammen. Für das Konto ohne Schätzung gibt es hier
keinen Endwert. USD und USDT werden getrennt ausgewiesen.

Im späteren BTW-Fall `b207b839` ändert `a2445796` die isolierte Schätzung
von +0,00356843 auf −0,01273499 USD. Die rechnerisch vermiedenen
0,13356570 USD setzen ein offenes Konto voraus. Seit `f73bed62` sind
beide Wiederholungen an dieser Stelle `PAUSED`. Es entstand keine
Ersparnis auf diesem Konto.

## Reproduktion und Grenzen

`ARCHIV` bezeichnet das lokale Prüfarchiv. Die Neuberechnung benötigt
außerdem die ursprünglichen Belege und die von I29 gelesenen historischen
Git-Objekte. Die Ausgabe erfolgt als JSON auf der Standardausgabe.

```bash
./scripts/pt -B -m scripts.ops.verify_reached_choice_i31_v1 "$ARCHIV"
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_reached_choice_v1.py
```

SHA-256 des Berichtsinhalts
`4cbed1a30c2563afc1e9d60a4f03be27c873691011322c455131470346161165`.

Die [Tests](../../../tests/ops/test_double_play_reached_choice_v1.py)
enthalten synthetische Gewinne, Verluste und Gleichstände. Die beiden
historischen Sitzungen bleiben eine nachträgliche Diagnose. Der Vergleich
ändert genau eine spätere Wahl bei festgehaltener Vergangenheit. Eine
andere gesamte Lerngeschichte, unabhängige Robustheit, ein gemeinsames
Kapitalergebnis, produktive Wiederaufnahme und fachliches Zweitvotum
bleiben offen. Es gibt keine Trainings-, Wechsel- oder Betriebsfreigabe.
