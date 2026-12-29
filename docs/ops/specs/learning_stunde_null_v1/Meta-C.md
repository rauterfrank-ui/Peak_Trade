# Stunde null 10c · Darstellung und erneute Messung

Der lesende Baustein `stunde_null_meta_c_v1` trennt drei Fragen. Was ändert ein einzelnes Merkmal am Fehler? Verändert der frühere Befund die nächste Frage? Welcher offene Plan darf mit einer späteren Beobachtung abgerechnet werden?

## P04 und P05

`replay` bindet eine historische Sitzung an Messfenster, Prognosen, Abweichungsbelege und den ursprünglichen Rückweg. Der bestehende Paper-Leser rekonstruiert aus den damaligen Paketen die gemeinsame Basis, die Auswahl des Simulators und die zeitlich zulässige Vorgeschichte. Pro Arm kommt genau ein Merkmal hinzu.

| Arm | Bedeutung | Vergleich |
|---|---|---|
| spread | Geld-Brief-Spanne in Basispunkten | spread_bps gegen base |
| scope | Gegenbewegung geteilt durch Auslösedistanz, dimensionslos | cm_over_d gegen base |

Ziel ist ein strikt positiver Unterschied zwischen Umkehr und Ausstieg nach 60 Sekunden ab Fill. Brier ist das Quadrat der Differenz aus Wahrscheinlichkeit und binärem Ziel. Basisfehler minus Variantenfehler ist positiv, wenn die Variante besser abschneidet. Absolute Beträge in der jeweiligen Kurswährung bleiben separat.

Der historische Leser wiederholt die Frage desselben Arms. Der Gegenlauf entfernt den Vorbefund bei unveränderter Messung. Herkunft, Vorgängerplan und abgeleitete Kennungen dürfen sich ändern. Merkmalsbezug, Entscheidung, eingefrorene Modelle, Kenntniszeit, Ziel und Fehler müssen übereinstimmen. Fehlende Beobachtungen bleiben offen. In der Auswertung zählt pro Ursprung der erste messbare Folgeleser einmal. Weitere Lesevorgänge bleiben sichtbar. Die Zuordnung ist eine Auswertung im Speicher.

## Separate Forschungswahl

`question` erwartet einen vor dem Zielfall gebundenen Entwicklungsplan, ein extern geprüftes Rollenbündel und eine separat gebundene Messreihe. Der Auswahlvergleich ist auf die beiden Paper-Rollen begrenzt. Der SL11-Leser erzeugt wie bisher seine Fragen und die gemeinsame Bewertung. Für die Gegenproben wird nur das jeweilige Signal oder die gesamte Signalliste entfernt. Lücken, Seed, Kandidaten und Budget bleiben unverändert. Eine für eine Nachprüfung priorisierte Verschlechterung ist kein Grund zur Übernahme des Merkmals. Bei geänderter Wahl bleibt der Zusatznutzen bis zur getrennten Paarmessung offen.

## Z03 und die Rollen

`retests` verwendet die auf Originalbelege zurückgeführten Vorwärtspläne und die Zeitbindung von 10a. Der frühere Plan wird am späteren Ziel vor dem nächsten Fit bewertet. Nur eine passende, noch offene Plan-ID kann abgerechnet werden. Gesamtquote minus bedingte Schätzung wird über deren quadratische Fehler verglichen. Eine fehlende Zielmessung hält den Plan offen.

Slot 3 liefert die gemeinsame Datenfrage ohne Fill. Die Slots 1 und 4 bilden Shadow-Referenz und Kontrolle, 2 und 5 Paper-Referenz und Kontrolle. Richtungsziel, Episodenziel und der Paper-Vergleich Umkehr gegen Ausstieg bleiben getrennt. Das Live-Ranking und die Belegung der fünf Slots im Betrieb bleiben unverändert.

`project` bindet den Prüfbericht nur an die 10c-Erstbezüge. Kein Aufruf aus dem schnellen N1-Pfad, keine Registrierung, kein Training, keine Gewichtsänderung, keine Handels- oder Freigabewirkung.
