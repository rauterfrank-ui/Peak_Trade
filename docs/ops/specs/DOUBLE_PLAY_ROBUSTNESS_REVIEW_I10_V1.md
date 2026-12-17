---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_ROBUSTNESS_REVIEW_I10_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I10 · Robustheit, Vergleich und Schutzwirkung

**Beide Vergleiche bleiben ohne Rang.** Ausgehend von e26c9ba58 wurden
die historischen Einzelversuche und die fünf getrennten GVEF-Urteile
für beide Sitzungen erneut berechnet. Es gibt keine unabhängige Bestätigung
für die Prognose, den Schutz oder eine Verbesserung des Kontos.

## Quellen und kausale Reihenfolge

1. Der [Leser](../../../scripts/ops/prepare_double_play_robustness_review_v1.py)
   bindet die Schritte 06–09, Plan 11, Gedächtnis 12 und die Messungen
   und Prognosen aus 13/14. Er vergleicht die Buchungen mit der jeweiligen
   Sitzung, der Messuhr und der ursprünglichen Aufteilung. Ab einer abweichenden
   Wahl wird der eigene Kontopfad aus 15 gerechnet. Beide zusätzlichen
   Horizonte durchlaufen eigene Kandidatenkonten.
2. Der alte Leser aus 16 stoppt am aktuellen Stand mit `PATH_RULES`.
   Die ursprüngliche Fassung d67355a6e liefert alle zehn hinterlegten
   Quellprüfsummen. Bei SL04 und SL05 prüft 6f6ff7bf6 seit I02 zusätzlich
   die Offline-Berechtigungen. I10 prüft die damalige Identität separat
   und lässt die heutigen Leser alle Werte erneut berechnen. Die Ergebnisse
   müssen vollständig mit dem archivierten Bericht übereinstimmen.
   Die alten Regeln und Siegel bleiben erhalten.
3. Der [Vergleich](../../../src/experiments/double_play_robustness_review_v1.py)
   verbindet vier Konten mit je 20 Prüfungen, der Einzelmetrik-Sperre und
   sechs zurückgestellten Verfahren. Die 80 Hauptprüfungen ergeben 38
   diagnostische Befunde, 31 fehlende Nachweise, acht abgewehrte Fehleingaben
   und drei gescheiterte Regimestresstests. Bei absichtlich beschädigten
   Büchern bleibt das rohe FAIL sichtbar. Die Ausführung mit diesen
   Fehleingaben wurde verhindert.
4. Über 17 werden das historische Quellverzeichnis f9e26fde4, der Plan,
   die GVEF-Quittungen, die Rollen, alle 57 Entscheidungen, Kosten,
   Kontoverläufe und Lernrückgaben erneut geprüft. GVEF hat den mechanischen
   Vergleich bestätigt. Die wirtschaftliche Aussage bleibt BLOCKED.
   Die Diagnose nutzt die vorhandenen Quittungen. Es wurde kein neuer
   unabhängiger Versuch angemeldet.
5. [Schritt 19](DOUBLE_PLAY_REGIME_V1.md) rekonstruiert 4.272 Zustände vor
   der Entscheidung einschließlich Mark, Kenntniszeit, Richtungszustand,
   Distanz und Gegenbewegung. Der mechanische Eingriff ohne L10 prüft den
   Auslöser. Ob die Richtung wirtschaftlich richtig war, bleibt ohne
   unabhängige Referenz offen. Forschungsregime und Positionsseite bleiben
   getrennt. Das Archiv enthält je Fall den Quellverweis und die gelesenen
   Sicherheitsfelder.

## Was die 31 offenen Prüfungen benötigen

Die [20 ursprünglichen Einzelregeln](DOUBLE_PLAY_ROBUSTNESS_V1.md) und
[SL04](../../../src/experiments/canonical_robustness_suite_v1.py) sind die
Quelle der Prüfparameter. Die Prüffassung umfasst u. a. 16 Ziehungen mit
Seed 0, Blocklänge 5, Sharpe-Untergrenze −1 am fünften Perzentil, rollende
Achterblöcke, Halbierung einer positiven Vergleichs-Sharpe, Schock 0,2 und
maximalen Rückgang 0,9. Diese historischen Diagnosewerte besitzen keine
belegte Kalibrierung für neue Freigaben. Der Einzelbericht enthält den
vollständigen Parametersatz, alle Ergebnisse, die Originalbegründung jedes
Lesers, die jeweilige Grenze und die Versuchskennung.

