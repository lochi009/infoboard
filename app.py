import os
import re
import sqlite3
import uuid
import math
import glob as glob_module
import subprocess
import threading
import time
import shutil
import atexit
from collections import deque
from datetime import datetime, timedelta
from functools import wraps
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests as http_requests
from urllib.parse import urlparse, parse_qs
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory, abort, Response
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
import bcrypt

from PIL import Image as PilImage

from config import config
from models import (
    init_db,
    get_setting, set_setting, set_settings_batch,
    get_all_displays, get_display, get_display_by_slug,
    create_display, update_display, delete_display,
    add_media, get_media, get_all_media, get_all_pdf_media,
    get_media_count, get_media_usage_counts, get_newest_media, update_media_name, update_media_owner, set_media_protected, delete_media,
    add_pdf_render, add_pdf_renders_batch, get_pdf_renders, get_pdf_page_count, get_all_pdf_page_counts, delete_pdf_renders,
    delete_pdf_renders_for_display,
    add_pdf_spread_render, add_pdf_spread_renders_batch, get_pdf_spread_renders,
    delete_pdf_spread_renders, delete_pdf_spread_renders_by_type, delete_pdf_spread_renders_for_display,
    update_playlist_item_spread_mode, update_zone_playlist_item_spread_mode,
    cleanup_old_media,
    get_url_media_by_url,
    update_media_url,
    get_playlist_items, add_playlist_item, remove_playlist_item,
    update_playlist_item_duration, move_playlist_item, reorder_playlist_items,
    add_gallery, get_gallery_images, add_gallery_image,
    remove_gallery_image, reorder_gallery_images,
    get_zones_for_display, get_zone, get_zone_by_display_and_index,
    create_zone, delete_zone, update_zone_settings,
    get_zone_playlist_items, add_zone_playlist_item, remove_zone_playlist_item,
    update_zone_playlist_item_duration, reorder_zone_playlist_items,
    get_all_users, get_user, get_user_by_username,
    create_user, update_user, delete_user,
    get_display_schedule, get_scheduled_user_for_display,
    set_display_schedule, set_display_schedule_batch, get_user_weekdays_for_display,
    get_user_zone_permissions, has_user_zone_permission, set_user_zone_permissions,
    get_display_by_cec_device, get_display_power_schedule, set_display_power_schedule, set_display_power_schedule_batch,
    get_display_ticker, set_display_ticker, get_all_display_tickers,
    insert_activity_logs_batch, get_activity_logs, get_activity_logs_count,
    purge_old_activity_logs, clear_activity_logs,
)
from cec_control import (
    CEC_DEVICE_LABELS,
    CEC_DEVICE_OPTIONS,
    ALLOWED_CEC_DEVICES,
    CecPowerScheduler,
    format_cec_device_label,
    format_pause_date_de,
    get_detected_cec_devices,
    get_next_power_times,
    is_cec_available,
    is_power_schedule_paused,
    normalize_date_str,
    normalize_time_str,
    power_off as cec_power_off,
    power_on as cec_power_on,
    probe_cec_devices,
)

LOG_FLUSH_MAX_BUFFER = 200
LOG_PURGE_INTERVAL_SEC = 86400  # Purge expired rows at most once per day
LOG_CATEGORIES = {
    'auth': 'Anmeldung',
    'display': 'Displays',
    'playlist': 'Playlists',
    'media': 'Medien',
    'user': 'Benutzer',
    'cec': 'HDMI-CEC',
    'system': 'System',
}


class ActivityLogWriter:
    """Buffers activity log entries in RAM and flushes them in batches via a polling thread
    to minimize SD card wear on Raspberry Pi deployments."""

    def __init__(self):
        self._buffer = deque()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = None
        self._last_flush_at = None
        self._last_flush_count = 0
        self._last_purge_ts = 0.0
        self._flush_interval_sec = 60
        self._retention_days = 30

    def reload_settings(self):
        try:
            days = int(get_setting('log_retention_days', '30'))
            self._retention_days = max(1, min(365, days))
        except (TypeError, ValueError):
            self._retention_days = 30
        try:
            interval = int(get_setting('log_flush_interval_sec', '60'))
            self._flush_interval_sec = max(10, min(3600, interval))
        except (TypeError, ValueError):
            self._flush_interval_sec = 60
        self._wake_event.set()

    def start(self):
        self.reload_settings()
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name='activity-log-writer',
                daemon=True,
            )
            self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        self.flush(force_purge=False)

    def log(self, category, action, actor='System', actor_user_id=None,
            target='', details='', ip='', level='info'):
        entry = {
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'category': category if category in LOG_CATEGORIES else 'system',
            'action': str(action or '')[:120],
            'actor': str(actor or 'System')[:120],
            'actor_user_id': actor_user_id,
            'target': str(target or '')[:200],
            'details': str(details or '')[:600],
            'ip': str(ip or '')[:64],
            'level': level if level in ('info', 'warning', 'error') else 'info',
        }
        should_flush = False
        with self._lock:
            self._buffer.append(entry)
            if len(self._buffer) >= LOG_FLUSH_MAX_BUFFER:
                should_flush = True
        if should_flush:
            self._wake_event.set()

    def get_buffered_entries(self):
        with self._lock:
            return list(self._buffer)

    def clear_buffer(self):
        with self._lock:
            self._buffer.clear()

    def flush(self, force_purge=False):
        with self._lock:
            if not self._buffer:
                batch = []
            else:
                batch = list(self._buffer)
                self._buffer.clear()

        written = 0
        if batch:
            try:
                written = insert_activity_logs_batch(batch)
                self._last_flush_at = datetime.now().strftime('%d.%m.%Y %H:%M:%S')
                self._last_flush_count = written
            except Exception as exc:
                # Re-queue entries at the front so they are not lost on transient error
                with self._lock:
                    for item in reversed(batch):
                        self._buffer.appendleft(item)
                print(f'[Logs] Fehler beim Schreiben des Log-Puffers: {exc}')
                return 0

        now_ts = time.time()
        if force_purge or (now_ts - self._last_purge_ts >= LOG_PURGE_INTERVAL_SEC):
            try:
                purge_old_activity_logs(self._retention_days)
                self._last_purge_ts = now_ts
            except Exception as exc:
                print(f'[Logs] Fehler beim Bereinigen alter Logs: {exc}')

        return written

    def get_status(self):
        with self._lock:
            buf_len = len(self._buffer)
        return {
            'buffered_count': buf_len,
            'last_flush_at': self._last_flush_at or '',
            'last_flush_count': self._last_flush_count,
            'flush_interval_sec': self._flush_interval_sec,
            'retention_days': self._retention_days,
        }

    def _run_loop(self):
        while not self._stop_event.is_set():
            wait_sec = max(10, self._flush_interval_sec)
            self._wake_event.wait(timeout=wait_sec)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            self.flush(force_purge=False)


log_writer = ActivityLogWriter()
atexit.register(log_writer.stop)


def _cec_log_callback(display_id, action, ok, message, source):
    disp = get_display(display_id)
    target = disp['name'] if disp else f'Display #{display_id}'
    actor = 'CEC-Neustart' if source == 'startup' else 'CEC-Zeitplan'
    act_name = 'cec_power_on' if action == 'on' else 'cec_power_off'
    log_writer.log(
        category='cec',
        action=act_name,
        actor=actor,
        actor_user_id=None,
        target=target,
        details=message,
        level='info' if ok else 'error',
    )


cec_scheduler = CecPowerScheduler(
    get_all_displays,
    get_display_power_schedule,
    on_log_event=_cec_log_callback,
)
_manual_screen_wash_tokens = {}      # {display_id: float timestamp}
_manual_browser_restart_tokens = {}  # {display_id: float timestamp}
_display_heartbeats = {}             # {display_id: {'last_seen': float, 'ip': str}}
_heartbeat_lock = threading.Lock()
HEARTBEAT_ONLINE_THRESHOLD_SEC = 35  # 3x 10s poll interval + 5s grace


def _record_display_heartbeat(display_id):
    """Record a live kiosk poll for display_id (in-memory, avoids SD card writes)."""
    ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()
    now_ts = time.time()
    with _heartbeat_lock:
        _display_heartbeats[display_id] = {'last_seen': now_ts, 'ip': ip}


def _format_display_heartbeat(display_id, now=None):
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

app = Flask(__name__)
app.config['SECRET_KEY'] = config.secret_key
app.config['UPLOAD_FOLDER'] = config.upload_folder
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500 MB

RENDERS_FOLDER = 'renders'

def _get_app_version():
    """Git commit hash of the running checkout, used by the display page to
    detect a deploy and auto-reload. Falls back to this file's mtime outside git."""
    try:
        return subprocess.check_output(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=os.path.dirname(os.path.abspath(__file__)), stderr=subprocess.DEVNULL,
        ).decode().strip()
    except Exception:
        return str(int(os.path.getmtime(__file__)))

APP_VERSION = _get_app_version()

def _p(t, l, w, h):
    return {'top': t, 'left': l, 'width': w, 'height': h}

LAYOUT_PRESETS = {
    'fullscreen': {'zones': 1, 'label': 'Vollbild',
                   'zone_labels': ['Vollbild'],
                   'preview': [_p('0%','0%','100%','100%')]},
    'split-h':    {'zones': 2, 'label': '2 Hälften (nebeneinander)',
                   'zone_labels': ['Links', 'Rechts'],
                   'preview': [_p('0%','0%','50%','100%'), _p('0%','50%','50%','100%')]},
    'split-v':    {'zones': 2, 'label': '2 Hälften (übereinander)',
                   'zone_labels': ['Oben', 'Unten'],
                   'preview': [_p('0%','0%','100%','50%'), _p('50%','0%','100%','50%')]},
    'sidebar-r':  {'zones': 2, 'label': 'Hauptbereich + Spalte (70/30)',
                   'zone_labels': ['Hauptbereich', 'Spalte'],
                   'preview': [_p('0%','0%','70%','100%'), _p('0%','70%','30%','100%')]},
    'sidebar-b':  {'zones': 2, 'label': 'Hauptbereich + Ticker (75/25)',
                   'zone_labels': ['Hauptbereich', 'Ticker'],
                   'preview': [_p('0%','0%','100%','75%'), _p('75%','0%','100%','25%')]},
    'thirds-h':   {'zones': 3, 'label': '3 Spalten',
                   'zone_labels': ['Spalte 1', 'Spalte 2', 'Spalte 3'],
                   'preview': [_p('0%','0%','33.33%','100%'), _p('0%','33.33%','33.33%','100%'), _p('0%','66.66%','33.34%','100%')]},
    'quad':       {'zones': 4, 'label': '4 Felder (2×2)',
                   'zone_labels': ['Oben links', 'Oben rechts', 'Unten links', 'Unten rechts'],
                   'preview': [_p('0%','0%','50%','50%'), _p('0%','50%','50%','50%'), _p('50%','0%','50%','50%'), _p('50%','50%','50%','50%')]},
}

COOKIE_HIDE_CSS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cookie_hide.conf')

# JS injected when scale-to-fit is requested: scales the page to fill the iframe viewport.
PROXY_SCALE_JS = """<script>
(function() {
    function scaleToFit() {
        var vw = window.innerWidth;
        var pw = document.documentElement.scrollWidth;
        if (!pw || pw === vw) return;
        var scale = vw / pw;
        document.documentElement.style.transformOrigin = '0 0';
        document.documentElement.style.transform = 'scale(' + scale + ')';
        document.body.style.overflow = 'hidden';
    }
    window.addEventListener('load', scaleToFit);
    window.addEventListener('resize', scaleToFit);
})();
</script>"""

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(RENDERS_FOLDER, exist_ok=True)

init_db()

# Flask-Login setup
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Allowed upload extensions mapped to content type
ALLOWED_EXTENSIONS = {
    'pdf': 'pdf',
    'jpg': 'image', 'jpeg': 'image', 'png': 'image', 'gif': 'image', 'webp': 'image',
    'mp4': 'video', 'webm': 'video', 'mov': 'video',
}

# Allowed header logo formats and max size (5 MB)
LOGO_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif', 'svg'}
MAX_LOGO_SIZE_BYTES = 5 * 1024 * 1024


def _delete_upload_file(filename):
    """Safely remove a file from UPLOAD_FOLDER if it exists."""
    if not filename:
        return
    safe_name = os.path.basename(filename)
    path = os.path.join(app.config['UPLOAD_FOLDER'], safe_name)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


WEEKDAYS = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag']
WEEKDAYS_SHORT = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']


class User(UserMixin):
    def __init__(self, session_id, db_id, username, display_name, role='user'):
        self.id = session_id
        self.db_id = db_id
        self.username = username
        self.display_name = display_name
        self.role = role

    @property
    def is_admin(self):
        return self.role == 'admin'


@login_manager.user_loader
def load_user(user_id):
    if user_id == config.admin_username or user_id == f'admin:{config.admin_username}':
        return User(f'admin:{config.admin_username}', 0, config.admin_username, 'Administrator', role='admin')
    if isinstance(user_id, str) and user_id.startswith('user:'):
        try:
            uid = int(user_id.split(':', 1)[1])
        except ValueError:
            return None
        row = get_user(uid)
        if row:
            return User(f'user:{row["id"]}', row['id'], row['username'], row['display_name'], role=row['role'])
    return None


def admin_required(f):
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not current_user.is_admin:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return jsonify({'ok': False, 'error': 'Keine Berechtigung'}), 403
            flash('Diese Aktion ist nur für Administratoren verfügbar.', 'error')
            return redirect(url_for('admin'))
        return f(*args, **kwargs)
    return decorated


def _can_access_media(media):
    if not media:
        return False
    if current_user.is_admin:
        return True
    return media['user_id'] == current_user.db_id


def _resolve_playlist_user_id(display_id, zone_index):
    """Return user_id whose playlist should be modified, or abort 403 if unauthorized."""
    if current_user.is_admin:
        uid = request.form.get('user_id', type=int)
        if uid is None and request.is_json:
            uid = (request.json or {}).get('user_id')
        if uid is None:
            uid = request.args.get('user_id', 0, type=int)
        return uid or 0
    if not has_user_zone_permission(current_user.db_id, display_id, zone_index):
        abort(403)
    return current_user.db_id


def log_action(category, action, details='', target='', level='info', actor=None, actor_user_id=None):
    """Record a user, admin, or system action into the buffered activity log."""
    ip = ''
    try:
        ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()
    except RuntimeError:
        pass
    if actor is None:
        try:
            if current_user.is_authenticated:
                actor = 'Administrator' if current_user.is_admin else f'{current_user.display_name} (@{current_user.username})'
                actor_user_id = current_user.db_id
            else:
                actor = 'Anonym'
        except RuntimeError:
            actor = 'System'
    log_writer.log(
        category=category,
        action=action,
        actor=actor,
        actor_user_id=actor_user_id,
        target=target,
        details=details,
        ip=ip,
        level=level,
    )


def _delete_media_files(result):
    """Remove physical upload, render, and gallery image files returned by delete_media."""
    if not result:
        return
    if result['filename']:
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], result['filename'])
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass
    for display_id, render_filename in result['renders']:
        render_path = os.path.join(RENDERS_FOLDER, str(display_id), render_filename)
        if os.path.exists(render_path):
            try:
                os.remove(render_path)
            except OSError:
                pass
    for gal_filename in result.get('gallery_images', []):
        gal_path = os.path.join(app.config['UPLOAD_FOLDER'], gal_filename)
        if os.path.exists(gal_path):
            try:
                os.remove(gal_path)
            except OSError:
                pass


