# Changelog

## v0.38.37 – 2026-12-31

### 🧾 Kassenbon am Handy einlesen
- **Unterbrochen heißt nicht mehr verloren:** Android kann die Home-Assistant-App beenden, während die Dateiauswahl offen ist. Beim nächsten Öffnen von DaLiegt’s erscheint wieder die Bon-Ansicht mit einem Hinweis. War das Foto schon ausgewählt, genügt „Nochmal einlesen“. Ein gelesener, noch nicht gespeicherter Bon ist samt Änderungen noch da (30 Minuten lang).
- **Fotos werden vor dem Hochladen verkleinert** (längste Seite 2000 Pixel), PDFs bleiben unverändert. Eine Anzeige zeigt, was gerade passiert. Nach einem Fehler muss die Datei nicht neu gewählt werden.
- Mehrere Dateien eines Bons dürfen zusammen höchstens 15 MB haben. Mehr als 16 MB je Anfrage nimmt Home Assistant nicht an.
- **Kamera-Diagnose:** Wird die App während der Dateiauswahl beendet, steht das jetzt im Audit-Log.

### 📥 Eingangsordner für Bons
- **Bons ohne Dateiauswahl:** DaLiegt’s liest neue Fotos und PDFs aus `/share/daliegts/bons` von selbst. Sie warten unter „Preise › Bons prüfen“ auf deine Bestätigung, die Datei wandert nach `erledigt`. Hin kommen sie über die Samba-Freigabe „share“ oder eine Sync-App am Handy, die Anleitung steht auf der Seite.
- **Mitteilung über Home Assistant**, wenn neue Bons da sind: an die Empfänger der Ablauf-Mitteilung, sonst als Hinweis in Home Assistant.
- Nicht lesbare Dateien bleiben liegen, mit Grund und „Nochmal lesen“. Dieselbe Datei wird nie doppelt gelesen. Höchstens 40 Fotos am Tag gehen an die KI.
- Die App bekommt dafür Zugriff auf den Ordner „share“. Ohne Home Assistant: Umgebungsvariable `LAGERWERK_BONS_DIR` setzen.

## v0.38.36 – 2026-12-29

### 📍 Lagerort überall gleich auswählen
- **Eine Ort-Auswahl für alle Stellen:** Tippen mit Vorschlägen (Name, Code, zugeordnetes Etikett, Pfad-Teile wie „sideboard b1“), „📍 Ort wählen“ (Favoriten, die fünf zuletzt benutzten, Durchklicken Raum › Möbel › Fach mit Raster) und 📷. Am PC mit Pfeiltasten und Enter, am Handy antippen. Ein automatischer Test prüft jedes Lagerort-Feld.
- **Der aktive Ort aus „Hier einbuchen“ steht oben.**
- **Nur eindeutige Orte:** Unter dem Feld steht der volle Pfad. Bei Unbekanntem oder Mehrdeutigem kommt dort eine Meldung, und das Absenden ist gesperrt.
- **„📍 Ort wählen“ auch ohne Eingabefeld:** im Scanner (Einlagern, Umlagern, Entnehmen, Inventur), in „Buchen“ und bei „Ohne Lagerort“.
- Behoben: Am unteren Bildschirmrand öffnete sich die Vorschlagsliste außerhalb des Bilds, z. B. beim Sammel-Umlagern. In den Dialogen unter „Lagerorte“ lag sie hinter dem Dialog. Beim Erfassen und Einfrieren von Lebensmitteln fehlten Vorschläge und Kamera.

### 🔀 Sammel-Umlagern
- **Vorschau vor dem Ausführen:** „2 Bestände → Zuhause › Stube › IKEA Sideboard › B2“. Ohne gültiges Ziel ist „Ausführen“ gesperrt.
- **Rückgängig** für die letzte eigene Sammel-Umlagerung, 24 Stunden lang über der Artikelliste. Wurde seitdem etwas davon weiter gebucht, bleibt alles, wie es ist.

## v0.38.35 – 2026-12-29

### 🏪 Lieferanten nach Bereich
- **Jeder Lieferant hat Bereiche:** Elektronik/Bauteile, Lebensmittel (Laden), Sammlung, Sonstiges, auch mehrere. Vorhandene werden beim ersten Start automatisch eingeordnet, die Liste steht im Audit-Log. Ändern unter Lieferanten.
- **Die Auswahl am Artikel zeigt nur passende Lieferanten**, mit „Alle anzeigen“ den Rest. Ein neuer Lieferant übernimmt den Bereich des Artikels.
- **Lebensmittel haben „Laden hinzufügen“** statt der Elektronik-Form: Laden, Filiale, letzter Preis, Packungsgröße, Link, bevorzugt. Der Grundpreis wird sofort ausgerechnet, auch bei verschiedenen Packungsgrößen je Laden.
- **Gleiche Läden wie im Preisverlauf:** Läden aus Kassenbons sind jetzt Lieferanten im Bereich Lebensmittel, ohne Dubletten („REWE Markt GmbH“ = „REWE“). Der letzte Preis vom Bon steht am Artikel, ein dort eingetragener Preis im Verlauf.

### 📅 MHD ändern
- **Datum antippen und ändern** oder entfernen: auf der Artikelseite am Bestand, in „Vorräte“ und „Läuft bald ab“ und auf der Scan-Karte („📅 MHD ändern“). Mit derselben Schnelleingabe wie beim Erfassen.
- Jede Änderung steht in der Historie und im Audit-Log. Die Sensoren in Home Assistant stimmen sofort, die Mitteilung von heute und der Kalender werden nachgeführt.

### 📷 Fotos in der Home-Assistant-App
- **MHD per Foto:** in der App jetzt „Aus Galerie wählen“ mit dem Hinweis, das Foto vorher mit der Kamera-App aufzunehmen. Ein laufender Scanner in der Seite wird vorher gestoppt.
- **Ein gemeinsamer Weg für alle Foto-Felder** (Cover, Artikelbild, Bon, MHD, Erkennung). Kein Feld meldet der App mehr einen Bildtyp, deshalb bietet sie dort keine Kamera an. Ein automatischer Test prüft jedes Datei-Feld.

## v0.38.34 – 2026-12-29

### Abhängigkeiten geprüft
- `pypdf` (liest PDF-Kassenbons) steht seit v0.38.33 mit fester Version in den Requirements von Server und HA-App. Nachgeprüft mit einer frischen Installation, es fehlte nichts.
- Neuer automatischer Test: Jedes im Programm benutzte Fremdpaket muss in `requirements.lock` stehen. Ein vergessenes Paket fällt damit vor der Veröffentlichung auf.

## v0.38.33 – 2026-12-29

### 📈 Preisverlauf für Lebensmittel
- **Kassenbon erfassen:** als PDF (z. B. REWE-eBon, geht ohne KI), als Foto (bis zu 3 Bilder, mit eingerichteter KI) oder von Hand. Vor dem Speichern lässt sich alles prüfen und ändern. Passt die Summe nicht, steht ein Hinweis da.
- **Einmal zuordnen, dann automatisch:** Zu jedem neuen Bontext gibt es Vorschläge, eine Suche, „Neu anlegen“ oder „Ignorieren“. DaLiegt’s merkt sich das je Laden. Pfand und Tüten werden von selbst ignoriert.
- **Grundpreis in €/kg, €/l oder €/Stück**, aus dem Gewicht auf dem Bon oder der Packungsgröße, nach Abzug von Rabatten.
- **Auswertung:** Verlauf je Artikel mit markierten Aktionen, Veränderung zum Vorjahr, größte Preissteigerungen, eigener Warenkorb-Index und Ladenvergleich. Auf Wunsch als Sensor „Warenkorb-Index“ in Home Assistant.
- **Als Vorrat einbuchen:** gekaufte Lebensmittel direkt vom Bon übernehmen, einzeln abwählbar. Das Datum danach mit „📅 MHD nachtragen“ ergänzen.

### Lidl Plus (inoffiziell, standardmäßig aus)
- Holt einmal am Tag oder auf Knopfdruck neue digitale Bons. Nötig ist das Refresh-Token des eigenen Kontos, einzutragen unter Verwaltung › Vorräte. Es wird verschlüsselt gespeichert und nie angezeigt.
- **Lidl bietet dafür keine offizielle Schnittstelle an.** Der Abruf kann jederzeit ausfallen, Fehler stehen dann sichtbar auf der Preis-Seite. Anleitung: `docs/PREISE.md`.

### Vorräte
- Die Ablauf-Mitteilung nennt eine Kochidee, wenn das Rezeptbuch (ab 0.4.0) einen „Rezeptvorschlag heute“ hat.
- Der Kalender für Home Assistant meldet sich jetzt mit Kennwort an. Bisher stand das Token in der Adresse und damit im Zugriffsprotokoll.

## v0.38.32 – 2026-12-29

### 🥫 Neuer Bereich „Vorräte“
- **Lebensmittel mit MHD oder Verbrauchsdatum**, je Artikel beliebig viele Bestände mit verschiedenen Daten. Barcodes schlägt DaLiegt’s bei Open Food Facts nach (Name, Marke, Packungsgröße, Bild). Lose Ware einfach mit Namen erfassen, auf Wunsch mit Etikett 54×17 mm (DK-11204).
- **Datum schnell eingeben:** „0327“ für 03/2027, +1 W, +1 M, +3 M, +1 J, Datumsauswahl oder mit eingerichteter KI per Foto.
- **Scannen und ausbuchen:** „✅ Verbraucht“, „½ übrig“, „🗑 Weggeworfen“ (mit Grund und Statistik), „❄️ Eingefroren“ (neues Datum, neuer Ort). Abgelaufenes: „Wegwerfen“ oder „Noch gut“. Auch der grüne Scanner erkennt Lebensmittel.
- **„Läuft bald ab“:** nach Datum sortiert, abgelaufen rot, im Vorlauf gelb.
- **Zutatenname**, z. B. „Nudeln“ für „Barilla Spaghetti Nr. 5“. Er wird vorgeschlagen und ist änderbar.
- „📥 Hier einbuchen“ gilt auch hier.

### Mitteilung über Home Assistant
- **Eine Sammelmeldung am Tag** (Standard 17 Uhr) an frei wählbare Empfänger, nur wenn etwas neu fällig ist. Vorlauf allgemein (Standard 7, 3 und 1 Tag) und je Lagerort. Einrichten unter Verwaltung › Vorräte.
- **Knöpfe „Verbraucht“, „Eingefroren“, „Später erinnern“.** Sie gelten dem dringendsten Lebensmittel, danach rückt das nächste nach. Ein Tipp auf die Mitteilung öffnet „Läuft bald ab“.
- Sensoren `sensor.daliegts_mhd_bald_faellig` und `sensor.daliegts_mhd_abgelaufen`, Kalender „MHD Vorräte“ per Knopfdruck.

### Schnittstelle fürs Rezeptbuch
- `GET /api/vorraete` (Lese-Token) und `POST /api/vorraete/verbrauchen` (eigenes Schreib-Token). Die Tokens erzeugst du unter Verwaltung › Vorräte, sie gelten nur dort.

### Bestand
- Beim Umlagern einer Teilmenge behält der neue Bestand sein Ablaufdatum. Bisher ging es dabei verloren.

## v0.38.31 – 2026-12-29

### „📥 Hier einbuchen“: aktiver Lagerort
- **Am Ort stehen, einmal „Hier einbuchen“ tippen, dann nur noch erfassen.** Oben auf jeder Seite steht „Einbuchen in: Stube › IKEA Sideboard › B1“, bis zum ✕ oder bis zu einem anderen Ort. Gilt je Gerät und bleibt nach dem Neuladen.
- **Neue Artikel, Tonträger, Bücher und Videos** haben den Ort und Menge 1 schon eingetragen, egal ob über Scan, Auswahl oder „Neu“. Nach dem Speichern geht es zurück zum Scanner.
- **Bekannter Code:** Karte mit „+1 hier zubuchen“, „Hierher umlagern“ (zeigt den bisherigen Ort) und „Öffnen“. Ohne Tippen wird nichts verschoben.
- **Zähler** „7 hier eingebucht“ und **↶** für die letzte Buchung. Der Artikel selbst bleibt beim Rückgängigmachen bestehen.
- **„▦ Fach“** wechselt das Fach im selben Möbel, ohne den Zähler zu verlieren. Ein gescanntes Ort-Etikett wechselt den aktiven Ort.
- Die Ort-Seite zeigt neue Einträge von selbst.

### Etiketten sind nie Pflicht
- **„📍 Ort wählen“** in der Leiste und im Scanner: Suche (auch „sideboard b1“), Favoriten, die fünf zuletzt benutzten Orte und Durchklicken bis zum Fach, bei Rasterorten als Bild.
- **⭐ Favorit** auf der Ort-Seite.
- **„Kein Etikett“** beim Bearbeiten eines Orts, gilt auch für seine Unterorte. Der Sammeldruck überspringt sie und nennt die Anzahl.

Ohne aktiven Ort bleibt alles wie bisher.

## v0.38.30 – 2026-12-29

### Sammlung: „Wert schätzen“ geht jetzt auch ohne KI
- **Preisquellen zuerst, KI nur noch als letzter Weg:** Tonträger bei Discogs (über Discogs-ID, mit Token auch über den Barcode), Bücher bei Google Books über die ISBN, Videos über aktuelle eBay-Angebote zum Barcode (Median, ohne Versand).
- **eBay braucht einen eigenen kostenlosen Schlüssel:** Verwaltung › Sammlung › Videos (App-ID und Cert-ID aus dem eBay-Entwicklerkonto). Verkaufte Artikel gibt eBay darüber nicht heraus, der Wert liegt daher eher zu hoch.
- **Anzeige mit Herkunft**, z. B. „ca. 4,50 € (Discogs, 3 Angebote, 29.12.2026)“, dazu die Spanne. Google Books nennt oft den Preis des E-Books, das steht dann dabei.
- **„✏️ Von Hand“** bei Tonträgern, Büchern und Videos. Ein eigener Wert hat Vorrang und wird nie überschrieben. KI-Schätzungen bleiben Vorschläge zum Übernehmen.
- **„Werte schätzen (n)“** in der Sammlung schätzt alle angezeigten Medien ohne Wert im Hintergrund, mit Fortschritt und Abbrechen. Die Dienste werden geschont, nach 15 Minuten übernimmt der Nachtlauf den Rest. Neuer Filter „Wert: ohne / mit“.

### KI: der echte Grund statt „keine KI eingerichtet oder keine Antwort“
- Meldungen unterscheiden: ausgeschaltet, kein Schlüssel, Schlüssel ungültig, Kontingent erschöpft, Zeitüberschreitung, DNS, Zertifikat nicht anerkannt. Ein Zertifikatsfehler hieß bisher fälschlich „Kein Internet“.
- **Behoben: Einstellungen, die neue Gemini-Modelle nicht mehr annehmen.** DaLiegt’s wählt automatisch das neueste Flash-Modell, schickte aber weiter die alte Einstellung „temperature“ mit.
- **Behoben: „Verbindung testen“ konnte grün sein, obwohl echte Anfragen scheiterten.** Der Test nimmt jetzt denselben Weg.
- Klappt der Verbindungsaufbau nicht, folgt ein zweiter Versuch über IPv4 mit den Zertifikaten des Betriebssystems.
- **Neu: Anbieter „Home Assistant (KI-Aufgabe)“.** Nutzt die in Home Assistant eingerichtete KI, denselben Weg wie das Rezeptbuch, ohne eigenen Schlüssel. Fotos liegen dafür kurz im Medienordner von Home Assistant.

## v0.38.29 – 2026-12-29

### Videos: Händlertitel führen zum Film
- **Behoben: „Il Mio Nome È Nessuno (german Import)“ fand nichts.** Zusätze wie (german Import), [Blu-ray], 4K UHD, Steelbook, Collector’s Edition, FSK und Disc-Anzahl fallen vor der Suche weg, Klammern immer. Gesucht wird auf Deutsch und Englisch, dazu zählen Original- und alternative Titel. Ergebnis hier: „Mein Name ist Nobody“ (1973).
- **Nennt der Händler einen Titel, gibt es immer einen Video-Vorschlag** statt „Nichts gefunden“, mit Poster, Jahr und Originaltitel. Ausnahme: Die Produktkategorie sagt klar etwas anderes.
- **Fehlt der TMDb-Schlüssel, steht das jetzt deutlich in der Auswahl**, mit Link zu Verwaltung › Sammlung.

### Freie Suche beim Anlegen
- Video, Tonträger und Buch haben ein Feld „Freie Suche“, z. B. „U2 Achtung Baby“ oder „Herrndorf Tschick“. Die Treffer erscheinen mit Cover zum Übernehmen. Kopierte Händlertitel werden dabei bereinigt.

### Home-Assistant-App: Foto ohne Absturz
- **Behoben:** Neuere Versionen der HA-App bieten bei jedem Bild-Feld selbst die Kamera-App an. Wählt man sie, kann Android die HA-App beenden. DaLiegt’s öffnet dort jetzt nur noch die Dateiauswahl.
- Statt „Fotografieren“ steht dort „🖼 Aus Galerie wählen“ mit dem Hinweis, das Foto vorher mit der Kamera-App aufzunehmen. Gilt für alle Fotos: Cover, Artikel, Lagerorte, Bauteil- und Hüllen-Erkennung. Im normalen Browser bleibt „Fotografieren“.

### Keine Tastatur nach dem Scan
- Auf Handy und Tablet springt der Cursor nicht mehr von selbst in ein Feld, weder nach einem Scan noch beim Öffnen einer Seite.
- Am PC bleibt das Scanfeld bereit, ebenso auf Geräten mit der Einstellung „Grüner Scan-Knopf: Handscanner“.

## v0.38.28 – 2026-12-29

### Ein Scanner für alles: Tonträger, Buch oder Video wird erkannt
- **Grüner Scanner:** Ist ein Barcode oder eine ISBN noch unbekannt, schlägt DaLiegt’s selbst nach. ISBN ergibt ein Buch, sonst fragen Musik- und Filmdienste gleichzeitig (höchstens 8 Sekunden).
  - Passt genau eine Art, öffnet sich gleich die passende Anlegen-Seite mit den gefundenen Daten.
  - Passen mehrere oder keine, kommt eine Auswahl „💿 Tonträger · 📖 Buch · 🎬 Video · 📦 Artikel“ mit den Vorschlägen. Ohne Treffer gibt es dort auch „Per Foto erkennen“.
  - Ist gerade ein Artikel, Ort oder Bestand gewählt, bleibt die Seite stehen. Der Code lässt sich dann wie bisher zuordnen.
- **Neu: „Sammlung scannen“** in der Kopfzeile der Sammlung, für gemischte Stapel:
  - Lagerort vorab wählen, auch per Etikett und mit Unterort-Auswahl. Dann einfach nacheinander scannen.
  - Eindeutige Treffer werden gleich gespeichert, der Zähler zeigt „12 erfasst“. Abschaltbar mit „automatisch speichern“.
  - Bei Rückfragen genügt ein Tipp. Wer das Formular öffnet, landet nach dem Speichern wieder im Stapel.
- Gleich für den Scanner der HA-App, die Kamera in der Seite und Handscanner. „Platten scannen“, „Bücher scannen“ und „Videos scannen“ bleiben und legen die Art fest.
- **Behoben: Handscanner und unbekannter Barcode.** Der Code landete in der Namenssuche („Nichts gefunden“) oder brachte nur eine Meldung.
- **Behoben:** Beim Öffnen einer Anlegen-Seite mit Barcode lief die Online-Suche doppelt.

## v0.38.27 – 2026-12-29

### Sammlung: neue Abteilung „🎬 Videos“
- **DVD, Blu-ray, 4K UHD, VHS, Video-CD, LaserDisc, Video8/Hi8, Super-8/Film:** mit Titel, Regie, Darstellern, FSK, Laufzeit, Ausgabe (z. B. Steelbook), Serie/Staffel/Folge, Sprachen, Discs, Zustand, Cover, Notizen und „digitalisiert“. Gleiche Bedienung, Filter und Ansichten wie bei Tonträgern und Büchern.
- **Videos scannen:** Barcodes nacheinander mit dem Scanner der HA-App, der Kamera oder einem Handscanner. Lagerort (mit Unterort-Auswahl), Medium und Zustand gelten für die ganze Serie. Ohne Barcode den Titel eintippen.
- **Woher die Daten kommen:** Der Titel zum Barcode kommt von UPCitemdb (frei, 100 Anfragen am Tag). Filmdaten und Poster kommen von TMDb, dafür ist ein kostenloser Schlüssel nötig: Verwaltung › Sammlung. Ohne Schlüssel wird nur der Titel übernommen.
- **Per Foto erkennen:** Die eingestellte KI liest die Hülle, der Barcode wird direkt aus dem Foto gelesen. Unsichere Felder sind gelb.
- **Dubletten:** gleicher Barcode, gleiche TMDb-ID oder gleicher Titel mit gleichem Jahr, jeweils auf demselben Medium. Gibt es den Film schon auf einem anderen Medium, fragt DaLiegt’s nach. Staffeln einer Serie zählen einzeln.
- **Wert:** „Wert schätzen“ per KI als Vorschlag zum Übernehmen, dazu ein Link zu verkauften Artikeln bei eBay. Auf Wunsch schätzt der Nachtlauf bis zu 10 Videos ohne Wert, ebenfalls nur als Vorschlag.
- Etiketten, Artikelsuche, Statistik, Export und Home-Assistant-Übersicht (`videos` in `/api/v1/summary`) kennen Videos. Ein unbekannter Barcode im normalen Scanner lässt sich „Als Video erfassen“.

### Sammlung: Filter „Lagerort“
- **Behoben: Das Feld zeigte „alle“, obwohl gefiltert wurde**, wenn am gewählten Ort nichts (mehr) lag. Der gewählte Ort steht jetzt immer in der Liste.
- **Neu: Anzahl je Ort und „ohne Lagerort“.** Liegt laut Bestand nichts an einem Ort, bot das Feld bisher nur „alle“ an, ohne Erklärung.
- Verlorene und verbrauchte Exemplare zählen nicht mehr mit.

### Lagerort-Felder
- **Behoben:** Kam man schnell ins Feld zurück (z. B. nach der Unterort-Auswahl), konnten die Vorschläge gleich wieder verschwinden.

## v0.38.26 – 2026-12-29

### Barcode im Scanner einem Artikel zuordnen
- **Behoben: „Code zu <Artikel>“ im Scanner meldete Erfolg, speicherte den Barcode aber nicht.** Betroffen waren v0.38.1 bis v0.38.25. Codes für Lagerorte und einzelne Bestände wurden immer gespeichert, ebenso Codes, die auf der Artikelseite oder beim Neuanlegen eingetragen wurden.
- Gehört der Code schon zu etwas anderem, kommt eine Meldung mit dem Besitzer. Überschrieben wird nichts.
- **Bitte prüfen:** Codes, die in dieser Zeit so zugeordnet wurden, fehlen und lassen sich nicht wiederherstellen. Meldet der Scanner einen davon als unbekannt, einfach noch einmal zuordnen.

## v0.38.25 – 2026-12-29

### Unterort nach dem Scan auswählen
- **Ein Etikett pro Setzkasten genügt.** Hat der gescannte Ort Unterorte (Setzkasten, Magazin, Fach mit Abteilen), öffnet sich eine Auswahl:
  - Möbel mit Raster als Bild: Kästchen so groß wie im Möbel, belegte mit Artikel und Menge, leere gestrichelt. Sonst als Liste.
  - Mehrstufig mit „Zurück“: Regal → Setzkasten → Kästchen. Oben steht immer „Hier (ganzer …)“.
  - Vorgeschlagen wird der Platz, an dem der Artikel schon liegt, sonst der erste leere. Beim Umlagern zählt der bisherige Platz nicht.
  - Antippen lässt das Kästchen kurz leuchten (Farbe „Suchen“), noch einmal antippen oder „✓“ bestätigt.
  - Am PC mit Pfeiltasten, Enter, Rücktaste (zurück) und Esc. Danach ist das Scanfeld wieder bereit.
- **Gilt überall:** Scan-Seite in allen Modi, Buchen, 📷 an Lagerort-Feldern, Handscanner im Feld und auf jeder Seite, Lageransicht, „Ohne Lagerort“, Platten-Scan. Auch wer einen solchen Ort aus der Vorschlagsliste wählt, wird gefragt. Nicht gefragt wird beim Tippen in Such-, Etiketten- und Verschiebe-Feldern.
- **Scanner der Home-Assistant-App:** Er schließt sich vor der Auswahl und öffnet sich bei Serien erst danach wieder.
- **Etiketten-Modus:** Das Möbel lässt sich jetzt auch durch Scannen seines Etiketts wählen.

### Setzkästen anlegen
- **Neu: „🧰 Setzkasten“** am Lagerort und im Lagermöbel-Assistenten.
- **Raster per Finger oder Maus:** Über mehrere Kästchen ziehen oder zwei Ecken antippen fasst sie zusammen. Kästchen lassen sich wieder teilen oder als Lücke leer lassen. Die Zahlenfelder gibt es weiterhin.
- **Neue Benennung nach dem Möbel:** „Setzkasten 1.A1“ oder „Setzkasten 1.7“. Beim Umbenennen des Möbels ziehen diese Namen mit. Im Raster steht nur der kurze Teil.
- **Duplizieren** schlägt den nächsten freien Namen vor („Setzkasten 2“) und legt auf Wunsch bis zu 20 Kopien auf einmal an.
- **Etikett für den ganzen Kasten** mit Name, Code und kleinem Rasterbild, passend für 17×54 mm. Daneben „Etikett je Fach“. Beides sofort oder über die Druckwarteschlange. „Rasterbild“ gibt es auch als Feld im Etiketten-Designer.

### Ortssuche
- **„Setzkasten 2/B3“ und „2/B3“** finden das Kästchen. Der direkt übergeordnete Ort geht dabei vor (Setzkasten 2 vor Regal 2). Passen mehrere gleich gut, wird nachgefragt.

## v0.38.24 – 2026-12-28

### Grüner Scan-Knopf passt sich dem Gerät an
- **Behoben: In der Home-Assistant-App öffnete der grüne Knopf (oben und „Scannen“ unten) keinen Scanner.** Er war nur ein Link auf die Scan-Seite und verließ sich auf den Autostart, den es dort seit v0.38.23 nicht mehr gibt. Jetzt lädt erst die Seite fertig, dann öffnet sich der Scanner der App. Ist die Scan-Seite schon offen, öffnet er sich sofort.
- **Handy-Browser:** wie bisher die Kamera in der Seite.
- **PC:** Auf der Scan-Seite startet keine Kamera mehr. Das Eingabefeld ist sofort bereit („⌨ Bereit für Handscanner“) und bleibt es nach jedem Scan. „📷 Kamera“ gibt es weiterhin als Knopf.
- **Neu unter Verwaltung › Einstellungen und unter „Konto“: „Dieses Gerät“** (gilt nur für den jeweiligen Browser):
  - „Grüner Scan-Knopf“: automatisch, Kamera oder Handscanner.
  - „Handscanner auf jeder Seite erkennen“: an oder aus. Die Erkennung selbst gibt es schon länger, bisher war sie nicht abschaltbar.
- **Handscanner auf der Scan-Seite:** Codes werden auch mit falscher Tastaturbelegung am Scanner erkannt (ß statt -, y/z vertauscht).
- **Testdruck-Code:** Wer den Code des Messmusters scannt, bekommt eine Erklärung. Er lässt sich auch nicht mehr versehentlich einem Fach oder Artikel zuordnen.

## v0.38.23 – 2026-12-28

### Scanner der Home-Assistant-App (hilft, wenn die App beim Öffnen der Kamera abstürzt)
- **In der Home-Assistant-App scannt jetzt deren eigener Barcode-Scanner** statt der Kamera in der Seite. Auf manchen Handys (z. B. Xiaomi) stürzt Android System WebView ab, sobald eine Webseite die Kamera öffnet.
  - Gilt überall: Scanner-Seite mit Inventur und Etiketten-Modus, Buchen, 📷 an Lagerort-Feldern, „Ohne Lagerort“, Platten und Bücher. Die Codes werden verarbeitet wie bisher.
  - Im Browser und in App-Versionen ohne eigenen Scanner bleibt es bei der Kamera in der Seite.
- **Mehrere Codes hintereinander** (Etiketten-Modus, Inventur, Einräumen, Umbuchen, Platten- und ISBN-Serienscan): Der Scanner öffnet sich nach jedem Treffer wieder und zeigt das letzte Ergebnis an, bis „Fertig“. Braucht die Seite eine Eingabe, bleibt er zu.
- Der Scanner der App verdeckt die ganze Seite. Er startet deshalb nie von selbst, auch wenn „Kamera auf Scan-Seiten automatisch starten“ an ist.
- **Neue Einstellung „Scanner“** unter Verwaltung › Einstellungen: automatisch, nativ (HA-App) oder in der Seite.
- **Fotos in der Home-Assistant-App** kommen aus dem Dateidialog statt aus der Kamera in der Seite. Am sichersten ist ein Foto aus der Galerie: Die Auswahl „Kamera“ startet die Kamera-App, und Android kann die Home-Assistant-App dabei beenden.
- **Kamera-Diagnose** nennt den benutzten Weg: Scanner der HA-App, Kamera in der Seite oder Dateidialog.

