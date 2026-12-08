"""Display management, layout, HDMI-CEC power scheduling, and status API routes."""
from datetime import datetime
import os
import re
import shutil
import sqlite3
import time
import uuid
from flask import flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required
from cec_control import (
    ALLOWED_CEC_DEVICES, format_cec_device_label, format_pause_date_de,
    get_next_power_times, is_power_schedule_paused, normalize_date_str, normalize_time_str,
    power_off as cec_power_off, power_on as cec_power_on, probe_cec_devices,
)
from core import (
    LAYOUT_PRESETS, LOGO_EXTENSIONS, MAX_LOGO_SIZE_BYTES, WEEKDAYS, WEEKDAYS_SHORT,
    _delete_upload_file, _format_display_heartbeat, _manual_browser_restart_tokens,
    _manual_screen_wash_tokens, _resolve_playlist_user_id, admin_required, app,
    cec_scheduler, get_renders_folder, log_action,
)
from models import (
    create_display, create_zone, delete_display, delete_pdf_renders_for_display,
    delete_pdf_spread_renders_for_display, delete_zone, get_all_displays,
    get_all_pdf_media, get_all_users, get_display, get_display_by_cec_device,
    get_display_by_slug, get_display_power_schedule, get_user, get_zones_for_display,
    set_display_power_schedule_batch, set_display_schedule_batch, set_display_ticker,
    update_display,
)
from services.pdf_renderer import render_pdf_for_display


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
    render_dir = os.path.join(get_renders_folder(), str(display_id))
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
