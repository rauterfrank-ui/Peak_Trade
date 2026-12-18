---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_ACCEPTANCE_I15_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I15 · Einzelabnahme und getrennte Endurteile

17.12.2026 · Technische Prüfung durch Codex auf a529cd6ce. Eine zweite
fachkundige Person hat die Ergebnisse noch nicht bestätigt. Die
[Abnahme](../../../src/experiments/double_play_acceptance_v1.py) belässt
`second_review` und jede Einzelbestätigung leer. Sie startet keinen
Handelslauf und erteilt keine Lern-, Wechsel- oder Betriebsberechtigung.

## Herkunft und Reichweite

Der [Leser](../../../scripts/ops/prepare_double_play_acceptance_v1.py)
bindet die 42 Quellen von [Schritt 39](DOUBLE_PLAY_FINAL_AUDIT_V1.md),
den Integrationsplan, die lokale Übernahmequittung von I01, die
Entwicklungsrevisionen I02–I14, acht versiegelte Integrationsberichte und
die konkreten Kontrolltests. Die frühere Übergabe von 6d1267a89 prüfte
47 Pfade, vier Bindungen und drei Dienste. POLL_OK bei leerer Auftragsmenge
bleibt ein damaliger Befund. Der getrennte Slot-Checkout stand bei e876eb0ac.

Der historische Plan kommt aus dem Desktop-Commit b15ce827d. Die Ergänzung
19a in 87f8236 bleibt über I02, I10 und I14 berücksichtigt. Der Blueprint in
Downloads hat SHA-256 `f8fce9b4274cdcfe9ae2dcca9aaa7cdc7134099d496224f592ef8a5cacc90f52`.
Zum einmaligen vollständigen Nachvollzug des alten Abschlusslesers wurden die
vier Plantexte aus Git in ein temporäres Verzeichnis gelesen und ausschließlich
die Prüfsummen der 46 Komponenten des Messplans aus 2efeab0af gebildet.
Die aktuelle Abweichung in zkp_paper_entry_v1.py ist in
[I14](DOUBLE_PLAY_TEST_RECOVERY_I14_V1.md) beschrieben. Die erneute Berechnung
einschließlich 21, 27 und 38 ergab exakt den früheren Inhaltsdigest
`3f4fdbafc337716d8228edd45aba113564de9d83a452307760d2f6c0070c1dca`.
Der I15-Leser selbst prüft die ursprünglichen Bytes, berechnet den Fall- und
Masterabgleich erneut und liest die gebundenen Zwischenberichte. Die alten
Hosts und Marktsitzungen werden dabei nicht neu gestartet.

### Die 204 Werte

Für alle 66 Dateien wurden die Originalzeilen aus cdafbedd4, die Vorkommen
bei 57c47f742, die Zuordnung in [I04](SLOT_FIXED_VALUE_AUDIT_I04_V1.md)
und die Bytes auf a529cd6ce verglichen. Nr. 54 wanderte von 943 auf 946,
Nr. 80 von 1228 auf 1229. Die übrigen 202 Zeilennummern stimmen überein.
Im Feld `values` stehen Originaltext, Herkunftsverweis, Einheit, Zweck,
getestete Slots und heutige Fundstellen. Die frühere Herkunftszuordnung aus
I04 bleibt dort als solche gekennzeichnet. Die 15 externen Ursprünge
128–142 wurden für I15 nicht erneut aus dem Novemberarchiv geladen.

Beim erneuten Lesen ab I48 müssen 65 Dateien vollständig mit a529cd6ce
übereinstimmen. Für [die Bewegungskosten](../../../src/ops/portfolio_capital_reservation_budget_v1/absolute_movement_cost_v1.py)
prüft der Leser zusätzlich den Merge b1175486c. Nur der Wechsel von
`asdict(registration)` zu `registration.record_v1()` im Startbeleg ist
zulässig. Ohne Unterbrechung bleibt das ursprüngliche Format erhalten.
Bei Unterbrechungen enthält der Beleg auch die Zeitnachweise. Nr. 98
bleibt in Zeile 439 bei `survival_ratio_mapping=False`.

Die eingebettete [I14-Prüfung](../../../scripts/ops/prepare_double_play_test_recovery_v1.py)
vergleicht alle 46 Quellen des Messplans. Zu der bereits belegten Abweichung
beim Paper-Einstieg kommt genau die Wirtschaftsauswertung aus 382708610
hinzu. Sie prüft den angeforderten Slot und die Verfügbarkeit des Pakets.
Erst nach Prüfung der vollständigen Neuberechnung rekonstruiert
[I31](../../../scripts/ops/verify_reached_choice_i31_v1.py) die damalige
[I33-Quittung](DOUBLE_PLAY_FIRST_READ_I33_V1.md) mit dem ursprünglichen
Quellverzeichnis des Plans. I32 und I40 behalten ihre bisherigen Referenzen.

