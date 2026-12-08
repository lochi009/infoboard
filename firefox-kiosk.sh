#!/bin/bash
# Infoboard Firefox Kiosk Launcher
# - Prevents duplicate instances via flock
# - Waits for the local Infoboard server before opening Firefox
# - Uses an SD-card-friendly RAM profile (/dev/shm) with disk cache & session restore disabled
# - Supports scheduled & manual Firefox restarts configured in Infoboard Display Settings
# - Uses exponential backoff on crash instead of tight restart loops

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Resolve default URL from config.json (fallback: port 8080)
DEFAULT_PORT=8080
if [ -f "$SCRIPT_DIR/config.json" ] && command -v python3 >/dev/null 2>&1; then
    PARSED_PORT=$(python3 -c "import json, sys; print(json.load(open(sys.argv[1])).get('port', 8080))" "$SCRIPT_DIR/config.json" 2>/dev/null)
    if [[ "$PARSED_PORT" =~ ^[0-9]+$ ]]; then
        DEFAULT_PORT="$PARSED_PORT"
    fi
fi

KIOSK_URL="${1:-http://localhost:${DEFAULT_PORT}/display}"

# Derive kiosk config API URL from KIOSK_URL
#   http://host:8080/display         -> http://host:8080/api/kiosk
#   http://host:8080/display/<slug>  -> http://host:8080/api/display/<slug>/kiosk
KIOSK_API_URL=""
if command -v python3 >/dev/null 2>&1; then
    KIOSK_API_URL=$(python3 - "$KIOSK_URL" << 'PYEOF' 2>/dev/null
import sys
from urllib.parse import urlsplit

parts = urlsplit(sys.argv[1])
if parts.scheme and parts.netloc:
    base = f"{parts.scheme}://{parts.netloc}"
    segs = [s for s in parts.path.split("/") if s]
    if len(segs) >= 2 and segs[0] == "display":
        print(f"{base}/api/display/{segs[1]}/kiosk")
    else:
        print(f"{base}/api/kiosk")
PYEOF
)
fi

# Prevent multiple kiosk instances (e.g., if multiple autostart mechanisms trigger)
LOCK_FILE="/tmp/infoboard-kiosk.lock"
if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
        echo "[infoboard-kiosk] Another instance is already running." >&2
        exit 0
    fi
fi

# Wait until Infoboard server responds (max 60 seconds)
WAIT_MAX=60
WAIT_COUNT=0
echo "[infoboard-kiosk] Waiting for $KIOSK_URL ..."
while [ "$WAIT_COUNT" -lt "$WAIT_MAX" ]; do
    if command -v curl >/dev/null 2>&1; then
        if curl -s -o /dev/null --max-time 2 "$KIOSK_URL"; then
            echo "[infoboard-kiosk] Server is reachable."
            break
        fi
    elif command -v python3 >/dev/null 2>&1; then
        if python3 -c "import urllib.request, sys; urllib.request.urlopen(sys.argv[1], timeout=2)" "$KIOSK_URL" >/dev/null 2>&1; then
            echo "[infoboard-kiosk] Server is reachable."
            break
        fi
    else
        break
    fi
    sleep 1
    WAIT_COUNT=$((WAIT_COUNT + 1))
done

# Use RAM-backed tmpfs (/dev/shm) for Firefox profile & cache to avoid SD card wear
if [ -d /dev/shm ] && [ -w /dev/shm ]; then
    RAM_BASE="/dev/shm/infoboard-firefox-$(id -u)"
else
    RAM_BASE="/tmp/infoboard-firefox-$(id -u)"
fi
PROFILE_DIR="$RAM_BASE/profile"
CACHE_DIR="$RAM_BASE/cache"
FIREFOX_PID=""

stop_firefox() {
    local pid="$1"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        pkill -TERM -P "$pid" 2>/dev/null || true
        kill -TERM "$pid" 2>/dev/null || true
    fi
    pkill -TERM -f "$PROFILE_DIR" 2>/dev/null || true

    local waited=0
    while [ "$waited" -lt 10 ]; do
        local alive=0
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            alive=1
        elif pgrep -f "$PROFILE_DIR" >/dev/null 2>&1; then
            alive=1
        fi
        if [ "$alive" -eq 0 ]; then
            return 0
        fi
        sleep 1
        waited=$((waited + 1))
    done

    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        pkill -KILL -P "$pid" 2>/dev/null || true
        kill -KILL "$pid" 2>/dev/null || true
    fi
    pkill -KILL -f "$PROFILE_DIR" 2>/dev/null || true
}

