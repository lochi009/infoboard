#!/bin/bash
# Universal Firefox Kiosk Autostart Setup for Raspberry Pi OS
# Automatically detects and configures X11 (XDG autostart), Wayland/labwc, and Wayland/wayfire.
# Safe to run repeatedly (idempotent) and supports --uninstall.
set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIOSK_SCRIPT="$SCRIPT_DIR/firefox-kiosk.sh"

# Resolve default port from config.json (fallback: 8080)
DEFAULT_PORT=8080
if [ -f "$SCRIPT_DIR/config.json" ] && command -v python3 >/dev/null 2>&1; then
    PARSED_PORT=$(python3 -c "import json, sys; print(json.load(open(sys.argv[1])).get('port', 8080))" "$SCRIPT_DIR/config.json" 2>/dev/null || true)
    if [[ "$PARSED_PORT" =~ ^[0-9]+$ ]]; then
        DEFAULT_PORT="$PARSED_PORT"
    fi
fi

KIOSK_URL="http://localhost:${DEFAULT_PORT}/display"
UNINSTALL=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --url)
            if [[ -z "$2" || "$2" == --* ]]; then
                echo -e "${RED}--url requires a URL, e.g.: bash setup-kiosk-autostart.sh --url http://localhost:8080/display/default${NC}"
                exit 1
            fi
            KIOSK_URL="$2"
            shift 2
            ;;
        --uninstall)
            UNINSTALL=true
            shift
            ;;
        -h|--help)
            echo "Usage: $0 [--url <display-url>] [--uninstall]"
            echo ""
            echo "Options:"
            echo "  --url <URL>   Display URL to open (default: http://localhost:<port>/display)"
            echo "  --uninstall   Remove all Infoboard kiosk autostart entries"
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown argument: $1${NC}"
            echo "Usage: $0 [--url <display-url>] [--uninstall]"
            exit 1
            ;;
    esac
done

XDG_DESKTOP_FILE="$HOME/.config/autostart/infoboard-kiosk.desktop"
LABWC_AUTOSTART="$HOME/.config/labwc/autostart"
WAYFIRE_INI="$HOME/.config/wayfire.ini"

MARKER_START="# >>> infoboard-kiosk >>>"
MARKER_END="# <<< infoboard-kiosk <<<"

remove_labwc_entry() {
    if [ -f "$LABWC_AUTOSTART" ] && grep -qF "$MARKER_START" "$LABWC_AUTOSTART"; then
        python3 - "$LABWC_AUTOSTART" "$MARKER_START" "$MARKER_END" << 'PYEOF'
import sys
path, start, end = sys.argv[1:4]
with open(path, 'r', encoding='utf-8') as f:
    lines = f.readlines()
out = []
skip = False
for line in lines:
    if line.strip() == start:
        skip = True
        continue
    if skip and line.strip() == end:
        skip = False
        continue
    if not skip:
        out.append(line)
with open(path, 'w', encoding='utf-8') as f:
    f.writelines(out)
PYEOF
        echo -e "${GREEN}✓ Removed labwc autostart entry ($LABWC_AUTOSTART)${NC}"
    fi
}

remove_wayfire_entry() {
    if [ -f "$WAYFIRE_INI" ] && grep -q '^infoboard_kiosk\s*=' "$WAYFIRE_INI"; then
        python3 - "$WAYFIRE_INI" << 'PYEOF'
import re, sys
path = sys.argv[1]
with open(path, 'r', encoding='utf-8') as f:
    lines = f.readlines()
out = [l for l in lines if not re.match(r'^\s*infoboard_kiosk\s*=', l)]
with open(path, 'w', encoding='utf-8') as f:
    f.writelines(out)
PYEOF
        echo -e "${GREEN}✓ Removed wayfire autostart entry ($WAYFIRE_INI)${NC}"
    fi
}

if [ "$UNINSTALL" = true ]; then
    echo -e "${BLUE}Removing Infoboard Firefox kiosk autostart...${NC}"
    if [ -f "$XDG_DESKTOP_FILE" ]; then
        rm -f "$XDG_DESKTOP_FILE"
        echo -e "${GREEN}✓ Removed XDG autostart entry ($XDG_DESKTOP_FILE)${NC}"
    fi
    remove_labwc_entry
    remove_wayfire_entry
    echo -e "${GREEN}Done. Kiosk autostart disabled.${NC}"
    exit 0