## v0.38.22 – 2026-12-28

### Kamera schont das Gerät (Abstürze der Home-Assistant-App beim Scannen, z. B. Xiaomi)
- **Behoben: Die Kamera lief unbemerkt weiter.**
  - Wurde der 📷-Dialog am Lagerort-Feld geschlossen, bevor die Kamera bereit war, blieb sie samt Barcode-Erkennung an.
  - Der Scanner am Lagerort-Feld und in „Ohne Lagerort“ lief auch weiter, wenn die App in den Hintergrund ging.
  - Nach schnellen Neustarts liefen mehrere Erkennungen gleichzeitig.
  - Beim Fotografieren auf der Scan-Seite waren zwei Kamera-Streams offen.
- **Nur noch eine Kamera für die ganze Seite.** Vor jedem Start wird alles gestoppt, danach folgen 300 ms Pause, auch beim Kamera-Wechsel. In den Hintergrund: sofort aus. Zurück: nach kurzer Pause wieder an.
- **Kleinere Bilder:** Scannen mit 1280×720 (höchstens 1920×1080 und 30 Bilder/s), bei Fehlern automatisch mit 640×480. Fotos höchstens 1920×1080 statt des Kamera-Maximums.
- **Gedrosselte Erkennung:** höchstens 6–7 Bilder/s, verkleinert und meist nur die Bildmitte. Versagt der eingebaute Erkenner des Geräts, übernimmt zxing.
- **Neue Einstellung „Kamera schonend (für ältere/Xiaomi-Geräte)“** unter Verwaltung › Einstellungen: 640×480, keine Kamera-Auswahl, kein Neustart von selbst.
- **Kamera-Diagnose** im Audit-Log (Bereich „Kamera-Diagnose“): Start, Stopp und Fehler mit Gerät und WebView-Version. Wurde die App bei laufender Kamera beendet, steht das beim nächsten Öffnen als „App vermutlich abgestürzt“ dabei. Gespeichert werden die letzten 300 Einträge.

## v0.38.21 – 2026-12-28

### QR-Codes auf kleinen Etiketten besser lesbar (z. B. 17×54 mm, Brother QL-820NWB)
- **Freie Ruhezone um jeden QR-Code:** 4 Module, wo der Platz reicht, sonst mindestens 2. Das gilt für alle Vorlagen, im Direktdruck und beim Druck über den Browser.
- **Messmuster:** Die mm-Striche enden jetzt vor der Ruhezone des QR-Codes, der Rahmen bleibt außerhalb.
- **Scharfe Module:** Jedes Modul ist eine ganze Zahl von Druckerpunkten groß. Wird ein Etikett für eine schmalere Rolle verkleinert, wird der QR-Code neu gezeichnet statt mitverkleinert. Bisher wurden seine Module dabei ungleich breit.
- **Fehlerkorrektur fest auf M.** Bisher wurde sie je nach Textlänge automatisch auf Q oder H angehoben.

## v0.38.20 – 2026-12-28

### Etikett gleich mitdrucken, Druckwarteschlange
- **Häkchen „🖨 Etikett drucken“** beim Anlegen und Einlagern:
  - Neuer Artikel, Katalog „Übernehmen“, Ergebnis von „Bauteil erkennen“ und Tüten-Etikett, Einlagern/Umlagern am Artikel, „Ohne Lagerort“, Scanner und „Buchen“.
  - Standard aus. Der Zustand wird je Benutzer gemerkt und gilt überall, auch auf anderen Geräten.
  - Daneben wählbar: „sofort“ oder „in die Warteschlange“.
  - Gedruckt wird das Bestands-Etikett mit Menge und Fach. Ohne Fach oder ohne Menge wird es das Artikel-Etikett.
- **Inventur** (Fach, Stichprobe und Scanner): 🖨 je Zeile, „Alle Etiketten dieses Fachs drucken“ und „Fach-Etikett drucken“. Ist die Menge geändert, aber noch nicht gespeichert, kommt ein Hinweis statt eines falschen Etiketts.
- **Druckwarteschlange** unter „Etiketten“, Zähler „🖨 5“ am Menü:
  - Gesammelt drucken auf dem Etikettendrucker oder als A4-Bogen. Lagerorte, Artikel und Bestände dürfen auf einem Bogen gemischt sein, angebrochene Bögen gehen mit Start-Position.
  - Gezeichnet wird mit dem Stand beim Druck. Dasselbe Etikett liegt nur einmal in der Liste, die Anzahl ist änderbar.
  - Der A4-Bogen über den Browser geht auch ohne Pro.
- **Drucker nicht erreichbar:** Das Etikett landet mit Meldung in der Warteschlange, die Buchung bleibt gespeichert. Das gilt auch für „Nachdrucken“, Direktdruck und neue Filament-Spulen. Auf einen ausgeschalteten Drucker wird nur noch 4 s statt 15 s gewartet.
- **Handy:** Druck läuft über den Server oder die Warteschlange, ohne Datei und ohne Druckdialog.
- **Bestands-Etikett zeigt jetzt das Fach:** Die Standardvorlage enthielt bisher nur Name, Menge, Charge und Code. Neue Standardvorlage „Bestand – Menge und Fach 55×16“ mit dem neuen Feld „Menge + Charge“. Die alte Vorlage bleibt auswählbar, selbst gestaltete Standardvorlagen werden nicht verändert.
- API: `label: "print" | "queue"` bei `/api/v1/stock/add`, `/stock/move`, `/items/quick` und `/ohne-lagerort/einlagern`.
- Datenbank: Migration 0024 (Tabelle `label_queue`). Die Warteschlange ist nicht Teil des Exports.

## v0.38.18 – 2026-12-20

### WLED: Status, Abschalten trotz Binäruhr, gemeinsamer Zeitplan, Uhr-Start um 07:00, kein Aufblitzen
- **Behoben: Binäruhr und LEDs schalteten sich tagsüber nicht ab.** Solange die Uhr in ihrem Zeitfenster war, sperrte sie das Ausschalten nach Inaktivität.
  - Neue Einstellung bei der Uhr: „Uhr auch nach Inaktivität ausschalten“ (Standard an, auch für vorhandene Uhren).
  - Nach X Minuten ohne Nutzung: Countdown → Pause → Steckdose aus. Die Uhr pausiert bis zur nächsten Nutzung oder bis zum nächsten Beginn der Betriebszeit.
  - Ist „beim Öffnen von Suche und Orten einschalten“ an, zählt auch das Öffnen dieser Seiten als Nutzung.
  - Optional „nur bei Anwesenheit“ (über `POST /api/v1/presence`): niemand da = aus.
- **Behoben: Die Uhr schaltete die Steckdose morgens nicht ein.** Der Merker „von Hand ausgeschaltet“ blieb nach jedem Ausschalten am Abend gesetzt, auch nach dem automatischen am Ende des Zeitfensters, und sperrte das Einschalten um 07:00.
  - Antwortet WLED zweimal nicht, obwohl die Steckdose als „an“ gilt (z. B. in Home Assistant ausgeschaltet), schaltet die Uhr sie einmal neu ein.
- **Behoben: Beim Wechsel von der Fach-Anzeige zur Binäruhr blitzten alle LEDs auf.** Dazwischen ging ein eigener „aus“-Befehl hinaus, der das Segment mit seiner alten Farbe freigab; die Uhr folgte erst bis zu 1 s später.
  - Jeder Wechsel ist jetzt ein einziger Befehl mit dem fertigen Bild und `"transition": 0`: Fach → Uhr, Fach → aus, Fach → Ruhemodus, Ruhemodus ↔ Uhr, Beginn und Ende des Countdowns und das erste Bild nach dem Einschalten der Steckdose.
  - Effekt und Farbe von vorher setzt DaLiegt’s einige Sekunden später zurück, wenn der Streifen dunkel ist.
- **Status** oben auf der WLED-Seite (alle 5 s aktualisiert, solange sie sichtbar ist) und als Punkt beim Menüeintrag „WLED“:
  - Steckdose mit letztem Schaltbefehl, je Controller Erreichbarkeit, Helligkeit und was gerade läuft, Binäruhr, „aus in mm:ss“ oder „blockiert durch …“.
  - Knöpfe: Steckdose an/aus, Uhr starten/pausieren, Langsam ausschalten, Alle LEDs aus.
  - Auch als `GET /api/v1/wled/status`.
- **Ereignisprotokoll** auf der WLED-Seite und unter `GET /api/v1/wled/events`: letzte 50 Einträge mit Zeit und Grund, seit dem Programmstart.
- **„🗓 Zeitplan & Ausschalten“ je Controller** ersetzt die doppelten Felder von Binäruhr, Ruhemodus und Steckdose:
  - Eine Betriebszeit für Uhr und Ruhemodus, eine Wartezeit mit Auswahl (nichts, Ruhemodus-Effekt, Binäruhr, ausschalten) und eine Auswahl für außerhalb der Betriebszeit.
  - Jede Zeile zeigt „Jetzt: …“.
  - Bisherige Werte werden übernommen. Passen sie nicht zusammen, steht ein Hinweis dabei, bis der Zeitplan gespeichert ist.
  - Gespeichert unter `wled.schedule.<id>`, damit in Sicherung und Export enthalten.

## v0.38.17 – 2026-12-19

### Farbwahl im Abschnitt „⏻ Ausschalten“
- **Behoben:** Bei gesetztem „wie ‚Suchen‘“ war das Farbfeld ausgeblendet. Neben dem Häkchen stand nur das Farbsymbol, die Farbe ließ sich nicht wählen.
- **Farbe:**
  - Vorschau-Punkt und Farbfeld sind immer sichtbar, wie bei „Farben je Anlass“.
  - Bei „wie ‚Suchen‘“ zeigt das Feld ausgegraut die aktuelle Suchen-Farbe. Ein Klick hinein entfernt das Häkchen und öffnet die Auswahl.
  - Häkchen entfernen: Das Feld ist aktiv und mit der Suchen-Farbe vorbelegt.
- **Helligkeit genauso:** eigenes Häkchen „wie ‚Suchen‘“. Regler und Zahlenfeld zeigen dann ausgegraut die Suchen-Helligkeit; Antippen übernimmt sie als eigenen Wert.
- Die eigene Farbe und Helligkeit werden gespeichert und nach dem Neuladen wieder aktiv angezeigt.

## v0.38.16 – 2026-12-19

### „Langsam ausschalten“ pausiert auch die Binäruhr
- **Problem:** „Langsam ausschalten“ im Uhr-Zeitfenster wirkte tagsüber praktisch nicht. Die Binäruhr startete zur nächsten Minute wieder, brach damit die Pause vor „Steckdose aus“ ab, und die Steckdose blieb an.
- **Jetzt halten „Langsam ausschalten“ und „Alle LEDs aus“ die Uhr an,** bis
  - zur nächsten Nutzung (Fach, 💡, Scan, API locate, Wand antippen) oder
  - zum nächsten Beginn des Uhr-Zeitfensters, also meist am nächsten Morgen. Bei ganztägigem Zeitfenster ist das der nächste Tag zur Startzeit.
  Einen automatischen Neustart zur nächsten Minute gibt es nicht mehr. Die angehaltene Uhr weckt die Steckdose nicht und hält sie auch nicht an.
- **WLED-Seite:** Bei der Uhr steht „⏸ Binäruhr pausiert bis zur nächsten Nutzung“ mit Knopf „Uhr jetzt wieder starten“.
- **Unverändert wie in v0.38.15:** automatisches Ausschalten nach Inaktivität und Ende des Zeitfensters.

## v0.38.15 – 2026-12-19

### Pause zwischen letzter LED und „Steckdose aus“
- **Neue Einstellung** im Abschnitt „⏻ Ausschalten“ je Controller: „Steckdose aus nach … s“.
  - 0–600 s, Standard 10 s, 0 = sofort, leer = Steckdose bleibt an.
  - Gespeichert unter `wled.fade.<id>`, damit in Sicherung und Export enthalten. Ältere Einstellungen ohne das Feld bekommen 10 s.
- **Gilt für:**
  - Knopf „Langsam ausschalten“: schaltet jetzt auch die Steckdose aus, nach der Pause.
  - „Alle LEDs aus“ mit Option Countdown.
  - Automatisches Ausschalten nach Inaktivität: bisher sofort nach dem Countdown, jetzt nach der Pause; ist das Feld leer, weiter sofort.
  - Ende des Uhr-Zeitfensters: weiter nur, wenn auch die Inaktivitätszeit abgelaufen ist.
  - „Countdown testen“ schaltet die Steckdose nie aus.
  - Bei mehreren Controllern gilt die längste eingestellte Pause.
- **Status** auf der WLED-Seite während der Pause: „Steckdose geht in … s aus“ mit Knopf „Anlassen“.
- **Abbruch:** Jede Anzeige (Fach, 💡, Scan, API locate) oder ein neuer Uhr-Start im Zeitfenster bricht die Pause ab. Die Steckdose bleibt an, WLED wird ohne Neustart normal genutzt, und der Inaktivitäts-Timer beginnt neu.

## v0.38.14 – 2026-12-19

### Abschalt-Animation: LEDs zählen langsam herunter
- **Ablauf:**
  1. Binäruhr, Ruhemodus-Effekt und laufende Fach-Anzeigen stoppen, gesammelte Anzeigen verwerfen.
  2. Alle eingerichteten LEDs des Controllers leuchten (Anzahl aus der Controller-Einstellung, Kantenleisten auf dem Controller eingeschlossen).
  3. Im Takt geht eine LED nach der anderen aus. Gesendet wird je Schritt nur der eine Bereich (`"i":[n, n+1, "000000"]`), nicht das ganze Bild; der Takt läuft im Hintergrund.
  4. Zum Schluss geht der Controller aus, beim automatischen Ausschalten danach die Steckdose.
- **Wann:**
  - Beim automatischen Ausschalten der Steckdose nach X Minuten ohne Nutzung.
  - Am Ende des Uhr-Zeitfensters. Die Steckdose geht danach nur aus, wenn die Inaktivitätszeit ebenfalls abgelaufen ist.
  - Per neuem Knopf „Langsam ausschalten“ auf der WLED-Seite (alle Controller; die Steckdose bleibt an).
  - „Alle LEDs aus“ (auch `/api/v1/leds/off`) bleibt sofort aus, außer bei der Option „auch bei Alle LEDs aus“.
- **Abbruch:** Eine Anzeige (Fach, 💡, Scan, API locate) bricht den Countdown sofort ab und zeigt normal an; die Steckdose bleibt dann an und der Inaktivitäts-Timer beginnt neu. Erneutes „Alle LEDs aus“ während des Countdowns schaltet sofort aus. Ist WLED mittendrin nicht erreichbar, wird der Rest übersprungen.
- **Einstellungen je Controller** (Abschnitt „Ausschalten“):
  - An/aus, Takt (0,1–5 s, Standard 1 s) oder Gesamtdauer.
  - Richtung: Ende → Anfang, Anfang → Ende oder von außen zur Mitte.
  - Farbe und Helligkeit, Standard wie „Suchen“.
  - Option „auch bei Alle LEDs aus“ und Knopf „Countdown testen“ (ungespeichert).
  - Gespeichert unter `wled.fade.<id>`, damit in Sicherung und Export enthalten.

## v0.38.13 – 2026-12-19

### WLED nach dem Einschalten der Steckdose abwarten
- **Ursache** der Meldung „Binäruhr: 5× nicht erreichbar (ConnectError …) – nächster Versuch in 80 s“:
  - Nach einem Neustart von DaLiegt’s (z. B. Update der HA-App) ist der Zustand der Steckdose unbekannt. Die Binäruhr hat dann einfach gesendet, auch wenn die Steckdose aus war.
  - Die Uhr hat die Steckdose nie selbst eingeschaltet. Der Inaktivitäts-Timer hat sie auch mitten im Uhr-Zeitfenster ausgeschaltet.
  - Wurde die Steckdose eingeschaltet (Fach anzeigen oder „beim Öffnen von Suche/Orten einschalten“), galt sie sofort als „an“. Die Uhr und gleichzeitige Anzeigen sendeten, während WLED noch bootete. Der Seitenaufruf wartete nur blind 10 s, ohne WLED abzufragen.
  - Jeder dieser Versuche zählte als Fehler mit wachsendem Abstand. Sobald WLED im WLAN war, ging es von selbst.
- **Startphase nach dem Einschalten:**
  - WLED wird bis zu 45 s über `/json/info` abgefragt; gesendet wird, sobald es antwortet. Eine höhere „Startzeit nach dem Einschalten“ in den Einstellungen verlängert die Abfrage.
  - Alle Beteiligten warten auf denselben Start: Anzeige, Seitenaufruf und Binäruhr.
  - Währenddessen steht „Steckdose an – WLED startet …“ (WLED-Seite, Meldung nach 💡) statt eines Fehlers.
- **Anzeigen während des Starts** werden gesammelt und danach gesendet; der letzte Zustand gewinnt. Der Aufruf wartet nicht mehr bis zu 10 s. „Alle LEDs aus“ verwirft gesammelte Anzeigen.
- **Binäruhr:**
  - Im aktiven Zeitfenster schaltet sie die Steckdose bei Bedarf selbst ein, auch wenn deren Zustand nach einem Neustart unbekannt ist.
  - Außerhalb des Zeitfensters, bei ausgeschalteter Uhr und nach „Alle LEDs aus“ schaltet sie nicht ein.
  - Fehlerzähler und Backoff beginnen erst nach der Startzeit.
  - Lässt sich die Steckdose selbst nicht schalten, versucht die Uhr es höchstens einmal pro Minute.
- **Fehlermeldung** nur, wenn WLED nach Einschalten und Startzeit weiter nicht antwortet, dann mit Hinweis: „Steckdose an? IP-Adresse von WLED (…) richtig?“
- **Ausschalten nach Inaktivität** (wie bisher nach X Minuten ohne Nutzung) erfolgt nicht, solange die Binäruhr in ihrem Zeitfenster läuft, etwas leuchtet oder WLED gerade startet.

## v0.38.12 – 2026-12-19

### Helligkeit je Farbe (Anlässe und Binäruhr)
- **Farben je Anlass** (Einlagern, Auslagern, Umbuchen, Suchen/Anzeigen/💡, Inventur):
  - Neben jedem Farbwähler ein Helligkeitsregler 1–100 % (Standard 100 %).
  - Ein Vorschau-Punkt zeigt die Farbe in der eingestellten Helligkeit, „Standard“ setzt auf 100 % zurück.
  - Die Farbpunkte in der Überschrift zeigen die Helligkeit mit an.
- **Binäruhr:** zusätzlich zur Gesamthelligkeit (1–255, bleibt die Obergrenze) ein eigener Regler 1–100 % je Gruppe (Stunden, Minuten, Sekunden). Die Vorschau der Uhr zeigt die gedimmten Farben.
- **Umsetzung:**
  - Die Farbe wird vor dem Senden skaliert: RGB × Prozent mit Gamma-Ausgleich für die Gamma-Korrektur 2,8 von WLED. So ergeben 30 % auch etwa 30 % Licht und kleine Werte gehen nicht aus. Jeder leuchtende Kanal bleibt mindestens 1.
  - Die Gesamthelligkeit des Controllers („bri“) wird nicht je Anlass geändert. Gleichzeitige Anzeigen mit verschiedenen Farben bleiben richtig, z. B. Quelle und Ziel beim Umbuchen in je eigener Helligkeit.
- **Gilt überall, wo Anlassfarben verwendet werden:** Wand antippen, 💡 Zeigen, Scanner-Info, Umbuchen (Quelle = Auslagern, Ziel = Einlagern), Inventur, Kommissionieren.
  - „Alle Treffer anzeigen“ nutzt für jede Artikel-Farbe die Helligkeit von „Suchen“.
  - Die API `/api/v1/locate` nimmt optional `"brightness": 1–100`. Das überschreibt die Helligkeit des Anlasses und wirkt auch ohne Anlass; Werte außerhalb ergeben eine Meldung.
- **Gespeichert** wie die Farben, für alle Controller (Einstellung `wled.brightness`; Uhr: `bri_h`/`bri_m`/`bri_s`), und damit in Sicherung und Export enthalten. Vorhandene Einstellungen ohne Helligkeit gelten als 100 %.

## v0.38.11 – 2026-12-19

### Altbestand und Zeitwert, Preisfelder sichtbar, Wert schätzen
- **Altbestand (nicht gekauft):**
  - Neues Häkchen am Artikel. Ein Altbestand hat keinen Einkaufspreis, sein Wert ist ein Zeit-/Sammlerwert je Einheit.
  - Bei Herkunft DDR, UdSSR oder CSSR wird das Häkchen vorgeschlagen, aber nicht erzwungen: im Formular vorbelegt, auf der Artikelseite als Hinweis „als Altbestand markieren?“.
  - Ein bisheriger „Sammlerwert“ gilt beim Markieren als geschätzt.
  - **Massenaktion „Als Altbestand markieren“** in der Artikelliste, für die Auswahl oder mit „Alle … Treffer“ für den ganzen Filter.
  - Neue Filter unter „Nur“: „ohne Preis und Wert“, „aus InvenTree importiert, ohne Preis“, „Altbestand“, „Altbestand ohne Wert“. Herkunft CSSR ist auch filterbar.
- **Formular: Abschnitt „Preis & Wert“**, immer sichtbar und für alle Artikelarten:
  - Altbestand-Häkchen.
  - Einkaufspreis je Einheit, Gekauft bei, Kaufdatum. Bei Altbestand ausgeblendet.
  - Zeit-/Sammlerwert je Einheit mit Häkchen „geschätzt“. Datum, Quelle und Spanne einer Schätzung stehen darunter.
  - Knopf „Wert schätzen“: Der Vorschlag wird angezeigt und erst mit „Übernehmen“ + „Speichern“ eingetragen.
  - „Kauf & Garantie“ heißt jetzt „Werkzeug / Gerät: Garantie“ und enthält nur noch die Garantie. Der Sammlerwert ist aus „Alt-/DDR-Bauteil“ hierher gewandert.
- **Preisanzeige oben (neben der Menge):**
  - Altbestand mit Wert: „Altbestand · Wert 0,25 €/Stk (geschätzt)“, dazu „Zeitwert Bestand“.
  - Altbestand ohne Wert: „Altbestand · Wert unbekannt – schätzen“.
  - Sonst in dieser Reihenfolge: Einkaufspreis → „Nachkauf ab … €“ (günstigste Bezugsquelle) → Zeit-/Sammlerwert (gekennzeichnet).
  - „Kein Preis – Online suchen“ erscheint nur noch, wenn gar nichts bekannt ist und es kein Altbestand ist.
  - „Nachkauf ab … €“ steht bei jeder vorhandenen Bezugsquelle, auch bei Altbestand.
- **Direkt-Eingabe:**
  - Ein Tipp auf die Preis- oder Wertanzeige öffnet ein kleines Feld zum sofortigen Speichern: bei Altbestand „Wert je Stk“, sonst „Preis je Stk“.
  - Daneben „Wert schätzen“ bzw. „Online suchen“.
- **Lagerwert/Statistik:**
  - „Einkaufswert“ und „Zeitwert Altbestand“ (mit „davon … geschätzt“) stehen getrennt, „Lagerwert gesamt“ ist die Summe.
  - Altbestand wird nie mit Einkaufs- oder Shop-Preisen bewertet.
  - In der Wertliste (CSV) steht als Wertquelle „Zeitwert (Altbestand)“ bzw. „Zeitwert geschätzt (Altbestand)“.
- **Zeitwert schätzen** (Knopf, Massenaktion „Wert schätzen“, Nachtlauf):
  - Erste Grundlage: ein gleichwertiges aktuelles Teil bei den aktiven Shops, gesucht über die Parameter (Art, Wert, Spannung, Bauform), z. B. „Keramikkondensator 68 nF radial“.
    - Treffer mit anderem Wert zählen nicht.
    - Gerechnet wird mit dem Kleinmengenpreis je Stück, brutto (netto-Preise × 1,19, USD umgerechnet).
    - Shops „nur Suchlink“ werden nie ausgelesen.
  - Sonst: KI-Schätzung über die eingestellte Bilderkennung (ohne Foto) aus Name, Typ, Herkunft, Zustand und Parametern, mit kurzer Begründung.
  - **Seltene Alt-/DDR-Teile** bekommen keinen Wert aus Neuteilen, nur einen KI-Vorschlag zum Bestätigen. Dazu zählen Röhren, ICs/Schaltkreise, Relais und Transistoren mit Ost-Herkunft, historischem Hersteller oder TGL, z. B. KD607 oder RFT-Relais TGL 200-3796.
  - Ergebnis: Spanne von–bis plus Vorschlagswert, gekennzeichnet „geschätzt“ mit Datum und Quelle.
  - **Nie stillschweigend überschreiben:** Eine Einzelschätzung wird zum Vorschlag, die Übernahme geht mit einem Tipp. Ein vorhandener Wert bleibt bis dahin.
  - **Massenaktion** für Auswahl oder Filter, z. B. „Altbestand ohne Wert“:
    - Nur Artikel ohne Wert, gedrosselt, abbrechbar, Fortschritt auf der neuen Seite „Wert-Vorschläge“.
    - Shop-Werte gewöhnlicher Teile werden direkt eingetragen (geschätzt). KI- und Seltenteil-Vorschläge warten auf der Seite „Wert-Vorschläge“ auf die Sammelbestätigung; einen vorhandenen Wert ersetzt die Sammelbestätigung nur mit Häkchen „ersetzen“.
  - **Nachtlauf:** Abgebrochene Massenaktionen werden fortgesetzt. Bei eingeschaltetem Info-Provider-Nachtlauf kommt zusätzlich Altbestand ohne Wert dran, bis zu 30 Artikel je Nacht, Wiederholung frühestens nach 30 Tagen.

## v0.38.10 – 2026-12-19

### Ortssuche versteht Pfade und Kurzformen
- **Gilt für alle Lagerort-Felder** (Einlagern, „Umlagern nach …“, Neuer Artikel, Scanner-Schnellanlage usw.) und für das Absenden eines getippten Ortes.
- **Mehrere Suchwörter:** Alle Wörter müssen irgendwo im vollen Pfad vorkommen, Groß/Klein egal.
  - „Kleinteilemagazin2 Fach7“ findet Fach7 in diesem Magazin (vor seinen Abteilen).
  - Leerzeichen zwischen Buchstaben und Zahl sind egal: „Fach 7“ = „Fach7“.
- **„/“ und „>“ trennen Pfadstufen:** Das letzte Stück ist der Ort selbst, die Stücke davor übergeordnete Orte in dieser Reihenfolge.
  - „Fach7/3“ findet den Ort „3“ oder „Fach7.3“ unter „Fach7“.
  - Kurzform „2/7/3“: Magazin mit Nummer 2 → Fach7 → Abteil 3.
  - Abteile wie „Fach7.3“ auch über „7/3“, „7-3“, „7 3“ oder „7.3“. Zahlen zählen nur ganz: „3“ findet nicht „Fach7.13“.
- **Kurzbegriffe:** „Regal“, „Magazin“, „KM“ finden „Kleinteilemagazin“, z. B. „Regal2 Fach7/3“ → Kleinteilemagazin2 / Fach7 / Fach7.3. Die Liste ist erweiterbar (`SYNONYMS` in `app/services/locsearch.py`).
- **Reihenfolge:** Exakter Name/Code zuerst, dann Orte, die selbst passen (statt nur über einen übergeordneten Ort), dann kürzere Pfade.
- **Vorschlagsliste:**
  - Eigene Liste statt der Browser-Liste, die Treffer wie „Regal2 Fach7/3“ selbst wieder ausblendete. Jeder Vorschlag zeigt den vollen Pfad und den Code.
  - ↑/↓ wählen, Enter übernimmt den markierten Vorschlag. Gibt es genau einen Treffer, übernimmt Enter ihn direkt, auch wenn die Liste noch nicht geladen war. Der volle Pfad steht danach unter dem Feld.
- **Getippten Ort absenden** (z. B. „Regal2 Fach7/3“ beim Umlagern) funktioniert, wenn die Eingabe eindeutig ist; sonst kommt eine Meldung mit Beispielen statt „nicht gefunden“.

## v0.38.9 – 2026-12-16

### Kamera-Scan direkt im Lagerort-Feld
- **Knopf „📷“ neben jedem Lagerort-Feld:**
  - Gilt für Einlagern und Umlagern in der Artikelansicht, Neuer Artikel, Scanner-Schnellanlage, Platten/Bücher und alle weiteren Lagerort-Felder.
  - Öffnet den Scanner direkt in der Seite (Rückkamera bevorzugt).
  - Bei mehreren Kameras gibt es eine Auswahl; die zuletzt gewählte wird gemerkt und gilt auch für die anderen Scanner.
  - Läuft auf der Scan-Seite schon die Kamera, übergibt sie kurz und läuft danach weiter.
