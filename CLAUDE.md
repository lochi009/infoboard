# CLAUDE.md

This file provides guidance to AI assistants and developers when working with code in this repository.

## Project Overview

Infoboard is a Flask-based digital signage web application designed for Raspberry Pi kiosk displays. It supports multiple displays, multi-zone layouts (up to 4 zones), per-zone playlists, multiple media types (PDF, image, image gallery, local video, YouTube embed, proxied website), multi-user content isolation, and weekday-based scheduling.

## Technology Stack

- **Backend**: Flask 3 (Python web framework)
- **WSGI Server**: Waitress 3.0 (production server)
- **Authentication**: Flask-Login 0.6.3 with bcrypt 4.1.2
- **Database**: SQLite (`infoboard.db`, managed via `models.py` and `migrations/`)
- **PDF Rendering**: `pdftoppm` (`poppler-utils`) + Pillow for spread stitching — pre-renders PDFs server-side into `renders/<display_id>/`
- **Frontend**: Vanilla JS + SortableJS (`static/js/sortable.min.js`)
- **Storage**: Local filesystem (`uploads/`, `renders/`)

## Common Commands

### Setup and Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Generate admin password hash
python3 generate_password_hash.py

# Create configuration from template
cp config.json.example config.json
# Then edit config.json with your settings
```

### Running and Migrating

```bash
# Apply pending database migrations
python3 migrate.py

# Start production server with Waitress
python3 app.py

