# Infoboard

Self-hosted digital signage that runs in any modern browser. No dedicated player software needed — point a browser at a URL and it displays your content. Manage multiple screens, zones, schedules, and users from a single web-based admin panel.

## Features

### Displays & Layouts
- **Multiple displays** — manage any number of screens, each with its own kiosk URL (`/display/<slug>`) and copyable link in display settings
- **Multi-zone layouts** — split a display into up to 4 zones (7 visual layout presets), each with its own independent playlist
- **Header bar & footer ticker** — optional per-display top header (graphical logo on the left, custom title + live date/time) and smooth scrolling bottom ticker with automatic contrast adaptation and admin priority over user tickers
- **Auto-updating kiosk client & clean empty state** — polls for updates every 10 seconds; content, layout, ticker, burn-in, and app version changes are picked up automatically without manual reloads, even when no media is configured yet
- **Live display heartbeat** — tracks each kiosk's 10-second poll in memory (SD-card friendly, ignoring previews) and displays a live status pill (`Online`, `Seit X Min. offline`, or `Nicht verbunden`) in the admin panel header
- **Progress indicators** — configurable per display: progress bar, subtle bar, countdown (default, lowest CPU usage), or none

### Media & Content
- **Versatile media types** — PDF (multi-page), single images, image galleries, local videos, YouTube embeds, and external websites
- **Server-side PDF rendering** — PDFs are pre-rendered to PNGs via `poppler-utils` in parallel across CPU cores, requiring no client-side PDF engine
- **PDF spread view** — side-by-side page pairs (paired/book layout), configurable per playlist item
- **Image galleries** — batch upload with drag-and-drop sorting, displayed as a slideshow
- **Website proxy** — embeds external pages by stripping `X-Frame-Options` / CSP headers and hiding cookie banners (`cookie_hide.conf`)
- **Per-zone playlists** — drag-and-drop ordering and per-item display duration

### Multi-User & Scheduling
- **Multi-user support & shared media (`Alle`)** — create user accounts with isolated media libraries and playlists so users only see and manage their own uploads and permitted zones, plus an admin-managed **`Alle`** owner category for shared media usable by every user in their playlists (read-only for standard users)
- **Weekday scheduling & zone permissions** — assign weekdays (Monday–Sunday) per display to specific users and grant zone-level checkboxes matching the active layout; unpermitted zones and empty user playlists automatically fall back to administrator content
- **Role-aware authentication** — administrator account (`config.json`) and database user accounts with bcrypt-hashed passwords

### Management Interface & Previews
- **Modern responsive UI** — light / dark / system theme toggle, collapsible display creation form, and four single-open accordion drawers (*Einstellungen*, *Layout*, *Anzeigeplan*, *Ein- und Ausschaltzeiten*) plus a quick link to jump back to today's scheduled playlist
- **Day-accurate previews** — miniature previews show the next scheduled display day, render admin content dimmed/grayscale (for locked zones and empty permitted user zones), and provide clickable quick-jump buttons on empty permitted zones that highlight and focus the matching playlist editor
- **Interactive fullscreen week preview & live view** — open the live display directly from the display header, or click the miniature preview (or the schedule drawer link) to open an access-controlled interactive 7-day preview with a draggable, width-locked banner (`◀ Mo–So ▶` / `←` `→` keys) showing each weekday's assigned user, power times, and a standby overlay for powered-off days
- **Compact playlists & content picker modal** — per-zone playlist cards with mini thumbnails, combined duration controls, and a central content picker modal with live search, type filter chips, and 1-click AJAX adding
- **Media library management** — compact tabbed upload (file, gallery, website/YouTube), debounced live search, active-usage badges, inline rename (`✎`), inline admin owner reassignment (`Admin`, `Alle`, or any user), lightbox preview, download, auto-cleanup protection (`🔒`), filtering, and sorting
- **Admin activity logs (SD-card friendly)** — dedicated admin-only `Logs` tab tracking authentication, display, playlist, media, user, HDMI-CEC, and system events with configurable retention days, category/level filtering, search, and RAM-buffered periodic batch writes to minimize SD-card wear

### Kiosk Hardware & Screen Protection
- **HDMI-CEC power scheduling & Von–Bis holiday pause** — configure daily power-on and power-off times per display via `v4l-utils` (`cec-ctl`) in a 7-row weekly schedule with active toggles, live durations, and quick-fill presets, select the Raspberry Pi HDMI port (`/dev/cec0` / `/dev/cec1`), temporarily pause automated schedules over an inclusive **Von–Bis** date range (e.g. for holidays or closures) with automatic resumption the next day, automatically wake and switch input after unplanned reboots, and monitor live screen status with a confirmation-guarded power toggle
- **Burn-in / image-retention protection** — per-display client-side pixel-shift (±5 px every 5 minutes) and periodic fullscreen RGB/white/black screen-wash (~6 s every 30–180 minutes), plus an on-demand test trigger applied live without reloading

