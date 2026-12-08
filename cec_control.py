"""HDMI-CEC display power control and scheduling using v4l-utils (cec-ctl)."""
import glob
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta

CEC_DEVICE_OPTIONS = [
    {'device': '/dev/cec0', 'label': 'HDMI-0 (/dev/cec0)'},
    {'device': '/dev/cec1', 'label': 'HDMI-1 (/dev/cec1)'},
]

ALLOWED_CEC_DEVICES = {opt['device'] for opt in CEC_DEVICE_OPTIONS}
CEC_DEVICE_LABELS = {opt['device']: opt['label'] for opt in CEC_DEVICE_OPTIONS}

_TIME_RE = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)$')
_DATE_RE = re.compile(r'^(\d{4})-(\d{2})-(\d{2})$')
_PHYS_ADDR_RE = re.compile(r'Physical Address\s*:\s*([0-9a-fA-F]\.[0-9a-fA-F]\.[0-9a-fA-F]\.[0-9a-fA-F])')
_OSD_NAME_RE = re.compile(r'osd-name:\s*["\']?([^"\'\r\n]+?)["\']?\s*$', re.IGNORECASE | re.MULTILINE)
_PWR_STATE_RE = re.compile(r'pwr-state:\s*([a-z0-9\-]+)\s*\(0x([0-9a-fA-F]{2})\)', re.IGNORECASE)
_DRM_CONNECTOR_MAP = {
    '/dev/cec0': 'HDMI-A-1',
    '/dev/cec1': 'HDMI-A-2',
}
_probe_lock = threading.Lock()
_probe_cache = None
_probe_cache_ts = 0.0
_WEEKDAYS_FULL = ('Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag')

_PWR_STATE_MAP = {
    '00': ('on', 'Bildschirm ist an'),
    '01': ('standby', 'Bildschirm im Standby'),
    '02': ('transition_on', 'Bildschirm startet…'),
    '03': ('transition_off', 'Bildschirm schaltet ab…'),
    'on': ('on', 'Bildschirm ist an'),
    'standby': ('standby', 'Bildschirm im Standby'),
    'in-transition-standby-to-on': ('transition_on', 'Bildschirm startet…'),
    'in-transition-on-to-standby': ('transition_off', 'Bildschirm schaltet ab…'),
}


def is_cec_available():
    """Return True if cec-ctl from v4l-utils is installed in PATH."""
    return shutil.which('cec-ctl') is not None


def get_detected_cec_devices():
    """Return sorted list of /dev/cec* devices present on the host."""
    return sorted(glob.glob('/dev/cec[0-9]*'))


def format_cec_device_label(device):
    """Return human-readable label for a CEC device path."""
    if not device:
        return 'Deaktiviert'
    return CEC_DEVICE_LABELS.get(device, device)


def normalize_time_str(value):
    """Validate and normalize a time string to 'HH:MM', or return None if empty.

    Raises ValueError for invalid formats.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    m = _TIME_RE.match(text)
    if not m:
        raise ValueError(f'Ungültige Uhrzeit: "{text}" (erwartet HH:MM)')
    return f'{int(m.group(1)):02d}:{int(m.group(2)):02d}'


def normalize_date_str(value):
    """Validate and normalize a date string to 'YYYY-MM-DD', or return '' if empty.

    Raises ValueError for invalid formats or calendar dates.
    """
    if value is None:
        return ''
    text = str(value).strip()
    if not text:
        return ''
    if not _DATE_RE.match(text):
        raise ValueError(f'Ungültiges Datum: "{text}" (erwartet JJJJ-MM-TT)')
    try:
        parsed = datetime.strptime(text, '%Y-%m-%d').date()
    except ValueError as exc:
        raise ValueError(f'Ungültiges Datum: "{text}"') from exc
    return parsed.strftime('%Y-%m-%d')


def parse_pause_date(value):
    """Safely parse a stored 'YYYY-MM-DD' pause date string to a date object, or None."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, '%Y-%m-%d').date()
    except ValueError:
        return None


