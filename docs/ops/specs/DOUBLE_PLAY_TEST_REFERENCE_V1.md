---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_TEST_REFERENCE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 28 · Wechsel und Rückfall eines isolierten Testverweises

**17.12.2026 · WAIT_FOR_REGISTERED_SHADOW_1**. Die beiden historischen
Vergleiche tragen keinen Wechselvorschlag. Die Simulation hat keinen
Zugang zu einem operativen Verweis. Für eine spätere Nutzung sind die
Testgrenze, Zuständigkeit und Rückfallregel durch den zuständigen
Verantwortlichen noch ausdrücklich festzulegen und freizugeben.

## Befugnis und Quellen

Der [historische Master](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
erlaubt in Zeilen 747–759 eine Empfehlung und verbietet das automatische
Ersetzen des maßgeblichen Champions. Das [SL06-Original](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL06-CANONICAL_CHAMPION_CHALLENGER_V1.original.txt)
und die [Implementierung](../../../src/experiments/canonical_champion_challenger_v1.py)
aus dem Git-Stand `9397d04a3` stimmen darin überein. Der Archivleser
prüft beide Originaldateien per SHA-256 und die Grenzen im laufenden
Python-Modul. Der Wunsch nach einem späteren automatischen Testwechsel
ist im Stufenplan und dessen Prüfbericht dokumentiert. Die dort referenzierte
Kurzfassung S war am angegebenen Desktop-Pfad nicht mehr vorhanden.

Der [Archivleser](../../../scripts/ops/prepare_double_play_test_reference_v1.py)
folgt vom externen Digest aus [Schritt 27](DOUBLE_PLAY_DECISION_CYCLE_V1.md)
über 26 und 25 zu 24 und 17. Er prüft beide GVEF-Quittungen gegen Trace,
Frage, Arme und Quelle sowie alle 57 Entscheidungsbezüge, Aktionen und
die Pfadprüfsummen. PASS betrifft Parameter und den Verzicht auf Anwendung.

| Quelle | Eingänge | Fachlicher Befund | Entscheidung |
| --- | ---: | --- | --- |
| UP, USDT | 10 | Vergleichbarkeit abgelehnt, gemeinsamer Endwert fehlt | Warten |
| BTW, USD | 47 | Historisch +0,56008065 USD, unabhängiger Nachweis fehlt | Warten |
| Shadow | 6 Abbrüche | 0 gültige Messungen, 0 registrierte Paper-Paare | Warten auf Shadow 1 |

Bei BTW ergeben −0,3535 USD vor Gebühren plus 0,91358065 USD eingesparte
Gebühren den historischen Unterschied. Das ist keine neue Beobachtung.
Die Instrumente bleiben getrennt. Es liegen weder ein bestätigtes Urteil
für einen Wechsel noch eine zugehörige Freigabe vor.

## Entscheidungskette der Simulation

1. [propose](../../../src/experiments/double_play_test_reference_v1.py)
   bindet Entwicklung 2 und unabhängige Prüfung 5 über den Leser aus 27.
   Auftrags-, Frage-, Paar-, Versions-, Instrument- und Währungsbezug
   müssen stimmen. Die Nettodifferenz muss den beiden Konten entsprechen.
   Null bedeutet Gleichstand in derselben Kurswährung. Es gibt keinen
   neuen Prozentsatz und keine eigenständig angenommene Signifikanzgrenze.
2. Kosten, Risiko, Regime, Portfolio und Mehrfachtests benötigen einzeln
   zugeordnete, begründete Belege für dasselbe Urteil und dieselbe Messung.
   Die jeweiligen Prüfer liefern das Ergebnis und die Unsicherheit.
   Die Simulation berechnet keine Ersatzurteile. Ein Schutzfehler sperrt
   den Versuch. Verlust, Widerlegung oder sonstiges negatives Prüfurteil
   belassen die Basis. Bei fehlender Bestätigung, unklarer Prüfung oder
   Gleichstand wird gewartet. Nur eine bestätigte positive Differenz mit
   fünf bestandenen Prüfungen ergibt einen Vorschlag.
3. Ein eigener Testverweis beginnt bei der Basis und muss diese zuerst
   erfolgreich lesen. Die separate simulierte Erlaubnis bindet den
   vorgegebenen Verantwortlichen, die Instanz über ihren letzten Digest,
   Vorschlag, Kandidaten, Gültigkeitszeitraum und Rückfallregel. Alle
   Zeitpunkte der Zustandswechsel sind UTC-Nanosekunden. Die Erlaubnis
   gilt bis ausschließlich zum Ablauf. Zusätzliche Felder sind unzulässig.
4. Eine Prozesssperre schützt Prüfung und Veröffentlichung des neuen
   Verweises. Jede unveränderlich serialisierte Fassung enthält Version,
   Vorgänger, Zeitpunkt und Prüfsumme. Ein veralteter Vorgänger sperrt
   die Instanz auch für nachfolgende Entscheidungen. Die Historie bleibt
   lesbar. Ein neuer Versuch benötigt einen neuen Prüfkontext.
5. Die erste spätere Entscheidung verwendet einen frischen isolierten
   Paper-2-Auftrag, eine passende Auswahl, einen Ladebeleg und eine aktive
   Schutzfreigabe. Der [Leser aus 24](../../../src/experiments/double_play_comparison_lock_v1.py)
   prüft die tatsächlichen Policy-Bytes. Nur der Kandidat liest den
   eingefrorenen Nettowert. Der Rückbeleg bindet Eingabe, Verweis,
   Entscheidung und gelesene Variante. Es entsteht keine Order.
6. Bei abgelaufener Erlaubnis vor dem ersten Lesen oder fehlgeschlagener
   Kandidatenprüfung erfolgt die Rückkehr zur vorher gelesenen Basis.
   Nach dem Lesen kann ein gebundener Verlust-, Schutz- oder Versionsbeleg
   die Rückkehr auslösen. Der Versuch bleibt gesperrt. Die erste spätere
   Basisentscheidung hat einen eigenen Beleg. Eine beschädigte Rückfallquelle
   sperrt die Instanz. Es gibt kein automatisches Wiederholen.

## Prüfgrenze

Die [Tests](../../../tests/ops/test_double_play_test_reference_v1.py)
verwenden synthetische Bücher, Prüfentscheidungen und Berechtigungen.
Der GVEF-Auswerter, die Paper-Kontorechnung und der Entscheidungsleser laufen
im Test tatsächlich. Die negative Testprognose von −0,4 USD führt für den
Kandidaten zum Schließen. Die Basis entscheidet vor und nach dem Versuch
jeweils auf Umkehr. Der Prognosewert ist ausschließlich ein Testdatum.

Die Simulation ist auf einen Wechsel im Speicher eines Prozesses begrenzt.
Sie schreibt weder Dateien noch Betriebszustand. Die Anker müssen von
unabhängigen Erzeugern stammen. Eine Prüfsumme authentifiziert keine Person.
Eine betriebliche Berechtigungsprüfung, ein dauerhaft gespeicherter Wechsel,
Wiederanlauf und Stromausfallsicherheit sind damit nicht nachgewiesen.

## Wiederholung mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_test_reference_v1 "$A"/Schritt-17*.gz "$A"/Schritt-24*.json "$A"/Schritt-25*.json "$A"/Schritt-26*.json "$A"/Schritt-27*.json --trusted-cycle dcc19f6d521d93df414d0679059d6498f7bb22a87004e9bb58561e9b4843a0f8
```

Inhaltsdigest `f1d98e12a491759ea2abb05b5859145565c6f0ce443dd99efd15032bc51ed824`.
