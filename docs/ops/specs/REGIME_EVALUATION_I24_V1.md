---
docs_token: DOCS_TOKEN_REGIME_EVALUATION_I24_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I24 · Bewertung nach Marktphase

Stand 18.12.2026 auf [I23](REALITY_GAP_I23_V1.md), Basis `db6c3e594`.

Die 4 272 Paper-Entscheidungen lassen sich anhand des vor der Entscheidung
bekannten Marktzustands und der mechanischen Richtung in sieben Gruppen
trennen. Bei 57 Ausstiegen änderte das Wegnehmen des Invalidierungssignals
die Entscheidung zu Halten. Die Forschungsfrage zur Wiederholung von
Fehlern lieferte in allen 57 Folgesuchen zu wenig Belege. Die jeweils
dritte Messung blieb `unstratified`. Eine Verbesserung der Auswahl durch
Marktphasen ist hier offen.

## Original und Geltungsbereich

[Master § 13](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
verlangt zeitgerechte Marktinformationen und eine Zuordnung entlang der
Handelsentscheidung. Im lokalen Git stimmt der Quelltext aus
`4fa4086ba6a96b0cec18d8171da70b1d1d8099d9` vom 18.08.2026, PR #5935,
mit der [historischen Prüfsumme](../evidence/architecture_reconstruction_alignment_v1_2026_11_04/historical_code/SL08.history.json.txt)
überein. Der [ursprüngliche SL08-Vertrag](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/SL08-CANONICAL_REGIME_AWARE_EVALUATION_V1.original.txt)
übernimmt Messwerte und Qualitätsurteile vom Aufrufer. Eine einzelne
Qualitätszeile enthält keine eigene Entscheidungskennung. Für Aussagen über
ein bestimmtes Ereignis ist deshalb die Bindung an dessen Quelle erforderlich.

| Git-Stand | Nachvollzogener Beitrag |
|---|---|
| `d2e2b1fae`, `dc759c8e6`, `66bae22f7` | ETH-Entscheidung, quittierter Eingang bei fehlenden Beobachtungen und dokumentierte Trennung der Taxonomien |
| `e2d55ed11`, `8c3bd26aa` | Nanosekundengrenze für die Klassifikation und gesonderte kurzfristige Richtungsvorhersage |
| `aee975c90`, `ef2ef2868` | Folgesuche mit vorheriger Markpreisreferenz und separate Beobachtung zum ETH-Fensterstart |
| `866f21c5f` | Paper-Zustand, Ausstiegsursache, wirtschaftliche Kontrolle und Schutzbeleg |

## Zehn Familien und acht Messgrößen

Der [SL08-Auswerter](../../../src/experiments/canonical_regime_aware_evaluation_v1.py)
verlangt jede Familie mindestens einmal. Eine Kombination aus Familie und
Label darf jeweils nur einmal vorkommen.

| Familie | Aussage und zulässige Bezeichnung |
|---|---|
| TREND_RANGE | Trend oder Seitwärtsphase, `trend` oder `range` |
| VOLATILITY | Volatilität, `high` oder `low` |
| BULL_BEAR | Marktrichtung, `bull` oder `bear` |
| LIQUIDITY_STATE | explizit belegte Liquiditätsklasse |
| SPREAD_REGIME | Klasse der Geld-Brief-Spanne |
| FUNDING_REGIME | Klasse der Finanzierungskosten |
| CRASH_STATE | explizite Crash-Zuordnung |
| RISK_ON_OFF | Risikoumfeld, `risk-on` oder `risk-off` |
| VOLATILITY_CLUSTERING | zeitliche Häufung von Volatilität |
| VENUE_MICROSTRUCTURE_STATE | Mikrostruktur des betreffenden Handelsplatzes |

Verlangt werden Rendite, Sharpe, Drawdown, Turnover, Gebührenlast,
Slippage, Fehlerquote im Intervall von 0 bis 1 und eine positive ganze
Stichprobengröße. Die ersten sechs Werte müssen endlich sein. Bezugsgröße,
Vorzeichen und Messhorizont müssen aus den Messbelegen hervorgehen.
Weder ein einzelner Wechsel noch ein fehlender Kostenwert liefert einen
Ersatz für die Strategiemessung. Die Zuordnung zur Laufzeit erfordert
vollständige explizite Regeln oder eine dokumentierte Trennung.

Beim Erstellen und Lesen gelten dieselben inhaltlichen Prüfungen.
Das Marktlabel muss spätestens zur Entscheidung vorliegen. Eine spätere
Bewertung darf erst ab ihrer Verfügbarkeit in einen Bericht eingehen.
Auf I23 wurden ein um eine Nanosekunde verfrühter Bericht, der 31. Februar,
ein nachträglich widersprüchliches Richtungsurteil, fremde Zusatzangaben
und ein ungültiges Mapping nach erneuter Versiegelung akzeptiert. I24
rekonstruiert den vollständigen Inhalt einschließlich der Reihenfolge,
Identitätsbezüge und Rechte. Alte, davon abweichende Pakete können bei
der Prüfung scheitern. Es fand keine Umschreibung statt.

## Entscheidung und kausale Zuordnung

Der [Eingang im Core](../../../src/experiments/scheduled_core_learning_v1.py)
verknüpft die ursprüngliche Entscheidung mit SL02, den Quellbelegen und
dem späteren Ergebnis. Bei erneuter Prüfung werden der Umfang der
Quittung und das unabhängige Shadow-Fenster erneut kontrolliert.

| Stufe | Geprüfte Aussage |
|---|---|
| Marktumfeld | Kontext oder Referenz und vorheriger Kenntnisstand |
| Bull/Bear | eindeutig bestätigte Seite derselben Handelsepoche, gegebenenfalls spätere unabhängige Richtung |
| Zustandswechsel | vorherige Seite, Referenz, Gegenbewegung und Schwelle |
| Survival | verfügbarer Beleg zur Überlebensprüfung, bei den mechanischen Schritten keine Neuberechnung |
| Suitability | Eignungsbeleg, getrennt von der Forschungsphase |
| Double Play | bestehende Position, Bestätigung und Zusammensetzung der Entscheidung |
| Einstieg, Position, Ausstieg | Episode, Invalidierung, Kontrollentscheidung und bestätigte Buchung |
| Wirtschaftliches Ergebnis | Vergleich Schließen gegen Halten sowie separate Beiträge von Gegenposition und Kosten |

Die [Paper-Auswertung](../../../src/experiments/double_play_regime_v1.py)
vergleicht Empfang und Entscheidungszeit ohne Abschneiden der letzten
Nachkommastellen. Der Wechsel setzt eine Gegenbewegung mindestens in Höhe
der Distanz aus Markpreis und relativer Volatilität voraus. Das
Invalidierungssignal belegt die Ursache des Ausstiegs. Ob die Gegenposition
sinnvoll und der Zeitpunkt optimal waren, erfordert eigene Kontrollen.
Zu den 57 ursprünglichen Eröffnungen blieben alle 456 Stufenzuordnungen
`NOT_ATTRIBUTABLE`. Ein unabhängiger Nachweis für die Richtigkeit des
Schutzschalters fehlt ebenfalls.

Bei Shadow ist die Richtungsreferenz der logarithmische Markpreisreturn
über die zwei festgelegten Stundenkerzen. Ein unveränderter Preis liefert
kein Richtungsurteil. Der [ETH-Sekundenpfad](../../../src/experiments/eth_mark_second_forecast_v1.py)
prüft separat zwei gleichgerichtete Preisänderungen aus drei frischen
Markereignissen. Die Prognose muss vor Zielereignis und Zielempfang
gespeichert sein. Es gilt der erste Zielwert nach einer Sekunde mit
höchstens 500 Millisekunden Verspätung. Das Ergebnis muss beim Speichern
des Versuchs bekannt sein. Eine korrekte Richtung allein belegt weder
Timing noch Strategieertrag. Die [frühere ETH-Untersuchung](../evidence/eth_sl08_directional_evidence_2026_12_08/README.md)
erklärt die getrennte Rolle der projizierten Signalstärke.

## Von SL03 über Meta zur nächsten Suche

[Meta](../../../src/experiments/canonical_meta_learning_v1.py) zählt
Fehlereinträge nach Marktphase und Fehlerklasse. Vor I24 standen im
Befund auch unbeteiligte Versuche der Vergleichsgruppe. Jetzt bleiben
die Gruppe als Vergleichsbasis, die Zahl der Vorkommnisse und die
eindeutigen beitragenden Versuche getrennt. Mehrere Fehlerklassen können
denselben Untersuchungsauftrag erzeugen. Der
[Verbraucher](../../../src/experiments/high_vol_research_followup_v1.py)
prüft den Meta-Beleg, die Zugehörigkeit zur Gruppe, den Mindestumfang
und verlangt genau einen passenden wiederkehrenden SL07-Befund.

Die unabhängige ETH-Referenz benötigt 21 abgeschlossene Minutenwerte für
20 logarithmische Änderungen. Die Stichprobenstandardabweichung wird mit
der Wurzel aus 525 600 multipliziert. Die vorhandene
[Regel](../../../src/analytics/regimes.py) verlangt für hohe Volatilität
mehr als 0,60. Der letzte Schluss darf am Start höchstens eine Minute alt
sein. Fehlende Zeitwerte, doppelte Schlüssel, falsche Instrumente und
verspätete Antworten dürfen keinen positiven Startbeleg ergeben.
Die [Öffnungsbeobachtung](../../../src/experiments/eth_mark_opening_reference_v1.py)
bleibt auf den Zeitpunkt begrenzt.

Im kontrollierten Test mit drei Versuchen und synthetischen Marktdaten
hielt eine flache Folge die Suche an. Die hochvolatile Folge öffnete die
vorgesehene MA-Suche mit schnellem Fenster 10 und langsamen Fenstern 60
oder 90. Die [Wiederaufnahme](../../../src/experiments/canonical_research_prepared_execution_v1.py)
vergleicht den gespeicherten Plan erneut mit Vorschlag, Messzeit, Quelle,
Kandidat und SL02-Artefakt. Entfernen und Austauschen des Belegs brachen
die Wiederverwendung ab. Der Test erteilt keine Betriebsrechte.

## Nachrechnung des Archivs

Der [I24-Prüfer](../../../scripts/ops/verify_regime_evaluation_i24_v1.py)
liest das vorhandene Prüfarchiv und die ursprünglichen lokalen Pakete mit
`./scripts/pt -B -m scripts.ops.verify_regime_evaluation_i24_v1 "$ARCHIV"`.
Er prüft die Inhalte von [Schritt 19](DOUBLE_PLAY_REGIME_V1.md) einschließlich
aller Einzelentscheidungen. Die beiden geänderten Quellprüfsummen für
Analyse und Vertrag werden separat ausgewiesen. Der historische
Gesamtvergleich band auch diese Dateien und wurde vor der Änderung
auf I23 bestätigt. Er ist auf I24 nicht bytegleich reproduzierbar.

| Instrument | Markt | Seite vorher | Entscheidungen | Wechsel | Schließen gegen Halten auswertbar |
|---|---|---|---:|---:|---:|
| UP | trending | bear | 196 | 5 | 60 |
| UP | trending | bull | 45 | 5 | 16 |
| BTW | ranging | bear | 88 | 1 | 87 |
| BTW | ranging | bull | 29 | 3 | 26 |
| BTW | trending | bear | 2 004 | 23 | 1 812 |
| BTW | trending | bull | 1 814 | 20 | 1 688 |
| BTW | volatile | bear | 96 | 0 | 86 |

3 775 zeitgerechte Kontrollfenster, 497 offen. Die Währungen bleiben
getrennt. Die 57 Wechsel werden über Sitzung, Episode, Eröffnung,
Schlussentscheidung, Kernbeleg, Meta-Frage und dritte Messung geprüft.
Zehn Fälle stammen aus dem regulären Ablauf, 42 aus der historischen
Wiederherstellung und fünf enthalten einen nachträglichen Kernbeleg,
der in der damaligen Kette fehlte. Bei 55 Eröffnungen fehlte eine
eindeutige Bestätigung, bei zwei das unabhängige Markpreisfenster.
In allen 57 Fällen fehlt die vollständige Messung der zehn
Forschungsfamilien. Es wurden keine späteren Klassen ergänzt.

| Inhalt | SHA-256 |
|---|---|
| Archiv Schritt 19 | `a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca` |
| Neuberechnung Schritt 19 | `9ee6f027f6952f7d2786a0ff76617b82d06159e761b1708637a7c04afe30e3e4` |
| I24 einschließlich Folgesuche | `5eccbbc96ddb57585ea5b78a7b12c68949f6f608625d5a0c93183edd3166b5d2` |

## Prüfung und Grenzen

Die [84 I24-Tests](../../../tests/experiments/test_regime_evaluation_i24_v1.py),
120 benachbarte Vertragstests, 37 Tests der geplanten Lernabläufe und
48 Tests zu Wiederaufnahme und angrenzenden Pfaden bestanden. Unter den
1 167 übrigen Prüfungen sind die 29 bereits bei I23 offenen Fälle
enthalten. 28 betreffen den Ausschluss von Testbelegen aus dem Lernen,
einer die akzeptierte Master-V2-Quelle für `durable_state_v1.py`.
Der Test mit zwei aufeinanderfolgenden Datenlieferungen verlangt einen
sauberen Commit und wird deshalb am lokalen Commit separat geprüft.
Der Schutzvergleich gegen I23 markiert acht Module und das Lernmanifest.

Für den ersten geschlossenen Kreis folgen I25 Portfolio und I26
automatisierter Offline-Ablauf. Ein unabhängiger Wirksamkeitsnachweis,
neue Marktbeobachtungen und die Freigabe zur Übernahme in den Betrieb
sind durch I24 nicht gegeben.