- **Erkannte Codes:**
  - DaLiegt’s-Ortscodes (L-…), InvenTree-Etiketten (`{"stocklocation": n}`) und Alias-Codes.
  - Ein gefundener Ort wird ins Feld eingetragen, der volle Pfad steht darunter.
  - Unbekannte Codes oder Artikel-/Bestandscodes ergeben eine Meldung; das Feld bleibt unverändert.
- **Option „Nach dem Scan gleich einlagern“** (gemerkt) bei Einlagern und Umlagern:
  - Die Menge kommt aus dem Mengenfeld; beim Umlagern ohne Menge wird der ganze Bestand gebucht, z. B. „ohne Ort“ → Fach.
  - Die Meldung danach hat „Rückgängig“.
  - Nur mit Buchungsrecht.
- **Am Handy** öffnet sich die Tastatur nicht, wenn man über den Kamera-Knopf kommt. Das Lagerort-Feld bekommt am Handy eine eigene volle Zeile.
- **Artikelansicht:** Der breite Knopf mit nur „🏷“ heißt jetzt „🏷 Codes & Etikett“.

## v0.38.8 – 2026-12-16

### In der Home-Assistant-App geöffnet bleiben (nicht mehr zur Startseite zurückspringen)
- **Ursache:**
  - Home Assistant gibt jeder geöffneten App eine Ingress-Sitzung, die ohne Lebenszeichen nach etwa 15 Minuten abläuft.
  - Die HA-Oberfläche verlängert sie nur, solange ihr eigener Zeitgeber läuft. Im Hintergrund oder im Standby der Companion-App ist er angehalten, danach antworten Anfragen mit „401: Unauthorized“.
  - Holt die Companion-App die Seite nach App-Wechsel oder Standby neu, öffnet HA die App wieder auf ihrer Startseite.
  - DaLiegt’s selbst hat keinen Zeitgeber, der die Seite wechselt: Der Admin-Modus fällt nach 15 Minuten nur weg. Der Service-Worker ist unter HA nicht aktiv. Das eigene Anmelde-Cookie gilt 90 Tage.
- **Letzte Seite merken:**
  - Pfad und Scrollposition werden bei jedem Seitenwechsel gemerkt; Formular-Entwürfe gab es schon.
  - Öffnet HA die App neu auf der Startseite und ist die letzte Seite jünger als 12 Stunden, geht es ohne Flackern direkt dorthin zurück, an dieselbe Stelle.
  - „Start“ innerhalb der App bleibt „Start“. Gilt nur in der HA-App bzw. der installierten App, nicht im normalen Browser-Tab.
- **„Schließen“ im Menü und „Abmelden“** vergessen die letzte Seite: Beim nächsten Öffnen beginnt die App auf der Startseite.
- **Abgelaufene Ingress-Sitzung abfangen:**
  - Ein 401 von Home Assistant endet nicht mehr auf der HA-Fehlerseite. DaLiegt’s holt über die HA-Seite eine neue Sitzung, so wie die HA-Oberfläche selbst.
  - **Lesen (GET):** fetch und htmx werden still wiederholt. Bei Links nach langer Pause wird erst geprüft, dann geöffnet.
  - **Speichern (POST):** nichts wird doppelt abgeschickt. Formulare werden nach langer Pause vorher geprüft. Kam trotzdem ein 401, erscheint „Verbindung erneuert – bitte noch einmal speichern“, und die Eingaben bleiben stehen.
  - Geht es gar nicht anders, wird die HA-Seite neu geladen und dieselbe Seite wieder geöffnet.
- **Lebenszeichen:**
  - Alle 5 Minuten ein leichter Ping (`/ping`, 204), nur solange die Seite sichtbar ist; im Hintergrund pausiert er.
  - Beim Zurückkommen, z. B. aus Kamera oder Galerie, wird die Sitzung still geprüft und erneuert, ohne Neuladen. Offene Dialoge, Bildauswahl und Eingaben bleiben erhalten.

## v0.38.7 – 2026-12-16

### Bestände ohne Lagerort einlagern (Ziehen, Antippen, Scannen)
- **Leiste „Ohne Lagerort“** in Lageransicht/Wand, Lagerorte-Baum und Fachansicht:
  - Alle Bestände ohne Ort (z. B. aus dem InvenTree-Import) mit Bild, Name, Menge und Suche/Filter.
  - Am PC rechts eingeblendet, am Handy als Leiste von unten.
- **Am PC ziehen:** Eintrag auf ein Fach der Wand, einen Ort im Baum, ein Fach der Rasteransicht oder die Ablagefläche der Fachansicht ziehen.
  - Das Ziel hebt sich beim Darüberziehen hervor; die Fach-LED leuchtet kurz auf (falls vorhanden und erlaubt).
  - Die Wand zeigt danach sofort den neuen Inhalt.
- **Am Handy antippen:** Einträge antippen → „Ziel wählen“ → Fach in der Wand bzw. Ort im Baum antippen (der Pfeil klappt weiter auf) oder Fach-Etikett per Kamera/Handscanner scannen.
- **Unterabteile** (z. B. „Fach7.3“): Hat das Fach Abteile, fragt DaLiegt's, welches gemeint ist.
- **Menge:** Standard ist der ganze Bestand. Mit Umschalt-Taste beim Ablegen bzw. Option „Teilmenge“ wird die Menge abgefragt, der Rest bleibt ohne Ort.
- **Mehrfachauswahl:** mehrere Einträge markieren (oder „alle“) und gemeinsam in ein Fach legen.
- **Buchung:** Normale Umbuchung mit Historie und Notiz „eingelagert“. Liegt der Artikel dort schon, wird der Bestand zusammengeführt.
- **Rückgängig:** aus der Meldung („Rückgängig“) oder im Audit-Log. Wurde der Bestand inzwischen weiter gebucht, lehnt DaLiegt's ab statt falsch zurückzubuchen.
- **Rechte:** nur wer buchen darf (Bestand ≥ bearbeiten). Gäste sehen die Leiste nicht. Fremde Zuweisungen nimmt nur zurück, wer Audit-Rechte hat.

### Preise brutto als Standard (private Nutzung)
- Die Einstellung „Preise speichern als“ (Info-Provider) steht jetzt standardmäßig auf **brutto inkl. 19 % MwSt.**
- **Vorhandene Shop-Preise:** Mit v0.38.5/6 standardmäßig netto gespeicherte Preise werden beim ersten Start einmal umgerechnet (× 1,19). Wer schon ausdrücklich brutto eingestellt hatte, bekommt keine doppelte Umrechnung.
- **Umschalten:** Beim Wechsel in den Info-Provider-Einstellungen rechnet DaLiegt's alle gespeicherten Shop-Preise um und meldet die Anzahl.
- Lagerwert und Einkaufspreis-Vorschlag folgen automatisch. Neue Shop-Preise ohne ausdrückliche Angabe (z. B. „Bauteil erkennen“) nehmen immer die Einstellung.

### Nachbesserungen
- **Parametertabellen am Handy:**
  - Im Erkennungs-Vorschlag und im Artikelformular stehen Name, Wert und Einheit untereinander statt abgeschnitten nebeneinander.
  - In der Artikelansicht brechen lange Namen und Werte (z. B. „Spulenspannung“) um.

### Technik
- Neue Dateien: `app/services/placement.py`, `app/routers/placement.py`, `static/js/unplaced.js`.
- Neue Routen:
  - `GET /api/v1/ohne-lagerort`
  - `GET /api/v1/ohne-lagerort/ziel`
  - `POST /api/v1/ohne-lagerort/einlagern`
  - `POST /api/v1/ohne-lagerort/rueckgaengig/{id}`
- Audit-Aktion „place“; Einstellung `prices.stored_basis` merkt, in welcher Basis die Shop-Preise gespeichert sind.
- Tests:
  - `tests/test_v0387.py`
  - `tests/test_v0387_browser.py`: PC Ziehen auf Wandfach, Handy 390×844 Antippen → Ziel wählen, Teilmenge, Baum, Parametertabelle bei 360 px.
  - Ältere Tests, die Rohpreise netto prüfen, setzen netto jetzt ausdrücklich.

## v0.38.6 – 2026-12-16

### Bauteil erkennen: Zeitüberschreitung („KI nicht erreichbar (ReadTimeout)“)
- **Ursache:**
  - Das Foto wurde schon vorher verkleinert (1568 px, JPEG 85 %, meist 200–400 kB), und die Lesezeit war mit 90 s schon großzügig.
  - Zu lange dauerte die Antwort selbst: Gemini-3-Modelle (hier gemini-3.8-flash) „denken“ ohne Vorgabe ausführlich (Stufe „high“), DaLiegt's ließ bis zu 8192 Denk-Tokens zu. Bei einem schwer lesbaren Foto kann das über 90 s dauern.
  - Danach wurde jeder Netzfehler pauschal als „hat der Server Internet?“ gemeldet, auch eine reine Zeitüberschreitung.
- **Denkzeit begrenzt:** Gemini 3 mit `thinkingLevel: low`, Gemini 2.5 Flash mit 1024 Denk-Tokens. Kennt ein Modell die Einstellung nicht, fragt DaLiegt's automatisch ohne sie erneut.
- **Zeitgrenzen:** Verbindungsaufbau 15 s (fehlendes Internet fällt schnell auf), Lesen 90 s, Senden 60 s. Bild weiter max. 1568 px, JPEG 85 % (jetzt zusätzlich optimiert).
- **Automatische Wiederholung:** bei Zeitüberschreitung, abgebrochener Verbindung oder Überlastung (500/502/503/504/529) einmal nach 2 s.
- **Fortschritt:** Die Erkennung läuft im Hintergrund. Der Knopf und die Zeile darunter zeigen den Stand („Foto wird verkleinert“, „Google Gemini liest das Foto“, „zweiter Versuch“, „Shops werden gefragt“) mit Sekunden. Ohne JavaScript funktioniert die Seite wie bisher.
- **Klare Fehlermeldungen:**
  - **Kein Internet:** Server erreicht die KI nicht (Verbindungs-/DNS-Fehler).
  - **Zeitüberschreitung:** KI gerade langsam, Internet in Ordnung.
  - **Schlüssel ungültig.**
  - **Tageslimit erreicht.**
  - **KI überlastet.**
- **„Nochmal versuchen“** schickt die schon gespeicherten Fotos erneut, ohne neues Foto. Der Hinweis bleibt erhalten.

### Teile ohne Shop-Treffer (Altteile, DDR-Bauteile)
- **Prompt:** Die KI erkennt DDR-Kennzeichnungen:
  - Hersteller **RFT** bzw. VEB-Betrieb.
  - Norm **TGL** (z. B. „TGL 200-3796“) als Feld und Parameter „Norm“.
  - Typcodes wie „30.1-112“ als Parameter „Typ“.
  - Bei Relais: Spulenspannung, Spulenwiderstand, Kontakte, Schaltleistung und Bauform.
- **Vorschlag auch ohne Shop-Treffer:**
  - Name (z. B. „Relais RFT 30.1-112“), Hersteller, Herkunft DDR (aus TGL/RFT abgeleitet), Beschreibung mit Typ, Hersteller, Typcode und Norm, dazu alle erkannten Parameter.
  - Die sinnlose Rückfrage nach der Hersteller-Nr. entfällt bei DDR-Teilen.
- **„Im Web suchen“:** eBay, Google und Radiomuseum (Google-Suche auf radiomuseum.org) mit Hersteller + Typcode. Die Links werden auf Wunsch am Artikel gespeichert, nur https.
- **Kein Aufdruck lesbar:** deutlicher Hinweis im Dialog: „Bitte die Seite mit dem Aufdruck scharf fotografieren“.

### Technik
- Neue Routen:
  - `POST /artikel/erkennen/start`
  - `GET /artikel/erkennen/stand/{id}`
  - `GET /artikel/erkennen/ergebnis/{id}` (nur für den eigenen Benutzer, 1 h gültig)
- `VisionError.kind` (offline, timeout, key, quota, overloaded, model, …).
- Tests: `tests/test_v0386.py`, alle KI-Aufrufe gemockt.

## v0.38.5 – 2026-12-16

### Reichelt: Preis wurde nicht übernommen – Ursache und Abhilfe
- **Ursache** (an einer aktuellen Reichelt-Artikel- und Suchseite festgestellt, je ein Abruf):
  - In der **Trefferliste** steht in `itemprop="sku"` der **Hersteller** (z. B. „YAGEO“), die Reichelt-Artikelnummer steht in `itemprop="productID"`. Der Parser nahm „YAGEO“ als Bestellnummer. Preis und Staffel standen in der Liste, wurden aber nicht gelesen.
  - Auf der **Artikelseite** nutzt Reichelt `<meta name="og:…">` statt `property=`, Artikelnummer und Titel stehen in `<span itemprop="sku">` bzw. `<h1 itemprop="name">` statt in `<meta>`. Der Parser fand deshalb weder Nummer noch Namen, verwarf die Seite und fiel auf den Listentreffer ohne Preis zurück. „Testen“ meldete deshalb „ohne Preis“.
  - Die geteilte Preisanzeige „0,<sup>12</sup> €“ war nicht die Ursache: `itemprop="price"` (0.12) ist vorhanden. Sie wird jetzt trotzdem als Rückfallweg gelesen.
- **Preis robust lesen:** JSON-LD/`itemprop` → zusammengesetzte Anzeige (Euro + hochgestellte Cent) → Text. Die Preisstaffel kommt aus der Liste (`data-discquant`/`data-discprice`) bzw. von der Artikelseite.
- **Von der Artikelseite:** Artikelnummer, Hersteller-Nr. (`itemprop="mpn"`, z. B. „CFR-25JT-52-12K“), Hersteller, Lieferstatus („ab Lager, Lieferzeit: 1 - 2 Werktage“), Bild (og:image), Datenblatt.
- **Suche per Artikelnummer:** Ist der Artikelname eine Reichelt-Artikelnummer oder beginnt damit („1/4W 12K“, „1/4W 2,2K Widerstand…“, „KEM C0G1206 22P“, „RAD 220/25“), sucht DaLiegt's direkt danach. Nur die exakt gleiche Artikelnummer gilt als sicherer Treffer.
- **„Testen“** sucht bei Reichelt nach „1/4W 12K“ und zeigt Preis, Staffel und Lieferstatus. Ohne Preis kommt eine klare Begründung.
- Echte Reichelt-Seiten (bereinigt, ohne Cookies/Sitzungsdaten) liegen als Testbeispiele unter `tests/fixtures/shops/`.

### Preis sichtbar
- **Artikelseite oben**, neben der Menge:
  - Einkaufspreis je Einheit.
  - Günstigste bekannte Quelle (Preis + Shop, Staffel für die Nachbestellmenge).
  - Wert des Bestands (ohne Einkaufspreis aus dem Shop-Preis geschätzt und so gekennzeichnet).
  - Ist kein Preis bekannt: Knopf „Kein Preis – Online suchen“.
- **Einkaufspreis wird nur vorgeschlagen:** Ist er leer und es gibt einen Shop-Preis, erscheint „Vorschlag … übernehmen“. Er wird nie stillschweigend überschrieben.
- **Bezugsquellen:**
  - Kennzeichnung „am günstigsten“ (Staffel und Verpackungseinheit für die Nachbestellmenge), dazu der Versand bei Einzelbestellung.
  - Bei Marktplätzen der Hinweis „Lieferzeit/Versand beachten“.
- **Netto/brutto einheitlich:** Preise werden wie bei den Distributoren-APIs **netto** gespeichert. Reichelt, Pollin, Berrybase und Eckstein liefern brutto und werden umgerechnet (0,12 € brutto → 0,1008 € netto). Umschaltbar unter Info-Provider („Preise speichern als“).

### Suche ohne Hersteller-Nr. und bei anderen Shops
- **Hersteller-Nr. aus Shop-Treffer:** Bei einem sicheren oder bestätigten Treffer wird sie am Artikel gespeichert, wenn das Feld leer ist. Danach startet sofort der Vergleich bei allen aktiven Shops (z. B. Reichelt „1/4W 12K“ → „CFR-25JT-52-12K“ → Mouser, TME …).
- **Ohne Shop- und Hersteller-Nr.:** Neue Erkennung von Wert, Bauform, Typ, Leistung, Spannung, Toleranz und Dielektrikum aus Name, Parametern, Beschreibung bzw. Shop-Titel (Widerstand, Kerko, Elko, Folie, LED).
  - Beispiele: „1/4W 12K“ → Widerstand 12 kOhm 0207, „100nF 0603“ → Keramikkondensator 100 nF 0603, „RAD 220/25“ → Elko 220 µF 25 V.
- **Ohne exakte Nummer nie „sicher“:**
  - Es entsteht immer eine Entscheidung „gleichwertig“ mit bis zu 3 Vorschlägen je Shop: Bild, Name, Preis (netto/inkl. MwSt.), Link.
  - Ein Tipp auf „Übernehmen“ legt die Bezugsquelle an (gekennzeichnet „gleichwertig“, „bestätigt“). Sie wird gemerkt und nachts über die Bestellnummer aktualisiert.
  - Abweichender Wert, andere Bauform, geringere Spannung/Leistung oder größere Toleranz werden ausgeschlossen.
- **Verwaltung › Info-Provider › „Preise für alle Artikel ohne Bezugsquelle suchen“:**
  - Mit Fortschritt, gedrosselt (Shops schonen), abbrechbar.
  - Läuft zusätzlich im Nachtlauf. Der bevorzugte Shop wird zuerst gefragt.

### Bestellnummern je Shop, schneller bestellen
- **Bezugsquelle aus jedem sicheren/bestätigten Treffer:** Lieferant, Shop-Bestellnummer, Hersteller-Nr., Produktlink, Preisstaffel, Verpackungseinheit, Lieferstatus, Stand. Gleiche Shop-Bestellnummer = dieselbe Bezugsquelle (keine Dubletten).
- **Gespeicherte Bestellnummer hat Vorrang:** Der Abgleich ruft direkt per Nummer bzw. Produktlink ab, ohne Suche.
- **Artikelansicht:** „Im Shop öffnen“ und die Bestellnummer mit Kopier-Knopf (funktioniert auch ohne HTTPS).
- **Einkaufsliste je Lieferant:** „Bestellliste“ im Format des Shops (Download und Kopieren), dazu immer die einfache CSV „Bestellnr.;Menge;Bezeichnung“:
  - Reichelt/Pollin/TME: Schnellbestellung, Nummer;Menge.
  - Mouser: BOM-CSV.
  - DigiKey: Menge, Teilenummer, Kundenreferenz.
  - LCSC: BOM-Tool mit „LCSC Part Number“ und „Quantity“.
  - Farnell: Quick Paste.
- Es wird nichts automatisch bestellt oder bezahlt.

### Alles bei einem Shop
- **Lieferanten:**
  - Neu: Mindermengenzuschlag (unter Warenwert x) und übliche Lieferzeit.
  - Alle vorbelegten Shops werden einmalig mit Webseite und Standard-Versandkosten angelegt bzw. ergänzt, nur leere Felder, markiert „Versand bitte prüfen“.
  - „Versandkosten geprüft“ entfernt die Markierung.
- **Einkaufsliste, Ansicht „Alles bei einem Shop“:**
  - Je Shop Abdeckung („18 von 20 Artikeln“), Warensumme, Versand, Gesamt und Lieferzeit.
  - Volle Abdeckung zuerst, dann nach Gesamtpreis.
  - Zum Vergleich die günstigste Aufteilung auf höchstens 2 Shops.
- **„Alle Positionen <Shop> zuordnen“:**
  - Fehlt dort eine Bestellnummer, sucht DaLiegt's beim gewählten Shop ein gleichwertiges Teil (Hersteller-Nr., sonst Parameter) und zeigt es als Vorschlag „gleichwertig“ zum Bestätigen.
  - Was dann noch fehlt, steht deutlich als „nicht bei <Shop> erhältlich“, mit Alternative (anderer Shop) oder „weglassen“.
- **Bevorzugter Shop** (Standard Reichelt): in „Ein Shop“ vorausgewählt, im Nachtlauf zuerst gesucht.
- **Ergebnis:** eine fertige Bestellliste für genau diesen Shop.

### Weitere Lieferanten
- **Neue Info-Provider**, alle standardmäßig aus, mit „Testen“ und Status:
  - Farnell (offizielle element14 Product Search API, kostenloser Schlüssel).
  - Berrybase und Eckstein (Suchseite lesen, robots.txt erlaubt es).
- **„Nur Suchlink“**, kein Abruf: Conrad, RS Components, Bürklin, Völkner, ELV, Segor electronics und die Marktplätze AliExpress, Amazon und eBay (nur zum Vergleich). Eingeschaltet erscheinen sie als Knöpfe unter „Im Web suchen“ beim Artikel.
- **Info-Provider-Seite:** neue Spalte „Stufe“ (Schnittstelle / Shopseite lesen (langsam) / nur Suchlink).

### Handy-Layout (auch in der HA-App/Ingress)
- **Kein waagerechtes Scrollen mehr:**
  - Grid-Spalten der Artikelseite durften nicht schmaler als ihr Inhalt werden, die Historientabelle zog die Seite auf 458 px.
  - Felder sind höchstens 100 % breit, Knopfreihen brechen um, lange Wörter, Links und Nummern brechen um.
- **Untere Leiste verdeckt nichts mehr:**
  - Unter 600 px überschrieb eine Regel (`main { padding: 10px }`) den unteren Abstand, „Aktionen“ lag 37 px unter der Leiste.
  - Der Abstand ist jetzt Leistenhöhe (gemessen, inkl. `safe-area-inset-bottom`) + 16 px.
- **Browser-Test im Handy-Format** (390×844, 360 und 412 px, Playwright mit installiertem Chrome/Edge): Artikel, Ort, Einkaufsliste, „Ein Shop“, Sammlung, Verwaltung, Info-Provider, Lieferanten.

### Technik
- Migration 0022 (additiv):
  - `supplier_parts.mpn`, `availability`, `equivalent`.
  - `suppliers.small_order_fee`, `small_order_below`, `delivery_time`, `shipping_unchecked`.
- Neues Modul `app/services/partquery.py`. Neue Routen:
  - `POST /admin/info-provider/ohne-bezugsquelle`
  - `POST /jobs/{id}/abbrechen`
  - `POST /einkauf/ein-shop/{lieferant}`
  - `GET /einkauf/lieferant/{id}/bestellliste?format=shop|einfach`
  - `POST /artikel/{id}/einkaufspreis`
- Tests: Shopzugriffe gemockt. Reichelt, Berrybase und Eckstein laufen mit gespeicherten echten Seiten, Farnell mit einer nach der Dokumentation nachgebauten Antwort. Der Browser-Test wird ohne Playwright übersprungen.

## v0.38.4 – 2026-12-15

### Artikelbild am Handy: zuschneiden, verkleinern, zuverlässig speichern
- **Ursache des Fehlers:**
  - Das Foto lief unverändert als Teil des ganzen Formulars zum Server. Kamerafotos hatten volle Sensorauflösung (JPEG-Qualität 0,92), Galeriefotos waren oft 5–15 MB, mit Formular-Overhead teils über 16 MB. Ab 16 MB lehnt der Home-Assistant-Ingress mit 413 ab. In der HA-App war dann nur eine leere Fehlerseite oder gar nichts zu sehen.
  - HEIC-Fotos (iPhone) speicherte der Server ungeprüft als Rohdatei. Der Browser kann sie nicht anzeigen, deshalb sah es so aus, als fehle das Bild.
  - Ein Zuschneiden gab es nicht.
- **Neuer Bild-Dialog** (selbst gebaut, ohne CDN, Touch und Maus):
  - Bild wählen oder fotografieren.
  - Zuschnitt frei oder quadratisch, Ecken ziehen, Ausschnitt verschieben.
  - Um 90° drehen.
  - Zoomen mit zwei Fingern oder dem Mausrad.
  - Die EXIF-Ausrichtung wird beachtet.
- **Verkleinern im Browser:** höchstens 1600 px, WebP (sonst JPEG) mit Qualität 0,85, der Upload bleibt unter 2 MB. Beispiel: ein 4032×3024-Foto mit 12,5 MB wird zu rund 0,9 MB.
- **Eigener Endpunkt `POST /artikel/{id}/bild`:**
  - Nimmt nur die Bilddatei an und antwortet mit JSON.
  - Das Bild erscheint sofort auf der Seite, unabhängig vom Formular und vom Entwurfsspeicher.
  - Entfernen über `POST /artikel/{id}/bild/entfernen` (mit Rückfrage).
- **Artikelansicht:** Das Bildfeld oben links ist antippbar („Foto hinzufügen“ bzw. „Foto ändern“). In der Knopfleiste gibt es „📷 Foto“. Das Bild lässt sich mit Rückfrage entfernen.
- **Eigenes Foto ersetzt ein Shopbild:** Die Bildherkunft wird geleert, das Protokoll vermerkt „Shopbild ersetzt“.
- **Neuer Artikel** (Formular und Scanner-Schnellanlage):
  - Derselbe Dialog. Das fertige, verkleinerte Bild wird mit „Speichern“ übernommen und als Vorschau angezeigt.
  - Die Schnellanlage-API prüft das Foto jetzt ebenfalls.
- **Sichtbare Fehler im Dialog:**
  - 413 (zu groß für Home Assistant).
  - Kein Bildformat.
  - Keine Verbindung.
  - Keine Berechtigung (403 jetzt auch als JSON).
  - Hinweis zu HEIC, wenn der Browser das Foto nicht öffnen kann.
- **Prüfung am Server** (auch beim Formular-Upload):
  - Erlaubt sind JPEG, PNG, WebP und GIF, höchstens 10 MB.
  - Unlesbare Dateien und HEIC werden abgelehnt statt still gespeichert. Das bisherige Bild bleibt dann erhalten.
- Ein Formular ohne neues Bild lässt das vorhandene Bild unverändert.

## v0.38.3 – 2026-12-15

### Produktbilder über die Info-Provider
- **Bisher:** Bestellnummer, Preisstaffel und Datenblatt kamen automatisch vom Shop. Das Produktbild gab es nur, wenn man beim manuellen Übernehmen „Bild“ anhakte. Dann wurde es ohne Größenprüfung bis 10 MB geladen, und die Herkunft wurde nicht gemerkt.
- **Wann ein Bild übernommen wird:**
  - Nur bei sicherem Treffer (dieselbe Regel wie für Preise: gleiche Hersteller-Nr., passender Hersteller), nach einer bestätigten Entscheidung oder bei ausdrücklich angehaktem „Bild“. Nie bei mehrdeutigen oder unsicheren Treffern.
  - Nur, wenn der Artikel noch **kein** Bild hat. Eigene Fotos werden nie überschrieben.
- **Quellen je Shop:**
  - LCSC: `productImageUrl` bzw. erstes `productImages`.
  - Mouser: `ImagePath`.
  - DigiKey: `PhotoUrl` (ersatzweise `PrimaryPhoto`).
  - TME: Hauptfoto (`primary_photo`/`photo`, ersatzweise Vorschaubild).
  - Reichelt/Pollin: `og:image` bzw. Hauptbild **genau der zugeordneten Artikelseite**. Vorschaubilder aus der Suchliste werden nie übernommen.
- **Download:**
  - Nur http/https und Content-Type `image/*` (kein SVG), höchstens 5 MB, Zeitlimit 15 s.
  - Das Bild muss lesbar sein. Es wird auf 800 px Kantenlänge verkleinert und als WebP im normalen Bildspeicher abgelegt.
  - Fehler werden protokolliert und brechen nichts ab.
- **Herkunft:**
  - Shop und Produktlink werden am Artikel gemerkt.
  - In der Artikelansicht steht klein „Bild: Reichelt“ mit Link. Ersetzt man das Bild durch ein eigenes Foto, verschwindet der Hinweis von selbst.
- **Einstellung:** Unter Verwaltung › Info-Provider › Automatik gibt es „Produktbilder übernehmen (nur wenn der Artikel noch kein Bild hat)“, Standard: an.
- **Nachholen:**
  - Knopf „Fehlende Bilder jetzt holen (n)“ mit Fortschritt.
  - Im Nachtlauf bis zu 40 Artikel pro Nacht, nur wenn die Einstellung an ist.
  - Artikel mit vorhandener Shop-Zuordnung werden nicht neu gesucht; das Bild kommt über Bestellnummer bzw. Produktlink.
  - Fehlschläge werden 30 Tage lang nicht wiederholt.
  - Auch die normale Preisaktualisierung holt bei zugeordneten Artikeln ohne Bild das Bild mit.
- **Sicherung/Export:** Shop-Bilder liegen wie eigene Fotos im Medienordner und sind in Backup und Export enthalten. Die neue Spalte `image_origin` ist dokumentiert (Migration 0021, nur additiv).

## v0.38.2 – 2026-12-15

