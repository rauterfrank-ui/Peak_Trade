---
docs_token: DOCS_TOKEN_DOUBLE_PLAY_DELIVERY_AUDIT_I03_V1
authority: NONE
runtime_authorization_effect: NONE
---

# I03 · Lieferungen vom 14. bis 16. Dezember 2026

Lesestand 6f6ff7bf6 zuzüglich I03. Historische Revisionen in der Tabelle.
Der [Leser](../../../scripts/ops/prepare_double_play_delivery_audit_v1.py)
reproduziert den [Tagesbericht](DOUBLE_PLAY_DAILY_REPORT_V1.md) aus den
Originalquellen. Die ergänzenden GitHub- und macOS-Prüfungen erfolgten
am 17. Dezember separat. Alle Zeiten sind UTC.

## Planmäßige Lieferung und lokale Annahme

| Tag | GitHub-Lauf | Revision | Erstellt | Letzte Antwort im Marktpaket | Workflow aktualisiert | Journal |
|---|---|---|---|---|---|---|
| 14. | 49335646858 | 7bd503af7 | 16:30:38 | 16:31:16,970807 | 16:32:21 | 4 von 4 |
| 15. | 49590594194 | 6fe834f15 | 16:32:44 | 16:33:21,241770 | 16:34:38 | 4 von 4 |
| 16. | 49845966406 | 599c152de | 16:26:22 | 16:26:53,484786 | 16:28:08 | 0 von 4 |

Alle sechs Original-ZIPs stimmen mit den GitHub-Digests überein. Je
Marktpaket wurden die 47 Seiten gegen source.json geprüft, einschließlich
Abrufbeginn, Empfang und Seitenhash. Im jeweiligen Vortagsfenster waren
je 1.440 finale Minuten für Handel, Mark und Index lückenlos und eindeutig.
Die drei Forschungsresultate verweisen jeweils auf die richtige Lauf-ID.
ETH-USDT-SWAP ist die unabhängige GitHub-Forschung. Die vier Slots benötigen
eigene lokale Marktaufnahmen und eine eigene Auswahl.

