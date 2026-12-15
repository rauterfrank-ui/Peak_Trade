# C · Millisekunden-Diagnose für Slot 3 im Testnet

Die Diagnose erklärt nach Sitzungsende, welche Markpreise den Core erreicht haben, wann eine Umkehr zulässig war und welche Position anschließend belegt ist. Sie gehört zum schnellen Feedback nach Learning Master § 18. C ist hier die Kurzbezeichnung für `SLOT3_TESTNET_DIAGNOSTICS_V1`. Der Buchstabe ist kein technischer Schlüssel und hat keine Verbindung zum gleichnamigen Begriff in Phase 24.

Der Leser ergänzt die [Markuhr von Slot 3](SLOT3_TESTNET_MARK_CLOCK_V2.md). Es gibt keinen Aufruf aus dem Handelsprozess, keinen Export in Lernweg A oder B und keine Übernahme in die Optimierung. Das Programm startet weder einen Host noch einen WebSocket. Es hat keine Funktion zum Handel, zur Freigabe einer Reservierung oder zum Ändern der Regeln.

## Vom Markt zur gebuchten Gegenposition

1. **Auswahl und Registrierung.** Der Leser prüft Profil, Testnet, `LANE_3`, Kontobindung, Journal, Revision, Rangbeleg, Vertragsidentität und Sitzungsfrist. Er unterscheidet den Rang von einer manuellen Auswahl aus dem zugelassenen Universum. Der Bericht enthält die gebundene Auswahl. Eine unabhängige Neuberechnung des gesamten Rankings findet nicht statt. Der Startwert beträgt 25 USDC. Die 7.200 Sekunden laufen ab Registrierung. Die 1.800 Sekunden einer Rotationsvormerkung gehören zu einem anderen Vorgang.
2. **Erstkauf.** Die ursprüngliche REST-Karte liefert den Markpreis für die Einstiegsentscheidung. Erst die abgeglichene Ausführung begründet den Bestand. Die beim Einstieg gespeicherte G17-Historie und der damalige Cursor belegen die Herkunft der ersten C1-Veröffentlichung. Ein späterer Kontostand darf diesen Einstieg nicht ersetzen. Eine Sitzung ohne Einstieg liefert weder eine Halteentscheidung noch ein gemessenes Nullergebnis.
3. **Eingang bei bestehender Position.** Der Slot verwendet öffentliche Demo-Meldungen für `mark-price` und `books5` seines eigenen Instruments. Buch und Mark müssen aus derselben Verbindungsgeneration stammen. Die lokale Inbox-Reihenfolge bleibt maßgeblich. Der Index liefert Kontext. Der Mark ist der Auslöser. Das Buch hilft, die ausführbare Menge zu beurteilen. Das System interpoliert keine Preise. Für denselben Zeitstempel können unterschiedliche Preise gültig sein.
4. **Zeitbezug.** Die 61 finalen Minuten-Markschlüsse bilden 60 Intervalle für G17. Der Mark kann sich mehrfach innerhalb desselben Fensters ändern. Ein neuer Mark braucht ein rechtzeitig bekanntes, gültiges Fenster und Buch. Ein Rückstand, eine Wiederholung oder eine ausgesetzte Verbindung zählt nicht als Halten. Die Börse liefert hier keine fortlaufende Nummer zum Beweis vollständiger Marktabdeckung.
5. **Dynamic Scope.** L1 bis L5 binden Instrument, Beobachtung, Anfangsrichtung, Regime und Nulllinie. Bei Fortsetzung zählt die gespeicherte Episode. Der GGE berechnet den Abstand D aus aktuellem Markpreis mal dimensionsloser Volatilität. L6 prüft den Abstand, L7 bindet den Scope. L8 führt das Hoch im Bull-Regime oder das Tief im Bear-Regime fort. L9 ermittelt die Gegenbewegung in Preiseinheiten. L10 wechselt bei Gegenbewegung größer oder gleich D und setzt die Referenz auf den Wechselmark. Die Diagnose rechnet G17, Abstand und L8 bis L10 nach. Für L1 bis L7 vergleicht sie die vorhandenen Belege mit den übergebenen Werten.
6. **Double Play und N1.** Das L10-Siegel muss zur gebuchten Seite passen. Long erlaubt Bull → Bear, Short erlaubt Bear → Bull. Die Exit-Policy führt den Grund `l10_scope_switch_exit` mit der Siegel-ID. Der N1-Zyklus bindet die direkte Umkehr an diese Episode. Der DDO-Grundcode belegt die Entscheidung. Ein allgemeines Ergebnisfeld wie `NO_ACTION` in einem anderen DDO-Teilschritt sagt nichts über den Versand aus.
7. **Menge und Schutz.** Kontonachweis und Vorprüfungen können bereits vor dem nächsten Mark beginnen. Der Entscheider prüft die aktuelle Reservierung, finanzielle Grundlage, Regeln, Risikogrenzen und native Menge. Im Nettomodus ergibt sich die Auftragsmenge aus Ziel minus Bestand. Von +1 auf −1 ist ein Verkauf von zwei Kontrakten nötig. Der abgeleitete Schutzpreis ist eine Rechengröße für die Bemessung. Die tatsächliche Nettoorder ist eine Marktorder. Bei einem Schutz- oder Zeit-Exit gelten gesonderte Gründe.
8. **Freigabe und Versand.** Der ursprüngliche N1-Beleg endet für einen zulässigen Plan mit `DIRECT_REVERSAL_EXECUTION_ADMISSION_REQUIRED`. An dieser Stelle ist die Versandzahl noch null. Der Slot liest den gebundenen Plan zurück und benötigt eine eigene einmalige Demo-Freigabe. Der Auftrag geht über den HTTP-Transport mit Testnet-Kennung. Die öffentliche Markverbindung dient dem Datenempfang. Die Diagnose prüft die einmalige Verwendung und die Identität des Auftrags. Sie trifft keine eigene Schutzentscheidung.
9. **Abgleich und Fortsetzung.** ACK, Transport mit ungewissem Ausgang, erste und letzte Teilfüllung, Empfang des Fill-Belegs und gebuchte Position sind verschiedene Zustände. Vor weiterer Ausführung zählt der Originalabgleich. Eine bestätigte Netto-Umkehr erhält die Reservierung und verbindet den nächsten Mark mit der Folgeepisode. Eine Unterbrechung erzeugt keine neue Sitzung. Ein erneut gelesener ungesendeter Plan mit gleicher Identität zählt einmal.
10. **Abschluss.** Der deaktivierte Positionsaltersausstieg in Slot 3 ändert die Sitzungsfrist nicht. Der gesonderte Endschluss hat höchstens 120 Sekunden für die Bestätigung. Er zählt nicht als N1-Wechsel. Bei unbestätigtem Abschluss bleibt der Befund offen. Bei vollständigem Abgleich werden Gebühren und Funding mit Vorzeichen aus den Originalen geprüft. Im gebuchten Nettoergebnis enthaltene Kosten werden kein zweites Mal abgezogen. Es entsteht keine Aussage über Echtgeldrendite.