| Fehlender Nachweis | Fälle | Befund und erforderlicher Anschluss |
|---|---:|---|
| Training, Validierung und Abschlusstest | 4 | Alle Sitzungen wurden schon angesehen. Eine nachträgliche Aufteilung liefert keinen unberührten Test. |
| Walk-forward | 4 | Zehn UP- und 42 BTW-Rückgaben hatten jeweils kein vorher vollständig bekanntes Raster. Bei fünf BTW-Fällen fehlt die OPT-Rückgabe. Null zulässige Folgefenster. Das separate Auswahlverfahren braucht frühere abgeschlossene Fenster und den späteren Kontopfad. |
| Entfernen überlappender Zielzeiten | 4 | Die zeitliche Prognosesperre funktioniert. Ein unabhängiger Schnitt mitsamt belegter Entfernung grenzüberschreitender Ziele fehlt. |
| Sperrabstand | 4 | Vorab registrierter, aus der Abhängigkeit begründeter Abstand fehlt. Die strikte Kenntniszeit allein legt ihn nicht fest. |
| Parameterempfindlichkeit | 3 | Beide Kontrollen drehen ohne Prognoseparameter. Der UP-Kandidat liefert kein vollständiges Raster. Nur der BTW-Kandidat hat die diagnostische Folge 30/60/180 Sekunden. |
| Funding | 4 | Keine fällige Abrechnung im Messfenster. Die gebundene Reserve belegt keine tatsächlich gezahlte Rate. |
| Verzögerung | 4 | 64 von 65 Neubepreisungen sind möglich. Eine spätere Quote belegt weder einen Fill noch ein fortgeschriebenes verzögertes Konto. |
| Mehrfachtests | 4 | Suchfamilie, vorab festgelegtes Fehlerniveau und belastbare Einzelwahrscheinlichkeiten fehlen. Die benannte Bonferroni-Methode reicht dafür allein nicht aus. |

## Warum der Regimestress scheitert

Der SL04-Leser verlangt mindestens 0,15 je **beobachteter** Gruppe.
Genau 0,15 erfüllt die damalige Regel. Der Nenner umfasst die durchlaufenen
Pakete dieses Kontos einschließlich der bereits geschlossenen Abschnitte.
Gezählt wird die Seite vor dem Wechsel, nach dem Abbau FLAT. Fehlende
Gruppen erhalten keinen künstlichen Nullfall. Der Leser meldet den ersten
Verstoß. I10 zeigt zusätzlich jeden weiteren Verstoß desselben Kontos.

| Historischer Pfad | Bear | Bull | Flat | Gesamt | Gruppen unter der Grenze |
|---|---:|---:|---:|---:|---|
| UP Kontrolle | 163 | 24 | 0 | 187 | Bull 12,83 % |
| UP Kandidat | 141 | 13 | 87 | 241 | Bull 5,39 % |
| BTW Kontrolle | 2.188 | 1.843 | 0 | 4.031 | keine |
| BTW Kandidat | 63 | 72 | 3.896 | 4.031 | Bear 1,56 % und Bull 1,79 % |

Die drei fehlgeschlagenen Tests umfassen vier unterschrittene Gruppen.
UP endet in der Kontrolle am Veto und hat keinen gemeinsamen Endzeitpunkt.
BTW erfüllt die formalen Vergleichsmerkmale, die Exposition weicht jedoch
stark ab. Die diagnostische Nettodifferenz von +0,56008065 USD enthält
0,91358065 USD eingesparte Gebühren. Vor Gebühren verbleiben −0,3535 USD.
Der Unterschied belegt keinen Vorhersagevorteil. Ein günstiger Einzelwert
kann weder die Sperren aufheben noch eine Auswechslung auslösen.

## Kill Switch und Lernweg A

