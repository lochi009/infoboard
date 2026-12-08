"""In-memory kiosk display heartbeat tracker (avoids SD card writes)."""
from datetime import datetime
import threading
import time

HEARTBEAT_ONLINE_THRESHOLD_SEC = 35  # 3x 10s poll interval + 5s grace

_display_heartbeats = {}  # {display_id: {'last_seen': float, 'ip': str}}
_heartbeat_lock = threading.Lock()


def record_display_heartbeat(display_id, ip=''):
    """Record a live kiosk poll for display_id (in-memory)."""
    now_ts = time.time()
    with _heartbeat_lock:
        _display_heartbeats[display_id] = {'last_seen': now_ts, 'ip': ip}


def clear_heartbeats():
    """Clear all recorded display heartbeats (used in tests)."""
    with _heartbeat_lock:
        _display_heartbeats.clear()


def format_display_heartbeat(display_id, now=None):
    """Return formatted heartbeat status dict for a display."""
    with _heartbeat_lock:
        entry = _display_heartbeats.get(display_id)
    if not entry:
        return {
            'state': 'never',
            'label': 'Client nicht verbunden',
            'detail': 'Seit Serverstart noch kein Abruf durch ein Display',
            'last_seen_iso': '',
        }
    now_ts = time.time() if now is None else float(now)
    last_ts = entry['last_seen']
    age = max(0, int(now_ts - last_ts))
    last_dt = datetime.fromtimestamp(last_ts)
    time_str = last_dt.strftime('%H:%M:%S')
    full_str = last_dt.strftime('%d.%m.%Y %H:%M:%S')
    ip = entry.get('ip') or ''
    ip_suffix = f' ({ip})' if ip else ''

    if age <= HEARTBEAT_ONLINE_THRESHOLD_SEC:
        detail = f'Client zuletzt aktiv vor {age} Sek. · {time_str}{ip_suffix}'
        return {
            'state': 'online',
            'label': 'Client ist online',
            'detail': detail,
            'last_seen_iso': last_dt.isoformat(timespec='seconds'),
        }

    if age < 60:
        label = f'Client seit {age} Sek. offline'
    elif age < 3600:
        mins = age // 60
        label = f'Client seit {mins} Min. offline'
    elif age < 86400:
        hours = age // 3600
        label = f'Client seit {hours} Std. offline'
    else:
        days = age // 86400
        unit = 'Tag' if days == 1 else 'Tagen'
        label = f'Client seit {days} {unit} offline'

    return {
        'state': 'offline',
        'label': label,
        'detail': f'Zuletzt gesehen: {full_str}{ip_suffix}',
        'last_seen_iso': last_dt.isoformat(timespec='seconds'),
    }
