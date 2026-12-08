"""Media upload, URL/YouTube options, galleries, bulk actions, preview, and cleanup routes."""
import os
import re
import threading
import uuid
from flask import abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename
from core import (
    ALLOWED_EXTENSIONS, _can_access_media, _delete_media_files, admin_required,
    app, log_action,
)
from models import (
    add_gallery, add_gallery_image, add_media, cleanup_old_media, delete_media,
    get_all_displays, get_gallery_images, get_media, get_pdf_renders, get_user,
    remove_gallery_image, reorder_gallery_images, set_media_protected,
    set_settings_batch, update_media_name, update_media_owner, update_media_scale_to_fit,
    update_media_url,
)
from services.pdf_renderer import render_jobs, render_pdf_background as _render_pdf_background
from services.youtube import (
    detect_url_content_type, make_youtube_embed, make_youtube_embed_with_params,
)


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
