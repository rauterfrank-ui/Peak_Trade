---
docs_token: DOCS_TOKEN_SLOT_FIXED_VALUE_AUDIT_I04_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I04 · Welche Festwerte erreichen die Entscheidung?

Basis `0863b96f6` nach I03. Geprüft wurden lokale, isolierte Paper- und
Shadow-Abläufe. Die hier gezeigten Messungen stammen aus Testmärkten.
Kein Betriebsstart, keine Änderung an Buchungen, Modellen oder Handelsrechten.

**Befund.** Bei identischer leerer Ausgangslage mit Instrumentenkarte bleibt
der wirtschaftliche Vergleich unabhängig von den alten Annahmen. Die
Nachverfolgung hing bisher indirekt davon ab. Ein negatives Survival-Urteil
konnte das Replay von `blocked` auf `no_action` umstellen. Damit verschwanden
trotz bestätigter Richtung der Fall und alle späteren Messfenster.
Eine offene Position ist eine andere Ausgangslage. Dort kann die alte
Bewertung bereits verändern, ob es überhaupt zum nächsten Flat-Zustand kommt.

## Wo die Zahlen wirken

1. **Markt und Karte.** Paper 2/5 und Shadow 1/4 lesen zum Entscheidungszeitpunkt
   Instrument, Mark, Buch, Vertrag, Budget und Richtung. Der
   [Host](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_numeric_entry_admission_v1.py)
   bindet bei abgeglichenem Leerstand den [Kartenvergleich](../../../src/ops/slot_entry_review_v1.py)
   vor dem Replay. Ohne belegte externe Herkunft der wirtschaftlichen Eingaben
   bleibt die Eröffnung gesperrt. Bestehende stärkere Sperren bleiben wirksam.
2. **Historische Rechnung.** Der [Replay](../../../src/trading/master_v2/integrated_offline_trading_logic_replay_v1.py)
   setzt die Werte pro aktiver Seite erneut. Der Positivtest `42d858a4c`
   und der Replay-Aufbau `540b8cfdb` vom 30.06.2026 belegen den Prüfzweck.
   Für die genaue Höhe fehlen empirische Kalibrierung, Prognosehorizont und
   Bindung an das jeweilige Instrument. Der archivierte UP-Fall aus Schritt 05
   erklärt die frühere Freigabe. Die Gegenproben hier verwenden frische Testfälle.
3. **Entscheidung.** Der [Survival-Leser](../../../src/trading/master_v2/survival_assessment_v1.py)
   prüft Vollständigkeit, Nettoerwartung und jedes Verhältnis einzeln.
   Im Ausgangsfall verbleiben 200 − 5 − 2 − 5 − 2 − 1 = 185 Basispunkte
   gegenüber mindestens 10. Die drei 0,8 erreichen jeweils 0,5 und der
   Puffer 0,2 erreicht 0,1. Gleichheit reicht. Dieses `pass` liefert
   für die heutige Karte weder eine erwartete Rendite noch eine Zulassung.
4. **Beobachtung.** Die [Nachverfolgung](../../../src/ops/slot_entry_followup_v1.py)
   erhält das zugehörige Replay aus beiden Hosts. Sie übernimmt wie bisher
   den belegten Grund `SLOT_ENTRY_NO_FLAT_FORECAST` bei `blocked`.
   Bei `no_action` braucht sie zusätzlich genau eine bestätigte, passende
   Richtung, den zugehörigen Survival-Befund aus den geprüften Eingaben,
   übereinstimmende Entscheidungsreferenzen, Instrument und Epoche,
   den vollständigen negativen Kartenbeleg sowie fehlende Orderabsicht und
   Buchung. Ein isoliertes Richtungssignal, ein fremdes Veto oder ein
   beschädigter Beleg reichen nicht. Das ursprüngliche Urteil bleibt erhalten.
5. **Rücklesen.** Der zusätzliche Beleg `flat_comparison_after_scenario_failure`
   ist mit der Prüfsummenkette verbunden. Die regulären Altbelege behalten
   ihr Format. Der [Empfänger](../../../scripts/ops/scheduled_rejection_feedback_v1.py)
   prüft die Anwesenheit, der [Forschungsleser](../../../src/experiments/slot_rejection_feedback_v1.py)
   rekonstruiert Registrierung, Buch, Gebühren, Zeitfenster und Ausschlüsse.
   Verschiedene Replay-Gründe dürfen andere Beleg-Hashes erzeugen.
   Quelle, Messwerte, Zählung und auswertbare Gruppen müssen identisch bleiben.
   Das Ergebnis bleibt hypothetisch und ist weder Fill noch Trainingsziel.

## Gegenproben an den vier Kartenwegen

Der [Test](../../../tests/ops/test_slot_fixed_value_isolation_v1.py) verändert
jeweils eine Eingabe am tatsächlichen Leser. Pro Slot und Richtung gibt es
einen Kontrolllauf und 18 Eingriffe, zusammen 152 Abläufe und 144 Einzeländerungen.
Die Gegenwerte sind bewusst gewählte Testreize ohne betriebliche Geltung.

| Eingabe | Ausgangswert → Einzeländerung | Wirkung im Replay bei Bestätigung |
|---|---|---|
| Gebühr Einstieg, Gebühr Ausstieg | je 0,0005 → 0,03 | Jeweils zu wenig Nettoerwartung |
| Slippage Einstieg, Slippage Ausstieg (169, 170) | je 0,0002 → 0,03 | Jeweils zu wenig Nettoerwartung |
| Funding (171) | 0,0001 → 0,03 | Zu wenig Nettoerwartung |
| Bruttovorteil (172) | 0,02 → 0 | Zu wenig Nettoerwartung |
| Funding erforderlich | wahr → falsch bei vorhandenem Betrag | Gleiche Entscheidung, keine Freigabe |
| Daten vollständig (173) | wahr → falsch | Datenprüfung negativ |
| Schritt, Folge, Rückgang (174–176) | je 0,8 → 0,49 | Nur die jeweilige Quote verfehlt das Minimum |
| Liquidationspuffer (177) | 0,2 → 0,09 | Puffer unter Minimum |
| Gesamteingabe vollständig | wahr → falsch | Eingangsprüfung blockiert |
| Mindestnetto | 0,001 → 0,02 | Nettoerwartung unter Minimum |
| Drei Mindestquoten (94–96 bzw. 104–106) | je 0,5 → 0,81 | Jeweils unabhängig unterschritten |
| Mindestpuffer | 0,1 → 0,21 | Puffer unter Minimum |

Bei allen Eingriffen blieben die Kartenbelege über alle Zyklen gleich.
Veränderte Ablehnungsgründe gelangen bis zur Diagnose. Für jeden Lauf
werden die Messungen nach dem Wiederanlauf und die verwertbaren Daten
durch den Lernleser verglichen. Kein Zugriff auf den laufenden Dienst.

| Slot und Testinstrument | Erste registrierte Prüfung Long / Short | Folgeversuch und Wiederanlauf |
|---|---|---|
| 1 · UP Swap | 4 / 3 von 8 | Weitere Marks, Neuaufbau des Trackers aus dem Shadow-Journal vor Sekunde 61 |
| 2 · UP Terminkontrakt | 3 / 3 von 5 | Nächster Mark, neuer Paper-Host mit Rücklesen derselben Sitzung |
| 4 · PIEVERSE Swap | 4 / 3 von 8 | Weitere Marks, Neuaufbau des Trackers aus dem Shadow-Journal vor Sekunde 61 |
| 5 · SOL Terminkontrakt | 3 / 3 von 5 | Nächster Mark, neuer Paper-Host mit Rücklesen derselben Sitzung |

