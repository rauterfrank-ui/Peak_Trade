# Lokale Betriebsautonomie für Shadow und Paper

Dieses Modul erweitert den [regulären Empfänger](../../../docs/ops/runbooks/SCHEDULED_TEST_SLOTS_V1.md).
Ein Checkout und ein Forschungsergebnis erteilen keine Startrechte. Das Modul installiert keine Agenten.
Bei einer Inbetriebnahme bleiben der bestehende Betriebsvertrag, die lokalen Freigaben, der Schutz vor Doppelstart und die beiden Pausen maßgeblich.

## Paket und Steuerung

* Die Option `--paper-only` des Paketbauers verankert die Auswahl 1, 2, 4 und 5 im Paket und die Pflicht zur erneuten Freigabeprüfung in der Umgebung des Empfängers. Der Paketbau verlangt einen sauberen, zugelassenen Hauptstand und ein geprüftes Vorgängerpaket. Er liefert einen Paketfingerabdruck und den Fingerabdruck der zu ersetzenden Dateien. Der Testnet-Eintrag ist in neuen Paper-Paketen ein deaktivierter Platzhalter ohne Zeitplan.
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

Für V3 und V4 muss die Auswahl in Slot 5 spätestens zum registrierten Messbeginn möglich sein. Der Messbeginn ist das geplante Ende abzüglich der wirtschaftlichen Messdauer. Der Kalender zieht Lieferzeit und Vorbereitungszeit von dieser Grenze ab. Die volle Slotdauer und die Abschlussreserve müssen in beide Fenster passen. Die Prüfung gilt auch bei der Auswahl von Folgeangeboten.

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

Neue Betriebsstudien benötigen das signierte Schema `study.originals.v4`. Der Marktvertrag bleibt `study.market.v2`. Die gemeinsame Grundlage von V3 und V4 umfasst `schema`, `market`, `events`, `captures`, `capture_bytes`, `packet_bytes`, `shadow_bytes` und `finish_ns`. Alle sechs Grenzen sind positive ganze Zahlen. Jede Paper-Aufnahme einschließlich Eröffnung und Teilversuchen zählt. Die Ereigniszahl einschließlich END darf die Zahl der Aufnahmen nicht übersteigen. Das Budget schließt die zusätzlichen Originale ein. `shadow_bytes` begrenzt das Sitzungsbündel und die Lesezugriffe je Quelle. Die Terminprüfung zieht `finish_ns` als genehmigte Abschlussreserve von der spätesten Startzeit ab. Der Betreiber muss die Reserve unter der vorgesehenen Last belegen. Eine alte Studie behält ihre Versionsbindung. Ein Folgeprogramm darf den Originalvertrag nicht zurückstufen. Für den autonomen Paper-Pfad verlangt V4 zusätzlich `paper`. Eine ältere Studie bleibt an ihren ursprünglichen Programmstand gebunden.

Die [Kapazitätsprüfung](../../../src/experiments/double_play_study_originals_v2.py) zählt auch temporäre Dateien. Je Datei gilt der größere Wert aus logischer Größe und belegten Blöcken. Vor der Freigabe prüft sie Dateikennung, Größe, Blockbelegung und Verzeichnisse erneut. Ändert sich der Bestand während der Veröffentlichung, beginnt die Zählung für die ganze Sitzung von vorn. Verschwindet ein temporärer Name oder sieht der Leser kurzzeitig zwei Hardlinks, muss er dieselbe Datei im selben Ordner als einfach verknüpfte JSON-Datei wiederfinden. Die Prüfung der Pflichtoriginale und die freie Speicherreserve bleiben eigenständige Bedingungen.

Es gibt höchstens vier Durchgänge insgesamt. Ab der ersten erkannten Instabilität stehen für die Wiederholungen zusammen bis zu 100 Millisekunden zur Verfügung. Eine frühere Peer-Frist bleibt verbindlich. Bei fortlaufenden Änderungen sperrt die Prüfung mit `STUDY_ORIGINAL_STORAGE_UNSTABLE`. Der Reviewer gibt dann für diese Anfrage keine Bestätigung aus. Im nächsten Durchlauf ermittelt er den aktuellen Journalstand erneut. Das ursprüngliche Zeitfenster bleibt verbindlich. Fehlt der Nachweis der Veröffentlichung in einem stabilen Bestand, meldet sie `STUDY_ORIGINAL_STORAGE_PUBLICATION`.

Bei `CapacityUnstable` bleibt der Produzent im selben Prozess. Er prüft Journalstand und Originale erneut. Die Wartezeit beginnt bei 20 Millisekunden und verdoppelt sich nach jedem Fehlschlag. Maßgeblich sind die verbleibende Anfragefrist und eine gegebenenfalls frühere Peer-Frist. Nach höchstens acht instabilen Prüfungen einschließlich der ersten sperrt er diesen Studien- und Journalstand. Zwischenerfolge, neue Dateisignale und ein vorübergehend fehlender Journalstand setzen den Zähler nicht zurück. Während der Sperre beobachtet er den Journalstand ohne neue Kapazitätsprüfungen, Signaturen oder Lebenszeichen. Bei Fortschritt prüft er den neuen Stand eigenständig. Der Zähler lebt in der laufenden Produzenteninstanz. Die getrennte Neustartgrenze der Rollenaufsicht bleibt bestehen. Speicherüberschreitungen, fehlerhafte Belege und Widerrufe bleiben sperrend.

Bei V4 muss nach dem regulären Slot 5 mindestens die größere der beiden Zeiten im Fenster verbleiben. Maßgeblich sind die signierte Abschlussreserve `finish_ns` und die konfigurierte Transportfrist `timeout` in Sekunden, auf volle Nanosekunden aufgerundet. Beide laufen gleichzeitig. Ein kürzerer Transport verlängert die zulässige Verarbeitung nicht. Die [Planung](termine.py) verwirft ungeeignete Fenster auch bei der Folgeauswahl. Die [Vorbereitung](studien.py) prüft die Restzeit erneut. Der Beobachter prüft den tatsächlichen Start aus `window.json` vor dem ersten Studienereignis. Fehlt dann Zeit, stoppt die Studie mit `PAPER5_STUDY_FINISH_RESERVE`. Die Fristen und der unabhängige Paper-Schreiber bleiben unverändert.

#### Paper 5 mit selbstständiger Rahmenberechnung

Vor der Registrierung erstellt der Mandatsgeber mit [prepare](../../../src/experiments/double_play_study_frame_v4.py) das versiegelte Paket für `originals.paper`. Es enthält die vorab zugelassenen Episoden aus Slot 2, die Kontraktspezifikation, das gebundene Entwicklungsergebnis aus Paper 2 und `delay_ms`. Nur vollständig belegte Trainingsfälle vor dem Stichtag aus den dafür reservierten Gruppen kommen infrage. Die Prüfung rekonstruiert den Modellstand aus diesen Eingaben. Das Shadow-Modell in `request.model` und ein optionaler Methodenvergleich bleiben eigenständig.

Der feste Vergleichsschätzer mittelt pro Zielrichtung die bekannten Nettoanteile von TURN gegenüber CLOSE einschließlich der Nullen. Der Betrag in der Kurswährung ergibt sich aus dem Mittelwert mal absoluter Zielmenge, Kontraktgröße und Markpreis. Die Kontrolle dreht weiter. Bei positivem Wert dreht auch der Kandidat, andernfalls schließt er und pausiert. Fehlt die passende Historie, bricht der Vergleich mit `PAPER5_STUDY_NO_SIDE_HISTORY` ab. Die unabhängigen Ergebnisse verändern den Schätzer nicht.

Vor der Erzeugung des Laufs ergänzt der Assessor die Slot-5-Basis um `protection` aus `authorization`. Die signierte Festlegung bindet den Paper-Stand, Auftrag, Risikoregel, Regime und die zulässigen Aktionen je Arm. Die Vorbereitung lädt beide Regeldateien vor dem ersten Buch. Bei OPEN und EXIT hält der reguläre Schreiber die beabsichtigte Änderung vor dem Fill fest. Ein WAIT vor der Eröffnung bleibt im regulären Protokoll. Ein späterer HOLD erfordert einen zurückgelesenen WAIT mit allen Quellen. Nur eine eigene, vor dem Ende reservierte Aufnahme kann END belegen.

Der Standardlieferant in [serve_producer](pruefung.py) mit `source=None` rekonstruiert den Rahmen aus dem Journalstand und den Originalen. Die Anfrage wählt den Vorgang aus. Der Lieferant darf aus ihr weder Schätzwert noch Schutzzusage übernehmen. Die Bestätigung muss vor dem Vergleichszeitpunkt, vor Fälligkeit, vor Verfall der Frische und innerhalb der Transportfrist eintreffen. Der reguläre Schreiber prüft seine eigene Frist erneut. Der Beobachter darf keine Handelsanweisung an den Schreiber zurückgeben.