def is_date_in_pause(check_date, paused_until, paused_from=None):
    """Return True if check_date falls within the inclusive pause window [paused_from, paused_until].
    If paused_from is empty, any date <= paused_until is considered paused."""
    until_date = parse_pause_date(paused_until)
    if until_date is None:
        return False
    from_date = parse_pause_date(paused_from)
    if from_date is not None:
        if from_date > until_date:
            return False
        return from_date <= check_date <= until_date
    return check_date <= until_date


def is_power_schedule_paused(paused_until, now=None, paused_from=None):
    """Return True if the power schedule is currently paused (inclusive of pause range)."""
    today_date = (now or datetime.now()).date()
    return is_date_in_pause(today_date, paused_until, paused_from=paused_from)


def format_pause_date_de(paused_until):
    """Format a 'YYYY-MM-DD' pause date as 'DD.MM.YYYY', or return '' if empty/invalid."""
    pause_date = parse_pause_date(paused_until)
    return pause_date.strftime('%d.%m.%Y') if pause_date else ''


def _get_display_paused_from(display):
    """Extract power_schedule_paused_from from a display Row or dict."""
    if display is None:
        return ''
    try:
        return (display['power_schedule_paused_from'] or '').strip()
    except (KeyError, IndexError, TypeError):
        return ''


def _get_display_paused_until(display):
    """Extract power_schedule_paused_until from a display Row or dict."""
    if display is None:
        return ''
    try:
        return (display['power_schedule_paused_until'] or '').strip()
    except (KeyError, IndexError, TypeError):
        return ''


def should_be_powered_on(now_hhmm, power_on_time, power_off_time):
    """Return True if a display should currently be powered on according to today's schedule.

    Used during startup recovery after an unplanned reboot.
    """
    if not power_on_time:
        return False
    if not power_off_time:
        return now_hhmm >= power_on_time
    if power_on_time < power_off_time:
        return power_on_time <= now_hhmm < power_off_time
    if power_on_time > power_off_time:
        # Overnight window (e.g., 20:00 -> 02:00)
        return now_hhmm >= power_on_time or now_hhmm < power_off_time
    return False


def get_next_power_times(power_schedule, now=None, paused_until=None, paused_from=None):
    """Calculate the next upcoming power-on and power-off events in chronological order.

    Skips any dates falling inside the inclusive pause window [paused_from, paused_until]
    (or <= paused_until when paused_from is empty).

    Returns {
        'next_on': str|None,
        'next_off': str|None,
        'events': [{'action': 'on'|'off', 'prefix': str, 'formatted': str}, ...],
        'paused': bool,
        'pause_scheduled': bool,
        'paused_from': str,
        'paused_from_formatted': str,
        'paused_until': str,
        'paused_until_formatted': str,
    }
    """
    now = now or datetime.now()
    now_hhmm = now.strftime('%H:%M')
    today_date = now.date()

    from_date = parse_pause_date(paused_from)
    until_date = parse_pause_date(paused_until)
    has_valid_pause = (
        until_date is not None
        and today_date <= until_date
        and (from_date is None or from_date <= until_date)
    )
    is_paused = has_valid_pause and (from_date is None or from_date <= today_date)
    is_pause_scheduled = has_valid_pause and (from_date is not None and today_date < from_date)

    def _find_next(field):
        target_date = (until_date + timedelta(days=1)) if is_paused else today_date
        checked_non_paused = 0
        while checked_non_paused < 8:
            if has_valid_pause and is_date_in_pause(target_date, until_date.strftime('%Y-%m-%d'),
                                                    from_date.strftime('%Y-%m-%d') if from_date else None):
                target_date = until_date + timedelta(days=1)
                continue
            checked_non_paused += 1
            wd = target_date.weekday()
            day_cfg = power_schedule.get(wd) or {}
            t = day_cfg.get(field)
            if t:
                days_from_today = (target_date - today_date).days
                if not (days_from_today == 0 and t <= now_hhmm):
                    weekday_name = _WEEKDAYS_FULL[wd]
                    date_str = target_date.strftime('%d.%m.%Y')
                    if days_from_today == 0:
                        formatted = f'Heute, {weekday_name}, {date_str}, {t} Uhr'
                    elif days_from_today == 1:
                        formatted = f'Morgen, {weekday_name}, {date_str}, {t} Uhr'
                    else:
                        formatted = f'{weekday_name}, {date_str}, {t} Uhr'
                    hour, minute = map(int, t.split(':'))
                    sort_dt = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
                    return sort_dt, formatted
            target_date += timedelta(days=1)
        return None, None

    on_dt, next_on = _find_next('power_on_time')
    off_dt, next_off = _find_next('power_off_time')

    candidates = []
    if on_dt is not None:
        candidates.append((on_dt, 0, {
            'action': 'on',
            'prefix': 'Nächstes Einschalten:',
            'formatted': next_on,
        }))
    if off_dt is not None:
        candidates.append((off_dt, 1, {
            'action': 'off',
            'prefix': 'Nächstes Ausschalten:',
            'formatted': next_off,
        }))
    candidates.sort(key=lambda item: (item[0], item[1]))

    return {
        'next_on': next_on,
        'next_off': next_off,
        'events': [item[2] for item in candidates],
        'paused': is_paused,
        'pause_scheduled': is_pause_scheduled,
        'paused_from': from_date.strftime('%Y-%m-%d') if (has_valid_pause and from_date) else '',
        'paused_from_formatted': from_date.strftime('%d.%m.%Y') if (has_valid_pause and from_date) else '',
        'paused_until': until_date.strftime('%Y-%m-%d') if has_valid_pause else '',
        'paused_until_formatted': until_date.strftime('%d.%m.%Y') if has_valid_pause else '',
    }


