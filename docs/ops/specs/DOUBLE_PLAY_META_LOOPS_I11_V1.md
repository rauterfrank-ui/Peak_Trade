---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_META_LOOPS_I11_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I11 · Wirkung einer Meta-Frage und einzelner Lernmerkmale

Stand 17.12.2026 auf 24a68c7b1. Die [Auswertung](../../../scripts/ops/prepare_double_play_meta_loops_v1.py)
liest lokale Originale. Der [Vergleich](../../../src/experiments/double_play_meta_loops_v1.py)
liefert Forschungsbefunde. Weder ein neuer Slot noch eine Versuchsregistrierung,
eine automatische Modelländerung oder eine Änderung des Gewinnschutzes gehört
zu diesem Schritt. Die beiden Rangfolgen aus [I10](DOUBLE_PLAY_ROBUSTNESS_REVIEW_I10_V1.md)
bleiben gesperrt. Die untersuchten Sitzungen sind bereits bekannt.

## B · Hat OPT wegen Meta einen anderen Versuch gewählt?

Die Eingaben stammen aus 12, 21 und 22. Der Leser berechnet
[23](DOUBLE_PLAY_META_QUESTIONS_V1.md) erneut. Die Bindungen an Entscheidung,
Auftrag, Archiv und Ergebnis bleiben bei jedem der 57 Fälle erhalten.
Die Originalsuche stammt aus [dem DDO-Zyklus](../../../src/experiments/offline_ddo_research_cycle_v1.py).
Der Vergleich folgt dem [OPT-Leser](../../../src/experiments/scheduled_learning_continuation_v1.py)
aus 041a13858 und der [Fragenlogik](../../../src/experiments/double_play_meta_questions_v1.py)
aus 52d7cc83d.

1. Aus der versiegelten Anfrage werden Identität, Suchraum, Verfahren und
   Zeitpunkte rekonstruiert. Die historischen MA-Fenster sind 5/50,
   20/50 und 30/50. Der damalige Seed 42 und je ein Ticket je Stufe
   dienen ausschließlich der Wiederholung. Die Erstwahl hat keinen Meta-Vorläufer.
2. Je Folgestufe liest die Kontrolle dieselben früheren Artefakte,
   Fehlermeldungen und Abweichungen wie die Variante mit Meta. Beide gehen
   durch denselben nativen Suchalgorithmus. Die Variante muss den gesamten
   Originalsuchbeleg reproduzieren. Die Vorschlagskennungen müssen mit
   dem tatsächlichen Router übereinstimmen.
3. In 52 Fällen waren beide Kontrollen archiviert. Für fünf weitere
   Fälle ließen sich zehn Kontrollen aus den Anfragen rekonstruieren.
   Das ist eine nachträgliche Rechnung. Der Bericht weist die Herkunft
   jeder Kontrolle aus. Kein Experiment wurde erneut ausgeführt.
4. 114 Meta-Auswertungen mal zehn Fragen ergeben 969 Antworten mit
   unzureichender Evidenz und 171 mit zu kleiner Stichprobe. Kein Vorschlag,
   keine veränderte Auswahl. Der Zusatznutzen bleibt unbekannt. Die neun
   abgewiesenen Wiederholungen erzeugen keine weitere Messung.

## C · Was verändert den späteren Prognosefehler?

Pro Sitzung, Ziel, Eingabe oder Schätzer und Horizont bleiben eigene Vergleiche
erhalten. Für ein binäres Ziel y und die Prognose p beträgt der Brier-Fehler
(p − y)². Die Reduktion ist Kontrollfehler minus Variantenfehler.
Ein negativer Wert meldet eine Verschlechterung. Fehlende Paare bleiben leer.
Die Binärziele Schutzvorteil, Fortsetzung und positiver Nettoertrag sind verschieden.
Der Bericht enthält die Anfrage- und Befundverweise für Spread und
Gegenbewegung aus 23, einschließlich der 15 und 20 Verschlechterungen.

### Bayesian und Umsatz

