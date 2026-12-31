# 08b · Robuste Vergleiche je Forschungsauftrag

`src/learning/stunde_null_research_review_v1.py` liest offline eine vorab festgelegte Gruppe einzelner 08a-Aufträge. Die Auswertung startet keinen Provider, schreibt keine Versuchsakte und verleiht keine Berechtigung. Historische Auftragspakete und der bisherige Standardweg des Zusatzprüfers bleiben unverändert.

## Eingänge und Reihenfolge

1. Der Auftraggeber sichert den Prüfwert der Festlegung unabhängig. Ein Instrument aus der ursprünglichen öffentlichen Slot-3-Frage gilt für die fünf getrennten Rollen. Jede Variante benötigt ihre eigene wirksame 08a-Bindung mit Budget eins. Es wird keine neue Suchachse eröffnet.
2. Die Gruppe bindet dieselbe Referenz, Datenquelle, Sitzung, Strategie, Uhrzeit des Vorwissens, Beleggeschichte und Prüfregel. Die kontrollierte Untersuchung gilt für feste MA-Fenster auf linearen SWAPs mit vorzeichenbehafteten Basismengen, Volumen in Basiseinheiten und finalen UTC-Minuten. Der vorherige Kennzahlenvertrag für Sharpe wird hier auf den nicht annualisierten Verlauf der Engine vor belegtem Funding konkretisiert. Nur das kurze Fenster variiert. Der beste Trainingswert entscheidet über den primären Kandidaten, bei Gleichstand die Experiment-ID.
3. Vor der Kandidatenmessung werden die vollständige Liste, Stressannahmen und der Prüfwert der Eingänge eingefroren. Für die spätere Rücklesung müssen neben der Festlegung auch die ursprünglichen Belege und der separat gesicherte Prüfwert der Messung vorliegen. Der Leser prüft die selbst enthaltenen Angaben gegen diese Bindungen. Er authentifiziert keine externen Quellen.
4. Jeder Kandidat durchläuft die reguläre SL10-Auswertung samt SL04, SL05 und SL06. Eine zweite Berechnung aus den Rohreihen liefert dem regulären Zusatzprüfer die fehlenden Beobachtungen. Nur bei Übereinstimmung mit den nativen Beobachtungen und den bisherigen Pflichtwerten gilt der ergänzte Vergleich. Alte Zusammenfassungen erhalten keine nachträglichen Felder.
5. Die Gegenrechnung verwendet Equity, Ausführungsintervalle, Mengen, Kostenmodell und Marktzeitreihe. Sie vergleicht Kennzahlen mit relativer Rechentoleranz 1e-9 und absoluter Rechentoleranz 1e-10 wie bei der Archivprüfung. Das ist keine neue wirtschaftliche Annahmeschwelle. Fehlende oder instabile Größen bleiben separat kenntlich. Für den Profitfaktor beruht die Kontrolle auf den aggregierten Gewinn- und Verlustangaben der Engine.

## Aussagegrenzen

Gebühren, Slippage, Funding, Latenz, halbe Spanne und Liquidität sind zusätzliche Belastungen eines fixierten Verlaufs. Positionen werden dabei nicht neu dimensioniert. Marktstörungen prüfen Detektoren an Kopien. Die Regimegröße misst Konzentration. Der Risikostress ist keine neue Positionsfreigabe. Der korrigierte Vorzeichentest bezieht sich auf disjunkte Blöcke der modellierten Exposition und die deklarierte Gruppe.

Ein relativer Vorzug im Gesamtverlauf ersetzt weder fehlende Pflichtwerte noch eine unabhängige Messung. Der letzte Abschnitt ist bereits im Gesamtverlauf enthalten. Ein neues Produkt, eine andere Kontraktmenge, ein abweichender Vergleich oder eine andere Strategie benötigen eigene belegte Eingaben. Auch bei bestandener Prüfung bleiben Betrieb, Training, Rangwahl, N1, Kapital und Live gesperrt oder unverändert. Ein Shadow-Auftrag wird hier nicht erzeugt.

## Long und Short im Vergleich

Die native Menge in Basiseinheiten ist für Long positiv und für Short negativ. Mengenliste und Intervall müssen einschließlich Vorzeichen übereinstimmen. Null, boolesche und nicht endliche Werte sowie überlappende Intervalle sind unzulässig. Der Bestand gilt ab Einstieg bis ausschließlich Ausstieg. Im Blocktest des separat gestarteten Abschlussabschnitts zählt der Bestand der Vorperiode mit Vorzeichen mal Änderung des Markpreises. Ein direkter Wechsel belastet beide Ausführungen. Die Kursänderung bis zum Wechsel gehört noch der alten Position.

Für den Bruttoumsatz zählt an jedem Ende der Mengenbetrag mal Schlusskurs. Gebühren, Slippage, Spread und Liquiditätsstress folgen diesem Umsatz. Der Latenzstress verwendet ebenfalls den Mengenbetrag. Der adverse Funding-Stress belastet den Betrag des Bestands unmittelbar vor dem Termin. Er belegt keine tatsächliche Funding-Zahlung. `exposure` ist die mittlere Bruttoexposition, je Minute absoluter Bestand nach Ausführung mal Markpreis geteilt durch den zugehörigen Equity-Wert. Gegenläufige Positionen zu verschiedenen Zeiten heben das Risiko nicht auf. Die native Equity und die gerichtete Blockrechnung bleiben getrennte Größen.

## Finale Minuten ohne Umsatz

Für die Offline-Familie und ihre Referenz gilt vor der Auswahl dieselbe Regel. Die vollständige Reihe und jede einzelne Trainings-, Validierungs- und Testrechnung verwenden ihre eigenen Ein- und Ausstiegszeiten. Eine bestätigte Null ist eine Beobachtung. Sie bleibt im Minutenraster und im Eingangsprüfwert. Halten und Flat verursachen ohne Umsatz keinen Liquiditätsabschlag. Die Markbewertung einer offenen Position läuft weiter.

Jedes Intervallende einschließlich eines erzwungenen Schlussausstiegs sowie jeder Einstieg braucht positives Volumen in der betreffenden Minute. Bei direkter Umkehr zählen beide Seiten. Auch ein fehlender Beleg bei einer Kontrollvariante sperrt den Vergleich. Die Messung liefert dann keinen Nachweis über die Ausführbarkeit und keine Ersatzwahl. Ein positiver Minutenwert allein garantiert keine Ausführung.

Nur bei Bruttoumsatz wird dessen Anteil an der modellierten Tiefe aus Basisvolumen, Schlusskurs und Tiefenanteil berechnet. Die unabhängige Gegenrechnung kontrolliert die Ausführungszeitpunkte erneut. Fehlende, nicht finale, negative, nicht endliche oder einheitenwidrige Eingänge werden nicht zu null umgedeutet.
