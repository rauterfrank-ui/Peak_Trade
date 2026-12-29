# 11b · Governance und Rücknahme im isolierten Versuch

`src/learning/stunde_null_governance_v1.py` liest vier verschiedene Nachweisketten. Die Funktionen setzen unabhängig gesicherte Eingänge und Prüfwerte voraus. Sie liefern ausschließlich Offline-Quittungen. Keine der Funktionen versendet Aufträge, erteilt Rechte, stellt den Betrieb um oder ruft den ausführenden Owner für Apply oder Wiederanlauf auf.

## Frage aus 11a und Z08

`validation` verfolgt die Originalfrage aus 10d, den reservierten Vergleich, die Messung mit Einheit 1 und den nachfolgenden Beleg von 11a bis zur erneut gelesenen Antwort. Das von Slot 3 gebundene Instrument und die fünf Sitzungsrollen werden durch die ursprünglichen Leser geprüft. Shadow 1 gehört zur Kontrolle 4, Paper 2 zur Kontrolle 5. Slot 3 bleibt die öffentliche Datenfrage. Der GVEF-Plan muss genau diese Messung benennen und seine Originale müssen in der aktuellen Quellgeneration erneut bestehen.

Bestätigung führt zur gesonderten Testprüfung. Widerlegung belässt die Referenz. Bei Unklarheit bleibt die Frage offen. Die direkte Übergabe dieses Urteils an den OPT-Eingang muss scheitern. Die vorhandene Semantik eines Prognosevergleichs begründet weder einen M9-Parameter noch einen positiven Nettovergleich. Fehlende oder inkompatible Quittungen lassen keine Übernahme zu.

## OPT, Autorisierung, M10 und Apply

`inspect_promotion` erwartet einen gesondert gesicherten Vorgang mit Eingang, explizitem Owner-Beleg, Vorschlag, ursprünglichem M10-Datensatz, Aufrufer und Antragsflag. Der normale Intake sperrt den früheren M4/M5-Direktweg und erlaubt höchstens die Prüfung. Für die bestehende M9-Fläche prüft der Leser Owner und M10 erneut. Der gesamte ursprünglich vorgelegte M10-Datensatz muss übereinstimmen. Fehlt er, endet die Prüfung vor dem älteren Apply-Leser. Die Konfiguration und die Bindung an den Empfänger werden im Speicher aus den Originalen rekonstruiert. Die Entscheidung über den Antrag ist vom Anwendungsnachweis getrennt. OPT und Meta bleiben gesperrt.

`inspect_scope` prüft anschließend einen eigenen F1/M9-Owner-Beleg gegen dieselbe Konfiguration und Autorisierung. Es gelten die vorhandenen Regeln für Herkunft, Registrierungsbezug, Beginn einschließlich, Ablauf ausschließlich und Widerruf. Die Auswertung gilt ausschließlich für die angegebene Uhrzeit und den gelesenen Journalstand. Ein neues Veto hat Vorrang. Selbst ein unbeanstandeter Befund endet bei REVIEW_ONLY. Es wird keine Applyzeile geschrieben.

`inspect_materialization` prüft die getrennte P4/L6-Herkunft mit ihren eigenen P3- und P4-Prüfwerten. Der Consumer prüft die Grenze vor einer Außenwirkung. Eine bereitgestellte Konfiguration ist kein Beleg ihres Einsatzes. Weder ein M10-Datensatz noch ein P4-Ergebnis ersetzt einen anderen Owner.

## Prüfung des tatsächlichen Lesers

`inspect_trial` liest über den vorhandenen I14-Owner ausschließlich dessen isoliertes Journal. Der erwartete Kopf, die Testinstanz mit ihrem Owner, das Armpaar und die unabhängige Studie müssen zum betrachteten Durchgang passen. Der Bestandsleser prüft die gesamte Historie. Die Quittung wertet die neueste Generation aus. Sie bindet je Schritt den Vorgänger, den Lernbeleg ohne Trainingsrecht und die entsprechende Leserversion. Erst der belegte Erstverbrauch mit Arm, Sitzungsbezug, Ladebeleg und Entscheidung zählt als Wirkung.

Nach Rücknahme bleibt die Referenz gesperrt. Wiederanlauf benötigt einen eigenen, zum Vorfall passenden Beleg. Wartezeit und erneute Schutzprüfung gelten nur für diese Wiederaufnahme. Erst der erneute Verbrauch des ursprünglichen Arms in einer neuen Sitzung belegt die Rückkehr. Maßgeblich ist die Identität des Arms mit seinem Vergleich am neuen Eingang. Der neue Marktfall muss nicht dieselbe Aktion wie der alte ergeben.

Der isolierte Nettovergleich, die M9-Prüfung, P4 und die Prognosefrage behalten ihre eigenen Identitäten. Kein automatischer Austausch, kein Overlay und keine Einhängung in N1. Ein gültiger Vorabbeleg bleibt im schnellen Wechsel nach den bestehenden Regeln verwendbar. Das aktuelle Veto bleibt wirksam. Live bleibt gesperrt.