[31b](DOUBLE_PLAY_PROFIT_PATTERNS_V1.md) bindet das erste Schutzsignal
an den später bekannten Unterschied zwischen Schließen und Halten.
I11 hält Seite und alle früher bekannten Fälle konstant. Nur der Schätzer
wechselt von w/n auf (w+1)/(n+2). Die Einsen stammen aus dem damaligen
Beta(1,1)-Ansatz mit symmetrischem Startgewicht. Drei Erfolge bei fünf
Beobachtungen ergeben 4/7. Bei n gleich null wird keine Prognose erzeugt.
UP hat kein solches Signal. Beim BTW Future bleiben von 17 Fällen 15 Paare.
Sieben Fehler sinken, sechs steigen, zwei bleiben gleich. Die mittlere
Reduktion beträgt 0,06377439. Eine geringere Verlusthöhe im Modell
belegt keinen zusätzlichen Geldgewinn.

[32](DOUBLE_PLAY_MARKET_FLOW_V1.md) aus 6d1b2baad liefert 4.272
Entscheidungen. Die vier historischen Zeitfenster ergeben 17.088
Fenstereinträge. Die Eingabe ist der Kurswährungsumsatz geteilt durch den
Umsatz im unmittelbar vorherigen gleich langen Zeitraum. Beide Zeiträume
gehören zur Eingabe. Das Tagesvolumen, die sichtbare Buchmenge und
Aggressordruck bleiben getrennt. Es fehlt ein vollständiger Abschlussstrom.

Für jede Anfrage bleiben nur Fälle derselben Seite, deren Ergebnis vor
Beginn der gesamten Eingabe bekannt war. Rückwärts hat der jüngste
abgeschlossene Fall Vorrang. Bei Überschneidung entfällt der ältere.
Die ursprüngliche Gruppenbildung aus Spread und Gegenbewegung relativ
zur Distanz läuft zweimal auf demselben Bestand, einmal zusätzlich mit
dem Umsatz. Für die Zählung der Ziele hat vorwärts die erste verfügbare
Prognose Vorrang. Die folgende Eingabe muss nach Kenntnis ihres Ergebnisses
beginnen. Gleichzeitigkeit genügt in beiden Prüfungen nicht.
Diese Auswahlregel verhindert Mehrfachnutzung innerhalb des jeweiligen
Vergleichs. Sie wurde nach Einsicht in die historischen Daten festgelegt.

| Minuten | Ursprüngliche Paare | Getrenntes Training | Auch getrennte Ziele |
|---:|---:|---:|---:|
| 1 | 8 | 8 | 7 |
| 5 | 8 | 3 | 2 |
| 15 | 9 | 1 | 1 |
| 60 | 8 | 0 | 0 |

Alle zehn verbleibenden Paare zeigen Gleichstand. Die Fensterlängen
können dieselbe Entscheidung verwenden. Zehn Paare sind daher keine
zehn unabhängigen Beobachtungen. Die Einzelzeilen halten alle drei
Rechenstände, Eingabezeiten, Vorläufer und Ausschlussgründe fest.

### Muster und weitere Einzelvergleiche

- [35](DOUBLE_PLAY_PATTERN_EVIDENCE_V1.md) aus e1f182052 liefert 88
  Buchungszeitpunkte. Fünf Kerzen sind die ursprüngliche Hauptfrage,
  drei und acht separate Empfindlichkeitsprüfungen. Vergleich je Merkmal
  mit gleich vielen jüngsten zulässigen Nachbarn aus demselben Kandidatenfeld.
  Vorläufer samt Zielminute enden vor Beginn der Abfrage. Die Nachbarn
  überlappen sich innerhalb eines Arms nicht. Die Anzahl stammt aus
  der abgerundeten Quadratwurzel der disjunkten Fallzahl des jeweiligen
  Suchverfahrens. Der Kontrollarm übernimmt diese Anzahl.
  Form, Bewegung, Kalman-Innovation, Bayesian Blocks, Wechselpunkt und
  Preisprofil werden getrennt geprüft. Das Volumenprofil wird nur gegen
  das Preisprofil geprüft. Der Beta-Schätzer nutzt die empirische Häufigkeit
  als Kontrolle. Der historische kombinierte Schätzer hat seinen eigenen
  Vergleich gegen die Häufigkeit. Seine Wirkung lässt sich keinem einzelnen
  Merkmal zuschreiben.
