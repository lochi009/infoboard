#!/bin/bash
# Infoboard Firefox Kiosk Launcher
# - Prevents duplicate instances via flock
# - Waits for the local Infoboard server before opening Firefox
# - Uses an SD-card-friendly RAM profile (/dev/shm) with disk cache & session restore disabled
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

cleanup() {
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

# Launch loop with exponential backoff on rapid crashes
BACKOFF=2
MAX_BACKOFF=30

while true; do
    prepare_profile
    START_TS=$(date +%s)

    XDG_CACHE_HOME="$CACHE_DIR" "$FIREFOX_BIN" \
        --no-remote \
        --profile "$PROFILE_DIR" \
        --kiosk "$KIOSK_URL"
    EXIT_CODE=$?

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
