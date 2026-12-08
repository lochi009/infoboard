# Projektideen & Roadmap – Infoboard

Diese Datei sammelt Ideen, Erweiterungswünsche und Konzepte für die Weiterentwicklung von Infoboard, bevor sie umgesetzt werden.

---

## 💡 Offene Ideen

- [ ] **Standard- bzw. Fallback-Anzeige-Inhalte (Thüringer Design Handbuch)**  
  Standard- bzw. Fallback-Inhalte gemäß dem offiziellen Thüringer Design Handbuch erstellen und als Standardbespielung hinzufügen.

---

## 🗓️ Als Nächstes geplant

*(Hier können Ideen aus der Liste oben aufgenommen werden, sobald sie konkret ausgearbeitet und umgesetzt werden sollen.)*

---

## ✅ Bereits umgesetzt

- [x] Code-Qualität, Modularisierung & automatisierte Tests: `app.py` (~3.500 Zeilen) in `core.py`, `services/` (`activity_log`, `heartbeat`, `pdf_renderer`, `youtube`) und `routes/` (8 Module) aufgeteilt; `templates/admin.html` (~9.350 Zeilen) in `static/css/admin.css`, `static/js/admin.js` (mit Cache-Busting `?v={{ app_version }}` & `window.INFOBOARD_ADMIN`) sowie 5 Jinja-Partials (`templates/partials/`) zerlegt; doppelte `ALTER TABLE`-Migrationen in `models.py` mit `migrate.py` vereinheitlicht (inkl. Python-3.12-Datetime-Bereinigung); automatisierte `pytest`-Testsuite mit 49 Tests eingerichtet (`tests/`, `pytest.ini`)

- [x] Überarbeitete Medienbibliothek & Drag-&-Drop-Upload: Moderne Drag-&-Drop-Upload-Zone mit Mehrfachauswahl (`multiple`), Dateiliste vor dem Absenden und direkter Admin-Besitzer-Vorauswahl; klickbare Mini-Thumbnails (`44 × 28 px`) in der Tabelle, einheitliche SVG-Aktionen (inkl. kompaktem Papierkorb-Icon ohne Spacer-Lücken), Verwendungs-Filter (*Aktiv in Playlist* / *Ungenutzt*), Mehrfachauswahl mit Sammelaktionen (*Schützen*, *Schutz aufheben*, *Besitzer setzen*, *Löschen*) sowie einheitliche Paginierungs-Fußzeile (`15 / 30 / 50` pro Seite) (`models.py`, `app.py`, `templates/admin.html`)

- [x] Überarbeitetes Aktivitätsprotokoll (Logs): Kompakter Kopfbereich mit RAM-Puffer-Status-Pill, Direkt-Speichern und aufklappbarem `⚙ Einstellungen ▾`-Drawer; gerahmte Log-Karte mit einzeiliger Filterleiste (300-ms-Live-Suche mit Clear-Button, Kategorie-, Zeitraum-Filter `Heute`/`7`/`30` Tage und Level-Chips `Alle`/`Info`/`Warnung`/`Fehler`), Tages-Trennzeilen, farbigen Warn-/Fehler-Randmarkierungen, klickbaren Kategorie-Pills/IPs sowie wählbarer Seitengröße (`25`/`50`/`100`) (`models.py`, `app.py`, `templates/admin.html`)

- [x] Erweiterte Medienbibliothek & geteilte Inhalte (`Alle`): Vereinheitlichte Tab- und Bereichsüberschriften (`Medienbibliothek` / `Meine Medienbibliothek` inkl. Benutzername), automatische Suche mit Debounce ohne „Filtern“-Button, Inline-Besitzerwechsel für Administratoren per Klick auf das Besitzer-Badge (absolut positioniertes Dropdown ohne Layout-Verschiebung) sowie neue Besitzerkategorie **`Alle`** (`user_id = -1`), deren Inhalte für alle Benutzer sichtbar, in der Vorschau abrufbar und in eigenen Playlists nutzbar bleiben (Schreib-/Löschzugriff nur für Admins) (`models.py`, `app.py`, `templates/admin.html`)