106 Prüfparameter, 28 Ersatzwerte, 28 festgelegte Regeln, 27 Annahmen und
15 ungenutzte Beispiele ergeben 204 Stellen. Für 22 Stellen enthält I04
eine Slotspur. Die Kartenkontrolle variiert u. a. 0,02 und die drei 0,8
im historischen Replay. Es gibt keine pauschale Kalibrierung der Fundstellen.
Die Abstandsvorgabe 200 aus der Gewinnschutzkontrolle ist von 200 Basispunkten
Bruttovorteil zu unterscheiden. Bei 241 und 4 031 früheren Beobachtungen
gab es null Auslösungen der Abstandskontrolle. Eine unabhängige Ablösung im
Betrieb ist offen. Der Ausstieg bleibt von einer neuen Seite getrennt.

## Vier Belege für die Zweitprüfung

Jede Zeile steht im Archiv unter `examples` mit voller Identität, Sitzung,
Revision, Quellbezügen, Beobachtung, Fill und Kenntniszeit. Die Prognose ist
Umkehr minus Schließen. Die Fensterbewertung ist Kandidat minus Basis.
Der 60-Sekunden-Horizont gehört zur damaligen Studie.

| Fall und Entscheidungsanfang | Befund | Wirkung |
| --- | --- | --- |
| positiv · UP 17a69960 | −0,0620 Mark, −0,0310 Ausführung, −0,02335850 Gebühr, Funding null ergeben −0,11635850 USDT für Umkehr minus Schließen | +0,11635850 USDT im Einzelfenster. Kandidat bereits pausiert. Kein Kontogewinn. |
| negativ · BTW f73bed62 | +0,1506 Mark, −0,1292 Ausführung, −0,02109830 Gebühr und Funding null ergeben +0,00030170 USD | Tatsächlich erreichte Wahl Schließen. Gegenüber Umkehr −0,00030170 USD. Ausstieg gegenüber Halten separat +0,06156920 USD. |
| abgelehnt · UP 3b346831 | Frühe Schätzung fehlt. Spätere Nettodifferenz −0,30251350 USDT. OPT meldet Wiederholung ohne neue Begründung | Meta schließt die Wiederholung. Keine neue Marktprobe, kein Prognoseupdate und kein Kandidatenwert aus der späteren Beobachtung. |
| offen · UP d24df2e1 | Prognose rund −0,30211650 USDT. Kandidat schließt. Endbuch zu spät | Kein gültiger Endwert, kein Fehlerwert, kein Nullersatz. |

Die Kategorien bezeichnen verschiedene Fragen. Auch ein positiver
Fensterbefund kann zu einer abgewiesenen Suchwiederholung gehören.
Alle 57 Entscheidungen wurden zwischen 12, 17, 18, 21 und 27 sowie
I09, I11 und I14 abgeglichen. Der Nachbarbeleg aus derselben Sitzung
war jeweils für sich gültig. Der falsche Bezug scheiterte 57-mal genau
mit `REGIME_SWAPPED`. Eine beschädigte Prüfsumme würde diese Gegenprobe
nicht erfüllen. Alle 4 272 Kontexte aus 19 wurden an Zeit, Entscheidung,
Schutz, Markt und Vorzustand aus I10 gebunden.

## Master und Endurteile

Die Tabelle `I15-Master-2026-12-17.csv` ist eine Leseansicht von
`master` im Prüfarchiv. Historische Nummer, Soll, ursprünglicher Leser als
fachlicher Verantwortungsbereich, Revision, Gegenprobe und Urteil stehen
je Zeile zusammen. Die konkreten Prüfungen unter `controls` ergänzen die
Fehleingaben aus `rejected_defects`. Elf Rechte wurden einzeln geprüft,
einschließlich USE_CONFIRM_TOKEN aus 1526, das in § 25 nicht wiederholt wird.

Von 76 Zeilen betreffen 47 einzelne Pfade. 35 stimmen in diesem begrenzten
Umfang überein. Offen bleiben 1550, 1679, 1681, 1766–1768, 1821, 2182,
2183, 2227, 2267 und 2311. Alle 29 Zeilen von § 25 betreffen das
Gesamtsystem. Davon verweisen 28 auf frühere Kriterien, 2663 fragt nach
dem geschlossenen Lernkreislauf. 2668, 2671, 2673 und 2678 waren in 39
als lokaler Treffer geführt. I15 erhält diese Beobachtungen beim
Einzelpfad und lässt die übergreifende Abnahme offen. Insgesamt gibt es
48 verschiedene Kriterien. Die Zeilenzahl misst keinen Fertigstellungsgrad.