Bei `FUNDING_BOOKED` erhält jede Zahlung einen Verweis auf die Buchungsaufnahme. Entscheidet der Schreiber im selben Poll erneut, liegt der Zahlungsbeleg in `funding-result.json`. Die folgende Entscheidung behält `result.json`. Der Beobachter bindet den Zahlungsbeleg vor einer Umkehr und prüft beim Rücklesen auch, welche Datei die Zahlung belegt hat. Beim nächsten zulässigen Schritt prüft der Leser diese Aufnahme samt Ergebnis, Journal, Historie, finaler Markkerze und allen drei ursprünglichen Prüfsummen. Eine spätere GET-Antwort darf andere Bytes haben. Bei mehreren Zahlungen im selben Poll endet die Studie mit `PAPER5_STUDY_MULTIPLE_SETTLEMENTS`. Damit wird kein gekürzter Vergleich angenommen.

Fehlt im gesamten Fenster eine EXIT-Entscheidung, endet die Studie mit `PAPER5_STUDY_NO_CAPTURE`. Ein vorhandenes EXIT mit verspätetem Vergleichsbuch wird nach den bestehenden Messregeln ausgewertet. Das Journal unterscheidet den fehlenden Vergleich vom technischen Ausfall. Schaltet der Empfänger das Journal während der erneuten Prüfung einer bereits beantworteten Anfrage weiter, lesen die unabhängigen Prozesse beim nächsten Durchlauf den aktuellen Stand. Eine veraltete Anfrage löst keine weitere Unterschrift aus.

Die fünf zusätzlichen Belegarten nutzen die exklusive Veröffentlichung mit Dateisynchronisation, atomarer Umbenennung ohne Überschreiben und Verzeichnissynchronisation. Bei einem Abbruch vor der Umbenennung kann eine temporäre Datei liegen bleiben. Sie gilt weder als Beleg noch als Freigabe. Ein identischer Schreibversuch kann eine ungewisse Veröffentlichung bestätigen. Abweichende Inhalte scheitern.

Die Journalprüfung bindet das Programm und prüft das Modell einmal je Rücklesung. Sie prüft jeden Eintrag mit seinem historischen Kontext und gleicht vor der Rückgabe die Programmkennung und die neu gelesene Regel nochmals ab. Wiederholte Prüfungen öffnen die Originale erneut. Innerhalb eines Prozesses sind frühere Berechnungen nur bei gleichen Eingaben wiederverwendbar. Das abgeschlossene Shadow-Bündel wird einschließlich der Dateiinhalte erfasst. Ein einfacher Marktbeleg erfordert das aktuelle Profil, die Zuweisung, die Liquiditätsregeln, die Quittungen, die Beobachtung und die Prüfsummen aller Antworten. Bei früherer Funding-Auswahl, verworfenem Versuch, Eröffnung oder Kerzenvorgänger wird der vollständige Pfad erneut durchlaufen. Die abschließende Quellenprüfung rekonstruiert jeden Markt. Die Signaturprüfung unveränderter Archivdokumente ist an die vollständigen Bytes und den öffentlichen Schlüssel gebunden. Aktuelle Freigaben, Widerrufe und Fristen werden weiterhin geprüft.

Die Speicherplanung umfasst die zusätzlichen Belege. Ein Kaltstart öffnet die Originale auch für verdichtete Einträge. Fehlende Originale angenommener Schritte dürfen nicht erneut erzeugt werden. Der Betrieb benötigt einen eigenen Zeitnachweis unter der angemeldeten Last einschließlich Abschlussreserve. Eine erfolgreiche lokale Simulation erteilt keine Betriebsfreigabe.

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

Der Einstieg `./scripts/pt -B -m scripts.ops.autonomy_control_v1.betrieb` erwartet Paketpfad, Revision, Paketdigest und den stabilen Steuerungscheckout. Er vergleicht den gebundenen Stand und die Zielpfade. Mit `--stage` kann er einen getrennten, inaktiven Dateisatz einschließlich beider Aufsichtsvorlagen erzeugen und zurücklesen. Der Dateisatz enthält den deaktivierten Testnet-Platzhalter. Die aktive Paper-Rollenliste schließt Testnet aus. Eine pauschale Installation aller Vorlagen ist unzulässig. Das Werkzeug schreibt keine Betriebsfreigabe, installiert keine Dienste und verändert keine Pause.

Der allgemeine Abbruchstatus des Paper-Beobachters bleibt erhalten. Das zusätzliche Feld `diagnosis` sichert den eingegrenzten Fehlercode, die betroffene Phase und Komponente, den Vorgängerkopf, die Zeit und die vorgesehene Gegenprüfung. Es wird in der Folgediagnose berücksichtigt. Ein abgebrochener Versuch bleibt eine Lücke, ein auswertbarer Verlust bleibt ein wirtschaftliches Ergebnis.

## Vollständigkeit einer abgeschlossenen Studie

Der Forschungsbericht `double_play_research.v2` trägt den versiegelten [Fensternachweis](../../../src/experiments/double_play_study_coverage_v1.py) unter `coverage`. Die bisher archivierten Berichte bleiben an ihren ursprünglichen Programmstand gebunden. Die Blockliste folgt dem registrierten Kalender. Sie unterscheidet abgelehnte Planung, nicht erreichte Fenster, Ablauf vor Bindung, Unterbrechung und erfolgte Prüfung. Ein technisch beobachtetes Primärpaar gehört zur fachlichen Richtungsdeckung, wenn der Block im vom Kriterienverfahren angerechneten Präfix liegt. Ohne zugehörige Modellmessung ist die Richtungsdeckung nicht anwendbar. Verluste, frühere Stopps und ungünstige Vergleiche bleiben erhalten.

Die [Lieferbilanz](lieferungen.py) verbindet den Studienabschluss mit den Zeitmarken, abgewiesenen Zustellungen, ursprünglichen Jobs und etwaigen zulässigen Ersatzjobs beider Slots. Die Datenbank des Empfängers hält die erste Bilanz je Studie fest. Der Empfänger veröffentlicht die geprüfte Kopie unveränderlich im Anforderungsverzeichnis. Der Bezug im Folgebedarf enthält die Adresse und die Prüfsumme. Ein abgelaufenes Fenster ohne Empfang belegt keinen bestimmten technischen Ausfall. Ein verpasster V4-Paper-Termin darf weder zeitlich verschoben noch nachgeholt werden.

Der [Folgebedarf](folge.py) enthält unter `coverage` die geprüfte Tabelle mit Zellen für Regime und Richtung. Die vorgesehene Gesamtzahl und die Mindestzahl unterschiedlicher Ergebnisse je Methodenvergleich bleiben eigenständige Größen. Das Angebot muss den vollständigen Bedarf bestätigen. Regime und Richtung künftiger Beobachtungen bleiben offen. Die Auswahl prüft die Kennungen im gesamten Angebot und verwendet bei gleichem Ende den Shadow-Beginn und die Paarprüfsumme. Die Sperrfrist beginnt frühestens am letzten geplanten Elternende und berücksichtigt die aktuelle Uhr. Ein fester Entwurf wird niemals gekürzt. Fehlende Phasensieger und fehlende Richtungen bleiben getrennte Sperrgründe, auch wenn beide gleichzeitig vorliegen.

Die [Nachfolgerhistorie](../../../src/experiments/double_play_study_successor_v1.py) liegt in derselben Datenbank wie die Registrierung. Ein abgelaufener Vorschlag mit Auftrag oder verknüpftem Nachfolger führt zu `WAIT_WITHDRAWAL`. Nur die Mandatsrolle kann unter `withdrawals` einen Widerruf mit der bisherigen Kindkennung als Adresse ablegen. Er benötigt `study` und `head` des Elternprogramms, `report`, `child`, die Prüfsumme des alten Auftrags als `order`, `round` (anfangs null), `decision=REVOKE_UNREGISTERED` und `authority=NONE`. Die Überprüfung verlangt einen nachweislich unverbrauchten Bericht und schließt bereits registrierte Kinder aus. Nach einem zulässigen Verfall erhält die neue Anforderung die Prüfsumme des Verfalls als `round`. Die ursprünglichen Dateien bleiben unverändert. Eine neue Messreihe braucht einen neuen signierten Auftrag und eigene unbenutzte Fenster. Keine dieser Meldungen erteilt Handelsrechte.

