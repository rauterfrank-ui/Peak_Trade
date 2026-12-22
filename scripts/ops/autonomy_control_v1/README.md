# Lokale Betriebsautonomie für Shadow und Paper

Dieses Modul erweitert den [regulären Empfänger](../../../docs/ops/runbooks/SCHEDULED_TEST_SLOTS_V1.md).
Ein Checkout und ein Forschungsergebnis erteilen keine Startrechte. Das Modul installiert keine Agenten.
Bei einer Inbetriebnahme bleiben der bestehende Betriebsvertrag, die lokalen Freigaben, der Schutz vor Doppelstart und die beiden Pausen maßgeblich.

## Paket und Steuerung

* Die Option `--paper-only` des Paketbauers verankert die Auswahl 1, 2, 4 und 5 im Paket und die Pflicht zur erneuten Freigabeprüfung in der Umgebung des Empfängers. Der Paketbau verlangt einen sauberen, zugelassenen Hauptstand und ein geprüftes Vorgängerpaket. Er liefert einen Paketfingerabdruck und den Fingerabdruck der zu ersetzenden Dateien. Das Paket enthält weiterhin die Vorlagen für alle Rollen.
* Das Release im bestehenden lokalen Plan bindet `path`, `digest` und `from` an Paketpfad, Fingerabdruck und Vorgänger. Für diese Betriebsart muss `paper_only` wahr sein. Das neue und ein bereits laufendes bisheriges Paket müssen beim Wechsel überprüfbar sein. Bei unvollständiger Altinstallation ist zuerst eine separat freigegebene Einrichtung nötig. Die betriebliche Kontrolle lädt keine administrativ entladenen Dienste als Reparatur.
* Die Funktion `aufsicht.templates` liefert zwei Plist-Vorlagen für einen getrennten, stabilen Checkout. Steuerung und Aufsicht sind eigenständige Minutentakte. Die Lieferkontrolle bleibt ein Intervallauftrag. Zwischen zwei Prüfungen darf ihre PID fehlen. Ein Lauf über 255 Sekunden oder ein Resultat älter als 555 Sekunden verhindert eine gesunde Bewertung. Die unabhängige Aufsicht meldet nach 180 Sekunden ohne richtigen Controllerstand oder bei anderer Bootkennung eine Störung.
* Meldungen werden mit fortlaufender Nummer in `notifications.json` vorgemerkt. Der lokale Empfänger bestätigt den Inhalt in `operator-inbox` durch Wiederlesen. Ein verlorener Empfangsbeleg führt zur Wiederholung derselben Meldung. Die Fremdzustellung ist eine eigene Betriebseinrichtung.

## Freiwillige Einbindung einer Studie

Das Release kann eine zusätzliche Bindung `study` mit privatem absolutem Dateipfad `path` und SHA-256 der unveränderten Dateibytes `digest` tragen. Die gebundene JSON-Datei enthält folgende Angaben.

| Feld | Inhalt |
|---|---|
| revision, authority | Exakter Quellcommit und der Wert `NONE` |
| program | Inhaltskennung des extern signierten Programms |
| root | Privates Studienverzeichnis mit eigenem SQLite-Journal |
| keys | Öffentliche Prüfschlüssel der fünf getrennten Rollen mandate, issuer, assessor, producer und reviewer |
| owner, inbox | Getrennte absolute Verzeichnisse für signierte Nachweise und Eingangsnachrichten |
| checkpoints | Unabhängig verwalteter letzter Stand. Pro Studienkennung eine JSON-Datei mit dem Feld `digest` für den aktuellen Ausstellerstatus |
| requests, timeout | Getrennte lokale Postfächer und Zeitbudget in Sekunden innerhalb der bestehenden Peer-Grenze |
| followups, max_blocks, learning_store, scope | Optionaler Folgeauftrag mit begrenzter Blockzahl und gebundener Entwicklungsquelle |
| paper_trial | Optionale Inhaltskennung eines gesondert signierten Paper-Vergleichs für genau dieses Startprogramm |

Alle Pfade müssen in der jeweiligen Rolle verfügbar sein. Schreibrechte für Prüfer, Aussteller und den letzten externen Stand dürfen dem Empfänger nicht zugewiesen sein. Die Pfadprüfung allein belegt keine organisatorische Trennung. Keine privaten Schlüssel in der Freigabe oder in Anfragen ablegen.