def verify_password(password):
    password_hash = config.admin_password_hash
    if not password_hash:
        return False
    return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))


# ---------- PDF rendering ----------

# In-memory render job state: {media_id: {'status': 'rendering'|'done'|'error',
#                                          'done': int, 'total': int, 'errors': []}}
render_jobs = {}


def _render_pdf_background(filepath, media_id, displays, upload_folder):
    render_jobs[media_id] = {'status': 'rendering', 'done': 0, 'total': len(displays), 'errors': []}
    for display in displays:
        try:
            render_pdf_for_display(filepath, media_id, display)
        except RuntimeError as e:
            render_jobs[media_id]['errors'].append(f'{display["name"]}: {e}')
        render_jobs[media_id]['done'] += 1
    render_jobs[media_id]['status'] = 'done'
    cleanup_old_media(upload_folder)


def _dpi_for_display(width, height):
    """Calculate a suitable render DPI for a given display resolution."""
    dpi = round(max(width, height) / 7)
    return max(100, min(300, dpi))


_CPU_WORKERS = max(
    1,
    int(config.render_workers) if config.render_workers else min(2, os.cpu_count() or 1),
)
_RENDER_FORMAT = config.render_format
_RENDER_QUALITY = config.render_quality
_RENDER_EXT = 'jpg' if _RENDER_FORMAT == 'jpeg' else 'png'

_spread_locks = {}
_spread_locks_guard = threading.Lock()


def _pdf_page_count(filepath):
    """Return page count via pdfinfo, or None if unavailable."""
    try:
        result = subprocess.run(
            ['pdfinfo', filepath], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if line.startswith('Pages:'):
                    return int(line.split(':', 1)[1].strip())
    except (FileNotFoundError, ValueError, OSError):
        pass
    return None


def _render_pdf_chunk(filepath, dpi, first_page, last_page, prefix_path):
    """Run pdftoppm for a page range. Returns sorted list of output paths."""
    if _RENDER_FORMAT == 'jpeg':
        fmt_args = ['-jpeg', '-jpegopt', f'quality={_RENDER_QUALITY}']
    else:
        fmt_args = ['-png']
    try:
        result = subprocess.run(
            ['pdftoppm', '-r', str(dpi),
             '-f', str(first_page), '-l', str(last_page),
             *fmt_args, filepath, prefix_path],
            capture_output=True, text=True, timeout=120
        )
    except FileNotFoundError:
        raise RuntimeError(
            'pdftoppm nicht gefunden. Bitte poppler-utils installieren: '
            'sudo apt install poppler-utils'
        )
    if result.returncode != 0:
        raise RuntimeError(f'pdftoppm Fehler: {result.stderr.strip()}')
    ext = _RENDER_EXT
    return sorted(
        glob_module.glob(f'{prefix_path}-*.{ext}'),
        key=lambda p: int(re.search(rf'-(\d+)\.{ext}$', p).group(1))
    )


def _find_same_dpi_renders(media_id, dpi, exclude_display_id):
    """Return (display_id, renders) from any other display at the same DPI, or (None, [])."""
    for d in get_all_displays():
        if d['id'] == exclude_display_id:
            continue
        if _dpi_for_display(d['width'], d['height']) == dpi:
            renders = get_pdf_renders(media_id, d['id'])
            if renders:
                return d['id'], renders
    return None, []


def render_pdf_for_display(filepath, media_id, display):
    """Pre-render all pages of a PDF for one display (spreads are generated on-demand). Returns page count."""
    display_id = display['id']
    render_dir = os.path.join(RENDERS_FOLDER, str(display_id))
    os.makedirs(render_dir, exist_ok=True)

    # Remove stale single-page and spread renders for this media+display
    old_renders = delete_pdf_renders(media_id, display_id) + delete_pdf_spread_renders(media_id, display_id)
    for fname in old_renders:
        old_path = os.path.join(render_dir, fname)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    dpi = _dpi_for_display(display['width'], display['height'])

    # Fast path: copy renders from another display at the same DPI
    src_display_id, existing = _find_same_dpi_renders(media_id, dpi, display_id)
    if existing:
        src_dir = os.path.join(RENDERS_FOLDER, str(src_display_id))

        def _copy_renders(records, spread_type=None):
            """Copy a list of render records to render_dir. Returns False if any file missing."""
            if not records:
                return True
            new_prefix = str(uuid.uuid4())
            copied = []
            for i, r in enumerate(records, 1):
                src = os.path.join(src_dir, r['render_filename'])
                if not os.path.exists(src):
                    return False
                ext = os.path.splitext(r['render_filename'])[1] or f'.{_RENDER_EXT}'
                dst_fname = f'{new_prefix}-{i}{ext}'
                shutil.copy2(src, os.path.join(render_dir, dst_fname))
                copied.append((i, dst_fname))
            if spread_type:
                add_pdf_spread_renders_batch(
                    media_id, display_id,
                    [(spread_type, i, dst_fname) for i, dst_fname in copied],
                )
            else:
                add_pdf_renders_batch(media_id, display_id, copied)
            return True

        src_spreads_paired = get_pdf_spread_renders(media_id, src_display_id, 'paired')
        src_spreads_book   = get_pdf_spread_renders(media_id, src_display_id, 'book')

        if (_copy_renders(existing) and
                _copy_renders(src_spreads_paired, 'paired') and
                _copy_renders(src_spreads_book, 'book')):
            return len(existing)

        # Something was missing — clean up partial state and fall through to full render
        delete_pdf_renders(media_id, display_id)
        delete_pdf_spread_renders(media_id, display_id)

    page_count = _pdf_page_count(filepath)
    workers = min(page_count, _CPU_WORKERS) if page_count else 1

    if workers > 1:
        chunk_size = math.ceil(page_count / workers)
        chunks = [
            (w * chunk_size + 1, min((w + 1) * chunk_size, page_count))
            for w in range(workers)
            if w * chunk_size + 1 <= page_count
        ]
        prefixes = [os.path.join(render_dir, str(uuid.uuid4())) for _ in chunks]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_render_pdf_chunk, filepath, dpi, f, l, p): idx
                for idx, ((f, l), p) in enumerate(zip(chunks, prefixes))
            }
            chunk_results = [None] * len(chunks)
            for future in as_completed(futures):
                chunk_results[futures[future]] = future.result()  # raises on error
        pages = [path for chunk in chunk_results for path in chunk]
    else:
        pages = _render_pdf_chunk(filepath, dpi, 1, page_count or 99999,
                                   os.path.join(render_dir, str(uuid.uuid4())))

    if not pages:
        raise RuntimeError('pdftoppm hat keine Seiten ausgegeben — ist die PDF-Datei gültig?')

    add_pdf_renders_batch(
        media_id, display_id,
        [(i, os.path.basename(page_path)) for i, page_path in enumerate(pages, 1)],
    )
    return len(pages)


def _stitch_spread(left_path, right_path, output_path):
    """Stitch two page images side-by-side. right_path may be None (lone page on left)."""
    left = PilImage.open(left_path).convert('RGB')
    w, h = left.size
    # Trim 1px pdftoppm anti-aliasing edge at the inner seam (right of left page, left of right page)
    trim = 1 if w > 2 else 0
    if trim:
        left = left.crop((0, 0, w - trim, h))
    lw = left.size[0]
    if right_path:
        right = PilImage.open(right_path).convert('RGB')
        rw, rh = right.size
        if trim and rw > 2:
            right = right.crop((trim, 0, rw, rh))
        canvas = PilImage.new('RGB', (lw + right.size[0], max(h, rh)), (255, 255, 255))
        canvas.paste(left, (0, 0))
        canvas.paste(right, (lw, 0))
    else:
        canvas = PilImage.new('RGB', (lw * 2, h), (255, 255, 255))
        canvas.paste(left, (0, 0))
    if _RENDER_FORMAT == 'jpeg':
        canvas.save(output_path, 'JPEG', quality=_RENDER_QUALITY, optimize=True)
    else:
        canvas.save(output_path, 'PNG')


def _ensure_pdf_spreads(media_id, display_id, spread_type):
    """Generate spread renders of `spread_type` ('paired' or 'book') on-demand from single pages.
    Returns list of pdf_spread_renders rows (or empty list if single pages are unavailable)."""
    if spread_type not in ('paired', 'book'):
        return []

    lock_key = (media_id, display_id, spread_type)
    with _spread_locks_guard:
        lock = _spread_locks.setdefault(lock_key, threading.Lock())

    with lock:
        existing = get_pdf_spread_renders(media_id, display_id, spread_type)
        render_dir = os.path.join(RENDERS_FOLDER, str(display_id))
        if existing and all(os.path.exists(os.path.join(render_dir, r['render_filename'])) for r in existing):
            return existing

        single_renders = get_pdf_renders(media_id, display_id)
        if not single_renders:
            return []

        pages = [os.path.join(render_dir, r['render_filename']) for r in single_renders]
        if not all(os.path.exists(p) for p in pages):
            return []

        os.makedirs(render_dir, exist_ok=True)
        old = delete_pdf_spread_renders_by_type(media_id, display_id, spread_type)
        for fname in old:
            p = os.path.join(render_dir, fname)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

        n = len(pages)
        tasks = []
        prefix = str(uuid.uuid4())
        ext = _RENDER_EXT

        if spread_type == 'paired':
            i, num = 0, 1
            while i < n:
                out = os.path.join(render_dir, f'{prefix}-{num}.{ext}')
                tasks.append((pages[i], pages[i + 1] if i + 1 < n else None, out, num))
                num += 1
                i += 2
        else:  # 'book'
            tasks.append((pages[0], None, os.path.join(render_dir, f'{prefix}-1.{ext}'), 1))
            i, num = 1, 2
            while i < n:
                out = os.path.join(render_dir, f'{prefix}-{num}.{ext}')
                tasks.append((pages[i], pages[i + 1] if i + 1 < n else None, out, num))
                num += 1
                i += 2

        with ThreadPoolExecutor(max_workers=_CPU_WORKERS) as pool:
            futures = [pool.submit(_stitch_spread, left, right, out) for left, right, out, _ in tasks]
            for f in as_completed(futures):
                f.result()

        add_pdf_spread_renders_batch(
            media_id, display_id,
            [(spread_type, num, os.path.basename(out)) for _, _, out, num in tasks],
        )
        return get_pdf_spread_renders(media_id, display_id, spread_type)


def render_pdf_for_all_displays(filepath, media_id):
    """Render a PDF for every existing display. Returns dict {display_id: page_count or error}."""
    results = {}
    for display in get_all_displays():
        try:
            results[display['id']] = render_pdf_for_display(filepath, media_id, display)
        except RuntimeError as e:
            results[display['id']] = str(e)
    return results


# ---------- Thumbnail helper ----------

def get_thumbnail_url(media, display_id, gallery_images_map):
    """Return a thumbnail URL string for a media item, or None if unavailable."""
    if not media:
        return None
    ct = media['content_type']
    if ct == 'pdf':
        renders = get_pdf_renders(media['id'], display_id)
        if renders:
            return url_for('serve_render', display_id=display_id, filename=renders[0]['render_filename'])
    elif ct == 'image':
        if media['filename']:
            return url_for('serve_upload', filename=media['filename'])
    elif ct == 'gallery':
        imgs = gallery_images_map.get(media['id'])
        if imgs is None:
            imgs = get_gallery_images(media['id'])
        if imgs:
            return url_for('serve_upload', filename=imgs[0]['filename'])
    elif ct == 'youtube':
        if media['url']:
            m = re.search(r'/embed/([a-zA-Z0-9_-]+)', media['url'])
            if m:
                return f'https://img.youtube.com/vi/{m.group(1)}/hqdefault.jpg'
    return None


_UNSET = object()


def _build_display_preview_slots(
    display,
    target_user_id,
    zones=None,
    display_playlist=None,
    zone_playlists=None,
    permitted=None,
    current_media=_UNSET,
    gallery_images_map=None,
):
    """Build preview slot dicts for a display's mini-preview in the admin UI."""
    preset_key = display['layout_preset'] or 'fullscreen'
    preset_preview = LAYOUT_PRESETS.get(preset_key, LAYOUT_PRESETS['fullscreen'])['preview']
    if zones is None:
        zones = get_zones_for_display(display['id'])
    zones_by_idx = {z['zone_index']: z for z in zones}
    if permitted is None:
        if target_user_id > 0:
            permitted = get_user_zone_permissions(target_user_id, display['id'])
        else:
            zone_cnt = LAYOUT_PRESETS.get(preset_key, {'zones': 1})['zones']
            permitted = set(range(zone_cnt))
    if display_playlist is None:
        display_playlist = get_playlist_items(display['id'], user_id=target_user_id)
    if zone_playlists is None:
        zone_playlists = {
            z['id']: get_zone_playlist_items(z['id'], user_id=target_user_id)
            for z in zones
        }
    if current_media is _UNSET:
        sid = display['selected_media_id']
        current_media = get_newest_media(user_id=0) if sid == 0 else get_media(sid)
    if gallery_images_map is None:
        gallery_images_map = {}

    def _admin_fallback_media(zone_obj):
        if zone_obj:
            admin_pl = get_zone_playlist_items(zone_obj['id'], user_id=0)
            if admin_pl:
                return get_media(admin_pl[0]['media_id'])
            sid = zone_obj['selected_media_id']
            return get_newest_media(user_id=0) if sid == 0 else get_media(sid)
        admin_pl = get_playlist_items(display['id'], user_id=0)
        if admin_pl:
            return get_media(admin_pl[0]['media_id'])
        return current_media

    slots = []
    for zi in range(len(preset_preview)):
        zone_obj = None if preset_key == 'fullscreen' else zones_by_idx.get(zi)
        zone_allowed = zi in permitted
        media = None
        is_admin_content = False
        is_locked = not zone_allowed
        is_editable_empty = False
        if target_user_id == 0:
            if zone_obj:
                zpl = zone_playlists.get(zone_obj['id'], [])
                if zpl:
                    media = get_media(zpl[0]['media_id'])
                else:
                    sid = zone_obj['selected_media_id']
                    media = get_newest_media(user_id=0) if sid == 0 else get_media(sid)
            elif zi == 0:
                if display_playlist:
                    media = get_media(display_playlist[0]['media_id'])
                else:
                    media = current_media
        else:
            if zone_allowed:
                if zone_obj:
                    user_pl = zone_playlists.get(zone_obj['id'], [])
                elif zi == 0:
                    user_pl = display_playlist
                else:
                    user_pl = []
                if user_pl:
                    media = get_media(user_pl[0]['media_id'])
                else:
                    is_editable_empty = True
                    if zone_obj or zi == 0:
                        media = _admin_fallback_media(zone_obj)
                        if media:
                            is_admin_content = True
            else:
                is_admin_content = True
                if zone_obj or zi == 0:
                    media = _admin_fallback_media(zone_obj)
        slots.append({
            'thumb': get_thumbnail_url(media, display['id'], gallery_images_map) if media else None,
            'content_type': media['content_type'] if media else None,
            'is_admin_content': is_admin_content,
            'is_locked': is_locked,
            'is_editable_empty': is_editable_empty,
        })
    return slots


# ---------- URL helpers ----------

def make_youtube_embed_with_params(video_id, controls=False, cc=False, cc_lang='', rel=False, vq='hd1080'):
    """Build a YouTube embed URL from a video ID and display options."""
    params = [
        'autoplay=1', 'mute=1', 'loop=1', f'playlist={video_id}',
        f'controls={"1" if controls else "0"}',
        f'rel={"1" if rel else "0"}',
        'iv_load_policy=3',  # hide annotations
        f'vq={vq}',          # quality hint (may be ignored by YouTube)
    ]
    if cc:
        params.append('cc_load_policy=1')
        if cc_lang.strip():
            params.append(f'cc_lang_pref={cc_lang.strip()}')
    return f'https://www.youtube.com/embed/{video_id}?' + '&'.join(params)