## Uhren und Aussagegrenzen

| Feld | Messung |
| --- | --- |
| `event_ms`, `exchange_intervals_ms` | Markzeit und Differenzen der Börsenzeit in Empfangsreihenfolge |
| `received_unix`, `context_known_unix`, `pending_at_dispatch` | Lokale Eingangszeit, Verfügbarkeit des Kontextes und Zahl der beim Abruf wartenden Marks einschließlich des aktuellen |
| `core_to_review_ms` | Lokale Zeit vom protokollierten Core-Eingang bis zum Mark-Prüfbeleg desselben Prozesses, einschließlich zwischenliegender Arbeit |
| `core_to_seal_read_ms`, `seal_read_to_plan_ns` | Bis zum Lesen des Siegels und vom Lesen bis zum protokollierten Plan, jeweils innerhalb derselben Prozessuhr |
| `exchange_mark_to_first_fill_ms`, `exchange_mark_to_full_fill_ms` | Differenzen von Börsenzeitpunkten. In Offline-Proben sind diese Zeiten vorgegeben |
| `socket_to_booking_readback_ms`, `fill_get_to_booking_readback_ms` | Lokale Dauer vom HTTP-Aufruf beziehungsweise Fill-Empfang bis zur protokollierten Buchung bei gleicher Prozesskennung |