def _validate_device(device):
    if not device or device not in ALLOWED_CEC_DEVICES:
        return False, f'Ungültiger CEC-Ausgang: "{device}"'
    if not is_cec_available():
        return False, 'cec-ctl (v4l-utils) ist auf diesem System nicht installiert'
    if not os.path.exists(device):
        return False, f'CEC-Gerät {device} ist auf diesem System nicht vorhanden'
    return True, ''


def _run_cec(args, timeout=10):
    """Execute cec-ctl with the given arguments and return (ok, output)."""
    cmd = ['cec-ctl'] + args
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f'Timeout bei cec-ctl ({" ".join(args)})'
    except OSError as exc:
        return False, f'Fehler beim Ausführen von cec-ctl: {exc}'

    output = (proc.stdout or '').strip()
    err = (proc.stderr or '').strip()
    combined = '\n'.join(part for part in (output, err) if part)
    return proc.returncode == 0, combined


def _get_physical_address(device):
    """Read the HDMI physical address (e.g. '1.0.0.0') from cec-ctl status output."""
    ok, output = _run_cec(['-d', device], timeout=3)
    if not ok or not output:
        return None
    match = _PHYS_ADDR_RE.search(output)
    if not match:
        return None
    addr = match.group(1).lower()
    if addr == 'f.f.f.f':
        return None
    return addr


def _get_tv_osd_name(device):
    """Query the connected TV's OSD name via CEC (best-effort, short timeout)."""
    ok, output = _run_cec(['-d', device, '--to', '0', '--give-osd-name'], timeout=2)
    if not ok or not output:
        return ''
    match = _OSD_NAME_RE.search(output)
    if not match:
        return ''
    return match.group(1).strip()


def _is_drm_hdmi_connected(device):
    """Check Linux DRM connector status for Raspberry Pi HDMI ports (best-effort)."""
    connector = _DRM_CONNECTOR_MAP.get(device)
    if not connector:
        return False
    for path in glob.glob(f'/sys/class/drm/card*-{connector}/status'):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                if f.read().strip().lower() == 'connected':
                    return True
        except OSError:
            continue
    return False