- Bei fünf Kerzen hat die reine Form bei UP vier niedrigere, drei gleiche
  und zwei höhere Fehler. Beim BTW Future sind es elf, vierzehn und siebzehn,
  beim BTW Swap elf, vier und elf. Wiederverwendung über verschiedene
  Abfragen ist möglich. Es gibt keinen instrumentübergreifenden Sieger.
- [34](DOUBLE_PLAY_EHLERS_V1.md) vergleicht die Perioden 4, 6 und 8
  am Auslöser und bei der Ausführung getrennt gegen Pause und vollständige
  Wiedereröffnung. Bei UP gehen 40 rohe Richtungswechsel auf 22 geglättete
  zurück. Periode 6 bringt am Ausführungszeitpunkt gegenüber Pause
  −0,922994 USDT, gegenüber vollständiger Wiedereröffnung +1,05727850 USDT.
  Die fehlende Auslöserreihe der früheren Sitzung bleibt offen.
- [33](DOUBLE_PLAY_PATH_EFFICIENCY_V1.md) liefert die Kaufman-Gruppen
  mit gemeinsamer Mark-Uhr. Die geraderen Wege ergeben 6, 2 und 1
  Fortsetzungen gegenüber 6, 3 und 6. Die mittlere Markbewegung in
  Basispunkten ist getrennt von der Trefferzahl und den Konten.
- [36](DOUBLE_PLAY_SELECTION_EVIDENCE_V1.md) liefert zwei Auswahlzeiten
  mit je 839 Instrumenten. Keine der 891 einzeln geprüften Karten
  belegt die vollständige zeitgleiche Zulassung. Beide Shadow-Prognosen
  brachen ab. Es fehlen eine konsumierte Prognose, die Ersatzkonten
  und der wirtschaftliche Rotationseffekt.
- [37](DOUBLE_PLAY_STRATEGY_EVIDENCE_V1.md) liefert sieben getrennte
  Merkmalsvergleiche je Buchung auf vor Fensterbeginn aufgelösten
  Intervallen. 43 Paare beim BTW Future ergeben einmal niedrigeren,
  einmal höheren und 41-mal gleichen Fehler. Auch hier können sich
  Zielzeiträume überschneiden. Alle vier historischen Profitfaktoren
  sinken unter Kostenstress. Die beiden geschlossenen Hypothesen
  bleiben geschlossen. Die drei MACD-Originalberichte vom 1. Juli
  fehlen am konfigurierten Archivzugang. V1 und V2 sind im Register
  invalidiert. Die separate Histogrammstudie ist kein Ersatz für V3.
  Der geprüfte Archivstamm auf M2DATA vom 16. Oktober enthält nur
  Datensätze und Planung. Nicht eingebundene Sicherungen blieben unberührt.

### Abgrenzung des MACD-Registers

Der [Registertest](../../../tests/ops/test_step29m_macd_v1_real_economic_evaluation_registry_contract_v1.py)
aus 9397d04a3 verglich einen beweglichen lokalen Datenpfad mit dem
festen historischen Quellenverweis. Wie im
[Größenvertrag](../../../tests/backtest/test_offline_evaluation_sizing_contract_v1.py)
wird jetzt die genaue historische Referenz geprüft, ohne dort eine Datei
zu öffnen. Bei fehlendem V2-Verzeichnis wird die Originalprüfung ausdrücklich
als übersprungen gemeldet. Die V1-Prüfung bleibt ebenfalls ohne Original.