- [x] Überarbeitete Playlist-Darstellung & Auswahl-Modal: Kompakte Zonen-Karten mit Mini-Vorschaubildern (`44 × 28 px`), bündig rechts ausgerichteter Dauer-Eingabe (`[Dauer | s]`), fest positioniertem Header-Button mit dynamischer Beschriftung (`+ ersten Inhalt hinzufügen` / `+ weiteren Inhalt hinzufügen`), fortlaufendem Schnell-Link bei leeren Benutzer-Spalten, Schnellwechsel `zur heutigen Playlist wechseln →` in der Kontextleiste sowie zentralem Auswahl-Modal mit Live-Suche, Typ-Filter-Chips, Benutzer-Bibliotheksüberschrift und 1-Klick-AJAX-Hinzufügen (`app.py`, `templates/admin.html`)

- [x] Aufteilung der Display-Konfiguration in **`⚙ Einstellungen`** (Allgemein, Auflösung, Standarddauer inkl. Synchronisierung in alle Zonen, Burn-In-Schutz, Kiosk-URL & Wartung) und **`⊞ Layout`** (Zonen-Aufteilung, Hintergrund, Fortschrittsanzeige, Kopfzeile/Logo & Tickerbalken) über partielle Settings-Updates (`settings_section`) (`models.py`, `app.py`, `templates/admin.html`)

- [x] Überarbeitetes HDMI-CEC-Schaltzeiten-Menü mit **Von–Bis**-Ferien-/Schließzeiten-Pause: Zweispaltiger Kopfbereich (HDMI-Ausgang + manueller Test links, Von–Bis-Datumsbereich mit Live-Validierung und Status für aktive/geplante Pausen rechts), 7-Zeilen-Wochenplan mit Aktiv-Checkboxen, Live-Betriebsdauer und Schnellaktionen (`Mo–Fr 07:00–18:00`, `Mo → Di–Fr`, `Mo → Alle`, `Alle leeren`) sowie automatischem Ausgrauen aller Felder bei deaktiviertem CEC (`migrations/0014_power_schedule_pause_from.py`, `cec_control.py`, `models.py`, `app.py`, `templates/admin.html`)

- [x] Grafisches Logo als erstes Element der Display-Kopfzeile: Pro Display hochladbares Logo (PNG, SVG, JPG, WebP, GIF bis 5 MB) inkl. Vorschau auf Schachbrett-Hintergrund und „Logo entfernen“-Option in den Display-Einstellungen, automatischer Dateibereinigung beim Ersetzen/Löschen, Live-Aktualisierung über `header_logo_url` sowie proportionaler Darstellung links vor dem Titel (`migrations/0013_header_logo.py`, `models.py`, `app.py`, `templates/admin.html`, `templates/display.html`)

- [x] Frei verschiebbares Wochenvorschau-Overlay (`#preview-banner`) mit stabiler Breite: Per Maus und Touch über Griff-Symbol (`⠿`) oder freie Bannerfläche verschiebbar, Iframe-Schutz während des Ziehens, Viewport-Begrenzung, Speicherung der Position in `localStorage`, Doppelklick-Reset sowie dynamisch auf den längsten Wochentag fixierte kompakte Breite ohne Größen-Springen (`templates/display.html`)

- [x] Erweiterung des Deployment-Skripts (`deploy.sh`): Automatische Prüfung und Nachinstallation von Firefox (`firefox` / `firefox-esr`), optionale Installation empfohlener Schriftarten-Pakete (`ttf-mscorefonts-installer`, `fonts-crosextra-carlito`, `fonts-crosextra-caladea`) sowie einmaliges `apt-get update` (`deploy.sh`, `DEPLOYMENT.md`)