Der exakte Zeitpunkt der L10-Entscheidung bleibt unbekannt. Die Planzeit und das spätere Lesen eines Siegels ersetzen ihn nicht. Unterschiedliche Prozessuhren ergeben keine gemeinsame Laufzeit. Der Bericht trennt nicht gemessene Zeiten, fehlende Belege und abgewiesene Zuordnungen. Eine Millisekunde Auflösung sagt nichts über die nachhaltige Verarbeitungsgeschwindigkeit aus.

## Lokale Übergabe

Der private Host kann nach einem Abschluss die Projektion bereitstellen. Ein separater Leser kann sie unabhängig vom Handelsprozess prüfen. Für beide gilt dieselbe ausdrücklich festgelegte Quellrevision.

```sh
./scripts/pt -B -m scripts.ops.diagnose_slot3_testnet_v1 stage --approved-sha "$SLOT3_SHA"
./scripts/pt -B -m scripts.ops.diagnose_slot3_testnet_v1 readback --approved-sha "$SLOT3_SHA"
```

Der erste Aufruf liest die registrierten Einzelverzeichnisse im vorhandenen Slot-3-Bereich. Pro Revision bleiben Eingang und Berichte getrennt unter `~/.local/state/peak_trade/slot3-testnet-diagnostics-v1`. Das Programm prüft Dateihashes vor und nach dem Lesen. Noch aktive Sitzungen und Datenbanken mit offenen Journaldateien warten. Der Leser arbeitet auf abgeschlossenen SQLite-Dateien im unveränderlichen Lesemodus.

Der zweite Aufruf holt ausstehende Berichte nach. Je Sitzung und Quellenstand prüft er den gespeicherten Bericht durch erneutes Lesen. Eine nachgereichte Buchung erzeugt eine Folgeversion mit Bezug zum vorigen Bericht. Änderungen am bereits archivierten Marktverlauf werden abgewiesen. Ein fehlender Zuordnungsbeleg kann einen offenen Bericht ergeben. Fehlt eine zur Identitätsprüfung notwendige Quelle, bleibt die Verarbeitung blockiert. Ein Widerspruch darf keinen erfolgreichen Befund ergeben.

`VERIFIED` gilt für die geprüften Belegverbindungen. `OPEN` kennzeichnet unvollständige Evidenz. Technische Zähler unterscheiden offene, wartende und blockierte Fälle. Die Dateien bleiben lokal. Prüfsummen schützen den lokalen Abgleich, ersetzen aber keine unabhängige Authentisierung der Quelle.

## Nulllinie und Wechselmark

Die [Initialisierung](../../../src/ops/p5_10_productive_activation_and_binding_v1/productive_cycle_bind_seam_v1.py) bildet für Testnet aus den finalen Minuten-Markschlüssen der Einstiegskarte die Beobachtungen für L1 bis L5. Der erste richtungsbildende Schritt liefert die positive Preisbasis der Episode. Der [gespeicherte Zustand](../../../src/trading/master_v2/naked_mv2_dp_explicit_layered_core_v1/durable_state_v1.py) übernimmt diese L5-Nulllinie bei jedem Folgeschritt. Sie kann vom aktuellen Mark deutlich abweichen. Eine dauerhafte Position von null Kontrakten lässt sich daraus nicht ableiten.