Dies prüft die Wiederaufnahme des Beobachtungszustands. Ein Rechnerabsturz
oder die Fortsetzung eines laufenden Handelsdienstes wurde nicht simuliert.
Die Zahl der Fenster ist keine Zahl unabhängiger Versuche.

### Werte des ersten registrierten Ein-Minuten-Vergleichs

Die [Berechnung](../../../src/experiments/slot_entry_economics_v1.py) nutzt die
native Mindestmenge als Vergleichsmenge. In den beiden Paper-Testmärkten
ist das 1 Kontrakt à 10 Basiseinheiten, in den beiden Shadow-Märkten 0,2
Kontrakte à 2. Die identischen Werte je Paar folgen aus den gleichen
synthetischen Preisreihen. Beträge in der jeweiligen Kurswährung, gerundet.

| Slot / Seite | Bruttoanteil | Gebühr rein / raus | Slippage rein / raus | Funding | Schritt / Folge / Rückgang | Puffer | Netto |
|---|---:|---|---|---:|---|---:|---:|
| 1 und 4 Long · USDT | 0,0000247114 | 0,0001632 / 0,0001616 | 0,004 / 0,004 | 0 | ⅔ / ⅔ / ⅔ | offen | −0,0083047343 |
| 1 und 4 Short · USDT | −0,0000247114 | 0,0001576 / 0,0001592 | 0,004 / 0,004 | 0 | 1 / 1 / 1 | offen | −0,0083363714 |
| 2 und 5 Long · USD | 0,0021328305 | 0,000170550 / 0,000170450 | 0,00010 / 0,00010 | 0 | 1 / 1 / 1 | 73,2921 | 0,0001862952 |
| 2 und 5 Short · USD | 0,0018870268 | 0,000164450 / 0,000164550 | 0,00010 / 0,00010 | 0 | 1 / 1 / 1 | 75,9662 | 0,0000918318 |

- **Brutto und Risiko.** Gerichtete Markrenditen vollständiger, nicht
  überlappender Fenster liefern das historische Mittel. Größter Gegenschritt,
  zusammenhängende Gegenbewegung und Rückgang müssen jeweils strikt unter
  der relativen Distanz bleiben. Der Anteil passender Fenster ist deskriptiv.
  Die spätere Beobachtung liefert kein Signal für die frühere Entscheidung.
- **Kosten.** Die Gebühr multipliziert den exakten Buchumsatz der jeweiligen
  Seite. Paper verwendet den eigenen Modellsatz 0,0005, Shadow hier 2 bp.
  Slippage ist das Maximum aus ungünstigem Buchabstand und Modelluntergrenze
  (Paper 0, Shadow hier 1 bp). Bei der Nachmessung ersetzt das spätere
  Gegenbuch den Ausstiegsersatz. Kein doppelter Abzug. Gebühren- und
  Slippage-Eingriff senken jeweils Netto und Puffer bei gleichem Brutto.
- **Funding.** Null gilt nur für einen vollständigen Horizont strikt vor
  Funding oder Verfall. Ab Gleichheit entfällt der Vergleich. Eine geänderte
  Frist verhindert die spätere Nettozuordnung. Die Kostenreserve bei Swaps
  (100) und das Portfoliomodell (93) sind separate Verbraucher.
- **Puffer.** Verfügbares Kapital in Kurswährung abzüglich Kosten,
  Distanzverlust und Erhaltungsmarge am Stresspreis, geteilt durch den
  Mark-Nominalwert. Dieser Quotient kann bei kleiner Menge über eins liegen.
  Er ist keine Wahrscheinlichkeit. Mehr Erhaltungsmarge senkt nur den Puffer.
  Fehlende Margenstufe bleibt offen. Der historische Wert 0,2 wird nie ergänzt.
- **Weitere Regler.** 0,75 → 0,01 beim Strategieeintrag (97, 107) änderte
  den Vergleich hier nicht. Cooldown falsch (80, 110) ergänzt eine
  Eintrittssperre. Der Integritätswert (68, 109) betrifft die Invalidierung
  bei Bestand. Sein Wechsel hatte im Leerstand keine Freigabewirkung.
  Erzwungener aktiver Kill-Zustand beim Exit-Produzenten sperrte in allen
  vier Fällen, erzeugte das Urteil `exit` und keinen Fill oder Lernfall.
  Der Adaptertext `killswitch_reduce_to_flat` allein weist keinen aktiven
  Schalter nach. Die Nullmarke (99) stammt aus dem leeren Risikozustand.

## Nachfolger und Grenzen der Aussage

- **Shadow 4.** Die CSOP-Gegenprobe trennt die Zuordnung mit Vorgänger
  vom älteren Vergleich ohne Instrumentenkarte. Nur ohne Karte kippt durch
  die Änderung des Bruttowerts die simulierte Erstbuchung. Die Zuordnung im
  Test ist synthetisch. Die Rotationsprüfung bleibt ein eigener Vertrag.
- **Offener Bestand.** Zur Eingrenzung wurde bei CSOP nur die Eröffnung
  mit der historischen Testhilfe erzeugt. Long zu 1,838 Startmarke,
  Schritt 0,01, Anfangskapital 10,40. Nach der Eröffnung in Zyklus 4
  folgen elf Marks im Abstand 0,2 s jeweils um 0,01 tiefer, Buchtiefe
  2 und 30 auf Stufen 1 und 3. Ab dem ersten Fill gilt die heutige Sperre.
  Kontrolle ergibt Reduktion in Zyklus 7 und ab Zyklus 9 eine abgelehnte
  eigene Gegenposition mit Nachverfolgung. Bei einem Eingriff erst nach
  der Reduktion bleiben alle sieben folgenden Kartenbelege identisch.
  Wird nur bei bestehender Position
  der Replay-Bruttowert auf null gesetzt, entfällt die Reduktion in dieser
  Folge. Es gibt dann keinen vergleichbaren Flat-Kandidaten. Das ist eine
  konkrete Abhängigkeit der Bestandslogik für I06. Keine Änderung des Exits,
  der direkten Umkehr oder einer bereits festgeschriebenen Buchung in I04.
- **Paper 2/5.** Im AKE-Vergleich für Funding, Wiederaufnahme und Umkehr
  wurde der Szenariobauer bei der Eröffnung erreicht, im geprüften
  Bestandsabschnitt nicht. Die Umkehr bewertet die Bestandsdifferenz mit
  Buch, Kosten und Reserven. Shadow-Direktwechsel besitzen einen eigenen
  Pfad über `occupied_switch` und `prepare_reversal`. Das ist kein Beweis
  für die unabhängige Wirtschaftlichkeit einer neuen Seite.
- **Abgrenzung.** Keine pauschale Unabhängigkeit anderer Aufrufer ohne
  Karte, des gesamten Handelspfads oder künftiger Zustände. Die isolierte
  [Ersatzregel](DOUBLE_PLAY_INDIVIDUAL_ECONOMICS_V1.md) braucht in I05
  bestätigte frühere Haltedauern und Schließerlöse. Aus den gezeigten Zahlen
  folgen keine Ausführung, Modellübernahme oder Ablösung des Gewinnschutzes.

## Einzelregister