### InvenTree-Import: Lagerorte zuerst über Etikett-Code, dann über Pfad finden
- **Bisher:** Der Import legte alle InvenTree-Lagerorte neu an (bei 339 Orten also doppelt) und buchte den Bestand in den neuen Doppel-Ort – auch wenn der Ort in DaLiegt's schon existierte, etwa mit dem Zwischenort „Arbeitsplatz“ oder mit zugeordnetem Etikett.
- **Zuordnung je InvenTree-Ort, in dieser Reihenfolge** (Import-Assistent und klassischer InvenTree-Import):
  1. **Etikett-Code:** Trägt ein Ort schon `inventree:stocklocation:<Nummer>` (QR `{"stocklocation": n}`), ist er der Zielort.
  2. **Pfad:** Groß/Klein, Leerzeichen, „/“ und „>“ sind egal. Zusätzliche Zwischenorte in DaLiegt's sind erlaubt, solange alle InvenTree-Teile in derselben Reihenfolge vorkommen und der letzte übereinstimmt. „Zuhause / Hobbyraum / Kleinteilemagazin1 / Fach1“ findet also „Zuhause / Hobbyraum / Arbeitsplatz / Kleinteilemagazin1 / Fach1“. Ein exakt gleicher Pfad hat Vorrang, sonst zählt nur ein eindeutiger Treffer.
  3. **Neu:** Nur wenn nichts passt, wird der Ort angelegt (unter dem zugeordneten Elternort bzw. unter „Neue Lagerorte unter“).
- **Mehrdeutig:** Passen mehrere Orte, gibt es eine Warnung mit den Kandidaten. Es wird nichts angelegt, und der Bestand dort wird nicht gebucht (statt ohne Lagerort).
- **Etiketten:** Bei Treffern per Code oder Pfad wird der InvenTree-Code als Etikett ergänzt, wenn er frei ist. Hat der Zielort schon einen anderen InvenTree-Code, kommt die Warnung **„Doppel-Etikett“** mit beiden Nummern und dem Ortspfad. Es wird nichts überschrieben (Korrektur im Etiketten-Modus).
- **Bestand** landet im zugeordneten Fach.
- **Probelauf:** Eine Liste je Lagerort mit InvenTree-Pfad, Art der Zuordnung (per Etikett-Code / per Pfad / neu / mehrdeutig) und echtem Zielpfad, dazu die Zusammenfassung mit Warnungen. Die Artikelzeilen zeigen den echten Zielort („Bestand 50 in Zuhause / Hobbyraum / Arbeitsplatz / Kleinteilemagazin1 / Fach1“).
- **Mehrfacher Import** verdoppelt nichts: Beim zweiten Lauf werden die Orte über ihre Codes gefunden, Etiketten werden nicht doppelt angelegt.

### Nach dem Import aufräumen
- Vom InvenTree-Import neu angelegte Orte werden jetzt markiert.
- „Verwaltung › Import › Aufräumen“ zeigt zusätzlich die markierten Orte, die leer geblieben sind: kein Bestand (auch nicht darunter), kein eigenes Etikett, nie gedruckt, kein Raster, keine LEDs, kein Foto. Die Liste zeigt den vollen Pfad.
- Vor dem Löschen wird wie bisher eine Sicherung angelegt.
- Orte, die nicht vom Import stammen, werden nie angefasst.

### Magazin-Seite: Fachnamen
- Neuer Abschnitt „Fachnamen (InvenTree / durchnummerieren)“ mit Vorschau „alt → neu“:
  - **Namen aus InvenTree übernehmen:** Benennt Fächer nach dem InvenTree-Namen ihres Etiketts. Fächer mit Doppel-Etikett werden übersprungen. Die Namen merkt sich DaLiegt's beim echten Import.
  - **Fächer durchnummerieren:** Fach1…n nach der Zählregel des Magazins.
- Beide ändern nur Namen; Raster, LEDs, Codes und Bestand bleiben.

## v0.38.1 – 2026-12-14

### Scanner „Vorhandene Etiketten zuordnen“ ausgebaut (kein neuer Modus)
- **Bisher:**
  - Möbel wählen, dann Etiketten Fach für Fach scannen, immer streng zeilenweise. Das nächste Fach leuchtete in der Suchen-Farbe.
  - „← zurück“ und „überspringen“ bewegten nur die Markierung. „↶ letzte Zuordnung“ nahm das Etikett nicht wirklich ab; es wurde erst beim nächsten Scan umgehängt.
  - War ein Etikett schon vergeben (z. B. ein InvenTree-QR an einem importierten Lagerort), kam nur die Fehlermeldung „gehört schon zu …“.
  - InvenTree-QR-Codes (`{"stocklocation": n}`) erkannte DaLiegt's schon immer, ebenso URLs und Groß-/Kleinschreibung.
- **Zählregeln:** zeilenweise (A1, A2, … B1 …), Blöcke wie beim Parkside 17er, spaltenweise.
  - Bei den Blöcken geht es je Kisten-Block Spalte für Spalte von oben nach unten: linke Kiste, Schublade oben, Schublade unten, rechte Kiste, zuletzt die große Schublade. Die Blöcke werden aus dem Raster abgeleitet (Kisten = Zellen über mehrere Reihen).
  - Für Kleinteilemagazin 1 ergibt das 1 A1, 2 A2, 3 B2, 4 A3, 5 C1 … 16 G3, 17 I1.
  - Die Regel wird je Magazin gemerkt. Ohne gemerkte Regel gibt es einen Vorschlag: Blöcke, wenn es Kisten über mehrere Reihen gibt, sonst zeilenweise.
- **Vorschau vor dem Start:** eine Liste „Fach n → Zelle“ für das ganze Magazin. Fächer, die schon ein Etikett haben, sind markiert.
- **Beim Scannen:**
  - Anzeige „Fach 5 → C1 ✓, als Nächstes: Fach 6 → C2“.
  - Das eben zugeordnete Fach leuchtet zur Kontrolle in der Einlagern-Farbe.
  - Knöpfe:
    - **zurück**: nimmt die letzte Aktion wirklich zurück; das Etikett wird dem Fach wieder abgenommen, ein umgehängtes geht an den alten Lagerort zurück.
    - **überspringen**: Fach ohne oder mit unlesbarem Etikett.
    - **Nummer setzen**: bei Fach n weitermachen.
- **Doppelzuordnung:**
  - Gehört das Etikett schon einem anderen Lagerort, erscheinen der Ort und die Knöpfe „hierher umhängen“ und „Fach überspringen“; umgehängt wird nur auf Wunsch und mit Audit-Eintrag.
  - Namensprüfung über die importierten InvenTree-Lagerorte: Bei Abweichung erscheint z. B. „Etikett ist „Fach7“, erwartet Fach 6.“.
  - Einen Live-Zugang zu InvenTree hat DaLiegt's nicht (der Import läuft über Dateien), daher keine Online-Abfrage.
- **Alten Ort samt Bestand übernehmen:**
  - Die InvenTree-Etiketten gehören zu importierten Orten („…/Kleinteilemagazin1/Fach1“), in denen der Bestand liegt. Nur das Etikett umzuhängen ließe den Bestand dort, und die Wand bliebe „leer“.
  - Hat der bisherige Ort Bestand oder Unterorte, gibt es als Hauptknopf **„Alten Ort hierher übernehmen“** mit Vorschau, z. B. „Fach1 (importiert): 3 Artikel, 2 Bestände → A1“, und Bestätigung. „Nur Etikett umhängen“ bleibt die zweite Option.
  - Ohne Bestand und Unterorte bleibt es wie bisher.
  - Die Übernahme nutzt die vorhandene Zusammenführung (`services/locmerge.py`): Bestand (gleiche Artikel werden zusammengelegt), Unterorte und alle Etiketten wandern ins neue Fach, der alte Ort wird gelöscht. Sein eigener Code bleibt als Etikett gültig.
  - **Neu in der Zusammenführung, gilt auch für „Orte zusammenführen“:** Lagerbewegungen (Historie), Einkaufslisten-Einträge und die Import-Zuordnung (`external_ids`) zeigen danach auf den neuen Ort. Bisher wären die Verweise der Historie beim Löschen leer geworden, und ein erneuter Import hätte den alten Ort neu angelegt.
  - **Nicht rückgängig:** Die Zusammenführung lässt sich nicht sauber umkehren, weil zusammengelegte Bestände und der gelöschte Ort fehlen. Das sagt die Bestätigung deutlich. Danach verschwindet „zurück“ für alles davor.
  - Vor der ersten Übernahme einer Sitzung legt DaLiegt's automatisch eine Sicherung an (`…-vor-etiketten-uebernahme.sqlite`, wie bei „Barcodes prüfen“). Audit-Eintrag je Übernahme. Recht: Lagerorte Stufe 4, wie „Zusammenführen“.
  - Zählung im Modus: „Importierte InvenTree-Orte: n, davon m mit Bestand“ (noch nicht übernommene, Bestand inkl. Unterorte), auch per `GET /api/v1/imported-locations`.
- **API:**
  - `GET/POST /api/v1/locations/{id}/label-order` (Reihenfolge nach Regel bzw. Regel merken)
  - `POST /api/v1/alias/remove` (rückgängig)
  - `POST /api/v1/alias` mit `move` und `expect_seq`; ein Konflikt liefert jetzt Besitzer und Namensprüfung mit (409).
- **Alte Etiketten überall:** Info, Buchen, Einlagern, Umbuchen und Wandsuche lösten zugeordnete Etiketten schon auf. **Behoben:** Im Suchfeld (Handscanner auf der Suche bzw. Startseite) sprangen zugeordnete alte Etiketten und InvenTree-QR-Codes nicht zum Fach, sondern starteten eine Textsuche.
- Tests: `tests/test_v0381.py`
  - Regel b exakt für das 17er, Regel a für ein 33er (8 × 4 + große Schublade), spaltenweise, Regel merken
  - zurück, überspringen, Nummer setzen
  - InvenTree-Konflikt mit Namensprüfung, Umhängen und Rückgängig
  - altes Etikett in Info, Suche, Einlagern und Umbuchen
  - Übernahme mit Bestand: Bestand im neuen Fach, Historie und Import-Zuordnung umgehängt, Etikett öffnet das neue Fach, alter Ort weg, Backup nur beim ersten Mal; ohne Bestand wie bisher; Zählung

## v0.38.0 – 2026-12-14

### Farben je Anlass
- **Bisher** kam die Leuchtfarbe aus dem Fach (`LocationLight.color`), sonst vom Controller (`WledController.color`). `/api/v1/locate` nahm nur eine feste `color`. Buchen-Seite, Scanner, Suche, Wandansicht und 💡 schickten keine eigene Farbe. Nur „Alle Treffer anzeigen“ nutzte eine Palette je Artikel.
- **Neu: eigene Farbe je Anlass.** Einstellbar im Menü „WLED“ unter „🎨 Farben je Anlass“, gilt für alle Controller, mit Audit-Eintrag:
  - Einlagern `00FF40` (grün)
  - Auslagern `FF5000` (orange-rot)
  - Umbuchen `0060FF` (blau)
  - Suchen/Anzeigen/💡 `FFFFFF` (weiß)
  - Inventur `FFD000` (gelb)
- **Umbuchen:** Quelle in der Auslagern-, Ziel in der Einlagern-Farbe, gleichzeitig in einem Befehl. Das gilt für die Buchen-Seite (Ziel-Fach gescannt) und den Scanner (Umlagern, Ziel gewählt).
- **Wer welchen Anlass schickt:**
  - Buchen-Seite: aus/um/ein je nach Modus
  - Scanner: Info → suche, Einlagern → ein, Entnehmen → aus, Umlagern → um, Inventur → inventur
  - Kommissionieren → aus
  - Inventur-Seiten → inventur
  - Wandansicht, 💡-Knöpfe, Suche → suche
- **API `/api/v1/locate`:**
  - Optional `"purpose": "ein|aus|um|suche|inventur"` und für das Umbuchen `"target_location_id"` bzw. `"target_location_ids"`.
  - Ohne `purpose` wie bisher; eine ausdrückliche `color` hat Vorrang. Ein unbekannter Anlass wird mit Meldung abgelehnt.
- **Wandansicht:** Leuchtende Punkte (Fach-LEDs und Kantenleisten) erscheinen in der Farbe für „Suchen“ statt immer grün. Die Kontrast-Umrandung bleibt.

### Binäruhr (Gimmick, Standard aus)
- **Je Controller im Menü „WLED“ einstellbar:**
  - an/aus und LED-Bereich (Start-LED, Anzahl). Der Vorschlag nimmt die obere Leiste ab der zweiten waagerechten Kantenleiste, bei der Lagerwand LED 12.
  - Format **binär** (Std 5 · Min 6 · Sek 6 Bit, je mit 1 LED Lücke = 19 LEDs) oder **BCD** (je Ziffer 2–4 Bit, Lücke zwischen allen Ziffern = 25 LEDs). Sekunden an/aus (12 bzw. 16 LEDs).
  - Farben je Gruppe, Helligkeit (Standard 24), Zeitfenster (Standard 7–22 Uhr, sonst aus), Reihenfolge (höchstes Bit links/rechts) und Zeitzone (Standard Europe/Berlin, Sommerzeit über die Zeitzonen-Datenbank; fehlt sie, gilt die EU-Regel).
- **Prüfung beim Speichern:** Reicht die Anzahl nicht, passt der Bereich nicht in die LED-Zahl des Controllers oder ist eine Uhrzeit, Farbe oder Zeitzone ungültig, kommt eine Meldung, nichts wird gespeichert, die Eingaben bleiben stehen.
- **Hintergrund-Aufgabe im Server:** Takt jede Sekunde. Gesendet wird nur bei Änderung, jeweils EIN Befehl mit `seg.i` nur für den Uhrbereich; die übrigen LEDs bleiben unverändert.
  - Die erste Anzeige und jede Anzeige nach einer Unterbrechung schaltet den Streifen ein, setzt die Uhr-Helligkeit, schaltet den Effekt aus und gibt das Segment frei.
- **Vorrang:**
  - Zeigt DaLiegt's ein Fach an (Suche, Buchen, Scan), pausiert die Uhr für diesen Controller und erscheint danach wieder vollständig.
  - „Alle LEDs aus“ pausiert sie bis zur nächsten Minute.
  - Ein Ruhemodus-Effekt (Preset, Bestandsampel) hat Vorrang. Eine ausgeschaltete WiFi-Steckdose wird nicht geweckt.
- **Fehler:** Ist WLED nicht erreichbar, wartet die Uhr 5 s, 10 s, 20 s … bis 5 min. Der Hinweis „Binäruhr: n× nicht erreichbar …“ steht auf der WLED-Seite.
- **Vorschau:**
  - Im Menü „WLED“ eine Legende mit Bitwert, LED-Nummer und Gruppe über jeder Uhr-LED, mit der aktuellen Anzeige und einer Anleitung zum Ablesen.
  - In der Wandansicht mit „LEDs anzeigen“ die Uhr-LEDs auf den Kantenleisten in ihrer Farbe: leuchtend, bzw. als Ring, wenn das Bit gerade 0 ist.
- **Doku:** `docs/WLED_HARDWARE.md` (Farben je Anlass, Binäruhr), `docs/HOME_ASSISTANT.md` (neue Locate-Parameter).
- **Tests:** `tests/test_v0380.py`
  - Farbe je Anlass im gesendeten JSON, Fallback und ausdrückliche Farbe, Umbuchen zweifarbig in einem Befehl
  - Binär und BCD für 18:26:45, Lücken, Bitreihenfolge, Zeitfenster, Sommer- und Winterzeit
  - kein Senden ohne Änderung, Pause bei Fach-Anzeige und Fortsetzen, „Alle LEDs aus“ bis zur nächsten Minute, Backoff
  - Speicher-Route mit Ablehnungen, Wandansicht-Daten

## v0.37.10 – 2026-12-14

- **Beim Antippen eines Fachs leuchten nur dessen LEDs, nicht der ganze WLED-Streifen.** Anlass: Wand „Arbeitsplatz“, Controller ESP32 mit 40 LEDs. Ein Fach mit LED 8 und 13 ließ real alle 40 LEDs leuchten.
  - **Bisheriger Befehl** (POST `/json/state`, beim Antippen, 💡 und `/api/v1/locate`): `{"on":true,"bri":150,"seg":{"id":0,"i":[0,40,"000000",8,9,"00FF00",13,14,"00FF00"]}}`. Der ganze Bereich wurde also schon schwarz gesetzt, aber:
    - Effekt, Grundfarbe und ein vorhandener Freeze des Segments blieben stehen.
    - WLED blendete mit Übergang über.
    - Es wurde nicht geprüft, ob das Segment auf dem Controller existiert und alle LEDs abdeckt. Ist die Segment-Nr. falsch, ignoriert WLED den `seg`-Teil, und `"on":true` schaltet den ganzen Streifen im letzten Effekt ein. Genau das Bild „alle LEDs an“.
  - **Neuer Befehl:** `{"on":true,"bri":150,"transition":0,"seg":{"id":0,"fx":0,"col":[[0,0,0]],"frz":false,"i":[0,40,"000000",8,9,"00FF00",13,14,"00FF00"]}}`. Effekt aus, Grundfarbe schwarz, Freeze lösen (WLED füllt beim Setzen einzelner LEDs dann schwarz und friert ein), kein Überblenden, alle LEDs ausdrücklich gesetzt. Es leuchten nur die LEDs, die DaLiegt's setzt, egal ob vorher ein Preset, das Einschalt-Preset oder ein Effekt lief.
  - **Vor der ersten Anzeige** liest DaLiegt's den Zustand des Controllers, bei jeder Einstellung für „danach“. Dabei merkt es sich Effekt und Farbe des Segments und prüft das Segment: Fehlt es, deckt es nicht alle LEDs ab, oder meldet WLED eine andere LED-Zahl, steht ein Hinweis auf der WLED-Seite und im Log.
  - **Danach** (Leuchtdauer vorbei, „Alle LEDs aus“):
    - Bei „aus“: `{"on":false,"seg":{"id":0,"frz":false,"fx":…,"col":…}}`. Der Streifen ist aus, das Segment wieder frei, Effekt und Farbe wie vorher. So zeigt WLED beim nächsten Einschalten von Hand nicht das eingefrorene Fach-Bild.
    - Bei „vorheriger Zustand“ wird zusätzlich der Segment-Effekt wiederhergestellt; bisher blieb er auf dem Stand der Anzeige.
    - Bei „Preset“ unverändert.
  - **Diagnose:** Auf der WLED-Seite steht unter jedem Controller „Zuletzt gesendeter Befehl“. Im Log steht jeder Befehl auf Debug-Stufe. „Verbindung testen“ meldet auch Segment-Probleme und eine abweichende LED-Zahl.
- Tests: `tests/test_v03710.py` (genau dieser Fall mit gemocktem WLED: Befehl setzt LED 0–39 schwarz und nur 8 und 13 an; Ausschalten und Wiederherstellen mit altem Effekt; Segment-Prüfung; Verbindungstest), `tests/test_wled.py` an das Freigeben des Segments beim Ausschalten angepasst.

## v0.37.9 – 2026-12-14

- **Warnung „LED doppelt vergeben“ ohne falsche Treffer.** Anlass: In der Wand „Arbeitsplatz“ meldete v0.37.8 auch nach „Alle Fach-LEDs zurücksetzen“ und dem Speichern z. B. „LED 0 ist doppelt vergeben: Kantenleiste 1 (senkrecht, Kleinteilemagazin 1) und Fach I1.“ Diese Fächer bekommen die Reihen-LED absichtlich geteilt von der Leiste.
  - Eine Fach-LED gilt jetzt als Leisten-LED, sobald die Kantenleisten **diese LED-Nummer für genau dieses Fach** vorsehen. Bisher musste die gespeicherte Zuordnung als ganzer Bereich (Start + Anzahl) exakt übereinstimmen; eine anders zerlegt gespeicherte Zuordnung galt als fremd.
  - Gemeldet werden nur echte Fremdzuordnungen. Jede gemeldete Fach-LED nennt **Magazin und Quelle**, z. B. „Fach A1 (Kleinteilemagazin 2, Kette)“. Quellen sind „Kette“, „von Hand“ und „alt“. So ist auch erkennbar, wenn ein gleichnamiges Fach in einem anderen Magazin gemeint ist.
  - **Warum A3 bei LED 8 fehlte:** Die Meldung nannte bisher höchstens zwei Fächer und schnitt den Rest ohne Hinweis ab. Jetzt stehen bis zu fünf Fächer da, darüber „… und n weitere“.
  - Lokal ließ sich die falsche Warnung mit dem nachgebauten Aufbau nicht erzeugen, auch nicht mit dem Code von v0.37.8. Nachgebaut: 17er mit Kisten über mehrere Reihen und großer Schublade unten, Leisten mit eigenen Positionen bzw. „eine LED je Fach“, danach Zurücksetzen und Ketten speichern. Bleibt bei dir eine Warnung, nennt sie jetzt Magazin und Quelle der fremden Zuordnung.
- **Kantenleiste für Kleinteilemagazin 8 ließ sich nicht speichern.** Anlass: Am Arbeitsplatz gab es 8 Leisten, LED 0–35 (17er senkrecht und oben, Magazine 2–7 oben, jeweils „direkt nach“). Die 9. Leiste an Magazin 8 (LED 36–39) war nach dem Speichern weg, ohne Meldung.
  - **Ursache:** Beim Speichern wurden nur die ersten **8 Leisten** je Wand übernommen, weitere fielen stillschweigend weg. Die Aktion meldete trotzdem Erfolg. Ebenso still wurden verworfen bzw. verändert:
    - Leisten ohne gültigen Controller wurden weggelassen.
    - Eine Leiste an einem Magazin ohne Raster (oder nicht auf der Wand) wurde zur **wandweiten** Leiste.
    - „Direkt nach“ ohne Leiste davor wurde gelöscht.

    Die LED-Zahl des Controllers wurde gar nicht geprüft.
  - **Jetzt:**
    - Bis zu 40 Leisten je Wand.
    - Jede Ablehnung kommt mit einer verständlichen Meldung, und nichts wird gespeichert. Beispiel: „Leiste 9 braucht LED 36–39, der Controller „ESP32“ hat nur 36 LEDs (LED 0–35) – im Menü „WLED“ beim Controller die LED-Zahl erhöhen.“ Ebenso bei fehlendem Controller, Magazin ohne Raster, „direkt nach“ ohne Leiste davor und zu vielen Leisten.
    - Im Kasten „Kantenleisten“ steht die Meldung dauerhaft unter den Leisten („⚠ Nicht gespeichert: …“), und die Eingaben bleiben stehen. Bisher wurde nach einem Fehler neu geladen, die neue Leiste war weg.
    - Jede Leiste ist mit „Leiste n“ beschriftet, passend zu den Meldungen.
  - **LED-Ketten (Kasten „LED-Streifen über mehrere Module“) gleich behandelt.** Auch hier fielen Ketten ab der 9. je Wand still weg. Ebenso still wurde verworfen bzw. geändert:
    - Ketten ohne gültigen Controller wurden weggelassen.
    - Module, die nicht (mehr) zur Wand gehören, wurden weggelassen.
    - Ein Modul, das am selben Controller doppelt hing, wurde weggelassen.
    - Start-LED, Lücke, „Reihen/Spalten ab LED“ wurden auf den erlaubten Bereich zurechtgestutzt.

    Jetzt:
    - Bis zu 40 Ketten je Wand.
    - Jede dieser Ablehnungen kommt mit Meldung („Kette 2: „M1“ hängt schon in Kette 1 am selben Controller.“, „Kette 1: Start-LED muss zwischen 0 und 5000 liegen (angegeben: -3).“), und nichts wird gespeichert.
    - **Die LED-Zahl des Controllers wird geprüft.** Das gilt für Streifen- und xy-Ketten, und zwar mit den gerade übernommenen Modul-Einstellungen. Beispiel: „Kette 1 braucht LED 0–53, der Controller „Strip“ hat nur 40 LEDs (LED 0–39) – im Menü „WLED“ beim Controller die LED-Zahl erhöhen.“ Bei xy-Ketten war das bisher nur ein Hinweis nach dem Speichern.
    - Ketten und Modul-Einstellungen bleiben bei einer Ablehnung stehen, die Meldung steht dauerhaft im Kasten. Jede Kette ist mit „Kette n“ beschriftet.
    - Leere Felder (Start-LED, „Spalten ab LED“) und leere Ketten bleiben erlaubt.
  - Hinweis: Bereits gespeicherte Leisten oder Ketten, die mehr LEDs belegen als der Controller hat, lassen sich erst wieder speichern, wenn die LED-Zahl passt. Die Meldung sagt, welche Leiste bzw. Kette betroffen ist.
- Tests: `tests/test_v0379.py` (Kantenleisten: 9 Leisten mit 40 LEDs werden gespeichert, LED 36–39 an Magazin 8; Meldung bei zu wenigen Controller-LEDs; weitere Ablehnungsgründe; Aktion meldet die Ablehnung und lässt den gespeicherten Stand unverändert; Ketten: mehr als 8 Ketten, Ablehnungsgründe mit Meldung, zu wenige Controller-LEDs über die Aktion; `tests/test_v0377.py`, `tests/test_walls.py` und `tests/test_xy_ketten.py` erwarten jetzt Meldungen statt stiller Korrektur bzw. Ablehnung statt Hinweis. Warnungen: Aufbau Arbeitsplatz: nach `apply_edges` + `enforce_led_rules` und nach Zurücksetzen + Ketten speichern keine Warnung; anders zerlegt gespeicherte Leisten-LED; echte Fremdzuordnung mit Magazin und Quelle; alle Fächer genannt); `tests/test_v0378.py` an das neue Meldungsformat angepasst.

## v0.37.8 – 2026-12-14

- **Wandansicht: LED-Punkte liegen immer über der Fach-Hervorhebung.** Bisher lagen die Punkte teils unter dem gewählten Fach, dem roten Rahmen oder einem gewählten Modul.
  - **Ursache:** Die Modul-LEDs (`.wleds`) lagen auf derselben Ebene wie das gewählte Fach (z 3). Der rote Spot-Rahmen (z 8) lag über allen Punkten, ein gewähltes Modul (z 4) über den Kantenleisten-Punkten (z 3). `overflow: hidden` am Modul schnitt Punkte am Rand ab.
  - **Neue Reihenfolge** (von unten nach oben): Fach / gewähltes Fach, dann gewähltes oder gezogenes Modul, dann Spot-Rahmen, dann Modul-LEDs (z 9), dann Kantenleisten-Punkte (z 10, leuchtend z 11). Suchtreffer und Hover setzen keinen z-index.
  - **Leuchtende Punkte** haben einen weißen und einen dunklen Ring und sind so auch auf Gelb (gewähltes Fach) und Grün (Suchtreffer) sichtbar.
  - **Kopfzeile:** Bei eingeblendeten LEDs schneidet das Modul nichts mehr ab. Waagerechte Kantenleisten sitzen an der Oberkante des Fachrasters, nicht auf der Modul-Kopfzeile. Das gilt auch bei kleinem Zoom.