Für einen neuen Mark `M` berechnet der Core den Abstand aus `M × Volatilität`. L8 führt die laufende Referenz `R` fort. Im Bull-Regime gilt das bisherige Hoch oder ein höherer Mark, im Bear-Regime das bisherige Tief oder ein tieferer Mark. L9 misst die Gegenbewegung zum Extrem. Erreicht sie den Abstand, setzt [L10](../../../src/trading/master_v2/naked_mv2_dp_explicit_layered_core_v1/l10_bull_bear_switch_v1.py) die laufende Referenz im selben Schritt auf `M`. Die Diagnose vergleicht bei jedem angenommenen Mark `recorded.l5_basis` mit der Basis beim Einstieg und prüft beim Wechsel `recorded.running_reference` sowie `assessed.reference_mark` gegen den auslösenden Mark. Der Preis stammt aus dem Einstiegsbeleg und wird gegen den gespeicherten Zustand des letzten angenommenen Marks geprüft. `market.l5_observation_epoch` bezeichnet den ursprünglichen Beobachtungszähler der Nulllinie. Er hat keine Zeiteinheit. Bei fehlender oder nicht zuordenbarer Quelle bleibt die Nachrechnung offen. Der Bericht weist keine eigenständige Neuberechnung der vollständigen L1–L5-Vorgeschichte aus.

Der öffentliche Demo-WebSocket liefert Mark und Buch. Ein erforderlicher REST-Kontext kann bereits vor Entnahme des Marks Zeit kosten. Die erneute Prüfung von Buch, Mark, Kontextalter und Identität im Host verwendet dieselbe Meldung. Im regulären Ereignispfad erfordert die [Planbindung](../../../src/ops/current_mf_n5_full_autonomy_occupied_lane_governed_cycle_n1_consumer_join_v1/invoke_join_v1.py) keinen zweiten Preisabruf zur Bestätigung des Wechsels. Der gemeinsame N1-Vertrag prüft Zeit und Herkunft. Die getrennte Slot-3-Diagnose prüft zusätzlich die Preisgleichheit des konkreten Plans. `assessed.reference_for_sizing` ist der abgeleitete Schutzpreis. Erst die Ausführungsbelege zeigen, zu welchen Kursen die Gegenposition tatsächlich entstanden ist.

## Abgleich während der Sitzung

Der Testnet-Host [liest den Stand des Kontos](../../../src/ops/btc_demo_net_reversal_pretrade_v1.py) getrennt von den Vorprüfungen für den möglichen Richtungswechsel. Er bindet jeden Abruf vor dem ersten GET neu an den aktuellen Stand. Die Zulassung erfolgt im Host. Die gemeinsame Prüfung von Ausführung, Reservierung, Journalversion und Aktualität bleibt verbindlich.

Nach einer belegten Netto-Umkehr kann eine weitere Bestätigung die Journalnummer erhöhen, obwohl dieselbe Buchung weiterhin gilt. Verwirft der Kontenprüfer eine inzwischen veraltete Antwort, beendet der [Host](../../../src/ops/btc_demo_runtime_v1.py) beide Leser. Er prüft Besitzer, Sitzung, Konto, Instrumentbindung, ursprüngliche Ausführung, unveränderte letzte Buchung und den Fortschritt im Journal. Nur bei offenem Risikofenster holt er einmal beide Belege erneut. Das geschieht vor dem nächsten Mark. Der Zähler `account_reacquisitions` erfasst abgeschlossene Neuabrufe. Eine weitere Ablehnung geht an die bestehende Warte- und Abgleichlogik. Der Neuabruf sendet keine Order und erzeugt keinen neuen N1-Plan.

Für die Prüfung eines Marks bei bestehender Position nutzt das Ereignisprofil v2 den vorhandenen DDO-Schreiber je Sitzung im eigenen Cursor von `LANE_3`. Er verwirft Beobachtungen des vorigen Zyklus und behält den geprüften Index zum Anhängen bei, solange die Dateiversion übereinstimmt. Eine geänderte Datei erfordert erneut die Integritätsprüfung. Beim Schließen verliert der Host die Referenz auf den Schreiber. Die unabhängige Diagnose liest die gespeicherte Kette erneut. Eine fehlende Zuordnung bleibt offen.