# URLs:
# Display: http://localhost:8080/display/<slug>
# Admin:   http://localhost:8080/admin
```

### Database Reset

```bash
rm infoboard.db
python3 app.py  # Reinitializes database via models.init_db()
```

## Architecture

### Application Structure

- **`app.py`**: Slim WSGI entry point (~65 lines) wiring `core.py`, `services/`, and `routes/`, with backwards-compatible re-exports and Waitress startup.
- **`core.py`**: Shared Flask `app`, `LoginManager`, `User`, `@admin_required`, media/playlist permission helpers, `LAYOUT_PRESETS`, `cec_scheduler`, and admin preview slot builder.
- **`services/`**: Cohesive service modules:
  - `services/activity_log.py`: SD-card-friendly RAM-buffered `ActivityLogWriter`.
  - `services/heartbeat.py`: In-memory kiosk display heartbeat tracking.
  - `services/pdf_renderer.py`: Server-side `pdftoppm` + Pillow rendering and on-demand spread generation.
  - `services/youtube.py`: YouTube URL detection and embed parameter parsing.
- **`routes/`**: Modular route files registering onto `app` while preserving all Flask endpoint names (`public.py`, `auth.py`, `admin_dashboard.py`, `displays.py`, `playlists.py`, `media.py`, `users.py`, `logs.py`).
- **`models.py`**: SQLite database schema initialization (`init_db`, single source of truth with all current columns in `CREATE TABLE`) and CRUD operations with `get_db()` context manager. Supports `INFOBOARD_DB` env override for isolated tests.
- **`migrate.py` & `migrations/`**: Numbered migration scripts (`0001_...` through `0015_browser_restart.py`). Fresh installs record baseline automatically in `init_db()`; existing databases apply pending migrations automatically via `migrate.apply_migrations()`.
- **`cec_control.py`**: HDMI-CEC display power control (`cec-ctl` from `v4l-utils`) and background scheduler with startup recovery and Von–Bis holiday/closure pause (`power_schedule_paused_from` / `power_schedule_paused_until`).
- **`config.py`**: Loads configuration from `config.json` (supports `INFOBOARD_CONFIG` env override).
- **`templates/admin.html` + `templates/partials/` + `static/css/admin.css` + `static/js/admin.js`**: Modular role-aware management UI with separate cache-busted CSS/JS (`?v={{ app_version }}`), `window.INFOBOARD_ADMIN` bootstrap config, and per-tab Jinja partials (`admin_tab_displays.html`, `admin_tab_content.html`, `admin_tab_users.html`, `admin_tab_logs.html`, `admin_modals.html`).
- **`templates/display.html`**: Fullscreen kiosk display client polling `/api/display/<slug>/zone/<zi>/current` every 10 seconds.
- **`templates/login.html`**: Login form for both Administrator and standard users.
- **`tests/` & `pytest.ini`**: Automated `pytest` test suite (49 tests covering auth/isolation, display API & scheduling, HDMI-CEC schedules/pauses, models/migrations, and admin routes). Run with `pytest -v` (or `.venv/Scripts/python.exe -m pytest -v`).

### Key Components

1. **Multi-Display & Multi-Zone Display View** (`/display/<slug>`):
   - Supports 7 `LAYOUT_PRESETS` (`fullscreen`, `split-h`, `split-v`, `sidebar-r`, `sidebar-b`, `thirds-h`, `quad`).
   - Each zone runs a `SlideEngine` polling `/api/display/<slug>/zone/<zone_index>/current` every 10 seconds.
   - Automatically detects weekday transitions (00:00), content updates, layout changes, and app deploys (`APP_VERSION`).
   - When `layout_preset == 'fullscreen'`, `zone_api(..., 0)` delegates directly to `display_api(slug)`.

2. **Multi-User Roles & Permissions**:
   - **Administrator** (`config.json` credentials, `db_id = 0`, `is_admin = True`):
     - Full access to display settings, layout presets, global cleanup settings, user management, weekday schedules, and all media/playlists.
     - Opens `/admin` directly in today's scheduled user's playlist view (`default_today_user_id` of the first display) when no explicit `?view_user=` parameter is provided; can switch between `?view_user=0` (Admin) and any user via the toolbar dropdown, quick-switch buttons (`🛡 Admin-Playlist bearbeiten` / `📅 Zu Heute (...)`), or direct links inside locked admin zones.
   - **Standard Users** (`users` table, `role = 'user'`, `db_id > 0`):
     - Isolated media library (`media_items.user_id = current_user.db_id`) plus read-only access to shared **`Alle`** media (`media_items.user_id = -1`), which can be previewed, downloaded, and added to permitted playlists, while rename/edit/protect/delete remain admin-only.
     - Can only view and edit playlists for zones explicitly permitted in `user_zone_permissions`.
     - Cannot access display settings, layouts, schedules, global settings, or other users' media (`@admin_required` protects admin-only routes; `_can_access_media` and `_resolve_playlist_user_id` enforce ownership and zone permissions).

3. **Weekday Scheduling & Fallback**:
   - `display_schedules` maps `(display_id, weekday 0..6)` to a `user_id` (`0` = Administrator, `> 0` = user).
   - `_effective_user_for_zone(display_id, zone_index)` checks today's scheduled user and whether that user has permission for `zone_index`.
   - Unpermitted zones and empty user playlists automatically fall back to the Administrator's playlist (`user_id = 0`) or default content (`get_newest_media(user_id=0)`).

4. **Admin UI Design (`templates/admin.html`)**:
   - Header includes a Light / Dark / System theme toggle (`localStorage` key `infoboard_theme`, flash-free early init in `<head>`, live `prefers-color-scheme` listener, full `html[data-theme="dark"]` styling across all tabs including user management).
   - Single-open accordion drawers per display card (`⚙ Einstellungen ▾`, `⊞ Layout ▾`, `📅 Anzeigeplan ▾`, `⚡ Ein- und Ausschaltzeiten ▾`) with open drawer state persisted in `sessionStorage` (`openDisplayDrawers`), plus collapsible creation forms (`+ Neues Display`, `+ Neuer Benutzer`).
   - Each display renders as two visually separated cards inside `.display-group`: an upper `.display-info-card` (header + accordion drawers) and a lower `.display-playlist-card` (playlist context header, zone panels, optional ticker).
   - Display card header shows the enlarged display name (`20 px`), a live in-memory client heartbeat pill (`● Online` / `● Seit X Min. offline` / `● Nicht verbunden`, updated every 15 s via `/api/displays/heartbeat`, excluding preview requests), live CEC power status pill, context-sensitive power toggle button (`⏻ Ausschalten` / `⏻ Einschalten` with confirmation dialog, hidden when status is unknown/transitioning), `↻ Status prüfen` button, and a `📺 Live-Anzeige ↗` button (opening `/display/<slug>`) in the title row, with upcoming power events (and optional `⏸ Pausiert: ...` / `⏸ Pause geplant: ...` badge when a pause range is active or scheduled) underneath, two grouped metadata lines (line 1: resolution + layout label; line 2 for admins: HDMI port + burn-in status), and on the right a `240×136 px` day-preview block with the next scheduled date caption above (`Vorschau für <Wochentag>, den <TT.MM.JJJJ>`), clickable `📅 Wochenvorschau öffnen ↗` link below, grayscale/dimmed admin content (for locked zones and empty permitted user zones) with an `Admin` badge, and a clickable `+ Bestückbar` button on empty permitted user zones that scrolls to, blinks, and focuses the matching `.zone-panel` add button. Clicking the preview (or the week-preview link in the *Anzeigeplan* drawer) opens `/display/<slug>?preview_weekday=<0..6>` (or `?preview_user=<uid>` fallback) with a draggable, width-locked interactive 7-day preview banner (`◀ Mo..So ▶` + `←`/`→` keyboard navigation), weekday/user/power-time status, and a dark standby overlay on days without scheduled power-on.
   - The *Ein- und Ausschaltzeiten* drawer uses a 2-column top bar (HDMI port + manual test on the left; **Von–Bis** holiday/closure pause `power_schedule_paused_from`/`power_schedule_paused_until` on the right) above a 7-row weekly schedule with per-day active toggles, live durations, and quick-fill actions (`Mo–Fr 07:00–18:00`, `Mo → Di–Fr`, `Mo → Alle`, `Alle leeren`). When CEC is set to *Deaktiviert*, all other controls in the drawer are grayed out (`.is-cec-disabled`) while preserving form values on save.
   - The `+ Neues Display` button sits once in the top `Displays` section header and toggles `#new-display-form` directly underneath.
   - Display configuration is split cleanly across two drawers: **`⚙ Einstellungen`** (*Allgemein & Hardware* with resolution presets, `cycle_interval` synced to all zones, and burn-in config; *Kiosk-URL & Wartung* with copyable URL, PDF re-render, on-demand `Screen-Wash testen`, and delete) and **`⊞ Layout`** (*Zonen-Aufteilung* with 7-column visual preset grid; *Darstellung, Kopfzeile & Ticker* with background/progress and 2-column header/logo + ticker cards), using `settings_section` (`general` / `appearance` / `all`) in `update_display_settings`.
   - At the top of `.display-playlist-card` sits a color-coded playlist context header (`.display-card-status`, indigo for Admin, amber for user view) containing the `Angezeigte Playlist:` selector dropdown, an interactive `Aktiv: Mo · Di · Mi · Do · Fr · Sa · So` weekday strip, and (when an admin is not viewing today's scheduled playlist) a right-aligned `zur heutigen Playlist wechseln →` quick link. Each `.zone-panel-header` also displays a compact color-coded owner pill for admins when users exist.
   - Playlists are rendered as compact `.zone-panel` cards with mini layout schematics, live item/duration summaries, a fixed header add button toggling dynamically between `+ ersten Inhalt hinzufügen` and `+ weiteren Inhalt hinzufügen`, mini row thumbnails (`44×28 px`), right-aligned `[Dauer | s]` groups + optional PDF spread selectors + `👁`/`✕` actions, and an inline `Jetzt einen Inhalt hinzufügen →` link on empty user fallback panels. Clicking add opens the central `#playlist-picker-modal` with live search, type filter chips, `Medienbibliothek von <Nutzername>` heading + live count, thumbnails, `✓ In dieser Playlist` tags, and 1-click AJAX adding.
   - The `Medienbibliothek` / `Meine Medienbibliothek` tab visually separates a tabbed upload card (`Inhalte zur Medienbibliothek von <Nutzername> hinzufügen`) from a framed `.media-library-card` (debounced auto-search without a redundant Filter button, owner/type/protection filters including `Alle (geteilt)`, `● Aktiv` playlist-usage badges, inline rename `✎`, inline admin owner reassignment via clickable badge without layout shift, German date & KB/MB formatting, aligned outline actions `👁`, SVG download, `🔒/🔓`, `Löschen`) with an admin-only collapsible `⚙ Einstellungen ▾` drawer (`#media-settings-drawer`, matching the Logs tab) for *Automatische Bereinigung* and manual cleanup.
   - Dedicated `Benutzer` tab (admin-only) to manage user labels, usernames, passwords, per-display zone checkboxes, and weekday assignments.
   - Dedicated `Logs` tab (admin-only) showing an activity audit log across authentication, displays, playlists, media, users, HDMI-CEC, and system actions with configurable retention period (`log_retention_days`, default 30 days) and SD-card-friendly buffered polling batch writes (`ActivityLogWriter`, `log_flush_interval_sec`, default 60 s, `atexit` flush, plus immediate RAM+DB merged viewing and manual flush/clear controls).

5. **PDF Rendering**:
   - PDFs are pre-rendered in a background thread (`_render_pdf_background`) using `pdftoppm` and Pillow (`_render_pdf_spreads` for `paired`/`book` spreads).
   - Output images are stored in `renders/<display_id>/` and tracked via `/api/render-jobs` (filtered by owner for non-admin users).

### Database Schema (`models.py`)

- `displays`: `id`, `name`, `slug`, `width`, `height`, `selected_media_id`, `cycle_interval`, `background_color`, `progress_indicator`, `video_fit`, `ambient_bg`, `layout_preset`, `cec_device`, `power_schedule_paused_from`, `power_schedule_paused_until`, `burn_in_mode`, `burn_in_interval`, `header_enabled`, `header_title`, `header_show_clock`, `header_logo`, `ticker_enabled`, `ticker_speed`
- `display_tickers`: `display_id`, `user_id` (`0` = Admin), `text`, `updated_at`
- `zones`: `id`, `display_id`, `zone_index`, `selected_media_id`, `cycle_interval`
- `media_items`: `id`, `content_type`, `filename`, `original_name`, `url`, `upload_date`, `file_size`, `scale_to_fit`, `user_id` (`-1` = Alle/shared, `0` = Admin, `> 0` = user), `protected` (`0`/`1`)
- `gallery_images`: `id`, `media_id`, `filename`, `original_name`, `file_size`, `position`
- `pdf_renders` & `pdf_spread_renders`: pre-rendered page PNG references per `media_id` and `display_id`
- `playlist_items`: `id`, `display_id`, `media_id`, `duration`, `position`, `spread_mode`, `user_id`
- `zone_playlist_items`: `id`, `zone_id`, `media_id`, `duration`, `position`, `spread_mode`, `user_id`
- `users`: `id`, `username`, `password_hash`, `display_name`, `role`, `created_at`
- `display_schedules`: `id`, `display_id`, `weekday` (`0`–`6`), `user_id` (`0` = Admin)
- `display_power_schedules`: `id`, `display_id`, `weekday` (`0`–`6`), `power_on_time`, `power_off_time`
- `user_zone_permissions`: `id`, `user_id`, `display_id`, `zone_index`
- `settings`: global key/value settings (`auto_cleanup_enabled`, `auto_cleanup_days`, `log_retention_days`, `log_flush_interval_sec`)
- `activity_logs`: `id`, `created_at`, `category`, `action`, `actor`, `actor_user_id`, `target`, `details`, `ip`, `level`

## Important Patterns

### Database Access

Always use the context manager from `models.py`:

```python
from models import get_db

with get_db() as conn:
    result = conn.execute('SELECT * FROM displays').fetchall()
    # conn.commit() called automatically on success
    # conn.rollback() called on exception
```

### Permission & Isolation Enforcement

- Admin-only routes must use `@admin_required`.
- Media mutations must check `_can_access_media(media)`.
- Playlist mutations must resolve the effective `user_id` via `_resolve_playlist_user_id(display_id, zone_index)` and scope SQL queries by `user_id`.

## Routes Overview

**Public / Display Routes**:
- `GET /` & `GET /display`: Redirect to first display (`/display/<slug>`)
- `GET /display/<slug>`: Fullscreen kiosk view (also supports authenticated `?preview_weekday=0..6` interactive 7-day preview and `?preview_user=<uid>` fallback)
- `GET /api/display/<slug>` & `GET /api/display/<slug>/zone/<int:zone_index>/current`: JSON APIs for display/zone content (respecting weekday schedule & zone permissions, or authenticated `?preview_weekday=` / `?preview_user=` override; returns `200 OK` with `mode: 'empty'` and all `common` display settings when no content is configured, and records live kiosk heartbeats when not in preview mode)
- `GET /api/current-pdf`: Legacy display API proxy
- `GET /uploads/<filename>` & `GET /renders/<int:display_id>/<filename>`: Serve media and rendered PDF pages
- `GET /proxy?url=...`: Website proxy for whitelisted `url`-type media items
- `GET|POST /login`: Authentication for Admin and DB users

**Authenticated Routes** (Users & Admin, scoped by ownership & zone permissions):
- `GET /admin`: Management UI (role-filtered)
- `GET /logout`: Logout
- `GET /api/render-jobs`, `GET /api/displays/power-status`, `GET /api/displays/heartbeat`, `GET /api/media/<id>/preview`
- `POST /admin/upload`, `POST /admin/url`, `POST /admin/gallery/create`
- `POST /admin/gallery/<id>/upload`, `.../image/<id>/remove`, `.../image/reorder`
- `POST /admin/media/<id>/url-options`, `.../youtube-options`, `.../protect`, `POST /admin/rename/<id>`, `POST /admin/delete/<id>`
- `POST /admin/display/<id>/playlist/*` and `POST /admin/zone/<id>/playlist/*`

**Admin-Only Routes** (`@admin_required`):
- `POST /admin/display/create`, `.../settings`, `.../delete`, `.../layout`, `.../regenerate`, `.../schedule`, `.../power-schedule`, `.../power-action`, `.../screen-wash`
- `POST /admin/users/create`, `.../update`, `.../delete`, `.../access`
- `POST /admin/settings`, `POST /admin/cleanup`
- `GET /api/admin/logs`, `POST /admin/logs/settings`, `POST /admin/logs/flush`, `POST /admin/logs/clear`

## Workflow
workflow_initialized = true
