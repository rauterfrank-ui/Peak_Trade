# I29 · Historische Rücklesung des Lernkreises

Ausgangspunkt ist I28 auf `693a3f702`. I29 trennt die ursprüngliche Aussage
von der Wiederholung mit heutigen Lesern. Die vorhandenen Siegel bleiben
Prüfeingaben. Ein positives Ergebnis bedeutet, dass sich die archivierte
Aussage nachvollziehen lässt. Auch ein damaliges Scheitern oder eine
fehlende Beobachtung kann sich so bestätigen.

## Bindungen der Paper-Kette

| Stelle | Ursache und Prüfung |
|---|---|
| I10 und Schritt 13 | Der Vergleich enthält den damaligen Hash des Gedächtnislesers. I10 prüft den vollständigen Schritt 13 am Originalanker. Das Protokoll aus Schritt 16 prüft den Quelltext auf `d67355a6e` und die aktuelle Datei. Nur die temporäre Ansicht für den Quellabgleich erhält den aktuellen Leserhash. Alle weiteren Vergleiche verwenden den ursprünglichen Inhalt. Der Bericht weist die gesamte Quellabweichung aus. |
| I14 | Der Versionsnachweis enthält den Portfolio-Stand von I13. Genau beim bekannten Paket darf der Neulauf die I25-Version enthalten. Alle übrigen Felder müssen übereinstimmen. |
| I15 | Die ursprüngliche Fassung von Leser und Berechtigungstest ist an `30a035458` gebunden. Der neuere Negativtest wird am Git-Objekt von `3800bbd6a` geprüft. Der Leser vergleicht den vollständigen Abnahmeinhalt einschließlich Tests, Rechte und Zweitvotum. Nur `--reproduce` führt die 1.084 Kontrollen in 20 Dateien erneut aus. |
| Synthetischer Referenzvektor | I28 fordert für Ausführungen die vollständigen Sucheingaben. Der registrierte Testvektor benutzt noch die alte Suchdarstellung und bindet Lücke und Fehler an die Versuchsidentität. Der [Meta-Adapter](../../../src/experiments/canonical_research_result_to_meta_input_v1.py) erkennt genau ein vollständiges Dokumentpaar über SHA-256, prüft beide Eltern und verbietet Ergänzungen. Der bestehende [Vektortest](../../../tests/evaluation/golden_vectors/test_measured_learning_reference_v1.py) belegt die historische Übergabe und die heutige Ablehnung als Lerneingang. |
| Schritt 19 und I24 | Der [Regimeleser](../../../scripts/ops/prepare_double_play_regime_v1.py) prüft den Originalanker und die drei damaligen Quellhashes. Für den Vergleich setzt er ausschließlich Leser, Analyse und Vertrag auf die tatsächlich gelesenen Dateien. Die vollständige typgenaue Prüfung gilt auch in I24. |
| Schritte 12 und 21 | Der [Archivpfad](../../../src/experiments/scheduled_learning_continuation_v1.py) akzeptiert drei belegte Git-Revisionen mit gebundener Anfrage und ohne Autorität. Er erzeugt die alten Suchansichten aus heutigen Berechnungen. Auswahl, Kontrollwahl, Messung, Reihenfolge und Route müssen wieder passen. Schritt 21 trennt die geänderten Leser von den fachlichen Daten. Der reguläre Optimierungsaufruf bleibt strikt. |
| I18 und I19 | I19 ruft den vollständigen I18-Leser auf. Die ursprüngliche Kette umfasst 57 Fälle. In neun Fällen ändert die Fehlerhistorie den Ausschlussstatus. Die abgeprüften Entnahmen ändern keine Wahl. |
| I20 und I21 | Alle vier Paper-Arme bleiben gescheitert. Von 80 Prüfungen bestehen 18, bei 31 fehlt die Fähigkeit, 20 sind blockiert und 11 scheitern. Von 22 Vergleichsmerkmalen stimmen 21 überein. Bei UP fehlt der Zeithorizont der Kontrolle. Beide Entscheidungen bleiben ohne Rangfolge. |

Der vollständige Vergleich nimmt auch bei neu berechnetem Siegel keine
geänderten Urteile, Typwechsel zwischen Zahlen und Wahrheitswerten oder
zusätzlichen Rechte an. Die alte GVEF-Quellgeneration wird an ihrem
damaligen Baum geprüft. Sie wird dadurch keine aktuelle GVEF-Freigabe.

## Zwei zusätzliche Shadow-Sitzungen

Der [I29-Leser](../../../scripts/ops/verify_historical_learning_i29_v1.py)
bindet für jede Sitzung die Kette, Anfrage, Antwort, Abschlussquittung und
drei vorbereitete Aufträge in dieser Reihenfolge. Die beiden Anker stammen
aus dem lokalen Archiv der Revision `e876eb0ac`. Sie erlauben den Vergleich
mit diesem Bestand. Die Herkunft der Marktdaten ist damit nicht authentifiziert.

1. Journal, Quittung, native Artefaktbytes, Messungsidentität und gespeicherte
   Owner-Datensätze werden gegengeprüft. Die vier Läufe je Versuch umfassen
   Gesamtreihe, Training, Validierung und Holdout. Die volle Renditereihe
   und die getrennten Kennzahlen müssen zu den vorbereiteten Eingaben passen.