| Aussage | Ergebnis, erreichter Verbraucher und verbleibende Grenze |
| --- | --- |
| Einzelfall erklärt | Teilweise. 44 vollständige Folgemessungen, davon 41 mit Wahl. 28 positiv, zehn negativ, drei gleich. Zwölf Fälle unzureichend, vier unzulässig. Auf dem gemeinsamen Pfad ein Verlust, ein Gleichstand, ein offener Fall. Vollständige Hostwiederholung und zweite Person fehlen. |
| Forschungskreis | Offen. I08 bestätigt 9 637 Belege zu denselben Fällen. I12 hat null registrierte Shadow-Messungen und Paper-Paare. Zwölf Prüfgrößen bleiben ungeklärt. |
| Selbstlernen | Offen. 159 Fenster über 30, 60 und 180 Sekunden. Bei 60 Sekunden 43 geänderte Schätzungen und eine geänderte Wahl außerhalb des erreichten Pfads. Von 38 messbaren Paaren sank der absolute Fehler 22-mal und stieg 16-mal. Unabhängige Vorhersage und fortlaufender Abruf fehlen. |
| Optimierung und Meta | Offen. Bei 114 Kontrollen blieb die Wahl gleich. Schleife C umfasst 108 Gruppen, darunter zwei Bayesian-, 81 Muster-, 21 Strategie- und vier Umsatzgruppen. 3 297 Rückmeldungen schließen 832 Verschlechterungen ein. Eine besser wirkende neue Suche bleibt unbelegt. |
| Eigenständige Testverbesserung | Offen. I14 belegt Wechsel und Rückfall in zwei synthetischen Generationen sowie Prozessneustart. Kein genehmigter echter Wechsel, keine unabhängige Nettowirkung. |
| Gesamtziel | Offen. 18 Portfoliopaare ohne gleiche Lesezeit, kein gemeinsames Konto, keine vollständigen Betriebs- und Stabilitätsnachweise. |

Die 80 Pflichtprüfungen stehen unter `robustness` mit Originalergebnis,
Grenze und Ursache. 38 sind diagnostisch, acht Fehleingaben wurden abgewehrt,
31 bleiben offen und drei Regimestresstests scheitern. Die historische
Mindestbelegung von 0,15 unterschreiten UP Basis bull 24/187, UP Kandidat
bull 13/241 sowie BTW Kandidat bear 63/4031 und bull 72/4031. Die Aussage
betrifft die Belegung. UP scheitert an Vergleichbarkeit, BTW an der
Evidenz trotz Vergleichbarkeit. Beide bleiben ohne Rang.

Die Meta-Referenz und Kaufman-Prüfung bestehen. Beim gesonderten Nachlauf
der Ehlers-Registrierung und des CSRHR-Programmvertrags bestanden 15 von
16 Tests. Der Ehlers-Test `test_preconditions_and_deterministic_registration_digest`
findet bei ungesetztem Archivstamm die Originaldatei
`accounting_reconciliation.json` für 20260710T115835Z nicht. Der Befund
aus [I10](DOUBLE_PLAY_ROBUSTNESS_REVIEW_I10_V1.md) bleibt offen. Der alte
Registereintrag mit sechs Trades bei Mindestzahl 50 ersetzt keine Abrechnung.

## Unabhängig nachprüfen

Der folgende Aufruf benötigt das lokale Prüfarchiv, die Desktop-Git-Historie,
den Blueprint, die Übergabequittung und die angegebenen Git-Objekte.
Die Pfade lassen sich mit `--desktop`, `--blueprint` und `--handover` angeben.
Der Leser schreibt keine Arbeitsdateien in diese Quellen. Die explizite
Wiederholung führt 20 benannte Offline-Testdateien mit temporären
Testverzeichnissen aus.

```sh
ARCHIV="$HOME/Documents/ChatGPT/Peak Trade/PeakTrade-Pruefarchiv"
BELEG="$ARCHIV/I15-Gesamtabnahme-2026-12-17.json"
PIN=ce2907a919318f7275c5dde218c3d94ee40cfb54ae8b324fb333495d9141a234
./scripts/pt -B -m scripts.ops.prepare_double_play_acceptance_v1 "$ARCHIV" --verify "$BELEG" --trusted "$PIN" --reproduce
```

Ohne `--reproduce` prüft der Leser die gespeicherten Testbezüge und
berechnet die Auswertung erneut. Für die vollständige Einzelansicht
`--case positiv`, `--case negativ`, `--case abgelehnt` oder `--case offen`
ergänzen. Erwartet werden die vier verschiedenen Identitäten oben und die
jeweilige Ablehnung der Vertauschung. Die [I15-Tests](../../../tests/ops/test_double_play_acceptance_v1.py)
prüfen zusätzlich vorgetäuschte Bestätigungen, Kosteneingriffe, Zeitfehler
und Rollen. Die zweite Person muss ihren Befund getrennt festhalten. Ein
erfolgreicher Programmaufruf bestätigt keine Person und erteilt keine Freigabe.