def make_youtube_embed(url):
    """Convert a YouTube watch/short URL to an embed URL with sensible signage defaults."""
    for pattern in (r'youtube\.com/watch\?.*v=([a-zA-Z0-9_-]+)',
                    r'youtu\.be/([a-zA-Z0-9_-]+)'):
        m = re.search(pattern, url)
        if m:
            return make_youtube_embed_with_params(m.group(1))
    return url


def parse_youtube_params(embed_url):
    """Extract current embed options from a stored YouTube embed URL."""
    try:
        params = parse_qs(urlparse(embed_url).query)
        return {
            'controls': params.get('controls', ['0'])[0] == '1',
            'cc':       'cc_load_policy' in params,
            'cc_lang':  params.get('cc_lang_pref', [''])[0],
            'rel':      params.get('rel', ['0'])[0] == '1',
            'vq':       params.get('vq', ['hd1080'])[0],
        }
    except Exception:
        return {'controls': False, 'cc': False, 'cc_lang': '', 'rel': False, 'vq': 'hd1080'}


def detect_url_content_type(url):
    """Detect content type for a URL entry."""
    if re.search(r'youtube\.com|youtu\.be', url, re.IGNORECASE):
        return 'youtube'
    return 'url'


# ---------- Public routes ----------

@app.route('/')
def index():
    displays = get_all_displays()
    if displays:
        return redirect(url_for('display_by_slug', slug=displays[0]['slug']))
    return redirect(url_for('display_by_slug', slug='default'))


@app.route('/display')
def display_legacy():
    """Backwards-compatible redirect to first display."""
    displays = get_all_displays()
    slug = displays[0]['slug'] if displays else 'default'
    return redirect(url_for('display_by_slug', slug=slug))


def _resolve_preview_weekday():
    """Validate and return the optional ?preview_weekday=0..6 query parameter.
    Any authenticated user may preview all 7 weekdays of a display.
    Returns None when not set; aborts with 403/400 if unauthorized or invalid."""
    raw = request.args.get('preview_weekday')
    if raw is None or raw == '':
        return None
    if not current_user.is_authenticated:
        abort(403)
    try:
        wd = int(raw)
    except (TypeError, ValueError):
        abort(400)
    if wd < 0 or wd > 6:
        abort(400)
    return wd


def _resolve_preview_user_id():
    """Validate and return the optional ?preview_user=<uid> query parameter.
    Returns None when not in preview mode (normal live display).
    Aborts with 403/400/404 if unauthorized or invalid."""
    raw = request.args.get('preview_user')
    if raw is None or raw == '':
        return None
    if not current_user.is_authenticated:
        abort(403)
    try:
        uid = int(raw)
    except (TypeError, ValueError):
        abort(400)
    if uid < 0:
        abort(400)
    if current_user.is_admin:
        if uid > 0 and not get_user(uid):
            abort(404)
        return uid
    if uid != current_user.db_id:
        abort(403)
    return uid


def _resolve_preview_override_user_id(display_id):
    """Resolve the effective preview user_id from ?preview_weekday= (preferred)
    or ?preview_user= (legacy/fallback). Returns None for normal live mode."""
    preview_wd = _resolve_preview_weekday()
    if preview_wd is not None:
        return get_display_schedule(display_id).get(preview_wd, 0)
    return _resolve_preview_user_id()


def _build_preview_week(display_id):
    """Build 7-day preview metadata (Mo..So) for a display's interactive week preview."""
    schedule = get_display_schedule(display_id)
    power_schedule = get_display_power_schedule(display_id)
    has_any_power = any(
        (power_schedule.get(wd) or {}).get('power_on_time')
        for wd in range(7)
    )
    users_by_id = {u['id']: u for u in get_all_users()}
    today_date = datetime.now().date()
    today_wd = today_date.weekday()
    days = []
    for wd in range(7):
        offset = (wd - today_wd) % 7
        target_date = today_date + timedelta(days=offset)
        uid = schedule.get(wd, 0)
        if uid == 0:
            user_name = 'Administrator'
        else:
            u = users_by_id.get(uid)
            user_name = u['display_name'] if u else f'Nutzer #{uid}'
        dp = power_schedule.get(wd) or {}
        power_on = dp.get('power_on_time') or None
        power_off = dp.get('power_off_time') or None
        is_powered = (not has_any_power) or bool(power_on)
        days.append({
            'weekday': wd,
            'name': WEEKDAYS[wd],
            'short': WEEKDAYS_SHORT[wd],
            'date': target_date.strftime('%d.%m.%Y'),
            'is_today': wd == today_wd,
            'user_id': uid,
            'user_name': user_name,
            'is_powered': is_powered,
            'power_on_time': power_on,
            'power_off_time': power_off,
        })
    return days


def _next_preview_date(schedule, power_schedule, uid):
    """Return (weekday_index, weekday_name, dd.mm.yyyy) for the next scheduled display day of uid,
    preferring days with a configured power-on time, or None if no weekday is assigned."""
    active_wds = [wd for wd in range(7) if schedule.get(wd, 0) == uid]
    if not active_wds:
        return None
    has_any_power = any(
        (power_schedule.get(wd) or {}).get('power_on_time')
        for wd in range(7)
    )
    if has_any_power:
        powered_wds = [
            wd for wd in active_wds
            if (power_schedule.get(wd) or {}).get('power_on_time')
        ]
        candidate_wds = powered_wds if powered_wds else active_wds
    else:
        candidate_wds = active_wds
    today_date = datetime.now().date()
    for offset in range(7):
        cand = today_date + timedelta(days=offset)
        if cand.weekday() in candidate_wds:
            return cand.weekday(), WEEKDAYS[cand.weekday()], cand.strftime('%d.%m.%Y')
    return None


@app.route('/display/<slug>')
def display_by_slug(slug):
    display = get_display_by_slug(slug)
    if not display:
        abort(404)
    raw_preview_wd = request.args.get('preview_weekday')
    raw_preview_user = request.args.get('preview_user')
    wants_preview = (
        (raw_preview_wd is not None and raw_preview_wd != '')
        or (raw_preview_user is not None and raw_preview_user != '')
    )
    if wants_preview and not current_user.is_authenticated:
        return redirect(url_for('login', next=request.full_path))

    preview_weekday = _resolve_preview_weekday()
    preview_user_id = None if preview_weekday is not None else _resolve_preview_user_id()
    preview_week = None
    preview_label = None

    if preview_weekday is not None or preview_user_id is not None:
        preview_week = _build_preview_week(display['id'])
        if preview_weekday is not None:
            day = preview_week[preview_weekday]
            preview_label = f"{day['name']}, den {day['date']} · {day['user_name']}"
        else:
            if preview_user_id == 0:
                name = 'Administrator'
            else:
                u = get_user(preview_user_id)
                name = u['display_name'] if u else f'Nutzer #{preview_user_id}'
            next_date = _next_preview_date(
                get_display_schedule(display['id']),
                get_display_power_schedule(display['id']),
                preview_user_id,
            )
            if next_date:
                wd_idx, wd_name, date_str = next_date
                preview_weekday = wd_idx
                preview_user_id = None
                preview_label = f'{wd_name}, den {date_str} · {name}'
            else:
                preview_label = f'{name} (kein Tag zugewiesen)'

    layout_preset = display['layout_preset'] if display['layout_preset'] else 'fullscreen'
    zone_count = LAYOUT_PRESETS.get(layout_preset, {'zones': 1})['zones']
    return render_template(
        'display.html',
        slug=slug,
        layout_preset=layout_preset,
        zone_count=zone_count,
        preview_user_id=preview_user_id,
        preview_weekday=preview_weekday,
        preview_week=preview_week,
        preview_label=preview_label,
    )


def _media_to_item(media, display, spread_mode='none'):
    """Serialize a media item for the display API (used in both single and playlist mode)."""
    item = {'content_type': media['content_type'], 'original_name': media['original_name']}
    if media['content_type'] == 'pdf':
        if spread_mode in ('paired', 'book'):
            renders = get_pdf_spread_renders(media['id'], display['id'], spread_mode)
            if not renders:
                try:
                    renders = _ensure_pdf_spreads(media['id'], display['id'], spread_mode)
                except Exception as exc:
                    print(f'[PDF] On-Demand-Spread fehlgeschlagen (media={media["id"]}, mode={spread_mode}): {exc}')
                    renders = []
            if not renders:  # fall back to single pages if spreads could not be generated
                renders = get_pdf_renders(media['id'], display['id'])
        elif spread_mode == 'first_page':
            renders = get_pdf_renders(media['id'], display['id'])[:1]
        else:
            renders = get_pdf_renders(media['id'], display['id'])
        item['pages'] = [
            url_for('serve_render', display_id=display['id'], filename=r['render_filename'])
            for r in renders
        ]
    elif media['content_type'] == 'gallery':
        images = get_gallery_images(media['id'])
        item['pages'] = [
            url_for('serve_upload', filename=img['filename'])
            for img in images
        ]
    elif media['content_type'] in ('image', 'video'):
        item['url'] = url_for('serve_upload', filename=media['filename'])
        if media['content_type'] == 'video':
            item['video_fit'] = display['video_fit'] or 'contain'
    else:  # youtube, url
        item['url'] = media['url']
        if media['content_type'] == 'url':
            item['scale_to_fit'] = bool(media['scale_to_fit'])
    return item


def _effective_user_for_zone(display_id, zone_index, override_user_id=None):
    """Return today's scheduled user_id (or override_user_id in preview mode)
    if permitted for zone_index, else 0 (Admin)."""
    if override_user_id is not None:
        scheduled_uid = override_user_id
    else:
        today_wd = datetime.now().weekday()
        scheduled_uid = get_scheduled_user_for_display(display_id, today_wd)
    if scheduled_uid > 0 and has_user_zone_permission(scheduled_uid, display_id, zone_index):
        return scheduled_uid
    return 0


def _effective_ticker_text(display, override_user_id=None):
    """Return active ticker text for a display.
    Admin ticker (user_id=0) always takes priority over user tickers;
    if empty, falls back to today's scheduled user's (or preview user's) ticker."""
    if not display['ticker_enabled']:
        return ''
    admin_text = get_display_ticker(display['id'], 0).strip()
    if admin_text:
        return admin_text
    if override_user_id is not None:
        scheduled_uid = override_user_id
    else:
        today_wd = datetime.now().weekday()
        scheduled_uid = get_scheduled_user_for_display(display['id'], today_wd)
    if scheduled_uid > 0:
        return get_display_ticker(display['id'], scheduled_uid).strip()
    return ''


def _display_chrome_payload(display, override_user_id=None):
    """Header & footer ticker fields shared by display_api and zone_api."""
    logo_file = (display['header_logo'] or '').strip() if 'header_logo' in display.keys() else ''
    return {
        'header_enabled': bool(display['header_enabled']),
        'header_title': display['header_title'] or '',
        'header_show_clock': bool(display['header_show_clock']),
        'header_logo_url': url_for('serve_upload', filename=logo_file) if logo_file else '',
        'ticker_enabled': bool(display['ticker_enabled']),
        'ticker_text': _effective_ticker_text(display, override_user_id=override_user_id),
        'ticker_speed': display['ticker_speed'] or 60,
    }


def _serialize_playlist(playlist, display):
    items = []
    for pi in playlist:
        media = get_media(pi['media_id'])
        if not media:
            continue
        item = _media_to_item(media, display, pi['spread_mode'])
        item['duration'] = pi['duration']
        items.append(item)
    return items


@app.route('/api/display/<slug>')
def display_api(slug):
    """API endpoint: current content info for a display."""
    display = get_display_by_slug(slug)
    if not display:
        return jsonify({'error': 'Display nicht gefunden'}), 404

    preview_user_id = _resolve_preview_override_user_id(display['id'])
    if preview_user_id is None:
        _record_display_heartbeat(display['id'])

    common = {
        'background_color': display['background_color'],
        'progress_indicator': display['progress_indicator'],
        'ambient_bg': bool(display['ambient_bg']),
        'version': APP_VERSION,
        'layout_preset': display['layout_preset'] or 'fullscreen',
        'burn_in_mode': display['burn_in_mode'] or 'off',
        'burn_in_interval': display['burn_in_interval'] or 60,
        'screen_wash_trigger': _manual_screen_wash_tokens.get(display['id'], 0),
        **_display_chrome_payload(display, override_user_id=preview_user_id),
    }

    # --- Playlist mode ---
    effective_uid = _effective_user_for_zone(display['id'], 0, override_user_id=preview_user_id)
    playlist = get_playlist_items(display['id'], user_id=effective_uid)
    if not playlist and effective_uid != 0:
        playlist = get_playlist_items(display['id'], user_id=0)
    if playlist:
        items = _serialize_playlist(playlist, display)
        if items:
            return jsonify({**common, 'mode': 'playlist', 'items': items})

    # --- Single item mode (Admin fallback only) ---
    selected_id = display['selected_media_id']
    media = get_newest_media(user_id=0) if selected_id == 0 else get_media(selected_id)
    if not media:
        return jsonify({**common, 'mode': 'empty', 'items': []})

    response = {
        **common,
        'cycle_interval': display['cycle_interval'],
        'video_fit': display['video_fit'] or 'contain',
        **_media_to_item(media, display),
    }
    return jsonify(response)


def _kiosk_config_payload(display):
    """Lightweight read-only kiosk configuration for firefox-kiosk.sh."""
    now = datetime.now()
    keys = display.keys()
    mode = (display['browser_restart_mode'] or 'off') if 'browser_restart_mode' in keys else 'off'
    restart_time = (display['browser_restart_time'] or '04:00') if 'browser_restart_time' in keys else '04:00'
    weekday = display['browser_restart_weekday'] if ('browser_restart_weekday' in keys and display['browser_restart_weekday'] is not None) else 6
    interval = (display['browser_restart_interval'] or 24) if 'browser_restart_interval' in keys else 24
    return {
        'display_id': display['id'],
        'slug': display['slug'],
        'browser_restart_mode': mode,
        'browser_restart_time': restart_time,
        'browser_restart_weekday': int(weekday),
        'browser_restart_interval': int(interval),
        'browser_restart_trigger': _manual_browser_restart_tokens.get(display['id'], 0),
        'server_time': now.strftime('%Y-%m-%d %H:%M:%S'),
        'server_date': now.strftime('%Y-%m-%d'),
        'server_hhmm': now.strftime('%H:%M'),
        'server_weekday': now.weekday(),
    }


@app.route('/api/kiosk')
def kiosk_config_default_api():
    """Kiosk configuration for the default (first) display."""
    displays = get_all_displays()
    if not displays:
        return jsonify({'error': 'Kein Display vorhanden'}), 404
    return jsonify(_kiosk_config_payload(displays[0]))


@app.route('/api/display/<slug>/kiosk')
def kiosk_config_api(slug):
    """Kiosk configuration (browser restart schedule & manual trigger) for a display."""
    display = get_display_by_slug(slug)
    if not display:
        return jsonify({'error': 'Display nicht gefunden'}), 404
    return jsonify(_kiosk_config_payload(display))