def probe_cec_devices(force_refresh=False, cache_ttl=30):
    """Inspect all known CEC ports and report whether a display is actually connected.

    Returns {device: {'state': str, 'connected': bool, 'tv_name': str, 'status_text': str}}.
    Results are cached for `cache_ttl` seconds to keep admin page loads fast.
    """
    global _probe_cache, _probe_cache_ts
    now_ts = time.monotonic()
    with _probe_lock:
        if not force_refresh and _probe_cache is not None and (now_ts - _probe_cache_ts) < cache_ttl:
            return {k: dict(v) for k, v in _probe_cache.items()}

    cec_avail = is_cec_available()
    result = {}
    for opt in CEC_DEVICE_OPTIONS:
        device = opt['device']
        if not os.path.exists(device):
            result[device] = {
                'state': 'missing',
                'connected': False,
                'tv_name': '',
                'status_text': 'nicht vorhanden',
            }
            continue

        phys = _get_physical_address(device) if cec_avail else None
        if phys:
            tv_name = _get_tv_osd_name(device)
            label = f'🟢 {tv_name} angeschlossen' if tv_name else '🟢 Gerät angeschlossen'
            result[device] = {
                'state': 'connected_cec',
                'connected': True,
                'tv_name': tv_name,
                'status_text': label,
            }
        elif _is_drm_hdmi_connected(device):
            result[device] = {
                'state': 'connected_no_cec',
                'connected': True,
                'tv_name': '',
                'status_text': '🟡 HDMI verbunden (kein CEC)',
            }
        elif cec_avail:
            result[device] = {
                'state': 'disconnected',
                'connected': False,
                'tv_name': '',
                'status_text': '⚪ kein Gerät angeschlossen',
            }
        else:
            result[device] = {
                'state': 'present',
                'connected': False,
                'tv_name': '',
                'status_text': 'vorhanden',
            }

    with _probe_lock:
        _probe_cache = {k: dict(v) for k, v in result.items()}
        _probe_cache_ts = time.monotonic()
    return result


def power_on(device):
    """Turn on the display connected to `device` and switch it to the active HDMI input."""
    valid, err = _validate_device(device)
    if not valid:
        return False, err

    # Ensure adapter is configured as a Playback device
    ok, out = _run_cec(['-d', device, '--playback'])
    if not ok:
        return False, f'CEC-Initialisierung fehlgeschlagen ({device}): {out or "unbekannter Fehler"}'

    # Wake TV / display from standby
    ok, out = _run_cec(['-d', device, '--to', '0', '--image-view-on'])
    if not ok:
        return False, f'CEC-Einschalten fehlgeschlagen ({device}): {out or "unbekannter Fehler"}'

    # Switch TV to this HDMI input via Active Source
    phys_addr = _get_physical_address(device)
    if not phys_addr:
        # Some TVs need a short moment after waking up before EDID / physical address is ready
        time.sleep(1.5)
        phys_addr = _get_physical_address(device)

    if phys_addr:
        ok_src, out_src = _run_cec(['-d', device, '--active-source', f'phys-addr={phys_addr}'])
        if not ok_src:
            return True, (
                f'Display auf {format_cec_device_label(device)} eingeschaltet '
                f'(Hinweis: Active-Source {phys_addr} meldete: {out_src or "Fehler"})'
            )
        return True, f'Display auf {format_cec_device_label(device)} eingeschaltet und HDMI-Eingang aktiviert ({phys_addr})'

    return True, f'Display auf {format_cec_device_label(device)} eingeschaltet (HDMI-Adresse nicht ermittelbar)'


def power_off(device):
    """Put the display connected to `device` into standby via CEC."""
    valid, err = _validate_device(device)
    if not valid:
        return False, err

    ok, out = _run_cec(['-d', device, '--playback'])
    if not ok:
        return False, f'CEC-Initialisierung fehlgeschlagen ({device}): {out or "unbekannter Fehler"}'

    ok, out = _run_cec(['-d', device, '--to', '0', '--standby'])
    if not ok:
        return False, f'CEC-Ausschalten fehlgeschlagen ({device}): {out or "unbekannter Fehler"}'

    return True, f'Display auf {format_cec_device_label(device)} ausgeschaltet (Standby)'


def get_power_status(device):
    """Query the current CEC power state of the TV/display on `device`.

    Returns dict: {'state': 'on'|'standby'|'transition_on'|'transition_off'|'unknown',
                   'label': str, 'detail': str}
    """
    valid, err = _validate_device(device)
    if not valid:
        return {'state': 'unknown', 'label': 'Status unbekannt', 'detail': err}

    ok, output = _run_cec(['-d', device, '--to', '0', '--give-device-power-status'], timeout=5)
    match = _PWR_STATE_RE.search(output or '')
    if match:
        name_key = match.group(1).lower()
        code_key = match.group(2).lower()
        state, label = _PWR_STATE_MAP.get(code_key) or _PWR_STATE_MAP.get(name_key) or ('unknown', 'Status unbekannt')
        return {'state': state, 'label': label, 'detail': ''}

    if not ok:
        return {'state': 'unknown', 'label': 'Nicht erreichbar', 'detail': output or 'CEC-Abfrage fehlgeschlagen'}

    return {'state': 'unknown', 'label': 'Nicht erreichbar', 'detail': 'Keine CEC-Antwort vom Display'}


