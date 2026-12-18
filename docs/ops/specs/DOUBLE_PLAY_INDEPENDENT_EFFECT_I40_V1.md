---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_INDEPENDENT_EFFECT_I40_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I40 · Unabhängige Messung der Wiedereröffnung

**Der reale Nachweis steht aus.** Der [Leser](../../../src/experiments/double_play_independent_effect_v1.py)
verbindet die vor der Ausführung festgehaltene Prognose mit ihrem tatsächlichen
Verbrauch und der späteren Nettodifferenz. Ausgangspunkt ist
[I39](DOUBLE_PLAY_WINDOW_WORKER_I39_V1.md) auf `ba13eb9eb`.
Die automatische Wiederholung eines Entwicklungsfensters aus Paper 2
erzeugt keine unabhängige Beobachtung.

## Frage und Herkunft

Die [Voranmeldung I07](DOUBLE_PLAY_PREREGISTRATION_I07_V1.md) aus
`b790f1a9d` legt für REOPEN die sofortige Umkehr als Kontrolle fest.
Bei positivem erwartetem Nettobeitrag dreht auch der Kandidat.
Bei null oder negativem Wert schließt er. Die Kontrolle bekommt keine
Schätzung. Ohne Schätzung bleibt die Wahl offen.

[I12](DOUBLE_PLAY_INDEPENDENT_STUDY_I12_V1.md) aus `3ff327ffd`
trennt Entwicklung in Shadow 1 und Paper 2 von der unabhängigen Prüfung
in Shadow 4 und Paper 5. Vor Shadow 4 stehen beide Anmeldungen,
Modell, Kosten, Fenster, Datenblöcke und Kriterien fest. Shadow 4 liefert
keinen Kontogewinn. I40 setzt den verifizierten I12-Zustand vor Paper 5
voraus. Der Vergleich untersucht den angemeldeten Kandidaten gegen die
Kontrolle. Die Entnahme eines einzelnen Lernbelegs aus
[I35](DOUBLE_PLAY_OUTCOME_EFFECT_I35_V1.md) ist eine andere Gegenprobe.
Auch die gemeinsame Kapitalwirkung aus I38 hat einen anderen Bezug.

**Gefundene Lücke.** Bei gleicher Aktion lässt sich der Zahlenwert der
Prognose am Kontostand allein nicht erkennen. In der synthetischen
Gegenprobe akzeptiert die bisherige I12-Abrechnung bei neu versiegeltem
Marktverlauf sowohl −1 als auch −99 USD. Beide führen zum Schließen und
zum gleichen Netto. Der bereits festgehaltene I40-Beleg sperrt den
Austausch mit `I40_REPLAY`.

## Kette und Schnittstelle

1. Der Lieferant hält die I12-Prüfsumme, beide I07-Aufträge und die
   Verbindung von der unabhängigen Auswahl zur Anmeldung getrennt vor.
   I40 ruft den aktuellen Quellleser auf und berechnet die I07-Quittung
   für die Auswahl neu. Er prüft Gruppe, Zeit, Rolle, Instrument,
   Vertragsdaten und Sitzungsidentität. Die Experimentkennungen der
   Anmeldung und die Kennungen der geladenen Regeln bleiben getrennt.
   Der Leser vergleicht die tatsächlichen Regelbytes und die Prüfsummen
   beider geladenen Sichten.
2. Vor jedem vom Kandidaten gelesenen Ausstieg erhält `capture` den
   bisherigen Verlauf bis einschließlich des aktuellen Marktbelegs.
   Die fünf Eltern sind Auftrag, Auswahl, Ladebeleg, Shadow 4 und das
   frühere Paper-2-Ergebnis. Der Lieferant übergibt die jeweilige
   Prüfsumme und sichert die zurückgegebene Quittung außerhalb der Messung.
   Der Leser bindet Modellkennung, Prognose, Entscheidungszeit, Eltern,
   Verlauf und beide Aktionen. Auch der Abschluss der Erfassung muss
   vor der Ausführung liegen. Bekannte Marktquellen aus Paper 2 und
   wiederholte Marktquellen im neuen Verlauf sind ausgeschlossen.