@app.route('/api/display/<slug>/zone/<int:zone_index>/current')
def zone_api(slug, zone_index):
    """API endpoint: current content info for a specific zone of a display."""
    display = get_display_by_slug(slug)
    if not display:
        return jsonify({'error': 'Display nicht gefunden'}), 404

    preset = display['layout_preset'] or 'fullscreen'
    if preset == 'fullscreen' and zone_index == 0:
        return display_api(slug)

    zone = get_zone_by_display_and_index(display['id'], zone_index)

    # Fallback: zone 0 with no zone record uses display-level settings (backward compat)
    if not zone and zone_index == 0:
        return display_api(slug)
    if not zone:
        return jsonify({'error': 'Zone nicht gefunden'}), 404

    preview_user_id = _resolve_preview_override_user_id(display['id'])
    if preview_user_id is None:
        _record_display_heartbeat(display['id'])

    common = {
        'background_color': display['background_color'],
        'progress_indicator': display['progress_indicator'],
        'ambient_bg': bool(display['ambient_bg']),
        'version': APP_VERSION,
        'layout_preset': display['layout_preset'] or 'fullscreen',
        'burn_in_mode': display['burn_in_mode'] or 'off',
        'burn_in_interval': display['burn_in_interval'] or 60,
        'screen_wash_trigger': _manual_screen_wash_tokens.get(display['id'], 0),
        **_display_chrome_payload(display, override_user_id=preview_user_id),
    }

    # Playlist mode
    effective_uid = _effective_user_for_zone(display['id'], zone_index, override_user_id=preview_user_id)
    playlist = get_zone_playlist_items(zone['id'], user_id=effective_uid)
    if not playlist and effective_uid != 0:
        playlist = get_zone_playlist_items(zone['id'], user_id=0)
    if playlist:
        items = _serialize_playlist(playlist, display)
        if items:
            return jsonify({**common, 'mode': 'playlist', 'items': items})

    # Single item mode (Admin fallback only)
    selected_id = zone['selected_media_id']
    media = get_newest_media(user_id=0) if selected_id == 0 else get_media(selected_id)
    if not media:
        return jsonify({**common, 'mode': 'empty', 'items': []})

    response = {
        **common,
        'cycle_interval': zone['cycle_interval'],
        'video_fit': display['video_fit'] or 'contain',
        **_media_to_item(media, display),
    }
    return jsonify(response)


@app.route('/api/current-pdf')
def current_pdf_legacy():
    """Backwards-compatible API: proxies to first display's API."""
    displays = get_all_displays()
    if not displays:
        return jsonify({'error': 'Keine Anzeige konfiguriert'}), 404
    return display_api(displays[0]['slug'])


@app.route('/api/render-jobs')
@login_required
def api_render_jobs():
    """Return active/recent render jobs visible to the current user."""
    if current_user.is_admin:
        return jsonify(render_jobs)
    visible = {}
    for mid, job in render_jobs.items():
        media = get_media(mid)
        if media and media['user_id'] == current_user.db_id:
            visible[mid] = job
    return jsonify(visible)