Quelle `Schritt-05-204-Fundstellen-2026-12-16.csv`, SHA-256
`20d8fbff6343f770109638d6e624f767e115921e1fc72a82ef3ca0d194bbfc0f`.
204 Quelltexte aus 66 Dateien, davon 202 zeilengleich zur Liste.
Nr. 54 steht jetzt in Zeile 946, Nr. 80 in Zeile 1229.
Alle 204 Zeilen wurden am angegebenen historischen Pfad und Commit
nochmals textlich geprüft. 189 waren im lokalen Git lesbar, 15 (128–142)
im Novemberarchiv unter `0808d2eed`. Bei 15 und 16 ist der frühere
Funktionskontext abweichend. Eine identische Zeile belegt keine Kalibrierung.

Die Spalte „Spur“ zeigt Zeilenereignisse im Kontrolllauf der vier
Kartentests nach Import, getrennt nach Slot. Zur Wiederholung mit
`sys.settrace` die Ereignisse `line` in `run_case` für `field=None`
beider Richtungen auf den jeweiligen Dateipfad und die Zeile abgleichen. 22 verschiedene Stellen
wurden dabei durchlaufen. „–“ bedeutet kein Ereignis in dieser Messung.
Klassenstandards können bereits beim Import gesetzt und später gelesen
werden. Nur die Gegenproben oben zeigen eine Entscheidungswirkung.
Die letzte Spalte enthält die Einordnung aus Schritt 05 mit ihrem damaligen
Geltungsbereich. Ursprung und heutiger Leser sind getrennt zu bewerten.


### `scripts/example_psychology_heuristics.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 1 | 63 | `signal_strength = 0.8` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Demonstration der Ereignis- und Clusterwertung. Einzelne fiktive Signale, nur als Anschauung erhalten. |
| 2 | 100 | `signal_strength = 0.8` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Demonstration der Ereignis- und Clusterwertung. Einzelne fiktive Signale, nur als Anschauung erhalten. |
| 3 | 142 | `signal_strength = 0.8` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Demonstration der Ereignis- und Clusterwertung. Einzelne fiktive Signale, nur als Anschauung erhalten. |
| 4 | 164 | `signal_strength = 0.9` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Demonstration der Ereignis- und Clusterwertung. Einzelne fiktive Signale, nur als Anschauung erhalten. |
| 5 | 186 | `signal_strength = 0.9` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Demonstration der Ereignis- und Clusterwertung. Einzelne fiktive Signale, nur als Anschauung erhalten. |

### `scripts/ops/generate_capability_3_1_evidence_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 6 | 130 | `mark_price = 1` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |
| 7 | 157 | `mark_price = 10` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |
| 8 | 168 | `mark_price = 10` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |
| 9 | 183 | `mark_price = 10` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |
| 10 | 236 | `mark_price = 10` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |
| 11 | 262 | `mark_price = 10` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | – | Fehlerfälle im Abrechnungstest. Künstliche Fill-Preise, für den jeweiligen Kontrollfall sinnvoll. |

### `scripts/ops/run_canonical_volatility_max_age_productive_research_evidence_accumulation_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 12 | 87 | `mark_price = 3500.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `51a3625b3` | – | Künstliche Zyklen zur Alterung von Volatilität. Preis und ausgeschaltete Rückfallklasse sind Vorgaben des Versuchs. |
| 13 | 89 | `default_regime_fallback_active = False` | Prüfparameter · boolesch | `51a3625b3` | – | Künstliche Zyklen zur Alterung von Volatilität. Preis und ausgeschaltete Rückfallklasse sind Vorgaben des Versuchs. |

### `scripts/ops/run_current_productive_gap_true_01_executable_envelope_pre_external_evidence_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 14 | 83 | `funding_rate = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `75af58789` | – | Vorprüfung eines Ausführungsrahmens. Vorgegebener Funding-Satz ohne zugehörigen Termin. |

### `scripts/ops/run_current_productive_policy_governed_live_c1_pre_external_convergence_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 15 | 134 | `mark_price = 0.0` | Ersatzwert · Preis pro Basiswert, Testwährung ggf. offen | `2a1f6317d` | – | Leere Markthülle für die Konvergenzprüfung. Null ist Platzhalter. Mark und Funding vor wirtschaftlicher Nutzung separat belegen. |
| 16 | 141 | `funding_rate = 0.0` | Ersatzwert · Dezimalrate je Modellintervall | `2a1f6317d` | – | Leere Markthülle für die Konvergenzprüfung. Null ist Platzhalter. Mark und Funding vor wirtschaftlicher Nutzung separat belegen. |

### `scripts/ops/run_golden_happy_natural_data_offline_witness_adjudication_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 17 | 1269 | `funding_rate = 0.0` | Ersatzwert · Dezimalrate je Modellintervall | `f447f7710` | – | Historischer Abgleich des G17-Pfads. Kein Nachweis einer Nullzahlung. |

### `scripts/ops/run_peak_trade_ghv_driven_whole_system_forensic_probe_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 18 | 388 | `funding_rate = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `f99dc1cb3` | – | Kontrollvektor zur Prüfung der Aufrufkette. Fixes Funding nur für die Reproduktion verwenden. |

### `scripts/ops/run_whole_system_causal_closure_from_synthetic_treasury_zero_e2e_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 19 | 871 | `funding_rate = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `b3af49d71` | – | Kontrollvektor zur Prüfung der Aufrufkette. Fixes Funding nur für die Reproduktion verwenden. |

### `scripts/research/adverse_exit_and_reversal_preparation_backtest_parity_narrow_rewire_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 20 | 163 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58b5e42e8` | – | Vergleich von Ausstieg und Umkehrvorbereitung. Preise und Uhrvertrauen sind kontrollierte Eingaben. |
| 21 | 195 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58b5e42e8` | – | Vergleich von Ausstieg und Umkehrvorbereitung. Preise und Uhrvertrauen sind kontrollierte Eingaben. |
| 22 | 262 | `clock_trust_valid = True` | Prüfparameter · boolesch | `58b5e42e8` | – | Vergleich von Ausstieg und Umkehrvorbereitung. Preise und Uhrvertrauen sind kontrollierte Eingaben. |
| 23 | 290 | `mark_price = 3500.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58b5e42e8` | – | Vergleich von Ausstieg und Umkehrvorbereitung. Preise und Uhrvertrauen sind kontrollierte Eingaben. |
| 24 | 318 | `mark_price = 3500.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `58b5e42e8` | – | Vergleich von Ausstieg und Umkehrvorbereitung. Preise und Uhrvertrauen sind kontrollierte Eingaben. |

### `scripts/research/double_play_composition_narrow_reuse_first_rewire_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 25 | 147 | `confidence = 0.99` | Prüfparameter · dimensionslos | `2a7e2c163` | – | Gegensätzliche Konfidenzen gegen implizite Priorisierung. Als Negativkontrolle beibehalten. |
| 26 | 148 | `confidence = 0.01` | Prüfparameter · dimensionslos | `2a7e2c163` | – | Gegensätzliche Konfidenzen gegen implizite Priorisierung. Als Negativkontrolle beibehalten. |

