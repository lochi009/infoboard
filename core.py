"""Shared Flask application instance, configuration, auth helpers, and core utilities."""
import os
import re
import subprocess
from functools import wraps

import bcrypt
from flask import Flask, abort, flash, jsonify, redirect, request, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required

from cec_control import CecPowerScheduler
from config import config
from models import (
    get_all_displays,
    get_display,
    get_display_power_schedule,
    get_gallery_images,
    get_media,
    get_newest_media,
    get_pdf_renders,
    get_playlist_items,
    get_user,
    get_user_zone_permissions,
    get_zone_playlist_items,
    get_zones_for_display,
    has_user_zone_permission,
    init_db,
)
from services.activity_log import LOG_CATEGORIES, log_writer
from services.heartbeat import (
    HEARTBEAT_ONLINE_THRESHOLD_SEC,
    _display_heartbeats,
    _heartbeat_lock,
    format_display_heartbeat,
    record_display_heartbeat,
)
from services.pdf_renderer import RENDERS_FOLDER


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


def _record_display_heartbeat(display_id):
    """Record a live kiosk poll for display_id (in-memory, avoids SD card writes)."""
    ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()
    record_display_heartbeat(display_id, ip=ip)


def _format_display_heartbeat(display_id, now=None):
    return format_display_heartbeat(display_id, now=now)


app = Flask(__name__)
app.config['SECRET_KEY'] = config.secret_key
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # no login cookie on cross-site requests
app.config['UPLOAD_FOLDER'] = config.upload_folder
app.config['RENDERS_FOLDER'] = RENDERS_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500 MB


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
                   'preview': [_p('0%', '0%', '100%', '100%')]},
    'split-h':    {'zones': 2, 'label': '2 Hälften (nebeneinander)',
                   'zone_labels': ['Links', 'Rechts'],
                   'preview': [_p('0%', '0%', '50%', '100%'), _p('0%', '50%', '50%', '100%')]},
    'split-v':    {'zones': 2, 'label': '2 Hälften (übereinander)',
                   'zone_labels': ['Oben', 'Unten'],
                   'preview': [_p('0%', '0%', '100%', '50%'), _p('50%', '0%', '100%', '50%')]},
    'sidebar-r':  {'zones': 2, 'label': 'Hauptbereich + Spalte (70/30)',
                   'zone_labels': ['Hauptbereich', 'Spalte'],
                   'preview': [_p('0%', '0%', '70%', '100%'), _p('0%', '70%', '30%', '100%')]},
    'sidebar-b':  {'zones': 2, 'label': 'Hauptbereich + Ticker (75/25)',
                   'zone_labels': ['Hauptbereich', 'Ticker'],
                   'preview': [_p('0%', '0%', '100%', '75%'), _p('75%', '0%', '100%', '25%')]},
    'thirds-h':   {'zones': 3, 'label': '3 Spalten',
                   'zone_labels': ['Spalte 1', 'Spalte 2', 'Spalte 3'],
                   'preview': [_p('0%', '0%', '33.33%', '100%'), _p('0%', '33.33%', '33.33%', '100%'), _p('0%', '66.66%', '33.34%', '100%')]},
    'quad':       {'zones': 4, 'label': '4 Felder (2×2)',
                   'zone_labels': ['Oben links', 'Oben rechts', 'Unten links', 'Unten rechts'],
                   'preview': [_p('0%', '0%', '50%', '50%'), _p('0%', '50%', '50%', '50%'), _p('50%', '0%', '50%', '50%'), _p('50%', '50%', '50%', '50%')]},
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
os.makedirs(app.config['RENDERS_FOLDER'], exist_ok=True)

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

WEEKDAYS = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag']
WEEKDAYS_SHORT = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']


def get_renders_folder():
    """Return the active renders directory (honoring app.config overrides in tests)."""
    return app.config.get('RENDERS_FOLDER', RENDERS_FOLDER)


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
    renders_base = get_renders_folder()
    for display_id, render_filename in result['renders']:
        render_path = os.path.join(renders_base, str(display_id), render_filename)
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