2. Die historische Regel prüfte bei positivem Trainings-Sharpe den Einbruch
   im Holdout. Der Leser prüft die Mindestgrößen und alle alten Katalogzeilen.
   Die aktuelle Bewertung prüft zusätzlich die Validierung und braucht für
   den relativen Vergleich eine positive Trainingsreferenz.
3. Nur ein damals bereits vorhandener Fehler darf als Elternbezug des nächsten
   Versuchs dienen. Die Identitätsreferenz muss sich aus demselben gescheiterten
   Gate vollständig rekonstruieren lassen. Die heutige Referenz wird separat am
   vollständigen Versuchsdatensatz geprüft. Der Austausch erfolgt ausschließlich
   an der Kopie des Folgeauftrags. Die damalige Suche verwendet die Originale.
4. Der Leser prüft Champion-Vergleich, beide Meta-Übergaben, Spread-Rückgabe
   in Basispunkten, GVEF-Quittungen und alle drei Suchentscheidungen je Sitzung.
   Die archivierte Spread-Rückgabe wird mit `verify=True` gelesen. Die Auswahl
   des dritten Versuchs darf keine erst heute abgeleiteten Fehler enthalten.

| Sitzung | 5/50 | 20/50 | 30/50 |
|---|---|---|---|
| `scheduled-50100783401-s1` | FAIL bleibt FAIL | FAIL bleibt FAIL | FAIL bleibt FAIL |
| `scheduled-50100783401-s4` | unvollständig → FAIL | unvollständig → FAIL | bleibt unvollständig |

In Slot 1 wechselt die erste Ablehnungsursache vom Holdout zur Validierung.
In Slot 4 fällt die Validierungs-Sharpe in den ersten beiden Versuchen ab.
Im dritten fehlt eine positive Trainingsreferenz. Bei allen sechs Versuchen
fehlen dem alten Auftrag die heute verlangten separaten rollierenden Daten.
Der frühere positive Befund für ROLLING_OOS ist damit heute blockiert.

In beiden Paaren 20/50 gegen 30/50 unterscheiden sich die Strategiezähler.
Die gemappten Engine-Signale und die Equity-Reihen im Holdout bleiben gleich.
Die Differenzen bei Rendite, maximalem Drawdown und Sharpe sind jeweils null.
Diese Ergebnisse erlauben keine Aussage über einen wirtschaftlichen Vorteil.

## Reproduktion

`ARCHIV` bezeichnet das externe Prüfarchiv mit den ursprünglichen Paketen.
Die ergänzenden Shadow-Daten werden nur aus den beiden benannten lokalen
Sitzungen gelesen. Ausgabe erfolgt auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_robustness_review_v1 "$ARCHIV" --verify "$ARCHIV"/I10-*.json.gz
./scripts/pt -B -m scripts.ops.prepare_double_play_test_recovery_v1 "$ARCHIV" --verify "$ARCHIV"/I14-*.json*
./scripts/pt -B -m scripts.ops.prepare_double_play_acceptance_v1 "$ARCHIV" --verify "$ARCHIV"/I15-Gesamtabnahme-2026-12-17.json --trusted ce2907a919318f7275c5dde218c3d94ee40cfb54ae8b324fb333495d9141a234 --reproduce
./scripts/pt -B -m scripts.ops.verify_double_play_failures_i19_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_double_play_robustness_i20_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_double_play_comparison_i21_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_regime_evaluation_i24_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_advanced_search_i28_v1 "$ARCHIV"
./scripts/pt -B -m scripts.ops.verify_historical_learning_i29_v1
./scripts/pt -B -m pytest -q -p no:cacheprovider tests/ops/test_historical_learning_i29_v1.py
```

| Neuaufbau | SHA-256 des Berichtsinhalts |
|---|---|
| I10 | `f7ab800926d3dc295690f01e2608f7bb0c57154895bb94d4430ad6ee70fbb959` |
| I14 | `8c7ec281b0118bd5249a714a9b4fd2a5619fa23edfd16341a97ec9bd530f5a77` |
| I15 | `f8b5e33c2f1edcb98ae47da3ca93423928b65501e0d21cd04f67cd239f2e3d9d` |
| I18 | `d92a61be4dc084f6ae1fa33c7571ea9a9da11a5a977ac900b7f887aa6dfe3b5a` |
| I19 | `03696634f2da10e232bd97a74ce847af73e39bcaf71ecd65546fd71ef72d6b73` |
| I20 | `76c518adf8186aedb673bb24434f1e1c54d83ea27c6fb324eddbfc50046d673a` |
| I21 | `79653a6d798942e4970848d77c54e2b64d5cc44d584483e2ae8ae329b73e8800` |
| I24 | `17e62c85e0612383531c2aea1c9459ee8a2dfc76fc05d62014874fd841641099` |
| I28 einschließlich I26 und I27, 57 Ketten | `6010b7e7725d10857fd7d9e2a1e0405246bdcb944488b3d3067f5dfafcb146f6` |
| I29, zwei zusätzliche Ketten | `9ef98c3d6bac357b9722cd3571a2f8167faa497f2371c16ac0faa9d197117719` |

I10 meldet weiterhin fehlende Ehlers-Originale. Die historische Abnahme enthält
weiterhin kein fachliches Zweitvotum. Der bekannte Master-V2-Vergleich,
die Betriebsrevision, der Shadow-Schutzpfad und die Prognoserückmeldung
bleiben getrennte offene Punkte. I29 startet keine Handels- oder Lernläufe
und erteilt keine Betriebsrechte.