### `scripts/research/offline_linear_cost_model_diagnostics_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 27 | 65 | `funding_rate_abs = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 28 | 74 | `funding_rate_abs = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 29 | 83 | `funding_rate_abs = 0.0002` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 30 | 92 | `funding_rate_abs = 0.0002` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 31 | 101 | `funding_rate_abs = 0.0003` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 32 | 110 | `funding_rate_abs = 0.0003` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 33 | 119 | `funding_rate_abs = 0.0004` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |
| 34 | 128 | `funding_rate_abs = 0.0005` | Prüfparameter · Dezimalrate je Modellintervall | `265c33603` | – | Kostenreihe mit absoluten Fundingbeträgen. Vergleichsbetrag ohne Seite und Fälligkeit. Als Szenario trennen. |

### `scripts/research/survival_suitability_narrow_reuse_first_rewire_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 35 | 198 | `confidence_score = 0.99` | Prüfparameter · dimensionslos | `52d8c6917` | – | Gleiche Strategiepriorität bei vertauschter Reihenfolge. Prüft deterministische Auswahl unabhängig von Hoch- und Niedrigwerten. |
| 36 | 204 | `confidence_score = 0.99` | Prüfparameter · dimensionslos | `52d8c6917` | – | Gleiche Strategiepriorität bei vertauschter Reihenfolge. Prüft deterministische Auswahl unabhängig von Hoch- und Niedrigwerten. |
| 37 | 199 | `confidence_score = 0.01` | Prüfparameter · dimensionslos | `52d8c6917` | – | Gleiche Strategiepriorität bei vertauschter Reihenfolge. Prüft deterministische Auswahl unabhängig von Hoch- und Niedrigwerten. |
| 38 | 205 | `confidence_score = 0.01` | Prüfparameter · dimensionslos | `52d8c6917` | – | Gleiche Strategiepriorität bei vertauschter Reihenfolge. Prüft deterministische Auswahl unabhängig von Hoch- und Niedrigwerten. |
| 39 | 282 | `volatility_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `52d8c6917` | – | Positivfall der Survival-Paritätsprüfung. Szenario für die technische Übereinstimmung. Keine Schätzung. |
| 40 | 283 | `sequence_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `52d8c6917` | – | Positivfall der Survival-Paritätsprüfung. Szenario für die technische Übereinstimmung. Keine Schätzung. |
| 41 | 284 | `drawdown_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `52d8c6917` | – | Positivfall der Survival-Paritätsprüfung. Szenario für die technische Übereinstimmung. Keine Schätzung. |
| 42 | 285 | `liquidation_buffer_ratio = 0.2` | Prüfparameter · Verhältnis, dimensionslos | `52d8c6917` | – | Positivfall der Survival-Paritätsprüfung. Szenario für die technische Übereinstimmung. Keine Schätzung. |

### `src/ai/switch_layer/config_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 43 | 17 | `min_confidence = 0.55` | Festgelegte Regel · dimensionslos | `615610db5` | – | Unter- bzw. Obergrenze des separaten AI-Switch-Modells. Nur dort auf Kalibrierung prüfen. Kein Einfluss auf die Auswahl von UP belegt. |
| 44 | 18 | `max_confidence = 0.95` | Festgelegte Regel · dimensionslos | `615610db5` | – | Unter- bzw. Obergrenze des separaten AI-Switch-Modells. Nur dort auf Kalibrierung prüfen. Kein Einfluss auf die Auswahl von UP belegt. |

### `src/backtest/mv2_research_wiring_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 45 | 601 | `min_volatility_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `90aeeb53c` | – | Schwellen der historischen Backtest-Policy. Szenariovergleich zulässig, aktuelle Grenzwirkung gesondert bei 94–96. |
| 46 | 602 | `min_sequence_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `90aeeb53c` | – | Schwellen der historischen Backtest-Policy. Szenariovergleich zulässig, aktuelle Grenzwirkung gesondert bei 94–96. |
| 47 | 603 | `min_drawdown_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `90aeeb53c` | – | Schwellen der historischen Backtest-Policy. Szenariovergleich zulässig, aktuelle Grenzwirkung gesondert bei 94–96. |
| 48 | 1338 | `last_signal_strength = 0.0` | Ersatzwert · dimensionslos | `0473c8bad` | – | Startzustand ohne vorherige Signalstärke. Initialisierung des Forschungszustands, keine Messung. |
| 49 | 1351 | `cooldown_pass = True` | Annahme · boolesch | `90aeeb53c` | – | Startfreigabe der Backtestfolge. Nur unter ausgewiesener Startannahme. |

### `src/execution/orchestrator.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 50 | 316 | `kill_switch_active = False` | Ersatzwert · boolesch | `c89db4052` | – | Optionaler expliziter Sperrparameter im Ausführungszweig. Aufrufer kann überschreiben. Datei und abschließenden Sperrleser getrennt prüfen. |

### `src/execution/risk_hook.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 51 | 194 | `kill_switch_active = False` | Ersatzwert · boolesch | `c9a36162a` | – | Optionaler expliziter Sperrparameter im Ausführungszweig. Aufrufer kann überschreiben. Datei und abschließenden Sperrleser getrennt prüfen. |
| 52 | 300 | `kill_switch_active = False` | Ersatzwert · boolesch | `c9a36162a` | – | Optionaler expliziter Sperrparameter im Ausführungszweig. Aufrufer kann überschreiben. Datei und abschließenden Sperrleser getrennt prüfen. |

### `src/governance/master_v2_double_play_evidence_input_plane_p2_evidence_adjudicator_runtime_v1/prove_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 53 | 79 | `confidence_score = 0.91` | Prüfparameter · dimensionslos | `fc9db97be` | – | Intake für den Komponentenbeleg. Erwarteter Beispielwert ohne Kalibrierungsnachweis. |

### `src/meta/learning_loop/independent_pre_trade_safety_kernel_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 54 | 946 | `mark_price = 100.00` | Ersatzwert · Preis pro Basiswert, Testwährung ggf. offen | `03fe56943` | – | Beispielpreis für den isolierten Sicherheitskern. Nur als reproduzierbarer Testpreis verwenden. |

### `src/ops/bounded_testnet_runtime_market_observation_producer_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 55 | 184 | `mark_price_available = False` | Festgelegte Regel · boolesch | `1652d60ad` | – | Verfügbarkeit im separaten Testnet-Tickerparser. Fehler und erfolgreicher Parse sind verschiedene Pfade. Kein Preiswert. |
| 56 | 320 | `mark_price_available = True` | Festgelegte Regel · boolesch | `1652d60ad` | – | Verfügbarkeit im separaten Testnet-Tickerparser. Fehler und erfolgreicher Parse sind verschiedene Pfade. Kein Preiswert. |

### `src/ops/canonical_shadow_runtime_enablement_v1/shadow_restart_recovery_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 57 | 61 | `mark_price = 2500.00` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `638ddc49b` | – | Test auf idempotente Wiederaufnahme. Künstlicher Preis im Shadow-Wiederanlauf. |