3. `measure` erhält zusätzlich den fertigen Marktverlauf, den nativen
   Kontrakt und alle Quittungen samt ihren unabhängig aufbewahrten
   Prüfsummen nach Entscheidungskennung. Die Funktion führt
   [I12.accounts](../../../src/experiments/double_play_independent_study_v1.py)
   aus und prüft die Anmeldungen mit dem
   [I32-Leser](../../../src/experiments/double_play_test_recovery_v1.py)
   aus `925b6774e`. Sie rekonstruiert jeden gelesenen Präfix und
   vergleicht den verbrauchten Zahlenwert und beide Aktionen mit dem
   Vorabbeleg. Ein pausierter Kandidat erzeugt keinen weiteren Vergleich.
4. Zurück kommen der native Übergang mit Zustand, Abrechnung und
   Rückgabebeleg sowie ein separater Messbericht. Der Rückgabebeleg
   bleibt direkt durch `I12.review` prüfbar. `verify` berechnet den
   Messbericht während des gültigen Fensters erneut. Eine alte
   Registrierung wird dabei nicht verlängert.
5. [I32](DOUBLE_PLAY_REGISTERED_REOPEN_I32_V1.md) zählt gemeinsame
   Ausstiege vor identischen Konten. Fehlende Ausführungen bleiben im
   Nenner. Eine Sitzung liefert höchstens eine unabhängige Kontodifferenz.
   Die Abdeckung wird als Bruch geprüft. Ein höherer Sitzungsbedarf
   oder eine verlangte effektive Fallzahl über eins bleibt offen.
   Bei positiver Messung und erfüllten lokalen Bedingungen lautet der
   Status höchstens `REQUIRES_INDEPENDENT_ADJUDICATION`. Unsicherheit,
   Stress, Risiko, Abbruch, Mehrfachtests und Entscheidungsgrenze
   benötigen weiterhin die angemeldeten externen Nachweise.

## Zwei verschiedene Messgrößen

**Kontoende.** Der Leser rekonstruiert beide Zahlungsströme aus
vorzeichenbehafteter Kontraktänderung, Kontraktgröße und den tatsächlich
verbrauchten Buchstufen. Er vergleicht Mengen, Ausführungspreise,
Umsätze und Gebühren mit den Fills. Die Ausführungswirkung steckt in
den Preisen. Funding wird vor der jeweiligen Aktion für den bisherigen
Bestand gebucht. Die Endbewertung der offenen Position kostet genau
eine weitere Gebühr. Die Rückrechnung muss je Arm mit dem Konto
übereinstimmen. Der Bericht weist Kandidat minus Kontrolle aus.

**Erste bestätigte Abweichung.** Für Drehen minus Schließen gilt das
erste Buch ab 60 Sekunden nach dem simulierten Fill und höchstens fünf
Sekunden später. Die Bewertung erfolgt vor der Aktion an diesem Buch.
Eine zwischenzeitliche weitere Umkehr, zu geringe Tiefe, ein zu spätes
oder fehlendes Buch lassen den Wert offen. Ein späteres vorteilhaftes
Buch ersetzt den ersten Treffer nicht. Ein Kontoende bei Sekunde 482
mit Buchzeit 481 genügt für einen Fill bei 421, für einen Fill bei 422
fehlt noch eine Sekunde. Das Kontoergebnis bleibt in beiden Fällen sichtbar.

