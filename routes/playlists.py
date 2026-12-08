"""Display and zone playlist management routes."""
from flask import abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required
from core import (
    _build_display_preview_slots, _can_access_media, _resolve_playlist_user_id,
    app, get_thumbnail_url, log_action,
)
from models import (
    add_playlist_item, add_zone_playlist_item, get_display, get_gallery_images, get_media,
    get_pdf_page_count, get_zone, move_playlist_item, remove_playlist_item,
    remove_zone_playlist_item, reorder_playlist_items, reorder_zone_playlist_items,
    update_playlist_item_duration, update_playlist_item_spread_mode,
    update_zone_playlist_item_duration, update_zone_playlist_item_spread_mode,
)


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