@app.route('/uploads/<filename>')
def serve_upload(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route('/renders/<int:display_id>/<filename>')
def serve_render(display_id, filename):
    render_dir = os.path.join(RENDERS_FOLDER, str(display_id))
    return send_from_directory(render_dir, filename)


@app.route('/proxy')
def proxy():
    """Fetch a website server-side and strip X-Frame-Options/CSP headers for iframe embedding.
    Security: only whitelisted URLs (registered url-type media items) are proxied."""
    url = request.args.get('url', '').strip()
    if not url or not url.startswith(('http://', 'https://')):
        abort(400)

    # Whitelist check: only proxy URLs that exist as url-type media items
    if not get_url_media_by_url(url):
        abort(403)

    try:
        resp = http_requests.get(url, timeout=15, headers={
            'User-Agent': 'Mozilla/5.0 (compatible; Infoboard/1.0)'
        })
    except http_requests.RequestException:
        abort(502)

    ct = resp.headers.get('content-type', 'text/html')

    # For HTML: inject <base href>, cookie-hiding CSS, and optionally scale-to-fit JS
    if 'text/html' in ct:
        try:
            cookie_css = f'<style>{open(COOKIE_HIDE_CSS_FILE).read()}</style>'
        except OSError:
            cookie_css = ''
        scale_js = PROXY_SCALE_JS if request.args.get('scale') == 'fit' else ''
        inject = f'<base href="{url}">' + cookie_css + scale_js
        html = resp.text
        if re.search(r'<head', html, re.IGNORECASE):
            html = re.sub(r'(<head[^>]*>)', lambda m: m.group(1) + inject,
                          html, count=1, flags=re.IGNORECASE)
        else:
            html = inject + html
        content = html.encode('utf-8', errors='replace')
        ct = 'text/html; charset=utf-8'
    else:
        content = resp.content

    # Forward headers, stripping hop-by-hop headers (forbidden in WSGI per PEP 3333)
    # and headers that block iframe embedding or conflict with Flask response handling
    skip = {
        # Hop-by-hop (connection-layer, must not be forwarded)
        'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
        'te', 'trailers', 'transfer-encoding', 'upgrade',
        # Proxy-specific
        'x-frame-options', 'content-encoding', 'content-length',
    }
    headers = {}
    for key, value in resp.headers.items():
        k = key.lower()
        if k in skip:
            continue
        if k == 'content-security-policy':
            # Remove frame-ancestors directive only; keep the rest of CSP intact
            value = re.sub(r'frame-ancestors\s+[^;]*;?\s*', '', value, flags=re.IGNORECASE).strip('; ')
            if not value:
                continue
        headers[key] = value
    headers['Content-Type'] = ct

    return Response(content, status=resp.status_code, headers=headers)


# ---------- Auth ----------

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('admin'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        if username == config.admin_username and verify_password(password):
            login_user(User(f'admin:{config.admin_username}', 0, config.admin_username, 'Administrator', role='admin'))
            log_action('auth', 'login', details='Erfolgreich angemeldet', target=config.admin_username, actor='Administrator', actor_user_id=0)
            return redirect(url_for('admin'))
        db_user = get_user_by_username(username)
        if db_user and bcrypt.checkpw(password.encode('utf-8'), db_user['password_hash'].encode('utf-8')):
            login_user(User(f'user:{db_user["id"]}', db_user['id'], db_user['username'], db_user['display_name'], role=db_user['role']))
            log_action('auth', 'login', details='Erfolgreich angemeldet', target=db_user['username'], actor=f'{db_user["display_name"]} (@{db_user["username"]})', actor_user_id=db_user['id'])
            return redirect(url_for('admin'))
        log_action('auth', 'login_failed', details=f'Fehlgeschlagener Anmeldeversuch für „{username or "(leer)"}“', target=username, level='warning', actor='Anonym')
        flash('Ungültiger Benutzername oder Passwort', 'error')

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    log_action('auth', 'logout', details='Abgemeldet', target=current_user.username)
    logout_user()
    return redirect(url_for('login'))


# ---------- Admin ----------

@app.route('/admin')
@login_required
def admin():
    page = max(1, request.args.get('page', 1, type=int))
    per_page = request.args.get('per_page', 15, type=int)
    if per_page not in (15, 30, 50):
        per_page = 15

    is_admin = current_user.is_admin
    displays = get_all_displays()

    media_q = request.args.get('media_q', '').strip()
    media_type = request.args.get('media_type', '').strip()
    if media_type not in ('pdf', 'image', 'gallery', 'video', 'youtube', 'url'):
        media_type = ''
    media_protected = request.args.get('media_protected', '').strip()
    if media_protected not in ('0', '1'):
        media_protected = ''
    protected_flag = True if media_protected == '1' else (False if media_protected == '0' else None)
    media_usage = request.args.get('media_usage', '').strip()
    if media_usage not in ('active', 'unused'):
        media_usage = ''

    valid_sorts = ('name', 'type', 'owner', 'date', 'size') if is_admin else ('name', 'type', 'date', 'size')
    media_sort = request.args.get('media_sort', 'date').strip()
    if media_sort not in valid_sorts:
        media_sort = 'date'
    media_dir = 'asc' if request.args.get('media_dir', 'desc').strip().lower() == 'asc' else 'desc'

    today_weekday = datetime.now().weekday()
    default_today_user_id = 0

    if is_admin:
        users = get_all_users()
        users_by_id = {u['id']: u for u in users}
        if displays:
            scheduled_today = get_scheduled_user_for_display(displays[0]['id'], today_weekday)
            if scheduled_today in users_by_id:
                default_today_user_id = scheduled_today
        if 'view_user' in request.args:
            view_user_id = request.args.get('view_user', 0, type=int)
            if view_user_id not in users_by_id:
                view_user_id = 0
        else:
            view_user_id = default_today_user_id
        target_user_id = view_user_id

        media_owner = request.args.get('media_owner', '').strip()
        if media_owner == '-1':
            media_filter_user_id = -1
        elif media_owner == '0':
            media_filter_user_id = 0
        elif media_owner.isdigit() and int(media_owner) in users_by_id:
            media_filter_user_id = int(media_owner)
        else:
            media_owner = ''
            media_filter_user_id = None

        total_media_unfiltered = get_media_count()
        total_media = get_media_count(
            user_id=media_filter_user_id, search=media_q,
            content_type=media_type or None, protected=protected_flag,
            usage=media_usage or None
        )
        total_pages = max(1, (total_media + per_page - 1) // per_page) if total_media else 0
        if total_pages and page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page
        media_list = get_all_media(
            limit=per_page, offset=offset, user_id=media_filter_user_id,
            search=media_q, content_type=media_type or None,
            protected=protected_flag, sort_by=media_sort, sort_dir=media_dir,
            usage=media_usage or None
        )
        all_media = get_all_media(user_id=target_user_id, include_shared=True) if target_user_id > 0 else get_all_media()
    else:
        users = []
        users_by_id = {}
        view_user_id = current_user.db_id
        target_user_id = current_user.db_id
        media_owner = ''

        total_media_unfiltered = get_media_count(user_id=current_user.db_id, include_shared=True)
        total_media = get_media_count(
            user_id=current_user.db_id, search=media_q,
            content_type=media_type or None, protected=protected_flag, include_shared=True,
            usage=media_usage or None
        )
        total_pages = max(1, (total_media + per_page - 1) // per_page) if total_media else 0
        if total_pages and page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page
        media_list = get_all_media(
            limit=per_page, offset=offset, user_id=current_user.db_id,
            search=media_q, content_type=media_type or None,
            protected=protected_flag, sort_by=media_sort, sort_dir=media_dir,
            include_shared=True, usage=media_usage or None
        )
        all_media = get_all_media(user_id=current_user.db_id, include_shared=True)

    media_filters_active = bool(media_q or media_type or media_owner or media_protected or media_usage)

    # For each display, resolve what's currently showing (Admin fallback)
    display_current = {}
    for d in displays:
        sid = d['selected_media_id']
        display_current[d['id']] = get_newest_media(user_id=0) if sid == 0 else get_media(sid)

    auto_cleanup_enabled = get_setting('auto_cleanup_enabled', 'true')
    auto_cleanup_days = int(get_setting('auto_cleanup_days', '180'))

    display_schedules = {d['id']: get_display_schedule(d['id']) for d in displays}
    display_power_schedules = {d['id']: get_display_power_schedule(d['id']) for d in displays}
    display_power_next = {
        d['id']: get_next_power_times(
            display_power_schedules[d['id']],
            paused_until=d['power_schedule_paused_until'],
            paused_from=d['power_schedule_paused_from'] if 'power_schedule_paused_from' in d.keys() else '',
        )
        for d in displays
    }
    display_power_statuses = cec_scheduler.get_power_statuses()
    display_heartbeats = {d['id']: _format_display_heartbeat(d['id']) for d in displays}
    cec_device_owners = {d['cec_device']: d for d in displays if d['cec_device']}
    now_dt = datetime.now()
    server_time_str = now_dt.strftime('%H:%M')
    today_iso = now_dt.strftime('%Y-%m-%d')
    user_zone_perms = {
        u['id']: {d['id']: get_user_zone_permissions(u['id'], d['id']) for d in displays}
        for u in users
    }

    target_zone_perms = {}
    for d in displays:
        if target_user_id > 0:
            target_zone_perms[d['id']] = get_user_zone_permissions(target_user_id, d['id'])
        else:
            zone_cnt = LAYOUT_PRESETS.get(d['layout_preset'] or 'fullscreen', {'zones': 1})['zones']
            target_zone_perms[d['id']] = set(range(zone_cnt))

    user_display_weekdays = {
        d['id']: get_user_weekdays_for_display(target_user_id, d['id']) if target_user_id > 0 else []
        for d in displays
    }

    display_playlists = {
        d['id']: get_playlist_items(d['id'], user_id=target_user_id)
        for d in displays
    }

    display_tickers = {
        d['id']: get_display_ticker(d['id'], target_user_id)
        for d in displays
    }
    display_admin_tickers = {
        d['id']: get_display_ticker(d['id'], 0)
        for d in displays
    }
    display_effective_tickers = {
        d['id']: _effective_ticker_text(d)
        for d in displays
    }

    youtube_params = {
        item['id']: parse_youtube_params(item['url'])
        for item in media_list
        if item['content_type'] == 'youtube' and item['url']
    }

    pdf_media_page_counts = get_all_pdf_page_counts()  # {media_id: page_count} for media library
    media_usage_counts = get_media_usage_counts()      # {media_id: playlist_entry_count}

    gallery_source = get_all_media() if is_admin else all_media
    gallery_images_map = {
        item['id']: get_gallery_images(item['id'])
        for item in gallery_source
        if item['content_type'] == 'gallery'
    }
    gallery_image_counts = {mid: len(imgs) for mid, imgs in gallery_images_map.items()}

    display_thumbnails = {}
    for d in displays:
        if 0 in target_zone_perms[d['id']]:
            playlist = display_playlists[d['id']]
            if playlist:
                first_media = get_media(playlist[0]['media_id'])
                thumb = get_thumbnail_url(first_media, d['id'], gallery_images_map)
            elif target_user_id == 0:
                thumb = get_thumbnail_url(display_current.get(d['id']), d['id'], gallery_images_map)
            else:
                thumb = None
        else:
            thumb = None
        display_thumbnails[d['id']] = thumb

    display_zones = {d['id']: get_zones_for_display(d['id']) for d in displays}
    zone_playlists = {}
    for d in displays:
        for zone in display_zones[d['id']]:
            zone_playlists[zone['id']] = get_zone_playlist_items(zone['id'], user_id=target_user_id)

    pdf_page_counts = {}
    for d in displays:
        counts = {
            pi['media_id']: get_pdf_page_count(pi['media_id'], d['id'])
            for pi in display_playlists[d['id']]
            if pi['content_type'] == 'pdf'
        }
        for zone in display_zones[d['id']]:
            for pi in zone_playlists[zone['id']]:
                if pi['content_type'] == 'pdf' and pi['media_id'] not in counts:
                    counts[pi['media_id']] = get_pdf_page_count(pi['media_id'], d['id'])
        pdf_page_counts[d['id']] = counts

    zone_thumbnails = {}
    for d in displays:
        for zone in display_zones[d['id']]:
            if zone['zone_index'] in target_zone_perms[d['id']]:
                zpl = zone_playlists.get(zone['id'], [])
                if zpl:
                    first_media = get_media(zpl[0]['media_id'])
                    zone_thumbnails[zone['id']] = get_thumbnail_url(first_media, d['id'], gallery_images_map)
                else:
                    zone_thumbnails[zone['id']] = None
            else:
                zone_thumbnails[zone['id']] = None

    display_preview_labels = {}
    display_preview_start_weekday = {}
    for d in displays:
        next_date = _next_preview_date(
            display_schedules[d['id']],
            display_power_schedules[d['id']],
            target_user_id,
        )
        if next_date:
            wd_idx, wd_name, date_str = next_date
            display_preview_labels[d['id']] = f'Vorschau für {wd_name}, den {date_str}'
            display_preview_start_weekday[d['id']] = wd_idx
        else:
            display_preview_labels[d['id']] = 'Vorschau (kein Tag zugewiesen)'
            display_preview_start_weekday[d['id']] = None

    display_preview_slots = {
        d['id']: _build_display_preview_slots(
            d,
            target_user_id,
            zones=display_zones[d['id']],
            display_playlist=display_playlists[d['id']],
            zone_playlists=zone_playlists,
            permitted=target_zone_perms[d['id']],
            current_media=display_current.get(d['id']),
            gallery_images_map=gallery_images_map,
        )
        for d in displays
    }

    default_thumb_display_id = displays[0]['id'] if displays else 0
    media_thumbnails = {}
    for item in all_media:
        media_thumbnails[item['id']] = get_thumbnail_url(item, default_thumb_display_id, gallery_images_map)
    for item in media_list:
        if item['id'] not in media_thumbnails:
            media_thumbnails[item['id']] = get_thumbnail_url(item, default_thumb_display_id, gallery_images_map)
    for d in displays:
        for pi in display_playlists[d['id']]:
            if pi['media_id'] not in media_thumbnails:
                media_thumbnails[pi['media_id']] = get_thumbnail_url(get_media(pi['media_id']), d['id'], gallery_images_map)
        for zone in display_zones[d['id']]:
            for pi in zone_playlists[zone['id']]:
                if pi['media_id'] not in media_thumbnails:
                    media_thumbnails[pi['media_id']] = get_thumbnail_url(get_media(pi['media_id']), d['id'], gallery_images_map)

    picker_media = [
        {
            'id': item['id'],
            'name': item['original_name'],
            'content_type': item['content_type'],
            'thumb': media_thumbnails.get(item['id']),
            'shared': item['user_id'] == -1,
            'page_count': pdf_media_page_counts.get(item['id'], 0) if item['content_type'] == 'pdf' else 0,
            'image_count': gallery_image_counts.get(item['id'], 0) if item['content_type'] == 'gallery' else 0,
        }
        for item in all_media
    ]

    return render_template(
        'admin.html',
        is_admin=is_admin,
        users=users,
        users_by_id=users_by_id,
        view_user_id=view_user_id,
        default_today_user_id=default_today_user_id,
        target_user_id=target_user_id,
        weekdays=WEEKDAYS,
        weekdays_short=WEEKDAYS_SHORT,
        today_weekday=today_weekday,
        today_iso=today_iso,
        server_time_str=server_time_str,
        display_schedules=display_schedules,
        display_power_schedules=display_power_schedules,
        display_power_next=display_power_next,
        display_power_statuses=display_power_statuses,
        display_heartbeats=display_heartbeats,
        cec_device_options=CEC_DEVICE_OPTIONS,
        cec_device_labels=CEC_DEVICE_LABELS,
        cec_device_owners=cec_device_owners,
        cec_available=is_cec_available(),
        cec_detected_devices=get_detected_cec_devices(),
        cec_device_probe=probe_cec_devices() if is_admin else {},
        cec_last_events=cec_scheduler.get_last_events(),
        user_zone_perms=user_zone_perms,
        target_zone_perms=target_zone_perms,
        user_display_weekdays=user_display_weekdays,
        displays=displays,
        display_current=display_current,
        display_playlists=display_playlists,
        display_thumbnails=display_thumbnails,
        media_thumbnails=media_thumbnails,
        picker_media=picker_media,
        all_media=all_media,
        media_list=media_list,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
        total_media=total_media,
        total_media_unfiltered=total_media_unfiltered,
        media_q=media_q,
        media_type=media_type,
        media_owner=media_owner,
        media_protected=media_protected,
        media_usage=media_usage,
        media_sort=media_sort,
        media_dir=media_dir,
        media_filters_active=media_filters_active,
        auto_cleanup_enabled=auto_cleanup_enabled,
        auto_cleanup_days=auto_cleanup_days,
        youtube_params=youtube_params,
        gallery_images_map=gallery_images_map,
        gallery_image_counts=gallery_image_counts,
        pdf_page_counts=pdf_page_counts,
        pdf_media_page_counts=pdf_media_page_counts,
        media_usage_counts=media_usage_counts,
        layout_presets=LAYOUT_PRESETS,
        display_zones=display_zones,
        zone_playlists=zone_playlists,
        zone_thumbnails=zone_thumbnails,
        display_preview_slots=display_preview_slots,
        display_preview_labels=display_preview_labels,
        display_preview_start_weekday=display_preview_start_weekday,
        display_tickers=display_tickers,
        display_admin_tickers=display_admin_tickers,
        display_effective_tickers=display_effective_tickers,
        log_status=log_writer.get_status() if is_admin else None,
        log_categories=LOG_CATEGORIES,
    )


# --- Display management ---

@app.route('/admin/display/create', methods=['POST'])
@admin_required
def create_display_route():
    name = request.form.get('name', '').strip()
    slug = request.form.get('slug', '').strip().lower()
    width = request.form.get('width', type=int)
    height = request.form.get('height', type=int)

    if not name or not slug or not width or not height:
        flash('Alle Felder sind erforderlich', 'error')
        return redirect(url_for('admin'))

    if not re.match(r'^[a-z0-9][a-z0-9-]*$', slug):
        flash('URL-Kürzel darf nur Kleinbuchstaben, Ziffern und Bindestriche enthalten', 'error')
        return redirect(url_for('admin'))

    if get_display_by_slug(slug):
        flash(f'URL-Kürzel "{slug}" ist bereits vergeben', 'error')
        return redirect(url_for('admin'))

    display_id = create_display(name, slug, width, height)
    log_action('display', 'display_create', details=f'Neues Display ({width}×{height} px, Slug: {slug}) erstellt', target=name)
    display = get_display(display_id)

    # Render all existing PDFs for this new display
    errors = []
    for media in get_all_pdf_media():
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], media['filename'])
        if os.path.exists(filepath):
            try:
                render_pdf_for_display(filepath, media['id'], display)
            except RuntimeError as e:
                errors.append(f'{media["original_name"]}: {e}')

    if errors:
        flash(f'Display "{name}" erstellt. Render-Fehler: ' + '; '.join(errors), 'error')
    else:
        flash(f'Display "{name}" erfolgreich erstellt', 'success')

    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/settings', methods=['POST'])
@admin_required
def update_display_settings(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    section = request.form.get('settings_section', 'all').strip().lower()
    if section not in ('all', 'general', 'appearance'):
        section = 'all'
    save_general = section in ('all', 'general')
    save_appearance = section in ('all', 'appearance')

    errors = []
    updates = {}
    resolution_changed = False
    pending_logo_bytes = None
    pending_logo_ext = ''
    remove_header_logo = False
    old_header_logo = (display['header_logo'] or '').strip() if 'header_logo' in display.keys() else ''
    header_logo = old_header_logo

    name = display['name']
    width = display['width']
    height = display['height']

    if save_general:
        name = request.form.get('name', '').strip()
        width = request.form.get('width', type=int)
        height = request.form.get('height', type=int)
        cycle_interval = request.form.get('cycle_interval', type=int)
        burn_in_mode = request.form.get('burn_in_mode', 'off').strip()
        burn_in_interval = request.form.get('burn_in_interval', type=int) or display['burn_in_interval'] or 60
        browser_restart_mode = request.form.get('browser_restart_mode', 'off').strip()
        raw_restart_time = request.form.get('browser_restart_time', '').strip()
        existing_restart_time = (display['browser_restart_time'] or '04:00') if 'browser_restart_time' in display.keys() else '04:00'
        existing_restart_weekday = display['browser_restart_weekday'] if ('browser_restart_weekday' in display.keys() and display['browser_restart_weekday'] is not None) else 6
        existing_restart_interval = (display['browser_restart_interval'] or 24) if 'browser_restart_interval' in display.keys() else 24

        browser_restart_time = existing_restart_time
        if raw_restart_time:
            try:
                browser_restart_time = normalize_time_str(raw_restart_time) or existing_restart_time
            except ValueError:
                errors.append('Ungültige Uhrzeit für Browser-Neustart (erwartet HH:MM)')

        raw_restart_weekday = request.form.get('browser_restart_weekday')
        if raw_restart_weekday is not None and raw_restart_weekday != '':
            try:
                browser_restart_weekday = int(raw_restart_weekday)
            except ValueError:
                browser_restart_weekday = -1
        else:
            browser_restart_weekday = existing_restart_weekday

        browser_restart_interval = request.form.get('browser_restart_interval', type=int) or existing_restart_interval

        if not name:
            errors.append('Name darf nicht leer sein')
        if not width or width < 1:
            errors.append('Ungültige Breite')
        if not height or height < 1:
            errors.append('Ungültige Höhe')
        if not cycle_interval or cycle_interval < 1:
            errors.append('Ungültige Standard-Dauer')
        if burn_in_mode not in ('off', 'shift', 'standard'):
            errors.append('Ungültiger Burn-In-Schutz-Modus')
        if not burn_in_interval or burn_in_interval < 10 or burn_in_interval > 1440:
            errors.append('Ungültiges Screen-Wash-Intervall (10–1440 Minuten)')
        if browser_restart_mode not in ('off', 'daily', 'weekly', 'interval'):
            errors.append('Ungültiger Modus für Browser-Neustart')
        if browser_restart_weekday < 0 or browser_restart_weekday > 6:
            errors.append('Ungültiger Wochentag für Browser-Neustart')
        if not browser_restart_interval or browser_restart_interval < 1 or browser_restart_interval > 720:
            errors.append('Ungültiges Browser-Neustart-Intervall (1–720 Stunden)')

        updates.update(
            name=name,
            width=width,
            height=height,
            cycle_interval=cycle_interval,
            burn_in_mode=burn_in_mode,
            burn_in_interval=burn_in_interval,
            browser_restart_mode=browser_restart_mode,
            browser_restart_time=browser_restart_time,
            browser_restart_weekday=browser_restart_weekday,
            browser_restart_interval=browser_restart_interval,
        )

    if save_appearance:
        background_color = request.form.get('background_color', '').strip()
        progress_indicator = request.form.get('progress_indicator', '').strip()
        ambient_bg = 1 if request.form.get('ambient_bg') else 0

        header_enabled = 1 if request.form.get('header_enabled') else 0
        if header_enabled:
            header_title = request.form.get('header_title', '').strip()[:160]
            header_show_clock = 1 if request.form.get('header_show_clock') else 0
            remove_header_logo = bool(request.form.get('remove_header_logo'))
            logo_upload = request.files.get('header_logo')
        else:
            header_title = display['header_title'] or ''
            header_show_clock = display['header_show_clock']
            logo_upload = None
        ticker_enabled = 1 if request.form.get('ticker_enabled') else 0
        ticker_speed = request.form.get('ticker_speed', type=int) or display['ticker_speed'] or 60

        if logo_upload and logo_upload.filename:
            ext = logo_upload.filename.rsplit('.', 1)[-1].lower() if '.' in logo_upload.filename else ''
            if ext not in LOGO_EXTENSIONS:
                errors.append('Ungültiges Logo-Format (erlaubt: PNG, SVG, JPG, WebP, GIF)')
            else:
                raw = logo_upload.read(MAX_LOGO_SIZE_BYTES + 1)
                if not raw:
                    errors.append('Logo-Datei ist leer')
                elif len(raw) > MAX_LOGO_SIZE_BYTES:
                    errors.append('Logo-Datei ist zu groß (maximal 5 MB)')
                else:
                    pending_logo_bytes = raw
                    pending_logo_ext = ext
                    remove_header_logo = False

        if not (background_color and len(background_color) == 7 and background_color.startswith('#')):
            errors.append('Ungültige Hintergrundfarbe')
        if progress_indicator not in ('progress', 'subtle', 'countdown', 'none'):
            errors.append('Ungültige Fortschrittsanzeige')
        if ticker_speed not in (40, 60, 90):
            errors.append('Ungültige Ticker-Geschwindigkeit')

        updates.update(
            background_color=background_color,
            progress_indicator=progress_indicator,
            ambient_bg=ambient_bg,
            header_enabled=header_enabled,
            header_title=header_title,
            header_show_clock=header_show_clock,
            ticker_enabled=ticker_enabled,
            ticker_speed=ticker_speed,
        )

    if errors:
        for e in errors:
            flash(e, 'error')
        return redirect(url_for('admin'))

    if save_general:
        resolution_changed = (width != display['width'] or height != display['height'])

    logo_log_note = ''
    if save_appearance:
        if pending_logo_bytes is not None:
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            new_logo_filename = f'logo_{uuid.uuid4()}.{pending_logo_ext}'
            logo_path = os.path.join(app.config['UPLOAD_FOLDER'], new_logo_filename)
            with open(logo_path, 'wb') as f:
                f.write(pending_logo_bytes)
            if old_header_logo:
                _delete_upload_file(old_header_logo)
            header_logo = new_logo_filename
            logo_log_note = ', Kopfzeilen-Logo aktualisiert'
        elif remove_header_logo and old_header_logo:
            _delete_upload_file(old_header_logo)
            header_logo = ''
            logo_log_note = ', Kopfzeilen-Logo entfernt'
        updates['header_logo'] = header_logo

    update_display(display_id, **updates)

    if resolution_changed:
        display = get_display(display_id)
        render_errors = []
        for media in get_all_pdf_media():
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], media['filename'])
            if os.path.exists(filepath):
                try:
                    render_pdf_for_display(filepath, media['id'], display)
                except RuntimeError as e:
                    render_errors.append(f'{media["original_name"]}: {e}')
        if render_errors:
            flash('Einstellungen gespeichert. Render-Fehler: ' + '; '.join(render_errors), 'error')
        else:
            flash('Einstellungen gespeichert, PDFs für neue Auflösung neu gerendert', 'success')
    elif section == 'appearance':
        flash('Darstellung gespeichert', 'success')
    else:
        flash('Einstellungen gespeichert', 'success')

    if section == 'appearance':
        log_action('display', 'display_settings_update', details=f'Display-Darstellung gespeichert{logo_log_note}', target=name)
    else:
        log_action('display', 'display_settings_update', details=f'Display-Einstellungen gespeichert ({width}×{height} px{logo_log_note})', target=name)
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/ticker', methods=['POST'])
@login_required
def update_display_ticker_route(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    if current_user.is_admin:
        target_uid = request.form.get('user_id', 0, type=int) or 0
        if target_uid > 0 and not get_user(target_uid):
            flash('Benutzer nicht gefunden', 'error')
            return redirect(url_for('admin'))
    else:
        target_uid = current_user.db_id

    ticker_text = request.form.get('ticker_text', '').strip()[:1000]
    set_display_ticker(display_id, target_uid, ticker_text)
    log_action('display', 'ticker_update', details=('Lauftext aktualisiert' if ticker_text else 'Lauftext geleert'), target=display['name'])

    if ticker_text:
        flash(f'Ticker für „{display["name"]}“ gespeichert', 'success')
    else:
        flash(f'Ticker für „{display["name"]}“ geleert', 'success')

    if current_user.is_admin:
        return redirect(url_for('admin', view_user=target_uid))
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/screen-wash', methods=['POST'])
@admin_required
def trigger_display_screen_wash(display_id):
    display = get_display(display_id)
    if not display:
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({'ok': False, 'error': 'Display nicht gefunden'}), 404
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    token = time.time()
    _manual_screen_wash_tokens[display_id] = token
    log_action('display', 'screen_wash', details='Manueller Screen-Wash ausgelöst', target=display['name'])
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'trigger': token})
    flash(f'Screen-Wash für „{display["name"]}“ ausgelöst.', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/browser-restart', methods=['POST'])
@admin_required
def trigger_display_browser_restart(display_id):
    display = get_display(display_id)
    if not display:
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({'ok': False, 'error': 'Display nicht gefunden'}), 404
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    token = time.time()
    _manual_browser_restart_tokens[display_id] = token
    log_action('display', 'browser_restart', details='Manueller Browser-Neustart ausgelöst', target=display['name'])
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'trigger': token})
    flash(f'Browser-Neustart für „{display["name"]}“ ausgelöst.', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/delete', methods=['POST'])
@admin_required
def delete_display_route(display_id):
    displays = get_all_displays()
    if len(displays) <= 1:
        flash('Das letzte Display kann nicht gelöscht werden', 'error')
        return redirect(url_for('admin'))
    disp = get_display(display_id)
    disp_name = disp['name'] if disp else f'Display #{display_id}'

    # Clean up render files (single pages + spreads)
    render_filenames = (
        delete_pdf_renders_for_display(display_id) +
        delete_pdf_spread_renders_for_display(display_id)
    )
    render_dir = os.path.join(RENDERS_FOLDER, str(display_id))
    for fname in render_filenames:
        path = os.path.join(render_dir, fname)
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    if disp and 'header_logo' in disp.keys() and disp['header_logo']:
        _delete_upload_file(disp['header_logo'])

    delete_display(display_id)
    log_action('display', 'display_delete', details='Display gelöscht', target=disp_name, level='warning')
    flash('Display gelöscht', 'success')
    return redirect(url_for('admin'))



@app.route('/admin/display/<int:display_id>/playlist/add', methods=['POST'])
@login_required
def playlist_add(display_id):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    disp = get_display(display_id)
    if not disp:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Display nicht gefunden'}), 404
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))
    target_uid = _resolve_playlist_user_id(display_id, 0)
    media_id = request.form.get('media_id', type=int)
    default_dur = disp['cycle_interval'] or 10
    duration = max(1, request.form.get('duration', default_dur, type=int))
    media = get_media(media_id) if media_id else None
    if not media or (not current_user.is_admin and media['user_id'] not in (current_user.db_id, -1)):
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Inhalt nicht gefunden'}), 404
        flash('Inhalt nicht gefunden', 'error')
        return redirect(url_for('admin'))
    new_id = add_playlist_item(display_id, media_id, duration, user_id=target_uid)
    log_action('playlist', 'playlist_add', details=f'„{media["original_name"]}“ ({duration} s) zur Vollbild-Playlist hinzugefügt', target=disp['name'] if disp else f'Display #{display_id}')
    if is_ajax:
        page_count = get_pdf_page_count(media_id, display_id) if media['content_type'] == 'pdf' else 0
        image_count = len(get_gallery_images(media_id)) if media['content_type'] == 'gallery' else 0
        thumb = get_thumbnail_url(media, display_id, {})
        preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
        return jsonify({
            'ok': True,
            'id': new_id,
            'media_id': media_id,
            'original_name': media['original_name'],
            'content_type': media['content_type'],
            'duration': duration,
            'page_count': page_count,
            'image_count': image_count,
            'thumb': thumb,
            'display_id': display_id,
            'preview_slots': preview_slots,
        })
    flash('Inhalt zur Playlist hinzugefügt', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/playlist/item/<int:item_id>/remove', methods=['POST'])
@login_required
def playlist_remove(display_id, item_id):
    target_uid = _resolve_playlist_user_id(display_id, 0)
    remove_playlist_item(item_id, display_id, user_id=target_uid)
    disp = get_display(display_id)
    log_action('playlist', 'playlist_remove', details=f'Eintrag #{item_id} aus Vollbild-Playlist entfernt', target=disp['name'] if disp else f'Display #{display_id}')
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
        return jsonify({'ok': True, 'display_id': display_id, 'preview_slots': preview_slots})
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/playlist/item/<int:item_id>/duration', methods=['POST'])
@login_required
def playlist_update_dur(display_id, item_id):
    target_uid = _resolve_playlist_user_id(display_id, 0)
    duration = request.form.get('duration', type=int)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if not duration or duration < 1:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Ungültige Dauer'}), 400
        flash('Ungültige Dauer', 'error')
        return redirect(url_for('admin'))
    update_playlist_item_duration(item_id, display_id, duration, user_id=target_uid)
    if is_ajax:
        return jsonify({'ok': True})
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/playlist/item/<int:item_id>/spread', methods=['POST'])
@login_required
def playlist_update_spread(display_id, item_id):
    target_uid = _resolve_playlist_user_id(display_id, 0)
    spread_mode = request.form.get('spread_mode', 'none')
    if spread_mode not in ('none', 'first_page', 'paired', 'book'):
        return jsonify({'ok': False}), 400
    update_playlist_item_spread_mode(item_id, display_id, spread_mode, user_id=target_uid)
    return jsonify({'ok': True})


@app.route('/admin/display/<int:display_id>/playlist/reorder', methods=['POST'])
@login_required
def playlist_reorder(display_id):
    target_uid = _resolve_playlist_user_id(display_id, 0)
    ordered_ids = (request.json or {}).get('order', [])
    reorder_playlist_items(display_id, ordered_ids, user_id=target_uid)
    disp = get_display(display_id)
    preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
    return jsonify({'ok': True, 'display_id': display_id, 'preview_slots': preview_slots})


@app.route('/admin/display/<int:display_id>/playlist/item/<int:item_id>/move/<direction>', methods=['POST'])
@login_required
def playlist_move_item(display_id, item_id, direction):
    if direction not in ('up', 'down'):
        abort(400)
    target_uid = _resolve_playlist_user_id(display_id, 0)
    move_playlist_item(item_id, display_id, -1 if direction == 'up' else 1, user_id=target_uid)
    return redirect(url_for('admin'))


@app.route('/admin/gallery/create', methods=['POST'])
@login_required
def gallery_create():
    name = request.form.get('name', '').strip()
    if not name:
        flash('Name darf nicht leer sein', 'error')
        return redirect(url_for('admin'))
    add_gallery(name, user_id=current_user.db_id)
    flash(f'Galerie "{name}" erstellt', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/gallery/<int:gallery_id>/upload', methods=['POST'])
@login_required
def gallery_upload(gallery_id):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    media = get_media(gallery_id)
    if not media or media['content_type'] != 'gallery' or not _can_access_media(media):
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Galerie nicht gefunden'}), 404
        flash('Galerie nicht gefunden', 'error')
        return redirect(url_for('admin'))

    files = request.files.getlist('files')
    uploaded = []
    for file in files:
        if not file.filename:
            continue
        ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
        if ext not in ('jpg', 'jpeg', 'png', 'gif', 'webp'):
            continue
        original_name = secure_filename(file.filename)
        unique_filename = f'{uuid.uuid4()}.{ext}'
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(filepath)
        file_size = os.path.getsize(filepath)
        new_id = add_gallery_image(gallery_id, unique_filename, original_name, file_size)
        uploaded.append({'id': new_id, 'filename': unique_filename, 'original_name': original_name})

    if is_ajax:
        return jsonify({'ok': True, 'images': uploaded})
    flash(f'{len(uploaded)} Bild(er) hochgeladen', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/gallery/<int:gallery_id>/image/<int:image_id>/remove', methods=['POST'])
@login_required
def gallery_remove_image(gallery_id, image_id):
    media = get_media(gallery_id)
    if not _can_access_media(media):
        abort(403)
    filename = remove_gallery_image(image_id, gallery_id)
    if filename:
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True})
    return redirect(url_for('admin'))


@app.route('/admin/gallery/<int:gallery_id>/image/reorder', methods=['POST'])
@login_required
def gallery_reorder_images(gallery_id):
    media = get_media(gallery_id)
    if not _can_access_media(media):
        abort(403)
    ordered_ids = (request.json or {}).get('order', [])
    reorder_gallery_images(gallery_id, ordered_ids)
    return jsonify({'ok': True})


@app.route('/admin/display/<int:display_id>/regenerate', methods=['POST'])
@admin_required
def regenerate_renders(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    errors = []
    count = 0
    for media in get_all_pdf_media():
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], media['filename'])
        if os.path.exists(filepath):
            try:
                render_pdf_for_display(filepath, media['id'], display)
                count += 1
            except RuntimeError as e:
                errors.append(f'{media["original_name"]}: {e}')

    if errors:
        flash(f'{count} PDF(s) gerendert. Fehler: ' + '; '.join(errors), 'error')
    else:
        flash(f'{count} PDF(s) für "{display["name"]}" erfolgreich neu gerendert', 'success')

    return redirect(url_for('admin'))