- **Kasten „Kantenleisten“: alte Leisten markiert.** Eine Leiste ohne Magazin (wandweit, vor v0.37.7) hat einen orangen Rand und den Hinweis „gilt für die ganze Wand – alt“. Darunter gibt es je Magazin einen Knopf „→ Magazinname“: Er ordnet die Leiste dem Magazin zu und speichert sofort. Eigene Positionen werden dabei von Wand-cm in mm ab Unterkante bzw. linker Außenkante umgerechnet. Positionen außerhalb des Magazins entfallen; bleibt keine übrig, wechselt die Leiste auf „eine LED je Fach“. „🗑 löschen“ entfernt die Leiste nach einem zweiten Klick („Wirklich löschen“) und speichert. Leisten, die mit „direkt nach …“ an ihr hingen, zählen dann wieder ab ihrer Start-LED.
- **Alte Fach-LEDs.** Anlass: In der Wand „Arbeitsplatz“ zeigte jedes Fach aller Magazine gelbe LED-Punkte, obwohl dort nur die Kantenleisten am 17er verbaut sind (senkrecht LED 0–8, oben ab LED 9). Beide zählten ab 0, beim Antippen eines Fachs konnten falsche LEDs leuchten.
  - **Herkunft:** Die gelben Punkte zeigen jede am Fach gespeicherte LED-Zuordnung. Die stammen aus mehreren Quellen:
    - Anlegen eines Magazins mit Controller: je Fach LEDs ab der Start-LED, meist 0.
    - „LED-Zuordnung neu berechnen“ auf der Ortsseite.
    - Ketten, aus denen das Magazin später entfernt wurde.
    - Kopieren eines Magazins, und von Hand gesetzte LEDs.
    - Auch die Kantenleisten speichern ihre LEDs am Fach. Bei einer alten wandweiten Leiste bekam so jedes Fach aller Magazine Punkte.

    Einmessen setzt keine Fach-LEDs. Bisher löschte weder „LED-Nummern berechnen & speichern“ (Ketten) noch das Speichern der Kantenleisten diese Altlasten. Die Kette räumte nur Magazine auf, die gerade in ihr hängen. Die Kantenleiste ersetzte nur LEDs in ihrem eigenen Nummernbereich und schonte dort sogar fremde.
  - **Neue Regel:**
    - Hat ein Magazin eine Kantenleiste (gebunden oder alte wandweite), gelten für seine Fächer **nur** die Kantenleisten-LEDs. Kantenleisten schreiben nur noch in solche Magazine. Eine Kette überspringt sie (ihre Nummern bleiben reserviert).
    - Ein Magazin in einer Kette (ohne Kantenleiste) behält die Ketten-LEDs.
    - Ein Magazin ohne Kette und ohne Kantenleiste hat keine berechneten LEDs und zeigt keine Punkte. Nur von Hand auf der Ortsseite gesetzte LEDs bleiben und werden gezeigt.
    - Beim Speichern der Kantenleisten oder Ketten wird entsprechend aufgeräumt. Die Meldung nennt die Zahl entfernter Zuordnungen. Alte Zuordnungen im Nummernbereich einer Leiste werden erkannt: Verglichen wird mit genau den LEDs, die die Leisten für das Fach ergeben.
    - Die Wandansicht zeigt die Punkte nach derselben Regel, auch für noch ungespeicherte Einstellungen.
  - **„♻ Alle Fach-LEDs dieser Wand zurücksetzen“** (Kasten „LED-Streifen über mehrere Module“): Die Vorschau nennt die Zahl der Zuordnungen und Fächer, davon von Hand gesetzte und alte, die nicht zu den Kantenleisten passen. Nach der Bestätigung werden alle LED-Zuordnungen der Fächer und Module dieser Wand gelöscht, auch von Hand gesetzte. Danach werden Ketten und Kantenleisten aus den gespeicherten Einstellungen neu berechnet. Es gibt einen Audit-Eintrag.
  - **Warnung bei doppelt vergebenen LEDs:** Über der Wand steht z. B. „LED 3 ist doppelt vergeben: Kantenleiste 1 (senkrecht, 17er) und Fach A2.“ Das gilt für Fach gegen Kantenleiste und Kantenleiste gegen Kantenleiste am selben Controller. Fächer untereinander teilen sich LEDs absichtlich (Zeile + Spalte) und zählen nicht. Die ersten drei Überschneidungen stehen auch in der Meldung nach dem Speichern.
  - API: `wand.json` liefert je Modul `led_src` (`edge`/`chain`/`none`), je Fach `manual`, dazu `led_stats` und `led_conflicts`. Neue Wandaktion `reset_leds`.
  - Geändertes Verhalten: Ein Magazin mit Kette **und** Kantenleiste hat jetzt nur noch die Kantenleisten-LEDs (bisher beide). `tests/test_v032.py` ist entsprechend angepasst.
- Tests: `tests/test_v0378.py` prüft die alten Fach-LEDs: Herkunft, Regel, Kette neben Leiste, Konfliktmeldungen, Zurücksetzen mit Vorschau und Audit-Eintrag, Aufräumen beim Speichern. Außerdem prüft er die Ebenen-Reihenfolge aus `app.css`, die Kontrast-Ringe, das Abschneiden am Modul, die Reihenfolge im DOM und das Zuordnen bzw. Löschen über die Aktion. Zusätzlich im Browser an einer lokalen Testwand geprüft: Über jedem sichtbaren LED-Punkt liegt nur ein Punkt bzw. dessen Nummer, nie die Fach-Hervorhebung. Geprüft mit gewähltem Fach bei Zoom 4 und 1,2 sowie mit Suchtreffern.

## v0.37.7 – 2026-12-14

- **Senkrechte Kantenleiste am Magazin (Wandansicht).** Anlass: Am Arbeitsplatz im Hobbyraum zeigte die Wandansicht die senkrechte Leiste unter dem Parkside 17er, frei in der Luft und mit 7 statt 9 LEDs. Eine LED war außerdem falsch zugeordnet.
  - **Ursache (Rechenweg, nicht die Zeichnung):** Eine Kantenleiste galt bisher immer für die ganze Wand. Im Modus „eine LED je Fach“ nahm sie die Fächermitten **aller** Magazine. Mitten, die weniger als den Mindestabstand (15 mm) auseinanderliegen, fasste sie zusammen, und zwar verkettet. So entstand aus den 9 Zeilen des 17ers und den anders geteilten Zeilen der Nachbarmagazine eine gemischte Liste. Diese reichte bis in die Höhe tiefer hängender Magazine. Gezeichnet wurde sie am linken Rand aller Magazine. Die Nummern liefen außerdem immer oben los, außer „Strip läuft von unten/rechts“ war angehakt. Die so berechneten LED-Nummern waren gespeichert, also waren auch die Daten falsch. Zusätzlich lagen die Punkte um die Höhe der Modul-Kopfzeile neben den Fächern.
  - **Neu je Leiste:**
    - **Magazin:** Die Leiste sitzt nur an diesem Magazin, über seine volle Höhe bzw. Breite, und bekommt ihre LEDs nur aus dessen Fächern. „Eine LED je Fach“ setzt dort je Zeile bzw. Spalte eine LED. Breitere Fächer, z. B. Kisten über mehrere Zeilen, nutzen die LEDs in ihrem Bereich mit. **Eigene Positionen** werden dann in **mm ab Unterkante** (Regalboden) bzw. **ab linker Außenkante** angegeben, z. B. `30, 70, 115, 160, 200, 245, 290, 335, 380`. Fächer anderer Magazine bekommen von einer solchen Leiste nur LEDs, die genau in ihrer Höhe sitzen, keine „nächstgelegene“.
    - **Start der Kette (Einspeisung):** senkrecht oben/unten, waagerecht links/rechts. Ersetzt den Haken „Strip läuft von unten/rechts“; gespeichert wird weiter dasselbe Feld.
    - **Nummern „direkt nach Leiste …“:** Die Leiste zählt über die Ecke weiter. Die Start-LED wird aus dem Ende der Vorgänger-Leiste berechnet und passt sich an, wenn diese mehr oder weniger LEDs bekommt.
  - **Zeichnung:** Gebundene Leisten liegen an der gewählten Seite des Magazins. Senkrechte LEDs werden ins Fachraster unter der Kopfzeile abgebildet. Die Beschriftung zeigt, wo LED „Start“ sitzt.
  - Lage und Start werden im Kasten „Kantenleisten“ eingestellt, nicht per Ziehen oder „Einmessen“. Das gilt weiterhin nur für LED-Ketten über Module.
  - Bereits gespeicherte Leisten ohne Magazin verhalten sich wie bisher. Damit die Korrektur wirkt, die Leisten einmal umstellen und „LEDs berechnen & speichern“ drücken.
- Tests: `tests/test_v0377.py`

## v0.37.6 – 2026-12-13

- **„Per Foto erkennen“ liest den Barcode selbst (ZXing, vor der KI).** Anlass: U2 – Achtung Baby (Barcode 6 02557 97009 8 deutlich auf der Rückseite) wurde nicht zuverlässig gefunden; die KI liest Barcodes unsicher, eine falsche Ziffer heißt „nichts gefunden“.
  - Im Browser wird vor dem KI-Aufruf jedes Foto (Rückseite zuerst, dann Vorderseite und Label) mit dem vorhandenen ZXing auf EAN-13, UPC-A und EAN-8 geprüft, zusätzlich um 90/180/270° gedreht und in vergrößerten Ausschnitten. Nur Codes mit richtiger Länge und Prüfziffer zählen.
  - **Gefunden:** Anzeige „Barcode aus dem Foto gelesen: …“, die Barcode-Suche wie im Platten-Scan startet sofort, die KI läuft parallel nur noch für Trackliste, Jahr, Land und Label. Ein eindeutiger Treffer wird als Vorschlag markiert, der Trackvergleich bestätigt ihn. Barcode-Treffer haben Vorrang vor den KI-Feldern; „Aus dem Foto anlegen“ übernimmt den Barcode aus dem Foto. Fällt die KI aus, bleiben die Barcode-Treffer trotzdem stehen.
  - **Kein Barcode im Foto:** Ablauf wie bisher (KI-Felder → Katalognummer → Interpret/Album).
  - **KI liest einen anderen Barcode als ZXing:** ZXing gilt, ein Hinweis nennt beide.
- **MusicBrainz/Discogs überlastet (503/429):** nicht mehr still „nichts gefunden“, sondern sichtbar „MusicBrainz überlastet – nochmal versuchen“ mit Knopf und automatischer Wiederholung nach 30 Sekunden – bei „Per Foto erkennen“ und im Platten-Scan.
- **API:** `POST /records/vision/match` nimmt optional `photo_barcode` und `hits` und liefert `busy` und `photo_barcode`; `POST /records/vision` liefert `read.barcode_read`; `POST /records/scan` liefert `busy`. Ohne die neuen Angaben verhält sich alles wie bisher. Doku: `docs/PLATTE-PER-FOTO.md`.
- Tests: `tests/test_v0376.py`; in `tests/test_v036.py` zwei Erwartungen an die neuen Felder angepasst.

## v0.37.5 – 2026-12-13

- **Discogs-Verkaufsstatistik als Reserve für den Marktwert.** Discogs zeigt auf der Release-Seite die Statistik der letzten Verkäufe (Niedrig/Durchschnitt/Hoch, „Zuletzt verkauft“). Die API gibt sie nicht heraus, automatisches Auslesen der Seite verbieten die Nutzungsbedingungen. Deshalb übernimmt man sie per Kopieren und Einfügen.
  - **Detailseite, Kasten „Marktwert“:** Link „Verkaufsstatistik bei Discogs ansehen“ (nur mit Discogs-ID). „Discogs-Statistik einfügen“ öffnet ein Textfeld für den kopierten Block. Erkannt werden deutsch und englisch (Niedrig/Low, Durchschnitt/Median, Hoch/High, Zuletzt verkauft/Last Sold), Komma oder Punkt, Tausenderpunkte, €/EUR/$/USD/£/GBP/CHF … und gängige Datumsformate. Die erkannten Werte erscheinen zur Prüfung in drei Feldern (Niedrig, Durchschnitt, Hoch) mit Währung und Datum; dort lässt sich auch von Hand tippen. Erst „Übernehmen“ speichert. Nicht erkannt oder unplausibel (z. B. Niedrig > Hoch): verständliche Meldung, nichts gespeichert. „Statistik löschen“ mit Rückfrage.
  - Der Knopf ist nur farbig hervorgehoben, wenn Discogs gerade keinen Preis liefert, sonst klein unter „Weitere Angaben“.
  - **Gespeichert** am Tonträger (Migration 0020): `sales_low`, `sales_median`, `sales_high`, `sales_currency`, `sales_last_sold`, `sales_updated_at`. Im Verlauf vermerkt, in Export/Backup enthalten.
- **Marktwert-Regel:** Das Automatische bleibt wie bisher und hat Vorrang.
  - a) Preisvorschlag zum Zustand, sonst niedrigstes aktuelles Angebot.
  - b) Nur wenn a) nichts liefert: eingefügte Statistik. Mit eingetragenem Zustand gilt „Durchschnitt“ (fehlt er: „Niedrig“). Ohne Zustand gilt „Niedrig“, fehlt er: „Durchschnitt“, fehlt auch der: „Hoch“.
  - c) Sonst kein Marktwert („Derzeit kein Angebot“).
  - Die Anzeige nennt immer die Quelle, z. B. „20,45 € · aus Discogs-Verkäufen (Niedrig), da derzeit kein Angebot“ oder „18,90 € · niedrigstes Angebot bei Discogs“, die drei Statistikwerte und „Stand …“ klein darunter.
  - Kommt später wieder ein automatischer Preis, gilt wieder a); die Statistik bleibt gespeichert und springt ein, sobald a) wieder leer ist. Der Nachtlauf löscht oder überschreibt sie nie.
  - Sammlungsliste und „Wert der Sammlung“ nutzen den so bestimmten Wert (in seiner Währung).
- **API:** `POST /records/{id}/sales/parse`, `POST /records/{id}/sales`, `DELETE /records/{id}/sales`. `POST /records` nimmt optional `sales_low`, `sales_median`, `sales_high`, `sales_currency`, `sales_last_sold`. Im JSON neu `sales` sowie `market.source` und `market.value_currency`. Doku mit Kurzanleitung: `docs/SAMMLUNG-API.md`.
- Tests: `tests/test_v0375.py`; der Migrationstest prüft jetzt 0020.

## v0.37.4 – 2026-12-13

- **Rückfragen auf dem Handy aufgeräumt** (Dubletten-Rückfrage im Formular und Platten-Scan, Umhängen-Frage, Buchformular, „Falsche Platte?“ und „Barcode zuordnen“ auf der Detailseite). Vorher standen zu viele Knöpfe in einer Reihe, brachen um oder ragten aus dem Bild.
  - **Schmale Bildschirme (< 600 px):** Knöpfe untereinander, volle Breite, mindestens 44 px hoch, mit Abstand. Breit: nebeneinander mit Umbruch.
  - **Reihenfolge nach Wichtigkeit**, Hauptaktion oben und farbig, „Abbrechen“ als Text-Link:
    - Dublette über Barcode: „Das ist eine andere LP“ · „Andere Platte meiner Sammlung …“ · „Nochmal hinzufügen“ · „Vorhandenes öffnen“ · Abbrechen.
    - Dublette über Discogs-/MusicBrainz-ID (oder Interpret/Album/Jahr): „Vorhandenes öffnen“ · „Nochmal hinzufügen“ · Abbrechen.
    - Umhängen-Frage: „Ja, umhängen“ · „Nein, nur hier ohne Barcode“ · Abbrechen.
    - Bücher: „Vorhandenes öffnen“ bleibt Hauptaktion (gleiche ISBN ist fast immer dasselbe Buch), danach „Nochmal hinzufügen“, „Das ist ein anderes Buch“, im Serienscan „Überspringen“.
  - Kurze Beschriftungen, darunter je Knopf eine kleine graue Erklärzeile.
- **Rückfragen fallen auf:** Erscheint eine, scrollt die Seite weich dorthin und hebt sie kurz hervor. Im Platten-Scan zusätzlich Vibration (falls das Gerät sie kann) und der Hinweis-Ton wie beim Scan.
- **Platten-Scan:**
  - Eine Dublette über den Barcode ist jetzt eine echte Rückfrage-Karte oben über der Liste (vorher nur ein Eintrag in der Liste). Gleiche Pressung (ID) bleibt ein Listeneintrag.
  - Oben steht „⚠ 1 Rückfrage offen“ (bleibt beim Scrollen sichtbar); Antippen springt zur ersten offenen Rückfrage.
  - In der Liste der gescannten Platten sind die Aktionen hinter einem „⋯“-Menü gebündelt, die Zeile läuft nicht mehr über.
- Tests: `tests/test_v0374.py`.

## v0.37.3 – 2026-12-13

- **Barcode an eine vorhandene Platte umhängen („Das ist Led Zeppelin II“).** Fall: Der Barcode hing fälschlich an „Bochum“, „Led Zeppelin II“ war schon in der Sammlung (per Foto angelegt, mit Discogs-ID, ohne Barcode). „Das ist eine andere LP“ fand online Led Zeppelin II, erkannte über die Discogs-ID die vorhandene Platte und bot nur „Vorhandenes öffnen“ an. Der Barcode blieb bei Bochum.
  - **Statt der Sackgasse** kommt jetzt die Frage „Barcode 0 75678 16422 4 hängt an »Herbert Grönemeyer – Bochum«. Der vorhandenen Platte »Led Zeppelin – Led Zeppelin II« zuordnen?“ mit „Ja, umhängen“ (vorausgewählt) und „Abbrechen“. Gilt im Platten-Scan und im Formular. „Ja“ hängt den Barcode um (Verlauf an beiden Platten), merkt sich das Paar und öffnet die Detailseite von Led Zeppelin II.
  - **Neuer Knopf in der Rückfrage bei Barcode-Dublette** (Platten-Scan und Formular): „Gehört zu einer anderen Platte in meiner Sammlung …“. Suchfeld für Interpret/Album über die eigene Sammlung, ohne Online-Suche. Platte wählen, Frage bestätigen, Barcode wandert dorthin.
  - **Detailseite, „Falsche Platte?“** bietet beide Wege: „Online suchen“ (wie bisher) und „Platte aus meiner Sammlung wählen“.
  - **Detailseite einer Platte ohne Barcode: „Barcode zuordnen“** – scannen (Handscanner oder 📷 Kamera) oder tippen. Hängt der Code an einer anderen Platte, kommt dieselbe Umhängen-Frage. Codes von normalen Artikeln, Lagerorten oder Beständen werden nie umgehängt (Meldung). Nur gültige EAN/UPC.
  - API: `POST /api/v1/collection/records/{id}/barcode` mit `{"code": "…", "move": false|true}`; Platten-Scan `status: "move_existing"`, Formular `409` mit `status: "move_existing"` (siehe `docs/SAMMLUNG-API.md`).
- Tests: `tests/test_v0373.py`.

## v0.37.2 – 2026-12-13

- **Neu: „Das ist eine andere LP“.** Fall aus der Praxis: Grönemeyer „Bochum“ (Amiga, ohne Barcode) trug fälschlich den EAN von „Led Zeppelin II“. Ein Scan von Led Zeppelin II meldete dann „Bochum ist schon vorhanden“.
  - Bei einer **Dublette über den Barcode** hat die Rückfrage jetzt vier Knöpfe: „Vorhandenes öffnen“, „Nochmal hinzufügen (2. Exemplar)“, „Das ist eine andere LP“, „Abbrechen“. Gilt im Platten-Scan, im Tonträger-Formular und analog bei Büchern („Das ist ein anderes Buch“, auch im ISBN-Serienscan). Bei gleicher Discogs- oder MusicBrainz-ID bleibt es bei den bisherigen Knöpfen, dort ist es wirklich dieselbe Pressung.
  - „Das ist eine andere LP“ führt den Scan weiter, als gäbe es keine Dublette: Online-Suche mit dem Barcode, Trefferauswahl wie gewohnt.
  - Vor dem Speichern kommt die Frage „Barcode 0 75678 16422 4 hängt an »Bochum«. … zuordnen und bei »Bochum« entfernen?“ mit **„Ja, umhängen“** (vorausgewählt) und „Nein, nur hier ohne Barcode speichern“.
  - „Ja“ hängt den Barcode um. Das ist der einzige Weg, auf dem das noch geht. Im Verlauf beider Platten steht „Barcode … umgehängt von … nach …“.
  - DaLiegt’s merkt sich das Paar (in den Einstellungen, ohne Schema-Änderung). Dieser Barcode führt beim alten Medium nicht mehr zur Rückfrage.
  - **Detailseite einer Platte:** Link „Falsche Platte? Barcode gehört zu einer anderen LP“. Er öffnet den Platten-Scan mit diesem Barcode gleich auf dem Weg „andere LP“, z. B. wenn der allgemeine Scanner zur falschen Platte gesprungen ist.
  - API: `duplicate=other` und `move_code=yes|no` für `POST /records` und `POST /books`, `other`/`move_code` für `POST /records/scan`, Feld `by` in Dubletten-Antworten (siehe `docs/SAMMLUNG-API.md`).
- **Neu in „Barcodes prüfen“: „Barcode passt nicht zur Pressung“.** Gültige, aber falsch zugeordnete Barcodes erkennt nur der Online-Abgleich:
  - Für Platten mit Discogs- oder MusicBrainz-ID holt DaLiegt’s die Barcodes der Pressung (zwischengespeichert für 30 Tage, Anfragelimits wie im Platten-Scan, Fortschrittsanzeige, abbrechbar; „Alles neu abrufen“ holt auch Zwischengespeichertes neu).
  - Markiert wird, wenn ein gespeicherter Barcode nicht unter den Barcodes der Pressung ist, und gesondert, wenn die Pressung laut Datenbank gar keinen Barcode hat. Ohne Online-Abgleich wird nichts behauptet (kein Raten über Hersteller-Präfixe).
  - Je Treffer: Platte, Barcode, Barcodes laut Discogs/MusicBrainz und ein Knopf „Barcode entfernen“ mit Bestätigung. Nichts geschieht automatisch.
- **Kamera startet auf den Scan-Seiten von selbst.** Neues Verhalten: Allgemeiner Scanner, Buchen, Platten-Scan und ISBN-Serienscan starten die Barcode-Kamera beim Öffnen. Im Tonträger-Formular und beim Bearbeiten bleibt sie auf Knopfdruck, ebenso alle „📷 Fotografieren“-Knöpfe.
  - Schalter unter Verwaltung › Einstellungen: „Kamera auf Scan-Seiten automatisch starten“ (Standard: an).
  - Scheitert der Start (Berechtigung verweigert, kein HTTPS), bleibt der Knopf „📷 Kamera starten“ mit Hinweis.
  - Nach einem Treffer läuft die Kamera in den Serien-Scans weiter.
  - Geht die App in den Hintergrund, schaltet sich die Kamera wie seit v0.36.3 ab. **Beim Zurückkehren startet sie wieder**, wenn sie vorher lief, überall, auch im Tonträger-Formular. Beim Verlassen der Seite bleibt sie aus.
- Tests: `tests/test_v0372_andere_lp.py`, `tests/test_v0372_pressung.py`, `tests/test_v0372_kamera.py`.

## v0.37.1 – 2026-12-13

- **Fehler behoben: falsche Dubletten-Meldung in der Sammlung.** Ein Scan (z. B. „Led Zeppelin – Led Zeppelin II“) wurde richtig erkannt, die Rückfrage meldete aber eine ganz andere Platte („Herbert Grönemeyer – Bochum“) als schon vorhanden. Ursache:
  - Die **Discogs-Suche** nahm als Barcode einfach den ersten Eintrag ihrer Kennungsliste. Dort stehen aber alle Kennungen der Pressung: Barcode, Matrix-/Runout-Nummern, Label-Code („LC 0192“), „GEMA“ … Daraus wurden kurze Ziffernfolgen als „Barcode“ gespeichert.
  - Weder beim Übernehmen noch im **Dublettenvergleich** wurden Länge und Prüfziffer geprüft. Zwei Platten mit derselben Pseudo-Ziffernfolge galten als dieselbe Platte.
  - Codes sind eindeutig. Beim Speichern hängte `add_item_code` einen schon vorhandenen Code **still auf die neue Platte um**. So wanderte ein Pseudo-Code von Platte zu Platte und löste bei jeder weiteren LP mit derselben Kennung die falsche Meldung aus.
- **Als Barcode gilt nur noch EAN-8, UPC-A oder EAN-13 mit richtiger Prüfziffer** (neues Modul `app/services/gtin.py`). Nur solche werden übernommen, gespeichert und verglichen, und zwar überall:
  - Discogs-Suche (der **erste gültige** Eintrag der Liste, nicht der erste Eintrag), Discogs-Release (Kennungen vom Typ „Barcode“, erster gültiger) und MusicBrainz.
  - Foto-Erkennung: Ein Barcode mit falscher Prüfziffer wird mit Hinweis verworfen.
  - Platten-Scan: Gescannter Code und Barcode aus den Release-Daten werden gleich geprüft (`_scan_save`).
  - Web-Formular: Etwas anderes als ein gültiger Barcode ergibt eine Fehlermeldung zum Korrigieren. Beim Bearbeiten wird nur ein gültiger eigener Barcode vorbelegt, alte Pseudo-Codes blockieren das Speichern also nicht.
  - REST-API (`POST /records`, `POST /books`): Ein ungültiger Barcode bzw. eine ungültige ISBN wird **verworfen, der Datensatz trotzdem gespeichert**. Die Antwort enthält dann `"warnings": ["Barcode „…“ ungültig (Prüfziffer/Länge) – nicht übernommen"]` (bei Büchern „ISBN „…“ …“). Ohne ungültigen Code bleibt die Antwort genau wie bisher (Vinyl2MP3). Nur das Web-Formular schickt `strict=1` und wird abgelehnt. Ein Buch ganz ohne Titel und nur mit ungültiger ISBN ergibt weiterhin `400`.
  - Gespeichert werden der eigentliche Code und das UPC-A/EAN-13-Paar. Die GTIN-14-Schreibweise und der Code mit 2-/5-stelligem Zusatz werden nicht mehr gespeichert. Der normale Scanner findet die Platte trotzdem auch mit Zusatzcode oder GTIN-14.
- **Dublettenvergleich nur mit gültigen Codes.** `find_record_by_ids` ignoriert ungültige Codes auf beiden Seiten. Zwei Platten mit demselben Label-Code sind keine Dublette, ein gleicher gültiger EAN weiterhin schon.
- **Codes wandern nicht mehr still von Medium zu Medium.** `add_item_code` hängt einen Code, der schon an einem anderen Tonträger/Buch hängt, nicht mehr um (`CodeConflict`). Beim Speichern eines Scans bleibt er beim bisherigen Medium (gleicher EAN auf mehreren Pressungen). Beim Bearbeiten einer bestimmten Platte gibt es eine Meldung (`409`). Unverändert: Wird ein Exemplar gelöscht, wandern seine Codes auf das nächste Exemplar.
- **Rückfrage nennt den Grund:** „gleicher Barcode 4 006381 333931“, „gleiche Discogs-ID …“, „gleiche MusicBrainz-ID …“, „gleicher Interpret/Album/Jahr“ bzw. „gleiche ISBN …“. Er erscheint im Dialog im Formular, in der Liste und Meldung beim Platten-Scan und als `reason` in der 409-Antwort der API.
- **Neu: Verwaltung › Sammlung › „Barcodes prüfen“.** Die Seite zeigt alle Codes an Tonträgern und Büchern, die keine gültigen Barcodes sind, mit Medium, Art und Herkunft. **An Büchern gelten ISBN-10 und ISBN-13 mit gültiger ISBN-Prüfziffer immer als gültig** (auch mit Bindestrichen oder „X“) und werden nie entfernt. Sie ändert nichts, bis man „Ungültige Codes entfernen“ drückt und bestätigt. Vorher steht der Hinweis „Backup machen“, zusätzlich legt DaLiegt’s automatisch eine Sicherung der Datenbank an (`vor-barcodes-pruefen`). Entfernt werden nur die angehakten Einträge, und nur wenn sie wirklich ungültig sind. Das wird im Änderungsprotokoll festgehalten.
- Tests: `tests/test_v0371.py`. Testdaten in `test_v0342.py` mit falscher Prüfziffer korrigiert.

## v0.37.0 – 2026-12-12

- **Bilderkennung wahlweise mit Google Gemini (kostenlose Stufe).** Unter Verwaltung › Info-Provider › Bilderkennung gibt es die Auswahl **Anthropic Claude** oder **Google Gemini**. Gilt für „Per Foto erkennen“ (Tonträger) und die Bauteil-Erkennung. Gemini nutzt einen API-Schlüssel aus Google AI Studio (aistudio.google.com › Get API key) – derselbe, den die Gemini-Integration in Home Assistant verwendet. Hinweis auf der Seite: In der kostenlosen Stufe darf Google die gesendeten Daten zur Verbesserung seiner Modelle verwenden.
  - **Je Anbieter eigener Schlüssel und eigenes Modell**, beide geheim gespeichert wie bisher (`secret.vision`, nicht in Backups/Exporten). Ein Wechsel des Anbieters verliert den anderen Schlüssel nicht; „Schlüssel löschen“ gibt es je Anbieter. Bestehende Installationen bleiben auf Anthropic, es ändert sich nichts.
  - **Gemini-Modell nicht fest verdrahtet**: „Verbindung testen“ ruft die Modellliste ab und bietet die Gemini-Modelle mit Bildeingabe zur Auswahl an (ohne Embedding-, Sprach-, Bild- und Audio-Ausgabe-Modelle). Vorausgewählt ist das aktuelle Flash-Modell der Liste (stabil vor Vorschau, Flash vor Flash-Lite). Steht das Modell auf „automatisch“, wählt DaLiegt’s beim ersten Aufruf genauso.
  - Technik: REST `generativelanguage.googleapis.com/v1beta/…:generateContent`, Fotos als `inline_data` (JPEG, wie bisher auf höchstens 1568 px verkleinert), JSON-Antwort über `responseMimeType: application/json`. Der Schlüssel geht nur im Header `x-goog-api-key` mit, nie in der URL. Umgebungsvariable alternativ `LAGERWERK_VISION_GEMINI_API_KEY` oder `GEMINI_API_KEY`.
  - **Fehler im Klartext** wie bei Anthropic, mit der Meldung der API: ungültiger Schlüssel, „Tageslimit der kostenlosen Stufe erreicht, später erneut versuchen“ (429), unbekanntes Modell, Überlastung, fehlende Berechtigung, nicht unterstützter Standort, abgeschnittene oder von Google zurückgehaltene Antwort.
  - „Verbindung testen“ und „Testbild erkennen“ funktionieren für beide Anbieter; „Verbindung testen“ prüft den gerade gewählten Anbieter auch vor dem Speichern.
