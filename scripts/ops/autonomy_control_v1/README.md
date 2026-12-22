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
| checkpoints | Unabhängig verwalteter letzter Stand. Pro Studienkennung ein signierter Statusbeleg der unabhängigen Beurteilungsstelle mit Digest des aktuellen Ausstellerstatus |
| measurement_from_ns | Frühester Zeitpunkt in Unix-Nanosekunden für Auftrag und beide Messfenster jedes Blocks. Der Stichtag gehört in das vorab gebundene Manifest |
| selection_wait | Optionales Zeitbudget für eine Antwort vor dem Start in Sekunden von null bis `timeout`. Standard ist `timeout`. Null erlaubt eine einzelne Abfrage |
| requests, timeout | Getrennte lokale Postfächer und Zeitbudget in Sekunden innerhalb der bestehenden Peer-Grenze |
| followups, max_blocks, learning_store, scope | Optionaler Folgeauftrag mit begrenzter Blockzahl und gebundener Entwicklungsquelle |
| paper_trial | Optionale Inhaltskennung eines gesondert signierten Paper-Vergleichs für genau dieses Startprogramm |

Alle Pfade müssen in der jeweiligen Rolle verfügbar sein. Schreibrechte für Prüfer, Aussteller und den letzten externen Stand dürfen dem Empfänger nicht zugewiesen sein. Die Pfadprüfung allein belegt keine organisatorische Trennung. Keine privaten Schlüssel in der Freigabe oder in Anfragen ablegen.

## Messfolge und getrennte Übergabe

1. Der Empfänger registriert das Programm vor dem ersten Fenster. Der signierte Kalender muss Sperrabstände, native Instrumentidentität, Termin für Funding, Laufzeit und Reserven für Zustellung, Vorbereitung und Prüfung berücksichtigen. Jedes reguläre Zeitfenster muss die vollen 7.200 Sekunden ab Start aufnehmen. Das externe Terminangebot muss zum Kalender passen.
2. Der erste passende erfolgreiche Termin belegt höchstens eine der beiden Studienrollen. Seine Kennung und die Zuordnung zu Block und Fenster landen mit der Auftragsanlage in einer Transaktion. Slots 1 und 2 bleiben bei entsprechender Auswahl erhalten. Ein ausgelassenes Fenster kann nicht nachträglich belegt werden. Ein einmaliger Ersatz im selben offenen Fenster verlangt einen neuen Originaltermin nach Fristablauf. Von der alten Reservierung müssen der eindeutige Fristablauf, die fehlende Bindung und die vollständig unbegonnene Vorbereitung aus dem Journal hervorgehen. Beide Kennungen bleiben erhalten. Die bisherige Slotdauer und alle Fristen gelten weiter.
3. Der zuständige Betreiber stellt in `requests` die Verzeichnisse `selection`, `shadow`, `frame`, `producer`, `signatures`, `RECEIVE`, `VERIFY` und `completion` bereit. Für Folgestudien kommen `capacity`, `followup`, `approval` und `next` hinzu. Ein gesonderter Paper-Vergleich verwendet `consumption` und `comparison`. Nachweise unter `owner` folgen der Rollenzuordnung in `double_play_study_trust_v1.ROLE`.
4. Die externe Quelle übergibt an `pruefung.serve_producer` einen eigenen Leser und ihre Signaturfunktion. Der Leser erhält Art, Journalstand und Anfrage. Er liefert ein eigenständig rekonstruiertes versiegeltes Original für Auswahl, Shadow oder Paper-Ereignis, einen Modellrahmen für `frame` oder bei fehlenden Daten `None`. Ein Echo der Anfrage wäre kein unabhängiger Nachweis. Die Paper-Signatur setzt inhaltliche Gleichheit voraus.
5. Die getrennte Prüfstelle ruft `pruefung.serve` mit ihrer eigenen Signaturfunktion auf. Sie liest das Journal schreibgeschützt. Die Prüfstelle benötigt aktuelle Originale, Vertragsdokument, Status und Deckung. Die Phasenbeurteilung für den Abschluss stammt von der zuständigen externen Rolle. Beide Schleifen akzeptieren ein Stop-Ereignis. Die Diensteverwaltung außerhalb dieses Moduls muss Identitäten, Rechte, Überwachung und Neustart bereitstellen.
6. Ein fehlender Beleg vor dem Start hält die Vorbereitung bis zur Frist offen. Nach Start bleiben unbekannte Wirkungen gesperrt. Ein bestätigter Abschluss darf abgeglichen werden. Eine unterbrochene Studie bekommt keinen unbegleiteten zweiten Ausführungsversuch.
7. Der Abschluss kann eine neue Anforderung auslösen. Bei fehlender Kapazität bleibt die Studie stehen. Eine Folgestudie verlangt frische Originalfenster, denselben Risikomaßstab, signierten Entwurf oder ein signiertes Fensterangebot, freigegebenes Programm und Auftrag. Die Verknüpfung zum alten Bericht wird beim erneuten Öffnen geprüft.

