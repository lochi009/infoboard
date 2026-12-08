# Infoboard – Projektkontext & Arbeitsregeln

Dieses Projekt ist eine selbst gehostete Flask-Digital-Signage-Anwendung für Raspberry-Pi-Kioskdisplays.

## Aktuelle Architektur
- **Einstiegspunkt & Kern**: `app.py` (WSGI/Waitress), `core.py` (Flask-App, Auth, Berechtigungen, `LAYOUT_PRESETS`, `cec_scheduler`)
- **Services (`services/`)**: `activity_log.py`, `heartbeat.py`, `pdf_renderer.py`, `youtube.py`
- **Routen (`routes/`)**: `public.py`, `auth.py`, `admin_dashboard.py`, `displays.py`, `playlists.py`, `media.py`, `users.py`, `logs.py` (alle Endpoint-Namen für `url_for()` beibehalten)
- **Datenbank & Migrationen**: `models.py` (aktuelles Gesamtschema direkt in `CREATE TABLE`), `migrate.py` & `migrations/0001`–`0015` (Upgrades bestehender DBs + automatische Baseline bei Neuinstallation)
- **Admin-Frontend**: `templates/admin.html` (Rahmen + `window.INFOBOARD_ADMIN`), `templates/partials/` (Tabs & Modals), `static/css/admin.css`, `static/js/admin.js`
- **Kiosk-Frontend**: `templates/display.html`, `firefox-kiosk.sh`, `setup-kiosk-autostart.sh`

## Tests & Qualitätssicherung
- Nach Änderungen immer die automatisierte Testsuite ausführen (`pytest -v` bzw. `.venv\Scripts\python.exe -m pytest -v` unter Windows).
- Tests nutzen `INFOBOARD_CONFIG`, `INFOBOARD_DB` und `INFOBOARD_RENDERS` mit isolierten temporären Verzeichnissen (keine Auswirkung auf produktive Daten).
- Bei neuen Features oder Bugfixes passende Tests in `tests/` ergänzen.

## Offene Aufgaben & Roadmap
- Aktuelle offene Aufgaben (SD-Karten-Schutz, Sicherheit/Härtung, Betrieb/Monitoring, neue Signage-Features) stehen in `TODO.md`.
- Produktideen und Verlauf bereits umgesetzter Features stehen in `IDEAS.md`.
- Detaillierte Architektur-Referenz steht in `CLAUDE.md`.

## Wichtige Konventionen
- Sprache in UI, Fehlermeldungen und Projekt-Dokumentation (`TODO.md`, `IDEAS.md`): Deutsch.
- SD-Karten-Schreibvorgänge auf Raspberry Pi minimieren (RAM-Puffer, WAL-Modus, Batch-Transaktionen).
- Multi-User-Isolation (`@admin_required`, `_can_access_media`, `_resolve_playlist_user_id`, geteilte `Alle`-Medien mit `user_id = -1`) bei jeder neuen Route strikt einhalten.
