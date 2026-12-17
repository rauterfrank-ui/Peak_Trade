---
docs_token: DOCS_TOKEN_LEARNING_INVENTORY_I16_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I16 · Welche Lernbausteine wir erhalten und wo die Belegkette endet

**Stand 17.12.2026 · 73f133cf809dd308dc506da0cc5b2f6448677dcb**

Für die Weiterarbeit haben zwei Befunde Vorrang. Beim Top-N-Export kann ein
Prüfurteil erst nach dem Ersetzen einer Datei eintreffen. Bei 35 von 41 älteren
Verzeichnisprüfern fehlt die gemeinsame Reservierung von Konfiguration und
Kill-Switch. Vor einer neuen Anbindung dieser Pfade sind die endgültigen
Schreibziele und ihre Leser zu prüfen. Aus den Befunden folgt keine Änderung
der laufenden Slots.

## Abgrenzung und Einzelnachweis

Die [ursprüngliche Phase 0](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
fordert die Entscheidung über Altkomponenten. Das [Register](LEARNING_INVENTORY_I16_V1.tsv)
führt pro Datei Pfad, Git-Objekt, Empfehlung und Begründung. 400 Quelldateien,
60 Skripte und fünf Konfigurationen ergeben 465 Einträge. Enthalten sind alle
82 Dateien des alten Learning Loop, alle 15 des Promotion Loop, die übrigen
Meta-Module, 120 Dateien des Lernbereichs und 164 des Experimentbereichs.
Die weiteren Schnittstellen sind einzeln benannt. Das historische Package N
verwendet ebenfalls das Kürzel I16 und bleibt eine eigenständige Identitätsbindung.

| Empfehlung | Dateien | Konsequenz für die Weiterarbeit |
|---|---:|---|
| KEEP_AND_HARDEN | 226 | Funktion und Nachweisgrenze erhalten. Erforderliche Härtung gesondert bewerten. |
| REUSE_AS_RESEARCH_ONLY | 236 | Nur für abgegrenzte Forschung, Diagnose oder Vergleich wiederverwenden. |
| DEPRECATE_REMOVE_LATER | 3 | Alte Apply-CLI, Auto-Policy und leere Overlay-Datei erst nach Klärung ihrer Kompatibilitätsnutzer ablösen. |
| UNKNOWN | 0 | Alle Registerzeilen haben eine fachliche Einordnung. Laufzeitfragen bleiben getrennt offen. |

Die Empfehlungen gelten für den beschriebenen Zweck. Insbesondere bleibt
der Ablehnungspfad der alten CLI bis zu einer gesonderten Ablösung erhalten.
Keine Datei wurde entfernt, aktiviert oder zum Training zugelassen.

Der [Leser](../../../scripts/ops/learning_inventory_i16_v1.py) liest die Git-Objekte
des Ausgangsstands ohne die untersuchten Programme zu importieren.
23 576 Dateien wurden nach Verweisen durchsucht, alle 10 792 Python-Dateien
syntaktisch ausgewertet. Für 3 098 Module liegen Detaildaten vor. Darunter sind
auch angrenzende Forschung, Tests und technische Nutzer ohne fachliche
Einzelempfehlung. 1 099 Dateien enthalten Suchbegriffe, darunter 342 Dokumente.
Ein Treffer in einem historischen Bericht, einer Verbotsliste oder einem
Beispiel ist kein Aufruf. Für 241 Testdateien ermittelt der Leser mögliche
Importbezüge zu den beiden Altpaketen, auch über Aliase und Reexporte. Das ist keine Testabdeckungsquote.

## Vom Eingang zum letzten erreichbaren Ziel

| Eingang und Verarbeitung | Verbraucher und tatsächliche Grenze |
|---|---|
| InfoStream erfasst Berichte, bewertet Texte und übergibt LearningSnippet an den Router. | Der Router schreibt ein Textprotokoll. Für eine Verwendung als ConfigPatch fehlt die fachliche Umwandlung. |
| [Bridge](../../../src/meta/learning_loop/bridge.py) übernimmt ein Ziel und einen skalaren Wert. | Die Manifestbrücke ergänzt ID, Status und Herkunft. Die Normalisierung allein erlaubt auch ein später verbotenes Ziel. |
| Emitter oder Demo erzeugt JSON oder JSONL. | Der [Zielprüfer](../../../src/meta/learning_loop/learning_output_v1.py) trennt Snippets und Manifeste. Im ausgewerteten Python-Bestand fehlt ein direkter Aufrufer des Emitters außerhalb der Tests. Das Demoskript ruft die Publikation selbst auf. |
| [Apply-CLI](../../../scripts/run_learning_apply_cycle.py) liest die Dateien in festgelegter Reihenfolge. Der letzte gültige Skalar je Schlüssel gewinnt in der Vorschau. | Seit 57a3de629 zählt die Vorschau geplante Werte und meldet null geschriebene. Bei vorhandenen Eingaben verweigert der normale Lauf das Schreiben. Der Hilfsschreiber löst PermissionError aus. Das alte Verzeichnis unter config mit dem Namen auto fehlt im Git-Baum. |
| Manifestprüfung und getrennt wählbarer Demo-Eingang führen zum [Vorschlagslauf](../../../scripts/run_promotion_proposal_cycle.py). | APPLIED_OFFLINE und PROMOTED liefern Kandidaten. Der [Erzeuger](../../../src/governance/promotion_loop/engine.py) setzt die Eignung auf falsch. Auch volle Konfidenz ändert das nicht. Die CLI endet ohne angenommenen Vorschlag vor der Paketausgabe. |
| [Filter und Audit](../../../src/governance/promotion_loop/safety.py) bewerten Ziel, Tags, Grenzen und Modus. | Auch eine Ablehnung kann einen Auditbeleg erzeugen. Status und erfolgreiche Quittung getrennt prüfen. Der [Paketschreiber](../../../src/governance/promotion_loop/proposal_output_v1.py) prüft Entscheidungsbindung und alle drei Ziele vor der Veröffentlichung. |
| Die CLI und eine isolierte Governance-Gegenprobe enthalten Aufrufe des alten Overlay-Schreibers. | Der Schreiber verwirft seine Argumente. Der [Lader](../../../src/core/peak_config.py) ignoriert auch den Zwangsschalter. Das Demo liest Rohwerte separat. Die zwei Aufrufstellen beweisen keine Änderung. |
| Eine explizite Basisdatei hat Vorrang vor PEAK_TRADE_CONFIG_PATH und der Standarddatei. | Eine absichtlich als Basis gewählte Datei ist ein eigener Eingang. Die begrenzte Variante liest zusätzlich die benachbarte bounded_live.toml. Sechs Aufrufstellen in Readiness, Auditexport, Sitzung und Cockpit verwenden diese Variante. |
| Ein Parametersweep verwendet PeakConfig.with_overrides. | Änderungen landen in einer tiefen Kopie. Ebenso benannte Profilmethoden anderer Klassen sind getrennt zu beurteilen. |
| [Top-N](../../../src/experiments/topn_promotion.py) sortiert Sweep-Daten und schreibt eine TOML-Kandidatenliste. | Die CLI nutzt den direkten Export. Fünf Aufrufstellen lesen Kandidaten für Walk-forward, Monte Carlo, Portfolio und Stress. Der Leser bevorzugt eine vorhandene TOML vor den Sweep-Daten. Ein abgelehnter optionaler Check entfernt die Datei nicht. Der Test ersetzt ausschließlich eine temporäre Markierung. |
| Sitzungsregistrierung schreibt beim Sitzungslauf JSON. | Sitzungsbericht und Endstatusabgleich lesen die Daten. Eine Sitzungs-ID ersetzt keine unabhängige Versuchsregistrierung. |

### Welche alten Werte wirken noch?

Die Werte stammen aus der [historischen Filterkonfiguration](../../../config/promotion_loop_config.toml)
und den Rückfallwerten im Leser. Eine empirische Kalibrierung folgt daraus nicht.

| Feld | Wert im untersuchten Stand | Wirkung |
|---|---|---|
| Hebel | 1 bis 2, Schritt höchstens 0,25 | Sicherheitsvermerk für passende numerische Kandidaten. Der zusätzliche Grenzwert 3 im Motor wird erst nach der Eignungsprüfung erreicht. |
| Trigger-Verzögerung | 3 bis 15, Schritt höchstens 2 | Der Filter vergleicht Zahlen. Eine Zeiteinheit wird dort nicht umgerechnet. |
| Makrogewicht | 0 bis 0,8, Schritt höchstens 0,1 | Tagbezogene Schranke. Schrittvergleich nur bei numerischem Ausgangswert. |
| Konfidenz | 0,80 | Fehlende oder kleinere Konfidenz erzeugt im Modus bounded_auto einen Einwand. Der Wert verleiht keine Eignung. |
| Autoanwendungen pro Tag | 3 | Vom untersuchten SafetyConfig-Lader nicht übernommen. Kein wirksames Tageslimit dieses Pfads. |
| Whitelist | Hebel, Trigger-Verzögerung, Makrogewicht | Nicht vom SafetyConfig-Lader übernommen. Die Zielprüfung des Manifests weist alle drei konkreten Ziele sowie risk.stop_loss ab. |
| Sperrlisten und globaler Schalter | Ziele, Tags, global_promotion_lock | Die Sperrlisten erzeugen Einwände. Die globale Sperre setzt den automatischen CLI-Modus auf manuell zurück. |
| Modus, Ausgabe, Overlay, Monitoring | Abschnitt promotion_loop und Monitoring | Die CLI führt eigene Argumente und Defaults. Der SafetyConfig-Lader übernimmt den Auditpfad, aber keine Benachrichtigungseinstellungen. |

Der gesonderte [Lernflächenvertrag](../../../config/learning_surfaces.toml)
benennt erlaubte Forschungsfelder je Schicht. Die Erlaubnis zur Untersuchung
eines Felds erteilt kein Recht zur Konfigurationsänderung.

## Prüfung der Schreibziele

Die fünf Aufrufer von stage_evidence publizieren Bindungen für Manifest,
Backtest, Experiment, VaR und Vergleichscheckpoint. Der Helfer schützt das
Zielverzeichnis vor Ersetzung. Vier Herkunftsproduzenten und das
Kandidatenmanifest nutzen die getrennten Lineage-Ziele. Diese Pfade sind
von den folgenden 41 direkten Verzeichniswechseln zu unterscheiden.

Bei allen 41 steht die lokale Zielprüfung vor staging.replace im jeweiligen
Produzenten. Im isolierten Test lagen ein neues Belegverzeichnis, ein
Verzeichnis unter der simulierten Konfiguration und ein Elternverzeichnis
des simulierten Schalterzustands vor. Nur die unabhängige Sperre für
temporäre Wurzeln wurde für die Probe ausgeblendet. Alle 41 akzeptierten
das Kontrollziel. Sechs blockierten beide reservierten Ziele. Dazu gehören
Adapterübergabe, Lease, Ablaufplan, Canary-Bereitschaft, Vorhandelsprüfung
und Schalterzugriff. 35 akzeptierten beide Ziele in der Vorprüfung.

Von diesen 35 leiten zwei das Ziel aus Ausgabewurzel und Vergleichs-ID ab,
33 verwenden das Ziel final_dir. Zu prüfen bleiben die Erreichbarkeit vom
Aufrufer, die tatsächlich erzeugten Kinddateien und ihre späteren Leser.
Die Probe ruft ausschließlich den Validator auf. Sie belegt weder das
Überschreiben einer vorhandenen Konfiguration noch einen Schalterwechsel.
Die Einzelergebnisse sind über das Register und das Feld writers auffindbar.

## Rückführung im heutigen System

1. **Lernweg A** erhält die Slotbelege mit ihrer Rolle. DDO erhält den
   Entscheidungsbezug, die spätere Messung und deren Herkunft. Die technische
   Ablehnung vor einem Paper-Start aus #7726 bleibt eine Prozessbeobachtung.
   Die Zulassung ruft supplement auf. Daraus entsteht kein Fill.
2. **Lernweg B** behält den Originalfall mit seinen Kosten. Ein nachträglicher
   Vergleich darf das damalige Wissen und die ursprüngliche Buchung nicht ändern.
   Die Ablehnungsnachverfolgung ruft study und evaluate getrennt auf.
3. **Schleife A** trennt Marktkontext, eingefrorene Prognose, verfügbare
   Zielbeobachtung und Kalibrierung. Der OLS-Speicheradapter wählt abgeschlossene
   Jobs. Training und Folgeprognose liegen in [diesem Modellmodul](../../../src/learning/market_intelligence_forecast_calibration_offline_stack_v1/market_ols_next_forecast_v1.py).
   Die Shadow-Verarbeitung enthält Aufrufe beider Funktionen. Eine günstigere
   Nettoentscheidung ist damit nicht bewiesen.
4. **Schleifen B und C** geben Hinweise an die Optimierung beziehungsweise
   die Untersuchung der Lerngrundlage. Bayesian und Muster bleiben
   Vergleichsvarianten. Fehlversuche dürfen eine erneute Frage begründen,
   ohne das Ergebnis zum Trainingsziel zu erklären.
5. Die [I12-Studie](DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1.md) behandelt die
   Gegenposition. Der Aufruf von begin ist nur in Tests belegt. Der
   Wiederaufnahmepfad liest review. Keine neue registrierte Messung und keine
   Ablösung des Gewinnschutzes durch dieses Inventar.

## Wiederholung und Grenzen

```sh
./scripts/pt -B -m scripts.ops.learning_inventory_i16_v1
./scripts/pt -B -m scripts.ops.learning_inventory_i16_v1 --json
./scripts/pt -B -m pytest -q -p no:cacheprovider tests/ops/test_learning_inventory_i16_v1.py
```

Der vollständige Bericht benötigt das lokale Git-Objekt des Ausgangsstands.
SHA-256 der JSON-Ausgabe einschließlich Zeilenende mit CPython 3.11.14
`754f9166786210c3cf60b0c79728be18dc16f38cffd32bd325a1cc9ff4a89671`.
Pro Pfad enthält components Definitionen, Imports, eingehende Aufrufe mit
Aufrufer, Funktion, Zeile und Zielsymbol, lokale Aufrufe, CLI-Optionen und
mögliche Ein- und Ausgaben. references führt Texttreffer mit Zeilen getrennt.
Das Register bindet jede Empfehlung an den Git-Blob. Der Leser verwirft eine
geänderte Zuordnung oder einen unvollständigen Kernbestand.

Die Analyse verfolgt direkte Namen, Importaliase, einfache Zuweisungen und
Reexporte. Mehrdeutige Bindungen können zusätzliche Kandidaten erzeugen.
Dynamische Auflösung, Methoden über Objektinstanzen, externe Hosts, nicht
versionierte Artefakte und entfernte historische Varianten sind damit nicht
vollständig erfasst. Die Einordnung von Bausteinfamilien ist keine
Einzelabnahme aller Funktionen oder Zahlen darin. Die historischen
[I15-Urteile](DOUBLE_PLAY_ACCEPTANCE_I15_V1.md) zu 1679 und 1681 bleiben
unverändert. Die unabhängige Zweitprüfung und die Prüfung der offenen
Schreibgrenzen stehen aus.
