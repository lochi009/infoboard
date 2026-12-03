# Infoboard

Self-hosted digital signage that runs in any modern browser. No dedicated player software needed — point a browser at a URL and it displays your content. Manage multiple screens and zones from a single web-based admin panel.

## Features

- **Multiple displays** — each screen gets its own URL (`/display/<slug>`)
- **Multi-zone layouts** — split a display into up to 4 zones (7 presets), each with its own playlist
- **Playlist per display/zone** — drag-and-drop ordering, per-item duration
- **Media types**: PDF (multi-page), image, image gallery, local video, YouTube embed, website (via proxy)
- **Server-side PDF rendering** — PDFs pre-rendered to images via poppler-utils, no client-side PDF engine needed; parallel rendering across CPU cores
- **PDF spread view** — side-by-side page pairs (book/magazine layout), configurable per playlist item
- **Image galleries** — batch upload, sortable, shown as slideshow
- **Website proxy** — embeds external pages by stripping X-Frame-Options/CSP headers
- **Admin panel** — light/dark/system theme toggle; compact tabbed upload (file, gallery, website/YouTube); clearly separated media library card with active-usage badges, inline rename (`✎`), lightbox preview, download, auto-cleanup protection (`🔒`), filtering & sorting; admin login defaults directly to today's scheduled playlist with one-click switching to admin playlists; accordion display drawers (*Einstellungen* incl. copyable kiosk URL, *Anzeigeplan*, *Ein- und Ausschaltzeiten*) with visual layout selector, direct *Live-Anzeige* button, day-accurate miniature & fullscreen previews (rendering admin content dimmed/grayscale and linking empty permitted zones directly to their playlist editor), and zone playlist cards
- **Multi-user support** — create additional user accounts (`Benutzer` tab) with isolated media libraries and playlists; users only see and manage their own uploads and permitted zones
- **Weekday scheduling & zone permissions** — assign weekdays (Monday–Sunday) per display to specific users and grant per-zone checkboxes matching the active layout; unpermitted zones and empty user playlists automatically fall back to the administrator's content
- **HDMI-CEC display power scheduling** — configure daily power-on and power-off times per display via `v4l-utils` (`cec-ctl`), select the Raspberry Pi HDMI port (`/dev/cec0` / `/dev/cec1`), automatically wake & switch input after unplanned reboots, and monitor live screen status, next scheduled events, and a confirmation-guarded power toggle directly in the display header
- **Burn-in / image-retention protection** — per-display configurable client-side Pixel-Shift (±5 px every 5 minutes) and periodic fullscreen RGB/white/black Screen-Wash (~6 s every 30–180 minutes) plus an on-demand *Screen-Wash testen* trigger, applied live without reloading the kiosk browser
- **Authentication** — admin account (`config.json`) and database user accounts with bcrypt-hashed passwords
- **Auto-updating display** — polls for changes every 10 seconds; content, layout changes and new app versions are picked up without a manual refresh
- **Progress indicator** — per display: progress bar, subtle bar, countdown (default, lowest CPU use) or none

## Technology Stack

- **Backend**: Flask 3 (Python)
- **WSGI Server**: Waitress (production-ready)
- **Authentication**: Flask-Login + bcrypt
- **Database**: SQLite
- **PDF Rendering**: poppler-utils (`pdftoppm`)
- **HDMI-CEC Power Control**: v4l-utils (`cec-ctl`, optional)
- **Frontend**: Vanilla JS + [SortableJS](https://sortablejs.github.io/Sortable/) for drag-and-drop

## Quick Start

### Automated Installation (Recommended)

```bash
git clone https://github.com/patrickfiedler/infoboard.git
cd infoboard
./deploy.sh
```

The deployment script will guide you through setup interactively.

### Manual Installation

1. **Clone and install dependencies**
   ```bash
   git clone https://github.com/patrickfiedler/infoboard.git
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
| `render_workers` | `null` | Max parallel PDF render workers (null = all CPU cores) |

## Usage

After starting the server:

- **Display**: `http://localhost:8080/display/<slug>` — open fullscreen in a browser
- **Admin**: `http://localhost:8080/admin` — manage content and displays

The display polls for updates every 10 seconds. No refresh needed when you change content in the admin panel.

### Kiosk mode (Firefox)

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
- Uploaded files stored with UUID filenames (prevents path traversal)
- Session management via Flask-Login with role-based access control (`@admin_required` for system/display/user management)
- Per-user media and playlist isolation enforced on all routes and database queries

## Updating

```bash
cd /path/to/infoboard
./update.sh
```

The update script follows the target chosen during `deploy.sh` (stored in `deployment.conf`): either the latest `main`, or a pinned release tag. It creates a backup tag, pulls the code, runs database migrations, updates dependencies and restarts the service.

```bash
./update.sh --latest        # follow main
./update.sh --tag v2.2      # pin to a release tag
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for rollback instructions.

## License

MIT