Der [Slot-Host](../../../scripts/ops/scheduled_test_slots_v1/host.py) liest
die Sperre vor Vorbereitung und erneut vor dem Start. Nur Shadow 1 und 4
haben den zusätzlichen Messbeleg an dieser Stelle. In der historischen Gruppe
8372691855028772 meldeten diese beiden Belege PASSED bei stabiler Quelle
NO_FILE. Die 1.738.333 bzw. 1.761.291 ns messen die Vorprüfung. Ein fehlender
optionaler Zustand belegt keine aktive Freigabedatei.

- **Vor dem Start.** In einem getrennten Prozess zeigte der gemeinsame
  Vorprüfer mit temporärer Zustandsdatei bei ACTIVE keinen Schalterstopp.
  KILLED und RECOVERING führten jeweils zum Abbruch vor dem Starter.
  Bei vier Wiederholungen mit KILLED lagen zwischen Schreibbeginn und
  Rückkehr des Dateischreibens 60.042 bis 123.667 ns und zwischen dessen
  Rückkehr und Abbruch der Vorprüfung 1.314.959 bis 1.473.833 ns.
  Diese lokale Einzelmessung ist keine garantierte Reaktionszeit.
- **Während einer Position.** Die isolierte Gegenprobe verwendet die beiden
  originalen Paper-Bücherfolgen jeweils mit dem Paper- und Shadow-Rechenweg
  aus I06. Das erste Buch bepreist einen separaten Einstieg in gleicher
  Menge wie der Altbestand. Beim ersten Wechsel wird die isolierte Sperre
  über KILL_ALL an den Master-Adapter gegeben. Diese Zuordnung gehört zur
  Simulation. Die ausführende Prüffunktion liest die Antwort vor der
  Buchung. Start und direkte Umkehr erzeugen keinen Fill. Das notwendige
  Schließen erzeugt genau einen zusätzlichen reduzierenden Fill.
  Der anschließende Neuversuch bleibt gesperrt. Beide Rechenwege enden
  mit null Restposition und null gebundener Marge. Aus −32 UP bzw. −7 BTW
  werden 25,099967 USDT bzw. 24,77963160 USD frei verfügbares simuliertes
  Eigenkapital. Dies sind isolierte Kontostände und keine Schadensbeträge.
- **Stornierung.** Der Leser wird auch für CANCEL_PENDING ausgewertet.
  Bei sofortiger simulierter Ausführung gibt es keinen offenen Auftrag.
  Die Antwort kann keine Stornobestätigung liefern. Ein echter offener
  Auftrag sowie dessen Stornierung und Kapitalfreigabe bleiben unbelegt.
- **Historische Wirkung.** Fünf erneut geprüfte Shadow-Manifeste belegen
  zwei Datenlücken, zwei erschöpfte Wiederverbindungsbudgets und einen
  Transportabbruch. Ein weiterer Fall endete vor dem Start. Es fehlen eine
  unabhängige zeitgerechte Gefahrenreferenz und die vollständige Wirkung
  bis zu Auftrag, Fill und Abgleich. Bei Paper belegt keine der 4.272
  Entscheidungen einen individuellen Schalterzustand mit Antwort.
  Die Vorprüfung belegt keine laufende Überwachung der Positionsführung.
  Ein Zusatzversuch mit neuen Slots oder eine Wiederfreigabe fand nicht statt.
- **Rücklesen.** Der Bericht enthält 4.278 nach Sitzung und Ereignis
  gebundene Einträge für Lernweg A. Identische Wiederholung bleibt einmalig,
  ein Widerspruch sperrt die Aufnahme. Der Leser prüft die vollständige
  Menge gegen den separat verankerten Bericht. Für einen zeitlich zuordenbaren
  Entscheidungsbeleg kann er eine getrennt authentifizierte Antwort und eine
  unabhängige Referenz nach Schritt 19 prüfen. Berechtigter Stopp, Fehlalarm,
  übersehene Gefahr und korrekte Freigabe bleiben ohne diese Belege offen.
  Ein blockierter Auftrag braucht eine eigene Verbraucherquittung, ein Schaden
  außerdem einen vollständigen Gegenvergleich. Keine automatische Lernzulassung.

## Drei getrennte Archivfragen

