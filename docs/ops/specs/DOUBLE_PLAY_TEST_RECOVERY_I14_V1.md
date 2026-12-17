---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_TEST_RECOVERY_I14_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I14 · Genehmigung, erster Testabruf und kontrollierte Wiederaufnahme

Stand 17.12.2026 auf ad358ae0b. Für die archivierten Fälle bleibt das Urteil
**WAIT_FOR_REGISTERED_SHADOW_1**. Kein Vorschlag, kein Wechsel, keine
Wiederfreigabe. Die [Testumgebung](../../../src/experiments/double_play_test_recovery_v1.py)
führt die Folgeentscheidungen ausschließlich in einer temporären Kopie aus.

## Herkunft und Einzelbelege

Der [Archivleser](../../../scripts/ops/prepare_double_play_test_recovery_v1.py)
bindet Schritt 27, Schritt 28, I10, I12 und I13 an eigene Prüfsummen.
Er rekonstruiert den Befund aus [Schritt 28](DOUBLE_PLAY_TEST_REFERENCE_V1.md)
einschließlich der zwei Masterquellen und gleicht jeden Fall mit der Sitzung,
dem Entscheidungsbezug, dem GVEF-Beleg und seiner Lernquittung ab. Die
historischen Originale enthalten `AUTONOMOUS_CHAMPION_SWAP=false` (Masterzeile
2039). Der aktuelle Champion-Vertrag verbietet Beförderung und Auftrag.
Schritt 28 aus 0fd4d66ed hält einen Testverweis in einem Prozess.

Der Messplan aus Schritt 11 bindet 46 verschiedene Dateien an 2efeab0af.
Die heutige Neuberechnung von Schritt 27 meldet korrekt `REOPEN_PLAN_READBACK`.
Nur [zkp_paper_entry_v1.py](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_entry_v1.py)
hat durch I04 in bbdb698d2 andere Bytes. Damit ändern sich auch die
Strategieidentitäten und das Plansiegel. Zur Gegenprobe wurden in einem
separaten Prozess ausschließlich die Komponentenprüfsummen aus den Git-Blobs
von 2efeab0af ermittelt. Die erneute Berechnung mit den Originaldaten aus
07–26 ergab exakt `dcc19f6d521d93df414d0679059d6498f7bb22a87004e9bb58561e9b4843a0f8`.
Der I14-Leser verwendet diesen gebundenen Bericht und prüft die Git-Blobs
erneut. Er führt keine historische Quellfassung aus. Beide Dateidigestwerte
stehen in `plan.changed`. Das alte Urteil gilt nur für den damaligen Stand.

| Historische Einzelfälle | UP in USDT | BTW in USD |
| --- | ---: | ---: |
| Messpunkte aus I10 | 241 | 4 031 |
| Seitenwechsel | 10 | 47 |
| Positiv / negativ / gleich | 1 / 0 / 0 | 27 / 10 / 3 |
| Unzureichend / unzulässig | 5 / 4 | 7 / 0 |
| Auf dem gemeinsamen Entscheidungspfad erreicht | 1 | 2 |
| Davon positiv | 0 | 0 |

Jede Beobachtung enthält Quellzeit, Original, Prognose einschließlich
Kenntniszeit soweit verfügbar, tatsächlich erreichte Wahl, Messwert und
Empfänger. Für die vier unzulässigen Fälle fehlt eine verwertbare Prognose.
Die Zahlen unten sind zur Anzeige gerundet. Das Archiv erhält die Genauigkeit
der Quellen. Erwartung und Folgemessung bedeuten Umkehr minus Schließen.

| Erreichter Fall | Erwartung | Basis → Kandidat | Folgemessung | Folgerung |
| --- | ---: | --- | ---: | --- |
| UP | −0,30211650 | Umkehr → Schließen | fehlt | Kein gemeinsames Ende |
| BTW zuerst | +0,07681233 | Umkehr → Umkehr | +0,02733930 | Keine Änderung |
| BTW danach | −0,01871419 | Umkehr → Schließen | +0,00030170 | Umkehr war vorteilhafter |