Im [Register](../../governance/PEAK_TRADE_AUTONOMY_RUNBOOK_PROGRESS_V1.md)
gilt die allgemeine Operatorentscheidung in 29M für MA Crossover.
Der alte Test verlangte dort RATIFIED für MACD. Der Test prüft stattdessen
den tatsächlichen Geltungsbereich, den Abschluss der ratifizierten Flotte,
das negative MACD-Urteil und die gebundene V3-Konfiguration am Größenleser.
Historisch ergeben 0,005 Risiko geteilt durch 0,025 Stoppdistanz einen
angeforderten Anteil von 0,20. Unter der damaligen Obergrenze von 0,25
bleiben 0,05 Spielraum. Das belegt nur die damalige rechnerische
Zulässigkeit. Weder die Operatorentscheidung für MACD als Originalbeleg
noch ein rentables Ergebnis sind damit nachgewiesen. Die Werte werden
ausschließlich am historischen Prüfgegenstand verwendet.

## Wie die Rückmeldung weiterverwendet wird

Der Archivleser bindet 114 OPT-Rückmeldungen, 106 frühere Merkmalsanfragen
und 3.077 neue Einzelvergleiche an Quelle, Sitzung und Leser. 832 der
3.297 Rückmeldungen weisen auf höhere Fehler hin. Weitere 46 getrennte
Befunde enthalten u. a. Kontodifferenzen, Markbewegungen und offene
Vergleiche. Sie werden weder untereinander noch mit dem Brier-Fehler
verrechnet. Die Rückmeldungen sind lokal im Prüfarchiv rücklesbar.
Sie sind keine automatisch zugelassenen Entwicklungsbelege.

Für separat zugelassene Entwicklungsdaten führt `question` in B die
Suchgegenprobe über SL11 und OPT und in C die Merkmalsfrage über die
Lernforschung aus. Die Herkunft der bestätigten Eingaben und die
Registrierungen müssen von außen belegt sein. Ein Digest allein belegt
das nicht. Der I11-Vertrag für spätere Verlustmessungen ist auf
dimensionslose Brier-Fehler begrenzt. Es entsteht keine Registrierung.
Bei Messlücken oder leerem Budget gibt es keinen ausführbaren Vorschlag.
Unveränderte Auswahl erlaubt keine Behauptung über einen Zusatznutzen.

Bei veränderter Wahl verlangt `feedback` separat registrierte Entwürfe,
dieselben Beobachtungen und die Reihenfolge Auswahl, Registrierung,
Messung, Kenntnis. Der [SL11-Leser](../../../src/experiments/double_play_meta_questions_v1.py)
verrechnet die gemessenen Verluste. `consume` liest den Befund erst vor
einer späteren Frage derselben Schleife und Vergleichsgruppe. Er gibt
Verschlechterungen zur Prüfung zurück, kennzeichnet Gleichstand und
verlangt bei Verbesserung eine unabhängige Messung. Identische Eingänge
zählen einmal, Widersprüche stoppen die Aufnahme. Der aktive Vorschlag
mit geänderter Wahl und die spätere Messung sind in den
[isolierten Tests](../../../tests/ops/test_double_play_meta_loops_v1.py)
belegt. Ein Nutzennachweis an neuen Beobachtungen bleibt I12 vorbehalten.

## Reproduktion

Der Eingangsstand umfasst die lokalen Originale der Schritte 12, 21–23,
31b, 32–37 und I10. Die acht Fachberichte aus 23 und 31b bis 37 werden
aus ihren gebundenen Quellen neu aufgebaut und auf Inhaltsgleichheit
geprüft. Ein neu verfügbarer MACD-Bericht erfordert eine neue Prüfung.
Beide I11-Dateien liegen im separaten lokalen Prüfarchiv.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_meta_loops_v1 "$ARCHIV" \
  --verify "$ARCHIV/I11-Metaschleifen-2026-12-17.json.gz"
```

Der Inhaltsdigest lautet `d89d6a8a54f0bd62801fbe14e260910d8948b2a223138ca6628d30bb6eaa71c1`.
Die Kurzfassung `I11-Einzelpruefungen-2026-12-17.json` enthält die
rekonstruierten Kontrollen, 108 Auswertungsgruppen und die getrennten
Befunde in den ursprünglichen Einheiten.