# --- Content management ---

@app.route('/admin/upload', methods=['POST'])
@login_required
def upload_file():
    files = [f for f in request.files.getlist('file') if f and f.filename]
    if not files:
        flash('Keine Datei ausgewählt', 'error')
        return redirect(url_for('admin'))

    owner_user_id = current_user.db_id
    if current_user.is_admin:
        raw_owner = request.form.get('owner_user_id', '').strip()
        if raw_owner:
            try:
                cand_owner = int(raw_owner)
                if cand_owner in (-1, 0) or (cand_owner > 0 and get_user(cand_owner)):
                    owner_user_id = cand_owner
            except ValueError:
                pass

    displays = get_all_displays()
    uploaded_names = []
    pdf_count = 0
    non_pdf_count = 0
    skipped = []

    for file in files:
        ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
        content_type = ALLOWED_EXTENSIONS.get(ext)
        if not content_type:
            skipped.append(file.filename)
            continue

        original_name = secure_filename(file.filename)
        unique_filename = f'{uuid.uuid4()}.{ext}'
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(filepath)
        file_size = os.path.getsize(filepath)

        media_id = add_media(
            content_type, original_name, filename=unique_filename,
            file_size=file_size, user_id=owner_user_id,
        )
        log_action('media', 'media_upload', details=f'{content_type.upper()} hochgeladen ({max(1, file_size // 1024)} KB)', target=original_name)
        uploaded_names.append(original_name)

        if content_type == 'pdf':
            pdf_count += 1
            threading.Thread(
                target=_render_pdf_background,
                args=(filepath, media_id, displays, app.config['UPLOAD_FOLDER']),
                daemon=True,
            ).start()
        else:
            non_pdf_count += 1

    if not uploaded_names:
        flash('Nicht unterstütztes Dateiformat. Erlaubt: PDF, Bild (JPG/PNG/GIF/WebP), Video (MP4/WebM/MOV)', 'error')
        return redirect(url_for('admin'))

    deleted_count = cleanup_old_media(app.config['UPLOAD_FOLDER']) if non_pdf_count > 0 else 0

    if len(uploaded_names) == 1:
        if pdf_count == 1:
            msg = f'"{uploaded_names[0]}" hochgeladen — wird gerendert…'
        else:
            msg = f'"{uploaded_names[0]}" erfolgreich hochgeladen'
    else:
        msg = f'{len(uploaded_names)} Dateien hochgeladen'
        if pdf_count > 0:
            msg += f' ({pdf_count} PDF{"s" if pdf_count != 1 else ""} im Hintergrund gerendert)'
    if deleted_count:
        msg += f'. {deleted_count} alte Datei(en) gelöscht.'
    flash(msg, 'success')

    if skipped:
        flash(f'Übersprungen (nicht unterstütztes Format): {", ".join(skipped[:5])}', 'error')

    return redirect(url_for('admin'))