### `src/ops/exit_policy_producer_binding_v1/cycle_harness_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 58 | 88 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 59 | 117 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 60 | 272 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 61 | 285 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 62 | 315 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 63 | 361 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 64 | 398 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Kontrollzyklus für Ausstiegsregeln, Neustart oder Fehler. Markpreis des jeweiligen Prüffalls. |
| 65 | 120 | `killstate_active = True` | Prüfparameter · boolesch | `5d09b88c8` | – | Prioritäts- und Sperrprüfung. Absichtlich aktive Sperre. Keine Aussage über den Betriebszustand. |
| 66 | 177 | `killstate_active = True` | Prüfparameter · boolesch | `5d09b88c8` | – | Prioritäts- und Sperrprüfung. Absichtlich aktive Sperre. Keine Aussage über den Betriebszustand. |
| 67 | 455 | `mark_price = 10.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `5d09b88c8` | – | Ungünstige Bewegung im Unabhängigkeitstest. Nur Kontrollfall für den Ausstieg. |

### `src/ops/exit_policy_producer_binding_v1/host_binding_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 68 | 213 | `data_integrity_trusted = True` | Ersatzwert · boolesch | `5d09b88c8` | – | Vertrauen des Hostaufrufs beim Weglassen. Paper übernimmt den Standard nach separaten Vorprüfungen. Shadow übergibt 109. Kein Qualitätsmaß. |
| 69 | 218 | `killstate_active = False` | Ersatzwert · boolesch | `5d09b88c8` | – | Explizite Sperre beim Weglassen. Im Paper-Host durch den dauerhaften Leser, im Shadow-Host durch dessen Zustand übergeben. |

### `src/ops/exit_policy_producer_binding_v1/producers_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 70 | 282 | `data_integrity_trusted = True` | Ersatzwert · boolesch | `5d09b88c8` | – | Standards der untergeordneten Exit-Prüfungen. Host reicht die aufgelösten Werte weiter. Verschachtelte Standards sind keine weiteren Stimmen. |
| 71 | 333 | `data_integrity_trusted = True` | Ersatzwert · boolesch | `5d09b88c8` | – | Standards der untergeordneten Exit-Prüfungen. Host reicht die aufgelösten Werte weiter. Verschachtelte Standards sind keine weiteren Stimmen. |
| 72 | 340 | `killstate_active = False` | Ersatzwert · boolesch | `5d09b88c8` | – | Standards der untergeordneten Exit-Prüfungen. Host reicht die aufgelösten Werte weiter. Verschachtelte Standards sind keine weiteren Stimmen. |

### `src/ops/full_core_live_path_composition_root_v1/current_productive_golden_happy_vector_current_input_observation_adapter_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 73 | 546 | `funding_rate = 0.0` | Ersatzwert · Dezimalrate je Modellintervall | `c3022a842` | – | Leeres Funding im Beobachtungsadapter. Kein Nachweis eines wirtschaftlichen Nullsatzes. |

### `src/ops/full_core_live_path_composition_root_v1/current_productive_golden_happy_vector_startability_evaluator_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 74 | 385 | `mark_price = -1.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `9ca325bc2` | – | Startfähigkeitsmatrix einschließlich negativer Preise und Nullvolatilität. Die ungültigen Kombinationen sollen abgewiesen werden. |
| 75 | 390 | `mark_price = -1.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `9ca325bc2` | – | Startfähigkeitsmatrix einschließlich negativer Preise und Nullvolatilität. Die ungültigen Kombinationen sollen abgewiesen werden. |
| 76 | 386 | `mark_price = 1.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `9ca325bc2` | – | Startfähigkeitsmatrix einschließlich negativer Preise und Nullvolatilität. Die ungültigen Kombinationen sollen abgewiesen werden. |
| 77 | 388 | `mark_price = 100.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `9ca325bc2` | – | Startfähigkeitsmatrix einschließlich negativer Preise und Nullvolatilität. Die ungültigen Kombinationen sollen abgewiesen werden. |

### `src/ops/full_core_live_path_composition_root_v1/current_productive_layered_long_mv2_state_advance_for_pre_external_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 78 | 118 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `df1dd4e4e` | – | Historische Vorabzyklen mit konstanter Rate. Für heutigen Slot ungeeignet. Beobachtete Rate und Reserve getrennt. |
| 79 | 152 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `df1dd4e4e` | – | Historische Vorabzyklen mit konstanter Rate. Für heutigen Slot ungeeignet. Beobachtete Rate und Reserve getrennt. |

### `src/ops/full_core_live_path_composition_root_v1/current_productive_master_v2_runtime_cycle_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 80 | 1229 | `cooldown_pass = True` | Annahme · boolesch | `7360cb0c6` | 2, 5 | Aufruf des heutigen Master-V2-Zyklus. UP True. False blockiert den Einstieg. Der Sicherheitsausstieg blieb in beiden Fällen aktiv. Quelle eines realen Cooldowns fehlt. |

### `src/ops/full_core_live_path_composition_root_v1/current_productive_persistent_natural_enter_convergence_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 81 | 608 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `85581ee6c` | – | Historische Konvergenz- und Host-Vektoren. Separater Aufrufer. Keine aktuelle Zahlung ableiten. |

### `src/ops/governed_productive_account_equity_authority_producer_v1/current_productive_native_full_cycle_host_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 82 | 209 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `df1dd4e4e` | – | Historische Konvergenz- und Host-Vektoren. Separater Aufrufer. Keine aktuelle Zahlung ableiten. |

### `src/ops/hard_facts_system_closure_v1/durable_kill_switch_mv2_binding_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 83 | 36 | `killstate_active = True` | Festgelegte Regel · boolesch | `f1288b2a2` | – | Explizite Sperre hat Vorrang. Gegenprobe blockiert den Einstieg. Schutz beibehalten. |
| 84 | 57 | `killstate_active = True` | Festgelegte Regel · boolesch | `f1288b2a2` | – | Dauerhafter Zustand sperrt. KILLED und RECOVERING sperren. Quelle des historischen Schalters separat offen. |
| 85 | 66 | `killstate_active = False` | Festgelegte Regel · boolesch | `f1288b2a2` | – | Lesbarer, nicht sperrender Zustand. ACTIVE und DISABLED lassen diese Einzelprüfung passieren. Kein Gesamtpermit. |

### `src/ops/integrated_offline_economic_evidence_v1/productive_replay_baseline_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 86 | 117 | `funding_rate = 0.00012` | Prüfparameter · Dezimalrate je Modellintervall | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 87 | 138 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 88 | 197 | `last_signal_strength = 0.02` | Prüfparameter · dimensionslos | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 89 | 213 | `cooldown_pass = True` | Prüfparameter · boolesch | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 90 | 238 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 91 | 239 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |
| 92 | 240 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `e0ca5e4d0` | – | Baseline für isolierte wirtschaftliche Replaybelege. Eigenes Testprofil. Kein Beweis einer aktuellen Markteingabe. |

### `src/ops/integrated_paper_shadow_observation_session_v1/portfolio_economics_model_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 93 | 34 | `funding_rate_per_interval = 0` | Annahme · Dezimalrate je Modellintervall | `cd1bd6fa4` | – | Shadow-Portfolio rechnet mit Null je Intervall. In beiden gespeicherten Profilen Null. Keine Aussage über tatsächliches Funding. |

### `src/ops/master_v2_replay_configuration_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 94 | 75 | `min_volatility_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `b63a23ddf` | 2, 5 | Getrennte Mindestwerte der Paper-Survivalprüfung. Je 0,50 erreicht. Je 0,81 isoliert gegen 0,80 führt zu FAIL. Keine heutige Kalibrierung belegt. |
| 95 | 76 | `min_sequence_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `b63a23ddf` | 2, 5 | Getrennte Mindestwerte der Paper-Survivalprüfung. Je 0,50 erreicht. Je 0,81 isoliert gegen 0,80 führt zu FAIL. Keine heutige Kalibrierung belegt. |
| 96 | 77 | `min_drawdown_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `b63a23ddf` | 2, 5 | Getrennte Mindestwerte der Paper-Survivalprüfung. Je 0,50 erreicht. Je 0,81 isoliert gegen 0,80 führt zu FAIL. Keine heutige Kalibrierung belegt. |
| 97 | 134 | `confidence_score = 0.75` | Annahme · dimensionslos | `b63a23ddf` | 2, 5 | Fester Registerwert der einzigen Strategie. 0,01 lieferte denselben Einstieg. Keine Trefferwahrscheinlichkeit. |

