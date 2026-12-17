---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_DECISION_CYCLE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 27 · Was ein Empfänger aus einem Befund macht

**17.12.2026 · WAIT_FOR_REGISTERED_SHADOW_1**. Die historischen Entscheidungen
und die isolierten Verträge sind prüfbar. Die sechs Abbrüche aus
[Schritt 25](DOUBLE_PLAY_SHADOW_SIGNAL_V1.md) und die beiden historischen
Kontovergleiche aus [Schritt 26](DOUBLE_PLAY_PAPER_PAIR_V1.md) liefern keine
registrierte Folgeprüfung. Ein Abbruch liegt vor dem Start und hat nur
einen Quellenbeleg. Fünf haben Laufmanifeste. Alle sechs bleiben ohne
Handelslabel der Datenprüfung zugeordnet.

## Was der Archivleser erneut geprüft hat

Der [Leser](../../../scripts/ops/prepare_double_play_decision_cycle_v1.py)
bindet die Berichte 26 und 23 über zwei externe Inhaltsdigests. Er prüft
die Konten aus 26 erneut, rekonstruiert aus 07–11 den Auftrag und liest
beide GVEF-Belege aus 17 gegen Frage, Varianten, Datensatz und Trace.
Die vier Aufrufe je Sitzung bestehen aus Basis und Kandidat sowie der
Wiederholung beider Aufrufe. PASS gilt für Parameter und ausbleibende
Anwendung. Das Wirtschaftsurteil bleibt BLOCKED.

Er verbindet jede Entscheidung über 13, 14, 15, 17, 18, 21 und 23 mit
den Empfängern. Er spielt die Prognose und Merkmalsvergleiche erneut durch,
prüft die Archivquittungen, die Meta-Bewertung und den Verweis auf den
jeweiligen Suchversuch. Suchhistorie und ursprüngliche Rohkurse stammen aus
den gebundenen Belegen. Der Leser startet keine neue Suche.

| Messung | UP | BTW |
| --- | ---: | ---: |
| Entscheidungen | 10 | 47 |
| Zulässige gemeinsame Ausstiege | 6 | 47 |
| Messbares Folgeziel | 2 | 42 |
| Zwei numerische Schätzungen | 0 | 43 |
| Veränderte Schätzung | 0 | 43 |
| Veränderte Modellwahl | 0 | 1 |
| Ablehnung wegen fehlender Wiederholungsbegründung | 9 | 0 |

Die 8.821 eindeutigen Lesebelege enthalten 4.272 Schutz- und 4.272
Kapitalbeobachtungen, 57 Kostenvorgänge, 57 Suchentscheidungen, 106
Merkmalsprüfungen, 48 Eingänge beim Selbstlernen und neun Datenprüfungen.
Die 48 umfassen vier ausgeschlossene Fälle. Die neun Datenlücken und die
neun abgelehnten Wiederholungen zählen unterschiedliche Sachverhalte.
Die Summen belegen die lokale Zuordnung. Eine frühere Zustellung an
laufende Dienste ist damit offen.

### Schleife A und die tatsächlichen Konten

Der [Rückweg](../../../src/experiments/double_play_feedback_v1.py) aus
`151b4b073` entfernt für die Gegenprobe nur den jüngsten bekannten
gleichgerichteten Vorgänger. Bei BTW Nr. 9 änderten drei auf vier
Vorgänger die erwartete Nettodifferenz Umkehr minus Schließen von
+0,00356843 auf −0,01273499 USD (gerundet). Die Wahl wechselte von
Umkehr zu Schließen. Nach 60 Sekunden betrug die gemessene Differenz
−0,13356570 USD. Der Kandidat pausierte bereits. Die rechnerische
Verlustvermeidung wurde darum nicht als Kontogewinn erfasst.

Die erste Abweichung zwischen den simulierten Konten beantwortet eine
andere Frage. Bei UP las der Kandidat −0,30211650 USDT und schloss am
nullbasierten Index 153, während die Basis auf +31 Kontrakte drehte.
Bei BTW führte zunächst +0,07681233 USD zur Umkehr beider Varianten.
Am Index 134 führte −0,01871419 USD zum Schließen gegenüber −6 Kontrakten
der Basis. Der Bericht enthält ab diesen Punkten einschließlich der
Abweichung jeweils 34 und 88 Ereignisse für UP sowie zweimal 3.897 für
BTW. Über Cursor und Pfadprüfsumme ist jeder Zustand in 15 nachlesbar.
Die unvollständige UP-Basis endet am Veto.

### Schleife B und die abgewiesene Wiederholung

