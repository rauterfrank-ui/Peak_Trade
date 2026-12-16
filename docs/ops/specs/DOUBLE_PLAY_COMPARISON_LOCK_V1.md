---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_COMPARISON_LOCK_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 24 · Vorabbindung eines isolierten Vergleichs

**Stand 17.12.2026** · Für beide historischen Paare gilt
`WAIT_NEW_INDEPENDENT_REGISTRATION`. Es gibt keinen ausgestellten Prüfauftrag.
Der [Archivleser](../../../scripts/ops/prepare_double_play_comparison_lock_v1.py)
kann nur die Herkunft prüfen. Kein Start, keine Rotation und keine Buchung.

## Herkunft und Bedeutung

Die Schritte 07–09 liefern die Eingänge für den Wiederaufbau der Frage aus
10. Der [Messplan aus 11](DOUBLE_PLAY_MEASUREMENT_PLAN_V1.md) wird mit
der registrierten Revision `2efeab0af`, der damaligen Umgebung, den
ursprünglichen Profilen und den lokalen Komponenten erneut berechnet.
Der Leser prüft Siegel und Ausgabe für GVEF vor dem Zeitpunkt des
[Urteils aus 17](DOUBLE_PLAY_CHALLENGER_V1.md). Er prüft die Belege beider
Rollen und den Rückweg zur Lernkomponente erneut. Der Bericht aus 17 ist
extern per Inhaltsdigest gebunden. Die historischen Buchungen bleiben erhalten.

| Historischer Wert | UP-USDT-SWAP | BTW-USD_UM_XPERP-311024 |
| --- | --- | --- |
| Sitzung und Urteil | Paper 2 · Vergleich abgewiesen | Paper 5 · Evidenz unzureichend |
| Linearer Kontraktfaktor | 10 | 1 |
| Mindestmenge und Tick | 1 und 0,0001 | 1 und 0,0001 |
| Anfangsmarge, Erhaltungsmarge, Hebelgrenze | 0,1 · 0,02 · 10 | 0,05 · 0,02 · 20 |
| Ursprünglicher Anfangsbestand | 25,0304 USDT | 25 USD |
| Taker-Gebühr je ausgeführtem Umsatz | 0,0005 simuliert | 0,0005 öffentliches EEA-Modell |

Die Werte stammen aus den jeweiligen Paper-Profilen. Selbst bei identischer
Rate bleiben die Kostenmodelle getrennt. Funding, Slippage und Gebühren
sind jeweils über die drei Modellkennungen aus 17 gebunden. Die historischen
Grenzen für Spread, Slippage und Umsatzteilnahme bleiben im Bericht zur
Nachprüfung. Kein Wert wird als neue wirtschaftliche Annahme gesetzt.
60 Sekunden sind der primäre Messhorizont aus 11. Die Sensitivitätsfenster
30 und 180 Sekunden und die damalige maximale Buchverzögerung von 5 Sekunden
begründen keine Haltedauer und keine Gültigkeitsfrist für neue Sitzungen.

Die Referenz dreht nach demselben zulässigen Ausstieg stets um. Der
Kandidat dreht nur bei positivem erwartetem Nettobeitrag um. Bei Gleichstand
schließt er, bei fehlender Prognose bleibt seine Wahl offen. Die Schwelle
Null folgt aus dem Vorzeichen des Zusatzbeitrags. Beide Rollen behalten
ihre eigenen Kennungen für Experiment, vollständige Parameter und lesbare
Regel. Die Zuordnung zur ursprünglichen Sitzung wird nicht als neue
unabhängige Messung gewertet.

## Reihenfolge und Grenzen

1. Der [isolierte Vertrag](../../../src/experiments/double_play_comparison_lock_v1.py)
   erwartet eine gesondert bestätigte Registrierung und externe Prüfsummen.
   Datenstichtag, Entwicklungsabschluss und Registrierung müssen in dieser
   Reihenfolge vor der Versiegelung liegen. Die Ablaufzeit muss ausdrücklich
   angegeben sein. Keine erfundene Dauer. Der alte Plan erlaubt keine
   unabhängige Prüfung und lässt die Frist offen.
2. Je Vergleich ist die Gruppe auf das eine exakt gebundene Instrument
   beschränkt. Es gibt keinen Nachweis für eine Übertragung auf andere
   Spezifikationen. Shadow 1 und Paper 2 dienen der Entwicklung, Shadow 4
   und Paper 5 der unabhängigen Prüfung. Slot 3 und Live sind ausgeschlossen.
3. Das Siegel muss älter sein als die Erstellung des Prüflaufs. Die normale
   Auswahl liefert ihre eigene Kennung und einen Rotationsbeleg. Bei
   abweichendem Instrument, Profil, Spezifikation, Version, Kosten, Währung,
   Horizont, Datenbezug oder Prüfrolle wartet die Zuordnung. Kein Ersatz durch
   eine andere Wahl. Ein anderer Auftrag kann den gebundenen Lauf nicht übernehmen.
4. Beide Regeldateien werden vor der gemeinsamen Rückgabe bytegenau geprüft.
   Der Ladebeleg bindet die tatsächlich gelesenen Rollenansichten und den
   Code der Entscheidungsfunktion. Jede Ansicht enthält nur die eigene Regel
   und Experimentkennung. Beide lesen dasselbe vorab gebundene Ereignis,
   nur der Kandidat seine eigene Prognose. Das Modell für die Erzeugung
   der Prognose und sein Nachweis gehören zur Folgeprüfung. Die Zeitwerte
   der Bindung sind UTC-Nanosekunden, die Ereigniszeiten Unix-Sekunden.
5. Die Referenz bleibt für die Versionsfolge fest. Eine Korrektur verlangt
   einen Vorgänger, einen neuen Plan und frische Daten. Diese Fassung wartet
   dafür bis zum Ablauf des Vorgängers. Der nächste Stichtag darf nicht davor
   liegen. Authentizität der Registrierung, Vollständigkeit der Versionsfolge,
   tatsächliche Frische der Daten und die Herkunft der Auswahlbelege sind
   vorgelagerte Prüfaufgaben. Ein selbst erzeugter Hash reicht dafür nicht.

Die [Vertragstests](../../../tests/ops/test_double_play_comparison_lock_v1.py)
verwenden synthetische Auswahlnachweise und kontrollierte Uhren. Sie prüfen
die bestehende Entscheidungsfunktion und die Datenübergaben im selben Prozess.
Sie belegen keine Betriebssystem-Isolation für fremden Code und keinen
tatsächlichen Slotstart. Der Leser nimmt ausschließlich Daten entgegen.

## Reproduktion

Mit dem Prüfarchiv in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_comparison_lock_v1 "$A"/Schritt-07-Einzel*.gz "$A"/Schritt-08-Einzel*.gz "$A"/Schritt-09-Einzel*.gz "$A"/Schritt-11*.json "$A"/Schritt-17*.gz --trusted-seal 9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8 --trusted-review a7bfee13d75cc4d44f1bd0f59df92184704f190a0af7bec24ee44d712f59c34d
```

Inhaltsdigest `88108b73699ec75ff04e0003c91685e5810cb711a66a86c0a45a4c9205f291d7`.
