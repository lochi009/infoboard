"""Public kiosk display routes, JSON APIs, static media serving, and website proxy."""
from datetime import datetime, timedelta
import os
import re
import requests as http_requests
from flask import Response, abort, jsonify, redirect, render_template, request, send_from_directory, url_for
from flask_login import current_user
from cec_control import get_next_power_times, is_power_schedule_paused
from core import (
    APP_VERSION, COOKIE_HIDE_CSS_FILE, LAYOUT_PRESETS, PROXY_SCALE_JS, WEEKDAYS, WEEKDAYS_SHORT,
    _manual_browser_restart_tokens, _manual_screen_wash_tokens, _record_display_heartbeat,
    app, get_renders_folder,
)
from models import (
    get_all_displays, get_all_users, get_display_by_slug, get_display_power_schedule, get_display_schedule,
    get_display_ticker, get_gallery_images, get_media, get_newest_media, get_pdf_renders,
    get_pdf_spread_renders, get_playlist_items, get_scheduled_user_for_display, get_url_media_by_url,
    get_user, get_zone_by_display_and_index, get_zone_playlist_items, has_user_zone_permission,
)
from services.pdf_renderer import ensure_pdf_spreads as _ensure_pdf_spreads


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


@app.route('/uploads/<filename>')
def serve_upload(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route('/renders/<int:display_id>/<filename>')
def serve_render(display_id, filename):
    render_dir = os.path.join(get_renders_folder(), str(display_id))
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