## Unterbrechungen und Nachweise

Bei einem Wechsel von `main` hält die Steuerung das bisherige Paket fest, solange eine Studie offen oder ihre Reservierung ungeklärt ist. Sie prüft den Vorgänger vor dem Anhalten und nochmals vor dem Ersetzen der Dateien. Nach Ablauf des offenen Fensters darf der bisherige Empfänger bei freigegebenem, ruhendem Betrieb die Lücke unter der ursprünglichen Studienkennung verbuchen. Das Journal enthält den Revisionswechsel und gegebenenfalls den gleichzeitig festgestellten Belegfehler. Erst der zurückgelesene Abschluss erlaubt die Speicherfreigabe. Bei einer Unterbrechung kann der Empfänger die Freigabe wiederholen.

Fehlt die externe Prüfdatei einer gebundenen Studie oder ist ihr gültig signierter Stand abgelaufen, fordert der Empfänger eine Erneuerung an. Nach erneuter Prüfung der gemeinsamen Freigabe dürfen die ausgewählten Slots 1 und 2 weiterarbeiten. Eine neue Messung für 4 oder 5 bleibt gesperrt. Die Rückkehr des Belegs erweitert keinen bereits gespeicherten Terminplan. Pause, unklare Identität, beschädigte Prüfdatei oder ungültige Paketbindung sperren die Annahme weiterhin.

Die beiden externen Schleifen schreiben nach der Bearbeitung signierte Zustandsbelege in das Verzeichnis `requests`. Die Dateien heißen `producer_health.json` und `reviewer_health.json`. Die Aktualisierung erfolgt beim Studienwechsel und sonst nach jeweils 60 Sekunden. Die Aufsicht meldet eine falsche Rolle, Revision, Studienkennung, Signatur oder Zeit sowie fehlende Belege und ein Alter über 180 Sekunden. Die Zeitwerte folgen dem Takt der lokalen Steuerung. Eine aktuelle Meldung bestätigt allein einen Schleifendurchlauf. Für jede Messung bleiben der eigene Originalbeleg und die fristgerechte Gegenprüfung erforderlich.

Der Empfänger prüft nach dem Warten die Freigabe und das Zeitfenster erneut. Solange die Ausführung oder ihr Kind die Sperre von Slot 5 hält, überlässt die periodische Abfrage ihr den Abschluss. Nach Freigabe der Sperre darf sie einen ausgebliebenen Prüfauftrag aus dem dauerhaften Stand wiederholen. Sie startet keine zweite Ausführung. Ein verlorener Folgebeleg muss zum signierten Kind, dem kompletten gespeicherten Freigabeantrag und exakt demselben Vorgänger passen.

Für eine neue Abnahme werden Beginn und Umfang vor den ersten Beobachtungen fixiert. Abbrüche, fehlende Eingaben und Schutzstopps bleiben als Störungsbelege erhalten. Sie ergeben keinen Gewinn und keinen Nullertrag. Auswertbare Verluste und Unterschreitungen der Kontrollvariante bleiben in der Bilanz und werden getrennt gezählt. Historische Trainingsdaten bleiben der Entwicklung zugeordnet. Neue Studien müssen die bestehenden Trennungsregeln einhalten. Nach einer Änderung des gebundenen Studiencodes werden alte Journale auf ihrem ursprünglichen Stand geprüft. Es findet keine automatische Übertragung eines angefangenen Versuchs statt.