- **Auswertung robuster (beide Anbieter):** Die Prompts für Bauteile und Plattenhüllen sind für beide gleich. Sicherheitswerte werden auch als Text oder Prozent verstanden („0,9“, „90 %“, 90). **Ein gefülltes Feld ohne Sicherheitsangabe gilt jetzt auch bei der Bauteil-Erkennung als unsicher** (bei Platten war das schon so). Cover-Ecken werden als Bruchteil, Prozent oder Promille (0–1000, bei Gemini üblich) und auch als `{"x", "y"}` erkannt. Reine JSON-Antworten (auch als Liste mit einem Objekt) werden direkt gelesen, Antworten mit Text drumherum wie bisher.
- Tonträger-Formular: Der Datenschutz-Hinweis nennt den gewählten Anbieter.

## v0.36.3 – 2026-12-12

- **Alle Foto-Knöpfe mit der Kamera in der Seite.** Wie seit v0.36.2 bei „Per Foto erkennen“ startet kein Knopf mehr die Kamera-App des Handys (die beendete die Home-Assistant-App). Neues gemeinsames Modul `camera.js` (auf allen Seiten): Vollbild-Kamera mit Rahmen, großem Auslöser und „Abbrechen“; der Kamera-Stream endet sofort nach dem Auslösen, bei „Abbrechen“, beim Verlassen der Seite und wenn die App in den Hintergrund geht. Umgestellt:
  - Cover im Tonträger- und Buchformular (danach wie gewohnt Zuschnitt; „Neu aufnehmen“ öffnet wieder die Kamera),
  - Artikelfoto (Neuer Artikel / Bearbeiten), Lagerort-Foto, Bauteil-Erkennung (jedes „📷 Fotografieren“ fügt ein Foto hinzu) und das Foto in der Schnell-Neuanlage des Scanners.
  - **Schnell-Neuanlage im Scanner**: Die Felder liegen jetzt in einem Formular. Damit der USB-Barcodescanner (sendet nach jedem Code ein Enter) nichts vorschnell anlegt, springt Enter ins nächste Feld (Barcode → Name → Kategorie → Lagerort → Menge). Angelegt wird nur per Knopf „Anlegen“ oder mit Enter im letzten Feld „Menge“. Das Barcode-Feld steht dafür jetzt oben.
  - Überall bleibt **„Bild wählen“** (Galerie, ohne `capture`). Ohne Kamera in der Seite (kein HTTPS, Zugriff verweigert) erscheint ein Hinweis, darauf auszuweichen. Im Code steht kein `capture=` mehr.
- **30-Minuten-Absicherung in allen Formularen mit Fotos.** Sobald ein Foto aufgenommen oder gewählt wird (auch die Galerie kann die App beenden), sichert der Browser Eingaben und Fotos in IndexedDB. Beim nächsten Öffnen innerhalb von 30 Minuten: „Eingaben und Fotos von eben gefunden – übernehmen?“ (Übernehmen/Verwerfen). Gilt für Tonträger und Bücher (neu und Bearbeiten, je eigener Bereich), Neuer Artikel/Bearbeiten, Lagerort bearbeiten, Bauteil-Erkennung und Schnell-Neuanlage. Speichern/Absenden, „Verwerfen“ und „Leeren“ löschen den Entwurf; ältere verfallen von selbst. Ohne IndexedDB geht es ohne Absicherung weiter.
- **KI-Modell `claude-sonnet-5-5`** als Standard (statt `claude-sonnet-5`). Eine gespeicherte Einstellung mit dem alten Standard wird automatisch auf das neue Modell umgestellt; ein selbst eingetragenes anderes Modell bleibt.
- **Fehler der KI im Klartext.** Bei API-Fehlern steht jetzt neben der deutschen Erklärung immer die Meldung der API, z. B. „Kein Guthaben auf dem Anthropic-Konto … Meldung der API: invalid_request_error: Your credit balance is too low …“, „API-Schlüssel ungültig. Meldung der API: authentication_error: invalid x-api-key“ oder „Modell … nicht gefunden“. Gilt für Platte per Foto und Bauteil-Erkennung.
- **Verwaltung › Info-Provider › Bilderkennung: „Verbindung testen“.** Ein winziger Text-Aufruf (ohne Bild, höchstens 5 Tokens) prüft Schlüssel, Modell und Guthaben und zeigt „✓ Verbindung OK – Modell … antwortet“ oder die Fehlermeldung der API. Getestet wird mit dem gerade eingetippten Schlüssel/Modell, auch vor dem Speichern. Der bisherige Test mit gezeichnetem Bild heißt jetzt „Testbild erkennen“. Neuer Endpunkt `POST /api/v1/vision/check`.

## v0.36.2 – 2026-12-12

- **Fehler behoben: „Per Foto erkennen“ brach auf dem Handy ab.** „📷 Fotografieren“ startete über `<input capture>` die Kamera-App des Handys. Währenddessen beendete Android die Home-Assistant-App bzw. den WebView; beim Zurückkommen lud sie neu, das Foto war weg, und danach ging weder Aufnehmen noch Hochladen.
  - **Kamera in der Seite**: „📷 Fotografieren“ zeigt jetzt das Live-Bild direkt im Formular (Rückkamera, höchste verfügbare Auflösung, gleiche Kamera-Logik wie der Barcode-Scanner), mit Rahmen als Hilfslinie für die Hülle, großem Auslöser und „Abbrechen“. Das Bild wird per Canvas abgegriffen und wie bisher auf höchstens 1568 px verkleinert. Die Kamera geht sofort aus: nach dem Auslösen, bei „Abbrechen“, beim Schließen des Foto-Bereichs, beim Seitenwechsel und wenn die App in den Hintergrund geht.
  - Ohne Kamera in der Seite (kein HTTPS, Zugriff verweigert) erscheint ein Hinweis, dann hilft **„Bild wählen“**. Das nimmt jetzt ein Foto aus der Galerie (ohne `capture`).
  - **Absicherung gegen Neuladen**: Jedes Foto und der Formularzustand (Eingaben, Trackliste, KI-Ergebnis, Treffer, zugeschnittene Cover) werden sofort im Browser gesichert (IndexedDB). Beim nächsten „Neuer Tonträger“ innerhalb von 30 Minuten: **„Fotos von eben gefunden – übernehmen?“** mit **Übernehmen** (stellt Fotos, Formular und den Foto-Bereich wieder her) und **Verwerfen**. Nach dem Speichern, „Verwerfen“ oder „Abbrechen“ wird alles gelöscht, ältere Entwürfe verfallen von selbst. Fehlt IndexedDB im WebView, geht es einfach ohne Absicherung weiter.
- Intern: `lwOpenCamera`/`lwStopStream` in `scan.js` öffnen bzw. beenden die Rückkamera für Scanner und Foto-Kamera gemeinsam.

## v0.36.1 – 2026-12-12

- **Per Foto erkennen: fehlende Tracklängen ergänzen.** Wer einen Online-Treffer übernimmt, bekommt fehlende Längen (häufig bei Discogs) aus der vom Foto gelesenen Trackliste ergänzt. Zuordnung zuerst über Seite + Position (A1, A2 …); steht dort ein anderer Titel oder gar keiner, über den Titel (unscharf, Groß-/Kleinschreibung, Umlaute und Klammerzusätze egal, gleiche Regel wie „Tracks passen“). Gefüllt werden nur leere Längen, die Längen des Treffers bleiben unangetastet. Ergänzte Längen sind gelb markiert („von der KI gelesen“), die Markierung verschwindet beim Ändern.

## v0.36.0 – 2026-12-12

- **Platte per Foto erkennen** (Sammlung › Tonträger › „📷 Per Foto erkennen“), für Platten ohne lesbaren Barcode, z. B. Amiga:
  - Bis zu 3 Fotos: **Vorderseite** (Pflicht), **Rückseite** (empfohlen, Trackliste), **Label** (optional). Am Handy öffnet sich direkt die Kamera; der Browser verkleinert die Fotos vorher auf höchstens 1568 px.
  - **KI-Auswertung** mit der vorhandenen Bilderkennung (gleicher API-Schlüssel, gleiches Modell), alle Bilder in einem Aufruf. Eigener Prompt für Plattenhüllen: Interpret, Album, Label, Katalognummer, Jahr, Land, Barcode, Medium, Trackliste (A1 …, Dauer) und Notizen, je Feld mit Sicherheitswert. Nur ablesen, nichts erfinden: Unlesbares bleibt leer.
  - **Online-Abgleich** mit den vorhandenen Providern, bis etwas gefunden wird: Barcode (wie Platten scannen) → Label + Katalognummer (Discogs, auch ohne Label, dann MusicBrainz) → Interpret + Album (Discogs, dann MusicBrainz). Bis zu 5 Treffer mit Cover, Jahr, Land, Label/Kat.-Nr. und **„Tracks passen: 9/10“** (unscharfer Titelvergleich, Groß-/Kleinschreibung, Umlaute und Klammerzusätze egal), bester zuerst.
  - Treffer wählen: Daten, Trackliste und offizielles Cover wie beim Platten-Scan, dazu das Foto der Vorderseite als neues Hüllenbild **„Eigenes Foto“**. **„Keiner passt – aus dem Foto anlegen“**: gelesene Angaben und Trackliste; das Cover ist das Frontfoto, automatisch gerade gezogen (die KI liefert die vier Ecken der Hülle, `cover_warp` entzerrt). Der Zuschnitt-Dialog bleibt zum Nachjustieren offen.
  - Unsicher gelesene Felder (Sicherheit unter 0,6) sind **gelb markiert**, mit Tooltip „von der KI unsicher gelesen“.
  - Fortschritt „Lese Hülle … / Suche online …“. Beim Speichern greift die Dubletten-Rückfrage.
  - Ohne API-Schlüssel ist der Knopf ausgegraut, mit dem Hinweis „In Verwaltung → KI-Erkennung einrichten“.
  - **Datenschutz**: Im Dialog steht der Hinweis „Fotos werden zur Erkennung an die Anthropic-API gesendet“. Auf dem Server bleiben die Fotos nur, wenn gespeichert wird; vorher liegen sie nur im Browser, temporäre Dateien gibt es nicht.
  - Neue Endpunkte `POST /api/v1/collection/records/vision` und `…/vision/match` (speichern nichts). `POST /records` nimmt `cover_foto`, `Discogs.search` kann nach Label und Jahr filtern. Anleitung mit Foto-Tipps: `docs/PLATTE-PER-FOTO.md`.
- **Fehler behoben: Von Hand erfasste Platten mit Umlaut wurden nicht als Dublette erkannt.** SQLite schreibt mit `lower()` nur ASCII-Buchstaben klein, deshalb galten „Über sieben Brücken“ und „über sieben Brücken“ als verschieden. Der Vergleich von Interpret + Album läuft jetzt in Python (`casefold`), für die Dubletten-Regel und für „Weitere Exemplare“.
- Intern: Der Aufruf an die KI (`vision.ask`) ist jetzt für Bauteil- und Plattenerkennung gemeinsam; die Bauteil-Erkennung ist unverändert.

## v0.35.0 – 2026-12-12

- **Rückfrage bei Dubletten statt stillem Aktualisieren.** Wer einen Tonträger oder ein Buch neu anlegt, das es nach der Dubletten-Regel schon gibt (gleiche MusicBrainz-/Discogs-ID, gleicher Barcode bzw. Interpret + Album + Jahr bei Platten ohne IDs; bei Büchern gleiche ISBN), bekommt über dem Formular die Rückfrage „Dieses Medium gibt es schon in der Sammlung: Interpret – Album (Jahr, Medium) bzw. Titel – Autor“ mit Vorschaubild und Link:
  - **Nochmal hinzufügen** legt ein zweites, eigenständiges Exemplar an (eigener Artikel, eigener Lagerort). Alle Eingaben und ein zugeschnittenes Cover bleiben erhalten, das Formular wird nur noch einmal gesendet.
  - **Vorhandenes öffnen** springt zur Detailseite, **Abbrechen** zurück zur Sammlung (nichts gespeichert).
  - Bearbeiten eines vorhandenen Mediums fragt nicht nach.
- **Platten scannen**: Bei „schon vorhanden“ gibt es den Knopf **„Nochmal hinzufügen“**. Er legt dieselbe Pressung mit den Serien-Einstellungen (Lagerort, Medium, Zustand) als weiteres Exemplar an.
- **Bücher scannen mit „sofort speichern“**: Eine Dublette wird nicht mehr automatisch gespeichert. Die Serie hält an, und die Rückfrage bietet **Nochmal hinzufügen / Überspringen / Vorhandenes öffnen**. Scans, die währenddessen kommen, warten und laufen danach weiter.
- **Weitere Exemplare**: Die Detailseite zeigt „Weitere Exemplare: N“ mit Link und Lagerort je Exemplar, die Sammlungsliste ein Abzeichen „×2“ usw. (in allen Ansichten).
- **Barcodes/ISBN bleiben beim Original.** Ein Artikel-Code gehört immer genau einem Artikel. Ein weiteres Exemplar bekommt ihn nicht (früher wäre er still auf das neue Exemplar umgezogen), der Scanner findet weiter das Original. Auf der Detailseite und im JSON eines Exemplars stehen die Barcodes „vom Original“ (`barcodes_from_original`, `original_id`). Wird ein Exemplar mit Codes gelöscht, wandern sie auf das nächstälteste verbleibende Exemplar.
- **Dublettensuche eindeutig**: Bei mehreren Exemplaren trifft „aktualisieren“ immer das älteste.
- **API** (`POST /api/v1/collection/records` und `/books`): neues optionales Feld `duplicate` = `update` (Standard, wie bisher) | `new` (weiteres Exemplar) | `ask` (bei Dublette `409 {"status": "duplicate", "existing": {…}, "copies": n}`, nichts gespeichert). Ohne den Parameter bleiben Verhalten und Antwortformat exakt wie bisher, **Vinyl2MP3** schickt erneutes Digitalisieren also weiter als Aktualisierung. `POST /records/scan` nimmt `"duplicate": "new"`; Scan-Treffer enthalten jetzt `musicbrainz_id`/`discogs_id`. Neue Doku: `docs/SAMMLUNG-API.md`.

## v0.34.4 – 2026-11-22

- **Tonträger und Bücher löschen**:
  - **Detailseite**: roter Knopf „🗑 Löschen“ unten, mit Rückfrage „„Interpret – Album“ wirklich löschen? Das lässt sich nicht rückgängig machen.“ (bei Büchern „Autor – Titel“).
  - **Sammlungsliste**: „☑ Auswählen“ blendet in allen Ansichten (Gruppen, Kacheln, Tabelle) je Eintrag ein Häkchen ein. Im Auswahlmodus wählt ein Tipp auf die Zeile aus, statt sie zu öffnen. Dazu gibt es „Alle auswählen“ (alle angezeigten bzw. gefilterten Einträge), „Keine“ und „Ausgewählte löschen“ mit Rückfrage und Anzahl.
  - **API**: `DELETE /api/v1/collection/records/{id}` und `DELETE /api/v1/collection/books/{id}`. Dafür genügt das Recht „Artikel bearbeiten“, wie beim Bearbeiten.
  - Gelöscht werden Artikel, Bestand, Barcodes/ISBN (Artikel-Codes), Titelliste und Bild-Anhänge. Die Bilddateien (samt Vorschaubild) werden entfernt, sobald kein anderer Datensatz sie mehr benutzt; gleiche Bilder teilen sich eine Datei. Danach lässt sich dieselbe Platte bzw. dasselbe Buch wieder neu anlegen. Jede Löschung steht im Audit-Log.
- **Cover mit der Handykamera**, im Formular für Tonträger (alle Hüllenbilder) und Bücher (vorn/hinten):
  - **„📷 Cover fotografieren“** öffnet die Kamera-App. Das funktioniert ohne HTTPS, also auch über `http://<IP>:8000` und in der Home-Assistant-App. **„Bild wählen“** öffnet die Galerie.
  - **Zuschnitt**: Auf dem Foto liegen vier große, ziehbare Eckpunkte (mit Finger oder Maus). Beim Ziehen zeigt eine Lupe die Stelle vergrößert. Umschalter „Quadratisch (LP/CD)“ (Standard bei Tonträgern) oder „Wie fotografiert“ (Standard bei Büchern), dazu „Ganzes Bild“.
  - **„Übernehmen“**: Der Server entzerrt das Foto perspektivisch (Pillow, `Image.transform` PERSPECTIVE aus den vier Punkten), nachdem er die EXIF-Drehung angewendet hat. Ergebnis: 1000×1000 px bei quadratisch, sonst das Seitenverhältnis aus den Kantenlängen (höchstens 1280 px). Große Handyfotos verkleinert schon der Browser auf höchstens 2500 px; der Server begrenzt sie zusätzlich.
  - **Vorschau** mit „Speichern“, „Neu aufnehmen“ und „Zuschnitt ändern“. „Speichern“ übernimmt das Cover ins Formular. Ein vorhandenes Cover wird erst ersetzt, wenn das Formular gespeichert wird; gespeichert wird als WebP wie bisher. Neuer Endpunkt `POST /api/v1/collection/cover/warp` (Foto + Punkte → WebP); er speichert selbst nichts.
  - Das alte Bild eines ersetzten Covers wird jetzt weggeräumt, sofern es nirgends sonst benutzt wird.

## v0.34.3 – 2026-11-22

- **MusicBrainz robuster**: Antwortet MusicBrainz mit 429 (gedrosselt) oder 503 (überlastet), versucht DaLiegt’s es automatisch bis zu 4-mal. Dabei hält es sich an `Retry-After` (höchstens 30 s), sonst wartet es 2, 4 und 8 s. Erst danach kommt eine Meldung. Der Mindestabstand von 1 s zwischen zwei Anfragen gilt jetzt prozessweit, auch wenn mehrere Suchen gleichzeitig laufen (früher hing die Sperre an einer einzelnen Event-Loop). Nach einem 429/503 warten auch gleichzeitig laufende Suchen.
- **User-Agent nach MusicBrainz-Vorgabe**: `DaLiegts/<Version> ( info@daliegts.de )`. Ein unverändert gespeicherter alter Kontakt (`https://daliegts.de`) wird automatisch ersetzt; ein eigener Kontakt unter Verwaltung › Sammlung bleibt.
- **„Online suchen“** (Tonträger von Hand anlegen) nutzt jetzt dieselbe Suche wie „Platten scannen“ (eine gemeinsame Funktion): Barcode säubern, alle Schreibweisen samt Zusatzcode, Discogs zuerst (mit Token), MusicBrainz mit einer ODER-Abfrage, kein Formatfilter bei Barcode. Ohne Treffer dieselbe Meldung mit Zahl, Ziffernanzahl und ggf. Token-Hinweis. Treffer beider Quellen zur selben Pressung werden zusammengelegt (Abzeichen „MusicBrainz + Discogs“).
- **Fällt eine Quelle aus**, werden die Treffer der anderen trotzdem angezeigt. Der Ausfall steht nur als Hinweis unter den Treffern, nicht mehr als „Keine Treffer“. Beispiel: Deep Purple – Greatest Purple (Barcode 5099926045238) kommt von Discogs, auch wenn MusicBrainz gerade 503 liefert.

## v0.34.2 – 2026-11-22

- **Platten scannen findet Barcodes zuverlässiger** (Sammlung › Platten scannen, `POST /api/v1/collection/records/scan`):
  - **Eingabe wird gesäubert**: Steuerzeichen vom Handscanner (CR/LF/ESC) fallen weg. Besteht die Eingabe fast nur aus Ziffern (mindestens 8 Ziffern, höchstens 3 andere Zeichen, keine Buchstabenfolge), zählen nur die Ziffern – „0 88106-11712 01“ wird zu „0881061171201“. Bisher wurde z. B. ein Code mit vorangestelltem ESC als Katalognummer gesucht und nie gefunden. Die Karte zeigt die bereinigte Zahl mit Ziffernanzahl. Katalognummern wie „7567-81642-1“ behalten ihre Bindestriche.
  - **Alle Schreibweisen**: führende Nullen weg, dann auf 12 (UPC-A), 13 (EAN-13) und 14 Stellen (GTIN-14) aufgefüllt. Codes mit 2- oder 5-stelligem **Zusatzcode** (15, 17 oder 18 Ziffern) werden zusätzlich ohne Zusatz gesucht (erste 13 bzw. 12 Ziffern). Am Artikel gespeichert werden der gescannte Code und UPC-A/EAN-13 des eigentlichen Codes – auch die Dublettenprüfung erkennt die Platte so mit und ohne Zusatz.
  - **Discogs zuerst** (wenn ein Token eingetragen ist – dort sind Vinyl-Barcodes besser gepflegt): je Schreibweise eine Anfrage, aber nur bis eine etwas findet (schont das Anfragelimit). Danach **MusicBrainz** mit allen Schreibweisen in einer Abfrage. Bei Barcode-Suchen gibt es keinen Formatfilter (auch nicht in der normalen Online-Suche bei Discogs).
  - **Nichts gefunden**: klare Meldung mit der gesuchten Zahl und Ziffernanzahl und dem Hinweis „Katalognummer oder Interpret/Album versuchen“; ohne Discogs-Token zusätzlich der Hinweis, wo man ihn einträgt (Verwaltung › Sammlung). Die gesuchten Schreibweisen stehen darunter.
- **Build**: `scripts/build_ha_app.sh` ist durch das plattformunabhängige `scripts/build_ha_app.py` ersetzt (läuft auch unter Windows mit dem `.venv`-Python). Es übernimmt nur git-versionierte Dateien (ohne `__pycache__`), löst den Symlink `daliegts/CHANGELOG.md` in die echte Datei auf, setzt die Version, entfernt eine `image:`-Zeile und schreibt `run.sh` mit LF. Mit `--ziel <daliegts-ha-Klon>` schreibt es `daliegts/` direkt ins HA-Repository; `repository.yaml` dort wird nie überschrieben.
- **Workflow „Home-Assistant-App“** baut und veröffentlicht keine Images auf ghcr.io mehr (Home Assistant baut die App selbst aus dem Dockerfile in `daliegts-ha`) und füllt `daliegts-ha` nicht mehr automatisch. Bei jedem Versions-Tag prüft er nur noch: Versionen und Tag passen zusammen, `build_ha_app.py` läuft durch, Tests grün. Doku in `docs/HOME-ASSISTANT-APP.md` angepasst.

## v0.34.1 – 2026-11-18

- **Fehler behoben: Cover/Fotos wurden als Text angezeigt** (z. B. Klick auf ein Cover in der Sammlung). Im Home-Assistant-Container (python:3.11-slim ohne `/etc/mime.types`) kennt Python den Dateityp `.webp` nicht; die Bilder gingen deshalb als `text/plain` raus, und wegen `X-Content-Type-Options: nosniff` zeigte der Browser den Dateiinhalt als Text. `/media/…` setzt den Typ jetzt fest (`.webp`, `.png`, `.jpg`/`.jpeg`, `.gif`, `.bmp`, `.pdf`); unbekannte Dateien kommen als `application/octet-stream` zum Herunterladen. Zusätzlich werden beim Start die Typen für `/static` (`.webp`, `.svg`, `.js`, `.css`, `.wasm`, `.webmanifest` …) und für Backup-Downloads fest eingetragen.

## v0.34.0 – 2026-11-18

- **Platten scannen** (Sammlung › Tonträger, Knopf neben „＋ Tonträger“): Serien-Erfassung wie „Bücher scannen“ – per Handykamera oder USB-Handscanner (Code + Enter), das Eingabefeld behält nach jedem Scan den Fokus; Scans landen in einer Warteschlange, man kann also ohne Warten weiterscannen.
  - Je Scan Suche bei **MusicBrainz** und – mit Token – **Discogs**. Treffer beider Quellen zur selben Pressung werden zusammengelegt. **Genau ein Treffer**: wird automatisch mit Titelliste, Cover, Label, Katalognummer und Discogs-ID gespeichert. **Mehrere Treffer**: kurze Auswahl (Land, Jahr, Label, Kat.-Nr., Format), ein Tipp übernimmt. **Kein Treffer**: Hinweis mit Feldern für Katalognummer bzw. Interpret/Album (der gescannte Barcode wird trotzdem mitgespeichert) oder „Von Hand“.
  - **Barcode-Varianten**: UPC-A (12 Stellen) und EAN-13 mit führender 0 werden beide gesucht und beide am Artikel gespeichert – der normale Scanner findet die Platte danach mit jeder Schreibweise. **Katalognummern** werden mit und ohne Leerzeichen gesucht („8 55 497“ / „855497“). Codes, die kein Barcode sind, gelten als Katalognummer.
  - Oben einstellbar und für die Serie gemerkt (im Browser): **Lagerort, Medium** („automatisch“ = aus dem Treffer), **Zustand Platte/Hülle**, **automatisch speichern** an/aus. Ein gescanntes Lagerort-Etikett setzt den Lagerort der Serie.
  - **Dubletten** (Regel siehe unten) werden beim Scannen nicht angelegt und nicht verändert, sondern mit Link zur Detailseite gemeldet.
  - Unten die Liste der in dieser Serie erfassten Platten mit Cover-Miniatur, Lagerort und Link (bleibt beim Neuladen der Seite erhalten).
  - REST-API: `POST /api/v1/collection/records/scan`.
- **Eine Dubletten-Regel für alle Wege** – Platten-Scan, Formular „＋ Tonträger“, `POST /api/v1/collection/records` (ohne `id`) und damit auch Vinyl2MP3: Gleiche MusicBrainz-ID, Discogs-ID oder gleicher Barcode (12 oder 13 Stellen) = dieselbe Platte, sie wird aktualisiert. Interpret + Album + Jahr zählt nur noch, wenn die vorhandene Platte weder MusicBrainz- noch Discogs-ID hat (von Hand erfasst). **Geändert gegenüber 0.33**: Eine zweite Pressung mit gleichem Titel und Jahr, aber anderer ID, überschreibt die vorhandene nicht mehr, sondern wird neu angelegt.

## v0.33.0 – 2026-11-17

- **Sammlung** (neuer Menüpunkt unter „Lager“): Schallplatten, CDs, Kassetten und Bücher mit eigenen Feldern – Interpret, Album, Jahr, Label, Katalognummer, Medium, Zustand (Goldmine-Skala für Platte und Hülle), Titelliste mit Seiten, Digitalisiert-Vermerk; bei Büchern Autoren, Verlag, ISBN-10/13, Reihe mit Band, Sprache, Einband, signiert, gelesen. Ansichten nach Interpret/Autor gruppiert (A–Z), als Cover-Kacheln oder Tabelle, Filter nach Medium, Genre, Jahr, Ort, Reihe, Sprache und „gelesen“. Jeder Eintrag ist zugleich ein normaler Artikel mit Lagerort, Code und Etikett.
- **Erfassen mit Online-Daten**: Tonträger per Barcode, Katalognummer oder Interpret + Album über **MusicBrainz** (mit Titelliste und Cover aus dem Cover Art Archive) und **Discogs** (mit persönlichem Token); Bücher per ISBN („Bücher scannen“: Barcodes nacheinander scannen) über **Deutsche Nationalbibliothek**, **Open Library** und **Google Books** in einstellbarer Reihenfolge – fehlende Felder werden aus der nächsten Quelle ergänzt. Gleiche Platte (MusicBrainz-ID bzw. Interpret + Album + Jahr) oder gleiche ISBN wird aktualisiert statt doppelt angelegt.
- **Marktwerte** von Discogs: niedrigstes Angebot und – mit Token – Preisvorschlag zum eingetragenen Zustand. Einzeln, für die ganze Sammlung im Hintergrund oder **im Nachtlauf** (03:47, begrenzte Anzahl pro Nacht, ältester Stand zuerst; Verwaltung › Sammlung). Die Summe erscheint in der Sammlung und als Home-Assistant-Sensor.
- **Scanner**: Der Barcode einer Platte oder die ISBN eines Buchs (auch ISBN-10) öffnet direkt die Detailseite in der Sammlung; ein unbekannter Barcode bzw. eine unbekannte ISBN bietet „Als Tonträger erfassen“ / „Als Buch erfassen“ an.
- **REST-API** `/api/v1/collection/…` (Tonträger, Bücher, Online-Suche, ISBN-Abfrage, Marktwerte); `/api/v1/summary` enthält `collection` (Anzahl, Marktwert, Währung) und `books`. Beispiel-Sensoren unter Verwaltung › Home Assistant.
- **Backup/Export**: Tonträger, Titellisten und Bücher sind im offenen Exportformat enthalten (`media_records`, `media_tracks`, `book_records`). Zugangsdaten (Discogs-Token, Google-Books-Schlüssel) werden wie alle Geheimnisse nicht exportiert.
- **LED-Kette im Modus „xy“ (Reihen- + Spaltenleiste über mehrere Magazine)**: Zusätzlich zur Ansteuerung „Zeile + Spalte“ je Magazin lässt sich eine ganze LED-Kette auf „xy“ stellen – eine senkrechte Leiste mit einer LED je Reihe und eine Leiste an der Regalkante mit einer LED je Spalte über alle Magazine der Kette. Einstellen in der Wandansicht › „LED-Streifen über mehrere Module“ › Modus „xy“, optional mit Start-LED für Reihen- und Spaltenleiste. DaLiegt’s zeigt, wie viele LEDs gebraucht werden, und warnt, wenn der Controller zu wenige hat. Alle Magazine einer xy-Kette brauchen dieselbe Reihenzahl. Liegt etwas direkt im Magazin, leuchten dessen Spalten-LEDs.
- **Neue Vorlage „Magazin 4×8 + breit unten (33 Fächer)“** (z. B. Parkside Kleinteilemagazin 33 Fächer, 30,5 × 41,5 cm).
- **Von Hand gesetzte LEDs bleiben erhalten**: Eine LED-Zuordnung, die auf der Seite eines Fachs selbst eingetragen (oder im Raster mit +/− justiert) wurde, wird beim Neuberechnen einer LED-Kette oder im Möbel-Assistenten nicht mehr überschrieben. LED-Zuordnungen von vor 0.33 sind nicht als „von Hand“ erkennbar – solche Fächer bitte einmal auf der Fach-Seite neu eintragen.
- **Import-Assistent mit InvenTree-Datenbank**: übernimmt die InvenTree-Nummern wie der klassische Import – alte InvenTree-Etiketten funktionieren nach dem Import direkt beim Scannen; ein zweiter Import derselben Datei legt nichts doppelt an. Gehört ein InvenTree-Etikett schon zu einem anderen Ort, Artikel oder Bestand, wird es nicht umgehängt, sondern als Warnung gemeldet.
- Behoben: Nach dem Hochladen einer Datenbank im Import-Assistenten blieb die Datei unter Windows gesperrt.
- **HA-App**: Home Assistant baut die App selbst aus dem Dockerfile (keine `image:`-Zeile mehr in der `config.yaml`).
- Datenbank-Migrationen `0017_sammlung`, `0018_led_manuell` und `0019_sammlung_reparatur` (laufen beim Start automatisch). Sie prüfen vorher, was schon da ist: Auch Installationen vom früheren Pick-to-Light-Stand (Datenbank auf „0017“ mit Spalte `manual`) kommen sauber auf den neuen Stand und erhalten die Sammlungstabellen.

