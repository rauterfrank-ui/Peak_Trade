---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PORTFOLIO_EFFECT_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 38 · Gesamtwirkung und Einzelbeitrag

Der [Archivleser](../../../scripts/ops/prepare_double_play_portfolio_effect_v1.py) prüft
die Dateihashes der Schritte 19, 20, 25–27, 29, 36 und 37, fünf Shadow-Ledger
und drei Paper-Fenster samt Abschluss. Reproduktion mit
`./scripts/pt -B -m scripts.ops.prepare_double_play_portfolio_effect_v1 "$A" 1797474978`
im Entwicklungscheckout. A bezeichnet das lokale Prüfarchiv, die Unixzeit den
festgehaltenen Prüfzeitpunkt nach den Jobenden. Keine neue Sitzung.

## Vom Einzelwert zur Aussage

- 14.–16. Dezember 2026 UTC, die drei belegten Laufgruppen aus 29 mit je vier Jobs.
  Je Gruppe bilden 1, 2, 4 und 5 sechs ungeordnete Paare. Von 18 Paaren
  haben acht überlappende Fenster, vier überlappende Spannen vom ersten bis
  letzten Messpunkt. Fehlendes Fenster bleibt unbekannt. Spannen können Lücken
  enthalten. Bei Shadow endet das Fenster spätestens mit dem Abbruch.
- 4 272 Paper- und 4 363 Shadow-Messungen. Ein gemeinsamer Mark-Zeitpunkt
  bei Paper 5 und Shadow 4, fünf bei Shadow 1 und 4. Kein gleicher
  Kenntniszeitpunkt. Keine Interpolation, keine Addition von Kontoständen.
- Drei Paper-Fenster erreichten ihre 7 200 Sekunden. DATA blieb bei 890
  Karten mit ausstehender Liquidität ohne Fill. Zwei weitere Jobs blockiert,
  einer vor Start abgewiesen. Die zwei belegten Positionen blieben offen.
  Die letzten Änderungen enthalten schwebende Ergebnisse. Ein Fensterende
  belegt keinen Ausstieg.
- Shadow hatte einen Vorstartausfall und fünf Abbrüche mit 2, 0, 685, 2 130
  und 1 546 Zeilen. Laufende Gebühren aus 36 eindeutigen simulierten Fills
  je Sitzung gegen den kumulierten Stand geprüft. Startkapital aus den
  jeweiligen Simulationsparametern (100 000) plus realisiertes und offenes
  Ergebnis abzüglich Gebühren ergibt die Snapshot-Equity bei beobachtetem
  Funding null. Leeres Ledger ohne Ergebnisschätzung. Kein gemeinsamer Pool.

### Paper, jeweils in der Kurswährung

| Größe | UP in USDT | BTW in USD |
| --- | ---: | ---: |
| Start aus jeweils 25 USDC | 25,0304 | 25 |
| Umrechnungsfaktor bei Start | 1,001216 | 1 |
| Erstbuchung plus Wechsel | 1 + 10 | 1 + 47 |
| Blockierte Wechselversuche | 209 | 0 |
| Umsatz | 485,5530 | 1981,3652 |
| Gebühren | 0,24277650 | 0,99068260 |
| Ausführung gegenüber Mark | 0,58 | 1,0897 |
| Höchste beobachtete Bindung | 2,4512 | 1,21072 |
| Kleinster Verlustspielraum bei Wechsel | 22,77911505 | 22,14926627 |
| Größter Anteil an der Buchseite, gerundet | 0,206576 % | 0,418848 % |
| Letzte Änderung seit Start | −1,8897765 | −1,3000826 |
| Schlechtester Messschritt | −0,47214 | −0,2292 |
| Größter beobachteter Rückgang, gerundet | 9,139073 % | 9,820059 % |

