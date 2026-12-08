"""Shared pytest fixtures for Infoboard test suite."""
import json
import os
import sys
import tempfile
import bcrypt
import pytest

# Bootstrap a temporary config.json and DB BEFORE importing app/models/config
_SESSION_TMPDIR = tempfile.mkdtemp(prefix='infoboard_test_')
_ADMIN_PASSWORD = 'test-admin-password'
_ADMIN_HASH = bcrypt.hashpw(_ADMIN_PASSWORD.encode('utf-8'), bcrypt.gensalt(rounds=4)).decode('utf-8')
_TEST_CONFIG_PATH = os.path.join(_SESSION_TMPDIR, 'config.json')
_TEST_UPLOAD_DIR = os.path.join(_SESSION_TMPDIR, 'uploads')
_TEST_RENDER_DIR = os.path.join(_SESSION_TMPDIR, 'renders')
_TEST_DB_PATH = os.path.join(_SESSION_TMPDIR, 'infoboard.db')

os.makedirs(_TEST_UPLOAD_DIR, exist_ok=True)
os.makedirs(_TEST_RENDER_DIR, exist_ok=True)

with open(_TEST_CONFIG_PATH, 'w', encoding='utf-8') as _f:
    json.dump({
        'admin_username': 'admin',
        'admin_password_hash': _ADMIN_HASH,
        'secret_key': 'test-secret-key-not-for-production',
        'port': 8080,
        'host': '127.0.0.1',
        'upload_folder': _TEST_UPLOAD_DIR,
        'render_workers': 1,
        'render_format': 'jpeg',
        'render_quality': 85,
    }, _f)

os.environ['INFOBOARD_CONFIG'] = _TEST_CONFIG_PATH
os.environ['INFOBOARD_DB'] = _TEST_DB_PATH
os.environ['INFOBOARD_RENDERS'] = _TEST_RENDER_DIR

import models  # noqa: E402
import app as app_module  # noqa: E402


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """Provide a fresh isolated SQLite DB, upload dir, and render dir per test."""
    db_file = str(tmp_path / 'test_infoboard.db')
    upload_dir = str(tmp_path / 'uploads')
    render_dir = str(tmp_path / 'renders')
    os.makedirs(upload_dir, exist_ok=True)
    os.makedirs(render_dir, exist_ok=True)

    monkeypatch.setattr(models, 'DATABASE_PATH', db_file)
    monkeypatch.setitem(app_module.app.config, 'UPLOAD_FOLDER', upload_dir)
    monkeypatch.setitem(app_module.app.config, 'RENDERS_FOLDER', render_dir)
    monkeypatch.setitem(app_module.app.config, 'TESTING', True)
    monkeypatch.setattr(app_module, 'RENDERS_FOLDER', render_dir)

    # Clear in-memory state between tests
    app_module.log_writer.clear_buffer()
    with app_module._heartbeat_lock:
        app_module._display_heartbeats.clear()
    app_module._manual_screen_wash_tokens.clear()
    app_module._manual_browser_restart_tokens.clear()

    models.init_db()
    return {
        'db_path': db_file,
        'upload_dir': upload_dir,
        'render_dir': render_dir,
        'app': app_module.app,
        'app_module': app_module,
        'models': models,
        'admin_password': _ADMIN_PASSWORD,
    }


@pytest.fixture()
def client(isolated_env):
    """Unauthenticated Flask test client."""
    with isolated_env['app'].test_client() as c:
        yield c


@pytest.fixture()
def admin_client(isolated_env):
    """Flask test client logged in as Administrator."""
    with isolated_env['app'].test_client() as c:
        resp = c.post('/login', data={
            'username': 'admin',
            'password': isolated_env['admin_password'],
        }, follow_redirects=False)
        assert resp.status_code == 302
        yield c


@pytest.fixture()
def create_test_user(isolated_env):
    """Factory fixture to create a standard user and optionally return a logged-in client."""
    def _create(username='alice', password='user-pass-123', display_name='Alice'):
        pw_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(rounds=4)).decode('utf-8')
        uid = models.create_user(username, pw_hash, display_name, role='user')
        return {'id': uid, 'username': username, 'password': password, 'display_name': display_name}

    return _create
