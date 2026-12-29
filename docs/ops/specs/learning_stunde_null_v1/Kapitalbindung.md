# Stunde null 05a · Welche Bindung bleibt nach einer Ausführung bestehen?

`src/learning/stunde_null_capital_v1.py` liest offline vorhandene Nachweise. Der Leser hat keine Anbindung an Host, Übertragung, Scheduler oder Lernwriter. Er fordert weder Marktdaten noch Berechtigungen an. Ein laufender Capture, ein gesetzter L10-Kontext oder ein aktives Lernaufnahmefenster sperrt die Prüfung.

## Getrennte Beweiswege

### Paper 2 und Paper 5

`paper` benötigt den absoluten archivierten Sitzungsordner, den Slot, den unabhängig aufbewahrten SHA-256-Wert des Originalmanifests und die ursprünglichen Instrumentdaten als Bytes. Der Archivleser prüft die Sitzung und ihre Dateien. Die versionsgebundene Regel für Slot 5 bleibt erhalten. Der Einstieg bindet Absicht, Konto, Währung, USDC-Zuteilung, Umrechnung bei Start und Fill, Kostendeckel, native Menge, Lot, Minimum und Kontraktwert an den ersten simulierten Fill. Seine Menge wird aus dem versiegelten Ergebnis geprüft. Der Leser erzeugt keine neue Einstiegsentscheidung.

Für die folgenden Wechsel liest er den Originalcursor, die vorherige Position und den gebundenen Markt. Der bestehende Paper-Planer berechnet Zielgröße, Stopp, Preise und Kosten erneut. Der Betrag der Differenz zwischen signiertem Ziel und Altposition ist die Nettoorder in Kontrakten. Die Risikogrenze und die neue Margin beziehen sich auf die Zielposition. Umsatz aus Abbau und Aufbau darf diese beiden Größen nicht ersetzen. Der jeweilige Kapital-Owner prüft die Kette RESERVE → REPLACE mit derselben Vorgängerkennung, Währung und Anschlussbuchung. Der letzte Nachfolger bleibt offen. Der Leser rekonstruiert keine fehlende Indexzeit und erteilt keine neue Preiszulassung.

### Ursprünglicher V1-Einstieg mit persistenter Reservierung

`budget` benötigt das abgeschlossene lokale Prüfabbild des Journals, Konto, Reservierung, separat fixierten letzten Revisionshash, zugeordnetes Verbrauchsverzeichnis und, falls vorhanden, den SHA-256-Wert des Verbrauchsbelegs. Die auswählende Stelle muss Herkunft und Zusammengehörigkeit der beiden Speicher sichern. Prüfsummen allein authentifizieren keine Quelle. Der Leser öffnet SQLite nur lesend und verifiziert die Revisionskette bis zum Anfang. Er ist auf den vorhandenen typisierten V1-Einstieg mit USDC-Normalisierung begrenzt. Ältere Versuche ohne separaten Permit und andere Ausführungsverträge werden nicht in dieses Format umgedeutet.

- Die ursprüngliche Kontobeobachtung, die normalisierten Eingaben und die kanonische Risikoberechnung müssen zum gespeicherten Hold passen. Rohe Menge, begrenzte Menge, Rundung, Endmenge in Kontrakten und gebundener Nominalbetrag bleiben getrennt. Budget abzüglich aktiver Nominalreservierungen ist keine neue Kapitalzusage.
- Der gespeicherte Plan bindet das Envelope. Versuch und Permit haben eigene Identitäten. Erst der getrennte Verbrauchsbeleg bestätigt die lokale Verbrauchsbarriere. Er beweist weder einen Transport am Socket noch einen Fill. Fehlt er, entsteht keine Wiederholungsbefugnis.
- Der Leser prüft die Ergebnisse des zuständigen Abgleichs gegen den Versuch, die bestätigte Mindestmenge und den Reservierungszustand. Die Rohantwort der Gegenstelle wird aus deren Hash nicht rekonstruiert. Ein widersprüchliches Ergebnis bleibt als Beobachtung sichtbar. Die bestätigte Untergrenze darf nie fallen. Die unbestätigte Menge begrenzt das unbekannte Risiko, sie ist keine bestätigte Restorder.
- Ein terminaler Storno nach Teilfill beendet nur den Restauftrag. Ein vollständiger Fill beendet den Auftrag und lässt Positionskapital gebunden. Nur eine vom Owner protokollierte Freigabe mit terminalem, passendem Nullfill kann hier als solche erscheinen. Andere Freigabepfade besitzen eigene Verträge. Auch nach einer beobachteten Freigabe erteilt der Leser keine Befugnis für Freigabe, Versand oder Belegungswechsel.

## N1 und Lernschutz

Ein gültiger Dynamic-Scope-Wechsel wartet auf keinen dieser Lesevorgänge. Die bestehenden Frischeprüfungen und das unabhängige Stoppveto bleiben maßgeblich. Eine Scopeänderung, ein lokaler Flat-Marker oder ein Lernabschluss kann keinen Abgleich ersetzen. Die Projektion übernimmt die Kausal- und Semantikketten aus dem bestehenden Register und bindet nur 05a-Erstbezüge an die separat fixierten Belege. Ein Prüfergebnis ist weder ein Trainingslabel noch eine Aktivierung.
