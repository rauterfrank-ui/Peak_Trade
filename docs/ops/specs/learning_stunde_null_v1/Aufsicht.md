# 12a · Aufsicht und Wiederaufnahme im isolierten Versuch

`src/learning/stunde_null_supervision_v1.py` liest einen vorher gebundenen Versuch. Kein Aufruf installiert einen Dienst, startet eine Sitzung, sendet eine Order oder schaltet Live frei.

## Welche Generation wird beobachtet?

1. Der Aufrufer liefert unabhängige Prüfwerte für Generation, Aufsichtsplan, Basis, Sollkalender, Beobachtungen, gemeinsame Frage und Versandstatus. Er liefert den aktuellen Vetoentscheid und die vertrauenswürdige UTC-Sekunde. Bei gesetztem oder unbekanntem Veto endet die Prüfung vor dem ersten Dateizugriff. Dieser Leser ist weder ein Sensor noch ein Schalter.
2. Der Paper-Kalender prüft die signierte Generation und die Reserven bei Öffnung sowie zum tatsächlichen Anfragezeitpunkt. 01a verknüpft genau einen erforderlichen manuellen Termin über Lauf, Revision, Öffnung, Ende und vier Empfänger. Eine gültige frühere Anfrage bleibt im laufenden Fenster prüfbar. Ein fehlender oder später Einzelbeleg bleibt am jeweiligen Empfänger sichtbar.
3. Die öffentliche Frage aus Slot 3 muss zu diesem Lauf gehören. Kenntnis und Stichtag in UTC-Nanosekunden liegen zwischen Laufbeginn und Lesestand. 1 und 4 bilden das Shadow-Paar, 2 und 5 das Paper-Paar. Beide Paper-Registrierungen müssen je genau einen passenden Kandidaten mit derselben nativen Kennung, Instrumentidentität und Kontraktdefinition enthalten. Die fünf Sitzungen bleiben getrennt. Die Rollensicht von 3 trägt den öffentlichen Beleg. Für 3 wird keine Paper-Quittung erfunden.
4. Der getrennt gebundene Versandnachweis nennt genau diese fünf Sitzungen, dieselbe Frage und den Beobachtungsstand. Nur ein expliziter Versuch ohne Versand ist hier zulässig. Ungewisser Versand verlangt den ursprünglichen Abgleich. Ein leerer oder schon begonnener Abschluss sperrt die laufende Sicht. Der Puls muss zum Aufsichtsplan, Eigentümer, Boot und gehaltenen Lock gehören, vor Ablauf liegen und jünger als 90 Sekunden sein. Ein Poll ersetzt ihn nicht.

`observations_complete` beschreibt ausschließlich die vier rechtzeitigen Erstbeobachtungen. Die Eingangsprüfwerte sind eine Vertrauensgrenze. Diese Projektion bestätigt weder Ausführung noch Lernerfolg oder eine Erlaubnis zur Fortsetzung.

## Was belegt den Stopp?

Der bestehende Wächter von `paper_evidence_v1` zählt unabhängig vom Pulsschreiber mit Wandzeit und monotoner Uhr. Für den Versuch bindet `ExitWitness` vor dem Fehler fünf laufende, getrennte Kindprozesse an Sitzungen und Generation. Die Zuordnung der eigenen Prozessobjekte obliegt dem Aufrufer. Die Probe prüft je Kind eine Antwort auf Fall und Sitzung. Der Wächter fordert zuerst die Startsperre und dann den Halt an. Seine Verifikation verlangt zusätzlich `quiescent` für genau diese Generation. Die Quittung verlangt den bestätigten Stopp und jeden einzelnen Exitstatus. Sie braucht weder einen Ordner noch einen Prüfbericht. Ein Exitstatus sagt nur, dass der Prozess beendet wurde.

Die Probe nutzt fünf lokale Echo-Prozesse, eine kontrollierte Uhr und simulierte Dienstverwaltung. Sie erbringt keinen Betriebsnachweis für den Host. Der schnelle N1-Wechsel erhält keine zusätzliche Wartebedingung. Die gültigen Sperren vor Umkehr und Versand bleiben bestehen.

## Was nach einem Abbruch offenbleibt

Messfenster, Buchung, Training und Bestätigung haben eigene Originale und eigene Wiederholungsregeln. Prozessabbruch und Rücklesen eines bestätigten Präfixes belegen keine Stromausfallsicherheit. Ein unbekanntes Ergebnis, eine offene Reservierung und eine bereits begonnene Prüfung bleiben beim jeweiligen Owner. Keine automatische Wiederbewaffnung, keine Kapitalfreigabe und kein neues Trainingsrecht.

`project` verknüpft sechs getrennte Beleggruppen ausschließlich mit den 12a-Erstbezügen im unveränderten Wegeregister.