**Meta.** Die [GVEF-Referenz](../../../tests/evaluation/golden_vectors/test_measured_learning_reference_v1.py)
bindet einen synthetischen Mechanikbeleg. Der Archivleser prüft Datensatz,
Originalbytes, Quellbindung, Fehler- und Abweichungskennung sowie den
kanonischen Meta-Digest. Der alte Aufruf wollte denselben SHADOW-Eintrag
ohne bestätigte Shadow-Herkunft erneut zum Lernen verwenden. Die spätere
Trennung in 468600b6b bleibt wirksam. Die Ablehnung mit
`TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING` ist Teil der Abnahme.

**Kaufman.** Bei f903e46b6 war das benachbarte CSRHR-Programm im Entwurf,
der Rückstand offen und die Zahl der Entwicklungsläufe null. Beide bisherigen
Fingerabdrücke sind im Git-Original überprüft. Im heutigen Stand ist ein
Lauf verbraucht. Die eigenständige Gegenhypothese endete mit
`FAIL_CLOSED_NO_RETRY`. Die drei Kaufman-Leser verwenden dafür die
[Programmprüfung](../../../src/research/cross_sectional_short_horizon_return_reversal_research_program_v1.py)
und die [Abschlussprüfung](../../../src/research/cross_sectional_short_horizon_return_reversal_hypothesis_backlog_v1.py)
einschließlich der Auswertung. Der historische Verweis im Kaufman-Entwurf
behält seine damalige Bedeutung. Keine Änderung der Strategien, Parameter,
Hypothesen oder Forschungsfreigaben. Der separate CSRHR-Test für eine
weitere Nachbarhypothese Open Gap erwartet noch OPEN_BACKLOG, obwohl diese
ebenfalls geschlossen ist. Dieser fremde Test bleibt unverändert.

**Ehlers.** Die Registrierung 20260710T115835Z bescheinigt sechs Trades
bei damaliger Mindestzahl 50, Nettoanteil −0,020939974776106464 und
`INCONCLUSIVE`. Die Registrierungs-, Bindungs- und Implementierungsdigests
stimmen. Das ist eine Aussage des historischen Berichts. Im geprüften
Datenarchiv auf M2DATA unter der Wiederherstellung vom 16. Oktober enthält
der Zeitstamm 20260520T161443Z nur Datensätze und Planungsunterlagen.
Der ursprüngliche Dokumentenpfad ist nicht vorhanden. Weder der lokale
Quellenindex noch die geprüften Git- und Archivverweise liefern das
Originalpaket. Andere, nicht eingebundene Sicherungen bleiben ungeprüft.

Es fehlen die sechs Originaldateien einschließlich
`accounting_reconciliation.json` und fünf Manifeste. Die aktuelle
Betriebsumgebung hat keinen gesetzten Archivstamm. Der [Registrierungstest](../../../tests/ops/test_ehlers_cycle_filter_v1_terminal_inconclusive_insufficient_sample_and_distinct_futures_research_scope_definition_v0_contract.py)
bleibt rot. Der Leser meldet alle fehlenden Dateien und akzeptiert bei
verfügbarer Quelle nur die gebundenen Manifeste mit erfolgreicher
Originalprüfung. Es gibt keinen erneuten Versuch mit derselben Bindung.

## Nachvollziehen

Das lokale Prüfarchiv enthält `I10-Einzelpruefungen-2026-12-17.json` und
`I10-Robustheit-2026-12-17.json.gz`. Der Inhaltsdigest der vollständigen
Fassung lautet `3f696968d7a8dab4616c5042fcda053367b3c9fb8a73b3172cd0117ecc6c2a5e`.
Die Rekonstruktion benötigt die lokalen Originalquellen, die genannten
Git-Objekte und den damaligen Belegstand. Neu verfügbare Ehlers-Belege
ändern das Ergebnis und erfordern einen getrennten Bericht.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_robustness_review_v1 "$ARCHIV" \
  --verify "$ARCHIV/I10-Robustheit-2026-12-17.json.gz"
```

[Vertragstests](../../../tests/ops/test_double_play_robustness_review_v1.py)
prüfen fehlende Quellen, vertauschte Rollen, nachträglich eingefügte Ränge,
zeitlich unzulässige Referenzen und Änderungen des Nachbarprogramms.