Der gesamte historische BTW-Kontounterschied von +0,56008065 USD ergibt
sich aus −0,3535 vor Gebühren und +0,91358065 Gebührenersparnis. Er ist
diagnostisch. Die 43 geänderten Schätzungen und die eine geänderte Wahl
bei Entzug eines Vorgängers aus [Schritt 27](DOUBLE_PLAY_DECISION_CYCLE_V1.md)
beschreiben eine andere Gegenprobe. Neun abgelehnte Wiederholungen bleiben
bei Suche und Meta. Die Schleifen A, B und C sind im Beleg von Lernweg A
getrennt.

Die sechs Shadow-Abbrüche umfassen zwei Datenlücken, ein Fundingfenster
vor Start, einen Transportfehler und zwei erschöpfte Wiederverbindungsbudgets.
Fünf Manifeste und ein Quellenbeleg führen zur Datenprüfung. Keine Messung.
Alle 4 278 Quittungen aus I10 bleiben ohne unabhängiges Schutzurteil und
ohne Training. I12 hat null registrierte Paare und zwölf ungeklärte
Prüfgrößen. Für die 18 Paarprüfungen aus I13 gibt es keine gleichen
Lesezeiten und keinen belegten gemeinsamen Kontoverlauf.

## Übergänge und Verantwortlichkeiten

1. **Basis lesen.** Die erste Entscheidung bindet den ursprünglichen
   Parameterstand an Sitzung, Auftrag, Daten, geladene Bytes, Marktbeobachtung
   und Schutzantwort. Der Test verwendet den vorhandenen Leser aus Schritt 24.
2. **Prüfen.** Schritt 27 vergleicht den gepaarten Nettoeffekt in derselben
   Kurswährung. Schritt 28 prüft das unabhängige Urteil und die fünf Bereiche
   Kosten, Risiko, Regime, Portfolio und Mehrfachtests. Bei einer offenen
   Prüfung wartet der Versuch. Ein negatives Urteil erhält die Basis und
   sperrt die schon ausgewerteten Daten für einen neuen Vorschlag. Ein
   Risikoveto stoppt. Nur ein positiver Befund geht weiter.
3. **Vorschlag abgleichen.** I12 muss die Rückgaben der Slots 1, 2, 4 und 5
   vollständig lesen können. Paper 2 und 5 werden mit Auftrag, Messung,
   Datensatz und Sitzung verbunden. I13 prüft den verknüpften Portfoliobeleg
   samt Währung, Instrument, Konten, Machbarkeit und kanonischen Verweisen.
   Die fachliche Bestätigung kommt von außen. Kontrollwerte gelangen in keine
   Optimierung. Das Journal merkt sich verwendete Reihen, Gruppen und Daten.
4. **Gesondert genehmigen.** Nur die passende Testfreigabe für Eigentümer,
   Vorschlag, Vorgängerversion, Ziel, Rückfallregel und Zeitfenster erlaubt
   den Wechsel. Der erste spätere Leseauftrag muss frisch sein. Für denselben
   Fall berechnet die ursprüngliche Basis ihre Wahl erneut. Ein abweichender
   Parameterwert allein belegt keine abweichende Entscheidung.
5. **Zurücknehmen.** Schutzfall, Verlust oder Versionsfehler führen zum
   geprüften Vorgänger. Bei abgelaufener Erlaubnis oder fehlerhaftem Abruf
   bleibt die Entscheidung aus. Die Rücknahme hält die Basis gesperrt.
   Ein Konflikt mit einer anderen Vorgängerversion verriegelt die Instanz.
6. **Wiederaufnahme prüfen.** Eine eigene Freigabe bindet Vorfall, Kopf,
   Eigentümer, Begründungsbeleg, Genehmigungszeit, Wartezeit und Ablauf.
   Zeiten sind ganzzahlige Nanosekunden. Die Wartezeit beginnt bei
   Genehmigung und darf nur mit expliziter Vorgabe null sein. Am Ablauf
   endet die Erlaubnis. Ein neuer Gefahrenbefund während der Wartezeit
   verwirft die Freigabe. Ein anschließender Abruf braucht nochmals einen
   frischen Befund und dieselbe freigegebene Schalterfassung.
7. **Wirkung belegen.** Der gesperrte Vorgänger bleibt erhalten. Eine neue
   Testkopie lädt die ursprüngliche Basis. Erst nach ihrem erfolgreichen
   Erstabruf darf eine weitere Generation beginnen. Die ursprüngliche Basis,
   Frage, Kompatibilität und Ausführungslogik bleiben gebunden.