## Aussage der Ergebnisse

Die Kalibrierung verwendet die Originalprognose und frühere zugelassene Fehler aus Slot 1. Slot 4 bleibt reine Prüfung. Streuung, Trefferanteile der Prognosebereiche, PIT und CRPS dienen der Forschung. Eine vermutete Normalverteilung gibt keine Verlustgrenze vor.

Ein gesonderter Vergleich verlangt einen signierten Auftrag unter `paper_trials`. Seine Inhaltskennung bindet `scope=PAPER_COUNTERFACTUAL`, `control=TURN`, `target`, `revision`, die abgeschlossene Studie `study` mit `head` und `report`, `models`, `methods` nach Marktphase sowie `issued_ns` und `expires_ns`. Der externe Stand unter dieser Kennung muss dieselbe Kennung als Digest enthalten. Jeder Verbrauch prüft die Freigabe neu. Bei Entzug bleibt die Kontrollentscheidung TURN im Vergleich. Nur ein vollständig passender gemessener Kontoverlauf liefert eine Nettodifferenz. Der Vergleich steuert keine Order, keinen produktiven Modellwechsel und keine Kapitalfreigabe.

Die Richtungsabdeckung zählt pro Block höchstens die erste tatsächlich vergleichbare Abweichung der zwei Konten. Weitere Richtungswechsel nach einer Schließung zählen weiterhin zur Aktivität. Für den Paper-Vergleich muss jede Marktphase beide Richtungen mit gepaarten Messungen belegen. Eine numerische Replikation mit fehlender Richtung bleibt für diesen Zweck gesperrt. Der Bericht weist den offenen Bedarf je Phase aus. Es gibt keine automatische Verlängerung einer abgeschlossenen Replikation. Nach einem Rückfall auf TURN bleibt die jeweilige Sitzung vom Modellvergleich ausgeschlossen. Am Ende müssen die vorab gelesenen Prognosen, die gespeicherte Reihenfolge, die unabhängige Bestätigung und der vollständige Kontopfad übereinstimmen.

## Archiv und Fristen

Ab 256 Aufnahmen darf die Originalprüfung bei normaler Last bis zu drei Leser verwenden. Bei einer reinen Warnung über den freien Plattenplatz sind es höchstens zwei. Bei Arbeitsspeicher- oder CPU-Druck, unbekannter Last oder erreichtem Reservelimit bleibt es bei einem Leser. Jeder Leser erhält die laufende Prüffrist. Die Reihenfolge und der vollständige Vergleich aller Originaldateien bleiben erhalten. Die Schreibgrenze hängt weiterhin vom freien Platz nach der geplanten Änderung ab. Ein Zeitablauf liefert keinen gültigen Teilbeleg.

## Gesteuerter Paper-Betrieb ab Etappe C

Der reguläre Empfänger prüft bei gebundener Studie das zusätzliche Objekt `operations` und den vorab gesetzten Stichtag `measurement_from_ns`. Ein vorhandenes Manifest ohne diese Angaben ist vor einem späteren Betriebswechsel neu zu beurteilen und durch den zuständigen Betreiber zu binden. Bestehende Journale bleiben an ihre ursprünglichen Programmstände gebunden. Ein Release ohne Studie behält seine eigenen Regeln.

