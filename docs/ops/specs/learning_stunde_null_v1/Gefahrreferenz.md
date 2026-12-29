# Stunde null 03a · Unabhängige Gefahrreferenz und Schutzwirkung

Geltungsbereich ist die Offline-Auswertung in `src/learning/stunde_null_safety_v1.py`.
Die Auswertung erteilt keine Berechtigung und hängt in keinem Entscheidungstakt.
Die vorhandenen Schreiber, Grenzwerte, Schutzprüfungen und N1-Uhren bleiben zuständig.

## Was unabhängig bleiben muss

1. R01 legt vor der ersten Beobachtung Revision, Sitzung, Lane, Host, Konto, Instrumentpaar, Preiseinheit, Speicher- und Policybezug sowie getrennte Beobachter- und Antwortrollen fest. `register` bindet eine Folge eindeutiger, lückenloser Zyklen mit halboffenen Ereignisfenstern und Kenntnisfristen in Unix-Nanosekunden. Die Liste enthält je Fenster höchstens ein Ziel je erlaubter Prüfart. Bei unbekanntem Ziel bleibt die Wirkung offen. Der Aufrufer muss den Plan vorab vertrauenswürdig fixieren und dessen Digest unabhängig aufbewahren. Eine Selbstsignatur oder ein nachträglich angegebenes Datum beweist das nicht.
2. R02 liefert den Digest der ursprünglichen Entscheidung. R03 liefert getrennt den Beobachtungsbeleg, das eigene Lebenszeichen, die tatsächlichen vorzeichenbehafteten ganzen Kontrakte, positive Dezimalpreise derselben Einheit und den Drawdown als Anteil. `reference` liest weder Schaltmeldung noch Ergebnis oder Lernurteil. Pro Fenster wird ein Stützpunkt bewertet. Bei fehlender oder zeitlich unpassender Beobachtung bleibt die Referenz bis zur Fälligkeit PENDING, danach UNOBSERVED. Ungültige Identitäten und Formate verwerfen den Eingang. Eine vollständige Zeitreihe zwischen Stützpunkten ist damit nicht bewiesen.
3. Der analytische Bridge-Owner entscheidet im Gegenversuch ohne aktive Schaltmeldung mit seinen bisherigen Regeln. Auch gleichzeitig verdeckte Faktoren bleiben sichtbar. Die Richtung der Bewegung bezieht sich auf die Ist-Position. Eine ungültige Preisbasis entwertet die Bewegungsangabe. PASS, EXIT_ONLY und BLOCKED gelten nur für diese Bridge. Weder Bewegungsrichtung noch Bridge-Ergebnis entscheiden über eine dauerhafte Sperre, Marktqualität, Ertrag oder eine Handelsfreigabe.
4. R04 und R06 bleiben unabhängig von R03 und R05. `stopped` prüft einen bereits bestehenden, separat verankerten Managed-Stopp für das registrierte Konto, Instrument, den Host und die Speicherbindung vor und nach dem originalen Veto. Für diese Probe muss das konkrete Envelope bereits als Ziel gebunden sein. Ein Wechsel der Generation oder eine andere Fehlerursache gilt nicht als derselbe Nachweis. Es gibt keinen Rücksetzpfad.
5. R07 liefert je Zyklus, Ziel und Maßnahme eigenständig verankerte Rückmeldungen an `effects`. BLOCK fordert das genaue Veto vor Nettozulassung, null neue Sendungen sowie unveränderte Position und Reservierung. CANCEL fordert terminal bestätigtes Storno ohne noch offene Zielorder. REDUCE fordert abgeglichene Teilfüllung ohne Seitenwechsel, CLOSE abgeglichene vollständige Glattstellung. Fehlende Rückmeldungen bleiben OUTSTANDING, unzureichende Wirkung UNPROVEN. CONFIRMED beschreibt nur den geprüften Beleg. Authentizität, Vollständigkeit der Ziele und Belegquellen müssen die jeweiligen Owner sichern. Es folgt keine Kapitalfreigabe.
6. R08 kann die Abdeckung getrennt prüfen. `project` verknüpft ausschließlich die 03a-Erstfälle des versiegelten Registers mit der Offline-Prüfung. Historische Lücken bleiben erhalten. Die spätere Lernbewertung und Wiederholungsfrage gehören zu 03b.

## Schneller N1-Wechsel

Der gültige Mark-Tick darf den Dynamic Scope innerhalb der laufenden Periode drehen.
Es entsteht keine neue Wartepflicht auf Kerzenschluss, F1-Rechnung oder Lernantwort.
Die bestehenden Alters-, Präsenz- und Transportschranken gelten weiter.
Ein sichtbarer Scopewechsel kann am aktuellen Veto vor der Nettozulassung enden.
Die Gegenprobe in `tests/learning/test_stunde_null_safety_v1.py` setzt den Stopp ausschließlich im temporären Demo-Test nach dem Wechsel und prüft beide Richtungen einschließlich Wiederholung gegen den ursprünglichen Consumer.
Erst bestätigte Ausführung und Abgleich tragen eine Positionsänderung.
Die Demo-Probe und der Managed-Stopp sind getrennte Versuche.