## Prospektive Verbundprüfung der lokalen Forschungsuhr

Für neu zugelassene V4-Betriebsstudien mit lokaler Uhr gilt zusätzlich der [Zeitvertrag](../../../src/experiments/double_play_study_timing_v1.py) `study.timing.v1`. Das signierte Programm enthält unter `originals.timing` den Schemawert in `schema`, den Digest des signierten Messinhalts in `evidence` und folgende Zeitspannen in ganzzahligen positiven Nanosekunden.

| Feld | Inhalt |
|---|---|
| `dispatch` | Bestätigung der Auswahl bis zum tatsächlichen Start einschließlich letzter Prüfung |
| `capture` | Start bis zur ersten zwingenden Marktaufnahme |
| `first_capture_ns` | Späteste erste Beobachtung relativ zum unveränderlichen wirtschaftlichen Beginn S |
| `shadow_commit` | Start bis zum unabhängigen Zeugnis einschließlich Entscheidung, Empfang und Journalschreiben |
| `shadow_finish` | Geplantes Ende bis zur abgeschlossenen unabhängigen Prüfung einschließlich Überhang, Archiv, Übergabe und Wiederlesen |
| `guard_ns` | Zusatzreserve über dem jeweils längsten gemessenen Ablauf |

Vor der Mandatserteilung übergibt die unabhängige Messrolle ihre Originalmessungen über `publish` im Zeitvertrag. `source` bindet den Digest des extern aufzubewahrenden Lastprotokolls. `samples` enthält je eine vollständige Messreihe für `cold` und `concurrent` mit allen in `PHASES` festgelegten Zeitpunkten. Die Rolle muss echte kalte Leser, konkurrierende Arbeit, Last, Datenumfang und eine gemeinsame Zeitbasis nachweisen. Der Empfänger prüft Signatur und Inhalt der Messreihe, Version, Transportzeit, Archivgrenze, Reihenfolge, Dauer und Reserve. Die unabhängige Prüfung der tatsächlichen Messbedingungen und des externen Lastprotokolls bleibt Voraussetzung einer gesonderten Erprobungsfreigabe. Die [synthetischen Tests](../../../tests/ops/test_prospective_study_v1.py) liefern keine Betriebsparameter.

Die Auswahl muss spätestens zu S erfolgt sein. Der frühestmögliche Zeitpunkt für ihre Bestätigung ist S. Die [Planung](termine.py) berechnet die Startgrenze separat. Nach Zustellung gelten zusätzlich die exklusive Altersgrenze, die unabhängige Deckung und die letzte Freigabe. Die erste Aufnahme muss vor Funding möglich sein. Das erste Buch und der erste Markpreis müssen ab S erfasst sein. Bei fachlich nötiger lückenloser Aufnahme ab S und fehlender Deckung ist das Programm ungeeignet. Das Prüffenster darf nicht nachträglich verschoben werden. Für Shadow muss der Bestätigungsweg vor den strikten Horizont passen. Beide Slots reservieren für den Abschluss mindestens das Maximum aus `finish_ns` und der aufgerundeten Transportzeit. Eine zu kleine signierte Reserve für Shadow sperrt den Auftrag.

Das nächste neu gebaute Paper-Paket benötigt den [fristgesteuerten Empfänger](empfang.py). Die lokale Verarbeitung weckt den vorhandenen Empfänger für Termine und Signale. Eingänge werden erneut gelesen. Ein Start braucht die bisherigen aktuellen Prüfungen, einen zur Sitzung passenden Startbeleg und den späteren Nachweis aus dem tatsächlichen Sitzungsfenster. Eine verbrauchte Zeitmarke und eine unklare Starterwirkung berechtigen zu keiner Wiederholung. Tägliche GitHub-Zustellung und bereits registrierte Altstudien behalten ihr bisheriges Zeitmodell auf dem zugehörigen Stand.

Die [Prüfakte](lieferungen.py) bindet vor der Reservierung Programm, Manifest, Rollen, Regel, Zeitfenster, Messwerte, Quellen und Ressourcen. Beim Abschluss prüft `reconcile` den Forschungsbericht, die Empfängerbilanz, deren veröffentlichte Kopie und den Folgebedarf erneut. Offene Starterwirkungen sperren einen endgültigen Abschluss. Geprüfte Blöcke, fehlende Beobachtungen, wirtschaftliche Anrechnung und verbleibende Vorbehalte werden getrennt ausgewiesen. `external_acceptance` bleibt `UNVERIFIED`. Eine Freigabe für eine zeitlich begrenzte Erprobung muss die Verantwortlichen, die tatsächlichen Quellen, den Umfang, die Abbruchregeln, die Lastmessung und die gesondert prüfbare Fortsetzung bei Revisionswechsel festlegen. Diese Prüfung startet keinen Dienst und erteilt keine Handelsfreigabe.

## Automatische Messrolle für neue lokale Studien

Die [Messrolle](messung.py) verarbeitet signierte Eingänge. Neue lokale V4-Betriebsstudien brauchen zusätzlich zum Zeitvertrag den [Messvertrag](../../../src/experiments/double_play_study_measurement_v1.py) in `originals.measurement`. Die drei Felder sind `schema=study.measurement.v1`, `source_key` und `uncertainty_ns`. Der öffentliche Quellschlüssel ist vorab an das Mandat gebunden und von den fünf Rollenschlüsseln verschieden. Der externe Lieferant hat keine Studienrechte. Eine zweite Signatur auf denselben Börsendaten belegt keine zweite Börse. Alte Sitzungen behalten ihre Revision. Ein Nachfolger darf den Messvertrag nicht entfernen.

1. Vor dem Auftrag stellt die unabhängige Quelle ihr signiertes Lastprotokoll in `measurements` unter dem Digest des Inhalts bereit. `qualify` liest es und erstellt die signierte Zeitmessung. Vor der Aufnahme prüft der Leser erneut den Ursprung, die Zeitreihen, die Zugehörigkeit zu getrennten Läufen, den Umfang, die Kaltlesung und die Überlappung mit einem zweiten Leser. Eine kurze Testmessung weist keine vollständige Sitzung unter realer Last nach.
2. Die Quelle publiziert über `publish_input` unveränderliche Tatsachen für die Adresse aus Programm, Block, Slot, Fenster, Art und gegebenenfalls Sitzung oder Prüfkopf. `supervise_role` unterstützt den assessor mit einem eigenen Berechtigungsprüfer. Der wiederholbare Schritt `once` bildet die Basis vor dem Start, bindet die erste Entscheidung, verarbeitet die Schutzreferenz und ermittelt die zwei genauen Markpreise aus der Sitzungssequenz und den Originaldateien. Er stellt die zugehörigen Eingänge über die bestehenden Studienadressen zu. Der Empfänger leitet keine Originale aus der Anfrage ab.
3. Der GET-Beleg braucht die im Instrumentenprofil festgelegte Kombination aus instType und instId. Der Antworttyp muss passen. Die Millisekundenangabe ts ist die Rückgabezeit. Die externe Bestätigung bindet deren Bedeutung, die konkrete Aufnahme, Prüfsummen, Gültigkeit und Finalität. Weder ein benachbarter Wert noch Index, Last oder ein WebSocket-Paket ersetzt eine fehlende Aufnahme.
4. Der ältere Feldname `published_ns` bezeichnet den Zeitpunkt der Vorbereitung. Die Prüfstelle liest zusätzlich die tatsächlich veröffentlichte Startmessung nach dem Entscheidungszeugnis, bestätigt ihren Eingang im eigenen Zeugnisspeicher und belegt nach dauerhafter Ablage das Wiederlesen. Der beobachtete Abschluss der ersten Ablage zuzüglich Zeitunsicherheit muss strikt vor dem Ziel liegen. Ein Neustart ohne diesen Nachweis darf ihn nach Ablauf nicht nachholen.
5. Die externe Phaseneinstufung braucht zugeordnete Eingangsreihen, Methodenkennungen, Kenntniszeiten und Ergebnis. Die Prüfstelle bindet sie an das konkrete Fenster und prüft beim Wiederlesen die Originale. Die fachliche Verantwortung für die externe Einstufung bleibt beim jeweiligen Quellenverantwortlichen. Ein Timeout im Paper-Ablauf enthält nach Beginn der Rahmenprüfung die erreichten Schritte und die monotone Restzeit. Alle bisherigen Fristen gelten weiter.

Ein exakter SWAP-Markpreis mit der regulären Funding-Sperre `I17_SWAP_FUNDING_OUTSIDE_WINDOW` bleibt nach Prüfung der Originale unbrauchbar. Die Messrolle läuft weiter. Andere Sperrgründe und widersprüchliche Belege bleiben Fehler. Das Zeitfenster und der geforderte Tick bleiben fest.