Unmittelbar vor einem Umkehrversand sperrt der Host die weitere Verwendung beider Hintergrundleser. Im Abschluss des Versandversuchs trennt er ihre Warteschlangen ab, auch bei unbekanntem Transportausgang. Der Abgleich des ursprünglichen Auftrags kann beginnen, während alte GETs auslaufen. Ein alter Leser darf keine Antwort mehr zulassen. Je Laufzeit gibt es eine Sperre für den Kontosammler und eine für die Vorprüfung mit dem öffentlichen Marktarchiv. Der nächste Leser darf seine jeweilige Quelle erst nach Freigabe erneut benutzen. Das kann die nächste Entscheidung verzögern. Nach beiden frischen Antworten prüft der Host vor dem nächsten Mark das Risikofenster. Bei einem Fehler, Sitzungsende und Schließen wartet er die betroffenen Leser ab, bevor er deren Ressourcen freigibt.

Vor der ersten Umkehr prüft der Host weiterhin das [historische G17-Fenster](../../../src/ops/btc_demo_entry_c1_source_v1.py) für die C1-Übergabe. Nur das Ergebnis der identischen historischen Rekonstruktion bleibt als private Kopie in dieser Laufzeit verfügbar. Der Host liest den Originalbeleg erneut und prüft Reservierung, Cursor, Inhaltsprüfsumme, Historie, Quelle und Zeitpunkt. Ein geänderter Inhalt verlangt eine neue Rekonstruktion oder führt zur Ablehnung. Das aktuelle G17-Fenster, der Mark, der Kontostand, Vorprüfungen und Versandfreigaben bleiben davon getrennt.

Die Inbox bleibt strikt in Empfangsreihenfolge. Jeder zugelassene Mark durchläuft den Core. Kritische Nachweise, DDO, die Zuordnung zum Scope, Versandbelege und die Buchung bleiben synchron. Auch die beiden Anzeigeansichten bleiben geordnet beim Host. Die umfangreiche Rekonstruktion, der Vergleich der Entscheidungen und die Berichterstattung laufen nach Sitzungsende.

## Zuordnung zur bestätigten Position

Die [Ausführungsdiagnose](../../../src/ops/slot3_testnet_diagnostics_v1/execution.py) führt in `execution.mark_timing` den Zyklus, die gebuchte Episode, die Ereigniszeit des Marks, den ersten positionsbildenden Fill und die Differenz in Millisekunden. So kann ein späterer Buchungsbeleg die Zeitzuordnung ergänzen, ohne die archivierte Markentscheidung umzuschreiben.

Beim Einstieg zählt der erste Teilfill. Bei der Netto-Umkehr muss die Summe der ausgeführten Kontrakte den Betrag der bisherigen Position erstmals übersteigen. Dieser Fill eröffnet die neue Seite. Sein Zeitstempel muss zum originalen `opening_fill_ms` der Umkehrbuchung passen. Die vollständige Ausführung, das Einlesen der Originalbelege und die lokale Buchungsbestätigung bleiben eigene Ereignisse.

Ein der neuen Episode zugeordneter Mark mit früherer Börsenzeit führt zu `MARK_BEFORE_EPISODE_OPENING`. Dieselbe Millisekunde lässt ohne weitere Reihenfolgebelege offen, welches Ereignis zuerst geschah. Die Diagnose meldet `MARK_OPENING_TIME_TIED`. Bei fehlendem Zuordnungsbeleg erscheint `MARK_EPISODE_OPENING_UNKNOWN`. Alle drei Fälle lassen die Auswertung offen. Bereits belegte Fills bleiben im Bericht. Ein Mark ohne Ergebnis in der Warteschlange bleibt unter `INBOX_WITHOUT_RESULT` sichtbar.

### Einstiegsentscheidung und tatsächlich eröffnete Position

Die Aufnahme `ENTRY_DECIDED` ist ein Vorschlag. Scheitert später die Kapitalzulassung, kann dieselbe Sitzung weitere Vorschläge enthalten. Bei einer abgeschlossenen Sitzung mit mehreren Vorschlägen ordnet der Leser die Scope-Auswertung ausschließlich dem eindeutigen Zyklus von `entry_plan_bound` zu. Die Ausführungsprüfung gleicht dessen Reservierung, Instrument, Entscheidung und Auftragsbeleg mit dem Journal und der Ausführung ab. Die zeitliche Reihenfolge der Vorschläge ersetzt diesen Nachweis nicht. Fehlt bei mehreren Vorschlägen der eindeutige Plan, bricht die Zuordnung ab.