| Feld in `operations` | Einheit und Wirkung |
|---|---|
| `delivery_s`, `preparation_s` | Positive ganze Sekunden für das Eintreffen des Termins und die Vorbereitung. Die Summe muss kleiner als die zulässige Altersgrenze sein. |
| `max_age_s` | Für den regulären Studienempfänger genau 3.600 Sekunden. Manifest, Empfängerjournal und Lieferkontrolle müssen übereinstimmen. |
| `checkpoint_age_s` | Maximal zulässiges Alter des unabhängigen Statusbelegs in ganzen Sekunden. |
| `renew_before_s` | Positiver Vorlauf für die Anforderung einer Erneuerung, kleiner als das zulässige Belegalter. |
| `budget` | Getrenntes privates Verzeichnis auf dem Rechner. Alle teilnehmenden Studien müssen dasselbe Verzeichnis verwenden. |
| `bytes_per_block` | Vorab veranschlagte positive ganze Bytes je Block für `root`, `receiver`, `requests`, `owner`, `inbox`, `checkpoints`, `budget` und bei gebundener Lernablage auch `learning_store`. |

### Kalender und gemeinsame Kapazität

Für V3 muss die Auswahl in Slot 5 spätestens zum registrierten Messbeginn möglich sein. Der Messbeginn ist das geplante Ende abzüglich der wirtschaftlichen Messdauer. Der Kalender zieht Lieferzeit und Vorbereitungszeit von dieser Grenze ab. Die volle Slotdauer und die Abschlussreserve müssen in beide Fenster passen. Die Prüfung gilt auch bei der Auswahl von Folgeangeboten.

Im Standardmodus ordnet der [Kalender](termine.py) jedem Fenster den ersten und letzten passenden Solltermin um 16.23 Uhr UTC zu. Er prüft die volle Slotdauer, die zeitliche Trennung und den Zahlungstermin auch unter Berücksichtigung der vorgesehenen Verzögerungen. Für 31 reguläre Paare müssen mindestens 62 Tageslieferungen möglich sein. Die tatsächliche Laufkennung, der Branchstand und die ursprüngliche Startfrist werden beim Empfang erneut geprüft. Bei einem Verbindungsfehler der Terminabfrage kann der Empfänger offene lokale Belege einsammeln. Er erstellt dabei weder eine neue Registrierung noch einen neuen Ausführungsauftrag.

Die [Ressourcenprüfung](ressourcen.py) addiert die geplanten Zuwächse aller teilnehmenden Studien je Dateisystem. Unter exklusiver Sperre schreibt und prüft sie zuerst den vollständigen Buchungsstand in der Datei `committed.json` im Unterverzeichnis `reservations-v1`. Danach aktualisiert sie die Ansicht `allocations.json` im Budgetverzeichnis. Fehlt die Ansicht oder zeigt sie einen erkennbaren Vorzustand, meldet die Leseprüfung `LEDGER_REPAIR`. Die nächste schreibende Prüfung stellt sie vor der Zulassung wieder her. Ein widersprüchlicher Bestand, ein beschädigter Hauptbeleg oder ein Altbestand mit alleiniger `allocations.json` erfordert einen Abgleich mit den Studienjournalen. Ein gemeinsam verlorenes oder zurückgesetztes Budgetverzeichnis lässt sich aus sich selbst nicht rekonstruieren.

Die ganze Schätzung bleibt bis zum bestätigten Studienende gebunden. Eine verwaiste Reservierung bleibt zur Klärung bestehen. Andere Programme können weiter Platz verbrauchen. Die Schreibkontrollen, die verlustfreie Archivierung abgeschlossener Blöcke und die Vorsorge für Abbruchbelege gelten zusätzlich. Es findet keine automatische Löschung von Originalmessungen statt.

### Optionaler lokaler Forschungstermin

Die Einstellung `operations.signal` fehlt im bisherigen Manifest oder hat den Wert `github`. Die Alternative `study_clock_v1` erfordert vor Studienbeginn ein eigenes gebundenes Manifest und zusätzlich `study_clock` mit demselben Wert im ausdrücklich genehmigten Paper-Release. Der [Empfänger](../scheduled_test_slots_v1/__main__.py) verwendet seine bestehende Abfrage. Es entsteht kein weiterer Dienst. Bei unverändertem Hauptstand versorgt der GitHub-Termin weiterhin die ausgewählten Entwicklungsrollen 1 und 2. Die lokale Forschungsuhr bedient ausschließlich die gerade fällige Rolle 4 oder 5. Slot 3 bleibt ausgeschlossen.

