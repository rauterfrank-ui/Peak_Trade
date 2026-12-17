---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_PAPER_PAIR_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 26 · Wirtschaftlicher Vergleich innerhalb eines Paper-Falls

**17.12.2026 · WAIT_FOR_REGISTERED_SHADOW_1**. [Schritt 25](DOUBLE_PLAY_SHADOW_SIGNAL_V1.md)
lieferte sechs Abbrüche und keine passende Messung. Die bisherigen Sitzungen
bleiben historische Diagnosen. Es gibt keinen zugelassenen neuen Paper-Fall.

## Herkunft und Nachrechnung

Der [Archivleser](../../../scripts/ops/prepare_double_play_paper_pair_v1.py)
folgt vom externen Inhaltsdigest aus 25 über 24 zu Messplan 11 und Urteil 17.
Er prüft die Siegel von Einzelvergleich 13, Prognose 14 und Kontopfaden 15
und die Einzeldigests im jeweiligen Urteil. Er rekonstruiert die Wahl mit
dem dort benannten Prognosehorizont. Der [Kontoprüfer](../../../src/experiments/double_play_challenger_v1.py)
prüft je Pfad Entscheidungen, Wartepunkte, Originalfills, Gebühren, Bestände,
Marken, Funding-Fristen und Endwert. Konten, Nettourteil und Lernrückgabe
müssen dem archivierten Stand entsprechen. Die ursprünglichen Kursquellen
und Schätzer werden hier nicht erneut erhoben.

Je Zeile stehen die Beträge in der jeweiligen Kurswährung. Fills zählen nur
Buchungen. Gebühren enthalten bei Endbewertung auch die hypothetische
Schlussgebühr. Bestand ist die signierte Kontraktzahl davor.

| Fall | Pfad | Punkte | Fills | Bestand | Gebühren | Netto |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| UP USDT | Original | 241 | 11 | −30 | 0,25384650 | −1,93084650 |
| UP USDT | Basis | 187 | 7 | −31 | 0,15330050 | offen |
| UP USDT | Kandidat | 241 | 4 | 0 | 0,07149150 | −0,41049150 |
| BTW USD | Original | 4031 | 48 | +6 | 1,00115440 | −1,30695440 |
| BTW USD | Basis | 4031 | 48 | +6 | 1,00115440 | −1,30695440 |
| BTW USD | Kandidat | 4031 | 5 | 0 | 0,08757375 | −0,74687375 |

Die historischen Stückfaktoren 10 (UP) und 1 (BTW), das Startkapital
25,0304 und der damalige Gebührensatz 0,0005 gelten nur im jeweiligen Archiv.
Die geprüften Pfade enthalten keine fällige Funding-Zahlung. Bei UP endet
die Basis am Veto ohne gemeinsamen Endpunkt. Bei BTW kostet die rechnerische
Schließung der sechs Kontrakte 0,01047180 USD Gebühr. Die Differenz
Kandidat minus Basis ergibt sich aus −0,3535 vor Gebühren und +0,91358065
Gebührenersparnis. Beide Nettoergebnisse sind negativ. Die Differenz von
+0,56008065 USD belegt keinen Prognosevorteil.

## Neuer isolierter Vergleich

1. Der externe Prüfer stellt die Anker für Auftrag, Auswahl, Ladebeleg,
   Shadow-Ergebnis und vollständige Ereignisfolge bereit. Die
   [Vorbindung](DOUBLE_PLAY_COMPARISON_LOCK_V1.md) muss aktiv sein.
   Der Plan bindet Schema, Konditionen, Shadow-Digest, Vorgängerergebnis,
   Paar und Datenkennung vor der Auswahl. Die Paaridentität umfasst beide
   Varianten, Frage, Revision, Entscheidungslogik, Instrument, Profil,
   Kosten, Währung und Horizont. Eine Änderung benötigt neue Belege.
2. Als konservative Zulassung verlangt diese Fassung eine abgeschlossene
   unabhängige Shadow-4-Messung mit lesbarer Prognose, Tiefe und aktivem,
   unabhängig bestätigtem Schutzurteil (berechtigter Stopp oder korrekte
   Freigabe). Diese Einstufung erteilt keine Orderfreigabe. Paper 5 benötigt
   zusätzlich das zeitlich frühere gepaarte Ergebnis aus 2 und einen neuen
   Plan mit anderer Datenkennung und Serie. Die Höhe der Differenz aus 2
   beeinflusst weder Wahl noch Konto in 5.