Beim Ablauf des Shadow-Fensters prüft die Steuerung das Entscheidungszeugnis einschließlich der Zeitunsicherheit erneut. Das gilt auch beim Abschluss wegen eines Revisionswechsels. Das Journal unterscheidet fehlende, verspätete und ungeprüfte Zeugnisse. Bei gültigem Zeugnis benennt es die fehlende Messung oder Bestätigung. Ist die Funding-Sperre beim Abschluss noch nachweisbar, enthält der Unterbrechungseintrag zusätzlich `decision_blocker`. Die Lücke zählt im vorgesehenen Fensterbestand weiter. Eine spätere Lieferung ändert den Abschluss nicht.

Bei konfigurierten Folgestudien bestimmt [die Folgeplanung](folge.py) den Bedarf aus dem abgeschlossenen Bericht. Sie berücksichtigt Sperrgründe, die vorgesehenen Experimente, offene Beobachtungen und die geforderte Anzahl. Sie wählt aus signierten Angeboten passende neue Fenster und registriert einen eigenständig autorisierten Nachfolger. Ohne gültiges Angebot, Deckung, Kapazität oder Auftrag bleibt der zugehörige Wartezustand erhalten. Diese Funktionen stellen keine externen Garantien aus. Es werden keine Dienste installiert oder aktiviert.

[Regression der Messrolle](../../../tests/ops/test_study_measurement_v1.py) und [Verbundprüfung](../../../tests/ops/test_prospective_study_v1.py) verwenden ausschließlich künstliche Eingänge und getrennte Testschlüssel.

### Originalversorgung für neu beauftragte Studien

Der neue Vertrag `study.measurement.v2` ist eine ausdrückliche Wahl im Auftrag. Für eine solche Studie sind sieben öffentliche Partneridentitäten unter `partners` und vier vorab festgelegte Verfahrenskennungen unter `methods` erforderlich. Die Partner sind vom Lieferanten und den fünf Studienrollen getrennt. Das alte Format bleibt an seine bisherigen Belege gebunden. Ein Nachfolger darf die neue Bindung nicht abstreifen.

| Schritt | Eingang und Prüfung |
| --- | --- |
| Vor dem Auftrag | Zwei unabhängig signierte Ereignisprotokolle unter ihrem Inhaltsdigest. [benchmark](quelle.py) rekonstruiert die Zeiten von Kaltstart und Parallelbetrieb. [qualify](messung.py) prüft mit demselben Messvertrag in einer anderen Rolle. Die Studienaufnahme öffnet die Originale erneut. Die Last des tatsächlichen Betriebs ist gesondert nachzuweisen. |
| Partner | Die Funktion `scope` im [Originalleser](../../../src/experiments/double_play_study_supplier_v1.py) bestimmt die Adresse je Teilbeleg. Das signierte Objekt enthält zusätzlich `known_ns` und `value`. Der Dateiname in `measurements` entspricht dem Digest des Geltungsbereichs mit der Endung `.json`. |
| Basis | Der Designverantwortliche liefert Auftrag und Gruppe. Shadow benötigt Entwicklung, Modell und vorab festgelegtes Ziel. Paper benötigt Regime und zugelassene Aktionen. |
| Entscheidung und Schutz | Erster typisierter Exit mit den zugehörigen DDO-, Markt- und Buchoriginalen. Die Vergleichsbedingungen, Prognose, Schutzantwort und unabhängige Referenz haben getrennte Herkunft. |
| Preis | Genau der Start und das Ziel aus dem gebundenen Horizont. Eine unabhängige Aussage zur Finalität muss die Methode, die GET-Antwort und den Empfang belegen. Das Zeitfeld allein reicht dafür nicht. |
| Abschluss | Die externe Klassifikation legt die Beobachtungen zu Phase, Stationarität und Abhängigkeit vor. Die verwendeten Verfahren müssen zum Auftrag passen. Die fachliche Eignung der Verfahren bleibt beim jeweiligen Verantwortlichen. |

Der gesondert eingerichtete Lieferprozess verwendet [supervise_role](betrieb.py) mit der Rolle `supplier`, eigenem Signierer und örtlicher Widerrufsprüfung. Die Messrolle verwendet `assessor`. Ein Wartebeleg belegt keine Originaladresse. Nach einem unterbrochenen Eingang prüft der Lieferant das Original erneut. Erst der getrennte signierte Lesebeleg innerhalb der ursprünglichen Frist erlaubt die Verarbeitung. Schlägt die Rücklesung fehl, bleibt der Punkt gesperrt. Die Aufsicht unterscheidet Rollenstatus, fehlenden Eingang, ausstehende Messung und unbestätigten Start. Die Wiederholungsgrenze bei instabilem Speicher bleibt je Studie und Journalstand über den Prozesswechsel erhalten.

Bei einer neuen diagnostizierten Unterbrechung erhält die Fensterbilanz das Format `double_play_study_coverage.v2`. Sie trägt Ursache, Prüfzeitpunkt und Eingangsbezug bis in den Folgeauftrag. Ein fehlender exakter Tick gilt nur für die gelesene Sequenz. Die Diagnose begründet keine nachträgliche Messung. Frühere Bilanzen bleiben unverändert. Laufende Studien bleiben an ihren ursprünglichen Programmstand gebunden.

[Verbundtest](../../../tests/ops/test_prospective_study_v1.py) und [Wiederholungsprüfung](../../../tests/ops/test_study_capacity_concurrency_v1.py) verwenden isolierte Testdaten. Die Schnittstellen installieren keine Dienste und erteilen keine Betriebsrechte.

### Lieferbelege beim Abschluss

Für `study.measurement.v2` rekonstruiert der [Lieferant](quelle.py) die verbrauchten
Eingänge anhand des vollständigen Journals, auch nach der Verdichtung. Ein geprüftes
Fenster benötigt die Basis von Shadow, Entscheidung, Start, Ziel, Schutz, die Basis
von Paper und die Phase. Bei einem Abbruch zählt nur der tatsächlich verbrauchte
Anfang dieser Folge. Die [Lieferbilanz](lieferungen.py) bindet die Adressen und
Digests der signierten Bestätigungen in `study_deliveries.v2` und `study.acceptance.v2`.
Ältere Messverträge behalten das bisherige Format.

Bei fehlender oder falscher Bestätigung bleiben Abschluss und neue Folgeanforderung
gesperrt. Der Forschungsbericht behält die gemessenen Verluste und fehlenden Fenster.
Nach Wiederherstellung muss der Empfänger dieselbe Bilanz aus Journal und Originalen
wiederlesen. Vor der Verknüpfung eines Nachfolgers erfolgt der Abgleich erneut.
Die fachliche Abnahme durch Dritte und die Betriebsfreigabe bleiben getrennt.

### Inaktive Einrichtung und Slot 3

Mit `--verify-inactive` und dem vorhandenen Staging-Verzeichnis prüft [betrieb](betrieb.py)
den Dateisatz erneut gegen Paket, Zielzustand, beide Pausen und den aktuellen Hauptstand.
Das setzt eine Erstvorbereitung ohne aktivierten Releaseplan oder installierte Slotdatei
voraus. Der Befehl lädt keine Dienste. Die Prozessliste ist gesondert zu prüfen.

Der [reguläre Terminplan](../../../docs/ops/runbooks/SCHEDULED_TEST_SLOTS_V1.md)
kennt alle fünf Slots. Die Studienkonfiguration wählt 1, 2, 4 und 5. Die Forschungsuhr
bedient davon nur 4 und 5. Der Eintrag für Slot 3 ist deaktiviert und enthält keinen Testnet-Aufruf.
Der [technische Weg C](../../../docs/ops/runbooks/SLOT3_TESTNET_DIAGNOSTICS_V1.md)
hat einen eigenen Zeitplan. Seine [Prüffragen für A](../../../docs/ops/runbooks/SCHEDULED_LEARNING_RESEARCH_V1.md)
sind von der [getrennten Aufnahme zulässiger Testarchive](../../../docs/ops/specs/OPERATING_MODE_LEARNING_BOUNDARIES_V1.md)
zu unterscheiden. Dieser Einrichtungsweg erteilt keine Testnet-Freigabe.

### Last und Eignung neuer Studien mit Messvertrag v2

