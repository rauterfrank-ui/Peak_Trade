---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PORTFOLIO_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 20 · Einzelwirkung und gemeinsame Kapitallast

**Archivstand 16.12.2026 · Gemeinsame Bewertung wartet.**
Der [Leser](../../../scripts/ops/prepare_double_play_portfolio_v1.py)
reproduziert [Schritt 19](DOUBLE_PLAY_REGIME_V1.md). Er verbindet die
4 272 Entscheidungen mit 59 Kapitalereignissen aus zwei Paper-Konten.
Beide registrierten bei der Eröffnung ausschließlich strat-momentum-v1.
Das ist keine erneute Strategieauswahl bei den mechanischen Folgeschritten.
Die Konten belegen weder konkurrierende Strategien noch eine geteilte Kasse.

| Merkmal | UP · USDT | BTW · USD |
| --- | ---: | ---: |
| Beginn UTC | 16.12. 01:18:05 | 15.12. 16:38:58 |
| Letzte Beobachtung UTC | 16.12. 02:48:52 | 15.12. 18:38:32 |
| Entscheidungen | 241 | 4 031 |
| Eröffnung und Ersetzungen | 1 + 10 | 1 + 47 |
| Anfangskapital | 25,0304 | 25 |
| Höchste beobachtete Margin | 2,45120 | 1,210720 |
| Höchster beobachteter Anteil am Eigenkapital | 9,7977 % | 4,8927 % |
| Größter beobachteter Rückgang | 9,1391 % | 9,8201 % |
| Letzte Bewertung abzüglich Anfangskapital | −1,8897765 | −1,3000826 |
| Kleinster Rest des Nominalbudgets bei Wechseln | 0,48486733 | 0,98089792 |
| Kleinster verbleibender Verlustspielraum bei Wechseln | 22,77911505 | 22,14926627 |
| Höchster beanspruchter Anteil der jeweiligen Buchseite | 0,2066 % | 0,4188 % |

Gerundete Anzeige. Beide Endpositionen sind offen. Die letzte Bewertung
enthält den offenen Markterfolg. Es gibt keine gemeinsame Beobachtungszeit.
Die Daten zeigen weder einen endgültigen Veräußerungserlös noch den
Zeitpunkt einer späteren Freigabe. Zwischen den Marken fehlen Beobachtungen.

## Werte und kausale Kette

1. Der externe Digest aus 19 bindet Originaleröffnung, Archiv, Profile,
   Zuordnung und Messreihe. Der Leser prüft Profil und Eröffnungsplan
   anhand der zugehörigen Prüfwerte. Die 25 USDC je Eröffnung ergeben
   mit den damaligen Umrechnungskursen 1,001216 beziehungsweise 1 die
   beiden Anfangsbeträge. Jeder spätere Wechsel behält seinen eigenen
   Kurs und Quelldigest. Die historisch erfassten Kurse begründen keine
   zeitgleiche Umrechnung der gesamten Konten.
2. Budgetrevision 5 dokumentiert 25 USDC je Einstieg und Slot sowie
   125 USDC als Gesamtgrenze. Ein Limit belegt keine tatsächlich geteilte
   Reserve. Die [Margin-Beobachtung](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_margin_event_v1.py)
   aus Revision `2b4089966` hat keine operative Wirkung. RESERVE beginnt
   bei null. REPLACE ersetzt den Vorgänger anhand von Ereigniskennung,
   Sequenz und vorheriger Bindung. Buchung, Entscheidung, Sitzung,
   Kontrakt, Fill und Kontoprüfsumme müssen übereinstimmen.
3. Der Betrag ist die absolute Zielmenge mal Kontraktgröße mal Mark
   beim Fill mal anfänglichem Marginsatz. UP verwendet 10 und 0,1,
   BTW 1 und 0,05 aus dem jeweiligen Kontraktprofil. Beispiel UP
   mit 32 mal 10 mal 0,0766 mal 0,1 ergibt 2,4512 USDT. Die spätere
   Umkehr bewegt 63 Kontrakte, hinterlässt aber 31. Gebunden bleiben
   2,3622 USDT. Das Konto weist 22,7269245 USDT frei aus.
4. Eigenkapital beim Fill ergibt sich aus Start, realisiertem Brutto,
   offener Bewertung, Gebühren und Funding mit jeweiligem Vorzeichen.
   Pro Folgeentscheidung zählt die zuletzt belegte Bindung geteilt
   durch das damals bewertete Eigenkapital. Der rechnerische Rest ist
   keine bestätigte Verfügbarkeit beim Handelsplatz. Das Hoch und der
   Rückgang verwenden nur den bis dahin bekannten Verlauf aus 19.