Alle Vorschläge bleiben unter `market.entry_marks` erhalten. Eine vom Host gemeldete Kapitalablehnung bleibt unter `host_stops` als `BTC_DEMO_V3_CAPITAL_NOT_ADMITTED` sichtbar. Eine bestätigte Belegkette sagt daher allein nichts über einen unterbrechungsfreien Lauf aus.

### Zeitgrenze am WebSocket-Eingang

Im Ereignisprofil v2 prüft der [Slot-3-Host](../../../src/ops/btc_demo_runtime_v1.py) zuerst offene Versandvorgänge, den authentifizierten Bestand und die zur Reservierung gehörende Position. Solange nach einer Netto-Order nur die Schließung sichtbar ist, hat die Gegenposition noch keinen bestätigten Eröffnungszeitpunkt. Die originale Abgleichlogik bleibt zuständig. Ein bereits versiegelter Auslöser behält seine bisherige Wiederanlauflogik.

Vor jeder neuen Auswertung vergleicht der Host die Börsenzeit des Marks mit der Börsenzeit des ersten positionsbildenden Fills der aktuell bestätigten Episode. Die Zeitwerte müssen in ganzen Millisekunden vorliegen. Kontobezug, Umgebung, Instrument, Lane und Episodenkennung müssen stimmen. Bei unbewiesener Zuordnung bleibt der Eintrag offen.

| Ereigniszeit | Wirkung im Empfänger |
|---|---|
| vor dem Fill | Als `BEFORE` abschließen. Der Mark gehört zeitlich nicht zur neuen Position. |
| gleiche Millisekunde | Als `TIED` abschließen. Die Reihenfolge bleibt ungeklärt, auch bei späterem Empfang. |
| nach dem Fill | Im bisherigen Ablauf einzeln an den Core weitergeben. Alle übrigen Zulassungen bleiben erforderlich. |

Bei den ersten beiden Fällen setzt der Empfänger auf der ursprünglichen SQLite-Zeile den Status `OPENING_EXCLUDED:<Grund>:<Episode>:<Eröffnung in ms>`. Der Originalinhalt mit Mark, Buch, Empfangszeit und Verbindungsgeneration bleibt erhalten. Der Host wartet ohne zusätzliche Mindestpause auf den nächsten Mark. Ein Abbruch vor dem Speichern lässt die Zeile zur erneuten Prüfung offen. Nach dem Speichern geht es mit der nächsten offenen Zeile weiter. Ein Ausschluss erzeugt weder einen Halt noch eine neue Position, eine Umkehr oder einen DDO-Entscheidungsdatensatz.

Die Nachprüfung liest bei solchen Zeilen `market.opening_exclusions` aus den Originalquellen, ordnet jede Zeile der Episodenfolge zu und rechnet den Eröffnungszeitpunkt aus den Fills nach. In der Zusammenfassung zählen `before_opening` und `tied_with_opening` diese beiden Fälle getrennt. Das Feld `tied_events` zählt dagegen gleiche Zeitstempel zweier ausgewerteter Marks. Bei Sitzungen ohne Ausschlüsse bleibt das bisherige Berichtsformat erhalten.

Die weiter oben genannten offenen Befunde gelten für tatsächlich ausgewertete Marks. Bei einem dokumentierten Ausschluss wegen Zeitgleichheit ist nur die Nichtverwendung nachgewiesen. Die zeitliche Reihenfolge innerhalb der Millisekunde bleibt unbekannt.

Der [Demo-Empfänger](../../../src/ops/slot3_demo_mark_stream_v1.py) benötigt im ausführenden Checkout das Paket `websocket-client` aus dem im Projekt festgeschriebenen Extra `web`. Ein erfolgreicher Test mit eingespeisten Frames allein belegt dessen Verfügbarkeit nicht. Der Import lässt sich ohne Netzwerkzugriff mit `./scripts/pt -B -c 'from websocket import create_connection, WebSocketException, WebSocketTimeoutException'` prüfen. Ein erfolgreicher Import belegt keine Verbindung zum Anbieter.