Der [Kalender](termine.py) wählt im signierten Fenster die erste volle Unix-Sekunde, für Paper frühestens das geplante Ende abzüglich der Sitzungsdauer. Danach gibt es im Abstand der Annahmefrist weitere mögliche Termine innerhalb desselben Fensters. Jeder Termin muss noch Zustellung, Vorbereitung und die gesamte Sitzung erlauben. Für Paper muss der Start strikt vor Funding liegen. Beim Festlegen von `delivery_s` sind Abfragetakt, Netzlaufzeit und Last einzurechnen. Ein zu kurzer Vorlauf kann zu einer Lücke führen.

Die [Forschungsuhr](forschungszeit.py) nimmt nur den gerade erreichbaren Termin bis einschließlich seiner Zustellgrenze an. Sie speichert Sollzeit und tatsächliche Empfangszeit in Nanosekunden getrennt. Die Sitzungskennung verwendet den Bereich ab 2^51 bis ausschließlich 2^52. Der Plan bindet den vollständigen Digest des Empfangsbelegs. Beleg, Reservierung, Rollenauswahl und Aufträge werden in derselben SQLite-Transaktion geschrieben. Eine Wiederholung prüft die gespeicherte Zuordnung. Nur die bereits geregelte einmalige Ersetzung einer abgelaufenen, nie vorbereiteten Zustellung bleibt zulässig. Keine Wiederholung ersetzt einen fehlenden Messpunkt. Die Anzahl der Termine ist keine effektive Stichprobengröße.

### Fortsetzung auf dem ursprünglichen Forschungsstand

Ein Wechsel von main sperrt auch im lokalen Modus standardmäßig neue Starts. Der Betreiber kann für eine bereits registrierte, offene und reservierte Studie eine eng begrenzte Ausnahme im bestehenden lokalen Plan hinterlegen. Der Schlüssel in `research_continuations` ist der exakte neue Hauptcommit. Der Eintrag ist vollständig festgelegt.

| Feld | Bindung |
|---|---|
| `scope` | `CONTINUE_EXISTING_STUDY_V1` |
| `revision`, `main` | Unveränderter Forschungscommit und geprüfter neuer Hauptcommit |
| `study`, `release` | Aktueller Programmdigest und kanonischer Digest des vollständigen bisherigen Release-Eintrags |
| `expires` | Absolute Unix-Sekunde, spätestens beim Ablauf des lokalen Plans |
| `compatibility`, `safety` | Ausdrückliche Betreiberbewertung `REVIEWED` und `APPROVED` für genau dieses Paar |

Die fachliche Kompatibilitäts- und Sicherheitsbewertung obliegt dem Betreiber. Der Empfänger prüft zusätzlich die lokale Git-Abstammung, den sauberen Checkout, dessen eigene Laufzeit, Paket, Manifest, Pausen, Ressourcenzuordnung und Studienzustand. Ein fehlendes Git-Objekt sperrt die Fortsetzung. Eine neue Hauptrevision braucht eine eigene Bewertung. Bei Rücknahme der Ausnahme bleibt der bisherige Fristablauf mit dokumentierter Lücke zuständig. Laufende Sitzungen unterliegen weiter ihren bisherigen Schutzmechanismen.

Der Wechselpfad lässt ausschließlich die registrierte Studie auf dem bisherigen Stand fortschreiten. Er kann weder Folgeprogramme registrieren noch neue Entwicklungs-, manuelle oder Testnet-Aufträge erteilen. Nach N5 und vor dem Start vergleicht der Empfänger den Hauptcommit vor und nach der Journal- und Checkpoint-Prüfung. Bei einem Wechsel oder einer fehlenden Antwort bleibt der Start gesperrt. Nach der letzten Abfrage prüft er den lokalen Plan, die Pause, die Gültigkeitsfristen der Belege und das Startfenster erneut. Eine spätere Änderung zwischen letzter Prüfung und tatsächlichem Start bleibt möglich. Die installierte Lieferkontrolle und die allgemeinen Lernprozesse prüfen weiter den aktuellen Hauptstand. Eine dort gemeldete Abweichung bleibt sichtbar. Ein tatsächlicher Releasewechsel erfordert weiterhin Abschluss, Buchungsfreigabe und erneute Prüfung durch die Steuerung.