3. [compare](../../../src/experiments/double_play_paper_pair_v1.py)
   verwendet zwei private Konten des Paper-Kerns. Eingaben sind ein linearer
   Kontrakt mit gebundener Spezifikation, Kapital in Kurswährung, Taker-Satz,
   erster Funding-Termin und vorab festgelegtes Ende. Zeiten der Ereignisse
   sind Unix-Sekunden, Registrierungen Nanosekunden. Jede Entscheidung
   verwendet nur bis dahin bekannte Marken, Bücher und Schutzantworten.
   Der Trainingsstand liegt spätestens am Stichtag. Kein Modell wird trainiert.
4. Beide starten mit derselben Eröffnung. Bei gemeinsamem Ausstieg dreht
   die Basis. Der Kandidat liest den eingefrorenen erwarteten Nettowert in
   Kurswährung. Positiv bedeutet Umkehr, sonst Schließen gemäß bestehendem
   Entscheidungsmodul. Ein fehlender Wert lässt die Messung offen. Nach dem
   Schließen pausiert der Kandidat. Eine Sperre oder zu wenig Tiefe lässt die
   bisherige Position bestehen. Ein ungeklärter Schutzstopp beim Halten
   beendet die Auswertung ohne fortgeschriebenen Vorteil.
5. Die Zielmenge kommt aus dem belegten Ereignis. Die eigene Differenz zum
   Bestand bestimmt Seite und Tiefe. Umsatz ist die Summe aus Preis mal
   ausgeführter Menge je Stufe mal Kontraktgröße. Die Gebühr fällt einmal
   darauf an. Die Ausführungsabweichung steckt bereits im Fillpreis.
   Eigenkapital, realisierte und offene Ergebnisse, freie Mittel sowie
   Anfangs- und Erhaltungsmarge folgen dem Kontokern. Funding vor der nächsten
   Aktion folgt der Paper-Konvention aus
   [ZKP](../../../src/ops/bounded_peaktrade_system_composition_v1/zkp_paper_continuation_v1.py).
   Negativer signierter Bestand mal Kontraktgröße mal vorangehende Marke
   mal realisierter Satz ergibt den Zahlungsbetrag. Ohne Position beträgt
   er null. Fehlende Fälligkeiten sperren den Vergleich.
6. Offener Endbestand, fehlende Ausführung, Sperre und Datenlücke haben
   eigene Zähler. Die Schlussbewertung erfolgt auf einer Kopie einschließlich
   Tiefe und Gebühren. Netto ist deren Eigenkapital abzüglich Startkapital.
   Nur zwei erfolgreiche Eröffnungen, ein gemeinsamer Ausstiegspunkt und
   zwei vollständige Endwerte erlauben die Differenz innerhalb dieses Falls.
   PAIRED besagt lediglich, dass die Differenz berechenbar ist.

Die [Tests](../../../tests/ops/test_double_play_paper_pair_v1.py) verwenden
synthetische Eingaben. Herkunft, Vollständigkeit und rechtzeitige Fixierung
der externen Anker, Schutzantworten, Mengen und Prognosen bleiben Aufgaben
der jeweiligen Erzeuger. Der Vergleich startet keine Slots und schreibt
weder Konten noch Lernzustand. Seine versiegelte Rückgabe ist für die
Auswertung 18–21 vorgesehen. Zustellung und Verwendung gehören zu Schritt 27.

## Reproduktion mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_paper_pair_v1 "$A"/Schritt-11-Mess*.json "$A"/Schritt-13-Einzel*.gz "$A"/Schritt-14-Prog*.gz "$A"/Schritt-15-Konto*.gz "$A"/Schritt-17*.gz "$A"/Schritt-24*.json "$A"/Schritt-25*.json --trusted-shadow 014fc01266b59178f4ad22d028fe7364ccaf6c0189c03ab761d28dd4c2246474
```

Inhaltsdigest `db4a064cdcb920cf3e657ab389c6ef2c7874bb80a9d38dc78fac7f7d16cf64a6`.