cleanup() {
    if [ -n "$FIREFOX_PID" ]; then
        stop_firefox "$FIREFOX_PID"
    fi
    rm -rf "$RAM_BASE"
}
trap cleanup EXIT INT TERM

prepare_profile() {
    rm -rf "$PROFILE_DIR" "$CACHE_DIR"
    mkdir -p "$PROFILE_DIR" "$CACHE_DIR"
    cat > "$PROFILE_DIR/user.js" << 'EOF'
// Disable disk cache & keep cache in RAM only
user_pref("browser.cache.disk.enable", false);
user_pref("browser.cache.disk.capacity", 0);
user_pref("browser.cache.disk_cache_ssl", false);
user_pref("browser.cache.offline.enable", false);
user_pref("browser.cache.memory.enable", true);

// Disable session restore writes (normally writes recovery.jsonlz4 every 15s)
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.sessionstore.interval", 86400000);
user_pref("browser.sessionstore.max_tabs_undo", 0);
user_pref("browser.sessionstore.max_windows_undo", 0);

// Disable first-run prompts, default browser check, telemetry & safebrowsing writes
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("browser.rights.3.shown", true);
user_pref("datareporting.healthreport.uploadEnabled", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("toolkit.telemetry.unified", false);
user_pref("browser.safebrowsing.malware.enabled", false);
user_pref("browser.safebrowsing.phishing.enabled", false);
user_pref("browser.safebrowsing.downloads.enabled", false);

// Allow media autoplay (videos / YouTube in signage playlists)
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
EOF
}

# Hide system mouse cursor (Wayland/labwc via wtype + HideCursor keybind, X11 via unclutter)
hide_cursor() {
    if [ -n "$WAYLAND_DISPLAY" ] && command -v wtype >/dev/null 2>&1; then
        (sleep 3; wtype -M alt -M logo h -m alt -m logo >/dev/null 2>&1 || true) &
    elif [ -z "$WAYLAND_DISPLAY" ] && [ -n "$DISPLAY" ] && command -v unclutter >/dev/null 2>&1; then
        if ! pgrep -x unclutter >/dev/null 2>&1; then
            unclutter -idle 0.1 -root >/dev/null 2>&1 &
        fi
    fi
}

# Fetch current manual restart trigger once on startup so old triggers are ignored
LAST_MANUAL_TRIGGER="0"
LAST_SCHEDULED_DATE=""

fetch_initial_trigger() {
    if [ -z "$KIOSK_API_URL" ] || ! command -v python3 >/dev/null 2>&1; then
        return 0
    fi
    local tok
    tok=$(python3 - "$KIOSK_API_URL" << 'PYEOF' 2>/dev/null
import json, sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        print(data.get("browser_restart_trigger", 0) or 0)
except Exception:
    pass
PYEOF
)
    if [ -n "$tok" ]; then
        LAST_MANUAL_TRIGGER="$tok"
    fi
}

# Check kiosk API to see if a manual or scheduled restart is due.
# Prints:
#   manual|<token>
#   scheduled|<server_date>|<reason>
#   interval|<reason>
# or nothing if no restart is needed.
check_restart_due() {
    local runtime="$1"
    if [ -z "$KIOSK_API_URL" ] || ! command -v python3 >/dev/null 2>&1; then
        return 0
    fi
    python3 - "$KIOSK_API_URL" "$runtime" "$LAST_MANUAL_TRIGGER" "$LAST_SCHEDULED_DATE" << 'PYEOF' 2>/dev/null
import json, sys, urllib.request

url = sys.argv[1]
runtime = int(sys.argv[2])
last_trigger = float(sys.argv[3] or 0)
last_date = sys.argv[4]

try:
    with urllib.request.urlopen(url, timeout=3) as resp:
        cfg = json.loads(resp.read().decode("utf-8"))
except Exception:
    sys.exit(0)

# 1. Manual trigger from Admin UI
trigger = float(cfg.get("browser_restart_trigger") or 0)
if trigger > last_trigger:
    print(f"manual|{trigger}")
    sys.exit(0)

mode = (cfg.get("browser_restart_mode") or "off").strip()
if mode == "off":
    sys.exit(0)

# 2. Interval-based restart (after N hours of continuous runtime)
if mode == "interval":
    hours = int(cfg.get("browser_restart_interval") or 24)
    if hours >= 1 and runtime >= hours * 3600:
        print(f"interval|Laufzeit >= {hours}h")
    sys.exit(0)

# 3. Daily or weekly restart at configured HH:MM (server local time)
if mode in ("daily", "weekly"):
    if runtime < 120:
        sys.exit(0)
    server_date = str(cfg.get("server_date") or "")
    server_hhmm = str(cfg.get("server_hhmm") or "")
    server_wd = int(cfg.get("server_weekday", -1))
    target_hhmm = str(cfg.get("browser_restart_time") or "04:00")
    target_wd = int(cfg.get("browser_restart_weekday", 6))

    if not server_date or server_date == last_date:
        sys.exit(0)
    if mode == "weekly" and server_wd != target_wd:
        sys.exit(0)

    try:
        sh, sm = (int(x) for x in server_hhmm.split(":"))
        th, tm = (int(x) for x in target_hhmm.split(":"))
    except Exception:
        sys.exit(0)

    diff = (sh * 60 + sm) - (th * 60 + tm)
    if 0 <= diff <= 2:
        print(f"scheduled|{server_date}|{mode} {target_hhmm}")
PYEOF
}

# Detect Firefox binary (firefox or firefox-esr on Raspberry Pi OS)
FIREFOX_BIN=""
for candidate in /usr/bin/firefox /usr/bin/firefox-esr "$(command -v firefox 2>/dev/null)" "$(command -v firefox-esr 2>/dev/null)"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
        FIREFOX_BIN="$candidate"
        break
    fi
done

if [ -z "$FIREFOX_BIN" ]; then
    echo "[infoboard-kiosk] Error: Firefox not found (checked firefox and firefox-esr)." >&2
    exit 1
fi

fetch_initial_trigger

# Launch loop with scheduled/manual restart watchdog & exponential backoff on rapid crashes
BACKOFF=2
MAX_BACKOFF=30
POLL_INTERVAL=30
CHECK_STEP=5

while true; do
    prepare_profile
    START_TS=$(date +%s)
    PLANNED_RESTART=0

    XDG_CACHE_HOME="$CACHE_DIR" "$FIREFOX_BIN" \
        --no-remote \
        --profile "$PROFILE_DIR" \
        --kiosk "$KIOSK_URL" &
    FIREFOX_PID=$!
    hide_cursor

    POLL_ELAPSED=0
    while kill -0 "$FIREFOX_PID" 2>/dev/null; do
        sleep "$CHECK_STEP"
        POLL_ELAPSED=$((POLL_ELAPSED + CHECK_STEP))
        if [ "$POLL_ELAPSED" -ge "$POLL_INTERVAL" ]; then
            POLL_ELAPSED=0
            RUNTIME=$(( $(date +%s) - START_TS ))
            ACTION=$(check_restart_due "$RUNTIME")
            if [ -n "$ACTION" ]; then
                ACTION_TYPE="${ACTION%%|*}"
                ACTION_REST="${ACTION#*|}"
                case "$ACTION_TYPE" in
                    manual)
                        LAST_MANUAL_TRIGGER="$ACTION_REST"
                        echo "[infoboard-kiosk] Manual restart requested. Restarting Firefox cleanly..." >&2
                        ;;
                    scheduled)
                        LAST_SCHEDULED_DATE="${ACTION_REST%%|*}"
                        REASON="${ACTION_REST#*|}"
                        echo "[infoboard-kiosk] Scheduled restart ($REASON). Restarting Firefox cleanly..." >&2
                        ;;
                    interval)
                        echo "[infoboard-kiosk] Interval restart ($ACTION_REST). Restarting Firefox cleanly..." >&2
                        ;;
                esac
                PLANNED_RESTART=1
                stop_firefox "$FIREFOX_PID"
                break
            fi
        fi
    done

    wait "$FIREFOX_PID"
    EXIT_CODE=$?
    FIREFOX_PID=""

    if [ "$PLANNED_RESTART" -eq 1 ]; then
        BACKOFF=2
        sleep 1
        continue
    fi

    if [ "$EXIT_CODE" -eq 0 ]; then
        break
    fi

    RUNTIME=$(( $(date +%s) - START_TS ))
    if [ "$RUNTIME" -ge 60 ]; then
        BACKOFF=2
    fi

    echo "[infoboard-kiosk] Firefox exited with code $EXIT_CODE after ${RUNTIME}s. Restarting in ${BACKOFF}s..." >&2
    sleep "$BACKOFF"
    BACKOFF=$(( BACKOFF * 2 ))
    if [ "$BACKOFF" -gt "$MAX_BACKOFF" ]; then
        BACKOFF=$MAX_BACKOFF
    fi
done
