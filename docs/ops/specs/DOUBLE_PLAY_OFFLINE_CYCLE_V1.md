---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_OFFLINE_CYCLE_V1
authority: NONE
runtime_authorization_effect: NONE
---

# Schritt 22 · Wiederanlauf der Offline-Forschung

**Stand 17.12.2026** · Die unabhängigen Nachweise zu 18–21 fehlen.
Die [Eingangsprüfung](../../../scripts/ops/prepare_double_play_offline_cycle_v1.py)
liest ausschließlich den gebundenen [Bericht aus 21](DOUBLE_PLAY_FEEDBACK_V1.md).
Sie liefert ein gesperrtes Ergebnis an die Offline-Forschung. Erst neue
unabhängige Belege und eine Prüfung der Voraussetzungen erlauben eine
Neubewertung. Der Leser hat keinen Startpfad. Die Tests verwenden getrennte,
synthetische Eingaben des [SL10-Vertrags](CANONICAL_AUTOMATED_OFFLINE_RESEARCH_LOOP_V1.md).

## Eingänge und Werte

| Sitzung | Fälle | Lesebelege | Fehler nachgerechnet | Einheit |
| --- | ---: | ---: | ---: | --- |
| scheduled-8372691855028772-s2 | 10 | 524 | 1 | USDT |
| scheduled-49590594194-s5 | 47 | 8 297 | 40 | USD |

Je Original wird der Betrag der Differenz zwischen eingefrorener
Nettoprognose und späterem Nettowert im isolierten Fenster nachgerechnet.
Die Kenntniszeit muss nach der Beobachtung und spätestens am Archivstichtag
liegen. Zeitstempel im Bericht sind Unix-Sekunden. Es gibt keine Umrechnung
zwischen USD und USDT. Von 44 Messungen fehlen drei Prognosen. Bei neun
weiteren Fällen fehlen nutzbare Messungen, davon fünf verspätet, einer am
Reihenende und drei auch ohne Prognose. Vier Vetos oder Folgeausschlüsse
bleiben erhalten. Die 41 Einzelwerte unterscheiden sich von den 38
Paarvergleichen in 21, für die zusätzlich eine frühere Schätzung nötig ist.
Kein fehlender Wert wird als Null angesetzt. Die 8 821 Belege belegen
Zweck und Empfang im Archiv und erhöhen keine Stichprobe.

Eingangsprüfung mit dem Verzeichnis des Prüfarchivs in der Shellvariablen A

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_offline_cycle_v1 "$A/Schritt-21-Rueckwege-2026-12-17.json.gz" --trusted-feedback 3b10a7099108652056b900c69640764a697fec6687e499f5652c9fb922a7e580
```

Der Inhaltsdigest der wiederholten Prüfung ist
`fc7c59514419512cb88c01e91b705a32852a3bd6d42f85e8b6d46c7bea53a1c7`.

## Isolierter Ablauf

1. Der [Ablauf](../../../src/experiments/double_play_offline_cycle_v1.py)
   erwartet ein extern bestätigtes vollständiges Verzeichnis mit Belegdigests
   SL00 bis SL09 und Schritt 21. Ein Digest allein bestätigt keine fachliche
   Abnahme. Die Herkunft und Vollständigkeit des versiegelten Ausgangsmaterials
   bleiben Aufgabe des vorgelagerten Prüfers. Jeder Auftrag bindet Version,
   Sitzung, Abschluss, Fälligkeit, Prognosen und vollständige Forschungsanfrage.
   Kandidat und Vergleich müssen über die kanonische Identitätsfunktion
   denselben Datensatz belegen. Ein zweiter Eintrag für dieselbe Sitzung,
   denselben Datensatz oder dieselbe Original-ID stoppt die Aufnahme.
2. Im isolierten Test gelten ganzzahlige Unix-Nanosekunden. Einfrieren vor
   Kenntnis, Kenntnis spätestens zum Abschluss, danach Anfragezeit und
   Fälligkeit. Der nächste Aufruf verarbeitet alle fälligen Quellen in
   Zeitfolge, bei Gleichstand nach Auftrags-ID. Kein festes Tagesintervall.
   Zuerst werden alle fälligen Prognosefehler berechnet. Das Journal enthält
   die Fehler zur Diagnose. Sie ersetzen keine vorab gebundene Versuchsmetrik.
3. Der [bestehende Owner](../../../src/experiments/canonical_automated_offline_research_loop_v1.py)
   führt die neun Schritte vom Hypothesenentscheid bis zu den Metadaten aus.
   Der vollständige Bericht einschließlich Fehlern und Abweichungen bleibt
   im isolierten Journal. Ein bestätigter Fehlschlag ist kein Erfolg.
   Externe Speicher sind ausgeschlossen.
4. Eine nicht wartende exklusive Sperre schützt das private Testverzeichnis.
   Ein konkurrierender Aufrufer muss erneut lesen. Atomarer Dateiersatz,
   Synchronisierung und Rücklesen gehen der Bestätigung voraus. Nach einem
   Abbruch wird ein gespeicherter Auftrag nur noch bestätigt. Erst eine
   Sitzung mit Start strikt nach der Bestätigung sieht ihn im Forschungsstand.
   Ohne neue Quelle bleiben Auftrag und Messzahl unverändert.
5. Die [Tests](../../../tests/ops/test_double_play_offline_cycle_v1.py)
   prüfen unter anderem Prozessabbruch, Konkurrenz, fehlende Quellen,
   Zeitgrenzen, Versionswechsel und Korruption. Bei Beschädigung stoppen
   und den ursprünglichen Nachweis prüfen. Keine automatische Neuerstellung
   beim Wiederanlauf. Die Zusage gilt je erhaltenem Testjournal. Kein
   Nachweis für Verlust des temporären Verzeichnisses oder Stromausfall.

Der Betriebsprozess ruft diese Schnittstelle nicht auf. Kein Eintrag im
Slotstart, kein Training, keine Konfigurationsänderung, kein Handelsrecht.
Eine Latenzmessung eines angeschlossenen Betriebsablaufs steht aus.