## v0.32.1 – 2026-10-14

- **Home-Assistant-App**: Der lokale Bau der App scheiterte mit „apt-get: not found“, weil Home Assistant die `build.yaml` nicht auswertete und sein eigenes Alpine-Basisimage einsetzte. Das Dockerfile nutzt jetzt fest `python:3.11-slim`; die `build.yaml` entfällt. Die Anwendung selbst ist unverändert.

## v0.32.0 – 2026-10-14

- **Kantenleisten über die ganze Wand** (Wandansicht › „Kantenleisten“): Eine senkrechte Leiste an der Seite (je Zeile) und eine waagerechte oben oder unten (je Spalte); das Fach liegt am Kreuzungspunkt. Die LEDs sitzen an festen Positionen: **eine LED je Fach** (genau neben jedem Fach, auch bei Magazinen mit unterschiedlichen Schubladenhöhen), **gleichmäßiger Abstand** (durchgehender LED-Streifen, z. B. 16,7 mm bei 60 LEDs/m) oder **eigene Positionen**. Fächer leuchten über alle LEDs in ihrer Höhe bzw. Breite; steht keine LED darin, leuchtet die nächste.
- **3D-Druck-Halterung**: Zu jeder Leiste erzeugt DaLiegt’s eine passende Halterung mit Tasche je Pixelplatine, Kabelrinne und Schraublöchern (Maße einstellbar, lange Leisten werden in druckbare Stücke geteilt) – als STL (wenn OpenSCAD auf dem Rechner ist) oder als OpenSCAD-Datei. Zu enge LED-Abstände werden gemeldet.
- Die Leisten-LEDs erscheinen mit Nummer in der Wandansicht (pink); die LEDs des gewählten Fachs leuchten grün. Leisten und LED-Ketten über Module können denselben Controller benutzen, solange die LED-Nummern getrennt sind.

## v0.31.0 – 2026-10-14

- **LEDs nur an den Außenkanten, auch über mehrere Magazine**: Im Kreuz-Modus (Zeile + Spalte) können Magazine nebeneinander die **Zeilen-LEDs** ihres Vorgängers mitbenutzen (gleiche Zeilen) und Magazine übereinander die **Spalten-LEDs** (gleiche Spalten). Geteilte LEDs werden nur einmal vergeben und in der Wandansicht blass dargestellt. Einstellbar je Modul in „LED-Streifen über mehrere Module“.
- **Beim Anlegen eines Lagerorts**: Der Assistent „Möbel anlegen“ kennt jetzt die Ansteuerung „Zeile + Spalte“ (Seiten wählbar) und kann das neue Magazin direkt an die LED-Kette der Wand anhängen – mit Teilen der Zeilen-/Spalten-LEDs.
- **WiFi-Steckdose für WLED** (WLED › Strom): Die Steckdose geht an, sobald ein Fach leuchten soll (optional schon beim Öffnen von Suche/Orten), und nach einstellbarer Zeit ohne Nutzung wieder aus. Unterstützt: Shelly Gen1 und Gen2+, Tasmota, Home Assistant (jede Steckdose; in der HA-App ohne Token) und freie Webhook-URLs. Mit Testknöpfen, Wartezeit für den WLED-Start und Anzeige der Restzeit.
- HA-App: `homeassistant_api` aktiviert, damit die Steckdose über Home Assistant geschaltet werden kann.

## v0.30.0 – 2026-10-13

- **LED-Modus je Magazin**: In der Wandansicht lässt sich pro Modul (Magazin/Lagerort) die Ansteuerung wählen: **Voll** (eine LED pro Schublade) oder **Zeile + Spalte (X-Y)** (je eine LED pro Zeile an der Seitenkante und je eine pro Spalte oben/unten; die Schublade ist der Kreuzungspunkt – spart viele LEDs, z. B. 13 statt 99). Seite, Reihenfolge, Umkehrung und Lücke sind einstellbar. Verbundene Schubladen leuchten über alle ihre Zeilen/Spalten. Keine Datenbank-Migration nötig.
- **LEDs in der Ansicht**: Der Knopf „💡 LEDs anzeigen“ blendet die berechneten LEDs mit Nummer direkt in die Wandansicht ein; die gewählte Schublade hebt ihre LEDs hervor.
- Hinweis: Bei mehreren gleichzeitigen Treffern im X-Y-Modus können zusätzliche Kreuzungspunkte mitleuchten.

## v0.29.1 – 2026-10-10

- **Suche**: Der Filter „Kategorie: alle“ löste die Fehlermeldung `{"detail":[{"type":"int_parsing" …` aus – behoben. Außerdem gibt es auf der Suchseite nur noch ein Suchfeld (oben); die Seite zeigt den Suchbegriff und die Filter mit „Filter anwenden“.

## v0.29.0 – 2026-10-10

- **Import-Assistent** (Verwaltung › Import): Eine Datei laden – CSV, JSON, Part-DB-SQL-Dump oder InvenTree-SQLite-Datenbank – und die Zuordnung selbst bestimmen. Part-DB und InvenTree werden automatisch zu einer Tabelle zusammengesetzt (Kategorie-, Lagerort- und Gehäusepfade, Bestand, bei InvenTree auch Hersteller/MPN und Parameter).
- **Spalten → Felder**: Spalten werden automatisch erkannt (deutsche und englische Namen, auch Part-DB-/InvenTree-Exporte) und lassen sich je Spalte ändern, auch als eigener Parameter. Mehrere Spalten können in dasselbe Feld fließen.
- **Werte umbenennen**: Liste aller vorkommenden Kategorien, Lagerorte, Gehäuse, Hersteller, Einheiten und Schlagwörter mit Eingabefeld „wird zu“ (z. B. „Resistors“ → „Passive/Widerstände“). Pfade mit „/“, „>“ oder „->“ werden vereinheitlicht.
- **Regeln**: „Wenn Feld enthält/ist/beginnt/endet/Regex/leer/größer/kleiner …, dann setze/ersetze/voranstellen/anhängen/Schlagwort/Zeile überspringen“, mit Platzhaltern wie {name} und {category}.
- **Abgleich**: gleicher Artikel nach Typnummer, Name oder Fremdcode; bei Treffern leere Felder ergänzen, überschreiben oder nichts ändern, Bestand dazubuchen, auf den Dateiwert setzen (Inventur) oder nicht anfassen. Fehlende Lagerorte werden auf Wunsch angelegt (auch unter einem Import-Ordner).
- **Probelauf mit Vorschau** (nichts wird gespeichert), automatische Datensicherung vor dem echten Import, Einstellungen als **Profil** speichern und wieder laden. Die bisherigen Part-DB-/InvenTree-Importe bleiben unverändert verfügbar.

## v0.28.0 – 2026-10-06

- **Eigene Lagerplätze und Bauteile freiwillig teilen**: Nach „Als Vorlage speichern“ fragt DaLiegt’s, ob die Vorlage geteilt werden soll („Nein, danke“ genügt); später über „Mit anderen teilen …“ in der Vorschau bzw. „⇪ Teilen“ am Artikel. Die Seite zeigt genau, was weitergegeben würde (nie LED-Verkabelung, Bestände, Preise, Fotos, Notizen), und erzeugt einen vorausgefüllten GitHub-Vorschlag, den du selbst abschickst. Es wird nichts automatisch gesendet.
- **Gegen Unsinn**: Qualitätsprüfung vor dem Vorschlag (aussagekräftiger Name, Quelle der Maße, mindestens zwei Fächer, Kategorie und Angaben beim Bauteil, nichts, was schon im Lieferumfang ist). Aufgenommen wird ein Vorschlag erst nach Prüfung durch den Betreiber der Sammlung (`tools/issue_to_file.py`).
- **Import mit eigener Auswahl**: Vorlagen-Katalog mit Filter nach Rubrik und Stichwort und Zähler; neu **Community-Bauteile** (Bauteil-Katalog › „Bauteile aus der Community-Sammlung holen“) mit Auswahl pro Bauteil. Nichts wird automatisch angelegt; Vorhandenes wird übersprungen, Bauteile kommen ohne Bestand; alle Werte werden bereinigt.
- Repository-Gerüst: `parts/`, `index-bauteile.json`, Prüfung und Aufbau für Bauteile, Anleitung für den Betreiber.

## v0.27.0 – 2026-10-06

- **Rubrik „Sortimentskästen“** in den Möbelvorlagen: alle Kleinteilemagazine verschiedener Hersteller stehen jetzt gemeinsam in einer Rubrik. Die Vorlagen-Liste ist nach Rubriken aufklappbar (Sortimentskästen, IKEA, Allgemein, Eigene Vorlagen).
- **Neue Sortimentskästen**: Parkside (Lidl) Kleinteilemagazin 33 und 17 Schubladen (30,5 × 41,5 cm), Stanley 30 Fächer (36,5 × 22 cm) und 9 Schubladen (1-93-978), Allit VarioPlus Metall 73 (48 Schubladen). Gehäusemaße laut Händlerangaben; das Schubladenraster ist aus Maßen abgeleitet (Hinweis in der Vorlage) und im Raster-Dialog anpassbar. Würth, Hazet und Gedore fehlen noch – dazu waren keine verlässlichen Maße zu finden.
- **Vorlagen-Katalog**: Unter den Vorlagen führt „Weitere Vorlagen aus dem Katalog holen …“ zu einer öffentlichen Sammlung auf GitHub (`rieders/daliegts-vorlagen`). Auswählen, importieren, fertig – so wächst die Bauteil- und Magazin-Datenbank mit. Nur Maße und Raster, nur über https, höchstens 1 MB, nur beim Öffnen der Seite; alle Werte werden geprüft und begrenzt. Katalog-Adresse einstellbar.
- Eigene Vorlagen teilen: JSON-Export in der Vorschau, Anleitung in `docs/VORLAGEN-TEILEN.md`. Im Ordner `community-vorlagen/` liegt das fertige Gerüst für das Repository (README, Beitragsregeln, Prüfskript, GitHub-Action, die `index.json` automatisch baut).
- Der JSON-Import bereinigt jetzt ebenfalls (keine LED-Verkabelung, begrenzte Größe und Fächerzahl).

## v0.26.0 – 2026-10-03

- **Vorlagen für Lagermöbel mit Vorschau**: Ein Klick auf eine Vorlage (Lagerorte › rechts) zeigt das Fachraster maßstäblich mit Anzahl Fächer, Maßen und Hinweis. Die Vorschau lässt sich **auf einen Ort im Baum ziehen** – dort wird das Möbel nach einer kurzen Namensabfrage angelegt. Am Handy (kein Ziehen) gibt es „＋ In Ort anlegen …“ mit Ortsauswahl, „Anpassen …“ öffnet den Möbel-Assistenten mit der Vorlage.
- Die Liste wurde ruhiger: kein „JSON“ mehr hinter jeder Zeile, der Export steht jetzt in der Vorschau.

## v0.25.1 – 2026-10-03

- Behoben: In der Liste „Vorlagen für Lagermöbel“ rutschte der JSON-Link bei langen Namen in die nächste Zeile und stand scheinbar vor dem nächsten Eintrag. Er bleibt jetzt immer rechts in der Zeile seiner Vorlage.

## v0.25.0 – 2026-10-02

- **Fremde Barcodes weiterverwenden** – vorhandene Etiketten müssen nicht neu gedruckt werden. Neu: Fremdcodes auch für **einzelne Bestände** (z. B. Herstellercode einer Filamentspule, Charge): Scanner › Bestand wählen › fremdes Etikett scannen › „Code nur für diesen Bestand“, oder Artikelseite › Bestand › ⋯. Der Scan findet dann genau diese Spule mit Restmenge.
- **Mehrere Codes nacheinander am Artikel**: Das Feld „Fremden Barcode“ bleibt nach jedem Scan bereit (Handscanner: Code, Enter, nächster Code); mehrere Zeilen auf einmal sind möglich. Fremdcodes lassen sich einzeln entfernen (✕).
- **Schutz vor Doppelzuordnung**: Gehört ein Code schon zu etwas anderem, kommt eine Meldung („gehört schon zu dem Artikel …“) statt stillem Umhängen. Eigene Codes (L-/A-/S-) können nicht als Fremdcode dienen.
- **Neue Seite „Fremde Barcodes“** (`/codes`): alle zugeordneten Fremdcodes mit Ziel, Herkunft, Suche und Entfernen, dazu die Anleitung, wie man zuordnet (auch von der Etikettenseite verlinkt).
- Beim Zusammenführen von Beständen wandern deren Fremdcodes mit. Migration 0016 (additiv).

## v0.24.0 – 2026-10-02

- **Fertige Vorlagen für verbreitete Möbel und Magazine** mit Maßen, gruppiert nach Hersteller beim Anlegen eines Moduls in der Lageransicht:
  - IKEA KALLAX (1×3, 1×4, 2×2, 2×3, 2×4, 3×4, 4×4, 5×5), BILLY (40×202, 80×202, 80×106), IVAR (1 Element 89×179), OMAR, TROFAST, ALEX (5 Schubladen), HELMER (6 Schubladen)
  - raaco 945-00, 936-01, 918-02, 906-03, 1260-00, 250/24-1; Allit VarioPlus Pro 53/100
- Maße laut Hersteller/Händler. Wo das Schubladen-Raster nur aus den Maßen abgeleitet ist, steht ein Hinweis in der Vorlage – im Raster-Dialog anpassbar.

## v0.23.1 – 2026-10-02

- **Einrichtungshilfe je Druckerfamilie** direkt im Formular (und bei nicht erreichbaren Druckern auf der Karte): bei Bambu Lab Schritt für Schritt Firmware-Stand, LAN-Modus, Entwicklermodus, Zugangscode, IP und Seriennummer je Modellreihe (X1/H2D, P1, A1), ebenso für Prusa, Klipper, OctoPrint und Creality.
- **Druckmodelle bleiben dauerhaft gespeichert**: Ist eine Datei nicht mehr auf dem Drucker, wandert das Modell ins Archiv („📦 Archiv · zuletzt 02.10.26“) – Verbrauch und Zähler bleiben. Filter alle / auf dem Drucker / Archiv. Gelöscht wird nur von Hand.
- Modelle von Hand anlegen und bearbeiten (geplanter Verbrauch in g, Notiz) – z. B. für Bambu-Drucke aus Bambu Studio. Kennt der Drucker nur den Fortschritt, rechnet DaLiegt’s mit diesen Gramm.
- Behoben: Bei Klipper/OctoPrint/Prusa/Bambu wurde durch die Meldung der laufenden Datei die übrige Bibliothek fälschlich als „nicht mehr auf dem Drucker“ markiert.

## v0.23.0 – 2026-10-02

- **Weitere 3D-Drucker**: Modellliste nach Familien – Creality (K1, K1C, K1 SE, K1 Max, K2, K2 Plus, Hi, Ender-3 V3 KE), **Bambu Lab** (A1 mini, A1, P1P, P1S, X1 Carbon, X1E, H2D; LAN-/Entwicklermodus, MQTT), **Prusa** (MINI+, MK4, MK4S, Core One, XL über PrusaLink), **Klipper** (Voron, Sovol, Elegoo Neptune 4, Qidi, Creality mit Root – über Moonraker) und **OctoPrint** (Ender-3, Prusa MK3S+, Anycubic, Artillery …).
- Klipper meldet den tatsächlichen Verbrauch (wie der K1). Prusa, OctoPrint und Bambu melden den Fortschritt – abgebucht wird Fortschritt × geplanter Verbrauch der Datei, bei Abbruch anteilig. Bambu: geplanter Verbrauch wird aus der .3mf gelesen; ist er nicht zu ermitteln, erscheint ein Hinweis zum Abbuchen von Hand.
- Formular zeigt je Familie die nötigen Felder (Seriennummer/Zugangscode, PrusaLink-Benutzer/Passwort, API-Schlüssel) und den Standard-Port. Gespeicherte Codes werden nicht angezeigt. Mehrfach-Spulensysteme heißen je Familie CFS/AMS/MMU.
- Die neuen Anbindungen sind ohne echte Geräte entwickelt (gegen die dokumentierten Schnittstellen) – Rückmeldungen mit Mitschnitt helfen.

## v0.22.2 – 2026-09-30

- Home Assistant kann DaLiegt’s jetzt direkt aus `github.com/rieders/Lagerverwaltung` installieren: `repository.yaml` im Hauptordner, App-Beschreibung in `daliegts/` mit fertigen Images von ghcr.io. Das separate Repository `daliegts-ha` und der Token entfallen.

## v0.22.1 – 2026-09-30

- Home-Assistant-App über GitHub: Die Action `ha-app.yml` baut bei jedem Versions-Tag fertige Images (amd64, aarch64) auf ghcr.io und aktualisiert das öffentliche App-Repository `daliegts-ha` (nur Beschreibung/Icons, kein Quellcode). In Home Assistant genügt dann das Repository hinzufügen; Updates erscheinen dort automatisch. Anleitung in `docs/HOME-ASSISTANT-APP.md`.

## v0.22.0 – 2026-09-30

- **Grundversion und DaLiegt’s Pro**: Lizenzschlüssel (Ed25519-signiert, offline geprüft) unter Verwaltung › Lizenz. Pro: Etiketten-Direktdruck, 3D-Drucker & Filament, Bestellplaner, Projekte/Stücklisten, Sprachsuche für Home Assistant, mehr als ein WLED-Controller. Ohne Lizenz bleiben alle Daten erhalten; „Nachdrucken“ öffnet dann den Browserdruck. Menüpunkte zeigen „Pro“. Lizenzen erstellen: `python -m app.license_tool` (siehe `docs/LIZENZEN-ERSTELLEN.md`).
- **Home-Assistant-App**: DaLiegt’s läuft direkt auf Home Assistant OS mit eigenem Eintrag in der Seitenleiste (Ingress). Der HA-Benutzer wird automatisch angemeldet, Daten sind in den HA-Backups enthalten. Bauen mit `./scripts/build_ha_app.sh`, Anleitung in `docs/HOME-ASSISTANT-APP.md`.

## v0.21.0 – 2026-09-30

- **LED-Ketten einmessen**: In der Lageransicht bei einer LED-Kette „🧭 Einmessen“ – am Streifen pulsiert die erste LED des nächsten Abschnitts grün, du tippst das Magazin an, an dem sie leuchtet. So ergibt sich die Reihenfolge der zusammengesteckten Magazine von selbst, ohne LEDs zu zählen. Mit ◀ ▶ lässt sich der Startpunkt um einzelne LEDs korrigieren (Kabelbrücken), „Rückgängig“ nimmt das letzte Magazin zurück.
- **„🎨 Prüfen“**: jedes Magazin der Kette leuchtet 20 Sekunden in einer eigenen Farbe, derselbe Farbpunkt erscheint am Modul in der Wandansicht.
- Neue Anleitung `docs/LED-VERKABELUNG.md`: Magazine modular verkabeln (Stecker rein/raus, Belegung, Strom, Reihenfolge, Einmessen).

## v0.20.1 – 2026-09-30

- **Neuer Name: DaLiegt’s.** Überall sichtbar umbenannt (Titel, Menü, Anmeldung, Einrichtung, Handy-App, Testdruck, Hilfetexte). Technisch bleibt alles beim Alten: Installationsordner `/opt/lagerwerk`, Datenbank, Updates, API-Header `X-Lagerwerk`, Home-Assistant-Befehl `LagerwerkWo`, Exportformat v1 (alte Exporte lassen sich weiter einspielen).
- KiCad: Artikelcode im Symbolfeld „DaLiegts“ wird erkannt (das bisherige Feld „Lagerwerk“ weiterhin).

## v0.20.0 – 2026-09-30

- **Zwei Etiketten je neuer Filament-Spule**: beim Anlegen „Spule + Verpackung“ (oder nur eins) – werden gleich auf den Etikettendrucker geschickt. Beide tragen denselben Bestands-Code (S-…), egal was du scannst, es ist diese Spule. Neue Vorlagen „Filament – Spule 40×16“ und „Filament – Verpackung 62×29“ (im Designer anpassbar); neues Feld „Angelegt am“ für Bestandsetiketten.
- Nach dem Anlegen erscheint eine Karte mit Knöpfen für beide Etiketten (ohne Etikettendrucker: Browserdruck).
- **Nachdruck** eines einzelnen Etiketts mit demselben Code (Standardvorlage, Standarddrucker, ohne Umweg): beim Lagerort/Fach, in der Lageransicht beim gewählten Fach, beim Artikel (Artikel-Etikett und je Bestand; Filament: Spule/Verpackung), bei eingesetzten Spulen und CFS-Plätzen.
- Etikettenseite: „Etikett kaputt oder unleserlich?“ – aufgedruckten Code abtippen (L-/A-/S- oder InvenTree-Code) und nachdrucken.

## v0.19.1 – 2026-09-30

- 3D-Druck: **„＋ Neue Spule anlegen“** direkt auf der Druckerseite (Material, Farbe, Marke, Restgewicht, Lagerort) – legt Artikel (Art Filament, Einheit g) und Spule an und setzt sie auf Wunsch gleich in den Drucker bzw. einen freien CFS-Platz. Jede Spule ist ein eigener Bestand.
- Spulenliste zeigt auch Artikel aus der Kategorie „Filament“ (und Unterkategorien); ist sie leer, steht ein Hinweis darin.

## v0.19.0 – 2026-09-30

- **Weitere Etikettendrucker**: Druckersprache wählbar – **Brother QL**, **Zebra (ZPL)**, **TSPL** (TSC, Xprinter, Munbyn, Godex …) und **Systemdrucker über CUPS** (z. B. DYMO LabelWriter, Laserdrucker). Netzwerk (Port 9100), USB am Server (`usb:/dev/usb/lp0`) oder CUPS-Warteschlange. Auflösung 203/300/600 dpi, Etikettengröße, Drehung, Versatz, Schwärzung; TSPL mit Lücke und „Farben umkehren“. Testdruck, Messmuster, Vorschau und Direktdruck für alle.
- **Brother-Treiber selbst geschrieben** (nach Brothers Raster-Befehlsreferenz) – die GPL-Bibliothek `brother_ql_inventree` ist entfernt. Ausgabe byte-genau geprüft gegen die bisherige Bibliothek (1572 Kombinationen aus Modell, Rolle, Schneiden, Schwärzung). Alle Abhängigkeiten sind jetzt MIT/BSD/Apache (siehe `docs/LIZENZEN.md`).
- Etiketten werden in der Auflösung des Druckers gezeichnet (scharfe QR-Codes auch bei 203 dpi).
- Behoben: Testdruck auf einer frischen Installation ohne Etikettenvorlagen.
- Migration 0013: Spalten `driver`, `dpi`, `media_w_mm`, `media_h_mm`, `gap_mm`, `invert` an `label_printers`.

## v0.18.0 – 2026-09-29

- **Neue Navigation**: Seitenleiste links mit Icons und Gruppen (Lager · Projekte · Einkauf · Werkstatt · Daten), Verwaltung und Konto unten; per « auf schmale Icon-Leiste einklappbar (wird gemerkt). Kopfzeile mit großer Suche (Taste „/“), „＋ Neu“-Menü (Artikel, Katalog, Foto erkennen, Projekt), LEDs aus und Scannen.
- **Am Handy**: Tab-Leiste unten (Start · Suchen · Scannen · Buchen · Menü) mit großem Scan-Knopf; das Menü öffnet als Schublade.
- Haltbarkeit, Inventur und 3D-Druck sind direkt im Menü erreichbar.

## v0.17.0 – 2026-09-29

- 3D-Druck: **Druckermodell** (K1, K1C, K1 Max, K1 SE, K2, Hi) und Option **„CFS vorhanden“** mit 4 Plätzen – Spulen je Platz scannen oder wählen. Mit einer Spule im CFS wird automatisch abgebucht, bei mehreren fragt Lagerwerk nach (bis der Verbrauch je Platz anhand eines Mitschnitts eingebaut ist). Warnung, wenn keine CFS-Spule genug Filament hat.
- **Druckmodelle**: Lagerwerk holt die Dateiliste vom Drucker (beim Verbinden, stündlich, per Knopf) mit geplantem Verbrauch aus dem Slicer und merkt sich nach jedem Druck den tatsächlichen. Tabelle „Reicht das eingelegte Filament?“ mit ✓/✗ je Spule; beim Nachdrucken kommt die Warnung schon beim Start.
- **Mitschnitt** der Drucker-Telemetrie (2/12/24 Std.) zum Herunterladen – Grundlage für die CFS-Unterstützung je Platz.
- Migration 0012: Spalten `model`, `has_cfs`, `cfs_slots`, `recording_until` an `printers_3d`, Tabelle `print_models`.

## v0.16.0 – 2026-09-29

- **3D-Druck: Filamentverbrauch automatisch** (Menü „3D-Druck“, Verwaltung › 3D-Drucker): Creality K1/K1C/K1 Max mit Original-Firmware (WebSocket Port 9999, kein Root). Spule per Scan oder Liste einsetzen; nach jedem Druck – auch abgebrochen – wird der tatsächliche Verbrauch in g (bzw. kg/m) abgebucht. Kennt der Drucker das geplante Gewicht der Datei, wird mit dem Verhältnis aus dem Slicer gerechnet, sonst über Durchmesser und Dichte (PLA/PETG/ABS/ASA/TPU/PC/PA aus dem Namen). Warnung „Spule reicht nicht“ beim Druckstart (Seite, Startseite, Home-Assistant-Sensor). Drucke ohne eingesetzte Spule werden gemerkt und können nachgetragen werden.
- **„Wo ist …?“ per Sprache** (Verwaltung › Home Assistant): API `GET /api/v1/wo?q=…` liefert einen Antwortsatz und lässt das Fach über WLED aufleuchten; fertige Home-Assistant-Konfiguration (Custom Sentences, rest_command, intent_script, Sensoren) zum Kopieren und Testfeld.
- **Datenblätter offline**: verlinkte Datenblätter werden als PDF beim Artikel gespeichert – nachts automatisch (bis 40), per Knopf am Artikel oder alle auf einmal (Verwaltung › Info-Provider). Webseiten mit PDF-Link werden aufgelöst; Fehlschläge werden 30 Tage nicht wiederholt.
- **Haltbarkeit** (`/ablauf`, Knopf „⏳ Haltbarkeit“ auf der Startseite): abgelaufen / in 30 Tagen / später, dazu Garantien, die bald enden. Kachel auf der Startseite, Zähler im Home-Assistant-Sensor.
- Migration 0011: Tabelle `printers_3d`.

## v0.15.0 – 2026-09-29

- **Buchen** (neuer Menüpunkt, PC mit Handscanner und Handy-Kamera):
  - 📤 **Ausbuchen**: Artikel scannen → Menge (Vorschlag 1) → Enter. Mehrere Bestände: Auswahl per Klick oder Nummer + Enter; erst das Fach scannen grenzt ein. Ampel-Artikel: Füllstand danach.
  - 🔀 **Umbuchen**: Artikel scannen → Ziel-Fach scannen → fertig (ganze Menge, optional Teilmenge). Artikel ohne Bestand/ohne Lagerort werden so zugeordnet (Menge abfragen).
  - 📥 **Einräumen**: Ziel-Fach scannen, dann nacheinander alle Artikel, die dorthin kommen.
  - „Zuletzt gebucht“ mit **↶ rückgängig** (Gegenbuchung „Storno“ in der Historie).
  - Scannt der Handscanner versehentlich ins Mengenfeld, wird nicht gebucht, sondern der neue Code verarbeitet.