Der [Messplan](abnahme.py) wird als `study.plan.v1` im unveränderlichen
Studienprotokoll gespeichert. Er bindet Programm, Revision, Instrument, Währung,
Phasen, Methoden, Zeitfenster, Mindestzahlen und Quoten, Volumes und Sollzeiten.
Vor der Vergabe liefern zwei getrennte Versuche die Messwerte für
`operations.qualification`. Der Empfänger berechnet die Einteilung vor der
Registrierung und beim erneuten Öffnen wieder aus den Quellen. Das gilt auch
für ein Kind. Neue Verträge auf einer neuen Revision vorbereiten. Einen
unterzeichneten Altauftrag niemals um Felder ergänzen.

#### Größen und Zeit

Die Laststelle erhebt `cold` und `concurrent` auf dem vorgesehenen Zielhost.
[receive_load](rollen.py) prüft das signierte Protokoll `study.load.events.v1`
mit den zusätzlich gebundenen Feldern `minimum_bytes`, `shadow_bytes` und
`session_extra_bytes`. Als Eingabe dient die Wurzel des abgeschlossenen
Messbestands mit `evidence` und den tatsächlich mitgelesenen öffentlichen
Quellen in `swap-public-facts` und `instrument-card-stream`. Nur diese
Teilbäume zählen. Der vollständige Umfang von `evidence` einschließlich
aller Nebendateien muss zwischen der Untergrenze und `shadow_bytes` liegen.
Dieser Wert ist auch die Obergrenze bei Abschluss und Wiederöffnung.

`archive` bindet das Ergebnis von [inventory](eignung.py) mit `workload=True`.
`evidence_bytes` zählt den Belegordner, `bytes` die gesamte gemessene Last.
Der unveränderte Zeitvertrag verlangt weiterhin mindestens `shadow_bytes`
Gesamtlast. Die Differenz muss in die Zusatzreserve passen. Keine Fülldateien,
logischen Doppelzählungen oder nachträglich ergänzten Proben verwenden.
Die unabhängige Laststelle belegt die fachliche Herkunft und tatsächliche
Nutzung der öffentlichen Dateien. Die technische Prüfung allein kann dies
aus den Dateinamen nicht herleiten. Eine Überlast im Belegordner sperrt
die Aufnahme unabhängig von der Zusatzreserve.

Jeder Versuch umfasst 7.200 Sekunden Shadow. Die Messintervalle einschließlich
Auswahl und Nachprüfung müssen selbst unter doppelter Zeitunsicherheit getrennt
sein. Beim zweiten Versuch muss der zusätzliche Leser alle Phasen abdecken.
Die Laststelle belegt Prozessstart, tatsächlichen Kaltzustand, Identität der
Maschine und Konkurrenz selbständig. Der Umgebungsdigest bindet Systemmerkmale,
Empfängerpfad und Volume. Lieferant und Prüfer verwenden getrennt `supply_load`
und `qualify_load`. Je Phase das Maximum plus Reserve einplanen. Fristen bei
verspätetem ersten Exit und vollständiger Suche ohne Exit separat prüfen.

Unter `operations.qualification` sind die beiden Inventare in `archives`, der
Umgebungsdigest `environment` sowie folgende positive Ganzzahlen erforderlich.

| Feld | Bedeutung |
| --- | --- |
| `minimum_bytes` | Kleinster zulässiger vollständiger Lastbestand je Versuch |
| `session_extra_bytes` | Zusätzlich reservierte Sitzungsdateien außerhalb des Belegordners pro Block |
| `horizon_seconds` | Festgelegter Horizont der Shadow-Prognose |
| `minimum_windows` | Mindestzahl geplanter Blöcke |
| `minimum_decisions` | Mindestzahl bestätigter Entscheidungen |
| `minimum_pairs` | Mindestzahl vollständiger, geprüfter Shadow- und Paper-Paare |
| `reached_ppm` | Shadow-Startversuche geteilt durch geplante Blöcke |
| `delivery_ppm` | Vollständige Shadow-Sätze geteilt durch nachgewiesene erste Exits einschließlich solcher ohne Bestätigung |
| `yield_ppm` | Vollständige Shadow-Sätze geteilt durch geplante Blöcke |

Die Anteile sind Millionstel bis einschließlich 1.000.000. Der Vergleich benutzt
ganze Zähler vor der Rundung. Fehlt der Nenner, bleibt die Quote unbestimmt.
Vor dem Start bindet der Lieferant den ersten und letzten Messpunkt über das
exakte Ziel und den Horizont. Beide Punkte müssen im Millisekundenraster liegen.
Die Prüfung erfolgt bei der Vorbereitung und an der Betriebsgrenze.

#### Bilanz und Folgeauftrag

[Lieferabgleich](lieferungen.py) verbindet pro geplantem Block den ersten
typisierten Exit im Slot-4-Archiv, den bestätigten Entscheidungseintrag,
alle fünf Shadow-Eingänge einschließlich Schutz, beide Slot-Rückgaben und
die sieben Eingänge bis zum Review. Der bisherige bedingte Anteil steht in
`confirmed_delivery_ppm`. `pair_yield_ppm` misst den Anteil vollständiger Paare.
Der Nenner enthält auch verfallene und nie erreichte Fenster. Ein belegter
Exit ohne Bestätigung belastet die Quote. Unbekannte Originale oder zu wenige
bestätigte Entscheidungen führen zu `INSUFFICIENT`. Andere verfehlte Grenzen
führen zu `FAIL`. Beides sperrt die Folgeanforderung mit `SUITABILITY_HOLD`.

Die Bilanz `study.balance.v1` folgt dem Prüfkopf in den Folgeauftrag.
`turn_targets` zählt je Phase höchstens eine angerechnete primäre Abweichung
je geprüftem Block. Wie beim [Modellvergleich](../../../src/experiments/double_play_training_evidence_v1.py)
bezeichnet LONG beziehungsweise SHORT die Zielrichtung des Drehens. Die
bisherige Position und spätere Wechsel erhalten keinen zusätzlichen Kredit.
Ohne Modellbindung bleibt die Modellmessung `NOT_APPLICABLE`. Die getrennte
Paper-Bilanz nennt trotzdem fehlende Richtungen. Nachplanung muss Lücken
erhalten. PASS allein erteilt keine Rechte. Die externe Abnahme bleibt offen.

#### Inaktiver Vorschlag für eine erste Abnahmereihe

Die folgenden Entwurfswerte sind von der zuständigen Stelle vor einer Messung
zu beurteilen. Sie sind keine eingebauten Betriebswerte und aktivieren keinen
Dienst. Ausgangspunkt sind 24 vorab festgelegte Paare mit je zwei Stunden
Shadow und zwei Stunden Paper, zusätzlich zwei Lastversuche à zwei Stunden.
Das ergibt mindestens 100 Stunden aufsummierte Arbeitszeit vor Reserven,
Sperrzeiten, Wartezeiten und Folgestudie. Den konkreten Kalender erst aus den
verfügbaren zulässigen Fenstern und tatsächlichen Zeitmessungen bilden.

| Planwert | Vorschlag |
| --- | --- |
| Horizont | 60 Sekunden, exakte Marken und unabhängige Finalität |
| Mindestzahlen | 24 geplante Fenster, 8 bestätigte Entscheidungen und 6 geprüfte Paare |
| Mindestanteile | 900.000 Erreichbarkeit, 950.000 Belieferung und 250.000 Gesamtausbeute |
| Lastuntergrenze | 200.000.000 Byte in jedem Lastversuch |
| Obergrenze | 268.435.456 Byte für das gesamte Shadow-Belegverzeichnis |
| Zusatzreserve | 134.217.728 Byte je Sitzung außerhalb des Belegordners |

Die Untergrenze deckt den größten untersuchten Bestand von 197.815.252 Byte
ab. Der höchste gemessene Zusatzbedarf war 85.403.422 Byte. Den tatsächlichen
Bedarf einschließlich Paketen, Aufnahmen, Journalen, Kopien und Reserve je
Volume über [proposal und inspect](ressourcen.py) nachrechnen. Die
Mindestzahlen dienen der praktischen Lieferprobe. Sie erlauben keine Aussage
über einen wirtschaftlichen Vorteil oder eine langfristige Zuverlässigkeit.
Bei acht Anlässen verlangt die Lieferquote acht vollständige Shadow-Sätze.
Ein Mangel an Exits bleibt sichtbar. Keine rückwirkende Lockerung.

Vor Aufnahme die Regel für die Instrumentwahl, Phasen und beide Richtungen,
Quellmethoden, zulässige Zeitunsicherheit, Fristen, Speicher und Kapazität für
die echte Folgeanforderung festlegen. Jede Störung gesondert bewerten.
Wiederaufnahme nach Abbruch, Entzug, konkurrierendem Leser, vollem Volume,
Uhr- und Revisionswechsel sowie Verlust einer Quittung getrennt prüfen.
Abschließend den unveränderten Elternkopf, neuen Auftrag und die erste
Folgeentscheidung mit rechtzeitigem Zeugen unabhängig zurücklesen.