### `src/ops/portfolio_capital_reservation_budget_v1/absolute_movement_cost_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 98 | 439 | `survival_ratio_mapping = False` | Festgelegte Regel · boolesch | `9a29abe83` | – | Explizite Abgrenzung der absoluten Bewegungskosten. Unterbindet die Interpretation als Survival-Verhältnis. Beibehalten. |

### `src/ops/productive_futures_accounting_runtime_binding_v1/accounting_engine_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 99 | 205 | `mark_price = 0` | Ersatzwert · Preis pro Basiswert, Testwährung ggf. offen | `58af5100e` | 2, 5 | Kontozustand ohne verwendbaren Positionsmark. Null im Sonderpfad. Kein Marktpreis und keine Forecastquelle. |

### `src/ops/ranked_shadow_first_purchase_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 100 | 220 | `funding_rate = 0` | Ersatzwert · Dezimalrate je Modellintervall | `e4671dda9` | 1, 4 | Ausgangswert der Shadow-Kostenreserve. Für Swaps überschreibt die ungünstige Seite der Funding-Grenzen den Startwert. Keine pauschale Nullkostenannahme. |

### `src/ops/section_11_13_5_live_canary_minimum_exposure_v1/instrument_state_consumer_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 101 | 37 | `MARK_PRICE_EXISTENCE_IS_NOT_INSTRUMENT_STATE_AUTHORITY = True` | Festgelegte Regel · boolesch | `996f92bf5` | – | Markpreis allein bescheinigt keinen Instrumentstatus. Semantische Abgrenzung der separaten Canary-Prüfung beibehalten. |

### `src/ops/section_11_13_5_live_canary_minimum_exposure_v1/instrument_state_observation_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 102 | 538 | `MARK_PRICE_EXISTENCE_IS_NOT_INSTRUMENT_STATE_AUTHORITY = True` | Festgelegte Regel · boolesch | `996f92bf5` | – | Markpreis allein bescheinigt keinen Instrumentstatus. Semantische Abgrenzung der separaten Canary-Prüfung beibehalten. |

### `src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/constants_v2.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 103 | 20 | `DEFAULT_REGIME_FALLBACK_ACTIVE = False` | Festgelegte Regel · boolesch | `fe8cf2d63` | – | Kein automatisches Ersatzregime. Alle Shadow-Zyklen protokollieren False. Bei unbekannter Klasse keine Trendannahme. |

### `src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2/hardening_cycle_bridge_v2.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 104 | 469 | `min_volatility_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `fe8cf2d63` | 1, 4 | Shadow-Mindestwerte der Survivalprüfung. Eigene Policy je Verhältnis. Die Paper-Gegenprobe ist kein individueller Shadow-Wirkungsbeleg. |
| 105 | 470 | `min_sequence_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `fe8cf2d63` | 1, 4 | Shadow-Mindestwerte der Survivalprüfung. Eigene Policy je Verhältnis. Die Paper-Gegenprobe ist kein individueller Shadow-Wirkungsbeleg. |
| 106 | 471 | `min_drawdown_survival_ratio = 0.5` | Festgelegte Regel · Verhältnis, dimensionslos | `fe8cf2d63` | 1, 4 | Shadow-Mindestwerte der Survivalprüfung. Eigene Policy je Verhältnis. Die Paper-Gegenprobe ist kein individueller Shadow-Wirkungsbeleg. |
| 107 | 528 | `confidence_score = 0.75` | Annahme · dimensionslos | `fe8cf2d63` | 1, 4 | Shadow-Registerwert im Standardpfad. Offline-Kandidat kann den Registereintrag ersetzen. Keine messbare Trefferquote ableiten. |
| 108 | 575 | `killstate_active = False` | Ersatzwert · boolesch | `fe8cf2d63` | – | Initialer Shadow-Sperrzustand. Pro Zyklus wird der Sitzungszustand gelesen. Der Startwert allein beweist keine dauerhafte Freigabe. |
| 109 | 1704 | `data_integrity_trusted = True` | Annahme · boolesch | `049fc18cd` | 1, 4 | Vertrauen im Shadow-Exit-Aufruf. Explizit True. Vorprüfungen und Preisgültigkeit gesondert nachweisen. |
| 110 | 1825 | `cooldown_pass = True` | Annahme · boolesch | `fe8cf2d63` | 1, 4 | Shadow-Einstieg erhält positive Cooldown-Angabe. Getrennt vom Schutz und vom tatsächlichen Positionsträger prüfen. |

### `src/ops/wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_v1/decision_economics_cycle_bridge_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 111 | 1275 | `data_integrity_trusted = True` | Annahme · boolesch | `5d09b88c8` | – | Ältere Shadow-Brücke V1. Die vier Fälle nutzen andere Aufrufer. Keine Übernahme als Istwert. |
| 112 | 1303 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `85f9d03da` | – | Ältere Shadow-Brücke V1. Die vier Fälle nutzen andere Aufrufer. Keine Übernahme als Istwert. |
| 113 | 1380 | `cooldown_pass = True` | Annahme · boolesch | `85f9d03da` | – | Ältere Shadow-Brücke V1. Die vier Fälle nutzen andere Aufrufer. Keine Übernahme als Istwert. |

### `src/reporting/psychology_heuristics.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 114 | 702 | `signal_strength = 0.8` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 115 | 835 | `signal_strength = 0.8` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 116 | 736 | `signal_strength = 0.6` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 117 | 769 | `signal_strength = 0.3` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 118 | 802 | `signal_strength = 0.9` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 119 | 873 | `signal_strength = 0.9` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |
| 120 | 895 | `signal_strength = 0.7` | Ungenutztes Beispiel · dimensionslos | `24001182d` | – | Illustration psychologischer Ereignisse. Nur Beispieldaten, keine Messwerte der Strategie. |

### `src/research/canonical_volatility_numeric_max_age_additional_evidence_s03_productive_session_execution_owner_v1/offline_probe_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 121 | 77 | `mark_price = 2999.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `00956d1e1` | – | Künstliches Marktbeispiel zur Altersprüfung. Nur Offline-Probe. |

### `src/research/canonical_volatility_numeric_max_age_multi_session_natural_age_typed_volatility_and_actionable_strata_evidence_v1/s03_typed_evidence_cycle_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 122 | 79 | `mark_price = 0.0` | Ersatzwert · Preis pro Basiswert, Testwährung ggf. offen | `4bac3303b` | – | Minimale eingefrorene Markthülle. Abwesenheit realer Daten, kein Nullmarkt. |
| 123 | 86 | `funding_rate = 0.0` | Ersatzwert · Dezimalrate je Modellintervall | `4bac3303b` | – | Minimale eingefrorene Markthülle. Abwesenheit realer Daten, kein Nullmarkt. |

### `src/research/cross_sectional_futures_lead_lag_v0_mv2_research_backtest_wiring_boundary_adapter_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 124 | 481 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `7a587e876` | – | Forschungsadapter für Panel- und Balkendaten. Konstante Rate in der Datentabelle. Wirkung auf ein konkretes Ergebnis offen. |