- [x] Admin-Menüpunkt „Logs“ (Aktivitätsprotokoll, nur für Administratoren): Protokolliert alle relevanten Aktionen (Anmeldung, Displays, Playlists, Medien, Benutzer, HDMI-CEC inkl. automatischer Schaltvorgänge, System) mit einstellbarem Aufbewahrungszeitraum (`1–365 Tage`) sowie SD-Karten-schonendem, gepuffertem Polling-Writer (RAM-Puffer + konfigurierbares Batch-Schreibintervall, `atexit`-Flush, sofortige RAM+DB-Ansicht, Suche, Kategorie-/Level-Filter, manueller Flush & Leeren) (`migrations/0012_activity_logs.py`, `models.py`, `cec_control.py`, `app.py`, `templates/admin.html`)

- [x] Display-Heartbeat („Online / Zuletzt gesehen“) und sauberer Leer-Zustand (`200 OK` statt `404`): Serverseitige In-Memory-Protokollierung der 10-Sekunden-Display-Polls (ohne Vorschau-Verfälschung), Live-Status-Pill im Display-Kopf (`● Online` / `● Seit X Min. offline` / `● Nicht verbunden`) mit 15-Sekunden-Aktualisierung über `/api/displays/heartbeat` sowie sauberer Leer-Zustand (`mode: 'empty'`) inklusive Anwendung aller Display-Einstellungen (Hintergrundfarbe, Kopfzeile/Uhr, Lauftext, Burn-In-Schutz, Auto-Reload) auch ohne konfigurierte Medien (`app.py`, `templates/display.html`, `templates/admin.html`)

- [x] Temporäre Pausierung der HDMI-CEC Ein-/Ausschaltzeiten bis einschließlich einem wählbaren Datum (z. B. für Ferien oder Schließzeiten): Datumsfeld und „Pause aufheben“-Button im Schaltzeiten-Drawer, gelber Pausen-Badge im Display-Kopf, Überspringen automatischer Schaltvorgänge und Neustart-Wiederherstellung während der Pause sowie automatischer Weiterlauf am Folgetag (`migrations/0011_power_schedule_pause.py`, `cec_control.py`, `models.py`, `app.py`, `templates/admin.html`)

- [x] Interaktive 7-Tage-Wochenvorschau direkt in der Vollbild-Vorschau: Wochentags-Umschalter (`◀ Mo–So ▶`) und Pfeiltasten-Navigation (`←`/`→`) über `?preview_weekday=0..6`, Anzeige von Nutzer und geplanten Schaltzeiten im Vorschaubalken sowie dunkles Standby-Overlay an laut Schaltplan ausgeschalteten Tagen (`app.py`, `templates/display.html`, `templates/admin.html`)

- [x] Erweiterte Tages-Vorschau und aufgeräumter Anzeigekopf: Miniaturvorschau stellt nun auch Inhalte der Verwaltung (sowohl in gesperrten Bereichen als auch als Ausweichinhalt in leeren, freigegebenen Nutzerbereichen) blass und entsättigt mit kleinem Verwaltungshinweis dar; darüber steht der nächste geplante Darstellungstag („Vorschau für Wochentag, den Datum“), darunter der Verweis zur vergrößerten Vorschau; leere, freigegebene Bereiche sind gestrichelt umrahmt und tragen eine anklickbare Schaltfläche „+ Bestückbar“, die zur zugehörigen Wiedergabeliste springt, sie auffällig blinkend hervorhebt und den Eingabefokus auf das Auswahlfeld setzt; ein Klick auf die Miniaturvorschau öffnet die berechtigungsgeprüfte Ansicht des geplanten Darstellungstags (inklusive dauerhaftem, großem Vorschau-Hinweisbalken mit Nutzer, Wochentag und Datum); Schaltfläche „Live-Anzeige“ direkt in der Titelzeile, Adresse mit Kopierschaltfläche in den Anzeigeeinstellungen, Metadaten zweizeilig gruppiert (Auflösung und Aufteilung in Zeile 1, Anschluss und Einbrennschutz in Zeile 2) sowie einzelnes, oben aufklappendes Formular für neue Anzeigen (`app.py`, `templates/admin.html`, `templates/display.html`)