### Unabhängige Rollen anbinden

Ein externer Betreiber kann [rollen.run](rollen.py) je Prozess mit eigener
Widerrufsprüfung und eigenem Signier- oder Partnerdienst verwenden. Der
Moduleinstieg `scripts.ops.autonomy_control_v1.rollen` erwartet `--revision`,
`--study`, `--role` und `--channel-fd` für einen bereits verbundenen lokalen
Unix-Stream. Dieser Einstieg öffnet keinen Listener, installiert keine Dienste
und verwaltet keine privaten Schlüssel. Er verlangt das passende Paper-Paket mit
Studienuhr, einen gültigen Plan, den gebundenen Studienstand und die Freigabe
der jeweiligen Rolle. Jede neue Studie benötigt die passende Rollenzuordnung.

Der Betreiber verbindet je genau einen Prozess für `producer`, `reviewer`,
`supplier` oder `assessor` mit dessen Signierer. Die übrigen sechs Prozesse
`design`, `forecast`, `guard`, `safety`, `finality` und `classification`
liefern die 19 Teilbelege eines vollständigen Blocks. Die siebte Partnerrolle
`benchmark` arbeitet vor dem Auftrag. Getrennte Konten, Schreibrechte und
Methodenfreigaben sind außerhalb des Moduls einzurichten und nachzuweisen.

Auf dem Stream stehen vier Byte Länge in Netzwerkreihenfolge und kanonisches
JSON. Die Anfrage `study.role.request.v1` enthält `revision`, `study`, `role`,
`action`, `value`, `nonce` und `authority=NONE`. Die Antwort enthält `request`
mit dem Digest dieser Anfrage und `value`. Für `PERMIT` zählt ausschließlich
der boolesche Wert wahr. `SIGN` liefert den signierten Umschlag. Bei `FACT`
liefert die Gegenstelle den signierten Teilbeleg zur angefragten Adresse oder
`null`, solange kein Original vorliegt. Die Grenzen je Austausch betragen fünf
Sekunden und 16 MiB. Kürzere Studienfristen und kleinere Paketgrenzen bleiben
maßgeblich. Eine wiederholte Veröffentlichung muss bytegleich sein.

Der [Verbundtest](../../../tests/ops/test_prospective_study_v1.py) prüft
eine künstliche Elternstudie, den Entzug aller sieben Lieferbestätigungen
einzeln, die Wiederaufnahme, einen neuen Kalender, Mandat und Deckung,
die einmalige Registrierung sowie die erste Entscheidung und den Zeugen
des Nachfolgers. Seine Mindestwerte, Zeitreihen und Wirtschaftlichkeitsregeln
gelten ausschließlich im Test.


#### Betrieb der Gegenstelle

[gegenstelle.binding](gegenstelle.py) bildet aus der bereits geprüften Kampagne
einen Vorschlag für genau eine Rolle. Der externe Betreiber übergibt an
`serve` die verbundene Gegenseite des lokalen Streams, ein eigenes privates
Verzeichnis und diese Bindung. `permitted` muss jede Bindung gegen die
aktuelle unabhängige Freigabe und den Widerruf prüfen. `resolve` prüft die
konkrete Anfrage eigenständig gegen seine Originale und liefert den passenden
signierten Umschlag oder bei noch fehlendem Fakt keinen Wert. Niemals bloß
den angefragten Inhalt signieren. Die Gegenstelle prüft die Zuordnung vor
und nach dem Austausch. Sie enthält keine Schlüssel und startet keinen Host.

Pro Rolle und Dienst ein eigenes privates Verzeichnis auf dauerhaftem
Speicher verwenden. Nur eine Verbindung hält die Verzeichnissperre.
Der persistierte Digest erlaubt nach einem Abbruch die identische Bindung
bei erneut gültiger Freigabe. Bei Erneuerung, Kind- oder Revisionswechsel
den alten Prozess beenden und den Digest der letzten Bindung als `previous`
übergeben. Die neue Studie braucht eine eigene gültige Freigabe. Ein
veralteter Prozess kann seine alte Bindung danach nicht zurückschreiben.
Die Freigabe und die zugrunde liegenden Mandate, Kontrollpunkte und
Deckungsnachweise bleiben bei ihren unabhängigen Ausstellern.

### Praktische Abnahme vorbereiten

[vorbereitung](vorbereitung.py) vergleicht vor und nach jedem Schritt den aktuellen
Hauptstand, den eigenen sauberen Checkout, das Paper-Paket, die getrennte Steuerung,
das unveränderte Staging und die Pausen. Geladene Aufträge, eine installierte Slotdatei
oder eine Aktivierung sperren diese Erstvorbereitung. Alte Pakete können als Vorgänger
geprüft werden. Für ein neues Paper-Staging muss der Slot-3-Eintrag exakt dem
deaktivierten Platzhalter entsprechen. Bei einem Versionswechsel alles neu binden.

```sh
./scripts/pt -B -m scripts.ops.autonomy_control_v1.vorbereitung inventory "$PACKAGE" "$REV" "$DIGEST" "$CONTROL" "$STAGE"
```

Der Befehl gibt ein versiegeltes JSON auf der Standardausgabe aus. Ein Sperrgrund in
`reasons` ergibt Exitcode 2. Ungültige Eingaben brechen die Prüfung ab.
Ein erfolgreicher Aufruf vergibt keine Rechte und schreibt keine Reservierung.
Die Liste `outstanding` im Inventar benennt die noch separat zu belegenden Schritte.

* **inventory** liest die regulären Entwicklungsberichte für Slot 1 und 2.
  Eine gemeinsame Laufnummer reicht für die Paarung nicht aus.
* **draft** verlangt außerdem `--request` und `--sha256` für die private JSON-Datei
  und den SHA-256 ihrer Bytes. Sie enthält `revision`, `package` (Digest), `owner`,
  `inbox`, die öffentlichen `keys`, `roster`, `limits`, `draft`, `thresholds` und
  `max_blocks`. Als Entwurf dient das anfängliche V4-Programm vor Signatur ohne
  die späteren Felder `originals.timing` und `originals.finish_ns`.
  [messauftrag](messauftrag.py) prüft Freeze, Kontrakt, Modell, getrennte Zeitfenster,
  Training für LONG und SHORT und die wirtschaftliche Vorprüfung des Entwurfs.
  Mindestwerte für Fenster, Entscheidungen, Paare und die drei Quoten in Millionsteln
  entsprechen den sechs Werten aus [eignung](eignung.py).
  `limits` bindet `minimum_bytes`, `shadow_bytes`, `session_extra_bytes`, `packet_bytes`,
  `timeout` in Sekunden sowie `guard_ns` und `from_ns` in Nanosekunden.
* **review** prüft zusätzlich unter `--evidence` die Antworten zu den 13 ausgegebenen
  Rollenaufträgen. [rollenplan](rollenplan.py) erwartet pro Rolle die fünf Digestverweise
  `operator`, `principal`, `service`, `revocation`, `home` in `roster`.
  Unter `roles` liegt je Rolle ein Ordner mit signierter `receipt.json` sowie je
  Prüfschritt gleichnamige Dateien mit den Endungen `.json` und `.evidence`.
  Die Signatur bindet die Ereignisse und über deren SHA-256 die Originaldateien.
  Die tatsächlichen Rechte und den Inhalt der Belege muss eine unabhängige Stelle prüfen.
* **trial** verwendet nur die fünf gemeinsamen Argumente und zusätzlich
  `--manifest` und `--manifest-sha256` einer separat genehmigten, abgeschlossenen
  Erprobung. Das Journal und die Lieferbelege werden neu gelesen. Eine bestätigte
  Shadow-Lieferung am primären Horizont zählt hier ausschließlich für die Erprobung.
  Die Eignung des ganzen Versuchs und die externe Abnahme bleiben eigene Aussagen.
* **loads** liest zu den Entwurfsargumenten unter `--evidence` die Datei
  `refs.json` mit beiden signierten Messreferenzen sowie die getrennten Originalarchive
  `cold` und `concurrent`. Der unabhängige Benchmark verwendet [lastprobe](lastprobe.py)
  mit den tatsächlichen Ereigniszeiten und den bestehenden signierten Eingangskanal.
  Beide Versuche dauern je 7.200 Sekunden zuzüglich Vor- und Nachlauf. Nur nach
  eigener Genehmigung messen. Die Prüfung erzeugt weder Messungen noch Signaturen.
