"""Admin user management routes."""
import re
import bcrypt
from flask import flash, redirect, request, url_for
from config import config
from core import LAYOUT_PRESETS, _delete_media_files, admin_required, app, log_action
from models import (
    create_user, delete_user, get_all_displays, get_display_schedule, get_user,
    get_user_by_username, set_display_schedule_batch, set_user_zone_permissions, update_user,
)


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
