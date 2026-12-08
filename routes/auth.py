"""Authentication routes (login / logout)."""
import bcrypt
from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from config import config
from core import User, app, log_action, verify_password
from models import get_user_by_username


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