Beim [Lauf 49845966406](https://github.com/rauterfrank-ui/Peak_Trade/actions/runs/49845966406)
endete delivery um 16:26:57, research um 16:28:07 erfolgreich. Das
Marktarchiv 17023875243 enthält 48 Dateien einschließlich source.json,
das Ergebnisarchiv 17023091230 enthält 26 Dateien und verweist auf
49590594194 als Vorgänger.

- Markt-SHA-256 `61cf54040546b41f7c1ea04f2388befa05d37fe3a1fac4df2e56ab59f5cc91b7`
- Ergebnis-SHA-256 `71f8967215b58202a6b8a6f34f23a8f7d703d7998322e82a5f57e7b11f6d8836`

Laut Reflog lag 599c152de von 12:02:09 bis 19:06:23 im Slot-Checkout.
Das Empfängerprotokoll zeigt BLOCKED mit CalledProcessError um 15:24:54,341810
und den nächsten sichtbaren Erfolg um 17:36:38,143790. Es protokolliert
Zustandswechsel. Die genaue Anzahl versuchter Abrufe ist unbekannt.
Das Energieprotokoll von macOS zeigt im Startfenster nur kurze DarkWake-Phasen.
Der erste protokollierte FullWake danach war um 17:36:30.

Der [Empfänger](../../../scripts/ops/scheduled_test_slots_v1/__main__.py)
prüft erfolgreiche Läufe bis exklusiv Erstellung plus max_age aus dem Journal.
Die 3.600 Sekunden endeten um 17:26:22. Beim nachgewiesenen Erfolg war die
Annahme bereits um 616,143790 Sekunden verfristet. Kein lokaler Auftrag,
keine Aufnahme und keine Quittung für diesen Lauf. Schlafzustand ist eine
plausible Erklärung. Es fehlt ein Protokoll jedes Einzelabrufs als Ursachenbeweis.
Eine spätere Nachholung würde andere Marktzeiten messen.

## Lokale Einzelprüfung

Der dritte lokale Lauf 8372691855028772 bei e34039a59 war manuell.
Ein Paket ist ein untersuchter Ordner einschließlich unvollständiger Versuche.
Quellen zählen geprüfte Referenzen, auch bei erneut verwendeten Kerzenfenstern.
Die nächste Alternative ist der nachfolgende zulässige Rang im Originalsnapshot.

| Laufende | Slot | Instrument | Pakete | Quellen | Ausgang | Alternative |
|---|---|---|---:|---:|---|---|
| 46858 | 1 | ACT-USD_UM_XPERP-310704 | 1383 | 29 | Datenlücke | ACT-USDT-SWAP |
| 46858 | 2 | ACT-USDT-SWAP | 1 | 13 | Exit 2 vor Start | BWET-USDT-SWAP |
| 46858 | 4 | O-USD_UM_XPERP-310620 | 129 | 12 | Datenlücke | O-USDT-SWAP |
| 46858 | 5 | O-USDT-SWAP | 2 | 26 | Funding veraltet | INIT-USDT-SWAP |
| 94194 | 1 | SHELL-USDT-SWAP | 1 | 1 | Funding außerhalb des Fensters | O-USDT-SWAP |
| 94194 | 2 | O-USDT-SWAP | 1 | 1 | Funding vor Eröffnung veraltet | BTW-USDT-SWAP |
| 94194 | 4 | O-USD_UM_XPERP-310620 | 695 | 4941 | Transportfehler | BTW-USD_UM_XPERP-311024 |
| 94194 | 5 | BTW-USD_UM_XPERP-311024 | 4211 | 54578 | Fenster mit Bestand beendet | EDEN-USDT-SWAP |
| 28772 | 1 | IMX-USDT-SWAP | 5813 | 35474 | Wiederverbindungen erschöpft | UP-USDT-SWAP |
| 28772 | 2 | UP-USDT-SWAP | 11522 | 41224 | Fenster mit Bestand beendet | UP-USD_UM_XPERP-310919 |
| 28772 | 4 | ZRX-USDT-SWAP | 4287 | 27270 | Wiederverbindungen erschöpft | DATA-USD_UM_XPERP-311003 |
| 28772 | 5 | DATA-USD_UM_XPERP-311003 | 990 | 12740 | Kein erster Fill | DATA-USDT-SWAP |

Am 14. war das Funding von Slot 2 beim Empfang 299,578038 Sekunden alt.
Das überschritt die historische 180-Sekunden-Grenze. Der Exitcode allein
belegt den auslösenden Fehler nicht. Am 15. liegt der direkte Ablehnungsbeleg vor.

Alle sechs Aufnahmen enthalten je 839 Instrumente mit Kerzen und Ticker
sowie acht Universumsabrufe. Je fünf Ticker hatten keine vollständigen Seiten.
Der Erzeuger übergibt final_observed_unix mit Nachkommastellen an CAP22.
Der Rangbeleg speichert nur volle Sekunden. Für die Reihenfolge gilt die
Originaluhr. Bei der Neuaufnahme von Slot 1 sind lokale Auswahlplätze 2, 6 und 1
belegt. SHELL lag am 15. außerhalb der sichtbaren globalen Top 20.
Alle zwölf Alternativen hatten zwei Tickerseiten. Mehrere waren bereits
anderen Slots zugeordnet. Ein ausführbarer Ersatz benötigt zusätzlich
zeitgleiche Tiefe, Kosten, Budget, Freigabe und eine freie Zuordnung.
Die Ausführbarkeit bleibt offen. Siehe [Auswahlprobe](DOUBLE_PLAY_SELECTION_EVIDENCE_V1.md).

## Zeitbezug und Rückgabe

Die 29.035 Ordner enthalten 176.309 geprüfte Quellenreferenzen. 1.536
Ordner ohne Empfangsbeleg bleiben ausgeschlossen. Bei fünf älteren
Shadow-Paketen fehlt die Worker-Generation. 239 Paper-Push-Ereignisse stehen
200 nachgewiesenen Vergleichen gegenüber. Die Bestätigung der Verbindung,
Generation, Empfang, Kenntnis und Ablauf prüft der zuständige Slot-Leser.
Ein Push allein belegt keine Verwendung. Die Prüfung ordnet 5.803
Paper-Karten und 10.193 Scope-Beobachtungen ihren Quellen zu.
Marktzeit, lokale Verfügbarkeit, Prüfung und Kartenanlage bleiben getrennt.
Bei zehn Funding-Auswahlen in Paper 2 war bei der Marktprüfung die
historische Frist abgelaufen. Die Berechnung verwendet das frühere Ende
aus Empfang plus 15 und Ereignis plus 180 Sekunden gemäß damaliger
FundingSelection. Diese Rekonstruktion ändert keine Handelsregel.

Das Feld sources pro Paket enthält Ereigniszeit, Empfang, SHA-256 und
Prüfstatus. Zeitwerte sind Unix-Sekunden, Felder mit ns Nanosekunden.
Referenzdaten erhalten keine erfundene Messzeit. USE_UNPROVEN lässt die
Nutzung offen. ORDERED belegt nur die Zeitfolge. Eine spätere Sperre,
ein Abbruch oder fehlende Unterlagen liefern keinen Renditewert.
Lernweg A erhält aus dem Bericht 16 Diagnosen und behält die 57 bisherigen
Lernfälle separat. Die Vorprüfung reicht bei verifiziertem Shadow-Abbruch
den an das Journal gebundenen Auslöser weiter. Eine unpassende Quelle sperrt
die Prüfung. Keine neue Modellzulassung, kein aktiver Zeitplan und keine
Rückschreibung in das Empfängerjournal.

## Wiederholung

A bezeichnet das lokale PeakTrade-Pruefarchiv. Ohne die letzte Option
liefert der Aufruf alle Einzelbelege auf stdout. Mit dem externen Digest
prüft er den vollständigen Inhalt und liefert nur die Diagnosen.

```sh
./scripts/pt -B -m scripts.ops.prepare_double_play_delivery_audit_v1 "$A" --trusted-audit d39d51816d53e4cf9f48169ba6095491dc4094dd06521f3551e14d8505c9f0bb
```

Der Digest der Diagnosen lautet
`4d9a3be5a0723d5ce1eff8e69927a8b62169e39dc9d1c9f462ae86d390c8ef68`.
Auch zweimaliges Einlesen derselben Quelle liefert dieselben 16 Diagnosen.