* **final** verbindet Entwurf, Rollenbelege und Archive mit dem zusätzlich per
  Manifest und Dateidigest gebundenen, signierten Erstprogramm. Die Lastreferenzen
  stammen dabei direkt aus dessen Messung. Die Platzprognose berücksichtigt vorhandene
  Reservierungen und einen möglichen Folgeauftrag bei gleichen Kosten pro Block.
  Vor einem Folgeauftrag ist die konkrete Prüfung erneut nötig. Nur bei leerer
  Sperrliste werden zehn Vorschläge für Rollenbindungen ausgegeben.

Jede Stufe ist eine eigene Prüfung. Vor einer tatsächlichen Freigabe müssen die
zuständigen Stellen auch den Erprobungsnachweis, den Rechtestand und die Gültigkeit
des Messauftrags zusammen beurteilen. Kein Aufruf installiert oder startet einen Dienst.

## B1 · Neuronale Entscheidung im isolierten Paper-Vergleich

[Rehearsal](../offline_neural_paper_v1.py) ist eine Offline-Schnittstelle. Sie
verwendet die bestehende [Vergleichsprüfung](papiermodell.py) und braucht einen
separat bestätigten Plan pro Sitzung. Sie hat keinen Anschluss an den Host oder
eine Orderausgabe. Der bisherige V4-Versuch bleibt unverändert. Ein neu
angepasstes Netz allein ist kein Sieger.

1. Das freigegebene Programm muss zwei getrennte Datengrundlagen enthalten.
   Die V4-Referenz kommt aus dem Entwicklungsexport. Für den Methodenvergleich
   werden zusätzliche zulässige Slot-2-Originale außerhalb der reservierten
   Fenster einschließlich Sperrfrist benötigt. Beide Bestände erneut aufbauen.
   Zeitüberschneidungen, doppelte Läufe, abweichende Profile oder fehlende
   Zielrichtungen beenden die Prüfung. Zu prüfen sind 60 Sekunden, Richtung
   der Zielposition und Drehen abzüglich Schließen in Quotierungswährung.
2. Der Betreiber übergibt eine private, beständige Prüfablage, die vorhandene
   Prüfbrücke und einen versiegelten Plan mit unabhängig bestätigtem Digest.
   Der Plan enthält scope OFFLINE_NEURAL_PAPER_V1, authority NONE, trial,
   basis mit Marktphase, Auftrag und Schutzvorgaben, rule, quantities,
   parents mit order, selection, load, shadow und prior, terms, previous
   und minimum_delta. Für das erste Ergebnis bleibt previous leer. Die
   Mindestdifferenz wird vorab in der Quotierungswährung vereinbart. Es gibt
   keinen automatischen Grenzwert. Der Prüfauftrag muss genau das eingesetzte
   Modell für diese Marktphase nach unabhängiger Replikation benennen.
3. Vor jedem simulierten Fill erhält freeze nur den bis zum EXIT bekannten
   Ausschnitt und dessen unabhängig festgelegte Kennung. Der Leser bindet
   Eingangsmerkmal, Seite, Modellversion, Gewichte, Prognose, Schutzprüfung
   und die gewählte Aktion. Nach einer Schließung bleibt der betreffende
   Kandidat für den weiteren Verlauf flach. Keine nachgeholte Erstentscheidung.
4. settle prüft die unabhängig gebundene vollständige Aufzeichnung gegen alle
   früheren Ausschnitte. Derselbe Paper-Rechner führt für V4 und Netz jeweils
   ein vollständiges Kandidatenkonto gegen die TURN-Kontrolle. Gebühren,
   Finanzierung und Endbewertung bleiben in der Abrechnung. Fehlende Fills,
   abgelehnte Handlungen und Lücken ergeben keine positive Abnahme.
5. Die nächste getrennte Sitzung übernimmt die Kennung des Ergebnisses unter
   previous. Bei Unterschreitung der vereinbarten Nettodifferenz liest sie
   wieder V4. Sonst bleibt die bisherige Auswahl. Pro Versuch, Phase und
   Vorgänger wird eine Nachfolge in derselben Ablage gebunden. Die Messung
   fließt in die nächste Auswahl ein. Unabhängige Ergebnisse bleiben vom
   Gewichtstraining ausgeschlossen. Eine erneute Modellwahl benötigt eine
   neue, unabhängig bestätigte Grundlage.

Die [Offline-Beispiele](../../../tests/ops/test_offline_neural_paper_v1.py)
verwenden kontrollierte Marktpfade, Uhrzeiten und externe Berichtsdaten.
Sie belegen keine Verbesserung an echten Märkten.

## B2 · Lieferung und Kontrolle für Erhebung und Entwicklung

[Exchange](rollenakte.py) verarbeitet jeweils einen Schritt. Der Aufrufer
stellt drei getrennte private Postfächer, das außerhalb der Mappe bestätigte
Register und eine aktuelle Prüfung der Berechtigung bereit. Jede Stelle
kontrolliert ihre eigene Prüfung und Signatur. Der lokale Transport kann
abgeglichene Kopien verwenden. Getrennte Ordner allein belegen keine
unabhängige Verwahrung.

- Registrierung mit registration. Pro Stelle sechs echte Einzelbelege
  übergeben. mandate, producer und reviewer bestätigen ihren eigenen Teil.
  Danach zeichnet die Kontrollstelle das gesamte Register gegen.
- Der externe Dienst verarbeitet mit respond die Adresse einer Anfrage aus
  seinem eigenen Postfach. approve prüft Aufgabe und Originale unabhängig.
  Nur eine ausdrückliche Zustimmung ruft sign mit dem genauen Inhalt auf.
  Die Antwort ist ein signierter Umschlag. Der Transport prüft die Signatur
  und liest dieselben Bytes zurück. Bei fehlender Antwort bleibt der Schritt
  offen. Nach einem Abbruch die gleiche Aufgabe erneut zustellen.
- Für COLLECT liefert collection nach Prüfung von Instrument, Zeitraum und
  Grenze den von Mandatsstelle und Kontrolle gezeichneten Auftrag. Der
  Empfänger prüft Vorgänger, Verbrauch und Entzug über sein bestehendes Journal.
- Für DEVELOP ein eigenes Register verwenden. step bekommt den jeweils
  neu geprüften Aktenzugang und gegebenenfalls den unveränderten nächsten
  Befehl. Die Mandatsstelle liefert OPEN, ORDER1, ORDER2 und EXPORT, der
  Lieferant SIGNAL, SHADOW und PAPER. Beide SELECT-Einträge bleiben allein
  dem Host vorbehalten. Die Kontrollstelle bestätigt jeden der neun Stände.
  Nach Abschluss rekonstruiert der Leser den Export aus den bestätigten Kopien.
- Ein beobachteter fehlender oder ungültiger Statusbeleg sperrt die zugehörige
  Generation im beständigen Entwicklungsregister. Der Nachrichtendienst
  blockiert auch die betreffende Statuskennung in seiner Prüfablage. Die
  Wiederherstellung alter Dateien hebt die Sperre nicht auf. Bei endgültigem
  Entzug eine neue Generation mit frischen Nachweisen bestätigen. Ein Ausfall
  der externen Erreichbarkeit vor einer Statusprüfung ist kein beobachteter
  Entzug. Die reine Dateiprüfung erteilt keine Freigabe und schreibt keinen
  Empfängerstatus.

Die [Rollenprüfungen](../../../tests/ops/test_rollenakte_v1.py) verwenden nur
temporäre Identitäten. Die zwei Adapter installieren keine Dienste und
erzeugen keine realen Signaturbefugnisse. Ein Betriebsplan bleibt gesondert
zu genehmigen.

## C1 · Getrennte Freigaben offline zustellen

Der [Rollendienst](rollendienst.py) bearbeitet je Aufruf genau eine Aktion.
Er installiert und startet keine Dienste. Für eine Probe ausschließlich private,
getrennte Prüfablagen außerhalb der Betriebsverzeichnisse verwenden. Die
Eingabedatei, ihre SHA-256-Prüfsumme und der separat bestätigte Registerdigest
sind die drei Positionsargumente. Die Optionen `--mandate`, `--producer` und
`--reviewer` bezeichnen drei vererbte lokale Unix-Stream-Deskriptoren ab 3.

1. Je Zweck ein eigenes Register mit Schlüsselinhabern, öffentlichen Schlüsseln,
   Gültigkeit und Statusbeleg vorab bestätigen. Die Eingabe nennt `register`,
   die drei Postfächer in `folders`, den privaten Ausgabeordner `output` und
   eine Datei-Referenz `permission` auf Registerdigest, scope OFFLINE_REVIEW
   und authority NONE. Referenzen enthalten absoluten Pfad und Dateidigest.
