# Infoboard Deployment Guide

This guide covers deploying and updating Infoboard on Linux machines using Git.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Initial Deployment](#initial-deployment)
- [Updating an Existing Installation](#updating-an-existing-installation)
- [Manual Deployment](#manual-deployment)
- [Rollback Procedure](#rollback-procedure)
- [Service Management](#service-management)
- [Firefox Kiosk Autostart (Raspberry Pi)](#firefox-kiosk-autostart-raspberry-pi)
- [Troubleshooting](#troubleshooting)

---

## Prerequisites

Before deploying Infoboard, ensure the target machine has:

- **Linux Operating System** (tested on Ubuntu, Debian, CachyOS)
- **Python 3.7+** and pip
- **Git** (for cloning and updates)
- **systemd** (optional, for running as a service)
- **sudo access** (if using systemd)

### Installing Prerequisites

**Debian/Ubuntu/Raspberry Pi OS:**
```bash
sudo apt update
sudo apt install python3 python3-pip git poppler-utils v4l-utils
```

**Arch/CachyOS:**
```bash
sudo pacman -S python python-pip git poppler v4l-utils
```

**RHEL/Fedora:**
```bash
sudo dnf install python3 python3-pip git poppler-utils v4l-utils
```

### HDMI-CEC Display Power Control (Optional)

Infoboard can automatically turn connected displays on/off on a daily schedule and query their live power status via `cec-ctl` from the **`v4l-utils`** package:

- Each display can be assigned a Raspberry Pi HDMI CEC adapter (`/dev/cec0` for HDMI-0, `/dev/cec1` for HDMI-1) in the admin panel under **⚡ Strom / CEC**.
- Access to `/dev/cec*` requires membership in the `video` group. `deploy.sh` and `infoboard.service` automatically add `SupplementaryGroups=video` under `[Service]`.
- On existing installations, ensure `SupplementaryGroups=video` is present in `/etc/systemd/system/infoboard.service` and run `sudo systemctl daemon-reload && sudo systemctl restart infoboard`.

### Font Rendering (Recommended)

Infoboard pre-renders PDFs with `pdftoppm` (poppler), which substitutes a local font for any font not embedded in the PDF. Many Office-generated PDFs don't embed common fonts like Arial, Times New Roman, or Calibri, so without the real (or metric-compatible) fonts installed, poppler falls back to a generic substitute (e.g. DejaVu Sans) that can look visibly different from how the PDF renders elsewhere (e.g. a browser's pdf.js viewer on Windows, which has the real fonts).

Install the real Microsoft core fonts plus metric-compatible clones for Calibri/Cambria (not covered by mscorefonts):

**Debian/Ubuntu** (`ttf-mscorefonts-installer` is in `contrib`/`multiverse`):
```bash
sudo apt install ttf-mscorefonts-installer fonts-crosextra-carlito fonts-crosextra-caladea
fc-cache -f -v
```

`fonts-crosextra-carlito`/`fonts-crosextra-caladea` are open metric-compatible clones of Calibri/Cambria — Debian/Ubuntu's fontconfig auto-substitutes Calibri → Carlito and Cambria → Caladea once installed, no extra config needed. Other Office fonts (Segoe UI, Corbel, Candara, Constantia) have no packaged open equivalent — if one of those shows up non-embedded, the source document needs the font embedded at export time instead.

After installing, re-render any already-uploaded PDFs (re-upload or trigger a re-render) for the fix to take effect.

---

## Initial Deployment

### Automated Deployment (Recommended)

The `deploy.sh` script automates the entire setup process.

**Steps:**

1. **Clone the repository:**
   ```bash
   git clone https://github.com/lochi009/infoboard.git
   cd infoboard
   ```

2. **Run the deployment script:**
   ```bash
   ./deploy.sh
   ```

3. **Follow the interactive prompts:**
   - Choose whether to use a virtual environment (recommended: Yes)
   - Enter admin username (default: admin)
   - Enter and confirm admin password
   - Enter server port (default: 8080)
   - Choose whether to set up systemd service

**What the script does:**
- ✅ Checks Python 3 and pip installation
- ✅ Checks recommended fonts (offers optional installation), installs Firefox (`firefox` / `firefox-esr`) if missing, and offers to install `v4l-utils` (HDMI-CEC)
- ✅ Creates virtual environment (optional)
- ✅ Installs Python dependencies
- ✅ Creates `uploads/` directory
- ✅ Generates password hash securely
- ✅ Creates `config.json` from template
- ✅ Generates and installs systemd service (optional)
- ✅ Starts the service (optional)

**Example output:**
```
========================================
Infoboard Deployment Script
========================================

[1/7] Checking Python 3...
✓ Found: Python 3.11.5

[2/7] Checking pip...
✓ pip is installed

[3/7] Virtual Environment Setup
Use venv? [Y/n]: y
✓ Virtual environment created
✓ Virtual environment activated

[4/7] Installing Python dependencies...
✓ Dependencies installed

[5/7] Creating uploads directory...
✓ Uploads directory created

[6/7] Configuration Setup
Admin username [admin]: admin
Generating password hash...
Enter password: ********
Confirm password: ********
✓ Configuration file created

[7/7] Systemd Service Setup
Setup systemd service? [y/N]: y
✓ Service enabled
✓ Service started

========================================
Deployment Complete!
========================================
```

---

## Updating an Existing Installation

### Automated Updates (Recommended)

The `update.sh` script safely updates your installation from GitHub.

**Steps:**

1. **Navigate to your installation:**
   ```bash
   cd /path/to/infoboard
   ```

2. **Run the update script:**
   ```bash
   ./update.sh
   ```

3. **Review changes and confirm:**
   - The script shows recent commits
   - Automatically creates a backup tag
   - Stops the service (if running)
   - Pulls latest code
   - Updates dependencies (if changed)
   - Restarts the service

**What the script does:**
- ✅ Creates automatic backup tag before updating
- ✅ Shows preview of changes
- ✅ Stops systemd service gracefully
- ✅ Pulls latest code from GitHub
- ✅ Updates dependencies only if `requirements.txt` changed
- ✅ Alerts if `config.json.example` changed (new options available)
- ✅ Restarts service and verifies it started successfully
- ✅ Provides rollback instructions if update fails

**Example output:**
```
========================================
Infoboard Update Script
========================================

[1/6] Creating backup tag...
✓ Backup tag created: backup-20260108-143022
  (To rollback: git reset --hard backup-20260108-143022)

[2/6] Fetching updates from GitHub...
✓ Fetch complete

Updates available: 3 commit(s)

Recent changes:
a1b2c3d Fix PDF rotation issue
e4f5g6h Add configuration option for cache
h7i8j9k Update README with new features

Continue with update? [Y/n]: y

[3/6] Stopping service...
✓ Service stopped

[4/6] Pulling updates...
✓ Code updated

[5/6] Checking dependencies...
✓ No dependency changes

[6/6] Starting service...
✓ Service started successfully

========================================
Update Complete!
========================================
```

### Manual Update Process

If you prefer manual control:

1. **Stop the service:**
   ```bash
   sudo systemctl stop infoboard
   ```

2. **Create backup:**
   ```bash
   git tag backup-$(date +%Y%m%d-%H%M%S)
   ```

3. **Pull updates:**
   ```bash
   git pull origin main
   ```

4. **Update dependencies (if needed):**
   ```bash
   # If using venv:
   source venv/bin/activate
   pip install -r requirements.txt --upgrade
   ```

5. **Check for config changes:**
   ```bash
   git diff HEAD@{1} HEAD -- config.json.example
   ```

6. **Restart service:**
   ```bash
   sudo systemctl start infoboard
   sudo systemctl status infoboard
   ```

---

## Manual Deployment

If you prefer to deploy manually without the `deploy.sh` script:

### 1. Clone Repository

```bash
git clone https://github.com/lochi009/infoboard.git
cd infoboard
```

### 2. Create Virtual Environment (Recommended)

```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Create Configuration

```bash
# Copy example config
cp config.json.example config.json

# Generate password hash
python3 generate_password_hash.py

# Edit config.json and paste the hash
nano config.json
```

Update `config.json`:
- Replace `admin_password_hash` with generated hash
- Change `secret_key` to a random string
- Adjust `port` if needed

### 5. Create Uploads Directory

```bash
mkdir uploads
```

### 6. Test Run

```bash
python3 app.py
```

Visit `http://localhost:8080` to verify it works.

### 7. Set Up Systemd Service (Optional)

```bash
# Edit service file with your paths
nano infoboard.service

# Copy to systemd
sudo cp infoboard.service /etc/systemd/system/

# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable infoboard
sudo systemctl start infoboard

# Check status
sudo systemctl status infoboard
```

---

## Rollback Procedure

If an update causes issues, you can easily rollback:

### Using Backup Tags

The `update.sh` script automatically creates backup tags before each update.

**List available backups:**
```bash
git tag | grep backup
```

**Rollback to a specific backup:**
```bash
# Stop service
sudo systemctl stop infoboard

# Reset to backup
git reset --hard backup-20260108-143022

# Restart service
sudo systemctl start infoboard
```

### Manual Rollback

If you didn't use `update.sh`:

```bash
# View recent commits
git log --oneline -10

# Reset to specific commit
sudo systemctl stop infoboard
git reset --hard <commit-hash>
sudo systemctl start infoboard
```

---

## Service Management

### Systemd Commands

**Check service status:**
```bash
sudo systemctl status infoboard
```

**Start service:**
```bash
sudo systemctl start infoboard
```

**Stop service:**
```bash
sudo systemctl stop infoboard
```

**Restart service:**
```bash
sudo systemctl restart infoboard
```

**Enable auto-start on boot:**
```bash
sudo systemctl enable infoboard
```

**Disable auto-start:**
```bash
sudo systemctl disable infoboard
```

### Viewing Logs

**Real-time logs:**
```bash
sudo journalctl -u infoboard -f
```

**Last 50 lines:**
```bash
sudo journalctl -u infoboard -n 50
```

**All logs:**
```bash
sudo journalctl -u infoboard
```

**Logs since boot:**
```bash
sudo journalctl -u infoboard -b
```

---

## Firefox Kiosk Autostart (Raspberry Pi)

To launch Firefox automatically in fullscreen kiosk mode after every Raspberry Pi reboot (without running `firefox-kiosk.sh` manually), use the universal setup script:

```bash
cd /path/to/infoboard
bash setup-kiosk-autostart.sh
```

**What it configures:**
- Automatically detects and configures the desktop autostart for **X11 / LXDE / Openbox** (`~/.config/autostart/infoboard-kiosk.desktop`), **Wayland / labwc** (`~/.config/labwc/autostart`), and **Wayland / wayfire** (`~/.config/wayfire.ini`).
- Makes `firefox-kiosk.sh` executable.
- `firefox-kiosk.sh` automatically:
  - reads the configured port from `config.json` (default `8080`),
  - prevents duplicate browser instances via `flock`,
  - waits up to 60 seconds until the local Infoboard server is reachable,
  - runs Firefox with an **SD-card-friendly RAM profile** under `/dev/shm` (disk cache, session restore, and telemetry disabled; media autoplay enabled),
  - restarts Firefox with exponential backoff (`2 s → 30 s`) if it crashes.

**Prerequisite – Enable Desktop Auto-Login:**
```bash
sudo raspi-config
# System Options → Boot / Auto Login → Desktop Autologin
```

**Open a specific display slug (optional):**
```bash
bash setup-kiosk-autostart.sh --url http://localhost:8080/display/mein-display
```

**Disable / remove kiosk autostart:**
```bash
bash setup-kiosk-autostart.sh --uninstall
```

---

## Troubleshooting

### Update Script Issues

**Issue: "Not a git repository"**
```
Solution: You must clone the repository using git, not download as ZIP
```

**Issue: "config.json not found"**
```
Solution: Run deploy.sh first for initial setup
```

**Issue: Service fails to start after update**
```
1. Check logs: sudo journalctl -u infoboard -n 50
2. Rollback: git reset --hard <backup-tag>
3. Restart: sudo systemctl restart infoboard
```

### Deployment Issues

**Issue: Python 3 not found**
```bash
# Debian/Ubuntu
sudo apt install python3 python3-pip

# Arch
sudo pacman -S python python-pip
```

**Issue: Permission denied when accessing /etc/systemd**
```
Solution: You need sudo access to install systemd services
Alternative: Run the app manually without systemd
```

**Issue: Port already in use**
```bash
# Check what's using the port
sudo lsof -i :8080

# Change port in config.json
nano config.json
# Change "port": 8080 to another port

# Restart service
sudo systemctl restart infoboard
```

**Issue: Can't connect to the app**
```bash
# Check if service is running
sudo systemctl status infoboard

# Check firewall (if accessing from another machine)
sudo ufw allow 8080/tcp

# Check the actual host:port from config
cat config.json | grep -E "(host|port)"
```

### Configuration Issues

**Issue: Forgot admin password**
```bash
# Generate new hash
python3 generate_password_hash.py

# Update config.json with new hash
nano config.json

# Restart service
sudo systemctl restart infoboard
```

**Issue: New config options after update**
```bash
# Compare your config with the example
diff config.json config.json.example

# Manually add any new options from example to your config
nano config.json
```

---

## File Preservation

The following files are **never overwritten** by updates (protected by `.gitignore`):

- `config.json` - Your configuration
- `infoboard.db` - Your database
- `uploads/` - Your uploaded PDFs
- `venv/` - Your virtual environment

These files persist across all updates and only you can modify them.

---

## Security Best Practices

1. **Use strong passwords** - Protect both the admin account (`config.json`) and any database user accounts with strong passwords
2. **Change the secret_key** - Never use the default from config.json.example
3. **Use HTTPS in production** - Consider using a reverse proxy (nginx, Caddy)
4. **Keep firewall enabled** - Only open necessary ports
5. **Regular updates** - Run `./update.sh` periodically to get security fixes
6. **Backup uploads/** - Consider backing up your PDF files separately

---

## Multi-Machine Deployment

To deploy on multiple machines:

1. **Clone on each machine:**
   ```bash
   git clone https://github.com/lochi009/infoboard.git
   cd infoboard
   ./deploy.sh
   ```

2. **Each machine can have different configuration:**
   - Different admin passwords
   - Different ports
   - Different PDF files

3. **Update all machines:**
   ```bash
   # On each machine:
   cd /path/to/infoboard
   ./update.sh
   ```

---

## Getting Help

- **GitHub Issues:** https://github.com/lochi009/infoboard/issues
- **Documentation:** See README.md for usage instructions
- **Logs:** Always check `sudo journalctl -u infoboard -n 50` when troubleshooting