### `src/research/entry_effective_mr_eligibility_development_evaluation_v1/dev_panel_bars_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 125 | 156 | `funding_rate = 0.0` | Annahme · Dezimalrate je Modellintervall | `695e05077` | – | Forschungsadapter für Panel- und Balkendaten. Konstante Rate in der Datentabelle. Wirkung auf ein konkretes Ergebnis offen. |

### `src/research/linear_evidence/window_robustness.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 126 | 956 | `causal_confidence = UNKNOWN` | Ersatzwert · Status | `14d7f89d4` | – | Unklare Kausalzuordnung bei instabiler Schätzung. UNKNOWN als unbekannt erhalten. Keine Umwandlung in Null. |

### `src/research/ml/meta/meta_labeling.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 127 | 76 | `min_confidence = 0.5` | Festgelegte Regel · dimensionslos | `790810692` | – | Entscheidungsgrenze im separaten Meta-Modell. An Zielvariable und Modellvalidierung zu binden. |

### `src/research/multi_future_ghv_counterfactual_distance_lab_v1/replay_fixtures_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 128 | 97 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 129 | 98 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 130 | 99 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 131 | 142 | `funding_rate = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 132 | 182 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 133 | 219 | `last_signal_strength = 0.02` | Prüfparameter · dimensionslos | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |
| 134 | 235 | `cooldown_pass = True` | Prüfparameter · boolesch | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |

### `src/research/multi_future_ghv_counterfactual_distance_lab_v1/runner_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 135 | 61 | `mark_price = 3500.0` | Prüfparameter · Preis pro Basiswert, Testwährung ggf. offen | `0808d2eed` | – | Distanzlabor V1 mit eigenem Eingabesatz. Reproduzierbare Versuchswerte, für aktuelle Eingänge unzulässig. |

### `src/research/multi_future_ghv_counterfactual_distance_lab_v2/cmc_builder_v2.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 136 | 55 | `funding_rate = 0.00012` | Prüfparameter · Dezimalrate je Modellintervall | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |

### `src/research/multi_future_ghv_counterfactual_distance_lab_v2/replay_input_v2.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 137 | 91 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |
| 138 | 92 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |
| 139 | 93 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |
| 140 | 143 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |
| 141 | 196 | `cooldown_pass = True` | Prüfparameter · boolesch | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |
| 142 | 180 | `last_signal_strength = 0.02` | Prüfparameter · dimensionslos | `0808d2eed` | – | Distanzlabor V2 mit eigenem Eingabesatz. Eigene Version. Wechselwirkung mit dem aktuellen Host nicht belegt. |

### `src/research/offline_final_research_fleet_signal_matrix_productive_input_join_materializer_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 143 | 238 | `funding_rate = 0.0001` | Annahme · Dezimalrate je Modellintervall | `aa2e457c1` | – | Feste Spalte im Forschungsdatensatz. Echte Rate, Zeit und Verbraucher vor Verwendung prüfen. |

### `src/research/regime_gated_standaside_mr_development_evaluation_v1/dev_panel_bars_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 144 | 156 | `funding_rate = 0.0` | Annahme · Dezimalrate je Modellintervall | `66486fbd0` | – | Feste Spalte im Forschungsdatensatz. Echte Rate, Zeit und Verbraucher vor Verwendung prüfen. |

### `src/risk/portfolio_var.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 145 | 69 | `confidence = 0.99` | Festgelegte Regel · Konfidenzniveau | `e449f174f` | – | Konfidenzniveau der separaten Risiko- bzw. VaR-Rechnung. Statistisches Niveau, getrennt von Strategiequalität. Keine Änderung. |
| 146 | 318 | `confidence = 0.99` | Festgelegte Regel · Konfidenzniveau | `e449f174f` | – | Konfidenzniveau der separaten Risiko- bzw. VaR-Rechnung. Statistisches Niveau, getrennt von Strategiequalität. Keine Änderung. |
| 147 | 388 | `confidence = 0.99` | Festgelegte Regel · Konfidenzniveau | `e449f174f` | – | Konfidenzniveau der separaten Risiko- bzw. VaR-Rechnung. Statistisches Niveau, getrennt von Strategiequalität. Keine Änderung. |

### `src/risk_layer/types.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 148 | 95 | `confidence = 0.95` | Festgelegte Regel · Konfidenzniveau | `2ad86a2ae` | – | Konfidenzniveau der separaten Risiko- bzw. VaR-Rechnung. Statistisches Niveau, getrennt von Strategiequalität. Keine Änderung. |
| 149 | 170 | `var_confidence = 0.95` | Festgelegte Regel · Konfidenzniveau | `2ad86a2ae` | – | Konfidenzniveau der separaten Risiko- bzw. VaR-Rechnung. Statistisches Niveau, getrennt von Strategiequalität. Keine Änderung. |

### `src/strategies/lopez_de_prado/meta_labeling_strategy.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 150 | 85 | `min_confidence = 0.5` | Festgelegte Regel · dimensionslos | `790810692` | – | Meta-Label-Konfiguration und Konstruktor. Aufrufwert kann den Standard ersetzen. Keine belegte Auswahlwirkung im Fall. |
| 151 | 164 | `min_confidence = 0.5` | Festgelegte Regel · dimensionslos | `790810692` | – | Meta-Label-Konfiguration und Konstruktor. Aufrufwert kann den Standard ersetzen. Keine belegte Auswahlwirkung im Fall. |

### `src/trading/master_v2/canonical_core_runtime_integration_bridge_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 152 | 225 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 153 | 226 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 154 | 227 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 155 | 285 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 156 | 315 | `funding_rate = 0.00012` | Prüfparameter · Dezimalrate je Modellintervall | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 157 | 396 | `last_signal_strength = 0.02` | Prüfparameter · dimensionslos | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |
| 158 | 412 | `cooldown_pass = True` | Prüfparameter · boolesch | `a10e8c50b` | – | Kanonischer Integrationsprüfstand. Nur unter dokumentiertem Szenario verwenden. |

### `src/trading/master_v2/directional_assessment_confirmation_integration_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 159 | 334 | `signal_strength = 0.0` | Ersatzwert · dimensionslos | `3d5889158` | – | Kein C3-Fortschritt. Nullausgabe gehört zum Grund des Abbruchs. Kein beobachtetes neutrales Signal. |
| 160 | 335 | `confidence = 0.0` | Ersatzwert · dimensionslos | `3d5889158` | – | Kein C3-Fortschritt. Nullausgabe gehört zum Grund des Abbruchs. Kein beobachtetes neutrales Signal. |

### `src/trading/master_v2/directional_assessment_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 161 | 495 | `signal_strength = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Ungültige Richtungs-Policy. Nullausgabe mit Sperrgrund auswerten. |
| 162 | 521 | `signal_strength = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Eingangsprüfung der Richtung fehlgeschlagen. Nullausgabe mit Eingangsstatus auswerten. |
| 163 | 542 | `signal_strength = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Ungültige Epochenfolge. Nullausgabe mit Zeitstatus auswerten. |
| 164 | 496 | `confidence = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Ungültige Richtungs-Policy. Nullausgabe mit Sperrgrund auswerten. |
| 165 | 522 | `confidence = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Eingangsprüfung der Richtung fehlgeschlagen. Nullausgabe mit Eingangsstatus auswerten. |
| 166 | 543 | `confidence = 0.0` | Ersatzwert · dimensionslos | `26d56e8a7` | – | Ungültige Epochenfolge. Nullausgabe mit Zeitstatus auswerten. |