## Messfolge und getrennte Übergabe

1. Der Empfänger registriert das Programm vor dem ersten Fenster. Der signierte Kalender muss Sperrabstände, native Instrumentidentität, Termin für Funding, Laufzeit und Reserven für Zustellung, Vorbereitung und Prüfung berücksichtigen. Jedes reguläre Zeitfenster muss die vollen 7.200 Sekunden ab Start aufnehmen. Das externe Terminangebot muss zum Kalender passen.
2. Der erste passende erfolgreiche Termin belegt höchstens eine der beiden Studienrollen. Seine Kennung und die Zuordnung zu Block und Fenster landen mit der Auftragsanlage in einer Transaktion. Slots 1 und 2 bleiben bei entsprechender Auswahl erhalten. Ein ausgelassenes Fenster kann nicht nachträglich belegt werden. Eine unklare alte Buchung darf nicht ersetzt werden.
3. Der zuständige Betreiber stellt in `requests` die Verzeichnisse `selection`, `shadow`, `frame`, `producer`, `signatures`, `RECEIVE`, `VERIFY` und `completion` bereit. Für Folgestudien kommen `capacity`, `followup`, `approval` und `next` hinzu. Ein gesonderter Paper-Vergleich verwendet `consumption` und `comparison`. Nachweise unter `owner` folgen der Rollenzuordnung in `double_play_study_trust_v1.ROLE`.
4. Die externe Quelle übergibt an `pruefung.serve_producer` einen eigenen Leser und ihre Signaturfunktion. Der Leser erhält Art, Journalstand und Anfrage. Er liefert ein eigenständig rekonstruiertes versiegeltes Original für Auswahl, Shadow oder Paper-Ereignis, einen Modellrahmen für `frame` oder bei fehlenden Daten `None`. Ein Echo der Anfrage wäre kein unabhängiger Nachweis. Die Paper-Signatur setzt inhaltliche Gleichheit voraus.
5. Die getrennte Prüfstelle ruft `pruefung.serve` mit ihrer eigenen Signaturfunktion auf. Sie liest das Journal schreibgeschützt. Die Prüfstelle benötigt aktuelle Originale, Vertragsdokument, Status und Deckung. Die Phasenbeurteilung für den Abschluss stammt von der zuständigen externen Rolle. Beide Schleifen akzeptieren ein Stop-Ereignis. Die Diensteverwaltung außerhalb dieses Moduls muss Identitäten, Rechte, Überwachung und Neustart bereitstellen.
6. Ein fehlender Beleg vor dem Start hält die Vorbereitung bis zur Frist offen. Nach Start bleiben unbekannte Wirkungen gesperrt. Ein bestätigter Abschluss darf abgeglichen werden. Eine unterbrochene Studie bekommt keinen unbegleiteten zweiten Ausführungsversuch.
7. Der Abschluss kann eine neue Anforderung auslösen. Bei fehlender Kapazität bleibt die Studie stehen. Eine Folgestudie verlangt frische Originalfenster, denselben Risikomaßstab, signierten Entwurf, freigegebenes Programm und Auftrag. Die Verknüpfung zum alten Bericht wird beim erneuten Öffnen geprüft.

## Aussage der Ergebnisse

Die Kalibrierung verwendet die Originalprognose und frühere zugelassene Fehler aus Slot 1. Slot 4 bleibt reine Prüfung. Streuung, Trefferanteile der Prognosebereiche, PIT und CRPS dienen der Forschung. Eine vermutete Normalverteilung gibt keine Verlustgrenze vor.

Ein gesonderter Vergleich verlangt einen signierten Auftrag unter `paper_trials`. Seine Inhaltskennung bindet `scope=PAPER_COUNTERFACTUAL`, `control=TURN`, `target`, `revision`, die abgeschlossene Studie `study` mit `head` und `report`, `models`, `methods` nach Marktphase sowie `issued_ns` und `expires_ns`. Der externe Stand unter dieser Kennung muss dieselbe Kennung als Digest enthalten. Jeder Verbrauch prüft die Freigabe neu. Bei Entzug bleibt die Kontrollentscheidung TURN im Vergleich. Nur ein vollständig passender gemessener Kontoverlauf liefert eine Nettodifferenz. Der Vergleich steuert keine Order, keinen produktiven Modellwechsel und keine Kapitalfreigabe.