### Originalnachweis für neu aufgenommene Studien

Neue Betriebsstudien benötigen das signierte Schema `study.originals.v3`. Der Marktvertrag bleibt `study.market.v2`. Unter `originals` stehen genau `schema`, `market`, `events`, `captures`, `capture_bytes`, `packet_bytes`, `shadow_bytes` und `finish_ns`. Alle sechs Grenzen sind positive ganze Zahlen. Jede Paper-Aufnahme einschließlich Eröffnung und Teilversuchen zählt. Die Ereigniszahl einschließlich END darf die Zahl der Aufnahmen nicht übersteigen. Das Budget schließt die zusätzlichen Originale ein. `shadow_bytes` begrenzt das Sitzungsbündel und die Lesezugriffe je Quelle. Die Terminprüfung zieht `finish_ns` als genehmigte Abschlussreserve von der spätesten Startzeit ab. Der Betreiber muss die Reserve unter der vorgesehenen Last belegen. Eine alte Studie behält ihre Versionsbindung. Eine V3-Folgestudie darf den Originalvertrag nicht zurückstufen.

#### Lieferfolge und Herkunft

1. Die externe Rolle `assessor` verwendet [precommit und supply](../../../src/experiments/double_play_study_provenance_v3.py) und das eigene Verzeichnis `owner&#47;measurements`. Vor Erzeugung des jeweiligen Laufs veröffentlicht sie einmalig `basis` mit Vergleichsauftrag, Gruppe und Kenntniszeit, für Slot 5 zusätzlich mit Regime. Für Slot 4 entsteht die Basis durch Nachrechnung des vorab bestimmten Punktmodells auf dem gemessenen Entwicklungsergebnis. Die Modellkennung bindet Modellversion und Methode. Die Studienregistrierung bestimmt das Fenster. Der getrennte Vergleichsauftrag bindet den zugehörigen Studienstand. Die Adressen enthalten Studie, Block, Slot, Fenster und Art. Erst die späteren Messungen enthalten die Sitzung.
2. Der Host hält im vorhandenen Auftragsjournal während PREPARING die einmalige Auswahl fest. Der Produzent liest die Buchung einschließlich zulässiger Ersatzlieferungen, die Zeitquelle, die Konfiguration und die beiden N5-Referenzen. Beide UTC-Grenzen sind inklusive. Die Studienbindung vor dem Start ist noch kein Startbeleg. Der tatsächliche Start benötigt anschließend die passende Dispatchzeit, das Sitzungsprofil und die Originalzuweisung.
3. Bei `serve_producer` mit `source=None` lädt der Archivleser beide Vergleichsvarianten vor der Entscheidung. Die externe Rolle liefert für `decision` die versiegelte Beobachtung mit Fall, Markt, Quote-Prognose und Schutzantwort. Der Leser bindet den ersten typisierten Exit der Sitzung an das Entscheidungsjournal, den Marktzeitpunkt und die nativen Buchmengen aus der Originalantwort. Eine verpasste Entscheidung kann nicht durch eine spätere ersetzt werden. Vergleich und Zeuge müssen vor dem Stichtag feststehen.
4. Für `start` und `target` sind zwei separate signierte Rohantworten des öffentlichen GET für den Markpreis erforderlich. Der Leser vergleicht Instrument, Abfrage, Status, exakte Ereigniszeit in Millisekunden, Originalbytes, Prüfsumme, Kenntnis, Gültigkeit und Finalitätsbestätigung. Die Startantwort muss vor dem Ziel veröffentlicht sein. `protection` bindet die Referenz an genau diese Entscheidung. Ein fehlender Tick, eine fehlende Schutzbestätigung oder ein abgebrochenes Bündel erlaubt keine Aufwertung. Die vollständige Sitzungsprüfung muss genau die vorher gebundene Entscheidung wiederfinden. Die äußere Kenntniszeit muss auch den Abschluss umfassen.
5. Der Lieferant signiert die rekonstruierten Originale. Die getrennte Prüfstelle und der Controller öffnen die Quellen erneut. Identische Wiederholung behält den ersten Beleg. Eine abweichende Wiederholung blockiert. Vor der ersten Zustellung kann die Brücke bei fehlenden Daten im Fenster warten. Nach Annahme blockiert ein Verlust des Originals auch das erneute Lesen des Journals.