Die [Kapitalrechnung aus 20](../../../src/experiments/double_play_portfolio_v1.py)
prüft Reserve und Ersatz je Fill und die verfügbare Buchseite. Die Grenze
125 USDC belegt keine gemeinsame Reservierung. Ausführung gegenüber Mark ist
die Summe aus vorzeichenbehafteter Mengenänderung mal Kontraktgröße mal
(Fillpreis minus Mark). Die Fillpreise enthalten diesen Effekt bereits.
Je Messpunkt gilt Start plus gebuchtes Brutto minus Gebühren plus Funding
plus offene Menge mal Kontraktgröße mal (Mark minus Einstieg).
Der Punkt vor dem Wechsel gehört zur alten Position. Rückgang ist der
Abstand zum bis dahin höchsten Kontowert einschließlich Start geteilt durch
dieses Hoch. UP hat 241 Trendpunkte, BTW 3 818 Trend-, 117 Seitwärts-
und 96 volatile Punkte. Phasengruppen behalten das bisherige Sitzungshoch.
Diese Stichproben begrenzen keine Verluste zwischen Messpunkten.

## Vergleichsvertrag und Grenze

Die [Auswertung](../../../src/experiments/double_play_portfolio_effect_v1.py)
verlangt vorab gebundene Einzelnachweise, Hypothese, Profil, Parameter,
Grenzen, Versuchsanzahl und vollständige Pläne. Die aufrufende Stelle muss
die erwarteten Hashes und die Herkunft der unabhängigen Belege authentifizieren.
Verschiedene Beleg-IDs allein beweisen keine statistische Unabhängigkeit.
Mindestens zwei vorab bezeichnete Phasen mit getrennten Zeiträumen,
Daten und Belegen. Jede vollständige Sitzung misst genau zwei Komponenten
zusammen und jede einzeln bei gleicher Kapitalbasis, Währung, Raster und
Buchseite. Frei werdendes Kapital bleibt ungenutzt. Arm a lässt a weg.
Beitrag von a ist das Netto beider minus Netto ohne a. Ebenso wird der
zusätzliche maximale Rückgang getrennt ausgewiesen.

Je Intervall und Komponente muss Mark-Brutto minus Gebühren, signiertem
Ausführungsaufwand und gezahltem Funding die Nettoänderung erklären.
Am Ende sind Abgleich und Freigabe der Bindung erforderlich. Konzentration
folgt aus maximalem Startgewicht und inverser Summe quadrierter Gewichte.
Die gemeinsame Nachfrage mindert die Tiefe je Ressource. Negative Resttiefe,
freies Kapital oder Risikobudget unter null sowie Randparameter sperren den
Vergleich. Alle Versuche bleiben sichtbar. Kein Siegerentscheid oder
Signifikanzanspruch. [Tests](../../../tests/ops/test_double_play_portfolio_effect_v1.py)
verwenden künstliche Werte ausschließlich zur Prüfung dieser Regeln.

Historisch fehlen gemeinsame Zuteilung, synchrone Bewertung, gemeinsame
Reservierungen und unabhängige Referenz. Null registrierte Paare. 26/27
belegen die Prüffunktion bei wirtschaftlicher Sperre. UP fehlt ein gemeinsames
Ende. Bei BTW erklären 0,91358065 gesparte Gebühren und −0,3535 vor Gebühren
die Differenz +0,56008065 USD. Das ist ein Einzelvergleich. Auch 37 liefert
keinen unabhängigen Test. Daher bleibt die GVEF-Aussage wirtschaftlich
gesperrt. Schritt 21 quittiert die Lücke, Portfolio- und Suchentscheidung
lokal mit Wiederholungsprüfung. Keine dauerhafte Meta-Schreiboperation,
kein Training, keine Betriebsfreigabe. SL12 entfällt mangels vergleichbarer
Basis und gesondertem Auftrag. Erst mit vollständigen gemeinsamen Daten
wäre ein Vergleich gegen einfache Suche bei gleichem Budget aussagekräftig.
