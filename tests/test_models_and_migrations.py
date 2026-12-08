"""Tests for database models, CRUD operations, and migration runner."""
import sqlite3
import pytest

import migrate
import models


class TestModelsCRUD:
    def test_default_display_created_on_init(self, isolated_env):
        displays = models.get_all_displays()
        assert len(displays) == 1
        assert displays[0]['slug'] == 'default'

    def test_display_create_update_delete(self, isolated_env):
        did = models.create_display('Foyer', 'foyer', 1920, 1080)
        disp = models.get_display(did)
        assert disp['name'] == 'Foyer'
        assert disp['slug'] == 'foyer'

        models.update_display(did, layout_preset='split-h', cycle_interval=15, header_enabled=1)
        updated = models.get_display(did)
        assert updated['layout_preset'] == 'split-h'
        assert updated['cycle_interval'] == 15
        assert updated['header_enabled'] == 1

        models.delete_display(did)
        assert models.get_display(did) is None

    def test_media_filtering_and_shared_alle(self, isolated_env, create_test_user):
        alice = create_test_user('alice', 'pass', 'Alice')
        bob = create_test_user('bob', 'pass', 'Bob')

        m_admin = models.add_media('image', 'admin_img.png', filename='a.png', user_id=0)
        m_shared = models.add_media('image', 'shared_logo.png', filename='s.png', user_id=-1)
        m_alice = models.add_media('pdf', 'alice_doc.pdf', filename='al.pdf', user_id=alice['id'])
        m_bob = models.add_media('image', 'bob_img.png', filename='b.png', user_id=bob['id'])

        # Alice with include_shared=True sees her own + shared (-1), NOT admin or bob
        alice_media = models.get_all_media(user_id=alice['id'], include_shared=True)
        alice_ids = {m['id'] for m in alice_media}
        assert alice_ids == {m_alice, m_shared}
        assert m_admin not in alice_ids
        assert m_bob not in alice_ids

        # Usage filter
        disp = models.get_all_displays()[0]
        models.add_playlist_item(disp['id'], m_alice, duration=12, user_id=alice['id'])
        active = models.get_all_media(usage='active')
        assert [m['id'] for m in active] == [m_alice]
        unused_ids = {m['id'] for m in models.get_all_media(usage='unused')}
        assert m_alice not in unused_ids
        assert {m_admin, m_shared, m_bob}.issubset(unused_ids)

    def test_schedule_and_zone_permissions(self, isolated_env, create_test_user):
        alice = create_test_user('alice', 'pass', 'Alice')
        disp = models.get_all_displays()[0]

        models.set_display_schedule_batch(disp['id'], {0: alice['id'], 2: alice['id'], 4: 0})
        sched = models.get_display_schedule(disp['id'])
        assert sched[0] == alice['id']
        assert sched[2] == alice['id']
        assert sched[4] == 0
        assert models.get_user_weekdays_for_display(alice['id'], disp['id']) == [0, 2]

        models.set_user_zone_permissions(alice['id'], disp['id'], [0, 2])
        assert models.has_user_zone_permission(alice['id'], disp['id'], 0) is True
        assert models.has_user_zone_permission(alice['id'], disp['id'], 1) is False
        assert models.has_user_zone_permission(alice['id'], disp['id'], 2) is True

    def test_activity_logs_batch_and_purge(self, isolated_env):
        entries = [
            {
                'created_at': '2026-01-01 10:00:00',
                'category': 'auth',
                'action': 'login',
                'actor': 'Administrator',
                'actor_user_id': 0,
                'target': 'admin',
                'details': 'Old entry',
                'ip': '127.0.0.1',
                'level': 'info',
            },
            {
                'created_at': '2099-01-01 10:00:00',
                'category': 'display',
                'action': 'update',
                'actor': 'Administrator',
                'actor_user_id': 0,
                'target': 'Standard',
                'details': 'Future entry',
                'ip': '127.0.0.1',
                'level': 'warning',
            },
        ]
        written = models.insert_activity_logs_batch(entries)
        assert written == 2
        assert models.get_activity_logs_count() == 2

        purged = models.purge_old_activity_logs(retention_days=30)
        assert purged == 1
        assert models.get_activity_logs_count() == 1


class TestMigrationRunner:
    def test_fresh_init_records_baseline_and_is_idempotent(self, isolated_env, monkeypatch):
        monkeypatch.setattr(migrate, 'DB_PATH', isolated_env['db_path'])
        conn = sqlite3.connect(isolated_env['db_path'])
        conn.row_factory = sqlite3.Row
        applied = migrate.get_applied(conn)
        expected = {f[:-3] for f in migrate.list_migration_files()}
        assert applied == expected
        conn.close()

        # Running migrate.main() afterwards is a clean no-op
        assert migrate.apply_migrations(isolated_env['db_path'], verbose=False) == 0

    def test_pending_migration_runs_on_existing_db(self, tmp_path, monkeypatch):
        db_file = str(tmp_path / 'upgrade_test.db')
        conn = sqlite3.connect(db_file)
        conn.execute('''
            CREATE TABLE displays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                width INTEGER NOT NULL DEFAULT 1920,
                height INTEGER NOT NULL DEFAULT 1080,
                cec_device TEXT NOT NULL DEFAULT ''
            )
        ''')
        conn.execute("INSERT INTO displays (name, slug) VALUES ('Old', 'old')")
        conn.commit()
        migrate.setup_tracking(conn)
        # Mark all migrations except 0015 as applied
        for fname in migrate.list_migration_files():
            mid = fname[:-3]
            if mid != '0015_browser_restart':
                migrate.mark_applied(conn, mid)
        conn.close()

        monkeypatch.setattr(models, 'DATABASE_PATH', db_file)
        models.init_db()

        conn = sqlite3.connect(db_file)
        cols = {row[1] for row in conn.execute('PRAGMA table_info(displays)').fetchall()}
        assert 'browser_restart_mode' in cols
        assert 'browser_restart_time' in cols
        conn.close()