## Automatische Übergabe für C

Der [Zeitplan](../../../.github/workflows/scheduled-slot3-testnet-diagnostics.yml) arbeitet unabhängig von A und B. Die folgenden Takte sind Betriebsvorschläge. Sie ändern weder die Signalberechnung noch die Lernfenster.

1. Der lokale Rechner braucht einen eigenen sauberen Checkout des freigegebenen Commits. Die [CLI](../../../scripts/ops/diagnose_slot3_testnet_v1.py) kann mit `launch-agent --approved-sha "$SLOT3_SHA"` eine plist ausgeben. Die Ausgabe installiert und startet nichts. Der Entwurf ruft `publish` beim Laden und alle 15 Minuten auf. Für eine Bereitstellung müssen die ausgegebene Revision und der dauerhafte Checkout übereinstimmen.
2. Der lokale Auftrag liest beendete Sitzungen unter `slot3-einzelbetrieb`. Er prüft die Sitzungskennung gegen das Verzeichnis und schließt alte einstündige Registrierungen aus. Die [Übergabe](../../../src/ops/slot3_testnet_diagnostics_v1/schedule.py) enthält nur Projektionen und eine abschließende Bestandsliste mit Prüfsumme, Zeitpunkt und technischen Zählern. Die Dateien in der Projektion bleiben unveränderlich. Nur die Bereitschaftsmeldung wird ersetzt.
3. Der isolierte Leser braucht die freigegebene Revision in `/opt/peak-trade/slot3-diagnostics`, ein eigenes Home-Verzeichnis und ein eigenes beschreibbares Berichtsverzeichnis. Ausschließlich `~/.local/state/peak_trade/slot3-testnet-diagnostics-v1/delivery/<SHA>` vom lokalen Auftrag an derselben Stelle schreibgeschützt bereitstellen. Die Bereitstellung des Dateisystems ist eine Betriebsaufgabe. Der Auftrag selbst überträgt keine Dateien. Sitzungswurzeln, Börsenzugänge, andere Slots und Lernspeicher dürfen diesem Benutzer nicht zugänglich sein.
4. Die Runner-Gruppe `slot3-testnet-diagnostics-v1` ausschließlich an den freigegebenen Workflow auf Main binden. Das Label lautet `slot3-readback-only`. Die Repository-Variable `SLOT3_DIAGNOSTICS_APPROVED_SHA` muss exakt zum Main-Commit passen. Ohne diese Bindung wird der Job übersprungen. Der Zeitplan ist stündlich zur Minute 17 UTC vorgesehen. Er hat keine Repository-Berechtigungen, lädt keinen Code herunter und veröffentlicht keine Artefakte.
5. Der Leser prüft die Bestandsliste vor und nach dem Rücklesen. Eine Lieferung älter als 45 Minuten, eine fehlende Datei, ein geänderter Inhalt oder ein zurückgesetzter Berichtsstand sperrt den technischen Erfolg. Die Grenze entspricht drei Bereitstellungsintervallen. Der Leser schreibt lokal nach `reports&#47;<SHA>`. GitHub sieht nur den technischen Erfolg oder Fehler. Ein technisch gelesener Bericht kann fachlich weiterhin offen sein.

### Prüfung und Freigabe

Die [Offline-Tests](../../../tests/ops/test_slot3_testnet_diagnostics_v1.py) prüfen auch den Ausfall zwischen Speicherung und Rücklesen, fehlende Buchungen, verspätete Lieferung, Mehrfachaufrufe und getrennte Sitzungen. Sie ersetzen weder den Nachweis einer ausgeführten GitHub-Aktion noch einen beobachteten OKX-Demolauf. Nach einem Revisionswechsel sind die Belege der vorigen Revision getrennt aufzubewahren. Auch nach erfolgreicher Diagnose bleiben Start, Versand, Lernexport und produktive Anwendung eigenständige Entscheidungen.