Die [OPT-Suche](../../../src/experiments/canonical_advanced_search_v1.py)
weist das Duplikat bei geforderter und fehlender Begründung ab. Der
Status lautet REJECTED_DUPLICATE_WITHOUT_RETEST. Das Selbstlern-Meta-Modul
liest die Entscheidung, bewahrt den bisherigen Versuch und schließt
die Wiederholung mit RETEST_CLOSED. Die neun UP-Fälle betreffen jeweils
20/50. Ohne den Hinweis hätte die Archivprüfung denselben Versuch als
ALREADY_MEASURED eingestuft. Die nächste Auswahl blieb jeweils 30/50.
Diese Fenster gehören zur historischen Suchstudie. Sie ändern keinen
Double-Play-Parameter. Der Prozessbefund erzeugt null neue Marktproben.
Die Opportunitätswirkung bleibt unbekannt. Erst eine neue unabhängige
Periode oder ein nachgewiesener Messfehler gibt Anlass zur erneuten Prüfung.

### Schleife C und Prüfrollen

Die beiden Merkmalsprüfungen pro zulässigem Fall bleiben mit ihren
Eingängen in 21 und den Ergebnissen in 23 verknüpft. Schleifen A, B und C
bezeichnen Funktionen. Die Herkunft über einen Lernweg und die Prüfrolle
bleiben eigene Merkmale. Ein unabhängiger Testfall bleibt geschützt.

## Isolierter Folgeweg

Der [Vergleich](../../../src/experiments/double_play_decision_cycle_v1.py)
liest extern bestätigte, versiegelte Ergebnisse. Der Prüfer muss die
Herkunft der Anker, den rechtzeitigen Prüfplan, den Datensatz und ein
eventuelles unabhängiges Urteil außerhalb des Lesers absichern.

1. `observe` prüft die GVEF-Bindung und den Auftrag. Shadow führt den
   dimensionslosen logarithmischen Marktertrag und die Schutzantwort
   getrennt vom gelesenen Nettowert. Paper liefert die Nettodifferenz in
   Kurswährung, offene Schutzfragen, beide Kontoverläufe und die erste
   abweichende Ausführung. Ein Einzelkonto ergibt keine Portfolioaussage.
2. `deliver` trennt Empfänger in einer lokalen, vom Aufrufer gehaltenen
   Zuordnung. Entwicklung liefert zulässige Werte an 18–21. Unmessbare
   Entwicklung geht zur Datenprüfung. Unabhängige Fälle liefern nur einen
   Prüfverweis an die Validierungsstelle. Doppelte Übergaben bleiben
   einmal gezählt. Widersprüche sperren die Übergabe.
3. `validate` prüft Sitzung I und II für 1 → 4 oder 2 → 5. Der spätere
   Auftrag muss den früheren Befund binden. Eine separate Beurteilung
   muss genau diese Messung, Version, Frage, zeitliche Reihenfolge und
   Unsicherheit belegen. Ohne Quittung wartet der Leser. Ein externes
   Urteil begründet keine wirtschaftliche Freigabe.
4. `register_revision` prüft eine neue Entwicklungsquelle über den
   [Eingang aus Schritt 10](../../../src/experiments/double_play_reopening_v1.py)
   und hält bei Schritt 11. Die unabhängige Sitzung dient nur der
   zeitlichen und sachlichen Abgrenzung. `check_later` prüft eine
   separat vorgelegte spätere Entwicklungsquittung gegen die neue
   Anfrage, die unveränderte Basisregel, neue Daten, Sitzung, Kandidat
   und GVEF-Beleg. Ein Datum allein genügt nicht.

Die [Tests](../../../tests/ops/test_double_play_decision_cycle_v1.py)
verwenden synthetische Sitzungen und den GVEF-Evaluator. Für Sitzung III
wird die Schnittstelle mit einer konstruierten Quittung geprüft. Weder
ein neuer Durchlauf aller Zwischenstufen noch persistente Zustellung,
Training, wirtschaftliche Bestätigung oder Testwechsel sind nachgewiesen.

## Wiederholung mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_decision_cycle_v1 "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-11*.json "$A"/Schritt-17*.gz "$A"/Schritt-13-Einzel*.gz "$A"/Schritt-14-Prog*.gz "$A"/Schritt-15-Konto*.gz "$A"/Schritt-18-*.gz "$A"/Schritt-21-*.gz "$A"/Schritt-23-*.gz "$A"/Schritt-24*.json "$A"/Schritt-25*.json "$A"/Schritt-26*.json --trusted-paper db4a064cdcb920cf3e657ab389c6ef2c7874bb80a9d38dc78fac7f7d16cf64a6 --trusted-meta 8dd405f156d539b2fee8c4b1891e8e3e9b9d5c741251cb6743cdd2334528e88b
```

Inhaltsdigest `dcc19f6d521d93df414d0679059d6498f7bb22a87004e9bb58561e9b4843a0f8`.
