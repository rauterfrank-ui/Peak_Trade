# 07d · Soll und Ist je Messgröße im gemeinsamen Slot-3-Fall

`src/learning/stunde_null_slot3_gaps_v1.py` liest offline einen vorab gebundenen Vergleich. Der Aufrufer muss die eigenen Prüfwerte für die Vorgabe, den Fünferauftrag, die öffentliche Quittung, die Belege und den Bericht unabhängig aufbewahren. Die Auswertung startet keinen Slot und schreibt keine Beobachtung. Sie begründet weder Training noch eine Änderung der Ausführung oder der Schutzregeln.

## Quellen und Rollen

Der in 07a vor der Aufnahme gebundene Vergleich enthält Auswahl, Kontrakt, Revision, Datensatz, Kostenmodelle, Messdefinitionen, Erwartungen und Toleranzen. Ein separater Messbeleg bindet die Originale an diesen Auftrag. Die gemeinsame Sitzungsauswahl und die öffentliche Quittung werden über 07a erneut geprüft. Bei fehlenden oder widersprüchlichen Eingaben gibt es keinen vollständigen Vergleich.

Für Slot 2 und 5 prüft 05c jeweils eine abgeschlossene Paper-Episode gegen Kapital-, Wechsel- und Abrechnungsbelege. Der offene Nachfolger bleibt außen vor. Die eigene Auftragsmenge, Preisreferenz und lokale Uhr müssen derselben Sitzung, Episode und Quelle angehören. Quellkennungen dürfen nicht doppelt verwendet werden. Die Sichten von 1 und 4 bleiben Shadow-Referenz und Gegenprobe. Slot 3 trägt die öffentliche Frage. Alle fünf Rollen sehen dieselben öffentlichen Größen. Nur die beiden Paper-Rollen sehen jeweils ihre eigenen sechs Episodenwerte.

## Messung und Bedeutung

| Größe | Bindung dieser Auswertung |
|---|---|
| G01 Gebühr | Summe der beiden zugeordneten Gebühren als positive Kosten in Basispunkten des gemeinsamen Umsatzes. Linearer Gebührensatz je Teil der Episode. |
| G02 Slippage | Nachteiliger Preisabstand zum vor der jeweiligen Entscheidung bekannten Mark, mit Seite und Menge geprüft. Basispunkte des Umsatzes. Bereits im Fill enthalten. |
| G03 Funding | Negativer Wert der vorzeichenbehafteten Buchung als Kostenbetrag in der Quotewährung. Haltezeit, Seite, Abrechnungswährung und Modell gebunden. |
| G04 Füllquote | Kumulierte Menge des abgeschlossenen Einstiegsauftrags geteilt durch seine vorab festgelegte Menge. Verhältnis von null bis eins. |
| G05 Latenz | Lokale Entscheidung bis Buchungsrücklesung in Millisekunden derselben monotonen Prozessuhr. |
| G06 Spanne | Volle Spanne des vorhandenen Slot-3-Buchs in Basispunkten. Separater SL07-Zahlenvergleich ohne Umdeklaration der Datenquelle. |
| G07 Ergebnis | Abgeschlossenes Nettoergebnis in Quotewährung mit Gebühren und signiertem Funding. Keine zweite Belastung der Slippage. |

SL07 entscheidet über den Betrag von Ist minus Soll. Gleichheit mit der Toleranz ist zulässig. Die Richtung der Abweichung bleibt erhalten. Die verwendeten Einheiten gelten für diese Lieferanten. Andere Messverträge benötigen ihre eigene überprüfbare Zuordnung.

## Getrennte Folgewege

- G08 verwendet eine eigene vorab registrierte Tickerbeobachtung. Der Projektleser berechnet die halbe Spanne als 10.000 × (Brief − Geld) / (Brief + Geld) in Basispunkten. Das Ereignis muss nach der Registrierung liegen, der Empfang spätestens 60 Sekunden danach. Der Nachweis wird mit dem ursprünglichen Experimentspeicher abgeglichen.
- G09 lässt in diesem Zugang zur Suche ausschließlich den identischen, erneut gelesenen G08-Beleg zu. Die beiden Paper-Vergleiche, Testnet, Shadow, Live und zusätzliche fremde Signale gelangen darüber nicht in die Suche. Der allgemeine SL12-Aufruf außerhalb dieses Lesers bleibt unverändert. Kein automatischer Aufruf.
- G10 trennt höhere Kosten von einer Toleranzüberschreitung. Nur ein unabhängig belegter SL11-Untersuchungsvorschlag zum passenden Modell kann über den vorhandenen F2-Prüfer am gleichen Instrument und Datensatz geprüft werden. Keine Modellübernahme.
- X01 bis X11 sind keine weiteren SL07-Dimensionen. Vorbelege wie Teilfüllung und Abgleich werden in ihrer fachlichen Rolle erhalten.

Der Bericht hat keine Betriebswirkung. Die Schutzprüfung beim schnellen N1-Wechsel erhält keine zusätzliche Abhängigkeit. Live bleibt gesperrt.