**Funding bei der ersten Abweichung (I47).** Maßgeblich ist die tatsächliche Buchzeit.
Die rückblickende Bewertung berücksichtigt alle bis einschließlich dieses
Zeitpunkts fälligen Zahlungen. Bei Gleichzeitigkeit trifft Funding gemäß
der [Paper-Abrechnung](../../../src/experiments/double_play_paper_pair_v1.py)
den bisherigen Bestand vor der hypothetischen Schließung. Der Empfang des
Endpakets bestimmt, ab wann das Ergebnis bekannt ist. Eine nach der Buchzeit
fällige Zahlung zählt erst zum späteren Kontostand, auch wenn sie in einem
früher empfangenen Paket stand. Am Kontoende zählt jede Zahlung genau einmal.

### Synthetische Gegenrechnung in USD

| Größe | Kontrolle dreht | Kandidat schließt | Kandidat minus Kontrolle |
|---|---:|---:|---:|
| Vor Gebühren und Funding | 1,000 | 8,000 | +7,000 |
| Gebühren als Aufwand | 0,435 | 0,210 | −0,225 |
| Funding als Zufluss | 0,110 | 0 | −0,110 |
| Netto | 0,675 | 7,790 | +7,115 |

Drehen minus Schließen beträgt im passenden Endbuch −7,115 USD.
Bei Endmarke 105 statt 115 fällt die Kontodifferenz für den Kandidaten
auf −2,895 USD. Die [Tests](../../../tests/ops/test_double_play_independent_effect_v1.py)
prüfen auch einen früheren Messpunkt mit abweichendem Kontoende,
fehlende Tiefe, Schutzvetos und die gleichbleibende Wahl. Ein separater
Python-Prozess reproduzierte den positiven Messbericht mit derselben
Prüfsumme im synthetischen Zeitfenster.

## Tatsächlicher Datenstand am 18. Dezember 2026

Der [Bestandsleser](../../../scripts/ops/verify_double_play_independent_effect_i40_v1.py)
prüft das I32-Archiv gegen
`4d8c10a26f9fe725ddea06e03cf09a5c9a0913d2bd5bcf40bd74cd41fac763f2`
und liest das Empfängerjournal ausschließlich lesend. Die vier bekannten
Gruppen enthalten 16 Slotzuordnungen und kein vorregistriertes Paar.
Bei einer neuen Gruppe verlangt der Leser die Originalanmeldungen.
Der Status eines Auftrags genügt nicht für die Messung.

Am Prüfzeitpunkt war [50100783401](https://github.com/rauterfrank-ui/Peak_Trade/actions/runs/50100783401)
vom 17. Dezember der jüngste planmäßige Forschungslauf auf main.
Das lokale Journal meldet für beide Shadow-Slots eine Rückgabe und für
beide Paper-Slots `PAPER_CLOCK_PRESTART_REJECTION_VERIFIED`.
[49845966406](https://github.com/rauterfrank-ui/Peak_Trade/actions/runs/49845966406)
wurde laut [I03](DOUBLE_PLAY_DELIVERY_AUDIT_I03_V1.md) nicht zugestellt.
Die manuelle Laufgruppe 8372691855028772 hat eine eigene Identität.
Die Statusdatei des Empfängers meldete `MAIN_REVISION_MISMATCH` bei
Revision `16c39f55c`. Der Empfänger blieb unverändert.

Der aktuelle Entwurf enthält keinen Auftrag. Alle zwölf Festlegungen
sind offen. Die externe Herkunft der Prüfsummen, die tatsächliche
Berechnung der zugelieferten Prognose aus den Modellgewichten und die
Vollständigkeit der Abhängigkeitsgruppen sind durch die Rücklesung
allein nicht beweisbar. Die Funktionen starten keine Datenerfassung
und installieren keinen Dienst. Sie geben kein Training, keine
Modelländerung, keine Order und keinen Kapitalübergang frei.

```bash
./scripts/pt -B -m pytest -p no:cacheprovider tests/ops/test_double_play_independent_effect_v1.py
./scripts/pt -B -m scripts.ops.verify_double_play_independent_effect_i40_v1 "$ARCHIV" "$RECEIVER"
```