- **InvenTree-Etiketten**: Bestandsetiketten `{"stockitem": N}` wählen genau den importierten Bestand; auch verstümmelte Scans eines Scanners mit US-Tastaturbelegung (`ÜÄstockitemÄÖ 12*`) und die Kurzform `INV-SI12` werden erkannt.

## v0.14.0 – 2026-09-28

- **Bestellplaner** im Projekt („🛒 Bestellplaner“): Fehlteile für N Platinen + auf Wunsch offene Einkaufsliste + Standardteile unter Mindestbestand (einzeln abwählbar) in einer Bestellung. Bereits bestellte oder schon gelistete Teile werden nicht doppelt gekauft.
- Ziel wählbar: günstigste Summe, wenige Pakete bevorzugen (gedachter Aufschlag je weiteres Paket) oder möglichst alles bei einem Händler. Vergleichstabelle „Alles bei …“ je Händler mit Summe inkl. Versand und was dort fehlt; jede Variante ansehen und übernehmen.
- „🔍 Online suchen“ fragt für alle Artikel des Bedarfs die eingeschalteten Händler ab (aktuelle Preise + neue Angebote); mehrdeutige Treffer landen wie gewohnt unter „Entscheidungen“.
- Fehlende Versandkosten direkt im Planer nachtragen; nicht zugeordnete Stücklistenteile per Knopf als Artikel anlegen.
- „Übernehmen“ setzt alles mit festem Händler auf die Einkaufsliste – dort Warenkorb-Export je Händler (CSV / Schnellbestellung) und „bestellt“-Status.

## v0.13.2 – 2026-09-28

- `install.sh`: Paketinstallation hängt nicht mehr stumm – bereits vorhandene Pakete werden übersprungen, apt-Ausgabe ist sichtbar, Zeitlimits für apt-Sperre und Download; schlägt nur die Schrift-Installation fehl, läuft die Installation weiter.

## v0.13.1 – 2026-09-28

- Etiketten-Vorlagen: **Zeilenumbruch je Zeile** („↵ nein / 2 Zeilen / 3 Zeilen“). Lange Namen brechen wortweise um statt abgeschnitten zu werden; erst wenn auch die letzte erlaubte Zeile voll ist, kommt „…“. Gilt für Browser-Druck und Direktdruck.

## v0.13.0 – 2026-09-28

- **Direktdruck auf Brother-QL-Netzwerkdrucker** (Etiketten → „🖨 Drucker“): Drucker mit IP-Adresse, Modell und eingelegter Rolle (Endlosband 12–102 mm oder Einzeletiketten) anlegen. Lagerwerk zeichnet die Etiketten selbst (300 dpi, gleiche Aufteilung wie die Vorschau) und schickt sie direkt an Port 9100 – kein Druckdialog, keine Skalierungsprobleme.
- **Testdruck**: Messmuster (Rahmen + 5-mm-Striche) oder Beispiel-Etikett je Art; Bildvorschau, wie es aus dem Drucker kommt; „Verbindung prüfen“; Feinjustierung (Versatz quer, Drehung 90/270°, Schwärzung).
- Etiketten-Seite: „🖨 n Etiketten an Drucker senden“ (Lagerorte auf Wunsch gleich als gedruckt markieren). Vorlagen-Designer: Testdruck auch ungespeicherter Vorlagen.
- Neue Abhängigkeit `brother_ql_inventree` (Brother-Rasterformat); `install.sh` installiert zusätzlich die Schriften `fonts-dejavu-core` und `fonts-liberation`.
- Migration 0010: Tabelle `label_printers`.

## v0.12.1 – 2026-09-28

- Behoben: **WLED ließ sich nicht ausschalten** – „Alle LEDs aus“ startete sofort wieder die Effektwand (Ruhemodus). Jetzt bleibt die Wand aus, bis wieder ein Lagerort angezeigt wird; erst danach zählt die Wartezeit für die Effektwand neu.
- Nach dem Anzeigen eines Lagerorts geht die Wand aus und startet den Effekt erst nach der eingestellten Wartezeit (vorher sofort).
- „Ruhemodus pausieren“ schaltet einen laufenden Effekt sofort aus und bleibt auch nach einem Neustart gespeichert (auch per API `/api/idle-pause`).

## v0.12.0 – 2026-09-28

- **Etiketten-Vorlagen** (Etiketten → „✎ Vorlagen gestalten“): für jede Etikettenart (Lagerort/Fach, Artikel, Bestand) beliebig viele Vorlagen. Je Vorlage: Format (Brother-Band, A4-Bogen oder eigene Größe), QR-Code / Strichcode / beides / keiner, Code links oder rechts, und bis zu 12 frei wählbare Zeilen (Feld, Schriftgröße, fett, freier Text). Live-Vorschau mit echten Daten, eine Vorlage je Art als Standard (★).
- **Artikel-Etiketten**: Name, Beschreibung, Wert, Parameter, MPN, Hersteller, Gehäuse, Kategorie, Lagerort (kurz/voll/Code), Bestand, Mindestbestand, Lieferant, Preis, Tags, Code. Auswahl per Suche (mehrere Artikel), „alle Artikel in Lagerort …“, 🏷 auf der Artikelseite oder Mehrfachauswahl in der Artikelliste („🏷 Etiketten drucken“).
- **Bestands-Etiketten** (Charge/Tüte) zusätzlich mit Menge, Charge, Seriennummer, Ablaufdatum; 🏷 je Bestand auf der Artikelseite.
- Die Etiketten-Seite zeigt immer eine Vorschau – ohne Auswahl mit Beispieldaten.
- Migration 0009 legt die Tabelle `label_templates` an und füllt Standardvorlagen.

## v0.11.2 – 2026-09-28

- Behoben: Etiketten-Vorschau brach mit „int_parsing … ort“ ab, wenn das Lagerort-Feld leer war oder im Browser nicht aufgelöst werden konnte. Der Lagerort wird jetzt auf dem Server erkannt.
- Lagerort-Eingaben (Etiketten, Artikel-Filter, Verschieben, Übertragen, Umlagern …) akzeptieren jetzt auch einen eindeutigen Namen („Kleinteilemagazin1“) oder das Pfadende („Regalwand / Kleinteilemagazin2 / Fach4“); bei Mehrdeutigkeit gibt es einen Hinweis statt einer Fehlerseite.
- Etiketten: „Unterorte einschließen“ lässt sich jetzt auch abwählen.

## v0.11.1 – 2026-09-28

- WLED-Ruhemodus als **Effektwand** einfacher einrichten: Feld „Start nach … Minuten ohne Nutzung“ (war nur intern auf 5 min), „Presets vom WLED laden“ (Auswahl mit Namen statt Nummer raten) und „▶ Effekt jetzt testen“.

## v0.11.0 – 2026-09-28

- **Auslager-Assistent** (▶ im Auftrag): führt Fach für Fach durch die Entnahme, in Laufreihenfolge nach Lagerort.
  - Groß: Lagerort, Bauteil, Bestückungsreferenz (z. B. „C1, C2“) und Menge; Mini-Ansicht des Magazins mit markiertem Fach (bei noch nicht angeordneten Möbeln die Nachbarfächer).
  - Mit WLED leuchtet das Fach automatisch.
  - **Handscanner**: Fach- oder Artikeletikett scannen – „✔ Richtiges Fach“ bzw. „✗ Falsches Fach“; Enter bestätigt die Entnahme.
  - „Fach hat weniger“ (tatsächliche Menge eintragen, Rest wird woanders gesucht oder bleibt offen), „Überspringen“, „Letzte Entnahme rückgängig“.
  - Am Ende: fehlende Teile mit Bestellstatus, Auftrag abschließen.
  - Für Handy optimiert.

## v0.10.1 – 2026-09-28

- **Bestellstatus überall sichtbar**: „🛒 zu bestellen“ (steht auf der Einkaufsliste, noch nicht bestellt) und „📦 bestellt“ (mit Datum, Lieferant und Bestellnummer, noch nicht eingetroffen) – in der Artikelliste, auf der Artikelseite, in Aufträgen, Projekten und in der Lageransicht beim Fach.
- Aufträge: je Fehlteil „muss bestellt werden“, „bestellt am … bei …“ oder „nicht auf der Einkaufsliste“; Übersicht „x zu bestellen / y bestellt“ und **„Alle als bestellt markieren“** (mit Bestellnummer) direkt im Auftrag. Die Auftragsliste zeigt die Zähler ebenfalls.
- Projekte: bei Fehlmengen „bestellt“ / „zu bestellen“ / „nicht bestellt“.
- Artikel unter Mindestbestand ohne Bestellung: Hinweis mit Link zum Nachbestellen.
- Startseite: Kacheln „🛒 zu bestellen“ und „📦 bestellt, unterwegs“.
- Einkaufsliste: Verweis „📋 Auftrag“ auch bei bereits bestellten Positionen.

## v0.10.0 – 2026-09-28

- **Projekte & Baugruppen** (neuer Menüpunkt „Projekte“): die Stückliste einer Platine oder Baugruppe speichern, z. B. „Lichtschranke Rev. A“.
  - **Direkt aus KiCad**: Schaltplan (.kicad_sch), Netzliste (.xml/.net) oder Stücklisten-CSV hochladen. Gleiche Bauteile werden zusammengefasst (R1, R2 …), Versorgungssymbole ignoriert, „nicht bestücken“ (DNP) erkannt, mehrteilige Symbole einmal gezählt.
  - **Automatische Zuordnung** zu Lagerartikeln: Lagerwerk-Code, MPN oder LCSC-Nummer im Symbol, sonst Wert + Gehäuse („10k“ + „R_0805“ findet „MD-0805 10K“, „4k7“ findet „4,7KOhm“). Bei mehreren Treffern Vorschläge zur Auswahl; einmal von Hand zugeordnet wird für künftige Importe gemerkt.
  - Die **Leiterplatte selbst** kann gleich als Artikel angelegt werden und gehört zur Stückliste.
  - **„Wie viele bauen?“**: Bedarf, freier Bestand und Fächer (📍, 💡) für N Stück; zeigt, wie oft das Projekt mit freiem Bestand baubar ist.
  - **Bauen**: legt einen Auftrag „Lichtschranke ×3“ an – Teile reserviert, Fehlteile auf der Einkaufsliste, Pickliste und schrittweise Entnahme wie bei Aufträgen.
  - Neuimport einer geänderten KiCad-Datei ersetzt die Stückliste, von Hand zugeordnete Teile werden wiedererkannt.
- Datenbank-Migration 0008 (Projekte, läuft automatisch mit Backup).

## v0.9.0 – 2026-09-28

- **Aufträge** (neuer Menüpunkt): Auftrag anlegen (Titel, für wen/Anlage, fällig am), Bauteile hinzufügen – per Suche oder als **Stückliste einfügen** („10 BC547“, „4x 100nF 0805“ oder CSV aus KiCad/Excel mit Menge/Wert/Referenz).
  - **Reservierung**: Bauteile sind ab dem Anlegen reserviert. Knappe Teile bekommen Aufträge mit höherer Priorität zuerst, sonst der ältere Auftrag. Am Artikel steht „X reserviert für AU-…, Y frei“.
  - **Fehlteile** kommen automatisch auf die Einkaufsliste (mit Verweis auf den Auftrag). Beim Wareneingang deckt die neue Ware den offenen Bedarf von selbst.
  - **Nach und nach entnehmen**: je Position Menge und Fach wählen oder „Alles Verfügbare entnehmen“; Rückgabe ins Lager möglich. Entnahmen stehen in der Historie mit „Auftrag AU-…“.
  - **Pickliste** zum Ausdrucken, nach Lagerort sortiert; 💡 zeigt alle Fächer des Auftrags; 📍 führt in die Lageransicht.
  - Status offen → in Arbeit → erledigt/storniert; beim Abschließen/Stornieren werden Reservierungen und noch nicht bestellte Fehlteile freigegeben.
  - Auftragscodes (AU-00001) sind scanbar; neues Recht „Aufträge“ (Familie: anlegen).
- Startseite: Kachel „Aufträge offen“.
- Datenbank-Migration 0007 (neue Tabellen für Aufträge, läuft automatisch mit Backup).

## v0.8.1 – 2026-09-28

- Lageransicht: **Ausgewähltes Fach deutlich hervorgehoben** – gelb mit rotem Rand, pulsierender Markierungsring darum, die übrigen Fächer werden abgeblendet (auch nach Scan oder „📍 Wo?“). Klick daneben oder Esc hebt die Auswahl auf. Suchtreffer kräftiger grün.

## v0.8.0 – 2026-09-28

- **Alte Import-Orte übertragen** (🔀 im Lagerorte-Baum, auf jeder Lagerort-Seite und unter Verwaltung › Import › Aufräumen › „Alte Lagerorte zuordnen“):
  - **Fächer 1:1 auf ein Möbel übertragen**: z. B. „Wandregal oben101…133“ aus Part-DB auf „Kleinteilemagazin 2“. Die Fachnummer im alten Namen bestimmt das neue Fach (oben104 → Fach 4), wahlweise der Reihe nach; Vorschau vor dem Übertragen.
  - **Ganzen Ort zusammenführen**: Inhalt, Unterorte (gleichnamige werden zusammengelegt) und Etiketten wandern in den neuen Ort, der alte verschwindet.
  - Alte Etiketten (Part-DB, InvenTree, Lagerwerk-Code des alten Orts) zeigen danach auf das neue Fach. Gleiche Artikel im selben Fach werden zu einem Bestand zusammengelegt. Vorher automatische Sicherung.
- **Artikelliste überarbeitet**:
  - Ohne Suchbegriff werden alle Artikel angezeigt (A–Z, seitenweise).
  - Neue Filter: Lagerort per Name/Pfad/Code (statt ID), „Platzhalter aus dem Import“, „Bestand ohne Lagerort“, „ohne Bestand“.
  - **Mehrfachauswahl**: Artikel anhaken (oder „alle“) und gemeinsam umlagern, einer Kategorie zuordnen oder löschen.

## v0.7.1 – 2026-09-27

- **Lagerorte-Baum bearbeiten** (im Admin-Modus): Jeder Eintrag hat beim Überfahren (am Handy immer) die Knöpfe ＋ Unterort anlegen, ✎ umbenennen, ⤴ verschieben nach … (Name, Pfad oder Code – alles darunter wandert mit) und 🗑 löschen (bei Inhalt mit Zielort, damit nichts verloren geht). Nach dem Anlegen bleibt man im Baum, der neue Ort ist aufgeklappt und markiert.
- Ziehen mit ⠿ verbessert: über einem zugeklappten Ort kurz verweilen klappt ihn auf, leere Orte zeigen beim Ziehen eine Ablagezone.
- Die Zahl im Baum zählt Bestände jetzt inklusive Unterorte.

## v0.7.0 – 2026-09-27

- **Räume unterteilen**: In der Lageransicht unter „✎ Anordnen › Raum unterteilen“ Bereiche wie „Regalwand“ oder „Schreibtisch“ anlegen und Module per „In Bereich verschieben“ hineinlegen. Jeder Bereich hat eine eigene, größere Ansicht; oben wechselt man per Reiter („Ganzer Raum“, Regalwand, Schreibtisch …). Codes und Etiketten bleiben gleich.
  - „Ganzer Raum“ zeigt die Bereiche als Karten mit freien Fächern; die Suche markiert, in welchem Bereich die Treffer liegen, und springt per Klick dorthin.
- **Lagerort-Übersicht aufgeräumt**: Orte mit Unterorten zeigen zuerst die Unterorte (mit Anzahl Bestände), die lange Artikelliste ist eingeklappt.
- **Aufräumen nach dem Import** (Verwaltung › Import › Aufräumen): Platzhalter „Unbenannter Lagerartikel …“ und leere Hilfsorte „InvenTree-Lagerort …“ auf einen Klick löschen – mit automatischer Sicherung vorher.
- **Handscanner am PC** (USB/Funk, z. B. EY-034): Etikett scannen, ohne vorher ein Feld anzuklicken – Lagerwerk springt zum Fach (in der Lageransicht markiert), zum Artikel oder Bestand; Lieferanten-Etiketten öffnen „Bauteil erkennen“. Im Scanner-Menü (📷) funktionieren alle Modi (Einlagern, Entnehmen, Inventur) auch mit dem Handscanner. Codes von Scannern mit US-Tastaturbelegung (ß statt -, y/z vertauscht) werden erkannt.

## v0.6.0 – 2026-09-27

- **Lageransicht als Hauptansicht** (neuer Menüpunkt „Lager“): Raum oben auswählen, alle Magazine und Regale mit ihren Fächern erscheinen.
  - Räume mit angeordneten Möbeln öffnen direkt diese Ansicht; die bisherige Liste gibt es über „Liste“.
  - **Frei oder belegt** auf einen Blick: freie Fächer sind dunkel und mit „frei“ beschriftet. „… von … frei“ hebt alle freien Fächer gelb hervor.
  - **Fach antippen**: Inhalt mit Menge („Widerstand 10k – 100 Stk“), direkt entnehmen – oder „Lagerfach ist frei“ mit „＋ Artikel hier einlagern“.
  - **Wo liegt das? – auch ohne WLED**: Suche markiert die Fächer und listet die Fundstellen mit Menge; antippen springt zum Fach. Am Artikel und im Scanner führt „📍 Wo?“ direkt in die Ansicht.
  - Die Ansicht zoomt auf die Möbel statt auf die leere Wand.
- **Stichproben-Inventur** (🎲 in der Lageransicht und unter Lagerorte): Raum oder Möbel wählen, Anzahl Fächer festlegen, Lagerwerk zieht zufällige Fächer.
  - Keine Wiederholungen: Fächer, die noch nie oder am längsten nicht geprüft wurden, kommen zuerst dran. Fortschritt „x von y Fächern geprüft“.
  - Je Fach Mengen bestätigen oder korrigieren; nur Abweichungen werden gebucht. Zählen im Scanner oder am Artikel zählt ebenfalls als geprüft.
  - „Fächer an der Wand zeigen“ markiert die Stichprobe in der Lageransicht.
- Datenbank-Migration 0006 (nur neue Spalte „zuletzt geprüft“, läuft automatisch mit Backup).
- Behoben: Die Bodenlinie in der Wandansicht war auch außerhalb des Bearbeitens sichtbar.

## v0.5.0 – 2026-09-27

- **Statistik** (neuer Menüpunkt):
  - **Lagerwert** in Euro mit Aufteilung nach Kategorie, Lagerort und Art sowie die wertvollsten Bestände.
  - Wert je Einheit: Kaufpreis am Artikel, sonst zuletzt bezahlter Preis (Wareneingang), sonst günstigster Shop-Preis. Artikel ohne Preis werden aufgelistet.
  - **Buchungen über die Zeit** (30 Tage, 90 Tage, 12 Monate, 5 Jahre): Anzahl, eingelagerte und entnommene Stück, Wert der Entnahmen, Buchungsarten, wer bucht, meist entnommene Artikel.
  - **Einkäufe** je Zeitraum und je Lieferant aus der Einkaufsliste.
  - **Bestandsliste mit Werten als CSV** (für Inventur oder Versicherung, öffnet direkt in Excel).
- Startseite zeigt den Lagerwert (nur mit Recht „Preise lesen“).

## v0.4.1 – 2026-09-27

- Lagermöbel: **leere Plätze** (Lücken ohne Fach), z. B. `* 3` = Spalte 3 in allen Reihen leer. Bleiben beim Umbauen erhalten und werden in Vorlagen gespeichert.
- „Als Vorlage speichern“ übernimmt jetzt auch Benennung und Zählrichtung.

## v0.4.0 – 2026-09-27

- **Bauteil erkennen** (📷 Erkennen auf Start- und Artikelseite):
  - **Tüten-Etikett scannen**: DigiKey/Mouser (ECIA-DataMatrix), LCSC- und TME-QR liefern Hersteller-Nr., Bestellnummer, Menge und Charge. Bekannte Artikel werden im Scanner direkt erkannt (z. B. zum Einlagern), unbekannte lassen sich mit einem Klick anlegen.
  - **Foto-KI** (optional, eigener Claude-API-Schlüssel): liest Aufdruck, Farbringe, Wert, Toleranz und Gehäuse; Farbringe werden von Lagerwerk selbst nachgerechnet.
  - Ergebnis ist immer ein **Vorschlag**: unsichere Felder sind markiert, Rückfragen lassen sich beantworten („Neu analysieren“), passende Shop-Angebote sind vorausgewählt, vorhandene Artikel und Katalogeinträge werden angezeigt.
- Einstellungen unter *Verwaltung › Info-Provider › Bilderkennung* (Schlüssel wird nicht exportiert).

## v0.3.3 – 2026-09-27

- Lagermöbel: „Schubladen je Reihe“ zählt jetzt Schubladen – eine breite (zusammengefasste) zählt als eine. Vorher entstand bei Reihen mit breiter Schublade rechts ein Loch. Breite Schubladen bekommen LEDs über ihre ganze Breite.

## v0.3.2 – 2026-09-27

- Wandansicht: **„Raster ändern / Vorlage anwenden“** auch für Magazine, die schon ein Raster haben – z. B. um eine falsche Zählrichtung zu korrigieren. LED-Ketten werden danach neu berechnet.
- Lagerort-Seite: „Fächer neu im Raster zuordnen“ bietet ebenfalls die Vorlagen an.

## v0.3.1 – 2026-09-27

- Neue Zählrichtung **blockweise**: je Reihenblock links, Mitte oben/unten, rechts – passend zu Magazinen mit großen Schubladen außen und zwei kleinen in der Mitte.
- Neue Vorlage **„Magazin groß/2×klein/groß + breit unten (17 Fächer)“** (wie Kleinteilemagazin1).
- „Raster festlegen“ in der Wandansicht: mehrere zusammengefasste Schubladen und Zählrichtung wählbar.

## v0.3.0 – 2026-09-27

- **Info-Provider** (Verwaltung › Info-Provider): Reichelt, Pollin, LCSC (ohne Schlüssel) sowie Mouser, DigiKey, TME (kostenloser Schlüssel). Anleitung: [docs/INFO_PROVIDER.md](docs/INFO_PROVIDER.md).
- **Bestellnummern tragen sich selbst ein**: Artikel mit Hersteller-Nr. werden beim Anlegen/Ändern bei allen Shops gesucht; eindeutige Treffer werden mit Preisstaffel, Lagerbestand und Link übernommen.
- **Nachfragen statt raten**: mehrdeutige/unsichere Treffer und fehlende Angaben landen unter *Entscheidungen*.
- **Preise aktualisieren & vergleichen** am Artikel und für die ganze Einkaufsliste (mit Fortschrittsanzeige), optional jede Nacht.
- **Online suchen** am Artikel: Treffer aller Shops mit Kosten für die Nachbestellmenge (inkl. Mindestmenge), Übernahme per Haken inkl. Hersteller-Nr., Hersteller, Datenblatt und Bild.
- **Wandansicht**: importierte Magazine (z. B. Kleinteilemagazin1–10 aus InvenTree) zeigen ihre Fächer sofort; mit „Raster festlegen“ (Vorlage oder eigenes Raster inkl. breiter Schublade) werden sie dauerhaft angeordnet – Namen, Codes und Etiketten bleiben.
- API-Schlüssel werden nie exportiert. Diagnose: `python -m app.cli provider-test <shop> <suche>`.
- Migration 0005 (neue Tabelle `provider_candidates`, neue Spalten an `supplier_parts`/`items`), neue Abhängigkeit beautifulsoup4.

## v0.2.1 – 2026-09-27

- Etiketten: QR-Codes füllen jetzt die vorgesehene Fläche aus (vorher zu klein gedruckt) und haben einen Ruhebereich für sicheres Scannen.
- Neue Vorlage **Brother Endlos 55×16 mm** (Fachname, Möbel, Code) und **eigene Etikettengröße** (Breite × Höhe in mm).
- Gewählte Etikettenvorlage lässt sich als Standard merken.

## v0.2.0 – 2026-09-27

- **Lieferanten & Hersteller** (neuer Menüpunkt):
  - Standard-Shops mit einem Klick (Reichelt, Conrad, Pollin, Mouser, DigiKey, LCSC, TME, Amazon, AliExpress, eBay), Such-Link frei anpassbar
  - Versandkosten, „versandkostenfrei ab“, Mindestbestellwert, Kundennummer
  - Doppelte Einträge zusammenführen (z. B. aus dem Part-DB-Import)
- **Bezugsquellen am Artikel**: mehrere Lieferanten mit Bestellnummer, Verpackungseinheit, Preisstaffel („1: 0,12; 10: 0,08“), Produkt-Link, „bevorzugt“; zeigt das günstigste Angebot für die Nachbestellmenge. Neues Feld **Nachbestellmenge**.
- **Einkaufsliste** (neuer Menüpunkt):
  - Vorschläge aus dem Mindestbestand, Artikel oder freier Text, 🛒 am Artikel und im Scanner
  - automatische Verteilung auf den günstigsten Lieferanten; optional **Versand optimieren** (bündelt, wenn Preis + Versand dadurch sinkt)
  - je Lieferant CSV und „Schnellbestellung kopieren“ (Bestellnr.;Menge), „Bestellt“ markieren
  - **Wareneingang**: bucht die Menge in den üblichen Lagerort ein
  - API: `GET/POST /api/v1/shopping`
- **Wandansicht** (🧱 an Räumen, Wänden, Regalen):
  - Module (Magazine, Regale, Kisten) maßstäblich anordnen, per Drag & Drop mit Einrasten
  - neue Module rechts, links, darüber oder darunter anfügen – aus Vorlage, eigenem Raster oder als Kiste
  - Suche in der Wand: Treffer leuchten auf, „💡 Treffer zeigen“
  - neue Vorlagen mit Maßen (Stapelmagazine, Regale); eigene Vorlagen speichern die Maße mit
- **Umbauen**: Reihen/Böden und Fächer eines Möbels nachträglich ändern; bestehende Fächer behalten Name, Code und Etikett, wegfallende müssen leer sein.
- **LED-Ketten**: ein WLED-Streifen durch mehrere Module; Reihenfolge, Lücken und Verkabelung je Modul einstellen, LED-Nummern werden fortlaufend berechnet (auch nach dem Umbauen).
- Neues Recht **Einkaufsliste & Bestellungen** (Familie: anlegen).
- Handy-App: nach einem Update werden CSS/JS neu geladen (Service-Worker-Cache mit Versionsnummer).
- Datenbank-Migration 0004 (nur neue Tabellen/Spalten), Exportformat bleibt v1 (neue Felder optional).

## v0.1.1 – 2026-09-26

- WLED: Der Blinkcode für Abteile wird jetzt fest ab Anzeigestart getaktet. Vorher konnten einzelne Blinks je nach Zeitpunkt verschluckt werden.
- Getestet mit Python 3.11 bis 3.13; Debian 12 und 13 werden unterstützt.

## v0.1.0 – 2026-09-26

Erste Version.

- **Lagerorte**:
  - Baum mit Drag & Drop und Text-Massenanlage
  - Lagermöbel-Assistent (Raster, breite Schubladen, Abteile) und Vorlagen
  - Raster nachträglich zuordnen
- **Artikel**:
  - Parameter mit Einheiten und Bereichssuche, Varianten
  - Bestandsmodi exakt, grob (Ampel) oder ohne Menge
  - Seriennummern und Chargen, Verleih, Kauf und Garantie
  - Anhänge, Zusammenführen von Artikeln
- **Bauteil-Katalog**: 906 Bauteile mit eigenen Gehäusebildern, Vergleichstypen inkl. DDR.
- **WLED**:
  - Anzeige mit Timeout, Blinkcode bzw. Abschnitt für Abteile, mehrere Treffer in Farben
  - LED-Assistent für ganze Möbel, Feinjustierung im Raster
  - Ruhemodus (Preset oder Bestandsampel)
- **Handy-PWA**: Kamera-Scanner (nativ oder zxing-wasm) mit den Modi Suchen, Einlagern, Entnehmen, Umlagern, Inventur, Schnell-Neuanlage und Etiketten zuordnen.
- **Etiketten**: QR/Code128 für Schubladenfront, Band und A4-Bögen, in Rasterreihenfolge.
- **Benutzer**: Gruppen mit feinen Rechten, Admin-Modus, PIN-Login, API-Tokens, Audit-Log mit Rückgängig.
- **Import**: Part-DB 0.x (SQL-Dump) und InvenTree (SQLite, Tracking-CSV, Medien), idempotent.
- **Betrieb**:
  - Backups mit Rotation, offenes Exportformat v1
  - sichere Migrationen mit Probelauf
  - `install.sh` und `update.sh` mit Rollback
