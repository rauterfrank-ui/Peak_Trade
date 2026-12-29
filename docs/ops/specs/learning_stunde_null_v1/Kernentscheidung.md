# Stunde null 04a · CORE-Entscheidung am gebundenen Vorzustand

Der Leser in `src/learning/stunde_null_core_v1.py` dient ausschließlich der Offline-Prüfung. Kein Host importiert ihn für die Entscheidung. Der Aufrufer muss die Referenzen vor der Gegenprobe unabhängig fixieren. Selbst berechnete Hashes belegen Konsistenz, keine Herkunft und keine Freigabe.

## Vom Instrument zur Entscheidung

1. `origin` bindet ausgewähltes Instrument, native Identität und chronologisch geordnete Initialbeobachtungen über den bestehenden L1–L5-Eigentümer. Der Cursor liegt vor dem ersten mechanischen Schritt. Ein nachträglicher Entscheidungsrahmen ersetzt ihn nicht.
2. `trace` prüft Ereigniszeit, Entscheidungszeit, Sitzung, Instrument, Epoche, Kontextdigest, letzten Pfadpreis und den erneuten Distinct-Entscheid. Der Bestätigungszustand gehört derselben Sitzung und demselben Instrument. Sein vorheriger Fortschritt ist ein eigener Eingang.
3. Der vorhandene GGE liefert D an L6. L7 bindet den Scope, L8 führt R, L9 ermittelt CM und L10 entscheidet über den Regimewechsel. D, CM, Nullpunkt und R sind Preise bzw. Preisabstände desselben Instruments. CM/D hat keine Einheit. Der direkte Durchlauf muss mit dem validierten Siegel, dem Nachzustand und dessen Manifest übereinstimmen. Der integrierte Leser muss D und R tatsächlich übernehmen.
4. Der integrierte Offline-Replay bestimmt Richtung, Einzelspur und Bestätigung, Survival, Suitability, Komposition und Entry/Exit. Fehlende Komponenten bleiben leer. Die delegierte Übergabe behält zunächst den vorherigen SideState. Erst der kanonische Handoff projiziert den Folge-SideState. Kein persistierender Finalizer wird aufgerufen.
5. Die Ausgabe trennt Elternentscheidung, Regelgründe, Zustand, Menge und Orderabsicht. Wirtschaftlich gleiche Mengen werden als exakter Bruch verglichen. Eine fehlende Bindung bleibt offen. Bestätigung, Regime, Position, Auftrag, Fill und Permit sind verschiedene Tatsachen.

## Einzelfaktor und Grenzen

`compare` verlangt zwei gebundene Spuren. Nur der letzte Mark darf variieren. Kontextdigest, aktuelle Preisprojektionen, Akzeptanzergebnis und mechanisches Siegel werden als Ableitungen geprüft. Sitzungs- und Instrumentbezug, voriger Cursor, Zeit, Preispräfix, Bestätigungsstand, Lebenszyklus, Policies und übrige Eingaben bleiben paarweise fest. Eine neue technische Siegel-ID ist kein Handelssignal. Ergebniscode, gewählte Seite und Reduce-only, Begründung und Absicht werden getrennt ausgewertet. Spätere Renditen sind kein Eingang. Der Vertrag deckt den ersten versiegelten Schritt mit bekanntem Vorzustand ab. Er rekonstruiert keine fehlenden historischen Zustände.

Aktive Aufzeichnung, ambienter N1-Kontext, externe Schreibziele und produktive Parameterübergaben sperren den Versuch. Kein zusätzlicher Abruf, Preis, Datenträgerzugriff oder Wartepunkt im N1-Pfad. Gültige Vorbelege können während des Refresh gelten. Ein aktueller Stopp behält Vorrang. `BOUND_OFFLINE` ist kein Nachweis eines laufenden Kill-Switch. Keine Order, kein Training, keine Aktivierung.

`project` liest das vollständige gebundene Register und ergänzt nur den Erstfall 04a. Jede Kausal- und Semantikkette behält ihre eigene ID. Der Prüfbezug ordnet Material zu und bescheinigt keinen Betrieb. Testvertrag in `tests/learning/test_stunde_null_core_v1.py`. Änderungen unterliegen dem regulären LEARNING-Übergang.