fi

if [ ! -f "$KIOSK_SCRIPT" ]; then
    echo -e "${RED}Error: $KIOSK_SCRIPT not found.${NC}"
    exit 1
fi

chmod +x "$KIOSK_SCRIPT"

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}Infoboard Kiosk Autostart Setup${NC}"
echo -e "${BLUE}========================================${NC}"
echo -e "Script: ${BLUE}$KIOSK_SCRIPT${NC}"
echo -e "URL:    ${BLUE}$KIOSK_URL${NC}"
echo ""

CONFIGURED=()

# 1. XDG Autostart (works on X11 / LXDE / Openbox / XFCE and serves as universal fallback)
mkdir -p "$HOME/.config/autostart"
cat > "$XDG_DESKTOP_FILE" << DESKTOPEOF
[Desktop Entry]
Type=Application
Name=Infoboard Kiosk
Comment=Start Infoboard in Firefox Kiosk mode
Exec="$KIOSK_SCRIPT" "$KIOSK_URL"
Terminal=false
X-GNOME-Autostart-enabled=true
DESKTOPEOF
CONFIGURED+=("X11 / XDG Autostart ($XDG_DESKTOP_FILE)")

# 2. Wayland / labwc (default on Raspberry Pi OS Bookworm late 2024+ and Trixie)
HAS_LABWC=false
if pgrep -x labwc >/dev/null 2>&1 || [ -d "$HOME/.config/labwc" ] || command -v labwc >/dev/null 2>&1; then
    HAS_LABWC=true
fi

if [ "$HAS_LABWC" = true ]; then
    mkdir -p "$HOME/.config/labwc"
    remove_labwc_entry
    {
        [ -f "$LABWC_AUTOSTART" ] && [ -s "$LABWC_AUTOSTART" ] && echo ""
        echo "$MARKER_START"
        echo "\"$KIOSK_SCRIPT\" \"$KIOSK_URL\" &"
        echo "$MARKER_END"
    } >> "$LABWC_AUTOSTART"
    CONFIGURED+=("Wayland / labwc ($LABWC_AUTOSTART)")
fi

# 3. Wayland / wayfire (earlier Raspberry Pi OS Bookworm)
HAS_WAYFIRE=false
if pgrep -x wayfire >/dev/null 2>&1 || [ -f "$WAYFIRE_INI" ]; then
    HAS_WAYFIRE=true
fi

if [ "$HAS_WAYFIRE" = true ]; then
    python3 - "$WAYFIRE_INI" "$KIOSK_SCRIPT" "$KIOSK_URL" << 'PYEOF'
import os, re, sys
path, script, url = sys.argv[1:4]
entry = f'infoboard_kiosk = "{script}" "{url}"\n'

if os.path.exists(path):
    with open(path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
else:
    lines = []

# Remove any previous infoboard_kiosk line
lines = [l for l in lines if not re.match(r'^\s*infoboard_kiosk\s*=', l)]

# Insert under [autostart], or append a new [autostart] section
inserted = False
out = []
for line in lines:
    out.append(line)
    if not inserted and re.match(r'^\s*\[autostart\]\s*$', line):
        out.append(entry)
        inserted = True

if not inserted:
    if out and not out[-1].endswith('\n'):
        out.append('\n')
    out.append('\n[autostart]\n')
    out.append(entry)

with open(path, 'w', encoding='utf-8') as f:
    f.writelines(out)
PYEOF
    CONFIGURED+=("Wayland / wayfire ($WAYFIRE_INI)")
fi

echo -e "${GREEN}✓ Kiosk autostart configured for:${NC}"
for item in "${CONFIGURED[@]}"; do
    echo "  - $item"
done
echo ""
echo -e "${YELLOW}Important:${NC} Make sure automatic desktop login is enabled on the Raspberry Pi:"
echo "  sudo raspi-config  →  System Options  →  Boot / Auto Login  →  Desktop Autologin"
echo ""
echo -e "To test without rebooting:  ${BLUE}$KIOSK_SCRIPT $KIOSK_URL${NC}"
echo -e "To disable autostart later: ${BLUE}bash $SCRIPT_DIR/setup-kiosk-autostart.sh --uninstall${NC}"