class CecPowerScheduler:
    """Background daemon that triggers scheduled CEC power on/off actions."""

    def __init__(self, get_displays_fn, get_schedule_fn, poll_interval=20, startup_delay=12, on_log_event=None):
        self._get_displays = get_displays_fn
        self._get_schedule = get_schedule_fn
        self._poll_interval = poll_interval
        self._startup_delay = startup_delay
        self._on_log_event = on_log_event
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._executed = set()  # {(display_id, action, 'YYYY-MM-DD', 'HH:MM')}
        self._last_events = {}  # {display_id: {'time': str, 'action': str, 'ok': bool, 'message': str, 'source': str}}
        self._power_statuses = {}  # {display_id: {'state': str, 'label': str, 'detail': str, 'updated_at': str}}
        self._last_loop_error = None
        self._last_loop_error_ts = 0.0
        self._suppressed_loop_errors = 0
        self._error_repeat_interval = 3600.0  # Repeat identical loop errors at most once per hour

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name='cec-power-scheduler',
                daemon=True,
            )
            self._thread.start()

    def stop(self):
        self._stop_event.set()

    def record_event(self, display_id, action, ok, message, source='schedule'):
        with self._lock:
            self._last_events[display_id] = {
                'time': datetime.now().strftime('%H:%M:%S'),
                'action': action,
                'ok': ok,
                'message': message,
                'source': source,
            }
        if self._on_log_event and source != 'manual':
            try:
                self._on_log_event(display_id, action, ok, message, source)
            except Exception:
                pass

    def get_last_events(self):
        with self._lock:
            return dict(self._last_events)

    def refresh_power_status(self, display_id, device):
        """Query live CEC status for one display and update the in-memory cache."""
        device = (device or '').strip()
        if not device:
            with self._lock:
                self._power_statuses.pop(display_id, None)
            return None
        status = get_power_status(device)
        status['updated_at'] = datetime.now().strftime('%H:%M:%S')
        with self._lock:
            self._power_statuses[display_id] = status
        return status

    def refresh_all_power_statuses(self):
        """Refresh cached CEC power status for all configured displays."""
        active_ids = set()
        for display in self._get_displays():
            device = (display['cec_device'] or '').strip()
            if not device:
                continue
            did = display['id']
            active_ids.add(did)
            self.refresh_power_status(did, device)
        with self._lock:
            for did in list(self._power_statuses.keys()):
                if did not in active_ids:
                    del self._power_statuses[did]

    def get_power_statuses(self):
        with self._lock:
            return {did: dict(info) for did, info in self._power_statuses.items()}

    def run_startup_recovery(self, now=None):
        """After startup/reboot, turn on any display that should currently be active."""
        now = now or datetime.now()
        weekday = now.weekday()
        today_str = now.strftime('%Y-%m-%d')
        now_hhmm = now.strftime('%H:%M')

        for display in self._get_displays():
            device = (display['cec_device'] or '').strip()
            if not device:
                continue
            paused_from = _get_display_paused_from(display)
            paused_until = _get_display_paused_until(display)
            if is_power_schedule_paused(paused_until, now=now, paused_from=paused_from):
                print(
                    f'[CEC] Zeitplan für "{display["name"]}" pausiert bis einschließlich '
                    f'{format_pause_date_de(paused_until)} – Neustart-Wiederherstellung übersprungen'
                )
                continue
            schedule = self._get_schedule(display['id'])
            day_cfg = schedule.get(weekday, {})
            on_time = day_cfg.get('power_on_time')
            off_time = day_cfg.get('power_off_time')

            if should_be_powered_on(now_hhmm, on_time, off_time):
                print(
                    f'[CEC] Neustart-Wiederherstellung: schalte Display "{display["name"]}" '
                    f'({device}) ein (Zeitplan {on_time}–{off_time or "offen"})'
                )
                ok, msg = power_on(device)
                print(f'[CEC] Ergebnis für "{display["name"]}": {"OK" if ok else "FEHLER"} - {msg}')
                self.record_event(display['id'], 'on', ok, msg, source='startup')
                if on_time == now_hhmm:
                    self._executed.add((display['id'], 'on', today_str, now_hhmm))

        self.refresh_all_power_statuses()

    def check_once(self, now=None):
        """Check all displays against the current minute and trigger matching CEC actions."""
        now = now or datetime.now()
        weekday = now.weekday()
        today_str = now.strftime('%Y-%m-%d')
        now_hhmm = now.strftime('%H:%M')

        # Prune old execution markers from previous days
        if self._executed:
            self._executed = {entry for entry in self._executed if entry[2] == today_str}

        for display in self._get_displays():
            device = (display['cec_device'] or '').strip()
            if not device:
                continue
            paused_from = _get_display_paused_from(display)
            paused_until = _get_display_paused_until(display)
            if is_power_schedule_paused(paused_until, now=now, paused_from=paused_from):
                continue
            schedule = self._get_schedule(display['id'])
            day_cfg = schedule.get(weekday, {})
            on_time = day_cfg.get('power_on_time')
            off_time = day_cfg.get('power_off_time')

            if on_time and on_time == now_hhmm:
                key = (display['id'], 'on', today_str, now_hhmm)
                if key not in self._executed:
                    self._executed.add(key)
                    print(f'[CEC] Zeitplan: schalte Display "{display["name"]}" ({device}) ein ({now_hhmm})')
                    ok, msg = power_on(device)
                    print(f'[CEC] Ergebnis für "{display["name"]}": {"OK" if ok else "FEHLER"} - {msg}')
                    self.record_event(display['id'], 'on', ok, msg, source='schedule')

            if off_time and off_time == now_hhmm:
                key = (display['id'], 'off', today_str, now_hhmm)
                if key not in self._executed:
                    self._executed.add(key)
                    print(f'[CEC] Zeitplan: schalte Display "{display["name"]}" ({device}) aus ({now_hhmm})')
                    ok, msg = power_off(device)
                    print(f'[CEC] Ergebnis für "{display["name"]}": {"OK" if ok else "FEHLER"} - {msg}')
                    self.record_event(display['id'], 'off', ok, msg, source='schedule')

        self.refresh_all_power_statuses()

    def _run_loop(self):
        if self._startup_delay > 0:
            if self._stop_event.wait(self._startup_delay):
                return
        try:
            self.run_startup_recovery()
        except Exception as exc:
            print(f'[CEC] Fehler bei der Neustart-Wiederherstellung: {exc}')

        while not self._stop_event.is_set():
            try:
                self.check_once()
                if self._last_loop_error is not None:
                    suffix = (
                        f' ({self._suppressed_loop_errors} weitere identische Fehler unterdrückt)'
                        if self._suppressed_loop_errors > 0 else ''
                    )
                    print(f'[CEC] Zeitplan-Scheduler läuft wieder normal{suffix}')
                    self._last_loop_error = None
                    self._last_loop_error_ts = 0.0
                    self._suppressed_loop_errors = 0
            except Exception as exc:
                err_msg = str(exc)
                now_mono = time.monotonic()
                if err_msg != self._last_loop_error:
                    print(f'[CEC] Fehler im Zeitplan-Scheduler: {err_msg}')
                    self._last_loop_error = err_msg
                    self._last_loop_error_ts = now_mono
                    self._suppressed_loop_errors = 0
                elif (now_mono - self._last_loop_error_ts) >= self._error_repeat_interval:
                    self._suppressed_loop_errors += 1
                    print(
                        f'[CEC] Fehler im Zeitplan-Scheduler besteht weiterhin '
                        f'({self._suppressed_loop_errors}× wiederholt): {err_msg}'
                    )
                    self._last_loop_error_ts = now_mono
                    self._suppressed_loop_errors = 0
                else:
                    self._suppressed_loop_errors += 1
            self._stop_event.wait(self._poll_interval)
