# DaLiegt’s für Home Assistant

DaLiegt’s verwaltet Bauteile, Werkzeug und Vorräte – und lässt das richtige Fach per WLED aufleuchten.
Als App läuft es direkt auf deinem Home Assistant und erscheint in der Seitenleiste.

## Erster Start

1. App starten, dann links in der Seitenleiste **DaLiegt’s** öffnen.
2. Du bist automatisch mit deinem Home-Assistant-Benutzer angemeldet. Der erste Benutzer wird Admin,
   weitere Home-Assistant-Benutzer bekommen die Gruppe „Familie“ (änderbar unter Verwaltung › Benutzer).
3. Lagerorte anlegen oder alte Daten importieren (Verwaltung › Import: Part-DB, InvenTree, DaLiegt’s-Export).

## Handy-Scanner

Die Kamera braucht HTTPS. Über die Home-Assistant-App bzw. Nabu Casa ist das automatisch der Fall.

## QR-Codes auf Etiketten

QR-Codes enthalten eine Adresse. Soll ein Handy ohne Home Assistant sie öffnen können:
unter **Netzwerk** Port 8000 freigeben und in den Optionen **Adresse für QR-Codes** eintragen,
z. B. `http://homeassistant.local:8000`. Über diesen Port meldet man sich mit Benutzername und Passwort an
(Passwort unter „Konto“ setzen).

## Sammlung (Platten, CDs, Bücher)

Unter **Sammlung** in der Seitenleiste. „＋ Tonträger“ sucht per Barcode, Katalognummer oder Interpret/Album
bei MusicBrainz und – mit einem persönlichen Discogs-Token – bei Discogs; „Bücher scannen“ fragt per ISBN die Deutsche
Nationalbibliothek, Open Library und Google Books ab. Mit dem Handy-Scanner öffnet der Barcode einer
erfassten Platte bzw. die ISBN eines Buchs direkt die Detailseite.

„Platten scannen“ erfasst einen ganzen Stapel am Stück: Lagerort, Medium und Zustand einmal oben einstellen,
dann die Barcodes nacheinander scannen (Handykamera oder USB-Handscanner). Bei genau einem Treffer wird die
Platte mit Titelliste und Cover sofort gespeichert, bei mehreren tippst du die richtige Pressung an; ohne Treffer
hilft die Katalognummer. Schon vorhandene Platten werden gemeldet statt doppelt angelegt.

Discogs-Token, Reihenfolge der Buchquellen und den nächtlichen Abgleich der Marktwerte stellst du unter
Verwaltung › Sammlung ein. Für das Dashboard liefert `/api/v1/summary` Anzahl und Marktwert
(Beispiel unter Verwaltung › Home Assistant).

## Kassenbons aus einem Ordner

Fotos und PDFs in `/share/daliegts/bons` liest DaLiegt’s von selbst und legt sie unter **Vorräte › Preise › Bons prüfen**
zur Bestätigung ab. Erreichbar ist der Ordner über die App „Samba share“ (`\\homeassistant\share\daliegts\bons`) oder mit
einer Sync-App am Handy. Gelesene Dateien wandern nach `erledigt`. Der Ordner „share“ ist nicht Teil des App-Backups.

## Datensicherung

Alle Daten liegen im App-Ordner und sind in den Home-Assistant-Backups enthalten. Zusätzlich legt DaLiegt’s
jede Nacht eine eigene Sicherung an (Verwaltung › Backup).

## Umzug von einer anderen Installation

Alte Installation: Verwaltung › Backup › Export. In der App: Verwaltung › Import › DaLiegt’s-Export.

## Lizenz

Die Grundversion ist kostenlos. DaLiegt’s Pro (Etikettendrucker, 3D-Drucker, Bestellplaner, Projekte,
Sprachsuche, mehrere WLED-Controller) wird unter Verwaltung › Lizenz freigeschaltet.