### Schutz und Konten

Der Risk-Gate-Leser aus 06af3bbec und die Master-Grenze lesen über I10
ausschließlich die Schalterkopie. `enter_long` prüft das Veto gegen einen
neuen Einstieg bei abgeglichener leerer Position. Es entsteht kein Auftrag.
Erforderlich sind ACTIVE, kein zusätzliches Umgebungs-Veto, Ursache behoben,
keine Gefahr, keine ungeklärten Aufträge, Position und Reservierung null
und abgeschlossener Abgleich. DISABLED, fehlende oder mehrdeutige Zustände
reichen nicht aus. Ein geänderter Dateiinhalt einschließlich einer neuen
verwalteten Generation entwertet die vorherige Freigabe. Byteidentische
Zwischenwechsel einer alten Datei ohne Generation sind zwischen zwei
Lesezeitpunkten nicht erkennbar.

Die 300 Sekunden aus dem allgemeinen Kill-Switch-Kern sind ein Default.
Die null Sekunden des verwalteten Schreibers gelten für die interne Abbildung
der bereits geprüften Freigabe. I14 übernimmt keinen dieser Werte als
Frist. Die drei Sekunden im Test trennen die Zeitpunkte vor und bei Ablauf.
Der individuelle Gewinnschutz bleibt unverändert.

Die vier I10-Proben verwenden historische Paper-Bücher in zwei Testmodi.
Das Veto verhindert Einstieg, Umkehr und Wiedereinstieg. Es lag kein zu
stornierender Auftrag vor. Nur der reduzierende Fill schloss die Position.
Nach zwei Fills entsprechen freie Mittel dem Startwert plus realisiertem
Ergebnis abzüglich Gebühren und Funding. UP ergibt 25,0304 + 0,094 −
0,024433 = 25,099967 USDT. BTW ergibt 25 − 0,196 − 0,0243684 =
24,7796316 USD. Funding, Margin und Position sind jeweils null. Dezimalstellen
dürfen variieren, ein Restbetrag scheitert. Keine reale Slotwirkung belegt.

## Reproduktion und Grenzen

Die [Tests](../../../tests/ops/test_double_play_test_recovery_v1.py) verwenden
synthetische Zeiten und getrennte Serien. Zwei Generationen lesen bei
−0,4 USD für den Kandidaten Schließen gegenüber Umkehr in der Basis. Nach
der Rücknahme liest die Basis wieder Umkehr. Bei +0,4 USD wählen beide
Umkehr. Diese Eingaben prüfen die Entscheidungsrichtung. Sie liefern
keinen Marktnachweis und keine neuen Schwellenwerte.

SQLite serialisiert die Übergänge in einem temporären Verzeichnis.
Vor jedem Übergang werden Verkettung und Implementierungsstand geprüft.
Ein Abbruch nach Einfügen vor Commit, ein neuer Prozess vor der ersten
Folgeentscheidung und konkurrierende Wiederholungen prüfen die Grenzen.
Eine Dublette erhält nur die Quittung. Das Journal dokumentiert für Lernweg A
die jeweilige Entscheidung und den Schutzbefund ohne Trainingsrecht.
Der Elternprozess hält die Kopie während des Arbeiteraustauschs. Sein
Ende räumt sie auf. Kein Nachweis für Hostabsturz, Stromausfall oder Betrieb.
Der Aufrufer muss vertrauenswürdige Prüfsummen und Berechtigungen liefern.
Eine Prüfsumme allein bestätigt keine Person.

```sh
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_test_recovery_v1.py
./scripts/pt -B -m scripts.ops.prepare_double_play_test_recovery_v1 "$ARCHIV" --verify "$ARCHIV/I14-Testwechsel-und-Wiederaufnahme-2026-12-17.json"
```

Der zweite Aufruf liest das lokale Prüfarchiv. Erwarteter Inhaltsdigest
`cf7b62cf394b7382efb066e727f6ced7d509029d564e1fc43084e79a5ef14aa0`.
Ein neuer registrierter Shadow-Auftrag, unabhängige Bestätigung, ein
gemeinsames Portfolio und eine ausdrückliche Testfreigabe bleiben offen.
Keine Änderung an Champion, Live, Testnet, Schutzdateien oder Slotbetrieb.
