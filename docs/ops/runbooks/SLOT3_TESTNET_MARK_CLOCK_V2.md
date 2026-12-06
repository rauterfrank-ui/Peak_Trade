# Slot 3 im Testnet mit ereignisgesteuerter Markuhr

Für die Offline-Vorbereitung einer neuen Sitzung wählt das Feld `schema` in der Hostkonfiguration den Wert `btc_demo_bounded_host_preparation.v2`. Der Operator-Start ist an den Digest der vollständigen Konfiguration gebunden. Die Identität eines früheren Runs eignet sich ausschließlich zum Wiederlesen seiner eigenen Belege. Für den öffentlichen Demo-WebSocket verwendet der Slot das vorhandene Python-Extra `web`.

Die Vorbereitung prüft Auswahl, Vertrag, Slotbudget, Revision, Quellsiegel und Kill-Switch. Sie liest lokal und gibt den Status sowie die gewählte Preisquelle aus.

```sh
./scripts/pt -m scripts.ops.run_btc_demo_bounded_host_v1 --config /pfad/zur/host.json --prepare-event-clock
```

Das Feld `prepared_config` enthält die vollständige v2-Konfiguration. Der Beleg unter `preparation` enthält ihren Digest und die offenen Quellfreigaben.

Der Ersteinstieg verwendet endgültige Minuten-Schlusskurse aus der instrument- und sitzungsgebundenen Markhistorie. Die Handelskerzen liefern weiterhin ihre eigenen Handelsdaten. Bei bestehender Episode gilt der gespeicherte Cursor. Die Karte gibt eine Seiteneignung frei. Der Core entscheidet über den Einstieg.

Nach bestätigtem Einstieg nimmt der Host die Kanäle `mark-price` und `books5` des öffentlichen EEA-Demo-Endpunkts ab. Ein Mark benötigt ein zeitlich zulässiges Buch und einen bereits bekannten Marktkontext. Die lokale Inbox bindet die Originalframes und Marktkontexte an die Registrierung. Sie bestätigt jedes Ereignis nach der Auswertung. Der Sequenzschutz des Core und die ursprünglichen Plan-, Permit- und Budgetbelege gelten auch nach Wiederanlauf. Nach einer Trennung muss die neue Verbindung am zuletzt erfassten Zeit-/Preis-Paar anschließen. Ohne diesen Anschluss meldet sie eine Lücke. Die Nachrichten des Markkanals liefern keine lückenlos nummerierte Börsensequenz.

## Letzten Mark und Scope lesen

```sh
./scripts/pt -m scripts.ops.inspect_slot3_demo_scope_v1 --root /pfad/zur/testnetsitzung
```

Die Ausgabe enthält den letzten Versuch, den letzten gültigen Mark mit Eventzeit, Empfang, Alter und Frische sowie die jüngste Ablehnung. Das Feld `scope` enthält L5, laufende Referenz und Abstand. Bei besetztem Slot verbindet der Hash des normalisierten Marks den Scope mit dem Originalframe und dem Entscheidungszyklus. Der Status des Hosts kommt aus dem registrierten Fortschrittsbeleg.

Unter `slot3-observations` liegen die Quellen, Markprüfungen, Planreferenzen, Transportergebnisse und bestätigten Buchungen. Der Zeitstempel im Fill gehört zur Börse. Der lokale Empfang des Fill-GETs, das Auslesen des persistierten L10-Ergebnisses und der Buchungs-Readback sind eigene Messpunkte. Lokale monotone Differenzen gelten innerhalb derselben Prozesskennung. Börsenzeit und lokale Uhr können voneinander abweichen. Ein ACK und ein dauerhaft ungeklärter Versand behalten ihren jeweiligen Transportstatus.

Der gemeinsame Core, der Abgleich der nativen Kontraktmenge sowie die seriellen Budget- und Versandentscheidungen bleiben die fachlichen Owner. Tests verwenden einen simulierten Transport. Eine produktive Integration und ein neuer Demo-Start benötigen die im Projekt vorgesehenen eigenständigen Belege.