5. Die frühere Ausstiegsreserve deckt die zulässige Slippage und Gebühr
   für die alte Seite. Sie mindert das verfügbare Budget vor der Planung.
   Die endgültige Prüfung berücksichtigt die Nettobuchung, den späteren
   Schluss und die Funding-Vorsorge einmal. Das Nominalbudget berücksichtigt
   den höheren Wert aus Mark und Ausführung. Beim Verlustlimit vermindern
   bisherige Verluste den Rahmen. Die Gegenbewegungsdistanz mal Zielmenge
   und Kontraktgröße sowie die Kostensumme mindern ihn weiter.
6. [Liquiditätsprüfung](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_market_liquidity_v1.py)
   mit historischen Grenzen aus 08. Der gewichtete Buchpreis wird zur
   Zulassung beim Kauf auf den nächsten Tick aufgerundet und beim
   Verkauf abgerundet. Tick jeweils 0,0001. Die gebuchte Ausführung
   behält den ursprünglichen Preis. Die beanspruchte Menge muss auf
   beiden Seiten verfügbar sein. Der Beteiligungsanteil verwendet den
   höheren Wert aus Prüfpreis und Mark bezogen auf den durchschnittlichen
   Tagesumsatz der 30 abgeschlossenen Tage. Die archivierten Grenzen
   0,1 für diesen Anteil, 25 Basispunkte Spread und 50 Basispunkte
   Slippage dienen allein der Reproduktion. Die 209 abgewiesenen Versuche
   aus 19 begründen keine zusätzliche Buchung.

## Getrennter Vergleich im Portfolio

Der historische Master § 14 und der
[SL09-Vertrag](CANONICAL_PORTFOLIO_LEARNING_V1.md) unterscheiden
Strategiegüte und Portfoliowirkung. Für die Archive fehlen gemeinsame
Zuteilung, synchronisierte Bewertung, gemeinsame Reservierungen und
unabhängiger Vergleich. Der Bericht hält die Summe ausdrücklich leer.
Eine kanonische Bewertung erfordert zusätzlich belegte Kennzahlen,
kompatible Kandidaten und eine vorab definierte Bewertungsrichtlinie.
Es werden keine Schwellen oder Qualitätswerte ergänzt.

Die [Vergleichsfunktion](../../../src/experiments/double_play_portfolio_v1.py)
für gesondert authentifizierte Daten ist im Archivlauf inaktiv. Die
[Tests](../../../tests/ops/test_double_play_portfolio_v1.py) verwenden
kontrollierte Beispiele. Voraussetzung sind extern gebundene Plan- und
Messbelege, eine Währung, ein gemeinsamer Kapitalbestand, ein lückenloses
Zeitgitter und feste Zuteilungen. Alle Varianten sehen dieselben
Marktstände. Je Kontrollpfad entfällt genau ein Mitglied. Sein Kapital
bleibt ungenutzt. Vergleichsreihen müssen separat gemessen vorliegen.
Ein Digest alleine belegt keine Unabhängigkeit.

Je Zeitpunkt werden kumulierter Nettoerfolg, Reservierungen, freie Mittel,
Verlustspielraum und verbleibende Buchmenge je gemeinsam beanspruchter
Ressource abgeglichen. Negative Restwerte zeigen Konkurrenz. Der Umsatz
ist ein Betrag je Intervall. Kovarianz und Korrelation verwenden die
Änderungen des Nettoerfolgs relativ zur festen Einzelzuteilung, ohne
Annualisierung. Bei konstanter Reihe fehlt die Korrelation. Die effektive
Mitgliederzahl ist der Kehrwert der Summe quadrierter Kapitalanteile.

Der zusätzliche Ergebnisbeitrag und die Änderung des maximalen Rückgangs
sind jeweils Vollportfolio minus Kontrollpfad. Im künstlichen Test
verbessert ein Mitglied das Ergebnis um fünf Einheiten und erhöht den
Rückgang um neun Prozentpunkte. Das Beispiel prüft die Rechnung.
Kein Training, keine Kapitalverschiebung und keine Handelsfreigabe.

## Wiederholung

Im Entwicklungsstand mit der Shellvariablen `A` für das lokale Prüfarchiv
und den vorhandenen Originalprofilen ausführen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_portfolio_v1 "$A"/Schritt-06-Pruefbelege*.json "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-13-Einzel*.gz "$A/Schritt-18-Abweichungsbelege-2026-12-16.json.gz" --trusted-gaps bad5c5b705936e6a78788b75df5c42435f0b0cc51cb5472355dcb5faf207167f --regime "$A/Schritt-19-Regime-und-Entscheidungen-2026-12-16.json.gz" --trusted-regime a47040262d3ae9d17badd788403a63f2d3880a3689fd53e0494da38aeacc80ca \
  --verify "$A/Schritt-20-Kapital-und-Portfolio-2026-12-16.json.gz" \
  --trusted-portfolio c68d21ebd68dfc1db45082f95b1e46f1794bfe436bb60a3e6ca02537192bb475
```