@app.route('/admin/url', methods=['POST'])
@login_required
def add_url():
    name = request.form.get('name', '').strip()
    raw_url = request.form.get('url', '').strip()

    if not name or not raw_url:
        flash('Name und URL sind erforderlich', 'error')
        return redirect(url_for('admin'))

    if not raw_url.startswith(('http://', 'https://')):
        flash('URL muss mit http:// oder https:// beginnen', 'error')
        return redirect(url_for('admin'))

    content_type = detect_url_content_type(raw_url)
    final_url = make_youtube_embed(raw_url) if content_type == 'youtube' else raw_url

    add_media(content_type, name, url=final_url, user_id=current_user.db_id)
    log_action('media', 'url_add', details=f'{content_type.upper()} hinzugefügt ({raw_url})', target=name)
    flash(f'"{name}" erfolgreich hinzugefügt', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/media/<int:media_id>/url-options', methods=['POST'])
@login_required
def url_options(media_id):
    media = get_media(media_id)
    if not media or media['content_type'] != 'url' or not _can_access_media(media):
        flash('Inhalt nicht gefunden oder kein Website-Typ', 'error')
        return redirect(url_for('admin'))

    new_url = request.form.get('url', '').strip()
    if not new_url.startswith(('http://', 'https://')):
        flash('Ungültige URL', 'error')
        return redirect(url_for('admin'))

    update_media_url(media_id, new_url)
    flash('URL gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/media/<int:media_id>/youtube-options', methods=['POST'])
@login_required
def youtube_options(media_id):
    media = get_media(media_id)
    if not media or media['content_type'] != 'youtube' or not _can_access_media(media):
        flash('Inhalt nicht gefunden oder kein YouTube-Typ', 'error')
        return redirect(url_for('admin'))

    m = re.search(r'/embed/([a-zA-Z0-9_-]+)', media['url'])
    if not m:
        flash('Video-ID konnte nicht ermittelt werden', 'error')
        return redirect(url_for('admin'))

    video_id = m.group(1)
    valid_vq = {'hd720', 'hd1080', 'hd1440'}
    vq = request.form.get('vq', 'hd1080')
    if vq not in valid_vq:
        vq = 'hd1080'
    new_url = make_youtube_embed_with_params(
        video_id,
        controls='controls' in request.form,
        cc='cc' in request.form,
        cc_lang=request.form.get('cc_lang', ''),
        rel='rel' in request.form,
        vq=vq,
    )
    update_media_url(media_id, new_url)
    flash('YouTube-Einstellungen gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/rename/<int:media_id>', methods=['POST'])
@login_required
def rename_media(media_id):
    new_name = request.form.get('new_name', '').strip()
    if not new_name:
        flash('Name darf nicht leer sein', 'error')
        return redirect(url_for('admin'))

    media = get_media(media_id)
    if not _can_access_media(media):
        flash('Keine Berechtigung', 'error')
        return redirect(url_for('admin'))

    if media['content_type'] == 'pdf' and not new_name.lower().endswith('.pdf'):
        new_name += '.pdf'

    update_media_name(media_id, new_name)
    log_action('media', 'media_rename', details=f'Umbenannt von „{media["original_name"]}“ zu „{new_name}“', target=new_name)
    flash('Umbenennung erfolgreich', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/delete/<int:media_id>', methods=['POST'])
@login_required
def delete_media_item(media_id):
    media = get_media(media_id)
    if not _can_access_media(media):
        flash('Inhalt nicht gefunden oder keine Berechtigung', 'error')
        return redirect(url_for('admin'))

    result = delete_media(media_id)
    if not result:
        flash('Inhalt nicht gefunden', 'error')
        return redirect(url_for('admin'))

    _delete_media_files(result)
    log_action('media', 'media_delete', details=f'Medium ({media["content_type"]}) gelöscht', target=media['original_name'], level='warning')
    flash('Inhalt erfolgreich gelöscht', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/media/<int:media_id>/owner', methods=['POST'])
@admin_required
def update_media_owner_route(media_id):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    media = get_media(media_id)
    if not media:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Inhalt nicht gefunden'}), 404
        flash('Inhalt nicht gefunden', 'error')
        return redirect(url_for('admin'))

    new_user_id = request.form.get('user_id', type=int)
    if new_user_id is None or new_user_id < -1:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Ungültiger Benutzer'}), 400
        flash('Ungültiger Benutzer', 'error')
        return redirect(url_for('admin'))

    if new_user_id == -1:
        owner_name = 'Alle'
    elif new_user_id == 0:
        owner_name = 'Administrator'
    else:
        target_user = get_user(new_user_id)
        if not target_user:
            if is_ajax:
                return jsonify({'ok': False, 'error': 'Benutzer nicht gefunden'}), 404
            flash('Benutzer nicht gefunden', 'error')
            return redirect(url_for('admin'))
        owner_name = target_user['display_name']

    update_media_owner(media_id, new_user_id)
    log_action('media', 'media_owner_change', details=f'Besitzer geändert auf „{owner_name}“', target=media['original_name'])
    if is_ajax:
        return jsonify({'ok': True, 'user_id': new_user_id, 'owner_name': owner_name})
    flash(f'Besitzer von „{media["original_name"]}“ auf „{owner_name}“ geändert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/media/bulk', methods=['POST'])
@login_required
def media_bulk_action():
    data = request.get_json(silent=True) if request.is_json else None
    if data:
        action = (data.get('action') or '').strip()
        raw_ids = data.get('media_ids') or []
        raw_owner = data.get('owner_user_id')
    else:
        action = (request.form.get('action') or '').strip()
        raw_ids = request.form.getlist('media_ids')
        raw_owner = request.form.get('owner_user_id')

    media_ids = []
    seen = set()
    for rid in raw_ids:
        try:
            mid = int(rid)
            if mid not in seen:
                seen.add(mid)
                media_ids.append(mid)
        except (TypeError, ValueError):
            continue

    if not media_ids or action not in ('protect', 'unprotect', 'delete', 'set_owner'):
        return jsonify({'ok': False, 'error': 'Ungültige Auswahl oder Aktion'}), 400

    if action == 'set_owner':
        if not current_user.is_admin:
            return jsonify({'ok': False, 'error': 'Nur Administratoren dürfen Besitzer ändern'}), 403
        try:
            new_owner_id = int(raw_owner)
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'error': 'Ungültiger Besitzer'}), 400
        if new_owner_id == -1:
            owner_label = 'Alle'
        elif new_owner_id == 0:
            owner_label = 'Administrator'
        else:
            u = get_user(new_owner_id)
            if not u:
                return jsonify({'ok': False, 'error': 'Benutzer nicht gefunden'}), 404
            owner_label = u['display_name']

    processed = 0
    for mid in media_ids:
        media = get_media(mid)
        if not media or not _can_access_media(media):
            continue
        if action == 'protect':
            set_media_protected(mid, True)
            processed += 1
        elif action == 'unprotect':
            set_media_protected(mid, False)
            processed += 1
        elif action == 'set_owner':
            update_media_owner(mid, new_owner_id)
            processed += 1
        elif action == 'delete':
            result = delete_media(mid)
            if result:
                _delete_media_files(result)
                processed += 1

    if processed == 0:
        return jsonify({'ok': False, 'error': 'Keine berechtigten Einträge verarbeitet'}), 403

    if action == 'protect':
        log_action('media', 'media_bulk_protect', details=f'{processed} Medien vor automatischem Löschen geschützt')
        msg = f'{processed} {"Eintrag" if processed == 1 else "Einträge"} geschützt'
    elif action == 'unprotect':
        log_action('media', 'media_bulk_unprotect', details=f'Löschschutz bei {processed} Medien aufgehoben')
        msg = f'Löschschutz bei {processed} {"Eintrag" if processed == 1 else "Einträgen"} aufgehoben'
    elif action == 'set_owner':
        log_action('media', 'media_bulk_owner', details=f'Besitzer von {processed} Medien auf „{owner_label}“ geändert')
        msg = f'Besitzer von {processed} {"Eintrag" if processed == 1 else "Einträgen"} auf „{owner_label}“ geändert'
    else:
        log_action('media', 'media_bulk_delete', details=f'{processed} Medien per Mehrfachauswahl gelöscht', level='warning')
        msg = f'{processed} {"Eintrag" if processed == 1 else "Einträge"} gelöscht'

    return jsonify({'ok': True, 'count': processed, 'message': msg})


@app.route('/admin/settings', methods=['POST'])
@admin_required
def update_global_settings():
    auto_cleanup_enabled = request.form.get('auto_cleanup_enabled', '').strip()
    auto_cleanup_days = request.form.get('auto_cleanup_days', type=int)

    errors = []
    if auto_cleanup_enabled not in ('true', 'false'):
        errors.append('Ungültige Auto-Cleanup-Einstellung')
    if not auto_cleanup_days or auto_cleanup_days < 1:
        errors.append('Ungültige Aufbewahrungsdauer')

    if errors:
        for e in errors:
            flash(e, 'error')
    else:
        set_settings_batch({
            'auto_cleanup_enabled': auto_cleanup_enabled,
            'auto_cleanup_days': auto_cleanup_days,
        })
        log_action('system', 'settings_update', details=f'Auto-Cleanup: {auto_cleanup_enabled}, {auto_cleanup_days} Tage', target='Globale Einstellungen')
        flash('Einstellungen gespeichert', 'success')

    return redirect(url_for('admin'))


@app.route('/admin/cleanup', methods=['POST'])
@admin_required
def manual_cleanup():
    deleted_count = cleanup_old_media(app.config['UPLOAD_FOLDER'])
    log_action('media', 'manual_cleanup', details=f'Manuelle Bereinigung: {deleted_count} alte Datei(en) gelöscht', target='Medienbibliothek')
    if deleted_count > 0:
        flash(f'{deleted_count} alte Datei(en) gelöscht', 'success')
    else:
        flash('Keine alten Dateien zum Löschen gefunden', 'info')
    return redirect(url_for('admin'))


# --- Zone management ---

@app.route('/admin/display/<int:display_id>/layout', methods=['POST'])
@admin_required
def update_display_layout(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    preset = request.form.get('layout_preset', 'fullscreen')
    if preset not in LAYOUT_PRESETS:
        flash('Ungültiges Layout', 'error')
        return redirect(url_for('admin'))

    zone_count = LAYOUT_PRESETS[preset]['zones']
    existing_zones = get_zones_for_display(display_id)
    existing_by_index = {z['zone_index']: z['id'] for z in existing_zones}

    # Create missing zones
    for i in range(zone_count):
        if i not in existing_by_index:
            create_zone(display_id, i)

    # Delete extra zones
    for idx, zone_id in existing_by_index.items():
        if idx >= zone_count:
            delete_zone(zone_id)

    update_display(display_id, layout_preset=preset)
    log_action('display', 'layout_update', details=f'Layout geändert auf „{LAYOUT_PRESETS[preset]["label"]}“', target=display['name'])
    flash(f'Layout: {LAYOUT_PRESETS[preset]["label"]}', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/zone/<int:zone_id>/playlist/add', methods=['POST'])
@login_required
def zone_playlist_add(zone_id):
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    zone = get_zone(zone_id)
    if not zone:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Zone nicht gefunden'}), 404
        flash('Zone nicht gefunden', 'error')
        return redirect(url_for('admin'))
    disp = get_display(zone['display_id'])
    target_uid = _resolve_playlist_user_id(zone['display_id'], zone['zone_index'])
    media_id = request.form.get('media_id', type=int)
    default_dur = (disp['cycle_interval'] if disp and disp['cycle_interval'] else 10)
    duration = max(1, request.form.get('duration', default_dur, type=int))
    media = get_media(media_id) if media_id else None
    if not media or (not current_user.is_admin and media['user_id'] not in (current_user.db_id, -1)):
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Inhalt nicht gefunden'}), 404
        flash('Inhalt nicht gefunden', 'error')
        return redirect(url_for('admin'))
    new_id = add_zone_playlist_item(zone_id, media_id, duration, user_id=target_uid)
    log_action('playlist', 'zone_playlist_add', details=f'„{media["original_name"]}“ ({duration} s) zu Bereich {zone["zone_index"] + 1} hinzugefügt', target=disp['name'] if disp else f'Display #{zone["display_id"]}')
    if is_ajax:
        page_count = get_pdf_page_count(media_id, zone['display_id']) if media['content_type'] == 'pdf' else 0
        image_count = len(get_gallery_images(media_id)) if media['content_type'] == 'gallery' else 0
        thumb = get_thumbnail_url(media, zone['display_id'], {})
        preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
        return jsonify({
            'ok': True, 'id': new_id,
            'media_id': media_id,
            'original_name': media['original_name'],
            'content_type': media['content_type'],
            'duration': duration,
            'page_count': page_count,
            'image_count': image_count,
            'thumb': thumb,
            'display_id': zone['display_id'],
            'preview_slots': preview_slots,
        })
    flash('Inhalt zur Zone-Playlist hinzugefügt', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/zone/<int:zone_id>/playlist/item/<int:item_id>/remove', methods=['POST'])
@login_required
def zone_playlist_remove(zone_id, item_id):
    zone = get_zone(zone_id)
    if not zone:
        abort(404)
    target_uid = _resolve_playlist_user_id(zone['display_id'], zone['zone_index'])
    remove_zone_playlist_item(item_id, zone_id, user_id=target_uid)
    disp = get_display(zone['display_id'])
    log_action('playlist', 'zone_playlist_remove', details=f'Eintrag #{item_id} aus Bereich {zone["zone_index"] + 1} entfernt', target=disp['name'] if disp else f'Display #{zone["display_id"]}')
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
        return jsonify({'ok': True, 'display_id': zone['display_id'], 'preview_slots': preview_slots})
    return redirect(url_for('admin'))


@app.route('/admin/zone/<int:zone_id>/playlist/item/<int:item_id>/duration', methods=['POST'])
@login_required
def zone_playlist_update_dur(zone_id, item_id):
    zone = get_zone(zone_id)
    if not zone:
        abort(404)
    target_uid = _resolve_playlist_user_id(zone['display_id'], zone['zone_index'])
    duration = request.form.get('duration', type=int)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if not duration or duration < 1:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Ungültige Dauer'}), 400
        flash('Ungültige Dauer', 'error')
        return redirect(url_for('admin'))
    update_zone_playlist_item_duration(item_id, zone_id, duration, user_id=target_uid)
    if is_ajax:
        return jsonify({'ok': True})
    return redirect(url_for('admin'))


@app.route('/admin/zone/<int:zone_id>/playlist/item/<int:item_id>/spread', methods=['POST'])
@login_required
def zone_playlist_update_spread(zone_id, item_id):
    zone = get_zone(zone_id)
    if not zone:
        abort(404)
    target_uid = _resolve_playlist_user_id(zone['display_id'], zone['zone_index'])
    spread_mode = request.form.get('spread_mode', 'none')
    if spread_mode not in ('none', 'first_page', 'paired', 'book'):
        return jsonify({'ok': False}), 400
    update_zone_playlist_item_spread_mode(item_id, zone_id, spread_mode, user_id=target_uid)
    return jsonify({'ok': True})


@app.route('/admin/zone/<int:zone_id>/playlist/reorder', methods=['POST'])
@login_required
def zone_playlist_reorder(zone_id):
    zone = get_zone(zone_id)
    if not zone:
        abort(404)
    target_uid = _resolve_playlist_user_id(zone['display_id'], zone['zone_index'])
    ordered_ids = (request.json or {}).get('order', [])
    reorder_zone_playlist_items(zone_id, ordered_ids, user_id=target_uid)
    disp = get_display(zone['display_id'])
    preview_slots = _build_display_preview_slots(disp, target_uid) if disp else None
    return jsonify({'ok': True, 'display_id': zone['display_id'], 'preview_slots': preview_slots})


# --- User & Schedule management ---

@app.route('/admin/users/create', methods=['POST'])
@admin_required
def users_create():
    display_name = request.form.get('display_name', '').strip()
    username = request.form.get('username', '').strip()
    password = request.form.get('password') or ''

    if not display_name or not username or not password:
        flash('Bezeichnung, Benutzername und Passwort sind erforderlich', 'error')
        return redirect(url_for('admin'))

    if username.lower() == config.admin_username.lower() or get_user_by_username(username):
        flash(f'Benutzername "{username}" ist bereits vergeben', 'error')
        return redirect(url_for('admin'))

    pw_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(rounds=12)).decode('utf-8')
    new_user_id = create_user(username, pw_hash, display_name, role='user')
    log_action('user', 'user_create', details=f'Benutzer „{display_name}“ (@{username}) angelegt', target=display_name)
    flash(f'Benutzer "{display_name}" erstellt. Bitte unten Bereiche und Wochentage festlegen.', 'success')
    return redirect(url_for('admin', open_user=new_user_id))


@app.route('/admin/users/<int:user_id>/update', methods=['POST'])
@admin_required
def users_update(user_id):
    user = get_user(user_id)
    if not user:
        flash('Benutzer nicht gefunden', 'error')
        return redirect(url_for('admin'))

    display_name = request.form.get('display_name', '').strip()
    username = request.form.get('username', '').strip()
    password = request.form.get('password') or ''

    if not display_name or not username:
        flash('Bezeichnung und Benutzername dürfen nicht leer sein', 'error')
        return redirect(url_for('admin'))

    if username.lower() == config.admin_username.lower():
        flash('Dieser Benutzername ist für den Administrator reserviert', 'error')
        return redirect(url_for('admin'))

    existing = get_user_by_username(username)
    if existing and existing['id'] != user_id:
        flash(f'Benutzername "{username}" ist bereits vergeben', 'error')
        return redirect(url_for('admin'))

    pw_hash = (
        bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(rounds=12)).decode('utf-8')
        if password else None
    )
    update_user(user_id, username=username, display_name=display_name, password_hash=pw_hash)
    log_action('user', 'user_update', details=f'Benutzerdaten aktualisiert (@{username}{", Passwort geändert" if pw_hash else ""})', target=display_name)
    flash(f'Benutzer "{display_name}" aktualisiert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/users/<int:user_id>/delete', methods=['POST'])
@admin_required
def users_delete(user_id):
    user = get_user(user_id)
    if not user:
        flash('Benutzer nicht gefunden', 'error')
        return redirect(url_for('admin'))

    cleanups = delete_user(user_id)
    for res in cleanups:
        _delete_media_files(res)

    log_action('user', 'user_delete', details=f'Benutzer „{user["display_name"]}“ (@{user["username"]}) inkl. Medien gelöscht', target=user['display_name'], level='warning')
    flash(f'Benutzer "{user["display_name"]}" und zugehörige Inhalte gelöscht', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/users/<int:user_id>/access', methods=['POST'])
@admin_required
def users_access(user_id):
    user = get_user(user_id)
    if not user:
        flash('Benutzer nicht gefunden', 'error')
        return redirect(url_for('admin'))

    for d in get_all_displays():
        did = d['id']
        # Zone permissions
        zone_indices = [
            int(z) for z in request.form.getlist(f'zones_{did}')
            if z.isdigit()
        ]
        set_user_zone_permissions(user_id, did, zone_indices)

        # Weekday assignments
        checked_weekdays = {
            int(w) for w in request.form.getlist(f'weekdays_{did}')
            if w.isdigit() and 0 <= int(w) <= 6
        }
        current_sched = get_display_schedule(did)
        sched_updates = {}
        for wd in range(7):
            if wd in checked_weekdays:
                sched_updates[wd] = user_id
            elif current_sched.get(wd) == user_id:
                sched_updates[wd] = 0
        if sched_updates:
            set_display_schedule_batch(did, sched_updates)

    log_action('user', 'user_access_update', details='Zonen-Freigaben und Wochentage aktualisiert', target=user['display_name'])
    flash(f'Freigaben & Wochentage für "{user["display_name"]}" gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/schedule', methods=['POST'])
@admin_required
def update_display_schedule_route(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    valid_user_ids = {0} | {u['id'] for u in get_all_users()}
    sched_updates = {}
    for wd in range(7):
        uid = request.form.get(f'weekday_{wd}', 0, type=int)
        if uid not in valid_user_ids:
            uid = 0
        sched_updates[wd] = uid
    set_display_schedule_batch(display_id, sched_updates)

    log_action('display', 'schedule_update', details='Wochen-Anzeigeplan gespeichert', target=display['name'])
    flash(f'Wochenplan für "{display["name"]}" gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/power-schedule', methods=['POST'])
@admin_required
def update_display_power_schedule_route(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    cec_device = request.form.get('cec_device', '').strip()
    if cec_device and cec_device not in ALLOWED_CEC_DEVICES:
        flash(f'Ungültiger HDMI-Ausgang: "{cec_device}"', 'error')
        return redirect(url_for('admin'))

    if cec_device:
        conflict = get_display_by_cec_device(cec_device, exclude_display_id=display_id)
        if conflict:
            flash(
                f'HDMI-Port {format_cec_device_label(cec_device)} ist bereits dem Display '
                f'"{conflict["name"]}" zugewiesen.',
                'error'
            )
            return redirect(url_for('admin'))

    parsed_days = {}
    try:
        paused_from = normalize_date_str(request.form.get('power_schedule_paused_from', ''))
        paused_until = normalize_date_str(request.form.get('power_schedule_paused_until', ''))
        if paused_from and not paused_until:
            raise ValueError('Bitte für die Pause auch ein Enddatum („Bis“) angeben.')
        if paused_from and paused_until and paused_from > paused_until:
            raise ValueError('Das Startdatum („Von“) der Pause darf nicht nach dem Enddatum („Bis“) liegen.')
        for wd in range(7):
            on_val = normalize_time_str(request.form.get(f'power_on_{wd}', ''))
            off_val = normalize_time_str(request.form.get(f'power_off_{wd}', ''))
            parsed_days[wd] = (on_val, off_val)
    except ValueError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('admin'))

    try:
        update_display(
            display_id,
            cec_device=cec_device,
            power_schedule_paused_from=paused_from,
            power_schedule_paused_until=paused_until,
        )
    except sqlite3.IntegrityError:
        conflict = get_display_by_cec_device(cec_device, exclude_display_id=display_id)
        owner = f'"{conflict["name"]}"' if conflict else 'einem anderen Display'
        flash(
            f'HDMI-Port {format_cec_device_label(cec_device)} ist bereits dem Display {owner} zugewiesen.',
            'error'
        )
        return redirect(url_for('admin'))

    set_display_power_schedule_batch(display_id, parsed_days)

    cec_scheduler.refresh_power_status(display_id, cec_device)
    if is_power_schedule_paused(paused_until, paused_from=paused_from):
        range_label = (
            f'{format_pause_date_de(paused_from)} – {format_pause_date_de(paused_until)}'
            if paused_from else f'bis einschl. {format_pause_date_de(paused_until)}'
        )
        log_action('cec', 'power_schedule_update', details=f'CEC-Schaltzeiten gespeichert (pausiert: {range_label})', target=display['name'])
        flash(
            f'Ein-/Ausschaltzeiten (CEC) für "{display["name"]}" gespeichert (pausiert: {range_label})',
            'success'
        )
    elif paused_from and paused_until and paused_until >= datetime.now().strftime('%Y-%m-%d'):
        range_label = f'{format_pause_date_de(paused_from)} – {format_pause_date_de(paused_until)}'
        log_action('cec', 'power_schedule_update', details=f'CEC-Schaltzeiten gespeichert (Pause geplant: {range_label})', target=display['name'])
        flash(
            f'Ein-/Ausschaltzeiten (CEC) für "{display["name"]}" gespeichert (Pause geplant: {range_label})',
            'success'
        )
    else:
        log_action('cec', 'power_schedule_update', details='CEC-Schaltzeiten gespeichert', target=display['name'])
        flash(f'Ein-/Ausschaltzeiten (CEC) für "{display["name"]}" gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/display/<int:display_id>/power-action', methods=['POST'])
@admin_required
def trigger_display_power_action_route(display_id):
    display = get_display(display_id)
    if not display:
        flash('Display nicht gefunden', 'error')
        return redirect(url_for('admin'))

    cec_device = (display['cec_device'] or '').strip()
    if not cec_device:
        flash(f'Für "{display["name"]}" ist kein HDMI-Ausgang (CEC) konfiguriert.', 'error')
        return redirect(url_for('admin'))

    action = request.form.get('action', '').strip()
    if action == 'on':
        ok, msg = cec_power_on(cec_device)
    elif action == 'off':
        ok, msg = cec_power_off(cec_device)
    else:
        flash('Unbekannte CEC-Aktion', 'error')
        return redirect(url_for('admin'))

    cec_scheduler.record_event(display_id, action, ok, msg, source='manual')
    cec_scheduler.refresh_power_status(display_id, cec_device)
    log_action(
        'cec',
        f'cec_manual_{action}',
        details=msg,
        target=display['name'],
        level='info' if ok else 'error',
    )
    flash(msg, 'success' if ok else 'error')
    return redirect(url_for('admin'))


@app.route('/api/displays/power-status')
@login_required
def api_displays_power_status():
    if request.args.get('refresh') == '1':
        cec_scheduler.refresh_all_power_statuses()

    statuses = cec_scheduler.get_power_statuses()
    result = {}
    for d in get_all_displays():
        device = (d['cec_device'] or '').strip()
        if not device:
            continue
        did = d['id']
        sched = get_display_power_schedule(did)
        next_times = get_next_power_times(
            sched,
            paused_until=d['power_schedule_paused_until'],
            paused_from=d['power_schedule_paused_from'] if 'power_schedule_paused_from' in d.keys() else '',
        )
        st = statuses.get(did) or {'state': 'unknown', 'label': 'Bildschirm wird geprüft…', 'detail': '', 'updated_at': ''}
        result[str(did)] = {
            'cec_device': device,
            'state': st.get('state', 'unknown'),
            'label': st.get('label', 'Bildschirmstatus unbekannt'),
            'detail': st.get('detail', ''),
            'updated_at': st.get('updated_at', ''),
            'next_on': next_times['next_on'],
            'next_off': next_times['next_off'],
            'events': next_times['events'],
            'paused': next_times['paused'],
            'pause_scheduled': next_times['pause_scheduled'],
            'paused_from': next_times['paused_from'],
            'paused_from_formatted': next_times['paused_from_formatted'],
            'paused_until': next_times['paused_until'],
            'paused_until_formatted': next_times['paused_until_formatted'],
        }
    return jsonify(result)


@app.route('/api/displays/heartbeat')
@login_required
def api_displays_heartbeat():
    """Return live heartbeat status (online / offline / never) for all displays."""
    now_ts = time.time()
    return jsonify({
        str(d['id']): _format_display_heartbeat(d['id'], now=now_ts)
        for d in get_all_displays()
    })


@app.route('/admin/media/<int:media_id>/protect', methods=['POST'])
@login_required
def toggle_media_protection(media_id):
    media = get_media(media_id)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if not media or not _can_access_media(media):
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Kein Zugriff auf dieses Medium'}), 403
        flash('Medium nicht gefunden oder kein Zugriff', 'error')
        return redirect(url_for('admin'))

    new_protected = 0 if media['protected'] else 1
    set_media_protected(media_id, new_protected)
    log_action(
        'media',
        'media_protect',
        details='Löschschutz aktiviert' if new_protected else 'Löschschutz aufgehoben',
        target=media['original_name'],
    )

    if is_ajax:
        return jsonify({'ok': True, 'protected': bool(new_protected)})

    state_txt = 'vor automatischem Löschen geschützt' if new_protected else 'Löschschutz aufgehoben'
    flash(f'"{media["original_name"]}": {state_txt}', 'success')
    return redirect(url_for('admin'))


@app.route('/api/media/<int:media_id>/preview')
@login_required
def api_media_preview(media_id):
    media = get_media(media_id)
    if not media or (not _can_access_media(media) and media['user_id'] != -1):
        return jsonify({'ok': False, 'error': 'Kein Zugriff auf dieses Medium'}), 403

    ct = media['content_type']
    payload = {
        'ok': True,
        'id': media['id'],
        'original_name': media['original_name'],
        'content_type': ct,
        'protected': bool(media['protected']),
    }

    if ct == 'image':
        payload['url'] = url_for('serve_upload', filename=media['filename'])
    elif ct == 'video':
        payload['url'] = url_for('serve_upload', filename=media['filename'])
    elif ct == 'pdf':
        pages = []
        for d in get_all_displays():
            renders = get_pdf_renders(media['id'], d['id'])
            if renders:
                pages = [
                    url_for('serve_render', display_id=d['id'], filename=r['render_filename'])
                    for r in renders
                ]
                break
        payload['pages'] = pages
        payload['download_url'] = url_for('serve_upload', filename=media['filename']) if media['filename'] else None
    elif ct == 'gallery':
        imgs = get_gallery_images(media['id'])
        payload['pages'] = [url_for('serve_upload', filename=img['filename']) for img in imgs]
    elif ct == 'youtube':
        payload['embed_url'] = media['url']
    elif ct == 'url':
        payload['proxy_url'] = url_for('proxy', url=media['url'], scale='fit' if media['scale_to_fit'] else None)
        payload['external_url'] = media['url']

    return jsonify(payload)


@app.route('/api/admin/logs')
@admin_required
def api_admin_logs():
    """Return combined buffered (RAM) + persisted (SQLite) activity logs for admins."""
    category = (request.args.get('category') or '').strip()
    if category not in LOG_CATEGORIES:
        category = ''
    level = (request.args.get('level') or '').strip()
    if level not in ('info', 'warning', 'error'):
        level = ''
    search = (request.args.get('q') or '').strip()
    page = max(1, request.args.get('page', 1, type=int))
    per_page = min(200, max(10, request.args.get('per_page', 50, type=int)))

    status = log_writer.get_status()
    retention_days = status['retention_days']
    now_dt = datetime.now()
    retention_cutoff_str = (now_dt - timedelta(days=retention_days)).strftime('%Y-%m-%d %H:%M:%S')

    days_param = (request.args.get('days') or '').strip().lower()
    if days_param in ('today', '0'):
        cutoff_str = max(retention_cutoff_str, now_dt.strftime('%Y-%m-%d 00:00:00'))
    elif days_param:
        try:
            req_days = max(1, min(retention_days, int(days_param)))
            cutoff_str = (now_dt - timedelta(days=req_days)).strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            cutoff_str = retention_cutoff_str
    else:
        cutoff_str = retention_cutoff_str

    # Filter buffered (not-yet-flushed) entries in RAM so admin sees actions immediately
    q_low = search.lower()
    buffered = []
    for entry in reversed(log_writer.get_buffered_entries()):
        if entry['created_at'] < cutoff_str:
            continue
        if category and entry['category'] != category:
            continue
        if level and entry['level'] != level:
            continue
        if q_low:
            hay = ' '.join([
                entry.get('actor', ''),
                entry.get('action', ''),
                entry.get('target', ''),
                entry.get('details', ''),
                entry.get('ip', ''),
            ]).lower()
            if q_low not in hay:
                continue
        buffered.append({**entry, 'buffered': True})

    db_total = get_activity_logs_count(
        category=category or None,
        level=level or None,
        search=search or None,
        since=cutoff_str,
    )
    total = len(buffered) + db_total
    total_pages = max(1, math.ceil(total / per_page)) if total else 1
    if page > total_pages:
        page = total_pages
    start = (page - 1) * per_page
    end = start + per_page

    page_entries = []
    if start < len(buffered):
        page_entries.extend(buffered[start:min(end, len(buffered))])
    remaining = per_page - len(page_entries)
    if remaining > 0:
        db_offset = max(0, start - len(buffered))
        rows = get_activity_logs(
            limit=remaining,
            offset=db_offset,
            category=category or None,
            level=level or None,
            search=search or None,
            since=cutoff_str,
        )
        for r in rows:
            page_entries.append({
                'id': r['id'],
                'created_at': r['created_at'],
                'category': r['category'],
                'action': r['action'],
                'actor': r['actor'],
                'actor_user_id': r['actor_user_id'],
                'target': r['target'],
                'details': r['details'],
                'ip': r['ip'],
                'level': r['level'],
                'buffered': False,
            })

    return jsonify({
        'ok': True,
        'entries': page_entries,
        'page': page,
        'per_page': per_page,
        'total': total,
        'total_pages': total_pages,
        'categories': LOG_CATEGORIES,
        'status': status,
    })


@app.route('/admin/logs/settings', methods=['POST'])
@admin_required
def update_log_settings():
    retention_days = request.form.get('log_retention_days', type=int)
    flush_interval = request.form.get('log_flush_interval_sec', type=int)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if not retention_days or retention_days < 1 or retention_days > 365:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Aufbewahrungszeitraum muss zwischen 1 und 365 Tagen liegen.'}), 400
        flash('Aufbewahrungszeitraum muss zwischen 1 und 365 Tagen liegen.', 'error')
        return redirect(url_for('admin'))

    if not flush_interval or flush_interval < 10 or flush_interval > 3600:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Schreibintervall muss zwischen 10 und 3600 Sekunden liegen.'}), 400
        flash('Schreibintervall muss zwischen 10 und 3600 Sekunden liegen.', 'error')
        return redirect(url_for('admin'))

    set_settings_batch({
        'log_retention_days': retention_days,
        'log_flush_interval_sec': flush_interval,
    })
    log_writer.reload_settings()
    purged = purge_old_activity_logs(retention_days)
    log_action(
        'system',
        'log_settings_update',
        details=f'Aufbewahrung: {retention_days} Tage, Schreibintervall: {flush_interval} s' + (f' ({purged} ältere Einträge bereinigt)' if purged else ''),
        target='Log-Einstellungen',
    )
    if is_ajax:
        return jsonify({'ok': True, 'purged': purged, 'status': log_writer.get_status()})
    flash('Log-Einstellungen gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/logs/flush', methods=['POST'])
@admin_required
def flush_logs_now():
    written = log_writer.flush(force_purge=True)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'written': written, 'status': log_writer.get_status()})
    flash(f'{written} Log-Eintrag/Einträge auf SD-Karte geschrieben', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/logs/clear', methods=['POST'])
@admin_required
def clear_logs_route():
    log_writer.clear_buffer()
    deleted = clear_activity_logs()
    log_action('system', 'logs_cleared', details=f'Protokoll geleert ({deleted} gespeicherte Einträge entfernt)', target='Logs', level='warning')
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'deleted': deleted, 'status': log_writer.get_status()})
    flash('Logs geleert', 'success')
    return redirect(url_for('admin'))


if __name__ == '__main__':
    from waitress import serve
    log_writer.start()
    cec_scheduler.start()
    print(f'Starting Infoboard on {config.host}:{config.port}')
    print(f'Admin: http://{config.host}:{config.port}/admin')
    for d in get_all_displays():
        print(f'Display "{d["name"]}": http://{config.host}:{config.port}/display/{d["slug"]}')
    serve(app, host=config.host, port=config.port)