Diese Schnittstellen installieren keine Dienste. Die unabhängige Quelle muss die tatsächlichen Antworten und deren Finalität liefern. Weder die Signatur noch ein lokaler Test belegen die Verfügbarkeit exakter Markpreise im späteren Betrieb. Eine Beobachtung erteilt keine Handelsfreigabe.

Für den geplanten Paper-Slot 5 bleiben die erste Ablage und abgebrochene Versuche erhalten. Die für die Studie beobachtete Aufnahme bindet vor der Ergebnisrückmeldung das Profil, das Empfangsprotokoll, alle 13 wirksamen Quellen des unterstützten Funding-Profils, die Beobachtungszeit und gegebenenfalls die Voraufnahme. Ein abweichender zweiter Inhalt, eine Sperre oder eine unvollständige Aufnahme verhindert die Annahme. Der Prüfer liest die signierten Originale und die Rohquellen auch bei einer wiederholten Zustellung und nach Verdichtung erneut. Plan, bestätigte Buchung und WAIT werden erst beim Rücklesen des jeweiligen Ergebnisses abgeglichen. Der alte Studienstand bleibt seiner gebundenen Implementierung zugeordnet. Historische Daten ohne diese Belege erlangen durch die neue Version keine zusätzliche Freigabe.

### Externe Datenlieferung und Prüfstelle

Der unabhängige Lieferant veröffentlicht mit [originale.publish](originale.py) eigene signierte Datensätze im Unterverzeichnis `originals` von `owner`. Die Adresse bindet Studie, Journalstand und Art. Auswahl und Shadow enthalten die jeweiligen Originaldaten der laufenden Sitzung. Ein Modellrahmen enthält die Referenz `ref` und das vorliegende Modell `model` mit Entscheidungsart, Kennung, Ziel, Zeitbezug und Quelle. Die Quelle bindet die Referenz und die Prüfsummen der Marktaufnahmen. Der Leser öffnet das Marktarchiv, bildet die Paper-Beobachtung mit dem regulären Rechenweg neu und vergleicht den vollständigen Inhalt. Nur die beiden technischen Zeitstempel der Übermittlung und des Abschlusses stammen aus der Nachricht und müssen innerhalb der geprüften Zeitfolge liegen.

Für Paper 5 prüft der Studienleser Funding aus der ursprünglichen GET-Antwort oder der bestätigten WebSocket-Nachricht. Beim Start rekonstruiert er die Wahl anhand des gebundenen Profils. Wählt Paper später einen früheren GET derselben Sitzung, enthält die Referenz zusätzlich `funding` mit der Wahl und ihrer Beobachtungszeit sowie `selected_receipts` mit der Prüfsumme des früheren Empfangsprotokolls. Beim erneuten Lesen müssen beide Quellen und der tatsächlich genutzte Funding-Wert übereinstimmen. Eine gesperrte Aufnahme scheidet aus. Die Lesbarkeit allein belegt keine Verwendung. Der Beobachter vergleicht den Marktbeleg und prüft das zugehörige Paper-Ergebnis bei der Rückmeldung und beim Abschluss. Bei beobachteten WAIT-Ergebnissen hält der Paper-Prozess die tatsächlichen Quellprüfsummen direkt im Ergebnis fest. HOLD und END benötigen diesen Beleg. Früheren Ergebnissen ohne Prüfsummen wird keine Verwendung nachträglich zugeschrieben.