### `src/trading/master_v2/double_play_entry_exit_scenario_binding_adapter_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 167 | 77 | `cooldown_pass = True` | Prüfparameter · boolesch | `29fc74a0d` | – | Vereinfachte Voraussetzungen des Szenarioadapters. Nur für den isolierten Vergleich. |
| 168 | 120 | `clock_trust_valid = True` | Prüfparameter · boolesch | `29fc74a0d` | – | Vereinfachte Voraussetzungen des Szenarioadapters. Nur für den isolierten Vergleich. |

### `src/trading/master_v2/integrated_offline_trading_logic_replay_v1.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 169 | 1318 | `expected_entry_slippage = 0.0002` | Annahme · Dezimalanteil, Modell | `540b8cfdb` | 1, 2, 4, 5 | Angenommene Abweichung je Ausführungsseite. Je 2 bp. Einzeln auf null ergibt 187 bp. Künftige Schätzung nach Seite, Menge, Buch und Verzögerung. |
| 170 | 1320 | `expected_exit_slippage = 0.0002` | Annahme · Dezimalanteil, Modell | `540b8cfdb` | 1, 2, 4, 5 | Angenommene Abweichung je Ausführungsseite. Je 2 bp. Einzeln auf null ergibt 187 bp. Künftige Schätzung nach Seite, Menge, Buch und Verzögerung. |
| 171 | 1321 | `expected_funding_cost = 0.0001` | Annahme · Dezimalanteil, Modell | `540b8cfdb` | 1, 2, 4, 5 | Erwartete Kosten aus Funding. 1 bp angesetzt. Fehlend blockiert die Teilprüfung. Termin, Seite und Bestand fehlen als Herleitung. |
| 172 | 1322 | `expected_gross_edge = 0.02` | Annahme · Dezimalanteil, Modell | `540b8cfdb` | 1, 2, 4, 5 | Erwarteter Bruttovorteil. 200 bp fest. 24 bp scheitern, 25 bestehen. Es fehlt eine zeitgerechte Prognose mit Horizont. |
| 173 | 1326 | `data_completeness_complete = True` | Annahme · boolesch | `540b8cfdb` | 1, 2, 4, 5 | Positive Aussage zur Vollständigkeit. False ergibt FAIL, unbekannt BLOCKED. Nur aus nachvollziehbarer Quellenprüfung übernehmen. |
| 174 | 1327 | `volatility_survival_ratio = 0.8` | Annahme · Verhältnis, dimensionslos | `540b8cfdb` | 1, 2, 4, 5 | Überleben bei Volatilität. 0,49 scheitert. Separate Risikodefinition erforderlich. G17 allein genügt nicht. |
| 175 | 1328 | `sequence_survival_ratio = 0.8` | Annahme · Verhältnis, dimensionslos | `540b8cfdb` | 1, 2, 4, 5 | Überleben einer Folge. 0,49 scheitert. Pfad, Belastungen und Horizont fehlen. |
| 176 | 1329 | `drawdown_survival_ratio = 0.8` | Annahme · Verhältnis, dimensionslos | `540b8cfdb` | 1, 2, 4, 5 | Überleben bei Rückgang. 0,49 scheitert. Keine direkte Ableitung aus Equity oder Drawdown. |
| 177 | 1330 | `liquidation_buffer_ratio = 0.2` | Annahme · Verhältnis, dimensionslos | `540b8cfdb` | 1, 2, 4, 5 | Liquidationsabstand als Verhältnis. 0,09 scheitert. Benötigt konkrete Margin, Position, Preisbasis und Liquidationsmodell. |

### `src/trading/master_v2/integrated_vs_scenario_replay_full_system_parity_harness_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 178 | 2570 | `funding_rate = 0.00012` | Prüfparameter · Dezimalrate je Modellintervall | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 179 | 2616 | `last_signal_strength = 0.02` | Prüfparameter · dimensionslos | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 180 | 2629 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 181 | 2652 | `cooldown_pass = True` | Prüfparameter · boolesch | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 182 | 2680 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 183 | 2681 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |
| 184 | 2682 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `8ab416a3c` | – | Vergleich der integrierten und der Szenario-Replayfläche. Für den technischen Vergleich erhalten. |

### `src/trading/master_v2/offline_double_play_scenario_replay_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 185 | 251 | `min_path_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `ac7f4ee7e` | – | Separater Pfad im Offline-Double-Play-Szenario. Pfadüberleben und Funding sind eigene Szenariogrößen. |
| 186 | 437 | `path_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `ac7f4ee7e` | – | Separater Pfad im Offline-Double-Play-Szenario. Pfadüberleben und Funding sind eigene Szenariogrößen. |
| 187 | 624 | `funding_rate = 0.0001` | Prüfparameter · Dezimalrate je Modellintervall | `5ac2d9ab5` | – | Separater Pfad im Offline-Double-Play-Szenario. Pfadüberleben und Funding sind eigene Szenariogrößen. |

### `src/trading/master_v2/survival_suitability_scenario_binding_adapter_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 188 | 69 | `data_completeness_complete = True` | Prüfparameter · boolesch | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 189 | 70 | `volatility_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 190 | 71 | `sequence_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 191 | 72 | `drawdown_survival_ratio = 0.8` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 192 | 73 | `liquidation_buffer_ratio = 0.2` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 193 | 106 | `min_volatility_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 194 | 107 | `min_sequence_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 195 | 108 | `min_drawdown_survival_ratio = 0.5` | Prüfparameter · Verhältnis, dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 196 | 237 | `expected_entry_slippage = 0.0002` | Prüfparameter · Dezimalanteil, Modell | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 197 | 239 | `expected_exit_slippage = 0.0002` | Prüfparameter · Dezimalanteil, Modell | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 198 | 240 | `expected_funding_cost = 0.0001` | Prüfparameter · Dezimalanteil, Modell | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 199 | 241 | `expected_gross_edge = 0.02` | Prüfparameter · Dezimalanteil, Modell | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 200 | 132 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |
| 201 | 264 | `confidence_score = 0.75` | Prüfparameter · dimensionslos | `13fb4dc06` | – | Expliziter Survival- und Eignungs-Szenarioadapter. Eigenständiger Offline-Vergleich. Keine Übernahme als Marktbeleg. |

### `src/webui/double_play_dashboard_display_json_route_v0.py`

| Nr. | Zeile | Wert | Klasse / Einheit | Ursprung | Spur | Zweck und damaliger Befund |
|---:|---:|---|---|---|---|---|
| 202 | 97 | `min_path_survival_ratio = 0.5` | Ungenutztes Beispiel · Verhältnis, dimensionslos | `30a987927` | – | Statisches Dashboard-Beispiel. Anzeigedaten ohne nachgewiesenen Weg in die vier Entscheidungen. |
| 203 | 152 | `path_survival_ratio = 0.8` | Ungenutztes Beispiel · Verhältnis, dimensionslos | `30a987927` | – | Statisches Dashboard-Beispiel. Anzeigedaten ohne nachgewiesenen Weg in die vier Entscheidungen. |
| 204 | 281 | `funding_rate = 0.0001` | Ungenutztes Beispiel · Dezimalrate je Modellintervall | `30a987927` | – | Statisches Dashboard-Beispiel. Anzeigedaten ohne nachgewiesenen Weg in die vier Entscheidungen. |
