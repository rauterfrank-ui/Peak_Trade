---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_SCOPE_PROBE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 31 · Dynamic Scope und Eröffnung einzeln prüfen

## Auftrag und Belastbarkeit

Die Analyse vom 17.12.2026 auf Merge 4394c856e hält bei jeder Gegenprobe
die belegte Vorgeschichte fest. Eine geänderte Entscheidung beendet den
gemeinsamen Verlauf dieser Probe. Jede weitere Zeile beginnt erneut am
damaligen Original. Die späteren Originalfüllungen gelten ausschließlich
für die damalige Wahl. Der [Leser](../../../scripts/ops/prepare_double_play_scope_probe_v1.py)
bindet über den externen Inhaltsdigest aus [30](DOUBLE_PLAY_FULL_CYCLE_V1.md)
die Archive aus 13, 09, 08, 07 und 06 ein. Originalkarten, Markdaten und
Bücher müssen lokal vorliegen. JSON erscheint auf stdout.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_scope_probe_v1 "$ARCHIV" \
  --trusted-cycle 64fc1411a0ce5bb9d8a3438bc6801eb84530721d792fbad8b44f4bb34b5e45b0
```

Der [Versuch](../../../src/experiments/double_play_scope_probe_v1.py)
arbeitet mit typisierten Eingaben der damaligen Karten. Der heutige Replay
muss die damalige Entscheidung vor jedem Eingriff reproduzieren. Je Auftrag
wird ein Wert geändert. Folgegrößen und Prüfsummen werden neu berechnet.
Freigaben, Hebel, Konten, Größen und Schutzregeln im Betrieb bleiben unberührt.
Die frühere Buchung bestätigt weder die aktuelle Zulässigkeit noch die
Ausführbarkeit einer anderen Entscheidung.

## 1 · Richtung

37 Karten aus UP, BTW Future und dem älteren BTW Swap enthalten 15, 4 und 18
Eröffnungsentscheidungen. Die [elementare Richtung](../../../src/trading/market_state/elementary_direction_v1.py)
vergleicht den letzten akzeptierten Mark mit dem aktuellen Mark. Gleichstand
ist eine isolierte Kontrolle am Richtungsleser. In 31 Fällen ändert sich
der aktive Bestätigungszweig. Eine Eröffnung wird daraus nicht abgeleitet.
Die Short-Stärke der drei Eröffnungen beruht auf den ersten und letzten
der 104 finalen Handelsschlüsse, Differenz geteilt durch Mark. Sie beträgt
0,129243, 0,078053 und 0,026256 gerundet. Die Konfidenz ist auf 1 begrenzt.
Am Policy-Eingang wird separat nur die vorbereitete Richtung getauscht.
Im Swap ist in Epoche 17 Short ausgewählt, aber Long vorbereitet. Die
Short-Gegenprobe ändert das Urteil. Gebucht wurde erst in Epoche 18.

## 2 · Bestätigung

Die Richtungsparameter 0,001, 0,005 und 0,01 stammen aus der jeweiligen
Karte. Die [C3-Zuordnung](../../../src/trading/master_v2/directional_assessment_confirmation_integration_v1.py)
liest Kandidaten- und Bestätigungsschwelle. Die Beobachtungsschwelle geht
nicht in diese Zuordnung ein. Jede Schwelle wird separat auf den nächsten
darstellbaren größeren Wert gesetzt, bei erreichter Bestätigung direkt
oberhalb der jeweiligen Signalstärke. Die letzte Probe ändert die Konfidenz
an allen drei Eröffnungen. Keine dieser Proben ändert das letzte Urteil.

Die Bestätigungszahl wird einzeln um eine Beobachtung von 2 auf 3 erhöht.
Die erste Abweichung tritt in Epoche 15, 4 bzw. 5 auf. UP und BTW Future
wechseln am ursprünglichen Einstieg auf Beobachten. Beim Swap ist das
Urteil in Epoche 18 bei wiederhergestellter Vorgeschichte unverändert.
Der gleich benannte Scope-Zähler bleibt in seiner eigenen Probe ohne
Entscheidungswirkung. 34 von 37 Karten haben bereits einen gebundenen
Scope. Bei besetztem Slot bleiben die Bestätigungszustände in allen 4.272
Entscheidungen erhalten. Eine neue Richtungsbewertung fehlt dort.

## 3 · Impuls und Ausführbarkeit

57 erste Pakete und 209 Wiederholungen. Für jedes Paket werden Buch,
Spread in Basispunkten relativ zur Buchmitte und die gespeicherte Sperre
verfolgt. Für jeden Fill muss die freigegebene Menge durch die Buchstufen
gedeckt sein. Der [Wiederholungsleser](../../../src/ops/bounded_peaktrade_system_composition_v1/paper_switch_review_v1.py)
vergleicht den aktuellen Mark und die neu berechnete Distanz mit dem
rekonstruierten Extrem vor dem Reset. Das Veto wirkt vor der Umkehr.
Die erste Signalabweichung und die letzte Ausführungsprüfung sind getrennt.

Bei 86 noch gesperrten Paketen und einem gebuchten Paket fehlt die erneute
Bestätigung. UP Nr. 7 wurde nach 77,765667 s bei 13,3067 bp anstelle von
26,6312 bp Spread gebucht. Die aktuelle Gegenbewegung von rund 0,0002
unterschreitet D von rund 0,0002244. Historisch wurden 31 Short geschlossen
und 30 Long eröffnet. 61 × 10 × 0,0752 ergibt 45,872 USDT Umsatz und
0,022936 USDT Gebühr. Bis 60 s kostete Schließen gegenüber Halten 0,40320150
USDT, die Gegenposition zusätzlich 0,44235000 USDT. Das spätere Ergebnis
ist kein Eingang des Vetos. Die nächsten drei Wechsel sind nur im alten
Verlauf belegt. Die Einzelprüfung erzeugt keine neue Kontofolge.

## 4 · Distanz

61 finale Minuten-Markschlüsse ergeben 60 logarithmische Renditen. Die
Populationsstreuung mit Divisor 60 wird mit dem Mark multipliziert.
Die Toleranzen 1e-10 relativ und 1e-15 absolut aus 07 gelten allein für
den numerischen Abgleich der Neuberechnung. Die Umschaltung nutzt den
originalen Vergleich ohne Toleranz. L8 führt Maximum bei Long und Minimum
bei Short, L9 misst die Gegenbewegung, L10 schaltet ab Gleichheit und
setzt den Bezug auf Mark zurück. Die [Grenztests](../../../tests/ops/test_double_play_scope_probe_v1.py)
umfassen beide Seiten unter, auf und über der Schwelle.
Die historische Sensitivitätsprobe 1,10 × D unterdrückt lokal 2 UP- und
24 BTW-Impulse. Die ursprüngliche Risikodistanz bleibt unverändert.
26 lokale Abweichungen sind keine 26 eingesparten Buchungen.

## 5 · Gewinnschutz

Der [Trennungsvertrag](MODEL_C_UP_DISTANCE_SWITCH_VS_PROFIT_PROTECTION_AUTHORITY_SPLIT_V1.md)
dokumentiert die Wahrung des Zahlenwerts beim Wechsel der Zuständigkeit.
Der [Eigentümer](../../../src/ops/exit_policy_producer_binding_v1/constants_v1.py)
und der [Preisvergleich](../../../src/ops/exit_policy_producer_binding_v1/producers_v1.py)
sind seit der geprüften Basis 9397d04a3 belegt. Die ursprüngliche ökonomische
Herleitung ist offen. Long vergleicht Mark mit Einstieg plus 200, Short
mit Einstieg minus 200. Der Abstand entspricht bei beiden Rastern 2 Millionen
Ticks. Die größte günstige Markbewegung betrug bei UP 0,0012 und bei BTW
0,1121. Es gab 0 Auslösungen.

Jede Alternative ist eine Einheitenprobe. Ein Tick stammt aus dem Vertrag,
ein Basispunkt aus Einstieg geteilt durch 10.000 und ein D aus der jeweiligen
Markstreuung. Gezählt wird nur die erste geänderte Entscheidung je
Originalepisode. Für die damalige Menge gilt der Preis der Gegenseite
über alle nötigen Stufen. Brutto ist der vorzeichenrichtige Unterschied
zwischen Ausstiegsumsatz und anteiligem Einstiegsumsatz zum mittleren
Einstand. Je Umsatz wird die belegte Paper-Gebühr 0,0005 berücksichtigt.
Buchwirkung ist im Preis enthalten. Funding laut Buchung ist null.
Ein positives Rechenergebnis ersetzt keine Freigabe und keinen Fill.

| Probe | UP positiv / erste Treffer | BTW positiv / erste Treffer | Vorteil nach 60 s bei BTW | Nachteil | offen |
|---|---:|---:|---:|---:|---:|
| Tick | 2/6 | 9/40 | 16 | 19 | 5 |
| Basispunkt | 2/6 | 9/40 | 18 | 18 | 4 |
| D | 3/3 | 16/16 | 5 | 10 | 1 |

Bei UP fehlen für alle drei ersten D-Treffer zeitgerechte Folgebücher.
Die spätere Bewertung aus 13 vergleicht die Schließung mit dem Halten bis
zum Endbuch ab dem Originalpaket. Ein positiver Betrag ab Einstieg und ein
Vorteil gegenüber Halten sind getrennte Fragen. Die Kontrollrechnungen
für Sicherheit, harte Reduktion, Zeit, Gegenscope, Strategie und Gewinnschutz
lesen auf beiden Seiten die bestehende Policy. Kein direkter Flip.

## 6 · Eröffnungsbewertung und Abschluss

63 alte Einzelproben aus 06 werden über Survival, Eignung, Komposition
und Policy reproduziert. Das historische Kostenszenario verwendete 5 + 5 bp
Gebühren, 2 + 2 bp Slippage und 1 bp Funding. Bei 10 bp Mindestnetto lag
die Bruttogrenze bei 25 bp. Fehlend, null, 24 und 25 bp werden getrennt
geprüft. Drei Verhältnisse von je 0,8 gegenüber 0,5 werden einzeln mit
0,49 und 0,5 geprüft, der Puffer 0,2 mit 0,09 und 0,1. Weitere Kontrollen
betreffen Vollständigkeit, Abkühlung, Daten, Uhr, Strategie, Richtung und
Zugang. Der [heutige Leser](../../../src/ops/full_core_live_path_composition_root_v1/current_productive_numeric_entry_admission_v1.py)
sperrt alle drei ursprünglichen Einstiege bei fehlenden individuellen
Quellen. Der historische Bruttowert von 2 % bleibt Vergleichsmaterial.

**Forschungsentscheidung** · Keine Übernahme eines Ersatzwerts. Eine
neue Prüfung müsste vorab je Instrument ausführbaren Nettobetrag und
späteren Zusatznutzen gegen Halten erfassen. Zwei bereits untersuchte
Verläufe liefern keine unabhängige Bestätigung. Kein Training oder Apply.