- [x] Konfigurierbare Kopfzeile (optionaler Titel links, Live-Datum & Uhrzeit rechts) sowie flüssiger Tickerbalken unten pro Display inkl. Mehrbenutzer-Ticker-Editor mit Admin-Vorrang und automatischer Kontrastanpassung (`migrations/0010_header_footer_ticker.py`, `models.py`, `app.py`, `templates/display.html`, `templates/admin.html`)

- [x] Einstellungsbereich für Displays hinter einem Einstellungs-Button ein- und ausklappbar gemacht (`templates/admin.html`)
- [x] Bereich „Neues Display hinzufügen“ hinter einem Button verborgen (`templates/admin.html`)
- [x] Größe der Render-Voransicht pro Display verdoppelt (`240 × 136 px`)
- [x] Normale Vollbild-Playlist bei aktivem Mehr-Zonen-Layout in der Admin-Oberfläche ausgeblendet und Rückkehr zum Vollbild im Backend abgesichert (`app.py`, `templates/admin.html`)
- [x] Mehrbenutzer-System mit isolierten Medienbibliotheken, Zonen-Freigaben per Checkbox und Wochentags-Planung pro Display (`migrations/0006_multi_user.py`, `models.py`, `app.py`, `templates/admin.html`)
- [x] HDMI-CEC Ein-/Ausschaltzeiten pro Display & Wochentag inkl. HDMI-Port-Auswahl, Doppelbelegungsschutz, Neustart-Wiederherstellung und Live-Statusanzeige in der Displayübersicht (`cec_control.py`, `migrations/0007_cec_power_schedule.py`, `models.py`, `app.py`, `templates/admin.html`)
- [x] Burn-In- / Geisterbild-Schutz pro Display mit Pixel-Shift (±5 px), periodischem Screen-Wash sowie manuellem „Screen-Wash testen“-Button (`migrations/0008_burn_in_protection.py`, `models.py`, `app.py`, `templates/admin.html`, `templates/display.html`)
- [x] Medienbibliothek erweitert um Filter- & Sortierfunktionen, Löschschutz vor automatischer Bereinigung, Lightbox-Voransicht, `● Aktiv`-Verwendungs-Badge, Umbenennen über Stiftsymbol (`✎`) sowie kompakten Tabbed-Upload (`migrations/0009_media_protection.py`, `models.py`, `app.py`, `templates/admin.html`)
- [x] UI/UX-Überarbeitung der Verwaltungs-Oberfläche: Hell-/Dunkel-/System-Theme-Umschalter mit vollständigem Dark Mode; automatischer Admin-Start in der heute geplanten Playlist inkl. Schnellwechsel-Buttons (`Admin-Playlist bearbeiten`) in Toolbar und gesperrten Admin-Zonen; Display-Kopf mit vergrößerter Bezeichnung, Live-CEC-Status-Pill, kontextabhängigem Ein-/Ausschalt-Button (mit Sicherheitsabfrage, bei unklarem Status ausgeblendet), „Status prüfen“-Button, kompakten Schaltzeiten, beschrifteten Metadaten und prominentem „Heute“-Badge links in der Statusleiste; Accordion-Drawer (*Einstellungen*, *Anzeigeplan*, *Ein- und Ausschaltzeiten*) mit 5-Spalten-Wochentagsraster (Mo–Fr in einer Zeile); visuelles 7-Spalten-Layout-Grid, Zonenkarten mit Mini-Layout & Vorschau sowie klar abgegrenzte Upload- und Medienbibliothek-Karten (`cec_control.py`, `app.py`, `templates/admin.html`)