2. Bei `action=enroll` für jede Rolle alle sechs Nachweise unter `checks`
   übergeben. Jeder Nachweis verweist über `protocol` auf das Original mit
   Rolle, Prüfung, Schlüssel, Revision, Zweck, Generation, Beobachtungszeit
   `observed_ns`, Quelle und Ergebnis. Die drei Stellen zeichnen ihre Nachweise.
   Die Kontrolle prüft alle 18 Protokolle und zeichnet das Register gegen.
3. Bei `action=collect` die Referenz `roles` auf Rollen.json, den Auftrag
   `body` und den unten beschriebenen `plan` vor Beginn vorlegen. Mandat und
   Kontrolle erhalten denselben Journalstand. Auftrag.json und Pruefeingang.json
   bleiben Prüfunterlagen. Es wird kein Termin reserviert.
4. Bei `action=advance` die separate DEVELOP-Freigabe `release` und gegebenenfalls
   den nächsten Befehl `command` übergeben. Pro Schritt folgt eine eigene
   Bestätigung. Bei SELECT auf den zuständigen Host warten. Die Prüfablage
   für denselben Vorgang über Neustarts beibehalten.

Jede externe Stelle ruft für eine Zustellung `serve_one` mit eigener
Referenzberechnung, Entscheidung und Signierfunktion auf. Den Sollwert aus
eigenen, unabhängig bestätigten Unterlagen berechnen. Die Nachricht selbst
ist keine Vertrauensquelle. Pro Nachricht gelten 16 MiB und zehn Sekunden
für den Empfang. Fehlende Antwort, Ablehnung, geänderte Belege und Entzug
stoppen den Vorgang. Eine identische Wiederholung verwendet geprüfte Antworten
erneut. Die Prüfung von Form und Bindung ersetzt weder eine reale Rollenübernahme
noch die fachliche Kontrolle der protokollierten Ergebnisse.

## C2 · Erhebungsbilanz und getrennte Trainingsfenster

Vor COLLECT den [Trainingsplan](trainingsplan.py) festlegen. Sein kanonischer
Digest ist die Generation im Statusbeleg und im Auftrag. Er bindet Revision,
eindeutige Instanz, ein Instrumentenpaar, Digests von Metadaten, Vertrag und
Vergleichspolitik, Netzende, V4-Beginn und Sperrabstand in Nanosekunden sowie
authority NONE. Der kumulative Verbrauch umfasst auch frühere Aufträge.
Für das Training zählt der letzte abgeschlossene, nicht widerrufene Auftrag
am Journalkopf. Verschiedene Aufträge werden nicht zusammengelegt.

- [Erhebung](erhebung.py) liest mit Revision das Journal. Mit `--cutoff-ns`
  prüft sie zusätzlich die Originale. PENDING bleibt offen. Nur eine explizit
  leere Bindung mit erfolgreicher Rekonstruktion ergibt NO_TURN. Beschädigte
  Rückgaben sperren die Trainingsausgabe und ergeben Exitcode 2 in der Diagnose.
- Für `prepare` in der [Auftragsprüfung](auftragspruefung.py) zusätzlich
  `collection_plan` und `collection_order` übergeben. Der Leser verteilt ganze
  Sitzungen nach dem vorab gebundenen Zeitplan. Für das Netz müssen mindestens
  drei Sitzungen je Richtung messbar sein, für V4 mindestens zwei weitere
  Sitzungen mit zusammen beiden Richtungen. Überlappungen mit der Sperrzeit
  und fehlende Messwerte werden bilanziert. Offene Rückgaben sperren OPEN.
  Bestand und Modelle werden bei OPEN erneut berechnet.
- Nach den neun bestätigten Aktenständen prüft `comparison` die Freigabe
  `release` sowie Referenzen auf `program` ohne learning und den Regelkörper
  `rule`. Das Ergebnis liefert den getrennten Lernbestand für die unabhängige
  Prüfung. Studienzulassung, Replikation, Auswahl und Anwendung bleiben offen.

Die [Offline-Tests](../../../tests/ops/test_offline_collection_chain_v1.py)
verwenden synthetische Sitzungen und kurzlebige Testidentitäten.

## D1 bis D4 · Vom Plan zur unabhängigen Wiederholung

1. Für einen **neuen Vergleichsauftrag** im Kurier den Plan um `planning`
   ergänzen. Unter `sources` stehen die vollständigen Körper `metadata`,
   `contract`, `request` und `rule`. Die [Machbarkeitsprüfung](machbarkeit.py)
   bindet diese an Plan, Revision und Instrument. `rule` in `planning` ist
   der Digest der Regel. `stable_until_ns` bezeichnet das angenommene Ende
   der unveränderten Revision. `delay_ns` ist der angesetzte Verzug.
   `network_both` zählt angenommene Sitzungen mit beiden Richtungen (0 bis 3).
   `network_loss` und `reference_loss` bezeichnen belastete Ausfälle,
   `network_skip` und `reference_skip` übersprungene Termine. Der
   Tageskalender kommt aus dem gebundenen Workflow. Vor der ersten
   Auftragszeichnung müssen beide Fenster einschließlich Laufzeit,
   Sperrabstand, Endreserve und kumulativem Restbudget reichen. Auch frühere
   Termine im Zwischenraum können das Limit verbrauchen. Die Ausgabe trennt die reine
   Sammelkapazität `collection_capacity` von `comparison_possible`. N5-Auswahl, Zustellung, messbare Richtungen
   und unveränderte Revision sind später separat nachzuweisen.
2. Die [Signierstelle](signierstelle.py) erhält je Nachricht Rolle,
   Registerdigest, Pfad und Dateidigest der lokalen Entscheidung sowie einen
   privaten Ablageordner. Die geerbten Unix-Streams `--courier` und
   `--signer` sind getrennt. Für jede Folgezustellung die nächste lokale
   Entscheidung bereitstellen. Mit `--next PATH DIGEST` weitere vorab
   geprüfte Entscheidungen für denselben Stream in Reihenfolge anfügen.
   Die Signierfunktion bekommt nur den zu
   zeichnenden Körper im Kurierprotokoll. Kein Schlüssel gehört in die Akte.
   Die Entscheidung bindet `role`, `register`, `approve`, `expires_ns`,
   `authority` NONE und eigene Dateiverweise auf `status` und `materials`.
   Die Stelle beschafft ihre Unterlagen unabhängig. In `files` stehen die
   ursprünglichen Pfadnamen als Kennungen und die Originalbytes in Base64.
   Belege, Zeichnungen, Journal und Vorentscheidungen richten sich nach dem
   Schritt. Die Beispiele in den [Tests](../../../tests/ops/test_offline_delivery_v1.py)
   zeigen den Aufbau. Antworten und Ablehnungen bleiben über Neustarts
   gebunden. Ein beobachteter Entzug sperrt die Generation in dieser Ablage.
3. Der Kurier schreibt vor dem Prüfeingang das [Prüfarchiv](pruefarchiv.py)
   `Erhebung.json`. Dateidigest, inneren Archivdigest, Revision und
   Registerdigest getrennt sichern. Für `comparison` den Eintrag `archive`
   mit `file` (Dateiverweis), `anchor` (innerer Digest) und `register`
   mitgeben. Die Ausgabe enthält zusätzlich Bestand, Lernübergabe, Entwurf,
   Regel und Vergleich. Den neuen inneren Digest ebenfalls separat sichern.
   Für die Kaltprüfung erwartet das Modul in dieser Reihenfolge Dateipfad,
   inneren Digest, ursprünglichen Archivdigest, Revision, Registerdigest und
   einen vorhandenen privaten Zielordner außerhalb des Betriebs. Nur eine
   geprüfte Archivkopie wird geschrieben. Eingebettete Adressen werden
   nicht wiederhergestellt. Die historische Prüfung erneuert keine Freigabe.
   Archive enthalten private Belege und gehören außerhalb von Git.
4. Der synthetische Test führt vom gezeichneten Auftrag über fünf simulierte
   Sitzungen und die getrennte Modellberechnung bis zum Studienentwurf.
   Eine offene Rückgabe stoppt, Gleichstand führt zur Neuplanung. Nur ein
   Vorschlag erreicht den zweiten Kalender mit neuen Daten und Gruppen.
   Die Beobachtungen für die Auswahl sind kontrollierte Testwerte. Das
   Ergebnis belegt weder reale Erträge noch Studienzulassung oder Anwendung.
