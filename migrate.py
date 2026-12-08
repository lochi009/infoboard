#!/usr/bin/env python3
"""
Apply pending database migrations.

Tracks applied migrations in the schema_migrations table.
Each migration is a Python file in migrations/ with a run() function.

On first run against an existing installation (upgrading from before
migration tracking was introduced), all current migrations are marked
as baseline without executing them, since init_db() already created
the current schema.
"""
import sqlite3
import os
import importlib.util
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), 'infoboard.db')
MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), 'migrations')


def get_db(db_path=None):
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def setup_tracking(conn):
    conn.execute('''
        CREATE TABLE IF NOT EXISTS schema_migrations (
            id TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
    ''')
    conn.commit()


def get_applied(conn):
    return {row['id'] for row in conn.execute('SELECT id FROM schema_migrations ORDER BY id')}


def mark_applied(conn, migration_id):
    conn.execute(
        'INSERT OR IGNORE INTO schema_migrations (id, applied_at) VALUES (?, ?)',
        (migration_id, datetime.now().isoformat())
    )
    conn.commit()


def record_baseline(conn):
    """Mark all existing migration files as applied (for fresh installs created by init_db)."""
    setup_tracking(conn)
    files = list_migration_files()
    for fname in files:
        mark_applied(conn, fname[:-3])
    return len(files)


def db_is_initialized(conn):
    """Return True if init_db() has already run (base tables exist)."""
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='displays'"
    ).fetchone() is not None


def list_migration_files():
    if not os.path.isdir(MIGRATIONS_DIR):
        return []
    return sorted(
        f for f in os.listdir(MIGRATIONS_DIR)
        if f.endswith('.py') and not f.startswith('_')
    )


def run_migration(path, db_path=None):
    spec = importlib.util.spec_from_file_location('migration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if db_path:
        if hasattr(module, 'DB_PATH'):
            module.DB_PATH = db_path
        if hasattr(module, 'DATABASE_PATH'):
            module.DATABASE_PATH = db_path
    if hasattr(module, 'run'):
        module.run()


def apply_migrations(db_path=None, verbose=True):
    """Apply pending migrations to db_path. Returns number of applied migrations."""
    target = db_path or DB_PATH
    if not os.path.exists(target):
        if verbose:
            print('Database not found — app has not started yet. Skipping migrations.')
        return 0

    conn = get_db(target)
    setup_tracking(conn)
    applied = get_applied(conn)
    files = list_migration_files()

    if not files:
        if verbose:
            print('No migration files found.')
        conn.close()
        return 0

    # First run on an existing installation that predates migration tracking:
    # mark everything as baseline so we don't re-apply already-handled changes.
    if not applied and db_is_initialized(conn):
        if verbose:
            print('Existing installation detected — recording migration baseline.')
        for fname in files:
            mid = fname[:-3]
            mark_applied(conn, mid)
            if verbose:
                print(f'  baseline: {mid}')
        conn.close()
        if verbose:
            print('Done. Future migrations will be tracked from here.')
        return 0

    pending = [f for f in files if f[:-3] not in applied]

    if not pending:
        if verbose:
            print('Database is up to date.')
        conn.close()
        return 0

    if verbose:
        print(f'{len(pending)} pending migration(s):')
    for fname in pending:
        mid = fname[:-3]
        path = os.path.join(MIGRATIONS_DIR, fname)
        if verbose:
            print(f'  Applying {mid} ... ', end='', flush=True)
        try:
            run_migration(path, db_path=target)
            mark_applied(conn, mid)
            if verbose:
                print('done')
        except Exception as e:
            if verbose:
                print(f'FAILED: {e}')
            conn.close()
            raise SystemExit(f'Migration {mid} failed. Fix the issue and re-run.')

    conn.close()
    if verbose:
        print(f'\n{len(pending)} migration(s) applied successfully.')
    return len(pending)


def main():
    apply_migrations(DB_PATH, verbose=True)


if __name__ == '__main__':
    main()