## Technology Stack

- **Backend**: Flask 3 (Python)
- **WSGI Server**: Waitress (production-ready)
- **Authentication**: Flask-Login + bcrypt
- **Database**: SQLite
- **PDF Rendering**: `poppler-utils` (`pdftoppm`) + Pillow
- **HDMI-CEC Power Control**: `v4l-utils` (`cec-ctl`, optional)
- **Frontend**: Vanilla JS + [SortableJS](https://sortablejs.github.io/Sortable/) for drag-and-drop

## Quick Start

### Automated Installation (Recommended)

```bash
git clone https://github.com/lochi009/infoboard.git
cd infoboard
./deploy.sh
```

The deployment script will guide you through setup interactively.

### Manual Installation

1. **Clone and install dependencies**
   ```bash
   git clone https://github.com/lochi009/infoboard.git
   cd infoboard
   pip install -r requirements.txt
   ```

2. **Configure**
   ```bash
   python3 generate_password_hash.py   # generate bcrypt hash for your password
   cp config.json.example config.json
   # edit config.json with your settings
   ```

3. **Run**
   ```bash
   python3 app.py
   ```

See [DEPLOYMENT.md](DEPLOYMENT.md) for systemd service setup and update procedures.

## Requirements

- Python 3.8+
- `poppler-utils` for PDF rendering: `apt install poppler-utils`
- `v4l-utils` (optional, for HDMI-CEC display power scheduling on Raspberry Pi): `apt install v4l-utils` (service user needs membership in the `video` group, e.g. `SupplementaryGroups=video`)
- `ttf-mscorefonts-installer` recommended: `apt install ttf-mscorefonts-installer` — without it, PDFs using non-embedded Arial/Times New Roman/etc. render with a substitute font that can look visibly different from other PDF viewers
- `fonts-crosextra-carlito` and `fonts-crosextra-caladea` recommended: `apt install fonts-crosextra-carlito fonts-crosextra-caladea` — metric-compatible substitutes for non-embedded Calibri/Cambria (not covered by mscorefonts)

## Configuration

`config.json` (created from `config.json.example`):

| Key | Default | Description |
|-----|---------|-------------|
| `admin_username` | `admin` | Admin login username |
| `admin_password_hash` | — | Bcrypt hash (generate with `generate_password_hash.py`) |
| `secret_key` | — | Flask session secret — **change this!** |
| `port` | `8080` | Server port |
| `host` | `0.0.0.0` | Bind address |
| `upload_folder` | `uploads` | Media storage directory |
| `render_workers` | `null` | Max parallel PDF render workers (`null` = all CPU cores) |

## Usage

After starting the server:

- **Display**: `http://localhost:8080/display/<slug>` — open fullscreen in a browser
- **Admin**: `http://localhost:8080/admin` — manage content, users, schedules, and displays

The display polls for updates every 10 seconds. No refresh needed when you change content in the admin panel.

### Kiosk Mode (Firefox)

```bash
./firefox-kiosk.sh http://localhost:8080/display/<slug>
```

## File Structure

```
infoboard/
├── app.py                      # All routes and business logic
├── cec_control.py              # HDMI-CEC power control & scheduler (cec-ctl)
├── models.py                   # Database operations
├── migrate.py                  # Migration runner
├── config.py                   # Configuration loader
├── migrations/                 # Numbered migration scripts
├── templates/
│   ├── display.html            # Fullscreen display view
│   ├── admin.html              # Admin panel
│   └── login.html              # Login page
├── static/js/
│   └── sortable.min.js         # Drag-and-drop (SortableJS)
├── deploy.sh                   # Automated deployment
├── update.sh                   # Automated update
├── firefox-kiosk.sh            # Launch Firefox in kiosk mode
├── cookie_hide.conf            # CSS selectors to hide on proxied pages
├── config.json.example         # Config template
├── generate_password_hash.py   # Generate bcrypt password hash
└── infoboard.service           # Systemd service template
```

## Security Notes

- Admin and user passwords stored as bcrypt hashes (cost factor 12)
- File uploads restricted to allowed extensions
- Proxied websites run sandboxed (`sandbox allow-scripts`), so their scripts cannot act as the logged-in admin; sites that need cookies or browser storage may not display correctly
- Uploaded files stored with UUID filenames (prevents path traversal)
- Session management via Flask-Login with role-based access control (`@admin_required` for system/display/user management)
- Per-user media, playlist, and day-preview isolation enforced on all routes and database queries

## Updating

```bash
cd /path/to/infoboard
./update.sh
```

The update script follows the target chosen during `deploy.sh` (stored in `deployment.conf`): either the latest `main`, or a pinned release tag. It creates a backup tag, pulls the code, runs database migrations, updates dependencies, and restarts the service.

```bash
./update.sh --latest        # follow main
./update.sh --tag v2.2      # pin to a release tag
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for rollback instructions.

## License

MIT
