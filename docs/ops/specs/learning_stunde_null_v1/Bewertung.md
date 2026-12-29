# 11a · Vorprüfung, unabhängige Messung und Reichweite

Der Leser in `src/learning/stunde_null_evaluation_v1.py` trennt drei Anwendungsfälle. Jeder verwendet seine eigenen Originale. Die Aufrufer müssen Eingänge und Prüfwerte unabhängig und rechtzeitig sichern. Keine der Rückgaben erteilt Handels-, Trainings-, Registrierungs- oder Anwendungsrechte.

## Vor der Entwicklung und vor dem Kandidaten-Shadow

`candidate_design` legt für genau ein Instrument und Experiment das 09a-Format mit dem aktuellen Zeitstempel fest. Benötigt werden die acht extern festgelegten Bindungen für Korpus, Referenz, Kosten, Mindestvorteil, Unsicherheit, Risiko, Vergleich und Replikation. Der Digest ist vor der Entwicklung außerhalb des Versuchs aufzubewahren.

`preflight` liest den separat geprüften 09a-Eingang mit Originalfrage, SL01-Identität, 08c-Studie, Rollensicht und 01b-Quittungen erneut. Die positive Vorprüfung muss nach der Entwicklung und vor der ersten Registrierung liegen. Der Leser vergleicht den mechanischen SL-Beleg mit dem vorgegebenen GVEF-Plan. Inhaltlich offene Varianten verbleiben bei ihrer Forschungsfrage. Die Vorprüfung startet keinen Versuch. Ein späterer Shadow-Befund darf sie nicht nachträglich begründen.

## Unabhängige Antwort nach 10d

* `reserve` fixiert vor der Entwicklung die Fragestellung B oder C, den von Slot 3 gebundenen Fall, alle fünf Rollen, den Brier-Mindestvorteil, das Trainingskorpus und die vollständige Folge von Kontrollfenstern. Referenz 1 gehört zur Shadow-Kontrolle 4, Referenz 2 zur Paper-Kontrolle 5. Slot 3 ist die Datenfrage. Kein Wechsel in die Gegenrichtung. Die Sitzungsrolle allein belegt keine statistische Unabhängigkeit.
* `register` liest den aufgebrauchten 10d-Auftrag und die konkrete noch offene Frage NEEDS_INDEPENDENT_TEST. Sie bestimmt die zu prüfende Version. Beide Vorgänger und die Entwicklungsmessung bleiben ausgeschlossen. Der neue Auftrag entsteht nach der Frage und vor dem ersten Kontrollfenster.
* Für jedes halboffene Fenster wird mit `forecast` genau ein Paar aus Kontrollprognose und Meta-Prognose zeitlich festgelegt. Die zum Versuch gehörenden Ziele, Daten und Gruppen dürfen sich weder überschneiden noch erneut auftreten. Das vollständige externe Beobachtungsregister und die unabhängigen Zeitbelege bleiben erforderlich. Alle Zeiten sind UTC-Nanosekunden.
* `evaluate` liest beide Prognosen und dasselbe binäre Ziel. Die Brier-Differenz ist der quadrierte Fehler der Kontrolle abzüglich des quadrierten Fehlers mit Meta, Einheit 1. Messung nach Prognose, Kenntnis vor Stichtag, alle Fenster beendet. Fehlende Ziele werden nicht mit null ersetzt. Das Archiv bindet die Eingangsprüfwerte und das Messergebnis.
* `return_verdict` verlangt das spätere externe Urteil zur festgelegten Unsicherheitsmethode und einen mit dem Messdigest adressierten GVEF-Beleg. Die Rückgabe ist konservativ. Eine Bestätigung setzt zusätzlich in jedem Fenster eine Differenz über der festgelegten Grenze voraus, eine Widerlegung durchgängig negative Differenzen. Bei Widerspruch bleibt die Frage unentschieden. Die Schnittstelle berechnet keine externe Unsicherheit. Sie übergibt nur das Urteil an Z08. Bestätigung führt zur gesonderten Prüfung, Widerlegung zur Beibehaltung der Referenz, Unklarheit zum Warten. Identische Eingänge dürfen erneut gelesen werden. Abweichende Belege scheitern im unveränderlichen Offline-Archiv.

Die beiden zeitlichen Festlegungen für 09a und 10d haben verschiedene Eltern. Weder ein Brier-Vergleich noch eine vor Funding gemessene Renditedifferenz ersetzt die Nettoprüfung eines Kontos.

## Wirtschaftliche Aussage und GVEF

`monetary_panel` liest die frühe REOPEN-Vorfestlegung von 00a/11a mit dem ursprünglichen Basisdigest. Ohne Mandat bleiben die zwölf Werte offen. Für vorgelegte Messungen gelten die bestehenden Kriterien- und Konto-Owner einschließlich Kostenstress, Trennung der Blöcke, effektiver Stichprobe, Fristen, Risiko und Mehrfachprüfung. Es werden keine wirtschaftlichen Schwellen gesetzt. Der Entwurf bleibt ein Vorschlag.

`reproduce` verlangt den erwarteten GVEF-Plan samt Revision und der Begründung jeder ausgenommenen Domäne. Der bestehende Leser prüft Originalpakete und Bindungen. Für jede Pflichtdomäne werden Referenz und Kandidat als Paar zweimal neu ausgewertet. Das Urteil gilt nur für die gebundenen Vektoren. Ein technischer Erfolg bestätigt weder die Herkunft einer externen Einschätzung noch die wirtschaftliche Güte. Ein fehlender oder historisch inkompatibler Pflichtbeleg darf nicht durch einen Testbeleg ersetzt werden. Die globale wirtschaftliche Ratifizierung bleibt gesperrt.

Das Modul wird nicht in den Betriebsablauf eingehängt. N1, Kill-Switch, CORE und Live bleiben unberührt.