Für beide Rollen gibt es [betrieb.supervise_role](betrieb.py). Der unabhängige Betreiber übergibt jeweils eine eigene Kampagne, die Rolle, die rollenbeschränkte Signaturfunktion, eine lokale Freigabeprüfung für Rolle, Studie und Revision sowie ein Stoppsignal. Die Freigabeprüfung muss einen lokalen Entzug einschließlich Pause weiterreichen. Die Rollen erhalten keine gemeinsamen privaten Schlüssel. Je Rolle ist nur ein Aufseher im jeweiligen Rollenordner zulässig. Bei E/A- und SQLite-Betriebsfehlern werden Wartezeiten und höchstens drei Fehler innerhalb einer Stunde berücksichtigt. Bei ungültigen Belegen bleibt eine fachliche Klärung erforderlich. Ein vollständiger Prozessabsturz benötigt die externe Prozessverwaltung.

Die Prüfstelle bewahrt im Unterverzeichnis `reviewer-copies` von `owner` eine unveränderte signierte Kopie auf. Beim Verlust der Zustelldatei werden der aktuelle Auftrag, die Frist und die Vertragsgrundlage vor erneuter Veröffentlichung geprüft. Bei beschädigter Datei oder anderer Antwort bleibt der Zustand sichtbar. Die Aufsicht prüft ausstehende Lieferung, Bestätigung und Phaseneinstufung getrennt von den Lebenszeichen.

### Vertrag und Folgeauftrag

Die Belegdatei `<Kennung>.json` im Verzeichnis `checkpoints` verwendet im gesteuerten Betrieb die signierte Gruppe `checkpoints` der Rolle `assessor`. Er enthält `study`, `digest`, `at_ns` und `expires_ns`. Der Digest bezieht sich bei Studien auf den aktuellen Status des Ausstellers. Bei einem separat zugelassenen Modellvergleich gilt weiterhin dessen gebundene Kennung. Der Empfänger fordert die Erneuerung rechtzeitig im Unterverzeichnis `renewal` von `requests` an. Er darf keine Laufzeit verlängern.

Nach einem Abschluss ist entweder ein vollständig signierter Entwurf in `drafts` oder ein signiertes Angebot der Mandatsrolle in `offers` zulässig. Beide nutzen die Adresse der Folgeanforderung. Das Angebot enthält deren Digest `demand`, eine fachlich vorgegebene Vorlage `template` mit leeren Messfenstern und einen Vorrat `pairs` aus `block` und `window`. Der Kalender wählt zeitlich getrennte, ausreichend lange Paare aus. Die Vorgängerbindung, der festgelegte Risikomaßstab, die externe Freigabe des neuen Programms und der Auftrag gelten weiter. Ein zweiter abweichender Kandidat für denselben Abschluss wird gesperrt. Die Datei `followup-wait.json` dient der Anzeige. Sie erteilt keine Freigabe.

### Ersteinrichtung und Diagnose

Der Einstieg `./scripts/pt -B -m scripts.ops.autonomy_control_v1.betrieb` erwartet Paketpfad, Revision, Paketdigest und den stabilen Steuerungscheckout. Er vergleicht den gebundenen Stand und die Zielpfade. Mit `--stage` kann er einen getrennten, inaktiven Dateisatz einschließlich beider Aufsichtsvorlagen erzeugen und zurücklesen. Im vollständigen Paketsatz ist die Testnet-Vorlage enthalten. Die aktive Paper-Rollenliste schließt Testnet aus. Eine pauschale Installation aller Vorlagen ist unzulässig. Das Werkzeug schreibt keine Betriebsfreigabe, installiert keine Dienste und verändert keine Pause.

Der allgemeine Abbruchstatus des Paper-Beobachters bleibt erhalten. Das zusätzliche Feld `diagnosis` sichert den eingegrenzten Fehlercode, die betroffene Phase und Komponente, den Vorgängerkopf, die Zeit und die vorgesehene Gegenprüfung. Es wird in der Folgediagnose berücksichtigt. Ein abgebrochener Versuch bleibt eine Lücke, ein auswertbarer Verlust bleibt ein wirtschaftliches Ergebnis.
